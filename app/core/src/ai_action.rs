//! V6-47 AI 动作 = 类型化操作（nf-ai-action/1 · nf-action-journal/1 · nf-ai-doc/1）。
//!
//! - 白名单：只有注册的 5 个 kind（slot-edit / block-rewrite / suggestion-insert / query / validate）可调用；
//!   append-text 等未注册 kind 在 preview 入口直接 NF-ACT-002 拒绝，不落任何字节。没有"直接追加一段字"的 op。
//! - 类型化目标：root 内相对路径的 nf-ai-doc/1 JSON 文档（slots / blocks / suggestions）。mutating kind 只能
//!   经已注册变换改这份真实文档：slot-edit 改指定槽位文本；block-rewrite 改选中块文本；
//!   suggestion-insert 往 suggestions 追加建议（不动 blocks）；query / validate 只读零写。
//! - preview 只写 journal（preview 事件），**不写 target**：返回 before/after digest、affected、V6-43 同形态
//!   Myers 行级 diff、canonical before_text/after_text 快照（供 undo/redo/replay 重建）。
//! - apply 需 confirm=true（MCP 侧另需 _meta.consent=true + edit grant）；重读 target 校验 before_digest
//!   （不符→NF-ACT-020 stale 零写）+ 按 args 重算 after_digest 契约复核 + 原子写 target；append-only journal 追加 apply 事件。
//! - undo 逆操作恢复 before_text（live 必须仍等于 after_digest）；redo 重新应用 after_text；session-undo 到
//!   指定 seq（默认 0 = 初始）：按 apply 顺序倒序逐条追加 undo 事件，把每个 target 恢复到该 seq 的 journal 状态；
//!   journal 永不删/改旧事件。replay 从 events 重建每个 target 的文本/digest，并与记录及 live 文件比对。
//! - journal：<root>/agent-sessions/<session_id>/journal.json；entries 链式
//!   entry_digest=sha256(canonical(entry 去掉 entry_digest))，prev_digest=前项 entry_digest（首项 64 个 0）；
//!   seq 必须 1..n 连续；head_digest=末项 entry_digest（空=64 个 0）；journal_digest=sha256(canonical(journal 去掉
//!   journal_digest/updated_at))。被改→NF-ACT-040；seq/prev 断链→NF-ACT-041；坏 JSON/结构→NF-ACT-042。
//! - 动作投影：journal 是唯一真源；action 的 status(previewed|applied|undone|rejected)/events/result_digest
//!   由 replay 事件合成（不单独存可变 action 表）。
//! - query / validate 是只读 kind：返回同形 nf-ai-action/1（journaled=false, read_only=true, session_id=null,
//!   seq=null, status=applied），不写 journal、不建目录、不写 target（root 零变化）。

use crate::canonical::{canonical_string_allow_float, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const ACTION_SCHEMA_NAME: &str = "nf-ai-action";
pub const JOURNAL_SCHEMA_NAME: &str = "nf-action-journal";
pub const KINDS_SCHEMA_NAME: &str = "nf-action-kinds";
pub const SESSION_LIST_SCHEMA_NAME: &str = "nf-action-session-list";
pub const REPLAY_SCHEMA_NAME: &str = "nf-action-replay";
pub const VERIFY_SCHEMA_NAME: &str = "nf-action-verify";
pub const OPERATION_SCHEMA_NAME: &str = "nf-action-operation";
pub const DOC_SCHEMA_NAME: &str = "nf-ai-doc";

pub const SESSIONS_DIR: &str = "agent-sessions";
pub const MAX_DOC_BYTES: usize = 262144;
pub const GENESIS: &str = "0000000000000000000000000000000000000000000000000000000000000000";
pub const ACTION_KINDS: [&str; 5] = ["slot-edit", "block-rewrite", "suggestion-insert", "query", "validate"];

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

fn prefixed_id(s: &str, prefix: &str) -> bool {
    s.len() == 19 && s.starts_with(prefix) && s[prefix.len()..].bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))
}

fn valid_action_id(s: &str) -> bool {
    prefixed_id(s, "aa_")
}

fn valid_session_id(s: &str) -> bool {
    prefixed_id(s, "as_")
}

fn issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "severity": "error", "path": path, "message": message.into(), "fix": fix.into()})
}

fn self_check(name: &str, value: &Value) -> Result<(), CoreError> {
    if let Some(i) = validate(name, value).into_iter().next() {
        return Err(err_at("NF-ACT-032", &i.path, format!("{name} 回执/响应自检失败：{}", i.message)));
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
    let tmp = dir.join(format!(".tmp-ai-action-{}-{nanos}", std::process::id()));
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
    atomic_write_bytes(path, &bytes, "NF-ACT-032")
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    match req.get("root") {
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() {
                Err(err_at("NF-ACT-001", "$.root", "root 不能为空字符串"))
            } else {
                Ok(PathBuf::from(t.replace('\\', "/")))
            }
        }
        Some(_) => Err(err_at("NF-ACT-001", "$.root", "root 必须是 string")),
        None => Err(err_at("NF-ACT-001", "$.root", "缺必填字段 root（数据根）")),
    }
}

fn opt_str(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() { Ok(None) } else { Ok(Some(t.to_string())) }
        }
        Some(_) => Err(err_at("NF-ACT-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn need_str(req: &Value, key: &str) -> Result<String, CoreError> {
    match req.get(key) {
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() { Err(err_at("NF-ACT-001", &format!("$.{key}"), format!("{key} 不能为空"))) } else { Ok(t.to_string()) }
        }
        Some(_) => Err(err_at("NF-ACT-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
        None => Err(err_at("NF-ACT-001", &format!("$.{key}"), format!("缺必填字段 {key}"))),
    }
}

fn opt_bool(req: &Value, key: &str) -> Result<bool, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(false),
        Some(Value::Bool(b)) => Ok(*b),
        Some(_) => Err(err_at("NF-ACT-001", &format!("$.{key}"), format!("{key} 必须是 bool"))),
    }
}

fn opt_u64(req: &Value, key: &str) -> Result<Option<u64>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::Number(n)) => n.as_u64().map(Some).ok_or_else(|| err_at("NF-ACT-001", &format!("$.{key}"), format!("{key} 必须是非负整数"))),
        Some(_) => Err(err_at("NF-ACT-001", &format!("$.{key}"), format!("{key} 必须是非负整数"))),
    }
}

// ================================================================ target document (nf-ai-doc/1)

fn normalize_target(raw: &str) -> Result<String, CoreError> {
    let t = raw.trim().replace('\\', "/");
    if t.is_empty() {
        return Err(err_at("NF-ACT-001", "$.target", "target 不能为空"));
    }
    if t.starts_with('/') || t.contains(':') {
        return Err(err_at("NF-ACT-001", "$.target", format!("target 必须是 root 内相对路径（无盘符/绝对路径）：{raw}")));
    }
    let mut parts: Vec<String> = Vec::new();
    for c in t.split('/') {
        if c.is_empty() || c == "." { continue; }
        if c == ".." {
            return Err(err_at("NF-ACT-001", "$.target", format!("target 不得含 ..（越出 root）：{raw}")));
        }
        parts.push(c.to_string());
    }
    if parts.is_empty() {
        return Err(err_at("NF-ACT-001", "$.target", "target 不是有效相对文件路径"));
    }
    let rel = parts.join("/");
    if rel == SESSIONS_DIR || rel.starts_with(&format!("{SESSIONS_DIR}/")) {
        return Err(err_at("NF-ACT-001", "$.target", format!("target 不能位于 agent-sessions/（动作账本区不当作可编辑文档）")));
    }
    Ok(rel)
}

fn target_path_of(req: &Value) -> Result<String, CoreError> {
    match req.get("target") {
        Some(Value::String(s)) => normalize_target(s),
        Some(Value::Object(o)) => match o.get("path") {
            Some(Value::String(s)) => normalize_target(s),
            _ => Err(err_at("NF-ACT-001", "$.target.path", "target.path 必须是非空 string（root 内相对路径）")),
        },
        Some(_) => Err(err_at("NF-ACT-001", "$.target", "target 必须是 root 内相对路径 string 或 {path}")),
        None => Err(err_at("NF-ACT-001", "$.target", "缺必填字段 target（root 内相对路径的 nf-ai-doc/1 文档，如 drafts/doc.json）")),
    }
}

fn doc_from_bytes(bytes: &[u8], rel: &str) -> Result<Value, CoreError> {
    let text = match std::str::from_utf8(bytes) {
        Ok(t) => t,
        Err(_) => return Err(err_at("NF-ACT-003", "$.target", format!("target 不是 UTF-8 文本（{rel}）"))),
    };
    let v: Value = match serde_json::from_str(text) {
        Ok(v) => v,
        Err(e) => return Err(err_at("NF-ACT-003", "$.target", format!("target 不是合法 JSON（{rel}）：{e}"))),
    };
    if v.get("schema").and_then(Value::as_str) != Some("nf-ai-doc/1") {
        return Err(err_at("NF-ACT-003", "$.target", format!("target 的 schema 必须是 nf-ai-doc/1（{rel}）")));
    }
    Ok(v)
}

fn read_doc_raw(root: &Path, rel: &str) -> Result<Value, CoreError> {
    let p = root.join(rel);
    let meta = match fs::symlink_metadata(&p) {
        Ok(m) => m,
        Err(_) => return Err(err_at("NF-ACT-003", "$.target", format!("target 不存在或不可读：{rel}（动作目标是 root 内已存在的 nf-ai-doc/1 文档）"))),
    };
    if meta.file_type().is_symlink() || !meta.is_file() {
        return Err(err_at("NF-ACT-003", "$.target", format!("target 不是普通文件（目录/符号链接/特殊文件不接受）：{rel}")));
    }
    if meta.len() as usize > MAX_DOC_BYTES {
        return Err(err_at("NF-ACT-003", "$.target", format!("target 过大（{} 字节 > {MAX_DOC_BYTES}）：{rel}", meta.len())));
    }
    let bytes = fs::read(&p).map_err(|e| err_at("NF-ACT-003", "$.target", format!("读取 target 失败（{rel}）：{e}")))?;
    doc_from_bytes(&bytes, rel)
}

fn read_doc(root: &Path, rel: &str) -> Result<Value, CoreError> {
    let v = read_doc_raw(root, rel)?;
    if let Some(i) = validate(DOC_SCHEMA_NAME, &v).into_iter().next() {
        return Err(err_at("NF-ACT-003", "$.target", format!("nf-ai-doc/1 不合法（{rel} · {}）：{}", i.path, i.message)));
    }
    Ok(v)
}

fn state_digest(root: &Path, rel: &str) -> Option<String> {
    read_doc(root, rel).ok().map(|d| dg(&d))
}

// ================================================================ actor + args contract

