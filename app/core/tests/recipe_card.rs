//! V6-08 S1/S3：nf-recipe-card/1 纯派生投影：字段完整、同源 digest、stale、example 状态、signals。

#[path = "common/mod.rs"]
mod common;

use common::*;
use nf_app_core::fixtures;
use nf_app_core::schema;
use serde_json::{json, Value};

fn graph() -> Value {
    let mut g = fixtures::graph();
    g["schema"] = json!("nf-pipeline-graph/2");
    g["nodes"].as_array_mut().unwrap().push(json!({
        "id": "N06", "kind": "gate", "title": "交付前确认",
        "ports": {"in": ["i"], "out": ["o"]},
        "gate": {"prompt": "确认可交付？", "block_on": "always"}
    }));
    g
}

fn spec() -> Value {
    let mut s = fixtures::spec();
    s["slots"][0]["examples"] = json!(["法师"]);
    s["slots"][1]["examples"] = json!(["塔"]);
    s["slots"][2]["examples"] = json!(["正文内容。"]);
    s
}

fn recipe(spec_digest: &str, graph_digest: &str) -> Value {
    json!({
        "schema": "nf-recipe/1", "id": "rcp-demo-card", "version": "1.0.0",
        "title": "演示做法", "form": "longform",
        "refs": {
            "pack": {"id": "demo-pack", "version": "1.0.0", "tree": fixtures::hex64('c')},
            "graph": {"id": "demo-graph", "version": "1.0.0", "digest": graph_digest},
            "spec": {"id": "demo-spec", "version": "1.0.0", "digest": spec_digest},
            "modules": [{"id": "mod-setting", "version": "1.0.0", "digest": fixtures::hex64('a')}],
            "assets": []
        },
        "output_presets": ["md-default"]
    })
}

fn digest_of(v: &Value) -> String {
    nf_app_core::canonical::digest_value(v).unwrap()
}

fn base_req() -> Value {
    let sp = spec();
    let g = graph();
    json!({
        "recipe": recipe(&digest_of(&sp), &digest_of(&g)),
        "spec": sp, "graph": g,
        "now": "2026-12-16T16:00:00+08:00",
    })
}

fn with_verified_example(req: &mut Value) {
    let input = json!({"SLT-01": "法师", "SLT-02": "塔", "SLT-03": "正文内容。"});
    let expected = "e".repeat(64);
    let idig = digest_of(&input);
    req["example"] = json!({"name": "standard", "input": input, "expected_output_digest": expected});
    req["example_results"] = json!([{
        "name": "standard", "input_digest": idig, "output_digest": expected,
        "ok": true, "run_ref": "nf://order/po_x@1/run/r1-01"
    }]);
}

fn runs() -> Value {
    let mut arr = Vec::new();
    for i in 0..25u32 {
        arr.push(json!({"run_id": format!("r{i}"), "ok": i != 3 && i != 7,
                        "duration_ms": 100 + i, "error_code": if i == 3 || i == 7 { Some("NF-ORD-009") } else { None }}));
    }
    Value::Array(arr)
}

