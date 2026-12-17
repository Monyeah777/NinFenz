//! V6-48 上下文装配单（nf-context-manifest/1 · nf-context-list/1 · nf-context-verify/1）。
//!
//! - 每次 AI 调用的“所见清单”：按 call_id 存 <root>/context-manifests/<call_id>.json（不可变；同 call_id 同
//!   context_digest 幂等，不同内容 → NF-CTX-005 冲突零写）。
//! - 来源：V6-45 nf-slot-task/1（已存 slot-tasks/<task_id>.json 或内联 task）：constraints → kind=constraint、
//!   acceptance → kind=constraint、context_refs 的 kind=file → kind=document、input_refs 的 kind=file → kind=evidence
//!   （逐字节读 root 内真实文本；ref.digest 必须等于当前 sha256，否则 NF-CTX-014）。runner 显式 refs 可给
//!   document/block/constraint/evidence：path（整文件）或 path+start_line/end_line（block，1-based 闭区间）或
//!   text（内联）；digest 可给期望 sha256（不符 NF-CTX-014）。task 里非 file 的绑定引用不假装成文本：逐条进
//!   skipped（field/kind/id/digest/reason=non_file_ref_kind/path），不静默跳过。
//! - token 估算固定口径 token_estimate={method:"nf-char-ceil-div4",version:"1"}：tokens = ceil(Unicode 标量字符数/4)，
//!   空串=0；本仓库不依赖真实 tokenizer，估算口径与版本显式进清单/摘要。
//! - 预算：token_budget 必填非负整数；选择顺序策略 strategy=priority-v1（constraint → evidence → block → document，
//!   同 kind 按收集顺序）。逐项按 order 装入带标题的 context_text；放不下时先截断到剩余预算可容纳的最长前缀
//!   （action=truncated，记 before/after tokens），连标题都放不下则丢弃（action=dropped，tokens=0）；
//!   tokens_used = token_estimate(context_text)（含标题/分隔）恒 <= token_budget（预算 0 → context_text 空，全部 dropped）。
//! - 可复现：context_digest = sha256(canonical({schema,task_id,task_digest,token_budget,token_estimate,strategy,
//!   tokens_used,items,decisions,skipped,context_text}))；call_id/at/by/id 不进稳定摘要（id=ctx_<digest[:16]>）。
//!   同 task/refs/budget/strategy → 同 items/decisions/context_text/context_digest；换文件内容或改动 → digest 变。
//! - 查询/核验：context-show 按 call_id 取回（被改→NF-CTX-040/041/042 拒绝）；context-list 扫目录（坏/被改进
//!   invalid 不静默跳）；context-verify 复核 schema、context_digest/id 复算、tokens_used==estimate(context_text)<=budget、
//!   items/decisions 对齐（included/truncated/dropped 与 tokens/before/after 一致）；issues 逐条 code/path/message/fix。
//! - 写落盘：context-assemble 是唯一写 op（fs_write + capability edit + consent）；读 op 零写。无模型调用/eval/任意 prompt。

use crate::canonical::{canonical_string_allow_float, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;
use std::fs;
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

pub const MANIFEST_SCHEMA_NAME: &str = "nf-context-manifest";
pub const LIST_SCHEMA_NAME: &str = "nf-context-list";
pub const VERIFY_SCHEMA_NAME: &str = "nf-context-verify";

pub const MANIFESTS_DIR: &str = "context-manifests";
pub const TASKS_DIR: &str = "slot-tasks";
pub const TOKEN_METHOD: &str = "nf-char-ceil-div4";
pub const TOKEN_VERSION: &str = "1";
pub const STRATEGY: &str = "priority-v1";
pub const MAX_BUDGET: u64 = 2_000_000;
pub const MAX_SOURCE_BYTES: usize = 4 * 1024 * 1024;
pub const MAX_ITEMS: usize = 2000;

const TASK_DIGEST_FIELDS: [&str; 10] = ["schema", "title", "slot", "input_refs", "context_refs", "output_schema", "constraints", "acceptance", "constraint_packs", "provider_needs"];
const EXPLICIT_KINDS: [&str; 4] = ["document", "block", "constraint", "evidence"];
const REQUEST_KEYS: [&str; 9] = ["root", "call_id", "task_id", "task", "token_budget", "strategy", "refs", "at", "by"];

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

fn issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "severity": "error", "path": path, "message": message.into(), "fix": fix.into()})
}

fn self_check(code: &str, name: &str, value: &Value) -> Result<(), CoreError> {
    if let Some(i) = validate(name, value).into_iter().next() {
        return Err(err_at(code, &i.path, format!("{name} 回执/响应自检失败：{}", i.message)));
    }
    Ok(())
}

/// token_estimate 固定口径 nf-char-ceil-div4 v1：ceil(Unicode 标量字符数 / 4)，空串=0。
fn tokens_for_chars(n: u64) -> u64 {
    if n == 0 { 0 } else { (n + 3) / 4 }
}

fn estimate_tokens(text: &str) -> u64 {
    tokens_for_chars(text.chars().count() as u64)
}

fn kind_priority(kind: &str) -> u8 {
    match kind {
        "constraint" => 0,
        "evidence" => 1,
        "block" => 2,
        "document" => 3,
        _ => 9,
    }
}

fn one_line(s: &str) -> String {
    s.chars().map(|c| if c == '\n' || c == '\r' || c == '\t' || c.is_control() { ' ' } else { c }).collect()
}

fn valid_call_id(s: &str) -> bool {
    let b = s.as_bytes();
    !b.is_empty() && b.len() <= 128
        && (b[0] as char).is_ascii_alphanumeric()
        && b.iter().all(|c| c.is_ascii_alphanumeric() || matches!(c, b'.' | b'_' | b'-'))
}

fn valid_task_id(id: &str) -> bool {
    let b = id.as_bytes();
    b.len() == 19 && id.starts_with("st_") && b[3..].iter().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))
}

fn valid_ref_id(s: &str) -> bool {
    let b = s.as_bytes();
    !b.is_empty() && b.len() <= 200
        && (b[0] as char).is_ascii_alphanumeric()
        && b.iter().all(|c| c.is_ascii_alphanumeric() || matches!(c, b'_' | b'-' | b'.' | b':'))
}

fn normalize_rel(raw: &str) -> Result<String, String> {
    let t = raw.trim().replace('\\', "/");
    if t.is_empty() {
        return Err("路径为空".to_string());
    }
    if t.starts_with('/') || t.contains(':') {
        return Err("必须是 root 内相对路径（无盘符/绝对路径）".to_string());
    }
    let mut parts: Vec<String> = Vec::new();
    for c in t.split('/') {
        if c.is_empty() || c == "." { continue; }
        if c == ".." { return Err("不得含 ..（越出 root）".to_string()); }
        parts.push(c.to_string());
    }
    if parts.is_empty() {
        return Err("不是有效相对文件路径".to_string());
    }
    Ok(parts.join("/"))
}

