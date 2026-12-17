//! V6-55 证据缺口提示（nf-evidence-gap-report/1 · nf-evidence-gap-link/1 · nf-evidence-gap-list/1 · nf-evidence-gap-operation/1）。
//!
//! - 审计：对 subject（candidate 的 output.text，或 submission 的 output.text，或内联 output/text）逐句审计：
//!   * 纯标题（# 开头）、分隔线、表格分隔行、围栏代码块内、链接引用定义行不当作可断言句（不误报）；
//!   * 按 。！？；!?; 与句末 . 断句；句内含数字 token（ASCII 数字）→ kind=number，否则 kind=assertion；
//!   * 句中引用标记语法 `[claim:<claim_id>]` 或 `[claim:<ledger_id>/<claim_id>]`；link 记录绑定也可作为来源；
//!   * 无任何引用（citation/link）→ state=needs_evidence、reason=no_source、gap；
//!   * 引用存在但解析失败 → state=invalid_evidence：ledger/claim 缺失或 claim 非 verified → reason=claim_missing；
//!     ledger 被改/ledger_sha256 不符、evidence 缺失/摘要不符、claim.evidence_sha256 不符 → reason=evidence_mismatch；
//!   * 全部引用经 既有 nf-claim-ledger/1（claim-ledgers/<id>.json，ledger_sha256 复算）+ claim-evidence/<sha256>.json
//!     实链校验（与 V6-26 point-unit 的 claim_ref 校验同一套口径/目录）有效 → state=supported；
//!   * 绝不自动把无源内容当事实：无源仅列 gap（needs_evidence），不进 supported。
//! - 报告：report_digest=sha256(canonical({schema,subject,assertions,gaps,summary}))；id=egr_<digest[:16]>；
//!   at/by 不进摘要（审计本身只读零写、确定性）；span.start/end 是文本中的 Unicode 字符偏移（0-based，[start,end)），line 1-based。
//! - 补源：evidence-gap-link（写 op：fs_write+edit+consent，confirm+reason）把 gap 显式绑定到真实 verified claim
//!   （需 ledger_sha256/evidence_sha256 实链有效，伪造/缺失/被改→拒绝零写），写 <root>/evidence-gap-links/<kind>-<id>-<digest16>.json；
//!   绑定后重新审计，ledger/evidence 变化会使旧 link 失效（invalid_evidence，不静默当 supported）。
//! - 接受门（candidate accept 最小接线）：batch.evidence_gap=true 或 output.text 含 [claim: 标记 → accept 前自动审计；
//!   有 gaps → item.status=needs_evidence、target 不变、不写 acceptance、report 落 <root>/evidence-gap-reports/<id>.json；
//!   全部 supported 后才可 accepted。旧候选（未声明 evidence_gap 且无标记）行为不变（如实记偏差）。

use crate::canonical::{canonical_bytes, canonical_string_allow_float, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const REPORT_SCHEMA: &str = "nf-evidence-gap-report";
pub const LINK_SCHEMA: &str = "nf-evidence-gap-link";
pub const LIST_SCHEMA: &str = "nf-evidence-gap-list";
pub const OPERATION_SCHEMA: &str = "nf-evidence-gap-operation";
pub const REPORTS_DIR: &str = "evidence-gap-reports";
pub const LINKS_DIR: &str = "evidence-gap-links";
pub const CLAIM_DIR: &str = "claim-ledgers";
pub const EVIDENCE_DIR: &str = "claim-evidence";
pub const TEXT_PATH: &str = "$.output.text";

const REPORT_DIGEST_FIELDS: [&str; 5] = ["schema", "subject", "assertions", "gaps", "summary"];
const LINK_DIGEST_FIELDS: [&str; 3] = ["schema", "subject", "links"];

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

fn dg_fields(v: &Value, fields: &[&str]) -> String {
    let mut m = serde_json::Map::new();
    for f in fields {
        m.insert((*f).to_string(), v.get(*f).cloned().unwrap_or(Value::Null));
    }
    dg(&Value::Object(m))
}

fn now_iso() -> String {
    crate::runtime_variables::now_iso()
}

fn is_hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

fn valid_report_id(s: &str) -> bool {
    s.len() == 20 && s.starts_with("egr_") && s[4..].bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

fn valid_link_id(s: &str) -> bool {
    s.len() == 20 && s.starts_with("egl_") && s[4..].bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

fn name_safe(s: &str) -> bool {
    !s.is_empty() && s.len() <= 80 && s.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-'))
}

fn self_check(name: &str, value: &Value) -> Result<(), CoreError> {
    if let Some(i) = validate(name, value).into_iter().next() {
        return Err(err("NF-EG-060", format!("{name} 回执/响应自检失败：{} @ {}", i.message, i.path)));
    }
    Ok(())
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    let raw = req.get("root").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-EG-001", "$.root", "缺必填字段 root（NF Studio 数据根）"))?;
    Ok(PathBuf::from(raw))
}

fn read_json(path: &Path) -> Option<Value> {
    fs::read(path).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok())
}

fn atomic_write_bytes(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err("NF-EG-011", format!("创建目录失败（{}）：{e}", dir.display())));
    }
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-eg-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-EG-011", format!("写临时文件失败：{e}")));
    }
    if let Err(e) = fs::rename(&tmp, path) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-EG-011", format!("落盘失败（{}）：{e}", path.display())));
    }
    Ok(())
}

fn write_json(path: &Path, value: &Value) -> Result<(), CoreError> {
    atomic_write_bytes(path, canonical_string_allow_float(value).as_bytes())
}

