use super::*;
use std::collections::HashMap;
use std::sync::Mutex;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SchemaIssue {
    pub path: String,
    pub message: String,
}

impl SchemaIssue {
    fn new(path: impl Into<String>, message: impl Into<String>) -> Self {
        SchemaIssue {
            path: path.into(),
            message: message.into(),
        }
    }
}

pub fn validate(schema_name: &str, instance: &Value) -> Vec<SchemaIssue> {
    let root = match schema(schema_name) {
        Some(s) => s,
        None => {
            return vec![SchemaIssue::new(
                "$",
                format!("内部错误：未知 schema {schema_name}"),
            )];
        }
    };
    let mut out = Vec::new();
    validate_at(root, instance, "$", root, &mut out, 0);
    out
}

/// 按文档自述的 `schema` 版本选真源：`<name>/2` → `<name>-v2`。
///
/// 为什么不在 schema 里用 if/then：Rust 侧是手写关键字子集（无 if/then/allOf），
/// Python 侧是真 jsonschema；两处若各写一套分支，判定会漂移。版本选件放在代码里，
/// 两处共用同一份「版本 → 文件」映射（Python 侧见 app/cli/nf_app/schemas.py）。
pub fn auto_name(name: &str, instance: &Value) -> Option<&'static str> {
    let v2 = instance
        .get("schema")
        .and_then(|x| x.as_str())
        .map(|s| s.ends_with("/2"))
        .unwrap_or(false);
    match (name, v2) {
        ("nf-pipeline-graph", true) => Some("nf-pipeline-graph-v2"),
        ("nf-pipeline-graph", false) => Some("nf-pipeline-graph"),
        ("nf-assembly-plan", true) => Some("nf-assembly-plan-v2"),
        ("nf-assembly-plan", false) => Some("nf-assembly-plan"),
        ("nf-asset", true) => Some("nf-asset-v2"),
        ("nf-asset", false) => Some("nf-asset"),
        ("nf-agent-trace", true) => Some("nf-agent-trace-v2"),
        ("nf-agent-trace", false) => Some("nf-agent-trace"),
        _ => None,
    }
}

/// 版本感知校验：已知双版本族按 `schema` 字段选件，其余原样走 `validate`。
pub fn validate_auto(name: &str, instance: &Value) -> Vec<SchemaIssue> {
    match auto_name(name, instance) {
        Some(n) => validate(n, instance),
        None => validate(name, instance),
    }
}

/// V6-23：按 schema 的 `$defs.<name>` 定义一个子对象校验（formula AST 无独立文件）。
pub fn validate_def(schema_name: &str, def_name: &str, instance: &Value) -> Vec<SchemaIssue> {
    let root = match schema(schema_name) {
        Some(s) => s,
        None => {
            return vec![SchemaIssue::new("$", format!("内部错误：未知 schema {schema_name}"))];
        }
    };
    let Some(target) = root.get("$defs").and_then(|d| d.get(def_name)) else {
        return vec![SchemaIssue::new("$", format!("内部错误：{schema_name} 缺 $defs.{def_name}"))];
    };
    let mut out = Vec::new();
    validate_at(target, instance, "$", root, &mut out, 0);
    out
}

pub fn validate_with_prefix(schema_name: &str, instance: &Value, prefix: &str) -> Vec<SchemaIssue> {
    let mut issues = validate(schema_name, instance);
    for i in &mut issues {
        i.path = format!("{prefix}{}", if i.path == "$" { "" } else { &i.path[1..] });
    }
    issues
}

pub(crate) fn type_matches(type_name: &str, v: &Value) -> bool {
    match type_name {
        "object" => v.is_object(),
        "array" => v.is_array(),
        "string" => v.is_string(),
        "boolean" => v.is_boolean(),
        "null" => v.is_null(),
        "integer" => match v {
            Value::Number(n) => n.is_i64() || n.is_u64(),
            _ => false,
        },
        "number" => v.is_number(),
        _ => false,
    }
}

pub(crate) fn json_type(v: &Value) -> &'static str {
    match v {
        Value::Null => "null",
        Value::Bool(_) => "boolean",
        Value::Number(n) => {
            if n.is_i64() || n.is_u64() {
                "integer"
            } else {
                "number"
            }
        }
        Value::String(_) => "string",
        Value::Array(_) => "array",
        Value::Object(_) => "object",
    }
}

