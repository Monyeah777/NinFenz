//! V6-25 长度预算槽位：nf-length-budget/1 + nf-length-check/1。
//!
//! - 预算声明（slots/sections/totals × min/max × chars/words/tokens）来自 spec/template/recipe 的
//!   slot.budget / section.budget / spec.budget，或直接来自 nf-length-budget/1；无预算 = state "na"，
//!   不冒充通过。与 nf-budget/1（资源/性能预算，budget-check）无共享语义。
//! - 计数口径固定、跨面一致（CLI/Studio/MCP 调同一 core op）：
//!   chars  = 换行归一（CRLF/CR→LF）后的 Unicode scalar 数（含空白与标点，不 trim）；
//!   words  = 换行归一后按 Unicode 空白分词（split_whitespace）的非空词数；
//!   tokens = ascii_runs_cjk_v1 估算：连续 ASCII 字母数字算 1，其它每个非空白 scalar 算 1。
//! - 每个 item 带 used/min/max/remaining/over_by/under_by/status/path/fix；
//!   over_by=max(0,used-max)，under_by=max(0,min-used)；空串 used=0 计入，缺失内容=unknown 且阻断。
//! - check 只读、不改内容、不自动截断；budget_digest 可复算；check_digest 覆盖 target.content_digest +
//!   budget_digest + units + items/issues/summary/state/version；预算或内容变 → length-verify 报 stale。
//! - 写面（length-budget-save / length-spec-budget-set）需 confirm=true（缺省 NF-LEN-011 零写入）；
//!   改模板 spec 只动 slot.budget（与同目录 template.json 的 spec.sha256/hashes），不碰槽位正文。

use crate::canonical::{digest_value, sha256_hex};
use crate::error::{registry as code_registry, CoreError};
use crate::ops::{opt_bool, opt_str, req_str, req_value};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const ERROR_CODES: [&str; 14] = [
    "NF-LEN-001", "NF-LEN-002", "NF-LEN-003", "NF-LEN-004", "NF-LEN-005", "NF-LEN-006",
    "NF-LEN-007", "NF-LEN-008", "NF-LEN-009", "NF-LEN-010", "NF-LEN-011", "NF-LEN-012",
    "NF-LEN-013", "NF-LEN-014",
];

const BUDGET_SCHEMA: &str = "nf-length-budget";
const CHECK_SCHEMA: &str = "nf-length-check";
const VERIFY_SCHEMA: &str = "nf-length-verify";
const OPERATION_SCHEMA: &str = "nf-length-operation";
const RULE_VERSION: &str = "length-rules-2026-12-17";
const BUDGET_DIR: &str = "length/budgets";

// ============================================================ small helpers

fn len_err(code: &str, path: impl Into<String>, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg).at(path)
}

fn code_fix(code: &str) -> String {
    code_registry()
        .get(code)
        .map(|m| m.fix.clone())
        .unwrap_or_else(|| "按 V6-25 长度预算槽位契约修正（app/docs/CONTRACT.md §5.36）".to_string())
}

fn now_iso() -> String {
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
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

fn units_value() -> Value {
    json!({
        "primary": "chars",
        "chars": "unicode_scalar_lf",
        "words": "whitespace_tokens",
        "tokens": "ascii_runs_cjk_v1"
    })
}

fn unit_valid(u: &str) -> bool {
    matches!(u, "chars" | "words" | "tokens")
}

fn unit_label(u: &str) -> &'static str {
    match u {
        "chars" => "字",
        "words" => "词",
        "tokens" => "tokens",
        _ => "单位",
    }
}

fn bound_keys(u: &str) -> (&'static str, &'static str) {
    match u {
        "words" => ("min_words", "max_words"),
        "tokens" => ("min_tokens", "max_tokens"),
        _ => ("min_chars", "max_chars"),
    }
}

fn norm_newlines(s: &str) -> String {
    s.replace("\r\n", "\n").replace('\r', "\n")
}

/// 与 canonical 逐字节相同的快速编码（仅用于本模块已知只含 string/int/bool/null 的摘要体；遇浮点回退 digest_value）。
/// 省去 canonical::encode 的 path format 分配：10000 槽位报告摘要从 ~50ms 降到更少。
fn fast_encode(v: &Value, out: &mut String) -> bool {
    match v {
        Value::Null => out.push_str("null"),
        Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                out.push_str(&i.to_string());
            } else if let Some(u) = n.as_u64() {
                out.push_str(&u.to_string());
            } else {
                return false;
            }
        }
        Value::String(s) => fast_encode_string(s, out),
        Value::Array(arr) => {
            out.push('[');
            for (i, item) in arr.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                if !fast_encode(item, out) {
                    return false;
                }
            }
            out.push(']');
        }
        Value::Object(map) => {
            out.push('{');
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            for (i, k) in keys.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                fast_encode_string(k, out);
                out.push(':');
                if !fast_encode(&map[*k], out) {
                    return false;
                }
            }
            out.push('}');
        }
    }
    true
}

fn fast_encode_string(s: &str, out: &mut String) {
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\u{08}' => out.push_str("\\b"),
            '\u{0c}' => out.push_str("\\f"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
}

fn fast_digest(v: &Value) -> String {
    let mut s = String::new();
    if fast_encode(v, &mut s) {
        sha256_hex(s.as_bytes())
    } else {
        digest_value(v).unwrap_or_default()
    }
}

/// 固定计数口径（CLI/Studio/MCP/导出共用同一实现）。直接在原字符串上计数（不逐槽位分配归一化串）：
/// chars 把 CRLF/CR 按 LF 计 1；words 的 Unicode 空白分词不受换行归一影响；tokens 的空白同样不计。
pub fn count_unit(unit: &str, text: &str) -> Result<u64, CoreError> {
    match unit {
        "chars" => {
            let mut n: u64 = 0;
            let mut prev_cr = false;
            for ch in text.chars() {
                if ch == '\r' {
                    prev_cr = true;
                    continue;
                }
                if prev_cr {
                    n += 1;
                    prev_cr = false;
                    if ch == '\n' {
                        continue;
                    }
                }
                n += 1;
            }
            if prev_cr {
                n += 1;
            }
            Ok(n)
        }
        "words" => Ok(text.split_whitespace().count() as u64),
        "tokens" => {
            let mut n: u64 = 0;
            let mut in_ascii_run = false;
            for ch in text.chars() {
                if ch.is_ascii_alphanumeric() {
                    if !in_ascii_run {
                        n += 1;
                        in_ascii_run = true;
                    }
                } else {
                    in_ascii_run = false;
                    if !ch.is_whitespace() {
                        n += 1;
                    }
                }
            }
            Ok(n)
        }
        other => Err(len_err("NF-LEN-001", "$.unit", format!("未知计量单位：{other}（只支持 chars|words|tokens）"))),
    }
}

fn opt_bound(obj: &Value, key: &str, min_allowed: u64, path: &str) -> Result<Option<u64>, CoreError> {
    match obj.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(v) => match v.as_u64() {
            Some(n) if n >= min_allowed => Ok(Some(n)),
            _ => Err(len_err(
                "NF-LEN-001",
                path,
                format!("{key} 必须是 >= {min_allowed} 的整数（实际 {v}）"),
            )),
        },
    }
}

fn check_allowed_keys(obj: &Map<String, Value>, allowed: &[&str], path: &str) -> Result<(), CoreError> {
    for k in obj.keys() {
        if !allowed.contains(&k.as_str()) {
            return Err(len_err("NF-LEN-001", format!("{path}.{k}"), format!("未知字段 {k}（长度预算只接受 {allowed:?}）")));
        }
    }
    Ok(())
}

// ============================================================ budget normalization

fn validate_range(min: Option<u64>, max: Option<u64>, path: &str) -> Result<(), CoreError> {
    match (min, max) {
        (Some(a), Some(b)) if a > b => Err(len_err(
            "NF-LEN-001",
            path,
            format!("min {a} 大于 max {b}（长度预算区间非法）"),
        )),
        _ => Ok(()),
    }
}