#[test]
fn card_is_complete_same_source_and_validates() {
    let mut req = base_req();
    with_verified_example(&mut req);
    req["runs"] = runs();
    let card = run_ok("recipe-card", &req);
    assert!(schema::validate("nf-recipe-card", &card).is_empty(),
            "{:?}", schema::validate("nf-recipe-card", &card));
    assert_eq!(card["status"], "ready");
    assert_eq!(card["runnable"], true);
    assert_eq!(card["title"], "演示做法");
    assert_eq!(card["form"], "longform");
    assert_eq!(card["purpose"], "演示规范");
    assert_eq!(card["purpose_from"], "spec.title");
    assert_eq!(card["recipe_ref"]["id"], "rcp-demo-card");
    assert_eq!(card["recipe_ref"]["digest"], digest_of(&req["recipe"]));
    assert_eq!(card["card_id"], format!("rcpt_{}", &card["card_digest"].as_str().unwrap()[..16]));
    assert!(card["source_digest"].as_str().unwrap().len() == 64);
    // inputs 全部来自 spec.slots
    let inputs = card["inputs"].as_array().unwrap();
    assert_eq!(inputs.len(), 3);
    assert_eq!(inputs[0]["slot"], "SLT-01");
    assert_eq!(inputs[0]["required"], true);
    assert_eq!(inputs[0]["from"], "spec.slots[0]");
    assert_eq!(inputs[0]["example"], "法师");
    assert_eq!(inputs[2]["kind"], "code");
    // constraints: slot constraints + acceptance
    let cs = card["constraints"].as_array().unwrap();
    assert!(cs.iter().any(|c| c["source"] == "spec.acceptance[0]" && c["text"].as_str().unwrap().contains("角色名非空")));
    assert!(cs.iter().any(|c| c["source"] == "spec.slots[0].constraints[0]"));
    // gates from graph gate node; steps exclude gates
    let gs = card["gates"].as_array().unwrap();
    assert_eq!(gs.len(), 1);
    assert_eq!(gs[0]["step"], "N06");
    assert_eq!(gs[0]["prompt"], "确认可交付？");
    assert_eq!(gs[0]["block_on"], "always");
    assert!(card["steps"].as_array().unwrap().iter().all(|s| s["id"] != "N06"));
    assert_eq!(card["steps"].as_array().unwrap().len(), 5);
    // outputs from output_presets
    assert_eq!(card["outputs"][0]["form"], "longform");
    assert_eq!(card["outputs"][0]["preset"], "md-default");
    assert_eq!(card["outputs"][0]["from"], "recipe.output_presets[0]");
    // source_versions 有 pack/spec/graph/module
    let kinds: Vec<&str> = card["source_versions"].as_array().unwrap().iter()
        .map(|s| s["kind"].as_str().unwrap()).collect();
    for k in ["pack", "spec", "graph", "module"] { assert!(kinds.contains(&k), "{kinds:?}"); }
    // example verified
    assert_eq!(card["example"]["last_result"], "verified");
    assert_eq!(card["example"]["run_ref"], "nf://order/po_x@1/run/r1-01");
    // signals: 窗口 last 20（25 条取后 20）
    assert_eq!(card["signals"]["window"], "last_20_runs");
    assert_eq!(card["signals"]["runs"], 20);
    assert_eq!(card["signals"]["traffic"]["runs"], 20);
    assert_eq!(card["signals"]["as_of"], "2026-12-16T16:00:00+08:00");
    assert!(card["signals"]["latency"]["p50_ms"].is_number());
    assert!(card["signals"]["latency"]["p95_ms"].is_number());
    assert!(card["signals"]["errors"]["rate_ppm"].is_number());
    assert!(card["signals"]["errors"]["failed"].is_number());
    assert_eq!(card["signals"]["saturation"]["basis"], "none");
    assert!(card["signals"]["saturation"]["value"].is_null());
    assert_eq!(card["cost_hint"]["basis"], "measured");
    // owner 无证据 -> null 显式
    assert!(card["owner"]["team"].is_null());
    assert!(card["gaps"].as_array().unwrap().is_empty());
    // same source => same card digest；不写 store
    let again = run_ok("recipe-card", &req);
    assert_eq!(again["card_digest"], card["card_digest"]);
    assert_eq!(again["source_digest"], card["source_digest"]);
}

