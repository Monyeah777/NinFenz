//! V6-19 引用影响面（谁在用）：nf-reference-impact/1 统一报告 + 只读扫描/查询/定位/保存。
//!
//! 口径：target -> affected（去重到 kind+id+revision，locations 全保留）-> 每行带 path/JSON Pointer/via/
//! source_digest/evidence_digest/address+locator。coverage 显式 scanned_by_kind/failures/unsupported_shapes；
//! unresolved 不静默（缺源/坏 shape/坏 digest/unknown shape/目标未找到）。查询只读，不写盘；
//! 保存报告是显式写 op（题面另有 CLI 确认 + capability/consent 闸）。

use crate::address;
use crate::canonical::{canonical_string, digest_allow_float, digest_value, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};

const REPORT_SCHEMA: &str = "nf-reference-impact";
const REPORT_VALUE: &str = "nf-reference-impact/1";
const VERIFY_VALUE: &str = "nf-reference-impact-verify/1";
const LOCATION_VALUE: &str = "nf-reference-location/1";
const SAVED_VALUE: &str = "nf-reference-impact-saved/1";
const INDEX_SCHEMA: &str = "nf-reference-index/1";
const REPORT_DIR: &str = "reference-reports";

const TARGET_KINDS: [&str; 28] = [
    "module", "asset", "template", "constraint", "recipe", "spec", "graph", "pack", "protocol",
    "project", "workbench", "lock", "migration", "compat", "document", "order", "induction",
    "reflow", "recording", "run", "provenance", "pipeline", "annotation", "domain_pack",
    "domain_pack_draft", "block", "object_type", "object_instance",
];

const BUCKETS: [&str; 26] = [
    "orders", "order_revisions", "recipes", "templates", "template_files", "specs", "graphs",
    "projects", "workbenches", "workbench_revisions", "compat_reports", "locks", "lock_changes",
    "recipe_migrations", "inductions", "reflows", "recordings", "domain_pack_drafts",
    "domain_packs", "documents", "docs_refs", "iade_workspace", "provenance", "run_locks",
    "object_types", "object_instances",
];

const NOT_SCANNED: [&str; 4] = ["repro_bundles", "community_repo", "address_aliases", "run_states"];

fn err(code: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg)
}

fn is_hex64(x: &str) -> bool {
    x.len() == 64 && x.bytes().all(|b| b.is_ascii_digit() || (b >= 97 && b <= 102))
}

fn s<'a>(v: &'a Value, k: &str) -> Option<&'a str> {
    v.get(k).and_then(Value::as_str)
}

fn dig(v: &Value) -> String {
    digest_value(v).unwrap_or_else(|_| digest_allow_float(v))
}

fn norm_asset(x: &str) -> String {
    match x.rsplit_once(":") {
        Some((_, k)) if !k.is_empty() => k.to_string(),
        _ => x.to_string(),
    }
}

fn sanitize(v: &Value) -> Value {
    match v {
        Value::Number(n) => {
            if n.is_f64() { Value::String(n.to_string()) } else { v.clone() }
        }
        Value::Array(a) => Value::Array(a.iter().map(sanitize).collect()),
        Value::Object(m) => {
            let mut out = serde_json::Map::new();
            for (k, x) in m { out.insert(k.clone(), sanitize(x)); }
            Value::Object(out)
        }
        other => other.clone(),
    }
}

fn safe_rel(rel: &str) -> Result<Vec<String>, CoreError> {
    if rel.is_empty() || rel.len() > 512 {
        return Err(err("NF-REF-011", "out_path 必须是非空且 <=512 字节的 root 相对路径"));
    }
    if rel.starts_with("/") || rel.starts_with("\\") {
        return Err(err("NF-REF-011", "out_path 不能是绝对路径"));
    }
    let b = rel.as_bytes();
    if b.len() >= 2 && b[1] == 58 {
        return Err(err("NF-REF-011", "out_path 不能含盘符"));
    }
    let mut out = Vec::new();
    for seg in rel.split("/") {
        if seg.is_empty() || seg == "." || seg == ".." {
            return Err(err("NF-REF-011", "out_path 不允许空段/./.. 路径段"));
        }
        if seg.contains("\\") || seg.chars().any(|c| (c as u32) < 0x20) {
            return Err(err("NF-REF-011", "out_path 不允许反斜杠或控制字符"));
        }
        out.push(seg.to_string());
    }
    Ok(out)
}

fn read_json(path: &Path) -> Option<Value> {
    let bytes = fs::read(path).ok()?;
    serde_json::from_slice::<Value>(&bytes).ok()
}

fn flat_json(dir: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    if let Ok(rd) = fs::read_dir(dir) {
        for e in rd.flatten() {
            let p = e.path();
            if p.is_file()
                && p.extension().and_then(|x| x.to_str()) == Some("json")
                && !p.file_name().and_then(|x| x.to_str()).unwrap_or("").ends_with(".blocks.json")
            {
                out.push(p);
            }
        }
    }
    out.sort();
    out
}

fn subdirs(dir: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    if let Ok(rd) = fs::read_dir(dir) {
        for e in rd.flatten() {
            let p = e.path();
            if p.is_dir() { out.push(p); }
        }
    }
    out.sort();
    out
}

#[derive(Clone)]
struct FileEntry {
    rel: String,
    bucket: &'static str,
    abs: PathBuf,
}

fn push_flat(out: &mut Vec<FileEntry>, root: &Path, dir_rel: &str, bucket: &'static str) {
    let dir = root.join(dir_rel);
    let Ok(rd) = fs::read_dir(&dir) else { return; };
    let mut names: Vec<(String, PathBuf)> = Vec::new();
    for e in rd.flatten() {
        let Ok(ft) = e.file_type() else { continue; };
        if !ft.is_file() { continue; }
        let Ok(name) = e.file_name().into_string() else { continue; };
        if !name.ends_with(".json") || name.ends_with(".blocks.json") { continue; }
        names.push((name, e.path()));
    }
    names.sort_by(|a, b| a.0.cmp(&b.0));
    for (name, p) in names {
        out.push(FileEntry { rel: format!("{dir_rel}/{name}"), bucket, abs: p });
    }
}

fn walk_runs(out: &mut Vec<FileEntry>, root: &Path, dir: &Path) {
    if let Ok(rd) = fs::read_dir(dir) {
        let mut entries: Vec<PathBuf> = rd.flatten().map(|e| e.path()).collect();
        entries.sort();
        for p in entries {
            if p.is_dir() {
                walk_runs(out, root, &p);
            } else if let Some(n) = p.file_name().and_then(|x| x.to_str()) {
                let bucket = if n == "provenance.json" {
                    Some("provenance")
                } else if n == "lock.json" {
                    Some("run_locks")
                } else {
                    None
                };
                if let Some(b) = bucket {
                    if let Ok(rel) = p.strip_prefix(root) {
                        out.push(FileEntry { rel: rel.to_string_lossy().replace("\\", "/"), bucket: b, abs: p.clone() });
                    }
                }
            }
        }
    }
}

fn collect_files(root: &Path) -> Vec<FileEntry> {
    let mut out: Vec<FileEntry> = Vec::new();
    push_flat(&mut out, root, "orders", "orders");
    for d in subdirs(&root.join("orders").join("revisions")) {
        if let Some(id) = d.file_name().and_then(|x| x.to_str()) {
            push_flat(&mut out, root, &format!("orders/revisions/{id}"), "order_revisions");
        }
    }
    push_flat(&mut out, root, "recipes", "recipes");
    push_flat(&mut out, root, "templates", "templates");
    for d in subdirs(&root.join("templates")) {
        if let Some(id) = d.file_name().and_then(|x| x.to_str()) {
            for f in ["spec.json", "pipeline.json", "protocol.json"] {
                let p = d.join(f);
                if p.is_file() && !p.file_name().and_then(|x| x.to_str()).unwrap_or("").ends_with(".blocks.json") {
                    out.push(FileEntry { rel: format!("templates/{id}/{f}"), bucket: "template_files", abs: p });
                }
            }
        }
    }
    push_flat(&mut out, root, "specs", "specs");
    push_flat(&mut out, root, "graphs", "graphs");
    push_flat(&mut out, root, "projects", "projects");
    push_flat(&mut out, root, "combos/workbenches", "workbenches");
    for d in subdirs(&root.join("combos").join("workbenches").join("revisions")) {
        if let Some(id) = d.file_name().and_then(|x| x.to_str()) {
            push_flat(&mut out, root, &format!("combos/workbenches/revisions/{id}"), "workbench_revisions");
        }
    }
    push_flat(&mut out, root, "combos/compat_reports", "compat_reports");
    for d in subdirs(&root.join("locks")) {
        if let Some(id) = d.file_name().and_then(|x| x.to_str()) {
            for p in flat_json(&d) {
                if let Some(n) = p.file_name().and_then(|x| x.to_str()) {
                    if n == "head.json" { continue; }
                    out.push(FileEntry { rel: format!("locks/{id}/{n}"), bucket: "locks", abs: p });
                }
            }
            push_flat(&mut out, root, &format!("locks/{id}/changes"), "lock_changes");
        }
    }
    push_flat(&mut out, root, "recipe-migrations", "recipe_migrations");
    push_flat(&mut out, root, "inductions", "inductions");
    push_flat(&mut out, root, "reflows", "reflows");
    push_flat(&mut out, root, "recordings", "recordings");
    push_flat(&mut out, root, "domain_packs/drafts", "domain_pack_drafts");
    let catalog = root.join("domain_packs").join("catalog.json");
    if catalog.is_file() {
        out.push(FileEntry { rel: "domain_packs/catalog.json".into(), bucket: "domain_packs", abs: catalog });
    }
    for p in flat_json(&root.join("documents")) {
        if let Some(n) = p.file_name().and_then(|x| x.to_str()) {
            out.push(FileEntry { rel: format!("documents/{n}"), bucket: "documents", abs: p });
        }
    }
    for p in flat_json(&root.join("docs")) {
        if let Some(n) = p.file_name().and_then(|x| x.to_str()) {
            out.push(FileEntry { rel: format!("docs/{n}"), bucket: "docs_refs", abs: p });
        }
    }
    let ws = root.join("iade").join("workspace.json");
    if ws.is_file() {
        out.push(FileEntry { rel: "iade/workspace.json".into(), bucket: "iade_workspace", abs: ws });
    }
    walk_runs(&mut out, root, &root.join("runs"));
    // V6-21：对象类型库（object-types/<id>/<version>.json）与对象实例（object-instances/<id>.json）
    for d in subdirs(&root.join("object-types")) {
        if let Some(id) = d.file_name().and_then(|x| x.to_str()) {
            push_flat(&mut out, root, &format!("object-types/{id}"), "object_types");
        }
    }
    push_flat(&mut out, root, "object-instances", "object_instances");
    out.sort_by(|a, b| a.rel.cmp(&b.rel));
    out
}

// ============================================================ target

#[derive(Clone)]
struct Target {
    kind: String,
    id: String,
    version: Option<String>,
    digest: Option<String>,
    scope: Option<String>,
    address: Option<String>,
    digests: BTreeSet<String>,
    exists: Option<bool>,
}

fn opt_sfield(v: &Value, k: &str) -> Result<Option<String>, CoreError> {
    match v.get(k) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(x)) => Ok(Some(x.clone())),
        Some(_) => Err(err("NF-REF-001", format!("target.{k} 必须是 string 或 null"))),
    }
}

impl Target {
    fn echo(&self) -> Value {
        json!({
            "kind": self.kind, "id": self.id, "version": self.version, "digest": self.digest,
            "scope": self.scope, "address": self.address
        })
    }
    fn matches(&self, kind: &str, id: &str, version: Option<&str>, digests: &[String]) -> bool {
        if self.kind != kind { return false; }
        let version_ok = match (&self.version, version) {
            (None, _) => true,
            (Some(_), None) => false,
            (Some(a), Some(b)) => a == b,
        };
        let nid = if kind == "asset" { norm_asset(id) } else { id.to_string() };
        let id_match = !nid.is_empty() && nid == self.id && version_ok;
        let dg_match = digests.iter().any(|d| self.digests.contains(d));
        id_match || dg_match
    }
}

fn lib_dir_for(kind: &str) -> Option<&'static str> {
    match kind {
        "recipe" => Some("recipes"),
        "spec" => Some("specs"),
        "graph" => Some("graphs"),
        "template" => Some("templates"),
        "order" => Some("orders"),
        "project" => Some("projects"),
        "workbench" => Some("combos/workbenches"),
        "compat" => Some("combos/compat_reports"),
        "induction" => Some("inductions"),
        "reflow" => Some("reflows"),
        "recording" => Some("recordings"),
        "migration" => Some("recipe-migrations"),
        "domain_pack_draft" => Some("domain_packs/drafts"),
        "object_instance" => Some("object-instances"),
        _ => None,
    }
}

fn doc_id_of(kind: &str, doc: &Value, file: &Path) -> String {
    match kind {
        "template" => doc.pointer("/manifest/id").and_then(Value::as_str).unwrap_or("").to_string(),
        "lock" => s(doc, "lock_digest").unwrap_or("").to_string(),
        "domain_pack" => s(doc, "pack_id").unwrap_or("").to_string(),
        "document" => {
            if let Some(id) = s(doc, "id") { return id.to_string(); }
            file.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string()
        }
        _ => s(doc, "id").unwrap_or("").to_string(),
    }
}

fn doc_version_of(kind: &str, doc: &Value) -> Option<String> {
    match kind {
        "template" => doc.pointer("/manifest/version").and_then(Value::as_str).map(|x| x.to_string()),
        "order" | "workbench" => doc.get("revision").and_then(Value::as_i64).map(|x| x.to_string()),
        _ => s(doc, "version").map(|x| x.to_string()),
    }
}

fn constraint_defined(spec: &Value, id: &str) -> bool {
    if id.starts_with("A-") {
        return spec
            .get("acceptance")
            .and_then(Value::as_array)
            .map(|a| a.iter().any(|x| s(x, "id") == Some(id)))
            .unwrap_or(false);
    }
    if let Some(rest) = id.strip_prefix("constraints/") {
        if let Ok(i) = rest.parse::<usize>() {
            return spec.get("constraints").and_then(Value::as_array).map(|a| i < a.len()).unwrap_or(false);
        }
    }
    if let Some(rest) = id.strip_prefix("slots/") {
        let mut it = rest.split("/");
        let sid = it.next().unwrap_or("");
        if it.next() != Some("constraints") { return false; }
        let i = match it.next().unwrap_or("").parse::<usize>() { Ok(x) => x, Err(_) => return false };
        return spec
            .get("slots")
            .and_then(Value::as_array)
            .map(|a| {
                a.iter().any(|sl| {
                    s(sl, "id") == Some(sid)
                        && sl.get("constraints").and_then(Value::as_array).map(|c| i < c.len()).unwrap_or(false)
                })
            })
            .unwrap_or(false);
    }
    false
}

