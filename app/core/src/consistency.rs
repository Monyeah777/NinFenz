//! V6-33 形态间一致性检查（nf-consistency-policy/1 · nf-consistency-report/1）。
//!
//! - 只读 op：consistency-policy-list / consistency-policy-show / consistency-policy-validate /
//!   consistency-check / consistency-report-list / consistency-report-show / consistency-report-verify。
//! - 写 op（fs_write + edit capability + consent=confirm，零副作用除非显式确认）：consistency-policy-save /
//!   consistency-report-save。
//! - policy：显式声明跨形态共享单元 units[{id,kind:number|name|conclusion,source_id,forms,field,match?,normalize?}]；
//!   canonical 不落第二份：check 时从 V6-30 来源图 sources 指向的 V6-26 point / V6-23 computed_number / quantity
//!   当前值取 expected。
//! - 观察：longform = V6-30 graph.placements(form=longform,source_id)；cards = V6-31 card-deck 的 point 卡
//!   (source_refs[].source_id)，title/body；qa = V6-32 qa-set 的 items(source_refs/derived_from.source_id)，
//!   question/answer（deleted tombstone 不算 occurrence）。
//! - 比较：number 按数值 token 序列精确比较（32% vs 22% 定位 expected/found）；name 默认 exact substring；
//!   conclusion 默认 exact 全串；normalize=trim 仅裁首尾空白。missing/unknown 绝不混 passed。
//! - 报告 report_digest 可复算：sha256(canonical(report 去掉 report_digest/id/created_at/by))；
//!   id=cr_<digest[..16]>；按内容寻址保存到 consistency-reports/<id>.json，不覆盖旧报告。
//! - 修复只给建议：card-reset/card-reproject/projection-reset/projection-reproject/qa-edit/qa-reproject，
//!   全部 requires_confirm=true，走既有 V6-30/31/32 op；本模块绝不改卡片/问答/长文/源正文。

use crate::canonical::{canonical_bytes, sha256_hex};
use crate::error::{registry as code_registry, CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const ERROR_CODES: [&str; 23] = [
    "NF-CONS-001", "NF-CONS-002", "NF-CONS-003", "NF-CONS-004", "NF-CONS-005", "NF-CONS-006", "NF-CONS-007", "NF-CONS-008",
    "NF-CONS-009", "NF-CONS-010", "NF-CONS-011", "NF-CONS-012", "NF-CONS-020", "NF-CONS-021", "NF-CONS-022", "NF-CONS-030",
    "NF-CONS-031", "NF-CONS-032", "NF-CONS-033", "NF-CONS-034", "NF-CONS-035", "NF-CONS-036", "NF-CONS-037",
];

const POLICY_SCHEMA: &str = "nf-consistency-policy";
const REPORT_SCHEMA: &str = "nf-consistency-report";
const POLICY_DIR: &str = "consistency-policies";
const REPORT_DIR: &str = "consistency-reports";
const MAX_UNITS: usize = 500;
const FORMS: [&str; 3] = ["longform", "cards", "qa"];

// ============================================================ helpers

fn err(code: &str, msg: impl Into<String>) -> CoreError { CoreError::new(code).with_message(msg).at("$") }

fn err_at(code: &str, path: &str, msg: impl Into<String>) -> CoreError { CoreError::new(code).with_message(msg).at(path) }

fn is_hex64(x: &str) -> bool { x.len() == 64 && x.bytes().all(|b| b.is_ascii_digit() || (b >= 97 && b <= 102)) }

fn fix_of(code: &str) -> String { code_registry().get(code).map(|m| m.fix.clone()).unwrap_or_default() }

fn issue(code: &str, path: &str, message: &str) -> Value { json!({"code": code, "path": path, "message": message, "fix": fix_of(code), "unit_id": Value::Null}) }

fn issue_unit(code: &str, path: &str, message: &str, unit_id: &str) -> Value { json!({"code": code, "path": path, "message": message, "fix": fix_of(code), "unit_id": unit_id}) }

fn report_issue(path: &str, message: &str) -> Value { json!({"code": "NF-CONS-007", "path": path, "message": message, "fix": fix_of("NF-CONS-007"), "unit_id": Value::Null}) }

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
    fs::create_dir_all(parent).map_err(|e| err("NF-CONS-009", format!("创建目录失败：{}（{e}）", parent.display())))?;
    let tmp = parent.join(format!(".tmp-{}-{}", std::process::id(), SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0)));
    fs::write(&tmp, text.as_bytes()).map_err(|e| err("NF-CONS-009", format!("写临时文件失败：{e}")))?;
    fs::rename(&tmp, path).map_err(|e| { let _ = fs::remove_file(&tmp); err("NF-CONS-009", format!("落盘失败：{e}")) })
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(PathBuf::from(s.replace('\\', "/"))),
        _ => Err(err_at("NF-CONS-001", "$.root", "缺 root（数据根路径，非空 string）")),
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
        _ => Err(err_at("NF-CONS-001", &format!("$.{key}"), format!("缺 {key}（非空 string）"))),
    }
}

fn opt_str<'a>(req: &'a Value, key: &str) -> Result<Option<&'a str>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.as_str())),
        Some(_) => Err(err_at("NF-CONS-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn opt_bool(req: &Value, key: &str) -> Result<bool, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(false),
        Some(Value::Bool(b)) => Ok(*b),
        Some(_) => Err(err_at("NF-CONS-001", &format!("$.{key}"), format!("{key} 必须是 boolean"))),
    }
}

fn require_confirm(req: &Value) -> Result<(), CoreError> {
    if !opt_bool(req, "confirm")? { return Err(err_at("NF-CONS-009", "$.confirm", "写操作需显式确认（CLI --confirm / MCP params._meta.consent=true + edit grant）；无确认零副作用")); }
    Ok(())
}

fn at_of(req: &Value) -> String { opt_str(req, "at").ok().flatten().filter(|s| !s.is_empty()).map(|s| s.to_string()).unwrap_or_else(now_iso) }

fn by_of(req: &Value) -> String { opt_str(req, "by").ok().flatten().filter(|s| !s.trim().is_empty()).unwrap_or("local").to_string() }

fn valid_policy_id(id: &str) -> bool {
    let mut cs = id.chars();
    matches!(cs.next(), Some(c) if c.is_ascii_lowercase()) && id.len() <= 64 && cs.all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_')
}

fn valid_report_id(id: &str) -> bool {
    if let Some(rest) = id.strip_prefix("cr_") { rest.len() == 16 && rest.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit()) } else { false }
}

fn valid_graph_id(id: &str) -> bool {
    if let Some(rest) = id.strip_prefix("proj_") { !rest.is_empty() && rest.len() <= 32 && rest.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit()) } else { false }
}

fn valid_deck_id(id: &str) -> bool {
    if let Some(rest) = id.strip_prefix("deck_") { rest.len() == 16 && rest.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit()) } else { false }
}

fn valid_qaset_id(id: &str) -> bool {
    if let Some(rest) = id.strip_prefix("qaset_") { rest.len() == 16 && rest.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit()) } else { false }
}

// ============================================================ digests

fn policy_digest_of(policy: &Value) -> Result<String, CoreError> {
    let mut c = policy.clone();
    if let Some(o) = c.as_object_mut() { for k in ["policy_digest", "created_at", "updated_at", "by"] { o.remove(k); } }
    Ok(sha256_hex(&canonical_bytes(&c)?))
}

fn report_digest_of(report: &Value) -> Result<String, CoreError> {
    let mut c = report.clone();
    if let Some(o) = c.as_object_mut() { for k in ["report_digest", "id", "created_at", "by"] { o.remove(k); } }
    Ok(sha256_hex(&canonical_bytes(&c)?))
}

fn graph_digest_of(graph: &Value) -> Result<String, CoreError> {
    let mut c = graph.clone();
    if let Some(o) = c.as_object_mut() { for k in ["projection_digest", "created_at", "updated_at", "by"] { o.remove(k); } }
    Ok(sha256_hex(&canonical_bytes(&c)?))
}

fn deck_digest_of(deck: &Value) -> Result<String, CoreError> {
    let mut c = deck.clone();
    if let Some(o) = c.as_object_mut() { for k in ["deck_digest", "created_at", "updated_at", "by"] { o.remove(k); } }
    Ok(sha256_hex(&canonical_bytes(&c)?))
}

fn qaset_digest_of(set: &Value) -> Result<String, CoreError> {
    let mut c = set.clone();
    if let Some(o) = c.as_object_mut() { for k in ["set_digest", "created_at", "updated_at", "by"] { o.remove(k); } }
    Ok(sha256_hex(&canonical_bytes(&c)?))
}

// ============================================================ artifact loading + integrity

fn load_graph(root: &Path, id: &str) -> Result<Value, CoreError> {
    if !valid_graph_id(id) { return Err(err_at("NF-CONS-006", "$.source_graph.id", format!("来源图 id 非法：{id:?}（应为 proj_<1–32 位小写字母数字>）"))); }
    let p = root.join("projections").join(format!("{id}.json"));
    let g = read_json(&p).ok_or_else(|| err_at("NF-CONS-004", "$.source_graph", format!("来源图不存在或不是合法 JSON：projections/{id}.json")))?;
    let si = validate("nf-projection-graph", &g);
    if !si.is_empty() { return Err(err_at("NF-CONS-005", "$.source_graph", format!("来源图 {id} schema 校验失败：{}: {}", si[0].path, si[0].message))); }
    let stored = g["projection_digest"].as_str().unwrap_or("");
    let calc = graph_digest_of(&g)?;
    if !is_hex64(stored) || stored != calc { return Err(err_at("NF-CONS-005", "$.source_graph", format!("来源图 {id} 的 projection_digest 不可复算（记录 {stored}，实算 {calc}）：artifact 被改/损坏"))); }
    Ok(g)
}

