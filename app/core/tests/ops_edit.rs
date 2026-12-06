//! D1：`nf-edit/1` 追加与重放判据。
//!
//! 覆盖：链（seq/prev）接得上、basis 与文档摘要一致、块补丁真生效且 hash 重算后可过 sdir 校验、
//! 未实现类型 fail-closed、AI 不得代签。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::{json, Value};

fn digest_of(v: &Value) -> String {
    run_ok("canonical", &json!({"value": v}))["digest"]
        .as_str()
        .unwrap()
        .to_string()
}

fn doc() -> Value {
    let src = "b".repeat(64);
    let prov = |block: &str| {
        json!({
            "block": block, "source_id": "src-1", "input_hashes": [src.clone()],
            "transform": ["import"]
        })
    };
    let a11y = |block: &str, order: u64, role: &str| {
        json!({
            "block": block, "lang": "zh", "missing": [], "reading_order": order, "role": role
        })
    };
    json!({
        "schema": "nf-sdir/1",
        "meta": {"title": "编辑样例", "created_at": "2026-12-01T00:00:00Z", "lang": "zh"},
        "sources": [{"id": "src-1", "name": "a.md", "mime": "text/markdown", "bytes_sha": src}],
        "relations": [],
        "provenance": [prov("b0000"), prov("b0001"), prov("b0002")],
        "accessibility": [
            a11y("b0000", 0, "document"),
            a11y("b0001", 1, "heading"),
            a11y("b0002", 2, "paragraph")
        ],
        "blocks": [{
            "id": "b0000",
            "type": "document",
            "text": "",
            "attrs": {},
            "children": [
                {"id": "b0001", "type": "heading", "text": "标题", "attrs": {"level": 1}},
                {"id": "b0002", "type": "paragraph", "text": "旧正文", "attrs": {}}
            ]
        }]
    })
}

fn entry(seq: u64, prev: &str, basis: &str, block: &str, patch: Value) -> Value {
    json!({
        "schema": "nf-edit/1",
        "op_id": format!("edit-{:04}", seq + 1),
        "seq": seq,
        "prev": prev,
        "actor": {"kind": "human", "id": "author", "session": "s-1"},
        "target": {"doc": basis, "block": block, "layer": "block"},
        "basis": {"digest": basis, "ops": []},
        "patch": patch,
        "approval": {"required": false, "by": null, "at": null}
    })
}

#[test]
fn append_chains_entries() {
    let d = doc();
    let first = entry(
        0,
        "",
        &digest_of(&d),
        "b0002",
        json!({"kind": "replace", "value": {"text": "新正文"}}),
    );
    let log1 = run_ok("edit-append", &json!({"log": [], "edit": first}));
    assert_eq!(log1["count"], 1);
    let log = log1["log"].clone();

    // prev 必须等于上一条的摘要
    let bad = entry(
        1,
        "",
        &digest_of(&d),
        "b0002",
        json!({"kind": "replace", "value": {"text": "x"}}),
    );
    run_err(
        "edit-append",
        &json!({"log": log, "edit": bad}),
        1,
        "NF-EDT-001",
    );

    let good = entry(
        1,
        log1["op_digest"].as_str().unwrap(),
        &digest_of(&d),
        "b0002",
        json!({"kind": "replace", "value": {"text": "x"}}),
    );
    let log2 = run_ok("edit-append", &json!({"log": log, "edit": good}));
    assert_eq!(log2["count"], 2);
}

#[test]
fn append_rejects_wrong_seq() {
    let d = doc();
    let e = entry(
        3,
        "",
        &digest_of(&d),
        "b0002",
        json!({"kind": "delete", "value": {}}),
    );
    run_err(
        "edit-append",
        &json!({"log": [], "edit": e}),
        1,
        "NF-EDT-001",
    );
}

#[test]
fn replay_applies_replace_and_keeps_sdir_valid() {
    let d = doc();
    let base = digest_of(&d);
    let e = entry(
        0,
        "",
        &base,
        "b0002",
        json!({"kind": "replace", "value": {"text": "新正文"}}),
    );
    let out = run_ok("edit-replay", &json!({"doc": d, "log": [e]}));

    let text = out["doc"]["blocks"][0]["children"][1]["text"]
        .as_str()
        .unwrap();
    assert_eq!("新正文", text);
    assert_ne!(out["doc_digest"], base, "改完摘要必须变");
    assert_eq!(out["applied"][0]["actor"]["kind"], "human");
    assert_eq!(out["applied"][0]["block"], "b0002");

    // 重算 hash 后必须能过 sdir 自检（否则重放产物不可信）
    let report = run_ok("sdir-validate", &json!({"sdir": out["doc"]}));
    assert_eq!(report["summary"]["error"], 0, "{report}");
}

#[test]
fn replay_rejects_basis_mismatch() {
    let d = doc();
    let wrong_basis = "0".repeat(64);
    let e = entry(
        0,
        "",
        &wrong_basis,
        "b0002",
        json!({"kind": "replace", "value": {"text": "x"}}),
    );
    run_err(
        "edit-replay",
        &json!({"doc": d, "log": [e]}),
        1,
        "NF-EDT-001",
    );
}

#[test]
fn replay_rejects_missing_block() {
    let d = doc();
    let base = digest_of(&d);
    let e = entry(
        0,
        "",
        &base,
        "b9999",
        json!({"kind": "replace", "value": {"text": "x"}}),
    );
    run_err(
        "edit-replay",
        &json!({"doc": d, "log": [e]}),
        3,
        "NF-EDT-002",
    );
}

