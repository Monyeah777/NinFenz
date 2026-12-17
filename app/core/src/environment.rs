//! V6-41 环境指纹：采集影响输出的环境项（OS family/version、arch、core/runtime、locale、timezone、
//! fonts[] 排序上限清单、overrides、captured_at）→ nf-environment-fingerprint/1 + environment_digest；
//! 字段级 diff → nf-environment-diff/1；保存/列出环境快照；rebuild 归类 environment_difference vs content_difference。
//!
//! 隐私纪律：只记环境项与字体文件名，不 dump 完整环境变量/密钥；不联网、不执行脚本。
//! digest 纪律：environment_digest = sha256(canonical(fingerprint 去掉 environment_digest/id/captured_at))；
//! id = env_ + digest[..16]；同环境字段（含 overrides）→ 同 digest；captured_at 不进 digest。

use crate::canonical::{canonical_bytes, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const FP_SCHEMA_NAME: &str = "nf-environment-fingerprint";
pub const DIFF_SCHEMA_NAME: &str = "nf-environment-diff";
pub const LIST_SCHEMA_NAME: &str = "nf-environment-list";
pub const SAVE_SCHEMA_NAME: &str = "nf-environment-save";
pub const SNAP_DIR: &str = "environment-snapshots";
pub const FONT_LIMIT_DEFAULT: usize = 500;
pub const FONT_LIMIT_MAX: usize = 2000;
const FONT_EXTS: [&str; 4] = [".ttf", ".otf", ".ttc", ".otc"];

fn fix_of(code: &str) -> String {
    crate::error::registry().get(code).map(|m| m.fix.clone()).unwrap_or_default()
}

fn err(code: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg).with_fix(fix_of(code)).at("$")
}

fn err_at(code: &str, path: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg).with_fix(fix_of(code)).at(path)
}

fn issue(code: &str, path: &str, msg: impl Into<String>) -> Value {
    json!({"code": code, "path": path, "message": msg.into(), "fix": fix_of(code)})
}

pub fn now_iso() -> String {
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

fn is_hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b >= b'a' && b <= b'f'))
}

fn looks_like_iso(s: &str) -> bool {
    let b = s.as_bytes();
    if b.len() < 20 || s.len() > 40 { return false; }
    let digits = [0usize, 1, 2, 3, 5, 6, 8, 9, 11, 12, 14, 15, 17, 18];
    if !digits.iter().all(|&i| b[i].is_ascii_digit()) { return false; }
    if b[4] != b'-' || b[7] != b'-' || b[10] != b'T' || b[13] != b':' || b[16] != b':' { return false; }
    let tail = &s[19..];
    if tail == "Z" { return true; }
    if tail.len() == 6 && (tail.starts_with('+') || tail.starts_with('-')) && tail.as_bytes()[3] == b':' {
        return tail[1..3].bytes().all(|c| c.is_ascii_digit()) && tail[4..6].bytes().all(|c| c.is_ascii_digit());
    }
    // fractional seconds then Z or offset
    if let Some(pos) = tail.find(|c| c == 'Z' || c == '+' || c == '-') {
        let frac = &tail[..pos];
        if frac.is_empty() || !frac.bytes().all(|c| c.is_ascii_digit()) { return false; }
        let rest = &tail[pos..];
        if rest == "Z" { return true; }
        return rest.len() == 6 && rest.as_bytes()[3] == b':' && rest[1..3].bytes().all(|c| c.is_ascii_digit()) && rest[4..6].bytes().all(|c| c.is_ascii_digit());
    }
    false
}

// ---------------------------------------------------------------- platform capture

#[cfg(windows)]
mod wininfo {
    #[repr(C)]
    struct OsVersionInfoW {
        size: u32,
        major: u32,
        minor: u32,
        build: u32,
        platform_id: u32,
        csd: [u16; 128],
    }
    #[repr(C)]
    struct DynamicTimeZoneInformation {
        bias: i32,
        standard_name: [u16; 32],
        standard_date: [u16; 8],
        standard_bias: i32,
        daylight_name: [u16; 32],
        daylight_date: [u16; 8],
        daylight_bias: i32,
        time_zone_key_name: [u16; 128],
        dynamic_daylight_time_disabled: i32,
    }
    #[link(name = "ntdll")]
    extern "system" {
        fn RtlGetVersion(info: *mut OsVersionInfoW) -> i32;
    }
    extern "system" {
        fn GetUserDefaultLocaleName(buf: *mut u16, cch: i32) -> i32;
        fn GetDynamicTimeZoneInformation(info: *mut DynamicTimeZoneInformation) -> u32;
    }
    fn wide_to_string(buf: &[u16]) -> String {
        let end = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
        String::from_utf16_lossy(&buf[..end]).trim().to_string()
    }
    pub fn os_version() -> Option<String> {
        let mut info = OsVersionInfoW { size: std::mem::size_of::<OsVersionInfoW>() as u32, major: 0, minor: 0, build: 0, platform_id: 0, csd: [0u16; 128] };
        let status = unsafe { RtlGetVersion(&mut info) };
        if status != 0 || info.major == 0 { return None; }
        Some(format!("{}.{}.{}", info.major, info.minor, info.build))
    }
    pub fn locale_name() -> Option<String> {
        let mut buf = [0u16; 96];
        let n = unsafe { GetUserDefaultLocaleName(buf.as_mut_ptr(), buf.len() as i32) };
        if n <= 0 { return None; }
        let s = wide_to_string(&buf[..(n as usize).min(buf.len())]);
        if s.is_empty() { None } else { Some(s) }
    }
    pub fn timezone_name() -> Option<String> {
        let mut info = DynamicTimeZoneInformation {
            bias: 0, standard_name: [0u16; 32], standard_date: [0u16; 8], standard_bias: 0,
            daylight_name: [0u16; 32], daylight_date: [0u16; 8], daylight_bias: 0,
            time_zone_key_name: [0u16; 128], dynamic_daylight_time_disabled: 0,
        };
        let _ = unsafe { GetDynamicTimeZoneInformation(&mut info) };
        let s = wide_to_string(&info.time_zone_key_name);
        if s.is_empty() { None } else { Some(s) }
    }
}

