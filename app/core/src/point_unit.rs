//! V6-26 要点单元（Point Unit）：nf-point-unit/1 · nf-point-view/1 · nf-point-usage/1。
//! - point = 稳定 id 的单一 canonical statement + 来源（claim_refs 指向 nf-claim-ledger/1 真实 ledger/claim/evidence；input_refs 指向 root 内文件摘要）。
//! - 只读 op：point-list / point-show / point-usage / point-view-show（side_effect=none，免 consent，不写盘）。
//! - 写 op：point-create / point-edit / point-view-create / point-render（fs_write + capability edit + consent；confirm 必需）。
//! - 版本：point-units/<id>/v<version>.json 只增不改；point_digest = sha256(canonical(unit 去掉 point_digest))。
//! - view 只存 point_id/version/digest + 模板 + bind（不存正文）；rendered_text 每次从 point 重算。
//! - 改 point → version/digest 变 → 旧 view stale；point-render 从同一 statement 重渲染三形态并同步 render_digest。
//! - usage 实时扫描 point-views/<point_id>/*.json：count/list/kind 一致，locator 可跳，usage_digest 可复算。
//! - claim 仍是证据层：活期重验 ledger_sha256/ledger 完整性/claim status/evidence 摘要；失效 → point state=invalid + issues（不静默当有效）。

use crate::canonical::{canonical_bytes, sha256_hex};
use crate::error::{registry as code_registry, CoreError, OpOutcome};
use crate::schema::{first_issue_text, validate};
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const ERROR_CODES: [&str; 14] = [
    "NF-PT-001", "NF-PT-002", "NF-PT-003", "NF-PT-004", "NF-PT-005", "NF-PT-006", "NF-PT-007",
    "NF-PT-008", "NF-PT-009", "NF-PT-010", "NF-PT-011", "NF-PT-012", "NF-PT-013", "NF-PT-014",
];

const UNIT_SCHEMA: &str = "nf-point-unit";
const VIEW_SCHEMA: &str = "nf-point-view";
const USAGE_SCHEMA: &str = "nf-point-usage";
const UNIT_VALUE: &str = "nf-point-unit/1";
const VIEW_VALUE: &str = "nf-point-view/1";
const USAGE_VALUE: &str = "nf-point-usage/1";
const UNIT_DIR: &str = "point-units";
const VIEW_DIR: &str = "point-views";
const HISTORY_DIR: &str = "point-view-history";
const CLAIM_DIR: &str = "claim-ledgers";
const EVIDENCE_DIR: &str = "claim-evidence";
const FORMS: [&str; 3] = ["longform", "card", "qa"];
const MAX_TEXT: usize = 4000;

// ============================================================ helpers

fn err(code: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg)
}

fn err_at(code: &str, path: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg).at(path)
}

fn is_hex64(x: &str) -> bool {
    x.len() == 64 && x.bytes().all(|b| b.is_ascii_digit() || (b >= 97 && b <= 102))
}

fn fix_of(code: &str) -> String {
    code_registry().get(code).map(|m| m.fix.clone()).unwrap_or_default()
}

fn issue(code: &str, path: &str, message: &str) -> Value {
    json!({"code": code, "path": path, "message": message, "fix": fix_of(code)})
}

fn now_iso() -> String {
    let secs = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0);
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

fn read_json(p: &Path) -> Option<Value> {
    let bytes = fs::read(p).ok()?;
    serde_json::from_slice::<Value>(&bytes).ok()
}

fn pretty(v: &Value) -> String {
    let mut s = serde_json::to_string_pretty(v).unwrap_or_else(|_| "null".to_string());
    s.push('\n');
    s
}

fn is_safe_rel(rel: &str) -> bool {
    if rel.is_empty() || rel.len() > 512 { return false; }
    if rel.starts_with('/') || rel.starts_with('\\') { return false; }
    let b = rel.as_bytes();
    if b.len() >= 2 && b[1] == b':' { return false; }
    for seg in rel.split('/') {
        if seg.is_empty() || seg == "." || seg == ".." || seg.contains('\\')
            || seg.chars().any(|c| (c as u32) < 0x20) { return false; }
    }
    true
}

fn write_new_exclusive(path: &Path, text: &str, exist_code: &str) -> Result<(), CoreError> {
    let parent = path.parent().unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent).map_err(|e| err("NF-PT-007", format!("创建目录失败：{}（{e}）", parent.display())))?;
    let tmp = parent.join(format!(".tmp-{}-{}", std::process::id(), SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0)));
    fs::write(&tmp, text.as_bytes()).map_err(|e| err("NF-PT-007", format!("写临时文件失败：{e}")))?;
    match fs::hard_link(&tmp, path) {
        Ok(_) => { let _ = fs::remove_file(&tmp); Ok(()) }
        Err(_) => { let _ = fs::remove_file(&tmp); Err(err(exist_code, "目标已存在或写入冲突（并发修改）；请重新读取 if_match_digest 后重试")) }
    }
}

fn write_replace(path: &Path, text: &str) -> Result<(), CoreError> {
    let parent = path.parent().unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent).map_err(|e| err("NF-PT-007", format!("创建目录失败：{}（{e}）", parent.display())))?;
    let tmp = parent.join(format!(".tmp-{}-{}", std::process::id(), SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0)));
    fs::write(&tmp, text.as_bytes()).map_err(|e| err("NF-PT-007", format!("写临时文件失败：{e}")))?;
    fs::rename(&tmp, path).map_err(|e| { let _ = fs::remove_file(&tmp); err("NF-PT-007", format!("落盘改失败：{e}")) })
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(PathBuf::from(s)),
        _ => Err(err_at("NF-PT-001", "$.root", "缺 root（数据根路径，非空 string）")),
    }
}

fn req_str_pt<'a>(req: &'a Value, key: &str) -> Result<&'a str, CoreError> {
    match req.get(key) {
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(s),
        _ => Err(err_at("NF-PT-001", &format!("$.{key}"), format!("缺 {key}（非空 string）"))),
    }
}

fn opt_str_pt<'a>(req: &'a Value, key: &str) -> Result<Option<&'a str>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s)),
        Some(_) => Err(err_at("NF-PT-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn opt_bool_pt(req: &Value, key: &str) -> Result<bool, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(false),
        Some(Value::Bool(b)) => Ok(*b),
        Some(_) => Err(err_at("NF-PT-001", &format!("$.{key}"), format!("{key} 必须是 boolean"))),
    }
}

fn require_confirm(req: &Value) -> Result<(), CoreError> {
    if !opt_bool_pt(req, "confirm")? {
        return Err(err_at("NF-PT-006", "$.confirm", "写操作需显式确认（CLI --confirm / MCP params._meta.consent=true）；无确认零副作用"));
    }
    Ok(())
}

fn at_of(req: &Value) -> Result<String, CoreError> {
    Ok(opt_str_pt(req, "at")?.filter(|s| !s.is_empty()).map(|s| s.to_string()).unwrap_or_else(now_iso))
}

fn by_of(req: &Value) -> Result<String, CoreError> {
    Ok(opt_str_pt(req, "by")?.filter(|s| !s.trim().is_empty()).unwrap_or("local").to_string())
}

fn labels_of(req: &Value) -> Result<Option<Vec<String>>, CoreError> {
    match req.get("labels") {
        None => Ok(None),
        Some(Value::Array(a)) => {
            let mut out = Vec::new();
            for (i, x) in a.iter().enumerate() {
                let s = x.as_str().ok_or_else(|| err_at("NF-PT-001", &format!("$.labels[{i}]"), "labels 必须是 string 数组"))?;
                if s.trim().is_empty() { return Err(err_at("NF-PT-001", &format!("$.labels[{i}]"), "label 不能为空")); }
                if !out.iter().any(|y| y == s) { out.push(s.to_string()); }
            }
            Ok(Some(out))
        }
        Some(_) => Err(err_at("NF-PT-001", "$.labels", "labels 必须是 string 数组")),
    }
}

