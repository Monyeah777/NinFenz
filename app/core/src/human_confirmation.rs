//! V6-56 人工确认点（恒真）— nf-human-confirmation/1 + 恒真 human gate。
//!
//! - 凭证：nf-human-confirmation/1，subject{kind,id,digest,path?} 绑定被确认内容摘要；
//!   principal{id,kind:"human",name,role?} 具名人类；at/confirmed_by/reason/method(single|batch)/batch_id/subject_digest；
//!   confirmation_digest=sha256(canonical(record 去掉 id/confirmation_digest))，id=hc_<digest[:16]>。
//! - 拒绝：非 human、machine/model/ai/bot/... 身份、空 reason、无 digest、缺 confirm → 零写。
//! - 批量：必须显式列全 subjects 与 subject_digests（缺项/多项/仅计数/默认全选 → NF-HC-020/021 零写）；
//!   每项各自一条 nf-human-confirmation/1（method=batch、batch_id），每项绑定具名 human；同输入幂等。
//! - 恒真 gate：human-gate 对任意 subject 检查 AI-origin（显式 ai_origin、已知 AI kind、或 fail-closed 默认）→
//!   无匹配 subject digest 的人类确认 → decision=blocked；accepted=true / 旧 acceptance 不能绕过；非 AI（显式 ai_origin=false）免确认并给理由。
//!   human-gate-apply(action=export|deliver|mark-reviewed) 只有 gate=allow 才写回执；blocked → NF-HC-030 零写。
//! - 保留/可追：记录存 <root>/human-confirmations/<id>.json；只增不改不删；重复同内容 already=true；
//!   同 id 不同内容→NF-HC-051 拒覆盖；show/verify/list 可追到 principal id/name/role/at/reason；被改→NF-HC-040。
//! - 兼容：V6-53 已显式人确认的 task-result（status=confirmed + 独立 task-confirmations/<id>.json 复核通过）
//!   可作 legacy 人类确认参与 gate；V6-46 旧 candidate accepted=true 不含新凭证 → gate 仍 blocked（旧语义不改）。

use crate::canonical::{canonical_string_allow_float, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const CONF_SCHEMA: &str = "nf-human-confirmation";
pub const BATCH_SCHEMA: &str = "nf-human-confirmation-batch";
pub const OP_SCHEMA: &str = "nf-human-confirm-operation";
pub const LIST_SCHEMA: &str = "nf-human-confirmation-list";
pub const VERIFY_SCHEMA: &str = "nf-human-confirm-verify";
pub const GATE_SCHEMA: &str = "nf-human-gate";
pub const ACTION_SCHEMA: &str = "nf-human-gate-action";
pub const CONFS_DIR: &str = "human-confirmations";
pub const BATCHES_DIR: &str = "human-confirmation-batches";
pub const ACTIONS_DIR: &str = "human-gate-actions";
pub const TASK_RESULTS_DIR: &str = "task-results";
pub const TASK_CONFS_DIR: &str = "task-confirmations";
pub const ACTIONS: [&str; 3] = ["export", "deliver", "mark-reviewed"];

const MACHINE_IDENTITIES: [&str; 24] = [
    "machine", "model", "ai", "bot", "auto", "system", "ccos", "agent", "automation",
    "assistant", "provider", "local", "llm", "gpt", "claude", "deepseek", "script",
    "runner", "service", "robot", "daemon", "cli", "null", "none",
];

fn err(code: &str, message: impl Into<String>) -> CoreError { CoreError::new(code).with_message(message) }
fn err_at(code: &str, path: &str, message: impl Into<String>) -> CoreError { CoreError::new(code).with_message(message).at(path) }
fn sv<'a>(v: &'a Value, k: &str) -> &'a str { v.get(k).and_then(Value::as_str).unwrap_or("") }
fn dg(v: &Value) -> String { sha256_hex(canonical_string_allow_float(v).as_bytes()) }
fn dg_without(v: &Value, drop: &[&str]) -> String {
    let mut m = v.as_object().cloned().unwrap_or_default();
    for k in drop { m.remove(*k); }
    dg(&Value::Object(m))
}
fn is_hex64(s: &str) -> bool { s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) }
fn now_iso() -> String { crate::runtime_variables::now_iso() }
fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    let raw = req.get("root").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-HC-001", "$.root", "缺必填字段 root（NF Studio 数据根）"))?;
    Ok(PathBuf::from(raw))
}
fn read_json(path: &Path) -> Option<Value> { fs::read(path).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()) }
fn atomic_write_bytes(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) { return Err(err("NF-HC-001", format!("创建目录失败（{}）：{e}", dir.display()))); }
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-hc-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, bytes) { let _ = fs::remove_file(&tmp); return Err(err("NF-HC-001", format!("写临时文件失败：{e}"))); }
    if let Err(e) = fs::rename(&tmp, path) { let _ = fs::remove_file(&tmp); return Err(err("NF-HC-001", format!("落盘失败（{}）：{e}", path.display()))); }
    Ok(())
}
fn write_json(path: &Path, value: &Value) -> Result<(), CoreError> { atomic_write_bytes(path, canonical_string_allow_float(value).as_bytes()) }
fn self_check(name: &str, value: &Value) -> Result<(), CoreError> {
    if let Some(i) = validate(name, value).into_iter().next() {
        return Err(err("NF-HC-060", format!("{name} 回执/记录自检失败：{} @ {}", i.message, i.path)));
    }
    Ok(())
}

fn machine_like(s: &str) -> bool {
    let l = s.trim().to_ascii_lowercase();
    if l.is_empty() { return true; }
    let bare = l.rsplit([':', '/', ' ']).next().unwrap_or("");
    let head = l.split([':', '/', ' ']).next().unwrap_or("");
    MACHINE_IDENTITIES.contains(&l.as_str()) || MACHINE_IDENTITIES.contains(&bare) || MACHINE_IDENTITIES.contains(&head)
}

