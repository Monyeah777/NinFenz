//! V6-61 锁定槽位 / 保护对象（nf-protection-lock/1）：锁定 root 内 path / field(JSON Pointer) / block(行区间) / slot(命名集合项)，
//! 记录当时摘要、原因与具名人类锁定人；active 锁在关键写入前由公共 guard 比较 before/after 字节，命中受保护内容改动 → 零写阻塞。
//!
//! - 存储：<root>/protection-locks/<id>.json（id = pl_<16hex>；lock_digest 封存整条记录；release 不删除记录，previous_lock_digests 保留原封存链）。
//! - 写 op（fs_write + capability edit + consent；另需显式 confirm=true + 非空 reason + 具名人类 locked_by）：
//!   protection-lock-create / protection-lock-release。只读：list / show / digest / check-change。
//! - 公共 guard：candidate-accept、action-apply/undo/redo、projection-reproject/tweak/reset 写盘前调用 check_change_guard。
//! - 错误码 NF-PL-xxx（与并发锁/运行锁 NF-LOCK-xxx 区分）。
use crate::canonical::{canonical_string_allow_float, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime};

pub const LOCK_SCHEMA: &str = "nf-protection-lock";
pub const OPERATION_SCHEMA: &str = "nf-protection-lock-operation";
pub const LIST_SCHEMA: &str = "nf-protection-lock-list";
pub const SHOW_SCHEMA: &str = "nf-protection-lock-show";
pub const DIGEST_SCHEMA: &str = "nf-protection-lock-digest";
pub const GUARD_SCHEMA: &str = "nf-protection-guard";
const LOCK_VALUE: &str = "nf-protection-lock/1";
const LOCKS_DIR: &str = "protection-locks";
const KINDS: [&str; 4] = ["path", "field", "block", "slot"];
const COLLECTIONS: [&str; 4] = ["slots", "placements", "blocks", "sections"];

fn err(code: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message)
}
fn err_at(code: &str, path: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message).at(path)
}
fn sv<'a>(v: &'a Value, k: &str) -> &'a str {
    v.get(k).and_then(Value::as_str).unwrap_or("")
}
fn hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}
fn dg(v: &Value) -> String {
    sha256_hex(canonical_string_allow_float(v).as_bytes())
}
fn without_keys(v: &Value, keys: &[&str]) -> Value {
    let mut out = v.clone();
    if let Some(o) = out.as_object_mut() {
        for k in keys {
            o.remove(*k);
        }
    }
    out
}
fn now_iso() -> String {
    crate::runtime_variables::now_iso()
}
/// 把 root 相对 POSIX 路径逐段 push（避免 Windows 上 / 与 \\ 混用）。
fn rjoin(root: &Path, rel: &str) -> PathBuf {
    let mut p = root.to_path_buf();
    for seg in rel.split('/') {
        if !seg.is_empty() {
            p.push(seg);
        }
    }
    p
}
fn atomic_write(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err("NF-PL-006", format!("创建保护锁目录失败（{}）：{e}", dir.display())));
    }
    let nanos = SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-pl-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-PL-006", format!("写保护锁临时文件失败（{}）：{e}", tmp.display())));
    }
    if path.exists() {
        let _ = fs::remove_file(path);
    }
    match fs::rename(&tmp, path) {
        Ok(_) => Ok(()),
        Err(e) => {
            let _ = fs::remove_file(&tmp);
            Err(err("NF-PL-006", format!("保护锁落盘失败（{}）：{e}", path.display())))
        }
    }
}
fn self_check(schema: &str, value: &Value) -> Result<(), CoreError> {
    if let Some(i) = validate(schema, value).into_iter().next() {
        return Err(err("NF-PL-031", format!("内部 schema 自检失败（{schema}）：{} @ {}", i.message, i.path)));
    }
    Ok(())
}
fn reject_unknown(req: &Value, allowed: &[&str]) -> Result<(), CoreError> {
    if let Some(o) = req.as_object() {
        for k in o.keys() {
            if !allowed.contains(&k.as_str()) {
                return Err(err_at("NF-PL-001", &format!("$.{k}"), format!("未知请求字段 {k}（允许：{}）", allowed.join(", "))));
            }
        }
    } else {
        return Err(err("NF-PL-001", "请求必须是 JSON object"));
    }
    Ok(())
}
fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    match req.get("root").and_then(Value::as_str) {
        Some(s) if !s.trim().is_empty() => Ok(PathBuf::from(s.trim())),
        _ => Err(err_at("NF-PL-001", "$.root", "缺必填字段 root（NF Studio 数据根目录）")),
    }
}
fn normalize_rel(raw: &str, ctx: &str) -> Result<String, CoreError> {
    let t = raw.trim().replace('\\', "/");
    if t.is_empty() || t.starts_with('/') || t.contains(':') || t.contains('\0') {
        return Err(err_at("NF-PL-001", ctx, format!("目标路径必须是 root 内相对 POSIX 路径（不给绝对路径/盘符）：{raw:?}")));
    }
    let mut parts: Vec<String> = Vec::new();
    for c in t.split('/') {
        if c.is_empty() || c == "." { continue; }
        if c == ".." {
            return Err(err_at("NF-PL-001", ctx, format!("目标路径不得含 ..（越出 root）：{raw:?}")));
        }
        parts.push(c.to_string());
    }
    if parts.is_empty() {
        return Err(err_at("NF-PL-001", ctx, "目标路径为空"));
    }
    let rel = parts.join("/");
    if rel == LOCKS_DIR || rel.starts_with(&format!("{LOCKS_DIR}/")) {
        return Err(err_at("NF-PL-001", ctx, "不得锁定 protection-locks/ 自身存储"));
    }
    Ok(rel)
}

