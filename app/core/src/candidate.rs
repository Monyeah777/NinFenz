//! V6-46 候选区与真源隔离（nf-candidate-batch/1 · nf-candidate-item/1 · nf-candidate-acceptance/1）。
//!
//! - 候选区与真源物理隔离：所有候选只写 <root>/candidates/（batches/ + acceptances/），submit/reject/revise/discard
//!   永不写 target；只有 candidate-accept（confirm+reason、baseline 仍匹配、task/输出校验通过）才把 output.text
//!   原子应用到 target 并写 candidates/acceptances/<candidate_id>.json 接受记录。
//! - 一个候选批次绑定一个 root 内相对文本目标（target）+ baseline_digest（target 原始字节 sha256）+ baseline_text 快照
//!   + task_id?（V6-45 nf-slot-task 合同，用于 output schema/constraints/acceptance 复核）+ origin
//!   {actor, model{provider,name,id,note}, provider, context_digest, context?, input_refs[], session}。
//! - 候选 item：output（对象，output.text 为替换 target 的正文）、output_digest=sha256(canonical(output))、
//!   after_digest=sha256(output.text 原始字节)、diff（V6-43 同形态 Myers 行级 diff + before_digest/after_digest/changed）、
//!   validation、revision/history（revise 留历史）、status pending|accepted|rejected|needs_revision|discarded、item_digest。
//! - 生命周期：submit→pending；accept 无效→rejected（零写 target）；reject→rejected；revise（带 output）→revision+1 归档历史→pending；
//!   revise（不带 output）→needs_revision；discard 整批把 pending/needs_revision 一次置 discarded，accepted/rejected 保留。
//! - 完整性：item_digest=sha256(canonical(item 去掉 item_digest))；batch_digest=sha256(canonical(batch 去掉 batch_digest))；
//!   batch_id="cb_"+sha256(canonical(seed))[:16]（seed 用初始 output 摘要，revise 不变）；candidate_id="cd_"+hash(batch_id#index)[:16]；
//!   acceptance_digest=sha256(canonical(record 去掉 acceptance_id/acceptance_digest/accepted_at/by/reason))；
//!   acceptance_id="ca_"+acceptance_digest[:16]。被改→NF-CAND-007/008/040；baseline 过期→NF-CAND-020。
//! - 所有写 op 在 MCP 侧走统一 consent + edit grant；核心内 accept 必须 confirm=true 且 reason 非空。

use crate::canonical::{canonical_string_allow_float, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const BATCH_SCHEMA_NAME: &str = "nf-candidate-batch";
pub const ITEM_SCHEMA_NAME: &str = "nf-candidate-item";
pub const ACCEPTANCE_SCHEMA_NAME: &str = "nf-candidate-acceptance";
pub const OPERATION_SCHEMA_NAME: &str = "nf-candidate-operation";
pub const SHOW_SCHEMA_NAME: &str = "nf-candidate-show";
pub const LIST_SCHEMA_NAME: &str = "nf-candidate-list";
pub const DIFF_SCHEMA_NAME: &str = "nf-candidate-diff";
pub const VERIFY_SCHEMA_NAME: &str = "nf-candidate-verify";

pub const CANDIDATES_DIR: &str = "candidates";
pub const MAX_TARGET_BYTES: usize = 262144;
pub const MAX_OUTPUTS: usize = 16;
const DIFF_CONTEXT: usize = 3;
const ORIGIN_KEYS: [&str; 7] = ["actor", "provider", "model", "context_digest", "context", "input_refs", "session"];
const MODEL_KEYS: [&str; 4] = ["provider", "name", "id", "note"];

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

fn issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "severity": "error", "path": path, "message": message.into(), "fix": fix.into()})
}

fn proper_prefix(s: &str, prefix: &str, len: usize) -> bool {
    s.len() == len && s.starts_with(prefix) && s[prefix.len()..].bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))
}

fn valid_batch_id(s: &str) -> bool {
    proper_prefix(s, "cb_", 19)
}

fn valid_candidate_id(s: &str) -> bool {
    proper_prefix(s, "cd_", 19)
}

fn valid_task_id(s: &str) -> bool {
    proper_prefix(s, "st_", 19)
}

fn hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))
}

fn self_check(name: &str, value: &Value) -> Result<(), CoreError> {
    if let Some(i) = validate(name, value).into_iter().next() {
        return Err(err_at("NF-CAND-032", &i.path, format!("{name} 回执/响应自检失败：{}", i.message)));
    }
    Ok(())
}

fn read_json(path: &Path) -> Option<Value> {
    fs::read(path).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok())
}

fn atomic_write_bytes(path: &Path, bytes: &[u8], code: &str) -> Result<(), CoreError> {
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err(code, format!("创建目录失败（{}）：{e}", dir.display())));
    }
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-cand-{}-{nanos}", std::process::id()));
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

fn write_json(path: &Path, value: &Value) -> Result<(), CoreError> {
    let bytes = canonical_string_allow_float(value).into_bytes();
    atomic_write_bytes(path, &bytes, "NF-CAND-032")
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    match req.get("root") {
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() {
                Err(err_at("NF-CAND-001", "$.root", "root 不能为空字符串"))
            } else {
                Ok(PathBuf::from(t.replace('\\', "/")))
            }
        }
        Some(_) => Err(err_at("NF-CAND-001", "$.root", "root 必须是 string")),
        None => Err(err_at("NF-CAND-001", "$.root", "缺必填字段 root（数据根）")),
    }
}

fn opt_str_trim(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() { Ok(None) } else { Ok(Some(t.to_string())) }
        }
        Some(_) => Err(err_at("NF-CAND-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn need_str(req: &Value, key: &str) -> Result<String, CoreError> {
    match req.get(key) {
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() { Err(err_at("NF-CAND-001", &format!("$.{key}"), format!("{key} 不能为空"))) } else { Ok(t.to_string()) }
        }
        Some(_) => Err(err_at("NF-CAND-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
        None => Err(err_at("NF-CAND-001", &format!("$.{key}"), format!("缺必填字段 {key}"))),
    }
}

// ================================================================ target snapshot

fn normalize_target(raw: &str) -> Result<String, CoreError> {
    let t = raw.trim().replace('\\', "/");
    if t.is_empty() {
        return Err(err_at("NF-CAND-001", "$.target", "target 不能为空"));
    }
    if t.starts_with('/') || t.contains(':') {
        return Err(err_at("NF-CAND-003", "$.target", format!("target 必须是 root 内相对路径（无盘符/绝对路径）：{raw}")));
    }
    let mut parts: Vec<String> = Vec::new();
    for c in t.split('/') {
        if c.is_empty() || c == "." { continue; }
        if c == ".." {
            return Err(err_at("NF-CAND-003", "$.target", format!("target 不得含 ..（越出 root）：{raw}")));
        }
        parts.push(c.to_string());
    }
    if parts.is_empty() {
        return Err(err_at("NF-CAND-003", "$.target", "target 不是有效相对文件路径"));
    }
    let rel = parts.join("/");
    if rel == CANDIDATES_DIR || rel.starts_with(&format!("{CANDIDATES_DIR}/")) {
        return Err(err_at("NF-CAND-003", "$.target", "target 不能位于候选区 candidates/（候选区与真源物理隔离）"));
    }
    Ok(rel)
}

/// 读取目标真源快照（只读）：返回 {path, baseline_digest, baseline_bytes, baseline_text}。
fn read_target(root: &Path, raw: &str) -> Result<Value, CoreError> {
    let rel = normalize_target(raw)?;
    let p = root.join(&rel);
    let meta = match fs::symlink_metadata(&p) {
        Ok(m) => m,
        Err(_) => return Err(err_at("NF-CAND-002", "$.target", format!("target 不存在或不可读：{rel}（候选必须绑定一个已存在的 root 内相对文本文件）"))),
    };
    if meta.file_type().is_symlink() || !meta.is_file() {
        return Err(err_at("NF-CAND-002", "$.target", format!("target 不是普通文件（目录/符号链接/特殊文件不接受）：{rel}")));
    }
    if meta.len() as usize > MAX_TARGET_BYTES {
        return Err(err_at("NF-CAND-003", "$.target", format!("target 过大（{} 字节 > {MAX_TARGET_BYTES}）：候选 v1 只接受小文本目标", meta.len())));
    }
    let bytes = fs::read(&p).map_err(|e| err_at("NF-CAND-002", "$.target", format!("读取 target 失败（{rel}）：{e}")))?;
    let text = match String::from_utf8(bytes.clone()) {
        Ok(t) => t,
        Err(_) => return Err(err_at("NF-CAND-003", "$.target", format!("target 不是 UTF-8 文本文件（{rel}）：候选 v1 只做文本行级 diff/替换"))),
    };
    let digest = sha256_hex(&bytes);
    Ok(json!({"path": rel, "baseline_digest": digest, "baseline_bytes": bytes.len(), "baseline_text": text}))
}

fn current_target_digest(root: &Path, rel: &str) -> Option<String> {
    let p = root.join(rel);
    let meta = fs::symlink_metadata(&p).ok()?;
    if meta.file_type().is_symlink() || !meta.is_file() { return None; }
    fs::read(&p).ok().map(|b| sha256_hex(&b))
}

// ================================================================ origin

fn normalize_model(raw: &Value) -> Result<Value, CoreError> {
    match raw {
        Value::Null => Ok(Value::Null),
        Value::Object(o) => {
            for k in o.keys() {
                if !MODEL_KEYS.contains(&k.as_str()) {
                    return Err(err_at("NF-CAND-001", &format!("$.origin.model.{k}"), format!("model 不允许字段 {k}（只允许 provider/name/id/note）")));
                }
            }
            let mut m = Map::new();
            for k in MODEL_KEYS {
                match o.get(k) {
                    None | Some(Value::Null) => { m.insert(k.to_string(), Value::Null); }
                    Some(Value::String(s)) => {
                        let t = s.trim();
                        if t.is_empty() { m.insert(k.to_string(), Value::Null); } else { m.insert(k.to_string(), Value::String(t.to_string())); }
                    }
                    Some(_) => return Err(err_at("NF-CAND-001", &format!("$.origin.model.{k}"), format!("model.{k} 必须是 string"))),
                }
            }
            if m.get("name").and_then(Value::as_str).is_none() && m.get("provider").and_then(Value::as_str).is_none() {
                return Err(err_at("NF-CAND-001", "$.origin.model", "model 至少要给 provider 或 name（候选保留来源模型）"));
            }
            Ok(Value::Object(m))
        }
        _ => Err(err_at("NF-CAND-001", "$.origin.model", "origin.model 必须是 object 或 null")),
    }
}

fn normalize_origin(raw: &Value) -> Result<Value, CoreError> {
    let Some(o) = raw.as_object() else {
        return Err(err_at("NF-CAND-001", "$.origin", "origin 必须是 object（actor/model/context_digest/input_refs）"));
    };
    for k in o.keys() {
        if !ORIGIN_KEYS.contains(&k.as_str()) {
            return Err(err_at("NF-CAND-001", &format!("$.origin.{k}"), format!("origin 不允许字段 {k}（只允许 actor/provider/model/context_digest/context/input_refs/session）")));
        }
    }
    let actor = match o.get("actor") {
        Some(Value::String(s)) if !s.trim().is_empty() => s.trim().to_string(),
        _ => return Err(err_at("NF-CAND-001", "$.origin.actor", "origin.actor 必填非空字符串（如 agent:v646 / human:alice）")),
    };
    let context_digest = match o.get("context_digest") {
        Some(Value::String(s)) if hex64(s) => s.clone(),
        Some(Value::String(_)) => return Err(err_at("NF-CAND-001", "$.origin.context_digest", "origin.context_digest 必须是 64 位小写 hex（sha256(canonical(context))）")),
        _ => return Err(err_at("NF-CAND-001", "$.origin.context_digest", "origin.context_digest 必填（候选保留模型上下文摘要）")),
    };
    let model = normalize_model(o.get("model").unwrap_or(&Value::Null))?;
    let provider_from_model = model.get("provider").and_then(Value::as_str).map(str::to_string);
    let provider_raw = match o.get("provider") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) => if s.trim().is_empty() { None } else { Some(s.trim().to_string()) },
        Some(_) => return Err(err_at("NF-CAND-001", "$.origin.provider", "origin.provider 必须是 string 或 null")),
    };
    if let (Some(a), Some(b)) = (&provider_from_model, &provider_raw) {
        if a != b {
            return Err(err_at("NF-CAND-001", "$.origin.provider", format!("origin.provider({a}) 与 origin.model.provider({b}) 不一致")));
        }
    }
    let provider = match provider_raw {
        Some(p) => Some(p),
        None => provider_from_model,
    };
    let context = o.get("context").cloned().unwrap_or(Value::Null);
    if !context.is_null() && dg(&context) != context_digest {
        return Err(err_at("NF-CAND-001", "$.origin.context", format!("origin.context 的 canonical sha256 与 context_digest 不符（实际 {}）；context 快照与声明摘要必须一致", dg(&context))));
    }
    let mut refs: Vec<Value> = Vec::new();
    match o.get("input_refs") {
        None | Some(Value::Null) => {}
        Some(Value::Array(a)) => {
            for (i, r) in a.iter().enumerate() {
                let Some(ro) = r.as_object() else { return Err(err_at("NF-CAND-001", &format!("$.origin.input_refs[{i}]"), "input_refs[] 每项必须是 object{kind,id,digest}")) };
                for k in ro.keys() {
                    if !["kind", "id", "digest", "note"].contains(&k.as_str()) {
                        return Err(err_at("NF-CAND-001", &format!("$.origin.input_refs[{i}].{k}"), format!("input_refs 不允许字段 {k}")));
                    }
                }
                let kind = match ro.get("kind") { Some(Value::String(s)) if !s.trim().is_empty() => s.trim().to_string(), _ => return Err(err_at("NF-CAND-001", &format!("$.origin.input_refs[{i}].kind"), "input_refs[].kind 必填非空字符串")) };
                let id = match ro.get("id") { Some(Value::String(s)) if !s.trim().is_empty() => s.trim().to_string(), _ => return Err(err_at("NF-CAND-001", &format!("$.origin.input_refs[{i}].id"), "input_refs[].id 必填非空字符串")) };
                let digest = match ro.get("digest") { Some(Value::String(s)) if hex64(s) => s.clone(), _ => return Err(err_at("NF-CAND-001", &format!("$.origin.input_refs[{i}].digest"), "input_refs[].digest 必须是 64 位小写 hex")) };
                let mut obj = Map::new();
                obj.insert("kind".into(), json!(kind));
                obj.insert("id".into(), json!(id));
                obj.insert("digest".into(), json!(digest));
                if let Some(n) = ro.get("note") {
                    if !n.is_null() {
                        let Some(ns) = n.as_str() else { return Err(err_at("NF-CAND-001", &format!("$.origin.input_refs[{i}].note"), "input_refs[].note 必须是 string")) };
                        obj.insert("note".into(), json!(ns));
                    }
                }
                refs.push(Value::Object(obj));
            }
        }
        Some(_) => return Err(err_at("NF-CAND-001", "$.origin.input_refs", "origin.input_refs 必须是数组")),
    }
    let session = match o.get("session") {
        None | Some(Value::Null) => Value::Null,
        Some(Value::String(s)) => json!(s),
        Some(_) => return Err(err_at("NF-CAND-001", "$.origin.session", "origin.session 必须是 string 或 null")),
    };
    Ok(json!({
        "actor": actor,
        "provider": provider,
        "model": model,
        "context_digest": context_digest,
        "context": context,
        "input_refs": refs,
        "session": session,
    }))
}

