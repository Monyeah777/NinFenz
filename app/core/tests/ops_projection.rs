//! draft-to-spec：正文投影成结构（Spec），不复制正文到结构定义。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::json;

#[test]
fn draft_projects_to_spec_with_sections_and_slots() {
    let d = run_ok(
        "draft-create",
        &json!({"title": "演示", "text": "# 开篇\n\n第一段\n\n第二段\n\n## 结尾\n\n收束"}),
    );
    let spec = run_ok("draft-to-spec", &json!({"draft": d}));
    assert_eq!(spec["schema"], "nf-md-spec/1");
    assert_eq!(spec["sections"].as_array().unwrap().len(), 2);
    assert_eq!(spec["slots"].as_array().unwrap().len(), 3);
    assert_eq!(spec["sections"][0]["title"], "开篇");
    // 结构自洽：slot.section 出现在 sections[].slots
    let sec0 = spec["sections"][0]["id"].as_str().unwrap();
    let slot0 = &spec["slots"][0];
    assert_eq!(slot0["section"], sec0);
    assert!(spec["sections"][0]["slots"]
        .as_array()
        .unwrap()
        .iter()
        .any(|s| s == &slot0["id"]));
    let report = run_ok("spec-validate", &json!({"spec": spec}));
    assert_eq!(report["verdict"], "pass");
}

#[test]
fn heading_only_draft_gets_fallback_slot() {
    let d = run_ok(
        "draft-create",
        &json!({"blocks": [{"id": "b_01", "type": "heading", "text": "只有标题", "level": 2}]}),
    );
    let spec = run_ok("draft-to-spec", &json!({"draft": d}));
    assert_eq!(spec["slots"].as_array().unwrap().len(), 1);
    assert_eq!(spec["slots"][0]["id"], "SLT-01");
}
