//! V6-39 重建验证：已交付生产单 completed run → 隔离临时目录同输入真重建 →
//! 逐 slot / file / output 比 old/new digest+bytes + first_diff → nf-rebuild-report/1。
//!
//! 只读纪律：rebuild-verify / rebuild-report-show / rebuild-report-verify / rebuild-report-list
//! 不写用户数据根（唯一临时写是系统临时目录里的隔离重建，结束清理）；唯一持久写是独立写 op
//! rebuild-report-save（fs_write + capability edit + consent）：存 <root>/rebuild-reports/<id>.json，
//! 同 id 同内容幂等 already=true，同 id 异内容 NF-RB-023 不覆盖旧报告。

use crate::canonical::{canonical_bytes, digest_value, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

const REPORT_DIR: &str = "rebuild-reports";
const REPORT_SCHEMA_NAME: &str = "nf-rebuild-report";
const VERIFY_SCHEMA_NAME: &str = "nf-rebuild-verify";
const SAVE_SCHEMA_NAME: &str = "nf-rebuild-save";
const LIST_SCHEMA_NAME: &str = "nf-rebuild-report-list";
const MAX_PREVIEW_DEFAULT: usize = 240;
const MAX_PREVIEW_LIMIT: usize = 4096;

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

fn raw_blocker(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>, slot: Option<&str>) -> Value {
    let mut b = Map::new();
    b.insert("code".into(), json!(code));
    b.insert("path".into(), json!(path));
    b.insert("message".into(), json!(message.into()));
    b.insert("fix".into(), json!(fix.into()));
    if let Some(s) = slot {
        b.insert("slot".into(), json!(s));
    }
    Value::Object(b)
}

fn blocker(code: &str, path: &str, message: impl Into<String>, slot: Option<&str>) -> Value {
    raw_blocker(code, path, message, fix_of(code), slot)
}

fn issue(code: &str, path: &str, message: impl Into<String>) -> Value {
    json!({"code": code, "path": path, "message": message.into(), "fix": fix_of(code)})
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

fn dig_opt(v: Option<&Value>) -> Option<String> {
    v.and_then(Value::as_str).filter(|s| is_hex64(s)).map(|s| s.to_string())
}

fn valid_order_id(id: &str) -> bool {
    let Some(rest) = id.strip_prefix("po_") else { return false; };
    if rest.is_empty() || id.len() > 66 { return false; }
    let b = rest.as_bytes();
    if !b[0].is_ascii_lowercase() && !b[0].is_ascii_digit() { return false; }
    rest.bytes().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-')
}

fn valid_report_id(id: &str) -> bool {
    let Some(rest) = id.strip_prefix("rb_") else { return false; };
    rest.len() == 16 && rest.bytes().all(|b| b.is_ascii_digit() || (b >= b'a' && b <= b'f'))
}

fn read_json_file(path: &Path) -> Option<Value> {
    let bytes = fs::read(path).ok()?;
    crate::canonical::parse_json_bytes(&bytes).ok()
}

// ---------------------------------------------------------------- temp isolation dir

struct TempRoot {
    path: PathBuf,
    active: bool,
}

impl TempRoot {
    fn create(parent: Option<&str>) -> Result<Self, CoreError> {
        let base = match parent {
            Some(p) if !p.trim().is_empty() => PathBuf::from(p.replace('\\', "/")),
            _ => std::env::temp_dir(),
        };
        fs::create_dir_all(&base).map_err(|e| err("NF-RB-014", format!("创建临时隔离目录父目录失败：{}（{e}）", base.display())))?;
        let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
        for i in 0..64u32 {
            let p = base.join(format!("nf-rebuild-{}-{}-{}", std::process::id(), nanos, i));
            match fs::create_dir(&p) {
                Ok(_) => return Ok(TempRoot { path: p, active: true }),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(err("NF-RB-014", format!("创建临时隔离目录失败：{e}"))),
            }
        }
        Err(err("NF-RB-014", "创建临时隔离目录失败：重名次数过多"))
    }

    fn path(&self) -> &Path {
        &self.path
    }

    fn cleanup(mut self) -> bool {
        self.active = false;
        fs::remove_dir_all(&self.path).is_ok() || !self.path.exists()
    }
}

impl Drop for TempRoot {
    fn drop(&mut self) {
        if self.active {
            let _ = fs::remove_dir_all(&self.path);
        }
    }
}

// ---------------------------------------------------------------- trees / manifests / diffs

struct TreeFile {
    digest: String,
    bytes: u64,
    data: Vec<u8>,
}

fn read_tree(root: &Path) -> Result<BTreeMap<String, TreeFile>, CoreError> {
    let files = crate::fsutil::walk_files(root)?;
    let mut out = BTreeMap::new();
    for e in files {
        let data = fs::read(&e.abs).map_err(|er| crate::fsutil::io_error("读取文件失败", &e.abs, er))?;
        let digest = sha256_hex(&data);
        out.insert(e.rel.clone(), TreeFile { digest, bytes: data.len() as u64, data });
    }
    Ok(out)
}

fn manifest_files(tree: &BTreeMap<String, TreeFile>) -> Vec<Value> {
    tree.iter().map(|(rel, f)| json!({"path": rel, "digest": f.digest, "bytes": f.bytes})).collect()
}

fn manifest_digest(tree: &BTreeMap<String, TreeFile>) -> Result<String, CoreError> {
    let body = json!({"schema": "nf-rebuild-manifest/1", "files": manifest_files(tree)});
    Ok(sha256_hex(&canonical_bytes(&body)?))
}

fn clip_line(bytes: &[u8], offset: usize, max: usize) -> (String, bool) {
    let off = offset.min(bytes.len());
    if off >= bytes.len() {
        return ("⏎EOF".to_string(), false);
    }
    if bytes[off] == b'\n' {
        let start = off + 1;
        let end = bytes[start..].iter().position(|&b| b == b'\n').map(|i| start + i).unwrap_or(bytes.len());
        let line = &bytes[start..end];
        let mut truncated = false;
        let mut cut_line = line;
        let limit = max.saturating_sub(1);
        if cut_line.len() > limit {
            let mut cut = limit;
            while cut > 0 && (cut_line[cut] & 0xC0) == 0x80 {
                cut -= 1;
            }
            cut_line = &cut_line[..cut];
            truncated = true;
        }
        let mut s = String::from("⏎");
        s.push_str(&String::from_utf8_lossy(cut_line));
        if truncated {
            s.push('…');
        }
        return (s, truncated);
    }
    let start = match bytes[..off].iter().rposition(|&b| b == b'\n') {
        Some(i) => i + 1,
        None => 0,
    };
    let end = match bytes[off..].iter().position(|&b| b == b'\n') {
        Some(i) => off + i,
        None => bytes.len(),
    };
    let mut line = &bytes[start..end];
    if line.last() == Some(&b'\r') {
        line = &line[..line.len() - 1];
    }
    let mut truncated = false;
    if line.len() > max {
        let mut cut = max;
        while cut > 0 && (line[cut] & 0xC0) == 0x80 {
            cut -= 1;
        }
        line = &line[..cut];
        truncated = true;
    }
    let mut s = String::from_utf8_lossy(line).to_string();
    if truncated {
        s.push('…');
    }
    (s, truncated)
}

fn first_diff(old: &[u8], new: &[u8], max: usize) -> Value {
    let n = old.len().min(new.len());
    let mut i = 0usize;
    while i < n && old[i] == new[i] {
        i += 1;
    }
    let offset = i;
    let text_ok = |b: &[u8]| std::str::from_utf8(b).is_ok() && !b.contains(&0u8);
    if text_ok(old) && text_ok(new) {
        let line = 1 + old[..offset.min(old.len())].iter().filter(|&&b| b == b'\n').count();
        let (o, t1) = clip_line(old, offset, max);
        let (nw, t2) = clip_line(new, offset, max);
        json!({"offset": offset, "line": line, "old": o, "new": nw, "encoding": "text", "truncated": t1 || t2})
    } else {
        let k = (max / 2).clamp(8, 64);
        let hex_of = |b: &[u8]| -> (String, bool) {
            if offset >= b.len() {
                return (String::new(), false);
            }
            let end = (offset + k).min(b.len());
            let s: String = b[offset..end].iter().map(|x| format!("{x:02x}")).collect();
            (s, end < b.len())
        };
        let (o, t1) = hex_of(old);
        let (nw, t2) = hex_of(new);
        json!({"offset": offset, "line": Value::Null, "old": o, "new": nw, "encoding": "binary", "truncated": t1 || t2})
    }
}

fn summarize(entries: &[Value]) -> Value {
    let (mut eq, mut df, mut mi, mut ex) = (0i64, 0i64, 0i64, 0i64);
    let (mut s, mut f, mut o) = (0i64, 0i64, 0i64);
    for e in entries {
        match e.get("state").and_then(Value::as_str).unwrap_or("") {
            "equal" => eq += 1,
            "different" => df += 1,
            "missing" => mi += 1,
            "extra" => ex += 1,
            _ => {}
        }
        match e.get("kind").and_then(Value::as_str).unwrap_or("") {
            "slot" => s += 1,
            "file" => f += 1,
            "output" => o += 1,
            _ => {}
        }
    }
    json!({
        "total": entries.len() as i64, "equal": eq, "different": df, "missing": mi, "extra": ex,
        "by_kind": {"slot": s, "file": f, "output": o}
    })
}

fn report_digest_of(report: &Value) -> Result<String, CoreError> {
    let mut c = report.clone();
    if let Some(o) = c.as_object_mut() {
        for k in ["report_digest", "created_at", "id"] {
            o.remove(k);
        }
    }
    Ok(sha256_hex(&canonical_bytes(&c)?))
}

fn original_state_digest(root: &Path, run_rel: &str, order_digest: &str) -> Option<String> {
    let tree = read_tree(&root.join(run_rel)).ok()?;
    let md = manifest_digest(&tree).ok()?;
    let body = json!({"order_digest": order_digest, "run_manifest_digest": md});
    let bytes = canonical_bytes(&body).ok()?;
    Some(sha256_hex(&bytes))
}

fn isolation_json(
    root: &Path,
    run_rel: &str,
    order_digest: &str,
    before: &Option<String>,
    temp: bool,
    cleaned: bool,
    blockers: &mut Vec<Value>,
) -> Value {
    let after = original_state_digest(root, run_rel, order_digest);
    let unchanged = before.is_some() && before == &after;
    if before.is_some() && before != &after {
        blockers.push(blocker(
            "NF-RB-015",
            "isolation.original_digest",
            "原交付在重建验证期间被改动（前后摘要不一致，不能证明未改原交付）",
            None,
        ));
    }
    json!({
        "temp": temp,
        "temp_root_cleaned": cleaned,
        "original_unchanged": unchanged,
        "original_digest_before": before,
        "original_digest_after": after
    })
}

struct ReportArgs<'a> {
    at: &'a str,
    order_id: &'a str,
    run_ref: &'a Value,
    inputs: Value,
    baseline_manifest_digest: Option<String>,
    rebuild_manifest_digest: Option<String>,
    entries: Vec<Value>,
    blockers: Vec<Value>,
    isolation: Value,
}

fn build_report(a: ReportArgs) -> Result<Value, CoreError> {
    let summary = summarize(&a.entries);
    let all_equal = !a.entries.is_empty()
        && a.entries.iter().all(|e| e.get("state").and_then(Value::as_str) == Some("equal"));
    let verdict = if !a.blockers.is_empty() {
        "blocked"
    } else if all_equal {
        "identical"
    } else {
        "different"
    };
    let created = if a.at.is_empty() { now_iso() } else { a.at.to_string() };
    let mut doc = json!({
        "schema": "nf-rebuild-report/1",
        "order_id": a.order_id,
        "run_ref": a.run_ref,
        "inputs": a.inputs,
        "baseline_manifest_digest": a.baseline_manifest_digest,
        "rebuild_manifest_digest": a.rebuild_manifest_digest,
        "entries": a.entries,
        "summary": summary,
        "verdict": verdict,
        "blockers": a.blockers,
        "isolation": a.isolation,
        "created_at": created
    });
    let digest = report_digest_of(&doc)?;
    doc["report_digest"] = json!(digest);
    doc["id"] = json!(format!("rb_{}", &digest[..16]));
    if let Some(i) = validate(REPORT_SCHEMA_NAME, &doc).into_iter().next() {
        return Err(err("NF-RB-016", format!("nf-rebuild-report/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok(doc)
}

// ---------------------------------------------------------------- read helpers for baseline

fn read_regular_bytes(path: &Path, root: &Path) -> Result<Vec<u8>, String> {
    let md = fs::symlink_metadata(path).map_err(|_| format!("文件不存在：{}", path.display()))?;
    if md.file_type().is_symlink() {
        return Err(format!("拒绝符号链接/junction：{}", path.display()));
    }
    if !md.is_file() {
        return Err(format!("不是普通文件：{}", path.display()));
    }
    let cr = fs::canonicalize(root).map_err(|e| format!("root 不可解析：{e}"))?;
    let cp = fs::canonicalize(path).map_err(|e| format!("路径不可解析：{e}"))?;
    if !cp.starts_with(&cr) {
        return Err(format!("路径越出 root：{}", path.display()));
    }
    fs::read(path).map_err(|e| format!("读取失败：{e}"))
}

fn write_temp_file(temp_root: &Path, rel: &str, bytes: &[u8]) -> Result<(), String> {
    let target = temp_root.join(rel);
    if let Some(parent) = target.parent() {
        fs::create_dir_all(parent).map_err(|e| format!("{e}"))?;
    }
    fs::write(&target, bytes).map_err(|e| format!("{e}"))
}

fn output_path_set(plan: &Value, baseline: &BTreeMap<String, TreeFile>, rebuilt: &BTreeMap<String, TreeFile>) -> BTreeSet<String> {
    let mut set: BTreeSet<String> = ["result.md", "result.meta.json", "provenance.json"]
        .iter()
        .map(|s| s.to_string())
        .collect();
    if let Some(p) = plan.pointer("/output/path").and_then(Value::as_str) {
        let ok = !p.is_empty() && !p.starts_with('/') && !p.contains('\\') && !p.split('/').any(|seg| seg == ".." || seg.is_empty());
        if ok && (baseline.contains_key(p) || rebuilt.contains_key(p)) {
            set.insert(p.to_string());
        }
    }
    set
}


// ---------------------------------------------------------------- pre-run order derivation (local, no V6-10 coupling)
/// 从最终 order 反推 run 前的快照：仅当该 run 是 order.runs 最后一条且 history 最后一条是它的 run_recorded。
fn derive_pre_run_order_local(order: &Value, run_dir_rel: &str) -> Option<Value> {
    let runs = order.get("runs")?.as_array()?;
    let last = runs.last()?;
    if last.get("run_dir").and_then(Value::as_str) != Some(run_dir_rel) {
        return None;
    }
    let mut pre = order.clone();
    pre.get_mut("runs")?.as_array_mut()?.pop();
    let hist = pre.get_mut("history")?.as_array_mut()?;
    let ev = hist.last()?.clone();
    if ev.get("action").and_then(Value::as_str) != Some("run_recorded") {
        return None;
    }
    if ev.get("detail").and_then(Value::as_str) != Some(run_dir_rel) {
        return None;
    }
    hist.pop();
    let prev_at = hist.last()?.get("at").and_then(Value::as_str)?.to_string();
    pre["updated_at"] = Value::String(prev_at);
    Some(pre)
}

// ---------------------------------------------------------------- rebuild-verify

/// V6-41：rebuild-verify = V6-39 隔离重建 + 当前/基线环境指纹分析 + classification。
pub fn rebuild_verify_op(req: &Value) -> OpOutcome {
    let (exit, mut report) = rebuild_verify_inner(req)?;
    attach_environment_analysis(&mut report, req)?;
    Ok((exit, report))
}

fn attach_environment_analysis(report: &mut Value, req: &Value) -> Result<(), CoreError> {
    let (locale_req, timezone_req, align) = crate::environment::parse_override_args(req)?;
    let root = req.get("root").and_then(Value::as_str).unwrap_or("");
    let run_rel = report.pointer("/run_ref/run_dir").and_then(Value::as_str).unwrap_or("").to_string();
    let mut baseline_fp: Option<Value> = None;
    let mut baseline_rv: Option<Value> = None;
    if !root.is_empty() && !run_rel.is_empty() && crate::fsutil::validate_rel_path(&run_rel).is_ok() {
        let lp = PathBuf::from(root.replace('\\', "/")).join(&run_rel).join("lock.json");
        if let Some(l) = read_json_file(&lp) {
            if let Some(env) = l.get("environment").filter(|v| v.is_object()) {
                if crate::environment::fingerprint_integrity_issues(env).is_empty() {
                    baseline_fp = Some(env.clone());
                }
            }
            if let Some(rv) = l.get("runtime_variables").filter(|v| v.is_object()) {
                if crate::runtime_variables::manifest_integrity_issues(rv).is_empty() {
                    baseline_rv = Some(rv.clone());
                }
            }
        }
    }
    let mut locale = locale_req.clone();
    let mut timezone = timezone_req.clone();
    if align {
        let Some(b) = baseline_fp.as_ref() else {
            return Err(err_at("NF-ENV-010", "$.align_baseline", "align_baseline 需要基线 run 的 lock.json.environment，但未记录（旧 run/显式换锁）；不能伪造基线环境"));
        };
        if locale.is_none() { locale = b.get("locale").and_then(Value::as_str).map(String::from); }
        if timezone.is_none() { timezone = b.get("timezone").and_then(Value::as_str).map(String::from); }
    }
    let mut cap_req = Map::new();
    if let Some(v) = &locale { cap_req.insert("locale".into(), json!(v)); }
    if let Some(v) = &timezone { cap_req.insert("timezone".into(), json!(v)); }
    let current = crate::environment::capture_fingerprint(&Value::Object(cap_req))?;
    let rebuild_view = crate::environment::view_of(&current);
    let baseline_view = baseline_fp.as_ref().map(crate::environment::view_of);
    let verdict = report.get("verdict").and_then(Value::as_str).unwrap_or("blocked").to_string();
    let (env, _env_label) = crate::environment::environment_analysis(&verdict, baseline_view.as_ref(), &rebuild_view)?;
    let env_comparison = env.get("comparison").and_then(Value::as_str).unwrap_or("unknown").to_string();

    // V6-44：runtime_variables 分析。baseline=基线 lock.runtime_variables；new = 显式 req.runtime_variables（可为 null）
    // > <root>/runtime-variables/active.json > baseline（无 active 时沿用 baseline，保持旧 run 稳定）。
    let new_rv: Option<Value> = if req.as_object().map(|o| o.contains_key("runtime_variables")).unwrap_or(false) {
        match req.get("runtime_variables") {
            None | Some(Value::Null) => None,
            Some(v) if v.is_object() => {
                if let Some(i) = crate::runtime_variables::manifest_integrity_issues(v).first() {
                    return Err(err_at("NF-VAR-002", i.get("path").and_then(Value::as_str).unwrap_or("$.runtime_variables"),
                        format!("rebuild 的 runtime_variables 清单非法/被改：{}", i.get("message").and_then(Value::as_str).unwrap_or(""))));
                }
                Some(v.clone())
            }
            Some(_) => return Err(err_at("NF-VAR-001", "$.runtime_variables", "runtime_variables 必须是 nf-runtime-variables/1 对象或 null")),
        }
    } else if !root.is_empty() {
        let ap = PathBuf::from(root.replace('\\', "/")).join("runtime-variables").join("active.json");
        if ap.is_file() {
            match read_json_file(&ap) {
                Some(v) => {
                    if let Some(i) = crate::runtime_variables::manifest_integrity_issues(&v).first() {
                        return Err(err_at("NF-VAR-002", i.get("path").and_then(Value::as_str).unwrap_or("$"),
                            format!("rebuild 读取 runtime-variables/active.json 非法/被改：{}", i.get("message").and_then(Value::as_str).unwrap_or(""))));
                    }
                    Some(v)
                }
                None => return Err(err_at("NF-VAR-012", "$.runtime_variables", "runtime-variables/active.json 不是合法 JSON")),
            }
        } else { baseline_rv.clone() }
    } else { baseline_rv.clone() };
    let rv_present = baseline_rv.is_some() || new_rv.is_some();
    let rv_analysis = crate::runtime_variables::variables_analysis(&verdict, baseline_rv.as_ref(), new_rv.as_ref())?;
    let rv_cmp = if rv_present { rv_analysis.get("comparison").and_then(Value::as_str) } else { None };
    let label = crate::runtime_variables::classification_with_variables(&verdict, &env_comparison, rv_cmp).to_string();
    if let Some(o) = report.as_object_mut() {
        o.remove("report_digest");
        o.remove("id");
        o.insert("environment".into(), env);
        o.insert("classification".into(), json!(label));
        if rv_present { o.insert("runtime_variables".into(), rv_analysis); }
    }
    let digest = report_digest_of(report)?;
    report["report_digest"] = json!(digest);
    report["id"] = json!(format!("rb_{}", &digest[..16]));
    if let Some(i) = validate(REPORT_SCHEMA_NAME, report).into_iter().next() {
        return Err(err("NF-RB-016", format!("nf-rebuild-report/1 附环境/变量分析后自检失败：{}（path={}）", i.message, i.path)));
    }
    let mut extra = environment_report_issues(report);
    extra.extend(crate::runtime_variables::variables_report_issues(report));
    if let Some(i) = extra.first() {
        let code = i.get("code").and_then(Value::as_str).unwrap_or("NF-RB-019");
        return Err(err(code, format!("附环境/变量分析后的重建报告不自洽：{}（path={}）", i.get("message").and_then(Value::as_str).unwrap_or(""), i.get("path").and_then(Value::as_str).unwrap_or("$"))));
    }
    let _ = timezone_req;
    Ok(())
}

fn rebuild_verify_inner(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err_at("NF-RB-001", "$", "rebuild-verify 请求必须是 JSON object"));
    }
    let root_s = match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => s.clone(),
        _ => return Err(err_at("NF-RB-001", "$.root", "缺 root（数据根路径，非空 string）")),
    };
    let root = PathBuf::from(root_s.replace('\\', "/"));
    let order_id_req: Option<String> = match req.get("order_id") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if !s.trim().is_empty() => Some(s.clone()),
        Some(_) => return Err(err_at("NF-RB-001", "$.order_id", "order_id 必须是非空 string")),
    };
    let run_dir_req: Option<String> = match req.get("run_dir") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if !s.trim().is_empty() => Some(s.clone()),
        Some(_) => return Err(err_at("NF-RB-001", "$.run_dir", "run_dir 必须是非空 string")),
    };
    let run_id_req: Option<String> = match req.get("run_id") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if !s.trim().is_empty() => Some(s.clone()),
        Some(_) => return Err(err_at("NF-RB-001", "$.run_id", "run_id 必须是非空 string")),
    };
    let run_index_req: Option<i64> = match req.get("run_index") {
        None | Some(Value::Null) => None,
        Some(v) if v.is_i64() => {
            let i = v.as_i64().unwrap_or(-1);
            if i < 0 {
                return Err(err_at("NF-RB-001", "$.run_index", "run_index 必须 >= 0（0-based，0=第一个 run）"));
            }
            Some(i)
        }
        Some(_) => return Err(err_at("NF-RB-001", "$.run_index", "run_index 必须是 integer")),
    };
    let max_preview: usize = match req.get("max_preview_bytes") {
        None | Some(Value::Null) => MAX_PREVIEW_DEFAULT,
        Some(v) => match v.as_u64() {
            Some(n) if n >= 16 && n <= MAX_PREVIEW_LIMIT as u64 => n as usize,
            _ => return Err(err_at("NF-RB-001", "$.max_preview_bytes", "max_preview_bytes 必须是 16..4096 的整数")),
        },
    };
    let temp_parent: Option<String> = match req.get("temp_dir") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) => Some(s.clone()),
        Some(_) => return Err(err_at("NF-RB-001", "$.temp_dir", "temp_dir 必须是 string")),
    };
    let at: String = match req.get("at") {
        None | Some(Value::Null) => now_iso(),
        Some(Value::String(s)) if !s.is_empty() => s.clone(),
        _ => return Err(err_at("NF-RB-001", "$.at", "at 必须是非空 ISO8601 string")),
    };

    // ---- resolve order (and order_id from run.json when only run_dir given)
    let mut order_id = match order_id_req.clone() {
        Some(s) => s,
        None => {
            let Some(rd) = &run_dir_req else {
                return Err(err_at("NF-RB-001", "$.order_id", "需要 order_id（或同时给 root + run_dir 以从 run.json.order_ref 解析）"));
            };
            if crate::fsutil::validate_rel_path(rd).is_err() {
                return Err(err_at("NF-RB-004", "$.run_dir", format!("run_dir 不安全：{rd:?}（必须 root 内相对 POSIX 路径）")));
            }
            let rj = match read_json_file(&root.join(rd).join("run.json")) {
                Some(v) => v,
                None => return Err(err_at("NF-RB-005", "$.run_dir", format!("无法读取 {rd}/run.json 来解析 order_id；请同时给 order_id"))),
            };
            match rj.pointer("/order_ref/order_id").and_then(Value::as_str) {
                Some(s) if !s.is_empty() => s.to_string(),
                _ => return Err(err_at("NF-RB-005", "$.run_dir", "run.json 缺 order_ref.order_id；请同时给 order_id")),
            }
        }
    };
    if !valid_order_id(&order_id) {
        return Err(err_at("NF-RB-001", "$.order_id", format!("order_id 非法：{order_id:?}（应为 po_...）")));
    }
    let order_path = root.join("orders").join(format!("{order_id}.json"));
    let order = match read_json_file(&order_path) {
        Some(v) => v,
        None => return Err(err_at("NF-RB-002", "$.order_id", format!("生产单不存在或不是合法 JSON：{}", order_path.display()))),
    };
    if let Some(i) = validate("nf-production-order", &order).into_iter().next() {
        return Err(err_at("NF-RB-002", "$.order_id", format!("生产单不满足 nf-production-order/1：{}（path={}）", i.message, i.path)));
    }
    order_id = order.get("id").and_then(Value::as_str).unwrap_or(&order_id).to_string();

    // ---- select run from order.runs
    let runs = order.get("runs").and_then(Value::as_array).cloned().unwrap_or_default();
    if runs.is_empty() {
        return Err(err_at("NF-RB-003", "$.runs", format!("生产单 {order_id} 没有已交付 run（order.runs 为空）；先 order run 完成一次交付")));
    }
    let selected: Option<Value> = if let Some(rd) = &run_dir_req {
        let norm = rd.trim_start_matches("./").trim_end_matches('/').to_string();
        runs.iter().find(|r| r.get("run_dir").and_then(Value::as_str) == Some(norm.as_str())).cloned()
    } else if let Some(rid) = &run_id_req {
        runs.iter().find(|r| r.get("run_id").and_then(Value::as_str) == Some(rid.as_str())).cloned()
    } else if let Some(i) = run_index_req {
        let idx = i as usize;
        if idx < runs.len() { Some(runs[idx].clone()) } else { None }
    } else {
        runs.last().cloned()
    };
    let Some(selected) = selected else {
        return Err(err_at("NF-RB-004", "$.run", "找不到匹配的 run：用 order show 查看 order.runs[].run_id/run_dir；run_index 须在 0..order.runs.len()-1"));
    };

    let run_id = selected.get("run_id").and_then(Value::as_str).unwrap_or("").to_string();
    let run_rel = selected.get("run_dir").and_then(Value::as_str).unwrap_or("").to_string();
    let rev = selected.get("revision").and_then(Value::as_i64).filter(|r| *r >= 1)
        .or_else(|| order.get("revision").and_then(Value::as_i64).filter(|r| *r >= 1))
        .unwrap_or(1);
    if run_id.is_empty() || run_rel.is_empty() {
        return Err(err_at("NF-RB-004", "$.run", "选中的 order.runs[] 引用缺 run_id/run_dir；订单引用不完整"));
    }
    if crate::fsutil::validate_rel_path(&run_rel).is_err() {
        return Err(err_at("NF-RB-004", "$.run_dir", format!("run_dir 不安全：{run_rel:?}（必须 root 内相对 POSIX 路径，拒绝 .. 与绝对路径）")));
    }
    let order_digest = digest_value(&order)?;
    let mut run_ref = json!({"run_id": run_id, "revision": rev, "run_dir": run_rel});
    if let Some(d) = dig_opt(selected.get("lock_digest")) {
        run_ref["lock_digest"] = json!(d);
    }
    if let Some(d) = dig_opt(selected.get("input_lock_digest")) {
        run_ref["input_lock_digest"] = json!(d);
    }
    if let Some(d) = selected.get("input_lock_id").and_then(Value::as_str) {
        if d.starts_with("fp_") && d.len() == 19 {
            run_ref["input_lock_id"] = json!(d);
        }
    }
    let run_dir = root.join(&run_rel);
    let order_id_s = order_id.clone();
    let order_digest_s = order_digest.clone();
    let at_s = at.clone();
    let make_blocked = |inputs: Value,
                        baseline_manifest_digest: Option<String>,
                        entries: Vec<Value>,
                        mut blockers: Vec<Value>,
                        temp: bool,
                        cleaned: bool,
                        before: &Option<String>| -> Result<(i32, Value), CoreError> {
        let isolation = isolation_json(&root, &run_rel, &order_digest_s, before, temp, cleaned, &mut blockers);
        let doc = build_report(ReportArgs {
            at: &at_s,
            order_id: &order_id_s,
            run_ref: &run_ref,
            inputs,
            baseline_manifest_digest,
            rebuild_manifest_digest: None,
            entries,
            blockers,
            isolation,
        })?;
        Ok((0, doc))
    };

    let mut inputs = json!({
        "order_digest": order_digest,
        "order_revision": rev,
        "pre_run_order_digest": Value::Null,
        "input_lock_digest": dig_opt(selected.get("input_lock_digest")),
        "run_lock_digest": dig_opt(selected.get("lock_digest")),
        "run_json_digest": Value::Null,
        "plan_digest": Value::Null
    });

    // ---- baseline run tree (needed for manifest digest / original-unchanged proof)
    let run_md = fs::symlink_metadata(&run_dir);
    if run_md.is_err() {
        let blockers = vec![blocker("NF-RB-005", &run_rel, format!("run 目录不存在：{run_rel}"), None)];
        return make_blocked(inputs, None, Vec::new(), blockers, false, true, &None);
    }
    let baseline = match read_tree(&run_dir) {
        Ok(t) => t,
        Err(e) => {
            let blockers = vec![blocker("NF-RB-005", &run_rel, format!("读取基线 run 目录失败（{}）：{}", e.code, e.message), None)];
            return make_blocked(inputs, None, Vec::new(), blockers, false, true, &None);
        }
    };
    let base_manifest_d = manifest_digest(&baseline).ok();
    let before = original_state_digest(&root, &run_rel, &order_digest);

    // ---- run.json
    let mut blockers: Vec<Value> = Vec::new();
    let rj_parsed = match baseline.get("run.json") {
        Some(f) => match crate::canonical::parse_json_bytes(&f.data) {
            Ok(v) => Some(v),
            Err(_) => {
                blockers.push(blocker("NF-RB-005", "run.json", "基线 run.json 不是合法 JSON", None));
                None
            }
        },
        None => {
            blockers.push(blocker("NF-RB-005", "run.json", format!("基线 run 目录缺 run.json：{run_rel}"), None));
            None
        }
    };
    let Some(rj) = rj_parsed else {
        return make_blocked(inputs, base_manifest_d, Vec::new(), blockers, false, true, &before);
    };
    if rj.get("schema").and_then(Value::as_str) != Some("nf-run/1") {
        blockers.push(blocker("NF-RB-005", "run.json.schema", format!("run.json 不是 nf-run/1：{:?}", rj.get("schema")), None));
    }
    if rj.get("status").and_then(Value::as_str) != Some("completed") {
        blockers.push(blocker("NF-RB-009", "run.json.status", format!("基线 run 状态不是 completed：{:?}（v1 只重建已完成的交付 run）", rj.get("status")), None));
    }
    if rj.get("mode").and_then(Value::as_str) != Some("all") {
        blockers.push(blocker("NF-RB-009", "run.json.mode", format!("基线 run mode 不是 all：{:?}（v1 只重建一次跑完的 all run；分步/until 请重新 order run --mode all）", rj.get("mode")), None));
    }
    if let Some(f) = baseline.get("run.json") {
        inputs["run_json_digest"] = json!(f.digest);
    }

    // ---- plan.json
    let plan_opt: Option<Value> = match baseline.get("plan.json") {
        Some(f) => match crate::canonical::parse_json_bytes(&f.data) {
            Ok(v) => Some(v),
            Err(_) => {
                blockers.push(blocker("NF-RB-005", "plan.json", "基线 plan.json 不是合法 JSON", None));
                None
            }
        },
        None => {
            blockers.push(blocker("NF-RB-005", "plan.json", "基线 run 目录缺 plan.json", None));
            None
        }
    };
    let mut plan_pd: Option<String> = None;
    if let Some(plan) = &plan_opt {
        let pd = digest_value(plan).ok();
        let rj_pd = rj.get("plan_digest").and_then(Value::as_str).unwrap_or("");
        match &pd {
            Some(d) => {
                inputs["plan_digest"] = json!(d);
                plan_pd = Some(d.clone());
                if d != rj_pd {
                    blockers.push(blocker("NF-RB-008", "run.json.plan_digest", format!("run.json.plan_digest={rj_pd} 与 plan.json 复算 {d} 不一致（run 记录/计划被改？）"), None));
                }
            }
            None => blockers.push(blocker("NF-RB-005", "plan.json", "plan.json 无法复算 canonical digest", None)),
        }
        if let Some(i) = validate("nf-assembly-plan-v2", plan).into_iter().next() {
            blockers.push(blocker("NF-RB-005", "plan.json", format!("plan.json 不满足 nf-assembly-plan/2：{}（path={}）", i.message, i.path), None));
        }
        let steps = plan.get("steps").and_then(Value::as_array).cloned().unwrap_or_default();
        let gates: Vec<String> = steps.iter().filter(|s| s.get("executor").and_then(Value::as_str) == Some("gate"))
            .filter_map(|s| s.get("id").and_then(Value::as_str).map(String::from)).collect();
        if !gates.is_empty() {
            blockers.push(blocker("NF-RB-009", "plan.json.steps", format!("计划含 gate 步 {}：v1 重建不自动确认 gate，无法按同决策重放；请拆掉 gate 或改 plans 后重新交付", gates.join(",")), None));
        }
    }

    // ---- lock.json (run-lock)
    let mut rl_opt: Option<Value> = None;
    match baseline.get("lock.json") {
        Some(f) => match crate::canonical::parse_json_bytes(&f.data) {
            Ok(v) => {
                match crate::run_lock::require_valid_lock(&v, true) {
                    Ok(d) => {
                        let rj_ld = rj.get("lock_digest").and_then(Value::as_str).unwrap_or("");
                        let sel_ld = selected.get("lock_digest").and_then(Value::as_str).unwrap_or("");
                        if d != rj_ld {
                            blockers.push(blocker("NF-RB-008", "run.json.lock_digest", format!("lock.json lock_digest={d} 与 run.json.lock_digest={rj_ld} 不一致（锁被换/被改？）"), None));
                        }
                        if !sel_ld.is_empty() && d != sel_ld {
                            blockers.push(blocker("NF-RB-008", "order.runs[].lock_digest", format!("lock.json lock_digest={d} 与 order.runs[].lock_digest={sel_ld} 不一致"), None));
                        }
                        if let Some(oref) = v.get("order_ref").filter(|o| o.is_object()) {
                            if oref.get("order_id").and_then(Value::as_str) != Some(order_id_s.as_str())
                                || oref.get("revision").and_then(Value::as_i64) != Some(rev)
                            {
                                blockers.push(blocker("NF-RB-008", "lock.json.order_ref", "lock.json.order_ref 的 order_id/revision 与所选 run 不一致（不得混用别的单/修订的锁）", None));
                            }
                        }
                        inputs["run_lock_digest"] = json!(d);
                        rl_opt = Some(v);
                    }
                    Err(e) => {
                        blockers.push(raw_blocker("NF-RB-008", "lock.json", format!("基线 lock.json 自检失败（{}）：{}", e.code, e.message), e.fix.clone(), None));
                        inputs["run_lock_digest"] = json!(dig_opt(rj.get("lock_digest")));
                    }
                }
            }
            Err(_) => blockers.push(blocker("NF-RB-006", "lock.json", "基线 lock.json 不是合法 JSON", None)),
        },
        None => blockers.push(blocker("NF-RB-006", "lock.json", "基线 run 目录缺 lock.json（运行锁缺失，旧单不能冒充已锁）", None)),
    }

    // ---- input-lock.json
    let mut il_opt: Option<Value> = None;
    match baseline.get("input-lock.json") {
        Some(f) => match crate::canonical::parse_json_bytes(&f.data) {
            Ok(v) => match crate::input_lock::require_valid_lock(&v) {
                Ok(d) => {
                    let rj_ild = rj.get("input_lock_digest").and_then(Value::as_str).unwrap_or("");
                    if rj_ild.is_empty() {
                        blockers.push(blocker("NF-RB-007", "run.json.input_lock_digest", "run.json 未记录 input_lock_digest（legacy 无输入指纹锁的 run 不能假通过）", None));
                    } else if rj_ild != d {
                        blockers.push(blocker("NF-RB-008", "run.json.input_lock_digest", format!("input-lock.json lock_digest={d} 与 run.json.input_lock_digest={rj_ild} 不一致（输入锁被换/被改？）"), None));
                    }
                    if let Some(rl) = &rl_opt {
                        if let Some(rld) = rl.get("input_lock_digest").and_then(Value::as_str) {
                            if rld != d {
                                blockers.push(blocker("NF-RB-008", "lock.json.input_lock_digest", format!("lock.json input_lock_digest={rld} 与 input-lock.json lock_digest={d} 不一致"), None));
                            }
                        } else {
                            blockers.push(blocker("NF-RB-008", "lock.json.input_lock_digest", "lock.json 缺 input_lock_digest（与所选带输入锁的 run 不一致；不得混用未锁输入指纹的运行锁）", None));
                        }
                        if let Some(fps) = rl.get("input_fingerprints").and_then(Value::as_array) {
                            let il_entries = v.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
                            if fps.len() != il_entries.len() {
                                blockers.push(blocker("NF-RB-008", "lock.json.input_fingerprints", format!("lock.json input_fingerprints 有 {} 条，input-lock.json entries 有 {} 条，不一致", fps.len(), il_entries.len()), None));
                            } else {
                                for (i, (fp, en)) in fps.iter().zip(il_entries.iter()).enumerate() {
                                    let same = fp.get("slot") == en.get("slot") && fp.get("digest") == en.get("digest") && fp.get("bytes") == en.get("bytes");
                                    if !same {
                                        blockers.push(blocker("NF-RB-008", &format!("lock.json.input_fingerprints[{i}]"), format!("lock.json 输入指纹与 input-lock.json 槽位不一致（slot={}）", en.get("slot").and_then(Value::as_str).unwrap_or("?")), en.get("slot").and_then(Value::as_str)));
                                    }
                                }
                            }
                        } else {
                            blockers.push(blocker("NF-RB-008", "lock.json.input_fingerprints", "lock.json 缺 input_fingerprints（输入指纹链不完整）", None));
                        }
                    }
                    inputs["input_lock_digest"] = json!(d);
                    let seld = dig_opt(selected.get("input_lock_digest"));
                    if let Some(sd) = &seld {
                        if sd != &d {
                            blockers.push(blocker("NF-RB-008", "order.runs[].input_lock_digest", format!("input-lock.json lock_digest={d} 与 order.runs[].input_lock_digest={sd} 不一致"), None));
                        }
                    }
                    il_opt = Some(v);
                }
                Err(e) => {
                    blockers.push(raw_blocker("NF-RB-008", "input-lock.json", format!("基线 input-lock.json 自检失败（{}）：{}", e.code, e.message), e.fix.clone(), None));
                    inputs["input_lock_digest"] = json!(dig_opt(rj.get("input_lock_digest")));
                }
            },
            Err(_) => blockers.push(blocker("NF-RB-007", "input-lock.json", "基线 input-lock.json 不是合法 JSON", None)),
        },
        None => blockers.push(blocker("NF-RB-007", "input-lock.json", "基线 run 目录缺 input-lock.json（无输入指纹锁；legacy 旧 run 不能假通过）", None)),
    }

    if !blockers.is_empty() {
        return make_blocked(inputs, base_manifest_d, Vec::new(), blockers, false, true, &before);
    }
    let rl = rl_opt.unwrap();
    let il = il_opt.unwrap();
    let plan = plan_opt.unwrap();
    let il_entries = il.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();

    // ---- pre-run order snapshot (exact order the pipeline saw) or derive from order history
    let pre_order: Option<Value> = if let Some(f) = baseline.get("rebuild-source/order.json") {
        match crate::canonical::parse_json_bytes(&f.data) {
            Ok(v) if v.is_object() => Some(v),
            _ => {
                blockers.push(blocker("NF-RB-011", "rebuild-source/order.json", "rebuild-source/order.json 不是合法 JSON；拒绝用当前 order 猜", None));
                None
            }
        }
    } else {
        derive_pre_run_order_local(&order, &run_rel)
    };
    let pre_order = match pre_order {
        Some(v) => v,
        None => {
            blockers.push(blocker("NF-RB-011", "rebuild-source/order.json", "无法还原 run 前的 order 快照（run 之后订单又被修改且旧版 run 没有 rebuild-source/order.json 快照）；用当前 CLI 重新 order run 生成快照后再验证", None));
            return make_blocked(inputs, base_manifest_d, Vec::new(), blockers, false, true, &before);
        }
    };
    let pre_digest = digest_value(&pre_order).ok();
    inputs["pre_run_order_digest"] = json!(pre_digest.clone());
    if pre_order.get("id").and_then(Value::as_str) != Some(order_id_s.as_str()) {
        blockers.push(blocker("NF-RB-008", "rebuild-source/order.json.id", format!("run 前 order 快照 id={:?} 与所选 order_id={order_id_s} 不符", pre_order.get("id")), None));
    }
    if il.get("order_ref").and_then(Value::as_str) != Some(order_id_s.as_str())
        || il.get("order_revision").and_then(Value::as_i64) != Some(rev)
    {
        blockers.push(blocker("NF-RB-008", "input-lock.json.order_ref", "input-lock.json 的 order_ref/order_revision 与所选 run/order 不一致（输入锁不属于这份 order/修订）", None));
    }
    if let Some(want) = il.get("order_inputs_digest").and_then(Value::as_str) {
        let got = digest_value(pre_order.get("inputs").unwrap_or(&Value::Array(vec![]))).unwrap_or_default();
        if got != want {
            blockers.push(blocker("NF-RB-008", "input-lock.json.order_inputs_digest", format!("input-lock.json order_inputs_digest={want} 与 run 前 order.inputs 复算 {got} 不一致（order 的输入声明在 run 后被改？）"), None));
        }
    }
    if !blockers.is_empty() {
        return make_blocked(inputs, base_manifest_d, Vec::new(), blockers, false, true, &before);
    }

    // ---- snapshot spec / inputs (only needed for spec-rendered outputs)
    let mut snapshot_issues: Vec<Value> = Vec::new();
    let snapshot_inputs: Option<Value> = match baseline.get("rebuild-source/inputs.json") {
        Some(f) => match crate::canonical::parse_json_bytes(&f.data) {
            Ok(v) if v.is_object() => Some(v),
            _ => {
                snapshot_issues.push(blocker("NF-RB-011", "rebuild-source/inputs.json", "rebuild-source/inputs.json 不是合法 JSON object", None));
                None
            }
        },
        None => None,
    };
    let snapshot_spec: Option<Value> = match baseline.get("rebuild-source/spec.json") {
        Some(f) => match crate::canonical::parse_json_bytes(&f.data) {
            Ok(v) if v.is_object() => Some(v),
            _ => {
                snapshot_issues.push(blocker("NF-RB-011", "rebuild-source/spec.json", "rebuild-source/spec.json 不是合法 JSON object", None));
                None
            }
        },
        None => None,
    };

    // inline text inputs must come from the run snapshot (lock itself never stores text)
    let mut texts_map: BTreeMap<String, String> = BTreeMap::new();
    let has_spec_outputs = ["result.md", "result.meta.json", "provenance.json"].iter().any(|n| baseline.contains_key(*n))
        || baseline.get("rebuild-source/spec.json").is_some();
    for e in &il_entries {
        let slot = e.get("slot").and_then(Value::as_str).unwrap_or("").to_string();
        let source = e.get("source").and_then(Value::as_str).unwrap_or("");
        if e.get("kind").and_then(Value::as_str) == Some("text") && source.starts_with("inline:") {
            let t = snapshot_inputs.as_ref().and_then(|m| m.get(&slot)).and_then(Value::as_str).map(|s| s.to_string());
            match t {
                Some(s) => {
                    texts_map.insert(slot.clone(), s);
                }
                None => snapshot_issues.push(blocker("NF-RB-011", &format!("rebuild-source/inputs.json#{}", slot), format!("内联文本输入槽 {slot} 缺原文快照（input-lock 不存正文）；无法按同输入重建"), Some(&slot))),
            }
        }
    }
    if has_spec_outputs {
        if snapshot_spec.is_none() && !snapshot_issues.iter().any(|b| b["path"] == "rebuild-source/spec.json") {
            snapshot_issues.push(blocker("NF-RB-011", "rebuild-source/spec.json", "基线 run 有 result.md/provenance 等 spec 输出，但缺 rebuild-source/spec.json 快照（旧版 run 未快照）；无法同输入重建输出", None));
        }
        if snapshot_inputs.is_none() && !snapshot_issues.iter().any(|b| b["path"] == "rebuild-source/inputs.json") {
            snapshot_issues.push(blocker("NF-RB-011", "rebuild-source/inputs.json", "基线 run 有 spec 输出，但缺 rebuild-source/inputs.json 快照；无法同输入重建输出", None));
        }
    }

    // ---- build isolated temp root and run real pipeline
    let temp = match TempRoot::create(temp_parent.as_deref()) {
        Ok(t) => t,
        Err(e) => {
            let blockers = vec![raw_blocker("NF-RB-014", "$.temp_dir", e.message.clone(), e.fix.clone(), None)];
            return make_blocked(inputs, base_manifest_d, Vec::new(), blockers, false, true, &before);
        }
    };
    let temp_root = temp.path().join("root");
    if let Err(e) = fs::create_dir_all(temp_root.join("orders")) {
        let blockers = vec![blocker("NF-RB-014", "$.temp_dir", format!("创建临时 root 失败：{e}"), None)];
        let _ = temp.cleanup();
        return make_blocked(inputs, base_manifest_d, Vec::new(), blockers, false, true, &before);
    }
    // write pre-run order snapshot into temp root layout (does not affect digest comparison; isolated copy)
    if let Ok(ob) = canonical_bytes(&pre_order) {
        let _ = fs::write(temp_root.join("orders").join(format!("{order_id_s}.json")), &ob);
    }

    // copy input content by input-lock (same relative layout) into isolated temp root; mismatch handled per slot below
    let mut copy_errs: BTreeMap<String, String> = BTreeMap::new();
    for e in &il_entries {
        let slot = e.get("slot").and_then(Value::as_str).unwrap_or("").to_string();
        let source = e.get("source").and_then(Value::as_str).unwrap_or("").to_string();
        let kind = e.get("kind").and_then(Value::as_str).unwrap_or("");
        if kind == "text" && source.starts_with("inline:") {
            continue;
        }
        if source.is_empty() || crate::fsutil::validate_rel_path(&source).is_err() {
            copy_errs.insert(slot, format!("输入槽 source 不安全或为空：{source:?}"));
            continue;
        }
        let src = root.join(&source);
        match read_regular_bytes(&src, &root) {
            Ok(bytes) => {
                if let Err(e) = write_temp_file(&temp_root, &source, &bytes) {
                    copy_errs.insert(slot, format!("复制输入到隔离临时目录失败：{e}"));
                }
            }
            Err(e) => {
                copy_errs.insert(slot, e);
            }
        }
    }

    // per-slot compare: baseline input-lock entry (old) vs recomputed actual content in temp root (new)
    let mut slot_entries: Vec<Value> = Vec::new();
    let mut slot_blockers: Vec<Value> = Vec::new();
    for e in &il_entries {
        let slot = e.get("slot").and_then(Value::as_str).unwrap_or("").to_string();
        let source = e.get("source").and_then(Value::as_str).unwrap_or("").to_string();
        let old = json!({"digest": e.get("digest").cloned().unwrap_or(Value::Null), "bytes": e.get("bytes").cloned().unwrap_or(Value::Null)});
        let base_entry = |new: Value, state: &str| -> Value {
            json!({
                "kind": "slot", "key": format!("slot:{slot}"), "slot": slot.clone(), "path": source.clone(),
                "relative_path": Value::Null, "old": old.clone(), "new": new, "state": state
            })
        };
        if let Some(msg) = copy_errs.get(&slot) {
            slot_blockers.push(blocker("NF-RB-010", &format!("inputs/{slot}"), format!("输入槽 {slot} 的源（{source}）不可用：{msg}"), Some(&slot)));
            slot_entries.push(base_entry(Value::Null, "missing"));
            continue;
        }
        match crate::input_lock::live_actual(e, Some(&temp_root), &texts_map) {
            Ok((d, b)) => {
                let od = e.get("digest").and_then(Value::as_str).unwrap_or("");
                let ob = e.get("bytes").and_then(Value::as_u64).unwrap_or(u64::MAX);
                let same = d == od && b == ob;
                if same {
                    slot_entries.push(base_entry(json!({"digest": d, "bytes": b}), "equal"));
                } else {
                    slot_blockers.push(blocker("NF-RB-010", &format!("inputs/{slot}"), format!("输入槽 {slot}（{source}）实际内容与基线 input-lock 不符：基线 digest={od} {ob}B，当前 {d} {b}B；不静默改用已变输入"), Some(&slot)));
                    slot_entries.push(base_entry(json!({"digest": d, "bytes": b}), "different"));
                }
            }
            Err(er) => {
                slot_blockers.push(blocker("NF-RB-010", &format!("inputs/{slot}"), format!("输入槽 {slot}（{source}）无法按基线输入锁复算（{}）：{}", er.code, er.message), Some(&slot)));
                slot_entries.push(base_entry(Value::Null, "missing"));
            }
        }
    }
    if !slot_blockers.is_empty() || !snapshot_issues.is_empty() {
        // inputs differ / not recoverable → blocked, zero rebuild output (never fake-identical)
        let mut bl = slot_blockers;
        bl.extend(snapshot_issues);
        let cleaned = temp.cleanup();
        let mut all_entries = slot_entries;
        // keep deterministic order (slot already sorted by input-lock)
        all_entries.shrink_to_fit();
        let isolation = isolation_json(&root, &run_rel, &order_digest_s, &before, true, cleaned, &mut bl);
        let doc = build_report(ReportArgs {
            at: &at_s,
            order_id: &order_id_s,
            run_ref: &run_ref,
            inputs,
            baseline_manifest_digest: base_manifest_d,
            rebuild_manifest_digest: None,
            entries: all_entries,
            blockers: bl,
            isolation,
        })?;
        return Ok((0, doc));
    }

    // ---- rebuild input-lock in temp root from the same pre-run order + actual content
    let mut il_req = Map::new();
    il_req.insert("root".into(), json!(temp_root.display().to_string()));
    il_req.insert("order".into(), pre_order.clone());
    if !texts_map.is_empty() {
        let mut tm = Map::new();
        for (k, v) in &texts_map {
            tm.insert(k.clone(), json!(v));
        }
        il_req.insert("texts".into(), Value::Object(tm));
    }
    if let Some(c) = il.get("created_at").and_then(Value::as_str).filter(|s| !s.is_empty()) {
        il_req.insert("at".into(), json!(c));
    }
    let il2 = match crate::input_lock::build_lock(&Value::Object(il_req)) {
        Ok(v) => v,
        Err(e) => {
            let b = raw_blocker("NF-RB-010", "input-lock.json", format!("隔离 temp root 中重建输入指纹锁失败（{}）：{}", e.code, e.message), e.fix.clone(), None);
            let cleaned = temp.cleanup();
            let mut bl = vec![b];
            let isolation = isolation_json(&root, &run_rel, &order_digest_s, &before, true, cleaned, &mut bl);
            let doc = build_report(ReportArgs {
                at: &at_s, order_id: &order_id_s, run_ref: &run_ref, inputs,
                baseline_manifest_digest: base_manifest_d, rebuild_manifest_digest: None,
                entries: slot_entries, blockers: bl, isolation,
            })?;
            return Ok((0, doc));
        }
    };
    let il2_digest = il2.get("lock_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let base_il_digest = il.get("lock_digest").and_then(Value::as_str).unwrap_or("").to_string();
    if il2_digest != base_il_digest {
        let b = blocker("NF-RB-008", "input-lock.json.lock_digest", format!("隔离 temp root 重建的 input-lock digest={il2_digest} 与基线 {base_il_digest} 不符（同输入未得同锁）"), None);
        let cleaned = temp.cleanup();
        let mut bl = vec![b];
        let isolation = isolation_json(&root, &run_rel, &order_digest_s, &before, true, cleaned, &mut bl);
        let doc = build_report(ReportArgs {
            at: &at_s, order_id: &order_id_s, run_ref: &run_ref, inputs,
            baseline_manifest_digest: base_manifest_d, rebuild_manifest_digest: None,
            entries: slot_entries, blockers: bl, isolation,
        })?;
        return Ok((0, doc));
    }

    // ---- real assemble-run in isolated temp root (same plan/lock/input-lock, order_ref, preflight/can_build digests)
    let tmp_run_rel = format!("runs/{order_id_s}/r{rev}-01");
    let tmp_run_dir = temp_root.join("runs").join(&order_id_s).join(format!("r{rev}-01"));
    if let Err(e) = fs::create_dir_all(&tmp_run_dir) {
        let b = blocker("NF-RB-014", "$.temp_dir", format!("创建临时 run 目录失败：{e}"), None);
        let cleaned = temp.cleanup();
        let mut bl = vec![b];
        let isolation = isolation_json(&root, &run_rel, &order_digest_s, &before, true, cleaned, &mut bl);
        let doc = build_report(ReportArgs {
            at: &at_s, order_id: &order_id_s, run_ref: &run_ref, inputs,
            baseline_manifest_digest: base_manifest_d, rebuild_manifest_digest: None,
            entries: slot_entries, blockers: bl, isolation,
        })?;
        return Ok((0, doc));
    }
    let mut rreq = Map::new();
    rreq.insert("plan".into(), plan.clone());
    rreq.insert("mode".into(), json!("all"));
    rreq.insert("run_dir".into(), json!(tmp_run_dir.display().to_string()));
    rreq.insert("order_ref".into(), json!({"order_id": order_id_s, "revision": rev}));
    rreq.insert("lock".into(), rl.clone());
    rreq.insert("input_lock".into(), il2.clone());
    for k in ["preflight_digest", "can_build_digest"] {
        if let Some(v) = rj.get(k).filter(|v| v.is_string()) {
            rreq.insert(k.to_string(), v.clone());
        }
    }
    let run_res = crate::ops::run::assemble_run(&Value::Object(rreq));
    let mut rebuild_blockers: Vec<Value> = Vec::new();
    let mut gate_stopped = false;
    match run_res {
        Ok((0, st)) => {
            let status = st.get("status").and_then(Value::as_str).unwrap_or("");
            if status != "completed" {
                gate_stopped = status == "awaiting_gate";
                rebuild_blockers.push(blocker("NF-RB-013", "run.json.status", format!("隔离重建的 run 状态不是 completed：{status}（可能计划含 gate 步；v1 不自动确认 gate）"), None));
            }
            let st_ld = st.get("lock_digest").and_then(Value::as_str).unwrap_or("");
            let want_ld = rl.get("lock_digest").and_then(Value::as_str).unwrap_or("");
            if st_ld != want_ld {
                rebuild_blockers.push(blocker("NF-RB-013", "run.json.lock_digest", format!("隔离重建 run.lock_digest={st_ld} 与基线锁 {want_ld} 不一致"), None));
            }
            let st_ild = st.get("input_lock_digest").and_then(Value::as_str).unwrap_or("");
            if st_ild != base_il_digest {
                rebuild_blockers.push(blocker("NF-RB-013", "run.json.input_lock_digest", format!("隔离重建 run.input_lock_digest={st_ild} 与基线输入锁 {base_il_digest} 不一致"), None));
            }
        }
        Ok((_, rep)) => {
            let msg = rep.pointer("/issues/0/message").and_then(Value::as_str).map(|s| s.to_string())
                .or_else(|| rep.get("message").and_then(Value::as_str).map(|s| s.to_string()))
                .unwrap_or_else(|| { let s = rep.to_string(); if s.len() > 200 { s[..200].to_string() } else { s } });
            rebuild_blockers.push(raw_blocker("NF-RB-012", "$.assemble_run", format!("assemble-run 失败（隔离重建）：{msg}"), "按 blockers 指向的原错误修复后重跑；不要手改原交付或将未完成当通过".to_string(), None));
        }
        Err(e) => {
            rebuild_blockers.push(raw_blocker("NF-RB-012", e.path.as_deref().unwrap_or("$.assemble_run"), format!("assemble-run 失败（{}）：{}（隔离重建）", e.code, e.message), e.fix.clone(), None));
        }
    }
    if !rebuild_blockers.is_empty() {
        let _ = gate_stopped;
        let cleaned = temp.cleanup();
        let mut bl = rebuild_blockers;
        let isolation = isolation_json(&root, &run_rel, &order_digest_s, &before, true, cleaned, &mut bl);
        let doc = build_report(ReportArgs {
            at: &at_s, order_id: &order_id_s, run_ref: &run_ref, inputs,
            baseline_manifest_digest: base_manifest_d, rebuild_manifest_digest: None,
            entries: slot_entries, blockers: bl, isolation,
        })?;
        return Ok((0, doc));
    }

    // ---- spec-rendered outputs: use real assemble op with the run's snapshot spec/inputs/pre-run order
    let mut out_blockers: Vec<Value> = Vec::new();
    if has_spec_outputs {
        match (&snapshot_spec, &snapshot_inputs) {
            (Some(spec), Some(inputs_doc)) => {
                let areq = json!({
                    "plan": plan,
                    "spec": spec,
                    "inputs": inputs_doc,
                    "with_spans": true,
                    "with_provenance": true,
                    "order": pre_order,
                    "out_dir": tmp_run_dir.display().to_string()
                });
                match crate::ops::assemble::assemble(&areq) {
                    Ok((0, _)) => {}
                    Ok((_, rep)) => {
                        let msg = rep.pointer("/issues/0/message").and_then(Value::as_str).map(|s| s.to_string())
                            .or_else(|| rep.get("message").and_then(Value::as_str).map(|s| s.to_string()))
                            .unwrap_or_else(|| "assemble 返回非零（无 message）".to_string());
                        out_blockers.push(blocker("NF-RB-012", "$.assemble", format!("assemble 重渲染 spec 输出失败（隔离重建）：{msg}"), None));
                    }
                    Err(e) => {
                        out_blockers.push(raw_blocker("NF-RB-012", e.path.as_deref().unwrap_or("$.assemble"), format!("assemble 重渲染 spec 输出失败（{}）：{}（隔离重建）", e.code, e.message), e.fix.clone(), None));
                    }
                }
            }
            _ => {
                // snapshot_issues was empty above only if both present; guard anyway
                out_blockers.push(blocker("NF-RB-011", "rebuild-source/spec.json", "缺 spec/inputs 快照，无法同输入重建 spec 输出", None));
            }
        }
    }

    // copy rebuild-source snapshot files into rebuilt run dir (same bytes) so baseline snapshot files have equal entries
    if let Some(sf) = baseline.get("rebuild-source/order.json") {
        let _ = write_temp_file(&tmp_run_dir, "rebuild-source/order.json", &sf.data);
    }
    if let Some(sf) = baseline.get("rebuild-source/spec.json") {
        let _ = write_temp_file(&tmp_run_dir, "rebuild-source/spec.json", &sf.data);
    }
    if let Some(sf) = baseline.get("rebuild-source/inputs.json") {
        let _ = write_temp_file(&tmp_run_dir, "rebuild-source/inputs.json", &sf.data);
    }

    // ---- compare baseline run tree vs isolated rebuild tree file by file
    let rebuilt = match read_tree(&tmp_run_dir) {
        Ok(t) => t,
        Err(e) => {
            let b = blocker("NF-RB-014", "$.temp_dir", format!("读取隔离重建 run 目录失败（{}）：{}", e.code, e.message), None);
            let cleaned = temp.cleanup();
            let mut bl = vec![b];
            let isolation = isolation_json(&root, &run_rel, &order_digest_s, &before, true, cleaned, &mut bl);
            let doc = build_report(ReportArgs {
                at: &at_s, order_id: &order_id_s, run_ref: &run_ref, inputs,
                baseline_manifest_digest: base_manifest_d, rebuild_manifest_digest: None,
                entries: slot_entries, blockers: bl, isolation,
            })?;
            return Ok((0, doc));
        }
    };
    let rebuilt_md = manifest_digest(&rebuilt).ok();
    let outputs_set = output_path_set(&plan, &baseline, &rebuilt);
    let mut paths: BTreeSet<String> = baseline.keys().cloned().collect();
    paths.extend(rebuilt.keys().cloned());
    let mut file_entries: Vec<Value> = Vec::new();
    let mut output_entries: Vec<Value> = Vec::new();
    for rel in paths {
        let old = baseline.get(&rel);
        let new = rebuilt.get(&rel);
        let kind = if outputs_set.contains(&rel) { "output" } else { "file" };
        let mut e = Map::new();
        e.insert("kind".into(), json!(kind));
        e.insert("key".into(), json!(format!("{kind}:{rel}")));
        e.insert("slot".into(), Value::Null);
        e.insert("path".into(), json!(rel));
        e.insert("relative_path".into(), json!(format!("{}/{}", run_rel, rel)));
        e.insert("old".into(), match old {
            Some(f) => json!({"digest": f.digest, "bytes": f.bytes}),
            None => Value::Null,
        });
        e.insert("new".into(), match new {
            Some(f) => json!({"digest": f.digest, "bytes": f.bytes}),
            None => Value::Null,
        });
        match (old, new) {
            (Some(o), Some(n)) => {
                if o.digest == n.digest && o.bytes == n.bytes {
                    e.insert("state".into(), json!("equal"));
                } else {
                    e.insert("state".into(), json!("different"));
                    e.insert("first_diff".into(), first_diff(&o.data, &n.data, max_preview));
                }
            }
            (Some(_), None) => {
                e.insert("state".into(), json!("missing"));
            }
            (None, Some(_)) => {
                e.insert("state".into(), json!("extra"));
            }
            (None, None) => continue,
        }
        let val = Value::Object(e);
        if kind == "output" { output_entries.push(val); } else { file_entries.push(val); }
    }

    let mut all_entries = slot_entries;
    all_entries.extend(file_entries);
    all_entries.extend(output_entries);

    // ---- isolation proof: original baseline must be byte-identical before/after
    let cleaned = temp.cleanup();
    let mut all_blockers = out_blockers;
    let isolation = isolation_json(&root, &run_rel, &order_digest_s, &before, true, cleaned, &mut all_blockers);
    let doc = build_report(ReportArgs {
        at: &at_s,
        order_id: &order_id_s,
        run_ref: &run_ref,
        inputs,
        baseline_manifest_digest: base_manifest_d,
        rebuild_manifest_digest: rebuilt_md,
        entries: all_entries,
        blockers: all_blockers,
        isolation,
    })?;
    let _ = (tmp_run_rel, plan_pd, il2_digest);
    Ok((0, doc))
}

