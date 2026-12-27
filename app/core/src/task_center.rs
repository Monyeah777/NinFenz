//! V6-58 统一任务中心（nf-task-center/1）：持久化任务台账 + 受控长任务 runner。
//!
//! - 存储：<root>/task-center/tasks/<id>.json（记录，task_digest=sha256(canonical(record 去掉 task_digest))）；
//!   <root>/task-center/events/<id>/<seq>.json（每事件一个不可变文件，event_digest/prev_digest 链）；
//!   <root>/task-center/artifacts/<id>/<file>（产物，root 相对 path + sha256）；
//!   <root>/task-center/control/<id>.cancel（取消标记）、<id>.state.lock、<id>.run.lock（并发控制）。
//! - 写 op（fs_write + edit + consent，另需 confirm=true + 非空 reason，缺→NF-TC-004/005）：
//!   task-center-submit / run / cancel / retry。只读：show / list / logs / verify。
//! - 五 kind 是受控本地小任务（无网络/无模型/无外部进程）：
//!   import=JSON 数组/items 规范化计数；assemble=sections→markdown；export=UTF-8 文本→导出 JSON；
//!   ccos=JSON 任务载荷（本地受控载荷，不是 V6-53 离线 zip）；ai=确定性抽取草稿（不调用模型）。
//! - run 每步前后在状态锁内重读记录并检查 cancel 标记；取消立即写 cancelled，runner 之后不再写任何产物/不再推进。
//! - run lock 防两个 runner 同时跑同一任务；进程崩溃遗留的 run lock 由 --resume 显式接管；已 done 步骤跳过，
//!   已记录产物若 path 存在且 sha256 匹配则跳过重写；终态 succeeded/failed/cancelled 稳定。
//! - cancel 对 succeeded/failed 返回 refused=true 且不改记录；retry 仅对 failed 生成新 attempt（新 id，retry_of=父，
//!   attempt=父+1，旧失败记录/日志原样保留）；同 retry_key 幂等返回已有 attempt。
//! - 防篡改：记录被改/坏 JSON/摘要不符 → show/run/cancel/retry 等 fail-closed（NF-TC-003）；list 把坏记录放入 invalid
//!   不静默跳过；verify 复核摘要/schema/产物 sha256/事件链，ok=false 仍返回 report。
use crate::canonical::{canonical_bytes, canonical_string_allow_float, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Component, Path, PathBuf};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub const TASK_SCHEMA: &str = "nf-task-center";
pub const OPERATION_SCHEMA: &str = "nf-task-center-operation";
pub const LIST_SCHEMA: &str = "nf-task-center-list";
pub const LOG_SCHEMA: &str = "nf-task-center-log";
pub const VERIFY_SCHEMA: &str = "nf-task-center-verify";
pub const EVENT_SCHEMA: &str = "nf-task-center-event/1";

const TASKS_DIR: &str = "task-center/tasks";
const EVENTS_DIR: &str = "task-center/events";
const CONTROL_DIR: &str = "task-center/control";
const ARTIFACTS_REL: &str = "task-center/artifacts";
const MAX_INPUT_BYTES: usize = 8 * 1024 * 1024;
const MAX_LOGS: usize = 1000;
const MAX_PACE_MS: u64 = 60_000;
const ZERO64: &str = "0000000000000000000000000000000000000000000000000000000000000000";
const KINDS: [&str; 5] = ["import", "assemble", "export", "ccos", "ai"];

#[derive(Debug, Clone)]
struct JobErr {
    code: String,
    message: String,
    fix: String,
}

impl JobErr {
    fn input_missing(message: impl Into<String>) -> Self {
        JobErr { code: "NF-TC-101".into(), message: message.into(),
            fix: "检查 --input 路径（相对 --root 或绝对路径）或改用 --content；补好输入后 nf task-center retry 生成新 attempt".into() }
    }
    fn contract(message: impl Into<String>) -> Self {
        JobErr { code: "NF-TC-102".into(), message: message.into(),
            fix: "按 kind 契约给输入：import=JSON 数组或 {items:[object]}；assemble={title?,sections:[{heading,body}]} 或 section 数组；export/ai=UTF-8 文本；ccos=JSON object".into() }
    }
    fn internal(message: impl Into<String>) -> Self {
        JobErr { code: "NF-TC-104".into(), message: message.into(),
            fix: "用 nf task-center verify 复核任务与产物；必要时 retry 生成新 attempt".into() }
    }
}

enum Computed {
    Text { detail: String },
    Artifact { filename: String, kind: String, label: String, bytes: Vec<u8>, detail: String },
    Finalize,
}

struct Built {
    filename: &'static str,
    kind: &'static str,
    label: &'static str,
    bytes: Vec<u8>,
    detail: String,
}

struct FileLock {
    path: PathBuf,
}

impl Drop for FileLock {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.path);
    }
}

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

fn now_iso() -> String {
    crate::runtime_variables::now_iso()
}

fn ipath(p: &str) -> String {
    if p.is_empty() { "$".to_string() } else { p.to_string() }
}

fn issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "path": ipath(path), "message": message.into(), "fix": fix.into()})
}

fn valid_task_id(s: &str) -> bool {
    s.len() == 19 && s.starts_with("tc_")
        && s[3..].bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

fn self_check(schema: &str, value: &Value) -> Result<(), CoreError> {
    let issues = validate(schema, value);
    if let Some(i) = issues.first() {
        return Err(err("NF-TC-104", format!("内部 schema 自检失败（{schema}）：{} @ {}", i.message, ipath(&i.path))));
    }
    Ok(())
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    let raw = req.get("root").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-TC-001", "$.root", "缺必填字段 root（NF Studio 数据根）"))?;
    Ok(PathBuf::from(raw))
}

fn opt_str(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.clone())),
        Some(_) => Err(err_at("NF-TC-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn opt_u64(req: &Value, key: &str) -> Result<Option<u64>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::Number(n)) if n.is_u64() => Ok(n.as_u64()),
        _ => Err(err_at("NF-TC-001", &format!("$.{key}"), format!("{key} 必须是非负整数"))),
    }
}

fn reject_unknown(req: &Value, allowed: &[&str]) -> Result<(), CoreError> {
    if let Some(o) = req.as_object() {
        for k in o.keys() {
            if !allowed.contains(&k.as_str()) {
                return Err(err_at("NF-TC-001", &format!("$.{k}"), format!("不接受字段 {k}（只允许 {}）", allowed.join("/")))
                    .with_fix(format!("只传 {} 中的字段", allowed.join("/"))));
            }
        }
    }
    Ok(())
}

fn opt_at(req: &Value) -> Result<String, CoreError> {
    match opt_str(req, "at")? {
        Some(s) => {
            let t = s.trim().to_string();
            if t.is_empty() || t.len() > 64 { Err(err_at("NF-TC-001", "$.at", "at 必须是非空时间字符串（≤64）")) } else { Ok(t) }
        }
        None => Ok(now_iso()),
    }
}

fn write_gate(req: &Value, op: &str) -> Result<(String, String, String), CoreError> {
    let confirm = req.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm {
        return Err(err_at("NF-TC-004", "$.confirm", format!("{op} 被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写"))
            .with_fix("显式同意写入后加 --confirm（MCP 另需 consent=true + edit grant）并给 --reason；缺 confirm 一律零写"));
    }
    let reason = req.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-TC-005", "$.reason", format!("{op} 被拒绝：--reason 为空（写盘需显式原因）；零写"))
            .with_fix("给非空 --reason 说明为什么提交/运行/取消/重试"));
    }
    if reason.len() > 2000 {
        return Err(err_at("NF-TC-001", "$.reason", "reason 过长（≤2000）"));
    }
    let by = req.get("by").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).unwrap_or("local").to_string();
    let at = opt_at(req)?;
    Ok((by, at, reason))
}

fn req_task_id(req: &Value) -> Result<String, CoreError> {
    let raw = req.get("id").and_then(Value::as_str).or_else(|| req.get("task_id").and_then(Value::as_str))
        .map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-TC-001", "$.id", "缺必填字段 id（tc_<16hex>）"))?;
    if !valid_task_id(raw) {
        return Err(err_at("NF-TC-001", "$.id", format!("任务 id 非法：{raw}（应为 tc_<16hex>）")));
    }
    Ok(raw.to_string())
}

fn kind_enum(v: &str) -> bool {
    KINDS.contains(&v)
}

fn submitted_via_enum(v: &str) -> bool {
    matches!(v, "cli" | "mcp" | "studio")
}

fn status_enum(v: &str) -> bool {
    matches!(v, "queued" | "running" | "succeeded" | "failed" | "cancelled")
}

