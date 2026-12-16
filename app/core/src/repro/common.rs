//! V6-10 一键复现包（Repro Bundle）公共工具：确定性时间/路径、清单摘要、参数与 provenance 快照。
//!
//! 契约：`app/docs/CONTRACT.md` §5.22；schema：`app/schema/nf-repro-*.schema.json`。
//! BagIt 目录是 canonical 形态；所有写入内容都是输入与 `source_date_epoch` 的确定性函数。

use crate::canonical::{canonical_bytes, digest_value, sha256_hex};
use crate::error::CoreError;
use crate::fsutil;
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime};

pub const BUNDLE_SCHEMA: &str = "nf-repro-bundle/1";
pub const BUNDLE_SCHEMA_NAME: &str = "nf-repro-bundle";
pub const VERIFY_SCHEMA_NAME: &str = "nf-repro-verify";
pub const REBUILD_SCHEMA_NAME: &str = "nf-repro-rebuild";
pub const IMPORT_SCHEMA_NAME: &str = "nf-repro-import";
pub const REBUILD_COMMAND: &str = "nf bundle rebuild <this-dir> --out <fresh-root>";

pub fn err(code: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg)
}

pub fn err_at(code: &str, msg: impl Into<String>, path: &str) -> CoreError {
    CoreError::new(code).with_message(msg).at(path.to_string())
}

/// 读取有大小上限的 JSON 文件（UTF-8/无 BOM/禁浮点由 canonical 解析层把关）。
pub fn read_json_file(path: &Path) -> Result<Value, CoreError> {
    let bytes = fsutil::read_bytes(path, crate::limits::limits().json_max_bytes)?;
    crate::canonical::parse_json_bytes(&bytes).map_err(|e| {
        CoreError::new("NF-E-002")
            .with_message(format!("JSON 文件不合法（{}）：{}", path.display(), e.message))
            .with_exit(3)
    })
}

pub fn read_text_file(path: &Path, max: u64) -> Result<String, CoreError> {
    let bytes = fsutil::read_bytes(path, max)?;
    String::from_utf8(bytes).map_err(|_| err("NF-E-004", format!("文件不是合法 UTF-8：{}", path.display())))
}

pub fn write_text_lf(path: &Path, text: &str) -> Result<(), CoreError> {
    fsutil::write_bytes(path, text.as_bytes())
}

/// ISO-8601（`YYYY-MM-DDTHH:MM:SS[.frac][Z|±HH:MM]`）→ Unix epoch 秒。
/// 仅用于读取记录里的 logical 时间（order.updated_at 等）；绝不读本机 mtime/系统时钟。
pub fn iso8601_to_epoch(text: &str) -> Option<i64> {
    let s = text.trim();
    let b = s.as_bytes();
    if b.len() < 19 || b[4] != b'-' || b[7] != b'-' || (b[10] != b'T' && b[10] != b't' && b[10] != b' ') {
        return None;
    }
    let num = |a: usize, z: usize| -> Option<i64> {
        let part = s.get(a..z)?;
        if !part.bytes().all(|c| c.is_ascii_digit()) {
            return None;
        }
        part.parse::<i64>().ok()
    };
    let year = num(0, 4)?;
    let month = num(5, 7)?;
    let day = num(8, 10)?;
    let hour = num(11, 13)?;
    if b[13] != b':' || b[16] != b':' {
        return None;
    }
    let minute = num(14, 16)?;
    let second = num(17, 19)?;
    if !(1..=12).contains(&month) || !(1..=31).contains(&day) || hour > 23 || minute > 59 || second > 60 {
        return None;
    }
    let mut i = 19usize;
    if i < b.len() && b[i] == b'.' {
        i += 1;
        while i < b.len() && b[i].is_ascii_digit() {
            i += 1;
        }
    }
    let mut offset_sec: i64 = 0;
    if i < b.len() {
        match b[i] {
            b'Z' | b'z' => {
                i += 1;
            }
            b'+' | b'-' => {
                let sign: i64 = if b[i] == b'+' { 1 } else { -1 };
                i += 1;
                let off = s.get(i..)?;
                let (oh, om) = if off.len() >= 5 && off.as_bytes()[2] == b':' {
                    (off[0..2].parse::<i64>().ok()?, off[3..5].parse::<i64>().ok()?)
                } else if off.len() >= 4 {
                    (off[0..2].parse::<i64>().ok()?, off[2..4].parse::<i64>().ok()?)
                } else {
                    return None;
                };
                if oh > 23 || om > 59 {
                    return None;
                }
                offset_sec = sign * (oh * 3600 + om * 60);
                i = b.len();
            }
            _ => return None,
        }
    }
    if i != b.len() {
        return None;
    }
    let days = days_from_civil(year, month, day);
    Some(days * 86400 + hour * 3600 + minute * 60 + second - offset_sec)
}

fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = if m > 2 { m - 3 } else { m + 9 };
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}

/// Unix epoch 秒 → UTC ISO-8601（RO-Crate 的 datePublished/startTime/endTime）。
pub fn epoch_to_iso(epoch: i64) -> String {
    let days = epoch.div_euclid(86400);
    let secs = epoch.rem_euclid(86400);
    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let mut y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = mp + if mp < 10 { 3 } else { -9 };
    if m <= 2 {
        y += 1;
    }
    format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z",
        y,
        m,
        d,
        secs / 3600,
        (secs % 3600) / 60,
        secs % 60
    )
}

/// 本机绝对路径/盘符/file URI 形状（用于拒绝把宿主路径写进包）。
pub fn looks_abs_local(s: &str) -> bool {
    if s.starts_with('/') || s.starts_with('\\') || s.starts_with("file://") {
        return true;
    }
    let b = s.as_bytes();
    b.len() >= 3 && b[0].is_ascii_alphabetic() && b[1] == b':' && (b[2] == b'\\' || b[2] == b'/')
}

/// 在 JSON 里按字段名扫描本机绝对路径（只扫 uri/path 这类寻址字段，不误伤正文）。
pub fn find_abs_field(v: &Value, path: &str, keys: &[&str], out: &mut Vec<String>) {
    match v {
        Value::Object(m) => {
            for (k, val) in m {
                let p = crate::canonical::obj_path(path, k);
                if keys.contains(&k.as_str()) {
                    if let Some(s) = val.as_str() {
                        if looks_abs_local(s) {
                            out.push(format!("{p}={s}"));
                        }
                    }
                }
                find_abs_field(val, &p, keys, out);
            }
        }
        Value::Array(a) => {
            for (i, val) in a.iter().enumerate() {
                find_abs_field(val, &format!("{path}[{i}]"), keys, out);
            }
        }
        _ => {}
    }
}

pub fn compare_rule_for(rel: &str) -> &'static str {
    if rel.to_ascii_lowercase().ends_with(".json") {
        "canonical_json"
    } else {
        "exact_bytes"
    }
}

pub fn media_type_for(rel: &str) -> &'static str {
    let lower = rel.to_ascii_lowercase();
    if lower.ends_with(".json") || lower.ends_with(".journal") && false {
        "application/json"
    } else if lower.ends_with(".md") {
        "text/markdown"
    } else if lower.ends_with(".html") || lower.ends_with(".htm") {
        "text/html"
    } else if lower.ends_with(".svg") {
        "text/svg+xml"
    } else if lower.ends_with(".png") {
        "image/png"
    } else if lower.ends_with(".jpg") || lower.ends_with(".jpeg") {
        "image/jpeg"
    } else if lower.ends_with(".zip") {
        "application/zip"
    } else if lower.ends_with(".xml") {
        "application/xml"
    } else if lower.ends_with(".txt") || lower.ends_with(".log") || lower.ends_with(".csv") || lower.ends_with(".journal") {
        "text/plain"
    } else {
        "application/octet-stream"
    }
}

/// 安全路径段：保留 ASCII 字母数字与 `-_.`，其余替换 `_`；绝不产生 `.`/`..`/保留设备名。
pub fn safe_segment(raw: &str, fallback: &str) -> String {
    let mut s: String = raw
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() || c == '-' || c == '_' || c == '.' { c } else { '_' })
        .collect();
    while s.starts_with('.') {
        s.remove(0);
    }
    if s.is_empty() {
        s = fallback.to_string();
    }
    let up = s.split('.').next().unwrap_or("").to_ascii_uppercase();
    let reserved = matches!(up.as_str(), "CON" | "PRN" | "AUX" | "NUL" | "COM1" | "COM2" | "COM3" | "COM4" | "COM5" | "COM6" | "COM7" | "COM8" | "COM9" | "LPT1" | "LPT2" | "LPT3" | "LPT4" | "LPT5" | "LPT6" | "LPT7" | "LPT8" | "LPT9");
    if reserved {
        s.insert_str(0, "_");
    }
    if s.len() > 64 {
        s.truncate(64);
    }
    s
}