// ---------------------------------------------------------------- report integrity / verify

fn summary_counts_match(stored: &Value, computed: &Value) -> bool {
    ["total", "equal", "different", "missing", "extra"].iter()
        .all(|k| stored.get(*k) == computed.get(*k))
}

fn report_integrity_issues(report: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    let schema_issues = validate(REPORT_SCHEMA_NAME, report);
    let schema_ok = schema_issues.is_empty();
    for i in &schema_issues {
        issues.push(issue("NF-RB-016", &i.path, format!("报告不满足 nf-rebuild-report/1：{}", i.message)));
    }
    if !schema_ok {
        return issues;
    }
    let stored = report.get("report_digest").and_then(Value::as_str).unwrap_or("");
    let computed = report_digest_of(report).ok();
    if computed.as_deref() != Some(stored) {
        issues.push(issue("NF-RB-018", "$.report_digest", format!("report_digest 与复算不一致：stored {stored} computed {}", computed.clone().unwrap_or_default())));
    }
    if let Some(d) = &computed {
        let want_id = format!("rb_{}", &d[..16]);
        if report.get("id").and_then(Value::as_str) != Some(want_id.as_str()) {
            issues.push(issue("NF-RB-018", "$.id", format!("id 与 report_digest 派生不一致：stored {} computed {want_id}", report.get("id").and_then(Value::as_str).unwrap_or(""))));
        }
    }
    let entries = report.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
    let summary = summarize(&entries);
    if !summary_counts_match(&report["summary"], &summary) {
        issues.push(issue("NF-RB-019", "$.summary", format!("summary 与 entries 不一致：stored {} computed {}", report["summary"], summary)));
    } else if let Some(bk) = report["summary"].get("by_kind") {
        if bk != &summary["by_kind"] {
            issues.push(issue("NF-RB-019", "$.summary.by_kind", "summary.by_kind 与 entries kind 计数不一致"));
        }
    }
    for (i, e) in entries.iter().enumerate() {
        let p = format!("$.entries[{i}]");
        let state = e.get("state").and_then(Value::as_str).unwrap_or("");
        let kind = e.get("kind").and_then(Value::as_str).unwrap_or("");
        let old = &e["old"];
        let new = &e["new"];
        let key = e.get("key").and_then(Value::as_str).unwrap_or("");
        let want_key = match kind {
            "slot" => format!("slot:{}", e.get("slot").and_then(Value::as_str).unwrap_or("")),
            _ => format!("{kind}:{}", e.get("path").and_then(Value::as_str).unwrap_or("")),
        };
        if key != want_key {
            issues.push(issue("NF-RB-019", &format!("{p}.key"), format!("entry key={key:?} 与 kind/path 不一致（应为 {want_key}）")));
        }
        match state {
            "equal" => {
                if old.is_null() || new.is_null() || old != new {
                    issues.push(issue("NF-RB-019", &format!("{p}.state"), "state=equal 但 old/new 缺失或不相同"));
                }
            }
            "different" => {
                if old.is_null() || new.is_null() {
                    issues.push(issue("NF-RB-019", &format!("{p}.state"), "state=different 但 old 或 new 为 null"));
                } else if old.get("digest") == new.get("digest") && old.get("bytes") == new.get("bytes") {
                    issues.push(issue("NF-RB-019", &format!("{p}.state"), "state=different 但 old/new digest+bytes 相同"));
                }
                if e.get("first_diff").is_none() {
                    issues.push(issue("NF-RB-019", &format!("{p}.first_diff"), "state=different 的 entry 缺 first_diff 定位"));
                }
            }
            "missing" => {
                if !new.is_null() || old.is_null() {
                    issues.push(issue("NF-RB-019", &format!("{p}.state"), "state=missing 要求 old!=null 且 new=null"));
                }
            }
            "extra" => {
                if !old.is_null() || new.is_null() {
                    issues.push(issue("NF-RB-019", &format!("{p}.state"), "state=extra 要求 old=null 且 new!=null"));
                }
            }
            _ => {}
        }
        if kind == "slot" && e.get("slot").map(|v| v.is_null()).unwrap_or(true) {
            issues.push(issue("NF-RB-019", &format!("{p}.slot"), "kind=slot 的 entry 必须带 slot"));
        }
    }
    let blockers = report.get("blockers").and_then(Value::as_array).cloned().unwrap_or_default();
    let all_equal = !entries.is_empty() && entries.iter().all(|e| e.get("state").and_then(Value::as_str) == Some("equal"));
    let want_verdict = if !blockers.is_empty() { "blocked" } else if all_equal { "identical" } else { "different" };
    if report.get("verdict").and_then(Value::as_str) != Some(want_verdict) {
        issues.push(issue("NF-RB-019", "$.verdict", format!("verdict={} 与 entries/blockers 不一致（应为 {want_verdict}）", report.get("verdict").and_then(Value::as_str).unwrap_or(""))));
    }
    issues.extend(environment_report_issues(report));
    issues.extend(crate::runtime_variables::variables_report_issues(report));
    issues
}