fn input_arg_ok(s: &str) -> bool {
    if s.trim().is_empty() || s.len() > 1024 || s.contains('\0') {
        return false;
    }
    let p = Path::new(s);
    !p.components().any(|c| matches!(c, Component::ParentDir))
}

fn atomic_write(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err("NF-TC-006", format!("创建目录失败（{}）：{e}", dir.display())));
    }
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-tc-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-TC-006", format!("写临时文件失败（{}）：{e}", tmp.display())));
    }
    match fs::rename(&tmp, path) {
        Ok(_) => Ok(()),
        Err(e) => {
            let _ = fs::remove_file(&tmp);
            Err(err("NF-TC-006", format!("落盘失败（{}）：{e}", path.display())))
        }
    }
}

fn acquire_state_lock(root: &Path, id: &str) -> Result<FileLock, CoreError> {
    let dir = root.join(CONTROL_DIR);
    fs::create_dir_all(&dir).map_err(|e| err("NF-TC-006", format!("创建 control 目录失败：{e}")))?;
    let path = dir.join(format!("{id}.state.lock"));
    let start = Instant::now();
    loop {
        match OpenOptions::new().write(true).create_new(true).open(&path) {
            Ok(mut f) => {
                let _ = write!(f, "{}", std::process::id());
                return Ok(FileLock { path });
            }
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
                if let Ok(md) = fs::metadata(&path) {
                    if let Ok(m) = md.modified() {
                        if m.elapsed().map(|d| d > Duration::from_secs(20)).unwrap_or(false) {
                            let _ = fs::remove_file(&path);
                            continue;
                        }
                    }
                }
                if start.elapsed() > Duration::from_secs(10) {
                    return Err(err("NF-TC-007", format!("任务 {id} 状态锁等待超时（10s）")).with_fix("检查是否有卡住的 nf task-center 进程或陈旧 task-center/control/*.state.lock"));
                }
                thread::sleep(Duration::from_millis(5));
            }
            Err(e) => return Err(err("NF-TC-006", format!("获取任务状态锁失败：{e}"))),
        }
    }
}

fn process_alive(pid: u32) -> bool {
    #[cfg(windows)]
    {
        use std::ffi::c_void;
        #[link(name = "kernel32")]
        extern "system" {
            fn OpenProcess(desired_access: u32, inherit_handle: i32, process_id: u32) -> *mut c_void;
            fn GetExitCodeProcess(process: *mut c_void, exit_code: *mut u32) -> i32;
            fn CloseHandle(handle: *mut c_void) -> i32;
        }
        const PROCESS_QUERY_LIMITED_INFORMATION: u32 = 0x1000;
        const STILL_ACTIVE: u32 = 259;
        unsafe {
            let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
            if handle.is_null() { return false; }
            let mut code: u32 = 0;
            let ok = GetExitCodeProcess(handle, &mut code);
            CloseHandle(handle);
            ok != 0 && code == STILL_ACTIVE
        }
    }
    #[cfg(unix)]
    {
        std::process::Command::new("kill")
            .args(["-0", &pid.to_string()])
            .status()
            .map(|s| s.success())
            .unwrap_or(true)
    }
    #[cfg(not(any(windows, unix)))]
    {
        let _ = pid;
        true
    }
}

fn acquire_run_lock(root: &Path, id: &str, resume: bool) -> Result<FileLock, CoreError> {
    let dir = root.join(CONTROL_DIR);
    fs::create_dir_all(&dir).map_err(|e| err("NF-TC-006", format!("创建 control 目录失败：{e}")))?;
    let path = dir.join(format!("{id}.run.lock"));
    if path.exists() {
        if resume {
            // --resume may only take over a crashed runner's lock: a still-live owner
            // keeps its lock (otherwise two runners could execute the same task).
            let owner = fs::read_to_string(&path).ok().and_then(|s| s.trim().parse::<u32>().ok());
            if owner.map(process_alive).unwrap_or(true) {
                let pid_text = owner.map(|p| p.to_string()).unwrap_or_else(|| "?".to_string());
                return Err(err("NF-TC-007", format!("任务 {id} 的 runner 仍在运行（pid {pid_text}）；--resume 只能接管已退出的 runner"))
                    .with_fix("等当前 nf task-center run 结束；只有确认进程已退出（崩溃遗留锁）才用 --resume 接管"));
            }
            fs::remove_file(&path).map_err(|e| err("NF-TC-006", format!("清理陈旧 run lock 失败：{e}")))?;
        } else {
            return Err(err("NF-TC-007", format!("任务 {id} 已有 runner 持有 run lock；拒绝并发执行"))
                .with_fix("等当前 nf task-center run 结束；若上次进程已崩溃，用 nf task-center run --id <id> --resume --confirm --reason <R> 接管"));
        }
    }
    match OpenOptions::new().write(true).create_new(true).open(&path) {
        Ok(mut f) => {
            let _ = write!(f, "{}", std::process::id());
            Ok(FileLock { path })
        }
        Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => Err(err("NF-TC-007", format!("任务 {id} 已有 runner 持有 run lock；拒绝并发执行"))
            .with_fix("等当前 run 结束，或进程崩溃后用 --resume 接管")),
        Err(e) => Err(err("NF-TC-006", format!("获取 run lock 失败：{e}"))),
    }
}

fn marker_path(root: &Path, id: &str) -> PathBuf {
    root.join(CONTROL_DIR).join(format!("{id}.cancel"))
}

fn marker_exists(root: &Path, id: &str) -> bool {
    marker_path(root, id).exists()
}

fn task_path(root: &Path, id: &str) -> PathBuf {
    root.join(TASKS_DIR).join(format!("{id}.json"))
}

fn scan_task_files(root: &Path) -> Result<Vec<PathBuf>, CoreError> {
    let dir = root.join(TASKS_DIR);
    let rd = match fs::read_dir(&dir) {
        Ok(r) => r,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(vec![]),
        Err(e) => return Err(err("NF-TC-006", format!("读取 task-center/tasks 失败：{e}"))),
    };
    let mut out: Vec<PathBuf> = rd.filter_map(|e| e.ok()).map(|e| e.path())
        .filter(|p| p.is_file() && p.extension().map(|x| x == "json").unwrap_or(false)).collect();
    out.sort();
    Ok(out)
}

fn recompute_task_digest(rec: &Value) -> String {
    let mut m = rec.as_object().cloned().unwrap_or_default();
    m.remove("task_digest");
    dg(&Value::Object(m))
}

fn seal(rec: &mut Value) -> String {
    let d = recompute_task_digest(rec);
    if let Some(o) = rec.as_object_mut() {
        o.insert("task_digest".into(), json!(d));
    }
    d
}

fn read_task_bytes(root: &Path, id: &str) -> Result<Vec<u8>, CoreError> {
    if !valid_task_id(id) {
        return Err(err_at("NF-TC-001", "$.id", format!("任务 id 非法：{id}（应为 tc_<16hex>）")));
    }
    let p = task_path(root, id);
    match fs::read(&p) {
        Ok(b) => Ok(b),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            Err(err("NF-TC-002", format!("任务不存在：{id}（{} 未找到）", p.display()))
                .with_fix("用 nf task-center list --root D 查看任务 id；确认 --root 与提交时一致"))
        }
        Err(e) => Err(err("NF-TC-006", format!("读取任务记录失败（{}）：{e}", p.display()))),
    }
}

fn parse_checked_task(id: &str, bytes: &[u8]) -> Result<Value, CoreError> {
    let v: Value = serde_json::from_slice(bytes).map_err(|e| {
        err_at("NF-TC-003", "$", format!("任务记录不是合法 JSON（{id}）：{e}"))
            .with_fix("不要手改 task-center/tasks/**；重新 submit/retry 生成新任务")
    })?;
    if !v.is_object() {
        return Err(err("NF-TC-003", format!("任务记录顶层必须是 object（{id}）")).with_fix("不要手改 task-center/tasks/**"));
    }
    if let Some(i) = validate(TASK_SCHEMA, &v).first() {
        return Err(err_at("NF-TC-003", &i.path, format!("任务记录 schema 非法（{id}）：{}", i.message))
            .with_fix("不要手改 task-center/tasks/**；被改/损坏记录 fail-closed"));
    }
    let actual = recompute_task_digest(&v);
    if sv(&v, "task_digest") != actual {
        return Err(err_at("NF-TC-003", "$.task_digest", format!("任务记录被改：task_digest 不符（记录 {}，重算 {actual}）", sv(&v, "task_digest")))
            .with_fix("不要手改 task-center/tasks/**；从 events 追查或重新 submit/retry"));
    }
    if sv(&v, "id") != id {
        return Err(err_at("NF-TC-003", "$.id", format!("任务记录 id（{}）与文件名（{id}）不符", sv(&v, "id")))
            .with_fix("不要重命名 task-center/tasks/**"));
    }
    Ok(v)
}

