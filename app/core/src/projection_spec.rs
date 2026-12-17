//! V6-35 形态投影声明（nf-projection-spec/1）：纯数据 source_kind→form/unit/path/template/order/limit。
//! - 声明只含数据：受控规则 + 白名单占位符；无 eval/脚本/任意表达式。
//! - validate 只读校验 schema/form/unit/path/placeholder/conflict/digest；preview 只读返回 would-be placements/rendered/digests/graph_digest（零写盘）。
//! - apply 经 V6-30 projection-create 真实生成 nf-projection-graph/1（可选 template 字段由通用 renderer 解释，无 per-form 分支）；
//!   改 spec（template/path/unit/order/limit）→ 新 spec_digest → 缺省派生新 graph id，旧 graph 不重写。
//! - 任何已注册 form（builtin longform/cards/qa 或域包新 form）都可作为目标；不写死三形。

use crate::canonical::{canonical_bytes, sha256_hex};
use crate::error::{registry as code_registry, CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

pub const ERROR_CODES: [&str; 20] = [
    "NF-PSPEC-001", "NF-PSPEC-002", "NF-PSPEC-003", "NF-PSPEC-004", "NF-PSPEC-005",
    "NF-PSPEC-006", "NF-PSPEC-007", "NF-PSPEC-008", "NF-PSPEC-009", "NF-PSPEC-010",
    "NF-PSPEC-011", "NF-PSPEC-012", "NF-PSPEC-013", "NF-PSPEC-014", "NF-PSPEC-015",
    "NF-PSPEC-016", "NF-PSPEC-017", "NF-PSPEC-018", "NF-PSPEC-019", "NF-PSPEC-020",
];

const SPEC_SCHEMA: &str = "nf-projection-spec";
const GRAPH_VALUE: &str = "nf-projection-graph/1";
const SOURCE_KINDS: [&str; 3] = ["point_unit", "computed_number", "quantity"];
const SPEC_DIR: &str = "projection-specs";
const MAX_RENDERED: usize = 8000;

const BUILTIN_SPECS: [(&str, &str); 2] = [
    ("spec_core_three", include_str!("../../fixtures/projection-specs/spec_core_three.json")),
    ("spec_longform_compact", include_str!("../../fixtures/projection-specs/spec_longform_compact.json")),
];

fn err(code: &str, msg: impl Into<String>) -> CoreError { CoreError::new(code).with_message(msg) }
fn err_at(code: &str, path: &str, msg: impl Into<String>) -> CoreError { CoreError::new(code).with_message(msg).at(path) }
fn fix_of(code: &str) -> String { code_registry().get(code).map(|m| m.fix.clone()).unwrap_or_default() }
fn issue(code: &str, path: &str, message: &str) -> Value { json!({"code": code, "path": path, "message": message, "fix": fix_of(code)}) }
fn warn(code: &str, path: &str, message: &str) -> Value { json!({"code": code, "path": path, "message": message, "fix": fix_of(code), "severity": "warning"}) }

fn valid_source_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 64 && { let mut cs = id.chars(); matches!(cs.next(), Some(c) if c.is_ascii_alphabetic() || c == '_') && cs.all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-') }
}

fn valid_spec_id(id: &str) -> bool {
    let mut cs = id.chars();
    let first = matches!(cs.next(), Some(c) if c.is_ascii_alphabetic() || c == '_');
    let rest: Vec<char> = cs.collect();
    first && !rest.is_empty() && rest.len() <= 47 && rest.iter().all(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-')
}

fn valid_projection_id(id: &str) -> bool {
    if let Some(rest) = id.strip_prefix("proj_") { !rest.is_empty() && rest.len() <= 32 && rest.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit()) } else { false }
}

pub fn allowed_placeholders(kind: &str) -> &'static [&'static str] {
    match kind {
        "point_unit" => &["id", "title", "label", "statement", "version"],
        "computed_number" => &["id", "value", "display", "unit"],
        "quantity" => &["value", "display", "unit", "locale"],
        _ => &[],
    }
}

fn allowed_map() -> Value {
    json!({
        "point_unit": allowed_placeholders("point_unit"),
        "computed_number": allowed_placeholders("computed_number"),
        "quantity": allowed_placeholders("quantity")
    })
}

