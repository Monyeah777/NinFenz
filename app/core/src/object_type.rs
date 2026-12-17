//! V6-21 对象类型可视化建模器（nf-object-type/1 → JSON Schema → 自动表单 → nf-object-instance/1 实例）。
//!
//! - 类型是纯数据（domain-pack / local / offline-package 来源）；新增类型只写数据，不改代码。
//! - compile(type) → JSON Schema 2020-12 子集；schema_digest 可复算；实例/导出共用同一编译结果。
//! - 实例校验：required/type/enum/约束/未知字段/null 全部 fail-closed（不隐式转换）；缺省 default 应用并记 defaulted。
//! - 引用（ref）：值必须是 nf:// 地址；按 ref.kind/ref.type/scope 解析（object 走本地实例库，其余走 V6-07
//!   address-store / orders 快照）；dangling/错 kind 给 path+fix。
//! - 写/注册/导出/删除必须显式 confirm（CLI --confirm / MCP consent=true），capability edit；写盘原子、失败零副作用。
//! - 搜索/列表读实例自带 type 元数据，无 per-type 分支。
//!
//! 摘要口径（nf-obj-canonical = 键排序紧凑 JSON，允许 number 字段的浮点最短往返；见 canonical.rs）：
//!   type_digest     = sha256(nf-obj-canonical(type 去掉 type_digest 与 source))
//!   schema_digest   = sha256(nf-obj-canonical(compiled JSON Schema))
//!   instance_digest = sha256(nf-obj-canonical(instance 去掉 instance_digest))
//! 所有写路径先完整校验、再原子落盘；失败不改旧文件。

use crate::address;
use crate::canonical::{canonical_string_allow_float, digest_allow_float};
use crate::error::{registry as code_registry, CoreError};
use crate::ops::{opt_bool, opt_str, req_str, req_value, usage};
use crate::schema::{regex_matches, validate, validate_at, SchemaIssue};
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

const TYPE_SCHEMA: &str = "nf-object-type";
const INSTANCE_SCHEMA: &str = "nf-object-instance";
const TYPE_CHECK_SCHEMA: &str = "nf-object-type-check";
const TYPE_LIST_SCHEMA: &str = "nf-object-type-list";
const TYPE_SHOW_SCHEMA: &str = "nf-object-type-show";
const CHECK_SCHEMA: &str = "nf-object-check";
const INSTANCE_LIST_SCHEMA: &str = "nf-object-instance-list";
const INSTANCE_SHOW_SCHEMA: &str = "nf-object-instance-show";
const SEARCH_SCHEMA: &str = "nf-object-search";
const REVALIDATE_SCHEMA: &str = "nf-object-revalidate";
const EXPORT_SCHEMA: &str = "nf-object-export";
const OPERATION_SCHEMA: &str = "nf-object-operation";

const TYPE_VALUE: &str = "nf-object-type/1";
const TYPE_CHECK_VALUE: &str = "nf-object-type-check/1";
const TYPE_LIST_VALUE: &str = "nf-object-type-list/1";
const TYPE_SHOW_VALUE: &str = "nf-object-type-show/1";
const CHECK_VALUE: &str = "nf-object-check/1";
const INSTANCE_LIST_VALUE: &str = "nf-object-instance-list/1";
const INSTANCE_SHOW_VALUE: &str = "nf-object-instance-show/1";
const SEARCH_VALUE: &str = "nf-object-search/1";
const REVALIDATE_VALUE: &str = "nf-object-revalidate/1";
const EXPORT_VALUE: &str = "nf-object-export/1";
const OPERATION_VALUE: &str = "nf-object-operation/1";
const INSTANCE_VALUE: &str = "nf-object-instance/1";
const FORM_VALUE: &str = "nf-object-form/1";
const TYPE_DIR: &str = "object-types";
const INSTANCE_DIR: &str = "object-instances";

const FIELD_TYPES: [&str; 6] = ["string", "number", "integer", "boolean", "enum", "ref"];
const REF_KINDS: [&str; 6] = ["object", "order", "document", "module", "asset", "any"];
const REF_SCOPES: [&str; 3] = ["local", "store", "any"];
const SOURCE_KINDS: [&str; 4] = ["local", "domain-pack", "offline-package", "imported"];

/// 所有本模块使用的错误码（契约测试逐个核对已登记且被源码引用）。
pub const ERROR_CODES: [&str; 34] = [
    "NF-OBJ-001", "NF-OBJ-002", "NF-OBJ-003", "NF-OBJ-004", "NF-OBJ-005", "NF-OBJ-006",
    "NF-OBJ-007", "NF-OBJ-008", "NF-OBJ-009", "NF-OBJ-010", "NF-OBJ-011", "NF-OBJ-012",
    "NF-OBJ-013", "NF-OBJ-020", "NF-OBJ-021", "NF-OBJ-022", "NF-OBJ-023", "NF-OBJ-024",
    "NF-OBJ-025", "NF-OBJ-026", "NF-OBJ-027", "NF-OBJ-028", "NF-OBJ-029", "NF-OBJ-030",
    "NF-OBJ-031", "NF-OBJ-032", "NF-OBJ-033", "NF-OBJ-034", "NF-OBJ-035", "NF-OBJ-036",
    "NF-OBJ-037", "NF-OBJ-038", "NF-OBJ-039", "NF-OBJ-040",
];

fn fail(code: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg)
}

fn code_fix(code: &str) -> String {
    code_registry()
        .get(code)
        .map(|m| m.fix.clone())
        .unwrap_or_else(|| "修正输入后重试（见 app/docs/CONTRACT.md V6-21）".to_string())
}

fn issue(code: &str, path: impl AsRef<str>, field: Option<&str>, message: impl AsRef<str>) -> Value {
    json!({
        "code": code,
        "path": path.as_ref(),
        "field": field,
        "message": message.as_ref(),
        "fix": code_fix(code),
    })
}

fn now_iso() -> String {
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    let days = secs.div_euclid(86400);
    let rem = secs.rem_euclid(86400);
    let (h, mi, s) = (rem / 3600, (rem % 3600) / 60, rem % 60);
    // civil_from_days (Howard Hinnant)
    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!("{y:04}-{m:02}-{d:02}T{h:02}:{mi:02}:{s:02}Z")
}

fn is_lower_alnum_underscore(s: &str) -> bool {
    s.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
}

fn valid_type_id(s: &str) -> bool {
    let b = s.as_bytes();
    (2..=48).contains(&b.len())
        && b[0].is_ascii_lowercase()
        && is_lower_alnum_underscore(s)
}

fn valid_field_name(s: &str) -> bool {
    let b = s.as_bytes();
    (1..=48).contains(&b.len())
        && b[0].is_ascii_lowercase()
        && is_lower_alnum_underscore(s)
}

fn valid_instance_id(s: &str) -> bool {
    let b = s.as_bytes();
    if !s.starts_with("obj_") || b.len() < 7 || b.len() > 68 {
        return false;
    }
    is_lower_alnum_underscore(s)
}

fn valid_semver(s: &str) -> bool {
    let parts: Vec<&str> = s.split('.').collect();
    if parts.len() != 3 {
        return false;
    }
    for p in parts {
        if p.is_empty() || p.len() > 9 || !p.bytes().all(|b| b.is_ascii_digit()) {
            return false;
        }
        if p.len() > 1 && p.starts_with('0') {
            return false;
        }
    }
    true
}

fn is_hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

fn semver_key(v: &str) -> (u64, u64, u64) {
    let mut it = v.split('.');
    let a = it.next().and_then(|x| x.parse().ok()).unwrap_or(0);
    let b = it.next().and_then(|x| x.parse().ok()).unwrap_or(0);
    let c = it.next().and_then(|x| x.parse().ok()).unwrap_or(0);
    (a, b, c)
}

fn read_json_file(p: &Path) -> Option<Value> {
    let bytes = fs::read(p).ok()?;
    serde_json::from_slice::<Value>(&bytes).ok()
}

fn write_text_atomic(p: &Path, text: &str) -> Result<(), CoreError> {
    let parent = p.parent().unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent).map_err(|e| fail("NF-OBJ-039", format!("创建目录失败：{}（{e}）", parent.display())))?;
    let tmp = parent.join(format!(
        ".{}.tmp-{}-{}",
        p.file_name().and_then(|x| x.to_str()).unwrap_or("write"),
        std::process::id(),
        SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0)
    ));
    fs::write(&tmp, text.as_bytes()).map_err(|e| fail("NF-OBJ-039", format!("写临时文件失败：{}（{e}）", tmp.display())))?;
    fs::rename(&tmp, p).map_err(|e| {
        let _ = fs::remove_file(&tmp);
        fail("NF-OBJ-039", format!("落盘改名失败：{}（{e}）", p.display()))
    })?;
    Ok(())
}

fn root_of(req: &Value) -> Result<PathBuf, CoreError> {
    let s = req_str(req, "root")?;
    if s.trim().is_empty() {
        return Err(usage("root 不能为空"));
    }
    Ok(PathBuf::from(s.replace('\\', "/")))
}

fn require_root_dir(root: &Path) -> Result<(), CoreError> {
    if !root.is_dir() {
        return Err(fail("NF-OBJ-037", format!("数据根不存在或不是目录：{}", root.display())));
    }
    Ok(())
}

fn abs_rel<'a>(root: &Path, p: &Path) -> String {
    p.strip_prefix(root)
        .map(|x| x.to_string_lossy().replace('\\', "/"))
        .unwrap_or_else(|_| p.to_string_lossy().replace('\\', "/"))
}

fn ensure_schema(name: &str, value: &Value) -> Result<(), CoreError> {
    let issues = validate(name, value);
    if let Some(first) = issues.first() {
        return Err(CoreError::new("NF-OBJ-040")
            .with_message(format!("内部结果未过 {name} schema：{}（path={}）", first.message, first.path))
            .with_exit(3));
    }
    Ok(())
}

fn sorted_subdirs(dir: &Path) -> Vec<PathBuf> {
    let mut out: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(dir) {
        for e in rd.flatten() {
            if e.file_type().map(|t| t.is_dir()).unwrap_or(false) {
                out.push(e.path());
            }
        }
    }
    out.sort();
    out
}

fn sorted_json_files(dir: &Path) -> Vec<PathBuf> {
    let mut out: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(dir) {
        for e in rd.flatten() {
            let p = e.path();
            if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") {
                out.push(p);
            }
        }
    }
    out.sort();
    out
}

// ============================================================ type: schema compile

fn field_type(f: &Value) -> &str {
    f.get("type").and_then(Value::as_str).unwrap_or("")
}

fn has_key(f: &Value, k: &str) -> bool {
    f.get(k).map(|v| !v.is_null()).unwrap_or(false)
}

/// 单个字段 → JSON Schema property 片段（表单/校验/导出共用同一份规则）。
fn field_property(f: &Value) -> Value {
    let ty = field_type(f);
    let mut prop = Map::new();
    match ty {
        "string" | "enum" | "ref" => {
            prop.insert("type".into(), json!("string"));
        }
        "number" => {
            prop.insert("type".into(), json!("number"));
        }
        "integer" => {
            prop.insert("type".into(), json!("integer"));
        }
        "boolean" => {
            prop.insert("type".into(), json!("boolean"));
        }
        _ => {
            prop.insert("type".into(), json!("string"));
        }
    }
    if let Some(label) = f.get("label").and_then(Value::as_str) {
        prop.insert("title".into(), json!(label));
    }
    if let Some(desc) = f.get("description").and_then(Value::as_str) {
        if !desc.is_empty() {
            prop.insert("description".into(), json!(desc));
        }
    }
    if ty == "enum" {
        if let Some(e) = f.get("enum").and_then(Value::as_array) {
            prop.insert("enum".into(), Value::Array(e.clone()));
        }
    }
    if ty == "ref" {
        prop.insert("pattern".into(), json!("^nf://"));
        prop.insert("format".into(), json!("nf-address"));
        if let Some(r) = f.get("ref") {
            prop.insert("x-nf-ref".into(), r.clone());
        }
    }
    if ty == "string" {
        if let Some(v) = f.get("min_length").and_then(Value::as_u64) {
            prop.insert("minLength".into(), json!(v));
        }
        if let Some(v) = f.get("max_length").and_then(Value::as_u64) {
            prop.insert("maxLength".into(), json!(v));
        }
        if let Some(v) = f.get("pattern").and_then(Value::as_str) {
            prop.insert("pattern".into(), json!(v));
        }
    }
    if ty == "number" || ty == "integer" {
        if let Some(v) = f.get("minimum") {
            if v.is_number() {
                prop.insert("minimum".into(), v.clone());
            }
        }
        if let Some(v) = f.get("maximum") {
            if v.is_number() {
                prop.insert("maximum".into(), v.clone());
            }
        }
    }
    if has_key(f, "default") {
        prop.insert("default".into(), f.get("default").cloned().unwrap_or(Value::Null));
    }
    Value::Object(prop)
}

/// 由类型定义编译 JSON Schema 2020-12 子集（不读 digest/source；仅语义字段）。
fn compile_type_schema(t: &Value) -> Value {
    let id = t.get("id").and_then(Value::as_str).unwrap_or("");
    let version = t.get("version").and_then(Value::as_str).unwrap_or("");
    let mut props = Map::new();
    let mut required: Vec<Value> = Vec::new();
    for f in t.get("fields").and_then(Value::as_array).cloned().unwrap_or_default() {
        let name = f.get("name").and_then(Value::as_str).unwrap_or("").to_string();
        if name.is_empty() {
            continue;
        }
        props.insert(name.clone(), field_property(&f));
        if f.get("required").and_then(Value::as_bool) == Some(true) {
            required.push(json!(name));
        }
    }
    let mut out = Map::new();
    out.insert("$schema".into(), json!("https://json-schema.org/draft/2020-12/schema"));
    out.insert("$id".into(), json!(format!("urn:nf:object-type:{id}:{version}")));
    out.insert("title".into(), json!(t.get("title").and_then(Value::as_str).unwrap_or(id)));
    if let Some(desc) = t.get("description").and_then(Value::as_str) {
        if !desc.is_empty() {
            out.insert("description".into(), json!(desc));
        }
    }
    out.insert("type".into(), json!("object"));
    out.insert("additionalProperties".into(), json!(false));
    out.insert("properties".into(), Value::Object(props));
    out.insert("required".into(), Value::Array(required));
    Value::Object(out)
}

fn control_of(ty: &str) -> &'static str {
    match ty {
        "number" => "number",
        "integer" => "integer",
        "boolean" => "checkbox",
        "enum" => "select",
        "ref" => "ref",
        _ => "text",
    }
}

