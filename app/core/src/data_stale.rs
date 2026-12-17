//! V6-24 数据陈旧标记：nf-data-stale/1 — 输入数据变了、产物还没重算时逐项报 stale。
//!
//! - 依据只有可复算的 recorded/current digest：V6-23 computed node 的 dataset_digest 对 V6-22 槽位当前数据集；
//!   V6-22 output 记录 / V6-23 number-render manifest 的 recorded value_digest/computed_digest/dataset_digest 对当前节点。
//! - 状态：fresh(all deps match) / stale(any changed) / mixed(stale+fresh/unknown) / unknown(依赖无法确认，不冒充 fresh)。
//! - stale_items 带 kind/id/path/recorded/current digests/reason；旧稿仍可读（report 给出 recorded_value/display 与旧 output）。
//! - 显式 recompute（confirm + capability edit）：只重算 stale 的 computed node 与受影响输出；旧值/旧 trace/旧 report 保留；
//!   任一失败则整次回滚、保持 stale/blocked、无半写。ignore 只追加显式 ack，仍 stale 且不解除阻断。
//! - report_digest 覆盖 schema/target/datasets/items/summary/preflight（不含 generated_at/id/acks），可复算；
//!   id = "dst_" + report_digest[:16]。报告按 id 不可变地保存到 data-stale/reports/。
//! - 报告/列表/重算记录都在 core 实现：CLI/Studio/MCP 调同一 op → 同 report_digest/states/digests。

use crate::canonical::digest_value;
use crate::computed_number::{self, DatasetCtx};
use crate::dataset;
use crate::error::{registry as code_registry, CoreError};
use crate::ops::{opt_bool, opt_str, req_str, usage};
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const ERROR_CODES: [&str; 12] = [
    "NF-STALE-001", "NF-STALE-002", "NF-STALE-003", "NF-STALE-005", "NF-STALE-006",
    "NF-STALE-007", "NF-STALE-008", "NF-STALE-009", "NF-STALE-010", "NF-STALE-011",
    "NF-STALE-012", "NF-STALE-014",
];

const REPORT_SCHEMA: &str = "nf-data-stale";
const PREFLIGHT_SCHEMA: &str = "nf-data-stale-preflight";
const OPERATION_SCHEMA: &str = "nf-data-stale-operation";
const REPORT_VALUE: &str = "nf-data-stale/1";
const PREFLIGHT_VALUE: &str = "nf-data-stale-preflight/1";
const OPERATION_VALUE: &str = "nf-data-stale-operation/1";

const STALE_DIR: &str = "data-stale";
const HEADS_REL: &str = "data-stale/heads.json";
const IGNORES_REL: &str = "data-stale/ignores.json";
const REPORTS_DIR: &str = "data-stale/reports";
const RECOMPUTES_DIR: &str = "data-stale/recomputes";
const NODE_DIR: &str = "computed-numbers";
const OUTPUT_DIR: &str = "dataset-outputs";
const SLOT_DIR: &str = "dataset-slots";
const BINDING_DIR: &str = "dataset-bindings";

// ============================================================ errors / small helpers

fn stale_err(code: &str, path: impl Into<String>, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg).at(path)
}

fn code_fix(code: &str) -> String {
    code_registry()
        .get(code)
        .map(|m| m.fix.clone())
        .unwrap_or_else(|| "按 V6-24 数据陈旧标记契约修正（app/docs/CONTRACT.md §5.35）".to_string())
}

fn issue_value(code: &str, path: &str, message: &str) -> Value {
    json!({"code": code, "path": path, "message": message, "fix": code_fix(code), "severity": "error"})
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

fn read_json_file(p: &Path) -> Option<Value> {
    let bytes = fs::read(p).ok()?;
    serde_json::from_slice::<Value>(&bytes).ok()
}

fn skip_ws(b: &[u8], i: &mut usize) {
    while *i < b.len() && matches!(b[*i], b' ' | b'\t' | b'\r' | b'\n') {
        *i += 1;
    }
}

fn skip_json_string(b: &[u8], i: &mut usize) -> bool {
    // b[*i] == '"'
    *i += 1;
    while *i < b.len() {
        match b[*i] {
            b'\\' => *i += 2,
            b'"' => {
                *i += 1;
                return true;
            }
            _ => *i += 1,
        }
    }
    false
}

fn skip_json_value(b: &[u8], i: &mut usize) -> bool {
    skip_ws(b, i);
    if *i >= b.len() {
        return false;
    }
    match b[*i] {
        b'"' => skip_json_string(b, i),
        b'{' | b'[' => {
            let mut depth = 0i32;
            while *i < b.len() {
                match b[*i] {
                    b'"' => {
                        if !skip_json_string(b, i) {
                            return false;
                        }
                        continue;
                    }
                    b'{' | b'[' => depth += 1,
                    b'}' | b']' => {
                        depth -= 1;
                        if depth == 0 {
                            *i += 1;
                            return true;
                        }
                    }
                    _ => {}
                }
                *i += 1;
            }
            false
        }
        _ => {
            while *i < b.len() && !matches!(b[*i], b',' | b'}' | b']' | b' ' | b'\t' | b'\r' | b'\n') {
                *i += 1;
            }
            true
        }
    }
}

/// 热点 lite 节点读取：只解码 stale 检测/报告所需的顶层字段（id/schema/slot/dataset_digest/value_digest/
/// computed_digest/name/result），跳过 formula/dependencies/history 等大块。任何非预期格式（非对象、键含转义、
/// 缺 schema/id、值不可解析）→ None，由调用方回退到完整 serde_json 解析；语义与完整解析一致。
/// 完整节点仅在节点 stale 需要重新求值/重算时再从盘上读（见 build_report / stale_recompute_op）。
fn read_node_lite(p: &Path) -> Option<Value> {
    // 小文件一次 read 进栈缓冲（避开 fs::read 的 metadata 取大小 + 按 size 分配额外开销）。
    use std::io::Read;
    let mut f = fs::File::open(p).ok()?;
    let mut bytes: Vec<u8> = Vec::with_capacity(2048);
    let mut tmp = [0u8; 8192];
    loop {
        match f.read(&mut tmp) {
            Ok(0) => break,
            Ok(n) => {
                bytes.extend_from_slice(&tmp[..n]);
                if bytes.len() > 16 * 1024 * 1024 {
                    return None;
                }
            }
            Err(_) => return None,
        }
    }
    let b = bytes.as_slice();
    let mut i = 0usize;
    skip_ws(b, &mut i);
    if i >= b.len() || b[i] != b'{' {
        return None;
    }
    i += 1;
    let mut out = serde_json::Map::new();
    loop {
        skip_ws(b, &mut i);
        if i >= b.len() {
            return None;
        }
        if b[i] == b'}' {
            break;
        }
        if b[i] == b',' {
            i += 1;
            continue;
        }
        if b[i] != b'"' {
            return None;
        }
        let ks = i;
        if !skip_json_string(b, &mut i) {
            return None;
        }
        let key_bytes = &b[ks + 1..i - 1];
        if key_bytes.contains(&b'\\') {
            return None;
        }
        let key = std::str::from_utf8(key_bytes).ok()?;
        skip_ws(b, &mut i);
        if i >= b.len() || b[i] != b':' {
            return None;
        }
        i += 1;
        skip_ws(b, &mut i);
        let needed = matches!(
            key,
            "schema" | "id" | "slot" | "dataset_digest" | "value_digest" | "computed_digest" | "name" | "result"
        );
        let vs = i;
        if !skip_json_value(b, &mut i) {
            return None;
        }
        if needed {
            let v: Value = serde_json::from_slice(&b[vs..i]).ok()?;
            out.insert(key.to_string(), v);
        }
    }
    if out.get("schema").and_then(Value::as_str) != Some("nf-computed-number/1") {
        return None;
    }
    if !out.get("id").map(|v| v.is_string()).unwrap_or(false) {
        return None;
    }
    Some(Value::Object(out))
}

fn read_node_for_map(p: &Path, lite: bool) -> Option<Value> {
    if lite {
        if let Some(v) = read_node_lite(p) {
            return Some(v);
        }
    }
    read_json_file(p)
}

fn write_text_atomic(p: &Path, text: &str, path_label: &str) -> Result<(), CoreError> {
    let parent = p.parent().unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent).map_err(|e| {
        stale_err("NF-STALE-012", path_label, format!("创建目录失败：{}（{e}）", parent.display())).with_exit(3)
    })?;
    let tmp = parent.join(format!(
        ".{}.tmp-{}-{}",
        p.file_name().and_then(|x| x.to_str()).unwrap_or("write"),
        std::process::id(),
        SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0)
    ));
    fs::write(&tmp, text.as_bytes()).map_err(|e| {
        stale_err("NF-STALE-012", path_label, format!("写临时文件失败：{}（{e}）", tmp.display())).with_exit(3)
    })?;
    fs::rename(&tmp, p).map_err(|e| {
        let _ = fs::remove_file(&tmp);
        stale_err("NF-STALE-012", path_label, format!("落盘改名失败：{}（{e}）", p.display())).with_exit(3)
    })?;
    Ok(())
}

fn sorted_json_files(dir: &Path) -> Vec<PathBuf> {
    let mut out: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(dir) {
        for e in rd.flatten() {
            // 用 DirEntry::file_type（Windows 上走目录枚举缓存，不再逐文件 stat）：1000 文件目录明显更快。
            let is_file = e.file_type().map(|t| t.is_file()).unwrap_or(false);
            let p = e.path();
            if is_file && p.extension().and_then(|x| x.to_str()) == Some("json") {
                out.push(p);
            }
        }
    }
    out.sort();
    out
}

fn root_of(req: &Value) -> Result<PathBuf, CoreError> {
    let s = req_str(req, "root")?;
    if s.trim().is_empty() {
        return Err(usage("root 不能为空"));
    }
    Ok(PathBuf::from(s.replace('\\', "/")))
}

fn require_root_dir(root: &Path) -> Result<(), CoreError> {
    if !root.is_dir() {
        return Err(stale_err("NF-STALE-011", "$.root", format!("数据根不存在或不是目录：{}", root.display())).with_exit(3));
    }
    Ok(())
}

