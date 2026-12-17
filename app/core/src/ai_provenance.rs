//! V6-52 AI 运行史料（nf-ai-provenance/1 · nf-ai-ledger/1 · nf-ai-history/1 · nf-ai-trace/1 ·
//! nf-ai-ledger-verify/1 · nf-ai-ledger-append/1 · nf-ai-ledger-export/1 · nf-ai-ledger-export-manifest/1）。
//!
//! - 记录（nf-ai-provenance/1）：subject{kind,id,path,digest_before,digest_after} + provider/model/prompt_version +
//!   context_manifest_id/context_digest + usage{prompt_tokens,completion_tokens,total_tokens,cost,unit,source} +
//!   output_digest + task_id/task_digest + candidate_id/action_ids + acceptance{accepted_by,accepted_at,acceptance_digest} +
//!   source{kind,id,path,record_digest} + ledger_seq/prev_digest + record_digest；id=aip_<record_digest[:16]>。
//! - 账本（<root>/ai-ledger/ledger.json，nf-ai-ledger/1）：entries[{seq,prev_digest,record_digest,record,entry_digest}] 只追加；
//!   record_digest=sha256(canonical(record 去掉 record_digest/id))；entry_digest=sha256(canonical(entry 去掉 entry_digest))；
//!   prev_digest=前一项 entry_digest（首项 64 个 0）；ledger_digest=sha256(canonical({schema,entries}))；head_digest=末项 entry_digest。
//! - 采集（ai-ledger-append，写 op：capability edit + consent + confirm + reason）：只从已存在的真实记录构建——
//!   V6-46 candidate（accepted 项 + acceptance 文件 + 批次 + origin）→ subject=目标文档（baseline→applied bytes 摘要）；
//!   V6-47 action（journal apply 事件 + preview 快照）→ subject=目标文档（before→after 摘要）；
//!   V6-51 local-run（accepted run + V6-48 manifest + V6-45 task + provider 配置/能力卡）→ subject=槽位任务对象（文件未变，before=after）。
//!   复核来源记录自身摘要与交叉引用；对象文件缺失/摘要不符 → fail-closed 不写账。
//! - 查询（ai-ledger-history 只读）：按 subject kind/id/path/path_prefix + digest（subject.digest_before/digest_after/
//!   output_digest/context_digest/record_digest）+ task_id/candidate_id/action_id 过滤；同对象按 at 时序。
//! - 追源（ai-ledger-trace 只读）：一条记录 → 账本 entry（已校验）→ 活的 subject 摘要 → 一跳 task / context manifest
//!   （上下文摘要复算与 proof）/ provider 能力卡 / candidate / action / acceptance；缺失给 missing 状态，不伪造。
//! - 导出（ai-ledger-export 写 op：capability edit + consent + confirm + reason）：JSON/CSV 实际文件 + 同名
//!   .manifest.json；导出 digest 可复算；过滤生效；不改原对象（root 内制品目录禁止写）。
//! - 复核（ai-ledger-verify 只读）：逐项复算 record/entry 链、seq、count、head、ledger_digest；被改 → ok=false + issues。
//! - 诚实边界：sha256 链不加签，不防能重算全链并同步改 id/摘要的恶意者；V6-46/47 记录无 token 用量与 V6-48 manifest，
//!   token/cost 为 null（source=not_recorded），context 为该来源真实绑定的摘要并以 no_manifest/not_recorded 状态明示；
//!   prompt_version 是确定性版本标签（非提示词全文）：candidate=candidate-origin/1:<origin_digest>、
//!   action=ai-action/1:<kind>:<before_digest[:16]>、local-run=slot-task/1:<task_digest>；
//!   成本只在本地 run 有 V6-50 能力卡 cost(usd_per_1k_tokens) 且 provider 报告 tokens 时估算（total*amount*1000 微美元，整数），
//!   不查实时价格、不换算汇率。append 不自动挂钩到 V6-45..51 写 op（保持既有语义与测试零变化）：显式 append 才记账。

use crate::canonical::{canonical_string_allow_float, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const RECORD_SCHEMA_NAME: &str = "nf-ai-provenance";
pub const LEDGER_SCHEMA_NAME: &str = "nf-ai-ledger";
pub const APPEND_SCHEMA_NAME: &str = "nf-ai-ledger-append";
pub const HISTORY_SCHEMA_NAME: &str = "nf-ai-history";
pub const TRACE_SCHEMA_NAME: &str = "nf-ai-trace";
pub const VERIFY_SCHEMA_NAME: &str = "nf-ai-ledger-verify";
pub const EXPORT_SCHEMA_NAME: &str = "nf-ai-ledger-export";
pub const EXPORT_MANIFEST_SCHEMA_NAME: &str = "nf-ai-ledger-export-manifest";

pub const LEDGER_DIR: &str = "ai-ledger";
pub const LEDGER_FILE: &str = "ledger.json";
pub const ZERO_DIGEST: &str = "0000000000000000000000000000000000000000000000000000000000000000";

const SELECT_KEYS: [&str; 8] = ["kind", "id", "path", "path_prefix", "digest", "task_id", "candidate_id", "action_id"];
const SUBJECT_KINDS: [&str; 5] = ["slot", "block", "card", "qa", "document"];
const PROTECTED_DIRS: [&str; 12] = [
    "ai-ledger", "candidates", "agent-sessions", "local-runs", "local-providers", "slot-tasks",
    "slot-task-submissions", "slot-task-acceptances", "context-manifests", "provider-cards",
    "constraint-packs", "route-plans",
];
const TASK_DIGEST_FIELDS: [&str; 10] = [
    "schema", "title", "slot", "input_refs", "context_refs", "output_schema", "constraints",
    "acceptance", "constraint_packs", "provider_needs",
];
const CONTEXT_DIGEST_FIELDS: [&str; 11] = [
    "schema", "task_id", "task_digest", "token_budget", "token_estimate", "strategy",
    "tokens_used", "items", "decisions", "skipped", "context_text",
];
const CSV_HEADER: [&str; 36] = [
    "seq", "record_id", "at", "subject_kind", "subject_id", "subject_path", "digest_before",
    "digest_after", "provider_id", "provider_kind", "provider_card_id", "provider_card_digest",
    "model", "prompt_version", "task_id", "task_digest", "context_manifest_id", "context_digest",
    "usage_prompt_tokens", "usage_completion_tokens", "usage_total_tokens", "usage_cost",
    "usage_unit", "usage_source", "output_digest", "candidate_id", "action_ids", "accepted_by",
    "accepted_at", "acceptance_digest", "source_kind", "source_id", "source_path", "record_digest",
    "ledger_seq", "prev_digest",
];

fn err(code: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message)
}

fn err_at(code: &str, path: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message).at(path)
}

fn sv<'a>(v: &'a Value, k: &str) -> &'a str {
    v.get(k).and_then(Value::as_str).unwrap_or("")
}

fn pstr<'a>(v: &'a Value, ptr: &str) -> &'a str {
    v.pointer(ptr).and_then(Value::as_str).unwrap_or("")
}

fn nonempty(s: &str) -> Option<String> {
    if s.is_empty() { None } else { Some(s.to_string()) }
}

fn dg(v: &Value) -> String {
    sha256_hex(canonical_string_allow_float(v).as_bytes())
}

fn sha_bytes(b: &[u8]) -> String {
    sha256_hex(b)
}

fn now_iso() -> String {
    crate::runtime_variables::now_iso()
}

fn valid_hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

fn is_simple_rel(p: &str) -> bool {
    if p.is_empty() || p.starts_with('/') || p.contains('\\') || p.contains(':') {
        return false;
    }
    !p.split('/').any(|x| x.is_empty() || x == "." || x == "..")
}

fn safe_object_path(p: &str) -> bool {
    if !is_simple_rel(p) {
        return false;
    }
    let first = p.split('/').next().unwrap_or("");
    !PROTECTED_DIRS.contains(&first)
}

fn artifact_id_ok(s: &str) -> bool {
    !s.is_empty() && s.len() <= 128 && !s.contains("..")
        && s.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-' || b == b'.')
}

fn issue_json(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "path": path, "message": message.into(), "fix": fix.into()})
}

fn self_check(schema: &str, value: &Value) -> Result<(), CoreError> {
    let issues = crate::schema::validate(schema, value);
    if let Some(i) = issues.first() {
        return Err(err("NF-AIL-040", format!("内部 schema 自检失败（{schema}）：{} @ {}", i.message, i.path)));
    }
    Ok(())
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    let raw = req.get("root").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-AIL-001", "$.root", "缺必填字段 root（NF Studio 数据根）"))?;
    Ok(PathBuf::from(raw))
}

fn opt_str_req(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.clone())),
        Some(_) => Err(err_at("NF-AIL-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn check_gate(req: &Value, op: &str, c_missing: &str, c_reason: &str) -> Result<(String, String, String), CoreError> {
    let confirm = req.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm {
        return Err(err_at(c_missing, "$.confirm", format!("{op} 被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写")));
    }
    let reason = req.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at(c_reason, "$.reason", format!("{op} 被拒绝：--reason 为空（写盘需显式原因）；零写")));
    }
    let by = req.get("by").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).unwrap_or("local").to_string();
    let at = opt_str_req(req, "at")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).unwrap_or_else(now_iso);
    Ok((by, at, reason))
}

fn atomic_write_bytes(path: &Path, bytes: &[u8], code: &str) -> Result<(), CoreError> {
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err(code, format!("创建目录失败（{}）：{e}", dir.display())));
    }
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-ail-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err(code, format!("写临时文件失败：{e}")));
    }
    if let Err(e) = fs::rename(&tmp, path) {
        let _ = fs::remove_file(&tmp);
        return Err(err(code, format!("落盘失败（{}）：{e}", path.display())));
    }
    Ok(())
}

fn atomic_write_json(path: &Path, value: &Value, code: &str) -> Result<(), CoreError> {
    let bytes = canonical_string_allow_float(value).into_bytes();
    atomic_write_bytes(path, &bytes, code)
}

fn ledger_path(root: &Path) -> PathBuf {
    root.join(LEDGER_DIR).join(LEDGER_FILE)
}

fn empty_ledger() -> Value {
    let entries: Vec<Value> = Vec::new();
    let ld = dg(&json!({"schema": "nf-ai-ledger/1", "entries": entries}));
    json!({"schema": "nf-ai-ledger/1", "entries": entries, "count": 0, "head_digest": ZERO_DIGEST, "ledger_digest": ld})
}

fn normalize_abs(p: &Path) -> PathBuf {
    let joined = if p.is_absolute() { p.to_path_buf() } else {
        std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")).join(p)
    };
    let mut out: Vec<Component> = Vec::new();
    for c in joined.components() {
        match c {
            Component::ParentDir => { out.pop(); }
            Component::CurDir => {}
            other => out.push(other),
        }
    }
    let mut result = PathBuf::new();
    for c in out { result.push(c.as_os_str()); }
    result
}

// ================================================================ digest / verification helpers for prior records

fn task_digest_of(task: &Value) -> String {
    let mut m = Map::new();
    if let Some(o) = task.as_object() {
        for k in TASK_DIGEST_FIELDS {
            if let Some(v) = o.get(k) { m.insert(k.to_string(), v.clone()); }
        }
    }
    dg(&Value::Object(m))
}