/// 自动表单：控件、必填、默认、枚举选项、说明、约束、引用与错误 path 全由字段定义生成。
fn compile_form(t: &Value, schema_digest: &str, type_digest: &str) -> Value {
    let mut fields: Vec<Value> = Vec::new();
    for f in t.get("fields").and_then(Value::as_array).cloned().unwrap_or_default() {
        let ty = field_type(&f);
        let name = f.get("name").and_then(Value::as_str).unwrap_or("").to_string();
        let mut options: Vec<Value> = Vec::new();
        if ty == "enum" {
            for opt in f.get("enum").and_then(Value::as_array).cloned().unwrap_or_default() {
                options.push(json!({"value": opt, "label": opt}));
            }
        }
        let mut constraints = Map::new();
        for k in ["min_length", "max_length", "minimum", "maximum", "pattern"] {
            if let Some(v) = f.get(k) {
                if !v.is_null() {
                    constraints.insert(k.to_string(), v.clone());
                }
            }
        }
        let has_default = has_key(&f, "default");
        let mut entry = Map::new();
        entry.insert("name".into(), json!(name));
        entry.insert("label".into(), json!(f.get("label").and_then(Value::as_str).unwrap_or("")));
        entry.insert("control".into(), json!(control_of(ty)));
        entry.insert("required".into(), json!(f.get("required").and_then(Value::as_bool).unwrap_or(false)));
        entry.insert("has_default".into(), json!(has_default));
        if has_default {
            entry.insert("default".into(), f.get("default").cloned().unwrap_or(Value::Null));
        }
        entry.insert("description".into(), json!(f.get("description").and_then(Value::as_str).unwrap_or("")));
        entry.insert("options".into(), Value::Array(options));
        entry.insert("constraints".into(), Value::Object(constraints));
        entry.insert("ref".into(), if ty == "ref" { f.get("ref").cloned().unwrap_or(Value::Null) } else { Value::Null });
        entry.insert("error_path".into(), json!(format!("$.{name}")));
        fields.push(Value::Object(entry));
    }
    json!({
        "schema": FORM_VALUE,
        "type": t.get("id").cloned().unwrap_or(Value::Null),
        "type_version": t.get("version").cloned().unwrap_or(Value::Null),
        "type_digest": type_digest,
        "schema_digest": schema_digest,
        "title": t.get("title").and_then(Value::as_str).unwrap_or(""),
        "description": t.get("description").and_then(Value::as_str).unwrap_or(""),
        "fields": fields,
    })
}

fn content_without_digest_and_source(t: &Value) -> Value {
    match t {
        Value::Object(m) => {
            let mut c = m.clone();
            c.remove("type_digest");
            c.remove("source");
            Value::Object(c)
        }
        other => other.clone(),
    }
}

fn content_digest(t: &Value) -> String {
    digest_allow_float(&content_without_digest_and_source(t))
}

/// 类型定义校验 + 归一化 + 编译。返回 (issues, normalized, compiled, form, type_digest, schema_digest)。
struct TypeAnalysis {
    issues: Vec<Value>,
    normalized: Option<Value>,
    compiled: Option<Value>,
    form: Option<Value>,
    type_digest: Option<String>,
    schema_digest: Option<String>,
    type_id: Option<String>,
    type_version: Option<String>,
}

fn analyze_type(def: &Value) -> TypeAnalysis {
    let mut issues: Vec<Value> = Vec::new();
    let mut out = TypeAnalysis {
        issues: Vec::new(), normalized: None, compiled: None, form: None,
        type_digest: None, schema_digest: None, type_id: None, type_version: None,
    };
    let Some(obj) = def.as_object() else {
        out.issues.push(issue("NF-OBJ-001", "$", None, "类型定义必须是 JSON object"));
        return out;
    };
    for k in obj.keys() {
        if !["schema", "id", "title", "version", "description", "fields", "source", "type_digest"].contains(&k.as_str()) {
            issues.push(issue("NF-OBJ-001", format!("$.{k}"), None, format!("未知的顶层字段 {k}（类型定义 fail-closed，拒绝未知键）")));
        }
    }
    if obj.get("schema").and_then(Value::as_str) != Some(TYPE_VALUE) {
        issues.push(issue("NF-OBJ-001", "$.schema", None, format!("schema 必须是 {TYPE_VALUE}")));
    }
    let id = match obj.get("id") {
        Some(Value::String(x)) => {
            if valid_type_id(x) { out.type_id = Some(x.clone()); Some(x.clone()) }
            else { issues.push(issue("NF-OBJ-002", "$.id", None, format!("id {x:?} 不合法：须 ^[a-z][a-z0-9_]{{1,47}}$"))); None }
        }
        Some(_) => { issues.push(issue("NF-OBJ-002", "$.id", None, "id 必须是字符串")); None }
        None => { issues.push(issue("NF-OBJ-001", "$.id", None, "缺少必填字段 id")); None }
    };
    match obj.get("title") {
        Some(Value::String(x)) if !x.trim().is_empty() && x.chars().count() <= 200 => {}
        Some(Value::String(_)) => issues.push(issue("NF-OBJ-001", "$.title", None, "title 必须是非空字符串且 <= 200 字符")),
        _ => issues.push(issue("NF-OBJ-001", "$.title", None, "缺少必填字段 title（非空字符串）")),
    }
    let version = match obj.get("version") {
        Some(Value::String(x)) => {
            if valid_semver(x) { out.type_version = Some(x.clone()); Some(x.clone()) }
            else { issues.push(issue("NF-OBJ-011", "$.version", None, format!("version {x:?} 不合法：须 x.y.z 语义化版本"))); None }
        }
        _ => { issues.push(issue("NF-OBJ-011", "$.version", None, "缺少 version 或不是字符串（须 x.y.z）")); None }
    };
    if let Some(d) = obj.get("description") {
        if !d.is_string() {
            issues.push(issue("NF-OBJ-001", "$.description", None, "description 必须是字符串"));
        }
    }
    let fields = match obj.get("fields") {
        Some(Value::Array(a)) if !a.is_empty() => Some(a.clone()),
        Some(Value::Array(_)) => { issues.push(issue("NF-OBJ-001", "$.fields", None, "fields 至少 1 个字段（空类型无意义）")); None }
        Some(_) => { issues.push(issue("NF-OBJ-001", "$.fields", None, "fields 必须是数组")); None }
        None => { issues.push(issue("NF-OBJ-001", "$.fields", None, "缺少必填字段 fields")); None }
    };
    let mut names: BTreeSet<String> = BTreeSet::new();
    if let Some(list) = &fields {
        if list.len() > 200 {
            issues.push(issue("NF-OBJ-001", "$.fields", None, "fields 最多 200 个字段"));
        }
        for (i, f) in list.iter().enumerate() {
            let base = format!("$.fields[{i}]");
            let fo = match f.as_object() {
                Some(m) => m,
                None => { issues.push(issue("NF-OBJ-001", &base, None, "字段定义必须是 object")); continue; }
            };
            for k in fo.keys() {
                if !["name", "label", "type", "required", "default", "enum", "ref", "min_length", "max_length", "minimum", "maximum", "pattern", "description", "quantity"].contains(&k.as_str()) {
                    issues.push(issue("NF-OBJ-001", format!("{base}.{k}"), None, format!("字段含未知属性 {k}")));
                }
            }
            let fname = match fo.get("name") {
                Some(Value::String(x)) => {
                    if !valid_field_name(x) {
                        issues.push(issue("NF-OBJ-003", format!("{base}.name"), Some(x), format!("字段名 {x:?} 不合法：须 ^[a-z][a-z0-9_]{{0,47}}$")));
                    } else if !names.insert(x.clone()) {
                        issues.push(issue("NF-OBJ-003", format!("{base}.name"), Some(x), format!("字段名 {x:?} 重复（字段名必须唯一）")));
                    }
                    Some(x.clone())
                }
                Some(_) => { issues.push(issue("NF-OBJ-003", format!("{base}.name"), None, "fields[].name 必须是字符串")); None }
                None => { issues.push(issue("NF-OBJ-001", format!("{base}.name"), None, "缺少字段 name")); None }
            };
            match fo.get("label") {
                Some(Value::String(x)) if !x.trim().is_empty() && x.chars().count() <= 200 => {}
                Some(_) => issues.push(issue("NF-OBJ-005", format!("{base}.label"), fname.as_deref(), "label 必须是非空字符串（<=200 字符）")),
                None => issues.push(issue("NF-OBJ-001", format!("{base}.label"), fname.as_deref(), "缺少必填字段 label")),
            }
            let ty = match fo.get("type") {
                Some(Value::String(x)) if FIELD_TYPES.contains(&x.as_str()) => Some(x.clone()),
                Some(Value::String(x)) => { issues.push(issue("NF-OBJ-004", format!("{base}.type"), fname.as_deref(), format!("字段 type {x:?} 不在支持集 string/number/integer/boolean/enum/ref"))); None }
                Some(_) => { issues.push(issue("NF-OBJ-004", format!("{base}.type"), fname.as_deref(), "字段 type 必须是字符串")); None }
                None => { issues.push(issue("NF-OBJ-001", format!("{base}.type"), fname.as_deref(), "缺少必填字段 type")); None }
            };
            if let Some(r) = fo.get("required") {
                if !r.is_boolean() {
                    issues.push(issue("NF-OBJ-005", format!("{base}.required"), fname.as_deref(), "required 必须是 boolean"));
                }
            }
            if let Some(d) = fo.get("description") {
                if !d.is_string() {
                    issues.push(issue("NF-OBJ-005", format!("{base}.description"), fname.as_deref(), "description 必须是字符串"));
                }
            }
            let tystr = ty.as_deref().unwrap_or("");
            // enum
            if tystr == "enum" {
                let ok = match fo.get("enum") {
                    Some(Value::Array(a)) if !a.is_empty() && a.len() <= 200 => {
                        let mut seen: BTreeSet<String> = BTreeSet::new();
                        let mut good = true;
                        for x in a {
                            match x.as_str() {
                                Some(s) if !s.is_empty() && s.chars().count() <= 200 => {
                                    if !seen.insert(s.to_string()) { good = false; }
                                }
                                _ => { good = false; }
                            }
                        }
                        if good { true } else {
                            issues.push(issue("NF-OBJ-007", format!("{base}.enum"), fname.as_deref(), "enum 选项必须是非空、去重、非空字符串数组（每项 <=200 字符）"));
                            false
                        }
                    }
                    Some(_) => { issues.push(issue("NF-OBJ-007", format!("{base}.enum"), fname.as_deref(), "enum 字段必须给非空字符串数组（1..200 项，去重）")); false }
                    None => { issues.push(issue("NF-OBJ-007", format!("{base}.enum"), fname.as_deref(), "type=enum 必须声明 enum 选项")); false }
                };
                let _ = ok;
            } else if fo.contains_key("enum") {
                issues.push(issue("NF-OBJ-009", format!("{base}.enum"), fname.as_deref(), "enum 选项只允许用于 type=enum 的字段"));
            }
            // ref
            if tystr == "ref" {
                match fo.get("ref") {
                    Some(Value::Object(rm)) => {
                        for k in rm.keys() {
                            if !["kind", "type", "scope"].contains(&k.as_str()) {
                                issues.push(issue("NF-OBJ-001", format!("{base}.ref.{k}"), fname.as_deref(), format!("ref 含未知属性 {k}")));
                            }
                        }
                        let kind = rm.get("kind").and_then(Value::as_str).unwrap_or("");
                        if !REF_KINDS.contains(&kind) {
                            issues.push(issue("NF-OBJ-008", format!("{base}.ref.kind"), fname.as_deref(), format!("ref.kind {kind:?} 不合法：取 object/order/document/module/asset/any")));
                        }
                        if let Some(rt) = rm.get("type") {
                            match rt.as_str() {
                                Some(x) if valid_type_id(x) && (kind == "object" || kind == "any") => {}
                                Some(x) => issues.push(issue("NF-OBJ-008", format!("{base}.ref.type"), fname.as_deref(), format!("ref.type {x:?} 不合法（须对象类型 id，且只有 ref.kind=object/any 才可限定类型）"))),
                                None => issues.push(issue("NF-OBJ-008", format!("{base}.ref.type"), fname.as_deref(), "ref.type 必须是字符串（对象类型 id）")),
                            }
                        }
                        if let Some(sc) = rm.get("scope") {
                            match sc.as_str() {
                                Some(x) if REF_SCOPES.contains(&x) => {}
                                _ => issues.push(issue("NF-OBJ-008", format!("{base}.ref.scope"), fname.as_deref(), "ref.scope 取 local/store/any")),
                            }
                        }
                    }
                    Some(_) => issues.push(issue("NF-OBJ-008", format!("{base}.ref"), fname.as_deref(), "ref 必须是 object（含 kind）")),
                    None => issues.push(issue("NF-OBJ-008", format!("{base}.ref"), fname.as_deref(), "type=ref 必须声明 ref.kind（可加 ref.type/ref.scope）")),
                }
            } else if fo.contains_key("ref") {
                issues.push(issue("NF-OBJ-008", format!("{base}.ref"), fname.as_deref(), "ref 只允许用于 type=ref 的字段"));
            }
            // constraints
            let check_int_nonneg = |k: &str, out: &mut Vec<Value>| -> Option<u64> {
                match fo.get(k) {
                    None => None,
                    Some(v) => match v.as_u64() {
                        Some(n) => Some(n),
                        None => {
                            out.push(issue("NF-OBJ-009", format!("{base}.{k}"), fname.as_deref(), format!("{k} 必须是非负整数")));
                            None
                        }
                    },
                }
            };
            if tystr == "string" {
                let minl = check_int_nonneg("min_length", &mut issues);
                let maxl = check_int_nonneg("max_length", &mut issues);
                if let (Some(a), Some(b)) = (minl, maxl) {
                    if a > b {
                        issues.push(issue("NF-OBJ-009", format!("{base}.max_length"), fname.as_deref(), format!("max_length {b} 小于 min_length {a}")));
                    }
                }
                if let Some(p) = fo.get("pattern") {
                    match p.as_str() {
                        Some(pat) if !pat.is_empty() => {
                            if let Err(e) = regex_matches(pat, "") {
                                issues.push(issue("NF-OBJ-009", format!("{base}.pattern"), fname.as_deref(), format!("pattern 无法编译：{e}")));
                            }
                        }
                        _ => issues.push(issue("NF-OBJ-009", format!("{base}.pattern"), fname.as_deref(), "pattern 必须是非空字符串")),
                    }
                }
            } else {
                for k in ["min_length", "max_length", "pattern"] {
                    if fo.contains_key(k) {
                        issues.push(issue("NF-OBJ-009", format!("{base}.{k}"), fname.as_deref(), format!("{k} 只允许用于 type=string 的字段")));
                    }
                }
            }
            if tystr == "number" || tystr == "integer" {
                let mut nums: Vec<Option<f64>> = Vec::new();
                for k in ["minimum", "maximum"] {
                    match fo.get(k) {
                        None => nums.push(None),
                        Some(v) => match v.as_f64() {
                            Some(x) => nums.push(Some(x)),
                            None => {
                                issues.push(issue("NF-OBJ-009", format!("{base}.{k}"), fname.as_deref(), format!("{k} 必须是数字")));
                                nums.push(None);
                            }
                        },
                    }
                }
                if let (Some(a), Some(b)) = (nums[0], nums[1]) {
                    if a > b {
                        issues.push(issue("NF-OBJ-009", format!("{base}.maximum"), fname.as_deref(), format!("maximum {b} 小于 minimum {a}")));
                    }
                }
                // V6-27：可选 quantity 约束（number/integer 字段声明 UCUM unit + precision + locale）
                match fo.get("quantity") {
                    None => {}
                    Some(Value::Object(qm)) => {
                        for k in qm.keys() {
                            if !["unit", "decimals", "rounding", "locale"].contains(&k.as_str()) {
                                issues.push(issue("NF-OBJ-009", format!("{base}.quantity.{k}"), fname.as_deref(), format!("quantity 含未知属性 {k}")));
                            }
                        }
                        let rounding = qm.get("rounding").and_then(Value::as_str).unwrap_or("half_up");
                        let locale = qm.get("locale").and_then(Value::as_str).unwrap_or("en-US");
                        let probe = json!({"decimals": qm.get("decimals").cloned().unwrap_or(Value::Null), "rounding": rounding, "scale": "decimal"});
                        if let Err(e) = crate::quantity::build_quantity(&json!("1"), &qm.get("unit").cloned().unwrap_or(Value::Null), Some(&probe), &json!(locale), None) {
                            issues.push(issue("NF-OBJ-009", format!("{base}.quantity"), fname.as_deref(), format!("quantity 配置不合法（{}）：{}", e.code, e.message)));
                        }
                    }
                    Some(_) => issues.push(issue("NF-OBJ-009", format!("{base}.quantity"), fname.as_deref(), "quantity 必须是 object {unit,decimals,rounding?,locale?}")),
                }
            } else {
                for k in ["minimum", "maximum"] {
                    if fo.contains_key(k) {
                        issues.push(issue("NF-OBJ-009", format!("{base}.{k}"), fname.as_deref(), format!("{k} 只允许用于 type=number/integer 的字段")));
                    }
                }
                if fo.contains_key("quantity") {
                    issues.push(issue("NF-OBJ-009", format!("{base}.quantity"), fname.as_deref(), "quantity 只允许用于 type=number/integer 的字段"));
                }
            }
            // default: 必须通过本字段自身的 schema（type/enum/约束）
            if let Some(dv) = fo.get("default") {
                if dv.is_null() {
                    issues.push(issue("NF-OBJ-006", format!("{base}.default"), fname.as_deref(), "default 不允许为 null（字段不接受 null）"));
                } else if ty.is_some() {
                    let prop = field_property(f);
                    let mut sub: Vec<SchemaIssue> = Vec::new();
                    validate_at(&prop, dv, &format!("{base}.default"), &prop, &mut sub, 0);
                    if let Some(first) = sub.first() {
                        issues.push(issue("NF-OBJ-006", first.path.clone(), fname.as_deref(), format!("default 不满足本字段 schema：{}", first.message)));
                    }
                }
            }
        }
    }
    // source
    let mut source: Option<Value> = None;
    if let Some(sv) = obj.get("source") {
        let mut ok = true;
        match sv.as_object() {
            None => { issues.push(issue("NF-OBJ-013", "$.source", None, "source 必须是 object")); ok = false; }
            Some(sm) => {
                for k in sm.keys() {
                    if !["kind", "id", "path", "digest", "version"].contains(&k.as_str()) {
                        issues.push(issue("NF-OBJ-013", format!("$.source.{k}"), None, format!("source 含未知属性 {k}")));
                        ok = false;
                    }
                }
                match sm.get("kind").and_then(Value::as_str) {
                    Some(x) if SOURCE_KINDS.contains(&x) => {}
                    _ => { issues.push(issue("NF-OBJ-013", "$.source.kind", None, "source.kind 取 local/domain-pack/offline-package/imported")); ok = false; }
                }
                for k in ["id", "path"] {
                    match sm.get(k).and_then(Value::as_str) {
                        Some(x) if !x.trim().is_empty() => {}
                        _ => { issues.push(issue("NF-OBJ-013", format!("$.source.{k}"), None, format!("source.{k} 必须是非空字符串"))); ok = false; }
                    }
                }
                match sm.get("digest").and_then(Value::as_str) {
                    Some(x) if is_hex64(x) => {}
                    _ => { issues.push(issue("NF-OBJ-013", "$.source.digest", None, "source.digest 必须是 64 位小写 hex")); ok = false; }
                }
                if let Some(vv) = sm.get("version") {
                    if !vv.is_string() {
                        issues.push(issue("NF-OBJ-013", "$.source.version", None, "source.version 必须是字符串"));
                        ok = false;
                    }
                }
                if ok { source = Some(sv.clone()); }
            }
        }
    }
    // type_digest
    let computed = content_digest(def);
    if let Some(td) = obj.get("type_digest") {
        match td.as_str() {
            Some(x) if is_hex64(x) => {
                if x != computed {
                    issues.push(issue("NF-OBJ-010", "$.type_digest", None, format!("type_digest {x} 与内容重算 {computed} 不一致（不要手改类型内容后沿用旧 digest）")));
                }
            }
            _ => issues.push(issue("NF-OBJ-010", "$.type_digest", None, "type_digest 必须是 64 位小写 hex")),
        }
    }
    out.issues = issues;
    if !out.issues.is_empty() {
        return out;
    }
    // 归一化
    let id = id.unwrap_or_default();
    let version = version.unwrap_or_default();
    let sd = match source {
        Some(s) => s,
        None => json!({
            "kind": "local", "id": "local",
            "path": format!("{TYPE_DIR}/{id}/{version}.json"),
            "digest": computed,
        }),
    };
    let mut nm = obj.clone();
    nm.insert("source".into(), sd);
    nm.insert("type_digest".into(), json!(computed));
    let normalized = Value::Object(nm);
    let compiled = compile_type_schema(&normalized);
    let schema_digest = digest_allow_float(&compiled);
    let form = compile_form(&normalized, &schema_digest, &computed);
    out.type_digest = Some(computed.clone());
    out.schema_digest = Some(schema_digest);
    out.normalized = Some(normalized);
    out.compiled = Some(compiled);
    out.form = Some(form);
    out
}

