//! V6-30 同源多形投影（nf-projection-graph/1 · nf-projection-impact/1 · nf-projection-operation/1）。
//! - 一个来源图：sources（point_unit / computed_number / quantity 的 typed ref，不复制正文）+ placements（form/unit/path → 同一 source_id/source_digest）。
//! - 读 op：projection-show / projection-list / projection-history / projection-impact / projection-validate（side_effect=none，免 consent）。
//! - 写 op：projection-create / projection-reproject / projection-tweak / projection-reset（fs_write + edit capability + consent=confirm）。
//! - projection_digest = sha256(canonical(graph 去掉 projection_digest 与 created_at/updated_at/by))：同 graph/source/tweak 可复算、跨时刻一致。
//! - render_digest = sha256(canonical({schema:nf-projection-render/1, source_id, source_digest, tweak, rendered}))：同源同 tweak 跨形态同 digest。
//! - impact 只比较 recorded source_digest 与 current source_digest；fresh 的 placement 文本/摘要不动；reproject 只改 affected，旧 projection 快照保留，失败零写入。
//! - tweak 是 placement 级本地展示修饰（prefix/suffix/label/emphasis），保留 source_id/source_digest/tweak_digest；reset 由该 placement 所钉 source 的历史版本还原 canonical 文本。
//! - 不重造 point/computed/quantity 本体：point 走 point_show_op，数字走 number_show_op；不改 V6-29 form registry 语义。

use crate::canonical::{canonical_bytes, sha256_hex};
use crate::error::{registry as code_registry, CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const ERROR_CODES: [&str; 16] = [
    "NF-PRJ-001", "NF-PRJ-002", "NF-PRJ-003", "NF-PRJ-004", "NF-PRJ-005", "NF-PRJ-006", "NF-PRJ-007", "NF-PRJ-008",
    "NF-PRJ-009", "NF-PRJ-010", "NF-PRJ-011", "NF-PRJ-012", "NF-PRJ-013", "NF-PRJ-014", "NF-PRJ-015", "NF-PRJ-016",
];

const GRAPH_SCHEMA: &str = "nf-projection-graph";
const IMPACT_SCHEMA: &str = "nf-projection-impact";
const OPERATION_SCHEMA: &str = "nf-projection-operation";
const GRAPH_VALUE: &str = "nf-projection-graph/1";
const IMPACT_VALUE: &str = "nf-projection-impact/1";
const OPERATION_VALUE: &str = "nf-projection-operation/1";
const PROJECTION_DIR: &str = "projections";
const HISTORY_DIR: &str = "projection-history";
const SOURCE_KINDS: [&str; 3] = ["point_unit", "computed_number", "quantity"];
const TWEAK_KEYS: [&str; 4] = ["prefix", "suffix", "label", "emphasis"];
const MAX_TEXT: usize = 8000;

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
    fs::create_dir_all(parent).map_err(|e| err("NF-PRJ-009", format!("创建目录失败：{}（{e}）", parent.display())))?;
    let tmp = parent.join(format!(".tmp-{}-{}", std::process::id(), SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0)));
    fs::write(&tmp, text.as_bytes()).map_err(|e| err("NF-PRJ-009", format!("写临时文件失败：{e}")))?;
    fs::rename(&tmp, path).map_err(|e| { let _ = fs::remove_file(&tmp); err("NF-PRJ-009", format!("落盘失败：{e}")) })
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(PathBuf::from(s.replace('\\', "/"))),
        _ => Err(err_at("NF-PRJ-001", "$.root", "缺 root（数据根路径，非空 string）")),
    }
}

fn req_str<'a>(req: &'a Value, key: &str) -> Result<&'a str, CoreError> {
    match req.get(key) {
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(s),
        _ => Err(err_at("NF-PRJ-001", &format!("$.{key}"), format!("缺 {key}（非空 string）"))),
    }
}

fn opt_str<'a>(req: &'a Value, key: &str) -> Result<Option<&'a str>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.as_str())),
        Some(_) => Err(err_at("NF-PRJ-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn opt_bool(req: &Value, key: &str) -> Result<bool, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(false),
        Some(Value::Bool(b)) => Ok(*b),
        Some(_) => Err(err_at("NF-PRJ-001", &format!("$.{key}"), format!("{key} 必须是 boolean"))),
    }
}

fn require_confirm(req: &Value) -> Result<(), CoreError> {
    if !opt_bool(req, "confirm")? { return Err(err_at("NF-PRJ-006", "$.confirm", "写操作需显式确认（CLI --confirm / MCP params._meta.consent=true）；无确认零副作用")); }
    Ok(())
}

fn at_of(req: &Value) -> String { opt_str(req, "at").ok().flatten().filter(|s| !s.is_empty()).map(|s| s.to_string()).unwrap_or_else(now_iso) }

fn by_of(req: &Value) -> String { opt_str(req, "by").ok().flatten().filter(|s| !s.trim().is_empty()).unwrap_or("local").to_string() }

fn valid_projection_id(id: &str) -> bool {
    if let Some(rest) = id.strip_prefix("proj_") { !rest.is_empty() && rest.len() <= 32 && rest.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit()) } else { false }
}