/// 校验并返回 payload 的 POSIX 相对路径（data/ 之下），拒绝 ../绝对/反斜杠等。
pub fn safe_payload_path(rel: &str) -> Result<(), CoreError> {
    fsutil::validate_rel_path(rel).map_err(|e| err("NF-REPRO-005", format!("payload 路径不安全（{rel}）：{}", e.message)))
}

/// nf-repro.json 去掉时间/自引用后算 repro_digest：时间不进入 repro_digest。
pub fn repro_body(manifest: &Value) -> Value {
    let mut body = manifest.as_object().cloned().unwrap_or_default();
    for k in ["repro_digest", "bundle_id", "source_date_epoch"] {
        body.remove(k);
    }
    Value::Object(body)
}

pub fn compute_repro_digest(manifest: &Value) -> Result<String, CoreError> {
    digest_value(&repro_body(manifest))
}

/// bundle_id 的种子：source_date_epoch + order_ref + recipe_ref + parameters_digest + plan_digest + output list。
pub fn bundle_seed(manifest: &Value) -> Value {
    json!({
        "source_date_epoch": manifest.get("source_date_epoch").cloned().unwrap_or(Value::Null),
        "order_ref": manifest.get("order_ref").cloned().unwrap_or(Value::Null),
        "recipe_ref": manifest.get("recipe_ref").cloned().unwrap_or(Value::Null),
        "parameters_digest": manifest.get("parameters_digest").cloned().unwrap_or(Value::Null),
        "plan_digest": manifest.get("plan_digest").cloned().unwrap_or(Value::Null),
        "outputs": manifest.get("outputs").cloned().unwrap_or_else(|| json!([])),
    })
}

pub fn compute_bundle_id(manifest: &Value) -> Result<String, CoreError> {
    let d = digest_value(&bundle_seed(manifest))?;
    Ok(format!("rb_{}", &d[..16]))
}

/// 从最终 order 快照反推「assemble 当时看到的 pre-run order」：
/// cmd_run 先用未登记 run 的 order 调 assemble 生成 provenance，再 order-record-run。
/// 只支持最新 run（v1）：末条 runs 必须是它，末条 history 必须是其 run_recorded 事件。
/// 返回 (pre_order, at, actor)。
pub fn derive_pre_run_order(order: &Value, run_dir_rel: &str) -> Option<(Value, String, String)> {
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
    let at = ev.get("at").and_then(Value::as_str)?.to_string();
    let actor = ev.get("actor").and_then(Value::as_str).unwrap_or("user").to_string();
    hist.pop();
    let prev_at = hist.last()?.get("at").and_then(Value::as_str)?.to_string();
    pre["updated_at"] = Value::String(prev_at);
    Some((pre, at, actor))
}

pub struct ParamsInfo {
    pub effective: Value,
    pub digest: String,
    pub schema_digest: Option<String>,
}

