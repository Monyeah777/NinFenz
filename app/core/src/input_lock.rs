//! V6-38 输入指纹锁（nf-input-fingerprint-lock/1 / diff / verify）。
//!
//! 纪律：
//! - 只按实际内容算 digest：file=实际字节 sha256；text=实际文本 UTF-8 sha256（内联 texts 或 root 下文件）；
//!   dataset=复用 V6-22 dataset_integrity_problem + dataset_digest（schema/rows/contract 一致）；url=未抓取直接失败。
//! - order input.digest 缺失/null / 非法 / 与实算不符 / 文件缺失 → NF-FPR-* 直接失败；绝不自动填 digest。
//! - lock_digest = sha256(canonical(lock 去掉 lock_digest/created_at/id))；id = fp_<lock_digest[:16]>。
//! - 旧 V6-01/V6-16/V6-22/V6-24 语义不变：本模块只新增 op / 可选字段；legacy order 是否强制由控制面决定。

use crate::canonical::{canonical_bytes, digest_value, parse_json_bytes, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::ops::{opt_bool, opt_str, req_str, req_value, usage};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};

pub const LOCK_SCHEMA: &str = "nf-input-fingerprint-lock";
pub const DIFF_SCHEMA: &str = "nf-input-fingerprint-diff";
pub const VERIFY_SCHEMA: &str = "nf-input-fingerprint-verify";
pub const LOCK_VALUE: &str = "nf-input-fingerprint-lock/1";
pub const DIFF_VALUE: &str = "nf-input-fingerprint-diff/1";
pub const VERIFY_VALUE: &str = "nf-input-fingerprint-verify/1";

fn err(code: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg)
}

fn is_hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

#[allow(clippy::too_many_arguments)]
fn issue_json(
    code: &str,
    path: &str,
    message: impl Into<String>,
    fix: &str,
    expected: Option<Value>,
    actual: Option<Value>,
) -> Value {
    let mut m = Map::new();
    m.insert("code".into(), json!(code));
    m.insert("severity".into(), json!("error"));
    m.insert("path".into(), json!(path));
    m.insert("message".into(), json!(message.into()));
    m.insert("fix".into(), json!(fix));
    if let Some(e) = expected {
        m.insert("expected".into(), e);
    }
    if let Some(a) = actual {
        m.insert("actual".into(), a);
    }
    Value::Object(m)
}

fn valid_order_id(s: &str) -> bool {
    let b = s.as_bytes();
    if !s.starts_with("po_") || !(5..=66).contains(&b.len()) {
        return false;
    }
    (b[3].is_ascii_lowercase() || b[3].is_ascii_digit())
        && b[3..].iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'-')
}

fn valid_dataset_id(s: &str) -> bool {
    s.len() == 19 && s.starts_with("ds_") && s[3..].bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
}

// ---------------------------------------------------------------- summary / normalize / seal

fn summary_of(entries: &[Value]) -> Value {
    let mut by_kind = Map::new();
    for k in ["file", "text", "dataset", "url"] {
        by_kind.insert(k.into(), json!(0u64));
    }
    let mut bytes_total: u64 = 0;
    let mut with_digest: u64 = 0;
    for e in entries {
        let kind = e.get("kind").and_then(Value::as_str).unwrap_or("");
        if let Some(Value::Number(n)) = by_kind.get(kind) {
            let c = n.as_u64().unwrap_or(0) + 1;
            by_kind.insert(kind.to_string(), json!(c));
        }
        bytes_total = bytes_total.saturating_add(e.get("bytes").and_then(Value::as_u64).unwrap_or(0));
        if let Some(d) = e.get("digest").and_then(Value::as_str) {
            if is_hex64(d) {
                with_digest += 1;
            }
        }
    }
    json!({
        "inputs": entries.len(),
        "with_digest": with_digest,
        "bytes_total": bytes_total,
        "by_kind": Value::Object(by_kind),
    })
}

/// 规范化视图：entries 按 slot 升序；重复 slot → NF-FPR-009；summary 重算。不改其它字段。
pub fn normalize_lock(lock: &Value) -> Result<Value, CoreError> {
    let Some(obj) = lock.as_object() else {
        return Err(err("NF-FPR-016", "输入指纹锁顶层必须是 JSON object"));
    };
    let mut entries = obj
        .get("entries")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    for e in &entries {
        let slot = e.get("slot").and_then(Value::as_str).unwrap_or("").to_string();
        if slot.is_empty() {
            return Err(err("NF-FPR-010", "输入指纹锁 entry 缺 slot"));
        }
        if !seen.insert(slot.clone()) {
            return Err(err("NF-FPR-009", format!("输入指纹锁 slot 重复：{slot:?}（槽位是主键，不得二义）")));
        }
    }
    entries.sort_by(|a, b| {
        a.get("slot")
            .and_then(Value::as_str)
            .unwrap_or("")
            .cmp(b.get("slot").and_then(Value::as_str).unwrap_or(""))
    });
    let mut out = obj.clone();
    out.insert("entries".into(), Value::Array(entries.clone()));
    out.insert("summary".into(), summary_of(&entries));
    Ok(Value::Object(out))
}

/// lock_digest = sha256(canonical(lock 去掉 lock_digest / created_at / id))；不对 entries 排序（保留原样以察觉非规范锁）。
pub fn compute_lock_digest(lock: &Value) -> Result<String, CoreError> {
    let mut body = lock.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("lock_digest");
        o.remove("created_at");
        o.remove("id");
    }
    digest_value(&body)
}

/// 规范化 + 重算 summary + 写 lock_digest / id（id = fp_<digest[..16]>）；created_at 保留但不进 digest。
pub fn seal_lock(lock: &Value) -> Result<Value, CoreError> {
    let mut n = normalize_lock(lock)?;
    let d = compute_lock_digest(&n)?;
    n["lock_digest"] = json!(d);
    n["id"] = json!(format!("fp_{}", &d[..16]));
    Ok(n)
}

/// 自检：schema + slot 唯一/规范 + lock_digest 复算 + id 派生。返回 (原样复算 digest, issues)。
pub fn lock_self_issues(lock: &Value) -> (Option<String>, Vec<Value>) {
    let mut issues: Vec<Value> = Vec::new();
    let schema_issues = validate(LOCK_SCHEMA, lock);
    if !schema_issues.is_empty() {
        for i in &schema_issues {
            issues.push(issue_json(
                "NF-FPR-016",
                &i.path,
                format!("输入指纹锁不满足 nf-input-fingerprint-lock/1：{}", i.message),
                "用 input-lock-build 重新生成锁；不得手编缺字段/digest 的锁",
                None,
                None,
            ));
        }
        return (None, issues);
    }
    let computed = compute_lock_digest(lock).ok();
    let stored = lock.get("lock_digest").and_then(Value::as_str).unwrap_or("");
    if computed.as_deref() != Some(stored) {
        issues.push(issue_json(
            "NF-FPR-017",
            "$.lock_digest",
            format!(
                "lock_digest 与复算不一致：expected {} actual {stored}（锁被改？）",
                computed.clone().unwrap_or_default()
            ),
            "恢复原 lock / 重新 input-lock-build；不得忽略摘要不符",
            computed.clone().map(Value::String),
            Some(json!(stored)),
        ));
    }
    // 规范化：entries 必须按 slot 严格升序、summary 必须等于重算值
    let norm = normalize_lock(lock);
    let mut normalized = true;
    match &norm {
        Ok(n) => {
            if lock.get("entries") != n.get("entries") || lock.get("summary") != n.get("summary") {
                normalized = false;
                issues.push(issue_json(
                    "NF-FPR-018",
                    "$.entries",
                    "输入指纹锁未规范化：entries 未按 slot 排序或 summary 与 entries 重算不一致",
                    "用 input-lock-build / seal_lock 重新生成；不要手改顺序或 summary",
                    n.get("summary").cloned(),
                    lock.get("summary").cloned(),
                ));
            }
        }
        Err(e) => {
            normalized = false;
            issues.push(issue_json(
                &e.code,
                e.path.as_deref().unwrap_or("$.entries"),
                e.message.clone(),
                &e.fix,
                None,
                None,
            ));
        }
    }
    let _ = normalized;
    if let Some(c) = &computed {
        let want_id = format!("fp_{}", &c[..16]);
        let got_id = lock.get("id").and_then(Value::as_str).unwrap_or("");
        if got_id != want_id {
            issues.push(issue_json(
                "NF-FPR-018",
                "$.id",
                format!("输入指纹锁 id 不符：expected {want_id} actual {got_id}（id 必须由 lock_digest 前 16 位派生）"),
                "用 input-lock-build 重新生成；不得手改 id",
                Some(json!(want_id)),
                Some(json!(got_id)),
            ));
        }
    }
    (computed, issues)
}

