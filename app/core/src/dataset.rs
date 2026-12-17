//! V6-22 数据槽位（Dataset Slot）：nf-dataset-contract/1 + nf-dataset/1 + nf-dataset-slot/1 + nf-dataset-binding/1。
//!
//! - 契约：列按 name 声明 type/required/约束/主键；列名唯一；digest 可复算。
//! - 数据：CSV（UTF-8/BOM/引号/多行/CRLF/空值）或 JSON（array<object> 或 {columns?,rows}）严格按契约解析；
//!   错误写 issues[]：{code,path,column,row,line,message,fix,severity}，path 形如 columns.<name> / rows[3].amount。
//!   不做隐式转换（"5" 对 integer 列只在 CSV 文本中按严格整数字面量解析；不是把任意字符串转数字），公式只按文本。
//! - 摘要：row_digest = sha256(canonical({schema:"nf-dataset-row/1",columns,values}))；
//!   rows_digest = sha256(canonical({schema:"nf-dataset-rows/1",row_count,row_digests[]}))；
//!   dataset_digest = sha256(canonical({schema:"nf-dataset-digest/1",schema_digest,contract_digest,format,source_digest,columns,row_count,rows_digest}))；
//!   dataset id = "ds_" + sha256(canonical({schema:"nf-dataset-id/1",slot,dataset_digest}))[:16]。
//! - 绑定：target text/table/chart；列名/行键（pk）/范围（range）/下标（index）/行摘要（digest）/where；角色类型校验。
//! - 换数据：同 contract_digest/schema_digest 才可 swap；绑定在新数据上全部解析成功才可应用；旧 dataset/旧产物按 digest 保留。
//! - 写（register/import/slot-save/binding-save/swap/output-save）必须 confirm=true（CLI --confirm / MCP consent），capability edit；
//!   读操作 side_effect=none 免 consent；全部经同一 core op → CLI/Studio/MCP 同 digest。

use crate::canonical::{digest_allow_float, sha256_hex};
use crate::error::{registry as code_registry, CoreError};
use crate::ops::{opt_bool, opt_str, req_str, req_value, usage};
use crate::schema::{regex_matches, validate};
use serde_json::{json, Map, Number, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const ERROR_CODES: [&str; 50] = [
    "NF-DS-001", "NF-DS-002", "NF-DS-003", "NF-DS-004", "NF-DS-005", "NF-DS-006", "NF-DS-007",
    "NF-DS-008", "NF-DS-009", "NF-DS-010", "NF-DS-011", "NF-DS-012", "NF-DS-013", "NF-DS-014",
    "NF-DS-015", "NF-DS-016", "NF-DS-017", "NF-DS-018", "NF-DS-019", "NF-DS-020", "NF-DS-021",
    "NF-DS-022", "NF-DS-023", "NF-DS-024", "NF-DS-025", "NF-DS-026", "NF-DS-027", "NF-DS-028",
    "NF-DS-029", "NF-DS-101", "NF-DS-102", "NF-DS-103", "NF-DS-104", "NF-DS-105", "NF-DS-106",
    "NF-DS-107", "NF-DS-108", "NF-DS-109", "NF-DS-110", "NF-DS-111", "NF-DS-112", "NF-DS-113",
    "NF-DS-114", "NF-DS-115", "NF-DS-116", "NF-DS-117", "NF-DS-118", "NF-DS-119", "NF-DS-120",
    "NF-DS-121",
];

const CONTRACT_SCHEMA: &str = "nf-dataset-contract";
const DATASET_SCHEMA: &str = "nf-dataset";
const SLOT_SCHEMA: &str = "nf-dataset-slot";
const BINDING_SCHEMA: &str = "nf-dataset-binding";
const CONTRACT_CHECK_SCHEMA: &str = "nf-dataset-contract-check";
const CHECK_SCHEMA: &str = "nf-dataset-check";
const VERIFY_SCHEMA: &str = "nf-dataset-verify";
const BINDING_CHECK_SCHEMA: &str = "nf-dataset-binding-check";
const SWAP_SCHEMA: &str = "nf-dataset-swap";
const REASSEMBLE_SCHEMA: &str = "nf-dataset-reassemble";
const MANIFEST_SCHEMA: &str = "nf-dataset-manifest";
const OPERATION_SCHEMA: &str = "nf-dataset-operation";

const CONTRACT_VALUE: &str = "nf-dataset-contract/1";
const DATASET_VALUE: &str = "nf-dataset/1";
const SLOT_VALUE: &str = "nf-dataset-slot/1";
const BINDING_VALUE: &str = "nf-dataset-binding/1";
const CONTRACT_CHECK_VALUE: &str = "nf-dataset-contract-check/1";
const CHECK_VALUE: &str = "nf-dataset-check/1";
const VERIFY_VALUE: &str = "nf-dataset-verify/1";
const BINDING_CHECK_VALUE: &str = "nf-dataset-binding-check/1";
const SWAP_VALUE: &str = "nf-dataset-swap/1";
const REASSEMBLE_VALUE: &str = "nf-dataset-reassemble/1";
const MANIFEST_VALUE: &str = "nf-dataset-manifest/1";
const OPERATION_VALUE: &str = "nf-dataset-operation/1";

const CONTRACT_DIR: &str = "dataset-contracts";
const DATASET_DIR: &str = "datasets";
const SLOT_DIR: &str = "dataset-slots";
const BINDING_DIR: &str = "dataset-bindings";
const OUTPUT_DIR: &str = "dataset-outputs";
const SWAP_DIR: &str = "dataset-swaps";

/// 上限（计划 §3.1 性能/安全矩阵）：源 ≤ 32MiB、行 ≤ 200000、列 ≤ 512、回传 issues 最多 200 条。
const MAX_SOURCE_BYTES: usize = 33_554_432;
const MAX_ROWS: usize = 200_000;
const MAX_COLUMNS: usize = 512;
const MAX_ISSUES: usize = 200;
const COLUMN_TYPES: [&str; 6] = ["string", "integer", "number", "boolean", "date", "enum"];

pub(crate) fn fail(code: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg)
}

pub(crate) fn code_fix(code: &str) -> String {
    code_registry()
        .get(code)
        .map(|m| m.fix.clone())
        .unwrap_or_else(|| "修正输入后重试（见 app/docs/CONTRACT.md V6-22）".to_string())
}

pub(crate) fn issue_full(
    code: &str,
    path: impl Into<String>,
    column: Option<&str>,
    row: Option<usize>,
    line: Option<usize>,
    message: impl Into<String>,
) -> Value {
    json!({
        "code": code,
        "path": path.into(),
        "column": column,
        "row": row,
        "line": line,
        "message": message.into(),
        "fix": code_fix(code),
        "severity": "error",
    })
}

pub(crate) fn issue_at(code: &str, path: impl Into<String>, message: impl Into<String>) -> Value {
    issue_full(code, path, None, None, None, message)
}

pub(crate) fn issue_col(
    code: &str,
    path: impl Into<String>,
    column: &str,
    row: Option<usize>,
    line: Option<usize>,
    message: impl Into<String>,
) -> Value {
    issue_full(code, path, Some(column), row, line, message)
}

pub(crate) fn err_from_issue(v: &Value) -> CoreError {
    let code = v.get("code").and_then(Value::as_str).unwrap_or("NF-DS-001");
    let path = v.get("path").and_then(Value::as_str).unwrap_or("$");
    let msg = v.get("message").and_then(Value::as_str).unwrap_or("校验失败");
    let mut e = CoreError::new(code)
        .with_message(format!("{path}: {msg}"))
        .at(path);
    if let Some(f) = v.get("fix").and_then(Value::as_str) {
        e = e.with_fix(f);
    }
    e
}

pub(crate) fn now_iso() -> String {
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    let days = secs.div_euclid(86400);
    let rem = secs.rem_euclid(86400);
    let (h, mi, s) = (rem / 3600, (rem % 3600) / 60, rem % 60);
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

pub(crate) fn is_hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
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

fn semver_key(v: &str) -> (u64, u64, u64) {
    let mut it = v.split('.');
    let a = it.next().and_then(|x| x.parse().ok()).unwrap_or(0);
    let b = it.next().and_then(|x| x.parse().ok()).unwrap_or(0);
    let c = it.next().and_then(|x| x.parse().ok()).unwrap_or(0);
    (a, b, c)
}

fn valid_contract_id(s: &str) -> bool {
    let b = s.as_bytes();
    (2..=64).contains(&b.len())
        && b[0].is_ascii_lowercase()
        && b.iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'_' || *c == b'-')
}

pub(crate) fn valid_short_id(s: &str) -> bool {
    let b = s.as_bytes();
    (1..=64).contains(&b.len())
        && b[0].is_ascii_lowercase()
        && b.iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'_' || *c == b'-')
}

pub(crate) fn valid_column_name(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 128
        && s.trim() == s
        && !s.chars().any(|c| c == '\n' || c == '\r' || c == '\t' || c == '\u{0}')
}

pub(crate) fn read_json_file(p: &Path) -> Option<Value> {
    let bytes = fs::read(p).ok()?;
    serde_json::from_slice::<Value>(&bytes).ok()
}

pub(crate) fn write_text_atomic(p: &Path, text: &str) -> Result<(), CoreError> {
    let parent = p.parent().unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent)
        .map_err(|e| fail("NF-DS-022", format!("创建目录失败：{}（{e}）", parent.display())))?;
    let tmp = parent.join(format!(
        ".{}.tmp-{}-{}",
        p.file_name().and_then(|x| x.to_str()).unwrap_or("write"),
        std::process::id(),
        SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0)
    ));
    fs::write(&tmp, text.as_bytes())
        .map_err(|e| fail("NF-DS-022", format!("写临时文件失败：{}（{e}）", tmp.display())))?;
    fs::rename(&tmp, p).map_err(|e| {
        let _ = fs::remove_file(&tmp);
        fail("NF-DS-022", format!("落盘改名失败：{}（{e}）", p.display()))
    })?;
    Ok(())
}

pub(crate) fn root_of(req: &Value) -> Result<PathBuf, CoreError> {
    let s = req_str(req, "root")?;
    if s.trim().is_empty() {
        return Err(usage("root 不能为空"));
    }
    Ok(PathBuf::from(s.replace('\\', "/")))
}

pub(crate) fn require_root_dir(root: &Path) -> Result<(), CoreError> {
    if !root.is_dir() {
        return Err(fail("NF-DS-003", format!("数据根不存在或不是目录：{}", root.display())));
    }
    Ok(())
}

pub(crate) fn abs_rel(root: &Path, p: &Path) -> String {
    p.strip_prefix(root)
        .map(|x| x.to_string_lossy().replace('\\', "/"))
        .unwrap_or_else(|_| p.to_string_lossy().replace('\\', "/"))
}

pub(crate) fn ensure_schema(name: &str, value: &Value) -> Result<(), CoreError> {
    let issues = validate(name, value);
    if let Some(first) = issues.first() {
        return Err(CoreError::new("NF-DS-002")
            .with_message(format!("内部结果未过 {name} schema：{}（path={}）", first.message, first.path))
            .with_exit(1));
    }
    Ok(())
}

fn rel_file(root: &Path, rel: &str) -> Result<PathBuf, CoreError> {
    if rel.is_empty()
        || rel.starts_with('/')
        || rel.starts_with('\\')
        || rel.contains(':')
        || rel.split(|c| c == '/' || c == '\\').any(|seg| seg.is_empty() || seg == "." || seg == "..")
    {
        return Err(fail("NF-DS-013", format!("路径不安全（禁止绝对路径/..）：{rel}")));
    }
    Ok(root.join(rel.replace('\\', "/")))
}

pub(crate) fn sorted_json_files(dir: &Path) -> Vec<PathBuf> {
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

pub(crate) fn require_confirm(req: &Value) -> Result<(), CoreError> {
    if !opt_bool(req, "confirm")? {
        return Err(fail(
            "NF-DS-012",
            "写操作需显式确认（CLI --confirm / MCP params._meta.consent=true）；无确认零副作用",
        ));
    }
    Ok(())
}

pub(crate) fn req_at_by(req: &Value) -> Result<(String, String), CoreError> {
    let at = opt_str(req, "at")?
        .filter(|x| !x.is_empty())
        .map(str::to_string)
        .unwrap_or_else(now_iso);
    let by = opt_str(req, "by")?
        .filter(|x| !x.is_empty())
        .unwrap_or("local-user")
        .to_string();
    Ok((at, by))
}

fn digest_or_null(v: Option<&Value>) -> Value {
    v.cloned().unwrap_or(Value::Null)
}

// ============================================================ contract analysis

#[derive(Clone, Debug)]
pub(crate) struct ColumnDef {
    pub(crate) name: String,
    pub(crate) ty: String,
    pub(crate) required: bool,
    enum_values: Option<Vec<String>>,
    minimum: Option<f64>,
    maximum: Option<f64>,
    min_length: Option<usize>,
    max_length: Option<usize>,
    pattern: Option<String>,
    unique: bool,
    quantity: Option<Value>,
}

#[derive(Clone, Debug)]
pub(crate) struct ContractAnalysis {
    pub(crate) issues: Vec<Value>,
    normalized: Option<Value>,
    pub(crate) id: Option<String>,
    pub(crate) version: Option<String>,
    pub(crate) contract_digest: Option<String>,
    pub(crate) schema_digest: Option<String>,
    pub(crate) columns: Vec<ColumnDef>,
    pub(crate) primary_key: Vec<String>,
}

fn valid_date(s: &str) -> bool {
    let b = s.as_bytes();
    if b.len() != 10 || b[4] != b'-' || b[7] != b'-' {
        return false;
    }
    for i in [0usize, 1, 2, 3, 5, 6, 8, 9] {
        if !b[i].is_ascii_digit() {
            return false;
        }
    }
    let y: i32 = s[0..4].parse().unwrap_or(-1);
    let m: u32 = s[5..7].parse().unwrap_or(0);
    let d: u32 = s[8..10].parse().unwrap_or(0);
    if y < 1 || !(1..=12).contains(&m) {
        return false;
    }
    let leap = (y % 4 == 0 && y % 100 != 0) || y % 400 == 0;
    let days: u32 = match m {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 => {
            if leap {
                29
            } else {
                28
            }
        }
        _ => 0,
    };
    d >= 1 && d <= days
}

fn parse_int_text(raw: &str) -> Option<i64> {
    let t = raw.trim();
    if t.is_empty() {
        return None;
    }
    let body = t.strip_prefix('-').unwrap_or(t);
    if body.is_empty() || !body.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    if body.len() > 1 && body.starts_with('0') {
        return None;
    }
    t.parse::<i64>().ok()
}

fn contract_content_digest(c: &Value) -> String {
    let mut body = c.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("contract_digest");
    }
    digest_allow_float(&body)
}

fn schema_digest_of(c: &Value) -> String {
    let pk = c.get("primary_key").cloned().unwrap_or_else(|| json!([]));
    digest_allow_float(&json!({
        "schema": "nf-dataset-schema/1",
        "contract_id": c.get("id").cloned().unwrap_or(Value::Null),
        "contract_version": c.get("version").cloned().unwrap_or(Value::Null),
        "columns": c.get("columns").cloned().unwrap_or_else(|| json!([])),
        "primary_key": pk,
    }))
}

pub(crate) fn analyze_contract(def: &Value) -> ContractAnalysis {
    let mut issues: Vec<Value> = Vec::new();
    let mut ca = ContractAnalysis {
        issues: Vec::new(),
        normalized: None,
        id: None,
        version: None,
        contract_digest: None,
        schema_digest: None,
        columns: Vec::new(),
        primary_key: Vec::new(),
    };
    let Some(obj) = def.as_object() else {
        issues.push(issue_at("NF-DS-001", "$", "契约必须是 JSON object"));
        ca.issues = issues;
        return ca;
    };
    let allowed_top = ["schema", "id", "title", "description", "version", "columns", "primary_key", "contract_digest"];
    for k in obj.keys() {
        if !allowed_top.contains(&k.as_str()) {
            issues.push(issue_at("NF-DS-119", format!("$.{k}"), format!("契约顶层未知字段：{k}")));
        }
    }
    if obj.get("schema").and_then(Value::as_str) != Some(CONTRACT_VALUE) {
        issues.push(issue_at("NF-DS-119", "$.schema", format!("schema 必须是 {CONTRACT_VALUE}")));
    }
    let id = obj.get("id").and_then(Value::as_str).unwrap_or("");
    if !valid_contract_id(id) {
        issues.push(issue_at("NF-DS-004", "$.id", format!("契约 id 非法：{id:?}（须 ^[a-z][a-z0-9_-]{{1,63}}$）")));
    } else {
        ca.id = Some(id.to_string());
    }
    match obj.get("title").and_then(Value::as_str) {
        Some(t) if !t.trim().is_empty() && t.chars().count() <= 200 => {}
        _ => issues.push(issue_at("NF-DS-119", "$.title", "title 必须是非空字符串（≤200 字符）")),
    }
    if let Some(d) = obj.get("description") {
        if !d.is_string() {
            issues.push(issue_at("NF-DS-119", "$.description", "description 必须是字符串"));
        }
    }
    let version = obj.get("version").and_then(Value::as_str).unwrap_or("");
    if !valid_semver(version) {
        issues.push(issue_at("NF-DS-119", "$.version", format!("version 必须是 semver（如 1.0.0），实际 {version:?}")));
    } else {
        ca.version = Some(version.to_string());
    }
    let raw_cols = match obj.get("columns").and_then(Value::as_array) {
        Some(a) => a.clone(),
        None => {
            issues.push(issue_at("NF-DS-119", "$.columns", "columns 必须是数组（至少 1 列）"));
            Vec::new()
        }
    };
    if raw_cols.is_empty() {
        issues.push(issue_at("NF-DS-119", "$.columns", "columns 不能为空（至少声明 1 列）"));
    }
    if raw_cols.len() > MAX_COLUMNS {
        issues.push(issue_at("NF-DS-014", "$.columns", format!("列数 {} 超过上限 {MAX_COLUMNS}", raw_cols.len())));
    }
    let allowed_col = [
        "name", "type", "required", "description", "enum", "minimum", "maximum", "min_length",
        "max_length", "pattern", "unique", "quantity",
    ];
    let mut seen_names: BTreeSet<String> = BTreeSet::new();
    let mut normalized_cols: Vec<Value> = Vec::new();
    for (i, rc) in raw_cols.iter().enumerate() {
        let base = format!("$.columns[{i}]");
        let Some(co) = rc.as_object() else {
            issues.push(issue_at("NF-DS-119", &base, "列定义必须是 JSON object"));
            continue;
        };
        for k in co.keys() {
            if !allowed_col.contains(&k.as_str()) {
                issues.push(issue_at("NF-DS-119", format!("{base}.{k}"), format!("列定义未知字段：{k}")));
            }
        }
        let name = co.get("name").and_then(Value::as_str).unwrap_or("");
        if !valid_column_name(name) {
            issues.push(issue_at("NF-DS-119", format!("{base}.name"), format!("列 name 非法：{name:?}（非空、无首尾空白、≤128）")));
        } else if !seen_names.insert(name.to_string()) {
            issues.push(issue_col("NF-DS-119", format!("{base}.name"), name, None, None, format!("列名重复：{name:?}")));
        }
        let ty = co.get("type").and_then(Value::as_str).unwrap_or("");
        let ty_ok = COLUMN_TYPES.contains(&ty);
        if !ty_ok {
            issues.push(issue_at("NF-DS-119", format!("{base}.type"), format!("列 type 不支持：{ty:?}（支持 string/integer/number/boolean/date/enum）")));
        }
        let mut required = false;
        match co.get("required") {
            None => {}
            Some(Value::Bool(b)) => required = *b,
            Some(_) => issues.push(issue_at("NF-DS-119", format!("{base}.required"), "required 必须是 boolean")),
        }
        if let Some(d) = co.get("description") {
            if !d.is_string() {
                issues.push(issue_at("NF-DS-119", format!("{base}.description"), "description 必须是字符串"));
            }
        }
        let mut enum_values: Option<Vec<String>> = None;
        match co.get("enum") {
            None => {
                if ty == "enum" {
                    issues.push(issue_at("NF-DS-119", format!("{base}.enum"), "type=enum 的列必须提供非空 enum 字符串数组"));
                }
            }
            Some(v) => {
                if ty != "enum" {
                    issues.push(issue_at("NF-DS-119", format!("{base}.enum"), "enum 只能用于 type=enum 的列"));
                }
                match v.as_array() {
                    None => issues.push(issue_at("NF-DS-119", format!("{base}.enum"), "enum 必须是字符串数组")),
                    Some(arr) => {
                        let mut vals: Vec<String> = Vec::new();
                        let mut ok = !arr.is_empty() && arr.len() <= 256;
                        let mut seen_e: BTreeSet<String> = BTreeSet::new();
                        for e in arr {
                            match e.as_str() {
                                Some(s) if !s.is_empty() => {
                                    if !seen_e.insert(s.to_string()) {
                                        ok = false;
                                    }
                                    vals.push(s.to_string());
                                }
                                _ => ok = false,
                            }
                        }
                        if !ok {
                            issues.push(issue_at("NF-DS-119", format!("{base}.enum"), "enum 必须是 1..256 个不重复的非空字符串"));
                        }
                        enum_values = Some(vals);
                    }
                }
            }
        }
        let mut minimum: Option<f64> = None;
        let mut maximum: Option<f64> = None;
        for key in ["minimum", "maximum"] {
            if let Some(v) = co.get(key) {
                if !(ty == "integer" || ty == "number") {
                    issues.push(issue_at("NF-DS-119", format!("{base}.{key}"), format!("{key} 只能用于 integer/number 列")));
                }
                match v.as_f64().filter(|x| x.is_finite()) {
                    Some(n) => {
                        if key == "minimum" {
                            minimum = Some(n);
                        } else {
                            maximum = Some(n);
                        }
                    }
                    None => issues.push(issue_at("NF-DS-119", format!("{base}.{key}"), format!("{key} 必须是有限数字"))),
                }
            }
        }
        if let (Some(lo), Some(hi)) = (minimum, maximum) {
            if lo > hi {
                issues.push(issue_at("NF-DS-119", format!("{base}.minimum"), format!("minimum {lo} 大于 maximum {hi}")));
            }
        }
        let mut min_length: Option<usize> = None;
        let mut max_length: Option<usize> = None;
        for key in ["min_length", "max_length"] {
            if let Some(v) = co.get(key) {
                if ty != "string" {
                    issues.push(issue_at("NF-DS-119", format!("{base}.{key}"), format!("{key} 只能用于 string 列")));
                }
                match v.as_u64() {
                    Some(n) if n <= 1_000_000 => {
                        if key == "min_length" {
                            min_length = Some(n as usize);
                        } else {
                            max_length = Some(n as usize);
                        }
                    }
                    _ => issues.push(issue_at("NF-DS-119", format!("{base}.{key}"), format!("{key} 必须是非负整数"))),
                }
            }
        }
        if let (Some(lo), Some(hi)) = (min_length, max_length) {
            if lo > hi {
                issues.push(issue_at("NF-DS-119", format!("{base}.min_length"), format!("min_length {lo} 大于 max_length {hi}")));
            }
        }
        let mut pattern: Option<String> = None;
        if let Some(v) = co.get("pattern") {
            if ty != "string" {
                issues.push(issue_at("NF-DS-119", format!("{base}.pattern"), "pattern 只能用于 string 列"));
            }
            match v.as_str() {
                Some(p) if !p.is_empty() && p.len() <= 512 => {
                    if let Err(e) = regex_matches(p, "") {
                        issues.push(issue_at("NF-DS-028", format!("{base}.pattern"), format!("pattern 正则非法：{e}")));
                    } else {
                        pattern = Some(p.to_string());
                    }
                }
                _ => issues.push(issue_at("NF-DS-119", format!("{base}.pattern"), "pattern 必须是非空字符串（≤512）")),
            }
        }
        let mut unique = false;
        match co.get("unique") {
            None => {}
            Some(Value::Bool(b)) => unique = *b,
            Some(_) => issues.push(issue_at("NF-DS-119", format!("{base}.unique"), "unique 必须是 boolean")),
        }
        // V6-27：number/integer 列可声明 quantity（UCUM unit + decimals + rounding/locale）；逐格按同一 nf-quantity/1 规则校验。
        let mut quantity: Option<Value> = None;
        if let Some(qv) = co.get("quantity") {
            if ty != "number" && ty != "integer" {
                issues.push(issue_at("NF-DS-119", format!("{base}.quantity"), "quantity 只允许用于 number/integer 列"));
            } else {
                match qv.as_object() {
                    None => issues.push(issue_at("NF-DS-119", format!("{base}.quantity"), "quantity 必须是 object {unit,decimals,rounding?,locale?}")),
                    Some(qm) => {
                        for k in qm.keys() {
                            if !["unit", "decimals", "rounding", "locale"].contains(&k.as_str()) {
                                issues.push(issue_at("NF-DS-119", format!("{base}.quantity.{k}"), format!("quantity 含未知属性 {k}")));
                            }
                        }
                        let rounding = qm.get("rounding").and_then(Value::as_str).unwrap_or("half_up");
                        let locale = qm.get("locale").and_then(Value::as_str).unwrap_or("en-US");
                        let unit = qm.get("unit").cloned().unwrap_or(Value::Null);
                        let decimals = qm.get("decimals").cloned().unwrap_or(Value::Null);
                        let probe = json!({"decimals": decimals, "rounding": rounding, "scale": "decimal"});
                        match crate::quantity::build_quantity(&json!("1"), &unit, Some(&probe), &json!(locale), None) {
                            Ok(_) => {
                                quantity = Some(json!({"unit": unit, "decimals": decimals, "rounding": rounding, "locale": locale}));
                            }
                            Err(e) => issues.push(issue_at("NF-DS-119", format!("{base}.quantity"), format!("quantity 配置不合法（{}）：{}", e.code, e.message))),
                        }
                    }
                }
            }
        }
        if valid_column_name(name) && ty_ok {
            ca.columns.push(ColumnDef {
                name: name.to_string(),
                ty: ty.to_string(),
                required,
                enum_values,
                minimum,
                maximum,
                min_length,
                max_length,
                pattern,
                unique,
                quantity: quantity.clone(),
            });
            let mut ncol = Map::new();
            ncol.insert("name".into(), json!(name));
            ncol.insert("type".into(), json!(ty));
            ncol.insert("required".into(), json!(required));
            if let Some(d) = co.get("description") {
                ncol.insert("description".into(), d.clone());
            }
            for key in ["enum", "minimum", "maximum", "min_length", "max_length", "pattern"] {
                if let Some(v) = co.get(key) {
                    ncol.insert(key.into(), v.clone());
                }
            }
            if unique {
                ncol.insert("unique".into(), json!(true));
            }
            if let Some(q) = &quantity {
                ncol.insert("quantity".into(), q.clone());
            }
            normalized_cols.push(Value::Object(ncol));
        }
    }
    let mut primary_key: Vec<String> = Vec::new();
    if let Some(pk) = obj.get("primary_key") {
        match pk.as_array() {
            None => issues.push(issue_at("NF-DS-119", "$.primary_key", "primary_key 必须是列名数组")),
            Some(arr) => {
                if arr.len() > 8 {
                    issues.push(issue_at("NF-DS-119", "$.primary_key", "primary_key 最多 8 列"));
                }
                let mut seen_pk: BTreeSet<String> = BTreeSet::new();
                for (i, p) in arr.iter().enumerate() {
                    match p.as_str() {
                        Some(s) if seen_names.contains(s) => {
                            if !seen_pk.insert(s.to_string()) {
                                issues.push(issue_at("NF-DS-119", format!("$.primary_key[{i}]"), format!("primary_key 重复引用列 {s:?}")));
                            } else {
                                primary_key.push(s.to_string());
                            }
                        }
                        Some(s) => issues.push(issue_at("NF-DS-119", format!("$.primary_key[{i}]"), format!("primary_key 引用了不存在的列 {s:?}"))),
                        None => issues.push(issue_at("NF-DS-119", format!("$.primary_key[{i}]"), "primary_key 元素必须是列名字符串")),
                    }
                }
            }
        }
    }
    ca.primary_key = primary_key.clone();

    let mut normalized = Map::new();
    normalized.insert("schema".into(), json!(CONTRACT_VALUE));
    normalized.insert("id".into(), json!(id));
    normalized.insert("title".into(), obj.get("title").cloned().unwrap_or(Value::Null));
    if let Some(d) = obj.get("description") {
        normalized.insert("description".into(), d.clone());
    }
    normalized.insert("version".into(), json!(version));
    normalized.insert("columns".into(), Value::Array(normalized_cols));
    if !primary_key.is_empty() {
        normalized.insert("primary_key".into(), json!(primary_key));
    }
    let body = Value::Object(normalized.clone());
    let computed = contract_content_digest(&body);
    if let Some(given) = obj.get("contract_digest") {
        match given.as_str() {
            Some(s) if is_hex64(s) && s == computed => {}
            Some(s) => issues.push(issue_at("NF-DS-005", "$.contract_digest", format!("contract_digest 不符：给定 {s}，复算 {computed}"))),
            None => issues.push(issue_at("NF-DS-005", "$.contract_digest", "contract_digest 必须是 64 位小写 hex")),
        }
    }
    normalized.insert("contract_digest".into(), json!(computed));
    let final_contract = Value::Object(normalized);
    let sdig = schema_digest_of(&final_contract);
    if issues.is_empty() {
        ca.contract_digest = Some(computed.clone());
        ca.schema_digest = Some(sdig);
        ca.normalized = Some(final_contract);
    }
    ca.issues = issues;
    ca
}