fn opt_str(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.clone())),
        Some(_) => Err(err_at("NF-EG-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

// ============================================================ claim ledger chain (same dirs as V6-26 point_unit)

fn list_ledger_ids(root: &Path) -> Vec<String> {
    let dir = root.join(CLAIM_DIR);
    let mut ids: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        for e in rd.flatten() {
            let p = e.path();
            if p.is_file() {
                if let Some(n) = p.file_name().and_then(|x| x.to_str()) {
                    if let Some(stem) = n.strip_suffix(".json") { ids.push(stem.to_string()); }
                }
            }
        }
    }
    ids.sort();
    ids
}

fn ledger_claim_ids(root: &Path, ledger_id: &str) -> Vec<String> {
    let p = root.join(CLAIM_DIR).join(format!("{ledger_id}.json"));
    let Some(v) = read_json(&p) else { return Vec::new(); };
    v.get("claims").and_then(Value::as_array).map(|a| a.iter().filter_map(|c| c.get("id").and_then(Value::as_str).map(str::to_string)).collect()).unwrap_or_default()
}

fn read_ledger_checked(root: &Path, ledger_id: &str) -> Result<(Value, String), String> {
    if !name_safe(ledger_id) {
        return Err(format!("ledger_id 非法：{ledger_id:?}"));
    }
    let rel = format!("{CLAIM_DIR}/{ledger_id}.json");
    let p = root.join(CLAIM_DIR).join(format!("{ledger_id}.json"));
    let bytes = fs::read(&p).map_err(|_| format!("claim ledger 不存在或不可读：{rel}"))?;
    let ledger: Value = serde_json::from_slice(&bytes).map_err(|_| format!("claim ledger 不是合法 JSON：{rel}"))?;
    if let Some(i) = validate("nf-claim-ledger", &ledger).first() {
        return Err(format!("claim ledger 结构非法（{rel}）：{}", i.message));
    }
    let mut calc = ledger.clone();
    if let Some(o) = calc.as_object_mut() { o.remove("ledger_sha256"); o.remove("signature"); }
    let computed = canonical_bytes(&calc).map(|b| sha256_hex(&b)).unwrap_or_default();
    if ledger.get("ledger_sha256").and_then(Value::as_str) != Some(computed.as_str()) {
        return Err(format!("claim ledger 被篡改：ledger_sha256 复算不符（{rel}）"));
    }
    if ledger.get("ledger_id").and_then(Value::as_str) != Some(ledger_id) {
        return Err(format!("ledger_id 不符：ledger 文件 {rel} 声明 {:?}", ledger.get("ledger_id")));
    }
    Ok((ledger, computed))
}

fn ref_obj(raw: &str, via: &str, ledger_id: &str, claim_id: &str) -> Value {
    json!({
        "raw": raw, "via": via, "ledger_id": ledger_id, "claim_id": claim_id,
        "ledger_path": if ledger_id.is_empty() { Value::Null } else { json!(format!("{CLAIM_DIR}/{ledger_id}.json")) },
        "ledger_sha256": Value::Null, "evidence_sha256": Value::Null, "source": Value::Null,
        "claim_status": Value::Null, "valid": false, "error": Value::Null, "reason": Value::Null,
    })
}

fn bad_ref(mut base: Value, reason: &str, message: String) -> Value {
    if let Some(o) = base.as_object_mut() {
        o.insert("valid".into(), json!(false));
        o.insert("error".into(), json!(message));
        o.insert("reason".into(), json!(reason));
    }
    base
}

fn resolve_claim(root: &Path, via: &str, raw: &str, want_ledger: Option<&str>, claim_id: &str) -> Value {
    let candidate_ledgers: Vec<String> = match want_ledger {
        Some(l) => vec![l.to_string()],
        None => list_ledger_ids(root),
    };
    let mut found: Vec<String> = Vec::new();
    for lid in &candidate_ledgers {
        if ledger_claim_ids(root, lid).iter().any(|c| c == claim_id) { found.push(lid.clone()); }
    }
    if found.is_empty() {
        let msg = match want_ledger {
            Some(l) => format!("claim {claim_id} 不存在于 ledger {l}（或 ledger 缺失/不可读）"),
            None => format!("claim {claim_id} 不存在于任何 claim-ledgers/*.json（未知引用；不会当作已证实）"),
        };
        return bad_ref(ref_obj(raw, via, want_ledger.unwrap_or(""), claim_id), "claim_missing", msg);
    }
    if found.len() > 1 {
        return bad_ref(ref_obj(raw, via, "", claim_id), "claim_missing", format!("claim id {claim_id} 在多个 ledger 中同名（歧义）；引用请写成 [claim:<ledger_id>/<claim_id>]"));
    }
    let lid = found[0].clone();
    let mut base = ref_obj(raw, via, &lid, claim_id);
    let (ledger, computed) = match read_ledger_checked(root, &lid) {
        Ok(v) => v,
        Err(e) => {
            let reason = if e.contains("篡改") || e.contains("ledger_sha256") { "evidence_mismatch" } else { "claim_missing" };
            return bad_ref(base, reason, e);
        }
    };
    let claims = ledger.get("claims").and_then(Value::as_array).cloned().unwrap_or_default();
    let Some(claim) = claims.iter().find(|c| c.get("id").and_then(Value::as_str) == Some(claim_id)) else {
        return bad_ref(base, "claim_missing", format!("claim {claim_id} 不存在于 ledger {lid}"));
    };
    let status = sv(claim, "status").to_string();
    let cev = sv(claim, "evidence_sha256").to_string();
    let source = sv(claim, "source").to_string();
    if let Some(o) = base.as_object_mut() {
        o.insert("ledger_sha256".into(), json!(computed));
        o.insert("evidence_sha256".into(), json!(cev));
        o.insert("source".into(), json!(source));
        o.insert("claim_status".into(), json!(status));
    }
    if status != "verified" {
        return bad_ref(base, "claim_missing", format!("claim {claim_id} 状态为 {status}（需 verified；未核验/驳回的 claim 不是有效依据）"));
    }
    match fs::read(root.join(EVIDENCE_DIR).join(format!("{cev}.json"))) {
        Ok(bytes) => {
            let actual = sha256_hex(&bytes);
            if actual != cev {
                return bad_ref(base, "evidence_mismatch", format!("evidence 文件摘要不符：{EVIDENCE_DIR}/{cev}.json 实际 {actual}（claim 只有声明不算依据）"));
            }
        }
        Err(_) => {
            return bad_ref(base, "evidence_mismatch", format!("evidence 文件缺失：{EVIDENCE_DIR}/{cev}.json（claim 只有声明不算依据）"));
        }
    }
    if let Some(o) = base.as_object_mut() {
        o.insert("valid".into(), json!(true));
        o.insert("error".into(), Value::Null);
        o.insert("reason".into(), Value::Null);
    }
    base
}

fn resolve_citation(root: &Path, raw: &str) -> Value {
    if let Some((ledger_id, claim_id)) = raw.split_once('/') {
        resolve_claim(root, "citation", raw, Some(ledger_id), claim_id)
    } else {
        resolve_claim(root, "citation", raw, None, raw)
    }
}

fn resolve_link(root: &Path, entry: &Value) -> Value {
    let lid = sv(entry, "ledger_id");
    let cid = sv(entry, "claim_id");
    let raw = format!("{lid}/{cid}");
    let mut r = resolve_claim(root, "link", &raw, Some(lid), cid);
    if r.get("valid").and_then(Value::as_bool) == Some(true) {
        let stored_l = sv(entry, "ledger_sha256");
        let stored_e = sv(entry, "evidence_sha256");
        if stored_l != sv(&r, "ledger_sha256") || stored_e != sv(&r, "evidence_sha256") {
            r = bad_ref(r, "evidence_mismatch", format!("link 登记的证据链摘要与当前不一致（ledger/evidence 已变化或 link 被改）：需重新 link 同一 claim"));
        }
    }
    r
}

// ============================================================ assertion extraction

fn strip_citations(s: &str) -> String {
    let mut out = String::new();
    let mut rest = s;
    while let Some(i) = rest.find("[claim:") {
        out.push_str(&rest[..i]);
        let after = &rest[i + 7..];
        if let Some(j) = after.find(']') {
            out.push_str(&" ".repeat(7 + j + 1));
            rest = &after[j + 1..];
        } else {
            out.push_str(&rest[i..]);
            rest = "";
            break;
        }
    }
    out.push_str(rest);
    out
}

fn parse_citations(s: &str) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    let mut rest = s;
    while let Some(i) = rest.find("[claim:") {
        let after = &rest[i + 7..];
        if let Some(j) = after.find(']') {
            let inner = after[..j].trim();
            if !inner.is_empty() && inner.chars().count() <= 128 && !inner.chars().any(|c| c.is_whitespace()) {
                if !out.iter().any(|x| x == inner) { out.push(inner.to_string()); }
            }
            rest = &after[j + 1..];
        } else {
            break;
        }
    }
    out
}