/// V6-41：报告带 environment/classification 时检查其自洽（视图摘要/id、内嵌 diff 复算、comparison/effective/classification）。
fn environment_report_issues(report: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    let env_opt = report.get("environment");
    let class_opt = report.get("classification").and_then(Value::as_str);
    match (env_opt, class_opt) {
        (None, None) => return issues,
        (Some(_), None) => { issues.push(issue("NF-RB-019", "$.classification", "报告带 environment 但缺 classification")); return issues; }
        (None, Some(_)) => { issues.push(issue("NF-RB-019", "$.environment", "报告带 classification 但缺 environment")); return issues; }
        _ => {}
    }
    let env = &report["environment"];
    let verdict = report.get("verdict").and_then(Value::as_str).unwrap_or("");
    let comparison = env.get("comparison").and_then(Value::as_str).unwrap_or("");
    let class = class_opt.unwrap_or("");
    for key in ["baseline", "rebuild"] {
        let v = &env[key];
        if v.is_null() {
            if key == "rebuild" { issues.push(issue("NF-RB-019", "$.environment.rebuild", "缺 rebuild 环境视图")); }
            continue;
        }
        for i in crate::environment::digest_id_issues(v) {
            issues.push(issue("NF-RB-019", &format!("$.environment.{key}"), format!("环境视图摘要/id 复算不符：{}", i.get("message").and_then(Value::as_str).unwrap_or(""))));
        }
    }
    let has_base = !env["baseline"].is_null();
    let eff = env.get("effective_changed_fields").and_then(Value::as_array).cloned().unwrap_or_default();
    let diff = &env["diff"];
    if !has_base {
        if comparison != "unknown" || !eff.is_empty() || !diff.is_null() {
            issues.push(issue("NF-RB-019", "$.environment", "baseline=null 时 comparison 必须 unknown、diff=null、effective_changed_fields=[]"));
        }
    } else {
        if diff.is_null() {
            issues.push(issue("NF-RB-019", "$.environment.diff", "有 baseline 时必须有 diff"));
        } else {
            match diff.get("diff_digest").and_then(Value::as_str) {
                Some(dd) => {
                    let comp = crate::environment::diff_digest_of(diff).ok();
                    if comp.as_deref() != Some(dd) { issues.push(issue("NF-RB-019", "$.environment.diff.diff_digest", "embedded diff_digest 复算不符")); }
                    let want_id = format!("ed_{}", &dd[..16.min(dd.len())]);
                    if diff.get("id").and_then(Value::as_str) != Some(want_id.as_str()) { issues.push(issue("NF-RB-019", "$.environment.diff.id", "embedded diff id 与 diff_digest 派生不符")); }
                }
                None => issues.push(issue("NF-RB-019", "$.environment.diff.diff_digest", "embedded diff 缺 diff_digest")),
            }
            let bd = env["baseline"].get("environment_digest").and_then(Value::as_str).unwrap_or("");
            let b_id = env["baseline"].get("id").and_then(Value::as_str).unwrap_or("");
            let rd = env["rebuild"].get("environment_digest").and_then(Value::as_str).unwrap_or("");
            let r_id = env["rebuild"].get("id").and_then(Value::as_str).unwrap_or("");
            match crate::environment::diff_of_valid(&env["baseline"], &env["rebuild"], bd, b_id, rd, r_id) {
                Ok(re) => {
                    if re.get("diff_digest") != diff.get("diff_digest") {
                        issues.push(issue("NF-RB-019", "$.environment.diff", "embedded diff 与 baseline/rebuild 重新 diff 的 diff_digest 不一致"));
                    }
                    let eff2 = re.pointer("/summary/effective_changed_fields").and_then(Value::as_array).cloned().unwrap_or_default();
                    if eff2 != eff { issues.push(issue("NF-RB-019", "$.environment.effective_changed_fields", "effective_changed_fields 与 diff 重算不一致")); }
                }
                Err(e) => issues.push(issue("NF-RB-019", "$.environment.diff", format!("重算环境 diff 失败：{}", e.message))),
            }
        }
        let want_cmp = if eff.is_empty() { "same" } else { "different" };
        if comparison != want_cmp {
            issues.push(issue("NF-RB-019", "$.environment.comparison", format!("comparison={comparison} 与 effective_changed_fields 不一致（应 {want_cmp}）")));
        }
    }
    let rv_cmp = report.pointer("/runtime_variables/comparison").and_then(Value::as_str);
    let want_class = crate::runtime_variables::classification_with_variables(verdict, comparison, rv_cmp);
    if class != want_class {
        issues.push(issue("NF-RB-019", "$.classification", format!("classification={class} 与 verdict/environment 不一致（应 {want_class}）")));
    }
    issues
}

