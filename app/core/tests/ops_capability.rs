//! D3：能力授权判定（默认拒绝、denied 优先、只读会话、未知能力 fail-closed）。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::{json, Value};

fn grant(granted: Vec<&str>, denied: Vec<&str>) -> Value {
    json!({
        "schema": "nf-capability-grant/1",
        "session": "s-1",
        "actor": {"kind": "human", "id": "author"},
        "granted": granted,
        "denied": denied
    })
}

#[test]
fn explicit_grant_allows() {
    let out = run_ok(
        "cap-check",
        &json!({"grant": grant(vec!["export"], vec![]),
                                          "capability": "export"}),
    );
    assert_eq!(out["allowed"], true);
    assert!(out["reason"].as_str().unwrap().contains("授予"));
    assert_eq!(out["registry_version"], "cap-v1");
}

#[test]
fn empty_grant_denies_by_default() {
    let env = run_err(
        "cap-check",
        &json!({"grant": grant(vec![], vec![]),
                                           "capability": "export"}),
        1,
        "NF-AUTH-001",
    );
    let msg = env.error.unwrap()["message"].as_str().unwrap().to_string();
    assert!(msg.contains("未授予"), "{msg}");
}

#[test]
fn explicit_deny_beats_grant() {
    let env = run_err(
        "cap-check",
        &json!({"grant": grant(vec!["export"], vec!["export"]),
                                           "capability": "export"}),
        1,
        "NF-AUTH-001",
    );
    let msg = env.error.unwrap()["message"].as_str().unwrap().to_string();
    assert!(msg.contains("收回"), "被显式收回要说清楚：{msg}");
}

#[test]
fn wildcard_grants_everything_but_deny_still_wins() {
    run_ok(
        "cap-check",
        &json!({"grant": grant(vec!["*"], vec![]), "capability": "run"}),
    );
    run_err(
        "cap-check",
        &json!({"grant": grant(vec!["*"], vec!["run"]), "capability": "run"}),
        1,
        "NF-AUTH-001",
    );
}

#[test]
fn read_only_session_cannot_write() {
    let mut g = grant(vec!["*"], vec![]);
    g["read_only"] = json!(true);
    run_err(
        "cap-check",
        &json!({"grant": g.clone(), "capability": "export"}),
        1,
        "NF-AUTH-001",
    );
    // 只读能力本身不受影响
    run_ok("cap-check", &json!({"grant": g, "capability": "read"}));
}

#[test]
fn unknown_capability_is_usage_error() {
    run_err(
        "cap-check",
        &json!({"grant": grant(vec!["*"], vec![]),
                                 "capability": "root-shell"}),
        2,
        "NF-E-003",
    );
}

#[test]
fn invalid_grant_is_schema_error() {
    let mut g = grant(vec!["export"], vec![]);
    g.as_object_mut().unwrap().remove("session");
    run_err(
        "cap-check",
        &json!({"grant": g, "capability": "export"}),
        3,
        "NF-E-002",
    );
}

#[test]
fn capability_list_is_registry_backed() {
    let out = run_ok("capability-list", &json!({}));
    assert_eq!(out["schema"], "nf-capabilities/1");
    assert_eq!(out["version"], "cap-v1");
    let caps: Vec<&str> = out["capabilities"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v.as_str().unwrap())
        .collect();
    for need in [
        "run", "export", "import", "pack", "trust", "evidence", "audit", "edit", "ccos",
    ] {
        assert!(caps.contains(&need), "缺能力 {need}：{caps:?}");
    }
    let ops = out["ops"].as_array().unwrap();
    assert!(ops
        .iter()
        .any(|o| o["op"] == "assemble-run" && o["capability"] == "run"));
}