fn contract_check_value(def: &Value) -> Value {
    let an = analyze_contract(def);
    let mut out = json!({
        "schema": CONTRACT_CHECK_VALUE,
        "valid": an.issues.is_empty(),
        "contract_id": an.id,
        "contract_version": an.version,
        "contract_digest": an.contract_digest,
        "schema_digest": an.schema_digest,
        "column_count": an.columns.len(),
        "normalized": an.normalized,
        "issues": an.issues,
    });
    if !out["valid"].as_bool().unwrap_or(false) {
        out["normalized"] = Value::Null;
    }
    out
}

fn load_contract_raw(root: &Path, id: &str, version: Option<&str>) -> Option<(Value, String)> {
    let dir = root.join(CONTRACT_DIR).join(id);
    let path = match version {
        Some(v) => dir.join(format!("{v}.json")),
        None => {
            let mut best: Option<(String, PathBuf)> = None;
            for p in sorted_json_files(&dir) {
                let stem = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
                if !valid_semver(&stem) {
                    continue;
                }
                if best.as_ref().map(|(v, _)| semver_key(&stem) > semver_key(v)).unwrap_or(true) {
                    best = Some((stem, p.clone()));
                }
            }
            match best {
                Some((_, p)) => p,
                None => return None,
            }
        }
    };
    let doc = read_json_file(&path)?;
    Some((doc, abs_rel(root, &path)))
}

pub(crate) struct LoadedContract {
    pub(crate) contract: Value,
    path: String,
    pub(crate) contract_digest: String,
    pub(crate) schema_digest: String,
}

pub(crate) fn load_contract_checked(root: &Path, id: &str, version: Option<&str>) -> Result<LoadedContract, CoreError> {
    let (raw, path) = load_contract_raw(root, id, version).ok_or_else(|| {
        fail("NF-DS-006", format!("契约不存在：{id}{}（先 nf dataset contract list/save）", version.map(|v| format!("@{v}")).unwrap_or_default()))
    })?;
    let an = analyze_contract(&raw);
    if let Some(first) = an.issues.first() {
        return Err(err_from_issue(first));
    }
    let normalized = an.normalized.unwrap();
    let stored = normalized.get("contract_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let body = contract_content_digest(&raw);
    if body != stored {
        return Err(fail("NF-DS-005", format!("落盘契约 {path} 的 contract_digest 复算不符（stored {stored} computed {body}）")));
    }
    let sdig = schema_digest_of(&normalized);
    Ok(LoadedContract {
        contract: normalized,
        path,
        contract_digest: body,
        schema_digest: sdig,
    })
}

// ============================================================ CSV parser (no external crate)

#[derive(Clone, Debug)]
struct CsvRecord {
    fields: Vec<String>,
    line: usize,
}

fn parse_csv_records(text: &str) -> (Vec<CsvRecord>, Vec<Value>) {
    let mut issues: Vec<Value> = Vec::new();
    let body = text.strip_prefix('\u{feff}').unwrap_or(text);
    let mut chars = body.chars().peekable();
    let mut records: Vec<CsvRecord> = Vec::new();
    let mut fields: Vec<String> = Vec::new();
    let mut field = String::new();
    let mut in_quotes = false;
    let mut field_quoted = false;
    let mut just_closed = false;
    let mut saw_any = false;
    let mut line: usize = 1;
    let mut record_line: usize = 1;
    let mut quote_err_line: Option<usize> = None;
    while let Some(c) = chars.next() {
        if in_quotes {
            if c == '"' {
                if chars.peek() == Some(&'"') {
                    chars.next();
                    field.push('"');
                } else {
                    in_quotes = false;
                    just_closed = true;
                }
            } else {
                if c == '\n' {
                    line += 1;
                }
                field.push(c);
            }
            continue;
        }
        if just_closed && c != ',' && c != '\r' && c != '\n' {
            quote_err_line = Some(line);
        }
        match c {
            '"' => {
                if field.is_empty() && !field_quoted && !just_closed {
                    in_quotes = true;
                    field_quoted = true;
                    saw_any = true;
                } else {
                    quote_err_line = Some(line);
                    field.push('"');
                }
            }
            ',' => {
                fields.push(std::mem::take(&mut field));
                field_quoted = false;
                just_closed = false;
                saw_any = true;
            }
            '\r' | '\n' => {
                if c == '\r' && chars.peek() == Some(&'\n') {
                    chars.next();
                }
                fields.push(std::mem::take(&mut field));
                let blank = fields.len() == 1 && fields[0].is_empty() && !saw_any;
                if !blank {
                    records.push(CsvRecord { fields: std::mem::take(&mut fields), line: record_line });
                } else {
                    fields.clear();
                }
                line += 1;
                record_line = line;
                field_quoted = false;
                just_closed = false;
                saw_any = false;
            }
            other => {
                field.push(other);
                saw_any = true;
            }
        }
    }
    if in_quotes {
        issues.push(issue_full(
            "NF-DS-112", "$.csv", None, None, Some(record_line),
            format!("CSV 引号未闭合（记录起始行 {record_line}）"),
        ));
    } else if !fields.is_empty() || !field.is_empty() || saw_any {
        fields.push(std::mem::take(&mut field));
        records.push(CsvRecord { fields: std::mem::take(&mut fields), line: record_line });
    }
    if let Some(l) = quote_err_line {
        issues.push(issue_full(
            "NF-DS-112", "$.csv", None, None, Some(l),
            format!("CSV 第 {l} 行引号位置非法（含逗号/引号/换行的字段用双引号包裹，内部引号写两个双引号）"),
        ));
    }
    (records, issues)
}

// ============================================================ data validation

pub(crate) struct DataCheck {
    pub(crate) valid: bool,
    validated: bool,
    pub(crate) format: String,
    pub(crate) source_digest: String,
    pub(crate) source_name: String,
    pub(crate) source_bytes: usize,
    pub(crate) issues: Vec<Value>,
    pub(crate) warnings: Vec<Value>,
    pub(crate) issue_count: usize,
    pub(crate) formula_risk_count: usize,
    pub(crate) issues_truncated: bool,
    pub(crate) columns: Vec<String>,
    pub(crate) row_count: usize,
    pub(crate) rows: Vec<Value>,
    pub(crate) row_digests: Vec<String>,
}

/// V6-28：source column → target contract field 的显式映射计划（由 input_mapping 构造；绝不按位置猜）。
#[derive(Clone, Debug, Default)]
pub(crate) struct MappingPlan {
    pub(crate) source_for_target: BTreeMap<String, String>,
    pub(crate) extra_columns: String,
}

fn finalize_check(mut d: DataCheck, mut issues: Vec<Value>, warnings: Vec<Value>) -> DataCheck {
    d.issue_count = issues.len();
    if issues.len() > MAX_ISSUES {
        issues.truncate(MAX_ISSUES);
        d.issues_truncated = true;
    }
    d.issues = issues;
    d.warnings = warnings;
    d.valid = d.validated && d.issues.is_empty() && !d.issues_truncated;
    d
}

fn describe_value(v: &Value) -> String {
    match v {
        Value::Null => "null".to_string(),
        Value::String(s) => format!("string {s:?}"),
        Value::Bool(b) => format!("boolean {b}"),
        Value::Number(n) => format!("number {n}"),
        Value::Array(_) => "array".to_string(),
        Value::Object(_) => "object".to_string(),
    }
}

fn parse_csv_cell(cd: &ColumnDef, raw: &str) -> Result<Value, String> {
    if raw.is_empty() {
        return Ok(Value::Null);
    }
    match cd.ty.as_str() {
        "string" => Ok(Value::String(raw.to_string())),
        "enum" => Ok(Value::String(raw.trim().to_string())),
        "integer" => match parse_int_text(raw) {
            Some(i) => Ok(json!(i)),
            None => Err(format!("string {raw:?}")),
        },
        "number" => {
            if let Some(i) = parse_int_text(raw) {
                return Ok(json!(i));
            }
            let t = raw.trim();
            match t.parse::<f64>() {
                Ok(f) if f.is_finite() => match Number::from_f64(f) {
                    Some(n) => Ok(Value::Number(n)),
                    None => Err(format!("string {raw:?}")),
                },
                _ => Err(format!("string {raw:?}")),
            }
        }
        "boolean" => match raw.trim() {
            "true" => Ok(json!(true)),
            "false" => Ok(json!(false)),
            _ => Err(format!("string {raw:?}")),
        },
        "date" => {
            let t = raw.trim();
            if valid_date(t) {
                Ok(json!(t))
            } else {
                Err(format!("string {raw:?}"))
            }
        }
        _ => Err(format!("string {raw:?}")),
    }
}

fn parse_json_cell(cd: &ColumnDef, v: &Value) -> Result<Value, String> {
    match v {
        Value::Null => return Ok(Value::Null),
        Value::String(s) if s.is_empty() => return Ok(Value::Null),
        _ => {}
    }
    match cd.ty.as_str() {
        "string" | "enum" => match v.as_str() {
            Some(s) => Ok(Value::String(s.to_string())),
            None => Err(describe_value(v)),
        },
        "integer" => {
            if let Some(i) = v.as_i64() {
                Ok(json!(i))
            } else if let Some(u) = v.as_u64() {
                if u <= i64::MAX as u64 {
                    Ok(json!(u as i64))
                } else {
                    Err(describe_value(v))
                }
            } else {
                Err(describe_value(v))
            }
        }
        "number" => {
            if v.is_number() {
                match v.as_f64() {
                    Some(f) if f.is_finite() => Ok(v.clone()),
                    _ => Err(describe_value(v)),
                }
            } else {
                Err(describe_value(v))
            }
        }
        "boolean" => match v.as_bool() {
            Some(b) => Ok(json!(b)),
            None => Err(describe_value(v)),
        },
        "date" => match v.as_str() {
            Some(s) if valid_date(s) => Ok(json!(s)),
            Some(s) => Err(format!("string {s:?}（须 YYYY-MM-DD 且为真实日期）")),
            None => Err(describe_value(v)),
        },
        _ => Err(describe_value(v)),
    }
}

fn cell_issues(
    cd: &ColumnDef,
    value: &Value,
    path: &str,
    row_no: usize,
    line: Option<usize>,
) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    if value.is_null() {
        if cd.required {
            out.push(issue_full(
                "NF-DS-104", path, Some(&cd.name), Some(row_no), line,
                format!("必填列 {} 为空/缺失", cd.name),
            ));
        }
        return out;
    }
    match cd.ty.as_str() {
        "enum" => {
            let s = value.as_str().unwrap_or("");
            let ok = cd.enum_values.as_ref().map(|vals| vals.iter().any(|x| x == s)).unwrap_or(false);
            if !ok {
                let allowed = cd.enum_values.as_ref().map(|v| v.join(",")).unwrap_or_default();
                out.push(issue_full(
                    "NF-DS-106", path, Some(&cd.name), Some(row_no), line,
                    format!("列 {} 取值 {:?} 不在 enum [{}] 内", cd.name, s, allowed),
                ));
            }
        }
        "integer" | "number" => {
            if let Some(f) = value.as_f64() {
                if let Some(lo) = cd.minimum {
                    if f < lo {
                        out.push(issue_full(
                            "NF-DS-107", path, Some(&cd.name), Some(row_no), line,
                            format!("列 {} 值 {f} 小于 minimum {lo}", cd.name),
                        ));
                    }
                }
                if let Some(hi) = cd.maximum {
                    if f > hi {
                        out.push(issue_full(
                            "NF-DS-107", path, Some(&cd.name), Some(row_no), line,
                            format!("列 {} 值 {f} 大于 maximum {hi}", cd.name),
                        ));
                    }
                }
                if let Some(q) = &cd.quantity {
                    let raw = value.as_number().map(|n| n.to_string()).unwrap_or_default();
                    let prec = json!({"decimals": q["decimals"], "rounding": q["rounding"], "scale": "decimal"});
                    let mut bad = raw.contains('e') || raw.contains('E');
                    if !bad {
                        match crate::quantity::build_quantity(&Value::String(raw.clone()), &q["unit"], Some(&prec), &q["locale"], None) {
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
                                    bad = true;
                                }
                            }
                            Err(_) => bad = true,
                        }
                    }
                    if bad {
                        out.push(issue_full(
                            "NF-DS-107", path, Some(&cd.name), Some(row_no), line,
                            format!("列 {} 值 {} 不满足 quantity 声明 unit={} decimals={}（拒绝静默舍入；修复：按精度提供值或调整列 quantity）", cd.name, raw, q["unit"], q["decimals"]),
                        ));
                    }
                }
            }
        }
        "string" => {
            let s = value.as_str().unwrap_or("");
            let chars = s.chars().count();
            if let Some(lo) = cd.min_length {
                if chars < lo {
                    out.push(issue_full(
                        "NF-DS-108", path, Some(&cd.name), Some(row_no), line,
                        format!("列 {} 字符串长度 {chars} 小于 min_length {lo}", cd.name),
                    ));
                }
            }
            if let Some(hi) = cd.max_length {
                if chars > hi {
                    out.push(issue_full(
                        "NF-DS-108", path, Some(&cd.name), Some(row_no), line,
                        format!("列 {} 字符串长度 {chars} 大于 max_length {hi}", cd.name),
                    ));
                }
            }
            if let Some(p) = &cd.pattern {
                match regex_matches(p, s) {
                    Ok(true) => {}
                    _ => out.push(issue_full(
                        "NF-DS-109", path, Some(&cd.name), Some(row_no), line,
                        format!("列 {} 值 {:?} 不匹配 pattern {:?}", cd.name, s, p),
                    )),
                }
            }
        }
        _ => {}
    }
    out
}

fn post_row_checks(
    cols: &[ColumnDef],
    pk: &[String],
    rows: &[Value],
    lines: &[Option<usize>],
    issues: &mut Vec<Value>,
) -> bool {
    let mut ok = true;
    for cd in cols {
        if !cd.unique {
            continue;
        }
        let mut seen: BTreeMap<String, usize> = BTreeMap::new();
        for (i, row) in rows.iter().enumerate() {
            let v = row.get(&cd.name).cloned().unwrap_or(Value::Null);
            if v.is_null() {
                continue;
            }
            let key = digest_allow_float(&v);
            if let Some(first) = seen.get(&key) {
                ok = false;
                issues.push(issue_full(
                    "NF-DS-110", format!("rows[{i}].{}", cd.name), Some(&cd.name), Some(i + 1),
                    lines.get(i).cloned().flatten(),
                    format!("unique 列 {} 出现重复值（首次在第 {} 行）：{}", cd.name, first + 1, value_text(&v)),
                ));
            } else {
                seen.insert(key, i);
            }
        }
    }
    if !pk.is_empty() {
        let mut seen_pk: BTreeMap<String, usize> = BTreeMap::new();
        for (i, row) in rows.iter().enumerate() {
            let mut tup: Vec<Value> = Vec::new();
            let mut missing = false;
            for p in pk {
                let v = row.get(p).cloned().unwrap_or(Value::Null);
                if v.is_null() {
                    missing = true;
                }
                tup.push(v);
            }
            if missing {
                ok = false;
                issues.push(issue_full(
                    "NF-DS-111", format!("rows[{i}]"), None, Some(i + 1),
                    lines.get(i).cloned().flatten(),
                    format!("主键 ({}) 在第 {} 行有空值", pk.join(","), i + 1),
                ));
                continue;
            }
            let key = digest_allow_float(&json!(tup));
            if let Some(first) = seen_pk.get(&key) {
                ok = false;
                issues.push(issue_full(
                    "NF-DS-111", format!("rows[{i}]"), Some(&pk[0]), Some(i + 1),
                    lines.get(i).cloned().flatten(),
                    format!("主键 ({}) 重复：第 {} 行与第 {} 行", pk.join(","), first + 1, i + 1),
                ));
            } else {
                seen_pk.insert(key, i);
            }
        }
    }
    ok
}

fn formula_warn(
    warnings: &mut Vec<Value>,
    formula_count: &mut usize,
    cd: &ColumnDef,
    raw: &str,
    path: &str,
    row_no: usize,
    line: usize,
) {
    let t = raw.trim_start();
    let minus_text = t.starts_with('-') && t.parse::<f64>().is_err();
    let formulaish = t.starts_with('=') || t.starts_with('+') || t.starts_with('@')
        || t.starts_with('\t') || minus_text;
    if !formulaish {
        return;
    }
    *formula_count += 1;
    if warnings.len() < 50 {
        let mut v = issue_full(
            "NF-DS-121", path, Some(&cd.name), Some(row_no), Some(line),
            "公式风险告警：单元格以 =/+/-/@ 开头，仅按文本处理、不执行",
        );
        v["severity"] = json!("warn");
        warnings.push(v);
    }
}

