//! V6-09 装配参数表：recipe.parameter_schema（JSON Schema 2020-12 子集）→ 参数表 / 校验 / effective / diff。
//!
//! 只支持有意声明的一小组关键字；遇到不认识的 keyword → NF-PARAM-006，不静默忽略。
//! default 是生效规则：缺省字段按 schema.default 填进 effective 并标 defaulted。

use crate::canonical::{digest_allow_float, digest_value};
use crate::error::{CoreError, OpOutcome};
use crate::ops::req_value;
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;

const TABLE_SCHEMA: &str = "nf-param-table";
const CHECK_SCHEMA: &str = "nf-param-check";
const DIFF_SCHEMA: &str = "nf-param-diff";

fn issue(code: &str, path: impl AsRef<str>, message: impl AsRef<str>, fix: &str) -> Value {
    json!({"code": code, "path": path.as_ref(), "message": message.as_ref(), "fix": fix})
}

fn esc(name: &str) -> String {
    name.replace('~', "~0").replace('/', "~1")
}

fn pth(base: &str, name: &str) -> String {
    format!("{base}.{}", esc(name))
}

fn sha(v: &Value) -> String {
    digest_allow_float(v)
}

fn type_name(v: &Value) -> &'static str {
    match v {
        Value::Null => "null",
        Value::Bool(_) => "boolean",
        Value::Number(n) => if n.is_f64() { "number" } else { "integer" },
        Value::String(_) => "string",
        Value::Array(_) => "array",
        Value::Object(_) => "object",
    }
}

fn type_matches(v: &Value, ty: &Value) -> bool {
    match ty {
        Value::String(s) => type_is(v, s),
        Value::Array(a) => a.iter().any(|t| t.as_str().map(|s| type_is(v, s)).unwrap_or(false)),
        _ => false,
    }
}

fn type_is(v: &Value, s: &str) -> bool {
    match s {
        "string" => v.is_string(),
        "integer" => v.is_i64() || v.is_u64(),
        "number" => v.is_number(),
        "boolean" => matches!(v, Value::Bool(_)),
        "null" => v.is_null(),
        "array" => v.is_array(),
        "object" => v.is_object(),
        _ => false,
    }
}

fn resolve_ref<'a>(root: &'a Value, s: &'a Value) -> Option<&'a Value> {
    let r = s.get("$ref")?.as_str()?;
    let name = r.strip_prefix("#/$defs/")?;
    if name.contains('/') {
        return None;
    }
    root.get("$defs")?.get(name)
}

