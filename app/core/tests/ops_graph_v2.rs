//! 0.4 P0：graph/2 与 plan/2（人机协同执行器契约）。
//!
//! 覆盖：
//! - graph/2 结构：operation 节点必须带白名单内的 op（NF-ASM-007），gate 节点必须带
//!   prompt + block_on（NF-ASM-006）；
//! - graph-compile 编译出 plan/2：每 step 显式 executor、effects 取工具清单、
//!   inputs_digest 为 64 位十六进制、顶层 provenance（graph_digest/parent_digest/revision/author）；
//! - v1 行为不变：同一 fixtures::graph() 仍编译成 plan/1 且无 provenance。

#[path = "common/mod.rs"]
mod common;

use common::*;
use nf_app_core::fixtures;
use serde_json::{json, Value};

fn graph_v2() -> Value {
    json!({
        "schema": "nf-pipeline-graph/2",
        "id": "demo-pipeline-v2",
        "version": "2.0.0",
        "title": "演示管线 v2",
        "mode": "pro",
        "nodes": [
            {"id": "N01", "kind": "stage", "title": "输入", "ports": {"in": [], "out": ["text"]}},
            {"id": "N02", "kind": "module", "title": "大纲",
             "module_ref": {"id": "mod-outline", "version": "1.0.0"},
             "ports": {"in": ["text"], "out": ["outline"]}},
            {"id": "N03", "kind": "operation", "title": "编译提示词", "op": "prompt-compile",
             "params": {"style": "冷静"}, "ports": {"in": ["outline"], "out": ["prompt"]}},
            {"id": "N04", "kind": "gate", "title": "人工确认",
             "gate": {"prompt": "确认提示词可用？", "block_on": "always"},
             "ports": {"in": ["prompt"], "out": ["prompt"]}}
        ],
        "edges": [
            {"id": "E01", "from": "N01", "to": "N02", "from_port": "text", "to_port": "text", "type": "data"},
            {"id": "E02", "from": "N02", "to": "N03", "from_port": "outline", "to_port": "outline", "type": "data"},
            {"id": "E03", "from": "N03", "to": "N04", "from_port": "prompt", "to_port": "prompt", "type": "data"}
        ],
        "weights": {"N01": 30, "N02": 40, "N03": 20, "N04": 10},
        "params": {"tone": "冷静"},
        "settings": {"required_stages": ["N01"], "seed": 42,
                     "budget": {"max_tokens": 1000, "max_chars": 4000}}
    })
}

#[test]
fn graph_v2_validates() {
    let r = run_ok("graph-validate", &json!({"graph": graph_v2()}));
    assert_eq!(r["verdict"], "pass", "v2 图应通过：{r}");
    assert_eq!(r["summary"]["error"], 0);
}

#[test]
fn graph_v2_operation_op_must_be_whitelisted() {
    let mut g = graph_v2();
    g["nodes"][2]["op"] = json!("not-a-real-op");
    let env = run_err("graph-validate", &json!({"graph": g}), 1, "NF-ASM-007");
    let issues = env.result.unwrap()["issues"].clone();
    assert!(issues
        .as_array()
        .unwrap()
        .iter()
        .any(|i| i["code"] == "NF-ASM-007"));
}

#[test]
fn graph_v2_gate_block_on_is_schema_required() {
    // gate 对象在场但缺 block_on：结构面先红（schema → NF-GRF-001），核心再补语义面。
    let mut g = graph_v2();
    g["nodes"][3]["gate"] = json!({"prompt": "确认？"});
    let env = run_err("graph-validate", &json!({"graph": g}), 1, "NF-GRF-001");
    assert!(env.result.unwrap()["issues"]
        .as_array()
        .unwrap()
        .iter()
        .any(|i| i["message"].as_str().unwrap_or("").contains("block_on")));
}

#[test]
fn graph_v2_gate_node_without_gate_object_rejected() {
    // schema 允许 gate 字段缺省（Rust 侧无 if/then），由核心判 NF-ASM-006。
    let mut g = graph_v2();
    g["nodes"][3].as_object_mut().unwrap().remove("gate");
    let env = run_err("graph-validate", &json!({"graph": g}), 1, "NF-ASM-006");
    assert!(env.result.unwrap()["issues"]
        .as_array()
        .unwrap()
        .iter()
        .any(|i| i["code"] == "NF-ASM-006"));
}

#[test]
fn graph_v2_operation_without_op_rejected() {
    let mut g = graph_v2();
    g["nodes"][2].as_object_mut().unwrap().remove("op");
    let env = run_err("graph-validate", &json!({"graph": g}), 1, "NF-ASM-006");
    assert_eq!(env.result.unwrap()["verdict"], "fail");
}