fn dedup_problems(items: Vec<(&'static str, String)>) -> Vec<(&'static str, String)> {
    let mut out: Vec<(&'static str, String)> = Vec::new();
    for x in items {
        if !out.iter().any(|y| y.0 == x.0 && y.1 == x.1) { out.push(x); }
    }
    out
}

/// 模板校验：只允许纯文本 + 该 source_kind 白名单的 {name}；花括号/表达式/脚本标记一律拒，不做任何 eval。
pub fn template_problems(kind: &str, template: &str) -> Vec<(&'static str, String)> {
    let mut out: Vec<(&'static str, String)> = Vec::new();
    if template.chars().count() > 2000 { out.push(("NF-PSPEC-001", "template 超过 2000 字符".to_string())); }
    for (marker, label) in [
        ("{{", "嵌套花括号"), ("}}", "嵌套花括号"), ("$\u{7b}", "模板表达式"), ("#{", "模板表达式"),
        ("<%", "嵌入脚本标记"), ("%>", "嵌入脚本标记"), ("<?", "处理指令标记"), ("<script", "嵌入脚本标记"), ("</script", "嵌入脚本标记"), ("eval(", "eval 调用"),
        ("exec(", "exec 调用"), ("system(", "system 调用"), ("__import__", "import 调用"), ("javascript:", "脚本 URI"), ("\u{60}", "反引号模板"),
    ] {
        if template.contains(marker) {
            out.push(("NF-PSPEC-009", format!("template 含禁用构造 {marker:?}（{label}）：只允许纯文本 + 白名单 {{placeholder}}，不做 eval/表达式")));
            break;
        }
    }
    let allowed = allowed_placeholders(kind);
    let bytes = template.as_bytes();
    let mut i = 0usize;
    while i < bytes.len() {
        match bytes[i] {
            b'{' => {
                let Some(rel_end) = bytes[i + 1..].iter().position(|&b| b == b'}') else {
                    out.push(("NF-PSPEC-008", format!("template 第 {i} 字节的 '{{' 没有对应 '}}'（花括号不成对）")));
                    break;
                };
                let end = i + 1 + rel_end;
                let name = &template[i + 1..end];
                let valid_name = !name.is_empty() && name.bytes().all(|b| b.is_ascii_lowercase() || b == b'_');
                if !valid_name {
                    out.push(("NF-PSPEC-008", format!("template 占位符语法非法：{{{name}}}（只支持简单 {{name}} 小写占位符；不支持表达式/嵌套/空格）")));
                } else if !allowed.contains(&name) {
                    out.push(("NF-PSPEC-007", format!("模板占位符 {{{name}}} 不在 source_kind={kind} 的白名单 {allowed:?} 内")));
                }
                i = end + 1;
            }
            b'}' => {
                out.push(("NF-PSPEC-008", format!("template 第 {i} 字节出现无对应 '{{' 的 '}}'（花括号不成对）")));
                i += 1;
            }
            _ => i += 1,
        }
    }
    dedup_problems(out)
}

/// 受限模板渲染：仅白名单 {placeholder} 原文替换；缺失值/未知占位符/超长报错（NF-PSPEC-015/007/016）。不 eval。
pub fn render_template(kind: &str, template: &str, fields: &BTreeMap<String, String>) -> Result<String, CoreError> {
    let probs = template_problems(kind, template);
    if let Some((code, msg)) = probs.first() {
        return Err(err_at(code, "$.template", format!("template 非法：{msg}")));
    }
    let bytes = template.as_bytes();
    let mut out = String::new();
    let mut i = 0usize;
    let mut seg = 0usize;
    while i < bytes.len() {
        if bytes[i] == b'{' {
            let Some(rel_end) = bytes[i + 1..].iter().position(|&b| b == b'}') else {
                return Err(err_at("NF-PSPEC-008", "$.template", "template 花括号不成对"));
            };
            let end = i + 1 + rel_end;
            out.push_str(&template[seg..i]);
            let name = &template[i + 1..end];
            let Some(v) = fields.get(name) else {
                return Err(err_at("NF-PSPEC-015", "$.template", format!("模板占位符 {{{name}}} 在 source_kind={kind} 的来源上无值（missing value）")));
            };
            out.push_str(v);
            i = end + 1;
            seg = i;
        } else {
            i += 1;
        }
    }
    out.push_str(&template[seg..]);
    if out.chars().count() > MAX_RENDERED {
        return Err(err_at("NF-PSPEC-016", "$.template", format!("渲染结果 {} 字符 > {MAX_RENDERED}（nf-projection-graph/1 的 rendered 上限）", out.chars().count())));
    }
    Ok(out)
}

/// spec_digest = sha256(canonical(spec 去掉 spec_digest))。
pub fn spec_digest_of(spec: &Value) -> Result<String, CoreError> {
    let mut c = spec.clone();
    if let Some(o) = c.as_object_mut() { o.remove("spec_digest"); }
    Ok(sha256_hex(&canonical_bytes(&c)?))
}

fn path_segment_re() -> &'static regex::Regex {
    static R: OnceLock<regex::Regex> = OnceLock::new();
    R.get_or_init(|| regex::Regex::new(r"^[A-Za-z_][A-Za-z0-9_-]*(\[[0-9]+\])?$").unwrap())
}

fn path_problems(path: &str) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    if path.is_empty() || path.chars().count() > 200 || path.chars().any(|c| c.is_whitespace()) {
        out.push("path 必须为非空 string、≤200 字符且不含空白".to_string());
        return out;
    }
    let n_idx = path.matches("{index}").count();
    if n_idx != 1 {
        out.push(format!("path 必须含且仅含一个 {{index}}（当前 {n_idx} 个）；如 body.paragraph[{{index}}] / cards[{{index}}].line"));
        return out;
    }
    let filled = path.replace("{index}", "0");
    if filled.contains('{') || filled.contains('}') {
        out.push("path 只允许 {{index}} 占位符，不允许其它花括号/表达式".to_string());
        return out;
    }
    let re = path_segment_re();
    for seg in filled.split('.') {
        if seg.is_empty() || !re.is_match(seg) {
            out.push(format!("path 不符合 form path 语法：段 {seg:?} 非法（应形如 a.b[{{index}}].c；段为标识符 + 可选 [数字] 索引）"));
            return out;
        }
    }
    out
}

pub fn validate_spec(root: Option<&Path>, spec: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    let schema_issues = validate(SPEC_SCHEMA, spec);
    if !schema_issues.is_empty() {
        for si in &schema_issues {
            issues.push(issue("NF-PSPEC-001", &si.path, &format!("nf-projection-spec/1 schema 不合法：{}", si.message)));
        }
        return issues;
    }
    if let Some(d) = spec.get("spec_digest").and_then(Value::as_str) {
        match spec_digest_of(spec) {
            Ok(c) if c == d => {}
            Ok(c) => issues.push(issue("NF-PSPEC-012", "$.spec_digest", &format!("spec_digest 与声明内容复算不符（声明 {d}，复算 {c}）"))),
            Err(e) => issues.push(issue("NF-PSPEC-012", "$.spec_digest", &format!("spec_digest 无法复算：{}", e.message))),
        }
    }
    let reg = crate::delivery_form::build_registry(root);
    let forms = reg["forms"].as_array().cloned().unwrap_or_default();
    let conflicts = reg["conflicts"].as_array().cloned().unwrap_or_default();
    let invalid_forms = reg["invalid"].as_array().cloned().unwrap_or_default();
    let rules = spec["rules"].as_array().cloned().unwrap_or_default();
    let mut seen_ids: BTreeMap<String, usize> = BTreeMap::new();
    let mut seen_targets: BTreeMap<String, usize> = BTreeMap::new();
    for (i, r) in rules.iter().enumerate() {
        let rid = r["id"].as_str().unwrap_or("");
        if let Some(prev) = seen_ids.insert(rid.to_string(), i) {
            issues.push(issue("NF-PSPEC-003", &format!("$.rules[{i}].id"), &format!("rule id 重复：{rid}（首次出现在 rules[{prev}]）")));
        }
        let kind = r["source_kind"].as_str().unwrap_or("");
        if !SOURCE_KINDS.contains(&kind) {
            issues.push(issue("NF-PSPEC-001", &format!("$.rules[{i}].source_kind"), &format!("不支持的 source_kind：{kind:?}（允许 point_unit/computed_number/quantity）")));
        }
        let fid = r["form_id"].as_str().unwrap_or("");
        let uid = r["unit_id"].as_str().unwrap_or("");
        match forms.iter().find(|f| f["id"].as_str() == Some(fid)) {
            Some(f) => {
                let known = f["units"].as_array().map(|a| a.iter().any(|u| u["id"].as_str() == Some(uid))).unwrap_or(false);
                if !known {
                    let avail = f["units"].as_array().map(|a| a.iter().filter_map(|u| u["id"].as_str()).collect::<Vec<_>>().join(",")).unwrap_or_default();
                    issues.push(issue("NF-PSPEC-005", &format!("$.rules[{i}].unit_id"), &format!("rule {rid} 的 unit_id {uid:?} 不属于 form {fid:?} 的 units（可用：{avail}）")));
                }
            }
            None => {
                let conflicted = conflicts.iter().any(|c| c["id"].as_str() == Some(fid));
                let invalid_hit = invalid_forms.iter().any(|c| c["id"].as_str() == Some(fid));
                let msg = if conflicted {
                    format!("rule {rid} 的 form {fid:?} 处于注册表 conflicts（同名/覆盖冲突），不可用于投影")
                } else if invalid_hit {
                    format!("rule {rid} 的 form {fid:?} 在注册表 invalid（坏 form 数据），不可用于投影")
                } else {
                    format!("rule {rid} 的 form {fid:?} 未在 V6-29 交付形态注册表登记（未注册 form 不可投影；已装域包 forms 会进入注册表）")
                };
                issues.push(issue("NF-PSPEC-004", &format!("$.rules[{i}].form_id"), &msg));
            }
        }
        let path = r["path"].as_str().unwrap_or("");
        for msg in path_problems(path) {
            issues.push(issue("NF-PSPEC-006", &format!("$.rules[{i}].path"), &msg));
        }
        let template = r["template"].as_str().unwrap_or("");
        if SOURCE_KINDS.contains(&kind) {
            for (code, msg) in template_problems(kind, template) {
                issues.push(issue(code, &format!("$.rules[{i}].template"), &msg));
            }
        }
        let target_key = format!("{kind}|{fid}|{uid}|{path}");
        if let Some(prev) = seen_targets.insert(target_key, i) {
            issues.push(issue("NF-PSPEC-010", &format!("$.rules[{i}].path"), &format!("rule {rid} 与 rules[{prev}] 冲突：同一 source_kind={kind} 对同一 form/unit/path 模式重复声明")));
        }
    }
    issues
}

fn opt_root(req: &Value) -> Result<Option<PathBuf>, CoreError> {
    match req.get("root") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(Some(PathBuf::from(s.replace('\\', "/")))),
        _ => Err(err_at("NF-PSPEC-002", "$.root", "root 必须是非空 string（数据根路径）")),
    }
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    opt_root(req)?.ok_or_else(|| err_at("NF-PSPEC-002", "$.root", "缺 root（数据根路径，非空 string）"))
}

