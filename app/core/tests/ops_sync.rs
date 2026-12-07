//! 同步 v1：status/export/merge/apply 的行为与失败边界。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::{json, Value};

fn h(c: char) -> String {
    c.to_string().repeat(64)
}

fn draft(digest: &str, blocks: Value) -> Value {
    json!({
        "kind": "draft",
        "id": "d_demo",
        "digest": digest,
        "payload": {"id": "d_demo", "blocks": blocks}
    })
}

#[test]
fn status_detects_added_changed_removed() {
    let state = json!({
        "schema": "nf-sync-state/1",
        "device_id": "dev_a",
        "project_id": "p_demo",
        "base_digest": "",
        "last_bundle_id": "sb_01",
        "objects": {
            "draft:d_demo": {"digest": h('a')},
            "draft:d_removed": {"digest": h('d')}
        }
    });
    let out = run_ok(
        "sync-status",
        &json!({
            "state": state,
            "objects": [
                {"kind": "draft", "id": "d_demo", "digest": h('b')},
                {"kind": "draft", "id": "d_new", "digest": h('c')}
            ]
        }),
    );
    assert_eq!(out["counts"]["added"], 1);
    assert_eq!(out["counts"]["changed"], 1);
    assert_eq!(out["counts"]["removed"], 1);
    assert_eq!(out["changed"][0]["key"], "draft:d_demo");
    assert_eq!(out["added"][0]["key"], "draft:d_new");
}

#[test]
fn export_filters_by_state_and_is_deterministic() {
    let state = json!({
        "schema": "nf-sync-state/1",
        "device_id": "dev_a",
        "project_id": "p_demo",
        "base_digest": "",
        "last_bundle_id": "sb_01",
        "objects": {"draft:d_same": {"digest": h('a')}}
    });
    let req = json!({
        "project_id": "p_demo",
        "device_id": "dev_a",
        "created_at": "2026-12-07T00:00:00Z",
        "state": state,
        "objects": [
            {"kind": "draft", "id": "d_same", "digest": h('a')},
            {"kind": "draft", "id": "d_new", "digest": h('b'), "version_vector": {"dev_a": 1}}
        ],
        "tombstones": [
            {"kind": "asset", "id": "a_x", "deleted_at": "2026-12-07T00:00:00Z"}
        ]
    });
    let first = run_ok("sync-export", &req);
    let second = run_ok("sync-export", &req);
    assert_eq!(first["schema"], "nf-sync-bundle/1");
    assert_eq!(first["objects"].as_array().unwrap().len(), 1);
    assert_eq!(first["objects"][0]["id"], "d_new");
    assert!(first["objects"][0].get("prev_digest").is_none());
    assert_eq!(first["tombstones"].as_array().unwrap().len(), 1);
    assert!(first["bundle_id"].as_str().unwrap().starts_with("sb_"));
    assert_eq!(first["bundle_id"], second["bundle_id"]);
    assert_eq!(first["manifest_sha256"], second["manifest_sha256"]);
    assert!(nf_app_core::schema::validate("nf-sync-bundle", &first).is_empty());
}

#[test]
fn merge_different_blocks_auto_merges() {
    let base = draft(
        &h('a'),
        json!([
            {"id": "b_01", "type": "paragraph", "text": "A"},
            {"id": "b_02", "type": "paragraph", "text": "B"}
        ]),
    );
    let local = draft(
        &h('b'),
        json!([
            {"id": "b_01", "type": "paragraph", "text": "A2"},
            {"id": "b_02", "type": "paragraph", "text": "B"}
        ]),
    );
    let remote = draft(
        &h('c'),
        json!([
            {"id": "b_01", "type": "paragraph", "text": "A"},
            {"id": "b_02", "type": "paragraph", "text": "B2"}
        ]),
    );
    let out = run_ok(
        "sync-merge",
        &json!({"project_id": "p_demo", "base": [base], "local": [local], "remote": [remote]}),
    );
    assert_eq!(out["ok"], true);
    assert_eq!(out["conflicts"].as_array().unwrap().len(), 0);
    let blocks = out["objects"][0]["payload"]["blocks"].as_array().unwrap();
    assert_eq!(blocks[0]["text"], "A2");
    assert_eq!(blocks[1]["text"], "B2");
    assert_eq!(out["objects"][0]["source"], "merged");
}

#[test]
fn merge_same_block_conflicts_and_keeps_both() {
    let base = draft(&h('a'), json!([{"id": "b_01", "text": "B"}]));
    let local = draft(&h('b'), json!([{"id": "b_01", "text": "L"}]));
    let remote = draft(&h('c'), json!([{"id": "b_01", "text": "R"}]));
    let out = run_ok(
        "sync-merge",
        &json!({"project_id": "p_demo", "base": [base], "local": [local], "remote": [remote]}),
    );
    assert_eq!(out["ok"], false);
    assert_eq!(out["conflicts"].as_array().unwrap().len(), 1);
    let conflict = &out["conflicts"][0];
    assert_eq!(conflict["schema"], "nf-conflict/1");
    assert_eq!(conflict["blocks"][0]["block_id"], "b_01");
    assert_eq!(conflict["blocks"][0]["base"], "B");
    assert_eq!(conflict["blocks"][0]["local"], "L");
    assert_eq!(conflict["blocks"][0]["remote"], "R");
}

#[test]
fn merge_deleted_vs_edited_is_conflict() {
    let base = draft(&h('a'), json!([{"id": "b_01", "text": "B"}]));
    let remote = draft(&h('c'), json!([{"id": "b_01", "text": "R"}]));
    let out = run_ok(
        "sync-merge",
        &json!({"project_id": "p_demo", "base": [base], "local": [], "remote": [remote]}),
    );
    assert_eq!(out["ok"], false);
    assert_eq!(out["conflicts"].as_array().unwrap().len(), 1);
    assert_eq!(out["objects"][0]["deleted"], true);
}

#[test]
fn apply_keep_remote_resolves_conflict() {
    let base = draft(&h('a'), json!([{"id": "b_01", "text": "B"}]));
    let local = draft(&h('b'), json!([{"id": "b_01", "text": "L"}]));
    let remote = draft(&h('c'), json!([{"id": "b_01", "text": "R"}]));
    let out = run_ok(
        "sync-apply",
        &json!({
            "project_id": "p_demo",
            "base": [base],
            "local": [local],
            "remote": [remote],
            "resolutions": [{"object_kind": "draft", "object_id": "d_demo", "resolution": "keep_remote"}]
        }),
    );
    assert_eq!(out["ok"], true);
    assert_eq!(out["objects"][0]["payload"]["blocks"][0]["text"], "R");
    assert_eq!(out["applied"][0]["resolution"], "keep_remote");
    assert_eq!(out["conflicts"].as_array().unwrap().len(), 0);
}

#[test]
fn unknown_kind_and_bad_digest_fail_closed() {
    run_err(
        "sync-merge",
        &json!({"project_id": "p_demo", "local": [{"kind": "bogus", "id": "x", "digest": h('a')}]}),
        2,
        "NF-E-003",
    );
    run_err(
        "sync-merge",
        &json!({"project_id": "p_demo", "local": [{"kind": "draft", "id": "x", "digest": "bad"}]}),
        2,
        "NF-E-003",
    );
}