fn validate_data_inner(
    cols: &[ColumnDef],
    pk: &[String],
    format: &str,
    text: &str,
    source_name: &str,
    mapping: Option<&MappingPlan>,
) -> DataCheck {
    let col_names: Vec<String> = cols.iter().map(|c| c.name.clone()).collect();
    let d = DataCheck {
        valid: false,
        validated: false,
        format: format.to_string(),
        source_digest: sha256_hex(text.as_bytes()),
        source_name: source_name.to_string(),
        source_bytes: text.len(),
        issues: Vec::new(),
        warnings: Vec::new(),
        issue_count: 0,
        formula_risk_count: 0,
        issues_truncated: false,
        columns: Vec::new(),
        row_count: 0,
        rows: Vec::new(),
        row_digests: Vec::new(),
    };
    let mut issues: Vec<Value> = Vec::new();
    let mut warnings: Vec<Value> = Vec::new();
    let mut d = d;
    if text.len() > MAX_SOURCE_BYTES {
        issues.push(issue_at(
            "NF-DS-014", "$", format!("源数据 {} 字节超过上限 {MAX_SOURCE_BYTES}（32MiB）", text.len()),
        ));
        return finalize_check(d, issues, warnings);
    }
    if format == "csv" {
        let (records, syntax) = parse_csv_records(text);
        if !syntax.is_empty() {
            issues.extend(syntax);
            return finalize_check(d, issues, warnings);
        }
        if records.is_empty() {
            issues.push(issue_at("NF-DS-112", "$.csv", "CSV 为空：首行必须是表头"));
            return finalize_check(d, issues, warnings);
        }
        let header: Vec<String> = records[0].fields.iter().map(|s| s.trim().to_string()).collect();
        d.columns = header.clone();
        let mut header_ok = true;
        let mut seen_h: BTreeMap<String, usize> = BTreeMap::new();
        for (i, h) in header.iter().enumerate() {
            if h.is_empty() {
                issues.push(issue_full(
                    "NF-DS-112", format!("columns[{i}]"), None, None, Some(records[0].line),
                    format!("CSV 表头第 {} 列为空", i + 1),
                ));
                header_ok = false;
            } else if seen_h.insert(h.clone(), i).is_some() {
                issues.push(issue_full(
                    "NF-DS-103", format!("columns[{i}]"), Some(h), None, Some(records[0].line),
                    format!("重复列名：{h:?}"),
                ));
                header_ok = false;
            }
        }
        let mut pos: Vec<Option<usize>> = Vec::new();
        if let Some(mp) = mapping {
            // V6-28：显式 source→target；缺 source/未知 source/未映射 required 都带 column/path/fix/suggestion。
            let mapped_sources: Vec<&str> = mp.source_for_target.values().map(|s| s.as_str()).collect();
            for cd in cols {
                if let Some(src) = mp.source_for_target.get(&cd.name) {
                    match header.iter().position(|h| h == src) {
                        Some(pi) => pos.push(Some(pi)),
                        None => {
                            let mut it = issue_full(
                                "NF-MAP-110", format!("$.columns.{src}"), Some(src), None, Some(records[0].line),
                                format!("缺少映射要求的源列 {src:?}（目标列 {}）；源表头为 {header:?}", cd.name),
                            );
                            it["source_column"] = json!(src);
                            it["target_column"] = json!(cd.name);
                            it["suggestion"] = json!(suggest_source(src, &header));
                            issues.push(it);
                            header_ok = false;
                            pos.push(None);
                        }
                    }
                } else if cd.required {
                    let mut it = issue_full(
                        "NF-MAP-106", format!("$.columns.{}", cd.name), None, None, None,
                        format!("必填目标列 {} 未在映射中指定 source（不按位置猜测）", cd.name),
                    );
                    it["target_column"] = json!(cd.name);
                    it["suggestion"] = json!(format!("在 preset.columns 增加 {{source: <源列名>, target: \"{}\"}}", cd.name));
                    issues.push(it);
                    header_ok = false;
                    pos.push(None);
                } else {
                    pos.push(None); // 未映射的 optional target：该键不写入 canonical 行
                }
            }
            for (i, h) in header.iter().enumerate() {
                if !h.is_empty() && !mapped_sources.iter().any(|s| s == h) && mp.extra_columns == "error" {
                    let mut it = issue_full(
                        "NF-MAP-111", format!("$.columns[{i}]"), Some(h), None, Some(records[0].line),
                        format!("未知源列 {h:?}（映射未声明；extra_columns=error 不静默忽略）"),
                    );
                    it["source_column"] = json!(h);
                    it["suggestion"] = json!(format!("若应导入：在 preset.columns 增加 {{source: \"{h}\", target: <契约字段>}}；若应忽略：以 extra_columns=ignore 存新版本"));
                    issues.push(it);
                    header_ok = false;
                }
            }
        } else {
            for cn in &col_names {
                if !header.contains(cn) {
                    issues.push(issue_full(
                        "NF-DS-101", format!("columns.{cn}"), Some(cn), None, None,
                        format!("缺少契约要求的列 {cn:?}"),
                    ));
                    header_ok = false;
                }
            }
            for (i, h) in header.iter().enumerate() {
                if !h.is_empty() && !col_names.contains(h) {
                    issues.push(issue_full(
                        "NF-DS-102", format!("columns.{h}"), Some(h), None, Some(records[0].line),
                        format!("未知列 {h:?}（契约未声明；不静默忽略/丢弃）"),
                    ));
                    let _ = i;
                    header_ok = false;
                }
            }
            for cn in &col_names {
                pos.push(header.iter().position(|h| h == cn));
            }
        }
        if !header_ok {
            return finalize_check(d, issues, warnings);
        }
        let data_records = &records[1..];
        if data_records.len() > MAX_ROWS {
            issues.push(issue_at("NF-DS-014", "$.rows", format!("行数 {} 超过上限 {MAX_ROWS}", data_records.len())));
            return finalize_check(d, issues, warnings);
        }
        if data_records.is_empty() {
            issues.push(issue_at("NF-DS-026", "$.rows", "CSV 没有数据行（0 行）"));
            return finalize_check(d, issues, warnings);
        }
        let mut rows: Vec<Value> = Vec::new();
        let mut lines: Vec<Option<usize>> = Vec::new();
        let mut all_ok = true;
        let mut formula_count = 0usize;
        for (i, rec) in data_records.iter().enumerate() {
            let row_no = i + 1;
            lines.push(Some(rec.line));
            if rec.fields.len() != header.len() {
                issues.push(issue_full(
                    "NF-DS-112", format!("rows[{i}]"), None, Some(row_no), Some(rec.line),
                    format!("CSV 列数不齐：表头 {} 列，本行 {} 列", header.len(), rec.fields.len()),
                ));
                all_ok = false;
                rows.push(json!({}));
                continue;
            }
            let mut row = Map::new();
            for (ci, cd) in cols.iter().enumerate() {
                let Some(pi) = pos[ci] else {
                    row.insert(cd.name.clone(), Value::Null);
                    continue;
                };
                let raw = &rec.fields[pi];
                let path = format!("rows[{i}].{}", cd.name);
                let parsed = match parse_csv_cell(cd, raw) {
                    Ok(v) => v,
                    Err(actual) => {
                        issues.push(issue_full(
                            "NF-DS-105", &path, Some(&cd.name), Some(row_no), Some(rec.line),
                            format!("类型不符（不做隐式转换）：列 {} 期望 {}，实际 {}", cd.name, cd.ty, actual),
                        ));
                        all_ok = false;
                        continue;
                    }
                };
                formula_warn(&mut warnings, &mut formula_count, cd, raw, &path, row_no, rec.line);
                let ciis = cell_issues(cd, &parsed, &path, row_no, Some(rec.line));
                if !ciis.is_empty() {
                    all_ok = false;
                    issues.extend(ciis);
                }
                row.insert(cd.name.clone(), parsed);
            }
            rows.push(Value::Object(row));
        }
        d.formula_risk_count = formula_count;
        if !post_row_checks(cols, pk, &rows, &lines, &mut issues) {
            all_ok = false;
        }
        d.row_count = rows.len();
        d.columns = col_names.clone();
        if all_ok && issues.is_empty() {
            d.rows = rows;
            d.row_digests = d.rows.iter().map(|r| row_digest_of(&col_names, r)).collect();
            d.validated = true;
        }
        return finalize_check(d, issues, warnings);
    }

    // ---- JSON
    let parsed: Value = match serde_json::from_str::<Value>(text) {
        Ok(v) => v,
        Err(e) => {
            issues.push(issue_at("NF-DS-113", "$", format!("JSON 解析失败：{e}")));
            return finalize_check(d, issues, warnings);
        }
    };
    let (mut raw_rows, mut explicit_cols): (Vec<Value>, Option<Vec<String>>) = match &parsed {
        Value::Array(a) => (a.clone(), None),
        Value::Object(o) => {
            for k in o.keys() {
                if k != "columns" && k != "rows" {
                    issues.push(issue_at(
                        "NF-DS-102", format!("$.{k}"),
                        format!("JSON 顶层未知字段 {k}（只支持 columns/rows）"),
                    ));
                }
            }
            let Some(rows) = o.get("rows").and_then(Value::as_array) else {
                issues.push(issue_at("NF-DS-113", "$.rows", "JSON object 形式需要 rows 数组（array<object>）"));
                return finalize_check(d, issues, warnings);
            };
            let cols_opt = match o.get("columns") {
                None => None,
                Some(Value::Array(cs)) => {
                    let mut out: Vec<String> = Vec::new();
                    let mut bad = false;
                    for (i, c) in cs.iter().enumerate() {
                        match c.as_str() {
                            Some(s) => out.push(s.to_string()),
                            None => {
                                issues.push(issue_at("NF-DS-113", format!("$.columns[{i}]"), "columns 元素必须是字符串"));
                                bad = true;
                            }
                        }
                    }
                    if bad { None } else { Some(out) }
                }
                Some(_) => {
                    issues.push(issue_at("NF-DS-113", "$.columns", "columns 必须是列名字符串数组"));
                    None
                }
            };
            (rows.clone(), cols_opt)
        }
        _ => {
            issues.push(issue_at("NF-DS-113", "$", "JSON 须为 array<object> 或 {columns?,rows:[object]}"));
            return finalize_check(d, issues, warnings);
        }
    };
    if let Some(mp) = mapping {
        // V6-28：JSON 源 key → target 字段（显式映射；未知 key 按 extra_columns 处理）。
        let sources: Vec<&str> = mp.source_for_target.values().map(|s| s.as_str()).collect();
        let mut observed_keys: BTreeSet<String> = BTreeSet::new();
        for r in raw_rows.iter() {
            if let Some(ro) = r.as_object() {
                for k in ro.keys() { observed_keys.insert(k.clone()); }
            }
        }
        let observed_list: Vec<String> = observed_keys.iter().cloned().collect();
        for (target, source) in &mp.source_for_target {
            if !observed_keys.contains(source) {
                let mut it = issue_full(
                    "NF-MAP-110", format!("$.columns.{source}"), Some(source), None, None,
                    format!("缺少映射要求的源字段 {source:?}（目标列 {target}）；源键为 {observed_list:?}"),
                );
                it["source_column"] = json!(source);
                it["target_column"] = json!(target);
                it["suggestion"] = json!(suggest_source(source, &observed_list));
                issues.push(it);
            }
        }
        let mut converted: Vec<Value> = Vec::new();
        for (i, r) in raw_rows.iter().enumerate() {
            let Some(ro) = r.as_object() else { converted.push(r.clone()); continue; };
            for k in ro.keys() {
                if !sources.iter().any(|s| s == k) && mp.extra_columns == "error" {
                    let mut it = issue_full(
                        "NF-MAP-111", format!("rows[{i}].{k}"), Some(k), Some(i + 1), None,
                        format!("未知源字段 {k:?}（映射未声明；extra_columns=error 不静默忽略）"),
                    );
                    it["source_column"] = json!(k);
                    it["suggestion"] = json!(format!("若应导入：在 preset.columns 增加 {{source: \"{k}\", target: <契约字段>}}；若应忽略：以 extra_columns=ignore 存新版本"));
                    issues.push(it);
                }
            }
            let mut out = Map::new();
            for (target, source) in &mp.source_for_target {
                if let Some(v) = ro.get(source) {
                    out.insert(target.clone(), v.clone());
                }
            }
            converted.push(Value::Object(out));
        }
        raw_rows = converted;
        explicit_cols = Some(col_names.clone());
    }
    if !issues.is_empty() {
        return finalize_check(d, issues, warnings);
    }
    if raw_rows.len() > MAX_ROWS {
        issues.push(issue_at("NF-DS-014", "$.rows", format!("行数 {} 超过上限 {MAX_ROWS}", raw_rows.len())));
        return finalize_check(d, issues, warnings);
    }
    if raw_rows.is_empty() {
        issues.push(issue_at("NF-DS-026", "$.rows", "JSON rows 为空（0 行）"));
        return finalize_check(d, issues, warnings);
    }
    if let Some(ex) = &explicit_cols {
        d.columns = ex.clone();
        let mut ok = true;
        let mut seen_x: BTreeMap<String, usize> = BTreeMap::new();
        for (i, h) in ex.iter().enumerate() {
            if seen_x.insert(h.clone(), i).is_some() {
                issues.push(issue_col("NF-DS-103", format!("columns[{i}]"), h, None, None, format!("columns 重复列名：{h:?}")));
                ok = false;
            }
            if !col_names.contains(h) {
                issues.push(issue_col("NF-DS-102", format!("columns.{h}"), h, None, None, format!("columns 中未知列 {h:?}（契约未声明）")));
                ok = false;
            }
        }
        for cn in &col_names {
            if !ex.contains(cn) {
                issues.push(issue_full("NF-DS-101", format!("columns.{cn}"), Some(cn), None, None, format!("columns 缺少契约要求的列 {cn:?}")));
                ok = false;
            }
        }
        if !ok {
            return finalize_check(d, issues, warnings);
        }
    }
    // union of row keys
    let mut observed: BTreeSet<String> = BTreeSet::new();
    for r in &raw_rows {
        if let Some(o) = r.as_object() {
            for k in o.keys() {
                observed.insert(k.clone());
            }
        }
    }
    if explicit_cols.is_none() {
        d.columns = observed.iter().cloned().collect();
        for cd in cols {
            if !observed.contains(&cd.name) && cd.required {
                issues.push(issue_full(
                    "NF-DS-101", format!("columns.{}", cd.name), Some(&cd.name), None, None,
                    format!("JSON 行对象中缺少契约要求的必填列 {:?}", cd.name),
                ));
            }
        }
    }
    let mut rows: Vec<Value> = Vec::new();
    let mut lines: Vec<Option<usize>> = Vec::new();
    let mut all_ok = issues.is_empty();
    for (i, r) in raw_rows.iter().enumerate() {
        let row_no = i + 1;
        lines.push(None);
        let Some(ro) = r.as_object() else {
            issues.push(issue_full("NF-DS-113", format!("rows[{i}]"), None, Some(row_no), None, "JSON 行必须是 object（列名→值）"));
            all_ok = false;
            rows.push(json!({}));
            continue;
        };
        for k in ro.keys() {
            if !col_names.contains(k) {
                issues.push(issue_full(
                    "NF-DS-102", format!("rows[{i}].{k}"), Some(k), Some(row_no), None,
                    format!("未知字段 {k:?}（契约未声明；不静默忽略/丢弃）"),
                ));
                all_ok = false;
            }
        }
        let mut row = Map::new();
        for cd in cols {
            let path = format!("rows[{i}].{}", cd.name);
            let present = ro.get(&cd.name);
            let raw = present.cloned().unwrap_or(Value::Null);
            let parsed = match parse_json_cell(cd, &raw) {
                Ok(v) => v,
                Err(actual) => {
                    issues.push(issue_full(
                        "NF-DS-105", &path, Some(&cd.name), Some(row_no), None,
                        format!("类型不符（不做隐式转换）：列 {} 期望 {}，实际 {}", cd.name, cd.ty, actual),
                    ));
                    all_ok = false;
                    continue;
                }
            };
            if present.is_none() && cd.required {
                issues.push(issue_full(
                    "NF-DS-104", &path, Some(&cd.name), Some(row_no), None,
                    format!("缺少必填列/字段 {}（第 {} 行）", cd.name, row_no),
                ));
                all_ok = false;
                row.insert(cd.name.clone(), Value::Null);
                continue;
            }
            let ciis = cell_issues(cd, &parsed, &path, row_no, None);
            if !ciis.is_empty() {
                all_ok = false;
                issues.extend(ciis);
            }
            row.insert(cd.name.clone(), parsed);
        }
        rows.push(Value::Object(row));
    }
    if !post_row_checks(cols, pk, &rows, &lines, &mut issues) {
        all_ok = false;
    }
    d.row_count = rows.len();
    d.columns = col_names.clone();
    if all_ok && issues.is_empty() {
        d.rows = rows;
        d.row_digests = d.rows.iter().map(|r| row_digest_of(&col_names, r)).collect();
        d.validated = true;
    }
    finalize_check(d, issues, warnings)
}

fn validate_data(
    cols: &[ColumnDef],
    pk: &[String],
    format: &str,
    text: &str,
    source_name: &str,
) -> DataCheck {
    validate_data_inner(cols, pk, format, text, source_name, None)
}

/// V6-28：带显式映射的校验（仍走 V6-22 类型/约束/主键/行摘要逻辑，不重复造验证或 digest）。
pub(crate) fn validate_data_mapped(
    cols: &[ColumnDef],
    pk: &[String],
    format: &str,
    text: &str,
    source_name: &str,
    mp: &MappingPlan,
) -> DataCheck {
    let mut d = validate_data_inner(cols, pk, format, text, source_name, Some(mp));
    annotate_mapping_issues(&mut d.issues, mp);
    d
}

/// 给 V6-22 的 issue 补上 source_column/target_column/source_path（数据错误也定位原始源列）。
fn annotate_mapping_issues(issues: &mut [Value], mp: &MappingPlan) {
    let reverse: BTreeMap<&str, &str> = mp.source_for_target.iter().map(|(t, s)| (s.as_str(), t.as_str())).collect();
    for it in issues.iter_mut() {
        let Some(c) = it.get("column").and_then(Value::as_str).map(str::to_string) else { continue; };
        if let Some(src) = mp.source_for_target.get(&c) {
            it["target_column"] = json!(c);
            it["source_column"] = json!(src);
            if let Some(p) = it.get("path").and_then(Value::as_str) {
                if p.starts_with("rows[") && p.ends_with(&format!(".{c}")) {
                    let prefix = &p[..p.len() - c.len()];
                    it["source_path"] = json!(format!("{prefix}{src}"));
                }
            }
        } else if let Some(tgt) = reverse.get(c.as_str()) {
            it["source_column"] = json!(c);
            it["target_column"] = json!(tgt);
        }
    }
}

/// 给源列缺失错误一个有界建议：同长度/相似的表头列名（不联网、不做模糊猜测映射）。
pub(crate) fn suggest_source(missing: &str, header: &[String]) -> String {
    let mut best: Option<(usize, &String)> = None;
    for h in header {
        if h.is_empty() { continue; }
        let d = edit_distance(missing, h);
        if best.map(|(bd, _)| d < bd).unwrap_or(true) {
            best = Some((d, h));
        }
    }
    match best {
        Some((d, h)) if d <= 3 || h.contains(missing) || missing.contains(h.as_str()) => {
            format!("数据列为 {h:?}，映射需要 {missing:?}；可把 source 改成 {h:?} 并升 mapping 版本（或在源文件改表头）")
        }
        _ => format!("源表头中没有相似的列；检查数据文件表头，或在 preset 中把 target 的 source 设为实际列名并升版本"),
    }
}

fn edit_distance(a: &str, b: &str) -> usize {
    let aa: Vec<char> = a.chars().collect();
    let bb: Vec<char> = b.chars().collect();
    let mut prev: Vec<usize> = (0..=bb.len()).collect();
    let mut cur = vec![0usize; bb.len() + 1];
    for i in 1..=aa.len() {
        cur[0] = i;
        for j in 1..=bb.len() {
            let cost = if aa[i - 1] == bb[j - 1] { 0 } else { 1 };
            cur[j] = (prev[j] + 1).min(cur[j - 1] + 1).min(prev[j - 1] + cost);
        }
        std::mem::swap(&mut prev, &mut cur);
    }
    prev[bb.len()]
}

/// V6-28 preview：无论是否给 slot，都用 V6-22 同一公式算 rows_digest/dataset_digest（不另造 digest）。
pub(crate) fn mapped_digests(preview: &DataCheck, ca: &ContractAnalysis) -> Option<(String, String)> {
    let sd = ca.schema_digest.clone()?;
    let cd = ca.contract_digest.clone()?;
    let cols: Vec<String> = ca.columns.iter().map(|c| c.name.clone()).collect();
    let rd = rows_digest_of(&preview.row_digests);
    let dd = dataset_digest_of(&sd, &cd, &preview.format, &preview.source_digest, &cols, preview.row_count, &rd);
    Some((rd, dd))
}

/// V6-28：从源 CSV 表头/JSON 键取 source header（用于 header digest 与错误建议；不参与契约字段匹配）。
pub(crate) fn source_header_of(format: &str, text: &str) -> Vec<String> {
    if format == "csv" {
        let (records, _syntax) = parse_csv_records(text);
        if let Some(r) = records.first() {
            return r.fields.iter().map(|s| s.trim().to_string()).collect();
        }
        return Vec::new();
    }
    let Ok(v) = serde_json::from_str::<Value>(text) else { return Vec::new(); };
    let rows: Vec<&Value> = match &v {
        Value::Array(a) => a.iter().collect(),
        Value::Object(o) => o.get("rows").and_then(Value::as_array).map(|a| a.iter().collect()).unwrap_or_default(),
        _ => Vec::new(),
    };
    let mut set: BTreeSet<String> = BTreeSet::new();
    for r in rows {
        if let Some(ro) = r.as_object() {
            for k in ro.keys() {
                set.insert(k.clone());
            }
        }
    }
    set.into_iter().collect()
}

pub(crate) fn dataset_id_for(slot: &str, dataset_digest: &str) -> String {
    dataset_id_of(slot, dataset_digest)
}

fn row_digest_of(columns: &[String], row: &Value) -> String {
    digest_allow_float(&json!({"schema": "nf-dataset-row/1", "columns": columns, "values": row}))
}

fn rows_digest_of(row_digests: &[String]) -> String {
    digest_allow_float(&json!({
        "schema": "nf-dataset-rows/1",
        "row_count": row_digests.len(),
        "row_digests": row_digests,
    }))
}

fn dataset_digest_of(
    schema_digest: &str,
    contract_digest: &str,
    format: &str,
    source_digest: &str,
    columns: &[String],
    row_count: usize,
    rows_digest: &str,
) -> String {
    digest_allow_float(&json!({
        "schema": "nf-dataset-digest/1",
        "schema_digest": schema_digest,
        "contract_digest": contract_digest,
        "format": format,
        "source_digest": source_digest,
        "columns": columns,
        "row_count": row_count,
        "rows_digest": rows_digest,
    }))
}

fn dataset_id_of(slot: &str, dataset_digest: &str) -> String {
    let d = digest_allow_float(&json!({
        "schema": "nf-dataset-id/1",
        "slot": slot,
        "dataset_digest": dataset_digest,
    }));
    format!("ds_{}", &d[..16])
}

fn value_text(v: &Value) -> String {
    match v {
        Value::Null => String::new(),
        Value::String(s) => s.clone(),
        Value::Bool(b) => b.to_string(),
        Value::Number(n) => n.to_string(),
        other => other.to_string(),
    }
}

fn check_value(preview: &DataCheck, ca: &ContractAnalysis, slot: Option<&str>) -> Value {
    let mut out = json!({
        "schema": CHECK_VALUE,
        "valid": preview.valid,
        "format": preview.format,
        "source_digest": preview.source_digest,
        "source_name": preview.source_name,
        "source_bytes": preview.source_bytes,
        "contract_id": ca.id,
        "contract_version": ca.version,
        "contract_digest": ca.contract_digest,
        "schema_digest": ca.schema_digest,
        "dataset_digest": Value::Null,
        "rows_digest": Value::Null,
        "slot": slot,
        "id": Value::Null,
        "row_count": preview.row_count,
        "columns": preview.columns,
        "issues": preview.issues,
        "warnings": preview.warnings,
        "defaulted": [],
        "issues_truncated": preview.issues_truncated,
        "issue_count": preview.issue_count,
        "formula_risk_count": preview.formula_risk_count,
        "formula_safe": true,
    });
    if preview.valid {
        if let (Some(sd), Some(cd), Some(slot)) = (&ca.schema_digest, &ca.contract_digest, slot) {
            let cols: Vec<String> = ca.columns.iter().map(|c| c.name.clone()).collect();
            let rd = rows_digest_of(&preview.row_digests);
            let dd = dataset_digest_of(sd, cd, &preview.format, &preview.source_digest, &cols, preview.row_count, &rd);
            out["rows_digest"] = json!(rd);
            out["dataset_digest"] = json!(dd);
            out["id"] = json!(dataset_id_of(slot, &dd));
        }
        let qcols: Vec<&ColumnDef> = ca.columns.iter().filter(|c| c.quantity.is_some()).collect();
        if !qcols.is_empty() {
            let mut rowsq: Vec<Value> = Vec::new();
            for row in &preview.rows {
                let mut m = Map::new();
                for cd in &qcols {
                    let Some(q) = &cd.quantity else { continue; };
                    let Some(n) = row.get(&cd.name).and_then(Value::as_number) else { continue; };
                    let prec = json!({"decimals": q["decimals"], "rounding": q["rounding"], "scale": "decimal"});
                    if let Ok(qn) = crate::quantity::build_quantity(&Value::String(n.to_string()), &q["unit"], Some(&prec), &q["locale"], None) {
                        m.insert(cd.name.clone(), qn);
                    }
                }
                rowsq.push(Value::Object(m));
            }
            out["quantities"] = Value::Array(rowsq);
        }
    }
    out
}