/// 严格自检：失败立即返回带码错误；成功返回复算 lock_digest。
pub fn require_valid_lock(lock: &Value) -> Result<String, CoreError> {
    let (computed, issues) = lock_self_issues(lock);
    if let Some(i) = issues.first() {
        let code = i.get("code").and_then(Value::as_str).unwrap_or("NF-FPR-016");
        let msg = i.get("message").and_then(Value::as_str).unwrap_or("输入指纹锁自检失败");
        let fix = i.get("fix").and_then(Value::as_str).unwrap_or("用 input-lock-build 重新生成");
        let path = i.get("path").and_then(Value::as_str).unwrap_or("$").to_string();
        return Err(CoreError::new(code).with_message(msg).with_fix(fix).at(path));
    }
    match computed {
        Some(c) => Ok(c),
        None => Err(err("NF-FPR-017", "输入指纹锁无法复算 lock_digest")),
    }
}

// ---------------------------------------------------------------- content resolution

fn percent_decode(s: &str) -> String {
    let b = s.as_bytes();
    let mut out: Vec<u8> = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' && i + 2 < b.len() {
            let h = |c: u8| -> Option<u8> {
                match c {
                    b'0'..=b'9' => Some(c - b'0'),
                    b'a'..=b'f' => Some(c - b'a' + 10),
                    b'A'..=b'F' => Some(c - b'A' + 10),
                    _ => None,
                }
            };
            if let (Some(x), Some(y)) = (h(b[i + 1]), h(b[i + 2])) {
                out.push(x * 16 + y);
                i += 3;
                continue;
            }
        }
        out.push(b[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).to_string()
}

fn to_posix_rel(rel: &Path) -> String {
    rel.components()
        .map(|c| c.as_os_str().to_string_lossy().to_string())
        .collect::<Vec<_>>()
        .join("/")
}

/// 解析 root 内文件。拒绝绝对路径越界 / .. / 盘符 / ADS / 符号链接 / 目录；缺失 → NF-FPR-005，越界 → NF-FPR-006。
fn resolve_file_path(root: &Path, uri: &str) -> Result<(PathBuf, String), CoreError> {
    let raw0 = if let Some(rest) = uri.strip_prefix("file://") {
        percent_decode(rest)
    } else {
        uri.to_string()
    };
    if raw0.is_empty() || raw0.contains('\0') {
        return Err(err("NF-FPR-006", format!("输入路径非法（空或含 NUL）：{uri:?}")));
    }
    if raw0.contains("://") {
        return Err(err("NF-FPR-006", format!("输入路径不是本地文件（未支持 scheme）：{uri}")));
    }
    let raw = if raw0.starts_with('/')
        && raw0.len() > 2
        && raw0.as_bytes()[1].is_ascii_alphabetic()
        && raw0.as_bytes()[2] == b':'
    {
        raw0[1..].to_string()
    } else {
        raw0
    };
    let p = Path::new(&raw);
    let is_abs = p.is_absolute()
        || raw.starts_with('/')
        || (raw.len() >= 2 && raw.as_bytes()[1] == b':' && raw.as_bytes()[0].is_ascii_alphabetic());
    let root_abs = fs::canonicalize(root).unwrap_or_else(|_| root.to_path_buf());
    if is_abs {
        let cand = PathBuf::from(&raw);
        let md = fs::symlink_metadata(&cand).map_err(|e| {
            err("NF-FPR-005", format!("输入文件不存在或不可读（{uri}）：{e}"))
        })?;
        if crate::fsutil::is_link_like(&md) {
            return Err(err("NF-FPR-006", format!("输入路径是符号链接/junction，拒绝：{uri}")));
        }
        if !md.is_file() {
            return Err(err("NF-FPR-005", format!("输入路径不是普通文件：{uri}")));
        }
        let canon = fs::canonicalize(&cand).map_err(|e| err("NF-FPR-005", format!("输入文件不可解析（{uri}）：{e}")))?;
        if !canon.starts_with(&root_abs) {
            return Err(err(
                "NF-FPR-006",
                format!("输入绝对路径越出数据根，拒绝：{uri}（root={}）", root.display()),
            ));
        }
        let rel = canon.strip_prefix(&root_abs).map(to_posix_rel).unwrap_or_else(|_| uri.to_string());
        Ok((canon, rel))
    } else {
        let posix = raw.replace('\\', "/");
        crate::fsutil::validate_rel_path(&posix).map_err(|e| {
            CoreError::new("NF-FPR-006")
                .with_message(format!("输入相对路径不安全（{uri}）：{}", e.message))
                .with_fix("input.uri 必须是数据根内相对 POSIX 路径（禁 .. / 盘符 / 反斜杠 / 保留设备名），或用 file:// 指向数据根内文件")
                .at("$.uri")
        })?;
        let mut pth = root.to_path_buf();
        for seg in posix.split('/') {
            pth.push(seg);
        }
        let md = fs::symlink_metadata(&pth).map_err(|e| {
            err(
                "NF-FPR-005",
                format!("输入文件不存在或不可读：{posix}（data root={}）：{e}", root.display()),
            )
        })?;
        if crate::fsutil::is_link_like(&md) {
            return Err(err("NF-FPR-006", format!("输入路径含符号链接/junction，拒绝：{posix}")));
        }
        if !md.is_file() {
            return Err(err("NF-FPR-005", format!("输入路径不是普通文件：{posix}")));
        }
        let canon = fs::canonicalize(&pth).map_err(|e| err("NF-FPR-005", format!("输入文件不可解析：{posix}：{e}")))?;
        if !canon.starts_with(&root_abs) {
            return Err(err("NF-FPR-006", format!("输入路径经链接越出数据根，拒绝：{posix}")));
        }
        Ok((canon, posix))
    }
}

fn hash_file(path: &Path) -> Result<(String, u64), CoreError> {
    let mut f = fs::File::open(path).map_err(|e| err("NF-FPR-005", format!("打开输入文件失败（{}）：{e}", path.display())))?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 64 * 1024];
    let mut total: u64 = 0;
    loop {
        let n = f.read(&mut buf).map_err(|e| err("NF-FPR-005", format!("读取输入文件失败（{}）：{e}", path.display())))?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
        total += n as u64;
    }
    let out = hasher.finalize();
    let mut s = String::with_capacity(64);
    for b in out {
        s.push_str(&format!("{b:02x}"));
    }
    Ok((s, total))
}