fn load_task(root: &Path, id: &str) -> Result<Value, CoreError> {
    let bytes = read_task_bytes(root, id)?;
    parse_checked_task(id, &bytes)
}

fn append_event(root: &Path, id: &str, at: &str, ev_type: &str, data: Value) -> Result<(), CoreError> {
    let dir = root.join(EVENTS_DIR).join(id);
    fs::create_dir_all(&dir).map_err(|e| err("NF-TC-006", format!("创建 events 目录失败：{e}")))?;
    let mut max: u64 = 0;
    if let Ok(rd) = fs::read_dir(&dir) {
        for ent in rd.flatten() {
            if let Some(name) = ent.file_name().to_str() {
                if let Some(stem) = name.strip_suffix(".json") {
                    if let Ok(n) = stem.parse::<u64>() {
                        if n > max { max = n; }
                    }
                }
            }
        }
    }
    let prev = if max == 0 {
        ZERO64.to_string()
    } else {
        let pp = dir.join(format!("{max:06}.json"));
        let pb = fs::read(&pp).map_err(|e| err("NF-TC-006", format!("读取前一事件失败：{e}")))?;
        let pv: Value = serde_json::from_slice(&pb).map_err(|e| err("NF-TC-006", format!("前一事件不是合法 JSON：{e}")))?;
        sv(&pv, "event_digest").to_string()
    };
    let seq = max + 1;
    let mut m = Map::new();
    m.insert("schema".into(), json!(EVENT_SCHEMA));
    m.insert("task_id".into(), json!(id));
    m.insert("seq".into(), json!(seq));
    m.insert("at".into(), json!(at));
    m.insert("type".into(), json!(ev_type));
    m.insert("data".into(), data);
    m.insert("prev_digest".into(), json!(prev));
    let d = dg(&Value::Object(m.clone()));
    m.insert("event_digest".into(), json!(d));
    let bytes = canonical_bytes(&Value::Object(m)).map_err(|e| err("NF-TC-006", format!("事件 canonical 失败：{}", e.message)))?;
    atomic_write(&dir.join(format!("{seq:06}.json")), &bytes)
}

fn persist(root: &Path, rec: &mut Value, ev_type: &str, ev_data: Value) -> Result<(), CoreError> {
    let id = sv(rec, "id").to_string();
    let at = sv(rec, "updated_at").to_string();
    seal(rec);
    let bytes = canonical_bytes(rec).map_err(|e| err("NF-TC-006", format!("记录 canonical 失败：{}", e.message)))?;
    atomic_write(&task_path(root, &id), &bytes)?;
    append_event(root, &id, &at, ev_type, ev_data)
}

fn touch(rec: &mut Value, at: &str) {
    if let Some(o) = rec.as_object_mut() {
        o.insert("updated_at".into(), json!(at));
    }
}

fn push_log(rec: &mut Value, at: &str, level: &str, message: impl Into<String>, step: Option<u64>) {
    let Some(arr) = rec.get_mut("logs").and_then(Value::as_array_mut) else { return; };
    let seq = arr.last().and_then(|l| l.get("seq").and_then(Value::as_u64)).map(|s| s + 1).unwrap_or(0);
    let mut m = Map::new();
    m.insert("seq".into(), json!(seq));
    m.insert("at".into(), json!(at));
    m.insert("level".into(), json!(level));
    m.insert("message".into(), json!(message.into()));
    if let Some(st) = step { m.insert("step".into(), json!(st)); }
    arr.push(Value::Object(m));
    while arr.len() > MAX_LOGS { arr.remove(0); }
}

fn progress_set(rec: &mut Value, current: u64, total: u64, message: String) {
    let percent = if total == 0 { 0 } else { (current * 100 / total).min(100) };
    if let Some(p) = rec.get_mut("progress").and_then(Value::as_object_mut) {
        p.insert("current".into(), json!(current));
        p.insert("total".into(), json!(total.max(1)));
        p.insert("percent".into(), json!(percent));
        p.insert("message".into(), json!(message));
    }
}

fn done_count(rec: &Value) -> u64 {
    rec.get("steps").and_then(Value::as_array).map(|a| a.iter().filter(|s| sv(s, "status") == "done").count() as u64).unwrap_or(0)
}

fn step_total(rec: &Value) -> u64 {
    rec.get("steps").and_then(Value::as_array).map(|a| a.len() as u64).unwrap_or(0)
}

fn operation(action: &str, ok: bool, changed: bool, already: bool, cancelled: bool, refused: bool, reason: Option<String>, task: &Value) -> Value {
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-task-center-operation/1"));
    m.insert("action".into(), json!(action));
    m.insert("ok".into(), json!(ok));
    m.insert("changed".into(), json!(changed));
    m.insert("already".into(), json!(already));
    m.insert("cancelled".into(), json!(cancelled));
    m.insert("refused".into(), json!(refused));
    m.insert("reason".into(), match reason { Some(s) => json!(s), None => Value::Null });
    m.insert("task".into(), task.clone());
    let d = dg(&Value::Object(m.clone()));
    m.insert("receipt_digest".into(), json!(d));
    Value::Object(m)
}

fn new_steps(kind: &str) -> Value {
    let kind_step = match kind {
        "import" => "normalize",
        "assemble" => "compose",
        "export" => "render-export",
        "ccos" => "build-ccos-payload",
        _ => "local-extract",
    };
    let names = ["read-input", kind_step, "write-artifact", "finalize"];
    Value::Array(names.iter().enumerate().map(|(i, n)| json!({"index": i, "name": n, "status": "pending"})).collect())
}

fn new_task_id(root: &Path, seed: &str, at: &str) -> Result<String, CoreError> {
    for _ in 0..64 {
        let n = rand::random::<u64>();
        let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
        let id = format!("tc_{}", &sha256_hex(format!("{seed}|{at}|{n}|{nanos}").as_bytes())[..16]);
        if !task_path(root, &id).exists() {
            return Ok(id);
        }
    }
    Err(err("NF-TC-006", "无法生成唯一任务 id（尝试 64 次）"))
}

// ------------------------------------------------------------------ submit