fn os_family() -> &'static str {
    match std::env::consts::OS {
        "windows" => "windows",
        "linux" => "linux",
        "macos" => "macos",
        _ => "other",
    }
}

fn os_version() -> String {
    #[cfg(windows)]
    {
        if let Some(v) = wininfo::os_version() { return v; }
        return "unknown".to_string();
    }
    #[cfg(target_os = "linux")]
    {
        if let Ok(s) = fs::read_to_string("/etc/os-release") {
            for line in s.lines() {
                if let Some(v) = line.strip_prefix("PRETTY_NAME=") {
                    let t = v.trim().trim_matches('"');
                    if !t.is_empty() { return t.to_string(); }
                }
            }
        }
        if let Ok(s) = fs::read_to_string("/proc/sys/kernel/osrelease") {
            let t = s.trim();
            if !t.is_empty() { return t.to_string(); }
        }
        "unknown".to_string()
    }
    #[cfg(target_os = "macos")]
    {
        if let Ok(s) = fs::read_to_string("/System/Library/CoreServices/SystemVersion.plist") {
            for line in s.lines() {
                if let Some(v) = line.trim().strip_prefix("<string>") {
                    if let Some(t) = v.strip_suffix("</string>") {
                        if !t.is_empty() { return t.to_string(); }
                    }
                }
            }
        }
        "unknown".to_string()
    }
    #[cfg(not(any(target_os = "linux", target_os = "macos")))]
    {
        "unknown".to_string()
    }
}

fn normalize_locale(raw: &str) -> String {
    let t = raw.trim();
    let t = t.split('.').next().unwrap_or(t);
    let t = t.split('@').next().unwrap_or(t);
    let t = t.replace('_', "-");
    t.chars().filter(|c| !c.is_control()).take(80).collect()
}

fn detect_locale() -> (String, String) {
    for key in ["LC_ALL", "LC_MESSAGES", "LANG"] {
        if let Ok(v) = std::env::var(key) {
            if !v.trim().is_empty() {
                let n = normalize_locale(&v);
                if !n.is_empty() { return (n, format!("env:{key}")); }
            }
        }
    }
    #[cfg(windows)]
    {
        if let Some(l) = wininfo::locale_name() {
            let n = normalize_locale(&l);
            if !n.is_empty() { return (n, "system:GetUserDefaultLocaleName".to_string()); }
        }
    }
    ("C".to_string(), "default:C".to_string())
}

fn detect_timezone() -> (String, String) {
    if let Ok(v) = std::env::var("TZ") {
        let t = v.trim().trim_start_matches(':').trim().to_string();
        if !t.is_empty() { return (t, "env:TZ".to_string()); }
    }
    #[cfg(windows)]
    {
        if let Some(z) = wininfo::timezone_name() {
            return (z, "system:GetDynamicTimeZoneInformation".to_string());
        }
    }
    #[cfg(not(windows))]
    {
        if let Ok(s) = fs::read_to_string("/etc/timezone") {
            let t = s.trim().to_string();
            if !t.is_empty() { return (t, "system:/etc/timezone".to_string()); }
        }
        if let Ok(p) = fs::read_link("/etc/localtime") {
            let s = p.to_string_lossy().replace('\\', "/");
            if let Some(i) = s.find("zoneinfo/") {
                let t = s[i + "zoneinfo/".len()..].trim().to_string();
                if !t.is_empty() { return (t, "system:/etc/localtime".to_string()); }
            }
        }
    }
    ("UTC".to_string(), "default:UTC".to_string())
}

fn default_font_dir() -> (PathBuf, String) {
    #[cfg(windows)]
    {
        let base = std::env::var("WINDIR").or_else(|_| std::env::var("SystemRoot")).unwrap_or_else(|_| "C:/Windows".to_string());
        return (PathBuf::from(format!("{}/Fonts", base.replace('\\', "/"))), "windows-fonts".to_string());
    }
    #[cfg(target_os = "macos")]
    {
        return (PathBuf::from("/System/Library/Fonts"), "system-fonts".to_string());
    }
    #[cfg(not(any(windows, target_os = "macos")))]
    {
        (PathBuf::from("/usr/share/fonts"), "system-fonts".to_string())
    }
}

/// 扫描字体目录：只收字体扩展名文件，按小写名+原名排序去重，截断到 limit；不可读时返回 available=false（显式）。
pub fn scan_fonts(dir: &Path, label: &str, limit: usize) -> (Vec<Value>, Value) {
    let limit = limit.clamp(1, FONT_LIMIT_MAX);
    let rd = match fs::read_dir(dir) {
        Ok(r) => r,
        Err(e) => {
            return (
                Vec::new(),
                json!({"available": false, "source": label, "total": 0, "returned": 0, "limit": limit, "truncated": false,
                       "reason": format!("无法读取字体目录（{}）", e.kind())}),
            );
        }
    };
    let mut names: Vec<String> = Vec::new();
    for ent in rd.flatten() {
        let md = match ent.metadata() { Ok(m) => m, Err(_) => continue };
        if !md.is_file() { continue; }
        let name = ent.file_name().to_string_lossy().to_string();
        if name.starts_with('.') { continue; }
        let lower = name.to_lowercase();
        if FONT_EXTS.iter().any(|ext| lower.ends_with(ext)) { names.push(name); }
    }
    names.sort_by(|a, b| a.to_lowercase().cmp(&b.to_lowercase()).then_with(|| a.cmp(b)));
    names.dedup_by(|a, b| a.to_lowercase() == b.to_lowercase());
    let total = names.len();
    let items: Vec<Value> = names.into_iter().take(limit).map(|n| json!({"name": n, "source": label})).collect();
    let returned = items.len();
    let info = json!({
        "available": true, "source": label, "total": total, "returned": returned, "limit": limit,
        "truncated": total > returned
    });
    (items, info)
}