fn require_confirm(req: &Value) -> Result<(), CoreError> {
    if !opt_bool(req, "confirm")? {
        return Err(stale_err(
            "NF-STALE-003",
            "$.confirm",
            "写操作需显式确认（CLI --confirm / MCP params._meta.consent=true）；无确认零副作用",
        )
        .with_exit(2));
    }
    Ok(())
}

fn ensure_schema(name: &str, value: &Value) -> Result<(), CoreError> {
    if let Some(first) = validate(name, value).first() {
        return Err(stale_err(
            "NF-STALE-002",
            first.path.clone(),
            format!("内部结果未过 {name} schema：{}（path={}）", first.message, first.path),
        )
        .with_exit(3));
    }
    Ok(())
}

fn rel_norm(root: &Path, p: &Path) -> String {
    match p.strip_prefix(root) {
        Ok(x) => x.to_string_lossy().replace('\\', "/"),
        Err(_) => p.to_string_lossy().replace('\\', "/"),
    }
}

fn digest_or_null(s: Option<&str>) -> Value {
    match s {
        Some(x) if !x.is_empty() => json!(x),
        _ => Value::Null,
    }
}

fn digest_json(v: &Value) -> String {
    digest_value(v).unwrap_or_default()
}

fn valid_report_id(s: &str) -> bool {
    let b = s.as_bytes();
    b.len() == 20 && s.starts_with("dst_") && b[4..].iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit())
}

// ============================================================ heads / ignores

fn read_heads(root: &Path) -> Value {
    match read_json_file(&root.join(HEADS_REL)) {
        Some(v) if v.is_object() => v,
        _ => json!({"schema": "nf-data-stale-heads/1", "render_docs": {}, "slot_outputs": {}}),
    }
}

fn write_heads(root: &Path, heads: &Value) -> Result<(), CoreError> {
    let text = serde_json::to_string(heads).map_err(|e| stale_err("NF-STALE-012", "$.heads", e.to_string()))?;
    write_text_atomic(&root.join(HEADS_REL), &text, "$.heads")
}

/// V6-22 dataset-output-save 成功后登记该槽位当前 output head（不影响输出记录本身；幂等）。
pub(crate) fn register_slot_output_head(root: &Path, slot: &str, output_digest: &str) {
    let mut heads = read_heads(root);
    let cur = heads
        .get("slot_outputs")
        .and_then(|v| v.get(slot))
        .and_then(|v| v.get("output_digest"))
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    if cur == output_digest {
        return;
    }
    let Some(obj) = heads.as_object_mut() else { return };
    if !obj.get("slot_outputs").map(|v| v.is_object()).unwrap_or(false) {
        obj.insert("slot_outputs".to_string(), json!({}));
    }
    if let Some(so) = obj.get_mut("slot_outputs").and_then(|x| x.as_object_mut()) {
        so.insert(slot.to_string(), json!({"output_digest": output_digest}));
    }
    let _ = write_heads(root, &heads);
}

/// V6-23 number-render 写出 manifest 后登记输出文档 head（只登记落在数据根内的 out_dir；幂等）。
pub(crate) fn register_render_head(root: &Path, out_dir: &Path, title: &str) {
    let root_abs = fs::canonicalize(root).unwrap_or_else(|_| root.to_path_buf());
    let out_abs = if out_dir.is_absolute() { out_dir.to_path_buf() } else { root.join(out_dir) };
    let out_abs = fs::canonicalize(&out_abs).unwrap_or(out_abs);
    let Ok(rel) = out_abs.strip_prefix(&root_abs) else { return };
    let rel_dir = rel.to_string_lossy().replace('\\', "/");
    let manifest_rel = if rel_dir.is_empty() { "manifest.json".to_string() } else { format!("{rel_dir}/manifest.json") };
    let seed = json!({"schema": "nf-data-stale-doc-id/1", "kind": "number_render", "out_dir": rel_dir, "title": title});
    let d = digest_json(&seed);
    if d.len() < 16 {
        return;
    }
    let doc_id = format!("doc_{}", &d[..16]);
    let mut heads = read_heads(root);
    let Some(obj) = heads.as_object_mut() else { return };
    if !obj.get("render_docs").map(|v| v.is_object()).unwrap_or(false) {
        obj.insert("render_docs".to_string(), json!({}));
    }
    let entry = json!({"manifest": manifest_rel, "out_dir": rel_dir, "title": title});
    let changed = obj
        .get("render_docs")
        .and_then(|v| v.get(&doc_id))
        .map(|old| old != &entry)
        .unwrap_or(true);
    if !changed {
        return;
    }
    if let Some(rd) = obj.get_mut("render_docs").and_then(|x| x.as_object_mut()) {
        rd.insert(doc_id, entry);
    }
    let _ = write_heads(root, &heads);
}

fn load_ignores(root: &Path) -> Vec<Value> {
    read_json_file(&root.join(IGNORES_REL))
        .and_then(|v| v.as_array().cloned())
        .unwrap_or_default()
}

fn acks_for(root: &Path, report_digest: &str) -> Vec<Value> {
    load_ignores(root)
        .into_iter()
        .filter(|a| a["report_digest"].as_str() == Some(report_digest))
        .collect()
}

// ============================================================ slot / nodes / outputs

fn slot_now(root: &Path, slot: &str) -> (Option<String>, Option<String>) {
    let p = root.join(SLOT_DIR).join(format!("{slot}.json"));
    let doc = read_json_file(&p);
    match doc {
        Some(d) if d.get("schema").and_then(Value::as_str) == Some("nf-dataset-slot/1") => {
            let did = d.get("dataset_id").and_then(Value::as_str).filter(|s| !s.is_empty()).map(str::to_string);
            let dd = d.get("dataset_digest").and_then(Value::as_str).filter(|s| !s.is_empty()).map(str::to_string);
            (did, dd)
        }
        _ => (None, None),
    }
}

fn load_slot_map(root: &Path) -> BTreeMap<String, (Option<String>, Option<String>)> {
    let mut map: BTreeMap<String, (Option<String>, Option<String>)> = BTreeMap::new();
    for p in sorted_json_files(&root.join(SLOT_DIR)) {
        let Some(d) = read_json_file(&p) else { continue };
        if d.get("schema").and_then(Value::as_str) != Some("nf-dataset-slot/1") {
            continue;
        }
        let slot = d
            .get("id")
            .and_then(Value::as_str)
            .map(str::to_string)
            .or_else(|| p.file_stem().and_then(|x| x.to_str()).map(str::to_string))
            .unwrap_or_default();
        let did = d.get("dataset_id").and_then(Value::as_str).filter(|s| !s.is_empty()).map(str::to_string);
        let dd = d.get("dataset_digest").and_then(Value::as_str).filter(|s| !s.is_empty()).map(str::to_string);
        map.insert(slot, (did, dd));
    }
    map
}

fn node_value_id(d: &Value) -> Option<String> {
    if d.get("schema").and_then(Value::as_str) != Some("nf-computed-number/1") {
        return None;
    }
    d.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()).map(str::to_string)
}

/// 读 computed-numbers/*.json；大目录用 scoped 线程并行读+解析（只读、结果仍按 id 排序进 BTreeMap，确定性不变）。
fn load_nodes_map(root: &Path) -> BTreeMap<String, Value> {
    let lite = std::env::var_os("NF_STALE_LITE").map(|v| v != "0").unwrap_or(true);
    let files = sorted_json_files(&root.join(NODE_DIR));
    let n = files.len();
    let mut out: BTreeMap<String, Value> = BTreeMap::new();
    if n == 0 {
        return out;
    }
    let threads = std::thread::available_parallelism().map(|x| x.get()).unwrap_or(4).clamp(1, 16);
    if n < 16 || threads <= 1 {
        for p in &files {
            if let Some(d) = read_node_for_map(p, lite) {
                if let Some(id) = node_value_id(&d) {
                    out.insert(id, d);
                }
            }
        }
        return out;
    }
    let per_thread: Vec<Vec<(String, Value)>> = std::thread::scope(|scope| {
        let mut handles = Vec::new();
        for t in 0..threads {
            let files_ref = &files;
            handles.push(scope.spawn(move || {
                let mut local: Vec<(String, Value)> = Vec::new();
                let mut idx = t;
                while idx < n {
                    if let Some(d) = read_node_for_map(&files_ref[idx], lite) {
                        if let Some(id) = node_value_id(&d) {
                            local.push((id, d));
                        }
                    }
                    idx += threads;
                }
                local
            }));
        }
        handles.into_iter().filter_map(|h| h.join().ok()).collect()
    });
    for chunk in per_thread {
        for (id, d) in chunk {
            out.insert(id, d);
        }
    }
    out
}

fn resolve_outputs(root: &Path, req: &Value) -> Result<Vec<String>, CoreError> {
    let Some(v) = req.get("outputs") else { return Ok(Vec::new()) };
    if v.is_null() {
        return Ok(Vec::new());
    }
    let arr = v.as_array().ok_or_else(|| stale_err("NF-STALE-001", "$.outputs", "outputs 必须是字符串数组（manifest 路径或目录，须在数据根内）"))?;
    let root_abs = fs::canonicalize(root).unwrap_or_else(|_| root.to_path_buf());
    let mut out: BTreeSet<String> = BTreeSet::new();
    for (i, item) in arr.iter().enumerate() {
        let s = item
            .as_str()
            .ok_or_else(|| stale_err("NF-STALE-001", format!("$.outputs[{i}]"), "outputs 项必须是字符串"))?;
        if s.trim().is_empty() {
            return Err(stale_err("NF-STALE-001", format!("$.outputs[{i}]"), "outputs 项不能为空"));
        }
        let norm = s.replace('\\', "/");
        let p0 = PathBuf::from(&norm);
        let mut p = if p0.is_absolute() { p0 } else { root.join(&p0) };
        if p.is_dir() {
            p = p.join("manifest.json");
        }
        if !p.is_file() {
            return Err(stale_err("NF-STALE-014", format!("$.outputs[{i}]"), format!("输出 manifest 不存在：{s}")));
        }
        let abs = fs::canonicalize(&p)
            .map_err(|e| stale_err("NF-STALE-014", format!("$.outputs[{i}]"), format!("输出路径不可读：{s}（{e}）")))?;
        let rel = abs
            .strip_prefix(&root_abs)
            .map_err(|_| stale_err("NF-STALE-008", format!("$.outputs[{i}]"), "outputs 路径越出数据根（拒绝读取根外文件）").with_exit(3))?;
        out.insert(rel.to_string_lossy().replace('\\', "/"));
    }
    Ok(out.into_iter().collect())
}