fn valid_ident(id: &str) -> bool {
    !id.is_empty() && id.len() <= 64 && { let mut cs = id.chars(); matches!(cs.next(), Some(c) if c.is_ascii_alphabetic() || c == '_') && cs.all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-') }
}

fn valid_source_ref(id: &str) -> bool {
    !id.is_empty() && id.len() <= 128 && id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}

fn valid_rule_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 32 && { let mut cs = id.chars(); matches!(cs.next(), Some(c) if c.is_ascii_alphabetic() || c == '_') && cs.all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-') }
}

// ============================================================ rendering

fn apply_tweak(base: &str, tweak: &Value) -> String {
    let core = match tweak.get("emphasis").and_then(Value::as_str) {
        Some("strong") => format!("**{base}**"),
        Some("em") => format!("*{base}*"),
        _ => base.to_string(),
    };
    let mut out = String::new();
    if let Some(l) = tweak.get("label").and_then(Value::as_str) { out.push_str(l); out.push('：'); }
    if let Some(p) = tweak.get("prefix").and_then(Value::as_str) { out.push_str(p); }
    out.push_str(&core);
    if let Some(s) = tweak.get("suffix").and_then(Value::as_str) { out.push_str(s); }
    out
}

fn tweak_digest_of(tweak: &Value) -> Result<Value, CoreError> {
    if !tweak.is_object() { return Ok(Value::Null); }
    let d = sha256_hex(&canonical_bytes(&json!({"schema": "nf-projection-tweak/1", "tweak": tweak}))?);
    Ok(json!(d))
}

pub(crate) fn render_digest_of(source_id: &str, source_digest: &str, tweak: &Value, rendered: &str) -> Result<String, CoreError> {
    Ok(sha256_hex(&canonical_bytes(&json!({"schema": "nf-projection-render/1", "source_id": source_id, "source_digest": source_digest, "tweak": tweak, "rendered": rendered}))?))
}

fn validate_tweak(tweak: &Value) -> Result<Value, CoreError> {
    match tweak {
        Value::Null => Ok(Value::Null),
        Value::Object(m) => {
            if m.is_empty() { return Err(err_at("NF-PRJ-010", "$.tweak", "tweak 至少含 prefix/suffix/label/emphasis 之一；要清除微调用 projection-reset")); }
            let mut out = Map::new();
            for (k, v) in m {
                if !TWEAK_KEYS.contains(&k.as_str()) { return Err(err_at("NF-PRJ-010", &format!("$.tweak.{k}"), format!("tweak 字段 {k} 不允许（只允许 prefix/suffix/label/emphasis）"))); }
                match k.as_str() {
                    "emphasis" => {
                        if !matches!(v.as_str(), Some("strong") | Some("em")) { return Err(err_at("NF-PRJ-010", "$.tweak.emphasis", "emphasis 只能是 strong 或 em")); }
                        out.insert(k.clone(), v.clone());
                    }
                    "label" => {
                        let s = v.as_str().ok_or_else(|| err_at("NF-PRJ-010", "$.tweak.label", "label 必须是 string"))?;
                        if s.chars().count() > 80 { return Err(err_at("NF-PRJ-010", "$.tweak.label", "label 超过 80 字符")); }
                        if s.trim().is_empty() { return Err(err_at("NF-PRJ-010", "$.tweak.label", "label 不能为空")); }
                        out.insert(k.clone(), v.clone());
                    }
                    _ => {
                        let s = v.as_str().ok_or_else(|| err_at("NF-PRJ-010", &format!("$.tweak.{k}"), format!("{k} 必须是 string")))?;
                        if s.chars().count() > 200 { return Err(err_at("NF-PRJ-010", &format!("$.tweak.{k}"), format!("{k} 超过 200 字符"))); }
                        out.insert(k.clone(), v.clone());
                    }
                }
            }
            Ok(Value::Object(out))
        }
        _ => Err(err_at("NF-PRJ-010", "$.tweak", "tweak 必须是 object 或 null")),
    }
}

// ============================================================ digests

pub(crate) fn projection_digest_of(graph: &Value) -> Result<String, CoreError> {
    let mut c = graph.clone();
    if let Some(o) = c.as_object_mut() {
        for k in ["projection_digest", "created_at", "updated_at", "by"] { o.remove(k); }
    }
    Ok(sha256_hex(&canonical_bytes(&c)?))
}

// ============================================================ source resolution

pub(crate) struct Resolved { pub(crate) kind: String, pub(crate) ref_id: String, pub(crate) version: i64, pub(crate) digest: String, pub(crate) text: String, pub(crate) link: Value, pub(crate) stale: bool, pub(crate) fields: BTreeMap<String, String> }

fn resolve_point(root: &Path, ref_id: &str, want: Option<&str>, path: &str) -> Result<Resolved, CoreError> {
    if !valid_source_ref(ref_id) { return Err(err_at("NF-PRJ-003", path, format!("point_unit ref 非法：{ref_id:?}"))); }
    let root_s = root.to_string_lossy().to_string();
    let show = crate::point_unit::point_show_op(&json!({"root": root_s, "id": ref_id}))
        .map_err(|e| err_at("NF-PRJ-003", path, format!("point 源读取失败（{ref_id}）：{}", e.message)))?;
    let (_, out) = show;
    if out["found"].as_bool() != Some(true) { return Err(err_at("NF-PRJ-003", path, format!("point 源不存在：{ref_id}"))); }
    let head_digest = out["point"]["point_digest"].as_str().unwrap_or("").to_string();
    let head_ver = out["version"].as_i64().unwrap_or(0);
    let mut point = out["point"].clone();
    let mut ver = head_ver;
    let mut digest = head_digest.clone();
    let mut historical = false;
    let mut state = out["state"].clone();
    let mut out_issues = out["issues"].clone();
    if let Some(w) = want {
        if w != head_digest {
            let versions = out["versions"].as_array().cloned().unwrap_or_default();
            let hit = versions.iter().find(|v| v["point_digest"].as_str() == Some(w)).and_then(|v| v["version"].as_i64());
            let Some(v) = hit else { return Err(err_at("NF-PRJ-003", path, format!("point {ref_id} 不存在 digest {w} 的历史版本（无法还原 canonical 文本）"))); };
            let show2 = crate::point_unit::point_show_op(&json!({"root": root_s, "id": ref_id, "version": v}))
                .map_err(|e| err_at("NF-PRJ-003", path, format!("point 历史版本读取失败（{ref_id} v{v}）：{}", e.message)))?;
            let (_, out2) = show2;
            if out2["point"]["point_digest"].as_str() != Some(w) { return Err(err_at("NF-PRJ-003", path, format!("point {ref_id} v{v} 的 digest 与所钉 {w} 不一致"))); }
            point = out2["point"].clone();
            ver = v;
            digest = w.to_string();
            historical = true;
            state = json!("historical");
            out_issues = json!([]);
        }
    }
    if !historical && state.as_str() != Some("valid") {
        let first = out_issues.as_array().and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
        return Err(err_at("NF-PRJ-003", path, format!("point 源 {ref_id} 当前状态为 {}（来源/证据无效）：{}", state.as_str().unwrap_or("?"), first["message"].as_str().unwrap_or("见 point show 的 issues"))));
    }
    let text = point["statement"].as_str().unwrap_or("").to_string();
    if text.is_empty() { return Err(err_at("NF-PRJ-003", path, format!("point 源 {ref_id} 的 statement 为空"))); }
    let mut fields: BTreeMap<String, String> = BTreeMap::new();
    fields.insert("id".to_string(), ref_id.to_string());
    fields.insert("title".to_string(), point["title"].as_str().unwrap_or("").to_string());
    fields.insert("label".to_string(), point["labels"].as_array().and_then(|a| a.first()).and_then(Value::as_str).unwrap_or("").to_string());
    fields.insert("statement".to_string(), text.clone());
    fields.insert("version".to_string(), ver.max(1).to_string());
    let link = json!({"kind": "point_unit", "schema": point["schema"], "id": ref_id, "version": ver, "digest": digest,
        "path": format!("point-units/{ref_id}/v{ver}.json"), "state": state,
        "derived_from": point["derived_from"], "source": point["source"]});
    Ok(Resolved { kind: "point_unit".to_string(), ref_id: ref_id.to_string(), version: ver.max(1), digest, text, link, stale: false, fields })
}

fn num_show(root: &Path, ref_id: &str, path: &str) -> Result<Value, CoreError> {
    if !valid_source_ref(ref_id) { return Err(err_at("NF-PRJ-003", path, format!("数字源 ref 非法：{ref_id:?}"))); }
    let r = crate::computed_number::number_show_op(&json!({"root": root.to_string_lossy().to_string(), "id": ref_id}));
    match r {
        Ok((_, out)) => {
            if out["found"].as_bool() != Some(true) { return Err(err_at("NF-PRJ-003", path, format!("可复算数字源不存在：{ref_id}"))); }
            if out["issues"].as_array().map(|a| !a.is_empty()).unwrap_or(false) { return Err(err_at("NF-PRJ-003", path, format!("数字源 {ref_id} 节点非法/损坏（见 number show 的 issues）"))); }
            if out["node"].is_null() { return Err(err_at("NF-PRJ-003", path, format!("数字源 {ref_id} 节点为空"))); }
            Ok(out)
        }
        Err(e) => Err(err_at("NF-PRJ-003", path, format!("数字源读取失败（{ref_id}）：{}", e.message))),
    }
}

fn history_version(node: &Value, computed_digest: &str) -> i64 {
    node["history"].as_array().map(|a| a.iter().position(|h| h["computed_digest"].as_str() == Some(computed_digest)).map(|i| i as i64 + 1).unwrap_or(1)).unwrap_or(1)
}

fn resolve_computed(root: &Path, ref_id: &str, want: Option<&str>, path: &str) -> Result<Resolved, CoreError> {
    let out = num_show(root, ref_id, path)?;
    let node = out["node"].clone();
    let cur_digest = node["computed_digest"].as_str().unwrap_or("").to_string();
    if !is_hex64(&cur_digest) { return Err(err_at("NF-PRJ-003", path, format!("数字源 {ref_id} 的 computed_digest 非法"))); }
    let display = node["result"]["display"].as_str().unwrap_or("").to_string();
    let mut text = display;
    let mut version = history_version(&node, &cur_digest);
    let mut digest = cur_digest.clone();
    let mut historical = false;
    if let Some(w) = want {
        if w != cur_digest {
            let hit = node["history"].as_array().and_then(|a| a.iter().find(|h| h["computed_digest"].as_str() == Some(w))).cloned();
            let Some(h) = hit else { return Err(err_at("NF-PRJ-003", path, format!("数字源 {ref_id} 不存在 digest {w} 的历史版本"))); };
            text = h["display"].as_str().unwrap_or("").to_string();
            version = history_version(&node, w);
            digest = w.to_string();
            historical = true;
        }
    }
    if text.is_empty() { return Err(err_at("NF-PRJ-003", path, format!("数字源 {ref_id} 的 display 为空"))); }
    let stale = out["stale"].as_bool().unwrap_or(false);
    let mut fields: BTreeMap<String, String> = BTreeMap::new();
    fields.insert("id".to_string(), ref_id.to_string());
    let value_s = match &node["result"]["value"] { Value::String(s) => s.clone(), Value::Null => String::new(), other => other.to_string() };
    fields.insert("value".to_string(), value_s);
    fields.insert("display".to_string(), text.clone());
    fields.insert("unit".to_string(), node["result"]["unit"].as_str().unwrap_or("").to_string());
    let link = json!({"kind": "computed_number", "schema": node["schema"], "id": ref_id, "version": version, "digest": digest,
        "path": format!("computed-numbers/{ref_id}.json"), "value": node["result"]["value"], "display": text,
        "formula_text": node["formula_text"], "value_digest": node["value_digest"], "computed_digest": node["computed_digest"],
        "dataset_id": node["dataset_id"], "dataset_digest": node["dataset_digest"], "stale": stale, "historical": historical});
    Ok(Resolved { kind: "computed_number".to_string(), ref_id: ref_id.to_string(), version: version.max(1), digest, text, link, stale, fields })
}

fn resolve_quantity(root: &Path, ref_id: &str, want: Option<&str>, path: &str) -> Result<Resolved, CoreError> {
    let out = num_show(root, ref_id, path)?;
    let node = out["node"].clone();
    let q = node.get("quantity").cloned().unwrap_or(Value::Null);
    if !q.is_object() { return Err(err_at("NF-PRJ-003", path, format!("quantity 源 {ref_id} 没有内嵌 nf-quantity 节点（该数字未配置 formula.quantity）"))); }
    let cur_digest = q["display_digest"].as_str().unwrap_or("").to_string();
    if !is_hex64(&cur_digest) { return Err(err_at("NF-PRJ-003", path, format!("quantity 源 {ref_id} 缺 display_digest"))); }
    let mut text = q["display"].as_str().unwrap_or("").to_string();
    let mut digest = cur_digest.clone();
    let mut version = history_version(&node, node["computed_digest"].as_str().unwrap_or(""));
    let mut historical = false;
    if let Some(w) = want {
        if w != cur_digest {
            let dir = root.join("computed-number-traces");
            let prefix = format!("{ref_id}-");
            let mut found: Option<(String, String, i64)> = None;
            if let Ok(rd) = fs::read_dir(&dir) {
                let mut files: Vec<PathBuf> = rd.flatten().map(|e| e.path()).filter(|p| p.is_file()).collect();
                files.sort();
                for p in files {
                    let name = p.file_name().and_then(|x| x.to_str()).unwrap_or("");
                    if !name.starts_with(&prefix) { continue; }
                    let Some(t) = read_json(&p) else { continue; };
                    if t["quantity"]["display_digest"].as_str() == Some(w) {
                        let cd = t["computed_digest"].as_str().unwrap_or("").to_string();
                        let d = t["quantity"]["display"].as_str().unwrap_or("").to_string();
                        found = Some((d, cd.clone(), history_version(&node, &cd)));
                        break;
                    }
                }
            }
            let Some((d, _cd, v)) = found else { return Err(err_at("NF-PRJ-003", path, format!("quantity 源 {ref_id} 不存在 digest {w} 的历史 trace（无法还原 canonical 文本）"))); };
            text = d; digest = w.to_string(); version = v; historical = true;
        }
    }
    if text.is_empty() { return Err(err_at("NF-PRJ-003", path, format!("quantity 源 {ref_id} 的 display 为空"))); }
    let mut fields: BTreeMap<String, String> = BTreeMap::new();
    fields.insert("value".to_string(), q["value"].as_str().unwrap_or("").to_string());
    fields.insert("display".to_string(), text.clone());
    fields.insert("unit".to_string(), q["unit"].as_str().unwrap_or("").to_string());
    fields.insert("locale".to_string(), q["locale"].as_str().unwrap_or("").to_string());
    let link = json!({"kind": "quantity", "id": ref_id, "version": version, "digest": digest, "path": format!("computed-numbers/{ref_id}.json#quantity"),
        "display": text, "value_digest": q["value_digest"], "display_digest": q["display_digest"], "quantity_id": q["id"],
        "dimension": q["dimension"], "stale": out["stale"], "historical": historical});
    Ok(Resolved { kind: "quantity".to_string(), ref_id: ref_id.to_string(), version: version.max(1), digest, text, link, stale: out["stale"].as_bool().unwrap_or(false), fields })
}

pub(crate) fn resolve_source(root: &Path, src: &Value, want: Option<&str>, path: &str) -> Result<Resolved, CoreError> {
    let kind = src["kind"].as_str().unwrap_or("");
    let ref_id = src["ref"].as_str().unwrap_or("");
    match kind {
        "point_unit" => resolve_point(root, ref_id, want, path),
        "computed_number" => resolve_computed(root, ref_id, want, path),
        "quantity" => resolve_quantity(root, ref_id, want, path),
        _ => Err(err_at("NF-PRJ-012", path, format!("不支持的 source kind {kind:?}（允许 point_unit/computed_number/quantity）"))),
    }
}

// ============================================================ graph validation

fn graph_validate_semantic(root: Option<&Path>, graph: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    for si in validate(GRAPH_SCHEMA, graph) {
        issues.push(issue("NF-PRJ-002", &si.path, &si.message));
    }
    let sources = graph["sources"].as_array().cloned().unwrap_or_default();
    let placements = graph["placements"].as_array().cloned().unwrap_or_default();
    let form_ids: Vec<String> = graph["delivery_form_ids"].as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
    let reg = crate::delivery_form::build_registry(root);
    let forms = reg["forms"].as_array().cloned().unwrap_or_default();
    let conflicts = reg["conflicts"].as_array().cloned().unwrap_or_default();
    let find_form = |id: &str| -> Option<Value> { forms.iter().find(|f| f["id"].as_str() == Some(id)).cloned() };
    for (i, fid) in form_ids.iter().enumerate() {
        if find_form(fid).is_none() {
            let conflicted = conflicts.iter().any(|c| c["id"].as_str() == Some(fid.as_str()));
            let msg = if conflicted { format!("delivery_form_ids[{i}]={fid:?} 处于注册表冲突状态，不可用于投影") } else { format!("delivery_form_ids[{i}]={fid:?} 未在交付形态注册表登记（未注册 form 不可投影）") };
            issues.push(issue("NF-PRJ-004", &format!("$.delivery_form_ids[{i}]"), &msg));
        }
    }
    let mut sids: BTreeMap<String, ()> = BTreeMap::new();
    let mut source_kinds: BTreeMap<String, String> = BTreeMap::new();
    for (i, s) in sources.iter().enumerate() {
        let sid = s["id"].as_str().unwrap_or("");
        if !valid_ident(sid) { issues.push(issue("NF-PRJ-002", &format!("$.sources[{i}].id"), &format!("source id 非法：{sid:?}（字母/下划线开头，≤64，字母数字_-）"))); }
        if sids.insert(sid.to_string(), ()).is_some() { issues.push(issue("NF-PRJ-002", &format!("$.sources[{i}].id"), &format!("source id 重复：{sid}"))); }
        let kind = s["kind"].as_str().unwrap_or("");
        if !SOURCE_KINDS.contains(&kind) { issues.push(issue("NF-PRJ-012", &format!("$.sources[{i}].kind"), &format!("不支持的 source kind：{kind:?}"))); }
        source_kinds.insert(sid.to_string(), kind.to_string());
        if let Some(root) = root {
            if SOURCE_KINDS.contains(&kind) {
                if let Err(e) = resolve_source(root, s, None, &format!("$.sources[{i}].ref")) {
                    issues.push(issue(&e.code, e.path.as_deref().unwrap_or(&format!("$.sources[{i}].ref")), &e.message));
                }
            }
        }
    }
    let mut pids: BTreeMap<String, ()> = BTreeMap::new();
    let mut locs: BTreeMap<String, ()> = BTreeMap::new();
    for (i, p) in placements.iter().enumerate() {
        let pid = p["id"].as_str().unwrap_or("");
        if !valid_ident(pid) { issues.push(issue("NF-PRJ-002", &format!("$.placements[{i}].id"), &format!("placement id 非法：{pid:?}"))); }
        if pids.insert(pid.to_string(), ()).is_some() { issues.push(issue("NF-PRJ-002", &format!("$.placements[{i}].id"), &format!("placement id 重复：{pid}"))); }
        let sid = p["source_id"].as_str().unwrap_or("");
        if !sids.contains_key(sid) { issues.push(issue("NF-PRJ-002", &format!("$.placements[{i}].source_id"), &format!("孤儿 placement {pid}：source_id {sid:?} 不存在于 sources"))); }
        let form = p["form"].as_str().unwrap_or("");
        let unit = p["unit_id"].as_str().unwrap_or("");
        let fopt = find_form(form);
        if !form_ids.iter().any(|x| x == form) { issues.push(issue("NF-PRJ-004", &format!("$.placements[{i}].form"), &format!("placement {pid} 的 form {form:?} 不在 graph.delivery_form_ids"))); }
        match fopt {
            None => issues.push(issue("NF-PRJ-004", &format!("$.placements[{i}].form"), &format!("placement {pid} 的 form {form:?} 未注册（form 未注册/冲突不可投影）"))),
            Some(f) => {
                let known = f["units"].as_array().map(|a| a.iter().any(|u| u["id"].as_str() == Some(unit))).unwrap_or(false);
                if !known { issues.push(issue("NF-PRJ-004", &format!("$.placements[{i}].unit_id"), &format!("placement {pid} 的 unit_id {unit:?} 不属于 form {form:?} 的 units"))); }
            }
        }
        let path = p["path"].as_str().unwrap_or("");
        if path.chars().any(|c| c.is_whitespace()) || path.chars().count() > 200 { issues.push(issue("NF-PRJ-002", &format!("$.placements[{i}].path"), &format!("placement {pid} 的 path 非法（≤200 且不含空白）"))); }
        let loc = format!("{form}|{unit}|{path}");
        if locs.insert(loc, ()).is_some() { issues.push(issue("NF-PRJ-002", &format!("$.placements[{i}].path"), &format!("placement {pid} 的 form/unit_id/path 定位不唯一（{form}/{unit}/{path}）"))); }
        let tweak = p.get("tweak").cloned().unwrap_or(Value::Null);
        if let Err(e) = validate_tweak(&tweak) { issues.push(issue(&e.code, e.path.as_deref().unwrap_or("$.tweak"), &e.message)); }
        if let Some(t) = p.get("template").and_then(Value::as_str) {
            if let Some(kind) = source_kinds.get(sid) {
                for (code, msg) in crate::projection_spec::template_problems(kind, t) {
                    issues.push(issue(code, &format!("$.placements[{i}].template"), &msg));
                }
            }
        }
    }
    if let Some(d) = graph["projection_digest"].as_str() {
        if let Ok(calc) = projection_digest_of(graph) { if calc != d { issues.push(issue("NF-PRJ-015", "$.projection_digest", &format!("projection_digest 复算不符（声明 {d}，复算 {calc}）"))); } }
    }
    issues
}

// ============================================================ store

fn projections_dir(root: &Path) -> PathBuf { root.join(PROJECTION_DIR) }
fn graph_path(root: &Path, id: &str) -> PathBuf { projections_dir(root).join(format!("{id}.json")) }
fn history_dir(root: &Path, id: &str) -> PathBuf { root.join(HISTORY_DIR).join(id) }
fn history_path(root: &Path, id: &str, digest: &str) -> PathBuf { history_dir(root, id).join(format!("{digest}.json")) }

fn load_graph(root: &Path, id: &str) -> Result<Value, CoreError> {
    if !valid_projection_id(id) { return Err(err_at("NF-PRJ-005", "$.id", format!("projection graph id 非法：{id:?}（应为 proj_<小写字母数字>）"))); }
    let p = graph_path(root, id);
    let Some(g) = read_json(&p) else { return Err(err("NF-PRJ-005", format!("projection graph 不存在：{id}（path={PROJECTION_DIR}/{id}.json）"))); };
    let si = validate(GRAPH_SCHEMA, &g);
    if !si.is_empty() { return Err(err("NF-PRJ-015", format!("projection graph {id} 未过 schema：{}（{}）", si[0].message, si[0].path))); }
    if g["id"].as_str() != Some(id) { return Err(err("NF-PRJ-015", format!("projection graph 文件 id 与路径不一致：{id}"))); }
    let calc = projection_digest_of(&g)?;
    if g["projection_digest"].as_str() != Some(calc.as_str()) { return Err(err("NF-PRJ-015", format!("projection graph {id} 的 projection_digest 与内容复算不符（被改/损坏）"))); }
    Ok(g)
}

/// V6-31 卡片投影只读入口：复用 load_graph 的 schema/id/projection_digest 校验，不做 evaluate/来源解析（卡片侧逐步解析 point）。
pub fn load_graph_for_projection(root: &Path, id: &str) -> Result<Value, CoreError> { load_graph(root, id) }

fn list_history(root: &Path, id: &str) -> Vec<Value> {
    let mut out: Vec<(String, Value)> = Vec::new();
    if let Ok(rd) = fs::read_dir(history_dir(root, id)) {
        for e in rd.flatten() {
            let p = e.path();
            if !p.is_file() { continue; }
            let name = p.file_name().and_then(|x| x.to_str()).unwrap_or("");
            if let Some(d) = name.strip_suffix(".json") {
                if !is_hex64(d) { continue; }
                let g = read_json(&p).unwrap_or(Value::Null);
                out.push((d.to_string(), json!({"digest": d, "projection_digest": g["projection_digest"], "updated_at": g["updated_at"], "path": format!("{HISTORY_DIR}/{id}/{d}.json")})));
            }
        }
    }
    out.sort_by(|a, b| a.0.cmp(&b.0));
    out.into_iter().map(|x| x.1).collect()
}

fn snapshot_history(root: &Path, graph: &Value) -> Result<Value, CoreError> {
    let id = graph["id"].as_str().unwrap_or("");
    let digest = graph["projection_digest"].as_str().unwrap_or("");
    let p = history_path(root, id, digest);
    if !p.is_file() { write_replace(&p, &pretty(graph))?; }
    Ok(json!({"digest": digest, "path": format!("{HISTORY_DIR}/{id}/{digest}.json")}))
}

struct LockGuard { p: PathBuf }
impl Drop for LockGuard { fn drop(&mut self) { let _ = fs::remove_file(&self.p); } }

/// 进程间互斥：同一 projection 的写操作串行化（create_new 锁文件；持锁后重新 load_graph 以看到最新 projection_digest）。
fn acquire_lock(root: &Path, id: &str) -> Result<LockGuard, CoreError> {
    let dir = history_dir(root, id);
    fs::create_dir_all(&dir).map_err(|e| err("NF-PRJ-009", format!("创建锁目录失败：{e}")))?;
    let p = dir.join(".lock");
    for _ in 0..250 {
        match fs::OpenOptions::new().write(true).create_new(true).open(&p) {
            Ok(mut f) => { let _ = std::io::Write::write_all(&mut f, format!("{}", std::process::id()).as_bytes()); return Ok(LockGuard { p }); }
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => { std::thread::sleep(std::time::Duration::from_millis(10)); }
            Err(e) => return Err(err("NF-PRJ-009", format!("获取 projection 写锁失败：{e}"))),
        }
    }
    Err(err("NF-PRJ-007", format!("projection {id} 正被另一个写操作占用（并发写锁）；稍后重试并用 projection show 读当前 projection_digest")))
}
// ============================================================ evaluation (impact)

struct SourceEval { current: Option<Resolved>, error: Option<CoreError> }

fn eval_sources(root: &Path, graph: &Value) -> (BTreeMap<String, SourceEval>, Vec<Value>) {
    let mut map = BTreeMap::new();
    let mut issues: Vec<Value> = Vec::new();
    for (i, s) in graph["sources"].as_array().map(|a| a.as_slice()).unwrap_or(&[]).iter().enumerate() {
        let sid = s["id"].as_str().unwrap_or("").to_string();
        match resolve_source(root, s, None, &format!("$.sources[{i}].ref")) {
            Ok(r) => { map.insert(sid, SourceEval { current: Some(r), error: None }); }
            Err(e) => {
                issues.push(issue(&e.code, e.path.as_deref().unwrap_or(&format!("$.sources[{i}].ref")), &e.message));
                map.insert(sid, SourceEval { current: None, error: Some(e) });
            }
        }
    }
    (map, issues)
}

struct Eval { sources: BTreeMap<String, SourceEval>, impact: Value, expected: BTreeMap<String, (String, String)>, issues: Vec<Value> }

fn evaluate(root: &Path, graph: &Value) -> Result<Eval, CoreError> {
    let gid = graph["id"].as_str().unwrap_or("").to_string();
    let (src_eval, mut issues) = eval_sources(root, graph);
    let mut changed_sources: Vec<Value> = Vec::new();
    for s in graph["sources"].as_array().cloned().unwrap_or_default() {
        let sid = s["id"].as_str().unwrap_or("").to_string();
        let old_d = s["source_digest"].as_str().unwrap_or("").to_string();
        if let Some(ev) = src_eval.get(&sid) {
            if let Some(cur) = &ev.current {
                if cur.digest != old_d {
                    let mut cs = json!({"id": sid, "kind": cur.kind, "ref": cur.ref_id, "old_digest": old_d, "new_digest": cur.digest,
                        "old_version": s["version"], "new_version": cur.version, "stale": cur.stale});
                    if let Some(n) = cs.as_object_mut() { n.insert("affected_count".to_string(), json!(0)); }
                    changed_sources.push(cs);
                }
            }
        }
    }
    let mut affected: Vec<Value> = Vec::new();
    let mut expected: BTreeMap<String, (String, String)> = BTreeMap::new();
    let mut fresh = 0i64;
    let mut fresh_tweaked = 0i64;
    let mut affected_tweaked = 0i64;
    let mut source_errors = 0i64;
    let mut invalid = 0i64;
    for (i, p) in graph["placements"].as_array().cloned().unwrap_or_default().iter().enumerate() {
        let pid = p["id"].as_str().unwrap_or("").to_string();
        let sid = p["source_id"].as_str().unwrap_or("").to_string();
        let tweak = p.get("tweak").cloned().unwrap_or(Value::Null);
        let tweaked = tweak.is_object();
        let recorded = p["source_digest"].as_str().unwrap_or("").to_string();
        let rec_render_digest = p["render_digest"].as_str().unwrap_or("").to_string();
        let rec_rendered = p["rendered"].as_str().unwrap_or("").to_string();
        let ev = src_eval.get(&sid);
        let cur = ev.and_then(|x| x.current.as_ref());
        let Some(cur) = cur else {
            source_errors += 1;
            issues.push(issue("NF-PRJ-003", &format!("$.placements[{i}].source_id"), &format!("placement {pid} 的 source {sid} 当前不可解析（坏 source），不能判 fresh/affected")));
            continue;
        };
        let base_text = match p.get("template").and_then(Value::as_str) {
            Some(tt) => crate::projection_spec::render_template(&cur.kind, tt, &cur.fields)?,
            None => cur.text.clone(),
        };
        if cur.digest != recorded {
            let new_rendered = apply_tweak(&base_text, &tweak);
            let new_rd = render_digest_of(&sid, &cur.digest, &tweak, &new_rendered)?;
            expected.insert(pid.clone(), (new_rendered.clone(), new_rd.clone()));
            let mut it = json!({"placement_id": pid, "form": p["form"], "unit_id": p["unit_id"], "path": p["path"],
                "source_id": sid, "state": "affected", "tweaked": tweaked,
                "old_digest": recorded, "new_digest": cur.digest, "affected_by": [sid],
                "old_render_digest": rec_render_digest, "new_render_digest": new_rd, "old_tweak_digest": p["tweak_digest"],
                "expected_rendered": new_rendered});
            if let Some(o) = it.as_object_mut() { o.insert("tweak".to_string(), tweak.clone()); o.insert("old_rendered".to_string(), json!(rec_rendered)); }
            affected.push(it);
            if tweaked { affected_tweaked += 1; }
        } else {
            let want_rendered = apply_tweak(&base_text, &tweak);
            let want_rd = render_digest_of(&sid, &cur.digest, &tweak, &want_rendered)?;
            if want_rendered != rec_rendered || want_rd != rec_render_digest {
                invalid += 1;
                issues.push(issue("NF-PRJ-015", &format!("$.placements[{i}].render_digest"), &format!("placement {pid} 记录为 fresh（source digest 一致）但 rendered/render_digest 与当前 source+tweak 重算不符（被改/损坏）")));
            } else {
                fresh += 1;
                if tweaked { fresh_tweaked += 1; }
                expected.insert(pid.clone(), (want_rendered, want_rd));
            }
        }
    }
    for cs in changed_sources.iter_mut() {
        let sid = cs["id"].as_str().unwrap_or("");
        let n = affected.iter().filter(|a| a["source_id"].as_str() == Some(sid)).count();
        cs["affected_count"] = json!(n);
    }
    let mut seen: Vec<String> = Vec::new();
    for it in &affected {
        if let Some(sid) = it["source_id"].as_str() { if !seen.iter().any(|x| x == sid) { seen.push(sid.to_string()); } }
    }
    let total = graph["placements"].as_array().map(|a| a.len()).unwrap_or(0) as i64;
    let complete = issues.is_empty();
    let mut impact = json!({
        "schema": IMPACT_VALUE,
        "graph_id": gid,
        "graph_projection_digest": graph["projection_digest"],
        "changed_sources": changed_sources,
        "affected": affected,
        "fresh": fresh,
        "issues": issues,
        "complete": complete,
        "summary": {"total": total, "affected": affected.len(), "fresh": fresh, "tweaked_affected": affected_tweaked, "tweaked_fresh": fresh_tweaked, "tweaked_still": fresh_tweaked + affected_tweaked, "invalid": invalid, "source_errors": source_errors},
    });
    let d = sha256_hex(&canonical_bytes(&impact)?);
    impact["impact_digest"] = json!(d);
    let si = validate(IMPACT_SCHEMA, &impact);
    if !si.is_empty() { return Err(err("NF-PRJ-016", format!("impact 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok(Eval { sources: src_eval, impact, expected, issues })
}

// ============================================================ ops: read-only

pub fn projection_show_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let id = req_str(req, "id")?;
    if !valid_projection_id(id) { return Err(err_at("NF-PRJ-005", "$.id", format!("projection graph id 非法：{id:?}"))); }
    let want_digest = opt_str(req, "digest")?.filter(|s| !s.is_empty());
    let mut historical = false;
    let graph = if let Some(d) = want_digest {
        if !is_hex64(d) { return Err(err_at("NF-PRJ-014", "$.digest", "digest 必须是 64hex 历史快照摘要")); }
        let p = history_path(&root, id, d);
        let Some(g) = read_json(&p) else { return Err(err("NF-PRJ-014", format!("projection 历史快照不存在：{id}@{d}"))); };
        let si = validate(GRAPH_SCHEMA, &g);
        if !si.is_empty() { return Err(err("NF-PRJ-015", format!("历史快照 {d} 未过 schema：{}", si[0].message))); }
        if projection_digest_of(&g)? != d { return Err(err("NF-PRJ-015", format!("历史快照 {d} 的内容与摘要不符（被改/损坏）"))); }
        historical = true;
        g
    } else { load_graph(&root, id)? };
    let (src_eval, _src_issues) = eval_sources(&root, &graph);
    let mut sources_out: Vec<Value> = Vec::new();
    for s in graph["sources"].as_array().cloned().unwrap_or_default() {
        let sid = s["id"].as_str().unwrap_or("");
        let rec = s["source_digest"].as_str().unwrap_or("");
        let ev = src_eval.get(sid);
        if let Some(cur) = ev.and_then(|x| x.current.as_ref()) {
            let changed = cur.digest != rec;
            sources_out.push(json!({"id": sid, "kind": s["kind"], "ref": s["ref"], "recorded_digest": rec, "recorded_version": s["version"],
                "current_digest": cur.digest, "current_version": cur.version, "state": if changed { "changed" } else { "fresh" },
                "current_text": cur.text, "current_rendered_preview": cur.text, "stale": cur.stale, "link": cur.link}));
        } else {
            let e = ev.and_then(|x| x.error.as_ref());
            sources_out.push(json!({"id": sid, "kind": s["kind"], "ref": s["ref"], "recorded_digest": rec, "recorded_version": s["version"],
                "current_digest": Value::Null, "current_version": Value::Null, "state": "source_error", "error": e.map(|x| x.to_value())}));
        }
    }
    let ev = evaluate(&root, &graph)?;
    let mut placements_out: Vec<Value> = Vec::new();
    for (pi, p) in graph["placements"].as_array().cloned().unwrap_or_default().iter().enumerate() {
        let pid = p["id"].as_str().unwrap_or("");
        let sid = p["source_id"].as_str().unwrap_or("");
        let recorded = p["source_digest"].as_str().unwrap_or("");
        let cur_opt = src_eval.get(sid).and_then(|x| x.current.as_ref());
        let rpath = format!("$.placements[{pi}].render_digest");
        let mut state = "fresh";
        if cur_opt.is_none() { state = "source_error"; }
        else if cur_opt.map(|c| c.digest.as_str()) != Some(recorded) { state = "affected"; }
        else if ev.issues.iter().any(|i| i["path"].as_str() == Some(rpath.as_str())) { state = "invalid"; }
        placements_out.push(json!({"id": pid, "placement_id": pid, "form": p["form"], "unit_id": p["unit_id"], "path": p["path"],
            "source_id": sid, "source_version": p["source_version"], "source_digest": recorded, "tweak": p["tweak"], "tweak_digest": p["tweak_digest"],
            "rendered": p["rendered"], "render_digest": p["render_digest"], "state": state,
            "template": p.get("template").cloned().unwrap_or(Value::Null), "rule_id": p.get("rule_id").cloned().unwrap_or(Value::Null),
            "current_source_digest": cur_opt.map(|c| c.digest.clone()), "tweaked": p["tweak"].is_object()}));
    }
    let affected_n = ev.impact["summary"]["affected"].as_i64().unwrap_or(0);
    let fresh_n = ev.impact["summary"]["fresh"].as_i64().unwrap_or(0);
    let overall = if !ev.issues.is_empty() { "invalid" } else if affected_n > 0 { "affected" } else { "fresh" };
    let history = export_history_list(&root, id);
    let out = json!({"schema": "nf-projection-show/1", "found": true, "id": id, "historical": historical,
        "state": overall, "fresh": fresh_n, "affected": affected_n, "issues": ev.issues,
        "graph": graph, "placements": placements_out, "sources": sources_out, "history": history,
        "projection_digest": graph["projection_digest"], "title": graph["title"], "delivery_form_ids": graph["delivery_form_ids"],
        "rendered_count": placements_out.len()});
    Ok((0, out))
}

fn export_history_list(root: &Path, id: &str) -> Vec<Value> {
    let dir = history_dir(root, id);
    let mut out: Vec<Value> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        let mut files: Vec<PathBuf> = rd.flatten().map(|e| e.path()).filter(|p| p.is_file()).collect();
        files.sort();
        for p in files {
            let name = p.file_name().and_then(|x| x.to_str()).unwrap_or("");
            if let Some(d) = name.strip_suffix(".json") {
                if !is_hex64(d) { continue; }
                let g = read_json(&p).unwrap_or(Value::Null);
                out.push(json!({"digest": d, "projection_digest": d, "updated_at": g["updated_at"], "path": format!("{HISTORY_DIR}/{id}/{d}.json")}));
            }
        }
    }
    out
}

pub fn projection_list_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let mut items: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let dir = projections_dir(&root);
    let mut files: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) { for e in rd.flatten() { let p = e.path(); if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") { files.push(p); } } }
    files.sort();
    for p in files {
        let name = p.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string();
        let id = name.trim_end_matches(".json").to_string();
        match load_graph(&root, &id) {
            Ok(g) => {
                let ev = evaluate(&root, &g)?;
                items.push(json!({"id": g["id"], "title": g["title"], "projection_digest": g["projection_digest"], "updated_at": g["updated_at"],
                    "delivery_form_ids": g["delivery_form_ids"], "source_count": g["sources"].as_array().map(|a| a.len()).unwrap_or(0),
                    "placement_count": g["placements"].as_array().map(|a| a.len()).unwrap_or(0),
                    "state": if !ev.issues.is_empty() { "invalid" } else if ev.impact["summary"]["affected"].as_i64().unwrap_or(0) > 0 { "affected" } else { "fresh" },
                    "affected": ev.impact["summary"]["affected"], "fresh": ev.impact["summary"]["fresh"]}));
            }
            Err(e) => invalid.push(json!({"id": id, "code": e.code, "message": e.message})),
        }
    }
    let count = items.len();
    Ok((0, json!({"schema": "nf-projection-list/1", "root": root.display().to_string(), "projections": items, "count": count, "invalid": invalid})))
}

pub fn projection_history_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let id = req_str(req, "id")?;
    if !valid_projection_id(id) { return Err(err_at("NF-PRJ-005", "$.id", format!("projection graph id 非法：{id:?}"))); }
    let _ = load_graph(&root, id)?;
    let history = export_history_list(&root, id);
    Ok((0, json!({"schema": "nf-projection-history/1", "id": id, "history": history, "count": history.len()})))
}

pub fn projection_validate_op(req: &Value) -> OpOutcome {
    let graph = req.get("graph").cloned().ok_or_else(|| err_at("NF-PRJ-001", "$.graph", "缺 graph（nf-projection-graph/1 对象）"))?;
    let root_s = opt_str(req, "root")?.filter(|s| !s.trim().is_empty()).map(|s| PathBuf::from(s.replace('\\', "/")));
    let issues = graph_validate_semantic(root_s.as_deref(), &graph);
    let valid = issues.is_empty();
    Ok((0, json!({"schema": "nf-projection-validate/1", "valid": valid, "issues": issues, "error_count": issues.len(),
        "graph_id": graph["id"], "projection_digest": graph["projection_digest"]})))
}

pub fn projection_impact_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let id = req_str(req, "id")?;
    let graph = load_graph(&root, id)?;
    let ev = evaluate(&root, &graph)?;
    Ok((0, ev.impact))
}

// ============================================================ ops: write

fn normalize_draft_sources(root: &Path, draft: &Value) -> Result<(Vec<Value>, Vec<Resolved>), CoreError> {
    let raw = draft.get("sources").and_then(Value::as_array).cloned().ok_or_else(|| err_at("NF-PRJ-002", "$.sources", "sources 必须是非空数组"))?;
    if raw.is_empty() { return Err(err_at("NF-PRJ-002", "$.sources", "sources 不能为空（至少 1 个来源）")); }
    let mut out: Vec<Value> = Vec::new();
    let mut resolved: Vec<Resolved> = Vec::new();
    let mut seen: Vec<String> = Vec::new();
    for (i, s) in raw.iter().enumerate() {
        let sid = s["id"].as_str().unwrap_or("").to_string();
        if !valid_ident(&sid) { return Err(err_at("NF-PRJ-002", &format!("$.sources[{i}].id"), format!("source id 非法：{sid:?}（字母/下划线开头，≤64，字母数字_-）"))); }
        if seen.iter().any(|x| x == &sid) { return Err(err_at("NF-PRJ-002", &format!("$.sources[{i}].id"), format!("source id 重复：{sid}"))); }
        seen.push(sid.clone());
        let kind = s["kind"].as_str().unwrap_or("").to_string();
        if !SOURCE_KINDS.contains(&kind.as_str()) { return Err(err_at("NF-PRJ-012", &format!("$.sources[{i}].kind"), format!("不支持的 source kind {kind:?}（允许 point_unit/computed_number/quantity）"))); }
        let ref_id = s["ref"].as_str().unwrap_or("").to_string();
        if ref_id.is_empty() { return Err(err_at("NF-PRJ-002", &format!("$.sources[{i}].ref"), "source.ref 不能为空（typed ref 到 V6-26/V6-23/V6-27 本体，不复制正文）")); }
        let probe = json!({"id": sid, "kind": kind, "ref": ref_id});
        let r = resolve_source(root, &probe, None, &format!("$.sources[{i}].ref"))?;
        let mut so = json!({"id": sid, "kind": kind, "ref": ref_id, "version": r.version, "source_digest": r.digest});
        if let Some(t) = s.get("title").and_then(Value::as_str) { if !t.trim().is_empty() { so["title"] = json!(t); } }
        out.push(so);
        resolved.push(r);
    }
    Ok((out, resolved))
}

pub fn projection_create_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let draft = req.get("graph").cloned().or_else(|| req.get("draft").cloned()).unwrap_or_else(|| req.clone());
    if !draft.is_object() { return Err(err_at("NF-PRJ-002", "$.graph", "graph 必须是 object")); }
    let title = draft.get("title").and_then(Value::as_str).unwrap_or("未命名投影").trim().to_string();
    if title.is_empty() || title.chars().count() > 200 { return Err(err_at("NF-PRJ-002", "$.title", "title 需 1–200 字符")); }
    let df_ids: Vec<String> = draft.get("delivery_form_ids").and_then(Value::as_array).map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
    if df_ids.is_empty() { return Err(err_at("NF-PRJ-002", "$.delivery_form_ids", "delivery_form_ids 必须是非空 string 数组（已注册 form id）")); }
    let mut seen_forms: Vec<String> = Vec::new();
    for f in &df_ids { if seen_forms.iter().any(|x| x == f) { return Err(err_at("NF-PRJ-002", "$.delivery_form_ids", format!("delivery_form_ids 重复：{f}"))); } seen_forms.push(f.clone()); }
    let (sources, resolved) = normalize_draft_sources(&root, &draft)?;
    let raw_pl = draft.get("placements").and_then(Value::as_array).cloned().ok_or_else(|| err_at("NF-PRJ-002", "$.placements", "placements 必须是非空数组"))?;
    if raw_pl.is_empty() { return Err(err_at("NF-PRJ-002", "$.placements", "placements 不能为空")); }
    let reg = crate::delivery_form::build_registry(Some(&root));
    let forms = reg["forms"].as_array().cloned().unwrap_or_default();
    let mut out_pl: Vec<Value> = Vec::new();
    let mut pids: Vec<String> = Vec::new();
    let mut locs: Vec<String> = Vec::new();
    for (i, p) in raw_pl.iter().enumerate() {
        let pid = p["id"].as_str().unwrap_or("").to_string();
        if !valid_ident(&pid) { return Err(err_at("NF-PRJ-002", &format!("$.placements[{i}].id"), format!("placement id 非法：{pid:?}"))); }
        if pids.iter().any(|x| x == &pid) { return Err(err_at("NF-PRJ-002", &format!("$.placements[{i}].id"), format!("placement id 重复：{pid}"))); }
        pids.push(pid.clone());
        let form = p["form"].as_str().unwrap_or("").to_string();
        let unit = p["unit_id"].as_str().unwrap_or("").to_string();
        let path = p["path"].as_str().unwrap_or("").to_string();
        if !df_ids.iter().any(|x| x == &form) { return Err(err_at("NF-PRJ-004", &format!("$.placements[{i}].form"), format!("placement {pid} 的 form {form:?} 不在 graph.delivery_form_ids"))); }
        let Some(f) = forms.iter().find(|f| f["id"].as_str() == Some(form.as_str())) else { return Err(err_at("NF-PRJ-004", &format!("$.placements[{i}].form"), format!("placement {pid} 的 form {form:?} 未注册（未注册/冲突 form 不可投影）"))); };
        let known = f["units"].as_array().map(|a| a.iter().any(|u| u["id"].as_str() == Some(unit.as_str()))).unwrap_or(false);
        if !known { return Err(err_at("NF-PRJ-004", &format!("$.placements[{i}].unit_id"), format!("placement {pid} 的 unit_id {unit:?} 不属于 form {form:?} 的 units"))); }
        if path.is_empty() || path.chars().any(|c| c.is_whitespace()) || path.chars().count() > 200 { return Err(err_at("NF-PRJ-002", &format!("$.placements[{i}].path"), format!("placement {pid} 的 path 非法（非空、≤200、不含空白）"))); }
        let loc = format!("{form}|{unit}|{path}");
        if locs.iter().any(|x| x == &loc) { return Err(err_at("NF-PRJ-002", &format!("$.placements[{i}].path"), format!("placement {pid} 的 form/unit_id/path 定位不唯一（{form}/{unit}/{path}）"))); }
        locs.push(loc);
        let sid = p["source_id"].as_str().unwrap_or("").to_string();
        let Some(si) = resolved.iter().find(|r| sources.iter().any(|s| s["id"].as_str() == Some(sid.as_str()) && s["ref"] == r.ref_id && s["kind"] == r.kind)).map(|_| sources.iter().position(|s| s["id"].as_str() == Some(sid.as_str())).unwrap()) else {
            return Err(err_at("NF-PRJ-002", &format!("$.placements[{i}].source_id"), format!("孤儿 placement {pid}：source_id {sid:?} 不存在于 sources")));
        };
        let r = &resolved[si];
        let template_opt: Option<String> = match p.get("template") {
            None | Some(Value::Null) => None,
            Some(Value::String(tt)) => {
                let probs = crate::projection_spec::template_problems(&r.kind, tt);
                if let Some((code, msg)) = probs.first() { return Err(err_at(*code, &format!("$.placements[{i}].template"), format!("placement {pid} 的 template 非法：{msg}"))); }
                Some(tt.clone())
            }
            Some(_) => return Err(err_at("NF-PRJ-002", &format!("$.placements[{i}].template"), "template 必须是 string 或省略")),
        };
        let rule_id_opt: Option<String> = match p.get("rule_id") {
            None | Some(Value::Null) => None,
            Some(Value::String(x)) => {
                if !valid_rule_id(x) { return Err(err_at("NF-PRJ-002", &format!("$.placements[{i}].rule_id"), format!("rule_id 非法：{x:?}（字母/下划线开头，≤32，字母数字_-）"))); }
                Some(x.clone())
            }
            Some(_) => return Err(err_at("NF-PRJ-002", &format!("$.placements[{i}].rule_id"), "rule_id 必须是 string")),
        };
        let tweak = validate_tweak(&p.get("tweak").cloned().unwrap_or(Value::Null))?;
        let base_text = match &template_opt { Some(tt) => crate::projection_spec::render_template(&r.kind, tt, &r.fields)?, None => r.text.clone() };
        let rendered = apply_tweak(&base_text, &tweak);
        let tweak_digest = tweak_digest_of(&tweak)?;
        let render_digest = render_digest_of(&sid, &r.digest, &tweak, &rendered)?;
        let mut plo = json!({"id": pid, "form": form, "unit_id": unit, "path": path, "source_id": sid,
            "source_version": r.version, "source_digest": r.digest, "tweak": tweak, "tweak_digest": tweak_digest,
            "rendered": rendered, "render_digest": render_digest});
        if let Some(tt) = &template_opt { plo["template"] = json!(tt); }
        if let Some(rid) = &rule_id_opt { plo["rule_id"] = json!(rid); }
        out_pl.push(plo);
    }
    let id = match draft.get("id").and_then(Value::as_str) {
        Some(x) if !x.is_empty() => { if !valid_projection_id(x) { return Err(err_at("NF-PRJ-001", "$.id", format!("projection graph id 非法：{x:?}（应为 proj_<小写字母数字，6–32 位>）"))); } x.to_string() }
        _ => {
            let seed = json!({"schema": "nf-projection-graph-id/1", "title": title, "delivery_form_ids": df_ids,
                "sources": sources.iter().map(|s| json!({"id": s["id"], "kind": s["kind"], "ref": s["ref"]})).collect::<Vec<_>>(),
                "placements": out_pl.iter().map(|p| { let mut m = json!({"id": p["id"], "form": p["form"], "unit_id": p["unit_id"], "path": p["path"], "source_id": p["source_id"], "tweak": p["tweak"]}); if let Some(tt) = p.get("template") { m["template"] = tt.clone(); } m }).collect::<Vec<_>>()});
            let h = sha256_hex(&canonical_bytes(&seed)?);
            format!("proj_{}", &h[..16])
        }
    };
    let at = at_of(req);
    let by = by_of(req);
    let mut graph = json!({"schema": GRAPH_VALUE, "id": id, "title": title, "delivery_form_ids": df_ids, "sources": sources, "placements": out_pl, "created_at": at, "updated_at": at, "by": by});
    if let Some(ps) = draft.get("projection_spec") { if !ps.is_null() { graph["projection_spec"] = ps.clone(); } }
    let d = projection_digest_of(&graph)?;
    graph["projection_digest"] = json!(d);
    let si = validate(GRAPH_SCHEMA, &graph);
    if !si.is_empty() { return Err(err_at("NF-PRJ-016", &si[0].path, format!("projection graph 自检失败：{}", si[0].message))); }
    let issues = graph_validate_semantic(Some(&root), &graph);
    if !issues.is_empty() { return Err(err_at("NF-PRJ-002", issues[0]["path"].as_str().unwrap_or("$"), format!("projection graph 校验失败：{}（共 {} 处）", issues[0]["message"].as_str().unwrap_or(""), issues.len()))); }
    let p = graph_path(&root, &id);
    if p.is_file() {
        if let Ok(existing) = load_graph(&root, &id) {
            if existing["projection_digest"].as_str() == graph["projection_digest"].as_str() {
                return Ok((0, json!({"schema": OPERATION_VALUE, "action": "create", "ok": true, "already": true, "graph_id": id,
                    "projection_digest": graph["projection_digest"], "previous_projection_digest": Value::Null, "changed": [], "untouched": 0,
                    "source_count": graph["sources"].as_array().map(|a| a.len()).unwrap_or(0), "placement_count": graph["placements"].as_array().map(|a| a.len()).unwrap_or(0),
                    "graph": existing, "path": format!("{PROJECTION_DIR}/{id}.json"), "message": "同一 graph/source/tweak 已存在且 projection_digest 相同（幂等）"})));
            }
        }
        return Err(err("NF-PRJ-007", format!("projection graph id 已存在且内容不同：{id}（换 title/placement 生成新 id，或对已有图用 projection-reproject/tweak）")));
    }
    write_replace(&p, &pretty(&graph))?;
    let out = json!({"schema": OPERATION_VALUE, "action": "create", "ok": true, "already": false, "graph_id": id,
        "projection_digest": graph["projection_digest"], "previous_projection_digest": Value::Null,
        "changed": graph["placements"].as_array().cloned().unwrap_or_default().iter().map(|p| json!({"placement_id": p["id"], "form": p["form"], "unit_id": p["unit_id"], "path": p["path"], "source_id": p["source_id"], "tweaked": p["tweak"].is_object(), "after": {"source_digest": p["source_digest"], "rendered": p["rendered"], "render_digest": p["render_digest"], "tweak": p["tweak"], "tweak_digest": p["tweak_digest"]}})).collect::<Vec<_>>(),
        "untouched": 0, "source_count": graph["sources"].as_array().map(|a| a.len()).unwrap_or(0), "placement_count": graph["placements"].as_array().map(|a| a.len()).unwrap_or(0),
        "graph": graph, "path": format!("{PROJECTION_DIR}/{id}.json"), "at": at, "by": by});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-PRJ-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}