#[test]
fn graph_compile_v2_emits_plan_v2() {
    let plan = run_ok("graph-compile", &json!({"graph": graph_v2()}));
    assert_eq!(plan["schema"], "nf-assembly-plan/2");
    let prov = &plan["provenance"];
    assert_eq!(prov["revision"], 0);
    assert_eq!(prov["parent_digest"], "");
    assert_eq!(prov["author"], "ai");
    assert_eq!(prov["graph_digest"].as_str().unwrap().len(), 64);

    let steps = plan["steps"].as_array().unwrap();
    assert_eq!(steps.len(), 3, "module/operation/gate 各一步：{steps:?}");
    assert_eq!(steps[0]["executor"], "module");
    assert_eq!(steps[0]["module"], "mod-outline");
    assert_eq!(steps[1]["executor"], "operation");
    assert_eq!(steps[1]["outputs"][0], "prompt");
    assert_eq!(steps[1]["inputs_digest"].as_str().unwrap().len(), 64);
    // prompt-compile 在工具清单里是只读 op → effects 必须是 none
    assert_eq!(steps[1]["effects"][0]["kind"], "none");
    assert_eq!(steps[2]["executor"], "gate");
    assert_eq!(steps[2]["gate"]["block_on"], "always");
}

#[test]
fn graph_compile_v1_unchanged() {
    let plan = run_ok("graph-compile", &json!({"graph": fixtures::graph()}));
    assert_eq!(plan["schema"], "nf-assembly-plan/1");
    assert!(
        plan.get("provenance").is_none(),
        "v1 计划不得凭空多出 provenance"
    );
    assert!(plan["steps"]
        .as_array()
        .unwrap()
        .iter()
        .all(|s| s.get("executor").is_none()));
}

#[test]
fn graph_compile_v2_default_granularity() {
    let plan = run_ok("graph-compile", &json!({"graph": graph_v2()}));
    let g = &plan["granularity"];
    assert_eq!(g["module"], true, "module 层默认开");
    assert_eq!(g["paragraph"], false, "paragraph 层默认关");
    assert_eq!(g["slot"], false, "slot 层默认关");
}

#[test]
fn graph_compile_v2_granularity_changes_digest() {
    let a = run_ok("graph-compile", &json!({"graph": graph_v2()}));
    let b = run_ok(
        "graph-compile",
        &json!({"graph": graph_v2(), "granularity": {"module": true, "paragraph": true, "slot": false}}),
    );
    assert_eq!(b["granularity"]["paragraph"], true);
    assert_ne!(
        a["digest"], b["digest"],
        "粒度进 digest：两次计划摘要必须不同"
    );
}

#[test]
fn graph_compile_v2_granularity_unknown_key_rejected() {
    run_err(
        "graph-compile",
        &json!({"graph": graph_v2(), "granularity": {"module": true, "sentence": true}}),
        2,
        "NF-E-003",
    );
}

#[test]
fn graph_compile_v1_has_no_granularity() {
    let plan = run_ok("graph-compile", &json!({"graph": fixtures::graph()}));
    assert_eq!(plan["schema"], "nf-assembly-plan/1");
    assert!(
        plan.get("granularity").is_none(),
        "v1 计划不得凭空多出 granularity"
    );
}

// --- C2：召回/排序版本随计划走 ---

#[test]
fn ranker_version_is_recorded_in_plan_settings() {
    let plain = run_ok("graph-compile", &json!({"graph": graph_v2()}));
    assert_eq!(plain["schema"], "nf-assembly-plan/2");
    assert!(
        plain["settings"].get("ranker_version").is_none(),
        "未传就不该凭空写"
    );

    let with_ranker = run_ok(
        "graph-compile",
        &json!({"graph": graph_v2(),
                                                      "ranker_version": "ranker-v0"}),
    );
    assert_eq!(with_ranker["settings"]["ranker_version"], "ranker-v0");
    assert_ne!(
        with_ranker["digest"], plain["digest"],
        "ranker_version 进了 settings 就必须进摘要（否则两个来源不同的计划同摘要）"
    );
}

#[test]
fn bad_ranker_version_is_usage_error() {
    run_err(
        "graph-compile",
        &json!({"graph": graph_v2(), "ranker_version": "v0"}),
        2,
        "NF-E-003",
    );
    run_err(
        "graph-compile",
        &json!({"graph": graph_v2(), "ranker_version": "ranker-vX"}),
        2,
        "NF-E-003",
    );
}