fn context_digest_of(manifest: &Value) -> String {
    let mut m = Map::new();
    if let Some(o) = manifest.as_object() {
        for k in CONTEXT_DIGEST_FIELDS {
            if let Some(v) = o.get(k) { m.insert(k.to_string(), v.clone()); }
        }
    }
    dg(&Value::Object(m))
}

fn read_value(path: &Path, what: &str, missing_code: &str, bad_code: &str) -> Result<Value, CoreError> {
    if !path.is_file() {
        return Err(err(missing_code, format!("{what} 不存在：{}", path.display())));
    }
    let bytes = fs::read(path).map_err(|e| err(bad_code, format!("读取 {what} 失败：{e}")))?;
    serde_json::from_slice(&bytes).map_err(|e| err(bad_code, format!("{what} 不是合法 JSON（被改/损坏）：{e}")))
}

fn load_card_strict(root: &Path, card_id: &str, expect_digest: Option<&str>) -> Result<Value, CoreError> {
    if !artifact_id_ok(card_id) {
        return Err(err("NF-AIL-006", format!("provider 能力卡 id 非法：{card_id:?}")));
    }
    let p = root.join("provider-cards").join(format!("{card_id}.json"));
    if !p.is_file() {
        return Err(err("NF-AIL-005", format!("provider 能力卡不存在：provider-cards/{card_id}.json（被引用但缺失）")));
    }
    let card = read_value(&p, &format!("provider 能力卡 {card_id}"), "NF-AIL-005", "NF-AIL-006")?;
    let ivs = crate::schema::validate(crate::provider_capability::CARD_SCHEMA_NAME, &card);
    if let Some(i) = ivs.first() {
        return Err(err("NF-AIL-006", format!("provider 能力卡 {card_id} 不合 nf-provider-capability/1：{} @ {}", i.message, i.path)));
    }
    let mut m = card.as_object().cloned().unwrap_or_default();
    m.remove("provider_digest");
    let actual = dg(&Value::Object(m));
    if actual != sv(&card, "provider_digest") {
        return Err(err("NF-AIL-006", format!("provider 能力卡 {card_id} 的 provider_digest 复算不符（声明 {}，复算 {actual}）：被改", sv(&card, "provider_digest"))));
    }
    if let Some(want) = expect_digest {
        if want != actual {
            return Err(err("NF-AIL-006", format!("provider 能力卡 {card_id} 摘要与本条来源记录不符（来源 {want}，卡 {actual}）")));
        }
    }
    Ok(card)
}

fn provider_for(root: &Path, provider_id: &str, default_kind: &str) -> Result<Value, CoreError> {
    if artifact_id_ok(provider_id) && root.join("provider-cards").join(format!("{provider_id}.json")).is_file() {
        let card = load_card_strict(root, provider_id, None)?;
        return Ok(json!({"id": provider_id, "kind": sv(&card, "kind"), "card_id": provider_id, "card_digest": sv(&card, "provider_digest")}));
    }
    Ok(json!({"id": provider_id, "kind": default_kind, "card_id": Value::Null, "card_digest": Value::Null}))
}

fn task_verify(root: &Path, task_id: &str, task_digest: &str) -> Result<Value, CoreError> {
    if !artifact_id_ok(task_id) {
        return Err(err("NF-AIL-006", format!("任务 id 非法：{task_id:?}")));
    }
    let rel = format!("slot-tasks/{task_id}.json");
    let p = root.join(&rel);
    if !p.is_file() {
        return Err(err("NF-AIL-005", format!("被引用的槽位任务不存在：{rel}")));
    }
    let task = read_value(&p, &format!("槽位任务 {task_id}"), "NF-AIL-005", "NF-AIL-006")?;
    let ivs = crate::schema::validate(crate::slot_task::TASK_SCHEMA_NAME, &task);
    if let Some(i) = ivs.first() {
        return Err(err("NF-AIL-006", format!("槽位任务 {task_id} 不合 nf-slot-task/1：{} @ {}", i.message, i.path)));
    }
    if sv(&task, "id") != task_id {
        return Err(err("NF-AIL-006", format!("槽位任务文件 {rel} 的 id={} 与文件名不符", sv(&task, "id"))));
    }
    let actual = task_digest_of(&task);
    if actual != task_digest || sv(&task, "task_digest") != task_digest {
        return Err(err("NF-AIL-006", format!("槽位任务 {task_id} 的 task_digest 复算不符（记录 {task_digest}，复算 {actual}）：被改")));
    }
    Ok(task)
}

fn manifest_verify(root: &Path, call_id: &str, context_digest: &str, task_id: &str, task_digest: &str) -> Result<Value, CoreError> {
    if !artifact_id_ok(call_id) {
        return Err(err("NF-AIL-006", format!("context manifest call_id 非法：{call_id:?}")));
    }
    let rel = format!("context-manifests/{call_id}.json");
    let p = root.join(&rel);
    if !p.is_file() {
        return Err(err("NF-AIL-005", format!("被引用的 V6-48 context manifest 不存在：{rel}")));
    }
    let manifest = read_value(&p, &format!("context manifest {call_id}"), "NF-AIL-005", "NF-AIL-006")?;
    let ivs = crate::schema::validate(crate::context_manifest::MANIFEST_SCHEMA_NAME, &manifest);
    if let Some(i) = ivs.first() {
        return Err(err("NF-AIL-006", format!("context manifest {call_id} 不合 nf-context-manifest/1：{} @ {}", i.message, i.path)));
    }
    if sv(&manifest, "call_id") != call_id {
        return Err(err("NF-AIL-006", format!("context manifest {rel} 的 call_id={} 与文件名不符", sv(&manifest, "call_id"))));
    }
    let actual = context_digest_of(&manifest);
    let want_id = format!("ctx_{}", &actual[..16.min(actual.len())]);
    if actual != sv(&manifest, "context_digest") || actual != context_digest || sv(&manifest, "id") != want_id {
        return Err(err("NF-AIL-006", format!("context manifest {call_id} 的 context_digest/id 复算不符（记录 {context_digest}，复算 {actual}）：被改/与运行记录矛盾")));
    }
    if sv(&manifest, "task_id") != task_id || sv(&manifest, "task_digest") != task_digest {
        return Err(err("NF-AIL-006", format!("context manifest {call_id} 的 task_id/task_digest 与运行记录不一致（混用上下文）")));
    }
    Ok(manifest)
}

// ================================================================ source builders

fn find_candidate(root: &Path, cid: &str) -> Result<(String, Value, Value, Value), CoreError> {
    let dir = root.join("candidates").join("batches");
    let mut cand: Option<(String, Value)> = None;
    if let Ok(rd) = fs::read_dir(&dir) {
        let mut names: Vec<String> = Vec::new();
        for e in rd.flatten() {
            let n = e.file_name().to_string_lossy().into_owned();
            if !n.starts_with('.') && n.ends_with(".json") { names.push(n); }
        }
        names.sort();
        for n in names {
            let p = dir.join(&n);
            let Ok(bytes) = fs::read(&p) else { continue };
            let Ok(v) = serde_json::from_slice::<Value>(&bytes) else { continue };
            let has = v.get("items").and_then(Value::as_array)
                .map(|a| a.iter().any(|it| sv(it, "candidate_id") == cid)).unwrap_or(false);
            if has { cand = Some((n, v)); break; }
        }
    }
    let (bname, batch) = cand.ok_or_else(|| err_at("NF-AIL-005", "$.source_id", format!("候选 {cid} 不存在（扫 candidates/batches 未找到）")))?;
    let ivs = crate::schema::validate(crate::candidate::BATCH_SCHEMA_NAME, &batch);
    if let Some(i) = ivs.first() {
        return Err(err("NF-AIL-006", format!("候选批次 {bname} 不合 nf-candidate-batch/1：{} @ {}", i.message, i.path)));
    }
    if sv(&batch, "batch_id") != bname.trim_end_matches(".json") {
        return Err(err("NF-AIL-006", format!("候选批次文件 {bname} 的 batch_id={} 与文件名不符", sv(&batch, "batch_id"))));
    }
    let mut bm = batch.as_object().cloned().unwrap_or_default();
    bm.remove("batch_digest");
    let rec_bd = dg(&Value::Object(bm));
    if rec_bd != sv(&batch, "batch_digest") {
        return Err(err("NF-AIL-006", format!("候选批次 {bname} 的 batch_digest 复算不符（声明 {}，复算 {rec_bd}）：来源被改", sv(&batch, "batch_digest"))));
    }
    let items = batch.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
    for (idx, it) in items.iter().enumerate() {
        let mut im = it.as_object().cloned().unwrap_or_default();
        let declared = im.remove("item_digest").and_then(|v| v.as_str().map(str::to_string)).unwrap_or_default();
        if dg(&Value::Object(im)) != declared {
            return Err(err("NF-AIL-006", format!("候选批次 {bname} 的 items[{idx}] item_digest 复算不符：来源被改")));
        }
    }
    let item = items.iter().find(|it| sv(it, "candidate_id") == cid).cloned()
        .ok_or_else(|| err("NF-AIL-005", format!("候选 {cid} 在批次 {bname} 中不存在")))?;
    if sv(&item, "status") != "accepted" {
        return Err(err_at("NF-AIL-009", "$.source_id", format!("候选 {cid} 当前 status={}（只有 accepted 且已应用的内容才记入史料）", sv(&item, "status"))));
    }
    let acc_rel = format!("candidates/acceptances/{cid}.json");
    let acc_path = root.join(&acc_rel);
    if !acc_path.is_file() {
        return Err(err_at("NF-AIL-005", "$.source_id", format!("候选 {cid} 的接受记录缺失：{acc_rel}")));
    }
    let ab = fs::read(&acc_path).map_err(|e| err("NF-AIL-006", format!("读取接受记录 {acc_rel} 失败：{e}")))?;
    let acc: Value = serde_json::from_slice(&ab).map_err(|e| err("NF-AIL-006", format!("接受记录 {acc_rel} 不是合法 JSON：{e}")))?;
    let aivs = crate::schema::validate(crate::candidate::ACCEPTANCE_SCHEMA_NAME, &acc);
    if let Some(i) = aivs.first() {
        return Err(err("NF-AIL-006", format!("接受记录 {acc_rel} 不合 nf-candidate-acceptance/1：{} @ {}", i.message, i.path)));
    }
    let mut am = acc.as_object().cloned().unwrap_or_default();
    for k in ["acceptance_id", "acceptance_digest", "accepted_at", "by", "reason"] { am.remove(k); }
    let rec_ad = dg(&Value::Object(am));
    let want_aid = format!("ca_{}", &rec_ad[..16.min(rec_ad.len())]);
    if rec_ad != sv(&acc, "acceptance_digest") || sv(&acc, "acceptance_id") != want_aid {
        return Err(err("NF-AIL-006", format!("接受记录 {acc_rel} 的 acceptance_digest/acceptance_id 复算不符：来源被改")));
    }
    Ok((bname, batch, item, acc))
}