// ================================================================ diff + evaluation

fn diff_value(before: &str, after: &str) -> Value {
    let mut d = crate::assembly_diff::line_diff_value(before, after, DIFF_CONTEXT);
    if let Some(o) = d.as_object_mut() {
        o.insert("before_digest".to_string(), json!(sha_text(before)));
        o.insert("after_digest".to_string(), json!(sha_text(after)));
        o.insert("changed".to_string(), json!(before != after));
    }
    d
}

fn after_text_of(output: &Value) -> Option<String> {
    let o = output.as_object()?;
    let t = o.get("text")?.as_str()?;
    if t.is_empty() || t.len() > MAX_TARGET_BYTES { None } else { Some(t.to_string()) }
}

fn expected_after_digest(output: &Value) -> Value {
    match after_text_of(output) {
        Some(t) => json!(sha_text(&t)),
        None => Value::Null,
    }
}

fn expected_diff(output: &Value, baseline_text: &str) -> Value {
    match after_text_of(output) {
        Some(t) => diff_value(baseline_text, &t),
        None => Value::Null,
    }
}

fn own_output_issues(output: &Value) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    match output.as_object() {
        None => out.push(issue("NF-CAND-021", "$", "output 必须是 JSON object（候选替换正文文本放在 output.text）", "把 Agent 输出写成 {\"text\": \"...\"} 再 candidate submit/revise")),
        Some(o) => match o.get("text") {
            None => out.push(issue("NF-CAND-021", "$.text", "output 缺 text 字段（候选要替换目标正文的文本必须是字符串）", "在 output 里加 text 字段（非空字符串）")),
            Some(Value::String(s)) => {
                if s.is_empty() {
                    out.push(issue("NF-CAND-021", "$.text", "output.text 不能为空字符串（候选不能把目标替换成空文本）", "给 output.text 非空文本；要撤回请 candidate reject/discard"));
                } else if s.len() > MAX_TARGET_BYTES {
                    out.push(issue("NF-CAND-021", "$.text", format!("output.text 过大（{} 字节 > {MAX_TARGET_BYTES}）", s.len()), "缩小候选文本（候选 v1 只接受小文本目标）"));
                }
            }
            Some(_) => out.push(issue("NF-CAND-021", "$.text", "output.text 必须是字符串", "output.text 写成字符串")),
        },
    }
    out
}

struct Eval {
    valid: bool,
    task_checked: bool,
    task_id: Value,
    task_digest: Value,
    issues: Vec<Value>,
    checks: Vec<Value>,
    after_text: Option<String>,
    task_unavailable: Option<CoreError>,
}

fn evaluate_output(output: &Value, root: &Path, task_id: Option<&str>) -> Eval {
    let own = own_output_issues(output);
    let after_text = after_text_of(output);
    let mut ev = Eval {
        valid: own.is_empty(),
        task_checked: false,
        task_id: Value::Null,
        task_digest: Value::Null,
        issues: own.clone(),
        checks: Vec::new(),
        after_text,
        task_unavailable: None,
    };
    let Some(tid) = task_id else { return ev; };
    let req = json!({"root": root.to_string_lossy(), "task_id": tid, "output": output});
    match crate::slot_task::slot_task_submit_op(&req) {
        Err(e) => {
            let msg = format!("task {tid} 当前不可用（不能按 output_schema/constraints/acceptance 复核候选输出）：{} [{}]", e.message, e.code);
            let code = if e.code.starts_with("NF-STASK-") { e.code.clone() } else { "NF-STASK-010".to_string() };
            if own.is_empty() {
                ev.issues.push(issue("NF-CAND-022", "$.task_id", msg.clone(), "先修/重建槽位任务（nf slot-task create/show/validate），或用有效 task_id 重新 candidate submit"));
            } else {
                ev.issues.push(issue("NF-CAND-022", "$.task_id", msg.clone(), "先修/重建槽位任务，再 candidate revise 输出"));
            }
            ev.valid = false;
            ev.task_checked = false;
            ev.task_unavailable = Some(CoreError::new("NF-CAND-022").with_message(format!("{msg}（task 错误码 {code}）")).at("$.task_id").with_exit(3));
            ev
        }
        Ok((_exit, sub)) => {
            ev.task_checked = true;
            ev.task_id = sub.get("task_id").cloned().unwrap_or(Value::Null);
            ev.task_digest = sub.get("task_digest").cloned().unwrap_or(Value::Null);
            let sub_issues: Vec<Value> = sub.get("issues").and_then(Value::as_array).cloned().unwrap_or_default();
            if own.is_empty() && !sub_issues.is_empty() {
                ev.issues.push(issue("NF-CAND-021", "$", format!("候选输出未通过槽位任务校验（{} 条）：不能入稿", sub_issues.len()), "按后续 issues 的 path/fix 修 output，再 candidate revise"));
            }
            ev.issues.extend(sub_issues);
            ev.checks = sub.get("checks").and_then(Value::as_array).cloned().unwrap_or_default();
            // V6-49：挂到槽位任务上的约束包（task.constraint_packs，pinned id/version/digest）也在候选输出上判定；
            // 违规→issues（NF-CPT-030，带 rule_id/path/offset/line/column/context/fix）→ev.valid=false→候选不能 accepted/入稿。
            // 既有 V6-45 constraints/acceptance 语义不变（先由 slot-task-submit 判，再按挂接包判）。
            let tp = root.join("slot-tasks").join(format!("{tid}.json"));
            let task_v = fs::read(&tp).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok());
            match task_v {
                Some(tv) => {
                    let (cissues, cchecks) = crate::constraint_pack::evaluate_attached(root, &tv, output);
                    if !cissues.is_empty() { ev.issues.extend(cissues); }
                    ev.checks.extend(cchecks);
                }
                None => {
                    ev.issues.push(issue("NF-CPT-031", "$.task_id", "无法重读已存槽位任务以评估挂接约束包（任务被移动/损坏）", "用 nf slot-task show --root D 核对任务；或重新 candidate submit/attach 新任务"));
                }
            }
            ev.valid = ev.issues.is_empty() && sv(&sub, "status") == "accepted";
            ev
        }
    }
}

fn validation_json(ev: &Eval) -> Value {
    json!({
        "valid": ev.valid,
        "task_checked": ev.task_checked,
        "task_id": ev.task_id,
        "task_digest": ev.task_digest,
        "issues": ev.issues,
        "checks": ev.checks,
    })
}

// ================================================================ item / batch records

fn candidate_id_of(batch_id: &str, index: usize) -> String {
    format!("cd_{}", &sha256_hex(format!("{batch_id}#{index}").as_bytes())[..16])
}

fn item_digest_of(item: &Value) -> String {
    match item.as_object() {
        Some(o) => {
            let mut m = Map::new();
            for (k, v) in o {
                if k != "item_digest" {
                    m.insert(k.clone(), v.clone());
                }
            }
            dg(&Value::Object(m))
        }
        None => String::new(),
    }
}

fn make_item(batch_id: &str, index: usize, label: Value, output: &Value, ev: &Eval, baseline_text: &str, at: &str, by: &str) -> Value {
    let diff = expected_diff(output, baseline_text);
    let after_digest = expected_after_digest(output);
    let mut item = json!({
        "schema": "nf-candidate-item/1",
        "candidate_id": candidate_id_of(batch_id, index),
        "batch_id": batch_id,
        "index": index,
        "label": label,
        "revision": 1,
        "status": "pending",
        "output": output,
        "output_digest": dg(output),
        "after_digest": after_digest,
        "diff": diff,
        "validation": validation_json(ev),
        "history": [],
        "decision": {"action": "submitted", "at": at, "by": by, "reason": Value::Null},
        "created_at": at,
        "created_by": by,
        "updated_at": at,
        "acceptance_id": Value::Null,
        "acceptance_digest": Value::Null,
        "accepted_at": Value::Null,
        "accepted_by": Value::Null,
        "applied_digest": Value::Null,
    });
    let d = item_digest_of(&item);
    if let Some(o) = item.as_object_mut() {
        o.insert("item_digest".to_string(), json!(d));
    }
    item
}

