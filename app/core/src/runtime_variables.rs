//! V6-44 可变项声明（确定性开关）：nf-runtime-variables/1。
//!
//! - 声明 variables[{name,kind∈date|time|random|machine|env,value?,timezone?,seed?,draw?,env?,used_by[]}]
//!   → 显式解析为值清单（不隐式随机/不隐式取当前时间：时间由 at 或系统时钟显式给定，随机由 seed+draw 确定）。
//! - freeze：把当前值固定（frozen=true）并写 <root>/runtime-variables/active.json + <rv_id>.json + declaration.json；
//!   同配置重复 freeze 幂等（同值/同 digest）；refresh：显式重算（random draw+1；date/time 用新 at；env/machine 重采），
//!   仅当值真的变化才生成新 digest/新快照（同值→changed=false，不伪造新值）。
//! - variables_digest = sha256(canonical(variables[]))；id = rv_<digest[:16]>；captured_at/revision 不进 digest。
//!   date 值 canonical YYYY-MM-DD（RFC3339 full-date）；time 值 canonical RFC3339 date-time 含 offset；
//!   timezone 为固定偏移子集（UTC / ±HH:MM / 内置常见 IANA 与 Windows id；无 DST 数据库）。
//! - used_by[{slot?,path?,artifact?,anchor?}] 至少一个定位符；var-usage 展平位置并按 root+run_dir 核验 artifact；
//!   var-audit 扫 run 内容产物中变量值的实际出现：未声明→NF-VAR-020，声明 artifact 缺失→NF-VAR-021，声明了但未出现→NF-VAR-022。
//! - run-lock 可选 runtime_variables（进 lock_digest）；run.json 可选 runtime_variables_digest/id；
//!   rebuild 报告可选 runtime_variables{baseline,rebuild,diff,comparison,status,changed_names,added,removed,reason}，
//!   old/new 相同→status=stable（V6-41 归类不变），不同→status=variable_drift 且 classification=variable_drift（优先于 env 归类）。
//! - 只读 op：var-resolve/var-show/var-list/var-usage/var-audit/var-diff；写 op（confirm+reason+consent）：var-freeze/var-refresh。

use crate::canonical::{canonical_bytes, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const RV_SCHEMA_NAME: &str = "nf-runtime-variables";
pub const DIFF_SCHEMA_NAME: &str = "nf-runtime-variables-diff";
pub const USAGE_SCHEMA_NAME: &str = "nf-variable-usage";
pub const AUDIT_SCHEMA_NAME: &str = "nf-variable-audit";
pub const LIST_SCHEMA_NAME: &str = "nf-runtime-variables-list";
pub const OP_SCHEMA_NAME: &str = "nf-runtime-variables-operation";
pub const RV_DIR: &str = "runtime-variables";
pub const ACTIVE_FILE: &str = "active.json";
pub const DECL_FILE: &str = "declaration.json";
pub const MAX_VARIABLES: usize = 64;
pub const MAX_USED_BY: usize = 64;
const KINDS: [&str; 5] = ["date", "time", "random", "machine", "env"];
const VAR_FIELDS: [&str; 9] = ["kind", "value", "timezone", "frozen", "source", "seed", "draw", "env", "used_by"];
const AUDIT_ARTIFACTS: [&str; 2] = ["result.md", "result.html"];
const AUDIT_MAX_BYTES: usize = 4 * 1024 * 1024;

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

fn is_hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b >= b'a' && b <= b'f'))
}

fn is_rv_id(s: &str) -> bool {
    match s.strip_prefix("rv_") {
        Some(rest) => rest.len() == 16 && rest.bytes().all(|b| b.is_ascii_digit() || (b >= b'a' && b <= b'f')),
        None => false,
    }
}

pub fn valid_rv_id(id: &str) -> bool {
    is_rv_id(id)
}

// ---------------------------------------------------------------- time (RFC3339 / timezone fixed-offset subset)

fn now_epoch() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0)
}

pub fn now_iso() -> String {
    fmt_rfc3339(now_epoch(), 0)
}

fn days_from_civil(y: i64, m: u32, d: u32) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = if m > 2 { m as i64 - 3 } else { m as i64 + 9 };
    let doy = (153 * mp + 2) / 5 + d as i64 - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}

fn civil_from_days(z: i64) -> (i64, u32, u32) {
    let z = z + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    (y, m as u32, d as u32)
}

fn days_in_month(y: i64, m: u32) -> u32 {
    match m {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 => {
            if (y % 4 == 0 && y % 100 != 0) || y % 400 == 0 { 29 } else { 28 }
        }
        _ => 0,
    }
}

fn parse_date(s: &str) -> Option<(i64, u32, u32)> {
    let b = s.as_bytes();
    if b.len() != 10 || b[4] != b'-' || b[7] != b'-' { return None; }
    if !b.iter().enumerate().all(|(i, c)| i == 4 || i == 7 || c.is_ascii_digit()) { return None; }
    let y: i64 = s[0..4].parse().ok()?;
    let m: u32 = s[5..7].parse().ok()?;
    let d: u32 = s[8..10].parse().ok()?;
    if !(1..=12).contains(&m) || d < 1 || d > days_in_month(y, m) { return None; }
    Some((y, m, d))
}

fn fmt_date(epoch: i64, offset_min: i32) -> String {
    let local = epoch + offset_min as i64 * 60;
    let days = local.div_euclid(86400);
    let (y, m, d) = civil_from_days(days);
    format!("{y:04}-{m:02}-{d:02}")
}

fn fmt_offset(offset_min: i32) -> String {
    if offset_min == 0 { return "Z".to_string(); }
    let sign = if offset_min < 0 { '-' } else { '+' };
    let a = offset_min.abs();
    format!("{sign}{:02}:{:02}", a / 60, a % 60)
}

fn fmt_rfc3339(epoch: i64, offset_min: i32) -> String {
    let local = epoch + offset_min as i64 * 60;
    let days = local.div_euclid(86400);
    let rem = local.rem_euclid(86400);
    let (y, m, d) = civil_from_days(days);
    let (h, mi, s) = (rem / 3600, (rem % 3600) / 60, rem % 60);
    format!("{y:04}-{m:02}-{d:02}T{h:02}:{mi:02}:{s:02}{}", fmt_offset(offset_min))
}

/// 严格 RFC3339 date-time：YYYY-MM-DDTHH:MM:SS[.frac](Z|±HH:MM)。返回 (epoch_secs, offset_minutes)。
pub fn parse_rfc3339(s: &str) -> Option<(i64, i32)> {
    let b = s.as_bytes();
    if b.len() < 20 { return None; }
    if b[10] != b'T' || b[13] != b':' || b[16] != b':' { return None; }
    let (y, m, d) = parse_date(&s[0..10])?;
    let h: u32 = s[11..13].parse().ok()?;
    let mi: u32 = s[14..16].parse().ok()?;
    let sec: u32 = s[17..19].parse().ok()?;
    if h > 23 || mi > 59 || sec > 59 { return None; }
    let mut rest = &s[19..];
    if rest.starts_with('.') {
        rest = &rest[1..];
        let n = rest.bytes().take_while(|c| c.is_ascii_digit()).count();
        if n == 0 || n > 9 { return None; }
        rest = &rest[n..];
    }
    let off: i32 = if rest == "Z" {
        0
    } else if rest.len() == 6 && (rest.starts_with('+') || rest.starts_with('-')) && rest.as_bytes()[3] == b':' {
        let hh: i32 = rest[1..3].parse().ok()?;
        let mm: i32 = rest[4..6].parse().ok()?;
        if hh > 23 || mm > 59 { return None; }
        (hh * 60 + mm) * if rest.starts_with('-') { -1 } else { 1 }
    } else {
        return None;
    };
    let days = days_from_civil(y, m, d);
    let epoch = days * 86400 + h as i64 * 3600 + mi as i64 * 60 + sec as i64 - off as i64 * 60;
    Some((epoch, off))
}

fn parse_offset_minutes(s: &str) -> Option<i32> {
    let t = s.trim();
    if t.is_empty() { return None; }
    let (sign, rest) = match t.as_bytes()[0] {
        b'+' => (1, &t[1..]),
        b'-' => (-1, &t[1..]),
        _ => return None,
    };
    let (hh, mm) = if let Some(i) = rest.find(':') {
        (&rest[..i], &rest[i + 1..])
    } else if rest.len() <= 2 {
        (rest, "0")
    } else {
        (&rest[..2], &rest[2..])
    };
    if hh.is_empty() || mm.is_empty() || !hh.bytes().all(|c| c.is_ascii_digit()) || !mm.bytes().all(|c| c.is_ascii_digit()) { return None; }
    let h: i32 = hh.parse().ok()?;
    let m: i32 = mm.parse().ok()?;
    if h > 14 || m > 59 { return None; }
    Some((h * 60 + m) * sign)
}

/// 固定偏移子集：UTC / ±HH:MM / UTC±HH:MM / 常见 IANA 与 Windows 时区 id（无 DST 数据库，见文档偏差）。
pub fn tz_offset_minutes(tz: &str) -> Option<i32> {
    let t = tz.trim();
    if t.is_empty() { return None; }
    let lower = t.to_ascii_lowercase();
    match lower.as_str() {
        "utc" | "z" | "etc/utc" | "gmt" | "etc/gmt" | "utc+0" | "utc+00:00" | "utc-0" | "utc-00:00" => return Some(0),
        _ => {}
    }
    if let Some(rest) = lower.strip_prefix("utc").or_else(|| lower.strip_prefix("gmt")) {
        if let Some(o) = parse_offset_minutes(rest) { return Some(o); }
    }
    if lower.starts_with('+') || lower.starts_with('-') {
        if let Some(o) = parse_offset_minutes(&lower) { return Some(o); }
    }
    let known: &[(&str, i32)] = &[
        ("asia/shanghai", 480), ("asia/chongqing", 480), ("asia/hong_kong", 480), ("asia/taipei", 480),
        ("asia/tokyo", 540), ("asia/seoul", 540), ("asia/singapore", 480), ("asia/kolkata", 330),
        ("asia/calcutta", 330), ("asia/dubai", 240), ("asia/bangkok", 420), ("europe/london", 0),
        ("europe/paris", 60), ("europe/berlin", 60), ("europe/madrid", 60), ("europe/moscow", 180),
        ("america/new_york", -300), ("america/chicago", -360), ("america/denver", -420),
        ("america/los_angeles", -480), ("america/sao_paulo", -180), ("australia/sydney", 600),
        ("australia/perth", 480), ("pacific/auckland", 720),
        ("china standard time", 480), ("taipei standard time", 480), ("singapore standard time", 480),
        ("tokyo standard time", 540), ("korea standard time", 540), ("india standard time", 330),
        ("gmt standard time", 0), ("w. europe standard time", 60), ("central europe standard time", 60),
        ("romance standard time", 60), ("eastern standard time", -300), ("central standard time", -360),
        ("mountain standard time", -420), ("pacific standard time", -480),
        ("aus eastern standard time", 600), ("new zealand standard time", 720), ("russian standard time", 180),
    ];
    known.iter().find(|(k, _)| *k == lower).map(|(_, v)| *v)
}

