//! V6-18 做法升级与迁移：nf-recipe-diff/1 / nf-recipe-upgrades/1 / nf-recipe-migration/1。
//!
//! 只读 op：recipe-diff / recipe-upgrades / recipe-migration-preview / recipe-migration-list /
//! recipe-migration-show / recipe-migration-verify。
//! 写 op（显式 confirm + reason；fs_write + capability edit + consent）：recipe-migration-migrate /
//! recipe-migration-stay / recipe-migration-rollback。
//!
//! 不变量：旧 order revision / 旧 recipe 永不原地改；迁移产新 revision；stay 只写 rejected 记录、
//! 旧单/旧 recipe 零改；回滚追加 reverse record + 新 revision，旧迁移记录保留（state 只从 applied
//! 变 rolled_back，migration_digest 覆盖的内容不变）。preview 只读返回不落盘。

use crate::canonical::{digest_allow_float, digest_value};
use crate::error::{CoreError, OpOutcome};
use crate::ops::{opt_bool, opt_str, req_str, req_value, usage};
use crate::production_order as po;
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

const DIFF_SCHEMA: &str = "nf-recipe-diff";
const UPGRADES_SCHEMA: &str = "nf-recipe-upgrades";
const MIGRATION_SCHEMA: &str = "nf-recipe-migration";
const DIFF_VALUE: &str = "nf-recipe-diff/1";
const UPGRADES_VALUE: &str = "nf-recipe-upgrades/1";
const MIGRATION_VALUE: &str = "nf-recipe-migration/1";
const MIG_LIST_VALUE: &str = "nf-recipe-migration-list/1";
const MIG_VERIFY_VALUE: &str = "nf-recipe-migration-verify/1";

fn err(code: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg)
}

fn is_hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

fn s<'a>(v: &'a Value, key: &str) -> &'a str {
    v.get(key).and_then(Value::as_str).unwrap_or("")
}

fn issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "path": path, "message": message.into(), "fix": fix.into()})
}

fn opt_obj<'a>(req: &'a Value, key: &str) -> Result<Option<&'a Value>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(v @ Value::Object(_)) => Ok(Some(v)),
        Some(_) => Err(usage(format!("请求字段 {key} 必须是 object"))),
    }
}

fn opt_i64(req: &Value, key: &str) -> Result<Option<i64>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(v) => v
            .as_i64()
            .map(Some)
            .ok_or_else(|| usage(format!("请求字段 {key} 必须是整数"))),
    }
}

fn opt_params<'a>(req: &'a Value) -> Result<Option<&'a Value>, CoreError> {
    match req.get("parameters") {
        None | Some(Value::Null) => Ok(None),
        Some(v @ Value::Object(_)) => Ok(Some(v)),
        Some(_) => Err(CoreError::new("NF-MIG-025")),
    }
}

// ---------------------------------------------------------------- semver

fn parse_semver(v: &str) -> Option<(u64, u64, u64)> {
    let parts: Vec<&str> = v.split('.').collect();
    if parts.len() != 3 {
        return None;
    }
    Some((parts[0].parse().ok()?, parts[1].parse().ok()?, parts[2].parse().ok()?))
}

fn semver_relation(from: &str, to: &str) -> &'static str {
    match (parse_semver(from), parse_semver(to)) {
        (Some(a), Some(b)) => {
            if a == b {
                "same"
            } else if b.0 != a.0 {
                if b.0 > a.0 { "major" } else { "downgrade" }
            } else if b.1 != a.1 {
                if b.1 > a.1 { "minor" } else { "downgrade" }
            } else if b.2 != a.2 {
                if b.2 > a.2 { "patch" } else { "downgrade" }
            } else {
                "same"
            }
        }
        _ => "unknown",
    }
}

// ---------------------------------------------------------------- recipe diff (S1)

fn join_path(path: &str, key: &str) -> String {
    if path.is_empty() {
        key.to_string()
    } else {
        format!("{path}.{key}")
    }
}

fn push_change(changes: &mut Vec<Value>, path: &str, kind: &str, old: Value, new: Value, breaking: bool, reason: Option<String>) {
    let mut m = Map::new();
    m.insert("path".into(), json!(path));
    m.insert("kind".into(), json!(kind));
    m.insert("old".into(), old);
    m.insert("new".into(), new);
    m.insert("breaking".into(), json!(breaking));
    if let Some(r) = reason {
        m.insert("reason".into(), json!(r));
    }
    changes.push(Value::Object(m));
}

fn change_sort_key(c: &Value) -> String {
    format!(
        "{}|{}|{}|{}",
        s(c, "path"),
        s(c, "kind"),
        c.get("old").map(|v| v.to_string()).unwrap_or_default(),
        c.get("new").map(|v| v.to_string()).unwrap_or_default()
    )
}

fn classify(path: &str, kind: &str, old: &Value, new: &Value) -> (bool, Option<String>) {
    let br = |b: bool, r: &str| (b, Some(r.to_string()));
    if path == "id" {
        return br(true, "recipe_id_changed");
    }
    if path == "version" {
        let rel = semver_relation(old.as_str().unwrap_or(""), new.as_str().unwrap_or(""));
        return match rel {
            "major" => br(true, "major_version_bump"),
            "downgrade" => br(true, "version_downgrade"),
            "unknown" => br(true, "version_relation_unknown"),
            _ => br(false, "version_changed"),
        };
    }
    if path == "schema" {
        return br(true, "recipe_schema_changed");
    }
    if path == "form" {
        return br(true, "form_changed");
    }
    if path == "output_presets" || path.starts_with("output_presets.") || path.starts_with("output_presets[") {
        return match kind {
            "removed" => br(true, "output_preset_removed"),
            "added" => br(false, "output_preset_added"),
            _ => br(false, "output_preset_changed"),
        };
    }
    if path == "overrides" || path.starts_with("overrides.") || path.starts_with("overrides[") {
        return br(true, "overrides_changed");
    }
    if path == "title" {
        return br(false, "title_changed");
    }
    if path == "style_id" {
        return br(false, "style_changed");
    }
    if path == "compat" || path.starts_with("compat.") {
        return br(false, "compat_changed");
    }
    if path == "derived_from" || path.starts_with("derived_from.") {
        return br(false, "provenance_changed");
    }
    if let Some(rest) = path.strip_prefix("refs.") {
        let segs: Vec<&str> = rest.split('.').collect();
        let key = segs[0].split('[').next().unwrap_or(segs[0]);
        let is_array_ref = key == "modules" || key == "assets";
        if segs.len() == 1 {
            if kind == "added" {
                return if key == "protocol" { br(false, "ref_added") } else { br(true, "ref_added") };
            }
            if kind == "removed" {
                return br(true, "ref_removed");
            }
            return br(true, "ref_changed");
        }
        let field = if is_array_ref {
            if segs.len() == 2 {
                return match kind {
                    "added" => br(false, if key == "modules" { "module_added" } else { "asset_added" }),
                    "removed" => br(true, if key == "modules" { "module_removed" } else { "asset_removed" }),
                    _ => br(true, "ref_changed"),
                };
            }
            segs[2].split('[').next().unwrap_or(segs[2])
        } else {
            segs[1].split('[').next().unwrap_or(segs[1])
        };
        return match field {
            "id" => br(true, "ref_id_changed"),
            "version" => {
                let rel = semver_relation(old.as_str().unwrap_or(""), new.as_str().unwrap_or(""));
                if rel == "major" || rel == "downgrade" || rel == "unknown" {
                    br(true, "ref_version_incompatible")
                } else {
                    br(false, "ref_version_changed")
                }
            }
            "digest" | "sha256" | "tree" => br(true, "ref_digest_changed"),
            _ => br(false, "ref_field_changed"),
        };
    }
    if path == "parameter_schema" {
        return match kind {
            "added" => br(true, "parameter_schema_added"),
            "removed" => br(true, "parameter_schema_removed"),
            _ => br(true, "parameter_schema_changed"),
        };
    }
    if let Some(rest) = path.strip_prefix("parameter_schema.") {
        if rest == "required" {
            return match kind {
                "added" => br(true, "required_param_added"),
                "removed" => br(false, "required_param_removed"),
                _ => br(false, "required_reordered"),
            };
        }
        if rest == "additionalProperties" {
            return br(true, "additional_properties_changed");
        }
        if rest == "type" || rest == "$schema" {
            return br(true, "parameter_schema_changed");
        }
        if let Some(prest) = rest.strip_prefix("properties.") {
            let parts: Vec<&str> = prest.split('.').collect();
            if parts.len() == 1 {
                return match kind {
                    "added" => br(false, "param_added"),
                    "removed" => br(true, "param_removed"),
                    _ => br(true, "param_type_changed"),
                };
            }
            let kw = parts[1].split('[').next().unwrap_or(parts[1]);
            return match kw {
                "type" => match kind {
                    "added" => br(false, "param_type_widened"),
                    "removed" => br(true, "param_type_narrowed"),
                    _ => br(true, "param_type_changed"),
                },
                "enum" => match kind {
                    "added" => br(false, "enum_widened"),
                    "removed" => br(true, "enum_narrowed"),
                    _ => br(false, "enum_reordered"),
                },
                "const" => br(true, "const_changed"),
                "minimum" | "maximum" | "minLength" | "maxLength" | "pattern" => br(true, "param_constraint_changed"),
                "default" => br(true, "param_default_changed"),
                "title" | "description" | "examples" | "deprecated" => br(false, "param_annotation_changed"),
                _ => br(true, "param_schema_changed"),
            };
        }
        return br(true, "param_schema_changed");
    }
    match kind {
        "added" => br(false, "field_added"),
        "removed" => br(false, "field_removed"),
        _ => br(true, "field_changed"),
    }
}

fn key_field(a: &[Value], b: &[Value]) -> Option<&'static str> {
    if a.iter().chain(b.iter()).any(|v| !v.is_object()) {
        return None;
    }
    for k in ["id", "key"] {
        let mut ok = true;
        let mut seen: BTreeSet<&str> = BTreeSet::new();
        for v in a {
            match v.get(k).and_then(Value::as_str) {
                Some(x) if !x.is_empty() && seen.insert(x) => {}
                _ => {
                    ok = false;
                    break;
                }
            }
        }
        if ok {
            let mut seen_b: BTreeSet<&str> = BTreeSet::new();
            for v in b {
                match v.get(k).and_then(Value::as_str) {
                    Some(x) if !x.is_empty() && seen_b.insert(x) => {}
                    _ => {
                        ok = false;
                        break;
                    }
                }
            }
        }
        if ok {
            return Some(if k == "id" { "id" } else { "key" });
        }
    }
    None
}
fn diff_array(a: &[Value], b: &[Value], path: &str, changes: &mut Vec<Value>) {
    let all_scalar = a.iter().chain(b.iter()).all(|v| !v.is_object() && !v.is_array());
    if all_scalar {
        for old in a {
            if !b.contains(old) {
                let (bk, rs) = classify(path, "removed", old, &Value::Null);
                push_change(changes, path, "removed", old.clone(), Value::Null, bk, rs);
            }
        }
        for new in b {
            if !a.contains(new) {
                let (bk, rs) = classify(path, "added", &Value::Null, new);
                push_change(changes, path, "added", Value::Null, new.clone(), bk, rs);
            }
        }
        let ac: Vec<&Value> = a.iter().filter(|v| b.contains(v)).collect();
        let bc: Vec<&Value> = b.iter().filter(|v| a.contains(v)).collect();
        if ac != bc && !ac.is_empty() {
            let oldv = Value::Array(ac.into_iter().cloned().collect());
            let newv = Value::Array(bc.into_iter().cloned().collect());
            let (bk, rs) = classify(path, "changed", &oldv, &newv);
            push_change(changes, path, "changed", oldv, newv, bk, rs);
        }
        return;
    }
    if let Some(kf) = key_field(a, b) {
        let mut amap: BTreeMap<String, &Value> = BTreeMap::new();
        let mut bmap: BTreeMap<String, &Value> = BTreeMap::new();
        for v in a {
            amap.insert(s(v, kf).to_string(), v);
        }
        for v in b {
            bmap.insert(s(v, kf).to_string(), v);
        }
        let mut keys: BTreeSet<String> = BTreeSet::new();
        keys.extend(amap.keys().cloned());
        keys.extend(bmap.keys().cloned());
        for k in keys {
            let cp = format!("{path}.{k}");
            match (amap.get(&k), bmap.get(&k)) {
                (None, Some(nv)) => {
                    let (bk, rs) = classify(&cp, "added", &Value::Null, nv);
                    push_change(changes, &cp, "added", Value::Null, (*nv).clone(), bk, rs);
                }
                (Some(ov), None) => {
                    let (bk, rs) = classify(&cp, "removed", ov, &Value::Null);
                    push_change(changes, &cp, "removed", (*ov).clone(), Value::Null, bk, rs);
                }
                (Some(ov), Some(nv)) => {
                    if ov != nv {
                        diff_value(ov, nv, &cp, changes);
                    }
                }
                _ => {}
            }
        }
        return;
    }
    let max_len = a.len().max(b.len());
    for i in 0..max_len {
        let cp = format!("{path}[{i}]");
        match (a.get(i), b.get(i)) {
            (None, Some(nv)) => {
                let (bk, rs) = classify(&cp, "added", &Value::Null, nv);
                push_change(changes, &cp, "added", Value::Null, nv.clone(), bk, rs);
            }
            (Some(ov), None) => {
                let (bk, rs) = classify(&cp, "removed", ov, &Value::Null);
                push_change(changes, &cp, "removed", ov.clone(), Value::Null, bk, rs);
            }
            (Some(ov), Some(nv)) => {
                if ov != nv {
                    diff_value(ov, nv, &cp, changes);
                }
            }
            _ => {}
        }
    }
}