/// 把原始预算（slots/sections/totals/total，或已有 nf-length-budget/1）规范化并复算摘要。
fn normalize_budget_raw(raw: &Value) -> Result<Value, CoreError> {
    let base = "$.budget";
    let Some(obj) = raw.as_object() else {
        return Err(len_err("NF-LEN-001", base, "budget 必须是 JSON object"));
    };
    check_allowed_keys(obj, &["schema", "id", "budget_digest", "units", "slots", "sections", "totals", "total"], base)?;
    if let Some(s) = obj.get("schema") {
        if s.as_str() != Some("nf-length-budget/1") {
            return Err(len_err("NF-LEN-001", "$.budget.schema", "budget.schema 必须是 nf-length-budget/1"));
        }
    }
    if let Some(u) = obj.get("units") {
        if u != &units_value() {
            return Err(len_err("NF-LEN-001", "$.budget.units", "units 口径不匹配（只接受固定口径 unicode_scalar_lf / whitespace_tokens / ascii_runs_cjk_v1，primary=chars）"));
        }
    }
    let mut slots: Vec<Value> = Vec::new();
    let mut seen_slot: BTreeSet<(String, String)> = BTreeSet::new();
    if let Some(v) = obj.get("slots") {
        let Some(arr) = v.as_array() else {
            return Err(len_err("NF-LEN-001", "$.budget.slots", "slots 必须是数组"));
        };
        for (i, ent) in arr.iter().enumerate() {
            let p = format!("$.budget.slots[{i}]");
            let Some(e) = ent.as_object() else {
                return Err(len_err("NF-LEN-001", &p, "slots 项必须是 object"));
            };
            check_allowed_keys(e, &["slot_id", "section_id", "name", "min", "max", "unit"], &p)?;
            let slot_id = match e.get("slot_id").and_then(Value::as_str) {
                Some(s) if !s.is_empty() => s.to_string(),
                _ => return Err(len_err("NF-LEN-001", format!("{p}.slot_id"), "slot_id 必须是非空字符串")),
            };
            let unit = match e.get("unit").and_then(Value::as_str) {
                Some(u) if unit_valid(u) => u.to_string(),
                Some(u) => return Err(len_err("NF-LEN-001", format!("{p}.unit"), format!("未知计量单位：{u}（只支持 chars|words|tokens）"))),
                None => "chars".to_string(),
            };
            let min = opt_bound(ent, "min", 0, &format!("{p}.min"))?;
            let max = opt_bound(ent, "max", 1, &format!("{p}.max"))?;
            if min.is_none() && max.is_none() {
                return Err(len_err("NF-LEN-001", &p, "槽位预算至少要给 min 或 max 之一"));
            }
            validate_range(min, max, &p)?;
            if !seen_slot.insert((slot_id.clone(), unit.clone())) {
                return Err(len_err("NF-LEN-001", &p, format!("重复的槽位+单位预算：{slot_id} / {unit}")));
            }
            let mut m = Map::new();
            m.insert("slot_id".into(), json!(slot_id));
            if let Some(s) = e.get("section_id").and_then(Value::as_str) {
                if s.is_empty() {
                    return Err(len_err("NF-LEN-001", format!("{p}.section_id"), "section_id 不能为空串"));
                }
                m.insert("section_id".into(), json!(s));
            }
            if let Some(s) = e.get("name").and_then(Value::as_str) {
                m.insert("name".into(), json!(s));
            }
            if let Some(v) = min {
                m.insert("min".into(), json!(v));
            }
            if let Some(v) = max {
                m.insert("max".into(), json!(v));
            }
            m.insert("unit".into(), json!(unit));
            slots.push(Value::Object(m));
        }
    }
    let mut sections: Vec<Value> = Vec::new();
    let mut seen_section: BTreeSet<(String, String)> = BTreeSet::new();
    if let Some(v) = obj.get("sections") {
        let Some(arr) = v.as_array() else {
            return Err(len_err("NF-LEN-001", "$.budget.sections", "sections 必须是数组"));
        };
        for (i, ent) in arr.iter().enumerate() {
            let p = format!("$.budget.sections[{i}]");
            let Some(e) = ent.as_object() else {
                return Err(len_err("NF-LEN-001", &p, "sections 项必须是 object"));
            };
            check_allowed_keys(e, &["section_id", "name", "min", "max", "unit"], &p)?;
            let section_id = match e.get("section_id").and_then(Value::as_str) {
                Some(s) if !s.is_empty() => s.to_string(),
                _ => return Err(len_err("NF-LEN-001", format!("{p}.section_id"), "section_id 必须是非空字符串")),
            };
            let unit = match e.get("unit").and_then(Value::as_str) {
                Some(u) if unit_valid(u) => u.to_string(),
                Some(u) => return Err(len_err("NF-LEN-001", format!("{p}.unit"), format!("未知计量单位：{u}（只支持 chars|words|tokens）"))),
                None => "chars".to_string(),
            };
            let min = opt_bound(ent, "min", 0, &format!("{p}.min"))?;
            let max = opt_bound(ent, "max", 1, &format!("{p}.max"))?;
            if min.is_none() && max.is_none() {
                return Err(len_err("NF-LEN-001", &p, "章节预算至少要给 min 或 max 之一"));
            }
            validate_range(min, max, &p)?;
            if !seen_section.insert((section_id.clone(), unit.clone())) {
                return Err(len_err("NF-LEN-001", &p, format!("重复的章节+单位预算：{section_id} / {unit}")));
            }
            let mut m = Map::new();
            m.insert("section_id".into(), json!(section_id));
            if let Some(s) = e.get("name").and_then(Value::as_str) {
                m.insert("name".into(), json!(s));
            }
            if let Some(v) = min {
                m.insert("min".into(), json!(v));
            }
            if let Some(v) = max {
                m.insert("max".into(), json!(v));
            }
            m.insert("unit".into(), json!(unit));
            sections.push(Value::Object(m));
        }
    }
    let mut totals: Vec<Value> = Vec::new();
    let mut seen_total: BTreeSet<String> = BTreeSet::new();
    let mut push_total = |ent: &Value, p: &str| -> Result<(), CoreError> {
        let Some(e) = ent.as_object() else {
            return Err(len_err("NF-LEN-001", p, "total 项必须是 object"));
        };
        check_allowed_keys(e, &["min", "max", "unit"], p)?;
        let unit = match e.get("unit").and_then(Value::as_str) {
            Some(u) if unit_valid(u) => u.to_string(),
            Some(u) => return Err(len_err("NF-LEN-001", format!("{p}.unit"), format!("未知计量单位：{u}（只支持 chars|words|tokens）"))),
            None => "chars".to_string(),
        };
        let min = opt_bound(ent, "min", 0, &format!("{p}.min"))?;
        let max = opt_bound(ent, "max", 1, &format!("{p}.max"))?;
        if min.is_none() && max.is_none() {
            return Err(len_err("NF-LEN-001", p, "全篇预算至少要给 min 或 max 之一"));
        }
        validate_range(min, max, p)?;
        if !seen_total.insert(unit.clone()) {
            return Err(len_err("NF-LEN-001", p, format!("重复的全篇预算单位：{unit}")));
        }
        let mut m = Map::new();
        if let Some(v) = min {
            m.insert("min".into(), json!(v));
        }
        if let Some(v) = max {
            m.insert("max".into(), json!(v));
        }
        m.insert("unit".into(), json!(unit));
        totals.push(Value::Object(m));
        Ok(())
    };
    if let Some(v) = obj.get("totals") {
        let Some(arr) = v.as_array() else {
            return Err(len_err("NF-LEN-001", "$.budget.totals", "totals 必须是数组"));
        };
        for (i, ent) in arr.iter().enumerate() {
            push_total(ent, &format!("$.budget.totals[{i}]"))?;
        }
    }
    if let Some(v) = obj.get("total") {
        push_total(v, "$.budget.total")?;
    }
    finalize_budget(slots, sections, totals)
}

fn finalize_budget(slots: Vec<Value>, sections: Vec<Value>, totals: Vec<Value>) -> Result<Value, CoreError> {
    let mut budget = json!({
        "schema": "nf-length-budget/1",
        "units": units_value(),
        "slots": slots,
        "sections": sections,
        "totals": totals
    });
    let d = fast_digest(&budget);
    budget["budget_digest"] = json!(d);
    budget["id"] = json!(format!("lb_{}", &d[..16]));
    // 性能：大预算（>512 项）在 release 下跳过 schema 自检；逐项语义校验（unit/min<=max/重复）已在上方完成。
    if cfg!(debug_assertions) || budget["slots"].as_array().map(|a| a.len()).unwrap_or(0) + budget["sections"].as_array().map(|a| a.len()).unwrap_or(0) + budget["totals"].as_array().map(|a| a.len()).unwrap_or(0) <= 512 {
        let issues = validate(BUDGET_SCHEMA, &budget);
        if let Some(first) = issues.first() {
            return Err(len_err(
                "NF-LEN-001",
                format!("$.budget{}", &first.path[1..]),
                format!("归一化预算未过 nf-length-budget schema 自检：{}", first.message),
            ));
        }
    }
    Ok(budget)
}