fn valid_tz_text(s: &str) -> bool {
    !s.is_empty() && s.chars().count() <= 64
        && s.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '-' | '+' | '/' | '.' | ':' | ' '))
}

// ---------------------------------------------------------------- declaration parsing

#[derive(Clone, Debug)]
struct Decl {
    name: String,
    kind: String,
    value: Option<String>,
    timezone: Option<String>,
    seed: Option<String>,
    draw: Option<u64>,
    env: Option<String>,
    used_by: Vec<Value>,
    frozen: Option<bool>,
    raw: Value,
}

fn valid_var_name(s: &str) -> bool {
    let b = s.as_bytes();
    if b.is_empty() || b.len() > 48 { return false; }
    if !(b[0].is_ascii_lowercase()) { return false; }
    b.iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'_')
}

fn valid_used_by_entry(e: &Value, path: &str) -> Result<Value, CoreError> {
    let Some(o) = e.as_object() else {
        return Err(err_at("NF-VAR-004", path, "used_by[] 每项必须是对象 {slot?,path?,artifact?,anchor?}"));
    };
    let limits = [("slot", 128usize), ("path", 256), ("artifact", 256), ("anchor", 256)];
    let mut clean = Map::new();
    for (k, v) in o {
        let Some((_, lim)) = limits.iter().find(|(n, _)| *n == k.as_str()) else {
            return Err(err_at("NF-VAR-004", &format!("{path}.{k}"), format!("used_by 未知字段 {k}（允许 slot/path/artifact/anchor）")));
        };
        let Some(s) = v.as_str() else {
            return Err(err_at("NF-VAR-004", &format!("{path}.{k}"), format!("used_by.{k} 必须是非空 string")));
        };
        let t = s.trim();
        if t.is_empty() || t.chars().count() > *lim || t.chars().any(|c| c.is_control()) {
            return Err(err_at("NF-VAR-004", &format!("{path}.{k}"), format!("used_by.{k} 非法（空/含控制字符/超过 {lim} 字符）")));
        }
        clean.insert(k.clone(), json!(t));
    }
    if !clean.contains_key("slot") && !clean.contains_key("path") && !clean.contains_key("artifact") {
        return Err(err_at("NF-VAR-004", path, "used_by 条目至少给 slot / path / artifact 之一作为定位符"));
    }
    Ok(Value::Object(clean))
}

/// 解析声明数组（请求 variables 或 declaration.json 的 variables）；未知 kind / 缺 seed / 非法 used_by 直接拒绝。
fn parse_declarations(vars: &Value) -> Result<Vec<Decl>, CoreError> {
    let arr = match vars {
        Value::Array(a) => a,
        Value::Object(o) => match o.get("variables") {
            Some(Value::Array(a)) => a,
            _ => return Err(err_at("NF-VAR-004", "$.variables", "缺变量声明：variables 必须是非空数组")),
        },
        _ => return Err(err_at("NF-VAR-004", "$.variables", "variables 必须是非空数组")),
    };
    if arr.is_empty() {
        return Err(err_at("NF-VAR-004", "$.variables", "缺变量声明：variables 为空（不接受隐式系统 now/random）"));
    }
    if arr.len() > MAX_VARIABLES {
        return Err(err_at("NF-VAR-004", "$.variables", format!("variables 超过上限 {MAX_VARIABLES}")));
    }
    let allowed: [&str; 9] = ["name", "kind", "value", "timezone", "seed", "draw", "env", "used_by", "frozen"];
    let mut out: Vec<Decl> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    for (i, item) in arr.iter().enumerate() {
        let base = format!("$.variables[{i}]");
        let Some(o) = item.as_object() else {
            return Err(err_at("NF-VAR-004", &base, "变量声明必须是 JSON object"));
        };
        for k in o.keys() {
            if !allowed.contains(&k.as_str()) {
                return Err(err_at("NF-VAR-004", &format!("{base}.{k}"), format!("变量声明未知字段 {k}（允许 name/kind/value/timezone/seed/draw/env/used_by/frozen）")));
            }
        }
        let name = match o.get("name").and_then(Value::as_str) {
            Some(s) if valid_var_name(s) => s.to_string(),
            _ => return Err(err_at("NF-VAR-004", &format!("{base}.name"), "变量 name 必须匹配 ^[a-z][a-z0-9_]{0,47}$")),
        };
        if !seen.insert(name.clone()) {
            return Err(err_at("NF-VAR-004", &format!("{base}.name"), format!("变量 name 重复：{name}")));
        }
        let kind = match o.get("kind").and_then(Value::as_str) {
            Some(k) if KINDS.contains(&k) => k.to_string(),
            Some(k) => return Err(err_at("NF-VAR-004", &format!("{base}.kind"), format!("未知 kind：{k}（只允许 date|time|random|machine|env）"))),
            None => return Err(err_at("NF-VAR-004", &format!("{base}.kind"), "缺少 kind（date|time|random|machine|env）")),
        };
        let value: Option<String> = match o.get("value") {
            None | Some(Value::Null) => None,
            Some(Value::String(s)) if !s.is_empty() && s.chars().count() <= 256 && !s.chars().any(|c| c.is_control()) => Some(s.clone()),
            Some(_) => return Err(err_at("NF-VAR-004", &format!("{base}.value"), "value 必须是 1..256 字符的非空 string（不含控制字符）")),
        };
        let timezone: Option<String> = match o.get("timezone") {
            None | Some(Value::Null) => None,
            Some(Value::String(s)) if valid_tz_text(s) => {
                if tz_offset_minutes(s).is_none() {
                    return Err(err_at("NF-VAR-009", &format!("{base}.timezone"), format!("timezone 不支持：{s:?}（用 UTC / ±HH:MM / 内置常见 IANA 或 Windows 时区 id）")));
                }
                Some(s.clone())
            }
            Some(_) => return Err(err_at("NF-VAR-009", &format!("{base}.timezone"), "timezone 非法（空/过长/含非法字符）")),
        };
        let seed: Option<String> = match o.get("seed") {
            None | Some(Value::Null) => None,
            Some(Value::String(s)) if !s.trim().is_empty() && s.chars().count() <= 128 => Some(s.trim().to_string()),
            Some(Value::Number(n)) if n.is_i64() || n.is_u64() => Some(n.to_string()),
            Some(_) => return Err(err_at("NF-VAR-004", &format!("{base}.seed"), "seed 必须是非空 string 或 integer（<=128 字符）")),
        };
        let draw: Option<u64> = match o.get("draw") {
            None | Some(Value::Null) => None,
            Some(v) => match v.as_u64() {
                Some(n) if n <= 1_000_000 => Some(n),
                _ => return Err(err_at("NF-VAR-004", &format!("{base}.draw"), "draw 必须是 0..1000000 的整数")),
            },
        };
        let env: Option<String> = match o.get("env") {
            None | Some(Value::Null) => None,
            Some(Value::String(s)) if valid_env_name(s) => Some(s.clone()),
            Some(_) => return Err(err_at("NF-VAR-004", &format!("{base}.env"), "env 必须是环境变量名（^[A-Za-z_][A-Za-z0-9_]{0,63}$）")),
        };
        let frozen: Option<bool> = match o.get("frozen") {
            None | Some(Value::Null) => None,
            Some(Value::Bool(b)) => Some(*b),
            Some(_) => return Err(err_at("NF-VAR-004", &format!("{base}.frozen"), "frozen 必须是 boolean")),
        };
        let mut used_by: Vec<Value> = Vec::new();
        match o.get("used_by") {
            None | Some(Value::Null) => {}
            Some(Value::Array(a)) => {
                if a.len() > MAX_USED_BY {
                    return Err(err_at("NF-VAR-004", &format!("{base}.used_by"), format!("used_by 超过上限 {MAX_USED_BY}")));
                }
                for (j, e) in a.iter().enumerate() {
                    used_by.push(valid_used_by_entry(e, &format!("{base}.used_by[{j}]"))?);
                }
            }
            Some(_) => return Err(err_at("NF-VAR-004", &format!("{base}.used_by"), "used_by 必须是数组")),
        }
        // kind-specific
        match kind.as_str() {
            "date" => {
                if let Some(v) = &value {
                    if parse_date(v).is_none() {
                        return Err(err_at("NF-VAR-004", &format!("{base}.value"), format!("date 值必须是 canonical RFC3339 full-date YYYY-MM-DD：{v:?}")));
                    }
                }
            }
            "time" => {
                if let Some(v) = &value {
                    if parse_rfc3339(v).is_none() {
                        return Err(err_at("NF-VAR-004", &format!("{base}.value"), format!("time 值必须是 canonical RFC3339 date-time（含 offset，如 2026-12-18T09:30:00+08:00）：{v:?}")));
                    }
                }
            }
            "random" => {
                if seed.is_none() {
                    return Err(err_at("NF-VAR-004", &format!("{base}.seed"), format!("random 变量 {name} 缺 seed：随机必须由 seed 确定，不接受隐式随机")));
                }
                if let Some(v) = &value {
                    if !(v.len() == 16 && v.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))) {
                        return Err(err_at("NF-VAR-004", &format!("{base}.value"), format!("random 值必须是 16 位小写十六进制：{v:?}")));
                    }
                }
            }
            "machine" => {
                if let Some(v) = &value {
                    if !(v.starts_with("m_") && v.len() == 18 && v[2..].bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))) {
                        return Err(err_at("NF-VAR-004", &format!("{base}.value"), format!("machine 值必须是 m_<16 位小写十六进制>：{v:?}")));
                    }
                }
            }
            "env" => {
                if let Some(v) = &value {
                    if v.is_empty() || v.chars().count() > 256 || v.chars().any(|c| c.is_control()) {
                        return Err(err_at("NF-VAR-004", &format!("{base}.value"), "env 值必须是 1..256 字符的非空 string（不含控制字符）"));
                    }
                } else if env.is_none() {
                    return Err(err_at("NF-VAR-004", &format!("{base}.env"), "env 变量缺 env（环境变量名）且未给显式 value"));
                }
            }
            _ => {}
        }
        // declaration doc to persist (only explicit value kept; resolved clock value is never written back as config)
        let mut raw = Map::new();
        raw.insert("name".into(), json!(name));
        raw.insert("kind".into(), json!(kind));
        if let Some(v) = &value { raw.insert("value".into(), json!(v)); }
        if let Some(v) = &timezone { raw.insert("timezone".into(), json!(v)); }
        if let Some(v) = &seed { raw.insert("seed".into(), json!(v)); }
        if let Some(v) = draw { raw.insert("draw".into(), json!(v)); }
        if let Some(v) = &env { raw.insert("env".into(), json!(v)); }
        if let Some(v) = frozen { raw.insert("frozen".into(), json!(v)); }
        raw.insert("used_by".into(), Value::Array(used_by.clone()));
        out.push(Decl { name, kind, value, timezone, seed, draw, env, used_by, frozen, raw: Value::Object(raw) });
    }
    Ok(out)
}