pub fn task_center_submit_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-TC-001", "task-center-submit 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "kind", "title", "input", "content", "pace_ms", "idempotency_key", "submitted_via", "confirm", "reason", "by", "at"])?;
    let root = req_root(req)?;
    let (_by, at, _reason) = write_gate(req, "task-center-submit")?;
    let kind = opt_str(req, "kind")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-TC-001", "$.kind", "缺必填字段 kind（import|assemble|export|ccos|ai）"))?;
    if !kind_enum(&kind) {
        return Err(err_at("NF-TC-001", "$.kind", format!("未知 kind：{kind}（允许 import/assemble/export/ccos/ai）"))
            .with_fix("kind ∈ import|assemble|export|ccos|ai"));
    }
    let via = opt_str(req, "submitted_via")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).unwrap_or_else(|| "cli".to_string());
    if !submitted_via_enum(&via) {
        return Err(err_at("NF-TC-001", "$.submitted_via", format!("submitted_via 非法：{via}（允许 cli|mcp|studio）")));
    }
    let title = opt_str(req, "title")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).unwrap_or_else(|| format!("{kind} task"));
    if title.len() > 200 {
        return Err(err_at("NF-TC-001", "$.title", "title 过长（≤200）"));
    }
    let input = opt_str(req, "input")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    let content = opt_str(req, "content")?;
    if input.is_some() == content.is_some() {
        return Err(err_at("NF-TC-001", "$.input", "input 与 content 必须且只能给一个（文件路径或内联内容）")
            .with_fix("给 --input FILE（相对 root 或绝对）或 --content TEXT 二选一"));
    }
    if let Some(inp) = &input {
        if !input_arg_ok(inp) {
            return Err(err_at("NF-TC-001", "$.input", format!("input 路径非法：{inp}（不可为空/含 .. /过长）"))
                .with_fix("给 root 内相对路径（不含 ..）或绝对文件路径"));
        }
    }
    if let Some(c) = &content {
        if c.len() > MAX_INPUT_BYTES {
            return Err(err_at("NF-TC-001", "$.content", format!("content 过大（{} 字节 > {}）", c.len(), MAX_INPUT_BYTES)));
        }
    }
    let pace_ms = opt_u64(req, "pace_ms")?.unwrap_or(0);
    if pace_ms > MAX_PACE_MS {
        return Err(err_at("NF-TC-001", "$.pace_ms", format!("pace_ms 过大（≤{MAX_PACE_MS}）")));
    }
    let idem = opt_str(req, "idempotency_key")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    if let Some(k) = &idem {
        if k.len() > 128 {
            return Err(err_at("NF-TC-001", "$.idempotency_key", "idempotency_key 过长（≤128）"));
        }
    }
    let mut rm = Map::new();
    rm.insert("kind".into(), json!(kind));
    rm.insert("title".into(), json!(title));
    if let Some(i) = &input { rm.insert("input".into(), json!(i)); }
    if let Some(c) = &content { rm.insert("content".into(), json!(c)); }
    rm.insert("pace_ms".into(), json!(pace_ms));
    if let Some(k) = &idem { rm.insert("idempotency_key".into(), json!(k)); }
    let request = Value::Object(rm);
    let request_digest = dg(&request);
    if let Some(key) = &idem {
        for p in scan_task_files(&root)? {
            let Ok(bytes) = fs::read(&p) else { continue; };
            let Ok(v) = serde_json::from_slice::<Value>(&bytes) else { continue; };
            if v.get("retry_of").map(|x| !x.is_null()).unwrap_or(false) { continue; }
            let rk = v.get("request").and_then(|r| r.get("idempotency_key")).and_then(Value::as_str);
            if rk == Some(key.as_str()) {
                if sv(&v, "request_digest") != request_digest {
                    return Err(err_at("NF-TC-010", "$.idempotency_key", format!("幂等键 {key} 已用于不同请求；拒绝复用"))
                        .with_fix("同一 idempotency_key 必须请求完全一致，或换新 key"));
                }
                let existing = load_task(&root, sv(&v, "id"))?;
                return Ok((0, operation("submit", true, false, true, false, false, Some("idempotent_replay".into()), &existing)));
            }
        }
    }
    let id = new_task_id(&root, &format!("submit|{kind}|{title}|{request_digest}"), &at)?;
    let mut rec = json!({
        "schema": "nf-task-center/1",
        "id": id,
        "kind": kind,
        "title": title,
        "submitted_via": via,
        "status": "queued",
        "progress": {"current": 0, "total": 4, "percent": 0, "message": "已排队，等待 run"},
        "steps": new_steps(&kind),
        "logs": [],
        "error": Value::Null,
        "attempt": 1,
        "retry_of": Value::Null,
        "retry_key": Value::Null,
        "artifacts": [],
        "request": request,
        "request_digest": request_digest,
        "cancel_requested": false,
        "created_at": at,
        "updated_at": at,
        "task_digest": ZERO64
    });
    push_log(&mut rec, &at, "info", format!("task submitted via {via}: kind={kind} title={title}"), None);
    let submitted_ev = json!({"kind": sv(&rec, "kind"), "submitted_via": sv(&rec, "submitted_via"), "request_digest": sv(&rec, "request_digest")});
    persist(&root, &mut rec, "submitted", submitted_ev)?;
    if let Some(i) = validate(OPERATION_SCHEMA, &operation("submit", true, true, false, false, false, None, &rec)).first() {
        return Err(err("NF-TC-104", format!("operation schema 自检失败：{} @ {}", i.message, ipath(&i.path))));
    }
    Ok((0, operation("submit", true, true, false, false, false, None, &rec)))
}

// ------------------------------------------------------------------ show / list / logs

pub fn task_center_show_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-TC-001", "task-center-show 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "id", "task_id"])?;
    let root = req_root(req)?;
    let id = req_task_id(req)?;
    let rec = load_task(&root, &id)?;
    Ok((0, rec))
}

pub fn task_center_list_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-TC-001", "task-center-list 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "kind", "status", "submitted_via"])?;
    let root = req_root(req)?;
    let fkind = opt_str(req, "kind")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    let fstatus = opt_str(req, "status")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    let fvia = opt_str(req, "submitted_via")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    if let Some(k) = &fkind { if !kind_enum(k) { return Err(err_at("NF-TC-001", "$.kind", format!("未知 kind 过滤值：{k}"))); } }
    if let Some(s) = &fstatus { if !status_enum(s) { return Err(err_at("NF-TC-001", "$.status", format!("未知 status 过滤值：{s}"))); } }
    if let Some(v) = &fvia { if !submitted_via_enum(v) { return Err(err_at("NF-TC-001", "$.submitted_via", format!("未知 submitted_via 过滤值：{v}"))); } }
    let mut summaries: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let mut valid_total: usize = 0;
    for p in scan_task_files(&root)? {
        let fname = p.file_name().map(|x| x.to_string_lossy().to_string()).unwrap_or_default();
        let stem = fname.strip_suffix(".json").unwrap_or(&fname).to_string();
        let rel = format!("task-center/tasks/{fname}");
        let bytes = match fs::read(&p) {
            Ok(b) => b,
            Err(e) => { invalid.push(json!({"path": rel, "code": "NF-TC-003", "message": format!("unreadable: {e}")})); continue; }
        };
        match parse_checked_task(&stem, &bytes) {
            Err(e) => { invalid.push(json!({"path": rel, "code": "NF-TC-003", "message": e.message})); continue; }
            Ok(v) => {
                valid_total += 1;
                if let Some(k) = &fkind { if sv(&v, "kind") != k.as_str() { continue; } }
                if let Some(s) = &fstatus { if sv(&v, "status") != s.as_str() { continue; } }
                if let Some(x) = &fvia { if sv(&v, "submitted_via") != x.as_str() { continue; } }
                summaries.push(json!({
                    "id": sv(&v, "id"), "kind": sv(&v, "kind"), "title": sv(&v, "title"),
                    "submitted_via": sv(&v, "submitted_via"), "status": sv(&v, "status"),
                    "progress": v.get("progress").cloned().unwrap_or(Value::Null),
                    "attempt": v.get("attempt").cloned().unwrap_or(json!(1)),
                    "retry_of": v.get("retry_of").cloned().unwrap_or(Value::Null),
                    "created_at": sv(&v, "created_at"), "updated_at": sv(&v, "updated_at"),
                    "task_digest": sv(&v, "task_digest")
                }));
            }
        }
    }
    summaries.sort_by(|a, b| {
        let ka = (sv(a, "created_at").to_string(), sv(a, "id").to_string());
        let kb = (sv(b, "created_at").to_string(), sv(b, "id").to_string());
        ka.cmp(&kb)
    });
    let filter = json!({"kind": fkind, "status": fstatus, "submitted_via": fvia});
    let mut report = Map::new();
    report.insert("schema".into(), json!("nf-task-center-list/1"));
    report.insert("filter".into(), filter);
    report.insert("total".into(), json!(valid_total));
    report.insert("count".into(), json!(summaries.len()));
    report.insert("tasks".into(), Value::Array(summaries));
    report.insert("invalid".into(), Value::Array(invalid));
    let d = dg(&Value::Object(report.clone()));
    report.insert("list_digest".into(), json!(d));
    let out = Value::Object(report);
    self_check(LIST_SCHEMA, &out)?;
    Ok((0, out))
}

pub fn task_center_logs_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-TC-001", "task-center-logs 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "id", "task_id", "limit", "level"])?;
    let root = req_root(req)?;
    let id = req_task_id(req)?;
    let limit = opt_u64(req, "limit")?.unwrap_or(200);
    if limit == 0 || limit > 1000 {
        return Err(err_at("NF-TC-001", "$.limit", "limit 必须在 1..=1000"));
    }
    let level = opt_str(req, "level")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    if let Some(lv) = &level {
        if !matches!(lv.as_str(), "info" | "warn" | "error") {
            return Err(err_at("NF-TC-001", "$.level", format!("level 非法：{lv}（允许 info|warn|error）")));
        }
    }
    let rec = load_task(&root, &id)?;
    let all = rec.get("logs").and_then(Value::as_array).cloned().unwrap_or_default();
    let filtered: Vec<Value> = all.into_iter().filter(|l| level.as_deref().map(|lv| sv(l, "level") == lv).unwrap_or(true)).collect();
    let total = filtered.len();
    let start = total.saturating_sub(limit as usize);
    let slice: Vec<Value> = filtered[start..].to_vec();
    let count = slice.len();
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-task-center-log/1"));
    m.insert("task_id".into(), json!(id));
    m.insert("status".into(), json!(sv(&rec, "status")));
    m.insert("level".into(), match level { Some(s) => json!(s), None => Value::Null });
    m.insert("total".into(), json!(total));
    m.insert("count".into(), json!(count));
    m.insert("logs".into(), Value::Array(slice));
    m.insert("truncated".into(), json!(total > count));
    m.insert("task_digest".into(), json!(sv(&rec, "task_digest")));
    let d = dg(&Value::Object(m.clone()));
    m.insert("log_digest".into(), json!(d));
    let out = Value::Object(m);
    self_check(LOG_SCHEMA, &out)?;
    Ok((0, out))
}