fn build_candidate_core(root: &Path, cid: &str) -> Result<Map<String, Value>, CoreError> {
    let (bname, batch, item, acc) = find_candidate(root, cid)?;
    let origin = batch.get("origin").cloned().unwrap_or(Value::Null);
    let target = batch.get("target").cloned().unwrap_or(Value::Null);
    let tpath = sv(&target, "path").to_string();
    if !safe_object_path(&tpath) {
        return Err(err("NF-AIL-006", format!("候选目标路径不安全或指向制品目录：{tpath:?}")));
    }
    let baseline = sv(&target, "baseline_digest").to_string();
    let applied = sv(&acc, "applied_digest").to_string();
    let mut contradictions: Vec<String> = Vec::new();
    if sv(&acc, "candidate_id") != cid { contradictions.push("acceptance.candidate_id 与 candidate_id 不符".into()); }
    if sv(&acc, "batch_id") != sv(&batch, "batch_id") { contradictions.push("acceptance.batch_id 与 batch.batch_id 不符".into()); }
    if item.get("revision") != acc.get("revision") { contradictions.push("item.revision 与 acceptance.revision 不符".into()); }
    if sv(&acc, "output_digest") != sv(&item, "output_digest") { contradictions.push("acceptance.output_digest 与 item.output_digest 不符".into()); }
    if pstr(&acc, "/target/path") != tpath { contradictions.push("acceptance.target.path 与 batch.target.path 不符".into()); }
    if pstr(&acc, "/target/baseline_digest") != baseline { contradictions.push("acceptance.target.baseline_digest 与 batch.target.baseline_digest 不符".into()); }
    if pstr(&acc, "/target/applied_digest") != applied || sv(&item, "applied_digest") != applied || sv(&item, "after_digest") != applied {
        contradictions.push("applied_digest 在 acceptance/item.after_digest/item.applied_digest 之间不一致".into());
    }
    if sv(&item, "acceptance_id") != sv(&acc, "acceptance_id") || sv(&item, "acceptance_digest") != sv(&acc, "acceptance_digest") {
        contradictions.push("item 的 acceptance_id/acceptance_digest 与接受记录不符".into());
    }
    if sv(&item, "accepted_by") != sv(&acc, "by") || sv(&item, "accepted_at") != sv(&acc, "accepted_at") {
        contradictions.push("item 的 accepted_by/accepted_at 与接受记录不符".into());
    }
    if batch.get("task_id") != acc.get("task_id") || batch.get("task_digest") != acc.get("task_digest") {
        contradictions.push("acceptance 的 task_id/task_digest 与批次不符".into());
    }
    let origin_digest = dg(&origin);
    if sv(&acc, "origin_digest") != origin_digest { contradictions.push("acceptance.origin_digest 与 batch.origin 复算不符".into()); }
    if origin.get("context").map(|v| v.is_null()).unwrap_or(true) {
        return Err(err_at("NF-AIL-008", "$.source", "候选 origin 缺 context 快照（只有 context_digest 无法核验）：不伪造上下文史料"));
    }
    let origin_ctx_digest = dg(origin.get("context").unwrap_or(&Value::Null));
    if sv(&origin, "context_digest") != origin_ctx_digest { contradictions.push("origin.context_digest 与 origin.context 复算不符".into()); }
    if dg(item.get("output").unwrap_or(&Value::Null)) != sv(&item, "output_digest") { contradictions.push("item.output_digest 与 item.output 复算不符".into()); }
    if pstr(&item, "/diff/before_digest") != baseline { contradictions.push("item.diff.before_digest 与 baseline_digest 不符".into()); }
    if pstr(&item, "/diff/after_digest") != applied { contradictions.push("item.diff.after_digest 与 applied_digest 不符".into()); }
    if let Some(bt) = target.get("baseline_text").and_then(Value::as_str) {
        if sha_bytes(bt.as_bytes()) != baseline { contradictions.push("batch.target.baseline_text 字节摘要与 baseline_digest 不符".into()); }
    }
    let live_path = root.join(&tpath);
    if !live_path.is_file() {
        return Err(err_at("NF-AIL-007", "$.source_id", format!("subject 对象文件不存在：{tpath}（不能为缺对象记史料）")));
    }
    let live_bytes = fs::read(&live_path).map_err(|e| err("NF-AIL-007", format!("读取 subject 对象 {tpath} 失败：{e}")))?;
    let live_sha = sha_bytes(&live_bytes);
    if live_sha != applied {
        return Err(err_at("NF-AIL-007", "$.source_id", format!("subject 对象 {tpath} 摘要不符（记录 after={applied}，实际 {live_sha}）：对象被改/漂移，不能入账")));
    }
    if !contradictions.is_empty() {
        return Err(err("NF-AIL-006", format!("候选来源记录互相矛盾：{}", contradictions.join("；"))));
    }
    let model_obj = origin.get("model").cloned().unwrap_or(Value::Null);
    let provider_id = {
        let mp = pstr(&model_obj, "/provider");
        if !mp.is_empty() { mp.to_string() } else { sv(&origin, "provider").to_string() }
    };
    let model = {
        let mn = pstr(&model_obj, "/name");
        if !mn.is_empty() { mn.to_string() } else { pstr(&model_obj, "/id").to_string() }
    };
    if provider_id.is_empty() || model.is_empty() {
        return Err(err_at("NF-AIL-008", "$.source", format!("候选来源缺 provider/model（origin.model.provider/name 或 origin.provider 为空）：不能伪造")));
    }
    let provider = provider_for(root, &provider_id, "declared")?;
    let task_id = batch.get("task_id").and_then(Value::as_str).map(str::to_string);
    let task_digest = batch.get("task_digest").and_then(Value::as_str).map(str::to_string);
    match (&task_id, &task_digest) {
        (Some(ti), Some(td)) => { task_verify(root, ti, td)?; }
        (None, None) => {}
        _ => return Err(err("NF-AIL-006", "候选批次 task_id/task_digest 只有其一（矛盾）")),
    }
    if sv(&origin, "context_digest").is_empty() {
        return Err(err_at("NF-AIL-008", "$.source", "候选来源缺 origin.context_digest"));
    }
    let usage = json!({"prompt_tokens": Value::Null, "completion_tokens": Value::Null, "total_tokens": Value::Null, "cost": Value::Null, "unit": "not_recorded", "source": "not_recorded"});
    let acceptance = json!({"accepted_by": sv(&acc, "by"), "accepted_at": sv(&acc, "accepted_at"), "acceptance_digest": sv(&acc, "acceptance_digest")});
    let source = json!({"kind": "candidate", "id": cid, "path": format!("candidates/batches/{bname}"), "record_digest": sv(&acc, "acceptance_digest")});
    let subject = json!({"kind": "document", "id": tpath, "path": tpath, "digest_before": baseline, "digest_after": applied});
    let rec = json!({
        "at": sv(&acc, "accepted_at"),
        "subject": subject,
        "provider": provider,
        "model": model,
        "prompt_version": format!("candidate-origin/1:{}", origin_digest),
        "context_manifest_id": Value::Null,
        "context_digest": sv(&origin, "context_digest"),
        "task_id": task_id,
        "task_digest": task_digest,
        "usage": usage,
        "output_digest": sv(&acc, "output_digest"),
        "candidate_id": cid,
        "action_ids": Vec::<String>::new(),
        "acceptance": acceptance,
        "source": source,
    });
    Ok(rec.as_object().cloned().unwrap_or_default())
}

fn action_core_from_journal(root: &Path, aid: &str) -> Result<Map<String, Value>, CoreError> {
    let dir = root.join("agent-sessions");
    let mut names: Vec<(String, PathBuf)> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        for e in rd.flatten() {
            let sid = e.file_name().to_string_lossy().into_owned();
            let jp = e.path().join("journal.json");
            if jp.is_file() { names.push((sid, jp)); }
        }
    }
    names.sort_by(|a, b| a.0.cmp(&b.0));
    let mut found: Option<(String, PathBuf, Vec<u8>, Value)> = None;
    for (sid, jp) in names {
        let Ok(bytes) = fs::read(&jp) else { continue };
        let Ok(j) = serde_json::from_slice::<Value>(&bytes) else { continue };
        let has = j.get("entries").and_then(Value::as_array)
            .map(|a| a.iter().any(|e| sv(e, "action_id") == aid)).unwrap_or(false);
        if has { found = Some((sid, jp.clone(), bytes, j)); break; }
    }
    let (sid, jpath, _jbytes, j) = found.ok_or_else(|| err_at("NF-AIL-005", "$.source_id", format!("action {aid} 不在任何 agent-sessions/*/journal.json 中")))?;
    let ivs = crate::schema::validate(crate::ai_action::JOURNAL_SCHEMA_NAME, &j);
    if let Some(i) = ivs.first() {
        return Err(err("NF-AIL-006", format!("action journal {sid} 不合 nf-action-journal/1：{} @ {}", i.message, i.path)));
    }
    if sv(&j, "session_id") != sid {
        return Err(err("NF-AIL-006", format!("action journal 目录 {sid} 与 journal.session_id={} 不符", sv(&j, "session_id"))));
    }
    let mut jm = j.as_object().cloned().unwrap_or_default();
    jm.remove("journal_digest");
    jm.remove("updated_at");
    let rec_jd = dg(&Value::Object(jm));
    if rec_jd != sv(&j, "journal_digest") {
        return Err(err("NF-AIL-006", format!("action journal {sid} 的 journal_digest 复算不符（声明 {}，复算 {rec_jd}）：被改", sv(&j, "journal_digest"))));
    }
    let entries = j.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut prev = ZERO_DIGEST.to_string();
    for (i, e) in entries.iter().enumerate() {
        if e.get("seq").and_then(Value::as_u64) != Some(i as u64 + 1) {
            return Err(err("NF-AIL-006", format!("action journal {sid} entries[{i}] seq 断链")));
        }
        if sv(e, "prev_digest") != prev {
            return Err(err("NF-AIL-006", format!("action journal {sid} entries[{i}] prev_digest 链断")));
        }
        let mut em = e.as_object().cloned().unwrap_or_default();
        let declared = em.remove("entry_digest").and_then(|v| v.as_str().map(str::to_string)).unwrap_or_default();
        let actual = dg(&Value::Object(em));
        if actual != declared {
            return Err(err("NF-AIL-006", format!("action journal {sid} entries[{i}] entry_digest 复算不符：被改")));
        }
        prev = declared;
    }
    if sv(&j, "head_digest") != prev {
        return Err(err("NF-AIL-006", format!("action journal {sid} 的 head_digest 与 entry 链不符")));
    }
    let rel: Vec<Value> = entries.iter().filter(|e| sv(e, "action_id") == aid).cloned().collect();
    if rel.is_empty() {
        return Err(err("NF-AIL-005", format!("action {aid} 在 journal {sid} 中没有事件")));
    }
    let preview_entry = rel.iter().find(|e| sv(e, "event") == "preview").cloned()
        .ok_or_else(|| err("NF-AIL-006", format!("action {aid} 缺 preview 事件（无法取得预览快照与 actor）")))?;
    let action_obj = preview_entry.pointer("/payload/action").cloned()
        .ok_or_else(|| err("NF-AIL-006", format!("action {aid} 的 preview 事件缺 payload.action")))?;
    let last = rel.last().cloned().unwrap_or(Value::Null);
    let last_event = sv(&last, "event").to_string();
    if last_event != "apply" {
        return Err(err_at("NF-AIL-009", "$.source_id", format!("action {aid} 最新事件是 {last_event}（只记录已 apply 且当前有效的结果；previewed/undone/rejected 不入账）")));
    }
    if sv(&action_obj, "action_id") != aid {
        return Err(err("NF-AIL-006", format!("action preview payload.action.action_id 与 {aid} 不符")));
    }
    let tpath = pstr(&action_obj, "/target/path").to_string();
    if !safe_object_path(&tpath) {
        return Err(err("NF-AIL-006", format!("action 目标路径不安全或指向制品目录：{tpath:?}")));
    }
    let preview = action_obj.get("preview").cloned().unwrap_or(Value::Null);
    let before_digest = sv(&preview, "before_digest").to_string();
    let after_digest = sv(&preview, "after_digest").to_string();
    let before_text = sv(&preview, "before_text").to_string();
    let after_text = sv(&preview, "after_text").to_string();
    if !valid_hex64(&before_digest) || !valid_hex64(&after_digest) || before_digest == after_digest {
        return Err(err("NF-AIL-006", format!("action {aid} 的 preview before/after_digest 非法或未变化")));
    }
    if sha_bytes(before_text.as_bytes()) != before_digest || sha_bytes(after_text.as_bytes()) != after_digest {
        return Err(err("NF-AIL-006", format!("action {aid} 的 preview before_text/after_text 快照字节摘要与 before/after_digest 不符：快照被改")));
    }
    let ap = last.get("payload").cloned().unwrap_or(Value::Null);
    if sv(&ap, "target_path") != tpath {
        return Err(err("NF-AIL-006", format!("action {aid} apply 事件 target_path 与 preview action.target.path 不符")));
    }
    if sv(&ap, "before_digest") != before_digest || sv(&ap, "after_digest") != after_digest || sv(&ap, "result_digest") != after_digest {
        return Err(err("NF-AIL-006", format!("action {aid} apply 事件 before/after/result digest 与 preview 不符")));
    }
    let provider_id = pstr(&action_obj, "/actor/provider").to_string();
    let model = pstr(&action_obj, "/actor/model").to_string();
    if provider_id.is_empty() || model.is_empty() {
        return Err(err_at("NF-AIL-008", "$.source", format!("action {aid} 的 actor 缺 provider/model：不能伪造")));
    }
    let provider = provider_for(root, &provider_id, "declared")?;
    let kind = sv(&action_obj, "kind").to_string();
    let before_head: String = before_digest.chars().take(16).collect();
    let usage = json!({"prompt_tokens": Value::Null, "completion_tokens": Value::Null, "total_tokens": Value::Null, "cost": Value::Null, "unit": "not_recorded", "source": "not_recorded"});
    let acceptance = json!({"accepted_by": sv(&last, "by"), "accepted_at": sv(&last, "at"), "acceptance_digest": sv(&last, "entry_digest")});
    let source = json!({"kind": "action", "id": aid, "path": format!("agent-sessions/{sid}/journal.json"), "record_digest": rec_jd});
    let subject = json!({"kind": "document", "id": tpath, "path": tpath, "digest_before": before_digest, "digest_after": after_digest});
    let session_s = sid.clone();
    let _ = jpath;
    let rec = json!({
        "at": sv(&last, "at"),
        "subject": subject,
        "provider": provider,
        "model": model,
        "prompt_version": format!("ai-action/1:{kind}:{before_head}"),
        "context_manifest_id": Value::Null,
        "context_digest": Value::Null,
        "task_id": Value::Null,
        "task_digest": Value::Null,
        "usage": usage,
        "output_digest": after_digest,
        "candidate_id": Value::Null,
        "action_ids": [aid],
        "acceptance": acceptance,
        "source": source,
        "debug_session": session_s,
    });
    let mut m = rec.as_object().cloned().unwrap_or_default();
    m.remove("debug_session");
    Ok(m)
}