/// 文档依赖摘要：computed 条目 + 绑定渲染值（仅 number-render manifest 使用）。
fn dep_digest(entries: &[Value]) -> String {
    digest_value(&json!({"schema": "nf-data-stale-document-digest/1", "entries": entries})).unwrap_or_default()
}

fn compute_report_digest(report: &Value) -> String {
    let mut body = report.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("id");
        o.remove("generated_at");
        o.remove("report_digest");
        o.remove("acks");
    }
    crate::canonical::sha256_hex(crate::canonical::canonical_string_fast_allow_float(&body).as_bytes())
}

// ============================================================ build report

fn build_report(root: &Path, outputs: &[String], generated_at: &str) -> Result<Value, CoreError> {
    let mut items: Vec<Value> = Vec::new();
    let heads = read_heads(root);
    let slot_now_map = load_slot_map(root);
    let nodes_by_id = load_nodes_map(root);

    // --- 1) 当前 computed-number 节点
    let mut eval_results: BTreeMap<String, Result<(String, String), (String, String, String, String)>> = BTreeMap::new();
    let mut eval_groups: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for (nid, node) in &nodes_by_id {
        let slot = node["slot"].as_str().unwrap_or("");
        let Some((Some(dsid), Some(cur_ds))) = slot_now_map.get(slot) else { continue };
        if node["dataset_digest"].as_str() == Some(cur_ds.as_str()) {
            continue;
        }
        eval_groups.entry(dsid.clone()).or_default().push(nid.clone());
    }
    for (dsid, nids) in &eval_groups {
        match computed_number::load_ctx(root, dsid) {
            Ok(ctx) => {
                for nid in nids {
                    // lite map 只用于摘要/报告；真正 stale 求值需要完整节点（formula/history/precision/...）。
                    let Some(node) = read_json_file(&root.join(NODE_DIR).join(format!("{nid}.json"))) else {
                        eval_results.insert(nid.clone(), Err((
                            "NF-CALC-012".to_string(), "$.id".to_string(),
                            format!("节点文件不可读：{nid}"), "检查 computed-numbers/<id>.json 是否仍存在且为合法 JSON".to_string(),
                        )));
                        continue;
                    };
                    let r = computed_number::evaluate_node_for_ctx(&ctx, &node)
                        .map(|(n, _)| (n["value_digest"].as_str().unwrap_or("").to_string(), n["computed_digest"].as_str().unwrap_or("").to_string()))
                        .map_err(|e| (e.code.clone(), e.path.clone().unwrap_or_else(|| "$.formula".to_string()), e.message.clone(), e.fix.clone()));
                    eval_results.insert(nid.clone(), r);
                }
            }
            Err(e) => {
                let t = (e.code.clone(), e.path.clone().unwrap_or_else(|| "$.dataset_id".to_string()), e.message.clone(), e.fix.clone());
                for nid in nids {
                    eval_results.insert(nid.clone(), Err(t.clone()));
                }
            }
        }
    }

    for (nid, doc) in &nodes_by_id {
        let slot = doc["slot"].as_str().unwrap_or("").to_string();
        let rec_ds = doc["dataset_digest"].as_str().filter(|s| !s.is_empty()).map(str::to_string);
        let cur_ds = slot_now_map.get(&slot).and_then(|(_, d)| d.clone());
        let rec_vd = doc["value_digest"].as_str().filter(|s| !s.is_empty()).map(str::to_string);
        let rec_cd = doc["computed_digest"].as_str().filter(|s| !s.is_empty()).map(str::to_string);
        let mut current_digest: Option<String> = None;
        let mut current_cd: Option<String> = None;
        let mut current_error: Value = Value::Null;
        let (state, reason) = match (&rec_ds, &cur_ds) {
            (Some(rd), Some(cd)) if rd == cd => {
                current_digest = rec_vd.clone();
                current_cd = rec_cd.clone();
                ("fresh", "dataset_digest_match")
            }
            (Some(_), Some(_)) => {
                match eval_results.get(nid) {
                    Some(Ok((vd, cdg))) => {
                        current_digest = Some(vd.clone());
                        current_cd = Some(cdg.clone());
                    }
                    Some(Err((code, path, msg, fix))) => {
                        current_error = json!({"code": code, "path": path, "message": msg, "fix": fix});
                    }
                    None => {}
                }
                ("stale", "dataset_digest_changed")
            }
            (Some(_), None) => ("unknown", "dataset_unresolved"),
            (None, _) => ("unknown", "dependency_missing"),
        };
        let source = format!("{NODE_DIR}/{nid}.json");
        let mut m = serde_json::Map::with_capacity(26);
        m.insert("kind".to_string(), Value::String("computed_number".to_string()));
        m.insert("id".to_string(), Value::String(nid.clone()));
        m.insert("path".to_string(), Value::String(source.clone()));
        m.insert("source".to_string(), Value::String(source));
        m.insert("source_kind".to_string(), Value::String("node".to_string()));
        m.insert("state".to_string(), Value::String(state.to_string()));
        m.insert("stale".to_string(), Value::Bool(state == "stale"));
        m.insert("reason".to_string(), Value::String(reason.to_string()));
        m.insert("recorded_digest".to_string(), digest_or_null(rec_vd.as_deref()));
        m.insert("current_digest".to_string(), digest_or_null(current_digest.as_deref()));
        m.insert("recorded_dataset_digest".to_string(), digest_or_null(rec_ds.as_deref()));
        m.insert("current_dataset_digest".to_string(), digest_or_null(cur_ds.as_deref()));
        m.insert("value_digest".to_string(), digest_or_null(rec_vd.as_deref()));
        m.insert("slot".to_string(), if slot.is_empty() { Value::Null } else { Value::String(slot) });
        m.insert("node_id".to_string(), Value::String(nid.clone()));
        m.insert("name".to_string(), doc.get("name").cloned().unwrap_or(Value::Null));
        m.insert("recorded_value".to_string(), doc["result"]["value"].clone());
        m.insert("recorded_display".to_string(), doc["result"]["display"].clone());
        m.insert("recorded_computed_digest".to_string(), digest_or_null(rec_cd.as_deref()));
        m.insert("current_computed_digest".to_string(), digest_or_null(current_cd.as_deref()));
        m.insert("recorded_output_digest".to_string(), Value::Null);
        m.insert("document_id".to_string(), Value::Null);
        m.insert("target_ref".to_string(), Value::Null);
        m.insert("current_error".to_string(), current_error);
        items.push(Value::Object(m));
    }

    // --- 2) V6-22 dataset outputs（每槽位当前 head：heads.slot_outputs 或无 head 时最新 created_at/output_digest）
    let mut by_slot: BTreeMap<String, Vec<Value>> = BTreeMap::new();
    for p in sorted_json_files(&root.join(OUTPUT_DIR)) {
        let Some(doc) = read_json_file(&p) else { continue };
        if doc.get("schema").and_then(Value::as_str) != Some("nf-dataset-output/1") {
            continue;
        }
        let slot = doc["slot"].as_str().unwrap_or("").to_string();
        by_slot.entry(slot).or_default().push(doc);
    }
    for (slot, recs) in &by_slot {
        let head_od = heads
            .get("slot_outputs")
            .and_then(|v| v.get(slot))
            .and_then(|v| v.get("output_digest"))
            .and_then(Value::as_str);
        let chosen: Option<&Value> = head_od
            .and_then(|od| recs.iter().find(|r| r["output_digest"].as_str() == Some(od)))
            .or_else(|| {
                recs.iter().max_by(|a, b| {
                    let ka = (a["created_at"].as_str().unwrap_or(""), a["output_digest"].as_str().unwrap_or(""));
                    let kb = (b["created_at"].as_str().unwrap_or(""), b["output_digest"].as_str().unwrap_or(""));
                    ka.cmp(&kb)
                })
            });
        let Some(rec) = chosen else { continue };
        let od = rec["output_digest"].as_str().unwrap_or("").to_string();
        if od.is_empty() {
            continue;
        }
        let rec_ds = rec
            .get("dataset")
            .and_then(|d| d.get("dataset_digest"))
            .and_then(Value::as_str)
            .or_else(|| rec.get("provenance").and_then(|d| d.get("dataset_digest")).and_then(Value::as_str))
            .map(str::to_string);
        let (_, cur_ds) = slot_now_map.get(slot).cloned().unwrap_or((None, None));
        let mut doc_state = "fresh";
        let mut doc_reason = "dataset_digest_match".to_string();
        if rec_ds.is_none() || cur_ds.is_none() {
            doc_state = "unknown";
            doc_reason = "dataset_unresolved".to_string();
        } else if rec_ds != cur_ds {
            doc_state = "stale";
            doc_reason = "dataset_digest_changed".to_string();
        } else {
            for b in rec["bindings"].as_array().cloned().unwrap_or_default() {
                let bid = b["id"].as_str().unwrap_or("");
                let rec_bd = b["binding_digest"].as_str().unwrap_or("");
                match read_json_file(&root.join(BINDING_DIR).join(format!("{bid}.json"))) {
                    Some(bd) => {
                        if bd["binding_digest"].as_str().unwrap_or("") != rec_bd {
                            doc_state = "stale";
                            doc_reason = "binding_digest_changed".to_string();
                            break;
                        }
                    }
                    None => {
                        doc_state = "unknown";
                        doc_reason = "binding_unresolved".to_string();
                        break;
                    }
                }
            }
            if doc_state == "fresh" {
                for ce in rec["computed"].as_array().cloned().unwrap_or_default() {
                    let nid = ce["id"].as_str().unwrap_or("");
                    match nodes_by_id.get(nid) {
                        None => {
                            doc_state = "unknown";
                            doc_reason = "node_missing".to_string();
                            break;
                        }
                        Some(node) => {
                            if node["slot"].as_str() != Some(slot.as_str()) {
                                doc_state = "unknown";
                                doc_reason = "slot_mismatch".to_string();
                                break;
                            }
                            let nds = node["dataset_digest"].as_str().unwrap_or("");
                            if ce["dataset_digest"].as_str() != Some(nds) || Some(nds) != cur_ds.as_deref() {
                                doc_state = "stale";
                                doc_reason = "dataset_digest_changed".to_string();
                                break;
                            }
                            if ce["value_digest"].as_str() != node["value_digest"].as_str() {
                                doc_state = "stale";
                                doc_reason = "value_digest_changed".to_string();
                                break;
                            }
                            if ce["computed_digest"].as_str() != node["computed_digest"].as_str() {
                                doc_state = "stale";
                                doc_reason = "computed_digest_changed".to_string();
                                break;
                            }
                        }
                    }
                }
            }
        }
        // 当前输出摘要（仅 stale 时需要：按当前 dataset 重装配，读取但不落盘）
        let mut doc_cur_digest: Option<String> = None;
        let mut doc_cur_error: Value = Value::Null;
        let mut rv_opt: Option<Value> = None;
        if doc_state == "fresh" {
            doc_cur_digest = Some(od.clone());
        } else if doc_state == "stale" {
            let ids: Vec<String> = rec["bindings"]
                .as_array()
                .cloned()
                .unwrap_or_default()
                .iter()
                .filter_map(|b| b["id"].as_str().map(str::to_string))
                .collect();
            match dataset::reassemble_value(root, slot, None, Some(ids.as_slice()), None) {
                Ok(rv) => {
                    if rv["ok"].as_bool() == Some(true) {
                        doc_cur_digest = rv["output_digest"].as_str().map(|s| s.to_string());
                    } else {
                        doc_cur_error = rv["issues"].as_array().and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
                        if !doc_cur_error.is_object() {
                            doc_cur_error = Value::Null;
                        }
                    }
                    rv_opt = Some(rv);
                }
                Err(e) => {
                    doc_cur_error = json!({"code": e.code, "path": e.path.clone().unwrap_or_else(|| "$.slot".to_string()), "message": e.message, "fix": e.fix});
                }
            }
        }
        let source = format!("{OUTPUT_DIR}/{od}.json");
        items.push(json!({
            "kind": "document", "id": od, "path": source, "source": source,
            "source_kind": "dataset_output", "document_id": od,
            "state": doc_state, "stale": doc_state == "stale", "reason": doc_reason,
            "recorded_digest": digest_or_null(Some(od.as_str())),
            "current_digest": digest_or_null(doc_cur_digest.as_deref()),
            "recorded_dataset_digest": digest_or_null(rec_ds.as_deref()),
            "current_dataset_digest": digest_or_null(cur_ds.as_deref()),
            "value_digest": Value::Null, "slot": slot,
            "node_id": Value::Null, "name": Value::Null,
            "recorded_value": Value::Null, "recorded_display": Value::Null,
            "recorded_computed_digest": Value::Null, "current_computed_digest": Value::Null,
            "recorded_output_digest": digest_or_null(Some(od.as_str())),
            "target_ref": Value::Null, "current_error": doc_cur_error,
        }));
        // 2a) 表格/卡片/段落（rendered 绑定结果）——同一输出 dataset digest 的实际影响面
        let rendered = rec["rendered"].clone();
        let cur_rendered: Option<Value> = rv_opt
            .as_ref()
            .filter(|rv| rv["ok"].as_bool() == Some(true))
            .map(|rv| rv["rendered"].clone());
        for b in rec["bindings"].as_array().cloned().unwrap_or_default() {
            let bid = b["id"].as_str().unwrap_or("").to_string();
            let tk = b["target"]["kind"].as_str().unwrap_or("");
            let tref = b["target"]["ref"].as_str().unwrap_or("").to_string();
            let kind = match tk {
                "table" => "table",
                "chart" => "card",
                _ => "paragraph",
            };
            let path = if tref.is_empty() { format!("bindings.{bid}") } else { tref.clone() };
            let rec_val = rendered.get(&tref).cloned().unwrap_or(Value::Null);
            let rec_digest = digest_json(&rec_val);
            let cur_digest = if doc_state == "fresh" {
                Some(rec_digest.clone())
            } else {
                cur_rendered
                    .as_ref()
                    .map(|cr| digest_json(&cr.get(&tref).cloned().unwrap_or(Value::Null)))
            };
            let (st, rs) = if doc_state == "stale" {
                ("stale", doc_reason.clone())
            } else if doc_state == "unknown" {
                ("unknown", doc_reason.clone())
            } else {
                ("fresh", "value_digest_match".to_string())
            };
            items.push(json!({
                "kind": kind, "id": format!("{od}:{bid}"), "path": path,
                "source": source, "source_kind": "dataset_output", "document_id": od,
                "state": st, "stale": st == "stale", "reason": rs,
                "recorded_digest": rec_digest, "current_digest": digest_or_null(cur_digest.as_deref()),
                "recorded_dataset_digest": digest_or_null(rec_ds.as_deref()),
                "current_dataset_digest": digest_or_null(cur_ds.as_deref()),
                "value_digest": Value::Null, "slot": slot,
                "node_id": Value::Null, "name": Value::Null,
                "recorded_value": Value::Null, "recorded_display": Value::Null,
                "recorded_computed_digest": Value::Null, "current_computed_digest": Value::Null,
                "recorded_output_digest": Value::Null, "target_ref": tref,
                "current_error": Value::Null,
            }));
        }
        // 2b) 输出里记录的 computed 条目（逐项对当前节点）
        for (i, ce) in rec["computed"].as_array().cloned().unwrap_or_default().iter().enumerate() {
            let nid = ce["id"].as_str().unwrap_or("").to_string();
            let rec_vd = ce["value_digest"].as_str().filter(|s| !s.is_empty()).map(str::to_string);
            let rec_cd = ce["computed_digest"].as_str().filter(|s| !s.is_empty()).map(str::to_string);
            let rec_ds_ce = ce["dataset_digest"].as_str().filter(|s| !s.is_empty()).map(str::to_string).or(rec_ds.clone());
            let node_opt = nodes_by_id.get(&nid);
            let mut cur_vd: Option<String> = None;
            let mut cur_cd: Option<String> = None;
            let mut cur_ds_item: Option<String> = None;
            let mut node_slot = slot.clone();
            let (st, rs): (&str, String) = match node_opt {
                None => ("unknown", "node_missing".to_string()),
                Some(node) => {
                    node_slot = node["slot"].as_str().unwrap_or("").to_string();
                    let node_ds = node["dataset_digest"].as_str().filter(|s| !s.is_empty()).map(str::to_string);
                    let (_, active_ds) = slot_now_map.get(&node_slot).cloned().unwrap_or((None, None));
                    cur_vd = node["value_digest"].as_str().filter(|s| !s.is_empty()).map(str::to_string);
                    cur_cd = node["computed_digest"].as_str().filter(|s| !s.is_empty()).map(str::to_string);
                    cur_ds_item = active_ds.clone();
                    if node_ds.is_none() || active_ds.is_none() {
                        ("unknown", "dataset_unresolved".to_string())
                    } else if rec_ds_ce.as_deref() != node_ds.as_deref() || node_ds.as_deref() != active_ds.as_deref() {
                        ("stale", "dataset_digest_changed".to_string())
                    } else if rec_vd.as_deref() != node["value_digest"].as_str() {
                        ("stale", "value_digest_changed".to_string())
                    } else if rec_cd.as_deref() != node["computed_digest"].as_str() {
                        ("stale", "computed_digest_changed".to_string())
                    } else {
                        ("fresh", "value_digest_match".to_string())
                    }
                }
            };
            items.push(json!({
                "kind": "computed_number", "id": format!("{od}:{nid}"),
                "path": format!("{source}#computed[{i}]"),
                "source": source, "source_kind": "dataset_output", "document_id": od,
                "state": st, "stale": st == "stale", "reason": rs,
                "recorded_digest": digest_or_null(rec_vd.as_deref()),
                "current_digest": digest_or_null(cur_vd.as_deref()),
                "recorded_dataset_digest": digest_or_null(rec_ds_ce.as_deref()),
                "current_dataset_digest": digest_or_null(cur_ds_item.as_deref()),
                "value_digest": digest_or_null(rec_vd.as_deref()),
                "slot": node_slot, "node_id": nid,
                "name": node_opt.and_then(|n| n.get("name")).cloned().unwrap_or(Value::Null),
                "recorded_value": ce["value"].clone(),
                "recorded_display": ce["display"].clone(),
                "recorded_computed_digest": digest_or_null(rec_cd.as_deref()),
                "current_computed_digest": digest_or_null(cur_cd.as_deref()),
                "recorded_output_digest": Value::Null, "target_ref": Value::Null,
                "current_error": Value::Null,
            }));
        }
    }

    // --- 3) V6-23 number-render manifests（heads.render_docs + 显式 outputs 参数）
    let mut render_rels: BTreeSet<String> = BTreeSet::new();
    let mut doc_id_by_rel: BTreeMap<String, String> = BTreeMap::new();
    if let Some(rd) = heads.get("render_docs").and_then(Value::as_object) {
        for (doc_id, ent) in rd {
            if let Some(rel) = ent.get("manifest").and_then(Value::as_str) {
                render_rels.insert(rel.to_string());
                doc_id_by_rel.insert(rel.to_string(), doc_id.clone());
            }
        }
    }
    for o in outputs {
        render_rels.insert(o.clone());
    }
    for rel in &render_rels {
        let doc_id = doc_id_by_rel.get(rel).cloned().unwrap_or_else(|| {
            let d = digest_json(&json!({"schema": "nf-data-stale-doc-id/1", "kind": "number_render_manifest", "manifest": rel}));
            format!("doc_{}", &d[..16.min(d.len())])
        });
        let p = root.join(rel);
        let manifest_opt = read_json_file(&p);
        let Some(manifest) = manifest_opt.filter(|m| m.get("schema").and_then(Value::as_str) == Some("nf-computed-number-render/1")) else {
            let reason = if p.is_file() { "manifest_invalid" } else { "manifest_missing" };
            items.push(json!({
                "kind": "document", "id": doc_id, "path": rel, "source": rel,
                "source_kind": "number_render", "document_id": doc_id,
                "state": "unknown", "stale": false, "reason": reason,
                "recorded_digest": Value::Null, "current_digest": Value::Null,
                "recorded_dataset_digest": Value::Null, "current_dataset_digest": Value::Null,
                "value_digest": Value::Null, "slot": Value::Null, "node_id": Value::Null,
                "name": Value::Null, "recorded_value": Value::Null, "recorded_display": Value::Null,
                "recorded_computed_digest": Value::Null, "current_computed_digest": Value::Null,
                "recorded_output_digest": Value::Null, "target_ref": Value::Null,
                "current_error": Value::Null,
            }));
            continue;
        };
        let comp = manifest["computed"].as_array().cloned().unwrap_or_default();
        let mut rec_entries: Vec<Value> = Vec::new();
        let mut cur_entries: Vec<Value> = Vec::new();
        let mut all_current = true;
        let mut doc_state = "fresh";
        let mut doc_stale_reason: Option<String> = None;
        let mut doc_unknown_reason: Option<String> = None;
        let mut any_unknown = false;
        let mut first_rec_ds: Option<String> = None;
        let mut first_cur_ds: Option<String> = None;
        for (i, ce) in comp.iter().enumerate() {
            let nid = ce["id"].as_str().unwrap_or("").to_string();
            let rec_vd = ce["value_digest"].as_str().unwrap_or("");
            let rec_cd = ce["computed_digest"].as_str().unwrap_or("");
            let rec_ds = ce["dataset_digest"].as_str().unwrap_or("");
            let rec_disp = ce["display"].as_str().unwrap_or("");
            if i == 0 && !rec_ds.is_empty() {
                first_rec_ds = Some(rec_ds.to_string());
            }
            rec_entries.push(json!({"id": nid, "value_digest": rec_vd, "computed_digest": rec_cd, "dataset_digest": rec_ds, "display": rec_disp}));
            let node_opt = nodes_by_id.get(&nid);
            let mut cur_vd: Option<String> = None;
            let mut cur_cd: Option<String> = None;
            let mut cur_ds: Option<String> = None;
            let mut cur_disp: Option<String> = None;
            let mut node_slot: Option<String> = None;
            let (st, rs): (&str, String) = match node_opt {
                None => ("unknown", "node_missing".to_string()),
                Some(node) => {
                    let ns = node["slot"].as_str().unwrap_or("").to_string();
                    node_slot = Some(ns.clone());
                    let node_ds = node["dataset_digest"].as_str().filter(|s| !s.is_empty()).map(str::to_string);
                    let (_, active_ds) = slot_now_map.get(&ns).cloned().unwrap_or((None, None));
                    cur_vd = node["value_digest"].as_str().filter(|s| !s.is_empty()).map(str::to_string);
                    cur_cd = node["computed_digest"].as_str().filter(|s| !s.is_empty()).map(str::to_string);
                    cur_ds = node_ds.clone();
                    cur_disp = node["result"]["display"].as_str().map(str::to_string);
                    if node_ds.is_none() || active_ds.is_none() {
                        ("unknown", "dataset_unresolved".to_string())
                    } else if rec_ds != node_ds.as_deref().unwrap_or("") || node_ds.as_deref() != active_ds.as_deref() {
                        ("stale", "dataset_digest_changed".to_string())
                    } else if rec_vd != node["value_digest"].as_str().unwrap_or("") {
                        ("stale", "value_digest_changed".to_string())
                    } else if rec_cd != node["computed_digest"].as_str().unwrap_or("") {
                        ("stale", "computed_digest_changed".to_string())
                    } else {
                        ("fresh", "value_digest_match".to_string())
                    }
                }
            };
            if st == "stale" && doc_state != "stale" {
                doc_state = "stale";
                doc_stale_reason = Some(rs.clone());
            } else if st == "unknown" {
                any_unknown = true;
                if doc_unknown_reason.is_none() {
                    doc_unknown_reason = Some(rs.clone());
                }
            }
            if node_slot.is_some() && first_cur_ds.is_none() {
                if let Some(ns) = &node_slot {
                    if let Some((_, Some(d))) = slot_now_map.get(ns) {
                        first_cur_ds = Some(d.clone());
                    }
                }
            }
            match (&cur_vd, &cur_cd, &cur_ds, &cur_disp) {
                (Some(v), Some(c), Some(d), Some(dp)) => {
                    cur_entries.push(json!({"id": nid, "value_digest": v, "computed_digest": c, "dataset_digest": d, "display": dp}));
                }
                _ => {
                    all_current = false;
                }
            }
            items.push(json!({
                "kind": "computed_number", "id": format!("{doc_id}:{nid}"),
                "path": format!("{rel}#computed[{i}]"),
                "source": rel, "source_kind": "number_render", "document_id": doc_id,
                "state": st, "stale": st == "stale", "reason": rs,
                "recorded_digest": digest_or_null(Some(rec_vd)),
                "current_digest": digest_or_null(cur_vd.as_deref()),
                "recorded_dataset_digest": digest_or_null(Some(rec_ds)),
                "current_dataset_digest": digest_or_null(cur_ds.as_deref()),
                "value_digest": digest_or_null(Some(rec_vd)),
                "slot": node_slot.map(|s| json!(s)).unwrap_or(Value::Null),
                "node_id": nid,
                "name": ce.get("name").cloned().unwrap_or(Value::Null),
                "recorded_value": ce.get("value").cloned().unwrap_or(Value::Null),
                "recorded_display": ce.get("display").cloned().unwrap_or(Value::Null),
                "recorded_computed_digest": digest_or_null(Some(rec_cd)),
                "current_computed_digest": digest_or_null(cur_cd.as_deref()),
                "recorded_output_digest": Value::Null, "target_ref": Value::Null,
                "current_error": Value::Null,
            }));
        }
        if doc_state != "stale" {
            doc_state = if any_unknown { "unknown" } else { "fresh" };
        }
        let doc_reason = if doc_state == "stale" {
            doc_stale_reason.unwrap_or_else(|| "dependency_changed".to_string())
        } else if doc_state == "unknown" {
            doc_unknown_reason.unwrap_or_else(|| "node_missing".to_string())
        } else {
            "dependency_match".to_string()
        };
        let rec_doc_digest = dep_digest(&rec_entries);
        let cur_doc_digest = if all_current && !rec_entries.is_empty() { Some(dep_digest(&cur_entries)) } else { None };
        items.push(json!({
            "kind": "document", "id": doc_id, "path": rel, "source": rel,
            "source_kind": "number_render", "document_id": doc_id,
            "state": doc_state, "stale": doc_state == "stale", "reason": doc_reason,
            "recorded_digest": digest_or_null(Some(rec_doc_digest.as_str())),
            "current_digest": digest_or_null(cur_doc_digest.as_deref()),
            "recorded_dataset_digest": digest_or_null(first_rec_ds.as_deref()),
            "current_dataset_digest": digest_or_null(first_cur_ds.as_deref()),
            "value_digest": Value::Null, "slot": Value::Null, "node_id": Value::Null,
            "name": Value::Null, "recorded_value": Value::Null, "recorded_display": Value::Null,
            "recorded_computed_digest": Value::Null, "current_computed_digest": Value::Null,
            "recorded_output_digest": digest_or_null(manifest["ast_digest"].as_str()),
            "target_ref": Value::Null, "current_error": Value::Null,
        }));
    }

    // --- 汇总
    items.sort_by(|a, b| {
        let ka = (a["kind"].as_str().unwrap_or(""), a["id"].as_str().unwrap_or(""), a["path"].as_str().unwrap_or(""));
        let kb = (b["kind"].as_str().unwrap_or(""), b["id"].as_str().unwrap_or(""), b["path"].as_str().unwrap_or(""));
        ka.cmp(&kb)
    });
    let stale_items: Vec<Value> = items.iter().filter(|i| i["state"].as_str() == Some("stale")).cloned().collect();
    let unknown_items: Vec<Value> = items.iter().filter(|i| i["state"].as_str() == Some("unknown")).cloned().collect();
    let stale_n = stale_items.len();
    let unknown_n = unknown_items.len();
    let fresh_n = items.len().saturating_sub(stale_n + unknown_n);
    let stale_outputs = stale_items.iter().filter(|i| i["kind"].as_str() == Some("document")).count();
    let state = if stale_n > 0 {
        if fresh_n > 0 || unknown_n > 0 { "mixed" } else { "stale" }
    } else if unknown_n > 0 {
        "unknown"
    } else {
        "fresh"
    };
    let blocking = stale_n > 0 || unknown_n > 0;

    // datasets[]: 每个 (slot, recorded_digest) 一条记录
    let mut ds_map: BTreeMap<(String, String), Value> = BTreeMap::new();
    for it in &items {
        let Some(slot) = it["slot"].as_str().filter(|s| !s.is_empty()) else { continue };
        let Some(rec) = it["recorded_dataset_digest"].as_str() else { continue };
        if ds_map.contains_key(&(slot.to_string(), rec.to_string())) {
            continue;
        }
        let cur = it["current_dataset_digest"].as_str();
        let st = if cur.is_none() {
            "unknown"
        } else if cur == Some(rec) {
            "fresh"
        } else {
            "stale"
        };
        ds_map.insert(
            (slot.to_string(), rec.to_string()),
            json!({
                "slot": slot, "recorded_digest": rec,
                "current_digest": digest_or_null(cur), "state": st,
            }),
        );
    }
    let datasets: Vec<Value> = ds_map.into_values().collect();

    // report_digest 覆盖 schema/state/target/datasets/items/stale_items/unknown_items/summary/preflight；
    // 先对不含 id/generated_at/acks/report_digest 的本体求 digest（避免 clone 整份 1MB 报告），再补字段。
    let mut report = json!({
        "schema": REPORT_VALUE,
        "state": state,
        "target": {"kind": "root", "id": "root", "output_digest": Value::Null},
        "datasets": datasets,
        "items": items,
        "stale_items": stale_items,
        "unknown_items": unknown_items,
        "summary": {"stale": stale_n, "fresh": fresh_n, "unknown": unknown_n, "stale_outputs": stale_outputs},
        "preflight": {"counted": true, "blocking": blocking, "can_deliver": !blocking},
    });
    let rd = crate::canonical::sha256_hex(crate::canonical::canonical_string_fast_allow_float(&report).as_bytes());
    if rd.len() < 16 {
        return Err(stale_err("NF-STALE-002", "$.report_digest", "report_digest 计算失败").with_exit(3));
    }
    report["id"] = json!(format!("dst_{}", &rd[..16]));
    report["generated_at"] = json!(generated_at);
    report["acks"] = json!(acks_for(root, &rd));
    report["report_digest"] = json!(rd);
    #[cfg(debug_assertions)]
    { ensure_schema(REPORT_SCHEMA, &report)?; }
    Ok(report)
}