fn valid_env_name(s: &str) -> bool {
    let b = s.as_bytes();
    if b.is_empty() || b.len() > 64 { return false; }
    if !(b[0].is_ascii_alphabetic() || b[0] == b'_') { return false; }
    b.iter().all(|c| c.is_ascii_alphanumeric() || *c == b'_')
}

/// 防止把密钥类环境变量采集进清单：按 _ 分段，任一段为敏感词即拒绝。
fn env_name_looks_secret(name: &str) -> bool {
    let up = name.to_ascii_uppercase();
    const BAD: [&str; 9] = ["KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL", "CREDENTIALS", "PRIVATE", "APIKEY"];
    up.split(|c: char| !c.is_ascii_alphanumeric())
        .any(|seg| !seg.is_empty() && BAD.contains(&seg))
        || up.contains("API_KEY")
        || up.contains("ACCESS_KEY")
        || up.contains("PRIVATE_KEY")
}

fn machine_id() -> String {
    let host = std::env::var("COMPUTERNAME").or_else(|_| std::env::var("HOSTNAME")).unwrap_or_else(|_| "unknown".to_string());
    let d = sha256_hex(format!("nf-var-machine:{}", host.trim().to_lowercase()).as_bytes());
    format!("m_{}", &d[..16])
}

fn random_value(seed: &str, name: &str, draw: u64) -> String {
    let d = sha256_hex(format!("nf-var-random:{seed}:{name}:{draw}").as_bytes());
    d[..16].to_string()
}

fn opt_at(req: &Value) -> Result<Option<(i64, i32, String)>, CoreError> {
    match req.get("at") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => match parse_rfc3339(s) {
            Some((ep, off)) => Ok(Some((ep, off, fmt_rfc3339(ep, off)))),
            None => Err(err_at("NF-VAR-001", "$.at", format!("at 必须是 RFC3339 date-time（含 Z 或 ±HH:MM offset）：{s:?}"))),
        },
        Some(_) => Err(err_at("NF-VAR-001", "$.at", "at 必须是 RFC3339 string")),
    }
}

// ---------------------------------------------------------------- manifest seal / integrity

pub fn variables_digest_of(manifest: &Value) -> Result<String, CoreError> {
    let vars = manifest.get("variables").ok_or_else(|| err("NF-VAR-002", "manifest 缺 variables"))?;
    let bytes = canonical_bytes(vars)?;
    Ok(sha256_hex(&bytes))
}

fn seal_manifest(vars: Vec<Value>, captured_at: &str, revision: u64) -> Result<Value, CoreError> {
    let mut doc = json!({
        "schema": "nf-runtime-variables/1",
        "captured_at": captured_at,
        "revision": revision,
        "variables": Value::Array(vars)
    });
    let d = variables_digest_of(&doc)?;
    doc["variables_digest"] = json!(d);
    doc["id"] = json!(format!("rv_{}", &d[..16]));
    Ok(doc)
}

fn manifest_issue(path: &str, msg: impl Into<String>) -> Value {
    json!({"code": "NF-VAR-002", "path": path, "message": msg.into(), "fix": fix_of("NF-VAR-002")})
}

/// 完整性：schema + variables_digest/id 复算 + 名称唯一 + kind 值 canonical + random seed/draw + used_by 定位符。
pub fn manifest_integrity_issues(manifest: &Value) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    let schema_issues = validate(RV_SCHEMA_NAME, manifest);
    if !schema_issues.is_empty() {
        for i in &schema_issues {
            out.push(manifest_issue(&i.path, format!("不满足 nf-runtime-variables/1：{}", i.message)));
        }
        return out;
    }
    let stored = manifest.get("variables_digest").and_then(Value::as_str).unwrap_or("");
    let computed = variables_digest_of(manifest).ok();
    if computed.as_deref() != Some(stored) {
        out.push(manifest_issue("$.variables_digest", format!("variables_digest 与复算不一致：stored {stored} computed {}", computed.clone().unwrap_or_default())));
    }
    if let Some(d) = &computed {
        let want = format!("rv_{}", &d[..16]);
        if manifest.get("id").and_then(Value::as_str) != Some(want.as_str()) {
            out.push(manifest_issue("$.id", format!("id 与 variables_digest 派生不一致（应为 {want}）")));
        }
    }
    let vars = manifest.get("variables").and_then(Value::as_array).cloned().unwrap_or_default();
    if vars.is_empty() || vars.len() > MAX_VARIABLES {
        out.push(manifest_issue("$.variables", format!("variables 条数必须在 1..{MAX_VARIABLES}")));
    }
    let mut names: BTreeSet<String> = BTreeSet::new();
    for (i, v) in vars.iter().enumerate() {
        let base = format!("$.variables[{i}]");
        let name = v.get("name").and_then(Value::as_str).unwrap_or("");
        if !names.insert(name.to_string()) {
            out.push(manifest_issue(&format!("{base}.name"), format!("变量 name 重复：{name}")));
        }
        let kind = v.get("kind").and_then(Value::as_str).unwrap_or("");
        let value = v.get("value").and_then(Value::as_str).unwrap_or("");
        let tz = v.get("timezone").and_then(Value::as_str);
        match kind {
            "date" => {
                if parse_date(value).is_none() {
                    out.push(manifest_issue(&format!("{base}.value"), format!("date 值不是 canonical RFC3339 full-date：{value:?}")));
                }
                match tz {
                    Some(t) => {
                        if !valid_tz_text(t) || tz_offset_minutes(t).is_none() {
                            out.push(manifest_issue(&format!("{base}.timezone"), format!("date 变量 timezone 非法/不支持：{t:?}")));
                        }
                    }
                    None => out.push(manifest_issue(&format!("{base}.timezone"), "date 变量必须有 timezone（RFC3339 canonical 需要明确时区）")),
                }
            }
            "time" => {
                match parse_rfc3339(value) {
                    Some((_, off)) => {
                        if let Some(t) = tz {
                            match tz_offset_minutes(t) {
                                Some(toff) => {
                                    if off != 0 && toff != off {
                                        out.push(manifest_issue(&format!("{base}.value"), format!("time 值 offset {off} 与 timezone {t}（{toff}）不一致")));
                                    } else if off == 0 && toff != 0 {
                                        out.push(manifest_issue(&format!("{base}.value"), format!("time 值 Z 与 timezone {t}（{toff}）不一致")));
                                    }
                                }
                                None => out.push(manifest_issue(&format!("{base}.timezone"), format!("time 变量 timezone 不支持：{t:?}"))),
                            }
                        } else {
                            out.push(manifest_issue(&format!("{base}.timezone"), "time 变量必须有 timezone（RFC3339 canonical 需要明确时区）"));
                        }
                    }
                    None => out.push(manifest_issue(&format!("{base}.value"), format!("time 值不是 canonical RFC3339 date-time：{value:?}"))),
                }
            }
            "random" => {
                if !(value.len() == 16 && value.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))) {
                    out.push(manifest_issue(&format!("{base}.value"), format!("random 值必须是 16 位小写十六进制：{value:?}")));
                }
                if v.get("seed").and_then(Value::as_str).map(|s| s.trim().is_empty()).unwrap_or(true) {
                    out.push(manifest_issue(&format!("{base}.seed"), "random 变量必须记录 seed"));
                }
                if v.get("draw").and_then(Value::as_u64).is_none() {
                    out.push(manifest_issue(&format!("{base}.draw"), "random 变量必须记录 draw 整数"));
                }
            }
            "machine" => {
                if !(value.starts_with("m_") && value.len() == 18 && value[2..].bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))) {
                    out.push(manifest_issue(&format!("{base}.value"), format!("machine 值必须是 m_<16hex>：{value:?}")));
                }
            }
            "env" => {
                if value.is_empty() || value.chars().count() > 256 {
                    out.push(manifest_issue(&format!("{base}.value"), "env 值必须是 1..256 字符"));
                }
                if let Some(e) = v.get("env").and_then(Value::as_str) {
                    if !valid_env_name(e) || env_name_looks_secret(e) {
                        out.push(manifest_issue(&format!("{base}.env"), format!("env 名非法或疑似密钥（不采集密钥）：{e}")));
                    }
                }
            }
            _ => out.push(manifest_issue(&format!("{base}.kind"), format!("未知 kind：{kind}"))),
        }
        if let Some(arr) = v.get("used_by").and_then(Value::as_array) {
            if arr.len() > MAX_USED_BY {
                out.push(manifest_issue(&format!("{base}.used_by"), format!("used_by 超过 {MAX_USED_BY} 条")));
            }
            for (j, e) in arr.iter().enumerate() {
                if let Some(o) = e.as_object() {
                    let has = ["slot", "path", "artifact"].iter().any(|k| o.get(*k).and_then(Value::as_str).map(|s| !s.trim().is_empty()).unwrap_or(false));
                    if !has {
                        out.push(manifest_issue(&format!("{base}.used_by[{j}]"), "used_by 条目至少需要 slot/path/artifact 之一作为定位符"));
                    }
                }
            }
        }
        if let Some(b) = v.get("frozen").and_then(Value::as_bool) {
            let _ = b;
        }
    }
    out
}

/// 校验并返回 (variables_digest, id)；失败抛 NF-VAR-002。
pub fn require_valid_manifest(manifest: &Value) -> Result<(String, String), CoreError> {
    let issues = manifest_integrity_issues(manifest);
    if let Some(i) = issues.first() {
        return Err(err_at("NF-VAR-002", i.get("path").and_then(Value::as_str).unwrap_or("$"),
            format!("运行时变量清单非法/被改：{}（共 {} 条）", i.get("message").and_then(Value::as_str).unwrap_or(""), issues.len())));
    }
    Ok((
        manifest.get("variables_digest").and_then(Value::as_str).unwrap_or("").to_string(),
        manifest.get("id").and_then(Value::as_str).unwrap_or("").to_string(),
    ))
}

/// 只有全部变量 frozen=true 的清单才能挂 run-lock / 用于确定性运行；否则 NF-VAR-011。
pub fn require_all_frozen(manifest: &Value) -> Result<(), CoreError> {
    let vars = manifest.get("variables").and_then(Value::as_array).cloned().unwrap_or_default();
    let unfrozen: Vec<String> = vars.iter()
        .filter(|v| v.get("frozen").and_then(Value::as_bool) != Some(true))
        .map(|v| v.get("name").and_then(Value::as_str).unwrap_or("").to_string())
        .collect();
    if !unfrozen.is_empty() {
        return Err(err_at("NF-VAR-011", "$.variables", format!("运行时变量未冻结：{}（先 nf var freeze/refresh 形成 frozen=true 的 active 清单，再挂 run）", unfrozen.join(", "))));
    }
    Ok(())
}

// ---------------------------------------------------------------- resolve

