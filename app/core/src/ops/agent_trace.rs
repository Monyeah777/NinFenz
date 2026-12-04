//! D1 Agent 可观测的地基：用白箱计划校验一条执行轨迹。
//!
//! 语义（只判「轨迹与计划是否自洽」，不判计划好坏）：
//! - `trace.plan_digest` 必须等于 plan 的 canonical 摘要；不一致直接 `NF-E-002`（轨迹可能来自别的计划）；
//! - 事件里的 `step_id` 必须存在于 plan.steps，且**不得重复**（重复意味着同一步被执行两次，轨迹不可信）；
//! - 事件顺序必须与 plan.steps 顺序**单调不减**（乱序同样判 fail）；
//! - 事件的 `tool` 必须与对应计划步骤的 `tool` 一致（不一致记 `NF-AGENT-005`，说明"计划说要调 A、实际调了 B"）；
//! - 计划里没有事件覆盖的 step 记为 `missing`；`failed` 事件不会让 op 报错（失败是合法轨迹的一部分），
//!   但会让 `verdict=fail`；
//! - 结果 `nf-agent-trace-check/1` 给出 summary 与 issues，便于 UI 逐条展示。

use crate::canonical::digest_value;
use crate::error::{CoreError, OpOutcome};
use crate::ops::usage;
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

fn obj<'a>(value: &'a Value, key: &str) -> Result<&'a serde_json::Map<String, Value>, CoreError> {
    value
        .get(key)
        .and_then(|v| v.as_object())
        .ok_or_else(|| usage(format!("请求缺对象字段 {key}")))
}

fn issue(code: &str, message: String, step_id: Option<&str>) -> Value {
    match step_id {
        Some(id) => json!({"code": code, "message": message, "step_id": id}),
        None => json!({"code": code, "message": message}),
    }
}

pub fn agent_trace_check(req: &Value) -> OpOutcome {
    let plan = obj(req, "plan")?;
    let trace = obj(req, "trace")?;
    let plan_value = Value::Object(plan.clone());
    let trace_value = Value::Object(trace.clone());

    if let Some(first) = validate("nf-agent-trace", &trace_value).first() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!("轨迹不满足 nf-agent-trace/1: {}", first.message))
            .at(first.path.clone()));
    }

    let digest = digest_value(&plan_value)?;
    let declared = trace
        .get("plan_digest")
        .and_then(|v| v.as_str())
        .unwrap_or_default();
    if declared != digest {
        return Err(CoreError::new("NF-E-002").with_message(format!(
            "trace.plan_digest 与计划摘要不一致（计划 {digest}，轨迹 {declared}）"
        )));
    }

    let steps = plan
        .get("steps")
        .and_then(|v| v.as_array())
        .ok_or_else(|| usage("plan.steps 必须是数组"))?;
    let mut order: BTreeMap<String, usize> = BTreeMap::new();
    let mut tools: BTreeMap<String, String> = BTreeMap::new();
    let mut step_ids: Vec<String> = Vec::new();
    for (index, step) in steps.iter().enumerate() {
        let Value::Object(map) = step else {
            return Err(usage(format!("plan.steps[{index}] 必须是 object")));
        };
        let id = map
            .get("id")
            .and_then(|v| v.as_str())
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty())
            .ok_or_else(|| usage(format!("plan.steps[{index}] 缺 id")))?;
        let tool = map
            .get("tool")
            .and_then(|v| v.as_str())
            .unwrap_or_default()
            .to_string();
        order.insert(id.clone(), index);
        tools.insert(id.clone(), tool);
        step_ids.push(id);
    }

    let mut ok = 0u32;
    let mut failed = 0u32;
    let mut skipped = 0u32;
    let mut unexpected = 0u32;
    let mut out_of_order = 0u32;
    let mut tool_mismatch = 0u32;
    let mut issues: Vec<Value> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut last_index: Option<usize> = None;

    let empty: Vec<Value> = Vec::new();
    let events = trace
        .get("events")
        .and_then(|v| v.as_array())
        .unwrap_or(&empty);
    for (index, event) in events.iter().enumerate() {
        let Value::Object(map) = event else {
            return Err(usage(format!("trace.events[{index}] 必须是 object")));
        };
        let step_id = map
            .get("step_id")
            .and_then(|v| v.as_str())
            .unwrap_or_default()
            .to_string();
        let status = map
            .get("status")
            .and_then(|v| v.as_str())
            .unwrap_or_default();
        match status {
            "ok" => ok += 1,
            "failed" => failed += 1,
            "skipped" => skipped += 1,
            other => return Err(usage(format!("trace.events[{index}].status 未知：{other}"))),
        }

        let Some(&position) = order.get(&step_id) else {
            unexpected += 1;
            issues.push(issue(
                "NF-AGENT-001",
                format!("事件引用了计划中不存在的步骤 {step_id}"),
                Some(&step_id),
            ));
            continue;
        };
        if !seen.insert(step_id.clone()) {
            issues.push(issue(
                "NF-AGENT-002",
                format!("步骤 {step_id} 出现多条事件（同一步不应重复执行）"),
                Some(&step_id),
            ));
            continue;
        }
        // 工具交叉校验：计划说调 A、轨迹说调了 B，说明执行与计划不符。
        // 放在重复判定之后，避免同一步的重复事件把同一个工具问题报两遍。
        if let Some(expected) = tools.get(&step_id) {
            let actual = map.get("tool").and_then(|v| v.as_str()).unwrap_or_default();
            if actual != expected {
                tool_mismatch += 1;
                issues.push(issue(
                    "NF-AGENT-005",
                    format!(
                        "步骤 {step_id} 轨迹工具 {actual} 与计划工具 {expected} 不一致"
                    ),
                    Some(&step_id),
                ));
            }
        }
        if let Some(prev) = last_index {
            if position < prev {
                out_of_order += 1;
                issues.push(issue(
                    "NF-AGENT-003",
                    format!("事件顺序与计划顺序不一致：{step_id} 出现在更早的步骤之后"),
                    Some(&step_id),
                ));
            }
        }
        last_index = Some(last_index.map_or(position, |prev| prev.max(position)));
    }

    let mut missing = 0u32;
    for id in &step_ids {
        if !seen.contains(id) {
            missing += 1;
            issues.push(issue("NF-AGENT-004", format!("步骤 {id} 没有执行事件"), Some(id)));
        }
    }

    let verdict = if issues.is_empty() && failed == 0 && missing == 0 {
        "pass"
    } else {
        "fail"
    };
    let result = json!({
        "schema": "nf-agent-trace-check/1",
        "verdict": verdict,
        "summary": {
            "steps": step_ids.len(),
            "ok": ok,
            "failed": failed,
            "skipped": skipped,
            "missing": missing,
            "unexpected": unexpected,
            "out_of_order": out_of_order,
            "tool_mismatch": tool_mismatch,
        },
        "issues": issues,
    });
    if let Some(issue) = validate("nf-agent-trace-check", &result).first() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!(
                "轨迹校验结果不满足 nf-agent-trace-check/1: {}",
                issue.message
            ))
            .at(issue.path.clone()));
    }
    Ok((0, result))
}