fn load_deck_artifact(root: &Path, id: &str, graph_id: &str) -> Result<Option<(String, Value)>, CoreError> {
    if !valid_deck_id(id) { return Err(err_at("NF-CONS-006", "$.artifacts.cards", format!("card deck id 非法：{id:?}（应为 deck_<16 位小写字母数字>）"))); }
    let p = root.join("card-decks").join(format!("{id}.json"));
    if !p.is_file() { return Ok(None); }
    let deck = read_json(&p).ok_or_else(|| err_at("NF-CONS-005", "$.artifacts.cards", format!("deck 文件不是合法 JSON：card-decks/{id}.json")))?;
    let si = validate("nf-card-deck", &deck);
    if !si.is_empty() { return Err(err_at("NF-CONS-005", "$.artifacts.cards", format!("deck {id} schema 校验失败：{}: {}", si[0].path, si[0].message))); }
    let stored = deck["deck_digest"].as_str().unwrap_or("");
    let calc = deck_digest_of(&deck)?;
    if !is_hex64(stored) || stored != calc { return Err(err_at("NF-CONS-005", "$.artifacts.cards", format!("deck {id} 的 deck_digest 不可复算（记录 {stored}，实算 {calc}）：artifact 被改/损坏"))); }
    if deck["source_graph"]["id"].as_str() != Some(graph_id) { return Err(err_at("NF-CONS-006", "$.artifacts.cards", format!("deck {id} 的 source_graph.id={} 与 policy 来源图 {graph_id} 不一致", deck["source_graph"]["id"].as_str().unwrap_or("")))); }
    Ok(Some((id.to_string(), deck)))
}

fn load_qa_artifact(root: &Path, id: &str, graph_id: &str) -> Result<Option<(String, Value)>, CoreError> {
    if !valid_qaset_id(id) { return Err(err_at("NF-CONS-006", "$.artifacts.qa", format!("qa set id 非法：{id:?}（应为 qaset_<16 位小写字母数字>）"))); }
    let p = root.join("qa-sets").join(format!("{id}.json"));
    if !p.is_file() { return Ok(None); }
    let set = read_json(&p).ok_or_else(|| err_at("NF-CONS-005", "$.artifacts.qa", format!("qa set 文件不是合法 JSON：qa-sets/{id}.json")))?;
    let si = validate("nf-qa-set", &set);
    if !si.is_empty() { return Err(err_at("NF-CONS-005", "$.artifacts.qa", format!("qa set {id} schema 校验失败：{}: {}", si[0].path, si[0].message))); }
    let stored = set["set_digest"].as_str().unwrap_or("");
    let calc = qaset_digest_of(&set)?;
    if !is_hex64(stored) || stored != calc { return Err(err_at("NF-CONS-005", "$.artifacts.qa", format!("qa set {id} 的 set_digest 不可复算（记录 {stored}，实算 {calc}）：artifact 被改/损坏"))); }
    if set["source_graph"]["id"].as_str() != Some(graph_id) { return Err(err_at("NF-CONS-006", "$.artifacts.qa", format!("qa set {id} 的 source_graph.id={} 与 policy 来源图 {graph_id} 不一致", set["source_graph"]["id"].as_str().unwrap_or("")))); }
    Ok(Some((id.to_string(), set)))
}