fn diff_value(old: &Value, new: &Value, path: &str, changes: &mut Vec<Value>) {
    if old == new {
        return;
    }
    match (old, new) {
        (Value::Object(a), Value::Object(b)) => {
            let mut keys: BTreeSet<&String> = BTreeSet::new();
            keys.extend(a.keys());
            keys.extend(b.keys());
            for k in keys {
                let p = join_path(path, k);
                match (a.get(k), b.get(k)) {
                    (None, Some(nv)) => {
                        let (bk, rs) = classify(&p, "added", &Value::Null, nv);
                        push_change(changes, &p, "added", Value::Null, nv.clone(), bk, rs);
                    }
                    (Some(ov), None) => {
                        let (bk, rs) = classify(&p, "removed", ov, &Value::Null);
                        push_change(changes, &p, "removed", ov.clone(), Value::Null, bk, rs);
                    }
                    (Some(ov), Some(nv)) => diff_value(ov, nv, &p, changes),
                    _ => {}
                }
            }
        }
        (Value::Array(a), Value::Array(b)) => diff_array(a, b, path, changes),
        _ => {
            let (bk, rs) = classify(path, "changed", old, new);
            push_change(changes, path, "changed", old.clone(), new.clone(), bk, rs);
        }
    }
}

/// 两版 recipe（nf-recipe/1）结构 diff → nf-recipe-diff/1（纯函数；只读）。
pub fn diff_recipes(old: &Value, new: &Value) -> Result<Value, CoreError> {
    for (side, r) in [("from", old), ("to", new)] {
        if let Some(first) = validate("nf-recipe", r).first() {
            return Err(CoreError::new("NF-MIG-001")
                .with_message(format!("{side} recipe 不满足 nf-recipe/1：{}（path={}）", first.message, first.path))
                .at(first.path.clone())
                .with_exit(1));
        }
    }
    let old_digest = digest_value(old).map_err(|e| err("NF-MIG-027", format!("from recipe 不可 canonical：{}", e.message)))?;
    let new_digest = digest_value(new).map_err(|e| err("NF-MIG-027", format!("to recipe 不可 canonical：{}", e.message)))?;
    let mut changes: Vec<Value> = Vec::new();
    diff_value(old, new, "", &mut changes);
    changes.sort_by_key(|c| change_sort_key(c));
    let same = old_digest == new_digest;
    let same_version_diff = s(old, "version") == s(new, "version") && !same;
    let mut reasons: BTreeSet<String> = BTreeSet::new();
    if same_version_diff {
        reasons.insert("same_version_different_digest".into());
    }
    if s(old, "id") != s(new, "id") {
        reasons.insert("recipe_id_changed".into());
    }
    if s(old, "version") != s(new, "version") {
        match semver_relation(s(old, "version"), s(new, "version")) {
            "major" => {
                reasons.insert("major_version_bump".into());
            }
            "downgrade" => {
                reasons.insert("version_downgrade".into());
            }
            "unknown" => {
                reasons.insert("version_relation_unknown".into());
            }
            _ => {}
        }
    }
    for c in &changes {
        if c.get("breaking").and_then(Value::as_bool) == Some(true) {
            if let Some(r) = c.get("reason").and_then(Value::as_str) {
                reasons.insert(r.to_string());
            }
        }
    }
    let breaking = !reasons.is_empty();
    let reasons_vec: Vec<String> = reasons.into_iter().collect();
    let mut diff = json!({
        "schema": DIFF_VALUE,
        "from": {"recipe_id": s(old, "id"), "version": s(old, "version"), "digest": old_digest},
        "to": {"recipe_id": s(new, "id"), "version": s(new, "version"), "digest": new_digest},
        "same": same,
        "same_version_diff_digest": same_version_diff,
        "changes": changes,
        "severity": {"breaking": breaking, "compatible": !breaking, "reasons": reasons_vec},
    });
    let dd = digest_value(&diff).map_err(|e| err("NF-MIG-027", format!("diff 不可 canonical：{}", e.message)))?;
    diff["diff_digest"] = json!(dd);
    if let Some(first) = validate(DIFF_SCHEMA, &diff).first() {
        return Err(err("NF-MIG-002", format!("recipe-diff 产物未过 schema 自检：{}（path={}）", first.message, first.path)));
    }
    Ok(diff)
}

/// op recipe-diff：{from: nf-recipe/1, to: nf-recipe/1} → nf-recipe-diff/1。
pub fn recipe_diff_op(req: &Value) -> OpOutcome {
    let old = req_value(req, "from")?;
    let new = req_value(req, "to")?;
    Ok((0, diff_recipes(old, new)?))
}

// ---------------------------------------------------------------- fs / order / recipe helpers

fn read_json_file(path: &Path, code: &str, what: &str) -> Result<Value, CoreError> {
    let bytes = fs::read(path).map_err(|e| {
        CoreError::new(code).with_message(format!("读取 {what} 失败（{}）：{e}", path.display()))
    })?;
    crate::canonical::parse_json_bytes(&bytes).map_err(|e| {
        CoreError::new(code).with_message(format!("{what} 不是合法 JSON（{}）：{}", path.display(), e.message))
    })
}

fn write_atomic(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| err("NF-MIG-023", format!("创建目录失败（{}）：{e}", parent.display())))?;
    }
    let mut tmp = path.as_os_str().to_os_string();
    tmp.push(".tmp");
    let tmp = PathBuf::from(tmp);
    crate::fsutil::write_bytes(&tmp, bytes).map_err(|e| err("NF-MIG-023", format!("写临时文件失败（{}）：{}", tmp.display(), e.message)))?;
    fs::rename(&tmp, path).map_err(|e| {
        let _ = fs::remove_file(&tmp);
        err("NF-MIG-023", format!("替换文件失败（{}）：{e}", path.display()))
    })
}

fn valid_order_id(v: &str) -> bool {
    let b = v.as_bytes();
    if !v.starts_with("po_") || !(5..=66).contains(&b.len()) {
        return false;
    }
    (b[3].is_ascii_lowercase() || b[3].is_ascii_digit())
        && b[3..].iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'-')
}

