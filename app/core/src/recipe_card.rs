//! V6-08 做法卡：nf-recipe/1 + 已解析 refs → nf-recipe-card/1（只读派生视图，带 digest）。
//!
//! 卡不是第二份 recipe 状态：每次从 recipe + spec/graph 真源重新投影；
//! source_digest 覆盖 recipe 与已解析源的内容，源变即改 digest；
//! 无证据的字段填 unknown / 空数组 / null，并写 gaps；example 未 verified 不得 status=ready。

use crate::canonical::digest_value;
use crate::error::{CoreError, OpOutcome};
use crate::ops::req_value;
use crate::schema::validate;
use serde_json::{json, Map, Value};

const CARD_SCHEMA: &str = "nf-recipe-card";
const WINDOW: usize = 20;

fn sha(v: &Value) -> String {
    digest_value(v).unwrap_or_default()
}

fn gap(code: &str, message: String, path: &str, fix: &str) -> Value {
    json!({"code": code, "message": message, "path": path, "fix": fix})
}

/// 核对 recipe.refs[key] 与已解析文档（id/version/digest）→ source_version 或 gap。
fn verify_ref(recipe: &Value, key: &str, doc: Option<&Value>, gaps: &mut Vec<Value>) -> Option<Value> {
    let r = recipe.pointer(&format!("/refs/{key}"))?;
    let rid = r.get("id").and_then(Value::as_str).unwrap_or("");
    let rver = r.get("version").and_then(Value::as_str).unwrap_or("");
    let rdig = r.get("digest").and_then(Value::as_str).unwrap_or("");
    match doc {
        None => {
            gaps.push(gap(
                "NF-CARD-002",
                format!("{key} 未解析：recipe.refs.{key}.id={rid}（卡片 blocked，不假装可跑）"),
                &format!("$.refs.{key}"),
                &format!("提供与 refs.{key} 一致的已解析 {key} 文档（id/version/digest）后重新生成卡"),
            ));
            None
        }
        Some(d) => {
            let did = d.get("id").and_then(Value::as_str).unwrap_or("");
            let dver = d.get("version").and_then(Value::as_str).unwrap_or("");
            if did != rid {
                gaps.push(gap(
                    "NF-CARD-003",
                    format!("{key}.id 不一致：recipe.refs.{key}.id={rid} ≠ 已解析 {did}"),
                    &format!("$.refs.{key}.id"),
                    "换用 id 匹配的真源；不要用同名其它对象冒充",
                ));
            }
            if !rver.is_empty() && !dver.is_empty() && rver != dver {
                gaps.push(gap(
                    "NF-CARD-003",
                    format!("{key}.version 不一致：recipe 钉 {rver} ≠ 已解析 {dver}（卡 stale，不沿用旧卡）"),
                    &format!("$.refs.{key}.version"),
                    "按 recipe 钉的版本解析；或升级 recipe 后重新生成卡",
                ));
            }
            let dg = sha(d);
            if !rdig.is_empty() && rdig != dg {
                gaps.push(gap(
                    "NF-CARD-003",
                    format!("{key} 内容 digest 与 recipe 引用不一致（源已变/stale）：refs={rdig} ≠ 实际={dg}"),
                    &format!("$.refs.{key}.digest"),
                    "重新确认源版本并更新 recipe.refs 的 digest；旧卡不得继续显示 ready",
                ));
            }
            Some(json!({
                "kind": key,
                "id": if rid.is_empty() { did } else { rid },
                "version": if rver.is_empty() { dver } else { rver },
                "digest": dg,
                "from": format!("recipe.refs.{key}"),
            }))
        }
    }
}

fn as_u64v(v: &Value) -> Option<u64> {
    v.as_u64()
}

fn fnum(v: Option<&Value>) -> Option<f64> {
    v.and_then(Value::as_f64)
}

fn percentile(sorted: &[f64], p: f64) -> Option<i64> {
    if sorted.is_empty() {
        return None;
    }
    let n = sorted.len();
    let idx = ((p * n as f64).ceil() as usize).max(1).min(n) - 1;
    Some(sorted[idx].round() as i64)
}