pub fn has_claim_markers(text: &str) -> bool {
    text.contains("[claim:")
}

fn is_skippable_line(trimmed: &str) -> bool {
    if trimmed.is_empty() { return true; }
    if trimmed.starts_with('#') { return true; }
    if trimmed.chars().count() >= 3 && trimmed.chars().all(|c| matches!(c, '-' | '*' | '_' | '=' | ' ')) { return true; }
    if trimmed.starts_with('|') && trimmed.chars().all(|c| matches!(c, '|' | '-' | ':' | ' ')) { return true; }
    if trimmed.starts_with('[') && trimmed.contains("]:") { return true; }
    false
}

fn leading_marker_end(chars: &[char], from: usize, line_end: usize) -> usize {
    let mut p = from;
    for _ in 0..6 {
        while p < line_end && chars[p].is_whitespace() { p += 1; }
        if p >= line_end { break; }
        let c = chars[p];
        if c == '>' { p += 1; continue; }
        if matches!(c, '-' | '*' | '+') && p + 1 < line_end && chars[p + 1].is_whitespace() { p += 2; continue; }
        if c.is_ascii_digit() {
            let mut q = p;
            while q < line_end && chars[q].is_ascii_digit() { q += 1; }
            if q < line_end && (chars[q] == '.' || chars[q] == ')') && q + 1 < line_end && chars[q + 1].is_whitespace() {
                p = q + 2; continue;
            }
        }
        break;
    }
    p
}

fn is_boundary(chars: &[char], j: usize, line_end: usize) -> bool {
    let c = chars[j];
    if matches!(c, '。' | '！' | '？' | '；' | '!' | '?' | ';') { return true; }
    if c == '.' {
        if j + 1 >= line_end { return true; }
        let n = chars[j + 1];
        if n.is_whitespace() { return true; }
        if matches!(n, '”' | '’' | '"' | '\'' | '）' | ')') { return true; }
    }
    false
}

fn fix_cmd(subj_selector: &str, gap_id: &str) -> String {
    format!("nf evidence-gap link --root <root> {subj_selector} --gap-id {gap_id} --claim-id <claim_id> --confirm --reason <reason>")
}

fn audit_cmd(subj_selector: &str) -> String {
    format!("nf evidence-gap audit --root <root> {subj_selector}")
}

struct Subject {
    kind: String,
    id: String,
    digest: String,
    record_path: String,
    text_path: String,
    target_path: Value,
    text: String,
    links: Vec<Value>,
    links_rel: String,
}

fn subject_json(subj: &Subject) -> Value {
    json!({
        "kind": subj.kind, "id": subj.id, "digest": subj.digest,
        "path": subj.record_path, "text_path": subj.text_path, "target_path": subj.target_path,
    })
}

