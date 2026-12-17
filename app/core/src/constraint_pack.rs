//! V6-49 约束包（nf-constraint-pack/1 · nf-constraint-report/1 · nf-constraint-list/1 ·
//! nf-constraint-validate/1 · nf-constraint-attachment/1）。
//!
//! - 包：命名、版本化（id=cp_*，version=semver）的规则集合；规则数据白名单：
//!   required_terms / forbidden_terms / required_fields / length / tone / citation；
//!   level=must|must_not|should；enabled/message/fix；params 按 kind 精确校验（无 eval/脚本/正则）。
//!   pack_digest=sha256(canonical(归一化包去掉 pack_digest))；同 id+version 异 digest 拒覆盖（改包=新 version）。
//! - 判定（constraint-eval，只读）：对 output（任意 JSON）或 text；缺失必需词→rule_id/path/expected；
//!   禁止词出现→AC 线性扫描定位 offset(0-based Unicode 标量)/line(1-based)/column/match/context；
//!   必含字段/长度(Unicode 标量，CRLF→LF，同 V6-25 chars 口径)/语气/引用；多规则/多违规全列（上限 2000，truncated）。
//!   passed=violations 为空：所有启用且未 disable 的规则违反即不通过（should 记 warning 也阻断；要放行显式 disable）。
//!   report_digest=sha256(canonical(报告去掉 report_digest))，确定性、无时间戳。
//! - 存储：<root>/constraint-packs/<id>/<version>.json（canonical 单行，不可变）。list 扫目录；坏/被改进 invalid。
//! - 挂接：task.constraint_packs[] / recipe.constraint_packs[] 每项 {id,version,digest,disabled_rules?}；
//!   task 挂接生成新 task_digest/id（旧任务文件不变=旧引用 pinned；旧任务无该字段 digest 不变）；
//!   diagnostic gate：V6-46 candidate submit/revise 预检 + accept 终判调用 evaluate_attached；违规→issues（NF-CPT-030）→不通过→accept 置 rejected 不改 target。
//! - context-assemble（V6-48）：task.constraint_packs 启用规则作为 kind=constraint / source=task_constraint_pack 项纳入
//!   清单（ref=constraint_pack:<id>@<version>，digest=pack_digest，text=规则文本），受 token_budget 裁剪。
//! - 错误码 NF-CPT-001/002/003/004/005/006/010/014/020/021/030/031/032/033/040。
use crate::canonical::{canonical_string_allow_float, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const PACK_SCHEMA_NAME: &str = "nf-constraint-pack";
pub const REPORT_SCHEMA_NAME: &str = "nf-constraint-report";
pub const LIST_SCHEMA_NAME: &str = "nf-constraint-list";
pub const VALIDATE_SCHEMA_NAME: &str = "nf-constraint-validate";
pub const ATTACHMENT_SCHEMA_NAME: &str = "nf-constraint-attachment";
pub const PACKS_DIR: &str = "constraint-packs";
pub const MAX_RULES: usize = 64;
pub const MAX_TERMS: usize = 512;
pub const MAX_TEXT_BYTES: usize = 8 * 1024 * 1024;
pub const MAX_VIOLATIONS: usize = 2000;
pub const VIOLATION_CODE: &str = "NF-CPT-030";

const TEXT_KINDS: [&str; 3] = ["required_terms", "forbidden_terms", "length"];
const ALL_KINDS: [&str; 6] = ["required_terms", "forbidden_terms", "required_fields", "length", "tone", "citation"];

fn err(code: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message)
}

fn err_at(code: &str, path: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message).at(path)
}

fn sv<'a>(v: &'a Value, k: &str) -> &'a str {
    v.get(k).and_then(Value::as_str).unwrap_or("")
}

fn dg(v: &Value) -> String {
    sha256_hex(canonical_string_allow_float(v).as_bytes())
}

fn sha_text(s: &str) -> String {
    sha256_hex(s.as_bytes())
}

fn now_iso() -> String {
    crate::runtime_variables::now_iso()
}

fn hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))
}

fn one_line(s: &str) -> String {
    s.chars().map(|c| if c == '\n' || c == '\r' || c == '\t' || c.is_control() { ' ' } else { c }).collect()
}

fn pack_issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "severity": "error", "path": path, "message": message.into(), "fix": fix.into()})
}

fn self_check(code: &str, name: &str, value: &Value) -> Result<(), CoreError> {
    if let Some(i) = validate(name, value).into_iter().next() {
        return Err(err_at(code, &i.path, format!("{name} 回执/响应自检失败：{}", i.message)));
    }
    Ok(())
}

fn valid_pack_id(s: &str) -> bool {
    if !s.starts_with("cp_") { return false; }
    let rest = &s[3..];
    let b = rest.as_bytes();
    if b.len() < 2 || b.len() > 48 { return false; }
    let first = b[0] as char;
    (first.is_ascii_lowercase() || first.is_ascii_digit())
        && b.iter().all(|c| matches!(c, b'a'..=b'z' | b'0'..=b'9' | b'_'))
}

fn valid_rule_id(s: &str) -> bool {
    let b = s.as_bytes();
    !b.is_empty() && b.len() <= 40 && (b[0] as char).is_ascii_lowercase()
        && b.iter().all(|c| matches!(c, b'a'..=b'z' | b'0'..=b'9' | b'_'))
}

fn parse_semver(s: &str) -> Option<(u64, u64, u64)> {
    let parts: Vec<&str> = s.split('.').collect();
    if parts.len() != 3 { return None; }
    for p in &parts {
        if p.is_empty() || !p.bytes().all(|c| c.is_ascii_digit()) { return None; }
        if p.len() > 1 && p.starts_with('0') { return None; }
        if p.len() > 9 { return None; }
    }
    let a = parts[0].parse::<u64>().ok()?;
    let b = parts[1].parse::<u64>().ok()?;
    let c = parts[2].parse::<u64>().ok()?;
    Some((a, b, c))
}

fn valid_version(s: &str) -> bool {
    parse_semver(s).is_some()
}

fn normalize_rel(raw: &str) -> Result<String, String> {
    let t = raw.trim().replace('\\', "/");
    if t.is_empty() { return Err("路径为空".to_string()); }
    if t.starts_with('/') || t.contains(':') { return Err("必须是 root 内相对路径（无盘符/绝对路径）".to_string()); }
    let mut parts: Vec<String> = Vec::new();
    for c in t.split('/') {
        if c.is_empty() || c == "." { continue; }
        if c == ".." { return Err("不得含 ..（越出 root）".to_string()); }
        parts.push(c.to_string());
    }
    if parts.is_empty() { return Err("不是有效相对路径".to_string()); }
    Ok(parts.join("/"))
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(PathBuf::from(s.trim().replace('\\', "/"))),
        Some(_) => Err(err_at("NF-CPT-001", "$.root", "root 必须是非空 string（数据根）")),
        None => Err(err_at("NF-CPT-001", "$.root", "缺必填字段 root（数据根）")),
    }
}

fn opt_root(req: &Value) -> Result<Option<PathBuf>, CoreError> {
    match req.get("root") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() { Ok(None) } else { Ok(Some(PathBuf::from(t.replace('\\', "/")))) }
        }
        Some(_) => Err(err_at("NF-CPT-001", "$.root", "root 必须是 string")),
    }
}

fn need_str(req: &Value, key: &str) -> Result<String, CoreError> {
    match req.get(key) {
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() { Err(err_at("NF-CPT-001", &format!("$.{key}"), format!("{key} 不能为空"))) } else { Ok(t.to_string()) }
        }
        Some(_) => Err(err_at("NF-CPT-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
        None => Err(err_at("NF-CPT-001", &format!("$.{key}"), format!("缺必填字段 {key}"))),
    }
}

fn opt_str(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() { Ok(None) } else { Ok(Some(t.to_string())) }
        }
        Some(_) => Err(err_at("NF-CPT-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn reject_unknown(req: &Value, allowed: &[&str], op: &str) -> Result<(), CoreError> {
    let Some(o) = req.as_object() else {
        return Err(err("NF-CPT-001", format!("{op} 请求必须是 JSON object")));
    };
    for k in o.keys() {
        if !allowed.contains(&k.as_str()) {
            return Err(err_at("NF-CPT-001", &format!("$.{k}"), format!("{op} 不接受字段 {k}（只允许 {}）", allowed.join("/"))));
        }
    }
    Ok(())
}

fn atomic_write(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err("NF-CPT-010", format!("创建目录失败（{}）：{e}", dir.display())));
    }
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-cpt-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-CPT-010", format!("写临时文件失败：{e}")));
    }
    if let Err(e) = fs::rename(&tmp, path) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-CPT-010", format!("落盘失败（{}）：{e}", path.display())));
    }
    Ok(())
}

// ================================================================ rule param normalization

fn default_message(kind: &str) -> &'static str {
    match kind {
        "required_terms" => "文本必须包含必需词",
        "forbidden_terms" => "文本不得包含禁用词",
        "required_fields" => "输出必须包含必填字段",
        "length" => "文本长度必须在规定范围内",
        "tone" => "文本语气不符合要求",
        "citation" => "文本必须按格式给出引用",
        _ => "约束未满足",
    }
}

fn default_fix(kind: &str) -> &'static str {
    match kind {
        "required_terms" => "在文本中补上缺失的必需词",
        "forbidden_terms" => "删掉或改写命中的禁用词",
        "required_fields" => "在输出中补齐必填字段",
        "length" => "把文本长度调整到规定范围",
        "tone" => "按语气要求改写命中的/缺失的标记",
        "citation" => "按要求的引用格式补全引用标记",
        _ => "按约束要求修改输出",
    }
}

fn opt_bool_param(po: &Map<String, Value>, key: &str, default: bool, path: &str, out: &mut Vec<Value>) -> bool {
    match po.get(key) {
        None | Some(Value::Null) => default,
        Some(Value::Bool(b)) => *b,
        Some(_) => {
            out.push(pack_issue("NF-CPT-003", &format!("{path}.{key}"), format!("{key} 必须是 boolean"), format!("把 {key} 写成 true/false")));
            default
        }
    }
}

fn opt_u64_param(po: &Map<String, Value>, key: &str, min: u64, max: u64, path: &str, out: &mut Vec<Value>) -> Option<u64> {
    match po.get(key) {
        None | Some(Value::Null) => None,
        Some(v) => match v.as_u64() {
            Some(n) if n >= min && n <= max => Some(n),
            _ => {
                out.push(pack_issue("NF-CPT-003", &format!("{path}.{key}"), format!("{key} 必须是 {min}..={max} 的整数（不接受负数/小数/越界）"), format!("把 {key} 改成 {min}..={max} 的整数")));
                None
            }
        },
    }
}

fn parse_terms(v: &Value, path: &str, out: &mut Vec<Value>, max_items: usize) -> Option<Vec<String>> {
    let Some(arr) = v.as_array() else {
        out.push(pack_issue("NF-CPT-003", path, "必须是字符串数组", "写成 [\"词1\", \"词2\"]"));
        return None;
    };
    if arr.is_empty() || arr.len() > max_items {
        out.push(pack_issue("NF-CPT-003", path, format!("需要 1..={max_items} 个词（当前 {}）", arr.len()), format!("给 1..={max_items} 个非空词")));
        return None;
    }
    let mut res: Vec<String> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut ok = true;
    for (j, t) in arr.iter().enumerate() {
        let p = format!("{path}[{j}]");
        let Some(s) = t.as_str() else {
            out.push(pack_issue("NF-CPT-003", &p, "词必须是 string", "把该词写成字符串"));
            ok = false;
            continue;
        };
        if s.trim().is_empty() {
            out.push(pack_issue("NF-CPT-003", &p, "词不能为空/全空白", "删掉空词或填入真实词"));
            ok = false;
            continue;
        }
        if s.chars().count() > 200 {
            out.push(pack_issue("NF-CPT-003", &p, "词过长（最多 200 字符）", "缩短该词"));
            ok = false;
            continue;
        }
        if !seen.insert(s.to_string()) {
            out.push(pack_issue("NF-CPT-003", &p, format!("词重复：{s:?}"), "删掉重复项"));
            ok = false;
            continue;
        }
        res.push(s.to_string());
    }
    if ok { Some(res) } else { None }
}