/// 校验并归一 human principal（只接受 kind=human + 具名 + 非机器身份）。
pub fn parse_principal(raw: &Value) -> Result<Value, CoreError> {
    let Some(o) = raw.as_object() else {
        return Err(err_at("NF-HC-002", "$.principal", "缺具名人类 principal 对象 {id,kind:\"human\",name,role?}；机器/模型/空白身份不能确认"));
    };
    let kind = sv(raw, "kind").trim();
    if kind != "human" {
        return Err(err_at("NF-HC-002", "$.principal.kind", format!("确认人 principal.kind 必须是 \"human\"（当前 {kind:?}）：机器/模型/agent 不能自确认")));
    }
    let id = sv(raw, "id").trim();
    if id.is_empty() || id.chars().count() > 120 {
        return Err(err_at("NF-HC-002", "$.principal.id", "确认人 principal.id 必填（1..120 字符）；不能是匿名/点击计数"));
    }
    if machine_like(id) {
        return Err(err_at("NF-HC-002", "$.principal.id", format!("确认人身份 {id:?} 是机器/模型/自动身份：人的确认必须由具名人类作出")));
    }
    let name = sv(raw, "name").trim();
    if name.is_empty() || name.chars().count() > 120 {
        return Err(err_at("NF-HC-002", "$.principal.name", "确认人 principal.name 必填（具名人类；1..120 字符）"));
    }
    if machine_like(name) {
        return Err(err_at("NF-HC-002", "$.principal.name", format!("确认人姓名 {name:?} 是机器/模型/自动身份：人的确认必须由具名人类作出")));
    }
    let mut p = Map::new();
    p.insert("id".into(), json!(id));
    p.insert("kind".into(), json!("human"));
    p.insert("name".into(), json!(name));
    if let Some(role) = o.get("role") {
        if !role.is_null() {
            let r = role.as_str().map(str::trim).unwrap_or("");
            if r.is_empty() || r.chars().count() > 80 { return Err(err_at("NF-HC-001", "$.principal.role", "principal.role 若给必须是 1..80 字符 string")); }
            p.insert("role".into(), json!(r));
        }
    }
    Ok(Value::Object(p))
}

fn valid_rel_path(p: &str) -> bool {
    !p.is_empty() && !p.starts_with('/') && !p.starts_with('\\') && !p.contains(':') && !p.split(['/', '\\']).any(|s| s == "..")
}

/// 校验并归一 subject{kind,id,digest,path?}。digest 必须 64hex（无 digest 拒）。
pub fn parse_subject(raw: &Value) -> Result<Value, CoreError> {
    let Some(_) = raw.as_object() else { return Err(err_at("NF-HC-004", "$.subject", "subject 必须是对象 {kind,id,digest,path?}")); };
    let kind = sv(raw, "kind").trim();
    if kind.is_empty() || kind.chars().count() > 48 || !kind.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.')) {
        return Err(err_at("NF-HC-004", "$.subject.kind", format!("subject.kind 必填且仅 [A-Za-z0-9._-]（1..48）；当前 {kind:?}")));
    }
    let id = sv(raw, "id").trim();
    if id.is_empty() || id.chars().count() > 200 { return Err(err_at("NF-HC-004", "$.subject.id", "subject.id 必填（1..200 字符）")); }
    let digest = sv(raw, "digest").trim().to_string();
    if digest.is_empty() { return Err(err_at("NF-HC-004", "$.subject.digest", "subject.digest 必填：确认必须绑定被确认内容的 sha256 digest（无 digest 不成立）")); }
    if !is_hex64(&digest) { return Err(err_at("NF-HC-004", "$.subject.digest", format!("subject.digest 必须是 64 位小写 hex sha256；当前 {digest:?}"))); }
    let mut s = Map::new();
    s.insert("kind".into(), json!(kind)); s.insert("id".into(), json!(id)); s.insert("digest".into(), json!(digest));
    if let Some(p) = raw.get("path") {
        if !p.is_null() {
            let ps = p.as_str().map(str::trim).unwrap_or("");
            if !valid_rel_path(ps) { return Err(err_at("NF-HC-004", "$.subject.path", format!("subject.path 必须是 root 相对路径（不给绝对路径/..）；当前 {ps:?}"))); }
            s.insert("path".into(), json!(ps));
        }
    }
    Ok(Value::Object(s))
}

fn subject_key(s: &Value) -> String { format!("{}:{}@{}", sv(s, "kind"), sv(s, "id"), sv(s, "digest")) }

fn build_record(subject: &Value, principal: &Value, at: &str, reason: &str, method: &str, batch_id: Option<&str>) -> Value {
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-human-confirmation/1"));
    m.insert("subject".into(), subject.clone());
    m.insert("principal".into(), principal.clone());
    m.insert("at".into(), json!(at));
    m.insert("confirmed_by".into(), json!(sv(principal, "id")));
    m.insert("reason".into(), json!(reason));
    m.insert("method".into(), json!(method));
    m.insert("batch_id".into(), match batch_id { Some(b) => json!(b), None => Value::Null });
    m.insert("subject_digest".into(), json!(sv(subject, "digest")));
    let d = dg_without(&Value::Object(m.clone()), &["id", "confirmation_digest"]);
    m.insert("id".into(), json!(format!("hc_{}", &d[..16])));
    m.insert("confirmation_digest".into(), json!(d));
    Value::Object(m)
}
fn recompute_confirmation(rec: &Value) -> String { dg_without(rec, &["id", "confirmation_digest"]) }
fn valid_conf_id(s: &str) -> bool { s.len() == 19 && s.starts_with("hc_") && s[3..].bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) }
fn valid_batch_id(s: &str) -> bool { s.len() == 20 && s.starts_with("hcb_") && s[4..].bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) }
fn valid_action_id(s: &str) -> bool { s.len() == 20 && s.starts_with("hga_") && s[4..].bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) }

fn validate_confirmation_shape(rec: &Value) -> Option<String> {
    if let Some(i) = validate(CONF_SCHEMA, rec).into_iter().next() { return Some(format!("不合 nf-human-confirmation/1：{} @ {}", i.message, i.path)); }
    if sv(rec, "kind") != "" { return Some("未知结构".into()); }
    if rec.get("principal").map(|p| parse_principal(p).is_err()).unwrap_or(true) { return Some("principal 不是合法具名人类".into()); }
    if sv(rec, "confirmed_by") != sv(rec.get("principal").unwrap_or(&Value::Null), "id") { return Some("confirmed_by 与 principal.id 不符".into()); }
    if sv(rec, "subject_digest") != sv(rec.get("subject").unwrap_or(&Value::Null), "digest") { return Some("subject_digest 与 subject.digest 不符".into()); }
    let d = recompute_confirmation(rec);
    if sv(rec, "confirmation_digest") != d { return Some(format!("confirmation_digest 复算不符（声明 {}，复算 {d}）：被改", sv(rec, "confirmation_digest"))); }
    if sv(rec, "id") != format!("hc_{}", &d[..16]) { return Some("id 与 confirmation_digest 不符（被改）".into()); }
    None
}

