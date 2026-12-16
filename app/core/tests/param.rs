//! V6-09 S1：parameter_schema 校验（类型/enum/约束/required/unknown/default/$ref）与 param-table / diff。

#[path = "common/mod.rs"]
mod common;

use common::*;
use nf_app_core::canonical::digest_allow_float;
use nf_app_core::schema;
use serde_json::{json, Value};

fn schema() -> Value {
    json!({
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "nf:recipe:rcp-creator-pack:params:1.2.0",
        "type": "object", "additionalProperties": false,
        "properties": {
            "tone": {"$ref": "#/$defs/tone"},
            "max_words": {"type": "integer", "minimum": 300, "maximum": 5000, "default": 1200,
                          "title": "字数上限", "description": "正文目标长度", "x-unit": "字"},
            "strict": {"type": "boolean", "default": false},
            "headline": {"type": "string", "minLength": 2, "maxLength": 10, "pattern": "^[A-Za-z]+$"},
            "level": {"type": "integer", "const": 3}
        },
        "required": ["tone"],
        "$defs": {
            "tone": {"type": "string", "enum": ["formal", "friendly"], "default": "formal",
                     "title": "语气", "description": "成文的正式程度", "examples": ["formal"]}
        }
    })
}

fn check(values: Value) -> Value {
    run_ok("param-validate", &json!({"schema": schema(), "values": values}))
}

#[test]
fn valid_values_defaults_and_digest() {
    let c = check(json!({"max_words": 2000, "headline": "Title"}));
    assert_eq!(c["schema"], "nf-param-check/1");
    assert_eq!(c["ok"], true);
    assert!(c["issues"].as_array().unwrap().is_empty());
    // default：tone=formal / strict=false 进 effective，并标 defaulted
    assert_eq!(c["effective"]["tone"], "formal");
    assert_eq!(c["effective"]["strict"], false);
    assert_eq!(c["effective"]["max_words"], 2000);
    let def: Vec<&str> = c["defaulted"].as_array().unwrap().iter().map(|x| x.as_str().unwrap()).collect();
    assert!(def.contains(&"tone") && def.contains(&"strict"));
    let ov: Vec<&str> = c["overridden"].as_array().unwrap().iter().map(|x| x.as_str().unwrap()).collect();
    assert!(ov.contains(&"max_words") && ov.contains(&"headline"));
    assert_eq!(c["parameters_digest"].as_str().unwrap().len(), 64);
    assert_eq!(c["schema_digest"].as_str().unwrap().len(), 64);
    // 同 schema+explicit → 同 digest；key 顺序无关
    let c2 = check(json!({"headline": "Title", "max_words": 2000}));
    assert_eq!(c2["parameters_digest"], c["parameters_digest"]);
    // 换一个参数 → digest 变
    let c3 = check(json!({"max_words": 2001, "headline": "Title"}));
    assert_ne!(c3["parameters_digest"], c["parameters_digest"]);
    assert!(schema::validate("nf-param-check", &c).is_empty());
}

#[test]
fn required_type_enum_constraints_unknown_are_all_reported_at_once() {
    // required（owner 没有 default）
    let mut s2 = schema();
    s2["properties"]["owner"] = json!({"type": "string"});
    s2["required"] = json!(["tone", "owner"]);
    let env = run_ok("param-validate", &json!({"schema": s2, "values": {}}));
    assert_eq!(env["ok"], false);
    let iss = env["issues"].as_array().unwrap();
    assert!(iss.iter().any(|i| i["code"] == "NF-PARAM-002" && i["path"] == "$.owner"), "{iss:?}");
    // 类型：不偷偷强转
    let e = check(json!({"tone": "formal", "max_words": "5"}));
    assert_eq!(e["ok"], false);
    assert!(e["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-PARAM-001" && i["path"] == "$.max_words"));
    let e2 = check(json!({"tone": "formal", "strict": "true"}));
    assert_eq!(e2["ok"], false);
    // enum / const
    let e3 = check(json!({"tone": "angry"}));
    assert!(e3["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-PARAM-003" && i["path"] == "$.tone"));
    let e4 = check(json!({"tone": "formal", "level": 4}));
    assert!(e4["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-PARAM-003" && i["path"] == "$.level"));
    // min/max/length/pattern
    let e5 = check(json!({"tone": "formal", "max_words": 100}));
    assert!(e5["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-PARAM-004" && i["path"] == "$.max_words"));
    let e6 = check(json!({"tone": "formal", "headline": "x"}));
    assert_eq!(e6["issues"].as_array().unwrap()[0]["code"], "NF-PARAM-004");
    let e7 = check(json!({"tone": "formal", "headline": "ABCDEFGHIJK"}));
    assert!(e7["issues"].as_array().unwrap().iter().any(|i| i["path"] == "$.headline"));
    let e8 = check(json!({"tone": "formal", "headline": "abc123"}));
    assert!(e8["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-PARAM-004" && i["path"] == "$.headline"));
    // unknown
    let e9 = check(json!({"tone": "formal", "extra": 1}));
    assert!(e9["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-PARAM-005" && i["path"] == "$.extra"));
    // 一次列全：同时 type + enum + unknown
    let all = check(json!({"tone": "angry", "max_words": "5", "extra": 1}));
    assert!(all["issues"].as_array().unwrap().len() >= 3, "{all}");
    // 非法时 parameters_digest = null
    assert!(all["parameters_digest"].is_null());
    // 所有 issue 都带 path/message/fix
    for i in all["issues"].as_array().unwrap() {
        assert!(!i["path"].as_str().unwrap().is_empty());
        assert!(!i["message"].as_str().unwrap().is_empty());
        assert!(!i["fix"].as_str().unwrap().is_empty());
        assert!(i["code"].as_str().unwrap().starts_with("NF-PARAM-"));
    }
}