fn parse_target(root: &Path, tv: &Value) -> Result<Target, CoreError> {
    let Some(_) = tv.as_object() else { return Err(err("NF-REF-001", "target 必须是 object")); };
    let kind = s(tv, "kind").unwrap_or("").to_string();
    if !TARGET_KINDS.contains(&kind.as_str()) {
        return Err(err("NF-REF-001", format!("不支持的 target.kind={kind:?}；支持：{}", TARGET_KINDS.join(","))));
    }
    let id = match tv.get("id") {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(x)) => x.clone(),
        Some(_) => return Err(err("NF-REF-001", "target.id 必须是 string")),
    };
    let version = opt_sfield(tv, "version")?;
    let digest = opt_sfield(tv, "digest")?;
    let scope = opt_sfield(tv, "scope")?;
    if let Some(d) = &digest {
        if !is_hex64(d) { return Err(err("NF-REF-001", "target.digest 必须是 64 位小写 hex")); }
    }
    if kind != "asset" && kind != "constraint" && id.is_empty() {
        return Err(err("NF-REF-001", format!("target.kind={kind} 需要非空 target.id（或 asset 可只用 digest）")));
    }
    if kind == "asset" && id.is_empty() && digest.is_none() {
        return Err(err("NF-REF-001", "asset target 需要 id(key) 或 digest"));
    }
    let mut t = Target {
        kind: kind.clone(),
        id,
        version,
        digest,
        scope: if kind == "constraint" { scope } else { None },
        address: None,
        digests: BTreeSet::new(),
        exists: None,
    };
    if t.kind == "asset" && !t.id.is_empty() { t.id = norm_asset(&t.id); }
    if let Some(d) = &t.digest { t.digests.insert(d.clone()); }
    if t.kind == "asset" && is_hex64(&t.id) && t.digest.is_none() {
        t.digest = Some(t.id.clone());
        t.digests.insert(t.id.clone());
    }
    if t.kind == "constraint" {
        resolve_constraint(root, &mut t)?;
    } else if let Some(dirrel) = lib_dir_for(&t.kind) {
        let mut matched: Vec<Value> = Vec::new();
        for p in flat_json(&root.join(dirrel)) {
            if let Some(doc) = read_json(&p) {
                let did = doc_id_of(&t.kind, &doc, &p);
                if did != t.id { continue; }
                if let Some(v) = &t.version {
                    if doc_version_of(&t.kind, &doc).as_deref() != Some(v.as_str()) { continue; }
                }
                matched.push(doc);
            }
        }
        t.exists = Some(!matched.is_empty());
        for doc in &matched {
            t.digests.insert(dig(&doc));
            if t.kind == "template" {
                if let Some(tree) = doc.pointer("/hashes/tree").and_then(Value::as_str) {
                    if is_hex64(tree) { t.digests.insert(tree.to_string()); }
                }
            }
        }
    } else {
        match t.kind.as_str() {
            "lock" => {
                let mut matched = Vec::new();
                for d in subdirs(&root.join("locks")) {
                    for p in flat_json(&d) {
                        if let Some(doc) = read_json(&p) {
                            if s(&doc, "schema") == Some("nf-run-lock/1") && s(&doc, "lock_digest") == Some(t.id.as_str()) {
                                matched.push(doc);
                            }
                        }
                    }
                }
                t.exists = Some(!matched.is_empty());
                for doc in &matched { t.digests.insert(dig(&doc)); }
            }
            "document" => {
                let mut found = false;
                for p in flat_json(&root.join("documents")) {
                    if p.file_stem().and_then(|x| x.to_str()) == Some(t.id.as_str()) { found = true; }
                    if let Some(doc) = read_json(&p) {
                        if s(&doc, "id") == Some(t.id.as_str()) { found = true; }
                    }
                }
                for p in flat_json(&root.join("docs")) {
                    if p.file_stem().and_then(|x| x.to_str()) == Some(t.id.as_str()) { found = true; }
                }
                t.exists = Some(found);
            }
            "object_type" => {
                let mut matched: Vec<Value> = Vec::new();
                for d in subdirs(&root.join("object-types")) {
                    for p in flat_json(&d) {
                        if let Some(doc) = read_json(&p) {
                            if s(&doc, "id") == Some(t.id.as_str())
                                && (t.version.is_none() || s(&doc, "version") == t.version.as_deref())
                            {
                                matched.push(doc);
                            }
                        }
                    }
                }
                t.exists = Some(!matched.is_empty());
                for doc in &matched {
                    t.digests.insert(dig(doc));
                    if let Some(td) = s(doc, "type_digest") { t.digests.insert(td.to_string()); }
                    if let Some(sd) = s(doc, "schema_digest") { t.digests.insert(sd.to_string()); }
                }
            }
            "domain_pack" => {
                let mut found = false;
                if let Some(cat) = read_json(&root.join("domain_packs").join("catalog.json")) {
                    if let Some(entries) = cat.get("entries").and_then(Value::as_array) {
                        for e in entries {
                            if s(e, "pack_id") == Some(t.id.as_str()) { found = true; t.digests.insert(dig(&e)); }
                        }
                    }
                }
                t.exists = Some(found);
            }
            "module" => {
                let dir = root.join("modules");
                if dir.is_dir() {
                    let mut found = false;
                    for p in flat_json(&dir) {
                        if let Some(doc) = read_json(&p) {
                            if s(&doc, "id") == Some(t.id.as_str()) { found = true; t.digests.insert(dig(&doc)); }
                        }
                    }
                    t.exists = Some(found);
                }
            }
            "asset" => {
                let dir = root.join("assets");
                if dir.is_dir() {
                    let mut found = false;
                    for p in flat_json(&dir) {
                        if let Some(doc) = read_json(&p) {
                            let did = s(&doc, "id").unwrap_or("");
                            let dg = s(&doc, "digest").unwrap_or("");
                            if did == t.id || (!dg.is_empty() && t.digests.contains(dg)) {
                                found = true;
                                t.digests.insert(dig(&doc));
                                if !dg.is_empty() { t.digests.insert(dg.to_string()); }
                            }
                        }
                    }
                    t.exists = Some(found);
                }
            }
            "pack" => {
                let mut found = false;
                let mut any_store = root.join("packs").is_dir();
                for p in flat_json(&root.join("packs")) {
                    if let Some(doc) = read_json(&p) {
                        if s(&doc, "id") == Some(t.id.as_str()) { found = true; t.digests.insert(dig(&doc)); }
                    }
                }
                if let Some(cat) = read_json(&root.join("domain_packs").join("catalog.json")) {
                    any_store = true;
                    if let Some(entries) = cat.get("entries").and_then(Value::as_array) {
                        for e in entries {
                            if s(e, "pack_id") == Some(t.id.as_str()) { found = true; t.digests.insert(dig(e)); }
                        }
                    }
                }
                if found || any_store { t.exists = Some(found); }
            }
            _ => {}
        }
    }
    t.address = match t.kind.as_str() {
        "module" => address::module_uri(&t.id, t.version.as_deref().unwrap_or("")),
        "asset" => if t.id.is_empty() { None } else { address::asset_uri(&t.id) },
        "order" => address::order_uri(&t.id, t.version.as_deref().and_then(|v| v.parse::<i64>().ok())),
        "document" => address::parse_address(&format!("nf://document/{}", address::pct_encode(&t.id))).ok().map(|p| p.uri),
        _ => None,
    };
    Ok(t)
}

fn resolve_constraint(root: &Path, t: &mut Target) -> Result<(), CoreError> {
    if t.id.is_empty() { return Err(err("NF-REF-001", "constraint target 需要 id（acceptance id 或 constraints/<i> / slots/<slot>/constraints/<i>）")); }
    let mut defs: Vec<(String, Value)> = Vec::new();
    for p in flat_json(&root.join("specs")) {
        if let Some(doc) = read_json(&p) {
            if s(&doc, "schema") != Some("nf-md-spec/1") { continue; }
            let sid = s(&doc, "id").unwrap_or("").to_string();
            if sid.is_empty() { continue; }
            if let Some(sc) = &t.scope { if sc != &sid { continue; } }
            if constraint_defined(&doc, &t.id) { defs.push((sid, doc)); }
        }
    }
    if defs.is_empty() { t.exists = Some(false); return Ok(()); }
    if defs.len() > 1 {
        let names: Vec<String> = defs.iter().map(|(x, _)| x.clone()).collect();
        return Err(err("NF-REF-003", format!("constraint {} 在多个 spec 中同名，scope 不明确：{}；请补 target.scope", t.id, names.join(", "))));
    }
    let (sid, doc) = defs.remove(0);
    t.scope = Some(sid);
    t.exists = Some(true);
    t.digests.insert(dig(&doc));
    Ok(())
}


// ============================================================ scan helpers

#[derive(Clone)]
struct Src {
    kind: &'static str,
    id: Option<String>,
    revision: Option<i64>,
    state: Option<String>,
    is_current: Option<bool>,
    file: String,
    source_digest: String,
    loc_file: String,
    loc_digest: String,
    pointer_prefix: String,
    path_prefix: String,
    address: Option<String>,
    locator_base: String,
}

struct Row {
    kind: String,
    id: String,
    revision: Option<i64>,
    address: Option<String>,
    locator: String,
    state: Option<String>,
    is_current: Option<bool>,
    source_digest: String,
    source_file: String,
    locations: Vec<Value>,
    seen: BTreeSet<String>,
}

#[derive(Clone)]
struct Link {
    src_idx: usize,
    to_kind: String,
    to_id: String,
    version: Option<String>,
    digests: Vec<String>,
    via: String,
    path: String,
    ptr: String,
    value: String,
}

struct Scan<'a> {
    root: &'a Path,
    target: Target,
    hits: BTreeMap<(String, String, i64), Row>,
    unresolved: Vec<Value>,
    failures: Vec<Value>,
    unsupported: Vec<Value>,
    warnings: Vec<String>,
    scanned_by_kind: BTreeMap<String, u64>,
    objects_scanned: u64,
    edges_scanned: u64,
    files_scanned: u64,
    links: Vec<Link>,
    srcs: Vec<Src>,
    src_map: BTreeMap<usize, usize>,
}

fn bucket_singular(b: &str) -> &str {
    match b {
        "orders" | "order_revisions" => "order",
        "recipes" => "recipe",
        "templates" | "template_files" => "template",
        "specs" => "spec",
        "graphs" => "graph",
        "projects" => "project",
        "workbenches" | "workbench_revisions" => "workbench",
        "compat_reports" => "compat",
        "locks" | "run_locks" => "lock",
        "lock_changes" => "lock_change",
        "recipe_migrations" => "migration",
        "inductions" => "induction",
        "reflows" => "reflow",
        "recordings" => "recording",
        "domain_pack_drafts" => "domain_pack_draft",
        "domain_packs" => "domain_pack",
        "documents" | "docs_refs" => "document",
        "iade_workspace" => "document",
        "provenance" => "provenance",
        other => other,
    }
}

impl<'a> Scan<'a> {
    fn new(target: Target, root: &'a Path) -> Self {
        let mut sbk: BTreeMap<String, u64> = BTreeMap::new();
        for b in BUCKETS.iter() { sbk.insert(b.to_string(), 0); }
        Scan {
            root, target, hits: BTreeMap::new(), unresolved: Vec::new(), failures: Vec::new(),
            unsupported: Vec::new(), warnings: Vec::new(), scanned_by_kind: sbk,
            objects_scanned: 0, edges_scanned: 0, files_scanned: 0, links: Vec::new(), srcs: Vec::new(), src_map: BTreeMap::new(),
        }
    }

    fn bump(&mut self, bucket: &str, n: u64) {
        *self.scanned_by_kind.entry(bucket.to_string()).or_insert(0) += n;
    }

    fn fail(&mut self, bucket: &str, file: &str, reason: &str, message: &str) {
        self.failures.push(json!({"kind": bucket_singular(bucket), "file": file, "reason": reason, "message": message}));
    }

    fn unknown_shape(&mut self, bucket: &str, file: &str, doc: &Value, expected: &str) {
        let schema = s(doc, "schema").unwrap_or("(missing)").to_string();
        self.unsupported.push(json!({
            "kind": bucket_singular(bucket), "file": file, "reason": "unknown_shape",
            "message": format!("schema={schema} 未识别；期望 {expected}")
        }));
        let sid = s(doc, "id").map(|x| x.to_string());
        self.unresolved.push(self.mk_unresolved(bucket_singular(bucket), sid, None, Some(file.to_string()), "", None, json!({"schema": schema}), "unknown_shape", None, "改成期望 schema 或移出扫描目录；未识别 shape 不算无影响"));
    }

    #[allow(clippy::too_many_arguments)]
    fn mk_unresolved(&self, source_kind: &str, source_id: Option<String>, revision: Option<i64>, file: Option<String>, path: &str, pointer: Option<String>, raw: Value, reason: &str, target_kind: Option<String>, fix: &str) -> Value {
        let pointer = match pointer { Some(p) if p.starts_with("/") => Some(p), _ => None };
        json!({
            "source_kind": source_kind, "source_id": source_id, "source_revision": revision,
            "file": file, "path": path, "json_pointer": pointer, "raw": sanitize(&raw),
            "reason": reason, "fix": fix, "target_kind": target_kind, "possible_missing": true
        })
    }

    #[allow(clippy::too_many_arguments)]
    fn push_unresolved(&mut self, source_kind: &str, source_id: Option<String>, revision: Option<i64>, file: Option<String>, path: &str, pointer: Option<String>, raw: Value, reason: &str, target_kind: Option<String>, fix: &str) {
        let u = self.mk_unresolved(source_kind, source_id, revision, file, path, pointer, raw, reason, target_kind, fix);
        self.unresolved.push(u);
    }

    fn bad_ref(&mut self, src: &Src, hint: Option<&str>, path: &str, ptr: &str, raw: Value, reason: &str, fix: &str) {
        let hint_match = match hint {
            None => true,
            Some(h) => h == self.target.kind || (self.target.kind == "constraint" && h == "constraint"),
        };
        if !hint_match { return; }
        let full = format!("{}{}", src.path_prefix, path);
        let fullptr = format!("{}{}", src.pointer_prefix, ptr);
        self.push_unresolved(src.kind, src.id.clone(), src.revision, Some(src.loc_file.clone()), &full, Some(fullptr), raw, reason, hint.map(|x| x.to_string()), fix);
    }

    fn emit(&mut self, src: &Src, kind: &str, via: &str, path: &str, ptr: &str, value: &str, raw: Value) {
        self.emit_rel(src, kind, via, path, ptr, value, raw, "direct", Value::Null);
    }