fn initial_output_of(item: &Value) -> Value {
    item.get("history").and_then(Value::as_array).and_then(|h| h.first()).and_then(|e| e.get("output")).cloned().unwrap_or_else(|| item.get("output").cloned().unwrap_or(Value::Null))
}

fn batch_seed_digest(target_path: &str, baseline_digest: &str, task_id: &Value, origin: &Value, initial_outputs: &[Value]) -> String {
    dg(&json!({
        "schema": "nf-candidate-batch-id/1",
        "target_path": target_path,
        "baseline_digest": baseline_digest,
        "task_id": task_id,
        "origin_digest": dg(origin),
        "outputs": initial_outputs,
    }))
}

fn batch_id_of(target_path: &str, baseline_digest: &str, task_id: &Value, origin: &Value, initial_outputs: &[Value]) -> String {
    format!("cb_{}", &batch_seed_digest(target_path, baseline_digest, task_id, origin, initial_outputs)[..16])
}

fn batch_status_of(items: &[Value]) -> &'static str {
    if items.iter().any(|it| matches!(sv(it, "status"), "pending" | "needs_revision" | "needs_evidence")) { "open" } else { "closed" }
}

fn refresh_batch(batch: &mut Value, now: &str) {
    let Some(b) = batch.as_object_mut() else { return; };
    b.insert("updated_at".to_string(), json!(now));
    let mut open = false;
    if let Some(items) = b.get_mut("items").and_then(Value::as_array_mut) {
        for it in items.iter_mut() {
            if let Some(o) = it.as_object_mut() {
                let st = o.get("status").and_then(Value::as_str).unwrap_or("").to_string();
                if st == "pending" || st == "needs_revision" || st == "needs_evidence" { open = true; }
                o.remove("item_digest");
                let d = dg(&Value::Object(o.clone()));
                o.insert("item_digest".to_string(), json!(d));
            }
        }
    }
    b.insert("status".to_string(), json!(if open { "open" } else { "closed" }));
    b.remove("batch_digest");
    let d = dg(&Value::Object(b.clone()));
    b.insert("batch_digest".to_string(), json!(d));
}

// ================================================================ batch validation / loading

fn validate_batch_doc(raw: &Value) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    let schema_issues = validate(BATCH_SCHEMA_NAME, raw);
    if !schema_issues.is_empty() {
        for i in schema_issues.iter().take(20) {
            out.push(json!({"code": "NF-CAND-004", "severity": "error", "path": i.path, "message": i.message, "fix": "按 app/schema/nf-candidate-batch.schema.json 修候选批次"}));
        }
        return out;
    }
    let target = raw.get("target").cloned().unwrap_or(Value::Null);
    let baseline_text = sv(&target, "baseline_text").to_string();
    let baseline_digest = sv(&target, "baseline_digest").to_string();
    let bad = |out: &mut Vec<Value>, path: String, msg: String| {
        out.push(issue("NF-CAND-007", &path, msg, "不要手改 candidates/ 下记录；被改/损坏的批次不可信，丢弃并从提交重建候选"));
    };
    if sha_text(&baseline_text) != baseline_digest {
        bad(&mut out, "$.target.baseline_digest".to_string(), format!("target.baseline_digest 与 baseline_text 字节摘要不符（声明 {baseline_digest}）"));
    }
    if target.get("baseline_bytes").and_then(Value::as_u64) != Some(baseline_text.len() as u64) {
        bad(&mut out, "$.target.baseline_bytes".to_string(), "target.baseline_bytes 与 baseline_text 字节数不符".to_string());
    }
    let bid = sv(raw, "batch_id").to_string();
    let task_id = raw.get("task_id").cloned().unwrap_or(Value::Null);
    let origin = raw.get("origin").cloned().unwrap_or(Value::Null);
    let items = raw.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
    // batch_id 由初始输出派生（revise 后历史首项即初始输出）
    let mut initial_outputs: Vec<Value> = Vec::new();
    for it in &items {
        initial_outputs.push(initial_output_of(it));
    }
    let recomputed_bid = batch_id_of(sv(&target, "path"), &baseline_digest, &task_id, &origin, &initial_outputs);
    if recomputed_bid != bid {
        bad(&mut out, "$.batch_id".to_string(), format!("batch_id 与内容派生不符（声明 {bid}，复算 {recomputed_bid}）"));
    }
    if raw.get("status").and_then(Value::as_str) != Some(batch_status_of(&items)) {
        bad(&mut out, "$.status".to_string(), format!("batch.status 与 items 状态不一致（应为 {}）", batch_status_of(&items)));
    }
    let check_snapshot = |out: &mut Vec<Value>, prefix: &str, output: &Value, after_digest: &Value, diff: &Value| {
        let exp_after = expected_after_digest(output);
        if after_digest != &exp_after {
            bad(out, format!("{prefix}.after_digest"), "after_digest 与 output.text 字节摘要不符".to_string());
        }
        let exp_diff = expected_diff(output, &baseline_text);
        if diff != &exp_diff {
            bad(out, format!("{prefix}.diff"), "diff 与 baseline_text / output.text 重算不符（行级 Myers diff + before/after 摘要 + changed）".to_string());
        }
    };
    for (i, it) in items.iter().enumerate() {
        let ip = format!("$.items[{i}]");
        if it.get("index").and_then(Value::as_u64) != Some(i as u64) {
            bad(&mut out, format!("{ip}.index"), format!("items[{i}].index 应为 {i}"));
        }
        if sv(it, "batch_id") != bid {
            bad(&mut out, format!("{ip}.batch_id"), "item.batch_id 与本批次不符".to_string());
        }
        if sv(it, "candidate_id") != candidate_id_of(&bid, i) {
            bad(&mut out, format!("{ip}.candidate_id"), format!("candidate_id 应为 {}", candidate_id_of(&bid, i)));
        }
        if it.get("item_digest").and_then(Value::as_str) != Some(item_digest_of(it).as_str()) {
            bad(&mut out, format!("{ip}.item_digest"), "item_digest 复算不符（候选项被改）".to_string());
        }
        let output = it.get("output").cloned().unwrap_or(Value::Null);
        if it.get("output_digest").and_then(Value::as_str) != Some(dg(&output).as_str()) {
            bad(&mut out, format!("{ip}.output_digest"), "output_digest 与 output 复算不符".to_string());
        }
        check_snapshot(&mut out, &ip, &output, it.get("after_digest").unwrap_or(&Value::Null), it.get("diff").unwrap_or(&Value::Null));
        if let Some(hist) = it.get("history").and_then(Value::as_array) {
            let rev = it.get("revision").and_then(Value::as_u64).unwrap_or(0);
            for (j, h) in hist.iter().enumerate() {
                let hp = format!("{ip}.history[{j}]");
                if h.get("revision").and_then(Value::as_u64) != Some((j + 1) as u64) || h.get("revision").and_then(Value::as_u64).unwrap_or(0) >= rev {
                    bad(&mut out, format!("{hp}.revision"), format!("history[{j}].revision 应为 {} 且小于当前 revision {rev}", j + 1));
                }
                let ho = h.get("output").cloned().unwrap_or(Value::Null);
                if h.get("output_digest").and_then(Value::as_str) != Some(dg(&ho).as_str()) {
                    bad(&mut out, format!("{hp}.output_digest"), "history.output_digest 与 output 复算不符".to_string());
                }
                check_snapshot(&mut out, &hp, &ho, h.get("after_digest").unwrap_or(&Value::Null), h.get("diff").unwrap_or(&Value::Null));
            }
        }
        let status = sv(it, "status");
        let acc_id = it.get("acceptance_id").cloned().unwrap_or(Value::Null);
        if status == "accepted" {
            if acc_id.is_null() || it.get("applied_digest").and_then(Value::as_str).is_none() {
                bad(&mut out, format!("{ip}.acceptance_id"), "accepted 候选必须有 acceptance_id/applied_digest".to_string());
            } else if it.get("applied_digest") != it.get("after_digest") {
                bad(&mut out, format!("{ip}.applied_digest"), "applied_digest 必须等于 accepted 的 output.text 字节摘要 after_digest".to_string());
            }
        } else if !acc_id.is_null() {
            bad(&mut out, format!("{ip}.acceptance_id"), format!("非 accepted 候选（{status}）不应带 acceptance_id"));
        }
    }
    // 最后才复算 batch_digest（此前的 item_digest 检查已基于声明值）
    match raw.as_object() {
        Some(o) => {
            let mut m = Map::new();
            for (k, v) in o {
                if k != "batch_digest" { m.insert(k.clone(), v.clone()); }
            }
            let computed = dg(&Value::Object(m));
            if raw.get("batch_digest").and_then(Value::as_str) != Some(computed.as_str()) {
                bad(&mut out, "$.batch_digest".to_string(), format!("batch_digest 复算不符（声明 {}，复算 {computed}）：批次被改", sv(raw, "batch_digest")));
            }
        }
        None => {}
    }
    out
}

fn load_batch(root: &Path, batch_id: &str) -> Result<Value, CoreError> {
    if !valid_batch_id(batch_id) {
        return Err(err_at("NF-CAND-001", "$.batch_id", format!("batch_id 非法：{batch_id:?}（应为 cb_<16 位小写 hex>）")));
    }
    let rel = format!("{CANDIDATES_DIR}/batches/{batch_id}.json");
    let p = root.join(CANDIDATES_DIR).join("batches").join(format!("{batch_id}.json"));
    if !p.is_file() {
        return Err(err_at("NF-CAND-005", "$.batch_id", format!("候选批次 {batch_id} 不存在（{rel} 未找到）；用 nf candidate list --root D 查看已有候选")));
    }
    let raw = read_json(&p).ok_or_else(|| err_at("NF-CAND-008", "$.batch_id", format!("{rel} 不是合法 JSON（损坏/被改）：不能作为候选读入")))?;
    if raw.get("batch_id").and_then(Value::as_str) != Some(batch_id) {
        return Err(err_at("NF-CAND-008", "$.batch_id", format!("{rel} 内的 batch_id 与文件名不符（{}）：被改/损坏", raw.get("batch_id").map(|v| v.to_string()).unwrap_or_else(|| "缺失".to_string()))));
    }
    let issues = validate_batch_doc(&raw);
    if let Some(first) = issues.first() {
        return Err(CoreError::new("NF-CAND-007").with_message(format!("候选批次 {batch_id} 复核不过（{}）：{}", sv(first, "path"), sv(first, "message"))).at(sv(first, "path")).with_fix(sv(first, "fix")));
    }
    Ok(raw)
}

pub(crate) fn find_candidate(root: &Path, candidate_id: &str, batch_hint: Option<&str>) -> Result<(Value, usize), CoreError> {
    if !valid_candidate_id(candidate_id) {
        return Err(err_at("NF-CAND-001", "$.candidate_id", format!("candidate_id 非法：{candidate_id:?}（应为 cd_<16 位小写 hex>）")));
    }
    if let Some(bid) = batch_hint {
        let b = load_batch(root, bid)?;
        let items = b.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
        if let Some(i) = items.iter().position(|it| sv(it, "candidate_id") == candidate_id) {
            return Ok((b, i));
        }
        return Err(err_at("NF-CAND-006", "$.candidate_id", format!("候选 {candidate_id} 不在批次 {bid} 中")));
    }
    let dir = root.join(CANDIDATES_DIR).join("batches");
    let mut names: Vec<String> = Vec::new();
    if dir.is_dir() {
        if let Ok(rd) = fs::read_dir(&dir) {
            for e in rd.flatten() {
                let p = e.path();
                if p.is_file() {
                    if let Some(n) = p.file_name().and_then(|x| x.to_str()) {
                        if n.ends_with(".json") { names.push(n.to_string()); }
                    }
                }
            }
        }
    }
    names.sort();
    for name in names {
        let p = dir.join(&name);
        let Some(raw) = read_json(&p) else { continue; };
        let has = raw.get("items").and_then(Value::as_array).map(|a| a.iter().any(|it| sv(it, "candidate_id") == candidate_id)).unwrap_or(false);
        if !has { continue; }
        let bid = name.trim_end_matches(".json").to_string();
        let b = load_batch(root, &bid)?;
        let items = b.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
        if let Some(i) = items.iter().position(|it| sv(it, "candidate_id") == candidate_id) {
            return Ok((b, i));
        }
    }
    Err(err_at("NF-CAND-006", "$.candidate_id", format!("候选 {candidate_id} 不存在（扫 {CANDIDATES_DIR}/batches 未找到）")))
}