fn parse_target(raw: &Value, ctx: &str) -> Result<Value, CoreError> {
    let Some(o) = raw.as_object() else {
        return Err(err_at("NF-PL-001", ctx, "target 必须是 object {kind,path,pointer?,line_start?,line_end?,selector?}"));
    };
    for k in o.keys() {
        if !["kind", "path", "pointer", "line_start", "line_end", "selector"].contains(&k.as_str()) {
            return Err(err_at("NF-PL-001", &format!("{ctx}.{k}"), format!("target 未知字段 {k}")));
        }
    }
    let kind = o.get("kind").and_then(Value::as_str).unwrap_or("").trim().to_string();
    if !KINDS.contains(&kind.as_str()) {
        return Err(err_at("NF-PL-001", &format!("{ctx}.kind"), format!("target.kind 必须是 path|field|block|slot；当前 {kind:?}")));
    }
    let raw_path = o.get("path").and_then(Value::as_str).unwrap_or("");
    let path = normalize_rel(raw_path, &format!("{ctx}.path"))?;
    let given = |k: &str| -> bool { o.get(k).map(|v| !v.is_null()).unwrap_or(false) };
    let mut pointer = Value::Null;
    let mut line_start = Value::Null;
    let mut line_end = Value::Null;
    let mut selector = Value::Null;
    match kind.as_str() {
        "path" => {
            for k in ["pointer", "line_start", "line_end", "selector"] {
                if given(k) { return Err(err_at("NF-PL-001", &format!("{ctx}.{k}"), format!("kind=path 不得给 {k}"))); }
            }
        }
        "field" => {
            let p = o.get("pointer").and_then(Value::as_str).unwrap_or("");
            if p.is_empty() || !p.starts_with('/') {
                return Err(err_at("NF-PL-001", &format!("{ctx}.pointer"), "kind=field 需要 JSON Pointer pointer（以 / 开头，如 /slots/0/text）"));
            }
            for k in ["line_start", "line_end", "selector"] {
                if given(k) { return Err(err_at("NF-PL-001", &format!("{ctx}.{k}"), format!("kind=field 不得给 {k}"))); }
            }
            pointer = json!(p);
        }
        "block" => {
            let s = o.get("line_start").and_then(Value::as_u64);
            let e = o.get("line_end").and_then(Value::as_u64);
            let (Some(s), Some(e)) = (s, e) else {
                return Err(err_at("NF-PL-001", ctx, "kind=block 需要整数 line_start + line_end（1-based 闭区间）"));
            };
            if s == 0 || e < s {
                return Err(err_at("NF-PL-001", &format!("{ctx}.line_start"), format!("行区间非法：line_start={s}, line_end={e}（需 1<=start<=end）")));
            }
            for k in ["pointer", "selector"] {
                if given(k) { return Err(err_at("NF-PL-001", &format!("{ctx}.{k}"), format!("kind=block 不得给 {k}"))); }
            }
            line_start = json!(s);
            line_end = json!(e);
        }
        "slot" => {
            let Some(sel) = o.get("selector").and_then(Value::as_object) else {
                return Err(err_at("NF-PL-001", &format!("{ctx}.selector"), "kind=slot 需要 selector {collection,id}（如 {collection:\"slots\",id:\"SLT-01\"}）"));
            };
            for k in sel.keys() {
                if k != "collection" && k != "id" {
                    return Err(err_at("NF-PL-001", &format!("{ctx}.selector.{k}"), format!("selector 未知字段 {k}")));
                }
            }
            let c = sel.get("collection").and_then(Value::as_str).unwrap_or("");
            if !COLLECTIONS.contains(&c) {
                return Err(err_at("NF-PL-001", &format!("{ctx}.selector.collection"), format!("selector.collection 必须是 slots|placements|blocks|sections；当前 {c:?}")));
            }
            let sid = sel.get("id").and_then(Value::as_str).unwrap_or("").trim();
            if sid.is_empty() || sid.chars().count() > 128 {
                return Err(err_at("NF-PL-001", &format!("{ctx}.selector.id"), "selector.id 必填（1..128 字符）"));
            }
            for k in ["pointer", "line_start", "line_end"] {
                if given(k) { return Err(err_at("NF-PL-001", &format!("{ctx}.{k}"), format!("kind=slot 不得给 {k}"))); }
            }
            selector = json!({"collection": c, "id": sid});
        }
        _ => {}
    }
    Ok(json!({"kind": kind, "path": path, "pointer": pointer, "line_start": line_start, "line_end": line_end, "selector": selector}))
}

fn read_target_bytes(root: &Path, rel: &str) -> Result<Vec<u8>, CoreError> {
    let p = rjoin(root, rel);
    let meta = fs::symlink_metadata(&p).map_err(|e| err_at("NF-PL-010", "$.target.path", format!("目标文件不存在或不可读：{rel}（{e}）")))?;
    if meta.file_type().is_symlink() || !meta.is_file() {
        return Err(err_at("NF-PL-010", "$.target.path", format!("目标不是普通文件（目录/符号链接不接受）：{rel}")));
    }
    fs::read(&p).map_err(|e| err_at("NF-PL-010", "$.target.path", format!("读取目标文件失败：{rel}（{e}）")))
}