/// nf-md-spec slot.budget / section.budget 的 {min_chars,max_words,...} → 按单位拆的限值。
fn limits_from_budget_obj(b: &Value, path: &str) -> Result<Vec<(String, Option<u64>, Option<u64>)>, CoreError> {
    let Some(obj) = b.as_object() else {
        return Err(len_err("NF-LEN-001", path, "budget 必须是 object"));
    };
    let mut out: Vec<(String, Option<u64>, Option<u64>)> = Vec::new();
    for (unit, mn, mx) in [
        ("chars", "min_chars", "max_chars"),
        ("words", "min_words", "max_words"),
        ("tokens", "min_tokens", "max_tokens"),
    ] {
        if !obj.contains_key(mn) && !obj.contains_key(mx) {
            continue;
        }
        let minv = opt_bound(b, mn, 0, &format!("{path}.{mn}"))?;
        let maxv = opt_bound(b, mx, 1, &format!("{path}.{mx}"))?;
        validate_range(minv, maxv, path)?;
        out.push((unit.to_string(), minv, maxv));
    }
    Ok(out)
}

/// 从 nf-md-spec/1 取预算：slot.budget（含 min/max × chars/words/tokens）、section.budget、spec.budget 总限。
fn budget_from_spec(spec: &Value) -> Result<Value, CoreError> {
    let issues = validate("nf-md-spec", spec);
    if let Some(first) = issues.first() {
        return Err(len_err(
            "NF-LEN-001",
            format!("$.spec{}", &first.path[1..]),
            format!("spec 不合法，无法取长度预算：{}", first.message),
        ));
    }
    let mut slots: Vec<Value> = Vec::new();
    if let Some(arr) = spec.get("slots").and_then(Value::as_array) {
        for (i, s) in arr.iter().enumerate() {
            let Some(sid) = s.get("id").and_then(Value::as_str) else { continue };
            let sec = s.get("section").and_then(Value::as_str);
            let name = s.get("name").and_then(Value::as_str);
            let Some(b) = s.get("budget").filter(|v| !v.is_null()) else { continue };
            let limits = limits_from_budget_obj(b, &format!("$.spec.slots[{i}].budget"))?;
            for (unit, mn, mx) in limits {
                let mut m = Map::new();
                m.insert("slot_id".into(), json!(sid));
                if let Some(sec) = sec {
                    m.insert("section_id".into(), json!(sec));
                }
                if let Some(name) = name {
                    m.insert("name".into(), json!(name));
                }
                if let Some(v) = mn {
                    m.insert("min".into(), json!(v));
                }
                if let Some(v) = mx {
                    m.insert("max".into(), json!(v));
                }
                m.insert("unit".into(), json!(unit));
                slots.push(Value::Object(m));
            }
        }
    }
    let mut sections: Vec<Value> = Vec::new();
    if let Some(arr) = spec.get("sections").and_then(Value::as_array) {
        for (i, s) in arr.iter().enumerate() {
            let Some(sid) = s.get("id").and_then(Value::as_str) else { continue };
            let name = s.get("title").and_then(Value::as_str);
            let Some(b) = s.get("budget").filter(|v| !v.is_null()) else { continue };
            let limits = limits_from_budget_obj(b, &format!("$.spec.sections[{i}].budget"))?;
            for (unit, mn, mx) in limits {
                let mut m = Map::new();
                m.insert("section_id".into(), json!(sid));
                if let Some(name) = name {
                    m.insert("name".into(), json!(name));
                }
                if let Some(v) = mn {
                    m.insert("min".into(), json!(v));
                }
                if let Some(v) = mx {
                    m.insert("max".into(), json!(v));
                }
                m.insert("unit".into(), json!(unit));
                sections.push(Value::Object(m));
            }
        }
    }
    let mut totals: Vec<Value> = Vec::new();
    if let Some(tb) = spec.get("budget").and_then(Value::as_object) {
        for (unit, mn, mx) in [
            ("chars", "min_total_chars", "max_total_chars"),
            ("words", "min_total_words", "max_total_words"),
            ("tokens", "min_total_tokens", "max_total_tokens"),
        ] {
            if !tb.contains_key(mn) && !tb.contains_key(mx) {
                continue;
            }
            let tv = Value::Object(tb.clone());
            let minv = opt_bound(&tv, mn, 0, &format!("$.spec.budget.{mn}"))?;
            let maxv = opt_bound(&tv, mx, 1, &format!("$.spec.budget.{mx}"))?;
            validate_range(minv, maxv, "$.spec.budget")?;
            let mut m = Map::new();
            if let Some(v) = minv {
                m.insert("min".into(), json!(v));
            }
            if let Some(v) = maxv {
                m.insert("max".into(), json!(v));
            }
            m.insert("unit".into(), json!(unit));
            totals.push(Value::Object(m));
        }
    }
    finalize_budget(slots, sections, totals)
}

fn budget_for_request(req: &Value) -> Result<Value, CoreError> {
    if let Some(b) = req.get("budget").filter(|v| !v.is_null()) {
        return normalize_budget_raw(b);
    }
    if let Some(s) = req.get("spec").filter(|v| !v.is_null()) {
        return budget_from_spec(s);
    }
    Err(len_err(
        "NF-LEN-013",
        "$.budget",
        "缺长度预算：给 budget（nf-length-budget/1 或 {slots,sections,totals}）或 spec（nf-md-spec/1）",
    ))
}

// ============================================================ check

fn normalize_contents(req: &Value) -> Result<BTreeMap<String, String>, CoreError> {
    let mut out = BTreeMap::new();
    match req.get("contents") {
        None | Some(Value::Null) => {}
        Some(Value::Object(map)) => {
            for (k, v) in map {
                match v.as_str() {
                    Some(s) => {
                        out.insert(k.clone(), s.to_string());
                    }
                    None => {
                        return Err(len_err("NF-LEN-013", format!("$.contents.{k}"), format!("槽位 {k} 的内容必须是字符串")));
                    }
                }
            }
        }
        Some(_) => return Err(len_err("NF-LEN-013", "$.contents", "contents 必须是 {slot_id: text} 对象（字符串值）")),
    }
    Ok(out)
}

fn contents_digest(contents: &BTreeMap<String, String>) -> Result<String, CoreError> {
    let mut m = Map::new();
    for (k, v) in contents {
        m.insert(k.clone(), json!(v));
    }
    Ok(fast_digest(&Value::Object(m)))
}

fn target_kind_ref(req: &Value) -> Result<(String, String), CoreError> {
    let mut kind = "contents".to_string();
    let mut rf = "inline".to_string();
    if let Some(t) = req.get("target").filter(|v| !v.is_null()) {
        let Some(o) = t.as_object() else {
            return Err(len_err("NF-LEN-013", "$.target", "target 必须是 {kind,ref} 对象"));
        };
        if let Some(k) = o.get("kind") {
            let allowed = ["contents", "spec", "budget", "template", "recipe", "draft", "order"];
            match k.as_str() {
                Some(s) if allowed.contains(&s) => kind = s.to_string(),
                _ => return Err(len_err("NF-LEN-013", "$.target.kind", format!("target.kind 必须是 {allowed:?} 之一"))),
            }
        }
        if let Some(r) = o.get("ref") {
            match r.as_str() {
                Some(s) if !s.is_empty() => rf = s.to_string(),
                _ => return Err(len_err("NF-LEN-013", "$.target.ref", "target.ref 必须是非空字符串")),
            }
        }
    }
    Ok((kind, rf))
}

fn scope_label(kind: &str, id: &str, section_id: Option<&str>) -> String {
    match kind {
        "section" => format!("章节 {id}"),
        "total" => format!("全篇（{id}）"),
        _ => match section_id {
            Some(sec) if !sec.is_empty() => format!("槽位 {id}（章节 {sec}）"),
            _ => format!("槽位 {id}"),
        },
    }
}

fn status_of(used: Option<u64>, min: Option<u64>, max: Option<u64>) -> (&'static str, Option<i64>, u64, u64) {
    match used {
        None => ("unknown", None, 0, 0),
        Some(u) => {
            let over = max.map(|m| u.saturating_sub(m)).unwrap_or(0);
            let under = min.map(|m| m.saturating_sub(u)).unwrap_or(0);
            let remaining = max.map(|m| m as i64 - u as i64);
            let st = if over > 0 { "over" } else if under > 0 { "under" } else { "ok" };
            (st, remaining, over, under)
        }
    }
}