struct PreparedSource {
    id: String, kind: String, ref_id: String, title: Option<String>, order: Option<i64>,
    version: i64, digest: String, fields: BTreeMap<String, String>,
}

fn prepare_sources(root: &Path, req: &Value) -> Result<Vec<PreparedSource>, Vec<Value>> {
    let raw_arr: Vec<Value> = if let Some(sg) = req.get("source_graph").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
        match crate::projection_graph::load_graph_for_projection(root, sg) {
            Ok(g) => g["sources"].as_array().cloned().unwrap_or_default(),
            Err(e) => return Err(vec![issue("NF-PSPEC-002", "$.source_graph", &format!("source_graph 不可读（{sg}）：{}", e.message))]),
        }
    } else {
        match req.get("sources").and_then(Value::as_array) {
            Some(a) => a.clone(),
            None => return Err(vec![issue("NF-PSPEC-002", "$.sources", "缺 sources（[{id?,kind,ref,title?,order?}]）或 source_graph（已存 projection graph id）")]),
        }
    };
    if raw_arr.is_empty() {
        return Err(vec![issue("NF-PSPEC-002", "$.sources", "sources 不能为空（至少 1 个来源）")]);
    }
    let mut out: Vec<PreparedSource> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    let mut used: BTreeSet<String> = BTreeSet::new();
    let mut auto_n: BTreeMap<String, usize> = BTreeMap::new();
    for (i, s) in raw_arr.iter().enumerate() {
        let p = format!("$.sources[{i}]");
        if !s.is_object() {
            issues.push(issue("NF-PSPEC-002", &p, "source 必须是 object {id?,kind,ref,title?,order?}"));
            continue;
        }
        let kind = s.get("kind").and_then(Value::as_str).unwrap_or("").to_string();
        let ref_id = s.get("ref").and_then(Value::as_str).unwrap_or("").to_string();
        if ref_id.trim().is_empty() {
            issues.push(issue("NF-PSPEC-002", &format!("{p}.ref"), "source.ref 不能为空（指向 root 内 point/computed number 的 typed ref，不复制正文）"));
            continue;
        }
        if !SOURCE_KINDS.contains(&kind.as_str()) {
            issues.push(issue("NF-PSPEC-013", &format!("{p}.kind"), &format!("不支持的 source_kind：{kind:?}（允许 point_unit/computed_number/quantity）")));
            continue;
        }
        let id = match s.get("id").and_then(Value::as_str) {
            Some(x) if !x.is_empty() => x.to_string(),
            _ => {
                let n = auto_n.entry(kind.clone()).or_insert(0);
                *n += 1;
                format!("src_{kind}_{n}")
            }
        };
        if !valid_source_id(&id) {
            issues.push(issue("NF-PSPEC-002", &format!("{p}.id"), &format!("source id 非法：{id:?}（字母/下划线开头，≤64，字母数字_-）")));
            continue;
        }
        if !used.insert(id.clone()) {
            issues.push(issue("NF-PSPEC-002", &format!("{p}.id"), &format!("source id 重复：{id}")));
            continue;
        }
        let title_opt = s.get("title").and_then(Value::as_str).filter(|t| !t.trim().is_empty()).map(str::to_string);
        if let Some(t) = &title_opt {
            if t.chars().count() > 200 {
                issues.push(issue("NF-PSPEC-002", &format!("{p}.title"), "source.title 超过 200 字符（nf-projection-graph/1 上限）"));
                continue;
            }
        }
        match crate::projection_graph::resolve_source(root, &json!({"kind": kind, "ref": ref_id}), None, &format!("{p}.ref")) {
            Ok(r) => {
                let order = s.get("order").and_then(Value::as_i64);
                out.push(PreparedSource { id, kind, ref_id, title: title_opt, order, version: r.version, digest: r.digest, fields: r.fields });
            }
            Err(e) => issues.push(issue("NF-PSPEC-013", &format!("{p}.ref"), &format!("source {id} 不可解析：{}", e.message))),
        }
    }
    if !issues.is_empty() { return Err(issues); }
    Ok(out)
}