// ============================================================ digests / ids

fn compute_digest(unit: &Value) -> Result<String, CoreError> {
    let mut c = unit.clone();
    if let Some(o) = c.as_object_mut() { o.remove("point_digest"); }
    Ok(sha256_hex(&canonical_bytes(&c)?))
}

fn compute_point_id(title: &str, statement: &str, labels: &[String], source: &Value, created_at: &str, by: &str) -> Result<String, CoreError> {
    let seed = json!({"schema": "nf-point-unit-id/1", "title": title, "statement": statement, "labels": labels, "source": source, "created_at": created_at, "by": by});
    let h = sha256_hex(&canonical_bytes(&seed)?);
    Ok(format!("pt_{}", &h[..16]))
}

fn derived_from(source: &Value) -> Value {
    let mut claims: Vec<Value> = Vec::new();
    let mut inputs: Vec<Value> = Vec::new();
    let mut cs: BTreeSet<String> = BTreeSet::new();
    let mut is: BTreeSet<String> = BTreeSet::new();
    for r in source["claim_refs"].as_array().into_iter().flatten() {
        if let Some(id) = r["claim_id"].as_str() {
            if cs.insert(id.to_string()) { claims.push(json!(id)); }
        }
    }
    for r in source["input_refs"].as_array().into_iter().flatten() {
        if let Some(id) = r["id"].as_str() {
            if is.insert(id.to_string()) { inputs.push(json!(id)); }
        }
    }
    json!({"claim_refs": claims, "input_refs": inputs})
}

#[allow(clippy::too_many_arguments)]
fn make_unit(id: &str, version: i64, title: &str, statement: &str, labels: &[String], source: &Value, created_at: &str, updated_at: &str, by: &str, note: Option<&str>) -> Result<Value, CoreError> {
    let mut m = Map::new();
    m.insert("schema".into(), json!(UNIT_VALUE));
    m.insert("id".into(), json!(id));
    m.insert("version".into(), json!(version));
    m.insert("title".into(), json!(title));
    m.insert("statement".into(), json!(statement));
    m.insert("labels".into(), json!(labels));
    m.insert("source".into(), source.clone());
    m.insert("derived_from".into(), derived_from(source));
    m.insert("created_at".into(), json!(created_at));
    m.insert("updated_at".into(), json!(updated_at));
    m.insert("by".into(), json!(by));
    if let Some(n) = note { m.insert("note".into(), json!(n)); }
    let mut unit = Value::Object(m);
    let d = compute_digest(&unit)?;
    unit.as_object_mut().unwrap().insert("point_digest".into(), Value::String(d));
    Ok(unit)
}

fn render_text(unit: &Value) -> String {
    unit["statement"].as_str().unwrap_or("").to_string()
}

fn render_digest(view: &Value, text: &str) -> Result<String, CoreError> {
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-point-render-digest/1"));
    for k in ["id", "form", "point_id", "point_version", "point_digest", "view_template", "question"] {
        if let Some(v) = view.get(k) { m.insert(k.into(), v.clone()); }
    }
    m.insert("rendered_text".into(), json!(text));
    Ok(sha256_hex(&canonical_bytes(&Value::Object(m))?))
}

// ============================================================ source validation

fn normalize_source(v: &Value) -> Result<Value, CoreError> {
    let Some(obj) = v.as_object() else {
        return Err(err_at("NF-PT-011", "$.source", "point.source 必须是对象：claim_refs 或 input_refs 至少 1 条（无来源要点不成立）"));
    };
    let claims = match obj.get("claim_refs") {
        None => Vec::new(),
        Some(Value::Array(a)) => a.clone(),
        _ => return Err(err_at("NF-PT-001", "$.source.claim_refs", "claim_refs 必须是数组")),
    };
    let inputs = match obj.get("input_refs") {
        None => Vec::new(),
        Some(Value::Array(a)) => a.clone(),
        _ => return Err(err_at("NF-PT-001", "$.source.input_refs", "input_refs 必须是数组")),
    };
    if claims.is_empty() && inputs.is_empty() {
        return Err(err_at("NF-PT-011", "$.source", "point 必须有来源：claim_refs 或 input_refs 至少 1 条（claim 是证据层，point 只是表述）"));
    }
    Ok(json!({"claim_refs": claims, "input_refs": inputs}))
}

fn check_claim_ref(root: &Path, r: &Value, i: usize) -> (Vec<Value>, Value) {
    let prefix = format!("$.source.claim_refs[{i}]");
    let mut issues: Vec<Value> = Vec::new();
    let mut bad = |issues: &mut Vec<Value>, m: String| { issues.push(issue("NF-PT-009", &prefix, &m)); };
    let ledger_id = r.get("ledger_id").and_then(Value::as_str).unwrap_or("");
    let claim_id = r.get("claim_id").and_then(Value::as_str).unwrap_or("");
    let ev = r.get("evidence_sha256").and_then(Value::as_str).unwrap_or("");
    let lsha = r.get("ledger_sha256").and_then(Value::as_str).unwrap_or("");
    if ledger_id.is_empty() || claim_id.is_empty() || !is_hex64(ev) || !is_hex64(lsha) {
        bad(&mut issues, "claim_ref 需 ledger_id/claim_id/evidence_sha256/ledger_sha256（64hex）".to_string());
        return (issues, json!({"kind": "claim", "index": i, "status": "invalid"}));
    }
    let rel0 = r.get("ledger_path").and_then(Value::as_str).unwrap_or("");
    let rel = if rel0.is_empty() { format!("{CLAIM_DIR}/{ledger_id}.json") } else { rel0.to_string() };
    if !is_safe_rel(&rel) {
        bad(&mut issues, "ledger_path 必须是 root 内相对路径（无 .. / 盘符 / 反斜杠）".to_string());
        return (issues, json!({"kind": "claim", "index": i, "status": "invalid"}));
    }
    let Some(ledger) = read_json(&root.join(&rel)) else {
        bad(&mut issues, format!("claim ledger 不存在或不是合法 JSON：{rel}（放到 claim-ledgers/<ledger_id>.json 或用 ledger_path 指向）"));
        return (issues, json!({"kind": "claim", "index": i, "status": "invalid", "ledger_path": rel}));
    };
    let lissues = validate("nf-claim-ledger", &ledger);
    if !lissues.is_empty() {
        bad(&mut issues, format!("claim ledger 结构非法（{rel}）：{}", first_issue_text(&lissues)));
        return (issues, json!({"kind": "claim", "index": i, "status": "invalid", "ledger_path": rel}));
    }
    let mut calc = ledger.clone();
    if let Some(o) = calc.as_object_mut() { o.remove("ledger_sha256"); o.remove("signature"); }
    let computed = match canonical_bytes(&calc) { Ok(b) => sha256_hex(&b), Err(e) => { bad(&mut issues, format!("ledger 无法复算摘要：{}", e.message)); return (issues, json!({"kind": "claim", "index": i, "status": "invalid", "ledger_path": rel})); } };
    let declared = ledger.get("ledger_sha256").and_then(Value::as_str).unwrap_or("");
    if computed != declared {
        bad(&mut issues, format!("claim ledger 被篡改：ledger_sha256 复算不符（{rel}）— 证据层不可信，point 不算有效"));
        return (issues, json!({"kind": "claim", "index": i, "status": "invalid", "ledger_path": rel, "ledger_sha256": computed}));
    }
    if ledger.get("ledger_id").and_then(Value::as_str) != Some(ledger_id) {
        bad(&mut issues, format!("ledger_id 不符：引用 {ledger_id}，ledger 文件 {rel} 声明 {:?}", ledger.get("ledger_id")));
        return (issues, json!({"kind": "claim", "index": i, "status": "invalid", "ledger_path": rel}));
    }
    if computed != lsha {
        bad(&mut issues, format!("claim ledger 已变化：当前 ledger_sha256 {computed} 与要点登记 {lsha} 不一致（重验来源后编辑要点）"));
        return (issues, json!({"kind": "claim", "index": i, "status": "invalid", "ledger_path": rel, "ledger_sha256": computed}));
    }
    let claim = ledger["claims"].as_array().and_then(|a| a.iter().find(|c| c["id"].as_str() == Some(claim_id))).cloned();
    let Some(claim) = claim else {
        bad(&mut issues, format!("claim_id 不存在：{claim_id}（ledger {ledger_id}）"));
        return (issues, json!({"kind": "claim", "index": i, "status": "invalid", "ledger_path": rel, "ledger_sha256": computed}));
    };
    let status = claim["status"].as_str().unwrap_or("");
    if status != "verified" {
        bad(&mut issues, format!("claim {claim_id} 状态为 {status}（需 verified；驳回/未核验的 claim 不是有效依据）"));
        return (issues, json!({"kind": "claim", "index": i, "status": "invalid", "ledger_path": rel, "claim_id": claim_id, "claim_status": status}));
    }
    let cev = claim["evidence_sha256"].as_str().unwrap_or("");
    if cev != ev {
        bad(&mut issues, format!("evidence_sha256 与 claim {claim_id} 登记不一致（引用 {ev}，claim {cev}）"));
        return (issues, json!({"kind": "claim", "index": i, "status": "invalid", "ledger_path": rel, "claim_id": claim_id, "claim_status": status}));
    }
    let ev_path = root.join(EVIDENCE_DIR).join(format!("{ev}.json"));
    match fs::read(&ev_path) {
        Ok(bytes) => {
            let actual = sha256_hex(&bytes);
            if actual != ev {
                bad(&mut issues, format!("evidence 文件摘要不符：{EVIDENCE_DIR}/{ev}.json 实际 {actual}"));
            }
        }
        Err(_) => bad(&mut issues, format!("evidence 文件缺失：{EVIDENCE_DIR}/{ev}.json（claim 只有声明不算依据）")),
    }
    let ok = issues.is_empty();
    let check = json!({"kind": "claim", "index": i, "status": if ok { "valid" } else { "invalid" }, "ledger_id": ledger_id, "claim_id": claim_id, "ledger_path": rel, "ledger_sha256": computed, "claim_status": status, "evidence_sha256": ev});
    (issues, check)
}