// ------------------------------------------------------------------ cancel

pub fn task_center_cancel_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-TC-001", "task-center-cancel 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "id", "task_id", "confirm", "reason", "by", "at"])?;
    let root = req_root(req)?;
    let (by, at, reason) = write_gate(req, "task-center-cancel")?;
    let id = req_task_id(req)?;
    let _lock = acquire_state_lock(&root, &id)?;
    let mut cur = load_task(&root, &id)?;
    let status = sv(&cur, "status").to_string();
    if status == "queued" || status == "running" {
        atomic_write(&marker_path(&root, &id), at.as_bytes())?;
        cur["cancel_requested"] = json!(true);
        cur["status"] = json!("cancelled");
        if let Some(steps) = cur.get_mut("steps").and_then(Value::as_array_mut) {
            for s in steps.iter_mut() {
                if sv(s, "status") == "running" {
                    s["status"] = json!("cancelled");
                    if let Some(o) = s.as_object_mut() {
                        o.insert("finished_at".into(), json!(at));
                        o.insert("message".into(), json!(format!("cancelled by {by}")));
                    }
                }
            }
        }
        let done = done_count(&cur);
        let total = step_total(&cur);
        progress_set(&mut cur, done, total, format!("已取消（已完成 {done}/{total} 步）"));
        push_log(&mut cur, &at, "warn", format!("cancel requested by {by}: {reason}"), None);
        touch(&mut cur, &at);
        persist(&root, &mut cur, "cancelled", json!({"by": by, "reason": reason, "previous_status": status}))?;
        let out = operation("cancel", true, true, false, true, false, None, &cur);
        self_check(OPERATION_SCHEMA, &out)?;
        return Ok((0, out));
    }
    if status == "cancelled" {
        return Ok((0, operation("cancel", true, false, true, true, false, Some("already_cancelled".into()), &cur)));
    }
    let _ = append_event(&root, &id, &at, "cancel_refused", json!({"by": by, "reason": reason, "status": status}));
    Ok((0, operation("cancel", false, false, true, false, true, Some(format!("already_terminal:{status}")), &cur)))
}

// ------------------------------------------------------------------ retry

pub fn task_center_retry_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-TC-001", "task-center-retry 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "id", "task_id", "confirm", "reason", "by", "at", "retry_key", "submitted_via"])?;
    let root = req_root(req)?;
    let (by, at, reason) = write_gate(req, "task-center-retry")?;
    let id = req_task_id(req)?;
    let via = opt_str(req, "submitted_via")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).unwrap_or_else(|| "cli".to_string());
    if !submitted_via_enum(&via) {
        return Err(err_at("NF-TC-001", "$.submitted_via", format!("submitted_via 非法：{via}（允许 cli|mcp|studio）")));
    }
    let retry_key = opt_str(req, "retry_key")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    if let Some(k) = &retry_key {
        if k.len() > 128 {
            return Err(err_at("NF-TC-001", "$.retry_key", "retry_key 过长（≤128）"));
        }
    }
    let _lock = acquire_state_lock(&root, &id)?;
    let parent = load_task(&root, &id)?;
    let pstatus = sv(&parent, "status").to_string();
    if pstatus != "failed" {
        let _ = append_event(&root, &id, &at, "retry_refused", json!({"by": by, "reason": reason, "status": pstatus}));
        return Ok((0, operation("retry", false, false, false, false, true, Some(format!("parent_not_failed:{pstatus}")), &parent)));
    }
    if let Some(key) = &retry_key {
        for p in scan_task_files(&root)? {
            let Ok(bytes) = fs::read(&p) else { continue; };
            let Ok(v) = serde_json::from_slice::<Value>(&bytes) else { continue; };
            if sv(&v, "retry_of") == id && v.get("retry_key").and_then(Value::as_str) == Some(key.as_str()) {
                let existing = load_task(&root, sv(&v, "id"))?;
                return Ok((0, operation("retry", true, false, true, false, false, Some("idempotent_replay".into()), &existing)));
            }
        }
    }
    let pr = parent.get("request").cloned().unwrap_or_else(|| json!({}));
    let request_digest = sv(&parent, "request_digest").to_string();
    let kind = sv(&parent, "kind").to_string();
    let title = sv(&parent, "title").to_string();
    let pa = parent.get("attempt").and_then(Value::as_u64).unwrap_or(1);
    let attempt = pa + 1;
    let newid = new_task_id(&root, &format!("retry|{id}|{request_digest}"), &at)?;
    let mut rec = json!({
        "schema": "nf-task-center/1",
        "id": newid,
        "kind": kind,
        "title": title,
        "submitted_via": via,
        "status": "queued",
        "progress": {"current": 0, "total": 4, "percent": 0, "message": format!("已排队（重试 attempt {attempt}）")},
        "steps": new_steps(&kind),
        "logs": [],
        "error": Value::Null,
        "attempt": attempt,
        "retry_of": id,
        "retry_key": match &retry_key { Some(k) => json!(k), None => Value::Null },
        "artifacts": [],
        "request": pr,
        "request_digest": request_digest,
        "cancel_requested": false,
        "created_at": at,
        "updated_at": at,
        "task_digest": ZERO64
    });
    push_log(&mut rec, &at, "info", format!("retry attempt {attempt} of {id} (parent attempt {pa}) via {via}; by {by}: {reason}"), None);
    persist(&root, &mut rec, "retry_submitted", json!({"parent_id": id, "parent_attempt": pa, "attempt": attempt, "by": by, "reason": reason}))?;
    let out = operation("retry", true, true, false, false, false, None, &rec);
    self_check(OPERATION_SCHEMA, &out)?;
    Ok((0, out))
}

// ------------------------------------------------------------------ run / resume

fn read_input(root: &Path, req: &Value) -> Result<Vec<u8>, JobErr> {
    if let Some(c) = req.get("content").and_then(Value::as_str) {
        if c.len() > MAX_INPUT_BYTES {
            return Err(JobErr::contract(format!("inline content too large: {} bytes > {}", c.len(), MAX_INPUT_BYTES)));
        }
        return Ok(c.as_bytes().to_vec());
    }
    let raw = req.get("input").and_then(Value::as_str).unwrap_or("");
    if raw.is_empty() {
        return Err(JobErr::input_missing("task request has no input to read"));
    }
    let p = Path::new(raw);
    let full = if p.is_absolute() { p.to_path_buf() } else { root.join(p) };
    let md = match fs::metadata(&full) {
        Ok(m) => m,
        Err(e) => {
            let hint = if raw.starts_with('$') || raw.starts_with('%') {
                " (input is stored as given; relative paths resolve against --root; submit an absolute path or a root-relative path)"
            } else { "" };
            return Err(JobErr::input_missing(format!("input missing/unreadable: {raw} ({e}){hint}")));
        }
    };
    if !md.is_file() {
        return Err(JobErr::input_missing(format!("input is not a regular file: {raw}")));
    }
    if md.len() > MAX_INPUT_BYTES as u64 {
        return Err(JobErr::contract(format!("input file too large: {} bytes > {}", md.len(), MAX_INPUT_BYTES)));
    }
    fs::read(&full).map_err(|e| JobErr::input_missing(format!("input unreadable: {raw} ({e})")))
}

fn parse_json_input(bytes: &[u8], kind: &str) -> Result<Value, JobErr> {
    serde_json::from_slice::<Value>(bytes).map_err(|e| JobErr::contract(format!("{kind} input must be valid JSON: {e}")))
}

