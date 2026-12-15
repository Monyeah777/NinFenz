//! V6-02 S1：装配干跑（`nf-dry-run/1`）——生产单 × nf-assembly-plan/2 的只读计划预报。
//!
//! 这是「预报」不是「运行」：不建 run_dir、不写任何文件、不拿锁、不改生产单；每一步只有
//! `decision=would_run|would_gate`，没有 `status=done`，也没有已执行的 `artifact_digest`。
//! 干跑与真实执行共用 `run::plan_steps`（形状校验/步序/gate 分类）与 `run::artifact_for`
//! （预测的 artifact 规范投影），所以 `would_artifact_digest` 可以和正式 run 的 artifact_digest 对照。
//!
//! `dry_run_digest` = 除该字段外整个结果对象的 canonical sha256（无时间/随机/绝对路径/locale）。

use crate::canonical::digest_value;
use crate::error::CoreError;
use crate::ops::run::{artifact_for, decision_for, is_gate, plan_steps, step_id};
use crate::error::OpOutcome;
use crate::ops::req_value;
use crate::production_order as po;
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::BTreeMap;

pub const SCHEMA_NAME: &str = "nf-dry-run";
pub const SCHEMA_VALUE: &str = "nf-dry-run/1";

fn issue_value(code: &str, path: &str, message: String) -> Value {
    let fix = crate::error::registry()
        .get(code)
        .map(|m| m.fix.clone())
        .unwrap_or_default();
    json!({"code": code, "path": path, "message": message, "fix": fix})
}

/// 计划的形状/版本先过 schema（拿到 JSON Pointer），再走与真实执行同一份 `plan_steps`：
/// 步骤 id/node/executor/inputs_digest/重复 id/粒度开关全部同一口径。任何一处不合法都
/// 整体拒绝（NF-DRY-006），不返回半份干跑结果。
fn validated_plan_steps(plan: &Value) -> Result<Vec<Value>, CoreError> {
    let issues = validate("nf-assembly-plan-v2", plan);
    if let Some(first) = issues.first() {
        let mut msg = format!("装配计划不合法：{}（path={}）", first.message, first.path);
        if issues.len() > 1 {
            let second = &issues[1];
            msg.push_str(&format!(
                "；另有 {} 处，如 {} {}",
                issues.len() - 1,
                second.path,
                second.message
            ));
        }
        return Err(CoreError::new("NF-DRY-006")
            .with_message(msg)
            .at(first.path.clone()));
    }
    match plan_steps(plan) {
        Ok(steps) => Ok(steps),
        Err(e) if e.code == "NF-ASM-008" => {
            Err(CoreError::new("NF-DRY-006").with_message(e.message).at("$"))
        }
        Err(e) => Err(e),
    }
}

/// step 声明的产出名：outputs ∪ produces（保序去重）。与 graph-compile 的 produces==outputs 同口径。
fn step_produces(step: &Value) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    for key in ["outputs", "produces"] {
        if let Some(arr) = step.get(key).and_then(Value::as_array) {
            for v in arr {
                if let Some(s) = v.as_str() {
                    if !out.iter().any(|x| x == s) {
                        out.push(s.to_string());
                    }
                }
            }
        }
    }
    out
}

fn str_list(v: Option<&Value>) -> Vec<String> {
    v.and_then(Value::as_array)
        .map(|a| {
            a.iter()
                .filter_map(|x| x.as_str().map(String::from))
                .collect()
        })
        .unwrap_or_default()
}

fn digest_hex(v: &Value) -> Option<String> {
    v.as_str().filter(|s| s.len() == 64).map(String::from)
}

