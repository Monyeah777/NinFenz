//! V6-40 输入→产物影响面（nf-change-impact/1）：
//! 读真实 input-lock / dataset / computed-number / point-unit / projection graph / card deck / qa set /
//! consistency report / preview / run output 的显式引用，按 digest/id 建依赖边；给定 proposed change 或
//! input-lock diff，只读推出跨形态受影响清单（slot/段/卡/QA/preview/consistency/output + 中间 source 节点），
//! 带 form/path/unit/source/old→new digest/reason/rebuild_op；不修改任何字节。
//! 写面只有两个独立 op：impact-report-save（存报告）与 impact-apply（confirm+reason：按 rebuild_plan 只调既有
//! projection-reproject/card-reproject/qa-reproject，未受影响不重写；失败快照回滚=原子）。

use crate::canonical::{canonical_bytes, digest_value, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

const REPORT_DIR: &str = "impact-reports";
const REPORT_SCHEMA_NAME: &str = "nf-change-impact";
const RESULT_SCHEMA_NAME: &str = "nf-impact-rebuild-result";
const SAVE_SCHEMA_NAME: &str = "nf-impact-report-save";
const VERIFY_SCHEMA_NAME: &str = "nf-impact-report-verify";
const LIST_SCHEMA_NAME: &str = "nf-impact-report-list";

const CHANGE_KINDS: [&str; 8] = ["input", "dataset", "point", "computed", "quantity", "recipe", "asset", "form"];
const AUTO_OPS: [&str; 3] = ["projection-reproject", "card-reproject", "qa-reproject"];
const SNAP_DIRS: [&str; 6] = ["projections", "projection-history", "card-decks", "card-deck-history", "qa-sets", "qa-set-history"];

// ---------------------------------------------------------------- small helpers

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

fn is_hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b >= b'a' && b <= b'f'))
}

fn get_str(v: &Value, key: &str) -> String {
    v.get(key).and_then(Value::as_str).unwrap_or("").to_string()
}

fn opt_str<'a>(v: &'a Value, key: &str) -> Option<&'a str> {
    v.get(key).and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
}

fn valid_report_id(id: &str) -> bool {
    let Some(rest) = id.strip_prefix("imp_") else { return false; };
    rest.len() == 16 && rest.bytes().all(|b| b.is_ascii_digit() || (b >= b'a' && b <= b'f'))
}

fn valid_target_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 256 && !id.contains("..") && !id.contains('/') && !id.contains('\\') && !id.contains('\0')
}

fn read_json_file(path: &Path) -> Option<Value> {
    let bytes = fs::read(path).ok()?;
    crate::canonical::parse_json_bytes(&bytes).ok()
}

fn sha_hex_str(s: &str) -> String { sha256_hex(s.as_bytes()) }

fn strip_fields_sha(v: &Value, fields: &[&str]) -> Option<String> {
    let mut c = v.clone();
    if let Some(o) = c.as_object_mut() {
        for f in fields { o.remove(*f); }
    }
    canonical_bytes(&c).ok().map(|b| sha256_hex(&b))
}

fn rel_of(root: &Path, p: &Path) -> String {
    p.strip_prefix(root).unwrap_or(p).to_string_lossy().replace('\\', "/")
}

fn list_json_rec(dir: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    fn walk(d: &Path, out: &mut Vec<PathBuf>) {
        let Ok(rd) = fs::read_dir(d) else { return; };
        let mut entries: Vec<PathBuf> = rd.flatten().map(|e| e.path()).collect();
        entries.sort();
        for p in entries {
            let Some(name) = p.file_name().and_then(|x| x.to_str()) else { continue; };
            if name.starts_with('.') { continue; }
            if p.is_dir() {
                walk(&p, out);
            } else if p.is_file() && name.ends_with(".json") {
                out.push(p);
            }
        }
    }
    walk(dir, &mut out);
    out.sort();
    out
}