fn resolve_vars(decls: &[Decl], at: Option<&str>, frozen_force: bool, refresh: bool, prev: Option<&Value>) -> Result<(Vec<Value>, String), CoreError> {
    let (at_epoch, at_off, captured_at) = match at {
        Some(s) => {
            let (ep, off) = parse_rfc3339(s).ok_or_else(|| err_at("NF-VAR-001", "$.at", format!("at 不是 RFC3339：{s:?}")))?;
            (ep, off, fmt_rfc3339(ep, off))
        }
        None => (now_epoch(), 0, now_iso()),
    };
    let _ = at_off;
    let prev_vars = prev.map(|p| p.get("variables").and_then(Value::as_array).cloned().unwrap_or_default()).unwrap_or_default();
    let prev_var = |name: &str| -> Option<&Value> {
        prev_vars.iter().find(|v| v.get("name").and_then(Value::as_str) == Some(name))
    };
    let mut out: Vec<Value> = Vec::new();
    for d in decls {
        let mut v = Map::new();
        v.insert("name".into(), json!(d.name));
        v.insert("kind".into(), json!(d.kind));
        let (value, source): (String, &str);
        let mut tz_out: Option<String> = None;
        let mut seed_out: Option<String> = None;
        let mut draw_out: Option<u64> = None;
        let mut env_out: Option<String> = None;
        match d.kind.as_str() {
            "date" | "time" => {
                let tz = d.timezone.clone().unwrap_or_else(|| "UTC".to_string());
                let off = tz_offset_minutes(&tz).ok_or_else(|| err_at("NF-VAR-009", "$.variables", format!("timezone 不支持：{tz:?}")))?;
                if let Some(explicit) = &d.value {
                    if d.kind == "date" {
                        value = explicit.clone();
                    } else {
                        let (ep, voff) = parse_rfc3339(explicit).unwrap();
                        value = if d.timezone.is_some() { fmt_rfc3339(ep, off) } else { fmt_rfc3339(ep, voff) };
                    }
                    // 若仅给显式值且没给 timezone，记录值自身 offset 作为固定时区标签（UTC 记 Z）
                    let label = if d.timezone.is_some() {
                        tz.clone()
                    } else if d.kind == "date" {
                        "UTC".to_string()
                    } else if let Some((_, voff)) = parse_rfc3339(explicit) {
                        if voff == 0 { "UTC".to_string() } else { fmt_offset(voff) }
                    } else { "UTC".to_string() };
                    tz_out = Some(label);
                    source = "config";
                } else {
                    value = if d.kind == "date" { fmt_date(at_epoch, off) } else { fmt_rfc3339(at_epoch, off) };
                    tz_out = Some(tz);
                    source = "system";
                }
            }
            "random" => {
                let seed = d.seed.clone().ok_or_else(|| err_at("NF-VAR-004", "$.variables", format!("random 变量 {} 缺 seed", d.name)))?;
                let draw = if refresh {
                    match prev_var(&d.name).and_then(|p| p.get("draw").and_then(Value::as_u64)) {
                        Some(n) => n + 1,
                        None => d.draw.unwrap_or(0),
                    }
                } else {
                    d.draw.unwrap_or(0)
                };
                value = match &d.value {
                    Some(explicit) => explicit.clone(),
                    None => random_value(&seed, &d.name, draw),
                };
                source = if d.value.is_some() { "config" } else { "seed" };
                seed_out = Some(seed);
                draw_out = Some(draw);
            }
            "machine" => {
                value = match &d.value {
                    Some(explicit) => explicit.clone(),
                    None => machine_id(),
                };
                source = if d.value.is_some() { "config" } else { "system" };
            }
            "env" => {
                env_out = d.env.clone();
                match &d.value {
                    Some(explicit) => {
                        value = explicit.clone();
                        source = "config";
                    }
                    None => {
                        let name = d.env.clone().ok_or_else(|| err_at("NF-VAR-004", "$.variables", "env 变量缺 env 名且未给显式 value"))?;
                        if env_name_looks_secret(&name) {
                            return Err(err_at("NF-VAR-008", "$.variables", format!("拒绝采集疑似密钥环境变量 {name}（env 变量名含 KEY/TOKEN/SECRET/PASSWORD 等敏感段）")));
                        }
                        match std::env::var(&name) {
                            Ok(val) if !val.is_empty() => {
                                if val.chars().count() > 256 || val.chars().any(|c| c.is_control() && c != '\n' && c != '\t') {
                                    return Err(err_at("NF-VAR-008", "$.variables", format!("环境变量 {name} 的值过长或含控制字符（不接受作为变量值）")));
                                }
                                value = val;
                                source = "env";
                            }
                            Ok(_) => return Err(err_at("NF-VAR-008", "$.variables", format!("环境变量 {name} 为空，无法采集"))),
                            Err(_) => return Err(err_at("NF-VAR-008", "$.variables", format!("环境变量 {name} 未设置，无法采集（不隐式填默认值）"))),
                        }
                    }
                }
            }
            _ => return Err(err_at("NF-VAR-004", "$.variables", format!("未知 kind：{}", d.kind))),
        }
        v.insert("value".into(), json!(value));
        if let Some(tz) = tz_out { v.insert("timezone".into(), json!(tz)); }
        v.insert("frozen".into(), json!(if frozen_force { true } else { d.frozen.unwrap_or(false) }));
        v.insert("source".into(), json!(source));
        if let Some(s) = seed_out { v.insert("seed".into(), json!(s)); }
        if let Some(dr) = draw_out { v.insert("draw".into(), json!(dr)); }
        if let Some(e) = env_out { v.insert("env".into(), json!(e)); }
        v.insert("used_by".into(), Value::Array(d.used_by.clone()));
        out.push(Value::Object(v));
    }
    Ok((out, captured_at))
}

fn read_json_file(path: &Path) -> Option<Value> {
    let bytes = fs::read(path).ok()?;
    crate::canonical::parse_json_bytes(&bytes).ok()
}

fn decl_value_from_root(root: &Path) -> Result<Value, CoreError> {
    let p = root.join(RV_DIR).join(DECL_FILE);
    if !p.is_file() {
        return Err(err_at("NF-VAR-004", "$.variables", format!("缺变量声明：在 {} 不存在；用 --vars 给声明或用 nf var freeze --vars", p.display())));
    }
    match read_json_file(&p) {
        Some(v) => Ok(v),
        None => Err(err_at("NF-VAR-012", "$.variables", format!("声明文件不是合法 JSON：{}", p.display()))),
    }
}

fn read_manifest_file(path: &Path, what: &str) -> Result<Value, CoreError> {
    if !path.is_file() {
        return Err(err_at("NF-VAR-003", "$.manifest", format!("{what}不存在：{}", path.display())));
    }
    match read_json_file(path) {
        Some(v) => Ok(v),
        None => Err(err_at("NF-VAR-012", "$.manifest", format!("{what}不是合法 JSON：{}", path.display()))),
    }
}

/// 从请求解析运行时变量清单：manifest 对象 / lock 对象 / root+id（rv_… 或 active）/ path / root+run_dir。
fn manifest_from_request(req: &Value) -> Result<Value, CoreError> {
    if let Some(m) = req.get("manifest").filter(|v| v.is_object()) {
        return Ok(m.clone());
    }
    if let Some(id) = req.get("id").and_then(Value::as_str) {
        let root = match req.get("root").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
            Some(s) => PathBuf::from(s.replace('\\', "/")),
            None => return Err(err_at("NF-VAR-001", "$.root", "按 id 读运行时变量清单需要 root")),
        };
        let fname = if id == "active" {
            ACTIVE_FILE.to_string()
        } else if is_rv_id(id) {
            format!("{id}.json")
        } else {
            return Err(err_at("NF-VAR-001", "$.id", format!("rv id 非法：{id:?}（应为 rv_<16 位小写十六进制> 或 active）")));
        };
        let p = root.join(RV_DIR).join(&fname);
        return read_manifest_file(&p, "运行时变量清单");
    }
    if let Some(p) = req.get("path").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
        return read_manifest_file(Path::new(p), "运行时变量清单文件");
    }
    if let Some(lock) = req.get("lock").filter(|v| v.is_object()) {
        return match lock.get("runtime_variables").filter(|v| v.is_object()) {
            Some(rv) => Ok(rv.clone()),
            None => Err(err_at("NF-VAR-003", "$.lock.runtime_variables", "该 run-lock 未记录 runtime_variables（旧 run/显式换锁/未冻结变量）")),
        };
    }
    if let Some(rd) = req.get("run_dir").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
        let rp = Path::new(rd);
        let run_dir = if rp.is_absolute() {
            rp.to_path_buf()
        } else if let Some(root) = req.get("root").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
            PathBuf::from(root.replace('\\', "/")).join(rp)
        } else {
            rp.to_path_buf()
        };
        let lp = run_dir.join("lock.json");
        if !lp.is_file() {
            return Err(err_at("NF-VAR-003", "$.run_dir", format!("run 目录缺 lock.json：{}", run_dir.display())));
        }
        let lock = read_json_file(&lp).ok_or_else(|| err_at("NF-VAR-012", "$.run_dir", format!("lock.json 不是合法 JSON：{}", lp.display())))?;
        return match lock.get("runtime_variables").filter(|v| v.is_object()) {
            Some(rv) => Ok(rv.clone()),
            None => Err(err_at("NF-VAR-003", "$.run_dir", "该 run 的 lock.json 未记录 runtime_variables（旧 run/显式换锁/未冻结变量）")),
        };
    }
    Err(err_at("NF-VAR-001", "$", "需要 manifest / root+id / path / lock / run_dir（+root）之一"))
}

// ---------------------------------------------------------------- diff

fn var_field(v: &Value, f: &str) -> Value {
    v.get(f).cloned().unwrap_or(Value::Null)
}

pub fn diff_digest_of(diff: &Value) -> Result<String, CoreError> {
    let mut body = diff.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("diff_digest");
        o.remove("id");
    }
    Ok(sha256_hex(&canonical_bytes(&body)?))
}