/// 取第 start..=end 行（1-based，闭区间）原文，按 \n 拼接；超出范围返回 None。
fn block_text(text: &str, start: u64, end: u64) -> Option<String> {
    if start == 0 || end < start || text.is_empty() { return None; }
    let lines: Vec<&str> = text.split('\n').collect();
    let count = if text.ends_with('\n') { lines.len() - 1 } else { lines.len() };
    if end as usize > count { return None; }
    Some(lines[(start - 1) as usize..end as usize].join("\n"))
}
fn pointer_get<'a>(doc: &'a Value, ptr: &str) -> Option<&'a Value> {
    if ptr.is_empty() { return Some(doc); }
    if !ptr.starts_with('/') { return None; }
    let mut cur = doc;
    for raw in ptr[1..].split('/') {
        let key = raw.replace("~1", "/").replace("~0", "~");
        cur = match cur {
            Value::Object(m) => m.get(&key)?,
            Value::Array(a) => a.get(key.parse::<usize>().ok()?)?,
            _ => return None,
        };
    }
    Some(cur)
}
fn find_slot<'a>(doc: &'a Value, selector: &Value) -> Option<&'a Value> {
    let c = selector.get("collection").and_then(Value::as_str)?;
    let id = selector.get("id").and_then(Value::as_str)?;
    doc.get(c)?.as_array()?.iter().find(|e| e.get("id").and_then(Value::as_str) == Some(id))
}
/// 复算受保护区域在当前字节上的摘要；Err 表示无法求值（非 JSON/非 UTF-8 等），None 表示区域不存在。
pub fn resolve_region_digest(target: &Value, bytes: &[u8]) -> Result<Option<String>, String> {
    let kind = target.get("kind").and_then(Value::as_str).unwrap_or("");
    match kind {
        "path" => Ok(Some(sha256_hex(bytes))),
        "block" => {
            let text = std::str::from_utf8(bytes).map_err(|_| "目标不是 UTF-8 文本".to_string())?;
            let s = target.get("line_start").and_then(Value::as_u64).unwrap_or(0);
            let e = target.get("line_end").and_then(Value::as_u64).unwrap_or(0);
            Ok(block_text(text, s, e).map(|t| sha256_hex(t.as_bytes())))
        }
        "field" => {
            let doc: Value = serde_json::from_slice(bytes).map_err(|e| format!("JSON 解析失败：{e}"))?;
            let ptr = target.get("pointer").and_then(Value::as_str).unwrap_or("");
            Ok(pointer_get(&doc, ptr).map(|v| dg(v)))
        }
        "slot" => {
            let doc: Value = serde_json::from_slice(bytes).map_err(|e| format!("JSON 解析失败：{e}"))?;
            let sel = target.get("selector").cloned().unwrap_or(Value::Null);
            Ok(find_slot(&doc, &sel).map(|v| dg(v)))
        }
        _ => Err(format!("未知 target.kind：{kind}")),
    }
}

fn recompute_lock_digest(rec: &Value) -> String { dg(&without_keys(rec, &["lock_digest"])) }
fn derive_lock_id(rec: &Value) -> String {
    let body = without_keys(rec, &["id", "lock_digest", "status", "released_by", "released_at", "release_reason", "previous_lock_digests"]);
    format!("pl_{}", &dg(&body)[..16])
}
fn seal_record(rec: &mut Value) {
    let d = recompute_lock_digest(rec);
    if let Some(o) = rec.as_object_mut() { o.insert("lock_digest".to_string(), json!(d)); }
}

fn verify_record(rec: &Value) -> Result<(), String> {
    if let Some(i) = validate(LOCK_SCHEMA, rec).into_iter().next() {
        return Err(format!("不合 nf-protection-lock/1：{} @ {}", i.message, i.path));
    }
    if crate::human_confirmation::parse_principal(&rec["locked_by"]).is_err() {
        return Err("locked_by 不是合法具名人类 principal".to_string());
    }
    let status = sv(rec, "status");
    if status == "active" {
        if !rec["released_by"].is_null() || !rec["released_at"].is_null() || !rec["release_reason"].is_null() {
            return Err("status=active 却带释放信息".to_string());
        }
    } else if status == "released" {
        if rec["released_by"].is_null() || rec["released_at"].is_null() || rec["release_reason"].is_null() {
            return Err("status=released 缺 released_by/released_at/release_reason".to_string());
        }
        if crate::human_confirmation::parse_principal(&rec["released_by"]).is_err() {
            return Err("released_by 不是合法具名人类 principal".to_string());
        }
    } else {
        return Err("status 非法".to_string());
    }
    let d = recompute_lock_digest(rec);
    if sv(rec, "lock_digest") != d {
        return Err(format!("lock_digest 复算不符（声明 {}，复算 {d}）：记录被改", sv(rec, "lock_digest")));
    }
    let want_id = derive_lock_id(rec);
    if sv(rec, "id") != want_id {
        return Err(format!("id 与锁定元数据复算不符（声明 {}，复算 {want_id}）：被改", sv(rec, "id")));
    }
    Ok(())
}

/// 读取全部保护锁：合法 (记录, 相对路径) 与坏/被改 invalid 条目（不静默跳过）。
fn load_all(root: &Path) -> (Vec<(Value, String)>, Vec<Value>) {
    let dir = rjoin(root, LOCKS_DIR);
    let mut valid: Vec<(Value, String)> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let rd = match fs::read_dir(&dir) { Ok(r) => r, Err(_) => return (valid, invalid) };
    let mut files: Vec<PathBuf> = rd.filter_map(|e| e.ok().map(|e| e.path())).filter(|p| p.extension().and_then(|s| s.to_str()) == Some("json")).collect();
    files.sort();
    for p in files {
        let name = p.file_name().and_then(|s| s.to_str()).unwrap_or("").to_string();
        let rel = format!("{LOCKS_DIR}/{name}");
        let text = match fs::read_to_string(&p) {
            Ok(t) => t,
            Err(e) => { invalid.push(json!({"path": rel, "code": "NF-PL-005", "message": format!("读取失败：{e}")})); continue; }
        };
        let rec: Value = match serde_json::from_str(&text) {
            Ok(v) => v,
            Err(e) => { invalid.push(json!({"path": rel, "code": "NF-PL-005", "message": format!("不是合法 JSON：{e}")})); continue; }
        };
        match verify_record(&rec) {
            Ok(()) => {
                let stem = name.trim_end_matches(".json");
                if sv(&rec, "id") != stem {
                    invalid.push(json!({"path": rel, "code": "NF-PL-005", "message": format!("文件名与 id 不符（id={}）", sv(&rec, "id"))}));
                } else {
                    valid.push((rec, rel));
                }
            }
            Err(msg) => invalid.push(json!({"path": rel, "code": "NF-PL-005", "message": msg})),
        }
    }
    (valid, invalid)
}
fn load_valid_or_fail(root: &Path) -> Result<Vec<(Value, String)>, CoreError> {
    let (valid, invalid) = load_all(root);
    if let Some(i) = invalid.first() {
        return Err(err_at("NF-PL-005", sv(i, "path"), format!("保护锁存储有损坏/被改记录（{}）：{}；fail-closed，本次零写", sv(i, "path"), sv(i, "message")))
            .with_fix("不要手改 protection-locks/**；用 nf protection-lock list 查看 invalid，恢复/移走坏记录并确认后再试"));
    }
    Ok(valid)
}