/// 读取全部确认记录：(有效记录+相对路径, 无效/tamper 条目)。
fn load_store(root: &Path) -> (Vec<(Value, String)>, Vec<Value>) {
    let mut valid = Vec::new(); let mut invalid = Vec::new();
    let dir = root.join(CONFS_DIR);
    let mut names: Vec<String> = fs::read_dir(&dir).ok().into_iter().flatten().flatten()
        .filter_map(|e| e.file_name().to_str().map(str::to_string)).filter(|n| n.ends_with(".json")).collect();
    names.sort();
    for name in names {
        let rel = format!("{CONFS_DIR}/{name}");
        let Some(rec) = read_json(&dir.join(&name)) else {
            invalid.push(json!({"path": rel, "code": "NF-HC-040", "message": "不是合法 JSON（损坏/被改）"})); continue;
        };
        let stem = name.trim_end_matches(".json");
        let mut bad: Option<String> = validate_confirmation_shape(&rec);
        if bad.is_none() && stem != sv(&rec, "id") { bad = Some(format!("文件名 {stem}.json 与记录 id {} 不符（被改名/被改）", sv(&rec, "id"))); }
        if let Some(msg) = bad { invalid.push(json!({"path": rel, "code": "NF-HC-040", "message": msg})); } else { valid.push((rec, rel)); }
    }
    (valid, invalid)
}

fn confirmation_summary(rec: &Value, rel: &str) -> Value {
    let p = rec.get("principal").cloned().unwrap_or(Value::Null);
    let s = rec.get("subject").cloned().unwrap_or(Value::Null);
    json!({
        "id": sv(rec, "id"), "confirmation_digest": sv(rec, "confirmation_digest"), "path": rel,
        "subject": s, "principal": p, "at": sv(rec, "at"), "reason": sv(rec, "reason"),
        "method": sv(rec, "method"), "batch_id": rec.get("batch_id").cloned().unwrap_or(Value::Null),
    })
}

fn op_receipt(action: &str, already: bool, changed: bool, receipts: Vec<Value>, principal: &Value, at: &str, reason: &str, method: &str, batch_id: Option<&str>, batch_path: Option<&str>, batch_digest: Option<&str>) -> Value {
    let subjects: Vec<Value> = receipts.iter().filter_map(|r| r.get("subject").cloned()).collect();
    let subject_digests: Vec<Value> = subjects.iter().map(|s| json!(sv(s, "digest"))).collect();
    let confirmation_ids: Vec<Value> = receipts.iter().map(|r| json!(sv(r, "id"))).collect();
    let confirmation_paths: Vec<Value> = receipts.iter().map(|r| json!(sv(r, "path"))).collect();
    let count = receipts.len();
    let mut out = json!({
        "schema": "nf-human-confirm-operation/1", "action": action, "ok": true,
        "already": already, "changed": changed, "confirm": true,
        "at": at, "principal": principal, "reason": reason, "method": method,
        "subject": if count == 1 { subjects[0].clone() } else { Value::Null },
        "subjects": subjects, "subject_digests": subject_digests,
        "confirmation_ids": confirmation_ids, "confirmation_paths": confirmation_paths,
        "batch_id": match batch_id { Some(b) => json!(b), None => Value::Null },
        "batch_path": match batch_path { Some(b) => json!(b), None => Value::Null },
        "batch_digest": match batch_digest { Some(b) => json!(b), None => Value::Null },
        "count": count, "receipt_digest": "",
    });
    let d = dg_without(&out, &["receipt_digest"]);
    if let Some(o) = out.as_object_mut() { o.insert("receipt_digest".into(), json!(d)); }
    out
}

fn require_confirm_reason(req: &Value) -> Result<String, CoreError> {
    let confirm = req.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm { return Err(err_at("NF-HC-003", "$.confirm", "缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写")); }
    let reason = req.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() { return Err(err_at("NF-HC-003", "$.reason", "reason 为空：确认必须写明理由（空 reason 不算确认）；零写")); }
    if reason.chars().count() > 1000 { return Err(err_at("NF-HC-003", "$.reason", "reason 超过 1000 字符；零写")); }
    Ok(reason)
}

fn opt_at(req: &Value) -> Result<String, CoreError> {
    match req.get("at") {
        None | Some(Value::Null) => Ok(now_iso()),
        Some(Value::String(s)) if !s.trim().is_empty() && s.trim().chars().count() <= 64 => Ok(s.trim().to_string()),
        Some(_) => Err(err_at("NF-HC-001", "$.at", "at 若给必须是非空 string（≤64 字符）")),
    }
}

// ============================================================ write: human-confirm (single)