fn check_input_ref(root: &Path, r: &Value, i: usize) -> (Vec<Value>, Value) {
    let prefix = format!("$.source.input_refs[{i}]");
    let mut issues: Vec<Value> = Vec::new();
    let kind = r.get("kind").and_then(Value::as_str).unwrap_or("");
    let id = r.get("id").and_then(Value::as_str).unwrap_or("");
    let digest = r.get("digest").and_then(Value::as_str).unwrap_or("");
    let locator = r.get("locator").and_then(Value::as_str).unwrap_or("");
    if !matches!(kind, "file" | "dataset" | "artifact") || id.is_empty() || !is_hex64(digest) || locator.is_empty() {
        issues.push(issue("NF-PT-008", &prefix, "input_ref 需 kind∈file|dataset|artifact、id、digest(64hex)、locator"));
        return (issues, json!({"kind": "input", "index": i, "status": "invalid"}));
    }
    if !is_safe_rel(locator) {
        issues.push(issue("NF-PT-008", &prefix, "input_ref.locator 必须是 root 内相对路径（无 .. / 盘符 / 反斜杠）"));
        return (issues, json!({"kind": "input", "index": i, "status": "invalid"}));
    }
    match fs::read(root.join(locator)) {
        Ok(bytes) => {
            let actual = sha256_hex(&bytes);
            if actual != digest {
                issues.push(issue("NF-PT-008", &prefix, &format!("input_ref 摘要不符：{locator} 实际 sha256 {actual}，登记 {digest}")));
            }
        }
        Err(_) => issues.push(issue("NF-PT-008", &prefix, &format!("input_ref 指向的文件不存在：{locator}"))),
    }
    let ok = issues.is_empty();
    (issues, json!({"kind": "input", "index": i, "status": if ok { "valid" } else { "invalid" }, "ref_kind": kind, "id": id, "locator": locator, "digest": digest}))
}

fn validate_source(root: &Path, source: &Value) -> (Vec<Value>, Vec<Value>) {
    let mut issues: Vec<Value> = Vec::new();
    let mut checks: Vec<Value> = Vec::new();
    for (i, r) in source["claim_refs"].as_array().into_iter().flatten().enumerate() {
        let (mut is, c) = check_claim_ref(root, r, i);
        issues.append(&mut is);
        checks.push(c);
    }
    for (i, r) in source["input_refs"].as_array().into_iter().flatten().enumerate() {
        let (mut is, c) = check_input_ref(root, r, i);
        issues.append(&mut is);
        checks.push(c);
    }
    if source["claim_refs"].as_array().map(|a| a.is_empty()).unwrap_or(true)
        && source["input_refs"].as_array().map(|a| a.is_empty()).unwrap_or(true) {
        issues.push(issue("NF-PT-011", "$.source", "point 必须有来源：claim_refs 或 input_refs 至少 1 条"));
    }
    (issues, checks)
}

fn first_source_error(issues: &[Value]) -> CoreError {
    let f = &issues[0];
    let code = f["code"].as_str().unwrap_or("NF-PT-009");
    let path = f["path"].as_str().unwrap_or("$.source");
    let msg = f["message"].as_str().unwrap_or("来源无效");
    CoreError::new(code).with_message(format!("来源校验失败：{msg}（共 {} 处）", issues.len())).at(path)
}

// ============================================================ store

fn unit_dir(root: &Path, id: &str) -> PathBuf { root.join(UNIT_DIR).join(id) }

fn version_files(root: &Path, id: &str) -> Vec<(i64, PathBuf)> {
    let mut out: Vec<(i64, PathBuf)> = Vec::new();
    if let Ok(rd) = fs::read_dir(unit_dir(root, id)) {
        for e in rd.flatten() {
            let p = e.path();
            if !p.is_file() { continue; }
            let n = p.file_name().and_then(|x| x.to_str()).unwrap_or("");
            if let Some(rest) = n.strip_prefix('v') {
                if let Some(num) = rest.strip_suffix(".json") {
                    if let Ok(v) = num.parse::<i64>() { if v >= 1 { out.push((v, p)); } }
                }
            }
        }
    }
    out.sort_by_key(|x| x.0);
    out
}

fn load_unit_file(path: &Path, id: &str, version: i64) -> Result<Value, CoreError> {
    let rel = format!("{UNIT_DIR}/{id}/v{version}.json");
    let unit = read_json(path).ok_or_else(|| err("NF-PT-014", format!("要点版本记录不存在或不是合法 JSON：{rel}")))?;
    let issues = validate(UNIT_SCHEMA, &unit);
    if !issues.is_empty() { return Err(err("NF-PT-014", format!("要点记录 schema 非法（{rel}）：{}", first_issue_text(&issues)))); }
    if unit["id"].as_str() != Some(id) || unit["version"].as_i64() != Some(version) {
        return Err(err("NF-PT-014", format!("要点记录 id/version 与文件不一致：{rel}")));
    }
    let calc = compute_digest(&unit)?;
    if unit["point_digest"].as_str() != Some(calc.as_str()) {
        return Err(err("NF-PT-014", format!("要点记录 point_digest 复算不符（被改？）：{rel}")));
    }
    Ok(unit)
}

