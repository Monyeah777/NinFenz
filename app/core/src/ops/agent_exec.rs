//! D1：只读工具的最小执行器。
//!
//! 这个 op 让 D1 从"只校验手工粘贴的轨迹"变成"真的能产生一条轨迹"，但仍刻意做窄：
//! - 只执行**白名单**里的工具（见 [`READ_ONLY_TOOLS`]），且该工具在能力注册表里没有写能力；
//! - 只执行风险等级 R0/R1 的步骤；R2 及以上一律 blocked（宁可少跑，不放开写与高风险）；
//! - 每步以 `step.args` 作为请求体调用对应 op，成功/失败都写 event；**失败不中断**后续步骤；
//! - 不在白名单的工具记 `blocked` + `NF-EXEC-001`，**不执行、不假装执行**；
//! - 超过步数预算的步骤记 `skipped` + `NF-EXEC-002`；风险过高记 `blocked` + `NF-EXEC-003`；
//! - 重复 step id 记 `blocked` + `NF-EXEC-004`（轨迹不允许同一步多事件）；
//! - 执行失败记 `NF-EXEC-005` 并写 `failed` 事件，后续步骤继续；
//! - 最后用 `agent-trace-check` 自检生成的轨迹，`verdict=pass` 只有零 blocked、零 failed
//!   且自检通过时才成立。
//!
//! 安全边界（重要）：
//! 1. 白名单是**显式常量**，不按名字前缀猜；名单与 `scripts/nf_tools.py` 的 `READ_OPS` 同源思路，
//!    但这里是更小的子集——名单会漂移，新增只读 op 需要手动加进来（这是有意的摩擦）。
//! 2. 能力注册表（`protocol/capabilities.json`）里有写能力的 op **一律拒绝**，即使误加进白名单。
//! 3. 白名单刻意不包含任何带 `out_dir` / 落盘 / 网络参数的 op（如 export、pack-*、import 一族）。
//! 4. 事件时间戳不读系统时钟：由 `start_at_ms`（默认 0）与步序 ×1000 生成，保证可复现。

use crate::canonical::digest_value;
use crate::error::{CoreError, OpOutcome};
use crate::ops::{req_object, usage};
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::BTreeSet;

/// 允许被执行器调用的只读工具（显式白名单，宁少不多）。
/// 允许在显式 grant 下执行的写工具（仍受 R0/R1 与能力注册表约束）。
pub const WRITE_ALLOWLIST: &[&str] = &["assemble", "export"];

pub const READ_ONLY_TOOLS: &[&str] = &[
    "canonical",
    "fulltext-search",
    "agent-plan-check",
    "agent-trace-check",
    "quality-lite",
    "draft-create",
    "draft-block-op",
    "draft-diff",
    "draft-to-spec",
    "variant-build",
    "series-plan",
    "outline-suggest",
    "outline-apply",
    "draft-merge",
    "graph-validate",
    "graph-compile",
    "graph-typecheck",
    "protocol-validate",
    "protocol-render",
    "spec-validate",
    "recipe-compile",
    "recipe-validate",
    "project-validate",
    "zero-slice",
    "plan-replace",
    "budget-check",
];

/// 硬上限：即使计划预算更大，一次执行也不超过这么多步。
const HARD_MAX_STEPS: u64 = 50;

fn issue(code: &str, message: String, step_id: Option<&str>) -> Value {
    match step_id {
        Some(id) => json!({"code": code, "message": message, "step_id": id}),
        None => json!({"code": code, "message": message}),
    }
}

/// 白名单 + 能力注册表双重判定：注册表里有写能力的 op 一律不算只读。
pub fn is_read_only_tool(tool: &str) -> bool {
    READ_ONLY_TOOLS.contains(&tool) && crate::capability::capability_of(tool).is_none()
}

fn is_write_allowed(tool: &str, grant: Option<&Value>) -> bool {
    if !WRITE_ALLOWLIST.contains(&tool) { return false; }
    let Some(grant) = grant else { return false; };
    let Some(cap) = crate::capability::capability_of(tool) else { return false; };
    crate::capability::allows(grant, &cap)
}

fn event(step_id: &str, tool: &str, status: &str, at: u64, error: Option<&str>) -> Value {
    let mut obj = json!({
        "step_id": step_id,
        "tool": tool,
        "status": status,
        "at": at,
    });
    if let Some(message) = error {
        obj["error"] = json!(message);
    }
    obj
}

