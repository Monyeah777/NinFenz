//! V6-31 长文→图文卡片（nf-card-rule/1 · nf-card-deck/1 · nf-card-diff/1 · nf-card-operation/1）。
//!
//! - 读 op：card-rule-list / card-rule-show / card-rule-validate / card-validate / card-show / card-list /
//!   card-history / card-diff（side_effect=none，免 consent）。
//! - 写 op：card-rule-save / card-project / card-reproject / card-tweak / card-reset（fs_write + edit capability + consent=confirm）。
//! - 输入是 V6-30 nf-projection-graph/1 里的 point_unit sources（或 longform/cards placements 引用的同源点）；
//!   不复制/不改 point 本体，不重造 source graph；每卡带 source_refs(version/digest/path) + rationale。
//! - 规则是有限声明：cover(enabled/from) · body(one_point_one_card/source_kind/max_cards) · source_footnote(enabled/position) · order；
//!   deck 必须通过 V6-29 cards form-check（title→cards→sources）才 ready=true。
//! - deck_digest = sha256(canonical(deck 去掉 deck_digest/created_at/updated_at/by))；render_digest 可复算；
//!   tweak 只改该卡 title/body/prefix/suffix/emphasis，保留 source_refs/source_digest/rule；reset 回所钉摘要的 canonical。
//! - card-reproject 只更新 changed/added/removed 卡，fresh 卡字节不变；旧 deck 先快照到 card-deck-history/<id>/<digest>.json；
//!   失败零写入；card-diff 按 card id 对齐 before/after/added/removed/unchanged。

use crate::canonical::{canonical_bytes, sha256_hex};
use crate::error::{registry as code_registry, CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const ERROR_CODES: [&str; 16] = [
    "NF-CDR-001", "NF-CDR-002", "NF-CDR-003", "NF-CDR-004", "NF-CDR-005", "NF-CDR-006", "NF-CDR-007", "NF-CDR-008",
    "NF-CDR-009", "NF-CDR-010", "NF-CDR-011", "NF-CDR-012", "NF-CDR-013", "NF-CDR-014", "NF-CDR-015", "NF-CDR-016",
];

const RULE_SCHEMA: &str = "nf-card-rule";
const DECK_SCHEMA: &str = "nf-card-deck";
const DIFF_SCHEMA: &str = "nf-card-diff";
const OPERATION_SCHEMA: &str = "nf-card-operation";
const RULE_VALUE: &str = "nf-card-rule/1";
const DECK_VALUE: &str = "nf-card-deck/1";
const DIFF_VALUE: &str = "nf-card-diff/1";
const OP_VALUE: &str = "nf-card-operation/1";
const RULE_DIR: &str = "card-rules";
const DECK_DIR: &str = "card-decks";
const HISTORY_DIR: &str = "card-deck-history";
const BUILTIN_RULE_ID: &str = "one_point_cards";
const TWEAK_KEYS: [&str; 5] = ["title", "body", "prefix", "suffix", "emphasis"];
const MAX_TWEAK_TITLE: usize = 160;
const MAX_TWEAK_BODY: usize = 4000;
const MAX_TWEAK_AFFIX: usize = 200;
const COPYRIGHT_NOTE: &str = "（避免按字数硬切：正文只从 point 源投影）";

// ============================================================ helpers

fn err(code: &str, msg: impl Into<String>) -> CoreError { CoreError::new(code).with_message(msg) }

fn err_at(code: &str, path: &str, msg: impl Into<String>) -> CoreError { CoreError::new(code).with_message(msg).at(path) }

fn is_hex64(x: &str) -> bool { x.len() == 64 && x.bytes().all(|b| b.is_ascii_digit() || (b >= 97 && b <= 102)) }

fn fix_of(code: &str) -> String { code_registry().get(code).map(|m| m.fix.clone()).unwrap_or_default() }

fn issue(code: &str, path: &str, message: &str) -> Value { json!({"code": code, "path": path, "message": message, "fix": fix_of(code)}) }

fn now_iso() -> String {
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

fn read_json(p: &Path) -> Option<Value> { let bytes = fs::read(p).ok()?; serde_json::from_slice::<Value>(&bytes).ok() }

fn pretty(v: &Value) -> String { let mut s = serde_json::to_string_pretty(v).unwrap_or_else(|_| "null".to_string()); s.push('\n'); s }

fn write_replace(path: &Path, text: &str) -> Result<(), CoreError> {
    let parent = path.parent().unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent).map_err(|e| err("NF-CDR-009", format!("创建目录失败：{}（{e}）", parent.display())))?;
    let tmp = parent.join(format!(".tmp-{}-{}", std::process::id(), SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0)));
    fs::write(&tmp, text.as_bytes()).map_err(|e| err("NF-CDR-009", format!("写临时文件失败：{e}")))?;
    fs::rename(&tmp, path).map_err(|e| { let _ = fs::remove_file(&tmp); err("NF-CDR-009", format!("落盘失败：{e}")) })
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(PathBuf::from(s.replace('\\', "/"))),
        _ => Err(err_at("NF-CDR-001", "$.root", "缺 root（数据根路径，非空 string）")),
    }
}

fn opt_root(req: &Value) -> Option<PathBuf> {
    match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => Some(PathBuf::from(s.replace('\\', "/"))),
        _ => None,
    }
}

fn req_str<'a>(req: &'a Value, key: &str) -> Result<&'a str, CoreError> {
    match req.get(key) {
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(s),
        _ => Err(err_at("NF-CDR-001", &format!("$.{key}"), format!("缺 {key}（非空 string）"))),
    }
}

fn opt_str<'a>(req: &'a Value, key: &str) -> Result<Option<&'a str>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.as_str())),
        Some(_) => Err(err_at("NF-CDR-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn opt_bool(req: &Value, key: &str) -> Result<bool, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(false),
        Some(Value::Bool(b)) => Ok(*b),
        Some(_) => Err(err_at("NF-CDR-001", &format!("$.{key}"), format!("{key} 必须是 boolean"))),
    }
}

fn require_confirm(req: &Value) -> Result<(), CoreError> {
    if !opt_bool(req, "confirm")? { return Err(err_at("NF-CDR-009", "$.confirm", "写操作需显式确认（CLI --confirm / MCP params._meta.consent=true）；无确认零副作用")); }
    Ok(())
}

fn at_of(req: &Value) -> String { opt_str(req, "at").ok().flatten().filter(|s| !s.is_empty()).map(|s| s.to_string()).unwrap_or_else(now_iso) }

fn by_of(req: &Value) -> String { opt_str(req, "by").ok().flatten().filter(|s| !s.trim().is_empty()).unwrap_or("local").to_string() }

fn valid_deck_id(id: &str) -> bool {
    if let Some(rest) = id.strip_prefix("deck_") { rest.len() == 16 && rest.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit()) } else { false }
}

fn valid_rule_id(id: &str) -> bool {
    let mut cs = id.chars();
    matches!(cs.next(), Some(c) if c.is_ascii_lowercase()) && id.len() <= 64 && cs.all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_')
}

fn valid_graph_id(id: &str) -> bool {
    if let Some(rest) = id.strip_prefix("proj_") { rest.len() >= 6 && rest.len() <= 32 && rest.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit()) } else { false }
}

fn sha_of(v: &Value) -> Result<String, CoreError> { Ok(sha256_hex(&canonical_bytes(v)?)) }

// ============================================================ rule

fn rule_digest_of(rule: &Value) -> Result<String, CoreError> {
    let mut c = rule.clone();
    if let Some(o) = c.as_object_mut() { o.remove("rule_digest"); }
    sha_of(&c)
}

fn builtin_rule_value() -> Value {
    let mut r: Value = serde_json::from_str(include_str!("../../fixtures/card-rules/one_point_cards.json")).expect("内置 card rule JSON 非法");
    if let Ok(d) = rule_digest_of(&r) { r["rule_digest"] = json!(d); }
    r
}

fn rule_copy(root: Option<&Path>, id: &str) -> Result<Value, CoreError> {
    if !valid_rule_id(id) { return Err(err_at("NF-CDR-013", "$.rule_id", format!("rule id 非法：{id:?}（小写字母开头，≤64，a-z0-9_）"))); }
    if id == BUILTIN_RULE_ID { return Ok(builtin_rule_value()); }
    let Some(root) = root else { return Err(err_at("NF-CDR-013", "$.rule_id", format!("rule {id} 不是内置规则；自定义 rule 需要 root（{RULE_DIR}/{id}.json）"))); };
    let p = root.join(RULE_DIR).join(format!("{id}.json"));
    let Some(r) = read_json(&p) else { return Err(err_at("NF-CDR-013", "$.rule_id", format!("card rule 不存在：{id}（{RULE_DIR}/{id}.json）"))) };
    let si = validate(RULE_SCHEMA, &r);
    if !si.is_empty() { return Err(err("NF-CDR-013", format!("card rule {id} 未过 schema：{}（{}）", si[0].message, si[0].path))); }
    if r["id"].as_str() != Some(id) { return Err(err("NF-CDR-013", format!("card rule 文件 id 与路径不一致：{id}"))); }
    if let Ok(calc) = rule_digest_of(&r) { if r["rule_digest"].as_str() != Some(calc.as_str()) { return Err(err("NF-CDR-015", format!("card rule {id} 的 rule_digest 与内容复算不符（被改/损坏）"))); } }
    Ok(r)
}