// ---------------------------------------------------------------- fingerprint digest / view / integrity

pub fn fingerprint_digest_of(fp: &Value) -> Result<String, CoreError> {
    let mut body = fp.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("environment_digest");
        o.remove("id");
        o.remove("captured_at");
    }
    let bytes = canonical_bytes(&body)?;
    Ok(sha256_hex(&bytes))
}

pub fn view_of(fp: &Value) -> Value {
    let mut v = fp.clone();
    if let Some(o) = v.as_object_mut() { o.remove("captured_at"); }
    v
}

/// 仅复算 environment_digest/id（可用于完整指纹或去掉 captured_at 的视图）。
pub fn digest_id_issues(fp: &Value) -> Vec<Value> {
    let mut out = Vec::new();
    let stored = fp.get("environment_digest").and_then(Value::as_str).unwrap_or("");
    let computed = fingerprint_digest_of(fp).ok();
    if computed.as_deref() != Some(stored) {
        out.push(issue("NF-ENV-002", "$.environment_digest",
            format!("environment_digest 与复算不一致：stored {stored} computed {}", computed.clone().unwrap_or_default())));
    }
    if let Some(d) = &computed {
        let want_id = format!("env_{}", &d[..16]);
        if fp.get("id").and_then(Value::as_str) != Some(want_id.as_str()) {
            out.push(issue("NF-ENV-002", "$.id", format!("id 与 environment_digest 派生不一致（应为 {want_id}）")));
        }
    }
    out
}

/// 完整性检查：schema + digest/id 复算 + fonts 排序/去重/计数 + overrides.source 一致性。
pub fn fingerprint_integrity_issues(fp: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    let schema_issues = validate(FP_SCHEMA_NAME, fp);
    if !schema_issues.is_empty() {
        for i in &schema_issues {
            issues.push(issue("NF-ENV-002", &i.path, format!("不满足 nf-environment-fingerprint/1：{}", i.message)));
        }
        return issues;
    }
    let stored = fp.get("environment_digest").and_then(Value::as_str).unwrap_or("");
    let computed = fingerprint_digest_of(fp).ok();
    if computed.as_deref() != Some(stored) {
        issues.push(issue("NF-ENV-002", "$.environment_digest",
            format!("environment_digest 与复算不一致：stored {stored} computed {}", computed.clone().unwrap_or_default())));
    }
    if let Some(d) = &computed {
        let want_id = format!("env_{}", &d[..16]);
        if fp.get("id").and_then(Value::as_str) != Some(want_id.as_str()) {
            issues.push(issue("NF-ENV-002", "$.id", format!("id 与 environment_digest 派生不一致（应为 {want_id}）")));
        }
    }
    let fonts = fp.get("fonts").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut names: Vec<String> = Vec::new();
    for f in &fonts {
        names.push(f.get("name").and_then(Value::as_str).unwrap_or("").to_string());
    }
    let lower: Vec<String> = names.iter().map(|s| s.to_lowercase()).collect();
    let mut sorted_ok = true;
    for w in lower.windows(2) {
        if w[0] > w[1] { sorted_ok = false; break; }
    }
    if !sorted_ok {
        issues.push(issue("NF-ENV-002", "$.fonts", "fonts 未按 name 排序（小写名 + 原名升序）"));
    }
    let mut dedup = lower.clone();
    dedup.sort();
    dedup.dedup();
    if dedup.len() != lower.len() {
        issues.push(issue("NF-ENV-002", "$.fonts", "fonts 有重复 name（应去重）"));
    }
    let fi = &fp["fonts_info"];
    let returned = fi.get("returned").and_then(Value::as_u64).unwrap_or(u64::MAX);
    let total = fi.get("total").and_then(Value::as_u64).unwrap_or(u64::MAX);
    let limit = fi.get("limit").and_then(Value::as_u64).unwrap_or(0);
    let truncated = fi.get("truncated").and_then(Value::as_bool).unwrap_or(false);
    let available = fi.get("available").and_then(Value::as_bool).unwrap_or(false);
    if returned != fonts.len() as u64 {
        issues.push(issue("NF-ENV-002", "$.fonts_info.returned", format!("fonts_info.returned={returned} 与 fonts 条数 {} 不一致", fonts.len())));
    }
    if total < returned {
        issues.push(issue("NF-ENV-002", "$.fonts_info.total", "fonts_info.total 小于 returned"));
    }
    if truncated != (total > returned) {
        issues.push(issue("NF-ENV-002", "$.fonts_info.truncated", "fonts_info.truncated 与 total>returned 不一致"));
    }
    if returned > limit {
        issues.push(issue("NF-ENV-002", "$.fonts_info.returned", "fonts_info.returned 超过 limit"));
    }
    if !available && !fonts.is_empty() {
        issues.push(issue("NF-ENV-002", "$.fonts", "fonts_info.available=false 但 fonts 非空"));
    }
    let ov = &fp["overrides"];
    let any_override = ov.get("locale").map(|v| !v.is_null()).unwrap_or(false) || ov.get("timezone").map(|v| !v.is_null()).unwrap_or(false);
    let src = ov.get("source").and_then(Value::as_str).unwrap_or("");
    if (src == "flag") != any_override {
        issues.push(issue("NF-ENV-002", "$.overrides.source", "overrides.source 与是否有 locale/timezone 覆盖不一致（source=flag 当且仅当有覆盖）"));
    }
    issues
}