fn build_dataset(
    preview: &DataCheck,
    ca: &ContractAnalysis,
    slot: &str,
    at: &str,
    by: &str,
    mapping_archive: Option<&Value>,
) -> Result<Value, CoreError> {
    let normalized = ca.normalized.as_ref().ok_or_else(|| fail("NF-DS-001", "契约尚未通过校验，无法生成 dataset"))?;
    let contract_digest = ca.contract_digest.clone().ok_or_else(|| fail("NF-DS-001", "缺 contract_digest"))?;
    let schema_digest = ca.schema_digest.clone().ok_or_else(|| fail("NF-DS-001", "缺 schema_digest"))?;
    if !preview.valid {
        return Err(fail("NF-DS-023", "数据集未通过契约校验，不产出 dataset"));
    }
    let columns: Vec<String> = ca.columns.iter().map(|c| c.name.clone()).collect();
    let rows_digest = rows_digest_of(&preview.row_digests);
    let dataset_digest = dataset_digest_of(
        &schema_digest, &contract_digest, &preview.format, &preview.source_digest,
        &columns, preview.row_count, &rows_digest,
    );
    let id = dataset_id_of(slot, &dataset_digest);
    let mut ds = json!({
        "schema": DATASET_VALUE,
        "id": id,
        "slot": slot,
        "contract_id": normalized.get("id").cloned().unwrap_or(Value::Null),
        "contract_version": normalized.get("version").cloned().unwrap_or(Value::Null),
        "contract_digest": contract_digest,
        "schema_digest": schema_digest,
        "format": preview.format,
        "source_digest": preview.source_digest,
        "source_name": preview.source_name,
        "source_bytes": preview.source_bytes,
        "columns": columns,
        "row_count": preview.row_count,
        "rows_digest": rows_digest,
        "dataset_digest": dataset_digest,
        "defaulted": [],
        "issues": [],
        "warnings": preview.warnings,
        "rows": preview.rows,
        "imported_at": at,
        "imported_by": by,
    });
    if let Some(ma) = mapping_archive {
        ds["input_mapping"] = ma.clone();
    }
    ensure_schema(DATASET_SCHEMA, &ds)?;
    Ok(ds)
}

// ============================================================ verify dataset (recompute digests)

pub(crate) fn verify_dataset_value(root: &Path, ds: &Value, text: Option<&str>) -> Value {
    let mut issues: Vec<Value> = Vec::new();
    let id = ds.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let mut checks = Map::new();
    let schema_issues = validate(DATASET_SCHEMA, ds);
    if let Some(first) = schema_issues.first() {
        issues.push(issue_at("NF-DS-010", first.path.clone(), format!("dataset 结构不合法：{}", first.message)));
        return json!({
            "schema": VERIFY_VALUE, "ok": false, "verdict": "failed", "id": id, "path": Value::Null,
            "checks": Value::Object(checks), "issues": issues,
        });
    }
    let mut verdict = "pass";
    let cid = ds["contract_id"].as_str().unwrap_or("");
    let cver = ds["contract_version"].as_str().unwrap_or("");
    // contract
    let loaded = match load_contract_checked(root, cid, Some(cver)) {
        Ok(l) => Some(l),
        Err(e) => {
            issues.push(issue_at("NF-DS-006", "$.contract_id", format!("契约 {cid}@{cver} 不可用：{}", e.message)));
            None
        }
    };
    let mut computed_schema = String::new();
    let mut computed_cd = String::new();
    if let Some(lc) = &loaded {
        computed_cd = lc.contract_digest.clone();
        computed_schema = lc.schema_digest.clone();
        let stored_cd = ds["contract_digest"].as_str().unwrap_or("");
        let m1 = stored_cd == computed_cd;
        checks.insert("contract_digest".into(), json!({"stored": stored_cd, "computed": computed_cd, "match": m1}));
        if !m1 {
            issues.push(issue_at("NF-DS-010", "$.contract_digest", format!("contract_digest 不符：dataset 记录 {stored_cd}，契约复算 {computed_cd}")));
        }
        let stored_sd = ds["schema_digest"].as_str().unwrap_or("");
        let m2 = stored_sd == computed_schema;
        checks.insert("schema_digest".into(), json!({"stored": stored_sd, "computed": computed_schema, "match": m2}));
        if !m2 {
            issues.push(issue_at("NF-DS-010", "$.schema_digest", format!("schema_digest 不符：dataset 记录 {stored_sd}，契约复算 {computed_schema}")));
        }
    } else {
        verdict = "failed";
    }
    // rows
    if let Some(rows) = ds.get("rows").and_then(Value::as_array) {
        let cols: Vec<String> = ds["columns"].as_array().map(|a| a.iter().filter_map(|x| x.as_str()).map(str::to_string).collect()).unwrap_or_default();
        let recomputed: Vec<String> = rows.iter().map(|r| row_digest_of(&cols, r)).collect();
        let rd = rows_digest_of(&recomputed);
        let stored_rd = ds["rows_digest"].as_str().unwrap_or("");
        let count_ok = rows.len() == ds["row_count"].as_u64().unwrap_or(u64::MAX) as usize;
        let m_rd = rd == stored_rd && count_ok;
        checks.insert("rows_digest".into(), json!({"stored": stored_rd, "computed": rd, "match": m_rd, "row_count_ok": count_ok}));
        if !m_rd {
            issues.push(issue_at("NF-DS-010", "$.rows_digest", format!("rows_digest/row_count 复算不符：stored {stored_rd} computed {rd} actual_rows {}", rows.len())));
        }
        let format = ds["format"].as_str().unwrap_or("");
        let source_digest = ds["source_digest"].as_str().unwrap_or("");
        let dd = dataset_digest_of(&computed_schema, &computed_cd, format, source_digest, &cols, rows.len(), &rd);
        let stored_dd = ds["dataset_digest"].as_str().unwrap_or("");
        let m_dd = dd == stored_dd;
        checks.insert("dataset_digest".into(), json!({"stored": stored_dd, "computed": dd, "match": m_dd}));
        if !m_dd && loaded.is_some() {
            issues.push(issue_at("NF-DS-010", "$.dataset_digest", format!("dataset_digest 复算不符：stored {stored_dd} computed {dd}")));
        }
        let slot = ds["slot"].as_str().unwrap_or("");
        let cid2 = dataset_id_of(slot, &dd);
        let m_id = cid2 == id;
        checks.insert("id".into(), json!({"stored": id, "computed": cid2, "match": m_id}));
        if !m_id && loaded.is_some() {
            issues.push(issue_at("NF-DS-010", "$.id", format!("dataset id 与内容摘要不符：stored {id} computed {cid2}")));
        }
    } else {
        issues.push(issue_at("NF-DS-010", "$.rows", "dataset 缺 rows 数组"));
        verdict = "failed";
    }
    // source text check (stale if changed)
    if let Some(ma) = ds.get("input_mapping") {
        let stored_md = ma.get("mapping_digest").and_then(Value::as_str).unwrap_or("");
        let snap = ma.get("snapshot").cloned().unwrap_or(Value::Null);
        let computed_md = crate::input_mapping::mapping_digest_of(&snap);
        let m_map = !stored_md.is_empty() && stored_md == computed_md;
        let snap_cd = snap.get("contract_digest").and_then(Value::as_str).unwrap_or("");
        let m_cd = snap_cd == ds["contract_digest"].as_str().unwrap_or("");
        let m_id = ma.get("mapping_id").and_then(Value::as_str) == snap.get("id").and_then(Value::as_str)
            && ma.get("mapping_version").and_then(Value::as_u64) == snap.get("version").and_then(Value::as_u64);
        checks.insert("input_mapping".into(), json!({"stored": stored_md, "computed": computed_md, "match": m_map, "contract_binding_match": m_cd, "id_version_match": m_id}));
        if !m_map {
            issues.push(issue_at("NF-MAP-108", "$.input_mapping.mapping_digest", format!("归档 mapping_digest 不符：stored {stored_md} computed {computed_md}")));
        }
        if !m_cd {
            issues.push(issue_at("NF-MAP-107", "$.input_mapping.mapping.contract_digest", "归档映射的 contract_digest 与 dataset.contract_digest 不一致"));
        }
        if !m_id {
            issues.push(issue_at("NF-MAP-108", "$.input_mapping", "归档 mapping_id/version 与快照不一致"));
        }
    }
    let stored_src = ds["source_digest"].as_str().unwrap_or("");
    if let Some(t) = text {
        let computed = sha256_hex(t.as_bytes());
        let m = computed == stored_src;
        checks.insert("source_digest".into(), json!({"stored": stored_src, "computed": computed, "match": m}));
        if !m {
            issues.push(issue_at("NF-DS-011", "$.source_digest", format!("源文本已变：dataset source_digest {stored_src}，本次字节 sha256 {computed}")));
            if verdict != "failed" {
                verdict = "stale";
            }
        }
    }
    let has_error = issues.iter().any(|i| i["severity"] == "error");
    if has_error && verdict == "pass" {
        verdict = "failed";
    }
    let ok = verdict == "pass" && !has_error;
    json!({
        "schema": VERIFY_VALUE,
        "ok": ok,
        "verdict": verdict,
        "id": id,
        "path": ds.get("__path").and_then(Value::as_str),
        "checks": Value::Object(checks),
        "issues": issues,
    })
}

// ============================================================ binding analysis / resolution

struct BindingAnalysis {
    issues: Vec<Value>,
    normalized: Option<Value>,
    digest: Option<String>,
    id: Option<String>,
    slot: String,
    target: Value,
    columns: Vec<String>,
}

fn col_type<'a>(cols: &'a [ColumnDef], name: &str) -> Option<&'a str> {
    cols.iter().find(|c| c.name == name).map(|c| c.ty.as_str())
}

fn analyze_binding(def: &Value, cols: &[ColumnDef], pk: &[String]) -> BindingAnalysis {
    let mut issues: Vec<Value> = Vec::new();
    let names: Vec<String> = cols.iter().map(|c| c.name.clone()).collect();
    let mut out = BindingAnalysis {
        issues: Vec::new(),
        normalized: None,
        digest: None,
        id: None,
        slot: String::new(),
        target: Value::Null,
        columns: Vec::new(),
    };
    let Some(obj) = def.as_object() else {
        out.issues = vec![issue_at("NF-DS-001", "$", "binding 必须是 JSON object")];
        return out;
    };
    let allowed = ["schema", "id", "title", "slot", "target", "scope", "roles", "template", "sample_rendering", "binding_digest"];
    for k in obj.keys() {
        if !allowed.contains(&k.as_str()) {
            issues.push(issue_at("NF-DS-018", format!("$.{k}"), format!("binding 顶层未知字段：{k}")));
        }
    }
    if obj.get("schema").and_then(Value::as_str) != Some(BINDING_VALUE) {
        issues.push(issue_at("NF-DS-018", "$.schema", format!("schema 必须是 {BINDING_VALUE}")));
    }
    let id = obj.get("id").and_then(Value::as_str).unwrap_or("");
    if valid_short_id(id) {
        out.id = Some(id.to_string());
    } else {
        issues.push(issue_at("NF-DS-004", "$.id", format!("binding id 非法：{id:?}（须 ^[a-z][a-z0-9_-]{{0,63}}$）")));
    }
    if let Some(t) = obj.get("title") {
        if !t.is_string() {
            issues.push(issue_at("NF-DS-019", "$.title", "title 必须是字符串"));
        }
    }
    let slot = obj.get("slot").and_then(Value::as_str).unwrap_or("");
    if valid_short_id(slot) {
        out.slot = slot.to_string();
    } else {
        issues.push(issue_at("NF-DS-004", "$.slot", format!("绑定 slot 非法：{slot:?}")));
    }
    // target
    let mut kind = "";
    let mut target_ref = "";
    match obj.get("target") {
        Some(Value::Object(t)) => {
            for k in t.keys() {
                if k != "kind" && k != "ref" {
                    issues.push(issue_at("NF-DS-118", format!("$.target.{k}"), format!("target 未知字段：{k}")));
                }
            }
            kind = t.get("kind").and_then(Value::as_str).unwrap_or("");
            target_ref = t.get("ref").and_then(Value::as_str).unwrap_or("");
            if !["text", "table", "chart"].contains(&kind) {
                issues.push(issue_at("NF-DS-118", "$.target.kind", format!("target.kind 不支持：{kind:?}（text|table|chart）")));
            }
            if target_ref.is_empty() || target_ref.chars().count() > 200 {
                issues.push(issue_at("NF-DS-118", "$.target.ref", "target.ref 必须是非空字符串（≤200，如 body:paragraph.2/table:1/chart:1）"));
            }
            out.target = Value::Object(t.clone());
        }
        _ => issues.push(issue_at("NF-DS-118", "$.target", "target 必须是 {kind,ref} object")),
    }
    // scope
    let mut scope_cols: Vec<String> = Vec::new();
    let mut rows_selector: Option<Value> = None;
    match obj.get("scope") {
        Some(Value::Object(sc)) => {
            for k in sc.keys() {
                if k != "columns" && k != "rows" {
                    issues.push(issue_at("NF-DS-019", format!("$.scope.{k}"), format!("scope 未知字段：{k}")));
                }
            }
            match sc.get("columns").and_then(Value::as_array) {
                None => issues.push(issue_at("NF-DS-019", "$.scope.columns", "scope.columns 必须是列名数组（至少 1 列）")),
                Some(arr) => {
                    let mut seen_c: BTreeSet<String> = BTreeSet::new();
                    for (i, c) in arr.iter().enumerate() {
                        match c.as_str() {
                            Some(s) => {
                                if !names.iter().any(|n| n == s) {
                                    issues.push(issue_col("NF-DS-114", format!("scope.columns[{i}]"), s, None, None, format!("绑定引用的列 {s:?} 不存在于契约")));
                                } else if !seen_c.insert(s.to_string()) {
                                    issues.push(issue_at("NF-DS-019", format!("scope.columns[{i}]"), format!("scope.columns 重复列 {s:?}")));
                                } else {
                                    scope_cols.push(s.to_string());
                                }
                            }
                            None => issues.push(issue_at("NF-DS-019", format!("scope.columns[{i}]"), "scope.columns 元素必须是列名字符串")),
                        }
                    }
                    if arr.is_empty() {
                        issues.push(issue_at("NF-DS-019", "$.scope.columns", "scope.columns 不能为空"));
                    }
                }
            }
            match sc.get("rows") {
                Some(Value::Object(r)) => {
                    let mode = r.get("mode").and_then(Value::as_str).unwrap_or("");
                    match mode {
                        "all" => {
                            for k in r.keys() {
                                if k != "mode" {
                                    issues.push(issue_at("NF-DS-019", format!("$.scope.rows.{k}"), format!("rows.mode=all 不接受字段 {k}")));
                                }
                            }
                            rows_selector = Some(json!({"mode": "all"}));
                        }
                        "where" => {
                            for k in r.keys() {
                                if k != "mode" && k != "where" {
                                    issues.push(issue_at("NF-DS-019", format!("$.scope.rows.{k}"), format!("rows.mode=where 未知字段 {k}")));
                                }
                            }
                            match r.get("where").and_then(Value::as_array) {
                                None => issues.push(issue_at("NF-DS-019", "$.scope.rows.where", "rows.mode=where 需要非空 where 数组")),
                                Some(w) => {
                                    if w.is_empty() {
                                        issues.push(issue_at("NF-DS-019", "$.scope.rows.where", "where 不能为空"));
                                    }
                                    for (j, cond) in w.iter().enumerate() {
                                        let base = format!("scope.rows.where[{j}]");
                                        let Some(co) = cond.as_object() else {
                                            issues.push(issue_at("NF-DS-019", &base, "where 条件必须是 {column,op,value} object"));
                                            continue;
                                        };
                                        for k in co.keys() {
                                            if !["column", "op", "value"].contains(&k.as_str()) {
                                                issues.push(issue_at("NF-DS-019", format!("{base}.{k}"), format!("where 条件未知字段 {k}")));
                                            }
                                        }
                                        let cname = co.get("column").and_then(Value::as_str).unwrap_or("");
                                        let cop = co.get("op").and_then(Value::as_str).unwrap_or("");
                                        if !names.iter().any(|n| n == cname) {
                                            issues.push(issue_col("NF-DS-114", format!("{base}.column"), cname, None, None, format!("where 条件引用不存在的列 {cname:?}")));
                                        }
                                        if !["eq", "ne", "in", "gt", "gte", "lt", "lte", "contains"].contains(&cop) {
                                            issues.push(issue_at("NF-DS-019", format!("{base}.op"), format!("where op 不支持：{cop:?}")));
                                        }
                                        let val = co.get("value").cloned().unwrap_or(Value::Null);
                                        if cop == "in" && !val.is_array() {
                                            issues.push(issue_at("NF-DS-019", format!("{base}.value"), "op=in 的 value 必须是数组"));
                                        }
                                        if ["gt", "gte", "lt", "lte"].contains(&cop) {
                                            let ty = col_type(cols, cname).unwrap_or("");
                                            if !(ty == "integer" || ty == "number" || ty == "date" || ty == "string") {
                                                issues.push(issue_at("NF-DS-116", format!("{base}.op"), format!("列 {cname:?} 类型 {ty} 不支持大小比较")));
                                            }
                                            if (ty == "integer" || ty == "number") && !val.is_number() {
                                                issues.push(issue_at("NF-DS-116", format!("{base}.value"), format!("列 {cname:?} 是数值列，比较值必须是数字")));
                                            }
                                        }
                                    }
                                    rows_selector = Some(json!({"mode": "where", "where": r.get("where").cloned().unwrap_or(json!([]))}));
                                }
                            }
                        }
                        "pk" => {
                            for k in r.keys() {
                                if k != "mode" && k != "values" {
                                    issues.push(issue_at("NF-DS-019", format!("$.scope.rows.{k}"), format!("rows.mode=pk 未知字段 {k}")));
                                }
                            }
                            if pk.is_empty() {
                                issues.push(issue_at("NF-DS-019", "$.scope.rows.mode", "契约没有 primary_key，不能用 rows.mode=pk（改用 where/range/index/digest）"));
                            }
                            match r.get("values").and_then(Value::as_array) {
                                None => issues.push(issue_at("NF-DS-019", "$.scope.rows.values", "rows.mode=pk 需要非空 values 数组")),
                                Some(vals) => {
                                    if vals.is_empty() {
                                        issues.push(issue_at("NF-DS-019", "$.scope.rows.values", "rows.values 不能为空"));
                                    }
                                    for (j, item) in vals.iter().enumerate() {
                                        let ok_shape = if item.is_array() {
                                            let a = item.as_array().unwrap();
                                            !pk.is_empty() && a.len() == pk.len() && a.iter().all(|x| x.is_string() || x.is_number() || x.is_boolean())
                                        } else {
                                            pk.len() == 1 && (item.is_string() || item.is_number() || item.is_boolean())
                                        };
                                        if !ok_shape {
                                            issues.push(issue_at(
                                                "NF-DS-019", format!("scope.rows.values[{j}]"),
                                                format!("pk 行键形状不符：主键列数 {}，每项须为长度 {} 的数组（单列可用标量）", pk.len(), pk.len()),
                                            ));
                                        }
                                    }
                                    rows_selector = Some(json!({"mode": "pk", "values": vals.clone()}));
                                }
                            }
                        }
                        "range" => {
                            for k in r.keys() {
                                if k != "mode" && k != "start" && k != "end" {
                                    issues.push(issue_at("NF-DS-019", format!("$.scope.rows.{k}"), format!("rows.mode=range 未知字段 {k}")));
                                }
                            }
                            match (r.get("start").and_then(Value::as_u64), r.get("end").and_then(Value::as_u64)) {
                                (Some(s), Some(e)) => {
                                    if s > e {
                                        issues.push(issue_at("NF-DS-019", "$.scope.rows.start", format!("range start {s} 大于 end {e}")));
                                    }
                                    rows_selector = Some(json!({"mode": "range", "start": s, "end": e}));
                                }
                                _ => issues.push(issue_at("NF-DS-019", "$.scope.rows", "rows.mode=range 需要 start/end（0-based 闭区间整数）")),
                            }
                        }
                        "index" => {
                            for k in r.keys() {
                                if k != "mode" && k != "indexes" {
                                    issues.push(issue_at("NF-DS-019", format!("$.scope.rows.{k}"), format!("rows.mode=index 未知字段 {k}")));
                                }
                            }
                            match r.get("indexes").and_then(Value::as_array) {
                                None => issues.push(issue_at("NF-DS-019", "$.scope.rows.indexes", "rows.mode=index 需要 indexes 整数数组")),
                                Some(arr) => {
                                    if arr.is_empty() {
                                        issues.push(issue_at("NF-DS-019", "$.scope.rows.indexes", "indexes 不能为空"));
                                    }
                                    let mut out_i: Vec<u64> = Vec::new();
                                    for (j, x) in arr.iter().enumerate() {
                                        match x.as_u64() {
                                            Some(n) => {
                                                if !out_i.contains(&n) {
                                                    out_i.push(n);
                                                }
                                            }
                                            None => issues.push(issue_at("NF-DS-019", format!("scope.rows.indexes[{j}]"), "indexes 元素必须是 0-based 非负整数")),
                                        }
                                    }
                                    rows_selector = Some(json!({"mode": "index", "indexes": out_i}));
                                }
                            }
                        }
                        "digest" => {
                            for k in r.keys() {
                                if k != "mode" && k != "digests" {
                                    issues.push(issue_at("NF-DS-019", format!("$.scope.rows.{k}"), format!("rows.mode=digest 未知字段 {k}")));
                                }
                            }
                            match r.get("digests").and_then(Value::as_array) {
                                None => issues.push(issue_at("NF-DS-019", "$.scope.rows.digests", "rows.mode=digest 需要 digests 数组")),
                                Some(arr) => {
                                    if arr.is_empty() {
                                        issues.push(issue_at("NF-DS-019", "$.scope.rows.digests", "digests 不能为空"));
                                    }
                                    let mut out_d: Vec<String> = Vec::new();
                                    for (j, x) in arr.iter().enumerate() {
                                        match x.as_str() {
                                            Some(s) if is_hex64(s) => out_d.push(s.to_string()),
                                            _ => issues.push(issue_at("NF-DS-019", format!("scope.rows.digests[{j}]"), "digests 元素必须是 64 位小写 hex 行摘要")),
                                        }
                                    }
                                    rows_selector = Some(json!({"mode": "digest", "digests": out_d}));
                                }
                            }
                        }
                        _ => issues.push(issue_at("NF-DS-019", "$.scope.rows.mode", format!("rows.mode 不支持：{mode:?}（all|where|pk|range|index|digest）"))),
                    }
                }
                _ => issues.push(issue_at("NF-DS-019", "$.scope.rows", "scope.rows 必须是 {mode,...} object")),
            }
        }
        _ => issues.push(issue_at("NF-DS-019", "$.scope", "scope 必须是 {columns,rows} object")),
    }
    // roles
    let mut roles_norm: Option<Value> = None;
    let roles_present = obj.get("roles").map(|v| !v.is_null()).unwrap_or(false);
    if roles_present {
        match obj.get("roles") {
            Some(Value::Object(ro)) => {
                for k in ro.keys() {
                    if !["x", "y", "series", "label"].contains(&k.as_str()) {
                        issues.push(issue_at("NF-DS-019", format!("$.roles.{k}"), format!("roles 未知字段 {k}（x/y/series/label）")));
                    }
                }
                if kind == "text" || kind == "table" {
                    issues.push(issue_at("NF-DS-118", "$.roles", format!("{kind} target 不使用 roles（text 用 template；table 用 scope.columns 顺序）")));
                }
                let check_col = |issues: &mut Vec<Value>, rk: &str, cname: &str| -> bool {
                    if !names.iter().any(|n| n == cname) {
                        issues.push(issue_col("NF-DS-114", format!("$.roles.{rk}"), cname, None, None, format!("roles.{rk} 引用的列 {cname:?} 不在契约中")));
                        return false;
                    }
                    if !scope_cols.iter().any(|c| c == cname) {
                        issues.push(issue_col("NF-DS-114", format!("$.roles.{rk}"), cname, None, None, format!("roles.{rk} 引用的列 {cname:?} 不在 scope.columns 中")));
                        return false;
                    }
                    true
                };
                for rk in ["x", "series", "label"] {
                    if let Some(v) = ro.get(rk) {
                        match v.as_str() {
                            Some(cn) => {
                                if check_col(&mut issues, rk, cn) && kind == "chart" {
                                    let ty = col_type(cols, cn).unwrap_or("");
                                    let ok = if rk == "x" {
                                        ["string", "integer", "number", "date", "enum"].contains(&ty)
                                    } else {
                                        ["string", "enum"].contains(&ty)
                                    };
                                    if !ok {
                                        issues.push(issue_col("NF-DS-116", format!("$.roles.{rk}"), cn, None, None, format!("chart roles.{rk} 的列 {cn:?} 类型 {ty} 不适用（x 可 string/date/enum/integer/number；series/label 只能 string/enum）")));
                                    }
                                }
                            }
                            None => issues.push(issue_at("NF-DS-019", format!("$.roles.{rk}"), format!("roles.{rk} 必须是列名字符串"))),
                        }
                    }
                }
                match ro.get("y") {
                    None => {
                        if kind == "chart" {
                            issues.push(issue_at("NF-DS-116", "$.roles.y", "chart 必须声明 roles.y（至少一个数值列）"));
                        }
                    }
                    Some(Value::Array(ys)) => {
                        if ys.is_empty() {
                            issues.push(issue_at("NF-DS-116", "$.roles.y", "roles.y 不能为空"));
                        }
                        let mut seen_y: BTreeSet<String> = BTreeSet::new();
                        for (j, y) in ys.iter().enumerate() {
                            match y.as_str() {
                                Some(cn) => {
                                    if !seen_y.insert(cn.to_string()) {
                                        issues.push(issue_at("NF-DS-116", format!("$.roles.y[{j}]"), format!("roles.y 重复列 {cn:?}")));
                                    }
                                    if check_col(&mut issues, &format!("y[{j}]"), cn) && kind == "chart" {
                                        let ty = col_type(cols, cn).unwrap_or("");
                                        if ty != "integer" && ty != "number" {
                                            issues.push(issue_col("NF-DS-116", format!("$.roles.y[{j}]"), cn, None, None, format!("chart y 列 {cn:?} 类型 {ty} 不是数值（只能 integer/number）")));
                                        }
                                    }
                                }
                                None => issues.push(issue_at("NF-DS-019", format!("$.roles.y[{j}]"), "roles.y 元素必须是列名字符串")),
                            }
                        }
                    }
                    Some(_) => issues.push(issue_at("NF-DS-116", "$.roles.y", "roles.y 必须是列名字符串数组")),
                }
                if kind == "chart" && ro.get("x").and_then(Value::as_str).unwrap_or("").is_empty() {
                    issues.push(issue_at("NF-DS-116", "$.roles.x", "chart 必须声明 roles.x（列名）"));
                }
                roles_norm = Some(Value::Object(ro.clone()));
            }
            _ => issues.push(issue_at("NF-DS-019", "$.roles", "roles 必须是 object")),
        }
    }
    // template (text) / forbidden for table & chart
    let mut template_norm: Option<String> = None;
    match obj.get("template") {
        Some(Value::String(t)) => {
            if kind == "text" {
                if t.is_empty() || t.chars().count() > 5000 {
                    issues.push(issue_at("NF-DS-117", "$.template", "text 绑定的 template 必须非空且 ≤5000 字符"));
                } else {
                    let mut chars = t.chars().peekable();
                    let mut placeholder_bad = false;
                    while let Some(c) = chars.next() {
                        if c == '}' {
                            issues.push(issue_at("NF-DS-117", "$.template", "template 出现未配对的 '}'"));
                            placeholder_bad = true;
                            break;
                        }
                        if c != '{' {
                            continue;
                        }
                        let mut name = String::new();
                        let mut closed = false;
                        while let Some(d) = chars.next() {
                            if d == '}' {
                                closed = true;
                                break;
                            }
                            if d == '{' {
                                break;
                            }
                            name.push(d);
                        }
                        if !closed || name.is_empty() || name.contains('{') {
                            issues.push(issue_at("NF-DS-117", "$.template", "template 占位符未闭合或为空（只支持 {列名}）"));
                            placeholder_bad = true;
                            break;
                        }
                        if !names.iter().any(|n| n == &name) {
                            issues.push(issue_col("NF-DS-117", "$.template", &name, None, None, format!("template 占位符 {{{name}}} 不是契约列")));
                            placeholder_bad = true;
                        } else if !scope_cols.iter().any(|n| n == &name) {
                            issues.push(issue_col("NF-DS-117", "$.template", &name, None, None, format!("template 占位符 {{{name}}} 引用的列不在 scope.columns 中")));
                            placeholder_bad = true;
                        }
                    }
                    if !placeholder_bad {
                        template_norm = Some(t.clone());
                    }
                }
            } else {
                issues.push(issue_at("NF-DS-118", "$.template", format!("{kind} target 不使用 template（只支持 {{列名}} 占位符的 text 绑定）")));
            }
        }
        Some(Value::Null) | None => {
            if kind == "text" {
                issues.push(issue_at("NF-DS-117", "$.template", "text 绑定必须提供 template（只支持 {列名} 占位符，不做表达式/脚本）"));
            }
        }
        Some(_) => issues.push(issue_at("NF-DS-117", "$.template", "template 必须是字符串")),
    }
    if let Some(sr) = obj.get("sample_rendering") {
        if !sr.is_object() && !sr.is_null() {
            issues.push(issue_at("NF-DS-019", "$.sample_rendering", "sample_rendering 必须是 object（派生预览，不进 binding_digest）"));
        }
    }

    if issues.is_empty() {
        let mut m = Map::new();
        m.insert("schema".into(), json!(BINDING_VALUE));
        m.insert("id".into(), json!(id));
        if let Some(t) = obj.get("title") {
            m.insert("title".into(), t.clone());
        }
        m.insert("slot".into(), json!(slot));
        m.insert("target".into(), json!({"kind": kind, "ref": target_ref}));
        m.insert("scope".into(), json!({"columns": scope_cols, "rows": rows_selector.clone().unwrap_or(json!({"mode":"all"}))}));
        if let Some(r) = roles_norm {
            m.insert("roles".into(), r);
        }
        if let Some(t) = template_norm {
            m.insert("template".into(), json!(t));
        }
        let body = Value::Object(m.clone());
        let computed = digest_allow_float(&body);
        if let Some(given) = obj.get("binding_digest") {
            match given.as_str() {
                Some(s) if s == computed => {}
                _ => issues.push(issue_at("NF-DS-019", "$.binding_digest", "binding_digest 与复算不符（不要手改）")),
            }
        }
        m.insert("binding_digest".into(), json!(computed));
        out.normalized = Some(Value::Object(m));
        out.digest = Some(computed);
    }
    out.columns = scope_cols;
    out.issues = issues;
    out
}