struct Actual {
    digest: String,
    bytes: u64,
    source: String,
    extra: Map<String, Value>,
}

fn raw_digest_from_uri(uri: &str) -> Option<String> {
    for prefix in ["nf://dataset/", "dataset://", "nf://datasets/"] {
        if let Some(rest) = uri.strip_prefix(prefix) {
            if !rest.is_empty() && !rest.contains('/') {
                return Some(rest.to_string());
            }
            return None;
        }
    }
    if uri.starts_with("ds_") && !uri.contains('/') {
        return Some(uri.to_string());
    }
    None
}

fn dataset_from_value(ds: &Value, claim: &str, file_len: u64, source: String) -> Result<Actual, CoreError> {
    if let Some(prob) = crate::dataset::dataset_integrity_problem(ds) {
        return Err(err(
            "NF-FPR-012",
            format!("数据集 {source} 内部摘要复核失败（rows/schema/contract/id）：{prob}"),
        ));
    }
    let dd = ds.get("dataset_digest").and_then(Value::as_str).unwrap_or("");
    if dd != claim {
        return Err(err(
            "NF-FPR-007",
            format!(
                "输入槽 kind=dataset 的声明 digest 与数据集实际 dataset_digest 不符：声明 {claim} 实际 {dd}（{source}）"
            ),
        ));
    }
    let bytes = ds.get("source_bytes").and_then(Value::as_u64).unwrap_or(file_len);
    let mut extra = Map::new();
    for key in ["dataset_digest", "schema_digest", "rows_digest", "contract_digest", "source_digest"] {
        if let Some(v) = ds.get(key).and_then(Value::as_str) {
            extra.insert(key.into(), json!(v));
        }
    }
    if let Some(v) = ds.get("id") {
        extra.insert("dataset_id".into(), v.clone());
    }
    if let Some(v) = ds.get("slot") {
        extra.insert("dataset_slot".into(), v.clone());
    }
    if let Some(v) = ds.get("row_count") {
        extra.insert("row_count".into(), v.clone());
    }
    Ok(Actual {
        digest: dd.to_string(),
        bytes,
        source,
        extra,
    })
}

fn resolve_dataset(root: &Path, uri: Option<&str>, claim: &str) -> Result<Actual, CoreError> {
    let Some(uri) = uri.filter(|u| !u.is_empty()) else {
        return Err(err(
            "NF-FPR-011",
            "输入槽 kind=dataset 缺 uri（应为 nf://dataset/<ds_id>）",
        ));
    };
    if let Some(id) = raw_digest_from_uri(uri) {
        if !valid_dataset_id(&id) {
            return Err(err("NF-FPR-011", format!("dataset id 非法：{id}（应为 ds_<16 位小写字母数字>）")));
        }
        let p = root.join("datasets").join(format!("{id}.json"));
        if !p.is_file() {
            return Err(err(
                "NF-FPR-011",
                format!("数据集缺失：{id} 不在数据根（{}）", p.display()),
            ));
        }
        let data = fs::read(&p).map_err(|e| err("NF-FPR-011", format!("读取 dataset 失败（{}）：{e}", p.display())))?;
        let ds = parse_json_bytes(&data).map_err(|e| err("NF-FPR-012", format!("dataset JSON 非法（{id}）：{}", e.message)))?;
        if ds.get("id").and_then(Value::as_str) != Some(id.as_str()) {
            return Err(err(
                "NF-FPR-012",
                format!("dataset 文件 datasets/{id}.json 内的 id 与文件名不符：{:?}", ds.get("id")),
            ));
        }
        dataset_from_value(&ds, claim, data.len() as u64, format!("datasets/{id}.json"))
    } else if uri.ends_with(".json") {
        let (p, rel) = resolve_file_path(root, uri)?;
        let data = fs::read(&p).map_err(|e| err("NF-FPR-011", format!("读取 dataset 文件失败（{rel}）：{e}")))?;
        let ds = parse_json_bytes(&data).map_err(|e| err("NF-FPR-012", format!("dataset JSON 非法（{rel}）：{}", e.message)))?;
        dataset_from_value(&ds, claim, data.len() as u64, rel)
    } else {
        Err(err(
            "NF-FPR-011",
            format!("dataset 输入 uri 无法解析：{uri}（应为 nf://dataset/<ds_id> 或 root 下 dataset JSON 路径）"),
        ))
    }
}

fn texts_from_req(req: &Value) -> Result<BTreeMap<String, String>, CoreError> {
    let mut map = BTreeMap::new();
    if let Some(t) = req.get("texts") {
        let Some(obj) = t.as_object() else {
            return Err(usage("texts 必须是 {slot: string} JSON object"));
        };
        for (k, v) in obj {
            let Some(s) = v.as_str() else {
                return Err(usage(format!("texts[{k}] 必须是 string（UTF-8 文本）")));
            };
            map.insert(k.clone(), s.to_string());
        }
    }
    Ok(map)
}

fn build_entry(
    root: &Path,
    slot: &str,
    kind: &str,
    uri: Option<&str>,
    claim: &str,
    texts: &BTreeMap<String, String>,
) -> Result<Value, CoreError> {
    let (digest, bytes, source, extra) = match kind {
        "file" => {
            let Some(u) = uri.filter(|u| !u.is_empty()) else {
                return Err(err("NF-FPR-005", format!("输入槽 {slot} kind=file 缺 uri")));
            };
            let (p, rel) = resolve_file_path(root, u)?;
            let (d, n) = hash_file(&p)?;
            (d, n, rel, Map::new())
        }
        "text" => {
            if let Some(text) = texts.get(slot) {
                let b = text.as_bytes();
                (
                    sha256_hex(b),
                    b.len() as u64,
                    format!("inline:inputs[{slot}]"),
                    Map::new(),
                )
            } else {
                let Some(u) = uri.filter(|u| !u.is_empty()) else {
                    return Err(err(
                        "NF-FPR-008",
                        format!("输入槽 {slot} kind=text 无内容：既无 texts[{slot}] 也无可读 uri"),
                    ));
                };
                if u.contains("://") && !u.starts_with("file://") {
                    return Err(err(
                        "NF-FPR-008",
                        format!("输入槽 {slot} kind=text 的 uri={u} 非本地文件，且未提供 texts[{slot}] 实际文本"),
                    ));
                }
                let (p, rel) = resolve_file_path(root, u)?;
                let (d, n) = hash_file(&p)?;
                (d, n, rel, Map::new())
            }
        }
        "dataset" => {
            let a = resolve_dataset(root, uri, claim)?;
            (a.digest, a.bytes, a.source, a.extra)
        }
        "url" => {
            return Err(err(
                "NF-FPR-013",
                format!("输入槽 {slot} kind=url 未抓取/无本地实际内容：不得凭 URL 或声明 digest 锁；先 fetch 为本地快照再用 file/text/dataset"),
            ));
        }
        other => {
            return Err(err(
                "NF-FPR-004",
                format!("输入槽 {slot} kind 不支持：{other:?}（允许 file|text|dataset|url；url 无内容直接失败）"),
            ));
        }
    };
    if digest != claim {
        return Err(err(
            "NF-FPR-007",
            format!(
                "输入槽 {slot}（{kind}）digest 与实算不符：声明 {claim}，实际 {digest}（source={source}，实际字节 {bytes}）；不自动填/改 digest"
            ),
        ));
    }
    let mut m = Map::new();
    m.insert("slot".into(), json!(slot));
    m.insert("kind".into(), json!(kind));
    m.insert("uri".into(), match uri {
        Some(u) => json!(u),
        None => Value::Null,
    });
    m.insert("digest".into(), json!(digest));
    m.insert("bytes".into(), json!(bytes));
    m.insert("source".into(), json!(source));
    for (k, v) in extra {
        m.insert(k, v);
    }
    Ok(Value::Object(m))
}