/// 纯函数：仅由 order + plan 的 canonical 内容决定结果；不读文件系统、不写盘。
pub fn build_dry_run(order: &Value, plan: &Value) -> Result<Value, CoreError> {
    let oissues = po::check_invariants(order);
    if let Some(first) = oissues.first() {
        return Err(CoreError::new("NF-ORD-001")
            .with_message(format!(
                "生产单不合法，干跑拒绝：{}（path={}）",
                first.message, first.path
            ))
            .at(first.path.clone()));
    }
    let steps = validated_plan_steps(plan)?;
    let plan_digest = digest_value(plan)?;
    let canonical_digest = digest_value(order)?;
    let order_id = order.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let revision = order.get("revision").and_then(Value::as_i64).unwrap_or(1);
    let order_state = order.get("state").and_then(Value::as_str).unwrap_or("").to_string();

    // 槽来源映射：order.inputs[].slot → 下标集合（同一槽多输入 = ambiguous，不悄悄取第一个）。
    let inputs: Vec<Value> = order
        .get("inputs")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let mut by_slot: BTreeMap<String, Vec<usize>> = BTreeMap::new();
    for (i, inp) in inputs.iter().enumerate() {
        if let Some(s) = inp.get("slot").and_then(Value::as_str) {
            by_slot.entry(s.to_string()).or_default().push(i);
        }
    }
    // 候选：plan.step 的 outputs/produces；plan.assets 的 key 同名（schema 里只有 key 可显式对上槽名）。
    let mut prod_map: BTreeMap<String, Vec<usize>> = BTreeMap::new();
    for (i, step) in steps.iter().enumerate() {
        for name in step_produces(step) {
            prod_map.entry(name).or_default().push(i);
        }
    }
    let assets: Vec<Value> = plan
        .get("assets")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let mut asset_map: BTreeMap<String, Vec<usize>> = BTreeMap::new();
    for (i, a) in assets.iter().enumerate() {
        if let Some(k) = a.get("key").and_then(Value::as_str) {
            asset_map.entry(k.to_string()).or_default().push(i);
        }
    }

    let plan_slots = str_list(plan.get("slots"));
    let mut slots_out: Vec<Value> = Vec::with_capacity(plan_slots.len());
    let mut blocking: Vec<Value> = Vec::new();
    let mut warnings: Vec<Value> = Vec::new();
    let mut slots_bound = 0usize;

    for (i, slot) in plan_slots.iter().enumerate() {
        let path = format!("$.slots[{i}]");
        let input_idx: Vec<usize> = by_slot.get(slot).cloned().unwrap_or_default();
        let producer_idx: Vec<usize> = prod_map.get(slot).cloned().unwrap_or_default();
        let asset_idx: Vec<usize> = asset_map.get(slot).cloned().unwrap_or_default();
        let producers: Vec<Value> = producer_idx
            .iter()
            .map(|&j| Value::String(step_id(&steps[j])))
            .collect();

        // 候选顺序固定：order.input（下标升序）→ plan.asset（升序）→ plan.step（升序）。
        // 同一数组内下标天然稳定（无排序随机/无 locale 依赖）。
        // 已绑定（唯一同名输入 + digest 非 null）时，该输入是 source 而不是“还有谁”的候选；
        // candidates 只列备选来源（order.input 仅在同槽多输入/未绑定时出现）。
        let source_idx: Option<usize> = if input_idx.len() == 1 {
            let d = inputs[input_idx[0]].get("digest").cloned().unwrap_or(Value::Null);
            if digest_hex(&d).is_some() { Some(input_idx[0]) } else { None }
        } else { None };
        let mut candidates: Vec<Value> = Vec::new();
        for &j in &input_idx {
            if Some(j) == source_idx { continue; }
            candidates.push(json!({
                "kind": "order.input",
                "ref": format!("$.inputs[{j}]"),
                "slot": slot,
                "digest": inputs[j].get("digest").cloned().unwrap_or(Value::Null),
                "why": "same slot"
            }));
        }
        for &a in &asset_idx {
            candidates.push(json!({
                "kind": "plan.asset",
                "ref": format!("$.assets[{a}]"),
                "slot": slot,
                "digest": assets[a].get("digest").cloned().unwrap_or(Value::Null),
                "why": format!("asset key == slot ({slot})")
            }));
        }
        for &s in &producer_idx {
            let sid = step_id(&steps[s]);
            candidates.push(json!({
                "kind": "plan.step",
                "ref": format!("$.steps[{s}]"),
                "slot": slot,
                "digest": Value::Null,
                "why": format!("step {sid} declares output {slot}")
            }));
        }

        let mut source = Value::Null;
        let status: &str;
        let mut reason = String::new();
        if input_idx.len() > 1 {
            status = "ambiguous";
            reason = format!(
                "槽 {slot} 有 {} 个同名 order.input 绑定（干跑不会悄悄取第一个）",
                input_idx.len()
            );
            blocking.push(issue_value("NF-DRY-003", &path, reason.clone()));
        } else if input_idx.len() == 1 {
            let j = input_idx[0];
            let inp = &inputs[j];
            let d = inp.get("digest").cloned().unwrap_or(Value::Null);
            if digest_hex(&d).is_none() {
                status = "pending";
                reason = format!("槽 {slot} 的来源 inputs[{j}] digest 为 null（未绑定内容摘要）");
                blocking.push(issue_value("NF-DRY-002", &path, reason.clone()));
            } else {
                status = "bound";
                slots_bound += 1;
                source = json!({
                    "kind": "order.input",
                    "ref": format!("$.inputs[{j}]"),
                    "slot": slot,
                    "uri": inp.get("uri").cloned().unwrap_or(Value::Null),
                    "digest": d
                });
                let kind = inp.get("kind").and_then(Value::as_str).unwrap_or("");
                if kind != "file" {
                    warnings.push(issue_value(
                        "NF-DRY-W02",
                        &path,
                        format!("槽 {slot} 的输入 kind={kind}：无法在本地重算 sha256（unverifiable）；声明 digest 已进摘要"),
                    ));
                }
            }
        } else {
            let has_candidate = !candidates.is_empty();
            if has_candidate {
                status = "candidate";
                reason = format!(
                    "槽 {slot} 没有同名 order.input 绑定；找到 {} 个候选来源（尚未绑定）",
                    candidates.len()
                );
            } else {
                status = "missing";
                reason = format!("槽 {slot} 没有同名 order.input 绑定，plan 也没有 step/asset 候选来源");
            }
            blocking.push(issue_value("NF-DRY-001", &path, reason.clone()));
        }

        slots_out.push(json!({
            "slot": slot,
            "required": true,
            "status": status,
            "source": source,
            "candidates": candidates,
            "producers": producers,
            "reason": reason
        }));
    }

    let mut steps_out: Vec<Value> = Vec::with_capacity(steps.len());
    let mut gate_rows: Vec<Value> = Vec::new();
    let mut would_run = 0usize;
    let mut would_gate = 0usize;
    for (i, step) in steps.iter().enumerate() {
        let gate_step = is_gate(step);
        let decision = decision_for(step);
        let gate_val = if gate_step {
            let g = step.get("gate");
            let prompt = g.and_then(|x| x.get("prompt")).cloned().unwrap_or(Value::Null);
            let block_on = g.and_then(|x| x.get("block_on")).cloned().unwrap_or(Value::Null);
            gate_rows.push(json!({
                "step": step_id(step),
                "prompt": prompt.clone(),
                "block_on": block_on.clone()
            }));
            json!({"prompt": prompt, "block_on": block_on})
        } else {
            Value::Null
        };
        // 预测的 artifact 规范投影与正式 run 的 artifact_digest 同一算法；gate 没有 artifact 预测。
        let would_artifact_digest = if gate_step {
            Value::Null
        } else {
            Value::String(digest_value(&artifact_for(&plan_digest, step))?)
        };
        let unknowns = if gate_step {
            Vec::<Value>::new()
        } else {
            vec![Value::String("runtime_output_unverified".to_string())]
        };
        steps_out.push(json!({
            "id": step_id(step),
            "node": step.get("node").cloned().unwrap_or(Value::Null),
            "executor": step.get("executor").cloned().unwrap_or(Value::Null),
            "decision": decision,
            "consumes": step.get("inputs").cloned().unwrap_or(json!([])),
            "produces": step_produces(step),
            "would_artifact_digest": would_artifact_digest,
            "gate": gate_val,
            "unknowns": unknowns
        }));
        if gate_step {
            would_gate += 1;
        } else {
            would_run += 1;
            warnings.push(issue_value(
                "NF-DRY-W01",
                &format!("$.steps[{i}]"),
                format!(
                    "step {}（executor={}）的输出只能运行时验证；干跑只给预测 digest，不承诺执行成功/耗时",
                    step_id(step),
                    step.get("executor").and_then(Value::as_str).unwrap_or("")
                ),
            ));
        }
    }

    // 订单状态：draft 可干跑（给 warning）；closed/archived 不允许 run → blocked。
    if order_state == "draft" {
        warnings.push(issue_value(
            "NF-DRY-W03",
            "$.order_ref",
            "生产单是 draft：干跑可用于开跑前查缺，但正式 run 前需要 release".to_string(),
        ));
    } else if order_state != "released" {
        blocking.push(issue_value(
            "NF-DRY-007",
            "$.order_ref",
            format!("生产单 state={order_state} 不允许 run（干跑只对 draft/released 有意义）"),
        ));
    }

    let verdict = if blocking.is_empty() { "ready" } else { "blocked" };
    let slots_total = plan_slots.len();
    let mut out = json!({
        "schema": SCHEMA_VALUE,
        "order_ref": {
            "order_id": order_id,
            "revision": revision,
            "canonical_digest": canonical_digest
        },
        "plan_digest": plan_digest,
        "pipeline": plan.get("pipeline").cloned().unwrap_or(json!({})),
        "verdict": verdict,
        "slots": slots_out,
        "steps": steps_out,
        "gates": gate_rows,
        "blocking": blocking,
        "warnings": warnings,
        "summary": {
            "steps_total": steps.len(),
            "would_run": would_run,
            "would_gate": would_gate,
            "slots_total": slots_total,
            "slots_bound": slots_bound,
            "slots_missing": slots_total - slots_bound
        }
    });
    let d = digest_value(&out)?;
    out["dry_run_digest"] = Value::String(d);
    let self_issues = validate(SCHEMA_NAME, &out);
    if let Some(first) = self_issues.first() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!(
                "干跑结果未过 nf-dry-run schema 自检：{}（path={}）",
                first.message, first.path
            ))
            .at(first.path.clone())
            .with_exit(3));
    }
    Ok(out)
}

