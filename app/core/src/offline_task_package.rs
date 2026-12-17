//! V6-53 CCOS 离线任务包（nf-offline-task-package/1 · nf-task-profile/1 · nf-task-result/1 ·
//! nf-task-confirmation/1 · 回执/复核/列表）。
//!
//! - export：从真实 V6-45 slot-task + V6-48 context manifest 构建可携带 zip：
//!   manifest.json + payload/{task.json,profile.json,context.json,context.txt} + payload/inputs/<name>；
//!   manifest.files 列出除 manifest.json 外全部文件（sha256/bytes/role）；package_digest=sha256(canonical(manifest 去掉 package_digest/package_id))；
//!   package_id=otp_<package_digest[:16]>；zip 由 zipsec 确定性写出（固定 mtime/权限、entry 按 path 升序）。
//! - inspect/verify：安全解包（zipsec 拒路径穿越/重名/symlink/嵌套 zip/zip bomb/超限）；verify 逐项复算
//!   package_digest → files 清单/逐文件 sha256/bytes → task_digest → profile_digest → context_digest/task 绑定/context.txt →
//!   inputs 一致性。内容无效时 verify 返回 ok=false+issues（exit 0）；inspect 对 manifest 结构性错误直接报错。
//! - run-result：把已复核的 V6-51 local-run 转成 nf-task-result/1（status=completed、human_confirm=null），不写盘。
//! - import-result：在另一 root 读取 zip + result，复算 result_digest/id/output_digest，校验包/任务/上下文摘要 +
//!   output_schema/constraints/acceptance/约束包；任一不符→拒收（错误）零写；通过才写 <root>/task-results/<result_id>.json，
//!   归一 status=pending_confirmation（未人工确认，不能当 confirmed）。
//! - confirm：独立显式人工确认（confirm=true + 非空 by + 非空 reason；拒绝 machine/model/ai/bot/auto/system/ccos/agent/
//!   automation/assistant 等身份）。确认记录存 <root>/task-confirmations/<result_id>.json（nf-task-confirmation/1），
//!   结果记录写 status=confirmed + human_confirm{confirmed_by,at,reason,confirm_digest}。issue_digest 等可复算；
//!   已确认的结果永久保留：重复 import 不降级、不允许改签覆盖（NF-OTP-047）。
//! - 机器/任务 result 自带 confirmed 或非空 human_confirm → import-result NF-OTP-050 拒收零写。
//! - 写 op（export/import-result/confirm）需 confirm=true + 非空 reason（CLI --confirm --reason；MCP 还需 consent + edit grant）；
//!   只读 op 零写 root。无 eval/无脚本执行/无网络；外部 CCOS 仅以本地 stub/文件协议模拟，不宣称真实外部连通。
//! - 诚实边界：sha256 摘要不加签（不防能重算摘要并同步改 id 的恶意者）；无加密；zip 大小上限取 limits.json zip cap；不执行包内任何内容。

use crate::canonical::{canonical_string_allow_float, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::zipsec::{read_zip_bytes, zip_bytes};
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const PACKAGE_SCHEMA_NAME: &str = "nf-offline-task-package";
pub const PROFILE_SCHEMA_NAME: &str = "nf-task-profile";
pub const RESULT_SCHEMA_NAME: &str = "nf-task-result";
pub const CONFIRM_SCHEMA_NAME: &str = "nf-task-confirmation";
pub const CONFIRM_RECEIPT_SCHEMA_NAME: &str = "nf-task-confirm-receipt";
pub const IMPORT_SCHEMA_NAME: &str = "nf-task-result-import";
pub const RESULT_VERIFY_SCHEMA_NAME: &str = "nf-task-result-verify";
pub const RESULT_LIST_SCHEMA_NAME: &str = "nf-task-result-list";
pub const INSPECT_SCHEMA_NAME: &str = "nf-offline-task-package-inspect";
pub const VERIFY_SCHEMA_NAME: &str = "nf-offline-task-package-verify";
pub const EXPORT_SCHEMA_NAME: &str = "nf-offline-task-package-export";
pub const LIST_SCHEMA_NAME: &str = "nf-offline-task-package-list";

const PACKAGE_VERSION: &str = "1.0.0";
const PACKAGES_DIR: &str = "task-packages";
const RESULTS_DIR: &str = "task-results";
const CONFIRMATIONS_DIR: &str = "task-confirmations";

const TASK_DIGEST_FIELDS: [&str; 10] = ["schema", "title", "slot", "input_refs", "context_refs", "output_schema", "constraints", "acceptance", "constraint_packs", "provider_needs"];
const CONTEXT_DIGEST_FIELDS: [&str; 11] = ["schema", "task_id", "task_digest", "token_budget", "token_estimate", "strategy", "tokens_used", "items", "decisions", "skipped", "context_text"];
const MACHINE_CONFIRMERS: [&str; 13] = ["machine", "model", "ai", "bot", "auto", "system", "ccos", "agent", "automation", "assistant", "llm", "provider", "local"];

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

fn hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

fn valid_task_id(s: &str) -> bool {
    s.len() == 19 && s.starts_with("st_") && s[3..].bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

fn valid_package_id(s: &str) -> bool {
    s.len() == 20 && s.starts_with("otp_") && s[4..].bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

fn valid_result_id(s: &str) -> bool {
    s.len() == 20 && s.starts_with("otr_") && s[4..].bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

fn opt_json(s: &str) -> Value {
    if s.is_empty() { Value::Null } else { json!(s) }
}

fn ipath(s: &str) -> String {
    if s.is_empty() { "$".to_string() } else { s.to_string() }
}

fn issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    let p = if path.is_empty() { "$" } else { path };
    json!({"code": code, "path": p, "message": message.into(), "fix": fix.into()})
}

fn self_check(schema: &str, value: &Value) -> Result<(), CoreError> {
    let issues = crate::schema::validate(schema, value);
    if let Some(i) = issues.first() {
        return Err(err("NF-OTP-002", format!("内部 schema 自检失败（{schema}）：{} @ {}", i.message, ipath(&i.path))));
    }
    Ok(())
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    let raw = req.get("root").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-OTP-001", "$.root", "缺必填字段 root（NF Studio 数据根）"))?;
    Ok(PathBuf::from(raw))
}

fn opt_root(req: &Value) -> Result<Option<PathBuf>, CoreError> {
    match req.get("root") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(Some(PathBuf::from(s.trim()))),
        _ => Err(err_at("NF-OTP-001", "$.root", "root 必须是非空 string")),
    }
}

fn need_str(req: &Value, key: &str) -> Result<String, CoreError> {
    match req.get(key) {
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(s.trim().to_string()),
        Some(Value::String(_)) => Err(err_at("NF-OTP-001", &format!("$.{key}"), format!("{key} 不能为空"))),
        Some(_) => Err(err_at("NF-OTP-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
        None => Err(err_at("NF-OTP-001", &format!("$.{key}"), format!("缺必填字段 {key}"))),
    }
}

fn opt_str(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.clone())),
        Some(_) => Err(err_at("NF-OTP-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn first_str(req: &Value, keys: &[&str]) -> Option<String> {
    for k in keys {
        if let Some(s) = req.get(*k).and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()) {
            return Some(s.to_string());
        }
    }
    None
}

fn write_gate(req: &Value, op: &str) -> Result<(String, String, String), CoreError> {
    let confirm = req.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm {
        return Err(err_at("NF-OTP-060", "$.confirm", format!("{op} 被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写")).with_fix("显式同意写入后加 --confirm（MCP 另需 consent=true + edit grant）并给 --reason；缺 confirm 一律零写"));
    }
    let reason = req.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-OTP-061", "$.reason", format!("{op} 被拒绝：--reason 为空（写盘需显式原因）；零写")).with_fix("给非空 --reason 说明为什么写这个包/结果/确认；空 reason 零写"));
    }
    let by = req.get("by").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).unwrap_or("local").to_string();
    let at = opt_str(req, "at")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).unwrap_or_else(now_iso);
    Ok((by, at, reason))
}

fn atomic_write(path: &Path, bytes: &[u8], code: &str) -> Result<(), CoreError> {
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err(code, format!("创建目录失败（{}）：{e}", dir.display())));
    }
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-otp-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err(code, format!("写临时文件失败（{}）：{e}", tmp.display())));
    }
    match fs::rename(&tmp, path) {
        Ok(_) => Ok(()),
        Err(first) => {
            // Windows rename 不能覆盖已存在目标：仅在确实要替换时删旧再试。
            if path.exists() {
                let _ = fs::remove_file(path);
                match fs::rename(&tmp, path) {
                    Ok(_) => Ok(()),
                    Err(e) => { let _ = fs::remove_file(&tmp); Err(err(code, format!("落盘失败（{}）：{e}", path.display()))) }
                }
            } else {
                let _ = fs::remove_file(&tmp);
                Err(err(code, format!("落盘失败（{}）：{first}", path.display())))
            }
        }
    }
}

fn normalize_slashes(p: &Path) -> String {
    p.to_string_lossy().replace('\\', "/")
}

fn display_out_path(root: &Path, out: &Path) -> String {
    if let Ok(rel) = out.strip_prefix(root) {
        let s = rel.to_string_lossy().replace('\\', "/");
        if !s.is_empty() {
            return s;
        }
    }
    normalize_slashes(out)
}

fn result_digest_of(rec: &Value) -> String {
    let mut m = rec.as_object().cloned().unwrap_or_default();
    m.remove("id");
    m.remove("result_digest");
    m.remove("status");
    m.remove("human_confirm");
    dg(&Value::Object(m))
}

fn confirmation_digest_of(rec: &Value) -> String {
    let mut m = rec.as_object().cloned().unwrap_or_default();
    m.remove("confirm_digest");
    dg(&Value::Object(m))
}

fn profile_digest_of(p: &Value) -> String {
    let mut m = p.as_object().cloned().unwrap_or_default();
    m.remove("id");
    m.remove("profile_digest");
    dg(&Value::Object(m))
}