fn normalize_actor(raw: &Value) -> Result<Value, CoreError> {
    let Some(o) = raw.as_object() else {
        return Err(err_at("NF-ACT-001", "$.actor", "actor 必须是 object：{agent: 非空 string, model?, provider?, note?}"));
    };
    for k in o.keys() {
        if !["agent", "model", "provider", "note"].contains(&k.as_str()) {
            return Err(err_at("NF-ACT-001", &format!("$.actor.{k}"), format!("actor 不允许字段 {k}（只允许 agent/model/provider/note）")));
        }
    }
    let agent = match o.get("agent") {
        Some(Value::String(s)) if !s.trim().is_empty() => s.trim().to_string(),
        _ => return Err(err_at("NF-ACT-001", "$.actor.agent", "actor.agent 必须是非空 string（谁发起这个动作，如 agent:v647 / human:alice）")),
    };
    let mut m = Map::new();
    m.insert("agent".to_string(), json!(agent));
    if let Some(model) = o.get("model") {
        if !model.is_null() {
            if let Some(s) = model.as_str() {
                if s.trim().is_empty() { return Err(err_at("NF-ACT-001", "$.actor.model", "actor.model 不能为空字符串（省略用 null）")); }
                m.insert("model".to_string(), json!(s.trim()));
            } else if model.is_object() {
                m.insert("model".to_string(), model.clone());
            } else {
                return Err(err_at("NF-ACT-001", "$.actor.model", "actor.model 必须是 string/object/null"));
            }
        }
    }
    if let Some(provider) = o.get("provider") {
        match provider {
            Value::Null => {}
            Value::String(s) if !s.trim().is_empty() => { m.insert("provider".to_string(), json!(s.trim())); }
            _ => return Err(err_at("NF-ACT-001", "$.actor.provider", "actor.provider 必须是 string 或 null")),
        }
    }
    if let Some(note) = o.get("note") {
        if let Value::String(s) = note {
            if !s.trim().is_empty() { m.insert("note".to_string(), json!(s.trim())); }
        } else if !note.is_null() {
            return Err(err_at("NF-ACT-001", "$.actor.note", "actor.note 必须是 string 或 null"));
        }
    }
    Ok(Value::Object(m))
}

fn only_args(args: &Value, allowed: &[&str], kind: &str) -> Result<(), CoreError> {
    if let Some(o) = args.as_object() {
        for k in o.keys() {
            if !allowed.contains(&k.as_str()) {
                return Err(err_at("NF-ACT-006", &format!("$.args.{k}"), format!("{kind} 不接受参数 {k}（允许：{}）", allowed.join("/"))));
            }
        }
        Ok(())
    } else {
        Err(err_at("NF-ACT-001", "$.args", "args 必须是 object"))
    }
}

fn arg_str(args: &Value, key: &str, kind: &str, non_empty: bool) -> Result<String, CoreError> {
    match args.get(key) {
        Some(Value::String(s)) => {
            if non_empty && s.trim().is_empty() {
                Err(err_at("NF-ACT-006", &format!("$.args.{key}"), format!("{kind}.args.{key} 不能为空字符串")))
            } else {
                Ok(s.clone())
            }
        }
        Some(_) => Err(err_at("NF-ACT-006", &format!("$.args.{key}"), format!("{kind}.args.{key} 必须是 string"))),
        None => Err(err_at("NF-ACT-006", &format!("$.args.{key}"), format!("{kind} 缺必填参数 {key}"))),
    }
}

fn check_args(kind: &str, args: &Value) -> Result<(), CoreError> {
    match kind {
        "slot-edit" => {
            only_args(args, &["slot", "text"], kind)?;
            let _ = arg_str(args, "slot", kind, true)?;
            let _ = arg_str(args, "text", kind, true)?;
        }
        "block-rewrite" => {
            only_args(args, &["block_id", "text"], kind)?;
            let _ = arg_str(args, "block_id", kind, true)?;
            let _ = arg_str(args, "text", kind, true)?;
        }
        "suggestion-insert" => {
            only_args(args, &["block_id", "text", "rationale"], kind)?;
            let _ = arg_str(args, "block_id", kind, true)?;
            let _ = arg_str(args, "text", kind, true)?;
            if let Some(r) = args.get("rationale") {
                if !r.is_null() && !r.is_string() {
                    return Err(err_at("NF-ACT-006", "$.args.rationale", "suggestion-insert.args.rationale 必须是 string 或 null"));
                }
            }
        }
        "query" => {
            only_args(args, &["query", "scope", "case_sensitive", "limit"], kind)?;
            let _ = arg_str(args, "query", kind, true)?;
            if let Some(s) = args.get("scope") {
                match s.as_str() {
                    Some("all") | Some("slots") | Some("blocks") | Some("suggestions") => {}
                    _ => return Err(err_at("NF-ACT-006", "$.args.scope", "query.args.scope 只允许 all|slots|blocks|suggestions")),
                }
            }
            if let Some(b) = args.get("case_sensitive") {
                if !b.is_boolean() { return Err(err_at("NF-ACT-006", "$.args.case_sensitive", "query.args.case_sensitive 必须是 bool")); }
            }
            if let Some(l) = args.get("limit") {
                match l.as_u64() {
                    Some(n) if (1..=100).contains(&n) => {}
                    _ => return Err(err_at("NF-ACT-006", "$.args.limit", "query.args.limit 必须是 1..=100 的整数")),
                }
            }
        }
        "validate" => {
            only_args(args, &["required_terms", "forbid_terms", "min_slots", "min_blocks"], kind)?;
            for k in ["required_terms", "forbid_terms"] {
                if let Some(v) = args.get(k) {
                    let Some(arr) = v.as_array() else {
                        return Err(err_at("NF-ACT-006", &format!("$.args.{k}"), format!("validate.args.{k} 必须是 string 数组")));
                    };
                    if arr.len() > 50 {
                        return Err(err_at("NF-ACT-006", &format!("$.args.{k}"), format!("validate.args.{k} 最多 50 项")));
                    }
                    for (i, t) in arr.iter().enumerate() {
                        match t.as_str() {
                            Some(s) if !s.trim().is_empty() => {}
                            _ => return Err(err_at("NF-ACT-006", &format!("$.args.{k}[{i}]"), format!("validate.args.{k}[{i}] 必须是非空 string"))),
                        }
                    }
                }
            }
            for k in ["min_slots", "min_blocks"] {
                if let Some(v) = args.get(k) {
                    if v.as_u64().is_none() {
                        return Err(err_at("NF-ACT-006", &format!("$.args.{k}"), format!("validate.args.{k} 必须是非负整数")));
                    }
                }
            }
        }
        _ => return Err(err_at("NF-ACT-002", "$.kind", format!("未注册的 AI 动作 kind：{kind:?}"))),
    }
    Ok(())
}

// ================================================================ typed transforms

struct Change {
    doc: Value,
    affected: Vec<Value>,
    summary: String,
}

fn find_index(arr: &[Value], key: &str, id: &str) -> Option<usize> {
    arr.iter().position(|it| it.get(key).and_then(Value::as_str) == Some(id))
}

fn apply_mutation(doc: &Value, kind: &str, args: &Value, action_id: &str, created_at: &str) -> Result<Change, CoreError> {
    let mut after = doc.clone();
    match kind {
        "slot-edit" => {
            let slot = arg_str(args, "slot", kind, true)?;
            let text = arg_str(args, "text", kind, true)?;
            let arr: Vec<Value> = after.get("slots").and_then(Value::as_array).cloned().unwrap_or_default();
            let Some(idx) = find_index(&arr, "id", &slot) else {
                return Err(err_at("NF-ACT-006", "$.args.slot", format!("slot-edit 目标槽位不存在：{slot}（文档 slots 中无此 id）")));
            };
            let old_text = sv(&arr[idx], "text").to_string();
            if old_text == text {
                return Err(err_at("NF-ACT-006", "$.args.text", format!("slot-edit 不改变槽位 {slot} 的文本（新旧相同）；无需 preview/apply")));
            }
            let before_d = sha_text(&old_text);
            let after_d = sha_text(&text);
            if let Some(item) = after.get_mut("slots").and_then(Value::as_array_mut).and_then(|a| a.get_mut(idx)) {
                item["text"] = json!(text);
            }
            let affected = vec![json!({"kind":"slot","id":slot,"path":format!("$.slots[{idx}].text"),"op":"edit","before_digest":before_d,"after_digest":after_d})];
            let summary = format!("slot-edit {slot}: {} 字符 → {} 字符（$.slots[{idx}].text）", old_text.chars().count(), text.chars().count());
            Ok(Change { doc: after, affected, summary })
        }
        "block-rewrite" => {
            let block = arg_str(args, "block_id", kind, true)?;
            let text = arg_str(args, "text", kind, true)?;
            let arr: Vec<Value> = after.get("blocks").and_then(Value::as_array).cloned().unwrap_or_default();
            let Some(idx) = find_index(&arr, "id", &block) else {
                return Err(err_at("NF-ACT-006", "$.args.block_id", format!("block-rewrite 选中的块不存在：{block}（文档 blocks 中无此 id）")));
            };
            let old_text = sv(&arr[idx], "text").to_string();
            if old_text == text {
                return Err(err_at("NF-ACT-006", "$.args.text", format!("block-rewrite 不改变块 {block} 的文本（新旧相同）；无需 preview/apply")));
            }
            let before_d = sha_text(&old_text);
            let after_d = sha_text(&text);
            if let Some(item) = after.get_mut("blocks").and_then(Value::as_array_mut).and_then(|a| a.get_mut(idx)) {
                item["text"] = json!(text);
            }
            let affected = vec![json!({"kind":"block","id":block,"path":format!("$.blocks[{idx}].text"),"op":"rewrite","before_digest":before_d,"after_digest":after_d})];
            let summary = format!("block-rewrite {block}: {} 字符 → {} 字符（$.blocks[{idx}].text）", old_text.chars().count(), text.chars().count());
            Ok(Change { doc: after, affected, summary })
        }
        "suggestion-insert" => {
            let block = arg_str(args, "block_id", kind, true)?;
            let text = arg_str(args, "text", kind, true)?;
            let rationale: Value = match args.get("rationale") {
                Some(Value::String(s)) => json!(s),
                _ => Value::Null,
            };
            let blocks: Vec<Value> = after.get("blocks").and_then(Value::as_array).cloned().unwrap_or_default();
            if find_index(&blocks, "id", &block).is_none() {
                return Err(err_at("NF-ACT-006", "$.args.block_id", format!("suggestion-insert 所挂的块不存在：{block}（文档 blocks 中无此 id）")));
            }
            let seed = json!({"action_id": action_id, "block_id": block, "text": text});
            let sid = format!("sg_{}", &dg(&seed)[..16]);
            let suggestions_len = after.get("suggestions").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
            let item = json!({
                "id": sid, "block_id": block, "text": text, "rationale": rationale,
                "status": "open", "created_at": created_at, "action_id": action_id
            });
            if let Some(arr) = after.get_mut("suggestions").and_then(Value::as_array_mut) {
                arr.push(item);
            }
            let affected = vec![json!({"kind":"suggestion","id":sid,"path":format!("$.suggestions[{suggestions_len}]"),"op":"insert","before_digest":Value::Null,"after_digest":sha_text(&text)})];
            let summary = format!("suggestion-insert {sid} on block {block}（$.suggestions[{suggestions_len}]，不改 block 正文）");
            Ok(Change { doc: after, affected, summary })
        }
        _ => Err(err_at("NF-ACT-002", "$.kind", format!("kind {kind} 不是 mutating 类型化操作"))),
    }
}

// ================================================================ read-only kinds (query / validate)