fn rule_issues(root: Option<&Path>, rule: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    for si in validate(RULE_SCHEMA, rule) { issues.push(issue("NF-CDR-002", &si.path, &si.message)); }
    if let Some(d) = rule["rule_digest"].as_str() {
        if let Ok(calc) = rule_digest_of(rule) { if calc != d { issues.push(issue("NF-CDR-015", "$.rule_digest", &format!("rule_digest 复算不符（声明 {d}，复算 {calc}）"))); } }
    }
    let order: Vec<&str> = rule["order"].as_array().map(|a| a.iter().filter_map(Value::as_str).collect()).unwrap_or_default();
    if order != vec!["cover", "body", "sources"] {
        issues.push(issue("NF-CDR-004", "$.order", "rule.order 必须为 [cover, body, sources]：映射 V6-29 cards form 的 title→cards→sources 顺序，缺/乱序会让 deck 无法通过 form-check"));
    }
    if rule["target_form"].as_str() != Some("cards") {
        issues.push(issue("NF-CDR-004", "$.target_form", "rule.target_form 必须是 cards（V6-31 只投影图文卡片形态）"));
    }
    if rule["body"]["one_point_one_card"].as_bool() != Some(true) {
        issues.push(issue("NF-CDR-004", "$.body.one_point_one_card", "rule.body.one_point_one_card 必须为 true（一卡一点；不支持多 point 混卡）"));
    }
    if rule["body"]["source_kind"].as_str() != Some("point_unit") {
        issues.push(issue("NF-CDR-004", "$.body.source_kind", "rule.body.source_kind 必须是 point_unit（正文只从 V6-26 point 投影，不按字数硬切）"));
    }
    if let Some(n) = rule["body"]["max_cards"].as_i64() { if !(1..=1000).contains(&n) { issues.push(issue("NF-CDR-004", "$.body.max_cards", "rule.body.max_cards 必须在 1..=1000")); } }
    let reg = crate::delivery_form::build_registry(root);
    let forms = reg["forms"].as_array().cloned().unwrap_or_default();
    let has_cards = forms.iter().any(|f| f["id"].as_str() == Some("cards"));
    if !has_cards {
        let conflicted = reg["conflicts"].as_array().map(|a| a.iter().any(|c| c["id"].as_str() == Some("cards"))).unwrap_or(false);
        let msg = if conflicted { "cards 交付形态处于注册表冲突状态（内置被域包冲突覆盖）：不能作为 rule.target_form" } else { "cards 交付形态未在 V6-29 交付形态注册表注册：rule.target_form=cards 无法校验" };
        issues.push(issue("NF-CDR-004", "$.target_form", msg));
    }
    issues
}

// ============================================================ tweaks / digests

fn validate_tweak(tweak: &Value, has_body: bool) -> Result<Value, CoreError> {
    match tweak {
        Value::Null => Ok(Value::Null),
        Value::Object(m) => {
            if m.is_empty() { return Err(err_at("NF-CDR-010", "$.tweak", "tweak 至少含 title/body/prefix/suffix/emphasis 之一；清除微调用 card-reset")); }
            let mut out = Map::new();
            for (k, v) in m {
                if !TWEAK_KEYS.contains(&k.as_str()) { return Err(err_at("NF-CDR-010", &format!("$.tweak.{k}"), format!("tweak 字段 {k} 不允许（只允许 title/body/prefix/suffix/emphasis）"))); }
                match k.as_str() {
                    "title" => {
                        let s = v.as_str().ok_or_else(|| err_at("NF-CDR-010", "$.tweak.title", "title 必须是 string"))?;
                        if s.trim().is_empty() { return Err(err_at("NF-CDR-010", "$.tweak.title", "title 不能为空")); }
                        if s.chars().count() > MAX_TWEAK_TITLE { return Err(err_at("NF-CDR-010", "$.tweak.title", format!("title 超过 {MAX_TWEAK_TITLE} 字符"))); }
                        out.insert(k.clone(), v.clone());
                    }
                    "body" => {
                        let s = v.as_str().ok_or_else(|| err_at("NF-CDR-010", "$.tweak.body", "body 必须是 string"))?;
                        if s.trim().is_empty() { return Err(err_at("NF-CDR-010", "$.tweak.body", "body 不能为空")); }
                        if s.chars().count() > MAX_TWEAK_BODY { return Err(err_at("NF-CDR-010", "$.tweak.body", format!("body 超过 {MAX_TWEAK_BODY} 字符"))); }
                        if !has_body { return Err(err_at("NF-CDR-010", "$.tweak.body", "该卡没有 canonical body（cover），只能 tweak title")); }
                        out.insert(k.clone(), v.clone());
                    }
                    "prefix" | "suffix" => {
                        let s = v.as_str().ok_or_else(|| err_at("NF-CDR-010", &format!("$.tweak.{k}"), format!("{k} 必须是 string")))?;
                        if s.chars().count() > MAX_TWEAK_AFFIX { return Err(err_at("NF-CDR-010", &format!("$.tweak.{k}"), format!("{k} 超过 {MAX_TWEAK_AFFIX} 字符"))); }
                        if !has_body { return Err(err_at("NF-CDR-010", &format!("$.tweak.{k}"), format!("该卡没有 canonical body（cover），不能 {k}"))); }
                        out.insert(k.clone(), v.clone());
                    }
                    "emphasis" => {
                        if !matches!(v.as_str(), Some("strong") | Some("em")) { return Err(err_at("NF-CDR-010", "$.tweak.emphasis", "emphasis 只能是 strong 或 em")); }
                        if !has_body { return Err(err_at("NF-CDR-010", "$.tweak.emphasis", "该卡没有 canonical body（cover），不能 emphasis")); }
                        out.insert(k.clone(), v.clone());
                    }
                    _ => unreachable!(),
                }
            }
            Ok(Value::Object(out))
        }
        _ => Err(err_at("NF-CDR-010", "$.tweak", "tweak 必须是 object 或 null")),
    }
}

fn tweak_digest_of(card_id: &str, tweak: &Value) -> Result<Value, CoreError> {
    if !tweak.is_object() { return Ok(Value::Null); }
    Ok(json!(sha_of(&json!({"schema": "nf-card-tweak/1", "card_id": card_id, "tweak": tweak}))?))
}

fn base_digest_of(card_id: &str, role: &str, title: &Value, body: &Value, source_digest: &str, rule_digest: &str) -> Result<String, CoreError> {
    sha_of(&json!({"schema": "nf-card-base/1", "card_id": card_id, "role": role, "title": title, "body": body, "source_digest": source_digest, "rule_digest": rule_digest}))
}

fn render_digest_of(card_id: &str, role: &str, title: &Value, body: &Value, source_digest: &str, rule_digest: &str, tweak: &Value) -> Result<String, CoreError> {
    sha_of(&json!({"schema": "nf-card-render/1", "card_id": card_id, "role": role, "title": title, "body": body, "source_digest": source_digest, "rule_digest": rule_digest, "tweak": tweak}))
}

fn deck_digest_of(deck: &Value) -> Result<String, CoreError> {
    let mut c = deck.clone();
    if let Some(o) = c.as_object_mut() { for k in ["deck_digest", "created_at", "updated_at", "by"] { o.remove(k); } }
    sha_of(&c)
}

fn apply_emphasis(core: &str, emphasis: Option<&str>) -> String {
    match emphasis {
        Some("strong") => format!("**{core}**"),
        Some("em") => format!("*{core}*"),
        _ => core.to_string(),
    }
}

#[allow(clippy::too_many_arguments)]
fn make_card(
    id: &str, ordinal: usize, role: &str, base_title: Option<&str>, base_body: Option<&str>,
    source_refs: Vec<Value>, rationale: Value, source_digest: &str, rule_digest: &str,
    tweak: Option<&Value>, entries: &[Value],
) -> Result<Value, CoreError> {
    let raw = tweak.cloned().unwrap_or(Value::Null);
    let t = validate_tweak(&raw, base_body.is_some())?;
    let base_title_v = match base_title { Some(s) => json!(s), None => Value::Null };
    let base_body_v = match base_body { Some(s) => json!(s), None => Value::Null };
    let title: Value = match t.get("title").and_then(Value::as_str) { Some(s) => json!(s), None => base_title_v.clone() };
    let body: Value = match base_body {
        None => Value::Null,
        Some(core) => {
            let core2 = match t.get("body").and_then(Value::as_str) { Some(s) => s.to_string(), None => core.to_string() };
            let emphasized = apply_emphasis(&core2, t.get("emphasis").and_then(Value::as_str));
            let mut out = String::new();
            if let Some(p) = t.get("prefix").and_then(Value::as_str) { out.push_str(p); }
            out.push_str(&emphasized);
            if let Some(s) = t.get("suffix").and_then(Value::as_str) { out.push_str(s); }
            json!(out)
        }
    };
    let base_digest = base_digest_of(id, role, &base_title_v, &base_body_v, source_digest, rule_digest)?;
    let render_digest = render_digest_of(id, role, &title, &body, source_digest, rule_digest, &t)?;
    let tweak_digest = tweak_digest_of(id, &t)?;
    let mut card = json!({
        "id": id, "ordinal": ordinal, "role": role, "title": title, "body": body,
        "source_refs": source_refs, "rationale": rationale,
        "source_digest": source_digest, "base_digest": base_digest,
        "tweak": t, "tweak_digest": tweak_digest, "render_digest": render_digest,
    });
    if role == "sources" && !entries.is_empty() { card["entries"] = json!(entries); }
    Ok(card)
}

// ============================================================ source resolution (V6-26 point / V6-30 graph; read-only)

struct PointNow { id: String, title: String, statement: String, version: i64, digest: String }

fn point_show_raw(root: &Path, id: &str, version: Option<i64>) -> Result<Value, CoreError> {
    let mut req = json!({"root": root.to_string_lossy().to_string(), "id": id});
    if let Some(v) = version { req["version"] = json!(v); }
    match crate::point_unit::point_show_op(&req) {
        Ok((_, out)) => Ok(out),
        Err(e) => Err(err_at("NF-CDR-003", "$.sources", format!("point 源不可解析（{id}）：{}", e.message))),
    }
}

fn point_from_out(id: &str, out: &Value) -> Result<PointNow, CoreError> {
    let statement = out["point"]["statement"].as_str().unwrap_or("").to_string();
    if statement.is_empty() { return Err(err_at("NF-CDR-003", "$.sources", format!("point {id} 的 statement 为空"))); }
    let digest = out["point"]["point_digest"].as_str().unwrap_or("").to_string();
    if !is_hex64(&digest) { return Err(err_at("NF-CDR-003", "$.sources", format!("point {id} 的 point_digest 非法"))); }
    let version = out["version"].as_i64().unwrap_or(1).max(1);
    Ok(PointNow {
        id: id.to_string(),
        title: out["point"]["title"].as_str().unwrap_or("").to_string(),
        statement,
        version,
        digest,
    })
}

