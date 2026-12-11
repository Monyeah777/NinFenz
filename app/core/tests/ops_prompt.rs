//! prompt-compile：nf-md-spec/1 + 已给素材 → nf-prompt-pack/1。
//!
//! 覆盖：确定性、约束逐条、素材嵌入、visible_if 跳过、未知槽位、空 slots、
//! 绝对路径/密钥拒绝、bundle 分段一致、schema 正例、style/lang 透传。

#[path = "common/mod.rs"]
mod common;

use common::*;
use nf_app_core::canonical::digest_value;
use nf_app_core::schema;
use serde_json::{json, Value};

fn base_spec() -> Value {
    json!({
        "schema": "nf-md-spec/1",
        "id": "prompt-demo",
        "title": "演示规范",
        "domain": "写作",
        "version": "1.0.0",
        "heading_level": 2,
        "sections": [
            {"id": "SEC-01", "title": "开篇", "order": 1, "required": true, "slots": ["SLT-01"]},
            {"id": "SEC-02", "title": "承接", "order": 2, "required": true, "slots": ["SLT-02", "SLT-03"]}
        ],
        "slots": [
            {
                "id": "SLT-01",
                "name": "开篇主题句",
                "section": "SEC-01",
                "kind": "text",
                "required": true,
                "constraints": [
                    {"op": "min_chars", "value": 1},
                    {"op": "max_chars", "value": 200},
                    {"op": "max_tokens", "value": 100},
                    {"op": "non_empty"},
                    {"op": "starts_with", "value": "开篇"},
                    {"op": "ends_with", "value": "结尾"},
                    {"op": "pattern", "value": "^.{1,200}$"}
                ],
                "examples": ["雨夜，灯灭之前别回头。", "开篇先立悬念。"],
                "acceptance": ["A-01", "A-02"],
                "budget": {"max_chars": 200, "max_tokens": 100}
            },
            {
                "id": "SLT-02",
                "name": "承接段",
                "section": "SEC-02",
                "kind": "text",
                "required": true,
                "constraints": [{"op": "max_chars", "value": 500}],
                "examples": [],
                "acceptance": ["A-03"],
                "budget": {"max_chars": 500}
            },
            {
                "id": "SLT-03",
                "name": "可选附录",
                "section": "SEC-02",
                "kind": "list",
                "required": false,
                "constraints": [],
                "examples": [],
                "acceptance": ["A-03"],
                "budget": {"max_chars": 300},
                "visible_if": {"slot": "SLT-01", "equals": "需要附录"}
            }
        ],
        "constraints": [],
        "acceptance": [
            {"id": "A-01", "description": "开篇必须有主题句", "severity": "error"},
            {"id": "A-02", "description": "开篇不得超长", "severity": "warn"},
            {"id": "A-03", "description": "承接内容与开篇一致", "severity": "error"}
        ],
        "references": []
    })
}

fn compile_ok(spec: &Value, inputs: Value) -> Value {
    run_ok("prompt-compile", &json!({"spec": spec, "inputs": inputs}))
}

#[test]
fn same_input_is_byte_identical() {
    let spec = base_spec();
    let req = json!({"spec": spec, "inputs": {"SLT-01": "开篇素材"}});
    let first = run_ok("prompt-compile", &req);
    let second = run_ok("prompt-compile", &req);
    assert_eq!(
        canon(&first),
        canon(&second),
        "同输入两次输出必须逐字节相同"
    );
    assert_eq!(
        first["spec_digest"].as_str().unwrap_or(""),
        digest_value(&spec).unwrap(),
        "spec_digest 必须是 spec 的 canonical sha256"
    );
    assert_eq!(first["spec_digest"].as_str().unwrap_or("").len(), 64);
    assert_eq!(schema::validate("nf-prompt-pack", &first).len(), 0);
    assert_eq!(first["schema"], "nf-prompt-pack/1");
}