/// 递归检查 schema 形状 + 关键字白名单（fail-closed）。
fn check_schema(root: &Value, s: &Value, path: &str, is_root: bool, issues: &mut Vec<Value>, depth: usize) {
    if depth > 16 {
        issues.push(issue("NF-PARAM-006", path, "schema $ref 嵌套过深/成环", "去掉环或拆小参数定义"));
        return;
    }
    let Some(obj) = s.as_object() else {
        issues.push(issue("NF-PARAM-006", path, "parameter_schema 节点必须是 JSON object", "按 JSON Schema 对象写"));
        return;
    };
    if let Some(r) = obj.get("$ref") {
        if resolve_ref(root, s).is_none() {
            issues.push(issue("NF-PARAM-006", path, format!("$ref 不支持或不可解析：{r}（只支持内部 #/$defs/<name>）"), "改成 #/$defs/<name> 或内联定义"));
            return;
        }
    }
    let common = ["$schema", "$id", "title", "description", "type", "enum", "const", "minimum", "maximum",
                  "minLength", "maxLength", "pattern", "default", "examples", "deprecated", "$ref", "$defs"];
    let root_only = ["properties", "required", "additionalProperties"];
    for k in obj.keys() {
        let known = common.contains(&k.as_str()) || (is_root && root_only.contains(&k.as_str())) || k.starts_with("x-");
        if !known {
            issues.push(issue("NF-PARAM-006", pth(path, k), format!("不支持的 schema keyword：{k}（v1 fail-closed，不静默忽略）"),
                              "删掉或用 v1 支持的关键字；if/then、array/嵌套 object 当前不支持"));
        }
    }
    if is_root {
        let ty_ok = obj.get("type").and_then(Value::as_str) == Some("object");
        if !ty_ok {
            issues.push(issue("NF-PARAM-007", "$.type", "根 parameter_schema 的 type 必须是 \"object\"", "补 \"type\": \"object\""));
        }
        if obj.get("additionalProperties") != Some(&Value::Bool(false)) {
            issues.push(issue("NF-PARAM-007", "$.additionalProperties", "根 parameter_schema 必须 additionalProperties:false（默认闭合，未知参数拒绝）", "加 \"additionalProperties\": false"));
        }
        if let Some(reqv) = obj.get("required") {
            if !reqv.as_array().map(|a| a.iter().all(Value::is_string)).unwrap_or(false) {
                issues.push(issue("NF-PARAM-007", "$.required", "required 必须是字符串数组", "改 required: [\"name\", ...]"));
            }
        }
        if let Some(props) = obj.get("properties") {
            if let Some(po) = props.as_object() {
                for (name, ps) in po {
                    check_schema(root, ps, &pth(&pth(path, "properties"), name), false, issues, depth + 1);
                }
            } else {
                issues.push(issue("NF-PARAM-007", "$.properties", "properties 必须是对象", "改 properties: {\"name\": {type,...}}"));
            }
        }
        if let Some(defs) = obj.get("$defs").and_then(Value::as_object) {
            for (name, ds) in defs {
                check_schema(root, ds, &pth(&pth(path, "$defs"), name), false, issues, depth + 1);
            }
        }
    } else {
        // 属性级关键字约束
        if let Some(t) = obj.get("type") {
            let ok = match t {
                Value::String(s) => ["string", "integer", "number", "boolean", "null"].contains(&s.as_str()),
                Value::Array(a) => !a.is_empty() && a.iter().all(|x| x.as_str().map(|s| ["string", "integer", "number", "boolean", "null"].contains(&s)).unwrap_or(false)),
                _ => false,
            };
            if !ok {
                issues.push(issue("NF-PARAM-007", pth(path, "type"), "属性 type 只能是标量 type（string/integer/number/boolean/null 或其数组）；v1 不支持 array/object 参数", "改成标量 type"));
            }
        }
        if obj.contains_key("enum") && !obj["enum"].is_array() {
            issues.push(issue("NF-PARAM-007", pth(path, "enum"), "enum 必须是数组", "写一个 JSON 数组"));
        }
        if let Some(p) = obj.get("pattern").and_then(Value::as_str) {
            if regex::Regex::new(p).is_err() {
                issues.push(issue("NF-PARAM-007", pth(path, "pattern"), format!("pattern 不是合法正则：{p}"), "修 pattern"));
            }
        }
        if let Some(d) = obj.get("default") {
            // default 必须通过自己 schema 的基本校验
            let mut sub: Vec<Value> = vec![];
            check_value(root, s, d, &pth(path, "default"), &mut sub, 0);
            if !sub.is_empty() {
                issues.push(issue("NF-PARAM-008", pth(path, "default"), "schema.default 自身不满足该参数 schema 的约束", "修 default 或放宽约束"));
            }
        }
    }
}