fn build_artifact(kind: &str, input: &[u8], title: &str) -> Result<Built, JobErr> {
    let source_digest = sha256_hex(input);
    match kind {
        "import" => {
            let v = parse_json_input(input, "import")?;
            let items: Vec<Value> = match &v {
                Value::Array(a) => a.clone(),
                Value::Object(o) => match o.get("items") {
                    Some(Value::Array(a)) => a.clone(),
                    _ => return Err(JobErr::contract("import input object must contain an items array")),
                },
                _ => return Err(JobErr::contract("import input must be a JSON array or {items:[object]}")),
            };
            for (i, it) in items.iter().enumerate() {
                if !it.is_object() {
                    return Err(JobErr::contract(format!("import items[{i}] must be an object")));
                }
            }
            let out = json!({"schema": "nf-tc-imported/1", "source_digest": source_digest, "count": items.len(), "items": items});
            let bytes = canonical_bytes(&out).map_err(|e| JobErr::internal(format!("canonicalize imported artifact: {}", e.message)))?;
            Ok(Built { filename: "imported.json", kind: "payload", label: "导入规范化结果", bytes,
                detail: format!("normalized import: {} record(s), source_digest={source_digest}", items.len()) })
        }
        "assemble" => {
            let v = parse_json_input(input, "assemble")?;
            let (title_opt, sections): (Option<String>, Vec<Value>) = match &v {
                Value::Array(a) => (None, a.clone()),
                Value::Object(o) => {
                    let secs = match o.get("sections") {
                        Some(Value::Array(a)) => a.clone(),
                        _ => return Err(JobErr::contract("assemble input object must contain a sections array")),
                    };
                    let t = o.get("title").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).map(str::to_string);
                    (t, secs)
                }
                _ => return Err(JobErr::contract("assemble input must be an object {title?,sections:[{heading,body}]} or a section array")),
            };
            let doc_title = title_opt.unwrap_or_else(|| title.to_string());
            let mut md = format!("# {doc_title}\n\n");
            for (i, sec) in sections.iter().enumerate() {
                let o = sec.as_object().ok_or_else(|| JobErr::contract(format!("assemble sections[{i}] must be an object")))?;
                let heading = o.get("heading").and_then(Value::as_str).map(str::trim).unwrap_or("");
                let body = o.get("body").and_then(Value::as_str)
                    .ok_or_else(|| JobErr::contract(format!("assemble sections[{i}].body must be a string")))?;
                if heading.is_empty() {
                    return Err(JobErr::contract(format!("assemble sections[{i}].heading must be a non-empty string")));
                }
                md.push_str(&format!("## {heading}\n\n{body}\n\n"));
            }
            let bytes = md.into_bytes();
            Ok(Built { filename: "assembled.md", kind: "document", label: "装配稿",
                detail: format!("assembled {} section(s) into assembled.md ({} bytes)", sections.len(), bytes.len()), bytes })
        }
        "export" => {
            let text = std::str::from_utf8(input).map_err(|_| JobErr::contract("export input must be UTF-8 text"))?;
            let out = json!({"schema": "nf-tc-export/1", "title": title, "source_digest": source_digest, "bytes": input.len(), "text": text});
            let bytes = canonical_bytes(&out).map_err(|e| JobErr::internal(format!("canonicalize export artifact: {}", e.message)))?;
            Ok(Built { filename: "export.json", kind: "report", label: "导出件",
                detail: format!("rendered export.json from {} input byte(s), source_digest={source_digest}", input.len()), bytes })
        }
        "ccos" => {
            let v = parse_json_input(input, "ccos")?;
            if !v.is_object() {
                return Err(JobErr::contract("ccos input must be a JSON object"));
            }
            let td = dg(&v);
            let task_id = v.get("task_id").and_then(Value::as_str).filter(|s| !s.is_empty()).map(str::to_string)
                .unwrap_or_else(|| format!("ccos-{}", &td[..12]));
            let out = json!({
                "schema": "nf-tc-ccos-local-payload/1",
                "task_id": task_id,
                "task_digest": td,
                "task": v,
                "note": "V6-58 controlled local CCOS task payload; not a V6-53 offline zip and no remote execution"
            });
            let bytes = canonical_bytes(&out).map_err(|e| JobErr::internal(format!("canonicalize ccos artifact: {}", e.message)))?;
            Ok(Built { filename: "ccos-payload.json", kind: "payload", label: "CCOS 本地载荷",
                detail: format!("built local CCOS payload task_id={task_id} task_digest={td}"), bytes })
        }
        _ => {
            let text = std::str::from_utf8(input).map_err(|_| JobErr::contract("ai input must be UTF-8 text"))?;
            let collapsed = text.split_whitespace().collect::<Vec<_>>().join(" ");
            let summary: String = collapsed.chars().take(240).collect();
            let out = json!({
                "schema": "nf-tc-ai-local-draft/1",
                "method": "deterministic-extractive/1",
                "title": title,
                "source_digest": source_digest,
                "char_count": text.chars().count(),
                "line_count": text.lines().count(),
                "summary": summary,
                "note": "V6-58 controlled local deterministic extract; no model call and no network"
            });
            let bytes = canonical_bytes(&out).map_err(|e| JobErr::internal(format!("canonicalize ai artifact: {}", e.message)))?;
            Ok(Built { filename: "ai-draft.json", kind: "report", label: "AI 本地草稿",
                detail: format!("generated deterministic local draft ({} chars, {} lines)", text.chars().count(), text.lines().count()), bytes })
        }
    }
}

fn compute_step(root: &Path, kind: &str, idx: usize, req: &Value, title: &str) -> Result<Computed, JobErr> {
    if idx == 0 {
        let b = read_input(root, req)?;
        return Ok(Computed::Text { detail: format!("input read: {} bytes sha256={}", b.len(), sha256_hex(&b)) });
    }
    if idx >= 3 {
        return Ok(Computed::Finalize);
    }
    let input = read_input(root, req)?;
    let built = build_artifact(kind, &input, title)?;
    if idx == 1 {
        return Ok(Computed::Text { detail: built.detail });
    }
    Ok(Computed::Artifact { filename: built.filename.to_string(), kind: built.kind.to_string(),
        label: built.label.to_string(), bytes: built.bytes, detail: built.detail })
}

fn fail_task(root: &Path, cur: &mut Value, idx: usize, name: &str, je: &JobErr, at: &str) -> Result<Value, CoreError> {
    let total = step_total(cur);
    cur["steps"][idx]["status"] = json!("failed");
    cur["steps"][idx]["finished_at"] = json!(at);
    cur["steps"][idx]["message"] = json!(format!("[{}] {}", je.code, je.message));
    cur["status"] = json!("failed");
    cur["error"] = json!({"code": je.code, "message": je.message, "fix": je.fix, "step": idx});
    let done = done_count(cur);
    progress_set(cur, done, total, format!("失败于步骤 {}/{}: {}", idx + 1, total, name));
    push_log(cur, at, "error", format!("step {}/{} {} failed: [{}] {} | fix: {}", idx + 1, total, name, je.code, je.message, je.fix), Some(idx as u64));
    touch(cur, at);
    persist(root, cur, "failed", json!({"step": idx, "name": name, "code": je.code, "message": je.message}))?;
    Ok(cur.clone())
}