fn terms_param(po: &Map<String, Value>, key: &str, path: &str, out: &mut Vec<Value>) -> Option<Vec<String>> {
    match po.get(key) {
        None | Some(Value::Null) => {
            out.push(pack_issue("NF-CPT-003", &format!("{path}.{key}"), format!("缺必填参数 {key}"), format!("补 {key}: [\"词\", ...]")));
            None
        }
        Some(v) => parse_terms(v, &format!("{path}.{key}"), out, MAX_TERMS),
    }
}

fn opt_terms_param(po: &Map<String, Value>, key: &str, path: &str, out: &mut Vec<Value>) -> Option<Vec<String>> {
    match po.get(key) {
        None | Some(Value::Null) => None,
        Some(v) => parse_terms(v, &format!("{path}.{key}"), out, MAX_TERMS),
    }
}

fn opt_path_param(po: &Map<String, Value>, key: &str, path: &str, out: &mut Vec<Value>) -> Option<String> {
    match po.get(key) {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if !s.trim().is_empty() && s.chars().count() <= 200 && parse_path(s).is_ok() => Some(s.clone()),
        Some(_) => {
            out.push(pack_issue("NF-CPT-003", &format!("{path}.{key}"), "path 非法（需以 $ 开头；形如 $、$.text、$.cards[0].line、$.cards[*].line，≤200 字符）", "按 V6-45 路径语法修 path"));
            None
        }
    }
}

fn fields_param(v: &Value, path: &str, out: &mut Vec<Value>) -> Option<Vec<String>> {
    let Some(arr) = v.as_array() else {
        out.push(pack_issue("NF-CPT-003", path, "fields 必须是字符串数组", "写成 [\"field1\", ...]"));
        return None;
    };
    if arr.is_empty() || arr.len() > 64 {
        out.push(pack_issue("NF-CPT-003", path, format!("fields 需要 1..=64 个字段名（当前 {}）", arr.len()), "给 1..=64 个顶层字段名"));
        return None;
    }
    let mut res: Vec<String> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut ok = true;
    for (j, f) in arr.iter().enumerate() {
        let p = format!("{path}[{j}]");
        let Some(s) = f.as_str() else {
            out.push(pack_issue("NF-CPT-003", &p, "字段名必须是 string", "写成顶层字段名字符串"));
            ok = false;
            continue;
        };
        if s.is_empty() || s.chars().count() > 80 || s.chars().any(|c| c == '.' || c == '[' || c == ']' || c.is_whitespace()) {
            out.push(pack_issue("NF-CPT-003", &p, format!("字段名非法：{s:?}（顶层字段名，1..=80 字符，不含 . [ ] 空白）"), "给顶层字段名（如 text/title）；嵌套结构用 path 指向对象"));
            ok = false;
            continue;
        }
        if !seen.insert(s.to_string()) {
            out.push(pack_issue("NF-CPT-003", &p, format!("字段重复：{s:?}"), "删掉重复字段"));
            ok = false;
            continue;
        }
        res.push(s.to_string());
    }
    if ok { Some(res) } else { None }
}

fn valid_syntax(s: &str) -> bool {
    let n = s.chars().count();
    if n < 3 || n > 32 { return false; }
    match s.find("id") {
        Some(pos) => pos > 0 && pos + 2 < s.len() && !s[pos + 2..].contains("id") && !s[..pos].contains("id"),
        None => false,
    }
}

fn citation_refs_param(v: &Value, path: &str, out: &mut Vec<Value>) -> Option<Vec<String>> {
    let Some(arr) = v.as_array() else {
        out.push(pack_issue("NF-CPT-003", path, "refs 必须是字符串数组", "写成 [\"ref_id\", ...]"));
        return None;
    };
    if arr.is_empty() || arr.len() > 64 {
        out.push(pack_issue("NF-CPT-003", path, format!("refs 需要 1..=64 个引用 id（当前 {}）", arr.len()), "给 1..=64 个引用 id"));
        return None;
    }
    let mut res: Vec<String> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut ok = true;
    for (j, r) in arr.iter().enumerate() {
        let p = format!("{path}[{j}]");
        let Some(s) = r.as_str() else {
            out.push(pack_issue("NF-CPT-003", &p, "ref 必须是 string", "写成引用 id 字符串"));
            ok = false;
            continue;
        };
        if s.is_empty() || s.chars().count() > 120 || s.chars().any(|c| c.is_whitespace()) {
            out.push(pack_issue("NF-CPT-003", &p, format!("ref 非法：{s:?}（1..=120 字符、无空白）"), "引用 id 用 [A-Za-z0-9_.:/#-] 等无空白字符串"));
            ok = false;
            continue;
        }
        if !seen.insert(s.to_string()) {
            out.push(pack_issue("NF-CPT-003", &p, format!("ref 重复：{s:?}"), "删掉重复引用"));
            ok = false;
            continue;
        }
        res.push(s.to_string());
    }
    if ok { Some(res) } else { None }
}

fn normalize_params(kind: &str, params: &Value, path: &str, out: &mut Vec<Value>) -> Value {
    let Some(po) = params.as_object() else {
        out.push(pack_issue("NF-CPT-003", path, "params 必须是 object", "按 kind 补参数对象"));
        return Value::Object(Map::new());
    };
    let allowed: &[&str] = match kind {
        "required_terms" => &["terms", "all", "case_insensitive", "path"],
        "forbidden_terms" => &["terms", "case_insensitive", "path"],
        "required_fields" => &["fields", "non_empty", "path"],
        "length" => &["min", "max", "unit", "path"],
        "tone" => &["required_markers", "forbidden_markers", "case_insensitive", "path"],
        "citation" => &["require_ref", "refs", "syntax", "min", "path"],
        _ => &[],
    };
    for k in po.keys() {
        if !allowed.contains(&k.as_str()) {
            out.push(pack_issue("NF-CPT-003", &format!("{path}.{k}"), format!("约束规则 kind={kind} 不接受参数 {k}（数据白名单，fail-closed）"), format!("删掉 {k} 或改用正确 kind 的参数：{}", allowed.join("/"))));
        }
    }
    let mut o = Map::new();
    match kind {
        "required_terms" | "forbidden_terms" => {
            if let Some(ts) = terms_param(po, "terms", path, out) { o.insert("terms".into(), json!(ts)); }
            if kind == "required_terms" {
                let all = opt_bool_param(po, "all", true, path, out);
                o.insert("all".into(), json!(all));
            }
            let ci = opt_bool_param(po, "case_insensitive", false, path, out);
            o.insert("case_insensitive".into(), json!(ci));
            if let Some(p) = opt_path_param(po, "path", path, out) { o.insert("path".into(), json!(p)); }
        }
        "required_fields" => {
            match po.get("fields") {
                None | Some(Value::Null) => out.push(pack_issue("NF-CPT-003", &format!("{path}.fields"), "缺必填参数 fields", "补 fields: [\"text\", ...]")),
                Some(v) => { if let Some(fs) = fields_param(v, &format!("{path}.fields"), out) { o.insert("fields".into(), json!(fs)); } }
            }
            let ne = opt_bool_param(po, "non_empty", false, path, out);
            o.insert("non_empty".into(), json!(ne));
            let p = opt_path_param(po, "path", path, out).unwrap_or_else(|| "$".to_string());
            o.insert("path".into(), json!(p));
        }
        "length" => {
            match po.get("unit") {
                None | Some(Value::Null) => {}
                Some(Value::String(s)) if s == "chars" => {}
                Some(Value::String(s)) => out.push(pack_issue("NF-CPT-003", &format!("{path}.unit"), format!("未知 unit {s:?}；只支持 chars（Unicode 标量，CRLF→LF，同 V6-25）"), "省略 unit 或写 \"chars\"")),
                Some(_) => out.push(pack_issue("NF-CPT-003", &format!("{path}.unit"), "unit 必须是 \"chars\"", "省略 unit 或写 \"chars\"")),
            }
            o.insert("unit".into(), json!("chars"));
            let min = opt_u64_param(po, "min", 0, 1_000_000, path, out);
            let max = opt_u64_param(po, "max", 0, 1_000_000, path, out);
            if min.is_none() && max.is_none() && !po.contains_key("min") && !po.contains_key("max") {
                out.push(pack_issue("NF-CPT-003", &format!("{path}.min"), "length 至少需要 min 或 max", "补 min 和/或 max（0..=1000000）"));
            }
            if let (Some(a), Some(b)) = (min, max) {
                if a > b {
                    out.push(pack_issue("NF-CPT-003", &format!("{path}.min"), format!("length min {a} 不能大于 max {b}"), "改成 min <= max"));
                }
            }
            if let Some(a) = min { o.insert("min".into(), json!(a)); }
            if let Some(b) = max { o.insert("max".into(), json!(b)); }
            if let Some(p) = opt_path_param(po, "path", path, out) { o.insert("path".into(), json!(p)); }
        }
        "tone" => {
            let req = opt_terms_param(po, "required_markers", path, out);
            let forb = opt_terms_param(po, "forbidden_markers", path, out);
            if req.is_none() && forb.is_none() && po.get("required_markers").filter(|v| !v.is_null()).is_none() && po.get("forbidden_markers").filter(|v| !v.is_null()).is_none() {
                out.push(pack_issue("NF-CPT-003", &format!("{path}.required_markers"), "tone 至少需要 required_markers 或 forbidden_markers", "补 required_markers/forbidden_markers 词表"));
            }
            if let Some(v) = req { o.insert("required_markers".into(), json!(v)); }
            if let Some(v) = forb { o.insert("forbidden_markers".into(), json!(v)); }
            let ci = opt_bool_param(po, "case_insensitive", false, path, out);
            o.insert("case_insensitive".into(), json!(ci));
            if let Some(p) = opt_path_param(po, "path", path, out) { o.insert("path".into(), json!(p)); }
        }
        "citation" => {
            let syntax = match po.get("syntax") {
                None | Some(Value::Null) => "[id]".to_string(),
                Some(Value::String(s)) if valid_syntax(s) => s.clone(),
                Some(_) => {
                    out.push(pack_issue("NF-CPT-003", &format!("{path}.syntax"), "syntax 非法：需含恰好一个占位符 id 且前后非空（如 \"[id]\" 或 \"((id))\"），长度 3..=32", "用默认 \"[id]\" 或同形语法"));
                    "[id]".to_string()
                }
            };
            o.insert("syntax".into(), json!(syntax));
            let refs_present = po.get("refs").filter(|v| !v.is_null()).is_some();
            let refs = if refs_present { citation_refs_param(po.get("refs").unwrap_or(&Value::Null), &format!("{path}.refs"), out) } else { None };
            let require_in = match po.get("require_ref") {
                None | Some(Value::Null) => None,
                Some(Value::Bool(b)) => Some(*b),
                Some(_) => {
                    out.push(pack_issue("NF-CPT-003", &format!("{path}.require_ref"), "require_ref 必须是 boolean", "写 true/false 或省略"));
                    None
                }
            };
            let min_in = opt_u64_param(po, "min", 0, 64, path, out);
            if let (Some(false), Some(m)) = (require_in, min_in) {
                if m > 0 {
                    out.push(pack_issue("NF-CPT-003", &format!("{path}.min"), "require_ref=false 与 min>0 冲突", "去掉 min 或把 require_ref 设为 true"));
                }
            }
            let req = require_in.unwrap_or(!refs_present || min_in.unwrap_or(0) > 0);
            if !req && !refs_present {
                out.push(pack_issue("NF-CPT-003", path, "citation 没有任何要求（需 refs 或 require_ref=true）", "给 refs 或 require_ref=true（默认 min=1）"));
            }
            o.insert("require_ref".into(), json!(req));
            o.insert("min".into(), json!(if req { min_in.unwrap_or(1).max(1) } else { 0 }));
            if let Some(rf) = refs { o.insert("refs".into(), json!(rf)); }
            if let Some(p) = opt_path_param(po, "path", path, out) { o.insert("path".into(), json!(p)); }
        }
        _ => {}
    }
    Value::Object(o)
}

// ================================================================ pack normalize / digest