// ================================================================ acceptance records

fn acceptance_digest_of(rec: &Value) -> String {
    match rec.as_object() {
        Some(o) => {
            let mut m = Map::new();
            for (k, v) in o {
                if !matches!(k.as_str(), "acceptance_id" | "acceptance_digest" | "accepted_at" | "by" | "reason") {
                    m.insert(k.clone(), v.clone());
                }
            }
            dg(&Value::Object(m))
        }
        None => String::new(),
    }
}

fn seal_acceptance(rec: &mut Value) {
    let d = acceptance_digest_of(rec);
    let id = format!("ca_{}", &d[..16]);
    if let Some(o) = rec.as_object_mut() {
        o.insert("acceptance_digest".to_string(), json!(d));
        o.insert("acceptance_id".to_string(), json!(id));
    }
}

fn read_acceptance(root: &Path, candidate_id: &str) -> Result<Option<Value>, CoreError> {
    let p = root.join(CANDIDATES_DIR).join("acceptances").join(format!("{candidate_id}.json"));
    if !p.is_file() { return Ok(None); }
    let rel = format!("{CANDIDATES_DIR}/acceptances/{candidate_id}.json");
    let raw = read_json(&p).ok_or_else(|| err_at("NF-CAND-040", "$.acceptance", format!("接受记录 {rel} 不是合法 JSON（损坏/被改）")))?;
    let si = validate(ACCEPTANCE_SCHEMA_NAME, &raw);
    if let Some(i) = si.first() {
        return Err(err_at("NF-CAND-040", &i.path, format!("接受记录 {rel} 不合 nf-candidate-acceptance/1：{}", i.message)));
    }
    let computed = acceptance_digest_of(&raw);
    if raw.get("acceptance_digest").and_then(Value::as_str) != Some(computed.as_str()) {
        return Err(err_at("NF-CAND-040", "$.acceptance_digest", format!("接受记录 {rel} 的 acceptance_digest 复算不符（声明 {}，复算 {computed}）：被改", sv(&raw, "acceptance_digest"))));
    }
    if raw.get("acceptance_id").and_then(Value::as_str) != Some(format!("ca_{}", &computed[..16]).as_str()) {
        return Err(err_at("NF-CAND-040", "$.acceptance_id", format!("接受记录 {rel} 的 acceptance_id 与摘要不符：被改")));
    }
    if sv(&raw, "candidate_id") != candidate_id {
        return Err(err_at("NF-CAND-040", "$.candidate_id", format!("接受记录 {rel} 内的 candidate_id 与文件名不符：被改")));
    }
    Ok(Some(raw))
}

fn acceptance_binding_issues(acc: &Value, item: &Value, batch: &Value) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    let mut push = |field: &str, msg: String| {
        out.push(issue("NF-CAND-040", &format!("$.acceptance.{field}"), msg, "不要手改 candidates/acceptances/*.json；恢复原接受记录或重新提交/接受候选"));
    };
    if sv(acc, "candidate_id") != sv(item, "candidate_id") { push("candidate_id", "接受记录 candidate_id 与候选不符".to_string()); }
    if sv(acc, "batch_id") != sv(batch, "batch_id") { push("batch_id", "接受记录 batch_id 与批次不符".to_string()); }
    if acc.get("revision").and_then(Value::as_u64) != item.get("revision").and_then(Value::as_u64) { push("revision", "接受记录 revision 与候选当前 revision 不符".to_string()); }
    if sv(acc, "output_digest") != sv(item, "output_digest") { push("output_digest", "接受记录 output_digest 与候选不符".to_string()); }
    if sv(acc, "applied_digest") != sv(item, "applied_digest") || sv(acc, "applied_digest") != sv(item, "after_digest") { push("applied_digest", "接受记录 applied_digest 与候选 applied_digest/after_digest 不符".to_string()); }
    let at = acc.get("target").cloned().unwrap_or(Value::Null);
    let bt = batch.get("target").cloned().unwrap_or(Value::Null);
    if sv(&at, "path") != sv(&bt, "path") { push("target.path", "接受记录 target.path 与批次 target 不符".to_string()); }
    if sv(&at, "baseline_digest") != sv(&bt, "baseline_digest") { push("target.baseline_digest", "接受记录 baseline_digest 与批次不符".to_string()); }
    if sv(&at, "applied_digest") != sv(item, "applied_digest") { push("target.applied_digest", "接受记录 target.applied_digest 与候选不符".to_string()); }
    if acc.get("task_id").cloned().unwrap_or(Value::Null) != batch.get("task_id").cloned().unwrap_or(Value::Null) { push("task_id", "接受记录 task_id 与批次不符".to_string()); }
    if acc.get("task_digest").cloned().unwrap_or(Value::Null) != batch.get("task_digest").cloned().unwrap_or(Value::Null) { push("task_digest", "接受记录 task_digest 与批次不符".to_string()); }
    if sv(acc, "origin_digest") != dg(batch.get("origin").unwrap_or(&Value::Null)) { push("origin_digest", "接受记录 origin_digest 与批次 origin 不符".to_string()); }
    out
}

// ================================================================ receipts

fn seal_receipt(mut r: Value) -> Value {
    let d = {
        let mut c = r.clone();
        if let Some(o) = c.as_object_mut() { o.remove("receipt_digest"); }
        dg(&c)
    };
    if let Some(o) = r.as_object_mut() { o.insert("receipt_digest".to_string(), json!(d)); }
    r
}

// ================================================================ write ops

pub fn candidate_submit_op(req: &Value) -> OpOutcome {
    let Some(ro) = req.as_object() else {
        return Err(err("NF-CAND-001", "candidate-submit 请求必须是 JSON object"));
    };
    let root = req_root(req)?;
    let target_raw = match ro.get("target") {
        Some(Value::String(s)) if !s.trim().is_empty() => s.clone(),
        Some(Value::String(_)) => return Err(err_at("NF-CAND-001", "$.target", "target 不能为空字符串")),
        Some(_) => return Err(err_at("NF-CAND-001", "$.target", "target 必须是 string（root 内相对文件路径）")),
        None => return Err(err_at("NF-CAND-001", "$.target", "缺必填字段 target（候选只替换这个 root 内相对文本目标，不写其它文件）")),
    };
    let outputs: Vec<Value> = if let Some(arr) = ro.get("outputs") {
        match arr.as_array() {
            Some(a) => a.clone(),
            None => return Err(err_at("NF-CAND-001", "$.outputs", "outputs 必须是数组（1..=16 个候选输出）")),
        }
    } else if let Some(o) = ro.get("output") {
        vec![o.clone()]
    } else {
        return Err(err_at("NF-CAND-001", "$.outputs", "缺必填字段 outputs（至少 1 个候选输出；或给 output 单个）"));
    };
    if outputs.is_empty() || outputs.len() > MAX_OUTPUTS {
        return Err(err_at("NF-CAND-001", "$.outputs", format!("outputs 数量必须在 1..={MAX_OUTPUTS}（当前 {}）", outputs.len())));
    }
    let labels: Vec<Value> = match ro.get("labels") {
        None | Some(Value::Null) => vec![Value::Null; outputs.len()],
        Some(Value::Array(a)) => {
            if a.len() != outputs.len() {
                return Err(err_at("NF-CAND-001", "$.labels", format!("labels 数量({}) 必须等于 outputs 数量({})", a.len(), outputs.len())));
            }
            let mut ls: Vec<Value> = Vec::new();
            for (i, l) in a.iter().enumerate() {
                match l {
                    Value::Null => ls.push(Value::Null),
                    Value::String(s) => {
                        let t = s.trim();
                        if t.is_empty() { return Err(err_at("NF-CAND-001", &format!("$.labels[{i}]"), "label 不能为空字符串（要省略请用 null）")); }
                        if t.chars().count() > 120 { return Err(err_at("NF-CAND-001", &format!("$.labels[{i}]"), "label 过长（最多 120 字符）")); }
                        ls.push(json!(t));
                    }
                    _ => return Err(err_at("NF-CAND-001", &format!("$.labels[{i}]"), "label 必须是 string 或 null")),
                }
            }
            ls
        }
        Some(_) => return Err(err_at("NF-CAND-001", "$.labels", "labels 必须是数组（与 outputs 等长；项为 string|null）")),
    };
    let task_id: Option<String> = match ro.get("task_id") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() { None } else {
                if !valid_task_id(t) { return Err(err_at("NF-CAND-001", "$.task_id", format!("task_id 非法：{t:?}（应为 st_<16 位小写 hex>）"))); }
                Some(t.to_string())
            }
        }
        Some(_) => return Err(err_at("NF-CAND-001", "$.task_id", "task_id 必须是 string 或 null")),
    };
    let evidence_gap_flag = match ro.get("evidence_gap") {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(_) => return Err(err_at("NF-CAND-001", "$.evidence_gap", "evidence_gap 必须是 boolean（true=accept 前强制证据缺口审计；有 gaps 不得 accepted）")),
    };
    let origin_raw = ro.get("origin").ok_or_else(|| err_at("NF-CAND-001", "$.origin", "缺必填字段 origin（来源 actor/model/provider/context_digest/input_refs）"))?;
    let origin = normalize_origin(origin_raw)?;
    let at = opt_str_trim(req, "at")?.unwrap_or_else(now_iso);
    let by = opt_str_trim(req, "by")?.unwrap_or_else(|| "local".to_string());
    let tsnap = read_target(&root, &target_raw)?;
    let rel = sv(&tsnap, "path").to_string();
    let baseline_digest = sv(&tsnap, "baseline_digest").to_string();
    let baseline_text = sv(&tsnap, "baseline_text").to_string();
    let mut evals: Vec<Eval> = Vec::new();
    for o in &outputs {
        evals.push(evaluate_output(o, &root, task_id.as_deref()));
    }
    if let Some(e) = evals.iter().find_map(|ev| ev.task_unavailable.clone()) {
        return Err(e);
    }
    let task_id_json: Value = match &task_id { Some(t) => json!(t), None => Value::Null };
    let task_digest_json: Value = if task_id.is_some() { evals.first().map(|e| e.task_digest.clone()).unwrap_or(Value::Null) } else { Value::Null };
    let initial_outputs: Vec<Value> = outputs.clone();
    let bid = batch_id_of(&rel, &baseline_digest, &task_id_json, &origin, &initial_outputs);
    let path = root.join(CANDIDATES_DIR).join("batches").join(format!("{bid}.json"));
    let mut already = false;
    let mut changed = true;
    let batch: Value;
    if path.is_file() {
        let existing = load_batch(&root, &bid)?;
        let existing_outputs_ok = existing.get("items").and_then(Value::as_array).map(|a| {
            a.len() == outputs.len() && a.iter().enumerate().all(|(i, it)| {
                it.get("label").cloned().unwrap_or(Value::Null) == labels[i] && dg(&initial_output_of(it)) == dg(&outputs[i])
            })
        }).unwrap_or(false);
        let ex_target = existing.get("target").cloned().unwrap_or(Value::Null);
        let same = sv(&ex_target, "path") == rel
            && sv(&ex_target, "baseline_digest") == baseline_digest
            && existing.get("task_id").cloned().unwrap_or(Value::Null) == task_id_json
            && dg(existing.get("origin").unwrap_or(&Value::Null)) == dg(&origin)
            && existing.get("evidence_gap").and_then(Value::as_bool).unwrap_or(false) == evidence_gap_flag
            && existing_outputs_ok;
        if !same {
            return Err(err_at("NF-CAND-010", "$.batch_id", format!("batch_id {bid} 已存在但内容不同（target/task/origin/outputs/labels 不同）；候选批次不覆盖，改输出后是另一批")));
        }
        already = true;
        changed = false;
        batch = existing;
    } else {
        let mut items: Vec<Value> = Vec::new();
        for (i, o) in outputs.iter().enumerate() {
            items.push(make_item(&bid, i, labels[i].clone(), o, &evals[i], &baseline_text, &at, &by));
        }
        let mut b = json!({
            "schema": "nf-candidate-batch/1",
            "batch_id": bid,
            "target": {
                "path": rel,
                "baseline_digest": baseline_digest,
                "baseline_bytes": baseline_text.len(),
                "baseline_text": baseline_text,
            },
            "task_id": task_id_json,
            "task_digest": task_digest_json,
            "origin": origin,
            "items": items,
            "created_at": at,
            "created_by": by,
            "updated_at": at,
            "status": "open",
            "batch_digest": "",
        });
        if evidence_gap_flag {
            if let Some(o) = b.as_object_mut() { o.insert("evidence_gap".to_string(), json!(true)); }
        }
        refresh_batch(&mut b, &at);
        self_check(BATCH_SCHEMA_NAME, &b)?;
        write_json(&path, &b)?;
        batch = b;
    }
    let candidate_ids: Vec<Value> = batch.get("items").and_then(Value::as_array).map(|a| a.iter().map(|it| json!(sv(it, "candidate_id"))).collect()).unwrap_or_default();
    let receipt = seal_receipt(json!({
        "schema": "nf-candidate-operation/1",
        "action": "submit",
        "ok": true,
        "already": already,
        "changed": changed,
        "at": at,
        "by": by,
        "reason": "submit",
        "batch_id": bid,
        "batch_digest": sv(&batch, "batch_digest"),
        "candidate_ids": candidate_ids,
        "batch": batch,
    }));
    self_check(OPERATION_SCHEMA_NAME, &receipt)?;
    Ok((0, receipt))
}