pub fn task_center_run_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-TC-001", "task-center-run 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "id", "task_id", "confirm", "reason", "by", "at", "resume"])?;
    let root = req_root(req)?;
    let (_by, at, _reason) = write_gate(req, "task-center-run")?;
    let resume = req.get("resume").and_then(Value::as_bool).unwrap_or(false);
    let action = if resume { "resume" } else { "run" };
    let id = req_task_id(req)?;
    let first = load_task(&root, &id)?;
    let st0 = sv(&first, "status").to_string();
    if st0 == "succeeded" {
        return Ok((0, operation(action, true, false, true, false, false, Some("already_succeeded".into()), &first)));
    }
    if st0 == "failed" {
        return Ok((0, operation(action, false, false, true, false, true, Some("task_failed_use_retry".into()), &first)));
    }
    if st0 == "cancelled" {
        return Ok((0, operation(action, false, false, true, true, true, Some("task_cancelled_use_retry".into()), &first)));
    }
    let _runlock = acquire_run_lock(&root, &id, resume)?;
    let kind = sv(&first, "kind").to_string();
    let title = sv(&first, "title").to_string();
    let request = first.get("request").cloned().unwrap_or_else(|| json!({}));
    let total = step_total(&first);
    if total == 0 {
        return Err(err("NF-TC-003", "任务记录缺少 steps（无法运行）"));
    }
    let pace_ms = request.get("pace_ms").and_then(Value::as_u64).unwrap_or(0).min(MAX_PACE_MS);
    let pid = std::process::id();
    loop {
        // ---- pick next step / finish under the state lock
        let idx: usize;
        {
            let _lock = acquire_state_lock(&root, &id)?;
            let mut cur = load_task(&root, &id)?;
            let status = sv(&cur, "status").to_string();
            if status == "cancelled" || marker_exists(&root, &id) {
                if status != "cancelled" {
                    cur["status"] = json!("cancelled");
                    cur["cancel_requested"] = json!(true);
                    let done = done_count(&cur);
                    progress_set(&mut cur, done, total, format!("已取消（已完成 {done}/{total} 步）"));
                    push_log(&mut cur, &at, "warn", "cancel marker observed; task cancelled", None);
                    touch(&mut cur, &at);
                    persist(&root, &mut cur, "cancelled", json!({"previous_status": status, "source": "run"}))?;
                }
                return Ok((0, operation(action, true, false, true, true, false, Some("cancelled".into()), &cur)));
            }
            if status == "succeeded" {
                return Ok((0, operation(action, true, false, true, false, false, Some("already_succeeded".into()), &cur)));
            }
            if status == "failed" {
                return Ok((0, operation(action, false, false, true, false, true, Some("task_failed_use_retry".into()), &cur)));
            }
            let steps = cur.get("steps").and_then(Value::as_array).cloned().unwrap_or_default();
            let done = steps.iter().filter(|s| sv(s, "status") == "done").count() as u64;
            if done == total {
                cur["status"] = json!("succeeded");
                cur["error"] = Value::Null;
                progress_set(&mut cur, total, total, "全部步骤完成".to_string());
                let att = cur.get("attempt").cloned().unwrap_or(json!(1));
                let att_s = att.as_u64().unwrap_or(1);
                push_log(&mut cur, &at, "info", format!("task succeeded (attempt {att_s}, {total} steps)"), None);
                touch(&mut cur, &at);
                persist(&root, &mut cur, "succeeded", json!({"attempt": att, "steps": total}))?;
                let out = operation(action, true, true, false, false, false, None, &cur);
                self_check(OPERATION_SCHEMA, &out)?;
                return Ok((0, out));
            }
            idx = steps.iter().position(|s| sv(s, "status") != "done").unwrap_or(0);
            let sstatus = steps.get(idx).map(|s| sv(s, "status").to_string()).unwrap_or_default();
            let name = steps.get(idx).map(|s| sv(s, "name").to_string()).unwrap_or_default();
            if sstatus == "pending" {
                let was_queued = status == "queued";
                cur["steps"][idx]["status"] = json!("running");
                cur["steps"][idx]["started_at"] = json!(at);
                cur["status"] = json!("running");
                progress_set(&mut cur, done, total, format!("运行步骤 {}/{}: {}", idx + 1, total, name));
                let att = cur.get("attempt").cloned().unwrap_or(json!(1));
                let att_s = att.as_u64().unwrap_or(1);
                if was_queued {
                    push_log(&mut cur, &at, "info", format!("task started (attempt {att_s}, runner pid {pid})"), None);
                }
                push_log(&mut cur, &at, "info", format!("step {}/{} started: {}", idx + 1, total, name), Some(idx as u64));
                touch(&mut cur, &at);
                persist(&root, &mut cur, "step_started", json!({"step": idx, "name": name, "attempt": att}))?;
            } else if sstatus == "running" {
                // resume a step interrupted mid-flight (crashed runner): re-execute it, no new event
            } else {
                return Err(err("NF-TC-003", format!("任务步骤 {idx} 处于不可运行状态：{sstatus}")));
            }
        }
        // ---- do the controlled job work OUTSIDE the lock (cancel can land immediately)
        let computed = compute_step(&root, &kind, idx, &request, &title);
        // ---- commit under the state lock; cancel marker wins and nothing is written
        {
            let _lock = acquire_state_lock(&root, &id)?;
            let mut cur = load_task(&root, &id)?;
            if sv(&cur, "status") == "cancelled" || marker_exists(&root, &id) {
                return Ok((0, operation(action, true, false, true, true, false, Some("cancelled".into()), &cur)));
            }
            let steps = cur.get("steps").and_then(Value::as_array).cloned().unwrap_or_default();
            let name = steps.get(idx).map(|s| sv(s, "name").to_string()).unwrap_or_default();
            let computed = match computed {
                Ok(c) => c,
                Err(je) => {
                    let cur2 = fail_task(&root, &mut cur, idx, &name, &je, &at)?;
                    return Ok((0, operation(action, false, true, false, false, false, Some("task_failed".into()), &cur2)));
                }
            };
            let mut job_err: Option<JobErr> = None;
            let mut detail = String::new();
            let mut skip_write = false;
            match &computed {
                Computed::Finalize => {
                    let arts = cur.get("artifacts").and_then(Value::as_array).cloned().unwrap_or_default();
                    if arts.is_empty() {
                        job_err = Some(JobErr::internal("finalize failed: no artifact recorded"));
                    }
                    for a in &arts {
                        let rel = sv(a, "path").to_string();
                        let exp = sv(a, "digest").to_string();
                        match fs::read(root.join(&rel)) {
                            Ok(b) => {
                                let actual = sha256_hex(&b);
                                if actual != exp {
                                    job_err = Some(JobErr::internal(format!("finalize failed: artifact digest mismatch for {rel} (expected {exp}, actual {actual})")));
                                    break;
                                }
                            }
                            Err(e) => {
                                job_err = Some(JobErr::internal(format!("finalize failed: artifact missing/unreadable {rel} ({e})")));
                                break;
                            }
                        }
                    }
                    detail = format!("{} artifact(s) verified by sha256", arts.len());
                }
                Computed::Artifact { filename, kind: akind, label, bytes, detail: d } => {
                    detail = d.clone();
                    let id_s = sv(&cur, "id").to_string();
                    let rel = format!("{ARTIFACTS_REL}/{id_s}/{filename}");
                    let digest = sha256_hex(bytes);
                    let existing_ok = cur.get("artifacts").and_then(Value::as_array).map(|arr| arr.iter().any(|a| {
                        a.get("step").and_then(Value::as_u64) == Some(idx as u64)
                            && sv(a, "path") == rel && sv(a, "digest") == digest
                            && fs::read(root.join(&rel)).map(|b| sha256_hex(&b) == digest).unwrap_or(false)
                    })).unwrap_or(false);
                    if existing_ok {
                        skip_write = true;
                    } else {
                        match atomic_write(&root.join(&rel), bytes) {
                            Ok(()) => match fs::read(root.join(&rel)) {
                                Ok(b) if sha256_hex(&b) == digest => {}
                                _ => job_err = Some(JobErr { code: "NF-TC-103".into(),
                                    message: format!("artifact write-back digest mismatch: {rel}"),
                                    fix: "check --root/task-center/artifacts is writable and retry".into() }),
                            },
                            Err(e) => job_err = Some(JobErr { code: "NF-TC-103".into(),
                                message: format!("artifact write failed ({rel}): {}", e.message),
                                fix: "check --root/task-center/artifacts is writable / free space and retry".into() }),
                        }
                    }
                    if job_err.is_none() {
                        let arr = cur.get("artifacts").and_then(Value::as_array).cloned().unwrap_or_default();
                        let mut kept: Vec<Value> = arr.into_iter()
                            .filter(|a| a.get("step").and_then(Value::as_u64) != Some(idx as u64)).collect();
                        kept.push(json!({"kind": akind, "path": rel, "digest": digest, "label": label, "step": idx, "bytes": bytes.len()}));
                        kept.sort_by_key(|a| a.get("step").and_then(Value::as_u64).unwrap_or(0));
                        cur["artifacts"] = Value::Array(kept);
                        detail = format!("{detail}; path={rel} sha256={digest} bytes={}{}", bytes.len(),
                            if skip_write { " (artifact verified, rewrite skipped)" } else { "" });
                    }
                }
                Computed::Text { detail: d } => { detail = d.clone(); }
            }
            if let Some(je) = job_err {
                let cur2 = fail_task(&root, &mut cur, idx, &name, &je, &at)?;
                return Ok((0, operation(action, false, true, false, false, false, Some("task_failed".into()), &cur2)));
            }
            cur["steps"][idx]["status"] = json!("done");
            cur["steps"][idx]["finished_at"] = json!(at);
            cur["steps"][idx]["message"] = json!(detail);
            let done_now = done_count(&cur);
            let next_msg = if done_now == total { "全部步骤完成".to_string() } else { format!("步骤 {}/{} 完成: {}", done_now, total, name) };
            progress_set(&mut cur, done_now, total, next_msg);
            cur["status"] = json!("running");
            push_log(&mut cur, &at, "info", format!("step {}/{} done: {} ({})", idx + 1, total, name, detail), Some(idx as u64));
            touch(&mut cur, &at);
            persist(&root, &mut cur, "step_done", json!({"step": idx, "name": name, "detail": detail, "artifact_rewrite": if skip_write { Some(false) } else { None }}))?;
        }
        // ---- pacing between steps (cancel-aware; no state written while sleeping)
        if pace_ms > 0 && (idx as u64 + 1) < total {
            let mut waited: u64 = 0;
            while waited < pace_ms {
                if marker_exists(&root, &id) { break; }
                let chunk = 20u64.min(pace_ms - waited);
                thread::sleep(Duration::from_millis(chunk));
                waited += chunk;
            }
        }
    }
}