fn find_head(root: &Path, id: &str) -> Result<Option<(i64, Value)>, CoreError> {
    let files = version_files(root, id);
    let Some((ver, p)) = files.last() else { return Ok(None); };
    let unit = load_unit_file(p, id, *ver)?;
    Ok(Some((*ver, unit)))
}

fn find_version(root: &Path, id: &str, version: i64) -> Result<Option<Value>, CoreError> {
    let p = unit_dir(root, id).join(format!("v{version}.json"));
    if !p.is_file() {
        if !unit_dir(root, id).is_dir() { return Ok(None); }
        return Ok(None);
    }
    Ok(Some(load_unit_file(&p, id, version)?))
}

fn view_path(root: &Path, point_id: &str, view_id: &str) -> PathBuf {
    root.join(VIEW_DIR).join(point_id).join(format!("{view_id}.json"))
}

fn load_view(root: &Path, point_id: &str, view_id: &str) -> Result<Option<Value>, CoreError> {
    let p = view_path(root, point_id, view_id);
    if !p.is_file() { return Ok(None); }
    let rel = format!("{VIEW_DIR}/{point_id}/{view_id}.json");
    let v = read_json(&p).ok_or_else(|| err("NF-PT-014", format!("view 记录不是合法 JSON：{rel}")))?;
    let issues = validate(VIEW_SCHEMA, &v);
    if !issues.is_empty() { return Err(err("NF-PT-014", format!("view 记录 schema 非法（{rel}）：{}", first_issue_text(&issues)))); }
    if v["id"].as_str() != Some(view_id) || v["point_id"].as_str() != Some(point_id) {
        return Err(err("NF-PT-014", format!("view 记录 id/point_id 与路径不一致：{rel}")));
    }
    Ok(Some(v))
}

fn list_point_views(root: &Path, point_id: &str) -> Vec<(PathBuf, String)> {
    let mut out: Vec<(PathBuf, String)> = Vec::new();
    if let Ok(rd) = fs::read_dir(root.join(VIEW_DIR).join(point_id)) {
        for e in rd.flatten() {
            let p = e.path();
            if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") {
                let name = p.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string();
                if name.ends_with(".json") { out.push((p, name)); }
            }
        }
    }
    out.sort_by(|a, b| a.1.cmp(&b.1));
    out
}

fn form_index(form: &str) -> usize { match form { "longform" => 0, "card" => 1, "qa" => 2, _ => 3 } }

fn view_locator(point_id: &str, view_id: &str) -> String { format!("path:{VIEW_DIR}/{point_id}/{view_id}.json#/point_id") }
fn view_address(view_id: &str) -> String { format!("nf://point-view/{view_id}") }

fn view_state(root: &Path, view: &Value) -> Result<Value, CoreError> {
    let pid = view["point_id"].as_str().unwrap_or("");
    let vid = view["id"].as_str().unwrap_or("");
    let Some((head_ver, head)) = find_head(root, pid)? else {
        return Err(err("NF-PT-004", format!("view {vid} 引用的 point 不存在：{pid}")));
    };
    let pinned_ver = view["point_version"].as_i64().unwrap_or(0);
    let pinned = find_version(root, pid, pinned_ver)?;
    let mut issues: Vec<Value> = Vec::new();
    let mut text = String::new();
    let mut rd = String::new();
    if let Some(pu) = &pinned {
        if pu["point_digest"].as_str() != view["point_digest"].as_str() {
            issues.push(issue("NF-PT-014", &format!("{VIEW_DIR}/{pid}/{vid}.json#/point_digest"), "view.point_digest 与所钉版本的真实 digest 不符"));
        }
        text = render_text(pu);
        rd = render_digest(view, &text)?;
        if rd != view["render_digest"].as_str().unwrap_or("") {
            issues.push(issue("NF-PT-014", &format!("{VIEW_DIR}/{pid}/{vid}.json#/render_digest"), "view.render_digest 与按所钉版本重算的摘要不符（view 被改）"));
        }
    } else {
        issues.push(issue("NF-PT-014", &format!("{UNIT_DIR}/{pid}/v{pinned_ver}.json"), "view 钉住的 point 版本不存在"));
    }
    let current_text = render_text(&head);
    let mut cur_view = view.clone();
    cur_view["point_version"] = json!(head_ver);
    cur_view["point_digest"] = head["point_digest"].clone();
    let current_rd = render_digest(&cur_view, &current_text)?;
    let fresh = issues.is_empty() && pinned_ver == head_ver && view["point_digest"] == head["point_digest"];
    let state = if !issues.is_empty() { "invalid" } else if fresh { "fresh" } else { "stale" };
    Ok(json!({
        "schema": "nf-point-view-state/1", "view": view, "view_id": vid, "form": view["form"],
        "state": state, "stale": state != "fresh", "issues": issues,
        "rendered_text": text, "render_digest": if rd.is_empty() { Value::Null } else { json!(rd) },
        "recorded_render_digest": view["render_digest"],
        "point_id": pid, "point_version": pinned_ver, "point_digest": view["point_digest"],
        "current_point_version": head_ver, "current_point_digest": head["point_digest"],
        "current_rendered_text": current_text, "current_render_digest": current_rd,
        "bind": view["bind"], "doc": view["bind"]["doc"], "path": view["bind"]["path"],
        "locator": view_locator(pid, vid), "address": view_address(vid)
    }))
}

fn append_render_history(root: &Path, view: &Value, text: &str, at: &str) {
    let vid = view["id"].as_str().unwrap_or("");
    let p = root.join(HISTORY_DIR).join(format!("{vid}.json"));
    let mut doc = read_json(&p).unwrap_or_else(|| json!({"schema": "nf-point-view-history/1", "view_id": vid, "renders": []}));
    if let Some(arr) = doc.get_mut("renders").and_then(Value::as_array_mut) {
        arr.push(json!({"form": view["form"], "point_id": view["point_id"], "point_version": view["point_version"], "point_digest": view["point_digest"], "render_digest": view["render_digest"], "rendered_text": text, "rendered_at": at}));
    }
    let _ = write_replace(&p, &pretty(&doc));
}

// ============================================================ point-create

pub fn point_create_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let title = req_str_pt(req, "title")?.trim().to_string();
    let statement = req_str_pt(req, "statement")?.to_string();
    if statement.trim().is_empty() { return Err(err_at("NF-PT-001", "$.statement", "statement 不能为空（唯一 canonical 文本）")); }
    if statement.chars().count() > MAX_TEXT { return Err(err_at("NF-PT-001", "$.statement", format!("statement 超过 {MAX_TEXT} 字符"))); }
    let labels = labels_of(req)?.unwrap_or_default();
    let raw_source = req.get("source").cloned().unwrap_or(Value::Null);
    let source = normalize_source(&raw_source)?;
    let (issues, _checks) = validate_source(&root, &source);
    if !issues.is_empty() { return Err(first_source_error(&issues)); }
    let at = at_of(req)?;
    let by = by_of(req)?;
    let note = opt_str_pt(req, "note")?;
    let id = compute_point_id(&title, &statement, &labels, &source, &at, &by)?;
    let unit = make_unit(&id, 1, &title, &statement, &labels, &source, &at, &at, &by, note)?;
    let issues = validate(UNIT_SCHEMA, &unit);
    if !issues.is_empty() { return Err(err_at("NF-PT-002", "$", format!("要点单元自检失败：{}", first_issue_text(&issues)))); }
    let p = unit_dir(&root, &id).join("v1.json");
    if p.is_file() {
        let existing = load_unit_file(&p, &id, 1)?;
        if existing == unit {
            return Ok((0, json!({"schema": "nf-point-operation/1", "action": "create", "ok": true, "already": true, "point": existing, "state": "valid", "issues": []})));
        }
        return Err(err("NF-PT-003", format!("要点 id 已存在且内容不同：{id}（重复提交请保持相同 at/by；新要点请改 title/statement/at）")));
    }
    write_new_exclusive(&p, &pretty(&unit), "NF-PT-003")?;
    let (read_issues, checks) = validate_source(&root, &unit["source"]);
    Ok((0, json!({"schema": "nf-point-operation/1", "action": "create", "ok": true, "already": false, "point": unit, "state": if read_issues.is_empty() { "valid" } else { "invalid" }, "issues": read_issues, "source_checks": checks, "path": format!("{UNIT_DIR}/{id}/v1.json")})))
}