fn check_value(root: &Value, s: &Value, v: &Value, path: &str, issues: &mut Vec<Value>, depth: usize) {
    if depth > 16 {
        return;
    }
    let Some(obj) = s.as_object() else { return };
    if obj.contains_key("$ref") {
        if let Some(t) = resolve_ref(root, s) {
            check_value(root, t, v, path, issues, depth + 1);
        }
        return;
    }
    if let Some(ty) = obj.get("type") {
        if !type_matches(v, ty) {
            issues.push(issue("NF-PARAM-001", path, format!("type 不符：期望 {}，实际 {}", ty, type_name(v)), "按 schema type 给值（不做隐式类型转换）"));
            return;
        }
    }
    if let Some(e) = obj.get("enum").and_then(Value::as_array) {
        if !e.iter().any(|x| x == v) {
            issues.push(issue("NF-PARAM-003", path, format!("值 {v} 不在 enum 中"), "改用 enum 允许的值"));
        }
    }
    if let Some(c) = obj.get("const") {
        if c != v {
            issues.push(issue("NF-PARAM-003", path, format!("值 {v} 不等于 const {c}"), "用 const 指定的值"));
        }
    }
    if let Some(n) = v.as_f64() {
        if let Some(m) = obj.get("minimum").and_then(Value::as_f64) {
            if n < m {
                issues.push(issue("NF-PARAM-004", path, format!("{v} < minimum {m}"), "给 >= minimum 的值"));
            }
        }
        if let Some(m) = obj.get("maximum").and_then(Value::as_f64) {
            if n > m {
                issues.push(issue("NF-PARAM-004", path, format!("{v} > maximum {m}"), "给 <= maximum 的值"));
            }
        }
    }
    if let Some(sv) = v.as_str() {
        let n = sv.chars().count() as f64;
        if let Some(m) = obj.get("minLength").and_then(Value::as_f64) {
            if n < m {
                issues.push(issue("NF-PARAM-004", path, format!("长度 {n} < minLength {m}"), "加长该字符串"));
            }
        }
        if let Some(m) = obj.get("maxLength").and_then(Value::as_f64) {
            if n > m {
                issues.push(issue("NF-PARAM-004", path, format!("长度 {n} > maxLength {m}"), "截短该字符串"));
            }
        }
        if let Some(p) = obj.get("pattern").and_then(Value::as_str) {
            if let Ok(re) = regex::Regex::new(p) {
                if !re.is_match(sv) {
                    issues.push(issue("NF-PARAM-004", path, format!("不匹配 pattern {p}"), "按 pattern 的格式修改"));
                }
            }
        }
    }
}

fn effective_body(schema: &Value, values: &Value) -> (Value, Vec<String>, Vec<String>, Vec<Value>) {
    let mut issues: Vec<Value> = Vec::new();
    let root_props = schema.get("properties").and_then(Value::as_object);
    let mut effective = Map::new();
    let mut defaulted: Vec<String> = Vec::new();
    let mut overridden: Vec<String> = Vec::new();
    if let Some(vo) = values.as_object() {
        for (k, v) in vo {
            effective.insert(k.clone(), v.clone());
            overridden.push(k.clone());
        }
    } else {
        issues.push(issue("NF-PARAM-009", "$", "parameters 必须是 JSON object", "parameters 写成 {\"name\": value}"));
    }
    if let Some(props) = root_props {
        for (name, ps) in props {
            let resolved = resolve_ref(schema, ps).unwrap_or(ps);
            if values.as_object().map(|o| o.contains_key(name)).unwrap_or(false) {
                let v = &values[name];
                check_value(schema, ps, v, &pth("$", name), &mut issues, 0);
            } else if let Some(d) = resolved.get("default") {
                effective.insert(name.clone(), d.clone());
                defaulted.push(name.clone());
            }
        }
        if let Some(vo) = values.as_object() {
            for k in vo.keys() {
                if !props.contains_key(k) {
                    issues.push(issue("NF-PARAM-005", &pth("$", k), format!("未知参数：{k}（additionalProperties:false）"), "删掉未知 key 或把它加进 recipe.parameter_schema.properties"));
                }
            }
        }
        if let Some(reqs) = schema.get("required").and_then(Value::as_array) {
            for r in reqs {
                if let Some(rn) = r.as_str() {
                    if !effective.contains_key(rn) {
                        issues.push(issue("NF-PARAM-002", &pth("$", rn), format!("缺少必填参数：{rn}"), "给它一个值（没有 default 的 required 必须先填）"));
                    }
                }
            }
        }
    }
    defaulted.sort();
    overridden.sort();
    let eff = Value::Object(effective);
    (eff, defaulted, overridden, issues)
}

