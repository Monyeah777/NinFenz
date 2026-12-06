//! nf-module/1：模块声明 schema 与 pack 装载面。
//!
//! 判据（0.4 P0）：
//! - 合法模块声明过 schema；`accepts.pipelines` 为空（不接受任何管线）必须被拒；
//! - `emits.blocks` 只认 nf-doc 的块类型，未知块 fail-closed；
//! - `nf-pack` 的 `item.kind` 接受 `module`（模块是 pack 里的实体，不再只是引用）。

use nf_app_core::schema;
use serde_json::{json, Value};

fn module_doc() -> Value {
    json!({
        "schema": "nf-module/1",
        "id": "mod-brief",
        "version": "1.0.0",
        "title": "简报体",
        "kind": "section",
        "accepts": {"pipelines": ["*"], "assets": ["report"]},
        "emits": {"blocks": ["section", "paragraph"]},
        "template": "# {{SLT-01}}\n\n{{SLT-02}}\n"
    })
}

fn pack_with_kind(kind: &str) -> Value {
    json!({
        "schema": "nf-pack/1",
        "id": "demo-pack",
        "version": "1.0.0",
        "kind": "base",
        "title": "演示 Pack",
        "items": [
            {"path": "modules/mod-brief.json", "kind": kind, "sha256": "a".repeat(64), "size": 256}
        ],
        "hashes": {"tree": "b".repeat(64), "count": 1},
        "requires": [],
        "compat": {"min_app_version": "0.1.0", "schema_version": 1}
    })
}

#[test]
fn module_schema_registered() {
    assert!(
        schema::schema("nf-module").is_some(),
        "nf-module 必须注册进 schema 表"
    );
}

#[test]
fn module_valid_doc_passes() {
    let issues = schema::validate("nf-module", &module_doc());
    assert!(issues.is_empty(), "合法模块应通过，实际: {:?}", issues);
}

#[test]
fn module_rejects_empty_pipelines() {
    let mut doc = module_doc();
    doc["accepts"]["pipelines"] = json!([]);
    let issues = schema::validate("nf-module", &doc);
    assert!(
        !issues.is_empty(),
        "accepts.pipelines 为空应被拒（不接受任何管线）"
    );
}

#[test]
fn module_rejects_unknown_emit_block() {
    let mut doc = module_doc();
    doc["emits"]["blocks"] = json!(["figure"]);
    let issues = schema::validate("nf-module", &doc);
    assert!(!issues.is_empty(), "未知块类型应 fail-closed");
}

#[test]
fn module_rejects_unknown_kind() {
    let mut doc = module_doc();
    doc["kind"] = json!("video");
    let issues = schema::validate("nf-module", &doc);
    assert!(
        !issues.is_empty(),
        "kind 只认 section/paragraph/code/data/media"
    );
}

#[test]
fn pack_accepts_module_item_kind() {
    assert!(schema::validate("nf-pack", &pack_with_kind("module")).is_empty());
}

#[test]
fn pack_still_rejects_unknown_item_kind() {
    assert!(!schema::validate("nf-pack", &pack_with_kind("plugin")).is_empty());
}