/// V6-09 生效参数：有 parameter_schema → 走 param-validate（default 生效）；无 → 显式 parameters。
pub fn compute_params(recipe: &Value, order: &Value) -> Result<ParamsInfo, CoreError> {
    let schema = recipe.get("parameter_schema").filter(|v| v.is_object());
    let params = order.get("parameters").cloned().unwrap_or_else(|| json!({}));
    let recorded = order.get("parameter_schema_digest").and_then(Value::as_str);
    match schema {
        Some(sch) => {
            let (exit, chk) = crate::param::param_validate(&json!({"schema": sch, "values": params}))?;
            if exit != 0 || chk.get("ok").and_then(Value::as_bool) != Some(true) {
                let issues = chk.get("issues").cloned().unwrap_or_else(|| json!([]));
                let first = issues
                    .as_array()
                    .and_then(|a| a.first())
                    .cloned()
                    .unwrap_or_else(|| json!({}));
                return Err(CoreError::new("NF-REPRO-009")
                    .with_message(format!(
                        "order.parameters 不满足 recipe.parameter_schema：{} 条 issue（首条 {} {}）",
                        issues.as_array().map(|a| a.len()).unwrap_or(0),
                        first.get("code").and_then(Value::as_str).unwrap_or(""),
                        first.get("message").and_then(Value::as_str).unwrap_or("")
                    ))
                    .at(first.get("path").and_then(Value::as_str).unwrap_or("$.parameters").to_string())
                    .with_fix("按 recipe.parameter_schema 修正 order.parameters 后重新 release/导出；旧值不静默重写"));
            }
            let schema_digest = chk.get("schema_digest").and_then(Value::as_str).unwrap_or("").to_string();
            if let Some(rec) = recorded {
                if !rec.is_empty() && rec != schema_digest {
                    return Err(CoreError::new("NF-REPRO-009")
                        .with_message("参数 schema 已变（stale）：order.parameter_schema_digest 与当前 recipe.parameter_schema 不符")
                        .at("$.parameter_schema_digest".to_string())
                        .with_fix("重新确认参数并按新 schema 校验（order params set）后 release；旧值不静默重写"));
                }
            }
            Ok(ParamsInfo {
                effective: chk.get("effective").cloned().unwrap_or_else(|| json!({})),
                digest: chk.get("parameters_digest").and_then(Value::as_str).unwrap_or("").to_string(),
                schema_digest: Some(schema_digest),
            })
        }
        None => {
            if let Some(rec) = recorded {
                if !rec.is_empty() {
                    return Err(CoreError::new("NF-REPRO-009")
                        .with_message("order 记录了 parameter_schema_digest，但 recipe 快照没有 parameter_schema（无法确认参数契约）")
                        .at("$.parameter_schema_digest".to_string())
                        .with_fix("提供与 order 一致的带 parameter_schema 的 recipe 快照后重新导出"));
                }
            }
            let digest = digest_value(&params)?;
            Ok(ParamsInfo { effective: params, digest, schema_digest: None })
        }
    }
}

/// 读取当前核心的能力注册表快照（nf-capability-registry/1）。
pub fn current_registry() -> Result<Value, CoreError> {
    let (exit, reg) = crate::capability::capability_registry_op(&json!({}))?;
    if exit != 0 {
        return Err(err("NF-REPRO-011", "读取能力注册表失败"));
    }
    Ok(reg)
}

/// 确认目录为空或不存在，并创建它；非空/文件 → NF-REPRO-008。
pub fn ensure_clean_out_dir(out: &Path) -> Result<(), CoreError> {
    if out.exists() {
        let md = fs::symlink_metadata(out).map_err(|e| fsutil::io_error("读取导出目录失败", out, e))?;
        if fsutil::is_link_like(&md) {
            return Err(err("NF-REPRO-005", format!("导出目录不能是符号链接/联接：{}", out.display())));
        }
        if !md.is_dir() {
            return Err(err("NF-REPRO-008", format!("--out 已存在且不是目录：{}", out.display())));
        }
        let mut it = fs::read_dir(out).map_err(|e| fsutil::io_error("列导出目录失败", out, e))?;
        if it.next().is_some() {
            return Err(err("NF-REPRO-008", format!("--out 目录非空（拒绝覆盖已有内容）：{}", out.display())));
        }
    }
    // 不存在时先不建目录：真正写出 payload 时才创建，失败（如不可打包）不留空目录。
    Ok(())
}

/// 把文件 mtime/atime 归一到 source_date_epoch（写入内容已是确定性的；mtime 只是额外卫生）。
pub fn normalize_mtimes(root: &Path, epoch: i64) {
    let t = SystemTime::UNIX_EPOCH + Duration::from_secs(epoch.max(0) as u64);
    let times = fs::FileTimes::new().set_accessed(t).set_modified(t);
    if let Ok(entries) = fsutil::walk_files(root) {
        let mut dirs = std::collections::BTreeSet::<PathBuf>::new();
        for e in &entries {
            if let Ok(f) = fs::OpenOptions::new().write(true).open(&e.abs) {
                let _ = f.set_times(times);
            }
            let mut p = e.abs.parent().map(|p| p.to_path_buf());
            while let Some(d) = p {
                if !dirs.insert(d.clone()) {
                    break;
                }
                if d == root {
                    break;
                }
                p = d.parent().map(|x| x.to_path_buf());
            }
        }
        for d in dirs.iter().rev() {
            if let Ok(f) = fs::File::open(d) {
                let _ = f.set_times(times);
            }
        }
        if let Ok(f) = fs::File::open(root) {
            let _ = f.set_times(times);
        }
    }
}