fn collect_texts(doc: &Value) -> Vec<(String, String, String, String)> {
    // (kind, id, path, text): slots → blocks → suggestions
    let mut out = Vec::new();
    if let Some(arr) = doc.get("slots").and_then(Value::as_array) {
        for (i, it) in arr.iter().enumerate() {
            out.push(("slot".to_string(), sv(it, "id").to_string(), format!("$.slots[{i}].text"), sv(it, "text").to_string()));
        }
    }
    if let Some(arr) = doc.get("blocks").and_then(Value::as_array) {
        for (i, it) in arr.iter().enumerate() {
            out.push(("block".to_string(), sv(it, "id").to_string(), format!("$.blocks[{i}].text"), sv(it, "text").to_string()));
        }
    }
    if let Some(arr) = doc.get("suggestions").and_then(Value::as_array) {
        for (i, it) in arr.iter().enumerate() {
            out.push(("suggestion".to_string(), sv(it, "id").to_string(), format!("$.suggestions[{i}].text"), sv(it, "text").to_string()));
        }
    }
    out
}

fn excerpt_of(text: &str, max_chars: usize) -> String {
    let chars: Vec<char> = text.chars().collect();
    if chars.len() <= max_chars {
        text.to_string()
    } else {
        let mut s: String = chars[..max_chars].iter().collect();
        s.push('…');
        s
    }
}

fn run_query(doc: &Value, args: &Value) -> Value {
    let q = sv(args, "query");
    let scope = args.get("scope").and_then(Value::as_str).unwrap_or("all");
    let case_sensitive = args.get("case_sensitive").and_then(Value::as_bool).unwrap_or(false);
    let limit = args.get("limit").and_then(Value::as_u64).unwrap_or(20) as usize;
    let needle = if case_sensitive { q.to_string() } else { q.to_lowercase() };
    let mut total = 0usize;
    let mut hits: Vec<Value> = Vec::new();
    for (kind, id, path, text) in collect_texts(doc) {
        if scope != "all" && scope != format!("{kind}s") {
            continue;
        }
        let hay = if case_sensitive { text.clone() } else { text.to_lowercase() };
        if hay.contains(&needle) {
            total += 1;
            if hits.len() < limit {
                hits.push(json!({"kind": kind, "id": id, "path": path, "excerpt": excerpt_of(&text, 120)}));
            }
        }
    }
    json!({
        "query": q, "scope": scope, "case_sensitive": case_sensitive, "limit": limit,
        "total": total, "count": hits.len(), "truncated": total > hits.len(), "hits": hits
    })
}

fn run_validate(doc: &Value, args: &Value, schema_issues: &[crate::schema::SchemaIssue]) -> Value {
    let mut issues: Vec<Value> = Vec::new();
    for i in schema_issues {
        issues.push(issue("NF-ACT-003", &i.path, &i.message, "按 app/schema/nf-ai-doc.schema.json 修文档（schema/title/slots/blocks/suggestions 及条目字段）"));
    }
    let mut ids_seen: BTreeMap<String, &'static str> = BTreeMap::new();
    let mut summary = json!({"slots": 0, "blocks": 0, "suggestions": 0, "chars": 0});
    if doc.get("schema").and_then(Value::as_str) == Some("nf-ai-doc/1") {
        let slots = doc.get("slots").and_then(Value::as_array).cloned().unwrap_or_default();
        let blocks = doc.get("blocks").and_then(Value::as_array).cloned().unwrap_or_default();
        let sug = doc.get("suggestions").and_then(Value::as_array).cloned().unwrap_or_default();
        let mut chars = 0usize;
        let mut block_ids: Vec<String> = Vec::new();
        for (i, b) in blocks.iter().enumerate() {
            let id = sv(b, "id").to_string();
            if id.is_empty() {
                issues.push(issue("NF-ACT-003", &format!("$.blocks[{i}].id"), "block.id 为空", "补 block.id（非空且唯一）"));
            }
            if ids_seen.insert(id.clone(), "block").is_some() {
                issues.push(issue("NF-ACT-003", &format!("$.blocks[{i}].id"), format!("id 重复：{id}"), "所有 slot/block/suggestion id 必须唯一"));
            }
            if block_ids.contains(&id) { /* duplicate already reported */ }
            block_ids.push(id);
            chars += sv(b, "text").chars().count();
        }
        for (i, s) in slots.iter().enumerate() {
            let id = sv(s, "id").to_string();
            if id.is_empty() {
                issues.push(issue("NF-ACT-003", &format!("$.slots[{i}].id"), "slot.id 为空", "补 slot.id（非空且唯一）"));
            }
            if ids_seen.insert(id.clone(), "slot").is_some() {
                issues.push(issue("NF-ACT-003", &format!("$.slots[{i}].id"), format!("id 重复：{id}"), "所有 slot/block/suggestion id 必须唯一"));
            }
            chars += sv(s, "text").chars().count();
        }
        for (i, s) in sug.iter().enumerate() {
            let id = sv(s, "id").to_string();
            if ids_seen.insert(id.clone(), "suggestion").is_some() {
                issues.push(issue("NF-ACT-003", &format!("$.suggestions[{i}].id"), format!("id 重复：{id}"), "所有 slot/block/suggestion id 必须唯一"));
            }
            let bid = sv(s, "block_id");
            if !block_ids.iter().any(|b| b == bid) {
                issues.push(issue("NF-ACT-003", &format!("$.suggestions[{i}].block_id"), format!("suggestion 指向不存在的 block：{bid}"), "block_id 必须是文档 blocks 里已有的 id"));
            }
        }
        summary = json!({"slots": slots.len(), "blocks": blocks.len(), "suggestions": sug.len(), "chars": chars});
        if let Some(min) = args.get("min_slots").and_then(Value::as_u64) {
            if (slots.len() as u64) < min {
                issues.push(issue("NF-ACT-006", "$.slots", format!("slots 数量 {} < min_slots {min}", slots.len()), "增加槽位或放宽 validate.args.min_slots"));
            }
        }
        if let Some(min) = args.get("min_blocks").and_then(Value::as_u64) {
            if (blocks.len() as u64) < min {
                issues.push(issue("NF-ACT-006", "$.blocks", format!("blocks 数量 {} < min_blocks {min}", blocks.len()), "增加块或放宽 validate.args.min_blocks"));
            }
        }
        let all_text: String = collect_texts(doc).into_iter().map(|(_, _, _, t)| t).collect::<Vec<_>>().join("\n");
        let lower = all_text.to_lowercase();
        if let Some(arr) = args.get("required_terms").and_then(Value::as_array) {
            for (i, t) in arr.iter().enumerate() {
                let term = t.as_str().unwrap_or("");
                let found = all_text.contains(term) || lower.contains(&term.to_lowercase());
                if !found {
                    issues.push(issue("NF-ACT-006", &format!("$.args.required_terms[{i}]"), format!("文档不含必需词：{term:?}"), "按 verify 目标补正文，或去掉该 required_terms"));
                }
            }
        }
        if let Some(arr) = args.get("forbid_terms").and_then(Value::as_array) {
            for (i, t) in arr.iter().enumerate() {
                let term = t.as_str().unwrap_or("");
                let found = all_text.contains(term) || lower.contains(&term.to_lowercase());
                if found {
                    issues.push(issue("NF-ACT-006", &format!("$.args.forbid_terms[{i}]"), format!("文档含禁用词：{term:?}"), "删掉禁用词或改 forbid_terms"));
                }
            }
        }
    }
    let valid = issues.is_empty();
    json!({
        "valid": valid, "issues": issues, "summary": summary,
        "checked": ["doc_schema", "unique_ids", "suggestion_block_refs", "min_counts", "required_terms", "forbid_terms"]
    })
}

// ================================================================ journal model

fn journal_path(root: &Path, sid: &str) -> PathBuf {
    root.join(SESSIONS_DIR).join(sid).join("journal.json")
}

fn journal_digest_of(j: &Value) -> String {
    let mut c = j.clone();
    if let Some(o) = c.as_object_mut() {
        o.remove("journal_digest");
        o.remove("updated_at");
    }
    dg(&c)
}

fn entry_digest_of(entry: &Value) -> String {
    let mut c = entry.clone();
    if let Some(o) = c.as_object_mut() {
        o.remove("entry_digest");
    }
    dg(&c)
}

fn verify_journal(j: &Value) -> Result<(), CoreError> {
    if let Some(i) = validate(JOURNAL_SCHEMA_NAME, j).into_iter().next() {
        return Err(CoreError::new("NF-ACT-042").with_message(format!("journal 结构不合 nf-action-journal/1（{}）：{}", i.path, i.message)).at(i.path));
    }
    let entries = j.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut prev = GENESIS.to_string();
    for (i, e) in entries.iter().enumerate() {
        let seq = e.get("seq").and_then(Value::as_u64).unwrap_or(0);
        if seq != (i as u64 + 1) {
            return Err(err_at("NF-ACT-041", &format!("$.entries[{i}].seq"), format!("journal seq 断链：entries[{i}].seq={seq}，应为 {}", i + 1)));
        }
        if sv(e, "prev_digest") != prev {
            return Err(err_at("NF-ACT-041", &format!("$.entries[{i}].prev_digest"), format!("journal prev_digest 断链：entries[{i}].prev_digest 不等于前一项 entry_digest")));
        }
        let stored = sv(e, "entry_digest");
        let calc = entry_digest_of(e);
        if stored != calc {
            return Err(err_at("NF-ACT-040", &format!("$.entries[{i}].entry_digest"), format!("journal entries[{i}] 被改：entry_digest 复算不符（stored {stored}，重算 {calc}）")));
        }
        prev = stored.to_string();
    }
    if sv(j, "head_digest") != prev {
        return Err(err_at("NF-ACT-040", "$.head_digest", format!("journal head_digest 与末项 entry_digest 不符（被改）：{}", sv(j, "head_digest"))));
    }
    let jd = journal_digest_of(j);
    if sv(j, "journal_digest") != jd {
        return Err(err_at("NF-ACT-040", "$.journal_digest", format!("journal_digest 复算不符（被改）：stored {}，重算 {jd}", sv(j, "journal_digest"))));
    }
    Ok(())
}

fn read_journal_file(root: &Path, sid: &str) -> Result<Option<Value>, CoreError> {
    if !valid_session_id(sid) {
        return Err(err_at("NF-ACT-001", "$.session_id", format!("session_id 非法：{sid:?}（应为 as_<16 位小写 hex>）")));
    }
    let p = journal_path(root, sid);
    if !p.exists() {
        return Ok(None);
    }
    let bytes = fs::read(&p).map_err(|e| CoreError::new("NF-ACT-042").with_message(format!("读取 journal 失败（{sid}）：{e}")).at("$.journal"))?;
    let j: Value = serde_json::from_slice(&bytes).map_err(|e| CoreError::new("NF-ACT-042").with_message(format!("journal 不是合法 JSON（{sid}）：{e}")).at("$.journal"))?;
    if j.get("schema").and_then(Value::as_str) != Some("nf-action-journal/1") {
        return Err(CoreError::new("NF-ACT-042").with_message(format!("journal schema 必须是 nf-action-journal/1（{sid}）")).at("$.schema"));
    }
    if sv(&j, "session_id") != sid {
        return Err(CoreError::new("NF-ACT-042").with_message(format!("journal.session_id 与目录名不符（{sid}）")).at("$.session_id"));
    }
    verify_journal(&j)?;
    Ok(Some(j))
}

fn load_journal(root: &Path, sid: &str) -> Result<Value, CoreError> {
    match read_journal_file(root, sid)? {
        Some(j) => Ok(j),
        None => Err(err_at("NF-ACT-004", "$.session_id", format!("会话 {sid} 不存在（<root>/{SESSIONS_DIR}/{sid}/journal.json 未找到）；先 action-preview 创建"))),
    }
}