// ---------------------------------------------------------------- build

fn read_order_by_id(root: &Path, order_id: &str) -> Result<Value, CoreError> {
    if !valid_order_id(order_id) {
        return Err(err("NF-FPR-014", format!("生产单 id 不合法：{order_id}")));
    }
    let p = root.join("orders").join(format!("{order_id}.json"));
    if !p.is_file() {
        return Err(err("NF-FPR-014", format!("生产单不存在：{order_id}（{}）", p.display())));
    }
    let data = fs::read(&p).map_err(|e| err("NF-FPR-014", format!("读取生产单失败（{}）：{e}", p.display())))?;
    let order = parse_json_bytes(&data).map_err(|e| err("NF-FPR-014", format!("生产单 JSON 非法：{}", e.message)))?;
    if let Some(i) = validate("nf-production-order", &order).into_iter().next() {
        return Err(err(
            "NF-FPR-014",
            format!("生产单不满足 nf-production-order/1：{}（path={}）", i.message, i.path),
        ));
    }
    Ok(order)
}

/// 构建 nf-input-fingerprint-lock/1。请求：root?, order?/order_id?, inputs?（覆盖 order.inputs 的原始数组）, texts?（slot→文本）, run_ref?, at?。
pub fn build_lock(req: &Value) -> Result<Value, CoreError> {
    let root_s = opt_str(req, "root")?.unwrap_or(".");
    let root = PathBuf::from(root_s);
    let texts = texts_from_req(req)?;

    let mut order_ref: Option<String> = None;
    let mut order_revision: Option<i64> = None;
    let mut order_inputs_digest: Option<String> = None;
    let mut order_inputs: Vec<Value> = Vec::new();
    let mut have_order = false;

    let inline_order = req.get("order").filter(|v| v.is_object());
    let order_owned: Option<Value>;
    let order_from_id: Option<Value>;
    if let Some(o) = inline_order {
        order_owned = Some(o.clone());
        order_from_id = None;
    } else if let Some(oid) = opt_str(req, "order_id")? {
        order_from_id = Some(read_order_by_id(&root, oid)?);
        order_owned = None;
    } else {
        order_owned = None;
        order_from_id = None;
    }
    let order_val = order_owned.as_ref().or(order_from_id.as_ref());
    if let Some(o) = order_val {
        have_order = true;
        if let Some(i) = validate("nf-production-order", o).into_iter().next() {
            return Err(err(
                "NF-FPR-014",
                format!("order 不满足 nf-production-order/1：{}（path={}）", i.message, i.path),
            ));
        }
        let oid = o.get("id").and_then(Value::as_str).unwrap_or("");
        let rev = o.get("revision").and_then(Value::as_i64).unwrap_or(1);
        order_ref = Some(oid.to_string());
        order_revision = Some(rev);
        let inputs = o.get("inputs").and_then(Value::as_array).cloned().unwrap_or_default();
        order_inputs_digest = Some(digest_value(&Value::Array(inputs.clone())).unwrap_or_default());
        order_inputs = inputs;
    } else if let Some(oref) = opt_str(req, "order_ref")? {
        order_ref = Some(oref.to_string());
        order_revision = req.get("order_revision").and_then(Value::as_i64);
    }

    // 显式 inputs（原始数组）优先于 order.inputs；用于测试/直接锁原始输入清单，但不改变 order 身份绑定。
    let inputs: Vec<Value> = match req.get("inputs").and_then(Value::as_array) {
        Some(a) => a.clone(),
        None => order_inputs,
    };
    if !have_order && req.get("inputs").and_then(Value::as_array).is_none() && order_ref.is_none() {
        return Err(usage("input-lock-build 需要 order / order_id / inputs 至少一个"));
    }

    let mut entries: Vec<Value> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    for (i, inp) in inputs.iter().enumerate() {
        let base = format!("$.inputs[{i}]");
        let Some(obj) = inp.as_object() else {
            return Err(CoreError::new("NF-FPR-014")
                .with_message(format!("{base} 必须是 JSON object"))
                .at(base.clone()));
        };
        let slot = obj.get("slot").and_then(Value::as_str).unwrap_or("").trim().to_string();
        if slot.is_empty() || slot.chars().count() > 128 {
            return Err(CoreError::new("NF-FPR-010")
                .with_message(format!("{base}.slot 为空或超长（1..128）：{slot:?}"))
                .at(format!("{base}.slot")));
        }
        if !seen.insert(slot.clone()) {
            return Err(CoreError::new("NF-FPR-009")
                .with_message(format!("输入槽 slot 重复：{slot:?}（槽位是主键，必须唯一）"))
                .at(format!("{base}.slot")));
        }
        let kind = obj.get("kind").and_then(Value::as_str).unwrap_or("");
        if !matches!(kind, "file" | "text" | "dataset" | "url") {
            return Err(CoreError::new("NF-FPR-004")
                .with_message(format!("输入槽 {slot} kind 不支持：{kind:?}（允许 file|text|dataset|url）"))
                .at(format!("{base}.kind")));
        }
        let uri = match obj.get("uri") {
            None | Some(Value::Null) => None,
            Some(Value::String(s)) => Some(s.as_str()),
            Some(_) => {
                return Err(CoreError::new("NF-FPR-014")
                    .with_message(format!("{base}.uri 必须是 string 或 null"))
                    .at(format!("{base}.uri")));
            }
        };
        // 关键验收：digest 缺失/null → 立即失败，绝不读实际内容后自动填。
        let claim = match obj.get("digest") {
            Some(Value::String(s)) => s.clone(),
            None | Some(Value::Null) => {
                return Err(CoreError::new("NF-FPR-002")
                    .with_message(format!(
                        "输入槽 {slot}（{kind}）digest 缺失/null：装配输入必须有内容 digest；缺 digest 直接失败，不自动填"
                    ))
                    .with_fix(format!(
                        "先准备实际内容（root 下文件 / texts / dataset），再用真实内容摘要把 inputs[{i}].digest 写成 64 位小写 sha256"
                    ))
                    .at(format!("{base}.digest")));
            }
            Some(_) => {
                return Err(CoreError::new("NF-FPR-003")
                    .with_message(format!("{base}.digest 必须是 64 位小写十六进制字符串"))
                    .at(format!("{base}.digest")));
            }
        };
        if !is_hex64(&claim) {
            return Err(CoreError::new("NF-FPR-003")
                .with_message(format!(
                    "输入槽 {slot} digest 非法（须 64 位小写十六进制）：{claim:?}；不得用占位/大写/截断摘要"
                ))
                .at(format!("{base}.digest")));
        }
        let entry = build_entry(&root, &slot, kind, uri, &claim, &texts).map_err(|e| {
            let p = e.path.clone().unwrap_or_else(|| format!("{base}.digest"));
            e.at(p)
        })?;
        entries.push(entry);
    }
    entries.sort_by(|a, b| {
        a.get("slot")
            .and_then(Value::as_str)
            .unwrap_or("")
            .cmp(b.get("slot").and_then(Value::as_str).unwrap_or(""))
    });

    let mut doc = Map::new();
    doc.insert("schema".into(), json!(LOCK_VALUE));
    doc.insert("entries".into(), Value::Array(entries.clone()));
    doc.insert("unresolved".into(), json!([]));
    doc.insert("summary".into(), summary_of(&entries));
    if let Some(oref) = order_ref {
        doc.insert("order_ref".into(), json!(oref));
    }
    if let Some(rev) = order_revision {
        doc.insert("order_revision".into(), json!(rev));
    }
    if let Some(d) = order_inputs_digest {
        doc.insert("order_inputs_digest".into(), json!(d));
    }
    if let Some(rr) = opt_str(req, "run_ref")? {
        if !rr.is_empty() {
            doc.insert("run_ref".into(), json!(rr));
        }
    }
    if let Some(a) = opt_str(req, "at")? {
        if !a.is_empty() {
            doc.insert("created_at".into(), json!(a));
        }
    }
    let sealed = seal_lock(&Value::Object(doc))?;
    if let Some(i) = validate(LOCK_SCHEMA, &sealed).into_iter().next() {
        return Err(err(
            "NF-FPR-016",
            format!("生成的 nf-input-fingerprint-lock/1 未过自检：{}（path={}）", i.message, i.path),
        ));
    }
    Ok(sealed)
}