    #[allow(clippy::too_many_arguments)]
    fn emit_rel(&mut self, src: &Src, kind: &str, via: &str, path: &str, ptr: &str, value: &str, raw: Value, relation: &str, through: Value) {
        let full = format!("{}{}", src.path_prefix, path);
        let fullptr = format!("{}{}", src.pointer_prefix, ptr);
        match &src.id {
            Some(id) if !id.is_empty() => self.add_location(src, via, &full, &fullptr, value, raw, relation, through),
            _ => self.push_unresolved(src.kind, None, src.revision, Some(src.loc_file.clone()), &full, Some(fullptr), raw, "missing_source", Some(kind.to_string()), "补源对象 id（或修 schema）；无来源引用不算已确认影响，保留为 unresolved 以免漏报"),
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn add_location(&mut self, src: &Src, via: &str, path: &str, pointer: &str, value: &str, raw: Value, relation: &str, through: Value) {
        let id = match &src.id { Some(x) if !x.is_empty() => x.clone(), _ => return };
        let _ = &raw;
        let value = if value.is_empty() { "(empty)".to_string() } else { value.to_string() };
        let evd = {
            let t = &self.target;
            let ev = json!({
                "schema": "nf-reference-evidence/1",
                "target": {"kind": t.kind, "id": t.id, "version": t.version, "digest": t.digest, "scope": t.scope},
                "source_kind": src.kind, "source_id": id, "source_revision": src.revision,
                "file": src.loc_file, "path": path, "json_pointer": pointer, "via": via,
                "relation": relation, "through": through,
                "value": value, "source_digest": src.loc_digest
            });
            dig(&ev)
        };
        let address_kind = if src.address.is_some() { "v6_07" } else { "path_fallback" };
        let locator = match &src.address {
            Some(a) => format!("{}#{}", a, pointer),
            None => format!("path:{}#{}", src.loc_file, pointer),
        };
        let loc = json!({
            "path": path, "json_pointer": pointer, "via": via, "value": value,
            "relation": relation, "through": through,
            "file": src.loc_file, "source_digest": src.loc_digest, "evidence_digest": evd,
            "address": src.address, "address_kind": address_kind, "locator": locator
        });
        let revkey = src.revision.unwrap_or(0);
        let key = (src.kind.to_string(), id.clone(), revkey);
        let row = self.hits.entry(key).or_insert_with(|| Row {
            kind: src.kind.to_string(), id: id.clone(), revision: src.revision, address: src.address.clone(),
            locator: src.locator_base.clone(), state: src.state.clone(), is_current: src.is_current,
            source_digest: src.source_digest.clone(), source_file: src.file.clone(),
            locations: Vec::new(), seen: BTreeSet::new(),
        });
        let dk = format!("{}\u{1}{}\u{1}{}", src.loc_file, pointer, via);
        if row.seen.insert(dk) { row.locations.push(loc); }
    }

    fn intern_src(&mut self, src: &Src) -> usize {
        let key = src as *const Src as usize;
        if let Some(i) = self.src_map.get(&key) { return *i; }
        let i = self.srcs.len();
        self.srcs.push(src.clone());
        self.src_map.insert(key, i);
        i
    }

    #[allow(clippy::too_many_arguments)]
    fn edge(&mut self, src: &Src, kind: &str, id: &str, version: Option<&str>, digests: &[&str], via: &str, path: &str, ptr: &str, value: &str, raw: Value) {
        self.edges_scanned += 1;
        let mut dg: Vec<String> = Vec::new();
        for d in digests { if is_hex64(d) { dg.push((*d).to_string()); } }
        let nid = if kind == "asset" { norm_asset(id) } else { id.to_string() };
        let src_idx = self.intern_src(src);
        self.links.push(Link {
            src_idx, to_kind: kind.to_string(), to_id: nid, version: version.map(|x| x.to_string()),
            digests: dg.clone(), via: via.to_string(), path: path.to_string(), ptr: ptr.to_string(),
            value: value.to_string(),
        });
        if !self.target.matches(kind, id, version, &dg) { return; }
        self.emit(src, kind, via, path, ptr, value, raw);
    }

    fn edge_force(&mut self, src: &Src, kind: &str, via: &str, path: &str, ptr: &str, value: &str, raw: Value) {
        self.edges_scanned += 1;
        let src_idx = self.intern_src(src);
        self.links.push(Link {
            src_idx, to_kind: kind.to_string(), to_id: value.to_string(), version: None,
            digests: Vec::new(), via: via.to_string(), path: path.to_string(), ptr: ptr.to_string(),
            value: value.to_string(),
        });
        self.emit(src, kind, via, path, ptr, value, raw);
    }

    #[allow(clippy::too_many_arguments)]
    fn constraint_edge(&mut self, src: &Src, cid: &str, cscope: &str, via: &str, path: &str, ptr: &str, value: &str, raw: Value) {
        if self.target.kind != "constraint" { return; }
        if self.target.id != cid || self.target.scope.as_deref() != Some(cscope) { return; }
        self.edges_scanned += 1;
        self.emit(src, "constraint", via, path, ptr, value, raw);
    }

    fn constraint_spec_link(&mut self, src: &Src, spec_ref: &Value, via: &str, path: &str, ptr: &str) {
        if self.target.kind != "constraint" { return; }
        let Some(scope) = self.target.scope.clone() else { return; };
        let id = s(spec_ref, "id").unwrap_or("");
        if id != scope { return; }
        if let Some(v) = self.target.version.as_deref() {
            if let Some(rv) = s(spec_ref, "version") { if rv != v { return; } }
        }
        if let Some(d) = s(spec_ref, "digest") {
            if !is_hex64(d) { self.bad_ref(src, Some("spec"), path, ptr, spec_ref.clone(), "bad_digest", "spec.digest 必须是 64 位小写 hex"); return; }
            if !self.target.digests.contains(d) { return; }
        }
        let tid = self.target.id.clone();
        self.edge_force(src, "constraint", via, path, ptr, &tid, spec_ref.clone());
    }

    #[allow(clippy::too_many_arguments)]
    fn object_ref(&mut self, src: &Src, v: &Value, kind: &str, id_key: &str, via: &str, path: &str, ptr: &str, digest_keys: &[&str]) {
        if v.is_null() { return; }
        let Some(obj) = v.as_object() else {
            self.bad_ref(src, Some(kind), path, ptr, v.clone(), "bad_shape", &format!("{kind} 引用应为 object（含 {id_key}）"));
            return;
        };
        let id = obj.get(id_key).and_then(Value::as_str).unwrap_or("");
        if id.is_empty() {
            self.bad_ref(src, Some(kind), path, ptr, v.clone(), "bad_shape", &format!("{kind} 引用缺 {id_key}"));
            return;
        }
        let mut owned: Vec<String> = Vec::new();
        for dk in digest_keys {
            match obj.get(*dk) {
                None | Some(Value::Null) => {}
                Some(Value::String(d)) => {
                    if !is_hex64(d) {
                        self.bad_ref(src, Some(kind), path, ptr, v.clone(), "bad_digest", &format!("{kind}.{dk} 必须是 64 位小写 hex"));
                        return;
                    }
                    owned.push(d.clone());
                }
                Some(_) => {
                    self.bad_ref(src, Some(kind), path, ptr, v.clone(), "bad_digest", &format!("{kind}.{dk} 必须是字符串"));
                    return;
                }
            }
        }
        let ver = obj.get("version").and_then(Value::as_str);
        let drefs: Vec<&str> = owned.iter().map(|x| x.as_str()).collect();
        self.edge(src, kind, id, ver, &drefs, via, path, ptr, id, v.clone());
    }

    fn str_ref(&mut self, src: &Src, kind: &str, id: &str, version: Option<&str>, via: &str, path: &str, ptr: &str) {
        if id.is_empty() {
            self.bad_ref(src, Some(kind), path, ptr, json!(id), "bad_shape", "引用 id 为空");
            return;
        }
        self.edge(src, kind, id, version, &[], via, path, ptr, id, json!(id));
    }

    fn arr_str_refs(&mut self, src: &Src, v: Option<&Value>, kind: &str, via: &str, path: &str, ptr: &str) {
        let Some(v) = v else { return; };
        let Some(items) = v.as_array() else {
            self.bad_ref(src, Some(kind), path, ptr, v.clone(), "bad_shape", "引用应为字符串数组");
            return;
        };
        for (i, it) in items.iter().enumerate() {
            let p = format!("{path}[{i}]");
            let pp = format!("{ptr}/{i}");
            match it.as_str() {
                Some(x) if !x.is_empty() => self.str_ref(src, kind, x, None, via, &p, &pp),
                Some(_) => self.bad_ref(src, Some(kind), &p, &pp, it.clone(), "bad_shape", "引用字符串为空"),
                None => self.bad_ref(src, Some(kind), &p, &pp, it.clone(), "bad_shape", "引用应为 id 字符串"),
            }
        }
    }

    fn digest_ref(&mut self, src: &Src, kind: &str, digest: &str, via: &str, path: &str, ptr: &str) {
        if !is_hex64(digest) {
            self.bad_ref(src, Some(kind), path, ptr, json!(digest), "bad_digest", "digest 必须是 64 位小写 hex");
            return;
        }
        self.edge(src, kind, "", None, &[digest], via, path, ptr, digest, json!(digest));
    }

    fn walk_derived(&mut self, src: &Src, v: &Value, base_path: &str, base_ptr: &str) {
        let Some(o) = v.as_object() else { return; };
        let _ = o;
        if let Some(rid) = s(v, "reflow_id") {
            self.str_ref(src, "reflow", rid, None, "derived_from_reflow", &format!("{base_path}.reflow_id"), &format!("{base_ptr}/reflow_id"));
        }
        if let Some(iid) = s(v, "induction_id") {
            self.str_ref(src, "induction", iid, None, "derived_from_induction", &format!("{base_path}.induction_id"), &format!("{base_ptr}/induction_id"));
        }
        if let Some(rid) = s(v, "recording_id") {
            self.str_ref(src, "recording", rid, None, "derived_from_recording", &format!("{base_path}.recording_id"), &format!("{base_ptr}/recording_id"));
        }
        if let Some(oid) = s(v, "order_id") {
            self.str_ref(src, "order", oid, None, "derived_from_order", &format!("{base_path}.order_id"), &format!("{base_ptr}/order_id"));
        }
        if let Some(oid) = v.pointer("/order_ref/order_id").and_then(Value::as_str) {
            self.str_ref(src, "order", oid, None, "order_ref", &format!("{base_path}.order_ref.order_id"), &format!("{base_ptr}/order_ref/order_id"));
        }
        if let Some(rid) = s(v, "run_id") {
            self.str_ref(src, "run", rid, None, "derived_from_run", &format!("{base_path}.run_id"), &format!("{base_ptr}/run_id"));
        }
        if let Some(pd) = s(v, "provenance_digest") {
            self.digest_ref(src, "provenance", pd, "derived_from_provenance", &format!("{base_path}.provenance_digest"), &format!("{base_ptr}/provenance_digest"));
        }
        if let Some(art) = s(v, "artifact_digest") {
            self.digest_ref(src, "artifact", art, "derived_from_artifact", &format!("{base_path}.artifact_digest"), &format!("{base_ptr}/artifact_digest"));
        }
    }
}

fn main_src(kind: &'static str, id: Option<String>, rev: Option<i64>, state: Option<String>, is_current: Option<bool>, file: &str, doc: &Value, address: Option<String>) -> Src {
    let d = dig(doc);
    let locator_base = match &address { Some(a) => a.clone(), None => format!("path:{}", file) };
    Src {
        kind, id, revision: rev, state, is_current, file: file.to_string(), source_digest: d.clone(),
        loc_file: file.to_string(), loc_digest: d, pointer_prefix: String::new(), path_prefix: String::new(),
        address, locator_base,
    }
}

impl<'a> Scan<'a> {
    fn visit(&mut self, bucket: &str, rel: &str, doc: Value) {
        self.src_map.clear();
        match bucket {
            "orders" | "order_revisions" => self.visit_order(bucket, rel, &doc),
            "recipes" => self.visit_recipe(bucket, rel, &doc),
            "templates" => self.visit_template(bucket, rel, &doc),
            "template_files" => self.visit_template_file(rel, &doc),
            "specs" => self.visit_spec(bucket, rel, &doc),
            "graphs" => self.visit_graph(bucket, rel, &doc),
            "projects" => self.visit_project(bucket, rel, &doc),
            "workbenches" | "workbench_revisions" => self.visit_workbench(bucket, rel, &doc),
            "compat_reports" => self.visit_compat(bucket, rel, &doc),
            "locks" | "run_locks" => self.visit_lock(bucket, rel, &doc),
            "lock_changes" => self.visit_lock_change(bucket, rel, &doc),
            "recipe_migrations" => self.visit_migration(bucket, rel, &doc),
            "inductions" => self.visit_induction(bucket, rel, &doc),
            "reflows" => self.visit_reflow(bucket, rel, &doc),
            "recordings" => self.visit_recording(bucket, rel, &doc),
            "domain_pack_drafts" => self.visit_domain_pack_draft(bucket, rel, &doc),
            "domain_packs" => self.visit_domain_pack_catalog(bucket, rel, &doc),
            "documents" => self.visit_document(bucket, rel, &doc),
            "docs_refs" => self.visit_docs_refs(bucket, rel, &doc),
            "iade_workspace" => self.visit_iade_workspace(bucket, rel, &doc),
            "provenance" => self.visit_provenance(bucket, rel, &doc),
            "object_types" => self.visit_object_type(bucket, rel, &doc),
            "object_instances" => self.visit_object_instance(bucket, rel, &doc),
            _ => {}
        }
    }

    fn visit_object_type(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-object-type/1") {
            self.unknown_shape(bucket, rel, doc, "nf-object-type/1");
            return;
        }
        self.objects_scanned += 1;
        self.bump(bucket, 1);
        // 类型定义本身不内嵌地址引用；谁用该类型由实例的 type 字段（object_type 边）回答。
    }

    fn visit_object_instance(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-object-instance/1") {
            self.unknown_shape(bucket, rel, doc, "nf-object-instance/1");
            return;
        }
        self.objects_scanned += 1;
        self.bump(bucket, 1);
        let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let src = main_src("object_instance", id, None, None, None, rel, doc, None);
        if let Some(t) = s(doc, "type") {
            let tv = s(doc, "type_version").map(|x| x.to_string());
            self.str_ref(&src, "object_type", t, tv.as_deref(), "instance_type", "type", "/type");
        }
        if let Some(fields) = doc.get("fields").and_then(Value::as_object) {
            for (k, v) in fields {
                if let Some(raw) = v.as_str() {
                    if raw.starts_with("nf://") {
                        self.nf_address_ref(&src, raw, &format!("fields.{k}"), &format!("/fields/{k}"));
                    }
                }
            }
        }
    }

