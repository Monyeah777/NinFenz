//! agent-trace-check：D1 的地基——用白箱计划校验一条执行轨迹。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::{json, Value};

fn plan() -> Value {
    json!({
        "schema": "nf-agent-plan/1",
        "id": "ap_demo",
        "goal": "给草稿补一段引言",
        "mode": "co_pilot",
        "steps": [
            {"id": "s1", "tool": "draft-diff", "args": {}, "effect": "read", "risk": "R0", "reversible": true},
            {"id": "s2", "tool": "draft-block-op", "args": {}, "effect": "write", "risk": "R1", "reversible": true},
            {"id": "s3", "tool": "quality-lite", "args": {}, "effect": "read", "risk": "R0", "reversible": true}
        ],
        "budget": {"max_steps": 3, "max_tokens": 1000, "max_seconds": 60},
        "permissions": {"profile": "co_pilot", "scopes": ["draft"]},
        "status": "planned"
    })
}

fn digest(plan: &Value) -> String {
    nf_app_core::canonical::digest_value(plan).expect("digest")
}

fn trace(plan: &Value, events: Value) -> Value {
    json!({"schema": "nf-agent-trace/1", "plan_digest": digest(plan), "events": events})
}

/// 计划里每个步骤对应的工具（与 `plan()` 保持一致），避免测试自己写出不一致的轨迹。
fn tool_for(step: &str) -> &'static str {
    match step {
        "s1" => "draft-diff",
        "s2" => "draft-block-op",
        "s3" => "quality-lite",
        _ => "x",
    }
}

fn event(step: &str, status: &str) -> Value {
    event_tool(step, tool_for(step), status)
}

fn event_tool(step: &str, tool: &str, status: &str) -> Value {
    json!({"step_id": step, "tool": tool, "status": status, "at": 1700000000000u64})
}

#[test]
fn result_must_satisfy_trace_check_schema() {
    let plan = plan();
    let out = run_ok(
        "agent-trace-check",
        &json!({"plan": plan, "trace": trace(&plan, json!([event("s1","ok"), event("s2","ok"), event("s3","ok")]))}),
    );
    // 结果必须满足 nf-agent-trace-check/1（自检通过才会返回）。
    let mut broken = out.clone();
    broken["summary"]
        .as_object_mut()
        .expect("summary 是对象")
        .remove("tool_mismatch");
    let issues = nf_app_core::schema::validate("nf-agent-trace-check", &broken);
    assert!(
        issues.iter().any(|i| i.path.contains("tool_mismatch")),
        "删除 summary.tool_mismatch 必须被判违规：{issues:?}"
    );
}

#[test]
fn all_ok_passes() {
    let plan = plan();
    let out = run_ok(
        "agent-trace-check",
        &json!({"plan": plan, "trace": trace(&plan, json!([event("s1","ok"), event("s2","ok"), event("s3","ok")]))}),
    );
    assert_eq!(out["schema"], "nf-agent-trace-check/1");
    assert_eq!(out["verdict"], "pass");
    let s = &out["summary"];
    assert_eq!(s["steps"], 3);
    assert_eq!(s["ok"], 3);
    assert_eq!(s["failed"], 0);
    assert_eq!(s["missing"], 0);
    assert_eq!(out["issues"].as_array().unwrap().len(), 0);
}

#[test]
fn failed_event_fails_verdict_but_not_op() {
    let plan = plan();
    let out = run_ok(
        "agent-trace-check",
        &json!({"plan": plan, "trace": trace(&plan, json!([event("s1","ok"), event("s2","failed"), event("s3","skipped")]))}),
    );
    assert_eq!(out["verdict"], "fail");
    assert_eq!(out["summary"]["failed"], 1);
    assert_eq!(out["summary"]["skipped"], 1);
}

#[test]
fn missing_step_is_counted() {
    let plan = plan();
    let out = run_ok(
        "agent-trace-check",
        &json!({"plan": plan, "trace": trace(&plan, json!([event("s1","ok")]))}),
    );
    assert_eq!(out["verdict"], "fail");
    assert_eq!(out["summary"]["missing"], 2);
    let issues = out["issues"].as_array().unwrap();
    assert!(issues.iter().any(|i| i["code"] == "NF-AGENT-004"));
}