fn discover_ids(root: &Path, dir: &str, graph_id: &str, kind: &str) -> Vec<String> {
    let mut out = Vec::new();
    let d = root.join(dir);
    let mut files: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(&d) { for e in rd.flatten() { let p = e.path(); if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") { files.push(p); } } }
    files.sort();
    for p in files {
        let stem = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
        let ok = if kind == "card_deck" { valid_deck_id(&stem) } else { valid_qaset_id(&stem) };
        if !ok { continue; }
        let Some(v) = read_json(&p) else { continue; };
        if v["source_graph"]["id"].as_str() == Some(graph_id) { out.push(stem); }
    }
    out
}

fn requested_artifacts(req: &Value) -> Result<BTreeMap<String, String>, CoreError> {
    let mut out = BTreeMap::new();
    match req.get("artifacts") {
        None | Some(Value::Null) => {}
        Some(Value::Object(m)) => {
            for (k, v) in m {
                if !FORMS.contains(&k.as_str()) { return Err(err_at("NF-CONS-001", &format!("$.artifacts.{k}"), format!("未知 form {k:?}（允许 longform/cards/qa）"))); }
                match v {
                    Value::String(s) if !s.trim().is_empty() => { out.insert(k.clone(), s.clone()); }
                    _ => return Err(err_at("NF-CONS-001", &format!("$.artifacts.{k}"), "artifact id 必须是非空 string")),
                }
            }
        }
        Some(_) => return Err(err_at("NF-CONS-001", "$.artifacts", "artifacts 必须是对象 {form: artifact_id}")),
    }
    Ok(out)
}

// ============================================================ policy validation

fn effective_match(unit: &Value) -> String {
    match unit["match"].as_str() {
        Some(s) => s.to_string(),
        None => match unit["kind"].as_str() { Some("number") => "number".to_string(), Some("name") => "contains".to_string(), _ => "exact".to_string() },
    }
}

fn effective_normalize(unit: &Value) -> String { unit["normalize"].as_str().unwrap_or("none").to_string() }

fn policy_issues(root: Option<&Path>, policy: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    for si in validate(POLICY_SCHEMA, policy) { issues.push(issue("NF-CONS-020", &si.path, &si.message)); }
    let units = policy["units"].as_array().cloned().unwrap_or_default();
    if units.is_empty() { issues.push(issue("NF-CONS-021", "$.units", "units 不能为空：至少声明 1 个共享单元")); }
    if units.len() > MAX_UNITS { issues.push(issue("NF-CONS-021", "$.units", &format!("units 数量 {} 超过上限 {MAX_UNITS}", units.len()))); }
    let gid = policy["source_graph"]["id"].as_str().unwrap_or("");
    let graph: Option<Value> = match root {
        Some(r) => match load_graph(r, gid) {
            Ok(g) => Some(g),
            Err(e) => { issues.push(issue("NF-CONS-021", "$.source_graph", &format!("来源图不可用（{}）：{}", e.code, e.message))); None }
        },
        None => None,
    };
    let reg = crate::delivery_form::build_registry(root);
    let reg_forms: Vec<String> = reg["forms"].as_array().map(|a| a.iter().filter_map(|f| f["id"].as_str().map(|s| s.to_string())).collect()).unwrap_or_default();
    let mut seen_ids: BTreeSet<String> = BTreeSet::new();
    for (i, u) in units.iter().enumerate() {
        let base = format!("$.units[{i}]");
        let uid = u["id"].as_str().unwrap_or("").to_string();
        if !uid.is_empty() && !seen_ids.insert(uid.clone()) { issues.push(issue("NF-CONS-021", &format!("{base}.id"), &format!("重复 unit id：{uid}"))); }
        let kind = u["kind"].as_str().unwrap_or("");
        let kind_ok = matches!(kind, "number" | "name" | "conclusion");
        if !kind_ok { issues.push(issue("NF-CONS-021", &format!("{base}.kind"), &format!("未知 kind：{kind:?}（允许 number/name/conclusion）"))); }
        let m = effective_match(u);
        if kind == "number" && m != "number" { issues.push(issue("NF-CONS-021", &format!("{base}.match"), &format!("kind=number 必须用 match=number（实际 {m}）：数字按数值 token 精确比较"))); }
        if kind != "number" && m == "number" { issues.push(issue("NF-CONS-021", &format!("{base}.match"), "match=number 只允许 kind=number")); }
        let nz = effective_normalize(u);
        if nz != "none" && nz != "trim" { issues.push(issue("NF-CONS-021", &format!("{base}.normalize"), &format!("未知 normalize：{nz:?}（允许 none/trim）"))); }
        let forms = u["forms"].as_array().cloned().unwrap_or_default();
        if forms.is_empty() { issues.push(issue("NF-CONS-021", &format!("{base}.forms"), "forms 不能为空：必须声明至少一个适用形态")); }
        let mut seen_forms: BTreeSet<String> = BTreeSet::new();
        for (j, f) in forms.iter().enumerate() {
            let fs = f.as_str().unwrap_or("");
            if !FORMS.contains(&fs) { issues.push(issue("NF-CONS-021", &format!("{base}.forms[{j}]"), &format!("未知 form：{fs:?}（允许 longform/cards/qa）"))); }
            else {
                if !reg_forms.is_empty() && !reg_forms.iter().any(|x| x == fs) { issues.push(issue("NF-CONS-021", &format!("{base}.forms[{j}]"), &format!("form {fs} 未在 V6-29 交付形态注册表登记"))); }
                if !seen_forms.insert(fs.to_string()) { issues.push(issue("NF-CONS-021", &format!("{base}.forms[{j}]"), &format!("重复 form：{fs}"))); }
            }
        }
        let sid = u["source_id"].as_str().unwrap_or("");
        let field = u["field"].as_str().unwrap_or("");
        if field != "title" && field != "statement" && field != "display" { issues.push(issue("NF-CONS-021", &format!("{base}.field"), &format!("未知 field：{field:?}（允许 title/statement/display）"))); }
        if let Some(g) = &graph {
            let sources = g["sources"].as_array().cloned().unwrap_or_default();
            match sources.iter().find(|s| s["id"].as_str() == Some(sid)) {
                None => issues.push(issue("NF-CONS-021", &format!("{base}.source_id"), &format!("source_id {sid:?} 不在来源图 {gid} 的 sources 中"))),
                Some(src) => {
                    let sk = src["kind"].as_str().unwrap_or("");
                    let ok_field = match sk { "point_unit" => field == "title" || field == "statement", "computed_number" | "quantity" => field == "display", _ => false };
                    if !ok_field { issues.push(issue("NF-CONS-021", &format!("{base}.field"), &format!("field {field:?} 与源 {sid} 的 kind {sk:?} 不匹配（point_unit 用 title/statement；computed_number/quantity 用 display）"))); }
                }
            }
        }
    }
    if let Some(stored) = policy["policy_digest"].as_str() {
        match policy_digest_of(policy) {
            Ok(calc) => if stored != calc { issues.push(issue("NF-CONS-022", "$.policy_digest", &format!("policy_digest 不可复算：记录 {stored}，实算 {calc}"))); },
            Err(e) => issues.push(issue("NF-CONS-022", "$.policy_digest", &format!("policy_digest 计算失败：{}", e.message))),
        }
    }
    issues
}

// ============================================================ canonical expected values

#[derive(Clone)]
struct CanonicalSource { kind: String, title: String, statement: String, display: String, digest: String, version: i64 }

fn canonical_source(root: &Path, src: &Value) -> Result<CanonicalSource, String> {
    let kind = src["kind"].as_str().unwrap_or("").to_string();
    let ref_id = src["ref"].as_str().unwrap_or("").to_string();
    let root_s = root.to_string_lossy().to_string();
    match kind.as_str() {
        "point_unit" => {
            let out = match crate::point_unit::point_show_op(&json!({"root": root_s, "id": ref_id})) {
                Ok((_, out)) => out,
                Err(e) => return Err(format!("point 源读取失败（{ref_id}）：{}", e.message)),
            };
            if out["found"].as_bool() != Some(true) { return Err(format!("point 源不存在：{ref_id}")); }
            if out["state"].as_str() != Some("valid") {
                let msg = out["issues"].as_array().and_then(|a| a.first()).and_then(|i| i["message"].as_str()).unwrap_or("来源/证据校验未通过");
                return Err(format!("point 源 {ref_id} 当前状态为 {}（来源/证据无效）：{msg}", out["state"].as_str().unwrap_or("?")));
            }
            let point = &out["point"];
            let statement = point["statement"].as_str().unwrap_or("").to_string();
            let title = point["title"].as_str().unwrap_or("").to_string();
            let digest = point["point_digest"].as_str().unwrap_or("").to_string();
            if !is_hex64(&digest) { return Err(format!("point 源 {ref_id} 的 point_digest 非法")); }
            if statement.is_empty() { return Err(format!("point 源 {ref_id} 的 statement 为空")); }
            Ok(CanonicalSource { kind, title, statement, display: String::new(), digest, version: out["version"].as_i64().unwrap_or(1) })
        }
        "computed_number" => {
            let out = match crate::computed_number::number_show_op(&json!({"root": root_s, "id": ref_id})) {
                Ok((_, out)) => out,
                Err(e) => return Err(format!("可复算数字源读取失败（{ref_id}）：{}", e.message)),
            };
            if out["found"].as_bool() != Some(true) { return Err(format!("可复算数字源不存在：{ref_id}")); }
            if out["issues"].as_array().map(|a| !a.is_empty()).unwrap_or(false) { return Err(format!("数字源 {ref_id} 节点非法/损坏（见 number show 的 issues）")); }
            let node = &out["node"];
            if node.is_null() { return Err(format!("数字源 {ref_id} 节点为空")); }
            let display = node["result"]["display"].as_str().unwrap_or("").to_string();
            if display.is_empty() { return Err(format!("数字源 {ref_id} 的 display 为空")); }
            let digest = node["computed_digest"].as_str().unwrap_or("").to_string();
            if !is_hex64(&digest) { return Err(format!("数字源 {ref_id} 的 computed_digest 非法")); }
            Ok(CanonicalSource { kind, title: String::new(), statement: String::new(), display, digest, version: 1 })
        }
        "quantity" => {
            let out = match crate::computed_number::number_show_op(&json!({"root": root_s, "id": ref_id})) {
                Ok((_, out)) => out,
                Err(e) => return Err(format!("可复算数字源（quantity）读取失败（{ref_id}）：{}", e.message)),
            };
            if out["found"].as_bool() != Some(true) { return Err(format!("可复算数字源（quantity）不存在：{ref_id}")); }
            if out["issues"].as_array().map(|a| !a.is_empty()).unwrap_or(false) { return Err(format!("数字源 {ref_id} 节点非法/损坏（见 number show 的 issues）")); }
            let node = &out["node"];
            let q = &node["quantity"];
            if !q.is_object() { return Err(format!("quantity 源 {ref_id} 没有内嵌 nf-quantity 节点（该数字未配置 formula.quantity）")); }
            let display = q["display"].as_str().unwrap_or("").to_string();
            if display.is_empty() { return Err(format!("quantity 源 {ref_id} 的 display 为空")); }
            let digest = node["computed_digest"].as_str().unwrap_or("").to_string();
            Ok(CanonicalSource { kind, title: String::new(), statement: String::new(), display, digest, version: 1 })
        }
        _ => Err(format!("不支持的 source kind {kind:?}（允许 point_unit/computed_number/quantity）")),
    }
}

// ============================================================ numeric token comparison

fn number_tokens(text: &str) -> Vec<String> {
    let chars: Vec<char> = text.chars().collect();
    let mut out: Vec<String> = Vec::new();
    let mut i = 0usize;
    while i < chars.len() {
        let c = chars[i];
        let is_digit = c.is_ascii_digit();
        let sign_ok = (c == '+' || c == '-') && i + 1 < chars.len() && chars[i + 1].is_ascii_digit();
        let prev_binds = i > 0 && (chars[i - 1].is_alphanumeric() || chars[i - 1] == '%' || chars[i - 1] == '.' || chars[i - 1] == '％' || chars[i - 1] == '‰');
        if is_digit || (sign_ok && !prev_binds) {
            let start = i;
            if sign_ok { i += 1; }
            while i < chars.len() && chars[i].is_ascii_digit() { i += 1; }
            if i + 1 < chars.len() && chars[i] == '.' && chars[i + 1].is_ascii_digit() {
                i += 1;
                while i < chars.len() && chars[i].is_ascii_digit() { i += 1; }
            }
            let mut j = i;
            while j < chars.len() && (chars[j] == ' ' || chars[j] == '\t') { j += 1; }
            let end = if j < chars.len() && (chars[j] == '%' || chars[j] == '％' || chars[j] == '‰') { j + 1 } else { i };
            let tok: String = chars[start..end].iter().filter(|ch| **ch != ' ' && **ch != '\t').collect();
            out.push(tok);
            i = if end > i { end } else { i };
        } else {
            i += 1;
        }
    }
    out
}

fn join_tokens(toks: &[String]) -> String { toks.join(" ") }

fn judge(kind: &str, m: &str, expected: &str, found_text: &str) -> (String, Option<String>, Option<String>, Option<String>) {
    if kind == "number" {
        let toks = number_tokens(found_text);
        if toks.is_empty() { return ("unknown".to_string(), None, Some(found_text.to_string()), Some("observed text has no number token".to_string())); }
        let ft = join_tokens(&toks);
        let state = if ft == expected { "match" } else { "mismatch" };
        return (state.to_string(), Some(ft), Some(found_text.to_string()), None);
    }
    let ok = if m == "contains" { found_text.contains(expected) } else { found_text == expected };
    let state = if ok { "match" } else { "mismatch" };
    (state.to_string(), Some(found_text.to_string()), Some(found_text.to_string()), None)
}

// ============================================================ observation / repair builders

#[allow(clippy::too_many_arguments)]
fn build_obs(form: &str, path: &str, field: &str, state: &str, expected: &str, found: Option<&str>, found_text: Option<&str>, source_id: &str, artifact_id: Option<&str>, artifact_digest: Option<&str>, occurrence_id: Option<&str>, occurrence_digest: Option<&str>, digest: Option<&str>, reason: Option<&str>) -> Value {
    json!({
        "form": form, "path": path, "field": field, "state": state, "expected": expected,
        "found": found, "found_text": found_text, "source_id": source_id,
        "artifact_id": artifact_id, "artifact_digest": artifact_digest,
        "occurrence_id": occurrence_id, "occurrence_digest": occurrence_digest,
        "digest": digest, "reason": reason,
    })
}

#[allow(clippy::too_many_arguments)]
fn mismatch_from(unit_id: &str, kind: &str, form: &str, path: &str, field: &str, expected: &str, found: &Option<String>, found_text: &Option<String>, source_id: &str, artifact_id: Option<&str>, artifact_digest: Option<&str>, occurrence_id: Option<&str>, occurrence_digest: Option<&str>, digest: Option<&str>, repair: &Value) -> Value {
    json!({
        "unit_id": unit_id, "kind": kind, "form": form, "path": path, "field": field, "expected": expected,
        "found": found.clone().unwrap_or_default(), "found_text": found_text, "source_id": source_id,
        "artifact_id": artifact_id, "artifact_digest": artifact_digest,
        "occurrence_id": occurrence_id, "occurrence_digest": occurrence_digest,
        "digest": digest, "repair": repair,
    })
}

#[allow(clippy::too_many_arguments)]
fn repair_json(action: &str, artifact_kind: &str, artifact_id: &str, occurrence_id: Option<&str>, path: Option<&str>, command: String, payload: Value, why: &str) -> Value {
    json!({"action": action, "op": action, "artifact_kind": artifact_kind, "artifact_id": artifact_id,
        "occurrence_id": occurrence_id, "path": path, "command": command, "payload": payload,
        "requires_confirm": true, "why": why})
}

fn add_repair(repairs: &mut Vec<Value>, keys: &mut BTreeSet<String>, rep: &Value) {
    let key = format!("{}|{}|{}|{}", rep["action"].as_str().unwrap_or(""), rep["artifact_id"].as_str().unwrap_or(""), rep["occurrence_id"].as_str().unwrap_or(""), rep["path"].as_str().unwrap_or(""));
    if keys.insert(key) { repairs.push(rep.clone()); }
}

fn longform_repair(root: &Path, graph_id: &str, placement: &Value, obs_path: &str) -> Value {
    let pid = placement["id"].as_str().unwrap_or("");
    let root_s = root.to_string_lossy().to_string();
    if placement["tweak"].is_object() {
        repair_json("projection-reset", "projection_graph", graph_id, Some(pid), Some(obs_path),
            format!("nf projection reset {graph_id} --placement-id {pid} --root {root_s} --confirm"),
            json!({"root": root_s, "id": graph_id, "placement_id": pid}),
            "该长文 placement 带本地 tweak 偏离 canonical：用既有 projection-reset 清除该 placement 的 tweak、恢复来源文本（需显式 --confirm；不静默改内容）")
    } else {
        repair_json("projection-reproject", "projection_graph", graph_id, None, Some(obs_path),
            format!("nf projection reproject {graph_id} --root {root_s} --confirm"),
            json!({"root": root_s, "id": graph_id}),
            "长文 placement 与当前 canonical 不同（来源已变/投影陈旧）：用既有 projection-reproject 从当前来源重投影受影响 placement（需显式 --confirm）")
    }
}

fn card_repair(root: &Path, deck_id: &str, card: &Value, obs_path: &str) -> Value {
    let cid = card["id"].as_str().unwrap_or("");
    let root_s = root.to_string_lossy().to_string();
    if card["tweak"].is_object() {
        repair_json("card-reset", "card_deck", deck_id, Some(cid), Some(obs_path),
            format!("nf card reset {deck_id} --card-id {cid} --root {root_s} --confirm"),
            json!({"root": root_s, "id": deck_id, "card_id": cid}),
            "该卡带本地 tweak（人工改写）偏离 canonical：用既有 card-reset 清除该卡 tweak、恢复来源文本（需显式 --confirm；不会静默改内容；其它卡与长文/问答不受影响）")
    } else {
        repair_json("card-reproject", "card_deck", deck_id, Some(cid), Some(obs_path),
            format!("nf card reproject {deck_id} --root {root_s} --confirm"),
            json!({"root": root_s, "id": deck_id}),
            "该卡无本地 tweak 但与当前 canonical 不同（来源已变/投影陈旧）：用既有 card-reproject 从当前来源重投影（已有 tweak 会保留；需显式 --confirm）")
    }
}

fn qa_repair(root: &Path, set_id: &str, item: &Value, field: &str, expected_text: &str, obs_path: &str) -> Value {
    let iid = item["id"].as_str().unwrap_or("");
    let root_s = root.to_string_lossy().to_string();
    let has_edits = item["edits"].as_array().map(|a| !a.is_empty()).unwrap_or(false);
    if has_edits {
        if field == "answer" {
            let payload = json!({"root": root_s, "id": set_id, "item_id": iid, "answer": expected_text});
            let command = format!("nf qa edit {set_id} --item {iid} --answer \"{expected_text}\" --root {root_s} --confirm");
            repair_json("qa-edit", "qa_set", set_id, Some(iid), Some(obs_path), command, payload,
                "该问答条目被本地 qa-edit 改写偏离 canonical：用既有 qa-edit 把 answer 恢复为 canonical expected（需显式 --confirm；保留 source_refs/derived_from）")
        } else {
            let payload = json!({"root": root_s, "id": set_id, "item_id": iid});
            let command = format!("nf qa edit {set_id} --item {iid} --question \"<含 canonical 名称 {expected_text}>\" --root {root_s} --confirm");
            repair_json("qa-edit", "qa_set", set_id, Some(iid), Some(obs_path), command, payload,
                "该问答条目的 question 被本地 qa-edit 改写、不再包含 canonical 名称：用既有 qa-edit 把 question 改回包含 expected 的文本（需显式 --confirm；保留 source_refs）")
        }
    } else {
        repair_json("qa-reproject", "qa_set", set_id, None, Some(obs_path),
            format!("nf qa reproject {set_id} --root {root_s} --confirm"),
            json!({"root": root_s, "id": set_id}),
            "该问答条目无本地 edits 但与当前 canonical 不同（来源已变/投影陈旧）：用既有 qa-reproject 从当前来源重投影（保留 edits；需显式 --confirm）")
    }
}

// ============================================================ check: collect + compare + report

fn load_deck_for(root: &Path, id: &str, gid: &str, inputs: &mut Vec<Value>, issues: &mut Vec<Value>, warnings: &mut Vec<Value>, policy: &Value) -> Result<Option<(String, Value)>, CoreError> {
    match load_deck_artifact(root, id, gid)? {
        Some((did, deck)) => {
            let dd = deck["deck_digest"].as_str().unwrap_or("").to_string();
            inputs.push(json!({"form": "cards", "kind": "card_deck", "id": did, "digest": dd, "path": format!("card-decks/{did}.json")}));
            if policy["artifacts"]["cards"]["id"].as_str() == Some(did.as_str()) {
                if let Some(pin) = policy["artifacts"]["cards"]["digest"].as_str() {
                    if pin != dd { warnings.push(issue("NF-CONS-035", "artifacts.cards", &format!("policy 钉住的 deck digest={pin} 与当前 {dd} 不同：按当前 deck 复核"))); }
                }
            }
            Ok(Some((did, deck)))
        }
        None => {
            issues.push(issue("NF-CONS-032", "artifacts.cards", &format!("未找到 card deck：{id}（缺失不判 passed；用 nf card project --graph-id {gid} --confirm 生成，或修 policy.artifacts.cards.id）")));
            Ok(None)
        }
    }
}

fn load_qa_for(root: &Path, id: &str, gid: &str, inputs: &mut Vec<Value>, issues: &mut Vec<Value>, warnings: &mut Vec<Value>, policy: &Value) -> Result<Option<(String, Value)>, CoreError> {
    match load_qa_artifact(root, id, gid)? {
        Some((qid, set)) => {
            let sd = set["set_digest"].as_str().unwrap_or("").to_string();
            inputs.push(json!({"form": "qa", "kind": "qa_set", "id": qid, "digest": sd, "path": format!("qa-sets/{qid}.json")}));
            if policy["artifacts"]["qa"]["id"].as_str() == Some(qid.as_str()) {
                if let Some(pin) = policy["artifacts"]["qa"]["digest"].as_str() {
                    if pin != sd { warnings.push(issue("NF-CONS-035", "artifacts.qa", &format!("policy 钉住的 qa set digest={pin} 与当前 {sd} 不同：按当前 qa set 复核"))); }
                }
            }
            Ok(Some((qid, set)))
        }
        None => {
            issues.push(issue("NF-CONS-032", "artifacts.qa", &format!("未找到 qa set：{id}（缺失不判 passed；用 nf qa generate --graph-id {gid} --confirm 生成，或修 policy.artifacts.qa.id）")));
            Ok(None)
        }
    }
}

fn compute_report(root: &Path, policy: &Value, req_arts: &BTreeMap<String, String>) -> Result<Value, CoreError> {
    let gid = policy["source_graph"]["id"].as_str().unwrap_or("").to_string();
    let graph = load_graph(root, &gid)?;
    let graph_digest = graph["projection_digest"].as_str().unwrap_or("").to_string();
    let gd = graph_digest.as_str();
    let declared_graph_digest = policy["source_graph"]["digest"].as_str().unwrap_or("").to_string();
    let units_in = policy["units"].as_array().cloned().unwrap_or_default();
    let mut needed: BTreeSet<String> = BTreeSet::new();
    for u in &units_in { if let Some(fa) = u["forms"].as_array() { for f in fa { if let Some(s) = f.as_str() { needed.insert(s.to_string()); } } } }
    let mut inputs: Vec<Value> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    let mut warnings: Vec<Value> = Vec::new();
    let mut cards: Option<(String, Value)> = None;
    let mut qa: Option<(String, Value)> = None;
    inputs.push(json!({"form": "longform", "kind": "projection_graph", "id": gid, "digest": graph_digest, "path": format!("projections/{gid}.json")}));
    if declared_graph_digest != graph_digest {
        warnings.push(issue("NF-CONS-035", "source_graph", &format!("policy 声明的 source_graph.digest={declared_graph_digest} 与当前图 {graph_digest} 不同：按当前图/当前 source 复核，报告 inputs 记当前 digest")));
    }
    let root_s = root.to_string_lossy().to_string();

    if needed.contains("cards") {
        let explicit = req_arts.get("cards").cloned().or_else(|| policy["artifacts"]["cards"]["id"].as_str().map(|s| s.to_string()));
        match explicit {
            Some(id) => { cards = load_deck_for(root, &id, &gid, &mut inputs, &mut issues, &mut warnings, policy)?; }
            None => {
                let ids = discover_ids(root, "card-decks", &gid, "card_deck");
                if ids.len() == 1 { cards = load_deck_for(root, &ids[0], &gid, &mut inputs, &mut issues, &mut warnings, policy)?; }
                else if ids.is_empty() { issues.push(issue("NF-CONS-032", "artifacts.cards", &format!("没有可用的 V6-31 card deck（来源图 {gid}）：用 nf card project --graph-id {gid} --confirm 生成，或在 policy.artifacts.cards/check.artifacts.cards 指定 deck id；缺失不判 passed"))); }
                else { issues.push(issue("NF-CONS-034", "artifacts.cards", &format!("来源图 {gid} 有多个 card deck 候选：{}；请在 policy.artifacts.cards.id 或 check.artifacts.cards 显式指定", ids.join(", ")))); }
            }
        }
    }
    if needed.contains("qa") {
        let explicit = req_arts.get("qa").cloned().or_else(|| policy["artifacts"]["qa"]["id"].as_str().map(|s| s.to_string()));
        match explicit {
            Some(id) => { qa = load_qa_for(root, &id, &gid, &mut inputs, &mut issues, &mut warnings, policy)?; }
            None => {
                let ids = discover_ids(root, "qa-sets", &gid, "qa_set");
                if ids.len() == 1 { qa = load_qa_for(root, &ids[0], &gid, &mut inputs, &mut issues, &mut warnings, policy)?; }
                else if ids.is_empty() { issues.push(issue("NF-CONS-032", "artifacts.qa", &format!("没有可用的 V6-32 qa set（来源图 {gid}）：用 nf qa generate --graph-id {gid} --confirm 生成，或在 policy.artifacts.qa/check.artifacts.qa 指定 set id；缺失不判 passed"))); }
                else { issues.push(issue("NF-CONS-034", "artifacts.qa", &format!("来源图 {gid} 有多个 qa set 候选：{}；请在 policy.artifacts.qa.id 或 check.artifacts.qa 显式指定", ids.join(", ")))); }
            }
        }
    }

    let mut units_out: Vec<Value> = Vec::new();
    let mut mismatches: Vec<Value> = Vec::new();
    let mut repairs: Vec<Value> = Vec::new();
    let mut repair_keys: BTreeSet<String> = BTreeSet::new();
    let mut cache: BTreeMap<String, Result<CanonicalSource, String>> = BTreeMap::new();
    let mut n_cons = 0i64; let mut n_mis = 0i64; let mut n_missing = 0i64; let mut n_unknown = 0i64;
    let mut n_obs = 0i64; let mut n_match = 0i64; let mut n_mismatch_obs = 0i64; let mut n_missing_obs = 0i64; let mut n_unknown_obs = 0i64;

    for (ui, u) in units_in.iter().enumerate() {
        let uid = u["id"].as_str().unwrap_or("").to_string();
        let kind = u["kind"].as_str().unwrap_or("").to_string();
        let fieldsel = u["field"].as_str().unwrap_or("").to_string();
        let m = effective_match(u);
        let nz = effective_normalize(u);
        let sid = u["source_id"].as_str().unwrap_or("").to_string();
        let forms: Vec<String> = u["forms"].as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(|s| s.to_string())).collect()).unwrap_or_default();

        let src = graph["sources"].as_array().and_then(|a| a.iter().find(|s| s["id"].as_str() == Some(sid.as_str()))).cloned();
        let mut expected_text: Option<String> = None;
        let mut expected_scalar: Option<String> = None;
        match src {
            None => { issues.push(issue_unit("NF-CONS-030", &format!("$.units[{ui}].source_id"), &format!("source_id {sid} 不在来源图 {gid} 的 sources 中，expected 不可得（unknown，不判 passed）"), &uid)); }
            Some(src) => {
                if !cache.contains_key(&sid) { let r = canonical_source(root, &src); cache.insert(sid.clone(), r); }
                match cache.get(&sid).cloned().unwrap_or_else(|| Err("canonical 缓存缺失".to_string())) {
                    Err(msg) => { issues.push(issue_unit("NF-CONS-030", &format!("$.units[{ui}].expected"), &format!("canonical expected 不可解析（source {sid}）：{msg}；不判 passed"), &uid)); }
                    Ok(cs) => {
                        let raw_val = match fieldsel.as_str() { "title" => cs.title.clone(), "statement" => cs.statement.clone(), "display" => cs.display.clone(), _ => String::new() };
                        let mut txt = raw_val;
                        if nz == "trim" { txt = txt.trim().to_string(); }
                        if txt.is_empty() {
                            issues.push(issue_unit("NF-CONS-030", &format!("$.units[{ui}].expected"), &format!("源 {sid} 的字段 {fieldsel} 为空，无法得到 canonical expected；不判 passed"), &uid));
                        } else if kind == "number" {
                            let toks = number_tokens(&txt);
                            if toks.is_empty() {
                                issues.push(issue_unit("NF-CONS-031", &format!("$.units[{ui}].expected"), &format!("kind=number 但 canonical 文本没有数值 token：{txt:?}（expected 不可得；不判 passed）"), &uid));
                            } else { expected_scalar = Some(join_tokens(&toks)); expected_text = Some(txt); }
                        } else { expected_scalar = Some(txt.clone()); expected_text = Some(txt); }
                    }
                }
            }
        }

        let (exp_scalar, exp_text) = match (expected_scalar.clone(), expected_text.clone()) {
            (Some(a), Some(b)) => (a, b),
            _ => {
                n_unknown += 1;
                units_out.push(json!({"unit_id": uid, "kind": kind, "field": fieldsel, "match": m, "normalize": nz, "source_id": sid, "forms": forms,
                    "state": "unknown", "expected": Value::Null, "expected_text": Value::Null, "observations": []}));
                continue;
            }
        };
        let mut observations: Vec<Value> = Vec::new();

        for form in &forms {
            match form.as_str() {
                "longform" => {
                    let placements = graph["placements"].as_array().cloned().unwrap_or_default();
                    let mut count = 0usize;
                    for p in &placements {
                        if p["form"].as_str() != Some("longform") || p["source_id"].as_str() != Some(sid.as_str()) { continue; }
                        count += 1;
                        let obs_path = p["path"].as_str().unwrap_or("").to_string();
                        let pid = p["id"].as_str();
                        let pdg = p["render_digest"].as_str();
                        let raw = p["rendered"].as_str().unwrap_or("").to_string();
                        if raw.is_empty() {
                            observations.push(build_obs("longform", &obs_path, "rendered", "unknown", &exp_scalar, None, None, &sid, Some(&gid), Some(gd), pid, pdg, None, Some("placement rendered 为空")));
                            issues.push(issue_unit("NF-CONS-030", &obs_path, "placement rendered 为空，无法判定；不判 passed", &uid));
                            continue;
                        }
                        let mut txt = raw.clone(); if nz == "trim" { txt = txt.trim().to_string(); }
                        let (state, found, ftext, reason) = judge(&kind, &m, &exp_scalar, &txt);
                        let dgst = sha256_hex(txt.as_bytes());
                        observations.push(build_obs("longform", &obs_path, "rendered", &state, &exp_scalar, found.as_deref(), ftext.as_deref(), &sid, Some(&gid), Some(gd), pid, pdg, Some(&dgst), reason.as_deref()));
                        if state == "mismatch" || state == "unknown" {
                            let rep = longform_repair(root, &gid, p, &obs_path);
                            if state == "mismatch" { mismatches.push(mismatch_from(&uid, &kind, "longform", &obs_path, "rendered", &exp_scalar, &found, &ftext, &sid, Some(&gid), Some(gd), pid, pdg, Some(&dgst), &rep)); }
                            add_repair(&mut repairs, &mut repair_keys, &rep);
                            if state == "unknown" { issues.push(issue_unit("NF-CONS-037", &obs_path, reason.as_deref().unwrap_or("无法判定"), &uid)); }
                        }
                    }
                    if count == 0 {
                        let obs_path = format!("placements[source_id={sid}].form=longform");
                        observations.push(build_obs("longform", &obs_path, "rendered", "missing", &exp_scalar, None, None, &sid, Some(&gid), Some(gd), None, None, None, Some("来源图中没有该 source 的 longform placement（缺 occurrence）")));
                        issues.push(issue_unit("NF-CONS-033", &obs_path, "来源图缺少该 source 的 longform placement：missing 不判 passed", &uid));
                        let rep = repair_json("projection-reproject", "projection_graph", &gid, None, Some(&obs_path), format!("nf projection reproject {gid} --root {root_s} --confirm"), json!({"root": root_s, "id": gid}), "来源图缺该 source 的 longform placement：补齐 placement 后用既有 projection-reproject 重投影（需显式 --confirm）");
                        add_repair(&mut repairs, &mut repair_keys, &rep);
                    }
                }
                "cards" => {
                    let field = if kind == "name" { "title" } else { "body" };
                    match &cards {
                        None => {
                            let obs_path = "artifacts.cards".to_string();
                            observations.push(build_obs("cards", &obs_path, field, "unknown", &exp_scalar, None, None, &sid, None, None, None, None, None, Some("没有可用的 card deck artifact（缺失不判 passed）")));
                        }
                        Some((deck_id, deck)) => {
                            let dg_deck = deck["deck_digest"].as_str().unwrap_or("");
                            let cards_arr = deck["cards"].as_array().cloned().unwrap_or_default();
                            let mut count = 0usize;
                            for (ci, card) in cards_arr.iter().enumerate() {
                                if card["role"].as_str() != Some("point") { continue; }
                                let linked = card["source_refs"].as_array().map(|a| a.iter().any(|r| r["source_id"].as_str() == Some(sid.as_str()))).unwrap_or(false);
                                if !linked { continue; }
                                count += 1;
                                let obs_path = format!("cards[{ci}].{field}");
                                let cid = card["id"].as_str();
                                let cdg = card["render_digest"].as_str();
                                let raw = card[field].as_str().unwrap_or("").to_string();
                                if raw.is_empty() {
                                    observations.push(build_obs("cards", &obs_path, field, "unknown", &exp_scalar, None, None, &sid, Some(deck_id), Some(dg_deck), cid, cdg, None, Some("card 文本为空")));
                                    issues.push(issue_unit("NF-CONS-030", &obs_path, "card 文本为空，无法判定；不判 passed", &uid));
                                    continue;
                                }
                                let mut txt = raw.clone(); if nz == "trim" { txt = txt.trim().to_string(); }
                                let (state, found, ftext, reason) = judge(&kind, &m, &exp_scalar, &txt);
                                let dgst = sha256_hex(txt.as_bytes());
                                observations.push(build_obs("cards", &obs_path, field, &state, &exp_scalar, found.as_deref(), ftext.as_deref(), &sid, Some(deck_id), Some(dg_deck), cid, cdg, Some(&dgst), reason.as_deref()));
                                if state == "mismatch" || state == "unknown" {
                                    let rep = card_repair(root, deck_id, card, &obs_path);
                                    if state == "mismatch" { mismatches.push(mismatch_from(&uid, &kind, "cards", &obs_path, field, &exp_scalar, &found, &ftext, &sid, Some(deck_id), Some(dg_deck), cid, cdg, Some(&dgst), &rep)); }
                                    add_repair(&mut repairs, &mut repair_keys, &rep);
                                    if state == "unknown" { issues.push(issue_unit("NF-CONS-037", &obs_path, reason.as_deref().unwrap_or("无法判定"), &uid)); }
                                }
                            }
                            if count == 0 {
                                let obs_path = format!("cards[source_id={sid}]");
                                observations.push(build_obs("cards", &obs_path, field, "missing", &exp_scalar, None, None, &sid, Some(deck_id), Some(dg_deck), None, None, None, Some("card deck 中没有该 source 的 point 卡（缺 occurrence）")));
                                issues.push(issue_unit("NF-CONS-033", &obs_path, "card deck 缺少该 source 的卡片（可能被 rule.max_cards 截断）：missing 不判 passed", &uid));
                                let rep = repair_json("card-reproject", "card_deck", deck_id, None, Some(&obs_path), format!("nf card reproject {deck_id} --root {root_s} --confirm"), json!({"root": root_s, "id": deck_id}), "deck 缺该 source 的卡：调高 rule.max_cards 后用既有 card-reproject 补齐（需显式 --confirm）");
                                add_repair(&mut repairs, &mut repair_keys, &rep);
                            }
                        }
                    }
                }
                "qa" => {
                    let field = if kind == "name" { "question" } else { "answer" };
                    match &qa {
                        None => {
                            let obs_path = "artifacts.qa".to_string();
                            observations.push(build_obs("qa", &obs_path, field, "unknown", &exp_scalar, None, None, &sid, None, None, None, None, None, Some("没有可用的 qa set artifact（缺失不判 passed）")));
                        }
                        Some((set_id, set)) => {
                            let sd = set["set_digest"].as_str().unwrap_or("");
                            let items = set["items"].as_array().cloned().unwrap_or_default();
                            let mut count = 0usize;
                            let mut deleted_only = false;
                            for (ii, item) in items.iter().enumerate() {
                                let linked = item["source_refs"].as_array().map(|a| a.iter().any(|r| r["source_id"].as_str() == Some(sid.as_str()))).unwrap_or(false) || item["derived_from"]["source_id"].as_str() == Some(sid.as_str());
                                if !linked { continue; }
                                if item["status"].as_str() == Some("deleted") { deleted_only = true; continue; }
                                count += 1;
                                let obs_path = format!("qa[{ii}].{field}");
                                let iid = item["id"].as_str();
                                let idg = item["item_digest"].as_str();
                                let raw = item[field].as_str().unwrap_or("").to_string();
                                if raw.is_empty() {
                                    observations.push(build_obs("qa", &obs_path, field, "unknown", &exp_scalar, None, None, &sid, Some(set_id), Some(sd), iid, idg, None, Some("qa 文本为空")));
                                    issues.push(issue_unit("NF-CONS-030", &obs_path, "qa 文本为空，无法判定；不判 passed", &uid));
                                    continue;
                                }
                                let mut txt = raw.clone(); if nz == "trim" { txt = txt.trim().to_string(); }
                                let (state, found, ftext, reason) = judge(&kind, &m, &exp_scalar, &txt);
                                let dgst = sha256_hex(txt.as_bytes());
                                observations.push(build_obs("qa", &obs_path, field, &state, &exp_scalar, found.as_deref(), ftext.as_deref(), &sid, Some(set_id), Some(sd), iid, idg, Some(&dgst), reason.as_deref()));
                                if state == "mismatch" || state == "unknown" {
                                    let rep = qa_repair(root, set_id, item, field, &exp_text, &obs_path);
                                    if state == "mismatch" { mismatches.push(mismatch_from(&uid, &kind, "qa", &obs_path, field, &exp_scalar, &found, &ftext, &sid, Some(set_id), Some(sd), iid, idg, Some(&dgst), &rep)); }
                                    add_repair(&mut repairs, &mut repair_keys, &rep);
                                    if state == "unknown" { issues.push(issue_unit("NF-CONS-037", &obs_path, reason.as_deref().unwrap_or("无法判定"), &uid)); }
                                }
                            }
                            if count == 0 {
                                let obs_path = format!("qa[source_id={sid}]");
                                let why = if deleted_only { "该 source 的 QA item 全部为 deleted tombstone（无有效 occurrence）" } else { "qa set 中没有该 source 的 item（缺 occurrence）" };
                                observations.push(build_obs("qa", &obs_path, field, "missing", &exp_scalar, None, None, &sid, Some(set_id), Some(sd), None, None, None, Some(&format!("{why}；missing 不判 passed"))));
                                issues.push(issue_unit("NF-CONS-033", &obs_path, &format!("{why}：missing 不判 passed"), &uid));
                                let rep = repair_json("qa-reproject", "qa_set", set_id, None, Some(&obs_path), format!("nf qa reproject {set_id} --root {root_s} --confirm"), json!({"root": root_s, "id": set_id}), "qa set 缺该 source 的有效问答（可能被 max_items 截断或已删除）：用既有 qa-reproject 按规则补齐（需显式 --confirm）");
                                add_repair(&mut repairs, &mut repair_keys, &rep);
                            }
                        }
                    }
                }
                _ => {}
            }
        }

        let any_mismatch = observations.iter().any(|o| o["state"].as_str() == Some("mismatch"));
        let any_missing = observations.iter().any(|o| o["state"].as_str() == Some("missing"));
        let any_unknown = observations.iter().any(|o| o["state"].as_str() == Some("unknown"));
        let state = if any_mismatch { "mismatch" } else if any_missing { "missing" } else if any_unknown { "unknown" } else { "consistent" };
        for o in &observations {
            n_obs += 1;
            match o["state"].as_str().unwrap_or("") {
                "match" => n_match += 1,
                "mismatch" => n_mismatch_obs += 1,
                "missing" => n_missing_obs += 1,
                "unknown" => n_unknown_obs += 1,
                _ => {}
            }
        }
        match state {
            "consistent" => n_cons += 1,
            "mismatch" => n_mis += 1,
            "missing" => n_missing += 1,
            _ => n_unknown += 1,
        }
        units_out.push(json!({
            "unit_id": uid, "kind": kind, "field": fieldsel, "match": m, "normalize": nz, "source_id": sid,
            "forms": forms, "state": state, "expected": exp_scalar, "expected_text": exp_text, "observations": observations,
        }));
    }

    let passed = n_mis == 0 && n_missing == 0 && n_unknown == 0 && n_cons == units_out.len() as i64 && !units_out.is_empty();
    let summary = json!({
        "units": units_out.len(), "consistent": n_cons, "mismatch": n_mis, "missing": n_missing, "unknown": n_unknown,
        "observations": n_obs, "matched": n_match, "mismatched": n_mismatch_obs, "missing_observations": n_missing_obs,
        "unknown_observations": n_unknown_obs, "passed": passed,
    });
    let mut report = json!({
        "schema": "nf-consistency-report/1", "id": "", "policy_id": policy["id"], "policy_version": policy["version"],
        "policy_digest": policy["policy_digest"],
        "source_graph": {"id": gid, "declared_digest": declared_graph_digest, "current_digest": graph_digest},
        "inputs": inputs, "units": units_out, "mismatches": mismatches, "repairs": repairs,
        "issues": issues, "warnings": warnings, "summary": summary,
    });
    let d = report_digest_of(&report)?;
    report["id"] = json!(format!("cr_{}", &d[..16]));
    report["report_digest"] = json!(d);
    Ok(report)
}

