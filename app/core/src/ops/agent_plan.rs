//! D1：执行前先校验计划本身。
//!
//! `agent-trace-check` 只能在拿到轨迹后回头发现计划里的洞；这个 op 让调用方在**执行之前**
//! 就看到问题。语义：
//! - 计划必须满足 `nf-agent-plan/1`（结构或字段不合契约 → `NF-E-002`，不降级）；
//! - 在合规前提上再做语义检查，命中记为 issue，**不硬报错**（与 trace-check 一致，便于 UI 逐条展示）：
//!   `NF-PLAN-001` step id 重复、`NF-PLAN-002` tool 只有空白、`NF-PLAN-003` 预算步数不够、
//!   `NF-PLAN-004` 权限 scope 重复、`NF-PLAN-005` R3 步骤不可逆；
//! - `verdict=pass` 仅当 issues 为空。
//!
//! 已知取舍：schema 的 `scopes.items.enum` 已经把"未知 scope"挡在 `NF-E-002` 之前，所以
//! `NF-PLAN-004` 实际覆盖的是**重复 scope**；没有为了让某个错误码出现而放宽 schema。

use crate::error::{CoreError, OpOutcome};
use crate::ops::usage;
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::BTreeSet;

fn issue(code: &str, message: String, step_id: Option<&str>) -> Value {
    match step_id {
        Some(id) => json!({"code": code, "message": message, "step_id": id}),
        None => json!({"code": code, "message": message}),
    }
}

pub fn agent_plan_check(req: &Value) -> OpOutcome {
    let plan = req
        .get("plan")
        .and_then(|v| v.as_object())
        .ok_or_else(|| usage("请求缺对象字段 plan"))?;
    let plan_value = Value::Object(plan.clone());

    if let Some(first) = validate("nf-agent-plan", &plan_value).first() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!("计划不满足 nf-agent-plan/1: {}", first.message))
            .at(first.path.clone()));
    }

    let empty: Vec<Value> = Vec::new();
    let steps = plan
        .get("steps")
        .and_then(|v| v.as_array())
        .unwrap_or(&empty);

    let mut issues: Vec<Value> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut risky = 0u32;
    let mut irreversible = 0u32;

    for step in steps {
        let Some(map) = step.as_object() else {
            continue;
        };
        let id = map
            .get("id")
            .and_then(|v| v.as_str())
            .unwrap_or_default()
            .to_string();
        if !seen.insert(id.clone()) {
            issues.push(issue(
                "NF-PLAN-001",
                format!("步骤 id {id} 重复（同一步骤只能出现一次）"),
                Some(&id),
            ));
            continue;
        }

        let tool = map
            .get("tool")
            .and_then(|v| v.as_str())
            .unwrap_or_default();
        if tool.trim().is_empty() {
            issues.push(issue(
                "NF-PLAN-002",
                format!("步骤 {id} 的 tool 只有空白，执行时会无从调度"),
                Some(&id),
            ));
        }

        let risk = map.get("risk").and_then(|v| v.as_str()).unwrap_or_default();
        if risk == "R2" || risk == "R3" {
            risky += 1;
        }
        let reversible = map
            .get("reversible")
            .and_then(|v| v.as_bool())
            .unwrap_or(false);
        if !reversible {
            irreversible += 1;
        }
        if risk == "R3" && !reversible {
            issues.push(issue(
                "NF-PLAN-005",
                format!("步骤 {id} 风险为 R3 但标记为不可逆，需要人工确认或拆步"),
                Some(&id),
            ));
        }
    }

    let max_steps = plan
        .get("budget")
        .and_then(|b| b.get("max_steps"))
        .and_then(|v| v.as_u64())
        .unwrap_or(0);
    if (max_steps as usize) < steps.len() {
        issues.push(issue(
            "NF-PLAN-003",
            format!(
                "预算 max_steps={max_steps} 小于步骤数 {}，执行到一半会超预算",
                steps.len()
            ),
            None,
        ));
    }

    let scopes: Vec<String> = plan
        .get("permissions")
        .and_then(|p| p.get("scopes"))
        .and_then(|v| v.as_array())
        .map(|items| {
            items
                .iter()
                .filter_map(|v| v.as_str().map(|s| s.to_string()))
                .collect()
        })
        .unwrap_or_default();
    let mut scope_seen: BTreeSet<String> = BTreeSet::new();
    for scope in &scopes {
        if !scope_seen.insert(scope.clone()) {
            issues.push(issue(
                "NF-PLAN-004",
                format!("权限 scope {scope} 重复声明"),
                None,
            ));
        }
    }

    let verdict = if issues.is_empty() { "pass" } else { "fail" };
    let result = json!({
        "schema": "nf-agent-plan-check/1",
        "verdict": verdict,
        "summary": {
            "steps": steps.len(),
            "risky": risky,
            "irreversible": irreversible,
            "scopes": scopes.len(),
        },
        "issues": issues,
    });
    if let Some(issue) = validate("nf-agent-plan-check", &result).first() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!(
                "计划校验结果不满足 nf-agent-plan-check/1: {}",
                issue.message
            ))
            .at(issue.path.clone()));
    }
    Ok((0, result))
}