/// 读 payload 文件（root/data/<rel>）。
pub fn payload_path(root: &Path, rel: &str) -> PathBuf {
    let mut p = root.join("data");
    for seg in rel.split('/') {
        p.push(seg);
    }
    p
}

/// 写文件：目标已存在且字节相同 → no-op；不同 → NF-REPRO-008（绝不覆盖冲突内容）。
/// 返回 true 表示实际写入，false 表示已存在且一致。
pub fn install_file(target: &Path, bytes: &[u8], shown: &str) -> Result<bool, CoreError> {
    if target.exists() {
        let md = fs::symlink_metadata(target).map_err(|e| fsutil::io_error("读取目标文件失败", target, e))?;
        if fsutil::is_link_like(&md) || !md.is_file() {
            return Err(err("NF-REPRO-005", format!("导入/重建目标不是普通文件：{shown}")));
        }
        if md.len() == bytes.len() as u64 {
            if let Ok(existing) = fs::read(target) {
                if existing == bytes {
                    return Ok(false);
                }
            }
        }
        return Err(CoreError::new("NF-REPRO-008")
            .with_message(format!("目标已存在且内容不同（拒绝覆盖）：{shown}"))
            .at(shown.to_string())
            .with_fix("换一个空的全新 root；或先确认已有内容与复现包一致再导入"));
    }
    fsutil::write_bytes(target, bytes)?;
    Ok(true)
}

/// 已安装文件的 sha 校验：同名同字节。
pub fn file_sha256(path: &Path) -> Result<Option<String>, CoreError> {
    if !path.is_file() {
        return Ok(None);
    }
    let bytes = fs::read(path).map_err(|e| fsutil::io_error("读取文件失败", path, e))?;
    Ok(Some(sha256_hex(&bytes)))
}

/// 把一个 map 中所有条目写入 root 下并收集相对路径（用于导出的内存 payload）。
pub fn write_payload(root: &Path, files: &BTreeMap<String, Vec<u8>>) -> Result<(), CoreError> {
    for (rel, bytes) in files {
        safe_payload_path(rel)?;
        fsutil::write_bytes(&payload_path(root, rel), bytes)?;
    }
    Ok(())
}

/// 标签文件（bag root 下）的确定性排序输出：rel 升序，`<sha256>  <rel>`。
pub fn manifest_text(entries: &BTreeMap<String, String>) -> String {
    let mut out = String::new();
    for (rel, sha) in entries {
        out.push_str(sha);
        out.push_str("  ");
        out.push_str(rel);
        out.push('\n');
    }
    out
}

/// 解析 `<sha256>  <path>` 清单（严格两空格、64 hex 小写、路径安全）。返回 (entries, lines, errors)。
pub fn parse_checksum_manifest(text: &str, require_data_prefix: bool) -> (BTreeMap<String, String>, Vec<String>, Vec<String>) {
    let mut map = BTreeMap::new();
    let mut errors = Vec::new();
    let mut bad_lines = Vec::new();
    for (ln, raw) in text.lines().enumerate() {
        let line = raw.trim_end_matches('\r');
        if line.is_empty() {
            continue;
        }
        let bytes = line.as_bytes();
        let ok_shape = bytes.len() > 66
            && bytes[64] == b' '
            && bytes[65] == b' '
            && bytes[..64].iter().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(c));
        if !ok_shape {
            errors.push(format!("清单第 {} 行格式不合法（应为 `<64hex>  <path>`）", ln + 1));
            bad_lines.push(line.to_string());
            continue;
        }
        let sha = line[..64].to_string();
        let rel = &line[66..];
        if require_data_prefix && !rel.starts_with("data/") {
            errors.push(format!("清单第 {} 行路径必须以 data/ 开头：{rel}", ln + 1));
            continue;
        }
        if !require_data_prefix && (rel.starts_with("data/") || rel == "tagmanifest-sha256.txt") {
            errors.push(format!("tagmanifest 不得覆盖 data/ 或自身：{rel}"));
            continue;
        }
        if fsutil::validate_rel_path(rel).is_err() {
            errors.push(format!("清单第 {} 行路径不安全：{rel}", ln + 1));
            continue;
        }
        if map.insert(rel.to_string(), sha).is_some() {
            errors.push(format!("清单重复登记路径：{rel}"));
        }
    }
    (map, bad_lines, errors)
}