fn val_eq(a: &Value, b: &Value) -> bool {
    if a.is_null() || b.is_null() {
        return a.is_null() && b.is_null();
    }
    if a.is_number() && b.is_number() {
        if let (Some(x), Some(y)) = (a.as_f64(), b.as_f64()) {
            return x == y;
        }
    }
    value_text(a) == value_text(b)
}

fn val_cmp(a: &Value, b: &Value) -> Option<std::cmp::Ordering> {
    if a.is_null() || b.is_null() {
        return None;
    }
    if a.is_number() && b.is_number() {
        let x = a.as_f64()?;
        let y = b.as_f64()?;
        return x.partial_cmp(&y);
    }
    Some(value_text(a).cmp(&value_text(b)))
}

fn render_template(template: &str, row: &Value) -> String {
    let mut out = String::new();
    let mut chars = template.chars().peekable();
    while let Some(c) = chars.next() {
        if c == '{' {
            let mut name = String::new();
            while let Some(d) = chars.next() {
                if d == '}' {
                    break;
                }
                name.push(d);
            }
            let v = row.get(&name).cloned().unwrap_or(Value::Null);
            out.push_str(&value_text(&v));
        } else {
            out.push(c);
        }
    }
    out
}

fn resolve_binding_value(
    binding: &Value,
    cols: &[ColumnDef],
    pk: &[String],
    dataset: &Value,
) -> (Value, Vec<Value>) {
    let mut issues: Vec<Value> = Vec::new();
    let col_names: Vec<String> = cols.iter().map(|c| c.name.clone()).collect();
    let rows = dataset.get("rows").and_then(Value::as_array).cloned().unwrap_or_default();
    let n = rows.len();
    let kind = binding["target"]["kind"].as_str().unwrap_or("");
    let scope_cols: Vec<String> = binding["scope"]["columns"].as_array().map(|a| a.iter().filter_map(|x| x.as_str()).map(str::to_string).collect()).unwrap_or_default();
    let scope_cols: Vec<String> = scope_cols.into_iter().filter(|c| col_names.contains(c)).collect();
    let selector = binding["scope"]["rows"].clone();
    let mode = selector["mode"].as_str().unwrap_or("all");
    let mut selected: Vec<usize> = Vec::new();
    match mode {
        "all" => {
            selected = (0..n).collect();
        }
        "range" => {
            let s = selector["start"].as_u64().unwrap_or(0) as usize;
            let e = selector["end"].as_u64().unwrap_or(0) as usize;
            if s >= n || e >= n || s > e {
                issues.push(issue_full("NF-DS-115", "scope.rows.end", None, None, None, format!("行范围 [{s}..{e}] 超出数据集行数 {n}（0-based 闭区间）")));
            } else {
                selected = (s..=e).collect();
            }
        }
        "index" => {
            let idxs = selector["indexes"].as_array().cloned().unwrap_or_default();
            for (j, x) in idxs.iter().enumerate() {
                let idx = x.as_u64().unwrap_or(u64::MAX) as usize;
                if idx >= n {
                    issues.push(issue_full("NF-DS-115", format!("scope.rows.indexes[{j}]"), None, None, None, format!("行下标 {idx} 超出数据集行数 {n}（0-based）")));
                } else {
                    selected.push(idx);
                }
            }
        }
        "digest" => {
            let digs = selector["digests"].as_array().cloned().unwrap_or_default();
            let row_digs: Vec<String> = rows.iter().map(|r| row_digest_of(&col_names, r)).collect();
            for (j, d) in digs.iter().enumerate() {
                let ds = d.as_str().unwrap_or("");
                match row_digs.iter().position(|x| x == ds) {
                    Some(i) => selected.push(i),
                    None => issues.push(issue_full("NF-DS-115", format!("scope.rows.digests[{j}]"), None, None, None, format!("行摘要 {ds} 在数据集中不存在"))),
                }
            }
        }
        "pk" => {
            let vals = selector["values"].as_array().cloned().unwrap_or_default();
            for (j, item) in vals.iter().enumerate() {
                let tuple: Vec<Value> = if item.is_array() {
                    item.as_array().cloned().unwrap_or_default()
                } else {
                    vec![item.clone()]
                };
                if tuple.len() != pk.len() {
                    issues.push(issue_full("NF-DS-115", format!("scope.rows.values[{j}]"), None, None, None, format!("pk 行键长度 {} 与主键列数 {} 不符", tuple.len(), pk.len())));
                    continue;
                }
                let found = rows.iter().position(|r| {
                    pk.iter().enumerate().all(|(k, pname)| {
                        let cell = r.get(pname).cloned().unwrap_or(Value::Null);
                        val_eq(&cell, &tuple[k])
                    })
                });
                match found {
                    Some(i) => selected.push(i),
                    None => {
                        let shown: Vec<String> = tuple.iter().map(value_text).collect();
                        issues.push(issue_full(
                            "NF-DS-115", format!("scope.rows.values[{j}]"), pk.first().map(|s| s.as_str()), None, None,
                            format!("主键 ({}) = ({}) 在数据集中不存在（行删/换数据后不静默错配）", pk.join(","), shown.join(", ")),
                        ));
                    }
                }
            }
        }
        "where" => {
            let conds = selector["where"].as_array().cloned().unwrap_or_default();
            for (i, row) in rows.iter().enumerate() {
                let mut ok = true;
                for cond in &conds {
                    let cname = cond["column"].as_str().unwrap_or("");
                    let cop = cond["op"].as_str().unwrap_or("");
                    let cv = cond.get("value").cloned().unwrap_or(Value::Null);
                    let cell = row.get(cname).cloned().unwrap_or(Value::Null);
                    let matched = match cop {
                        "eq" => val_eq(&cell, &cv),
                        "ne" => !val_eq(&cell, &cv),
                        "in" => cv.as_array().map(|a| a.iter().any(|x| val_eq(&cell, x))).unwrap_or(false),
                        "gt" | "gte" | "lt" | "lte" => match val_cmp(&cell, &cv) {
                            Some(ord) => match cop {
                                "gt" => ord == std::cmp::Ordering::Greater,
                                "gte" => ord != std::cmp::Ordering::Less,
                                "lt" => ord == std::cmp::Ordering::Less,
                                _ => ord != std::cmp::Ordering::Greater,
                            },
                            None => false,
                        },
                        "contains" => match &cell {
                            Value::String(s) => cv.as_str().map(|x| s.contains(x)).unwrap_or(false),
                            Value::Array(a) => a.iter().any(|x| val_eq(x, &cv)),
                            _ => false,
                        },
                        _ => false,
                    };
                    if !matched {
                        ok = false;
                        break;
                    }
                }
                if ok {
                    selected.push(i);
                }
            }
        }
        _ => {
            issues.push(issue_at("NF-DS-019", "scope.rows.mode", format!("不支持的 rows.mode：{mode}")));
        }
    }
    if !issues.is_empty() {
        return (Value::Null, issues);
    }
    let row_digs: Vec<String> = rows.iter().map(|r| row_digest_of(&col_names, r)).collect();
    let mut row_identities: Vec<Value> = Vec::new();
    let mut resolved_rows: Vec<Value> = Vec::new();
    let mut display_rows: Vec<Value> = Vec::new();
    let mut table_rows: Vec<Value> = Vec::new();
    let mut table_display: Vec<Value> = Vec::new();
    for &i in &selected {
        let row = &rows[i];
        let pkv = if pk.is_empty() {
            Value::Null
        } else {
            let mut m = Map::new();
            for p in pk {
                m.insert(p.clone(), row.get(p).cloned().unwrap_or(Value::Null));
            }
            Value::Object(m)
        };
        row_identities.push(json!({
            "row_index": i, "row_number": i + 1, "row_digest": row_digs[i], "pk": pkv,
        }));
        let mut m = Map::new();
        let mut tr: Vec<Value> = Vec::new();
        let mut td: Vec<Value> = Vec::new();
        for c in &scope_cols {
            let v = row.get(c).cloned().unwrap_or(Value::Null);
            m.insert(c.clone(), v.clone());
            tr.push(v.clone());
            td.push(json!(value_text(&v)));
        }
        resolved_rows.push(Value::Object(m));
        table_rows.push(Value::Array(tr));
        table_display.push(Value::Array(td));
        display_rows.push(json!(scope_cols.iter().map(|c| value_text(row.get(c).unwrap_or(&Value::Null))).collect::<Vec<_>>().join(" | ")));
    }
    let mut text_out: Value = Value::Null;
    let mut table_out: Value = Value::Null;
    let mut chart_out: Value = Value::Null;
    match kind {
        "text" => {
            let template = binding["template"].as_str().unwrap_or("");
            let rendered: Vec<String> = selected.iter().map(|&i| render_template(template, &rows[i])).collect();
            text_out = json!(rendered.join("\n"));
        }
        "table" => {
            table_out = json!({
                "columns": scope_cols,
                "rows": table_rows,
                "display_rows": table_display,
            });
        }
        "chart" => {
            let xcol = binding["roles"]["x"].as_str().unwrap_or("");
            let ycols: Vec<String> = binding["roles"]["y"].as_array().map(|a| a.iter().filter_map(|x| x.as_str()).map(str::to_string).collect()).unwrap_or_default();
            let labelcol = binding["roles"]["label"].as_str().unwrap_or("").to_string();
            let xvals: Vec<Value> = selected.iter().map(|&i| rows[i].get(xcol).cloned().unwrap_or(Value::Null)).collect();
            let mut series: Vec<Value> = Vec::new();
            let mut null_count = 0usize;
            for y in &ycols {
                let vals: Vec<Value> = selected.iter().map(|&i| {
                    let v = rows[i].get(y).cloned().unwrap_or(Value::Null);
                    if v.is_null() { null_count += 1; }
                    v
                }).collect();
                series.push(json!({"name": y, "values": vals}));
            }
            let labels: Value = if labelcol.is_empty() {
                Value::Null
            } else {
                Value::Array(selected.iter().map(|&i| rows[i].get(&labelcol).cloned().unwrap_or(Value::Null)).collect())
            };
            chart_out = json!({
                "x": xvals,
                "series": series,
                "labels": labels,
                "null_count": null_count,
            });
        }
        _ => {}
    }
    (
        json!({
            "kind": kind,
            "row_indexes": selected,
            "row_count": selected.len(),
            "row_identities": row_identities,
            "columns": scope_cols,
            "rows": resolved_rows,
            "display_rows": display_rows,
            "text": text_out,
            "table": table_out,
            "chart": chart_out,
        }),
        Vec::new(),
    )
}

fn binding_check_invalid(
    slot: &str,
    binding_id: Option<&str>,
    binding_digest: Option<&str>,
    issues: Vec<Value>,
) -> Value {
    json!({
        "schema": BINDING_CHECK_VALUE,
        "valid": false,
        "slot": slot,
        "binding_id": binding_id,
        "binding_digest": binding_digest,
        "target": Value::Null,
        "columns": [],
        "row_count": Value::Null,
        "dataset_id": Value::Null,
        "dataset_digest": Value::Null,
        "binding": Value::Null,
        "issues": issues,
        "resolved": Value::Null,
    })
}

fn valid_dataset_id(s: &str) -> bool {
    s.len() == 19 && s.starts_with("ds_") && s[3..].bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
}

pub(crate) fn load_slot_file(root: &Path, slot: &str) -> Result<Option<Value>, CoreError> {
    let p = root.join(SLOT_DIR).join(format!("{slot}.json"));
    if !p.is_file() {
        return Ok(None);
    }
    let Some(doc) = read_json_file(&p) else {
        return Err(fail("NF-DS-003", format!("槽位文件不可解析：{}", p.display())));
    };
    if let Some(first) = validate(SLOT_SCHEMA, &doc).first() {
        return Err(fail("NF-DS-003", format!("槽位文件未过 {SLOT_SCHEMA} schema：{}（path={}）", first.message, first.path)));
    }
    Ok(Some(doc))
}

pub(crate) fn load_dataset_file(root: &Path, id: &str) -> Result<Option<(Value, String)>, CoreError> {
    if !valid_dataset_id(id) {
        return Ok(None);
    }
    let p = root.join(DATASET_DIR).join(format!("{id}.json"));
    if !p.is_file() {
        return Ok(None);
    }
    match read_json_file(&p) {
        Some(d) => Ok(Some((d, abs_rel(root, &p)))),
        None => Err(fail("NF-DS-003", format!("dataset 文件不可解析或损坏：{}", p.display()))),
    }
}

fn dataset_ref(ds: &Value) -> Value {
    json!({
        "dataset_id": ds["id"], "dataset_digest": ds["dataset_digest"], "schema_digest": ds["schema_digest"],
        "rows_digest": ds["rows_digest"], "row_count": ds["row_count"],
    })
}

fn empty_dataset_ref() -> Value {
    json!({"dataset_id": Value::Null, "dataset_digest": Value::Null, "schema_digest": Value::Null, "rows_digest": Value::Null, "row_count": Value::Null})
}

fn slot_ref(slot: &Value) -> Value {
    let did = slot.get("dataset_id").cloned().unwrap_or(Value::Null);
    if did.is_null() {
        return empty_dataset_ref();
    }
    json!({
        "dataset_id": did,
        "dataset_digest": slot.get("dataset_digest").cloned().unwrap_or(Value::Null),
        "schema_digest": slot.get("schema_digest").cloned().unwrap_or(Value::Null),
        "rows_digest": slot.get("rows_digest").cloned().unwrap_or(Value::Null),
        "row_count": Value::Null,
    })
}

fn load_bindings_for_slot(root: &Path, slot: &str) -> Vec<(Value, String)> {
    let mut out: Vec<(Value, String)> = Vec::new();
    for p in sorted_json_files(&root.join(BINDING_DIR)) {
        if let Some(doc) = read_json_file(&p) {
            if doc.get("slot").and_then(Value::as_str) == Some(slot) {
                out.push((doc, abs_rel(root, &p)));
            }
        }
    }
    out.sort_by(|a, b| a.0["id"].as_str().unwrap_or("").cmp(b.0["id"].as_str().unwrap_or("")));
    out
}

// ============================================================ reassemble core

pub(crate) fn reassemble_value(
    root: &Path,
    slot: &str,
    dataset_id: Option<&str>,
    binding_ids: Option<&[String]>,
    compare_to: Option<&str>,
) -> Result<Value, CoreError> {
    let Some(slot_doc) = load_slot_file(root, slot)? else {
        return Err(fail("NF-DS-016", format!("数据槽位 {slot} 不存在（先 nf dataset slot save）")));
    };
    let cid = slot_doc["contract_id"].as_str().unwrap_or("");
    let cver = slot_doc["contract_version"].as_str().unwrap_or("");
    let lc = load_contract_checked(root, cid, Some(cver)).map_err(|e| {
        fail(&e.code, format!("槽位 {slot} 的契约不可用：{}", e.message))
    })?;
    let pk: Vec<String> = lc.contract.get("primary_key").and_then(Value::as_array).map(|a| a.iter().filter_map(|x| x.as_str()).map(str::to_string).collect()).unwrap_or_default();
    let mut ca = analyze_contract(&lc.contract);
    ca.issues.clear();
    let cols = ca.columns.clone();
    let chosen = dataset_id
        .map(str::to_string)
        .or_else(|| slot_doc.get("dataset_id").and_then(Value::as_str).map(str::to_string))
        .ok_or_else(|| fail("NF-DS-016", format!("槽位 {slot} 还没有绑定数据集（先 nf dataset import --slot {slot}）")))?;
    let (ds, _dpath) = load_dataset_file(root, &chosen)?.ok_or_else(|| fail("NF-DS-009", format!("数据集 {chosen} 不存在")))?;
    let verify = verify_dataset_value(root, &ds, None);
    if verify["verdict"].as_str() != Some("pass") {
        let first = verify["issues"].as_array().and_then(|a| a.first()).cloned();
        let msg = first.as_ref().and_then(|v| v["message"].as_str()).unwrap_or("dataset 校验未通过");
        return Err(fail("NF-DS-023", format!("数据集 {chosen} 校验失败：{msg}（verdict={}）", verify["verdict"])));
    }
    if ds["contract_digest"].as_str() != Some(lc.contract_digest.as_str()) {
        return Err(fail("NF-DS-017", format!("数据集 {chosen} 的契约摘要与槽位 {slot} 当前契约不一致")));
    }
    let mut binding_docs: Vec<Value> = Vec::new();
    match binding_ids {
        Some(ids) => {
            for id in ids {
                let p = root.join(BINDING_DIR).join(format!("{id}.json"));
                let Some(doc) = read_json_file(&p) else {
                    return Err(fail("NF-DS-018", format!("绑定 {id} 不存在（路径 dataset-bindings/{id}.json）")));
                };
                binding_docs.push(doc);
            }
        }
        None => {
            binding_docs = load_bindings_for_slot(root, slot).into_iter().map(|(d, _)| d).collect();
        }
    }
    let has_computed_nodes = crate::computed_number::slot_has_nodes(&root, slot);
    if binding_docs.is_empty() && !has_computed_nodes {
        return Err(fail("NF-DS-018", format!("槽位 {slot} 还没有绑定（先 nf dataset bind save）")));
    }
    let mut aggregate: Vec<Value> = Vec::new();
    let mut bindings_out: Vec<Value> = Vec::new();
    let mut rendered = Map::new();
    let mut seen_refs: BTreeMap<String, String> = BTreeMap::new();
    let mut digests_for_output: Vec<Value> = Vec::new();
    for b in &binding_docs {
        let bid = b["id"].as_str().unwrap_or("").to_string();
        let an = analyze_binding(b, &cols, &pk);
        let mut bissues: Vec<Value> = an.issues.clone();
        let mut resolved = Value::Null;
        let mut bdigest = an.digest.clone().unwrap_or_default();
        if bissues.is_empty() {
            let normalized = an.normalized.clone().unwrap_or(Value::Null);
            let (res, rissues) = resolve_binding_value(&normalized, &cols, &pk, &ds);
            if !rissues.is_empty() {
                bissues.extend(rissues);
            } else {
                let tref = normalized["target"]["ref"].as_str().unwrap_or("").to_string();
                if let Some(first) = seen_refs.get(&tref) {
                    bissues.push(issue_at("NF-DS-019", format!("bindings.{bid}.target.ref"), format!("target.ref {tref:?} 已被绑定 {first} 占用（每个目标只允许一个绑定）")));
                } else {
                    seen_refs.insert(tref.clone(), bid.clone());
                    let rv = match normalized["target"]["kind"].as_str().unwrap_or("") {
                        "text" => res["text"].clone(),
                        "table" => res["table"].clone(),
                        "chart" => res["chart"].clone(),
                        _ => Value::Null,
                    };
                    rendered.insert(tref, rv);
                    resolved = res;
                }
            }
        }
        let target = if an.target.is_object() { an.target.clone() } else { b.get("target").cloned().unwrap_or(Value::Null) };
        for i in &bissues {
            let mut cp = i.clone();
            if let Some(p) = cp.get("path").and_then(Value::as_str) {
                if !p.starts_with("bindings.") && !p.starts_with("scope.") && !p.starts_with("rows[") {
                    cp["path"] = json!(format!("bindings.{bid}.{p}"));
                }
            }
            aggregate.push(cp);
        }
        if an.digest.is_some() {
            bdigest = an.digest.clone().unwrap_or_default();
        }
        bindings_out.push(json!({
            "id": bid,
            "binding_digest": if bdigest.is_empty() { Value::Null } else { json!(bdigest) },
            "target": target,
            "issues": bissues,
            "resolved": resolved,
        }));
        if let Some(d) = &an.digest {
            digests_for_output.push(json!({"id": bid, "binding_digest": d}));
        }
    }
    // V6-23：用本次重装配的数据集重算该槽位全部 computed-number（只读；失败进 issues → ok=false）。
    let computed = if has_computed_nodes {
        crate::computed_number::recompute_slot(&root, slot, &chosen)?
    } else {
        crate::computed_number::SlotRecompute::empty()
    };
    for i in &computed.issues {
        aggregate.push(i.clone());
    }
    let ok = aggregate.is_empty() && bindings_out.iter().all(|b| b["issues"].as_array().map(|a| a.is_empty()).unwrap_or(false)) && computed.all_ok;
    let dataset_digest = ds["dataset_digest"].as_str().unwrap_or("");
    let schema_digest = ds["schema_digest"].as_str().unwrap_or("");
    let rows_digest = ds["rows_digest"].as_str().unwrap_or("");
    let output_digest: Value = if ok {
        let mut body = json!({
            "schema": "nf-dataset-output/1",
            "slot": slot,
            "dataset_digest": dataset_digest,
            "schema_digest": schema_digest,
            "rows_digest": rows_digest,
            "bindings": digests_for_output,
            "rendered": Value::Object(rendered.clone()),
        });
        if !computed.entries.is_empty() {
            let cc: Vec<Value> = computed.entries.iter().map(|c| json!({
                "id": c["id"], "computed_digest": c["computed_digest"], "value_digest": c["value_digest"],
                "value": c["result"]["value"], "display": c["result"]["display"], "trace_digest": c["trace_digest"],
            })).collect();
            body["computed"] = json!(cc);
        }
        json!(digest_allow_float(&body))
    } else {
        Value::Null
    };
    let mut previous: Value = Value::Null;
    let mut same_as_previous: Value = Value::Null;
    if let Some(prev_id) = compare_to {
        if let Ok(prev) = reassemble_value(root, slot, Some(prev_id), binding_ids, None) {
            let prev_out = prev["output_digest"].clone();
            let same = prev_out.is_string() && prev_out == output_digest;
            previous = json!({
                "dataset_id": prev["dataset"]["dataset_id"],
                "dataset_digest": prev["dataset"]["dataset_digest"],
                "rows_digest": prev["dataset"]["rows_digest"],
                "output_digest": prev_out,
                "ok": prev["ok"],
            });
            same_as_previous = json!(same);
        }
    }
    let rv = json!({
        "schema": REASSEMBLE_VALUE,
        "ok": ok,
        "slot": slot,
        "dataset": {
            "dataset_id": ds["id"], "dataset_digest": ds["dataset_digest"], "schema_digest": ds["schema_digest"],
            "rows_digest": ds["rows_digest"], "row_count": ds["row_count"], "source_digest": ds["source_digest"],
            "contract_id": ds["contract_id"], "contract_version": ds["contract_version"], "contract_digest": ds["contract_digest"],
            "slot": ds["slot"],
        },
        "contract": {"id": cid, "version": cver, "contract_digest": lc.contract_digest, "schema_digest": lc.schema_digest},
        "bindings": bindings_out,
        "rendered": Value::Object(rendered),
        "computed": computed.entries.clone(),
        "output_digest": output_digest,
        "provenance": {
            "source_digest": ds["source_digest"], "dataset_digest": ds["dataset_digest"],
            "schema_digest": ds["schema_digest"], "rows_digest": ds["rows_digest"],
            "contract_digest": ds["contract_digest"], "slot": slot,
            "bindings": digests_for_output, "output_digest": output_digest,
            "chain": "source_digest -> dataset_digest -> binding_digest -> output_digest",
        },
        "previous": previous,
        "same_as_previous": same_as_previous,
        "issues": aggregate,
        "warnings": [],
    });
    ensure_schema(REASSEMBLE_SCHEMA, &rv)?;
    Ok(rv)
}