struct Build {
    issues: Vec<Value>, warnings: Vec<Value>,
    spec_id: String, spec_version: String, spec_digest: Option<String>, declared_spec_digest: Option<String>,
    title: String, graph_id: Option<String>, forms: Vec<String>,
    sources: Vec<Value>, placements: Vec<Value>, would_graph: Option<Value>,
    graph_digest: Option<String>, preview_digest: Option<String>,
}

fn build(root: &Path, spec: &Value, req: &Value) -> Build {
    let issues = validate_spec(Some(root), spec);
    let declared = spec.get("spec_digest").and_then(Value::as_str).map(str::to_string);
    let spec_digest = spec_digest_of(spec).ok();
    let spec_id = spec.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let spec_version = spec.get("version").and_then(Value::as_str).unwrap_or("").to_string();
    let title_req = req.get("title").and_then(Value::as_str).map(str::trim).filter(|t| !t.is_empty()).map(str::to_string);
    let title = match title_req {
        Some(t) => t,
        None => match spec.get("title").and_then(Value::as_str) {
            Some(t) if !t.trim().is_empty() => t.to_string(),
            _ => spec_id.clone(),
        },
    };
    let mut b = Build { issues, warnings: vec![], spec_id, spec_version, spec_digest, declared_spec_digest: declared, title, graph_id: None, forms: vec![], sources: vec![], placements: vec![], would_graph: None, graph_digest: None, preview_digest: None };
    if b.title.chars().count() > 200 {
        b.issues.push(issue("NF-PSPEC-002", "$.title", "title 超过 200 字符（nf-projection-graph/1 上限）"));
    }
    if !b.issues.is_empty() { return b; }
    let sources = match prepare_sources(root, req) {
        Ok(s) => s,
        Err(mut e) => { b.issues.append(&mut e); return b; }
    };
    let rules = spec["rules"].as_array().cloned().unwrap_or_default();
    let index_base = spec.get("index_base").and_then(Value::as_i64).unwrap_or(1);
    let mut counters: BTreeMap<String, i64> = BTreeMap::new();
    let mut seen_locs: BTreeMap<String, String> = BTreeMap::new();
    let mut seen_pids: BTreeSet<String> = BTreeSet::new();
    for (ri, rule) in rules.iter().enumerate() {
        let rid = rule["id"].as_str().unwrap_or("").to_string();
        let kind = rule["source_kind"].as_str().unwrap_or("").to_string();
        let fid = rule["form_id"].as_str().unwrap_or("").to_string();
        let uid = rule["unit_id"].as_str().unwrap_or("").to_string();
        let pattern = rule["path"].as_str().unwrap_or("").to_string();
        let template = rule["template"].as_str().unwrap_or("").to_string();
        let order = rule["order"].as_str().unwrap_or("source_order");
        let limit = rule["limit"].as_i64();
        let mut matched: Vec<usize> = sources.iter().enumerate().filter(|(_, s)| s.kind == kind).map(|(i, _)| i).collect();
        if order == "declared" {
            matched.sort_by_key(|&i| (sources[i].order.unwrap_or(i as i64), i));
        }
        if let Some(l) = limit {
            matched.truncate(l.max(0) as usize);
        }
        if matched.is_empty() {
            b.warnings.push(warn("NF-PSPEC-014", &format!("$.rules[{ri}]"), &format!("rule {rid} 没有匹配的 source_kind={kind} 来源（该规则不产出 placement）")));
        }
        for (k, &si) in matched.iter().enumerate() {
            let src = &sources[si];
            let key = format!("{fid}|{uid}|{pattern}");
            let idx = { let e = counters.entry(key).or_insert(index_base); let v = *e; *e += 1; v };
            let path = pattern.replace("{index}", &idx.to_string());
            if path.chars().count() > 200 || path.chars().any(|c| c.is_whitespace()) {
                b.issues.push(issue("NF-PSPEC-006", &format!("$.rules[{ri}].path"), &format!("rule {rid} 渲染后的 path 非法（≤200 且不含空白）：{path:?}")));
                continue;
            }
            let rendered = match render_template(&kind, &template, &src.fields) {
                Ok(x) => x,
                Err(e) => { b.issues.push(issue(&e.code, &format!("$.rules[{ri}].template"), &e.message)); continue; }
            };
            let rd = match crate::projection_graph::render_digest_of(&src.id, &src.digest, &Value::Null, &rendered) {
                Ok(x) => x,
                Err(e) => { b.issues.push(issue("NF-PSPEC-002", "$.rules", &format!("render_digest 计算失败：{}", e.message))); continue; }
            };
            let pid = format!("pl_{rid}_{}", k + 1);
            if !seen_pids.insert(pid.clone()) {
                b.issues.push(issue("NF-PSPEC-017", &format!("$.rules[{ri}]"), &format!("placement id 冲突：{pid}")));
                continue;
            }
            let loc = format!("{fid}|{uid}|{path}");
            if let Some(prev) = seen_locs.insert(loc, pid.clone()) {
                b.issues.push(issue("NF-PSPEC-017", &format!("$.rules[{ri}].path"), &format!("rule {rid} 生成了重复定位 {fid}/{uid}/{path}（与 placement {prev} 冲突；form/unit/path 必须唯一）")));
                continue;
            }
            if !b.forms.iter().any(|f| f == &fid) { b.forms.push(fid.clone()); }
            b.placements.push(json!({
                "id": pid, "form": fid, "unit_id": uid, "path": path, "source_id": src.id,
                "source_version": src.version, "source_digest": src.digest, "tweak": Value::Null, "tweak_digest": Value::Null,
                "rendered": rendered, "render_digest": rd, "template": template, "rule_id": rid
            }));
        }
    }
    if b.placements.is_empty() && b.issues.is_empty() {
        b.issues.push(issue("NF-PSPEC-014", "$.rules", "没有任何规则匹配来源，投影为空（至少需要 1 条 rule 命中 ≥1 个来源）"));
    }
    b.sources = sources.iter().map(|s| {
        let mut m = json!({"id": s.id, "kind": s.kind, "ref": s.ref_id, "version": s.version, "source_digest": s.digest});
        if let Some(t) = &s.title { m["title"] = json!(t); }
        m
    }).collect();
    if !b.issues.is_empty() { return b; }
    let graph_id = match req.get("graph_id").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
        Some(x) => {
            if !valid_projection_id(x) {
                b.issues.push(issue("NF-PSPEC-002", "$.graph_id", &format!("graph_id 非法：{x:?}（应为 proj_<小写字母数字，6–32 位>）")));
                return b;
            }
            x.to_string()
        }
        None => {
            let seed = json!({"schema": "nf-projection-spec-graph-id/2", "spec_id": b.spec_id, "spec_digest": b.spec_digest, "title": b.title, "sources": b.sources});
            match canonical_bytes(&seed) {
                Ok(bytes) => format!("proj_{}", &sha256_hex(&bytes)[..16]),
                Err(e) => { b.issues.push(issue("NF-PSPEC-002", "$.graph_id", &format!("graph_id 派生失败：{}", e.message))); return b; }
            }
        }
    };
    let sd = b.spec_digest.clone().unwrap_or_default();
    let graph = json!({
        "schema": GRAPH_VALUE, "id": graph_id, "title": b.title.clone(), "delivery_form_ids": b.forms.clone(),
        "sources": b.sources.clone(), "placements": b.placements.clone(),
        "projection_spec": {"id": b.spec_id.clone(), "version": b.spec_version.clone(), "spec_digest": sd.clone()}
    });
    match crate::projection_graph::projection_digest_of(&graph) {
        Ok(gd) => {
            let pre = canonical_bytes(&json!({"schema": "nf-projection-spec-preview/1", "spec_digest": b.spec_digest, "graph_digest": gd})).ok().map(|bytes| sha256_hex(&bytes));
            b.graph_digest = Some(gd);
            b.preview_digest = pre;
            b.graph_id = Some(graph_id);
            b.would_graph = Some(graph);
        }
        Err(e) => b.issues.push(issue("NF-PSPEC-002", "$.graph", &format!("graph_digest 计算失败：{}", e.message))),
    }
    b
}