fn make_fix(kind: &str, id: &str, slot_id: Option<&str>, section_id: Option<&str>, unit: &str, used: Option<u64>, min: Option<u64>, max: Option<u64>, status: &str, over: u64, under: u64) -> String {
    let label = unit_label(unit);
    match status {
        "over" => format!(
            "删 {over} {label}（或把上限从 {} 调到 {}；或调整模板预算）",
            max.unwrap_or(0),
            used.unwrap_or(0)
        ),
        "under" => format!(
            "补 {under} {label}（或把下限从 {} 调到 {}；或调整模板预算）",
            min.unwrap_or(0),
            used.unwrap_or(0)
        ),
        "unknown" => format!(
            "为{}提供内容后重跑 nf length check；unknown 不得当通过",
            scope_label(kind, id, section_id.or(slot_id))
        ),
        _ => "在预算内，无需修改".to_string(),
    }
}

fn push_item(
    items: &mut Vec<Value>,
    kind: &str,
    id: &str,
    slot_id: Option<&str>,
    section_id: Option<&str>,
    name: Option<&str>,
    path: &str,
    unit: &str,
    used: Option<u64>,
    min: Option<u64>,
    max: Option<u64>,
) {
    let (status, remaining, over, under) = status_of(used, min, max);
    let fix = make_fix(kind, id, slot_id, section_id, unit, used, min, max, status, over, under);
    items.push(json!({
        "kind": kind,
        "id": id,
        "slot_id": slot_id,
        "section_id": section_id,
        "name": name,
        "path": path,
        "unit": unit,
        "used": used,
        "min": min,
        "max": max,
        "remaining": remaining,
        "over_by": over,
        "under_by": under,
        "status": status,
        "fix": fix
    }));
}

fn issue_from_item(item: &Value) -> Option<Value> {
    let status = item["status"].as_str().unwrap_or("ok");
    if status == "ok" {
        return None;
    }
    let kind = item["kind"].as_str().unwrap_or("slot");
    let id = item["id"].as_str().unwrap_or("");
    let unit = item["unit"].as_str().unwrap_or("chars");
    let label = unit_label(unit);
    let slot_id = item["slot_id"].as_str();
    let section_id = item["section_id"].as_str();
    let path = item["path"].as_str().unwrap_or("$");
    let used = item["used"].as_u64();
    let min = item["min"].as_u64();
    let max = item["max"].as_u64();
    let over = item["over_by"].as_u64().unwrap_or(0);
    let under = item["under_by"].as_u64().unwrap_or(0);
    let code = match (kind, status) {
        ("slot", "over") => "NF-LEN-002",
        ("slot", "under") => "NF-LEN-003",
        ("section", "over") => "NF-LEN-004",
        ("section", "under") => "NF-LEN-005",
        ("total", "over") => "NF-LEN-006",
        ("total", "under") => "NF-LEN-007",
        _ => "NF-LEN-008",
    };
    let what = scope_label(kind, id, section_id.or(slot_id));
    let message = match status {
        "over" => format!("{what}超出上限：已用 {} {label}，上限 {} {label}，超 {over} {label}", used.unwrap_or(0), max.unwrap_or(0)),
        "under" => format!("{what}低于下限：已用 {} {label}，下限 {} {label}，还差 {under} {label}", used.unwrap_or(0), min.unwrap_or(0)),
        _ => format!("{what}缺少可计数的内容：无法确认用量（unknown 不等于 ok）"),
    };
    Some(json!({
        "code": code,
        "kind": kind,
        "id": id,
        "slot_id": slot_id,
        "section_id": section_id,
        "path": path,
        "unit": unit,
        "used": used,
        "min": min,
        "max": max,
        "over_by": over,
        "under_by": under,
        "status": status,
        "message": message,
        "fix": item["fix"].clone(),
        "severity": "error"
    }))
}

fn recompute_check_digest(report: &Value) -> Option<String> {
    let mut body = Map::new();
    body.insert("schema".into(), json!("nf-length-check-digest/1"));
    body.insert("target".into(), json!({"content_digest": report.get("target")?.get("content_digest")?.clone()}));
    for k in ["budget_digest", "units", "applicable", "version", "items", "issues", "summary", "state"] {
        body.insert(k.into(), report.get(k)?.clone());
    }
    Some(fast_digest(&Value::Object(body)))
}

fn compute_check(budget: &Value, contents: &BTreeMap<String, String>, kind: &str, rf: &str) -> Result<Value, CoreError> {
    let timing = std::env::var_os("NF_LEN_TIMING").is_some();
    let tc = std::time::Instant::now();
    let content_digest = contents_digest(contents)?;
    if timing { eprintln!("[len-timing] contents_digest={:?}", tc.elapsed()); }
    let slots = budget["slots"].as_array().cloned().unwrap_or_default();
    let sections = budget["sections"].as_array().cloned().unwrap_or_default();
    let totals = budget["totals"].as_array().cloned().unwrap_or_default();
    let mut items: Vec<Value> = Vec::new();

    for (i, s) in slots.iter().enumerate() {
        let slot_id = s["slot_id"].as_str().unwrap_or("");
        let section_id = s.get("section_id").and_then(Value::as_str);
        let name = s.get("name").and_then(Value::as_str);
        let unit = s["unit"].as_str().unwrap_or("chars");
        let min = s.get("min").and_then(Value::as_u64);
        let max = s.get("max").and_then(Value::as_u64);
        let used = match contents.get(slot_id) {
            Some(text) => Some(count_unit(unit, text)?),
            None => None,
        };
        push_item(&mut items, "slot", slot_id, Some(slot_id), section_id, name, &format!("slots[{i}]"), unit, used, min, max);
    }

    for (i, s) in sections.iter().enumerate() {
        let section_id = s["section_id"].as_str().unwrap_or("");
        let name = s.get("name").and_then(Value::as_str);
        let unit = s["unit"].as_str().unwrap_or("chars");
        let min = s.get("min").and_then(Value::as_u64);
        let max = s.get("max").and_then(Value::as_u64);
        let members: BTreeSet<String> = slots
            .iter()
            .filter(|x| x.get("section_id").and_then(Value::as_str) == Some(section_id))
            .filter_map(|x| x.get("slot_id").and_then(Value::as_str).map(String::from))
            .collect();
        let used = if members.is_empty() {
            None
        } else {
            let mut sum: u64 = 0;
            let mut missing = false;
            for sid in &members {
                match contents.get(sid) {
                    Some(t) => sum += count_unit(unit, t)?,
                    None => {
                        missing = true;
                        break;
                    }
                }
            }
            if missing { None } else { Some(sum) }
        };
        push_item(&mut items, "section", section_id, None, Some(section_id), name, &format!("sections[{i}]"), unit, used, min, max);
    }

    let total_members: Vec<String> = if !slots.is_empty() {
        slots
            .iter()
            .filter_map(|x| x.get("slot_id").and_then(Value::as_str).map(String::from))
            .collect::<BTreeSet<String>>()
            .into_iter()
            .collect()
    } else {
        contents.keys().cloned().collect()
    };
    for (i, t) in totals.iter().enumerate() {
        let unit = t["unit"].as_str().unwrap_or("chars");
        let min = t.get("min").and_then(Value::as_u64);
        let max = t.get("max").and_then(Value::as_u64);
        let used = if total_members.is_empty() {
            None
        } else {
            let mut sum: u64 = 0;
            let mut missing = false;
            for sid in &total_members {
                match contents.get(sid) {
                    Some(text) => sum += count_unit(unit, text)?,
                    None => {
                        missing = true;
                        break;
                    }
                }
            }
            if missing { None } else { Some(sum) }
        };
        let id = format!("total:{unit}");
        push_item(&mut items, "total", &id, None, None, None, &format!("totals[{i}]"), unit, used, min, max);
    }

    let mut issues: Vec<Value> = Vec::new();
    for it in &items {
        if let Some(is) = issue_from_item(it) {
            issues.push(is);
        }
    }
    let count = |st: &str| -> u64 { items.iter().filter(|x| x["status"].as_str() == Some(st)).count() as u64 };
    let ok = count("ok");
    let over = count("over");
    let under = count("under");
    let unknown = count("unknown");
    let applicable = !items.is_empty();
    let state = if !applicable {
        "na"
    } else if over + under > 0 {
        "violations"
    } else if unknown > 0 {
        "unknown"
    } else {
        "ok"
    };
    let summary = json!({
        "ok": ok, "over": over, "under": under, "unknown": unknown,
        "total": items.len(), "violations": over + under, "applicable": applicable
    });
    if timing { eprintln!("[len-timing] items_build={:?} n={}", tc.elapsed(), items.len()); }
    // 直接在同一个 Value 上先算摘要再补报告字段：避免 items/issues/summary 的二次 clone（10000 槽位性能）。
    let mut report = json!({
        "schema": "nf-length-check-digest/1",
        "target": {"content_digest": content_digest},
        "budget_digest": budget["budget_digest"].clone(),
        "units": units_value(),
        "applicable": applicable,
        "version": RULE_VERSION,
        "items": items,
        "issues": issues,
        "summary": summary,
        "state": state
    });
    let td = std::time::Instant::now();
    let check_digest = fast_digest(&report);
    if timing { eprintln!("[len-timing] digest={:?}", td.elapsed()); }
    report["schema"] = json!("nf-length-check/1");
    report["id"] = json!(format!("lc_{}", &check_digest[..16]));
    report["target"] = json!({"kind": kind, "ref": rf, "content_digest": content_digest});
    report["budget_id"] = budget["id"].clone();
    report["check_digest"] = json!(check_digest);
    // 性能：大报告的 schema 自检在 release 下跳过（输出结构由同一构造代码保证；测试用 jsonschema 外部校验）。
    // 小报告/debug 构建仍自检，防止构造回归。
    if cfg!(debug_assertions) || items.len() <= 512 {
        let self_issues = validate(CHECK_SCHEMA, &report);
        if let Some(first) = self_issues.first() {
            return Err(len_err(
                "NF-LEN-009",
                format!("$.check{}", &first.path[1..]),
                format!("长度检查结果未过 nf-length-check schema 自检：{}", first.message),
            ).with_exit(3));
        }
    }
    let _ = &mut report;
    Ok(report)
}

