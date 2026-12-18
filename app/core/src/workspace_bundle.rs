//! V6-59 工作区可携带包（nf-workspace-bundle/1）：单项目可携带 zip。
//! - 导出：锚定一个已保存的 production order，沿真实依赖收集 生产单/做法/可解析 spec/graph/template/输入/run 目录/锁/历史报告摘要，
//!   明确排除无关项目与无关 store 文件；manifest.json 记录每个文件的 payload path、root_path、sha256、bytes、role；
//!   确定性 zip（zipsec 固定 mtime/权限/排序，manifest 规范化 JSON）；bundle_id=wsb_<manifest_digest[:16]>。
//! - 复核：verify 逐文件 sha256/bytes、manifest_digest/bundle_id 复算、清单外文件/缺 payload/路径穿越/symlink/重名/zip bomb 全部 fail-closed；
//!   对已导入 root 的 bundle_id 还复核恢复后的文件与 manifest 一致。
//! - 导入：另一 root/空目录，校验通过后按 root_path 恢复文件；目标已有同内容文件幂等 already=true；不同内容冲突拒收零写；
//!   缺件（manifest.missing 非空）导入后 status=incomplete、ready_for_continue=false、continuable=false，绝不冒充 ready。
//!   完整包导入后可直接用既有 V6-39 rebuild verify / V6-40 impact analyze 等操作续跑与重建（本模块不改既有语义）。
//! - 写面 export/import 需显式 confirm=true + 非空 reason（capability edit + consent 由注册表/协议层约束）；读面 show/verify/list 零写 root。

use crate::canonical::{canonical_string_allow_float, digest_value, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::zipsec::{read_zip_bytes, zip_bytes};
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const MANIFEST_SCHEMA_NAME: &str = "nf-workspace-bundle";
pub const EXPORT_SCHEMA_NAME: &str = "nf-workspace-bundle-export";
pub const IMPORT_SCHEMA_NAME: &str = "nf-workspace-bundle-import";
pub const VERIFY_SCHEMA_NAME: &str = "nf-workspace-bundle-verify";
pub const SHOW_SCHEMA_NAME: &str = "nf-workspace-bundle-show";
pub const LIST_SCHEMA_NAME: &str = "nf-workspace-bundle-list";
const BUNDLE_SCHEMA_VALUE: &str = "nf-workspace-bundle/1";
const BUNDLE_DIR: &str = "workspace-bundles";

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

fn valid_order_id(s: &str) -> bool {
    s.starts_with("po_") && s.len() >= 4 && s.len() <= 66 && s.bytes().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'_' || c == b'-')
}

fn valid_bundle_id(s: &str) -> bool {
    s.len() == 20 && s.starts_with("wsb_") && s[4..].bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

fn valid_project_id(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 64
        && s.bytes().enumerate().all(|(i, c)| {
            if i == 0 { c.is_ascii_lowercase() || c.is_ascii_digit() } else { c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'.' || c == b'_' || c == b'-' }
        })
}

fn ipath(s: &str) -> String {
    if s.is_empty() { "$".to_string() } else { s.to_string() }
}

fn issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "path": ipath(path), "message": message.into(), "fix": fix.into()})
}

fn self_check(schema: &str, value: &Value) -> Result<(), CoreError> {
    let issues = crate::schema::validate(schema, value);
    if let Some(i) = issues.first() {
        return Err(err("NF-WSB-002", format!("内部 schema 自检失败（{schema}）：{} @ {}", i.message, ipath(&i.path))));
    }
    Ok(())
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    let raw = req.get("root").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-WSB-001", "$.root", "缺必填字段 root（NF Studio 数据根）"))?;
    Ok(PathBuf::from(raw))
}