/// op param-validate {schema, values} → nf-param-check/1。
pub fn param_validate(req: &Value) -> OpOutcome {
    let schema = req_value(req, "schema")?;
    let values = req.get("values").cloned().unwrap_or_else(|| json!({}));
    let mut schema_issues: Vec<Value> = Vec::new();
    check_schema(schema, schema, "$", true, &mut schema_issues, 0);
    let (effective, defaulted, overridden, mut issues) = effective_body(schema, &values);
    if !schema_issues.is_empty() {
        issues.extend(schema_issues);
    }
    let schema_digest = sha(schema);
    let pd = sha(&effective);
    let explicit_out = if values.is_object() { values.clone() } else { json!({}) };
    let out = json!({
        "schema": "nf-param-check/1",
        "ok": issues.is_empty(),
        "issues": issues,
        "explicit": explicit_out,
        "effective": effective,
        "defaulted": defaulted,
        "overridden": overridden,
        "parameters_digest": if issues.is_empty() { json!(pd) } else { Value::Null },
        "schema_digest": schema_digest,
    });
    if let Some(first) = validate(CHECK_SCHEMA, &out).first() {
        return Err(CoreError::new("NF-PARAM-011")
            .with_message(format!("param-validate 结果未过 nf-param-check/1：{}", first.message))
            .with_exit(3));
    }
    Ok((0, out))
}

fn type_string(t: Option<&Value>) -> String {
    match t {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Array(a)) => a.iter().filter_map(Value::as_str).collect::<Vec<_>>().join("|"),
        _ => "any".to_string(),
    }
}

/// op param-table {recipe} → nf-param-table/1（只读派生；行 = property name；schema_digest 可复算）。
pub fn param_table(req: &Value) -> OpOutcome {
    let recipe = req_value(req, "recipe")?;
    let recipe_digest = sha(recipe);
    let recipe_ref = json!({
        "id": recipe.get("id").cloned().unwrap_or(Value::Null),
        "version": recipe.get("version").cloned().unwrap_or(Value::Null),
        "digest": recipe_digest,
    });
    let Some(schema) = recipe.get("parameter_schema").filter(|v| v.is_object()) else {
        let out = json!({
            "schema": "nf-param-table/1", "recipe_ref": recipe_ref, "has_schema": false,
            "schema_digest": "", "rows": [], "issues": [],
        });
        return Ok((0, out));
    };
    let mut issues: Vec<Value> = Vec::new();
    check_schema(schema, schema, "$", true, &mut issues, 0);
    let required: BTreeSet<&str> = schema
        .get("required")
        .and_then(Value::as_array)
        .map(|a| a.iter().filter_map(Value::as_str).collect())
        .unwrap_or_default();
    let mut rows: Vec<Value> = Vec::new();
    if let Some(props) = schema.get("properties").and_then(Value::as_object) {
        for (name, ps) in props {
            let resolved = resolve_ref(schema, ps).unwrap_or(ps);
            let mut cons = Map::new();
            for k in ["minimum", "maximum", "minLength", "maxLength", "pattern"] {
                if let Some(v) = resolved.get(k) {
                    cons.insert(k.to_string(), v.clone());
                }
            }
            rows.push(json!({
                "name": name,
                "type": type_string(resolved.get("type")),
                "required": required.contains(name.as_str()),
                "has_default": resolved.get("default").is_some(),
                "default": resolved.get("default").cloned().unwrap_or(Value::Null),
                "enum": resolved.get("enum").cloned().unwrap_or_else(|| json!([])),
                "constraints": Value::Object(cons),
                "title": resolved.get("title").and_then(Value::as_str).unwrap_or(""),
                "description": resolved.get("description").and_then(Value::as_str).unwrap_or(""),
                "examples": resolved.get("examples").cloned().unwrap_or_else(|| json!([])),
                "deprecated": resolved.get("deprecated").and_then(Value::as_bool).unwrap_or(false),
            }));
        }
    }
    let out = json!({
        "schema": "nf-param-table/1",
        "recipe_ref": recipe_ref,
        "has_schema": true,
        "schema_digest": sha(schema),
        "rows": rows,
        "issues": issues,
    });
    if let Some(first) = validate(TABLE_SCHEMA, &out).first() {
        return Err(CoreError::new("NF-PARAM-011")
            .with_message(format!("param-table 结果未过 nf-param-table/1：{}", first.message))
            .with_exit(3));
    }
    Ok((0, out))
}