// ============================================================ report integrity / currentness

fn report_integrity_issues(report: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    for si in validate(REPORT_SCHEMA, report) { issues.push(report_issue(&si.path, &si.message)); }
    if !report.is_object() { return issues; }
    let mut calc_digest: Option<String> = None;
    if let Some(stored) = report["report_digest"].as_str() {
        match report_digest_of(report) {
            Ok(calc) => {
                if stored != calc { issues.push(report_issue("$.report_digest", &format!("report_digest 不可复算：记录 {stored}，实算 {calc}"))); }
                if let Some(id) = report["id"].as_str() {
                    let want_id = format!("cr_{}", &calc[..16]);
                    if id != want_id { issues.push(report_issue("$.id", &format!("report id {id} 与 report_digest 派生不一致（应为 {want_id}）"))); }
                }
                calc_digest = Some(calc);
            }
            Err(e) => issues.push(report_issue("$.report_digest", &format!("report_digest 计算失败：{}", e.message))),
        }
    } else { issues.push(report_issue("$.report_digest", "缺 report_digest（64hex）")); }
    let _ = calc_digest;
    let units = report["units"].as_array().cloned().unwrap_or_default();
    if units.is_empty() { issues.push(report_issue("$.units", "units 不能为空：无单元的 passed 不成立")); }
    let mut c_consistent = 0i64; let mut c_mismatch = 0i64; let mut c_missing = 0i64; let mut c_unknown = 0i64;
    let mut obs_total = 0i64; let mut matched = 0i64; let mut mismatched = 0i64; let mut missing_obs = 0i64; let mut unknown_obs = 0i64;
    let mut obs_mismatch_keys: BTreeSet<String> = BTreeSet::new();
    for (ui, u) in units.iter().enumerate() {
        let st = u["state"].as_str().unwrap_or("");
        match st { "consistent" => c_consistent += 1, "mismatch" => c_mismatch += 1, "missing" => c_missing += 1, "unknown" => c_unknown += 1, _ => {} }
        let observations = u["observations"].as_array().cloned().unwrap_or_default();
        let any_m = observations.iter().any(|o| o["state"].as_str() == Some("mismatch"));
        let any_mi = observations.iter().any(|o| o["state"].as_str() == Some("missing"));
        let any_u = observations.iter().any(|o| o["state"].as_str() == Some("unknown"));
        let want = if any_m { "mismatch" } else if any_mi { "missing" } else if any_u { "unknown" } else { "consistent" };
        if st != want { issues.push(report_issue(&format!("$.units[{ui}].state"), &format!("unit state {st} 与 observations 推导 {want} 不一致"))); }
        for (oi, o) in observations.iter().enumerate() {
            obs_total += 1;
            let os = o["state"].as_str().unwrap_or("");
            match os {
                "match" => matched += 1,
                "mismatch" => {
                    mismatched += 1;
                    let key = format!("{}|{}|{}", u["unit_id"].as_str().unwrap_or(""), o["form"].as_str().unwrap_or(""), o["path"].as_str().unwrap_or(""));
                    obs_mismatch_keys.insert(key);
                    if o["expected"].as_str().unwrap_or("") == o["found"].as_str().unwrap_or("") {
                        issues.push(report_issue(&format!("$.units[{ui}].observations[{oi}]"), "state=mismatch 但 expected==found（mismatch 必须真不同）"));
                    }
                }
                "missing" => missing_obs += 1,
                "unknown" => unknown_obs += 1,
                _ => {}
            }
        }
    }
    let sm = &report["summary"];
    let expect_vals: [(&str, i64); 10] = [
        ("units", units.len() as i64), ("consistent", c_consistent), ("mismatch", c_mismatch), ("missing", c_missing), ("unknown", c_unknown),
        ("observations", obs_total), ("matched", matched), ("mismatched", mismatched), ("missing_observations", missing_obs), ("unknown_observations", unknown_obs),
    ];
    for (k, v) in expect_vals {
        if sm[k].as_i64() != Some(v) { issues.push(report_issue(&format!("$.summary.{k}"), &format!("summary.{k}={} 与 items 重算 {v} 不一致", sm[k]))); }
    }
    let passed = c_mismatch == 0 && c_missing == 0 && c_unknown == 0 && c_consistent == units.len() as i64 && !units.is_empty();
    if sm["passed"].as_bool() != Some(passed) { issues.push(report_issue("$.summary.passed", &format!("summary.passed={} 与重算 {passed} 不一致（任一 mismatch/missing/unknown 都不得 passed）", sm["passed"]))); }
    let mis = report["mismatches"].as_array().cloned().unwrap_or_default();
    if mis.len() as i64 != mismatched { issues.push(report_issue("$.mismatches", &format!("mismatches 条数 {} 与 observations 中 mismatch 数 {mismatched} 不一致", mis.len()))); }
    let mut mis_keys: BTreeSet<String> = BTreeSet::new();
    for (mi, m) in mis.iter().enumerate() {
        let key = format!("{}|{}|{}", m["unit_id"].as_str().unwrap_or(""), m["form"].as_str().unwrap_or(""), m["path"].as_str().unwrap_or(""));
        if !obs_mismatch_keys.contains(&key) { issues.push(report_issue(&format!("$.mismatches[{mi}]"), "mismatch 条目在 units[].observations 中找不到同 unit/form/path 的 mismatch 观察")); }
        mis_keys.insert(key);
    }
    for k in &obs_mismatch_keys { if !mis_keys.contains(k) { issues.push(report_issue("$.mismatches", &format!("observations 中的 mismatch {k} 未出现在 mismatches[]"))); } }
    issues
}