fn load_saved_spec(root: Option<&Path>, id: &str) -> Result<(Value, Value), CoreError> {
    if !valid_spec_id(id) {
        return Err(err_at("NF-PSPEC-002", "$.id", format!("spec id 非法：{id:?}")));
    }
    for (bid, text) in BUILTIN_SPECS.iter() {
        if *bid == id {
            let spec: Value = serde_json::from_str(text).map_err(|e| err("NF-PSPEC-019", format!("内置声明 {id} 解析失败：{e}")).at("$.id"))?;
            return Ok((spec, json!({"kind": "builtin", "path": format!("builtin/projection-specs/{bid}.json")})));
        }
    }
    if let Some(root) = root {
        let p = root.join(SPEC_DIR).join(format!("{id}.json"));
        if p.is_file() {
            let raw = fs::read_to_string(&p).map_err(|e| err("NF-PSPEC-019", format!("读取声明失败：{}（{e}）", p.display())).at("$.id"))?;
            let spec: Value = serde_json::from_str(&raw).map_err(|e| err("NF-PSPEC-019", format!("声明 {id} 不是合法 JSON：{e}")).at("$.id"))?;
            return Ok((spec, json!({"kind": "project", "path": format!("projection-specs/{id}.json")})));
        }
    }
    Err(err("NF-PSPEC-020", format!("未找到投影声明：{id:?}（builtin 与 root/projection-specs 都没有；用 projection-spec list 看可用 id）")).at("$.id"))
}

