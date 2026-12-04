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

fn event(step: &str, status: &str) -> Value {
    json!({"step_id": step, "tool": "x", "status": status, "at": 1700000000000u64})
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
    run_err("agent-trace-check", &json!({"plan": plan, "trace": bad}), 3, "NF-E-002");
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