pub fn human_confirm_op(req: &Value) -> OpOutcome {
    if !req.is_object() { return Err(err("NF-HC-001", "human-confirm 请求必须是 JSON object")); }
    let root = req_root(req)?;
    let reason = require_confirm_reason(req)?;
    let subject = parse_subject(req.get("subject").unwrap_or(&Value::Null))?;
    let principal = parse_principal(req.get("principal").unwrap_or(&Value::Null))?;
    let at = opt_at(req)?;
    if let Some(b) = req.get("batch_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()) {
        return Err(err_at("NF-HC-001", "$.batch_id", format!("single confirm 不接受 batch_id={b:?}；批量用 human-confirm-batch")));
    }
    if let Some(m) = req.get("method").and_then(Value::as_str) { if m != "single" { return Err(err_at("NF-HC-001", "$.method", "human-confirm 只写 method=single；批量用 human-confirm-batch（method=batch）")); } }
    let rec = build_record(&subject, &principal, &at, &reason, "single", None);
    self_check(CONF_SCHEMA, &rec)?;
    let id = sv(&rec, "id").to_string();
    let rel = format!("{CONFS_DIR}/{id}.json");
    let path = root.join(CONFS_DIR).join(format!("{id}.json"));
    let mut already = false;
    if path.exists() {
        let Some(old) = read_json(&path) else { return Err(err_at("NF-HC-040", "$.root", format!("{rel} 已存在但不是合法 JSON（损坏/被改）；拒绝覆盖"))); };
        if validate_confirmation_shape(&old).is_some() || dg(&old) != dg(&rec) {
            return Err(err_at("NF-HC-051", "$.subject", format!("{rel} 已存在但内容不同或已被改：确认记录只增不改不覆盖（拒绝写入）")));
        }
        already = true;
    } else {
        write_json(&path, &rec)?;
    }
    let receipt_entry = { let mut m = rec.as_object().cloned().unwrap_or_default(); m.insert("path".into(), json!(rel)); Value::Object(m) };
    let out = op_receipt("confirm", already, !already, vec![receipt_entry], &principal, &at, &reason, "single", None, None, None);
    self_check(OP_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ write: human-confirm-batch

pub fn human_confirm_batch_op(req: &Value) -> OpOutcome {
    let Some(ro) = req.as_object() else { return Err(err("NF-HC-001", "human-confirm-batch 请求必须是 JSON object")); };
    let root = req_root(req)?;
    for banned in ["count", "confirmed_count", "selected_count", "click_count", "confirm_all", "select_all", "default_all", "approve_all", "auto_confirm", "one_click"] {
        if ro.contains_key(banned) {
            return Err(err_at("NF-HC-021", &format!("$.{banned}"), format!("批量确认禁止仅计数/一次点击/默认全选（{banned}）：必须显式列全每个 subject 及其 digest；零写")));
        }
    }
    let reason = require_confirm_reason(req)?;
    let principal = parse_principal(req.get("principal").unwrap_or(&Value::Null))?;
    let Some(arr) = req.get("subjects").and_then(Value::as_array) else {
        return Err(err_at("NF-HC-020", "$.subjects", "批量确认必须显式给 subjects 数组（每项 {kind,id,digest,path?}）；缺项/仅计数/一键全选不受理；零写"));
    };
    if arr.is_empty() { return Err(err_at("NF-HC-020", "$.subjects", "subjects 为空：没有可确认项（空批量不算确认）；零写")); }
    let mut subjects: Vec<Value> = Vec::new();
    let mut seen = std::collections::BTreeSet::new();
    for (i, raw) in arr.iter().enumerate() {
        let s = parse_subject(raw).map_err(|e| e.at(&format!("$.subjects[{i}].digest")))?;
        if !seen.insert(subject_key(&s)) { return Err(err_at("NF-HC-020", &format!("$.subjects[{i}]"), format!("subjects 重复项 {}（批量必须每项唯一）", subject_key(&s)))); }
        subjects.push(s);
    }
    subjects.sort_by(|a, b| subject_key(a).cmp(&subject_key(b)));
    let expected: Vec<String> = subjects.iter().map(|s| sv(s, "digest").to_string()).collect();
    let Some(given_arr) = req.get("subject_digests").and_then(Value::as_array) else {
        return Err(err_at("NF-HC-020", "$.subject_digests", "批量确认必须显式给 subject_digests 列表（逐项列出全部 digest；缺省/空/仅计数拒绝）；零写"));
    };
    let mut given: Vec<String> = Vec::new();
    for (i, g) in given_arr.iter().enumerate() {
        let gs = g.as_str().map(str::trim).unwrap_or("");
        if !is_hex64(gs) { return Err(err_at("NF-HC-020", &format!("$.subject_digests[{i}]"), format!("subject_digests[{i}] 不是 64 位小写 hex sha256：{gs:?}"))); }
        if given.contains(&gs.to_string()) { return Err(err_at("NF-HC-020", &format!("$.subject_digests[{i}]"), "subject_digests 有重复 digest（逐项显式确认必须一一对应）")); }
        given.push(gs.to_string());
    }
    let missing: Vec<String> = expected.iter().filter(|d| !given.contains(d)).cloned().collect();
    let extra: Vec<String> = given.iter().filter(|d| !expected.contains(d)).cloned().collect();
    if !missing.is_empty() || !extra.is_empty() {
        return Err(err_at("NF-HC-020", "$.subject_digests", format!("批量确认缺项/多项（missing={missing:?} extra={extra:?}）：必须逐项列全且与 subjects 的 digest 一一对应；缺一项整批拒绝、零写")));
    }
    let at = opt_at(req)?;
    let batch_doc_for_id = {
        let mut m = Map::new();
        m.insert("schema".into(), json!("nf-human-confirmation-batch/1"));
        m.insert("at".into(), json!(at));
        m.insert("principal".into(), principal.clone());
        m.insert("reason".into(), json!(reason));
        m.insert("subject_digests".into(), json!(expected));
        m.insert("subjects".into(), Value::Array(subjects.clone()));
        Value::Object(m)
    };
    let bd = dg(&batch_doc_for_id);
    let batch_id = format!("hcb_{}", &bd[..16]);
    let build_recs = |bid: &str| -> Vec<Value> {
        subjects.iter().map(|s| {
            let r = build_record(s, &principal, &at, &reason, "batch", Some(bid));
            let id = sv(&r, "id").to_string();
            let rel = format!("{CONFS_DIR}/{id}.json");
            let mut m = r.as_object().cloned().unwrap_or_default();
            m.insert("path".into(), json!(rel));
            Value::Object(m)
        }).collect()
    };
    let recs = build_recs(&batch_id);
    let confirmation_ids: Vec<Value> = recs.iter().map(|r| json!(sv(r, "id"))).collect();
    let mut batch = batch_doc_for_id.clone();
    if let Some(m) = batch.as_object_mut() {
        m.insert("batch_id".into(), json!(batch_id));
        m.insert("confirmation_ids".into(), Value::Array(confirmation_ids));
        m.insert("batch_digest".into(), json!(bd));
    }
    self_check(BATCH_SCHEMA, &batch)?;
    let batch_rel = format!("{BATCHES_DIR}/{batch_id}.json");
    let batch_path = root.join(BATCHES_DIR).join(format!("{batch_id}.json"));
    let mut already = false; let mut changed = false;
    for (i, entry) in recs.iter().enumerate() {
        let id = sv(entry, "id").to_string();
        let mut rec = entry.clone();
        if let Some(m) = rec.as_object_mut() { m.remove("path"); }
        self_check(CONF_SCHEMA, &rec)?;
        let path = root.join(CONFS_DIR).join(format!("{id}.json"));
        if path.exists() {
            let Some(old) = read_json(&path) else { return Err(err_at("NF-HC-040", "$.root", format!("{CONFS_DIR}/{id}.json 已存在但不是合法 JSON；拒绝覆盖"))); };
            if validate_confirmation_shape(&old).is_some() || dg(&old) != dg(&rec) {
                return Err(err_at("NF-HC-051", "$.subjects", format!("{CONFS_DIR}/{id}.json 已存在但内容不同或已被改：确认只增不改不覆盖（第 {i} 项）")));
            }
        } else {
            write_json(&path, &rec)?; changed = true;
        }
    }
    if batch_path.exists() {
        let Some(old) = read_json(&batch_path) else { return Err(err_at("NF-HC-041", "$.root", format!("{batch_rel} 已存在但不是合法 JSON；拒绝覆盖"))); };
        let old_ok = validate(BATCH_SCHEMA, &old).is_empty() && sv(&old, "batch_digest") == bd && dg_without(&old, &["batch_id", "confirmation_ids", "batch_digest"]) == bd;
        if !old_ok || dg(&old) != dg(&batch) { return Err(err_at("NF-HC-041", "$.root", format!("{batch_rel} 已存在但内容不同或已被改：拒绝覆盖"))); }
        already = !changed;
    } else { write_json(&batch_path, &batch)?; changed = true; already = false; }
    let out = op_receipt("batch", already, changed, recs, &principal, &at, &reason, "batch", Some(&batch_id), Some(&batch_rel), Some(&bd));
    self_check(OP_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ read: show / verify / list

pub fn human_confirm_show_op(req: &Value) -> OpOutcome {
    if !req.is_object() { return Err(err("NF-HC-001", "human-confirm-show 请求必须是 JSON object")); }
    let root = req_root(req)?;
    let id = req.get("confirmation_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-HC-001", "$.confirmation_id", "缺必填字段 confirmation_id（hc_<16hex>）"))?;
    if !valid_conf_id(id) { return Err(err_at("NF-HC-001", "$.confirmation_id", format!("confirmation_id 非法：{id:?}（应为 hc_<16 位小写 hex>）"))); }
    let rel = format!("{CONFS_DIR}/{id}.json");
    let path = root.join(CONFS_DIR).join(format!("{id}.json"));
    if !path.is_file() { return Err(err_at("NF-HC-005", "$.confirmation_id", format!("确认记录 {rel} 不存在"))); }
    let Some(rec) = read_json(&path) else { return Err(err_at("NF-HC-040", "$.confirmation_id", format!("{rel} 不是合法 JSON（损坏/被改）"))); };
    if let Some(msg) = validate_confirmation_shape(&rec) { return Err(err_at("NF-HC-040", &format!("$.{id}"), format!("{rel} 复核失败：{msg}"))); }
    if sv(&rec, "id") != id { return Err(err_at("NF-HC-040", "$.confirmation_id", format!("{rel} 文件名与记录 id {} 不符（被改）", sv(&rec, "id")))); }
    Ok((0, rec))
}

pub fn human_confirm_verify_op(req: &Value) -> OpOutcome {
    if !req.is_object() { return Err(err("NF-HC-001", "human-confirm-verify 请求必须是 JSON object")); }
    let root = req_root(req)?;
    let id = req.get("confirmation_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-HC-001", "$.confirmation_id", "缺必填字段 confirmation_id（hc_<16hex>）；批量复核用 human-confirm list"))?;
    let rel = format!("{CONFS_DIR}/{id}.json");
    let path = root.join(CONFS_DIR).join(format!("{id}.json"));
    let mut issues: Vec<Value> = Vec::new();
    let mut rec = Value::Null;
    if !path.is_file() {
        issues.push(json!({"code": "NF-HC-005", "path": rel, "message": "确认记录不存在"}));
    } else if let Some(r) = read_json(&path) {
        rec = r;
        if let Some(msg) = validate_confirmation_shape(&rec) { issues.push(json!({"code": "NF-HC-040", "path": rel, "message": msg})); }
        if sv(&rec, "id") != id { issues.push(json!({"code": "NF-HC-040", "path": rel, "message": format!("文件名 {id}.json 与记录 id {} 不符（被改名/被改）", sv(&rec, "id"))})); }
    } else {
        issues.push(json!({"code": "NF-HC-040", "path": rel, "message": "不是合法 JSON（损坏/被改）"}));
    }
    let recomputed = if rec.is_object() { recompute_confirmation(&rec) } else { String::new() };
    let ok = issues.is_empty();
    let mut out = json!({
        "schema": "nf-human-confirm-verify/1", "ok": ok, "confirmation_id": id,
        "confirmation_digest": if rec.is_object() { json!(sv(&rec, "confirmation_digest")) } else { Value::Null },
        "recomputed_digest": if recomputed.is_empty() { Value::Null } else { json!(recomputed) },
        "subject": if rec.is_object() { rec.get("subject").cloned().unwrap_or(Value::Null) } else { Value::Null },
        "principal": if rec.is_object() { rec.get("principal").cloned().unwrap_or(Value::Null) } else { Value::Null },
        "at": if rec.is_object() { json!(sv(&rec, "at")) } else { Value::Null },
        "reason": if rec.is_object() { json!(sv(&rec, "reason")) } else { Value::Null },
        "method": if rec.is_object() { json!(sv(&rec, "method")) } else { Value::Null },
        "batch_id": if rec.is_object() { rec.get("batch_id").cloned().unwrap_or(Value::Null) } else { Value::Null },
        "confirmation_path": rel, "issues": issues, "verify_digest": "",
    });
    let d = dg_without(&out, &["verify_digest"]);
    if let Some(o) = out.as_object_mut() { o.insert("verify_digest".into(), json!(d)); }
    self_check(VERIFY_SCHEMA, &out)?;
    Ok((0, out))
}

pub fn human_confirm_list_op(req: &Value) -> OpOutcome {
    if !req.is_object() { return Err(err("NF-HC-001", "human-confirm-list 请求必须是 JSON object")); }
    let root = req_root(req)?;
    let f_subject_id = req.get("subject_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
    let f_subject_kind = req.get("subject_kind").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
    let f_digest = req.get("subject_digest").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
    let f_principal = req.get("principal_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
    let f_batch = req.get("batch_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
    let f_method = req.get("method").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
    let (valid, mut invalid) = load_store(&root);
    let mut confs: Vec<Value> = Vec::new();
    for (rec, rel) in &valid {
        let s = rec.get("subject").cloned().unwrap_or(Value::Null);
        let p = rec.get("principal").cloned().unwrap_or(Value::Null);
        if let Some(x) = f_subject_id { if sv(&s, "id") != x { continue; } }
        if let Some(x) = f_subject_kind { if sv(&s, "kind") != x { continue; } }
        if let Some(x) = f_digest { if sv(&s, "digest") != x { continue; } }
        if let Some(x) = f_principal { if sv(&p, "id") != x { continue; } }
        if let Some(x) = f_batch { if sv(rec, "batch_id") != x { continue; } }
        if let Some(x) = f_method { if sv(rec, "method") != x { continue; } }
        confs.push(confirmation_summary(rec, rel));
    }
    let mut batches: Vec<Value> = Vec::new();
    let bdir = root.join(BATCHES_DIR);
    let mut bnames: Vec<String> = fs::read_dir(&bdir).ok().into_iter().flatten().flatten().filter_map(|e| e.file_name().to_str().map(str::to_string)).filter(|n| n.ends_with(".json")).collect();
    bnames.sort();
    for name in bnames {
        let rel = format!("{BATCHES_DIR}/{name}");
        let Some(b) = read_json(&bdir.join(&name)) else { invalid.push(json!({"path": rel, "code": "NF-HC-041", "message": "不是合法 JSON（损坏/被改）"})); continue; };
        let stem = name.trim_end_matches(".json");
        let bd = dg_without(&b, &["batch_id", "confirmation_ids", "batch_digest"]);
        let ok = validate(BATCH_SCHEMA, &b).is_empty() && sv(&b, "batch_digest") == bd && sv(&b, "batch_id") == format!("hcb_{}", &bd[..16]) && stem == sv(&b, "batch_id");
        if !ok { invalid.push(json!({"path": rel, "code": "NF-HC-041", "message": "批次记录不合 schema 或 batch_digest/batch_id 复算不符（被改）"})); continue; }
        if let Some(x) = f_batch { if sv(&b, "batch_id") != x { continue; } }
        batches.push(json!({"batch_id": sv(&b, "batch_id"), "batch_digest": sv(&b, "batch_digest"), "at": sv(&b, "at"), "principal": b.get("principal").cloned().unwrap_or(Value::Null), "reason": sv(&b, "reason"), "subject_digests": b.get("subject_digests").cloned().unwrap_or(Value::Null), "confirmation_ids": b.get("confirmation_ids").cloned().unwrap_or(Value::Null), "path": rel}));
    }
    let invalid_count = invalid.len();
    let count = confs.len();
    let mut out = json!({
        "schema": "nf-human-confirmation-list/1", "root": root.to_string_lossy(),
        "filter": {"subject_id": f_subject_id, "subject_kind": f_subject_kind, "subject_digest": f_digest, "principal_id": f_principal, "batch_id": f_batch, "method": f_method},
        "ok": invalid_count == 0, "count": count, "confirmations": confs, "batches": batches,
        "invalid": invalid, "invalid_count": invalid_count, "list_digest": "",
    });
    let d = dg_without(&out, &["list_digest"]);
    if let Some(o) = out.as_object_mut() { o.insert("list_digest".into(), json!(d)); }
    self_check(LIST_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ gate

fn legacy_task_confirmation(root: &Path, subject: &Value) -> Option<Value> {
    if sv(subject, "kind") != "task-result" { return None; }
    let id = sv(subject, "id");
    let rec = read_json(&root.join(TASK_RESULTS_DIR).join(format!("{id}.json")))?;
    if sv(&rec, "status") != "confirmed" { return None; }
    let hc = rec.get("human_confirm")?;
    let by = sv(hc, "confirmed_by").trim();
    if by.is_empty() || machine_like(by) { return None; }
    let conf = read_json(&root.join(TASK_CONFS_DIR).join(format!("{id}.json")))?;
    let recomputed = dg_without(&conf, &["confirm_digest"]);
    if sv(&conf, "confirm_digest") != recomputed { return None; }
    if sv(&conf, "result_digest") != sv(subject, "digest") || sv(&conf, "result_digest") != sv(&rec, "result_digest") { return None; }
    if sv(&conf, "confirmed_by") != by || sv(&conf, "reason") != sv(hc, "reason") || sv(&conf, "at") != sv(hc, "at") { return None; }
    Some(json!({"confirmation_id": format!("legacy-task-confirmation:{id}"), "principal": {"id": by, "kind": "human", "name": by}, "at": sv(hc, "at"), "reason": sv(hc, "reason"), "method": "legacy-task-package-confirm", "confirmation_digest": sv(&conf, "confirm_digest"), "path": format!("{TASK_CONFS_DIR}/{id}.json")}))
}

fn gate_subject(root: &Path, action: &str, raw: &Value, store: &[(Value, String)], invalid: &[Value]) -> Result<Value, CoreError> {
    let Some(o) = raw.as_object() else { return Err(err_at("NF-HC-004", "$.subjects", "subject 必须是对象 {kind,id,digest?,path?,ai_origin?}")); };
    let kind = sv(raw, "kind").trim();
    if kind.is_empty() || kind.chars().count() > 48 || !kind.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.')) {
        return Err(err_at("NF-HC-004", "$.subject.kind", format!("subject.kind 必填且仅 [A-Za-z0-9._-]（1..48）；当前 {kind:?}")));
    }
    let id = sv(raw, "id").trim();
    if id.is_empty() || id.chars().count() > 200 { return Err(err_at("NF-HC-004", "$.subject.id", "subject.id 必填（1..200 字符）")); }
    let mut digest = sv(raw, "digest").trim().to_string();
    let mut path_opt: Option<String> = o.get("path").filter(|v| !v.is_null()).and_then(Value::as_str).map(str::trim).map(str::to_string);
    if digest.is_empty() {
        if kind == "task-result" {
            if let Some(rec) = read_json(&root.join(TASK_RESULTS_DIR).join(format!("{id}.json"))) { digest = sv(&rec, "result_digest").to_string(); }
        } else if let Some(p) = &path_opt {
            if let Ok(bytes) = fs::read(root.join(p)) { digest = sha256_hex(&bytes); }
        }
    }
    if digest.is_empty() { return Err(err_at("NF-HC-004", "$.subjects[].digest", format!("subject {kind}:{id} 缺 digest 且无法从已存记录/文件推导：确认必须绑定内容 sha256"))); }
    if !is_hex64(&digest) { return Err(err_at("NF-HC-004", "$.subjects[].digest", format!("subject digest 必须是 64 位小写 hex sha256；当前 {digest:?}"))); }
    let ai_flag = match o.get("ai_origin") { Some(Value::Bool(b)) => Some(*b), None | Some(Value::Null) => None, Some(_) => return Err(err_at("NF-HC-001", "$.subjects[].ai_origin", "ai_origin 若给必须是 boolean")) };
    let known_ai = matches!(kind, "candidate" | "task-result" | "local-run" | "ai-action" | "ai-output" | "ai-proposal");
    let (ai_origin, origin_reason) = match ai_flag {
        Some(true) => (true, "explicit_ai_origin"),
        Some(false) => (false, "explicit_non_ai"),
        None if known_ai => (true, "known_ai_kind"),
        None => (true, "origin_unknown_fail_closed"),
    };
    let subject = {
        let mut m = Map::new(); m.insert("kind".into(), json!(kind)); m.insert("id".into(), json!(id)); m.insert("digest".into(), json!(digest));
        if let Some(p) = path_opt.take() { if valid_rel_path(&p) { m.insert("path".into(), json!(p)); } }
        Value::Object(m)
    };
    // 扫描匹配的确认：subject kind+id+digest 必须全等（只匹配 digest 不够：防张冠李戴）。
    let mut matches: Vec<Value> = Vec::new();
    for (rec, rel) in store {
        let s = rec.get("subject").cloned().unwrap_or(Value::Null);
        if sv(&s, "kind") == kind && sv(&s, "id") == id && sv(&s, "digest") == digest {
            matches.push(confirmation_summary(rec, rel));
        }
    }
    let legacy = legacy_task_confirmation(root, &subject);
    let legacy_missing = kind == "task-result" && legacy.is_none() && read_json(&root.join(TASK_RESULTS_DIR).join(format!("{id}.json"))).map(|r| sv(&r, "status") == "confirmed").unwrap_or(false);
    let invalid_here = !invalid.is_empty();
    let (state, reason) = if !ai_origin {
        ("non_ai", "non_ai_no_confirmation_required")
    } else if invalid_here {
        ("invalid_confirmation", "confirmation_store_tampered")
    } else if !matches.is_empty() || legacy.is_some() {
        ("confirmed", "human_confirmed")
    } else if legacy_missing {
        ("invalid_confirmation", "legacy_task_confirmation_invalid")
    } else {
        ("missing", "no_matching_human_confirmation")
    };
    let trace: Vec<Value> = matches.iter().map(|m| json!({"confirmation_id": sv(m, "id"), "principal": m.get("principal").cloned().unwrap_or(Value::Null), "at": sv(m, "at"), "reason": sv(m, "reason"), "method": sv(m, "method"), "batch_id": m.get("batch_id").cloned().unwrap_or(Value::Null), "confirmation_digest": sv(m, "confirmation_digest"), "path": sv(m, "path")})).collect();
    let _ = action;
    Ok(json!({
        "subject": subject, "ai_origin": ai_origin, "origin_reason": origin_reason, "required": ai_origin,
        "state": state, "reason": reason, "confirmations": trace,
        "confirmation_id": trace.first().and_then(|t| t.get("confirmation_id")).cloned().unwrap_or(Value::Null),
        "legacy": legacy,
    }))
}

fn gate_eval(root: &Path, action: &str, req: &Value) -> Result<Value, CoreError> {
    let raw_subjects: Vec<Value> = if let Some(arr) = req.get("subjects").and_then(Value::as_array) { arr.clone() }
        else if let Some(s) = req.get("subject") { vec![s.clone()] }
        else { return Err(err_at("NF-HC-004", "$.subject", "缺 subject 或 subjects（要检查的 AI-origin 内容）")); };
    if raw_subjects.is_empty() { return Err(err_at("NF-HC-004", "$.subjects", "subjects 为空：没有可检查的 subject")); }
    let (store, invalid) = load_store(root);
    let mut subjects: Vec<Value> = Vec::new();
    let mut missing: Vec<Value> = Vec::new();
    let mut reasons: Vec<String> = Vec::new();
    let mut n_ai = 0usize; let mut n_conf = 0usize; let mut n_missing = 0usize; let mut n_nonai = 0usize; let mut n_invalid = 0usize;
    for raw in &raw_subjects {
        let gs = gate_subject(root, action, raw, &store, &invalid)?;
        if gs["ai_origin"].as_bool().unwrap_or(true) { n_ai += 1; }
        match sv(&gs, "state") {
            "confirmed" => n_conf += 1,
            "non_ai" => n_nonai += 1,
            "invalid_confirmation" => { n_invalid += 1; missing.push(json!({"subject": gs["subject"].clone(), "reason": sv(&gs, "reason")})); if !reasons.contains(&sv(&gs, "reason").to_string()) { reasons.push(sv(&gs, "reason").to_string()); } },
            _ => { n_missing += 1; missing.push(json!({"subject": gs["subject"].clone(), "reason": sv(&gs, "reason")})); if !reasons.contains(&sv(&gs, "reason").to_string()) { reasons.push(sv(&gs, "reason").to_string()); } },
        }
        subjects.push(gs);
    }
    if !invalid.is_empty() && !reasons.contains(&"confirmation_store_tampered".to_string()) { reasons.push("confirmation_store_tampered".into()); }
    let blocked = n_missing > 0 || n_invalid > 0 || !invalid.is_empty();
    let decision = if blocked { "blocked" } else { "allow" };
    let mut out = json!({
        "schema": "nf-human-gate/1", "action": action, "root": root.to_string_lossy(),
        "decision": decision, "allowed": !blocked, "blocked": blocked,
        "subjects": subjects, "missing": missing, "reasons": reasons,
        "summary": {"total": raw_subjects.len(), "ai_origin": n_ai, "confirmed": n_conf, "missing": n_missing, "non_ai": n_nonai, "invalid": n_invalid, "tampered_records": invalid.len()},
        "invalid_records": invalid, "gate_digest": "",
    });
    let d = dg_without(&out, &["gate_digest"]);
    if let Some(o) = out.as_object_mut() { o.insert("gate_digest".into(), json!(d)); }
    self_check(GATE_SCHEMA, &out)?;
    Ok(out)
}

pub fn human_gate_op(req: &Value) -> OpOutcome {
    if !req.is_object() { return Err(err("NF-HC-001", "human-gate 请求必须是 JSON object")); }
    let root = req_root(req)?;
    let action = req.get("action").and_then(Value::as_str).map(str::trim).unwrap_or("");
    if !ACTIONS.contains(&action) { return Err(err_at("NF-HC-001", "$.action", format!("action 必须是 export|deliver|mark-reviewed；当前 {action:?}"))); }
    Ok((0, gate_eval(&root, action, req)?))
}

pub fn human_gate_apply_op(req: &Value) -> OpOutcome {
    if !req.is_object() { return Err(err("NF-HC-001", "human-gate-apply 请求必须是 JSON object")); }
    let root = req_root(req)?;
    let action = req.get("action").and_then(Value::as_str).map(str::trim).unwrap_or("");
    if !ACTIONS.contains(&action) { return Err(err_at("NF-HC-001", "$.action", format!("action 必须是 export|deliver|mark-reviewed；当前 {action:?}"))); }
    let reason = require_confirm_reason(req)?;
    let gate = gate_eval(&root, action, req)?;
    if gate["blocked"].as_bool().unwrap_or(true) {
        let miss: Vec<String> = gate.get("missing").and_then(Value::as_array).map(|a| a.iter().map(|m| { let s = m.get("subject").cloned().unwrap_or(Value::Null); format!("{}:{}@{}", sv(&s, "kind"), sv(&s, "id"), sv(&s, "digest")) }).collect()).unwrap_or_default();
        let rs = gate.get("reasons").and_then(Value::as_array).map(|a| a.iter().filter_map(Value::as_str).collect::<Vec<_>>().join(",")).unwrap_or_default();
        return Err(err_at("NF-HC-030", "$.subjects", format!("human gate 拒绝 {action}：这些 AI-origin 内容没有匹配 subject digest 的具名人类确认（missing=[{}] reasons=[{rs}]）；零写。accepted=true 不能绕过", miss.join(", "))).with_fix("由具名人类显式执行 nf human-confirm（逐项绑定 kind/id/digest + principal + reason + --confirm），或 nf human-confirm-batch 显式列全每个 subject digest；再重试").with_exit(3));
    }
    let at = opt_at(req)?;
    let by = req.get("by").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).unwrap_or("local").to_string();
    let subjects: Vec<Value> = gate.get("subjects").and_then(Value::as_array).map(|a| a.iter().map(|s| s.get("subject").cloned().unwrap_or(Value::Null)).collect()).unwrap_or_default();
    let confs: Vec<Value> = gate.get("subjects").and_then(Value::as_array).map(|a| a.iter().map(|s| json!({
        "subject": s.get("subject").cloned().unwrap_or(Value::Null),
        "confirmation_id": s.get("confirmation_id").cloned().unwrap_or(Value::Null),
        "confirmations": s.get("confirmations").cloned().unwrap_or(Value::Null),
        "legacy": s.get("legacy").cloned().unwrap_or(Value::Null),
        "non_ai": !s.get("ai_origin").and_then(Value::as_bool).unwrap_or(true),
    })).collect()).unwrap_or_default();
    let mut id_doc = Map::new();
    id_doc.insert("schema".into(), json!("nf-human-gate-action/1"));
    id_doc.insert("action".into(), json!(action));
    id_doc.insert("at".into(), json!(at));
    id_doc.insert("by".into(), json!(by));
    id_doc.insert("reason".into(), json!(reason));
    id_doc.insert("subjects".into(), Value::Array(subjects.clone()));
    id_doc.insert("confirmations".into(), Value::Array(confs.clone()));
    id_doc.insert("gate_digest".into(), json!(sv(&gate, "gate_digest")));
    let ad = dg(&Value::Object(id_doc.clone()));
    let id = format!("hga_{}", &ad[..16]);
    let rel = format!("{ACTIONS_DIR}/{id}.json");
    let path = root.join(ACTIONS_DIR).join(format!("{id}.json"));
    let mut rec = Value::Object(id_doc);
    if let Some(m) = rec.as_object_mut() {
        m.insert("id".into(), json!(id)); m.insert("already".into(), json!(false)); m.insert("action_digest".into(), json!(ad));
    }
    self_check(ACTION_SCHEMA, &rec)?;
    let mut already = false;
    if path.exists() {
        let Some(old) = read_json(&path) else { return Err(err_at("NF-HC-041", "$.root", format!("{rel} 已存在但不是合法 JSON；拒绝覆盖"))); };
        if validate(ACTION_SCHEMA, &old).is_empty() && sv(&old, "action_digest") == ad && dg_without(&old, &["id", "already", "action_digest"]) == ad { already = true; }
        else { return Err(err_at("NF-HC-041", "$.root", format!("{rel} 已存在但内容不同或已被改；拒绝覆盖"))); }
    } else { write_json(&path, &rec)?; }
    if let Some(m) = rec.as_object_mut() { m.insert("already".into(), json!(already)); }
    self_check(ACTION_SCHEMA, &rec)?;
    Ok((0, rec))
}

pub fn human_gate_apply_op_pub(req: &Value) -> OpOutcome { human_gate_apply_op(req) }