fn task_digest_recompute(task: &Value) -> String {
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

fn context_digest_recompute(c: &Value) -> String {
    let mut m = Map::new();
    if let Some(o) = c.as_object() {
        for k in CONTEXT_DIGEST_FIELDS {
            if let Some(v) = o.get(k) {
                m.insert(k.to_string(), v.clone());
            }
        }
    }
    dg(&Value::Object(m))
}

// ---------------------------------------------------------------- profile

fn normalize_profile(raw: Option<&Value>, task: &Value) -> Result<Value, CoreError> {
    let mut kind = "slot_task".to_string();
    let mut name = sv(task, "title").trim().to_string();
    if name.is_empty() {
        name = format!("离线槽位任务 {}", sv(task, "id"));
    }
    let mut instructions: Option<String> = None;
    let mut tags: Option<Vec<String>> = None;
    if let Some(r) = raw {
        if r.is_null() {
            // 视为未提供
        } else {
            let o = r.as_object().ok_or_else(|| err_at("NF-OTP-001", "$.profile", "profile 必须是 object（nf-task-profile/1 草稿）"))?;
            for k in o.keys() {
                if !["schema", "kind", "name", "instructions", "tags", "id", "profile_digest"].contains(&k.as_str()) {
                    return Err(err_at("NF-OTP-001", &format!("$.profile.{k}"), format!("profile 不接受字段 {k}（只允许 schema/kind/name/instructions/tags；编码/密钥不属于画像）")));
                }
            }
            if let Some(s) = o.get("schema") {
                if s.as_str() != Some("nf-task-profile/1") {
                    return Err(err_at("NF-OTP-001", "$.profile.schema", "profile.schema 必须是 nf-task-profile/1"));
                }
            }
            if let Some(k) = o.get("kind") {
                let ks = k.as_str().ok_or_else(|| err_at("NF-OTP-001", "$.profile.kind", "profile.kind 必须是字符串"))?;
                if !["slot_task", "reviewer", "custom"].contains(&ks) {
                    return Err(err_at("NF-OTP-001", "$.profile.kind", format!("profile.kind 非法：{ks:?}（只允许 slot_task/reviewer/custom）")));
                }
                kind = ks.to_string();
            }
            if let Some(n) = o.get("name") {
                let ns = n.as_str().map(str::trim).filter(|s| !s.is_empty()).ok_or_else(|| err_at("NF-OTP-001", "$.profile.name", "profile.name 必须是非空字符串"))?;
                if ns.chars().count() > 120 {
                    return Err(err_at("NF-OTP-001", "$.profile.name", "profile.name 超过 120 字符"));
                }
                name = ns.to_string();
            }
            if let Some(i) = o.get("instructions") {
                let is = i.as_str().ok_or_else(|| err_at("NF-OTP-001", "$.profile.instructions", "profile.instructions 必须是字符串"))?;
                if is.chars().count() > 4000 {
                    return Err(err_at("NF-OTP-001", "$.profile.instructions", "profile.instructions 超过 4000 字符"));
                }
                instructions = Some(is.to_string());
            }
            if let Some(t) = o.get("tags") {
                let arr = t.as_array().ok_or_else(|| err_at("NF-OTP-001", "$.profile.tags", "profile.tags 必须是字符串数组"))?;
                if arr.len() > 16 {
                    return Err(err_at("NF-OTP-001", "$.profile.tags", "profile.tags 最多 16 个"));
                }
                let mut out: Vec<String> = Vec::new();
                for (i, x) in arr.iter().enumerate() {
                    let s = x.as_str().map(str::trim).filter(|s| !s.is_empty()).ok_or_else(|| err_at("NF-OTP-001", &format!("$.profile.tags[{i}]"), "profile.tags 每项必须是非空字符串"))?;
                    if s.chars().count() > 32 {
                        return Err(err_at("NF-OTP-001", &format!("$.profile.tags[{i}]"), "profile.tags 每项最多 32 字符"));
                    }
                    if out.iter().any(|y| y == s) {
                        return Err(err_at("NF-OTP-001", &format!("$.profile.tags[{i}]"), format!("profile.tags 重复：{s}")));
                    }
                    out.push(s.to_string());
                }
                tags = Some(out);
            }
        }
    }
    let mut m = Map::new();
    m.insert("schema".to_string(), json!("nf-task-profile/1"));
    m.insert("kind".to_string(), json!(kind));
    m.insert("name".to_string(), json!(name));
    if let Some(i) = &instructions { m.insert("instructions".to_string(), json!(i)); }
    if let Some(t) = &tags { m.insert("tags".to_string(), json!(t)); }
    let digest = dg(&Value::Object(m.clone()));
    let id = format!("prof_{}", &digest[..16]);
    m.insert("id".to_string(), json!(id));
    m.insert("profile_digest".to_string(), json!(digest));
    let p = Value::Object(m);
    if let Some(r) = raw {
        if let Some(decl) = r.get("profile_digest").and_then(Value::as_str) {
            if decl != digest {
                return Err(err_at("NF-OTP-030", "$.profile.profile_digest", format!("profile_digest 复算不符（声明 {decl}，复算 {digest}）：画像被改或摘要伪造")));
            }
        }
        if let Some(decl_id) = r.get("id").and_then(Value::as_str) {
            if decl_id != id {
                return Err(err_at("NF-OTP-030", "$.profile.id", format!("profile.id 与 profile_digest 不符（声明 {decl_id}，期望 {id}）")));
            }
        }
    }
    self_check(PROFILE_SCHEMA_NAME, &p)?;
    Ok(p)
}

// ---------------------------------------------------------------- inputs / names / zip selection

fn sanitize_name(raw: &str) -> String {
    let mut s: String = raw.chars().map(|c| if c.is_ascii_alphanumeric() || c == '.' || c == '_' || c == '-' { c } else { '_' }).collect();
    if s.is_empty() { s = "input".to_string(); }
    if !s.as_bytes()[0].is_ascii_alphanumeric() { s = format!("in_{s}"); }
    if s.len() > 118 { s.truncate(118); }
    s
}

fn valid_input_name(s: &str) -> bool {
    let b = s.as_bytes();
    !b.is_empty() && b.len() <= 128 && b[0].is_ascii_alphanumeric() && b.iter().all(|c| c.is_ascii_alphanumeric() || *c == b'.' || *c == b'_' || *c == b'-')
}

fn unique_name(base: String, used: &mut BTreeSet<String>) -> String {
    if used.insert(base.clone()) {
        return base;
    }
    let mut i = 2u32;
    loop {
        let cand = format!("{base}-{i}");
        if used.insert(cand.clone()) {
            return cand;
        }
        i += 1;
    }
}

fn read_input_bytes(path: &Path) -> Result<Vec<u8>, CoreError> {
    let lim = crate::limits::limits();
    let md = fs::metadata(path).map_err(|e| err("NF-OTP-012", format!("输入文件读不到（{}）：{e}", path.display())))?;
    if !md.is_file() {
        return Err(err("NF-OTP-012", format!("输入不是普通文件：{}", path.display())));
    }
    if md.len() > lim.zip_max_file_bytes {
        return Err(err("NF-OTP-023", format!("输入文件 {} 大小 {} 超过单文件上限 {}", path.display(), md.len(), lim.zip_max_file_bytes)));
    }
    let data = fs::read(path).map_err(|e| err("NF-OTP-012", format!("读取输入文件失败（{}）：{e}", path.display())))?;
    if data.len() >= 4 && &data[0..4] == b"PK\x03\x04" {
        return Err(err("NF-OTP-071", format!("输入文件 {} 是 zip 容器（PK\\x03\\x04）；离线任务包的 inputs 只接受原始非 zip 文件字节（zip 内禁止嵌套 zip）", path.display())));
    }
    Ok(data)
}

fn select_zip(req: &Value, root: Option<&Path>) -> Result<(PathBuf, &'static str, String), CoreError> {
    if let Some(raw) = first_str(req, &["zip", "package_zip", "path", "file"]) {
        let p = PathBuf::from(raw.replace('\\', "/"));
        if !p.is_file() {
            return Err(err_at("NF-OTP-003", "$.zip", format!("离线任务包 zip 不存在或不是文件：{raw}")).with_fix("给 nf task-package export 生成的 .zip 的正确路径（--zip FILE），或 --root D --package-id otp_…"));
        }
        let disp = raw.replace('\\', "/");
        return Ok((p, "file", disp));
    }
    if let Some(pid) = first_str(req, &["package_id", "id"]) {
        if !valid_package_id(&pid) {
            return Err(err_at("NF-OTP-001", "$.package_id", format!("package_id 非法：{pid:?}（应为 otp_<16 位小写 hex>）")));
        }
        let r = root.ok_or_else(|| err_at("NF-OTP-001", "$.root", "按 package_id 选包需要 root（<root>/task-packages/<id>.zip）"))?;
        let p = r.join(PACKAGES_DIR).join(format!("{pid}.zip"));
        if !p.is_file() {
            return Err(err_at("NF-OTP-003", "$.package_id", format!("已存离线任务包 {pid} 不存在（{PACKAGES_DIR}/{pid}.zip 未找到）")).with_fix("用 nf task-package list --root D 查已存包；或用 --zip FILE 给包路径"));
        }
        return Ok((p, "stored", format!("{PACKAGES_DIR}/{pid}.zip")));
    }
    Err(err_at("NF-OTP-001", "$.zip", "缺 zip（离线任务包 zip 路径）或 package_id + root（已存 task-packages/<id>.zip）"))
}

fn read_package_file(path: &Path) -> Result<Vec<u8>, CoreError> {
    let lim = crate::limits::limits();
    let md = fs::metadata(path).map_err(|e| err_at("NF-OTP-003", "$.zip", format!("离线任务包读不到（{}）：{e}", path.display())))?;
    if !md.is_file() {
        return Err(err_at("NF-OTP-003", "$.zip", format!("离线任务包不是普通文件：{}", path.display())));
    }
    if md.len() > lim.zip_max_total_unpacked_bytes {
        return Err(err_at("NF-OTP-023", "$.zip", format!("离线任务包文件 {} 字节超过 zip 解压总量 cap {}", md.len(), lim.zip_max_total_unpacked_bytes)));
    }
    fs::read(path).map_err(|e| err_at("NF-OTP-003", "$.zip", format!("读取离线任务包失败（{}）：{e}", path.display())))
}

// ---------------------------------------------------------------- package verify

struct PkgData {
    manifest: Value,
    task: Value,
    profile: Value,
    context: Value,
}

fn zip_error(e: &CoreError) -> (&'static str, String, &'static str) {
    match e.code.as_str() {
        "NF-SEC-001" => ("NF-OTP-022", format!("zip 路径穿越/不安全：{}", e.message), "拒绝该 zip；用 nf task-package export 从可信 root 重新导出，不要手改 zip entry 路径"),
        "NF-SEC-002" => ("NF-OTP-022", format!("zip 含符号链接或不支持的文件类型：{}", e.message), "拒绝该 zip；重新 export 一个普通文件包（无 symlink/特殊 entry）"),
        "NF-SEC-003" => ("NF-OTP-023", format!("zip 超过 limits cap 或含嵌套 zip（zip bomb/超限）：{}", e.message), "控制输入/包体积到 limits.json zip cap 内（单文件≤64MiB、总量≤512MiB、entry≤5000、压缩比≤100、无嵌套 zip）后重新导出"),
        "NF-PCK-003" => ("NF-OTP-024", format!("zip 内 entry 路径重复：{}", e.message), "拒绝重复 entry 的 zip；用 nf task-package export 重新生成"),
        _ => ("NF-OTP-025", format!("zip 解析失败：{}", e.message), "给 nf task-package export 生成的完整 zip；坏包重新导出/传输"),
    }
}

fn first_issue_error(issues: &[Value]) -> CoreError {
    if let Some(i) = issues.first() {
        let code = sv(i, "code");
        let code = if code.is_empty() { "NF-OTP-020" } else { code };
        let mut e = CoreError::new(code).with_message(sv(i, "message").to_string());
        let fix = sv(i, "fix");
        if !fix.is_empty() { e = e.with_fix(fix.to_string()); }
        let p = sv(i, "path");
        if !p.is_empty() { e = e.at(p.to_string()); }
        return e;
    }
    err("NF-OTP-020", "离线任务包校验失败（无详细 issue）")
}

fn verify_package_bytes(source: &str, zip_path: &str, bytes: &[u8]) -> (Value, Option<PkgData>) {
    let zip_sha = sha256_hex(bytes);
    let mut m = Map::new();
    m.insert("schema".to_string(), json!("nf-offline-task-package-verify/1"));
    m.insert("ok".to_string(), json!(false));
    m.insert("source".to_string(), json!(source));
    m.insert("zip_path".to_string(), json!(zip_path));
    m.insert("zip_sha256".to_string(), json!(zip_sha));
    m.insert("zip_bytes".to_string(), json!(bytes.len() as u64));
    for k in ["package_id", "package_digest", "recomputed_package_digest", "task_id", "task_digest", "recomputed_task_digest", "context_id", "context_digest", "recomputed_context_digest", "profile_id", "profile_digest", "recomputed_profile_digest"] {
        m.insert(k.to_string(), Value::Null);
    }
    m.insert("files_checked".to_string(), json!(0));
    m.insert("inputs_checked".to_string(), json!(0));
    m.insert("inputs".to_string(), json!([]));
    let mut issues: Vec<Value> = Vec::new();
    let mut data: Option<PkgData> = None;

    'body: {
        let entries_vec = match read_zip_bytes(bytes) {
            Ok(v) => v,
            Err(e) => {
                let (code, msg, fix) = zip_error(&e);
                issues.push(issue(code, "$", msg, fix));
                break 'body;
            }
        };
        let mut entries: BTreeMap<String, Vec<u8>> = BTreeMap::new();
        for e in entries_vec {
            entries.insert(e.name, e.data);
        }
        let Some(mbytes) = entries.get("manifest.json").cloned() else {
            issues.push(issue("NF-OTP-025", "manifest.json", "zip 内缺 manifest.json（不是 nf-offline-task-package/1 包）", "给 nf task-package export 生成的 zip（根有 manifest.json + payload/）"));
            break 'body;
        };
        let manifest: Value = match serde_json::from_slice::<Value>(&mbytes) {
            Ok(v) if v.is_object() => v,
            Ok(_) => {
                issues.push(issue("NF-OTP-025", "manifest.json", "manifest.json 顶层必须是 JSON object", "重新导出；manifest.json 必须是 nf-offline-task-package/1"));
                break 'body;
            }
            Err(e) => {
                issues.push(issue("NF-OTP-025", "manifest.json", format!("manifest.json 不是合法 JSON：{e}"), "重新导出；不要手改 manifest.json"));
                break 'body;
            }
        };
        let schema_ivs = crate::schema::validate(PACKAGE_SCHEMA_NAME, &manifest);
        for i in schema_ivs.iter().take(8) {
            issues.push(issue("NF-OTP-026", &ipath(&i.path), format!("manifest.json 不满足 nf-offline-task-package/1：{}", i.message), "按 app/schema/nf-offline-task-package.schema.json 修；用 nf task-package export 重新导出，不要手改 manifest.json"));
        }
        let pkg_id_s = sv(&manifest, "package_id").to_string();
        let pkg_dg_s = sv(&manifest, "package_digest").to_string();
        if !pkg_id_s.is_empty() { m.insert("package_id".to_string(), json!(pkg_id_s)); }
        if !pkg_dg_s.is_empty() { m.insert("package_digest".to_string(), json!(pkg_dg_s)); }
        if sv(&manifest, "version") != PACKAGE_VERSION && !sv(&manifest, "version").is_empty() {
            issues.push(issue("NF-OTP-032", "$.version", format!("不支持的包版本 {:?}（只支持 {PACKAGE_VERSION}）", sv(&manifest, "version")), "用本版本 nf task-package export 重新导出"));
        }
        // package_digest / package_id
        let mut mm = manifest.as_object().cloned().unwrap_or_default();
        mm.remove("package_digest");
        mm.remove("package_id");
        let recomputed_pkg = dg(&Value::Object(mm));
        m.insert("recomputed_package_digest".to_string(), json!(recomputed_pkg));
        if !pkg_dg_s.is_empty() && pkg_dg_s != recomputed_pkg {
            issues.push(issue("NF-OTP-021", "$.package_digest", format!("package_digest 复算不符（声明 {pkg_dg_s}，复算 {recomputed_pkg}）：manifest 被改/摘要伪造"), "不要手改 manifest.json；用原可信包或重新 export"));
        }
        let want_pid = format!("otp_{}", &recomputed_pkg[..16.min(recomputed_pkg.len())]);
        if !pkg_id_s.is_empty() && pkg_id_s != want_pid {
            issues.push(issue("NF-OTP-027", "$.package_id", format!("package_id 与 package_digest 不符（声明 {pkg_id_s}，期望 {want_pid}）"), "重新 export 生成合规包；package_id=otp_<package_digest[:16]>"));
        }
        // files manifest vs zip entries
        let files_arr = manifest.get("files").and_then(Value::as_array).cloned().unwrap_or_default();
        let mut listed: BTreeMap<String, (String, u64, String)> = BTreeMap::new();
        for (i, f) in files_arr.iter().enumerate() {
            let p = sv(f, "path").to_string();
            let d = sv(f, "digest").to_string();
            let b = f.get("bytes").and_then(Value::as_u64).unwrap_or(u64::MAX);
            let role = sv(f, "role").to_string();
            if p.is_empty() { continue; }
            if listed.contains_key(&p) {
                issues.push(issue("NF-OTP-024", &format!("$.files[{i}].path"), format!("manifest.files 重复列出路径 {p}"), "重新 export；每个 payload 文件只登记一次"));
                continue;
            }
            listed.insert(p.clone(), (d.clone(), b, role));
            match entries.get(&p) {
                None => issues.push(issue("NF-OTP-024", &format!("$.files[{i}].path"), format!("manifest.files 列出的文件在 zip 中缺失：{p}"), "重新导出/传输完整 zip（缺件 fail-closed）")),
                Some(data) => {
                    let actual = sha256_hex(data);
                    if actual != d {
                        issues.push(issue("NF-OTP-021", &format!("$.files[{i}].digest"), format!("文件 {p} sha256 不符（manifest {d} ≠ 实际 {actual}）：payload 被改/篡改"), "不要手改 zip payload；用原可信包或重新 export"));
                    }
                    if data.len() as u64 != b {
                        issues.push(issue("NF-OTP-021", &format!("$.files[{i}].bytes"), format!("文件 {p} 字节数不符（manifest {b} ≠ 实际 {}）", data.len()), "不要手改 zip payload；重新导出"));
                    }
                }
            }
        }
        for name in entries.keys() {
            if name != "manifest.json" && !listed.contains_key(name) {
                issues.push(issue("NF-OTP-024", name, format!("zip 内多出未在 manifest.files 登记的文件：{name}"), "删除未登记 entry 或重新 export；包内不允许清单外文件"));
            }
        }
        m.insert("files_checked".to_string(), json!(listed.len()));
        // payload pointers & roles
        let payload_v = manifest.get("payload").cloned().unwrap_or(Value::Null);
        let p_task = payload_v.get("task").and_then(Value::as_str).unwrap_or("payload/task.json").to_string();
        let p_profile = payload_v.get("profile").and_then(Value::as_str).unwrap_or("payload/profile.json").to_string();
        let p_context = payload_v.get("context").and_then(Value::as_str).unwrap_or("payload/context.json").to_string();
        let p_ctxtext = payload_v.get("context_text").and_then(Value::as_str).unwrap_or("payload/context.txt").to_string();
        for (role, p) in [("task", &p_task), ("profile", &p_profile), ("context", &p_context), ("context_text", &p_ctxtext)] {
            match listed.get(p.as_str()) {
                None => issues.push(issue("NF-OTP-024", &format!("$.payload.{role}"), format!("payload 文件缺失或未在 files 登记：{p}（role={role}）"), "重新 export；payload 四件 task/profile/context/context.txt 必须齐全")),
                Some((_, _, r)) if r != role => issues.push(issue("NF-OTP-024", &format!("$.payload.{role}"), format!("文件 {p} 的 role={r}，期望 {role}"), "重新 export；不要改 manifest.files role")),
                _ => {}
            }
        }
        // task
        let mut task_ok = false;
        let mut task_val: Option<Value> = None;
        match entries.get(&p_task).map(|b| serde_json::from_slice::<Value>(b)) {
            Some(Ok(tv)) if tv.is_object() => {
                let ivs = crate::schema::validate("nf-slot-task", &tv);
                for i in ivs.iter().take(6) {
                    issues.push(issue("NF-OTP-028", &format!("payload/task.json{}", if i.path == "$" { "" } else { &i.path[1..] }), format!("task.json 不满足 nf-slot-task/1：{}", i.message), "重新 export；task.json 必须是已复核的 V6-45 任务合同"));
                }
                let rt = task_digest_recompute(&tv);
                m.insert("recomputed_task_digest".to_string(), json!(rt));
                let decl = sv(manifest.get("task").unwrap_or(&Value::Null), "digest").to_string();
                let tid = sv(manifest.get("task").unwrap_or(&Value::Null), "id").to_string();
                if !tid.is_empty() { m.insert("task_id".to_string(), json!(tid)); }
                if !decl.is_empty() { m.insert("task_digest".to_string(), json!(decl)); }
                let want_tid = format!("st_{}", &rt[..16.min(rt.len())]);
                if sv(&tv, "task_digest") != rt {
                    issues.push(issue("NF-OTP-028", "$.task_digest", format!("task.json 的 task_digest 复算不符（声明 {}，复算 {rt}）：任务被改", sv(&tv, "task_digest")), "重新 export；不要手改 task.json"));
                }
                if sv(&tv, "id") != want_tid {
                    issues.push(issue("NF-OTP-028", "$.task_id", format!("task.json 的 id 与 task_digest 不符（声明 {}，期望 {want_tid}）", sv(&tv, "id")), "重新 export"));
                }
                if decl != rt {
                    issues.push(issue("NF-OTP-028", "$.task.digest", format!("manifest.task.digest 与 task.json 复算不符（声明 {decl}，复算 {rt}）：错任务/任务被换"), "用与 result 同一份任务的包；重新 export"));
                }
                if tid != want_tid {
                    issues.push(issue("NF-OTP-028", "$.task.id", format!("manifest.task.id 与 task_digest 不符（声明 {tid}，期望 {want_tid}）"), "重新 export"));
                }
                if ivs.is_empty() && sv(&tv, "task_digest") == rt && sv(&tv, "id") == want_tid {
                    task_ok = true;
                    task_val = Some(tv);
                }
            }
            Some(Err(e)) => issues.push(issue("NF-OTP-028", "payload/task.json", format!("task.json 不是合法 JSON：{e}"), "重新 export")),
            _ => issues.push(issue("NF-OTP-028", "payload/task.json", "task.json 缺失或顶层不是对象", "重新 export；缺 task 无法校验输出")),
        }
        // profile
        let mut profile_ok = false;
        let mut profile_val: Option<Value> = None;
        match entries.get(&p_profile).map(|b| serde_json::from_slice::<Value>(b)) {
            Some(Ok(pv)) if pv.is_object() => {
                let ivs = crate::schema::validate(PROFILE_SCHEMA_NAME, &pv);
                for i in ivs.iter().take(6) {
                    issues.push(issue("NF-OTP-030", &format!("payload/profile.json{}", if i.path == "$" { "" } else { &i.path[1..] }), format!("profile.json 不满足 nf-task-profile/1：{}", i.message), "重新 export；profile 必须是合规 nf-task-profile/1"));
                }
                let rp = profile_digest_of(&pv);
                m.insert("recomputed_profile_digest".to_string(), json!(rp));
                let mp = manifest.get("profile").cloned().unwrap_or(Value::Null);
                let pid = sv(&mp, "id").to_string();
                let pd = sv(&mp, "digest").to_string();
                if !pid.is_empty() { m.insert("profile_id".to_string(), json!(pid)); }
                if !pd.is_empty() { m.insert("profile_digest".to_string(), json!(pd)); }
                let want_prof = format!("prof_{}", &rp[..16.min(rp.len())]);
                if sv(&pv, "profile_digest") != rp {
                    issues.push(issue("NF-OTP-030", "$.profile.profile_digest", format!("profile.profile_digest 复算不符（声明 {}，复算 {rp}）", sv(&pv, "profile_digest")), "重新 export；不要手改 profile.json"));
                }
                if sv(&pv, "id") != want_prof {
                    issues.push(issue("NF-OTP-030", "$.profile.id", format!("profile.id 与 profile_digest 不符（声明 {}，期望 {want_prof}）", sv(&pv, "id")), "重新 export"));
                }
                if pd != rp {
                    issues.push(issue("NF-OTP-030", "$.profile.digest", format!("manifest.profile.digest 与 profile.json 复算不符（声明 {pd}，复算 {rp}）"), "重新 export"));
                }
                if pid != want_prof {
                    issues.push(issue("NF-OTP-030", "$.profile.id", format!("manifest.profile.id 不符（声明 {pid}，期望 {want_prof}）"), "重新 export"));
                }
                if sv(&pv, "kind") != sv(&mp, "kind") || sv(&pv, "name") != sv(&mp, "name") {
                    issues.push(issue("NF-OTP-030", "$.profile", "manifest.profile kind/name 与 profile.json 不一致", "重新 export"));
                }
                if ivs.is_empty() && sv(&pv, "profile_digest") == rp && sv(&pv, "id") == want_prof {
                    profile_ok = true;
                    profile_val = Some(pv);
                }
            }
            Some(Err(e)) => issues.push(issue("NF-OTP-030", "payload/profile.json", format!("profile.json 不是合法 JSON：{e}"), "重新 export")),
            _ => issues.push(issue("NF-OTP-030", "payload/profile.json", "profile.json 缺失或顶层不是对象", "重新 export；包必须带画像")),
        }
        // context
        let mut context_ok = false;
        let mut context_val: Option<Value> = None;
        match entries.get(&p_context).map(|b| serde_json::from_slice::<Value>(b)) {
            Some(Ok(cv)) if cv.is_object() => {
                let ivs = crate::schema::validate("nf-context-manifest", &cv);
                for i in ivs.iter().take(6) {
                    issues.push(issue("NF-OTP-029", &format!("payload/context.json{}", if i.path == "$" { "" } else { &i.path[1..] }), format!("context.json 不满足 nf-context-manifest/1：{}", i.message), "重新 export；context.json 必须是已复核的 V6-48 上下文装配单"));
                }
                let rc = context_digest_recompute(&cv);
                m.insert("recomputed_context_digest".to_string(), json!(rc));
                let mc = manifest.get("context").cloned().unwrap_or(Value::Null);
                let cid = sv(&mc, "id").to_string();
                let cd = sv(&mc, "digest").to_string();
                if !cid.is_empty() { m.insert("context_id".to_string(), json!(cid)); }
                if !cd.is_empty() { m.insert("context_digest".to_string(), json!(cd)); }
                let want_cid = format!("ctx_{}", &rc[..16.min(rc.len())]);
                if sv(&cv, "context_digest") != rc {
                    issues.push(issue("NF-OTP-029", "$.context_digest", format!("context.json 的 context_digest 复算不符（声明 {}，复算 {rc}）：上下文被改", sv(&cv, "context_digest")), "重新 export；不要手改 context.json"));
                }
                if sv(&cv, "id") != want_cid {
                    issues.push(issue("NF-OTP-029", "$.context.id", format!("context.json 的 id 与 context_digest 不符（声明 {}，期望 {want_cid}）", sv(&cv, "id")), "重新 export"));
                }
                if cd != rc {
                    issues.push(issue("NF-OTP-029", "$.context.digest", format!("manifest.context.digest 与 context.json 复算不符（声明 {cd}，复算 {rc}）"), "重新 export"));
                }
                if cid != want_cid {
                    issues.push(issue("NF-OTP-029", "$.context.id", format!("manifest.context.id 不符（声明 {cid}，期望 {want_cid}）"), "重新 export"));
                }
                if sv(&cv, "call_id") != sv(&mc, "call_id") {
                    issues.push(issue("NF-OTP-029", "$.context.call_id", "manifest.context.call_id 与 context.json 不一致", "重新 export"));
                }
                let mt = manifest.get("task").cloned().unwrap_or(Value::Null);
                if sv(&cv, "task_id") != sv(&mt, "id") || sv(&cv, "task_digest") != sv(&mt, "digest") {
                    issues.push(issue("NF-OTP-029", "$.context.task_id", "context.json 的 task_id/task_digest 与包内 task 不一致（上下文属于另一份任务）", "对当前 task 重新 context assemble 后重新 export；拒绝混用上下文"));
                }
                if sv(&mc, "task_id") != sv(&mt, "id") || sv(&mc, "task_digest") != sv(&mt, "digest") {
                    issues.push(issue("NF-OTP-029", "$.context.task_id", "manifest.context.task_id/task_digest 与 manifest.task 不一致", "重新 export"));
                }
                // context.txt must equal exact context_text bytes
                match entries.get(&p_ctxtext) {
                    Some(tb) => {
                        let txt = sv(&cv, "context_text");
                        if tb.as_slice() != txt.as_bytes() {
                            issues.push(issue("NF-OTP-029", &p_ctxtext, format!("context.txt 字节与 context.json 的 context_text 不一致（{} vs {} 字节）", tb.len(), txt.len()), "重新 export；context.txt 必须是精确 context_text 的 UTF-8 字节"));
                        }
                    }
                    None => {}
                }
                if ivs.is_empty() && sv(&cv, "context_digest") == rc && sv(&cv, "id") == want_cid {
                    context_ok = true;
                    context_val = Some(cv);
                }
            }
            Some(Err(e)) => issues.push(issue("NF-OTP-029", "payload/context.json", format!("context.json 不是合法 JSON：{e}"), "重新 export")),
            _ => issues.push(issue("NF-OTP-029", "payload/context.json", "context.json 缺失或顶层不是对象", "重新 export；包必须带上下文装配单")),
        }
        // inputs bijection
        let inputs_arr = manifest.get("inputs").and_then(Value::as_array).cloned().unwrap_or_default();
        let mut input_paths: BTreeSet<String> = BTreeSet::new();
        let mut input_report: Vec<Value> = Vec::new();
        for (i, inp) in inputs_arr.iter().enumerate() {
            let name = sv(inp, "name").to_string();
            let path = sv(inp, "path").to_string();
            let d = sv(inp, "digest").to_string();
            let b = inp.get("bytes").and_then(Value::as_u64).unwrap_or(u64::MAX);
            let ok_listed = match listed.get(&path) {
                Some((fd, fb, role)) => role == "input" && fd == &d && *fb == b,
                None => false,
            };
            let ok_data = entries.get(&path).map(|data| data.len() as u64 == b && sha256_hex(data) == d).unwrap_or(false);
            let ok = ok_listed && ok_data;
            if !input_paths.insert(path.clone()) {
                issues.push(issue("NF-OTP-031", &format!("$.inputs[{i}].path"), format!("inputs 重复登记同一路径 {path}"), "重新 export；每个输入只登记一次"));
            }
            if !ok {
                issues.push(issue("NF-OTP-031", &format!("$.inputs[{i}]"), format!("输入 {name}（{path}）与 files 清单/实际字节摘要不一致或缺失"), "重新 export；inputs 必须与 role=input 的 files 条目及实际 sha256/bytes 一致"));
            }
            input_report.push(json!({"name": name, "path": path, "digest": d, "bytes": b, "ok": ok}));
        }
        for (path, (_, _, role)) in &listed {
            if role == "input" && !input_paths.contains(path) {
                issues.push(issue("NF-OTP-031", path, format!("files 中 role=input 的文件未在 inputs 登记：{path}"), "重新 export；inputs 必须覆盖且仅覆盖全部 role=input 文件"));
            }
        }
        m.insert("inputs_checked".to_string(), json!(inputs_arr.len()));
        m.insert("inputs".to_string(), Value::Array(input_report));

        if issues.is_empty() && task_ok && profile_ok && context_ok {
            if let (Some(t), Some(p), Some(c)) = (task_val, profile_val, context_val) {
                data = Some(PkgData { manifest: manifest.clone(), task: t, profile: p, context: c });
            }
        }
    }

    let ok = issues.is_empty() && data.is_some();
    m.insert("ok".to_string(), json!(ok));
    m.insert("issues".to_string(), Value::Array(issues));
    let d = dg(&Value::Object(m.clone()));
    m.insert("verify_digest".to_string(), json!(d));
    let report = Value::Object(m);
    if ok { (report, data) } else { (report, None) }
}