const STALE_MS: u64 = 10_000;
struct StoreLock { p: PathBuf }
impl Drop for StoreLock {
    fn drop(&mut self) { let _ = fs::remove_dir(&self.p); }
}
/// 保护锁存储的写互斥（create/release 共用；目录原子 create_dir；10s 陈旧可回收；30s 超时）。
fn acquire_store_lock(root: &Path) -> Result<StoreLock, CoreError> {
    let dir = rjoin(root, LOCKS_DIR);
    fs::create_dir_all(&dir).map_err(|e| err("NF-PL-006", format!("创建 protection-locks 目录失败（{}）：{e}", dir.display())))?;
    let p = dir.join(".store.lock");
    let start = Instant::now();
    loop {
        match fs::create_dir(&p) {
            Ok(()) => return Ok(StoreLock { p }),
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
                if let Ok(meta) = fs::metadata(&p) {
                    if let Ok(modified) = meta.modified() {
                        if modified.elapsed().map(|d| d.as_millis() as u64 > STALE_MS).unwrap_or(false) {
                            let _ = fs::remove_dir(&p);
                            continue;
                        }
                    }
                }
                if start.elapsed() > Duration::from_secs(30) {
                    return Err(err("NF-PL-006", "保护锁存储写锁等待超时（30s）：另一个 create/release 仍在进行").with_fix("等待后重试；检查 protection-locks/.store.lock 是否残留（陈旧>10s会自动回收）"));
                }
                std::thread::sleep(Duration::from_millis(20));
            }
            Err(e) => return Err(err("NF-PL-006", format!("获取保护锁存储写锁失败（{}）：{e}", p.display()))),
        }
    }
}

fn principal_of(req: &Value, obj_key: &str, by_aliases: &[&str], name_aliases: &[&str]) -> Result<Value, CoreError> {
    let raw = if let Some(v) = req.get(obj_key) {
        v.clone()
    } else {
        let mut by = String::new();
        for k in by_aliases {
            if let Some(s) = req.get(*k).and_then(Value::as_str) {
                if !s.trim().is_empty() { by = s.trim().to_string(); break; }
            }
        }
        if by.is_empty() {
            return Err(err_at("NF-PL-008", &format!("$.{obj_key}"), format!("缺具名人类 {obj_key}（或 --by <human id>）：锁定/释放必须记录具体人")));
        }
        let mut name = by.clone();
        for k in name_aliases {
            if let Some(s) = req.get(*k).and_then(Value::as_str) {
                if !s.trim().is_empty() { name = s.trim().to_string(); break; }
            }
        }
        let mut p = json!({"id": by, "kind": "human", "name": name});
        if let Some(role) = req.get("role").and_then(Value::as_str) {
            if !role.trim().is_empty() { p["role"] = json!(role.trim()); }
        }
        p
    };
    match crate::human_confirmation::parse_principal(&raw) {
        Ok(v) => Ok(v),
        Err(e) => Err(err_at("NF-PL-008", &format!("$.{obj_key}"), format!("{obj_key} 必须是具名人类 principal {{id,kind:\"human\",name,role?}}：{}", e.message))
            .with_fix("给具名人类（如 --by human:alice --by-name Alice）；机器/模型/auto/system 等身份不能锁定或释放")),
    }
}
fn parse_confirm(req: &Value) -> Result<(), CoreError> {
    match req.get("confirm") {
        Some(v) if v.as_bool() == Some(true) => Ok(()),
        Some(v) if v.is_boolean() => Err(err_at("NF-PL-009", "$.confirm", "保护锁写操作被拒绝：缺显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写").with_exit(3)),
        _ => Err(err_at("NF-PL-009", "$.confirm", "保护锁写操作被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写").with_exit(3)),
    }
}
fn require_reason(req: &Value, keys: &[&str]) -> Result<String, CoreError> {
    let mut raw = "";
    for k in keys {
        if let Some(s) = req.get(*k).and_then(Value::as_str) { raw = s; break; }
    }
    let r = raw.trim();
    if r.is_empty() || r.chars().count() > 1000 {
        return Err(err_at("NF-PL-007", &format!("$.{}", keys[0]), "保护锁操作被拒绝：reason 必填且非空（1..1000 字符，写入锁记录作为原因）；零写").with_exit(3));
    }
    Ok(r.to_string())
}
fn opt_at(req: &Value) -> Result<String, CoreError> {
    match req.get("at") {
        None | Some(Value::Null) => Ok(now_iso()),
        Some(Value::String(s)) if !s.trim().is_empty() && s.chars().count() <= 64 => Ok(s.trim().to_string()),
        _ => Err(err_at("NF-PL-001", "$.at", "at 若给必须是 1..64 字符 string（ISO8601）")),
    }
}

