//! V6-32 长文→问答（nf-qa-rule/1 · nf-qa-set/1 · nf-qa-source-map/1 · nf-qa-operation/1）。
//!
//! - 读 op（side_effect=none，免 consent）：qa-rule-list / qa-rule-show / qa-rule-validate / qa-validate /
//!   qa-show / qa-list / qa-history / qa-source-map。
//! - 写 op（fs_write + edit capability + consent=confirm）：qa-rule-save / qa-generate / qa-confirm / qa-edit /
//!   qa-delete / qa-reproject。
//! - 输入是 V6-30 nf-projection-graph/1 的 point_unit sources（不复制/不改 point 本体，不重造 source graph）；
//!   每条 item = Q + A + source_refs(source_id/kind/ref/version/digest/path/locator/quote) + derived_from + edits/history。
//! - 规则是有限声明：target_form=qa · source_kind=point_unit · one_per_source(+question.variants 一源多候选) ·
//!   question(template/from) · answer(from=point.statement) · status=candidate · max_items；无 eval/脚本。
//! - 初始 status=candidate；confirmed 只能由 qa-confirm 显式确认且来源有效（存在/可解析/digest 对/非 outdated）；
//!   无来源/坏来源/缺 source 不能 confirmed；qa-edit → needs_review（保留 source_refs/derived_from/history）；
//!   qa-delete → deleted tombstone（不消失，保留来源）；改源 → outdated；qa-reproject 保留 edits、旧 set 进 history。
//! - set_digest = sha256(canonical(set 去掉 set_digest/created_at/updated_at/by))；item_digest 逐条可复算；
//!   form_check 真实调用 V6-29 qa 形态（title→questions→answers→sources）通过才 ready=true。

use crate::canonical::{canonical_bytes, sha256_hex};
use crate::error::{registry as code_registry, CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const ERROR_CODES: [&str; 18] = [
    "NF-QA-001", "NF-QA-002", "NF-QA-003", "NF-QA-004", "NF-QA-005", "NF-QA-006", "NF-QA-007", "NF-QA-008", "NF-QA-009",
    "NF-QA-010", "NF-QA-011", "NF-QA-012", "NF-QA-013", "NF-QA-014", "NF-QA-015", "NF-QA-016", "NF-QA-017", "NF-QA-018",
];

const RULE_SCHEMA: &str = "nf-qa-rule";
const SET_SCHEMA: &str = "nf-qa-set";
const MAP_SCHEMA: &str = "nf-qa-source-map";
const OPERATION_SCHEMA: &str = "nf-qa-operation";
const SET_VALUE: &str = "nf-qa-set/1";
const MAP_VALUE: &str = "nf-qa-source-map/1";
const OP_VALUE: &str = "nf-qa-operation/1";
const RULE_DIR: &str = "qa-rules";
const SET_DIR: &str = "qa-sets";
const HISTORY_DIR: &str = "qa-set-history";
const BUILTIN_RULE_ID: &str = "qa_one_per_point";
const QA_FORMATS: [&str; 3] = ["md", "html", "json"];
const MAX_QUESTION: usize = 500;
const MAX_ANSWER: usize = 8000;

// ============================================================ helpers

fn err(code: &str, msg: impl Into<String>) -> CoreError { CoreError::new(code).with_message(msg).at("$") }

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
    fs::create_dir_all(parent).map_err(|e| err("NF-QA-009", format!("创建目录失败：{}（{e}）", parent.display())))?;
    let tmp = parent.join(format!(".tmp-{}-{}", std::process::id(), SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0)));
    fs::write(&tmp, text.as_bytes()).map_err(|e| err("NF-QA-009", format!("写临时文件失败：{e}")))?;
    fs::rename(&tmp, path).map_err(|e| { let _ = fs::remove_file(&tmp); err("NF-QA-009", format!("落盘失败：{e}")) })
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(PathBuf::from(s.replace('\\', "/"))),
        _ => Err(err_at("NF-QA-001", "$.root", "缺 root（数据根路径，非空 string）")),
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
        _ => Err(err_at("NF-QA-001", &format!("$.{key}"), format!("缺 {key}（非空 string）"))),
    }
}

fn opt_str<'a>(req: &'a Value, key: &str) -> Result<Option<&'a str>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.as_str())),
        Some(_) => Err(err_at("NF-QA-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn opt_bool(req: &Value, key: &str) -> Result<bool, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(false),
        Some(Value::Bool(b)) => Ok(*b),
        Some(_) => Err(err_at("NF-QA-001", &format!("$.{key}"), format!("{key} 必须是 boolean"))),
    }
}

fn require_confirm(req: &Value) -> Result<(), CoreError> {
    if !opt_bool(req, "confirm")? { return Err(err_at("NF-QA-009", "$.confirm", "写操作需显式确认（CLI --confirm / MCP params._meta.consent=true）；无确认零副作用")); }
    Ok(())
}

fn at_of(req: &Value) -> String { opt_str(req, "at").ok().flatten().filter(|s| !s.is_empty()).map(|s| s.to_string()).unwrap_or_else(now_iso) }

fn by_of(req: &Value) -> String { opt_str(req, "by").ok().flatten().filter(|s| !s.trim().is_empty()).unwrap_or("local").to_string() }

fn valid_set_id(id: &str) -> bool {
    if let Some(rest) = id.strip_prefix("qaset_") { rest.len() == 16 && rest.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit()) } else { false }
}

fn valid_rule_id(id: &str) -> bool {
    let mut cs = id.chars();
    matches!(cs.next(), Some(c) if c.is_ascii_lowercase()) && id.len() <= 64 && cs.all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_')
}

fn valid_graph_id(id: &str) -> bool {
    if let Some(rest) = id.strip_prefix("proj_") { !rest.is_empty() && rest.len() <= 32 && rest.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit()) } else { false }
}

fn sha_of(v: &Value) -> Result<String, CoreError> { Ok(sha256_hex(&canonical_bytes(v)?)) }

// ============================================================ rule (nf-qa-rule/1)

fn rule_digest_of(rule: &Value) -> Result<String, CoreError> {
    let mut c = rule.clone();
    if let Some(o) = c.as_object_mut() { o.remove("rule_digest"); }
    sha_of(&c)
}

fn builtin_rule_value() -> Value {
    let mut r: Value = serde_json::from_str(include_str!("../../fixtures/qa-rules/one_per_point.json")).expect("内置 qa rule JSON 非法");
    if let Ok(d) = rule_digest_of(&r) { r["rule_digest"] = json!(d); }
    r
}

fn rule_copy(root: Option<&Path>, id: &str) -> Result<Value, CoreError> {
    if !valid_rule_id(id) { return Err(err_at("NF-QA-013", "$.rule_id", format!("rule id 非法：{id:?}（小写字母开头，≤64，a-z0-9_）"))); }
    if id == BUILTIN_RULE_ID { return Ok(builtin_rule_value()); }
    let Some(root) = root else { return Err(err_at("NF-QA-013", "$.rule_id", format!("rule {id} 不是内置规则；自定义 rule 需要 root（{RULE_DIR}/{id}.json）"))); };
    let p = root.join(RULE_DIR).join(format!("{id}.json"));
    let Some(r) = read_json(&p) else { return Err(err_at("NF-QA-013", "$.rule_id", format!("qa rule 不存在：{id}（{RULE_DIR}/{id}.json）"))) };
    let si = validate(RULE_SCHEMA, &r);
    if !si.is_empty() { return Err(err("NF-QA-013", format!("qa rule {id} 未过 schema：{}（{}）", si[0].message, si[0].path))); }
    if r["id"].as_str() != Some(id) { return Err(err("NF-QA-013", format!("qa rule 文件 id 与路径不一致：{id}"))); }
    if let Ok(calc) = rule_digest_of(&r) { if r["rule_digest"].as_str() != Some(calc.as_str()) { return Err(err("NF-QA-015", format!("qa rule {id} 的 rule_digest 与内容复算不符（被改/损坏）"))); } }
    Ok(r)
}

fn rule_templates(rule: &Value) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    let tpl = rule["question"]["template"].as_str().unwrap_or("").to_string();
    if !tpl.is_empty() { out.push(tpl); }
    if rule["one_per_source"].as_bool() == Some(false) {
        if let Some(arr) = rule["question"]["variants"].as_array() {
            for v in arr {
                if let Some(s) = v.as_str() {
                    if !s.is_empty() && !out.iter().any(|x| x == s) { out.push(s.to_string()); }
                }
            }
        }
    }
    out
}

fn rule_issues(root: Option<&Path>, rule: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    for si in validate(RULE_SCHEMA, rule) { issues.push(issue("NF-QA-002", &si.path, &si.message)); }
    if let Some(d) = rule["rule_digest"].as_str() {
        if let Ok(calc) = rule_digest_of(rule) { if calc != d { issues.push(issue("NF-QA-015", "$.rule_digest", &format!("rule_digest 复算不符（声明 {d}，复算 {calc}）"))); } }
    }
    if rule["target_form"].as_str() != Some("qa") {
        issues.push(issue("NF-QA-004", "$.target_form", "rule.target_form 必须是 qa（V6-32 只投影 V6-29 qa 交付形态）"));
    }
    if rule["source_kind"].as_str() != Some("point_unit") {
        issues.push(issue("NF-QA-004", "$.source_kind", "rule.source_kind 只能是 point_unit：V6-30 来源图只有 point_unit/computed_number/quantity，无 section source 实体（不伪造 section 来源）"));
    }
    if rule["status"].as_str() != Some("candidate") {
        issues.push(issue("NF-QA-004", "$.status", "rule.status 必须是 candidate（候选生成不得直接产出 confirmed/needs_review/deleted）"));
    }
    let one = rule["one_per_source"].as_bool();
    let variants = rule["question"]["variants"].as_array().cloned().unwrap_or_default();
    let tpl = rule["question"]["template"].as_str().unwrap_or("");
    if one == Some(false) && variants.is_empty() {
        issues.push(issue("NF-QA-004", "$.question.variants", "one_per_source=false（一源多候选）时必须声明 question.variants（1–5 条不同的问法模板）"));
    }
    if one == Some(true) && !variants.is_empty() {
        issues.push(issue("NF-QA-004", "$.question.variants", "one_per_source=true 时 variants 不生效：要一源多候选请显式设 one_per_source=false"));
    }
    if variants.iter().any(|v| v.as_str() == Some(tpl)) {
        issues.push(issue("NF-QA-004", "$.question.variants", "question.variants 不能与 question.template 重复（候选问法要可区分）"));
    }
    if let Some(n) = rule["max_items"].as_i64() { if !(1..=1000).contains(&n) { issues.push(issue("NF-QA-004", "$.max_items", "rule.max_items 必须在 1..=1000")); } }
    let reg = crate::delivery_form::build_registry(root);
    let forms = reg["forms"].as_array().cloned().unwrap_or_default();
    let has_qa = forms.iter().any(|f| f["id"].as_str() == Some("qa"));
    if !has_qa {
        let conflicted = reg["conflicts"].as_array().map(|a| a.iter().any(|c| c["id"].as_str() == Some("qa"))).unwrap_or(false);
        let msg = if conflicted { "qa 交付形态处于注册表冲突状态（内置被域包冲突覆盖）：不能作为 rule.target_form" } else { "qa 交付形态未在 V6-29 交付形态注册表注册：rule.target_form=qa 无法校验" };
        issues.push(issue("NF-QA-004", "$.target_form", msg));
    }
    issues
}

// ============================================================ digests / item model

fn item_digest_of(item: &Value) -> Result<String, CoreError> {
    let mut c = item.clone();
    if let Some(o) = c.as_object_mut() { o.remove("item_digest"); }
    sha_of(&c)
}

fn set_digest_of(set: &Value) -> Result<String, CoreError> {
    let mut c = set.clone();
    if let Some(o) = c.as_object_mut() { for k in ["set_digest", "created_at", "updated_at", "by"] { o.remove(k); } }
    sha_of(&c)
}

