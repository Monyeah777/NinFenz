//! agent-plan-check：执行前先校验计划本身。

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
            {"id": "s3", "tool": "quality-lite", "args": {}, "effect": "read", "risk": "R2", "reversible": true}
        ],
        "budget": {"max_steps": 5, "max_tokens": 1000, "max_seconds": 60},
        "permissions": {"profile": "co_pilot", "scopes": ["draft", "library"]},
        "status": "planned"
    })
}

fn with_steps(steps: Value) -> Value {
    let mut p = plan();
    p["steps"] = steps;
    p
}

fn issue_codes(out: &Value) -> Vec<String> {
    out["issues"]
        .as_array()
        .unwrap()
        .iter()
        .filter_map(|i| i["code"].as_str().map(|s| s.to_string()))
        .collect()
}

#[test]
fn well_formed_plan_passes() {
    let out = run_ok("agent-plan-check", &json!({"plan": plan()}));
    assert_eq!(out["schema"], "nf-agent-plan-check/1");
    assert_eq!(out["verdict"], "pass");
    let s = &out["summary"];
    assert_eq!(s["steps"], 3);
    assert_eq!(s["risky"], 1);
    assert_eq!(s["irreversible"], 0);
    assert_eq!(s["scopes"], 2);
    assert!(out["issues"].as_array().unwrap().is_empty());
}

#[test]
fn duplicate_step_id_is_reported() {
    let steps = json!([
        {"id": "s1", "tool": "draft-diff", "args": {}, "effect": "read", "risk": "R0", "reversible": true},
        {"id": "s1", "tool": "quality-lite", "args": {}, "effect": "read", "risk": "R0", "reversible": true}
    ]);
    let out = run_ok("agent-plan-check", &json!({"plan": with_steps(steps)}));
    assert_eq!(out["verdict"], "fail");
    assert!(issue_codes(&out).contains(&"NF-PLAN-001".to_string()));
}

#[test]
fn blank_tool_is_reported() {
    let steps = json!([
        {"id": "s1", "tool": "   ", "args": {}, "effect": "read", "risk": "R0", "reversible": true}
    ]);
    let out = run_ok("agent-plan-check", &json!({"plan": with_steps(steps)}));
    assert_eq!(out["verdict"], "fail");
    assert!(issue_codes(&out).contains(&"NF-PLAN-002".to_string()));
}

#[test]
fn budget_smaller_than_steps_is_reported() {
    let mut p = plan();
    p["budget"]["max_steps"] = json!(2);
    let out = run_ok("agent-plan-check", &json!({"plan": p}));
    assert_eq!(out["verdict"], "fail");
    assert!(issue_codes(&out).contains(&"NF-PLAN-003".to_string()));
}

#[test]
fn duplicate_scope_is_reported() {
    let mut p = plan();
    p["permissions"]["scopes"] = json!(["draft", "draft"]);
    let out = run_ok("agent-plan-check", &json!({"plan": p}));
    assert_eq!(out["verdict"], "fail");
    assert!(issue_codes(&out).contains(&"NF-PLAN-004".to_string()));
}

#[test]
fn r3_irreversible_is_reported() {
    let steps = json!([
        {"id": "s1", "tool": "export", "args": {}, "effect": "write", "risk": "R3", "reversible": false}
    ]);
    let out = run_ok("agent-plan-check", &json!({"plan": with_steps(steps)}));
    assert_eq!(out["verdict"], "fail");
    assert_eq!(out["summary"]["irreversible"], 1);
    assert!(issue_codes(&out).contains(&"NF-PLAN-005".to_string()));
}

#[test]
fn result_must_satisfy_plan_check_schema() {
    let out = run_ok("agent-plan-check", &json!({"plan": plan()}));
    let issues = nf_app_core::schema::validate("nf-agent-plan-check", &out);
    assert!(issues.is_empty(), "真实结果必须过 schema: {:?}", issues);

    // 删一个 summary 字段后必须被判违规（证明自检不是空跑）
    let mut broken = out.clone();
    broken["summary"]
        .as_object_mut()
        .expect("summary")
        .remove("irreversible");
    let issues = nf_app_core::schema::validate("nf-agent-plan-check", &broken);
    assert!(!issues.is_empty(), "缺 summary.irreversible 必须被判违规");
}

#[test]
fn schema_violation_is_hard_error() {
    let mut p = plan();
    p["steps"] = json!([]);
    let env = run_err("agent-plan-check", &json!({"plan": p}), 3, "NF-E-002");
    assert!(env.result.is_none());
}