/// 对已校验的两份清单做变量级 diff（按 name 对齐）。
pub fn diff_of_valid(old: &Value, new: &Value, old_d: &str, old_id: &str, new_d: &str, new_id: &str) -> Result<Value, CoreError> {
    let old_vars = old.get("variables").and_then(Value::as_array).cloned().unwrap_or_default();
    let new_vars = new.get("variables").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut om: BTreeMap<String, Value> = BTreeMap::new();
    for v in &old_vars {
        om.insert(v.get("name").and_then(Value::as_str).unwrap_or("").to_string(), v.clone());
    }
    let mut nm: BTreeMap<String, Value> = BTreeMap::new();
    for v in &new_vars {
        nm.insert(v.get("name").and_then(Value::as_str).unwrap_or("").to_string(), v.clone());
    }
    let mut names: BTreeSet<String> = BTreeSet::new();
    names.extend(om.keys().cloned());
    names.extend(nm.keys().cloned());
    let mut rows: Vec<Value> = Vec::new();
    let mut added: Vec<String> = Vec::new();
    let mut removed: Vec<String> = Vec::new();
    let mut changed: Vec<String> = Vec::new();
    let mut equal_rows = 0i64;
    let mut diff_rows = 0i64;
    for name in &names {
        match (om.get(name), nm.get(name)) {
            (Some(_), None) => {
                removed.push(name.clone());
                changed.push(name.clone());
                diff_rows += 1;
                rows.push(json!({"name": name, "state": "diff", "changed_fields": ["removed"]}));
            }
            (None, Some(_)) => {
                added.push(name.clone());
                changed.push(name.clone());
                diff_rows += 1;
                rows.push(json!({"name": name, "state": "diff", "changed_fields": ["added"]}));
            }
            (Some(a), Some(b)) => {
                let mut cf: Vec<Value> = Vec::new();
                for f in VAR_FIELDS {
                    if var_field(a, f) != var_field(b, f) {
                        cf.push(json!(f));
                    }
                }
                if cf.is_empty() {
                    equal_rows += 1;
                    rows.push(json!({"name": name, "state": "equal", "changed_fields": []}));
                } else {
                    diff_rows += 1;
                    changed.push(name.clone());
                    rows.push(json!({"name": name, "state": "diff", "changed_fields": cf}));
                }
            }
            _ => {}
        }
    }
    let equal = added.is_empty() && removed.is_empty() && changed.is_empty() && old_d == new_d;
    let state = if equal { "same" } else { "different" };
    let mut doc = json!({
        "schema": "nf-runtime-variables-diff/1",
        "old_id": old_id,
        "new_id": new_id,
        "old_digest": old_d,
        "new_digest": new_d,
        "equal": equal,
        "variables": rows,
        "added": added,
        "removed": removed,
        "changed": changed,
        "summary": {"total": names.len() as i64, "equal": equal_rows, "diff": diff_rows, "state": state}
    });
    let dd = diff_digest_of(&doc)?;
    doc["diff_digest"] = json!(dd);
    doc["id"] = json!(format!("vd_{}", &dd[..16]));
    if let Some(i) = validate(DIFF_SCHEMA_NAME, &doc).into_iter().next() {
        return Err(err("NF-VAR-002", format!("nf-runtime-variables-diff/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok(doc)
}

// ---------------------------------------------------------------- rebuild classification helpers

/// 归类优先级：blocked → variable_drift（old/new 变量不同）→ V6-41 environment 归类（旧语义不变）。
pub fn classification_with_variables(verdict: &str, env_comparison: &str, rv_comparison: Option<&str>) -> &'static str {
    if verdict == "blocked" { return "blocked"; }
    if rv_comparison == Some("different") { return "variable_drift"; }
    crate::environment::classify_verdict(verdict, env_comparison)
}

fn var_names(m: Option<&Value>) -> Vec<String> {
    m.and_then(|x| x.get("variables")).and_then(Value::as_array)
        .map(|a| a.iter().filter_map(|v| v.get("name").and_then(Value::as_str).map(String::from)).collect())
        .unwrap_or_default()
}

/// 构造 rebuild 报告的 runtime_variables 分析（baseline/rebuild 均为已校验清单或 null）。
pub fn variables_analysis(verdict: &str, baseline: Option<&Value>, rebuild: Option<&Value>) -> Result<Value, CoreError> {
    for (label, m) in [("baseline", baseline), ("rebuild", rebuild)] {
        if let Some(x) = m {
            if let Some(i) = manifest_integrity_issues(x).first() {
                return Err(err_at("NF-VAR-002", "$.runtime_variables", format!("{label} 运行时变量清单非法/被改：{}（path={}）",
                    i.get("message").and_then(Value::as_str).unwrap_or(""), i.get("path").and_then(Value::as_str).unwrap_or("$"))));
            }
        }
    }
    let (comparison, status, diff, changed_names, added, removed, reason): (&str, &str, Value, Vec<String>, Vec<String>, Vec<String>, String) = match (baseline, rebuild) {
        (None, None) => (
            "unknown", "unknown", Value::Null, Vec::new(), Vec::new(), Vec::new(),
            format!("verdict={verdict}：基线 run 未记录 runtime_variables，当前也无变量清单 → unknown（旧 run/未声明变量，不冒充 stable）。"),
        ),
        (Some(b), None) => {
            let removed = var_names(Some(b));
            let reason = format!("old/new runtime_variables 不同：当前无变量清单，基线有 {} 个变量（{}）→ variable_drift；先核对冻结/刷新设置。", removed.len(), removed.join(","));
            ("different", "variable_drift", Value::Null, removed.clone(), Vec::new(), removed, reason)
        }
        (None, Some(n)) => {
            let added = var_names(Some(n));
            let reason = format!("old/new runtime_variables 不同：基线 run 未记录 runtime_variables，当前有 {} 个变量（{}）→ variable_drift（旧 run 未记录，不能判 stable）。", added.len(), added.join(","));
            ("different", "variable_drift", Value::Null, added.clone(), added, Vec::new(), reason)
        }
        (Some(b), Some(n)) => {
            let bd = b.get("variables_digest").and_then(Value::as_str).unwrap_or("");
            let bi = b.get("id").and_then(Value::as_str).unwrap_or("");
            let nd = n.get("variables_digest").and_then(Value::as_str).unwrap_or("");
            let ni = n.get("id").and_then(Value::as_str).unwrap_or("");
            let d = diff_of_valid(b, n, bd, bi, nd, ni)?;
            let eq = d.get("equal").and_then(Value::as_bool).unwrap_or(false);
            let add: Vec<String> = d.get("added").and_then(Value::as_array).map(|a| a.iter().filter_map(Value::as_str).map(String::from).collect()).unwrap_or_default();
            let rem: Vec<String> = d.get("removed").and_then(Value::as_array).map(|a| a.iter().filter_map(Value::as_str).map(String::from).collect()).unwrap_or_default();
            let chg: Vec<String> = d.get("changed").and_then(Value::as_array).map(|a| a.iter().filter_map(Value::as_str).map(String::from).collect()).unwrap_or_default();
            if eq {
                (
                    "same", "stable", d, Vec::new(), Vec::new(), Vec::new(),
                    format!("old/new runtime_variables 相同（variables_digest={bd}）→ stable；变量未漂移。"),
                )
            } else {
                let mut parts: Vec<String> = Vec::new();
                if !chg.is_empty() { parts.push(format!("changed={}", chg.join(","))); }
                if !add.is_empty() { parts.push(format!("added={}", add.join(","))); }
                if !rem.is_empty() { parts.push(format!("removed={}", rem.join(","))); }
                (
                    "different", "variable_drift", d, chg.clone(), add, rem,
                    format!("old/new runtime_variables 不同（{}；old digest={bd} → new digest={nd}）→ variable_drift：先核对冻结/刷新设置，不要当成内容坏。", parts.join("；")),
                )
            }
        }
    };
    let mut doc = json!({
        "baseline": baseline.cloned().unwrap_or(Value::Null),
        "rebuild": rebuild.cloned().unwrap_or(Value::Null),
        "diff": diff,
        "comparison": comparison,
        "status": status,
        "changed_names": changed_names,
        "added": added,
        "removed": removed,
        "reason": reason
    });
    // 报告内嵌清单含 captured_at/revision：report_digest 覆盖它们（同 active 两次 rebuild→同报告；refresh 后→新报告）
    let _ = &mut doc;
    Ok(doc)
}

/// 报告带 runtime_variables 时检查其自洽（清单合法、comparison/status/diff/changed_names/added/removed 与重算一致）。
pub fn variables_report_issues(report: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    let Some(rv) = report.get("runtime_variables") else { return issues; };
    if !rv.is_object() {
        issues.push(issue("NF-RB-019", "$.runtime_variables", "runtime_variables 必须是对象"));
        return issues;
    }
    if report.get("classification").and_then(Value::as_str).is_none() {
        issues.push(issue("NF-RB-019", "$.classification", "报告带 runtime_variables 但缺 classification"));
    }
    let baseline = rv.get("baseline").filter(|v| v.is_object());
    let rebuild = rv.get("rebuild").filter(|v| v.is_object());
    for (key, m) in [("baseline", baseline), ("rebuild", rebuild)] {
        if let Some(x) = m {
            for i in manifest_integrity_issues(x) {
                issues.push(issue("NF-RB-019", &format!("$.runtime_variables.{key}"), format!("内嵌运行时变量清单非法/被改：{}", i.get("message").and_then(Value::as_str).unwrap_or(""))));
            }
        }
    }
    let raw_baseline_null = rv.get("baseline").map(Value::is_null).unwrap_or(false);
    let raw_rebuild_null = rv.get("rebuild").map(Value::is_null).unwrap_or(false);
    if baseline.is_none() && !raw_baseline_null {
        issues.push(issue("NF-RB-019", "$.runtime_variables.baseline", "baseline 必须是清单对象或 null"));
    }
    if rebuild.is_none() && !raw_rebuild_null {
        issues.push(issue("NF-RB-019", "$.runtime_variables.rebuild", "rebuild 必须是清单对象或 null"));
    }
    let comparison = rv.get("comparison").and_then(Value::as_str).unwrap_or("");
    let status = rv.get("status").and_then(Value::as_str).unwrap_or("");
    let diff = rv.get("diff");
    if diff.is_some() && !diff.map(Value::is_null).unwrap_or(true) && !diff.map(Value::is_object).unwrap_or(false) {
        issues.push(issue("NF-RB-019", "$.runtime_variables.diff", "diff 必须是对象或 null"));
    }
    let (want_cmp, want_status) = match (baseline, rebuild) {
        (None, None) => ("unknown", "unknown"),
        (Some(_), Some(_)) => {
            let bd = baseline.unwrap().get("variables_digest").and_then(Value::as_str).unwrap_or("");
            let nd = rebuild.unwrap().get("variables_digest").and_then(Value::as_str).unwrap_or("");
            if bd == nd { ("same", "stable") } else { ("different", "variable_drift") }
        }
        _ => ("different", "variable_drift"),
    };
    if comparison != want_cmp {
        issues.push(issue("NF-RB-019", "$.runtime_variables.comparison", format!("comparison={comparison} 与 baseline/rebuild 不一致（应 {want_cmp}）")));
    }
    if status != want_status {
        issues.push(issue("NF-RB-019", "$.runtime_variables.status", format!("status={status} 与 comparison 不一致（应 {want_status}）")));
    }
    let want_diff_null = !(baseline.is_some() && rebuild.is_some());
    if want_diff_null && !diff.map(Value::is_null).unwrap_or(true) {
        issues.push(issue("NF-RB-019", "$.runtime_variables.diff", "任一侧为 null 时 diff 必须为 null"));
    }
    if !want_diff_null {
        if diff.map(Value::is_null).unwrap_or(true) {
            issues.push(issue("NF-RB-019", "$.runtime_variables.diff", "两侧均为清单时必须有 diff"));
        } else if let (Some(b), Some(n), Some(d)) = (baseline, rebuild, diff) {
            let bd = b.get("variables_digest").and_then(Value::as_str).unwrap_or("");
            let bi = b.get("id").and_then(Value::as_str).unwrap_or("");
            let nd = n.get("variables_digest").and_then(Value::as_str).unwrap_or("");
            let ni = n.get("id").and_then(Value::as_str).unwrap_or("");
            match diff_of_valid(b, n, bd, bi, nd, ni) {
                Ok(re) => {
                    if re.get("diff_digest") != d.get("diff_digest") {
                        issues.push(issue("NF-RB-019", "$.runtime_variables.diff", "embedded diff 与 baseline/rebuild 重新 diff 的 diff_digest 不一致"));
                    }
                }
                Err(e) => issues.push(issue("NF-RB-019", "$.runtime_variables.diff", format!("重算 runtime_variables diff 失败：{}", e.message))),
            }
        }
    }
    // changed_names / added / removed 一致性
    let (want_changed, want_added, want_removed): (Vec<String>, Vec<String>, Vec<String>) = match (baseline, rebuild) {
        (None, None) => (Vec::new(), Vec::new(), Vec::new()),
        (Some(b), None) => { let r = var_names(Some(b)); (r.clone(), Vec::new(), r) }
        (None, Some(n)) => { let a = var_names(Some(n)); (a.clone(), a, Vec::new()) }
        (Some(b), Some(n)) => {
            let d = diff_of_valid(b, n, b.get("variables_digest").and_then(Value::as_str).unwrap_or(""), b.get("id").and_then(Value::as_str).unwrap_or(""), n.get("variables_digest").and_then(Value::as_str).unwrap_or(""), n.get("id").and_then(Value::as_str).unwrap_or("")).unwrap_or(Value::Null);
            let ch = d.get("changed").and_then(Value::as_array).cloned().unwrap_or_default().iter().filter_map(Value::as_str).map(String::from).collect::<Vec<_>>();
            let ad = d.get("added").and_then(Value::as_array).cloned().unwrap_or_default().iter().filter_map(Value::as_str).map(String::from).collect::<Vec<_>>();
            let rm = d.get("removed").and_then(Value::as_array).cloned().unwrap_or_default().iter().filter_map(Value::as_str).map(String::from).collect::<Vec<_>>();
            (ch, ad, rm)
        }
    };
    let arr = |key: &str| -> Vec<String> {
        rv.get(key).and_then(Value::as_array).cloned().unwrap_or_default().iter().filter_map(Value::as_str).map(String::from).collect()
    };
    if arr("changed_names") != want_changed {
        issues.push(issue("NF-RB-019", "$.runtime_variables.changed_names", "changed_names 与 baseline/rebuild 重算不一致"));
    }
    if arr("added") != want_added {
        issues.push(issue("NF-RB-019", "$.runtime_variables.added", "added 与 baseline/rebuild 重算不一致"));
    }
    if arr("removed") != want_removed {
        issues.push(issue("NF-RB-019", "$.runtime_variables.removed", "removed 与 baseline/rebuild 重算不一致"));
    }
    issues
}

// ---------------------------------------------------------------- ops: read-only

pub fn var_resolve_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err_at("NF-VAR-001", "$", "var-resolve 请求必须是 JSON object"));
    }
    let vars: Value = if let Some(v) = req.get("variables") {
        v.clone()
    } else if let Some(root) = req.get("root").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
        decl_value_from_root(&PathBuf::from(root.replace('\\', "/")))?
    } else {
        return Err(err_at("NF-VAR-004", "$.variables", "缺变量声明：给 variables（非空数组）或 root（读 runtime-variables/declaration.json）"));
    };
    let decls = parse_declarations(&vars)?;
    let at = opt_at(req)?;
    let at_s = at.as_ref().map(|x| x.2.as_str());
    let (vars_out, captured_at) = resolve_vars(&decls, at_s, false, false, None)?;
    let doc = seal_manifest(vars_out, &captured_at, 1)?;
    let iv = manifest_integrity_issues(&doc);
    if let Some(i) = iv.first() {
        return Err(err_at("NF-VAR-002", i.get("path").and_then(Value::as_str).unwrap_or("$"),
            format!("nf-runtime-variables/1 自检失败：{}", i.get("message").and_then(Value::as_str).unwrap_or(""))));
    }
    Ok((0, doc))
}