fn resolve_subject(root: &Path, req: &Value) -> Result<Subject, CoreError> {
    let Some(ro) = req.as_object() else {
        return Err(err("NF-EG-001", "请求必须是 JSON object"));
    };
    let candidate_id = ro.get("candidate_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
    let submission_id = ro.get("submission_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
    let has_inline = ro.get("output").map(|v| !v.is_null()).unwrap_or(false) || ro.get("text").map(|v| !v.is_null()).unwrap_or(false);
    let given = [candidate_id.is_some(), submission_id.is_some(), has_inline].iter().filter(|x| **x).count();
    if given != 1 {
        return Err(err_at("NF-EG-001", "$.candidate_id", "需要 candidate_id / submission_id / output|text 三者之一（且只给一个）"));
    }
    let mut kind: String;
    let mut id: String;
    let mut digest: String;
    let mut record_path: String;
    let mut target_path: Value = Value::Null;
    let output: Value;
    if let Some(cid) = candidate_id {
        kind = "candidate".to_string();
        let (batch, idx) = crate::candidate::find_candidate(root, cid, None)?;
        let items = batch.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
        let Some(item) = items.get(idx) else {
            return Err(err_at("NF-EG-003", "$.candidate_id", format!("候选 {cid} 不在其批次 items 中")));
        };
        output = item.get("output").cloned().unwrap_or(Value::Null);
        digest = sv(item, "output_digest").to_string();
        if !is_hex64(&digest) || dg(&output) != digest {
            return Err(err_at("NF-EG-003", "$.candidate_id", format!("候选 {cid} 的 output_digest 与 output 复算不符（候选被改）：不能作为证据缺口审计对象")));
        }
        id = cid.to_string();
        record_path = format!("candidates/batches/{}.json", sv(&batch, "batch_id"));
        target_path = json!(sv(batch.get("target").unwrap_or(&Value::Null), "path"));
    } else if let Some(sid) = submission_id {
        kind = "submission".to_string();
        if !name_safe(sid) {
            return Err(err_at("NF-EG-001", "$.submission_id", format!("submission_id 非法：{sid:?}")));
        }
        let rel = format!("slot-task-submissions/{sid}.json");
        let Some(rec) = read_json(&root.join("slot-task-submissions").join(format!("{sid}.json"))) else {
            return Err(err_at("NF-EG-003", "$.submission_id", format!("slot-task-submission {sid} 不存在或不是合法 JSON（{rel}）")));
        };
        if let Some(i) = validate("nf-slot-task-submission", &rec).first() {
            return Err(err_at("NF-EG-003", "$.submission_id", format!("submission {sid} 不合 nf-slot-task-submission/1：{} @ {}", i.message, i.path)));
        }
        if sv(&rec, "id") != sid {
            return Err(err_at("NF-EG-003", "$.submission_id", format!("submission {sid} 记录 id 与文件名不符（被改）")));
        }
        output = rec.get("output").cloned().unwrap_or(Value::Null);
        digest = sv(&rec, "output_digest").to_string();
        if !is_hex64(&digest) || dg(&output) != digest {
            return Err(err_at("NF-EG-003", "$.submission_id", format!("submission {sid} 的 output_digest 与 output 复算不符（被改）")));
        }
        id = sid.to_string();
        record_path = rel;
    } else {
        kind = "submission".to_string();
        let sid = ro.get("subject_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).unwrap_or("inline").to_string();
        if !name_safe(&sid) {
            return Err(err_at("NF-EG-001", "$.subject_id", format!("subject_id 非法：{sid:?}（仅允许字母数字 . _ -）")));
        }
        match ro.get("output") {
            Some(v) if !v.is_null() => {
                if !v.is_object() { return Err(err_at("NF-EG-001", "$.output", "output 必须是 JSON object（正文在 output.text）")); }
                output = v.clone();
            }
            _ => match ro.get("text") {
                Some(Value::String(s)) => { output = json!({"text": s}); }
                Some(_) => return Err(err_at("NF-EG-001", "$.text", "text 必须是 string")),
                None => return Err(err_at("NF-EG-001", "$.text", "需要 candidate_id / submission_id / output|text 三者之一")),
            },
        }
        digest = dg(&output);
        id = sid;
        record_path = "inline".to_string();
    }
    let text = match output.get("text") {
        Some(Value::String(s)) => s.clone(),
        Some(_) => return Err(err_at("NF-EG-003", "$.output.text", "output.text 必须是字符串才能做证据缺口审计")),
        None => String::new(),
    };
    let links_rel = format!("{LINKS_DIR}/{}-{}-{}.json", kind, id, &digest[..16]);
    let mut links: Vec<Value> = Vec::new();
    let lp = root.join(LINKS_DIR).join(format!("{}-{}-{}.json", kind, id, &digest[..16]));
    if lp.is_file() {
        let Some(doc) = read_json(&lp) else {
            return Err(err_at("NF-EG-023", "$.links", format!("链接记录 {links_rel} 不是合法 JSON（损坏/被改）")));
        };
        if let Some(i) = validate(LINK_SCHEMA, &doc).first() {
            return Err(err_at("NF-EG-023", "$.links", format!("链接记录 {links_rel} 不合 nf-evidence-gap-link/1：{} @ {}", i.message, i.path)));
        }
        let computed = dg_fields(&doc, &LINK_DIGEST_FIELDS);
        if sv(&doc, "link_digest") != computed || sv(&doc, "link_id") != format!("egl_{}", &computed[..16]) {
            return Err(err_at("NF-EG-023", "$.links", format!("链接记录 {links_rel} 的 link_digest/link_id 复算不符：被改")));
        }
        let s = doc.get("subject").cloned().unwrap_or(Value::Null);
        if sv(&s, "kind") != kind || sv(&s, "id") != id || sv(&s, "digest") != digest {
            return Err(err_at("NF-EG-023", "$.links", format!("链接记录 {links_rel} 的 subject 与当前对象不符（被改/串用）")));
        }
        links = doc.get("links").and_then(Value::as_array).cloned().unwrap_or_default();
    }
    Ok(Subject { kind, id, digest, record_path, text_path: TEXT_PATH.to_string(), target_path, text, links, links_rel })
}

fn build_report(root: &Path, subj: &Subject) -> Result<Value, CoreError> {
    let chars: Vec<char> = subj.text.chars().collect();
    let mut assertions: Vec<Value> = Vec::new();
    let mut gaps: Vec<Value> = Vec::new();
    let selector: String = match subj.kind.as_str() {
        "candidate" => format!("--candidate-id {}", subj.id),
        _ => {
            if subj.record_path == "inline" {
                "--output-file <output.json>".to_string()
            } else {
                format!("--submission-id {}", subj.id)
            }
        }
    };
    let mut line_no = 1usize;
    let mut in_fence = false;
    let mut i = 0usize;
    loop {
        let mut e = i;
        while e < chars.len() && chars[e] != '\n' { e += 1; }
        let raw_line: String = chars[i..e].iter().collect();
        let trimmed = raw_line.trim();
        if trimmed.starts_with("```") || trimmed.starts_with("~~~") {
            in_fence = !in_fence;
        } else if !in_fence && !is_skippable_line(trimmed) {
            let mut p = leading_marker_end(&chars, i, e);
            let mut s = p;
            let mut j = p;
            while j < e {
                if is_boundary(&chars, j, e) || j + 1 == e {
                    let mut end = j + 1;
                    // trim trailing whitespace
                    while end > s && chars[end - 1].is_whitespace() { end -= 1; }
                    let mut start = s;
                    while start < end && chars[start].is_whitespace() { start += 1; }
                    if start < end {
                        let text_slice: String = chars[start..end].iter().collect();
                        let body = strip_citations(&text_slice);
                        if body.chars().any(|c| c.is_alphanumeric()) {
                            let n = assertions.len() + 1;
                            let aid = format!("as_{n}");
                            let gid = format!("gap_{n}");
                            let citations = parse_citations(&text_slice);
                            let mut cit_refs: Vec<Value> = Vec::new();
                            for c in &citations { cit_refs.push(resolve_citation(root, c)); }
                            let mut link_refs: Vec<Value> = Vec::new();
                            for l in &subj.links {
                                if sv(l, "assertion_id") == aid && sv(l, "gap_id") == gid { link_refs.push(resolve_link(root, l)); }
                            }
                            // 显式 link 是该 assertion 的补源绑定：有 link 时以 link refs 为准（text 里旧的/错的 citation 不再算数）；
                            // 无 link 时以 text citations 为准。两路 refs 都保留在 claim_refs 里可追。
                            let effective: Vec<&Value> = if !link_refs.is_empty() { link_refs.iter().collect() } else { cit_refs.iter().collect() };
                            let mut refs: Vec<Value> = cit_refs.clone();
                            refs.extend(link_refs.clone());
                            let has_any = !effective.is_empty();
                            let all_valid = has_any && effective.iter().all(|r| r.get("valid").and_then(Value::as_bool) == Some(true));
                            let (state, reason): (&str, Option<&str>) = if !has_any {
                                ("needs_evidence", Some("no_source"))
                            } else if all_valid {
                                ("supported", None)
                            } else if effective.iter().any(|r| sv(r, "reason") == "evidence_mismatch") {
                                ("invalid_evidence", Some("evidence_mismatch"))
                            } else {
                                ("invalid_evidence", Some("claim_missing"))
                            };
                            let kind = if body.chars().any(|c| c.is_ascii_digit()) { "number" } else { "assertion" };
                            let gap_id_v: Value = if state == "supported" { Value::Null } else { json!(gid) };
                            assertions.push(json!({
                                "id": aid, "index": n - 1, "text": text_slice, "kind": kind,
                                "path": subj.text_path, "span": {"start": start, "end": end, "line": line_no},
                                "line": line_no, "citations": citations, "claim_refs": refs,
                                "state": state, "gap_id": gap_id_v, "reason": reason,
                            }));
                            if state != "supported" {
                                let reason_s = reason.unwrap_or("no_source");
                                let link_cmd = fix_cmd(&selector, &gid);
                                let fix = if reason_s == "no_source" {
                                    format!("补来源：在缺口句末加 [claim:<claim_id>]（claim 须 verified，且 claim-ledgers/<ledger_id>.json 与 claim-evidence/<evidence_sha256>.json 实链有效），或 {link_cmd} 绑定真实 claim 后重检")
                                } else {
                                    format!("修正引用：该句引用的 claim/ledger/evidence 链无效（{reason_s}）；补真实 verified claim 与 claim-evidence 后重新 audit，或 {link_cmd} 绑定到另一条有效 claim")
                                };
                                gaps.push(json!({
                                    "id": gid, "assertion_id": aid, "reason": reason_s,
                                    "path": subj.text_path, "offset": start, "end_offset": end, "line": line_no,
                                    "text": text_slice, "fix": fix,
                                    "fix_target": {
                                        "kind": "evidence-gap-link", "text_path": subj.text_path,
                                        "span": {"start": start, "end": end, "line": line_no}, "line": line_no, "offset": start,
                                        "claim_ledgers_dir": CLAIM_DIR, "evidence_dir": EVIDENCE_DIR,
                                        "target_path": subj.target_path, "record_path": subj.record_path,
                                        "link_cmd": link_cmd,
                                        "recheck_cmd": audit_cmd(&selector),
                                    },
                                }));
                            }
                        }
                    }
                    s = j + 1;
                }
                j += 1;
            }
        }
        if e >= chars.len() { break; }
        i = e + 1;
        line_no += 1;
    }
    let total = assertions.len();
    let supported = assertions.iter().filter(|a| sv(a, "state") == "supported").count();
    let needs = assertions.iter().filter(|a| sv(a, "state") == "needs_evidence").count();
    let invalid = assertions.iter().filter(|a| sv(a, "state") == "invalid_evidence").count();
    let gaps_n = gaps.len();
    let status = if gaps_n == 0 { "all_supported" } else if invalid > 0 { "invalid_evidence" } else { "needs_evidence" };
    let fix_top: Value = if gaps_n == 0 { Value::Null } else { json!(format!("存在 {gaps_n} 处证据缺口（needs_evidence={needs}, invalid_evidence={invalid}）：逐条按 gaps[].fix/fix_target 补来源或改引；全部 supported 前不得 accepted/confirmed")) };
    let mut report = json!({
        "schema": "nf-evidence-gap-report/1",
        "id": "",
        "subject": subject_json(subj),
        "assertions": assertions,
        "gaps": gaps,
        "summary": {"total": total, "supported": supported, "needs_evidence": needs, "invalid_evidence": invalid, "gaps": gaps_n},
        "status": status,
        "ok": gaps_n == 0,
        "fix": fix_top,
        "report_digest": "",
    });
    let d = dg_fields(&report, &REPORT_DIGEST_FIELDS);
    let rid = format!("egr_{}", &d[..16]);
    if let Some(o) = report.as_object_mut() {
        o.insert("report_digest".into(), json!(d));
        o.insert("id".into(), json!(rid));
    }
    Ok(report)
}

fn audit_subject(root: &Path, subj: &Subject) -> Result<Value, CoreError> {
    let report = build_report(root, subj)?;
    self_check(REPORT_SCHEMA, &report)?;
    Ok(report)
}

/// 供 candidate accept 门调用：按 candidate_id 审计当前 output.text（读 root 内候选批次与 links）。
pub fn audit_candidate(root: &Path, candidate_id: &str) -> Result<Value, CoreError> {
    let req = json!({"root": root.to_string_lossy(), "candidate_id": candidate_id});
    let subj = resolve_subject(root, &req)?;
    audit_subject(root, &subj)
}

/// 把报告落 <root>/evidence-gap-reports/<id>.json（同摘要幂等；被改拒绝覆盖）。
pub fn write_report_file(root: &Path, report: &Value) -> Result<String, CoreError> {
    let rid = sv(report, "id").to_string();
    let rel = format!("{REPORTS_DIR}/{rid}.json");
    let path = root.join(REPORTS_DIR).join(format!("{rid}.json"));
    if path.is_file() {
        let Some(existing) = read_json(&path) else {
            return Err(err("NF-EG-040", format!("已存报告 {rel} 不是合法 JSON（损坏/被改）；不可作为可追报告")));
        };
        if sv(&existing, "report_digest") != sv(report, "report_digest") || sv(&existing, "id") != rid {
            return Err(err("NF-EG-040", format!("已存报告 {rel} 与当前报告摘要不符（被改）；拒绝覆盖")));
        }
        return Ok(rel);
    }
    write_json(&path, report)?;
    Ok(rel)
}

pub fn evidence_gap_audit_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-EG-001", "evidence-gap-audit 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let subj = resolve_subject(&root, req)?;
    Ok((0, audit_subject(&root, &subj)?))
}

pub fn evidence_gap_show_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-EG-001", "evidence-gap-show 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let rid = req.get("report_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-EG-001", "$.report_id", "缺必填字段 report_id（egr_<16hex>）"))?;
    if !valid_report_id(rid) {
        return Err(err_at("NF-EG-001", "$.report_id", format!("report_id 非法：{rid:?}（应为 egr_<16 位小写 hex>）")));
    }
    let rel = format!("{REPORTS_DIR}/{rid}.json");
    let path = root.join(REPORTS_DIR).join(format!("{rid}.json"));
    if !path.is_file() {
        return Err(err_at("NF-EG-004", "$.report_id", format!("报告 {rid} 不存在（{rel} 未找到）；用 nf evidence-gap list --root D 查看已存报告")));
    }
    let Some(report) = read_json(&path) else {
        return Err(err_at("NF-EG-040", "$.report_id", format!("已存报告 {rel} 不是合法 JSON（损坏/被改）")));
    };
    if let Some(i) = validate(REPORT_SCHEMA, &report).first() {
        return Err(err_at("NF-EG-040", &i.path, format!("已存报告 {rel} 不合 nf-evidence-gap-report/1：{}", i.message)));
    }
    let computed = dg_fields(&report, &REPORT_DIGEST_FIELDS);
    if sv(&report, "report_digest") != computed || sv(&report, "id") != format!("egr_{}", &computed[..16]) || sv(&report, "id") != rid {
        return Err(err_at("NF-EG-040", "$.report_digest", format!("已存报告 {rel} 的 report_digest/id 复算不符（声明 {}，复算 {computed}）：被改", sv(&report, "report_digest"))));
    }
    Ok((0, report))
}