// ---------------------------------------------------------------- verify

/// 现场复算一条 entry 的实际内容（不信任 entry.digest）。返回 (actual_digest, actual_bytes)。
pub(crate) fn live_actual(entry: &Value, root: Option<&Path>, texts: &BTreeMap<String, String>) -> Result<(String, u64), CoreError> {
    let slot = entry.get("slot").and_then(Value::as_str).unwrap_or("");
    let kind = entry.get("kind").and_then(Value::as_str).unwrap_or("");
    let uri = entry.get("uri").and_then(Value::as_str);
    let source = entry.get("source").and_then(Value::as_str).unwrap_or("");
    let root_path = root.unwrap_or_else(|| Path::new("."));
    match kind {
        "file" => {
            let Some(u) = uri.filter(|u| !u.is_empty()) else {
                return Err(err("NF-FPR-005", format!("输入槽 {slot} kind=file 缺 uri")));
            };
            let (p, _rel) = resolve_file_path(root_path, u)?;
            hash_file(&p)
        }
        "text" => {
            if let Some(t) = texts.get(slot) {
                let b = t.as_bytes();
                return Ok((sha256_hex(b), b.len() as u64));
            }
            if source.starts_with("inline:") {
                return Err(err(
                    "NF-FPR-008",
                    format!("输入槽 {slot} 是内联文本（{source}），复核需提供 texts[{slot}] 才能按实际内容重算"),
                ));
            }
            let Some(u) = uri.filter(|u| !u.is_empty()) else {
                return Err(err("NF-FPR-008", format!("输入槽 {slot} kind=text 无内容（缺 texts 与 uri）")));
            };
            if u.contains("://") && !u.starts_with("file://") {
                return Err(err("NF-FPR-008", format!("输入槽 {slot} text uri 非本地文件且未给 texts")));
            }
            let (p, _rel) = resolve_file_path(root_path, u)?;
            hash_file(&p)
        }
        "dataset" => {
            let claim = entry.get("digest").and_then(Value::as_str).unwrap_or("");
            let a = resolve_dataset(root_path, uri, claim)?;
            Ok((a.digest, a.bytes))
        }
        "url" => Err(err("NF-FPR-013", format!("输入槽 {slot} kind=url 无本地实际内容，不能复核通过"))),
        other => Err(err("NF-FPR-004", format!("输入槽 {slot} kind 不支持：{other:?}"))),
    }
}