pub fn var_show_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err_at("NF-VAR-001", "$", "var-show 请求必须是 JSON object"));
    }
    let manifest = manifest_from_request(req)?;
    let iv = manifest_integrity_issues(&manifest);
    if let Some(i) = iv.first() {
        return Err(err_at("NF-VAR-002", i.get("path").and_then(Value::as_str).unwrap_or("$"),
            format!("运行时变量清单非法/被改：{}（共 {} 条）", i.get("message").and_then(Value::as_str).unwrap_or(""), iv.len())));
    }
    Ok((0, manifest))
}

pub fn var_diff_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err_at("NF-VAR-001", "$", "var-diff 请求必须是 JSON object"));
    }
    let old = req.get("old").filter(|v| v.is_object()).ok_or_else(|| err_at("NF-VAR-001", "$.old", "缺 old（nf-runtime-variables/1 对象）"))?;
    let new = req.get("new").filter(|v| v.is_object()).ok_or_else(|| err_at("NF-VAR-001", "$.new", "缺 new（nf-runtime-variables/1 对象）"))?;
    let (od, oi) = require_valid_manifest(old)?;
    let (nd, ni) = require_valid_manifest(new)?;
    let d = diff_of_valid(old, new, &od, &oi, &nd, &ni)?;
    Ok((0, d))
}

fn status_from_targets(root: Option<&Path>, baseline_view: Option<&Value>) -> bool {
    let _ = (root, baseline_view);
    false
}