fn build_action_core(root: &Path, aid: &str) -> Result<Map<String, Value>, CoreError> {
    let core = action_core_from_journal(root, aid)?;
    let tpath = core.get("subject").and_then(|v| v.get("path")).and_then(Value::as_str).unwrap_or("").to_string();
    let after = core.get("output_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let live_path = root.join(&tpath);
    if !live_path.is_file() {
        return Err(err_at("NF-AIL-007", "$.source_id", format!("subject 对象文件不存在：{tpath}")));
    }
    let live_bytes = fs::read(&live_path).map_err(|e| err("NF-AIL-007", format!("读取 subject 对象 {tpath} 失败：{e}")))?;
    let live_sha = sha_bytes(&live_bytes);
    if live_sha != after {
        return Err(err_at("NF-AIL-007", "$.source_id", format!("subject 对象 {tpath} 摘要与 action after 不符（记录 {after}，实际 {live_sha}）：对象被改/有更晚改动，不能入账")));
    }
    Ok(core)
}
fn build_local_run_core(root: &Path, run_id: &str) -> Result<Map<String, Value>, CoreError> {
    if !artifact_id_ok(run_id) {
        return Err(err_at("NF-AIL-001", "$.source_id", format!("local-run id 非法：{run_id:?}")));
    }
    let rel = format!("local-runs/{run_id}.json");
    let p = root.join(&rel);
    if !p.is_file() {
        return Err(err_at("NF-AIL-005", "$.source_id", format!("本地运行记录 {run_id} 不存在：{rel}")));
    }
    let run = read_value(&p, &format!("本地运行记录 {run_id}"), "NF-AIL-005", "NF-AIL-006")?;
    let ivs = crate::schema::validate(crate::local_model::RUN_SCHEMA_NAME, &run);
    if let Some(i) = ivs.first() {
        return Err(err("NF-AIL-006", format!("本地运行记录 {run_id} 不合 nf-local-run/1：{} @ {}", i.message, i.path)));
    }
    let mut rm = run.as_object().cloned().unwrap_or_default();
    rm.remove("run_id"); rm.remove("run_digest"); rm.remove("duration_ms");
    let rec_rd = dg(&Value::Object(rm));
    let want_id = format!("lr_{}", &rec_rd[..16.min(rec_rd.len())]);
    if sv(&run, "run_digest") != rec_rd || sv(&run, "run_id") != want_id || sv(&run, "run_id") != run_id {
        return Err(err("NF-AIL-006", format!("本地运行记录 {run_id} 的 run_digest/run_id 复算不符：被改/改名")));
    }
    if sv(&run, "status") != "accepted" || run.pointer("/validation/valid").and_then(Value::as_bool) != Some(true) {
        return Err(err_at("NF-AIL-009", "$.source_id", format!("本地运行记录 {run_id} 非 accepted/validation 未通过（不入账）")));
    }
    let output = run.get("output").cloned().unwrap_or(Value::Null);
    if dg(&output) != sv(&run, "output_digest") {
        return Err(err("NF-AIL-006", format!("本地运行记录 {run_id} 的 output_digest 与 output 复算不符：被改")));
    }
    let task_id = sv(&run, "task_id").to_string();
    let task_digest = sv(&run, "task_digest").to_string();
    if task_id.is_empty() || task_digest.is_empty() {
        return Err(err_at("NF-AIL-008", "$.source", "本地运行记录缺 task_id/task_digest"));
    }
    let _task = task_verify(root, &task_id, &task_digest)?;
    let call_id = sv(&run, "context_call_id").to_string();
    let context_digest = sv(&run, "context_digest").to_string();
    if call_id.is_empty() || context_digest.is_empty() {
        return Err(err_at("NF-AIL-008", "$.source", "本地运行记录缺 context_call_id/context_digest"));
    }
    let manifest = manifest_verify(root, &call_id, &context_digest, &task_id, &task_digest)?;
    let provider_id = sv(&run, "provider_id").to_string();
    let model = sv(&run, "model").to_string();
    if provider_id.is_empty() || model.is_empty() {
        return Err(err_at("NF-AIL-008", "$.source", "本地运行记录缺 provider_id/model"));
    }
    if !artifact_id_ok(&provider_id) {
        return Err(err("NF-AIL-006", format!("本地 provider id 非法：{provider_id:?}")));
    }
    let cfg_rel = format!("local-providers/{provider_id}.json");
    let cfg_path = root.join(&cfg_rel);
    if !cfg_path.is_file() {
        return Err(err("NF-AIL-005", format!("被引用的本地 provider 配置不存在：{cfg_rel}")));
    }
    let cfg = read_value(&cfg_path, &format!("本地 provider 配置 {provider_id}"), "NF-AIL-005", "NF-AIL-006")?;
    let civs = crate::schema::validate(crate::local_model::PROVIDER_SCHEMA_NAME, &cfg);
    if let Some(i) = civs.first() {
        return Err(err("NF-AIL-006", format!("本地 provider 配置 {provider_id} 不合 nf-local-provider/1：{} @ {}", i.message, i.path)));
    }
    let mut cm = cfg.as_object().cloned().unwrap_or_default();
    cm.remove("config_digest");
    let rec_cd = dg(&Value::Object(cm));
    if rec_cd != sv(&cfg, "config_digest") || sv(&cfg, "config_digest") != sv(&run, "config_digest") || sv(&cfg, "id") != provider_id || sv(&cfg, "model") != model {
        return Err(err("NF-AIL-006", format!("本地 provider 配置 {provider_id} 的 config_digest/id/model 与运行记录不符或被改")));
    }
    let card_id = run.get("provider_card_id").and_then(Value::as_str).map(str::to_string);
    let card_digest = run.get("provider_card_digest").and_then(Value::as_str).map(str::to_string);
    let (provider, card_obj) = match &card_id {
        Some(cid) if !cid.is_empty() => {
            let card = load_card_strict(root, cid, card_digest.as_deref())?;
            if sv(&card, "kind") != "local" || card.get("offline").and_then(Value::as_bool) != Some(true) {
                return Err(err("NF-AIL-006", format!("provider 能力卡 {cid} 不是 kind=local/offline=true")));
            }
            (json!({"id": provider_id, "kind": "local", "card_id": cid, "card_digest": sv(&card, "provider_digest")}), Some(card))
        }
        _ => (json!({"id": provider_id, "kind": "local", "card_id": Value::Null, "card_digest": Value::Null}), None),
    };
    // usage：只采 provider 真实报告的 token；cost 仅在能力卡 usd_per_1k_tokens 且报告 total 时估算为整数微美元。
    let u = run.get("usage").cloned().unwrap_or(Value::Null);
    let pt = u.get("prompt_tokens").and_then(Value::as_u64);
    let ct = u.get("completion_tokens").and_then(Value::as_u64);
    let tt = u.get("total_tokens").and_then(Value::as_u64).or_else(|| match (pt, ct) { (Some(a), Some(b)) => Some(a + b), _ => None });
    let any_tokens = pt.is_some() || ct.is_some() || tt.is_some();
    let card_cost = card_obj.as_ref().and_then(|c| c.get("cost")).cloned();
    let amount = card_cost.as_ref().and_then(|c| c.get("amount")).and_then(Value::as_u64);
    let unit_name = card_cost.as_ref().and_then(|c| c.get("unit")).and_then(Value::as_str).unwrap_or("");
    let cost: Option<u64> = match (tt, amount) {
        (Some(t), Some(a)) if unit_name == "usd_per_1k_tokens" && a <= 1_000_000 => Some(t.saturating_mul(a).saturating_mul(1000)),
        _ => None,
    };
    let (unit, usrc) = if any_tokens && cost.is_some() {
        ("usd_micros", "provider_usage+provider_card_cost")
    } else if any_tokens {
        ("not_recorded", "provider_usage")
    } else {
        ("not_recorded", "not_recorded")
    };
    let usage = json!({
        "prompt_tokens": pt, "completion_tokens": ct, "total_tokens": tt,
        "cost": cost, "unit": unit, "source": usrc,
    });
    let task_rel = format!("slot-tasks/{task_id}.json");
    let task_bytes = fs::read(root.join(&task_rel)).map_err(|e| err("NF-AIL-005", format!("读取槽位任务文件失败：{e}")))?;
    let task_sha = sha_bytes(&task_bytes);
    let subject = json!({"kind": "slot", "id": task_id, "path": task_rel, "digest_before": task_sha, "digest_after": task_sha});
    let rec = json!({
        "at": sv(&run, "at"),
        "subject": subject,
        "provider": provider,
        "model": model,
        "prompt_version": format!("slot-task/1:{task_digest}"),
        "context_manifest_id": sv(&manifest, "id"),
        "context_digest": context_digest,
        "task_id": task_id,
        "task_digest": task_digest,
        "usage": usage,
        "output_digest": sv(&run, "output_digest"),
        "candidate_id": Value::Null,
        "action_ids": Vec::<String>::new(),
        "acceptance": Value::Null,
        "source": {"kind": "local-run", "id": run_id, "path": rel, "record_digest": rec_rd},
    });
    Ok(rec.as_object().cloned().unwrap_or_default())
}

fn build_source_core(root: &Path, kind: &str, id: &str) -> Result<Map<String, Value>, CoreError> {
    match kind {
        "candidate" => build_candidate_core(root, id),
        "action" => build_action_core(root, id),
        "local-run" => build_local_run_core(root, id),
        _ => Err(err_at("NF-AIL-001", "$.source_kind", format!("source_kind 非法：{kind:?}（只允许 candidate|action|local-run）"))),
    }
}

// ================================================================ selection / matching

fn parse_selection(req: &Value) -> Result<Value, CoreError> {
    let mut m = Map::new();
    for k in SELECT_KEYS {
        let raw = match req.get(k) {
            None | Some(Value::Null) => None,
            Some(Value::String(s)) => {
                let t = s.trim();
                if t.is_empty() {
                    return Err(err_at("NF-AIL-001", &format!("$.{k}"), format!("{k} 不能为空字符串")));
                }
                Some(t.to_string())
            }
            Some(_) => return Err(err_at("NF-AIL-001", &format!("$.{k}"), format!("{k} 必须是 string"))),
        };
        if k == "kind" {
            if let Some(s) = &raw {
                if !SUBJECT_KINDS.contains(&s.as_str()) {
                    return Err(err_at("NF-AIL-001", "$.kind", format!("subject kind 非法：{s:?}（只允许 slot|block|card|qa|document）")));
                }
            }
        }
        if k == "digest" {
            if let Some(s) = &raw {
                if !valid_hex64(s) {
                    return Err(err_at("NF-AIL-001", "$.digest", format!("digest 非法：{s:?}（应为 64 位小写 hex）")));
                }
            }
        }
        m.insert(k.to_string(), match raw { Some(s) => Value::String(s), None => Value::Null });
    }
    Ok(Value::Object(m))
}

fn sel_opt<'a>(sel: &'a Value, key: &str) -> Option<&'a str> {
    sel.get(key).and_then(Value::as_str)
}