// ============================================================ ops (read-only)

pub fn projection_spec_validate_op(req: &Value) -> OpOutcome {
    let root = opt_root(req)?;
    let spec = req.get("spec").ok_or_else(|| err_at("NF-PSPEC-002", "$.spec", "缺 spec（nf-projection-spec/1 对象）"))?;
    if !spec.is_object() { return Err(err_at("NF-PSPEC-002", "$.spec", "spec 必须是 object")); }
    let issues = validate_spec(root.as_deref(), spec);
    let n = issues.len();
    let computed = spec_digest_of(spec).ok();
    let declared = spec.get("spec_digest").and_then(Value::as_str).map(str::to_string);
    let digest_ok = match (&computed, &declared) { (Some(c), Some(d)) => json!(c == d), _ => Value::Null };
    let out = json!({
        "schema": "nf-projection-spec-validate/1", "valid": n == 0, "issues": issues, "error_count": n,
        "spec_id": spec.get("id").cloned().unwrap_or(Value::Null), "spec_version": spec.get("version").cloned().unwrap_or(Value::Null),
        "title": spec.get("title").cloned().unwrap_or(Value::Null),
        "rules_count": spec.get("rules").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0),
        "spec_digest": computed, "declared_spec_digest": declared, "digest_ok": digest_ok,
        "index_base": spec.get("index_base").and_then(Value::as_i64).unwrap_or(1),
        "allowed_placeholders": allowed_map(),
        "source": spec.get("source").cloned().unwrap_or(Value::Null)
    });
    Ok((0, out))
}