pub fn candidate_accept_op(req: &Value) -> OpOutcome {
    let Some(ro) = req.as_object() else {
        return Err(err("NF-CAND-001", "candidate-accept 请求必须是 JSON object"));
    };
    let root = req_root(req)?;
    let confirm = ro.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm {
        return Err(err_at("NF-CAND-030", "$.confirm", "candidate-accept 被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写"));
    }
    let reason = ro.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-CAND-031", "$.reason", "candidate-accept 被拒绝：reason 为空（接受入稿需显式原因）；零写"));
    }
    let candidate_id = need_str(req, "candidate_id")?;
    let batch_hint = opt_str_trim(req, "batch_id")?;
    let by = opt_str_trim(req, "by")?.unwrap_or_else(|| "local".to_string());
    let at = opt_str_trim(req, "at")?.unwrap_or_else(now_iso);
    let (mut batch, idx) = find_candidate(&root, &candidate_id, batch_hint.as_deref())?;
    let items_snapshot = batch.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut item = items_snapshot[idx].clone();
    let status = sv(&item, "status").to_string();
    let bid = sv(&batch, "batch_id").to_string();
    let target_meta = batch.get("target").cloned().unwrap_or(Value::Null);
    let target_path = sv(&target_meta, "path").to_string();
    let baseline_digest = sv(&target_meta, "baseline_digest").to_string();
    let baseline_text = sv(&target_meta, "baseline_text").to_string();
    let acc_rel = format!("{CANDIDATES_DIR}/acceptances/{candidate_id}.json");
    if status == "accepted" {
        let acc = read_acceptance(&root, &candidate_id)?.ok_or_else(|| err_at("NF-CAND-040", "$.acceptance", format!("候选 {candidate_id} 标记 accepted 但接受记录 {acc_rel} 缺失：被改/损坏")))?;
        let bind = acceptance_binding_issues(&acc, &item, &batch);
        if let Some(first) = bind.first() {
            return Err(CoreError::new("NF-CAND-040").with_message(format!("已 accepted 候选 {candidate_id} 的接受记录与候选不符（{}）：{}", sv(first, "path"), sv(first, "message"))).at(sv(first, "path")));
        }
        let receipt = seal_receipt(json!({
            "schema": "nf-candidate-operation/1",
            "action": "accept",
            "ok": true,
            "already": true,
            "changed": false,
            "applied": false,
            "at": at,
            "by": by,
            "reason": reason,
            "batch_id": bid,
            "batch_digest": sv(&batch, "batch_digest"),
            "candidate_id": candidate_id,
            "status": "accepted",
            "acceptance_id": sv(&acc, "acceptance_id"),
            "acceptance_digest": sv(&acc, "acceptance_digest"),
            "acceptance_path": acc_rel,
            "applied_digest": sv(&item, "applied_digest"),
            "output_digest": sv(&item, "output_digest"),
            "target": {"path": target_path, "baseline_digest": baseline_digest, "applied_digest": sv(&item, "applied_digest")},
            "candidate": item,
        }));
        self_check(OPERATION_SCHEMA_NAME, &receipt)?;
        return Ok((0, receipt));
    }
    if status == "rejected" {
        return Err(err_at("NF-CAND-009", "$.candidate_id", format!("候选 {candidate_id} 已是 rejected，不能再 accept；内容不合规的候选不能入稿（如需再改：nf candidate revise {candidate_id} --output new.json --reason R）")));
    }
    if status == "discarded" {
        return Err(err_at("NF-CAND-009", "$.candidate_id", format!("候选 {candidate_id} 已被整批 discard，不能再 accept")));
    }
    if status == "needs_revision" {
        return Err(err_at("NF-CAND-009", "$.candidate_id", format!("候选 {candidate_id} 处于 needs_revision（已被要求再改），先 nf candidate revise {candidate_id} --output new.json --reason R 后再 accept")));
    }
    // pending：先比对 baseline，再看 target 还在且字节未变
    let tsnap = match read_target(&root, &target_path) {
        Ok(t) => t,
        Err(e) if e.code == "NF-CAND-002" => return Err(err_at("NF-CAND-020", "$.target", format!("target 已不存在/不可读（{target_path}）：baseline 不再匹配，候选过期；重新 submit 新候选")).with_exit(3)),
        Err(e) => return Err(e),
    };
    let cur_digest = sv(&tsnap, "baseline_digest").to_string();
    if cur_digest != baseline_digest {
        return Err(err_at("NF-CAND-020", "$.target", format!("target 在候选提交后已变化（baseline {baseline_digest}，当前 {cur_digest}）：候选过期（stale），不能 accept；在新 baseline 上重新提交候选或丢弃本批")).with_exit(3));
    }
    let task_id = batch.get("task_id").and_then(Value::as_str).map(str::to_string);
    let output = item.get("output").cloned().unwrap_or(Value::Null);
    let ev = evaluate_output(&output, &root, task_id.as_deref());
    if !ev.valid {
        // 无效 → rejected（只写候选区，不改 target）
        let decision = json!({"action": "rejected", "at": at, "by": by, "reason": reason});
        if let Some(o) = item.as_object_mut() {
            o.insert("status".to_string(), json!("rejected"));
            o.insert("validation".to_string(), validation_json(&ev));
            o.insert("decision".to_string(), decision);
            o.insert("updated_at".to_string(), json!(at));
        }
        let d = item_digest_of(&item);
        if let Some(o) = item.as_object_mut() { o.insert("item_digest".to_string(), json!(d)); }
        if let Some(arr) = batch.get_mut("items").and_then(Value::as_array_mut) {
            if idx < arr.len() { arr[idx] = item.clone(); }
        }
        refresh_batch(&mut batch, &at);
        self_check(BATCH_SCHEMA_NAME, &batch)?;
        let path = root.join(CANDIDATES_DIR).join("batches").join(format!("{bid}.json"));
        write_json(&path, &batch)?;
        let receipt = seal_receipt(json!({
            "schema": "nf-candidate-operation/1",
            "action": "accept",
            "ok": false,
            "already": false,
            "changed": true,
            "applied": false,
            "at": at,
            "by": by,
            "reason": reason,
            "batch_id": bid,
            "batch_digest": sv(&batch, "batch_digest"),
            "candidate_id": candidate_id,
            "status": "rejected",
            "output_digest": sv(&item, "output_digest"),
            "target": {"path": target_path, "baseline_digest": baseline_digest, "applied_digest": Value::Null},
            "candidate": item,
            "validation": validation_json(&ev),
            "issues": ev.issues,
        }));
        self_check(OPERATION_SCHEMA_NAME, &receipt)?;
        return Ok((1, receipt));
    }
    // 校验通过：构建并写接受记录 → 原子应用 target → 更新候选区
    let after_text = ev.after_text.clone().unwrap_or_default();
    let after_digest = sha_text(&after_text);
    // V6-61 保护锁公共 guard：任何 active 保护锁命中 target 的受保护内容改动 → 阻塞零写（在写 acceptance/batch/target 之前）
    let before_bytes = fs::read(root.join(&target_path)).map_err(|e| err_at("NF-CAND-033", "$.target", format!("读取 target 失败（{target_path}）：{e}；零写")))?;
    crate::protection_lock::check_change_guard(&root, &target_path, &before_bytes, after_text.as_bytes())?;
    // V6-55 证据缺口接受门（最小接线）：batch.evidence_gap=true 或正文含 [claim: 标记 → accept 前必须审计全部 supported。
    // 有 gaps → item.status=needs_evidence（不能 accepted）、target 不变、不写 acceptance；报告落 evidence-gap-reports/<id>.json。
    let gap_gate = batch.get("evidence_gap").and_then(Value::as_bool).unwrap_or(false) || crate::evidence_gap::has_claim_markers(&after_text);
    let mut evidence_gap_summary: Value = Value::Null;
    if gap_gate {
        let report = crate::evidence_gap::audit_candidate(&root, &candidate_id)?;
        let gaps_empty = report.get("gaps").and_then(Value::as_array).map(|a| a.is_empty()).unwrap_or(false);
        let rid = sv(&report, "id").to_string();
        let rdig = sv(&report, "report_digest").to_string();
        let report_path = crate::evidence_gap::write_report_file(&root, &report)?;
        evidence_gap_summary = json!({"report_id": rid, "report_digest": rdig, "report_path": report_path, "status": sv(&report, "status"), "summary": report.get("summary").cloned().unwrap_or(Value::Null)});
        if !gaps_empty {
            let gap_issues: Vec<Value> = report.get("gaps").and_then(Value::as_array).cloned().unwrap_or_default().iter().map(|g| {
                issue("NF-EG-010", sv(g, "path"), format!("证据缺口 @ line {}：{}（{}）", g.get("line").and_then(Value::as_u64).unwrap_or(0), sv(g, "text"), sv(g, "reason")), sv(g, "fix"))
            }).collect();
            if let Some(o) = item.as_object_mut() {
                o.insert("status".to_string(), json!("needs_evidence"));
                o.insert("evidence_gap".to_string(), evidence_gap_summary.clone());
                o.insert("validation".to_string(), validation_json(&ev));
                o.insert("decision".to_string(), json!({"action": "needs_evidence", "at": at, "by": by, "reason": reason}));
                o.insert("updated_at".to_string(), json!(at));
            }
            let d = item_digest_of(&item);
            if let Some(o) = item.as_object_mut() { o.insert("item_digest".to_string(), json!(d)); }
            if let Some(arr) = batch.get_mut("items").and_then(Value::as_array_mut) { if idx < arr.len() { arr[idx] = item.clone(); } }
            refresh_batch(&mut batch, &at);
            self_check(BATCH_SCHEMA_NAME, &batch)?;
            let path = root.join(CANDIDATES_DIR).join("batches").join(format!("{bid}.json"));
            write_json(&path, &batch)?;
            let receipt = seal_receipt(json!({
                "schema": "nf-candidate-operation/1",
                "action": "accept",
                "ok": false, "already": false, "changed": true, "applied": false,
                "at": at, "by": by, "reason": reason,
                "batch_id": bid, "batch_digest": sv(&batch, "batch_digest"), "candidate_id": candidate_id,
                "status": "needs_evidence",
                "output_digest": sv(&item, "output_digest"),
                "target": {"path": target_path, "baseline_digest": baseline_digest, "applied_digest": Value::Null},
                "candidate": item,
                "validation": validation_json(&ev),
                "gap_report": report,
                "evidence_gap": evidence_gap_summary,
                "fix": report.get("fix").cloned().unwrap_or(Value::Null),
                "issues": gap_issues,
            }));
            self_check(OPERATION_SCHEMA_NAME, &receipt)?;
            return Ok((1, receipt));
        }
    }
    let task_id_v = batch.get("task_id").cloned().unwrap_or(Value::Null);
    let task_digest_v = batch.get("task_digest").cloned().unwrap_or(Value::Null);
    let origin_digest = dg(batch.get("origin").unwrap_or(&Value::Null));
    let mut acc = json!({
        "schema": "nf-candidate-acceptance/1",
        "acceptance_id": "",
        "acceptance_digest": "",
        "candidate_id": candidate_id,
        "batch_id": bid,
        "revision": item.get("revision").cloned().unwrap_or(json!(1)),
        "output_digest": sv(&item, "output_digest"),
        "applied_digest": after_digest,
        "target": {"path": target_path, "baseline_digest": baseline_digest, "applied_digest": after_digest},
        "task_id": task_id_v,
        "task_digest": task_digest_v,
        "origin_digest": origin_digest,
        "model": batch.get("origin").and_then(|o| o.get("model")).cloned().unwrap_or(Value::Null),
        "accepted_at": at,
        "by": by,
        "reason": reason,
    });
    if !evidence_gap_summary.is_null() {
        if let Some(o) = acc.as_object_mut() { o.insert("evidence_gap".to_string(), evidence_gap_summary.clone()); }
    }
    seal_acceptance(&mut acc);
    self_check(ACCEPTANCE_SCHEMA_NAME, &acc)?;
    let acc_path = root.join(CANDIDATES_DIR).join("acceptances").join(format!("{candidate_id}.json"));
    if acc_path.is_file() {
        let existing = read_acceptance(&root, &candidate_id)?;
        let same = existing.as_ref().map(|e| sv(e, "acceptance_digest") == sv(&acc, "acceptance_digest")).unwrap_or(false);
        if !same {
            return Err(err_at("NF-CAND-040", "$.acceptance", format!("候选 {candidate_id} 已有不同的接受记录 {acc_rel}（pending 状态却已存在）：不一致，不覆盖")));
        }
    } else {
        write_json(&acc_path, &acc)?;
    }
    let target_abs = root.join(&target_path);
    if let Err(e) = atomic_write_bytes(&target_abs, after_text.as_bytes(), "NF-CAND-033") {
        if acc_path.is_file() { let _ = fs::remove_file(&acc_path); }
        return Err(err_at("NF-CAND-033", "$.target", format!("应用 accepted 内容到 target 失败（{target_path}）：{}；候选区已回滚接受记录，target 未变", e.message)));
    }
    if let Some(o) = item.as_object_mut() {
        o.insert("status".to_string(), json!("accepted"));
        o.insert("acceptance_id".to_string(), json!(sv(&acc, "acceptance_id")));
        o.insert("acceptance_digest".to_string(), json!(sv(&acc, "acceptance_digest")));
        o.insert("accepted_at".to_string(), json!(at));
        o.insert("accepted_by".to_string(), json!(by));
        o.insert("applied_digest".to_string(), json!(after_digest));
        o.insert("updated_at".to_string(), json!(at));
        o.insert("decision".to_string(), json!({"action": "accepted", "at": at, "by": by, "reason": reason}));
        o.insert("validation".to_string(), validation_json(&ev));
        if !evidence_gap_summary.is_null() { o.insert("evidence_gap".to_string(), evidence_gap_summary.clone()); }
    }
    let d = item_digest_of(&item);
    if let Some(o) = item.as_object_mut() { o.insert("item_digest".to_string(), json!(d)); }
    if let Some(arr) = batch.get_mut("items").and_then(Value::as_array_mut) {
        if idx < arr.len() { arr[idx] = item.clone(); }
    }
    refresh_batch(&mut batch, &at);
    self_check(BATCH_SCHEMA_NAME, &batch)?;
    let path = root.join(CANDIDATES_DIR).join("batches").join(format!("{bid}.json"));
    write_json(&path, &batch)?;
    let receipt = seal_receipt(json!({
        "schema": "nf-candidate-operation/1",
        "action": "accept",
        "ok": true,
        "already": false,
        "changed": true,
        "applied": true,
        "at": at,
        "by": by,
        "reason": reason,
        "batch_id": bid,
        "batch_digest": sv(&batch, "batch_digest"),
        "candidate_id": candidate_id,
        "status": "accepted",
        "acceptance_id": sv(&acc, "acceptance_id"),
        "acceptance_digest": sv(&acc, "acceptance_digest"),
        "acceptance_path": acc_rel,
        "applied_digest": after_digest,
        "output_digest": sv(&item, "output_digest"),
        "target": {"path": target_path, "baseline_digest": baseline_digest, "applied_digest": after_digest},
        "diff": item.get("diff").cloned().unwrap_or(Value::Null),
        "candidate": item,
        "validation": validation_json(&ev),
        "evidence_gap": evidence_gap_summary,
    }));
    self_check(OPERATION_SCHEMA_NAME, &receipt)?;
    Ok((0, receipt))
}