fn stale_reason(msg: &str) -> Value { json!({"code": "NF-CONS-036", "path": "$.report_digest", "message": msg, "fix": fix_of("NF-CONS-036"), "unit_id": Value::Null}) }

fn current_against(root: &Path, report: &Value) -> (Option<bool>, Vec<Value>) {
    let policy_id = report["policy_id"].as_str().unwrap_or("");
    if !valid_policy_id(policy_id) { return (Some(false), vec![stale_reason("report.policy_id 非法，无法定位当前 policy")]); }
    let pp = root.join(POLICY_DIR).join(format!("{policy_id}.json"));
    let Some(policy) = read_json(&pp) else { return (Some(false), vec![stale_reason(&format!("当前 policy {policy_id} 已不存在或被移除（旧报告不冒充当前）"))]); };
    let mut arts: BTreeMap<String, String> = BTreeMap::new();
    for inp in report["inputs"].as_array().cloned().unwrap_or_default() {
        let form = inp["form"].as_str().unwrap_or("");
        if form == "cards" || form == "qa" {
            let id = inp["id"].as_str().unwrap_or("");
            if !id.is_empty() { arts.insert(form.to_string(), id.to_string()); }
        }
    }
    match compute_report(root, &policy, &arts) {
        Ok(fresh) => {
            if fresh["report_digest"].as_str() == report["report_digest"].as_str() { (Some(true), Vec::new()) }
            else {
                (Some(false), vec![stale_reason(&format!("当前复核 report_digest={} 与报告 {} 不同（policy/inputs/source 已变）；旧报告仍可验完整性但不冒充当前", fresh["report_digest"].as_str().unwrap_or(""), report["report_digest"].as_str().unwrap_or("")))])
            }
        }
        Err(e) => (Some(false), vec![stale_reason(&format!("当前无法复核（{} {}）：{}", e.code, e.path.clone().unwrap_or_default(), e.message))]),
    }
}

