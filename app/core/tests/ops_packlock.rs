//! D2：版本锁 resolve / verify 判据。
//!
//! 关键不变量：同契约的同一组 Pack，**解析顺序与可用列表顺序都不影响 set_digest**。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::{json, Value};

fn t(c: char) -> String {
    c.to_string().repeat(64)
}

fn manifest(id: &str, version: &str, tree: &str, requires: Value) -> Value {
    json!({
        "schema": "nf-pack/1",
        "id": id,
        "version": version,
        "kind": "base",
        "title": id,
        "items": [],
        "hashes": {"tree": tree, "count": 0},
        "requires": requires,
        "compat": {"min_app_version": "0.1.0", "schema_version": 1}
    })
}

fn root(requires: Value) -> Value {
    manifest("root-pack", "1.0.0", &t('a'), requires)
}

#[test]
fn resolves_single_pack_without_deps() {
    let out = run_ok(
        "pack-resolve",
        &json!({"root": root(json!([])), "available": []}),
    );
    assert_eq!(out["schema"], "nf-pack-set-lock/1");
    assert_eq!(out["root"], "root-pack");
    assert_eq!(out["packs"].as_array().unwrap().len(), 1);
    assert_eq!(out["packs"][0]["id"], "root-pack");
    assert_eq!(out["packs"][0]["tree"], t('a'));
    assert_eq!(out["set_digest"].as_str().unwrap().len(), 64);
}

#[test]
fn picks_highest_version_in_range() {
    let available = vec![
        manifest("dep-lib", "1.0.0", &t('b'), json!([])),
        manifest("dep-lib", "1.9.9", &t('c'), json!([])),
        manifest("dep-lib", "2.0.0", &t('d'), json!([])),
    ];
    let out = run_ok(
        "pack-resolve",
        &json!({
            "root": root(json!([{"id": "dep-lib", "min": "1.0.0", "max": "1.9.9"}])),
            "available": available
        }),
    );
    let ids: Vec<&str> = out["packs"]
        .as_array()
        .unwrap()
        .iter()
        .map(|p| p["id"].as_str().unwrap())
        .collect();
    assert_eq!(vec!["dep-lib", "root-pack"], ids, "按 id 升序");
    let dep = out["packs"]
        .as_array()
        .unwrap()
        .iter()
        .find(|p| p["id"] == "dep-lib")
        .unwrap();
    assert_eq!(dep["version"], "1.9.9", "区间内取最高版本");
    assert_eq!(dep["tree"], t('c'));
}

#[test]
fn unsatisfiable_requirement_is_pack_error() {
    run_err(
        "pack-resolve",
        &json!({
            "root": root(json!([{"id": "dep-lib", "min": "2.0.0"}])),
            "available": [manifest("dep-lib", "1.0.0", &t('b'), json!([]))]
        }),
        1,
        "NF-PCK-005",
    );

    run_err(
        "pack-resolve",
        &json!({
            "root": root(json!([{"id": "dep-missing"}])),
            "available": []
        }),
        1,
        "NF-PCK-005",
    );
}

#[test]
fn same_id_version_different_tree_conflicts() {
    run_err(
        "pack-resolve",
        &json!({
            "root": root(json!([])),
            "available": [
                manifest("dep-lib", "1.0.0", &t('b'), json!([])),
                manifest("dep-lib", "1.0.0", &t('c'), json!([]))
            ]
        }),
        3,
        "NF-PCK-004",
    );
}

#[test]
fn set_digest_is_order_independent() {
    let req_item = json!([{"id": "dep-lib", "min": "1.0.0"}]);
    let a = manifest("dep-lib", "1.2.0", &t('b'), json!([]));
    let b = manifest("dep-lib", "1.3.0", &t('c'), json!([]));
    let one = run_ok(
        "pack-resolve",
        &json!({
            "root": root(req_item.clone()), "available": [a.clone(), b.clone()]
        }),
    );
    let two = run_ok(
        "pack-resolve",
        &json!({
            "root": root(req_item), "available": [b, a]
        }),
    );
    assert_eq!(
        one["set_digest"], two["set_digest"],
        "可用列表顺序不影响摘要"
    );
}

#[test]
fn verify_accepts_matching_packs() {
    let lock = run_ok(
        "pack-resolve",
        &json!({
            "root": root(json!([{"id": "dep-lib", "min": "1.0.0"}])),
            "available": [manifest("dep-lib", "1.2.0", &t('b'), json!([]))]
        }),
    );
    let out = run_ok(
        "pack-lock-verify",
        &json!({
            "lock": lock,
            "available": [
                manifest("root-pack", "1.0.0", &t('a'), json!([])),
                manifest("dep-lib", "1.2.0", &t('b'), json!([]))
            ]
        }),
    );
    assert_eq!(out["ok"], true);
    assert_eq!(out["checked"], 2);
    assert_eq!(out["set_digest"], lock["set_digest"]);
}

#[test]
fn verify_rejects_tree_mismatch_and_missing_pack() {
    let lock = run_ok(
        "pack-resolve",
        &json!({
            "root": root(json!([])), "available": []
        }),
    );
    run_err(
        "pack-lock-verify",
        &json!({
            "lock": lock,
            "available": [manifest("root-pack", "1.0.0", &t('z'), json!([]))]
        }),
        1,
        "NF-PCK-008",
    );

    run_err(
        "pack-lock-verify",
        &json!({"lock": lock, "available": []}),
        1,
        "NF-PCK-008",
    );
}

#[test]
fn tampered_lock_is_rejected() {
    let lock = run_ok(
        "pack-resolve",
        &json!({"root": root(json!([])), "available": []}),
    );
    // 改 tree 但不动 set_digest：内容与摘要不一致必须被抓到
    let mut tampered = lock.clone();
    tampered["packs"][0]["tree"] = json!(t('b'));
    run_err(
        "pack-lock-verify",
        &json!({
            "lock": tampered,
            "available": [manifest("root-pack", "1.0.0", &t('b'), json!([]))]
        }),
        1,
        "NF-PCK-008",
    );

    // schema 层面就不合法的锁
    let mut broken = lock.clone();
    broken.as_object_mut().unwrap().remove("root");
    run_err(
        "pack-lock-verify",
        &json!({"lock": broken, "available": []}),
        3,
        "NF-E-002",
    );
}

// --- D2 接线：assemble 带锁时必须先过锁 ---

#[test]
fn assemble_refuses_when_lock_does_not_match() {
    let spec = nf_app_core::fixtures::spec();
    let plan = run_ok(
        "graph-compile",
        &json!({"graph": nf_app_core::fixtures::graph(), "spec": spec.clone()}),
    );
    let lock = run_ok(
        "pack-resolve",
        &json!({"root": root(json!([])), "available": []}),
    );

    // 现场 Pack 的 tree 与锁不一致 → 装配前就拒
    run_err(
        "assemble",
        &json!({
            "plan": plan.clone(), "spec": spec.clone(), "inputs": {"SLT-01": "测试正文一句", "SLT-03": "补充一句"},
            "lock": lock,
            "available": [manifest("root-pack", "1.0.0", &t('z'), json!([]))]
        }),
        1,
        "NF-PCK-008",
    );

    // 锁对得上 → 正常装配（同一份请求只是 available 换掉）
    let out = run_ok(
        "assemble",
        &json!({
            "plan": plan, "spec": spec, "inputs": {"SLT-01": "测试正文一句", "SLT-03": "补充一句"},
            "lock": lock,
            "available": [manifest("root-pack", "1.0.0", &t('a'), json!([]))]
        }),
    );
    assert!(out["markdown"].is_string());
}
