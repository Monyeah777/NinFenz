//! V6-10 一键重建：在新鲜 root 上仅用包内 order/recipe/spec/plan/inputs/params，
//! 走真实 assemble + assemble-run 入口（dry-run / can-build / gate 不跳过），再逐输出按声明规则比较。

use super::common::*;
use super::import::materialize;
use super::verify::verify_report;
use crate::error::{CoreError, OpOutcome};
use crate::fsutil;
use crate::ops::{opt_bool, req_str};
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

fn div(stage: &str, code: &str, path: impl AsRef<str>, message: impl Into<String>, fix: &str, expected: Option<Value>, actual: Option<Value>) -> Value {
    let path = path.as_ref();
    let message: String = message.into();
    let mut m = json!({"code": code, "stage": stage, "path": path, "message": message, "fix": fix});
    if let Some(e) = expected {
        m["expected"] = e;
    }
    if let Some(a) = actual {
        m["actual"] = a;
    }
    m
}

fn jstr<'a>(v: &'a Value, k: &str) -> Option<&'a str> {
    v.get(k).and_then(Value::as_str)
}

fn rebuild_report(
    manifest: &Value,
    out_s: &str,
    run_dir: Option<&Path>,
    outputs: Vec<Value>,
    divergences: Vec<Value>,
    missing: Vec<Value>,
    cap_match: bool,
    dry_verdict: Option<&str>,
) -> Value {
    let mut matched = 0i64;
    let mut differs = 0i64;
    let mut missing_out = 0i64;
    let mut extra = 0i64;
    for o in &outputs {
        match o.get("state").and_then(Value::as_str).unwrap_or("") {
            "matched" => matched += 1,
            "differs" => differs += 1,
            "missing" => missing_out += 1,
            "extra" => extra += 1,
            _ => {}
        }
    }
    let all_matched = !outputs.is_empty() && outputs.iter().all(|o| o.get("state").and_then(Value::as_str) == Some("matched"));
    let ok = divergences.is_empty() && missing.is_empty() && cap_match && all_matched && dry_verdict == Some("ready");
    json!({
        "schema": "nf-repro-rebuild/1",
        "ok": ok,
        "verdict": if ok { "pass" } else { "fail" },
        "state": manifest.get("state").cloned().unwrap_or_else(|| json!("complete")),
        "bundle_id": manifest.get("bundle_id").cloned().unwrap_or(Value::Null),
        "repro_digest": manifest.get("repro_digest").cloned().unwrap_or(Value::Null),
        "out": out_s,
        "run_dir": run_dir.map(|p| json!(p.display().to_string())).unwrap_or(Value::Null),
        "order_id": manifest.pointer("/order_ref/order_id").cloned().unwrap_or(Value::Null),
        "revision": manifest.pointer("/order_ref/revision").cloned().unwrap_or(json!(1)),
        "outputs": outputs,
        "divergences": divergences,
        "missing": missing,
        "summary": {"total": outputs.len() as i64, "matched": matched, "differs": differs, "missing": missing_out, "extra": extra},
        "capability_registry_match": cap_match,
        "dry_run_verdict": match dry_verdict { Some(s) => json!(s), None => Value::Null },
        "lock_digest": manifest.get("lock_digest").cloned().unwrap_or(Value::Null),
    })
}