/// 只读复核：结构 + lock_digest + id + 规范化；给 root/texts 时逐 entry 现场重算实际内容；给 order 时比对槽位/声明 digest。
pub fn verify_lock_report(
    lock: &Value,
    root: Option<&Path>,
    order: Option<&Value>,
    texts: Option<&BTreeMap<String, String>>,
) -> Value {
    let mut issues: Vec<Value> = Vec::new();
    let mut missing: Vec<Value> = Vec::new();
    let (computed_digest, self_issues) = lock_self_issues(lock);
    issues.extend(self_issues);
    let schema_ok = validate(LOCK_SCHEMA, lock).is_empty();
    let stored_digest = lock.get("lock_digest").and_then(Value::as_str).map(str::to_string);
    let stored_id = lock.get("id").and_then(Value::as_str).map(str::to_string);
    let computed_id = computed_digest.as_ref().map(|d| format!("fp_{}", &d[..16]));
    let digest_match = matches!((&stored_digest, &computed_digest), (Some(s), Some(c)) if s == c);
    let id_match = matches!((&stored_id, &computed_id), (Some(s), Some(c)) if s == c);
    let mut normalized = true;
    match normalize_lock(lock) {
        Ok(n) => {
            if lock.get("entries") != n.get("entries") || lock.get("summary") != n.get("summary") {
                normalized = false;
            }
        }
        Err(_) => normalized = false,
    }
    let empty_texts: BTreeMap<String, String> = BTreeMap::new();
    let texts_ref = texts.unwrap_or(&empty_texts);
    let mut content_checked = false;
    let mut entries_checked: i64 = 0;
    let entries: Vec<Value> = lock.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
    if !schema_ok {
        // 已由 schema 报 NF-FPR-016；不再对坏 entries 做 cascade live 检查。
    } else if root.is_some() || texts.is_some() {
        content_checked = true;
        for (i, e) in entries.iter().enumerate() {
            entries_checked += 1;
            let slot = e.get("slot").and_then(Value::as_str).unwrap_or("");
            match live_actual(e, root, texts_ref) {
                Err(er) => {
                    issues.push(issue_json(
                        &er.code,
                        &format!("$.entries[{i}]"),
                        er.message.clone(),
                        &er.fix,
                        None,
                        Some(json!(slot)),
                    ));
                    missing.push(json!({"slot": slot, "kind": e.get("kind"), "reason": er.code}));
                }
                Ok((actual_digest, actual_bytes)) => {
                    let claimed = e.get("digest").and_then(Value::as_str).unwrap_or("");
                    if actual_digest != claimed {
                        issues.push(issue_json(
                            "NF-FPR-007",
                            &format!("$.entries[{i}].digest"),
                            format!(
                                "输入槽 {slot} 的实际内容 digest 与锁记录不符：锁 {claimed}，现场复算 {actual_digest}（内容已变？）"
                            ),
                            "若内容有意更新：重新 order edit 写新 digest → release → run 生成新输入锁；旧锁不得冒充新内容",
                            Some(json!(claimed)),
                            Some(json!(actual_digest)),
                        ));
                    } else if e.get("bytes").and_then(Value::as_u64) != Some(actual_bytes) {
                        issues.push(issue_json(
                            "NF-FPR-015",
                            &format!("$.entries[{i}].bytes"),
                            format!(
                                "输入槽 {slot} 的 bytes 与现场实际字节不符：锁 {:?}，实际 {actual_bytes}",
                                e.get("bytes")
                            ),
                            "重新 input-lock-build 生成新锁；不得手改 bytes",
                            e.get("bytes").cloned(),
                            Some(json!(actual_bytes)),
                        ));
                    }
                }
            }
        }
    }
    if let Some(o) = order {
        if schema_ok {
            let oid = o.get("id").and_then(Value::as_str).unwrap_or("");
            let rev = o.get("revision").and_then(Value::as_i64).unwrap_or(0);
            let lock_oid = lock.get("order_ref").and_then(Value::as_str);
            let lock_rev = lock.get("order_revision").and_then(Value::as_i64);
            if lock_oid != Some(oid) || (lock_rev.is_some() && lock_rev != Some(rev)) {
                issues.push(issue_json(
                    "NF-FPR-019",
                    "$.order_ref",
                    format!(
                        "输入锁与当前生产单不符：lock={:?}@r{:?} order={oid}@r{rev}",
                        lock_oid, lock_rev
                    ),
                    "对当前 order revision 重新 input-lock-build；旧 revision 的锁只配旧快照",
                    Some(json!({"order_id": oid, "revision": rev})),
                    Some(json!({"order_id": lock_oid, "revision": lock_rev})),
                ));
            }
            let order_inputs = o.get("inputs").and_then(Value::as_array).cloned().unwrap_or_default();
            let mut oi: BTreeMap<String, Value> = BTreeMap::new();
            for inp in &order_inputs {
                if let Some(slot) = inp.get("slot").and_then(Value::as_str) {
                    oi.insert(slot.to_string(), inp.clone());
                }
            }
            let mut li: BTreeMap<String, &Value> = BTreeMap::new();
            for e in &entries {
                if let Some(slot) = e.get("slot").and_then(Value::as_str) {
                    li.insert(slot.to_string(), e);
                }
            }
            for (slot, inp) in &oi {
                match li.get(slot) {
                    None => {
                        issues.push(issue_json(
                            "NF-FPR-019",
                            "$.entries",
                            format!("输入锁缺当前 order 的输入槽 {slot}（锁不是这个 order.inputs 的完整清单）"),
                            "用当前 order 重新 input-lock-build；锁必须覆盖全部槽位",
                            Some(json!(slot)),
                            None,
                        ));
                        missing.push(json!({"slot": slot, "kind": inp.get("kind"), "reason": "in_lock_not_in_order"}));
                    }
                    Some(e) => {
                        let want = inp.get("digest").and_then(Value::as_str).unwrap_or("");
                        let got = e.get("digest").and_then(Value::as_str).unwrap_or("");
                        if want.is_empty() || want != got {
                            issues.push(issue_json(
                                "NF-FPR-019",
                                &format!("$.entries[{slot}].digest"),
                                format!(
                                    "输入槽 {slot} 的 order 声明 digest 与锁记录不符：order {:?}，lock {got}",
                                    inp.get("digest")
                                ),
                                "order.inputs 变更后必须重新 release/run 生成新输入锁；旧锁不冒充新输入",
                                inp.get("digest").cloned(),
                                Some(json!(got)),
                            ));
                        }
                        let wk = inp.get("kind").and_then(Value::as_str).unwrap_or("");
                        let gk = e.get("kind").and_then(Value::as_str).unwrap_or("");
                        if wk != gk {
                            issues.push(issue_json(
                                "NF-FPR-019",
                                &format!("$.entries[{slot}].kind"),
                                format!("输入槽 {slot} 的 kind 与 order 不符：order {wk}，lock {gk}"),
                                "重新 input-lock-build",
                                Some(json!(wk)),
                                Some(json!(gk)),
                            ));
                        }
                    }
                }
            }
            for slot in li.keys() {
                if !oi.contains_key(slot) {
                    issues.push(issue_json(
                        "NF-FPR-019",
                        "$.entries",
                        format!("输入锁含当前 order 不存在的槽位 {slot}（锁来自别的输入清单）"),
                        "用当前 order 重新 input-lock-build；不要沿用旧槽位",
                        None,
                        Some(json!(slot)),
                    ));
                }
            }
            if let Some(od) = lock.get("order_inputs_digest").and_then(Value::as_str) {
                let cur = digest_value(&Value::Array(order_inputs)).unwrap_or_default();
                if od != cur {
                    issues.push(issue_json(
                        "NF-FPR-019",
                        "$.order_inputs_digest",
                        format!("order_inputs_digest 与当前 order.inputs 复算不符：锁 {od} 当前 {cur}"),
                        "order.inputs 已变：重新 release/run 生成新输入锁",
                        Some(json!(cur)),
                        Some(json!(od)),
                    ));
                }
            }
        }
    }
    let ok = issues.is_empty() && schema_ok && digest_match && id_match && normalized;
    let summary = if schema_ok { summary_of(&entries) } else { summary_of(&[]) };
    json!({
        "schema": VERIFY_VALUE,
        "ok": ok,
        "verdict": if ok { "pass" } else { "fail" },
        "id": stored_id,
        "computed_id": computed_id,
        "id_match": id_match,
        "lock_digest": stored_digest,
        "computed_digest": computed_digest,
        "digest_match": digest_match,
        "schema_ok": schema_ok,
        "normalized": normalized,
        "content_checked": content_checked,
        "entries_checked": entries_checked,
        "summary": summary,
        "issues": issues,
        "missing": missing,
    })
}

// ---------------------------------------------------------------- diff

fn entry_map(lock: &Value) -> Result<BTreeMap<String, Value>, CoreError> {
    let mut m = BTreeMap::new();
    for e in lock.get("entries").and_then(Value::as_array).cloned().unwrap_or_default() {
        let slot = e.get("slot").and_then(Value::as_str).unwrap_or("").to_string();
        if slot.is_empty() {
            return Err(err("NF-FPR-016", "锁 entry 缺 slot"));
        }
        if m.insert(slot.clone(), e).is_some() {
            return Err(err("NF-FPR-009", format!("锁 slot 重复：{slot:?}")));
        }
    }
    Ok(m)
}