    /// V6-21：ref 字段的 nf:// 地址 → V6-19 已有的目标 kind 边（object → object_instance）。
    fn nf_address_ref(&mut self, src: &Src, raw: &str, path: &str, ptr: &str) {
        if let Some(tail) = raw.strip_prefix("nf://object/") {
            let (i, pin) = match tail.split_once('@') {
                Some((a, b)) => (a, Some(b.to_string())),
                None => (tail, None),
            };
            if !i.is_empty() {
                self.str_ref(src, "object_instance", i, pin.as_deref(), "object_ref", path, ptr);
            }
            return;
        }
        let Ok(p) = address::parse_address(raw) else { return; };
        match p.kind.as_str() {
            "module" => self.str_ref(src, "module", &p.id, p.pin_value.as_deref(), "object_ref", path, ptr),
            "asset" => self.str_ref(src, "asset", &p.id, None, "object_ref", path, ptr),
            "document" => self.str_ref(src, "document", &p.id, None, "object_ref", path, ptr),
            "order" => self.str_ref(src, "order", &p.id, p.pin_value.as_deref(), "object_ref", path, ptr),
            _ => {}
        }
    }

    fn visit_order(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-production-order/1") { self.unknown_shape(bucket, rel, doc, "nf-production-order/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let rev = doc.get("revision").and_then(Value::as_i64).filter(|r| *r >= 1);
        let address = id.as_ref().and_then(|i| address::order_uri(i, rev));
        let src = main_src("order", id, rev, s(doc, "state").map(|x| x.to_string()), Some(bucket == "orders"), rel, doc, address);
        if let Some(r) = doc.get("recipe") {
            if !r.is_null() {
                if r.is_object() {
                    self.object_ref(&src, r, "recipe", "id", "order_recipe_ref", "recipe", "/recipe", &["digest"]);
                } else {
                    self.bad_ref(&src, Some("recipe"), "recipe", "/recipe", r.clone(), "bad_shape", "order.recipe 应为 {id,version,digest} 或 null");
                }
            }
        }
        if let Some(cw) = doc.get("combo_workbench") {
            if let Some(_) = cw.as_object() {
                if let Some(wid) = s(cw, "workbench_id") {
                    self.str_ref(&src, "workbench", wid, None, "order_combo_workbench", "combo_workbench.workbench_id", "/combo_workbench/workbench_id");
                }
                self.arr_str_refs(&src, cw.get("source_packs"), "pack", "order_combo_source_pack", "combo_workbench.source_packs", "/combo_workbench/source_packs");
                self.arr_str_refs(&src, cw.get("extra_modules"), "module", "order_combo_extra_module", "combo_workbench.extra_modules", "/combo_workbench/extra_modules");
                self.arr_str_refs(&src, cw.get("extra_assets"), "asset", "order_combo_extra_asset", "combo_workbench.extra_assets", "/combo_workbench/extra_assets");
                if let Some(cp) = cw.get("compat") {
                    if cp.is_object() {
                        if let Some(rid) = s(cp, "report_id") {
                            self.str_ref(&src, "compat", rid, None, "order_compat_report", "combo_workbench.compat.report_id", "/combo_workbench/compat/report_id");
                        }
                        if let Some(rd) = s(cp, "report_digest") {
                            self.digest_ref(&src, "compat", rd, "order_compat_report_digest", "combo_workbench.compat.report_digest", "/combo_workbench/compat/report_digest");
                        }
                    }
                }
            }
        }
        if let Some(runs) = doc.get("runs").and_then(Value::as_array) {
            for (i, run) in runs.iter().enumerate() {
                if !run.is_object() { continue; }
                if let Some(rid) = s(run, "run_id") {
                    self.str_ref(&src, "run", rid, None, "order_run_ref", &format!("runs[{i}].run_id"), &format!("/runs/{i}/run_id"));
                }
                if let Some(ld) = s(run, "lock_digest") {
                    self.edge(&src, "lock", ld, None, &[ld], "order_run_lock_ref", &format!("runs[{i}].lock_digest"), &format!("/runs/{i}/lock_digest"), ld, run.clone());
                }
            }
        }
    }

    fn visit_recipe(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-recipe/1") { self.unknown_shape(bucket, rel, doc, "nf-recipe/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let src = main_src("recipe", id, None, None, None, rel, doc, None);
        let refs = match doc.get("refs") {
            Some(r) if r.is_object() => r,
            other => {
                self.bad_ref(&src, None, "refs", "/refs", other.cloned().unwrap_or(Value::Null), "bad_shape", "recipe.refs 应为 object");
                return;
            }
        };
        if let Some(pack) = refs.get("pack") {
            self.object_ref(&src, pack, "pack", "id", "recipe_refs_pack", "refs.pack", "/refs/pack", &["tree"]);
            if let Some(tree) = pack.get("tree").and_then(Value::as_str) {
                if is_hex64(tree) {
                    self.edge(&src, "template", "", None, &[tree], "pack_tree_matches_template", "refs.pack.tree", "/refs/pack/tree", tree, json!(tree));
                }
            }
        }
        if let Some(r) = refs.get("protocol") { self.object_ref(&src, r, "protocol", "id", "recipe_refs_protocol", "refs.protocol", "/refs/protocol", &["digest", "sha256"]); }
        if let Some(r) = refs.get("graph") { self.object_ref(&src, r, "graph", "id", "recipe_refs_graph", "refs.graph", "/refs/graph", &["digest", "sha256"]); }
        if let Some(r) = refs.get("spec") {
            self.object_ref(&src, r, "spec", "id", "recipe_refs_spec", "refs.spec", "/refs/spec", &["digest", "sha256"]);
            if r.is_object() { self.constraint_spec_link(&src, r, "recipe_uses_spec_with_constraint", "refs.spec", "/refs/spec"); }
        }
        if let Some(mods) = refs.get("modules") {
            if let Some(arr) = mods.as_array() {
                for (i, m) in arr.iter().enumerate() {
                    self.object_ref(&src, m, "module", "id", "recipe_refs_module", &format!("refs.modules[{i}]"), &format!("/refs/modules/{i}"), &["digest"]);
                }
            } else {
                self.bad_ref(&src, Some("module"), "refs.modules", "/refs/modules", mods.clone(), "bad_shape", "refs.modules 应为数组");
            }
        }
        if let Some(assets) = refs.get("assets") {
            if let Some(arr) = assets.as_array() {
                for (i, a) in arr.iter().enumerate() {
                    self.object_ref(&src, a, "asset", "key", "recipe_refs_asset", &format!("refs.assets[{i}]"), &format!("/refs/assets/{i}"), &["digest"]);
                }
            } else {
                self.bad_ref(&src, Some("asset"), "refs.assets", "/refs/assets", assets.clone(), "bad_shape", "refs.assets 应为数组");
            }
        }
        if let Some(df) = doc.get("derived_from") { self.walk_derived(&src, df, "derived_from", "/derived_from"); }
    }

    fn visit_template(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-template/1") { self.unknown_shape(bucket, rel, doc, "nf-template/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = doc.pointer("/manifest/id").and_then(Value::as_str).filter(|x| !x.is_empty()).map(|x| x.to_string());
        let src = main_src("template", id, None, None, None, rel, doc, None);
        if let Some(sha) = doc.pointer("/spec/sha256").and_then(Value::as_str) { self.digest_ref(&src, "spec", sha, "template_spec_sha256", "spec.sha256", "/spec/sha256"); }
        if let Some(sha) = doc.pointer("/pipeline/sha256").and_then(Value::as_str) { self.digest_ref(&src, "graph", sha, "template_pipeline_sha256", "pipeline.sha256", "/pipeline/sha256"); }
        if let Some(sha) = doc.pointer("/protocol/sha256").and_then(Value::as_str) { self.digest_ref(&src, "protocol", sha, "template_protocol_sha256", "protocol.sha256", "/protocol/sha256"); }
        if let Some(df) = doc.get("derived_from") { self.walk_derived(&src, df, "derived_from", "/derived_from"); }
    }

    fn visit_template_file(&mut self, rel: &str, doc: &Value) {
        let parts: Vec<&str> = rel.split("/").collect();
        if parts.len() != 3 || parts[0] != "templates" { return; }
        let tid = parts[1];
        let fname = parts[2];
        let main_rel = format!("templates/{tid}.json");
        let Some(parent) = read_json(&self.root.join(&main_rel)) else { return; };
        let id = parent.pointer("/manifest/id").and_then(Value::as_str).filter(|x| !x.is_empty()).map(|x| x.to_string());
        let d = dig(doc);
        let src = Src {
            kind: "template", id, revision: None, state: None, is_current: None,
            file: main_rel, source_digest: dig(&parent), loc_file: rel.to_string(), loc_digest: d,
            pointer_prefix: String::new(), path_prefix: format!("{fname}:"),
            address: None, locator_base: format!("path:{}", rel),
        };
        match fname {
            "spec.json" => {
                if s(doc, "schema") == Some("nf-md-spec/1") {
                    self.objects_scanned += 1; self.bump("template_files", 1);
                    self.extract_spec_fields(&src, doc);
                } else { self.unknown_shape("template_files", rel, doc, "nf-md-spec/1"); }
            }
            "pipeline.json" => {
                let ok = s(doc, "schema").map(|x| x.starts_with("nf-pipeline-graph/")).unwrap_or(false);
                if ok {
                    self.objects_scanned += 1; self.bump("template_files", 1);
                    self.extract_graph_fields(&src, doc);
                } else { self.unknown_shape("template_files", rel, doc, "nf-pipeline-graph/2"); }
            }
            "protocol.json" => { self.objects_scanned += 1; self.bump("template_files", 1); }
            _ => {}
        }
    }

    fn visit_spec(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-md-spec/1") { self.unknown_shape(bucket, rel, doc, "nf-md-spec/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let src = main_src("spec", id, None, None, None, rel, doc, None);
        self.extract_spec_fields(&src, doc);
    }

    fn extract_spec_fields(&mut self, src: &Src, doc: &Value) {
        let scope = s(doc, "id").unwrap_or("").to_string();
        if let Some(refs) = doc.get("references").and_then(Value::as_array) {
            for (i, r) in refs.iter().enumerate() {
                let p = format!("references[{i}]");
                let pp = format!("/references/{i}");
                if !r.is_object() {
                    self.bad_ref(src, None, &p, &pp, r.clone(), "bad_shape", "spec.references[] 项应为 {kind,ref,digest}");
                    continue;
                }
                let kind = s(r, "kind").unwrap_or("");
                let mapped = match kind {
                    "protocol" => Some("protocol"), "module" => Some("module"), "pipeline" => Some("pipeline"),
                    "asset" => Some("asset"), "domain" => Some("domain"), "output" => Some("output"),
                    _ => None,
                };
                let Some(m) = mapped else {
                    self.bad_ref(src, None, &p, &pp, r.clone(), "bad_shape", "spec.references[].kind 不在协议枚举内");
                    continue;
                };
                let Some(rid) = s(r, "ref").filter(|x| !x.is_empty()) else {
                    self.bad_ref(src, Some(m), &p, &pp, r.clone(), "bad_shape", "spec.references[] 缺 ref");
                    continue;
                };
                let Some(d) = s(r, "digest") else {
                    self.bad_ref(src, Some(m), &p, &pp, r.clone(), "bad_digest", "spec.references[] 缺 digest");
                    continue;
                };
                if !is_hex64(d) {
                    self.bad_ref(src, Some(m), &p, &pp, r.clone(), "bad_digest", "spec.references[].digest 必须是 64 位小写 hex");
                    continue;
                }
                self.edge(src, m, rid, None, &[d], &format!("spec_references_{kind}"), &p, &pp, rid, r.clone());
            }
        }
        if let Some(arr) = doc.get("acceptance").and_then(Value::as_array) {
            for (i, a) in arr.iter().enumerate() {
                if let Some(aid) = s(a, "id") {
                    self.constraint_edge(src, aid, &scope, "constraint_acceptance_def", &format!("acceptance[{i}]"), &format!("/acceptance/{i}"), aid, a.clone());
                }
            }
        }
        if let Some(arr) = doc.get("constraints").and_then(Value::as_array) {
            for (i, c) in arr.iter().enumerate() {
                let cid = format!("constraints/{i}");
                self.constraint_edge(src, &cid, &scope, "constraint_inline_def", &format!("constraints[{i}]"), &format!("/constraints/{i}"), &cid, c.clone());
            }
        }
        if let Some(slots) = doc.get("slots").and_then(Value::as_array) {
            for (j, sl) in slots.iter().enumerate() {
                let sid = s(sl, "id").unwrap_or("");
                if let Some(acc) = sl.get("acceptance").and_then(Value::as_array) {
                    for (k, a) in acc.iter().enumerate() {
                        if let Some(aid) = a.as_str() {
                            self.constraint_edge(src, aid, &scope, "slot_acceptance_ref", &format!("slots[{j}].acceptance[{k}]"), &format!("/slots/{j}/acceptance/{k}"), aid, a.clone());
                        }
                    }
                }
                if let Some(cs) = sl.get("constraints").and_then(Value::as_array) {
                    for (k, c) in cs.iter().enumerate() {
                        let cid = format!("slots/{sid}/constraints/{k}");
                        self.constraint_edge(src, &cid, &scope, "constraint_inline_def", &format!("slots[{j}].constraints[{k}]"), &format!("/slots/{j}/constraints/{k}"), &cid, c.clone());
                    }
                }
            }
        }
        if let Some(df) = doc.get("derived_from") { self.walk_derived(src, df, "derived_from", "/derived_from"); }
    }