pub fn projection_reproject_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let id = req_str(req, "id")?;
    let _lock = acquire_lock(&root, id)?;
    let graph = load_graph(&root, id)?;
    if let Some(exp) = opt_str(req, "expect_projection_digest")?.filter(|s| !s.is_empty()) {
        if graph["projection_digest"].as_str() != Some(exp) { return Err(err("NF-PRJ-007", format!("projection {id} 已变化：请求 expect_projection_digest={exp}，当前 {}", graph["projection_digest"].as_str().unwrap_or("")))); }
    }
    let ev = evaluate(&root, &graph)?;
    if !ev.issues.is_empty() {
        let first = &ev.issues[0];
        return Err(err_at("NF-PRJ-011", first["path"].as_str().unwrap_or("$"), format!("reproject 失败：存在坏 source/无效 placement（共 {} 处），零写入：{}", ev.issues.len(), first["message"].as_str().unwrap_or(""))));
    }
    // Bind the approved impact to the same source reads used for rendering.
    if let Some(expected) = opt_str(req, "expect_impact_digest")? {
        if ev.impact["impact_digest"].as_str() != Some(expected) {
            return Err(err_at("NF-PRJ-007", "$.expect_impact_digest", "来源或影响范围已变化，请重新查看影响并确认。"));
        }
    }
    let src_eval = &ev.sources;
    let prev_digest = graph["projection_digest"].as_str().unwrap_or("").to_string();
    let affected_ids: Vec<String> = ev.impact["affected"].as_array().map(|a| a.iter().filter_map(|x| x["placement_id"].as_str().map(str::to_string)).collect()).unwrap_or_default();
    if affected_ids.is_empty() {
        return Ok((0, json!({"schema": OPERATION_VALUE, "action": "reproject", "ok": true, "already": true, "graph_id": id,
            "projection_digest": prev_digest, "previous_projection_digest": prev_digest, "changed": [], "untouched": graph["placements"].as_array().map(|a| a.len()).unwrap_or(0),
            "source_count": graph["sources"].as_array().map(|a| a.len()).unwrap_or(0), "placement_count": graph["placements"].as_array().map(|a| a.len()).unwrap_or(0),
            "graph": graph, "path": format!("{PROJECTION_DIR}/{id}.json"), "message": "无 affected：fresh 字节不变，未写盘"})));
    }
    let at = at_of(req);
    let by = by_of(req);
    let mut new_graph = graph.clone();
    // update sources to current
    if let Some(arr) = new_graph.get_mut("sources").and_then(Value::as_array_mut) {
        for s in arr.iter_mut() {
            let sid = s["id"].as_str().unwrap_or("").to_string();
            if let Some(cur) = src_eval.get(&sid).and_then(|x| x.current.as_ref()) {
                s["version"] = json!(cur.version);
                s["source_digest"] = json!(cur.digest);
            }
        }
    }
    let mut changed: Vec<Value> = Vec::new();
    if let Some(arr) = new_graph.get_mut("placements").and_then(Value::as_array_mut) {
        for p in arr.iter_mut() {
            let pid = p["id"].as_str().unwrap_or("").to_string();
            if !affected_ids.iter().any(|x| x == &pid) { continue; }
            let sid = p["source_id"].as_str().unwrap_or("").to_string();
            let Some(cur) = src_eval.get(&sid).and_then(|x| x.current.as_ref()) else { continue; };
            let Some((new_rendered, new_rd)) = ev.expected.get(&pid) else { continue; };
            let before = json!({"source_digest": p["source_digest"], "source_version": p["source_version"], "rendered": p["rendered"], "render_digest": p["render_digest"], "tweak": p["tweak"], "tweak_digest": p["tweak_digest"]});
            p["source_digest"] = json!(cur.digest);
            p["source_version"] = json!(cur.version);
            p["rendered"] = json!(new_rendered);
            p["render_digest"] = json!(new_rd);
            let after = json!({"source_digest": p["source_digest"], "source_version": p["source_version"], "rendered": p["rendered"], "render_digest": p["render_digest"], "tweak": p["tweak"], "tweak_digest": p["tweak_digest"]});
            changed.push(json!({"placement_id": pid, "form": p["form"], "unit_id": p["unit_id"], "path": p["path"], "source_id": sid, "tweaked": p["tweak"].is_object(), "before": before, "after": after}));
        }
    }
    new_graph["updated_at"] = json!(at);
    new_graph["by"] = json!(by);
    new_graph["projection_digest"] = json!(projection_digest_of(&new_graph)?);
    let si = validate(GRAPH_SCHEMA, &new_graph);
    if !si.is_empty() { return Err(err_at("NF-PRJ-016", &si[0].path, format!("reproject 后 graph 自检失败：{}", si[0].message))); }
    // atomic-ish: snapshot old first, then single atomic head replace
    // V6-61 保护锁公共 guard：重装配/tweak/reset 写投影图或 history 之前拦；blocked → 零写（图与历史均不变）
    let graph_abs = graph_path(&root, id);
    let old_graph_bytes = fs::read(&graph_abs).map_err(|e| err("NF-PRJ-016", format!("读取投影图失败（{id}）：{e}；零写")))?;
    let new_graph_text = pretty(&new_graph);
    crate::protection_lock::check_change_guard(&root, &format!("{PROJECTION_DIR}/{id}.json"), &old_graph_bytes, new_graph_text.as_bytes())?;
    let snap = snapshot_history(&root, &graph)?;
    write_replace(&graph_abs, &new_graph_text)?;
    let untouched = new_graph["placements"].as_array().map(|a| a.len()).unwrap_or(0) - changed.len();
    let out = json!({"schema": OPERATION_VALUE, "action": "reproject", "ok": true, "already": false, "graph_id": id,
        "projection_digest": new_graph["projection_digest"], "previous_projection_digest": prev_digest,
        "changed": changed, "untouched": untouched, "source_count": new_graph["sources"].as_array().map(|a| a.len()).unwrap_or(0),
        "placement_count": new_graph["placements"].as_array().map(|a| a.len()).unwrap_or(0), "graph": new_graph,
        "history": snap, "path": format!("{PROJECTION_DIR}/{id}.json"), "at": at, "by": by});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-PRJ-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}