// ---------------------------------------------------------------- ops: inspect / verify / list

pub fn task_package_inspect_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-OTP-001", "task-package-inspect 请求必须是 JSON object"));
    }
    let root = opt_root(req)?;
    let (path, _source, display) = select_zip(req, root.as_deref())?;
    let bytes = read_package_file(&path)?;
    let entries_vec = read_zip_bytes(&bytes).map_err(|e| {
        let (code, msg, fix) = zip_error(&e);
        err(code, msg).with_fix(fix)
    })?;
    let mut entries: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    for e in entries_vec {
        entries.insert(e.name, e.data);
    }
    let mbytes = entries.get("manifest.json").map(|b| b.clone()).ok_or_else(|| err_at("NF-OTP-025", "manifest.json", "zip 内缺 manifest.json（不是 nf-offline-task-package/1 包）").with_fix("给 nf task-package export 生成的 zip"))?;
    let manifest: Value = serde_json::from_slice(&mbytes).map_err(|e| err_at("NF-OTP-025", "manifest.json", format!("manifest.json 不是合法 JSON：{e}")).with_fix("重新导出"))?;
    if !manifest.is_object() {
        return Err(err_at("NF-OTP-025", "manifest.json", "manifest.json 顶层必须是 JSON object").with_fix("重新导出"));
    }
    let pivs = crate::schema::validate(PACKAGE_SCHEMA_NAME, &manifest);
    if let Some(i) = pivs.first() {
        return Err(err_at("NF-OTP-026", &ipath(&i.path), format!("manifest.json 不满足 nf-offline-task-package/1：{}", i.message)).with_fix("按 app/schema/nf-offline-task-package.schema.json 修；用 nf task-package export 重新导出"));
    }
    let mut mm = manifest.as_object().cloned().unwrap_or_default();
    let declared = sv(&manifest, "package_digest").to_string();
    let pid = sv(&manifest, "package_id").to_string();
    mm.remove("package_digest");
    mm.remove("package_id");
    let recomputed = dg(&Value::Object(mm));
    if declared != recomputed {
        return Err(err_at("NF-OTP-021", "$.package_digest", format!("package_digest 复算不符（声明 {declared}，复算 {recomputed}）：manifest 被改/摘要伪造")).with_fix("不要手改 manifest.json；用原可信包或重新 export"));
    }
    let want_pid = format!("otp_{}", &recomputed[..16]);
    if pid != want_pid {
        return Err(err_at("NF-OTP-027", "$.package_id", format!("package_id 与 package_digest 不符（声明 {pid}，期望 {want_pid}）")));
    }
    if sv(&manifest, "version") != PACKAGE_VERSION {
        return Err(err_at("NF-OTP-032", "$.version", format!("不支持的包版本 {:?}（只支持 {PACKAGE_VERSION}）", sv(&manifest, "version"))));
    }
    let files_arr = manifest.get("files").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut roles: BTreeMap<String, String> = BTreeMap::new();
    for f in &files_arr {
        roles.insert(sv(f, "path").to_string(), sv(f, "role").to_string());
    }
    let mut listing: Vec<Value> = Vec::new();
    let mut total_bytes: u64 = 0;
    for (name, data) in &entries {
        let role: Option<String> = if name == "manifest.json" { Some("manifest".to_string()) } else { roles.get(name).cloned() };
        total_bytes = total_bytes.saturating_add(data.len() as u64);
        listing.push(json!({"path": name, "bytes": data.len() as u64, "role": role}));
    }
    let task = manifest.get("task").cloned().unwrap_or(Value::Null);
    let profile = manifest.get("profile").cloned().unwrap_or(Value::Null);
    let context = manifest.get("context").cloned().unwrap_or(Value::Null);
    let file_count = files_arr.len();
    let input_count = manifest.get("inputs").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
    let mut out = Map::new();
    out.insert("schema".to_string(), json!("nf-offline-task-package-inspect/1"));
    out.insert("ok".to_string(), json!(true));
    out.insert("zip_path".to_string(), json!(display));
    out.insert("zip_sha256".to_string(), json!(sha256_hex(&bytes)));
    out.insert("zip_bytes".to_string(), json!(bytes.len() as u64));
    out.insert("manifest".to_string(), manifest.clone());
    out.insert("summary".to_string(), json!({
        "package_id": pid,
        "package_digest": recomputed,
        "version": sv(&manifest, "version"),
        "created_at": sv(&manifest, "created_at"),
        "task_id": sv(&task, "id"),
        "task_digest": sv(&task, "digest"),
        "profile_id": sv(&profile, "id"),
        "profile_digest": sv(&profile, "digest"),
        "context_id": sv(&context, "id"),
        "context_call_id": sv(&context, "call_id"),
        "context_digest": sv(&context, "digest"),
        "file_count": file_count,
        "input_count": input_count,
        "total_bytes": total_bytes,
    }));
    out.insert("entries".to_string(), Value::Array(listing));
    let d = dg(&Value::Object(out.clone()));
    out.insert("inspect_digest".to_string(), json!(d));
    let report = Value::Object(out);
    self_check(INSPECT_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

pub fn task_package_verify_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-OTP-001", "task-package-verify 请求必须是 JSON object"));
    }
    let root = opt_root(req)?;
    let (path, source, display) = select_zip(req, root.as_deref())?;
    let bytes = read_package_file(&path)?;
    let (report, _data) = verify_package_bytes(source, &display, &bytes);
    self_check(VERIFY_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

fn list_zip_names(dir: &Path) -> Vec<String> {
    let mut names: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(dir) {
        for e in rd.flatten() {
            let name = e.file_name().to_string_lossy().into_owned();
            if name.starts_with('.') || !name.ends_with(".zip") {
                continue;
            }
            if e.path().is_file() {
                names.push(name);
            }
        }
    }
    names.sort();
    names
}

pub fn task_package_list_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-OTP-001", "task-package-list 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let mut packages: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for name in list_zip_names(&root.join(PACKAGES_DIR)) {
        let path = root.join(PACKAGES_DIR).join(&name);
        let rel = format!("{PACKAGES_DIR}/{name}");
        let bytes = match read_package_file(&path) {
            Ok(b) => b,
            Err(e) => {
                invalid.push(json!({"path": rel, "code": "NF-OTP-003", "message": e.message, "fix": "恢复该 zip 文件或删除损坏包；重新 export"}));
                continue;
            }
        };
        let (report, data) = verify_package_bytes("stored", &rel, &bytes);
        match data {
            Some(pkg) => {
                let mf = &pkg.manifest;
                let task = mf.get("task").cloned().unwrap_or(Value::Null);
                let context = mf.get("context").cloned().unwrap_or(Value::Null);
                let profile = mf.get("profile").cloned().unwrap_or(Value::Null);
                packages.push(json!({
                    "package_id": sv(mf, "package_id"),
                    "package_digest": sv(mf, "package_digest"),
                    "task_id": sv(&task, "id"),
                    "task_digest": sv(&task, "digest"),
                    "context_id": sv(&context, "id"),
                    "context_digest": sv(&context, "digest"),
                    "profile_id": sv(&profile, "id"),
                    "zip_path": rel,
                    "zip_sha256": sha256_hex(&bytes),
                    "zip_bytes": bytes.len() as u64,
                    "file_count": mf.get("files").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0),
                }));
            }
            None => {
                let first = report.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
                let code = sv(&first, "code");
                invalid.push(json!({"path": rel, "code": if code.is_empty() { "NF-OTP-020" } else { code }, "message": sv(&first, "message"), "fix": if sv(&first, "fix").is_empty() { "重新 export 该包" } else { sv(&first, "fix") }}));
            }
        }
    }
    let list_digest = dg(&json!({"packages": packages, "invalid": invalid}));
    let out = json!({"schema": "nf-offline-task-package-list/1", "count": packages.len(), "packages": packages, "invalid": invalid, "list_digest": list_digest});
    self_check(LIST_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

// ---------------------------------------------------------------- ops: export

pub fn task_package_export_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-OTP-001", "task-package-export 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let (by, at, reason) = write_gate(req, "task-package-export")?;
    let task_id = need_str(req, "task_id")?;
    let call_id = first_str(req, &["call_id", "context_call_id"])
        .ok_or_else(|| err_at("NF-OTP-001", "$.call_id", "缺必填字段 call_id（V6-48 context manifest 的 call_id）"))?;
    let root_str = normalize_slashes(&root);
    // 1) V6-45 task（复核；不改其语义）
    let task_show = crate::slot_task::slot_task_show_op(&json!({"root": root_str, "task_id": task_id}))
        .map_err(|e| err("NF-OTP-028", format!("读取/复核 V6-45 槽位任务失败（{}）：{}", e.code, e.message)).with_fix(e.fix))?;
    let show = task_show.1;
    if show.get("valid").and_then(Value::as_bool) != Some(true) {
        let first = show.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
        return Err(err_at("NF-OTP-028", "$.task_id", format!("V6-45 任务 {task_id} 复核不过：{}", sv(&first, "message"))).with_fix("用 nf slot-task show --root D --id st_… 复核任务；被改/无效任务不能导出"));
    }
    let task = show.get("task").cloned().ok_or_else(|| err_at("NF-OTP-028", "$.task_id", "任务复核报告缺 task"))?;
    let task_digest = sv(&show, "task_digest").to_string();
    if !hex64(&task_digest) || task_digest != sv(&task, "task_digest") || sv(&task, "id") != task_id || task_digest_recompute(&task) != task_digest {
        return Err(err_at("NF-OTP-028", "$.task_id", format!("V6-45 任务 {task_id} 复核结果不一致（id/task_digest 复算不符）；拒绝导出")));
    }
    // 2) V6-48 context manifest（复核；不改其语义）
    let ctx_show = crate::context_manifest::context_show_op(&json!({"root": root_str, "call_id": call_id}))
        .map_err(|e| err("NF-OTP-029", format!("读取/复核 V6-48 上下文清单失败（{}）：{}", e.code, e.message)).with_fix(e.fix))?;
    let ctx = ctx_show.1;
    let context_digest = sv(&ctx, "context_digest").to_string();
    if sv(&ctx, "task_id") != task_id || sv(&ctx, "task_digest") != task_digest {
        return Err(err_at("NF-OTP-029", "$.call_id", format!("上下文清单 {call_id} 属于另一份任务（manifest task_id={}, task_digest={}；当前 task_id={task_id}, task_digest={task_digest}）：拒绝混用", sv(&ctx, "task_id"), sv(&ctx, "task_digest"))).with_fix("对当前 task 重新 nf context assemble 生成新 call_id 后再导出"));
    }
    if !hex64(&context_digest) || context_digest_recompute(&ctx) != context_digest || sv(&ctx, "id") != format!("ctx_{}", &context_digest[..16]) {
        return Err(err_at("NF-OTP-029", "$.call_id", "上下文清单 context_digest/id 复算不符；拒绝导出"));
    }
    // 3) profile
    let profile = normalize_profile(req.get("profile"), &task)?;
    let profile_digest = sv(&profile, "profile_digest").to_string();
    let profile_id = sv(&profile, "id").to_string();
    // 4) inputs: explicit + task file refs
    let lim = crate::limits::limits();
    let mut used_names: BTreeSet<String> = BTreeSet::new();
    let mut inputs_out: Vec<Value> = Vec::new();
    let mut payload_files: Vec<(String, String, Vec<u8>)> = Vec::new();
    let mut seen_refs: BTreeSet<String> = BTreeSet::new();
    if let Some(iv) = req.get("inputs") {
        let arr = iv.as_array().ok_or_else(|| err_at("NF-OTP-001", "$.inputs", "inputs 必须是数组"))?;
        if arr.len() > 256 {
            return Err(err_at("NF-OTP-001", "$.inputs", "inputs 最多 256 个"));
        }
        for (i, it) in arr.iter().enumerate() {
            let rp = format!("$.inputs[{i}]");
            let (raw_path, explicit_name, explicit_ref) = match it {
                Value::String(s) => (s.trim().to_string(), None, None),
                Value::Object(o) => {
                    for k in o.keys() {
                        if !["path", "name", "ref"].contains(&k.as_str()) {
                            return Err(err_at("NF-OTP-001", &format!("{rp}.{k}"), format!("inputs[{i}] 不接受字段 {k}（只允许 path/name/ref）")));
                        }
                    }
                    let p = o.get("path").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).ok_or_else(|| err_at("NF-OTP-001", &format!("{rp}.path"), "inputs 项缺 path（源文件路径）"))?.to_string();
                    let n = o.get("name").and_then(Value::as_str).map(str::to_string);
                    let r = o.get("ref").and_then(Value::as_str).map(str::to_string);
                    (p, n, r)
                }
                _ => return Err(err_at("NF-OTP-001", &rp, "inputs 每项必须是路径字符串或 {path,name?,ref?} 对象")),
            };
            if raw_path.is_empty() {
                return Err(err_at("NF-OTP-012", &format!("{rp}.path"), "输入文件路径为空"));
            }
            let src = PathBuf::from(raw_path.replace('\\', "/"));
            let data = read_input_bytes(&src).map_err(|e| {
                if e.code == "NF-OTP-071" { e.at(format!("{rp}.path")) } else { err_at("NF-OTP-012", &format!("{rp}.path"), format!("显式输入 {raw_path} 不可用：{}", e.message)).with_fix("给存在的普通文件路径（--input FILE，可重复；不要给 zip 容器）；相对路径按当前工作目录解析") }
            })?;
            let name = match explicit_name {
                Some(n) => {
                    let nt = n.trim().to_string();
                    if !valid_input_name(&nt) {
                        return Err(err_at("NF-OTP-012", &format!("{rp}.name"), format!("输入名非法：{n:?}（需 ^[A-Za-z0-9][A-Za-z0-9._-]{{0,127}}$）")).with_fix("给 --input-name 一个安全名字（字母数字开头，只含字母数字 . _ -）"));
                    }
                    unique_name(nt, &mut used_names)
                }
                None => {
                    let base = src.file_name().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
                    if base.is_empty() {
                        return Err(err_at("NF-OTP-012", &format!("{rp}.path"), "输入文件没有可用文件名；给 inputs[i].name"));
                    }
                    unique_name(sanitize_name(&base), &mut used_names)
                }
            };
            let zpath = format!("payload/inputs/{name}");
            let d = sha256_hex(&data);
            let mut entry = Map::new();
            entry.insert("name".to_string(), json!(name));
            entry.insert("path".to_string(), json!(zpath));
            entry.insert("digest".to_string(), json!(d));
            entry.insert("bytes".to_string(), json!(data.len() as u64));
            if let Some(r) = explicit_ref {
                if !r.trim().is_empty() { entry.insert("ref".to_string(), json!(r.trim())); }
            }
            inputs_out.push(Value::Object(entry));
            payload_files.push((zpath, "input".to_string(), data));
        }
    }
    // auto-collect task file refs（root 相对；摘要必须与 ref 一致）
    for field in ["input_refs", "context_refs"] {
        if let Some(arr) = task.get(field).and_then(Value::as_array) {
            for r in arr {
                if sv(r, "kind") != "file" {
                    continue;
                }
                let id = sv(r, "id").trim().to_string();
                let digest = sv(r, "digest").to_string();
                if id.is_empty() || seen_refs.contains(&id) {
                    continue;
                }
                crate::fsutil::validate_rel_path(&id).map_err(|_| err_at("NF-OTP-012", &format!("$.{field}"), format!("任务 file ref id 必须是 root 内安全相对路径：{id:?}")))?;
                let src = root.join(&id);
                let data = read_input_bytes(&src).map_err(|e| err_at("NF-OTP-031", &format!("$.{field}"), format!("任务引用的输入文件 {id} 不可读：{}", e.message)).with_fix("把任务 file ref 指向的输入文件放回 root 相对路径（内容摘要一致）；或重建任务/删掉该 ref 后重新导出"))?;
                let actual = sha256_hex(&data);
                if actual != digest {
                    return Err(err_at("NF-OTP-031", &format!("$.{field}"), format!("任务引用的输入文件 {id} 摘要不符（ref {digest} ≠ 实际 {actual}）：输入已变，拒绝导出")).with_fix("恢复原输入文件（sha256 与任务 ref 一致）或刷新任务 file ref digest 后重新导出"));
                }
                let name = unique_name(sanitize_name(&id), &mut used_names);
                let zpath = format!("payload/inputs/{name}");
                inputs_out.push(json!({"name": name, "path": zpath, "digest": actual, "bytes": data.len() as u64, "ref": id}));
                payload_files.push((zpath, "input".to_string(), data));
                seen_refs.insert(id);
            }
        }
    }
    inputs_out.sort_by(|a, b| sv(a, "name").cmp(sv(b, "name")));
    // 5) payload fixed files
    let task_bytes = canonical_string_allow_float(&task).into_bytes();
    let profile_bytes = canonical_string_allow_float(&profile).into_bytes();
    let context_bytes = canonical_string_allow_float(&ctx).into_bytes();
    let context_text_bytes = sv(&ctx, "context_text").as_bytes().to_vec();
    payload_files.push(("payload/task.json".to_string(), "task".to_string(), task_bytes));
    payload_files.push(("payload/profile.json".to_string(), "profile".to_string(), profile_bytes));
    payload_files.push(("payload/context.json".to_string(), "context".to_string(), context_bytes));
    payload_files.push(("payload/context.txt".to_string(), "context_text".to_string(), context_text_bytes));
    payload_files.sort_by(|a, b| a.0.cmp(&b.0));
    let mut total: u64 = 0;
    for (p, _, data) in &payload_files {
        if data.len() as u64 > lim.zip_max_file_bytes {
            return Err(err_at("NF-OTP-023", "$.inputs", format!("payload 文件 {p} 大小 {} 超过单文件上限 {}", data.len(), lim.zip_max_file_bytes)));
        }
        total = total.saturating_add(data.len() as u64);
        if total > lim.zip_max_total_unpacked_bytes {
            return Err(err_at("NF-OTP-023", "$.inputs", format!("payload 解压总量超过上限 {}", lim.zip_max_total_unpacked_bytes)));
        }
    }
    if payload_files.len() as u64 + 1 > lim.zip_max_entries {
        return Err(err_at("NF-OTP-023", "$.inputs", format!("zip entry 数 {} 超过上限 {}", payload_files.len() + 1, lim.zip_max_entries)));
    }
    let mut files_arr: Vec<Value> = Vec::new();
    for (p, role, data) in &payload_files {
        files_arr.push(json!({"path": p, "digest": sha256_hex(data), "bytes": data.len() as u64, "role": role}));
    }
    // 6) manifest
    let payload_map = || json!({"task": "payload/task.json", "profile": "payload/profile.json", "context": "payload/context.json", "context_text": "payload/context.txt"});
    let mut task_summary = Map::new();
    task_summary.insert("id".to_string(), json!(task_id));
    task_summary.insert("digest".to_string(), json!(task_digest));
    if let Some(t) = task.get("title").and_then(Value::as_str) {
        if !t.is_empty() { task_summary.insert("title".to_string(), json!(t)); }
    }
    let mut manifest_map = Map::new();
    manifest_map.insert("schema".to_string(), json!("nf-offline-task-package/1"));
    manifest_map.insert("version".to_string(), json!(PACKAGE_VERSION));
    manifest_map.insert("created_at".to_string(), json!(at));
    manifest_map.insert("by".to_string(), json!(by));
    manifest_map.insert("task".to_string(), Value::Object(task_summary));
    manifest_map.insert("profile".to_string(), json!({"id": profile_id, "digest": profile_digest, "kind": sv(&profile, "kind"), "name": sv(&profile, "name")}));
    manifest_map.insert("context".to_string(), json!({"id": sv(&ctx, "id"), "call_id": call_id, "digest": context_digest, "task_id": task_id, "task_digest": task_digest, "token_budget": ctx.get("token_budget").cloned().unwrap_or(json!(0)), "tokens_used": ctx.get("tokens_used").cloned().unwrap_or(json!(0))}));
    manifest_map.insert("payload".to_string(), payload_map());
    manifest_map.insert("provider_needs".to_string(), task.get("provider_needs").cloned().unwrap_or(Value::Null));
    manifest_map.insert("inputs".to_string(), Value::Array(inputs_out.clone()));
    manifest_map.insert("files".to_string(), Value::Array(files_arr.clone()));
    let pkg_digest = dg(&Value::Object(manifest_map.clone()));
    let pkg_id = format!("otp_{}", &pkg_digest[..16]);
    manifest_map.insert("package_id".to_string(), json!(pkg_id));
    manifest_map.insert("package_digest".to_string(), json!(pkg_digest));
    let manifest = Value::Object(manifest_map);
    self_check(PACKAGE_SCHEMA_NAME, &manifest)?;
    // 7) deterministic zip
    let mut zip_entries: Vec<(String, Vec<u8>)> = Vec::new();
    zip_entries.push(("manifest.json".to_string(), canonical_string_allow_float(&manifest).into_bytes()));
    for (p, _, data) in &payload_files {
        zip_entries.push((p.clone(), data.clone()));
    }
    zip_entries.sort_by(|a, b| a.0.cmp(&b.0));
    let zb = zip_bytes(&zip_entries).map_err(|e| err("NF-OTP-010", format!("写 zip 失败：{}", e.message)))?;
    let zip_sha = sha256_hex(&zb);
    // 8) target path
    let raw_out = first_str(req, &["out"]);
    let (out_path, zip_display) = match raw_out {
        Some(o) => {
            let p = PathBuf::from(o.replace('\\', "/"));
            let disp = display_out_path(&root, &p);
            (p, disp)
        }
        None => {
            let p = root.join(PACKAGES_DIR).join(format!("{pkg_id}.zip"));
            (p.clone(), format!("{PACKAGES_DIR}/{pkg_id}.zip"))
        }
    };
    if out_path.is_dir() {
        return Err(err_at("NF-OTP-010", "$.out", format!("导出目标是目录：{}", out_path.display())).with_fix("--out 给 .zip 文件路径（或省略，默认 <root>/task-packages/<package_id>.zip）"));
    }
    let mut already = false;
    if out_path.is_file() {
        let existing = fs::read(&out_path).map_err(|e| err("NF-OTP-010", format!("读取已存在导出目标失败（{}）：{e}", out_path.display())))?;
        if sha256_hex(&existing) == zip_sha {
            already = true;
        } else {
            return Err(err_at("NF-OTP-011", "$.out", format!("导出目标 {} 已存在且内容不同（已有 zip_sha256 {} ≠ 本次 {zip_sha}）：拒绝覆盖已有包", out_path.display(), sha256_hex(&existing))).with_fix("换一个新的 --out 文件路径（或省略用默认 <root>/task-packages/<package_id>.zip）；不要覆盖/改写已有包"));
        }
    }
    if !already {
        atomic_write(&out_path, &zb, "NF-OTP-010").map_err(|e| e.at("$.out"))?;
    }
    // 9) receipt
    let mut out = Map::new();
    out.insert("schema".to_string(), json!("nf-offline-task-package-export/1"));
    out.insert("package_id".to_string(), json!(pkg_id));
    out.insert("package_digest".to_string(), json!(pkg_digest));
    out.insert("task_id".to_string(), json!(task_id));
    out.insert("task_digest".to_string(), json!(task_digest));
    out.insert("context_id".to_string(), json!(sv(&ctx, "id")));
    out.insert("context_digest".to_string(), json!(context_digest));
    out.insert("profile_id".to_string(), json!(profile_id));
    out.insert("profile_digest".to_string(), json!(profile_digest));
    out.insert("file_count".to_string(), json!(files_arr.len()));
    out.insert("input_count".to_string(), json!(inputs_out.len()));
    out.insert("zip_path".to_string(), json!(zip_display));
    out.insert("zip_sha256".to_string(), json!(zip_sha));
    out.insert("zip_bytes".to_string(), json!(zb.len() as u64));
    out.insert("already".to_string(), json!(already));
    out.insert("manifest".to_string(), manifest);
    out.insert("at".to_string(), json!(at));
    out.insert("by".to_string(), json!(by));
    out.insert("reason".to_string(), json!(reason));
    let d = dg(&Value::Object(out.clone()));
    out.insert("export_digest".to_string(), json!(d));
    let receipt = Value::Object(out);
    self_check(EXPORT_SCHEMA_NAME, &receipt)?;
    Ok((0, receipt))
}