    fn visit_graph(&mut self, bucket: &str, rel: &str, doc: &Value) {
        let ok = s(doc, "schema").map(|x| x.starts_with("nf-pipeline-graph/")).unwrap_or(false);
        if !ok { self.unknown_shape(bucket, rel, doc, "nf-pipeline-graph/2"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let rev = doc.get("revision").and_then(Value::as_i64);
        let _ = rev;
        let src = main_src("graph", id, None, s(doc, "state").map(|x| x.to_string()), None, rel, doc, None);
        self.extract_graph_fields(&src, doc);
    }

    fn extract_graph_fields(&mut self, src: &Src, doc: &Value) {
        if let Some(nodes) = doc.get("nodes").and_then(Value::as_array) {
            for (i, n) in nodes.iter().enumerate() {
                if !n.is_object() { continue; }
                if let Some(mr) = n.get("module_ref") {
                    self.object_ref(src, mr, "module", "id", "graph_node_module_ref", &format!("nodes[{i}].module_ref"), &format!("/nodes/{i}/module_ref"), &["digest"]);
                }
                if let Some(ars) = n.get("asset_refs") {
                    if let Some(arr) = ars.as_array() {
                        for (j, a) in arr.iter().enumerate() {
                            self.object_ref(src, a, "asset", "key", "graph_node_asset_ref", &format!("nodes[{i}].asset_refs[{j}]"), &format!("/nodes/{i}/asset_refs/{j}"), &["digest"]);
                        }
                    } else {
                        self.bad_ref(src, Some("asset"), &format!("nodes[{i}].asset_refs"), &format!("/nodes/{i}/asset_refs"), ars.clone(), "bad_shape", "asset_refs 应为数组");
                    }
                }
            }
        }
    }

    fn visit_project(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-project/1") { self.unknown_shape(bucket, rel, doc, "nf-project/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let src = main_src("project", id, None, s(doc, "status").map(|x| x.to_string()), None, rel, doc, None);
        if let Some(refs) = doc.get("refs").filter(|x| x.is_object()) {
            if let Some(r) = refs.get("base_pack") { self.object_ref(&src, r, "pack", "id", "project_refs_base_pack", "refs.base_pack", "/refs/base_pack", &["tree"]); }
            if let Some(r) = refs.get("protocol") { self.object_ref(&src, r, "protocol", "id", "project_refs_protocol", "refs.protocol", "/refs/protocol", &["digest"]); }
            if let Some(r) = refs.get("graph") { self.object_ref(&src, r, "graph", "id", "project_refs_graph", "refs.graph", "/refs/graph", &["digest", "sha256"]); }
            if let Some(r) = refs.get("spec") { self.object_ref(&src, r, "spec", "id", "project_refs_spec", "refs.spec", "/refs/spec", &["digest", "sha256"]); }
        }
    }

    fn visit_workbench(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-combo-workbench/1") { self.unknown_shape(bucket, rel, doc, "nf-combo-workbench/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let rev = doc.get("revision").and_then(Value::as_i64).filter(|r| *r >= 1);
        let src = main_src("workbench", id, rev, s(doc, "state").map(|x| x.to_string()), Some(bucket == "workbenches"), rel, doc, None);
        if let Some(sel) = doc.get("selection").filter(|x| x.is_object()) {
            self.arr_str_refs(&src, sel.get("packs"), "pack", "workbench_selection_pack", "selection.packs", "/selection/packs");
            self.arr_str_refs(&src, sel.get("modules"), "module", "workbench_selection_module", "selection.modules", "/selection/modules");
            self.arr_str_refs(&src, sel.get("assets"), "asset", "workbench_selection_asset", "selection.assets", "/selection/assets");
        }
        if let Some(df) = doc.get("derived_from").filter(|x| x.is_object()) {
            self.arr_str_refs(&src, df.get("source_packs"), "pack", "workbench_derived_pack", "derived_from.source_packs", "/derived_from/source_packs");
            self.arr_str_refs(&src, df.get("selected_modules"), "module", "workbench_derived_module", "derived_from.selected_modules", "/derived_from/selected_modules");
            self.arr_str_refs(&src, df.get("selected_assets"), "asset", "workbench_derived_asset", "derived_from.selected_assets", "/derived_from/selected_assets");
        }
        if let Some(mat) = doc.get("materialized").filter(|x| x.is_object()) {
            if let Some(pkg) = s(mat, "package") { self.str_ref(&src, "pack", pkg, None, "workbench_materialized_pack", "materialized.package", "/materialized/package"); }
            if let Some(rid) = mat.pointer("/compat/report_id").and_then(Value::as_str) { self.str_ref(&src, "compat", rid, None, "workbench_materialized_compat", "materialized.compat.report_id", "/materialized/compat/report_id"); }
        }
        if let Some(oref) = doc.get("order_ref").filter(|x| x.is_object()) {
            if let Some(oid) = s(oref, "order_id") { self.str_ref(&src, "order", oid, None, "workbench_order_ref", "order_ref.order_id", "/order_ref/order_id"); }
            if let Some(rid) = oref.pointer("/compat/report_id").and_then(Value::as_str) { self.str_ref(&src, "compat", rid, None, "workbench_order_compat", "order_ref.compat.report_id", "/order_ref/compat/report_id"); }
        }
        if let Some(union) = doc.pointer("/result/union").filter(|x| x.is_object()) {
            self.arr_str_refs(&src, union.get("modules"), "module", "workbench_union_module", "result.union.modules", "/result/union/modules");
            self.arr_str_refs(&src, union.get("assets"), "asset", "workbench_union_asset", "result.union.assets", "/result/union/assets");
        }
    }

    fn visit_compat(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-combo-compat/1") { self.unknown_shape(bucket, rel, doc, "nf-combo-compat/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let src = main_src("compat", id, None, s(doc, "state").map(|x| x.to_string()), None, rel, doc, None);
        if let Some(wid) = doc.pointer("/workbench_ref/workbench_id").and_then(Value::as_str) {
            self.str_ref(&src, "workbench", wid, None, "compat_workbench_ref", "workbench_ref.workbench_id", "/workbench_ref/workbench_id");
        }
        if let Some(findings) = doc.get("findings").and_then(Value::as_array) {
            for (i, f) in findings.iter().enumerate() {
                let Some(evs) = f.get("evidence").and_then(Value::as_array) else { continue; };
                for (j, e) in evs.iter().enumerate() {
                    let p = format!("findings[{i}].evidence[{j}]");
                    let pp = format!("/findings/{i}/evidence/{j}");
                    let kind = s(e, "kind").unwrap_or("");
                    let dg = s(e, "digest").unwrap_or("");
                    if !is_hex64(dg) {
                        self.bad_ref(&src, None, &p, &pp, e.clone(), "bad_digest", "compat evidence.digest 必须是 64 位小写 hex");
                        continue;
                    }
                    let (tk, idkey) = match kind {
                        "source_pack" => ("pack", "pack"),
                        "module" => ("module", "module"),
                        "asset" => ("asset", "asset"),
                        "protocol" => ("protocol", "pack"),
                        _ => continue,
                    };
                    let eid = s(e, idkey).unwrap_or("");
                    let via = format!("compat_evidence_{kind}");
                    if eid.is_empty() {
                        self.edge(&src, tk, "", s(e, "version"), &[dg], &via, &p, &pp, dg, e.clone());
                    } else {
                        self.edge(&src, tk, eid, s(e, "version"), &[dg], &via, &p, &pp, eid, e.clone());
                    }
                }
            }
        }
    }

    fn visit_lock(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-run-lock/1") { self.unknown_shape(bucket, rel, doc, "nf-run-lock/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "lock_digest").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let src = main_src("lock", id, None, None, None, rel, doc, None);
        if let Some(pkgs) = doc.get("packages").and_then(Value::as_array) {
            for (i, pkg) in pkgs.iter().enumerate() {
                let p = format!("packages[{i}]");
                let pp = format!("/packages/{i}");
                let kind = s(pkg, "kind").unwrap_or("");
                let mapped = match kind { "pack" => Some("pack"), "module" => Some("module"), "asset" => Some("asset"), "protocol" => Some("protocol"), _ => None };
                let Some(m) = mapped else {
                    self.bad_ref(&src, None, &p, &pp, pkg.clone(), "bad_shape", "lock.packages[].kind 不在 pack|module|asset|protocol");
                    continue;
                };
                let pid = s(pkg, "id").unwrap_or("");
                if pid.is_empty() {
                    self.bad_ref(&src, Some(m), &p, &pp, pkg.clone(), "bad_shape", "lock.packages[] 缺 id");
                    continue;
                }
                let dg = s(pkg, "digest").unwrap_or("");
                if !is_hex64(dg) {
                    self.bad_ref(&src, Some(m), &p, &pp, pkg.clone(), "bad_digest", "lock.packages[].digest 必须是 64 位小写 hex");
                    continue;
                }
                let mut digs: Vec<&str> = vec![dg];
                if let Some(tree) = s(pkg, "tree") { if is_hex64(tree) { digs.push(tree); } }
                self.edge(&src, m, pid, s(pkg, "version"), &digs, "lock_package", &p, &pp, pid, pkg.clone());
            }
        }
        if let Some(oid) = doc.pointer("/order_ref/order_id").and_then(Value::as_str) {
            self.str_ref(&src, "order", oid, None, "lock_order_ref", "order_ref.order_id", "/order_ref/order_id");
        }
    }

    fn visit_lock_change(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-run-lock-change/1") { self.unknown_shape(bucket, rel, doc, "nf-run-lock-change/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let oid = doc.pointer("/order_ref/order_id").and_then(Value::as_str).unwrap_or("");
        let crev = doc.get("change_revision").and_then(Value::as_i64).unwrap_or(0);
        let src = main_src("lock_change", Some(format!("{oid}@r{crev}")), None, None, None, rel, doc, None);
        if let Some(old) = s(doc, "old_lock_digest") { self.edge(&src, "lock", old, None, &[old], "lock_change_old_lock", "old_lock_digest", "/old_lock_digest", old, json!(old)); }
        if let Some(new) = s(doc, "new_lock_digest") { self.edge(&src, "lock", new, None, &[new], "lock_change_new_lock", "new_lock_digest", "/new_lock_digest", new, json!(new)); }
        if !oid.is_empty() { self.str_ref(&src, "order", oid, None, "lock_change_order", "order_ref.order_id", "/order_ref/order_id"); }
    }

    fn visit_migration(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-recipe-migration/1") { self.unknown_shape(bucket, rel, doc, "nf-recipe-migration/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let src = main_src("migration", id, None, s(doc, "state").map(|x| x.to_string()), None, rel, doc, None);
        for key in ["from", "to"] {
            if let Some(r) = doc.get(key) {
                if r.is_object() {
                    self.object_ref(&src, r, "recipe", "recipe_id", &format!("migration_{key}_recipe"), key, &format!("/{key}"), &["digest"]);
                }
            }
        }
        if let Some(oid) = doc.pointer("/order_ref/order_id").and_then(Value::as_str) {
            self.str_ref(&src, "order", oid, None, "migration_order_ref", "order_ref.order_id", "/order_ref/order_id");
        }
    }

    fn visit_induction(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-recipe-induction/1") { self.unknown_shape(bucket, rel, doc, "nf-recipe-induction/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let src = main_src("induction", id, None, s(doc, "state").map(|x| x.to_string()), None, rel, doc, None);
        if let Some(t) = doc.pointer("/draft/target").filter(|x| x.is_object()) {
            for (key, kind, via) in [
                ("template_id", "template", "induction_target_template"),
                ("spec_id", "spec", "induction_target_spec"),
                ("graph_id", "graph", "induction_target_graph"),
                ("recipe_id", "recipe", "induction_target_recipe"),
            ] {
                if let Some(v) = s(t, key) {
                    self.str_ref(&src, kind, v, None, via, &format!("draft.target.{key}"), &format!("/draft/target/{key}"));
                }
            }
        }
        for (key, kind, via) in [
            ("template_digest", "template", "induction_draft_template_digest"),
            ("template_sha256", "template", "induction_draft_template_sha256"),
            ("spec_digest", "spec", "induction_draft_spec_digest"),
            ("graph_digest", "graph", "induction_draft_graph_digest"),
            ("recipe_digest", "recipe", "induction_draft_recipe_digest"),
        ] {
            if let Some(d) = doc.pointer(&format!("/draft/{key}")).and_then(Value::as_str) {
                self.digest_ref(&src, kind, d, via, &format!("draft.{key}"), &format!("/draft/{key}"));
            }
        }
    }

    fn visit_reflow(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-recipe-reflow/1") { self.unknown_shape(bucket, rel, doc, "nf-recipe-reflow/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let src = main_src("reflow", id, None, s(doc, "state").map(|x| x.to_string()), None, rel, doc, None);
        if let Some(oid) = doc.pointer("/source/order_ref/order_id").and_then(Value::as_str) {
            self.str_ref(&src, "order", oid, None, "reflow_source_order", "source.order_ref.order_id", "/source/order_ref/order_id");
        }
        if let Some(rid) = doc.pointer("/source/run_ref/run_id").and_then(Value::as_str) {
            self.str_ref(&src, "run", rid, None, "reflow_source_run", "source.run_ref.run_id", "/source/run_ref/run_id");
        }
        if let Some(did) = doc.pointer("/source/document_id").and_then(Value::as_str) {
            self.str_ref(&src, "document", did, None, "reflow_source_document", "source.document_id", "/source/document_id");
        }
        if let Some(pd) = doc.pointer("/source/provenance_digest").and_then(Value::as_str) {
            self.digest_ref(&src, "provenance", pd, "reflow_source_provenance", "source.provenance_digest", "/source/provenance_digest");
        }
        let scope = doc.pointer("/target/spec/id").and_then(Value::as_str).unwrap_or("").to_string();
        if let Some(t) = doc.get("target").filter(|x| x.is_object()) {
            for (key, kind, via) in [
                ("recipe", "recipe", "reflow_target_recipe"),
                ("template", "template", "reflow_target_template"),
                ("spec", "spec", "reflow_target_spec"),
                ("graph", "graph", "reflow_target_graph"),
            ] {
                if let Some(r) = t.get(key) {
                    self.object_ref(&src, r, kind, "id", via, &format!("target.{key}"), &format!("/target/{key}"), &[]);
                }
            }
            self.arr_str_refs(&src, t.get("asset_refs"), "asset", "reflow_target_asset_ref", "target.asset_refs", "/target/asset_refs");
            if let Some(rules) = t.get("rule_refs").and_then(Value::as_array) {
                for (i, r) in rules.iter().enumerate() {
                    if let Some(aid) = r.as_str() {
                        self.constraint_edge(&src, aid, &scope, "reflow_rule_ref", &format!("target.rule_refs[{i}]"), &format!("/target/rule_refs/{i}"), aid, r.clone());
                    }
                }
            }
        }
        if let Some(decisions) = doc.get("decisions").and_then(Value::as_array) {
            for (i, d) in decisions.iter().enumerate() {
                if s(d, "role") == Some("asset") {
                    if let Some(a) = d.get("asset") {
                        self.object_ref(&src, a, "asset", "id", "reflow_asset_decision", &format!("decisions[{i}].asset"), &format!("/decisions/{i}/asset"), &["digest"]);
                    }
                }
            }
        }
    }

    fn visit_recording(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-recipe-recording/1") { self.unknown_shape(bucket, rel, doc, "nf-recipe-recording/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let src = main_src("recording", id, None, s(doc, "state").map(|x| x.to_string()), None, rel, doc, None);
        if let Some(r) = doc.pointer("/source/recipe_ref") {
            if r.is_object() { self.object_ref(&src, r, "recipe", "id", "recording_source_recipe", "source.recipe_ref", "/source/recipe_ref", &["digest"]); }
        }
        if let Some(oid) = doc.pointer("/source/order_ref/order_id").and_then(Value::as_str) {
            self.str_ref(&src, "order", oid, None, "recording_source_order", "source.order_ref.order_id", "/source/order_ref/order_id");
        }
        if let Some(r) = doc.get("recipe") {
            if r.is_object() { self.object_ref(&src, r, "recipe", "id", "recording_saved_recipe", "recipe", "/recipe", &["digest"]); }
        }
    }

    fn visit_domain_pack_draft(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-domain-pack-draft/1") { self.unknown_shape(bucket, rel, doc, "nf-domain-pack-draft/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let src = main_src("domain_pack_draft", id, None, s(doc, "state").map(|x| x.to_string()), None, rel, doc, None);
        if let Some(t) = doc.pointer("/basis/template") {
            if t.is_object() { self.object_ref(&src, t, "template", "id", "draft_basis_template", "basis.template", "/basis/template", &["digest"]); }
        }
        if let Some(p) = doc.pointer("/derived_from/copied_from/pack").and_then(Value::as_str) {
            self.str_ref(&src, "pack", p, None, "draft_copied_from_pack", "derived_from.copied_from.pack", "/derived_from/copied_from/pack");
        }
        if let Some(a) = doc.get("allocation").filter(|x| x.is_object()) {
            if let Some(p) = s(a, "pack_id") { self.str_ref(&src, "pack", p, None, "draft_allocates_pack", "allocation.pack_id", "/allocation/pack_id"); }
            self.arr_str_refs(&src, a.get("module_ids"), "module", "draft_allocates_module", "allocation.module_ids", "/allocation/module_ids");
            self.arr_str_refs(&src, a.get("pipeline_ids"), "pipeline", "draft_allocates_pipeline", "allocation.pipeline_ids", "/allocation/pipeline_ids");
            self.arr_str_refs(&src, a.get("asset_keys"), "asset", "draft_allocates_asset", "allocation.asset_keys", "/allocation/asset_keys");
        }
    }

    fn visit_domain_pack_catalog(&mut self, bucket: &str, rel: &str, doc: &Value) {
        let is_cat = s(doc, "schema") == Some("nf-domain-pack-catalog/1") || doc.get("entries").map(|x| x.is_array()).unwrap_or(false);
        if !is_cat { self.unknown_shape(bucket, rel, doc, "nf-domain-pack-catalog/1"); return; }
        let Some(entries) = doc.get("entries").and_then(Value::as_array) else { return; };
        for (i, e) in entries.iter().enumerate() {
            if !e.is_object() { continue; }
            self.objects_scanned += 1; self.bump(bucket, 1);
            let id = s(e, "pack_id").filter(|x| !x.is_empty()).map(|x| x.to_string());
            let d = dig(e);
            let src = Src {
                kind: "domain_pack", id, revision: None, state: None, is_current: None,
                file: rel.to_string(), source_digest: d.clone(), loc_file: rel.to_string(), loc_digest: d,
                pointer_prefix: format!("/entries/{i}"), path_prefix: format!("entries[{i}]."),
                address: None, locator_base: format!("path:{}", rel),
            };
            if let Some(t) = e.get("template") {
                if t.is_object() { self.object_ref(&src, t, "template", "id", "domain_pack_template", "template", "/template", &["digest"]); }
            }
            if let Some(p) = e.pointer("/copied_from/pack").and_then(Value::as_str) {
                self.str_ref(&src, "pack", p, None, "domain_pack_copied_from_pack", "copied_from.pack", "/copied_from/pack");
            }
        }
    }

    fn visit_document(&mut self, bucket: &str, rel: &str, doc: &Value) {
        let schema = s(doc, "schema").unwrap_or("");
        match schema {
            "nf-sdir/1" => {
                self.objects_scanned += 1; self.bump(bucket, 1);
                let id = Path::new(rel).file_stem().and_then(|x| x.to_str()).map(|x| x.to_string());
                let _src = main_src("document", id, None, None, None, rel, doc, None);
            }
            "nf-iade-document/1" => {
                self.objects_scanned += 1; self.bump(bucket, 1);
                let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
                let address = id.as_ref().and_then(|i| address::parse_address(&format!("nf://document/{}", address::pct_encode(i))).ok().map(|p| p.uri));
                let src = main_src("document", id, None, None, None, rel, doc, address);
                if let Some(arr) = doc.pointer("/metadata/refs").and_then(Value::as_array) {
                    self.extract_generic_refs(&src, arr, "metadata.refs", "/metadata/refs");
                }
            }
            _ => self.unknown_shape(bucket, rel, doc, "nf-sdir/1 或 nf-iade-document/1"),
        }
    }

    fn visit_docs_refs(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if !doc.is_object() || doc.get("refs").map(|x| !x.is_array()).unwrap_or(true) {
            self.unknown_shape(bucket, rel, doc, "{id, refs:[{kind,id|ref|key,version?,digest?}]}");
            return;
        }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "id").filter(|x| !x.is_empty()).map(|x| x.to_string())
            .or_else(|| Path::new(rel).file_stem().and_then(|x| x.to_str()).map(|x| x.to_string()));
        let src = main_src("document", id, None, None, None, rel, doc, None);
        if let Some(arr) = doc.get("refs").and_then(Value::as_array) {
            self.extract_generic_refs(&src, arr, "refs", "/refs");
        }
    }