fn list_json_dir(dir: &Path) -> Vec<PathBuf> {
    let Ok(rd) = fs::read_dir(dir) else { return Vec::new(); };
    let mut out: Vec<PathBuf> = rd.flatten().map(|e| e.path()).filter(|p| p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json")).collect();
    out.sort();
    out
}

// ---------------------------------------------------------------- change model

#[derive(Clone)]
struct Change {
    kind: String,
    target: String,
    old_digest: Option<String>,
    new_digest: Option<String>,
    source: Option<String>,
}

impl Change {
    fn to_value(&self) -> Value {
        json!({
            "kind": self.kind, "target": self.target,
            "old_digest": self.old_digest, "new_digest": self.new_digest,
            "source": self.source
        })
    }
    fn target_id(&self) -> String {
        let t = self.target.as_str();
        for pre in ["slot:", "dataset:", "point:", "computed:", "quantity:", "recipe:", "asset:", "form:", "template:"] {
            if let Some(rest) = t.strip_prefix(pre) { return rest.to_string(); }
        }
        t.to_string()
    }
}

fn parse_change(v: &Value, require_both: bool) -> Result<Change, CoreError> {
    let Some(o) = v.as_object() else { return Err(err_at("NF-CI-001", "$.change", "change 必须是 object")); };
    let kind = o.get("kind").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if kind.is_empty() { return Err(err_at("NF-CI-001", "$.change.kind", "缺 change.kind")); }
    if !CHANGE_KINDS.contains(&kind.as_str()) {
        return Err(err_at("NF-CI-004", "$.change.kind", format!("未知 change kind {kind:?}（允许 {}）", CHANGE_KINDS.join("|"))));
    }
    let raw_target = o.get("target").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if raw_target.is_empty() { return Err(err_at("NF-CI-001", "$.change.target", "缺 change.target")); }
    let tid = Change { kind: kind.clone(), target: raw_target.clone(), old_digest: None, new_digest: None, source: None }.target_id();
    let target = tid.clone();
    if !valid_target_id(&tid) {
        return Err(err_at("NF-CI-006", "$.change.target", format!("target 非法：{target:?}（禁止路径分隔符 / .. / NUL，长度 ≤256）")));
    }
    let mut dig = |key: &str| -> Result<Option<String>, CoreError> {
        match o.get(key) {
            None | Some(Value::Null) => Ok(None),
            Some(Value::String(s)) => {
                if is_hex64(s) { Ok(Some(s.clone())) } else { Err(err_at("NF-CI-003", &format!("$.change.{key}"), format!("{key} 不是 64 位小写 sha256 hex：{s:?}"))) }
            }
            Some(_) => Err(err_at("NF-CI-003", &format!("$.change.{key}"), format!("{key} 必须是 64 位小写 sha256 hex 或 null"))),
        }
    };
    let old_digest = dig("old_digest")?;
    let new_digest = dig("new_digest")?;
    if old_digest.is_some() && old_digest == new_digest {
        return Err(err_at("NF-CI-003", "$.change", "old_digest == new_digest：无变化（不是一次变更）"));
    }
    if old_digest.is_none() && new_digest.is_none() {
        return Err(err_at("NF-CI-003", "$.change", "old_digest/new_digest 至少给一个（两者都为 null 不是变更）"));
    }
    if require_both && (old_digest.is_none() || new_digest.is_none()) {
        return Err(err_at("NF-CI-003", "$.change", "direct change 需要 old_digest 与 new_digest（64hex）；added/removed 用 input-lock diff"));
    }
    let source = o.get("source").and_then(Value::as_str).map(str::to_string);
    Ok(Change { kind, target, old_digest, new_digest, source })
}

// ---------------------------------------------------------------- scan records

#[derive(Clone, Default)]
struct Art {
    kind: String,
    id: String,
    digest: Option<String>,
    path: String,
}

impl Art {
    fn to_value(&self) -> Value {
        json!({"kind": self.kind, "id": self.id, "digest": self.digest, "path": self.path})
    }
}

#[derive(Clone)]
struct LockEntry { slot: String, kind: String, digest: String, uri: String, source: String }
struct LockRec { art: Art, entries: Vec<LockEntry> }
struct DatasetRec { art: Art, id: String, digest: String, slot: String, source_digest: String }
struct DatasetSlotRec { art: Art, slot: String, dataset_id: String, dataset_digest: String }
struct BindingRec { art: Art, id: String, slot: String }
struct ComputedRec { art: Art, id: String, digest: String, dataset_id: String, dataset_digest: String, slot: String, quantity_display_digest: Option<String>, quantity_id: Option<String> }
struct PointRec { art: Art, id: String, digest: String, version: i64, input_digests: Vec<String> }
#[derive(Clone, Default)]
struct RefRec { kind: String, ref_id: String, digest: Option<String>, source_id: Option<String> }
struct SourceRec { id: String, kind: String, ref_id: String, digest: String, version: i64 }
struct PlacementRec { id: String, form: String, unit_id: String, path: String, source_id: String, source_digest: String }
struct GraphRec { art: Art, id: String, digest: String, sources: Vec<SourceRec>, placements: Vec<PlacementRec> }
struct CardRec { id: String, role: String, ordinal: i64, refs: Vec<RefRec> }
struct DeckRec { art: Art, id: String, digest: String, graph_id: String, graph_digest: String, cards: Vec<CardRec> }
struct QaItemRec { id: String, ordinal: i64, refs: Vec<RefRec> }
struct QaRec { art: Art, id: String, digest: String, graph_id: String, graph_digest: String, items: Vec<QaItemRec> }
struct ConsistencyRec { art: Art, id: String, digest: String, graph_id: String, inputs: Vec<RefRec> }
struct OrderInput { slot: String, kind: String, digest: String, uri: String }
struct OrderRec { art: Art, id: String, digest: String, inputs: Vec<OrderInput>, recipe_id: String, recipe_digest: String, form_id: String, form_digest: String, target_form: String, run_dirs: Vec<String> }
struct FragRec { id: String, artifact: String, text_digest: String, start: i64, end: i64 }
struct EntityRec { id: String, kind: String, slot: String, digest: String }
struct EdgeRec { from: String, rel: String, role: String, to: String }
struct RunRec { art: Art, id: String, run_dir: String, order_id: String, run_id: String, output_form: String, result_artifact: String, artifact_digest: String, fragments: Vec<FragRec>, entities: Vec<EntityRec>, edges: Vec<EdgeRec> }
struct PreviewRec { id: String, digest: String, form_id: String, artifact_kind: String, artifact_id: String, artifact_digest: String, path: String }

#[derive(Default)]
struct Scanned {
    artifacts: Vec<Art>,
    candidates: BTreeSet<String>,
    blockers: Vec<Value>,
    warnings: Vec<Value>,
    locks: Vec<LockRec>,
    datasets: Vec<DatasetRec>,
    dataset_slots: Vec<DatasetSlotRec>,
    bindings: Vec<BindingRec>,
    computed: Vec<ComputedRec>,
    points: Vec<PointRec>,
    graphs: Vec<GraphRec>,
    decks: Vec<DeckRec>,
    qasets: Vec<QaRec>,
    consistency: Vec<ConsistencyRec>,
    orders: Vec<OrderRec>,
    runs: Vec<RunRec>,
    previews: Vec<PreviewRec>,
    counts: BTreeMap<String, i64>,
}

impl Scanned {
    fn blocker(&mut self, code: &str, path: &str, msg: impl Into<String>) {
        self.blockers.push(issue(code, path, msg));
    }
    fn warning(&mut self, code: &str, path: &str, msg: impl Into<String>) {
        self.warnings.push(issue(code, path, msg));
    }
    fn add_art(&mut self, kind: &str, id: &str, digest: &str, path: &str) -> Art {
        let a = Art { kind: kind.to_string(), id: id.to_string(), digest: Some(digest.to_string()), path: path.to_string() };
        self.artifacts.push(a.clone());
        a
    }
    fn bump(&mut self, key: &str) { *self.counts.entry(key.to_string()).or_insert(0) += 1; }
}

fn parse_refs_from(arr: Option<&Vec<Value>>) -> Vec<RefRec> {
    let mut out = Vec::new();
    for r in arr.into_iter().flatten() {
        let kind = get_str(r, "kind");
        let ref_id = r.get("ref").and_then(Value::as_str).or_else(|| r.get("point_id").and_then(Value::as_str)).map(str::to_string).unwrap_or_else(|| get_str(r, "id"));
        if kind.is_empty() || ref_id.is_empty() { continue; }
        out.push(RefRec {
            kind,
            ref_id,
            digest: r.get("digest").and_then(Value::as_str).filter(|s| is_hex64(s)).map(str::to_string),
            source_id: r.get("source_id").and_then(Value::as_str).map(str::to_string),
        });
    }
    out
}

fn parse_refs(doc: &Value, keys: &[&str]) -> Vec<RefRec> {
    let mut out = Vec::new();
    for k in keys {
        let arr = doc.get(*k).and_then(Value::as_array).cloned();
        out.extend(parse_refs_from(arr.as_ref()));
    }
    out
}

fn scan_root(root: &Path) -> Scanned {
    let mut s = Scanned::default();

    // ---- input locks (saved under input-locks/<order>/*.json + run snapshots runs/<o>/<r>/input-lock.json)
    let mut lock_paths = list_json_rec(&root.join("input-locks"));
    for p in list_json_rec(&root.join("runs")) {
        if p.file_name().and_then(|x| x.to_str()) == Some("input-lock.json") { lock_paths.push(p); }
    }
    lock_paths.sort();
    lock_paths.dedup();
    for p in lock_paths {
        let rel = rel_of(root, &p);
        let Some(doc) = read_json_file(&p) else {
            s.blocker("NF-CI-007", &rel, "输入锁文件不是合法 JSON（unknown，不计入依赖）");
            continue;
        };
        if doc.get("schema").and_then(Value::as_str) != Some("nf-input-fingerprint-lock/1") {
            if p.file_name().and_then(|x| x.to_str()) == Some("input-lock.json") {
                s.blocker("NF-CI-007", &rel, "run 的 input-lock.json 不是 nf-input-fingerprint-lock/1（unknown）");
            }
            continue;
        }
        let id = get_str(&doc, "id");
        let dig = get_str(&doc, "lock_digest");
        let mut bad: Option<String> = None;
        if id.is_empty() || !is_hex64(&dig) { bad = Some("缺合法 id/lock_digest".to_string()); }
        else {
            match crate::input_lock::compute_lock_digest(&doc) {
                Ok(calc) if calc == dig => {}
                Ok(_) => bad = Some("lock_digest 复算不符（锁被改/损坏）".to_string()),
                Err(_) => bad = Some("lock_digest 无法复算".to_string()),
            }
        }
        if let Some(msg) = bad {
            s.blocker("NF-CI-007", &rel, format!("输入锁 {id} {msg}：不计入依赖（unknown，不假安全）"));
            continue;
        }
        let mut entries: Vec<LockEntry> = Vec::new();
        let mut entries_bad = false;
        for e in doc.get("entries").and_then(Value::as_array).cloned().unwrap_or_default() {
            let slot = get_str(&e, "slot");
            let kind = get_str(&e, "kind");
            let dg = get_str(&e, "digest");
            if slot.is_empty() || !is_hex64(&dg) { entries_bad = true; continue; }
            entries.push(LockEntry { slot, kind, digest: dg, uri: get_str(&e, "uri"), source: get_str(&e, "source") });
        }
        if entries_bad {
            s.blocker("NF-CI-007", &rel, format!("输入锁 {id} 有 entry 缺 slot 或 digest 非法（部分依赖 unknown）"));
        }
        let art = s.add_art("input_lock", &id, &dig, &rel);
        s.locks.push(LockRec { art, entries });
        s.bump("locks");
    }

    // ---- datasets
    for p in list_json_dir(&root.join("datasets")) {
        let rel = rel_of(root, &p);
        let Some(doc) = read_json_file(&p) else { s.blocker("NF-CI-007", &rel, "dataset 文件不是合法 JSON（unknown）"); continue; };
        if doc.get("schema").and_then(Value::as_str) != Some("nf-dataset/1") { s.blocker("NF-CI-007", &rel, "dataset 文件 schema 不是 nf-dataset/1（unknown）"); continue; }
        let id = get_str(&doc, "id");
        let digest = get_str(&doc, "dataset_digest");
        if id.is_empty() || !is_hex64(&digest) { s.blocker("NF-CI-007", &rel, "dataset 缺 id/dataset_digest（unknown）"); continue; }
        let art = s.add_art("dataset", &id, &digest, &rel);
        s.datasets.push(DatasetRec { art, id, digest, slot: get_str(&doc, "slot"), source_digest: get_str(&doc, "source_digest") });
        s.bump("datasets");
    }

    // ---- dataset slots
    for p in list_json_dir(&root.join("dataset-slots")) {
        let rel = rel_of(root, &p);
        let Some(doc) = read_json_file(&p) else { s.blocker("NF-CI-007", &rel, "dataset-slot 文件不是合法 JSON（unknown）"); continue; };
        if doc.get("schema").and_then(Value::as_str) != Some("nf-dataset-slot/1") { continue; }
        let slot = doc.get("id").and_then(Value::as_str).map(str::to_string).unwrap_or_else(|| p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string());
        let dd = get_str(&doc, "dataset_digest");
        if slot.is_empty() || !is_hex64(&dd) { s.blocker("NF-CI-007", &rel, "dataset-slot 缺 id/dataset_digest（unknown）"); continue; }
        let art = s.add_art("dataset_slot", &slot, &dd, &rel);
        s.dataset_slots.push(DatasetSlotRec { art, slot, dataset_id: get_str(&doc, "dataset_id"), dataset_digest: dd });
        s.bump("dataset_slots");
    }

    // ---- dataset bindings
    for p in list_json_dir(&root.join("dataset-bindings")) {
        let rel = rel_of(root, &p);
        let Some(doc) = read_json_file(&p) else { s.blocker("NF-CI-007", &rel, "dataset-binding 文件不是合法 JSON（unknown）"); continue; };
        if doc.get("schema").and_then(Value::as_str) != Some("nf-dataset-binding/1") { continue; }
        let id = get_str(&doc, "id");
        let digest = get_str(&doc, "binding_digest");
        if id.is_empty() || !is_hex64(&digest) { s.blocker("NF-CI-007", &rel, "dataset-binding 缺 id/binding_digest（unknown）"); continue; }
        let art = s.add_art("dataset_binding", &id, &digest, &rel);
        s.bindings.push(BindingRec { art, id, slot: get_str(&doc, "slot") });
        s.bump("dataset_bindings");
    }

    // ---- computed numbers
    for p in list_json_dir(&root.join("computed-numbers")) {
        let rel = rel_of(root, &p);
        let Some(doc) = read_json_file(&p) else { s.blocker("NF-CI-007", &rel, "computed-number 文件不是合法 JSON（unknown）"); continue; };
        if doc.get("schema").and_then(Value::as_str) != Some("nf-computed-number/1") { s.blocker("NF-CI-007", &rel, "computed-number schema 不是 nf-computed-number/1（unknown）"); continue; }
        let id = get_str(&doc, "id");
        let digest = get_str(&doc, "computed_digest");
        if id.is_empty() || !is_hex64(&digest) { s.blocker("NF-CI-007", &rel, "computed-number 缺 id/computed_digest（unknown）"); continue; }
        let q = doc.get("quantity").cloned().unwrap_or(Value::Null);
        let q_disp = q.get("display_digest").and_then(Value::as_str).filter(|x| is_hex64(x)).map(str::to_string);
        let q_id = q.get("id").and_then(Value::as_str).map(str::to_string);
        let art = s.add_art("computed_number", &id, &digest, &rel);
        s.computed.push(ComputedRec { art, id, digest, dataset_id: get_str(&doc, "dataset_id"), dataset_digest: get_str(&doc, "dataset_digest"), slot: get_str(&doc, "slot"), quantity_display_digest: q_disp, quantity_id: q_id });
        s.bump("computed");
    }

    // ---- point units (head = highest vN.json under point-units/<id>/)
    let pu_dir = root.join("point-units");
    if let Ok(rd) = fs::read_dir(&pu_dir) {
        let mut dirs: Vec<PathBuf> = rd.flatten().map(|e| e.path()).filter(|p| p.is_dir()).collect();
        dirs.sort();
        for d in dirs {
            let mut best: Option<(i64, PathBuf)> = None;
            if let Ok(rd2) = fs::read_dir(&d) {
                for e in rd2.flatten() {
                    let p = e.path();
                    let Some(name) = p.file_name().and_then(|x| x.to_str()) else { continue; };
                    if let Some(num) = name.strip_prefix('v').and_then(|x| x.strip_suffix(".json")).and_then(|x| x.parse::<i64>().ok()) {
                        if best.as_ref().map(|(b, _)| num > *b).unwrap_or(true) { best = Some((num, p)); }
                    }
                }
            }
            let Some((_, p)) = best else { continue; };
            let rel = rel_of(root, &p);
            let Some(doc) = read_json_file(&p) else { s.blocker("NF-CI-007", &rel, "point-unit 文件不是合法 JSON（unknown）"); continue; };
            if doc.get("schema").and_then(Value::as_str) != Some("nf-point-unit/1") { continue; }
            let id = doc.get("id").and_then(Value::as_str).map(str::to_string).or_else(|| d.file_name().and_then(|x| x.to_str()).map(str::to_string)).unwrap_or_default();
            let digest = get_str(&doc, "point_digest");
            if id.is_empty() || !is_hex64(&digest) { s.blocker("NF-CI-007", &rel, "point-unit 缺 id/point_digest（unknown）"); continue; }
            let mut input_digests = Vec::new();
            if let Some(arr) = doc.pointer("/source/input_refs").and_then(Value::as_array) {
                for r in arr {
                    if let Some(dg) = r.get("digest").and_then(Value::as_str).filter(|x| is_hex64(x)) { input_digests.push(dg.to_string()); }
                    else if let Some(dg) = r.as_str().filter(|x| is_hex64(x)) { input_digests.push(dg.to_string()); }
                }
            }
            let art = s.add_art("point_unit", &id, &digest, &rel);
            let version = doc.get("version").and_then(Value::as_i64).unwrap_or(1);
            s.points.push(PointRec { art, id, digest, version, input_digests });
            s.bump("points");
        }
    }

    // ---- projection graphs
    for p in list_json_dir(&root.join("projections")) {
        let rel = rel_of(root, &p);
        let Some(doc) = read_json_file(&p) else { s.blocker("NF-CI-007", &rel, "projection graph 不是合法 JSON（unknown）"); continue; };
        if doc.get("schema").and_then(Value::as_str) != Some("nf-projection-graph/1") { continue; }
        let id = get_str(&doc, "id");
        let dig = get_str(&doc, "projection_digest");
        let mut bad: Option<String> = None;
        if id.is_empty() || !is_hex64(&dig) { bad = Some("缺 id/projection_digest".to_string()); }
        else { match crate::projection_graph::projection_digest_of(&doc) { Ok(c) if c == dig => {}, Ok(_) => bad = Some("projection_digest 复算不符（被改/损坏）".to_string()), Err(_) => bad = Some("projection_digest 无法复算".to_string()) } }
        if let Some(msg) = bad { s.blocker("NF-CI-007", &rel, format!("projection graph {id} {msg}：不计入依赖（unknown）")); continue; }
        let mut sources = Vec::new();
        for so in doc.get("sources").and_then(Value::as_array).cloned().unwrap_or_default() {
            sources.push(SourceRec { id: get_str(&so, "id"), kind: get_str(&so, "kind"), ref_id: get_str(&so, "ref"), digest: get_str(&so, "source_digest"), version: so.get("version").and_then(Value::as_i64).unwrap_or(1) });
        }
        let mut placements = Vec::new();
        for pl in doc.get("placements").and_then(Value::as_array).cloned().unwrap_or_default() {
            let pid = get_str(&pl, "id");
            placements.push(PlacementRec { id: pid.clone(), form: get_str(&pl, "form"), unit_id: get_str(&pl, "unit_id"), path: get_str(&pl, "path"), source_id: get_str(&pl, "source_id"), source_digest: get_str(&pl, "source_digest") });
            if !pid.is_empty() { s.candidates.insert(format!("projection_graph:{id}:placement:{pid}")); }
        }
        let art = s.add_art("projection_graph", &id, &dig, &rel);
        s.graphs.push(GraphRec { art, id, digest: dig, sources, placements });
        s.bump("graphs");
    }

    // ---- card decks
    for p in list_json_dir(&root.join("card-decks")) {
        let rel = rel_of(root, &p);
        let Some(doc) = read_json_file(&p) else { s.blocker("NF-CI-007", &rel, "card deck 不是合法 JSON（unknown）"); continue; };
        if doc.get("schema").and_then(Value::as_str) != Some("nf-card-deck/1") { continue; }
        let id = get_str(&doc, "id");
        let dig = get_str(&doc, "deck_digest");
        let mut bad: Option<String> = None;
        if id.is_empty() || !is_hex64(&dig) { bad = Some("缺 id/deck_digest".to_string()); }
        else { match strip_fields_sha(&doc, &["deck_digest", "created_at", "updated_at", "by"]) { Some(c) if c == dig => {}, Some(_) => bad = Some("deck_digest 复算不符（被改/损坏）".to_string()), None => bad = Some("deck_digest 无法复算".to_string()) } }
        if let Some(msg) = bad { s.blocker("NF-CI-007", &rel, format!("card deck {id} {msg}：不计入依赖（unknown）")); continue; }
        let mut cards = Vec::new();
        for c in doc.get("cards").and_then(Value::as_array).cloned().unwrap_or_default() {
            let cid = get_str(&c, "id");
            let mut refs = parse_refs(&c, &["source_refs", "entries"]);
            // source_refs is the primary; entries on sources card duplicates refs -> fine (dedupe by kind/ref)
            refs.sort_by(|a, b| (a.kind.clone(), a.ref_id.clone()).cmp(&(b.kind.clone(), b.ref_id.clone())));
            refs.dedup_by(|a, b| a.kind == b.kind && a.ref_id == b.ref_id && a.digest == b.digest);
            cards.push(CardRec { id: cid.clone(), role: get_str(&c, "role"), ordinal: c.get("ordinal").and_then(Value::as_i64).unwrap_or(0), refs });
            if !cid.is_empty() { s.candidates.insert(format!("card_deck:{id}:card:{cid}")); }
        }
        let sg = doc.get("source_graph").cloned().unwrap_or(Value::Null);
        let art = s.add_art("card_deck", &id, &dig, &rel);
        s.decks.push(DeckRec { art, id, digest: dig, graph_id: get_str(&sg, "id"), graph_digest: get_str(&sg, "digest"), cards });
        s.bump("decks");
    }

    // ---- qa sets
    for p in list_json_dir(&root.join("qa-sets")) {
        let rel = rel_of(root, &p);
        let Some(doc) = read_json_file(&p) else { s.blocker("NF-CI-007", &rel, "qa set 不是合法 JSON（unknown）"); continue; };
        if doc.get("schema").and_then(Value::as_str) != Some("nf-qa-set/1") { continue; }
        let id = get_str(&doc, "id");
        let dig = get_str(&doc, "set_digest");
        let mut bad: Option<String> = None;
        if id.is_empty() || !is_hex64(&dig) { bad = Some("缺 id/set_digest".to_string()); }
        else { match strip_fields_sha(&doc, &["set_digest", "created_at", "updated_at", "by"]) { Some(c) if c == dig => {}, Some(_) => bad = Some("set_digest 复算不符（被改/损坏）".to_string()), None => bad = Some("set_digest 无法复算".to_string()) } }
        if let Some(msg) = bad { s.blocker("NF-CI-007", &rel, format!("qa set {id} {msg}：不计入依赖（unknown）")); continue; }
        let mut items = Vec::new();
        for it in doc.get("items").and_then(Value::as_array).cloned().unwrap_or_default() {
            let iid = get_str(&it, "id");
            let refs = parse_refs(&it, &["source_refs"]);
            items.push(QaItemRec { id: iid.clone(), ordinal: it.get("ordinal").and_then(Value::as_i64).unwrap_or(0), refs });
            if !iid.is_empty() { s.candidates.insert(format!("qa_set:{id}:item:{iid}")); }
        }
        let sg = doc.get("source_graph").cloned().unwrap_or(Value::Null);
        let art = s.add_art("qa_set", &id, &dig, &rel);
        s.qasets.push(QaRec { art, id, digest: dig, graph_id: get_str(&sg, "id"), graph_digest: get_str(&sg, "digest"), items });
        s.bump("qa_sets");
    }

    // ---- consistency reports
    for p in list_json_dir(&root.join("consistency-reports")) {
        let rel = rel_of(root, &p);
        let Some(doc) = read_json_file(&p) else { s.blocker("NF-CI-007", &rel, "consistency report 不是合法 JSON（unknown）"); continue; };
        if doc.get("schema").and_then(Value::as_str) != Some("nf-consistency-report/1") { continue; }
        let id = get_str(&doc, "id");
        let dig = get_str(&doc, "report_digest");
        if id.is_empty() || !is_hex64(&dig) { s.blocker("NF-CI-007", &rel, "consistency report 缺 id/report_digest（unknown）"); continue; }
        let graph_id = doc.pointer("/source_graph/id").and_then(Value::as_str).map(str::to_string).unwrap_or_default();
        let inputs = parse_refs(&doc, &["inputs"]);
        let art = s.add_art("consistency_report", &id, &dig, &rel);
        s.consistency.push(ConsistencyRec { art, id, digest: dig, graph_id, inputs });
        s.bump("consistency_reports");
    }

    // ---- orders
    for p in list_json_dir(&root.join("orders")) {
        let rel = rel_of(root, &p);
        let Some(doc) = read_json_file(&p) else { s.blocker("NF-CI-007", &rel, "order 不是合法 JSON（unknown）"); continue; };
        if doc.get("schema").and_then(Value::as_str) != Some("nf-production-order/1") { continue; }
        let id = get_str(&doc, "id");
        if id.is_empty() || !valid_target_id(&id) { s.blocker("NF-CI-007", &rel, "order 缺合法 id（unknown）"); continue; }
        let digest = digest_value(&doc).unwrap_or_default();
        if !is_hex64(&digest) { s.blocker("NF-CI-007", &rel, "order digest 无法计算（unknown）"); continue; }
        let mut inputs = Vec::new();
        for i in doc.get("inputs").and_then(Value::as_array).cloned().unwrap_or_default() {
            inputs.push(OrderInput { slot: get_str(&i, "slot"), kind: get_str(&i, "kind"), digest: get_str(&i, "digest"), uri: get_str(&i, "uri") });
        }
        let recipe_id = doc.pointer("/recipe/id").and_then(Value::as_str).map(str::to_string).unwrap_or_default();
        let recipe_digest = doc.pointer("/recipe/digest").and_then(Value::as_str).map(str::to_string).unwrap_or_default();
        let form_id = doc.pointer("/delivery_form/id").and_then(Value::as_str).map(str::to_string).unwrap_or_default();
        let form_digest = doc.pointer("/delivery_form/form_digest").and_then(Value::as_str).map(str::to_string).unwrap_or_default();
        let target_form = doc.pointer("/targets/0/form").and_then(Value::as_str).map(str::to_string).unwrap_or_default();
        let mut run_dirs = Vec::new();
        for r in doc.get("runs").and_then(Value::as_array).cloned().unwrap_or_default() {
            if let Some(rd) = r.get("run_dir").and_then(Value::as_str) { run_dirs.push(rd.replace('\\', "/").trim_end_matches('/').to_string()); }
        }
        let art = s.add_art("order", &id, &digest, &rel);
        s.orders.push(OrderRec { art, id, digest, inputs, recipe_id, recipe_digest, form_id, form_digest, target_form, run_dirs });
        s.bump("orders");
    }

    // ---- runs (provenance → input slot / recipe / asset → output artifact + fragments)
    let runs_dir = root.join("runs");
    if let Ok(rd) = fs::read_dir(&runs_dir) {
        let mut o_dirs: Vec<PathBuf> = rd.flatten().map(|e| e.path()).filter(|p| p.is_dir()).collect();
        o_dirs.sort();
        for od in o_dirs {
            let order_id_dir = od.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string();
            let Ok(rd2) = fs::read_dir(&od) else { continue; };
            let mut r_dirs: Vec<PathBuf> = rd2.flatten().map(|e| e.path()).filter(|p| p.is_dir()).collect();
            r_dirs.sort();
            for rdir in r_dirs {
                let rel = rel_of(root, &rdir);
                let prov_path = rdir.join("provenance.json");
                if !prov_path.is_file() { continue; }
                let Some(prov) = read_json_file(&prov_path) else { s.blocker("NF-CI-007", &format!("{rel}/provenance.json"), "run provenance.json 不是合法 JSON（该 run output 依赖 unknown）"); continue; };
                let run_doc = read_json_file(&rdir.join("run.json")).unwrap_or(Value::Null);
                let run_name = rdir.file_name().and_then(|x| x.to_str()).unwrap_or("run").to_string();
                let run_id = run_doc.get("run_id").and_then(Value::as_str).map(str::to_string).unwrap_or_else(|| run_name.clone());
                let order_id = run_doc.pointer("/order_ref/order_id").and_then(Value::as_str).map(str::to_string).unwrap_or_else(|| order_id_dir.clone());
                let run_key = format!("{order_id}/{run_name}");
                let result_artifact = prov.get("artifact").and_then(Value::as_str).unwrap_or("result.md").to_string();
                let artifact_digest = prov.get("artifact_digest").and_then(Value::as_str).filter(|x| is_hex64(x)).map(str::to_string).unwrap_or_default();
                let mut fragments = Vec::new();
                for f in prov.get("fragments").and_then(Value::as_array).cloned().unwrap_or_default() {
                    let fid = get_str(&f, "fragment_id");
                    let td = get_str(&f, "text_digest");
                    if fid.is_empty() || !is_hex64(&td) { continue; }
                    fragments.push(FragRec { id: fid.clone(), artifact: f.get("artifact").and_then(Value::as_str).map(str::to_string).unwrap_or_else(|| result_artifact.clone()), text_digest: td, start: f.get("start").and_then(Value::as_i64).unwrap_or(0), end: f.get("end").and_then(Value::as_i64).unwrap_or(0) });
                    s.candidates.insert(format!("run_output:{run_key}:fragment:{fid}"));
                }
                let mut entities = Vec::new();
                for e in prov.get("entities").and_then(Value::as_array).cloned().unwrap_or_default() {
                    entities.push(EntityRec { id: get_str(&e, "id"), kind: get_str(&e, "kind"), slot: get_str(&e, "slot"), digest: e.get("digest").and_then(Value::as_str).map(str::to_string).unwrap_or_default() });
                }
                let mut edges = Vec::new();
                for e in prov.get("edges").and_then(Value::as_array).cloned().unwrap_or_default() {
                    edges.push(EdgeRec { from: get_str(&e, "from"), rel: get_str(&e, "rel"), role: get_str(&e, "role"), to: get_str(&e, "to") });
                }
                let output_form = s.orders.iter().find(|o| o.id == order_id).map(|o| {
                    if !o.form_id.is_empty() { o.form_id.clone() } else if !o.target_form.is_empty() { o.target_form.clone() } else { "output".to_string() }
                }).unwrap_or_else(|| "output".to_string());
                let art = Art { kind: "run_output".to_string(), id: run_key.clone(), digest: if artifact_digest.is_empty() { None } else { Some(artifact_digest.clone()) }, path: format!("{rel}/provenance.json") };
                s.artifacts.push(art.clone());
                s.runs.push(RunRec { art, id: run_key, run_dir: rel, order_id, run_id, output_form, result_artifact, artifact_digest, fragments, entities, edges });
                s.bump("runs");
            }
        }
    }

    // ---- persisted previews (optional dirs; not part of V6-37 standard storage but honored if user saved preview JSON)
    for dirname in ["previews", "form-previews"] {
        for p in list_json_dir(&root.join(dirname)) {
            let rel = rel_of(root, &p);
            let Some(doc) = read_json_file(&p) else { s.blocker("NF-CI-007", &rel, "preview 文件不是合法 JSON（unknown）"); continue; };
            if doc.get("schema").and_then(Value::as_str) != Some("nf-form-preview/1") { continue; }
            let pid = get_str(&doc, "id");
            let pd = get_str(&doc, "preview_digest");
            let ak = doc.pointer("/artifact/kind").and_then(Value::as_str).map(str::to_string).unwrap_or_default();
            let ai = doc.pointer("/artifact/id").and_then(Value::as_str).map(str::to_string).unwrap_or_default();
            let ad = doc.pointer("/artifact/digest").and_then(Value::as_str).map(str::to_string).unwrap_or_default();
            if pid.is_empty() || !is_hex64(&pd) || ak.is_empty() || ai.is_empty() || !is_hex64(&ad) { s.blocker("NF-CI-007", &rel, "preview 缺 id/preview_digest/artifact(kind,id,digest)（unknown）"); continue; }
            s.previews.push(PreviewRec { id: pid, digest: pd, form_id: get_str(&doc, "form_id"), artifact_kind: ak, artifact_id: ai, artifact_digest: ad, path: rel });
            s.bump("previews");
        }
    }

    s
}

// ---------------------------------------------------------------- analysis

struct AffectedBuilder {
    items: Vec<Value>,
    seen: BTreeMap<String, usize>,
    graphs: BTreeSet<String>,
    decks: BTreeSet<String>,
    qasets: BTreeSet<String>,
    orders: BTreeMap<String, Value>,
}

impl AffectedBuilder {
    fn new() -> Self { AffectedBuilder { items: Vec::new(), seen: BTreeMap::new(), graphs: BTreeSet::new(), decks: BTreeSet::new(), qasets: BTreeSet::new(), orders: BTreeMap::new() } }
    #[allow(clippy::too_many_arguments)]
    fn push(&mut self, key: &str, kind: &str, form: Option<&str>, path: &str, unit_id: Option<&str>, id: &str, source_id: Option<&str>, old_digest: Option<&str>, new_digest: Option<&str>, reason: &str, rebuild_op: &str, art: &Art, locator: Option<&str>) {
        if self.seen.contains_key(key) { return; }
        let state = if new_digest.is_some() { "proposed" } else { "unknown" };
        let v = json!({
            "key": key, "kind": kind, "form": form, "path": path, "unit_id": unit_id, "id": id, "source_id": source_id,
            "old_digest": old_digest, "new_digest": new_digest, "new_digest_state": state,
            "reason": reason, "rebuild_op": rebuild_op, "artifact": art.to_value(), "locator": locator
        });
        self.seen.insert(key.to_string(), self.items.len());
        self.items.push(v);
    }
}

fn change_reason_kind(kind: &str, derived: bool) -> (String, &'static str) {
    match kind {
        "input" => ("input_slot_changed".to_string(), "input"),
        "dataset" => (if derived { "upstream_dataset_changed".to_string() } else { "dataset_changed".to_string() }, "dataset"),
        "point" => (if derived { "upstream_input_changed".to_string() } else { "point_changed".to_string() }, "point"),
        "computed" => (if derived { "upstream_dataset_changed".to_string() } else { "computed_changed".to_string() }, "computed"),
        "quantity" => ("quantity_changed".to_string(), "computed"),
        "recipe" => ("recipe_changed".to_string(), "order"),
        "asset" => ("asset_changed".to_string(), "order"),
        _ => ("source_changed".to_string(), "other"),
    }
}

fn target_exists(scan: &Scanned, c: &Change, tid: &str) -> bool {
    match c.kind.as_str() {
        "point" => scan.points.iter().any(|p| p.id == tid),
        "computed" => scan.computed.iter().any(|x| x.id == tid),
        "quantity" => scan.computed.iter().any(|x| x.id == tid || x.quantity_id.as_deref() == Some(tid)),
        "dataset" => scan.datasets.iter().any(|x| x.id == tid),
        "input" => scan.locks.iter().any(|l| l.entries.iter().any(|e| e.slot == tid))
            || scan.orders.iter().any(|o| o.inputs.iter().any(|i| i.slot == tid))
            || scan.datasets.iter().any(|d| d.slot == tid)
            || scan.dataset_slots.iter().any(|x| x.slot == tid),
        _ => true,
    }
}

fn analyze_report(root: &Path, changes: &[Change], mode: &str, at: &str, diff_meta: Option<Value>) -> Result<Value, CoreError> {
    let scan = scan_root(root);
    let mut warnings: Vec<Value> = scan.warnings.clone();
    let mut blockers: Vec<Value> = scan.blockers.clone();
    for c in changes {
        let tid = c.target_id();
        if !target_exists(&scan, c, &tid) {
            return Err(err_at("NF-CI-005", "$.change.target", format!("unknown target：root 中找不到 {} {}", c.kind, c.target)));
        }
    }

    // ---- state maps
    let mut point_states: BTreeMap<String, Option<String>> = BTreeMap::new();
    let mut computed_states: BTreeMap<String, Option<String>> = BTreeMap::new();
    let mut quantity_states: BTreeMap<String, Option<String>> = BTreeMap::new(); // keyed by computed id
    let mut dataset_states: BTreeMap<String, Option<String>> = BTreeMap::new();
    let mut a_dslots: BTreeSet<String> = BTreeSet::new();
    let mut a_bindings: BTreeSet<String> = BTreeSet::new();
    let mut a_orders: BTreeMap<String, Value> = BTreeMap::new(); // order id -> {reason, target, old, new}
    let mut a_consistency: BTreeSet<String> = BTreeSet::new();
    let mut input_slot_hits: BTreeMap<(String, String), (String, Option<String>, String)> = BTreeMap::new(); // (lock_id, slot)->(old,new,reason)
    let mut run_input_hits: BTreeMap<String, (String, String, Option<String>, String)> = BTreeMap::new(); // run id -> (slot, old, new, reason)
    let mut run_source_hits: BTreeMap<String, String> = BTreeMap::new(); // run id -> reason (recipe/asset/form)
    let mut recipe_digest_hits: BTreeSet<String> = BTreeSet::new();

    // ---- direct changes
    for c in changes {
        let tid = c.target_id();
        match c.kind.as_str() {
            "point" => {
                point_states.entry(tid.clone()).or_insert_with(|| c.new_digest.clone());
                if let Some(p) = scan.points.iter().find(|p| p.id == tid) {
                    if let Some(new) = &c.new_digest {
                        if &p.digest == new && c.old_digest.as_deref() != Some(p.digest.as_str()) { warnings.push(issue("NF-CI-043", "$.change.old_digest", format!("point {tid} 当前 digest 已是 new_digest（可能已应用）；下游仍按记录 digest 比较"))); }
                        else if c.old_digest.as_deref() != Some(p.digest.as_str()) { warnings.push(issue("NF-CI-043", "$.change.old_digest", format!("point {tid} 当前 digest {} 与 change.old_digest {} 不同（proposed 预演仍按 new_digest 比较）", p.digest, c.old_digest.clone().unwrap_or_default()))); }
                    }
                }
            }
            "computed" => {
                computed_states.entry(tid.clone()).or_insert_with(|| c.new_digest.clone());
                if let Some(cr) = scan.computed.iter().find(|x| x.id == tid) {
                    if let Some(new) = &c.new_digest {
                        if &cr.digest != new { /* normal proposed */ }
                        else if c.old_digest.as_deref() != Some(cr.digest.as_str()) { warnings.push(issue("NF-CI-043", "$.change.old_digest", format!("computed {tid} 当前 digest 已是 new_digest（可能已应用）"))); }
                    }
                }
            }
            "quantity" => {
                // target may be computed id or quantity.id
                let mut targets: Vec<String> = Vec::new();
                for cr in &scan.computed {
                    if cr.id == tid || cr.quantity_id.as_deref() == Some(tid.as_str()) { targets.push(cr.id.clone()); }
                }
                for cid in targets { quantity_states.entry(cid).or_insert_with(|| c.new_digest.clone()); }
            }
            "dataset" => {
                dataset_states.entry(tid.clone()).or_insert_with(|| c.new_digest.clone());
                if let (Some(ds), Some(new)) = (scan.datasets.iter().find(|d| d.id == tid), &c.new_digest) {
                    if &ds.digest != new && c.old_digest.as_deref() != Some(ds.digest.as_str()) {
                        warnings.push(issue("NF-CI-043", "$.change.old_digest", format!("dataset {tid} 当前 dataset_digest {} 与 change.old_digest {} 不同（预演仍按 new_digest 比较）", ds.digest, c.old_digest.clone().unwrap_or_default())));
                    }
                }
            }
            "input" => {
                let old = c.old_digest.clone();
                // lock entries for this slot
                for l in &scan.locks {
                    for e in &l.entries {
                        if e.slot != tid { continue; }
                        if let Some(o) = &old { if &e.digest != o { /* slot reused with different digest: still the slot's dependency */ } }
                        let hit_new = c.new_digest.clone();
                        let affected = match &hit_new { Some(n) => &e.digest != n, None => true };
                        if affected { input_slot_hits.insert((l.art.id.clone(), e.slot.clone()), (e.digest.clone(), hit_new.clone(), "input_slot_changed".to_string())); }
                        match e.kind.as_str() {
                            "dataset" => {
                                let dsid = scan.datasets.iter().find(|d| d.digest == e.digest || e.uri.contains(&d.id)).map(|d| d.id.clone());
                                if let Some(id) = dsid { dataset_states.entry(id).or_insert_with(|| hit_new.clone()); }
                            }
                            _ => {}
                        }
                    }
                }
                // datasets fed by raw input digest / slot
                for ds in &scan.datasets {
                    if old.as_deref() == Some(ds.source_digest.as_str()) {
                        dataset_states.entry(ds.id.clone()).or_insert(None);
                    }
                }
                // points derived from this input digest
                if let Some(o) = &old {
                    for p in &scan.points { if p.input_digests.iter().any(|d| d == o) { point_states.entry(p.id.clone()).or_insert(None); } }
                }
                // orders whose inputs match slot
                for o in &scan.orders {
                    for i in &o.inputs {
                        if i.slot != tid { continue; }
                        if let Some(od) = &old { if &i.digest != od { continue; } }
                        let is_new = c.new_digest.as_deref() == Some(i.digest.as_str());
                        if !is_new {
                            a_orders.insert(o.id.clone(), json!({"reason": "order_depends_on_changed_input", "target": tid, "old": i.digest, "new": c.new_digest}));
                        }
                    }
                }
                // runs via provenance entities
                for r in &scan.runs {
                    for ent in &r.entities {
                        if ent.kind != "input" { continue; }
                        let slot_match = ent.slot == tid || ent.id == format!("entity:input:{tid}");
                        if !slot_match { continue; }
                        if let Some(od) = &old { if &ent.digest != od { continue; } }
                        if c.new_digest.as_deref() != Some(ent.digest.as_str()) {
                            run_input_hits.insert(r.id.clone(), (tid.clone(), ent.digest.clone(), c.new_digest.clone(), "output_depends_on_changed_input".to_string()));
                        }
                    }
                }
            }
            "recipe" => {
                for o in &scan.orders {
                    if o.recipe_id == tid && (c.old_digest.is_none() || c.old_digest.as_deref() == Some(o.recipe_digest.as_str())) {
                        if c.new_digest.as_deref() != Some(o.recipe_digest.as_str()) {
                            a_orders.insert(o.id.clone(), json!({"reason": "recipe_changed", "target": tid, "old": o.recipe_digest, "new": c.new_digest}));
                            for rd in &o.run_dirs {
                                if let Some(r) = scan.runs.iter().find(|r| &r.run_dir == rd || r.run_dir.ends_with(rd)) { run_source_hits.insert(r.id.clone(), "output_depends_on_changed_source".to_string()); }
                            }
                        }
                    }
                }
                // provenance recipe entities (runs whose order link is missing/renamed)
                if let Some(od) = &c.old_digest {
                    for r in &scan.runs {
                        for ent in &r.entities {
                            if ent.kind == "recipe" && &ent.digest == od { run_source_hits.insert(r.id.clone(), "output_depends_on_changed_source".to_string()); }
                        }
                    }
                }
            }
            "asset" => {
                for r in &scan.runs {
                    let mut hit = false;
                    for ent in &r.entities {
                        if ent.kind != "asset" { continue; }
                        let id_match = ent.id == format!("entity:asset:{tid}") || ent.id == tid || ent.id.ends_with(&format!(":{tid}"));
                        let dg_match = c.old_digest.as_deref().map(|o| ent.digest == o).unwrap_or(false);
                        if id_match || dg_match { hit = true; }
                    }
                    if hit && c.new_digest.as_deref() != Some("") { run_source_hits.entry(r.id.clone()).or_insert_with(|| "output_depends_on_changed_source".to_string()); }
                }
            }
            "form" => {
                for o in &scan.orders {
                    if o.form_id == tid || o.target_form == tid {
                        if c.old_digest.is_none() || c.old_digest.as_deref() == Some(o.form_digest.as_str()) {
                            if c.new_digest.as_deref() != Some(o.form_digest.as_str()) {
                                a_orders.insert(o.id.clone(), json!({"reason": "form_changed", "target": tid, "old": o.form_digest, "new": c.new_digest}));
                                for rd in &o.run_dirs {
                                    if let Some(r) = scan.runs.iter().find(|r| &r.run_dir == rd || r.run_dir.ends_with(rd)) { run_source_hits.insert(r.id.clone(), "output_depends_on_changed_source".to_string()); }
                                }
                            }
                        }
                    }
                }
            }
            _ => {}
        }
    }

    // ---- propagation (dataset → computed / dataset_slot / binding / orders)
    let mut changed = true;
    let mut rounds = 0;
    while changed && rounds < 32 {
        changed = false; rounds += 1;
        let ds_states = dataset_states.clone();
        for (dsid, newopt) in &ds_states {
            let Some(ds) = scan.datasets.iter().find(|d| &d.id == dsid) else { continue; };
            for cr in &scan.computed {
                if &cr.dataset_id != dsid { continue; }
                let is_fresh = match newopt { Some(n) => &cr.dataset_digest == n, None => false };
                if !is_fresh && !computed_states.contains_key(&cr.id) {
                    computed_states.insert(cr.id.clone(), None);
                    changed = true;
                }
            }
            for sl in &scan.dataset_slots {
                if &sl.dataset_id != dsid { continue; }
                let is_fresh = match newopt { Some(n) => &sl.dataset_digest == n, None => false };
                if !is_fresh && a_dslots.insert(sl.slot.clone()) { changed = true; }
            }
            for b in &scan.bindings {
                if &b.slot == &ds.slot && a_bindings.insert(b.id.clone()) { changed = true; }
            }
            for o in &scan.orders {
                for i in &o.inputs {
                    let ref_match = i.uri.contains(dsid) || Some(i.digest.as_str()) == newopt.as_deref() || i.digest == ds.digest || (i.uri.ends_with(&format!("/{}", dsid)) || i.uri.ends_with(&format!("dataset/{}", dsid)));
                    if !ref_match { continue; }
                    let is_fresh = match newopt { Some(n) => &i.digest == n, None => false };
                    if !is_fresh && !a_orders.contains_key(&o.id) {
                        a_orders.insert(o.id.clone(), json!({"reason": "order_depends_on_changed_input", "target": dsid, "old": i.digest, "new": newopt}));
                        changed = true;
                    }
                }
            }
        }
        // direct computed_change: computed number entry affected; sources via computed_states (see below)
    }

    // ---- build source identity → expected new digest map
    let mut source_new: BTreeMap<(String, String), Option<String>> = BTreeMap::new();
    for (pid, newopt) in &point_states { source_new.insert(("point_unit".to_string(), pid.clone()), newopt.clone()); }
    for (cid, newopt) in &computed_states {
        source_new.entry(("computed_number".to_string(), cid.clone())).or_insert_with(|| newopt.clone());
        source_new.entry(("quantity".to_string(), cid.clone())).or_insert(None);
    }
    for (cid, newopt) in &quantity_states { source_new.insert(("quantity".to_string(), cid.clone()), newopt.clone()); }

    // helper: does a graph/card edge (kind, ref, recorded digest) hit an affected source?
    let edge_hit = |kind: &str, ref_id: &str, recorded: &str, targeted_computed: &BTreeMap<String, Option<String>>| -> Option<Option<String>> {
        if let Some(newopt) = source_new.get(&(kind.to_string(), ref_id.to_string())) {
            let affected = match newopt { Some(n) => recorded != n.as_str(), None => true };
            if affected { return Some(newopt.clone()); }
            return None;
        }
        // direct computed change: quantity source of the same computed number is stale if its recorded display digest != current quantity display
        if kind == "quantity" {
            if let Some(Some(_)) = targeted_computed.get(ref_id) {
                if let Some(cr) = scan.computed.iter().find(|c| c.id == ref_id) {
                    if let Some(cur) = &cr.quantity_display_digest {
                        if recorded != cur.as_str() { return Some(Some(cur.clone())); }
                    }
                }
            }
        }
        None
    };

    // ---- graphs
    let mut a_graphs: BTreeSet<String> = BTreeSet::new();
    let mut a_sources: BTreeSet<(String, String)> = BTreeSet::new(); // (graph id, source id)
    let mut a_placements: BTreeSet<(String, String)> = BTreeSet::new();
    for g in &scan.graphs {
        for so in &g.sources {
            if let Some(newopt) = edge_hit(&so.kind, &so.ref_id, &so.digest, &computed_states) {
                a_sources.insert((g.id.clone(), so.id.clone()));
                a_graphs.insert(g.id.clone());
                let _ = newopt;
            }
        }
    }
    for g in &scan.graphs {
        for p in &g.placements {
            if a_sources.contains(&(g.id.clone(), p.source_id.clone())) {
                a_placements.insert((g.id.clone(), p.id.clone()));
                a_graphs.insert(g.id.clone());
            }
        }
    }

    // ---- entries builder
    let mut ab = AffectedBuilder::new();

    // point entries
    for (pid, newopt) in &point_states {
        let Some(pt) = scan.points.iter().find(|p| &p.id == pid) else { continue; };
        let affected = match newopt { Some(n) => &pt.digest != n, None => true };
        if !affected { continue; }
        let (reason, _) = change_reason_kind("point", newopt.is_none());
        ab.push(&format!("point_unit:{pid}"), "point", None, &format!("point-units/{pid}/v{}.json", pt.version), None, pid, Some(pid), Some(&pt.digest), newopt.as_deref(), &reason, "point-edit", &pt.art, None);
    }
    // computed entries
    for (cid, newopt) in &computed_states {
        let Some(cr) = scan.computed.iter().find(|x| &x.id == cid) else { continue; };
        let affected = match newopt { Some(n) => &cr.digest != n, None => true };
        if !affected { continue; }
        let (reason, _) = change_reason_kind("computed", newopt.is_none());
        ab.push(&format!("computed_number:{cid}"), "computed", None, &format!("computed-numbers/{cid}.json"), None, cid, Some(&cr.dataset_id), Some(&cr.digest), newopt.as_deref(), &reason, "stale-recompute", &cr.art, cr.quantity_display_digest.as_deref());
    }
    // dataset entries + slots + bindings
    for (dsid, newopt) in &dataset_states {
        let Some(ds) = scan.datasets.iter().find(|d| &d.id == dsid) else { continue; };
        let affected = match newopt { Some(n) => &ds.digest != n, None => true };
        if affected {
            let (reason, _) = change_reason_kind("dataset", newopt.is_none());
            ab.push(&format!("dataset:{dsid}"), "dataset", Some("dataset"), &format!("datasets/{dsid}.json"), Some("dataset"), dsid, Some(dsid), Some(&ds.digest), newopt.as_deref(), &reason, "dataset-import", &ds.art, None);
        }
    }
    for sl in &scan.dataset_slots {
        if a_dslots.contains(&sl.slot) {
            ab.push(&format!("dataset_slot:{}", sl.slot), "slot", Some("dataset"), &format!("dataset-slots/{}.json", sl.slot), Some("dataset"), &sl.slot, Some(&sl.dataset_id), Some(&sl.dataset_digest), None, "upstream_dataset_changed", "none", &sl.art, None);
        }
    }
    for b in &scan.bindings {
        if a_bindings.contains(&b.id) {
            ab.push(&format!("dataset_binding:{}", b.id), "slot", Some("dataset"), &format!("dataset-bindings/{}.json", b.id), Some(&b.slot), &b.id, Some(&b.slot), b.art.digest.as_deref(), None, "dataset_changed", "none", &b.art, None);
        }
    }
    // input slot entries
    for ((lock_id, slot), (old, newopt, reason)) in &input_slot_hits {
        if let Some(l) = scan.locks.iter().find(|l| &l.art.id == lock_id) {
            let path = format!("{}#entries[slot={slot}]", l.art.path);
            ab.push(&format!("input_lock:{lock_id}:slot:{slot}"), "slot", Some("input"), &path, None, slot, Some(slot), Some(old), newopt.as_deref(), reason, "none", &l.art, None);
        }
    }
    // graph sources & placements
    for g in &scan.graphs {
        for so in &g.sources {
            if a_sources.contains(&(g.id.clone(), so.id.clone())) {
                let newopt = source_new.get(&(so.kind.clone(), so.ref_id.clone())).cloned().flatten();
                ab.push(&format!("projection_graph:{}:source:{}", g.id, so.id), "source", None, &format!("sources[{}]", so.id), None, &so.id, Some(&so.id), Some(&so.digest), newopt.as_deref(), "source_digest_changed", "projection-reproject", &g.art, Some(&so.kind));
            }
        }
        for p in &g.placements {
            if a_placements.contains(&(g.id.clone(), p.id.clone())) {
                let newopt = g.sources.iter().find(|s| s.id == p.source_id).and_then(|so| source_new.get(&(so.kind.clone(), so.ref_id.clone())).cloned().flatten());
                let kind = match p.form.as_str() { "longform" => "segment", "cards" => "card", "qa" => "qa", _ => "slot" };
                ab.push(&format!("projection_graph:{}:placement:{}", g.id, p.id), kind, Some(&p.form), &p.path, Some(&p.unit_id), &p.id, Some(&p.source_id), Some(&p.source_digest), newopt.as_deref(), "source_digest_changed", "projection-reproject", &g.art, None);
            }
        }
        if a_graphs.contains(&g.id) { ab.graphs.insert(g.id.clone()); }
    }
    // deck cards & decks
    let mut a_decks: BTreeSet<String> = BTreeSet::new();
    for d in &scan.decks {
        let graph = scan.graphs.iter().find(|g| g.id == d.graph_id);
        let graph_changed = graph.map(|g| g.digest != d.graph_digest).unwrap_or(false);
        let graph_affected = a_graphs.contains(&d.graph_id);
        let mut hit_any = false;
        for c in &d.cards {
            for r in &c.refs {
                let hit: Option<Option<String>> = if r.kind == "projection_graph" {
                    if a_graphs.contains(&r.ref_id) { Some(None) } else { None }
                } else {
                    edge_hit(&r.kind, &r.ref_id, r.digest.as_deref().unwrap_or(""), &computed_states)
                };
                if let Some(newopt) = hit {
                    let newd = newopt.as_deref();
                    ab.push(&format!("card_deck:{}:card:{}", d.id, c.id), "card", Some("cards"), &format!("cards[{}]", c.ordinal), Some("cards"), &c.id, r.source_id.as_deref().or(Some(&r.kind)), r.digest.as_deref(), newd, "upstream_source_changed", "card-reproject", &d.art, Some(&format!("{}:{}", r.kind, r.ref_id)));
                    hit_any = true; break;
                }
            }
        }
        if hit_any || graph_affected || graph_changed { a_decks.insert(d.id.clone()); }
    }
    let mut a_qasets: BTreeSet<String> = BTreeSet::new();
    for q in &scan.qasets {
        let graph = scan.graphs.iter().find(|g| g.id == q.graph_id);
        let graph_changed = graph.map(|g| g.digest != q.graph_digest).unwrap_or(false);
        let graph_affected = a_graphs.contains(&q.graph_id);
        let mut hit_any = false;
        for it in &q.items {
            for r in &it.refs {
                let hit: Option<Option<String>> = if r.kind == "projection_graph" {
                    if a_graphs.contains(&r.ref_id) { Some(None) } else { None }
                } else {
                    edge_hit(&r.kind, &r.ref_id, r.digest.as_deref().unwrap_or(""), &computed_states)
                };
                if let Some(newopt) = hit {
                    let newd = newopt.as_deref();
                    ab.push(&format!("qa_set:{}:item:{}", q.id, it.id), "qa", Some("qa"), &format!("qa[{}]", it.ordinal), Some("answers"), &it.id, r.source_id.as_deref().or(Some(&r.kind)), r.digest.as_deref(), newd, "upstream_source_changed", "qa-reproject", &q.art, Some(&format!("{}:{}", r.kind, r.ref_id)));
                    hit_any = true; break;
                }
            }
        }
        if hit_any || graph_affected || graph_changed { a_qasets.insert(q.id.clone()); }
    }
    ab.decks = a_decks.clone();
    ab.qasets = a_qasets.clone();
    // consistency reports
    let cur_digest_of = |kind: &str, id: &str| -> Option<String> {
        match kind {
            "projection_graph" => scan.graphs.iter().find(|g| g.id == id).map(|g| g.digest.clone()),
            "card_deck" => scan.decks.iter().find(|d| d.id == id).map(|d| d.digest.clone()),
            "qa_set" => scan.qasets.iter().find(|q| q.id == id).map(|q| q.digest.clone()),
            _ => None,
        }
    };
    for cr in &scan.consistency {
        let mut hit = a_graphs.contains(&cr.graph_id)
            || a_decks.iter().any(|id| cr.inputs.iter().any(|r| r.ref_id == *id))
            || a_qasets.iter().any(|id| cr.inputs.iter().any(|r| r.ref_id == *id));
        for r in &cr.inputs {
            if let Some(cur) = cur_digest_of(&r.kind, &r.ref_id) {
                if r.digest.as_deref() != Some(cur.as_str()) {
                    // stale input reference: affected if artifact was changed since report
                    if a_graphs.contains(&r.ref_id) { hit = true; }
                }
            }
        }
        if hit {
            a_consistency.insert(cr.id.clone());
            ab.push(&format!("consistency_report:{}", cr.id), "consistency", None, &cr.art.path, None, &cr.id, Some(&cr.graph_id), Some(&cr.digest), None, "consistency_depends_on_artifact", "consistency-check", &cr.art, None);
        }
    }
    // derived previews for affected graph/deck/qaset
    let mut affected_art_forms: Vec<(String, String, String, String)> = Vec::new(); // kind,id,digest,form
    for g in &scan.graphs { if a_graphs.contains(&g.id) { affected_art_forms.push(("projection_graph".into(), g.id.clone(), g.digest.clone(), "longform".into())); } }
    for d in &scan.decks { if a_decks.contains(&d.id) { affected_art_forms.push(("card_deck".into(), d.id.clone(), d.digest.clone(), "cards".into())); } }
    for q in &scan.qasets { if a_qasets.contains(&q.id) { affected_art_forms.push(("qa_set".into(), q.id.clone(), q.digest.clone(), "qa".into())); } }
    for (ak, aid, adig, form) in &affected_art_forms {
        let preview_art = Art { kind: "preview".into(), id: format!("preview:{ak}:{aid}"), digest: None, path: format!("preview:{ak}/{aid}") };
        ab.push(&format!("preview:{ak}:{aid}"), "preview", Some(form), &format!("preview:{ak}/{aid}"), None, aid, Some(aid), Some(adig), None, "preview_depends_on_artifact", "preview-build", &preview_art, None);
    }
    // persisted previews (if artifact affected OR stale artifact.digest != current)
    for pv in &scan.previews {
        let art_affected = (pv.artifact_kind == "projection_graph" && a_graphs.contains(&pv.artifact_id))
            || (pv.artifact_kind == "card_deck" && a_decks.contains(&pv.artifact_id))
            || (pv.artifact_kind == "qa_set" && a_qasets.contains(&pv.artifact_id));
        let current = match pv.artifact_kind.as_str() {
            "projection_graph" => scan.graphs.iter().find(|g| g.id == pv.artifact_id).map(|g| g.digest.clone()),
            "card_deck" => scan.decks.iter().find(|d| d.id == pv.artifact_id).map(|d| d.digest.clone()),
            "qa_set" => scan.qasets.iter().find(|q| q.id == pv.artifact_id).map(|q| q.digest.clone()),
            _ => None,
        };
        let stale = current.as_deref() != Some(pv.artifact_digest.as_str());
        if art_affected || stale {
            let mut part = Art::default(); part.kind = "preview".into(); part.id = pv.id.clone(); part.digest = Some(pv.digest.clone()); part.path = pv.path.clone();
            ab.push(&format!("preview:doc:{}", pv.id), "preview", Some(&pv.form_id), &pv.path, None, &pv.id, Some(&pv.artifact_id), Some(&pv.artifact_digest), None, "preview_depends_on_artifact", "preview-build", &part, Some(&pv.artifact_kind));
        }
    }
    // orders
    for (oid, meta) in &a_orders {
        let Some(o) = scan.orders.iter().find(|o| &o.id == oid) else { continue; };
        let reason = meta.get("reason").and_then(Value::as_str).unwrap_or("order_depends_on_changed_input");
        let old = meta.get("old").and_then(Value::as_str);
        let newd = meta.get("new").and_then(Value::as_str);
        ab.push(&format!("order:{oid}"), "order", None, &format!("orders/{oid}.json"), None, oid, meta.get("target").and_then(Value::as_str), Some(old.unwrap_or(&o.digest)), newd, reason, "order-run", &o.art, None);
        ab.orders.insert(oid.clone(), meta.clone());
    }
    // run outputs (fragments + artifact-level)
    let mut run_reason_map: BTreeMap<String, (String, Option<String>, String)> = BTreeMap::new(); // run id -> (reason, new, slot/target)
    for (rid, (slot, _old, newopt, reason)) in &run_input_hits { run_reason_map.insert(rid.clone(), (reason.clone(), newopt.clone(), slot.clone())); }
    for (rid, reason) in &run_source_hits { run_reason_map.entry(rid.clone()).or_insert_with(|| (reason.clone(), None, String::new())); }
    for (rid, (reason, newopt, target)) in &run_reason_map {
        let Some(r) = scan.runs.iter().find(|r| &r.id == rid) else { continue; };
        let mut frag_hits: Vec<&FragRec> = Vec::new();
        for f in &r.fragments {
            let derived_from_target = r.edges.iter().any(|e| e.from == f.id && e.rel == "wasDerivedFrom" && ((!target.is_empty() && (e.role == format!("slot:{target}") || e.to == format!("entity:input:{target}"))) || (target.is_empty() && matches!(reason.as_str(), "output_depends_on_changed_source"))));
            let digest_match = !target.is_empty() && run_input_hits.get(rid).map(|(_, old, _, _)| old == &f.text_digest).unwrap_or(false);
            if derived_from_target || digest_match { frag_hits.push(f); }
        }
        for f in frag_hits {
            let out_path = format!("{}/{}", r.run_dir, f.artifact);
            let sid_opt = if target.is_empty() { None } else { Some(target.as_str()) };
            ab.push(&format!("run_output:{}:fragment:{}", r.id, f.id), "output", Some(&r.output_form), &out_path, None, &f.id, sid_opt, Some(&f.text_digest), newopt.as_deref(), reason, "order-run", &r.art, Some(&format!("{}@{}..{}+{}", f.id, f.start, f.end, f.artifact)));
        }
        let out_path = format!("{}/{}", r.run_dir, r.result_artifact);
        let sid_opt2 = if target.is_empty() { None } else { Some(target.as_str()) };
        ab.push(&format!("run_output:{}:artifact:{}", r.id, r.result_artifact), "output", Some(&r.output_form), &out_path, None, &r.result_artifact, sid_opt2, Some(&r.artifact_digest), None, reason, "order-run", &r.art, Some("provenance.artifact"));
    }

    // ---- summary / unaffected
    let affected: Vec<Value> = ab.items.clone();
    let mut by_kind: BTreeMap<String, i64> = BTreeMap::new();
    let mut by_form: BTreeMap<String, i64> = BTreeMap::new();
    let mut leaf_hit = 0i64;
    for a in &affected {
        *by_kind.entry(get_str(a, "kind")).or_insert(0) += 1;
        let f = a.get("form").and_then(Value::as_str).unwrap_or("none").to_string();
        *by_form.entry(f).or_insert(0) += 1;
        if let Some(k) = a.get("key").and_then(Value::as_str) {
            if scan.candidates.contains(k) { leaf_hit += 1; }
        }
    }
    let evaluated = scan.candidates.len() as i64;
    let unaffected_count = (evaluated - leaf_hit).max(0);

    if affected.is_empty() {
        warnings.push(issue("NF-CI-040", "$.affected", "本次 change 未命中任何依赖制品：explicit none（只代表已扫描并对上的引用为空，不代表未来新增引用也安全）"));
    }
    if !blockers.is_empty() {
        warnings.push(issue("NF-CI-044", "$.blockers", format!("分析时有 {} 条坏/缺失制品 blocker：相关依赖标为 unknown，未假安全（complete=false）", blockers.len())));
    }
    for c in changes {
        if matches!(c.kind.as_str(), "recipe" | "asset" | "form") {
            let hit_any = affected.iter().any(|a| a["artifact"]["kind"].as_str() == Some("order") || a["artifact"]["kind"].as_str() == Some("run_output"));
            if !hit_any { warnings.push(issue("NF-CI-040", "$.affected", format!("{} target {} 未被任何 order/run 引用：explicit none（模板/资产的其他依赖形态本轮未建模）", c.kind, c.target))); }
        }
    }
    // warning for unmodeled dependency types (input-lock/run exists but graph etc absent is fine)
    let _ = recipe_digest_hits;

    // ---- rebuild_plan
    let op_rank = |op: &str| -> i64 {
        match op { "projection-reproject" => 10, "card-reproject" => 20, "qa-reproject" => 30, "consistency-check" => 40, "preview-build" => 50, "order-run" => 60, "dataset-import" => 70, "stale-recompute" => 80, "point-edit" => 90, _ => 999 }
    };
    let mut groups: BTreeMap<(i64, String, String, String), Value> = BTreeMap::new();
    let mut add_to_group = |g: &mut BTreeMap<(i64, String, String, String), Value>, op: &str, art: &Value, key: &str, expected: Option<&str>| {
        let akind = get_str(art, "kind");
        let aid = get_str(art, "id");
        let k = (op_rank(op), op.to_string(), akind.clone(), aid.clone());
        let e = g.entry(k).or_insert_with(|| json!({"rebuild_op": op, "artifact": {"kind": akind, "id": aid, "digest": expected, "path": art.get("path").cloned().unwrap_or(Value::Null)}, "affected_ids": [], "auto": AUTO_OPS.contains(&op), "expected_digest": expected}));
        if !key.is_empty() { if let Some(a) = e.get_mut("affected_ids").and_then(Value::as_array_mut) { a.push(json!(key)); } }
    };
    for a in &affected {
        let op = get_str(a, "rebuild_op");
        if op == "none" { continue; }
        let key = get_str(a, "key");
        let art = &a["artifact"];
        let expected = art.get("digest").and_then(Value::as_str);
        add_to_group(&mut groups, &op, art, &key, expected);
    }
    // ensure every affected graph/deck/qaset has a plan group even if no entry was added (e.g. graph ref mismatch only)
    for g in &scan.graphs {
        if a_graphs.contains(&g.id) {
            add_to_group(&mut groups, "projection-reproject", &g.art.to_value(), "", g.art.digest.as_deref());
        }
    }
    for d in &scan.decks {
        if a_decks.contains(&d.id) {
            add_to_group(&mut groups, "card-reproject", &d.art.to_value(), "", d.art.digest.as_deref());
        }
    }
    for q in &scan.qasets {
        if a_qasets.contains(&q.id) {
            add_to_group(&mut groups, "qa-reproject", &q.art.to_value(), "", q.art.digest.as_deref());
        }
    }
    let mut plan: Vec<Value> = groups.into_values().collect();
    plan.sort_by(|a, b| {
        let ka = (op_rank(&get_str(a, "rebuild_op")), get_str(&a["artifact"], "kind"), get_str(&a["artifact"], "id"));
        let kb = (op_rank(&get_str(b, "rebuild_op")), get_str(&b["artifact"], "kind"), get_str(&b["artifact"], "id"));
        ka.cmp(&kb)
    });
    for (i, g) in plan.iter_mut().enumerate() {
        g["order"] = json!(i as i64 + 1);
        if let Some(a) = g.get_mut("affected_ids").and_then(Value::as_array_mut) {
            let mut seen = BTreeSet::new();
            a.retain(|x| x.as_str().map(|k| seen.insert(k.to_string())).unwrap_or(false));
        }
    }

    // ---- evidence
    let mut arts = scan.artifacts.clone();
    arts.sort_by(|a, b| (a.kind.clone(), a.id.clone(), a.path.clone()).cmp(&(b.kind.clone(), b.id.clone(), b.path.clone())));
    arts.dedup_by(|a, b| a.kind == b.kind && a.id == b.id && a.path == b.path);
    let arts_v: Vec<Value> = arts.iter().map(|a| json!({"kind": a.kind, "id": a.id, "digest": a.digest, "path": a.path})).collect();
    let ev_body = json!({"schema": "nf-change-impact-evidence/1", "artifacts": arts_v});
    let snapshot_digest = sha256_hex(&canonical_bytes(&ev_body)?);

    let changes_v: Vec<Value> = changes.iter().map(|c| c.to_value()).collect();
    let mut report = json!({
        "schema": "nf-change-impact/1",
        "mode": mode,
        "created_at": at,
        "change": changes_v[0],
        "changes": changes_v,
        "affected": affected,
        "unaffected": {"count": unaffected_count},
        "summary": {
            "affected": affected.len() as i64,
            "evaluated": evaluated,
            "evaluated_leaf_affected": leaf_hit,
            "by_kind": by_kind,
            "by_form": by_form,
        },
        "rebuild_plan": plan,
        "warnings": warnings,
        "blockers": blockers,
        "complete": blockers_is_empty(&scan.blockers),
        "evidence": {"artifacts": arts_v, "snapshot_digest": snapshot_digest},
        "scanned": {
            "locks": scan.locks.len() as i64, "datasets": scan.datasets.len() as i64,
            "dataset_slots": scan.dataset_slots.len() as i64, "dataset_bindings": scan.bindings.len() as i64,
            "computed": scan.computed.len() as i64, "points": scan.points.len() as i64,
            "graphs": scan.graphs.len() as i64, "decks": scan.decks.len() as i64,
            "qa_sets": scan.qasets.len() as i64, "consistency_reports": scan.consistency.len() as i64,
            "orders": scan.orders.len() as i64, "runs": scan.runs.len() as i64,
            "previews": scan.previews.len() as i64, "artifacts": arts.len() as i64,
        },
    });
    if let Some(dm) = diff_meta { report["diff"] = dm; }
    let dig = report_digest_of(&report)?;
    report["report_digest"] = json!(dig);
    report["id"] = json!(format!("imp_{}", &dig[..16]));
    Ok(report)
}

fn blockers_is_empty(b: &[Value]) -> bool { b.is_empty() }

fn report_digest_of(report: &Value) -> Result<String, CoreError> {
    let mut c = report.clone();
    if let Some(o) = c.as_object_mut() {
        for k in ["report_digest", "created_at", "id"] { o.remove(k); }
    }
    Ok(sha256_hex(&canonical_bytes(&c)?))
}

// ---------------------------------------------------------------- report integrity / verify

fn report_integrity_issues(report: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    let schema_issues = validate(REPORT_SCHEMA_NAME, report);
    let schema_ok = schema_issues.is_empty();
    for i in &schema_issues {
        issues.push(issue("NF-CI-009", &i.path, format!("报告不满足 nf-change-impact/1：{}", i.message)));
    }
    if !schema_ok { return issues; }
    let stored = report.get("report_digest").and_then(Value::as_str).unwrap_or("");
    let computed = report_digest_of(report).ok();
    if computed.as_deref() != Some(stored) {
        issues.push(issue("NF-CI-013", "$.report_digest", format!("report_digest 与复算不一致：stored {stored} computed {}", computed.clone().unwrap_or_default())));
    }
    if let Some(d) = &computed {
        let want_id = format!("imp_{}", &d[..16]);
        if report.get("id").and_then(Value::as_str) != Some(want_id.as_str()) {
            issues.push(issue("NF-CI-014", "$.id", format!("id 与 report_digest 派生不一致：stored {} computed {want_id}", report.get("id").and_then(Value::as_str).unwrap_or(""))));
        }
    }
    let affected = report.get("affected").and_then(Value::as_array).cloned().unwrap_or_default();
    let summary = &report["summary"];
    if summary.get("affected").and_then(Value::as_i64) != Some(affected.len() as i64) {
        issues.push(issue("NF-CI-015", "$.summary.affected", format!("summary.affected 与 affected 数量不一致：stored {:?} actual {}", summary.get("affected"), affected.len())));
    }
    let mut by_kind: BTreeMap<String, i64> = BTreeMap::new();
    let mut by_form: BTreeMap<String, i64> = BTreeMap::new();
    let mut seen_keys: BTreeSet<String> = BTreeSet::new();
    let mut leaf_hit = 0i64;
    let mut auto_keys: BTreeSet<String> = BTreeSet::new();
    for (i, a) in affected.iter().enumerate() {
        let p = format!("$.affected[{i}]");
        let key = get_str(a, "key");
        if !seen_keys.insert(key.clone()) { issues.push(issue("NF-CI-015", &format!("{p}.key"), format!("affected key 重复：{key}"))); }
        *by_kind.entry(get_str(a, "kind")).or_insert(0) += 1;
        let f = a.get("form").and_then(Value::as_str).unwrap_or("none").to_string();
        *by_form.entry(f).or_insert(0) += 1;
        if matches!(get_str(a, "kind").as_str(), "segment" | "card" | "qa" | "output") && (key.starts_with("projection_graph:") || key.starts_with("card_deck:") || key.starts_with("qa_set:") || key.starts_with("run_output:")) {
            if key.contains(":placement:") || key.contains(":card:") || key.contains(":item:") || key.contains(":fragment:") { leaf_hit += 1; }
        }
        let nd = a.get("new_digest").and_then(Value::as_str);
        let state = get_str(a, "new_digest_state");
        if (state == "proposed") != nd.is_some() { issues.push(issue("NF-CI-015", &format!("{p}.new_digest_state"), "new_digest_state 与 new_digest 是否为空不一致")); }
        if AUTO_OPS.contains(&get_str(a, "rebuild_op").as_str()) {
            if a["artifact"]["kind"].as_str() != Some(match get_str(a, "rebuild_op").as_str() { "projection-reproject" => "projection_graph", "card-reproject" => "card_deck", _ => "qa_set" }) {
                issues.push(issue("NF-CI-015", &format!("{p}.artifact.kind"), "自动 rebuild_op 与 artifact.kind 不匹配"));
            }
            auto_keys.insert(key);
        }
    }
    let by_kind_v = json!(by_kind);
    let by_form_v = json!(by_form);
    if summary.get("by_kind") != Some(&by_kind_v) { issues.push(issue("NF-CI-015", "$.summary.by_kind", "summary.by_kind 与 affected 计数不一致")); }
    if summary.get("by_form") != Some(&by_form_v) { issues.push(issue("NF-CI-015", "$.summary.by_form", "summary.by_form 与 affected 计数不一致")); }
    let evaluated = summary.get("evaluated").and_then(Value::as_i64).unwrap_or(-1);
    let leaf_s = summary.get("evaluated_leaf_affected").and_then(Value::as_i64).unwrap_or(-1);
    let un = report.pointer("/unaffected/count").and_then(Value::as_i64).unwrap_or(-1);
    if evaluated < 0 || leaf_s < 0 || un < 0 || leaf_s != leaf_hit || leaf_hit + un != evaluated {
        issues.push(issue("NF-CI-015", "$.unaffected.count", format!("unaffected 计数不自洽：evaluated={evaluated} leaf_affected={leaf_s}（应 {leaf_hit}） unaffected={un}")));
    }
    let changes = report.get("changes").and_then(Value::as_array).cloned().unwrap_or_default();
    if changes.is_empty() || report.get("change") != changes.first() { issues.push(issue("NF-CI-015", "$.change", "change 必须等于 changes[0] 且 changes 非空")); }
    if let Some(dm) = report.get("diff") {
        if report.get("mode").and_then(Value::as_str) == Some("proposed") && dm.get("diff_digest").and_then(Value::as_str).map(|s| !is_hex64(s)).unwrap_or(true) {
            issues.push(issue("NF-CI-015", "$.diff.diff_digest", "diff.diff_digest 非法"));
        }
    }
    // rebuild_plan: auto groups must cover auto affected keys exactly; auto=true only for 3 auto ops
    let plan = report.get("rebuild_plan").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut plan_auto_keys: BTreeSet<String> = BTreeSet::new();
    let mut plan_keys: BTreeSet<String> = BTreeSet::new();
    for (i, p) in plan.iter().enumerate() {
        let pp = format!("$.rebuild_plan[{i}]");
        let op = get_str(p, "rebuild_op");
        let auto = p.get("auto").and_then(Value::as_bool).unwrap_or(false);
        if auto != AUTO_OPS.contains(&op.as_str()) { issues.push(issue("NF-CI-015", &format!("{pp}.auto"), format!("auto 与 rebuild_op 不一致：{op} auto={auto}"))); }
        let mut ids: BTreeSet<String> = BTreeSet::new();
        if let Some(arr) = p.get("affected_ids").and_then(Value::as_array) {
            for x in arr {
                let k = x.as_str().unwrap_or("").to_string();
                if !ids.insert(k.clone()) { issues.push(issue("NF-CI-015", &format!("{pp}.affected_ids"), format!("affected_ids 重复：{k}"))); }
                let exists = affected.iter().any(|a| a.get("key").and_then(Value::as_str) == Some(k.as_str()));
                if !exists { issues.push(issue("NF-CI-015", &format!("{pp}.affected_ids"), format!("affected_ids 引用了不存在的 affected key：{k}"))); }
                if auto {
                    let is_this_art = affected.iter().any(|a| a.get("key").and_then(Value::as_str) == Some(k.as_str()) && a["artifact"]["id"] == p["artifact"]["id"] && a["artifact"]["kind"] == p["artifact"]["kind"]);
                    if !is_this_art { issues.push(issue("NF-CI-015", &format!("{pp}.affected_ids"), format!("auto 计划项的 affected_id 不属于该 artifact：{k}"))); }
                    plan_auto_keys.insert(k);
                }
            }
        }
        let sig = format!("{}|{}|{}", op, get_str(&p["artifact"], "kind"), get_str(&p["artifact"], "id"));
        if !plan_keys.insert(sig) { issues.push(issue("NF-CI-015", &format!("{pp}"), "rebuild_plan 存在重复的 (op, artifact) 项")); }
    }
    if plan_auto_keys != auto_keys {
        issues.push(issue("NF-CI-015", "$.rebuild_plan", format!("rebuild_plan auto affected_ids 与 affected 中自动项不一致：plan={plan_auto_keys:?} affected={auto_keys:?}")));
    }
    // every auto-op artifact must have an auto group
    let mut auto_arts: BTreeSet<String> = BTreeSet::new();
    for a in &affected {
        if AUTO_OPS.contains(&get_str(a, "rebuild_op").as_str()) { auto_arts.insert(format!("{}|{}", get_str(&a["artifact"], "kind"), get_str(&a["artifact"], "id"))); }
    }
    for p in &plan {
        if p.get("auto").and_then(Value::as_bool) == Some(true) { auto_arts.remove(&format!("{}|{}", get_str(&p["artifact"], "kind"), get_str(&p["artifact"], "id"))); }
    }
    if !auto_arts.is_empty() { issues.push(issue("NF-CI-015", "$.rebuild_plan", format!("有自动项缺 rebuild_plan 分组：{auto_arts:?}"))); }
    issues
}

fn verify_report_value(report: &Value, root: Option<&Path>) -> Value {
    let mut issues = report_integrity_issues(report);
    let schema_ok = validate(REPORT_SCHEMA_NAME, report).is_empty();
    let computed = report_digest_of(report).ok();
    let stored = report.get("report_digest").and_then(Value::as_str).map(str::to_string);
    let digest_match = computed.is_some() && computed == stored;
    let computed_id = computed.as_ref().map(|d| format!("imp_{}", &d[..16]));
    let id_match = report.get("id").and_then(Value::as_str).map(str::to_string) == computed_id;
    let mut snapshot_checked = false;
    let mut snapshot_matches: Option<bool> = None;
    let mut current_snapshot_digest: Option<String> = None;
    let mut stale = false;
    if let (Some(root), true) = (root, schema_ok) {
        snapshot_checked = true;
        let scan = scan_root(root);
        let mut arts = scan.artifacts.clone();
        arts.sort_by(|a, b| (a.kind.clone(), a.id.clone(), a.path.clone()).cmp(&(b.kind.clone(), b.id.clone(), b.path.clone())));
        arts.dedup_by(|a, b| a.kind == b.kind && a.id == b.id && a.path == b.path);
        let arts_v: Vec<Value> = arts.iter().map(|a| json!({"kind": a.kind, "id": a.id, "digest": a.digest, "path": a.path})).collect();
        let ev_body = json!({"schema": "nf-change-impact-evidence/1", "artifacts": arts_v});
        if let Ok(bytes) = canonical_bytes(&ev_body) {
            let sd = sha256_hex(&bytes);
            current_snapshot_digest = Some(sd.clone());
            let recorded = report.pointer("/evidence/snapshot_digest").and_then(Value::as_str).unwrap_or("");
            snapshot_matches = Some(sd == recorded);
            if sd != recorded {
                stale = true;
                issues.push(issue("NF-CI-026", "$.evidence.snapshot_digest", format!("证据快照已变（stale）：记录 {recorded} 当前 {sd}；报告仍是当时证据，不是当前状态")));
            }
        }
    }
    let valid = issues.iter().all(|i| i.get("code").and_then(Value::as_str) != Some("NF-CI-009") && i.get("code").and_then(Value::as_str) != Some("NF-CI-013") && i.get("code").and_then(Value::as_str) != Some("NF-CI-014") && i.get("code").and_then(Value::as_str) != Some("NF-CI-015"));
    let ok = issues.is_empty();
    let mut v = json!({
        "schema": "nf-impact-report-verify/1",
        "ok": ok, "valid": valid, "stale": stale,
        "report_id": report.get("id").and_then(Value::as_str),
        "report_digest": stored,
        "computed_digest": computed, "digest_match": digest_match,
        "computed_id": computed_id, "id_match": id_match,
        "schema_ok": schema_ok,
        "snapshot_checked": snapshot_checked, "snapshot_matches": snapshot_matches,
        "current_snapshot_digest": current_snapshot_digest,
        "issues": issues
    });
    if let Ok(bytes) = canonical_bytes(&v) { v["verify_digest"] = json!(sha256_hex(&bytes)); } else { v["verify_digest"] = Value::Null; }
    v
}

// ---------------------------------------------------------------- report store ops

fn resolve_report_req(req: &Value) -> Result<Value, CoreError> {
    let root: Option<PathBuf> = match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => Some(PathBuf::from(s.replace('\\', "/"))),
        _ => None,
    };
    if let Some(r) = req.get("report").filter(|v| v.is_object()) { return Ok(r.clone()); }
    if let Some(p) = req.get("report_path").or_else(|| req.get("path")).and_then(Value::as_str) {
        return match read_json_file(Path::new(p)) {
            Some(v) => Ok(v),
            None => Err(err_at("NF-CI-012", "$.report_path", format!("报告文件不存在或不是合法 JSON：{p}"))),
        };
    }
    if let Some(id) = req.get("id").and_then(Value::as_str) {
        if !valid_report_id(id) { return Err(err_at("NF-CI-010", "$.id", format!("impact report id 非法：{id:?}（应为 imp_<16 位小写十六进制>）"))); }
        let Some(root) = root else { return Err(err_at("NF-CI-001", "$.root", "按 id 读报告需要 root（或直接给 report_path）")); };
        let path = root.join(REPORT_DIR).join(format!("{id}.json"));
        return match read_json_file(&path) {
            Some(v) => Ok(v),
            None if !path.exists() => Err(err_at("NF-CI-011", "$.id", format!("报告不存在：{id}（{REPORT_DIR}/{id}.json；用 nf impact list 查看）"))),
            None => Err(err_at("NF-CI-012", "$.id", format!("报告文件不是合法 JSON：{REPORT_DIR}/{id}.json"))),
        };
    }
    Err(err_at("NF-CI-001", "$", "需要 report / report_path / root+id 之一"))
}