// ============================================================ preflight

fn preflight_from_report(report: &Value) -> Value {
    let summary = report["summary"].clone();
    let stale_items = report["stale_items"].as_array().cloned().unwrap_or_default();
    let unknown_items = report["unknown_items"].as_array().cloned().unwrap_or_default();
    let mut blockers: Vec<Value> = Vec::new();
    for it in &stale_items {
        let kind = it["kind"].as_str().unwrap_or("");
        let id = it["id"].as_str().unwrap_or("");
        let reason = it["reason"].as_str().unwrap_or("");
        blockers.push(json!({
            "code": "data_stale",
            "kind": it["kind"], "id": it["id"], "path": it["path"],
            "message": format!("数据已更新，但 {kind} {id} 仍基于旧数据（{reason}）；旧稿可看，不得当新数交付"),
            "fix": "运行 nf stale recompute --confirm 只重算受影响项；或查看旧稿并明确标注旧数据",
        }));
    }
    for it in &unknown_items {
        let kind = it["kind"].as_str().unwrap_or("");
        let id = it["id"].as_str().unwrap_or("");
        let reason = it["reason"].as_str().unwrap_or("");
        blockers.push(json!({
            "code": "data_stale_unknown",
            "kind": it["kind"], "id": it["id"], "path": it["path"],
            "message": format!("{kind} {id} 的数据依赖无法确认（{reason}）；unknown 不等于 fresh，不得当新数交付"),
            "fix": "核对并修复缺失的槽位/数据集/节点或输出 manifest，再重跑 nf stale check",
        }));
    }
    let can = summary["stale"].as_u64().unwrap_or(0) == 0 && summary["unknown"].as_u64().unwrap_or(0) == 0;
    json!({
        "schema": PREFLIGHT_VALUE,
        "ok": can,
        "can_deliver": can,
        "state": report["state"],
        "summary": summary,
        "report_digest": report["report_digest"],
        "blockers": blockers,
        "warnings": [],
        "report": report,
    })
}