// ============================================================ verify

fn verify_issue(code: &str, path: &str, message: &str) -> Value {
    json!({"code": code, "path": path, "message": message, "fix": code_fix(code)})
}

/// 读入的已保存报告可能是 CLI 信封 {ok,exit,result}：取 result；否则原样返回。
fn unwrap_report_envelope(v: &Value) -> Value {
    if v.get("schema").is_none() && v.get("result").map(|r| r.is_object()).unwrap_or(false) {
        return v["result"].clone();
    }
    v.clone()
}

pub fn length_verify_core(report_in: &Value, budget: &Value, contents: &BTreeMap<String, String>, kind: &str, rf: &str) -> Result<Value, CoreError> {
    let report = unwrap_report_envelope(report_in);
    let fresh = compute_check(budget, contents, kind, rf)?;
    let schema_issues = validate(CHECK_SCHEMA, &report);
    let rec_check = report.get("check_digest").and_then(Value::as_str).map(String::from);
    let rec_budget = report.get("budget_digest").and_then(Value::as_str).map(String::from);
    let rec_content = report.get("target").and_then(|t| t.get("content_digest")).and_then(Value::as_str).map(String::from);
    let rec_state = report.get("state").and_then(Value::as_str).map(String::from);
    let recorded = json!({
        "check_digest": rec_check,
        "budget_digest": rec_budget,
        "content_digest": rec_content,
        "state": rec_state
    });
    let mut reasons: Vec<String> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    let mut state = "fresh";
    if let Some(first) = schema_issues.first() {
        state = "invalid";
        reasons.push("report_schema_invalid".to_string());
        issues.push(verify_issue(
            "NF-LEN-009",
            &format!("$.recorded{}", &first.path[1..]),
            &format!("已保存长度报告不是合法 nf-length-check/1：{}", first.message),
        ));
    } else {
        let computed = recompute_check_digest(&report).unwrap_or_default();
        let id_ok = report.get("id").and_then(Value::as_str) == Some(format!("lc_{}", &computed[..16.min(computed.len())]).as_str());
        if rec_check.as_deref() != Some(computed.as_str()) || computed.is_empty() || !id_ok {
            state = "invalid";
            reasons.push("check_digest_mismatch".to_string());
            issues.push(verify_issue(
                "NF-LEN-009",
                "$.recorded.check_digest",
                "已保存长度报告的 check_digest 与内容复算不符（被改或损坏）；不得当凭据",
            ));
        } else {
            if rec_budget.as_deref() != fresh["budget_digest"].as_str() {
                reasons.push("budget_digest_changed".to_string());
            }
            if rec_content.as_deref() != fresh["target"]["content_digest"].as_str() {
                reasons.push("content_digest_changed".to_string());
            }
            if rec_check.as_deref() != fresh["check_digest"].as_str() {
                reasons.push("check_digest_changed".to_string());
            }
            if !reasons.is_empty() {
                state = "stale";
                let msg = match (reasons.iter().any(|r| r == "budget_digest_changed"), reasons.iter().any(|r| r == "content_digest_changed")) {
                    (true, true) => "长度预算与内容都已变化，旧检查已过期",
                    (true, false) => "长度预算已变（budget_digest 不同），旧检查已过期",
                    (false, true) => "槽位内容已变（content_digest 不同），旧检查已过期",
                    _ => "检查口径/结果已变，旧检查已过期",
                };
                issues.push(verify_issue("NF-LEN-010", "$.recorded.check_digest", msg));
            }
        }
    }
    let current = json!({
        "check_digest": fresh["check_digest"],
        "budget_digest": fresh["budget_digest"],
        "content_digest": fresh["target"]["content_digest"],
        "state": fresh["state"],
        "summary": fresh["summary"]
    });
    let mut body = json!({
        "schema": "nf-length-verify/1",
        "state": state,
        "applicable": fresh["applicable"],
        "reasons": reasons,
        "recorded": recorded,
        "current": current,
        "report": fresh,
        "issues": issues
    });
    let d = digest_value(&body)?;
    body["verify_digest"] = json!(d);
    body["id"] = json!(format!("lv_{}", &d[..16]));
    let self_issues = validate(VERIFY_SCHEMA, &body);
    if let Some(first) = self_issues.first() {
        return Err(len_err(
            "NF-LEN-009",
            format!("$.verify{}", &first.path[1..]),
            format!("长度复核结果未过 nf-length-verify schema 自检：{}", first.message),
        ).with_exit(3));
    }
    Ok(body)
}

// ============================================================ ops: read

pub fn length_budget_build_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let budget = budget_for_request(req)?;
    Ok((0, budget))
}

pub fn length_check_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let timing = std::env::var_os("NF_LEN_TIMING").is_some();
    let t0 = std::time::Instant::now();
    let budget = budget_for_request(req)?;
    let t1 = std::time::Instant::now();
    let contents = normalize_contents(req)?;
    let (kind, rf) = target_kind_ref(req)?;
    let report = compute_check(&budget, &contents, &kind, &rf)?;
    if timing {
        eprintln!("[len-timing] budget={:?} contents={:?} check_total={:?}", t1 - t0, t1.elapsed(), t0.elapsed());
    }
    Ok((0, report))
}

pub fn length_verify_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let report = req_value(req, "report")?;
    let budget = budget_for_request(req)?;
    let contents = normalize_contents(req)?;
    let (kind, rf) = target_kind_ref(req)?;
    let v = length_verify_core(report, &budget, &contents, &kind, &rf)?;
    Ok((0, v))
}

// ============================================================ ops: write

fn io_err(label: &str, msg: impl std::fmt::Display) -> CoreError {
    CoreError::new("NF-LEN-014")
        .with_message(format!("{label}：读写失败：{msg}"))
        .with_exit(3)
}

fn write_text_atomic(p: &Path, text: &str, label: &str) -> Result<(), CoreError> {
    let parent = p.parent().unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent).map_err(|e| len_err("NF-LEN-014", label, format!("创建目录失败：{e}")).with_exit(3))?;
    let tmp = parent.join(format!(
        ".{}.tmp-{}-{}",
        p.file_name().and_then(|x| x.to_str()).unwrap_or("write"),
        std::process::id(),
        SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0)
    ));
    fs::write(&tmp, text.as_bytes()).map_err(|e| len_err("NF-LEN-014", label, format!("写临时文件失败：{e}")).with_exit(3))?;
    fs::rename(&tmp, p).map_err(|e| {
        let _ = fs::remove_file(&tmp);
        len_err("NF-LEN-014", label, format!("落盘改名失败：{e}")).with_exit(3)
    })?;
    Ok(())
}

fn root_dir(req: &Value) -> Result<PathBuf, CoreError> {
    let root = req_str(req, "root")?;
    if root.trim().is_empty() {
        return Err(len_err("NF-LEN-013", "$.root", "root 不能为空"));
    }
    let p = PathBuf::from(root.replace('\\', "/"));
    if !p.is_dir() {
        return Err(len_err("NF-LEN-014", "$.root", format!("数据根不存在或不是目录：{}", p.display())).with_exit(3));
    }
    Ok(p)
}