fn op_receipt(action: &str, already: bool, rec: &Value, at: &str, by: &str, reason: &str) -> Result<Value, CoreError> {
    let rel = format!("{LOCKS_DIR}/{}.json", sv(rec, "id"));
    let mut op = json!({
        "schema": "nf-protection-lock-operation/1",
        "action": action,
        "ok": true,
        "already": already,
        "changed": !already,
        "confirm": true,
        "lock_id": sv(rec, "id"),
        "lock_digest": sv(rec, "lock_digest"),
        "record_path": rel,
        "record": rec,
        "at": at,
        "by": by,
        "reason": reason,
    });
    op["receipt_digest"] = json!(dg(&without_keys(&op, &["receipt_digest"])));
    self_check(OPERATION_SCHEMA, &op)?;
    Ok(op)
}

fn current_digest_for(root: &Path, target: &Value) -> Option<String> {
    let rel = target.get("path").and_then(Value::as_str)?;
    let bytes = read_target_bytes(root, rel).ok()?;
    resolve_region_digest(target, &bytes).ok().flatten()
}

fn target_desc(target: &Value) -> String {
    match sv(target, "kind") {
        "field" => format!("path={} pointer={}", sv(target, "path"), sv(target, "pointer")),
        "block" => format!("path={} lines={}-{}", sv(target, "path"), target["line_start"], target["line_end"]),
        "slot" => format!("path={} selector={}/{}", sv(target, "path"), sv(&target["selector"], "collection"), sv(&target["selector"], "id")),
        _ => format!("path={}", sv(target, "path")),
    }
}

// ====================================================================== public guard

fn finding_fix(code: &str, lock_id: &str, rec: &Value) -> String {
    let target = &rec["target"];
    let path = sv(target, "path");
    let reason = sv(rec, "reason");
    let loc = target_desc(target);
    match code {
        "NF-PL-030" => format!("受保护内容被锁定不可静默改写：先具名释放保护锁 {lock_id}（nf protection-lock release {lock_id} --by <human> --reason <原因> --confirm）后再改；或把改动落到不触碰该受保护区域的位置。锁 {lock_id}；原因：{reason}；路径：{path}（{loc}）"),
        "NF-PL-021" => format!("锁 {lock_id} 的目标无法在 before/after 上复算（JSON 不合法或字段/selector 缺失）；先 nf protection-lock release {lock_id} --by <human> --reason <原因> --confirm，或确认文件可解析/区域存在后再试。锁 {lock_id}；原因：{reason}；路径：{path}（{loc}）"),
        _ => format!("保护锁 {lock_id} 已过期：锁定后内容已在锁外改动（当前 before 摘要不等于锁定时摘要）。先核对并 nf protection-lock release {lock_id} --by <human> --reason <原因> --confirm，再对当前内容重新 create 锁；本次零写。锁 {lock_id}；原因：{reason}；路径：{path}（{loc}）"),
    }
}

fn make_finding(code: &str, rec: &Value, rec_path: &str, stale: bool, before: Option<&str>, after: Option<&str>) -> Value {
    let target = &rec["target"];
    let lock_id = sv(rec, "id");
    json!({
        "code": code,
        "lock_id": lock_id,
        "kind": sv(target, "kind"),
        "path": sv(target, "path"),
        "pointer": target.get("pointer").cloned().unwrap_or(Value::Null),
        "line_start": target.get("line_start").cloned().unwrap_or(Value::Null),
        "line_end": target.get("line_end").cloned().unwrap_or(Value::Null),
        "selector": target.get("selector").cloned().unwrap_or(Value::Null),
        "reason": sv(rec, "reason"),
        "locked_by": rec["locked_by"].clone(),
        "fix": finding_fix(code, lock_id, rec),
        "stale": stale,
        "locked_digest": sv(rec, "digest"),
        "lock_digest": sv(rec, "lock_digest"),
        "lock_path": rec_path,
        "before_digest": before.map(|s| json!(s)).unwrap_or(Value::Null),
        "after_digest": after.map(|s| json!(s)).unwrap_or(Value::Null),
    })
}

/// 公共 guard：对一组 before/after 字节变更检查全部 active 保护锁；返回 nf-protection-guard/1 报告。
/// 锁存储有坏/被改记录 → NF-PL-005 fail-closed（调用方零写）。
pub fn guard_report(root: &Path, changes: &[(String, Vec<u8>, Vec<u8>)]) -> Result<Value, CoreError> {
    let all = load_valid_or_fail(root)?;
    let active: Vec<(Value, String)> = all.into_iter().filter(|(r, _)| sv(r, "status") == "active").collect();
    let mut violations: Vec<Value> = Vec::new();
    let mut warnings: Vec<Value> = Vec::new();
    for (path, before, after) in changes {
        for (rec, rec_path) in &active {
            let target = &rec["target"];
            if sv(target, "path") != path.as_str() { continue; }
            let ld = sv(rec, "digest");
            let b = resolve_region_digest(target, before);
            let a = resolve_region_digest(target, after);
            match (b, a) {
                (Err(_), _) | (_, Err(_)) => {
                    violations.push(make_finding("NF-PL-021", rec, rec_path, false, None, None));
                }
                (Ok(bd), Ok(ad)) => {
                    if bd == ad {
                        if bd.as_deref() != Some(ld) {
                            warnings.push(make_finding("NF-PL-020", rec, rec_path, true, bd.as_deref(), ad.as_deref()));
                        }
                    } else {
                        let stale = bd.as_deref() != Some(ld);
                        let code = if stale { "NF-PL-020" } else { "NF-PL-030" };
                        violations.push(make_finding(code, rec, rec_path, stale, bd.as_deref(), ad.as_deref()));
                    }
                }
            }
        }
    }
    let blocked = !violations.is_empty();
    let mut rep = json!({
        "schema": "nf-protection-guard/1",
        "decision": if blocked { "blocked" } else { "allow" },
        "allowed": !blocked,
        "blocked": blocked,
        "changes_checked": changes.len(),
        "active_locks": active.len(),
        "violations": violations,
        "warnings": warnings,
    });
    rep["guard_digest"] = json!(dg(&without_keys(&rep, &["guard_digest"])));
    self_check(GUARD_SCHEMA, &rep)?;
    Ok(rep)
}