fn verify_report_value(report: &Value, root: Option<&Path>) -> Value {
    let mut issues = report_integrity_issues(report);
    let schema_ok = validate(REPORT_SCHEMA_NAME, report).is_empty();
    let computed = report_digest_of(report).ok();
    let stored = report.get("report_digest").and_then(Value::as_str).map(|s| s.to_string());
    let digest_match = computed.is_some() && computed == stored;
    let computed_id = computed.as_ref().map(|d| format!("rb_{}", &d[..16]));
    let id_match = report.get("id").and_then(Value::as_str).map(|s| s.to_string()) == computed_id;
    let entries = report.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
    let summary_ok = schema_ok && summary_counts_match(&report["summary"], &summarize(&entries));
    let blockers = report.get("blockers").and_then(Value::as_array).cloned().unwrap_or_default();
    let all_equal = !entries.is_empty() && entries.iter().all(|e| e.get("state").and_then(Value::as_str) == Some("equal"));
    let want_verdict = if !blockers.is_empty() { "blocked" } else if all_equal { "identical" } else { "different" };
    let verdict_ok = schema_ok && report.get("verdict").and_then(Value::as_str) == Some(want_verdict);

    let mut evidence_checked = false;
    if let (Some(root), true) = (root, schema_ok) {
        if let Some(run_rel) = report.pointer("/run_ref/run_dir").and_then(Value::as_str) {
            if crate::fsutil::validate_rel_path(run_rel).is_err() {
                issues.push(issue("NF-RB-025", "$.run_ref.run_dir", format!("run_dir 不安全：{run_rel:?}")));
            } else {
                let run_dir = root.join(run_rel);
                evidence_checked = true;
                let existing = read_tree(&run_dir).unwrap_or_default();
                for (i, e) in entries.iter().enumerate() {
                    let kind = e.get("kind").and_then(Value::as_str).unwrap_or("");
                    if kind != "file" && kind != "output" {
                        continue;
                    }
                    let rel = e.get("path").and_then(Value::as_str).unwrap_or("");
                    let old = &e["old"];
                    if old.is_null() {
                        continue;
                    }
                    match existing.get(rel) {
                        Some(f) => {
                            let od = old.get("digest").and_then(Value::as_str).unwrap_or("");
                            let ob = old.get("bytes").and_then(Value::as_u64);
                            if f.digest != od || Some(f.bytes) != ob {
                                issues.push(issue("NF-RB-025", &format!("$.entries[{i}].old"), format!("基线证据已变：{rel} 当前 digest={} {}B 与报告 old digest={od} {ob:?}B 不一致", f.digest, f.bytes)));
                            }
                        }
                        None => issues.push(issue("NF-RB-025", &format!("$.entries[{i}].old"), format!("基线证据缺失：{rel} 不在 {run_rel}"))),
                    }
                }
            }
        }
    }
    let valid = issues.is_empty();
    let stored_verdict = report.get("verdict").and_then(Value::as_str).map(|s| s.to_string());
    let mut v = json!({
        "schema": "nf-rebuild-verify/1",
        "ok": valid,
        "valid": valid,
        "report_id": report.get("id").and_then(Value::as_str),
        "report_verdict": stored_verdict,
        "report_digest": stored,
        "computed_digest": computed,
        "digest_match": digest_match,
        "computed_id": computed_id,
        "id_match": id_match,
        "schema_ok": schema_ok,
        "summary_ok": summary_ok,
        "verdict_ok": verdict_ok,
        "entries_checked": entries.len() as i64,
        "evidence_checked": evidence_checked,
        "issues": issues
    });
    if let Ok(bytes) = canonical_bytes(&v) {
        v["verify_digest"] = json!(sha256_hex(&bytes));
    } else {
        v["verify_digest"] = Value::Null;
    }
    v
}