fn matches_selection(rec: &Value, sel: &Value) -> bool {
    if let Some(k) = sel_opt(sel, "kind") {
        if pstr(rec, "/subject/kind") != k { return false; }
    }
    if let Some(x) = sel_opt(sel, "id") {
        if pstr(rec, "/subject/id") != x { return false; }
    }
    if let Some(x) = sel_opt(sel, "path") {
        if pstr(rec, "/subject/path") != x { return false; }
    }
    if let Some(x) = sel_opt(sel, "path_prefix") {
        if !pstr(rec, "/subject/path").starts_with(x) { return false; }
    }
    if let Some(d) = sel_opt(sel, "digest") {
        let hit = [
            pstr(rec, "/subject/digest_before"), pstr(rec, "/subject/digest_after"),
            sv(rec, "output_digest"), sv(rec, "context_digest"), sv(rec, "record_digest"),
        ].iter().any(|x| *x == d);
        if !hit { return false; }
    }
    if let Some(x) = sel_opt(sel, "task_id") {
        if sv(rec, "task_id") != x { return false; }
    }
    if let Some(x) = sel_opt(sel, "candidate_id") {
        if sv(rec, "candidate_id") != x { return false; }
    }
    if let Some(x) = sel_opt(sel, "action_id") {
        let hit = rec.get("action_ids").and_then(Value::as_array)
            .map(|a| a.iter().any(|v| v.as_str() == Some(x))).unwrap_or(false);
        if !hit { return false; }
    }
    true
}

// ================================================================ ledger verification / loading

fn verify_ledger(ledger: &Value) -> (Vec<Value>, String, String) {
    let mut issues: Vec<Value> = Vec::new();
    if !ledger.is_object() {
        issues.push(issue_json("NF-AIL-004", "$", "ai-ledger 账本必须是 JSON object", "恢复 ai-ledger/ledger.json；不要手改"));
        return (issues, String::new(), ZERO_DIGEST.to_string());
    }
    let ivs = crate::schema::validate(LEDGER_SCHEMA_NAME, ledger);
    for i in &ivs {
        issues.push(issue_json("NF-AIL-004", &i.path, format!("账本不合 nf-ai-ledger/1：{}", i.message), "不要手改 ai-ledger/ledger.json；恢复原账或用 nf ai-ledger verify 查看"));
    }
    let entries = ledger.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut prev = ZERO_DIGEST.to_string();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    for (idx, e) in entries.iter().enumerate() {
        let ep = format!("$.entries[{idx}]");
        let seq = e.get("seq").and_then(Value::as_u64).unwrap_or(0);
        if seq != idx as u64 + 1 {
            issues.push(issue_json("NF-AIL-004", &format!("{ep}.seq"), format!("seq 断链：应为 {}，实际 {seq}", idx + 1), "恢复账本；不要手改 ai-ledger/ledger.json"));
        }
        let pd = sv(e, "prev_digest");
        if pd != prev.as_str() {
            issues.push(issue_json("NF-AIL-004", &format!("{ep}.prev_digest"), format!("prev_digest 不接前一项 entry_digest（期望 {prev}，实际 {pd}）"), "恢复账本原文件；不要重排/删除条目"));
        }
        let rec = e.get("record").cloned().unwrap_or(Value::Null);
        let declared_rd = sv(e, "record_digest").to_string();
        let mut rm = rec.as_object().cloned().unwrap_or_default();
        let inner_rd = rm.remove("record_digest").and_then(|v| v.as_str().map(str::to_string)).unwrap_or_default();
        rm.remove("id");
        let recomputed = dg(&Value::Object(rm));
        if recomputed != declared_rd {
            issues.push(issue_json("NF-AIL-004", &format!("{ep}.record_digest"), format!("record_digest 复算不符（声明 {declared_rd}，复算 {recomputed}）：记录被改"), "恢复账本原文件；被改的账不能 append/export/trace"));
        }
        if inner_rd != recomputed {
            issues.push(issue_json("NF-AIL-004", &format!("{ep}.record.record_digest"), format!("record.record_digest 复算不符（声明 {inner_rd}，复算 {recomputed}）"), "不要手改 ai-ledger/ledger.json"));
        }
        let rid = sv(&rec, "id").to_string();
        let want_id = format!("aip_{}", &recomputed[..16.min(recomputed.len())]);
        if rid != want_id {
            issues.push(issue_json("NF-AIL-004", &format!("{ep}.record.id"), format!("record.id 与 record_digest 不符（声明 {rid}，期望 {want_id}）"), "恢复账本原文件"));
        }
        if rec.get("ledger_seq").and_then(Value::as_u64) != Some(seq) {
            issues.push(issue_json("NF-AIL-004", &format!("{ep}.record.ledger_seq"), "record.ledger_seq 与 entry.seq 不符", "恢复账本原文件"));
        }
        if sv(&rec, "prev_digest") != pd {
            issues.push(issue_json("NF-AIL-004", &format!("{ep}.record.prev_digest"), "record.prev_digest 与 entry.prev_digest 不符", "恢复账本原文件"));
        }
        if !seen.insert(rid.clone()) {
            issues.push(issue_json("NF-AIL-004", &format!("{ep}.record.id"), format!("重复的 record.id {rid}"), "恢复账本原文件"));
        }
        let mut em = e.as_object().cloned().unwrap_or_default();
        let declared_ed = em.remove("entry_digest").and_then(|v| v.as_str().map(str::to_string)).unwrap_or_default();
        let actual_ed = dg(&Value::Object(em));
        if actual_ed != declared_ed {
            issues.push(issue_json("NF-AIL-004", &format!("{ep}.entry_digest"), format!("entry_digest 复算不符（声明 {declared_ed}，复算 {actual_ed}）：条目被改"), "恢复账本原文件"));
        }
        prev = declared_ed;
    }
    if ledger.get("count").and_then(Value::as_u64) != Some(entries.len() as u64) {
        issues.push(issue_json("NF-AIL-004", "$.count", format!("count 与 entries 条数 {} 不符", entries.len()), "恢复账本原文件"));
    }
    if sv(ledger, "head_digest") != prev.as_str() {
        issues.push(issue_json("NF-AIL-004", "$.head_digest", format!("head_digest={} 与末项 entry_digest {prev} 不符", sv(ledger, "head_digest")), "恢复账本原文件"));
    }
    let rec_ld = dg(&json!({"schema": "nf-ai-ledger/1", "entries": entries}));
    if sv(ledger, "ledger_digest") != rec_ld {
        issues.push(issue_json("NF-AIL-004", "$.ledger_digest", format!("ledger_digest 复算不符（声明 {}，复算 {rec_ld}）：账本被改", sv(ledger, "ledger_digest")), "恢复账本原文件；不要手改 ai-ledger/ledger.json"));
    }
    (issues, rec_ld, prev)
}

fn load_ledger_valid(root: &Path) -> Result<Value, CoreError> {
    let p = ledger_path(root);
    if !p.is_file() {
        return Err(err_at("NF-AIL-003", "$.root", format!("AI 运行史料账本不存在：{LEDGER_DIR}/{LEDGER_FILE}；先用 nf ai-ledger append 记一条")));
    }
    let bytes = fs::read(&p).map_err(|e| err("NF-AIL-004", format!("读取 ai-ledger/ledger.json 失败：{e}")))?;
    let v: Value = serde_json::from_slice(&bytes).map_err(|e| err("NF-AIL-004", format!("ai-ledger/ledger.json 不是合法 JSON（被改/损坏）：{e}")))?;
    let (issues, _, _) = verify_ledger(&v);
    if let Some(first) = issues.first() {
        return Err(err("NF-AIL-004", format!("AI 运行史料账本校验失败（{} 个 issue）：{} @ {}；用 nf ai-ledger verify 查看", issues.len(), sv(first, "message"), sv(first, "path"))));
    }
    Ok(v)
}

// ================================================================ trace helpers