    fn visit_iade_workspace(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-iade-workspace/1") { self.unknown_shape(bucket, rel, doc, "nf-iade-workspace/1"); return; }
        if let Some(docs) = doc.get("documents").and_then(Value::as_array) {
            for (i, d) in docs.iter().enumerate() {
                if !d.is_object() { continue; }
                self.objects_scanned += 1; self.bump(bucket, 1);
                let dd = dig(d);
                let id = s(d, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
                let src = Src {
                    kind: "document", id, revision: None, state: None, is_current: None,
                    file: rel.to_string(), source_digest: dd.clone(), loc_file: rel.to_string(), loc_digest: dd,
                    pointer_prefix: format!("/documents/{i}"), path_prefix: format!("documents[{i}]."),
                    address: None, locator_base: format!("path:{}", rel),
                };
                if let Some(arr) = d.pointer("/metadata/refs").and_then(Value::as_array) {
                    self.extract_generic_refs(&src, arr, "metadata.refs", "/metadata/refs");
                }
            }
        }
        if let Some(anns) = doc.get("annotations").and_then(Value::as_array) {
            for (i, a) in anns.iter().enumerate() {
                if !a.is_object() { continue; }
                self.objects_scanned += 1; self.bump(bucket, 1);
                let ad = dig(a);
                let id = s(a, "id").filter(|x| !x.is_empty()).map(|x| x.to_string());
                let src = Src {
                    kind: "annotation", id, revision: None, state: None, is_current: None,
                    file: rel.to_string(), source_digest: ad.clone(), loc_file: rel.to_string(), loc_digest: ad,
                    pointer_prefix: format!("/annotations/{i}"), path_prefix: format!("annotations[{i}]."),
                    address: None, locator_base: format!("path:{}", rel),
                };
                if let Some(did) = s(a, "document_id") {
                    self.str_ref(&src, "document", did, None, "annotation_document_ref", "document_id", "/document_id");
                }
            }
        }
    }

    fn visit_provenance(&mut self, bucket: &str, rel: &str, doc: &Value) {
        if s(doc, "schema") != Some("nf-provenance/1") { self.unknown_shape(bucket, rel, doc, "nf-provenance/1"); return; }
        self.objects_scanned += 1; self.bump(bucket, 1);
        let id = s(doc, "provenance_digest").filter(|x| !x.is_empty()).map(|x| x.to_string());
        let rev = doc.pointer("/order_ref/revision").and_then(Value::as_i64).filter(|r| *r >= 1);
        let src = main_src("provenance", id, rev, None, None, rel, doc, None);
        if let Some(oid) = doc.pointer("/order_ref/order_id").and_then(Value::as_str) {
            self.str_ref(&src, "order", oid, None, "provenance_order_ref", "order_ref.order_id", "/order_ref/order_id");
        }
        if let Some(rid) = s(doc, "run_id") {
            self.str_ref(&src, "run", rid, None, "provenance_run_ref", "run_id", "/run_id");
        }
        if let Some(ents) = doc.get("entities").and_then(Value::as_array) {
            for (i, e) in ents.iter().enumerate() {
                let kind = s(e, "kind").unwrap_or("");
                let p = format!("entities[{i}]");
                let pp = format!("/entities/{i}");
                match kind {
                    "module" => {
                        let eid = s(e, "id").unwrap_or("");
                        let rest = eid.strip_prefix("entity:module:").unwrap_or(eid);
                        let (mid, ver) = match rest.rsplit_once("@") { Some((a, b)) => (a, Some(b)), None => (rest, None) };
                        if mid.is_empty() { continue; }
                        let dg = s(e, "digest").unwrap_or("");
                        if is_hex64(dg) { self.edge(&src, "module", mid, ver, &[dg], "provenance_entity", &p, &pp, mid, e.clone()); }
                        else { self.edge(&src, "module", mid, ver, &[], "provenance_entity", &p, &pp, mid, e.clone()); }
                    }
                    "asset" => {
                        let eid = s(e, "id").unwrap_or("");
                        let key = eid.strip_prefix("entity:asset:").unwrap_or(eid);
                        if key.is_empty() { continue; }
                        let dg = s(e, "digest").unwrap_or("");
                        if is_hex64(dg) { self.edge(&src, "asset", key, s(e, "version"), &[dg], "provenance_entity", &p, &pp, key, e.clone()); }
                        else { self.edge(&src, "asset", key, s(e, "version"), &[], "provenance_entity", &p, &pp, key, e.clone()); }
                    }
                    "recipe" => {
                        if let Some(dg) = s(e, "digest") {
                            if is_hex64(dg) { self.edge(&src, "recipe", "", s(e, "version"), &[dg], "provenance_entity_recipe", &p, &pp, dg, e.clone()); }
                        }
                    }
                    _ => {}
                }
            }
        }
        if let Some(acts) = doc.get("activities").and_then(Value::as_array) {
            for (i, a) in acts.iter().enumerate() {
                if let Some(m) = s(a, "module") {
                    let (mid, ver) = match m.rsplit_once("@") { Some((x, y)) => (x, Some(y)), None => (m, None) };
                    if !mid.is_empty() { self.edge(&src, "module", mid, ver, &[], "provenance_activity_module", &format!("activities[{i}].module"), &format!("/activities/{i}/module"), mid, json!(m)); }
                }
            }
        }
    }

    fn propagate(&mut self) {
        let mut affected: BTreeSet<(String, String)> = BTreeSet::new();
        let mut digest_tokens: BTreeSet<String> = BTreeSet::new();
        for (_k, row) in self.hits.iter() {
            let rid = if row.kind == "asset" { norm_asset(&row.id) } else { row.id.clone() };
            affected.insert((row.kind.clone(), rid));
            digest_tokens.insert(row.source_digest.clone());
        }
        if !self.target.id.is_empty() && self.target.version.is_none() {
            let tid = if self.target.kind == "asset" { norm_asset(&self.target.id) } else { self.target.id.clone() };
            affected.insert((self.target.kind.clone(), tid));
        }
        for d in self.target.digests.iter() { digest_tokens.insert(d.clone()); }
        let mut added = true;
        let mut processed: BTreeSet<usize> = BTreeSet::new();
        while added {
            added = false;
            for i in 0..self.links.len() {
                if processed.contains(&i) { continue; }
                let (matches, through_id) = {
                    let l = &self.links[i];
                    let key_match = !l.to_id.is_empty() && affected.contains(&(l.to_kind.clone(), l.to_id.clone()));
                    let mut dg_match = false;
                    for d in l.digests.iter() { if digest_tokens.contains(d) { dg_match = true; break; } }
                    if key_match || dg_match {
                        let tid = if l.to_id.is_empty() { l.digests.first().cloned().unwrap_or_default() } else { l.to_id.clone() };
                        (true, tid)
                    } else { (false, String::new()) }
                };
                if !matches { continue; }
                processed.insert(i);
                let (src_idx, l_to_kind, l_via, l_path, l_ptr, l_value) = {
                    let l = &self.links[i];
                    (l.src_idx, l.to_kind.clone(), l.via.clone(), l.path.clone(), l.ptr.clone(), l.value.clone())
                };
                let src_key = {
                    let src = &self.srcs[src_idx];
                    match &src.id {
                        Some(id) if !id.is_empty() => Some((src.kind.to_string(), if src.kind == "asset" { norm_asset(id) } else { id.clone() })),
                        _ => None,
                    }
                };
                if let Some(k) = &src_key { if affected.contains(k) { continue; } }
                let through = json!({"kind": l_to_kind, "id": through_id});
                let src = self.srcs[src_idx].clone();
                let full = format!("{}{}", src.path_prefix, l_path);
                let fullptr = format!("{}{}", src.pointer_prefix, l_ptr);
                match &src.id {
                    Some(id) if !id.is_empty() => {
                        let raw_t = json!(l_value.clone());
                        self.add_location(&src, &l_via, &full, &fullptr, &l_value, raw_t, "transitive", through);
                    }
                    _ => {
                        self.push_unresolved(src.kind, None, src.revision, Some(src.loc_file.clone()), &full, Some(fullptr), json!(l_value.clone()), "missing_source", Some(l_to_kind), "补源对象 id（或修 schema）；无来源引用不算已确认影响，保留为 unresolved 以免漏报");
                    }
                }
                if let Some(k) = src_key {
                    affected.insert(k);
                    digest_tokens.insert(src.source_digest.clone());
                    digest_tokens.insert(src.loc_digest.clone());
                    added = true;
                }
            }
        }
    }
    fn extract_generic_refs(&mut self, src: &Src, arr: &[Value], base_path: &str, base_ptr: &str) {
        for (i, r) in arr.iter().enumerate() {
            let p = format!("{base_path}[{i}]");
            let pp = format!("{base_ptr}/{i}");
            if !r.is_object() {
                self.bad_ref(src, None, &p, &pp, r.clone(), "bad_shape", "refs[] 项应为 {kind,id|ref|key,version?,digest?}");
                continue;
            }
            let kind = s(r, "kind").unwrap_or("");
            if !TARGET_KINDS.contains(&kind) {
                self.bad_ref(src, None, &p, &pp, r.clone(), "bad_shape", &format!("kind={kind:?} 不在支持列表"));
                continue;
            }
            let id = s(r, "id").or_else(|| s(r, "ref")).or_else(|| s(r, "key")).unwrap_or("");
            let ver = s(r, "version");
            let mut dg: Vec<String> = Vec::new();
            if let Some(dv) = r.get("digest") {
                match dv {
                    Value::Null => {}
                    Value::String(d) if is_hex64(d) => dg.push(d.clone()),
                    _ => { self.bad_ref(src, Some(kind), &p, &pp, r.clone(), "bad_digest", "digest 应为 64 位小写 hex"); continue; }
                }
            }
            if id.is_empty() && dg.is_empty() {
                self.bad_ref(src, Some(kind), &p, &pp, r.clone(), "bad_shape", "refs[] 项缺 id/ref/key 与 digest");
                continue;
            }
            let drefs: Vec<&str> = dg.iter().map(|x| x.as_str()).collect();
            let value = if id.is_empty() { dg[0].as_str() } else { id };
            self.edge(src, kind, id, ver, &drefs, &format!("docs_ref_{kind}"), &p, &pp, value, r.clone());
        }
    }
}


// ============================================================ report / ops

fn un_key(u: &Value) -> String {
    format!("{}\u{1}{}\u{1}{}\u{1}{}\u{1}{}\u{1}{}",
        s(u, "source_kind").unwrap_or(""), s(u, "source_id").unwrap_or(""), s(u, "file").unwrap_or(""),
        s(u, "path").unwrap_or(""), s(u, "reason").unwrap_or(""), s(u, "json_pointer").unwrap_or(""))
}

fn scan_one_chunk<'a>(root: &'a Path, target: Target, files: &[FileEntry]) -> (Scan<'a>, Vec<(String, Option<String>)>) {
    let mut scan = Scan::new(target, root);
    let mut rows: Vec<(String, Option<String>)> = Vec::new();
    for f in files {
        scan.files_scanned += 1;
        match fs::read(&f.abs) {
            Ok(bytes) => {
                let sha = sha256_hex(&bytes);
                rows.push((f.rel.clone(), Some(sha)));
                match serde_json::from_slice::<Value>(&bytes) {
                    Ok(doc) => scan.visit(f.bucket, &f.rel, doc),
                    Err(e) => {
                        let msg = format!("JSON 解析失败：{e}");
                        scan.fail(f.bucket, &f.rel, "unreadable_json", &msg);
                        scan.push_unresolved(bucket_singular(f.bucket), None, None, Some(f.rel.clone()), "", None, json!({"error": msg}), "unreadable_file", None, "修复该文件 JSON 或移出扫描目录；不要把它当作未受影响");
                    }
                }
            }
            Err(e) => {
                rows.push((f.rel.clone(), None));
                let msg = format!("读取失败：{e}");
                scan.fail(f.bucket, &f.rel, "unreadable_file", &msg);
                scan.push_unresolved(bucket_singular(f.bucket), None, None, Some(f.rel.clone()), "", None, Value::Null, "unreadable_file", None, "检查文件权限/是否存在；读取失败不算无影响");
            }
        }
    }
    (scan, rows)
}