/// 校验并返回 (environment_digest, id)；失败抛 NF-ENV-002。
pub fn require_valid_fingerprint(fp: &Value) -> Result<(String, String), CoreError> {
    let issues = fingerprint_integrity_issues(fp);
    if let Some(i) = issues.first() {
        return Err(err_at("NF-ENV-002", i.get("path").and_then(Value::as_str).unwrap_or("$"),
            format!("环境指纹非法/被改：{}（共 {} 条）", i.get("message").and_then(Value::as_str).unwrap_or(""), issues.len())));
    }
    let d = fp.get("environment_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let id = fp.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    Ok((d, id))
}

// ---------------------------------------------------------------- capture

fn opt_string(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(Some(s.trim().to_string())),
        Some(_) => Err(err_at("NF-ENV-001", &format!("$.{key}"), format!("{key} 必须是非空 string"))),
    }
}

fn valid_locale_override(s: &str) -> bool {
    !s.is_empty() && s.chars().count() <= 80 && !s.chars().any(|c| c.is_control())
}

fn valid_timezone_override(s: &str) -> bool {
    !s.is_empty() && s.chars().count() <= 80
        && s.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '-' | '+' | '/' | '.' | ':' | ' '))
}

/// 采集当前环境指纹（可选 locale/timezone 覆盖、fonts_limit、fonts_dir、at）。
pub fn capture_fingerprint(req: &Value) -> Result<Value, CoreError> {
    if !req.is_object() {
        return Err(err_at("NF-ENV-001", "$", "环境指纹请求必须是 JSON object"));
    }
    let locale_override = match opt_string(req, "locale")? {
        Some(s) => {
            if !valid_locale_override(&s) {
                return Err(err_at("NF-ENV-009", "$.locale", format!("locale 覆盖值非法：{s:?}（空/含控制字符/过长）")));
            }
            Some(s)
        }
        None => None,
    };
    let timezone_override = match opt_string(req, "timezone")? {
        Some(s) => {
            if !valid_timezone_override(&s) {
                return Err(err_at("NF-ENV-009", "$.timezone", format!("timezone 覆盖值非法：{s:?}（只允许字母数字与 _ - + / . : 空格）")));
            }
            Some(s)
        }
        None => None,
    };
    let fonts_limit: usize = match req.get("fonts_limit") {
        None | Some(Value::Null) => FONT_LIMIT_DEFAULT,
        Some(v) => match v.as_u64() {
            Some(n) if n >= 1 && n <= FONT_LIMIT_MAX as u64 => n as usize,
            _ => return Err(err_at("NF-ENV-001", "$.fonts_limit", format!("fonts_limit 必须是 1..{FONT_LIMIT_MAX} 的整数"))),
        },
    };
    let fonts_dir_req = match req.get("fonts_dir") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if !s.trim().is_empty() => Some(s.trim().to_string()),
        _ => return Err(err_at("NF-ENV-001", "$.fonts_dir", "fonts_dir 必须是非空 string")),
    };
    let at: String = match req.get("at") {
        None | Some(Value::Null) => now_iso(),
        Some(Value::String(s)) if looks_like_iso(s) => s.clone(),
        Some(_) => return Err(err_at("NF-ENV-001", "$.at", "at 必须是 ISO8601 时间串（如 2026-12-17T21:20:00+08:00）")),
    };
    let (amb_locale, amb_locale_src) = detect_locale();
    let (amb_tz, amb_tz_src) = detect_timezone();
    let (locale, locale_source) = match &locale_override {
        Some(v) => (v.clone(), "override:flag".to_string()),
        None => (amb_locale, amb_locale_src),
    };
    let (timezone, timezone_source) = match &timezone_override {
        Some(v) => (v.clone(), "override:flag".to_string()),
        None => (amb_tz, amb_tz_src),
    };
    let (font_dir, font_label) = match &fonts_dir_req {
        Some(p) => (PathBuf::from(p.replace('\\', "/")), "custom-fonts".to_string()),
        None => default_font_dir(),
    };
    let (fonts, fonts_info) = scan_fonts(&font_dir, &font_label, fonts_limit);
    let overrides_source = if locale_override.is_some() || timezone_override.is_some() { "flag" } else { "ambient" };
    let mut doc = json!({
        "schema": "nf-environment-fingerprint/1",
        "captured_at": at,
        "os": {"family": os_family(), "version": os_version()},
        "arch": std::env::consts::ARCH,
        "runtime": {"core": crate::CORE_VERSION},
        "locale": locale,
        "timezone": timezone,
        "locale_source": locale_source,
        "timezone_source": timezone_source,
        "fonts": fonts,
        "fonts_info": fonts_info,
        "overrides": {"locale": locale_override, "timezone": timezone_override, "source": overrides_source}
    });
    let digest = fingerprint_digest_of(&doc)?;
    doc["environment_digest"] = json!(digest);
    doc["id"] = json!(format!("env_{}", &digest[..16]));
    if let Some(i) = validate(FP_SCHEMA_NAME, &doc).into_iter().next() {
        return Err(err("NF-ENV-002", format!("nf-environment-fingerprint/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    if let Some(i) = fingerprint_integrity_issues(&doc).into_iter().next() {
        return Err(err("NF-ENV-002", format!("环境指纹自检失败：{}（path={}）", i.get("message").and_then(Value::as_str).unwrap_or(""), i.get("path").and_then(Value::as_str).unwrap_or("$"))));
    }
    Ok(doc)
}

// ---------------------------------------------------------------- diff

fn field_value(fp: &Value, field: &str) -> Value {
    match field {
        "os.family" => fp.pointer("/os/family").cloned().unwrap_or(Value::Null),
        "os.version" => fp.pointer("/os/version").cloned().unwrap_or(Value::Null),
        "arch" => fp.get("arch").cloned().unwrap_or(Value::Null),
        "runtime.core" => fp.pointer("/runtime/core").cloned().unwrap_or(Value::Null),
        "locale" => fp.get("locale").cloned().unwrap_or(Value::Null),
        "timezone" => fp.get("timezone").cloned().unwrap_or(Value::Null),
        "locale_source" => fp.get("locale_source").cloned().unwrap_or(Value::Null),
        "timezone_source" => fp.get("timezone_source").cloned().unwrap_or(Value::Null),
        "overrides.locale" => fp.pointer("/overrides/locale").cloned().unwrap_or(Value::Null),
        "overrides.timezone" => fp.pointer("/overrides/timezone").cloned().unwrap_or(Value::Null),
        "overrides.source" => fp.pointer("/overrides/source").cloned().unwrap_or(Value::Null),
        "fonts.available" => fp.pointer("/fonts_info/available").cloned().unwrap_or(Value::Null),
        "fonts.source" => fp.pointer("/fonts_info/source").cloned().unwrap_or(Value::Null),
        "fonts.total" => fp.pointer("/fonts_info/total").cloned().unwrap_or(Value::Null),
        "fonts.count" => json!(fp.get("fonts").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0)),
        "fonts.limit" => fp.pointer("/fonts_info/limit").cloned().unwrap_or(Value::Null),
        "fonts.truncated" => fp.pointer("/fonts_info/truncated").cloned().unwrap_or(Value::Null),
        "fonts.reason" => fp.pointer("/fonts_info/reason").cloned().unwrap_or(Value::Null),
        "fonts.digest" => {
            let arr = fp.get("fonts").cloned().unwrap_or(Value::Array(vec![]));
            match canonical_bytes(&arr) { Ok(b) => json!(sha256_hex(&b)), Err(_) => Value::Null }
        }
        _ => Value::Null,
    }
}

const DIFF_FIELDS: [&str; 19] = [
    "os.family", "os.version", "arch", "runtime.core", "locale", "timezone",
    "locale_source", "timezone_source", "overrides.locale", "overrides.timezone", "overrides.source",
    "fonts.available", "fonts.source", "fonts.total", "fonts.count", "fonts.limit", "fonts.truncated", "fonts.reason", "fonts.digest",
];

fn is_effective_field(field: &str) -> bool {
    !field.starts_with("overrides.") && field != "locale_source" && field != "timezone_source"
}

fn font_items_map(fp: &Value) -> BTreeMap<String, String> {
    let mut m = BTreeMap::new();
    if let Some(arr) = fp.get("fonts").and_then(Value::as_array) {
        for it in arr {
            let name = it.get("name").and_then(Value::as_str).unwrap_or("").to_string();
            let s = canonical_bytes(it).map(|b| String::from_utf8_lossy(&b).to_string()).unwrap_or_default();
            m.insert(name, s);
        }
    }
    m
}

pub fn diff_digest_of(diff: &Value) -> Result<String, CoreError> {
    let mut body = diff.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("diff_digest");
        o.remove("id");
    }
    let bytes = canonical_bytes(&body)?;
    Ok(sha256_hex(&bytes))
}