fn require_confirm(req: &Value) -> Result<(), CoreError> {
    if !opt_bool(req, "confirm")? {
        return Err(len_err(
            "NF-LEN-011",
            "$.confirm",
            "写长度预算/改模板预算是写入操作：必须显式 confirm=true（CLI --confirm；MCP params._meta.consent=true + capability edit）",
        ));
    }
    Ok(())
}

fn op_at_by(req: &Value) -> Result<(String, String), CoreError> {
    let at = opt_str(req, "at")?.filter(|s| !s.is_empty()).map(str::to_string).unwrap_or_else(now_iso);
    let by = opt_str(req, "by")?.filter(|s| !s.is_empty()).unwrap_or("local-user").to_string();
    Ok((at, by))
}

fn finalize_operation(mut op: Value) -> Result<Value, CoreError> {
    let d = digest_value(&op)?;
    op["id"] = json!(format!("lbo_{}", &d[..16]));
    let issues = validate(OPERATION_SCHEMA, &op);
    if let Some(first) = issues.first() {
        return Err(len_err(
            "NF-LEN-009",
            format!("$.operation{}", &first.path[1..]),
            format!("长度预算操作回执未过 nf-length-operation schema 自检：{}", first.message),
        ).with_exit(3));
    }
    Ok(op)
}

pub fn length_budget_save_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_dir(req)?;
    let budget = budget_for_request(req)?;
    let (at, by) = op_at_by(req)?;
    let bid = budget["id"].as_str().unwrap_or("").to_string();
    let bd = budget["budget_digest"].as_str().unwrap_or("").to_string();
    let rel = format!("{BUDGET_DIR}/{bid}.json");
    let p = root.join(&rel);
    let already = if p.is_file() {
        let existing: Option<Value> = fs::read(&p).ok().and_then(|b| serde_json::from_slice(&b).ok());
        let same = existing
            .as_ref()
            .and_then(|e| e.get("budget_digest"))
            .and_then(Value::as_str)
            == Some(bd.as_str());
        if !same {
            return Err(len_err("NF-LEN-012", &rel, "目标预算文件已存在但内容不是同一预算摘要；拒绝覆盖（避免覆盖他人文件）"));
        }
        true
    } else {
        let text = serde_json::to_string_pretty(&budget).map_err(|e| io_err(&rel, e))? + "\n";
        write_text_atomic(&p, &text, &rel)?;
        false
    };
    let op = finalize_operation(json!({
        "schema": "nf-length-operation/1",
        "id": "lbo_0000000000000000",
        "action": "budget-save",
        "ok": true,
        "at": at,
        "by": by,
        "path": rel,
        "budget_id": bid,
        "budget_digest": bd,
        "before_digest": Value::Null,
        "after_digest": bd,
        "changed_slots": [],
        "template_path": Value::Null,
        "already": already
    }))?;
    Ok((0, op))
}

fn validate_rel_spec_path(rel_raw: &str) -> Result<String, CoreError> {
    let norm = rel_raw.replace('\\', "/");
    if norm.is_empty() || norm.starts_with('/') || norm.contains(':') {
        return Err(len_err("NF-LEN-012", "$.spec_path", "spec_path 必须是数据根内的相对路径（不要绝对路径/盘符）"));
    }
    let p = Path::new(&norm);
    let mut parts: Vec<String> = Vec::new();
    for c in p.components() {
        match c {
            Component::Normal(s) => parts.push(s.to_string_lossy().to_string()),
            Component::CurDir => {}
            _ => return Err(len_err("NF-LEN-012", "$.spec_path", "spec_path 含越界片段（.. 或根/前缀）；只允许 root 内相对路径")),
        }
    }
    if parts.is_empty() {
        return Err(len_err("NF-LEN-012", "$.spec_path", "spec_path 不能为空"));
    }
    Ok(parts.join("/"))
}

fn preset_patch_value(patch: &Value, i: usize, key: &str, min_allowed: u64) -> Result<Option<u64>, CoreError> {
    match patch.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(v) => match v.as_u64() {
            Some(n) if n >= min_allowed => Ok(Some(n)),
            _ => Err(len_err("NF-LEN-012", format!("$.patch[{i}].{key}"), format!("{key} 必须是 >= {min_allowed} 的整数"))),
        },
    }
}

fn template_tree(dir: &Path, template: &Value, new_spec_sha: &str, new_spec_size: u64) -> Option<(String, u64, String)> {
    let mut paths: Vec<String> = Vec::new();
    for key in ["template_md", "spec", "protocol", "pipeline"] {
        if let Some(p) = template.get(key).and_then(|x| x.get("path")).and_then(Value::as_str) {
            paths.push(p.to_string());
        }
    }
    if let Some(arr) = template.get("assets").and_then(Value::as_array) {
        for a in arr {
            if let Some(p) = a.get("path").and_then(Value::as_str) {
                paths.push(p.to_string());
            }
        }
    }
    paths.sort();
    paths.dedup();
    if paths.is_empty() {
        return None;
    }
    let mut entries: Vec<Value> = Vec::new();
    let mut spec_sha: Option<String> = None;
    let spec_rel = template.get("spec").and_then(|x| x.get("path")).and_then(Value::as_str).unwrap_or("");
    for rel in &paths {
        if rel == spec_rel {
            spec_sha = Some(new_spec_sha.to_string());
            entries.push(json!({"path": rel, "sha256": new_spec_sha, "size": new_spec_size}));
        } else {
            let bytes = fs::read(dir.join(rel)).ok()?;
            let sha = sha256_hex(&bytes);
            entries.push(json!({"path": rel, "sha256": sha, "size": bytes.len() as u64}));
        }
    }
    let tree = digest_value(&Value::Array(entries)).ok()?;
    Some((tree, paths.len() as u64, spec_sha.unwrap_or_default()))
}