pub fn impact_analyze_op(req: &Value) -> OpOutcome {
    let root = match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => PathBuf::from(s.replace('\\', "/")),
        _ => return Err(err_at("NF-CI-001", "$.root", "缺 root（数据根路径，非空 string）")),
    };
    if !root.is_dir() { return Err(err_at("NF-CI-002", "$.root", format!("root 不存在或不是目录：{}", root.display()))); }
    let mode = match opt_str(req, "mode") { None => "proposed", Some("proposed") => "proposed", Some("applied") => "applied", Some(other) => return Err(err_at("NF-CI-001", "$.mode", format!("mode 仅 proposed|applied，实际 {other:?}"))) };
    let at = opt_str(req, "at").map(str::to_string).unwrap_or_else(now_iso);
    let mut diff_meta: Option<Value> = None;
    let changes: Vec<Change>;
    if let Some(diff) = req.get("diff").filter(|v| v.is_object()) {
        let v = validate("nf-input-fingerprint-diff", diff);
        if let Some(first) = v.first() { return Err(err_at("NF-CI-001", "$.diff", format!("diff 不满足 nf-input-fingerprint-diff/1：{}（{}）", first.message, first.path))); }
        let mut cs = Vec::new();
        for ch in diff.get("changes").and_then(Value::as_array).cloned().unwrap_or_default() {
            let state = get_str(&ch, "state");
            if state == "equal" { continue; }
            let slot = get_str(&ch, "slot");
            if slot.is_empty() { return Err(err_at("NF-CI-001", "$.diff.changes", "diff change 缺 slot")); }
            cs.push(Change {
                kind: "input".to_string(), target: slot,
                old_digest: ch.get("old_digest").and_then(Value::as_str).map(str::to_string),
                new_digest: ch.get("new_digest").and_then(Value::as_str).map(str::to_string),
                source: Some(format!("input-lock-diff:{}→{}", get_str(diff, "from_id"), get_str(diff, "to_id"))),
            });
        }
        if cs.is_empty() { return Err(err_at("NF-CI-003", "$.diff.changes", "diff 没有任何 added/changed/removed（空变更集，不是一次变更）")); }
        diff_meta = Some(json!({"from_id": diff.get("from_id").cloned().unwrap_or(Value::Null), "to_id": diff.get("to_id").cloned().unwrap_or(Value::Null), "diff_digest": diff.get("diff_digest").cloned().unwrap_or(Value::Null), "changes_count": cs.len() as i64}));
        changes = cs;
    } else if let Some(arr) = req.get("changes").and_then(Value::as_array) {
        if arr.is_empty() { return Err(err_at("NF-CI-003", "$.changes", "changes 为空（empty change set）")); }
        let mut cs = Vec::new();
        for (i, v) in arr.iter().enumerate() {
            cs.push(parse_change(v, true).map_err(|e| err_at(&e.code, &format!("$.changes[{i}]{}", e.path.as_deref().unwrap_or("").trim_start_matches('$')), e.message.clone()))?);
        }
        changes = cs;
    } else if req.get("change").is_some() {
        let v = req.get("change").cloned().unwrap_or(Value::Null);
        changes = vec![parse_change(&v, true)?];
    } else if req.get("kind").is_some() {
        let mut o = Map::new();
        for k in ["kind", "target", "old_digest", "new_digest", "source"] { if let Some(v) = req.get(k) { o.insert(k.to_string(), v.clone()); } }
        changes = vec![parse_change(&Value::Object(o), true)?];
    } else {
        return Err(err_at("NF-CI-001", "$", "impact-analyze 需要 change / changes / diff（或 kind+target+old_digest+new_digest）之一"));
    }
    let report = analyze_report(&root, &changes, mode, &at, diff_meta)?;
    let si = validate(REPORT_SCHEMA_NAME, &report);
    if let Some(first) = si.first() { return Err(err_at("NF-CI-008", "$", format!("nf-change-impact/1 自检失败：{}（{}）", first.message, first.path))); }
    let ii = report_integrity_issues(&report);
    if let Some(first) = ii.first() { return Err(err_at("NF-CI-008", "$", format!("nf-change-impact/1 报告不自洽：{}", first.get("message").and_then(Value::as_str).unwrap_or("")))); }
    Ok((0, report))
}