fn opt_str(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.clone())),
        Some(_) => Err(err_at("NF-WSB-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn need_str(req: &Value, key: &str) -> Result<String, CoreError> {
    match req.get(key) {
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(s.trim().to_string()),
        Some(Value::String(_)) => Err(err_at("NF-WSB-001", &format!("$.{key}"), format!("{key} 不能为空"))),
        Some(_) => Err(err_at("NF-WSB-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
        None => Err(err_at("NF-WSB-001", &format!("$.{key}"), format!("缺必填字段 {key}"))),
    }
}

fn write_gate(req: &Value, op: &str, no_confirm: &str, no_reason: &str) -> Result<(String, String, String), CoreError> {
    let confirm = req.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm {
        return Err(err(no_confirm, format!("{op} 被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写"))
            .with_fix("显式同意后加 --confirm 并给 --reason（MCP 另需 consent=true + edit grant）")
            .at("$.confirm"));
    }
    let reason = req.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err(no_reason, format!("{op} 被拒绝：--reason 为空（写盘需显式原因）；零写"))
            .with_fix("给非空 --reason 说明为什么写这个包/导入此 root；空 reason 零写")
            .at("$.reason"));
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
    let tmp = dir.join(format!(".tmp-wsb-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err(code, format!("写临时文件失败（{}）：{e}", tmp.display())));
    }
    match fs::rename(&tmp, path) {
        Ok(_) => Ok(()),
        Err(first) => {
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

fn display_path(root: &Path, out: &Path) -> String {
    if let Ok(rel) = out.strip_prefix(root) {
        let s = rel.to_string_lossy().replace('\\', "/");
        if !s.is_empty() {
            return s;
        }
    }
    out.to_string_lossy().replace('\\', "/")
}

fn read_dir_sorted(dir: &Path) -> Vec<PathBuf> {
    let mut v: Vec<PathBuf> = match fs::read_dir(dir) {
        Ok(rd) => rd.flatten().map(|e| e.path()).collect(),
        Err(_) => Vec::new(),
    };
    v.sort();
    v
}

fn list_json_files(root: &Path, dir: &str) -> Vec<String> {
    let mut out = Vec::new();
    for p in read_dir_sorted(&root.join(dir)) {
        let Some(name) = p.file_name().and_then(|x| x.to_str()) else { continue; };
        if !name.ends_with(".json") { continue; }
        if let Ok(m) = fs::symlink_metadata(&p) {
            if m.is_file() && !m.file_type().is_symlink() {
                out.push(format!("{dir}/{name}"));
            }
        }
    }
    out
}

fn walk_rel(root: &Path, rel: &str, out: &mut Vec<String>) {
    let dir = root.join(rel);
    let Ok(meta) = fs::symlink_metadata(&dir) else { return; };
    if meta.file_type().is_symlink() || !meta.is_dir() { return; }
    for p in read_dir_sorted(&dir) {
        let Some(name) = p.file_name().and_then(|x| x.to_str()) else { continue; };
        let child_rel = format!("{rel}/{name}");
        let Ok(m) = fs::symlink_metadata(&p) else { continue; };
        if m.file_type().is_symlink() { continue; }
        if m.is_dir() {
            walk_rel(root, &child_rel, out);
        } else if m.is_file() {
            out.push(child_rel);
        }
    }
}

fn role_key(role: &str) -> &'static str {
    match role {
        "production_order" => "production_order",
        "lock" => "locks",
        "input" => "inputs",
        "recipe" => "recipes",
        "run" => "runs",
        "history" => "history",
        "spec" => "specs",
        "graph" => "graphs",
        "template" => "templates",
        "dataset" => "datasets",
        _ => "other",
    }
}

fn dep(kind: &str, refv: impl Into<String>, digest: Option<&str>, status: &str, path: Option<&str>, needed_by: &str, reason: Option<&str>) -> Value {
    json!({
        "kind": kind, "ref": refv.into(), "digest": digest, "status": status, "path": path, "needed_by": needed_by, "reason": reason
    })
}

fn miss(kind: &str, refv: Option<&str>, slot: Option<&str>, needed_by: &str, reason: &str, expected: Option<&str>, actual: Option<&str>, path: Option<&str>) -> Value {
    json!({
        "kind": kind, "ref": refv, "slot": slot, "needed_by": needed_by, "reason": reason,
        "expected_digest": expected, "actual_digest": actual, "path": path
    })
}

struct FileRec {
    root_path: String,
    role: String,
    artifact_id: Option<String>,
    bytes: Vec<u8>,
}

fn add_file(files: &mut BTreeMap<String, FileRec>, root: &Path, rel: &str, role: &str, artifact_id: Option<&str>) -> bool {
    if crate::fsutil::validate_rel_path(rel).is_err() {
        return false;
    }
    if let Some(f) = files.get_mut(rel) {
        if f.role == "other" && role != "other" {
            f.role = role.to_string();
        }
        if f.artifact_id.is_none() && artifact_id.is_some() {
            f.artifact_id = artifact_id.map(|s| s.to_string());
        }
        return true;
    }
    let p = root.join(rel);
    let Ok(meta) = fs::symlink_metadata(&p) else { return false; };
    if meta.file_type().is_symlink() || !meta.is_file() { return false; }
    let Ok(bytes) = fs::read(&p) else { return false; };
    files.insert(rel.to_string(), FileRec {
        root_path: rel.to_string(),
        role: role.to_string(),
        artifact_id: artifact_id.map(|s| s.to_string()),
        bytes,
    });
    true
}

fn add_bytes(files: &mut BTreeMap<String, FileRec>, root_path: &str, role: &str, artifact_id: Option<&str>, bytes: Vec<u8>) -> bool {
    if crate::fsutil::validate_rel_path(root_path).is_err() {
        return false;
    }
    if files.contains_key(root_path) {
        return false;
    }
    files.insert(root_path.to_string(), FileRec {
        root_path: root_path.to_string(),
        role: role.to_string(),
        artifact_id: artifact_id.map(|s| s.to_string()),
        bytes,
    });
    true
}

enum RefResolve {
    Found(String, Vec<u8>, Value),
    Mismatch(String, String, String),
    NotFound,
}

fn resolve_artifact_ref(root: &Path, r: &Value, kind: &str) -> RefResolve {
    let expected = sv(r, "digest").to_string();
    let want_sha = r.get("sha256").and_then(Value::as_str).filter(|s| hex64(s)).map(str::to_string);
    let path_hint = r.get("path").and_then(Value::as_str).filter(|s| !s.is_empty()).map(|s| s.replace('\\', "/"));
    let mut candidates: Vec<String> = Vec::new();
    if let Some(p) = &path_hint {
        candidates.push(p.clone());
    }
    match kind {
        "spec" => candidates.extend(list_json_files(root, "specs")),
        "graph" => candidates.extend(list_json_files(root, "graphs")),
        "protocol" => {
            candidates.extend(list_json_files(root, "specs"));
            candidates.extend(list_json_files(root, "graphs"));
            for d in read_dir_sorted(&root.join("templates")) {
                let Some(id) = d.file_name().and_then(|x| x.to_str()) else { continue; };
                for f in ["protocol.json", "spec.json", "pipeline.json"] {
                    let rel = format!("templates/{id}/{f}");
                    if root.join(&rel).is_file() {
                        candidates.push(rel);
                    }
                }
            }
        }
        _ => {}
    }
    let mut seen = BTreeSet::new();
    let mut first_mismatch: Option<(String, String)> = None;
    for rel in candidates {
        if !seen.insert(rel.clone()) { continue; }
        if crate::fsutil::validate_rel_path(&rel).is_err() { continue; }
        let p = root.join(&rel);
        let Ok(m) = fs::symlink_metadata(&p) else { continue; };
        if m.file_type().is_symlink() || !m.is_file() { continue; }
        let Ok(bytes) = fs::read(&p) else { continue; };
        if let Some(w) = &want_sha {
            if sha256_hex(&bytes) != *w {
                first_mismatch.get_or_insert((rel.clone(), sha256_hex(&bytes)));
                continue;
            }
        }
        let Ok(v) = serde_json::from_slice::<Value>(&bytes) else { continue; };
        let Ok(actual) = digest_value(&v) else { continue; };
        if !expected.is_empty() && actual == expected {
            return RefResolve::Found(rel, bytes, v);
        }
        if actual != expected {
            first_mismatch.get_or_insert((rel.clone(), actual));
        }
    }
    match first_mismatch {
        Some((rel, actual)) if path_hint.as_deref() == Some(rel.as_str()) => RefResolve::Mismatch(rel, actual, expected),
        _ => RefResolve::NotFound,
    }
}

fn collect_recipe_refs(
    root: &Path,
    recipe: &Value,
    recipe_rel: &str,
    files: &mut BTreeMap<String, FileRec>,
    deps: &mut Vec<Value>,
    missing: &mut Vec<Value>,
    ids: &mut BTreeSet<String>,
) {
    let Some(refs) = recipe.get("refs") else { return; };
    if let Some(p) = refs.get("pack") {
        let id = sv(p, "id");
        let ver = sv(p, "version");
        deps.push(dep("pack", format!("{id}@{ver}"), p.get("tree").and_then(Value::as_str), "external", None, recipe_rel, Some("domain_pack_resolved_outside_root")));
    }
    for (field, kind) in [("spec", "spec"), ("graph", "graph"), ("protocol", "protocol")] {
        let Some(r) = refs.get(field) else { continue; };
        if !r.is_object() { continue; }
        let rid = sv(r, "id").to_string();
        let rdig = sv(r, "digest").to_string();
        let path_hint = r.get("path").and_then(Value::as_str).map(|s| s.replace('\\', "/"));
        match resolve_artifact_ref(root, r, kind) {
            RefResolve::Found(rel, _bytes, _doc) => {
                let role = if rel.starts_with("templates/") { "template" } else { kind };
                if add_file(files, root, &rel, role, Some(&rid)) {
                    ids.insert(rid.clone());
                    deps.push(dep(kind, rid.clone(), Some(&rdig), "included", Some(&rel), recipe_rel, None));
                } else {
                    missing.push(miss(kind, Some(&rid), None, recipe_rel, "artifact_read_failed", Some(&rdig), None, Some(&rel)));
                }
            }
            RefResolve::Mismatch(rel, actual, expected) => {
                missing.push(miss(kind, Some(&rid), None, recipe_rel, "artifact_digest_mismatch", Some(&expected), Some(&actual), Some(&rel)));
            }
            RefResolve::NotFound => {
                missing.push(miss(kind, Some(&rid), None, recipe_rel, "artifact_not_found_in_project_store", Some(&rdig), None, path_hint.as_deref()));
            }
        }
    }
    for (field, kind) in [("modules", "module"), ("assets", "asset")] {
        if let Some(arr) = refs.get(field).and_then(Value::as_array) {
            for m in arr {
                let id = if kind == "asset" { sv(m, "key") } else { sv(m, "id") };
                let ver = m.get("version").and_then(Value::as_str).unwrap_or("");
                deps.push(dep(kind, format!("{id}@{ver}"), m.get("digest").and_then(Value::as_str), "external", None, recipe_rel, Some("domain_pack_resolved_outside_root")));
            }
        }
    }
    if let Some(arr) = recipe.get("constraint_packs").and_then(Value::as_array) {
        for cp in arr {
            let id = sv(cp, "id");
            let ver = cp.get("version").and_then(Value::as_str).unwrap_or("");
            deps.push(dep("constraint_pack", format!("{id}@{ver}"), cp.get("digest").and_then(Value::as_str), "external", None, recipe_rel, Some("external_pack")));
        }
    }
}

struct Built {
    manifest: Value,
    manifest_digest: String,
    bundle_id: String,
    zip: Vec<u8>,
}

fn build_bundle(
    root: &Path,
    order_id: &str,
    project_id: Option<String>,
    project_name: Option<String>,
    at: &str,
    by: &str,
) -> Result<Built, CoreError> {
    let order_rel = format!("orders/{order_id}.json");
    let order_bytes = fs::read(root.join(&order_rel))
        .map_err(|e| err("NF-WSB-003", format!("生产单 {order_id} 读不到（{order_rel}）：{e}"))
            .with_fix("确认 --root 与已保存的 --order-id（<root>/orders/<order_id>.json）"))?;
    let order: Value = serde_json::from_slice(&order_bytes)
        .map_err(|e| err("NF-WSB-003", format!("生产单 {order_id} 不是合法 JSON：{e}")).with_fix("修生产单文件或重新保存订单"))?;
    if !order.is_object() {
        return Err(err("NF-WSB-003", format!("生产单 {order_id} 顶层不是 JSON object")));
    }
    if let Some(i) = crate::schema::validate("nf-production-order", &order).first() {
        return Err(err("NF-WSB-003", format!("生产单 {order_id} 不满足 nf-production-order/1：{} @ {}", i.message, ipath(&i.path))).at(i.path.clone()));
    }
    if sv(&order, "id") != order_id {
        return Err(err("NF-WSB-003", format!("生产单 id 不符：文件 {order_rel} 内 id={}（期望 {order_id}）", sv(&order, "id"))));
    }
    let order_digest = digest_value(&order).map_err(|e| err("NF-WSB-003", format!("生产单 digest 无法计算：{}", e.message)))?;
    let order_title = {
        let t = sv(&order, "title");
        if t.is_empty() { order_id.to_string() } else { t.to_string() }
    };
    let pid = match project_id.filter(|s| !s.trim().is_empty()) {
        Some(s) => {
            let s = s.trim().to_string();
            if !valid_project_id(&s) {
                return Err(err_at("NF-WSB-001", "$.project_id", format!("project_id 非法：{s}（模式 ^[a-z0-9][a-z0-9._-]{{0,63}}$）")));
            }
            s
        }
        None => {
            let base: String = order_id.trim_start_matches("po_").chars().map(|c| if c.is_ascii_alphanumeric() || c == b'-' as char { c.to_ascii_lowercase() } else { '-' }).collect();
            let cand = format!("prj-{base}");
            if valid_project_id(&cand) { cand } else { format!("prj-{}", &dg(&json!({"order_id": order_id}))[..12]) }
        }
    };
    let pname = match project_name.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()) {
        Some(s) => s,
        None => order_title.clone(),
    };

    let mut files: BTreeMap<String, FileRec> = BTreeMap::new();
    let mut deps: Vec<Value> = Vec::new();
    let mut missing: Vec<Value> = Vec::new();
    let mut included_artifacts: BTreeSet<String> = BTreeSet::new();
    add_file(&mut files, root, &order_rel, "production_order", Some(order_id));
    included_artifacts.insert(order_id.to_string());
    deps.push(dep("production_order", order_id, Some(&order_digest), "included", Some(&order_rel), &order_rel, None));

    // ---- recipe + refs
    let mut recipe_id = String::new();
    match order.get("recipe").filter(|v| v.is_object()) {
        Some(rref) => {
            let rid = sv(rref, "id").to_string();
            let rver = sv(rref, "version").to_string();
            let rdig = sv(rref, "digest").to_string();
            recipe_id = rid.clone();
            let mut tries = vec![format!("recipes/{rid}.json")];
            tries.extend(list_json_files(root, "recipes"));
            let mut seen = BTreeSet::new();
            let mut found: Option<(String, Value)> = None;
            for rel in tries {
                if !seen.insert(rel.clone()) { continue; }
                let p = root.join(&rel);
                let Ok(m) = fs::symlink_metadata(&p) else { continue; };
                if m.file_type().is_symlink() || !m.is_file() { continue; }
                let Ok(bytes) = fs::read(&p) else { continue; };
                let Ok(doc) = serde_json::from_slice::<Value>(&bytes) else { continue; };
                if sv(&doc, "schema") != "nf-recipe/1" || sv(&doc, "id") != rid { continue; }
                if !rver.is_empty() && sv(&doc, "version") != rver { continue; }
                if dg(&doc) == rdig {
                    found = Some((rel, doc));
                    break;
                }
            }
            match found {
                Some((rel, rdoc)) => {
                    add_file(&mut files, root, &rel, "recipe", Some(&rid));
                    included_artifacts.insert(rid.clone());
                    deps.push(dep("recipe", format!("{rid}@{rver}"), Some(&rdig), "included", Some(&rel), &order_rel, None));
                    collect_recipe_refs(root, &rdoc, &rel, &mut files, &mut deps, &mut missing, &mut included_artifacts);
                }
                None => missing.push(miss("recipe", Some(&format!("{rid}@{rver}")), None, &order_rel, "recipe_not_found_in_project_store", Some(&rdig), None, Some(&format!("recipes/{rid}.json")))),
            }
        }
        None => missing.push(miss("recipe", None, None, &order_rel, "order_has_no_recipe", None, None, None)),
    }

    // ---- lock stores for this order
    for d in [format!("locks/{order_id}"), format!("input-locks/{order_id}")] {
        let mut ls = Vec::new();
        walk_rel(root, &d, &mut ls);
        let mut any = false;
        for rel in ls {
            if add_file(&mut files, root, &rel, "lock", None) {
                any = true;
            }
        }
        if any {
            deps.push(dep("lock", d.clone(), None, "included", Some(&d), &order_rel, None));
        }
    }

    // ---- runs referenced by order.runs[]
    let mut run_summaries: Vec<Value> = Vec::new();
    let mut inline_texts: BTreeMap<String, String> = BTreeMap::new();
    if let Some(runs) = order.get("runs").and_then(Value::as_array) {
        for rr in runs {
            let run_id = sv(rr, "run_id").to_string();
            let run_dir_raw = sv(rr, "run_dir").replace('\\', "/").trim_end_matches('/').to_string();
            let mut item = json!({
                "run_id": run_id, "run_dir": run_dir_raw, "status": "",
                "result_digest": Value::Null, "result_bytes": Value::Null, "run_json_digest": Value::Null
            });
            let valid = !run_dir_raw.is_empty() && crate::fsutil::validate_rel_path(&run_dir_raw).is_ok() && root.join(&run_dir_raw).is_dir();
            if !valid {
                missing.push(miss("run", Some(&run_id), None, &order_rel, "run_dir_missing", None, None, if run_dir_raw.is_empty() { None } else { Some(&run_dir_raw) }));
                run_summaries.push(item);
                continue;
            }
            let mut run_files = Vec::new();
            walk_rel(root, &run_dir_raw, &mut run_files);
            for rel in &run_files {
                let base = rel.rsplit('/').next().unwrap_or(rel);
                let role = if base == "lock.json" || base == "input-lock.json" {
                    "lock"
                } else if base == "provenance.json" || base == "run.json" || rel.contains("/rebuild-source/") {
                    "history"
                } else {
                    "run"
                };
                add_file(&mut files, root, rel, role, None);
            }
            deps.push(dep("run", run_id.clone(), None, "included", Some(&run_dir_raw), &order_rel, None));
            let run_json_p = root.join(&run_dir_raw).join("run.json");
            if let Ok(rb) = fs::read(&run_json_p) {
                item["run_json_digest"] = json!(sha256_hex(&rb));
                if let Ok(rv) = serde_json::from_slice::<Value>(&rb) {
                    if rv.is_object() {
                        if !sv(&rv, "run_id").is_empty() {
                            item["run_id"] = json!(sv(&rv, "run_id"));
                        }
                        item["status"] = json!(sv(&rv, "status"));
                    }
                }
            }
            let result_p = root.join(&run_dir_raw).join("result.md");
            if let Ok(rb) = fs::read(&result_p) {
                item["result_digest"] = json!(sha256_hex(&rb));
                item["result_bytes"] = json!(rb.len() as u64);
            }
            let texts_p = root.join(&run_dir_raw).join("rebuild-source").join("inputs.json");
            if let Ok(tb) = fs::read(&texts_p) {
                if let Ok(tv) = serde_json::from_slice::<Value>(&tb) {
                    if let Some(map) = tv.as_object() {
                        for (k, v) in map {
                            if let Some(s) = v.as_str() {
                                inline_texts.insert(k.clone(), s.to_string());
                            }
                        }
                    }
                }
            }
            run_summaries.push(item);
        }
    }

    // ---- order inputs
    if let Some(inputs) = order.get("inputs").and_then(Value::as_array) {
        for inp in inputs {
            let slot = sv(inp, "slot").to_string();
            let kind = sv(inp, "kind").to_string();
            let digest_opt = inp.get("digest").and_then(Value::as_str).filter(|s| hex64(s)).map(str::to_string);
            let uri_opt = inp.get("uri").and_then(Value::as_str).map(|s| s.replace('\\', "/"));
            let needed_by = order_rel.clone();
            match kind.as_str() {
                "file" => {
                    let Some(dg_expected) = digest_opt.clone() else {
                        missing.push(miss("input", uri_opt.as_deref(), Some(&slot), &needed_by, "input_digest_missing", None, None, uri_opt.as_deref()));
                        continue;
                    };
                    let Some(uri) = uri_opt.clone() else {
                        missing.push(miss("input", None, Some(&slot), &needed_by, "input_uri_missing", Some(&dg_expected), None, None));
                        continue;
                    };
                    if crate::fsutil::validate_rel_path(&uri).is_err() {
                        missing.push(miss("input", Some(&uri), Some(&slot), &needed_by, "input_uri_not_root_relative", Some(&dg_expected), None, Some(&uri)));
                        continue;
                    }
                    let p = root.join(&uri);
                    let Ok(meta) = fs::symlink_metadata(&p) else {
                        missing.push(miss("input", Some(&uri), Some(&slot), &needed_by, "input_not_found", Some(&dg_expected), None, Some(&uri)));
                        continue;
                    };
                    if meta.file_type().is_symlink() || !meta.is_file() {
                        missing.push(miss("input", Some(&uri), Some(&slot), &needed_by, "input_not_regular_file", Some(&dg_expected), None, Some(&uri)));
                        continue;
                    }
                    let bytes = fs::read(&p).map_err(|e| err("NF-WSB-007", format!("读取输入失败（{uri}）：{e}")))?;
                    let actual = sha256_hex(&bytes);
                    if actual != dg_expected {
                        missing.push(miss("input", Some(&uri), Some(&slot), &needed_by, "digest_mismatch", Some(&dg_expected), Some(&actual), Some(&uri)));
                        continue;
                    }
                    if add_file(&mut files, root, &uri, "input", Some(&slot)) {
                        deps.push(dep("input", format!("{slot}:{kind}"), Some(&dg_expected), "included", Some(&uri), &needed_by, None));
                    } else {
                        missing.push(miss("input", Some(&uri), Some(&slot), &needed_by, "input_read_failed", Some(&dg_expected), Some(&actual), Some(&uri)));
                    }
                }
                "text" => {
                    let Some(dg_expected) = digest_opt.clone() else {
                        missing.push(miss("input", None, Some(&slot), &needed_by, "input_digest_missing", None, None, None));
                        continue;
                    };
                    let Some(text) = inline_texts.get(&slot) else {
                        missing.push(miss("input", None, Some(&slot), &needed_by, "text_input_not_recoverable_from_root", Some(&dg_expected), None, None));
                        continue;
                    };
                    let bytes = text.as_bytes().to_vec();
                    let actual = sha256_hex(&bytes);
                    if actual != dg_expected {
                        missing.push(miss("input", None, Some(&slot), &needed_by, "digest_mismatch", Some(&dg_expected), Some(&actual), None));
                        continue;
                    }
                    let safe_slot: String = slot.chars().map(|c| if c.is_ascii_alphanumeric() || c == '-' || c == '_' { c } else { '_' }).collect();
                    let restore_rel = format!("inputs/workspace-bundle/{order_id}/{safe_slot}.txt");
                    if add_bytes(&mut files, &restore_rel, "input", Some(slot.as_str()), bytes) || files.contains_key(&restore_rel) {
                        deps.push(dep("input", format!("{slot}:{kind}"), Some(&dg_expected), "included", Some(&restore_rel), &needed_by, Some("text_from_run_snapshot_rebuild-source/inputs.json")));
                    } else {
                        missing.push(miss("input", None, Some(&slot), &needed_by, "text_input_restore_failed", Some(&dg_expected), Some(&actual), Some(&restore_rel)));
                    }
                }
                "dataset" => {
                    let mut found: Option<(String, Value)> = None;
                    for rel in list_json_files(root, "datasets") {
                        if let Ok(b) = fs::read(root.join(&rel)) {
                            if let Ok(doc) = serde_json::from_slice::<Value>(&b) {
                                if sv(&doc, "schema") == "nf-dataset/1" {
                                    if let Some(d) = digest_opt.as_deref() {
                                        if sv(&doc, "dataset_digest") == d {
                                            found = Some((rel, doc));
                                            break;
                                        }
                                    }
                                }
                            }
                        }
                    }
                    match found {
                        Some((rel, doc)) => {
                            let did = sv(&doc, "id").to_string();
                            add_file(&mut files, root, &rel, "dataset", Some(&did));
                            included_artifacts.insert(did.clone());
                            deps.push(dep("dataset", format!("{slot}:{}", if did.is_empty() { rel.clone() } else { did.clone() }), digest_opt.as_deref(), "included", Some(&rel), &needed_by, None));
                        }
                        None => missing.push(miss("dataset", uri_opt.as_deref(), Some(&slot), &needed_by, "dataset_not_found_in_project_store", digest_opt.as_deref(), None, uri_opt.as_deref())),
                    }
                }
                "url" => {
                    missing.push(miss("input", uri_opt.as_deref(), Some(&slot), &needed_by, "url_input_not_bundled", digest_opt.as_deref(), None, uri_opt.as_deref()));
                }
                _ => {
                    missing.push(miss("input", uri_opt.as_deref(), Some(&slot), &needed_by, "unsupported_input_kind", digest_opt.as_deref(), None, uri_opt.as_deref()));
                }
            }
        }
    }

    // ---- history reports bound to this order / recipe / included artifacts
    let mut impact_reports: i64 = 0;
    let mut regression_reports: i64 = 0;
    let mut rebuild_reports: i64 = 0;
    for rel in list_json_files(root, "rebuild-reports") {
        if let Ok(b) = fs::read(root.join(&rel)) {
            if let Ok(v) = serde_json::from_slice::<Value>(&b) {
                if sv(&v, "order_id") == order_id && add_file(&mut files, root, &rel, "history", None) {
                    rebuild_reports += 1;
                }
            }
        }
    }
    for rel in list_json_files(root, "regression-reports") {
        if let Ok(b) = fs::read(root.join(&rel)) {
            if let Ok(v) = serde_json::from_slice::<Value>(&b) {
                if !recipe_id.is_empty() && sv(&v, "recipe_id") == recipe_id && add_file(&mut files, root, &rel, "history", None) {
                    regression_reports += 1;
                    let sid = sv(&v, "suite_id").to_string();
                    if !sid.is_empty() {
                        let srel = format!("regression-suites/{sid}.json");
                        if let Ok(sb) = fs::read(root.join(&srel)) {
                            if let Ok(sdoc) = serde_json::from_slice::<Value>(&sb) {
                                add_file(&mut files, root, &srel, "history", None);
                                if let Some(cases) = sdoc.get("cases").and_then(Value::as_array) {
                                    for case in cases {
                                        if let Some(fs_arr) = case.pointer("/input/files").and_then(Value::as_array) {
                                            for f in fs_arr {
                                                if let Some(fp) = f.get("path").and_then(Value::as_str) {
                                                    for cand in [fp.to_string(), format!("regression-suites/{fp}"), format!("regression-suites/{sid}/{fp}")] {
                                                        if crate::fsutil::validate_rel_path(&cand).is_ok() && root.join(&cand).is_file() {
                                                            add_file(&mut files, root, &cand, "history", None);
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    let included_paths: BTreeSet<String> = files.keys().cloned().collect();
    for rel in list_json_files(root, "impact-reports") {
        if let Ok(b) = fs::read(root.join(&rel)) {
            if let Ok(v) = serde_json::from_slice::<Value>(&b) {
                let mut hit = false;
                for key in ["affected", "rebuild_plan"] {
                    if let Some(arr) = v.get(key).and_then(Value::as_array) {
                        for it in arr {
                            if let Some(ap) = it.pointer("/artifact/path").and_then(Value::as_str) {
                                if included_paths.contains(ap) {
                                    hit = true;
                                }
                            }
                            if let Some(aid) = it.pointer("/artifact/id").and_then(Value::as_str) {
                                if included_artifacts.contains(aid) {
                                    hit = true;
                                }
                            }
                        }
                    }
                }
                if hit && add_file(&mut files, root, &rel, "history", None) {
                    impact_reports += 1;
                }
            }
        }
    }

    // ---- build manifest.files & payload entries
    let mut manifest_files: Vec<Value> = Vec::new();
    let mut payload_entries: Vec<(String, Vec<u8>)> = Vec::new();
    let mut role_counts: BTreeMap<&'static str, i64> = BTreeMap::new();
    for k in ["production_order", "locks", "inputs", "recipes", "runs", "history", "specs", "graphs", "templates", "datasets", "other"] {
        role_counts.insert(k, 0);
    }
    let mut input_locks: i64 = 0;
    let mut run_locks: i64 = 0;
    for f in files.values() {
        let payload = format!("payload/{}", f.root_path);
        let mut e = Map::new();
        e.insert("path".into(), json!(payload));
        e.insert("root_path".into(), json!(f.root_path));
        e.insert("role".into(), json!(f.role));
        e.insert("digest".into(), json!(sha256_hex(&f.bytes)));
        e.insert("bytes".into(), json!(f.bytes.len() as u64));
        if let Some(id) = &f.artifact_id {
            e.insert("artifact_id".into(), json!(id));
        }
        manifest_files.push(Value::Object(e));
        *role_counts.entry(role_key(&f.role)).or_insert(0) += 1;
        if f.role == "lock" {
            let base = f.root_path.rsplit('/').next().unwrap_or("");
            if f.root_path.starts_with("input-locks/") || base == "input-lock.json" {
                input_locks += 1;
            } else {
                run_locks += 1;
            }
        }
        payload_entries.push((payload, f.bytes.clone()));
    }
    let included_roles = json!({
        "production_order": role_counts.get("production_order").copied().unwrap_or(0),
        "locks": role_counts.get("locks").copied().unwrap_or(0),
        "inputs": role_counts.get("inputs").copied().unwrap_or(0),
        "recipes": role_counts.get("recipes").copied().unwrap_or(0),
        "runs": role_counts.get("runs").copied().unwrap_or(0),
        "history": role_counts.get("history").copied().unwrap_or(0),
        "specs": role_counts.get("specs").copied().unwrap_or(0),
        "graphs": role_counts.get("graphs").copied().unwrap_or(0),
        "templates": role_counts.get("templates").copied().unwrap_or(0),
        "datasets": role_counts.get("datasets").copied().unwrap_or(0),
        "other": role_counts.get("other").copied().unwrap_or(0),
    });

    deps.sort_by_key(|v| canonical_string_allow_float(v));
    deps.dedup();
    missing.sort_by_key(|v| canonical_string_allow_float(v));
    missing.dedup();

    let order_history = order.get("history").and_then(Value::as_array).cloned().unwrap_or_default();
    let last = order_history.last();
    let mut hs = json!({
        "order_history_events": order_history.len() as i64,
        "last_action": last.and_then(|e| e.get("action")).and_then(Value::as_str).unwrap_or(""),
        "last_event_at": last.and_then(|e| e.get("at")).and_then(Value::as_str).unwrap_or(""),
        "runs": run_summaries,
        "input_locks": input_locks,
        "run_locks": run_locks,
        "impact_reports": impact_reports,
        "regression_reports": regression_reports,
        "rebuild_reports": rebuild_reports
    });
    let hsd = dg(&hs);
    hs["summary_digest"] = json!(hsd);

    let order_summary = json!({
        "id": order_id, "digest": order_digest,
        "revision": order.get("revision").and_then(Value::as_i64).unwrap_or(1),
        "state": sv(&order, "state"), "title": order_title
    });

    let mut body = Map::new();
    body.insert("schema".into(), json!(BUNDLE_SCHEMA_VALUE));
    body.insert("project".into(), json!({"id": pid, "name": pname}));
    body.insert("project_scope".into(), json!({
        "kind": "production_order_closure",
        "root_order_id": order_id,
        "included_order_ids": [order_id],
        "criteria": "anchor production order + dependency closure: recipe + resolvable spec/graph/template refs, order inputs, referenced run dirs, locks/<order>, input-locks/<order>, and history reports bound to this order/recipe/included artifacts; other orders/projects/files excluded",
        "excluded": [
            "production orders other than the anchor",
            "files and reports not reachable from the anchor order/recipe",
            "other projects and unrelated store files"
        ]
    }));
    body.insert("order".into(), order_summary.clone());
    body.insert("orders".into(), json!([order_summary]));
    body.insert("included_roles".into(), included_roles);
    body.insert("files".into(), Value::Array(manifest_files));
    body.insert("dependencies".into(), Value::Array(deps));
    body.insert("missing".into(), Value::Array(missing));
    body.insert("history_summary".into(), hs);
    body.insert("scope_limits".into(), json!([
        "domain-pack pack/module/asset references are recorded as external dependencies and are not copied from the installed app; destination must have the same installed domain packs",
        "datasets are included only when directly referenced by anchor order inputs or recipe refs; full V6-40 projection/card-deck/qa-set artifact graph closure is not performed in v1",
        "unrelated project data is excluded by construction; external URL inputs are never fetched and are reported as missing"
    ]));
    body.insert("policy".into(), json!({
        "unrelated_data": "excluded", "tamper": "fail_closed", "missing_dependencies": "listed_not_ready",
        "import_conflicts": "rejected_zero_write", "url_inputs": "not_fetched", "deterministic_zip": true
    }));
    body.insert("created_at".into(), json!(at));
    body.insert("by".into(), json!(by));
    let manifest_digest = dg(&Value::Object(body.clone()));
    let bundle_id = format!("wsb_{}", &manifest_digest[..16]);
    body.insert("bundle_id".into(), json!(bundle_id));
    body.insert("manifest_digest".into(), json!(manifest_digest));
    let manifest = Value::Object(body);
    let manifest_bytes = canonical_string_allow_float(&manifest).into_bytes();
    let mut zip_entries: Vec<(String, Vec<u8>)> = Vec::new();
    zip_entries.push(("manifest.json".to_string(), manifest_bytes));
    zip_entries.extend(payload_entries);
    let zip = zip_bytes(&zip_entries).map_err(|e| err("NF-WSB-007", format!("构建确定性 zip 失败：{}", e.message)))?;
    Ok(Built { manifest, manifest_digest, bundle_id, zip })
}

// ---------------------------------------------------------------- verify internals

struct ParsedZip {
    manifest: Value,
    entries: BTreeMap<String, Vec<u8>>,
}

fn zip_sec_issue(e: &CoreError) -> Value {
    match e.code.as_str() {
        "NF-SEC-001" => issue("NF-WSB-015", "$", format!("zip 路径穿越/不安全：{}", e.message), "拒绝该 zip；用 nf workspace-bundle export 从可信 root 重新导出，不要手改 zip entry 路径"),
        "NF-SEC-002" => issue("NF-WSB-015", "$", format!("zip 含符号链接或不支持的文件类型：{}", e.message), "重新 export 普通文件包（无 symlink/特殊 entry）"),
        "NF-SEC-003" => issue("NF-WSB-018", "$", format!("zip 超限/zip bomb/嵌套 zip：{}", e.message), "控制包体到 limits.json zip cap 内或重新 export"),
        "NF-PCK-003" => issue("NF-WSB-017", "$", format!("zip 内 entry 路径重复：{}", e.message), "拒绝重复 entry 的 zip；用 nf workspace-bundle export 重新生成"),
        _ => issue("NF-WSB-010", "$", format!("zip 解析失败/坏包：{}", e.message), "给 nf workspace-bundle export 生成的完整 zip；坏包重新导出/传输"),
    }
}

fn verify_zip_report(bytes: &[u8], zip_display: &str, restored_root: Option<&Path>) -> (Value, Option<ParsedZip>) {
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-workspace-bundle-verify/1"));
    m.insert("ok".into(), json!(false));
    m.insert("source".into(), json!(if restored_root.is_some() { "imported" } else { "zip" }));
    m.insert("zip_path".into(), json!(zip_display));
    m.insert("zip_sha256".into(), json!(sha256_hex(bytes)));
    m.insert("zip_bytes".into(), json!(bytes.len() as u64));
    for k in ["bundle_id", "project", "order_id", "order_digest", "manifest_digest", "recomputed_manifest_digest"] {
        m.insert(k.into(), Value::Null);
    }
    m.insert("files_checked".into(), json!(0));
    m.insert("restored_files_checked".into(), json!(0));
    m.insert("restored_ok".into(), json!(true));
    m.insert("missing".into(), json!([]));
    m.insert("complete".into(), json!(false));
    m.insert("ready_for_continue".into(), json!(false));
    let mut issues: Vec<Value> = Vec::new();
    let mut parsed: Option<ParsedZip> = None;

    'body: {
        let zs = match read_zip_bytes(bytes) {
            Ok(v) => v,
            Err(e) => {
                issues.push(zip_sec_issue(&e));
                break 'body;
            }
        };
        let mut entries: BTreeMap<String, Vec<u8>> = BTreeMap::new();
        for e in zs {
            entries.insert(e.name, e.data);
        }
        let Some(mbytes) = entries.get("manifest.json").cloned() else {
            issues.push(issue("NF-WSB-011", "manifest.json", "zip 内缺 manifest.json（不是 nf-workspace-bundle/1 包）", "给 nf workspace-bundle export 生成的 zip（根有 manifest.json + payload/）"));
            break 'body;
        };
        let manifest: Value = match serde_json::from_slice::<Value>(&mbytes) {
            Ok(v) if v.is_object() => v,
            Ok(_) => {
                issues.push(issue("NF-WSB-011", "manifest.json", "manifest.json 顶层必须是 JSON object", "重新导出；manifest.json 必须是 nf-workspace-bundle/1"));
                break 'body;
            }
            Err(e) => {
                issues.push(issue("NF-WSB-011", "manifest.json", format!("manifest.json 不是合法 JSON：{e}"), "重新导出；不要手改 manifest.json"));
                break 'body;
            }
        };
        for i in crate::schema::validate(MANIFEST_SCHEMA_NAME, &manifest).iter().take(8) {
            issues.push(issue("NF-WSB-012", &ipath(&i.path), format!("manifest.json 不满足 nf-workspace-bundle/1：{}", i.message), "按 app/schema/nf-workspace-bundle.schema.json 修；用 nf workspace-bundle export 重新导出，不要手改 manifest.json"));
        }
        if let Some(p) = manifest.get("project").filter(|v| v.is_object()) {
            m.insert("project".into(), p.clone());
        }
        if !sv(&manifest, "bundle_id").is_empty() {
            m.insert("bundle_id".into(), json!(sv(&manifest, "bundle_id")));
        }
        if let Some(o) = manifest.get("order").filter(|v| v.is_object()) {
            if !sv(o, "id").is_empty() {
                m.insert("order_id".into(), json!(sv(o, "id")));
                if hex64(sv(o, "digest")) {
                    m.insert("order_digest".into(), json!(sv(o, "digest")));
                }
            }
        }
        let declared = sv(&manifest, "manifest_digest").to_string();
        let bid = sv(&manifest, "bundle_id").to_string();
        if hex64(&declared) {
            m.insert("manifest_digest".into(), json!(declared));
        }
        let mut mm = manifest.as_object().cloned().unwrap_or_default();
        mm.remove("manifest_digest");
        mm.remove("bundle_id");
        let recomputed = dg(&Value::Object(mm));
        m.insert("recomputed_manifest_digest".into(), json!(recomputed));
        if declared != recomputed {
            issues.push(issue("NF-WSB-013", "$.manifest_digest", format!("manifest_digest 复算不符（声明 {declared}，复算 {recomputed}）：manifest 被改/摘要伪造"), "不要手改 manifest.json；用原可信包或重新 export"));
        }
        let want_id = format!("wsb_{}", &recomputed[..16]);
        if !bid.is_empty() && bid != want_id {
            issues.push(issue("NF-WSB-013", "$.bundle_id", format!("bundle_id 与 manifest_digest 不符（声明 {bid}，期望 {want_id}）"), "重新 export/import 生成合规包；bundle_id=wsb_<manifest_digest[:16]>"));
        }
        let files_arr = manifest.get("files").and_then(Value::as_array).cloned().unwrap_or_default();
        let mut listed: BTreeMap<String, (String, u64, String)> = BTreeMap::new();
        let mut root_paths: BTreeSet<String> = BTreeSet::new();
        let mut files_checked: u64 = 0;
        for (i, f) in files_arr.iter().enumerate() {
            let p = sv(f, "path").to_string();
            let d = sv(f, "digest").to_string();
            let b = f.get("bytes").and_then(Value::as_u64).unwrap_or(u64::MAX);
            let rp = sv(f, "root_path").to_string();
            if p.is_empty() || !p.starts_with("payload/") {
                issues.push(issue("NF-WSB-012", &format!("$.files[{i}].path"), format!("manifest.files[{i}].path 必须以 payload/ 开头：{p:?}"), "重新 export；不要手改 manifest.files"));
                continue;
            }
            if listed.contains_key(&p) {
                issues.push(issue("NF-WSB-017", &format!("$.files[{i}].path"), format!("manifest.files 重复列出路径 {p}"), "重新 export；每个 payload 文件只登记一次"));
                continue;
            }
            if crate::fsutil::validate_rel_path(&rp).is_err() || rp == "manifest.json" || rp.starts_with("workspace-bundles/") {
                issues.push(issue("NF-WSB-015", &format!("$.files[{i}].root_path"), format!("manifest.files[{i}].root_path 不安全/不允许：{rp:?}"), "拒绝该 zip；用 nf workspace-bundle export 从可信 root 重新导出"));
                continue;
            }
            if !root_paths.insert(rp.clone()) {
                issues.push(issue("NF-WSB-017", &format!("$.files[{i}].root_path"), format!("manifest.files 重复 root_path：{rp}"), "重新 export；每个项目文件只登记一次"));
            }
            listed.insert(p.clone(), (d.clone(), b, rp.clone()));
            match entries.get(&p) {
                None => issues.push(issue("NF-WSB-019", &format!("$.files[{i}].path"), format!("manifest.files 列出的文件在 zip 中缺失：{p}"), "重新导出/传输完整 zip（缺件 fail-closed）")),
                Some(data) => {
                    let actual = sha256_hex(data);
                    if actual != d {
                        issues.push(issue("NF-WSB-014", &format!("$.files[{i}].digest"), format!("文件 {p} sha256 不符（manifest {d} ≠ 实际 {actual}）：payload 被改/篡改"), "不要手改 zip payload；用原可信包或重新 export"));
                    }
                    if data.len() as u64 != b {
                        issues.push(issue("NF-WSB-014", &format!("$.files[{i}].bytes"), format!("文件 {p} 字节数不符（manifest {b} ≠ 实际 {}）", data.len()), "重新导出/传输完整 zip"));
                    }
                }
            }
            files_checked += 1;
        }
        for name in entries.keys() {
            if name != "manifest.json" && !listed.contains_key(name) {
                issues.push(issue("NF-WSB-016", name, format!("zip 内多出未在 manifest.files 登记的文件：{name}"), "删除未登记 entry 或重新 export；包内不允许清单外文件"));
            }
        }
        m.insert("files_checked".into(), json!(files_checked));
        if let Some(root) = restored_root {
            let mut rc: u64 = 0;
            let mut bad = false;
            for f in &files_arr {
                let rp = sv(f, "root_path").to_string();
                let d = sv(f, "digest").to_string();
                let b = f.get("bytes").and_then(Value::as_u64).unwrap_or(u64::MAX);
                if crate::fsutil::validate_rel_path(&rp).is_err() {
                    continue;
                }
                rc += 1;
                let p = root.join(&rp);
                let Ok(meta) = fs::symlink_metadata(&p) else {
                    bad = true;
                    issues.push(issue("NF-WSB-019", &rp, format!("已导入 root 缺少文件 {rp}"), "重新 import 完整包（同摘要幂等恢复）；缺文件不算 ready"));
                    continue;
                };
                if meta.file_type().is_symlink() || !meta.is_file() {
                    bad = true;
                    issues.push(issue("NF-WSB-014", &rp, format!("已导入路径 {rp} 不是普通文件（symlink/目录）"), "不要改已导入项目文件；用原可信包重新 import 到新 root"));
                    continue;
                }
                match fs::read(&p) {
                    Ok(data) => {
                        let actual = sha256_hex(&data);
                        if actual != d || data.len() as u64 != b {
                            bad = true;
                            issues.push(issue("NF-WSB-014", &rp, format!("已导入文件 {rp} 与 manifest 不符（被改/损坏：manifest {d}/{b} ≠ 实际 {actual}/{}）", data.len()), "不要手改已导入项目文件；用原可信包重新 import 到新 root，或重新 export"));
                        }
                    }
                    Err(e) => {
                        bad = true;
                        issues.push(issue("NF-WSB-019", &rp, format!("已导入 root 缺文件 {rp}：{e}"), "重新 import 完整包（同摘要幂等恢复）；缺文件不算 ready"));
                    }
                }
            }
            m.insert("restored_files_checked".into(), json!(rc));
            m.insert("restored_ok".into(), json!(!bad));
        }
        let man_missing = manifest.get("missing").and_then(Value::as_array).cloned().unwrap_or_default();
        let complete = man_missing.is_empty();
        m.insert("missing".into(), Value::Array(man_missing));
        m.insert("complete".into(), json!(complete));
        parsed = Some(ParsedZip { manifest: manifest.clone(), entries });
        break 'body;
    }

    let ok = issues.is_empty();
    m.insert("ok".into(), json!(ok));
    let complete = m.get("complete").and_then(Value::as_bool).unwrap_or(false);
    m.insert("ready_for_continue".into(), json!(ok && complete));
    m.insert("issues".into(), Value::Array(issues));
    let mut obj = Value::Object(m);
    let d = dg(&obj);
    obj["verify_digest"] = json!(d);
    (obj, parsed)
}

fn first_issue_error(report: &Value) -> CoreError {
    if let Some(i) = report.get("issues").and_then(Value::as_array).and_then(|a| a.first()) {
        let code = { let c = sv(i, "code"); if c.is_empty() { "NF-WSB-010".to_string() } else { c.to_string() } };
        let mut e = CoreError::new(&code).with_message(sv(i, "message").to_string());
        let fix = sv(i, "fix");
        if !fix.is_empty() {
            e = e.with_fix(fix.to_string());
        }
        let p = sv(i, "path");
        if !p.is_empty() {
            e = e.at(p.to_string());
        }
        return e;
    }
    err("NF-WSB-010", "工作区可携带包校验未通过（无详细 issue）")
}

fn select_zip_or_bundle_id(req: &Value) -> Result<(Option<String>, Option<String>), CoreError> {
    let zip_opt = opt_str(req, "zip")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    let bid_opt = opt_str(req, "bundle_id")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    if zip_opt.is_some() && bid_opt.is_some() {
        return Err(err_at("NF-WSB-001", "$", "zip 与 bundle_id 只能给一个（zip=外部 zip；bundle_id=已导入 root 的包）"));
    }
    Ok((zip_opt, bid_opt))
}

// ---------------------------------------------------------------- ops

pub fn workspace_bundle_export_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-WSB-001", "workspace-bundle-export 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let order_id = need_str(req, "order_id")?;
    if !valid_order_id(&order_id) {
        return Err(err_at("NF-WSB-001", "$.order_id", format!("order_id 非法：{order_id}（应为已保存的 po_... 生产单 id）")));
    }
    let (by, at, reason) = write_gate(req, "workspace-bundle-export", "NF-WSB-004", "NF-WSB-005")?;
    let project_id = opt_str(req, "project_id")?;
    let project_name = opt_str(req, "project_name")?;
    let built = build_bundle(&root, &order_id, project_id, project_name, &at, &by)?;
    let out_path = match opt_str(req, "out")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()) {
        Some(s) => PathBuf::from(s),
        None => root.join(BUNDLE_DIR).join(format!("{}.zip", built.bundle_id)),
    };
    let already = if out_path.exists() {
        let existing = fs::read(&out_path).map_err(|e| err("NF-WSB-007", format!("读取已有输出失败（{}）：{e}", out_path.display())))?;
        if existing == built.zip {
            true
        } else {
            return Err(err("NF-WSB-006", format!("导出目标已存在且内容不同（不覆盖）：{}（已有 {} 字节，新包 {} 字节）", out_path.display(), existing.len(), built.zip.len()))
                .with_fix("换 --out 或先备份/移走旧文件；相同内容重复导出会返回 already=true 幂等").at("$.out"));
        }
    } else {
        let existed = out_path.exists();
        atomic_write(&out_path, &built.zip, "NF-WSB-007")?;
        if let Some(parent) = out_path.parent() {
            if out_path.exists() && existed {
                // unreachable (existed branch above), kept for clarity
                let _ = parent;
            }
        }
        false
    };
    let manifest = &built.manifest;
    let files_arr = manifest.get("files").and_then(Value::as_array).cloned().unwrap_or_default();
    let missing = manifest.get("missing").and_then(Value::as_array).cloned().unwrap_or_default();
    let ext_count = manifest.get("dependencies").and_then(Value::as_array).map(|a| a.iter().filter(|d| sv(d, "status") == "external").count()).unwrap_or(0) as i64;
    let complete = missing.is_empty();
    let zip_display = display_path(&root, &out_path);
    let mut out = json!({
        "schema": "nf-workspace-bundle-export/1",
        "bundle_id": built.bundle_id,
        "project": manifest.get("project").cloned().unwrap_or(Value::Null),
        "order_id": order_id,
        "manifest_digest": built.manifest_digest,
        "zip_path": zip_display,
        "zip_sha256": sha256_hex(&built.zip),
        "zip_bytes": built.zip.len() as u64,
        "file_count": files_arr.len() as i64,
        "included_roles": manifest.get("included_roles").cloned().unwrap_or(Value::Null),
        "complete": complete,
        "ready_for_continue": complete,
        "missing": missing,
        "missing_count": missing.len() as i64,
        "external_ref_count": ext_count,
        "already": already,
        "at": at,
        "by": by,
        "reason": reason,
    });
    let d = dg(&out);
    out["export_digest"] = json!(d);
    self_check(EXPORT_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

pub fn workspace_bundle_verify_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-WSB-001", "workspace-bundle-verify 请求必须是 JSON object"));
    }
    let (zip_opt, bid_opt) = select_zip_or_bundle_id(req)?;
    if let Some(zip) = zip_opt {
        let path = PathBuf::from(&zip);
        let bytes = fs::read(&path).map_err(|e| err("NF-WSB-010", format!("包 zip 读不到（{zip}）：{e}")).with_fix("给存在的 zip 路径（nf workspace-bundle export 输出或另一机带来的包）"))?;
        let display = zip.replace('\\', "/");
        let (report, _) = verify_zip_report(&bytes, &display, None);
        self_check(VERIFY_SCHEMA_NAME, &report)?;
        return Ok((0, report));
    }
    if let Some(bid) = bid_opt {
        if !valid_bundle_id(&bid) {
            return Err(err_at("NF-WSB-001", "$.bundle_id", format!("bundle_id 非法：{bid}（应为 wsb_<16hex>）")));
        }
        let root = req_root(req)?;
        let path = root.join(BUNDLE_DIR).join(format!("{bid}.zip"));
        let bytes = fs::read(&path).map_err(|e| err("NF-WSB-025", format!("已存包 {bid} 读不到（{}）：{e}", path.display())).with_fix("用 nf workspace-bundle list --root D 查看已有包；确认 --root 与 bundle_id"))?;
        let display = display_path(&root, &path);
        let (mut report, _) = verify_zip_report(&bytes, &display, Some(&root));
        if sv(&report, "bundle_id") != bid {
            let mut issues = report.get("issues").and_then(Value::as_array).cloned().unwrap_or_default();
            issues.push(issue("NF-WSB-025", "$.bundle_id", format!("已存包文件名 bundle_id={bid} 与 manifest.bundle_id={} 不符（或 manifest 坏）", sv(&report, "bundle_id")), "重新 export/import 生成合规包；不要改文件名或 manifest"));
            report["issues"] = Value::Array(issues);
            report["ok"] = json!(false);
            report["ready_for_continue"] = json!(false);
            report.as_object_mut().map(|o| { o.remove("verify_digest"); });
            let d = dg(&report);
            report["verify_digest"] = json!(d);
        }
        self_check(VERIFY_SCHEMA_NAME, &report)?;
        return Ok((0, report));
    }
    Err(err_at("NF-WSB-001", "$", "verify 需要 zip 或 bundle_id（配 root）"))
}

pub fn workspace_bundle_show_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-WSB-001", "workspace-bundle-show 请求必须是 JSON object"));
    }
    let (zip_opt, bid_opt) = select_zip_or_bundle_id(req)?;
    let mut root_for_bid: Option<PathBuf> = None;
    let (bytes, display, source) = if let Some(zip) = zip_opt {
        let bytes = fs::read(PathBuf::from(&zip)).map_err(|e| err("NF-WSB-010", format!("包 zip 读不到（{zip}）：{e}")).with_fix("给存在的 zip 路径（nf workspace-bundle export 输出）"))?;
        (bytes, zip.replace('\\', "/"), "zip")
    } else if let Some(bid) = bid_opt {
        if !valid_bundle_id(&bid) {
            return Err(err_at("NF-WSB-001", "$.bundle_id", format!("bundle_id 非法：{bid}（应为 wsb_<16hex>）")));
        }
        let root = req_root(req)?;
        let path = root.join(BUNDLE_DIR).join(format!("{bid}.zip"));
        let bytes = fs::read(&path).map_err(|e| err("NF-WSB-025", format!("已存包 {bid} 读不到（{}）：{e}", path.display())).with_fix("用 nf workspace-bundle list --root D 查看已有包；确认 --root 与 bundle_id"))?;
        let display = display_path(&root, &path);
        root_for_bid = Some(root);
        (bytes, display, "imported")
    } else {
        return Err(err_at("NF-WSB-001", "$", "show 需要 zip 或 bundle_id（配 root）"));
    };
    let (report, parsed) = verify_zip_report(&bytes, &display, None);
    if !report.get("ok").and_then(Value::as_bool).unwrap_or(false) {
        return Err(first_issue_error(&report));
    }
    let Some(p) = parsed else {
        return Err(err("NF-WSB-011", "manifest.json 无法解析"));
    };
    let manifest = p.manifest;
    let files_arr = manifest.get("files").and_then(Value::as_array).cloned().unwrap_or_default();
    let total_bytes: u64 = files_arr.iter().filter_map(|f| f.get("bytes").and_then(Value::as_u64)).sum();
    let ext_count = manifest.get("dependencies").and_then(Value::as_array).map(|a| a.iter().filter(|d| sv(d, "status") == "external").count()).unwrap_or(0) as i64;
    let dep_count = manifest.get("dependencies").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0) as i64;
    let missing_count = manifest.get("missing").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0) as i64;
    let complete = missing_count == 0;
    let project = manifest.get("project").cloned().unwrap_or(Value::Null);
    let order_id = manifest.pointer("/order/id").and_then(Value::as_str).unwrap_or("").to_string();
    let order_digest = manifest.pointer("/order/digest").and_then(Value::as_str).unwrap_or("").to_string();
    let summary = json!({
        "manifest_digest": sv(&manifest, "manifest_digest"),
        "project": project,
        "order_id": order_id,
        "order_digest": order_digest,
        "file_count": files_arr.len() as i64,
        "total_bytes": total_bytes,
        "included_roles": manifest.get("included_roles").cloned().unwrap_or(Value::Null),
        "missing_count": missing_count,
        "complete": complete,
        "ready_for_continue": complete,
        "external_ref_count": ext_count,
        "dependencies_count": dep_count,
    });
    let import_status: Value = match &root_for_bid {
        Some(root) => {
            let bid = sv(&manifest, "bundle_id").to_string();
            let rp = root.join(BUNDLE_DIR).join("imports").join(format!("{bid}.json"));
            match fs::read(&rp).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()) {
                Some(rec) if sv(&rec, "status") == "ready" || sv(&rec, "status") == "incomplete" => json!(sv(&rec, "status")),
                _ => Value::Null,
            }
        }
        None => Value::Null,
    };
    let mut out = json!({
        "schema": "nf-workspace-bundle-show/1",
        "source": source,
        "zip_path": display,
        "zip_sha256": sha256_hex(&bytes),
        "zip_bytes": bytes.len() as u64,
        "bundle_id": sv(&manifest, "bundle_id"),
        "manifest": manifest,
        "summary": summary,
        "import_status": import_status,
    });
    let d = dg(&out);
    out["show_digest"] = json!(d);
    self_check(SHOW_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

pub fn workspace_bundle_import_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-WSB-001", "workspace-bundle-import 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let zip = need_str(req, "zip")?;
    let (by, at, reason) = write_gate(req, "workspace-bundle-import", "NF-WSB-022", "NF-WSB-023")?;
    let zip_path = PathBuf::from(&zip);
    let bytes = fs::read(&zip_path).map_err(|e| err("NF-WSB-010", format!("包 zip 读不到（{zip}）：{e}")).with_fix("给存在的 zip 路径（另一机带来的 nf workspace-bundle export zip）"))?;
    let zip_display = zip.replace('\\', "/");
    let (report, parsed) = verify_zip_report(&bytes, &zip_display, None);
    if !report.get("ok").and_then(Value::as_bool).unwrap_or(false) {
        return Err(first_issue_error(&report));
    }
    let Some(p) = parsed else {
        return Err(err("NF-WSB-011", "manifest.json 无法解析"));
    };
    let manifest = p.manifest;
    let bundle_id = sv(&manifest, "bundle_id").to_string();
    let manifest_digest = dg(&manifest) == sv(&manifest, "manifest_digest") || hex64(sv(&manifest, "manifest_digest"));
    let _ = manifest_digest;
    let files_arr = manifest.get("files").and_then(Value::as_array).cloned().unwrap_or_default();
    let missing = manifest.get("missing").and_then(Value::as_array).cloned().unwrap_or_default();
    let ext_refs: Vec<Value> = manifest.get("dependencies").and_then(Value::as_array).map(|a| a.iter().filter(|d| sv(d, "status") == "external").cloned().collect()).unwrap_or_default();
    let complete = missing.is_empty();
    let status = if complete { "ready" } else { "incomplete" };

    // pre-check conflicts (zero write on conflict)
    let mut plans: Vec<(String, String, u64, Vec<u8>)> = Vec::new();
    let mut already_paths: BTreeSet<String> = BTreeSet::new();
    let mut conflicts: Vec<Value> = Vec::new();
    for f in &files_arr {
        let root_path = sv(f, "root_path").to_string();
        let payload = sv(f, "path").to_string();
        let digest = sv(f, "digest").to_string();
        let nbytes = f.get("bytes").and_then(Value::as_u64).unwrap_or(u64::MAX);
        if crate::fsutil::validate_rel_path(&root_path).is_err() || root_path == "manifest.json" || root_path.starts_with(BUNDLE_DIR) {
            return Err(err_at("NF-WSB-015", &root_path, format!("manifest.files 的 root_path 不安全/不允许：{root_path:?}")));
        }
        let Some(data) = p.entries.get(&payload) else {
            return Err(err("NF-WSB-019", format!("zip 缺 payload：{payload}")));
        };
        if (data.len() as u64) != nbytes || sha256_hex(data) != digest {
            return Err(err("NF-WSB-014", format!("payload 与 manifest 不符：{payload}")));
        }
        let target = root.join(&root_path);
        if target.exists() || fs::symlink_metadata(&target).is_ok() {
            let meta = fs::symlink_metadata(&target).map_err(|e| err("NF-WSB-024", format!("检查目标失败（{}）：{e}", target.display())))?;
            if meta.file_type().is_symlink() || !meta.is_file() {
                conflicts.push(json!({"root_path": root_path, "reason": "existing_path_not_regular_file"}));
                continue;
            }
            let existing = fs::read(&target).map_err(|e| err("NF-WSB-024", format!("读取已存在目标失败（{root_path}）：{e}")))?;
            if sha256_hex(&existing) == digest && existing.len() as u64 == nbytes {
                already_paths.insert(root_path.clone());
            } else {
                conflicts.push(json!({"root_path": root_path, "reason": "existing_file_differs", "expected_digest": digest, "actual_digest": sha256_hex(&existing), "expected_bytes": nbytes, "actual_bytes": existing.len() as u64}));
            }
        } else {
            plans.push((root_path, digest, nbytes, data.clone()));
        }
    }
    let store_dir = root.join(BUNDLE_DIR);
    let dest_zip = store_dir.join(format!("{bundle_id}.zip"));
    let mut zip_already = false;
    if dest_zip.exists() {
        let ex = fs::read(&dest_zip).map_err(|e| err("NF-WSB-024", format!("读取已存包失败（{}）：{e}", dest_zip.display())))?;
        if ex == bytes {
            zip_already = true;
        } else {
            conflicts.push(json!({"root_path": format!("{BUNDLE_DIR}/{bundle_id}.zip"), "reason": "existing_stored_bundle_differs"}));
        }
    }
    let receipt_path = store_dir.join("imports").join(format!("{bundle_id}.json"));
    if !conflicts.is_empty() {
        let paths: Vec<String> = conflicts.iter().filter_map(|c| c.get("root_path").and_then(Value::as_str)).map(str::to_string).collect();
        let mut e = err("NF-WSB-021", format!("导入被拒绝（零写）：目标 root 已有 {} 处不同内容/冲突：{}（最多列 8 处）", conflicts.len(), paths.iter().take(8).cloned().collect::<Vec<_>>().join(", ")))
            .with_fix("不要覆盖现有项目文件；用空 root 导入，或先备份/移走冲突文件；相同内容重复导入幂等 already=true");
        if let Some(first) = paths.first() {
            e = e.at(first.clone());
        }
        return Err(e);
    }
    // write new files (track for rollback)
    let mut written: Vec<PathBuf> = Vec::new();
    for (root_path, _digest, _nbytes, data) in &plans {
        let target = root.join(root_path);
        if let Some(parent) = target.parent() {
            if let Err(e) = fs::create_dir_all(parent) {
                for w in &written { let _ = fs::remove_file(w); }
                return Err(err("NF-WSB-024", format!("创建目录失败（{}）：{e}", parent.display())));
            }
        }
        if let Err(e) = fs::write(&target, data) {
            for w in &written { let _ = fs::remove_file(w); }
            return Err(err("NF-WSB-024", format!("写文件失败（{root_path}）：{e}；已回滚本次新写 {} 个文件", written.len())));
        }
        written.push(target);
    }
    // copy zip into store
    let mut cleanup = |written: &[PathBuf]| { for w in written { let _ = fs::remove_file(w); } };
    if !zip_already {
        if let Err(e) = atomic_write(&dest_zip, &bytes, "NF-WSB-024") {
            cleanup(&written);
            return Err(e);
        }
    }
    // receipt
    let existing_receipt: Option<Value> = fs::read(&receipt_path).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok());
    let already = existing_receipt.as_ref().map(|r| sv(r, "manifest_digest") == sv(&manifest, "manifest_digest") && sv(r, "status") == status).unwrap_or(false);
    if existing_receipt.is_some() && !already {
        cleanup(&written);
        return Err(err("NF-WSB-026", format!("已存导入回执损坏或与包不符（{}）；拒绝覆盖，原先本次新写文件已回滚", display_path(&root, &receipt_path))).with_fix("不要手改 workspace-bundles/**；检查/移走损坏回执后重新 import 或换空 root"));
    }
    let files_total = files_arr.len() as i64;
    let files_written = plans.len() as i64;
    let files_already = already_paths.len() as i64;
    let order = manifest.get("order").cloned().unwrap_or(Value::Null);
    let order_id = sv(&order, "id").to_string();
    let external_ref_count = ext_refs.len() as i64;
    let next_steps: Vec<String> = if complete {
        vec![
            format!("nf rebuild verify {order_id} --root {}", root.display()),
            format!("nf impact analyze --root {} --diff diff.json（或 --change/--kind+--target 等既有 V6-40 入口）", root.display()),
            "nf workspace-bundle verify --root <root> --bundle-id <bundle_id>（复核导入后文件与摘要）".to_string(),
        ]
    } else {
        vec![
            "包不完整：按 missing[] 的 kind/ref/needed_by/reason 补回输入/做法/锁/run 后重新 export；本 root 不声称 ready/可续跑".to_string(),
            "完整包导出后用同 bundle_id 或新 bundle_id 重新 import；相同内容幂等".to_string(),
        ]
    };
    let receipt_display = display_path(&root, &receipt_path);
    let mut out = json!({
        "schema": "nf-workspace-bundle-import/1",
        "accepted": true,
        "already": already,
        "bundle_id": bundle_id,
        "project": manifest.get("project").cloned().unwrap_or(Value::Null),
        "order": order,
        "manifest_digest": sv(&manifest, "manifest_digest"),
        "zip_sha256": sha256_hex(&bytes),
        "zip_bytes": bytes.len() as u64,
        "status": status,
        "complete": complete,
        "ready_for_continue": complete,
        "continuable": complete,
        "missing": missing,
        "missing_count": missing.len() as i64,
        "external_refs": ext_refs,
        "files_total": files_total,
        "files_written": files_written,
        "files_already": files_already,
        "files_restored": files_total,
        "conflicts": [],
        "next_steps": next_steps,
        "at": at,
        "by": by,
        "reason": reason,
        "receipt_path": receipt_display,
    });
    let d = dg(&out);
    out["import_digest"] = json!(d);
    if !already {
        if let Err(e) = atomic_write(&receipt_path, canonical_string_allow_float(&out).as_bytes(), "NF-WSB-024") {
            cleanup(&written);
            return Err(e);
        }
    }
    let _ = external_ref_count;
    self_check(IMPORT_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

pub fn workspace_bundle_list_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-WSB-001", "workspace-bundle-list 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let dir = root.join(BUNDLE_DIR);
    let mut bundles: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let mut seen_ids: BTreeSet<String> = BTreeSet::new();
    let mut zips: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        for e in rd.flatten() {
            let p = e.path();
            if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("zip") {
                zips.push(p);
            }
        }
    }
    zips.sort();
    for p in zips {
        let rel = display_path(&root, &p);
        let stem = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
        let bytes = match fs::read(&p) {
            Ok(b) => b,
            Err(e) => {
                invalid.push(json!({"path": rel, "code": "NF-WSB-010", "message": format!("zip 读不到：{e}"), "fix": "检查文件权限/重新导出"}));
                continue;
            }
        };
        let (report, parsed) = verify_zip_report(&bytes, &rel, None);
        if !report.get("ok").and_then(Value::as_bool).unwrap_or(false) {
            let first = report.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
            invalid.push(json!({"path": rel, "code": sv(&first, "code"), "message": sv(&first, "message"), "fix": sv(&first, "fix")}));
            continue;
        }
        let Some(pz) = parsed else { continue; };
        let man = pz.manifest;
        let bid = sv(&man, "bundle_id").to_string();
        if stem != bid {
            invalid.push(json!({"path": rel, "code": "NF-WSB-025", "message": format!("文件名 bundle_id={stem} 与 manifest.bundle_id={bid} 不符"), "fix": "重新 export/import 生成合规包；不要改文件名或 manifest"}));
            continue;
        }
        if !seen_ids.insert(bid.clone()) {
            invalid.push(json!({"path": rel, "code": "NF-WSB-017", "message": format!("bundle_id 重复：{bid}"), "fix": "移走重复包"}));
            continue;
        }
        let receipt_p = dir.join("imports").join(format!("{bid}.json"));
        let mut imported = false;
        let mut import_status = Value::Null;
        if receipt_p.is_file() {
            match fs::read(&receipt_p).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()) {
                Some(rec) => {
                    if sv(&rec, "manifest_digest") == sv(&man, "manifest_digest") {
                        imported = true;
                        if sv(&rec, "status") == "ready" || sv(&rec, "status") == "incomplete" {
                            import_status = json!(sv(&rec, "status"));
                        }
                    } else {
                        invalid.push(json!({"path": display_path(&root, &receipt_p), "code": "NF-WSB-026", "message": "导入回执 manifest_digest 与包不符（回执被改/串包）", "fix": "不要手改 workspace-bundles/imports/**；移走损坏回执后重新 import"}));
                    }
                }
                None => invalid.push(json!({"path": display_path(&root, &receipt_p), "code": "NF-WSB-026", "message": "导入回执不是合法 JSON/损坏", "fix": "不要手改 workspace-bundles/imports/**；移走损坏回执后重新 import"})),
            }
        }
        let missing_count = man.get("missing").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
        let complete = missing_count == 0;
        let project = man.get("project").cloned().unwrap_or(Value::Null);
        let order_id = man.pointer("/order/id").and_then(Value::as_str).unwrap_or("").to_string();
        let file_count = man.get("files").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0) as i64;
        bundles.push(json!({
            "bundle_id": bid,
            "project_id": sv(&project, "id"),
            "project_name": sv(&project, "name"),
            "order_id": order_id,
            "manifest_digest": sv(&man, "manifest_digest"),
            "zip_path": rel,
            "zip_sha256": sha256_hex(&bytes),
            "zip_bytes": bytes.len() as u64,
            "file_count": file_count,
            "complete": complete,
            "ready_for_continue": complete,
            "imported": imported,
            "import_status": import_status,
        }));
    }
    // invalid receipt files not tied to a zip
    let imports_dir = dir.join("imports");
    if let Ok(rd) = fs::read_dir(&imports_dir) {
        let mut rps: Vec<PathBuf> = rd.flatten().map(|e| e.path()).filter(|p| p.extension().and_then(|x| x.to_str()) == Some("json")).collect();
        rps.sort();
        for rp in rps {
            let stem = rp.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
            if seen_ids.contains(&stem) {
                continue;
            }
            match fs::read(&rp).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()) {
                Some(rec) => {
                    let bid = sv(&rec, "bundle_id").to_string();
                    if valid_bundle_id(&bid) && bid == stem && sv(&rec, "manifest_digest").len() == 64 {
                        // receipt without stored zip: surface as invalid (not silent)
                    }
                    invalid.push(json!({"path": display_path(&root, &rp), "code": "NF-WSB-025", "message": format!("导入回执 {stem} 没有对应的已存 zip（包缺失或被移走）"), "fix": "重新 export/import 完整包"}));
                }
                None => invalid.push(json!({"path": display_path(&root, &rp), "code": "NF-WSB-026", "message": "导入回执不是合法 JSON/损坏", "fix": "移走损坏回执后重新 import"})),
            }
        }
    }
    let mut out = json!({
        "schema": "nf-workspace-bundle-list/1",
        "root": root.to_string_lossy().replace('\\', "/"),
        "bundles": bundles,
        "count": bundles.len() as i64,
        "invalid": invalid,
    });
    let d = dg(&out);
    out["list_digest"] = json!(d);
    self_check(LIST_SCHEMA_NAME, &out)?;
    Ok((0, out))
}