/// 归一化 + 语义校验（无 pack_digest；返回的包不含 pack_digest）。Err=issues（code/path/message/fix）。
fn normalize_pack(raw: &Value) -> Result<Value, Vec<Value>> {
    let Some(ro) = raw.as_object() else {
        return Err(vec![pack_issue("NF-CPT-002", "$", "约束包必须是 JSON object（nf-constraint-pack/1）", "按 app/schema/nf-constraint-pack.schema.json 写包")]);
    };
    let mut probe = ro.clone();
    probe.remove("pack_digest");
    probe.insert("pack_digest".to_string(), json!("0".repeat(64)));
    if let Some(arr) = probe.get_mut("rules").and_then(Value::as_array_mut) {
        for r in arr.iter_mut() {
            if let Some(rr) = r.as_object_mut() {
                let kind = rr.get("kind").and_then(Value::as_str).unwrap_or("").to_string();
                if !rr.contains_key("enabled") { rr.insert("enabled".to_string(), json!(true)); }
                if !rr.contains_key("message") { rr.insert("message".to_string(), json!(default_message(&kind))); }
                if !rr.contains_key("fix") { rr.insert("fix".to_string(), json!(default_fix(&kind))); }
            }
        }
    }
    let probe_v = Value::Object(probe);
    let svs = validate(PACK_SCHEMA_NAME, &probe_v);
    if !svs.is_empty() {
        let mut out: Vec<Value> = Vec::new();
        for i in &svs {
            out.push(pack_issue("NF-CPT-002", &i.path, format!("nf-constraint-pack/1 不合法：{}", i.message), "按 app/schema/nf-constraint-pack.schema.json 修；用 nf constraint validate 定位 path"));
        }
        return Err(out);
    }
    let mut issues: Vec<Value> = Vec::new();
    let mut norm = Map::new();
    norm.insert("schema".into(), json!("nf-constraint-pack/1"));
    norm.insert("id".into(), json!(sv(&probe_v, "id")));
    norm.insert("version".into(), json!(sv(&probe_v, "version")));
    norm.insert("title".into(), json!(sv(&probe_v, "title")));
    let mut rules_out: Vec<Value> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    if let Some(arr) = probe_v.get("rules").and_then(Value::as_array) {
        if arr.len() > MAX_RULES {
            issues.push(pack_issue("NF-CPT-002", "$.rules", format!("rules 超过 {MAX_RULES} 条"), "把规则拆到多个约束包"));
        }
        for (i, r) in arr.iter().enumerate() {
            let rp = format!("$.rules[{i}]");
            let rid = sv(r, "id").to_string();
            let kind = sv(r, "kind").to_string();
            let level = sv(r, "level").to_string();
            if !valid_rule_id(&rid) {
                issues.push(pack_issue("NF-CPT-006", &format!("{rp}.id"), format!("rule id 非法：{rid:?}（^[a-z][a-z0-9_]{{0,39}}$）"), "用 a-z0-9_ 的小写 rule id"));
            } else if !seen.insert(rid.clone()) {
                issues.push(pack_issue("NF-CPT-006", &format!("{rp}.id"), format!("rule id 重复：{rid}"), "每个 rule id 在包内唯一（disable/报告按 id 定位）"));
            }
            if !ALL_KINDS.contains(&kind.as_str()) {
                issues.push(pack_issue("NF-CPT-003", &format!("{rp}.kind"), format!("未知 rule kind：{kind:?}（只允许 {}）", ALL_KINDS.join("/")), "用白名单 kind（无 eval/脚本/正则）"));
            }
            let params_norm = normalize_params(&kind, r.get("params").unwrap_or(&Value::Null), &format!("{rp}.params"), &mut issues);
            let mut rr = Map::new();
            rr.insert("id".into(), json!(rid));
            rr.insert("kind".into(), json!(kind));
            rr.insert("level".into(), json!(level));
            rr.insert("params".into(), params_norm);
            rr.insert("enabled".into(), json!(r.get("enabled").and_then(Value::as_bool).unwrap_or(true)));
            rr.insert("message".into(), json!(sv(r, "message")));
            rr.insert("fix".into(), json!(sv(r, "fix")));
            rules_out.push(Value::Object(rr));
        }
    }
    if !issues.is_empty() { return Err(issues); }
    norm.insert("rules".into(), Value::Array(rules_out));
    Ok(Value::Object(norm))
}

fn digest_of_pack_no_digest(pack: &Value) -> String {
    let mut m = pack.as_object().cloned().unwrap_or_default();
    m.remove("pack_digest");
    dg(&Value::Object(m))
}

/// 归一化 + 计算 digest；若 raw 带 pack_digest 且不符→ Err NF-CPT-014。
fn finalize_pack(raw: &Value) -> Result<Value, Vec<Value>> {
    let mut norm = normalize_pack(raw)?;
    let digest = digest_of_pack_no_digest(&norm);
    if let Some(decl) = raw.get("pack_digest").and_then(Value::as_str) {
        if decl != digest {
            return Err(vec![pack_issue("NF-CPT-014", "$.pack_digest", format!("pack_digest 复算不符（声明 {decl}，按归一化内容复算 {digest}）：包被改或摘要伪造"), "不要手改 pack_digest；用 nf constraint validate/save 重新生成；改内容必须升 version")]);
        }
    }
    if let Some(o) = norm.as_object_mut() { o.insert("pack_digest".into(), json!(digest)); }
    Ok(norm)
}

fn first_issue_to_error(issues: &[Value], prefix: &str) -> CoreError {
    let i = issues.first().cloned().unwrap_or(Value::Null);
    let p = sv(&i, "path");
    let path = if p == "$" { prefix.to_string() } else { format!("{prefix}{}", &p[1..]) };
    let code = sv(&i, "code");
    CoreError::new(if code.is_empty() { "NF-CPT-002" } else { code })
        .with_message(format!("约束包不合法（{}）：{}", if p.is_empty() { "$" } else { p }, sv(&i, "message")))
        .at(path)
        .with_fix(sv(&i, "fix"))
}

// ================================================================ stored pack files

fn pack_file_path(root: &Path, id: &str, version: &str) -> Result<PathBuf, CoreError> {
    if !valid_pack_id(id) {
        return Err(err_at("NF-CPT-001", "$.pack_id", format!("pack_id 非法：{id:?}（需 ^cp_[a-z0-9][a-z0-9_]{{1,47}}$）")).with_fix("给 cp_ 开头的约束包 id，如 cp_house"));
    }
    if !valid_version(version) {
        return Err(err_at("NF-CPT-001", "$.version", format!("version 非法：{version:?}（需 semver x.y.z）")).with_fix("给 semver 版本，如 1.0.0"));
    }
    Ok(root.join(PACKS_DIR).join(id).join(format!("{version}.json")))
}

fn latest_version(root: &Path, id: &str) -> Result<String, CoreError> {
    if !valid_pack_id(id) {
        return Err(err_at("NF-CPT-001", "$.pack_id", format!("pack_id 非法：{id:?}")).with_fix("给 cp_ 开头的约束包 id"));
    }
    let dir = root.join(PACKS_DIR).join(id);
    let mut best: Option<(u64, u64, u64, String)> = None;
    if let Ok(rd) = fs::read_dir(&dir) {
        for ent in rd.flatten() {
            let name = ent.file_name().to_string_lossy().to_string();
            let Some(stem) = name.strip_suffix(".json") else { continue };
            if let Some(v) = parse_semver(stem) {
                if best.as_ref().map(|b| v > (b.0, b.1, b.2)).unwrap_or(true) {
                    best = Some((v.0, v.1, v.2, stem.to_string()));
                }
            }
        }
    }
    match best {
        Some((_, _, _, v)) => Ok(v),
        None => Err(err_at("NF-CPT-004", "$.pack_id", format!("约束包 {id} 不存在或没有任何版本（<root>/constraint-packs/{id}/ 未找到）")).with_fix("先 nf constraint save --root D --pack file.json 保存；或 nf constraint list --root D 查已有包/版本")),
    }
}