fn source_version_digest_of(gid: &str, gdigest: &str, sources: &[Value]) -> Result<String, CoreError> {
    sha_of(&json!({"schema": "nf-qa-source-version/1", "graph_id": gid, "graph_digest": gdigest, "sources": sources}))
}

fn status_counts(items: &[Value]) -> Value {
    let mut c = [0i64; 4];
    for it in items {
        match it["status"].as_str() {
            Some("candidate") => c[0] += 1,
            Some("needs_review") => c[1] += 1,
            Some("confirmed") => c[2] += 1,
            Some("deleted") => c[3] += 1,
            _ => {}
        }
    }
    json!({"candidate": c[0], "needs_review": c[1], "confirmed": c[2], "deleted": c[3]})
}

/// 展示/映射用有效状态：坏来源/无来源的 confirmed 永不显示为已确认；outdated 的 confirmed 需重新审阅。
fn effective_status(status: &str, item_state: &str) -> &'static str {
    if status == "confirmed" {
        match item_state {
            "invalid" => "candidate",
            "outdated" => "needs_review",
            _ => "confirmed",
        }
    } else {
        match status {
            "candidate" => "candidate",
            "needs_review" => "needs_review",
            "deleted" => "deleted",
            _ => "candidate",
        }
    }
}

// ============================================================ source resolution (V6-26 point / V6-30 graph; read-only)

#[derive(Clone)]
struct PointNow { id: String, title: String, statement: String, version: i64, digest: String }

fn point_now(root: &Path, id: &str, source_cache: &mut BTreeMap<String, (bool, Vec<Value>)>) -> Result<PointNow, CoreError> {
    let out = crate::point_unit::point_head_raw(root, id).map_err(|e| err_at("NF-QA-003", "$.sources", format!("point 源不可解析（{id}）：{}", e.message)))?;
    let src = out.get("source").cloned().unwrap_or(Value::Null);
    let key = src.to_string();
    if !source_cache.contains_key(&key) {
        let (ok, issues) = crate::point_unit::point_source_check(root, &src);
        source_cache.insert(key.clone(), (ok, issues));
    }
    let (ok, issues) = source_cache.get(&key).cloned().unwrap_or((false, Vec::new()));
    if !ok {
        let msg = issues.first().and_then(|i| i["message"].as_str()).unwrap_or("来源/证据校验未通过");
        return Err(err_at("NF-QA-003", "$.sources", format!("point 源 {id} 当前状态为 invalid（无效来源，不生成候选问答）：{msg}")));
    }
    let statement = out["statement"].as_str().unwrap_or("").to_string();
    if statement.is_empty() { return Err(err_at("NF-QA-003", "$.sources", format!("point {id} 的 statement 为空（不能作为答案来源块）"))); }
    let digest = out["point_digest"].as_str().unwrap_or("").to_string();
    if !is_hex64(&digest) { return Err(err_at("NF-QA-003", "$.sources", format!("point {id} 的 point_digest 非法"))); }
    Ok(PointNow { id: id.to_string(), title: out["title"].as_str().unwrap_or("").to_string(), statement, version: out["version"].as_i64().unwrap_or(1).max(1), digest })
}

fn graph_load(root: &Path, graph_id: &str) -> Result<Value, CoreError> {
    if !valid_graph_id(graph_id) { return Err(err_at("NF-QA-003", "$.graph_id", format!("来源图 id 非法：{graph_id:?}（应为 proj_<1–32 位小写字母数字>）"))); }
    match crate::projection_graph::load_graph_for_projection(root, graph_id) {
        Ok(g) => Ok(g),
        Err(e) => Err(err_at("NF-QA-003", "$.graph_id", format!("V6-30 来源图不可用（{graph_id}）：{}", e.message))),
    }
}

struct RefCheck { state: String, current_digest: Option<String>, current_version: Option<i64>, title: Option<String>, issues: Vec<(String, String)> }

/// 校验一条 source_ref：必须能解析到 V6-30 source + 实际 point 文件（path/version/digest/quote/locator 全对）。
/// state: valid（所钉版本==当前且有效）| outdated（历史版本可解析且有效，源已改版）| invalid（坏来源）。
fn source_ref_check(root: &Path, graph_sources: Option<&Vec<Value>>, r: &Value, cache: &mut BTreeMap<String, Result<Value, String>>) -> RefCheck {
    let mut out = RefCheck { state: "invalid".into(), current_digest: None, current_version: None, title: None, issues: Vec::new() };
    let sid = r["source_id"].as_str().unwrap_or("");
    let kind = r["kind"].as_str().unwrap_or("");
    let ref_id = r["ref"].as_str().unwrap_or("");
    let version = r["version"].as_i64().unwrap_or(0);
    let digest = r["digest"].as_str().unwrap_or("");
    let path = r["path"].as_str().unwrap_or("");
    let locator = r["locator"].as_str().unwrap_or("");
    let quote = r["quote"].as_str().unwrap_or("");
    if sid.is_empty() || ref_id.is_empty() || kind != "point_unit" || version < 1 || !is_hex64(digest) || path.is_empty() || locator.is_empty() || quote.is_empty() {
        out.issues.push(("NF-QA-003".into(), "source_ref 字段不完整（需 source_id/kind=point_unit/ref/version/digest/path/locator/quote）".into()));
        return out;
    }
    if let Some(gs) = graph_sources {
        let Some(src) = gs.iter().find(|s| s["id"].as_str() == Some(sid)) else {
            out.issues.push(("NF-QA-003".into(), format!("source_id {sid} 不在来源图 sources 中（来源缺失/已删/坏引用）")));
            return out;
        };
        if src["kind"].as_str() != Some("point_unit") {
            out.issues.push(("NF-QA-003".into(), format!("来源图 source {sid} 的 kind={} 不是 point_unit（不能作问答来源块）", src["kind"].as_str().unwrap_or("?"))));
            return out;
        }
        if src["ref"].as_str() != Some(ref_id) {
            out.issues.push(("NF-QA-003".into(), format!("source_id {sid} 在来源图指向 ref={}，但 source_ref.ref={ref_id}（坏引用）", src["ref"].as_str().unwrap_or(""))));
            return out;
        }
    }
    let expect_path = format!("point-units/{ref_id}/v{version}.json");
    if path != expect_path {
        out.issues.push(("NF-QA-003".into(), format!("source_ref.path 与来源实际路径不符：声明 {path}，应为 {expect_path}（不能跳回原块）")));
        return out;
    }
    // 轻量读取：head + 所钉版本的原件（不计算 point-summary/usage），来源有效性按 source JSON 在 cache 内复用。
    // cache 值形如 {"point_digest","statement","title","state"(valid|invalid),"current_digest","current_version","is_current"}。
    let key = format!("{ref_id}@v{version}");
    if !cache.contains_key(&key) {
        let res: Result<Value, String> = (|| {
            let head = crate::point_unit::point_head_raw(root, ref_id).map_err(|e| e.message)?;
            let head_ver = head["version"].as_i64().unwrap_or(0);
            let is_current = head_ver == version;
            let unit: Value = if is_current { head.clone() } else {
                match crate::point_unit::point_version_raw(root, ref_id, version).map_err(|e| e.message)? {
                    Some(u) => u,
                    None => return Err(format!("point {ref_id} 不存在版本 v{version}")),
                }
            };
            let src = unit.get("source").cloned().unwrap_or(Value::Null);
            let skey = format!("§src§{}", src.to_string());
            let ok_msg: Result<(), String> = match cache.get(&skey) {
                Some(Ok(_)) => Ok(()),
                Some(Err(m)) => Err(m.clone()),
                None => {
                    let (ok, issues) = crate::point_unit::point_source_check(root, &src);
                    if ok { cache.insert(skey, Ok(Value::Null)); Ok(()) } else {
                        let m = issues.first().and_then(|i| i["message"].as_str()).unwrap_or("来源/证据校验未通过").to_string();
                        cache.insert(skey, Err(m.clone())); Err(m)
                    }
                }
            };
            let (valid, invalid_msg) = match ok_msg { Ok(()) => (true, String::new()), Err(m) => (false, m) };
            Ok(json!({
                "point_digest": unit["point_digest"], "statement": unit["statement"], "title": unit["title"],
                "valid": valid, "invalid_msg": invalid_msg,
                "current_digest": head["point_digest"], "current_version": head_ver, "is_current": is_current
            }))
        })();
        cache.insert(key.clone(), res);
    }
    let show = match cache.get(&key) {
        Some(Ok(v)) => v.clone(),
        Some(Err(m)) => { out.issues.push(("NF-QA-003".into(), format!("point 源不可解析（{ref_id} v{version}）：{m}"))); return out; }
        None => { out.issues.push(("NF-QA-003".into(), format!("point 源不可解析（{ref_id} v{version}）"))); return out; }
    };
    let pd = show["point_digest"].as_str().unwrap_or("");
    if pd != digest {
        out.issues.push(("NF-QA-003".into(), format!("source_ref.digest 与 point {ref_id} v{version} 的 point_digest 不符（声明 {digest}，实际 {pd}）")));
        return out;
    }
    if show["valid"].as_bool() != Some(true) {
        let m = show["invalid_msg"].as_str().unwrap_or("来源/证据校验未通过");
        out.issues.push(("NF-QA-003".into(), format!("point 源 {ref_id} v{version} 的来源/证据无效：{m}")));
        return out;
    }
    let st = show["statement"].as_str().unwrap_or("");
    if st != quote {
        out.issues.push(("NF-QA-003".into(), format!("source_ref.quote 与 point {ref_id} v{version} 的 statement 不一致（来源块文本不可信）")));
        return out;
    }
    if locator != "statement" {
        out.issues.push(("NF-QA-003".into(), format!("source_ref.locator={locator} 非法：当前来源块字段只有 statement")));
        return out;
    }
    out.title = Some(show["title"].as_str().unwrap_or("").to_string());
    out.current_digest = show["current_digest"].as_str().map(str::to_string);
    out.current_version = show["current_version"].as_i64();
    out.state = if show["is_current"].as_bool().unwrap_or(false) { "valid".into() } else { "outdated".into() };
    out
}

// ============================================================ set build

fn render_template(t: &str, title: &str, statement: &str) -> String {
    t.replace("{title}", title).replace("{statement}", statement)
}

fn set_id_of(rule: &Value, graph_id: &str, graph_digest: &str) -> Result<String, CoreError> {
    let seed = json!({"schema": "nf-qa-set-id/1", "rule_id": rule["id"], "rule_version": rule["version"], "rule_digest": rule["rule_digest"], "source_graph": {"id": graph_id, "digest": graph_digest}});
    Ok(format!("qaset_{}", &sha_of(&seed)?[..16]))
}

fn item_id_of(set_id: &str, source_id: &str, template_index: usize) -> Result<String, CoreError> {
    let seed = json!({"schema": "nf-qa-item-id/1", "set_id": set_id, "source_id": source_id, "template_index": template_index});
    Ok(format!("qa_{}", &sha_of(&seed)?[..16]))
}