// ============================================================ swap core (preview/apply shared)

fn swap_value(root: &Path, slot: &str, new_id: &str, applied: bool) -> Result<Value, CoreError> {
    let Some(slot_doc) = load_slot_file(root, slot)? else {
        return Err(fail("NF-DS-016", format!("数据槽位 {slot} 不存在（先 nf dataset slot save）")));
    };
    let Some((new_ds, _p)) = load_dataset_file(root, new_id)? else {
        return Err(fail("NF-DS-009", format!("数据集 {new_id} 不存在")));
    };
    let mut old_ref = slot_ref(&slot_doc);
    if !old_ref["dataset_id"].is_null() {
        if let Ok(Some((ods, _))) = load_dataset_file(root, old_ref["dataset_id"].as_str().unwrap_or("")) {
            old_ref["row_count"] = ods["row_count"].clone();
        }
    }
    let mut issues: Vec<Value> = Vec::new();
    let warnings: Vec<Value> = Vec::new();
    let slot_contract = slot_doc["contract_digest"].as_str().unwrap_or("").to_string();
    let slot_schema = slot_doc["schema_digest"].as_str().unwrap_or("").to_string();
    let new_contract = new_ds["contract_digest"].as_str().unwrap_or("").to_string();
    let new_schema = new_ds["schema_digest"].as_str().unwrap_or("").to_string();
    let contract_same = slot_contract == new_contract && slot_schema == new_schema
        && new_ds["contract_id"].as_str() == slot_doc["contract_id"].as_str()
        && new_ds["contract_version"].as_str() == slot_doc["contract_version"].as_str();
    let v = verify_dataset_value(root, &new_ds, None);
    if v["verdict"].as_str() != Some("pass") {
        for i in v["issues"].as_array().cloned().unwrap_or_default() {
            issues.push(i);
        }
    }
    if !contract_same {
        let old_lc = load_contract_checked(root, slot_doc["contract_id"].as_str().unwrap_or(""), Some(slot_doc["contract_version"].as_str().unwrap_or("")));
        let old_cols: Vec<Value> = old_lc.as_ref().map(|l| l.contract["columns"].as_array().cloned().unwrap_or_default()).unwrap_or_default();
        let new_lc = load_contract_checked(root, new_ds["contract_id"].as_str().unwrap_or(""), Some(new_ds["contract_version"].as_str().unwrap_or("")));
        let new_cols: Vec<Value> = new_lc.as_ref().map(|l| l.contract["columns"].as_array().cloned().unwrap_or_default()).unwrap_or_default();
        let old_map: BTreeMap<String, Value> = old_cols.iter().filter_map(|c| c.get("name").and_then(Value::as_str).map(|n| (n.to_string(), c.clone()))).collect();
        let new_map: BTreeMap<String, Value> = new_cols.iter().filter_map(|c| c.get("name").and_then(Value::as_str).map(|n| (n.to_string(), c.clone()))).collect();
        for (n, oc) in &old_map {
            match new_map.get(n) {
                None => issues.push(issue_col("NF-DS-120", format!("columns.{n}"), n, None, None, format!("新数据契约缺少列 {n:?}（旧类型 {}），异 schema 拒绝替换", oc["type"].as_str().unwrap_or("?")))),
                Some(nc) => {
                    if nc["type"] != oc["type"] {
                        issues.push(issue_col("NF-DS-120", format!("columns.{n}"), n, None, None, format!("列 {n:?} 类型变更：{} -> {}，异 schema 拒绝替换", oc["type"].as_str().unwrap_or("?"), nc["type"].as_str().unwrap_or("?"))));
                    } else if nc.get("required") != oc.get("required") || nc.get("enum") != oc.get("enum")
                        || nc.get("minimum") != oc.get("minimum") || nc.get("maximum") != oc.get("maximum")
                        || nc.get("min_length") != oc.get("min_length") || nc.get("max_length") != oc.get("max_length")
                        || nc.get("pattern") != oc.get("pattern") || nc.get("unique") != oc.get("unique")
                    {
                        issues.push(issue_col("NF-DS-120", format!("columns.{n}"), n, None, None, format!("列 {n:?} 约束/必需性变更，异 schema 拒绝替换")));
                    }
                }
            }
        }
        for n in new_map.keys() {
            if !old_map.contains_key(n) {
                issues.push(issue_col("NF-DS-120", format!("columns.{n}"), n, None, None, format!("新数据契约多出列 {n:?}，异 schema 拒绝替换（不静默丢列）")));
            }
        }
        if issues.is_empty() {
            issues.push(issue_at("NF-DS-017", "$.slot", format!("槽位 {slot} 契约 {slot_contract} 与数据集 {new_id} 契约 {new_contract} 不一致（异 schema 拒绝替换）")));
        }
    }
    let mut bindings_out: Vec<Value> = Vec::new();
    let mut binding_digests: Vec<Value> = Vec::new();
    let doc = load_contract_checked(root, slot_doc["contract_id"].as_str().unwrap_or(""), Some(slot_doc["contract_version"].as_str().unwrap_or("")));
    if contract_same && issues.is_empty() {
        if let Ok(lc) = &doc {
            let mut ca = analyze_contract(&lc.contract);
            ca.issues.clear();
            let cols = ca.columns.clone();
            let pk: Vec<String> = lc.contract.get("primary_key").and_then(Value::as_array).map(|a| a.iter().filter_map(|x| x.as_str()).map(str::to_string).collect()).unwrap_or_default();
            for (b, _p) in load_bindings_for_slot(root, slot) {
                let bid = b["id"].as_str().unwrap_or("").to_string();
                let an = analyze_binding(&b, &cols, &pk);
                let (bissues, valid) = if !an.issues.is_empty() {
                    (an.issues.clone(), false)
                } else {
                    let normalized = an.normalized.clone().unwrap_or(Value::Null);
                    let (_res, rissues) = resolve_binding_value(&normalized, &cols, &pk, &new_ds);
                    (rissues.clone(), rissues.is_empty())
                };
                let mut marked: Vec<Value> = Vec::new();
                for i in &bissues {
                    let mut cp = i.clone();
                    if let Some(p) = cp.get("path").and_then(Value::as_str) {
                        cp["path"] = json!(format!("bindings.{bid}.{p}"));
                    }
                    marked.push(cp.clone());
                    issues.push(cp);
                }
                if !valid {
                    issues.push(issue_at("NF-DS-020", format!("bindings.{bid}"), format!("换数据被拒绝：绑定 {bid} 在新数据集 {new_id} 上无法解析（见上）")));
                }
                binding_digests.push(json!({"id": bid, "binding_digest": an.digest}));
                bindings_out.push(json!({
                    "id": bid, "binding_digest": an.digest, "target": an.target,
                    "valid": valid, "issues": marked,
                }));
            }
        }
    } else if !contract_same {
        for (b, _p) in load_bindings_for_slot(root, slot) {
            bindings_out.push(json!({
                "id": b["id"].as_str().unwrap_or(""), "binding_digest": b.get("binding_digest").cloned().unwrap_or(Value::Null),
                "target": b.get("target").cloned().unwrap_or(Value::Null), "valid": false,
                "issues": [issue_at("NF-DS-017", format!("bindings.{}", b["id"].as_str().unwrap_or("")), "契约不一致，未在新数据上解析绑定")],
            }));
        }
    }
    // V6-23：换数据前先在新数据集上重算该槽位全部 computed-number；失败 → issues + can_swap=false（拒绝换数据）。
    let mut computed = crate::computed_number::SlotRecompute::empty();
    if contract_same && issues.is_empty() && doc.is_ok() {
        match crate::computed_number::recompute_slot(&root, slot, new_id) {
            Ok(rc) => {
                for i in &rc.issues {
                    issues.push(i.clone());
                }
                computed = rc;
            }
            Err(e) => {
                let p = e.path.clone().unwrap_or_else(|| "$.computed".to_string());
                issues.push(issue_at(&e.code, p, e.message.clone()));
            }
        }
    }
    let can_swap = issues.is_empty() && contract_same;
    let swap_digest = digest_allow_float(&json!({
        "schema": "nf-dataset-swap-plan/1",
        "slot": slot,
        "old_dataset_digest": old_ref["dataset_digest"],
        "new_dataset_id": new_ds["id"],
        "new_dataset_digest": new_ds["dataset_digest"],
        "new_schema_digest": new_ds["schema_digest"],
        "new_rows_digest": new_ds["rows_digest"],
        "contract_digest": new_ds["contract_digest"],
        "bindings": binding_digests,
    }));
    let mut rv = json!({
        "schema": SWAP_VALUE,
        "ok": true,
        "can_swap": can_swap,
        "applied": applied && can_swap,
        "slot": slot,
        "old": old_ref,
        "new": dataset_ref(&new_ds),
        "contract_same": contract_same,
        "bindings": bindings_out,
        "computed": computed.entries.clone(),
        "issues": issues,
        "warnings": warnings,
        "swap_digest": swap_digest,
        "record_path": Value::Null,
    });
    if applied && can_swap {
        let at = now_iso();
        let mut slot2 = slot_doc.clone();
        let history = slot2.get("history").and_then(Value::as_array).cloned().unwrap_or_default();
        let mut hist_new: Vec<Value> = Vec::new();
        for h in history {
            hist_new.push(h);
        }
        hist_new.push(json!({
            "at": at, "by": "swap", "swap_digest": swap_digest,
            "from_dataset_id": slot_doc.get("dataset_id").cloned().unwrap_or(Value::Null),
            "from_dataset_digest": slot_doc.get("dataset_digest").cloned().unwrap_or(Value::Null),
            "to_dataset_id": new_ds["id"], "to_dataset_digest": new_ds["dataset_digest"],
        }));
        slot2["dataset_id"] = new_ds["id"].clone();
        slot2["dataset_digest"] = new_ds["dataset_digest"].clone();
        slot2["rows_digest"] = new_ds["rows_digest"].clone();
        slot2["schema_digest"] = new_ds["schema_digest"].clone();
        slot2["updated_at"] = json!(at);
        slot2["history"] = Value::Array(hist_new);
        ensure_schema(SLOT_SCHEMA, &slot2)?;
        let target = root.join(SLOT_DIR).join(format!("{slot}.json"));
        write_text_atomic(&target, &serde_json::to_string(&slot2).map_err(|e| fail("NF-DS-022", e.to_string()))?)?;
        let rec = json!({
            "schema": "nf-dataset-swap-record/1",
            "slot": slot, "swap_digest": swap_digest, "at": at,
            "old": old_ref, "new": dataset_ref(&new_ds),
            "bindings": binding_digests, "contract_digest": new_ds["contract_digest"],
            "schema_digest": new_ds["schema_digest"], "rows_digest": new_ds["rows_digest"],
        });
        let rp = format!("{SWAP_DIR}/{slot}-{}.json", &swap_digest[..16]);
        write_text_atomic(&root.join(&rp), &serde_json::to_string(&rec).map_err(|e| fail("NF-DS-022", e.to_string()))?)?;
        // V6-23：换数据成功后把 computed-number 节点更新为在新数据集上的重算结果（旧 trace 快照保留）。
        if !computed.updates.is_empty() {
            crate::computed_number::persist_updates(&root, &computed.updates)?;
        }
        rv["record_path"] = json!(rp);
    }
    ensure_schema(SWAP_SCHEMA, &rv)?;
    Ok(rv)
}

// ============================================================ ops: contract

fn op_base(action: &str, id: &str, at: &str, by: &str) -> Value {
    json!({
        "schema": OPERATION_VALUE, "action": action, "ok": true, "already": false, "id": id,
        "slot": Value::Null, "version": Value::Null, "contract_digest": Value::Null, "schema_digest": Value::Null,
        "source_digest": Value::Null, "rows_digest": Value::Null, "dataset_digest": Value::Null,
        "binding_digest": Value::Null, "output_digest": Value::Null, "row_count": Value::Null,
        "path": Value::Null, "out": Value::Null, "at": at, "by": by, "warnings": [],
    })
}

pub fn dataset_contract_validate_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let def = req_value(req, "contract")?;
    let mut out = contract_check_value(def);
    ensure_schema(CONTRACT_CHECK_SCHEMA, &out)?;
    Ok((0, out))
}

pub fn dataset_contract_register_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let (at, by) = req_at_by(req)?;
    let def = req_value(req, "contract")?;
    let an = analyze_contract(def);
    if let Some(first) = an.issues.first() {
        return Err(err_from_issue(first));
    }
    let normalized = an.normalized.clone().unwrap();
    let id = an.id.clone().unwrap();
    let version = an.version.clone().unwrap();
    let cdig = an.contract_digest.clone().unwrap();
    let sdig = an.schema_digest.clone().unwrap();
    let dir = root.join(CONTRACT_DIR).join(&id);
    let mut existing_versions: Vec<(String, Option<String>)> = Vec::new();
    for p in sorted_json_files(&dir) {
        let stem = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
        let d = read_json_file(&p).and_then(|doc| doc.get("contract_digest").and_then(Value::as_str).map(str::to_string));
        existing_versions.push((stem, d));
    }
    let mut out = op_base("register-contract", &id, &at, &by);
    out["version"] = json!(version);
    out["contract_digest"] = json!(cdig);
    out["schema_digest"] = json!(sdig);
    out["path"] = json!(format!("{CONTRACT_DIR}/{id}/{version}.json"));
    if let Some((_, Some(d))) = existing_versions.iter().find(|(v, _)| v == &version) {
        if d == &cdig {
            out["already"] = json!(true);
            ensure_schema(OPERATION_SCHEMA, &out)?;
            return Ok((0, out));
        }
        return Err(fail("NF-DS-007", format!("契约 {id}@{version} 已存在但 contract_digest 不同（已有 {d}，本次 {cdig}）；改契约请升 version")));
    }
    if let Some((maxv, _)) = existing_versions.iter().filter(|(v, _)| valid_semver(v)).max_by(|a, b| semver_key(&a.0).cmp(&semver_key(&b.0))) {
        if semver_key(&version) <= semver_key(maxv) {
            return Err(fail("NF-DS-008", format!("契约 {id} 已注册最高版本 {maxv}；新版本 {version} 必须更高")));
        }
    }
    let target = dir.join(format!("{version}.json"));
    let text = serde_json::to_string(&normalized).map_err(|e| fail("NF-DS-022", e.to_string()))?;
    write_text_atomic(&target, &text)?;
    // read back and verify digest
    match read_json_file(&target) {
        Some(back) => {
            if contract_content_digest(&back) != cdig {
                return Err(fail("NF-DS-022", "写入后复读 contract_digest 不符"));
            }
        }
        None => return Err(fail("NF-DS-022", "写入后复读失败：契约文件不可解析")),
    }
    ensure_schema(OPERATION_SCHEMA, &out)?;
    Ok((0, out))
}

pub fn dataset_contract_list_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let mut entries: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for d in sorted_subdirs(&root.join(CONTRACT_DIR)) {
        for p in sorted_json_files(&d) {
            let relp = abs_rel(&root, &p);
            let Some(doc) = read_json_file(&p) else {
                invalid.push(json!({"path": relp, "code": "NF-DS-003", "message": "契约文件不可解析"}));
                continue;
            };
            let an = analyze_contract(&doc);
            if let Some(first) = an.issues.first() {
                invalid.push(json!({"path": relp, "code": first["code"], "message": first["message"]}));
                continue;
            }
            entries.push(json!({
                "id": an.id, "version": an.version, "title": doc.get("title").cloned().unwrap_or(Value::Null),
                "contract_digest": an.contract_digest, "schema_digest": an.schema_digest,
                "column_count": an.columns.len(), "primary_key": an.primary_key, "path": relp,
            }));
        }
    }
    entries.sort_by(|a, b| (a["id"].as_str().unwrap_or(""), semver_key(a["version"].as_str().unwrap_or(""))).cmp(&(b["id"].as_str().unwrap_or(""), semver_key(b["version"].as_str().unwrap_or("")))));
    Ok((0, json!({
        "schema": "nf-dataset-contract-list/1", "root": root.display().to_string(),
        "count": entries.len(), "contracts": entries, "invalid": invalid,
    })))
}

pub fn dataset_contract_show_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let id = req_str(req, "id")?;
    let version = opt_str(req, "version")?;
    let raw = load_contract_raw(&root, id, version);
    let mut versions: Vec<String> = sorted_json_files(&root.join(CONTRACT_DIR).join(id))
        .iter()
        .filter_map(|p| p.file_stem().and_then(|x| x.to_str()).map(str::to_string))
        .filter(|s| valid_semver(s))
        .collect();
    versions.sort_by_key(|v| semver_key(v));
    let Some((doc, path)) = raw else {
        return Ok((0, json!({
            "schema": "nf-dataset-contract-show/1", "found": false, "id": id, "contract": Value::Null,
            "path": Value::Null, "contract_digest": Value::Null, "schema_digest": Value::Null,
            "versions": versions, "issues": [],
        })));
    };
    let an = analyze_contract(&doc);
    let ok = an.issues.is_empty();
    Ok((0, json!({
        "schema": "nf-dataset-contract-show/1", "found": true, "id": id,
        "contract": if ok { an.normalized.clone().unwrap_or(Value::Null) } else { Value::Null },
        "path": path, "contract_digest": an.contract_digest, "schema_digest": an.schema_digest,
        "versions": versions, "issues": an.issues,
    })))
}

// ============================================================ ops: data validate/import/show/list/verify

pub(crate) fn parse_data_req(req: &Value) -> Result<(String, String, String), CoreError> {
    let text = req_str(req, "text")?.to_string();
    let source_name_in = opt_str(req, "source_name")?.unwrap_or("").to_string();
    let name_clean = source_name_in
        .rsplit(|c| c == '/' || c == '\\')
        .next()
        .unwrap_or("")
        .to_string();
    let source_name = if name_clean.is_empty() || name_clean == "." || name_clean == ".." {
        String::new()
    } else {
        name_clean
    };
    let format = match opt_str(req, "format")? {
        Some(f) if !f.is_empty() => f.to_ascii_lowercase(),
        _ => {
            let lower = source_name.to_ascii_lowercase();
            if lower.ends_with(".csv") {
                "csv".to_string()
            } else if lower.ends_with(".json") {
                "json".to_string()
            } else {
                return Err(fail("NF-DS-029", "无法判定格式：请给 format=csv|json 或带 .csv/.json 的 source_name"));
            }
        }
    };
    if format != "csv" && format != "json" {
        return Err(fail("NF-DS-029", format!("不支持的 format：{format}（只支持 csv/json）")));
    }
    let source_name = if source_name.is_empty() {
        format!("dataset.{format}")
    } else {
        source_name
    };
    Ok((format, text, source_name))
}

pub(crate) fn contract_for_data(req: &Value) -> Result<(ContractAnalysis, LoadedContract), CoreError> {
    if let Some(def) = req.get("contract").filter(|v| v.is_object()) {
        let an = analyze_contract(def);
        if let Some(first) = an.issues.first() {
            return Err(err_from_issue(first));
        }
        let normalized = an.normalized.clone().unwrap();
        let cd = an.contract_digest.clone().unwrap();
        let sd = an.schema_digest.clone().unwrap();
        let lc = LoadedContract { contract: normalized, path: String::new(), contract_digest: cd, schema_digest: sd };
        return Ok((an, lc));
    }
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let cid = req_str(req, "contract_id")?;
    let cver = opt_str(req, "contract_version")?;
    let lc = load_contract_checked(&root, cid, cver)?;
    let an = analyze_contract(&lc.contract);
    if let Some(first) = an.issues.first() {
        return Err(err_from_issue(first));
    }
    Ok((an, lc))
}