#[test]
fn tasks_follow_section_order_and_slots_order() {
    let mut spec = base_spec();
    // 打乱 sections 数组顺序，输出仍须按 order 排序
    let sections = spec["sections"].as_array().unwrap().clone();
    spec["sections"] = json!([sections[1].clone(), sections[0].clone()]);
    let out = compile_ok(&spec, json!({}));
    let tasks = out["tasks"].as_array().unwrap();
    assert_eq!(tasks.len(), 3);
    let ids: Vec<&str> = tasks.iter().map(|t| t["id"].as_str().unwrap()).collect();
    assert_eq!(ids, vec!["T01", "T02", "T03"]);
    let secs: Vec<&str> = tasks
        .iter()
        .map(|t| t["section_id"].as_str().unwrap())
        .collect();
    assert_eq!(secs, vec!["SEC-01", "SEC-02", "SEC-02"]);
    let slots: Vec<&str> = tasks
        .iter()
        .map(|t| t["slot_id"].as_str().unwrap())
        .collect();
    assert_eq!(slots, vec!["SLT-01", "SLT-02", "SLT-03"]);
    assert_eq!(tasks[0]["title"], "开篇主题句");
    assert_eq!(tasks[0]["kind"], "text");
}

#[test]
fn constraints_are_translated_into_prompt() {
    let out = compile_ok(&base_spec(), json!({}));
    let prompt = out["tasks"][0]["prompt"].as_str().unwrap();
    for needle in [
        "至少 1 个字符",
        "不超过 200 个字符",
        "不超过 100 个 token",
        "内容不得为空",
        "必须以「开篇」开头",
        "必须以「结尾」结尾",
        "必须匹配正则 ^.{1,200}$",
        "不要解释",
        "不要添加标题层级以外的内容",
        "不要编造事实",
        "不要输出绝对路径",
        "密钥/令牌",
        "正文内不得出现独占一行的 ---",
        "开篇必须有主题句",
        "雨夜，灯灭之前别回头。",
    ] {
        assert!(
            prompt.contains(needle),
            "prompt 缺少约束/要求片段：{needle}"
        );
    }
    // acceptance 逐条进入任务与通过标准
    let acceptance = out["tasks"][0]["acceptance"].as_array().unwrap();
    assert_eq!(acceptance.len(), 2);
    assert_eq!(acceptance[1]["id"], "A-02");
    assert_eq!(acceptance[1]["severity"], "warn");
}

#[test]
fn given_material_is_embedded_verbatim() {
    let text = "用户给定的素材：雨夜旧城，灯灭之后。";
    let out = compile_ok(&base_spec(), json!({"SLT-01": text}));
    let prompt = out["tasks"][0]["prompt"].as_str().unwrap();
    assert!(prompt.contains(text), "已给素材必须原文嵌入");
}

#[test]
fn visible_if_missing_dependency_is_skipped() {
    let out = compile_ok(&base_spec(), json!({}));
    let tasks = out["tasks"].as_array().unwrap();
    assert_eq!(tasks.len(), 3);
    assert_eq!(tasks[2]["skipped"], true);
    let bundle = out["bundle_markdown"].as_str().unwrap();
    assert!(!bundle.contains("## T03"), "被跳过的任务不得进入 bundle");
    assert_eq!(bundle.matches("## T").count(), 2);
}

#[test]
fn visible_if_satisfied_dependency_is_included() {
    let out = compile_ok(&base_spec(), json!({"SLT-01": "需要附录"}));
    let tasks = out["tasks"].as_array().unwrap();
    assert_eq!(tasks[2]["skipped"], false);
    let bundle = out["bundle_markdown"].as_str().unwrap();
    assert!(bundle.contains("## T03 · 可选附录"));
    assert_eq!(bundle.matches("## T").count(), 3);
}