fn verify_report_value(root: Option<&Path>, report: &Value) -> Value {
    let issues = report_integrity_issues(report);
    let valid = issues.is_empty();
    let recomputed = report_digest_of(report).ok();
    let (current, stale) = if valid {
        match root { Some(r) => current_against(r, report), None => (None, Vec::new()) }
    } else { (None, Vec::new()) };
    json!({
        "schema": "nf-consistency-report-verify/1", "valid": valid, "error_count": issues.len(), "issues": issues,
        "report_id": report.get("id").cloned().unwrap_or(Value::Null),
        "report_digest": report.get("report_digest").cloned().unwrap_or(Value::Null),
        "recomputed_digest": recomputed,
        "current": current, "stale": current == Some(false), "stale_reasons": stale,
    })
}

// ============================================================ ops: policy

pub fn consistency_policy_list_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let dir = root.join(POLICY_DIR);
    let mut files: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) { for e in rd.flatten() { let p = e.path(); if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") { files.push(p); } } }
    files.sort();
    let mut policies: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for p in files {
        let id = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
        if !valid_policy_id(&id) { invalid.push(json!({"id": id, "code": "NF-CONS-012", "message": "policy 文件名 id 非法"})); continue; }
        match read_json(&p) {
            None => invalid.push(json!({"id": id, "code": "NF-CONS-002", "message": "policy 文件不是合法 JSON"})),
            Some(pol) => {
                let is = policy_issues(Some(&root), &pol);
                policies.push(json!({"id": id, "version": pol["version"], "title": pol["title"], "policy_digest": pol["policy_digest"],
                    "source_graph": pol["source_graph"], "units_count": pol["units"].as_array().map(|a| a.len()).unwrap_or(0),
                    "valid": is.is_empty(), "issues_count": is.len(), "path": format!("{POLICY_DIR}/{id}.json")}));
            }
        }
    }
    Ok((0, json!({"schema": "nf-consistency-policy-list/1", "root": root.to_string_lossy(), "policies": policies, "count": policies.len(), "invalid": invalid})))
}

pub fn consistency_policy_show_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let id = req_str(req, "id")?.to_string();
    if !valid_policy_id(&id) { return Err(err_at("NF-CONS-012", "$.id", format!("policy id 非法：{id:?}（允许 [a-z][a-z0-9_]{{0,63}}）"))); }
    let path = root.join(POLICY_DIR).join(format!("{id}.json"));
    let Some(policy) = read_json(&path) else { return Err(err_at("NF-CONS-003", "$.id", format!("policy 不存在：{id}（{POLICY_DIR}/{id}.json）"))); };
    let issues = policy_issues(Some(&root), &policy);
    Ok((0, json!({"schema": "nf-consistency-policy-show/1", "found": true, "id": id, "valid": issues.is_empty(), "error_count": issues.len(),
        "issues": issues, "policy": policy, "policy_digest": policy["policy_digest"], "path": format!("{POLICY_DIR}/{id}.json")})))
}