fn point_now(root: &Path, id: &str, source_cache: &mut BTreeMap<String, (bool, Vec<Value>)>) -> Result<PointNow, CoreError> {
    let out = crate::point_unit::point_head_raw(root, id).map_err(|e| err_at("NF-CDR-003", "$.sources", format!("point 源不可解析（{id}）：{}", e.message)))?;
    let src = out.get("source").cloned().unwrap_or(Value::Null);
    let key = src.to_string();
    if !source_cache.contains_key(&key) {
        let (ok, issues) = crate::point_unit::point_source_check(root, &src);
        source_cache.insert(key.clone(), (ok, issues));
    }
    let (ok, issues) = source_cache.get(&key).cloned().unwrap_or((false, Vec::new()));
    if !ok {
        let msg = issues.first().and_then(|i| i["message"].as_str()).unwrap_or("来源/证据校验未通过");
        return Err(err_at("NF-CDR-003", "$.sources", format!("point 源 {id} 当前状态为 invalid（无效来源，不伪造卡片）：{msg}")));
    }
    let statement = out["statement"].as_str().unwrap_or("").to_string();
    if statement.is_empty() { return Err(err_at("NF-CDR-003", "$.sources", format!("point {id} 的 statement 为空"))); }
    let digest = out["point_digest"].as_str().unwrap_or("").to_string();
    if !is_hex64(&digest) { return Err(err_at("NF-CDR-003", "$.sources", format!("point {id} 的 point_digest 非法"))); }
    Ok(PointNow { id: id.to_string(), title: out["title"].as_str().unwrap_or("").to_string(), statement, version: out["version"].as_i64().unwrap_or(1).max(1), digest })
}

fn point_pinned(root: &Path, id: &str, digest: &str) -> Result<PointNow, CoreError> {
    if !is_hex64(digest) { return Err(err_at("NF-CDR-003", "$.card.source_digest", format!("point {id} 记录的 source_digest 非法"))); }
    let cur = point_show_raw(root, id, None)?;
    if cur["point"]["point_digest"].as_str() == Some(digest) {
        if cur["state"].as_str() != Some("valid") {
            let msg = cur["issues"].as_array().and_then(|a| a.first()).and_then(|i| i["message"].as_str()).unwrap_or("来源/证据校验未通过");
            return Err(err_at("NF-CDR-003", "$.card.source_refs", format!("point {id} 当前来源无效：{msg}")));
        }
        return point_from_out(id, &cur);
    }
    let versions = cur["versions"].as_array().cloned().unwrap_or_default();
    let hit = versions.iter().find(|v| v["point_digest"].as_str() == Some(digest)).and_then(|v| v["version"].as_i64());
    let Some(v) = hit else { return Err(err_at("NF-CDR-003", "$.card.source_refs", format!("point {id} 不存在 digest {digest} 的历史版本（无法还原 canonical 文本）"))); };
    let out = point_show_raw(root, id, Some(v))?;
    if out["point"]["point_digest"].as_str() != Some(digest) { return Err(err_at("NF-CDR-003", "$.card.source_refs", format!("point {id} v{v} 的 digest 与所钉 {digest} 不一致"))); }
    if out["state"].as_str() != Some("valid") { return Err(err_at("NF-CDR-003", "$.card.source_refs", format!("point {id} v{v} 历史版本的来源无效"))); }
    point_from_out(id, &out)
}

fn graph_load(root: &Path, graph_id: &str) -> Result<Value, CoreError> {
    if !valid_graph_id(graph_id) { return Err(err_at("NF-CDR-003", "$.graph_id", format!("来源图 id 非法：{graph_id:?}（应为 proj_<6–32 位小写字母数字>）"))); }
    match crate::projection_graph::load_graph_for_projection(root, graph_id) {
        Ok(g) => Ok(g),
        Err(e) => Err(err_at("NF-CDR-003", "$.graph_id", format!("V6-30 来源图不可用（{graph_id}）：{}", e.message))),
    }
}

// ============================================================ deck build

fn source_footnote_body(points: &[(String, PointNow, Value)]) -> String {
    let lines: Vec<String> = points.iter().map(|(sid, pt, r)| {
        let label = if pt.title.is_empty() { "未命名要点".to_string() } else { pt.title.clone() };
        format!("- {label} · source {sid} · point {} · v{} · {}", pt.id, r["version"].as_i64().unwrap_or(0), r["digest"].as_str().unwrap_or(""))
    }).collect();
    format!("来源脚注（规则 source_footnote，position=end）：\n{}", lines.join("\n"))
}

#[allow(clippy::too_many_arguments)]
fn build_deck(
    root: &Path, graph_id: &str, rule: &Value, tweaks: &BTreeMap<String, Value>,
    deck_id: Option<&str>, created_at: &str, updated_at: &str, by: &str,
) -> Result<Value, CoreError> {
    let graph_value = graph_load(root, graph_id)?;
    let graph = &graph_value;
    let gtitle = graph["title"].as_str().unwrap_or("未命名投影").to_string();
    let gdigest = graph["projection_digest"].as_str().unwrap_or("").to_string();
    let sources = graph["sources"].as_array().cloned().unwrap_or_default();
    let placements = graph["placements"].as_array().cloned().unwrap_or_default();

    // 顺序：longform placements → cards placements → 其余 point sources（图内 sources 顺序）；同一 source 只出一次。
    let mut order: Vec<String> = Vec::new();
    for form in ["longform", "cards"] {
        for p in &placements {
            if p["form"].as_str() != Some(form) { continue; }
            let sid = p["source_id"].as_str().unwrap_or("").to_string();
            if let Some(s) = sources.iter().find(|s| s["id"].as_str() == Some(sid.as_str())) {
                if s["kind"].as_str() == Some("point_unit") && !order.contains(&sid) { order.push(sid); }
            }
        }
    }
    for s in &sources {
        if s["kind"].as_str() == Some("point_unit") {
            let sid = s["id"].as_str().unwrap_or("").to_string();
            if !order.contains(&sid) { order.push(sid); }
        }
    }
    if order.is_empty() {
        return Err(err_at("NF-CDR-006", "$.sources", format!("来源图 {graph_id} 没有可用的 point_unit 源（空长文/空 points/只有数值源）：卡片正文需要至少 1 个 point 源，不生成空正文 deck")));
    }
    let max_cards = rule["body"]["max_cards"].as_i64().unwrap_or(0);
    if max_cards < 1 { return Err(err_at("NF-CDR-004", "$.rule.body.max_cards", "rule.body.max_cards 必须 ≥1")); }
    if order.len() as i64 > max_cards {
        return Err(err_at("NF-CDR-007", "$.body.max_cards", format!("point 源 {} 个超过 rule.body.max_cards={max_cards}：拆小 source graph，或 card-rule-save 保存更大上限的 rule", order.len())));
    }

    let mut points: Vec<(String, PointNow, Value)> = Vec::new();
    let mut seen_points: BTreeMap<String, String> = BTreeMap::new();
    let mut source_cache: BTreeMap<String, (bool, Vec<Value>)> = BTreeMap::new();
    for sid in &order {
        let s = sources.iter().find(|s| s["id"].as_str() == Some(sid.as_str())).unwrap();
        let ref_id = s["ref"].as_str().unwrap_or("").to_string();
        if let Some(other) = seen_points.get(&ref_id) {
            return Err(err_at("NF-CDR-008", "$.sources", format!("重复 point：source {other} 与 source {sid} 引用同一 point {ref_id}；一卡一点不允许同一 point 出多张卡")));
        }
        let pt = point_now(root, &ref_id, &mut source_cache)?;
        seen_points.insert(ref_id.clone(), sid.clone());
        let r = json!({
            "source_id": sid, "kind": "point_unit", "ref": ref_id, "point_id": ref_id, "title": pt.title,
            "version": pt.version, "digest": pt.digest, "path": format!("point-units/{}/v{}.json", ref_id, pt.version)
        });
        points.push((sid.clone(), pt, r));
    }

    let svd_seed = json!({
        "schema": "nf-card-source-version/1", "graph_id": graph_id, "graph_digest": gdigest,
        "points": points.iter().map(|(sid, p, _)| json!({"source_id": sid, "ref": p.id, "version": p.version, "digest": p.digest})).collect::<Vec<_>>()
    });
    let svd = sha_of(&svd_seed)?;
    let rule_digest = rule["rule_digest"].as_str().unwrap_or("").to_string();
    let rule_id = rule["id"].as_str().unwrap_or("").to_string();
    if !is_hex64(&gdigest) { return Err(err_at("NF-CDR-003", "$.graph_id", format!("来源图 {graph_id} 的 projection_digest 非法"))); }

    let mut cards: Vec<Value> = Vec::new();
    // ---- cover
    let cover_title = match rule["cover"]["from"].as_str() {
        Some("rule.title") => rule["title"].as_str().unwrap_or("").to_string(),
        _ => gtitle.clone(),
    };
    if cover_title.is_empty() || cover_title.chars().count() > 200 { return Err(err_at("NF-CDR-002", "$.cover.title", "封面标题需 1–200 字符（来自 source graph title 或 rule.title）")); }
    let gref = json!({"source_id": graph_id, "kind": "projection_graph", "ref": graph_id, "version": 1, "digest": gdigest, "path": format!("projections/{graph_id}.json")});
    let cover_rat = json!({
        "rule": "cover", "rule_id": rule_id, "basis": "source_graph.title",
        "why": format!("rule.cover.enabled=true 且 from=source.title：封面卡由 V6-30 来源图 {graph_id} 的 title 生成，先于正文（order[0]=cover，对应 cards form 的 title 单元）"),
        "path": format!("projections/{graph_id}.json")
    });
    let cover = make_card("card_cover", 0, "cover", Some(&cover_title), None, vec![gref.clone()], cover_rat, &gdigest, &rule_digest, tweaks.get("card_cover"), &[])?;
    cards.push(cover);

    // ---- one point one card
    for (i, (sid, pt, r)) in points.iter().enumerate() {
        let cid = format!("card_{}", pt.id);
        if cards.iter().any(|c| c["id"].as_str() == Some(cid.as_str())) { return Err(err_at("NF-CDR-008", "$.cards", format!("重复 card id：{cid}（point id 冲突）"))); }
        let btitle = if pt.title.is_empty() { pt.id.clone() } else { pt.title.clone() };
        let rat = json!({
            "rule": "one_point_one_card", "rule_id": rule_id, "basis": "point.statement",
            "why": format!("point {} 命中 one_point_one_card 规则恰好一次：title 取 point.title，body 取 point.statement；来源是本 deck 的 source {sid}（source_refs 指向该 point 的 version/digest/path）；一卡一点不与其他 point 混卡{COPYRIGHT_NOTE}", pt.id),
            "path": r["path"]
        });
        let card = make_card(&cid, i + 1, "point", Some(&btitle), Some(&pt.statement), vec![r.clone()], rat, &pt.digest, &rule_digest, tweaks.get(&cid), &[])?;
        cards.push(card);
    }

    // ---- source footnote (end)
    let entries: Vec<Value> = points.iter().map(|(_, _, r)| r.clone()).collect();
    let sbody = source_footnote_body(&points);
    let srat = json!({
        "rule": "source_footnote", "rule_id": rule_id, "basis": "card.source_refs[]",
        "why": "rule.source_footnote.enabled=true 且 position=end：末尾来源脚注卡由本 deck 实际引用的 point source_refs 逐条派生（title/source_id/point id/version/digest），不漏不伪造",
        "path": "cards/card_sources"
    });
    let scard = make_card("card_sources", points.len() + 1, "sources", Some("来源脚注"), Some(&sbody), entries.clone(), srat, &svd, &rule_digest, tweaks.get("card_sources"), &entries)?;
    cards.push(scard);

    // ---- V6-29 cards form-check（真实调用，不重造语义）
    let mut units: Vec<String> = vec!["title".to_string()];
    for _ in 0..points.len() { units.push("cards".to_string()); }
    units.push("sources".to_string());
    let fc_req = json!({"root": root.to_string_lossy().to_string(), "id": "cards", "delivery": {"units": units, "formats": ["md", "html"]}});
    let (_, form_check) = crate::delivery_form::form_check_op(&fc_req).map_err(|e| err_at("NF-CDR-004", "$.form_check", format!("V6-29 form-check 无法校验 cards：{}", e.message)))?;
    let ready = form_check["passed"].as_bool().unwrap_or(false);
    if !ready {
        let msg = form_check["issues"].as_array().and_then(|a| a.first()).and_then(|i| i["message"].as_str()).unwrap_or("cards form-check 未通过");
        return Err(err_at("NF-CDR-004", "$.form_check", format!("deck 未通过 V6-29 cards form-check（不标 ready）：{msg}")));
    }

    let id = match deck_id {
        Some(x) => { if !valid_deck_id(x) { return Err(err_at("NF-CDR-001", "$.id", format!("deck id 非法：{x:?}"))); } x.to_string() }
        None => {
            let seed = json!({"schema": "nf-card-deck-id/1", "rule_id": rule_id, "rule_version": rule["version"], "rule_digest": rule_digest, "source_graph": {"id": graph_id, "digest": gdigest}});
            format!("deck_{}", &sha_of(&seed)?[..16])
        }
    };
    let mut deck = json!({
        "schema": DECK_VALUE, "id": id, "title": gtitle,
        "rule_id": rule_id, "rule_version": rule["version"], "rule_digest": rule_digest,
        "source_graph": {"id": graph_id, "digest": gdigest},
        "source_version_digest": svd, "cards": cards, "form_check": form_check, "ready": ready,
        "created_at": created_at, "updated_at": updated_at, "by": by,
    });
    let d = deck_digest_of(&deck)?;
    deck["deck_digest"] = json!(d);
    let si = validate(DECK_SCHEMA, &deck);
    if !si.is_empty() { return Err(err("NF-CDR-016", format!("deck 自检失败（nf-card-deck schema）：{}（{}）", si[0].message, si[0].path))); }
    Ok(deck)
}