fn trace_subject_live(root: &Path, rec: &Value) -> Value {
    let spath = pstr(rec, "/subject/path");
    let after = pstr(rec, "/subject/digest_after");
    if is_simple_rel(spath) && root.join(spath).is_file() {
        match fs::read(root.join(spath)) {
            Ok(bytes) => {
                let actual = sha_bytes(&bytes);
                json!({"exists": true, "path": spath, "digest": actual, "matches_digest_after": actual == after})
            }
            Err(_) => json!({"exists": false, "path": spath, "digest": Value::Null, "matches_digest_after": false}),
        }
    } else {
        json!({"exists": false, "path": spath, "digest": Value::Null, "matches_digest_after": false})
    }
}

fn trace_task(root: &Path, rec: &Value) -> Value {
    let tid = rec.get("task_id").and_then(Value::as_str).unwrap_or("");
    if tid.is_empty() {
        return json!({"status": "not_recorded", "task_id": Value::Null, "task_digest": Value::Null, "path": Value::Null, "actual_digest": Value::Null});
    }
    let td = sv(rec, "task_digest").to_string();
    if !artifact_id_ok(tid) {
        return json!({"status": "mismatch", "task_id": tid, "task_digest": td, "path": Value::Null, "actual_digest": Value::Null});
    }
    let rel = format!("slot-tasks/{tid}.json");
    let p = root.join(&rel);
    if !p.is_file() {
        return json!({"status": "missing", "task_id": tid, "task_digest": td, "path": rel, "actual_digest": Value::Null});
    }
    match fs::read(&p).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()) {
        Some(task) => {
            let actual = task_digest_of(&task);
            let schema_ok = crate::schema::validate(crate::slot_task::TASK_SCHEMA_NAME, &task).is_empty();
            let id_ok = sv(&task, "id") == tid;
            let status = if schema_ok && id_ok && actual == td { "verified" } else { "mismatch" };
            json!({"status": status, "task_id": tid, "task_digest": td, "path": rel, "actual_digest": actual})
        }
        None => json!({"status": "mismatch", "task_id": tid, "task_digest": td, "path": rel, "actual_digest": Value::Null}),
    }
}

fn trace_context(root: &Path, rec: &Value, cand_ctx: Option<String>) -> Value {
    let cmid = rec.get("context_manifest_id").and_then(Value::as_str).unwrap_or("");
    let cd = rec.get("context_digest").and_then(Value::as_str).unwrap_or("");
    if !cmid.is_empty() {
        let dir = root.join("context-manifests");
        let mut found: Option<(String, Value, Vec<u8>)> = None;
        if let Ok(rd) = fs::read_dir(&dir) {
            let mut names: Vec<String> = Vec::new();
            for e in rd.flatten() {
                let n = e.file_name().to_string_lossy().into_owned();
                if !n.starts_with('.') && n.ends_with(".json") { names.push(n); }
            }
            names.sort();
            for n in names {
                let p = dir.join(&n);
                let Ok(b) = fs::read(&p) else { continue };
                let Ok(m) = serde_json::from_slice::<Value>(&b) else { continue };
                if sv(&m, "id") == cmid { found = Some((n, m, b)); break; }
            }
        }
        match found {
            Some((n, m, b)) => {
                let rel = format!("context-manifests/{n}");
                let md = sha_bytes(&b);
                let recomputed = context_digest_of(&m);
                let schema_ok = crate::schema::validate(crate::context_manifest::MANIFEST_SCHEMA_NAME, &m).is_empty();
                let digest_ok = schema_ok && recomputed == cd && sv(&m, "context_digest") == cd
                    && sv(&m, "id") == cmid && sv(&m, "call_id") == n.trim_end_matches(".json");
                let task_ok = m.get("task_id") == rec.get("task_id") && m.get("task_digest") == rec.get("task_digest");
                let ok = digest_ok && task_ok;
                let proof = if ok {
                    format!("V6-48 manifest {rel} 复算 context_digest={recomputed} 与记录一致；id/call_id/task_id/task_digest 一致（context_text 计入摘要）")
                } else {
                    format!("V6-48 manifest {rel} 复算/绑定不符（复算 {recomputed}，记录 {cd}；schema_ok={schema_ok}，task_ok={task_ok}）")
                };
                json!({"status": if ok { "verified" } else { "mismatch" }, "context_manifest_id": cmid, "context_digest": cd,
                    "call_id": sv(&m, "call_id"), "manifest_path": rel, "manifest_digest": md, "digest_matches": ok, "proof": proof})
            }
            None => json!({"status": "missing", "context_manifest_id": cmid, "context_digest": cd, "call_id": Value::Null,
                "manifest_path": Value::Null, "manifest_digest": Value::Null, "digest_matches": false,
                "proof": format!("记录绑定 V6-48 manifest {cmid} 但 context-manifests/ 中未找到；不伪造")}),
        }
    } else if pstr(rec, "/source/kind") == "candidate" {
        match cand_ctx {
            Some(actual) => {
                let ok = actual == cd;
                let proof = if ok {
                    format!("V6-46 candidate origin.context 复算摘要={actual} 与记录 context_digest 一致；V6-46 不生成 V6-48 manifest（不伪造 manifest_id）")
                } else {
                    format!("V6-46 candidate origin.context 复算摘要={actual} 与记录 context_digest={cd} 不符")
                };
                json!({"status": if ok { "no_manifest" } else { "mismatch" }, "context_manifest_id": Value::Null, "context_digest": cd,
                    "call_id": Value::Null, "manifest_path": Value::Null, "manifest_digest": Value::Null, "digest_matches": ok, "proof": proof})
            }
            None => json!({"status": "missing", "context_manifest_id": Value::Null, "context_digest": cd, "call_id": Value::Null,
                "manifest_path": Value::Null, "manifest_digest": Value::Null, "digest_matches": false,
                "proof": "V6-46 候选来源记录不可用，无法复算 origin.context 摘要"}),
        }
    } else {
        json!({"status": "not_recorded", "context_manifest_id": Value::Null,
            "context_digest": if cd.is_empty() { Value::Null } else { json!(cd) }, "call_id": Value::Null,
            "manifest_path": Value::Null, "manifest_digest": Value::Null, "digest_matches": false,
            "proof": "V6-47 action journal 未记录上下文摘要/上下文清单；不伪造 manifest"})
    }
}

fn trace_provider(root: &Path, rec: &Value) -> Value {
    let pid = pstr(rec, "/provider/id");
    let kind = pstr(rec, "/provider/kind");
    let cd = rec.pointer("/provider/card_digest").and_then(Value::as_str).unwrap_or("");
    let cid = rec.pointer("/provider/card_id").and_then(Value::as_str).unwrap_or("");
    if cd.is_empty() {
        return json!({"status": "no_card", "provider_id": pid, "kind": kind,
            "card_id": if cid.is_empty() { Value::Null } else { json!(cid) }, "card_digest": Value::Null,
            "path": Value::Null, "actual_digest": Value::Null});
    }
    if !artifact_id_ok(cid) {
        return json!({"status": "mismatch", "provider_id": pid, "kind": kind, "card_id": cid, "card_digest": cd, "path": Value::Null, "actual_digest": Value::Null});
    }
    let rel = format!("provider-cards/{cid}.json");
    let p = root.join(&rel);
    if !p.is_file() {
        return json!({"status": "missing", "provider_id": pid, "kind": kind, "card_id": cid, "card_digest": cd, "path": rel, "actual_digest": Value::Null});
    }
    match fs::read(&p).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()) {
        Some(card) => {
            let ivs = crate::schema::validate(crate::provider_capability::CARD_SCHEMA_NAME, &card);
            let mut m = card.as_object().cloned().unwrap_or_default();
            m.remove("provider_digest");
            let actual = dg(&Value::Object(m));
            let ok = ivs.is_empty() && actual == cd;
            json!({"status": if ok { "verified" } else { "mismatch" }, "provider_id": pid, "kind": kind,
                "card_id": cid, "card_digest": cd, "path": rel, "actual_digest": actual})
        }
        None => json!({"status": "mismatch", "provider_id": pid, "kind": kind, "card_id": cid, "card_digest": cd, "path": rel, "actual_digest": Value::Null}),
    }
}

fn trace_candidate(root: &Path, rec: &Value, cid: &str) -> (Value, &'static str, Option<String>) {
    match find_candidate(root, cid) {
        Ok((bname, batch, _item, acc)) => {
            let ok = sv(&acc, "acceptance_digest") == pstr(rec, "/acceptance/acceptance_digest")
                && sv(&acc, "applied_digest") == pstr(rec, "/subject/digest_after")
                && pstr(&acc, "/target/baseline_digest") == pstr(rec, "/subject/digest_before")
                && pstr(&acc, "/target/path") == pstr(rec, "/subject/path")
                && sv(&acc, "output_digest") == sv(rec, "output_digest")
                && sv(&acc, "by") == pstr(rec, "/acceptance/accepted_by");
            let origin = batch.get("origin").cloned().unwrap_or(Value::Null);
            let model_obj = origin.get("model").cloned().unwrap_or(Value::Null);
            let prov_id = { let mp = pstr(&model_obj, "/provider"); if !mp.is_empty() { mp.to_string() } else { sv(&origin, "provider").to_string() } };
            let expected_model = { let mn = pstr(&model_obj, "/name"); if !mn.is_empty() { mn.to_string() } else { pstr(&model_obj, "/id").to_string() } };
            let expected_provider = if prov_id.is_empty() { Value::Null } else { provider_for(root, &prov_id, "declared").unwrap_or(Value::Null) };
            let core_ok = sv(rec, "model") == expected_model
                && sv(rec, "prompt_version") == format!("candidate-origin/1:{}", sv(&acc, "origin_digest"))
                && rec.get("provider") == Some(&expected_provider)
                && sv(rec, "output_digest") == sv(&acc, "output_digest")
                && rec.get("context_digest").and_then(Value::as_str) == origin.get("context_digest").and_then(Value::as_str);
            let status: &'static str = if ok && core_ok { "verified" } else { "mismatch" };
            let ctx = batch.pointer("/origin/context").map(dg);
            let v = json!({"status": status, "candidate_id": cid, "batch_id": sv(&batch, "batch_id"),
                "acceptance_id": sv(&acc, "acceptance_id"), "accepted_by": sv(&acc, "by"),
                "accepted_at": sv(&acc, "accepted_at"), "path": format!("candidates/batches/{bname}")});
            (v, status, ctx)
        }
        Err(e) => {
            let status: &'static str = if e.code == "NF-AIL-005" { "missing" } else { "mismatch" };
            let v = json!({"status": status, "candidate_id": cid, "batch_id": Value::Null, "acceptance_id": Value::Null,
                "accepted_by": Value::Null, "accepted_at": Value::Null, "path": Value::Null});
            (v, status, None)
        }
    }
}

