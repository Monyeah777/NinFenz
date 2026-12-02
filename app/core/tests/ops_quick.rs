//! quick-assemble：草稿 → 投影 → plan → assemble（复用既有引擎）。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::json;

#[test]
fn quick_assemble_renders_sections_and_slots() {
    let d = run_ok("draft-create", &json!({"title": "演示", "text": "# 开篇\n\n正文甲\n\n## 结尾\n\n正文乙"}));
    let out = run_ok("quick-assemble", &json!({"draft": d}));
    assert_eq!(out["meta"]["schema"], "nf-assemble-result/1");
    assert!(out["markdown"].as_str().unwrap().contains("开篇"));
    assert!(out["markdown"].as_str().unwrap().contains("正文甲"));
    assert!(out["markdown"].as_str().unwrap().contains("正文乙"));
    assert_eq!(out["spec"]["schema"], "nf-md-spec/1");
    assert_eq!(out["plan"]["schema"], "nf-assembly-plan/1");
}

#[test]
fn quick_assemble_is_deterministic() {
    let d = run_ok("draft-create", &json!({"title": "t", "text": "# 一\n\n甲"}));
    let one = run_ok("quick-assemble", &json!({"draft": d.clone()}));
    let two = run_ok("quick-assemble", &json!({"draft": d}));
    assert_eq!(one["markdown"], two["markdown"]);
    assert_eq!(one["meta"]["digest"], two["meta"]["digest"]);
}