/// 两份合法环境指纹的字段级 diff（先各自复算完整性，被改→NF-ENV-002）。
pub fn diff_fingerprints(old: &Value, new: &Value) -> Result<Value, CoreError> {
    let (old_d, old_id) = require_valid_fingerprint(old)?;
    let (new_d, new_id) = require_valid_fingerprint(new)?;
    diff_of_valid(old, new, &old_d, &old_id, &new_d, &new_id)
}

/// 对已校验（或报告内嵌、已 schema 校验）的两份环境视图做字段级 diff，不再次校验 schema/captured_at。
pub fn diff_of_valid(old: &Value, new: &Value, old_d: &str, old_id: &str, new_d: &str, new_id: &str) -> Result<Value, CoreError> {
    let old_d = old_d.to_string();
    let old_id = old_id.to_string();
    let new_d = new_d.to_string();
    let new_id = new_id.to_string();
    let mut fields: Vec<Value> = Vec::new();
    let mut changed: Vec<String> = Vec::new();
    let mut effective: Vec<String> = Vec::new();
    for field in DIFF_FIELDS {
        let ov = field_value(old, field);
        let nv = field_value(new, field);
        let state = if ov == nv { "equal" } else { "diff" };
        if state == "diff" {
            changed.push(field.to_string());
            if is_effective_field(field) { effective.push(field.to_string()); }
        }
        fields.push(json!({"field": field, "old": ov, "new": nv, "state": state}));
    }
    let old_fonts = font_items_map(old);
    let new_fonts = font_items_map(new);
    let mut added: Vec<String> = Vec::new();
    let mut removed: Vec<String> = Vec::new();
    let mut changed_fonts: Vec<String> = Vec::new();
    for (name, nv) in &new_fonts {
        match old_fonts.get(name) {
            None => added.push(name.clone()),
            Some(ov) if ov != nv => changed_fonts.push(name.clone()),
            _ => {}
        }
    }
    for name in old_fonts.keys() {
        if !new_fonts.contains_key(name) { removed.push(name.clone()); }
    }
    let old_fd = field_value(old, "fonts.digest");
    let new_fd = field_value(new, "fonts.digest");
    let equal = changed.is_empty() && old_d == new_d;
    let total = fields.len() as i64;
    let diff_n = changed.len() as i64;
    let mut doc = json!({
        "schema": "nf-environment-diff/1",
        "old_id": old_id,
        "new_id": new_id,
        "old_digest": old_d,
        "new_digest": new_d,
        "equal": equal,
        "fields": fields,
        "fonts": {
            "old_count": old_fonts.len() as i64,
            "new_count": new_fonts.len() as i64,
            "old_digest": old_fd,
            "new_digest": new_fd,
            "added": added,
            "removed": removed,
            "changed": changed_fonts
        },
        "summary": {
            "total": total,
            "equal": total - diff_n,
            "diff": diff_n,
            "state": if equal { "equal" } else { "diff" },
            "changed_fields": changed,
            "effective_changed_fields": effective
        }
    });
    let dd = diff_digest_of(&doc)?;
    doc["diff_digest"] = json!(dd);
    doc["id"] = json!(format!("ed_{}", &dd[..16]));
    if let Some(i) = validate(DIFF_SCHEMA_NAME, &doc).into_iter().next() {
        return Err(err("NF-ENV-002", format!("nf-environment-diff/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok(doc)
}

// ---------------------------------------------------------------- classification for rebuild reports

/// verdict + 有效环境比较结果 → classification 标签。
pub fn classify_verdict(verdict: &str, comparison: &str) -> &'static str {
    if verdict == "blocked" { return "blocked"; }
    if verdict == "identical" {
        return if comparison == "different" { "environment_only" } else { "identical" };
    }
    match comparison {
        "same" => "content_difference",
        "different" => "environment_difference",
        _ => "unclassified",
    }
}

/// 构造 rebuild report 的 environment 分析 + classification。
/// baseline_view: 基线 lock.json.environment 去掉 captured_at（旧 run 无 → None）。
pub fn environment_analysis(verdict: &str, baseline_view: Option<&Value>, rebuild_view: &Value) -> Result<(Value, String), CoreError> {
    let comparison: &str;
    let diff: Value;
    let effective: Vec<Value>;
    let reason: String;
    match baseline_view {
        Some(b) => {
            let bd = b.get("environment_digest").and_then(Value::as_str).unwrap_or("");
            let b_id = b.get("id").and_then(Value::as_str).unwrap_or("");
            let rd = rebuild_view.get("environment_digest").and_then(Value::as_str).unwrap_or("");
            let r_id = rebuild_view.get("id").and_then(Value::as_str).unwrap_or("");
            let d = diff_of_valid(b, rebuild_view, bd, b_id, rd, r_id)?;
            let eff = d.pointer("/summary/effective_changed_fields").and_then(Value::as_array).cloned().unwrap_or_default();
            let eff_names: Vec<String> = eff.iter().filter_map(Value::as_str).map(String::from).collect();
            comparison = if eff_names.is_empty() { "same" } else { "different" };
            effective = eff;
            diff = d;
            let label = classify_verdict(verdict, comparison);
            reason = match label {
                "identical" => "verdict=identical：逐项 old/new digest+bytes 相等，且有效环境项相同；无差异。".to_string(),
                "environment_only" => format!("verdict=identical：内容逐项相等，但有效环境项不同（{}）；仅环境不同，不是内容差异。", eff_names.join(", ")),
                "content_difference" => "verdict=different：有效环境项相同（OS/arch/core/locale/timezone/fonts 一致，仅 overrides 声明或 *_source 可能不同）；内容差异不能归因于环境 → content_difference。".to_string(),
                "environment_difference" => format!("verdict=different：有效环境项不同（{}）；内容差异可能由环境不同导致 → 先按环境重跑对齐（--align-baseline 或同 locale/timezone），不要直接判内容坏。", eff_names.join(", ")),
                "blocked" => "verdict=blocked：见 blockers；环境指纹已记录但内容比较未完成。".to_string(),
                _ => "verdict=different：无法归类。".to_string(),
            };
        }
        None => {
            comparison = "unknown";
            effective = Vec::new();
            diff = Value::Null;
            let label = classify_verdict(verdict, comparison);
            reason = match label {
                "blocked" => "verdict=blocked：见 blockers；基线 run 未记录 environment，无法比较环境。".to_string(),
                "identical" => "verdict=identical：内容逐项相等；基线 run 未记录 environment（旧 run/显式换锁），环境比较为 unknown。".to_string(),
                _ => "verdict=different：基线 run 的 lock.json 未记录 environment（旧 run/显式换锁头），无法判断是否环境差异 → unclassified；不冒充 content_difference。".to_string(),
            };
        }
    }
    let label = classify_verdict(verdict, comparison).to_string();
    let env = json!({
        "baseline": baseline_view,
        "rebuild": rebuild_view,
        "diff": diff,
        "comparison": comparison,
        "effective_changed_fields": effective,
        "reason": reason
    });
    Ok((env, label))
}

// ---------------------------------------------------------------- ops

pub fn environment_capture_op(req: &Value) -> OpOutcome {
    let fp = capture_fingerprint(req)?;
    Ok((0, fp))
}

pub fn environment_diff_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err_at("NF-ENV-001", "$", "environment-diff 请求必须是 JSON object"));
    }
    let old = req.get("old").filter(|v| v.is_object())
        .ok_or_else(|| err_at("NF-ENV-001", "$.old", "缺 old（nf-environment-fingerprint/1 对象）"))?;
    let new = req.get("new").filter(|v| v.is_object())
        .ok_or_else(|| err_at("NF-ENV-001", "$.new", "缺 new（nf-environment-fingerprint/1 对象）"))?;
    let d = diff_fingerprints(old, new)?;
    Ok((0, d))
}