// ============================================================ point-edit

pub fn point_edit_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let id = req_str_pt(req, "id")?;
    let Some((ver, cur)) = find_head(&root, id)? else {
        return Err(err("NF-PT-004", format!("point 不存在：{id}")));
    };
    let cur_digest = cur["point_digest"].as_str().unwrap_or("").to_string();
    let expect = match req.get("if_match_digest") {
        Some(Value::String(s)) if !s.is_empty() => s.clone(),
        _ => return Err(err_at("NF-PT-010", "$.if_match_digest", "编辑要点必须提供 if_match_digest（乐观并发；不支持无版本覆盖）")),
    };
    if expect != cur_digest {
        return Err(err_at("NF-PT-010", "$.if_match_digest", format!("if_match_digest 冲突：当前 {cur_digest}，请求 {expect}；先 point-show 再重试")));
    }
    let at = at_of(req)?;
    let by = by_of(req)?;
    let note_in = opt_str_pt(req, "note")?;
    let title = match opt_str_pt(req, "title")? { Some(t) if !t.trim().is_empty() => t.to_string(), Some(_) => return Err(err_at("NF-PT-001", "$.title", "title 不能为空")), None => cur["title"].as_str().unwrap_or("").to_string() };
    let statement = match opt_str_pt(req, "statement")? { Some(s) if !s.trim().is_empty() => s.to_string(), Some(_) => return Err(err_at("NF-PT-001", "$.statement", "statement 不能为空")), None => cur["statement"].as_str().unwrap_or("").to_string() };
    let labels: Vec<String> = match labels_of(req)? { Some(l) => l, None => cur["labels"].as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(|s| s.to_string())).collect()).unwrap_or_default() };
    let source = match req.get("source") { Some(v) => normalize_source(v)?, None => cur["source"].clone() };
    let (issues, _checks) = validate_source(&root, &source);
    if !issues.is_empty() { return Err(first_source_error(&issues)); }
    let note = note_in.or_else(|| cur.get("note").and_then(Value::as_str));
    let old_labels: Vec<String> = cur["labels"].as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(|s| s.to_string())).collect()).unwrap_or_default();
    let source_changed = source != cur["source"];
    let mut changed: Vec<&str> = Vec::new();
    if title != cur["title"].as_str().unwrap_or("") { changed.push("title"); }
    if statement != cur["statement"].as_str().unwrap_or("") { changed.push("statement"); }
    if labels != old_labels { changed.push("labels"); }
    if source_changed { changed.push("source"); }
    let content_changed = !changed.is_empty();
    if note_in.is_some() && note != cur.get("note").and_then(Value::as_str) { changed.push("note"); }
    if !content_changed {
        return Ok((0, json!({"schema": "nf-point-operation/1", "action": "edit", "ok": true, "already": true, "point": cur, "previous_version": ver, "previous_digest": cur_digest, "changed": [], "state": "valid", "issues": []})));
    }
    let do_rerender = match req.get("rerender") { None | Some(Value::Null) => true, Some(Value::Bool(b)) => *b, Some(_) => return Err(err_at("NF-PT-001", "$.rerender", "rerender 必须是 boolean")) };
    // 写入前预检：若要自动重渲染，先确认该点所有 view 记录完整（损坏/被改 → 拒绝编辑，零写入，避免半更新）
    if do_rerender {
        for (vp, vn) in list_point_views(&root, id) {
            let v = load_view(&root, id, vn.trim_end_matches(".json"))?;
            if let Some(v) = v {
                let st = view_state(&root, &v)?;
                if st["state"] == "invalid" {
                    return Err(err("NF-PT-014", format!("要点 {id} 有损坏/不一致的 view {}（render_digest 或 pin 不符）：拒绝在自动重渲染前写入新版本；先修复或移除该 view，或传 rerender:false 仅保存", vp.file_stem().and_then(|x| x.to_str()).unwrap_or(""))));
                }
            }
        }
    }
    let new_version = ver + 1;
    let candidate = make_unit(id, new_version, &title, &statement, &labels, &source, cur["created_at"].as_str().unwrap_or(&at), &at, &by, note)?;
    let vissues = validate(UNIT_SCHEMA, &candidate);
    if !vissues.is_empty() { return Err(err_at("NF-PT-002", "$", format!("要点单元自检失败：{}", first_issue_text(&vissues)))); }
    let p = unit_dir(&root, id).join(format!("v{new_version}.json"));
    write_new_exclusive(&p, &pretty(&candidate), "NF-PT-010")?;
    let mut rerendered = Value::Null;
    if do_rerender {
        match render_all_for_point(&root, id, None, &at, &by) {
            Ok(v) => rerendered = v,
            Err(e) => return Err(err("NF-PT-007", format!("新版本 {new_version} 已写入，但三形态重渲染失败：{}；view 仍为 stale，可用 nf point render --point-id {id} --confirm 重试", e.message))),
        }
    }
    Ok((0, json!({"schema": "nf-point-operation/1", "action": "edit", "ok": true, "already": false, "point": candidate, "previous_version": ver, "previous_digest": cur_digest, "changed": changed, "state": "valid", "issues": [], "path": format!("{UNIT_DIR}/{id}/v{new_version}.json"), "rerendered": rerendered})))
}

// ============================================================ point-view-create

fn default_slot(form: &str) -> &'static str { match form { "longform" => "body", "card" => "card", _ => "qa" } }
fn default_wraps(form: &str) -> &'static str { match form { "longform" => "paragraph", "card" => "one_line", _ => "qa_answer" } }

fn validate_template(form: &str, t: &Value) -> Result<(), CoreError> {
    let Some(o) = t.as_object() else { return Err(err_at("NF-PT-012", "$.view_template", "view_template 必须是对象 {slot, wraps}")); };
    for k in o.keys() { if k != "slot" && k != "wraps" { return Err(err_at("NF-PT-012", &format!("$.view_template.{k}"), "view_template 只允许 slot/wraps（只做包装，不改变 statement）")); } }
    let slot = t["slot"].as_str().unwrap_or("");
    if slot.is_empty() || slot.len() > 64 { return Err(err_at("NF-PT-012", "$.view_template.slot", "slot 必须非空且 <=64 字节")); }
    let wraps = t["wraps"].as_str().unwrap_or("");
    let want = default_wraps(form);
    if wraps != want { return Err(err_at("NF-PT-012", "$.view_template.wraps", format!("{form} 的 wraps 必须是 {want}（三形态只做包装，不重写 statement）"))); }
    Ok(())
}