pub fn impact_report_show_op(req: &Value) -> OpOutcome {
    let report = resolve_report_req(req)?;
    let issues = report_integrity_issues(&report);
    if !issues.is_empty() {
        let f = &issues[0];
        let code = f.get("code").and_then(Value::as_str).unwrap_or("NF-CI-014");
        return Err(CoreError::new(code).with_message(format!("报告校验失败，拒绝展示为有效：{}: {}", f.get("path").and_then(Value::as_str).unwrap_or("$"), f.get("message").and_then(Value::as_str).unwrap_or(""))).with_fix(fix_of(code)).at(f.get("path").and_then(Value::as_str).unwrap_or("$")));
    }
    Ok((0, report))
}

pub fn impact_report_verify_op(req: &Value) -> OpOutcome {
    let root: Option<PathBuf> = match req.get("root") { Some(Value::String(s)) if !s.trim().is_empty() => Some(PathBuf::from(s.replace('\\', "/"))), _ => None };
    let report = resolve_report_req(req)?;
    let doc = verify_report_value(&report, root.as_deref());
    if let Some(first) = validate(VERIFY_SCHEMA_NAME, &doc).first() { return Err(err("NF-CI-008", format!("nf-impact-report-verify/1 自检失败：{}（{}）", first.message, first.path))); }
    Ok((0, doc))
}