/// op recipe-card：{recipe, spec?, graph?, runs?, example?, example_results?, owner?, now?,
/// expected_source_digest?} → nf-recipe-card/1。
pub fn recipe_card(req: &Value) -> OpOutcome {
    let recipe = req_value(req, "recipe")?;
    if let Some(first) = validate("nf-recipe", recipe).first() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!("recipe 不满足 nf-recipe/1：{}（path={}）", first.message, first.path))
            .at(first.path.clone()));
    }

    let mut gaps: Vec<Value> = Vec::new();
    let mut source_versions: Vec<Value> = Vec::new();

    // pack（refs.pack 必填；tree 即其内容寻址）
    if let Some(p) = recipe.pointer("/refs/pack") {
        source_versions.push(json!({
            "kind": "pack", "id": p["id"], "version": p["version"],
            "digest": p.get("tree").cloned().unwrap_or(json!("")),
            "from": "recipe.refs.pack",
        }));
    }
    // protocol（可选 artifactRef）
    if let Some(p) = recipe.pointer("/refs/protocol") {
        source_versions.push(json!({
            "kind": "protocol", "id": p["id"],
            "version": p.get("version").cloned().unwrap_or(json!("")),
            "digest": p.get("digest").cloned().unwrap_or(json!("")),
            "from": "recipe.refs.protocol",
        }));
    }

    let spec = req.get("spec").filter(|v| v.is_object());
    let graph = req.get("graph").filter(|v| v.is_object());
    if let Some(sv) = verify_ref(recipe, "spec", spec, &mut gaps) {
        source_versions.push(sv);
    }
    if let Some(sv) = verify_ref(recipe, "graph", graph, &mut gaps) {
        source_versions.push(sv);
    }

    if let Some(ms) = recipe.pointer("/refs/modules").and_then(Value::as_array) {
        for (i, m) in ms.iter().enumerate() {
            source_versions.push(json!({
                "kind": "module", "id": m["id"],
                "version": m.get("version").cloned().unwrap_or(json!("")),
                "digest": m.get("digest").cloned().unwrap_or(json!("")),
                "from": format!("recipe.refs.modules[{i}]"),
            }));
        }
    }
    if let Some(as_) = recipe.pointer("/refs/assets").and_then(Value::as_array) {
        for (i, a) in as_.iter().enumerate() {
            source_versions.push(json!({
                "kind": "asset", "id": a["key"],
                "version": a.get("version").cloned().unwrap_or(json!("")),
                "digest": a.get("digest").cloned().unwrap_or(json!("")),
                "from": format!("recipe.refs.assets[{i}]"),
            }));
        }
    }

    // ---------------- inputs / constraints from spec
    let mut inputs: Vec<Value> = Vec::new();
    let mut constraints: Vec<Value> = Vec::new();
    if let Some(sp) = spec {
        if let Some(slots) = sp.get("slots").and_then(Value::as_array) {
            for (i, s) in slots.iter().enumerate() {
                let ex = s
                    .get("examples")
                    .and_then(Value::as_array)
                    .and_then(|a| a.first())
                    .and_then(Value::as_str)
                    .map(|x| json!(x))
                    .unwrap_or(Value::Null);
                inputs.push(json!({
                    "slot": s["id"],
                    "name": s.get("name").cloned().unwrap_or(json!("")),
                    "required": s.get("required").cloned().unwrap_or(json!(false)),
                    "kind": s.get("kind").cloned().unwrap_or(json!("text")),
                    "description": s.get("name").cloned().unwrap_or(json!("unknown")),
                    "example": ex,
                    "from": format!("spec.slots[{i}]"),
                }));
                if let Some(cs) = s.get("constraints").and_then(Value::as_array) {
                    for (j, c) in cs.iter().enumerate() {
                        constraints.push(json!({
                            "text": constraint_text(c),
                            "source": format!("spec.slots[{i}].constraints[{j}]"),
                        }));
                    }
                }
            }
        }
        if let Some(cs) = sp.get("constraints").and_then(Value::as_array) {
            for (i, c) in cs.iter().enumerate() {
                constraints.push(json!({
                    "text": constraint_text(c),
                    "source": format!("spec.constraints[{i}]"),
                }));
            }
        }
        if let Some(acs) = sp.get("acceptance").and_then(Value::as_array) {
            for (i, a) in acs.iter().enumerate() {
                let mut o = json!({
                    "text": format!("{} {}（{}）", a["id"].as_str().unwrap_or(""), a["description"].as_str().unwrap_or(""), a["severity"].as_str().unwrap_or("")),
                    "source": format!("spec.acceptance[{i}]"),
                });
                if let Some(sev) = a.get("severity").and_then(Value::as_str) {
                    if sev == "error" || sev == "warn" || sev == "info" {
                        o["severity"] = json!(sev);
                    }
                }
                constraints.push(o);
            }
        }
    }

    // ---------------- steps / gates from graph nodes
    let mut steps: Vec<Value> = Vec::new();
    let mut gates: Vec<Value> = Vec::new();
    if let Some(g) = graph {
        if let Some(nodes) = g.get("nodes").and_then(Value::as_array) {
            for (i, n) in nodes.iter().enumerate() {
                if n.get("kind").and_then(Value::as_str) == Some("gate") {
                    let gate = n.get("gate").cloned().unwrap_or(json!({}));
                    gates.push(json!({
                        "step": n["id"],
                        "prompt": gate.get("prompt").cloned().unwrap_or(json!("")),
                        "block_on": gate.get("block_on").cloned().unwrap_or(json!("always")),
                        "title": n["title"],
                    }));
                } else {
                    steps.push(json!({
                        "id": n["id"], "title": n["title"],
                        "kind": n.get("kind").cloned().unwrap_or(json!("")),
                        "from": format!("graph.nodes[{i}]"),
                    }));
                }
            }
        }
    }

    // ---------------- outputs from recipe.output_presets
    let mut outputs: Vec<Value> = Vec::new();
    if let Some(presets) = recipe.get("output_presets").and_then(Value::as_array) {
        for (i, p) in presets.iter().enumerate() {
            let label = p.as_str().unwrap_or("");
            outputs.push(json!({
                "form": recipe["form"], "preset": label, "label": label,
                "from": format!("recipe.output_presets[{i}]"),
            }));
        }
    }
    if outputs.is_empty() {
        gaps.push(gap(
            "NF-CARD-007",
            "recipe.output_presets 为空：不知道会产出什么".to_string(),
            "$.output_presets",
            "在 recipe 里声明 output_presets（如 report-md）",
        ));
    }

    // ---------------- example (from req.example 或 spec.slots[].examples)
    let mut ex_name = String::new();
    let mut ex_input = Value::Object(Map::new());
    let mut ex_expected: Option<String> = None;
    if let Some(e) = req.get("example").filter(|v| v.is_object()) {
        ex_name = e.get("name").and_then(Value::as_str).unwrap_or("example").to_string();
        ex_input = e.get("input").cloned().unwrap_or(json!({}));
        ex_expected = e
            .get("expected_output_digest")
            .and_then(Value::as_str)
            .filter(|s| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit()))
            .map(String::from);
    } else if let Some(sp) = spec {
        if let Some(slots) = sp.get("slots").and_then(Value::as_array) {
            let mut map = Map::new();
            for s in slots {
                let sid = s["id"].as_str().unwrap_or("");
                if sid.is_empty() {
                    continue;
                }
                if let Some(x) = s.get("examples").and_then(Value::as_array).and_then(|a| a.first()).and_then(Value::as_str) {
                    map.insert(sid.to_string(), json!(x));
                }
            }
            if !map.is_empty() {
                ex_name = "spec-examples".to_string();
                ex_input = Value::Object(map);
            }
        }
    }
    let ex_input_digest = sha(&ex_input);
    let has_example = !ex_name.is_empty();

    let mut last_result = "unverified";
    let mut run_ref: Value = Value::Null;
    if has_example {
        if let Some(results) = req.get("example_results").and_then(Value::as_array) {
            for r in results {
                if r.get("name").and_then(Value::as_str) != Some(ex_name.as_str()) {
                    continue;
                }
                if r.get("input_digest").and_then(Value::as_str) != Some(ex_input_digest.as_str()) {
                    continue;
                }
                let ok = r.get("ok").and_then(Value::as_bool).unwrap_or(false);
                let outd = r.get("output_digest").and_then(Value::as_str);
                if ok && ex_expected.is_some() && outd == ex_expected.as_deref() {
                    last_result = "verified";
                    run_ref = r.get("run_ref").cloned().unwrap_or(Value::Null);
                } else {
                    last_result = "failed";
                    run_ref = r.get("run_ref").cloned().unwrap_or(Value::Null);
                }
            }
        }
    }

    if last_result == "verified" {
        // verified: 无需 gap
    } else if last_result == "failed" {
        gaps.push(gap(
            "NF-CARD-004",
            "example 运行失败或 output digest 与 expected 不一致（不得标 verified）".to_string(),
            "$.example.last_result",
            "看 run_ref 的失败原因并修输入/源后重跑；或更新 expected_output_digest 并留下新证据",
        ));
    } else {
        gaps.push(gap(
            "NF-CARD-005",
            "example 未验证（unverified）：还没有与 input_digest 匹配的成功运行证据".to_string(),
            "$.example.last_result",
            "按 example 输入跑一次既有 dry-run/order 流程，得到 output_digest 与 expected 一致后重新生成卡",
        ));
    }

    let example = json!({
        "name": ex_name,
        "input": ex_input,
        "input_digest": ex_input_digest,
        "expected_output_digest": ex_expected,
        "last_result": last_result,
        "run_ref": run_ref,
    });

    // ---------------- runs → signals / cost_hint
    let all_runs = req.get("runs").and_then(Value::as_array).cloned().unwrap_or_default();
    let start = if all_runs.len() > WINDOW { all_runs.len() - WINDOW } else { 0 };
    let recent = &all_runs[start..];
    let n = recent.len();
    let mut durations: Vec<f64> = recent
        .iter()
        .filter_map(|r| fnum(r.get("duration_ms")))
        .collect();
    durations.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let p50 = percentile(&durations, 0.50);
    let p95 = percentile(&durations, 0.95);

    let mut failed = 0usize;
    let mut by_code: Map<String, Value> = Map::new();
    for r in recent {
        let ok = r.get("ok").and_then(Value::as_bool).unwrap_or(true);
        if !ok {
            failed += 1;
            let code = r
                .get("error_code")
                .and_then(Value::as_str)
                .filter(|s| !s.is_empty())
                .unwrap_or("NF-UNKNOWN");
            let prev = by_code.get(code).and_then(Value::as_u64).unwrap_or(0);
            by_code.insert(code.to_string(), json!(prev + 1));
        }
    }
    // canonical digest 不接受浮点：rate 用整数 ppm（failed*1e6/total 四舍五入），并给 failed/total。
    let rate_ppm: Option<i64> = if n > 0 { Some(((failed as i64) * 1_000_000 + (n as i64) / 2) / n as i64) } else { None };
    let as_of = req
        .get("now")
        .or_else(|| req.get("as_of"))
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();

    let signals = json!({
        "window": "last_20_runs",
        "as_of": as_of,
        "runs": n,
        "latency": {"p50_ms": p50, "p95_ms": p95},
        "traffic": {"runs": n},
        "errors": {"failed": failed, "total": n, "rate_ppm": rate_ppm, "by_code": Value::Object(by_code)},
        "saturation": {"basis": "none", "value": Value::Null},
    });

    let cost_hint = if let (Some(p50), Some(p95)) = (p50, p95) {
        json!({
            "basis": "measured",
            "note": format!("最近 {n} 次运行 p50 {p50} ms / p95 {p95} ms（样本 {n}）"),
        })
    } else {
        json!({"basis": "unknown", "note": "无运行数据（no_data）：没有 duration_ms 样本，不写估算秒数".to_string()})
    };

    // ---------------- owner / when_to_stop
    let owner = req
        .get("owner")
        .filter(|v| v.is_object())
        .cloned()
        .unwrap_or(json!({"team": Value::Null, "contact": Value::Null}));
    let owner = json!({
        "team": owner.get("team").cloned().unwrap_or(Value::Null),
        "contact": owner.get("contact").cloned().unwrap_or(Value::Null),
    });

    let when_to_stop = json!([
        "gate block_on=always 的 gate 未确认时停（不跳过 gate）",
        "can-build blocked（缺必填输入 / 槽位没有 witness）时停，先补件",
        "输入 digest 变了（stale）→ 停：重新取输入/重新生成卡，不沿用旧卡",
        "example 未验证（unverified / failed）时不把卡当可跑",
    ]);

    // ---------------- purpose / when_to_use（只从已解析 spec 得出；无则 unknown）
    let (purpose, purpose_from) = match spec.and_then(|s| s.get("title")).and_then(Value::as_str) {
        Some(t) if !t.is_empty() => (t.to_string(), "spec.title".to_string()),
        _ => ("unknown：未解析 spec，没有目的证据".to_string(), "unknown".to_string()),
    };
    let when_to_use: Vec<Value> = match spec.and_then(|s| s.get("title")).and_then(Value::as_str) {
        Some(t) if !t.is_empty() => vec![json!(format!("需要「{t}」（form={}）时", recipe["form"].as_str().unwrap_or("")))],
        _ => Vec::new(),
    };

    let recipe_digest = sha(recipe);
    let source_digest = sha(&json!({"recipe": recipe_digest, "sources": source_versions}));

    if let Some(exp) = req.get("expected_source_digest").and_then(Value::as_str) {
        if !exp.is_empty() && exp != source_digest {
            gaps.push(gap(
                "NF-CARD-006",
                format!("卡 stale：expected_source_digest={exp} 与当前 source_digest={source_digest} 不一致（源已变）"),
                "$.source_digest",
                "重新生成卡（recipe-card），不要拿旧卡继续跑",
            ));
        }
    }

    let blocking = gaps.iter().any(|g| {
        matches!(
            g.get("code").and_then(Value::as_str),
            Some("NF-CARD-002") | Some("NF-CARD-003") | Some("NF-CARD-004") | Some("NF-CARD-005")
        )
    });
    let is_stale = gaps
        .iter()
        .any(|g| g.get("code").and_then(Value::as_str) == Some("NF-CARD-006"));
    let status = if is_stale {
        "stale"
    } else if blocking {
        "blocked"
    } else {
        "ready"
    };
    let runnable = status == "ready";

    let mut body = json!({
        "schema": "nf-recipe-card/1",
        "source_digest": source_digest,
        "recipe_ref": {"id": recipe["id"], "version": recipe["version"], "digest": recipe_digest},
        "title": recipe["title"],
        "form": recipe["form"],
        "purpose": purpose,
        "purpose_from": purpose_from,
        "when_to_use": when_to_use,
        "not_for": Vec::<Value>::new(),
        "inputs": inputs,
        "outputs": outputs,
        "constraints": constraints,
        "gates": gates,
        "steps": steps,
        "example": example,
        "cost_hint": cost_hint,
        "signals": signals,
        "owner": owner,
        "when_to_stop": when_to_stop,
        "source_versions": source_versions,
        "gaps": gaps,
        "status": status,
        "runnable": runnable,
        "as_of": as_of,
    });
    // V6-16：运行锁摘要（显式 lock_digest 优先，其次最近一次 run 的 lock_digest）；仅在有值时写入，
    // 旧卡/无运行输入保持原卡输出与 card_digest 不变（加法兼容）。
    let lock_dg = req.get("lock_digest").and_then(Value::as_str)
        .filter(|s| *s != "")
        .or_else(|| recent.last().and_then(|r| r.get("lock_digest")).and_then(Value::as_str).filter(|s| *s != ""));
    if let Some(ld) = lock_dg {
        body["lock_digest"] = json!(ld);
    }
    // V6-13：来源派生链原样透传（reflow / sample-induction / recipe-recording），参与 card_digest。
    if let Some(df) = recipe.get("derived_from").filter(|v| v.is_object()) {
        body["derived_from"] = df.clone();
    }
    let card_digest = sha(&body);
    body["card_digest"] = json!(card_digest);
    body["card_id"] = json!(format!("rcpt_{}", &card_digest[..16]));

    if let Some(first) = validate(CARD_SCHEMA, &body).first() {
        return Err(CoreError::new("NF-CARD-001")
            .with_message(format!("recipe-card 结果未过 nf-recipe-card/1 schema：{}（path={}）", first.message, first.path))
            .at(first.path.clone())
            .with_exit(3));
    }
    let _ = as_u64v;
    Ok((0, body))
}

fn constraint_text(c: &Value) -> String {
    match c {
        Value::Object(m) => {
            if let Some(op) = m.get("op").and_then(Value::as_str) {
                match m.get("value") {
                    Some(Value::String(s)) => format!("{op}: {s}"),
                    Some(v) if !v.is_null() => format!("{op}: {v}"),
                    _ => op.to_string(),
                }
            } else if let Some(t) = m.get("text").and_then(Value::as_str) {
                t.to_string()
            } else {
                c.to_string()
            }
        }
        Value::String(s) => s.clone(),
        _ => c.to_string(),
    }
}