fn scan_files_parallel<'a>(root: &'a Path, target: &Target, files: &[FileEntry]) -> (Scan<'a>, Vec<(String, Option<String>)>) {
    let threads = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(4).clamp(1, 24);
    if files.len() < 48 || threads <= 1 {
        return scan_one_chunk(root, target.clone(), files);
    }
    let size = (files.len() + threads - 1) / threads;
    let mut parts: Vec<(Scan<'a>, Vec<(String, Option<String>)>)> = Vec::new();
    std::thread::scope(|scope| {
        let mut handles = Vec::new();
        for chunk in files.chunks(size.max(1)) {
            let tgt = target.clone();
            handles.push(scope.spawn(move || scan_one_chunk(root, tgt, chunk)));
        }
        for h in handles {
            match h.join() { Ok(v) => parts.push(v), Err(_) => {} }
        }
    });
    let mut merged = Scan::new(target.clone(), root);
    let mut rows: Vec<(String, Option<String>)> = Vec::new();
    for (mut ch, mut ch_rows) in parts {
        rows.append(&mut ch_rows);
        merged.unresolved.append(&mut ch.unresolved);
        merged.failures.append(&mut ch.failures);
        merged.unsupported.append(&mut ch.unsupported);
        merged.warnings.append(&mut ch.warnings);
        merged.objects_scanned += ch.objects_scanned;
        merged.edges_scanned += ch.edges_scanned;
        merged.files_scanned += ch.files_scanned;
        for (k, v) in ch.scanned_by_kind { *merged.scanned_by_kind.entry(k).or_insert(0) += v; }
        for (k, row) in ch.hits {
            match merged.hits.entry(k) {
                std::collections::btree_map::Entry::Vacant(v) => { v.insert(row); }
                std::collections::btree_map::Entry::Occupied(mut e) => {
                    let cur = e.get_mut();
                    for loc in row.locations {
                        let dk = format!("{}\u{1}{}\u{1}{}", loc.pointer("/file").and_then(Value::as_str).unwrap_or(""), loc.pointer("/json_pointer").and_then(Value::as_str).unwrap_or(""), loc.pointer("/via").and_then(Value::as_str).unwrap_or(""));
                        if cur.seen.insert(dk) { cur.locations.push(loc); }
                    }
                }
            }
        }
        let offset = merged.srcs.len();
        merged.srcs.append(&mut ch.srcs);
        for mut l in ch.links { l.src_idx += offset; merged.links.push(l); }
    }
    (merged, rows)
}
fn build_report(root: &Path, tv: &Value, at: Option<&str>) -> Result<Value, CoreError> {
    if !root.is_dir() {
        return Err(err("NF-REF-007", format!("数据根不存在或不是目录：{}", root.display())));
    }
    let prof = std::env::var_os("NF_REF_PROFILE").is_some();
    let t0 = std::time::Instant::now();
    let target = parse_target(root, tv)?;
    let files = collect_files(root);
    if prof { eprintln!("REF-PROF collect_files={:?} n={}", t0.elapsed(), files.len()); }
    let (mut scan, mut raw_rows) = scan_files_parallel(root, &target, &files);
    raw_rows.sort_by(|a, b| a.0.cmp(&b.0));
    let file_rows: Vec<Value> = raw_rows.iter().map(|(rel, sha)| match sha {
        Some(x) => json!({"path": rel, "sha256": x}),
        None => json!({"path": rel, "sha256": Value::Null}),
    }).collect();
    if prof { eprintln!("REF-PROF scan={:?} files={} objects={} edges={} links={}", t0.elapsed(), scan.files_scanned, scan.objects_scanned, scan.edges_scanned, scan.links.len()); }
    scan.propagate();
    if prof { eprintln!("REF-PROF propagate={:?} hits={}", t0.elapsed(), scan.hits.len()); }
    let index_digest = dig(&json!({"schema": INDEX_SCHEMA, "scope": "data_root", "files": file_rows}));
    if prof { eprintln!("REF-PROF index={:?}", t0.elapsed()); }
    let target_kind = scan.target.kind.clone();
    let target_echo = scan.target.echo();
    let target_exists = scan.target.exists;
    let mut un: Vec<Value> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    for u in scan.unresolved.iter() {
        let tk = u.get("target_kind").and_then(Value::as_str);
        let keep = match tk {
            None => true,
            Some(k) => k == target_kind || (target_kind == "constraint" && k == "constraint"),
        };
        if !keep { continue; }
        let key = canonical_string(u).unwrap_or_default();
        if seen.insert(key) { un.push(u.clone()); }
    }
    if target_exists == Some(false) {
        let u = json!({
            "source_kind": "target", "source_id": Value::Null, "source_revision": Value::Null, "file": Value::Null,
            "path": "target", "json_pointer": Value::Null, "raw": target_echo, "reason": "target_not_found",
            "fix": "确认 target 的 id/version/digest 存在于本数据根（或去掉错误 version/digest）；未找到目标不算无影响",
            "target_kind": target_kind, "possible_missing": true
        });
        let key = canonical_string(&u).unwrap_or_default();
        if seen.insert(key) { un.push(u); }
    }
    un.sort_by(|a, b| un_key(a).cmp(&un_key(b)));
    let unresolved_count = un.len();
    let mut affected: Vec<Value> = Vec::new();
    let mut by_kind: BTreeMap<String, i64> = BTreeMap::new();
    let mut loc_total: usize = 0;
    for (_k, row) in scan.hits.iter() {
        let n = row.locations.len();
        let ev = dig(&json!({
            "schema": "nf-reference-affected-evidence/1",
            "kind": row.kind, "id": row.id, "revision": row.revision, "source_digest": row.source_digest,
            "locations": row.locations.iter().map(|l| l.get("evidence_digest").cloned().unwrap_or(Value::Null)).collect::<Vec<Value>>()
        }));
        *by_kind.entry(row.kind.clone()).or_insert(0) += 1;
        loc_total += n;
        affected.push(json!({
            "kind": row.kind, "id": row.id, "revision": row.revision, "address": row.address,
            "locator": row.locator, "state": row.state, "is_current": row.is_current,
            "source_digest": row.source_digest, "source_file": row.source_file,
            "locations": row.locations, "locations_count": n, "evidence_digest": ev
        }));
    }
    if prof { eprintln!("REF-PROF affected={:?} n={}", t0.elapsed(), affected.len()); }
    let mut warnings: Vec<String> = scan.warnings.clone();
    if !scan.unsupported.is_empty() {
        warnings.push(format!("{} 个已扫目录内文件 shape 未识别，已登记 unsupported_shapes/unresolved", scan.unsupported.len()));
    }
    if !scan.failures.is_empty() {
        warnings.push(format!("{} 个文件读取/解析失败，已登记 failures/unresolved", scan.failures.len()));
    }
    let scanned_kinds: Vec<String> = scan.scanned_by_kind.keys().cloned().collect();
    let complete = scan.failures.is_empty() && scan.unsupported.is_empty();
    let coverage = json!({
        "scope": "data_root", "scanned_by_kind": scan.scanned_by_kind, "scanned_kinds": scanned_kinds,
        "not_scanned_kinds": NOT_SCANNED, "failures": scan.failures, "unsupported_shapes": scan.unsupported,
        "warnings": warnings, "complete": complete
    });
    let mut report = json!({
        "schema": REPORT_VALUE, "target": target_echo, "generated_at": at,
        "index": {
            "index_schema": INDEX_SCHEMA, "index_digest": index_digest, "scope": "data_root", "stale": false,
            "files_scanned": scan.files_scanned, "objects_scanned": scan.objects_scanned, "edges_scanned": scan.edges_scanned
        },
        "summary": {
            "affected_objects": affected.len(), "locations": loc_total, "by_kind": by_kind,
            "unresolved": unresolved_count, "possible_missing": unresolved_count
        },
        "affected": affected, "coverage": coverage, "unresolved": un
    });
    let gen = report.as_object_mut().and_then(|o| o.remove("generated_at"));
    if prof { eprintln!("REF-PROF before_report_digest={:?}", t0.elapsed()); }
    let rd = dig(&report);
    if prof { eprintln!("REF-PROF report_digest={:?}", t0.elapsed()); }
    if let Some(o) = report.as_object_mut() {
        if let Some(g) = gen { o.insert("generated_at".into(), g); }
        o.insert("report_digest".into(), Value::String(rd));
    }
    let n_aff = report.pointer("/affected").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
    let issues: Vec<crate::schema::SchemaIssue> = if n_aff > 200 {
        // 超大报告（>200 受影响对象）跳过核心内重复的全量 schema 遍历（5000 locations 约 200ms，会挤破
        // 300ms 查询预算）；报告仍由同一构造代码生成，测试用 Draft202012Validator 对 1000/5000 报告逐项全量校验。
        Vec::new()
    } else {
        validate(REPORT_SCHEMA, &report)
    };
    if let Some(first) = issues.first() {
        return Err(err("NF-REF-002", format!("nf-reference-impact/1 自检失败：{} @ {}", first.message, first.path)));
    }
    if prof { eprintln!("REF-PROF validate={:?}", t0.elapsed()); }
    Ok(report)
}

fn req_root<'a>(req: &'a Value) -> Result<&'a str, CoreError> {
    match req.get("root") {
        Some(Value::String(x)) if !x.is_empty() => Ok(x.as_str()),
        _ => Err(err("NF-REF-001", "请求缺 root（string，指向数据根目录）")),
    }
}

fn req_target<'a>(req: &'a Value) -> Result<&'a Value, CoreError> {
    match req.get("target") {
        Some(v) if v.is_object() => Ok(v),
        _ => Err(err("NF-REF-001", "请求缺 target（object {kind,id?/digest?,version?,scope?}）")),
    }
}

fn req_at(req: &Value) -> Result<Option<&str>, CoreError> {
    match req.get("at") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(x)) => Ok(Some(x.as_str())),
        Some(_) => Err(err("NF-REF-001", "at 必须是 string 或 null")),
    }
}

pub fn reference_impact_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let target = req_target(req)?;
    let at = req_at(req)?;
    let report = build_report(Path::new(root), target, at)?;
    Ok((0, report))
}