pub fn impact_report_list_op(req: &Value) -> OpOutcome {
    let root = match req.get("root") { Some(Value::String(s)) if !s.trim().is_empty() => PathBuf::from(s.replace('\\', "/")), _ => return Err(err_at("NF-CI-001", "$.root", "缺 root（数据根路径，非空 string）")) };
    let dir = root.join(REPORT_DIR);
    let mut files = list_json_dir(&dir);
    files.sort();
    let mut reports: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for p in files {
        let id = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
        if !valid_report_id(&id) { invalid.push(json!({"id": id, "code": "NF-CI-010", "message": "报告文件名不是 imp_<16 位小写十六进制>.json"})); continue; }
        let Some(r) = read_json_file(&p) else { invalid.push(json!({"id": id, "code": "NF-CI-012", "message": "报告文件不是合法 JSON"})); continue; };
        let is = report_integrity_issues(&r);
        let changes = r.get("changes").and_then(Value::as_array).cloned().unwrap_or_default();
        reports.push(json!({
            "id": id, "mode": r.get("mode"), "report_digest": r.get("report_digest"),
            "changes_count": changes.len() as i64, "affected": r.pointer("/summary/affected").cloned().unwrap_or(json!(0)),
            "complete": r.get("complete"), "created_at": r.get("created_at"),
            "valid": is.is_empty(), "issues_count": is.len() as i64, "path": format!("{REPORT_DIR}/{id}.json")
        }));
    }
    let doc = json!({"schema": "nf-impact-report-list/1", "root": root.display().to_string(), "reports": reports, "count": reports.len() as i64, "invalid": invalid});
    if let Some(first) = validate(LIST_SCHEMA_NAME, &doc).first() { return Err(err("NF-CI-008", format!("nf-impact-report-list/1 自检失败：{}（{}）", first.message, first.path))); }
    Ok((0, doc))
}