// ---------------------------------------------------------------- report store ops

pub fn rebuild_report_show_op(req: &Value) -> OpOutcome {
    let root: Option<PathBuf> = match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => Some(PathBuf::from(s.replace('\\', "/"))),
        _ => None,
    };
    let report: Value = if let Some(r) = req.get("report").filter(|v| v.is_object()) {
        r.clone()
    } else if let Some(p) = req.get("report_path").or_else(|| req.get("path")).and_then(Value::as_str) {
        match read_json_file(Path::new(p)) {
            Some(v) => v,
            None => return Err(err_at("NF-RB-017", "$.report_path", format!("报告文件不存在或不是合法 JSON：{p}"))),
        }
    } else if let Some(id) = req.get("id").and_then(Value::as_str) {
        if !valid_report_id(id) {
            return Err(err_at("NF-RB-001", "$.id", format!("report id 非法：{id:?}（应为 rb_<16 位小写十六进制>）")));
        }
        let Some(root) = root else {
            return Err(err_at("NF-RB-001", "$.root", "按 id 读报告需要 root（或直接给 report_path）"));
        };
        let path = root.join(REPORT_DIR).join(format!("{id}.json"));
        match read_json_file(&path) {
            Some(v) => v,
            None if !path.exists() => return Err(err_at("NF-RB-020", "$.id", format!("报告不存在：{id}（{REPORT_DIR}/{id}.json；用 nf rebuild list 查看）"))),
            None => return Err(err_at("NF-RB-017", "$.id", format!("报告文件不是合法 JSON：{REPORT_DIR}/{id}.json"))),
        }
    } else {
        return Err(err_at("NF-RB-001", "$", "rebuild-report-show 需要 report / report_path / root+id 之一"));
    };
    let issues = report_integrity_issues(&report);
    if !issues.is_empty() {
        let f = &issues[0];
        let code = f.get("code").and_then(Value::as_str).unwrap_or("NF-RB-018");
        return Err(CoreError::new(code)
            .with_message(format!("报告校验失败，拒绝展示为有效：{}: {}", f.get("path").and_then(Value::as_str).unwrap_or("$"), f.get("message").and_then(Value::as_str).unwrap_or("")))
            .with_fix(fix_of(code))
            .at(f.get("path").and_then(Value::as_str).unwrap_or("$")));
    }
    Ok((0, report))
}

