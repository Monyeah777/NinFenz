//! suggestion-apply / draft-diff：AI 建议只经确定性 patch 落盘。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::{json, Value};

fn draft() -> Value {
    run_ok(
        "draft-create",
        &json!({"blocks": [
            {"id": "b_01", "type": "heading", "text": "标题", "level": 2},
            {"id": "b_02", "type": "paragraph", "text": "旧正文", "slot_ref": "SLT-01"}
        ]}),
    )
}

fn suggestion(draft_id: &str, text: &str) -> Value {
    json!({
        "schema": "nf-suggestion/1",
        "id": "s_01",
        "kind": "rewrite",
        "target": {"draft_id": draft_id, "block_ids": ["b_02"]},
        "patch": {"op": "replace", "block_id": "b_02",
                  "block": {"id": "b_02", "type": "paragraph", "text": text, "slot_ref": "SLT-01"}},
        "confidence": 80
    })
}

#[test]
fn apply_rewrite_changes_only_target_block() {
    let d = draft();
    let out = run_ok(
        "suggestion-apply",
        &json!({"draft": d, "suggestion": suggestion(d["id"].as_str().unwrap(), "新正文")}),
    );
    assert_eq!(out["blocks"][1]["text"], "新正文");
    assert_eq!(out["blocks"][0]["text"], "标题");
    assert_ne!(out["digest"], d["digest"]);
}

#[test]
fn apply_rejects_mismatched_draft() {
    let d = draft();
    run_err(
        "suggestion-apply",
        &json!({"draft": d, "suggestion": suggestion("d_other", "x")}),
        2,
        "NF-E-003",
    );
}

#[test]
fn diff_reports_changed_and_added() {
    let a = draft();
    let changed = run_ok(
        "suggestion-apply",
        &json!({"draft": a, "suggestion": suggestion(a["id"].as_str().unwrap(), "新正文")}),
    );
    let added = run_ok(
        "draft-block-op",
        &json!({"draft": changed, "op": "insert",
        "block": {"id": "b_03", "type": "paragraph", "text": "追加"}}),
    );
    let diff = run_ok("draft-diff", &json!({"from": a, "to": added}));
    let ops: Vec<&str> = diff["changes"]
        .as_array()
        .unwrap()
        .iter()
        .map(|c| c["op"].as_str().unwrap())
        .collect();
    assert!(ops.contains(&"changed"));
    assert!(ops.contains(&"added"));
    assert_eq!(diff["schema"], "nf-draft-diff/1");
}