pub fn impact_report_save_op(req: &Value) -> OpOutcome {
    let root = match req.get("root") { Some(Value::String(s)) if !s.trim().is_empty() => PathBuf::from(s.replace('\\', "/")), _ => return Err(err_at("NF-CI-001", "$.root", "缺 root（数据根路径，非空 string）")) };
    let report = match req.get("report").filter(|v| v.is_object()) { Some(v) => v.clone(), None => return Err(err_at("NF-CI-001", "$.report", "缺 report（nf-change-impact/1 对象）")) };
    if !matches!(req.get("confirm"), Some(Value::Bool(true))) { return Err(err_at("NF-CI-015", "$.confirm", "保存影响报告被拒绝：缺显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）")); }
    let reason = match opt_str(req, "reason") { Some(s) => s.to_string(), None => return Err(err_at("NF-CI-016", "$.reason", "保存影响报告被拒绝：--reason 为空")) };
    let issues = report_integrity_issues(&report);
    if !issues.is_empty() {
        let f = &issues[0];
        let code = f.get("code").and_then(Value::as_str).unwrap_or("NF-CI-014");
        return Err(CoreError::new(code).with_message(format!("报告非法，拒绝落盘：{}: {}（共 {} 条；用 nf impact verify 查看全部）", f.get("path").and_then(Value::as_str).unwrap_or("$"), f.get("message").and_then(Value::as_str).unwrap_or(""), issues.len())).with_fix(fix_of(code)).at(f.get("path").and_then(Value::as_str).unwrap_or("$")));
    }
    let id = get_str(&report, "id");
    let digest = get_str(&report, "report_digest");
    let at = opt_str(req, "at").map(str::to_string).unwrap_or_else(now_iso);
    let by = opt_str(req, "by").unwrap_or("local").to_string();
    let dir = root.join(REPORT_DIR);
    let path = dir.join(format!("{id}.json"));
    let rel_path = format!("{REPORT_DIR}/{id}.json");
    if path.exists() {
        match read_json_file(&path) {
            Some(existing) => {
                if report_integrity_issues(&existing).is_empty() && existing.get("report_digest").and_then(Value::as_str) == Some(digest.as_str()) {
                    return Ok((0, json!({"schema": "nf-impact-report-save/1", "saved": true, "already": true, "report_id": id, "report_digest": digest, "path": rel_path, "report": existing, "at": at, "by": by, "reason": reason, "confirm": true})));
                }
                return Err(err_at("NF-CI-017", "$.report.id", format!("报告 {id} 已存在且内容不同或已损坏（旧 report_digest={}，新 {digest}）：旧报告不可变，不覆盖", existing.get("report_digest").and_then(Value::as_str).unwrap_or(""))));
            }
            None => return Err(err_at("NF-CI-012", &rel_path, "已存在的报告文件不是合法 JSON；拒绝覆盖旧报告")),
        }
    }
    if let Err(e) = fs::create_dir_all(&dir) { return Err(err("NF-CI-018", format!("创建 {REPORT_DIR} 目录失败：{e}"))); }
    let bytes = match canonical_bytes(&report) { Ok(b) => b, Err(e) => return Err(err("NF-CI-018", format!("报告无法 canonical 序列化：{}", e.message))) };
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, &bytes) { let _ = fs::remove_file(&tmp); return Err(err("NF-CI-018", format!("写临时报告文件失败：{e}"))); }
    if let Err(e) = fs::rename(&tmp, &path) { let _ = fs::remove_file(&tmp); return Err(err("NF-CI-018", format!("落盘报告失败：{e}"))); }
    let doc = json!({"schema": "nf-impact-report-save/1", "saved": true, "already": false, "report_id": id, "report_digest": digest, "path": rel_path, "report": report, "at": at, "by": by, "reason": reason, "confirm": true});
    if let Some(first) = validate(SAVE_SCHEMA_NAME, &doc).first() { return Err(err("NF-CI-008", format!("nf-impact-report-save/1 自检失败：{}（{}）", first.message, first.path))); }
    Ok((0, doc))
}