fn bind_of(req: &Value) -> Result<(String, String), CoreError> {
    let b = req.get("bind").cloned().unwrap_or(Value::Null);
    let doc = b["doc"].as_str().unwrap_or("").trim().to_string();
    let path = b["path"].as_str().unwrap_or("").trim().to_string();
    if doc.is_empty() || path.is_empty() { return Err(err_at("NF-PT-001", "$.bind", "bind 需 {doc, path}（非空 string：引用落在哪个文档的哪个位置）")); }
    if doc.chars().count() > 200 || path.chars().count() > 200 || doc.chars().any(|c| (c as u32) < 0x20) || path.chars().any(|c| (c as u32) < 0x20) {
        return Err(err_at("NF-PT-001", "$.bind", "bind.doc/path 过长或含控制字符"));
    }
    Ok((doc, path))
}

pub fn point_view_create_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let form = req_str_pt(req, "form")?;
    if !FORMS.contains(&form) { return Err(err_at("NF-PT-012", "$.form", format!("form 必须是 {} 之一", FORMS.join("|")))); }
    let point_id = req_str_pt(req, "point_id")?;
    let (doc, path) = bind_of(req)?;
    let template = match req.get("view_template") {
        Some(v) => v.clone(),
        None => json!({"slot": default_slot(form), "wraps": default_wraps(form)}),
    };
    validate_template(form, &template)?;
    let question = opt_str_pt(req, "question")?.map(|s| s.to_string());
    if form == "qa" {
        if question.as_deref().map(|q| q.trim().is_empty()).unwrap_or(true) { return Err(err_at("NF-PT-012", "$.question", "qa view 必须有非空 question（答案引用 point）")); }
    } else if question.is_some() {
        return Err(err_at("NF-PT-012", "$.question", "只有 qa view 可带 question"));
    }
    let at = at_of(req)?;
    let by = by_of(req)?;
    let Some((ver, head)) = find_head(&root, point_id)? else { return Err(err("NF-PT-004", format!("point 不存在：{point_id}"))); };
    let qv = question.as_ref().map(|q| json!(q)).unwrap_or(Value::Null);
    let seed = json!({"schema": "nf-point-view-id/1", "form": form, "point_id": point_id, "bind": {"doc": doc, "path": path}, "question": qv});
    let h = sha256_hex(&canonical_bytes(&seed)?);
    let vid = format!("ptv_{}", &h[..16]);
    let p = view_path(&root, point_id, &vid);
    if p.is_file() {
        let existing = load_view(&root, point_id, &vid)?.unwrap();
        let st = view_state(&root, &existing)?;
        return Ok((0, json!({"schema": "nf-point-render/1", "action": "view-create", "already": true, "total": 1, "changed": 0, "rendered": [st], "view": existing})));
    }
    let mut view = json!({"schema": VIEW_VALUE, "id": vid, "form": form, "point_id": point_id, "point_version": ver, "point_digest": head["point_digest"], "view_template": template, "bind": {"doc": doc, "path": path}, "created_at": at, "rendered_at": at});
    if let Some(q) = &question { view["question"] = json!(q); }
    let text = render_text(&head);
    let rd = render_digest(&view, &text)?;
    view["render_digest"] = json!(rd);
    let vissues = validate(VIEW_SCHEMA, &view);
    if !vissues.is_empty() { return Err(err_at("NF-PT-002", "$", format!("view 记录自检失败：{}", first_issue_text(&vissues)))); }
    write_new_exclusive(&p, &pretty(&view), "NF-PT-003")?;
    append_render_history(&root, &view, &text, &at);
    let st = view_state(&root, &view)?;
    Ok((0, json!({"schema": "nf-point-render/1", "action": "view-create", "already": false, "total": 1, "changed": 1, "rendered": [st], "view": view, "by": by})))
}

// ============================================================ point-render

fn new_view_from_head(view: &Value, head_ver: i64, head: &Value, at: &str) -> Result<(Value, String), CoreError> {
    let mut nv = view.clone();
    nv["point_version"] = json!(head_ver);
    nv["point_digest"] = head["point_digest"].clone();
    nv["rendered_at"] = json!(at);
    let text = render_text(head);
    let rd = render_digest(&nv, &text)?;
    nv["render_digest"] = json!(rd);
    let vissues = validate(VIEW_SCHEMA, &nv);
    if !vissues.is_empty() { return Err(err_at("NF-PT-002", "$", format!("view 记录自检失败：{}", first_issue_text(&vissues)))); }
    Ok((nv, text))
}

fn render_all_for_point(root: &Path, point_id: &str, form_filter: Option<&str>, at: &str, _by: &str) -> Result<Value, CoreError> {
    let Some((head_ver, head)) = find_head(root, point_id)? else { return Err(err("NF-PT-004", format!("point 不存在：{point_id}"))); };
    let mut entries: Vec<(PathBuf, Value, String)> = Vec::new();
    let mut errors: Vec<Value> = Vec::new();
    for (p, _name) in list_point_views(root, point_id) {
        let vid = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
        let view = match load_view(root, point_id, &vid) { Ok(Some(v)) => v, Ok(None) => continue, Err(e) => { errors.push(json!({"view_id": vid, "message": e.message, "code": e.code})); continue; } };
        if let Some(f) = form_filter { if view["form"].as_str() != Some(f) { continue; } }
        let st = view_state(root, &view)?;
        if st["state"] == "invalid" {
            errors.push(json!({"view_id": vid, "message": "view 记录损坏/不一致（render_digest 或 pin 不符）；拒绝在其上声称同步"}));
            continue;
        }
        if st["state"] == "fresh" { continue; }
        let (nv, text2) = new_view_from_head(&view, head_ver, &head, at)?;
        entries.push((p, nv, text2));
    }
    if !errors.is_empty() {
        return Err(err("NF-PT-014", format!("有 {} 个 view 记录损坏，不能声称三形态同步：{}", errors.len(), errors[0]["message"])));
    }
    // atomic-ish: snapshot old bytes, write all, rollback on failure
    let mut snapshots: Vec<(PathBuf, Vec<u8>)> = Vec::new();
    for (p, _, _) in &entries {
        let old = fs::read(p).unwrap_or_default();
        snapshots.push((p.clone(), old));
    }
    let mut written: Vec<(PathBuf, Value, String)> = Vec::new();
    for (p, nv, text) in entries {
        if let Err(e) = write_replace(&p, &pretty(&nv)) {
            for (old_p, old_bytes) in &snapshots { let _ = fs::write(old_p, old_bytes); }
            return Err(err("NF-PT-007", format!("重渲染写盘失败，已回滚旧 view：{}", e.message)));
        }
        written.push((p, nv, text));
    }
    let mut rendered: Vec<Value> = Vec::new();
    for (p, nv, text) in &written {
        append_render_history(root, nv, text, at);
        let st = view_state(root, nv)?;
        let mut o = st;
        o["changed"] = json!(true);
        o["path"] = json!(p.file_name().and_then(|x| x.to_str()).unwrap_or(""));
        rendered.push(o);
    }
    rendered.sort_by(|a, b| {
        let ka = (form_index(a["form"].as_str().unwrap_or("")), a["view_id"].as_str().unwrap_or("").to_string());
        let kb = (form_index(b["form"].as_str().unwrap_or("")), b["view_id"].as_str().unwrap_or("").to_string());
        ka.cmp(&kb)
    });
    Ok(json!({"schema": "nf-point-render/1", "action": "render", "point_id": point_id, "point_version": head_ver, "point_digest": head["point_digest"], "changed": rendered.len(), "total": rendered.len(), "rendered": rendered, "already": rendered.is_empty()}))
}