#[test]
fn schema_shape_unsupported_keywords_and_bad_default_fail_closed() {
    // 根缺 additionalProperties:false
    let mut bad = schema();
    bad.as_object_mut().unwrap().remove("additionalProperties");
    let e = run_ok("param-validate", &json!({"schema": bad, "values": {"tone": "formal"}}));
    assert_eq!(e["ok"], false);
    assert!(e["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-PARAM-007"));
    // 不支持的 keyword：if/then、nested properties、items
    let mut s = schema();
    s["properties"]["tone"]["if"] = json!({"const": "formal"});
    let e2 = run_ok("param-validate", &json!({"schema": s, "values": {"tone": "formal"}}));
    assert_eq!(e2["ok"], false);
    assert!(e2["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-PARAM-006"));
    let mut s2 = schema();
    s2["properties"]["tone"]["items"] = json!({"type": "string"});
    let e3 = run_ok("param-validate", &json!({"schema": s2, "values": {"tone": "formal"}}));
    assert!(e3["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-PARAM-006"));
    // default 自身不合法 → NF-PARAM-008
    let mut s3 = schema();
    s3["properties"]["max_words"]["default"] = json!(100);
    let e4 = run_ok("param-validate", &json!({"schema": s3, "values": {"tone": "formal"}}));
    assert!(e4["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-PARAM-008"));
    // values 不是 object
    let e5 = run_ok("param-validate", &json!({"schema": schema(), "values": []}));
    assert_eq!(e5["ok"], false);
    assert!(e5["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-PARAM-009"));
}

#[test]
fn table_rows_come_from_schema_and_ref() {
    let recipe = json!({"schema": "nf-recipe/1", "id": "rcp-demo", "version": "1.2.0",
        "parameter_schema": schema()});
    let t = run_ok("param-table", &json!({"recipe": recipe}));
    assert_eq!(t["schema"], "nf-param-table/1");
    assert_eq!(t["has_schema"], true);
    assert_eq!(t["schema_digest"], digest_allow_float(&schema()));
    assert_eq!(t["recipe_ref"]["id"], "rcp-demo");
    assert!(t["issues"].as_array().unwrap().is_empty());
    assert!(schema::validate("nf-param-table", &t).is_empty(), "{:?}", schema::validate("nf-param-table", &t));
    let rows = t["rows"].as_array().unwrap();
    assert_eq!(rows.len(), 5);
    let tone = rows.iter().find(|r| r["name"] == "tone").unwrap();
    assert_eq!(tone["type"], "string");
    assert_eq!(tone["required"], true);
    assert_eq!(tone["has_default"], true);
    assert_eq!(tone["default"], "formal");
    assert_eq!(tone["enum"], json!(["formal", "friendly"]));
    assert_eq!(tone["title"], "语气");
    assert_eq!(tone["deprecated"], false);
    let mw = rows.iter().find(|r| r["name"] == "max_words").unwrap();
    assert_eq!(mw["constraints"]["minimum"], 300);
    assert_eq!(mw["constraints"]["maximum"], 5000);
    assert_eq!(mw["has_default"], true);
    let hl = rows.iter().find(|r| r["name"] == "headline").unwrap();
    assert_eq!(hl["has_default"], false);
    assert!(hl["default"].is_null());
    assert_eq!(hl["constraints"]["pattern"], "^[A-Za-z]+$");
    // 无 parameter_schema → has_schema false
    let t2 = run_ok("param-table", &json!({"recipe": {"id": "rcp-x", "version": "1.0.0"}}));
    assert_eq!(t2["has_schema"], false);
    assert_eq!(t2["rows"], json!([]));
}