pub fn consistency_policy_validate_op(req: &Value) -> OpOutcome {
    let root = opt_root(req);
    let policy = req.get("policy").cloned().filter(|p| p.is_object()).ok_or_else(|| err_at("NF-CONS-001", "$.policy", "缺 policy（nf-consistency-policy/1 对象）"))?;
    let issues = policy_issues(root.as_deref(), &policy);
    let valid = issues.is_empty();
    Ok((0, json!({"schema": "nf-consistency-policy-validate/1", "valid": valid, "error_count": issues.len(), "issues": issues,
        "policy_id": policy.get("id").cloned().unwrap_or(Value::Null), "policy_digest": policy.get("policy_digest").cloned().unwrap_or(Value::Null),
        "unit_count": policy["units"].as_array().map(|a| a.len()).unwrap_or(0)})))
}

pub fn consistency_policy_save_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let policy = req.get("policy").cloned().filter(|p| p.is_object()).ok_or_else(|| err_at("NF-CONS-001", "$.policy", "缺 policy（nf-consistency-policy/1 对象）"))?;
    require_confirm(req)?;
    let id = policy["id"].as_str().unwrap_or("").to_string();
    if !valid_policy_id(&id) { return Err(err_at("NF-CONS-012", "$.policy.id", format!("policy id 非法：{id:?}（允许 [a-z][a-z0-9_]{{0,63}}）"))); }
    let issues = policy_issues(Some(&root), &policy);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-CONS-002")
            .with_message(format!("policy 校验不过：{}: {}（共 {} 条；用 nf consistency policy validate 查看全部）", issues[0]["path"].as_str().unwrap_or("$"), issues[0]["message"].as_str().unwrap_or(""), issues.len()))
            .at(issues[0]["path"].as_str().unwrap_or("$")));
    }
    let at = at_of(req);
    let by = by_of(req);
    let replace = opt_bool(req, "replace")?;
    let path = root.join(POLICY_DIR).join(format!("{id}.json"));
    let calc = policy_digest_of(&policy)?;
    let existed = path.is_file();
    if let Some(existing) = read_json(&path) {
        if existing["policy_digest"].as_str() == Some(calc.as_str()) {
            return Ok((0, json!({"schema": "nf-consistency-policy-save/1", "ok": true, "already": true, "replaced": false,
                "policy_id": id, "policy_digest": calc, "path": format!("{POLICY_DIR}/{id}.json"), "policy": existing, "at": at, "by": by})));
        }
        if !replace {
            return Err(err_at("NF-CONS-010", "$.policy.id", format!("policy {id} 已存在且内容不同（旧 digest {}，新 digest {calc}）：提高 version 或显式 replace=true 覆盖（不静默覆盖旧声明）", existing["policy_digest"].as_str().unwrap_or(""))));
        }
    }
    let mut saved = policy.clone();
    if let Some(o) = saved.as_object_mut() {
        if !o.contains_key("created_at") { o.insert("created_at".to_string(), json!(at)); }
        o.insert("updated_at".to_string(), json!(at));
        o.insert("by".to_string(), json!(by));
    }
    write_replace(&path, &pretty(&saved))?;
    Ok((0, json!({"schema": "nf-consistency-policy-save/1", "ok": true, "already": false, "replaced": existed,
        "policy_id": id, "policy_digest": calc, "path": format!("{POLICY_DIR}/{id}.json"), "policy": saved, "at": at, "by": by})))
}