#[test]
fn set_slot_is_fail_closed() {
    let d = doc();
    let base = digest_of(&d);
    let e = entry(
        0,
        "",
        &base,
        "b0002",
        json!({"kind": "set-slot", "value": {"slot": "SLT-01", "value": "x"}}),
    );
    run_err(
        "edit-replay",
        &json!({"doc": d, "log": [e]}),
        3,
        "NF-EDT-003",
    );
}

#[test]
fn insert_delete_move_chain() {
    let d = doc();
    // 1) 在 b0002 后插入 b0003
    let e1 = entry(
        0,
        "",
        &digest_of(&d),
        "b0002",
        json!({
            "kind": "insert",
            "value": {"id": "b0003", "type": "paragraph", "text": "插入段"}
        }),
    );
    let r1 = run_ok("edit-replay", &json!({"doc": d, "log": [e1.clone()]}));
    let d1 = r1["doc"].clone();
    let dg1 = r1["doc_digest"].as_str().unwrap().to_string();
    let prev1 = run_ok("edit-append", &json!({"log": [], "edit": e1}))["op_digest"]
        .as_str()
        .unwrap()
        .to_string();
    assert_eq!(d1["blocks"][0]["children"].as_array().unwrap().len(), 3);

    // 2) 把 b0003 移到 b0001 之后
    let e2 = entry(
        1,
        &prev1,
        &dg1,
        "b0003",
        json!({"kind": "move", "value": {"after": "b0001"}}),
    );
    // 重放整条日志时，doc 必须是「第一条编辑之前」的原始文档。
    let r2 = run_ok(
        "edit-replay",
        &json!({"doc": d, "log": [e1.clone(), e2.clone()]}),
    );
    let order: Vec<&str> = r2["doc"]["blocks"][0]["children"]
        .as_array()
        .unwrap()
        .iter()
        .map(|c| c["id"].as_str().unwrap())
        .collect();
    assert_eq!(vec!["b0001", "b0003", "b0002"], order);

    // 3) 删掉 b0002
    let dg2 = r2["doc_digest"].as_str().unwrap().to_string();
    let prev2 = run_ok("edit-append", &json!({"log": [e1.clone()], "edit": e2}))["op_digest"]
        .as_str()
        .unwrap()
        .to_string();
    let e3 = entry(
        2,
        &prev2,
        &dg2,
        "b0002",
        json!({"kind": "delete", "value": {}}),
    );
    let r3 = run_ok("edit-replay", &json!({"doc": d, "log": [e1, e2, e3]}));
    let ids: Vec<&str> = r3["doc"]["blocks"][0]["children"]
        .as_array()
        .unwrap()
        .iter()
        .map(|c| c["id"].as_str().unwrap())
        .collect();
    assert_eq!(vec!["b0001", "b0003"], ids);
    let report = run_ok("sdir-validate", &json!({"sdir": r3["doc"]}));
    assert_eq!(report["summary"]["error"], 0, "{report}");
}

#[test]
fn ai_may_not_self_approve() {
    let d = doc();
    let mut e = entry(
        0,
        "",
        &digest_of(&d),
        "b0002",
        json!({"kind": "replace", "value": {"text": "x"}}),
    );
    e["actor"]["kind"] = json!("ai");
    e["approval"] = json!({"required": true, "by": null, "at": null});
    run_err(
        "edit-replay",
        &json!({"doc": d, "log": [e]}),
        1,
        "NF-EDT-001",
    );
}

#[test]
fn invalid_edit_record_is_schema_error() {
    let d = doc();
    let mut e = entry(
        0,
        "",
        &digest_of(&d),
        "b0002",
        json!({"kind": "delete", "value": {}}),
    );
    e.as_object_mut().unwrap().remove("actor");
    run_err("edit-replay", &json!({"doc": d, "log": [e]}), 3, "NF-E-002");
    run_err(
        "edit-replay",
        &json!({"doc": {"schema": "nf-doc/1"}, "log": []}),
        2,
        "NF-E-003",
    );
}

// --- 收紧：target.doc 必须等于 basis.digest；AI 不得自签 ---

#[test]
fn target_doc_must_equal_basis() {
    let d = doc();
    let base = digest_of(&d);
    let mut e = entry(
        0,
        "",
        &base,
        "b0002",
        json!({"kind": "replace", "value": {"text": "x"}}),
    );
    e["target"]["doc"] = json!("f".repeat(64));
    run_err(
        "edit-append",
        &json!({"log": [], "edit": e.clone()}),
        1,
        "NF-EDT-001",
    );
    run_err(
        "edit-replay",
        &json!({"doc": d, "log": [e]}),
        1,
        "NF-EDT-001",
    );
}

#[test]
fn ai_cannot_sign_its_own_approval() {
    let d = doc();
    let mut e = entry(
        0,
        "",
        &digest_of(&d),
        "b0002",
        json!({"kind": "replace", "value": {"text": "x"}}),
    );
    e["actor"] = json!({"kind": "ai", "id": "agent-1", "session": "s-1"});
    e["approval"] = json!({"required": true, "by": "agent-1", "at": null});
    run_err(
        "edit-replay",
        &json!({"doc": d, "log": [e]}),
        1,
        "NF-EDT-001",
    );

    // 人签则允许
    let d2 = doc();
    let mut ok = entry(
        0,
        "",
        &digest_of(&d2),
        "b0002",
        json!({"kind": "replace", "value": {"text": "x"}}),
    );
    ok["actor"] = json!({"kind": "ai", "id": "agent-1", "session": "s-1"});
    ok["approval"] = json!({"required": true, "by": "author", "at": null});
    run_ok("edit-replay", &json!({"doc": d2, "log": [ok]}));
}