#[allow(clippy::too_many_arguments)]
fn build_set(
    root: &Path, graph_id: &str, rule: &Value, prev: Option<&Value>, set_id: Option<&str>,
    created_at: &str, updated_at: &str, by: &str, self_check: bool,
) -> Result<Value, CoreError> {
    let graph = graph_load(root, graph_id)?;
    let gtitle = { let t = graph["title"].as_str().unwrap_or(""); if t.trim().is_empty() { "未命名问答集".to_string() } else { t.to_string() } };
    let gdigest = graph["projection_digest"].as_str().unwrap_or("").to_string();
    if !is_hex64(&gdigest) { return Err(err_at("NF-QA-003", "$.graph_id", format!("来源图 {graph_id} 的 projection_digest 非法"))); }
    let sources = graph["sources"].as_array().cloned().unwrap_or_default();
    let placements = graph["placements"].as_array().cloned().unwrap_or_default();

    // 顺序：placements 首次出现顺序 → 其余 point_unit sources（图内 sources 顺序）；同一 source 只出一次。
    let mut order: Vec<String> = Vec::new();
    for p in &placements {
        let sid = p["source_id"].as_str().unwrap_or("").to_string();
        if let Some(s) = sources.iter().find(|s| s["id"].as_str() == Some(sid.as_str())) {
            if s["kind"].as_str() == Some("point_unit") && !order.contains(&sid) { order.push(sid); }
        }
    }
    for s in &sources {
        if s["kind"].as_str() == Some("point_unit") {
            let sid = s["id"].as_str().unwrap_or("").to_string();
            if !order.contains(&sid) { order.push(sid); }
        }
    }
    if order.is_empty() {
        return Err(err_at("NF-QA-006", "$.sources", format!("来源图 {graph_id} 没有可用的 point_unit 源（空长文/空 points/只有数值源）：问答候选需要至少 1 个 point 源，不生成空问答集")));
    }
    let templates = rule_templates(rule);
    if templates.is_empty() { return Err(err_at("NF-QA-004", "$.rule.question.template", "rule 没有可用的问题模板")); }
    let max_items = rule["max_items"].as_i64().unwrap_or(0);
    if max_items < 1 { return Err(err_at("NF-QA-004", "$.rule.max_items", "rule.max_items 必须 ≥1")); }
    let total = order.len() * templates.len();
    if total as i64 > max_items {
        return Err(err_at("NF-QA-007", "$.items", format!("候选问答 {total} 条（{} 个 point × {} 个问法模板）超过 rule.max_items={max_items}：拆小 source graph，或 qa-rule-save 保存更大上限的 rule", order.len(), templates.len())));
    }

    let rule_id = rule["id"].as_str().unwrap_or("").to_string();
    let rule_version = rule["version"].as_str().unwrap_or("").to_string();
    let rule_digest = rule["rule_digest"].as_str().unwrap_or("").to_string();
    if !is_hex64(&rule_digest) { return Err(err_at("NF-QA-013", "$.rule_digest", "rule.rule_digest 非法（需 64hex 且可复算）")); }
    let id = match set_id {
        Some(x) => { if !valid_set_id(x) { return Err(err_at("NF-QA-001", "$.id", format!("set id 非法：{x:?}（应为 qaset_<16 位小写字母数字>）"))); } x.to_string() }
        None => set_id_of(rule, graph_id, &gdigest)?,
    };

    let mut points: Vec<(String, PointNow, Value)> = Vec::new();
    let mut seen_points: BTreeMap<String, String> = BTreeMap::new();
    let mut source_cache: BTreeMap<String, (bool, Vec<Value>)> = BTreeMap::new();
    for sid in &order {
        let s = sources.iter().find(|s| s["id"].as_str() == Some(sid.as_str())).unwrap();
        let ref_id = s["ref"].as_str().unwrap_or("").to_string();
        if let Some(other) = seen_points.get(&ref_id) {
            return Err(err_at("NF-QA-008", "$.sources", format!("重复 point：source {other} 与 source {sid} 引用同一 point {ref_id}；一源一问答不允许同一 point 出多条")));
        }
        let pt = point_now(root, &ref_id, &mut source_cache)?;
        seen_points.insert(ref_id.clone(), sid.clone());
        let r = json!({
            "source_id": sid, "kind": "point_unit", "ref": ref_id, "point_id": ref_id, "title": pt.title,
            "version": pt.version, "digest": pt.digest, "path": format!("point-units/{}/v{}.json", ref_id, pt.version),
            "locator": "statement", "quote": pt.statement
        });
        points.push((sid.clone(), pt, r));
    }
    let sv_sources: Vec<Value> = points.iter().map(|(sid, p, r)| json!({
        "source_id": sid, "ref": p.id, "version": p.version, "digest": p.digest
    })).collect();
    let svd = source_version_digest_of(graph_id, &gdigest, &sv_sources)?;

    let prev_by_id: BTreeMap<String, Value> = prev.map(|p| {
        p["items"].as_array().cloned().unwrap_or_default().into_iter()
            .map(|it| (it["id"].as_str().unwrap_or("").to_string(), it)).collect()
    }).unwrap_or_default();
    let prev_created = prev.and_then(|p| p["created_at"].as_str()).map(str::to_string);
    let created = prev_created.unwrap_or_else(|| created_at.to_string());

    let mut items: Vec<Value> = Vec::new();
    let mut seen_item_ids: BTreeSet<String> = BTreeSet::new();
    let mut ordinal: usize = 0;
    for (sid, pt, r) in &points {
        for (ti, tpl) in templates.iter().enumerate() {
            let qtitle = if pt.title.trim().is_empty() { pt.id.clone() } else { pt.title.clone() };
            let question = render_template(tpl, &qtitle, &pt.statement);
            if question.trim().is_empty() { return Err(err_at("NF-QA-002", "$.items", format!("问题模板渲染为空（source {sid} / template_index {ti}）"))); }
            if question.chars().count() > MAX_QUESTION { return Err(err_at("NF-QA-002", "$.items", format!("渲染后的问题超过 {MAX_QUESTION} 字符（source {sid}）：改短 rule.question.template"))); }
            let iid = item_id_of(&id, sid, ti)?;
            if !seen_item_ids.insert(iid.clone()) { return Err(err_at("NF-QA-008", "$.items", format!("重复 item id：{iid}"))); }
            let derived = json!({
                "rule_id": rule_id, "rule_version": rule_version, "rule_digest": rule_digest,
                "source_id": sid, "source_kind": "point_unit", "template_index": ti, "path": r["path"]
            });
            let new_item = |q: &str, a: &str, status: &str, edits: Value, history: Value| -> Result<Value, CoreError> {
                let mut it = json!({
                    "id": iid, "ordinal": ordinal, "question": q, "answer": a, "status": status,
                    "source_refs": [r.clone()], "derived_from": derived.clone(), "edits": edits, "history": history,
                    "item_digest": ""
                });
                let d = item_digest_of(&it)?;
                it["item_digest"] = json!(d);
                Ok(it)
            };
            let item = match prev_by_id.get(&iid) {
                None => new_item(&question, &pt.statement, "candidate", json!([]), json!([]))?,
                Some(old) => {
                    let old_ref = &old["source_refs"][0];
                    let old_digest = old_ref["digest"].as_str().unwrap_or("");
                    let old_ver = old_ref["version"].as_i64().unwrap_or(0);
                    let old_rule_digest = old["derived_from"]["rule_digest"].as_str().unwrap_or("");
                    let source_changed = old_digest != pt.digest.as_str() || old_ver != pt.version;
                    let rule_changed = old_rule_digest != rule_digest.as_str();
                    let old_status = old["status"].as_str().unwrap_or("candidate");
                    let edits = old["edits"].as_array().cloned().unwrap_or_default();
                    let mut history = old["history"].as_array().cloned().unwrap_or_default();
                    let has_edits = !edits.is_empty();
                    let (q, a, new_status): (String, String, String) = if old_status == "deleted" {
                        (old["question"].as_str().unwrap_or("").to_string(), old["answer"].as_str().unwrap_or("").to_string(), "deleted".to_string())
                    } else if has_edits {
                        let ns = if (source_changed || rule_changed) && old_status == "confirmed" { "needs_review" } else if old_status == "confirmed" { "confirmed" } else { old_status };
                        (old["question"].as_str().unwrap_or("").to_string(), old["answer"].as_str().unwrap_or("").to_string(), ns.to_string())
                    } else {
                        let ns = if (source_changed || rule_changed) && old_status == "confirmed" { "needs_review" } else { old_status };
                        (question.clone(), pt.statement.clone(), ns.to_string())
                    };
                    if source_changed || rule_changed {
                        let why = if source_changed && rule_changed { "来源摘要与规则均变化" } else if source_changed { "来源摘要变化" } else { "规则变化" };
                        history.push(json!({
                            "action": "reproject", "at": updated_at, "by": by,
                            "from_status": old_status, "to_status": new_status,
                            "note": format!("{why}：旧答 outdated，重投影到当前来源/规则（v{} → v{}）；confirmed 降 needs_review，deleted 保持 tombstone", old_ver, pt.version)
                        }));
                    }
                    new_item(&q, &a, &new_status, json!(edits), json!(history))?
                }
            };
            items.push(item);
            ordinal += 1;
        }
    }

    // V6-29 qa form-check（真实调用，不重造语义）：title→questions→answers→sources。
    let n = items.len();
    let mut units: Vec<String> = vec!["title".to_string()];
    for _ in 0..n { units.push("questions".to_string()); }
    for _ in 0..n { units.push("answers".to_string()); }
    units.push("sources".to_string());
    let fc_req = json!({"root": root.to_string_lossy().to_string(), "id": "qa", "delivery": {"units": units, "formats": QA_FORMATS}});
    let (_, form_check) = crate::delivery_form::form_check_op(&fc_req).map_err(|e| err_at("NF-QA-004", "$.form_check", format!("V6-29 form-check 无法校验 qa：{}", e.message)))?;
    let ready = form_check["passed"].as_bool().unwrap_or(false);
    if !ready {
        let msg = form_check["issues"].as_array().and_then(|a| a.first()).and_then(|i| i["message"].as_str()).unwrap_or("qa form-check 未通过");
        return Err(err_at("NF-QA-004", "$.form_check", format!("set 未通过 V6-29 qa form-check（不标 ready）：{msg}")));
    }

    let mut set = json!({
        "schema": SET_VALUE, "id": id, "title": gtitle,
        "rule_id": rule_id, "rule_version": rule_version, "rule_digest": rule_digest,
        "source_graph": {"id": graph_id, "digest": gdigest},
        "source_version_digest": svd, "items": items, "form_check": form_check, "ready": ready,
        "created_at": created, "updated_at": updated_at, "by": by,
    });
    let d = set_digest_of(&set)?;
    set["set_digest"] = json!(d);
    if self_check {
        let si = validate(SET_SCHEMA, &set);
        if !si.is_empty() { return Err(err("NF-QA-016", format!("set 自检失败（nf-qa-set schema）：{}（{}）", si[0].message, si[0].path))); }
    }
    Ok(set)
}

// ============================================================ semantic validation

fn set_issues(root: Option<&Path>, set: &Value, check_schema: bool) -> Vec<Value> {
    let mut cache: BTreeMap<String, Result<Value, String>> = BTreeMap::new();
    set_issues_cached(root, set, check_schema, &mut cache)
}