#[test]
fn duplicate_and_out_of_order_are_reported() {
    let plan = plan();
    let out = run_ok(
        "agent-trace-check",
        &json!({"plan": plan, "trace": trace(&plan, json!([event("s2","ok"), event("s1","ok"), event("s2","ok")]))}),
    );
    assert_eq!(out["verdict"], "fail");
    assert_eq!(out["summary"]["out_of_order"], 1);
    let issues = out["issues"].as_array().unwrap();
    assert!(issues.iter().any(|i| i["code"] == "NF-AGENT-003"));
    assert!(issues.iter().any(|i| i["code"] == "NF-AGENT-002"));
}

#[test]
fn digest_mismatch_is_rejected() {
    let plan = plan();
    let bad = json!({
        "schema": "nf-agent-trace/1",
        "plan_digest": "b".repeat(64),
        "events": [event("s1","ok")]
    });
    run_err(
        "agent-trace-check",
        &json!({"plan": plan, "trace": bad}),
        3,
        "NF-E-002",
    );
}

#[test]
fn unknown_step_id_is_unexpected() {
    let plan = plan();
    let out = run_ok(
        "agent-trace-check",
        &json!({"plan": plan, "trace": trace(&plan, json!([event("s9","ok")]))}),
    );
    assert_eq!(out["verdict"], "fail");
    assert_eq!(out["summary"]["unexpected"], 1);
}

#[test]
fn matching_tools_produce_no_tool_issue() {
    let plan = plan();
    let out = run_ok(
        "agent-trace-check",
        &json!({"plan": plan, "trace": trace(&plan, json!([event("s1","ok"), event("s2","ok"), event("s3","ok")]))}),
    );
    assert_eq!(out["verdict"], "pass");
    assert_eq!(out["summary"]["tool_mismatch"], 0);
    let issues = out["issues"].as_array().unwrap();
    assert!(!issues.iter().any(|i| i["code"] == "NF-AGENT-005"));
}

#[test]
fn tool_mismatch_is_counted_and_fails() {
    let plan = plan();
    let out = run_ok(
        "agent-trace-check",
        &json!({"plan": plan, "trace": trace(&plan, json!([
            event("s1","ok"),
            event_tool("s2", "quality-lite", "ok"),
            event("s3","ok")
        ]))}),
    );
    assert_eq!(out["verdict"], "fail");
    assert_eq!(out["summary"]["tool_mismatch"], 1);
    let issues = out["issues"].as_array().unwrap();
    let mismatch = issues
        .iter()
        .find(|i| i["code"] == "NF-AGENT-005")
        .expect("应有 NF-AGENT-005");
    assert_eq!(mismatch["step_id"], "s2");
    let message = mismatch["message"].as_str().unwrap_or_default();
    assert!(message.contains("quality-lite"), "message={message}");
    assert!(message.contains("draft-block-op"), "message={message}");
}

fn trace_v2(plan: &Value, events: Value) -> Value {
    json!({"schema": "nf-agent-trace/2", "plan_digest": digest(plan), "events": events})
}

fn v2_event(step: &str, status: &str) -> Value {
    json!({"type": "tool_result", "at": 0, "step_id": step, "tool": tool_for(step), "status": status})
}

#[test]
fn v2_tool_results_pass() {
    let plan = plan();
    let out = run_ok(
        "agent-trace-check",
        &json!({"plan": plan, "trace": trace_v2(&plan, json!([
            {"type": "plan_created", "at": 0},
            v2_event("s1", "ok"),
            v2_event("s2", "ok"),
            v2_event("s3", "ok")
        ]))}),
    );
    assert_eq!(out["verdict"], "pass");
    assert_eq!(out["summary"]["missing"], 0);
}

#[test]
fn v2_step_start_alone_is_missing() {
    let plan = plan();
    let out = run_ok(
        "agent-trace-check",
        &json!({"plan": plan, "trace": trace_v2(&plan, json!([
            {"type": "step_start", "at": 0, "step_id": "s1", "tool": "draft-diff"}
        ]))}),
    );
    assert_eq!(out["verdict"], "fail");
    assert_eq!(out["summary"]["missing"], 3);
}

#[test]
fn v2_tool_result_requires_tool_and_status() {
    let plan = plan();
    let bad = trace_v2(
        &plan,
        json!([{"type": "tool_result", "at": 0, "step_id": "s1"}]),
    );
    run_err(
        "agent-trace-check",
        &json!({"plan": plan, "trace": bad}),
        2,
        "NF-E-003",
    );
}

#[test]
fn v2_unknown_event_type_is_rejected_by_schema() {
    let plan = plan();
    let bad = trace_v2(&plan, json!([{"type": "chat", "at": 0}]));
    run_err(
        "agent-trace-check",
        &json!({"plan": plan, "trace": bad}),
        3,
        "NF-E-002",
    );
}