pub fn projection_spec_show_op(req: &Value) -> OpOutcome {
    let root = opt_root(req)?;
    let (spec, source) = if let Some(s) = req.get("spec").filter(|v| v.is_object()) {
        (s.clone(), json!({"kind": "inline", "path": Value::Null}))
    } else if let Some(id) = req.get("id").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
        load_saved_spec(root.as_deref(), id)?
    } else {
        return Err(err_at("NF-PSPEC-002", "$.spec", "缺 spec（对象）或 id（builtin/root projection-specs 中的声明 id）"));
    };
    let issues = validate_spec(root.as_deref(), &spec);
    let n = issues.len();
    let computed = spec_digest_of(&spec).ok();
    let declared = spec.get("spec_digest").and_then(Value::as_str).map(str::to_string);
    let rules_count = spec.get("rules").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
    let sid = spec.get("id").cloned().unwrap_or(Value::Null);
    let sver = spec.get("version").cloned().unwrap_or(Value::Null);
    let out = json!({
        "schema": "nf-projection-spec-show/1", "found": true, "spec": spec,
        "spec_id": sid, "spec_version": sver,
        "spec_digest": computed, "declared_spec_digest": declared, "valid": n == 0, "issues": issues, "error_count": n,
        "source": source, "rules_count": rules_count, "allowed_placeholders": allowed_map()
    });
    Ok((0, out))
}

pub fn projection_spec_list_op(req: &Value) -> OpOutcome {
    let root = opt_root(req)?;
    let mut specs: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let mut builtin_ids: BTreeSet<String> = BTreeSet::new();
    for (bid, text) in BUILTIN_SPECS.iter() {
        builtin_ids.insert((*bid).to_string());
        match serde_json::from_str::<Value>(text) {
            Ok(spec) => {
                let issues = validate_spec(root.as_deref(), &spec);
                let n = issues.len();
                let computed = spec_digest_of(&spec).ok();
                let rules_count = spec.get("rules").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
                specs.push(json!({
                    "id": spec.get("id").cloned().unwrap_or(Value::Null), "version": spec.get("version").cloned().unwrap_or(Value::Null),
                    "title": spec.get("title").cloned().unwrap_or(Value::Null), "spec_digest": computed, "valid": n == 0,
                    "issues_count": n, "rules_count": rules_count,
                    "source": {"kind": "builtin", "path": format!("builtin/projection-specs/{bid}.json")}
                }));
            }
            Err(e) => invalid.push(json!({"id": bid, "path": format!("builtin/projection-specs/{bid}.json"), "code": "NF-PSPEC-019", "message": format!("内置声明解析失败：{e}"), "fix": fix_of("NF-PSPEC-019")})),
        }
    }
    if let Some(root_path) = &root {
        let dir = root_path.join(SPEC_DIR);
        if dir.is_dir() {
            let mut files: Vec<PathBuf> = Vec::new();
            if let Ok(rd) = fs::read_dir(&dir) {
                for e in rd.flatten() {
                    let p = e.path();
                    if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") { files.push(p); }
                }
            }
            files.sort();
            for p in files {
                let name = p.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string();
                let stem = name.trim_end_matches(".json").to_string();
                let rel = format!("{SPEC_DIR}/{name}");
                let raw = match fs::read_to_string(&p) {
                    Ok(r) => r,
                    Err(e) => { invalid.push(json!({"id": stem, "path": rel, "code": "NF-PSPEC-019", "message": format!("读声明失败：{e}"), "fix": fix_of("NF-PSPEC-019")})); continue; }
                };
                let spec: Value = match serde_json::from_str(&raw) {
                    Ok(v) => v,
                    Err(e) => { invalid.push(json!({"id": stem, "path": rel, "code": "NF-PSPEC-019", "message": format!("声明不是合法 JSON：{e}"), "fix": fix_of("NF-PSPEC-019")})); continue; }
                };
                let sid = spec.get("id").and_then(Value::as_str).unwrap_or("");
                if sid != stem {
                    invalid.push(json!({"id": stem, "path": rel, "code": "NF-PSPEC-019", "message": format!("声明 id {sid:?} 与文件名 {stem:?} 不一致"), "fix": fix_of("NF-PSPEC-019")}));
                    continue;
                }
                if builtin_ids.contains(stem.as_str()) {
                    invalid.push(json!({"id": stem, "path": rel, "code": "NF-PSPEC-019", "message": format!("域内声明 id {stem:?} 与内置声明冲突（内置不可被覆盖）"), "fix": fix_of("NF-PSPEC-019")}));
                    continue;
                }
                let issues = validate_spec(root.as_deref(), &spec);
                let n = issues.len();
                let computed = spec_digest_of(&spec).ok();
                let rules_count = spec.get("rules").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
                specs.push(json!({
                    "id": spec.get("id").cloned().unwrap_or(Value::Null), "version": spec.get("version").cloned().unwrap_or(Value::Null),
                    "title": spec.get("title").cloned().unwrap_or(Value::Null), "spec_digest": computed, "valid": n == 0,
                    "issues_count": n, "rules_count": rules_count,
                    "source": {"kind": "project", "path": rel}
                }));
            }
        }
    }
    let count = specs.len();
    let inv = invalid.len();
    let root_s = root.as_ref().map(|r| r.display().to_string());
    Ok((0, json!({"schema": "nf-projection-spec-list/1", "root": root_s,
        "specs": specs, "count": count, "invalid": invalid, "invalid_count": inv, "allowed_placeholders": allowed_map()})))
}