pub fn var_usage_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err_at("NF-VAR-001", "$", "var-usage 请求必须是 JSON object"));
    }
    let manifest = manifest_from_request(req)?;
    let (digest, id) = require_valid_manifest(&manifest)?;
    // 可选 artifact 核验：root + run_dir（run_dir 相对则 root.join）
    let mut check_dir: Option<PathBuf> = None;
    if let Some(rd) = req.get("run_dir").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
        let rp = Path::new(rd);
        let p = if rp.is_absolute() {
            rp.to_path_buf()
        } else if let Some(root) = req.get("root").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
            PathBuf::from(root.replace('\\', "/")).join(rp)
        } else {
            // manifest 来源不是 run_dir（例如 manifest+run_dir 相对路径）→ 需要 root
            if req.get("manifest").is_some() || req.get("path").is_some() || req.get("id").is_some() {
                return Err(err_at("NF-VAR-001", "$.root", "给 run_dir 做 artifact 核验时，run_dir 相对路径需要 root"));
            }
            rp.to_path_buf()
        };
        if !p.is_dir() {
            return Err(err_at("NF-VAR-003", "$.run_dir", format!("run 目录不存在：{}", p.display())));
        }
        check_dir = Some(p);
    }
    let checked = check_dir.is_some();
    let root_p: Option<PathBuf> = req.get("root").and_then(Value::as_str).filter(|s| !s.trim().is_empty()).map(|s| PathBuf::from(s.replace('\\', "/")));
    let vars = manifest.get("variables").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut vrows: Vec<Value> = Vec::new();
    let mut locations: Vec<Value> = Vec::new();
    let (mut resolved_n, mut unresolved_n, mut unverified_n, mut no_artifact_n) = (0i64, 0i64, 0i64, 0i64);
    for v in &vars {
        let name = v.get("name").and_then(Value::as_str).unwrap_or("").to_string();
        let value = v.get("value").and_then(Value::as_str).unwrap_or("").to_string();
        let used_by = v.get("used_by").and_then(Value::as_array).cloned().unwrap_or_default();
        let mut urows: Vec<Value> = Vec::new();
        for e in &used_by {
            let slot = e.get("slot").and_then(Value::as_str);
            let path = e.get("path").and_then(Value::as_str);
            let artifact = e.get("artifact").and_then(Value::as_str);
            let anchor = e.get("anchor").and_then(Value::as_str);
            let mut resolved: Option<bool> = None;
            let mut reason: Option<String> = None;
            let mut artifact_path: Option<String> = None;
            if let Some(a) = artifact {
                if let Some(dir) = &check_dir {
                    if crate::fsutil::validate_rel_path(a).is_err() {
                        resolved = Some(false);
                        reason = Some("unsafe_artifact_path".to_string());
                    } else {
                        let mut p = dir.clone();
                        for seg in a.split('/') { p.push(seg); }
                        if p.is_file() {
                            resolved = Some(true);
                            let rel = if let Some(root) = &root_p {
                                p.strip_prefix(root).ok().map(|x| x.to_string_lossy().replace('\\', "/"))
                                    .unwrap_or_else(|| p.to_string_lossy().replace('\\', "/"))
                            } else {
                                p.to_string_lossy().replace('\\', "/")
                            };
                            artifact_path = Some(rel);
                        } else {
                            resolved = Some(false);
                            reason = Some("artifact_not_found".to_string());
                        }
                    }
                }
            }
            match resolved {
                Some(true) => resolved_n += 1,
                Some(false) => unresolved_n += 1,
                None => { unverified_n += 1; if artifact.is_none() { no_artifact_n += 1; } }
            }
            urows.push(json!({
                "slot": slot, "path": path, "artifact": artifact, "anchor": anchor,
                "resolved": resolved, "reason": reason
            }));
            locations.push(json!({
                "variable": name, "value": value,
                "slot": slot, "path": path, "artifact": artifact, "anchor": anchor,
                "resolved": resolved, "reason": reason, "artifact_path": artifact_path
            }));
        }
        vrows.push(json!({
            "name": name,
            "kind": v.get("kind").cloned().unwrap_or(Value::Null),
            "value": value,
            "frozen": v.get("frozen").and_then(Value::as_bool).unwrap_or(false),
            "source": v.get("source").cloned().unwrap_or(Value::Null),
            "used_by": urows
        }));
    }
    let doc = json!({
        "schema": "nf-variable-usage/1",
        "id": id,
        "variables_digest": digest,
        "artifact_checked": checked,
        "variables": vrows,
        "locations": locations,
        "summary": {
            "variables": vars.len() as i64,
            "locations": locations.len() as i64,
            "resolved": resolved_n,
            "unresolved": unresolved_n,
            "unverified": unverified_n,
            "locations_without_artifact": no_artifact_n
        }
    });
    if let Some(i) = validate(USAGE_SCHEMA_NAME, &doc).into_iter().next() {
        return Err(err("NF-VAR-002", format!("nf-variable-usage/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, doc))
}

fn count_occurrences(hay: &str, needle: &str) -> usize {
    if needle.is_empty() { return 0; }
    hay.match_indices(needle).count()
}

pub fn var_audit_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err_at("NF-VAR-001", "$", "var-audit 请求必须是 JSON object"));
    }
    let manifest = manifest_from_request(req)?;
    let (digest, id) = require_valid_manifest(&manifest)?;
    let vars = manifest.get("variables").and_then(Value::as_array).cloned().unwrap_or_default();
    // 扫描目录：优先 req.run_dir（+可选 root）；否则未检查
    let mut scan_dir: Option<(PathBuf, String)> = None;
    if let Some(rd) = req.get("run_dir").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
        let rp = Path::new(rd);
        let p = if rp.is_absolute() {
            rp.to_path_buf()
        } else if let Some(root) = req.get("root").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
            PathBuf::from(root.replace('\\', "/")).join(rp)
        } else {
            rp.to_path_buf()
        };
        if !p.is_dir() {
            return Err(err_at("NF-VAR-003", "$.run_dir", format!("run 目录不存在：{}", p.display())));
        }
        scan_dir = Some((p, rd.trim().to_string()));
    }
    // 收集要扫的 artifact：固定内容产物 + used_by 里声明的 artifact
    let mut artifact_names: Vec<String> = AUDIT_ARTIFACTS.iter().map(|s| s.to_string()).collect();
    let mut used_artifacts: BTreeSet<String> = BTreeSet::new();
    for v in &vars {
        if let Some(ub) = v.get("used_by").and_then(Value::as_array) {
            for e in ub {
                if let Some(a) = e.get("artifact").and_then(Value::as_str) {
                    used_artifacts.insert(a.to_string());
                    if !artifact_names.iter().any(|x| x == a) { artifact_names.push(a.to_string()); }
                }
            }
        }
    }
    let mut artifacts: Vec<Value> = Vec::new();
    let mut contents: BTreeMap<String, String> = BTreeMap::new();
    if let Some((dir, _)) = &scan_dir {
        for a in &artifact_names {
            let mut p = dir.clone();
            let safe = crate::fsutil::validate_rel_path(a).is_ok();
            let mut exists = false;
            let mut bytes_n = 0usize;
            if safe {
                for seg in a.split('/') { p.push(seg); }
                if p.is_file() {
                    exists = true;
                    if let Ok(b) = fs::read(&p) {
                        bytes_n = b.len();
                        if b.len() <= AUDIT_MAX_BYTES {
                            contents.insert(a.clone(), String::from_utf8_lossy(&b).to_string());
                        }
                    }
                }
            }
            artifacts.push(json!({"artifact": a, "exists": exists, "bytes": bytes_n}));
        }
    }
    let mut matches: Vec<Value> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    let (mut occurrences_n, mut reported_n, mut unreported_n, mut unresolved_n, mut declared_missing_n) = (0i64, 0i64, 0i64, 0i64, 0i64);
    let mut seen_unresolved: BTreeSet<(String, String)> = BTreeSet::new();
    for v in &vars {
        let name = v.get("name").and_then(Value::as_str).unwrap_or("").to_string();
        let value = v.get("value").and_then(Value::as_str).unwrap_or("").to_string();
        let used_by = v.get("used_by").and_then(Value::as_array).cloned().unwrap_or_default();
        let declared_artifacts: BTreeSet<String> = used_by.iter().filter_map(|e| e.get("artifact").and_then(Value::as_str).map(String::from)).collect();
        let scan_value = value.chars().count() >= 3;
        if let Some((_, _)) = &scan_dir {
            // 声明 artifact 不存在 → NF-VAR-021
            for a in &declared_artifacts {
                if !used_artifacts.contains(a) { continue; }
                let exists = artifacts.iter().any(|x| x.get("artifact").and_then(Value::as_str) == Some(a.as_str()) && x.get("exists").and_then(Value::as_bool) == Some(true));
                if !exists && seen_unresolved.insert((name.clone(), a.clone())) {
                    unresolved_n += 1;
                    issues.push(json!({
                        "code": "NF-VAR-021", "severity": "warn", "variable": name, "artifact": a,
                        "message": format!("变量 {name} 的 used_by 指向的 artifact {a} 不存在（声明位置无法定位）"),
                        "fix": fix_of("NF-VAR-021")
                    }));
                }
            }
            // 只在固定内容产物里统计出现（自定义 artifact 也统计）
            for a in &artifact_names {
                let Some(text) = contents.get(a) else { continue };
                let n = if scan_value { count_occurrences(text, &value) } else { 0 };
                let declared = declared_artifacts.contains(a);
                if n > 0 {
                    occurrences_n += n as i64;
                    if declared { reported_n += n as i64; } else { unreported_n += n as i64; }
                    matches.push(json!({"variable": name, "artifact": a, "occurrences": n, "declared": declared}));
                    if !declared {
                        issues.push(json!({
                            "code": "NF-VAR-020", "severity": "warn", "variable": name, "artifact": a,
                            "message": format!("变量 {name} 的值在 {a} 出现 {n} 次，但 used_by 未声明该 artifact（未记录的用法）"),
                            "fix": fix_of("NF-VAR-020")
                        }));
                    }
                } else if declared && scan_value && contents.contains_key(a) {
                    declared_missing_n += 1;
                    issues.push(json!({
                        "code": "NF-VAR-022", "severity": "warn", "variable": name, "artifact": a,
                        "message": format!("变量 {name} 的 used_by 声明用在该 artifact（{a}），但 artifact 中未找到值 {value:?}（声明与内容不符或值已不同）"),
                        "fix": fix_of("NF-VAR-022")
                    }));
                }
            }
        }
    }
    let verdict = if scan_dir.is_none() { "not_checked" } else if issues.is_empty() { "pass" } else { "warn" };
    let doc = json!({
        "schema": "nf-variable-audit/1",
        "id": id,
        "variables_digest": digest,
        "run_dir": scan_dir.as_ref().map(|(_, s)| s.clone()),
        "artifacts": artifacts,
        "matches": matches,
        "issues": issues,
        "summary": {
            "variables": vars.len() as i64,
            "artifacts": artifacts.len() as i64,
            "occurrences": occurrences_n,
            "reported": reported_n,
            "unreported": unreported_n,
            "unresolved": unresolved_n,
            "declared_missing": declared_missing_n
        },
        "verdict": verdict
    });
    if let Some(i) = validate(AUDIT_SCHEMA_NAME, &doc).into_iter().next() {
        return Err(err("NF-VAR-002", format!("nf-variable-audit/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, doc))
}

pub fn var_list_op(req: &Value) -> OpOutcome {
    let root = match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => PathBuf::from(s.replace('\\', "/")),
        _ => return Err(err_at("NF-VAR-001", "$.root", "缺 root（数据根路径，非空 string）")),
    };
    let dir = root.join(RV_DIR);
    let mut invalid: Vec<Value> = Vec::new();
    let mut snapshots: Vec<Value> = Vec::new();
    let mut active_id: Option<String> = None;
    let mut active_digest: Option<String> = None;
    let mut active_valid = true;
    let mut active_seen = false;
    let mut files: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        for ent in rd.flatten() {
            let p = ent.path();
            if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") { files.push(p); }
        }
    }
    files.sort();
    for p in files {
        let stem = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
        let rel = format!("{RV_DIR}/{stem}.json");
        if stem == "active" || stem == "declaration" { continue; }
        if !is_rv_id(&stem) {
            invalid.push(json!({"path": rel, "code": "NF-VAR-012", "message": "文件名不是 rv_<16 位小写十六进制>.json"}));
            continue;
        }
        let Some(m) = read_json_file(&p) else {
            invalid.push(json!({"path": rel, "code": "NF-VAR-012", "message": "快照文件不是合法 JSON 或读不到"}));
            continue;
        };
        let is = manifest_integrity_issues(&m);
        let vars = m.get("variables").and_then(Value::as_array).cloned().unwrap_or_default();
        let names: Vec<Value> = vars.iter().filter_map(|v| v.get("name").and_then(Value::as_str).map(|s| json!(s))).collect();
        let frozen_all = !vars.is_empty() && vars.iter().all(|v| v.get("frozen").and_then(Value::as_bool) == Some(true));
        snapshots.push(json!({
            "id": m.get("id").and_then(Value::as_str).unwrap_or(&stem),
            "variables_digest": m.get("variables_digest").and_then(Value::as_str).unwrap_or(""),
            "captured_at": m.get("captured_at").and_then(Value::as_str).unwrap_or(""),
            "revision": m.get("revision").and_then(Value::as_u64).unwrap_or(1),
            "variable_count": vars.len() as i64,
            "names": names,
            "frozen_all": frozen_all,
            "valid": is.is_empty(),
            "issues_count": is.len() as i64,
            "path": rel
        }));
    }
    // active
    let ap = dir.join(ACTIVE_FILE);
    if ap.is_file() {
        active_seen = true;
        match read_json_file(&ap) {
            Some(m) => {
                let is = manifest_integrity_issues(&m);
                active_valid = is.is_empty();
                active_id = m.get("id").and_then(Value::as_str).map(String::from);
                active_digest = m.get("variables_digest").and_then(Value::as_str).map(String::from);
                if !active_valid {
                    invalid.push(json!({"path": format!("{RV_DIR}/{ACTIVE_FILE}"), "code": "NF-VAR-002", "message": format!("active.json 非法/被改（{} 条）", is.len())}));
                }
            }
            None => {
                active_valid = false;
                invalid.push(json!({"path": format!("{RV_DIR}/{ACTIVE_FILE}"), "code": "NF-VAR-012", "message": "active.json 不是合法 JSON 或读不到"}));
            }
        }
    }
    let _ = active_seen;
    // runs/*/*/lock.json runtime_variables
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
            invalid.push(json!({"path": rel_lock, "code": "NF-VAR-012", "message": "lock.json 不是合法 JSON 或读不到"}));
            continue;
        };
        let rj = read_json_file(&run_dir.join("run.json"));
        let run_id = rj.as_ref().and_then(|v| v.get("run_id")).and_then(Value::as_str).map(String::from)
            .unwrap_or_else(|| run_dir.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string());
        let order_id = rj.as_ref().and_then(|v| v.pointer("/order_ref/order_id")).and_then(Value::as_str).map(String::from)
            .or_else(|| lock.pointer("/order_ref/order_id").and_then(Value::as_str).map(String::from));
        match lock.get("runtime_variables").filter(|v| v.is_object()) {
            Some(rv) => {
                let is = manifest_integrity_issues(rv);
                let names: Vec<Value> = rv.get("variables").and_then(Value::as_array).map(|a| a.iter().filter_map(|v| v.get("name").and_then(Value::as_str).map(|s| json!(s))).collect()).unwrap_or_default();
                runs.push(json!({
                    "run_id": run_id, "run_dir": rel_run, "order_id": order_id,
                    "has_runtime_variables": true,
                    "variables_id": rv.get("id").and_then(Value::as_str),
                    "variables_digest": rv.get("variables_digest").and_then(Value::as_str),
                    "names": names,
                    "valid": is.is_empty()
                }));
            }
            None => runs.push(json!({
                "run_id": run_id, "run_dir": rel_run, "order_id": order_id,
                "has_runtime_variables": false, "variables_id": Value::Null, "variables_digest": Value::Null,
                "names": [], "valid": true
            })),
        }
    }
    snapshots.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    let doc = json!({
        "schema": "nf-runtime-variables-list/1",
        "root": root.display().to_string(),
        "active_id": active_id,
        "active_digest": active_digest,
        "active_valid": active_valid,
        "count": snapshots.len() as i64,
        "snapshots": snapshots,
        "runs_count": runs.len() as i64,
        "runs": runs,
        "invalid": invalid
    });
    if let Some(i) = validate(LIST_SCHEMA_NAME, &doc).into_iter().next() {
        return Err(err("NF-VAR-002", format!("nf-runtime-variables-list/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, doc))
}

// ---------------------------------------------------------------- ops: write (freeze / refresh)

fn atomic_write(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err("NF-VAR-008", format!("创建 {} 目录失败：{e}", dir.display())));
    }
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-VAR-008", format!("写临时文件失败：{e}")));
    }
    if let Err(e) = fs::rename(&tmp, path) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-VAR-008", format!("落盘失败（{}）：{e}", path.display())));
    }
    Ok(())
}