pub fn evidence_gap_list_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-EG-001", "evidence-gap-list 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let f_candidate = req.get("candidate_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
    let f_subject_id = req.get("subject_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
    let f_kind = req.get("subject_kind").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
    let f_status = req.get("status").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
    let mut reports: Vec<Value> = Vec::new();
    let mut links: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let rdir = root.join(REPORTS_DIR);
    if rdir.is_dir() {
        let mut names: Vec<String> = fs::read_dir(&rdir).ok().into_iter().flatten().flatten().filter_map(|e| e.file_name().to_str().map(str::to_string)).filter(|n| n.ends_with(".json")).collect();
        names.sort();
        for name in names {
            let rel = format!("{REPORTS_DIR}/{name}");
            let Some(report) = read_json(&rdir.join(&name)) else {
                invalid.push(json!({"path": rel, "code": "NF-EG-040", "message": "不是合法 JSON（损坏/被改）", "fix": "恢复原报告文件；不要手改 evidence-gap-reports/*.json"}));
                continue;
            };
            let expected_id = name.trim_end_matches(".json").to_string();
            let computed = dg_fields(&report, &REPORT_DIGEST_FIELDS);
            let schema_ok = validate(REPORT_SCHEMA, &report).is_empty();
            if !schema_ok || sv(&report, "report_digest") != computed || sv(&report, "id") != format!("egr_{}", &computed[..16]) || sv(&report, "id") != expected_id {
                invalid.push(json!({"path": rel, "code": "NF-EG-040", "message": format!("报告不合 schema 或 report_digest/id 复算不符（文件名 {expected_id}）"), "fix": "恢复原报告文件；不要手改 evidence-gap-reports/*.json"}));
                continue;
            }
            let s = report.get("subject").cloned().unwrap_or(Value::Null);
            let sk = sv(&s, "kind").to_string();
            let si = sv(&s, "id").to_string();
            if let Some(c) = f_candidate { if sk != "candidate" || si != c { continue; } }
            if let Some(c) = f_subject_id { if si != c { continue; } }
            if let Some(k) = f_kind { if sk != k { continue; } }
            if let Some(st) = f_status { if sv(&report, "status") != st { continue; } }
            reports.push(json!({
                "report_id": sv(&report, "id"), "report_digest": sv(&report, "report_digest"),
                "subject": {"kind": sk, "id": si, "digest": sv(&s, "digest")},
                "status": sv(&report, "status"), "ok": report.get("ok").cloned().unwrap_or(Value::Null),
                "summary": report.get("summary").cloned().unwrap_or(Value::Null),
                "gap_count": report.get("gaps").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0),
                "path": rel,
            }));
        }
    }
    let ldir = root.join(LINKS_DIR);
    // status 是 report 的状态过滤；link 记录没有 status，给了 status 过滤时不列 links（避免 count 与 reports/links 不一致）。
    if ldir.is_dir() && f_status.is_none() {
        let mut names: Vec<String> = fs::read_dir(&ldir).ok().into_iter().flatten().flatten().filter_map(|e| e.file_name().to_str().map(str::to_string)).filter(|n| n.ends_with(".json")).collect();
        names.sort();
        for name in names {
            let rel = format!("{LINKS_DIR}/{name}");
            let Some(doc) = read_json(&ldir.join(&name)) else {
                invalid.push(json!({"path": rel, "code": "NF-EG-023", "message": "不是合法 JSON（损坏/被改）", "fix": "恢复原链接记录；不要手改 evidence-gap-links/*.json"}));
                continue;
            };
            let computed = dg_fields(&doc, &LINK_DIGEST_FIELDS);
            let schema_ok = validate(LINK_SCHEMA, &doc).is_empty();
            if !schema_ok || sv(&doc, "link_digest") != computed || sv(&doc, "link_id") != format!("egl_{}", &computed[..16]) {
                invalid.push(json!({"path": rel, "code": "NF-EG-023", "message": format!("链接记录不合 schema 或 link_digest/link_id 复算不符（文件名 {name}）"), "fix": "恢复原链接记录；不要手改 evidence-gap-links/*.json"}));
                continue;
            }
            let s = doc.get("subject").cloned().unwrap_or(Value::Null);
            let sk = sv(&s, "kind").to_string();
            let si = sv(&s, "id").to_string();
            if let Some(c) = f_candidate { if sk != "candidate" || si != c { continue; } }
            if let Some(c) = f_subject_id { if si != c { continue; } }
            if let Some(k) = f_kind { if sk != k { continue; } }
            links.push(json!({
                "link_id": sv(&doc, "link_id"), "link_digest": sv(&doc, "link_digest"),
                "subject": {"kind": sk, "id": si, "digest": sv(&s, "digest")},
                "link_count": doc.get("links").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0),
                "gaps": doc.get("links").and_then(Value::as_array).map(|a| a.iter().map(|l| json!({"assertion_id": sv(l, "assertion_id"), "gap_id": sv(l, "gap_id"), "ledger_id": sv(l, "ledger_id"), "claim_id": sv(l, "claim_id")})).collect::<Vec<Value>>()).unwrap_or_default(),
                "path": rel,
            }));
        }
    }
    let count = reports.len() + links.len();
    let mut out = json!({
        "schema": "nf-evidence-gap-list/1", "root": root.to_string_lossy(),
        "filter": {"candidate_id": f_candidate, "subject_id": f_subject_id, "subject_kind": f_kind, "status": f_status},
        "count": count, "reports": reports, "links": links, "invalid": invalid, "list_digest": "",
    });
    let d = dg_fields(&out, &["schema", "root", "filter", "count", "reports", "links", "invalid"]);
    if let Some(o) = out.as_object_mut() { o.insert("list_digest".into(), json!(d)); }
    self_check(LIST_SCHEMA, &out)?;
    Ok((0, out))
}