fn req_root(req: &Value) -> Result<std::path::PathBuf, CoreError> {
    match req.get("root") {
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() {
                Err(err_at("NF-CTX-001", "$.root", "root 不能为空字符串"))
            } else {
                Ok(std::path::PathBuf::from(t.replace('\\', "/")))
            }
        }
        Some(_) => Err(err_at("NF-CTX-001", "$.root", "root 必须是 string（数据根）")),
        None => Err(err_at("NF-CTX-001", "$.root", "缺必填字段 root（数据根）")),
    }
}

fn opt_str(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() { Ok(None) } else { Ok(Some(t.to_string())) }
        }
        Some(_) => Err(err_at("NF-CTX-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn need_str(req: &Value, key: &str) -> Result<String, CoreError> {
    match req.get(key) {
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() {
                Err(err_at("NF-CTX-001", &format!("$.{key}"), format!("{key} 不能为空")))
            } else {
                Ok(t.to_string())
            }
        }
        Some(_) => Err(err_at("NF-CTX-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
        None => Err(err_at("NF-CTX-001", &format!("$.{key}"), format!("缺必填字段 {key}"))),
    }
}

fn atomic_write(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| std::path::PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err("NF-CTX-020", format!("创建目录失败（{}）：{e}", dir.display())));
    }
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-ctx-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-CTX-020", format!("写临时文件失败：{e}")));
    }
    if let Err(e) = fs::rename(&tmp, path) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-CTX-020", format!("落盘失败（{}）：{e}", path.display())));
    }
    Ok(())
}

fn read_source(root: &Path, rel: &str) -> Result<Vec<u8>, String> {
    let p = root.join(rel);
    let meta = match fs::symlink_metadata(&p) {
        Ok(m) => m,
        Err(_) => return Err("不存在或不可读（root 相对路径）".to_string()),
    };
    if meta.file_type().is_symlink() || !meta.is_file() {
        return Err("不是普通文件（目录/符号链接/特殊文件不接受）".to_string());
    }
    if meta.len() as usize > MAX_SOURCE_BYTES {
        return Err(format!("过大（{} 字节 > {MAX_SOURCE_BYTES} 字节上限）", meta.len()));
    }
    fs::read(&p).map_err(|e| format!("读取失败：{e}"))
}

// ================================================================ task (V6-45) reading

struct TaskInfo {
    task: Value,
    task_id: String,
    task_digest: String,
}

fn task_digest_of(task: &Value) -> String {
    let mut m = Map::new();
    if let Some(o) = task.as_object() {
        for k in TASK_DIGEST_FIELDS {
            if let Some(v) = o.get(k) {
                m.insert(k.to_string(), v.clone());
            }
        }
    }
    dg(&Value::Object(m))
}