// ============================================================ type registry: read views

#[derive(Clone)]
struct TypeCand {
    origin: &'static str,
    path: String,
    doc: Value,
    source_id: Option<String>,
}

fn adapt_candidate(mut doc: Value, origin: &'static str, path: &str, source_id: Option<&str>, version: Option<&str>) -> Value {
    if doc.is_object() {
        let computed = content_digest(&doc);
        if !doc.get("source").map(|v| v.is_object()).unwrap_or(false) {
            let sk = match origin { "local" => "local", "domain-pack" => "domain-pack", _ => "offline-package" };
            let mut src = Map::new();
            src.insert("kind".into(), json!(sk));
            src.insert("id".into(), json!(source_id.unwrap_or(sk)));
            src.insert("path".into(), json!(path));
            src.insert("digest".into(), json!(computed));
            if let Some(v) = version {
                src.insert("version".into(), json!(v));
            }
            doc["source"] = Value::Object(src);
        }
        if !doc.get("type_digest").map(|v| v.is_string()).unwrap_or(false) {
            doc["type_digest"] = json!(computed);
        }
    }
    doc
}

fn safe_rel_path(p: &str) -> bool {
    if p.is_empty() || p.len() > 400 || p.starts_with('/') || p.starts_with('\\') || p.contains('\\') || p.contains(':') {
        return false;
    }
    if p.bytes().any(|b| b < 0x20) {
        return false;
    }
    p.split('/').all(|seg| !seg.is_empty() && seg != "." && seg != "..")
}

fn collect_offline_type_cands(root: &Path, out: &mut Vec<TypeCand>, invalid: &mut Vec<Value>) {
    let idir = root.join("packages").join("installed");
    for p in sorted_json_files(&idir) {
        let Some(rec) = read_json_file(&p) else {
            invalid.push(json!({"path": abs_rel(root, &p), "code": "NF-OBJ-040", "message": "安装记录 JSON 无法解析，跳过其中的类型"}));
            continue;
        };
        if rec.get("schema").and_then(Value::as_str) != Some("nf-package-install/1") {
            continue;
        }
        if rec.pointer("/installed/state").and_then(Value::as_str) != Some("installed") {
            continue; // 旧版本/已升级记录不当作当前可用类型
        }
        let Some(iid) = rec.get("id").and_then(Value::as_str) else { continue; };
        if !safe_rel_path(iid) { continue; }
        let store = root.join("packages").join("store").join(iid);
        let pkg_id = rec.pointer("/manifest/id").and_then(Value::as_str).unwrap_or(iid).to_string();
        let pkg_ver = rec.pointer("/manifest/version").and_then(Value::as_str).map(|x| x.to_string());
        for f in rec.pointer("/manifest/files").and_then(Value::as_array).cloned().unwrap_or_default() {
            let Some(rel) = f.get("path").and_then(Value::as_str) else { continue; };
            if !(rel.starts_with("types/") || rel.starts_with("object-types/")) || !rel.ends_with(".json") {
                continue;
            }
            if !safe_rel_path(rel) {
                invalid.push(json!({"path": format!("packages/store/{iid}/{rel}"), "code": "NF-OBJ-039", "message": "离线包内类型路径不安全，拒绝读取"}));
                continue;
            }
            let store_file = store.join(rel);
            let rel_store = format!("packages/store/{iid}/{rel}");
            let Some(doc) = read_json_file(&store_file) else {
                invalid.push(json!({"path": rel_store, "code": "NF-OBJ-040", "message": "离线包清单声明的类型文件缺失或无法解析"}));
                continue;
            };
            let doc = adapt_candidate(doc, "offline-package", &rel_store, Some(&pkg_id), pkg_ver.as_deref());
            out.push(TypeCand { origin: "offline-package", path: rel_store, doc, source_id: Some(pkg_id.clone()) });
        }
    }
}

fn collect_type_cands(root: &Path, invalid: &mut Vec<Value>) -> Vec<TypeCand> {
    let mut out: Vec<TypeCand> = Vec::new();
    // 1) local registry: <root>/object-types/<id>/<version>.json
    let tdir = root.join(TYPE_DIR);
    for d in sorted_subdirs(&tdir) {
        for p in sorted_json_files(&d) {
            let rel = abs_rel(root, &p);
            let Some(doc) = read_json_file(&p) else {
                invalid.push(json!({"path": rel, "code": "NF-OBJ-040", "message": "本地类型文件无法解析（损坏，不静默跳过）"}));
                continue;
            };
            let doc = adapt_candidate(doc, "local", &rel, Some("local"), None);
            let an = analyze_type(&doc);
            if let Some(first) = an.issues.first() {
                invalid.push(json!({"path": rel, "code": first["code"], "message": first["message"]}));
                continue;
            }
            let id = an.type_id.clone().unwrap_or_default();
            let ver = an.type_version.clone().unwrap_or_default();
            let expected = format!("{TYPE_DIR}/{id}/{ver}.json");
            if rel != expected {
                invalid.push(json!({"path": rel, "code": "NF-OBJ-040", "message": format!("本地类型文件路径与定义 id/version 不一致（期望 {expected}）")}));
                continue;
            }
            out.push(TypeCand { origin: "local", path: rel, doc, source_id: Some("local".into()) });
        }
    }
    // 2) installed domain packs (V6-17): <root>/domain_packs/installed/<pack>/types/*.json
    let dpi = root.join("domain_packs").join("installed");
    for d in sorted_subdirs(&dpi) {
        let pack = d.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string();
        if pack.is_empty() { continue; }
        for p in sorted_json_files(&d.join("types")) {
            let rel = abs_rel(root, &p);
            let Some(doc) = read_json_file(&p) else {
                invalid.push(json!({"path": rel, "code": "NF-OBJ-040", "message": "已装域包内类型文件无法解析"}));
                continue;
            };
            let doc = adapt_candidate(doc, "domain-pack", &rel, Some(&pack), None);
            out.push(TypeCand { origin: "domain-pack", path: rel, doc, source_id: Some(pack.clone()) });
        }
    }
    // 3) V6-20 offline packages: installed records → store types/*.json
    collect_offline_type_cands(root, &mut out, invalid);
    out.sort_by(|a, b| a.path.cmp(&b.path));
    out
}

fn cand_id(doc: &Value) -> String {
    doc.get("id").and_then(Value::as_str).unwrap_or("").to_string()
}

fn cand_version(doc: &Value) -> String {
    doc.get("version").and_then(Value::as_str).unwrap_or("").to_string()
}

/// 同一 id 的候选：若本地库有该 id，则只用本地库；否则用域包/离线包来源。按 version 升序稳定排序。
fn candidates_for_id<'a>(cands: &'a [TypeCand], id: &str) -> Vec<&'a TypeCand> {
    let all: Vec<&TypeCand> = cands.iter().filter(|c| cand_id(&c.doc) == id).collect();
    let local: Vec<&TypeCand> = all.iter().filter(|c| c.origin == "local").cloned().collect();
    let mut v = if !local.is_empty() { local } else { all };
    v.sort_by(|a, b| semver_key(&cand_version(&a.doc)).cmp(&semver_key(&cand_version(&b.doc))));
    v
}

/// 查找一个可用类型（version=None → 活动版本=最高版本；local 优先）。返回 (cand, analysis)。
fn lookup_type(root: &Path, id: &str, version: Option<&str>) -> Option<(TypeCand, TypeAnalysis)> {
    let mut invalid = Vec::new();
    let cands = collect_type_cands(root, &mut invalid);
    let list = candidates_for_id(&cands, id);
    let pick = match version {
        Some(v) => list.into_iter().find(|c| cand_version(&c.doc) == v),
        None => list.last().cloned(),
    }?;
    let an = analyze_type(&pick.doc);
    if !an.issues.is_empty() {
        return None;
    }
    Some((pick.clone(), an))
}

