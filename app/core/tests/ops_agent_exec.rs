//! agent-plan-execute：只读工具的最小执行器。
//!
//! 重点证明四件事：只读步骤真的执行并入轨迹、非白名单/高风险步骤被 blocked 且**不执行**、
//! 单步失败不中断后续、生成的轨迹能通过 `agent-trace-check` 自检。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::{json, Value};

fn draft() -> Value {
    json!({
        "schema": "nf-draft/1",
        "id": "d_01",
        "title": "测试草稿",
        "lang": "zh",
        "blocks": [
            {"id": "b_01", "type": "paragraph", "text": "第一段"}
        ],
        "digest": "0".repeat(64)
    })
}

fn plan(steps: Value, max_steps: u64) -> Value {
    json!({
        "schema": "nf-agent-plan/1",
        "id": "ap_exec",
        "goal": "跑一遍只读步骤",
        "mode": "co_pilot",
        "steps": steps,
        "budget": {"max_steps": max_steps, "max_tokens": 1000, "max_seconds": 60},
        "permissions": {"profile": "co_pilot", "scopes": ["draft"]},
        "status": "planned"
    })
}

fn step(id: &str, tool: &str, args: Value, risk: &str) -> Value {
    json!({
        "id": id,
        "tool": tool,
        "args": args,
        "effect": "read",
        "risk": risk,
        "reversible": true
    })
}

fn issue_codes(out: &Value) -> Vec<String> {
    out["issues"]
        .as_array()
        .unwrap()
        .iter()
        .filter_map(|i| i["code"].as_str().map(|s| s.to_string()))
        .collect()
}

fn statuses(out: &Value) -> Vec<String> {
    out["trace"]["events"]
        .as_array()
        .unwrap()
        .iter()
        .map(|e| e["status"].as_str().unwrap_or("").to_string())
        .collect()
}

#[test]
fn read_only_steps_execute_and_trace_passes_check() {
    let out = run_ok(
        "agent-plan-execute",
        &json!({"plan": plan(
            json!([
                step("s1", "canonical", json!({"value": {"a": 1}}), "R0"),
                step("s2", "quality-lite", json!({"draft": draft()}), "R1")
            ]),
            5
        )}),
    );
    assert_eq!(out["schema"], "nf-agent-execute/1");
    assert_eq!(out["verdict"], "pass");
    assert_eq!(out["summary"]["executed"], 2);
    assert_eq!(out["summary"]["blocked"], 0);
    assert_eq!(statuses(&out), vec!["ok", "ok"]);
    // 自检：生成的轨迹必须能通过 agent-trace-check
    assert_eq!(out["check"]["verdict"], "pass");
    assert_eq!(out["check"]["summary"]["missing"], 0);
    // 时间戳可复现：0 与 1000
    assert_eq!(out["trace"]["events"][0]["at"], 0);
    assert_eq!(out["trace"]["events"][1]["at"], 1000);
    assert_eq!(out["issues"].as_array().unwrap().len(), 0);
}

#[test]
fn write_tool_is_blocked_and_never_executes() {
    let dir = tmpdir("agent_exec_write");
    let out = run_ok(
        "agent-plan-execute",
        &json!({"plan": plan(
            json!([
                step(
                    "s1",
                    "export",
                    json!({"format": "md", "markdown": "# x", "title": "t", "out_dir": dir.join("out").to_string_lossy()}),
                    "R1"
                )
            ]),
            5
        )}),
    );
    assert_eq!(out["verdict"], "fail");
    assert_eq!(out["summary"]["executed"], 0);
    assert_eq!(out["summary"]["blocked"], 1);
    assert_eq!(statuses(&out), vec!["skipped"]);
    assert!(issue_codes(&out).contains(&"NF-EXEC-001".to_string()));
    // 关键安全断言：写 op 根本没被调用——目录不存在
    assert!(!dir.join("out").exists(), "写工具不应被执行");
}

#[test]
fn failed_step_is_recorded_but_later_steps_still_run() {
    let out = run_ok(
        "agent-plan-execute",
        &json!({"plan": plan(
            json!([
                step("s1", "canonical", json!({}), "R0"),
                step("s2", "canonical", json!({"value": {"b": 2}}), "R0")
            ]),
            5
        )}),
    );
    assert_eq!(out["verdict"], "fail");
    assert_eq!(out["summary"]["executed"], 1);
    assert_eq!(out["summary"]["failed"], 1);
    assert_eq!(statuses(&out), vec!["failed", "ok"]);
    assert!(issue_codes(&out).contains(&"NF-EXEC-005".to_string()));
    // 失败事件带可读原因，且自检仍能跑通（failed 不进 missing）
    assert!(out["trace"]["events"][0]["error"].is_string());
    assert_eq!(out["check"]["summary"]["missing"], 0);
}

#[test]
fn risky_step_is_blocked() {
    let out = run_ok(
        "agent-plan-execute",
        &json!({"plan": plan(
            json!([step("s1", "canonical", json!({"value": {}}), "R2")]),
            5
        )}),
    );
    assert_eq!(out["summary"]["executed"], 0);
    assert_eq!(out["summary"]["blocked"], 1);
    assert!(issue_codes(&out).contains(&"NF-EXEC-003".to_string()));
}

