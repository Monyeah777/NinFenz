//! recipe-compile：只解析引用 + 合并 overrides，再走既有 graph-compile。

#[path = "common/mod.rs"]
mod common;

use common::*;
use nf_app_core::fixtures;
use serde_json::{json, Value};

fn recipe() -> Value {
    json!({
        "schema": "nf-recipe/1",
        "id": "rcp-demo",
        "version": "1.0.0",
        "title": "演示配方",
        "form": "longform",
        "refs": {
            "pack": {"id": "demo-pack", "version": "1.0.0", "tree": fixtures::hex64('c')},
            "graph": {"id": "demo-graph", "version": "1.0.0", "digest": fixtures::hex64('a')},
            "spec": {"id": "demo-spec", "version": "1.0.0", "digest": fixtures::hex64('b')}
        },
        "output_presets": ["md"],
        "overrides": {"weights": {"N02": 35}}
    })
}

#[test]
fn recipe_compile_uses_existing_graph_compiler() {
    let r = run_ok(
        "recipe-compile",
        &json!({"recipe": recipe(), "graph": fixtures::graph(), "spec": fixtures::spec()}),
    );
    assert_eq!(r["schema"], "nf-assembly-plan/1");
    assert_eq!(r["pipeline"]["id"], "demo-graph");
    assert!(r["steps"].as_array().unwrap().len() >= 1);
}

#[test]
fn recipe_compile_rejects_mismatched_graph() {
    let mut g = fixtures::graph();
    g["id"] = json!("other-graph");
    run_err(
        "recipe-compile",
        &json!({"recipe": recipe(), "graph": g, "spec": fixtures::spec()}),
        2,
        "NF-E-003",
    );
}

#[test]
fn recipe_validate_passes_and_fails_on_ref_mismatch() {
    let ok = run_ok(
        "recipe-validate",
        &json!({"recipe": recipe(), "graph": fixtures::graph(), "spec": fixtures::spec()}),
    );
    assert_eq!(ok["verdict"], "pass");

    let mut g = fixtures::graph();
    g["id"] = json!("other-graph");
    let env = run_err(
        "recipe-validate",
        &json!({"recipe": recipe(), "graph": g, "spec": fixtures::spec()}),
        1,
        "NF-E-002",
    );
    assert_eq!(env.result.unwrap()["verdict"], "fail");
}