pub fn candidate_reject_op(req: &Value) -> OpOutcome {
    let Some(_ro) = req.as_object() else {
        return Err(err("NF-CAND-001", "candidate-reject 请求必须是 JSON object"));
    };
    let root = req_root(req)?;
    let reason = req.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-CAND-031", "$.reason", "candidate-reject 被拒绝：reason 为空（拒绝决定需显式原因）；零写"));
    }
    let candidate_id = need_str(req, "candidate_id")?;
    let batch_hint = opt_str_trim(req, "batch_id")?;
    let by = opt_str_trim(req, "by")?.unwrap_or_else(|| "local".to_string());
    let at = opt_str_trim(req, "at")?.unwrap_or_else(now_iso);
    let (mut batch, idx) = find_candidate(&root, &candidate_id, batch_hint.as_deref())?;
    let bid = sv(&batch, "batch_id").to_string();
    let items_snapshot = batch.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut item = items_snapshot[idx].clone();
    let status = sv(&item, "status").to_string();
    if status == "accepted" {
        return Err(err_at("NF-CAND-009", "$.candidate_id", format!("候选 {candidate_id} 已 accepted（已入稿），不能 reject；后续变更请在新候选上做")));
    }
    if status == "discarded" {
        return Err(err_at("NF-CAND-009", "$.candidate_id", format!("候选 {candidate_id} 已 discarded，不能再 reject")));
    }
    let mut already = false;
    let mut changed = false;
    if status == "rejected" {
        already = true;
    } else {
        if let Some(o) = item.as_object_mut() {
            o.insert("status".to_string(), json!("rejected"));
            o.insert("decision".to_string(), json!({"action": "rejected", "at": at, "by": by, "reason": reason}));
            o.insert("updated_at".to_string(), json!(at));
        }
        let d = item_digest_of(&item);
        if let Some(o) = item.as_object_mut() { o.insert("item_digest".to_string(), json!(d)); }
        if let Some(arr) = batch.get_mut("items").and_then(Value::as_array_mut) {
            if idx < arr.len() { arr[idx] = item.clone(); }
        }
        refresh_batch(&mut batch, &at);
        self_check(BATCH_SCHEMA_NAME, &batch)?;
        let path = root.join(CANDIDATES_DIR).join("batches").join(format!("{bid}.json"));
        write_json(&path, &batch)?;
        changed = true;
    }
    let receipt = seal_receipt(json!({
        "schema": "nf-candidate-operation/1",
        "action": "reject",
        "ok": true,
        "already": already,
        "changed": changed,
        "applied": false,
        "at": at,
        "by": by,
        "reason": reason,
        "batch_id": bid,
        "batch_digest": sv(&batch, "batch_digest"),
        "candidate_id": candidate_id,
        "status": "rejected",
        "output_digest": sv(&item, "output_digest"),
        "candidate": item,
    }));
    self_check(OPERATION_SCHEMA_NAME, &receipt)?;
    Ok((0, receipt))
}

pub fn candidate_revise_op(req: &Value) -> OpOutcome {
    let Some(ro) = req.as_object() else {
        return Err(err("NF-CAND-001", "candidate-revise 请求必须是 JSON object"));
    };
    let root = req_root(req)?;
    let reason = ro.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-CAND-031", "$.reason", "candidate-revise 被拒绝：reason 为空（再改/要求修改需显式原因）；零写"));
    }
    let candidate_id = need_str(req, "candidate_id")?;
    let batch_hint = opt_str_trim(req, "batch_id")?;
    let by = opt_str_trim(req, "by")?.unwrap_or_else(|| "local".to_string());
    let at = opt_str_trim(req, "at")?.unwrap_or_else(now_iso);
    let (mut batch, idx) = find_candidate(&root, &candidate_id, batch_hint.as_deref())?;
    let bid = sv(&batch, "batch_id").to_string();
    let items_snapshot = batch.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut item = items_snapshot[idx].clone();
    let status = sv(&item, "status").to_string();
    if status == "accepted" || status == "discarded" {
        return Err(err_at("NF-CAND-009", "$.candidate_id", format!("候选 {candidate_id} 状态为 {status}（终态）：不能再 revise；请对新基线 submit 新候选")));
    }
    let baseline_text = batch.get("target").and_then(|t| t.get("baseline_text")).and_then(Value::as_str).unwrap_or("").to_string();
    let path = root.join(CANDIDATES_DIR).join("batches").join(format!("{bid}.json"));
    let mut already = false;
    let mut changed = false;
    let mut new_status = status.clone();
    let mut new_rev = item.get("revision").and_then(Value::as_u64).unwrap_or(1);
    if let Some(new_output) = ro.get("output") {
        let task_id = batch.get("task_id").and_then(Value::as_str).map(str::to_string);
        let ev = evaluate_output(new_output, &root, task_id.as_deref());
        if let Some(e) = ev.task_unavailable.clone() {
            return Err(e);
        }
        let old_snapshot = json!({
            "revision": item.get("revision").cloned().unwrap_or(json!(1)),
            "status": item.get("status").cloned().unwrap_or(Value::Null),
            "output": item.get("output").cloned().unwrap_or(Value::Null),
            "output_digest": item.get("output_digest").cloned().unwrap_or(Value::Null),
            "after_digest": item.get("after_digest").cloned().unwrap_or(Value::Null),
            "diff": item.get("diff").cloned().unwrap_or(Value::Null),
            "validation": item.get("validation").cloned().unwrap_or(Value::Null),
            "archived_at": at,
            "archived_by": by,
            "reason": reason,
        });
        new_rev += 1;
        let new_diff = expected_diff(new_output, &baseline_text);
        let new_after = expected_after_digest(new_output);
        if let Some(o) = item.as_object_mut() {
            o.entry("history").or_insert_with(|| json!([]));
            if let Some(h) = o.get_mut("history").and_then(Value::as_array_mut) { h.push(old_snapshot); }
            o.insert("revision".to_string(), json!(new_rev));
            o.insert("status".to_string(), json!("pending"));
            o.insert("output".to_string(), new_output.clone());
            o.insert("output_digest".to_string(), json!(dg(new_output)));
            o.insert("after_digest".to_string(), new_after);
            o.insert("diff".to_string(), new_diff);
            o.insert("validation".to_string(), validation_json(&ev));
            o.insert("decision".to_string(), json!({"action": "revised", "at": at, "by": by, "reason": reason}));
            o.insert("updated_at".to_string(), json!(at));
            o.remove("evidence_gap");
        }
        new_status = "pending".to_string();
    } else {
        if status == "needs_revision" {
            already = true;
        } else {
            if let Some(o) = item.as_object_mut() {
                o.insert("status".to_string(), json!("needs_revision"));
                o.insert("decision".to_string(), json!({"action": "needs_revision", "at": at, "by": by, "reason": reason}));
                o.insert("updated_at".to_string(), json!(at));
            }
            new_status = "needs_revision".to_string();
        }
    }
    if !already {
        let d = item_digest_of(&item);
        if let Some(o) = item.as_object_mut() { o.insert("item_digest".to_string(), json!(d)); }
        if let Some(arr) = batch.get_mut("items").and_then(Value::as_array_mut) {
            if idx < arr.len() { arr[idx] = item.clone(); }
        }
        refresh_batch(&mut batch, &at);
        self_check(BATCH_SCHEMA_NAME, &batch)?;
        write_json(&path, &batch)?;
        changed = true;
    }
    let history_count = item.get("history").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
    let receipt = seal_receipt(json!({
        "schema": "nf-candidate-operation/1",
        "action": "revise",
        "ok": true,
        "already": already,
        "changed": changed,
        "at": at,
        "by": by,
        "reason": reason,
        "batch_id": bid,
        "batch_digest": sv(&batch, "batch_digest"),
        "candidate_id": candidate_id,
        "status": new_status,
        "revision": new_rev,
        "history_count": history_count,
        "candidate": item,
        "diff": item.get("diff").cloned().unwrap_or(Value::Null),
    }));
    self_check(OPERATION_SCHEMA_NAME, &receipt)?;
    Ok((0, receipt))
}