fn active_version_of(root: &Path, id: &str) -> Option<String> {
    let mut invalid = Vec::new();
    let cands = collect_type_cands(root, &mut invalid);
    let list = candidates_for_id(&cands, id);
    list.last().map(|c| cand_version(&c.doc))
}

// ============================================================ V6-07 address store (refs)

fn build_address_store(root: &Path) -> Value {
    let mut orders: Vec<Value> = Vec::new();
    for p in sorted_json_files(&root.join("orders")) {
        if let Some(doc) = read_json_file(&p) {
            if doc.get("schema").and_then(Value::as_str) == Some("nf-production-order/1") {
                orders.push(doc);
            }
        }
    }
    let mut revisions: Vec<Value> = Vec::new();
    for d in sorted_subdirs(&root.join("orders").join("revisions")) {
        for p in sorted_json_files(&d) {
            if let Some(doc) = read_json_file(&p) {
                if doc.get("schema").and_then(Value::as_str) == Some("nf-production-order/1") {
                    revisions.push(doc);
                }
            }
        }
    }
    let extra = read_json_file(&root.join("address-store.json")).unwrap_or(json!({}));
    let arr_or = |k: &str| extra.get(k).and_then(Value::as_array).cloned().unwrap_or_default();
    let aliases = match read_json_file(&root.join("address-aliases.json")) {
        Some(Value::Array(a)) => a,
        Some(v) => v.get("aliases").and_then(Value::as_array).cloned().unwrap_or_default(),
        None => Vec::new(),
    };
    json!({
        "orders": orders,
        "revisions": revisions,
        "runs": [],
        "documents": arr_or("documents"),
        "modules": arr_or("modules"),
        "assets": arr_or("assets"),
        "aliases": aliases,
        "forbidden": arr_or("forbidden"),
    })
}

fn parse_object_uri(raw: &str) -> Result<(String, Option<String>), String> {
    let Some(tail) = raw.strip_prefix("nf://object/") else {
        return Err("不是 nf://object/<id> 地址".into());
    };
    if tail.is_empty() || tail.ends_with('/') || tail.contains('/') || tail.contains('?') || tail.contains('#') {
        return Err("nf://object 地址不允许子路径/query/fragment/尾斜线".into());
    }
    let (id, pin) = match tail.split_once('@') {
        Some((a, b)) => {
            if b.is_empty() || b.contains('@') {
                return Err("object 地址 @version pin 语法非法".into());
            }
            (a, Some(b.to_string()))
        }
        None => (tail, None),
    };
    if !valid_instance_id(id) {
        return Err(format!("object id {id:?} 不合法（须 obj_ 开头的小写字母数字下划线）"));
    }
    if let Some(v) = &pin {
        if !valid_semver(v) {
            return Err(format!("object 的 @version pin {v:?} 不是 x.y.z"));
        }
    }
    Ok((id.to_string(), pin))
}

struct RefTarget {
    ukind: String,
    uid: String,
    upin: Option<String>,
}

/// 静态校验：地址语法 + 地址 kind 与 ref.kind/ref.scope 一致（不需要 root；不做目标存在性）。
fn classify_ref(field: &Value, value: &str, path: &str, fname: &str) -> Result<RefTarget, Value> {
    let rf = field.get("ref").cloned().unwrap_or(json!({}));
    let kind_decl = rf.get("kind").and_then(Value::as_str).unwrap_or("any");
    let scope = rf.get("scope").and_then(Value::as_str).unwrap_or("any");
    let (ukind, uid, upin): (String, String, Option<String>) = if value.starts_with("nf://object/") {
        match parse_object_uri(value) {
            Ok((id, pin)) => ("object".to_string(), id, pin),
            Err(e) => {
                return Err(issue("NF-OBJ-027", path, Some(fname), format!("ref 值 {value:?} 不是合法对象地址：{e}")));
            }
        }
    } else if value.starts_with("nf://") {
        match address::parse_address(value) {
            Ok(p) => (p.kind, p.id, p.pin_value),
            Err(e) => {
                return Err(issue("NF-OBJ-027", path, Some(fname), format!("ref 值 {value:?} 不是合法 nf:// 地址：{}", e.message)));
            }
        }
    } else {
        return Err(issue("NF-OBJ-027", path, Some(fname), format!("ref 值 {value:?} 必须以 nf:// 开头")));
    };
    if !["object", "order", "document", "module", "asset"].contains(&ukind.as_str()) {
        return Err(issue("NF-OBJ-027", path, Some(fname), format!("ref 目标 kind={ukind} 不被支持（只支持 object/order/document/module/asset）")));
    }
    if kind_decl != "any" && kind_decl != ukind {
        return Err(issue("NF-OBJ-027", path, Some(fname), format!("ref.kind={kind_decl} 与地址 {value} 的 kind={ukind} 不一致")));
    }
    if scope == "local" && ukind != "object" {
        return Err(issue("NF-OBJ-029", path, Some(fname), format!("ref.scope=local 只允许 nf://object/<id>，实际 {ukind}")));
    }
    if scope == "store" && ukind == "object" {
        return Err(issue("NF-OBJ-029", path, Some(fname), "ref.scope=store 不允许 object 实例地址（请用 scope=local 或 any）"));
    }
    Ok(RefTarget { ukind, uid, upin })
}

/// 校验一个 ref 字段值；返回空或一条 issue。仅在 root 存在时调用。
fn check_ref_value(
    field: &Value,
    value: &str,
    root: &Path,
    store: &mut Option<Value>,
    path: &str,
    fname: &str,
) -> Vec<Value> {
    let rt = match classify_ref(field, value, path, fname) {
        Ok(x) => x,
        Err(i) => return vec![i],
    };
    let ref_type = field.get("ref").and_then(|r| r.get("type")).and_then(Value::as_str);
    if rt.ukind == "object" {
        let ip = root.join(INSTANCE_DIR).join(format!("{}.json", rt.uid));
        let Some(target) = read_json_file(&ip) else {
            return vec![issue("NF-OBJ-028", path, Some(fname), format!("ref 目标不存在（dangling）：{value}；先创建该对象再重存"))];
        };
        if target.get("schema").and_then(Value::as_str) != Some(INSTANCE_VALUE) {
            return vec![issue("NF-OBJ-028", path, Some(fname), format!("ref 目标文件不是 nf-object-instance/1：{value}"))];
        }
        if let (Some(pin), Some(ver)) = (rt.upin.as_deref(), target.get("type_version").and_then(Value::as_str)) {
            if pin != ver {
                return vec![issue("NF-OBJ-029", path, Some(fname), format!("ref 的 @version pin {pin} 与目标 type_version {ver} 不符"))];
            }
        }
        if let Some(want) = ref_type {
            let got = target.get("type").and_then(Value::as_str).unwrap_or("");
            if got != want {
                return vec![issue("NF-OBJ-029", path, Some(fname), format!("ref.type={want} 但目标对象类型是 {got}"))];
            }
        }
        return Vec::new();
    }
    // 非 object：V6-07 地址解析（store 快照 + aliases）
    if store.is_none() {
        *store = Some(build_address_store(root));
    }
    let st = store.as_ref().unwrap();
    let res = address::resolve_address(value, st);
    let state = res.get("state").and_then(Value::as_str).unwrap_or("");
    match state {
        "resolved" | "moved" | "retired" => Vec::new(),
        "missing" => vec![issue("NF-OBJ-028", path, Some(fname), format!("ref 目标不存在（dangling）：{value}（{}）", res.get("message").and_then(Value::as_str).unwrap_or("missing")))],
        "forbidden" => vec![issue("NF-OBJ-029", path, Some(fname), format!("ref 目标不可访问（forbidden）：{value}"))],
        "invalid" => {
            let msg = res.get("message").and_then(Value::as_str).unwrap_or("").to_string();
            let code = if msg.contains("pin") { "NF-OBJ-029" } else { "NF-OBJ-027" };
            vec![issue(code, path, Some(fname), format!("ref 目标地址无效（{value}）：{msg}"))]
        }
        _ => vec![issue("NF-OBJ-028", path, Some(fname), format!("ref 目标无法解析（{state}）：{value}"))],
    }
}

// ============================================================ instance validation / defaults

fn field_by_name(type_def: &Value, name: &str) -> Option<Value> {
    type_def
        .get("fields")
        .and_then(Value::as_array)
        .and_then(|a| a.iter().find(|f| f.get("name").and_then(Value::as_str) == Some(name)).cloned())
}

/// V6-27：number/integer 字段声明 quantity → 由 nf-quantity/1 同源校验并派生 display/digests。
/// 值超出声明 decimals 时拒绝（不静默舍入）；未声明 quantity 或字段缺省时不产生任何变化（旧实例 digest 稳定）。
fn quantity_fields(type_def: &Value, fields: &Value) -> (Map<String, Value>, Vec<Value>) {
    let mut out: Map<String, Value> = Map::new();
    let mut issues: Vec<Value> = Vec::new();
    let Some(map) = fields.as_object() else { return (out, issues); };
    let Some(fields_arr) = type_def.get("fields").and_then(Value::as_array) else { return (out, issues); };
    for f in fields_arr {
        let Some(q) = f.get("quantity").and_then(Value::as_object) else { continue; };
        let name = f.get("name").and_then(Value::as_str).unwrap_or("").to_string();
        if name.is_empty() {
            continue;
        }
        let Some(v) = map.get(&name) else { continue; };
        let Some(n) = v.as_number() else { continue; };
        let raw = n.to_string();
        let path = format!("$.{name}");
        if raw.contains('e') || raw.contains('E') {
            issues.push(issue("NF-OBJ-024", &path, Some(&name), format!("quantity 字段 {name} 的值 {raw} 含指数写法，无法规范为十进制；修复：用普通十进制数值")));
            continue;
        }
        let unit = q.get("unit").cloned().unwrap_or(Value::Null);
        let decimals = q.get("decimals").cloned().unwrap_or(Value::Null);
        let rounding = q.get("rounding").and_then(Value::as_str).unwrap_or("half_up");
        let locale = q.get("locale").and_then(Value::as_str).unwrap_or("en-US");
        let prec = json!({"decimals": decimals, "rounding": rounding, "scale": "decimal"});
        match crate::quantity::build_quantity(&Value::String(raw.clone()), &unit, Some(&prec), &json!(locale), None) {
            Ok(qn) => {
                let mut norm = raw.clone();
                if norm.contains('.') {
                    while norm.ends_with('0') {
                        norm.pop();
                    }
                    if norm.ends_with('.') {
                        norm.pop();
                    }
                }
                if norm == "-0" {
                    norm = "0".to_string();
                }
                if qn["value"].as_str() != Some(norm.as_str()) {
                    let dec = q.get("decimals").and_then(Value::as_u64).unwrap_or(0);
                    issues.push(issue("NF-OBJ-024", &path, Some(&name), format!("quantity 字段 {name} 的值 {raw} 超出声明 precision.decimals={dec}（拒绝静默舍入）；修复：按精度提供值或调整 decimals")));
                } else {
                    out.insert(name, qn);
                }
            }
            Err(e) => issues.push(issue("NF-OBJ-024", &path, Some(&name), format!("quantity 校验失败（{}）：{}", e.code, e.message))),
        }
    }
    (out, issues)
}

/// 未填且有 default 的字段按声明顺序补上；default 已在类型编译期验证过自身合法性。
fn apply_defaults(type_def: &Value, given: &Value) -> (Value, Vec<String>) {
    let mut map: Map<String, Value> = given.as_object().cloned().unwrap_or_default();
    let mut defaulted: Vec<String> = Vec::new();
    for f in type_def.get("fields").and_then(Value::as_array).cloned().unwrap_or_default() {
        let Some(name) = f.get("name").and_then(Value::as_str) else { continue; };
        if !map.contains_key(name) {
            if let Some(dv) = f.get("default") {
                if !dv.is_null() {
                    map.insert(name.to_string(), dv.clone());
                    defaulted.push(name.to_string());
                }
            }
        }
    }
    (Value::Object(map), defaulted)
}

fn path_field(path: &str) -> String {
    let rest = path.strip_prefix("$.").unwrap_or("");
    rest.split(|c| c == '.' || c == '[').next().unwrap_or("").to_string()
}

/// 把编译后 JSON Schema 的校验错误映射成 NF-OBJ 码 + path/fix（仍以同一编译结果为准）。
fn explain_schema_issue(type_def: &Value, effective: &Value, si: &SchemaIssue) -> Value {
    let fname = path_field(&si.path);
    let field = if fname.is_empty() { None } else { Some(fname.as_str()) };
    let fdef = field_by_name(type_def, &fname);
    let msg = si.message.as_str();
    let (code, text) = if msg.starts_with("缺少必填字段") {
        ("NF-OBJ-021", msg.to_string())
    } else if msg.starts_with("未知字段") {
        ("NF-OBJ-025", msg.to_string())
    } else if msg.starts_with("类型不匹配") {
        let is_null = effective.get(&fname).map(|v| v.is_null()).unwrap_or(false);
        if is_null { ("NF-OBJ-026", format!("字段 {fname} 为 null；{msg}")) } else { ("NF-OBJ-022", format!("字段 {fname}：{msg}")) }
    } else if msg.starts_with("该位置不允许任何值") {
        ("NF-OBJ-025", msg.to_string())
    } else if msg.contains("enum") {
        ("NF-OBJ-023", format!("字段 {fname}：{msg}"))
    } else if msg.contains("pattern") && field_type(fdef.as_ref().unwrap_or(&json!({}))) == "ref" {
        ("NF-OBJ-027", format!("字段 {fname}：{msg}（ref 值须 nf://…）"))
    } else if msg.contains("minLength") || msg.contains("maxLength") || msg.contains("minimum") || msg.contains("maximum") || msg.contains("pattern") {
        ("NF-OBJ-024", format!("字段 {fname}：{msg}"))
    } else {
        ("NF-OBJ-024", format!("字段 {fname}：{msg}"))
    };
    issue(code, si.path.clone(), field, text)
}

struct FieldCheck {
    issues: Vec<Value>,
    deferred: Vec<String>,
    refs_checked: bool,
    quantities: Map<String, Value>,
}