// ------------------------------------------------------------------ verify

fn artifact_rel_ok(root: &Path, id: &str, rel: &str) -> bool {
    if rel.is_empty() || rel.contains('\\') || rel.contains(':') || rel.starts_with('/') { return false; }
    let prefix = format!("{ARTIFACTS_REL}/{id}/");
    if !rel.starts_with(&prefix) { return false; }
    let p = Path::new(rel);
    let mut any = false;
    for c in p.components() {
        match c {
            Component::Normal(s) if !s.is_empty() => any = true,
            _ => return false,
        }
    }
    any && !root.join(rel).components().any(|c| matches!(c, Component::ParentDir))
}

fn check_events(root: &Path, id: &str, at: &str) -> Result<(u64, bool, Vec<Value>), CoreError> {
    let dir = root.join(EVENTS_DIR).join(id);
    let mut files: Vec<(u64, PathBuf)> = Vec::new();
    let rd = match fs::read_dir(&dir) {
        Ok(r) => r,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            return Ok((0, false, vec![issue("NF-TC-031", "$.events", "no event files recorded for task", "do not delete task-center/events/**; re-submit if lost")]));
        }
        Err(e) => return Err(err("NF-TC-006", format!("读取 events 目录失败：{e}"))),
    };
    for ent in rd.flatten() {
        if let Some(name) = ent.file_name().to_str() {
            if let Some(stem) = name.strip_suffix(".json") {
                if let Ok(n) = stem.parse::<u64>() { files.push((n, ent.path())); }
            }
        }
    }
    files.sort_by_key(|x| x.0);
    if files.is_empty() {
        return Ok((0, false, vec![issue("NF-TC-031", "$.events", "no event files recorded for task", "do not delete task-center/events/**; re-submit if lost")]));
    }
    let mut issues: Vec<Value> = Vec::new();
    let mut prev = ZERO64.to_string();
    let mut checked: u64 = 0;
    for (i, (seq_file, path)) in files.iter().enumerate() {
        checked += 1;
        let expected_seq = (i as u64) + 1;
        if *seq_file != expected_seq {
            issues.push(issue("NF-TC-031", &format!("$.events[{i}]"), format!("event file seq {seq_file} is not contiguous (expected {expected_seq})"), "do not add/remove task-center/events/** files"));
        }
        let bytes = match fs::read(path) { Ok(b) => b, Err(e) => { issues.push(issue("NF-TC-031", &format!("$.events[{i}]"), format!("event unreadable: {e}"), "do not modify task-center/events/**")); continue; } };
        let v: Value = match serde_json::from_slice(&bytes) { Ok(v) => v, Err(e) => { issues.push(issue("NF-TC-031", &format!("$.events[{i}]"), format!("event is not valid JSON: {e}"), "do not modify task-center/events/**")); continue; } };
        if sv(&v, "schema") != EVENT_SCHEMA {
            issues.push(issue("NF-TC-031", &format!("$.events[{i}]"), "event schema tag mismatch", "do not modify task-center/events/**"));
        }
        if sv(&v, "task_id") != id {
            issues.push(issue("NF-TC-031", &format!("$.events[{i}]"), format!("event task_id {} != {id}", sv(&v, "task_id")), "do not copy events across tasks"));
        }
        if v.get("seq").and_then(Value::as_u64) != Some(*seq_file) {
            issues.push(issue("NF-TC-031", &format!("$.events[{i}]"), "event seq field does not match its file name", "do not modify task-center/events/**"));
        }
        if sv(&v, "prev_digest") != prev {
            issues.push(issue("NF-TC-031", &format!("$.events[{i}]"), "event prev_digest does not match previous event_digest (chain broken)", "do not modify task-center/events/**"));
        }
        let mut m = v.as_object().cloned().unwrap_or_default();
        let claimed = sv(&v, "event_digest").to_string();
        m.remove("event_digest");
        let actual = dg(&Value::Object(m));
        if claimed != actual {
            issues.push(issue("NF-TC-031", &format!("$.events[{i}]"), format!("event_digest mismatch (recorded {claimed}, recomputed {actual})"), "do not modify task-center/events/**"));
        }
        prev = claimed;
    }
    let _ = at;
    Ok((checked, issues.is_empty(), issues))
}

pub fn task_center_verify_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-TC-001", "task-center-verify 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "id", "task_id"])?;
    let root = req_root(req)?;
    let id = req_task_id(req)?;
    let bytes = read_task_bytes(&root, &id)?;
    let rec: Value = serde_json::from_slice(&bytes).map_err(|e| {
        err_at("NF-TC-003", "$", format!("任务记录不是合法 JSON（{id}）：{e}"))
            .with_fix("不要手改 task-center/tasks/**；重新 submit/retry 生成新任务")
    })?;
    if !rec.is_object() {
        return Err(err("NF-TC-003", format!("任务记录顶层必须是 object（{id}）")).with_fix("不要手改 task-center/tasks/**"));
    }
    let mut issues: Vec<Value> = Vec::new();
    for i in validate(TASK_SCHEMA, &rec) {
        issues.push(issue("NF-TC-030", &i.path, format!("task record schema: {}", i.message), "record is tampered/corrupt; do not hand-edit task-center/tasks/**"));
    }
    let recomputed = recompute_task_digest(&rec);
    let recorded = sv(&rec, "task_digest").to_string();
    if recorded != recomputed {
        issues.push(issue("NF-TC-030", "$.task_digest", format!("task_digest mismatch (recorded {recorded}, recomputed {recomputed})"), "do not hand-edit task-center/tasks/**; recover from events or start a new task"));
    }
    if sv(&rec, "id") != id {
        issues.push(issue("NF-TC-030", "$.id", format!("record id {} != requested/file id {id}", sv(&rec, "id")), "do not rename task-center/tasks/**"));
    }
    let mut art_reports: Vec<Value> = Vec::new();
    let arts = rec.get("artifacts").and_then(Value::as_array).cloned().unwrap_or_default();
    for a in &arts {
        let rel = sv(a, "path").to_string();
        let exp = sv(a, "digest").to_string();
        let mut exists = false;
        let mut actual: Option<String> = None;
        let mut ok = false;
        if !artifact_rel_ok(&root, &id, &rel) {
            issues.push(issue("NF-TC-032", &format!("$.artifacts[{}].path", art_reports.len()), format!("artifact path escapes root/artifacts namespace: {rel}"), "artifact path must be task-center/artifacts/<task_id>/<file> relative to root"));
        } else {
            match fs::read(root.join(&rel)) {
                Ok(b) => {
                    exists = true;
                    let sd = sha256_hex(&b);
                    actual = Some(sd.clone());
                    ok = sd == exp;
                    if !ok {
                        issues.push(issue("NF-TC-032", &format!("$.artifacts[{}].digest", art_reports.len()), format!("artifact digest mismatch for {rel}: recorded {exp}, actual {sd}"), "do not modify/move task-center/artifacts/**; retry creates a new attempt"));
                    }
                }
                Err(e) => {
                    issues.push(issue("NF-TC-032", &format!("$.artifacts[{}].path", art_reports.len()), format!("artifact missing/unreadable: {rel} ({e})"), "do not delete/move task-center/artifacts/**; retry creates a new attempt"));
                }
            }
        }
        art_reports.push(json!({"path": rel, "digest": exp, "exists": exists, "actual_digest": actual, "ok": ok}));
    }
    let events_at = if recorded.len() == 64 { recorded.clone() } else { ZERO64.to_string() };
    let (events_checked, events_ok, event_issues) = check_events(&root, &id, &events_at)?;
    issues.extend(event_issues);
    let ok = issues.is_empty();
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-task-center-verify/1"));
    m.insert("task_id".into(), json!(id));
    m.insert("ok".into(), json!(ok));
    m.insert("task_digest".into(), if recorded.len() == 64 { json!(recorded) } else { Value::Null });
    m.insert("recomputed_task_digest".into(), json!(recomputed));
    m.insert("artifacts".into(), Value::Array(art_reports));
    m.insert("events_checked".into(), json!(events_checked));
    m.insert("events_ok".into(), json!(events_ok));
    m.insert("issues".into(), Value::Array(issues));
    let d = dg(&Value::Object(m.clone()));
    m.insert("verify_digest".into(), json!(d));
    let out = Value::Object(m);
    self_check(VERIFY_SCHEMA, &out)?;
    Ok((0, out))
}