pub fn dataset_validate_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let (format, text, source_name) = parse_data_req(req)?;
    let (an, _lc) = contract_for_data(req)?;
    let slot = opt_str(req, "slot")?;
    if let Some(s) = slot {
        if !valid_short_id(s) {
            return Err(fail("NF-DS-004", format!("slot 非法：{s:?}")));
        }
    }
    let preview = validate_data(&an.columns, &an.primary_key, &format, &text, &source_name);
    let mut out = check_value(&preview, &an, slot);
    if preview.valid && slot.is_some() {
        out["id"] = out["id"].clone();
    }
    ensure_schema(CHECK_SCHEMA, &out)?;
    Ok((0, out))
}

pub fn dataset_import_op(req: &Value) -> Result<(i32, Value), CoreError> {
    dataset_import_impl(req, None)
}

/// V6-28：带显式映射的导入复用同一实现（同一 V6-22 校验/digest/写盘/槽位/幂等逻辑）。
pub(crate) fn dataset_import_impl(
    req: &Value,
    mapped: Option<(&MappingPlan, &Value)>,
) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let (at, by) = req_at_by(req)?;
    let (format, text, source_name) = parse_data_req(req)?;
    let (an, _lc) = contract_for_data(req)?;
    let slot = req_str(req, "slot")?.to_string();
    if !valid_short_id(&slot) {
        return Err(fail("NF-DS-004", format!("slot 非法：{slot:?}（须 ^[a-z][a-z0-9_-]{{0,63}}$）")));
    }
    let preview = match mapped {
        Some((mp, _)) => validate_data_mapped(&an.columns, &an.primary_key, &format, &text, &source_name, mp),
        None => validate_data(&an.columns, &an.primary_key, &format, &text, &source_name),
    };
    if !preview.valid {
        let mut out = check_value(&preview, &an, Some(&slot));
        if out["issues"].as_array().map(|a| a.is_empty()).unwrap_or(true) {
            out["issues"] = json!([issue_at("NF-DS-023", "$", "数据集未通过契约校验")]);
        }
        if mapped.is_none() {
            ensure_schema(CHECK_SCHEMA, &out)?;
        }
        return Ok((1, out));
    }
    let ds = build_dataset(&preview, &an, &slot, &at, &by, mapped.map(|(_, ma)| ma))?;
    let id = ds["id"].as_str().unwrap_or("").to_string();
    let cdig = ds["contract_digest"].as_str().unwrap_or("").to_string();
    let sdig = ds["schema_digest"].as_str().unwrap_or("").to_string();
    let rdig = ds["rows_digest"].as_str().unwrap_or("").to_string();
    let ddig = ds["dataset_digest"].as_str().unwrap_or("").to_string();
    let row_count = ds["row_count"].as_u64().unwrap_or(0);
    // slot conflict check before any write (zero side effect)
    let existing_slot = load_slot_file(&root, &slot)?;
    if let Some(sl) = &existing_slot {
        if sl["contract_digest"].as_str() != Some(cdig.as_str()) || sl["contract_id"].as_str() != ds["contract_id"].as_str() || sl["contract_version"].as_str() != ds["contract_version"].as_str() {
            return Err(fail("NF-DS-025", format!("槽位 {slot} 已绑定契约 {}@{}（{}），新数据集契约 {}@{}（{}）不一致；要改 schema 请用新槽位或升契约后重建槽位", sl["contract_id"], sl["contract_version"], sl["contract_digest"].as_str().unwrap_or(""), ds["contract_id"], ds["contract_version"], cdig)));
        }
    }
    // existing dataset same id?
    let existing_ds = load_dataset_file(&root, &id)?;
    let mut already = false;
    if let Some((old, _)) = &existing_ds {
        if old["dataset_digest"].as_str() == Some(ddig.as_str()) {
            already = true;
        } else {
            return Err(fail("NF-DS-021", format!("数据集 id {id} 已存在但内容摘要不同（拒绝覆盖）")));
        }
    }
    let mut warnings: Vec<Value> = Vec::new();
    if !already {
        let target = root.join(DATASET_DIR).join(format!("{id}.json"));
        let text = serde_json::to_string(&ds).map_err(|e| fail("NF-DS-022", e.to_string()))?;
        write_text_atomic(&target, &text)?;
    }
    // slot: create if missing; otherwise keep existing dataset (explicit swap) and warn on difference
    match &existing_slot {
        None => {
            let slot_doc = json!({
                "schema": SLOT_VALUE, "id": slot, "title": ds["contract_id"],
                "contract_id": ds["contract_id"], "contract_version": ds["contract_version"],
                "contract_digest": cdig, "schema_digest": sdig,
                "dataset_id": id, "dataset_digest": ddig, "rows_digest": rdig,
                "required": true, "updated_at": at, "updated_by": by,
            });
            ensure_schema(SLOT_SCHEMA, &slot_doc)?;
            write_text_atomic(&root.join(SLOT_DIR).join(format!("{slot}.json")), &serde_json::to_string(&slot_doc).map_err(|e| fail("NF-DS-022", e.to_string()))?)?;
        }
        Some(sl) => {
            if sl["dataset_id"].as_str() != Some(id.as_str()) {
                let mut w = issue_full(
                    "NF-DS-121", format!("slot.{slot}"), None, None, None,
                    format!("槽位 {slot} 当前指向 {}；新数据集 {id} 已入库但未自动切换（用 nf dataset swap 显式换数据）", sl["dataset_id"].as_str().unwrap_or("null")),
                );
                w["severity"] = json!("warn");
                warnings.push(w);
            }
        }
    }
    let mut out = op_base("import-dataset", &id, &at, &by);
    out["already"] = json!(already);
    out["slot"] = json!(slot);
    out["version"] = ds["contract_version"].clone();
    out["contract_digest"] = json!(cdig);
    out["schema_digest"] = json!(sdig);
    out["source_digest"] = ds["source_digest"].clone();
    out["rows_digest"] = json!(rdig);
    out["dataset_digest"] = json!(ddig);
    out["row_count"] = json!(row_count);
    out["path"] = json!(format!("{DATASET_DIR}/{id}.json"));
    out["warnings"] = Value::Array(warnings);
    ensure_schema(OPERATION_SCHEMA, &out)?;
    Ok((0, out))
}

pub fn dataset_show_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let id = req_str(req, "id")?;
    let Some((ds, path)) = load_dataset_file(&root, id)? else {
        return Ok((0, json!({
            "schema": "nf-dataset-show/1", "found": false, "id": id, "dataset": Value::Null,
            "contract": Value::Null, "verify": Value::Null, "path": Value::Null, "issues": [],
        })));
    };
    let mut issues: Vec<Value> = Vec::new();
    let schema_bad = validate(DATASET_SCHEMA, &ds);
    if !schema_bad.is_empty() {
        issues.push(issue_at("NF-DS-003", "$", format!("dataset 文件未过 schema：{}（path={}）", schema_bad[0].message, schema_bad[0].path)));
        return Ok((0, json!({
            "schema": "nf-dataset-show/1", "found": true, "id": id, "dataset": ds, "contract": Value::Null,
            "verify": Value::Null, "path": path, "issues": issues,
        })));
    }
    let mut verify = verify_dataset_value(&root, &ds, None);
    verify["path"] = json!(path);
    let contract = load_contract_checked(&root, ds["contract_id"].as_str().unwrap_or(""), Some(ds["contract_version"].as_str().unwrap_or(""))).ok().map(|l| l.contract);
    Ok((0, json!({
        "schema": "nf-dataset-show/1", "found": true, "id": id, "dataset": ds,
        "contract": contract, "verify": verify, "path": path, "issues": issues,
    })))
}

pub fn dataset_list_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let f_slot = opt_str(req, "slot")?;
    let f_contract = opt_str(req, "contract_id")?;
    let mut entries: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for p in sorted_json_files(&root.join(DATASET_DIR)) {
        let relp = abs_rel(&root, &p);
        let Some(ds) = read_json_file(&p) else {
            invalid.push(json!({"path": relp, "code": "NF-DS-003", "message": "dataset 文件不可解析"}));
            continue;
        };
        if let Some(first) = validate(DATASET_SCHEMA, &ds).first() {
            invalid.push(json!({"path": relp, "code": "NF-DS-003", "message": format!("{}（path={}）", first.message, first.path)}));
            continue;
        }
        let verify = verify_dataset_value(&root, &ds, None);
        let slot_v = ds["slot"].as_str().unwrap_or("");
        let cid_v = ds["contract_id"].as_str().unwrap_or("");
        if let Some(f) = f_slot {
            if f != slot_v {
                continue;
            }
        }
        if let Some(f) = f_contract {
            if f != cid_v {
                continue;
            }
        }
        entries.push(json!({
            "id": ds["id"], "slot": ds["slot"], "contract_id": ds["contract_id"],
            "contract_version": ds["contract_version"], "contract_digest": ds["contract_digest"],
            "schema_digest": ds["schema_digest"], "source_digest": ds["source_digest"],
            "rows_digest": ds["rows_digest"], "dataset_digest": ds["dataset_digest"],
            "row_count": ds["row_count"], "format": ds["format"], "source_name": ds["source_name"],
            "state": verify["verdict"], "path": relp,
        }));
    }
    entries.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    Ok((0, json!({
        "schema": "nf-dataset-list/1", "root": root.display().to_string(),
        "count": entries.len(), "datasets": entries, "invalid": invalid,
    })))
}

pub fn dataset_verify_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let id = req_str(req, "id")?;
    let text = opt_str(req, "text")?;
    let Some((ds, path)) = load_dataset_file(&root, id)? else {
        let v = json!({
            "schema": VERIFY_VALUE, "ok": false, "verdict": "failed", "id": id, "path": Value::Null,
            "checks": {}, "issues": [issue_at("NF-DS-009", "$.id", format!("数据集 {id} 不存在"))],
        });
        ensure_schema(VERIFY_SCHEMA, &v)?;
        return Ok((0, v));
    };
    let mut v = verify_dataset_value(&root, &ds, text);
    v["path"] = json!(path);
    ensure_schema(VERIFY_SCHEMA, &v)?;
    Ok((0, v))
}

// ============================================================ ops: slot

pub fn dataset_slot_list_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let mut entries: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for p in sorted_json_files(&root.join(SLOT_DIR)) {
        let relp = abs_rel(&root, &p);
        let Some(doc) = read_json_file(&p) else {
            invalid.push(json!({"path": relp, "code": "NF-DS-003", "message": "槽位文件不可解析"}));
            continue;
        };
        if let Some(first) = validate(SLOT_SCHEMA, &doc).first() {
            invalid.push(json!({"path": relp, "code": "NF-DS-003", "message": format!("{}（path={}）", first.message, first.path)}));
            continue;
        }
        let bc = load_bindings_for_slot(&root, doc["id"].as_str().unwrap_or("")).len();
        let mut stale = false;
        if let Some(did) = doc["dataset_id"].as_str() {
            match load_dataset_file(&root, did) {
                Ok(Some((ds, _))) => {
                    let v = verify_dataset_value(&root, &ds, None);
                    stale = v["verdict"].as_str() != Some("pass") || ds["dataset_digest"].as_str() != doc["dataset_digest"].as_str() || ds["rows_digest"].as_str() != doc.get("rows_digest").and_then(Value::as_str);
                }
                _ => stale = true,
            }
        }
        entries.push(json!({
            "id": doc["id"], "title": doc.get("title").cloned().unwrap_or(Value::Null),
            "contract_id": doc["contract_id"], "contract_version": doc["contract_version"],
            "contract_digest": doc["contract_digest"], "schema_digest": doc["schema_digest"],
            "dataset_id": doc["dataset_id"], "dataset_digest": doc["dataset_digest"],
            "rows_digest": doc.get("rows_digest").cloned().unwrap_or(Value::Null),
            "binding_count": bc, "stale": stale, "path": relp,
        }));
    }
    entries.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    Ok((0, json!({
        "schema": "nf-dataset-slot-list/1", "root": root.display().to_string(),
        "count": entries.len(), "slots": entries, "invalid": invalid,
    })))
}

pub fn dataset_slot_show_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let slot = req_str(req, "slot")?;
    let doc = load_slot_file(&root, slot)?;
    match doc {
        None => Ok((0, json!({
            "schema": "nf-dataset-slot-show/1", "found": false, "slot": slot, "slot_doc": Value::Null,
            "bindings": [], "path": Value::Null, "issues": [],
        }))),
        Some(d) => {
            let bindings: Vec<Value> = load_bindings_for_slot(&root, slot).into_iter().map(|(b, _)| json!({
                "id": b["id"], "target": b.get("target").cloned().unwrap_or(Value::Null), "binding_digest": b.get("binding_digest").cloned().unwrap_or(Value::Null),
            })).collect();
            Ok((0, json!({
                "schema": "nf-dataset-slot-show/1", "found": true, "slot": slot, "slot_doc": d,
                "bindings": bindings, "path": format!("{SLOT_DIR}/{slot}.json"), "issues": [],
            })))
        }
    }
}

pub fn dataset_slot_save_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let (at, by) = req_at_by(req)?;
    let slot = req_str(req, "slot")?.to_string();
    if !valid_short_id(&slot) {
        return Err(fail("NF-DS-004", format!("slot 非法：{slot:?}")));
    }
    let contract_id = req_str(req, "contract_id")?.to_string();
    let contract_version = opt_str(req, "contract_version")?;
    let lc = load_contract_checked(&root, &contract_id, contract_version)?;
    let existing = load_slot_file(&root, &slot)?;
    if let Some(sl) = &existing {
        if sl["contract_digest"].as_str() != Some(lc.contract_digest.as_str()) {
            return Err(fail("NF-DS-025", format!("槽位 {slot} 已指向契约摘要 {}；槽位不能静默改契约（改 schema 请用新槽位 id）", sl["contract_digest"].as_str().unwrap_or(""))));
        }
    }
    let dataset_id_req = opt_str(req, "dataset_id")?.filter(|s| !s.is_empty()).map(str::to_string);
    let final_dataset_id: Option<String> = match &dataset_id_req {
        Some(id) => Some(id.clone()),
        None => existing.as_ref().and_then(|s| s.get("dataset_id").and_then(Value::as_str).map(str::to_string)),
    };
    if let (Some(old), Some(new)) = (existing.as_ref().and_then(|s| s.get("dataset_id").and_then(Value::as_str)), dataset_id_req.as_deref()) {
        if old != new {
            return Err(fail("NF-DS-021", format!("槽位 {slot} 已有数据集 {old}；换数据请用 nf dataset swap preview/apply（同 schema + 绑定校验 + 保留旧数据）")));
        }
    }
    let mut ds_opt: Option<Value> = None;
    if let Some(did) = &final_dataset_id {
        let Some((ds, _)) = load_dataset_file(&root, did)? else {
            return Err(fail("NF-DS-009", format!("数据集 {did} 不存在")));
        };
        let v = verify_dataset_value(&root, &ds, None);
        if v["verdict"].as_str() != Some("pass") {
            let msg = v["issues"].as_array().and_then(|a| a.first()).and_then(|i| i["message"].as_str()).unwrap_or("校验失败");
            return Err(fail("NF-DS-023", format!("数据集 {did} 校验失败：{msg}")));
        }
        if ds["contract_digest"].as_str() != Some(lc.contract_digest.as_str()) || ds["schema_digest"].as_str() != Some(lc.schema_digest.as_str()) {
            return Err(fail("NF-DS-017", format!("数据集 {did} 的契约摘要与槽位契约 {contract_id}@{} 不一致", lc.contract["version"].as_str().unwrap_or(""))));
        }
        ds_opt = Some(ds);
    }
    let mut doc = existing.clone().unwrap_or_else(|| json!({
        "schema": SLOT_VALUE, "id": slot, "contract_id": contract_id,
        "contract_version": lc.contract["version"].clone(), "contract_digest": lc.contract_digest,
        "schema_digest": lc.schema_digest, "dataset_id": Value::Null, "dataset_digest": Value::Null,
        "rows_digest": Value::Null, "required": true, "updated_at": at, "updated_by": by,
    }));
    if let Some(t) = opt_str(req, "title")? {
        doc["title"] = json!(t);
    } else if doc.get("title").is_none() || doc["title"].is_null() {
        doc["title"] = lc.contract.get("title").cloned().unwrap_or_else(|| json!(slot));
    }
    if let Some(r) = req.get("required") {
        match r.as_bool() {
            Some(b) => doc["required"] = json!(b),
            None => return Err(fail("NF-DS-029", "required 必须是 boolean")),
        }
    }
    if let Some(ds) = &ds_opt {
        doc["dataset_id"] = ds["id"].clone();
        doc["dataset_digest"] = ds["dataset_digest"].clone();
        doc["rows_digest"] = ds["rows_digest"].clone();
    }
    let changed = existing.as_ref().map(|e| e != &doc).unwrap_or(true);
    if changed {
        doc["updated_at"] = json!(at);
        doc["updated_by"] = json!(by);
        ensure_schema(SLOT_SCHEMA, &doc)?;
        write_text_atomic(&root.join(SLOT_DIR).join(format!("{slot}.json")), &serde_json::to_string(&doc).map_err(|e| fail("NF-DS-022", e.to_string()))?)?;
    }
    let mut out = op_base("save-slot", &slot, &at, &by);
    out["already"] = json!(!changed && existing.is_some());
    out["slot"] = json!(slot);
    out["version"] = doc["contract_version"].clone();
    out["contract_digest"] = doc["contract_digest"].clone();
    out["schema_digest"] = doc["schema_digest"].clone();
    out["dataset_digest"] = doc["dataset_digest"].clone();
    out["rows_digest"] = doc["rows_digest"].clone();
    out["row_count"] = ds_opt.as_ref().map(|d| d["row_count"].clone()).unwrap_or(Value::Null);
    out["path"] = json!(format!("{SLOT_DIR}/{slot}.json"));
    ensure_schema(OPERATION_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ ops: binding

fn run_binding_check(root: &Path, binding: &Value, dataset_override: Option<&str>) -> Result<Value, CoreError> {
    let slot_name = binding.get("slot").and_then(Value::as_str).unwrap_or("").to_string();
    let bind_id = binding.get("id").and_then(Value::as_str);
    let Some(slot) = load_slot_file(root, &slot_name)? else {
        return Ok(binding_check_invalid(
            &slot_name, bind_id, None,
            vec![issue_at("NF-DS-016", "$.slot", format!("槽位 {slot_name} 不存在（先 nf dataset slot save / import）"))],
        ));
    };
    let lc = load_contract_checked(root, slot["contract_id"].as_str().unwrap_or(""), Some(slot["contract_version"].as_str().unwrap_or("")))?;
    let ca = analyze_contract(&lc.contract);
    let cols = ca.columns.clone();
    let pk = ca.primary_key.clone();
    let an = analyze_binding(binding, &cols, &pk);
    let mut issues: Vec<Value> = an.issues.clone();
    let mut chosen: Option<Value> = None;
    let dsid: Option<String> = dataset_override.map(str::to_string).or_else(|| slot.get("dataset_id").and_then(Value::as_str).map(str::to_string));
    if let Some(did) = dsid.clone() {
        match load_dataset_file(root, &did)? {
            None => issues.push(issue_at("NF-DS-009", "dataset_id", format!("数据集 {did} 不存在"))),
            Some((ds, _)) => {
                let v = verify_dataset_value(root, &ds, None);
                if v["verdict"].as_str() != Some("pass") {
                    let msg = v["issues"].as_array().and_then(|a| a.first()).and_then(|i| i["message"].as_str()).unwrap_or("校验失败").to_string();
                    issues.push(issue_at("NF-DS-023", "dataset_id", format!("数据集 {did} 校验失败：{msg}")));
                } else if ds["contract_digest"].as_str() != Some(lc.contract_digest.as_str()) {
                    issues.push(issue_at("NF-DS-017", "dataset_id", format!("数据集 {did} 的契约摘要与槽位契约不一致")));
                } else {
                    chosen = Some(ds);
                }
            }
        }
    }
    let mut resolved = Value::Null;
    let mut row_count: Value = Value::Null;
    if issues.is_empty() {
        if let (Some(norm), Some(ds)) = (an.normalized.clone(), chosen.as_ref()) {
            let (res, rissues) = resolve_binding_value(&norm, &cols, &pk, ds);
            issues.extend(rissues);
            if issues.is_empty() {
                row_count = res["row_count"].clone();
                resolved = res;
            }
        }
    }
    let valid = issues.is_empty();
    let out = json!({
        "schema": BINDING_CHECK_VALUE,
        "valid": valid,
        "slot": slot_name,
        "binding_id": an.id,
        "binding_digest": an.digest,
        "target": if an.target.is_object() { an.target.clone() } else { Value::Null },
        "columns": an.columns,
        "row_count": row_count,
        "dataset_id": dsid,
        "dataset_digest": chosen.as_ref().map(|d| d["dataset_digest"].clone()).unwrap_or(Value::Null),
        "binding": an.normalized,
        "issues": issues,
        "resolved": resolved,
    });
    ensure_schema(BINDING_CHECK_SCHEMA, &out)?;
    Ok(out)
}

pub fn dataset_binding_validate_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let binding = req_value(req, "binding")?;
    let override_id = opt_str(req, "dataset_id")?.filter(|s| !s.is_empty());
    let out = run_binding_check(&root, binding, override_id)?;
    Ok((0, out))
}

pub fn dataset_binding_save_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let (at, by) = req_at_by(req)?;
    let binding = req_value(req, "binding")?;
    let out = run_binding_check(&root, binding, None)?;
    if out["valid"].as_bool() != Some(true) {
        return Ok((1, out));
    }
    let bid = out["binding_id"].as_str().unwrap_or("").to_string();
    let bdig = out["binding_digest"].as_str().unwrap_or("").to_string();
    let mut normalized = out["binding"].clone();
    if out["resolved"].is_object() {
        normalized["sample_rendering"] = out["resolved"].clone();
    }
    let target = root.join(BINDING_DIR).join(format!("{bid}.json"));
    let mut already = false;
    if target.is_file() {
        let Some(old) = read_json_file(&target) else {
            return Err(fail("NF-DS-003", format!("已有绑定文件不可解析：{}", target.display())));
        };
        if old.get("binding_digest").and_then(Value::as_str) == Some(bdig.as_str()) {
            already = true;
        } else {
            return Err(fail("NF-DS-021", format!("绑定 {bid} 已存在且内容摘要不同（已有 {}，本次 {bdig}）；改绑定请用新 id 或删除旧文件", old.get("binding_digest").and_then(Value::as_str).unwrap_or(""))));
        }
    }
    if !already {
        write_text_atomic(&target, &serde_json::to_string(&normalized).map_err(|e| fail("NF-DS-022", e.to_string()))?)?;
    }
    let mut op = op_base("save-binding", &bid, &at, &by);
    op["already"] = json!(already);
    op["slot"] = out["slot"].clone();
    op["binding_digest"] = json!(bdig);
    op["row_count"] = out["row_count"].clone();
    op["path"] = json!(format!("{BINDING_DIR}/{bid}.json"));
    ensure_schema(OPERATION_SCHEMA, &op)?;
    Ok((0, op))
}

pub fn dataset_binding_list_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let f_slot = opt_str(req, "slot")?;
    let mut entries: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for p in sorted_json_files(&root.join(BINDING_DIR)) {
        let relp = abs_rel(&root, &p);
        let Some(doc) = read_json_file(&p) else {
            invalid.push(json!({"path": relp, "code": "NF-DS-003", "message": "绑定文件不可解析"}));
            continue;
        };
        if let Some(f) = f_slot {
            if doc.get("slot").and_then(Value::as_str) != Some(f) {
                continue;
            }
        }
        entries.push(json!({
            "id": doc.get("id").cloned().unwrap_or(Value::Null),
            "slot": doc.get("slot").cloned().unwrap_or(Value::Null),
            "target": doc.get("target").cloned().unwrap_or(Value::Null),
            "binding_digest": doc.get("binding_digest").cloned().unwrap_or(Value::Null),
            "path": relp,
        }));
    }
    entries.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    Ok((0, json!({
        "schema": "nf-dataset-binding-list/1", "root": root.display().to_string(),
        "count": entries.len(), "bindings": entries, "invalid": invalid,
    })))
}