pub fn candidate_discard_op(req: &Value) -> OpOutcome {
    let Some(_ro) = req.as_object() else {
        return Err(err("NF-CAND-001", "candidate-discard 请求必须是 JSON object"));
    };
    let root = req_root(req)?;
    let reason = req.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-CAND-031", "$.reason", "candidate-discard 被拒绝：reason 为空（整批丢弃需显式原因）；零写"));
    }
    let batch_id = need_str(req, "batch_id")?;
    let by = opt_str_trim(req, "by")?.unwrap_or_else(|| "local".to_string());
    let at = opt_str_trim(req, "at")?.unwrap_or_else(now_iso);
    let mut batch = load_batch(&root, &batch_id)?;
    let mut discarded_ids: Vec<Value> = Vec::new();
    let mut kept_ids: Vec<Value> = Vec::new();
    let mut accepted_ids: Vec<Value> = Vec::new();
    let mut changed = false;
    if let Some(items) = batch.get_mut("items").and_then(Value::as_array_mut) {
        for it in items.iter_mut() {
            let cid = sv(it, "candidate_id").to_string();
            let st = sv(it, "status").to_string();
            if st == "pending" || st == "needs_revision" || st == "needs_evidence" {
                if let Some(o) = it.as_object_mut() {
                    o.insert("status".to_string(), json!("discarded"));
                    o.insert("decision".to_string(), json!({"action": "discard", "at": at, "by": by, "reason": reason}));
                    o.insert("updated_at".to_string(), json!(at));
                }
                discarded_ids.push(json!(cid));
                changed = true;
            } else {
                if st == "accepted" { accepted_ids.push(json!(cid.clone())); }
                kept_ids.push(json!(cid));
            }
        }
    }
    if changed {
        refresh_batch(&mut batch, &at);
        self_check(BATCH_SCHEMA_NAME, &batch)?;
        let path = root.join(CANDIDATES_DIR).join("batches").join(format!("{batch_id}.json"));
        write_json(&path, &batch)?;
    }
    let receipt = seal_receipt(json!({
        "schema": "nf-candidate-operation/1",
        "action": "discard",
        "ok": true,
        "already": !changed,
        "changed": changed,
        "applied": false,
        "at": at,
        "by": by,
        "reason": reason,
        "batch_id": batch_id,
        "batch_digest": sv(&batch, "batch_digest"),
        "discarded_ids": discarded_ids,
        "kept_ids": kept_ids,
        "accepted_ids": accepted_ids,
        "batch": batch,
    }));
    self_check(OPERATION_SCHEMA_NAME, &receipt)?;
    Ok((0, receipt))
}

// ================================================================ read ops

pub fn candidate_show_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-CAND-001", "candidate-show 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let cid = opt_str_trim(req, "candidate_id")?;
    let bid = opt_str_trim(req, "batch_id")?;
    if cid.is_none() && bid.is_none() {
        return Err(err_at("NF-CAND-001", "$.candidate_id", "candidate-show 需要 candidate_id 或 batch_id 之一"));
    }
    if let Some(candidate_id) = cid {
        let hint = bid;
        let (batch, idx) = find_candidate(&root, &candidate_id, hint.as_deref())?;
        let items = batch.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
        let item = items[idx].clone();
        let target = batch.get("target").cloned().unwrap_or(Value::Null);
        let cur = current_target_digest(&root, sv(&target, "path"));
        let mut issues: Vec<Value> = Vec::new();
        let mut acc_value = Value::Null;
        let mut acc_valid: Value = Value::Null;
        let status = sv(&item, "status").to_string();
        if status == "accepted" {
            match read_acceptance(&root, &candidate_id) {
                Err(e) => {
                    issues.push(issue("NF-CAND-040", "$.acceptance", format!("{}（code={}）", e.message, e.code), "恢复原接受记录；或重新提交候选"));
                    acc_valid = json!(false);
                }
                Ok(None) => {
                    issues.push(issue("NF-CAND-040", "$.acceptance", format!("候选 {candidate_id} 状态 accepted 但接受记录缺失"), "恢复原接受记录；或重新提交候选"));
                    acc_valid = json!(false);
                }
                Ok(Some(acc)) => {
                    let bind = acceptance_binding_issues(&acc, &item, &batch);
                    if bind.is_empty() { acc_valid = json!(true); } else { issues.extend(bind.clone()); acc_valid = json!(false); }
                    acc_value = acc;
                }
            }
        }
        let mut report = json!({
            "schema": "nf-candidate-show/1",
            "kind": "candidate",
            "valid": issues.is_empty(),
            "issues": issues,
            "batch_id": sv(&batch, "batch_id"),
            "batch_digest": sv(&batch, "batch_digest"),
            "candidate": item,
            "diff": item.get("diff").cloned().unwrap_or(Value::Null),
            "history": item.get("history").cloned().unwrap_or(json!([])),
            "acceptance": acc_value,
            "acceptance_valid": acc_valid,
            "target": target,
            "current_target_digest": cur,
            "status": item.get("status").cloned().unwrap_or(Value::Null),
        });
        let d = dg(&report);
        if let Some(o) = report.as_object_mut() { o.insert("show_digest".to_string(), json!(d)); }
        self_check(SHOW_SCHEMA_NAME, &report)?;
        Ok((0, report))
    } else {
        let batch_id = bid.unwrap_or_default();
        let batch = load_batch(&root, &batch_id)?;
        let target = batch.get("target").cloned().unwrap_or(Value::Null);
        let cur = current_target_digest(&root, sv(&target, "path"));
        let mut report = json!({
            "schema": "nf-candidate-show/1",
            "kind": "batch",
            "valid": true,
            "issues": [],
            "batch_id": batch_id,
            "batch_digest": sv(&batch, "batch_digest"),
            "batch": batch,
            "target": target,
            "current_target_digest": cur,
        });
        let d = dg(&report);
        if let Some(o) = report.as_object_mut() { o.insert("show_digest".to_string(), json!(d)); }
        self_check(SHOW_SCHEMA_NAME, &report)?;
        Ok((0, report))
    }
}