fn set_issues_cached(root: Option<&Path>, set: &Value, check_schema: bool, ref_cache: &mut BTreeMap<String, Result<Value, String>>) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    if check_schema { for si in validate(SET_SCHEMA, set) { issues.push(issue("NF-QA-002", &si.path, &si.message)); } }
    let rule_id = set["rule_id"].as_str().unwrap_or("");
    let rule_digest = set["rule_digest"].as_str().unwrap_or("");
    let rule = match root {
        Some(root) => match rule_copy(Some(root), rule_id) {
            Ok(r) => Some(r),
            Err(e) => { issues.push(e.to_value()); None }
        },
        None => None,
    };
    let one_per_source = rule.as_ref().and_then(|r| r["one_per_source"].as_bool()).unwrap_or(false);

    // 来源图（V6-30）：必须存在且 projection_digest 对齐；不对齐时不做逐 ref 对齐（避免拿坏图当依据）。
    let mut graph_sources: Option<Vec<Value>> = None;
    if let Some(root) = root {
        let gid = set["source_graph"]["id"].as_str().unwrap_or("");
        match crate::projection_graph::load_graph_for_projection(root, gid) {
            Ok(g) => {
                if g["projection_digest"].as_str() != set["source_graph"]["digest"].as_str() {
                    issues.push(issue("NF-QA-015", "$.source_graph.digest", "source_graph.digest 与 V6-30 来源图当前 projection_digest 不一致（来源图被改/损坏）"));
                } else {
                    graph_sources = Some(g["sources"].as_array().cloned().unwrap_or_default());
                }
            }
            Err(e) => issues.push(issue("NF-QA-003", "$.source_graph", &format!("来源图不可用（{gid}）：{}", e.message))),
        }
    }

    let empty_items: Vec<Value> = Vec::new();
    let items: &Vec<Value> = set["items"].as_array().unwrap_or(&empty_items);
    let mut ids: BTreeSet<String> = BTreeSet::new();
    let mut per_source_count: BTreeMap<String, usize> = BTreeMap::new();
    let mut refs_by_source: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    let mut unique_sources: Vec<Value> = Vec::new();
    for (i, item) in items.iter().enumerate() {
        let qid = item["id"].as_str().unwrap_or("").to_string();
        if !ids.insert(qid.clone()) { issues.push(issue("NF-QA-008", &format!("$.items[{i}].id"), &format!("重复 item id：{qid}"))); }
        if item["ordinal"].as_u64() != Some(i as u64) {
            issues.push(issue("NF-QA-002", &format!("$.items[{i}].ordinal"), &format!("item {qid} 的 ordinal 应为 {i}（顺序稳定连续）")));
        }
        if let Ok(calc) = item_digest_of(item) {
            if calc != item["item_digest"].as_str().unwrap_or("") {
                issues.push(issue("NF-QA-015", &format!("$.items[{i}].item_digest"), &format!("item {qid} 的 item_digest 与内容复算不符（被改/损坏）")));
            }
        }
        let refs = item["source_refs"].as_array().cloned().unwrap_or_default();
        if refs.is_empty() {
            issues.push(issue("NF-QA-018", &format!("$.items[{i}].source_refs"), &format!("item {qid} 无 source_refs（无来源的 A 只能 candidate/unconfirmed，不能 confirmed）")));
        }
        let mut item_invalid_sources: Vec<String> = Vec::new();
        let mut item_source_ids: BTreeSet<String> = BTreeSet::new();
        for (j, r) in refs.iter().enumerate() {
            let sid = r["source_id"].as_str().unwrap_or("").to_string();
            if !sid.is_empty() { item_source_ids.insert(sid.clone()); }
            if let Some(root) = root {
                let ck = source_ref_check(root, graph_sources.as_ref(), r, ref_cache);
                for (code, msg) in &ck.issues {
                    issues.push(issue(code, &format!("$.items[{i}].source_refs[{j}]"), msg));
                }
                if ck.state == "invalid" { item_invalid_sources.push(sid.clone()); }
            }
            if !sid.is_empty() {
                let key = format!("{}|{}|{}|{}", r["ref"].as_str().unwrap_or(""), r["version"], r["digest"].as_str().unwrap_or(""), r["path"].as_str().unwrap_or(""));
                refs_by_source.entry(sid.clone()).or_default().insert(key);
                if !unique_sources.iter().any(|s| s["source_id"].as_str() == Some(sid.as_str())) {
                    unique_sources.push(json!({"source_id": sid, "ref": r["ref"], "version": r["version"], "digest": r["digest"]}));
                }
            }
        }
        if one_per_source {
            for sid in &item_source_ids { *per_source_count.entry(sid.clone()).or_insert(0) += 1; }
        }
        let df = &item["derived_from"];
        if df["rule_id"].as_str() != Some(rule_id)
            || df["rule_digest"].as_str() != Some(rule_digest)
            || df["rule_version"].as_str() != set["rule_version"].as_str()
        {
            issues.push(issue("NF-QA-002", &format!("$.items[{i}].derived_from"), &format!("item {qid} 的 derived_from 与 set 的 rule_id/rule_version/rule_digest 不一致")));
        }
        if df["source_id"].as_str() != refs.first().and_then(|r| r["source_id"].as_str()) {
            issues.push(issue("NF-QA-002", &format!("$.items[{i}].derived_from.source_id"), &format!("item {qid} 的 derived_from.source_id 必须等于 source_refs[0].source_id")));
        }
        if df["source_kind"].as_str() != Some("point_unit") {
            issues.push(issue("NF-QA-002", &format!("$.items[{i}].derived_from.source_kind"), &format!("item {qid} 的 derived_from.source_kind 必须为 point_unit")));
        }
        // status gate：confirmed 必须 source 有效 + 有显式 confirm 行为 + history 末条一致
        let status = item["status"].as_str().unwrap_or("");
        let hist = item["history"].as_array().cloned().unwrap_or_default();
        if let Some(last) = hist.last() {
            if last["to_status"].as_str() != Some(status) {
                issues.push(issue("NF-QA-018", &format!("$.items[{i}].status"), &format!("item {qid} 的 status={status} 与 history 末条 to_status={} 不一致（状态转换必须留痕）", last["to_status"].as_str().unwrap_or(""))));
            }
        }
        if status == "confirmed" {
            if refs.is_empty() {
                issues.push(issue("NF-QA-018", &format!("$.items[{i}].status"), &format!("item {qid} 标 confirmed 但无来源块（source_refs 为空）：无来源的 A 不给已确认")));
            } else if root.is_some() && !item_invalid_sources.is_empty() {
                issues.push(issue("NF-QA-018", &format!("$.items[{i}].status"), &format!("item {qid} 标 confirmed 但来源无效/缺失（{}）：无有效来源不能 confirmed，显示降级为 candidate", item_invalid_sources.join(","))));
            }
            let has_confirm = hist.iter().any(|h| h["action"].as_str() == Some("confirm") && h["to_status"].as_str() == Some("confirmed"));
            if !has_confirm {
                issues.push(issue("NF-QA-018", &format!("$.items[{i}].history"), &format!("item {qid} 标 confirmed 但 history 无显式 confirm 行为（不能自动/手工直接置 confirmed）")));
            }
        }
        if status == "deleted" && refs.is_empty() {
            issues.push(issue("NF-QA-018", &format!("$.items[{i}].source_refs"), &format!("item {qid} 的 tombstone 丢了 source_refs（删除须保留来源）")));
        }
    }
    if one_per_source {
        for (sid, c) in &per_source_count {
            if *c > 1 {
                issues.push(issue("NF-QA-008", "$.items", &format!("rule.one_per_source=true 但 source {sid} 有 {c} 个 item（一源一答不允许重复）")));
            }
        }
    }
    for (sid, keys) in &refs_by_source {
        if keys.len() > 1 {
            issues.push(issue("NF-QA-008", "$.items", &format!("同一 source_id {sid} 的 source_refs 不一致（多 item 必须引用同一来源版本）")));
        }
    }
    // source_version_digest 复算（从 items 的 source_refs 汇总去重）
    if let Ok(calc) = source_version_digest_of(
        set["source_graph"]["id"].as_str().unwrap_or(""),
        set["source_graph"]["digest"].as_str().unwrap_or(""),
        &unique_sources,
    ) {
        if calc != set["source_version_digest"].as_str().unwrap_or("") {
            issues.push(issue("NF-QA-015", "$.source_version_digest", "source_version_digest 与 items 的来源版本/摘要复算不符（被改/损坏）"));
        }
    }
    // form_check：内嵌报告 + 真实 V6-29 qa 形态重算
    let fc_passed = set["form_check"]["passed"].as_bool().unwrap_or(false);
    if !fc_passed { issues.push(issue("NF-QA-004", "$.form_check.passed", "set 未通过 V6-29 qa form-check（form_check.passed=false），不得作为 ready set 使用")); }
    if set["ready"].as_bool() != Some(fc_passed) { issues.push(issue("NF-QA-002", "$.ready", "set.ready 必须等于 form_check.passed（未过 form-check 不能标 ready）")); }
    if let Some(root) = root {
        let n = items.len();
        let mut units: Vec<String> = vec!["title".to_string()];
        for _ in 0..n { units.push("questions".to_string()); }
        for _ in 0..n { units.push("answers".to_string()); }
        units.push("sources".to_string());
        let fc_req = json!({"root": root.to_string_lossy().to_string(), "id": "qa", "delivery": {"units": units, "formats": QA_FORMATS}});
        match crate::delivery_form::form_check_op(&fc_req) {
            Ok((_, rep)) => {
                if rep["passed"].as_bool() != Some(true) { issues.push(issue("NF-QA-004", "$.form_check", "按当前 V6-29 qa 形态重算 form-check 未通过（form 注册表/形态被改？）")); }
                if rep["check_digest"] != set["form_check"]["check_digest"] {
                    issues.push(issue("NF-QA-015", "$.form_check.check_digest", "form_check.check_digest 与 V6-29 当前重算不符（表单形态/注册表变化或报告被改）"));
                }
            }
            Err(e) => issues.push(issue("NF-QA-004", "$.form_check", &format!("无法按 V6-29 qa 形态重算 form-check：{}", e.message))),
        }
    }
    if let Ok(calc) = set_digest_of(set) {
        if calc != set["set_digest"].as_str().unwrap_or("") {
            issues.push(issue("NF-QA-015", "$.set_digest", &format!("set_digest 复算不符（声明 {}，复算 {calc}）", set["set_digest"].as_str().unwrap_or(""))));
        }
    }
    issues
}

// ============================================================ diff / evaluation

fn qa_diff_compute(from: &Value, to: &Value) -> Result<Value, CoreError> {
    let from_items = from["items"].as_array().cloned().unwrap_or_default();
    let to_items = to["items"].as_array().cloned().unwrap_or_default();
    let mut from_by: BTreeMap<String, Value> = BTreeMap::new();
    for it in &from_items { from_by.insert(it["id"].as_str().unwrap_or("").to_string(), it.clone()); }
    let mut to_by: BTreeMap<String, Value> = BTreeMap::new();
    for it in &to_items { to_by.insert(it["id"].as_str().unwrap_or("").to_string(), it.clone()); }
    let mut changed: Vec<Value> = Vec::new();
    let mut added: Vec<Value> = Vec::new();
    let mut removed: Vec<Value> = Vec::new();
    let mut unchanged: Vec<Value> = Vec::new();
    for (i, ti) in to_items.iter().enumerate() {
        let id = ti["id"].as_str().unwrap_or("").to_string();
        match from_by.get(&id) {
            None => added.push(json!({"qa_id": id, "ordinal": ti["ordinal"], "item": ti})),
            Some(fi) => {
                if fi == ti {
                    unchanged.push(json!(id));
                } else {
                    changed.push(json!({
                        "qa_id": id, "before": fi, "after": ti,
                        "before_digest": fi["item_digest"], "after_digest": ti["item_digest"],
                        "source_refs": ti["source_refs"], "path": format!("items[{i}]")
                    }));
                }
            }
        }
    }
    for fi in &from_items {
        let id = fi["id"].as_str().unwrap_or("").to_string();
        if !to_by.contains_key(&id) {
            removed.push(json!({"qa_id": id, "ordinal": fi["ordinal"], "item": fi}));
        }
    }
    let summary = json!({
        "changed": changed.len(), "added": added.len(), "removed": removed.len(), "unchanged": unchanged.len(),
        "total_from": from_items.len(), "total_to": to_items.len()
    });
    let uc = unchanged.len();
    let mut diff = json!({
        "schema": "nf-qa-diff/1",
        "from": {"set_id": from["id"], "set_digest": from["set_digest"]},
        "to": {"set_id": to["id"], "set_digest": to["set_digest"]},
        "changed": changed, "added": added, "removed": removed,
        "unchanged": unchanged, "unchanged_count": uc, "summary": summary
    });
    let d = sha_of(&diff)?;
    diff["diff_digest"] = json!(d);
    Ok(diff)
}

struct SetEval { state: String, issues: Vec<Value>, diff: Option<Value>, rule_changed: bool }