fn read_json_file(path: &Path) -> Option<Value> {
    let bytes = fs::read(path).ok()?;
    crate::canonical::parse_json_bytes(&bytes).ok()
}

pub fn valid_env_id(id: &str) -> bool {
    match id.strip_prefix("env_") {
        Some(rest) => rest.len() == 16 && rest.bytes().all(|b| b.is_ascii_digit() || (b >= b'a' && b <= b'f')),
        None => false,
    }
}

/// environment-show：fingerprint 对象 / root+id（已保存快照）/ path（快照 JSON 文件）。
pub fn environment_show_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err_at("NF-ENV-001", "$", "environment-show 请求必须是 JSON object"));
    }
    let fp: Value = if let Some(v) = req.get("fingerprint").filter(|v| v.is_object()) {
        v.clone()
    } else if let Some(id) = req.get("id").and_then(Value::as_str) {
        if !valid_env_id(id) {
            return Err(err_at("NF-ENV-001", "$.id", format!("env id 非法：{id:?}（应为 env_<16 位小写十六进制>）")));
        }
        let root = match req.get("root").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
            Some(s) => PathBuf::from(s.replace('\\', "/")),
            None => return Err(err_at("NF-ENV-001", "$.root", "按 id 读环境快照需要 root")),
        };
        let path = root.join(SNAP_DIR).join(format!("{id}.json"));
        match read_json_file(&path) {
            Some(v) => v,
            None if !path.exists() => return Err(err_at("NF-ENV-003", "$.id", format!("环境快照不存在：{id}（{SNAP_DIR}/{id}.json）"))),
            None => return Err(err_at("NF-ENV-004", "$.id", format!("环境快照文件不是合法 JSON：{SNAP_DIR}/{id}.json"))),
        }
    } else if let Some(p) = req.get("path").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
        match read_json_file(Path::new(p)) {
            Some(v) => v,
            None => return Err(err_at("NF-ENV-004", "$.path", format!("环境快照文件不存在或不是合法 JSON：{p}"))),
        }
    } else {
        return Err(err_at("NF-ENV-001", "$", "environment-show 需要 fingerprint / root+id / path 之一"));
    };
    let issues = fingerprint_integrity_issues(&fp);
    if let Some(i) = issues.first() {
        return Err(err_at("NF-ENV-002", i.get("path").and_then(Value::as_str).unwrap_or("$"),
            format!("环境指纹非法/被改：{}（共 {} 条）", i.get("message").and_then(Value::as_str).unwrap_or(""), issues.len())));
    }
    Ok((0, fp))
}