pub fn dataset_binding_show_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let id = req_str(req, "id")?;
    if !valid_short_id(id) {
        return Err(fail("NF-DS-004", format!("binding id 非法：{id:?}")));
    }
    let p = root.join(BINDING_DIR).join(format!("{id}.json"));
    match read_json_file(&p) {
        Some(doc) => Ok((0, json!({
            "schema": "nf-dataset-binding-show/1", "found": true, "id": id, "binding": doc,
            "path": format!("{BINDING_DIR}/{id}.json"), "issues": [],
        }))),
        None if !p.is_file() => Ok((0, json!({
            "schema": "nf-dataset-binding-show/1", "found": false, "id": id, "binding": Value::Null,
            "path": Value::Null, "issues": [],
        }))),
        None => {
            let v = json!({
                "schema": "nf-dataset-binding-show/1", "found": true, "id": id, "binding": Value::Null,
                "path": format!("{BINDING_DIR}/{id}.json"),
                "issues": [issue_at("NF-DS-003", "$", "绑定文件不可解析或损坏")],
            });
            Ok((0, v))
        }
    }
}

// ============================================================ ops: swap

pub fn dataset_swap_preview_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let slot = req_str(req, "slot")?;
    let dataset_id = req_str(req, "dataset_id")?;
    let rv = swap_value(&root, slot, dataset_id, false)?;
    Ok((0, rv))
}

pub fn dataset_swap_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let (at, by) = req_at_by(req)?;
    let slot = req_str(req, "slot")?.to_string();
    let dataset_id = req_str(req, "dataset_id")?.to_string();
    let existing = load_slot_file(&root, &slot)?;
    if let Some(sl) = &existing {
        if sl["dataset_id"].as_str() == Some(dataset_id.as_str()) {
            let (new_ds, _) = load_dataset_file(&root, &dataset_id)?.ok_or_else(|| fail("NF-DS-009", format!("数据集 {dataset_id} 不存在")))?;
            let mut op = op_base("swap", format!("dsw_{}", &new_ds["dataset_digest"].as_str().unwrap_or("")[..16]).as_str(), &at, &by);
            op["already"] = json!(true);
            op["slot"] = json!(slot);
            op["version"] = new_ds["contract_version"].clone();
            op["contract_digest"] = new_ds["contract_digest"].clone();
            op["schema_digest"] = new_ds["schema_digest"].clone();
            op["rows_digest"] = new_ds["rows_digest"].clone();
            op["dataset_digest"] = new_ds["dataset_digest"].clone();
            op["row_count"] = new_ds["row_count"].clone();
            ensure_schema(OPERATION_SCHEMA, &op)?;
            return Ok((0, op));
        }
    }
    let (new_ds, _) = load_dataset_file(&root, &dataset_id)?.ok_or_else(|| fail("NF-DS-009", format!("数据集 {dataset_id} 不存在")))?;
    let rv = swap_value(&root, &slot, &dataset_id, true)?;
    if rv["can_swap"].as_bool() != Some(true) {
        return Ok((1, rv));
    }
    let swap_digest = rv["swap_digest"].as_str().unwrap_or("");
    let swap_id = format!("dsw_{}", &swap_digest[..swap_digest.len().min(16)]);
    let mut op = op_base("swap", &swap_id, &at, &by);
    op["already"] = json!(false);
    op["slot"] = json!(slot);
    op["version"] = new_ds["contract_version"].clone();
    op["contract_digest"] = new_ds["contract_digest"].clone();
    op["schema_digest"] = new_ds["schema_digest"].clone();
    op["rows_digest"] = new_ds["rows_digest"].clone();
    op["dataset_digest"] = new_ds["dataset_digest"].clone();
    op["row_count"] = new_ds["row_count"].clone();
    op["path"] = rv["record_path"].clone();
    op["warnings"] = rv["warnings"].clone();
    ensure_schema(OPERATION_SCHEMA, &op)?;
    Ok((0, op))
}

// ============================================================ ops: reassemble / output save / output show

fn parse_binding_ids(req: &Value) -> Result<Option<Vec<String>>, CoreError> {
    match req.get("binding_ids") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::Array(a)) => {
            let mut out: Vec<String> = Vec::new();
            for x in a {
                match x.as_str() {
                    Some(s) if valid_short_id(s) => out.push(s.to_string()),
                    _ => return Err(usage("binding_ids 必须是 binding id 字符串数组")),
                }
            }
            Ok(Some(out))
        }
        Some(_) => Err(usage("binding_ids 必须是数组")),
    }
}

pub fn dataset_reassemble_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let slot = req_str(req, "slot")?;
    let dataset_id = opt_str(req, "dataset_id")?.filter(|s| !s.is_empty());
    let compare_to = opt_str(req, "compare_to_dataset_id")?.filter(|s| !s.is_empty());
    let binding_ids = parse_binding_ids(req)?;
    let rv = reassemble_value(&root, slot, dataset_id, binding_ids.as_deref(), compare_to)?;
    if rv["ok"].as_bool() == Some(true) {
        Ok((0, rv))
    } else {
        Ok((1, rv))
    }
}

pub fn dataset_output_save_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let (at, by) = req_at_by(req)?;
    let slot = req_str(req, "slot")?.to_string();
    let dataset_id = opt_str(req, "dataset_id")?.filter(|s| !s.is_empty());
    let binding_ids = parse_binding_ids(req)?;
    let out_rel = opt_str(req, "out")?.filter(|s| !s.is_empty()).map(str::to_string);
    let rv = reassemble_value(&root, &slot, dataset_id, binding_ids.as_deref(), None)?;
    if rv["ok"].as_bool() != Some(true) {
        return Ok((1, rv));
    }
    let output_digest = rv["output_digest"].as_str().unwrap_or("").to_string();
    let rec = json!({
        "schema": "nf-dataset-output/1",
        "output_digest": output_digest,
        "slot": slot,
        "dataset": rv["dataset"].clone(),
        "contract": rv["contract"].clone(),
        "provenance": rv["provenance"].clone(),
        "bindings": rv["bindings"].as_array().map(|a| a.iter().map(|b| json!({"id": b["id"], "binding_digest": b["binding_digest"], "target": b["target"]})).collect::<Vec<_>>()).unwrap_or_default(),
        "rendered": rv["rendered"].clone(),
        "computed": rv["computed"].clone(),
        "created_at": at,
        "created_by": by,
    });
    let rel = format!("{OUTPUT_DIR}/{output_digest}.json");
    let path = root.join(&rel);
    let already = path.is_file();
    if !already {
        write_text_atomic(&path, &serde_json::to_string(&rec).map_err(|e| fail("NF-DS-022", e.to_string()))?)?;
    }
    let mut out_written: Value = Value::Null;
    if let Some(out) = &out_rel {
        let target = rel_file(&root, out)?;
        let rendered_doc = json!({
            "schema": "nf-dataset-rendered/1",
            "slot": slot,
            "output_digest": output_digest,
            "dataset_digest": rv["dataset"]["dataset_digest"],
            "rows_digest": rv["dataset"]["rows_digest"],
            "schema_digest": rv["dataset"]["schema_digest"],
            "rendered": rv["rendered"],
            "computed": rv["computed"],
        });
        let text = serde_json::to_string_pretty(&rendered_doc).map_err(|e| fail("NF-DS-022", e.to_string()))?;
        if target.is_file() {
            match fs::read_to_string(&target) {
                Ok(old) if old == text => {}
                Ok(_) => return Err(fail("NF-DS-021", format!("输出路径 {out} 已有不同内容，拒绝覆盖；换新路径或先确认内容")),),
                Err(e) => return Err(fail("NF-DS-022", format!("读取已有输出 {out} 失败：{e}"))),
            }
        } else {
            write_text_atomic(&target, &format!("{text}\n"))?;
        }
        out_written = json!(out);
    }
    // V6-24：登记该槽位当前 dataset output head（stale 检查只看 head；旧 output 仍按原 digest 保留可读）。
    crate::data_stale::register_slot_output_head(&root, &slot, &output_digest);
    let mut op = op_base("save-output", &output_digest, &at, &by);
    op["already"] = json!(already);
    op["slot"] = json!(slot);
    op["version"] = rv["contract"]["version"].clone();
    op["contract_digest"] = rv["contract"]["contract_digest"].clone();
    op["schema_digest"] = rv["dataset"]["schema_digest"].clone();
    op["rows_digest"] = rv["dataset"]["rows_digest"].clone();
    op["dataset_digest"] = rv["dataset"]["dataset_digest"].clone();
    op["output_digest"] = json!(output_digest);
    op["row_count"] = rv["dataset"]["row_count"].clone();
    op["path"] = json!(rel);
    op["out"] = out_written;
    ensure_schema(OPERATION_SCHEMA, &op)?;
    Ok((0, op))
}

pub fn dataset_output_show_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let od = req_str(req, "output_digest")?;
    if !is_hex64(od) {
        return Err(fail("NF-DS-029", format!("output_digest 必须是 64 位小写 hex：{od:?}")));
    }
    let rel = format!("{OUTPUT_DIR}/{od}.json");
    let p = root.join(&rel);
    match read_json_file(&p) {
        Some(doc) => Ok((0, json!({
            "schema": "nf-dataset-output-show/1", "found": true, "output_digest": od,
            "output": doc, "path": rel, "issues": [],
        }))),
        None if !p.is_file() => Ok((0, json!({
            "schema": "nf-dataset-output-show/1", "found": false, "output_digest": od,
            "output": Value::Null, "path": Value::Null, "issues": [],
        }))),
        None => Ok((0, json!({
            "schema": "nf-dataset-output-show/1", "found": true, "output_digest": od,
            "output": Value::Null, "path": rel,
            "issues": [issue_at("NF-DS-003", "$", "输出记录不可解析或损坏")],
        }))),
    }
}

// ============================================================ ops: manifest / order view

pub fn dataset_manifest_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let mut contracts: Vec<Value> = Vec::new();
    let mut datasets: Vec<Value> = Vec::new();
    let mut slots: Vec<Value> = Vec::new();
    let mut bindings: Vec<Value> = Vec::new();
    let mut outputs: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for d in sorted_subdirs(&root.join(CONTRACT_DIR)) {
        for p in sorted_json_files(&d) {
            let relp = abs_rel(&root, &p);
            let Some(doc) = read_json_file(&p) else {
                invalid.push(json!({"kind": "contract", "path": relp, "code": "NF-DS-003", "message": "契约文件不可解析"}));
                continue;
            };
            let an = analyze_contract(&doc);
            if let Some(first) = an.issues.first() {
                invalid.push(json!({"kind": "contract", "path": relp, "code": first["code"], "message": first["message"]}));
                continue;
            }
            contracts.push(json!({
                "id": an.id, "version": an.version, "title": doc.get("title").cloned().unwrap_or(Value::Null),
                "contract_digest": an.contract_digest, "schema_digest": an.schema_digest,
                "column_count": an.columns.len(), "primary_key": an.primary_key, "path": relp,
            }));
        }
    }
    contracts.sort_by(|a, b| (a["id"].as_str().unwrap_or(""), semver_key(a["version"].as_str().unwrap_or(""))).cmp(&(b["id"].as_str().unwrap_or(""), semver_key(b["version"].as_str().unwrap_or("")))));
    for p in sorted_json_files(&root.join(DATASET_DIR)) {
        let relp = abs_rel(&root, &p);
        let Some(ds) = read_json_file(&p) else {
            invalid.push(json!({"kind": "dataset", "path": relp, "code": "NF-DS-003", "message": "dataset 文件不可解析"}));
            continue;
        };
        if let Some(first) = validate(DATASET_SCHEMA, &ds).first() {
            invalid.push(json!({"kind": "dataset", "path": relp, "code": "NF-DS-003", "message": format!("{}（path={}）", first.message, first.path)}));
            continue;
        }
        let v = verify_dataset_value(&root, &ds, None);
        if v["verdict"].as_str() != Some("pass") {
            invalid.push(json!({"kind": "dataset", "path": relp, "code": "NF-DS-010", "message": format!("dataset {} 摘要复核未过（{}）", ds["id"].as_str().unwrap_or(""), v["verdict"].as_str().unwrap_or(""))}));
        }
        datasets.push(json!({
            "id": ds["id"], "slot": ds["slot"], "contract_id": ds["contract_id"],
            "contract_version": ds["contract_version"], "contract_digest": ds["contract_digest"],
            "schema_digest": ds["schema_digest"], "source_digest": ds["source_digest"],
            "rows_digest": ds["rows_digest"], "dataset_digest": ds["dataset_digest"],
            "row_count": ds["row_count"], "format": ds["format"], "source_name": ds["source_name"],
            "state": v["verdict"], "path": relp,
        }));
    }
    datasets.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    for p in sorted_json_files(&root.join(BINDING_DIR)) {
        let relp = abs_rel(&root, &p);
        let Some(doc) = read_json_file(&p) else {
            invalid.push(json!({"kind": "binding", "path": relp, "code": "NF-DS-003", "message": "绑定文件不可解析"}));
            continue;
        };
        bindings.push(json!({
            "id": doc.get("id").cloned().unwrap_or(Value::Null),
            "slot": doc.get("slot").cloned().unwrap_or(Value::Null),
            "target": doc.get("target").cloned().unwrap_or(Value::Null),
            "binding_digest": doc.get("binding_digest").cloned().unwrap_or(Value::Null),
            "path": relp,
        }));
    }
    bindings.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    for p in sorted_json_files(&root.join(SLOT_DIR)) {
        let relp = abs_rel(&root, &p);
        let Some(doc) = read_json_file(&p) else {
            invalid.push(json!({"kind": "slot", "path": relp, "code": "NF-DS-003", "message": "槽位文件不可解析"}));
            continue;
        };
        if let Some(first) = validate(SLOT_SCHEMA, &doc).first() {
            invalid.push(json!({"kind": "slot", "path": relp, "code": "NF-DS-003", "message": format!("{}（path={}）", first.message, first.path)}));
            continue;
        }
        let sid = doc["id"].as_str().unwrap_or("");
        let mut dataset_state = "n/a".to_string();
        let mut stale = false;
        if let Some(did) = doc["dataset_id"].as_str() {
            match datasets.iter().find(|d| d["id"].as_str() == Some(did)) {
                None => {
                    dataset_state = "missing".to_string();
                    stale = true;
                }
                Some(d) => {
                    dataset_state = d["state"].as_str().unwrap_or("failed").to_string();
                    stale = dataset_state != "pass"
                        || d["dataset_digest"].as_str() != doc["dataset_digest"].as_str()
                        || d.get("rows_digest").and_then(Value::as_str) != doc.get("rows_digest").and_then(Value::as_str);
                }
            }
        }
        let bc = bindings.iter().filter(|b| b["slot"].as_str() == Some(sid)).count();
        slots.push(json!({
            "id": sid, "title": doc.get("title").cloned().unwrap_or(Value::Null),
            "contract_id": doc["contract_id"], "contract_version": doc["contract_version"],
            "contract_digest": doc["contract_digest"], "schema_digest": doc["schema_digest"],
            "dataset_id": doc["dataset_id"], "dataset_digest": doc["dataset_digest"],
            "rows_digest": doc.get("rows_digest").cloned().unwrap_or(Value::Null),
            "dataset_state": dataset_state, "bindings": bc, "binding_state": if bc > 0 { "present" } else { "n/a" },
            "stale": stale, "path": relp,
        }));
    }
    slots.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    for p in sorted_json_files(&root.join(OUTPUT_DIR)) {
        let relp = abs_rel(&root, &p);
        let Some(doc) = read_json_file(&p) else {
            invalid.push(json!({"kind": "output", "path": relp, "code": "NF-DS-003", "message": "输出记录不可解析"}));
            continue;
        };
        outputs.push(json!({
            "output_digest": doc.get("output_digest").cloned().unwrap_or(Value::Null),
            "slot": doc.get("slot").cloned().unwrap_or(Value::Null),
            "dataset_digest": doc.get("dataset").and_then(|d| d.get("dataset_digest")).cloned().unwrap_or(Value::Null),
            "rows_digest": doc.get("dataset").and_then(|d| d.get("rows_digest")).cloned().unwrap_or(Value::Null),
            "schema_digest": doc.get("dataset").and_then(|d| d.get("schema_digest")).cloned().unwrap_or(Value::Null),
            "created_at": doc.get("created_at").cloned().unwrap_or(Value::Null),
            "created_by": doc.get("created_by").cloned().unwrap_or(Value::Null),
            "path": relp,
        }));
    }
    outputs.sort_by(|a, b| a["output_digest"].as_str().unwrap_or("").cmp(b["output_digest"].as_str().unwrap_or("")));
    let miss = json!({
        "contracts": contracts.is_empty(),
        "datasets": datasets.is_empty(),
        "slots": slots.is_empty(),
        "bindings": bindings.is_empty(),
        "outputs": outputs.is_empty(),
        "note": "n/a：空类别在对应数组为 []；槽位无数据集时 dataset_id/dataset_digest/rows_digest=null 且 dataset_state=n/a；槽位无绑定 binding_state=n/a；order 非 dataset 输入在 dataset-order-view 中为 null + note=n/a。",
    });
    let manifest_digest = digest_allow_float(&json!({
        "schema": "nf-dataset-manifest-digest/1",
        "contracts": contracts, "datasets": datasets, "slots": slots,
        "bindings": bindings, "outputs": outputs, "invalid": invalid,
    }));
    let count = contracts.len() + datasets.len() + slots.len() + bindings.len() + outputs.len();
    let out = json!({
        "schema": MANIFEST_VALUE,
        "root": root.display().to_string(),
        "count": count,
        "contracts": contracts, "datasets": datasets, "slots": slots,
        "bindings": bindings, "outputs": outputs, "invalid": invalid,
        "missing": miss, "manifest_digest": manifest_digest,
    });
    ensure_schema(MANIFEST_SCHEMA, &out)?;
    Ok((0, out))
}

pub fn dataset_order_view_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let order = req_value(req, "order")?;
    let inputs = order.get("inputs").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut entries: Vec<Value> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    let mut n_ok = 0usize;
    let mut n_missing = 0usize;
    let mut n_failed = 0usize;
    let mut n_mismatch = 0usize;
    let mut n_na = 0usize;
    for (i, inp) in inputs.iter().enumerate() {
        let slot = inp.get("slot").and_then(Value::as_str).unwrap_or("").to_string();
        let kind = inp.get("kind").and_then(Value::as_str).unwrap_or("").to_string();
        let uri = inp.get("uri").cloned().unwrap_or(Value::Null);
        let digest = inp.get("digest").cloned().unwrap_or(Value::Null);
        if kind != "dataset" {
            n_na += 1;
            entries.push(json!({
                "slot": slot, "kind": kind, "status": "n/a", "uri": uri, "input_digest": digest,
                "dataset_id": Value::Null, "dataset_digest": Value::Null, "schema_digest": Value::Null,
                "rows_digest": Value::Null, "row_count": Value::Null, "contract_id": Value::Null,
                "contract_version": Value::Null, "contract_digest": Value::Null,
                "note": "n/a（kind != dataset）", "issues": [],
            }));
            continue;
        }
        let mut ds_opt: Option<Value> = None;
        if let Some(u) = uri.as_str() {
            let id_opt = u.strip_prefix("nf://dataset/").or_else(|| if valid_dataset_id(u) { Some(u) } else { None });
            if let Some(id) = id_opt {
                ds_opt = load_dataset_file(&root, id)?.map(|(d, _)| d);
            }
        }
        if ds_opt.is_none() {
            if let Some(dg) = digest.as_str() {
                for p in sorted_json_files(&root.join(DATASET_DIR)) {
                    if let Some(doc) = read_json_file(&p) {
                        if doc["dataset_digest"].as_str() == Some(dg) {
                            ds_opt = Some(doc);
                            break;
                        }
                    }
                }
            }
        }
        let Some(ds) = ds_opt else {
            n_missing += 1;
            let iss = issue_at(
                "NF-DS-024", format!("$.order.inputs[{i}]"),
                format!("order input(kind=dataset) slot={slot} 找不到数据集（uri={} digest={}）；先 dataset import --slot {slot}", uri, digest),
            );
            issues.push(iss.clone());
            entries.push(json!({
                "slot": slot, "kind": kind, "status": "missing", "uri": uri, "input_digest": digest,
                "dataset_id": Value::Null, "dataset_digest": Value::Null, "schema_digest": Value::Null,
                "rows_digest": Value::Null, "row_count": Value::Null, "contract_id": Value::Null,
                "contract_version": Value::Null, "contract_digest": Value::Null,
                "note": "缺 dataset listing", "issues": [iss],
            }));
            continue;
        };
        let v = verify_dataset_value(&root, &ds, None);
        let mut st = "ok";
        let mut eissues: Vec<Value> = Vec::new();
        if v["verdict"].as_str() != Some("pass") {
            st = "failed";
            n_failed += 1;
            let msg = v["issues"].as_array().and_then(|a| a.first()).and_then(|x| x["message"].as_str()).unwrap_or("dataset 校验失败").to_string();
            let iss = issue_at("NF-DS-024", format!("$.order.inputs[{i}]"), format!("order input slot={slot} 指向的数据集 {} 校验失败：{msg}", ds["id"].as_str().unwrap_or("")));
            issues.push(iss.clone());
            eissues.push(iss);
        } else if digest.as_str() != ds["dataset_digest"].as_str() {
            st = "digest_mismatch";
            n_mismatch += 1;
            let iss = issue_at(
                "NF-DS-024", format!("$.order.inputs[{i}].digest"),
                format!("order input slot={slot} digest {} 与数据集 {} 的 dataset_digest {} 不一致（不把旧 digest 当新数据）", digest, ds["id"].as_str().unwrap_or(""), ds["dataset_digest"].as_str().unwrap_or("")),
            );
            issues.push(iss.clone());
            eissues.push(iss);
        } else {
            n_ok += 1;
        }
        entries.push(json!({
            "slot": slot, "kind": kind, "status": st, "uri": uri, "input_digest": digest,
            "dataset_id": ds["id"], "dataset_digest": ds["dataset_digest"], "schema_digest": ds["schema_digest"],
            "rows_digest": ds["rows_digest"], "row_count": ds["row_count"],
            "contract_id": ds["contract_id"], "contract_version": ds["contract_version"], "contract_digest": ds["contract_digest"],
            "note": if st == "ok" { "ok" } else { "见 issues" }, "issues": eissues,
        }));
    }
    let ok = issues.is_empty();
    Ok((0, json!({
        "schema": "nf-dataset-order-view/1",
        "order_id": order.get("id").cloned().unwrap_or(Value::Null),
        "ok": ok,
        "inputs": entries,
        "issues": issues,
        "summary": {
            "inputs": inputs.len(), "ok": n_ok, "missing": n_missing, "failed": n_failed,
            "digest_mismatch": n_mismatch, "n_a": n_na, "datasets": n_ok + n_failed + n_mismatch,
        },
    })))
}

// ============================================================ integration helpers (V6-05 / V6-16)

/// 不依赖契约库/root 的内部一致性复核：schema 形状 + rows_digest/dataset_digest/id 复算。
/// 供 order-can-build（可选 datasets[]）与 run-lock 校验调用；返回 None 表示内部一致。
pub fn dataset_integrity_problem(ds: &Value) -> Option<String> {
    if let Some(first) = validate(DATASET_SCHEMA, ds).first() {
        return Some(format!("dataset 未过 {DATASET_SCHEMA} schema：{}（path={}）", first.message, first.path));
    }
    let cols: Vec<String> = ds["columns"].as_array().map(|a| a.iter().filter_map(|x| x.as_str()).map(str::to_string).collect()).unwrap_or_default();
    let Some(rows) = ds["rows"].as_array() else {
        return Some("dataset 缺 rows".to_string());
    };
    let recomputed: Vec<String> = rows.iter().map(|r| row_digest_of(&cols, r)).collect();
    let rd = rows_digest_of(&recomputed);
    if rd != ds["rows_digest"].as_str().unwrap_or("") {
        return Some("rows_digest 与 rows 复算不符".to_string());
    }
    if rows.len() != ds["row_count"].as_u64().unwrap_or(u64::MAX) as usize {
        return Some("row_count 与 rows 行数不符".to_string());
    }
    let dd = dataset_digest_of(
        ds["schema_digest"].as_str().unwrap_or(""),
        ds["contract_digest"].as_str().unwrap_or(""),
        ds["format"].as_str().unwrap_or(""),
        ds["source_digest"].as_str().unwrap_or(""),
        &cols,
        rows.len(),
        &rd,
    );
    if dd != ds["dataset_digest"].as_str().unwrap_or("") {
        return Some("dataset_digest 复算不符".to_string());
    }
    let id = dataset_id_of(ds["slot"].as_str().unwrap_or(""), &dd);
    if id != ds["id"].as_str().unwrap_or("") {
        return Some("dataset id 与内容摘要不符".to_string());
    }
    None
}