pub fn diff_locks(old: &Value, new: &Value) -> Result<Value, CoreError> {
    require_valid_lock(old)?;
    require_valid_lock(new)?;
    let om = entry_map(old)?;
    let nm = entry_map(new)?;
    let mut slots: BTreeSet<String> = BTreeSet::new();
    for k in om.keys() {
        slots.insert(k.clone());
    }
    for k in nm.keys() {
        slots.insert(k.clone());
    }
    let mut changes: Vec<Value> = Vec::new();
    let (mut added, mut removed, mut changed, mut equal) = (0u64, 0u64, 0u64, 0u64);
    for slot in slots {
        match (om.get(&slot), nm.get(&slot)) {
            (None, Some(n)) => {
                added += 1;
                changes.push(json!({
                    "slot": slot, "state": "added",
                    "old": Value::Null, "new": n.clone(),
                    "old_digest": Value::Null, "new_digest": n.get("digest").cloned().unwrap_or(Value::Null),
                    "old_bytes": Value::Null, "new_bytes": n.get("bytes").cloned().unwrap_or(Value::Null),
                    "changed_fields": ["slot", "kind", "uri", "digest", "bytes", "source"],
                }));
            }
            (Some(o), None) => {
                removed += 1;
                changes.push(json!({
                    "slot": slot, "state": "removed",
                    "old": o.clone(), "new": Value::Null,
                    "old_digest": o.get("digest").cloned().unwrap_or(Value::Null), "new_digest": Value::Null,
                    "old_bytes": o.get("bytes").cloned().unwrap_or(Value::Null), "new_bytes": Value::Null,
                    "changed_fields": ["slot", "kind", "uri", "digest", "bytes", "source"],
                }));
            }
            (Some(o), Some(n)) => {
                if o == n {
                    equal += 1;
                    changes.push(json!({
                        "slot": slot, "state": "equal",
                        "old": o.clone(), "new": n.clone(),
                        "old_digest": o.get("digest").cloned().unwrap_or(Value::Null),
                        "new_digest": n.get("digest").cloned().unwrap_or(Value::Null),
                        "old_bytes": o.get("bytes").cloned().unwrap_or(Value::Null),
                        "new_bytes": n.get("bytes").cloned().unwrap_or(Value::Null),
                        "changed_fields": [],
                    }));
                } else {
                    changed += 1;
                    let mut keys: BTreeSet<String> = BTreeSet::new();
                    if let Some(oo) = o.as_object() {
                        for k in oo.keys() {
                            keys.insert(k.clone());
                        }
                    }
                    if let Some(no) = n.as_object() {
                        for k in no.keys() {
                            keys.insert(k.clone());
                        }
                    }
                    let fields: Vec<Value> = keys
                        .into_iter()
                        .filter(|k| o.get(k) != n.get(k))
                        .map(Value::String)
                        .collect();
                    changes.push(json!({
                        "slot": slot, "state": "changed",
                        "old": o.clone(), "new": n.clone(),
                        "old_digest": o.get("digest").cloned().unwrap_or(Value::Null),
                        "new_digest": n.get("digest").cloned().unwrap_or(Value::Null),
                        "old_bytes": o.get("bytes").cloned().unwrap_or(Value::Null),
                        "new_bytes": n.get("bytes").cloned().unwrap_or(Value::Null),
                        "changed_fields": fields,
                    }));
                }
            }
            (None, None) => {}
        }
    }
    let mut diff = json!({
        "schema": DIFF_VALUE,
        "from_lock": old.get("lock_digest").cloned().unwrap_or(Value::Null),
        "to_lock": new.get("lock_digest").cloned().unwrap_or(Value::Null),
        "from_id": old.get("id").cloned().unwrap_or(Value::Null),
        "to_id": new.get("id").cloned().unwrap_or(Value::Null),
        "from_order_ref": old.get("order_ref").cloned().unwrap_or(Value::Null),
        "to_order_ref": new.get("order_ref").cloned().unwrap_or(Value::Null),
        "changes": changes,
        "summary": {
            "total": added + removed + changed + equal,
            "added": added, "removed": removed, "changed": changed, "equal": equal,
        },
    });
    let d = digest_value(&diff)?;
    diff["diff_digest"] = json!(d);
    Ok(diff)
}

// ---------------------------------------------------------------- IO helpers / save / show

fn write_atomic(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    let mut tmp = path.as_os_str().to_os_string();
    tmp.push(".tmp");
    let tmp = PathBuf::from(tmp);
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| err("NF-FPR-034", format!("创建目录失败（{}）：{e}", parent.display())))?;
    }
    fs::write(&tmp, bytes).map_err(|e| err("NF-FPR-034", format!("写入失败（{}）：{e}", tmp.display())))?;
    fs::rename(&tmp, path).map_err(|e| {
        let _ = fs::remove_file(&tmp);
        err("NF-FPR-034", format!("替换失败（{}）：{e}", path.display()))
    })
}

fn head_path_for(root: &Path, order_id: &str) -> PathBuf {
    root.join("input-locks").join(order_id).join("head.json")
}

fn lock_path_for(root: &Path, order_id: &str, digest: &str) -> PathBuf {
    root.join("input-locks")
        .join(order_id)
        .join(format!("{digest}.json"))
}

fn load_order_lenient(root: &Path, order_id: &str) -> Option<Value> {
    let p = root.join("orders").join(format!("{order_id}.json"));
    let data = fs::read(p).ok()?;
    parse_json_bytes(&data).ok()
}

// ---------------------------------------------------------------- ops

pub fn input_lock_build_op(req: &Value) -> OpOutcome {
    let lock = build_lock(req)?;
    Ok((0, lock))
}

pub fn input_lock_verify_op(req: &Value) -> OpOutcome {
    let lock = req_value(req, "lock")?;
    let root_s = opt_str(req, "root")?;
    let root = root_s.filter(|s| !s.is_empty()).map(PathBuf::from);
    let texts = texts_from_req(req)?;
    let texts_opt = if texts.is_empty() { None } else { Some(texts) };
    let order_owned: Option<Value>;
    let order_ref: Option<&Value>;
    if let Some(o) = req.get("order").filter(|v| v.is_object()) {
        order_owned = Some(o.clone());
        order_ref = order_owned.as_ref();
    } else if let Some(oid) = opt_str(req, "order_id")? {
        order_owned = Some(read_order_by_id(root.as_deref().unwrap_or_else(|| Path::new(".")), oid)?);
        order_ref = order_owned.as_ref();
    } else {
        order_owned = None;
        order_ref = None;
    }
    let report = verify_lock_report(lock, root.as_deref(), order_ref, texts_opt.as_ref());
    if let Some(i) = validate(VERIFY_SCHEMA, &report).into_iter().next() {
        return Err(err(
            "NF-FPR-020",
            format!("nf-input-fingerprint-verify/1 自检失败：{}（path={}）", i.message, i.path),
        ));
    }
    Ok((0, report))
}

pub fn input_lock_diff_op(req: &Value) -> OpOutcome {
    let old = req
        .get("from_lock")
        .or_else(|| req.get("old_lock"))
        .or_else(|| req.get("a"))
        .ok_or_else(|| usage("input-lock-diff 需要 from_lock（旧 nf-input-fingerprint-lock/1）"))?;
    let new = req
        .get("to_lock")
        .or_else(|| req.get("new_lock"))
        .or_else(|| req.get("b"))
        .ok_or_else(|| usage("input-lock-diff 需要 to_lock（新 nf-input-fingerprint-lock/1）"))?;
    let diff = diff_locks(old, new)?;
    if let Some(i) = validate(DIFF_SCHEMA, &diff).into_iter().next() {
        return Err(err(
            "NF-FPR-021",
            format!("nf-input-fingerprint-diff/1 自检失败：{}（path={}）", i.message, i.path),
        ));
    }
    Ok((0, diff))
}