fn find_placement_mut<'a>(graph: &'a mut Value, pid: &str) -> Option<&'a mut Value> {
    graph.get_mut("placements").and_then(Value::as_array_mut).and_then(|a| a.iter_mut().find(|p| p["id"].as_str() == Some(pid)))
}

pub fn projection_tweak_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let id = req_str(req, "id")?;
    let pid = req_str(req, "placement_id")?;
    let _lock = acquire_lock(&root, id)?;
    let raw_tweak = req.get("tweak").cloned().unwrap_or_else(|| {
        let mut m = Map::new();
        for k in TWEAK_KEYS { if let Some(v) = req.get(k) { m.insert(k.to_string(), v.clone()); } }
        Value::Object(m)
    });
    let tweak = validate_tweak(&raw_tweak)?;
    if !tweak.is_object() { return Err(err_at("NF-PRJ-010", "$.tweak", "projection-tweak 需要非空 tweak（清除微调用 projection-reset）")); }
    let graph = load_graph(&root, id)?;
    if let Some(exp) = opt_str(req, "expect_projection_digest")?.filter(|s| !s.is_empty()) {
        if graph["projection_digest"].as_str() != Some(exp) { return Err(err("NF-PRJ-007", format!("projection {id} 已变化：请求 expect_projection_digest={exp}，当前 {}", graph["projection_digest"].as_str().unwrap_or("")))); }
    }
    let at = at_of(req);
    let by = by_of(req);
    let prev_digest = graph["projection_digest"].as_str().unwrap_or("").to_string();
    let mut new_graph = graph.clone();
    let positions = new_graph["placements"].as_array().map(|a| a.len()).unwrap_or(0);
    let Some(idx) = new_graph["placements"].as_array().and_then(|a| a.iter().position(|p| p["id"].as_str() == Some(pid))) else {
        return Err(err("NF-PRJ-008", format!("placement 不存在：{pid}（graph {id}）")));
    };
    let sid = new_graph["placements"][idx]["source_id"].as_str().unwrap_or("").to_string();
    let kind = kind_for_source(&new_graph, &sid);
    let ref_id = ref_for_source(&new_graph, &sid);
    let rec_digest = new_graph["placements"][idx]["source_digest"].as_str().unwrap_or("").to_string();
    let rec_version = new_graph["placements"][idx]["source_version"].as_i64().unwrap_or(0);
    let template_opt = new_graph["placements"][idx].get("template").and_then(Value::as_str).map(str::to_string);
    let base = resolve_source(&root, &json!({"id": sid, "kind": kind, "ref": ref_id}), Some(&rec_digest), "$.placements[].source_id")?;
    let base_text = match template_opt.as_deref() { Some(tt) => crate::projection_spec::render_template(&base.kind, tt, &base.fields)?, None => base.text.clone() };
    let rendered = apply_tweak(&base_text, &tweak);
    let td = tweak_digest_of(&tweak)?;
    let rd = render_digest_of(&sid, &rec_digest, &tweak, &rendered)?;
    let (form, unit, path, before, after) = {
        let placements = new_graph["placements"].as_array_mut().unwrap();
        let p = &mut placements[idx];
        let before = json!({"tweak": p["tweak"], "tweak_digest": p["tweak_digest"], "rendered": p["rendered"], "render_digest": p["render_digest"], "source_id": p["source_id"], "source_digest": p["source_digest"]});
        p["tweak"] = tweak.clone();
        p["tweak_digest"] = td;
        p["rendered"] = json!(rendered);
        p["render_digest"] = json!(rd);
        p["source_version"] = json!(rec_version.max(base.version));
        let after = json!({"tweak": p["tweak"], "tweak_digest": p["tweak_digest"], "rendered": p["rendered"], "render_digest": p["render_digest"], "source_id": p["source_id"], "source_digest": p["source_digest"]});
        (p["form"].clone(), p["unit_id"].clone(), p["path"].clone(), before, after)
    };
    new_graph["updated_at"] = json!(at);
    new_graph["by"] = json!(by);
    new_graph["projection_digest"] = json!(projection_digest_of(&new_graph)?);
    let si = validate(GRAPH_SCHEMA, &new_graph);
    if !si.is_empty() { return Err(err_at("NF-PRJ-016", &si[0].path, format!("tweak 后 graph 自检失败：{}", si[0].message))); }
    // V6-61 保护锁公共 guard：重装配/tweak/reset 写投影图或 history 之前拦；blocked → 零写（图与历史均不变）
    let graph_abs = graph_path(&root, id);
    let old_graph_bytes = fs::read(&graph_abs).map_err(|e| err("NF-PRJ-016", format!("读取投影图失败（{id}）：{e}；零写")))?;
    let new_graph_text = pretty(&new_graph);
    crate::protection_lock::check_change_guard(&root, &format!("{PROJECTION_DIR}/{id}.json"), &old_graph_bytes, new_graph_text.as_bytes())?;
    let snap = snapshot_history(&root, &graph)?;
    write_replace(&graph_abs, &new_graph_text)?;
    let out = json!({"schema": OPERATION_VALUE, "action": "tweak", "ok": true, "already": false, "graph_id": id,
        "projection_digest": new_graph["projection_digest"], "previous_projection_digest": prev_digest,
        "changed": [{"placement_id": pid, "form": form, "unit_id": unit, "path": path, "source_id": sid, "tweaked": true, "before": before, "after": after}],
        "untouched": positions - 1, "source_count": new_graph["sources"].as_array().map(|a| a.len()).unwrap_or(0),
        "placement_count": positions, "graph": new_graph,
        "history": snap, "path": format!("{PROJECTION_DIR}/{id}.json"), "at": at, "by": by});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-PRJ-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}