#[test]
fn diff_reports_changed_added_removed_and_source_changes_only() {
    let d = run_ok("param-diff", &json!({
        "left": {"tone": "formal", "max_words": 1200, "old": true},
        "right": {"tone": "formal", "max_words": 1500, "new": "x"},
        "left_defaulted": ["tone"], "right_defaulted": ["tone"]
    }));
    assert_eq!(d["schema"], "nf-param-diff/1");
    assert_eq!(d["same"], false);
    assert!(schema::validate("nf-param-diff", &d).is_empty());
    let changes = d["changes"].as_array().unwrap();
    assert_eq!(d["counts"]["changed"], 1);
    assert_eq!(d["counts"]["added"], 1);
    assert_eq!(d["counts"]["removed"], 1);
    let c = changes.iter().find(|x| x["name"] == "max_words").unwrap();
    assert_eq!(c["kind"], "changed");
    assert_eq!(c["old"], 1200);
    assert_eq!(c["new"], 1500);
    let a = changes.iter().find(|x| x["name"] == "new").unwrap();
    assert_eq!(a["kind"], "added");
    let r = changes.iter().find(|x| x["name"] == "old").unwrap();
    assert_eq!(r["kind"], "removed");
    // 相同 → 无噪音
    let same = run_ok("param-diff", &json!({"left": {"a": 1}, "right": {"a": 1}}));
    assert_eq!(same["same"], true);
    assert_eq!(same["changes"], json!([]));
    // 值相同但来源不同（default ↔ explicit）→ source_changed，不丢
    let sc = run_ok("param-diff", &json!({"left": {"tone": "formal"}, "right": {"tone": "formal"},
                                          "left_defaulted": ["tone"]}));
    assert_eq!(sc["same"], false);
    assert_eq!(sc["changes"][0]["kind"], "source_changed");
    assert_eq!(sc["changes"][0]["old_source"], "default");
    assert_eq!(sc["changes"][0]["new_source"], "explicit");
}

#[test]
fn param_perf_budget_100_params() {
    if std::env::var("NF_RUN_PARAM_PERF").ok().as_deref() != Some("1") {
        return;
    }
    use std::time::Instant;
    let mut props = serde_json::Map::new();
    let mut values = serde_json::Map::new();
    for i in 0..100u32 {
        props.insert(format!("p{i:03}"), json!({"type": "integer", "minimum": 0, "maximum": 1000,
            "default": i, "title": format!("参数{i}"), "description": "perf参数"}));
        values.insert(format!("p{i:03}"), json!(i));
    }
    let schema = json!({"type": "object", "additionalProperties": false,
        "properties": Value::Object(props), "required": ["p000"]});
    let req = json!({"schema": schema, "values": Value::Object(values)});
    let _ = run_ok("param-validate", &req);
    let mut ms: Vec<f64> = Vec::new();
    for _ in 0..25 {
        let t = Instant::now();
        let c = run_ok("param-validate", &req);
        assert_eq!(c["ok"], true);
        ms.push(t.elapsed().as_secs_f64() * 1000.0);
    }
    ms.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let p95 = ms[(ms.len() as f64 * 0.95).ceil() as usize - 1];

    let recipe = json!({"schema": "nf-recipe/1", "id": "rcp-perf", "version": "1.0.0",
        "title": "perf", "form": "longform", "parameter_schema": schema});
    let _ = run_ok("param-table", &json!({"recipe": recipe}));
    let mut ts: Vec<f64> = Vec::new();
    for _ in 0..25 {
        let t = Instant::now();
        let tb = run_ok("param-table", &json!({"recipe": recipe}));
        assert_eq!(tb["rows"].as_array().unwrap().len(), 100);
        ts.push(t.elapsed().as_secs_f64() * 1000.0);
    }
    ts.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let tp95 = ts[(ts.len() as f64 * 0.95).ceil() as usize - 1];

    // 同参数两次 canonical digest 一致
    let d1 = run_ok("param-validate", &req)["parameters_digest"].clone();
    let d2 = run_ok("param-validate", &req)["parameters_digest"].clone();
    assert_eq!(d1, d2);
    assert!(p95 <= 20.0, "100 参数校验 p95 应 <= 20ms，实际 {p95}");
    assert!(tp95 <= 100.0, "100 参数表单生成 p95 应 <= 100ms，实际 {tp95}");
    println!("PARAM PERF validate_p95_ms={p95:.3} table_p95_ms={tp95:.3}");
}