/// 解析 bag-info.txt（`Key: value` 行；允许折行续行不值当，v1 只写单行）。
pub fn parse_bag_info(text: &str) -> BTreeMap<String, String> {
    let mut out = BTreeMap::new();
    for raw in text.lines() {
        let line = raw.trim_end_matches('\r');
        if let Some((k, v)) = line.split_once(':') {
            let key = k.trim();
            if !key.is_empty() {
                out.insert(key.to_string(), v.trim().to_string());
            }
        }
    }
    out
}

/// 规范化比较路径（存在则 canonicalize；不存在则拼到最近存在的祖先上；去掉 Windows verbatim 前缀）。
fn norm_for_compare(p: &Path) -> PathBuf {
    fn strip_v(p: PathBuf) -> PathBuf {
        #[cfg(windows)]
        {
            if let Some(s) = p.to_str() {
                if let Some(rest) = s.strip_prefix(r"\\?\") {
                    return PathBuf::from(rest);
                }
            }
        }
        p
    }
    if let Ok(c) = fs::canonicalize(p) {
        return strip_v(c);
    }
    let abs = if p.is_absolute() { p.to_path_buf() } else { std::env::current_dir().unwrap_or_default().join(p) };
    let mut cur = abs.clone();
    let mut tail: Vec<std::ffi::OsString> = Vec::new();
    while !cur.exists() {
        let Some(name) = cur.file_name().map(|x| x.to_os_string()) else { break };
        tail.push(name);
        if !cur.pop() { break; }
    }
    let mut base = fs::canonicalize(&cur).unwrap_or(cur);
    for t in tail.iter().rev() {
        base.push(t);
    }
    strip_v(base)
}

/// 输出/导入目录是否与 bundle 目录互不包含（bundle 只读；root 必须是包之外的新鲜目录）。
pub fn paths_disjoint(bundle: &Path, other: &Path) -> bool {
    let a = norm_for_compare(bundle);
    let b = norm_for_compare(other);
    let sa = a.to_string_lossy().replace('\\', "/").trim_end_matches('/').to_lowercase();
    let sb = b.to_string_lossy().replace('\\', "/").trim_end_matches('/').to_lowercase();
    let inside = |child: &str, parent: &str| child == parent || child.starts_with(&format!("{parent}/"));
    !inside(&sb, &sa) && !inside(&sa, &sb)
}
/// 目标 root 下相对路径的宿主路径展示。
pub fn join_display(root: &str, rel: &str) -> String {
    let r = root.trim_end_matches(['/', '\\']);
    format!("{r}/{rel}")
}

/// 只为拼 report 的 convenience：把静态 JSON 值转成可读短摘要。
pub fn short(v: &Value) -> String {
    let s = v.to_string();
    if s.chars().count() > 160 {
        s.chars().take(160).collect::<String>() + "…"
    } else {
        s
    }
}

/// 无时间/随机的 manifest 构造辅助：Map 的有序插入不依赖 HashMap。
pub fn obj(pairs: Vec<(&str, Value)>) -> Value {
    let mut m = Map::new();
    for (k, v) in pairs {
        m.insert(k.to_string(), v);
    }
    Value::Object(m)
}

/// 读取当前核心版本（capability snapshot 的 tool_versions）。
pub fn core_version() -> &'static str {
    crate::CORE_VERSION
}

/// sha256(canonical(v))，错误映射到 NF-E-006（浮点）。
pub fn sha_canonical(v: &Value) -> Result<String, CoreError> {
    digest_value(v)
}

/// canonical 字节。
pub fn canon(v: &Value) -> Result<Vec<u8>, CoreError> {
    canonical_bytes(v)
}

pub fn sha_bytes(b: &[u8]) -> String {
    sha256_hex(b)
}