fn trace_action(root: &Path, rec: &Value, aid: &str) -> (Value, &'static str) {
    match action_core_from_journal(root, aid) {
        Ok(core) => {
            let core_v = Value::Object(core);
            let acc_d = core_v.pointer("/acceptance/acceptance_digest").and_then(Value::as_str).unwrap_or("");
            let acc_by = core_v.pointer("/acceptance/accepted_by").and_then(Value::as_str).unwrap_or("");
            let acc_at = core_v.pointer("/acceptance/accepted_at").and_then(Value::as_str).unwrap_or("");
            let out_d = core_v.get("output_digest").and_then(Value::as_str).unwrap_or("");
            let before = core_v.pointer("/subject/digest_before").and_then(Value::as_str).unwrap_or("");
            let ok = acc_d == pstr(rec, "/acceptance/acceptance_digest")
                && acc_by == pstr(rec, "/acceptance/accepted_by")
                && out_d == pstr(rec, "/subject/digest_after")
                && before == pstr(rec, "/subject/digest_before")
                && pstr(&core_v, "/source/id") == aid
                && core_v.get("model") == rec.get("model")
                && core_v.get("prompt_version") == rec.get("prompt_version")
                && core_v.get("provider") == rec.get("provider");
            let status: &'static str = if ok { "verified" } else { "mismatch" };
            let v = json!({"status": status, "action_id": aid, "applied_by": acc_by, "applied_at": acc_at,
                "result_digest": out_d, "path": pstr(&core_v, "/source/path")});
            (v, status)
        }
        Err(e) => {
            let status: &'static str = if e.code == "NF-AIL-005" { "missing" } else { "mismatch" };
            let v = json!({"status": status, "action_id": aid, "applied_by": Value::Null, "applied_at": Value::Null,
                "result_digest": Value::Null, "path": Value::Null});
            (v, status)
        }
    }
}

fn trace_item(root: &Path, ledger: &Value, entry: &Value) -> Value {
    let rec = entry.get("record").cloned().unwrap_or(Value::Null);
    let cid = sv(&rec, "candidate_id").to_string();
    let aids: Vec<String> = rec.get("action_ids").and_then(Value::as_array)
        .map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
    let (cand_val, cand_status, cand_ctx) = if !cid.is_empty() {
        let (v, s, c) = trace_candidate(root, &rec, &cid);
        (v, Some(s), c)
    } else {
        (Value::Null, None, None)
    };
    let (act_val, act_status) = if let Some(aid) = aids.first() {
        let (v, s) = trace_action(root, &rec, aid);
        (v, Some(s))
    } else {
        (Value::Null, None)
    };
    let acceptance = if rec.get("acceptance").map(|v| v.is_null()).unwrap_or(true) {
        Value::Null
    } else {
        let (source, status): (&str, &str) = if !cid.is_empty() {
            ("candidate_acceptance", cand_status.unwrap_or("missing"))
        } else {
            ("action_apply_entry", act_status.unwrap_or("missing"))
        };
        json!({
            "status": status,
            "accepted_by": rec.pointer("/acceptance/accepted_by").and_then(Value::as_str).map(|s| json!(s)).unwrap_or(Value::Null),
            "accepted_at": rec.pointer("/acceptance/accepted_at").and_then(Value::as_str).map(|s| json!(s)).unwrap_or(Value::Null),
            "acceptance_digest": rec.pointer("/acceptance/acceptance_digest").and_then(Value::as_str).map(|s| json!(s)).unwrap_or(Value::Null),
            "source": source,
        })
    };
    let mut item = json!({
        "record_id": sv(&rec, "id"),
        "record": rec,
        "ledger": {
            "seq": entry.get("seq").cloned().unwrap_or(json!(0)),
            "prev_digest": sv(entry, "prev_digest"), "record_digest": sv(entry, "record_digest"),
            "entry_digest": sv(entry, "entry_digest"), "ledger_digest": sv(ledger, "ledger_digest"),
            "head_digest": sv(ledger, "head_digest"), "verified": true,
        },
        "subject_live": trace_subject_live(root, &rec),
        "task": trace_task(root, &rec),
        "context": trace_context(root, &rec, cand_ctx),
        "provider": trace_provider(root, &rec),
        "candidate": cand_val,
        "action": act_val,
        "acceptance": acceptance,
    });
    let td = dg(&item);
    item.as_object_mut().unwrap().insert("trace_digest".into(), json!(td));
    item
}

// ================================================================ CSV helpers

fn jstr(v: Option<&Value>) -> String {
    match v {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(s)) => s.clone(),
        Some(other) => other.to_string(),
    }
}

fn csv_raw(rec: &Value, col: &str) -> String {
    match col {
        "seq" => jstr(rec.get("ledger_seq")),
        "record_id" => jstr(rec.get("id")),
        "at" => jstr(rec.get("at")),
        "subject_kind" => pstr(rec, "/subject/kind").to_string(),
        "subject_id" => pstr(rec, "/subject/id").to_string(),
        "subject_path" => pstr(rec, "/subject/path").to_string(),
        "digest_before" => pstr(rec, "/subject/digest_before").to_string(),
        "digest_after" => pstr(rec, "/subject/digest_after").to_string(),
        "provider_id" => pstr(rec, "/provider/id").to_string(),
        "provider_kind" => pstr(rec, "/provider/kind").to_string(),
        "provider_card_id" => jstr(rec.pointer("/provider/card_id")),
        "provider_card_digest" => jstr(rec.pointer("/provider/card_digest")),
        "model" => jstr(rec.get("model")),
        "prompt_version" => jstr(rec.get("prompt_version")),
        "task_id" => jstr(rec.get("task_id")),
        "task_digest" => jstr(rec.get("task_digest")),
        "context_manifest_id" => jstr(rec.get("context_manifest_id")),
        "context_digest" => jstr(rec.get("context_digest")),
        "usage_prompt_tokens" => jstr(rec.pointer("/usage/prompt_tokens")),
        "usage_completion_tokens" => jstr(rec.pointer("/usage/completion_tokens")),
        "usage_total_tokens" => jstr(rec.pointer("/usage/total_tokens")),
        "usage_cost" => jstr(rec.pointer("/usage/cost")),
        "usage_unit" => jstr(rec.pointer("/usage/unit")),
        "usage_source" => jstr(rec.pointer("/usage/source")),
        "output_digest" => jstr(rec.get("output_digest")),
        "candidate_id" => jstr(rec.get("candidate_id")),
        "action_ids" => rec.get("action_ids").and_then(Value::as_array)
            .map(|a| a.iter().filter_map(Value::as_str).collect::<Vec<_>>().join(";")).unwrap_or_default(),
        "accepted_by" => jstr(rec.pointer("/acceptance/accepted_by")),
        "accepted_at" => jstr(rec.pointer("/acceptance/accepted_at")),
        "acceptance_digest" => jstr(rec.pointer("/acceptance/acceptance_digest")),
        "source_kind" => pstr(rec, "/source/kind").to_string(),
        "source_id" => pstr(rec, "/source/id").to_string(),
        "source_path" => pstr(rec, "/source/path").to_string(),
        "record_digest" => jstr(rec.get("record_digest")),
        "ledger_seq" => jstr(rec.get("ledger_seq")),
        "prev_digest" => jstr(rec.get("prev_digest")),
        _ => String::new(),
    }
}

fn csv_escape(s: &str) -> String {
    if s.contains(',') || s.contains('"') || s.contains('\n') || s.contains('\r') {
        format!("\"{}\"", s.replace('"', "\"\""))
    } else {
        s.to_string()
    }
}

fn csv_row(rec: &Value) -> String {
    CSV_HEADER.iter().map(|c| csv_escape(&csv_raw(rec, c))).collect::<Vec<_>>().join(",")
}

// ================================================================ ops

pub fn ai_ledger_append_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-AIL-001", "ai-ledger-append 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let (by, at, reason) = check_gate(req, "ai-ledger-append", "NF-AIL-030", "NF-AIL-031")?;
    let sk = req.get("source_kind").and_then(Value::as_str).map(str::trim).unwrap_or("");
    let sid = req.get("source_id").and_then(Value::as_str).map(str::trim).unwrap_or("");
    if sk.is_empty() || sid.is_empty() {
        return Err(err_at("NF-AIL-001", "$.source_kind", "缺必填字段 source_kind / source_id（source_kind=candidate|action|local-run）"));
    }
    let mut core = build_source_core(&root, sk, sid)?;
    core.insert("schema".into(), json!("nf-ai-provenance/1"));
    let lp = ledger_path(&root);
    let ledger = if lp.is_file() { load_ledger_valid(&root)? } else { empty_ledger() };
    let entries = ledger.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
    let source = core.get("source").cloned().unwrap_or(Value::Null);
    let source_kind = sv(&source, "kind").to_string();
    let source_id = sv(&source, "id").to_string();
    for (i, e) in entries.iter().enumerate() {
        let rec = e.get("record").cloned().unwrap_or(Value::Null);
        if pstr(&rec, "/source/kind") == source_kind && pstr(&rec, "/source/id") == source_id {
            let mut stripped = rec.as_object().cloned().unwrap_or_default();
            for k in ["id", "record_digest", "ledger_seq", "prev_digest"] { stripped.remove(k); }
            if Value::Object(stripped) != Value::Object(core.clone()) {
                return Err(err("NF-AIL-013", format!("同一来源 {source_kind}:{source_id} 已有史料记录但内容不同：拒绝重复/矛盾记账（旧记录保留）")));
            }
            let count = entries.len();
            let ld = sv(&ledger, "ledger_digest").to_string();
            let hd = sv(&ledger, "head_digest").to_string();
            let mut receipt = json!({
                "schema": "nf-ai-ledger-append/1", "ok": true, "already": true, "added": false,
                "seq": e.get("seq").cloned().unwrap_or(json!(0)), "record_id": sv(&rec, "id"),
                "record_digest": sv(&rec, "record_digest"), "entry_digest": sv(e, "entry_digest"),
                "record": rec, "count": count, "ledger_digest": ld, "head_digest": hd,
                "at": at, "by": by, "reason": reason,
            });
            let ad = dg(&receipt);
            receipt.as_object_mut().unwrap().insert("append_digest".into(), json!(ad));
            self_check(APPEND_SCHEMA_NAME, &receipt)?;
            let _ = i;
            return Ok((0, receipt));
        }
    }
    let seq = entries.len() as u64 + 1;
    let prev = sv(&ledger, "head_digest").to_string();
    let mut rec_map = core.clone();
    rec_map.insert("ledger_seq".into(), json!(seq));
    rec_map.insert("prev_digest".into(), json!(prev));
    let rd = dg(&Value::Object(rec_map.clone()));
    let rid = format!("aip_{}", &rd[..16.min(rd.len())]);
    rec_map.insert("id".into(), json!(rid));
    rec_map.insert("record_digest".into(), json!(rd));
    let record = Value::Object(rec_map);
    let r_ivs = crate::schema::validate(RECORD_SCHEMA_NAME, &record);
    if let Some(i) = r_ivs.first() {
        return Err(err("NF-AIL-040", format!("内部史料记录 schema 自检失败：{} @ {}", i.message, i.path)));
    }
    let entry_minus = json!({"seq": seq, "prev_digest": prev, "record_digest": rd, "record": record});
    let ed = dg(&entry_minus);
    let mut entry = entry_minus.as_object().cloned().unwrap_or_default();
    entry.insert("entry_digest".into(), json!(ed));
    let mut new_entries = entries.clone();
    new_entries.push(Value::Object(entry));
    let count = new_entries.len();
    let ld = dg(&json!({"schema": "nf-ai-ledger/1", "entries": new_entries}));
    let new_ledger = json!({"schema": "nf-ai-ledger/1", "entries": new_entries, "count": count, "head_digest": ed, "ledger_digest": ld});
    let (vissues, _, _) = verify_ledger(&new_ledger);
    if let Some(first) = vissues.first() {
        return Err(err("NF-AIL-040", format!("内部账本自检失败：{}", sv(first, "message"))));
    }
    self_check(LEDGER_SCHEMA_NAME, &new_ledger)?;
    atomic_write_json(&lp, &new_ledger, "NF-AIL-010")?;
    let mut receipt = json!({
        "schema": "nf-ai-ledger-append/1", "ok": true, "already": false, "added": true,
        "seq": seq, "record_id": rid, "record_digest": rd, "entry_digest": ed,
        "record": record, "count": count, "ledger_digest": ld, "head_digest": ed,
        "at": at, "by": by, "reason": reason,
    });
    let ad = dg(&receipt);
    receipt.as_object_mut().unwrap().insert("append_digest".into(), json!(ad));
    self_check(APPEND_SCHEMA_NAME, &receipt)?;
    Ok((0, receipt))
}