// ============================================================ write transaction

#[derive(Default)]
struct Txn {
    backups: Vec<(PathBuf, Option<Vec<u8>>)>,
    trees: Vec<PathBuf>,
}

fn walk_files(dir: &Path, out: &mut Vec<PathBuf>) {
    if let Ok(rd) = fs::read_dir(dir) {
        for e in rd.flatten() {
            let p = e.path();
            if p.is_dir() {
                walk_files(&p, out);
            } else if p.is_file() {
                out.push(p);
            }
        }
    }
}

impl Txn {
    fn new() -> Self {
        Txn { backups: Vec::new(), trees: Vec::new() }
    }

    fn backup(&mut self, p: &Path) {
        if self.backups.iter().any(|(x, _)| x == p) {
            return;
        }
        let old = fs::read(p).ok();
        self.backups.push((p.to_path_buf(), old));
    }

    fn backup_tree(&mut self, dir: &Path) {
        let mut files: Vec<PathBuf> = Vec::new();
        walk_files(dir, &mut files);
        for p in files {
            self.backup(&p);
        }
        self.trees.push(dir.to_path_buf());
    }

    fn rollback(&self) {
        for (p, old) in self.backups.iter().rev() {
            match old {
                Some(b) => {
                    let _ = fs::write(p, b);
                }
                None => {
                    let _ = fs::remove_file(p);
                }
            }
        }
        // 删除事务中在受影响目录里新产生的文件（例如 history 拷贝）；不碰预先存在的文件。
        for dir in &self.trees {
            let mut now_files: Vec<PathBuf> = Vec::new();
            walk_files(dir, &mut now_files);
            for p in now_files {
                if !self.backups.iter().any(|(x, _)| x == &p) {
                    let _ = fs::remove_file(&p);
                }
            }
        }
    }
}

