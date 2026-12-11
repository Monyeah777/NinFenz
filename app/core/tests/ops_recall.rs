//! C1/C2 召回与排序 v0：`module-recall` 的判据。
//!
//! 覆盖：
//! - 硬过滤（accepts.pipelines / accepts.assets）逐条给理由；
//! - 排序只由可解释信号决定，并列按 id 升序，输入顺序不影响结果；
//! - 没有历史就报缺信号（不用 0 冒充「跑过但没成功」）；
//! - 同一请求两次调用逐字节一致（rankner 版本固定 ⇒ 可复算）。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::{json, Value};

fn module(id: &str, title: &str, pipelines: &[&str], assets: &[&str], blocks: &[&str]) -> Value {
    json!({
        "schema": "nf-module/1",
        "id": id,
        "version": "1.0.0",
        "title": title,
        "kind": "section",
        "accepts": {"pipelines": pipelines, "assets": assets},
        "emits": {"blocks": blocks},
        "template": "## {{SLT-01}}\n"
    })
}

fn req(modules: Vec<Value>) -> Value {
    json!({
        "need": "写一份产品简报：先给结论，再列要点",
        "pipeline": "P00",
        "assets": ["report"],
        "modules": modules,
    })
}

#[test]
fn filters_incompatible_modules_with_reasons() {
    let ok = module(
        "mod-ok",
        "产品简报 结论 要点",
        &["P00"],
        &["report"],
        &["section", "paragraph"],
    );
    let wrong_pipeline = module("mod-p1", "别家管线", &["P99"], &["report"], &["section"]);
    let wrong_asset = module("mod-a1", "只要数据的", &["*"], &["dataset"], &["table"]);
    let out = run_ok("module-recall", &req(vec![ok, wrong_pipeline, wrong_asset]));

    assert_eq!(out["schema"], "nf-module-recall/1");
    assert_eq!(out["considered"], 3);
    assert_eq!(out["eligible"], 1);
    assert_eq!(out["candidates"][0]["id"], "mod-ok");

    let rejected = out["rejected"].as_array().unwrap();
    assert_eq!(rejected.len(), 2);
    let by_id: Vec<&str> = rejected.iter().map(|r| r["id"].as_str().unwrap()).collect();
    assert_eq!(by_id, vec!["mod-p1", "mod-a1"]);
    assert!(rejected[0]["reason"].as_str().unwrap().contains("P00"));
    assert!(rejected[1]["reason"].as_str().unwrap().contains("report"));
    assert!(rejected[1]["reason"].as_str().unwrap().contains("dataset"));
}

#[test]
fn wildcard_accepts_match_anything() {
    let m = module("mod-any", "产品简报", &["*"], &["*"], &["section"]);
    let out = run_ok("module-recall", &req(vec![m]));
    assert_eq!(out["eligible"], 1);
    assert_eq!(out["candidates"][0]["id"], "mod-any");
}

#[test]
fn orders_by_score_then_id() {
    // 命中越多分越高；两个 0 命中的必须按 id 升序稳定。
    let hit2 = module("mod-bb", "简报 结论", &["P00"], &["report"], &["section"]);
    let hit0a = module("mod-cc", "zzz", &["P00"], &["report"], &["section"]);
    let hit0b = module("mod-dd", "yyy", &["P00"], &["report"], &["section"]);
    let out = run_ok("module-recall", &req(vec![hit0b, hit2, hit0a]));
    let ids: Vec<&str> = out["candidates"]
        .as_array()
        .unwrap()
        .iter()
        .map(|c| c["id"].as_str().unwrap())
        .collect();
    assert_eq!(ids, vec!["mod-bb", "mod-cc", "mod-dd"]);
    let score: Vec<u64> = out["candidates"]
        .as_array()
        .unwrap()
        .iter()
        .map(|c| c["score"].as_u64().unwrap())
        .collect();
    assert!(score[0] > score[1], "{score:?}");
    assert_eq!(score[1], score[2], "同分必须同分，不靠浮点抖动");
}

#[test]
fn without_history_reports_missing_signals() {
    let m = module(
        "mod-ok",
        "产品简报 结论",
        &["P00"],
        &["report"],
        &["section"],
    );
    let out = run_ok("module-recall", &req(vec![m]));
    let missing: Vec<&str> = out["signals_missing"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v.as_str().unwrap())
        .collect();
    assert_eq!(missing, vec!["freq", "success", "recency"]);
    assert_eq!(out["candidates"][0]["signals"], json!(["context"]));
    assert_eq!(out["candidates"][0]["freq"], 0);
}