// ---------------------------------------------------------------- snapshot / rollback helpers

fn snapshot_dirs(root: &Path) -> BTreeMap<String, Vec<u8>> {
    let mut out = BTreeMap::new();
    for d in SNAP_DIRS {
        let base = root.join(d);
        let mut files = Vec::new();
        fn walk(p: &Path, out: &mut Vec<PathBuf>) {
            let Ok(rd) = fs::read_dir(p) else { return; };
            for e in rd.flatten() {
                let q = e.path();
                if q.is_dir() { walk(&q, out); } else if q.is_file() { out.push(q); }
            }
        }
        walk(&base, &mut files);
        files.sort();
        for f in files {
            if let Ok(bytes) = fs::read(&f) {
                if let Ok(rel) = f.strip_prefix(root) { out.insert(rel.to_string_lossy().replace('\\', "/"), bytes); }
            }
        }
    }
    out
}

fn restore_dirs(root: &Path, snap: &BTreeMap<String, Vec<u8>>) -> Result<(), String> {
    let mut current: BTreeSet<String> = BTreeSet::new();
    for d in SNAP_DIRS {
        let base = root.join(d);
        let mut files = Vec::new();
        fn walk(p: &Path, out: &mut Vec<PathBuf>) {
            let Ok(rd) = fs::read_dir(p) else { return; };
            for e in rd.flatten() { let q = e.path(); if q.is_dir() { walk(&q, out); } else if q.is_file() { out.push(q); } }
        }
        walk(&base, &mut files);
        for f in files {
            if let Ok(rel) = f.strip_prefix(root) { current.insert(rel.to_string_lossy().replace('\\', "/")); }
        }
    }
    // remove files created after snapshot
    let snap_keys: BTreeSet<String> = snap.keys().cloned().collect();
    for rel in current.difference(&snap_keys) {
        let p = root.join(rel);
        if p.exists() { fs::remove_file(&p).map_err(|e| format!("回滚删除新文件失败 {rel}: {e}"))?; }
    }
    // rewrite files whose bytes changed (or were deleted)
    for (rel, bytes) in snap {
        let p = root.join(rel);
        let same = fs::read(&p).map(|b| &b == bytes).unwrap_or(false);
        if !same {
            if let Some(parent) = p.parent() { fs::create_dir_all(parent).map_err(|e| format!("回滚创建目录失败: {e}"))?; }
            fs::write(&p, bytes).map_err(|e| format!("回滚写回 {rel} 失败: {e}"))?;
        }
    }
    Ok(())
}