pub fn input_lock_save_op(req: &Value) -> OpOutcome {
    let root_s = req_str(req, "root")?;
    let root = PathBuf::from(root_s);
    let confirm = opt_bool(req, "confirm")?;
    if !confirm {
        return Err(CoreError::new("NF-FPR-030")
            .with_message("保存输入指纹锁被拒绝：缺显式 confirm=true（写 root/input-locks 需同意）")
            .with_fix("先看 input-lock build/show 的锁与 lock_digest，再带 confirm=true 与 reason 重试")
            .with_exit(3)
            .at("$.confirm"));
    }
    let reason = opt_str(req, "reason")?.unwrap_or("").trim().to_string();
    if reason.is_empty() {
        return Err(CoreError::new("NF-FPR-031")
            .with_message("保存输入指纹锁被拒绝：reason 为空（必须说明为什么保存/锁哪次输入）")
            .with_fix("加非空 reason（例如 'order run 前锁输入'）重试")
            .with_exit(3)
            .at("$.reason"));
    }
    let lock = if let Some(l) = req.get("lock").filter(|v| v.is_object()) {
        l.clone()
    } else {
        build_lock(req)?
    };
    let texts = texts_from_req(req)?;
    // 保存前现场复核：结构/digest/id + root/texts 下实际内容一致；坏锁不落盘。
    let report = verify_lock_report(&lock, Some(&root), None, Some(&texts));
    if report.get("ok").and_then(Value::as_bool) != Some(true) {
        let first = report
            .get("issues")
            .and_then(Value::as_array)
            .and_then(|a| a.first())
            .cloned()
            .unwrap_or(Value::Null);
        let code = first.get("code").and_then(Value::as_str).unwrap_or("NF-FPR-020").to_string();
        let msg = first.get("message").and_then(Value::as_str).unwrap_or("输入指纹锁复核失败").to_string();
        let fix = first.get("fix").and_then(Value::as_str).unwrap_or("先修复输入/锁再保存").to_string();
        let path = first.get("path").and_then(Value::as_str).unwrap_or("$").to_string();
        return Err(CoreError::new(&code).with_message(msg).with_fix(fix).at(path));
    }
    let digest = require_valid_lock(&lock)?;
    let id = lock.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let order_id = lock.get("order_ref").and_then(Value::as_str).unwrap_or("").to_string();
    if !valid_order_id(&order_id) {
        return Err(err("NF-FPR-001", "input-lock-save 需要锁带合法 order_ref（po_...）才能存到 input-locks/<order>/"));
    }
    let rel = format!("input-locks/{order_id}/{digest}.json");
    let rel_head = format!("input-locks/{order_id}/head.json");
    let lock_path = lock_path_for(&root, &order_id, &digest);
    let head_path = head_path_for(&root, &order_id);
    let bytes = canonical_bytes(&lock)?;
    let existed = lock_path.is_file();
    let mut already = false;
    if existed {
        let old_bytes = fs::read(&lock_path).unwrap_or_default();
        if old_bytes == bytes {
            already = true;
        } else if let Ok(old) = parse_json_bytes(&old_bytes) {
            // created_at 不进 lock_digest：同摘要锁仅时间戳不同视为同一锁（保留首次保存的字节，不覆盖）
            let mut a = old.clone();
            let mut b = lock.clone();
            if let Some(o) = a.as_object_mut() { o.remove("created_at"); }
            if let Some(o) = b.as_object_mut() { o.remove("created_at"); }
            if a == b { already = true; }
        }
    }
    if existed && !already {
        return Err(err(
            "NF-FPR-024",
            format!("同 lock_digest 的已存锁内容不同（{}）；疑似被改，拒绝覆盖", lock_path.display()),
        ));
    }
    if !already {
        write_atomic(&lock_path, &bytes)?;
    }
    let at = opt_str(req, "at")?.unwrap_or("").to_string();
    let by = opt_str(req, "by")?.unwrap_or("user").to_string();
    let head_doc = json!({
        "schema": "nf-input-fingerprint-head/1",
        "order_id": order_id,
        "order_revision": lock.get("order_revision").cloned().unwrap_or(Value::Null),
        "lock_id": id,
        "lock_digest": digest,
        "lock_path": rel,
        "saved_at": at,
        "by": by,
        "reason": reason,
        "confirm": true,
    });
    write_atomic(&head_path, &canonical_bytes(&head_doc)?)?;
    Ok((
        0,
        json!({
            "schema": "nf-input-fingerprint-save/1",
            "saved": true,
            "already": already,
            "order_ref": order_id,
            "order_revision": lock.get("order_revision").cloned().unwrap_or(Value::Null),
            "lock_id": id,
            "lock_digest": digest,
            "lock_path": rel,
            "head_path": rel_head,
            "saved_at": at,
            "by": by,
            "reason": reason,
            "confirm": true,
        }),
    ))
}

fn read_lock_file(path: &Path) -> Result<Value, CoreError> {
    if !path.is_file() {
        return Err(err("NF-FPR-023", format!("输入指纹锁文件不存在：{}", path.display())));
    }
    let data = fs::read(path).map_err(|e| err("NF-FPR-023", format!("读取输入指纹锁失败（{}）：{e}", path.display())))?;
    let lock = parse_json_bytes(&data).map_err(|e| err("NF-FPR-016", format!("输入指纹锁 JSON 非法（{}）：{}", path.display(), e.message)))?;
    require_valid_lock(&lock)?;
    Ok(lock)
}

pub fn input_lock_show_op(req: &Value) -> OpOutcome {
    if let Some(lock) = req.get("lock").filter(|v| v.is_object()) {
        require_valid_lock(lock)?;
        return Ok((0, lock.clone()));
    }
    let root_s = opt_str(req, "root")?.unwrap_or(".");
    let root = PathBuf::from(root_s);
    // explicit lock path / run dir
    if let Some(p) = opt_str(req, "lock_path")? {
        let pb = PathBuf::from(p);
        let path = if pb.is_absolute() { pb } else {
            crate::fsutil::validate_rel_path(p).map_err(|e| err("NF-FPR-006", format!("lock_path 不安全：{}", e.message)))?;
            let mut q = root.clone();
            for seg in p.split('/') {
                q.push(seg);
            }
            q
        };
        return Ok((0, read_lock_file(&path)?));
    }
    if let Some(d) = opt_str(req, "run_dir")? {
        let pb = PathBuf::from(d);
        let dir = if pb.is_absolute() { pb } else { root.join(d) };
        return Ok((0, read_lock_file(&dir.join("input-lock.json"))?));
    }
    let order_id = opt_str(req, "order_id")?.ok_or_else(|| usage("input-lock-show 需要 lock / order_id / run_dir / lock_path"))?;
    if !valid_order_id(order_id) {
        return Err(err("NF-FPR-014", format!("生产单 id 不合法：{order_id}")));
    }
    if let Some(digest) = opt_str(req, "lock_digest")? {
        if !is_hex64(digest) {
            return Err(err("NF-FPR-003", format!("lock_digest 非法：{digest}")));
        }
        return Ok((0, read_lock_file(&lock_path_for(&root, order_id, digest))?));
    }
    let hp = head_path_for(&root, order_id);
    if hp.is_file() {
        let data = fs::read(&hp).map_err(|e| err("NF-FPR-023", format!("读取 head 失败：{e}")))?;
        let head = parse_json_bytes(&data).map_err(|e| err("NF-FPR-023", format!("head JSON 非法：{}", e.message)))?;
        let rel = head.get("lock_path").and_then(Value::as_str).unwrap_or("");
        if rel.is_empty() || crate::fsutil::validate_rel_path(rel).is_err() {
            return Err(err("NF-FPR-023", "input-locks head 的 lock_path 非法/缺失"));
        }
        let mut p = root.clone();
        for seg in rel.split('/') {
            p.push(seg);
        }
        let lock = read_lock_file(&p)?;
        if let Some(d) = head.get("lock_digest").and_then(Value::as_str) {
            if lock.get("lock_digest").and_then(Value::as_str) != Some(d) {
                return Err(err("NF-FPR-017", "input-locks head 的 lock_digest 与锁文件不符（已被换/被改）"));
            }
        }
        return Ok((0, lock));
    }
    // 无独立保存 head：取该 order 最新 run 的 input-lock.json（只读关联）
    let order = load_order_lenient(&root, order_id).ok_or_else(|| err("NF-FPR-014", format!("生产单不存在或损坏：{order_id}")))?;
    if let Some(runs) = order.get("runs").and_then(Value::as_array) {
        for r in runs.iter().rev() {
            if let Some(rd) = r.get("run_dir").and_then(Value::as_str) {
                if crate::fsutil::validate_rel_path(rd).is_err() {
                    continue;
                }
                let mut p = root.clone();
                for seg in rd.split('/') {
                    p.push(seg);
                }
                let lp = p.join("input-lock.json");
                if lp.is_file() {
                    return Ok((0, read_lock_file(&lp)?));
                }
            }
        }
    }
    Err(err(
        "NF-FPR-023",
        format!("生产单 {order_id} 还没有输入指纹锁（既无 input-locks head，也无该单 run 的 input-lock.json）"),
    ))
}