/// op `assemble-dry-run`：`{order, plan}` → nf-dry-run/1（exit 0；verdict 可为 blocked，那是答案不是失败）。
pub fn assemble_dry_run(req: &Value) -> OpOutcome {
    let order = req_value(req, "order")?;
    let plan = req_value(req, "plan")?;
    let result = build_dry_run(order, plan)?;
    Ok((0, result))
}

fn divergence(kind: &str, path: &str, message: String) -> Value {
    json!({"kind": kind, "path": path, "message": message})
}

/// op `dry-run-compare`：`{dry_run, run}` → {schema:nf-dry-run-compare/1, match, divergences,...}。
/// 比 plan_digest、步骤集合/顺序/executor、gate 位置（与等待中的 gate 三元组）、已完成步的
/// artifact_digest（would_artifact_digest ↔ artifact_digest）、order_ref 与 preflight_digest。
pub fn dry_run_compare(req: &Value) -> OpOutcome {
    let dry = req_value(req, "dry_run")?;
    let run = req_value(req, "run")?;
    let di = validate(SCHEMA_NAME, dry);
    if let Some(first) = di.first() {
        return Err(CoreError::new("NF-DRY-008")
            .with_message(format!(
                "dry_run 不是合法 nf-dry-run/1：{}（path={}）",
                first.message, first.path
            ))
            .at(format!("$.dry_run{}", &first.path[1..])));
    }
    if run.get("schema").and_then(Value::as_str) != Some("nf-run/1") {
        return Err(CoreError::new("NF-DRY-008")
            .with_message("run 不是 nf-run/1（传入 run_dir/run.json 的状态对象）")
            .at("$.run.schema"));
    }
    let ri = validate("nf-run-state", run);
    if let Some(first) = ri.first() {
        return Err(CoreError::new("NF-DRY-008")
            .with_message(format!(
                "run 不是合法 nf-run/1：{}（path={}）",
                first.message, first.path
            ))
            .at(format!("$.run{}", &first.path[1..])));
    }

    let mut divergences: Vec<Value> = Vec::new();
    if dry.get("plan_digest") != run.get("plan_digest") {
        divergences.push(divergence(
            "plan_digest_mismatch",
            "$.plan_digest",
            format!(
                "干跑 plan_digest={} 与 run 的 {} 不同（计划已变或不是同一份计划）",
                dry.get("plan_digest").and_then(Value::as_str).unwrap_or(""),
                run.get("plan_digest").and_then(Value::as_str).unwrap_or("")
            ),
        ));
    }
    let dry_steps = dry.get("steps").and_then(Value::as_array).cloned().unwrap_or_default();
    let run_steps = run.get("steps").and_then(Value::as_array).cloned().unwrap_or_default();
    if dry_steps.len() != run_steps.len() {
        divergences.push(divergence(
            "steps_count_mismatch",
            "$.steps",
            format!("干跑 {} 步，run 状态 {} 步", dry_steps.len(), run_steps.len()),
        ));
    }
    let n = dry_steps.len().min(run_steps.len());
    let mut steps_compared = 0usize;
    let mut gates_compared = 0usize;
    let mut artifacts_compared = 0usize;
    let mut pending_steps = 0usize;
    for i in 0..n {
        let d = &dry_steps[i];
        let r = &run_steps[i];
        steps_compared += 1;
        let did = d.get("id").and_then(Value::as_str).unwrap_or("");
        let rid = r.get("id").and_then(Value::as_str).unwrap_or("");
        if did != rid {
            divergences.push(divergence(
                "steps_sequence_mismatch",
                &format!("$.steps[{i}].id"),
                format!("第 {i} 步：干跑 {did}，run {rid}"),
            ));
            continue;
        }
        let de = d.get("executor").and_then(Value::as_str).unwrap_or("");
        let re = r.get("executor").and_then(Value::as_str).unwrap_or("");
        if de != re {
            divergences.push(divergence(
                "executor_mismatch",
                &format!("$.steps[{i}].executor"),
                format!("步 {did}：干跑 executor={de}，run executor={re}"),
            ));
        }
        let dry_gate = d.get("decision").and_then(Value::as_str) == Some("would_gate");
        let run_gate = re == "gate";
        if dry_gate {
            gates_compared += 1;
        }
        if dry_gate != run_gate {
            divergences.push(divergence(
                "gate_position_mismatch",
                &format!("$.steps[{i}].decision"),
                format!("步 {did}：干跑 decision={}，run executor={re}（gate 位置不同）",
                    d.get("decision").and_then(Value::as_str).unwrap_or("")),
            ));
        }
        let rstatus = r.get("status").and_then(Value::as_str).unwrap_or("");
        if rstatus != "done" {
            pending_steps += 1;
        }
        if !run_gate && rstatus == "done" {
            artifacts_compared += 1;
            let want = d.get("would_artifact_digest").and_then(Value::as_str).unwrap_or("");
            let got = r.get("artifact_digest").and_then(Value::as_str).unwrap_or("");
            if want != got {
                divergences.push(divergence(
                    "artifact_digest_mismatch",
                    &format!("$.steps[{i}].artifact_digest"),
                    format!("步 {did}：预测 would_artifact_digest={want}，实际 artifact_digest={got}"),
                ));
            }
        }
    }

    // 等待中的 gate 三元组（step/prompt/block_on）必须和干跑 gates[] 一致。
    if let Some(g) = run.get("gate").filter(|g| !g.is_null()) {
        let gid = g.get("step").and_then(Value::as_str).unwrap_or("");
        let rows = dry.get("gates").and_then(Value::as_array).cloned().unwrap_or_default();
        match rows.iter().find(|x| x.get("step").and_then(Value::as_str) == Some(gid)) {
            None => divergences.push(divergence(
                "gate_missing_in_dry_run",
                "$.gates",
                format!("run 停在 gate {gid}，干跑 gates[] 里没有这一步"),
            )),
            Some(row) => {
                for key in ["prompt", "block_on"] {
                    if row.get(key) != g.get(key) {
                        divergences.push(divergence(
                            "gate_definition_mismatch",
                            &format!("$.gate.{key}"),
                            format!("gate {gid} 的 {key} 与干跑 gates[] 不一致"),
                        ));
                    }
                }
            }
        }
    }

    if let Some(oref) = run.get("order_ref").filter(|x| !x.is_null()) {
        let dry_oref = dry.get("order_ref");
        let oid_ok = oref.get("order_id") == dry_oref.and_then(|x| x.get("order_id"));
        let rev_ok = oref.get("revision") == dry_oref.and_then(|x| x.get("revision"));
        if !oid_ok || !rev_ok {
            divergences.push(divergence(
                "order_ref_mismatch",
                "$.run.order_ref",
                "run 的 order_ref(order_id/revision) 与干跑的 order_ref 不一致".to_string(),
            ));
        }
    }
    if let Some(p) = run.get("preflight_digest").filter(|x| !x.is_null()) {
        if Some(p) != dry.get("dry_run_digest") {
            divergences.push(divergence(
                "preflight_digest_mismatch",
                "$.run.preflight_digest",
                "run 携带的 preflight_digest 与这份干跑的 dry_run_digest 不同".to_string(),
            ));
        }
    }

    let matched = divergences.is_empty();
    Ok((
        0,
        json!({
            "schema": "nf-dry-run-compare/1",
            "match": matched,
            "divergences": divergences,
            "dry_run_digest": dry.get("dry_run_digest").cloned().unwrap_or(Value::Null),
            "run_plan_digest": run.get("plan_digest").cloned().unwrap_or(Value::Null),
            "run_status": run.get("status").cloned().unwrap_or(Value::Null),
            "steps_compared": steps_compared,
            "gates_compared": gates_compared,
            "artifacts_compared": artifacts_compared,
            "pending_steps": pending_steps
        }),
    ))
}