pub fn ai_ledger_history_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-AIL-001", "ai-ledger-history 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let selection = parse_selection(req)?;
    let ledger = load_ledger_valid(&root)?;
    let entries = ledger.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
    let total = entries.len();
    let mut matched: Vec<(String, u64, Value)> = Vec::new();
    for e in &entries {
        let rec = e.get("record").cloned().unwrap_or(Value::Null);
        if matches_selection(&rec, &selection) {
            matched.push((sv(&rec, "at").to_string(), rec.get("ledger_seq").and_then(Value::as_u64).unwrap_or(0), rec));
        }
    }
    matched.sort_by(|a, b| a.0.cmp(&b.0).then(a.1.cmp(&b.1)));
    let records: Vec<Value> = matched.into_iter().map(|x| x.2).collect();
    let count = records.len();
    let ledger_digest = sv(&ledger, "ledger_digest").to_string();
    let head_digest = sv(&ledger, "head_digest").to_string();
    let list_digest = dg(&json!({"selection": &selection, "total": total, "count": count, "records": &records, "ledger_digest": &ledger_digest, "head_digest": &head_digest}));
    let out = json!({
        "schema": "nf-ai-history/1", "selection": &selection, "total": total, "count": count,
        "records": records, "ledger_digest": ledger_digest, "head_digest": head_digest, "list_digest": list_digest,
    });
    self_check(HISTORY_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

pub fn ai_ledger_trace_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-AIL-001", "ai-ledger-trace 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let selection = parse_selection(req)?;
    let rid_opt: Option<String> = match req.get("record_id") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if !s.trim().is_empty() => Some(s.trim().to_string()),
        Some(Value::String(_)) => return Err(err_at("NF-AIL-001", "$.record_id", "record_id 不能为空字符串")),
        Some(_) => return Err(err_at("NF-AIL-001", "$.record_id", "record_id 必须是 string")),
    };
    let mut sel_full = selection.as_object().cloned().unwrap_or_default();
    sel_full.insert("record_id".into(), match &rid_opt { Some(s) => json!(s), None => Value::Null });
    let selection_full = Value::Object(sel_full);
    let ledger = load_ledger_valid(&root)?;
    let entries = ledger.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut chosen: Vec<(String, u64, Value)> = Vec::new();
    for e in &entries {
        let rec = e.get("record").cloned().unwrap_or(Value::Null);
        let hit = match &rid_opt {
            Some(rid) => sv(&rec, "id") == rid.as_str() || sv(&rec, "record_digest") == rid.as_str(),
            None => matches_selection(&rec, &selection),
        };
        if hit {
            chosen.push((sv(&rec, "at").to_string(), rec.get("ledger_seq").and_then(Value::as_u64).unwrap_or(0), e.clone()));
        }
    }
    if chosen.is_empty() {
        let msg = match &rid_opt {
            Some(rid) => format!("账本中没有 record_id/record_digest={rid} 的记录"),
            None => "没有史料记录匹配给定过滤条件（先 append 或用 nf ai-ledger history 核对）".to_string(),
        };
        return Err(err_at("NF-AIL-011", "$.record_id", msg));
    }
    chosen.sort_by(|a, b| a.0.cmp(&b.0).then(a.1.cmp(&b.1)));
    let items: Vec<Value> = chosen.iter().map(|(_, _, e)| trace_item(&root, &ledger, e)).collect();
    let count = items.len();
    let ledger_digest = sv(&ledger, "ledger_digest").to_string();
    let head_digest = sv(&ledger, "head_digest").to_string();
    let trace_digest = dg(&json!({"selection": &selection_full, "count": count, "items": &items, "ledger_digest": &ledger_digest, "head_digest": &head_digest}));
    let out = json!({
        "schema": "nf-ai-trace/1", "selection": selection_full, "count": count, "items": items,
        "ledger_digest": ledger_digest, "head_digest": head_digest, "trace_digest": trace_digest,
    });
    self_check(TRACE_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

pub fn ai_ledger_verify_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-AIL-001", "ai-ledger-verify 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let p = ledger_path(&root);
    if !p.is_file() {
        return Err(err_at("NF-AIL-003", "$.root", format!("AI 运行史料账本不存在：{LEDGER_DIR}/{LEDGER_FILE}；先用 nf ai-ledger append 记一条")));
    }
    let bytes = fs::read(&p).map_err(|e| err("NF-AIL-004", format!("读取 ai-ledger/ledger.json 失败：{e}")))?;
    let parsed: Result<Value, _> = serde_json::from_slice(&bytes);
    let (issues, rec_ld, rec_head, declared_ld, declared_head, count) = match parsed {
        Ok(v) => {
            let (issues, rec_ld, rec_head) = verify_ledger(&v);
            let dl = v.get("ledger_digest").and_then(Value::as_str).map(|s| json!(s)).unwrap_or(Value::Null);
            let dh = v.get("head_digest").and_then(Value::as_str).map(|s| json!(s)).unwrap_or(Value::Null);
            let c = v.get("count").and_then(Value::as_u64).unwrap_or(0);
            (issues, rec_ld, rec_head, dl, dh, c)
        }
        Err(e) => {
            let issues = vec![issue_json("NF-AIL-004", "$", format!("ai-ledger/ledger.json 不是合法 JSON（被改/损坏）：{e}"), "恢复账本原文件；不要手改 ai-ledger/ledger.json")];
            (issues, String::new(), ZERO_DIGEST.to_string(), Value::Null, Value::Null, 0u64)
        }
    };
    let ok = issues.is_empty();
    let ld_field = if rec_ld.is_empty() { Value::Null } else { json!(rec_ld) };
    let hd_field = if rec_head.is_empty() { Value::Null } else { json!(rec_head) };
    let mut report = json!({
        "schema": "nf-ai-ledger-verify/1", "ok": ok, "count": count,
        "ledger_digest": declared_ld, "recomputed_ledger_digest": ld_field,
        "head_digest": declared_head, "recomputed_head_digest": hd_field,
        "issues": issues,
    });
    let vd = dg(&report);
    report.as_object_mut().unwrap().insert("verify_digest".into(), json!(vd));
    self_check(VERIFY_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

pub fn ai_ledger_export_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-AIL-001", "ai-ledger-export 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let (by, at, reason) = check_gate(req, "ai-ledger-export", "NF-AIL-032", "NF-AIL-033")?;
    let format = req.get("format").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if format != "json" && format != "csv" {
        return Err(err_at("NF-AIL-001", "$.format", format!("format 非法：{format:?}（只允许 json|csv）")));
    }
    let out_raw = req.get("out").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-AIL-001", "$.out", "缺必填字段 out（导出文件路径）"))?
        .to_string();
    let selection = parse_selection(req)?;
    let ledger = load_ledger_valid(&root)?;
    let entries = ledger.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut matched: Vec<(String, u64, Value)> = Vec::new();
    for e in &entries {
        let rec = e.get("record").cloned().unwrap_or(Value::Null);
        if matches_selection(&rec, &selection) {
            matched.push((sv(&rec, "at").to_string(), rec.get("ledger_seq").and_then(Value::as_u64).unwrap_or(0), rec));
        }
    }
    matched.sort_by(|a, b| a.0.cmp(&b.0).then(a.1.cmp(&b.1)));
    let records: Vec<Value> = matched.into_iter().map(|x| x.2).collect();
    let count = records.len();
    let record_digests: Vec<String> = records.iter().map(|r| sv(r, "record_digest").to_string()).collect();
    let ledger_digest = sv(&ledger, "ledger_digest").to_string();
    let head_digest = sv(&ledger, "head_digest").to_string();
    let export_digest = dg(&json!({"count": count, "record_digests": &record_digests, "ledger_digest": &ledger_digest, "head_digest": &head_digest, "filters": &selection}));
    let out_slash = out_raw.replace('\\', "/");
    let out_path = PathBuf::from(&out_slash);
    let out_norm = normalize_abs(&out_path);
    let root_norm = normalize_abs(&root);
    if let Ok(rel) = out_norm.strip_prefix(&root_norm) {
        if let Some(first) = rel.components().next() {
            let first_s = first.as_os_str().to_string_lossy().to_string();
            if PROTECTED_DIRS.contains(&first_s.as_str()) {
                return Err(err_at("NF-AIL-012", "$.out", format!("导出路径落入受保护制品目录 {first_s}/：不改原对象；把 --out 指到制品目录之外")));
            }
        }
    }
    if out_norm.is_dir() {
        return Err(err_at("NF-AIL-012", "$.out", format!("导出路径是目录：{out_raw}")));
    }
    let sidecar_display = format!("{out_slash}.manifest.json");
    let sidecar_path = PathBuf::from(&sidecar_display);
    let main_bytes: Vec<u8> = if format == "json" {
        let doc = json!({
            "schema": "nf-ai-ledger-export/1", "format": "json", "filters": &selection,
            "count": count, "records": records, "ledger_digest": ledger_digest,
            "head_digest": head_digest, "export_digest": export_digest,
        });
        self_check(EXPORT_SCHEMA_NAME, &doc)?;
        canonical_string_allow_float(&doc).into_bytes()
    } else {
        let mut text = String::new();
        text.push_str(&CSV_HEADER.join(","));
        text.push('\n');
        for r in &records {
            text.push_str(&csv_row(r));
            text.push('\n');
        }
        text.into_bytes()
    };
    let file_sha = sha_bytes(&main_bytes);
    let mut manifest = json!({
        "schema": "nf-ai-ledger-export-manifest/1", "format": format,
        "file": out_slash, "manifest_file": sidecar_display, "file_sha256": file_sha,
        "count": count, "record_digests": record_digests, "filters": &selection,
        "ledger_digest": ledger_digest, "head_digest": head_digest, "export_digest": export_digest,
        "by": by, "at": at, "reason": reason,
    });
    let md = dg(&manifest);
    manifest.as_object_mut().unwrap().insert("manifest_digest".into(), json!(md));
    self_check(EXPORT_MANIFEST_SCHEMA_NAME, &manifest)?;
    atomic_write_bytes(&out_path, &main_bytes, "NF-AIL-012")?;
    let side_bytes = canonical_string_allow_float(&manifest).into_bytes();
    atomic_write_bytes(&sidecar_path, &side_bytes, "NF-AIL-012")?;
    Ok((0, manifest))
}