// ============================================================ ops: check

pub fn consistency_check_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let policy_id = req_str(req, "policy_id")?.to_string();
    if !valid_policy_id(&policy_id) { return Err(err_at("NF-CONS-012", "$.policy_id", format!("policy id 非法：{policy_id:?}"))); }
    let pp = root.join(POLICY_DIR).join(format!("{policy_id}.json"));
    let Some(policy) = read_json(&pp) else { return Err(err_at("NF-CONS-003", "$.policy_id", format!("policy 不存在：{policy_id}（{POLICY_DIR}/{policy_id}.json）"))); };
    let req_arts = requested_artifacts(req)?;
    let gid = policy["source_graph"]["id"].as_str().unwrap_or("");
    let _ = load_graph(&root, gid)?;
    let issues = policy_issues(Some(&root), &policy);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-CONS-002")
            .with_message(format!("policy 校验不过：{}: {}（共 {} 条；先 nf consistency policy validate）", issues[0]["path"].as_str().unwrap_or("$"), issues[0]["message"].as_str().unwrap_or(""), issues.len()))
            .at(issues[0]["path"].as_str().unwrap_or("$")));
    }
    let report = compute_report(&root, &policy, &req_arts)?;
    Ok((0, report))
}

// ============================================================ ops: reports

pub fn consistency_report_list_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let dir = root.join(REPORT_DIR);
    let mut files: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) { for e in rd.flatten() { let p = e.path(); if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") { files.push(p); } } }
    files.sort();
    let mut reports: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for p in files {
        let id = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
        if !valid_report_id(&id) { invalid.push(json!({"id": id, "code": "NF-CONS-012", "message": "report 文件名 id 非法"})); continue; }
        let Some(r) = read_json(&p) else { invalid.push(json!({"id": id, "code": "NF-CONS-007", "message": "report 文件不是合法 JSON"})); continue; };
        let is = report_integrity_issues(&r);
        reports.push(json!({"id": id, "policy_id": r["policy_id"], "policy_version": r["policy_version"], "policy_digest": r["policy_digest"],
            "report_digest": r["report_digest"], "summary": r["summary"], "created_at": r["created_at"], "by": r["by"],
            "valid": is.is_empty(), "issues_count": is.len(), "path": format!("{REPORT_DIR}/{id}.json")}));
    }
    Ok((0, json!({"schema": "nf-consistency-report-list/1", "root": root.to_string_lossy(), "reports": reports, "count": reports.len(), "invalid": invalid})))
}

pub fn consistency_report_show_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let id = req_str(req, "id")?.to_string();
    if !valid_report_id(&id) { return Err(err_at("NF-CONS-012", "$.id", format!("report id 非法：{id:?}（应为 cr_<16 位小写字母数字>）"))); }
    let path = root.join(REPORT_DIR).join(format!("{id}.json"));
    if !path.is_file() { return Err(err_at("NF-CONS-008", "$.id", format!("report 不存在：{id}（{REPORT_DIR}/{id}.json；用 nf consistency list 查看）"))); }
    let Some(report) = read_json(&path) else {
        let issue = report_issue("$", "report 文件不是合法 JSON");
        return Ok((0, json!({"schema": "nf-consistency-report-show/1", "found": true, "id": id, "report": Value::Null, "valid": false,
            "error_count": 1, "issues": [issue], "current": false, "stale": true, "stale_reasons": [], "path": format!("{REPORT_DIR}/{id}.json")})));
    };
    let issues = report_integrity_issues(&report);
    let valid = issues.is_empty();
    let (current, stale) = if valid { current_against(&root, &report) } else { (None, Vec::new()) };
    Ok((0, json!({"schema": "nf-consistency-report-show/1", "found": true, "id": id, "report": report, "valid": valid,
        "error_count": issues.len(), "issues": issues, "current": current, "stale": current == Some(false), "stale_reasons": stale,
        "path": format!("{REPORT_DIR}/{id}.json")})))
}

pub fn consistency_report_verify_op(req: &Value) -> OpOutcome {
    let root = opt_root(req);
    if let Some(report) = req.get("report").filter(|r| r.is_object()) {
        return Ok((0, verify_report_value(root.as_deref(), report)));
    }
    let id = req_str(req, "id")?.to_string();
    if !valid_report_id(&id) { return Err(err_at("NF-CONS-012", "$.id", format!("report id 非法：{id:?}（应为 cr_<16 位小写字母数字>）"))); }
    let root = match root { Some(r) => r, None => return Err(err_at("NF-CONS-001", "$.root", "缺 root（按 id 读已保存 report 时需要数据根路径）")) };
    let path = root.join(REPORT_DIR).join(format!("{id}.json"));
    if !path.is_file() { return Err(err_at("NF-CONS-008", "$.id", format!("report 不存在：{id}（{REPORT_DIR}/{id}.json）"))); }
    let Some(report) = read_json(&path) else {
        let issue = report_issue("$", "report 文件不是合法 JSON");
        return Ok((0, json!({"schema": "nf-consistency-report-verify/1", "valid": false, "error_count": 1, "issues": [issue],
            "report_id": id, "report_digest": Value::Null, "recomputed_digest": Value::Null, "current": false, "stale": true, "stale_reasons": []})));
    };
    Ok((0, verify_report_value(Some(&root), &report)))
}

pub fn consistency_report_save_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let report = req.get("report").cloned().filter(|r| r.is_object()).ok_or_else(|| err_at("NF-CONS-001", "$.report", "缺 report（nf-consistency-report/1 对象）"))?;
    require_confirm(req)?;
    let issues = report_integrity_issues(&report);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-CONS-007")
            .with_message(format!("report 非法，拒绝落盘：{}: {}（共 {} 条；用 nf consistency verify 查看全部）", issues[0]["path"].as_str().unwrap_or("$"), issues[0]["message"].as_str().unwrap_or(""), issues.len()))
            .at(issues[0]["path"].as_str().unwrap_or("$")));
    }
    let id = report["id"].as_str().unwrap_or("").to_string();
    if !valid_report_id(&id) { return Err(err_at("NF-CONS-012", "$.report.id", format!("report id 非法：{id:?}"))); }
    let digest = report["report_digest"].as_str().unwrap_or("").to_string();
    let at = at_of(req);
    let by = by_of(req);
    let path = root.join(REPORT_DIR).join(format!("{id}.json"));
    if let Some(existing) = read_json(&path) {
        if existing["report_digest"].as_str() == Some(digest.as_str()) {
            return Ok((0, json!({"schema": "nf-consistency-report-save/1", "ok": true, "already": true, "report_id": id, "report_digest": digest,
                "path": format!("{REPORT_DIR}/{id}.json"), "report": existing, "at": at, "by": by})));
        }
        return Err(err_at("NF-CONS-011", "$.report.id", format!("report {id} 已存在且内容不同（旧 digest {}，新 digest {digest}）：报告不可变，不覆盖旧报告；重新 check 生成新 report", existing["report_digest"].as_str().unwrap_or(""))));
    }
    let mut saved = report.clone();
    if let Some(o) = saved.as_object_mut() { o.insert("created_at".to_string(), json!(at)); o.insert("by".to_string(), json!(by)); }
    write_replace(&path, &pretty(&saved))?;
    Ok((0, json!({"schema": "nf-consistency-report-save/1", "ok": true, "already": false, "report_id": id, "report_digest": digest,
        "path": format!("{REPORT_DIR}/{id}.json"), "report": saved, "at": at, "by": by})))
}
