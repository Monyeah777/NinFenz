//! D4 V2：迁移链（多跳路径 + 旧件→迁移→重放字节一致）。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::json;

fn draft() -> serde_json::Value {
    json!({
        "schema": "nf-draft/1",
        "id": "d_mig",
        "title": "迁移样稿",
        "lang": "zh",
        "blocks": [
            {"id": "b1", "type": "heading", "level": 1, "text": "第一章"},
            {"id": "b2", "type": "paragraph", "text": "正文。"},
            {"id": "b3", "type": "math", "text": "x^2"}
        ]
    })
}

#[test]
fn plan_builds_multi_hop_chain() {
    let out = run_ok(
        "migrate-plan",
        &json!({"from_schema": "nf-draft/1", "to_schema": "nf-sdir/1"}),
    );
    let plan = &out["plan"];
    let steps = plan["steps"].as_array().expect("steps");
    assert_eq!(2, steps.len(), "draft->doc->sdir 两跳");
    assert_eq!("draft-to-doc", steps[0]["kind"]);
    assert_eq!("sdir-doc-adapter", steps[1]["kind"]);
    assert_eq!(false, plan["reversible"]);
    assert!(!plan["losses"].as_array().unwrap().is_empty());
}

#[test]
fn same_schema_is_noop_and_unknown_path_fails() {
    let out = run_ok(
        "migrate-plan",
        &json!({"from_schema": "nf-sdir/1", "to_schema": "nf-sdir/1"}),
    );
    assert_eq!("noop", out["plan"]["steps"][0]["kind"]);
    assert_eq!(true, out["plan"]["reversible"]);

    run_err(
        "migrate-plan",
        &json!({"from_schema": "nf-draft/1", "to_schema": "nf-nope/1"}),
        1,
        "NF-MIG-001",
    );
}

#[test]
fn apply_migrates_draft_to_sdir_and_replays_byte_identical() {
    let plan = run_ok(
        "migrate-plan",
        &json!({"from_schema": "nf-draft/1", "to_schema": "nf-sdir/1"}),
    )["plan"]
        .clone();
    let req = json!({
        "plan": plan,
        "doc": draft(),
        "confirm": true,
        "created_at": "2026-12-06T00:00:00Z",
        "lang": "zh"
    });
    let first = run_ok("migrate-apply", &req);
    let second = run_ok("migrate-apply", &req);
    assert_eq!("nf-migration-result/1", first["schema"]);
    assert_eq!("nf-draft/1", first["from_schema"]);
    assert_eq!("nf-sdir/1", first["to_schema"]);
    assert_eq!(
        canon(&first["sdir"]),
        canon(&second["sdir"]),
        "同输入两次迁移必须逐字节一致"
    );
    assert_eq!(
        first["losses"],
        json!(["math/diagram/image 块降级为段落（保留文本）"])
    );
}

#[test]
fn apply_requires_confirm_and_created_at() {
    let plan = run_ok(
        "migrate-plan",
        &json!({"from_schema": "nf-draft/1", "to_schema": "nf-sdir/1"}),
    )["plan"]
        .clone();
    run_err(
        "migrate-apply",
        &json!({"plan": plan, "doc": draft(), "created_at": "2026-12-06T00:00:00Z"}),
        1,
        "NF-MIG-001",
    );
    run_err(
        "migrate-apply",
        &json!({"plan": plan, "doc": draft(), "confirm": true}),
        2,
        "NF-E-003",
    );
}