fn evaluate_set(root: &Path, set: &Value) -> SetEval {
    let rule_id = set["rule_id"].as_str().unwrap_or("");
    let rule = match rule_copy(Some(root), rule_id) {
        Ok(r) => r,
        Err(e) => return SetEval { state: "invalid".into(), issues: vec![e.to_value()], diff: None, rule_changed: false },
    };
    let rule_changed = rule["rule_digest"].as_str() != set["rule_digest"].as_str();
    let gid = set["source_graph"]["id"].as_str().unwrap_or("");
    match build_set(root, gid, &rule, Some(set), set["id"].as_str(), set["created_at"].as_str().unwrap_or(""), set["updated_at"].as_str().unwrap_or(""), set["by"].as_str().unwrap_or("local"), false) {
        Ok(expected) => {
            let diff = qa_diff_compute(set, &expected).ok();
            let changes = diff.as_ref().map(|d| d["summary"]["changed"].as_i64().unwrap_or(0) + d["summary"]["added"].as_i64().unwrap_or(0) + d["summary"]["removed"].as_i64().unwrap_or(0)).unwrap_or(i64::MAX);
            let outdated = changes > 0 || rule_changed || expected["set_digest"] != set["set_digest"];
            SetEval { state: if outdated { "outdated".into() } else { "fresh".into() }, issues: Vec::new(), diff, rule_changed }
        }
        Err(e) => SetEval { state: "invalid".into(), issues: vec![e.to_value()], diff: None, rule_changed },
    }
}

fn set_path(root: &Path, id: &str) -> PathBuf { root.join(SET_DIR).join(format!("{id}.json")) }
fn history_dir(root: &Path, id: &str) -> PathBuf { root.join(HISTORY_DIR).join(id) }
fn history_path(root: &Path, id: &str, digest: &str) -> PathBuf { history_dir(root, id).join(format!("{digest}.json")) }