pub(crate) fn resolve_ref<'a>(root: &'a Value, r: &str) -> Option<&'a Value> {
    let path = r.strip_prefix("#/")?;
    let mut cur = root;
    for seg in path.split('/') {
        if seg.contains('~') {
            let unescaped = seg.replace("~1", "/").replace("~0", "~");
            cur = cur.get(unescaped.as_str())?;
        } else {
            cur = cur.get(seg)?;
        }
    }
    Some(cur)
}

pub(crate) fn validate_at(
    sch: &Value,
    inst: &Value,
    path: &str,
    root: &Value,
    out: &mut Vec<SchemaIssue>,
    depth: usize,
) {
    if depth > 128 {
        out.push(SchemaIssue::new(path, "schema 校验递归过深"));
        return;
    }
    let obj = match sch {
        Value::Object(o) => o,
        Value::Bool(true) => return,
        Value::Bool(false) => {
            out.push(SchemaIssue::new(path, "该位置不允许任何值"));
            return;
        }
        _ => return,
    };

    if let Some(Value::String(r)) = obj.get("$ref") {
        if let Some(target) = resolve_ref(root, r) {
            validate_at(target, inst, path, root, out, depth + 1);
        } else {
            out.push(SchemaIssue::new(path, format!("schema $ref 无法解析: {r}")));
        }
        return;
    }

    if let Some(Value::Array(branches)) = obj.get("oneOf") {
        let mut matched = 0usize;
        let mut first_messages: Vec<String> = Vec::new();
        for b in branches {
            let mut tmp = Vec::new();
            validate_at(b, inst, path, root, &mut tmp, depth + 1);
            if tmp.is_empty() {
                matched += 1;
            } else if first_messages.is_empty() {
                first_messages = tmp.iter().map(|i| i.message.clone()).collect();
            }
        }
        if matched == 0 {
            out.push(SchemaIssue::new(
                path,
                format!(
                    "不匹配 oneOf 任一分支（实际类型 {}；首分支错误: {}）",
                    json_type(inst),
                    first_messages.join("; ")
                ),
            ));
            return;
        }
        if matched > 1 {
            out.push(SchemaIssue::new(path, "同时匹配 oneOf 多个分支（歧义）"));
            return;
        }
        return;
    }

    if let Some(t) = obj.get("type") {
        let ok = match t {
            Value::String(s) => type_matches(s, inst),
            Value::Array(ts) => ts
                .iter()
                .any(|x| x.as_str().map(|s| type_matches(s, inst)).unwrap_or(false)),
            _ => true,
        };
        if !ok {
            out.push(SchemaIssue::new(
                path,
                format!("类型不匹配：期望 {}，实际 {}", t, json_type(inst)),
            ));
            return;
        }
    }

    if let Some(c) = obj.get("const") {
        if c != inst {
            out.push(SchemaIssue::new(
                path,
                format!("const 不匹配：期望 {c}，实际 {inst}"),
            ));
            return;
        }
    }

    if let Some(Value::Array(enums)) = obj.get("enum") {
        if !enums.iter().any(|e| e == inst) {
            out.push(SchemaIssue::new(
                path,
                format!("值 {inst} 不在 enum {} 内", Value::Array(enums.clone())),
            ));
            return;
        }
    }

    if let Value::String(s) = inst {
        if let Some(min) = obj.get("minLength").and_then(|v| v.as_u64()) {
            if (s.chars().count() as u64) < min {
                out.push(SchemaIssue::new(
                    path,
                    format!("字符串长度 {} 小于 minLength {min}", s.chars().count()),
                ));
            }
        }
        if let Some(max) = obj.get("maxLength").and_then(|v| v.as_u64()) {
            if (s.chars().count() as u64) > max {
                out.push(SchemaIssue::new(
                    path,
                    format!("字符串长度 {} 大于 maxLength {max}", s.chars().count()),
                ));
            }
        }
        if let Some(Value::String(pat)) = obj.get("pattern") {
            match regex_matches(pat, s) {
                Ok(true) => {}
                Ok(false) => out.push(SchemaIssue::new(
                    path,
                    format!("字符串 {s:?} 不匹配 pattern {pat}"),
                )),
                Err(e) => out.push(SchemaIssue::new(
                    path,
                    format!("schema pattern {pat} 无法求值: {e}"),
                )),
            }
        }
    }

    if let Value::Number(n) = inst {
        let f = n.as_f64().unwrap_or(0.0);
        if let Some(min) = obj.get("minimum").and_then(|v| v.as_f64()) {
            if f < min {
                out.push(SchemaIssue::new(
                    path,
                    format!("数值 {f} 小于 minimum {min}"),
                ));
            }
        }
        if let Some(max) = obj.get("maximum").and_then(|v| v.as_f64()) {
            if f > max {
                out.push(SchemaIssue::new(
                    path,
                    format!("数值 {f} 大于 maximum {max}"),
                ));
            }
        }
    }

    if let Value::Array(arr) = inst {
        if let Some(min) = obj.get("minItems").and_then(|v| v.as_u64()) {
            if (arr.len() as u64) < min {
                out.push(SchemaIssue::new(
                    path,
                    format!("数组长度 {} 小于 minItems {min}", arr.len()),
                ));
            }
        }
        if let Some(items) = obj.get("items") {
            for (i, item) in arr.iter().enumerate() {
                validate_at(items, item, &format!("{path}[{i}]"), root, out, depth + 1);
            }
        }
    }

    if let Value::Object(map) = inst {
        let props = obj.get("properties").and_then(|p| p.as_object());
        if let Some(req) = obj.get("required").and_then(|r| r.as_array()) {
            for r in req {
                if let Some(key) = r.as_str() {
                    if !map.contains_key(key) {
                        out.push(SchemaIssue::new(
                            obj_path(path, key),
                            format!("缺少必填字段 {key}"),
                        ));
                    }
                }
            }
        }
        if let Some(props) = props {
            for (k, v) in map.iter() {
                if let Some(sub) = props.get(k) {
                    validate_at(sub, v, &obj_path(path, k), root, out, depth + 1);
                } else {
                    match obj.get("additionalProperties") {
                        Some(Value::Bool(false)) => out.push(SchemaIssue::new(
                            obj_path(path, k),
                            format!("未知字段 {k}（additionalProperties=false）"),
                        )),
                        Some(Value::Bool(true)) | None => {}
                        Some(sub) => validate_at(sub, v, &obj_path(path, k), root, out, depth + 1),
                    }
                }
            }
        } else if let Some(Value::Bool(false)) = obj.get("additionalProperties") {
            if !map.is_empty() {
                out.push(SchemaIssue::new(path, "该对象不允许任何字段"));
            }
        } else if let Some(sub) = obj.get("additionalProperties") {
            if !matches!(sub, Value::Bool(true)) {
                for (k, v) in map.iter() {
                    validate_at(sub, v, &obj_path(path, k), root, out, depth + 1);
                }
            }
        }
    }
}