// ============================================================ deck validation / storage

fn deck_path(root: &Path, id: &str) -> PathBuf { root.join(DECK_DIR).join(format!("{id}.json")) }
fn history_dir(root: &Path, id: &str) -> PathBuf { root.join(HISTORY_DIR).join(id) }
fn history_path(root: &Path, id: &str, digest: &str) -> PathBuf { history_dir(root, id).join(format!("{digest}.json")) }

fn load_deck(root: &Path, id: &str, want: Option<&str>) -> Result<(Value, bool), CoreError> {
    if !valid_deck_id(id) { return Err(err_at("NF-CDR-005", "$.id", format!("deck id 非法：{id:?}（应为 deck_<16 位小写字母数字>）"))); }
    if let Some(d) = want {
        if !is_hex64(d) { return Err(err_at("NF-CDR-014", "$.digest", "digest 必须是 64hex 历史快照摘要")); }
        let p = history_path(root, id, d);
        let Some(deck) = read_json(&p) else { return Err(err("NF-CDR-014", format!("deck 历史快照不存在：{id}@{d}（{HISTORY_DIR}/{id}/{d}.json）"))); };
        let si = validate(DECK_SCHEMA, &deck);
        if !si.is_empty() { return Err(err("NF-CDR-015", format!("deck 历史快照 {d} 未过 schema：{}（{}）", si[0].message, si[0].path))); }
        if deck_digest_of(&deck)? != d || deck["deck_digest"].as_str() != Some(d) { return Err(err("NF-CDR-015", format!("deck 历史快照 {d} 的内容与摘要不符（被改/损坏）"))); }
        return Ok((deck, true));
    }
    let p = deck_path(root, id);
    let Some(deck) = read_json(&p) else { return Err(err("NF-CDR-005", format!("deck 不存在：{id}（{DECK_DIR}/{id}.json）"))) };
    let si = validate(DECK_SCHEMA, &deck);
    if !si.is_empty() { return Err(err("NF-CDR-015", format!("deck {id} 未过 schema：{}（{}）", si[0].message, si[0].path))); }
    if deck["id"].as_str() != Some(id) { return Err(err("NF-CDR-015", format!("deck 文件 id 与路径不一致：{id}"))); }
    if deck_digest_of(&deck)? != deck["deck_digest"].as_str().unwrap_or("") { return Err(err("NF-CDR-015", format!("deck {id} 的 deck_digest 与内容复算不符（被改/损坏）"))); }
    Ok((deck, false))
}

fn export_history(root: &Path, id: &str) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    if let Ok(rd) = fs::read_dir(history_dir(root, id)) {
        let mut files: Vec<PathBuf> = rd.flatten().map(|e| e.path()).filter(|p| p.is_file()).collect();
        files.sort();
        for p in files {
            let name = p.file_name().and_then(|x| x.to_str()).unwrap_or("");
            if let Some(d) = name.strip_suffix(".json") {
                if !is_hex64(d) { continue; }
                let g = read_json(&p).unwrap_or(Value::Null);
                out.push(json!({"digest": d, "updated_at": g["updated_at"], "path": format!("{HISTORY_DIR}/{id}/{d}.json")}));
            }
        }
    }
    out
}

fn snapshot_history(root: &Path, deck: &Value) -> Result<Value, CoreError> {
    let id = deck["id"].as_str().unwrap_or("");
    let digest = deck["deck_digest"].as_str().unwrap_or("");
    let p = history_path(root, id, digest);
    if !p.is_file() { write_replace(&p, &pretty(deck))?; }
    Ok(json!({"digest": digest, "path": format!("{HISTORY_DIR}/{id}/{digest}.json")}))
}

struct LockGuard { p: PathBuf }
impl Drop for LockGuard { fn drop(&mut self) { let _ = fs::remove_file(&self.p); } }

fn acquire_lock(root: &Path, id: &str) -> Result<LockGuard, CoreError> {
    let dir = history_dir(root, id);
    fs::create_dir_all(&dir).map_err(|e| err("NF-CDR-009", format!("创建锁目录失败：{e}")))?;
    let p = dir.join(".lock");
    for _ in 0..250 {
        match fs::OpenOptions::new().write(true).create_new(true).open(&p) {
            Ok(mut f) => { let _ = std::io::Write::write_all(&mut f, format!("{}", std::process::id()).as_bytes()); return Ok(LockGuard { p }); }
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => { std::thread::sleep(std::time::Duration::from_millis(10)); }
            Err(e) => return Err(err("NF-CDR-009", format!("获取 deck 写锁失败：{e}"))),
        }
    }
    Err(err("NF-CDR-009", format!("deck {id} 正被另一个写操作占用（并发写锁）；稍后重试并用 card show 读当前 deck_digest")))
}