fn atomic_write_json(path: &Path, value: &Value) -> Result<(), CoreError> {
    let bytes = canonical_bytes(value).map_err(|e| err("NF-VAR-008", format!("canonical 序列化失败：{}", e.message)))?;
    atomic_write(path, &bytes)
}

fn config_equal(a: &Value, b: &Value) -> bool {
    let av = a.get("variables").and_then(Value::as_array).cloned().unwrap_or_default();
    let bv = b.get("variables").and_then(Value::as_array).cloned().unwrap_or_default();
    if av.len() != bv.len() { return false; }
    for (x, y) in av.iter().zip(bv.iter()) {
        if x.get("name") != y.get("name") { return false; }
        // draw 是刷新状态不是配置：refresh 后再次 freeze 同声明应幂等返回当前冻结值（保留 refreshed draw）
        for f in ["kind", "timezone", "frozen", "source", "seed", "env", "used_by"] {
            if var_field(x, f) != var_field(y, f) { return false; }
        }
    }
    true
}

fn var_write_op(req: &Value, action: &str) -> OpOutcome {
    if !req.is_object() {
        return Err(err_at("NF-VAR-001", "$", format!("var-{action} 请求必须是 JSON object")));
    }
    let root = match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => PathBuf::from(s.replace('\\', "/")),
        _ => return Err(err_at("NF-VAR-001", "$.root", "缺 root（数据根路径，非空 string）")),
    };
    if !matches!(req.get("confirm"), Some(Value::Bool(true))) {
        return Err(err_at("NF-VAR-005", "$.confirm", "冻结/刷新运行时变量被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）"));
    }
    let reason = match req.get("reason").and_then(Value::as_str) {
        Some(s) if !s.trim().is_empty() => s.trim().to_string(),
        _ => return Err(err_at("NF-VAR-006", "$.reason", "冻结/刷新运行时变量被拒绝：--reason 为空")),
    };
    let vars: Value = match req.get("variables") {
        Some(v) if !v.is_null() => v.clone(),
        _ => decl_value_from_root(&root)?,
    };
    let decls = parse_declarations(&vars)?;
    let at = opt_at(req)?;
    let at_s = at.as_ref().map(|x| x.2.as_str());
    let dir = root.join(RV_DIR);
    let active_path = dir.join(ACTIVE_FILE);
    let prev = if active_path.is_file() {
        match read_json_file(&active_path) {
            Some(v) => {
                let iv = manifest_integrity_issues(&v);
                if let Some(i) = iv.first() {
                    return Err(err_at("NF-VAR-007", "$.active", format!("active.json 已损坏/被改（{}）：拒绝在其上冻结/刷新；从备份恢复或删除后重新 freeze", i.get("message").and_then(Value::as_str).unwrap_or(""))));
                }
                Some(v)
            }
            None => return Err(err_at("NF-VAR-007", "$.active", "active.json 不是合法 JSON：拒绝覆盖，从备份恢复或处理后重试")),
        }
    } else {
        None
    };
    let prev_id = prev.as_ref().and_then(|p| p.get("id").and_then(Value::as_str)).map(String::from);
    let prev_digest = prev.as_ref().and_then(|p| p.get("variables_digest").and_then(Value::as_str)).map(String::from);
    let prev_rev = prev.as_ref().and_then(|p| p.get("revision").and_then(Value::as_u64)).unwrap_or(0);
    let decl_doc = json!({"variables": Value::Array(decls.iter().map(|d| d.raw.clone()).collect())});
    let decl_path = dir.join(DECL_FILE);

    if action == "freeze" {
        let (fresh_vars, captured_at) = resolve_vars(&decls, at_s, true, false, prev.as_ref())?;
        let fresh = seal_manifest(fresh_vars, &captured_at, if prev.is_some() { prev_rev + 1 } else { 1 })?;
        // 同配置已冻结 → 幂等，保留原值/原 digest（不重解析时钟）
        if let Some(p) = &prev {
            if config_equal(p, &fresh) {
                let pid = p.get("id").and_then(Value::as_str).unwrap_or("").to_string();
                let snap = dir.join(format!("{pid}.json"));
                let snap_rel = if snap.is_file() { Some(format!("{RV_DIR}/{pid}.json")) } else { None };
                let receipt = json!({
                    "schema": "nf-runtime-variables-operation/1", "action": "freeze", "ok": true,
                    "already": true, "changed": false,
                    "id": p.get("id"), "variables_digest": p.get("variables_digest"),
                    "captured_at": p.get("captured_at"), "revision": p.get("revision").and_then(Value::as_u64).unwrap_or(1),
                    "previous_id": prev_id, "previous_digest": prev_digest,
                    "active_path": format!("{RV_DIR}/{ACTIVE_FILE}"), "snapshot_path": snap_rel,
                    "declaration_path": if decl_path.is_file() { Some(format!("{RV_DIR}/{DECL_FILE}")) } else { None },
                    "at": at.as_ref().map(|x| x.2.clone()).unwrap_or_else(now_iso),
                    "by": req.get("by").and_then(Value::as_str).map(|s| s.trim()).filter(|s| !s.is_empty()).unwrap_or("local"),
                    "reason": reason, "confirm": true, "manifest": p
                });
                if let Some(i) = validate(OP_SCHEMA_NAME, &receipt).into_iter().next() {
                    return Err(err("NF-VAR-002", format!("nf-runtime-variables-operation/1 自检失败：{}（path={}）", i.message, i.path)));
                }
                return Ok((0, receipt));
            }
        }
        let new = fresh;
        return finish_write(req, &root, &dir, action, &new, &decl_doc, &decl_path, None, at.as_ref().map(|x| x.2.as_str()), &reason, &prev_id, &prev_digest);
    }
    // refresh
    let (fresh_vars, captured_at) = resolve_vars(&decls, at_s, true, true, prev.as_ref())?;
    let fresh = seal_manifest(fresh_vars, &captured_at, if prev.is_some() { prev_rev + 1 } else { 1 })?;
    if let Some(p) = &prev {
        let pd = p.get("variables_digest").and_then(Value::as_str).unwrap_or("");
        let fd = fresh.get("variables_digest").and_then(Value::as_str).unwrap_or("");
        if pd == fd {
            let pid = p.get("id").and_then(Value::as_str).unwrap_or("").to_string();
            let snap = dir.join(format!("{pid}.json"));
            let snap_rel = if snap.is_file() { Some(format!("{RV_DIR}/{pid}.json")) } else { None };
            let receipt = json!({
                "schema": "nf-runtime-variables-operation/1", "action": "refresh", "ok": true,
                "already": true, "changed": false,
                "id": p.get("id"), "variables_digest": p.get("variables_digest"),
                "captured_at": p.get("captured_at"), "revision": p.get("revision").and_then(Value::as_u64).unwrap_or(1),
                "previous_id": prev_id, "previous_digest": prev_digest,
                "active_path": format!("{RV_DIR}/{ACTIVE_FILE}"), "snapshot_path": snap_rel,
                "declaration_path": if decl_path.is_file() { Some(format!("{RV_DIR}/{DECL_FILE}")) } else { None },
                "at": at.as_ref().map(|x| x.2.clone()).unwrap_or_else(now_iso),
                "by": req.get("by").and_then(Value::as_str).map(|s| s.trim()).filter(|s| !s.is_empty()).unwrap_or("local"),
                "reason": reason, "confirm": true, "manifest": p
            });
            if let Some(i) = validate(OP_SCHEMA_NAME, &receipt).into_iter().next() {
                return Err(err("NF-VAR-002", format!("nf-runtime-variables-operation/1 自检失败：{}（path={}）", i.message, i.path)));
            }
            return Ok((0, receipt));
        }
    }
    finish_write(req, &root, &dir, action, &fresh, &decl_doc, &decl_path, None, at.as_ref().map(|x| x.2.as_str()), &reason, &prev_id, &prev_digest)
}

#[allow(clippy::too_many_arguments)]
fn finish_write(
    req: &Value,
    root: &Path,
    dir: &Path,
    action: &str,
    manifest: &Value,
    decl_doc: &Value,
    decl_path: &Path,
    _existing_prev: Option<&Value>,
    at_s: Option<&str>,
    reason: &str,
    prev_id: &Option<String>,
    prev_digest: &Option<String>,
) -> OpOutcome {
    let _ = root;
    let id = manifest.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let digest = manifest.get("variables_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let snapshot_path = dir.join(format!("{id}.json"));
    let snap_rel = format!("{RV_DIR}/{id}.json");
    let mut already = false;
    if snapshot_path.is_file() {
        match read_json_file(&snapshot_path) {
            Some(ex) => {
                let iv = manifest_integrity_issues(&ex);
                if iv.is_empty() && ex.get("variables_digest").and_then(Value::as_str) == Some(digest.as_str()) {
                    already = true;
                } else {
                    return Err(err_at("NF-VAR-007", "$.id", format!("运行时变量快照 {id} 已存在且摘要不同或已损坏：旧快照不可变，不覆盖")));
                }
            }
            None => return Err(err_at("NF-VAR-007", "$.id", format!("已存在的运行时变量快照 {id}.json 不是合法 JSON；拒绝覆盖"))),
        }
    }
    // 先写声明（可重新 resolve/refresh）→ 快照（不可变）→ active（当前冻结清单）
    atomic_write_json(decl_path, decl_doc)?;
    if !already {
        atomic_write_json(&snapshot_path, manifest)?;
    }
    let active_path = dir.join(ACTIVE_FILE);
    atomic_write_json(&active_path, manifest)?;
    let changed = prev_digest.as_deref() != Some(digest.as_str());
    let at_out = at_s.map(String::from).unwrap_or_else(|| now_iso());
    let receipt = json!({
        "schema": "nf-runtime-variables-operation/1",
        "action": action,
        "ok": true,
        "already": already,
        "changed": changed,
        "id": id,
        "variables_digest": digest,
        "captured_at": manifest.get("captured_at"),
        "revision": manifest.get("revision").and_then(Value::as_u64).unwrap_or(1),
        "previous_id": prev_id,
        "previous_digest": prev_digest,
        "active_path": format!("{RV_DIR}/{ACTIVE_FILE}"),
        "snapshot_path": snap_rel,
        "declaration_path": format!("{RV_DIR}/{DECL_FILE}"),
        "at": at_out,
        "by": req.get("by").and_then(Value::as_str).map(|s| s.trim()).filter(|s| !s.is_empty()).unwrap_or("local"),
        "reason": reason,
        "confirm": true,
        "manifest": manifest
    });
    if let Some(i) = validate(OP_SCHEMA_NAME, &receipt).into_iter().next() {
        return Err(err("NF-VAR-002", format!("nf-runtime-variables-operation/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, receipt))
}

pub fn var_freeze_op(req: &Value) -> OpOutcome {
    var_write_op(req, "freeze")
}

pub fn var_refresh_op(req: &Value) -> OpOutcome {
    var_write_op(req, "refresh")
}

// 避免未使用告警的占位（保持与 V6-41 环境模块相似的代码形状）
#[allow(dead_code)]
fn _unused_helpers() {
    let _ = status_from_targets(None, None);
    let _ = is_hex64("");
}