#[test]
fn unknown_input_slot_is_nf_ai_004() {
    let spec = base_spec();
    let env = run_err(
        "prompt-compile",
        &json!({"spec": spec, "inputs": {"SLT-99": "来路不明"}}),
        1,
        "NF-AI-004",
    );
    let message = env.error.as_ref().unwrap()["message"]
        .as_str()
        .unwrap_or("");
    assert!(
        message.contains("请"),
        "错误 message 必须带修复指引：{message}"
    );
    assert_eq!(env.result.unwrap()["verdict"], "fail");
}

#[test]
fn empty_slots_is_nf_ai_003() {
    let mut spec = base_spec();
    spec["slots"] = json!([]);
    run_err("prompt-compile", &json!({"spec": spec}), 1, "NF-AI-003");
}

#[test]
fn invalid_spec_is_exit1_with_guidance() {
    let mut spec = base_spec();
    spec["version"] = json!("1.0");
    let env = run_err("prompt-compile", &json!({"spec": spec}), 1, "NF-AI-003");
    let message = env.error.as_ref().unwrap()["message"]
        .as_str()
        .unwrap_or("");
    assert!(
        message.contains("请"),
        "spec 非法也必须给修复指引：{message}"
    );
}

#[test]
fn absolute_path_material_is_rejected() {
    let env = dispatch(
        "prompt-compile",
        &json!({"spec": base_spec(), "inputs": {"SLT-01": "参考 D:\\secret\\a.txt"}}),
    );
    assert_eq!(env.exit, 1);
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-AI-003");
    let message = env.error.as_ref().unwrap()["message"]
        .as_str()
        .unwrap_or("");
    assert!(
        message.contains("请"),
        "绝对路径拒绝必须给修复指引：{message}"
    );
}

#[test]
fn secret_shaped_material_is_rejected() {
    for material in [
        "sk-live-abc123",
        "ghp_abcdefghijklmnop",
        "Authorization: Bearer abc.def.ghi",
        "api_key: 123456",
        "-----BEGIN PRIVATE KEY-----",
    ] {
        let env = dispatch(
            "prompt-compile",
            &json!({"spec": base_spec(), "inputs": {"SLT-01": material}}),
        );
        assert_eq!(env.exit, 1, "素材 {material} 应被拒绝");
        assert_eq!(
            env.error.as_ref().unwrap()["code"],
            "NF-AI-003",
            "素材 {material} 错误码不符"
        );
    }
}

#[test]
fn bundle_segments_match_tasks() {
    let out = compile_ok(&base_spec(), json!({"SLT-01": "需要附录"}));
    let bundle = out["bundle_markdown"].as_str().unwrap();
    let tasks = out["tasks"].as_array().unwrap();
    let visible: usize = tasks
        .iter()
        .filter(|t| t["skipped"] == json!(false))
        .count();
    assert_eq!(bundle.matches("## T").count(), visible);
    assert_eq!(bundle.matches("\n---\n").count(), visible - 1);
    assert!(bundle.starts_with("## T01 · 开篇主题句\n\n"));
    // 每个分段都能被「批量导入」按 --- 切开
    let parts: Vec<&str> = bundle.split("\n---\n").collect();
    assert_eq!(parts.len(), visible);
    for part in parts {
        assert!(part.starts_with("## T"));
    }
}

#[test]
fn style_and_lang_are_passed_through() {
    let out = run_ok(
        "prompt-compile",
        &json!({
            "spec": base_spec(),
            "inputs": {"SLT-01": "开篇素材"},
            "style": "冷峻克制",
            "lang": "zh"
        }),
    );
    assert_eq!(out["style"], "冷峻克制");
    assert_eq!(out["lang"], "zh");
    let prompt = out["tasks"][0]["prompt"].as_str().unwrap();
    assert!(prompt.contains("写作风格：冷峻克制。"));
    // 无环境字段：顶层键集合固定
    let keys: Vec<&str> = out
        .as_object()
        .unwrap()
        .keys()
        .map(|k| k.as_str())
        .collect();
    assert_eq!(
        keys,
        vec![
            "bundle_markdown",
            "lang",
            "schema",
            "spec_digest",
            "style",
            "tasks"
        ]
    );
}