// ---------------------------------------------------------------- apply op

fn op_result_digest(op_result: &Value) -> String {
    canonical_bytes(op_result).map(|b| sha256_hex(&b)).unwrap_or_default()
}

fn changed_ids_of(op: &str, op_result: &Value) -> Vec<String> {
    let mut ids = Vec::new();
    if let Some(arr) = op_result.get("changed").and_then(Value::as_array) {
        for c in arr {
            let id = match op {
                "projection-reproject" => c.get("placement_id"),
                "card-reproject" => c.get("card_id").or_else(|| c.get("id")),
                _ => c.get("qa_id").or_else(|| c.get("item_id")).or_else(|| c.get("id")),
            }.and_then(Value::as_str).unwrap_or("");
            if !id.is_empty() { ids.push(id.to_string()); }
        }
    }
    ids
}

fn report_changes(report: &Value) -> Vec<Change> {
    let mut out = Vec::new();
    for v in report.get("changes").and_then(Value::as_array).cloned().unwrap_or_default() {
        let old_digest = v.get("old_digest").and_then(Value::as_str).map(str::to_string);
        let new_digest = v.get("new_digest").and_then(Value::as_str).map(str::to_string);
        out.push(Change { kind: get_str(&v, "kind"), target: get_str(&v, "target"), old_digest, new_digest, source: v.get("source").and_then(Value::as_str).map(str::to_string) });
    }
    out
}

pub fn impact_apply_op(req: &Value) -> OpOutcome {
    let root = match req.get("root") { Some(Value::String(s)) if !s.trim().is_empty() => PathBuf::from(s.replace('\\', "/")), _ => return Err(err_at("NF-CI-001", "$.root", "缺 root（数据根路径，非空 string）")) };
    if !root.is_dir() { return Err(err_at("NF-CI-002", "$.root", format!("root 不存在或不是目录：{}", root.display()))); }
    let report = resolve_report_req(req)?;
    if !matches!(req.get("confirm"), Some(Value::Bool(true))) { return Err(err_at("NF-CI-019", "$.confirm", "impact apply 被拒绝：缺显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）")); }
    let reason = match opt_str(req, "reason") { Some(s) => s.to_string(), None => return Err(err_at("NF-CI-020", "$.reason", "impact apply 被拒绝：--reason 为空")) };
    let issues = report_integrity_issues(&report);
    if !issues.is_empty() {
        let f = &issues[0];
        let code = f.get("code").and_then(Value::as_str).unwrap_or("NF-CI-022");
        return Err(CoreError::new(code).with_message(format!("impact apply 拒绝：报告非法 {}: {}（共 {} 条）", f.get("path").and_then(Value::as_str).unwrap_or("$"), f.get("message").and_then(Value::as_str).unwrap_or(""), issues.len())).with_fix(fix_of(code)).at(f.get("path").and_then(Value::as_str).unwrap_or("$")));
    }
    let at = opt_str(req, "at").map(str::to_string).unwrap_or_else(now_iso);
    let by = opt_str(req, "by").unwrap_or("local").to_string();

    // auto plan groups only, in plan order (already projection → card → qa)
    let plan = report.get("rebuild_plan").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut auto_groups: Vec<Value> = Vec::new();
    let mut manual_groups: Vec<Value> = Vec::new();
    for p in &plan {
        if p.get("auto").and_then(Value::as_bool) == Some(true) { auto_groups.push(p.clone()); } else { manual_groups.push(p.clone()); }
    }
    let apply_rank = |op: &str| -> i64 { match op { "projection-reproject" => 10, "card-reproject" => 20, "qa-reproject" => 30, _ => 99 } };
    auto_groups.sort_by(|a, b| {
        let ka = (apply_rank(&get_str(a, "rebuild_op")), get_str(&a["artifact"], "id"));
        let kb = (apply_rank(&get_str(b, "rebuild_op")), get_str(&b["artifact"], "id"));
        ka.cmp(&kb)
    });
    // load current state
    let before_scan = scan_root(&root);
    let mut cur_graph: BTreeMap<String, String> = BTreeMap::new();
    for g in &before_scan.graphs { cur_graph.insert(g.id.clone(), g.digest.clone()); }
    let mut cur_deck: BTreeMap<String, String> = BTreeMap::new();
    for d in &before_scan.decks { cur_deck.insert(d.id.clone(), d.digest.clone()); }
    let mut cur_qa: BTreeMap<String, String> = BTreeMap::new();
    for q in &before_scan.qasets { cur_qa.insert(q.id.clone(), q.digest.clone()); }
    for p in &auto_groups {
        let op = get_str(p, "rebuild_op");
        let art = &p["artifact"];
        let akind = get_str(art, "kind");
        let aid = get_str(art, "id");
        let expected = art.get("digest").and_then(Value::as_str).unwrap_or("");
        let want_kind = match op.as_str() { "projection-reproject" => "projection_graph", "card-reproject" => "card_deck", "qa-reproject" => "qa_set", _ => "" };
        if want_kind.is_empty() || akind != want_kind { return Err(err_at("NF-CI-022", "$.rebuild_plan", format!("非法自动 rebuild_plan 项：op={op} artifact.kind={akind}"))); }
        let current = match op.as_str() { "projection-reproject" => cur_graph.get(&aid).cloned(), "card-reproject" => cur_deck.get(&aid).cloned(), _ => cur_qa.get(&aid).cloned() };
        let Some(current) = current else { return Err(err_at("NF-CI-024", "$.rebuild_plan", format!("apply 目标制品不存在或损坏（unknown）：{akind} {aid}"))); };
        if current != expected { return Err(err_at("NF-CI-023", "$.rebuild_plan", format!("报告已过期 stale：{akind} {aid} 当前 digest {current} != 报告 expected {expected}；重新 nf impact analyze 再 apply"))); }
    }

    // snapshot for atomic rollback
    let snap = snapshot_dirs(&root);
    let mut ops_out: Vec<Value> = Vec::new();
    let mut any_applied = false;
    for p in &auto_groups {
        let op = get_str(p, "rebuild_op");
        let art = &p["artifact"];
        let aid = get_str(art, "id");
        let before_digest = get_str(art, "digest");
        let oreq = json!({"root": root.to_string_lossy().to_string(), "id": aid, "confirm": true, "at": at, "by": by});
        let res: Result<OpOutcome, CoreError> = match op.as_str() {
            "projection-reproject" => Ok(crate::projection_graph::projection_reproject_op(&oreq)),
            "card-reproject" => Ok(crate::card_deck::card_reproject_op(&oreq)),
            "qa-reproject" => Ok(crate::qa_set::qa_reproject_op(&oreq)),
            _ => Err(err("NF-CI-022", format!("不支持的自动 op {op}"))),
        };
        let outcome = match res {
            Ok(Ok((exit, val))) if exit == 0 => Ok(val),
            Ok(Ok((exit, val))) => Err(format!("op exit={exit}: {}", val.get("message").and_then(Value::as_str).unwrap_or(""))),
            Ok(Err(e)) => Err(format!("{}: {}", e.code, e.message)),
            Err(e) => Err(format!("{} {}", e.code, e.message)),
        };
        match outcome {
            Ok(val) => {
                let already = val.get("already").and_then(Value::as_bool).unwrap_or(false);
                if !already { any_applied = true; }
                let after_digest = match op.as_str() { "projection-reproject" => get_str(&val, "projection_digest"), "card-reproject" => get_str(&val, "deck_digest"), _ => get_str(&val, "set_digest") };
                let cids = changed_ids_of(&op, &val);
                let untouched = val.get("untouched").and_then(Value::as_i64).unwrap_or(0);
                ops_out.push(json!({
                    "rebuild_op": op, "artifact": {"kind": get_str(art, "kind"), "id": aid, "path": get_str(art, "path"), "digest_before": before_digest, "digest_after": after_digest},
                    "already": already, "changed_count": cids.len() as i64, "changed_ids": cids, "untouched": untouched,
                    "op_digest": op_result_digest(&val)
                }));
            }
            Err(msg) => {
                let rb = restore_dirs(&root, &snap);
                let extra = match rb { Ok(_) => "已回滚到 apply 前快照（原子失败，零残留）".to_string(), Err(e) => format!("回滚不完整：{e}") };
                return Err(CoreError::new("NF-CI-025").with_message(format!("impact apply 失败（{op} {aid}）：{msg}；{extra}")).with_fix(fix_of("NF-CI-025")).at("$"));
            }
        }
    }

    // after state
    let after_scan = scan_root(&root);
    let mut before_map: BTreeMap<(String, String), (Option<String>, String)> = BTreeMap::new();
    for a in &before_scan.artifacts { before_map.insert((a.kind.clone(), a.id.clone()), (a.digest.clone(), a.path.clone())); }
    let mut after_map: BTreeMap<(String, String), (Option<String>, String)> = BTreeMap::new();
    for a in &after_scan.artifacts { after_map.insert((a.kind.clone(), a.id.clone()), (a.digest.clone(), a.path.clone())); }
    let mut changed_artifacts: Vec<Value> = Vec::new();
    let mut untouched_count = 0i64;
    for ((kind, id), (bd, path)) in &before_map {
        let ad = after_map.get(&(kind.clone(), id.clone())).and_then(|x| x.0.clone());
        if ad != *bd {
            changed_artifacts.push(json!({"kind": kind, "id": id, "path": path, "digest_before": bd, "digest_after": ad}));
        } else { untouched_count += 1; }
    }
    for ((kind, id), (ad, path)) in &after_map {
        if !before_map.contains_key(&(kind.clone(), id.clone())) { changed_artifacts.push(json!({"kind": kind, "id": id, "path": path, "digest_before": null, "digest_after": ad})); }
    }
    changed_artifacts.sort_by(|a, b| (get_str(a, "kind"), get_str(a, "id")).cmp(&(get_str(b, "kind"), get_str(b, "id"))));
    let mut arts_after = after_scan.artifacts.clone();
    arts_after.sort_by(|a, b| (a.kind.clone(), a.id.clone(), a.path.clone()).cmp(&(b.kind.clone(), b.id.clone(), b.path.clone())));
    arts_after.dedup_by(|a, b| a.kind == b.kind && a.id == b.id && a.path == b.path);
    let arts_after_v: Vec<Value> = arts_after.iter().map(|a| json!({"kind": a.kind, "id": a.id, "digest": a.digest, "path": a.path})).collect();
    let after_ev = json!({"schema": "nf-change-impact-evidence/1", "artifacts": arts_after_v});
    let after_snapshot_digest = sha256_hex(&canonical_bytes(&after_ev).unwrap_or_default());
    // reanalysis with the same changes
    let changes = report_changes(&report);
    let reanalysis = match analyze_report(&root, &changes, "applied", &at, None) {
        Ok(r) => json!({"report_id": r.get("id").cloned().unwrap_or(Value::Null), "report_digest": r.get("report_digest").cloned().unwrap_or(Value::Null), "affected": r.pointer("/summary/affected").cloned().unwrap_or(json!(0)), "complete": r.get("complete").cloned().unwrap_or(json!(false)), "by_kind": r.pointer("/summary/by_kind").cloned().unwrap_or(json!({}))}),
        Err(e) => json!({"error": {"code": e.code, "message": e.message}}),
    };
    let mut not_executed: Vec<Value> = Vec::new();
    for p in &manual_groups {
        not_executed.push(json!({"rebuild_op": get_str(p, "rebuild_op"), "artifact": {"kind": get_str(&p["artifact"], "kind"), "id": get_str(&p["artifact"], "id")}, "reason": "manual_or_not_persisted"}));
    }
    let mut result = json!({
        "schema": "nf-impact-rebuild-result/1",
        "report_id": get_str(&report, "id"), "report_digest": get_str(&report, "report_digest"),
        "created_at": at, "at": at, "by": by, "reason": reason, "confirm": true,
        "applied": any_applied,
        "ops": ops_out, "not_executed": not_executed,
        "changed_artifacts": changed_artifacts, "untouched_count": untouched_count,
        "before_snapshot_digest": report.pointer("/evidence/snapshot_digest").cloned().unwrap_or(Value::Null),
        "after_snapshot_digest": after_snapshot_digest,
        "reanalysis": reanalysis,
    });
    let rd = {
        let mut c = result.clone();
        if let Some(o) = c.as_object_mut() { for k in ["result_digest", "created_at", "at", "id"] { o.remove(k); } }
        sha256_hex(&canonical_bytes(&c)?)
    };
    result["result_digest"] = json!(rd);
    result["id"] = json!(format!("impa_{}", &rd[..16]));
    if let Some(first) = validate(RESULT_SCHEMA_NAME, &result).first() { return Err(err("NF-CI-008", format!("nf-impact-rebuild-result/1 自检失败：{}（{}）", first.message, first.path))); }
    Ok((0, result))
}