pub fn evidence_gap_link_op(req: &Value) -> OpOutcome {
    let Some(ro) = req.as_object() else {
        return Err(err("NF-EG-001", "evidence-gap-link 请求必须是 JSON object"));
    };
    let root = req_root(req)?;
    let confirm = ro.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm {
        return Err(err_at("NF-EG-012", "$.confirm", "evidence-gap-link 被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写"));
    }
    let reason = ro.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-EG-013", "$.reason", "evidence-gap-link 被拒绝：reason 为空（补源需显式原因）；零写"));
    }
    let gap_id = ro.get("gap_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-EG-001", "$.gap_id", "缺必填字段 gap_id（如 gap_1；见 evidence-gap audit 的 gaps[]）"))?;
    let claim_id = ro.get("claim_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-EG-001", "$.claim_id", "缺必填字段 claim_id（claim-ledgers 中已登记且 verified 的 claim id；不能伪造来源）"))?;
    let ledger_id = ro.get("ledger_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).map(str::to_string);
    let by = ro.get("by").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).unwrap_or("local").to_string();
    let at = ro.get("at").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).map(str::to_string).unwrap_or_else(now_iso);
    let subj = resolve_subject(&root, req)?;
    // 1) 实链校验（既有 nf-claim-ledger + claim-evidence 同链；不可解析/伪造→拒绝零写）
    let refv = match &ledger_id {
        Some(l) => resolve_claim(&root, "link", &format!("{l}/{claim_id}"), Some(l), claim_id),
        None => resolve_claim(&root, "link", claim_id, None, claim_id),
    };
    if refv.get("valid").and_then(Value::as_bool) != Some(true) {
        let e = sv(&refv, "error").to_string();
        let code = if e.contains("verified") { "NF-EG-031" } else if sv(&refv, "reason") == "evidence_mismatch" { "NF-EG-032" } else { "NF-EG-030" };
        return Err(err_at(code, "$.claim_id", format!("补源被拒绝（零写）：{e}。伪造/未核验/缺 evidence 的 claim 不是来源；先登记 verified claim 与 claim-evidence/<sha256>.json")));
    }
    let lid = sv(&refv, "ledger_id").to_string();
    if let Some(given) = &ledger_id { if given != &lid { return Err(err_at("NF-EG-030", "$.ledger_id", format!("ledger_id 不符：给 {given}，解析到 {lid}"))); } }
    // 2) 幂等：已把同一 gap 绑到同一 claim → already
    let dup = subj.links.iter().any(|l| sv(l, "gap_id") == gap_id && sv(l, "claim_id") == claim_id && sv(l, "ledger_id") == lid);
    let report_before = audit_subject(&root, &subj)?;
    if dup {
        let receipt = finish_link_receipt("already", &subj, gap_id, &refv, &report_before, &subj.links, 0, &at, &by, &reason, true, false, &root)?;
        return Ok((0, receipt));
    }
    // 3) gap 必须真实存在（不存在→NF-EG-020；无缺口→NF-EG-021）
    let gaps = report_before.get("gaps").and_then(Value::as_array).cloned().unwrap_or_default();
    let Some(gap) = gaps.iter().find(|g| sv(g, "id") == gap_id) else {
        let n = gaps.len();
        let code = if n == 0 { "NF-EG-021" } else { "NF-EG-020" };
        return Err(err_at(code, "$.gap_id", format!("gap {gap_id} 不存在于当前报告（当前 gaps={n}，report {}）：先 nf evidence-gap audit 看最新 gaps[].id/location；已补过的缺口无需重复 link", sv(&report_before, "id"))));
    };
    let assertion_id = sv(gap, "assertion_id").to_string();
    let entry = json!({
        "assertion_id": assertion_id, "gap_id": gap_id,
        "ledger_id": lid, "claim_id": claim_id, "ledger_path": format!("{CLAIM_DIR}/{lid}.json"),
        "ledger_sha256": sv(&refv, "ledger_sha256"), "evidence_sha256": sv(&refv, "evidence_sha256"),
        "source": sv(&refv, "source"), "claim_status": "verified",
        "at": at, "by": by, "reason": reason,
    });
    let mut new_links = subj.links.clone();
    new_links.push(entry);
    let mut doc = json!({"schema": "nf-evidence-gap-link/1", "subject": subject_json(&subj), "links": new_links, "link_digest": "", "link_id": ""});
    let ld = dg_fields(&doc, &LINK_DIGEST_FIELDS);
    let link_id = format!("egl_{}", &ld[..16]);
    if let Some(o) = doc.as_object_mut() {
        o.insert("link_digest".into(), json!(ld));
        o.insert("link_id".into(), json!(link_id));
    }
    self_check(LINK_SCHEMA, &doc)?;
    let lpath = root.join(LINKS_DIR).join(format!("{}-{}-{}.json", subj.kind, subj.id, &subj.digest[..16]));
    write_json(&lpath, &doc)?;
    // 4) 重检（带新 links）
    let mut subj2 = Subject { kind: subj.kind.clone(), id: subj.id.clone(), digest: subj.digest.clone(), record_path: subj.record_path.clone(), text_path: subj.text_path.clone(), target_path: subj.target_path.clone(), text: subj.text.clone(), links: new_links, links_rel: subj.links_rel.clone() };
    let report_after = audit_subject(&root, &subj2)?;
    let receipt = finish_link_receipt("link", &subj, gap_id, &refv, &report_after, &subj2.links, 1, &at, &by, &reason, false, true, &root)?;
    Ok((0, receipt))
}