/// op param-diff {left, right, left_defaulted?, right_defaulted?} → nf-param-diff/1（只比真实差异）。
pub fn param_diff(req: &Value) -> OpOutcome {
    let left = req_value(req, "left")?;
    let right = req_value(req, "right")?;
    let ld: BTreeSet<&str> = req
        .get("left_defaulted")
        .and_then(Value::as_array)
        .map(|a| a.iter().filter_map(Value::as_str).collect())
        .unwrap_or_default();
    let rd: BTreeSet<&str> = req
        .get("right_defaulted")
        .and_then(Value::as_array)
        .map(|a| a.iter().filter_map(Value::as_str).collect())
        .unwrap_or_default();
    let lo = left.as_object().cloned().unwrap_or_default();
    let ro = right.as_object().cloned().unwrap_or_default();
    let mut names: BTreeSet<String> = BTreeSet::new();
    names.extend(lo.keys().cloned());
    names.extend(ro.keys().cloned());
    let mut changes: Vec<Value> = Vec::new();
    let (mut changed, mut added, mut removed, mut source_changed) = (0u32, 0u32, 0u32, 0u32);
    for name in &names {
        let l = lo.get(name);
        let r = ro.get(name);
        let ls = if ld.contains(name.as_str()) { "default" } else { "explicit" };
        let rs = if rd.contains(name.as_str()) { "default" } else { "explicit" };
        match (l, r) {
            (Some(a), Some(b)) if a != b => {
                changed += 1;
                changes.push(json!({"name": name, "kind": "changed", "old": a, "new": b,
                                    "old_source": ls, "new_source": rs}));
            }
            (Some(a), Some(b)) => {
                if ls != rs {
                    source_changed += 1;
                    changes.push(json!({"name": name, "kind": "source_changed", "old": a, "new": b,
                                        "old_source": ls, "new_source": rs}));
                }
            }
            (Some(a), None) => {
                removed += 1;
                changes.push(json!({"name": name, "kind": "removed", "old": a, "new": Value::Null,
                                    "old_source": ls, "new_source": Value::Null}));
            }
            (None, Some(b)) => {
                added += 1;
                changes.push(json!({"name": name, "kind": "added", "old": Value::Null, "new": b,
                                    "old_source": Value::Null, "new_source": rs}));
            }
            (None, None) => {}
        }
    }
    let out = json!({
        "schema": "nf-param-diff/1",
        "same": changes.is_empty(),
        "changes": changes,
        "counts": {"changed": changed, "added": added, "removed": removed, "source_changed": source_changed},
        "left_digest": sha(&left),
        "right_digest": sha(&right),
    });
    if let Some(first) = validate(DIFF_SCHEMA, &out).first() {
        return Err(CoreError::new("NF-PARAM-011")
            .with_message(format!("param-diff 结果未过 nf-param-diff/1：{}", first.message))
            .with_exit(3));
    }
    Ok((0, out))
}