fn valid_migration_id(v: &str) -> bool {
    v.len() == 20 && v.starts_with("rmg_") && v[4..].bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

fn recipe_digest(r: &Value) -> Result<String, CoreError> {
    digest_value(r).map_err(|e| err("NF-MIG-027", format!("recipe 不可 canonical：{}", e.message)))
}

fn order_recipe(order: &Value) -> Result<(String, String, String), CoreError> {
    let r = order
        .get("recipe")
        .filter(|v| v.is_object())
        .ok_or_else(|| err("NF-MIG-009", "生产单没有引用 recipe（recipe=null），不能迁移做法"))?;
    let id = s(r, "id").to_string();
    let ver = s(r, "version").to_string();
    let dig = s(r, "digest").to_string();
    if id.is_empty() || ver.is_empty() || !is_hex64(&dig) {
        return Err(err("NF-MIG-009", "order.recipe 缺少合法 id/version/digest"));
    }
    Ok((id, ver, dig))
}

fn sorted_json_files(dir: &Path) -> Vec<PathBuf> {
    let mut paths: Vec<PathBuf> = match fs::read_dir(dir) {
        Ok(rd) => rd
            .flatten()
            .map(|e| e.path())
            .filter(|p| p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json"))
            .collect(),
        Err(_) => Vec::new(),
    };
    paths.sort();
    paths
}

/// 按 id + version + canonical digest 精确找 recipe 快照；找不到返回 None（不猜版本、不 fallback）。
fn find_recipe_in(root: &Path, id: &str, version: &str, digest: &str) -> Option<Value> {
    for p in sorted_json_files(&root.join("recipes")) {
        let Ok(v) = read_json_file(&p, "NF-MIG-007", "recipe 快照") else { continue };
        if s(&v, "id") == id && s(&v, "version") == version {
            if let Ok(d) = digest_value(&v) {
                if d == digest {
                    return Some(v);
                }
            }
        }
    }
    None
}

fn load_recipes(root: &Path) -> Vec<(String, Value)> {
    let mut out: Vec<(String, Value)> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    for p in sorted_json_files(&root.join("recipes")) {
        let Ok(v) = read_json_file(&p, "NF-MIG-007", "recipe 快照") else { continue };
        if validate("nf-recipe", &v).first().is_some() {
            continue;
        }
        if let Ok(d) = digest_value(&v) {
            if seen.insert(d.clone()) {
                out.push((d, v));
            }
        }
    }
    out
}

struct OrderLoc {
    doc: Value,
    canonical: String,
    revision: i64,
    is_current: bool,
}

fn load_order_at(root: &Path, order_id: &str, revision: Option<i64>) -> Result<OrderLoc, CoreError> {
    if !valid_order_id(order_id) {
        return Err(err("NF-MIG-006", format!("order_id 不合法：{order_id}")));
    }
    let head_path = root.join("orders").join(format!("{order_id}.json"));
    if !head_path.is_file() {
        return Err(err("NF-MIG-006", format!("生产单不存在：{}（找不到 {}）", order_id, head_path.display())));
    }
    let head = read_json_file(&head_path, "NF-MIG-006", "生产单")?;
    if let Some(first) = validate("nf-production-order", &head).first() {
        return Err(err("NF-MIG-006", format!("生产单不满足 nf-production-order/1：{}（path={}）", first.message, first.path)));
    }
    let head_rev = head.get("revision").and_then(Value::as_i64).unwrap_or(0);
    let head_canonical = digest_value(&head).map_err(|e| err("NF-MIG-027", format!("生产单不可 canonical：{}", e.message)))?;
    match revision {
        None => Ok(OrderLoc { doc: head, canonical: head_canonical, revision: head_rev, is_current: true }),
        Some(r) if r == head_rev => Ok(OrderLoc { doc: head, canonical: head_canonical, revision: head_rev, is_current: true }),
        Some(r) if r < head_rev => {
            let p = root.join("orders").join("revisions").join(order_id).join(format!("r{r}.json"));
            if !p.is_file() {
                return Err(err("NF-MIG-006", format!("旧 revision 快照不存在：{}", p.display())));
            }
            let doc = read_json_file(&p, "NF-MIG-006", "旧 revision 快照")?;
            if let Some(first) = validate("nf-production-order", &doc).first() {
                return Err(err("NF-MIG-006", format!("旧 revision r{r} 不满足 nf-production-order/1：{}", first.message)));
            }
            if doc.get("revision").and_then(Value::as_i64) != Some(r) {
                return Err(err("NF-MIG-006", format!("旧 revision 快照 r{r}.json 内 revision 字段不一致")));
            }
            let canonical = digest_value(&doc).map_err(|e| err("NF-MIG-027", format!("旧 revision 不可 canonical：{}", e.message)))?;
            Ok(OrderLoc { doc, canonical, revision: r, is_current: false })
        }
        Some(r) => Err(err("NF-MIG-006", format!("revision {r} 大于当前 head revision {head_rev}"))),
    }
}

fn order_ref_of(order: &Value, canonical: &str) -> Value {
    json!({
        "order_id": s(order, "id"),
        "revision": order.get("revision").cloned().unwrap_or(json!(1)),
        "canonical_digest": canonical,
    })
}

fn lock_digest_of(root: &Path, order: &Value) -> Option<String> {
    if let Some(runs) = order.get("runs").and_then(Value::as_array) {
        for r in runs.iter().rev() {
            if let Some(d) = r.get("lock_digest").and_then(Value::as_str) {
                if is_hex64(d) {
                    return Some(d.to_string());
                }
            }
        }
    }
    let id = s(order, "id");
    let hp = root.join("locks").join(id).join("head.json");
    if hp.is_file() {
        if let Ok(head) = read_json_file(&hp, "NF-MIG-027", "lock head") {
            if s(&head, "order_canonical_digest") == digest_value(order).unwrap_or_default().as_str() {
                if let Some(rel) = head.get("lock_path").and_then(Value::as_str) {
                    let p = root.join(rel);
                    if let Ok(lock) = read_json_file(&p, "NF-MIG-027", "运行锁") {
                        if let Some(d) = lock.get("lock_digest").and_then(Value::as_str) {
                            if is_hex64(d) {
                                return Some(d.to_string());
                            }
                        }
                    }
                }
            }
        }
    }
    None
}

// ---------------------------------------------------------------- preview (S2)

fn schema_of(recipe: &Value) -> Option<&Value> {
    recipe.get("parameter_schema").filter(|v| v.is_object())
}

fn schema_digest(schema: &Value) -> String {
    digest_allow_float(schema)
}

fn param_check(schema: &Value, values: &Value) -> Result<Value, CoreError> {
    let (_exit, chk) = crate::param::param_validate(&json!({"schema": schema, "values": values}))?;
    Ok(chk)
}

struct PlanCheck {
    can_build: String,
    can_build_digest: Option<String>,
    dry_run_verdict: Option<String>,
    dry_run_digest: Option<String>,
    would_plan_digest: Option<String>,
    blockers: Vec<Value>,
}

fn run_plan_checks(order: &Value, plan: Option<&Value>, inventory: Option<&Value>) -> PlanCheck {
    let mut pc = PlanCheck {
        can_build: "unknown".into(),
        can_build_digest: None,
        dry_run_verdict: None,
        dry_run_digest: None,
        would_plan_digest: None,
        blockers: Vec::new(),
    };
    let Some(plan) = plan else { return pc };
    if !plan.is_object() {
        pc.blockers.push(issue("NF-MIG-020", "$.plan", "装配计划必须是 JSON object（nf-assembly-plan/2）", "给合法 nf-assembly-plan/2 计划 JSON"));
        return pc;
    }
    let mut creq = Map::new();
    creq.insert("order".into(), order.clone());
    creq.insert("plan".into(), plan.clone());
    if let Some(inv) = inventory {
        creq.insert("inventory".into(), inv.clone());
    }
    match crate::can_build::order_can_build(&Value::Object(creq)) {
        Ok((_, cb)) => {
            let v = s(&cb, "verdict");
            pc.can_build = match v {
                "can_build" => "yes",
                "cannot_build" => "no",
                _ => "unknown",
            }
            .to_string();
            pc.can_build_digest = cb.get("can_build_digest").and_then(Value::as_str).map(String::from);
            if v == "cannot_build" {
                let arr = cb.get("blockers").and_then(Value::as_array).cloned().unwrap_or_default();
                let first = arr.first();
                let msg = first
                    .and_then(|b| b.get("message").and_then(Value::as_str))
                    .map(|m| format!("can_build 不可满足（{} 条阻断）：{m}", arr.len()))
                    .unwrap_or_else(|| format!("can_build 不可满足（{} 条阻断）", arr.len()));
                let fix = first
                    .and_then(|b| b.get("fix_options").and_then(Value::as_array))
                    .and_then(|a| a.first())
                    .and_then(|f| f.get("action").and_then(Value::as_str))
                    .map(|a| format!("按 can-build blockers[].fix_options 修复（如 {a}）"))
                    .unwrap_or_else(|| "按 order can-build 的 blockers[].fix_options 补齐/换候选".to_string());
                pc.blockers.push(issue("NF-MIG-019", "$.preview.can_build", msg, fix));
            }
        }
        Err(e) => {
            pc.can_build = "unknown".into();
            let fix = if e.fix.is_empty() { "给合法 order / nf-assembly-plan/2 后重试".to_string() } else { e.fix.clone() };
            pc.blockers.push(issue("NF-MIG-019", "$.preview.can_build", format!("can_build 预检失败：{}", e.message), fix));
        }
    }
    let dreq = json!({"order": order, "plan": plan});
    match crate::dry_run::assemble_dry_run(&dreq) {
        Ok((_, d)) => {
            pc.dry_run_verdict = d.get("verdict").and_then(Value::as_str).map(String::from);
            pc.dry_run_digest = d.get("dry_run_digest").and_then(Value::as_str).map(String::from);
            pc.would_plan_digest = d.get("plan_digest").and_then(Value::as_str).map(String::from);
            if pc.dry_run_verdict.as_deref() != Some("ready") {
                let arr = d.get("blocking").and_then(Value::as_array).cloned().unwrap_or_default();
                let mut pushed = 0;
                for b in arr.iter().take(8) {
                    pc.blockers.push(issue(
                        "NF-MIG-020",
                        b.get("path").and_then(Value::as_str).unwrap_or("$.dry_run"),
                        b.get("message").and_then(Value::as_str).unwrap_or("装配干跑未 ready").to_string(),
                        b.get("fix").and_then(Value::as_str).unwrap_or("按 dry-run blocking[].fix 修计划/输入").to_string(),
                    ));
                    pushed += 1;
                }
                if pushed == 0 {
                    pc.blockers.push(issue("NF-MIG-020", "$.dry_run", "装配干跑未 ready（无 blocking 明细）", "按 dry-run 结果修计划/输入后重新 preview"));
                }
            }
        }
        Err(e) => {
            pc.dry_run_verdict = Some("blocked".into());
            let fix = if e.fix.is_empty() { "给合法 nf-assembly-plan/2 计划".to_string() } else { e.fix.clone() };
            pc.blockers.push(issue("NF-MIG-020", "$.plan", format!("装配干跑失败：{}", e.message), fix));
        }
    }
    pc
}

struct PreviewParams<'a> {
    root: &'a Path,
    order: &'a Value,
    order_ref: Value,
    is_current: bool,
    check_state: bool,
    old_recipe: &'a Value,
    new_recipe: &'a Value,
    params_override: Option<&'a Value>,
    plan: Option<&'a Value>,
    inventory: Option<&'a Value>,
    at: &'a str,
    rollback_mode: bool,
    rollback_of: Option<&'a str>,
    candidate_order: Option<&'a Value>,
}

fn build_preview(p: &PreviewParams) -> Result<Value, CoreError> {
    let old_digest = recipe_digest(p.old_recipe)?;
    let new_digest = recipe_digest(p.new_recipe)?;
    if old_digest == new_digest {
        return Err(err("NF-MIG-005", "新 recipe 与旧 recipe 的 canonical digest 相同，没有可迁移的变更"));
    }
    let diff = diff_recipes(p.old_recipe, p.new_recipe)?;
    let diff_digest = s(&diff, "diff_digest").to_string();

    let mut blockers: Vec<Value> = Vec::new();
    if p.check_state && !p.is_current {
        blockers.push(issue(
            "NF-MIG-018",
            "$.order_ref.revision",
            format!("预览/迁移的是旧 revision {}，不是当前 head revision", p.order["revision"]),
            "对当前 revision 的旧单操作；旧快照只作只读历史",
        ));
    }
    if p.check_state && s(p.order, "state") != "released" {
        blockers.push(issue(
            "NF-MIG-011",
            "$.state",
            format!("生产单 state={} 不允许迁移（仅 released 的当前 revision 可迁移）", s(p.order, "state")),
            "draft 先 release；closed/archived 只读保留，新建生产单使用新版 recipe",
        ));
    }
    if s(p.new_recipe, "id") != s(p.old_recipe, "id") {
        blockers.push(issue(
            "NF-MIG-004",
            "$.to.recipe_id",
            format!("新 recipe id={} 与旧 recipe id={} 不一致", s(p.new_recipe, "id"), s(p.old_recipe, "id")),
            "只迁移同一 recipe id 的新版本；换 id 请新建生产单",
        ));
    }
    if !p.rollback_mode && s(p.new_recipe, "version") == s(p.old_recipe, "version") {
        blockers.push(issue(
            "NF-MIG-003",
            "$.to.version",
            format!("同 version 异 digest：旧 {} vs 新 {}（不能当作同一版本迁移）", old_digest, new_digest),
            "显式升级到新 version 后再迁移；同版本不同内容不冒充兼容",
        ));
    }
    if !p.rollback_mode && semver_relation(s(p.old_recipe, "version"), s(p.new_recipe, "version")) == "downgrade" {
        blockers.push(issue(
            "NF-MIG-022",
            "$.to.version",
            format!("目标版本 {} 低于当前版本 {}", s(p.new_recipe, "version"), s(p.old_recipe, "version")),
            "选择更高版本的新 recipe；要回退已迁移的单请用 recipe migrate rollback",
        ));
    }

    let old_schema = schema_of(p.old_recipe);
    let new_schema = schema_of(p.new_recipe);
    let old_params = p.order.get("parameters").cloned().unwrap_or_else(|| json!({}));
    let candidate = match p.params_override {
        Some(v) => v.clone(),
        None => old_params.clone(),
    };
    let params_source = if p.params_override.is_some() {
        if p.rollback_mode { "baseline" } else { "request" }
    } else {
        "order"
    };
    let mut param_issues: Vec<Value> = Vec::new();
    let mut effective = candidate.clone();
    let mut defaulted: Vec<String> = Vec::new();
    let mut new_parameters_digest: Option<String> = None;
    let new_schema_dig = new_schema.map(schema_digest);
    if let Some(sch) = new_schema {
        match param_check(sch, &candidate) {
            Ok(chk) => {
                if let Some(a) = chk.get("issues").and_then(Value::as_array) {
                    for i in a {
                        param_issues.push(i.clone());
                    }
                }
                if chk.get("ok").and_then(Value::as_bool) == Some(true) {
                    new_parameters_digest = chk.get("parameters_digest").and_then(Value::as_str).map(String::from);
                }
                effective = chk.get("effective").cloned().unwrap_or_else(|| candidate.clone());
                if let Some(a) = chk.get("defaulted").and_then(Value::as_array) {
                    for d in a {
                        if let Some(x) = d.as_str() {
                            defaulted.push(x.to_string());
                        }
                    }
                }
                for i in param_issues.iter_mut() {
                    let mut need_code = i.get("code").and_then(Value::as_str).map(|x| x.is_empty()).unwrap_or(true);
                    let mut need_path = i.get("path").and_then(Value::as_str).map(|x| x.is_empty()).unwrap_or(true);
                    let mut need_msg = i.get("message").and_then(Value::as_str).map(|x| x.is_empty()).unwrap_or(true);
                    let mut need_fix = i.get("fix").and_then(Value::as_str).map(|x| x.is_empty()).unwrap_or(true);
                    if need_code { i["code"] = json!("NF-PARAM-001"); need_code = false; }
                    if need_path { i["path"] = json!("$.parameters"); need_path = false; }
                    if need_msg { i["message"] = json!("参数校验未通过"); need_msg = false; }
                    if need_fix { i["fix"] = json!("按新 recipe.parameter_schema 修正参数后重新 preview"); need_fix = false; }
                    let _ = (need_code, need_path, need_msg, need_fix);
                }
            }
            Err(e) => {
                blockers.push(issue(
                    "NF-MIG-008",
                    "$.to.parameter_schema",
                    format!("新 recipe.parameter_schema 校验失败：{}", e.message),
                    if e.fix.is_empty() { "按 nf-param-check 支持的 JSON Schema 子集修正 parameter_schema".to_string() } else { e.fix.clone() },
                ));
            }
        }
    }
    let old_parameters_digest = match old_schema {
        Some(sch) => match param_check(sch, &old_params) {
            Ok(chk) if chk.get("ok").and_then(Value::as_bool) == Some(true) => chk.get("parameters_digest").and_then(Value::as_str).map(String::from),
            _ => None,
        },
        None => Some(digest_allow_float(&old_params)),
    };
    let old_schema_dig = old_schema.map(schema_digest);

    // 真实模拟迁移后的合法 revision（revise -> edit -> release，纯内存不写盘）；can-build/dry-run 必须对合法 order 计算。
    // 回滚预览由调用方传入已构造并验证的恢复候选（restore_order_from_baseline）。
    let mut pc = PlanCheck {
        can_build: "unknown".into(),
        can_build_digest: None,
        dry_run_verdict: None,
        dry_run_digest: None,
        would_plan_digest: None,
        blockers: Vec::new(),
    };
    if blockers.is_empty() {
        let built: Result<Value, CoreError> = if let Some(c) = p.candidate_order {
            Ok(c.clone())
        } else {
            // 预览的 can_build/dry-run 预判必须与时间无关：模拟 revision 用订单自身的 updated_at（稳定），
            // 不用 preview 的 at；否则同输入在不同时刻 preview 会得到不同 digest，expected_preview_digest 无法跨时刻应用。
            let cand_at = if s(p.order, "updated_at").is_empty() { "preview".to_string() } else { s(p.order, "updated_at").to_string() };
            build_migrated_order(p.order, p.new_recipe, &new_digest, &candidate, new_schema_dig.as_deref(), &cand_at)
        };
        match built {
            Ok(cand) => {
                pc = run_plan_checks(&cand, p.plan, p.inventory);
                for b in &pc.blockers {
                    blockers.push(b.clone());
                }
            }
            Err(e) => {
                blockers.push(issue(
                    "NF-MIG-011",
                    "$.state",
                    format!("无法构造迁移后的合法 revision：{}", e.message),
                    if e.fix.is_empty() { "按 blockers[].fix 修生产单状态/字段后重新 preview".to_string() } else { e.fix.clone() },
                ));
            }
        }
    }
    let impact = if !blockers.is_empty() {
        "blocked"
    } else if !param_issues.is_empty() {
        "needs_changes"
    } else {
        "compatible"
    };

    let preview = json!({
        "impact": impact,
        "param_issues": param_issues,
        "blockers": blockers,
        "can_build": pc.can_build,
        "can_build_digest": pc.can_build_digest,
        "would_plan_digest": pc.would_plan_digest,
        "dry_run_digest": pc.dry_run_digest,
        "dry_run_verdict": pc.dry_run_verdict,
        "old_schema_digest": old_schema_dig,
        "new_schema_digest": new_schema_dig,
        "old_parameters_digest": old_parameters_digest,
        "new_parameters_digest": new_parameters_digest,
        "parameters_source": params_source,
        "parameters": candidate,
        "effective_parameters": effective,
        "defaulted": defaulted,
        "old_lock_digest": lock_digest_of(p.root, p.order),
    });

    let old_ref = json!({"recipe_id": s(p.old_recipe, "id"), "version": s(p.old_recipe, "version"), "digest": old_digest});
    let new_ref = json!({"recipe_id": s(p.new_recipe, "id"), "version": s(p.new_recipe, "version"), "digest": new_digest});
    let order_ref = p.order_ref.clone();
    let created_at = if p.at.is_empty() { "preview" } else { p.at };
    let rec = json!({
        "schema": MIGRATION_VALUE,
        "id": "",
        "state": "preview",
        "order_ref": order_ref,
        "from": old_ref,
        "to": new_ref,
        "diff": diff,
        "diff_digest": diff_digest,
        "preview": preview,
        "decision": Value::Null,
        "applied": Value::Null,
        "rollback_of": p.rollback_of,
        "rolled_back_by": Value::Null,
        "derived_from": {
            "old_order_ref": p.order_ref,
            "old_recipe_digest": old_digest,
            "new_recipe_digest": new_digest,
            "diff_digest": diff_digest,
        },
        "created_at": created_at,
        "migration_digest": "",
    });
    seal_record(rec)
}

fn migration_digest(record: &Value) -> Result<String, CoreError> {
    let mut core = Map::new();
    for k in ["schema", "order_ref", "from", "to", "diff", "diff_digest", "preview", "applied", "rollback_of", "derived_from"] {
        core.insert(k.to_string(), record.get(k).cloned().unwrap_or(Value::Null));
    }
    match record.get("decision") {
        Some(Value::Object(d)) => {
            let mut dec = Map::new();
            for k in ["kind", "by", "reason"] {
                dec.insert(k.to_string(), d.get(k).cloned().unwrap_or(Value::Null));
            }
            core.insert("decision".into(), Value::Object(dec));
        }
        _ => {
            core.insert("decision".into(), Value::Null);
        }
    }
    digest_value(&Value::Object(core)).map_err(|e| err("NF-MIG-027", format!("迁移记录不可 canonical：{}", e.message)))
}

fn seal_record(mut rec: Value) -> Result<Value, CoreError> {
    rec["id"] = json!("");
    rec["migration_digest"] = json!("");
    let d = migration_digest(&rec)?;
    rec["migration_digest"] = json!(d);
    rec["id"] = json!(format!("rmg_{}", &d[..16]));
    if let Some(first) = validate(MIGRATION_SCHEMA, &rec).first() {
        return Err(err("NF-MIG-002", format!("recipe-migration 产物未过 schema 自检：{}（path={}）", first.message, first.path)));
    }
    Ok(rec)
}

fn verify_migration_self(rec: &Value) -> Result<String, CoreError> {
    if let Some(first) = validate(MIGRATION_SCHEMA, rec).first() {
        return Err(err("NF-MIG-016", format!("迁移记录不是合法 nf-recipe-migration/1：{}（path={}）", first.message, first.path)));
    }
    let computed = migration_digest(rec)?;
    let want_id = format!("rmg_{}", &computed[..16]);
    if rec["migration_digest"].as_str() != Some(computed.as_str()) || rec["id"].as_str() != Some(want_id.as_str()) {
        return Err(err("NF-MIG-024", format!("迁移记录摘要复算不一致：记录={} 复算={computed}", s(rec, "migration_digest"))));
    }
    Ok(computed)
}

fn prepare_preview_inputs(root: &Path, order_id: &str, revision: Option<i64>, new_recipe: &Value) -> Result<(OrderLoc, Value), CoreError> {
    let loc = load_order_at(root, order_id, revision)?;
    let (rid, rver, rdig) = order_recipe(&loc.doc)?;
    let old_recipe = find_recipe_in(root, &rid, &rver, &rdig).ok_or_else(|| {
        err("NF-MIG-007", format!("旧 recipe 快照缺失或 digest 与 order.recipe 不一致（id={rid} version={rver} digest={rdig}）；不猜版本"))
    })?;
    if let Some(first) = validate("nf-recipe", new_recipe).first() {
        return Err(err("NF-MIG-008", format!("新 recipe 不满足 nf-recipe/1：{}（path={}）", first.message, first.path)));
    }
    let nd = recipe_digest(new_recipe)?;
    if find_recipe_in(root, s(new_recipe, "id"), s(new_recipe, "version"), &nd).is_none() {
        return Err(err(
            "NF-MIG-008",
            format!("新 recipe 未在 recipes 目录显式登记精确快照（id={} version={} digest={nd}）", s(new_recipe, "id"), s(new_recipe, "version")),
        ));
    }
    Ok((loc, old_recipe))
}

// ---------------------------------------------------------------- migration ops (S2/S3)

fn migration_path(root: &Path, id: &str) -> PathBuf {
    root.join("recipe-migrations").join(format!("{id}.json"))
}

fn load_migration(root: &Path, id: &str) -> Result<Value, CoreError> {
    if !valid_migration_id(id) {
        return Err(err("NF-MIG-016", format!("migration_id 不合法：{id}")));
    }
    let p = migration_path(root, id);
    if !p.is_file() {
        return Err(err("NF-MIG-016", format!("迁移记录不存在：{}", p.display())));
    }
    let rec = read_json_file(&p, "NF-MIG-016", "迁移记录")?;
    verify_migration_self(&rec)?;
    Ok(rec)
}

struct LockGuard {
    path: PathBuf,
    active: bool,
}

impl Drop for LockGuard {
    fn drop(&mut self) {
        if self.active {
            let _ = fs::remove_file(&self.path);
        }
    }
}

fn acquire_order_lock(root: &Path, order_id: &str) -> Result<LockGuard, CoreError> {
    if !valid_order_id(order_id) {
        return Err(err("NF-MIG-006", format!("order_id 不合法：{order_id}")));
    }
    let dir = root.join("orders");
    fs::create_dir_all(&dir).map_err(|e| err("NF-MIG-023", format!("创建 orders 目录失败：{e}")))?;
    let path = dir.join(format!("{order_id}.lock"));
    match fs::OpenOptions::new().write(true).create_new(true).open(&path) {
        Ok(mut f) => {
            use std::io::Write;
            let _ = write!(f, "{{\"pid\":{},\"kind\":\"recipe-migration\"}}", std::process::id());
            Ok(LockGuard { path, active: true })
        }
        Err(e) => Err(err(
            "NF-MIG-021",
            format!("生产单 {order_id} 正被另一个写入者锁住（{}）；或锁文件不可创建：{e}", path.display()),
        )),
    }
}

fn reject_preview(rec: &Value) -> CoreError {
    let preview = &rec["preview"];
    if let Some(a) = preview["param_issues"].as_array() {
        if let Some(i) = a.first() {
            return CoreError::new("NF-MIG-012")
                .with_message(format!(
                    "新 schema 参数校验未通过（{} 条）：{} {}",
                    a.len(),
                    i["message"].as_str().unwrap_or(""),
                    i["path"].as_str().unwrap_or("")
                ))
                .at(i["path"].as_str().unwrap_or("$.parameters").to_string())
                .with_fix(i["fix"].as_str().unwrap_or("按 param_issues[].fix 修正参数后重新 preview").to_string());
        }
    }
    if let Some(a) = preview["blockers"].as_array() {
        if let Some(b) = a.first() {
            let code = b["code"]
                .as_str()
                .filter(|c| c.starts_with("NF-MIG-"))
                .unwrap_or("NF-MIG-019");
            return CoreError::new(code)
                .with_message(b["message"].as_str().unwrap_or("迁移预览被阻断").to_string())
                .at(b["path"].as_str().unwrap_or("$").to_string())
                .with_fix(b["fix"].as_str().unwrap_or("按 blockers[].fix 修复后重新 preview").to_string());
        }
    }
    CoreError::new("NF-MIG-019").with_message("迁移预览被阻断")
}

/// op recipe-migration-preview：{root, order_id, new_recipe, revision?, parameters?, plan?, inventory?, at?}
/// 或 {root, migration_id, plan?, inventory?}（回滚预览）→ nf-recipe-migration/1（state=preview；只读，不写盘）。
pub fn recipe_migration_preview_op(req: &Value) -> OpOutcome {
    let root = PathBuf::from(req_str(req, "root")?);
    let plan = opt_obj(req, "plan")?;
    let inventory = opt_obj(req, "inventory")?;
    if let Some(mid) = opt_str(req, "migration_id")? {
        let m1 = load_migration(&root, mid)?;
        let at = opt_str(req, "at")?.unwrap_or("preview");
        let rv = rollback_preview_for(&root, &m1, plan, inventory, at)?;
        return Ok((0, rv));
    }
    let order_id = req_str(req, "order_id")?;
    let new_recipe = req_value(req, "new_recipe")?;
    let revision = opt_i64(req, "revision")?;
    let params = opt_params(req)?;
    let at = opt_str(req, "at")?.unwrap_or("preview");
    let (loc, old_recipe) = prepare_preview_inputs(&root, order_id, revision, new_recipe)?;
    let canonical = loc.canonical.clone();
    let p = PreviewParams {
        root: &root,
        order: &loc.doc,
        order_ref: order_ref_of(&loc.doc, &canonical),
        is_current: loc.is_current,
        check_state: true,
        old_recipe: &old_recipe,
        new_recipe,
        params_override: params,
        plan,
        inventory,
        at: &at,
        rollback_mode: false,
        rollback_of: None,
        candidate_order: None,
    };
    let rec = build_preview(&p)?;
    Ok((0, rec))
}

fn build_migrated_order(
    order: &Value,
    new_recipe: &Value,
    new_digest: &str,
    candidate_params: &Value,
    new_schema_dig: Option<&str>,
    at: &str,
) -> Result<Value, CoreError> {
    let rev = order.get("revision").and_then(Value::as_i64).unwrap_or(1);
    let mut doc = po::revise(order.clone(), Some(rev), at, "migration")?;
    if let Some(o) = doc.as_object_mut() {
        o.insert("runs".into(), json!([]));
    }
    let mut patch = Map::new();
    patch.insert("recipe".into(), json!({"id": s(new_recipe, "id"), "version": s(new_recipe, "version"), "digest": new_digest}));
    patch.insert("parameters".into(), candidate_params.clone());
    patch.insert(
        "parameter_schema_digest".into(),
        match new_schema_dig {
            Some(d) => json!(d),
            None => Value::Null,
        },
    );
    let doc = po::edit_draft(doc, &Value::Object(patch), at, "migration")?;
    let doc = po::release(doc, at, "migration")?;
    Ok(doc)
}

fn migrate_applied_json(
    order_id: &str,
    new_doc: &Value,
    new_canonical: &str,
    from_digest: &str,
    to_digest: &str,
    pv: &Value,
    pc: &PlanCheck,
) -> Value {
    json!({
        "new_order_ref": {
            "order_id": order_id,
            "revision": new_doc.get("revision").cloned().unwrap_or(json!(1)),
            "canonical_digest": new_canonical,
            "release_digest": new_doc.get("release_digest").cloned().unwrap_or(Value::Null),
        },
        "old_recipe_digest": from_digest,
        "new_recipe_digest": to_digest,
        "old_parameters_digest": pv["old_parameters_digest"].clone(),
        "new_parameters_digest": pv["new_parameters_digest"].clone(),
        "old_schema_digest": pv["old_schema_digest"].clone(),
        "new_schema_digest": pv["new_schema_digest"].clone(),
        "old_lock_digest": pv["old_lock_digest"].clone(),
        "new_lock_digest": Value::Null,
        "release_digest": new_doc.get("release_digest").cloned().unwrap_or(Value::Null),
        "verification": {
            "param_ok": true,
            "can_build": pc.can_build,
            "can_build_digest": pc.can_build_digest,
            "dry_run_verdict": pc.dry_run_verdict,
            "dry_run_digest": pc.dry_run_digest,
        },
    })
}

fn persist_migration(root: &Path, order_id: &str, old_doc: &Value, new_doc: &Value, rec: &Value) -> Result<(), CoreError> {
    let orders_dir = root.join("orders");
    let head_path = orders_dir.join(format!("{order_id}.json"));
    let old_bytes = fs::read(&head_path).map_err(|e| err("NF-MIG-023", format!("读取旧 head 失败（{}）：{e}", head_path.display())))?;
    let old_rev = old_doc.get("revision").and_then(Value::as_i64).unwrap_or(1);
    let snap_path = orders_dir.join("revisions").join(order_id).join(format!("r{old_rev}.json"));
    let old_digest = digest_value(old_doc).map_err(|e| err("NF-MIG-027", e.message))?;
    let mut created_snap = false;
    if snap_path.exists() {
        let existing = read_json_file(&snap_path, "NF-MIG-021", "旧 revision 快照")?;
        let ed = digest_value(&existing).map_err(|e| err("NF-MIG-027", e.message))?;
        if ed != old_digest {
            return Err(err("NF-MIG-021", format!("旧 revision 快照 r{old_rev} 已存在且内容不同，拒绝覆盖")));
        }
    } else {
        let bytes = crate::canonical::canonical_bytes(old_doc).map_err(|e| err("NF-MIG-027", e.message))?;
        write_atomic(&snap_path, &bytes)?;
        created_snap = true;
    }
    let rec_path = migration_path(root, s(rec, "id"));
    let mut rec_existed = false;
    if rec_path.exists() {
        let existing = read_json_file(&rec_path, "NF-MIG-021", "迁移记录")?;
        if digest_value(&existing).ok() != digest_value(rec).ok() || existing != *rec {
            if created_snap {
                let _ = fs::remove_file(&snap_path);
            }
            return Err(err("NF-MIG-021", format!("迁移记录 {} 已存在且内容不同，拒绝覆盖", s(rec, "id"))));
        }
        rec_existed = true;
    }
    let new_bytes = crate::canonical::canonical_bytes(new_doc).map_err(|e| err("NF-MIG-027", e.message))?;
    let rec_bytes = crate::canonical::canonical_bytes(rec).map_err(|e| err("NF-MIG-027", e.message))?;
    let res = (|| -> Result<(), CoreError> {
        write_atomic(&head_path, &new_bytes)?;
        write_atomic(&rec_path, &rec_bytes)?;
        Ok(())
    })();
    if let Err(e) = res {
        let _ = fs::write(&head_path, &old_bytes);
        if created_snap {
            let _ = fs::remove_file(&snap_path);
        }
        if !rec_existed {
            let _ = fs::remove_file(&rec_path);
        }
        return Err(err("NF-MIG-023", format!("写盘失败，已回滚本次临时改动：{}", e.message)));
    }
    Ok(())
}

fn write_record_if_absent_or_same(root: &Path, rec: &Value) -> Result<(), CoreError> {
    let p = migration_path(root, s(rec, "id"));
    if p.exists() {
        let existing = read_json_file(&p, "NF-MIG-021", "迁移记录")?;
        if existing == *rec {
            return Ok(());
        }
        return Err(err("NF-MIG-021", format!("迁移记录 {} 已存在且内容不同，拒绝覆盖", s(rec, "id"))));
    }
    let bytes = crate::canonical::canonical_bytes(rec).map_err(|e| err("NF-MIG-027", e.message))?;
    write_atomic(&p, &bytes)
}

/// op recipe-migration-migrate：显式 confirm + reason + expected_preview_digest；
/// 只对当前 released revision 生效：产新 order revision（旧 revision 快照保留，旧 recipe 不改）+ applied 记录。
pub fn recipe_migration_migrate_op(req: &Value) -> OpOutcome {
    let root = PathBuf::from(req_str(req, "root")?);
    let order_id = req_str(req, "order_id")?.to_string();
    if !opt_bool(req, "confirm")? {
        return Err(CoreError::new("NF-MIG-014"));
    }
    let reason = opt_str(req, "reason")?.unwrap_or("").trim().to_string();
    if reason.is_empty() {
        return Err(CoreError::new("NF-MIG-015"));
    }
    let at = opt_str(req, "at")?.unwrap_or("").trim().to_string();
    if at.is_empty() {
        return Err(usage("recipe-migration-migrate 需要 at（ISO 时间，写入新 revision 与迁移记录）"));
    }
    let by = {
        let b = opt_str(req, "by")?.unwrap_or("user").trim().to_string();
        if b.is_empty() { "user".to_string() } else { b }
    };
    let expected = opt_str(req, "expected_preview_digest")?.unwrap_or("").trim().to_string();
    if expected.is_empty() {
        return Err(CoreError::new("NF-MIG-013").with_message("缺少 expected_preview_digest：拒绝应用未经审阅的预览"));
    }
    let new_recipe = req_value(req, "new_recipe")?;
    let revision = opt_i64(req, "revision")?;
    let params = opt_params(req)?;
    let plan = opt_obj(req, "plan")?;
    let inventory = opt_obj(req, "inventory")?;

    let (loc, old_recipe) = prepare_preview_inputs(&root, &order_id, revision, new_recipe)?;
    let old_digest = recipe_digest(&old_recipe)?;
    let new_digest = recipe_digest(new_recipe)?;
    let canonical = loc.canonical.clone();
    let preview = build_preview(&PreviewParams {
        root: &root,
        order: &loc.doc,
        order_ref: order_ref_of(&loc.doc, &canonical),
        is_current: loc.is_current,
        check_state: true,
        old_recipe: &old_recipe,
        new_recipe,
        params_override: params,
        plan,
        inventory,
        at: &at,
        rollback_mode: false,
        rollback_of: None,
        candidate_order: None,
    })?;
    let pd = s(&preview, "migration_digest").to_string();
    if pd != expected {
        return Err(CoreError::new("NF-MIG-013").with_message(format!("迁移预览已过期：expected {expected} ≠ 当前重算 {pd}（订单/recipe/plan 已变化）")));
    }
    if s(&preview["preview"], "impact") == "blocked" {
        return Err(reject_preview(&preview));
    }
    if !preview["preview"]["param_issues"].as_array().map(|a| a.is_empty()).unwrap_or(true) {
        return Err(reject_preview(&preview));
    }
    let candidate_params = preview["preview"]["parameters"].clone();
    let new_schema_dig = preview["preview"]["new_schema_digest"].as_str().map(String::from);

    let _guard = acquire_order_lock(&root, &order_id)?;
    let head_now = load_order_at(&root, &order_id, None)?;
    if head_now.canonical != s(&preview["order_ref"], "canonical_digest") || !head_now.is_current {
        return Err(CoreError::new("NF-MIG-013").with_message("订单在预览后已变化（head canonical_digest 不符）；重新 preview 后再确认"));
    }
    let new_doc = build_migrated_order(&head_now.doc, new_recipe, &new_digest, &candidate_params, new_schema_dig.as_deref(), &at)?;
    if let Some(sch) = schema_of(new_recipe) {
        let vals = new_doc.get("parameters").cloned().unwrap_or_else(|| json!({}));
        let chk = param_check(sch, &vals)?;
        if chk.get("ok").and_then(Value::as_bool) != Some(true) {
            return Err(err("NF-MIG-019", "迁移后参数复核未通过（不落盘、旧单不变）"));
        }
    }
    let pc = run_plan_checks(&new_doc, plan, inventory);
    if let Some(b) = pc.blockers.first() {
        let code = b["code"].as_str().unwrap_or("NF-MIG-019");
        return Err(CoreError::new(code)
            .with_message(format!("迁移后复核未通过（不落盘、旧单不变）：{}", b["message"].as_str().unwrap_or("")))
            .with_fix(b["fix"].as_str().unwrap_or("修计划/输入后重新 preview").to_string()));
    }
    let new_canonical = digest_value(&new_doc).map_err(|e| err("NF-MIG-027", e.message))?;
    let applied = migrate_applied_json(&order_id, &new_doc, &new_canonical, &old_digest, &new_digest, &preview["preview"], &pc);
    let mut rec = preview.clone();
    rec["state"] = json!("applied");
    rec["decision"] = json!({"kind": "migrate", "by": by, "at": at, "reason": reason});
    rec["applied"] = applied;
    rec["created_at"] = json!(at);
    let rec = seal_record(rec)?;
    persist_migration(&root, &order_id, &loc.doc, &new_doc, &rec)?;
    Ok((0, rec))
}

/// op recipe-migration-stay：显式确认「继续旧版」；只写 rejected(stay) 记录，旧 order/旧 recipe 零改。
pub fn recipe_migration_stay_op(req: &Value) -> OpOutcome {
    let root = PathBuf::from(req_str(req, "root")?);
    let order_id = req_str(req, "order_id")?.to_string();
    if !opt_bool(req, "confirm")? {
        return Err(CoreError::new("NF-MIG-014"));
    }
    let reason = opt_str(req, "reason")?.unwrap_or("").trim().to_string();
    if reason.is_empty() {
        return Err(CoreError::new("NF-MIG-015"));
    }
    let at = opt_str(req, "at")?.unwrap_or("").trim().to_string();
    if at.is_empty() {
        return Err(usage("recipe-migration-stay 需要 at（ISO 时间，写入 stay 记录）"));
    }
    let by = {
        let b = opt_str(req, "by")?.unwrap_or("user").trim().to_string();
        if b.is_empty() { "user".to_string() } else { b }
    };
    let expected = opt_str(req, "expected_preview_digest")?.unwrap_or("").trim().to_string();
    if expected.is_empty() {
        return Err(CoreError::new("NF-MIG-013").with_message("缺少 expected_preview_digest：拒绝未审阅的 stay 选择"));
    }
    let new_recipe = req_value(req, "new_recipe")?;
    let revision = opt_i64(req, "revision")?;
    let params = opt_params(req)?;
    let plan = opt_obj(req, "plan")?;
    let inventory = opt_obj(req, "inventory")?;
    let (loc, old_recipe) = prepare_preview_inputs(&root, &order_id, revision, new_recipe)?;
    let canonical = loc.canonical.clone();
    let preview = build_preview(&PreviewParams {
        root: &root,
        order: &loc.doc,
        order_ref: order_ref_of(&loc.doc, &canonical),
        is_current: loc.is_current,
        check_state: true,
        old_recipe: &old_recipe,
        new_recipe,
        params_override: params,
        plan,
        inventory,
        at: &at,
        rollback_mode: false,
        rollback_of: None,
        candidate_order: None,
    })?;
    let pd = s(&preview, "migration_digest").to_string();
    if pd != expected {
        return Err(CoreError::new("NF-MIG-013").with_message(format!("预览已过期：expected {expected} ≠ 当前重算 {pd}（订单/recipe 已变化）")));
    }
    let _guard = acquire_order_lock(&root, &order_id)?;
    let head_now = load_order_at(&root, &order_id, None)?;
    if head_now.canonical != s(&preview["order_ref"], "canonical_digest") || !head_now.is_current {
        return Err(CoreError::new("NF-MIG-013").with_message("订单在预览后已变化（head canonical_digest 不符）；重新 preview 后再选择"));
    }
    let mut rec = preview.clone();
    rec["state"] = json!("rejected");
    rec["decision"] = json!({"kind": "stay", "by": by, "at": at, "reason": reason});
    rec["applied"] = Value::Null;
    rec["created_at"] = json!(at);
    let rec = seal_record(rec)?;
    write_record_if_absent_or_same(&root, &rec)?;
    Ok((0, rec))
}

// ---------------------------------------------------------------- rollback (S3)

fn find_order_revision(root: &Path, order_id: &str, rev: i64) -> Option<(Value, String)> {
    let head_path = root.join("orders").join(format!("{order_id}.json"));
    if head_path.is_file() {
        if let Ok(doc) = read_json_file(&head_path, "NF-MIG-006", "生产单") {
            if doc.get("revision").and_then(Value::as_i64) == Some(rev) {
                if let Ok(c) = digest_value(&doc) {
                    return Some((doc, c));
                }
            }
        }
    }
    let snap = root.join("orders").join("revisions").join(order_id).join(format!("r{rev}.json"));
    if snap.is_file() {
        if let Ok(doc) = read_json_file(&snap, "NF-MIG-006", "旧 revision 快照") {
            if doc.get("revision").and_then(Value::as_i64) == Some(rev) {
                if let Ok(c) = digest_value(&doc) {
                    return Some((doc, c));
                }
            }
        }
    }
    None
}

fn rollback_preview_for(root: &Path, m1: &Value, plan: Option<&Value>, inventory: Option<&Value>, at: &str) -> Result<Value, CoreError> {
    if m1["state"].as_str() != Some("applied") || !m1["rollback_of"].is_null() || !m1["rolled_back_by"].is_null() {
        return Err(err(
            "NF-MIG-017",
            format!("迁移记录 {} 状态={} 不允许回滚（只对未回滚的 applied 迁移记录回滚）", s(m1, "id"), s(m1, "state")),
        ));
    }
    let applied = m1
        .get("applied")
        .filter(|v| v.is_object())
        .ok_or_else(|| err("NF-MIG-016", "applied 迁移记录缺 applied 对象"))?;
    let order_id = s(&m1["order_ref"], "order_id").to_string();
    let head = load_order_at(root, &order_id, None)?;
    let want_canon = s(&applied["new_order_ref"], "canonical_digest");
    let want_rev = applied["new_order_ref"]["revision"].as_i64().unwrap_or(0);
    if !head.is_current || head.canonical != want_canon || head.revision != want_rev {
        return Err(err(
            "NF-MIG-018",
            format!("生产单当前 revision={} 与迁移记录 new_order_ref revision={want_rev} 不一致（订单在迁移后已前进），拒绝回滚", head.revision),
        ));
    }
    if s(&head.doc, "state") != "released" {
        return Err(err("NF-MIG-011", format!("生产单 state={} 不允许回滚（需 released）", s(&head.doc, "state"))));
    }
    let base_rev = m1["order_ref"]["revision"].as_i64().unwrap_or(0);
    let snap_path = root.join("orders").join("revisions").join(&order_id).join(format!("r{base_rev}.json"));
    if !snap_path.is_file() {
        return Err(err("NF-MIG-024", format!("旧 revision 基线快照缺失：{}", snap_path.display())));
    }
    let baseline = read_json_file(&snap_path, "NF-MIG-024", "旧 revision 基线快照")?;
    if validate("nf-production-order", &baseline).first().is_some() {
        return Err(err("NF-MIG-024", "旧 revision 基线快照不满足 nf-production-order/1"));
    }
    let base_canon = digest_value(&baseline).map_err(|e| err("NF-MIG-027", e.message))?;
    if base_canon != s(&m1["order_ref"], "canonical_digest") {
        return Err(err("NF-MIG-024", "旧 revision 基线快照 canonical_digest 与迁移记录 order_ref 不一致"));
    }
    let (cur_id, cur_ver, cur_dig) = order_recipe(&head.doc)?;
    if cur_id != s(&m1["to"], "recipe_id") || cur_ver != s(&m1["to"], "version") || cur_dig != s(&m1["to"], "digest") {
        return Err(err("NF-MIG-018", "当前生产单的 recipe 引用不是该迁移记录应用的新 recipe，拒绝回滚"));
    }
    let recipe_from = find_recipe_in(root, s(&m1["to"], "recipe_id"), s(&m1["to"], "version"), s(&m1["to"], "digest"))
        .ok_or_else(|| err("NF-MIG-007", "当前 recipe 快照缺失（不能复核/回滚）"))?;
    let recipe_to = find_recipe_in(root, s(&m1["from"], "recipe_id"), s(&m1["from"], "version"), s(&m1["from"], "digest"))
        .ok_or_else(|| err("NF-MIG-007", "回滚目标（旧 recipe）快照缺失（不能恢复/验证）"))?;
    let bref = baseline.get("recipe").filter(|v| v.is_object()).ok_or_else(|| err("NF-MIG-024", "旧基线没有 recipe 引用"))?;
    if s(bref, "id") != s(&m1["from"], "recipe_id") || s(bref, "version") != s(&m1["from"], "version") || s(bref, "digest") != s(&m1["from"], "digest") {
        return Err(err("NF-MIG-024", "旧基线 recipe 引用与迁移记录 from 不一致"));
    }
    let base_params = baseline.get("parameters").cloned().unwrap_or_else(|| json!({}));
    if !base_params.is_object() {
        return Err(err("NF-MIG-024", "旧基线 parameters 不是 object"));
    }
    let canonical = digest_value(&head.doc).map_err(|e| err("NF-MIG-027", e.message))?;
    let cand_at = if s(&head.doc, "updated_at").is_empty() { at.to_string() } else { s(&head.doc, "updated_at").to_string() };
    let restored_candidate = restore_order_from_baseline(&head.doc, &baseline, &recipe_to, &cand_at)?;
    let p = PreviewParams {
        root,
        order: &head.doc,
        order_ref: order_ref_of(&head.doc, &canonical),
        is_current: true,
        check_state: true,
        old_recipe: &recipe_from,
        new_recipe: &recipe_to,
        params_override: Some(&base_params),
        plan,
        inventory,
        at: &at,
        rollback_mode: true,
        rollback_of: Some(s(m1, "id")),
        candidate_order: Some(&restored_candidate),
    };
    build_preview(&p)
}

fn restore_order_from_baseline(head: &Value, baseline: &Value, target_recipe: &Value, at: &str) -> Result<Value, CoreError> {
    if s(baseline, "state") != "released" || baseline["release_digest"].is_null() {
        return Err(err("NF-MIG-024", "旧基线不是 released/缺 release_digest，不能作为回滚目标"));
    }
    let target_digest = recipe_digest(target_recipe)?;
    let base_recipe = json!({"id": s(target_recipe, "id"), "version": s(target_recipe, "version"), "digest": target_digest});
    if baseline.get("recipe") != Some(&base_recipe) {
        return Err(err("NF-MIG-024", "旧基线 recipe 引用与回滚目标 recipe 不一致"));
    }
    let base_params = baseline.get("parameters").cloned().unwrap_or_else(|| json!({}));
    let base_inputs = baseline.get("inputs").cloned().unwrap_or_else(|| json!([]));
    let base_targets = baseline.get("targets").cloned().unwrap_or_else(|| json!([]));
    let base_gates = baseline.get("gates").cloned().unwrap_or_else(|| json!([]));
    let base_tags = baseline.get("tags").cloned().unwrap_or_else(|| json!([]));
    let rev = head.get("revision").and_then(Value::as_i64).unwrap_or(1);
    let mut doc = po::revise(head.clone(), Some(rev), at, "migration-rollback")?;
    if let Some(o) = doc.as_object_mut() {
        o.insert("runs".into(), json!([]));
    }
    let mut patch = Map::new();
    patch.insert("recipe".into(), base_recipe);
    patch.insert("parameters".into(), base_params.clone());
    patch.insert("inputs".into(), base_inputs.clone());
    patch.insert("targets".into(), base_targets.clone());
    patch.insert("gates".into(), base_gates.clone());
    patch.insert("tags".into(), base_tags.clone());
    if let Some(v) = baseline.get("title") {
        patch.insert("title".into(), v.clone());
    }
    if let Some(v) = baseline.get("intent") {
        patch.insert("intent".into(), v.clone());
    }
    if let Some(v) = baseline.get("combo_workbench") {
        if !v.is_null() {
            patch.insert("combo_workbench".into(), v.clone());
        }
    }
    patch.insert(
        "parameter_schema_digest".into(),
        baseline.get("parameter_schema_digest").cloned().unwrap_or(Value::Null),
    );
    let doc = po::edit_draft(doc, &Value::Object(patch), at, "migration-rollback")?;
    let doc = po::release(doc, at, "migration-rollback")?;
    if s(&doc, "state") != "released"
        || doc.get("recipe") != baseline.get("recipe")
        || doc.get("parameters").cloned().unwrap_or_else(|| json!({})) != base_params
        || doc.get("inputs") != baseline.get("inputs")
        || doc.get("targets").cloned().unwrap_or_else(|| json!([])) != base_targets
        || doc.get("gates").cloned().unwrap_or_else(|| json!([])) != base_gates
    {
        return Err(err("NF-MIG-026", "回滚后新 revision 的关键视图与旧基线不一致（不落盘）"));
    }
    if doc.get("release_digest").and_then(Value::as_str) != baseline.get("release_digest").and_then(Value::as_str) {
        return Err(err("NF-MIG-026", "回滚后 release_digest 与旧基线不一致（不落盘）"));
    }
    let _ = (base_inputs,);
    Ok(doc)
}

fn persist_rollback(
    root: &Path,
    order_id: &str,
    old_head: &Value,
    new_head: &Value,
    m1_old: &Value,
    m1_new: &Value,
    m2: &Value,
) -> Result<(), CoreError> {
    let orders_dir = root.join("orders");
    let head_path = orders_dir.join(format!("{order_id}.json"));
    let old_bytes = fs::read(&head_path).map_err(|e| err("NF-MIG-023", format!("读取旧 head 失败：{e}")))?;
    let old_rev = old_head.get("revision").and_then(Value::as_i64).unwrap_or(1);
    let snap_path = orders_dir.join("revisions").join(order_id).join(format!("r{old_rev}.json"));
    let old_digest = digest_value(old_head).map_err(|e| err("NF-MIG-027", e.message))?;
    let mut created_snap = false;
    if snap_path.exists() {
        let existing = read_json_file(&snap_path, "NF-MIG-021", "旧 revision 快照")?;
        let ed = digest_value(&existing).map_err(|e| err("NF-MIG-027", e.message))?;
        if ed != old_digest {
            return Err(err("NF-MIG-021", format!("旧 revision 快照 r{old_rev} 已存在且内容不同，拒绝覆盖")));
        }
    } else {
        let bytes = crate::canonical::canonical_bytes(old_head).map_err(|e| err("NF-MIG-027", e.message))?;
        write_atomic(&snap_path, &bytes)?;
        created_snap = true;
    }
    let m2_path = migration_path(root, s(m2, "id"));
    let mut m2_existed = false;
    if m2_path.exists() {
        let existing = read_json_file(&m2_path, "NF-MIG-021", "回滚记录")?;
        if existing != *m2 {
            if created_snap {
                let _ = fs::remove_file(&snap_path);
            }
            return Err(err("NF-MIG-021", format!("回滚记录 {} 已存在且内容不同，拒绝覆盖", s(m2, "id"))));
        }
        m2_existed = true;
    }
    let m1_path = migration_path(root, s(m1_old, "id"));
    let m1_old_bytes = fs::read(&m1_path).map_err(|e| err("NF-MIG-023", format!("读取原迁移记录失败：{e}")))?;
    let new_bytes = crate::canonical::canonical_bytes(new_head).map_err(|e| err("NF-MIG-027", e.message))?;
    let m2_bytes = crate::canonical::canonical_bytes(m2).map_err(|e| err("NF-MIG-027", e.message))?;
    let m1_bytes = crate::canonical::canonical_bytes(m1_new).map_err(|e| err("NF-MIG-027", e.message))?;
    let res = (|| -> Result<(), CoreError> {
        write_atomic(&head_path, &new_bytes)?;
        write_atomic(&m2_path, &m2_bytes)?;
        write_atomic(&m1_path, &m1_bytes)?;
        Ok(())
    })();
    if let Err(e) = res {
        let _ = fs::write(&head_path, &old_bytes);
        if created_snap {
            let _ = fs::remove_file(&snap_path);
        }
        if !m2_existed {
            let _ = fs::remove_file(&m2_path);
        }
        let _ = fs::write(&m1_path, &m1_old_bytes);
        return Err(err("NF-MIG-023", format!("写盘失败，已回滚本次临时改动：{}", e.message)));
    }
    Ok(())
}

/// op recipe-migration-rollback：显式 confirm + reason；对已 applied 的迁移记录追加 reverse 记录 M2、
/// 产新 revision R+2（恢复旧基线 recipe/参数/inputs/targets/gates/release_digest），旧 M1 保留并标 rolled_back。
pub fn recipe_migration_rollback_op(req: &Value) -> OpOutcome {
    let root = PathBuf::from(req_str(req, "root")?);
    let migration_id = req_str(req, "migration_id")?.to_string();
    if !opt_bool(req, "confirm")? {
        return Err(CoreError::new("NF-MIG-014"));
    }
    let reason = opt_str(req, "reason")?.unwrap_or("").trim().to_string();
    if reason.is_empty() {
        return Err(CoreError::new("NF-MIG-015"));
    }
    let at = opt_str(req, "at")?.unwrap_or("").trim().to_string();
    if at.is_empty() {
        return Err(usage("recipe-migration-rollback 需要 at（ISO 时间，写入新 revision 与回滚记录）"));
    }
    let by = {
        let b = opt_str(req, "by")?.unwrap_or("user").trim().to_string();
        if b.is_empty() { "user".to_string() } else { b }
    };
    let expected = opt_str(req, "expected_preview_digest")?.unwrap_or("").trim().to_string();
    let plan = opt_obj(req, "plan")?;
    let inventory = opt_obj(req, "inventory")?;
    let m1 = load_migration(&root, &migration_id)?;
    let rv = rollback_preview_for(&root, &m1, plan, inventory, "preview")?;
    let rvd = s(&rv, "migration_digest").to_string();
    if !expected.is_empty() && expected != rvd {
        return Err(CoreError::new("NF-MIG-013").with_message(format!("回滚预览已过期：expected {expected} ≠ 当前重算 {rvd}")));
    }
    if !rv["preview"]["param_issues"].as_array().map(|a| a.is_empty()).unwrap_or(true) {
        let first = rv["preview"]["param_issues"].as_array().and_then(|a| a.first());
        return Err(CoreError::new("NF-MIG-026").with_message(format!(
            "回滚后参数不满足旧 recipe schema（不落盘）：{} {}",
            first.and_then(|i| i["message"].as_str()).unwrap_or(""),
            first.and_then(|i| i["path"].as_str()).unwrap_or("")
        )));
    }
    if s(&rv["preview"], "impact") == "blocked" {
        let first = rv["preview"]["blockers"].as_array().and_then(|a| a.first());
        let code = first.and_then(|b| b["code"].as_str()).filter(|c| c.starts_with("NF-MIG-")).unwrap_or("NF-MIG-019");
        return Err(CoreError::new(code)
            .with_message(format!("回滚预览被阻断（不落盘）：{}", first.and_then(|b| b["message"].as_str()).unwrap_or("")))
            .with_fix(first.and_then(|b| b["fix"].as_str()).unwrap_or("按 blockers[].fix 修复后重新 preview").to_string()));
    }
    let order_id = s(&m1["order_ref"], "order_id").to_string();
    let _guard = acquire_order_lock(&root, &order_id)?;
    let m1_now = load_migration(&root, &migration_id)?;
    if m1_now["state"].as_str() != Some("applied") || !m1_now["rolled_back_by"].is_null() || !m1_now["rollback_of"].is_null() {
        return Err(CoreError::new("NF-MIG-017"));
    }
    let rv2 = rollback_preview_for(&root, &m1_now, plan, inventory, &at)?;
    if s(&rv2, "migration_digest") != s(&rv, "migration_digest") {
        return Err(CoreError::new("NF-MIG-013").with_message("回滚预览在审阅后已过期（订单/recipe/plan 已变化）；重新 preview 后再确认"));
    }
    let head = load_order_at(&root, &order_id, None)?;
    let base_rev = m1_now["order_ref"]["revision"].as_i64().unwrap_or(0);
    let baseline = read_json_file(
        &root.join("orders").join("revisions").join(&order_id).join(format!("r{base_rev}.json")),
        "NF-MIG-024",
        "旧 revision 基线快照",
    )?;
    let target_recipe = find_recipe_in(&root, s(&m1_now["from"], "recipe_id"), s(&m1_now["from"], "version"), s(&m1_now["from"], "digest"))
        .ok_or_else(|| err("NF-MIG-007", "回滚目标 recipe 快照缺失"))?;
    let restored = restore_order_from_baseline(&head.doc, &baseline, &target_recipe, &at)?;
    if let Some(sch) = schema_of(&target_recipe) {
        let vals = restored.get("parameters").cloned().unwrap_or_else(|| json!({}));
        let chk = param_check(sch, &vals)?;
        if chk.get("ok").and_then(Value::as_bool) != Some(true) {
            return Err(err("NF-MIG-026", "回滚后参数不满足旧 schema（不落盘）"));
        }
    }
    let pc = run_plan_checks(&restored, plan, inventory);
    if let Some(b) = pc.blockers.first() {
        let code = b["code"].as_str().unwrap_or("NF-MIG-019");
        return Err(CoreError::new(code)
            .with_message(format!("回滚后复核未通过（不落盘）：{}", b["message"].as_str().unwrap_or("")))
            .with_fix(b["fix"].as_str().unwrap_or("修计划/输入后重试").to_string()));
    }
    let restored_canonical = digest_value(&restored).map_err(|e| err("NF-MIG-027", e.message))?;
    let applied = migrate_applied_json(
        &order_id,
        &restored,
        &restored_canonical,
        s(&m1_now["to"], "digest"),
        s(&m1_now["from"], "digest"),
        &rv2["preview"],
        &pc,
    );
    let mut m2 = rv2.clone();
    m2["state"] = json!("applied");
    m2["decision"] = json!({"kind": "rollback", "by": by, "at": at, "reason": reason});
    m2["applied"] = applied;
    m2["created_at"] = json!(at);
    m2["rolled_back_by"] = Value::Null;
    let m2 = seal_record(m2)?;
    let mut m1_new = m1_now.clone();
    m1_new["state"] = json!("rolled_back");
    m1_new["rolled_back_by"] = m2["id"].clone();
    verify_migration_self(&m1_new)?;
    persist_rollback(&root, &order_id, &head.doc, &restored, &m1_now, &m1_new, &m2)?;
    Ok((0, m2))
}

/// op recipe-migration-show：{root, migration_id} → nf-recipe-migration/1（校验 id/digest 可复算）。
pub fn recipe_migration_show_op(req: &Value) -> OpOutcome {
    let root = PathBuf::from(req_str(req, "root")?);
    let mid = req_str(req, "migration_id")?;
    let rec = load_migration(&root, mid)?;
    Ok((0, rec))
}

/// op recipe-migration-list：{root, order_id?} → nf-recipe-migration-list/1（只读；坏记录列 invalid）。
pub fn recipe_migration_list_op(req: &Value) -> OpOutcome {
    let root = PathBuf::from(req_str(req, "root")?);
    let filter = opt_str(req, "order_id")?;
    let mut items: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for p in sorted_json_files(&root.join("recipe-migrations")) {
        let fname = p.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string();
        match read_json_file(&p, "NF-MIG-016", "迁移记录") {
            Ok(rec) => match verify_migration_self(&rec) {
                Ok(_) => {
                    if let Some(oid) = filter {
                        if s(&rec["order_ref"], "order_id") != oid {
                            continue;
                        }
                    }
                    items.push(rec);
                }
                Err(e) => invalid.push(json!({"file": fname, "error": {"code": e.code, "message": e.message}})),
            },
            Err(e) => invalid.push(json!({"file": fname, "error": {"code": e.code, "message": e.message}})),
        }
    }
    items.sort_by_key(|r| format!("{}|{}", s(r, "created_at"), s(r, "id")));
    let out = json!({"schema": MIG_LIST_VALUE, "total": items.len(), "items": items, "invalid": invalid});
    Ok((0, out))
}

/// op recipe-migration-verify：{root, migration_id} → nf-recipe-migration-verify/1（只读复核 digest/diff/order refs/回滚链）。
pub fn recipe_migration_verify_op(req: &Value) -> OpOutcome {
    let root = PathBuf::from(req_str(req, "root")?);
    let mid = req_str(req, "migration_id")?;
    if !valid_migration_id(mid) {
        return Err(err("NF-MIG-016", format!("migration_id 不合法：{mid}")));
    }
    let path = migration_path(&root, mid);
    if !path.is_file() {
        return Err(err("NF-MIG-016", format!("迁移记录不存在：{}", path.display())));
    }
    let rec = match read_json_file(&path, "NF-MIG-016", "迁移记录") {
        Ok(v) => v,
        Err(e) => {
            let report = json!({
                "schema": MIG_VERIFY_VALUE, "ok": false, "verdict": "failed",
                "migration_id": mid, "migration_digest": Value::Null, "computed_migration_digest": Value::Null,
                "digest_match": false, "state": Value::Null,
                "issues": [issue("NF-MIG-016", "$", e.message, "重写或恢复迁移记录")],
                "checks": {},
            });
            return Ok((0, report));
        }
    };
    let mut issues: Vec<Value> = Vec::new();
    let schema_issues = validate(MIGRATION_SCHEMA, &rec);
    let schema_ok = schema_issues.is_empty();
    if !schema_ok {
        for i in schema_issues.iter().take(8) {
            issues.push(issue("NF-MIG-024", &i.path, format!("记录不满足 nf-recipe-migration/1：{}", i.message), "按 schema 修复记录或从原始快照恢复"));
        }
    }
    let computed = migration_digest(&rec).unwrap_or_default();
    let digest_match = rec["migration_digest"].as_str() == Some(computed.as_str());
    let want_id = format!("rmg_{}", computed.get(..16).unwrap_or(""));
    let id_match = rec["id"].as_str() == Some(want_id.as_str()) && mid == want_id;
    if !digest_match {
        issues.push(issue("NF-MIG-024", "$.migration_digest", format!("migration_digest 复算不一致：记录={} 复算={computed}", s(&rec, "migration_digest")), "不要手改记录；从原始快照重新生成"));
    }
    if !id_match {
        issues.push(issue("NF-MIG-024", "$.id", format!("id 与 migration_digest 前 16 位不一致（应为 {want_id}）"), "不要手改记录"));
    }
    let mut checks = Map::new();
    checks.insert("schema_ok".into(), json!(schema_ok));
    checks.insert("digest_match".into(), json!(digest_match));
    checks.insert("id_match".into(), json!(id_match));
    if schema_ok {
        let from_rec = find_recipe_in(&root, s(&rec["from"], "recipe_id"), s(&rec["from"], "version"), s(&rec["from"], "digest"));
        let to_rec = find_recipe_in(&root, s(&rec["to"], "recipe_id"), s(&rec["to"], "version"), s(&rec["to"], "digest"));
        checks.insert("from_recipe_present".into(), json!(from_rec.is_some()));
        checks.insert("to_recipe_present".into(), json!(to_rec.is_some()));
        if from_rec.is_none() || to_rec.is_none() {
            issues.push(issue("NF-MIG-007", "$.from", "迁移记录引用的 recipe 快照缺失（from/to 至少一个不在 recipes 目录）", "恢复精确 digest 的 recipe 快照后重新 verify"));
        }
        if let (Some(f), Some(t)) = (&from_rec, &to_rec) {
            match diff_recipes(f, t) {
                Ok(d) => {
                    let ok = d["diff_digest"] == rec["diff_digest"] && d == rec["diff"];
                    checks.insert("diff_match".into(), json!(ok));
                    if !ok {
                        issues.push(issue("NF-MIG-024", "$.diff", "记录内 diff 与按 from/to recipe 复算的 diff 不一致", "重新计算 diff；不要手改记录"));
                    }
                }
                Err(e) => {
                    checks.insert("diff_match".into(), json!(false));
                    issues.push(issue("NF-MIG-024", "$.diff", format!("diff 复算失败：{}", e.message), "修 recipe 快照"));
                }
            }
        }
        let order_id = s(&rec["order_ref"], "order_id");
        let ref0 = &rec["order_ref"];
        let old_rev = ref0["revision"].as_i64().unwrap_or(0);
        let old_ok = find_order_revision(&root, order_id, old_rev).map(|(_, c)| c == s(ref0, "canonical_digest")).unwrap_or(false);
        checks.insert("old_order_ref_match".into(), json!(old_ok));
        if !old_ok {
            issues.push(issue("NF-MIG-018", "$.order_ref", "迁移前旧 revision 快照缺失或 canonical_digest 不符", "保留旧 revision 快照 r<N>.json 不覆盖"));
        }
        if let Some(applied) = rec.get("applied").filter(|v| v.is_object()) {
            let nr = &applied["new_order_ref"];
            let new_rev = nr["revision"].as_i64().unwrap_or(0);
            let new_ok = find_order_revision(&root, order_id, new_rev)
                .map(|(doc, c)| c == s(nr, "canonical_digest") && doc["release_digest"].as_str() == nr["release_digest"].as_str() && s(nr, "release_digest") == s(applied, "release_digest"))
                .unwrap_or(false);
            checks.insert("new_order_ref_match".into(), json!(new_ok));
            if !new_ok {
                issues.push(issue("NF-MIG-024", "$.applied.new_order_ref", "迁移后的新 revision 缺失或 canonical/release digest 不符", "保留新 revision 与记录；勿回退覆盖"));
            }
            if rec["state"].as_str() == Some("rolled_back") {
                match rec["rolled_back_by"].as_str() {
                    Some(rid) => match load_migration(&root, rid) {
                        Ok(r2) => {
                            let chain_ok = r2["rollback_of"].as_str() == Some(s(&rec, "id")) && r2["state"].as_str() == Some("applied");
                            checks.insert("rollback_chain_ok".into(), json!(chain_ok));
                            if !chain_ok {
                                issues.push(issue("NF-MIG-024", "$.rolled_back_by", "rolled_back_by 记录不是引用本记录的 reverse 回滚记录", "恢复 reverse 记录或从备份核对"));
                            } else {
                                let restored_ok = match r2.get("applied").filter(|v| v.is_object()) {
                                    Some(a2) => {
                                        let nr2 = &a2["new_order_ref"];
                                        let rev2 = nr2["revision"].as_i64().unwrap_or(0);
                                        let restored = find_order_revision(&root, order_id, rev2);
                                        let base = find_order_revision(&root, order_id, old_rev);
                                        let digest_at_rev = restored.as_ref().map(|(_, c)| c == s(nr2, "canonical_digest")).unwrap_or(false);
                                        let restored_matches = match (base, restored) {
                                            (Some((b, _)), Some((d, _))) => {
                                                d["release_digest"] == b["release_digest"]
                                                    && d["recipe"] == b["recipe"]
                                                    && d["parameters"] == b["parameters"]
                                                    && d["inputs"] == b["inputs"]
                                                    && d["targets"] == b["targets"]
                                                    && d["gates"] == b["gates"]
                                            }
                                            _ => false,
                                        };
                                        digest_at_rev && restored_matches
                                    }
                                    None => false,
                                };
                                checks.insert("rollback_restored_matches_baseline".into(), json!(restored_ok));
                                if !restored_ok {
                                    issues.push(issue("NF-MIG-026", "$.applied.new_order_ref", "回滚后新 revision 的关键视图/release_digest 与旧基线不一致", "核对回滚记录与旧 revision 快照"));
                                }
                            }
                        }
                        Err(_) => {
                            checks.insert("rollback_chain_ok".into(), json!(false));
                            issues.push(issue("NF-MIG-024", "$.rolled_back_by", "rolled_back_by 指向的回滚记录缺失/不合法", "恢复回滚记录或从备份核对"));
                        }
                    },
                    None => {
                        checks.insert("rollback_chain_ok".into(), json!(false));
                        issues.push(issue("NF-MIG-024", "$.rolled_back_by", "state=rolled_back 但缺 rolled_back_by", "补 reverse 记录或核对记录"));
                    }
                }
            } else if rec["state"].as_str() == Some("applied") && rec["rolled_back_by"].is_null() {
                checks.insert("rollback_chain_ok".into(), json!(true));
            }
        }
    }
    let ok = issues.is_empty();
    let report = json!({
        "schema": MIG_VERIFY_VALUE,
        "ok": ok,
        "verdict": if ok { "verified" } else { "failed" },
        "migration_id": mid,
        "migration_digest": rec.get("migration_digest").cloned().unwrap_or(Value::Null),
        "computed_migration_digest": computed,
        "digest_match": digest_match,
        "state": rec.get("state").cloned().unwrap_or(Value::Null),
        "issues": issues,
        "checks": Value::Object(checks),
    });
    Ok((0, report))
}

// ---------------------------------------------------------------- upgrades scan (S2)

struct OrderRev {
    order_id: String,
    revision: i64,
    state: String,
    is_current: bool,
    canonical: String,
    recipe: (String, String, String),
}

fn scan_order_revisions(root: &Path) -> Vec<OrderRev> {
    let mut out: Vec<OrderRev> = Vec::new();
    let mut seen: BTreeSet<(String, i64)> = BTreeSet::new();
    let mut head_map: BTreeMap<String, i64> = BTreeMap::new();
    let odir = root.join("orders");
    for p in sorted_json_files(&odir) {
        let Ok(doc) = read_json_file(&p, "NF-MIG-006", "生产单") else { continue };
        if validate("nf-production-order", &doc).first().is_some() {
            continue;
        }
        let Ok(canon) = digest_value(&doc) else { continue };
        let id = s(&doc, "id").to_string();
        let rev = doc.get("revision").and_then(Value::as_i64).unwrap_or(0);
        head_map.insert(id.clone(), rev);
        if let Ok((rid, rver, rdig)) = order_recipe(&doc) {
            if seen.insert((id.clone(), rev)) {
                out.push(OrderRev {
                    order_id: id,
                    revision: rev,
                    state: s(&doc, "state").to_string(),
                    is_current: true,
                    canonical: canon,
                    recipe: (rid, rver, rdig),
                });
            }
        }
    }
    let rdir = odir.join("revisions");
    if let Ok(rd) = fs::read_dir(&rdir) {
        let mut dirs: Vec<PathBuf> = rd.flatten().map(|e| e.path()).filter(|p| p.is_dir()).collect();
        dirs.sort();
        for d in dirs {
            let oid = d.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string();
            if !valid_order_id(&oid) {
                continue;
            }
            for p in sorted_json_files(&d) {
                let name = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
                let Some(rev) = name.strip_prefix('r').and_then(|n| n.parse::<i64>().ok()) else { continue };
                if seen.contains(&(oid.clone(), rev)) {
                    continue;
                }
                let Ok(doc) = read_json_file(&p, "NF-MIG-006", "旧 revision 快照") else { continue };
                if validate("nf-production-order", &doc).first().is_some() {
                    continue;
                }
                if doc.get("revision").and_then(Value::as_i64) != Some(rev) {
                    continue;
                }
                let Ok((rid, rver, rdig)) = order_recipe(&doc) else { continue };
                let Ok(canon) = digest_value(&doc) else { continue };
                seen.insert((oid.clone(), rev));
                let is_current = head_map.get(&oid).map(|h| *h == rev).unwrap_or(false);
                out.push(OrderRev {
                    order_id: oid.clone(),
                    revision: rev,
                    state: s(&doc, "state").to_string(),
                    is_current,
                    canonical: canon,
                    recipe: (rid, rver, rdig),
                });
            }
        }
    }
    out.sort_by(|a, b| (a.order_id.as_str(), a.revision).cmp(&(b.order_id.as_str(), b.revision)));
    out
}

/// op recipe-upgrades：{root, recipe_id?} → nf-recipe-upgrades/1（只读；新单才用新版，旧单不自动升级）。
pub fn recipe_upgrades_op(req: &Value) -> OpOutcome {
    let root = PathBuf::from(req_str(req, "root")?);
    let filter = opt_str(req, "recipe_id")?;
    let recipes = load_recipes(&root);
    let revs = scan_order_revisions(&root);
    let mut groups: BTreeMap<(String, String, String), Vec<&OrderRev>> = BTreeMap::new();
    for r in &revs {
        groups.entry(r.recipe.clone()).or_default().push(r);
    }
    let mut items: Vec<Value> = Vec::new();
    for ((id, ver, dig), rows) in &groups {
        if let Some(f) = filter {
            if id != f {
                continue;
            }
        }
        let old_recipe: Option<&Value> = recipes
            .iter()
            .find(|(d, r)| s(r, "id") == id && s(r, "version") == ver && d == dig)
            .map(|(_, r)| r);
        let mut seen_cand: BTreeSet<(String, String)> = BTreeSet::new();
        for (cd, cr) in &recipes {
            if s(cr, "id") != id {
                continue;
            }
            let cv = s(cr, "version").to_string();
            let cdig = cd.clone();
            if cv == *ver && cdig == *dig {
                continue;
            }
            let rel = semver_relation(ver, &cv);
            let newer = matches!(rel, "major" | "minor" | "patch");
            let same_ver_diff = cv == *ver;
            if !newer && !same_ver_diff && rel != "unknown" {
                continue;
            }
            if !seen_cand.insert((cv.clone(), cdig.clone())) {
                continue;
            }
            let (diff_digest, breaking, reasons): (Option<String>, Option<bool>, Vec<String>) = match old_recipe {
                Some(old) => match diff_recipes(old, cr) {
                    Ok(d) => (
                        d["diff_digest"].as_str().map(String::from),
                        d["severity"]["breaking"].as_bool(),
                        d["severity"]["reasons"].as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default(),
                    ),
                    Err(_) => (None, None, Vec::new()),
                },
                None => (None, None, Vec::new()),
            };
            let affected: Vec<Value> = rows
                .iter()
                .map(|r| {
                    json!({
                        "order_id": r.order_id,
                        "revision": r.revision,
                        "state": r.state,
                        "is_current": r.is_current,
                        "ref_digest_match": true,
                        "canonical_digest": r.canonical,
                    })
                })
                .collect();
            let sem = if same_ver_diff { "same" } else if rel == "downgrade" { "unknown" } else { rel };
            items.push(json!({
                "recipe_id": id,
                "from": {"version": ver, "digest": dig},
                "to": {"version": cv, "digest": cdig},
                "semver_relation": sem,
                "newer": newer,
                "same_version_diff_digest": same_ver_diff,
                "old_recipe_present": old_recipe.is_some(),
                "diff_digest": diff_digest,
                "breaking": breaking,
                "reasons": reasons,
                "affected_count": rows.len(),
                "affected": affected,
            }));
        }
    }
    items.sort_by_key(|it| {
        format!(
            "{}|{}|{}|{}|{}",
            s(it, "recipe_id"),
            s(&it["from"], "version"),
            s(&it["from"], "digest"),
            s(&it["to"], "version"),
            s(&it["to"], "digest")
        )
    });
    let out = json!({
        "schema": UPGRADES_VALUE,
        "total": items.len(),
        "scanned_recipes": recipes.len(),
        "scanned_order_revisions": revs.len(),
        "items": items,
    });
    if let Some(first) = validate(UPGRADES_SCHEMA, &out).first() {
        return Err(err("NF-MIG-002", format!("recipe-upgrades 产物未过 schema 自检：{}（path={}）", first.message, first.path)));
    }
    Ok((0, out))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn key_field_is_per_side_unique() {
        let a = json!([{"id": "mod-aa", "version": "1.0.0"}]);
        let b = json!([{"id": "mod-aa", "version": "1.0.0"}, {"id": "mod-bb", "version": "1.0.0"}]);
        assert_eq!(key_field(a.as_array().unwrap(), b.as_array().unwrap()), Some("id"));
        let mut changes = Vec::new();
        diff_array(a.as_array().unwrap(), b.as_array().unwrap(), "refs.modules", &mut changes);
        assert_eq!(changes.len(), 1);
        assert_eq!(changes[0]["path"], "refs.modules.mod-bb");
        assert_eq!(changes[0]["reason"], "module_added");
        let dup = json!([{"id": "x"}, {"id": "x"}]);
        assert_eq!(key_field(dup.as_array().unwrap(), dup.as_array().unwrap()), None);
    }

    #[test]
    fn diff_reports_required_added_and_same_version_drift() {
        let old = json!({"schema":"nf-recipe/1","id":"rcp-aa","version":"1.0.0","title":"a","form":"longform",
            "refs":{"pack":{"id":"pp","version":"1.0.0","tree":"a".repeat(64)},"graph":{"id":"g","digest":"b".repeat(64)},"spec":{"id":"s","digest":"c".repeat(64)}},
            "output_presets":["md"],"parameter_schema":{"type":"object","additionalProperties":false,"properties":{"tone":{"type":"string"}},"required":[]}});
        let mut new = old.clone();
        new["parameter_schema"]["required"] = json!(["tone"]);
        let d = diff_recipes(&old, &new).unwrap();
        assert_eq!(d["severity"]["breaking"], true);
        let has = d["changes"].as_array().unwrap().iter().any(|c| c["path"] == "parameter_schema.required" && c["kind"] == "added" && c["breaking"] == true);
        assert!(has);
        let mut drift = old.clone();
        drift["title"] = json!("changed but same version");
        let dd = diff_recipes(&old, &drift).unwrap();
        assert_eq!(dd["same"], false);
        assert_eq!(dd["same_version_diff_digest"], true);
        assert_eq!(dd["severity"]["breaking"], true);
        assert!(dd["severity"]["reasons"].as_array().unwrap().iter().any(|r| r == "same_version_different_digest"));
    }
}