fn validate_fields(
    type_def: &Value,
    compiled: &Value,
    effective: &Value,
    root: Option<&Path>,
    defer_refs: bool,
) -> FieldCheck {
    let mut schema_issues: Vec<SchemaIssue> = Vec::new();
    validate_at(compiled, effective, "$", compiled, &mut schema_issues, 0);
    let mut issues: Vec<Value> = Vec::new();
    for si in &schema_issues {
        issues.push(explain_schema_issue(type_def, effective, si));
    }
    // V6-27 fast path：类型未声明任何 quantity 字段时完全不进入 quantity 派生（不克隆 fields、不构造空映射，保持旧路径开销）。
    let has_quantity = type_def.get("fields").and_then(Value::as_array).map(|a| a.iter().any(|f| f.get("quantity").is_some())).unwrap_or(false);
    let quantities: Map<String, Value> = if has_quantity {
        let (q_map, qissues) = quantity_fields(type_def, effective);
        issues.extend(qissues);
        q_map
    } else {
        Map::new()
    };
    let mut deferred: Vec<String> = Vec::new();
    let mut store: Option<Value> = None;
    // 只读遍历：不克隆 fields 数组与 effective map（50 字段热路径）。
    let map = effective.as_object();
    for f in type_def.get("fields").and_then(Value::as_array).into_iter().flatten() {
        if field_type(f) != "ref" {
            continue;
        }
        let Some(name) = f.get("name").and_then(Value::as_str) else { continue; };
        let Some(val) = map.and_then(|m| m.get(name)) else { continue; };
        let Some(sv) = val.as_str() else { continue; }; // 类型错已由 schema 校验报出
        let p = format!("$.{name}");
        // 若 pattern 已报错（不是 nf:// 开头），不重复报地址错误
        if !sv.starts_with("nf://") {
            continue;
        }
        match root {
            Some(r) => {
                let mut sub = check_ref_value(f, sv, r, &mut store, &p, name);
                issues.append(&mut sub);
            }
            None => match classify_ref(f, sv, &p, name) {
                Err(i) => issues.push(i),
                Ok(_) => {
                    if defer_refs {
                        deferred.push(name.to_string());
                    } else {
                        issues.push(issue("NF-OBJ-028", &p, Some(name), format!("ref 字段 {name} 未能校验目标：未提供 root 且未显式 defer_refs=true")));
                    }
                }
            },
        }
    }
    FieldCheck { issues, deferred, refs_checked: root.is_some(), quantities }
}

fn instance_skeleton(type_def: &Value, schema_digest: &str, type_digest: &str, id: &str, fields: &Value, defaulted: &[String], quantities: &Map<String, Value>) -> Value {
    let tid = type_def.get("id").and_then(Value::as_str).unwrap_or("");
    let tv = type_def.get("version").and_then(Value::as_str).unwrap_or("");
    let mut out = json!({
        "schema": INSTANCE_VALUE,
        "id": id,
        "type": tid,
        "type_version": tv,
        "type_digest": type_digest,
        "fields": fields,
        "defaulted": defaulted,
        "derived_from": {
            "type": tid, "type_version": tv, "type_digest": type_digest, "schema_digest": schema_digest,
        },
        "instance_digest": "0".repeat(64),
    });
    if !quantities.is_empty() {
        out["quantities"] = Value::Object(quantities.clone());
    }
    out
}

fn with_instance_digest(mut inst: Value) -> Value {
    let mut body = inst.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("instance_digest");
    }
    let d = digest_allow_float(&body);
    inst["instance_digest"] = json!(d);
    inst
}

fn instance_digest_ok(inst: &Value) -> Option<bool> {
    let stored = inst.get("instance_digest").and_then(Value::as_str)?;
    let mut body = inst.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("instance_digest");
    }
    Some(digest_allow_float(&body) == stored)
}

// ============================================================ type index (list/search/revalidate)

struct TypeIndex {
    /// id → (version → type_digest)；仅含可校验通过的候选
    map: BTreeMap<String, BTreeMap<String, String>>,
}

impl TypeIndex {
    fn active(&self, id: &str) -> Option<(String, String)> {
        let m = self.map.get(id)?;
        m.iter()
            .max_by(|a, b| semver_key(a.0).cmp(&semver_key(b.0)))
            .map(|(v, d)| (v.clone(), d.clone()))
    }
    fn digest(&self, id: &str, version: &str) -> Option<&String> {
        self.map.get(id).and_then(|m| m.get(version))
    }
}

fn build_type_index(root: &Path) -> TypeIndex {
    let mut invalid = Vec::new();
    let cands = collect_type_cands(root, &mut invalid);
    let mut ids: BTreeSet<String> = BTreeSet::new();
    for c in &cands {
        let id = cand_id(&c.doc);
        if !id.is_empty() {
            ids.insert(id);
        }
    }
    let mut map: BTreeMap<String, BTreeMap<String, String>> = BTreeMap::new();
    for id in ids {
        let list = candidates_for_id(&cands, &id);
        let mut versions: BTreeMap<String, String> = BTreeMap::new();
        for c in list {
            let an = analyze_type(&c.doc);
            if an.issues.is_empty() {
                if let (Some(v), Some(d)) = (an.type_version, an.type_digest) {
                    versions.insert(v, d);
                }
            }
        }
        if !versions.is_empty() {
            map.insert(id, versions);
        }
    }
    TypeIndex { map }
}

fn instance_files(root: &Path) -> Vec<PathBuf> {
    sorted_json_files(&root.join(INSTANCE_DIR))
}

// ============================================================ op: type validate