pub fn agent_plan_execute(req: &Value) -> OpOutcome {
    let plan = req_object(req, "plan")?;
    let plan_value = Value::Object(plan.clone());

    if let Some(first) = validate("nf-agent-plan", &plan_value).first() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!("计划不满足 nf-agent-plan/1: {}", first.message))
            .at(first.path.clone()));
    }

    let start_at = match req.get("start_at_ms") {
        None | Some(Value::Null) => 0u64,
        Some(Value::Number(n)) => n
            .as_u64()
            .ok_or_else(|| usage("start_at_ms 必须是非负整数"))?,
        Some(_) => return Err(usage("start_at_ms 必须是非负整数")),
    };

    let budget_steps = plan
        .get("budget")
        .and_then(|b| b.get("max_steps"))
        .and_then(|v| v.as_u64())
        .unwrap_or(HARD_MAX_STEPS);
    let requested = match req.get("max_steps") {
        None | Some(Value::Null) => budget_steps,
        Some(Value::Number(n)) => n.as_u64().ok_or_else(|| usage("max_steps 必须是正整数"))?,
        Some(_) => return Err(usage("max_steps 必须是正整数")),
    };
    if requested == 0 {
        return Err(usage("max_steps 必须大于 0"));
    }
    let limit = requested.min(budget_steps).min(HARD_MAX_STEPS);

    let empty: Vec<Value> = Vec::new();
    let grant = req.get("grant").filter(|v| v.is_object());
    if let Some(grant) = grant {
        let issues = validate("nf-capability-grant", grant);
        if !issues.is_empty() {
            return Err(CoreError::new("NF-E-002")
                .with_message(format!("grant 不合 nf-capability-grant/1: {}", crate::schema::first_issue_text(&issues)))
                .with_exit(3));
        }
    }

    let steps = plan
        .get("steps")
        .and_then(|v| v.as_array())
        .unwrap_or(&empty);

    let digest = digest_value(&plan_value)?;
    let mut events: Vec<Value> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut executed = 0u64;
    let mut skipped = 0u64;
    let mut blocked = 0u64;

    for (index, step) in steps.iter().enumerate() {
        let map = step
            .as_object()
            .ok_or_else(|| usage(format!("plan.steps[{index}] 必须是 object")))?;
        let step_id = map
            .get("id")
            .and_then(|v| v.as_str())
            .unwrap_or_default()
            .to_string();
        let tool = map
            .get("tool")
            .and_then(|v| v.as_str())
            .unwrap_or_default()
            .to_string();
        let at = start_at + (index as u64) * 1_000;

        if !seen.insert(step_id.clone()) {
            blocked += 1;
            issues.push(issue(
                "NF-EXEC-004",
                format!("步骤 {step_id} 重复，未执行（轨迹不允许同一步多事件）"),
                Some(&step_id),
            ));
            events.push(event(
                &step_id,
                &tool,
                "skipped",
                at,
                Some("重复步骤未执行"),
            ));
            continue;
        }

        if (index as u64) >= limit {
            skipped += 1;
            issues.push(issue(
                "NF-EXEC-002",
                format!("步骤 {step_id} 超出步数预算 {limit}，未执行"),
                Some(&step_id),
            ));
            events.push(event(&step_id, &tool, "skipped", at, Some("超出步数预算")));
            continue;
        }

        if !is_read_only_tool(&tool) && !is_write_allowed(&tool, grant) {
            blocked += 1;
            issues.push(issue(
                "NF-EXEC-001",
                format!("工具 {tool} 不在只读白名单，且没有显式授权"),
                Some(&step_id),
            ));
            events.push(event(
                &step_id,
                &tool,
                "skipped",
                at,
                Some("非只读工具，未执行"),
            ));
            continue;
        }

        let risk = map.get("risk").and_then(|v| v.as_str()).unwrap_or("R4");
        if risk != "R0" && risk != "R1" {
            blocked += 1;
            issues.push(issue(
                "NF-EXEC-003",
                format!("步骤 {step_id} 风险等级 {risk} 高于执行器允许的 R1，未执行"),
                Some(&step_id),
            ));
            events.push(event(
                &step_id,
                &tool,
                "skipped",
                at,
                Some("风险等级过高，未执行"),
            ));
            continue;
        }

        let args = match map.get("args") {
            Some(Value::Object(m)) => Value::Object(m.clone()),
            _ => return Err(usage(format!("plan.steps[{index}].args 必须是 object"))),
        };
        let envelope = crate::ops::dispatch(&tool, &args);
        if envelope.ok {
            executed += 1;
            events.push(event(&step_id, &tool, "ok", at, None));
        } else {
            let detail = envelope
                .error
                .as_ref()
                .map(|e| {
                    format!(
                        "{}: {}",
                        e.get("code").and_then(|v| v.as_str()).unwrap_or("NF-E-002"),
                        e.get("message").and_then(|v| v.as_str()).unwrap_or("")
                    )
                })
                .unwrap_or_else(|| "执行失败".to_string());
            issues.push(issue(
                "NF-EXEC-005",
                format!("步骤 {step_id} 执行失败：{detail}"),
                Some(&step_id),
            ));
            events.push(event(&step_id, &tool, "failed", at, Some(&detail)));
        }
    }

    let trace = json!({
        "schema": "nf-agent-trace/1",
        "plan_digest": digest,
        "events": events,
    });
    let (_code, check) =
        crate::ops::agent_trace::agent_trace_check(&json!({"plan": plan_value, "trace": trace}))?;
    let check_pass = check.get("verdict").and_then(|v| v.as_str()) == Some("pass");
    let failed = check
        .get("summary")
        .and_then(|s| s.get("failed"))
        .and_then(|v| v.as_u64())
        .unwrap_or(0);

    let verdict = if blocked == 0 && failed == 0 && issues.is_empty() && check_pass {
        "pass"
    } else {
        "fail"
    };

    let result = json!({
        "schema": "nf-agent-execute/1",
        "verdict": verdict,
        "trace": trace,
        "summary": {
            "steps": steps.len(),
            "executed": executed,
            "skipped": skipped,
            "blocked": blocked,
            "failed": failed,
        },
        "check": check,
        "issues": issues,
    });
    // 契约自检：结果必须满足 nf-agent-execute/1（与 export/manifest 等同类 op 一致）。
    if let Some(issue) = validate("nf-agent-execute", &result).first() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!(
                "执行结果不满足 nf-agent-execute/1: {}",
                issue.message
            ))
            .at(issue.path.clone()));
    }
    Ok((0, result))
}