fn blocked_error(first: &Value) -> CoreError {
    let code = sv(first, "code");
    let lock_id = sv(first, "lock_id");
    let kind = sv(first, "kind");
    let path = sv(first, "path");
    let reason = sv(first, "reason");
    let loc = match kind {
        "field" => format!(" pointer={}", sv(first, "pointer")),
        "block" => format!(" lines={}-{}", first["line_start"], first["line_end"]),
        "slot" => format!(" selector={}/{}", sv(&first["selector"], "collection"), sv(&first["selector"], "id")),
        _ => "".to_string(),
    };
    let msg = format!("写入被保护锁阻止（阻塞；零写）：{path} 的拟改内容命中锁 {lock_id}（kind={kind}{loc}；原因：{reason}；锁定人：{name}）。先具名 release 该锁或改无关区域。", name = sv(&first["locked_by"], "id"));
    CoreError::new(code).with_message(msg).with_fix(sv(first, "fix")).at(path).with_exit(3)
}

/// 给写入 op 用的检查入口：单路径 before/after；blocked → 返回带锁 id/原因/路径/fix 的错误（调用方须在调用前未发生任何写入）。
pub fn check_change_guard(root: &Path, path: &str, before: &[u8], after: &[u8]) -> Result<Value, CoreError> {
    let rel = normalize_rel(path, "$.path")?;
    let rep = guard_report(root, &[(rel, before.to_vec(), after.to_vec())])?;
    if rep["blocked"].as_bool() == Some(true) {
        let first = rep["violations"].as_array().and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
        return Err(blocked_error(&first));
    }
    Ok(rep)
}

// ====================================================================== ops

pub fn protection_lock_create_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "target", "digest", "reason", "locked_by", "by", "by_name", "name", "role", "confirm", "at"])?;
    let root = req_root(req)?;
    parse_confirm(req)?;
    let reason = require_reason(req, &["reason"])?;
    let principal = principal_of(req, "locked_by", &["by"], &["by_name", "name"])?;
    let target = parse_target(req.get("target").unwrap_or(&Value::Null), "$.target")?;
    let digest = req.get("digest").and_then(Value::as_str).unwrap_or("").trim().to_string();
    if !hex64(&digest) {
        return Err(err_at("NF-PL-004", "$.digest", "保护锁 create 必须给出 64 位小写 hex 的 digest（锁定时受保护内容的 sha256；用 protection-lock digest 复算）").with_exit(3));
    }
    let at = opt_at(req)?;
    let _guard = acquire_store_lock(&root)?;
    let valid = load_valid_or_fail(&root)?;
    let cur = current_digest_for(&root, &target).ok_or_else(|| err_at("NF-PL-011", "$.target", format!("无法复算目标区域摘要（文件不可读、JSON 不合法、pointer/行区间/selector 不存在）：{}", target_desc(&target))))?;
    if cur != digest {
        return Err(err_at("NF-PL-004", "$.digest", format!("digest 与当前受保护内容摘要不符（请求 {digest}，当前 {cur}；{}）：锁必须钉在当下内容上（stale）；零写", target_desc(&target)))
            .with_fix("先 nf protection-lock digest 取当前摘要，或确认目标未被改动后再 create").with_exit(3));
    }
    for (rec, _) in &valid {
        if sv(rec, "status") == "active" && rec["target"] == target {
            let same = sv(rec, "digest") == digest && sv(rec, "reason") == reason && rec["locked_by"] == principal;
            if same {
                let op = op_receipt("create", true, rec, sv(rec, "locked_at"), sv(&rec["locked_by"], "id"), sv(rec, "reason"))?;
                return Ok((0, op));
            }
            return Err(err_at("NF-PL-003", "$.target", format!("目标已有 active 保护锁 {}（{}；原因：{}；锁定人：{}）：同一目标同时只允许一把 active 锁；如需不同的锁先 release 它；零写", sv(rec, "id"), target_desc(&target), sv(rec, "reason"), sv(&rec["locked_by"], "name")))
                .with_fix(format!("先 nf protection-lock release {} --by <human> --reason <原因> --confirm，或复用现有锁", sv(rec, "id"))).with_exit(3));
        }
    }
    let mut rec = json!({
        "schema": LOCK_VALUE,
        "id": "",
        "target": target,
        "digest": digest,
        "reason": reason,
        "locked_by": principal,
        "locked_at": at,
        "status": "active",
        "released_by": Value::Null,
        "released_at": Value::Null,
        "release_reason": Value::Null,
        "previous_lock_digests": [],
        "lock_digest": "",
    });
    let id = derive_lock_id(&rec);
    rec["id"] = json!(id);
    seal_record(&mut rec);
    self_check(LOCK_SCHEMA, &rec)?;
    if let Err(msg) = verify_record(&rec) { return Err(err("NF-PL-031", format!("内部保护锁自检失败：{msg}"))); }
    let path = rjoin(&root, &format!("{LOCKS_DIR}/{id}.json"));
    if path.exists() {
        return Err(err_at("NF-PL-003", "$.target", format!("生成的保护锁 id {id} 与既有已释放记录冲突：请换一个 at 或 reason 再 create；零写")).with_exit(3));
    }
    let mut bytes = serde_json::to_vec_pretty(&rec).unwrap_or_default();
    bytes.push(b'\n');
    atomic_write(&path, &bytes)?;
    let op = op_receipt("create", false, &rec, sv(&rec, "locked_at"), sv(&rec["locked_by"], "id"), sv(&rec, "reason"))?;
    Ok((0, op))
}