// ---------------------------------------------------------------- result verify helpers

fn verify_result_value(rec: &Value, stored: bool, root: Option<&Path>, filename_id: Option<&str>) -> Value {
    let mut issues: Vec<Value> = Vec::new();
    let ivs = crate::schema::validate(RESULT_SCHEMA_NAME, rec);
    for i in ivs.iter().take(8) {
        issues.push(issue("NF-OTP-040", &ipath(&i.path), format!("nf-task-result/1 不合法：{}", i.message), "按 app/schema/nf-task-result.schema.json 修 result；或让外部 runner 重新生成"));
    }
    let mut result_id = sv(rec, "id").to_string();
    if result_id.is_empty() {
        if let Some(f) = filename_id {
            result_id = f.to_string();
        }
    }
    let declared_digest = sv(rec, "result_digest").to_string();
    let recomputed = result_digest_of(rec);
    let out = rec.get("output").cloned().unwrap_or(Value::Null);
    let out_digest = dg(&out);
    let declared_out = sv(rec, "output_digest").to_string();
    let status = sv(rec, "status").to_string();
    let hc = rec.get("human_confirm").cloned().unwrap_or(Value::Null);
    let mut human_confirmed = false;
    let mut confirmation_path: Option<String> = None;
    let mut confirm_digest: Option<String> = None;
    let mut recomputed_confirm: Option<String> = None;
    if declared_digest != recomputed {
        issues.push(issue("NF-OTP-041", "$.result_digest", format!("result_digest 复算不符（声明 {declared_digest}，复算 {recomputed}）：result 被改/摘要伪造"), "不要手改 task-results/*.json；重新从外部 result 导入或用原可信 result"));
    }
    let want_id = format!("otr_{}", &recomputed[..16.min(recomputed.len())]);
    if result_id != want_id {
        issues.push(issue("NF-OTP-041", "$.id", format!("result.id 与 result_digest 不符（声明 {result_id}，期望 {want_id}）"), "不要手改 task-results/*.json；result_id=otr_<result_digest[:16]>"));
    }
    if let Some(fid) = filename_id {
        if fid != result_id {
            issues.push(issue("NF-OTP-048", "$.id", format!("文件名 {fid}.json 与 result.id {result_id} 不符（被改名/移动）"), "恢复原文件名 <result_id>.json；不要手改 task-results"));
        }
    }
    if declared_out != out_digest {
        issues.push(issue("NF-OTP-043", "$.output_digest", format!("output_digest 复算不符（声明 {declared_out}，复算 {out_digest}）：output 被改"), "不要手改 task-results/*.json；重新导入原 result"));
    }
    if !stored {
        if status == "confirmed" || !hc.is_null() {
            issues.push(issue("NF-OTP-050", "$.human_confirm", "内联 result 不能是 confirmed 或带 human_confirm（机器结果不能自确认；人确认只走独立 task-package-confirm）", "外部 result 用 status=completed|pending_confirmation + human_confirm=null"));
        }
    } else {
        match status.as_str() {
            "pending_confirmation" => {
                if !hc.is_null() {
                    issues.push(issue("NF-OTP-050", "$.human_confirm", "status=pending_confirmation 但 human_confirm 非空：机器结果不能自确认", "未确认 result 必须 human_confirm=null；确认只走 task-package-confirm"));
                }
                if let Some(r) = root {
                    let cp = r.join(CONFIRMATIONS_DIR).join(format!("{result_id}.json"));
                    if cp.is_file() {
                        issues.push(issue("NF-OTP-051", "$.status", "status=pending_confirmation 但存在独立确认记录 task-confirmations/<id>.json（状态矛盾/未完成确认）", "重新执行 nf task-package confirm 完成确认，或恢复一致的结果/确认记录；不要手改"));
                    }
                }
            }
            "confirmed" => {
                human_confirmed = true;
                confirmation_path = Some(format!("{CONFIRMATIONS_DIR}/{result_id}.json"));
                match hc.as_object() {
                    None => issues.push(issue("NF-OTP-051", "$.human_confirm", "status=confirmed 但 human_confirm 缺失/非对象", "用 nf task-package confirm 重新完成显式确认；不要手改")),
                    Some(hco) => {
                        confirm_digest = hco.get("confirm_digest").and_then(Value::as_str).map(str::to_string);
                        if let Some(r) = root {
                            let cp = r.join(CONFIRMATIONS_DIR).join(format!("{result_id}.json"));
                            let cval: Option<Value> = fs::read(&cp).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok());
                            match cval {
                                None => issues.push(issue("NF-OTP-051", "$.human_confirm", format!("status=confirmed 但独立确认记录 {CONFIRMATIONS_DIR}/{result_id}.json 缺失/坏 JSON"), "恢复该确认记录或重新执行显式 nf task-package confirm；人的确认不可伪造")),
                                Some(c) => {
                                    for i in crate::schema::validate(CONFIRM_SCHEMA_NAME, &c).iter().take(4) {
                                        issues.push(issue("NF-OTP-051", "$.confirmation", format!("确认记录不合法：{}", i.message), "恢复/重新执行 nf task-package confirm；不要手改确认记录"));
                                    }
                                    let rc = confirmation_digest_of(&c);
                                    recomputed_confirm = Some(rc.clone());
                                    if sv(&c, "confirm_digest") != rc {
                                        issues.push(issue("NF-OTP-051", "$.confirm_digest", format!("确认记录 confirm_digest 复算不符（声明 {}，复算 {rc}）", sv(&c, "confirm_digest")), "恢复原确认记录；不要手改 task-confirmations"));
                                    }
                                    if sv(&c, "result_id") != result_id || sv(&c, "result_digest") != declared_digest || declared_digest != recomputed {
                                        issues.push(issue("NF-OTP-051", "$.confirmation", "确认记录的 result_id/result_digest 与结果不符", "恢复与结果绑定的原确认记录；不要手改"));
                                    }
                                    if sv(&c, "package_id") != sv(rec, "package_id") || sv(&c, "package_digest") != sv(rec, "package_digest") {
                                        issues.push(issue("NF-OTP-051", "$.confirmation", "确认记录的 package_id/package_digest 与结果不符", "恢复与结果绑定的原确认记录；不要手改"));
                                    }
                                    for (ck, hk) in [("confirmed_by", "confirmed_by"), ("at", "at"), ("reason", "reason"), ("confirm_digest", "confirm_digest")] {
                                        if sv(&c, ck) != hco.get(hk).and_then(Value::as_str).unwrap_or("") {
                                            issues.push(issue("NF-OTP-051", &format!("$.human_confirm.{hk}"), format!("human_confirm.{hk} 与独立确认记录不一致（被改）"), "恢复原结果/确认记录；不要手改 task-results/*.json"));
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            "completed" => {
                if stored {
                    issues.push(issue("NF-OTP-048", "$.status", "存储态 status 不能是 completed（import 必须归一为 pending_confirmation 或 confirmed）", "删除手工放入的结果并用 nf task-package import-result 重新导入"));
                } else if !hc.is_null() {
                    issues.push(issue("NF-OTP-050", "$.human_confirm", "机器 result 的 human_confirm 必须为 null", "外部 runner 输出 human_confirm=null；人的确认只由 task-package-confirm 设置"));
                }
            }
            _ => {}
        }
    }
    let ok = issues.is_empty();
    let mut m = Map::new();
    m.insert("schema".to_string(), json!("nf-task-result-verify/1"));
    m.insert("ok".to_string(), json!(ok));
    m.insert("source".to_string(), json!(if stored { "stored" } else { "inline" }));
    m.insert("result_id".to_string(), if result_id.is_empty() { Value::Null } else { json!(result_id) });
    m.insert("result_digest".to_string(), opt_json(&declared_digest));
    m.insert("recomputed_result_digest".to_string(), json!(recomputed));
    m.insert("output_digest".to_string(), opt_json(&declared_out));
    m.insert("recomputed_output_digest".to_string(), json!(out_digest));
    m.insert("status".to_string(), opt_json(&status));
    m.insert("human_confirmed".to_string(), json!(human_confirmed));
    m.insert("confirmation_path".to_string(), match &confirmation_path { Some(s) => json!(s), None => Value::Null });
    m.insert("confirm_digest".to_string(), match &confirm_digest { Some(s) => json!(s), None => Value::Null });
    m.insert("recomputed_confirm_digest".to_string(), match &recomputed_confirm { Some(s) => json!(s), None => Value::Null });
    m.insert("issues".to_string(), Value::Array(issues));
    let d = dg(&Value::Object(m.clone()));
    m.insert("verify_digest".to_string(), json!(d));
    Value::Object(m)
}

fn load_stored_result(root: &Path, result_id: &str) -> Result<Value, CoreError> {
    if !valid_result_id(result_id) {
        return Err(err_at("NF-OTP-046", "$.result_id", format!("result_id 非法：{result_id:?}（应为 otr_<16 位小写 hex>）")).with_fix("用 nf task-package result-list --root D 查看已导入结果 id"));
    }
    let rel = format!("{RESULTS_DIR}/{result_id}.json");
    let p = root.join(RESULTS_DIR).join(format!("{result_id}.json"));
    if !p.is_file() {
        return Err(err_at("NF-OTP-046", "$.result_id", format!("结果 {result_id} 不存在（{rel} 未找到）；先用 nf task-package import-result 导入外部 result")).with_fix("用 nf task-package result-list 查已导入结果；或 nf task-package import-result --zip … --result-file … --confirm --reason … 先导入"));
    }
    let bytes = fs::read(&p).map_err(|e| err_at("NF-OTP-048", "$.result_id", format!("读取结果失败（{rel}）：{e}")))?;
    let rec: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-OTP-048", "$.result_id", format!("结果 {result_id} 不是合法 JSON（被改/损坏）：{e}")).with_fix("不要手改 task-results/*.json；重新 import 原结果"))?;
    let report = verify_result_value(&rec, true, Some(root), Some(result_id));
    if report.get("ok").and_then(Value::as_bool) != Some(true) {
        let first = report.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
        return Err(err_at("NF-OTP-048", if sv(&first, "path").is_empty() { "$" } else { sv(&first, "path") }, format!("结果 {result_id} 复核不过：{}", sv(&first, "message"))).with_fix("查看 nf task-package result-verify --root D --result-id … 的 issues；不要手改 task-results/*.json；重新导入原 result 或恢复确认记录"));
    }
    self_check(RESULT_SCHEMA_NAME, &rec)?;
    Ok(rec)
}

// ---------------------------------------------------------------- ops: run-result / import-result / confirm / result read

pub fn task_package_run_result_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-OTP-001", "task-package-run-result 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let run_id = need_str(req, "run_id")?;
    let (path, source, display) = select_zip(req, Some(&root))?;
    let bytes = read_package_file(&path)?;
    let (report, data) = verify_package_bytes(source, &display, &bytes);
    let Some(pkg) = data else {
        let first = report.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
        let mut e = CoreError::new(if sv(&first, "code").is_empty() { "NF-OTP-020" } else { sv(&first, "code") }).with_message(format!("包复核不过，不能生成 result：{}", sv(&first, "message")));
        if !sv(&first, "fix").is_empty() { e = e.with_fix(sv(&first, "fix").to_string()); }
        if !sv(&first, "path").is_empty() { e = e.at(sv(&first, "path").to_string()); }
        return Err(e);
    };
    let root_str = normalize_slashes(&root);
    let run_res = crate::local_model::local_model_show_op(&json!({"root": root_str, "run_id": run_id}))
        .map_err(|e| err("NF-OTP-044", format!("读取/复核 V6-51 运行记录失败（{}）：{}", e.code, e.message)).with_fix(e.fix))?;
    let run = run_res.1;
    let mt = pkg.manifest.get("task").cloned().unwrap_or(Value::Null);
    let mc = pkg.manifest.get("context").cloned().unwrap_or(Value::Null);
    if sv(&run, "status") != "accepted" {
        return Err(err_at("NF-OTP-044", "$.run_id", format!("运行记录 {run_id} status={} 不是 accepted；不能作为 result 输出", sv(&run, "status"))));
    }
    if sv(&run, "task_id") != sv(&mt, "id") || sv(&run, "task_digest") != sv(&mt, "digest") {
        return Err(err_at("NF-OTP-042", "$.run_id", format!("运行记录 {run_id} 不是这份任务的结果（task_id/task_digest 与包不一致）")).with_fix("用为该任务/包生成的 local-run，或重新 nf local-model run"));
    }
    if sv(&run, "context_digest") != sv(&mc, "digest") {
        return Err(err_at("NF-OTP-042", "$.run_id", format!("运行记录 {run_id} 的 context_digest 与包上下文摘要不一致（上下文不是包内这份）；拒绝生成 result"))            .with_fix(format!("对包内上下文（call_id={}）重新 assemble 并运行本地模型", sv(&mc, "call_id"))));
    }
    let output = run.get("output").cloned().unwrap_or(Value::Null);
    let sub_res = crate::slot_task::slot_task_submit_op(&json!({"task": pkg.task, "output": output}))
        .map_err(|e| err("NF-OTP-044", format!("输出校验执行失败（{}）：{}", e.code, e.message)).with_fix(e.fix))?;
    let sub = sub_res.1;
    if sv(&sub, "status") != "accepted" {
        let first = sub.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
        return Err(err_at("NF-OTP-044", "$.output", format!("output 未通过任务 output_schema/constraints/acceptance：{}", sv(&first, "message"))).with_fix(if sv(&first, "fix").is_empty() { "按任务 output_schema 修输出后重新运行".to_string() } else { sv(&first, "fix").to_string() }));
    }
    let (cissues, _) = crate::constraint_pack::evaluate_attached(&root, &pkg.task, &output);
    if let Some(first) = cissues.first() {
        return Err(err_at("NF-OTP-044", if sv(first, "path").is_empty() { "$.output" } else { sv(first, "path") }, format!("output 违反挂接约束包：{}", sv(first, "message"))).with_fix(if sv(first, "fix").is_empty() { "按约束包规则修输出".to_string() } else { sv(first, "fix").to_string() }));
    }
    let output_digest = dg(&output);
    if sv(&run, "output_digest") != output_digest {
        return Err(err_at("NF-OTP-043", "$.output_digest", format!("运行记录 output_digest 与 output 复算不符（声明 {}，复算 {output_digest}）", sv(&run, "output_digest"))));
    }
    let mut usage = Map::new();
    if let Some(uo) = run.get("usage").and_then(Value::as_object) {
        for k in ["input_tokens", "output_tokens", "total_tokens", "context_chars", "output_chars", "cost_micros"] {
            if let Some(n) = uo.get(k).and_then(Value::as_u64) { usage.insert(k.to_string(), json!(n)); }
        }
    }
    if usage.is_empty() {
        usage.insert("note".to_string(), json!(format!("v6-51 local-run {run_id}")));
    }
    let mut r = Map::new();
    r.insert("schema".to_string(), json!("nf-task-result/1"));
    r.insert("package_id".to_string(), pkg.manifest.get("package_id").cloned().unwrap_or(Value::Null));
    r.insert("package_digest".to_string(), pkg.manifest.get("package_digest").cloned().unwrap_or(Value::Null));
    r.insert("task_id".to_string(), mt.get("id").cloned().unwrap_or(Value::Null));
    r.insert("task_digest".to_string(), mt.get("digest").cloned().unwrap_or(Value::Null));
    r.insert("context_id".to_string(), mc.get("id").cloned().unwrap_or(Value::Null));
    r.insert("context_digest".to_string(), mc.get("digest").cloned().unwrap_or(Value::Null));
    r.insert("output".to_string(), output);
    r.insert("output_digest".to_string(), json!(output_digest));
    r.insert("provider".to_string(), json!(sv(&run, "provider_id")));
    r.insert("model".to_string(), json!(sv(&run, "model")));
    r.insert("usage".to_string(), Value::Object(usage));
    r.insert("execution".to_string(), json!({"run_id": sv(&run, "run_id"), "run_digest": sv(&run, "run_digest"), "at": sv(&run, "at"), "source": "local-run"}));
    // digest excludes id/status/human_confirm/result_digest
    let rd = result_digest_of(&Value::Object(r.clone()));
    let rid = format!("otr_{}", &rd[..16]);
    r.insert("id".to_string(), json!(rid));
    r.insert("status".to_string(), json!("completed"));
    r.insert("human_confirm".to_string(), Value::Null);
    r.insert("result_digest".to_string(), json!(rd));
    let result = Value::Object(r);
    self_check(RESULT_SCHEMA_NAME, &result)?;
    Ok((0, result))
}

fn build_import_receipt(stored: &Value, pkg: &PkgData, already: bool, rel: &str) -> Value {
    let mf = &pkg.manifest;
    let status = sv(stored, "status").to_string();
    let human_confirmed = status == "confirmed";
    let hc = stored.get("human_confirm").cloned().unwrap_or(Value::Null);
    let mut m = Map::new();
    m.insert("schema".to_string(), json!("nf-task-result-import/1"));
    m.insert("accepted".to_string(), json!(true));
    m.insert("already".to_string(), json!(already));
    m.insert("result_id".to_string(), json!(sv(stored, "id")));
    m.insert("result_digest".to_string(), json!(sv(stored, "result_digest")));
    m.insert("output_digest".to_string(), json!(sv(stored, "output_digest")));
    m.insert("package_id".to_string(), json!(sv(mf, "package_id")));
    m.insert("package_digest".to_string(), json!(sv(mf, "package_digest")));
    m.insert("task_id".to_string(), json!(sv(mf.get("task").unwrap_or(&Value::Null), "id")));
    m.insert("task_digest".to_string(), json!(sv(mf.get("task").unwrap_or(&Value::Null), "digest")));
    m.insert("context_id".to_string(), json!(sv(mf.get("context").unwrap_or(&Value::Null), "id")));
    m.insert("context_digest".to_string(), json!(sv(mf.get("context").unwrap_or(&Value::Null), "digest")));
    m.insert("status".to_string(), json!(status));
    m.insert("human_confirmed".to_string(), json!(human_confirmed));
    m.insert("human_confirm".to_string(), hc);
    m.insert("result_path".to_string(), json!(rel));
    let d = dg(&Value::Object(m.clone()));
    m.insert("import_digest".to_string(), json!(d));
    Value::Object(m)
}

pub fn task_package_import_result_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-OTP-001", "task-package-import-result 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let _gate = write_gate(req, "task-package-import-result")?;
    let (path, source, display) = select_zip(req, Some(&root))?;
    let bytes = read_package_file(&path)?;
    let (report, data) = verify_package_bytes(source, &display, &bytes);
    let Some(pkg) = data else {
        let first = report.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
        let mut e = CoreError::new(if sv(&first, "code").is_empty() { "NF-OTP-020" } else { sv(&first, "code") }).with_message(format!("离线任务包复核不过，拒收 result（零写）：{}", sv(&first, "message")));
        e = e.with_fix(if sv(&first, "fix").is_empty() { "重新获取可信的离线任务包 zip（摘要必须与 manifest 一致）后再导入".to_string() } else { sv(&first, "fix").to_string() });
        if !sv(&first, "path").is_empty() { e = e.at(sv(&first, "path").to_string()); }
        return Err(e);
    };
    // result payload
    let result_val: Value = if let Some(r) = req.get("result") {
        r.clone()
    } else if let Some(rf) = first_str(req, &["result_file"]) {
        let p = PathBuf::from(rf.replace('\\', "/"));
        let lim = crate::limits::limits();
        let md = fs::metadata(&p).map_err(|e| err_at("NF-OTP-040", "$.result_file", format!("result 文件读不到（{rf}）：{e}")).with_fix("给外部 runner 写出的 nf-task-result/1 JSON 文件（--result-file FILE，或 - 从 stdin 读）"))?;
        if !md.is_file() { return Err(err_at("NF-OTP-040", "$.result_file", format!("result 路径不是普通文件：{rf}"))); }
        if md.len() > lim.json_max_bytes { return Err(err_at("NF-OTP-040", "$.result_file", format!("result 文件 {} 字节超过 JSON 上限 {}", md.len(), lim.json_max_bytes))); }
        let raw = fs::read(&p).map_err(|e| err_at("NF-OTP-040", "$.result_file", format!("读取 result 文件失败（{rf}）：{e}")))?;
        serde_json::from_slice::<Value>(&raw).map_err(|e| err_at("NF-OTP-040", "$.result_file", format!("result 文件不是合法 JSON：{e}")).with_fix("外部 runner 必须输出单个 nf-task-result/1 JSON 对象；重新生成/传输"))?
    } else {
        return Err(err_at("NF-OTP-001", "$.result", "缺必填字段 result（nf-task-result/1 对象）或 result_file（JSON 文件路径）"));
    };
    if !result_val.is_object() {
        return Err(err_at("NF-OTP-040", "$.result", "result 顶层必须是 JSON object"));
    }
    let rvis = crate::schema::validate(RESULT_SCHEMA_NAME, &result_val);
    if let Some(i) = rvis.first() {
        return Err(err_at("NF-OTP-040", &ipath(&i.path), format!("result 不满足 nf-task-result/1：{}（零写）", i.message)).with_fix("按 app/schema/nf-task-result.schema.json 修 result；或让外部 runner 用正确的 schema 重新生成"));
    }
    let status = sv(&result_val, "status");
    let hc = result_val.get("human_confirm").cloned().unwrap_or(Value::Null);
    if status == "confirmed" || !hc.is_null() {
        return Err(err_at("NF-OTP-050", "$.human_confirm", "机器/任务 result 不能自带 status=confirmed 或非空 human_confirm；人的确认只能由独立的显式 task-package-confirm 写入（拒收，零写）").with_fix("外部 runner 输出 status=completed|pending_confirmation 且 human_confirm=null；导回后由人显式执行 nf task-package confirm --root D --result-id otr_… --by <人> --reason <原因> --confirm"));
    }
    let recomputed = result_digest_of(&result_val);
    let declared = sv(&result_val, "result_digest");
    if declared != recomputed {
        return Err(err_at("NF-OTP-041", "$.result_digest", format!("result_digest 复算不符（声明 {declared}，复算 {recomputed}）：result 被改/摘要伪造（拒收，零写）")).with_fix("不要改 result；让外部 runner 用规范 result_digest=sha256(canonical(result 去掉 id/result_digest/status/human_confirm)) 重新输出"));
    }
    let rid = sv(&result_val, "id");
    let want_rid = format!("otr_{}", &recomputed[..16]);
    if rid != want_rid {
        return Err(err_at("NF-OTP-041", "$.id", format!("result.id 与 result_digest 不符（声明 {rid}，期望 {want_rid}）（拒收，零写）")));
    }
    // package / task / context binding
    let mt = pkg.manifest.get("task").cloned().unwrap_or(Value::Null);
    let mc = pkg.manifest.get("context").cloned().unwrap_or(Value::Null);
    let checks: [(&str, &str, String); 6] = [
        ("package_id", sv(&result_val, "package_id"), sv(&pkg.manifest, "package_id").to_string()),
        ("package_digest", sv(&result_val, "package_digest"), sv(&pkg.manifest, "package_digest").to_string()),
        ("task_id", sv(&result_val, "task_id"), sv(&mt, "id").to_string()),
        ("task_digest", sv(&result_val, "task_digest"), sv(&mt, "digest").to_string()),
        ("context_id", sv(&result_val, "context_id"), sv(&mc, "id").to_string()),
        ("context_digest", sv(&result_val, "context_digest"), sv(&mc, "digest").to_string()),
    ];
    for (field, got, want) in checks {
        if got != want {
            return Err(err_at("NF-OTP-042", &format!("$.{field}"), format!("result 与包不匹配：{field} 声明 {got:?}，包为 {want:?}（错包/错任务/错上下文，拒收零写）")).with_fix("用与 result 同一 package_digest/task_digest/context_digest 的离线任务包导回；不要改 result 摘要"));
        }
    }
    let out = result_val.get("output").cloned().unwrap_or(Value::Null);
    let od = dg(&out);
    if sv(&result_val, "output_digest") != od {
        return Err(err_at("NF-OTP-043", "$.output_digest", format!("output_digest 与 output 复算不符（声明 {}，复算 {od}）：输出被改（拒收，零写）", sv(&result_val, "output_digest"))).with_fix("外部 runner 的 output_digest 必须等于 sha256(canonical(output))；重新生成 result"));
    }
    // output schema / constraints / acceptance (V6-45 submit semantics) + V6-49 attached packs
    let sub_res = crate::slot_task::slot_task_submit_op(&json!({"task": pkg.task, "output": out}))
        .map_err(|e| err("NF-OTP-044", format!("输出校验执行失败（{}）：{}（拒收，零写）", e.code, e.message)).with_fix(e.fix))?;
    let sub = sub_res.1;
    if sv(&sub, "status") != "accepted" {
        let first = sub.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
        return Err(err_at("NF-OTP-044", if sv(&first, "path").is_empty() { "$.output" } else { sv(&first, "path") }, format!("output 未通过槽位任务 output_schema/constraints/acceptance：{}（拒收，零写）", sv(&first, "message"))).with_fix(if sv(&first, "fix").is_empty() { "按 nf-slot-task 的 output_schema/constraints/acceptance 修 output 后重新运行".to_string() } else { sv(&first, "fix").to_string() }));
    }
    let (cissues, _) = crate::constraint_pack::evaluate_attached(&root, &pkg.task, &out);
    if let Some(first) = cissues.first() {
        return Err(err_at("NF-OTP-044", if sv(first, "path").is_empty() { "$.output" } else { sv(first, "path") }, format!("output 违反挂接约束包：{}（拒收，零写）", sv(first, "message"))).with_fix(if sv(first, "fix").is_empty() { "按 task.constraint_packs 的规则修 output".to_string() } else { sv(first, "fix").to_string() }));
    }
    // normalize stored state: pending_confirmation (never auto-confirmed)
    let mut stored = result_val.clone();
    if let Some(so) = stored.as_object_mut() {
        so.insert("status".to_string(), json!("pending_confirmation"));
        so.insert("human_confirm".to_string(), Value::Null);
    }
    self_check(RESULT_SCHEMA_NAME, &stored)?;
    let rid_s = sv(&stored, "id").to_string();
    let rel = format!("{RESULTS_DIR}/{rid_s}.json");
    let result_path = root.join(RESULTS_DIR).join(format!("{rid_s}.json"));
    let mut already = false;
    let receipt_stored: Value;
    if result_path.is_file() {
        let existing_bytes = fs::read(&result_path).map_err(|e| err("NF-OTP-045", format!("读取已存在结果失败（{rel}）：{e}")).with_fix("检查 <root>/task-results 权限/文件"))?;
        let existing: Value = serde_json::from_slice(&existing_bytes).map_err(|_| err("NF-OTP-045", format!("已存在 {rel} 但不是合法 JSON（损坏）；拒绝覆盖（人的确认/旧结果不能丢）")).with_fix("用 nf task-package result-verify 查看问题；恢复原结果文件，不要直接覆盖"))?;
        let rep = verify_result_value(&existing, true, Some(&root), Some(&rid_s));
        if rep.get("ok").and_then(Value::as_bool) != Some(true) {
            let first = rep.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
            return Err(err("NF-OTP-045", format!("已存在 {rel} 但复核不过（被改/损坏/状态不一致）：拒绝覆盖；{}", sv(&first, "message"))).with_fix("用 nf task-package result-verify --root D --result-id … 查看 issues；恢复原结果/确认记录或换目的 root"));
        }
        if sv(&existing, "result_digest") != recomputed {
            return Err(err("NF-OTP-045", format!("已存在同 result_id 的结果但 result_digest 不同（声明 {} ≠ 本次 {recomputed}）：拒绝覆盖；人的确认/旧结果永久保留", sv(&existing, "result_digest"))).with_fix("换目的 root 或使用原结果；不要覆盖已有结果"));
        }
        already = true;
        // existing may be confirmed: permanent, do NOT downgrade
        receipt_stored = existing;
    } else {
        atomic_write(&result_path, canonical_string_allow_float(&stored).as_bytes(), "NF-OTP-045").map_err(|e| e.at("$.root"))?;
        receipt_stored = stored.clone();
    }
    let receipt = build_import_receipt(&receipt_stored, &pkg, already, &rel);
    self_check(IMPORT_SCHEMA_NAME, &receipt)?;
    Ok((0, receipt))
}

fn build_confirm_receipt(rec: &Value, already: bool) -> Value {
    let rid = sv(rec, "id").to_string();
    let hc = rec.get("human_confirm").cloned().unwrap_or(Value::Null);
    let mut m = Map::new();
    m.insert("schema".to_string(), json!("nf-task-confirm-receipt/1"));
    m.insert("already".to_string(), json!(already));
    m.insert("result_id".to_string(), json!(rid));
    m.insert("result_digest".to_string(), json!(sv(rec, "result_digest")));
    m.insert("status".to_string(), json!("confirmed"));
    m.insert("human_confirm".to_string(), hc);
    m.insert("confirmation_path".to_string(), json!(format!("{CONFIRMATIONS_DIR}/{}.json", sv(rec, "id"))));
    let d = dg(&Value::Object(m.clone()));
    m.insert("receipt_digest".to_string(), json!(d));
    Value::Object(m)
}

pub fn task_package_confirm_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-OTP-001", "task-package-confirm 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let result_id = first_str(req, &["result_id", "id"])
        .ok_or_else(|| err_at("NF-OTP-001", "$.result_id", "缺必填字段 result_id（otr_<16hex>，已导入的待确认结果）"))?;
    let confirm = req.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm {
        return Err(err_at("NF-OTP-060", "$.confirm", "task-package-confirm 被拒绝：缺少显式 confirm=true（人的确认必须显式；CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写").with_fix("由人显式执行 nf task-package confirm --root D --result-id … --by <姓名> --reason <原因> --confirm；机器/任务结果不能代确认"));
    }
    let reason = req.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-OTP-061", "$.reason", "task-package-confirm 被拒绝：--reason 为空（确认需显式原因）；零写").with_fix("给非空 --reason 说明确认依据；空 reason 不算确认"));
    }
    let by = first_str(req, &["confirmed_by", "by"]).unwrap_or_default();
    if by.is_empty() {
        return Err(err_at("NF-OTP-052", "$.by", "task-package-confirm 被拒绝：必须显式给 --by <确认人>（不能用默认/空白）；零写").with_fix("由人显式填写 --by <姓名>；不允许省略或默认自动值"));
    }
    if by.chars().count() > 80 {
        return Err(err_at("NF-OTP-052", "$.by", "by 超过 80 字符；零写"));
    }
    if MACHINE_CONFIRMERS.contains(&by.to_ascii_lowercase().as_str()) {
        return Err(err_at("NF-OTP-052", "$.by", format!("确认人 {by:?} 是机器/模型/自动身份：人的确认不能由机器代填（零写）；只有人显式 task-package-confirm 可以确认")).with_fix("由人显式填写 --by <人的姓名/标识>（不能是 machine/model/ai/bot/auto/system/ccos/agent/automation/assistant/provider/local 等）；机器结果保持 pending_confirmation"));
    }
    let rec = load_stored_result(&root, &result_id)?;
    let existing_status = sv(&rec, "status").to_string();
    if existing_status == "confirmed" {
        let hc = rec.get("human_confirm").cloned().unwrap_or(Value::Null);
        let same_by = sv(&hc, "confirmed_by") == by;
        let same_reason = sv(&hc, "reason") == reason;
        let req_at = opt_str(req, "at")?;
        let at_ok = req_at.as_deref().map(|a| a.trim().is_empty() || a.trim() == sv(&hc, "at")).unwrap_or(true);
        if same_by && same_reason && at_ok {
            let receipt = build_confirm_receipt(&rec, true);
            self_check(CONFIRM_RECEIPT_SCHEMA_NAME, &receipt)?;
            return Ok((0, receipt));
        }
        return Err(err_at("NF-OTP-047", "$.result_id", format!("结果 {result_id} 已由 {} 于 {} 确认；人的确认永久保留，不允许改签/覆盖（拒绝把确认人/原因/时间改成 {by}）", sv(&hc, "confirmed_by"), sv(&hc, "at"))).with_fix("保留原确认记录；如确需另一条人工意见，新建 candidate/acceptance 记录，不改已确认结果"));
    }
    // pending_confirmation → write confirmation record, then update result
    let at = opt_str(req, "at")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).unwrap_or_else(now_iso);
    let mut conf = Map::new();
    conf.insert("schema".to_string(), json!("nf-task-confirmation/1"));
    conf.insert("result_id".to_string(), json!(result_id));
    conf.insert("result_digest".to_string(), json!(sv(&rec, "result_digest")));
    conf.insert("package_id".to_string(), json!(sv(&rec, "package_id")));
    conf.insert("package_digest".to_string(), json!(sv(&rec, "package_digest")));
    conf.insert("confirmed_by".to_string(), json!(by));
    conf.insert("at".to_string(), json!(at));
    conf.insert("reason".to_string(), json!(reason));
    let cd = confirmation_digest_of(&Value::Object(conf.clone()));
    conf.insert("confirm_digest".to_string(), json!(cd));
    let confirmation = Value::Object(conf);
    self_check(CONFIRM_SCHEMA_NAME, &confirmation)?;
    let conf_path = root.join(CONFIRMATIONS_DIR).join(format!("{result_id}.json"));
    if conf_path.is_file() {
        let existing: Option<Value> = fs::read(&conf_path).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok());
        match existing {
            Some(c) if sv(&c, "confirm_digest") == cd && confirmation_digest_of(&c) == cd => {
                // 与本次确认完全一致：继续把结果更新为 confirmed（恢复中断的确认）
            }
            Some(c) => {
                return Err(err("NF-OTP-051", format!("已存在不同的确认记录 {CONFIRMATIONS_DIR}/{result_id}.json（confirm_digest {} ≠ 本次 {cd}）：确认不能被替换/伪造；零写", sv(&c, "confirm_digest"))).with_fix("恢复原确认记录/结果；人的确认永久保留，不允许改签覆盖"));
            }
            None => {
                return Err(err("NF-OTP-051", format!("已存在 {CONFIRMATIONS_DIR}/{result_id}.json 但读不出合法确认记录（损坏）：拒绝覆盖；零写")).with_fix("恢复原确认记录或换 root；不要手改 task-confirmations"));
            }
        }
    } else {
        atomic_write(&conf_path, canonical_string_allow_float(&confirmation).as_bytes(), "NF-OTP-051").map_err(|e| e.at("$.root"))?;
    }
    // update result: status=confirmed + human_confirm (result_digest unchanged; excludes status/human_confirm)
    let mut updated = rec.clone();
    if let Some(uo) = updated.as_object_mut() {
        uo.insert("status".to_string(), json!("confirmed"));
        uo.insert("human_confirm".to_string(), json!({"confirmed_by": by, "at": at, "reason": reason, "confirm_digest": cd}));
    }
    self_check(RESULT_SCHEMA_NAME, &updated)?;
    let result_path = root.join(RESULTS_DIR).join(format!("{result_id}.json"));
    atomic_write(&result_path, canonical_string_allow_float(&updated).as_bytes(), "NF-OTP-045").map_err(|e| e.at("$.root"))?;
    let receipt = build_confirm_receipt(&updated, false);
    self_check(CONFIRM_RECEIPT_SCHEMA_NAME, &receipt)?;
    Ok((0, receipt))
}

pub fn task_package_result_show_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-OTP-001", "task-package-result-show 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let result_id = first_str(req, &["result_id", "id"])
        .ok_or_else(|| err_at("NF-OTP-001", "$.result_id", "缺必填字段 result_id（otr_<16hex>）"))?;
    let rec = load_stored_result(&root, &result_id)?;
    Ok((0, rec))
}

pub fn task_package_result_verify_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-OTP-001", "task-package-result-verify 请求必须是 JSON object"));
    }
    let report: Value = if let Some(inline) = req.get("result") {
        verify_result_value(inline, false, None, None)
    } else {
        let root = req_root(req)?;
        let result_id = first_str(req, &["result_id", "id"])
            .ok_or_else(|| err_at("NF-OTP-001", "$.result_id", "缺必填字段 result_id（或给内联 result）"))?;
        if !valid_result_id(&result_id) {
            return Err(err_at("NF-OTP-046", "$.result_id", format!("result_id 非法：{result_id:?}（应为 otr_<16 位小写 hex>）")));
        }
        let p = root.join(RESULTS_DIR).join(format!("{result_id}.json"));
        if !p.is_file() {
            return Err(err_at("NF-OTP-046", "$.result_id", format!("结果 {result_id} 不存在（{RESULTS_DIR}/{result_id}.json 未找到）")).with_fix("用 nf task-package result-list --root D 查已导入结果；先 import-result"));
        }
        let bytes = fs::read(&p).map_err(|e| err_at("NF-OTP-048", "$.result_id", format!("读取结果失败（{result_id}）：{e}")))?;
        let rec: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-OTP-048", "$.result_id", format!("结果 {result_id} 不是合法 JSON（被改/损坏）：{e}")))?;
        verify_result_value(&rec, true, Some(&root), Some(&result_id))
    };
    self_check(RESULT_VERIFY_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

pub fn task_package_result_list_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-OTP-001", "task-package-result-list 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let dir = root.join(RESULTS_DIR);
    let mut names: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        for e in rd.flatten() {
            let name = e.file_name().to_string_lossy().into_owned();
            if name.starts_with('.') || !name.ends_with(".json") { continue; }
            if e.path().is_file() { names.push(name); }
        }
    }
    names.sort();
    let mut results: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for name in &names {
        let stem = name.trim_end_matches(".json").to_string();
        let rel = format!("{RESULTS_DIR}/{name}");
        let bytes = match fs::read(dir.join(name)) {
            Ok(b) => b,
            Err(e) => { invalid.push(json!({"path": rel, "code": "NF-OTP-048", "message": format!("结果不可读：{e}"), "fix": "恢复结果文件或删除损坏文件"})); continue; }
        };
        let rec: Value = match serde_json::from_slice(&bytes) {
            Ok(v) => v,
            Err(e) => { invalid.push(json!({"path": rel, "code": "NF-OTP-048", "message": format!("结果不是合法 JSON（被改/损坏）：{e}"), "fix": "不要手改 task-results/*.json；重新 import 原 result"})); continue; }
        };
        let rep = verify_result_value(&rec, true, Some(&root), Some(&stem));
        if rep.get("ok").and_then(Value::as_bool) == Some(true) {
            let hc = rec.get("human_confirm").cloned().unwrap_or(Value::Null);
            results.push(json!({
                "result_id": sv(&rec, "id"),
                "result_digest": sv(&rec, "result_digest"),
                "package_id": sv(&rec, "package_id"),
                "package_digest": sv(&rec, "package_digest"),
                "task_id": sv(&rec, "task_id"),
                "task_digest": sv(&rec, "task_digest"),
                "context_id": sv(&rec, "context_id"),
                "context_digest": sv(&rec, "context_digest"),
                "output_digest": sv(&rec, "output_digest"),
                "provider": sv(&rec, "provider"),
                "model": sv(&rec, "model"),
                "status": sv(&rec, "status"),
                "human_confirmed": sv(&rec, "status") == "confirmed",
                "confirmed_by": if hc.is_null() { Value::Null } else { hc.get("confirmed_by").cloned().unwrap_or(Value::Null) },
                "confirmed_at": if hc.is_null() { Value::Null } else { hc.get("at").cloned().unwrap_or(Value::Null) },
                "path": rel,
            }));
        } else {
            let first = rep.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
            let code = sv(&first, "code");
            invalid.push(json!({"path": rel, "code": if code.is_empty() { "NF-OTP-048" } else { code }, "message": sv(&first, "message"), "fix": if sv(&first, "fix").is_empty() { "用 result-verify 查看 issues；不要手改记录".to_string() } else { sv(&first, "fix").to_string() }}));
        }
    }
    let list_digest = dg(&json!({"results": results, "invalid": invalid}));
    let out = json!({"schema": "nf-task-result-list/1", "count": results.len(), "results": results, "invalid": invalid, "list_digest": list_digest});
    self_check(RESULT_LIST_SCHEMA_NAME, &out)?;
    Ok((0, out))
}