fn finish_report(manifest: &Value, out_s: &str, run_dir: Option<&Path>, outputs: Vec<Value>, divergences: Vec<Value>, cap_match: bool, dry_verdict: Option<&str>) -> Result<Value, CoreError> {
    let missing = manifest.get("missing").and_then(Value::as_array).cloned().unwrap_or_default();
    let rep = rebuild_report(manifest, out_s, run_dir, outputs, divergences, missing, cap_match, dry_verdict);
    if let Some(i) = validate(REBUILD_SCHEMA_NAME, &rep).into_iter().next() {
        return Err(err("NF-REPRO-011", format!("nf-repro-rebuild/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok(rep)
}

pub fn repro_rebuild_op(req: &Value) -> OpOutcome {
    let bundle_s = req_str(req, "bundle_dir")?;
    let out_s = req_str(req, "out")?;
    let confirm_gates = opt_bool(req, "confirm_gates")?;
    let bundle = Path::new(bundle_s);
    let out = Path::new(out_s);

    let report = verify_report(bundle);
    let bag_valid = report.get("bag_valid").and_then(Value::as_bool).unwrap_or(false);
    let crate_valid = report.get("crate_valid").and_then(Value::as_bool).unwrap_or(false);
    let bundle_valid = report.get("bundle_valid").and_then(Value::as_bool).unwrap_or(false);
    let missing = report.get("missing").and_then(Value::as_array).cloned().unwrap_or_default();
    if !bag_valid || !crate_valid || !bundle_valid {
        let first = report.get("divergences").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
        return Err(err("NF-REPRO-001", format!("复现包校验失败，拒绝重建：{}", short(&first))));
    }
    let manifest = read_json_file(&payload_path(bundle, "nf-repro.json"))?;
    if !missing.is_empty() {
        // 缺件 fail-closed：在写任何文件（含 out 目录）之前返回，不产近似结果。
        let mut divs: Vec<Value> = Vec::new();
        divs.push(div(
            "rebuild",
            "NF-REPRO-004",
            "$.missing",
            format!("复现包不完整：missing[] 有 {} 项，拒绝重建（不产出近似结果）", missing.len()),
            "按 missing[].fix 补齐（含 digest 的输入/资产/依赖）后重新导出完整包",
            None,
            None,
        ));
        let rep = rebuild_report(&manifest, out_s, None, Vec::new(), divs, missing, false, None);
        if let Some(i) = validate(REBUILD_SCHEMA_NAME, &rep).into_iter().next() {
            return Err(err("NF-REPRO-011", format!("nf-repro-rebuild/1 自检失败：{}", i.message)));
        }
        return Ok((0, rep));
    }
    if !paths_disjoint(bundle, out) {
        return Err(CoreError::new("NF-REPRO-008")
            .with_message("--out 与复现包目录互不包含（重建只能写到新鲜 root，不能写回/包住包）")
            .with_fix("把 --out 指向与包目录并列的全新空目录；包只读"));
    }

    // ---- 读取包内快照（verify 已逐字节核对） ----
    let order = read_json_file(&payload_path(bundle, "order.json"))?;
    let recipe = read_json_file(&payload_path(bundle, "recipe/recipe.json"))?;
    let spec = read_json_file(&payload_path(bundle, "spec.json"))?;
    let plan = read_json_file(&payload_path(bundle, "plan.json"))?;
    let run_json = read_json_file(&payload_path(bundle, "outputs/run.json"))?;
    let provenance = read_json_file(&payload_path(bundle, "outputs/provenance.json"))?;
    let inputs_v = read_json_file(&payload_path(bundle, "inputs.json"))?;
    let inputs_map: serde_json::Map<String, Value> = inputs_v.as_object().cloned().unwrap_or_default();
    let order_id = manifest.pointer("/order_ref/order_id").and_then(Value::as_str).unwrap_or("").to_string();
    let revision = manifest.pointer("/order_ref/revision").and_then(Value::as_i64).unwrap_or(1);
    let run_dir_rel = manifest.pointer("/run_ref/run_dir").and_then(Value::as_str).unwrap_or("").to_string();

    let mut pre_divs: Vec<Value> = Vec::new();

    // ---- V6-16 运行锁：旧单按旧锁重建。包内 lock.json 必须通过自检且 lock_digest 等于 manifest；重建原样带同锁。 ----
    let manifest_lock_digest = manifest.get("lock_digest").and_then(Value::as_str).filter(|s| !s.is_empty()).map(|s| s.to_string());
    let mut rebuild_lock: Option<Value> = None;
    if let Some(ld) = &manifest_lock_digest {
        match read_json_file(&payload_path(bundle, "lock.json")) {
            Ok(l) => {
                let (computed, self_issues) = crate::run_lock::lock_self_issues(&l);
                for i in self_issues {
                    let code = i.get("code").and_then(Value::as_str).unwrap_or("NF-LOCK-001");
                    let path = i.get("path").and_then(Value::as_str).unwrap_or("$");
                    pre_divs.push(div("rebuild", code, format!("lock.json#{}", path.trim_start_matches("$.")), i.get("message").and_then(Value::as_str).unwrap_or("运行锁自检失败"), i.get("fix").and_then(Value::as_str).unwrap_or("恢复原 lock.json"), i.get("expected").cloned(), i.get("actual").cloned()));
                }
                if computed.as_deref() != Some(ld.as_str()) {
                    pre_divs.push(div("rebuild", "NF-LOCK-002", "$.lock_digest", format!("包内 lock.json 复算 lock_digest 与 manifest.lock_digest 不符：expected {ld} actual {}", computed.clone().unwrap_or_default()), "不要用被改过的锁重建；恢复原包或重新导出", Some(json!(ld)), computed.clone().map(Value::String)));
                }
                if l.pointer("/order_ref/order_id").and_then(Value::as_str) != manifest.pointer("/order_ref/order_id").and_then(Value::as_str)
                    || l.pointer("/order_ref/revision").and_then(Value::as_i64) != manifest.pointer("/order_ref/revision").and_then(Value::as_i64)
                {
                    pre_divs.push(div("rebuild", "NF-LOCK-009", "lock.json#order_ref", "lock.order_ref 的 order_id/revision 与 manifest.order_ref 不一致", "恢复原锁或重新导出；不得把别的单/修订的锁拿来重建", None, None));
                }
                // 缺旧件/同版本异内容：bundle 内已含 order/recipe/plan 快照；lock 与 capability_snapshot 的一致性
                // 在下方 cap_match 判定之后核对（避免遮蔽既有 NF-REPRO-006 语义）。
                rebuild_lock = Some(l);
            }
            Err(_) => pre_divs.push(div("rebuild", "NF-LOCK-010", "data/lock.json", "manifest.lock_digest 非空但包内缺 lock.json 或不是合法 JSON（旧锁缺失，禁止重解析最新代替）", "恢复原包内 lock.json 或重新从原单导出完整包", Some(json!(ld)), None)),
        }
    }

    // ---- 能力快照（tool/registry 版本不符 → 阻断，不用相近能力替代） ----
    let mut cap_match = false;
    let recorded_reg = manifest.pointer("/capability_snapshot/registry_digest").and_then(Value::as_str).unwrap_or("");
    match current_registry() {
        Ok(reg) => {
            let cur = jstr(&reg, "registry_digest").unwrap_or("");
            cap_match = cur == recorded_reg;
            if !cap_match {
                pre_divs.push(div(
                    "rebuild",
                    "NF-REPRO-006",
                    "$.capability_snapshot.registry_digest",
                    format!("当前 nf-app-core 能力注册表 digest 与包内 capability_snapshot 不符：记录 {recorded_reg} 当前 {cur}"),
                    "用导出该包时同一能力集合的 nf-app-core 重建；不能拿相近版本的工具链冒充可复现",
                    Some(json!(recorded_reg)),
                    Some(json!(cur)),
                ));
            }
        }
        Err(e) => {
            pre_divs.push(div("rebuild", "NF-REPRO-006", "$.capability_snapshot", format!("读取当前能力注册表失败：{}", e.message), "确认 nf-app-core 安装完整", None, None));
        }
    }

    // V6-16：能力快照与当前 registry 一致时，锁声明的 registry_digest 也必须与之一致（repro 的 capability snapshot 与 lock 一致）。
    if cap_match {
        if let Some(l) = &rebuild_lock {
            let reg = l.pointer("/capabilities/registry_digest").and_then(Value::as_str).unwrap_or("");
            let creg = manifest.pointer("/capability_snapshot/registry_digest").and_then(Value::as_str).unwrap_or("");
            if reg != creg {
                pre_divs.push(div("rebuild", "NF-LOCK-007", "lock.json#capabilities.registry_digest", format!("lock 的能力注册表摘要与包内 capability_snapshot 不一致：lock {reg} snapshot {creg}"), "从原能力集合重新导出；重建必须同一能力快照", Some(json!(creg)), Some(json!(reg))));
            }
        }
    }

    // ---- pre-run order（assemble 当时看到的 order；不手改、只能由记录反推并核对 provenance） ----
    let derived = derive_pre_run_order(&order, &run_dir_rel);
    let mut pre_order: Option<Value> = None;
    match &derived {
        Some((pre, _, _)) => {
            let pre_cd = crate::canonical::digest_value(pre)?;
            let pre_fd = crate::production_order::frozen_digest(pre)?;
            let p_cd = provenance.pointer("/order_ref/canonical_digest").and_then(Value::as_str).unwrap_or("");
            let p_fd = provenance.pointer("/order_ref/frozen_digest").and_then(Value::as_str).unwrap_or("");
            if pre_cd != p_cd || pre_fd != p_fd {
                pre_divs.push(div(
                    "rebuild",
                    "NF-REPRO-006",
                    "$.provenance.order_ref",
                    "无法由最终 order 快照反推出 assemble 当时的 pre-run order（provenance.order_ref 对不上）",
                    "用原单重新导出；v1 只支持最新 completed run，且 order 在 run 之后未再被其它操作改写",
                    Some(json!({"canonical_digest": p_cd, "frozen_digest": p_fd})),
                    Some(json!({"canonical_digest": pre_cd, "frozen_digest": pre_fd})),
                ));
            } else {
                if let Some(i) = crate::production_order::check_invariants(pre).into_iter().next() {
                    pre_divs.push(div("rebuild", "NF-REPRO-006", &i.path, format!("pre-run order 不变量不合法：{}", i.message), "从原单重新导出", None, None));
                } else {
                    if let (Some(l), Some(ld)) = (&rebuild_lock, &manifest_lock_digest) {
                        if l.pointer("/order_ref/canonical_digest").and_then(Value::as_str) != Some(pre_cd.as_str()) {
                            pre_divs.push(div("rebuild", "NF-LOCK-009", "lock.json#order_ref.canonical_digest", format!("lock.order_ref.canonical_digest 与 run 前 order 快照不符：expected {pre_cd} actual {}", l.pointer("/order_ref/canonical_digest").and_then(Value::as_str).unwrap_or("")), "恢复原锁或重新导出；锁必须由该 order revision 的 run 前快照生成", Some(json!(pre_cd)), l.pointer("/order_ref/canonical_digest").cloned()));
                        }
                        if let Some(o_ld) = run_json.get("lock_digest").and_then(Value::as_str) {
                            if o_ld != ld {
                                pre_divs.push(div("rebuild", "NF-LOCK-002", "$.run.lock_digest", format!("run.json.lock_digest 与 manifest.lock_digest 不一致：run {o_ld} manifest {ld}"), "重新导出；同一 run 的锁摘要必须一致", Some(json!(ld)), Some(json!(o_ld))));
                            }
                        }
                    }
                    pre_order = Some(pre.clone());
                }
            }
        }
        None => pre_divs.push(div("rebuild", "NF-REPRO-006", "$.run_ref", "无法从 order 快照反推 pre-run 状态（run 必须是最新且末条 history=run_recorded）", "重新导出；v1 只支持最新 run", None, None)),
    }

    // ---- V6-02 dry-run 门：重建必须 dry-run verdict=ready；若 run 记录过 preflight_digest 必须一致 ----
    let mut dry_verdict: Option<String> = None;
    let mut gate_steps: Vec<Value> = Vec::new();
    if let Some(pre) = &pre_order {
        match crate::dry_run::assemble_dry_run(&json!({"order": pre, "plan": plan})) {
            Ok((0, dry)) => {
                let v = jstr(&dry, "verdict").unwrap_or("unknown").to_string();
                if v != "ready" {
                    pre_divs.push(div(
                        "rebuild",
                        "NF-REPRO-003",
                        "$.dry_run.verdict",
                        format!("重建前干跑 verdict={v}（不是 ready）；blocking 非空，不跳过 gate", ),
                        "按 dry-run blocking[].fix 补齐；或确认包内参数/计划与源一致后重新导出",
                        Some(json!("ready")),
                        Some(json!(v)),
                    ));
                }
                if let Some(pf) = jstr(&run_json, "preflight_digest") {
                    let got = jstr(&dry, "dry_run_digest").unwrap_or("");
                    if got != pf {
                        pre_divs.push(div(
                            "rebuild",
                            "NF-REPRO-003",
                            "$.run.preflight_digest",
                            format!("run 记录的 preflight_digest 已过期/不符：记录 {pf} 重算 {got}"),
                            "用当前 order/plan 重跑 dry-run 并一致后重新导出；旧预报不能授权重建",
                            Some(json!(pf)),
                            Some(json!(got)),
                        ));
                    }
                }
                // gate 未确认：在写任何文件之前 fail-closed（run 在 gate 步无条件停住，不会自动放行）。
                if v == "ready" && !confirm_gates {
                    if let Some(steps) = dry.get("steps").and_then(Value::as_array) {
                        for st in steps {
                            if st.get("decision").and_then(Value::as_str) == Some("would_gate") {
                                gate_steps.push(json!({
                                    "step": st.get("id").cloned().unwrap_or(Value::Null),
                                    "prompt": st.pointer("/gate/prompt").cloned().unwrap_or(Value::Null),
                                }));
                            }
                        }
                    }
                    if !gate_steps.is_empty() {
                        let ids: Vec<String> = gate_steps.iter().filter_map(|g| g.get("step").and_then(Value::as_str).map(String::from)).collect();
                        pre_divs.push(div(
                            "rebuild",
                            "NF-REPRO-003",
                            "$.gate",
                            format!("重建在 gate 步 {} 前停住（awaiting_gate）：未传 --confirm-gates，不能自动确认；在写任何重建产物之前 fail-closed", ids.join(",")),
                            "核对 gate 提示后显式重跑：nf bundle rebuild <dir> --out <root> --confirm-gates；gate 不会静默跳过",
                            Some(json!("completed")),
                            Some(json!("awaiting_gate")),
                        ));
                    }
                }
                dry_verdict = Some(v);
            }
            Ok((_, dry)) => {
                dry_verdict = jstr(&dry, "verdict").map(|s| s.to_string());
                pre_divs.push(div("rebuild", "NF-REPRO-003", "$.dry_run", "assemble-dry-run 未成功（exit != 0）", "按 dry-run 报告修复 order/plan 后重新导出", None, None));
            }
            Err(e) => {
                dry_verdict = Some("error".to_string());
                pre_divs.push(div("rebuild", "NF-REPRO-003", e.path.clone().unwrap_or_else(|| "$.dry_run".to_string()), format!("assemble-dry-run 失败：{}", e.message), "按 dry-run 报告修复后再重建", None, None));
            }
        }
    }

    // ---- V6-05 can-build 门（仅当 run 记录过 can_build_digest：必须用包内 inventory 重算核对） ----
    if let Some(cb) = jstr(&run_json, "can_build_digest") {
        if !cb.is_empty() {
            if let Some(pre) = &pre_order {
                let inv_path = payload_path(bundle, "inventory.json");
                if !inv_path.is_file() {
                    pre_divs.push(div("rebuild", "NF-REPRO-003", "$.run.can_build_digest", "run 记录过 can_build_digest，但包内没有 inventory 快照，无法重算核对", "导出时用 --inventory 传入当时的 nf-can-build-inventory/1 快照后重新导出", Some(json!(cb)), None));
                } else {
                    match read_json_file(&inv_path) {
                        Ok(inv) => match crate::can_build::order_can_build(&json!({"order": pre, "plan": plan, "inventory": inv})) {
                            Ok((_, cbr)) => {
                                let got = jstr(&cbr, "can_build_digest").unwrap_or("");
                                let verdict = jstr(&cbr, "verdict").unwrap_or("unknown");
                                if got != cb || verdict != "can_build" {
                                    pre_divs.push(div("rebuild", "NF-REPRO-003", "$.run.can_build_digest", format!("can-build 预检重算不符/未通过：记录 {cb} 重算 {got} verdict={verdict}"), "按 can-build blockers[].fix_options 补齐或重新导出；unknown/cannot_build 不能授权重建", Some(json!(cb)), Some(json!({"can_build_digest": got, "verdict": verdict}))));
                                }
                            }
                            Err(e) => pre_divs.push(div("rebuild", "NF-REPRO-003", "$.run.can_build_digest", format!("order-can-build 重算失败：{}", e.message), "按 can-build 报告修复后重试", None, None)),
                        },
                        Err(e) => pre_divs.push(div("rebuild", "NF-REPRO-003", "data/inventory.json", format!("inventory 快照不合法：{}", e.message), "重新导出合法 inventory 快照", None, None)),
                    }
                }
            }
        }
    }

    if !pre_divs.is_empty() {
        // 只有「gate 未确认」是在运行前就能确定的终态：仍把声明 outputs 逐项报 missing（未产出，不算 matched）；
        // 其它 preflight 失败保持既有报告形态（outputs=[]）。
        let outputs: Vec<Value> = if gate_steps.is_empty() {
            Vec::new()
        } else {
            manifest
                .get("outputs")
                .and_then(Value::as_array)
                .cloned()
                .unwrap_or_default()
                .iter()
                .map(|o| {
                    json!({
                        "path": jstr(o, "path").unwrap_or(""),
                        "rule": jstr(o, "compare_rule").unwrap_or("exact_bytes"),
                        "state": "missing",
                        "expected_sha256": o.get("sha256").cloned().unwrap_or(Value::Null),
                        "expected_bytes": o.get("bytes").cloned().unwrap_or(Value::Null),
                        "actual_sha256": Value::Null,
                        "actual_bytes": Value::Null,
                    })
                })
                .collect()
        };
        let rep = finish_report(&manifest, out_s, None, outputs, pre_divs, cap_match, dry_verdict.as_deref())?;
        return Ok((0, rep));
    }
    let pre_order = pre_order.expect("pre_order checked above");
    let (pre_obj, at, actor) = derived.expect("derived checked above");
    drop(pre_obj);

    // ---- 导入快照到新鲜 root（幂等；冲突即拒绝，不覆盖） ----
    let staged = materialize(bundle, out, &manifest)?;
    let rev = revision;
    let mut n = 1u32;
    let run_dir: PathBuf = loop {
        let cand = out.join("runs").join(&order_id).join(format!("r{rev}-{n:02}"));
        if !cand.exists() {
            break cand;
        }
        n += 1;
        if n > 999 {
            return Err(err("NF-REPRO-008", "找不到可用的新 run 目录（r{rev}-NN 已用尽）"));
        }
    };
    fs::create_dir_all(&run_dir).map_err(|e| fsutil::io_error("创建重建 run 目录失败", &run_dir, e))?;
    let run_dir_s = run_dir.display().to_string();

    let mut run_divs: Vec<Value> = Vec::new();
    let mut outputs_cmp: Vec<Value> = Vec::new();
    let mut final_state: Option<Value> = None;

    // ---- 真实 assemble 入口（with_spans/with_provenance/order = pre-run order 快照） ----
    let assemble_req = json!({
        "plan": plan,
        "spec": spec,
        "inputs": Value::Object(inputs_map.clone()),
        "with_spans": true,
        "with_provenance": true,
        "order": pre_order,
        "out_dir": run_dir_s,
    });
    match crate::ops::assemble::assemble(&assemble_req) {
        Ok((0, _)) => {}
        Ok((_, rep)) => {
            let first = rep.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
            run_divs.push(div("rebuild", "NF-REPRO-003", "$.assemble", format!("assemble 失败：{}", short(&first)), "按包内 spec/plan/inputs 修复或重新导出；不能跳过装配", None, Some(first)));
        }
        Err(e) => run_divs.push(div("rebuild", "NF-REPRO-003", e.path.clone().unwrap_or_else(|| "$.assemble".to_string()), format!("assemble 失败：{}", e.message), &e.fix, None, None)),
    }

    if run_divs.is_empty() {
        // ---- 真实 assemble-run 入口（mode=all；带源 run 记录的 preflight/can_build digest） ----
        let mut run_req = json!({
            "plan": plan,
            "mode": "all",
            "run_dir": run_dir_s,
            "order_ref": {"order_id": order_id, "revision": rev},
        });
        if let Some(p) = run_json.get("preflight_digest") {
            if !p.is_null() {
                run_req["preflight_digest"] = p.clone();
            }
        }
        if let Some(cb) = run_json.get("can_build_digest") {
            if !cb.is_null() {
                run_req["can_build_digest"] = cb.clone();
            }
        }
        // V6-16：旧单按旧锁重建——把原锁原样传入 assemble-run，写出的 lock.json 与新 run.json.lock_digest 必须同旧锁。
        if let Some(l) = &rebuild_lock {
            run_req["lock"] = l.clone();
        }
        match crate::ops::run::assemble_run(&run_req) {
            Ok((0, st)) => {
                let mut st = st;
                if let Some(ld) = &manifest_lock_digest {
                    if st.get("lock_digest").and_then(Value::as_str) != Some(ld.as_str()) {
                        run_divs.push(div("rebuild", "NF-LOCK-002", "$.run.lock_digest", format!("重建 run 的 lock_digest 与旧锁不符：expected {ld} actual {}", st.get("lock_digest").and_then(Value::as_str).unwrap_or("")), "旧单必须按旧锁重建；检查 lock.json 是否被替换/篡改，不得用最新版本重解析", Some(json!(ld)), st.get("lock_digest").cloned()));
                    }
                }
                let mut gates_confirmed = 0u32;
                while jstr(&st, "status") == Some("awaiting_gate") {
                    if !confirm_gates {
                        let gate_step = st.pointer("/gate/step").and_then(Value::as_str).unwrap_or("?");
                        run_divs.push(div("rebuild", "NF-REPRO-003", "$.gate", format!("重建停在 gate 步 {gate_step}（awaiting_gate）；未自动确认（不跳过 gate）"), "核对 gate 提示后显式重跑：nf bundle rebuild <dir> --out <root> --confirm-gates（人显式确认）", Some(json!("completed")), Some(json!("awaiting_gate"))));
                        break;
                    }
                    let resume_req = json!({"run_dir": run_dir_s, "confirm_gate": true});
                    match crate::ops::run::assemble_resume(&resume_req) {
                        Ok((0, st2)) => {
                            st = st2;
                            gates_confirmed += 1;
                            if gates_confirmed > 64 {
                                run_divs.push(div("rebuild", "NF-REPRO-003", "$.gate", "gate 确认循环超过 64 次，疑似异常", "检查计划 gate 步", None, None));
                                break;
                            }
                        }
                        Ok((_, rep)) => {
                            let first = rep.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
                            run_divs.push(div("rebuild", "NF-REPRO-003", "$.gate", format!("assemble-resume 确认 gate 失败：{}", short(&first)), "按报告修复或重新导出", None, Some(first)));
                            break;
                        }
                        Err(e) => {
                            run_divs.push(div("rebuild", "NF-REPRO-003", e.path.clone().unwrap_or_else(|| "$.gate".to_string()), format!("assemble-resume 失败：{}", e.message), &e.fix, None, None));
                            break;
                        }
                    }
                }
                if jstr(&st, "status") != Some("completed") && run_divs.is_empty() {
                    run_divs.push(div("rebuild", "NF-REPRO-003", "$.run.status", format!("重建 run 状态不是 completed：{}", jstr(&st, "status").unwrap_or("?")), "检查 gate/步骤失败原因后重试；不能把未完成当成功", Some(json!("completed")), st.get("status").cloned()));
                }
                final_state = Some(st);
            }
            Ok((_, rep)) => {
                let first = rep.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
                run_divs.push(div("rebuild", "NF-REPRO-003", "$.assemble_run", format!("assemble-run 失败：{}", short(&first)), "按报告修复或重新导出", None, Some(first)));
            }
            Err(e) => run_divs.push(div("rebuild", "NF-REPRO-003", e.path.clone().unwrap_or_else(|| "$.assemble_run".to_string()), format!("assemble-run 失败：{}", e.message), &e.fix, None, None)),
        }
    }

    // V6-39 兼容：order run 现在把 rebuild-source/{order,spec,inputs}.json（重建源快照）写进 run_dir。
    // 这些是输入快照而非 assemble/assemble-run 的产出，重放不会生成；包内已按 outputs/ 逐字节保存的，
    // 在输出比较前原样还原到重建 run 目录（只还原声明过的，避免产生未声明 extra）。
    if run_divs.is_empty() {
        let declared = manifest.get("outputs").and_then(Value::as_array).cloned().unwrap_or_default();
        for out_entry in &declared {
            let path = jstr(out_entry, "path").unwrap_or("");
            let Some(rel) = path.strip_prefix("outputs/rebuild-source/") else { continue; };
            if !matches!(rel, "order.json" | "spec.json" | "inputs.json") { continue; }
            let src = payload_path(bundle, path);
            match fs::read(&src) {
                Ok(bytes) => {
                    let exp_sha = jstr(out_entry, "sha256");
                    let exp_bytes = out_entry.get("bytes").and_then(Value::as_u64);
                    let got_sha = sha_bytes(&bytes);
                    if exp_sha != Some(got_sha.as_str()) || exp_bytes != Some(bytes.len() as u64) {
                        run_divs.push(div("rebuild", "NF-REPRO-002", path, format!("包内 rebuild-source 快照与声明不符：{rel} expected sha256={} bytes={:?} actual sha256={got_sha} bytes={}", exp_sha.unwrap_or(""), exp_bytes, bytes.len()), "重新导出复现包；不要用手工文件冒充快照", None, None));
                        continue;
                    }
                    let target = run_dir.join("rebuild-source").join(rel);
                    if let Err(e) = fs::create_dir_all(target.parent().unwrap_or(&run_dir)) {
                        run_divs.push(div("rebuild", "NF-REPRO-008", path, format!("还原 rebuild-source 快照目录失败：{e}"), "换一个全新 --out root 或检查磁盘权限", None, None));
                    } else if let Err(e) = fs::write(&target, &bytes) {
                        run_divs.push(div("rebuild", "NF-REPRO-008", path, format!("还原 rebuild-source 快照失败：{e}"), "换一个全新 --out root 或检查磁盘权限", None, None));
                    }
                }
                Err(e) => run_divs.push(div("rebuild", "NF-REPRO-008", path, format!("包内缺重建源快照 payload：{}（{e}）", src.display()), "重新导出复现包；不要用手工文件冒充", None, None)),
            }
        }
    }

    // ---- 用真实 order-record-run 入口还原最终 order 快照（与包内 order.json 同 digest） ----
    if run_divs.is_empty() {
        // 原样还原 manifest.run_ref（含 lock_digest 等可选字段），否则最终 order 快照 canonical_digest 对不上。
        let mut run_ref_rec = manifest.get("run_ref").filter(|v| v.is_object()).cloned().unwrap_or_else(|| json!({
            "run_id": manifest.pointer("/run_ref/run_id").cloned().unwrap_or(Value::Null),
            "revision": rev,
            "run_dir": run_dir_rel,
        }));
        run_ref_rec["revision"] = json!(rev);
        run_ref_rec["run_dir"] = json!(run_dir_rel);
        match crate::production_order::record_run(pre_order.clone(), &run_ref_rec, &at, &actor) {
            Ok(rebuilt_order) => {
                let got = crate::canonical::digest_value(&rebuilt_order)?;
                let want = manifest.pointer("/order_ref/canonical_digest").and_then(Value::as_str).unwrap_or("");
                if got != want {
                    run_divs.push(div("rebuild", "NF-REPRO-006", "$.order_ref.canonical_digest", format!("重建还原的 order 快照 digest 与包内不符：记录 {want} 重建 {got}"), "不要改包内 order/provenance；用同一源码重新导出", Some(json!(want)), Some(json!(got))));
                }
                let obytes = canon(&rebuilt_order)?;
                let target = out.join("orders").join(format!("{order_id}.json"));
                if let Err(e) = install_file(&target, &obytes, &format!("orders/{order_id}.json")) {
                    run_divs.push(div("rebuild", "NF-REPRO-008", format!("orders/{order_id}.json"), format!("写入重建 order 失败：{}", e.message), "换一个全新的 --out root", None, None));
                }
            }
            Err(e) => run_divs.push(div("rebuild", "NF-REPRO-006", "$.order", format!("还原最终 order 失败：{}", e.message), "检查 order 快照/历史事件；v1 只支持最新 run", None, None)),
        }
    }

    // ---- 输出比较：按 outputs[] 的 compare_rule 逐项 matched|differs|missing，多出的文件也报 divergent ----
    let run_entries = fsutil::walk_files(&run_dir).unwrap_or_default();
    let mut actual: BTreeMap<String, (Vec<u8>, String)> = BTreeMap::new();
    for e in &run_entries {
        if let Ok(bytes) = fs::read(&e.abs) {
            let sha = sha_bytes(&bytes);
            actual.insert(e.rel.clone(), (bytes, sha));
        }
    }
    let declared = manifest.get("outputs").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut declared_set: BTreeSet<String> = BTreeSet::new();
    let mut output_rows: Vec<Value> = Vec::new();
    for out_entry in &declared {
        let path = jstr(out_entry, "path").unwrap_or("");
        let rel = path.strip_prefix("outputs/").unwrap_or(path).to_string();
        declared_set.insert(rel.clone());
        let rule = jstr(out_entry, "compare_rule").unwrap_or("exact_bytes");
        let exp_sha = jstr(out_entry, "sha256");
        let exp_bytes = out_entry.get("bytes").and_then(Value::as_u64);
        let exp_payload = payload_path(bundle, path);
        let exp_data = fs::read(&exp_payload).ok();
        match actual.get(&rel) {
            None => {
                output_rows.push(json!({"path": path, "rule": rule, "state": "missing", "expected_sha256": exp_sha, "expected_bytes": exp_bytes, "actual_sha256": Value::Null, "actual_bytes": Value::Null}));
                run_divs.push(div("rebuild", "NF-REPRO-002", &rel, format!("重建输出缺失：{rel}（期望 sha256={} bytes={}）", exp_sha.unwrap_or(""), exp_bytes.map(|n| n.to_string()).unwrap_or_default()), "重建没有产出声明输出；核对步骤是否完整执行、不要接受缺输出的结果", exp_sha.map(|s| json!(s)), None));
            }
            Some((abytes, asha)) => {
                let matched = if rule == "canonical_json" {
                    match (exp_data.as_deref(), crate::canonical::parse_json_bytes(abytes)) {
                        (Some(eb), Ok(av)) => crate::canonical::parse_json_bytes(eb).ok().and_then(|ev| crate::canonical::digest_value(&ev).ok()).map(|ed| crate::canonical::digest_value(&av).ok().map(|ad| ed == ad).unwrap_or(false)).unwrap_or(false),
                        _ => false,
                    }
                } else {
                    exp_sha == Some(asha.as_str()) && exp_bytes == Some(abytes.len() as u64)
                };
                if matched {
                    output_rows.push(json!({"path": path, "rule": rule, "state": "matched", "expected_sha256": exp_sha, "expected_bytes": exp_bytes, "actual_sha256": asha, "actual_bytes": abytes.len()}));
                } else {
                    output_rows.push(json!({"path": path, "rule": rule, "state": "differs", "expected_sha256": exp_sha, "expected_bytes": exp_bytes, "actual_sha256": asha, "actual_bytes": abytes.len()}));
                    let (exp_c, act_c) = if rule == "canonical_json" {
                        let ec = exp_data.as_deref().and_then(|b| crate::canonical::parse_json_bytes(b).ok()).and_then(|v| crate::canonical::digest_value(&v).ok()).unwrap_or_default();
                        let ac = crate::canonical::parse_json_bytes(abytes).ok().and_then(|v| crate::canonical::digest_value(&v).ok()).unwrap_or_default();
                        (format!("canonical_sha256={ec}"), format!("canonical_sha256={ac}"))
                    } else {
                        (format!("sha256={}", exp_sha.unwrap_or("")), format!("sha256={asha}"))
                    };
                    run_divs.push(div("rebuild", "NF-REPRO-002", &rel, format!("重建输出与声明不一致（rule={rule}）：{rel} expected {exp_c} actual {act_c}"), "不要接受近似结果；核对 recipe/参数/计划/内核与包内快照是否完全一致", Some(json!({"sha256": exp_sha, "bytes": exp_bytes, "detail": exp_c})), Some(json!({"sha256": asha, "bytes": abytes.len(), "detail": act_c}))));
                }
            }
        }
    }
    for (rel, (abytes, asha)) in &actual {
        if !declared_set.contains(rel) {
            let path = format!("outputs/{rel}");
            output_rows.push(json!({"path": path, "rule": "exact_bytes", "state": "extra", "expected_sha256": Value::Null, "expected_bytes": Value::Null, "actual_sha256": asha, "actual_bytes": abytes.len()}));
            run_divs.push(div("rebuild", "NF-REPRO-002", rel, format!("重建产出未声明的额外文件：{rel}（多一个文件也是 divergence）"), "输出清单必须全量；重新导出带完整 outputs[] 的包", None, Some(json!({"sha256": asha, "bytes": abytes.len()}))));
        }
    }
    output_rows.sort_by(|a, b| jstr(a, "path").cmp(&jstr(b, "path")));

    let _ = staged;
    let _ = final_state;
    let rep = finish_report(&manifest, out_s, Some(&run_dir), output_rows, run_divs, cap_match, dry_verdict.as_deref())?;
    Ok((0, rep))
}