pub fn protection_lock_release_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "id", "reason", "release_reason", "released_by", "by", "by_name", "name", "role", "confirm", "at"])?;
    let root = req_root(req)?;
    parse_confirm(req)?;
    let id = req.get("id").and_then(Value::as_str).unwrap_or("").trim().to_string();
    if !(id.len() == 19 && id.starts_with("pl_") && id[3..].bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))) {
        return Err(err_at("NF-PL-001", "$.id", format!("保护锁 id 非法：{id:?}（应为 pl_<16 位小写 hex>）")));
    }
    let reason = require_reason(req, &["reason", "release_reason"])?;
    let principal = principal_of(req, "released_by", &["by"], &["by_name", "name"])?;
    let at = opt_at(req)?;
    let _guard = acquire_store_lock(&root)?;
    let valid = load_valid_or_fail(&root)?;
    let Some((rec, _)) = valid.iter().find(|(r, _)| sv(r, "id") == id).cloned() else {
        return Err(err_at("NF-PL-002", "$.id", format!("保护锁不存在：{id}（不会自动创建/释放不存在的锁）；零写")).with_exit(2));
    };
    if sv(&rec, "status") == "released" {
        if rec["released_by"] == principal && sv(&rec, "release_reason") == reason {
            let op = op_receipt("release", true, &rec, sv(&rec, "released_at"), sv(&rec["released_by"], "id"), sv(&rec, "release_reason"))?;
            return Ok((0, op));
        }
        return Err(err_at("NF-PL-012", "$.id", format!("保护锁 {id} 已由 {} 以原因「{}」释放（{}）；本次释放人/原因不同，拒绝覆盖历史（原释放留痕保留）；零写", sv(&rec["released_by"], "name"), sv(&rec, "release_reason"), sv(&rec, "released_at")))
            .with_fix("已释放记录不可改写；查看用 nf protection-lock show --id <id>").with_exit(3));
    }
    let mut newrec = rec.clone();
    let old_digest = sv(&rec, "lock_digest").to_string();
    let mut prev = rec.get("previous_lock_digests").and_then(Value::as_array).cloned().unwrap_or_default();
    prev.push(json!(old_digest));
    newrec["status"] = json!("released");
    newrec["released_by"] = principal.clone();
    newrec["released_at"] = json!(at);
    newrec["release_reason"] = json!(reason);
    newrec["previous_lock_digests"] = Value::Array(prev);
    seal_record(&mut newrec);
    self_check(LOCK_SCHEMA, &newrec)?;
    if let Err(msg) = verify_record(&newrec) { return Err(err("NF-PL-031", format!("内部保护锁释放自检失败：{msg}"))); }
    let mut bytes = serde_json::to_vec_pretty(&newrec).unwrap_or_default();
    bytes.push(b'\n');
    atomic_write(&rjoin(&root, &format!("{LOCKS_DIR}/{id}.json")), &bytes)?;
    let op = op_receipt("release", false, &newrec, sv(&newrec, "released_at"), sv(&newrec["released_by"], "id"), sv(&newrec, "release_reason"))?;
    Ok((0, op))
}

pub fn protection_lock_show_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "id"])?;
    let root = req_root(req)?;
    let id = req.get("id").and_then(Value::as_str).unwrap_or("").trim().to_string();
    if !(id.len() == 19 && id.starts_with("pl_") && id[3..].bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))) {
        return Err(err_at("NF-PL-001", "$.id", format!("保护锁 id 非法：{id:?}（应为 pl_<16 位小写 hex>）")));
    }
    let rel = format!("{LOCKS_DIR}/{id}.json");
    let p = rjoin(&root, &rel);
    if !p.is_file() {
        return Err(err_at("NF-PL-002", "$.id", format!("保护锁不存在：{id}")).with_exit(2));
    }
    let text = fs::read_to_string(&p).map_err(|e| err_at("NF-PL-005", &rel, format!("读取保护锁失败（{rel}）：{e}")).with_exit(3))?;
    let rec: Value = serde_json::from_str(&text).map_err(|e| err_at("NF-PL-005", &rel, format!("保护锁记录不是合法 JSON（{rel}）：{e}")).with_exit(3))?;
    if let Err(msg) = verify_record(&rec) {
        return Err(err_at("NF-PL-005", &rel, format!("保护锁 {id} 被改/损坏：{msg}")).with_fix("不要手改 protection-locks/**；用 list 查看 invalid 并恢复正确记录").with_exit(3));
    }
    if sv(&rec, "id") != id {
        return Err(err_at("NF-PL-005", &rel, format!("保护锁文件名与 id 不符（文件 {id}，记录 {}）", sv(&rec, "id"))).with_exit(3));
    }
    let cur = current_digest_for(&root, &rec["target"]);
    let stale = cur.as_deref() != Some(sv(&rec, "digest"));
    let mut show = json!({
        "schema": "nf-protection-lock-show/1",
        "lock": rec,
        "stale": stale,
        "current_digest": cur.map(|c| json!(c)).unwrap_or(Value::Null),
        "record_path": rel,
    });
    show["show_digest"] = json!(dg(&without_keys(&show, &["show_digest"])));
    self_check(SHOW_SCHEMA, &show)?;
    Ok((0, show))
}