fn deck_issues(root: Option<&Path>, deck: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    for si in validate(DECK_SCHEMA, deck) { issues.push(issue("NF-CDR-002", &si.path, &si.message)); }
    let cards = deck["cards"].as_array().cloned().unwrap_or_default();
    if cards.is_empty() { issues.push(issue("NF-CDR-002", "$.cards", "deck.cards 不能为空（至少 cover + sources）")); }
    let mut ids: BTreeSet<String> = BTreeSet::new();
    let mut point_refs: BTreeMap<String, String> = BTreeMap::new();
    let rule_digest = deck["rule_digest"].as_str().unwrap_or("").to_string();
    for (i, c) in cards.iter().enumerate() {
        let cid = c["id"].as_str().unwrap_or("").to_string();
        if !ids.insert(cid.clone()) { issues.push(issue("NF-CDR-008", &format!("$.cards[{i}].id"), &format!("duplicate card id：{cid}"))); }
        if c["ordinal"].as_u64() != Some(i as u64) { issues.push(issue("NF-CDR-002", &format!("$.cards[{i}].ordinal"), &format!("card {cid} 的 ordinal 应为 {i}（顺序稳定连续）"))); }
        let role = c["role"].as_str().unwrap_or("");
        let is_first = i == 0;
        let is_last = i + 1 == cards.len();
        match role {
            "cover" => {
                if !is_first { issues.push(issue("NF-CDR-002", &format!("$.cards[{i}].role"), "cover 卡必须位于 order[0]（封面只能一张且在最前）")); }
                if c["rationale"]["rule"].as_str() != Some("cover") { issues.push(issue("NF-CDR-002", &format!("$.cards[{i}].rationale.rule"), "cover 卡的 rationale.rule 必须是 cover")); }
                if c["body"].is_null() { if !c["tweak"].is_null() && c["tweak"].get("title").is_none() { issues.push(issue("NF-CDR-010", &format!("$.cards[{i}].tweak"), "cover 卡没有 canonical body，只能 tweak title")); } }
            }
            "sources" => {
                if !is_last { issues.push(issue("NF-CDR-002", &format!("$.cards[{i}].role"), "sources 来源脚注卡必须在末尾（order[2]=sources）")); }
                if c["rationale"]["rule"].as_str() != Some("source_footnote") { issues.push(issue("NF-CDR-002", &format!("$.cards[{i}].rationale.rule"), "sources 卡的 rationale.rule 必须是 source_footnote")); }
                let entries = c["entries"].as_array().map(|a| a.len()).unwrap_or(0);
                let refs = c["source_refs"].as_array().map(|a| a.len()).unwrap_or(0);
                if entries == 0 || entries != refs { issues.push(issue("NF-CDR-002", &format!("$.cards[{i}].entries"), "sources 卡必须带 entries 且与 source_refs 一一对应（来源脚注不漏、不伪造）")); }
            }
            "point" => {
                if is_first || is_last { issues.push(issue("NF-CDR-002", &format!("$.cards[{i}].role"), "body point 卡不能占据 cover/sources 位置（order：cover→body→sources）")); }
                if c["rationale"]["rule"].as_str() != Some("one_point_one_card") { issues.push(issue("NF-CDR-002", &format!("$.cards[{i}].rationale.rule"), "point 卡的 rationale.rule 必须是 one_point_one_card")); }
                let refs = c["source_refs"].as_array().cloned().unwrap_or_default();
                if refs.len() != 1 || refs[0]["kind"].as_str() != Some("point_unit") {
                    issues.push(issue("NF-CDR-002", &format!("$.cards[{i}].source_refs"), &format!("point 卡 {cid} 必须恰好引用 1 个 point_unit source（一卡一点；无源/多源 body 卡不允许）")));
                } else {
                    let r = &refs[0];
                    if r["digest"].as_str() != c["source_digest"].as_str() { issues.push(issue("NF-CDR-015", &format!("$.cards[{i}].source_digest"), &format!("point 卡 {cid} 的 source_digest 与 source_refs[0].digest 不一致"))); }
                    let pid = r["ref"].as_str().unwrap_or("").to_string();
                    if let Some(prev) = point_refs.insert(pid.clone(), cid.clone()) {
                        issues.push(issue("NF-CDR-008", &format!("$.cards[{i}].source_refs[0].ref"), &format!("重复 point {pid}：card {prev} 与 card {cid} 各出一张卡（一卡一点不允许重复）")));
                    }
                    for k in ["source_id", "version", "digest", "path"] {
                        if r.get(k).map(|x| x.is_null()).unwrap_or(true) { issues.push(issue("NF-CDR-002", &format!("$.cards[{i}].source_refs[0].{k}"), &format!("point 卡 {cid} 缺 source_ref.{k}（来源链不完整）"))); }
                    }
                }
            }
            _ => issues.push(issue("NF-CDR-002", &format!("$.cards[{i}].role"), &format!("未知 card role：{role:?}"))),
        }
        // rationale 可解释性：非空 basis/why/rule_id
        if c["rationale"]["why"].as_str().map(|s| s.trim().is_empty()).unwrap_or(true) || c["rationale"]["basis"].as_str().map(|s| s.trim().is_empty()).unwrap_or(true) || c["rationale"]["rule_id"].as_str().map(|s| s.trim().is_empty()).unwrap_or(true) {
            issues.push(issue("NF-CDR-002", &format!("$.cards[{i}].rationale"), &format!("card {cid} 缺 rationale（rule_id/basis/why 必填：每张卡为什么在这必须可解释）")));
        }
        if c["source_refs"].as_array().map(|a| a.is_empty()).unwrap_or(true) { issues.push(issue("NF-CDR-002", &format!("$.cards[{i}].source_refs"), &format!("card {cid} 无 source_refs（无源卡片不允许）"))); }
        // 摘要复算
        let render = render_digest_of(&cid, role, &c["title"], &c["body"], c["source_digest"].as_str().unwrap_or(""), &rule_digest, c.get("tweak").unwrap_or(&Value::Null));
        match render { Ok(d) => { if d != c["render_digest"].as_str().unwrap_or("") { issues.push(issue("NF-CDR-015", &format!("$.cards[{i}].render_digest"), &format!("card {cid} 的 render_digest 与内容复算不符（被改/损坏）"))); } }, Err(_) => issues.push(issue("NF-CDR-015", &format!("$.cards[{i}].render_digest"), "render_digest 无法复算")) }
        let tw = c.get("tweak").cloned().unwrap_or(Value::Null);
        if tw.is_null() {
            if !c.get("tweak_digest").map(|x| x.is_null()).unwrap_or(true) { issues.push(issue("NF-CDR-015", &format!("$.cards[{i}].tweak_digest"), &format!("card {cid} 无 tweak 但 tweak_digest 非 null"))); }
            match base_digest_of(&cid, role, &c["title"], &c["body"], c["source_digest"].as_str().unwrap_or(""), &rule_digest) { Ok(d) => { if d != c["base_digest"].as_str().unwrap_or("") { issues.push(issue("NF-CDR-015", &format!("$.cards[{i}].base_digest"), &format!("card {cid} 无 tweak 时 base_digest 应等于 canonical 文本摘要（复算不符）"))); } }, Err(_) => {} }
        } else {
            match tweak_digest_of(&cid, &tw) { Ok(Value::String(d)) => { if Some(d.as_str()) != c["tweak_digest"].as_str() { issues.push(issue("NF-CDR-015", &format!("$.cards[{i}].tweak_digest"), &format!("card {cid} 的 tweak_digest 与 tweak 复算不符"))); } }, _ => issues.push(issue("NF-CDR-015", &format!("$.cards[{i}].tweak_digest"), "tweak_digest 无法复算")) }
        }
    }
    if let Ok(calc) = deck_digest_of(deck) {
        if deck["deck_digest"].as_str() != Some(calc.as_str()) { issues.push(issue("NF-CDR-015", "$.deck_digest", &format!("deck_digest 复算不符（声明 {}，复算 {calc}）", deck["deck_digest"].as_str().unwrap_or("")))); }
    }
    let fc_passed = deck["form_check"]["passed"].as_bool().unwrap_or(false);
    if !fc_passed { issues.push(issue("NF-CDR-004", "$.form_check.passed", "deck 未通过 V6-29 cards form-check（form_check.passed=false），不得作为 ready deck 使用")); }
    if deck["ready"].as_bool() != Some(fc_passed) { issues.push(issue("NF-CDR-002", "$.ready", "deck.ready 必须等于 form_check.passed（未过 form-check 不能标 ready）")); }
    if let Some(root) = root {
        // 以当前 V6-29 注册表重算 cards form-check（不重造语义）
        let mut units: Vec<String> = Vec::new();
        if cards.iter().any(|c| c["role"].as_str() == Some("cover")) { units.push("title".to_string()); }
        let n_point = cards.iter().filter(|c| c["role"].as_str() == Some("point")).count();
        for _ in 0..n_point { units.push("cards".to_string()); }
        if cards.iter().any(|c| c["role"].as_str() == Some("sources")) { units.push("sources".to_string()); }
        let fc_req = json!({"root": root.to_string_lossy().to_string(), "id": "cards", "delivery": {"units": units, "formats": ["md", "html"]}});
        match crate::delivery_form::form_check_op(&fc_req) {
            Ok((_, rep)) => {
                if rep["passed"].as_bool() != Some(true) { issues.push(issue("NF-CDR-004", "$.form_check", "按当前 V6-29 cards 形态重算 form-check 未通过（form 注册表/形态被改？）")); }
                if rep["check_digest"] != deck["form_check"]["check_digest"] { issues.push(issue("NF-CDR-015", "$.form_check.check_digest", "form_check.check_digest 与 V6-29 当前重算不符（表单形态/注册表变化或报告被改）")); }
            }
            Err(e) => issues.push(issue("NF-CDR-004", "$.form_check", &format!("无法按 V6-29 cards 形态重算 form-check：{}", e.message))),
        }
    }
    issues
}

// ============================================================ diff