fn render_one_view(root: &Path, vid: &str, at: &str) -> Result<Value, CoreError> {
    let Some((pid, view)) = find_view_anywhere(root, vid) else { return Err(err("NF-PT-005", format!("view 不存在：{vid}"))); };
    let st = view_state(root, &view)?;
    if st["state"] == "invalid" {
        return Err(err("NF-PT-014", format!("view {vid} 记录不一致，拒绝在其上重渲染：{}", st["issues"].as_array().and_then(|a| a.first()).map(|i| i["message"].as_str().unwrap_or("")).unwrap_or("被改"))));
    }
    if st["state"] == "fresh" {
        let mut o = st;
        o["changed"] = json!(false);
        return Ok(json!({"schema": "nf-point-render/1", "action": "render", "already": true, "changed": 0, "total": 1, "rendered": [o], "point_id": pid, "point_version": view["point_version"], "point_digest": view["point_digest"]}));
    }
    let Some((head_ver, head)) = find_head(root, &pid)? else { return Err(err("NF-PT-004", format!("point 不存在：{pid}"))); };
    let (nv, text) = new_view_from_head(&view, head_ver, &head, at)?;
    let p = view_path(root, &pid, vid);
    let old = fs::read(&p).unwrap_or_default();
    if let Err(e) = write_replace(&p, &pretty(&nv)) {
        let _ = fs::write(&p, &old);
        return Err(err("NF-PT-007", format!("重渲染写盘失败，已回滚旧 view：{}", e.message)));
    }
    append_render_history(root, &nv, &text, at);
    let mut o = view_state(root, &nv)?;
    o["changed"] = json!(true);
    Ok(json!({"schema": "nf-point-render/1", "action": "render", "already": false, "changed": 1, "total": 1, "rendered": [o], "point_id": pid, "point_version": head_ver, "point_digest": head["point_digest"]}))
}
pub fn point_render_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let view_id = opt_str_pt(req, "view_id")?;
    let point_id = opt_str_pt(req, "point_id")?;
    let form_filter = opt_str_pt(req, "form")?;
    if let Some(f) = form_filter { if !FORMS.contains(&f) { return Err(err_at("NF-PT-012", "$.form", format!("form 必须是 {} 之一", FORMS.join("|")))); } }
    let at = at_of(req)?;
    let by = by_of(req)?;
    match (view_id, point_id) {
        (Some(vid), None) => {
            if form_filter.is_some() { return Err(err_at("NF-PT-001", "$.form", "form 过滤只可与 point_id 同用；view_id 渲染单条")); }
            let res = render_one_view(&root, vid, &at)?;
            Ok((0, res))
        }
        (None, Some(pid)) => {
            let res = render_all_for_point(&root, pid, form_filter, &at, &by)?;
            Ok((0, res))
        }
        _ => Err(err_at("NF-PT-001", "$", "point-render 需要 view_id 或 point_id（二选一）")),
    }
}

// ============================================================ point-view-show

fn find_view_anywhere(root: &Path, view_id: &str) -> Option<(String, Value)> {
    let base = root.join(VIEW_DIR);
    if let Ok(rd) = fs::read_dir(&base) {
        for e in rd.flatten() {
            let dir = e.path();
            if !dir.is_dir() { continue; }
            let pid = dir.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string();
            if let Ok(Some(v)) = load_view(root, &pid, view_id) { return Some((pid, v)); }
        }
    }
    None
}

pub fn point_view_show_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let id = opt_str_pt(req, "id")?;
    if let Some(vid) = id {
        let found = find_view_anywhere(&root, vid);
        let Some((_pid, view)) = found else { return Err(err("NF-PT-005", format!("view 不存在：{vid}"))); };
        let st = view_state(&root, &view)?;
        return Ok((0, st));
    }
    match opt_str_pt(req, "point_id")? {
        Some(pid) => {
            let Some((_v, _h)) = find_head(&root, pid)? else { return Err(err("NF-PT-004", format!("point 不存在：{pid}"))); };
            let mut views: Vec<Value> = Vec::new();
            let mut invalid: Vec<Value> = Vec::new();
            for (p, _n) in list_point_views(&root, pid) {
                let vid = p.file_stem().and_then(|x| x.to_str()).unwrap_or("");
                match load_view(&root, pid, vid) {
                    Ok(Some(v)) => views.push(view_state(&root, &v)?),
                    Ok(None) => {}
                    Err(e) => invalid.push(json!({"path": format!("{VIEW_DIR}/{pid}/{vid}.json"), "message": e.message})),
                }
            }
            views.sort_by(|a, b| {
                let ka = (form_index(a["form"].as_str().unwrap_or("")), a["view_id"].as_str().unwrap_or("").to_string());
                let kb = (form_index(b["form"].as_str().unwrap_or("")), b["view_id"].as_str().unwrap_or("").to_string());
                ka.cmp(&kb)
            });
            Ok((0, json!({"schema": "nf-point-view-list/1", "point_id": pid, "views": views, "count": views.len(), "invalid": invalid})))
        }
        None => Err(err_at("NF-PT-001", "$", "point-view-show 需要 id（单条）或 point_id（该点全部三形态）")),
    }
}

// ============================================================ point-show / point-list

fn point_summary(root: &Path, id: &str, head_ver: i64, head: &Value) -> Value {
    let mut by_form = [0i64; 3];
    let mut total = 0i64;
    let mut stale = 0i64;
    for (p, _n) in list_point_views(root, id) {
        let vid = p.file_stem().and_then(|x| x.to_str()).unwrap_or("");
        let Ok(Some(v)) = load_view(root, id, vid) else { continue; };
        total += 1;
        let fi = form_index(v["form"].as_str().unwrap_or(""));
        if fi < 3 { by_form[fi] += 1; }
        if !(v["point_version"].as_i64() == Some(head_ver) && v["point_digest"] == head["point_digest"]) { stale += 1; }
    }
    json!({"total": total, "fresh": total - stale, "stale": stale, "by_form": {"longform": by_form[0], "card": by_form[1], "qa": by_form[2]}})
}

pub fn point_show_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let id = req_str_pt(req, "id")?;
    let Some((head_ver, head)) = find_head(&root, id)? else { return Err(err("NF-PT-004", format!("point 不存在：{id}"))); };
    let want_version = match req.get("version") { None | Some(Value::Null) => None, Some(Value::Number(n)) if n.as_i64().is_some() => n.as_i64(), _ => return Err(err_at("NF-PT-001", "$.version", "version 必须是正整数")) };
    let (ver, unit) = match want_version {
        Some(v) => { let u = find_version(&root, id, v)?.ok_or_else(|| err("NF-PT-004", format!("point {id} 不存在版本 v{v}（当前 v{head_ver}）")))?; (v, u) },
        None => (head_ver, head.clone()),
    };
    let (issues, checks) = validate_source(&root, &unit["source"]);
    let state = if issues.is_empty() { "valid" } else { "invalid" };
    let versions: Vec<Value> = version_files(&root, id).iter().map(|(v, p)| {
        let u = read_json(p).unwrap_or(Value::Null);
        json!({"version": v, "point_digest": u["point_digest"], "updated_at": u["updated_at"], "by": u["by"], "is_current": *v == head_ver})
    }).collect();
    Ok((0, json!({
        "schema": "nf-point-show/1", "found": true, "point": unit, "state": state, "issues": issues, "source_checks": checks,
        "version": ver, "current_version": head_ver, "current_point_digest": head["point_digest"], "is_current": ver == head_ver,
        "versions": versions, "usage": point_summary(&root, id, head_ver, &head)
    })))
}

/// V6-32 qa-source-map 只读轻量视图：按版本读 point 原件（title/statement/point_digest/source），不计算 versions/usage、不改任何状态。
pub fn point_version_raw(root: &Path, id: &str, version: i64) -> Result<Option<Value>, CoreError> { find_version(root, id, version) }