#[test]
fn steps_beyond_budget_are_skipped() {
    let out = run_ok(
        "agent-plan-execute",
        &json!({"plan": plan(
            json!([
                step("s1", "canonical", json!({"value": 1}), "R0"),
                step("s2", "canonical", json!({"value": 2}), "R0"),
                step("s3", "canonical", json!({"value": 3}), "R0")
            ]),
            2
        )}),
    );
    assert_eq!(out["summary"]["executed"], 2);
    assert_eq!(out["summary"]["skipped"], 1);
    assert_eq!(statuses(&out), vec!["ok", "ok", "skipped"]);
    assert!(issue_codes(&out).contains(&"NF-EXEC-002".to_string()));
}

#[test]
fn duplicate_step_id_is_blocked_without_second_event() {
    let out = run_ok(
        "agent-plan-execute",
        &json!({"plan": plan(
            json!([
                step("s1", "canonical", json!({"value": 1}), "R0"),
                step("s1", "canonical", json!({"value": 2}), "R0")
            ]),
            5
        )}),
    );
    assert_eq!(out["summary"]["executed"], 1);
    assert_eq!(out["summary"]["blocked"], 1);
    assert!(issue_codes(&out).contains(&"NF-EXEC-004".to_string()));
}

#[test]
fn whitelist_entries_are_all_dispatchable() {
    // 防漂移：白名单里写错的 op 名会让执行器"看起来能跑"但永远失败。
    for tool in nf_app_core::ops::agent_exec::READ_ONLY_TOOLS {
        let env = dispatch(tool, &json!({}));
        if let Some(err) = env.error.as_ref() {
            let message = err["message"].as_str().unwrap_or("");
            assert!(
                !message.contains("未知 op"),
                "白名单里的 {tool} 不是已注册 op：{message}"
            );
        }
    }
}

#[test]
fn whitelist_and_capability_registry_are_disjoint() {
    // 双重判定的另一半：白名单里若混进写 op，能力注册表必须能挡住。
    for tool in nf_app_core::ops::agent_exec::READ_ONLY_TOOLS {
        assert!(
            nf_app_core::capability::capability_of(tool).is_none(),
            "{tool} 在能力注册表里有写能力，不能算只读"
        );
        assert!(nf_app_core::ops::agent_exec::is_read_only_tool(tool));
    }
    assert!(!nf_app_core::ops::agent_exec::is_read_only_tool("export"));
    assert!(!nf_app_core::ops::agent_exec::is_read_only_tool("import"));
    assert!(!nf_app_core::ops::agent_exec::is_read_only_tool(
        "agent-plan-execute"
    ));
}

#[test]
fn invalid_plan_is_a_hard_error() {
    let bad = json!({"schema": "nf-agent-plan/1", "id": "ap_x", "goal": "g", "mode": "co_pilot",
        "steps": [], "budget": {"max_steps": 1, "max_tokens": 1, "max_seconds": 1},
        "permissions": {"profile": "co_pilot", "scopes": ["draft"]}, "status": "planned"});
    run_err("agent-plan-execute", &json!({"plan": bad}), 3, "NF-E-002");
}

/// 契约强度：真实结果必须过 nf-agent-execute/1 自检；把必需字段改坏后必须被拒。
#[test]
fn result_must_satisfy_execute_schema() {
    let out = run_ok(
        "agent-plan-execute",
        &json!({"plan": plan(
            json!([step("s1", "canonical", json!({"value": {"a": 1}}), "R0")]),
            3
        )}),
    );
    assert!(
        nf_app_core::schema::validate("nf-agent-execute", &out).is_empty(),
        "真实执行结果必须满足 nf-agent-execute/1"
    );

    let mut broken = out.clone();
    broken["summary"].as_object_mut().unwrap().remove("failed");
    let issues = nf_app_core::schema::validate("nf-agent-execute", &broken);
    assert!(
        !issues.is_empty(),
        "缺 summary.failed 必须被判违规（否则 schema 没有约束力）"
    );
}

#[test]
fn granted_write_tool_executes() {
    let dir = tmpdir("agent_exec_granted_export");
    std::fs::create_dir_all(dir.join("out")).unwrap();
    let out = run_ok(
        "agent-plan-execute",
        &json!({
            "grant": {
                "schema": "nf-capability-grant/1",
                "session": "s-grant",
                "actor": {"kind": "ai", "id": "ccos"},
                "granted": ["export"],
                "denied": []
            },
            "plan": plan(
                json!([{
                    "id": "s1", "tool": "export",
                    "args": {"format": "md", "markdown": "# granted", "title": "t", "out_dir": dir.join("out").to_string_lossy()},
                    "effect": "write", "risk": "R1", "reversible": true
                }]),
                5
            )
        }),
    );
    assert_eq!(out["verdict"], "pass", "{}", out);
    assert_eq!(out["summary"]["executed"], 1);
    assert!(dir.join("out").exists(), "授权写工具应执行");
}