fn new_journal(sid: &str, actor: &Value, goal: Option<&str>, at: &str) -> Value {
    let mut j = json!({
        "schema": "nf-action-journal/1", "session_id": sid, "actor": actor,
        "goal": goal, "created_at": at, "updated_at": at,
        "entries": [], "head_digest": GENESIS, "journal_digest": ""
    });
    let d = journal_digest_of(&j);
    j["journal_digest"] = json!(d);
    j
}

fn append_events(mut j: Value, new_events: Vec<Value>, at: &str) -> Result<Value, CoreError> {
    let mut entries = j.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut head = match entries.last() {
        Some(e) => sv(e, "entry_digest").to_string(),
        None => GENESIS.to_string(),
    };
    let mut next_seq = entries.len() as u64 + 1;
    for ev in new_events {
        let mut e = ev;
        if let Some(o) = e.as_object_mut() {
            o.insert("seq".to_string(), json!(next_seq));
            o.insert("prev_digest".to_string(), json!(head));
        }
        let d = entry_digest_of(&e);
        if let Some(o) = e.as_object_mut() {
            o.insert("entry_digest".to_string(), json!(d));
        }
        head = d;
        entries.push(e);
        next_seq += 1;
    }
    j["entries"] = Value::Array(entries);
    j["head_digest"] = json!(head);
    j["updated_at"] = json!(at);
    let jd = journal_digest_of(&j);
    j["journal_digest"] = json!(jd);
    self_check(JOURNAL_SCHEMA_NAME, &j)?;
    Ok(j)
}

fn save_journal(root: &Path, j: &Value) -> Result<(), CoreError> {
    let sid = sv(j, "session_id");
    let p = journal_path(root, sid);
    write_json(&p, j)
}

/// 从 journal 事件重建 action 投影（status/events/result_digest/redo_count 等都由事件合成）。
fn project_journal(j: &Value) -> Result<(BTreeMap<String, Value>, Vec<String>), CoreError> {
    let mut map: BTreeMap<String, Value> = BTreeMap::new();
    let mut order: Vec<String> = Vec::new();
    let entries = j.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
    for e in &entries {
        let ev = sv(e, "event").to_string();
        let aid = sv(e, "action_id").to_string();
        let at = sv(e, "at").to_string();
        let by = sv(e, "by").to_string();
        let seq = e.get("seq").and_then(Value::as_u64).unwrap_or(0);
        let event_obj = json!({"seq": seq, "event": ev.clone(), "at": at.clone(), "by": by.clone()});
        if ev == "preview" {
            let mut a = e.pointer("/payload/action").cloned().ok_or_else(|| err("NF-ACT-042", format!("journal 事件 seq={seq} 的 preview payload 缺 action")))?;
            if sv(&a, "action_id") != aid {
                return Err(err("NF-ACT-042", format!("journal preview 事件 action_id 与 payload.action.action_id 不符（seq={seq}）")));
            }
            if let Some(o) = a.as_object_mut() {
                o.insert("status".to_string(), json!("previewed"));
                o.insert("result".to_string(), Value::Null);
                o.insert("result_digest".to_string(), Value::Null);
                o.insert("applied_at".to_string(), Value::Null);
                o.insert("applied_by".to_string(), Value::Null);
                o.insert("undone_at".to_string(), Value::Null);
                o.insert("undone_by".to_string(), Value::Null);
                o.insert("rejected_at".to_string(), Value::Null);
                o.insert("rejection_reason".to_string(), Value::Null);
                o.insert("redo_count".to_string(), json!(0));
                o.insert("events".to_string(), json!([event_obj]));
                o.insert("already".to_string(), json!(false));
            }
            order.push(aid.clone());
            map.insert(aid, a);
        } else {
            let Some(a) = map.get_mut(&aid) else {
                return Err(err("NF-ACT-042", format!("journal 事件 seq={seq}（{ev}）引用了未 preview 的 action {aid}")));
            };
            let status = sv(a, "status").to_string();
            match ev.as_str() {
                "apply" => {
                    if status != "previewed" { return Err(err("NF-ACT-042", format!("journal 状态机非法：{aid} 在 status={status} 上出现 apply（seq={seq}）"))); }
                    let after_digest = sv(a.pointer("/preview/after_digest").unwrap_or(&Value::Null), "after_digest").to_string();
                    let rd = e.pointer("/payload/result_digest").and_then(Value::as_str).map(str::to_string).unwrap_or_else(|| after_digest.clone());
                    a["status"] = json!("applied");
                    a["result_digest"] = json!(rd);
                    a["applied_at"] = json!(at);
                    a["applied_by"] = json!(by);
                    a["undone_at"] = Value::Null;
                    a["undone_by"] = Value::Null;
                }
                "undo" => {
                    if status != "applied" { return Err(err("NF-ACT-042", format!("journal 状态机非法：{aid} 在 status={status} 上出现 undo（seq={seq}）"))); }
                    a["status"] = json!("undone");
                    a["result_digest"] = Value::Null;
                    a["undone_at"] = json!(at);
                    a["undone_by"] = json!(by);
                }
                "redo" => {
                    if status != "undone" { return Err(err("NF-ACT-042", format!("journal 状态机非法：{aid} 在 status={status} 上出现 redo（seq={seq}）"))); }
                    let after_digest = sv(a.get("preview").unwrap_or(&Value::Null), "after_digest").to_string();
                    let prev = a.get("redo_count").and_then(Value::as_u64).unwrap_or(0);
                    a["status"] = json!("applied");
                    a["result_digest"] = json!(after_digest);
                    a["applied_at"] = json!(at);
                    a["applied_by"] = json!(by);
                    a["undone_at"] = Value::Null;
                    a["undone_by"] = Value::Null;
                    a["redo_count"] = json!(prev + 1);
                }
                "reject" => {
                    if status != "previewed" { return Err(err("NF-ACT-042", format!("journal 状态机非法：{aid} 在 status={status} 上出现 reject（seq={seq}）"))); }
                    let reason = sv(e.pointer("/payload").unwrap_or(&Value::Null), "reason").to_string();
                    a["status"] = json!("rejected");
                    a["rejection_reason"] = json!(reason);
                    a["rejected_at"] = json!(at);
                }
                other => return Err(err("NF-ACT-042", format!("journal 含未知事件类型 {other}（seq={seq}）"))),
            }
            if let Some(evs) = a["events"].as_array_mut() {
                evs.push(event_obj);
            }
        }
    }
    Ok((map, order))
}

fn last_event_seq(action: &Value, names: &[&str]) -> u64 {
    let mut best = 0u64;
    if let Some(arr) = action.get("events").and_then(Value::as_array) {
        for e in arr {
            let ev = sv(e, "event");
            if names.contains(&ev) {
                let seq = e.get("seq").and_then(Value::as_u64).unwrap_or(0);
                if seq > best { best = seq; }
            }
        }
    }
    best
}

fn session_dirs(root: &Path) -> Vec<String> {
    let dir = root.join(SESSIONS_DIR);
    let mut out: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        for ent in rd.flatten() {
            let name = ent.file_name().to_string_lossy().to_string();
            if valid_session_id(&name) {
                out.push(name);
            }
        }
    }
    out.sort();
    out
}

fn locate_action_journal(root: &Path, action_id: &str, session_hint: Option<&str>) -> Result<(String, Value), CoreError> {
    if let Some(sid) = session_hint {
        let j = load_journal(root, sid)?;
        let (map, _) = project_journal(&j)?;
        if map.contains_key(action_id) {
            return Ok((sid.to_string(), j));
        }
        return Err(err_at("NF-ACT-004", "$.action_id", format!("会话 {sid} 中找不到动作 {action_id}")));
    }
    for sid in session_dirs(root) {
        let p = journal_path(root, &sid);
        if !p.is_file() { continue; }
        let j = load_journal(root, &sid)?;
        let (map, _) = project_journal(&j)?;
        if map.contains_key(action_id) {
            return Ok((sid, j));
        }
    }
    Err(err_at("NF-ACT-004", "$.action_id", format!("找不到动作 {action_id}（在 <root>/{SESSIONS_DIR}/*/journal.json 中）；用 nf action sessions 查会话")))
}

fn derive_session_id(actor: &Value, goal: Option<&str>, at: &str) -> String {
    let seed = json!({"actor": actor, "goal": goal, "at": at});
    format!("as_{}", &dg(&seed)[..16])
}

fn derive_action_id(session_id: &str, kind: &str, target: &str, args: &Value, actor: &Value, at: &str) -> String {
    let seed = json!({"session_id": session_id, "kind": kind, "target": target, "args": args, "actor": actor, "at": at});
    format!("aa_{}", &dg(&seed)[..16])
}

// ================================================================ kinds registry (static whitelist)

fn kinds_doc() -> Value {
    let kinds = json!([
        {
            "kind": "slot-edit", "mutating": true,
            "description": "改指定槽位文本（nf-ai-doc/1 slots[id].text）；args {slot, text}；preview 显示 before/after/diff/affected/digests；apply 需 confirm；可 undo/redo。",
            "target_schema": "nf-ai-doc/1",
            "required_args": ["slot", "text"], "optional_args": [],
            "arg_schema": {"type": "object", "additionalProperties": false, "required": ["slot", "text"], "properties": {"slot": {"type": "string", "minLength": 1}, "text": {"type": "string", "minLength": 1}}}
        },
        {
            "kind": "block-rewrite", "mutating": true,
            "description": "改写选中块文本（nf-ai-doc/1 blocks[id].text）；args {block_id, text}；preview 显示 before/after/diff/affected/digests；apply 需 confirm；可 undo/redo。",
            "target_schema": "nf-ai-doc/1",
            "required_args": ["block_id", "text"], "optional_args": [],
            "arg_schema": {"type": "object", "additionalProperties": false, "required": ["block_id", "text"], "properties": {"block_id": {"type": "string", "minLength": 1}, "text": {"type": "string", "minLength": 1}}}
        },
        {
            "kind": "suggestion-insert", "mutating": true,
            "description": "往 suggestions[] 追加一条建议（不改 block 正文）；args {block_id, text, rationale?}；preview/apply 才写 journal 和文档；可 undo/redo。",
            "target_schema": "nf-ai-doc/1",
            "required_args": ["block_id", "text"], "optional_args": ["rationale"],
            "arg_schema": {"type": "object", "additionalProperties": false, "required": ["block_id", "text"], "properties": {"block_id": {"type": "string", "minLength": 1}, "text": {"type": "string", "minLength": 1}, "rationale": {"type": ["string", "null"]}}}
        },
        {
            "kind": "query", "mutating": false,
            "description": "只读查询：在 slots/blocks/suggestions 中查文本（不写 journal/target/目录）；args {query, scope?, case_sensitive?, limit?}。",
            "target_schema": "nf-ai-doc/1",
            "required_args": ["query"], "optional_args": ["scope", "case_sensitive", "limit"],
            "arg_schema": {"type": "object", "additionalProperties": false, "required": ["query"], "properties": {"query": {"type": "string", "minLength": 1}, "scope": {"type": "string", "enum": ["all", "slots", "blocks", "suggestions"]}, "case_sensitive": {"type": "boolean"}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}}
        },
        {
            "kind": "validate", "mutating": false,
            "description": "只读校验文档结构/唯一 id/suggestion 引用 + 可选 required_terms/forbid_terms/min_slots/min_blocks（不写 journal/target/目录）。",
            "target_schema": "nf-ai-doc/1",
            "required_args": [], "optional_args": ["required_terms", "forbid_terms", "min_slots", "min_blocks"],
            "arg_schema": {"type": "object", "additionalProperties": false, "properties": {"required_terms": {"type": "array", "items": {"type": "string"}}, "forbid_terms": {"type": "array", "items": {"type": "string"}}, "min_slots": {"type": "integer", "minimum": 0}, "min_blocks": {"type": "integer", "minimum": 0}}}
        }
    ]);
    let kd = dg(&kinds);
    json!({"schema": "nf-action-kinds/1", "count": 5, "kinds": kinds, "kinds_digest": kd})
}