fn card_diff_compute(from: &Value, to: &Value) -> Result<Value, CoreError> {
    let from_cards = from["cards"].as_array().cloned().unwrap_or_default();
    let to_cards = to["cards"].as_array().cloned().unwrap_or_default();
    let mut changed: Vec<Value> = Vec::new();
    let mut added: Vec<Value> = Vec::new();
    let mut removed: Vec<Value> = Vec::new();
    let mut unchanged: Vec<Value> = Vec::new();
    let mut from_by: BTreeMap<String, Value> = BTreeMap::new();
    for c in &from_cards { from_by.insert(c["id"].as_str().unwrap_or("").to_string(), c.clone()); }
    let mut to_by: BTreeMap<String, Value> = BTreeMap::new();
    for c in &to_cards { to_by.insert(c["id"].as_str().unwrap_or("").to_string(), c.clone()); }
    for fc in &from_cards {
        let id = fc["id"].as_str().unwrap_or("").to_string();
        if let Some(tc) = to_by.get(&id) {
            if fc == tc {
                unchanged.push(json!(id));
            } else {
                changed.push(json!({
                    "card_id": id, "role": tc["role"],
                    "before": fc, "after": tc,
                    "before_digest": fc["render_digest"], "after_digest": tc["render_digest"],
                    "source_refs": tc["source_refs"], "path": format!("cards/{id}")
                }));
            }
        } else {
            removed.push(json!({"card_id": id, "role": fc["role"], "ordinal": fc["ordinal"], "card": fc}));
        }
    }
    for tc in &to_cards {
        let id = tc["id"].as_str().unwrap_or("").to_string();
        if !from_by.contains_key(&id) {
            added.push(json!({"card_id": id, "role": tc["role"], "ordinal": tc["ordinal"], "card": tc}));
        }
    }
    let summary = json!({
        "changed": changed.len(), "added": added.len(), "removed": removed.len(), "unchanged": unchanged.len(),
        "total_from": from_cards.len(), "total_to": to_cards.len()
    });
    let unchanged_count = unchanged.len();
    let mut diff = json!({
        "schema": DIFF_VALUE,
        "from": {"deck_id": from["id"], "deck_digest": from["deck_digest"]},
        "to": {"deck_id": to["id"], "deck_digest": to["deck_digest"]},
        "changed": changed, "added": added, "removed": removed,
        "unchanged": unchanged, "unchanged_count": unchanged_count,
        "summary": summary
    });
    let d = sha_of(&diff)?;
    diff["diff_digest"] = json!(d);
    let si = validate(DIFF_SCHEMA, &diff);
    if !si.is_empty() { return Err(err("NF-CDR-016", format!("card diff 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok(diff)
}

// ============================================================ evaluation (outdated)

struct DeckEval { state: String, issues: Vec<Value>, diff: Option<Value>, rule_changed: bool }

fn tweaks_of(deck: &Value) -> BTreeMap<String, Value> {
    let mut tweaks = BTreeMap::new();
    for c in deck["cards"].as_array().cloned().unwrap_or_default() {
        if c["tweak"].is_object() { tweaks.insert(c["id"].as_str().unwrap_or("").to_string(), c["tweak"].clone()); }
    }
    tweaks
}

fn evaluate_deck(root: &Path, deck: &Value) -> DeckEval {
    let rule_id = deck["rule_id"].as_str().unwrap_or("");
    let rule = match rule_copy(Some(root), rule_id) {
        Ok(r) => r,
        Err(e) => return DeckEval { state: "invalid".into(), issues: vec![e.to_value()], diff: None, rule_changed: false },
    };
    let rule_changed = rule["rule_digest"].as_str() != deck["rule_digest"].as_str();
    let tweaks = tweaks_of(deck);
    let gid = deck["source_graph"]["id"].as_str().unwrap_or("");
    match build_deck(root, gid, &rule, &tweaks, deck["id"].as_str(), deck["created_at"].as_str().unwrap_or(""), deck["updated_at"].as_str().unwrap_or(""), deck["by"].as_str().unwrap_or("local")) {
        Ok(expected) => {
            let diff = card_diff_compute(deck, &expected).ok();
            let card_changes = diff.as_ref().map(|d| d["summary"]["changed"].as_i64().unwrap_or(0) + d["summary"]["added"].as_i64().unwrap_or(0) + d["summary"]["removed"].as_i64().unwrap_or(0)).unwrap_or(i64::MAX);
            let outdated = card_changes > 0 || rule_changed || expected["deck_digest"] != deck["deck_digest"];
            DeckEval { state: if outdated { "outdated".into() } else { "fresh".into() }, issues: Vec::new(), diff, rule_changed }
        }
        Err(e) => DeckEval { state: "invalid".into(), issues: vec![e.to_value()], diff: None, rule_changed },
    }
}

// ============================================================ ops: read-only

pub fn card_rule_list_op(req: &Value) -> OpOutcome {
    let root = opt_root(req);
    let mut rules: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let b = builtin_rule_value();
    rules.push(json!({"id": b["id"], "title": b["title"], "version": b["version"], "rule_digest": b["rule_digest"], "builtin": true,
        "target_form": b["target_form"], "max_cards": b["body"]["max_cards"], "cover": b["cover"], "source_footnote": b["source_footnote"], "order": b["order"]}));
    if let Some(root) = &root {
        let dir = root.join(RULE_DIR);
        let mut files: Vec<PathBuf> = Vec::new();
        if let Ok(rd) = fs::read_dir(&dir) { for e in rd.flatten() { let p = e.path(); if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") { files.push(p); } } }
        files.sort();
        for p in files {
            let name = p.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string();
            let id = name.trim_end_matches(".json").to_string();
            if id == BUILTIN_RULE_ID { invalid.push(json!({"id": id, "code": "NF-CDR-013", "message": "card-rules/ 下不应有与内置 rule 同 id 的文件（内置不可覆盖）"})); continue; }
            match rule_copy(Some(root.as_path()), &id) {
                Ok(r) => {
                    let ri = rule_issues(Some(root.as_path()), &r);
                    if ri.is_empty() {
                        rules.push(json!({"id": r["id"], "title": r["title"], "version": r["version"], "rule_digest": r["rule_digest"], "builtin": false,
                            "target_form": r["target_form"], "max_cards": r["body"]["max_cards"], "cover": r["cover"], "source_footnote": r["source_footnote"], "order": r["order"],
                            "path": format!("{RULE_DIR}/{id}.json")}));
                    } else {
                        invalid.push(json!({"id": id, "code": ri[0]["code"], "message": ri[0]["message"], "issues": ri}));
                    }
                }
                Err(e) => invalid.push(json!({"id": id, "code": e.code, "message": e.message})),
            }
        }
    }
    Ok((0, json!({"schema": "nf-card-rule-list/1", "rules": rules, "count": rules.len(), "invalid": invalid})))
}

pub fn card_rule_show_op(req: &Value) -> OpOutcome {
    let root = opt_root(req);
    let id = req_str(req, "id")?;
    let rule = rule_copy(root.as_deref(), id)?;
    let ri = rule_issues(root.as_deref(), &rule);
    Ok((0, json!({"schema": "nf-card-rule-show/1", "found": true, "id": rule["id"], "builtin": id == BUILTIN_RULE_ID,
        "source": if id == BUILTIN_RULE_ID { "builtin".to_string() } else { format!("{RULE_DIR}/{id}.json") },
        "rule": rule, "rule_digest": rule["rule_digest"], "valid": ri.is_empty(), "issues": ri})))
}

pub fn card_rule_validate_op(req: &Value) -> OpOutcome {
    let root = opt_root(req);
    let rule = req.get("rule").cloned().ok_or_else(|| err_at("NF-CDR-001", "$.rule", "缺 rule（nf-card-rule/1 对象）"))?;
    let issues = rule_issues(root.as_deref(), &rule);
    let valid = issues.is_empty();
    let digest = if valid { rule_digest_of(&rule).ok() } else { None };
    Ok((0, json!({"schema": "nf-card-rule-validate/1", "valid": valid, "issues": issues, "error_count": issues.len(),
        "rule_id": rule.get("id").cloned().unwrap_or(Value::Null), "rule_digest": digest})))
}

pub fn card_validate_op(req: &Value) -> OpOutcome {
    let root = opt_root(req);
    let deck = req.get("deck").cloned().ok_or_else(|| err_at("NF-CDR-001", "$.deck", "缺 deck（nf-card-deck/1 对象）"))?;
    let issues = deck_issues(root.as_deref(), &deck);
    let valid = issues.is_empty();
    Ok((0, json!({"schema": "nf-card-validate/1", "valid": valid, "issues": issues, "error_count": issues.len(),
        "deck_id": deck.get("id").cloned().unwrap_or(Value::Null), "deck_digest": deck.get("deck_digest").cloned().unwrap_or(Value::Null)})))
}

pub fn card_show_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let id = req_str(req, "id")?;
    let want = opt_str(req, "digest")?.filter(|s| !s.is_empty());
    let (deck, historical) = load_deck(&root, id, want)?;
    let issues = deck_issues(Some(root.as_path()), &deck);
    if !issues.is_empty() {
        let cards_out: Vec<Value> = deck["cards"].as_array().cloned().unwrap_or_default().iter().map(|c| { let mut c2 = c.clone(); c2["state"] = json!("invalid"); c2 }).collect();
        let history = export_history(&root, id);
        let out = json!({
            "schema": "nf-card-show/1", "found": true, "id": id, "historical": historical,
            "state": "invalid", "ready": false, "deck": deck, "cards": cards_out, "card_count": cards_out.len(),
            "rule_id": deck["rule_id"], "rule_version": deck["rule_version"], "rule_digest": deck["rule_digest"], "rule_changed": false,
            "deck_digest": deck["deck_digest"], "source_graph": deck["source_graph"], "source_version_digest": deck["source_version_digest"],
            "pending_summary": Value::Null, "pending": Value::Null, "issues": issues, "history": history,
        });
        return Ok((0, out));
    }
    let ev = evaluate_deck(&root, &deck);
    let changed_ids: BTreeSet<String> = ev.diff.as_ref().map(|d| d["changed"].as_array().map(|a| a.iter().filter_map(|x| x["card_id"].as_str().map(str::to_string)).collect()).unwrap_or_default()).unwrap_or_default();
    let removed_ids: BTreeSet<String> = ev.diff.as_ref().map(|d| d["removed"].as_array().map(|a| a.iter().filter_map(|x| x["card_id"].as_str().map(str::to_string)).collect()).unwrap_or_default()).unwrap_or_default();
    let cards_out: Vec<Value> = deck["cards"].as_array().cloned().unwrap_or_default().iter().map(|c| {
        let mut c2 = c.clone();
        let cid = c["id"].as_str().unwrap_or("").to_string();
        let st = if ev.state == "invalid" { "invalid" } else if changed_ids.contains(&cid) { "outdated" } else if removed_ids.contains(&cid) { "removed" } else { "fresh" };
        c2["state"] = json!(st);
        c2
    }).collect();
    let history = export_history(&root, id);
    let pending_summary = ev.diff.as_ref().map(|d| d["summary"].clone()).unwrap_or(Value::Null);
    let out = json!({
        "schema": "nf-card-show/1", "found": true, "id": id, "historical": historical,
        "state": ev.state, "ready": deck["ready"], "deck": deck, "cards": cards_out, "card_count": cards_out.len(),
        "rule_id": deck["rule_id"], "rule_version": deck["rule_version"], "rule_digest": deck["rule_digest"], "rule_changed": ev.rule_changed,
        "deck_digest": deck["deck_digest"], "source_graph": deck["source_graph"], "source_version_digest": deck["source_version_digest"],
        "pending_summary": pending_summary, "pending": ev.diff, "issues": ev.issues, "history": history,
    });
    Ok((0, out))
}

pub fn card_list_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let mut decks: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let dir = root.join(DECK_DIR);
    let mut files: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) { for e in rd.flatten() { let p = e.path(); if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") { files.push(p); } } }
    files.sort();
    for p in files {
        let name = p.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string();
        let id = name.trim_end_matches(".json").to_string();
        match load_deck(&root, &id, None) {
            Ok((deck, _)) => {
                let issues = deck_issues(Some(root.as_path()), &deck);
                if !issues.is_empty() { invalid.push(json!({"id": id, "code": issues[0]["code"], "message": issues[0]["message"]})); continue; }
                let ev = evaluate_deck(&root, &deck);
                let summary = ev.diff.as_ref().map(|d| d["summary"].clone()).unwrap_or_else(|| json!({"changed":0,"added":0,"removed":0,"unchanged":0}));
                decks.push(json!({"id": deck["id"], "title": deck["title"], "rule_id": deck["rule_id"], "rule_changed": ev.rule_changed,
                    "state": ev.state, "ready": deck["ready"], "card_count": deck["cards"].as_array().map(|a| a.len()).unwrap_or(0),
                    "deck_digest": deck["deck_digest"], "updated_at": deck["updated_at"], "source_graph": deck["source_graph"],
                    "pending": {"changed": summary["changed"], "added": summary["added"], "removed": summary["removed"], "unchanged": summary["unchanged"]}}));
            }
            Err(e) => invalid.push(json!({"id": id, "code": e.code, "message": e.message})),
        }
    }
    let count = decks.len();
    Ok((0, json!({"schema": "nf-card-list/1", "root": root.display().to_string(), "decks": decks, "count": count, "invalid": invalid})))
}

pub fn card_history_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let id = req_str(req, "id")?;
    let _ = load_deck(&root, id, None)?;
    let history = export_history(&root, id);
    Ok((0, json!({"schema": "nf-card-history/1", "id": id, "history": history, "count": history.len()})))
}

pub fn card_diff_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let from_id = req_str(req, "from_id")?;
    let to_id = req_str(req, "to_id")?;
    let from_digest = opt_str(req, "from_digest")?.filter(|s| !s.is_empty());
    let to_digest = opt_str(req, "to_digest")?.filter(|s| !s.is_empty());
    let (from, _) = load_deck(&root, from_id, from_digest)?;
    let (to, _) = load_deck(&root, to_id, to_digest)?;
    let diff = card_diff_compute(&from, &to)?;
    Ok((0, diff))
}

// ============================================================ ops: write

pub fn card_rule_save_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let rule = req.get("rule").cloned().ok_or_else(|| err_at("NF-CDR-001", "$.rule", "缺 rule（nf-card-rule/1 对象）"))?;
    if !rule.is_object() { return Err(err_at("NF-CDR-001", "$.rule", "rule 必须是 object")); }
    let issues = rule_issues(Some(root.as_path()), &rule);
    if !issues.is_empty() { return Err(err_at("NF-CDR-002", issues[0]["path"].as_str().unwrap_or("$.rule"), format!("rule 校验失败：{}（共 {} 处）", issues[0]["message"].as_str().unwrap_or(""), issues.len()))); }
    let id = rule["id"].as_str().unwrap_or("").to_string();
    if id == BUILTIN_RULE_ID { return Err(err_at("NF-CDR-013", "$.rule.id", "内置 rule one_point_cards 不可覆盖/保存；换一个自定义 id")); }
    let digest = rule_digest_of(&rule)?;
    let p = root.join(RULE_DIR).join(format!("{id}.json"));
    let at = at_of(req);
    if p.is_file() {
        if let Some(existing) = read_json(&p) {
            if existing["rule_digest"].as_str() == Some(digest.as_str()) {
                return Ok((0, json!({"schema": OP_VALUE, "action": "rule-save", "ok": true, "already": true,
                    "deck_id": Value::Null, "deck_digest": Value::Null, "previous_deck_digest": Value::Null,
                    "changed": [], "added": [], "removed": [], "untouched": 0, "unchanged_count": 0, "deck": Value::Null,
                    "path": format!("{RULE_DIR}/{id}.json"), "rule_id": id, "rule_digest": digest, "rule": rule, "at": at, "message": "同一 rule 已存在且 rule_digest 相同（幂等）"})));
            }
        }
        return Err(err("NF-CDR-009", format!("rule id 已存在且内容不同：{id}（换 id 或 version 另存，已有 rule 不原地改）")));
    }
    write_replace(&p, &pretty(&rule))?;
    let out = json!({"schema": OP_VALUE, "action": "rule-save", "ok": true, "already": false,
        "deck_id": Value::Null, "deck_digest": Value::Null, "previous_deck_digest": Value::Null,
        "changed": [], "added": [], "removed": [], "untouched": 0, "unchanged_count": 0, "deck": Value::Null,
        "path": format!("{RULE_DIR}/{id}.json"), "rule_id": id, "rule_digest": digest, "rule": rule, "at": at, "by": by_of(req)});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-CDR-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}

fn check_expect(deck: &Value, req: &Value, id: &str) -> Result<(), CoreError> {
    if let Some(exp) = opt_str(req, "expect_deck_digest")?.filter(|s| !s.is_empty()) {
        if deck["deck_digest"].as_str() != Some(exp) {
            return Err(err_at("NF-CDR-009", "$.expect_deck_digest", format!("deck {id} 已变化：请求 expect_deck_digest={exp}，当前 {}", deck["deck_digest"].as_str().unwrap_or(""))));
        }
    }
    Ok(())
}

fn added_rows(deck: &Value) -> Vec<Value> {
    deck["cards"].as_array().cloned().unwrap_or_default().iter().map(|c| json!({"card_id": c["id"], "role": c["role"], "ordinal": c["ordinal"], "card": c})).collect()
}

pub fn card_project_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let graph_id = req_str(req, "graph_id")?;
    let rule_id = opt_str(req, "rule_id")?.filter(|s| !s.trim().is_empty()).unwrap_or(BUILTIN_RULE_ID);
    let rule = rule_copy(Some(root.as_path()), rule_id)?;
    let ri = rule_issues(Some(root.as_path()), &rule);
    if !ri.is_empty() { return Err(err_at("NF-CDR-004", ri[0]["path"].as_str().unwrap_or("$.rule"), format!("rule {rule_id} 不可用于卡片投影：{}", ri[0]["message"].as_str().unwrap_or("")))); }
    let at = at_of(req);
    let by = by_of(req);
    let deck = build_deck(&root, graph_id, &rule, &BTreeMap::new(), None, &at, &at, &by)?;
    let id = deck["id"].as_str().unwrap_or("").to_string();
    let p = deck_path(&root, &id);
    if p.is_file() {
        if let Ok((existing, _)) = load_deck(&root, &id, None) {
            if existing["deck_digest"] == deck["deck_digest"] {
                let n = existing["cards"].as_array().map(|a| a.len()).unwrap_or(0);
                let out = json!({"schema": OP_VALUE, "action": "project", "ok": true, "already": true,
                    "deck_id": id, "deck_digest": existing["deck_digest"], "previous_deck_digest": Value::Null,
                    "changed": [], "added": [], "removed": [], "untouched": n, "unchanged_count": n, "deck": existing,
                    "path": format!("{DECK_DIR}/{id}.json"), "at": at, "by": by,
                    "message": "同一 rule + source graph 已存在且 deck_digest 相同（幂等）"});
                return Ok((0, out));
            }
        }
        return Err(err("NF-CDR-009", format!("deck id 已存在且内容不同：{id}（同一 source graph/rule 但 tweak 等不同）；对已有 deck 用 card-reproject/card-tweak，或换 source graph")));
    }
    write_replace(&p, &pretty(&deck))?;
    let out = json!({"schema": OP_VALUE, "action": "project", "ok": true, "already": false,
        "deck_id": id, "deck_digest": deck["deck_digest"], "previous_deck_digest": Value::Null,
        "changed": [], "added": added_rows(&deck), "removed": [], "untouched": 0, "unchanged_count": 0,
        "deck": deck, "path": format!("{DECK_DIR}/{id}.json"), "at": at, "by": by, "rule_changed": false});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-CDR-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}

pub fn card_reproject_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let id = req_str(req, "id")?;
    let _lock = acquire_lock(&root, id)?;
    let (deck, _) = load_deck(&root, id, None)?;
    check_expect(&deck, req, id)?;
    let prev = deck["deck_digest"].as_str().unwrap_or("").to_string();
    let rule_id = opt_str(req, "rule_id")?.filter(|s| !s.trim().is_empty()).map(|s| s.to_string()).unwrap_or_else(|| deck["rule_id"].as_str().unwrap_or("").to_string());
    let rule = rule_copy(Some(root.as_path()), &rule_id).map_err(|e| err_at("NF-CDR-011", "$.rule_id", format!("reproject 失败（rule {rule_id} 不可用）：{}；旧 deck 未改，零写入", e.message)))?;
    let at = at_of(req);
    let by = by_of(req);
    let tweaks = tweaks_of(&deck);
    let expected = build_deck(&root, deck["source_graph"]["id"].as_str().unwrap_or(""), &rule, &tweaks, Some(id), deck["created_at"].as_str().unwrap_or(&at), &at, &by)
        .map_err(|e| err_at("NF-CDR-011", e.path.as_deref().unwrap_or("$"), format!("reproject 失败：坏 source/不可重算（零写入，旧 deck 未改）：{}", e.message)))?;
    let diff = card_diff_compute(&deck, &expected)?;
    let rule_changed = rule["rule_digest"].as_str() != deck["rule_digest"].as_str();
    let total = deck["cards"].as_array().map(|a| a.len()).unwrap_or(0);
    let no_card_changes = diff["summary"]["changed"].as_i64().unwrap_or(0) + diff["summary"]["added"].as_i64().unwrap_or(0) + diff["summary"]["removed"].as_i64().unwrap_or(0) == 0;
    if no_card_changes && !rule_changed && expected["deck_digest"] == deck["deck_digest"] {
        let out = json!({"schema": OP_VALUE, "action": "reproject", "ok": true, "already": true,
            "deck_id": id, "deck_digest": prev, "previous_deck_digest": prev,
            "changed": [], "added": [], "removed": [], "untouched": total, "unchanged_count": total, "deck": deck,
            "path": format!("{DECK_DIR}/{id}.json"), "at": at, "by": by, "rule_changed": false, "diff": diff,
            "message": "无 changed/added/removed：fresh 卡字节不变，未写盘"});
        let si = validate(OPERATION_SCHEMA, &out);
        if !si.is_empty() { return Err(err("NF-CDR-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
        return Ok((0, out));
    }
    let si = validate(DECK_SCHEMA, &expected);
    if !si.is_empty() { return Err(err("NF-CDR-016", format!("reproject 后 deck 自检失败：{}（{}）", si[0].message, si[0].path))); }
    let di = deck_issues(Some(root.as_path()), &expected);
    if !di.is_empty() { return Err(err_at("NF-CDR-011", di[0]["path"].as_str().unwrap_or("$"), format!("reproject 后校验失败（零写入）：{}", di[0]["message"].as_str().unwrap_or("")))); }
    // 原子顺序：先快照旧 deck，再单次原子替换 head（失败不留新 head）
    let snap = snapshot_history(&root, &deck)?;
    write_replace(&deck_path(&root, id), &pretty(&expected))?;
    let out = json!({"schema": OP_VALUE, "action": "reproject", "ok": true, "already": false,
        "deck_id": id, "deck_digest": expected["deck_digest"], "previous_deck_digest": prev,
        "changed": diff["changed"].clone(), "added": diff["added"].clone(), "removed": diff["removed"].clone(),
        "untouched": diff["unchanged_count"], "unchanged_count": diff["unchanged_count"], "deck": expected,
        "history": snap, "path": format!("{DECK_DIR}/{id}.json"), "at": at, "by": by,
        "rule_changed": rule_changed, "diff": diff});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-CDR-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}

fn canonical_card(root: &Path, deck: &Value, rule: &Value, card: &Value) -> Result<(Option<String>, Option<String>), CoreError> {
    match card["role"].as_str() {
        Some("cover") => {
            let title = match rule["cover"]["from"].as_str() {
                Some("rule.title") => rule["title"].as_str().unwrap_or("").to_string(),
                _ => deck["title"].as_str().unwrap_or("").to_string(),
            };
            Ok((Some(title), None))
        }
        Some("sources") => {
            let entries = card["entries"].as_array().cloned().unwrap_or_default();
            let pseudo: Vec<(String, PointNow, Value)> = entries.iter().map(|r| {
                (r["source_id"].as_str().unwrap_or("").to_string(),
                 PointNow { id: r["ref"].as_str().unwrap_or("").to_string(), title: r["title"].as_str().unwrap_or("").to_string(), statement: String::new(), version: r["version"].as_i64().unwrap_or(1), digest: r["digest"].as_str().unwrap_or("").to_string() },
                 r.clone())
            }).collect();
            Ok((Some("来源脚注".to_string()), Some(source_footnote_body(&pseudo))))
        }
        Some("point") => {
            let r = &card["source_refs"][0];
            let pid = r["ref"].as_str().unwrap_or("");
            let dg = card["source_digest"].as_str().unwrap_or("");
            let pt = point_pinned(root, pid, dg)?;
            let title = if pt.title.is_empty() { pt.id.clone() } else { pt.title.clone() };
            Ok((Some(title), Some(pt.statement)))
        }
        _ => Err(err_at("NF-CDR-002", "$.cards", "未知 card role（无法还原 canonical 文本）")),
    }
}

fn find_card_index(deck: &Value, card_id: &str) -> Option<usize> {
    deck["cards"].as_array().and_then(|a| a.iter().position(|c| c["id"].as_str() == Some(card_id)))
}

fn change_entry(old_card: &Value, new_card: &Value) -> Value {
    let id = new_card["id"].as_str().unwrap_or("");
    json!({"card_id": id, "role": new_card["role"], "before": old_card, "after": new_card,
        "before_digest": old_card["render_digest"], "after_digest": new_card["render_digest"],
        "source_refs": new_card["source_refs"], "path": format!("cards/{id}"), "tweaked": new_card["tweak"].is_object()})
}

pub fn card_tweak_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let id = req_str(req, "id")?;
    let card_id = req_str(req, "card_id")?;
    let raw_tweak = req.get("tweak").cloned().unwrap_or_else(|| {
        let mut m = Map::new();
        for k in TWEAK_KEYS { if let Some(v) = req.get(k) { m.insert(k.to_string(), v.clone()); } }
        Value::Object(m)
    });
    let _lock = acquire_lock(&root, id)?;
    let (deck, _) = load_deck(&root, id, None)?;
    check_expect(&deck, req, id)?;
    let Some(idx) = find_card_index(&deck, card_id) else { return Err(err_at("NF-CDR-012", "$.card_id", format!("card 不存在：{card_id}（deck {id} 的 cards[].id 见 card show）"))); };
    let old_card = deck["cards"][idx].clone();
    let rule = rule_copy(Some(root.as_path()), deck["rule_id"].as_str().unwrap_or(""))?;
    let (base_title, base_body) = canonical_card(&root, &deck, &rule, &old_card)?;
    let tweak = validate_tweak(&raw_tweak, base_body.is_some())?;
    if !tweak.is_object() { return Err(err_at("NF-CDR-010", "$.tweak", "card-tweak 需要非空 tweak（清除微调用 card-reset）")); }
    let prev = deck["deck_digest"].as_str().unwrap_or("").to_string();
    let total = deck["cards"].as_array().map(|a| a.len()).unwrap_or(0);
    if old_card["tweak"] == tweak {
        let out = json!({"schema": OP_VALUE, "action": "tweak", "ok": true, "already": true,
            "deck_id": id, "deck_digest": prev, "previous_deck_digest": prev,
            "changed": [], "added": [], "removed": [], "untouched": total, "unchanged_count": total, "deck": deck,
            "path": format!("{DECK_DIR}/{id}.json"), "at": at_of(req), "by": by_of(req), "message": "该卡已是同一 tweak（幂等，不写盘）"});
        let si = validate(OPERATION_SCHEMA, &out);
        if !si.is_empty() { return Err(err("NF-CDR-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
        return Ok((0, out));
    }
    let at = at_of(req);
    let by = by_of(req);
    let new_card = make_card(card_id, old_card["ordinal"].as_u64().unwrap_or(0) as usize, old_card["role"].as_str().unwrap_or(""),
        base_title.as_deref(), base_body.as_deref(), old_card["source_refs"].as_array().cloned().unwrap_or_default(),
        old_card["rationale"].clone(), old_card["source_digest"].as_str().unwrap_or(""), deck["rule_digest"].as_str().unwrap_or(""),
        Some(&tweak), &old_card["entries"].as_array().cloned().unwrap_or_default())?;
    let mut new_deck = deck.clone();
    new_deck["cards"][idx] = new_card.clone();
    new_deck["updated_at"] = json!(at);
    new_deck["by"] = json!(by);
    let d = deck_digest_of(&new_deck)?;
    new_deck["deck_digest"] = json!(d);
    let si = validate(DECK_SCHEMA, &new_deck);
    if !si.is_empty() { return Err(err("NF-CDR-016", format!("tweak 后 deck 自检失败：{}（{}）", si[0].message, si[0].path))); }
    let di = deck_issues(Some(root.as_path()), &new_deck);
    if !di.is_empty() { return Err(err_at("NF-CDR-011", di[0]["path"].as_str().unwrap_or("$"), format!("tweak 后校验失败（零写入）：{}", di[0]["message"].as_str().unwrap_or("")))); }
    let diff = card_diff_compute(&deck, &new_deck)?;
    let snap = snapshot_history(&root, &deck)?;
    write_replace(&deck_path(&root, id), &pretty(&new_deck))?;
    let out = json!({"schema": OP_VALUE, "action": "tweak", "ok": true, "already": false,
        "deck_id": id, "deck_digest": new_deck["deck_digest"], "previous_deck_digest": prev,
        "changed": [change_entry(&old_card, &new_card)], "added": [], "removed": [],
        "untouched": total - 1, "unchanged_count": total - 1, "deck": new_deck,
        "history": snap, "path": format!("{DECK_DIR}/{id}.json"), "at": at, "by": by, "diff": diff});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-CDR-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}

pub fn card_reset_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let id = req_str(req, "id")?;
    let card_id = req_str(req, "card_id")?;
    let _lock = acquire_lock(&root, id)?;
    let (deck, _) = load_deck(&root, id, None)?;
    check_expect(&deck, req, id)?;
    let Some(idx) = find_card_index(&deck, card_id) else { return Err(err_at("NF-CDR-012", "$.card_id", format!("card 不存在：{card_id}（deck {id} 的 cards[].id 见 card show）"))); };
    let old_card = deck["cards"][idx].clone();
    let prev = deck["deck_digest"].as_str().unwrap_or("").to_string();
    let total = deck["cards"].as_array().map(|a| a.len()).unwrap_or(0);
    let at = at_of(req);
    let by = by_of(req);
    if old_card["tweak"].is_null() {
        let out = json!({"schema": OP_VALUE, "action": "reset", "ok": true, "already": true,
            "deck_id": id, "deck_digest": prev, "previous_deck_digest": prev,
            "changed": [], "added": [], "removed": [], "untouched": total, "unchanged_count": total, "deck": deck,
            "path": format!("{DECK_DIR}/{id}.json"), "at": at, "by": by, "message": "该卡无 tweak（已是 canonical；幂等，不写盘）"});
        let si = validate(OPERATION_SCHEMA, &out);
        if !si.is_empty() { return Err(err("NF-CDR-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
        return Ok((0, out));
    }
    let rule = rule_copy(Some(root.as_path()), deck["rule_id"].as_str().unwrap_or(""))?;
    let (base_title, base_body) = canonical_card(&root, &deck, &rule, &old_card)?;
    let new_card = make_card(card_id, old_card["ordinal"].as_u64().unwrap_or(0) as usize, old_card["role"].as_str().unwrap_or(""),
        base_title.as_deref(), base_body.as_deref(), old_card["source_refs"].as_array().cloned().unwrap_or_default(),
        old_card["rationale"].clone(), old_card["source_digest"].as_str().unwrap_or(""), deck["rule_digest"].as_str().unwrap_or(""),
        None, &old_card["entries"].as_array().cloned().unwrap_or_default())?;
    let mut new_deck = deck.clone();
    new_deck["cards"][idx] = new_card.clone();
    new_deck["updated_at"] = json!(at);
    new_deck["by"] = json!(by);
    let d = deck_digest_of(&new_deck)?;
    new_deck["deck_digest"] = json!(d);
    let si = validate(DECK_SCHEMA, &new_deck);
    if !si.is_empty() { return Err(err("NF-CDR-016", format!("reset 后 deck 自检失败：{}（{}）", si[0].message, si[0].path))); }
    let di = deck_issues(Some(root.as_path()), &new_deck);
    if !di.is_empty() { return Err(err_at("NF-CDR-011", di[0]["path"].as_str().unwrap_or("$"), format!("reset 后校验失败（零写入）：{}", di[0]["message"].as_str().unwrap_or("")))); }
    let diff = card_diff_compute(&deck, &new_deck)?;
    let snap = snapshot_history(&root, &deck)?;
    write_replace(&deck_path(&root, id), &pretty(&new_deck))?;
    let out = json!({"schema": OP_VALUE, "action": "reset", "ok": true, "already": false,
        "deck_id": id, "deck_digest": new_deck["deck_digest"], "previous_deck_digest": prev,
        "changed": [change_entry(&old_card, &new_card)], "added": [], "removed": [],
        "untouched": total - 1, "unchanged_count": total - 1, "deck": new_deck,
        "history": snap, "path": format!("{DECK_DIR}/{id}.json"), "at": at, "by": by, "diff": diff});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-CDR-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}