#[test]
fn source_change_makes_old_card_stale() {
    let mut req = base_req();
    with_verified_example(&mut req);
    let old = run_ok("recipe-card", &req);
    // 改 recipe 任一字段 → source_digest 变
    let mut req2 = req.clone();
    req2["recipe"]["title"] = json!("改过的做法名");
    let new = run_ok("recipe-card", &req2);
    assert_ne!(new["source_digest"], old["source_digest"]);
    assert_ne!(new["card_digest"], old["card_digest"]);
    // 用旧 source_digest 去读新源 → stale + NF-CARD-006，不可跑
    req2["expected_source_digest"] = old["source_digest"].clone();
    let stale = run_ok("recipe-card", &req2);
    assert_eq!(stale["status"], "stale");
    assert_eq!(stale["runnable"], false);
    assert!(stale["gaps"].as_array().unwrap().iter().any(|g| g["code"] == "NF-CARD-006"));
    // 源改 digest → 引用 digest 不再匹配 → NF-CARD-003
    let mut req3 = req.clone();
    req3["spec"]["title"] = json!("另一个标题");
    let mm = run_ok("recipe-card", &req3);
    assert_eq!(mm["status"], "blocked", "{mm}");
    assert!(mm["gaps"].as_array().unwrap().iter().any(|g| g["code"] == "NF-CARD-003"));
}

#[test]
fn missing_refs_and_ref_mismatch_are_blocked_and_readable() {
    let mut req = base_req();
    with_verified_example(&mut req);
    let mut no_spec = req.clone();
    no_spec.as_object_mut().unwrap().remove("spec");
    let c = run_ok("recipe-card", &no_spec);
    assert_eq!(c["status"], "blocked");
    assert_eq!(c["runnable"], false);
    let gaps = c["gaps"].as_array().unwrap();
    assert!(gaps.iter().any(|g| g["code"] == "NF-CARD-002" && g["path"] == "$.refs.spec"
        && !g["message"].as_str().unwrap().is_empty() && !g["fix"].as_str().unwrap().is_empty()));
    assert!(c["purpose"].as_str().unwrap().starts_with("unknown"));
    assert_eq!(c["inputs"].as_array().unwrap().len(), 0);
    // id 不一致 → NF-CARD-003
    let mut wrong_id = req.clone();
    wrong_id["spec"]["id"] = json!("other-spec");
    let c2 = run_ok("recipe-card", &wrong_id);
    assert_eq!(c2["status"], "blocked");
    assert!(c2["gaps"].as_array().unwrap().iter().any(|g| g["code"] == "NF-CARD-003"));
}

#[test]
fn example_unverified_or_failed_cannot_be_ready() {
    let mut req = base_req();
    // no example override: spec examples become the example, but unverified
    let c0 = run_ok("recipe-card", &req);
    assert_eq!(c0["example"]["name"], "spec-examples");
    assert_eq!(c0["example"]["last_result"], "unverified");
    assert_eq!(c0["status"], "blocked");
    assert!(c0["gaps"].as_array().unwrap().iter().any(|g| g["code"] == "NF-CARD-005"));
    // failed: output digest mismatch
    with_verified_example(&mut req);
    req["example_results"][0]["output_digest"] = json!("0".repeat(64));
    let cf = run_ok("recipe-card", &req);
    assert_eq!(cf["example"]["last_result"], "failed");
    assert_eq!(cf["status"], "blocked");
    assert!(cf["gaps"].as_array().unwrap().iter().any(|g| g["code"] == "NF-CARD-004"));
    // ok=false also failed
    let mut req2 = base_req();
    with_verified_example(&mut req2);
    req2["example_results"][0]["ok"] = json!(false);
    let cf2 = run_ok("recipe-card", &req2);
    assert_eq!(cf2["example"]["last_result"], "failed");
}