// ================================================================ action builder

fn build_readonly_action(kind: &str, actor: &Value, rel: &str, args: &Value, doc: &Value, schema_issues: &[crate::schema::SchemaIssue], at: &str, by: &str) -> Result<Value, CoreError> {
    let before_digest = dg(doc);
    let result = if kind == "query" {
        if !schema_issues.is_empty() {
            return Err(err_at("NF-ACT-003", "$.target", format!("nf-ai-doc/1 不合法（{}）：{}", schema_issues[0].path, schema_issues[0].message)));
        }
        run_query(doc, args)
    } else {
        run_validate(doc, args, schema_issues)
    };
    let result_digest = dg(&result);
    let seed = json!({"session_id": Value::Null, "kind": kind, "target": rel, "args": args, "actor": actor, "at": at});
    let action_id = format!("aa_{}", &dg(&seed)[..16]);
    let summary = if kind == "query" {
        format!("query: '{}' → {} 命中 / 共 {}（只读，零写）", sv(args, "query"), result.get("count").and_then(Value::as_u64).unwrap_or(0), result.get("total").and_then(Value::as_u64).unwrap_or(0))
    } else {
        format!("validate: valid={} issues={}（只读，零写）", result.get("valid").and_then(Value::as_bool).unwrap_or(false), result.get("issues").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0))
    };
    let action = json!({
        "schema": "nf-ai-action/1", "action_id": action_id,
        "journaled": false, "read_only": true,
        "session_id": Value::Null, "seq": Value::Null,
        "kind": kind, "actor": actor, "target": {"path": rel}, "args": args,
        "precondition": {"before_digest": before_digest, "session_head_digest": Value::Null},
        "status": "applied",
        "preview": {
            "before_digest": before_digest, "after_digest": before_digest, "changed": false,
            "affected": [], "diff": Value::Null, "before_text": Value::Null, "after_text": Value::Null,
            "summary": summary
        },
        "result": result, "result_digest": result_digest,
        "created_at": at, "by": by,
        "applied_at": Value::Null, "applied_by": Value::Null,
        "undone_at": Value::Null, "undone_by": Value::Null,
        "rejected_at": Value::Null, "rejection_reason": Value::Null,
        "redo_count": 0, "events": [], "already": false
    });
    Ok(action)
}

// ================================================================ ops: preview

pub fn ai_action_preview_op(req: &Value) -> OpOutcome {
    let Some(ro) = req.as_object() else {
        return Err(err("NF-ACT-001", "action-preview 请求必须是 JSON object"));
    };
    let root = req_root(req)?;
    let kind = need_str(req, "kind")?;
    if !ACTION_KINDS.contains(&kind.as_str()) {
        return Err(err_at("NF-ACT-002", "$.kind", format!("未注册的 AI 动作 kind：{kind:?} 被拒绝（白名单只有 slot-edit/block-rewrite/suggestion-insert/query/validate；append-text 等自由写后门一律不接受）")));
    }
    let actor_raw = ro.get("actor").ok_or_else(|| err_at("NF-ACT-001", "$.actor", "缺必填字段 actor（{agent: ..., model?}）"))?;
    let actor = normalize_actor(actor_raw)?;
    let args = match ro.get("args") {
        Some(Value::Object(_)) => ro.get("args").cloned().unwrap_or_else(|| json!({})),
        Some(_) => return Err(err_at("NF-ACT-001", "$.args", "args 必须是 object（kind 的类型化参数）")),
        None => return Err(err_at("NF-ACT-001", "$.args", "缺必填字段 args（kind 的类型化参数；如 {\"slot\":\"SLT-01\",\"text\":\"…\"}）")),
    };
    check_args(&kind, &args)?;
    let rel = target_path_of(req)?;
    let at = opt_str(req, "at")?.unwrap_or_else(now_iso);
    let by = opt_str(req, "by")?.unwrap_or_else(|| sv(&actor, "agent").to_string());

    if kind == "query" || kind == "validate" {
        // 只读 kind：不建 session 目录、不写 journal、不写 target。
        let raw = read_doc_raw(&root, &rel)?;
        let schema_issues = validate(DOC_SCHEMA_NAME, &raw);
        let action = build_readonly_action(&kind, &actor, &rel, &args, &raw, &schema_issues, &at, &by)?;
        self_check(ACTION_SCHEMA_NAME, &action)?;
        return Ok((0, action));
    }

    let doc = read_doc(&root, &rel)?;
    let before_digest = dg(&doc);
    let goal = opt_str(req, "goal")?;
    let session_id = match opt_str(req, "session_id")? {
        Some(s) => {
            if !valid_session_id(&s) {
                return Err(err_at("NF-ACT-001", "$.session_id", format!("session_id 非法：{s:?}（应为 as_<16 位小写 hex>；首次会话可省略，由 actor/goal/at 派生）")));
            }
            s
        }
        None => derive_session_id(&actor, goal.as_deref(), &at),
    };
    let existing = read_journal_file(&root, &session_id)?;
    let action_id = derive_action_id(&session_id, &kind, &rel, &args, &actor, &at);
    if let Some(j) = &existing {
        let (map, _) = project_journal(j)?;
        if let Some(a) = map.get(&action_id) {
            let mut out = a.clone();
            out["already"] = json!(true);
            self_check(ACTION_SCHEMA_NAME, &out)?;
            return Ok((0, out));
        }
    }
    let change = apply_mutation(&doc, &kind, &args, &action_id, &at)?;
    let after = &change.doc;
    let after_digest = dg(after);
    if after_digest == before_digest {
        return Err(err_at("NF-ACT-006", "$.args", "动作不改变 target（after_digest == before_digest）；无需 preview/apply"));
    }
    let before_text = canonical_string_allow_float(&doc);
    let after_text = canonical_string_allow_float(after);
    let mut diff = crate::assembly_diff::line_diff_value(&before_text, &after_text, 2);
    if let Some(o) = diff.as_object_mut() {
        o.insert("before_digest".to_string(), json!(before_digest));
        o.insert("after_digest".to_string(), json!(after_digest));
        o.insert("changed".to_string(), json!(true));
    }
    let preview = json!({
        "before_digest": before_digest, "after_digest": after_digest, "changed": true,
        "affected": change.affected, "diff": diff,
        "before_text": before_text, "after_text": after_text, "summary": change.summary
    });
    let next_seq = existing.as_ref().and_then(|j| j.get("entries").and_then(Value::as_array)).map(|a| a.len() as u64 + 1).unwrap_or(1);
    let head = existing.as_ref().map(|j| sv(j, "head_digest").to_string()).unwrap_or_else(|| GENESIS.to_string());
    let action = json!({
        "schema": "nf-ai-action/1", "action_id": action_id,
        "journaled": true, "read_only": false,
        "session_id": session_id, "seq": next_seq,
        "kind": kind, "actor": actor, "target": {"path": rel}, "args": args,
        "precondition": {"before_digest": before_digest, "session_head_digest": head},
        "status": "previewed", "preview": preview,
        "result": Value::Null, "result_digest": Value::Null,
        "created_at": at, "by": by,
        "applied_at": Value::Null, "applied_by": Value::Null,
        "undone_at": Value::Null, "undone_by": Value::Null,
        "rejected_at": Value::Null, "rejection_reason": Value::Null,
        "redo_count": 0, "events": [], "already": false
    });
    self_check(ACTION_SCHEMA_NAME, &action)?;
    let base = match existing {
        Some(j) => j,
        None => new_journal(&session_id, &actor, goal.as_deref(), &at),
    };
    let ev = json!({"event": "preview", "action_id": action_id, "at": at, "by": by, "payload": {"action": action}});
    let j = append_events(base, vec![ev], &at)?;
    save_journal(&root, &j)?;
    let (map, _) = project_journal(&j)?;
    let out = map.get(&action_id).cloned().ok_or_else(|| err("NF-ACT-032", "preview 后投影不到 action"))?;
    self_check(ACTION_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

// ================================================================ ops: show

pub fn ai_action_show_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let action_id_opt = opt_str(req, "action_id")?;
    if let Some(aid) = action_id_opt {
        if !valid_action_id(&aid) {
            return Err(err_at("NF-ACT-001", "$.action_id", format!("action_id 非法：{aid:?}（应为 aa_<16 位小写 hex>）")));
        }
        let (_sid, j) = locate_action_journal(&root, &aid, opt_str(req, "session_id")?.as_deref())?;
        let (map, _) = project_journal(&j)?;
        let a = map.get(&aid).cloned().ok_or_else(|| err_at("NF-ACT-004", "$.action_id", format!("找不到动作 {aid}")))?;
        self_check(ACTION_SCHEMA_NAME, &a)?;
        return Ok((0, a));
    }
    if let Some(sid) = opt_str(req, "session_id")? {
        let seq = opt_u64(req, "seq")?.ok_or_else(|| err_at("NF-ACT-001", "$.seq", "按 session 查询 action-show 需要 seq（事件序号）或直接给 action_id"))?;
        let j = load_journal(&root, &sid)?;
        let entries = j.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
        let hit = entries.iter().find(|e| e.get("seq").and_then(Value::as_u64) == Some(seq)).cloned();
        let Some(ev) = hit else {
            return Err(err_at("NF-ACT-004", "$.seq", format!("会话 {sid} 没有 seq={seq} 的事件（总事件数 {}）", entries.len())));
        };
        let aid = sv(&ev, "action_id").to_string();
        let (map, _) = project_journal(&j)?;
        let a = map.get(&aid).cloned().ok_or_else(|| err_at("NF-ACT-004", "$.action_id", format!("找不到动作 {aid}")))?;
        self_check(ACTION_SCHEMA_NAME, &a)?;
        return Ok((0, a));
    }
    Err(err_at("NF-ACT-001", "$.action_id", "缺 action_id（或 session_id + seq）"))
}

// ================================================================ ops: journal / sessions / kinds

pub fn ai_action_journal_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let sid = need_str(req, "session_id")?;
    if !valid_session_id(&sid) {
        return Err(err_at("NF-ACT-001", "$.session_id", format!("session_id 非法：{sid:?}（应为 as_<16 位小写 hex>）")));
    }
    let j = load_journal(&root, &sid)?;
    self_check(JOURNAL_SCHEMA_NAME, &j)?;
    Ok((0, j))
}