/// 严格读一个已存约束包：路径/id/version/schema/pack_digest 全部复核；expected_digest 给了必须等于当前 pack_digest。
pub fn load_pack_by_ref(root: &Path, id: &str, version: &str, expected_digest: Option<&str>) -> Result<Value, CoreError> {
    let path = pack_file_path(root, id, version)?;
    let rel = format!("{PACKS_DIR}/{id}/{version}.json");
    if !path.is_file() {
        return Err(err_at("NF-CPT-004", "$.pack_id", format!("约束包 {id}@{version} 不存在（{rel} 未找到）")).with_fix("用 nf constraint list --root D 查已存包/版本；或 nf constraint save 保存该版本"));
    }
    let bytes = fs::read(&path).map_err(|e| err_at("NF-CPT-014", "$.pack_id", format!("约束包文件不可读（{rel}）：{e}")).with_fix("检查 <root>/constraint-packs 权限/恢复文件"))?;
    let v: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-CPT-014", "$.pack_digest", format!("约束包文件不是合法 JSON（{rel}，被改/损坏）：{e}")).with_fix("恢复原版本的包文件；不要手改 constraint-packs/*.json"))?;
    let ivs = validate(PACK_SCHEMA_NAME, &v);
    if let Some(i) = ivs.first() {
        return Err(err_at("NF-CPT-014", &i.path, format!("约束包 {rel} 不合 nf-constraint-pack/1（被改/损坏）：{}", i.message)).with_fix("恢复原版本包文件；改包必须用新 version 重新 nf constraint save"));
    }
    if sv(&v, "id") != id || sv(&v, "version") != version {
        return Err(err_at("NF-CPT-014", "$", format!("约束包 {rel} 内 id/version（{}@{}）与路径不符（被改名/移动）", sv(&v, "id"), sv(&v, "version"))).with_fix("恢复原文件名 <id>/<version>.json"));
    }
    let decl = sv(&v, "pack_digest").to_string();
    let computed = digest_of_pack_no_digest(&v);
    if decl != computed {
        return Err(err_at("NF-CPT-014", "$.pack_digest", format!("约束包 {id}@{version} pack_digest 复算不符（声明 {decl}，复算 {computed}）：被改/伪造；拒用")).with_fix(format!("恢复 {rel} 的原版本；改包必须用新 version 重新 nf constraint save")));
    }
    match normalize_pack(&v) {
        Ok(norm) => {
            let nd = digest_of_pack_no_digest(&norm);
            if nd != computed {
                return Err(err_at("NF-CPT-014", "$.pack_digest", format!("约束包 {id}@{version} 不是归一化形式（复算 digest {nd} ≠ 声明 {computed}）：被改/手写；拒用")).with_fix("用 nf constraint save 重新保存归一化包（新 version）"));
            }
        }
        Err(is) => {
            let first = is.first().cloned().unwrap_or(Value::Null);
            return Err(err_at("NF-CPT-014", &sv(&first, "path"), format!("约束包 {id}@{version} 语义校验不过（被改/损坏）：{}", sv(&first, "message"))).with_fix("恢复原版本；或升 version 重新保存合法包"));
        }
    }
    if let Some(exp) = expected_digest {
        if exp != computed {
            return Err(err_at("NF-CPT-014", "$.digest", format!("声明的 digest {exp} ≠ 约束包 {id}@{version} 当前 pack_digest {computed}（包被改或挂接/请求陈旧）")).with_fix("把挂接/请求的 digest 刷新为当前 pack_digest；改包必须升 version；旧引用钉住旧版本"));
        }
    }
    Ok(v)
}

// ================================================================ output paths

#[derive(Clone, Debug)]
enum PathSeg {
    Key(String),
    Index(usize),
    Wildcard,
}

fn parse_path(p: &str) -> Result<Vec<PathSeg>, String> {
    let chars: Vec<char> = p.chars().collect();
    if chars.is_empty() || chars[0] != '$' {
        return Err("path 必须以 $ 开头（如 $、$.text、$.cards[*].line）".to_string());
    }
    let mut i = 1usize;
    let mut segs: Vec<PathSeg> = Vec::new();
    while i < chars.len() {
        if chars[i] == '.' {
            let start = i + 1;
            let mut j = start;
            while j < chars.len() && chars[j] != '.' && chars[j] != '[' { j += 1; }
            if j == start { return Err("path 中 . 后缺字段名".to_string()); }
            let key: String = chars[start..j].iter().collect();
            if key.contains(']') || key.contains('[') || key == "*" {
                return Err(format!("path 字段名非法：{key}"));
            }
            segs.push(PathSeg::Key(key));
            i = j;
        } else if chars[i] == '[' {
            let mut j = i + 1;
            while j < chars.len() && chars[j] != ']' { j += 1; }
            if j >= chars.len() { return Err("path 缺 ]".to_string()); }
            let inner: String = chars[i + 1..j].iter().collect();
            if inner == "*" {
                segs.push(PathSeg::Wildcard);
            } else {
                let n: usize = inner.parse().map_err(|_| format!("path 下标只支持非负整数或 *：[{inner}]"))?;
                segs.push(PathSeg::Index(n));
            }
            i = j + 1;
        } else {
            return Err(format!("path 在位置 {i} 出现非法字符 {:?}", chars[i]));
        }
    }
    Ok(segs)
}

fn resolve_nodes<'a>(root: &'a Value, segs: &[PathSeg]) -> Vec<(String, &'a Value)> {
    let mut cur: Vec<(String, &Value)> = vec![("$".to_string(), root)];
    for seg in segs {
        let mut next: Vec<(String, &Value)> = Vec::new();
        for (p, v) in cur {
            match seg {
                PathSeg::Key(k) => {
                    if let Some(o) = v.as_object() {
                        if let Some(x) = o.get(k) { next.push((format!("{p}.{k}"), x)); }
                    }
                }
                PathSeg::Index(i) => {
                    if let Some(a) = v.as_array() {
                        if let Some(x) = a.get(*i) { next.push((format!("{p}[{i}]"), x)); }
                    }
                }
                PathSeg::Wildcard => match v {
                    Value::Array(a) => { for (i, x) in a.iter().enumerate() { next.push((format!("{p}[{i}]"), x)); } }
                    Value::Object(o) => { for (k, x) in o { next.push((format!("{p}.{k}"), x)); } }
                    _ => {}
                },
            }
        }
        cur = next;
    }
    cur
}

fn type_name(v: &Value) -> &'static str {
    match v {
        Value::Null => "null",
        Value::Bool(_) => "boolean",
        Value::Number(_) => "number",
        Value::String(_) => "string",
        Value::Array(_) => "array",
        Value::Object(_) => "object",
    }
}

fn default_text_path(output: &Value) -> String {
    match output {
        Value::String(_) => "$".to_string(),
        _ => "$.text".to_string(),
    }
}

fn text_targets<'a>(output: &'a Value, params: &Value) -> Vec<(String, &'a Value)> {
    let p = match params.get("path").and_then(Value::as_str) {
        Some(p) => p.to_string(),
        None => default_text_path(output),
    };
    match parse_path(&p) {
        Ok(segs) => resolve_nodes(output, &segs),
        Err(_) => Vec::new(),
    }
}

fn rule_path_label(output: &Value, params: &Value) -> String {
    match params.get("path").and_then(Value::as_str) {
        Some(p) => p.to_string(),
        None => default_text_path(output),
    }
}

// ================================================================ evaluation core

struct Viol {
    path: String,
    message: String,
    expected: Option<String>,
    found: Option<String>,
    fix: Option<String>,
    offset: Option<usize>,
    line: Option<usize>,
    column: Option<usize>,
    match_text: Option<String>,
    context: Option<String>,
    details: Option<Value>,
}

fn make_violation(pack: &Value, rule: &Value, v: Viol) -> Value {
    let level = sv(rule, "level");
    let severity = if level == "should" { "warning" } else { "error" };
    let message_base = sv(rule, "message");
    let message = if message_base.is_empty() { v.message } else { format!("{message_base}：{}", v.message) };
    let fix = v.fix.unwrap_or_else(|| sv(rule, "fix").to_string());
    json!({
        "code": VIOLATION_CODE,
        "rule_id": sv(rule, "id"),
        "pack_id": sv(pack, "id"),
        "pack_version": sv(pack, "version"),
        "pack_digest": sv(pack, "pack_digest"),
        "rule_kind": sv(rule, "kind"),
        "level": level,
        "severity": severity,
        "path": v.path,
        "message": message,
        "expected": v.expected,
        "found": v.found,
        "fix": if fix.is_empty() { Value::Null } else { json!(fix) },
        "offset": v.offset,
        "line": v.line,
        "column": v.column,
        "match": v.match_text,
        "context": v.context,
        "details": v.details.unwrap_or(Value::Null),
    })
}

// Aho-Corasick over Unicode scalar (ASCII case-fold only when ci) — forbidden/tone scanning is O(text chars + matches).
struct Ac {
    next: Vec<BTreeMap<char, usize>>,
    fail: Vec<usize>,
    out: Vec<Vec<usize>>,
}

fn ac_build(terms: &[String], ci: bool) -> Ac {
    let mut next: Vec<BTreeMap<char, usize>> = vec![BTreeMap::new()];
    let mut fail: Vec<usize> = vec![0];
    let mut out: Vec<Vec<usize>> = vec![Vec::new()];
    for (ti, t) in terms.iter().enumerate() {
        let mut s = 0usize;
        for c0 in t.chars() {
            let c = if ci { c0.to_ascii_lowercase() } else { c0 };
            let nx = if let Some(&x) = next[s].get(&c) { x } else {
                let x = next.len();
                next.push(BTreeMap::new());
                fail.push(0);
                out.push(Vec::new());
                next[s].insert(c, x);
                x
            };
            s = nx;
        }
        out[s].push(ti);
    }
    let mut q: VecDeque<usize> = VecDeque::new();
    let root_edges: Vec<(char, usize)> = next[0].iter().map(|(c, &n)| (*c, n)).collect();
    for (_c, n) in root_edges {
        fail[n] = 0;
        q.push_back(n);
    }
    while let Some(v) = q.pop_front() {
        let edges: Vec<(char, usize)> = next[v].iter().map(|(c, &n)| (*c, n)).collect();
        for (c, u) in edges {
            let mut f = fail[v];
            while f != 0 && !next[f].contains_key(&c) { f = fail[f]; }
            if let Some(&w) = next[f].get(&c) {
                if w != u { fail[u] = w; }
            }
            let fo = out[fail[u]].clone();
            out[u].extend(fo);
            q.push_back(u);
        }
    }
    Ac { next, fail, out }
}

struct AcMatch {
    term_idx: usize,
    start: usize,
    len: usize,
}

fn ac_find_all(ac: &Ac, chars: &[char], term_lens: &[usize], ci: bool, limit: usize) -> (Vec<AcMatch>, bool) {
    let mut res: Vec<AcMatch> = Vec::new();
    let mut state = 0usize;
    let mut truncated = false;
    for (i, &c0) in chars.iter().enumerate() {
        let c = if ci { c0.to_ascii_lowercase() } else { c0 };
        while state != 0 && !ac.next[state].contains_key(&c) { state = ac.fail[state]; }
        if let Some(&nx) = ac.next[state].get(&c) { state = nx; } else { state = 0; }
        for &ti in &ac.out[state] {
            if res.len() >= limit { truncated = true; break; }
            let len = term_lens[ti];
            let start = (i + 1).saturating_sub(len);
            res.push(AcMatch { term_idx: ti, start, len });
        }
        if truncated { break; }
    }
    res.sort_by(|a, b| (a.start, a.len, a.term_idx).cmp(&(b.start, b.len, b.term_idx)));
    (res, truncated)
}

fn line_starts_of(chars: &[char]) -> Vec<usize> {
    let mut ls = vec![0usize];
    for (i, &c) in chars.iter().enumerate() {
        if c == '\n' { ls.push(i + 1); }
    }
    ls
}

fn line_col_of(ls: &[usize], idx: usize) -> (usize, usize) {
    let li = match ls.binary_search(&idx) { Ok(i) => i, Err(i) => i.saturating_sub(1) };
    (li + 1, idx - ls[li] + 1)
}

fn context_of(chars: &[char], start: usize, len: usize) -> String {
    let from = start.saturating_sub(20);
    let to = (start + len + 20).min(chars.len());
    let mut s = String::new();
    for &c in &chars[from..to] {
        s.push(if c == '\n' || c == '\r' || c == '\t' || c.is_control() { ' ' } else { c });
    }
    s
}

fn count_chars_lf(s: &str) -> usize {
    // 与 V6-25 chars 口径一致：CRLF/CR 归一为 LF 后数 Unicode 标量（含空白/标点，不 trim）。
    let mut n = 0usize;
    let mut prev_cr = false;
    for c in s.chars() {
        if c == '\n' {
            if !prev_cr { n += 1; }
            prev_cr = false;
        } else if c == '\r' {
            n += 1;
            prev_cr = true;
        } else {
            n += 1;
            prev_cr = false;
        }
    }
    n
}

fn citation_tokens(s: &str, syntax: &str) -> Vec<String> {
    let Some(pos) = syntax.find("id") else { return Vec::new(); };
    let prefix = &syntax[..pos];
    let suffix = &syntax[pos + 2..];
    if prefix.is_empty() || suffix.is_empty() { return Vec::new(); }
    let mut out: Vec<String> = Vec::new();
    let mut rest = s;
    while let Some(i) = rest.find(prefix) {
        let after = &rest[i + prefix.len()..];
        let Some(j) = after.find(suffix) else { break; };
        let inner = &after[..j];
        if !inner.is_empty() && inner.chars().count() <= 64 && !inner.chars().any(|c| c.is_whitespace()) {
            out.push(inner.to_string());
        }
        rest = &after[j + suffix.len()..];
    }
    out
}

fn push_capped(out: &mut Vec<Value>, trunc: &mut bool, cap: usize, v: Value) {
    if out.len() < cap { out.push(v); } else { *trunc = true; }
}

fn eval_rule(pack: &Value, rule: &Value, output: &Value, cap: usize) -> (Vec<Value>, bool) {
    let kind = sv(rule, "kind");
    let params = rule.get("params").cloned().unwrap_or(Value::Null);
    let po = params.as_object();
    let mut out: Vec<Value> = Vec::new();
    let mut trunc = false;
    let text_kind = TEXT_KINDS.contains(&kind);
    let nodes: Vec<(String, &Value)> = if kind == "required_fields" {
        let p = po.and_then(|o| o.get("path")).and_then(Value::as_str).unwrap_or("$");
        match parse_path(p) { Ok(segs) => resolve_nodes(output, &segs), Err(_) => Vec::new() }
    } else if text_kind || kind == "tone" || kind == "citation" {
        text_targets(output, &params)
    } else {
        Vec::new()
    };
    if nodes.is_empty() && ALL_KINDS.contains(&kind) {
        // 所有已知 kind：目标 path 未命中任何值即违规（fail-closed，不静默通过；含 required_fields 通配路径空数组）
        let p = if kind == "required_fields" {
            po.and_then(|o| o.get("path")).and_then(Value::as_str).unwrap_or("$").to_string()
        } else { rule_path_label(output, &params) };
        push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol {
            path: p.clone(), message: format!("目标路径 {p} 未命中任何值，规则无法满足（fail-closed）"), expected: Some("path 至少命中一个值".to_string()), found: Some("path_missing".to_string()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"reason": "path_missing"})),
        }));
        return (out, trunc);
    }
    match kind {
        "required_terms" => {
            let terms: Vec<String> = params.get("terms").and_then(Value::as_array).map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
            let all = params.get("all").and_then(Value::as_bool).unwrap_or(true);
            let ci = params.get("case_insensitive").and_then(Value::as_bool).unwrap_or(false);
            for (np, node) in &nodes {
                let Some(s) = node.as_str() else {
                    push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: np.clone(), message: format!("需要文本字符串，实际 {}", type_name(node)), expected: Some("string".into()), found: Some(type_name(node).into()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"kind": kind})) }));
                    continue;
                };
                let hay = if ci { s.to_ascii_lowercase() } else { s.to_string() };
                if all {
                    for term in &terms {
                        let needle = if ci { term.to_ascii_lowercase() } else { term.clone() };
                        if !hay.contains(&needle) {
                            push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: np.clone(), message: format!("缺少必需词 {term:?}"), expected: Some(term.clone()), found: Some("null".to_string()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"term": term, "all": true})) }));
                        }
                    }
                } else {
                    let any = terms.iter().any(|term| { let needle = if ci { term.to_ascii_lowercase() } else { term.clone() }; hay.contains(&needle) });
                    if !any {
                        push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: np.clone(), message: format!("缺少必需词（至少包含其一）：{}", terms.join(" / ")), expected: Some(terms.join(" | ")), found: Some("null".to_string()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"terms": terms, "all": false})) }));
                    }
                }
            }
        }
        "forbidden_terms" => {
            let terms: Vec<String> = params.get("terms").and_then(Value::as_array).map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
            let ci = params.get("case_insensitive").and_then(Value::as_bool).unwrap_or(false);
            let ac = ac_build(&terms, ci);
            let term_lens: Vec<usize> = terms.iter().map(|t| t.chars().count()).collect();
            let need = cap.max(1);
            for (np, node) in &nodes {
                let Some(s) = node.as_str() else {
                    push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: np.clone(), message: format!("需要文本字符串，实际 {}", type_name(node)), expected: Some("string".into()), found: Some(type_name(node).into()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"kind": kind})) }));
                    continue;
                };
                let chars: Vec<char> = s.chars().collect();
                let ls = line_starts_of(&chars);
                let remaining = need.saturating_sub(out.len());
                let (ms, t) = ac_find_all(&ac, &chars, &term_lens, ci, remaining);
                if t { trunc = true; }
                for m in ms {
                    let (line, col) = line_col_of(&ls, m.start);
                    let mt: String = chars[m.start..(m.start + m.len).min(chars.len())].iter().collect();
                    let v = make_violation(pack, rule, Viol {
                        path: np.clone(), message: format!("命中禁用词 {:?}", mt), expected: None, found: Some(mt.clone()), fix: None,
                        offset: Some(m.start), line: Some(line), column: Some(col), match_text: Some(mt), context: Some(context_of(&chars, m.start, m.len)), details: Some(json!({"term": terms[m.term_idx]})),
                    });
                    push_capped(&mut out, &mut trunc, cap, v);
                }
            }
        }
        "required_fields" => {
            let fields: Vec<String> = params.get("fields").and_then(Value::as_array).map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
            let non_empty = params.get("non_empty").and_then(Value::as_bool).unwrap_or(false);
            for (np, node) in &nodes {
                let Some(o) = node.as_object() else {
                    push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: np.clone(), message: format!("需要 object 才能检查必填字段，实际 {}", type_name(node)), expected: Some("object".into()), found: Some(type_name(node).into()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"fields": fields})) }));
                    continue;
                };
                for f in &fields {
                    let fp = format!("{np}.{f}");
                    match o.get(f) {
                        None | Some(Value::Null) => {
                            push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: fp, message: format!("缺少必含字段 {f}"), expected: Some(format!("field:{f}")), found: Some("null".into()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"field": f})) }));
                        }
                        Some(Value::String(s)) if non_empty && s.trim().is_empty() => {
                            push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: fp, message: format!("必含字段 {f} 为空（non_empty=true）"), expected: Some(format!("non-empty:{f}")), found: Some("empty string".into()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"field": f, "non_empty": true})) }));
                        }
                        Some(Value::Array(a)) if non_empty && a.is_empty() => {
                            push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: fp, message: format!("必含字段 {f} 为空数组（non_empty=true）"), expected: Some(format!("non-empty:{f}")), found: Some("empty array".into()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"field": f, "non_empty": true})) }));
                        }
                        Some(Value::Object(m)) if non_empty && m.is_empty() => {
                            push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: fp, message: format!("必含字段 {f} 为空对象（non_empty=true）"), expected: Some(format!("non-empty:{f}")), found: Some("empty object".into()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"field": f, "non_empty": true})) }));
                        }
                        Some(_) => {}
                    }
                }
            }
        }
        "length" => {
            let min = params.get("min").and_then(Value::as_u64);
            let max = params.get("max").and_then(Value::as_u64);
            for (np, node) in &nodes {
                let Some(s) = node.as_str() else {
                    push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: np.clone(), message: format!("需要文本字符串，实际 {}", type_name(node)), expected: Some("string".into()), found: Some(type_name(node).into()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"kind": kind})) }));
                    continue;
                };
                let n = count_chars_lf(s) as u64;
                if let Some(m) = min {
                    if n < m {
                        push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: np.clone(), message: format!("长度 {n} < min {m}（差 {} 字符）", m - n), expected: Some(format!("chars>={m}")), found: Some(format!("{n}")), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"unit":"chars","actual": n, "min": m, "max": max})) }));
                    }
                }
                if let Some(m) = max {
                    if n > m {
                        push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: np.clone(), message: format!("长度 {n} > max {m}（超 {} 字符）", n - m), expected: Some(format!("chars<={m}")), found: Some(format!("{n}")), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"unit":"chars","actual": n, "min": min, "max": m})) }));
                    }
                }
            }
        }
        "tone" => {
            let required: Vec<String> = params.get("required_markers").and_then(Value::as_array).map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
            let forbidden: Vec<String> = params.get("forbidden_markers").and_then(Value::as_array).map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
            let ci = params.get("case_insensitive").and_then(Value::as_bool).unwrap_or(false);
            let ac = ac_build(&forbidden, ci);
            let term_lens: Vec<usize> = forbidden.iter().map(|t| t.chars().count()).collect();
            for (np, node) in &nodes {
                let Some(s) = node.as_str() else {
                    push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: np.clone(), message: format!("需要文本字符串，实际 {}", type_name(node)), expected: Some("string".into()), found: Some(type_name(node).into()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"kind": kind})) }));
                    continue;
                };
                let hay = if ci { s.to_ascii_lowercase() } else { s.to_string() };
                for term in &required {
                    let needle = if ci { term.to_ascii_lowercase() } else { term.clone() };
                    if !hay.contains(&needle) {
                        push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: np.clone(), message: format!("缺少语气标记 {term:?}"), expected: Some(term.clone()), found: Some("null".into()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"marker": term, "mode": "required"})) }));
                    }
                }
                if !forbidden.is_empty() {
                    let chars: Vec<char> = s.chars().collect();
                    let ls = line_starts_of(&chars);
                    let cap_now = cap.saturating_sub(out.len()).max(1);
                    let (ms, t) = ac_find_all(&ac, &chars, &term_lens, ci, cap_now);
                    if t { trunc = true; }
                    for m in ms {
                        let (line, col) = line_col_of(&ls, m.start);
                        let mt: String = chars[m.start..(m.start + m.len).min(chars.len())].iter().collect();
                        let v = make_violation(pack, rule, Viol {
                            path: np.clone(), message: format!("命中语气禁用标记 {:?}", mt), expected: None, found: Some(mt.clone()), fix: None,
                            offset: Some(m.start), line: Some(line), column: Some(col), match_text: Some(mt), context: Some(context_of(&chars, m.start, m.len)), details: Some(json!({"marker": forbidden[m.term_idx], "mode": "forbidden"})),
                        });
                        push_capped(&mut out, &mut trunc, cap, v);
                    }
                }
            }
        }
        "citation" => {
            let syntax = params.get("syntax").and_then(Value::as_str).unwrap_or("[id]");
            let require_ref = params.get("require_ref").and_then(Value::as_bool).unwrap_or(false);
            let min = params.get("min").and_then(Value::as_u64).unwrap_or(0);
            let refs: Vec<String> = params.get("refs").and_then(Value::as_array).map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
            for (np, node) in &nodes {
                let Some(s) = node.as_str() else {
                    push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: np.clone(), message: format!("需要文本字符串，实际 {}", type_name(node)), expected: Some("string".into()), found: Some(type_name(node).into()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"kind": kind})) }));
                    continue;
                };
                if require_ref {
                    let tokens = citation_tokens(s, syntax);
                    if (tokens.len() as u64) < min {
                        push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: np.clone(), message: format!("缺少引用标记：需要至少 {min} 处 {syntax} 形式引用，实际 {} 处", tokens.len()), expected: Some(format!(">={min} citations in syntax {syntax}")), found: Some(format!("{} citations", tokens.len())), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"require_ref": true, "min": min, "syntax": syntax, "citations": tokens.len()})) }));
                    }
                }
                for rf in &refs {
                    let marker = syntax.replacen("id", rf, 1);
                    if !s.contains(&marker) {
                        push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: np.clone(), message: format!("缺少引用 {marker}（引用 id {rf}）"), expected: Some(marker.clone()), found: Some("null".into()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: Some(json!({"ref": rf, "marker": marker, "syntax": syntax})) }));
                    }
                }
            }
        }
        _ => {
            push_capped(&mut out, &mut trunc, cap, make_violation(pack, rule, Viol { path: "$".into(), message: format!("未知 rule kind：{kind:?}（跳过=fail-closed 记为违规；先 validate 包）"), expected: None, found: Some(kind.to_string()), fix: None, offset: None, line: None, column: None, match_text: None, context: None, details: None }));
        }
    }
    (out, trunc)
}

struct EvalState {
    violations: Vec<Value>,
    rules: Vec<Value>,
    applied_disabled: BTreeSet<String>,
    errors: u64,
    warnings: u64,
    checked: u64,
    disabled: u64,
    truncated: bool,
}

/// 对若干包（每个包带挂接处 disabled 列表）判定；返回 nf-constraint-report/1（无时间戳，确定性）。
fn build_report(packs: &[(Value, Vec<String>)], request_disabled: &BTreeSet<String>, output: &Value, target_kind: &str, target_digest: String) -> Value {
    let mut st = EvalState { violations: Vec::new(), rules: Vec::new(), applied_disabled: BTreeSet::new(), errors: 0, warnings: 0, checked: 0, disabled: 0, truncated: false };
    let mut pack_metas: Vec<Value> = Vec::new();
    for (pack, att_disabled) in packs {
        let pid = sv(pack, "id").to_string();
        let pver = sv(pack, "version").to_string();
        let pdig = sv(pack, "pack_digest").to_string();
        let rules: Vec<Value> = pack.get("rules").and_then(Value::as_array).cloned().unwrap_or_default();
        let enabled_rules = rules.iter().filter(|r| r.get("enabled").and_then(Value::as_bool).unwrap_or(true)).count();
        pack_metas.push(json!({"id": pid, "version": pver, "title": sv(pack, "title"), "pack_digest": pdig, "rule_count": rules.len(), "enabled_rule_count": enabled_rules}));
        let att_set: BTreeSet<String> = att_disabled.iter().cloned().collect();
        for rule in &rules {
            let rid = sv(rule, "id").to_string();
            let kind = sv(rule, "kind").to_string();
            let level = sv(rule, "level").to_string();
            let enabled = rule.get("enabled").and_then(Value::as_bool).unwrap_or(true);
            let mut status = "passed";
            let mut disabled_by: Value = Value::Null;
            let mut vcount = 0usize;
            if !enabled {
                status = "disabled"; disabled_by = json!("pack"); st.disabled += 1;
            } else if att_set.contains(&rid) {
                status = "disabled"; disabled_by = json!("attachment"); st.disabled += 1; st.applied_disabled.insert(rid.clone());
            } else if request_disabled.contains(&rid) {
                status = "disabled"; disabled_by = json!("request"); st.disabled += 1; st.applied_disabled.insert(rid.clone());
            } else {
                st.checked += 1;
                let remaining = MAX_VIOLATIONS.saturating_sub(st.violations.len());
                let cap = remaining.max(1);
                let (vs, t) = eval_rule(pack, rule, output, cap);
                if t { st.truncated = true; }
                if !vs.is_empty() { status = "violated"; }
                let add = vs.len().min(remaining);
                for v in &vs[..add] {
                    if sv(v, "severity") == "warning" { st.warnings += 1; } else { st.errors += 1; }
                }
                if remaining == 0 && !vs.is_empty() { st.truncated = true; }
                st.violations.extend(vs.into_iter().take(add));
                vcount = add;
            }
            st.rules.push(json!({"pack_id": pid, "pack_version": pver, "rule_id": rid, "kind": kind, "level": level, "status": status, "disabled_by": disabled_by, "violations": vcount}));
        }
    }
    let vcount = st.violations.len();
    let passed = vcount == 0;
    let disabled_list: Vec<String> = st.applied_disabled.into_iter().collect();
    let mut report = json!({
        "schema": "nf-constraint-report/1",
        "passed": passed,
        "truncated": st.truncated,
        "packs": pack_metas,
        "disabled_rules": disabled_list,
        "rules": st.rules,
        "violations": st.violations,
        "counts": {"errors": st.errors, "warnings": st.warnings, "violations": vcount, "rules_checked": st.checked, "rules_disabled": st.disabled},
        "target": {"kind": target_kind, "digest": target_digest},
    });
    let rd = dg(&report);
    if let Some(o) = report.as_object_mut() { o.insert("report_digest".into(), json!(rd)); }
    report
}

// ================================================================ integrations (candidate gate / context / task)

fn attachment_disabled(a: &Value) -> Vec<String> {
    a.get("disabled_rules").and_then(Value::as_array).map(|arr| arr.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default()
}

fn pack_ref_issues(pack: &Value, disabled: &[String], path: &str) -> Option<Vec<Value>> {
    let known: BTreeSet<&str> = pack.get("rules").and_then(Value::as_array).iter().flat_map(|a| a.iter()).filter_map(|r| r.get("id").and_then(Value::as_str)).collect();
    let mut out = Vec::new();
    for (j, d) in disabled.iter().enumerate() {
        if !known.contains(d.as_str()) {
            out.push(json!({"code": "NF-CPT-006", "severity": "error", "path": format!("{path}.disabled_rules[{j}]"), "message": format!("disabled_rules 里的 rule id {d:?} 不在约束包 {}@{} 中", sv(pack, "id"), sv(pack, "version")), "fix": "只列该 pinned 版本包里真实存在的 rule id（先 nf constraint show 看规则）"}));
        }
    }
    if out.is_empty() { None } else { Some(out) }
}

/// V6-46 candidate 门：读 task.constraint_packs，解析 pinned 包并判 output；返回 (issues, checks)。
/// 违规 issue code=NF-CPT-030（severity error/warning→候选 issue 的 error/warn）；挂接解析失败 code=NF-CPT-031。
pub fn evaluate_attached(root: &Path, task: &Value, output: &Value) -> (Vec<Value>, Vec<Value>) {
    let mut issues: Vec<Value> = Vec::new();
    let mut checks: Vec<Value> = Vec::new();
    let Some(arr) = task.get("constraint_packs").and_then(Value::as_array) else { return (issues, checks); };
    if arr.is_empty() { return (issues, checks); }
    let mut packs: Vec<(Value, Vec<String>)> = Vec::new();
    for (i, att) in arr.iter().enumerate() {
        let rp = format!("$.constraint_packs[{i}]");
        let id = sv(att, "id").to_string();
        let ver = sv(att, "version").to_string();
        let dig = sv(att, "digest").to_string();
        let disabled = attachment_disabled(att);
        let path = root.join(PACKS_DIR).join(&id).join(format!("{ver}.json"));
        match load_pack_by_ref(root, &id, &ver, Some(&dig)) {
            Err(e) => {
                issues.push(json!({
                    "code": "NF-CPT-031", "severity": "error", "path": rp,
                    "message": format!("候选挂接的约束包 {id}@{ver} 无法解析（{}）：{}", e.code, e.message),
                    "fix": format!("恢复/重新 nf constraint save 该 pinned 包 {id}@{ver}（digest {dig}）；或对任务重新 nf constraint attach 可用版本生成新 task；不能入稿"),
                }));
                checks.push(json!({"id": format!("constraint_pack:{id}@{ver}"), "kind": "constraint_pack", "verdict": "fail", "path": rp, "message": format!("约束包 {id}@{ver} 无法解析：{}", e.message)}));
                continue;
            }
            Ok(pack) => {
                if let Some(dis) = pack_ref_issues(&pack, &disabled, &rp) {
                    for d in dis {
                        issues.push(json!({"code": "NF-CPT-006", "severity": "error", "path": sv(&d, "path"), "message": sv(&d, "message"), "fix": sv(&d, "fix")}));
                    }
                }
                let _ = path;
                packs.push((pack, disabled));
            }
        }
    }
    if packs.is_empty() { return (issues, checks); }
    let report = build_report(&packs, &BTreeSet::new(), output, "output", dg(output));
    for v in report.get("violations").and_then(Value::as_array).cloned().unwrap_or_default() {
        let sev = if sv(&v, "severity") == "warning" { "warn" } else { "error" };
        let detail_path: Vec<String> = Vec::new();
        let _ = detail_path;
        let mut issue = Map::new();
        issue.insert("code".into(), json!(VIOLATION_CODE));
        issue.insert("severity".into(), json!(sev));
        issue.insert("path".into(), v.get("path").cloned().unwrap_or(json!("$")));
        issue.insert("message".into(), json!(format!("约束包 {}@{} rule {}：{}", sv(&v, "pack_id"), sv(&v, "pack_version"), sv(&v, "rule_id"), sv(&v, "message"))));
        issue.insert("fix".into(), v.get("fix").cloned().unwrap_or(Value::Null));
        for k in ["rule_id", "rule_kind", "level", "pack_id", "pack_version", "pack_digest", "expected", "found", "offset", "line", "column", "match", "context", "details"] {
            if let Some(x) = v.get(k) { issue.insert(k.to_string(), x.clone()); }
        }
        issues.push(Value::Object(issue));
    }
    let vlist = report.get("violations").and_then(Value::as_array).cloned().unwrap_or_default();
    for (idx, (pack, disabled)) in packs.iter().enumerate() {
        let pid = sv(pack, "id");
        let pver = sv(pack, "version");
        let rlist = report.get("rules").and_then(Value::as_array).cloned().unwrap_or_default();
        let mine: Vec<&Value> = rlist.iter().filter(|r| sv(r, "pack_id") == pid && sv(r, "pack_version") == pver).collect();
        let violated: Vec<Value> = mine.iter().filter(|r| sv(r, "status") == "violated").map(|r| r.get("rule_id").cloned().unwrap_or(Value::Null)).collect();
        let nviol = vlist.iter().filter(|v| sv(v, "pack_id") == pid && sv(v, "pack_version") == pver).count();
        let verdict = if violated.is_empty() && nviol == 0 { "pass" } else { "fail" };
        checks.push(json!({
            "id": format!("constraint_pack:{pid}@{pver}"), "kind": "constraint_pack", "verdict": verdict,
            "path": format!("$.constraint_packs[{idx}]"),
            "message": format!("约束包 {pid}@{pver}：{}", if verdict == "pass" { "全部启用规则通过".to_string() } else { format!("违规 {nviol} 条") }),
            "pack": {"id": pid, "version": pver, "digest": sv(pack, "pack_digest")},
            "violations": nviol, "violated_rules": violated, "disabled_rules": disabled,
        }));
    }
    (issues, checks)
}

pub struct ContextPackItem {
    pub ref_id: String,
    pub path: String,
    pub digest: String,
    pub text: String,
}

fn pack_context_text(pack: &Value, disabled: &BTreeSet<String>) -> String {
    let rules: Vec<Value> = pack.get("rules").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut active: Vec<&Value> = Vec::new();
    let mut off: Vec<String> = Vec::new();
    for r in &rules {
        let rid = sv(r, "id");
        let en = r.get("enabled").and_then(Value::as_bool).unwrap_or(true);
        if !en || disabled.contains(rid) { off.push(rid.to_string()); } else { active.push(r); }
    }
    let mut s = format!("constraint-pack {}@{} digest={} title={}\n", sv(pack, "id"), sv(pack, "version"), sv(pack, "pack_digest"), one_line(sv(pack, "title")));
    if !off.is_empty() { s.push_str(&format!("disabled_rules: {}\n", off.join(","))); }
    if active.is_empty() { s.push_str("active_rules: 0\n"); }
    for r in active {
        s.push_str(&format!("rule {} [{}/{}] {}\n", sv(r, "id"), sv(r, "level"), sv(r, "kind"), one_line(sv(r, "message"))));
        s.push_str(&format!("  params: {}\n", canonical_string_allow_float(r.get("params").unwrap_or(&Value::Null))));
        s.push_str(&format!("  fix: {}\n", one_line(sv(r, "fix"))));
    }
    s
}

/// V6-48 context-assemble 集成：把 task.constraint_packs 的启用规则转成 kind=constraint 的候选上下文项。
/// 缺包/坏包/摘要不符→ Err（code NF-CTX-011 缺包 / NF-CTX-014 不符）；挂接 disabled_rules 指向不存在规则→ NF-CTX-011。
pub fn context_pack_items(root: &Path, task: &Value) -> Result<Vec<ContextPackItem>, CoreError> {
    let mut out: Vec<ContextPackItem> = Vec::new();
    let Some(arr) = task.get("constraint_packs").and_then(Value::as_array) else { return Ok(out); };
    for (i, att) in arr.iter().enumerate() {
        let rp = format!("$.task.constraint_packs[{i}]");
        let id = sv(att, "id").to_string();
        let ver = sv(att, "version").to_string();
        let dig = sv(att, "digest").to_string();
        let disabled = attachment_disabled(att);
        if !valid_pack_id(&id) || !valid_version(&ver) || !hex64(&dig) {
            return Err(err_at("NF-CTX-011", &rp, format!("task.constraint_packs[{i}] 不完整/非法：需 id(cp_*)/version(semver)/digest(64hex)")).with_fix("按 nf-slot-task/1 $defs.constraintPackRef 修；用 nf constraint attach 生成"));
        }
        let pack = match load_pack_by_ref(root, &id, &ver, Some(&dig)) {
            Ok(p) => p,
            Err(e) => {
                let (code, why) = if e.code == "NF-CPT-004" { ("NF-CTX-011", "约束包不存在") } else { ("NF-CTX-014", "约束包摘要/内容不符或损坏") };
                return Err(err_at(code, &rp, format!("task 挂接的约束包 {id}@{ver} 无法解析（{why}）：{}", e.message)).with_fix("用 nf constraint list --root D 查包；恢复该 pinned 版本或重新 attach 可用版本生成新 task"));
            }
        };
        if let Some(dis) = pack_ref_issues(&pack, &disabled, &rp) {
            let first = dis.first().cloned().unwrap_or(Value::Null);
            return Err(err_at("NF-CTX-011", &sv(&first, "path"), sv(&first, "message")).with_fix(sv(&first, "fix")));
        }
        let dis_set: BTreeSet<String> = disabled.into_iter().collect();
        let text = pack_context_text(&pack, &dis_set);
        out.push(ContextPackItem {
            ref_id: format!("constraint_pack:{id}@{ver}"),
            path: format!("{PACKS_DIR}/{id}/{ver}.json#rules"),
            digest: dig,
            text,
        });
    }
    Ok(out)
}

// ================================================================ ops

fn pack_summary(pack: &Value) -> Value {
    let rules = pack.get("rules").and_then(Value::as_array).cloned().unwrap_or_default();
    let en = rules.iter().filter(|r| r.get("enabled").and_then(Value::as_bool).unwrap_or(true)).count();
    json!({"id": sv(pack, "id"), "version": sv(pack, "version"), "title": sv(pack, "title"), "pack_digest": sv(pack, "pack_digest"), "rule_count": rules.len(), "enabled_rule_count": en})
}

fn preview_issue(issues: &[Value], prefix: &str) -> CoreError {
    first_issue_to_error(issues, prefix)
}

pub fn constraint_pack_save_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "pack"], "constraint-pack-save")?;
    let root = req_root(req)?;
    let Some(raw) = req.get("pack") else {
        return Err(err_at("NF-CPT-001", "$.pack", "缺必填字段 pack（nf-constraint-pack/1 对象）"));
    };
    let norm = finalize_pack(raw).map_err(|is| preview_issue(&is, "$.pack"))?;
    let id = sv(&norm, "id").to_string();
    let version = sv(&norm, "version").to_string();
    let digest = sv(&norm, "pack_digest").to_string();
    let path = pack_file_path(&root, &id, &version).map_err(|e| err_at(&e.code, "$.pack", e.message).with_fix(e.fix))?;
    let rel = format!("{PACKS_DIR}/{id}/{version}.json");
    if path.is_file() {
        let bytes = fs::read(&path).map_err(|e| err_at("NF-CPT-010", "$.pack", format!("读取已存在约束包 {rel} 失败：{e}")).with_fix("检查 <root>/constraint-packs 权限后重试"))?;
        let existing: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-CPT-014", "$.pack", format!("已存在约束包 {rel} 不是合法 JSON（被改/损坏）：{e}")).with_fix("恢复该文件；不要手改 constraint-packs/*.json"))?;
        let ex_dig = sv(&existing, "pack_digest").to_string();
        let ex_calc = digest_of_pack_no_digest(&existing);
        if ex_dig != ex_calc || ex_dig != digest {
            return Err(err_at("NF-CPT-005", "$.pack.version", format!("约束包 {id}@{version} 已存在且内容不同（已有 digest {ex_dig}，本次 {digest}）：不可变版本拒绝覆盖；改包请升 version")).with_fix("把 pack.version 升为新的 semver（如 1.0.1/1.1.0）再 save；旧引用仍钉住旧版本"));
        }
        // 幂等：返回已存字节解析出的包（与 norm 等 digest）
        let stored_ok = validate(PACK_SCHEMA_NAME, &existing).is_empty();
        if !stored_ok || ex_calc != digest {
            return Err(err_at("NF-CPT-014", "$.pack", format!("已存在约束包 {rel} 不合 schema 或摘要不符（被改/损坏）")).with_fix("恢复原约束包文件；不要手改 constraint-packs/*.json"));
        }
        return Ok((0, existing));
    }
    let bytes = canonical_string_allow_float(&norm).into_bytes();
    atomic_write(&path, &bytes)?;
    self_check("NF-CPT-040", PACK_SCHEMA_NAME, &norm)?;
    Ok((0, norm))
}

pub fn constraint_pack_show_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "pack_id", "version"], "constraint-pack-show")?;
    let root = req_root(req)?;
    let id = need_str(req, "pack_id")?;
    let version = match opt_str(req, "version")? {
        Some(v) => v,
        None => latest_version(&root, &id)?,
    };
    let pack = load_pack_by_ref(&root, &id, &version, None)?;
    Ok((0, pack))
}

fn list_pack_files(root: &Path) -> Vec<(String, String)> {
    let mut out: Vec<(String, String)> = Vec::new();
    let base = root.join(PACKS_DIR);
    let Ok(rd) = fs::read_dir(&base) else { return out; };
    let mut dirs: Vec<String> = Vec::new();
    for ent in rd.flatten() {
        let name = ent.file_name().to_string_lossy().to_string();
        dirs.push(name);
    }
    dirs.sort();
    for id in dirs {
        let dir = base.join(&id);
        let Ok(rd2) = fs::read_dir(&dir) else { continue; };
        let mut files: Vec<String> = Vec::new();
        for ent in rd2.flatten() {
            let name = ent.file_name().to_string_lossy().to_string();
            files.push(name);
        }
        files.sort();
        for f in files {
            if !f.ends_with(".json") { continue; }
            out.push((id.clone(), f));
        }
    }
    out
}

pub fn constraint_pack_list_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root"], "constraint-pack-list")?;
    let root = req_root(req)?;
    let mut packs: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for (id, f) in list_pack_files(&root) {
        let rel = format!("{PACKS_DIR}/{id}/{f}");
        let stem = f.strip_suffix(".json").unwrap_or(&f).to_string();
        let path = root.join(PACKS_DIR).join(&id).join(&f);
        let bytes = match fs::read(&path) {
            Ok(b) => b,
            Err(e) => {
                invalid.push(json!({"path": rel, "code": "NF-CPT-014", "message": format!("约束包不可读：{e}"), "fix": "恢复 <root>/constraint-packs 文件权限/内容"}));
                continue;
            }
        };
        let v: Value = match serde_json::from_slice(&bytes) {
            Ok(v) => v,
            Err(e) => {
                invalid.push(json!({"path": rel, "code": "NF-CPT-014", "message": format!("约束包不是合法 JSON（被改/损坏）：{e}"), "fix": "恢复原版本约束包；不要手改 constraint-packs/*.json"}));
                continue;
            }
        };
        let mut code = String::new();
        let mut msg = String::new();
        let mut fix = "恢复原版本约束包；改包必须用新 version 重新 nf constraint save".to_string();
        let ivs = validate(PACK_SCHEMA_NAME, &v);
        if let Some(i) = ivs.first() {
            code = "NF-CPT-014".into();
            msg = format!("约束包不合 nf-constraint-pack/1（被改/损坏）：{}", i.message);
            fix = format!("按 app/schema/nf-constraint-pack.schema.json 修（path {}）", i.path);
        } else if sv(&v, "id") != id || sv(&v, "version") != stem {
            code = "NF-CPT-014".into();
            msg = format!("约束包内 id/version（{}@{}）与路径 {id}/{stem} 不符（被改名/移动）", sv(&v, "id"), sv(&v, "version"));
        } else if sv(&v, "pack_digest") != digest_of_pack_no_digest(&v) {
            code = "NF-CPT-014".into();
            msg = format!("约束包 {id}@{stem} pack_digest 复算不符（被改/伪造）");
        } else if normalize_pack(&v).map(|n| digest_of_pack_no_digest(&n) != digest_of_pack_no_digest(&v)).unwrap_or(true) {
            code = "NF-CPT-014".into();
            msg = format!("约束包 {id}@{stem} 不是归一化形式（被改/手写）");
        }
        if !code.is_empty() {
            invalid.push(json!({"path": rel, "code": code, "message": msg, "fix": fix}));
            continue;
        }
        packs.push(pack_summary(&v));
    }
    packs.sort_by(|a, b| {
        let ka = (sv(a, "id").to_string(), parse_semver(sv(a, "version")).unwrap_or((0, 0, 0)));
        let kb = (sv(b, "id").to_string(), parse_semver(sv(b, "version")).unwrap_or((0, 0, 0)));
        ka.cmp(&kb)
    });
    invalid.sort_by(|a, b| sv(a, "path").cmp(sv(b, "path")));
    let list_digest = dg(&json!({"packs": packs, "invalid": invalid}));
    let out = json!({"schema": "nf-constraint-list/1", "count": packs.len(), "packs": packs, "invalid": invalid, "list_digest": list_digest});
    self_check("NF-CPT-040", LIST_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

pub fn constraint_pack_validate_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "pack", "pack_id", "version"], "constraint-pack-validate")?;
    let has_pack = req.get("pack").filter(|v| !v.is_null()).is_some();
    let has_id = opt_str(req, "pack_id")?.is_some();
    if has_pack && has_id {
        return Err(err_at("NF-CPT-001", "$.pack", "pack 与 pack_id 只能给一个（内联包或已存包）"));
    }
    if !has_pack && !has_id {
        return Err(err_at("NF-CPT-001", "$.pack", "缺必填：给 pack（内联约束包）或 root+pack_id[+version]（已存包）"));
    }
    let (source, pack_opt, issues, dig_opt): (&str, Option<Value>, Vec<Value>, Option<String>);
    if has_pack {
        let raw = req.get("pack").cloned().unwrap_or(Value::Null);
        let (p, mut is) = match finalize_pack(&raw) {
            Ok(v) => (Some(v), Vec::new()),
            Err(is) => (None, is),
        };
        for i in is.iter_mut() {
            let p = sv(i, "path").to_string();
            if let Some(o) = i.as_object_mut() {
                o.insert("path".into(), json!(if p == "$" { "$.pack".to_string() } else { format!("$.pack{}", &p[1..]) }));
            }
        }
        dig_opt = p.as_ref().map(|v| sv(v, "pack_digest").to_string());
        source = "inline"; pack_opt = p; issues = is;
    } else {
        source = "stored";
        let root = match req_root(req) { Ok(r) => r, Err(e) => {
            let issue = json!({"code": "NF-CPT-001", "severity": "error", "path": "$.root", "message": e.message, "fix": e.fix});
            let mut report = json!({"schema": "nf-constraint-validate/1", "ok": false, "source": "stored", "pack": null, "pack_digest": null, "issues": [issue]});
            let vd = dg(&report);
            report["validate_digest"] = json!(vd.clone());
            let _ = self_check("NF-CPT-040", VALIDATE_SCHEMA_NAME, &report);
            return Ok((0, report));
        } };
        let id = opt_str(req, "pack_id")?.unwrap_or_default();
        let res = (|| -> Result<Value, CoreError> {
            let version = match opt_str(req, "version")? { Some(v) => v, None => latest_version(&root, &id)? };
            load_pack_by_ref(&root, &id, &version, None)
        })();
        match res {
            Ok(p) => { dig_opt = Some(sv(&p, "pack_digest").to_string()); pack_opt = Some(p); issues = Vec::new(); }
            Err(e) => {
                issues = vec![json!({"code": e.code, "severity": "error", "path": e.path.clone().unwrap_or_else(|| "$".to_string()), "message": e.message, "fix": e.fix})];
                pack_opt = None; dig_opt = None;
            }
        }
    }
    let ok = issues.is_empty();
    let mut report = json!({
        "schema": "nf-constraint-validate/1", "ok": ok, "source": source,
        "pack": pack_opt.unwrap_or(Value::Null), "pack_digest": dig_opt.map(|s| json!(s)).unwrap_or(Value::Null),
        "issues": issues,
    });
    let vd = dg(&report);
    if let Some(o) = report.as_object_mut() { o.insert("validate_digest".into(), json!(vd)); }
    self_check("NF-CPT-040", VALIDATE_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

fn parse_disabled_list(v: &Value, path: &str) -> Result<Vec<String>, CoreError> {
    let Some(arr) = v.as_array() else {
        return Err(err_at("NF-CPT-001", path, "disabled_rules 必须是 rule id 字符串数组"));
    };
    if arr.len() > 64 {
        return Err(err_at("NF-CPT-001", path, format!("disabled_rules 最多 64 项（实际 {}）", arr.len())));
    }
    let mut out: Vec<String> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    for (j, x) in arr.iter().enumerate() {
        let Some(s) = x.as_str() else {
            return Err(err_at("NF-CPT-001", &format!("{path}[{j}]"), "disabled_rules 项必须是 string"));
        };
        if !valid_rule_id(s) {
            return Err(err_at("NF-CPT-006", &format!("{path}[{j}]"), format!("disabled_rules 项非法：{s:?}（^[a-z][a-z0-9_]{{0,39}}$）")));
        }
        if seen.insert(s.to_string()) { out.push(s.to_string()); }
    }
    Ok(out)
}

pub fn constraint_eval_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "pack", "pack_id", "version", "digest", "packs", "output", "text", "disabled_rules"], "constraint-eval")?;
    let root_opt = opt_root(req)?;
    let has_pack = req.get("pack").filter(|v| !v.is_null()).is_some();
    let has_id = opt_str(req, "pack_id")?.is_some();
    let has_packs = req.get("packs").filter(|v| !v.is_null()).is_some();
    let modes = (has_pack as u8) + (has_id as u8) + (has_packs as u8);
    if modes != 1 {
        return Err(err_at("NF-CPT-001", "$.pack", "pack / pack_id / packs 必须且只能给一个（内联包、单包引用、或 packs[] 多包）"));
    }
    if !has_pack && root_opt.is_none() {
        return Err(err_at("NF-CPT-001", "$.root", "用 pack_id/packs 时必须给 root（约束包存于 <root>/constraint-packs）"));
    }
    if (opt_str(req, "version")?.is_some() || opt_str(req, "digest")?.is_some()) && !has_id {
        return Err(err_at("NF-CPT-001", "$.version", "version/digest 只能与 pack_id 一并用"));
    }
    let has_output = req.get("output").is_some();
    let has_text = req.get("text").filter(|v| !v.is_null()).is_some();
    if has_output == has_text {
        return Err(err_at("NF-CPT-001", "$.output", "output（任意 JSON）与 text（字符串）必须且只能给一个"));
    }
    let (output, target_kind, target_digest): (Value, &str, String) = if has_text {
        let Some(t) = req.get("text").and_then(Value::as_str) else {
            return Err(err_at("NF-CPT-001", "$.text", "text 必须是 string"));
        };
        if t.len() > MAX_TEXT_BYTES {
            return Err(err_at("NF-CPT-001", "$.text", format!("text 过大（{} 字节 > {MAX_TEXT_BYTES}）；拒绝无界判定", t.len())).with_fix("拆分/缩短文本；单项判定 ≤8MiB"));
        }
        (json!({"text": t}), "text", sha_text(t))
    } else {
        let o = req.get("output").cloned().unwrap_or(Value::Null);
        let d = dg(&o);
        (o, "output", d)
    };
    let root = root_opt.unwrap_or_else(|| PathBuf::from("."));
    let mut packs_with_disabled: Vec<(Value, Vec<String>)> = Vec::new();
    let mut all_rule_ids: BTreeSet<String> = BTreeSet::new();
    if has_pack {
        let raw = req.get("pack").cloned().unwrap_or(Value::Null);
        let norm = finalize_pack(&raw).map_err(|is| preview_issue(&is, "$.pack"))?;
        for r in norm.get("rules").and_then(Value::as_array).cloned().unwrap_or_default() { all_rule_ids.insert(sv(&r, "id").to_string()); }
        packs_with_disabled.push((norm, Vec::new()));
    } else if has_id {
        let id = opt_str(req, "pack_id")?.unwrap_or_default();
        let version = match opt_str(req, "version")? { Some(v) => v, None => latest_version(&root, &id)? };
        let exp = opt_str(req, "digest")?;
        if let Some(d) = &exp {
            if !hex64(d) { return Err(err_at("NF-CPT-001", "$.digest", "digest 必须是 64 位小写 hex（sha256）")); }
        }
        let pack = load_pack_by_ref(&root, &id, &version, exp.as_deref())?;
        for r in pack.get("rules").and_then(Value::as_array).cloned().unwrap_or_default() { all_rule_ids.insert(sv(&r, "id").to_string()); }
        packs_with_disabled.push((pack, Vec::new()));
    } else {
        let Some(arr) = req.get("packs").and_then(Value::as_array) else {
            return Err(err_at("NF-CPT-001", "$.packs", "packs 必须是数组（每项 {id,version?,digest?,disabled_rules?}）"));
        };
        if arr.is_empty() || arr.len() > 16 {
            return Err(err_at("NF-CPT-001", "$.packs", format!("packs 需要 1..=16 项（实际 {}）", arr.len())));
        }
        for (i, item) in arr.iter().enumerate() {
            let p = format!("$.packs[{i}]");
            let Some(o) = item.as_object() else { return Err(err_at("NF-CPT-001", &p, "packs[] 每项必须是 object {id,version?,digest?,disabled_rules?}")); };
            for k in o.keys() { if !["id", "version", "digest", "disabled_rules"].contains(&k.as_str()) { return Err(err_at("NF-CPT-001", &format!("{p}.{k}"), format!("packs[] 项不接受字段 {k}"))); } }
            let id = match o.get("id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()) { Some(s) => s.to_string(), None => return Err(err_at("NF-CPT-001", &format!("{p}.id"), "packs[] 每项缺 id")) };
            let version = match o.get("version") { None | Some(Value::Null) => latest_version(&root, &id)?, Some(Value::String(s)) => s.trim().to_string(), Some(_) => return Err(err_at("NF-CPT-001", &format!("{p}.version"), "version 必须是 string")) };
            let exp = match o.get("digest") { None | Some(Value::Null) => None, Some(Value::String(s)) if hex64(s) => Some(s.clone()), Some(_) => return Err(err_at("NF-CPT-001", &format!("{p}.digest"), "digest 必须是 64 位小写 hex")) };
            let pack = load_pack_by_ref(&root, &id, &version, exp.as_deref())?;
            let disabled = match o.get("disabled_rules") { None | Some(Value::Null) => Vec::new(), Some(v) => parse_disabled_list(v, &format!("{p}.disabled_rules"))? };
            if let Some(is) = pack_ref_issues(&pack, &disabled, &p) {
                let first = is.first().cloned().unwrap_or(Value::Null);
                return Err(err_at(sv(&first, "code"), sv(&first, "path"), sv(&first, "message")).with_fix(sv(&first, "fix")));
            }
            for r in pack.get("rules").and_then(Value::as_array).cloned().unwrap_or_default() { all_rule_ids.insert(sv(&r, "id").to_string()); }
            packs_with_disabled.push((pack, disabled));
        }
    }
    let mut request_disabled: BTreeSet<String> = BTreeSet::new();
    if let Some(v) = req.get("disabled_rules").filter(|v| !v.is_null()) {
        let list = parse_disabled_list(v, "$.disabled_rules")?;
        for (j, d) in list.iter().enumerate() {
            if !all_rule_ids.contains(d) {
                return Err(err_at("NF-CPT-006", &format!("$.disabled_rules[{j}]"), format!("disabled_rules 里的 rule id {d:?} 不在被判定包的规则中")).with_fix("只 disable 所选包里真实存在的 rule id；或写错名字会静默失效，故 fail-closed"));
            }
            request_disabled.insert(d.clone());
        }
    }
    let report = build_report(&packs_with_disabled, &request_disabled, &output, target_kind, target_digest);
    self_check("NF-CPT-040", REPORT_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

pub fn constraint_attach_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "target", "task_id", "recipe_path", "pack_id", "version", "digest", "disabled_rules", "confirm", "reason", "by", "at"], "constraint-attach")?;
    let root = req_root(req)?;
    let confirm = req.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm {
        return Err(err_at("NF-CPT-032", "$.confirm", "constraint-attach 被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写"));
    }
    let reason = req.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-CPT-033", "$.reason", "constraint-attach 被拒绝：reason 为空（挂接需显式原因）；零写"));
    }
    let target = need_str(req, "target")?;
    if target != "task" && target != "recipe" {
        return Err(err_at("NF-CPT-001", "$.target", format!("未知 target {target:?}（只允许 task|recipe）")));
    }
    let by = opt_str(req, "by")?.unwrap_or_else(|| "local".to_string());
    let at = opt_str(req, "at")?.unwrap_or_else(now_iso);
    let pack_id = need_str(req, "pack_id")?;
    let version_in = opt_str(req, "version")?;
    let exp = match opt_str(req, "digest")? {
        Some(d) if hex64(&d) => Some(d),
        Some(_) => return Err(err_at("NF-CPT-001", "$.digest", "digest 必须是 64 位小写 hex（sha256）")),
        None => None,
    };
    let disabled = match req.get("disabled_rules").filter(|v| !v.is_null()) {
        None => Vec::new(),
        Some(v) => parse_disabled_list(v, "$.disabled_rules")?,
    };
    let version = match &version_in { Some(v) => v.clone(), None => latest_version(&root, &pack_id)? };
    let pack = load_pack_by_ref(&root, &pack_id, &version, exp.as_deref())?;
    if let Some(is) = pack_ref_issues(&pack, &disabled, "$") {
        let first = is.first().cloned().unwrap_or(Value::Null);
        return Err(err_at(sv(&first, "code"), sv(&first, "path"), sv(&first, "message")).with_fix(sv(&first, "fix")));
    }
    let mut disabled_sorted = disabled.clone();
    disabled_sorted.sort();
    let pdig = sv(&pack, "pack_digest").to_string();
    let attachment = json!({"id": pack_id, "version": version, "digest": pdig, "disabled_rules": disabled_sorted});
    let (target_kind, target_id, previous_target_id, target_path, target_digest, already, changed): (&str, String, Value, String, String, bool, bool);
    if target == "task" {
        let task_id = need_str(req, "task_id")?;
        if req.get("recipe_path").filter(|v| !v.is_null()).is_some() {
            return Err(err_at("NF-CPT-001", "$.recipe_path", "target=task 时不能给 recipe_path"));
        }
        if !(task_id.len() == 19 && task_id.starts_with("st_") && task_id[3..].bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))) {
            return Err(err_at("NF-CPT-020", "$.task_id", format!("task_id 非法：{task_id:?}（应为 st_<16 位小写 hex>）")));
        }
        let shown = match crate::slot_task::slot_task_show_op(&json!({"root": root.to_string_lossy(), "task_id": task_id})) {
            Ok((0, r)) => r,
            Ok((_, r)) => {
                let is = r.get("issues").and_then(Value::as_array).cloned().unwrap_or_default();
                let first = is.first().cloned().unwrap_or(Value::Null);
                return Err(err_at("NF-CPT-020", "$.task_id", format!("任务 {task_id} 校验不过，无法挂接：{}", sv(&first, "message"))).with_fix(sv(&first, "fix")));
            }
            Err(e) => {
                return Err(err_at("NF-CPT-020", "$.task_id", format!("读取/校验任务 {task_id} 失败：{} [{}]", e.message, e.code)).with_fix("用 nf slot-task show --root D --id st_… 核对任务；被改的任务不要用"));
            }
        };
        let Some(mut draft) = shown.get("task").cloned().filter(|v| v.is_object()) else {
            return Err(err_at("NF-CPT-020", "$.task_id", format!("任务 {task_id} 的校验报告缺 task（内部不一致）")));
        };
        let mut list: Vec<Value> = draft.get("constraint_packs").and_then(Value::as_array).cloned().unwrap_or_default();
        let mut found = false;
        for it in list.iter_mut() {
            if sv(it, "id") == pack_id || sv(it, "id") == sv(&attachment, "id") {
                *it = attachment.clone();
                found = true;
                break;
            }
        }
        if !found { list.push(attachment.clone()); }
        if let Some(o) = draft.as_object_mut() {
            // 旧 id/task_digest 是旧合同的派生值：去掉后由 slot-task-create 重新派生新的 task_digest/id（旧任务文件保持不动=旧引用 pinned）。
            o.remove("id");
            o.remove("task_digest");
            o.insert("constraint_packs".into(), Value::Array(list));
        }
        let created = crate::slot_task::slot_task_create_op(&json!({"root": root.to_string_lossy(), "task": draft, "confirm": true, "reason": reason, "by": by, "at": at}));
        match created {
            Ok((0, r)) => {
                already = r.get("already").and_then(Value::as_bool).unwrap_or(false);
                changed = r.get("changed").and_then(Value::as_bool).unwrap_or(!already);
                target_kind = "task";
                target_id = sv(&r, "task_id").to_string();
                previous_target_id = json!(task_id);
                target_path = sv(&r, "task_path").to_string();
                target_digest = sv(&r, "task_digest").to_string();
            }
            Ok((_, r)) => {
                let is = r.get("issues").and_then(Value::as_array).cloned().unwrap_or_default();
                let first = is.first().cloned().unwrap_or(Value::Null);
                return Err(err_at("NF-CPT-021", "$.task_id", format!("挂接后任务校验不过：{}", sv(&first, "message"))).with_fix(sv(&first, "fix")));
            }
            Err(e) => {
                let code = if e.code == "NF-STASK-034" { "NF-CPT-010" } else { "NF-CPT-021" };
                return Err(err_at(code, "$.task_id", format!("写入新任务版本失败：{} [{}]", e.message, e.code)).with_fix(e.fix));
            }
        }
    } else {
        let recipe_path_raw = need_str(req, "recipe_path")?;
        if req.get("task_id").filter(|v| !v.is_null()).is_some() {
            return Err(err_at("NF-CPT-001", "$.task_id", "target=recipe 时不能给 task_id"));
        }
        let rel = normalize_rel(&recipe_path_raw).map_err(|e| err_at("NF-CPT-021", "$.recipe_path", format!("recipe_path 非法：{e}（{recipe_path_raw:?}）")).with_fix("给 root 内相对路径，如 recipes/rcp-xxx.json"))?;
        let path = root.join(&rel);
        if !path.is_file() {
            return Err(err_at("NF-CPT-021", "$.recipe_path", format!("recipe 不存在：{rel}（root 内相对路径）")).with_fix("给已存在的 nf-recipe/1 文件路径（<root>/recipes/*.json）"));
        }
        let bytes = fs::read(&path).map_err(|e| err_at("NF-CPT-021", "$.recipe_path", format!("读取 recipe 失败（{rel}）：{e}")))?;
        let mut recipe: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-CPT-021", "$.recipe_path", format!("recipe 不是合法 JSON（{rel}）：{e}")))?;
        let ivs = validate("nf-recipe", &recipe);
        if let Some(i) = ivs.first() {
            return Err(err_at("NF-CPT-021", &i.path, format!("recipe 不合 nf-recipe/1（{rel}）：{}", i.message)).with_fix("先用 nf recipe validate 校验配方，再 attach"));
        }
        let mut list: Vec<Value> = recipe.get("constraint_packs").and_then(Value::as_array).cloned().unwrap_or_default();
        let before = list.clone();
        let mut found = false;
        for it in list.iter_mut() {
            if sv(it, "id") == pack_id || sv(it, "id") == sv(&attachment, "id") {
                *it = attachment.clone();
                found = true;
                break;
            }
        }
        if !found { list.push(attachment.clone()); }
        if before == list {
            already = true; changed = false;
        } else {
            already = false; changed = true;
            if let Some(o) = recipe.as_object_mut() { o.insert("constraint_packs".into(), Value::Array(list)); }
            let b = canonical_string_allow_float(&recipe).into_bytes();
            atomic_write(&path, &b).map_err(|e| err_at("NF-CPT-021", "$.recipe_path", format!("写回 recipe 失败（{rel}）：{}", e.message)))?;
        }
        target_kind = "recipe";
        target_id = sv(&recipe, "id").to_string();
        previous_target_id = Value::Null;
        target_path = rel;
        target_digest = dg(&recipe);
    }
    let mut receipt = json!({
        "schema": "nf-constraint-attachment/1",
        "ok": true, "already": already, "changed": changed,
        "target_kind": target_kind, "target_id": target_id, "previous_target_id": previous_target_id,
        "target_path": target_path, "attachment": attachment, "target_digest": target_digest,
        "at": at, "by": by, "reason": reason,
    });
    let rd = dg(&receipt);
    if let Some(o) = receipt.as_object_mut() { o.insert("receipt_digest".into(), json!(rd)); }
    self_check("NF-CPT-040", ATTACHMENT_SCHEMA_NAME, &receipt)?;
    Ok((0, receipt))
}