fn load_set(root: &Path, id: &str, want: Option<&str>) -> Result<(Value, bool), CoreError> {
    if !valid_set_id(id) { return Err(err_at("NF-QA-005", "$.id", format!("qa set id 非法：{id:?}（应为 qaset_<16 位小写字母数字>）"))); }
    if let Some(d) = want {
        if !is_hex64(d) { return Err(err_at("NF-QA-014", "$.digest", "digest 必须是 64hex 历史快照摘要")); }
        let p = history_path(root, id, d);
        let Some(set) = read_json(&p) else { return Err(err("NF-QA-014", format!("qa set 历史快照不存在：{id}@{d}（{HISTORY_DIR}/{id}/{d}.json）"))) };
        let si = validate(SET_SCHEMA, &set);
        if !si.is_empty() { return Err(err("NF-QA-015", format!("qa set 历史快照 {d} 未过 schema：{}（{}）", si[0].message, si[0].path))); }
        if set_digest_of(&set)? != d || set["set_digest"].as_str() != Some(d) { return Err(err("NF-QA-015", format!("qa set 历史快照 {d} 的内容与摘要不符（被改/损坏）"))); }
        return Ok((set, true));
    }
    let p = set_path(root, id);
    let Some(set) = read_json(&p) else { return Err(err("NF-QA-005", format!("qa set 不存在：{id}（{SET_DIR}/{id}.json）"))) };
    let si = validate(SET_SCHEMA, &set);
    if !si.is_empty() { return Err(err("NF-QA-015", format!("qa set {id} 未过 schema：{}（{}）", si[0].message, si[0].path))); }
    if set["id"].as_str() != Some(id) { return Err(err("NF-QA-015", format!("qa set 文件 id 与路径不一致：{id}"))); }
    if set_digest_of(&set)? != set["set_digest"].as_str().unwrap_or("") { return Err(err("NF-QA-015", format!("qa set {id} 的 set_digest 与内容复算不符（被改/损坏）"))); }
    Ok((set, false))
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

fn snapshot_history(root: &Path, set: &Value) -> Result<Value, CoreError> {
    let id = set["id"].as_str().unwrap_or("");
    let digest = set["set_digest"].as_str().unwrap_or("");
    let p = history_path(root, id, digest);
    if !p.is_file() { write_replace(&p, &pretty(set))?; }
    Ok(json!({"digest": digest, "path": format!("{HISTORY_DIR}/{id}/{digest}.json")}))
}

struct LockGuard { p: PathBuf }
impl Drop for LockGuard { fn drop(&mut self) { let _ = fs::remove_file(&self.p); } }

fn acquire_lock(root: &Path, id: &str) -> Result<LockGuard, CoreError> {
    let dir = history_dir(root, id);
    fs::create_dir_all(&dir).map_err(|e| err("NF-QA-009", format!("创建锁目录失败：{e}")))?;
    let p = dir.join(".lock");
    for _ in 0..250 {
        match fs::OpenOptions::new().write(true).create_new(true).open(&p) {
            Ok(mut f) => { let _ = std::io::Write::write_all(&mut f, format!("{}", std::process::id()).as_bytes()); return Ok(LockGuard { p }); }
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => { std::thread::sleep(std::time::Duration::from_millis(10)); }
            Err(e) => return Err(err("NF-QA-009", format!("获取 set 写锁失败：{e}"))),
        }
    }
    Err(err("NF-QA-009", format!("qa set {id} 正被另一个写操作占用（并发写锁）；稍后重试并用 qa show 读当前 set_digest")))
}

fn check_expect(set: &Value, req: &Value, id: &str) -> Result<(), CoreError> {
    if let Some(exp) = opt_str(req, "expect_set_digest")?.filter(|s| !s.is_empty()) {
        if set["set_digest"].as_str() != Some(exp) {
            return Err(err_at("NF-QA-009", "$.expect_set_digest", format!("qa set {id} 已变化：请求 expect_set_digest={exp}，当前 {}", set["set_digest"].as_str().unwrap_or(""))));
        }
    }
    Ok(())
}

fn item_row(item: &Value, idx: usize, state: &str) -> Value {
    let status = item["status"].as_str().unwrap_or("candidate");
    json!({
        "qa_id": item["id"], "ordinal": item["ordinal"], "question": item["question"], "answer": item["answer"],
        "status": status, "effective_status": effective_status(status, state), "state": state,
        "source_refs": item["source_refs"], "edits_count": item["edits"].as_array().map(|a| a.len()).unwrap_or(0),
        "history_count": item["history"].as_array().map(|a| a.len()).unwrap_or(0),
        "path": format!("items[{idx}]"), "item": item
    })
}

fn added_rows(set: &Value) -> Vec<Value> {
    set["items"].as_array().cloned().unwrap_or_default().iter().enumerate()
        .map(|(i, it)| json!({"qa_id": it["id"], "ordinal": it["ordinal"], "path": format!("items[{i}]"), "item": it})).collect()
}

fn find_item_index(set: &Value, item_id: &str) -> Option<usize> {
    set["items"].as_array().and_then(|a| a.iter().position(|it| it["id"].as_str() == Some(item_id)))
}

fn change_entry(old_item: &Value, new_item: &Value, idx: usize) -> Value {
    let id = new_item["id"].as_str().unwrap_or("");
    json!({"qa_id": id, "before": old_item, "after": new_item,
        "before_digest": old_item["item_digest"], "after_digest": new_item["item_digest"],
        "source_refs": new_item["source_refs"], "path": format!("items[{idx}]")})
}

fn reseal_set(set: &mut Value) -> Result<(), CoreError> {
    let d = set_digest_of(set)?;
    set["set_digest"] = json!(d);
    Ok(())
}

// ============================================================ ops: read-only

pub fn qa_rule_list_op(req: &Value) -> OpOutcome {
    let root = opt_root(req);
    let mut rules: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let b = builtin_rule_value();
    rules.push(json!({"id": b["id"], "title": b["title"], "version": b["version"], "rule_digest": b["rule_digest"], "builtin": true,
        "target_form": b["target_form"], "source_kind": b["source_kind"], "one_per_source": b["one_per_source"], "max_items": b["max_items"]}));
    if let Some(root) = &root {
        let dir = root.join(RULE_DIR);
        let mut files: Vec<PathBuf> = Vec::new();
        if let Ok(rd) = fs::read_dir(&dir) { for e in rd.flatten() { let p = e.path(); if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") { files.push(p); } } }
        files.sort();
        for p in files {
            let name = p.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string();
            let id = name.trim_end_matches(".json").to_string();
            if id == BUILTIN_RULE_ID { invalid.push(json!({"id": id, "code": "NF-QA-013", "message": "qa-rules/ 下不应有与内置 rule 同 id 的文件（内置不可覆盖）"})); continue; }
            match rule_copy(Some(root.as_path()), &id) {
                Ok(r) => {
                    let ri = rule_issues(Some(root.as_path()), &r);
                    if ri.is_empty() {
                        rules.push(json!({"id": r["id"], "title": r["title"], "version": r["version"], "rule_digest": r["rule_digest"], "builtin": false,
                            "target_form": r["target_form"], "source_kind": r["source_kind"], "one_per_source": r["one_per_source"], "max_items": r["max_items"],
                            "path": format!("{RULE_DIR}/{id}.json")}));
                    } else {
                        invalid.push(json!({"id": id, "code": ri[0]["code"], "message": ri[0]["message"], "issues": ri}));
                    }
                }
                Err(e) => invalid.push(json!({"id": id, "code": e.code, "message": e.message})),
            }
        }
    }
    Ok((0, json!({"schema": "nf-qa-rule-list/1", "rules": rules, "count": rules.len(), "invalid": invalid})))
}

pub fn qa_rule_show_op(req: &Value) -> OpOutcome {
    let root = opt_root(req);
    let id = req_str(req, "id")?;
    let rule = rule_copy(root.as_deref(), id)?;
    let ri = rule_issues(root.as_deref(), &rule);
    Ok((0, json!({"schema": "nf-qa-rule-show/1", "found": true, "id": rule["id"], "builtin": id == BUILTIN_RULE_ID,
        "source": if id == BUILTIN_RULE_ID { "builtin".to_string() } else { format!("{RULE_DIR}/{id}.json") },
        "rule": rule, "rule_digest": rule["rule_digest"], "valid": ri.is_empty(), "issues": ri})))
}

pub fn qa_rule_validate_op(req: &Value) -> OpOutcome {
    let root = opt_root(req);
    let rule = req.get("rule").cloned().ok_or_else(|| err_at("NF-QA-001", "$.rule", "缺 rule（nf-qa-rule/1 对象）"))?;
    let issues = rule_issues(root.as_deref(), &rule);
    let valid = issues.is_empty();
    let digest = if valid { rule_digest_of(&rule).ok() } else { None };
    Ok((0, json!({"schema": "nf-qa-rule-validate/1", "valid": valid, "issues": issues, "error_count": issues.len(),
        "rule_id": rule.get("id").cloned().unwrap_or(Value::Null), "rule_digest": digest})))
}

pub fn qa_validate_op(req: &Value) -> OpOutcome {
    let root = opt_root(req);
    let set = req.get("set").cloned().ok_or_else(|| err_at("NF-QA-001", "$.set", "缺 set（nf-qa-set/1 对象）"))?;
    let issues = set_issues(root.as_deref(), &set, true);
    let valid = issues.is_empty();
    let items = set["items"].as_array().cloned().unwrap_or_default();
    Ok((0, json!({"schema": "nf-qa-set-validate/1", "valid": valid, "issues": issues, "error_count": issues.len(),
        "set_id": set.get("id").cloned().unwrap_or(Value::Null), "set_digest": set.get("set_digest").cloned().unwrap_or(Value::Null),
        "item_count": items.len(), "status_counts": status_counts(&items)})))
}

fn show_output(root: &Path, id: &str, set: Value, historical: bool, issues: Vec<Value>, ev: Option<SetEval>) -> Value {
    let (state, all_issues, diff, rule_changed) = if !issues.is_empty() {
        ("invalid".to_string(), issues, None, false)
    } else if let Some(ev) = ev {
        (ev.state, ev.issues, ev.diff, ev.rule_changed)
    } else {
        ("fresh".to_string(), Vec::new(), None, false)
    };
    let items_all = set["items"].as_array().cloned().unwrap_or_default();
    let changed_ids: BTreeSet<String> = diff.as_ref().map(|d| d["changed"].as_array().map(|a| a.iter().filter_map(|x| x["qa_id"].as_str().map(str::to_string)).collect()).unwrap_or_default()).unwrap_or_default();
    let removed_ids: BTreeSet<String> = diff.as_ref().map(|d| d["removed"].as_array().map(|a| a.iter().filter_map(|x| x["qa_id"].as_str().map(str::to_string)).collect()).unwrap_or_default()).unwrap_or_default();
    let mut items_out: Vec<Value> = Vec::new();
    let mut counts = [0i64; 4];
    for (i, it) in items_all.iter().enumerate() {
        let qid = it["id"].as_str().unwrap_or("").to_string();
        let istate = if state == "invalid" { "invalid" } else if removed_ids.contains(&qid) { "removed" } else if it["status"].as_str() == Some("deleted") { "deleted" } else if state == "outdated" && changed_ids.contains(&qid) { "outdated" } else { "fresh" };
        let mut row = item_row(it, i, istate);
        row["state"] = json!(istate);
        let eff = effective_status(it["status"].as_str().unwrap_or("candidate"), istate);
        row["effective_status"] = json!(eff);
        match eff {
            "candidate" => counts[0] += 1,
            "needs_review" => counts[1] += 1,
            "confirmed" => counts[2] += 1,
            "deleted" => counts[3] += 1,
            _ => {}
        }
        items_out.push(row);
    }
    let history = export_history(root, id);
    let pending_summary = diff.as_ref().map(|d| d["summary"].clone()).unwrap_or(Value::Null);
    let ready = set["ready"].as_bool().unwrap_or(false);
    json!({
        "schema": "nf-qa-show/1", "found": true, "id": id, "historical": historical,
        "state": state, "ready": ready, "set": set, "items": items_out, "item_count": items_out.len(),
        "effective_status_counts": {"candidate": counts[0], "needs_review": counts[1], "confirmed": counts[2], "deleted": counts[3]},
        "rule_id": set["rule_id"], "rule_version": set["rule_version"], "rule_digest": set["rule_digest"],
        "rule_changed": rule_changed, "set_digest": set["set_digest"],
        "source_graph": set["source_graph"], "source_version_digest": set["source_version_digest"],
        "pending_summary": pending_summary, "pending": diff, "issues": all_issues, "history": history,
    })
}

pub fn qa_show_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let id = req_str(req, "id")?;
    let want = opt_str(req, "digest")?.filter(|s| !s.is_empty());
    let (set, historical) = load_set(&root, id, want)?;
    let issues = set_issues(Some(root.as_path()), &set, false);
    if !issues.is_empty() {
        return Ok((0, show_output(&root, id, set, historical, issues, None)));
    }
    let ev = evaluate_set(&root, &set);
    Ok((0, show_output(&root, id, set, historical, Vec::new(), Some(ev))))
}

pub fn qa_list_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let mut sets: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let dir = root.join(SET_DIR);
    let mut files: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) { for e in rd.flatten() { let p = e.path(); if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") { files.push(p); } } }
    files.sort();
    for p in files {
        let name = p.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string();
        let id = name.trim_end_matches(".json").to_string();
        match load_set(&root, &id, None) {
            Ok((set, _)) => {
                let issues = set_issues(Some(root.as_path()), &set, false);
                if !issues.is_empty() { invalid.push(json!({"id": id, "code": issues[0]["code"], "message": issues[0]["message"], "issues": issues})); continue; }
                let ev = evaluate_set(&root, &set);
                let summary = ev.diff.as_ref().map(|d| d["summary"].clone()).unwrap_or_else(|| json!({"changed":0,"added":0,"removed":0,"unchanged":0}));
                let items = set["items"].as_array().cloned().unwrap_or_default();
                sets.push(json!({"id": set["id"], "title": set["title"], "rule_id": set["rule_id"], "rule_changed": ev.rule_changed,
                    "state": ev.state, "ready": set["ready"], "item_count": items.len(), "status_counts": status_counts(&items),
                    "set_digest": set["set_digest"], "updated_at": set["updated_at"], "source_graph": set["source_graph"],
                    "pending": {"changed": summary["changed"], "added": summary["added"], "removed": summary["removed"], "unchanged": summary["unchanged"]}}));
            }
            Err(e) => invalid.push(json!({"id": id, "code": e.code, "message": e.message})),
        }
    }
    let count = sets.len();
    Ok((0, json!({"schema": "nf-qa-list/1", "root": root.display().to_string(), "sets": sets, "count": count, "invalid": invalid})))
}

pub fn qa_history_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let id = req_str(req, "id")?;
    let _ = load_set(&root, id, None)?;
    let history = export_history(&root, id);
    Ok((0, json!({"schema": "nf-qa-history/1", "id": id, "history": history, "count": history.len()})))
}

// ============================================================ ops: source map (bidirectional)

pub fn qa_source_map_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let id = req_str(req, "id")?;
    let want = opt_str(req, "digest")?.filter(|s| !s.is_empty());
    let (set, _historical) = load_set(&root, id, want)?;
    let mut ref_cache: BTreeMap<String, Result<Value, String>> = BTreeMap::new();
    let issues = set_issues_cached(Some(root.as_path()), &set, false, &mut ref_cache);
    let ev = if issues.is_empty() { Some(evaluate_set(&root, &set)) } else { None };
    let state = match &ev { Some(e) => e.state.clone(), None => "invalid".to_string() };
    let changed_ids: BTreeSet<String> = ev.as_ref().and_then(|e| e.diff.as_ref()).map(|d| d["changed"].as_array().map(|a| a.iter().filter_map(|x| x["qa_id"].as_str().map(str::to_string)).collect()).unwrap_or_default()).unwrap_or_default();
    let empty_items: Vec<Value> = Vec::new();
    let items_all: &Vec<Value> = set["items"].as_array().unwrap_or(&empty_items);
    let set_id = set["id"].as_str().unwrap_or("").to_string();
    let mut istates: Vec<String> = Vec::new();
    for it in items_all.iter() {
        let qid = it["id"].as_str().unwrap_or("");
        let ist = if !issues.is_empty() { "invalid".to_string() } else if state == "outdated" && changed_ids.contains(qid) { "outdated".to_string() } else if it["status"].as_str() == Some("deleted") { "deleted".to_string() } else { "fresh".to_string() };
        istates.push(ist);
    }
    let map_item = |idx: usize, it: &Value| -> Value {
        let qid = it["id"].as_str().unwrap_or("");
        let status = it["status"].as_str().unwrap_or("candidate");
        let eff = effective_status(status, &istates[idx]);
        json!({"qa_id": qid, "ordinal": it["ordinal"], "question": it["question"], "status": status, "effective_status": eff,
               "path": format!("{SET_DIR}/{set_id}.json#items[{idx}]"), "item_path": format!("items[{idx}]")})
    };
    let mut by_sid: BTreeMap<String, Vec<(usize, usize)>> = BTreeMap::new();
    for (i, it) in items_all.iter().enumerate() {
        if let Some(refs) = it["source_refs"].as_array() {
            for (ri, r) in refs.iter().enumerate() {
                let sid = r["source_id"].as_str().unwrap_or("").to_string();
                if sid.is_empty() { continue; }
                by_sid.entry(sid).or_default().push((i, ri));
            }
        }
    }
    let graph_value = crate::projection_graph::load_graph_for_projection(&root, set["source_graph"]["id"].as_str().unwrap_or("")).ok();
    let graph_sources: Vec<Value> = graph_value.as_ref().and_then(|g| g["sources"].as_array().cloned()).unwrap_or_default();
    let mut map_issues: Vec<Value> = issues.clone();
    if graph_value.is_none() {
        map_issues.push(issue("NF-QA-003", "$.source_graph", "来源图不可用：qa-source-map 不能解析来源；引用归入 missing"));
    }
    let mut by_source: Vec<Value> = Vec::new();
    let mut missing: Vec<Value> = Vec::new();
    let mut emitted: BTreeSet<String> = BTreeSet::new();
    let mut link_count: usize = 0;
    for gs in &graph_sources {
        let sid = gs["id"].as_str().unwrap_or("").to_string();
        emitted.insert(sid.clone());
        let kind = gs["kind"].as_str().unwrap_or("").to_string();
        let gref = gs["ref"].as_str().unwrap_or("").to_string();
        let gver = gs["version"].as_i64().unwrap_or(1);
        let gdig = gs["source_digest"].as_str().unwrap_or("").to_string();
        let entries: Vec<(usize, usize)> = by_sid.get(&sid).cloned().unwrap_or_default();
        let map_items: Vec<Value> = entries.iter().map(|(i, _ri)| map_item(*i, &items_all[*i])).collect();
        link_count += map_items.len();
        let mut recorded_digest = gdig.clone();
        let mut recorded_version = gver;
        let mut path = format!("point-units/{gref}/v{gver}.json");
        let mut locator = "statement".to_string();
        let mut title = gs["title"].as_str().unwrap_or("").to_string();
        let mut rstate = "zero".to_string();
        let mut row_issues: Vec<Value> = Vec::new();
        let mut cur_digest: Option<String> = None;
        let mut cur_version: Option<i64> = None;
        if kind != "point_unit" {
            rstate = "excluded_kind".to_string();
        } else if let Some((fi, fri)) = entries.first() {
            // 有引用：source_ref_check 的轻量结果已含 current_digest/current_version/title，不再单独读 head。
            let first_ref = &items_all[*fi]["source_refs"][*fri];
            recorded_digest = first_ref["digest"].as_str().unwrap_or(&gdig).to_string();
            recorded_version = first_ref["version"].as_i64().unwrap_or(gver);
            path = first_ref["path"].as_str().unwrap_or(&path).to_string();
            locator = first_ref["locator"].as_str().unwrap_or("statement").to_string();
            if let Some(t) = first_ref["title"].as_str() { if !t.is_empty() { title = t.to_string(); } }
            let ck = source_ref_check(&root, Some(&graph_sources), first_ref, &mut ref_cache);
            for (code, msg) in &ck.issues { row_issues.push(issue(code, &format!("$.by_source[{sid}].items[0]"), msg)); }
            rstate = ck.state.clone();
            if title.is_empty() { if let Some(t) = ck.title.clone() { title = t; } }
            cur_digest = ck.current_digest.clone();
            cur_version = ck.current_version;
        } else if let Ok(head) = crate::point_unit::point_head_raw(&root, &gref) {
            cur_digest = head["point_digest"].as_str().map(str::to_string);
            cur_version = head["version"].as_i64();
            if title.is_empty() { title = head["title"].as_str().unwrap_or("").to_string(); }
        }
        let mut row = json!({
            "source_id": sid, "kind": kind, "ref": gref, "title": title,
            "recorded_digest": recorded_digest, "current_digest": cur_digest,
            "recorded_version": recorded_version, "current_version": cur_version,
            "path": path, "locator": locator, "state": rstate,
            "count": map_items.len(), "items": map_items,
        });
        if !row_issues.is_empty() { row["issues"] = json!(row_issues); }
        by_source.push(row);
    }
    for (sid, entries) in &by_sid {
        if emitted.contains(sid) { continue; }
        let map_items: Vec<Value> = entries.iter().map(|(i, _ri)| map_item(*i, &items_all[*i])).collect();
        let first_ref = &items_all[entries[0].0]["source_refs"][entries[0].1];
        link_count += map_items.len();
        missing.push(json!({
            "source_id": sid, "kind": first_ref["kind"], "ref": first_ref["ref"], "recorded_digest": first_ref["digest"],
            "items": map_items, "reason": "source_not_in_graph",
            "message": format!("source_id {sid} 不在 V6-30 来源图 sources 中（来源缺失/已删/坏引用）：不能跳回原块，需 reproject 或修复来源")
        }));
    }
    let mut map = json!({
        "schema": MAP_VALUE, "qa_set_id": set["id"], "qa_set_digest": set["set_digest"],
        "source_graph": set["source_graph"], "state": state,
        "by_source": by_source, "missing": missing, "issues": map_issues,
        "item_count": items_all.len(), "source_count": by_source.len(), "link_count": link_count,
    });
    let d = sha_of(&map)?;
    map["map_digest"] = json!(d);
    let si = validate(MAP_SCHEMA, &map);
    if !si.is_empty() { return Err(err("NF-QA-016", format!("qa-source-map 自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, map))
}

// ============================================================ ops: write

pub fn qa_rule_save_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let rule = req.get("rule").cloned().ok_or_else(|| err_at("NF-QA-001", "$.rule", "缺 rule（nf-qa-rule/1 对象）"))?;
    if !rule.is_object() { return Err(err_at("NF-QA-001", "$.rule", "rule 必须是 object")); }
    let issues = rule_issues(Some(root.as_path()), &rule);
    if !issues.is_empty() { return Err(err_at("NF-QA-002", issues[0]["path"].as_str().unwrap_or("$.rule"), format!("rule 校验失败：{}（共 {} 处）", issues[0]["message"].as_str().unwrap_or(""), issues.len()))); }
    let id = rule["id"].as_str().unwrap_or("").to_string();
    if id == BUILTIN_RULE_ID { return Err(err_at("NF-QA-013", "$.rule.id", "内置 rule qa_one_per_point 不可覆盖/保存；换一个自定义 id")); }
    let digest = rule_digest_of(&rule)?;
    let p = root.join(RULE_DIR).join(format!("{id}.json"));
    let at = at_of(req);
    if p.is_file() {
        if let Some(existing) = read_json(&p) {
            if existing["rule_digest"].as_str() == Some(digest.as_str()) {
                return Ok((0, json!({"schema": OP_VALUE, "action": "rule-save", "ok": true, "already": true,
                    "set_id": Value::Null, "set_digest": Value::Null, "previous_set_digest": Value::Null,
                    "changed": [], "added": [], "removed": [], "untouched": 0, "unchanged_count": 0, "set": Value::Null,
                    "path": format!("{RULE_DIR}/{id}.json"), "rule_id": id, "rule_digest": digest, "rule": rule, "at": at, "by": by_of(req), "message": "同一 rule 已存在且 rule_digest 相同（幂等）"})));
            }
        }
        return Err(err("NF-QA-009", format!("rule id 已存在且内容不同：{id}（换 id 或 version 另存，已有 rule 不原地改）")));
    }
    write_replace(&p, &pretty(&rule))?;
    let out = json!({"schema": OP_VALUE, "action": "rule-save", "ok": true, "already": false,
        "set_id": Value::Null, "set_digest": Value::Null, "previous_set_digest": Value::Null,
        "changed": [], "added": [], "removed": [], "untouched": 0, "unchanged_count": 0, "set": Value::Null,
        "path": format!("{RULE_DIR}/{id}.json"), "rule_id": id, "rule_digest": digest, "rule": rule, "at": at, "by": by_of(req)});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-QA-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}

pub fn qa_generate_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let graph_id = req_str(req, "graph_id")?;
    let rule_id = opt_str(req, "rule_id")?.filter(|s| !s.trim().is_empty()).unwrap_or(BUILTIN_RULE_ID);
    let rule = rule_copy(Some(root.as_path()), rule_id)?;
    let ri = rule_issues(Some(root.as_path()), &rule);
    if !ri.is_empty() { return Err(err_at("NF-QA-004", ri[0]["path"].as_str().unwrap_or("$.rule"), format!("rule {rule_id} 不可用于问答候选生成：{}", ri[0]["message"].as_str().unwrap_or("")))); }
    let at = at_of(req);
    let by = by_of(req);
    let set = build_set(&root, graph_id, &rule, None, None, &at, &at, &by, true)?;
    let id = set["id"].as_str().unwrap_or("").to_string();
    let p = set_path(&root, &id);
    if p.is_file() {
        if let Ok((existing, _)) = load_set(&root, &id, None) {
            if existing["set_digest"] == set["set_digest"] {
                let n = existing["items"].as_array().map(|a| a.len()).unwrap_or(0);
                let out = json!({"schema": OP_VALUE, "action": "generate", "ok": true, "already": true,
                    "set_id": id, "set_digest": existing["set_digest"], "previous_set_digest": Value::Null,
                    "changed": [], "added": [], "removed": [], "untouched": n, "unchanged_count": n, "set": existing,
                    "path": format!("{SET_DIR}/{id}.json"), "at": at, "by": by,
                    "message": "同一 rule + source graph 已存在且 set_digest 相同（幂等）"});
                let si = validate(OPERATION_SCHEMA, &out);
                if !si.is_empty() { return Err(err("NF-QA-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
                return Ok((0, out));
            }
        }
        return Err(err("NF-QA-009", format!("qa set id 已存在且内容不同：{id}（同一 source graph/rule 但已有确认/编辑/删除等改动）；用 qa show/qa reproject 处理已有 set，或换 source graph")));
    }
    write_replace(&p, &pretty(&set))?;
    let out = json!({"schema": OP_VALUE, "action": "generate", "ok": true, "already": false,
        "set_id": id, "set_digest": set["set_digest"], "previous_set_digest": Value::Null,
        "changed": [], "added": added_rows(&set), "removed": [], "untouched": 0, "unchanged_count": 0,
        "set": set, "path": format!("{SET_DIR}/{id}.json"), "at": at, "by": by, "rule_changed": false});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-QA-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}

pub fn qa_confirm_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let id = req_str(req, "id")?;
    let item_id = req_str(req, "item_id")?;
    let note = opt_str(req, "note")?.unwrap_or("").to_string();
    let at = at_of(req);
    let by = by_of(req);
    let _lock = acquire_lock(&root, id)?;
    let (set, _) = load_set(&root, id, None)?;
    check_expect(&set, req, id)?;
    let Some(idx) = find_item_index(&set, item_id) else { return Err(err_at("NF-QA-012", "$.item_id", format!("qa item 不存在：{item_id}（set {id} 的 items[].id 见 qa show）"))); };
    let old_item = set["items"][idx].clone();
    let old_status = old_item["status"].as_str().unwrap_or("candidate").to_string();
    let total = set["items"].as_array().map(|a| a.len()).unwrap_or(0);
    if old_status == "deleted" { return Err(err_at("NF-QA-018", "$.item_id", format!("item {item_id} 是已删除 tombstone（status=deleted）：不能确认，也不能复活"))); }
    if old_status == "confirmed" {
        let out = json!({"schema": OP_VALUE, "action": "confirm", "ok": true, "already": true, "set_id": id, "set_digest": set["set_digest"], "previous_set_digest": set["set_digest"],
            "changed": [], "added": [], "removed": [], "untouched": total, "unchanged_count": total, "set": set, "item": old_item, "item_id": item_id,
            "path": format!("{SET_DIR}/{id}.json"), "at": at, "by": by, "message": "item 已是 confirmed（幂等，不写盘）"});
        let si = validate(OPERATION_SCHEMA, &out);
        if !si.is_empty() { return Err(err("NF-QA-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
        return Ok((0, out));
    }
    let issues = set_issues(Some(root.as_path()), &set, false);
    if !issues.is_empty() {
        let first = &issues[0];
        return Err(err_at("NF-QA-018", first["path"].as_str().unwrap_or("$"), format!("qa set 当前校验未通过，不能 confirm：{}（共 {} 处；先 qa-validate/qa-reproject 修复）", first["message"].as_str().unwrap_or(""), issues.len())));
    }
    let refs = old_item["source_refs"].as_array().cloned().unwrap_or_default();
    if refs.is_empty() { return Err(err_at("NF-QA-018", &format!("$.items[{idx}].source_refs"), format!("item {item_id} 无来源块（source_refs 为空）：无来源的 A 不能 confirmed"))); }
    let graph = graph_load(&root, set["source_graph"]["id"].as_str().unwrap_or("")).map_err(|e| err_at("NF-QA-018", "$.source_graph", format!("确认前来源图不可用：{}", e.message)))?;
    let graph_sources = graph["sources"].as_array().cloned().unwrap_or_default();
    let mut cache: BTreeMap<String, Result<Value, String>> = BTreeMap::new();
    for (j, r) in refs.iter().enumerate() {
        let ck = source_ref_check(&root, Some(&graph_sources), r, &mut cache);
        if !ck.issues.is_empty() {
            let msg = ck.issues.iter().map(|(_, m)| m.clone()).collect::<Vec<_>>().join("；");
            return Err(err_at("NF-QA-018", &format!("$.items[{idx}].source_refs[{j}]"), format!("item {item_id} 的来源无效，不能 confirmed：{msg}")));
        }
        if ck.state == "outdated" {
            return Err(err_at("NF-QA-018", &format!("$.items[{idx}].source_refs[{j}]"), format!("item {item_id} 的来源已改版（outdated）：旧答不得 confirmed；先 qa-reproject 再重新审阅确认")));
        }
    }
    let mut new_item = old_item.clone();
    let hist = new_item["history"].as_array().cloned().unwrap_or_default();
    let mut hist2 = hist;
    hist2.push(json!({"action": "confirm", "at": at, "by": by, "from_status": old_status, "to_status": "confirmed", "note": note}));
    new_item["status"] = json!("confirmed");
    new_item["history"] = json!(hist2);
    let nd = item_digest_of(&new_item)?;
    new_item["item_digest"] = json!(nd);
    let mut new_set = set.clone();
    new_set["items"][idx] = new_item.clone();
    new_set["updated_at"] = json!(at);
    new_set["by"] = json!(by);
    reseal_set(&mut new_set)?;
    let si = validate(SET_SCHEMA, &new_set);
    if !si.is_empty() { return Err(err("NF-QA-016", format!("confirm 后 set 自检失败：{}（{}）", si[0].message, si[0].path))); }
    let di = set_issues(Some(root.as_path()), &new_set, false);
    if !di.is_empty() { return Err(err_at("NF-QA-011", di[0]["path"].as_str().unwrap_or("$"), format!("confirm 后校验失败（零写入）：{}", di[0]["message"].as_str().unwrap_or("")))); }
    let snap = snapshot_history(&root, &set)?;
    write_replace(&set_path(&root, id), &pretty(&new_set))?;
    let out = json!({"schema": OP_VALUE, "action": "confirm", "ok": true, "already": false, "set_id": id, "set_digest": new_set["set_digest"], "previous_set_digest": set["set_digest"],
        "changed": [change_entry(&old_item, &new_item, idx)], "added": [], "removed": [], "untouched": total - 1, "unchanged_count": total - 1,
        "set": new_set, "item": new_item, "item_id": item_id, "history": snap, "path": format!("{SET_DIR}/{id}.json"), "at": at, "by": by});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-QA-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}

pub fn qa_edit_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let id = req_str(req, "id")?;
    let item_id = req_str(req, "item_id")?;
    let note = opt_str(req, "note")?.unwrap_or("").to_string();
    let at = at_of(req);
    let by = by_of(req);
    let _lock = acquire_lock(&root, id)?;
    let (set, _) = load_set(&root, id, None)?;
    check_expect(&set, req, id)?;
    let Some(idx) = find_item_index(&set, item_id) else { return Err(err_at("NF-QA-012", "$.item_id", format!("qa item 不存在：{item_id}（set {id} 的 items[].id 见 qa show）"))); };
    let old_item = set["items"][idx].clone();
    let old_status = old_item["status"].as_str().unwrap_or("candidate").to_string();
    let total = set["items"].as_array().map(|a| a.len()).unwrap_or(0);
    if old_status == "deleted" { return Err(err_at("NF-QA-018", "$.item_id", format!("item {item_id} 是已删除 tombstone：不能编辑（旧文本可在历史快照里追，不静默复活）"))); }
    let cur_q = old_item["question"].as_str().unwrap_or("").to_string();
    let cur_a = old_item["answer"].as_str().unwrap_or("").to_string();
    let mut new_q = cur_q.clone();
    let mut new_a = cur_a.clone();
    let mut provided = false;
    match req.get("question") {
        None | Some(Value::Null) => {}
        Some(Value::String(s)) => {
            provided = true;
            if s.trim().is_empty() { return Err(err_at("NF-QA-010", "$.question", "question 不能为空/纯空白")); }
            if s.chars().count() > MAX_QUESTION { return Err(err_at("NF-QA-010", "$.question", format!("question 超过 {MAX_QUESTION} 字符"))); }
            new_q = s.clone();
        }
        Some(_) => return Err(err_at("NF-QA-010", "$.question", "question 必须是 string")),
    }
    match req.get("answer") {
        None | Some(Value::Null) => {}
        Some(Value::String(s)) => {
            provided = true;
            if s.trim().is_empty() { return Err(err_at("NF-QA-010", "$.answer", "answer 不能为空/纯空白（改写答案也不能无内容）")); }
            if s.chars().count() > MAX_ANSWER { return Err(err_at("NF-QA-010", "$.answer", format!("answer 超过 {MAX_ANSWER} 字符"))); }
            new_a = s.clone();
        }
        Some(_) => return Err(err_at("NF-QA-010", "$.answer", "answer 必须是 string")),
    }
    if !provided { return Err(err_at("NF-QA-010", "$.question", "qa-edit 至少给 question 或 answer 之一（非空 string）")); }
    if new_q == cur_q && new_a == cur_a {
        let out = json!({"schema": OP_VALUE, "action": "edit", "ok": true, "already": true, "set_id": id, "set_digest": set["set_digest"], "previous_set_digest": set["set_digest"],
            "changed": [], "added": [], "removed": [], "untouched": total, "unchanged_count": total, "set": set, "item": old_item, "item_id": item_id,
            "path": format!("{SET_DIR}/{id}.json"), "at": at, "by": by, "message": "item 的 question/answer 已是目标文本（幂等，不写盘）"});
        let si = validate(OPERATION_SCHEMA, &out);
        if !si.is_empty() { return Err(err("NF-QA-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
        return Ok((0, out));
    }
    let mut new_item = old_item.clone();
    let edits = new_item["edits"].as_array().cloned().unwrap_or_default();
    let mut edits2 = edits;
    edits2.push(json!({"at": at, "by": by, "before_question": cur_q, "before_answer": cur_a, "after_question": new_q, "after_answer": new_a}));
    let hist = new_item["history"].as_array().cloned().unwrap_or_default();
    let mut hist2 = hist;
    hist2.push(json!({"action": "edit", "at": at, "by": by, "from_status": old_status, "to_status": "needs_review", "note": note}));
    new_item["question"] = json!(new_q);
    new_item["answer"] = json!(new_a);
    new_item["status"] = json!("needs_review");
    new_item["edits"] = json!(edits2);
    new_item["history"] = json!(hist2);
    let nd = item_digest_of(&new_item)?;
    new_item["item_digest"] = json!(nd);
    let mut new_set = set.clone();
    new_set["items"][idx] = new_item.clone();
    new_set["updated_at"] = json!(at);
    new_set["by"] = json!(by);
    reseal_set(&mut new_set)?;
    let si = validate(SET_SCHEMA, &new_set);
    if !si.is_empty() { return Err(err("NF-QA-016", format!("edit 后 set 自检失败：{}（{}）", si[0].message, si[0].path))); }
    let di = set_issues(Some(root.as_path()), &new_set, false);
    if !di.is_empty() { return Err(err_at("NF-QA-011", di[0]["path"].as_str().unwrap_or("$"), format!("edit 后校验失败（零写入）：{}", di[0]["message"].as_str().unwrap_or("")))); }
    let snap = snapshot_history(&root, &set)?;
    write_replace(&set_path(&root, id), &pretty(&new_set))?;
    let out = json!({"schema": OP_VALUE, "action": "edit", "ok": true, "already": false, "set_id": id, "set_digest": new_set["set_digest"], "previous_set_digest": set["set_digest"],
        "changed": [change_entry(&old_item, &new_item, idx)], "added": [], "removed": [], "untouched": total - 1, "unchanged_count": total - 1,
        "set": new_set, "item": new_item, "item_id": item_id, "history": snap, "path": format!("{SET_DIR}/{id}.json"), "at": at, "by": by});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-QA-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}

pub fn qa_delete_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let id = req_str(req, "id")?;
    let item_id = req_str(req, "item_id")?;
    let note = opt_str(req, "note")?.unwrap_or("").to_string();
    let at = at_of(req);
    let by = by_of(req);
    let _lock = acquire_lock(&root, id)?;
    let (set, _) = load_set(&root, id, None)?;
    check_expect(&set, req, id)?;
    let Some(idx) = find_item_index(&set, item_id) else { return Err(err_at("NF-QA-012", "$.item_id", format!("qa item 不存在：{item_id}（set {id} 的 items[].id 见 qa show）"))); };
    let old_item = set["items"][idx].clone();
    let old_status = old_item["status"].as_str().unwrap_or("candidate").to_string();
    let total = set["items"].as_array().map(|a| a.len()).unwrap_or(0);
    if old_status == "deleted" {
        let out = json!({"schema": OP_VALUE, "action": "delete", "ok": true, "already": true, "set_id": id, "set_digest": set["set_digest"], "previous_set_digest": set["set_digest"],
            "changed": [], "added": [], "removed": [], "untouched": total, "unchanged_count": total, "set": set, "item": old_item, "item_id": item_id,
            "path": format!("{SET_DIR}/{id}.json"), "at": at, "by": by, "message": "item 已是 deleted tombstone（幂等，不写盘）"});
        let si = validate(OPERATION_SCHEMA, &out);
        if !si.is_empty() { return Err(err("NF-QA-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
        return Ok((0, out));
    }
    let mut new_item = old_item.clone();
    let hist = new_item["history"].as_array().cloned().unwrap_or_default();
    let mut hist2 = hist;
    hist2.push(json!({"action": "delete", "at": at, "by": by, "from_status": old_status, "to_status": "deleted", "note": note}));
    new_item["status"] = json!("deleted");
    new_item["history"] = json!(hist2);
    let nd = item_digest_of(&new_item)?;
    new_item["item_digest"] = json!(nd);
    let mut new_set = set.clone();
    new_set["items"][idx] = new_item.clone();
    new_set["updated_at"] = json!(at);
    new_set["by"] = json!(by);
    reseal_set(&mut new_set)?;
    let si = validate(SET_SCHEMA, &new_set);
    if !si.is_empty() { return Err(err("NF-QA-016", format!("delete 后 set 自检失败：{}（{}）", si[0].message, si[0].path))); }
    let di = set_issues(Some(root.as_path()), &new_set, false);
    if !di.is_empty() { return Err(err_at("NF-QA-011", di[0]["path"].as_str().unwrap_or("$"), format!("delete 后校验失败（零写入）：{}", di[0]["message"].as_str().unwrap_or("")))); }
    let snap = snapshot_history(&root, &set)?;
    write_replace(&set_path(&root, id), &pretty(&new_set))?;
    let out = json!({"schema": OP_VALUE, "action": "delete", "ok": true, "already": false, "set_id": id, "set_digest": new_set["set_digest"], "previous_set_digest": set["set_digest"],
        "changed": [change_entry(&old_item, &new_item, idx)], "added": [], "removed": [], "untouched": total - 1, "unchanged_count": total - 1,
        "set": new_set, "item": new_item, "item_id": item_id, "history": snap, "path": format!("{SET_DIR}/{id}.json"), "at": at, "by": by});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-QA-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}

pub fn qa_reproject_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let id = req_str(req, "id")?;
    let _lock = acquire_lock(&root, id)?;
    let (set, _) = load_set(&root, id, None)?;
    check_expect(&set, req, id)?;
    let prev = set["set_digest"].as_str().unwrap_or("").to_string();
    let rule_id = opt_str(req, "rule_id")?.filter(|s| !s.trim().is_empty()).map(|s| s.to_string()).unwrap_or_else(|| set["rule_id"].as_str().unwrap_or("").to_string());
    let rule = rule_copy(Some(root.as_path()), &rule_id).map_err(|e| err_at("NF-QA-011", "$.rule_id", format!("reproject 失败（rule {rule_id} 不可用）：{}；旧 set 未改，零写入", e.message)))?;
    let ri = rule_issues(Some(root.as_path()), &rule);
    if !ri.is_empty() { return Err(err_at("NF-QA-011", "$.rule_id", format!("reproject 失败（rule {rule_id} 校验不过）：{}；旧 set 未改，零写入", ri[0]["message"].as_str().unwrap_or("")))); }
    let at = at_of(req);
    let by = by_of(req);
    let expected = build_set(&root, set["source_graph"]["id"].as_str().unwrap_or(""), &rule, Some(&set), Some(id), set["created_at"].as_str().unwrap_or(&at), &at, &by, true)
        .map_err(|e| err_at("NF-QA-011", e.path.as_deref().unwrap_or("$"), format!("reproject 失败：坏 source/不可重算（零写入，旧 set 未改）：{}", e.message)))?;
    let diff = qa_diff_compute(&set, &expected)?;
    let rule_changed = rule["rule_digest"].as_str() != set["rule_digest"].as_str();
    let total = set["items"].as_array().map(|a| a.len()).unwrap_or(0);
    let no_changes = diff["summary"]["changed"].as_i64().unwrap_or(0) + diff["summary"]["added"].as_i64().unwrap_or(0) + diff["summary"]["removed"].as_i64().unwrap_or(0) == 0;
    if no_changes && !rule_changed && expected["set_digest"] == set["set_digest"] {
        let out = json!({"schema": OP_VALUE, "action": "reproject", "ok": true, "already": true,
            "set_id": id, "set_digest": prev, "previous_set_digest": prev,
            "changed": [], "added": [], "removed": [], "untouched": total, "unchanged_count": total, "set": set,
            "path": format!("{SET_DIR}/{id}.json"), "at": at, "by": by, "rule_changed": false, "diff": diff,
            "message": "无 changed/added/removed：fresh item 字节不变，未写盘"});
        let si = validate(OPERATION_SCHEMA, &out);
        if !si.is_empty() { return Err(err("NF-QA-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
        return Ok((0, out));
    }
    let si = validate(SET_SCHEMA, &expected);
    if !si.is_empty() { return Err(err("NF-QA-016", format!("reproject 后 set 自检失败：{}（{}）", si[0].message, si[0].path))); }
    let di = set_issues(Some(root.as_path()), &expected, false);
    if !di.is_empty() { return Err(err_at("NF-QA-011", di[0]["path"].as_str().unwrap_or("$"), format!("reproject 后校验失败（零写入）：{}", di[0]["message"].as_str().unwrap_or("")))); }
    let snap = snapshot_history(&root, &set)?;
    write_replace(&set_path(&root, id), &pretty(&expected))?;
    let out = json!({"schema": OP_VALUE, "action": "reproject", "ok": true, "already": false,
        "set_id": id, "set_digest": expected["set_digest"], "previous_set_digest": prev,
        "changed": diff["changed"].clone(), "added": diff["added"].clone(), "removed": diff["removed"].clone(),
        "untouched": diff["unchanged_count"], "unchanged_count": diff["unchanged_count"], "set": expected,
        "history": snap, "path": format!("{SET_DIR}/{id}.json"), "at": at, "by": by,
        "rule_changed": rule_changed, "diff": diff});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-QA-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}