#[test]
fn history_outweighs_context() {
    // A：0 命中但历史满格（频次/成功/近期各 1000）→ 550；
    // B：4 个词命中（上下文 1000）→ 450。线性权重必须让 A 在前。
    let a = module("mod-aa", "zzz", &["P00"], &["report"], &["section"]);
    let b = module(
        "mod-bb",
        "产品简报 结论 要点",
        &["P00"],
        &["report"],
        &["section"],
    );
    let mut r = req(vec![b, a]);
    r["history"] = json!([
        {"module": "mod-aa", "uses": 10, "wins": 10, "recent_rank": 0}
    ]);
    let out = run_ok("module-recall", &r);
    let ids: Vec<&str> = out["candidates"]
        .as_array()
        .unwrap()
        .iter()
        .map(|c| c["id"].as_str().unwrap())
        .collect();
    assert_eq!(ids, vec!["mod-aa", "mod-bb"]);
    assert_eq!(out["candidates"][0]["score"], 550);
    assert_eq!(out["candidates"][1]["score"], 450);
    assert_eq!(out["signals_missing"], json!([]));
}

#[test]
fn same_request_is_byte_identical() {
    let modules = vec![
        module("mod-bb", "简报 结论", &["P00"], &["report"], &["section"]),
        module("mod-aa", "要点 简报", &["P00"], &["report"], &["section"]),
    ];
    let r = req(modules);
    let first = run_ok("module-recall", &r);
    let second = run_ok("module-recall", &r);
    assert_eq!(
        nf_app_core::canonical::canonical_string(&first).unwrap(),
        nf_app_core::canonical::canonical_string(&second).unwrap(),
        "同输入两次调用必须逐字节一致"
    );
    assert_eq!(first["ranker"]["version"], "ranker-v0");
    assert_eq!(
        first["ranker"]["weights"],
        json!({"context": 450, "freq": 250, "success": 200, "recency": 100})
    );
}

#[test]
fn limit_is_capped_at_20() {
    let modules: Vec<Value> = (0..25)
        .map(|i| {
            module(
                &format!("mod-m{i:02}"),
                "简报",
                &["P00"],
                &["report"],
                &["section"],
            )
        })
        .collect();
    let out = run_ok("module-recall", &req(modules.clone()));
    assert_eq!(out["candidates"].as_array().unwrap().len(), 20);
    assert_eq!(out["eligible"], 25);

    let mut r = req(modules);
    r["limit"] = json!(0);
    run_err("module-recall", &r, 2, "NF-E-003");
    r["limit"] = json!(21);
    run_err("module-recall", &r, 2, "NF-E-003");
}

#[test]
fn invalid_module_is_rejected_fail_closed() {
    let mut bad = module("mod-bad", "x", &["P00"], &["report"], &["section"]);
    bad.as_object_mut().unwrap().remove("accepts");
    run_err("module-recall", &req(vec![bad]), 3, "NF-E-002");
}

#[test]
fn missing_need_or_pipeline_is_usage_error() {
    let m = module("mod-ok", "简报", &["P00"], &["report"], &["section"]);
    let mut r = req(vec![m.clone()]);
    r.as_object_mut().unwrap().remove("need");
    run_err("module-recall", &r, 2, "NF-E-003");

    let mut r2 = json!({"need": "  ", "pipeline": "P00", "modules": [m]});
    run_err("module-recall", &r2, 2, "NF-E-003");
    r2["need"] = json!("写简报");
    r2.as_object_mut().unwrap().remove("pipeline");
    run_err("module-recall", &r2, 2, "NF-E-003");
}

#[test]
fn reason_terms_are_not_overlapping_fragments() {
    // 「产品简报」的重叠二元组是 产品/品简/简报；展示时必须跳过跨词的「品简」。
    let m = module("mod-brief", "产品简报", &["P00"], &["report"], &["section"]);
    let mut r = req(vec![m]);
    r["need"] = json!("产品简报");
    let out = run_ok("module-recall", &r);
    let terms: Vec<&str> = out["candidates"][0]["hit_terms"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v.as_str().unwrap())
        .collect();
    assert!(
        terms.contains(&"产品") && terms.contains(&"简报"),
        "{terms:?}"
    );
    assert!(
        !terms.contains(&"品简"),
        "跨词碎片不该出现在理由里：{terms:?}"
    );
    let reason = out["candidates"][0]["reason"].as_str().unwrap();
    for t in &terms {
        assert!(reason.contains(t), "理由必须列出命中词：{reason}");
    }
}