fn load_task(root: &Path, req: &Value) -> Result<TaskInfo, CoreError> {
    let task_given = req.get("task").filter(|v| !v.is_null());
    let id_given = opt_str(req, "task_id")?;
    if task_given.is_some() && id_given.is_some() {
        return Err(err_at("NF-CTX-001", "$.task", "task 与 task_id 只能给一个（内联草稿或已存任务）"));
    }
    if let Some(t) = task_given {
        if t.as_object().is_none() {
            return Err(err_at("NF-CTX-001", "$.task", "task 必须是 object（nf-slot-task/1 草稿或已存任务）"));
        }
        if sv(t, "schema") != "nf-slot-task/1" {
            return Err(err_at("NF-CTX-011", "$.task.schema", format!("task.schema 必须是 nf-slot-task/1（实际 {:?}）", sv(t, "schema"))).with_fix("传 V6-45 nf-slot-task/1 任务（草稿或已存）"));
        }
        for k in ["input_refs", "context_refs", "constraints", "acceptance"] {
            if !matches!(t.get(k), Some(Value::Array(_))) {
                return Err(err_at("NF-CTX-011", &format!("$.task.{k}"), format!("task.{k} 必须是数组（V6-45 槽位任务合同）")).with_fix("按 app/schema/nf-slot-task.schema.json 补全 input_refs/context_refs/constraints/acceptance"));
            }
        }
        let digest = task_digest_of(t);
        let id = format!("st_{}", &digest[..16]);
        if let Some(decl) = t.get("task_digest").and_then(Value::as_str) {
            if decl != digest {
                return Err(err_at("NF-CTX-012", "$.task.task_digest", format!("task.task_digest 复算不符（声明 {decl}，复算 {digest}）：任务合同被改/伪造")).with_fix("不要改任务合同；重新 slot-task create 生成 st_<task_digest[:16]>"));
            }
        }
        if let Some(decl) = t.get("id").and_then(Value::as_str) {
            if decl != id {
                return Err(err_at("NF-CTX-012", "$.task.id", format!("task.id 与摘要不符（声明 {decl}，期望 {id}）")).with_fix("重新 slot-task create/validate"));
            }
        }
        return Ok(TaskInfo { task: t.clone(), task_id: id, task_digest: digest });
    }
    let Some(id) = id_given else {
        return Err(err_at("NF-CTX-001", "$.task_id", "缺 task_id（V6-45 已存任务 st_<16hex>）或 task（内联任务对象）"));
    };
    if !valid_task_id(&id) {
        return Err(err_at("NF-CTX-001", "$.task_id", format!("task_id 非法：{id:?}（应为 st_<16 位小写 hex>）")));
    }
    let rel = format!("{TASKS_DIR}/{id}.json");
    let p = root.join(TASKS_DIR).join(format!("{id}.json"));
    let bytes = fs::read(&p).map_err(|_| err_at("NF-CTX-011", "$.task_id", format!("任务 {id} 不存在（{rel} 未找到）；先 nf slot-task create 或 slot-task list 查看")).with_fix("先 nf slot-task create 创建任务，或改用存在的 task_id"))?;
    let raw: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-CTX-011", "$.task_id", format!("已存任务文件不是合法 JSON（{rel}）：{e}（被改/损坏）")).with_fix("恢复原任务文件；不要手改 <root>/slot-tasks/*.json"))?;
    if sv(&raw, "schema") != "nf-slot-task/1" {
        return Err(err_at("NF-CTX-011", "$.task_id", format!("{rel} 的 schema 不是 nf-slot-task/1；不是 V6-45 任务")).with_fix("传 V6-45 slot-task 的 task_id"));
    }
    if sv(&raw, "id") != id {
        return Err(err_at("NF-CTX-012", "$.task_id", format!("{rel} 内 id 与文件名不符（{}）：被改/损坏", sv(&raw, "id"))).with_fix("恢复原任务文件或重新 slot-task create"));
    }
    let digest = task_digest_of(&raw);
    if sv(&raw, "task_digest") != digest {
        return Err(err_at("NF-CTX-012", "$.task_id", format!("任务 {id} 的 task_digest 复算不符（声明 {:?}，复算 {digest}）：任务合同被改/伪造", sv(&raw, "task_digest"))).with_fix("不要改任务合同；恢复原任务文件或重新 slot-task create"));
    }
    let expect_id = format!("st_{}", &digest[..16]);
    if expect_id != id {
        return Err(err_at("NF-CTX-012", "$.task_id", format!("任务 {id} 与合同摘要不符（期望 {expect_id}）")).with_fix("重新 slot-task create 生成正确 id"));
    }
    Ok(TaskInfo { task: raw, task_id: id, task_digest: digest })
}

// ================================================================ collection

struct Candidate {
    kind: String,
    ref_id: String,
    path: String,
    digest: String,
    text: String,
    source: String,
    seq: usize,
}

fn push_candidate(cands: &mut Vec<Candidate>, seen: &mut BTreeSet<String>, c: Candidate, path: &str, fix: &str) -> Result<(), CoreError> {
    if !seen.insert(c.ref_id.clone()) {
        return Err(err_at("NF-CTX-006", path, format!("item ref 重复：{}（同一清单里 ref 必须唯一：constraint/acceptance/任务 ref/显式 ref 不能撞名）", c.ref_id)).with_fix(fix));
    }
    cands.push(c);
    Ok(())
}

fn collect_candidates(req: &Value, root: &Path, info: &TaskInfo) -> Result<(Vec<Candidate>, Vec<Value>), CoreError> {
    let task = &info.task;
    let task_id = &info.task_id;
    let mut cands: Vec<Candidate> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut skipped: Vec<Value> = Vec::new();

    // 1) task.constraints → kind=constraint
    if let Some(arr) = task.get("constraints").and_then(Value::as_array) {
        for (i, c) in arr.iter().enumerate() {
            let rp = format!("$.task.constraints[{i}]");
            if c.as_object().is_none() {
                return Err(err_at("NF-CTX-011", &rp, format!("constraint 必须是 object（当前 {}）", c)).with_fix("按 nf-slot-task/1 的 constraints[] 修：{id?,kind,path?,value?/terms?/refs?}"));
            }
            let cid = c.get("id").and_then(Value::as_str).filter(|s| !s.trim().is_empty()).map(str::to_string).unwrap_or_else(|| format!("constraint_{i}"));
            let text = format!("constraint {cid}: {}", canonical_string_allow_float(c));
            let seq = cands.len();
            push_candidate(&mut cands, &mut seen, Candidate {
                kind: "constraint".to_string(), ref_id: cid, path: format!("slot-tasks/{task_id}.json#constraints/{i}"),
                digest: info.task_digest.clone(), text, source: "task_constraint".to_string(), seq,
            }, &format!("{rp}.id"), "给该 constraint 换一个不与其它 item/ref 重复的 id")?;
        }
    }
    // 2) task.acceptance → kind=constraint（ref 加 acceptance: 前缀避免与 constraint/ref id 撞名）
    if let Some(arr) = task.get("acceptance").and_then(Value::as_array) {
        for (i, a) in arr.iter().enumerate() {
            let rp = format!("$.task.acceptance[{i}]");
            if a.as_object().is_none() {
                return Err(err_at("NF-CTX-011", &rp, format!("acceptance 必须是 object（当前 {}）", a)).with_fix("按 nf-slot-task/1 的 acceptance[] 修：{id,kind,path?,...}"));
            }
            let aid = a.get("id").and_then(Value::as_str).filter(|s| !s.trim().is_empty()).unwrap_or("acceptance");
            let ref_id = format!("acceptance:{aid}");
            let text = format!("acceptance {aid}: {}", canonical_string_allow_float(a));
            let seq = cands.len();
            push_candidate(&mut cands, &mut seen, Candidate {
                kind: "constraint".to_string(), ref_id, path: format!("slot-tasks/{task_id}.json#acceptance/{i}"),
                digest: info.task_digest.clone(), text, source: "task_acceptance".to_string(), seq,
            }, &format!("{rp}.id"), "改 acceptance id，避免与其它 item/ref 撞名")?;
        }
    }
    // 2.5) V6-49 task.constraint_packs → kind=constraint（source=task_constraint_pack；启用规则文本；digest=pack_digest）
    let pack_items = crate::constraint_pack::context_pack_items(root, task)?;
    for pi in pack_items {
        let seq = cands.len();
        push_candidate(&mut cands, &mut seen, Candidate {
            kind: "constraint".to_string(), ref_id: pi.ref_id, path: pi.path, digest: pi.digest, text: pi.text, source: "task_constraint_pack".to_string(), seq,
        }, "$.task.constraint_packs", "约束包 ref 必须唯一（constraint_pack:<id>@<version>）；改包版本后重新生成任务")?;
    }
    // 3) task refs：只有 kind=file 是可物化的本地文本；其余绑定引用逐条进 skipped（不静默跳）
    for (field, kind, source) in [("context_refs", "document", "task_context_ref"), ("input_refs", "evidence", "task_input_ref")] {
        let Some(arr) = task.get(field).and_then(Value::as_array) else { continue };
        for (i, r) in arr.iter().enumerate() {
            let rp = format!("$.task.{field}[{i}]");
            let Some(ro) = r.as_object() else {
                return Err(err_at("NF-CTX-011", &rp, "槽位任务 ref 必须是 object {kind,id,digest}").with_fix("按 nf-slot-task/1 的 $defs.ref 修（kind/id/digest 必填）"));
            };
            let rk = ro.get("kind").and_then(Value::as_str).unwrap_or("");
            let rid = ro.get("id").and_then(Value::as_str).unwrap_or("");
            let rdg = ro.get("digest").and_then(Value::as_str).unwrap_or("");
            if rk.is_empty() || rid.is_empty() || !hex64(rdg) {
                return Err(err_at("NF-CTX-011", &rp, format!("槽位任务 ref 不完整：需 kind/id/digest（当前 kind={rk:?} id={rid:?}）")).with_fix("按 nf-slot-task/1 $defs.ref 补 kind/id/digest（digest 为 64 位小写 sha256）"));
            }
            if rk != "file" {
                skipped.push(json!({
                    "field": format!("{field}[{i}]"), "kind": rk, "id": rid, "digest": rdg,
                    "reason": "non_file_ref_kind", "path": rp,
                }));
                continue;
            }
            let rel = match normalize_rel(rid) {
                Ok(p) => p,
                Err(e) => return Err(err_at("NF-CTX-010", &format!("{rp}.id"), format!("file ref id 非法：{e}（{rid:?}）")).with_fix("file ref 的 id 必须是 root 内相对路径（如 inputs/brief.md），不含 .. / 绝对路径 / 盘符")),
            };
            let bytes = match read_source(root, &rel) {
                Ok(b) => b,
                Err(e) => return Err(err_at("NF-CTX-010", &format!("{rp}.id"), format!("file ref 指向的文件不可读：{rel}（{e}）")).with_fix("把文件放到 root 内该相对路径且为 UTF-8 文本（≤4MiB）；或删掉该 ref 并重新 slot-task")),
            };
            let actual = sha256_hex(&bytes);
            if actual != rdg {
                return Err(err_at("NF-CTX-014", &format!("{rp}.digest"), format!("ref {rid} 的摘要不符：任务记的 digest {rdg} ≠ 当前文件 sha256 {actual}（文件已改/陈旧；不静默忽略）")).with_fix("恢复文件到任务记录的版本；或用当前文件 sha256 重新 slot-task create 新任务后再装配"));
            }
            let text = match String::from_utf8(bytes) {
                Ok(s) => s,
                Err(_) => return Err(err_at("NF-CTX-010", &format!("{rp}.id"), format!("file ref 指向的文件不是 UTF-8 文本：{rel}（二进制不能当上下文文本）")).with_fix("只把 UTF-8 文本文件放进上下文；二进制/模型产物请改用显式 ref 的文本抽取结果")),
            };
            let seq = cands.len();
            push_candidate(&mut cands, &mut seen, Candidate {
                kind: kind.to_string(), ref_id: rid.to_string(), path: rel.clone(), digest: actual, text, source: source.to_string(), seq,
            }, &format!("{rp}.id"), "同一清单里 ref id 必须唯一；给 input_refs/context_refs 里重复的 id 改名并重新 slot-task")?;
        }
    }

    // 4) 显式 refs（document / block / constraint / evidence）
    if let Some(rv) = req.get("refs") {
        let Some(arr) = rv.as_array() else {
            return Err(err_at("NF-CTX-001", "$.refs", "refs 必须是数组（每项 {kind,ref,path?|text?,digest?,start_line?,end_line?}）"));
        };
        if arr.len() > MAX_ITEMS {
            return Err(err_at("NF-CTX-001", "$.refs", format!("显式 refs 最多 {MAX_ITEMS} 项（实际 {}）", arr.len())));
        }
        for (i, r) in arr.iter().enumerate() {
            let rp = format!("$.refs[{i}]");
            let Some(o) = r.as_object() else {
                return Err(err_at("NF-CTX-001", &rp, "显式 ref 必须是 object：{kind, ref, path?|text?, digest?, start_line?, end_line?}"));
            };
            for k in o.keys() {
                if !["kind", "ref", "path", "text", "digest", "start_line", "end_line"].contains(&k.as_str()) {
                    return Err(err_at("NF-CTX-001", &format!("{rp}.{k}"), format!("显式 ref 不接受字段 {k}（只允许 kind/ref/path/text/digest/start_line/end_line）")));
                }
            }
            let kind = match o.get("kind").and_then(Value::as_str) {
                Some(k) if EXPLICIT_KINDS.contains(&k) => k.to_string(),
                Some(k) => return Err(err_at("NF-CTX-002", &format!("{rp}.kind"), format!("未知 item kind：{k:?}（只允许 document|block|constraint|evidence）")).with_fix("kind 用 document/block/constraint/evidence 之一")),
                None => return Err(err_at("NF-CTX-001", &format!("{rp}.kind"), "缺必填 kind（document|block|constraint|evidence）")),
            };
            let rid = match o.get("ref").and_then(Value::as_str) {
                Some(s) if valid_ref_id(s) => s.to_string(),
                Some(_) => return Err(err_at("NF-CTX-006", &format!("{rp}.ref"), "ref 非法：需 ^[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}$（item 的稳定引用名）").with_fix("给一个字母数字开头的唯一 ref 名，如 doc_brief / blk_intro / ev_metric")),
                None => return Err(err_at("NF-CTX-001", &format!("{rp}.ref"), "缺必填 ref（非空 string）")),
            };
            let exp_digest = match o.get("digest") {
                None | Some(Value::Null) => None,
                Some(Value::String(s)) if hex64(s) => Some(s.clone()),
                Some(_) => return Err(err_at("NF-CTX-001", &format!("{rp}.digest"), "digest 必须是 64 位小写 hex（sha256）；不知道可省略")),
            };
            let path_v = o.get("path").filter(|v| !v.is_null());
            let text_v = o.get("text").filter(|v| !v.is_null());
            if path_v.is_some() && text_v.is_some() {
                return Err(err_at("NF-CTX-001", &format!("{rp}.path"), "path 与 text 只能给一个（文件来源或内联文本）"));
            }
            if path_v.is_none() && text_v.is_none() {
                return Err(err_at("NF-CTX-001", &format!("{rp}.path"), "缺来源：给 path（root 内相对文件）或 text（内联文本）"));
            }
            let has_start = o.get("start_line").filter(|v| !v.is_null()).is_some();
            let has_end = o.get("end_line").filter(|v| !v.is_null()).is_some();
            let range: Option<(usize, usize)> = if has_start || has_end {
                if !(has_start && has_end) {
                    return Err(err_at("NF-CTX-001", &format!("{rp}.start_line"), "start_line 与 end_line 必须同时给（1-based 闭区间行号）"));
                }
                if kind != "block" {
                    return Err(err_at("NF-CTX-001", &format!("{rp}.start_line"), "start_line/end_line 只用于 kind=block（整篇文档请用 kind=document；内联块用 text 且不给行号）"));
                }
                let s = o.get("start_line").and_then(Value::as_u64).filter(|n| *n >= 1).ok_or_else(|| err_at("NF-CTX-001", &format!("{rp}.start_line"), "start_line 必须是 >=1 的整数（1-based 行号）"))?;
                let e = o.get("end_line").and_then(Value::as_u64).filter(|n| *n >= 1).ok_or_else(|| err_at("NF-CTX-001", &format!("{rp}.end_line"), "end_line 必须是 >=1 的整数（1-based 行号，含）"))?;
                if e < s {
                    return Err(err_at("NF-CTX-001", &format!("{rp}.end_line"), format!("end_line {e} 不能小于 start_line {s}")));
                }
                Some((s as usize, e as usize))
            } else {
                None
            };
            let (src_digest, path_label, text): (String, String, String) = if let Some(pv) = path_v {
                let Some(raw) = pv.as_str() else {
                    return Err(err_at("NF-CTX-001", &format!("{rp}.path"), "path 必须是 string（root 内相对文件路径）"));
                };
                let rel = match normalize_rel(raw) {
                    Ok(p) => p,
                    Err(e) => return Err(err_at("NF-CTX-010", &format!("{rp}.path"), format!("path 非法：{e}（{raw:?}）")).with_fix("给 root 内相对路径（如 inputs/brief.md），不含 .. / 绝对路径 / 盘符")),
                };
                let bytes = match read_source(root, &rel) {
                    Ok(b) => b,
                    Err(e) => return Err(err_at("NF-CTX-010", &format!("{rp}.path"), format!("路径不可读：{rel}（{e}）")).with_fix("把 UTF-8 文本文件放到 root 内该相对路径（≤4MiB/文件）；或检查 path 拼写")),
                };
                let actual = sha256_hex(&bytes);
                if let Some(d) = &exp_digest {
                    if d != &actual {
                        return Err(err_at("NF-CTX-014", &format!("{rp}.digest"), format!("ref {rid} 摘要不符：声明 digest {d} ≠ 当前文件 sha256 {actual}（文件已改/陈旧）")).with_fix("刷新显式 ref 的 digest 为当前 sha256，或恢复文件；不要静默忽略"));
                    }
                }
                let full = match String::from_utf8(bytes) {
                    Ok(s) => s,
                    Err(_) => return Err(err_at("NF-CTX-010", &format!("{rp}.path"), format!("文件不是 UTF-8 文本：{rel}（二进制不能当上下文）")).with_fix("只把 UTF-8 文本文件放进上下文")),
                };
                if kind == "block" {
                    let Some((s, e)) = range else {
                        return Err(err_at("NF-CTX-001", &format!("{rp}.start_line"), "block 用 path 时必须给 start_line/end_line（1-based 闭区间行号），或改用 text 内联块"));
                    };
                    let lines: Vec<&str> = full.lines().collect();
                    if s > lines.len() || e > lines.len() {
                        return Err(err_at("NF-CTX-010", &format!("{rp}.end_line"), format!("行区间 {s}-{e} 超出文件范围（{rel} 共 {} 行）", lines.len())).with_fix(format!("start_line/end_line 用 1-based 闭区间且 <= 文件行数 {}", lines.len())));
                    }
                    let sel = lines[(s - 1)..e].join("\n");
                    (actual, format!("{rel}#L{s}-L{e}"), sel)
                } else {
                    (actual, rel, full)
                }
            } else {
                let Some(t) = text_v.and_then(Value::as_str) else {
                    return Err(err_at("NF-CTX-001", &format!("{rp}.text"), "text 必须是 string（内联文本）"));
                };
                if t.is_empty() {
                    return Err(err_at("NF-CTX-001", &format!("{rp}.text"), "内联 text 不能为空（空内容请用空文件 path）"));
                }
                if t.len() > MAX_SOURCE_BYTES {
                    return Err(err_at("NF-CTX-001", &format!("{rp}.text"), format!("内联 text 过大（{} 字节 > {MAX_SOURCE_BYTES}）", t.len())));
                }
                let actual = sha_text(t);
                if let Some(d) = &exp_digest {
                    if d != &actual {
                        return Err(err_at("NF-CTX-014", &format!("{rp}.digest"), format!("ref {rid} 摘要不符：声明 digest {d} ≠ 内联 text sha256 {actual}")).with_fix("刷新显式 ref 的 digest 为 sha256(text UTF-8 字节)，或删掉 digest 让清单计算"));
                    }
                }
                (actual, format!("inline:{rid}"), t.to_string())
            };
            let seq = cands.len();
            push_candidate(&mut cands, &mut seen, Candidate {
                kind: kind.clone(), ref_id: rid.clone(), path: path_label, digest: src_digest, text, source: "explicit".to_string(), seq,
            }, &format!("{rp}.ref"), "给显式 ref 换一个不与其它 item/ref 重复的 ref id")?;
        }
    }
    if cands.len() > MAX_ITEMS {
        return Err(err_at("NF-CTX-001", "$.refs", format!("候选上下文项 {} 超过上限 {MAX_ITEMS}（constraints+acceptance+refs+显式 refs）", cands.len())).with_fix("减少显式 refs / 任务 refs 数量（≤2000 项）"));
    }
    Ok((cands, skipped))
}

// ================================================================ manifest digest / build

fn context_digest_of(m: &Value) -> String {
    let keys = ["schema", "task_id", "task_digest", "token_budget", "token_estimate", "strategy", "tokens_used", "items", "decisions", "skipped", "context_text"];
    let mut o = Map::new();
    if let Some(src) = m.as_object() {
        for k in keys {
            if let Some(v) = src.get(k) {
                o.insert(k.to_string(), v.clone());
            }
        }
    }
    dg(&Value::Object(o))
}

fn build_manifest(call_id: &str, info: &TaskInfo, budget: u64, strategy: &str, by: &str, at: &str, cands: &[Candidate], skipped: &[Value]) -> Result<Value, CoreError> {
    let mut sorted: Vec<&Candidate> = cands.iter().collect();
    sorted.sort_by(|a, b| kind_priority(&a.kind).cmp(&kind_priority(&b.kind)).then(a.seq.cmp(&b.seq)));
    let budget_chars = (budget as usize).saturating_mul(4);
    let mut current = String::new();
    let mut current_chars: usize = 0;
    let mut items: Vec<Value> = Vec::with_capacity(sorted.len());
    let mut decisions: Vec<Value> = Vec::with_capacity(sorted.len());
    for (order, c) in sorted.iter().enumerate() {
        let full_chars = c.text.chars().count();
        let full_tokens = tokens_for_chars(full_chars as u64);
        let header = format!("[{order}] {} ref={} path={}\n", c.kind, one_line(&c.ref_id), one_line(&c.path));
        let sep = if current.is_empty() { "" } else { "\n\n" };
        let overhead = sep.chars().count() + header.chars().count();
        let avail: Option<usize> = budget_chars.saturating_sub(current_chars).checked_sub(overhead);
        let (action, inc_text, inc_chars, inc_tokens, reason, included, truncated): (&str, Option<String>, usize, u64, &str, bool, bool) = match avail {
            Some(a) if full_chars <= a => ("included", Some(c.text.clone()), full_chars, full_tokens, "within_budget", true, false),
            Some(a) if a > 0 => {
                let prefix: String = c.text.chars().take(a).collect();
                let pc = prefix.chars().count();
                ("truncated", Some(prefix), pc, tokens_for_chars(pc as u64), "budget_truncated", true, true)
            }
            _ => ("dropped", None, 0, 0, "budget_exhausted", false, false),
        };
        if let Some(t) = inc_text {
            current.push_str(sep);
            current.push_str(&header);
            current.push_str(&t);
            current_chars += overhead + inc_chars;
        }
        let text_digest = sha_text(&c.text);
        items.push(json!({
            "kind": c.kind, "ref": c.ref_id, "path": c.path, "digest": c.digest, "text_digest": text_digest,
            "full_tokens": full_tokens, "tokens": inc_tokens, "included": included, "truncated": truncated,
            "order": order as u64, "reason": reason, "source": c.source,
        }));
        decisions.push(json!({
            "item_ref": c.ref_id, "action": action, "before_tokens": full_tokens, "after_tokens": inc_tokens, "reason": reason,
        }));
    }
    let tokens_used = tokens_for_chars(current_chars as u64);
    if tokens_used > budget {
        return Err(err("NF-CTX-020", format!("内部错误：裁剪后 tokens_used {tokens_used} > token_budget {budget}（未落盘）")));
    }
    let mut m = Map::new();
    m.insert("schema".to_string(), json!("nf-context-manifest/1"));
    m.insert("call_id".to_string(), json!(call_id));
    m.insert("task_id".to_string(), json!(info.task_id));
    m.insert("task_digest".to_string(), json!(info.task_digest));
    m.insert("token_budget".to_string(), json!(budget));
    m.insert("token_estimate".to_string(), json!({"method": TOKEN_METHOD, "version": TOKEN_VERSION}));
    m.insert("strategy".to_string(), json!(strategy));
    m.insert("tokens_used".to_string(), json!(tokens_used));
    m.insert("items".to_string(), Value::Array(items));
    m.insert("decisions".to_string(), Value::Array(decisions));
    m.insert("skipped".to_string(), Value::Array(skipped.to_vec()));
    m.insert("context_text".to_string(), json!(current));
    let digest = context_digest_of(&Value::Object(m.clone()));
    m.insert("context_digest".to_string(), json!(digest));
    m.insert("id".to_string(), json!(format!("ctx_{}", &digest[..16])));
    m.insert("at".to_string(), json!(at));
    m.insert("by".to_string(), json!(by));
    let manifest = Value::Object(m);
    self_check("NF-CTX-020", MANIFEST_SCHEMA_NAME, &manifest).map_err(|e| CoreError::new("NF-CTX-020").with_message(e.message).at(e.path.unwrap_or_else(|| "$".to_string())).with_fix("检查 nf-context-manifest/1 schema 与实现；重试 context assemble"))?;
    Ok(manifest)
}

// ================================================================ verify

fn check_manifest(m: &Value) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    let ivs = validate(MANIFEST_SCHEMA_NAME, m);
    for i in &ivs {
        out.push(issue("NF-CTX-041", &i.path, format!("nf-context-manifest/1 不合法：{}", i.message), "按 app/schema/nf-context-manifest.schema.json 修复；或重新 nf context assemble 生成清单"));
    }
    if !out.is_empty() {
        return out;
    }
    let computed = context_digest_of(m);
    if sv(m, "context_digest") != computed {
        out.push(issue("NF-CTX-040", "$.context_digest", format!("context_digest 复算不符（清单声明 {}，复算 {computed}）：清单被改/损坏", sv(m, "context_digest")), "不要手改 <root>/context-manifests/*.json；按原输入重新 context assemble 生成新 call_id；或恢复原清单"));
    }
    let want_id = format!("ctx_{}", &computed[..16.min(computed.len())]);
    if sv(m, "id") != want_id {
        out.push(issue("NF-CTX-040", "$.id", format!("清单 id 与 context_digest 不符（声明 {}，期望 {want_id}）", sv(m, "id")), "不要手改清单；重新 context assemble"));
    }
    let text = sv(m, "context_text");
    let estimated = estimate_tokens(text);
    let tokens_used = m.get("tokens_used").and_then(Value::as_u64).unwrap_or(u64::MAX);
    let budget = m.get("token_budget").and_then(Value::as_u64).unwrap_or(0);
    if estimated != tokens_used {
        out.push(issue("NF-CTX-043", "$.tokens_used", format!("tokens_used {tokens_used} ≠ 按 {TOKEN_METHOD} v{TOKEN_VERSION} 复算 context_text 的 {estimated}"), "不要手改 tokens_used/context_text；重新 context assemble"));
    }
    if tokens_used > budget {
        out.push(issue("NF-CTX-043", "$.tokens_used", format!("tokens_used {tokens_used} 超过 token_budget {budget}（预算约束被破坏）"), "重新 context assemble（按预算裁剪），不要手改清单"));
    }
    let items = m.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
    let decisions = m.get("decisions").and_then(Value::as_array).cloned().unwrap_or_default();
    if items.len() != decisions.len() {
        out.push(issue("NF-CTX-043", "$.decisions", format!("items 数 {} ≠ decisions 数 {}（每个 item 必须有一条决定）", items.len(), decisions.len()), "重新 context assemble；不要手改清单"));
    }
    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut sum_tokens: u64 = 0;
    for (i, it) in items.iter().enumerate() {
        let p = format!("$.items[{i}]");
        let order = it.get("order").and_then(Value::as_u64).unwrap_or(u64::MAX);
        if order != i as u64 {
            out.push(issue("NF-CTX-043", &format!("{p}.order"), format!("items[{i}].order={order} 不连续（必须 0..n-1 的确定顺序）"), "重新 context assemble；不要手改顺序"));
        }
        let r = sv(it, "ref").to_string();
        if !seen.insert(r.clone()) {
            out.push(issue("NF-CTX-043", &format!("{p}.ref"), format!("item ref 重复：{r}"), "重新 context assemble；ref 必须唯一"));
        }
        let full = it.get("full_tokens").and_then(Value::as_u64).unwrap_or(u64::MAX);
        let tok = it.get("tokens").and_then(Value::as_u64).unwrap_or(u64::MAX);
        let included = it.get("included").and_then(Value::as_bool).unwrap_or(false);
        let truncated = it.get("truncated").and_then(Value::as_bool).unwrap_or(false);
        let item_reason = sv(it, "reason");
        if tok > full {
            out.push(issue("NF-CTX-043", &format!("{p}.tokens"), format!("tokens {tok} > full_tokens {full}（纳入 token 不能超过候选全量）"), "重新 context assemble；不要手改 tokens"));
        }
        if truncated && (!included || tok > full) {
            out.push(issue("NF-CTX-043", &format!("{p}.truncated"), format!("truncated=true 但 included={included} tokens={tok} full_tokens={full}（截断项必须 included 且 tokens<=full_tokens）"), "重新 context assemble；不要手改 truncated/tokens"));
        }
        if included {
            sum_tokens = sum_tokens.saturating_add(tok);
            if truncated && item_reason != "budget_truncated" {
                out.push(issue("NF-CTX-043", &format!("{p}.reason"), format!("truncated item 的 reason 必须是 budget_truncated（实际 {item_reason:?}）"), "重新 context assemble；不要手改 reason"));
            }
            if !truncated && item_reason != "within_budget" {
                out.push(issue("NF-CTX-043", &format!("{p}.reason"), format!("完整纳入项的 reason 必须是 within_budget（实际 {item_reason:?}）"), "重新 context assemble；不要手改 reason"));
            }
        } else if tok != 0 || truncated || item_reason != "budget_exhausted" {
            out.push(issue("NF-CTX-043", &format!("{p}.reason"), format!("未纳入项必须 tokens=0/truncated=false/reason=budget_exhausted（实际 tokens={tok} truncated={truncated} reason={item_reason:?}）"), "重新 context assemble；不要手改 item"));
        }
        if let Some(d) = decisions.get(i) {
            let dp = format!("$.decisions[{i}]");
            let act = sv(d, "action");
            let (want_included, want_truncated) = match act {
                "included" => (true, false),
                "truncated" => (true, true),
                "dropped" => (false, false),
                _ => (false, false),
            };
            if sv(d, "item_ref") != r {
                out.push(issue("NF-CTX-043", &format!("{dp}.item_ref"), format!("decision[{i}].item_ref {:?} ≠ items[{i}].ref {r:?}（决定必须按顺序逐项对齐）", sv(d, "item_ref")), "重新 context assemble；不要手改 decisions"));
            }
            if included != want_included || truncated != want_truncated {
                out.push(issue("NF-CTX-043", &format!("{dp}.action"), format!("decision[{i}].action={act:?} 与 item 的 included={included}/truncated={truncated} 不一致"), "重新 context assemble；不要手改 decisions"));
            }
            let before = d.get("before_tokens").and_then(Value::as_u64).unwrap_or(u64::MAX);
            let after = d.get("after_tokens").and_then(Value::as_u64).unwrap_or(u64::MAX);
            if before != full {
                out.push(issue("NF-CTX-043", &format!("{dp}.before_tokens"), format!("decision[{i}].before_tokens {before} ≠ item full_tokens {full}"), "重新 context assemble；不要手改 decisions"));
            }
            if after != tok {
                out.push(issue("NF-CTX-043", &format!("{dp}.after_tokens"), format!("decision[{i}].after_tokens {after} ≠ item tokens {tok}"), "重新 context assemble；不要手改 decisions"));
            }
        }
    }
    if tokens_used != u64::MAX && sum_tokens > tokens_used {
        out.push(issue("NF-CTX-043", "$.tokens_used", format!("items 纳入 tokens 之和 {sum_tokens} > tokens_used {tokens_used}（自相矛盾）"), "重新 context assemble；不要手改 tokens"));
    }
    out
}

fn summarize(m: &Value) -> Value {
    let items = m.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
    let included = items.iter().filter(|it| it.get("included").and_then(Value::as_bool) == Some(true)).count();
    let truncated = items.iter().filter(|it| it.get("truncated").and_then(Value::as_bool) == Some(true)).count();
    let dropped = items.len().saturating_sub(included);
    json!({
        "call_id": sv(m, "call_id"), "id": sv(m, "id"), "task_id": sv(m, "task_id"),
        "context_digest": sv(m, "context_digest"),
        "token_budget": m.get("token_budget").cloned().unwrap_or(Value::Null),
        "tokens_used": m.get("tokens_used").cloned().unwrap_or(Value::Null),
        "item_count": items.len(), "included_count": included, "truncated_count": truncated, "dropped_count": dropped,
        "at": sv(m, "at"), "by": sv(m, "by"),
    })
}

fn list_manifest_files(root: &Path) -> Vec<(String, String)> {
    let dir = root.join(MANIFESTS_DIR);
    let mut out: Vec<(String, String)> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        let mut names: Vec<String> = rd.filter_map(|e| e.ok().map(|e| e.file_name().to_string_lossy().into_owned())).collect();
        names.sort();
        for name in names {
            if name.starts_with('.') || !name.ends_with(".json") {
                continue;
            }
            let p = dir.join(&name);
            if p.is_file() {
                let stem = name.trim_end_matches(".json").to_string();
                out.push((stem, format!("{MANIFESTS_DIR}/{name}")));
            }
        }
    }
    out
}

fn load_manifest_checked(root: &Path, call_id: &str) -> Result<Value, CoreError> {
    if !valid_call_id(call_id) {
        return Err(err_at("NF-CTX-001", "$.call_id", format!("call_id 非法：{call_id:?}（需 ^[A-Za-z0-9][A-Za-z0-9._-]{{0,127}}$）")));
    }
    let rel = format!("{MANIFESTS_DIR}/{call_id}.json");
    let p = root.join(MANIFESTS_DIR).join(format!("{call_id}.json"));
    let bytes = fs::read(&p).map_err(|_| err_at("NF-CTX-004", "$.call_id", format!("找不到 call_id {call_id} 的上下文清单（{rel} 不存在）；先 context assemble 或 context list 查已存 call_id")).with_fix("用 nf context list --root D 查已保存的调用；或在调用前 nf context assemble --call-id ... 生成清单"))?;
    let m: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-CTX-042", &format!("{rel}"), format!("清单不是合法 JSON（被改/损坏）：{e}")).with_fix("不要手改 <root>/context-manifests/*.json；恢复原清单或按原输入重新 context assemble"))?;
    let issues = check_manifest(&m);
    if let Some(i) = issues.first() {
        return Err(CoreError::new(sv(i, "code")).with_message(sv(i, "message")).at(sv(i, "path")).with_fix(sv(i, "fix")));
    }
    if sv(&m, "call_id") != call_id {
        return Err(err_at("NF-CTX-040", "$.call_id", format!("文件名 {call_id}.json 与清单内 call_id {} 不符（被改名/移动）", sv(&m, "call_id"))).with_fix("恢复原文件名 <call_id>.json；不要手改 context-manifests"));
    }
    Ok(m)
}

// ================================================================ ops

pub fn context_assemble_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-CTX-001", "context-assemble 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let call_id = need_str(req, "call_id")?;
    if !valid_call_id(&call_id) {
        return Err(err_at("NF-CTX-001", "$.call_id", format!("call_id 非法：{call_id:?}（需 ^[A-Za-z0-9][A-Za-z0-9._-]{{0,127}}$，不含路径分隔符）")).with_fix("给一个字母数字开头的 call id（只含字母数字/._-），如 call_2026_001"));
    }
    let budget = match req.get("token_budget") {
        Some(Value::Number(n)) => match n.as_u64() {
            Some(b) if b <= MAX_BUDGET => b,
            Some(_) => return Err(err_at("NF-CTX-001", "$.token_budget", format!("token_budget 过大（{} > {MAX_BUDGET}）；拒绝无界上下文", n)).with_fix(format!("token_budget 用 0..={MAX_BUDGET} 的非负整数"))),
            None => return Err(err_at("NF-CTX-001", "$.token_budget", "token_budget 必须是非负整数（不接受负数/小数）").with_fix("补 token_budget: 6000 之类的非负整数")),
        },
        Some(_) => return Err(err_at("NF-CTX-001", "$.token_budget", "token_budget 必须是非负整数").with_fix("补 token_budget: 6000 之类的非负整数")),
        None => return Err(err_at("NF-CTX-001", "$.token_budget", "缺必填字段 token_budget：每次上下文装配必须有显式 token 预算（没有默认无界预算）").with_fix("给 token_budget: <非负整数>，例如 6000；预算 0 也要显式传 0")),
    };
    for k in req.as_object().map(|o| o.keys().cloned().collect::<Vec<_>>()).unwrap_or_default() {
        if !REQUEST_KEYS.contains(&k.as_str()) {
            return Err(err_at("NF-CTX-001", &format!("$.{k}"), format!("context-assemble 不接受字段 {k}（只允许 {}）", REQUEST_KEYS.join("/"))));
        }
    }
    let strategy = opt_str(req, "strategy")?.unwrap_or_else(|| STRATEGY.to_string());
    if strategy != STRATEGY {
        return Err(err_at("NF-CTX-002", "$.strategy", format!("未知选择策略 {strategy:?}；只支持 {STRATEGY}（constraint → evidence → block → document，同 kind 按收集顺序）")).with_fix(format!("省略 strategy 或传 {STRATEGY}")));
    }
    let by = opt_str(req, "by")?.unwrap_or_else(|| "local".to_string());
    let at = opt_str(req, "at")?.unwrap_or_else(now_iso);
    let info = load_task(&root, req)?;
    let (cands, skipped) = collect_candidates(req, &root, &info)?;
    let manifest = build_manifest(&call_id, &info, budget, &strategy, &by, &at, &cands, &skipped)?;
    let path = root.join(MANIFESTS_DIR).join(format!("{call_id}.json"));
    if path.exists() {
        let rel = format!("{MANIFESTS_DIR}/{call_id}.json");
        let existing_raw = fs::read(&path).map_err(|e| err_at("NF-CTX-020", "$.call_id", format!("读取已存在清单失败（{rel}）：{e}")).with_fix("检查 <root>/context-manifests 权限后重试"))?;
        let existing: Value = serde_json::from_slice(&existing_raw).map_err(|e| err_at("NF-CTX-042", "$.call_id", format!("call_id {call_id} 已有清单文件但不是合法 JSON（被改/损坏）：{e}")).with_fix("恢复该清单文件或改用新的 call_id；不覆盖已有文件"))?;
        let issues = check_manifest(&existing);
        if let Some(i) = issues.first() {
            return Err(CoreError::new(sv(i, "code")).with_message(format!("call_id {call_id} 已有清单不可信：{}", sv(i, "message"))).at(sv(i, "path")).with_fix("恢复原清单文件，或改用新的 call_id；不覆盖损坏清单"));
        }
        if sv(&existing, "context_digest") == sv(&manifest, "context_digest") {
            if sv(&existing, "call_id") != call_id {
                return Err(err_at("NF-CTX-040", "$.call_id", format!("文件名 {call_id}.json 与已有清单 call_id {} 不符", sv(&existing, "call_id"))));
            }
            return Ok((0, existing));
        }
        return Err(err_at("NF-CTX-005", "$.call_id", format!("call_id {call_id} 已存在另一份上下文清单（已有 context_digest {}，本次 {}）：拒绝覆盖", sv(&existing, "context_digest"), sv(&manifest, "context_digest"))).with_fix("换一个新的 call_id（每次 AI 调用一个 call id）；旧清单保持不可变"));
    }
    let bytes = canonical_string_allow_float(&manifest).into_bytes();
    atomic_write(&path, &bytes)?;
    Ok((0, manifest))
}

pub fn context_show_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-CTX-001", "context-show 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let call_id = need_str(req, "call_id")?;
    let m = load_manifest_checked(&root, &call_id)?;
    Ok((0, m))
}

pub fn context_list_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-CTX-001", "context-list 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let mut manifests: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for (stem, rel) in list_manifest_files(&root) {
        let p = root.join(&rel);
        let bytes = match fs::read(&p) {
            Ok(b) => b,
            Err(e) => {
                invalid.push(json!({"path": rel, "code": "NF-CTX-042", "message": format!("清单不可读：{e}"), "fix": "恢复清单文件或删除损坏文件"}));
                continue;
            }
        };
        let m: Value = match serde_json::from_slice(&bytes) {
            Ok(v) => v,
            Err(e) => {
                invalid.push(json!({"path": rel, "code": "NF-CTX-042", "message": format!("清单不是合法 JSON（被改/损坏）：{e}"), "fix": "恢复原清单；不要手改 <root>/context-manifests/*.json"}));
                continue;
            }
        };
        let issues = check_manifest(&m);
        let mut bad = issues.first().cloned();
        if bad.is_none() && sv(&m, "call_id") != stem {
            bad = Some(issue("NF-CTX-040", "$.call_id", format!("文件名 {stem}.json 与清单内 call_id {} 不符（被改名/移动）", sv(&m, "call_id")), "恢复原文件名 <call_id>.json；不要手改 context-manifests"));
        }
        if let Some(i) = bad {
            invalid.push(json!({"path": rel, "code": sv(&i, "code"), "message": sv(&i, "message"), "fix": sv(&i, "fix")}));
            continue;
        }
        manifests.push(summarize(&m));
    }
    let list_digest = dg(&json!({"manifests": manifests, "invalid": invalid}));
    let out = json!({
        "schema": "nf-context-list/1", "count": manifests.len(), "manifests": manifests,
        "invalid": invalid, "list_digest": list_digest,
    });
    self_check("NF-CTX-020", LIST_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

pub fn context_verify_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-CTX-001", "context-verify 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let call_id_opt = opt_str(req, "call_id")?;
    let mut targets = list_manifest_files(&root);
    if let Some(cid) = &call_id_opt {
        if !valid_call_id(cid) {
            return Err(err_at("NF-CTX-001", "$.call_id", format!("call_id 非法：{cid:?}（需 ^[A-Za-z0-9][A-Za-z0-9._-]{{0,127}}$）")));
        }
        targets.retain(|(c, _)| c == cid);
        if targets.is_empty() {
            targets.push((cid.clone(), format!("{MANIFESTS_DIR}/{cid}.json")));
        }
    }
    let mut manifests_out: Vec<Value> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    let mut checked: u64 = 0;
    for (stem, rel) in targets {
        let p = root.join(&rel);
        if !p.is_file() {
            issues.push(issue("NF-CTX-004", &rel, format!("清单文件不存在：{rel}（call_id {stem}）"), "用 nf context list --root D 查已保存的 call_id；或先 context assemble"));
            manifests_out.push(json!({"call_id": stem, "path": rel, "ok": false}));
            continue;
        }
        checked += 1;
        let bytes = match fs::read(&p) {
            Ok(b) => b,
            Err(e) => {
                issues.push(issue("NF-CTX-042", &rel, format!("清单不可读：{e}"), "恢复清单文件或删除损坏文件"));
                manifests_out.push(json!({"call_id": stem, "path": rel, "ok": false}));
                continue;
            }
        };
        let m: Value = match serde_json::from_slice(&bytes) {
            Ok(v) => v,
            Err(e) => {
                issues.push(issue("NF-CTX-042", &rel, format!("清单不是合法 JSON（被改/损坏）：{e}"), "恢复原清单；不要手改 <root>/context-manifests/*.json"));
                manifests_out.push(json!({"call_id": stem, "path": rel, "ok": false}));
                continue;
            }
        };
        let mut ms = check_manifest(&m);
        if ms.is_empty() && sv(&m, "call_id") != stem {
            ms.push(issue("NF-CTX-040", "$.call_id", format!("文件名 {stem}.json 与清单内 call_id {} 不符（被改名/移动）", sv(&m, "call_id")), "恢复原文件名 <call_id>.json；不要手改 context-manifests"));
        }
        for i in &ms {
            issues.push(json!({
                "code": sv(i, "code"), "severity": "error",
                "path": format!("{rel}#{}", sv(i, "path")),
                "message": sv(i, "message"), "fix": sv(i, "fix"),
            }));
        }
        let mut entry = json!({"call_id": stem, "path": rel, "ok": ms.is_empty()});
        if let Some(d) = m.get("context_digest").and_then(Value::as_str) {
            if hex64(d) {
                entry["context_digest"] = json!(d);
            }
        }
        manifests_out.push(entry);
    }
    let mut report = json!({
        "schema": "nf-context-verify/1", "ok": issues.is_empty(), "checked": checked,
        "manifests": manifests_out, "issues": issues,
    });
    let vd = dg(&report);
    report["verify_digest"] = json!(vd);
    self_check("NF-CTX-020", VERIFY_SCHEMA_NAME, &report)?;
    Ok((0, report))
}
