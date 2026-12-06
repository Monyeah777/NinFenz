//! draft-create：正文投影不碰结构；schema/digest/失败路径。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::json;

#[test]
fn draft_create_from_text_is_schema_valid() {
    let r = run_ok(
        "draft-create",
        &json!({"title": "演示草稿", "project_id": "demo-project", "text": "# 结论\n\n正文第一段\n\n- 要点"}),
    );
    assert_eq!(r["schema"], "nf-draft/1");
    assert_eq!(r["title"], "演示草稿");
    assert_eq!(r["project_id"], "demo-project");
    assert_eq!(r["blocks"].as_array().unwrap().len(), 3);
    assert_eq!(r["blocks"][0]["type"], "heading");
    assert_eq!(r["blocks"][1]["type"], "paragraph");
    assert_eq!(r["blocks"][2]["type"], "list");
    assert_eq!(r["digest"].as_str().unwrap().len(), 64);
    // 正文投影：不得出现结构字段
    assert!(r.get("sections").is_none());
    assert!(r.get("slots").is_none());
}

#[test]
fn draft_create_rejects_empty() {
    run_err("draft-create", &json!({"title": "空"}), 2, "NF-E-003");
}

#[test]
fn draft_create_accepts_explicit_blocks() {
    let r = run_ok(
        "draft-create",
        &json!({"blocks": [{"id": "b_01", "type": "paragraph", "text": "甲", "slot_ref": "SLT-01"}]}),
    );
    assert_eq!(r["blocks"][0]["slot_ref"], "SLT-01");
}

#[test]
fn draft_block_op_insert_update_move_delete() {
    let draft = run_ok(
        "draft-create",
        &json!({"blocks": [
            {"id": "b_01", "type": "heading", "text": "标题", "level": 2},
            {"id": "b_02", "type": "paragraph", "text": "正文"}
        ]}),
    );
    let inserted = run_ok(
        "draft-block-op",
        &json!({"draft": draft, "op": "insert", "index": 1,
                "block": {"id": "b_03", "type": "paragraph", "text": "插入"}}),
    );
    assert_eq!(inserted["blocks"].as_array().unwrap().len(), 3);
    assert_eq!(inserted["blocks"][1]["id"], "b_03");

    let updated = run_ok(
        "draft-block-op",
        &json!({"draft": inserted, "op": "update", "block_id": "b_02",
                "block": {"type": "quote", "text": "改成引用"}}),
    );
    assert_eq!(updated["blocks"][2]["type"], "quote");
    assert_eq!(updated["blocks"][2]["id"], "b_02");

    let moved = run_ok(
        "draft-block-op",
        &json!({"draft": updated, "op": "move", "block_id": "b_03", "index": 0}),
    );
    assert_eq!(moved["blocks"][0]["id"], "b_03");

    let deleted = run_ok(
        "draft-block-op",
        &json!({"draft": moved, "op": "delete", "block_id": "b_01"}),
    );
    assert_eq!(deleted["blocks"].as_array().unwrap().len(), 2);
    assert_ne!(deleted["digest"], draft["digest"]);
}

#[test]
fn draft_block_op_keeps_at_least_one_block() {
    let draft = run_ok(
        "draft-create",
        &json!({"blocks": [{"id": "b_01", "type": "paragraph", "text": "唯一"}]}),
    );
    run_err(
        "draft-block-op",
        &json!({"draft": draft, "op": "delete", "block_id": "b_01"}),
        2,
        "NF-E-003",
    );
}