pub fn projection_spec_preview_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let spec = req.get("spec").ok_or_else(|| err_at("NF-PSPEC-002", "$.spec", "缺 spec（nf-projection-spec/1 对象）"))?;
    if !spec.is_object() { return Err(err_at("NF-PSPEC-002", "$.spec", "spec 必须是 object")); }
    let b = build(&root, spec, req);
    let n = b.issues.len();
    let rendered: Vec<Value> = b.placements.iter().map(|p| json!({"placement_id": p["id"], "path": p["path"], "rendered": p["rendered"], "render_digest": p["render_digest"]})).collect();
    let pc = b.placements.len();
    let sc = b.sources.len();
    let rc = rendered.len();
    let digests = json!({"spec_digest": b.spec_digest.clone(), "graph_digest": b.graph_digest.clone(), "preview_digest": b.preview_digest.clone()});
    let out = json!({
        "schema": "nf-projection-spec-preview/1", "valid": n == 0, "issues": b.issues, "warnings": b.warnings, "error_count": n,
        "spec_id": b.spec_id, "spec_version": b.spec_version, "spec_digest": b.spec_digest, "declared_spec_digest": b.declared_spec_digest,
        "title": b.title, "graph_id": b.graph_id, "graph_digest": b.graph_digest, "preview_digest": b.preview_digest,
        "delivery_form_ids": b.forms, "sources": b.sources, "placements": b.placements, "rendered": rendered,
        "placement_count": pc, "rendered_count": rc, "source_count": sc,
        "digests": digests, "would_graph": b.would_graph, "writes": 0, "read_only": true
    });
    Ok((0, out))
}

// ============================================================ op (write)

pub fn projection_spec_apply_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    if !req.get("confirm").and_then(Value::as_bool).unwrap_or(false) {
        return Err(err_at("NF-PSPEC-011", "$.confirm", "projection-spec apply 需显式确认（CLI --confirm / MCP params._meta.consent=true）；无确认零写入"));
    }
    let spec = req.get("spec").ok_or_else(|| err_at("NF-PSPEC-002", "$.spec", "缺 spec（nf-projection-spec/1 对象）"))?;
    if !spec.is_object() { return Err(err_at("NF-PSPEC-002", "$.spec", "spec 必须是 object")); }
    let b = build(&root, spec, req);
    if let Some(first) = b.issues.first() {
        let code = first["code"].as_str().unwrap_or("NF-PSPEC-002");
        let path = first["path"].as_str().unwrap_or("$");
        let msg = first["message"].as_str().unwrap_or("投影声明校验失败");
        return Err(err_at(code, path, format!("projection-spec apply 拒绝（零写入）：{msg}")));
    }
    let graphic_id = b.graph_id.clone().unwrap_or_default();
    let graph_digest = b.graph_digest.clone().unwrap_or_default();
    let proof = json!({"id": b.spec_id.clone(), "version": b.spec_version.clone(), "spec_digest": b.spec_digest.clone().unwrap_or_default()});
    let draft = json!({
        "id": graphic_id, "title": b.title.clone(), "delivery_form_ids": b.forms.clone(),
        "sources": b.sources.clone(), "placements": b.placements.clone(), "projection_spec": proof
    });
    let mut create_req = json!({"root": root.to_string_lossy().to_string(), "graph": draft, "confirm": true});
    if let Some(at) = req.get("at").and_then(Value::as_str) { if !at.is_empty() { create_req["at"] = json!(at); } }
    if let Some(by) = req.get("by").and_then(Value::as_str) { if !by.is_empty() { create_req["by"] = json!(by); } }
    let (_, op) = match crate::projection_graph::projection_create_op(&create_req) {
        Ok(x) => x,
        Err(e) if e.code == "NF-PRJ-007" => return Err(err_at("NF-PSPEC-018", e.path.as_deref().unwrap_or("$.graph_id"), format!("projection-spec apply 目标 graph 已存在且内容不同（旧 graph 不被改写；省略 graph_id 让核心按 spec_digest 派生新 id）：{}", e.message))),
        Err(e) => return Err(e),
    };
    if op["projection_digest"].as_str() != Some(graph_digest.as_str()) {
        return Err(err("NF-PSPEC-018", format!("内部不一致：apply 后 graph projection_digest 与 preview graph_digest 不同（preview {graph_digest}，create {}）", op["projection_digest"].as_str().unwrap_or(""))));
    }
    let out = json!({
        "schema": "nf-projection-spec-apply/1", "action": "apply", "ok": true, "already": op["already"],
        "spec_id": b.spec_id, "spec_version": b.spec_version, "spec_digest": b.spec_digest, "declared_spec_digest": b.declared_spec_digest,
        "graph_id": op["graph_id"], "projection_digest": op["projection_digest"], "graph_digest": graph_digest, "preview_digest": b.preview_digest,
        "previous_projection_digest": op["previous_projection_digest"], "changed": op["changed"], "untouched": op["untouched"],
        "source_count": op["source_count"], "placement_count": op["placement_count"], "graph": op["graph"], "path": op["path"],
        "at": op.get("at").cloned().unwrap_or(Value::Null), "by": op.get("by").cloned().unwrap_or(Value::Null),
        "operation": op
    });
    Ok((0, out))
}