/// V6-31 卡片投影只读轻量视图：只返回当前版本 title/statement/version/point_digest/source（不含 versions/usage，不改任何状态）。
pub fn point_head_raw(root: &Path, id: &str) -> Result<Value, CoreError> {
    let Some((head_ver, head)) = find_head(root, id)? else { return Err(err("NF-PT-004", format!("point 不存在：{id}"))); };
    Ok(json!({"id": id, "version": head_ver, "title": head["title"], "statement": head["statement"], "point_digest": head["point_digest"], "source": head["source"]}))
}

/// V6-31 卡片投影只读来源校验：对某 point 的 source 做与 point-show 相同的 validate_source，返回 (valid, issues)。
pub fn point_source_check(root: &Path, source: &Value) -> (bool, Vec<Value>) {
    let (issues, _checks) = validate_source(root, source);
    (issues.is_empty(), issues)
}

pub fn point_list_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let query = opt_str_pt(req, "query")?.map(|s| s.to_lowercase());
    let label = opt_str_pt(req, "label")?;
    let mut items: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let mut ids: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(root.join(UNIT_DIR)) {
        for e in rd.flatten() {
            let p = e.path();
            if p.is_dir() { if let Some(n) = p.file_name().and_then(|x| x.to_str()) { if n.starts_with("pt_") { ids.push(n.to_string()); } } }
        }
    }
    ids.sort();
    let mut scanned = 0usize;
    for id in ids {
        let (head_ver, head) = match find_head(&root, &id) { Ok(Some(x)) => x, Ok(None) => { invalid.push(json!({"path": format!("{UNIT_DIR}/{id}"), "message": "没有任何版本记录"})); continue; } Err(e) => { invalid.push(json!({"path": format!("{UNIT_DIR}/{id}"), "message": e.message})); continue; } };
        let (issues, _checks) = validate_source(&root, &head["source"]);
        if let Some(q) = &query {
            let hay = format!("{} {} {}", head["title"].as_str().unwrap_or(""), head["statement"].as_str().unwrap_or(""), head["labels"].as_array().map(|a| a.iter().filter_map(|x| x.as_str()).collect::<Vec<_>>().join(" ")).unwrap_or_default()).to_lowercase();
            if !hay.contains(q.as_str()) { continue; }
        }
        if let Some(l) = label { if !head["labels"].as_array().map(|a| a.iter().any(|x| x.as_str() == Some(l))).unwrap_or(false) { continue; } }
        let usage = point_summary(&root, &id, head_ver, &head);
        scanned += 1;
        items.push(json!({"id": id, "title": head["title"], "statement": head["statement"], "labels": head["labels"], "version": head_ver, "point_digest": head["point_digest"], "state": if issues.is_empty() { "valid" } else { "invalid" }, "issues": issues, "updated_at": head["updated_at"], "usage": usage}));
    }
    Ok((0, json!({"schema": "nf-point-list/1", "points": items, "count": items.len(), "scanned": scanned, "invalid": invalid})))
}

// ============================================================ point-usage

pub fn point_usage_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let id = match req.get("point_id") { Some(Value::String(s)) if !s.is_empty() => s.as_str(), _ => req_str_pt(req, "id")? };
    let Some((head_ver, head)) = find_head(&root, id)? else { return Err(err("NF-PT-004", format!("point 不存在：{id}"))); };
    let (issues, _checks) = validate_source(&root, &head["source"]);
    let point_state = if issues.is_empty() { "valid" } else { "invalid" };
    let mut used_by: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let mut by_form = [0i64; 3];
    let files = list_point_views(&root, id);
    let views_scanned = files.len();
    for (p, _name) in files {
        let vid = p.file_stem().and_then(|x| x.to_str()).unwrap_or("");
        let rel = format!("{VIEW_DIR}/{id}/{vid}.json");
        let Some(v) = read_json(&p) else { invalid.push(json!({"path": rel, "message": "view 记录不是合法 JSON"})); continue; };
        let vis = validate(VIEW_SCHEMA, &v);
        if !vis.is_empty() { invalid.push(json!({"path": rel, "message": format!("view schema 非法：{}", first_issue_text(&vis))})); continue; }
        if v["point_id"].as_str() != Some(id) || v["id"].as_str() != Some(vid) { invalid.push(json!({"path": rel, "message": "view 的 id/point_id 与路径不一致"})); continue; }
        let pinned_ver = v["point_version"].as_i64().unwrap_or(0);
        let fresh_pin = pinned_ver == head_ver && v["point_digest"] == head["point_digest"];
        if fresh_pin {
            let text = render_text(&head);
            let rd = render_digest(&v, &text)?;
            if v["render_digest"].as_str() != Some(rd.as_str()) { invalid.push(json!({"path": rel, "message": "view.render_digest 与按当前 point 重算不符（view 被改）"})); continue; }
        } else {
            match find_version(&root, id, pinned_ver) {
                Ok(Some(pu)) => {
                    if pu["point_digest"].as_str() != v["point_digest"].as_str() { invalid.push(json!({"path": rel, "message": "view 钉住的 point version/digest 不一致"})); continue; }
                }
                Ok(None) => { invalid.push(json!({"path": rel, "message": format!("view 钉住的 point 版本 v{pinned_ver} 不存在")})); continue; }
                Err(e) => { invalid.push(json!({"path": rel, "message": e.message})); continue; }
            }
        }
        let form = v["form"].as_str().unwrap_or("");
        let fi = form_index(form);
        if fi < 3 { by_form[fi] += 1; }
        let doc = v["bind"]["doc"].as_str().unwrap_or("").to_string();
        let path = v["bind"]["path"].as_str().unwrap_or("").to_string();
        used_by.push(json!({
            "form": form, "view_id": vid, "id": doc, "doc": doc, "path": path,
            "state": if fresh_pin { "fresh" } else { "stale" }, "stale": !fresh_pin,
            "point_version": pinned_ver, "point_digest": v["point_digest"], "render_digest": v["render_digest"],
            "locator": view_locator(id, vid), "address": view_address(vid)
        }));
    }
    used_by.sort_by(|a, b| {
        let ka = (form_index(a["form"].as_str().unwrap_or("")), a["view_id"].as_str().unwrap_or("").to_string());
        let kb = (form_index(b["form"].as_str().unwrap_or("")), b["view_id"].as_str().unwrap_or("").to_string());
        ka.cmp(&kb)
    });
    let total = used_by.len() as i64;
    let stale = used_by.iter().filter(|u| u["stale"] == Value::Bool(true)).count() as i64;
    let mut report = json!({
        "schema": USAGE_VALUE, "point_id": id, "point_version": head_ver, "point_digest": head["point_digest"],
        "point_state": point_state, "issues": issues,
        "by_form": {"longform": by_form[0], "card": by_form[1], "qa": by_form[2]},
        "used_by": used_by,
        "summary": {"total": total, "fresh": total - stale, "stale": stale},
        "scope": {"scanned_dirs": [format!("{VIEW_DIR}/{id}")], "views_scanned": views_scanned, "forms": FORMS},
        "invalid": invalid
    });
    let digest = sha256_hex(&canonical_bytes(&report)?);
    report.as_object_mut().unwrap().insert("usage_digest".into(), Value::String(digest));
    let vissues = validate(USAGE_SCHEMA, &report);
    if !vissues.is_empty() { return Err(err_at("NF-PT-002", "$", format!("usage 报告自检失败：{}", first_issue_text(&vissues)))); }
    Ok((0, report))
}

#[allow(dead_code)]
fn _unused() { let _ = err("NF-PT-013", ""); }