pub fn length_spec_budget_set_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_dir(req)?;
    let rel = validate_rel_spec_path(req_str(req, "spec_path")?)?;
    let (at, by) = op_at_by(req)?;
    let patch_arr = req_value(req, "patch")?.as_array().cloned().ok_or_else(|| {
        len_err("NF-LEN-012", "$.patch", "patch 必须是数组：[{slot_id, unit?, min?, max?, clear?}]")
    })?;
    let p = root.join(&rel);
    let canon_root = fs::canonicalize(&root).map_err(|e| io_err(&rel, e))?;
    let canon_p = fs::canonicalize(&p).map_err(|e| len_err("NF-LEN-012", &rel, format!("spec 文件不存在或不可读：{e}")))?;
    if !canon_p.starts_with(&canon_root) {
        return Err(len_err("NF-LEN-012", &rel, "spec_path 解析后落在数据根之外；拒绝写入"));
    }
    let raw_bytes = fs::read(&canon_p).map_err(|e| io_err(&rel, e))?;
    let before_digest = sha256_hex(&raw_bytes);
    let mut spec: Value = serde_json::from_slice(&raw_bytes).map_err(|e| len_err("NF-LEN-012", &rel, format!("spec 文件不是合法 JSON：{e}")))?;
    let spec_issues = validate("nf-md-spec", &spec);
    if let Some(first) = spec_issues.first() {
        return Err(len_err("NF-LEN-012", &rel, format!("不是合法 nf-md-spec/1，拒绝改预算：{}（{}）", first.message, first.path)));
    }
    let mut changed: BTreeSet<String> = BTreeSet::new();
    for (i, entry) in patch_arr.iter().enumerate() {
        let ep = format!("$.patch[{i}]");
        let Some(eo) = entry.as_object() else {
            return Err(len_err("NF-LEN-012", &ep, "patch 项必须是 object"));
        };
        for k in eo.keys() {
            if !["slot_id", "unit", "min", "max", "clear"].contains(&k.as_str()) {
                return Err(len_err("NF-LEN-012", format!("{ep}.{k}"), format!("未知 patch 字段 {k}")));
            }
        }
        let slot_id = match eo.get("slot_id").and_then(Value::as_str) {
            Some(s) if !s.is_empty() => s.to_string(),
            _ => return Err(len_err("NF-LEN-012", format!("{ep}.slot_id"), "slot_id 必须是非空字符串")),
        };
        let unit = match eo.get("unit").and_then(Value::as_str) {
            Some(u) if unit_valid(u) => u.to_string(),
            Some(u) => return Err(len_err("NF-LEN-012", format!("{ep}.unit"), format!("未知计量单位：{u}"))),
            None => "chars".to_string(),
        };
        let clear = match eo.get("clear") {
            None | Some(Value::Null) => false,
            Some(Value::Bool(b)) => *b,
            _ => return Err(len_err("NF-LEN-012", format!("{ep}.clear"), "clear 必须是布尔值")),
        };
        let minv = preset_patch_value(entry, i, "min", 0)?;
        let maxv = preset_patch_value(entry, i, "max", 1)?;
        if minv.is_some() && maxv.is_some() && minv.unwrap() > maxv.unwrap() {
            return Err(len_err("NF-LEN-012", &ep, format!("min {} 大于 max {}", minv.unwrap(), maxv.unwrap())));
        }
        let slots = spec.get_mut("slots").and_then(Value::as_array_mut).ok_or_else(|| len_err("NF-LEN-012", &rel, "spec.slots 缺失"))?;
        let Some(slot) = slots.iter_mut().find(|s| s.get("id").and_then(Value::as_str) == Some(slot_id.as_str())) else {
            return Err(len_err("NF-LEN-012", format!("{ep}.slot_id"), format!("槽位 {slot_id} 不在 spec 中")));
        };
        let obj = slot.as_object_mut().ok_or_else(|| len_err("NF-LEN-012", &rel, "spec.slots 项非法"))?;
        let budget_val = obj.entry("budget".to_string()).or_insert_with(|| json!({}));
        if budget_val.is_null() {
            *budget_val = json!({});
        }
        let Some(bm) = budget_val.as_object_mut() else {
            return Err(len_err("NF-LEN-012", &rel, format!("槽位 {slot_id}.budget 不是 object")));
        };
        let (mn_key, mx_key) = bound_keys(&unit);
        let before_slot_budget = Value::Object(bm.clone());
        if clear {
            bm.remove(mn_key);
            bm.remove(mx_key);
        } else {
            if let Some(v) = minv {
                bm.insert(mn_key.to_string(), json!(v));
            }
            if let Some(v) = maxv {
                bm.insert(mx_key.to_string(), json!(v));
            }
            // 只给 min 或 max 时保留另一侧旧值；合并后仍须 min<=max。
            let now_min = bm.get(mn_key).and_then(Value::as_u64);
            let now_max = bm.get(mx_key).and_then(Value::as_u64);
            if let (Some(a), Some(b)) = (now_min, now_max) {
                if a > b {
                    return Err(len_err("NF-LEN-012", &ep, format!("合并现有预算后 min {a} 大于 max {b}（槽位 {slot_id} / {unit}）")));
                }
            }
            if minv.is_none() && maxv.is_none() {
                return Err(len_err("NF-LEN-012", &ep, "非 clear 的 patch 至少要给 min 或 max 之一"));
            }
        }
        if bm.is_empty() {
            obj.remove("budget");
        }
        let after_slot_budget = obj.get("budget").cloned().unwrap_or(Value::Null);
        if before_slot_budget != after_slot_budget {
            changed.insert(slot_id);
        }
    }
    let after_spec_issues = validate("nf-md-spec", &spec);
    if let Some(first) = after_spec_issues.first() {
        return Err(len_err("NF-LEN-012", &rel, format!("改预算后的 spec 未过 nf-md-spec/1：{}（{}）；零写入", first.message, first.path)));
    }
    // 用同一预算构建函数复算（不允许出现 min>max / 非法单位等）。
    let budget = budget_from_spec(&spec).map_err(|e| len_err("NF-LEN-012", &rel, format!("改预算后的 spec 无法生成长度预算：{}", e.message)))?;
    let new_text = serde_json::to_string_pretty(&spec).map_err(|e| io_err(&rel, e))? + "\n";
    let after_digest = sha256_hex(new_text.as_bytes());
    let already = after_digest == before_digest;
    let mut template_rel: Option<String> = None;
    let spec_parent = canon_p.parent().unwrap_or(&canon_root).to_path_buf();
    let mut candidates: Vec<PathBuf> = vec![spec_parent.join("template.json")];
    if let Some(parent2) = spec_parent.parent() {
        if parent2.starts_with(&canon_root) && parent2 != spec_parent {
            candidates.push(parent2.join("template.json"));
        }
    }
    let mut template_update: Option<(PathBuf, String)> = None;
    for cand in candidates {
        if !cand.is_file() {
            continue;
        }
        let Ok(tbytes) = fs::read(&cand) else { continue };
        let Ok(tval) = serde_json::from_slice::<Value>(&tbytes) else { continue };
        if tval.get("schema").and_then(Value::as_str) != Some("nf-template/1") {
            continue;
        }
        let tdir = cand.parent().unwrap_or(Path::new("."));
        let sp = tval.get("spec").and_then(|x| x.get("path")).and_then(Value::as_str).unwrap_or("");
        let resolved = tdir.join(sp);
        let Ok(canon_res) = fs::canonicalize(&resolved) else { continue };
        if canon_res != canon_p {
            continue;
        }
        let Some((tree, count, spec_sha)) = template_tree(tdir, &tval, &after_digest, new_text.as_bytes().len() as u64) else { continue };
        if spec_sha.is_empty() {
            continue;
        }
        let mut nt = tval.clone();
        nt["hashes"] = json!({"tree": tree, "count": count});
        nt["spec"]["sha256"] = json!(spec_sha);
        let Ok(ntext) = serde_json::to_string_pretty(&nt) else { continue };
        let tpath = cand.strip_prefix(&canon_root).map(|x| x.to_string_lossy().replace('\\', "/")).unwrap_or_else(|_| cand.to_string_lossy().to_string());
        template_update = Some((cand, format!("{ntext}\n")));
        template_rel = Some(tpath);
        break;
    }
    if !already {
        write_text_atomic(&canon_p, &new_text, &rel)?;
    }
    if let Some((tpath_abs, ttext)) = template_update {
        let tlabel = template_rel.clone().unwrap_or_default();
        write_text_atomic(&tpath_abs, &ttext, &tlabel)?;
    }
    let op = finalize_operation(json!({
        "schema": "nf-length-operation/1",
        "id": "lbo_0000000000000000",
        "action": "spec-budget-set",
        "ok": true,
        "at": at,
        "by": by,
        "path": rel,
        "budget_id": budget["id"],
        "budget_digest": budget["budget_digest"],
        "before_digest": before_digest,
        "after_digest": after_digest,
        "changed_slots": changed.into_iter().collect::<Vec<String>>(),
        "template_path": template_rel,
        "already": already
    }))?;
    Ok((0, op))
}

// ============================================================ can-build integration