fn op_id(action: &str, before: &str, after: &str, at: &str, by: &str) -> String {
    let d = digest_value(&json!({
        "schema": "nf-data-stale-operation-id/1", "action": action,
        "report_before_digest": before, "report_after_digest": after, "at": at, "by": by,
    }))
    .unwrap_or_default();
    format!("stl_{}", &d[..16.min(d.len())])
}

fn failed_op(report: &Value, failed: Vec<Value>, at: &str, by: &str) -> Value {
    let rd = report["report_digest"].as_str().unwrap_or("").to_string();
    let issues: Vec<Value> = failed
        .iter()
        .map(|f| {
            let sev = "error";
            json!({
                "code": f["code"].as_str().unwrap_or("NF-STALE-006"),
                "path": f.get("error_path").and_then(Value::as_str).or_else(|| f["path"].as_str()).unwrap_or("$"),
                "message": f["message"].as_str().unwrap_or("重算失败"),
                "fix": f["fix"].as_str().unwrap_or("按 path 修复数据/公式后重试"),
                "severity": sev,
            })
        })
        .collect();
    json!({
        "schema": OPERATION_VALUE, "action": "recompute", "ok": false, "already": false, "already_fresh": false,
        "id": op_id("recompute", &rd, &rd, at, by), "at": at, "by": by,
        "report_before_digest": rd, "report_after_digest": rd,
        "changed": [], "failed": failed, "issues": issues,
        "acks": report["acks"].clone(), "report": report, "path": Value::Null,
    })
}

fn fail_entry(kind: &str, id: &str, path: &str, code: &str, fpath: &str, message: &str, fix: &str) -> Value {
    json!({"kind": kind, "id": id, "path": path, "code": code, "error_path": fpath,
           "message": message, "fix": fix})
}

fn save_report_txn(txn: &mut Txn, root: &Path, report: &Value) -> Result<String, CoreError> {
    let id = report["id"].as_str().unwrap_or("");
    let rel = format!("{REPORTS_DIR}/{id}.json");
    let p = root.join(&rel);
    if !p.is_file() {
        txn.backup(&p);
        let text = serde_json::to_string(report).map_err(|e| stale_err("NF-STALE-012", "$.report", e.to_string()))?;
        write_text_atomic(&p, &text, "$.report")?;
    }
    Ok(rel)
}

// ============================================================ ops

/// 只读：检查当前数据根（computed nodes + 当前 dataset output heads + 已登记/指定的 number-render manifests）。
pub fn stale_check_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let outputs = resolve_outputs(&root, req)?;
    let report = build_report(&root, &outputs, &now_iso())?;
    Ok((0, report))
}

/// 只读：交付前预检 — stale/unknown 可见并计入 blockers；can_deliver 仅在无 stale 且无 unknown 时为 true。
pub fn stale_preflight_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let outputs = resolve_outputs(&root, req)?;
    let report = build_report(&root, &outputs, &now_iso())?;
    let pf = preflight_from_report(&report);
    ensure_schema(PREFLIGHT_SCHEMA, &pf)?;
    Ok((0, pf))
}

/// 只读：列已保存报告（无 id）或按 id 取回并复算 report_digest（被改 → NF-STALE-005）。
pub fn stale_show_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    if let Some(id) = opt_str(req, "id")?.filter(|s| !s.is_empty()) {
        if !valid_report_id(id) {
            return Err(stale_err("NF-STALE-001", "$.id", format!("报告 id 非法：{id}（应为 dst_ + 16 位小写 hex）")));
        }
        let rel = format!("{REPORTS_DIR}/{id}.json");
        let p = root.join(&rel);
        if !p.is_file() {
            return Ok((0, json!({
                "schema": "nf-data-stale-show/1", "found": false, "id": id,
                "report": Value::Null, "path": Value::Null, "reports": [], "count": 0,
                "invalid": [], "issues": [],
            })));
        }
        let Some(doc) = read_json_file(&p) else {
            return Err(stale_err("NF-STALE-005", rel, "已保存的 stale 报告不可解析或损坏"));
        };
        let want = doc["report_digest"].as_str().unwrap_or("");
        let got = compute_report_digest(&doc);
        if want.is_empty() || got.is_empty() || want != got {
            return Err(stale_err(
                "NF-STALE-005",
                "$.report_digest",
                format!("已保存报告 report_digest 复算不符（存 {want}，算 {got}）；拒绝把被改报告当凭据"),
            ));
        }
        return Ok((0, json!({
            "schema": "nf-data-stale-show/1", "found": true, "id": id,
            "report": doc, "path": rel, "reports": [], "count": 1,
            "invalid": [], "issues": [],
        })));
    }
    let mut reports: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for p in sorted_json_files(&root.join(REPORTS_DIR)) {
        let rel = rel_norm(&root, &p);
        match read_json_file(&p) {
            Some(doc) if doc.get("schema").and_then(Value::as_str) == Some(REPORT_VALUE) => {
                reports.push(json!({
                    "id": doc["id"], "report_digest": doc["report_digest"],
                    "state": doc["state"], "summary": doc["summary"], "path": rel,
                }));
            }
            _ => invalid.push(json!({"path": rel, "code": "NF-STALE-005", "message": "报告不可解析或 schema 不符"})),
        }
    }
    reports.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    Ok((0, json!({
        "schema": "nf-data-stale-show/1", "found": true, "id": Value::Null,
        "report": Value::Null, "reports": reports, "count": reports.len(),
        "invalid": invalid, "issues": [],
    })))
}

struct DatasetDocPlan {
    slot: String,
    new_od: String,
    new_record: Value,
}

struct RenderPlan {
    rel: String,
    old_ast: String,
    out_dir: String,
    markdown: String,
    title: String,
    formats: Vec<String>,
}