pub fn object_type_validate_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let def = req_value(req, "type")?;
    let an = analyze_type(def);
    let out = json!({
        "schema": TYPE_CHECK_VALUE,
        "valid": an.issues.is_empty(),
        "type_id": an.type_id,
        "type_version": an.type_version,
        "type_digest": an.type_digest,
        "schema_digest": an.schema_digest,
        "compiled": an.compiled,
        "form": an.form,
        "type": an.normalized,
        "issues": an.issues,
    });
    ensure_schema(TYPE_CHECK_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ op: type list

pub fn object_type_list_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    let mut invalid: Vec<Value> = Vec::new();
    let cands = collect_type_cands(&root, &mut invalid);
    let mut ids: BTreeSet<String> = BTreeSet::new();
    for c in &cands {
        let id = cand_id(&c.doc);
        if !id.is_empty() {
            ids.insert(id);
        }
    }
    let mut types: Vec<Value> = Vec::new();
    for id in ids {
        let list = candidates_for_id(&cands, &id);
        let mut valid: Vec<(TypeCand, TypeAnalysis)> = Vec::new();
        for c in list {
            let an = analyze_type(&c.doc);
            if an.issues.is_empty() {
                valid.push((c.clone(), an));
            } else {
                let first = &an.issues[0];
                invalid.push(json!({"path": c.path, "code": first["code"], "message": first["message"]}));
            }
        }
        let Some((c, an)) = valid.last() else { continue; };
        let norm = an.normalized.as_ref().unwrap_or(&Value::Null);
        let src = norm.get("source").cloned().unwrap_or(json!({}));
        types.push(json!({
            "id": cand_id(&c.doc),
            "title": norm.get("title").and_then(Value::as_str).unwrap_or(""),
            "version": an.type_version.clone().unwrap_or_default(),
            "type_digest": an.type_digest.clone().unwrap_or_default(),
            "schema_digest": an.schema_digest.clone().unwrap_or_default(),
            "field_count": norm.get("fields").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0),
            "origin": c.origin,
            "source_kind": src.get("kind").and_then(Value::as_str).unwrap_or(c.origin),
            "source_id": src.get("id").and_then(Value::as_str).unwrap_or(""),
            "path": c.path,
            "versions_count": valid.len(),
        }));
    }
    let out = json!({
        "schema": TYPE_LIST_VALUE,
        "root": root.to_string_lossy().replace('\\', "/"),
        "count": types.len(),
        "types": types,
        "invalid": invalid,
    });
    ensure_schema(TYPE_LIST_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ op: type show

pub fn object_type_show_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    let id = req_str(req, "id")?.to_string();
    let want_version = opt_str(req, "version")?.filter(|x| !x.is_empty()).map(str::to_string);
    let mut invalid: Vec<Value> = Vec::new();
    let cands = collect_type_cands(&root, &mut invalid);
    let list = candidates_for_id(&cands, &id);
    let mut valid: Vec<(TypeCand, TypeAnalysis)> = Vec::new();
    let mut bad_issues: Vec<Value> = Vec::new();
    for c in list {
        let an = analyze_type(&c.doc);
        if an.issues.is_empty() {
            valid.push((c.clone(), an));
        } else if bad_issues.is_empty() {
            bad_issues = an.issues.clone();
        }
    }
    let active_version = valid.last().map(|(c, _)| cand_version(&c.doc));
    let versions: Vec<Value> = valid
        .iter()
        .map(|(c, an)| {
            json!({
                "version": cand_version(&c.doc),
                "type_digest": an.type_digest.clone().unwrap_or_default(),
                "schema_digest": an.schema_digest.clone().unwrap_or_default(),
                "origin": c.origin,
                "path": c.path,
                "valid": true,
            })
        })
        .collect();
    let pick = match &want_version {
        Some(v) => valid.iter().find(|(c, _)| cand_version(&c.doc) == *v),
        None => valid.last(),
    };
    let out = match pick {
        Some((c, an)) => {
            let norm = an.normalized.clone().unwrap_or(Value::Null);
            json!({
                "schema": TYPE_SHOW_VALUE, "found": true, "valid": true, "id": id,
                "version": cand_version(&c.doc), "active_version": active_version,
                "origin": c.origin,
                "type": norm,
                "compiled": an.compiled.clone().unwrap_or(Value::Null),
                "form": an.form.clone().unwrap_or(Value::Null),
                "schema_digest": an.schema_digest.clone(),
                "source": norm.get("source").cloned().unwrap_or(Value::Null),
                "versions": versions,
                "issues": [],
            })
        }
        None => {
            let mut issues = if want_version.is_some() && !bad_issues.is_empty() {
                bad_issues.clone()
            } else {
                Vec::new()
            };
            if issues.is_empty() {
                issues.push(issue("NF-OBJ-012", "$", None, format!("未找到类型 {id}{}", want_version.as_ref().map(|v| format!("@{v}")).unwrap_or_else(|| "（活动版本）".into()))));
            }
            json!({
                "schema": TYPE_SHOW_VALUE, "found": false, "valid": false, "id": id,
                "version": Value::Null, "active_version": active_version,
                "origin": Value::Null, "type": Value::Null, "compiled": Value::Null, "form": Value::Null,
                "schema_digest": Value::Null, "source": Value::Null,
                "versions": versions, "issues": issues,
            })
        }
    };
    ensure_schema(TYPE_SHOW_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ op: instance validate

fn invalid_type_check(
    type_id: Option<String>,
    type_version: Option<String>,
    fields: &Value,
    issues: Vec<Value>,
) -> Value {
    json!({
        "schema": CHECK_VALUE, "valid": false,
        "type_id": type_id, "type_version": type_version,
        "type_digest": Value::Null, "schema_digest": Value::Null,
        "instance_id": Value::Null, "instance_digest": Value::Null,
        "fields": fields, "defaulted": [], "issues": issues, "deferred_refs": [],
        "refs_checked": false,
    })
}

pub fn object_instance_validate_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let fields = req.get("fields").cloned().unwrap_or_else(|| json!({}));
    if !fields.is_object() {
        return Err(usage("fields 必须是 JSON object"));
    }
    let root_opt: Option<PathBuf> = match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => Some(PathBuf::from(s.replace('\\', "/"))),
        None | Some(Value::Null) => None,
        Some(_) => return Err(usage("root 必须是字符串")),
    };
    let defer_refs = opt_bool(req, "defer_refs")?;
    let id_opt = opt_str(req, "id")?.filter(|x| !x.is_empty()).map(str::to_string);

    // 类型来源：inline type 或 type_id 查库
    let (type_def, compiled, schema_digest, type_digest) = if let Some(t) = req.get("type") {
        if !t.is_object() {
            return Err(usage("type 必须是 nf-object-type/1 对象（或改用 type_id + root 查库）"));
        }
        let an = analyze_type(t);
        if !an.issues.is_empty() {
            let out = invalid_type_check(an.type_id.clone(), an.type_version.clone(), &fields, an.issues.clone());
            ensure_schema(CHECK_SCHEMA, &out)?;
            return Ok((0, out));
        }
        (
            an.normalized.clone().unwrap(),
            an.compiled.clone().unwrap(),
            an.schema_digest.clone().unwrap(),
            an.type_digest.clone().unwrap(),
        )
    } else {
        let type_id = opt_str(req, "type_id")?.filter(|x| !x.is_empty()).map(str::to_string)
            .ok_or_else(|| usage("object-instance-validate 需要 type（inline）或 type_id（配 root）"))?;
        let version = opt_str(req, "type_version")?.filter(|x| !x.is_empty()).map(str::to_string);
        let root = root_opt.as_ref().ok_or_else(|| fail("NF-OBJ-012", "用 type_id 校验需要 root（类型库所在数据根）"))?;
        match lookup_type(root, &type_id, version.as_deref()) {
            Some((_c, an)) => (
                an.normalized.clone().unwrap(),
                an.compiled.clone().unwrap(),
                an.schema_digest.clone().unwrap(),
                an.type_digest.clone().unwrap(),
            ),
            None => {
                return Err(fail(
                    "NF-OBJ-012",
                    format!("未找到类型 {type_id}{}", version.as_ref().map(|v| format!("@{v}")).unwrap_or_default()),
                ));
            }
        }
    };

    let (effective, defaulted) = apply_defaults(&type_def, &fields);
    let fc = validate_fields(&type_def, &compiled, &effective, root_opt.as_deref(), defer_refs);
    let quantities = fc.quantities.clone();
    let mut issues = fc.issues;
    if let Some(id) = &id_opt {
        if !valid_instance_id(id) {
            issues.push(issue("NF-OBJ-030", "$.id", Some("id"), format!("对象实例 id {id:?} 不合法：须 ^obj_[a-z0-9_]{{3,64}}$")));
        }
    }
    let valid = issues.is_empty();
    let tid = type_def.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let tv = type_def.get("version").and_then(Value::as_str).unwrap_or("").to_string();
    let inst = if valid {
        id_opt.as_ref().map(|id| with_instance_digest(instance_skeleton(&type_def, &schema_digest, &type_digest, id, &effective, &defaulted, &quantities)))
    } else {
        None
    };
    let out = json!({
        "schema": CHECK_VALUE,
        "valid": valid,
        "type_id": tid,
        "type_version": tv,
        "type_digest": type_digest,
        "schema_digest": schema_digest,
        "instance_id": id_opt,
        "instance_digest": inst.as_ref().and_then(|i| i.get("instance_digest").cloned()),
        "fields": effective,
        "quantities": Value::Object(quantities),
        "defaulted": defaulted,
        "issues": issues,
        "deferred_refs": fc.deferred,
        "refs_checked": fc.refs_checked,
    });
    ensure_schema(CHECK_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ op: instance list

pub fn object_instance_list_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    let type_filter = opt_str(req, "type_id")?.filter(|x| !x.is_empty()).map(str::to_string);
    let index = build_type_index(&root);
    let mut instances: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for p in instance_files(&root) {
        let rel = abs_rel(&root, &p);
        let Some(inst) = read_json_file(&p) else {
            invalid.push(json!({"path": rel, "code": "NF-OBJ-040", "message": "实例文件 JSON 无法解析（损坏）"}));
            continue;
        };
        if let Some(first) = validate(INSTANCE_SCHEMA, &inst).first() {
            invalid.push(json!({"path": rel, "code": "NF-OBJ-020", "message": format!("{}（path={}）", first.message, first.path)}));
            continue;
        }
        let id = inst.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        let ty = inst.get("type").and_then(Value::as_str).unwrap_or("").to_string();
        if let Some(f) = &type_filter {
            if f != &ty {
                continue;
            }
        }
        let tv = inst.get("type_version").and_then(Value::as_str).unwrap_or("").to_string();
        let td = inst.get("type_digest").and_then(Value::as_str).unwrap_or("").to_string();
        let idd = inst.get("instance_digest").and_then(Value::as_str).unwrap_or("").to_string();
        let mut state = "current";
        match index.digest(&ty, &tv) {
            None => state = "missing_type",
            Some(d) => {
                if d != &td || instance_digest_ok(&inst) != Some(true) {
                    state = "invalid";
                } else {
                    match index.active(&ty) {
                        Some((av, _)) if av != tv => state = "stale",
                        _ => state = "current",
                    }
                }
            }
        }
        instances.push(json!({
            "id": id, "type": ty, "type_version": tv, "type_digest": td,
            "instance_digest": idd, "path": rel, "state": state,
        }));
    }
    let out = json!({
        "schema": INSTANCE_LIST_VALUE,
        "root": root.to_string_lossy().replace('\\', "/"),
        "count": instances.len(),
        "instances": instances,
        "invalid": invalid,
    });
    ensure_schema(INSTANCE_LIST_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ op: instance show

fn not_found_instance(id: &str, active_version: Option<String>, issues: Vec<Value>, path: Option<String>) -> Value {
    json!({
        "schema": INSTANCE_SHOW_VALUE, "found": false, "id": id, "path": path,
        "stale": false, "active_version": active_version, "valid": false,
        "instance": Value::Null, "issues": issues, "defaulted": [], "deferred_refs": [],
    })
}

pub fn object_instance_show_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    let id = req_str(req, "id")?.to_string();
    let index = build_type_index(&root);
    if !valid_instance_id(&id) {
        let out = not_found_instance(&id, None, vec![issue("NF-OBJ-030", "$.id", Some("id"), format!("对象实例 id {id:?} 不合法"))], None);
        ensure_schema(INSTANCE_SHOW_SCHEMA, &out)?;
        return Ok((0, out));
    }
    let path = root.join(INSTANCE_DIR).join(format!("{id}.json"));
    let rel = format!("{INSTANCE_DIR}/{id}.json");
    if !path.is_file() {
        let out = not_found_instance(&id, None, vec![issue("NF-OBJ-033", "$", None, format!("对象实例 {id} 不存在"))], None);
        ensure_schema(INSTANCE_SHOW_SCHEMA, &out)?;
        return Ok((0, out));
    }
    let Some(inst) = read_json_file(&path) else {
        let out = not_found_instance(&id, None, vec![issue("NF-OBJ-040", "$", None, format!("实例文件 {rel} 无法解析（损坏）"))], Some(rel));
        ensure_schema(INSTANCE_SHOW_SCHEMA, &out)?;
        return Ok((0, out));
    };
    let ty = inst.get("type").and_then(Value::as_str).unwrap_or("").to_string();
    let tv = inst.get("type_version").and_then(Value::as_str).unwrap_or("").to_string();
    let td = inst.get("type_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let active_version = index.active(&ty).map(|(v, _)| v);
    let mut issues: Vec<Value> = Vec::new();
    for si in validate(INSTANCE_SCHEMA, &inst) {
        let fld = path_field(&si.path);
        issues.push(issue("NF-OBJ-020", si.path.clone(), if fld.is_empty() { None } else { Some(fld.as_str()) }, format!("实例结构不合法：{}", si.message)));
    }
    if instance_digest_ok(&inst) != Some(true) {
        issues.push(issue("NF-OBJ-032", "$.instance_digest", None, "instance_digest 与内容重算不一致"));
    }
    match lookup_type(&root, &ty, Some(&tv)) {
        Some((_c, an)) => {
            if an.type_digest.as_deref() != Some(td.as_str()) {
                issues.push(issue("NF-OBJ-031", "$.type_digest", None, format!("实例 type_digest 与类型 {ty}@{tv} 当前 digest 不一致")));
            }
            let compiled = an.compiled.clone().unwrap_or(Value::Null);
            let norm = an.normalized.clone().unwrap_or(Value::Null);
            if compiled.is_object() {
                let fields = inst.get("fields").cloned().unwrap_or(json!({}));
                let fc = validate_fields(&norm, &compiled, &fields, Some(&root), false);
                issues.extend(fc.issues);
            }
        }
        None => issues.push(issue("NF-OBJ-012", "$.type_version", None, format!("实例绑定的类型 {ty}@{tv} 不在类型库"))),
    }
    let valid = issues.is_empty();
    let stale = active_version.as_deref() != Some(tv.as_str());
    let defaulted: Vec<Value> = inst.get("defaulted").and_then(Value::as_array).cloned().unwrap_or_default();
    let out = json!({
        "schema": INSTANCE_SHOW_VALUE, "found": true, "id": id, "path": rel,
        "stale": stale, "active_version": active_version, "valid": valid,
        "instance": inst, "issues": issues, "defaulted": defaulted, "deferred_refs": [],
    });
    ensure_schema(INSTANCE_SHOW_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ op: search (no per-type branches)

fn clip(s: &str, max_chars: usize) -> String {
    let mut out: String = s.chars().take(max_chars).collect();
    if s.chars().count() > max_chars {
        out.push('…');
    }
    out
}

fn value_text(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Number(n) => n.to_string(),
        Value::Bool(b) => b.to_string(),
        Value::Null => "null".to_string(),
        other => other.to_string(),
    }
}

/// 打分（文件扫描与持久搜索索引两条路径共用同一逻辑；无 per-type 分支）。
fn score_text(
    id: &str,
    ty: &str,
    path: &str,
    fields: &[(String, String)],
    ql: &str,
    type_filter: Option<&str>,
    field_filter: Option<&str>,
    known: &BTreeSet<String>,
) -> Option<Value> {
    if let Some(f) = type_filter {
        if f != ty {
            return None;
        }
    }
    let mut score: u64 = 0;
    let mut matched: Vec<String> = Vec::new();
    let mut snippet = String::new();
    for (fname, vtext) in fields {
        if let Some(ff) = field_filter {
            if ff != fname {
                continue;
            }
        }
        let mut hit = false;
        let mut s: u64 = 0;
        if vtext.to_lowercase().contains(ql) {
            hit = true;
            s = 2;
            if snippet.is_empty() {
                snippet = clip(vtext, 120);
            }
        }
        if fname.to_lowercase().contains(ql) {
            hit = true;
            s = s.max(3);
        }
        if hit {
            score = score.max(s);
            if !matched.iter().any(|x| x == fname) {
                matched.push(fname.clone());
            }
        }
    }
    if field_filter.is_none() && (ty.to_lowercase().contains(ql) || id.to_lowercase().contains(ql)) {
        score = score.max(1);
    }
    if score == 0 {
        return None;
    }
    matched.sort();
    Some(json!({
        "type": ty, "id": id, "path": path, "score": score,
        "matched_fields": matched, "snippet": snippet,
        "type_known": known.contains(ty),
    }))
}

fn search_one(
    p: &Path,
    root: &Path,
    ql: &str,
    type_filter: Option<&str>,
    field_filter: Option<&str>,
    known: &BTreeSet<String>,
) -> Option<Value> {
    let inst = read_json_file(p)?;
    if inst.get("schema").and_then(Value::as_str) != Some(INSTANCE_VALUE) {
        return None;
    }
    let ty = inst.get("type").and_then(Value::as_str)?;
    let id = inst.get("id").and_then(Value::as_str)?;
    let fields: Vec<(String, String)> = inst
        .get("fields")
        .and_then(Value::as_object)
        .map(|m| m.iter().map(|(k, v)| (k.clone(), value_text(v))).collect())
        .unwrap_or_default();
    score_text(id, ty, &abs_rel(root, p), &fields, ql, type_filter, field_filter, known)
}

// ---- 搜索索引（派生、可重建；写 op 维护；读失效则回退逐文件扫描，不静默错）

fn search_index_path(root: &Path) -> PathBuf {
    root.join("object-search-index.json")
}

fn index_entry(id: &str, ty: &str, fields: &serde_json::Map<String, Value>) -> Value {
    let mut fm = Map::new();
    for (k, v) in fields {
        fm.insert(k.clone(), json!(value_text(v)));
    }
    json!({"id": id, "type": ty, "path": format!("{INSTANCE_DIR}/{id}.json"), "fields": fm})
}

fn rebuild_index_entries(root: &Path) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    for p in instance_files(root) {
        let Some(inst) = read_json_file(&p) else { continue; };
        if inst.get("schema").and_then(Value::as_str) != Some(INSTANCE_VALUE) {
            continue;
        }
        let (Some(id), Some(ty)) = (inst.get("id").and_then(Value::as_str), inst.get("type").and_then(Value::as_str)) else {
            continue;
        };
        let empty = Map::new();
        let fields = inst.get("fields").and_then(Value::as_object).unwrap_or(&empty);
        out.push(index_entry(id, ty, fields));
    }
    out.sort_by(|a, b| {
        a.get("id").and_then(Value::as_str).unwrap_or("").cmp(b.get("id").and_then(Value::as_str).unwrap_or(""))
    });
    out
}

fn write_search_index(root: &Path, entries: &[Value]) {
    let doc = json!({"schema": "nf-object-search-index/1", "count": entries.len(), "instances": entries});
    let _ = write_text_atomic(&search_index_path(root), &canonical_string_allow_float(&doc));
}

fn load_search_index(root: &Path) -> Option<Vec<Value>> {
    let doc = read_json_file(&search_index_path(root))?;
    if doc.get("schema").and_then(Value::as_str) != Some("nf-object-search-index/1") {
        return None;
    }
    let arr = doc.get("instances")?.as_array()?.clone();
    for e in &arr {
        if !e.get("id").map(|x| x.is_string()).unwrap_or(false)
            || !e.get("type").map(|x| x.is_string()).unwrap_or(false)
            || !e.get("path").map(|x| x.is_string()).unwrap_or(false)
            || !e.get("fields").map(|x| x.is_object()).unwrap_or(false)
        {
            return None;
        }
    }
    Some(arr)
}

/// 写 op 的尽力维护：索引写失败不影响实例写入；下一次搜索发现索引与目录不一致会回退扫描（正确优先）。
fn search_index_upsert(root: &Path, inst: &Value) {
    let (Some(id), Some(ty)) = (inst.get("id").and_then(Value::as_str), inst.get("type").and_then(Value::as_str)) else {
        return;
    };
    let empty = Map::new();
    let fields = inst.get("fields").and_then(Value::as_object).unwrap_or(&empty);
    let mut entries = load_search_index(root).unwrap_or_else(|| rebuild_index_entries(root));
    entries.retain(|e| e.get("id").and_then(Value::as_str) != Some(id));
    entries.push(index_entry(id, ty, fields));
    entries.sort_by(|a, b| {
        a.get("id").and_then(Value::as_str).unwrap_or("").cmp(b.get("id").and_then(Value::as_str).unwrap_or(""))
    });
    write_search_index(root, &entries);
}

fn search_index_remove(root: &Path, id: &str) {
    if !search_index_path(root).is_file() {
        return;
    }
    if let Some(mut entries) = load_search_index(root) {
        entries.retain(|e| e.get("id").and_then(Value::as_str) != Some(id));
        write_search_index(root, &entries);
    }
}

pub fn object_instance_search_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    let raw_q = req.get("query").and_then(Value::as_str).unwrap_or("");
    let q = raw_q.trim();
    if q.is_empty() {
        return Err(fail("NF-OBJ-038", "搜索需要非空 query 字符串"));
    }
    let ql = q.to_lowercase();
    let type_filter = opt_str(req, "type_id")?.filter(|x| !x.is_empty()).map(str::to_string);
    let field_filter = opt_str(req, "field")?.filter(|x| !x.is_empty()).map(str::to_string);
    if let Some(f) = &field_filter {
        if !valid_field_name(f) {
            return Err(fail("NF-OBJ-038", format!("field 过滤 {f:?} 不是合法字段名")));
        }
    }
    let limit = req.get("limit").and_then(Value::as_u64).unwrap_or(100).clamp(1, 1000) as usize;
    let mut invalid = Vec::new();
    let known: BTreeSet<String> = collect_type_cands(&root, &mut invalid)
        .iter()
        .map(|c| cand_id(&c.doc))
        .filter(|x| !x.is_empty())
        .collect();
    let tf = type_filter.as_deref();
    let ff = field_filter.as_deref();
    let mut hits: Vec<Value> = Vec::new();
    let dir_ids: BTreeSet<String> = instance_files(&root)
        .iter()
        .filter_map(|p| p.file_stem().and_then(|x| x.to_str()).map(|s| s.to_string()))
        .collect();
    let mut used_index = false;
    if let Some(entries) = load_search_index(&root) {
        let idx_ids: BTreeSet<String> = entries
            .iter()
            .filter_map(|e| e.get("id").and_then(Value::as_str).map(|s| s.to_string()))
            .collect();
        if idx_ids == dir_ids {
            used_index = true;
            for e in &entries {
                let id = e.get("id").and_then(Value::as_str).unwrap_or("");
                let ty = e.get("type").and_then(Value::as_str).unwrap_or("");
                let path = e.get("path").and_then(Value::as_str).unwrap_or("");
                let fields: Vec<(String, String)> = e
                    .get("fields")
                    .and_then(Value::as_object)
                    .map(|m| m.iter().map(|(k, v)| (k.clone(), v.as_str().unwrap_or("").to_string())).collect())
                    .unwrap_or_default();
                if let Some(h) = score_text(id, ty, path, &fields, &ql, tf, ff, &known) {
                    hits.push(h);
                }
            }
        }
    }
    if !used_index {
        // 索引缺失/与目录不一致 → 回退逐文件扫描（正确优先；大目录并行）。
        let files = instance_files(&root);
        let nthreads: usize = 6;
        if files.len() < 32 {
            for p in &files {
                if let Some(h) = search_one(p, &root, &ql, tf, ff, &known) {
                    hits.push(h);
                }
            }
        } else {
            let chunk = (files.len() + nthreads - 1) / nthreads;
            std::thread::scope(|scope| {
                let mut handles = Vec::new();
                for part in files.chunks(chunk.max(1)) {
                    let root_ref = &root;
                    let ql_ref = &ql;
                    let known_ref = &known;
                    handles.push(scope.spawn(move || -> Vec<Value> {
                        let mut out: Vec<Value> = Vec::new();
                        for p in part {
                            if let Some(h) = search_one(p, root_ref, ql_ref, tf, ff, known_ref) {
                                out.push(h);
                            }
                        }
                        out
                    }));
                }
                for h in handles {
                    if let Ok(mut v) = h.join() {
                        hits.append(&mut v);
                    }
                }
            });
        }
    }
    hits.sort_by(|a, b| {
        let sa = a.get("score").and_then(Value::as_u64).unwrap_or(0);
        let sb = b.get("score").and_then(Value::as_u64).unwrap_or(0);
        sb.cmp(&sa)
            .then(a.get("type").and_then(Value::as_str).unwrap_or("").cmp(b.get("type").and_then(Value::as_str).unwrap_or("")))
            .then(a.get("id").and_then(Value::as_str).unwrap_or("").cmp(b.get("id").and_then(Value::as_str).unwrap_or("")))
    });
    let total = hits.len();
    if hits.len() > limit {
        hits.truncate(limit);
    }
    let out = json!({
        "schema": SEARCH_VALUE,
        "root": root.to_string_lossy().replace('\\', "/"),
        "query": q,
        "type_id": type_filter,
        "field": field_filter,
        "count": hits.len(),
        "total": total,
        "hits": hits,
    });
    ensure_schema(SEARCH_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ op: revalidate (type evolution)

pub fn object_instance_revalidate_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    let type_filter = opt_str(req, "type_id")?.filter(|x| !x.is_empty()).map(str::to_string);
    let index = build_type_index(&root);
    let mut cache: BTreeMap<(String, String), Option<(Value, Value, String, String)>> = BTreeMap::new();
    let mut load = |ty: &str, v: &str| -> Option<(Value, Value, String, String)> {
        let key = (ty.to_string(), v.to_string());
        if let Some(hit) = cache.get(&key) {
            return hit.clone();
        }
        let val = lookup_type(&root, ty, Some(v)).map(|(_c, an)| {
            (
                an.normalized.clone().unwrap_or(Value::Null),
                an.compiled.clone().unwrap_or(Value::Null),
                an.type_digest.clone().unwrap_or_default(),
                an.schema_digest.clone().unwrap_or_default(),
            )
        });
        cache.insert(key, val.clone());
        val
    };
    let mut results: Vec<Value> = Vec::new();
    let mut invalid_files: Vec<Value> = Vec::new();
    let (mut n_valid, mut n_stale, mut n_invalid, mut n_missing) = (0usize, 0usize, 0usize, 0usize);
    for p in instance_files(&root) {
        let rel = abs_rel(&root, &p);
        let Some(inst) = read_json_file(&p) else {
            invalid_files.push(json!({"path": rel, "code": "NF-OBJ-040", "message": "实例文件 JSON 无法解析（损坏）"}));
            continue;
        };
        if let Some(first) = validate(INSTANCE_SCHEMA, &inst).first() {
            invalid_files.push(json!({"path": rel, "code": "NF-OBJ-020", "message": format!("{}（path={}）", first.message, first.path)}));
            continue;
        }
        let id = inst.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        let ty = inst.get("type").and_then(Value::as_str).unwrap_or("").to_string();
        if let Some(f) = &type_filter {
            if f != &ty {
                continue;
            }
        }
        let tv = inst.get("type_version").and_then(Value::as_str).unwrap_or("").to_string();
        let td = inst.get("type_digest").and_then(Value::as_str).unwrap_or("").to_string();
        let fields = inst.get("fields").cloned().unwrap_or(json!({}));
        let current = index.active(&ty);
        let mut issues: Vec<Value> = Vec::new();
        let mut latest_issues: Vec<Value> = Vec::new();
        let mut latest_valid = Value::Null;
        let mut state = "valid";
        match load(&ty, &tv) {
            None => {
                state = "missing_type";
                issues.push(issue("NF-OBJ-012", "$.type_version", None, format!("实例绑定的类型 {ty}@{tv} 不在类型库")));
            }
            Some((norm, compiled, tdig, _sd)) => {
                if tdig != td {
                    issues.push(issue("NF-OBJ-031", "$.type_digest", None, format!("实例 type_digest {td} 与类型 {ty}@{tv} 的 digest {tdig} 不一致")));
                }
                if instance_digest_ok(&inst) != Some(true) {
                    issues.push(issue("NF-OBJ-032", "$.instance_digest", None, "instance_digest 与内容重算不一致"));
                }
                let fc = validate_fields(&norm, &compiled, &fields, Some(&root), false);
                issues.extend(fc.issues);
                state = if !issues.is_empty() { "invalid" } else if current.as_ref().map(|(v, _)| v != &tv).unwrap_or(false) { "stale" } else { "valid" };
            }
        }
        if let Some((av, _ad)) = &current {
            if av != &tv {
                match load(&ty, av) {
                    Some((lnorm, lcompiled, _, _)) => {
                        let fc = validate_fields(&lnorm, &lcompiled, &fields, Some(&root), false);
                        latest_issues = fc.issues;
                        latest_valid = json!(latest_issues.is_empty());
                    }
                    None => {
                        latest_valid = json!(false);
                    }
                }
            } else {
                latest_valid = json!(issues.is_empty());
                latest_issues = issues.clone();
            }
        }
        match state {
            "valid" => n_valid += 1,
            "stale" => n_stale += 1,
            "missing_type" => n_missing += 1,
            _ => n_invalid += 1,
        }
        results.push(json!({
            "id": id, "type": ty, "type_version": tv, "type_digest": td,
            "current_type_version": current.as_ref().map(|(v, _)| v.clone()),
            "current_type_digest": current.as_ref().map(|(_, d)| d.clone()),
            "state": state, "issues": issues,
            "latest_valid": latest_valid, "latest_issues": latest_issues,
        }));
    }
    let out = json!({
        "schema": REVALIDATE_VALUE,
        "root": root.to_string_lossy().replace('\\', "/"),
        "count": results.len(),
        "valid": n_valid, "stale": n_stale, "invalid": n_invalid, "missing_type": n_missing,
        "results": results,
        "invalid_files": invalid_files,
    });
    ensure_schema(REVALIDATE_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ op: export verify

pub fn object_export_verify_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let inst = req_value(req, "export")?;
    let root_opt: Option<PathBuf> = match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => Some(PathBuf::from(s.replace('\\', "/"))),
        None | Some(Value::Null) => None,
        Some(_) => return Err(usage("root 必须是字符串")),
    };
    let mut issues: Vec<Value> = Vec::new();
    for si in validate(INSTANCE_SCHEMA, inst) {
        let fld = path_field(&si.path);
        issues.push(issue("NF-OBJ-020", si.path.clone(), if fld.is_empty() { None } else { Some(fld.as_str()) }, format!("导出物结构不合法：{}", si.message)));
    }
    let ty = inst.get("type").and_then(Value::as_str).unwrap_or("").to_string();
    let tv = inst.get("type_version").and_then(Value::as_str).unwrap_or("").to_string();
    let td = inst.get("type_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let id = inst.get("id").and_then(Value::as_str).map(|x| x.to_string());
    let fields = inst.get("fields").cloned().unwrap_or(json!({}));
    let defaulted: Vec<Value> = inst.get("defaulted").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut type_id_out: Value = if ty.is_empty() { Value::Null } else { json!(ty) };
    let mut type_version_out: Value = if tv.is_empty() { Value::Null } else { json!(tv) };
    let mut type_digest_out: Value = Value::Null;
    let mut schema_digest_out: Value = Value::Null;
    let mut resolved: Option<(Value, Value, String, String)> = None;
    if let Some(t) = req.get("type") {
        let an = analyze_type(t);
        if !an.issues.is_empty() {
            issues.extend(an.issues.clone());
        } else {
            resolved = Some((an.normalized.clone().unwrap(), an.compiled.clone().unwrap(), an.type_digest.clone().unwrap(), an.schema_digest.clone().unwrap()));
        }
    } else if let Some(root) = &root_opt {
        match lookup_type(root, &ty, if tv.is_empty() { None } else { Some(&tv) }) {
            Some((_c, an)) => {
                resolved = Some((an.normalized.clone().unwrap(), an.compiled.clone().unwrap(), an.type_digest.clone().unwrap(), an.schema_digest.clone().unwrap()));
            }
            None => issues.push(issue("NF-OBJ-012", "$.type_version", None, format!("导出物引用的类型 {ty}@{tv} 不在类型库，且未提供 type 定义"))),
        }
    } else if !ty.is_empty() {
        issues.push(issue("NF-OBJ-012", "$.type_version", None, "未提供 type 定义或 root：无法独立核对导出物的类型 schema"));
    }
    if let Some((norm, compiled, tdig, sdig)) = &resolved {
        type_id_out = norm.get("id").cloned().unwrap_or(type_id_out);
        type_version_out = norm.get("version").cloned().unwrap_or(type_version_out);
        type_digest_out = json!(tdig);
        schema_digest_out = json!(sdig);
        if td != *tdig {
            issues.push(issue("NF-OBJ-031", "$.type_digest", None, format!("导出物 type_digest {td} 与类型 {ty}@{tv} 当前 digest {tdig} 不一致")));
        }
        let fc = validate_fields(norm, compiled, &fields, root_opt.as_deref(), false);
        issues.extend(fc.issues);
        if instance_digest_ok(inst) != Some(true) {
            issues.push(issue("NF-OBJ-032", "$.instance_digest", None, "instance_digest 与内容重算不一致（导出物被改过或 digest 不可复算）"));
        }
    }
    let valid = issues.is_empty();
    let out = json!({
        "schema": CHECK_VALUE,
        "valid": valid,
        "type_id": type_id_out,
        "type_version": type_version_out,
        "type_digest": type_digest_out,
        "schema_digest": schema_digest_out,
        "instance_id": id,
        "instance_digest": if valid { inst.get("instance_digest").cloned().unwrap_or(Value::Null) } else { Value::Null },
        "fields": fields,
        "defaulted": defaulted,
        "issues": issues,
        "deferred_refs": [],
        "refs_checked": root_opt.is_some(),
    });
    ensure_schema(CHECK_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ write helpers

fn require_confirm(req: &Value) -> Result<(), CoreError> {
    if !opt_bool(req, "confirm")? {
        return Err(fail("NF-OBJ-036", "写操作需显式确认（CLI --confirm / MCP params._meta.consent=true）；无确认零副作用"));
    }
    Ok(())
}

fn req_at_by(req: &Value) -> Result<(String, String), CoreError> {
    let at = opt_str(req, "at")?.filter(|x| !x.is_empty()).map(str::to_string).unwrap_or_else(now_iso);
    let by = opt_str(req, "by")?.filter(|x| !x.is_empty()).unwrap_or("local-user").to_string();
    Ok((at, by))
}

fn issue_to_core(v: &Value) -> CoreError {
    let code = v.get("code").and_then(Value::as_str).unwrap_or("NF-OBJ-001");
    let path = v.get("path").and_then(Value::as_str).unwrap_or("$");
    let msg = v.get("message").and_then(Value::as_str).unwrap_or("校验失败");
    CoreError::new(code).with_message(format!("{path}: {msg}")).at(path)
}

// ============================================================ op: type register

pub fn object_type_register_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let (at, by) = req_at_by(req)?;
    let def = req_value(req, "type")?;
    let an = analyze_type(def);
    if let Some(first) = an.issues.first() {
        return Err(issue_to_core(first));
    }
    let normalized = an.normalized.clone().unwrap();
    let id = an.type_id.clone().unwrap();
    let version = an.type_version.clone().unwrap();
    let tdig = an.type_digest.clone().unwrap();
    let sdig = an.schema_digest.clone().unwrap();
    let id_dir = root.join(TYPE_DIR).join(&id);
    let mut existing: Vec<(String, String)> = Vec::new();
    for p in sorted_json_files(&id_dir) {
        if let Some(doc) = read_json_file(&p) {
            if let (Some(v), Some(d)) = (doc.get("version").and_then(Value::as_str), doc.get("type_digest").and_then(Value::as_str)) {
                existing.push((v.to_string(), d.to_string()));
            }
        }
    }
    if let Some((_, d)) = existing.iter().find(|(v, _)| v == &version) {
        if d == &tdig {
            let out = json!({
                "schema": OPERATION_VALUE, "action": "register-type", "ok": true, "already": true,
                "id": id, "type": id, "version": version, "type_digest": tdig, "schema_digest": sdig,
                "instance_id": Value::Null, "instance_digest": Value::Null,
                "path": format!("{TYPE_DIR}/{id}/{version}.json"), "out": Value::Null,
                "at": at, "by": by, "defaulted": [], "warnings": [],
            });
            ensure_schema(OPERATION_SCHEMA, &out)?;
            return Ok((0, out));
        }
        return Err(fail(
            "NF-OBJ-011",
            format!("类型 {id}@{version} 已存在但 digest 不同（已有 {d}，本次 {tdig}）；改类型请升 version"),
        ));
    }
    if let Some((maxv, _)) = existing.iter().max_by(|a, b| semver_key(&a.0).cmp(&semver_key(&b.0))) {
        if semver_key(&version) <= semver_key(maxv) {
            return Err(fail(
                "NF-OBJ-011",
                format!("类型 {id} 已注册最高版本 {maxv}；新版本 {version} 必须更高（改类型→新 version/digest）"),
            ));
        }
    }
    let target = id_dir.join(format!("{version}.json"));
    let text = canonical_string_allow_float(&normalized);
    write_text_atomic(&target, &text)?;
    // 复读核对（落盘后 digest 一致才算成功）
    match read_json_file(&target) {
        Some(back) => {
            let mut b = back.clone();
            if let Some(o) = b.as_object_mut() {
                o.remove("type_digest");
                o.remove("source");
            }
            if digest_allow_float(&b) != tdig {
                return Err(fail("NF-OBJ-039", "写入后复读 type_digest 不符"));
            }
        }
        None => return Err(fail("NF-OBJ-039", "写入后复读失败：类型文件不可解析")),
    }
    let out = json!({
        "schema": OPERATION_VALUE, "action": "register-type", "ok": true, "already": false,
        "id": id, "type": id, "version": version, "type_digest": tdig, "schema_digest": sdig,
        "instance_id": Value::Null, "instance_digest": Value::Null,
        "path": format!("{TYPE_DIR}/{id}/{version}.json"), "out": Value::Null,
        "at": at, "by": by, "defaulted": [], "warnings": [],
    });
    ensure_schema(OPERATION_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ op: instance save (create/edit)

pub fn object_instance_save_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let (at, by) = req_at_by(req)?;
    let type_id = opt_str(req, "type_id")?.or(opt_str(req, "type")?.and(None))
        .filter(|x| !x.is_empty())
        .map(str::to_string)
        .ok_or_else(|| usage("object-instance-save 需要 type_id（已注册类型 id）"))?;
    // 兼容 --type 别名：opt_str(req,"type") 若是字符串也可用
    let type_id = if type_id.is_empty() {
        req.get("type").and_then(Value::as_str).unwrap_or("").to_string()
    } else {
        type_id
    };
    let fields_in = req.get("fields").cloned().unwrap_or_else(|| json!({}));
    if !fields_in.is_object() {
        return Err(usage("fields 必须是 JSON object"));
    }
    let explicit_id = opt_str(req, "id")?.filter(|x| !x.is_empty()).map(str::to_string);
    if let Some(id) = &explicit_id {
        if !valid_instance_id(id) {
            return Err(fail("NF-OBJ-030", format!("对象实例 id {id:?} 不合法：须 ^obj_[a-z0-9_]{{3,64}}$")));
        }
    }
    let req_version = opt_str(req, "type_version")?.filter(|x| !x.is_empty()).map(str::to_string);
    let upgrade = opt_bool(req, "upgrade")?;
    let if_match = opt_str(req, "if_match_digest")?.filter(|x| !x.is_empty()).map(str::to_string);
    let defer_refs = opt_bool(req, "defer_refs")?;
    let seed = opt_str(req, "seed")?.unwrap_or("").to_string();

    let existing: Option<Value> = match &explicit_id {
        Some(id) => {
            let p = root.join(INSTANCE_DIR).join(format!("{id}.json"));
            if p.is_file() {
                let Some(inst) = read_json_file(&p) else {
                    return Err(fail("NF-OBJ-040", format!("已有实例文件 {id}.json 无法解析（损坏）；先修复或删除")));
                };
                if inst.get("schema").and_then(Value::as_str) != Some(INSTANCE_VALUE) {
                    return Err(fail("NF-OBJ-040", format!("已有实例文件 {id}.json 形状不符（不是 nf-object-instance/1）")));
                }
                Some(inst)
            } else {
                None
            }
        }
        None => None,
    };

    let target_version: String;
    if let Some(inst) = &existing {
        let etype = inst.get("type").and_then(Value::as_str).unwrap_or("").to_string();
        if etype != type_id {
            return Err(fail("NF-OBJ-031", format!("实例已属于类型 {etype}，不允许原地改成 {type_id}；请新建实例")));
        }
        let ever = inst.get("type_version").and_then(Value::as_str).unwrap_or("").to_string();
        match &req_version {
            Some(v) if v != &ever => {
                if !upgrade {
                    return Err(fail("NF-OBJ-031", format!("实例绑定 type_version={ever}；要切到 {v} 请显式 upgrade=true（不悄悄改旧数据）")));
                }
                target_version = v.clone();
            }
            _ => target_version = ever,
        }
        if let Some(m) = &if_match {
            let cur = inst.get("instance_digest").and_then(Value::as_str).unwrap_or("");
            if cur != m {
                return Err(fail("NF-OBJ-032", format!("if_match_digest 不符（当前 {cur}，期望 {m}）；并发编辑冲突，请重读后再改")));
            }
        }
    } else {
        match &req_version {
            Some(v) => target_version = v.clone(),
            None => match active_version_of(&root, &type_id) {
                Some(v) => target_version = v,
                None => return Err(fail("NF-OBJ-012", format!("未找到类型 {type_id}（先用 nf object-type register 注册）"))),
            },
        }
    }
    let (type_cand, an) = match lookup_type(&root, &type_id, Some(&target_version)) {
        Some(x) => x,
        None => {
            return Err(fail(
                if existing.is_some() { "NF-OBJ-031" } else { "NF-OBJ-012" },
                format!("未找到类型 {type_id}@{target_version}"),
            ));
        }
    };
    let _ = type_cand;
    let type_def = an.normalized.clone().unwrap();
    let compiled = an.compiled.clone().unwrap();
    let tdig = an.type_digest.clone().unwrap();
    let sdig = an.schema_digest.clone().unwrap();
    if let Some(inst) = &existing {
        // 只有保持同一 type_version 时才要求 digest 与库中一致；显式 upgrade=true 切版本时旧 digest 当然不同。
        let ever = inst.get("type_version").and_then(Value::as_str).unwrap_or("");
        if ever == target_version {
            let ed = inst.get("type_digest").and_then(Value::as_str).unwrap_or("");
            if ed != tdig {
                return Err(fail("NF-OBJ-031", format!("实例 type_digest {ed} 与类型库中 {type_id}@{target_version} 的 digest {tdig} 不一致")));
            }
        }
    }

    let (effective, defaulted) = apply_defaults(&type_def, &fields_in);
    let fc = validate_fields(&type_def, &compiled, &effective, Some(&root), defer_refs);
    if let Some(first) = fc.issues.first() {
        return Err(issue_to_core(first));
    }

    let id = match &explicit_id {
        Some(id) => id.clone(),
        None => {
            let seedv = json!({
                "schema": "nf-object-instance-id/1", "type": type_id, "type_version": target_version,
                "fields": effective, "seed": seed,
            });
            let d = digest_allow_float(&seedv);
            format!("obj_{}", &d[..16])
        }
    };
    let inst = with_instance_digest(instance_skeleton(&type_def, &sdig, &tdig, &id, &effective, &defaulted, &fc.quantities));
    let idig = inst.get("instance_digest").and_then(Value::as_str).unwrap_or("").to_string();
    if let Some(first) = validate(INSTANCE_SCHEMA, &inst).first() {
        return Err(CoreError::new("NF-OBJ-040")
            .with_message(format!("内部构建的实例未过 schema：{}（path={}）", first.message, first.path))
            .with_exit(3));
    }
    let rel = format!("{INSTANCE_DIR}/{id}.json");
    let target = root.join(INSTANCE_DIR).join(format!("{id}.json"));
    let already = match &existing {
        Some(old) => old.get("instance_digest").and_then(Value::as_str) == Some(idig.as_str()),
        None => {
            // 自动 id 是内容寻址：同内容同 seed → 同 id → 幂等 already=true（不覆盖不同内容）。
            if target.exists() {
                match read_json_file(&target) {
                    Some(old) => old.get("instance_digest").and_then(Value::as_str) == Some(idig.as_str()),
                    None => false,
                }
            } else {
                false
            }
        }
    };
    if !already {
        if existing.is_none() && target.exists() {
            return Err(fail("NF-OBJ-034", format!("对象实例 id {id} 已存在且内容不同；换 id 或 seed 生成新 id")));
        }
        let text = canonical_string_allow_float(&inst);
        write_text_atomic(&target, &text)?;
        match read_json_file(&target) {
            Some(back) if instance_digest_ok(&back) == Some(true) => {}
            _ => return Err(fail("NF-OBJ-039", "写入后复读 instance_digest 不符")),
        }
    }
    search_index_upsert(&root, &inst);
    let out = json!({
        "schema": OPERATION_VALUE, "action": "save-instance", "ok": true, "already": already,
        "id": id, "type": type_id, "version": target_version,
        "type_digest": tdig, "schema_digest": sdig,
        "instance_id": id, "instance_digest": idig,
        "path": rel, "out": Value::Null,
        "at": at, "by": by, "defaulted": defaulted, "warnings": [],
    });
    ensure_schema(OPERATION_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ op: instance export

pub fn object_instance_export_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let id = req_str(req, "id")?.to_string();
    let out_rel = req_str(req, "out")?.to_string();
    if !valid_instance_id(&id) {
        return Err(fail("NF-OBJ-030", format!("对象实例 id {id:?} 不合法")));
    }
    if !safe_rel_path(&out_rel) || !out_rel.ends_with(".json") {
        return Err(fail("NF-OBJ-039", format!("out {out_rel:?} 必须是数据根内相对路径（.json 结尾，不含 ..、盘符、反斜杠或绝对路径）")));
    }
    let ip = root.join(INSTANCE_DIR).join(format!("{id}.json"));
    if !ip.is_file() {
        return Err(fail("NF-OBJ-033", format!("对象实例 {id} 不存在")));
    }
    let Some(inst) = read_json_file(&ip) else {
        return Err(fail("NF-OBJ-040", format!("实例文件 {INSTANCE_DIR}/{id}.json 无法解析（损坏）")));
    };
    if let Some(first) = validate(INSTANCE_SCHEMA, &inst).first() {
        return Err(fail("NF-OBJ-035", format!("导出失败：实例结构不合法 {}（path={}）", first.message, first.path)));
    }
    let ty = inst.get("type").and_then(Value::as_str).unwrap_or("").to_string();
    let tv = inst.get("type_version").and_then(Value::as_str).unwrap_or("").to_string();
    let td = inst.get("type_digest").and_then(Value::as_str).unwrap_or("").to_string();
    if instance_digest_ok(&inst) != Some(true) {
        return Err(fail("NF-OBJ-032", "导出失败：instance_digest 与内容重算不一致"));
    }
    let (type_cand, an) = match lookup_type(&root, &ty, Some(&tv)) {
        Some(x) => x,
        None => return Err(fail("NF-OBJ-035", format!("导出失败：导出物引用的类型 {ty}@{tv} 不在类型库"))),
    };
    let _ = type_cand;
    let type_def = an.normalized.clone().unwrap();
    let compiled = an.compiled.clone().unwrap();
    let sdig = an.schema_digest.clone().unwrap();
    if an.type_digest.as_deref() != Some(td.as_str()) {
        return Err(fail("NF-OBJ-031", "导出失败：实例 type_digest 与类型库中该版本的 digest 不一致"));
    }
    let fields = inst.get("fields").cloned().unwrap_or(json!({}));
    let fc = validate_fields(&type_def, &compiled, &fields, Some(&root), false);
    if let Some(first) = fc.issues.first() {
        return Err(issue_to_core(first));
    }
    let target = root.join(&out_rel);
    if target.is_dir() {
        return Err(fail("NF-OBJ-039", format!("out {out_rel} 是目录，不能写导出文件")));
    }
    let text = canonical_string_allow_float(&inst);
    write_text_atomic(&target, &text)?;
    let back = read_json_file(&target).ok_or_else(|| fail("NF-OBJ-039", "导出后复读失败"))?;
    if instance_digest_ok(&back) != Some(true) {
        return Err(fail("NF-OBJ-039", "导出后复读 instance_digest 不符"));
    }
    let idig = inst.get("instance_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let out = json!({
        "schema": EXPORT_VALUE,
        "ok": true,
        "id": id,
        "type": ty,
        "type_version": tv,
        "type_digest": td,
        "schema_digest": sdig,
        "instance_digest": idig,
        "export_digest": idig,
        "out": out_rel,
        "path": format!("{INSTANCE_DIR}/{id}.json"),
        "schema_valid": true,
        "export": inst,
    });
    ensure_schema(EXPORT_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ op: instance delete

pub fn object_instance_delete_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let (at, by) = req_at_by(req)?;
    let id = req_str(req, "id")?.to_string();
    if !valid_instance_id(&id) {
        return Err(fail("NF-OBJ-030", format!("对象实例 id {id:?} 不合法")));
    }
    let p = root.join(INSTANCE_DIR).join(format!("{id}.json"));
    if !p.is_file() {
        return Err(fail("NF-OBJ-033", format!("对象实例 {id} 不存在")));
    }
    let Some(inst) = read_json_file(&p) else {
        return Err(fail("NF-OBJ-040", format!("实例文件 {INSTANCE_DIR}/{id}.json 无法解析（损坏）")));
    };
    if let Some(m) = opt_str(req, "if_match_digest")?.filter(|x| !x.is_empty()) {
        let cur = inst.get("instance_digest").and_then(Value::as_str).unwrap_or("");
        if cur != m {
            return Err(fail("NF-OBJ-032", format!("if_match_digest 不符（当前 {cur}，期望 {m}）")));
        }
    }
    let ty = inst.get("type").and_then(Value::as_str).unwrap_or("").to_string();
    let tv = inst.get("type_version").and_then(Value::as_str).unwrap_or("").to_string();
    let td = inst.get("type_digest").and_then(Value::as_str).map(|x| x.to_string());
    let idig = inst.get("instance_digest").and_then(Value::as_str).map(|x| x.to_string());
    let defaulted: Vec<Value> = inst.get("defaulted").and_then(Value::as_array).cloned().unwrap_or_default();
    let sdig = lookup_type(&root, &ty, Some(&tv)).and_then(|(_c, an)| an.schema_digest);
    fs::remove_file(&p).map_err(|e| fail("NF-OBJ-039", format!("删除实例文件失败：{e}")))?;
    search_index_remove(&root, &id);
    let out = json!({
        "schema": OPERATION_VALUE, "action": "delete-instance", "ok": true, "already": false,
        "id": id, "type": ty, "version": tv,
        "type_digest": td, "schema_digest": sdig,
        "instance_id": id, "instance_digest": idig,
        "path": format!("{INSTANCE_DIR}/{id}.json"), "out": Value::Null,
        "at": at, "by": by, "defaulted": defaulted, "warnings": [],
    });
    ensure_schema(OPERATION_SCHEMA, &out)?;
    Ok((0, out))
}