#[allow(clippy::too_many_arguments)]
fn finish_link_receipt(already_or: &str, subj: &Subject, gap_id: &str, refv: &Value, report: &Value, links: &[Value], added: usize, at: &str, by: &str, reason: &str, already: bool, changed: bool, root: &Path) -> Result<Value, CoreError> {
    let mut doc = json!({"schema": "nf-evidence-gap-link/1", "subject": subject_json(subj), "links": links, "link_digest": "", "link_id": ""});
    let ld = dg_fields(&doc, &LINK_DIGEST_FIELDS);
    let link_id = format!("egl_{}", &ld[..16]);
    if let Some(o) = doc.as_object_mut() {
        o.insert("link_digest".into(), json!(ld));
        o.insert("link_id".into(), json!(link_id.clone()));
    }
    let rel = subj.links_rel.clone();
    let gap_count = report.get("gaps").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
    let assertion_id = links.iter().rev().find(|l| sv(l, "gap_id") == gap_id && sv(l, "claim_id") == sv(refv, "claim_id")).map(|l| sv(l, "assertion_id").to_string()).unwrap_or_default();
    let mut receipt = json!({
        "schema": "nf-evidence-gap-operation/1", "action": "link",
        "ok": true, "already": already, "changed": changed, "confirm": true,
        "at": at, "by": by, "reason": reason,
        "subject": subject_json(subj), "gap_id": gap_id, "assertion_id": assertion_id,
        "link_id": link_id, "link_digest": ld, "link_path": rel, "link_count": links.len(), "added": added,
        "claim_ref": refv, "report": report, "status": sv(report, "status"), "gap_count": gap_count,
        "report_id": sv(report, "id"), "report_digest": sv(report, "report_digest"),
        "report_path": format!("{REPORTS_DIR}/{}.json", sv(report, "id")),
        "receipt_digest": "",
    });
    let d = dg_fields(&receipt, &["schema", "action", "ok", "already", "changed", "confirm", "at", "by", "reason", "subject", "gap_id", "assertion_id", "link_id", "link_digest", "link_path", "link_count", "added", "claim_ref", "report", "status", "gap_count", "report_id", "report_digest", "report_path"]);
    if let Some(o) = receipt.as_object_mut() { o.insert("receipt_digest".into(), json!(d)); }
    let _ = root;
    self_check(OPERATION_SCHEMA, &receipt)?;
    Ok(receipt)
}

pub fn evidence_gap_audit_op_pub(req: &Value) -> OpOutcome { evidence_gap_audit_op(req) }