/// 写（confirm + capability edit）：只重算 stale 受影响的 computed node 与输出；全量成功或整次回滚。
pub fn stale_recompute_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let outputs = resolve_outputs(&root, req)?;
    let at = opt_str(req, "at")?.filter(|s| !s.is_empty()).map(str::to_string).unwrap_or_else(now_iso);
    let by = opt_str(req, "by")?.filter(|s| !s.is_empty()).unwrap_or("local-user").to_string();
    let report_before = build_report(&root, &outputs, &now_iso())?;
    let before_digest = report_before["report_digest"].as_str().unwrap_or("").to_string();

    if let Some(expect) = opt_str(req, "expect_report_digest")?.filter(|s| !s.is_empty()) {
        if expect != before_digest {
            return Err(stale_err(
                "NF-STALE-005",
                "$.expect_report_digest",
                format!("当前 stale 报告已变：expect={expect}，current={before_digest}；先重新 nf stale check"),
            ));
        }
    }

    let stale_items: Vec<Value> = report_before["stale_items"].as_array().cloned().unwrap_or_default();
    if stale_items.is_empty() {
        let no_stale_all_fresh = report_before["state"].as_str() == Some("fresh");
        let op = json!({
            "schema": OPERATION_VALUE, "action": "recompute", "ok": true, "already": true, "already_fresh": no_stale_all_fresh,
            "id": op_id("recompute", &before_digest, &before_digest, &at, &by), "at": at, "by": by,
            "report_before_digest": before_digest, "report_after_digest": before_digest,
            "changed": [], "failed": [], "issues": [], "acks": report_before["acks"].clone(),
            "report": report_before, "path": Value::Null,
        });
        ensure_schema(OPERATION_SCHEMA, &op)?;
        return Ok((0, op));
    }

    let nodes_by_id = load_nodes_map(&root);
    let mut node_ids: BTreeSet<String> = BTreeSet::new();
    let mut doc_items: Vec<Value> = Vec::new();
    for it in &stale_items {
        match it["kind"].as_str().unwrap_or("") {
            "computed_number" => {
                // 只把「节点自身记录的 dataset_digest 已过期」的 standalone item 当作要重算的节点；
                // 输出内 computed 条目 stale 只是输出文档旧了，节点本身 fresh 时绝不动节点文件。
                if it["source_kind"].as_str() == Some("node") {
                    if let Some(nid) = it["node_id"].as_str() {
                        node_ids.insert(nid.to_string());
                    }
                }
            }
            "document" => doc_items.push(it.clone()),
            _ => {}
        }
    }

    let mut failed: Vec<Value> = Vec::new();
    let mut node_updates: Vec<(String, Value, Value)> = Vec::new();
    let mut ctx_cache: BTreeMap<String, Result<DatasetCtx, CoreError>> = BTreeMap::new();
    for nid in &node_ids {
        let Some(node) = nodes_by_id.get(nid) else {
            failed.push(fail_entry(
                "computed_number", nid, &format!("{NODE_DIR}/{nid}.json"), "NF-STALE-011", "$.id",
                &format!("节点文件缺失：{nid}"), "先重新保存该节点，再重算",
            ));
            continue;
        };
        let slot = node["slot"].as_str().unwrap_or("").to_string();
        let (ds_id, _) = slot_now(&root, &slot);
        let Some(ds_id) = ds_id else {
            failed.push(fail_entry(
                "computed_number", nid, &format!("{NODE_DIR}/{nid}.json"), "NF-STALE-011", "$.slot",
                &format!("槽位 {slot} 没有可用数据集，无法重算 {nid}"), "先 nf dataset slot save/import 把槽位绑定到有效数据集",
            ));
            continue;
        };
        let ctx_entry = ctx_cache.entry(ds_id.clone()).or_insert_with(|| computed_number::load_ctx(&root, &ds_id));
        match ctx_entry {
            Err(e) => {
                failed.push(fail_entry(
                    "computed_number", nid, &format!("{NODE_DIR}/{nid}.json"), &e.code,
                    e.path.as_deref().unwrap_or("$.dataset_id"), &e.message, &e.fix,
                ));
            }
            Ok(ctx) => match read_json_file(&root.join(NODE_DIR).join(format!("{nid}.json"))) {
                None => {
                    failed.push(fail_entry(
                        "computed_number", nid, &format!("{NODE_DIR}/{nid}.json"), "NF-STALE-011", "$.id",
                        &format!("节点文件缺失或不可读：{nid}"), "先重新保存该节点，再重算",
                    ));
                }
                Some(full_node) => match computed_number::evaluate_node_for_ctx(ctx, &full_node) {
                    Ok((new_node, trace)) => node_updates.push((nid.clone(), new_node, trace)),
                    Err(e) => {
                        failed.push(fail_entry(
                            "computed_number", nid, &format!("{NODE_DIR}/{nid}.json"), &e.code,
                            e.path.as_deref().unwrap_or("$.formula"), &e.message, &e.fix,
                        ));
                    }
                },
            },
        }
    }

    // dataset output docs → 按当前 dataset/bindings 重新装配，新 output record（旧 record 不覆盖）
    let mut ds_plans: Vec<DatasetDocPlan> = Vec::new();
    let mut render_plans: Vec<RenderPlan> = Vec::new();
    for doc in &doc_items {
        let src_kind = doc["source_kind"].as_str().unwrap_or("");
        let doc_id = doc["id"].as_str().unwrap_or("");
        match src_kind {
            "dataset_output" => {
                let Some(rec) = read_json_file(&root.join(OUTPUT_DIR).join(format!("{doc_id}.json"))) else {
                    failed.push(fail_entry(
                        "document", doc_id, &format!("{OUTPUT_DIR}/{doc_id}.json"), "NF-STALE-011", "$.id",
                        &format!("输出记录缺失：{doc_id}"), "重新 nf dataset output save 或移除非当前 head",
                    ));
                    continue;
                };
                let slot = rec["slot"].as_str().unwrap_or("").to_string();
                let ids: Vec<String> = rec["bindings"]
                    .as_array()
                    .cloned()
                    .unwrap_or_default()
                    .iter()
                    .filter_map(|b| b["id"].as_str().map(str::to_string))
                    .collect();
                match dataset::reassemble_value(&root, &slot, None, Some(ids.as_slice()), None) {
                    Ok(rv) => {
                        if rv["ok"].as_bool() != Some(true) {
                            let issues = rv["issues"].as_array().cloned().unwrap_or_default();
                            if issues.is_empty() {
                                failed.push(fail_entry("document", doc_id, &format!("{OUTPUT_DIR}/{doc_id}.json"), "NF-STALE-006", "$.output", "重装配失败且无 issues", "检查绑定与 computed 公式"));
                            } else {
                                for is in issues {
                                    failed.push(fail_entry(
                                        "document", doc_id, &format!("{OUTPUT_DIR}/{doc_id}.json"),
                                        is["code"].as_str().unwrap_or("NF-STALE-006"),
                                        is["path"].as_str().unwrap_or("$"), is["message"].as_str().unwrap_or("重装配失败"),
                                        is["fix"].as_str().unwrap_or("按 path 修复数据/绑定/公式后重试"),
                                    ));
                                }
                            }
                        } else if let Some(new_od) = rv["output_digest"].as_str() {
                            if !new_od.is_empty() {
                                let new_record = json!({
                                    "schema": "nf-dataset-output/1",
                                    "output_digest": new_od,
                                    "slot": slot,
                                    "dataset": rv["dataset"].clone(),
                                    "contract": rv["contract"].clone(),
                                    "provenance": rv["provenance"].clone(),
                                    "bindings": rv["bindings"].as_array().map(|a| a.iter().map(|b| json!({"id": b["id"], "binding_digest": b["binding_digest"], "target": b["target"]})).collect::<Vec<_>>()).unwrap_or_default(),
                                    "rendered": rv["rendered"].clone(),
                                    "computed": rv["computed"].clone(),
                                    "created_at": at, "created_by": by,
                                });
                                ds_plans.push(DatasetDocPlan { slot, new_od: new_od.to_string(), new_record });
                            }
                        }
                    }
                    Err(e) => {
                        failed.push(fail_entry(
                            "document", doc_id, &format!("{OUTPUT_DIR}/{doc_id}.json"), &e.code,
                            e.path.as_deref().unwrap_or("$.slot"), &e.message, &e.fix,
                        ));
                    }
                }
            }
            "number_render" => {
                let rel = doc["path"].as_str().unwrap_or("").to_string();
                let manifest_opt = read_json_file(&root.join(&rel));
                let Some(manifest) = manifest_opt else {
                    failed.push(fail_entry(
                        "document", doc_id, &rel, "NF-STALE-011", "$.path",
                        &format!("渲染清单缺失：{rel}"), "重新 nf number render 生成 manifest（--manifest）",
                    ));
                    continue;
                };
                let markdown = manifest.get("markdown").and_then(Value::as_str).unwrap_or("").to_string();
                if markdown.is_empty() {
                    failed.push(fail_entry(
                        "document", doc_id, &rel, "NF-STALE-010", "$.markdown",
                        &format!("渲染清单 {rel} 未记录模板 markdown，无法自动重渲染"),
                        "用 nf number render 重新渲染该输出（新 manifest 会记录 markdown），或先手工按新值重渲染",
                    ));
                    continue;
                }
                let out_dir = manifest.get("out_dir").and_then(Value::as_str).unwrap_or("").to_string();
                if out_dir.is_empty() {
                    failed.push(fail_entry("document", doc_id, &rel, "NF-STALE-010", "$.out_dir", "渲染清单缺 out_dir", "检查 manifest 或重新 number-render"));
                    continue;
                }
                let title = manifest.get("title").and_then(Value::as_str).unwrap_or("NF 可复算数字").to_string();
                let formats: Vec<String> = manifest
                    .get("formats")
                    .and_then(Value::as_array)
                    .map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect())
                    .unwrap_or_else(|| vec!["md".to_string(), "html".to_string(), "docx".to_string()]);
                let old_ast = manifest.get("ast_digest").and_then(Value::as_str).unwrap_or("").to_string();
                render_plans.push(RenderPlan { rel, old_ast, out_dir, markdown, title, formats });
            }
            _ => {}
        }
    }

    if !failed.is_empty() {
        let op = failed_op(&report_before, failed, &at, &by);
        ensure_schema(OPERATION_SCHEMA, &op)?;
        return Ok((1, op));
    }

    // ---- commit（全量成功或整次回滚）
    let mut txn = Txn::new();
    let mut changed: Vec<Value> = Vec::new();
    let commit: Result<(Value, Value, String), CoreError> = (|| {
        for (nid, new_node, trace) in &node_updates {
            let cd = new_node["computed_digest"].as_str().unwrap_or("").to_string();
            let trace_rel = format!("computed-number-traces/{nid}-{cd}.json");
            let node_rel = format!("{NODE_DIR}/{nid}.json");
            txn.backup(&root.join(&trace_rel));
            txn.backup(&root.join(&node_rel));
            let trace_text = serde_json::to_string(trace).map_err(|e| stale_err("NF-STALE-012", "$.trace", e.to_string()))?;
            let node_text = serde_json::to_string(new_node).map_err(|e| stale_err("NF-STALE-012", "$.node", e.to_string()))?;
            write_text_atomic(&root.join(&trace_rel), &trace_text, "$.trace")?;
            write_text_atomic(&root.join(&node_rel), &node_text, "$.node")?;
            let old = nodes_by_id.get(nid);
            changed.push(json!({
                "kind": "computed_number", "id": nid, "path": node_rel, "node_id": nid,
                "before": {
                    "value_digest": old.and_then(|o| o["value_digest"].as_str()),
                    "computed_digest": old.and_then(|o| o["computed_digest"].as_str()),
                    "dataset_digest": old.and_then(|o| o["dataset_digest"].as_str()),
                    "value": old.and_then(|o| o["result"]["value"].as_str()),
                    "display": old.and_then(|o| o["result"]["display"].as_str()),
                },
                "after": {
                    "value_digest": new_node["value_digest"].as_str(),
                    "computed_digest": new_node["computed_digest"].as_str(),
                    "dataset_digest": new_node["dataset_digest"].as_str(),
                    "value": new_node["result"]["value"].as_str(),
                    "display": new_node["result"]["display"].as_str(),
                },
            }));
        }
        let mut heads = read_heads(&root);
        let mut heads_changed = false;
        for plan in &ds_plans {
            let rec_rel = format!("{OUTPUT_DIR}/{}.json", plan.new_od);
            let rec_p = root.join(&rec_rel);
            if !rec_p.is_file() {
                txn.backup(&rec_p);
                let text = serde_json::to_string(&plan.new_record).map_err(|e| stale_err("NF-STALE-012", "$.output", e.to_string()))?;
                write_text_atomic(&rec_p, &text, "$.output")?;
            }
            let cur = heads
                .get("slot_outputs")
                .and_then(|v| v.get(&plan.slot))
                .and_then(|v| v.get("output_digest"))
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_string();
            if cur != plan.new_od {
                if let Some(o) = heads.as_object_mut() {
                    if !o.get("slot_outputs").map(|v| v.is_object()).unwrap_or(false) {
                        o.insert("slot_outputs".to_string(), json!({}));
                    }
                    if let Some(so) = o.get_mut("slot_outputs").and_then(|x| x.as_object_mut()) {
                        so.insert(plan.slot.clone(), json!({"output_digest": plan.new_od}));
                    }
                }
                heads_changed = true;
            }
            changed.push(json!({
                "kind": "document", "id": plan.new_od, "path": rec_rel, "node_id": Value::Null,
                "before": {"output_digest": heads_old_output(&root, &plan.slot), "dataset_digest": Value::Null},
                "after": {"output_digest": plan.new_od, "dataset_digest": plan.new_record["dataset"]["dataset_digest"]},
            }));
        }
        if heads_changed {
            let hp = root.join(HEADS_REL);
            txn.backup(&hp);
            let text = serde_json::to_string(&heads).map_err(|e| stale_err("NF-STALE-012", "$.heads", e.to_string()))?;
            write_text_atomic(&hp, &text, "$.heads")?;
        }
        // 重渲染受影响的 number-render 输出（旧 manifest/files 先复制到 <out_dir>/history/<old_ast>/ 保留）
        for plan in &render_plans {
            let out_dir = PathBuf::from(plan.out_dir.replace('\\', "/"));
            txn.backup_tree(&out_dir);
            let hist_name = if plan.old_ast.len() >= 16 { &plan.old_ast[..16] } else { plan.old_ast.as_str() };
            let old_dir = out_dir.join("history").join(hist_name);
            let manifest = read_json_file(&out_dir.join("manifest.json")).unwrap_or(Value::Null);
            let mut keep: Vec<String> = vec!["manifest.json".to_string()];
            if let Some(arr) = manifest.get("files").and_then(Value::as_array) {
                for f in arr {
                    if let Some(n) = f["name"].as_str() {
                        keep.push(n.to_string());
                    }
                }
            }
            for name in keep {
                let src = out_dir.join(&name);
                if src.is_file() {
                    let dst = old_dir.join(&name);
                    txn.backup(&dst);
                    if !dst.is_file() {
                        if let Some(par) = dst.parent() {
                            fs::create_dir_all(par).map_err(|e| stale_err("NF-STALE-012", "$.out_dir", format!("创建旧稿目录失败：{e}")).with_exit(3))?;
                        }
                        fs::copy(&src, &dst).map_err(|e| stale_err("NF-STALE-012", "$.out_dir", format!("保留旧稿失败：{e}")).with_exit(3))?;
                    }
                }
            }
            let req = json!({
                "root": root.display().to_string().replace('\\', "/"),
                "out_dir": plan.out_dir, "markdown": plan.markdown, "title": plan.title,
                "formats": plan.formats, "manifest": true, "confirm": true,
            });
            match computed_number::number_render_op(&req) {
                Ok((0, _)) => {}
                Ok((_, v)) => {
                    return Err(stale_err("NF-STALE-012", "$.out_dir", format!("重渲染 {} 失败：{}", plan.rel, v)).with_exit(3));
                }
                Err(e) => {
                    return Err(CoreError::new(&e.code)
                        .with_message(format!("重渲染 {} 失败：{}", plan.rel, e.message))
                        .at(e.path.clone().unwrap_or_else(|| "$.out_dir".to_string()))
                        .with_exit(e.exit));
                }
            }
            let new_manifest = read_json_file(&out_dir.join("manifest.json")).unwrap_or(Value::Null);
            changed.push(json!({
                "kind": "document", "id": plan.rel, "path": plan.rel, "node_id": Value::Null,
                "before": {"ast_digest": plan.old_ast},
                "after": {"ast_digest": new_manifest["ast_digest"].clone(), "files": new_manifest["files"].clone()},
            }));
        }
        let report_after = build_report(&root, &outputs, &now_iso())?;
        let after_digest = report_after["report_digest"].as_str().unwrap_or("").to_string();
        let rel_before = save_report_txn(&mut txn, &root, &report_before)?;
        let _ = rel_before;
        let rel_after = save_report_txn(&mut txn, &root, &report_after)?;
        let _ = rel_after;
        let id = op_id("recompute", &before_digest, &after_digest, &at, &by);
        let rel_op = format!("{RECOMPUTES_DIR}/{id}.json");
        let op = json!({
            "schema": OPERATION_VALUE, "action": "recompute", "ok": true, "already": false, "already_fresh": false,
            "id": id, "at": at, "by": by,
            "report_before_digest": before_digest, "report_after_digest": after_digest,
            "changed": changed, "failed": [], "issues": [],
            "acks": report_after["acks"].clone(), "report": report_after, "path": rel_op,
        });
        ensure_schema(OPERATION_SCHEMA, &op)?;
        let op_path = root.join(&rel_op);
        txn.backup(&op_path);
        let text = serde_json::to_string(&op).map_err(|e| stale_err("NF-STALE-012", "$.operation", e.to_string()))?;
        write_text_atomic(&op_path, &text, "$.operation")?;
        Ok((report_after, op, rel_op))
    })();

    match commit {
        Ok((_ra, op, _p)) => Ok((0, op)),
        Err(e) => {
            txn.rollback();
            let f = fail_entry(
                "operation",
                &op_id("recompute", &before_digest, &before_digest, &at, &by),
                "$",
                &e.code,
                e.path.as_deref().unwrap_or("$"),
                &e.message,
                &e.fix,
            );
            let op = failed_op(&report_before, vec![f], &at, &by);
            ensure_schema(OPERATION_SCHEMA, &op)?;
            Ok((1, op))
        }
    }
}