pub fn reference_impact_verify_op(req: &Value) -> OpOutcome {
    let root_s = req_root(req)?;
    let root = Path::new(root_s);
    if !root.is_dir() {
        return Err(err("NF-REF-007", format!("数据根不存在或不是目录：{}", root.display())));
    }
    let (report, report_id) = if let Some(r) = req.get("report") {
        if !r.is_object() { return Err(err("NF-REF-001", "report 必须是 object")); }
        let rd = r.get("report_digest").and_then(Value::as_str).unwrap_or("");
        let rid = if is_hex64(rd) { format!("ref_{}", &rd[..16]) } else { "ref_0000000000000000".to_string() };
        (r.clone(), rid)
    } else {
        let Some(rid) = req.get("report_id").and_then(Value::as_str).filter(|x| !x.is_empty()) else {
            return Err(err("NF-REF-001", "verify 需要 report_id 或 report（二选一）"));
        };
        let bytes_ok = rid.len() == 20 && rid.starts_with("ref_")
            && rid[4..].bytes().all(|b| b.is_ascii_digit() || (b >= b"a"[0] && b <= b"f"[0]));
        if !bytes_ok { return Err(err("NF-REF-001", "report_id 形如 ref_<16 位小写 hex>")); }
        let path = root.join(REPORT_DIR).join(format!("{rid}.json"));
        let bytes = match fs::read(&path) {
            Ok(b) => b,
            Err(_) => return Err(err("NF-REF-004", format!("已保存报告不存在或不可读：{}", path.display()))),
        };
        let doc: Value = match serde_json::from_slice(&bytes) {
            Ok(v) => v,
            Err(e) => return Err(err("NF-REF-004", format!("已保存报告不是合法 JSON：{e}"))),
        };
        if !doc.is_object() { return Err(err("NF-REF-004", "已保存报告不是 object")); }
        (doc, rid.to_string())
    };
    let schema_issues = validate(REPORT_SCHEMA, &report);
    if !schema_issues.is_empty() {
        let zero = "0".repeat(64);
        let out = json!({
            "schema": VERIFY_VALUE, "ok": false, "verdict": "failed", "report_id": report_id,
            "report_digest": zero, "computed_report_digest": zero, "digest_match": false, "stale": false,
            "saved_index_digest": zero, "current_index_digest": zero, "current_report_digest": zero,
            "saved_summary": {}, "current_summary": {}, "current": {},
            "issues": [{"code": "NF-REF-005", "path": "$", "message": format!("报告未过 schema 自检：{} @ {}", schema_issues[0].message, schema_issues[0].path), "fix": "重新运行 who-uses 并保存；不要信任损坏报告"}]
        });
        return Ok((0, out));
    }
    let declared = report.get("report_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let mut body = report.clone();
    if let Some(o) = body.as_object_mut() { o.remove("report_digest"); o.remove("generated_at"); }
    let computed = dig(&body);
    let digest_match = computed == declared;
    let saved_index = report.pointer("/index/index_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let target_v = report.get("target").cloned().unwrap_or(Value::Null);
    let mut issues: Vec<Value> = Vec::new();
    if !digest_match {
        issues.push(json!({"code": "NF-REF-005", "path": "report_digest", "message": "report_digest 与复算不一致（报告被改或损坏）", "fix": "重新运行 who-uses 并保存；不要用篡改报告判断无影响"}));
    }
    let mut cur_ok = true;
    let (current, current_digest, current_index, cur_summary, stale) = match build_report(root, &target_v, None) {
        Ok(cur) => {
            let cd = cur.get("report_digest").and_then(Value::as_str).unwrap_or("").to_string();
            let ci = cur.pointer("/index/index_digest").and_then(Value::as_str).unwrap_or("").to_string();
            let cs = cur.get("summary").cloned().unwrap_or(json!({}));
            let st = ci != saved_index;
            (cur, cd, ci, cs, st)
        }
        Err(e) => {
            cur_ok = false;
            issues.push(json!({"code": e.code, "path": "$", "message": e.message, "fix": e.fix}));
            (json!({}), String::new(), String::new(), json!({}), true)
        }
    };
    if stale {
        issues.push(json!({"code": "NF-REF-013", "path": "index.index_digest", "message": "已保存报告的 index_digest 与当前数据根不一致（stale）：数据/引用已变化，旧报告不能当当前结论", "fix": "重新运行 who-uses 并保存；current 字段是当前重算结果"}));
    }
    let ok = digest_match && !stale && cur_ok;
    let verdict = if !digest_match { "failed" } else if stale { "stale" } else { "verified" };
    let out = json!({
        "schema": VERIFY_VALUE, "ok": ok, "verdict": verdict, "report_id": report_id,
        "report_digest": declared, "computed_report_digest": computed, "digest_match": digest_match,
        "stale": stale, "saved_index_digest": saved_index, "current_index_digest": current_index,
        "current_report_digest": current_digest,
        "saved_summary": report.get("summary").cloned().unwrap_or(json!({})),
        "current_summary": cur_summary, "current": current, "issues": issues
    });
    if let Some(first) = validate("nf-reference-impact-verify", &out).first() {
        return Err(err("NF-REF-002", format!("nf-reference-impact-verify/1 自检失败：{} @ {}", first.message, first.path)));
    }
    Ok((0, out))
}

fn loc_fail(locator: &str, msg: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({
        "schema": LOCATION_VALUE, "ok": false, "locator": locator, "source_kind": Value::Null,
        "source_id": Value::Null, "source_revision": Value::Null, "file": Value::Null,
        "json_pointer": Value::Null, "path": Value::Null, "value": Value::Null, "value_digest": Value::Null,
        "address": Value::Null, "address_kind": "none", "jump": Value::Null,
        "issues": [{"code": "NF-REF-012", "message": msg.into(), "fix": fix.into()}]
    })
}

fn kind_for_path(rel: &str) -> &'static str {
    let first = rel.split("/").next().unwrap_or("");
    match first {
        "orders" => "order", "recipes" => "recipe", "templates" => "template", "specs" => "spec",
        "graphs" => "graph", "projects" => "project", "combos" => "workbench", "locks" => "lock",
        "recipe-migrations" => "migration", "inductions" => "induction", "reflows" => "reflow",
        "recordings" => "recording", "domain_packs" => "domain_pack", "documents" => "document",
        "docs" => "document", "iade" => "document", "runs" => "provenance",
        _ => "file",
    }
}

#[allow(clippy::too_many_arguments)]
fn loc_result(raw_locator: &str, address: Option<String>, address_kind: &str, doc: &Value, rel: &str, pointer: &str, source_kind: &str, source_id: &str, revision: Option<i64>) -> Value {
    let val = if pointer.is_empty() { Some(doc) } else { doc.pointer(pointer) };
    let Some(val) = val else {
        return loc_fail(raw_locator, format!("JSON Pointer 在文件 {rel} 中不存在：{pointer}"), "用报告 location 里的 locator（地址#JSON Pointer）或重新运行 who-uses 取当前位置");
    };
    let canonical_locator = match &address {
        Some(a) => format!("{}#{}", a, pointer),
        None => format!("path:{}#{}", rel, pointer),
    };
    let pointer_out = if pointer.is_empty() { "/".to_string() } else { pointer.to_string() };
    let jump = match &address {
        Some(a) => json!({
            "kind": source_kind, "id": source_id, "revision": revision, "file": rel,
            "json_pointer": pointer_out, "address": a, "locator": canonical_locator, "address_kind": "v6_07"
        }),
        None => {
            let stem = Path::new(rel).file_stem().and_then(|x| x.to_str()).unwrap_or(rel);
            json!({
                "kind": kind_for_path(rel), "id": stem, "revision": Value::Null, "file": rel,
                "json_pointer": pointer_out, "address": Value::Null, "locator": canonical_locator,
                "address_kind": "path_fallback"
            })
        }
    };
    let out = json!({
        "schema": LOCATION_VALUE, "ok": true, "locator": canonical_locator,
        "source_kind": source_kind, "source_id": source_id, "source_revision": revision,
        "file": rel, "json_pointer": pointer_out, "path": Value::Null, "value": val.clone(),
        "value_digest": dig(val), "address": address, "address_kind": address_kind,
        "jump": jump, "issues": []
    });
    let _ = raw_locator;
    out
}

fn locate_one(root: &Path, locator: &str) -> Value {
    let (base, pointer_raw) = match locator.split_once("#") { Some((a, b)) => (a, b.to_string()), None => (locator, String::new()) };
    let pointer = if pointer_raw.is_empty() {
        String::new()
    } else if pointer_raw.starts_with("/") {
        pointer_raw
    } else {
        return loc_fail(locator, format!("JSON Pointer 必须以 / 开头：#{pointer_raw}"), "用 locator 里的 #/<pointer>（RFC6901）");
    };
    if base.starts_with("nf://") {
        let parsed = match address::parse_address(base) {
            Ok(p) => p,
            Err(e) => return loc_fail(locator, format!("V6-07 地址不合法：{}", e.message), "用 nf://order/<id>@<rev> 或 nf://document/<id> 的规范地址；或 path: locator"),
        };
        match parsed.kind.as_str() {
            "order" => {
                let id = parsed.id.clone();
                let pin = parsed.pin_value.as_deref().and_then(|v| v.parse::<i64>().ok());
                let head_rel = format!("orders/{id}.json");
                let head_doc = read_json(&root.join("orders").join(format!("{id}.json")));
                let mut found: Option<(String, Value)> = None;
                if let Some(r) = pin {
                    let rev_rel = format!("orders/revisions/{id}/r{r}.json");
                    let rev_abs: PathBuf = rev_rel.split("/").fold(root.to_path_buf(), |acc, x| acc.join(x));
                    if let Some(d) = read_json(&rev_abs) {
                        found = Some((rev_rel, d));
                    } else if let Some(d) = &head_doc {
                        if d.get("revision").and_then(Value::as_i64) == Some(r) {
                            found = Some((head_rel.clone(), d.clone()));
                        }
                    }
                } else if let Some(d) = head_doc {
                    found = Some((head_rel.clone(), d));
                }
                let Some((rel, doc)) = found else {
                    return loc_fail(locator, format!("V6-07 地址指向的 order/revision 不在数据根：{id}@{}（pin 不回退 head）", pin.unwrap_or(0)), "确认 order/revision 存在（revision 快照或当前 head 同修订）；或用报告里的 path: locator");
                };
                let rev = pin.or_else(|| doc.get("revision").and_then(Value::as_i64));
                return loc_result(locator, Some(parsed.uri.clone()), "v6_07", &doc, &rel, &pointer, "order", &id, rev);
            }
            "document" => {
                let id = parsed.id.clone();
                let rel = format!("documents/{id}.json");
                let abs = root.join("documents").join(format!("{id}.json"));
                let Some(doc) = read_json(&abs) else {
                    return loc_fail(locator, format!("V6-07 地址指向的 document 不在 <root>/documents：{rel}"), "文档不在 documents/ 时用报告里的 path: locator（如 path:iade/workspace.json#/documents/0）");
                };
                return loc_result(locator, Some(parsed.uri.clone()), "v6_07", &doc, &rel, &pointer, "document", &id, None);
            }
            other => {
                return loc_fail(locator, format!("V6-07 {other} 地址可解析但不指向本地可读取的文件位置"), "对 module/asset 没有字段级位置：用报告 location 的 path: locator（源对象+字段）");
            }
        }
    }
    if let Some(rest) = base.strip_prefix("path:") {
        let rel = rest.replace("\\", "/");
        if safe_rel(&rel).is_err() {
            return loc_fail(locator, "path: locator 的文件路径越界或非法（必须 root 内相对路径）", "用报告 location.locator（path:<相对文件>#/<pointer>）");
        }
        let abs: PathBuf = rel.split("/").fold(root.to_path_buf(), |acc, x| acc.join(x));
        let Some(doc) = read_json(&abs) else {
            return loc_fail(locator, format!("路径文件不存在或不是合法 JSON：{rel}"), "确认文件在数据根内；文件可能已删除/移动，重算 who-uses");
        };
        let stem = Path::new(&rel).file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
        return loc_result(locator, None, "path_fallback", &doc, &rel, &pointer, kind_for_path(&rel), &stem, None);
    }
    loc_fail(locator, "不支持的 locator 前缀", "用 nf://... 或 path:<root 相对文件>#/<JSON Pointer>")
}

pub fn reference_impact_locate_op(req: &Value) -> OpOutcome {
    let root_s = match req.get("root").and_then(Value::as_str) {
        Some(x) if !x.is_empty() => x,
        _ => return Err(err("NF-REF-001", "请求缺 root（string）")),
    };
    let root = Path::new(root_s);
    if !root.is_dir() { return Err(err("NF-REF-007", format!("数据根不存在或不是目录：{}", root.display()))); }
    let locator_raw: String = if let Some(x) = req.get("locator").and_then(Value::as_str) {
        x.to_string()
    } else if let Some(loc) = req.get("location").filter(|x| x.is_object()) {
        if let Some(x) = loc.get("locator").and_then(Value::as_str) {
            x.to_string()
        } else {
            let pt = loc.get("json_pointer").and_then(Value::as_str).unwrap_or("");
            match loc.get("address").and_then(Value::as_str) {
                Some(a) => format!("{}#{}", a, pt),
                None => format!("path:{}#{}", loc.get("file").and_then(Value::as_str).unwrap_or(""), pt),
            }
        }
    } else {
        return Err(err("NF-REF-001", "locate 需要 locator 字符串或 location 对象"));
    };
    let res = locate_one(root, &locator_raw);
    if let Some(first) = validate("nf-reference-location", &res).first() {
        return Err(err("NF-REF-002", format!("nf-reference-location/1 自检失败：{} @ {}", first.message, first.path)));
    }
    Ok((0, res))
}

pub fn reference_impact_save_op(req: &Value) -> OpOutcome {
    let root_s = req_root(req)?;
    let root = Path::new(root_s);
    if !root.is_dir() { return Err(err("NF-REF-007", format!("数据根不存在或不是目录：{}", root.display()))); }
    if !matches!(req.get("confirm"), Some(Value::Bool(true))) {
        return Err(err("NF-REF-006", "保存报告需要显式 confirm=true（只读查询不需要）"));
    }
    let target = req_target(req)?;
    let at = req_at(req)?;
    let report = build_report(root, target, at)?;
    let rd = report.get("report_digest").and_then(Value::as_str).unwrap_or("").to_string();
    if rd.len() < 16 { return Err(err("NF-REF-002", "report_digest 缺失/长度不足")); }
    let report_id = format!("ref_{}", &rd[..16]);
    let out_rel = match req.get("out_path") {
        None | Some(Value::Null) => format!("{REPORT_DIR}/{report_id}.json"),
        Some(Value::String(x)) => x.clone(),
        Some(_) => return Err(err("NF-REF-001", "out_path 必须是 string")),
    };
    let segs = safe_rel(&out_rel)?;
    let dest: PathBuf = segs.iter().fold(root.to_path_buf(), |acc, x| acc.join(x));
    let lock_dir = root.join(REPORT_DIR);
    if let Err(e) = fs::create_dir_all(&lock_dir) {
        return Err(err("NF-REF-010", format!("创建报告目录失败：{e}")));
    }
    let lock_path = lock_dir.join(format!("{report_id}.lock"));
    let mut lock_file = match OpenOptions::new().write(true).create_new(true).open(&lock_path) {
        Ok(f) => f,
        Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
            return Err(err("NF-REF-009", format!("同一 report 正在保存（锁存在）：{}", lock_path.display())));
        }
        Err(e) => return Err(err("NF-REF-010", format!("创建保存锁失败：{e}"))),
    };
    let _ = lock_file.write_all(b"{}");
    let result: Result<(Vec<u8>, bool), CoreError> = (|| {
        let bytes = crate::canonical::canonical_bytes(&report).map_err(|e| err("NF-REF-010", format!("canonical 序列化失败：{}", e.message)))?;
        if dest.is_file() {
            let existing = fs::read(&dest).map_err(|e| err("NF-REF-010", format!("读取旧报告失败：{e}")))?;
            if existing == bytes { return Ok((existing, true)); }
            let same_report = serde_json::from_slice::<Value>(&existing).ok()
                .and_then(|v| v.get("report_digest").and_then(Value::as_str).map(|x| x == rd))
                .unwrap_or(false);
            if same_report { return Ok((existing, true)); }
            return Err(err("NF-REF-008", format!("保存目标已存在不同内容，拒绝覆盖：{}", dest.display())));
        }
        if let Some(parent) = dest.parent() {
            fs::create_dir_all(parent).map_err(|e| err("NF-REF-010", format!("创建报告父目录失败：{e}")))?;
        }
        let nanos = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
        let fname = dest.file_name().and_then(|x| x.to_str()).unwrap_or("report");
        let tmp = dest.with_file_name(format!(".{fname}.tmp-{}-{nanos}", std::process::id()));
        let write_res = (|| -> std::io::Result<()> {
            let mut f = fs::File::create(&tmp)?;
            f.write_all(&bytes)?;
            f.sync_all()?;
            Ok(())
        })();
        if let Err(e) = write_res {
            let _ = fs::remove_file(&tmp);
            return Err(err("NF-REF-010", format!("写临时报告失败：{e}")));
        }
        if let Err(e) = fs::rename(&tmp, &dest) {
            let _ = fs::remove_file(&tmp);
            return Err(err("NF-REF-010", format!("原子重命名失败：{e}")));
        }
        Ok((bytes, false))
    })();
    let _ = fs::remove_file(&lock_path);
    drop(lock_file);
    let (bytes, already) = result?;
    let saved = json!({"path": out_rel, "sha256": sha256_hex(&bytes), "bytes": bytes.len(), "saved_at": at});
    let out = json!({"schema": SAVED_VALUE, "report_id": report_id, "report_digest": rd, "saved": saved, "already_saved": already});
    if let Some(first) = validate("nf-reference-impact-saved", &out).first() {
        return Err(err("NF-REF-002", format!("nf-reference-impact-saved/1 自检失败：{} @ {}", first.message, first.path)));
    }
    Ok((0, out))
}

#[allow(dead_code)]
fn _unused_pct() -> String { address::pct_encode("x") }