#[test]
fn signals_no_data_is_null_not_fabricated_and_cost_unknown() {
    let mut req = base_req();
    with_verified_example(&mut req);
    let c = run_ok("recipe-card", &req);
    assert_eq!(c["signals"]["runs"], 0);
    assert_eq!(c["signals"]["traffic"]["runs"], 0);
    assert!(c["signals"]["latency"]["p50_ms"].is_null());
    assert!(c["signals"]["latency"]["p95_ms"].is_null());
    assert!(c["signals"]["errors"]["rate"].is_null());
    assert_eq!(c["signals"]["errors"]["by_code"], json!({}));
    assert_eq!(c["signals"]["saturation"]["basis"], "none");
    assert_eq!(c["cost_hint"]["basis"], "unknown");
    // 有失败 run → by_code 分类 + rate
    req["runs"] = json!([
        {"run_id": "a", "ok": true, "duration_ms": 100},
        {"run_id": "b", "ok": false, "duration_ms": 300, "error_code": "NF-ORD-009"},
        {"run_id": "c", "ok": false, "duration_ms": 200, "error_code": "NF-ORD-009"},
        {"run_id": "d", "ok": false, "duration_ms": 500, "error_code": "NF-EXPL-002"}
    ]);
    let c2 = run_ok("recipe-card", &req);
    assert_eq!(c2["signals"]["runs"], 4);
    assert_eq!(c2["signals"]["errors"]["by_code"]["NF-ORD-009"], 2);
    assert_eq!(c2["signals"]["errors"]["by_code"]["NF-EXPL-002"], 1);
    assert_eq!(c2["traffic"]["runs"], Value::Null); // 无顶层 traffic（放 signals.traffic）
    assert_eq!(c2["signals"]["errors"]["failed"], 3);
    assert_eq!(c2["signals"]["errors"]["total"], 4);
    assert_eq!(c2["signals"]["errors"]["rate_ppm"], 750000);
}

#[test]
fn schema_rejects_bad_card_but_projection_requires_recipe_schema() {
    let bad = json!({"schema": "nf-recipe/1", "id": "rcp-bad"});
    let env = dispatch("recipe-card", &json!({"recipe": bad}));
    assert_eq!(env.exit, 3);
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-E-002");
}

#[test]
fn recipe_card_perf_budget() {
    if std::env::var("NF_RUN_RECIPE_PERF").ok().as_deref() != Some("1") {
        return;
    }
    use std::time::Instant;
    let mut req = base_req();
    with_verified_example(&mut req);
    req["runs"] = runs();
    let _warm = run_ok("recipe-card", &req);

    // 单卡读/渲染 p95 ≤ 50 ms
    let mut ms: Vec<f64> = Vec::new();
    for _ in 0..200 {
        let t = Instant::now();
        let c = run_ok("recipe-card", &req);
        assert_eq!(c["status"], "ready");
        ms.push(t.elapsed().as_secs_f64() * 1000.0);
    }
    ms.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let p95 = ms[(ms.len() as f64 * 0.95).ceil() as usize - 1];

    // 1,000 个 recipe 的卡生成 p95 ≤ 200 ms
    let mut ms1k: Vec<f64> = Vec::new();
    for i in 0..1000u32 {
        let mut r = req.clone();
        r["recipe"]["id"] = json!(format!("rcp-perf-{i:04}"));
        let t = Instant::now();
        let c = run_ok("recipe-card", &r);
        assert_eq!(c["status"], "ready");
        ms1k.push(t.elapsed().as_secs_f64() * 1000.0);
    }
    ms1k.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let p95k = ms1k[(ms1k.len() as f64 * 0.95).ceil() as usize - 1];

    // 4 个信号聚合（20 runs）≤ 100 ms：一次 card 生成含 signals
    let t = Instant::now();
    let c = run_ok("recipe-card", &req);
    let sig_ms = t.elapsed().as_secs_f64() * 1000.0;
    assert_eq!(c["signals"]["runs"], 20);

    assert!(p95 <= 50.0, "单卡 p95 应 <= 50ms，实际 {p95}");
    assert!(p95k <= 200.0, "1000 recipe p95 应 <= 200ms，实际 {p95k}");
    assert!(sig_ms <= 100.0, "signals 聚合应 <= 100ms，实际 {sig_ms}");
    println!("RECIPE PERF single_p95_ms={p95:.3} recipes_1k_p95_ms={p95k:.3} signals_ms={sig_ms:.3}");
}