pub fn candidate_diff_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-CAND-001", "candidate-diff 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let candidate_id = need_str(req, "candidate_id")?;
    let batch_hint = opt_str_trim(req, "batch_id")?;
    let (batch, idx) = find_candidate(&root, &candidate_id, batch_hint.as_deref())?;
    let items = batch.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
    let item = items[idx].clone();
    let target = batch.get("target").cloned().unwrap_or(Value::Null);
    let before = sv(&target, "baseline_text").to_string();
    let baseline_digest = sv(&target, "baseline_digest").to_string();
    let output = item.get("output").cloned().unwrap_or(Value::Null);
    let after = after_text_of(&output);
    let diff = after.as_ref().map(|a| diff_value(&before, a));
    let cur = current_target_digest(&root, sv(&target, "path"));
    let stale = cur.as_deref() != Some(baseline_digest.as_str());
    let mut report = json!({
        "schema": "nf-candidate-diff/1",
        "candidate_id": candidate_id,
        "batch_id": sv(&batch, "batch_id"),
        "batch_digest": sv(&batch, "batch_digest"),
        "target_path": sv(&target, "path"),
        "status": sv(&item, "status"),
        "revision": item.get("revision").cloned().unwrap_or(json!(1)),
        "baseline_digest": baseline_digest,
        "after_digest": item.get("after_digest").cloned().unwrap_or(Value::Null),
        "current_target_digest": cur,
        "stale": stale,
        "changed": after.as_ref().map(|a| a != &before).unwrap_or(false),
        "before": before,
        "after": after,
        "diff": diff.unwrap_or(Value::Null),
        "issues": [],
    });
    let d = dg(&report);
    if let Some(o) = report.as_object_mut() { o.insert("diff_digest".to_string(), json!(d)); }
    self_check(DIFF_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

pub fn candidate_list_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-CAND-001", "candidate-list 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let dir = root.join(CANDIDATES_DIR).join("batches");
    let mut names: Vec<String> = Vec::new();
    if dir.is_dir() {
        if let Ok(rd) = fs::read_dir(&dir) {
            for e in rd.flatten() {
                let p = e.path();
                if p.is_file() {
                    if let Some(n) = p.file_name().and_then(|x| x.to_str()) {
                        if n.ends_with(".json") { names.push(n.to_string()); }
                    }
                }
            }
        }
    }
    names.sort();
    let mut candidates: Vec<Value> = Vec::new();
    let mut batches: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for name in names {
        let rel = format!("{CANDIDATES_DIR}/batches/{name}");
        let bid = name.trim_end_matches(".json").to_string();
        let Some(raw) = read_json(&dir.join(&name)) else {
            invalid.push(json!({"path": rel, "code": "NF-CAND-008", "message": "不是合法 JSON（损坏/被改）"}));
            continue;
        };
        let mut issues: Vec<Value> = Vec::new();
        if !valid_batch_id(&bid) {
            issues.push(issue("NF-CAND-008", "$.batch_id", format!("候选批次文件名 {name} 不是 cb_<16hex>.json"), "候选区只认 cb_<16 位小写 hex>.json"));
        }
        if raw.get("batch_id").and_then(Value::as_str) != Some(bid.as_str()) {
            issues.push(issue("NF-CAND-008", "$.batch_id", "文件内 batch_id 与文件名不符", "恢复原记录；不要重命名/手改候选文件"));
        }
        issues.extend(validate_batch_doc(&raw));
        if let Some(first) = issues.first() {
            invalid.push(json!({"path": rel, "code": sv(first, "code"), "message": format!("{}: {}", sv(first, "path"), sv(first, "message"))}));
            continue;
        }
        let target = raw.get("target").cloned().unwrap_or(Value::Null);
        let origin = raw.get("origin").cloned().unwrap_or(Value::Null);
        let items = raw.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
        let mut counts = Map::new();
        for st in ["pending", "accepted", "rejected", "needs_revision", "needs_evidence", "discarded"] { counts.insert(st.to_string(), json!(0)); }
        let mut ids: Vec<Value> = Vec::new();
        let model_name = origin.get("model").and_then(|m| m.get("name")).cloned().unwrap_or(Value::Null);
        let provider = origin.get("provider").cloned().unwrap_or(Value::Null);
        for it in &items {
            let st = sv(it, "status").to_string();
            if let Some(c) = counts.get(&st).and_then(Value::as_u64) { counts.insert(st.clone(), json!(c + 1)); }
            ids.push(json!(sv(it, "candidate_id")));
            candidates.push(json!({
                "candidate_id": sv(it, "candidate_id"),
                "batch_id": bid,
                "status": sv(it, "status"),
                "revision": it.get("revision").cloned().unwrap_or(json!(1)),
                "label": it.get("label").cloned().unwrap_or(Value::Null),
                "target_path": sv(&target, "path"),
                "task_id": raw.get("task_id").cloned().unwrap_or(Value::Null),
                "actor": sv(&origin, "actor"),
                "model_name": model_name,
                "provider": provider,
                "output_digest": sv(it, "output_digest"),
                "accepted": sv(it, "status") == "accepted",
                "acceptance_id": it.get("acceptance_id").cloned().unwrap_or(Value::Null),
                "path": format!("{CANDIDATES_DIR}/batches/{bid}.json"),
            }));
        }
        batches.push(json!({
            "batch_id": bid,
            "batch_digest": sv(&raw, "batch_digest"),
            "valid": true,
            "target_path": sv(&target, "path"),
            "task_id": raw.get("task_id").cloned().unwrap_or(Value::Null),
            "status": sv(&raw, "status"),
            "counts": counts,
            "candidate_ids": ids,
            "created_at": raw.get("created_at").cloned().unwrap_or(Value::Null),
            "path": rel,
        }));
    }
    let mut report = json!({
        "schema": "nf-candidate-list/1",
        "root": root.to_string_lossy(),
        "count": candidates.len(),
        "candidates": candidates,
        "batches": batches,
        "invalid": invalid,
    });
    let d = dg(&report);
    if let Some(o) = report.as_object_mut() { o.insert("list_digest".to_string(), json!(d)); }
    self_check(LIST_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

struct VerifyAcc {
    acc: Option<Value>,
    ok: Value,
    issues: Vec<Value>,
}

fn verify_item_acceptance(root: &Path, item: &Value, batch: &Value, bid: &str) -> VerifyAcc {
    let cid = sv(item, "candidate_id").to_string();
    let status = sv(item, "status").to_string();
    let mut issues: Vec<Value> = Vec::new();
    if status == "accepted" {
        match read_acceptance(root, &cid) {
            Err(e) => { issues.push(issue("NF-CAND-040", "$.acceptance", format!("{}（code={}）", e.message, e.code), "恢复原接受记录；被改的候选/接受记录不可信")); }
            Ok(None) => { issues.push(issue("NF-CAND-040", "$.acceptance", format!("候选 {cid} 状态 accepted 但接受记录 candidates/acceptances/{cid}.json 缺失"), "恢复原接受记录；或重新提交候选并 accept")); }
            Ok(Some(acc)) => {
                let mut bind = acceptance_binding_issues(&acc, item, batch);
                if acc.get("batch_id").and_then(Value::as_str) != Some(bid) { bind.push(issue("NF-CAND-040", "$.acceptance.batch_id", "接受记录 batch_id 与所在批次不符", "恢复原记录")); }
                issues.extend(bind);
                let ok = issues.is_empty();
                return VerifyAcc { acc: Some(acc), ok: json!(ok), issues };
            }
        }
        VerifyAcc { acc: None, ok: json!(false), issues }
    } else {
        let p = root.join(CANDIDATES_DIR).join("acceptances").join(format!("{cid}.json"));
        if p.is_file() {
            issues.push(issue("NF-CAND-040", "$.acceptance", format!("候选 {cid} 状态为 {status}（非 accepted）却存在接受记录 candidates/acceptances/{cid}.json"), "非 accepted 候选不得有接受记录：删除该多余记录或从原批次恢复"));
        }
        VerifyAcc { acc: None, ok: Value::Null, issues }
    }
}

pub fn candidate_verify_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-CAND-001", "candidate-verify 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let cid = opt_str_trim(req, "candidate_id")?;
    let bid = opt_str_trim(req, "batch_id")?;
    let dir = root.join(CANDIDATES_DIR).join("batches");
    let mut targets: Vec<(String, Option<Value>, Option<String>)> = Vec::new();
    if let Some(candidate_id) = &cid {
        // 定位候选所在批次（坏批次不静默跳过：能读到候选就按读到的批次复核）
        let (batch, _idx) = find_candidate(&root, candidate_id, bid.as_deref())?;
        let b = sv(&batch, "batch_id").to_string();
        targets.push((b, Some(batch), None));
    } else if let Some(batch_id) = &bid {
        if !valid_batch_id(batch_id) {
            return Err(err_at("NF-CAND-001", "$.batch_id", format!("batch_id 非法：{batch_id:?}（应为 cb_<16 位小写 hex>）")));
        }
        let p = dir.join(format!("{batch_id}.json"));
        if !p.is_file() {
            return Err(err_at("NF-CAND-005", "$.batch_id", format!("候选批次 {batch_id} 不存在（{CANDIDATES_DIR}/batches/{batch_id}.json 未找到）")));
        }
        let raw = read_json(&p);
        let err = if raw.is_none() { Some("不是合法 JSON（损坏/被改）".to_string()) } else { None };
        targets.push((batch_id.clone(), raw, err));
    } else {
        let mut names: Vec<String> = Vec::new();
        if dir.is_dir() {
            if let Ok(rd) = fs::read_dir(&dir) {
                for e in rd.flatten() {
                    let p = e.path();
                    if p.is_file() {
                        if let Some(n) = p.file_name().and_then(|x| x.to_str()) {
                            if n.ends_with(".json") { names.push(n.to_string()); }
                        }
                    }
                }
            }
        }
        names.sort();
        for name in names {
            let bid = name.trim_end_matches(".json").to_string();
            let raw = read_json(&dir.join(&name));
            let err = if raw.is_none() { Some("不是合法 JSON（损坏/被改）".to_string()) } else { None };
            targets.push((bid, raw, err));
        }
    }
    let mut batch_reports: Vec<Value> = Vec::new();
    let mut all_issues: Vec<Value> = Vec::new();
    let mut checked: usize = 0;
    for (batch_id, raw_opt, read_err) in targets {
        let rel = format!("{CANDIDATES_DIR}/batches/{batch_id}.json");
        let mut batch_issues: Vec<Value> = Vec::new();
        let raw = raw_opt.unwrap_or(Value::Null);
        if let Some(e) = read_err {
            batch_issues.push(issue("NF-CAND-008", "$", format!("{rel} {e}"), "恢复原候选记录；被改/损坏的批次不可信"));
        } else {
            if !valid_batch_id(&batch_id) {
                batch_issues.push(issue("NF-CAND-008", "$.batch_id", format!("候选批次文件名 {batch_id}.json 不是 cb_<16hex>.json"), "恢复原记录；不要重命名/手改候选文件"));
            }
            if raw.get("batch_id").and_then(Value::as_str) != Some(batch_id.as_str()) {
                batch_issues.push(issue("NF-CAND-008", "$.batch_id", "文件内 batch_id 与文件名不符", "恢复原记录；不要重命名/手改候选文件"));
            }
            batch_issues.extend(validate_batch_doc(&raw));
        }
        let items = raw.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
        let mut item_reports: Vec<Value> = Vec::new();
        let batch_intact = batch_issues.is_empty();
        for it in &items {
            let cid_i = sv(it, "candidate_id").to_string();
            let status = sv(it, "status").to_string();
            let digest_match = it.get("item_digest").and_then(Value::as_str) == Some(item_digest_of(it).as_str());
            let mut item_issues: Vec<Value> = Vec::new();
            if !digest_match {
                item_issues.push(issue("NF-CAND-007", "$.item_digest", format!("候选 {cid_i} 的 item_digest 复算不符（被改）"), "恢复原候选记录；被改批次不可信"));
            }
            let v = verify_item_acceptance(&root, it, &raw, &batch_id);
            item_issues.extend(v.issues);
            checked += 1;
            let target = raw.get("target").cloned().unwrap_or(Value::Null);
            let cur = current_target_digest(&root, sv(&target, "path"));
            let baseline = sv(&target, "baseline_digest");
            let target_matches_baseline = json!(cur.as_deref() == Some(baseline));
            let target_matches_applied = if status == "accepted" {
                json!(cur.as_deref() == Some(sv(it, "applied_digest")) && it.get("applied_digest").and_then(Value::as_str).is_some())
            } else { Value::Null };
            let valid = batch_intact && item_issues.is_empty();
            item_reports.push(json!({
                "candidate_id": cid_i,
                "status": status,
                "revision": it.get("revision").cloned().unwrap_or(json!(1)),
                "valid": valid,
                "item_digest_match": digest_match,
                "target_matches_baseline": target_matches_baseline,
                "target_matches_applied": target_matches_applied,
                "acceptance_ok": v.ok,
                "acceptance_id": v.acc.as_ref().and_then(|a| a.get("acceptance_id")).cloned().unwrap_or(Value::Null),
                "issues": item_issues,
            }));
        }
        for i in &batch_issues {
            all_issues.push(json!({"code": sv(i, "code"), "severity": "error", "path": format!("{rel}{}", sv(i, "path").trim_start_matches('$')), "message": sv(i, "message"), "fix": sv(i, "fix"), "batch_id": batch_id}));
        }
        for ir in &item_reports {
            if let Some(arr) = ir.get("issues").and_then(Value::as_array) {
                for i in arr {
                    all_issues.push(json!({"code": sv(i, "code"), "severity": "error", "path": format!("{rel}#{}", sv(&ir, "candidate_id")), "message": sv(i, "message"), "fix": sv(i, "fix"), "batch_id": batch_id, "candidate_id": sv(&ir, "candidate_id")}));
                }
            }
        }
        batch_reports.push(json!({
            "batch_id": batch_id,
            "path": rel,
            "valid": batch_intact,
            "batch_digest_match": raw.get("batch_digest").and_then(Value::as_str) == Some(dg_without_batch_digest(&raw).as_str()) && batch_intact,
            "issues": batch_issues,
            "items": item_reports,
        }));
    }
    let ok = all_issues.is_empty();
    let mut report = json!({
        "schema": "nf-candidate-verify/1",
        "ok": ok,
        "checked": checked,
        "batches": batch_reports,
        "issues": all_issues,
    });
    let d = dg(&report);
    if let Some(o) = report.as_object_mut() { o.insert("verify_digest".to_string(), json!(d)); }
    self_check(VERIFY_SCHEMA_NAME, &report)?;
    Ok((if ok { 0 } else { 1 }, report))
}

fn dg_without_batch_digest(raw: &Value) -> String {
    match raw.as_object() {
        Some(o) => {
            let mut m = Map::new();
            for (k, v) in o {
                if k != "batch_digest" { m.insert(k.clone(), v.clone()); }
            }
            dg(&Value::Object(m))
        }
        None => String::new(),
    }
}