fn kind_for_source(graph: &Value, sid: &str) -> String { graph["sources"].as_array().and_then(|a| a.iter().find(|s| s["id"].as_str() == Some(sid))).and_then(|s| s["kind"].as_str()).unwrap_or("").to_string() }
fn ref_for_source(graph: &Value, sid: &str) -> String { graph["sources"].as_array().and_then(|a| a.iter().find(|s| s["id"].as_str() == Some(sid))).and_then(|s| s["ref"].as_str()).unwrap_or("").to_string() }

pub fn projection_reset_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    require_confirm(req)?;
    let id = req_str(req, "id")?;
    let pid = req_str(req, "placement_id")?;
    let _lock = acquire_lock(&root, id)?;
    let graph = load_graph(&root, id)?;
    if let Some(exp) = opt_str(req, "expect_projection_digest")?.filter(|s| !s.is_empty()) {
        if graph["projection_digest"].as_str() != Some(exp) { return Err(err("NF-PRJ-007", format!("projection {id} 已变化：请求 expect_projection_digest={exp}，当前 {}", graph["projection_digest"].as_str().unwrap_or("")))); }
    }
    let at = at_of(req);
    let by = by_of(req);
    let prev_digest = graph["projection_digest"].as_str().unwrap_or("").to_string();
    let mut new_graph = graph.clone();
    let positions = new_graph["placements"].as_array().map(|a| a.len()).unwrap_or(0);
    let Some(idx) = new_graph["placements"].as_array().and_then(|a| a.iter().position(|p| p["id"].as_str() == Some(pid))) else {
        return Err(err("NF-PRJ-008", format!("placement 不存在：{pid}（graph {id}）")));
    };
    let sid = new_graph["placements"][idx]["source_id"].as_str().unwrap_or("").to_string();
    let kind = kind_for_source(&new_graph, &sid);
    let ref_id = ref_for_source(&new_graph, &sid);
    let rec_digest = new_graph["placements"][idx]["source_digest"].as_str().unwrap_or("").to_string();
    let rec_version = new_graph["placements"][idx]["source_version"].as_i64().unwrap_or(0);
    let template_opt = new_graph["placements"][idx].get("template").and_then(Value::as_str).map(str::to_string);
    let base = resolve_source(&root, &json!({"id": sid, "kind": kind, "ref": ref_id}), Some(&rec_digest), "$.placements[].source_id")?;
    let canonical = match template_opt.as_deref() { Some(tt) => crate::projection_spec::render_template(&base.kind, tt, &base.fields)?, None => base.text.clone() };
    let canonical_rd = render_digest_of(&sid, &rec_digest, &Value::Null, &canonical)?;
    let had_tweak = new_graph["placements"][idx]["tweak"].is_object();
    if !had_tweak && new_graph["placements"][idx]["rendered"].as_str() == Some(canonical.as_str()) && new_graph["placements"][idx]["render_digest"].as_str() == Some(canonical_rd.as_str()) {
        return Ok((0, json!({"schema": OPERATION_VALUE, "action": "reset", "ok": true, "already": true, "graph_id": id,
            "projection_digest": prev_digest, "previous_projection_digest": prev_digest, "changed": [],
            "untouched": positions, "source_count": graph["sources"].as_array().map(|a| a.len()).unwrap_or(0),
            "placement_count": positions, "graph": graph, "path": format!("{PROJECTION_DIR}/{id}.json"), "message": "placement 已是 canonical（无 tweak）"})));
    }
    let (form, unit, path, before, after) = {
        let placements = new_graph["placements"].as_array_mut().unwrap();
        let p = &mut placements[idx];
        let before = json!({"tweak": p["tweak"], "tweak_digest": p["tweak_digest"], "rendered": p["rendered"], "render_digest": p["render_digest"], "source_id": p["source_id"], "source_digest": p["source_digest"]});
        p["tweak"] = Value::Null;
        p["tweak_digest"] = Value::Null;
        p["rendered"] = json!(canonical);
        p["render_digest"] = json!(canonical_rd);
        p["source_version"] = json!(rec_version.max(base.version));
        let after = json!({"tweak": Value::Null, "tweak_digest": Value::Null, "rendered": p["rendered"], "render_digest": p["render_digest"], "source_id": p["source_id"], "source_digest": p["source_digest"]});
        (p["form"].clone(), p["unit_id"].clone(), p["path"].clone(), before, after)
    };
    new_graph["updated_at"] = json!(at);
    new_graph["by"] = json!(by);
    new_graph["projection_digest"] = json!(projection_digest_of(&new_graph)?);
    let si = validate(GRAPH_SCHEMA, &new_graph);
    if !si.is_empty() { return Err(err_at("NF-PRJ-016", &si[0].path, format!("reset 后 graph 自检失败：{}", si[0].message))); }
    // V6-61 保护锁公共 guard：重装配/tweak/reset 写投影图或 history 之前拦；blocked → 零写（图与历史均不变）
    let graph_abs = graph_path(&root, id);
    let old_graph_bytes = fs::read(&graph_abs).map_err(|e| err("NF-PRJ-016", format!("读取投影图失败（{id}）：{e}；零写")))?;
    let new_graph_text = pretty(&new_graph);
    crate::protection_lock::check_change_guard(&root, &format!("{PROJECTION_DIR}/{id}.json"), &old_graph_bytes, new_graph_text.as_bytes())?;
    let snap = snapshot_history(&root, &graph)?;
    write_replace(&graph_abs, &new_graph_text)?;
    let out = json!({"schema": OPERATION_VALUE, "action": "reset", "ok": true, "already": false, "graph_id": id,
        "projection_digest": new_graph["projection_digest"], "previous_projection_digest": prev_digest,
        "changed": [{"placement_id": pid, "form": form, "unit_id": unit, "path": path, "source_id": sid, "tweaked": false, "before": before, "after": after}],
        "untouched": positions - 1, "source_count": new_graph["sources"].as_array().map(|a| a.len()).unwrap_or(0),
        "placement_count": positions, "graph": new_graph,
        "history": snap, "path": format!("{PROJECTION_DIR}/{id}.json"), "at": at, "by": by});
    let si = validate(OPERATION_SCHEMA, &out);
    if !si.is_empty() { return Err(err("NF-PRJ-016", format!("operation 报告自检失败：{}（{}）", si[0].message, si[0].path))); }
    Ok((0, out))
}