pub fn ai_action_sessions_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let mut sessions: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for sid in session_dirs(&root) {
        let jp = journal_path(&root, &sid);
        if !jp.is_file() {
            invalid.push(json!({"path": format!("{SESSIONS_DIR}/{sid}/journal.json"), "code": "NF-ACT-042", "message": "会话目录缺 journal.json", "fix": "删除空目录或恢复 journal.json"}));
            continue;
        }
        match read_journal_file(&root, &sid) {
            Ok(Some(j)) => match project_journal(&j) {
                Ok((map, _)) => {
                    let mut previewed = 0u64; let mut applied = 0u64; let mut undone = 0u64; let mut rejected = 0u64;
                    for a in map.values() {
                        match sv(a, "status") {
                            "previewed" => previewed += 1,
                            "applied" => applied += 1,
                            "undone" => undone += 1,
                            "rejected" => rejected += 1,
                            _ => {}
                        }
                    }
                    sessions.push(json!({
                        "session_id": sid, "entry_count": j.get("entries").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0),
                        "action_count": map.len(), "previewed": previewed, "applied": applied, "undone": undone, "rejected": rejected,
                        "created_at": sv(&j, "created_at"), "updated_at": sv(&j, "updated_at"), "head_digest": sv(&j, "head_digest")
                    }));
                }
                Err(e) => invalid.push(json!({"path": format!("{SESSIONS_DIR}/{sid}/journal.json"), "code": e.code, "message": e.message, "fix": e.fix})),
            },
            Ok(None) => {
                invalid.push(json!({"path": format!("{SESSIONS_DIR}/{sid}/journal.json"), "code": "NF-ACT-042", "message": "journal.json 不存在", "fix": "恢复 journal.json 或删除该会话目录"}));
            }
            Err(e) => invalid.push(json!({"path": format!("{SESSIONS_DIR}/{sid}/journal.json"), "code": e.code, "message": e.message, "fix": e.fix})),
        }
    }
    let digest = dg(&json!({"sessions": sessions}));
    let report = json!({"schema": "nf-action-session-list/1", "count": sessions.len(), "sessions": sessions, "invalid": invalid, "sessions_digest": digest});
    self_check(SESSION_LIST_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

pub fn ai_action_kinds_op(_req: &Value) -> OpOutcome {
    let doc = kinds_doc();
    self_check(KINDS_SCHEMA_NAME, &doc)?;
    Ok((0, doc))
}

// ================================================================ replay simulation

struct Replay {
    states: BTreeMap<String, String>,
    recorded: BTreeMap<String, String>,
    steps: Vec<Value>,
}

fn replay_journal(j: &Value, map: &BTreeMap<String, Value>, to_seq: usize) -> Result<Replay, CoreError> {
    let entries = j.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut states: BTreeMap<String, String> = BTreeMap::new();
    let mut recorded: BTreeMap<String, String> = BTreeMap::new();
    let mut steps: Vec<Value> = Vec::new();
    for (i, e) in entries.iter().enumerate() {
        if i >= to_seq { break; }
        let seq = (i + 1) as u64;
        let ev = sv(e, "event").to_string();
        let aid = sv(e, "action_id").to_string();
        let Some(a) = map.get(&aid) else {
            return Err(err("NF-ACT-042", format!("journal 事件 seq={seq} 引用不存在的 action {aid}")));
        };
        let rel = sv(a.get("target").unwrap_or(&Value::Null), "path").to_string();
        let preview = a.get("preview").cloned().unwrap_or(Value::Null);
        let before_digest = sv(&preview, "before_digest").to_string();
        let after_digest = sv(&preview, "after_digest").to_string();
        let before_text = sv(&preview, "before_text").to_string();
        let after_text = sv(&preview, "after_text").to_string();
        // 内容自洽：before/after 快照的 digest 必须等于记录的 digest（与事件哈希链互补）
        let before_ok = sha_text(&before_text) == before_digest;
        let after_ok = sha_text(&after_text) == after_digest;
        if !before_ok || !after_ok {
            return Err(err("NF-ACT-040", format!("journal action {aid} 的 before_text/after_text 快照与 digest 不符（preview 内容被改）")));
        }
        match ev.as_str() {
            "preview" => {
                if !states.contains_key(&rel) {
                    states.insert(rel.clone(), before_text.clone());
                    recorded.insert(rel.clone(), before_digest.clone());
                }
            }
            "apply" | "redo" => {
                states.insert(rel.clone(), after_text.clone());
                recorded.insert(rel.clone(), after_digest.clone());
            }
            "undo" => {
                states.insert(rel.clone(), before_text.clone());
                recorded.insert(rel.clone(), before_digest.clone());
            }
            "reject" => {}
            other => return Err(err("NF-ACT-042", format!("journal 含未知事件类型 {other}（seq={seq}）"))),
        }
        let sd = states.get(&rel).map(|t| sha_text(t));
        steps.push(json!({"seq": seq, "event": ev, "action_id": aid, "target_path": rel, "state_digest": sd}));
    }
    Ok(Replay { states, recorded, steps })
}

pub fn ai_action_replay_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let sid = need_str(req, "session_id")?;
    if !valid_session_id(&sid) {
        return Err(err_at("NF-ACT-001", "$.session_id", format!("session_id 非法：{sid:?}（应为 as_<16 位小写 hex>）")));
    }
    let j = load_journal(&root, &sid)?;
    let (map, _) = project_journal(&j)?;
    let total = j.get("entries").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
    let to_seq = opt_u64(req, "to_seq")?.map(|n| n as usize).unwrap_or(total);
    if to_seq > total {
        return Err(err_at("NF-ACT-001", "$.to_seq", format!("to_seq={to_seq} 超出 journal 事件总数 {total}")));
    }
    let rp = replay_journal(&j, &map, to_seq)?;
    let mut states_out: Vec<Value> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    for (path, text) in &rp.states {
        let replayed = sha_text(text);
        let live = state_digest(&root, path);
        let matches_live = live.as_deref() == Some(replayed.as_str());
        let rec = rp.recorded.get(path).cloned().unwrap_or_default();
        let matches_journal = rec == replayed;
        if !matches_journal {
            issues.push(issue("NF-ACT-040", "$.states", format!("replay 状态 digest {replayed} 与 journal 记录摘要 {rec} 不符（{path}）"), "journal 被改/损坏；恢复原 journal 或重新 preview/apply"));
        }
        if !matches_live {
            issues.push(issue("NF-ACT-020", "$.states", format!("target {path} 当前摘要 {:?} 与 replay 重建摘要 {replayed} 不符（stale/drift）", live), "target 被外部改动或未按 journal 应用；用 live 摘要重新 preview 新动作，或恢复目标文件"));
        }
        states_out.push(json!({"path": path, "replayed_digest": replayed, "live_digest": live, "matches_live": matches_live, "matches_journal": matches_journal}));
    }
    let ok = issues.is_empty();
    let mut report = json!({
        "schema": "nf-action-replay/1", "session_id": sid, "to_seq": to_seq, "total_seq": total, "ok": ok,
        "steps": rp.steps, "states": states_out, "issues": issues
    });
    let d = dg(&report);
    report["replay_digest"] = json!(d);
    self_check(REPLAY_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

pub fn ai_action_verify_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let mut issues: Vec<Value> = Vec::new();
    let mut checked_sessions = 0u64;
    let mut checked_entries = 0u64;
    let sids: Vec<String> = match opt_str(req, "session_id")? {
        Some(s) => {
            if !valid_session_id(&s) { return Err(err_at("NF-ACT-001", "$.session_id", format!("session_id 非法：{s:?}"))); }
            vec![s]
        }
        None => session_dirs(&root),
    };
    for sid in &sids {
        let jp = journal_path(&root, sid);
        if !jp.is_file() {
            if opt_str(req, "session_id")?.is_some() {
                issues.push(issue("NF-ACT-042", "$.journal", format!("会话 {sid} 缺 journal.json"), "恢复 journal 或删会话目录"));
            }
            continue;
        }
        let loaded = read_journal_file(&root, sid);
        let j = match loaded {
            Ok(Some(j)) => j,
            Ok(None) => { continue; }
            Err(e) => {
                issues.push(issue(&e.code, "$.journal", format!("{sid}：{}", e.message), e.fix));
                continue;
            }
        };
        let map = match project_journal(&j) {
            Ok((m, _)) => m,
            Err(e) => { issues.push(issue(&e.code, "$.journal", format!("{sid}：{}", e.message), e.fix)); continue; }
        };
        let total = j.get("entries").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
        match replay_journal(&j, &map, total) {
            Ok(rp) => {
                for (path, text) in &rp.states {
                    let replayed = sha_text(text);
                    let live = state_digest(&root, path);
                    if live.as_deref() != Some(replayed.as_str()) {
                        issues.push(issue("NF-ACT-020", "$.targets", format!("{sid} target {path} 当前摘要 {:?} 与 journal 重建摘要 {replayed} 不符（stale/drift）", live), "恢复 target 或按当前 live 状态重新 preview；旧 applied 动作不可在漂移的目标上 undo"));
                    }
                }
                checked_sessions += 1;
                checked_entries += total as u64;
            }
            Err(e) => issues.push(issue(&e.code, "$.journal", format!("{sid}：{}", e.message), e.fix)),
        }
    }
    let ok = issues.is_empty();
    let mut report = json!({
        "schema": "nf-action-verify/1", "ok": ok, "checked_sessions": checked_sessions, "checked_entries": checked_entries, "issues": issues
    });
    let d = dg(&report);
    report["verify_digest"] = json!(d);
    self_check(VERIFY_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

// ================================================================ ops: apply / undo / redo / reject / session-undo

fn pick_session_action(root: &Path, action_id: Option<&str>, session_id: Option<&str>, want_status: &str, event_names: &[&str]) -> Result<(String, Value, String), CoreError> {
    if let Some(aid) = action_id {
        let (sid, j) = locate_action_journal(root, aid, session_id)?;
        return Ok((sid, j, aid.to_string()));
    }
    let Some(sid) = session_id else {
        return Err(err_at("NF-ACT-001", "$.action_id", "需要 action_id，或 session_id（省略 action_id 时选该会话最近一个可操作的动作）"));
    };
    let j = load_journal(root, sid)?;
    let (map, _) = project_journal(&j)?;
    let mut best: Option<(u64, String)> = None;
    for (aid, a) in &map {
        if sv(a, "status") == want_status {
            let seq = last_event_seq(a, event_names);
            if best.as_ref().map(|(b, _)| seq > *b).unwrap_or(true) {
                best = Some((seq, aid.clone()));
            }
        }
    }
    match best {
        Some((_, aid)) => Ok((sid.to_string(), j, aid)),
        None => Err(err_at("NF-ACT-005", "$.action_id", format!("会话 {sid} 没有 status={want_status} 的动作可操作（用 nf action journal {sid} --root D 看事件）"))),
    }
}

fn enforce_latest_applied_for_target(map: &BTreeMap<String, Value>, aid: &str, action: &Value) -> Result<(), CoreError> {
    let rel = sv(action.get("target").unwrap_or(&Value::Null), "path").to_string();
    let mine = last_event_seq(action, &["apply", "redo"]);
    let mut newer: Option<String> = None;
    for (other_id, a) in map {
        if other_id == aid || sv(a, "status") != "applied" {
            continue;
        }
        if sv(a.get("target").unwrap_or(&Value::Null), "path") != rel {
            continue;
        }
        if last_event_seq(a, &["apply", "redo"]) > mine {
            newer = Some(other_id.clone());
        }
    }
    if let Some(n) = newer {
        return Err(err_at("NF-ACT-005", "$.action_id", format!("撤销/重做顺序冲突：同一 target {rel} 上有更晚应用的动作 {n}；先 undo {n}（或用 action-session-undo 回到指定 seq 之前的整段状态）")));
    }
    Ok(())
}

pub fn ai_action_apply_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    if !opt_bool(req, "confirm")? {
        return Err(err_at("NF-ACT-030", "$.confirm", "action-apply 被拒绝：缺显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写").with_exit(3));
    }
    let aid = need_str(req, "action_id")?;
    if !valid_action_id(&aid) {
        return Err(err_at("NF-ACT-001", "$.action_id", format!("action_id 非法：{aid:?}（应为 aa_<16 位小写 hex>）")));
    }
    let at = opt_str(req, "at")?.unwrap_or_else(now_iso);
    let by = opt_str(req, "by")?.unwrap_or_else(|| "local".to_string());
    let (_sid, j) = locate_action_journal(&root, &aid, opt_str(req, "session_id")?.as_deref())?;
    let (map, _) = project_journal(&j)?;
    let mut action = map.get(&aid).cloned().ok_or_else(|| err_at("NF-ACT-004", "$.action_id", format!("找不到动作 {aid}")))?;
    let rel = sv(action.get("target").unwrap_or(&Value::Null), "path").to_string();
    let status = sv(&action, "status").to_string();
    let preview = action.get("preview").cloned().unwrap_or(Value::Null);
    let before_digest = sv(&preview, "before_digest").to_string();
    let after_digest = sv(&preview, "after_digest").to_string();
    if status == "applied" {
        let live = state_digest(&root, &rel);
        if live.as_deref() != Some(after_digest.as_str()) {
            return Err(err_at("NF-ACT-020", "$.action_id", format!("动作 {aid} 已 applied 但 target 当前摘要 {:?} 与 after_digest {after_digest} 不符（stale/drift）；重新 preview", live)).with_exit(3));
        }
        action["already"] = json!(true);
        self_check(ACTION_SCHEMA_NAME, &action)?;
        return Ok((0, action));
    }
    if status != "previewed" {
        return Err(err_at("NF-ACT-005", "$.action_id", format!("action-apply 被拒绝：只有 previewed 可 apply；当前 status={status}（undone 用 action-redo 重做；rejected 需重新 preview）")).with_exit(3));
    }
    let doc = match read_doc(&root, &rel) {
        Ok(d) => d,
        Err(e) => return Err(err_at("NF-ACT-020", "$.action_id", format!("动作过期（stale）：无法读取/校验 target {rel}（{}）；重新 preview", e.message)).with_exit(3)),
    };
    let cur = dg(&doc);
    if cur != before_digest {
        return Err(err_at("NF-ACT-020", "$.action_id", format!("动作过期（stale）：preview.before_digest={before_digest}，当前 target 摘要={cur}；重新 preview")).with_exit(3));
    }
    let kind = sv(&action, "kind").to_string();
    let args = action.get("args").cloned().unwrap_or(Value::Null);
    let created_at = sv(&action, "created_at").to_string();
    let change = apply_mutation(&doc, &kind, &args, &aid, &created_at)?;
    let d2 = dg(&change.doc);
    if d2 != after_digest {
        return Err(err_at("NF-ACT-020", "$.action_id", format!("契约复核失败：按 args 重算 after_digest={d2} 与 preview.after_digest={after_digest} 不符；拒绝应用（零写）")).with_exit(3));
    }
    // 应用前再次校验将要写入的文档合 schema
    if let Some(i) = validate(DOC_SCHEMA_NAME, &change.doc).into_iter().next() {
        return Err(err_at("NF-ACT-032", &i.path, format!("apply 后文档自检失败：{}", i.message)));
    }
    let after_text = canonical_string_allow_float(&change.doc);
    let target_abs = root.join(&rel);
    let before_text = sv(&preview, "before_text").to_string();
    // V6-61 保护锁公共 guard：apply 写 target/写 journal 之前拦；blocked → 零写（target 与 journal 均不变）
    let before_bytes = fs::read(&target_abs).map_err(|e| err_at("NF-ACT-032", "$.target", format!("读取 target 失败（{rel}）：{e}；零写")))?;
    crate::protection_lock::check_change_guard(&root, &rel, &before_bytes, after_text.as_bytes())?;
    atomic_write_bytes(&target_abs, after_text.as_bytes(), "NF-ACT-032")?;
    let ev = json!({"event": "apply", "action_id": aid, "at": at, "by": by, "payload": {"target_path": rel, "before_digest": before_digest, "after_digest": after_digest, "result_digest": after_digest}});
    let newj = match append_events(j.clone(), vec![ev], &at) {
        Ok(v) => v,
        Err(e) => {
            let _ = atomic_write_bytes(&target_abs, before_text.as_bytes(), "NF-ACT-032");
            return Err(e);
        }
    };
    if let Err(e) = save_journal(&root, &newj) {
        let _ = atomic_write_bytes(&target_abs, before_text.as_bytes(), "NF-ACT-032");
        return Err(e);
    }
    let (map2, _) = project_journal(&newj)?;
    let out = map2.get(&aid).cloned().ok_or_else(|| err("NF-ACT-032", "apply 后投影不到 action"))?;
    self_check(ACTION_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

pub fn ai_action_undo_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    if !opt_bool(req, "confirm")? {
        return Err(err_at("NF-ACT-030", "$.confirm", "action-undo 被拒绝：缺显式 confirm=true（CLI --confirm；MCP 还需 consent+edit grant）；零写").with_exit(3));
    }
    let at = opt_str(req, "at")?.unwrap_or_else(now_iso);
    let by = opt_str(req, "by")?.unwrap_or_else(|| "local".to_string());
    let aid_opt = opt_str(req, "action_id")?;
    let sid_opt = opt_str(req, "session_id")?;
    let (sid, j, aid) = pick_session_action(&root, aid_opt.as_deref(), sid_opt.as_deref(), "applied", &["apply", "redo"]).or_else(|e| {
        // 幂等：显式 action_id 已是 undone 且 live == before_digest → 返回 already=true（由调用方检查 status）
        if e.code == "NF-ACT-005" {
            if let Some(aid) = aid_opt.as_deref() {
                if let Ok((s, j)) = locate_action_journal(&root, aid, sid_opt.as_deref()) {
                    return Ok((s, j, aid.to_string()));
                }
            }
        }
        Err(e)
    })?;
    let (map, _) = project_journal(&j)?;
    let mut action = map.get(&aid).cloned().ok_or_else(|| err_at("NF-ACT-004", "$.action_id", format!("找不到动作 {aid}")))?;
    let rel = sv(action.get("target").unwrap_or(&Value::Null), "path").to_string();
    let status = sv(&action, "status").to_string();
    let preview = action.get("preview").cloned().unwrap_or(Value::Null);
    let before_digest = sv(&preview, "before_digest").to_string();
    let after_digest = sv(&preview, "after_digest").to_string();
    if status == "undone" {
        let live = state_digest(&root, &rel);
        if live.as_deref() != Some(before_digest.as_str()) {
            return Err(err_at("NF-ACT-020", "$.action_id", format!("动作 {aid} 已 undone 但 target 当前摘要 {:?} 与 before_digest {before_digest} 不符（stale/drift）", live)).with_exit(3));
        }
        action["already"] = json!(true);
        self_check(ACTION_SCHEMA_NAME, &action)?;
        return Ok((0, action));
    }
    if status != "applied" {
        return Err(err_at("NF-ACT-005", "$.action_id", format!("action-undo 被拒绝：只有 applied 可 undo；当前 status={status}")).with_exit(3));
    }
    enforce_latest_applied_for_target(&map, &aid, &action)?;
    let live = state_digest(&root, &rel);
    if live.as_deref() != Some(after_digest.as_str()) {
        return Err(err_at("NF-ACT-020", "$.action_id", format!("动作 {aid} 的 target 当前摘要 {:?} 不等于 after_digest {after_digest}：目标已变化（stale），不能 undo（零写）", live)).with_exit(3));
    }
    let before_text = sv(&preview, "before_text").to_string();
    if sha_text(&before_text) != before_digest {
        return Err(err("NF-ACT-040", format!("动作 {aid} 的 before_text 快照与 before_digest 不符（journal 被改）")));
    }
    let target_abs = root.join(&rel);
    // V6-61 保护锁公共 guard：undo 写回 target 之前拦；blocked → 零写（target 与 journal 均不变）
    let undo_before = fs::read(&target_abs).map_err(|e| err_at("NF-ACT-032", "$.target", format!("读取 target 失败（{rel}）：{e}；零写")))?;
    crate::protection_lock::check_change_guard(&root, &rel, &undo_before, before_text.as_bytes())?;
    atomic_write_bytes(&target_abs, before_text.as_bytes(), "NF-ACT-032")?;
    let ev = json!({"event": "undo", "action_id": aid, "at": at, "by": by, "payload": {"target_path": rel, "before_digest": before_digest, "after_digest": after_digest, "restored_digest": before_digest}});
    let newj = match append_events(j.clone(), vec![ev], &at) {
        Ok(v) => v,
        Err(e) => { let _ = atomic_write_bytes(&target_abs, sv(&preview, "after_text").as_bytes(), "NF-ACT-032"); return Err(e); }
    };
    if let Err(e) = save_journal(&root, &newj) {
        let _ = atomic_write_bytes(&target_abs, sv(&preview, "after_text").as_bytes(), "NF-ACT-032");
        return Err(e);
    }
    let (map2, _) = project_journal(&newj)?;
    let out = map2.get(&aid).cloned().ok_or_else(|| err("NF-ACT-032", "undo 后投影不到 action"))?;
    self_check(ACTION_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

pub fn ai_action_redo_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    if !opt_bool(req, "confirm")? {
        return Err(err_at("NF-ACT-030", "$.confirm", "action-redo 被拒绝：缺显式 confirm=true（CLI --confirm；MCP 还需 consent+edit grant）；零写").with_exit(3));
    }
    let at = opt_str(req, "at")?.unwrap_or_else(now_iso);
    let by = opt_str(req, "by")?.unwrap_or_else(|| "local".to_string());
    let aid_opt = opt_str(req, "action_id")?;
    let sid_opt = opt_str(req, "session_id")?;
    let (sid, j, aid) = pick_session_action(&root, aid_opt.as_deref(), sid_opt.as_deref(), "undone", &["undo"]).or_else(|e| {
        if e.code == "NF-ACT-005" {
            if let Some(aid) = aid_opt.as_deref() {
                if let Ok((s, j)) = locate_action_journal(&root, aid, sid_opt.as_deref()) {
                    return Ok((s, j, aid.to_string()));
                }
            }
        }
        Err(e)
    })?;
    let (map, _) = project_journal(&j)?;
    let mut action = map.get(&aid).cloned().ok_or_else(|| err_at("NF-ACT-004", "$.action_id", format!("找不到动作 {aid}")))?;
    let rel = sv(action.get("target").unwrap_or(&Value::Null), "path").to_string();
    let status = sv(&action, "status").to_string();
    let preview = action.get("preview").cloned().unwrap_or(Value::Null);
    let before_digest = sv(&preview, "before_digest").to_string();
    let after_digest = sv(&preview, "after_digest").to_string();
    if status == "applied" {
        let live = state_digest(&root, &rel);
        if live.as_deref() != Some(after_digest.as_str()) {
            return Err(err_at("NF-ACT-020", "$.action_id", format!("动作 {aid} 已 applied 但 target 当前摘要 {:?} 与 after_digest {after_digest} 不符（stale/drift）", live)).with_exit(3));
        }
        action["already"] = json!(true);
        self_check(ACTION_SCHEMA_NAME, &action)?;
        return Ok((0, action));
    }
    if status != "undone" {
        return Err(err_at("NF-ACT-005", "$.action_id", format!("action-redo 被拒绝：只有 undone 可 redo；当前 status={status}")).with_exit(3));
    }
    // redo 顺序：同一 target 上必须没有更晚 undo / 应用的未处理动作（以 undo 事件 seq 选最近撤销者；enforce latest for target by undo seq）
    let rel_live = state_digest(&root, &rel);
    if rel_live.as_deref() != Some(before_digest.as_str()) {
        return Err(err_at("NF-ACT-020", "$.action_id", format!("无法 redo 动作 {aid}：target 当前摘要 {:?} 不等于 before_digest {before_digest}（先 redo 更早撤销的动作或重新 preview）", rel_live)).with_exit(3));
    }
    let after_text = sv(&preview, "after_text").to_string();
    if sha_text(&after_text) != after_digest {
        return Err(err("NF-ACT-040", format!("动作 {aid} 的 after_text 快照与 after_digest 不符（journal 被改）")));
    }
    let target_abs = root.join(&rel);
    // V6-61 保护锁公共 guard：redo 写回 target 之前拦；blocked → 零写（target 与 journal 均不变）
    let redo_before = fs::read(&target_abs).map_err(|e| err_at("NF-ACT-032", "$.target", format!("读取 target 失败（{rel}）：{e}；零写")))?;
    crate::protection_lock::check_change_guard(&root, &rel, &redo_before, after_text.as_bytes())?;
    atomic_write_bytes(&target_abs, after_text.as_bytes(), "NF-ACT-032")?;
    let ev = json!({"event": "redo", "action_id": aid, "at": at, "by": by, "payload": {"target_path": rel, "before_digest": before_digest, "after_digest": after_digest, "result_digest": after_digest}});
    let newj = match append_events(j.clone(), vec![ev], &at) {
        Ok(v) => v,
        Err(e) => { let _ = atomic_write_bytes(&target_abs, sv(&preview, "before_text").as_bytes(), "NF-ACT-032"); return Err(e); }
    };
    if let Err(e) = save_journal(&root, &newj) {
        let _ = atomic_write_bytes(&target_abs, sv(&preview, "before_text").as_bytes(), "NF-ACT-032");
        return Err(e);
    }
    let (map2, _) = project_journal(&newj)?;
    let out = map2.get(&aid).cloned().ok_or_else(|| err("NF-ACT-032", "redo 后投影不到 action"))?;
    self_check(ACTION_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

pub fn ai_action_reject_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let aid = need_str(req, "action_id")?;
    if !valid_action_id(&aid) {
        return Err(err_at("NF-ACT-001", "$.action_id", format!("action_id 非法：{aid:?}（应为 aa_<16 位小写 hex>）")));
    }
    let reason = opt_str(req, "reason")?.unwrap_or_default();
    if reason.is_empty() {
        return Err(err_at("NF-ACT-031", "$.reason", "action-reject 被拒绝：reason 为空（拒绝 preview 需显式原因）；零写").with_exit(3));
    }
    let at = opt_str(req, "at")?.unwrap_or_else(now_iso);
    let by = opt_str(req, "by")?.unwrap_or_else(|| "local".to_string());
    let (_sid, j) = locate_action_journal(&root, &aid, opt_str(req, "session_id")?.as_deref())?;
    let (map, _) = project_journal(&j)?;
    let mut action = map.get(&aid).cloned().ok_or_else(|| err_at("NF-ACT-004", "$.action_id", format!("找不到动作 {aid}")))?;
    let status = sv(&action, "status").to_string();
    if status == "rejected" {
        action["already"] = json!(true);
        self_check(ACTION_SCHEMA_NAME, &action)?;
        return Ok((0, action));
    }
    if status != "previewed" {
        return Err(err_at("NF-ACT-005", "$.action_id", format!("action-reject 被拒绝：只有 previewed 可 reject（不改 target）；当前 status={status}")).with_exit(3));
    }
    let ev = json!({"event": "reject", "action_id": aid, "at": at, "by": by, "payload": {"reason": reason}});
    let newj = append_events(j, vec![ev], &at)?;
    save_journal(&root, &newj)?;
    let (map2, _) = project_journal(&newj)?;
    let out = map2.get(&aid).cloned().ok_or_else(|| err("NF-ACT-032", "reject 后投影不到 action"))?;
    self_check(ACTION_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

pub fn ai_action_session_undo_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    if !opt_bool(req, "confirm")? {
        return Err(err_at("NF-ACT-030", "$.confirm", "action-session-undo 被拒绝：缺显式 confirm=true（CLI --confirm；MCP 还需 consent+edit grant）；零写").with_exit(3));
    }
    let sid = need_str(req, "session_id")?;
    if !valid_session_id(&sid) {
        return Err(err_at("NF-ACT-001", "$.session_id", format!("session_id 非法：{sid:?}（应为 as_<16 位小写 hex>）")));
    }
    let at = opt_str(req, "at")?.unwrap_or_else(now_iso);
    let by = opt_str(req, "by")?.unwrap_or_else(|| "local".to_string());
    let j = load_journal(&root, &sid)?;
    let (map, _) = project_journal(&j)?;
    let total = j.get("entries").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
    let to_seq = opt_u64(req, "to_seq")?.map(|n| n as usize).unwrap_or(0);
    if to_seq > total {
        return Err(err_at("NF-ACT-001", "$.to_seq", format!("to_seq={to_seq} 超出 journal 事件总数 {total}")));
    }
    let target_rp = replay_journal(&j, &map, to_seq)?;
    let current_rp = replay_journal(&j, &map, total)?;
    // 1) live 必须等于当前 projection（否则 stale 零写）
    let mut live_text: BTreeMap<String, String> = BTreeMap::new();
    for (path, text) in &current_rp.states {
        let live = state_digest(&root, path);
        let want = sha_text(text);
        if live.as_deref() != Some(want.as_str()) {
            return Err(err_at("NF-ACT-020", "$.session_id", format!("session-undo 被拒绝（零写）：target {path} 当前摘要 {:?} 与 journal 当前状态 {want} 不符（stale/drift）", live)).with_exit(3));
        }
        live_text.insert(path.clone(), text.clone());
    }
    // 2) 需要撤销的 applied 动作：其最近一次 apply/redo 事件 seq > to_seq；按该 seq 倒序
    let mut to_undo: Vec<(u64, String)> = Vec::new();
    for (aid, a) in &map {
        if sv(a, "status") == "applied" {
            let s = last_event_seq(a, &["apply", "redo"]);
            if s > to_seq as u64 {
                to_undo.push((s, aid.clone()));
            }
        }
    }
    to_undo.sort_by(|x, y| y.0.cmp(&x.0));
    let mut undone_ids: Vec<Value> = Vec::new();
    let mut new_events: Vec<Value> = Vec::new();
    for (_s, aid) in &to_undo {
        let Some(a) = map.get(aid) else { continue };
        let rel = sv(a.get("target").unwrap_or(&Value::Null), "path").to_string();
        let preview = a.get("preview").cloned().unwrap_or(Value::Null);
        let before_digest = sv(&preview, "before_digest").to_string();
        let after_digest = sv(&preview, "after_digest").to_string();
        let before_text = sv(&preview, "before_text").to_string();
        let cur_text = live_text.get(&rel).cloned().unwrap_or_default();
        if sha_text(&cur_text) != after_digest {
            return Err(err_at("NF-ACT-005", "$.session_id", format!("session-undo 无法撤销 {aid}：模拟状态摘要与 after_digest 不符（顺序/状态不一致），零写")));
        }
        live_text.insert(rel.clone(), before_text.clone());
        new_events.push(json!({"event": "undo", "action_id": aid, "at": at, "by": by, "payload": {"target_path": rel, "before_digest": before_digest, "after_digest": after_digest, "restored_digest": before_digest, "session_undo_to_seq": to_seq}}));
        undone_ids.push(json!(aid));
    }
    // 3) 全部模拟完成后校验：有 replay 状态的 target 必须等于 to_seq 的 replay 摘要；
    //    在 to_seq 之前尚未出现过的 target 必须回到它在本次会话最早一次 preview 的 before_text（初始态）。
    let states_after: BTreeMap<String, String> = live_text.clone();
    for (path, got) in &states_after {
        if let Some(want) = target_rp.states.get(path) {
            if sha_text(got) != sha_text(want) {
                return Err(err_at("NF-ACT-005", "$.session_id", format!("session-undo 预演不一致：target {path} 撤销后摘要 {} ≠ to_seq={to_seq} 的 replay 摘要 {}（零写）", sha_text(got), sha_text(want))));
            }
        } else {
            let earliest = map.values().filter(|a| sv(a.get("target").unwrap_or(&Value::Null), "path") == path.as_str()).min_by_key(|a| a.get("seq").and_then(Value::as_u64).unwrap_or(0));
            if let Some(a) = earliest {
                let first_before = sv(a.get("preview").unwrap_or(&Value::Null), "before_text");
                if sha_text(got) != sha_text(first_before) {
                    return Err(err_at("NF-ACT-005", "$.session_id", format!("session-undo 预演不一致：target {path} 撤销后不是最早 preview 的 before_text（零写）")));
                }
            }
        }
    }
    let mut restored_states: Vec<Value> = Vec::new();
    for (path, text) in &states_after {
        restored_states.push(json!({"path": path, "digest": sha_text(text)}));
    }
    let mut changed = false;
    let mut newj = j.clone();
    let mut written: Vec<(PathBuf, String)> = Vec::new();
    if !new_events.is_empty() {
        changed = true;
        for (path, text) in &states_after {
            let old_abs = root.join(path);
            let old_bytes = fs::read(&old_abs).unwrap_or_default();
            let old_stored = String::from_utf8(old_bytes.clone()).unwrap_or_default();
            if let Err(e) = atomic_write_bytes(&old_abs, text.as_bytes(), "NF-ACT-032") {
                for (p, t) in &written { let _ = atomic_write_bytes(p, t.as_bytes(), "NF-ACT-032"); }
                return Err(e);
            }
            written.push((old_abs, old_stored));
        }
        newj = match append_events(j.clone(), new_events.clone(), &at) {
            Ok(v) => v,
            Err(e) => {
                for (p, t) in &written { let _ = atomic_write_bytes(p, t.as_bytes(), "NF-ACT-032"); }
                return Err(e);
            }
        };
        if let Err(e) = save_journal(&root, &newj) {
            for (p, t) in &written { let _ = atomic_write_bytes(p, t.as_bytes(), "NF-ACT-032"); }
            return Err(e);
        }
    }
    let entries_appended = new_events.len();
    let total_after = newj.get("entries").and_then(Value::as_array).map(|a| a.len()).unwrap_or(total);
    let mut report = json!({
        "schema": "nf-action-operation/1", "action": "session-undo", "ok": true,
        "changed": changed, "already": !changed, "session_id": sid, "to_seq": to_seq,
        "total_seq_before": total, "total_seq_after": total_after, "entries_appended": entries_appended,
        "undone_action_ids": undone_ids, "restored_states": restored_states,
        "head_digest": sv(&newj, "head_digest"), "journal_digest": sv(&newj, "journal_digest"),
        "at": at, "by": by
    });
    let rd = dg(&report);
    report["receipt_digest"] = json!(rd);
    self_check(OPERATION_SCHEMA_NAME, &report)?;
    Ok((0, report))
}