pub fn rebuild_report_verify_op(req: &Value) -> OpOutcome {
    let root: Option<PathBuf> = match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => Some(PathBuf::from(s.replace('\\', "/"))),
        _ => None,
    };
    let report: Value = if let Some(r) = req.get("report").filter(|v| v.is_object()) {
        r.clone()
    } else if let Some(p) = req.get("report_path").or_else(|| req.get("path")).and_then(Value::as_str) {
        match read_json_file(Path::new(p)) {
            Some(v) => v,
            None => return Err(err_at("NF-RB-017", "$.report_path", format!("报告文件不存在或不是合法 JSON：{p}"))),
        }
    } else if let Some(id) = req.get("id").and_then(Value::as_str) {
        if !valid_report_id(id) {
            return Err(err_at("NF-RB-001", "$.id", format!("report id 非法：{id:?}（应为 rb_<16 位小写十六进制>）")));
        }
        let Some(root) = &root else {
            return Err(err_at("NF-RB-001", "$.root", "按 id 复核报告需要 root（或直接给 report_path）"));
        };
        let path = root.join(REPORT_DIR).join(format!("{id}.json"));
        match read_json_file(&path) {
            Some(v) => v,
            None if !path.exists() => return Err(err_at("NF-RB-020", "$.id", format!("报告不存在：{id}（{REPORT_DIR}/{id}.json）"))),
            None => return Err(err_at("NF-RB-017", "$.id", format!("报告文件不是合法 JSON：{REPORT_DIR}/{id}.json"))),
        }
    } else {
        return Err(err_at("NF-RB-001", "$", "rebuild-report-verify 需要 report / report_path / root+id 之一"));
    };
    let doc = verify_report_value(&report, root.as_deref());
    if let Some(i) = validate(VERIFY_SCHEMA_NAME, &doc).into_iter().next() {
        return Err(err("NF-RB-016", format!("nf-rebuild-verify/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, doc))
}

pub fn rebuild_report_list_op(req: &Value) -> OpOutcome {
    let root = match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => PathBuf::from(s.replace('\\', "/")),
        _ => return Err(err_at("NF-RB-001", "$.root", "缺 root（数据根路径，非空 string）")),
    };
    let dir = root.join(REPORT_DIR);
    let mut files: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        for ent in rd.flatten() {
            let p = ent.path();
            if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") {
                files.push(p);
            }
        }
    }
    files.sort();
    let mut reports: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for p in files {
        let id = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
        if !valid_report_id(&id) {
            invalid.push(json!({"id": id, "code": "NF-RB-020", "message": "报告文件名不是 rb_<16 位小写十六进制>.json"}));
            continue;
        }
        let Some(r) = read_json_file(&p) else {
            invalid.push(json!({"id": id, "code": "NF-RB-017", "message": "报告文件不是合法 JSON"}));
            continue;
        };
        let is = report_integrity_issues(&r);
        reports.push(json!({
            "id": id,
            "order_id": r.get("order_id").and_then(Value::as_str),
            "run_id": r.pointer("/run_ref/run_id").and_then(Value::as_str),
            "verdict": r.get("verdict").and_then(Value::as_str),
            "report_digest": r.get("report_digest").and_then(Value::as_str),
            "created_at": r.get("created_at").and_then(Value::as_str),
            "valid": is.is_empty(),
            "issues_count": is.len(),
            "path": format!("{REPORT_DIR}/{id}.json")
        }));
    }
    let doc = json!({
        "schema": "nf-rebuild-report-list/1",
        "root": root.display().to_string(),
        "reports": reports,
        "count": reports.len(),
        "invalid": invalid
    });
    if let Some(i) = validate(LIST_SCHEMA_NAME, &doc).into_iter().next() {
        return Err(err("NF-RB-016", format!("nf-rebuild-report-list/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, doc))
}

pub fn rebuild_report_save_op(req: &Value) -> OpOutcome {
    let root = match req.get("root") {
        Some(Value::String(s)) if !s.trim().is_empty() => PathBuf::from(s.replace('\\', "/")),
        _ => return Err(err_at("NF-RB-001", "$.root", "缺 root（数据根路径，非空 string）")),
    };
    let report = match req.get("report").filter(|v| v.is_object()) {
        Some(v) => v.clone(),
        None => return Err(err_at("NF-RB-001", "$.report", "缺 report（nf-rebuild-report/1 对象）")),
    };
    if !matches!(req.get("confirm"), Some(Value::Bool(true))) {
        return Err(err_at("NF-RB-021", "$.confirm", "保存重建报告被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）"));
    }
    let reason = match req.get("reason").and_then(Value::as_str) {
        Some(s) if !s.trim().is_empty() => s.trim().to_string(),
        _ => return Err(err_at("NF-RB-022", "$.reason", "保存重建报告被拒绝：--reason 为空")),
    };
    let issues = report_integrity_issues(&report);
    if !issues.is_empty() {
        let f = &issues[0];
        let code = f.get("code").and_then(Value::as_str).unwrap_or("NF-RB-019");
        return Err(CoreError::new(code)
            .with_message(format!("报告非法，拒绝落盘：{}: {}（共 {} 条；用 nf rebuild verify-report 查看全部）", f.get("path").and_then(Value::as_str).unwrap_or("$"), f.get("message").and_then(Value::as_str).unwrap_or(""), issues.len()))
            .with_fix(fix_of(code))
            .at(f.get("path").and_then(Value::as_str).unwrap_or("$")));
    }
    let id = report.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let digest = report.get("report_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let at = req.get("at").and_then(Value::as_str).filter(|s| !s.is_empty()).map(|s| s.to_string()).unwrap_or_else(now_iso);
    let by = req.get("by").and_then(Value::as_str).map(|s| s.trim()).filter(|s| !s.is_empty()).unwrap_or("local").to_string();
    let dir = root.join(REPORT_DIR);
    let path = dir.join(format!("{id}.json"));
    let rel_path = format!("{REPORT_DIR}/{id}.json");
    if path.exists() {
        match read_json_file(&path) {
            Some(existing) => {
                let ex_issues = report_integrity_issues(&existing);
                if ex_issues.is_empty() && existing.get("report_digest").and_then(Value::as_str) == Some(digest.as_str()) {
                    return Ok((0, json!({
                        "schema": "nf-rebuild-save/1", "saved": true, "already": true, "report_id": id, "report_digest": digest,
                        "path": rel_path, "report": existing, "at": at, "by": by, "reason": reason, "confirm": true
                    })));
                }
                return Err(err_at("NF-RB-023", "$.report.id", format!("报告 {id} 已存在且内容不同或已损坏（旧 report_digest={}，新 {digest}）：旧报告不可变，不覆盖", existing.get("report_digest").and_then(Value::as_str).unwrap_or(""))));
            }
            None => return Err(err_at("NF-RB-017", &rel_path, "已存在的报告文件不是合法 JSON；拒绝覆盖旧报告")),
        }
    }
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err("NF-RB-024", format!("创建 {REPORT_DIR} 目录失败：{e}")));
    }
    let bytes = match canonical_bytes(&report) {
        Ok(b) => b,
        Err(e) => return Err(err("NF-RB-024", format!("报告无法 canonical 序列化：{}", e.message))),
    };
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, &bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-RB-024", format!("写临时报告文件失败：{e}")));
    }
    if let Err(e) = fs::rename(&tmp, &path) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-RB-024", format!("落盘报告失败：{e}")));
    }
    let doc = json!({
        "schema": "nf-rebuild-save/1", "saved": true, "already": false, "report_id": id, "report_digest": digest,
        "path": rel_path, "report": report, "at": at, "by": by, "reason": reason, "confirm": true
    });
    if let Some(i) = validate(SAVE_SCHEMA_NAME, &doc).into_iter().next() {
        return Err(err("NF-RB-016", format!("nf-rebuild-save/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, doc))
}