pub fn protection_lock_list_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "status", "kind", "path"])?;
    let root = req_root(req)?;
    let status = match req.get("status") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if s == "active" || s == "released" => Some(s.clone()),
        _ => return Err(err_at("NF-PL-001", "$.status", "status 只接受 active|released")),
    };
    let kind = match req.get("kind") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if KINDS.contains(&s.as_str()) => Some(s.clone()),
        _ => return Err(err_at("NF-PL-001", "$.kind", "kind 只接受 path|field|block|slot")),
    };
    let path_filter = match req.get("path") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) => Some(normalize_rel(s, "$.path")?),
        _ => return Err(err_at("NF-PL-001", "$.path", "path 必须是 root 相对路径 string")),
    };
    let (valid, invalid) = load_all(&root);
    let total = valid.len();
    let mut locks: Vec<Value> = Vec::new();
    let mut cache: std::collections::BTreeMap<String, Option<String>> = std::collections::BTreeMap::new();
    for (rec, rel) in &valid {
        let target = &rec["target"];
        if let Some(st) = &status { if sv(rec, "status") != st.as_str() { continue; } }
        if let Some(kd) = &kind { if sv(target, "kind") != kd.as_str() { continue; } }
        if let Some(pf) = &path_filter { if sv(target, "path") != pf.as_str() { continue; } }
        let tp = canonical_string_allow_float(target);
        let cur = cache.entry(tp).or_insert_with(|| current_digest_for(&root, target)).clone();
        let stale = cur.as_deref() != Some(sv(rec, "digest"));
        locks.push(json!({
            "id": sv(rec, "id"),
            "target": target,
            "digest": sv(rec, "digest"),
            "reason": sv(rec, "reason"),
            "locked_by": rec["locked_by"],
            "locked_at": sv(rec, "locked_at"),
            "status": sv(rec, "status"),
            "released_by": rec["released_by"],
            "released_at": rec["released_at"],
            "release_reason": rec["release_reason"],
            "previous_lock_digests": rec["previous_lock_digests"],
            "lock_digest": sv(rec, "lock_digest"),
            "stale": stale,
            "current_digest": cur.map(|c| json!(c)).unwrap_or(Value::Null),
            "record_path": rel,
        }));
    }
    locks.sort_by(|a, b| (sv(a, "locked_at"), sv(a, "id")).cmp(&(sv(b, "locked_at"), sv(b, "id"))));
    let active_count = locks.iter().filter(|l| sv(l, "status") == "active").count();
    let released_count = locks.iter().filter(|l| sv(l, "status") == "released").count();
    let invalid_count = invalid.len();
    let count = locks.len();
    let mut report = json!({
        "schema": "nf-protection-lock-list/1",
        "total": total,
        "count": count,
        "active_count": active_count,
        "released_count": released_count,
        "invalid_count": invalid_count,
        "filters": {"status": status, "kind": kind, "path": path_filter},
        "locks": locks,
        "invalid": invalid,
    });
    report["list_digest"] = json!(dg(&without_keys(&report, &["list_digest"])));
    self_check(LIST_SCHEMA, &report)?;
    Ok((0, report))
}

pub fn protection_lock_digest_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "target"])?;
    let root = req_root(req)?;
    let target = parse_target(req.get("target").unwrap_or(&Value::Null), "$.target")?;
    let rel = sv(&target, "path").to_string();
    let bytes = read_target_bytes(&root, &rel)?;
    let digest = resolve_region_digest(&target, &bytes).map_err(|e| err_at("NF-PL-011", "$.target", format!("无法复算目标区域摘要（{}）：{e}", target_desc(&target))))?
        .ok_or_else(|| err_at("NF-PL-011", "$.target", format!("目标区域不存在（{}）", target_desc(&target))))?;
    let mut out = json!({"schema": "nf-protection-lock-digest/1", "target": target.clone(), "digest": digest});
    out["digest_digest"] = json!(dg(&out));
    self_check(DIGEST_SCHEMA, &out)?;
    Ok((0, out))
}

pub fn protection_lock_check_change_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "changes", "path", "before", "after"])?;
    let root = req_root(req)?;
    let mut changes: Vec<(String, Vec<u8>, Vec<u8>)> = Vec::new();
    if let Some(arr) = req.get("changes") {
        if req.get("path").is_some() || req.get("before").is_some() || req.get("after").is_some() {
            return Err(err_at("NF-PL-001", "$.changes", "changes 与顶层 path/before/after 二选一，不得同时给"));
        }
        let Some(items) = arr.as_array() else { return Err(err_at("NF-PL-001", "$.changes", "changes 必须是数组 [{path,before,after}]")); };
        if items.is_empty() { return Err(err_at("NF-PL-001", "$.changes", "changes 至少 1 项")); }
        for (i, it) in items.iter().enumerate() {
            let ctx = format!("$.changes[{i}]");
            let Some(o) = it.as_object() else { return Err(err_at("NF-PL-001", &ctx, "change 必须是 {path,before,after} object")); };
            for k in o.keys() { if !["path", "before", "after"].contains(&k.as_str()) { return Err(err_at("NF-PL-001", &format!("{ctx}.{k}"), format!("change 未知字段 {k}"))); } }
            let path = match o.get("path").and_then(Value::as_str) { Some(p) => normalize_rel(p, &format!("{ctx}.path"))?, None => return Err(err_at("NF-PL-001", &format!("{ctx}.path"), "缺 path")) };
            let before = match o.get("before").and_then(Value::as_str) { Some(s) => s.as_bytes().to_vec(), None => return Err(err_at("NF-PL-001", &format!("{ctx}.before"), "缺 before（UTF-8 string，变更前字节）")) };
            let after = match o.get("after").and_then(Value::as_str) { Some(s) => s.as_bytes().to_vec(), None => return Err(err_at("NF-PL-001", &format!("{ctx}.after"), "缺 after（UTF-8 string，变更后字节）")) };
            changes.push((path, before, after));
        }
    } else {
        let path = match req.get("path").and_then(Value::as_str) { Some(p) => normalize_rel(p, "$.path")?, None => return Err(err_at("NF-PL-001", "$.path", "缺 path（或给 changes 数组）")) };
        let before = match req.get("before").and_then(Value::as_str) { Some(s) => s.as_bytes().to_vec(), None => return Err(err_at("NF-PL-001", "$.before", "缺 before（UTF-8 string）")) };
        let after = match req.get("after").and_then(Value::as_str) { Some(s) => s.as_bytes().to_vec(), None => return Err(err_at("NF-PL-001", "$.after", "缺 after（UTF-8 string）")) };
        changes.push((path, before, after));
    }
    let rep = guard_report(&root, &changes)?;
    Ok((0, rep))
}