fn heads_old_output(root: &Path, slot: &str) -> Value {
    let heads = read_heads(root);
    heads
        .get("slot_outputs")
        .and_then(|v| v.get(slot))
        .and_then(|v| v.get("output_digest"))
        .cloned()
        .unwrap_or(Value::Null)
}

/// 写（confirm + capability edit）：显式记录 ignore ack（谁/何时/report digest）；报告仍 stale、can_deliver 仍 false。
pub fn stale_ignore_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let outputs = resolve_outputs(&root, req)?;
    let by = opt_str(req, "by")?.filter(|s| !s.is_empty()).map(str::to_string).ok_or_else(|| {
        stale_err("NF-STALE-007", "$.by", "ignore 必须记录 by（谁）——无 by 不接受静默忽略").with_exit(2)
    })?;
    let at = opt_str(req, "at")?.filter(|s| !s.is_empty()).map(str::to_string).unwrap_or_else(now_iso);
    let note = opt_str(req, "note")?.unwrap_or("").to_string();
    let report = build_report(&root, &outputs, &now_iso())?;
    let rd = report["report_digest"].as_str().unwrap_or("").to_string();
    let mut ignores = load_ignores(&root);
    let already = ignores.iter().any(|a| {
        a["report_digest"].as_str() == Some(rd.as_str()) && a["by"].as_str() == Some(by.as_str()) && a["note"].as_str().unwrap_or("") == note
    });
    if !already {
        ignores.push(json!({"report_digest": rd, "at": at, "by": by, "note": note}));
        let p = root.join(IGNORES_REL);
        let mut txn = Txn::new();
        txn.backup(&p);
        let text = serde_json::to_string(&Value::Array(ignores.clone())).map_err(|e| stale_err("NF-STALE-012", "$.ignores", e.to_string()))?;
        if let Err(e) = write_text_atomic(&p, &text, "$.ignores") {
            txn.rollback();
            return Err(e);
        }
    }
    let acks: Vec<Value> = ignores
        .iter()
        .filter(|a| a["report_digest"].as_str() == Some(rd.as_str()))
        .cloned()
        .collect();
    let mut report_with = report.clone();
    report_with["acks"] = json!(acks);
    let id = op_id("ignore", &rd, &rd, &at, &by);
    let op = json!({
        "schema": OPERATION_VALUE, "action": "ignore", "ok": true, "already": already, "already_fresh": false,
        "id": id, "at": at, "by": by,
        "report_before_digest": rd, "report_after_digest": rd,
        "changed": [], "failed": [], "issues": [], "acks": acks,
        "report": report_with, "path": IGNORES_REL,
    });
    ensure_schema(OPERATION_SCHEMA, &op)?;
    Ok((0, op))
}