fn list_fonts_count(fp: &Value) -> i64 {
    fp.get("fonts").and_then(Value::as_array).map(|a| a.len() as i64).unwrap_or(0)
}

fn os_label(fp: &Value) -> String {
    let fam = fp.pointer("/os/family").and_then(Value::as_str).unwrap_or("");
    let ver = fp.pointer("/os/version").and_then(Value::as_str).unwrap_or("");
    format!("{fam} {ver}").trim().to_string()
}

/// environment-list：列快照 + runs 的 lock.json.environment 摘要；坏文件/被改不静默跳过。
pub fn environment_list_op(req: &Value) -> OpOutcome {
    let root = match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => PathBuf::from(s.replace('\\', "/")),
        _ => return Err(err_at("NF-ENV-001", "$.root", "缺 root（数据根路径，非空 string）")),
    };
    let mut snapshots: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let snap_dir = root.join(SNAP_DIR);
    let mut files: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(&snap_dir) {
        for ent in rd.flatten() {
            let p = ent.path();
            if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") { files.push(p); }
        }
    }
    files.sort();
    for p in files {
        let id = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
        let rel = format!("{SNAP_DIR}/{id}.json");
        if !valid_env_id(&id) {
            invalid.push(json!({"path": rel, "code": "NF-ENV-004", "message": "快照文件名不是 env_<16 位小写十六进制>.json"}));
            continue;
        }
        let Some(fp) = read_json_file(&p) else {
            invalid.push(json!({"path": rel, "code": "NF-ENV-004", "message": "快照文件不是合法 JSON 或读不到"}));
            continue;
        };
        let is = fingerprint_integrity_issues(&fp);
        snapshots.push(json!({
            "id": id,
            "environment_digest": fp.get("environment_digest").and_then(Value::as_str).unwrap_or(""),
            "captured_at": fp.get("captured_at").and_then(Value::as_str).unwrap_or(""),
            "locale": fp.get("locale").and_then(Value::as_str).unwrap_or(""),
            "timezone": fp.get("timezone").and_then(Value::as_str).unwrap_or(""),
            "os": os_label(&fp),
            "arch": fp.get("arch").and_then(Value::as_str).unwrap_or(""),
            "core": fp.pointer("/runtime/core").and_then(Value::as_str).unwrap_or(""),
            "fonts_count": list_fonts_count(&fp),
            "valid": is.is_empty(),
            "issues_count": is.len(),
            "path": rel
        }));
    }
    // runs: <root>/runs/*/*/lock.json
    let mut runs: Vec<Value> = Vec::new();
    let runs_dir = root.join("runs");
    let mut lock_paths: Vec<PathBuf> = Vec::new();
    if let Ok(orders) = fs::read_dir(&runs_dir) {
        for o in orders.flatten() {
            let od = o.path();
            if !od.is_dir() { continue; }
            if let Ok(rs) = fs::read_dir(&od) {
                for r in rs.flatten() {
                    let rd = r.path();
                    if !rd.is_dir() { continue; }
                    let lp = rd.join("lock.json");
                    if lp.is_file() { lock_paths.push(lp); }
                }
            }
        }
    }
    lock_paths.sort();
    for lp in lock_paths {
        let run_dir = lp.parent().unwrap_or(&root).to_path_buf();
        let rel_run = run_dir.strip_prefix(&root).map(|p| p.to_string_lossy().replace('\\', "/")).unwrap_or_default();
        let rel_lock = format!("{rel_run}/lock.json");
        let Some(lock) = read_json_file(&lp) else {
            invalid.push(json!({"path": rel_lock, "code": "NF-ENV-004", "message": "lock.json 不是合法 JSON 或读不到"}));
            continue;
        };
        let rj = read_json_file(&run_dir.join("run.json"));
        let run_id = rj.as_ref().and_then(|v| v.get("run_id")).and_then(Value::as_str).map(String::from)
            .unwrap_or_else(|| run_dir.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string());
        let order_id = rj.as_ref().and_then(|v| v.pointer("/order_ref/order_id")).and_then(Value::as_str).map(String::from)
            .or_else(|| lock.pointer("/order_ref/order_id").and_then(Value::as_str).map(String::from));
        let env = lock.get("environment").filter(|v| v.is_object());
        match env {
            Some(e) => {
                let is = fingerprint_integrity_issues(e);
                runs.push(json!({
                    "run_id": run_id, "run_dir": rel_run, "order_id": order_id,
                    "has_environment": true,
                    "environment_id": e.get("id").and_then(Value::as_str),
                    "environment_digest": e.get("environment_digest").and_then(Value::as_str),
                    "locale": e.get("locale").and_then(Value::as_str),
                    "timezone": e.get("timezone").and_then(Value::as_str),
                    "valid": is.is_empty()
                }));
            }
            None => runs.push(json!({
                "run_id": run_id, "run_dir": rel_run, "order_id": order_id,
                "has_environment": false, "environment_id": Value::Null, "environment_digest": Value::Null,
                "locale": Value::Null, "timezone": Value::Null, "valid": true
            })),
        }
    }
    let doc = json!({
        "schema": "nf-environment-list/1",
        "root": root.display().to_string(),
        "count": snapshots.len() as i64,
        "snapshots": snapshots,
        "runs_count": runs.len() as i64,
        "runs": runs,
        "invalid": invalid
    });
    if let Some(i) = validate(LIST_SCHEMA_NAME, &doc).into_iter().next() {
        return Err(err("NF-ENV-002", format!("nf-environment-list/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, doc))
}

/// environment-save：写 op（consent + confirm + reason）存 <root>/environment-snapshots/<env_id>.json。
/// 同 id 且环境摘要相同 → already=true（保留首次 captured_at）；损坏/不同 → NF-ENV-007 不覆盖。零写 on deny。
pub fn environment_save_op(req: &Value) -> OpOutcome {
    let root = match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => PathBuf::from(s.replace('\\', "/")),
        _ => return Err(err_at("NF-ENV-001", "$.root", "缺 root（数据根路径，非空 string）")),
    };
    let fp = match req.get("fingerprint").filter(|v| v.is_object()) {
        Some(v) => v.clone(),
        None => return Err(err_at("NF-ENV-001", "$.fingerprint", "缺 fingerprint（nf-environment-fingerprint/1 对象）")),
    };
    if !matches!(req.get("confirm"), Some(Value::Bool(true))) {
        return Err(err_at("NF-ENV-005", "$.confirm", "保存环境指纹被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）"));
    }
    let reason = match req.get("reason").and_then(Value::as_str) {
        Some(s) if !s.trim().is_empty() => s.trim().to_string(),
        _ => return Err(err_at("NF-ENV-006", "$.reason", "保存环境指纹被拒绝：--reason 为空")),
    };
    let (digest, id) = require_valid_fingerprint(&fp)?;
    let at = req.get("at").and_then(Value::as_str).filter(|s| !s.is_empty()).map(|s| s.to_string()).unwrap_or_else(now_iso);
    let by = req.get("by").and_then(Value::as_str).map(|s| s.trim()).filter(|s| !s.is_empty()).unwrap_or("local").to_string();
    let dir = root.join(SNAP_DIR);
    let path = dir.join(format!("{id}.json"));
    let rel = format!("{SNAP_DIR}/{id}.json");
    let make_receipt = |already: bool, stored: &Value| -> Result<Value, CoreError> {
        let doc = json!({
            "schema": "nf-environment-save/1", "saved": true, "already": already,
            "env_id": id, "environment_digest": digest, "path": rel,
            "captured_at": stored.get("captured_at").and_then(Value::as_str).unwrap_or(""),
            "at": at, "by": by, "reason": reason, "confirm": true, "fingerprint": stored
        });
        if let Some(i) = validate(SAVE_SCHEMA_NAME, &doc).into_iter().next() {
            return Err(err("NF-ENV-002", format!("nf-environment-save/1 自检失败：{}（path={}）", i.message, i.path)));
        }
        Ok(doc)
    };
    if path.exists() {
        match read_json_file(&path) {
            Some(existing) => {
                let ex_issues = fingerprint_integrity_issues(&existing);
                if ex_issues.is_empty() && existing.get("environment_digest").and_then(Value::as_str) == Some(digest.as_str()) {
                    return Ok((0, make_receipt(true, &existing)?));
                }
                return Err(err_at("NF-ENV-007", "$.fingerprint.id", format!("环境快照 {id} 已存在且摘要不同或已损坏：旧快照不可变，不覆盖")));
            }
            None => return Err(err_at("NF-ENV-004", &rel, "已存在的环境快照文件不是合法 JSON；拒绝覆盖旧快照")),
        }
    }
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err("NF-ENV-008", format!("创建 {SNAP_DIR} 目录失败：{e}")));
    }
    let bytes = match canonical_bytes(&fp) {
        Ok(b) => b,
        Err(e) => return Err(err("NF-ENV-008", format!("环境指纹无法 canonical 序列化：{}", e.message))),
    };
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, &bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-ENV-008", format!("写临时环境快照失败：{e}")));
    }
    if let Err(e) = fs::rename(&tmp, &path) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-ENV-008", format!("落盘环境快照失败：{e}")));
    }
    let receipt = make_receipt(false, &fp)?;
    Ok((0, receipt))
}

/// environment-rebuild：等价 rebuild-verify + locale/timezone/align_baseline 覆盖重跑（同一实现）。
pub fn environment_rebuild_op(req: &Value) -> OpOutcome {
    crate::rebuild::rebuild_verify_op(req)
}

/// 解析 override 请求字段（rebuild / environment-rebuild 共用）：返回 (locale, timezone, align_baseline)。
pub fn parse_override_args(req: &Value) -> Result<(Option<String>, Option<String>, bool), CoreError> {
    let locale = match req.get("locale") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if valid_locale_override(s.trim()) => Some(s.trim().to_string()),
        Some(_) => return Err(err_at("NF-ENV-009", "$.locale", "locale 覆盖值非法（空/含控制字符/过长）")),
    };
    let timezone = match req.get("timezone") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if valid_timezone_override(s.trim()) => Some(s.trim().to_string()),
        Some(_) => return Err(err_at("NF-ENV-009", "$.timezone", "timezone 覆盖值非法（只允许字母数字与 _ - + / . : 空格）")),
    };
    let align = match req.get("align_baseline") {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(_) => return Err(err_at("NF-ENV-001", "$.align_baseline", "align_baseline 必须是 boolean")),
    };
    Ok((locale, timezone, align))
}