/// JSON Schema 的 pattern 求值：支持常见 RE2 语法；pack 的路径 pattern 用了
/// 负向前瞻（Rust regex 不支持），按语义手工实现。
pub fn regex_matches(pattern: &str, s: &str) -> Result<bool, String> {
    if pattern.contains("(?!") {
        return special_pattern(pattern, s);
    }
    let re = cached_regex(pattern)?;
    Ok(re.is_match(s))
}

/// 编译缓存：10k 生产单列表里同一 id/digest pattern 不再每个值重编译一次 Regex。
/// 结果被全局 Mutex 保护；命中后 clone Regex（内部 Arc 克隆，便宜）。
fn cached_regex(pattern: &str) -> Result<Regex, String> {
    static CACHE: OnceLock<Mutex<HashMap<String, Result<Regex, String>>>> = OnceLock::new();
    let cache = CACHE.get_or_init(|| Mutex::new(HashMap::new()));
    let mut guard = cache.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    if let Some(hit) = guard.get(pattern) {
        return hit.clone();
    }
    let compiled = Regex::new(pattern).map_err(|e| format!("{e}"));
    let _ = guard.insert(pattern.to_string(), compiled.clone());
    compiled
}

pub(crate) fn special_pattern(pattern: &str, s: &str) -> Result<bool, String> {
    // 路径安全 pattern（pack item 与 project artifactRef 同族）：
    // ^(?!/)(?!.*(^|/)\.\.?/)(?!.*\u0000)[^\\]+$
    // 语义：非空、非绝对、无反斜杠、不含 NUL、无 . / .. 路径段。
    if pattern.contains("(?!/)") && pattern.contains("[^\\\\]+") {
        if s.is_empty() || s.starts_with('/') || s.contains('\0') || s.contains('\\') {
            return Ok(false);
        }
        for comp in s.split('/') {
            if comp == "." || comp == ".." {
                return Ok(false);
            }
        }
        return Ok(true);
    }
    Err(format!("不支持的负向前瞻 pattern: {pattern}"))
}

/// 便捷：返回首条错误的 "path: message"。
pub fn first_issue_text(issues: &[SchemaIssue]) -> String {
    match issues.first() {
        Some(i) => format!("{}: {}", i.path, i.message),
        None => String::new(),
    }
}