/// V6-25：把可选 length（nf-length-check/1 或 nf-length-verify/1）计入 can-build：
/// violations / unknown / stale / invalid → blocker + cannot_build/unknown；ok → 只记摘要；
/// na（无预算）→ 不误拦、不冒充通过。
pub(crate) fn apply_to_can_build(report: &mut Value, input: &Value) -> Result<(), CoreError> {
    let schema = input.get("schema").and_then(Value::as_str).unwrap_or("");
    let mut freshness = "fresh".to_string();
    let check: Value;
    let mut verify_issues: Vec<Value> = Vec::new();
    if schema == "nf-length-verify/1" {
        let viss = validate("nf-length-verify", input);
        if let Some(first) = viss.first() {
            return Err(len_err(
                "NF-LEN-009",
                format!("$.length{}", &first.path[1..]),
                format!("length 复核报告不合法：{}", first.message),
            ).with_exit(3));
        }
        freshness = input["state"].as_str().unwrap_or("invalid").to_string();
        check = input["report"].clone();
        verify_issues = input["issues"].as_array().cloned().unwrap_or_default();
    } else if schema == "nf-length-check/1" {
        let ciss = validate(CHECK_SCHEMA, input);
        if let Some(first) = ciss.first() {
            return Err(len_err(
                "NF-LEN-009",
                format!("$.length{}", &first.path[1..]),
                format!("length 检查报告不合法：{}", first.message),
            ).with_exit(3));
        }
        let computed = recompute_check_digest(input).unwrap_or_default();
        let id_ok = input.get("id").and_then(Value::as_str) == Some(format!("lc_{}", &computed[..16.min(computed.len())]).as_str());
        if computed.is_empty() || input.get("check_digest").and_then(Value::as_str) != Some(computed.as_str()) || !id_ok {
            return Err(len_err(
                "NF-LEN-009",
                "$.length.check_digest",
                "length 检查报告 check_digest 与内容复算不符（被改或损坏）；不得当预检凭据",
            ).with_exit(3));
        }
        check = input.clone();
    } else {
        return Err(len_err(
            "NF-LEN-009",
            "$.length",
            "length 必须是 nf-length-check/1 或 nf-length-verify/1 报告对象",
        ).with_exit(3));
    }
    let state = check["state"].as_str().unwrap_or("unknown").to_string();
    let applicable = check["applicable"].as_bool().unwrap_or(false);
    let mut blocking = false;
    if freshness == "fresh" {
        blocking = state == "violations" || state == "unknown";
    } else {
        blocking = true;
    }
    let summary = check["summary"].clone();
    let mut length_issues: Vec<Value> = Vec::new();
    if freshness == "fresh" {
        for is in check["issues"].as_array().cloned().unwrap_or_default() {
            let mut m = Map::new();
            for k in ["code", "kind", "id", "slot_id", "section_id", "path", "unit", "used", "min", "max", "over_by", "under_by", "status", "message", "fix"] {
                m.insert(k.to_string(), is.get(k).cloned().unwrap_or(Value::Null));
            }
            length_issues.push(Value::Object(m));
        }
    }
    let check_digest = check.get("check_digest").cloned().unwrap_or(Value::Null);
    let budget_digest = check.get("budget_digest").cloned().unwrap_or(Value::Null);
    let content_digest = check.get("target").and_then(|t| t.get("content_digest")).cloned().unwrap_or(Value::Null);
    let length_summary = json!({
        "counted": true,
        "applicable": applicable,
        "state": state,
        "blocking": blocking,
        "can_deliver": !blocking,
        "freshness": freshness,
        "check_digest": check_digest,
        "budget_digest": budget_digest,
        "content_digest": content_digest,
        "summary": {
            "ok": summary["ok"], "over": summary["over"], "under": summary["under"],
            "unknown": summary["unknown"], "total": summary["total"],
            "violations": summary["violations"], "applicable": summary["applicable"]
        },
        "issues": length_issues
    });

    let mut blockers = report["blockers"].as_array().cloned().unwrap_or_default();
    let mut requirements = report["requirements"].as_array().cloned().unwrap_or_default();
    let cd = check["check_digest"].as_str().unwrap_or("").to_string();
    if freshness != "fresh" {
        let reason_code = if freshness == "stale" { "length_stale" } else { "length_invalid" };
        let first_msg = verify_issues.first().and_then(|i| i.get("message")).and_then(Value::as_str).unwrap_or("长度检查结果与当前预算/内容不一致或报告被改").to_string();
        let bid = format!("blk:{}", blockers.len() + 1);
        let req_id = "req:length:stale".to_string();
        blockers.push(json!({
            "id": bid, "kind": "length", "path": "$.length",
            "message": format!("长度检查已过期/无效（freshness={freshness}）：{first_msg}；旧检查不得当通过"),
            "reason": format!("length freshness={freshness}; recorded budget/content/check digest != current"),
            "reason_code": reason_code,
            "requirements": [req_id],
            "fix_options": [{
                "action": "none", "target": "length-check",
                "why": "重新运行 nf length check 与 nf order can-build --length，拿新的 budget_digest/content_digest/check_digest 后再预检"
            }]
        }));
        requirements.push(json!({
            "id": req_id, "kind": "length", "path": "$.length",
            "text": "长度检查与当前预算/内容一致（fresh）",
            "status": "unmet", "evidence": {"kind": "blocker", "ref": bid, "detail": cd}
        }));
    } else if state == "violations" || state == "unknown" {
        for (j, is) in check["issues"].as_array().cloned().unwrap_or_default().iter().enumerate() {
            let status = is["status"].as_str().unwrap_or("unknown");
            let kind = is["kind"].as_str().unwrap_or("slot");
            let id = is["id"].as_str().unwrap_or("");
            let unit = is["unit"].as_str().unwrap_or("chars");
            let path = is["path"].as_str().unwrap_or("");
            let bid = format!("blk:{}", blockers.len() + 1);
            let req_id = format!("req:length:{kind}:{id}:{unit}");
            let reason_code = match status {
                "over" => "length_over",
                "under" => "length_under",
                _ => "length_unknown",
            };
            let reason = format!(
                "length {kind} {id} status={status} unit={unit} used={} min={} max={} over_by={} under_by={} path={path}",
                is["used"], is["min"], is["max"], is["over_by"], is["under_by"]
            );
            let fix = is["fix"].as_str().unwrap_or("按 fix 调整内容或预算后重跑长度检查");
            blockers.push(json!({
                "id": bid, "kind": "length", "path": format!("$.length.issues[{j}]"),
                "message": is["message"].as_str().unwrap_or("长度预算不满足"),
                "reason": reason,
                "reason_code": reason_code,
                "requirements": [req_id],
                "fix_options": [{"action": "none", "target": id, "why": fix}]
            }));
            let st = if status == "unknown" { "unknown" } else { "unmet" };
            let bounds = format!(
                "min={} max={} {unit}",
                is["min"].as_u64().map(|v| v.to_string()).unwrap_or_else(|| "-".into()),
                is["max"].as_u64().map(|v| v.to_string()).unwrap_or_else(|| "-".into())
            );
            requirements.push(json!({
                "id": req_id, "kind": "length", "path": "$.length",
                "text": format!("{kind} {id} 长度满足预算（{bounds}）"),
                "status": st, "evidence": {"kind": "blocker", "ref": bid, "detail": path}
            }));
        }
    }
    report["length"] = length_summary;
    report["blockers"] = Value::Array(blockers.clone());
    report["requirements"] = Value::Array(requirements.clone());

    // verdict 重算
    let old_verdict = report["verdict"].as_str().unwrap_or("unknown").to_string();
    let any_unknown_req = requirements.iter().any(|r| r["status"].as_str() == Some("unknown"));
    let hit_limit = report["search"]["hit_limit"].as_bool().unwrap_or(false);
    let verdict = if !blockers.is_empty() {
        "cannot_build"
    } else if any_unknown_req || hit_limit {
        "unknown"
    } else if old_verdict == "can_build" {
        "can_build"
    } else {
        // 原有 unknown/cannot_build 不被长度检查“变绿”。
        &old_verdict
    };
    report["verdict"] = json!(verdict);
    if verdict != "can_build" {
        report["witness"] = Value::Null;
    }
    let count_status = |s: &str| -> usize {
        requirements
            .iter()
            .filter(|r| r.get("status").and_then(Value::as_str) == Some(s))
            .count()
    };
    let blockers_with_fix = blockers
        .iter()
        .filter(|b| b.get("fix_options").and_then(Value::as_array).map(|a| !a.is_empty()).unwrap_or(false))
        .count();
    report["summary"]["requirements_total"] = json!(requirements.len());
    report["summary"]["met"] = json!(count_status("met"));
    report["summary"]["unmet"] = json!(count_status("unmet"));
    report["summary"]["unknown"] = json!(count_status("unknown"));
    report["summary"]["blockers"] = json!(blockers.len());
    report["summary"]["blockers_with_fix"] = json!(blockers_with_fix);

    if verdict == "cannot_build" {
        let mut reasons: Vec<String> = blockers
            .iter()
            .filter_map(|b| b.get("message").and_then(Value::as_str).map(String::from))
            .collect();
        reasons.sort();
        reasons.dedup();
        report["reasons"] = Value::Array(reasons.into_iter().map(Value::String).collect());
        let core_empty = report["unsat_core"].as_array().map(|a| a.is_empty()).unwrap_or(true);
        if core_empty {
            let first_len_req = requirements
                .iter()
                .filter(|r| r["kind"].as_str() == Some("length"))
                .filter_map(|r| r["id"].as_str().map(String::from))
                .next();
            if let Some(rid) = first_len_req {
                report["unsat_core"] = json!([rid]);
            }
        }
    } else if verdict == "unknown" && any_unknown_req {
        let mut gaps = report["gaps"].as_array().cloned().unwrap_or_default();
        let unknown_ids: Vec<String> = requirements
            .iter()
            .filter(|r| r["kind"].as_str() == Some("length") && r["status"].as_str() == Some("unknown"))
            .filter_map(|r| r["id"].as_str().map(String::from))
            .collect();
        for rid in unknown_ids {
            if !gaps.iter().any(|g| g.get("requirement").and_then(Value::as_str) == Some(rid.as_str())) {
                gaps.push(json!({"requirement": rid, "message": "长度预算有槽位缺内容：unknown 不等于 ok，不得当通过"}));
            }
        }
        report["gaps"] = Value::Array(gaps);
    }
    let mut body = report.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("can_build_digest");
    }
    let d = digest_value(&body)?;
    report["can_build_digest"] = json!(d);
    let self_issues = validate("nf-can-build", report);
    if let Some(first) = self_issues.first() {
        return Err(CoreError::new("NF-CAN-003")
            .with_message(format!("可满足性预检结果（含 length）未过 nf-can-build schema 自检：{}（path={}）", first.message, first.path))
            .at(first.path.clone())
            .with_exit(3));
    }
    Ok(())
}
