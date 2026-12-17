//! V6-20 离线包源：nf-package-source/1 只读源视图、nf-package-install/1 本地安装库与审计。
//!
//! 口径：本地 folder/zip/installed 源只读；包清单 nf-package-manifest/1 自描述 files/tree/digest/signature；
//! 签名复用 evidence::verify_payload（Ed25519）+ nf-trust-root/1 pin/吊销/状态语义（不造新密码学）；
//! 安装/升级/卸载显式 confirm，写 <root>/packages/{installed,store,audit}，不碰旧单/旧锁/源；
//! 卸载只删该安装记录与它自己的 store 文件；导数视图 <root>/packages/local_repo 供 V6-14/17 消费。

use crate::canonical::{canonical_bytes, digest_value, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::evidence::verify_payload;
use crate::ops::{opt_bool, opt_str};
use crate::schema::{first_issue_text, validate};
use crate::zipsec;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, File, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

const SRC_VALUE: &str = "nf-package-source/1";
const INSTALL_VALUE: &str = "nf-package-install/1";
const DETAIL_VALUE: &str = "nf-package-detail/1";
const LIST_VALUE: &str = "nf-package-installed-list/1";
const VERIFY_VALUE: &str = "nf-package-verify/1";
const OP_VALUE: &str = "nf-package-operation/1";
const AUDIT_VALUE: &str = "nf-package-audit/1";
const AUDIT_LIST_VALUE: &str = "nf-package-audit-list/1";
const MANIFEST_FILE: &str = "nf-package.json";
const PACKAGES_DIR: &str = "packages";
const ZERO64: &str = "0000000000000000000000000000000000000000000000000000000000000000";
const LOCK_ADVISORY: &str = "旧单与旧锁不变；需显式换锁（nf lock change）后新单才用新版";

fn err(code: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg)
}

fn is_hex64(x: &str) -> bool {
    x.len() == 64 && x.bytes().all(|b| b.is_ascii_digit() || (b >= 97 && b <= 102))
}

fn s<'a>(v: &'a Value, k: &str) -> Option<&'a str> {
    v.get(k).and_then(Value::as_str)
}

fn canon_sha(v: &Value) -> String {
    match digest_value(v) {
        Ok(d) => d,
        Err(_) => sha256_hex(&canonical_bytes(v).unwrap_or_default()),
    }
}

fn without_key(v: &Value, key: &str) -> Value {
    let mut out = v.clone();
    if let Some(m) = out.as_object_mut() {
        m.remove(key);
    }
    out
}

fn now_iso() -> String {
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let days = (secs / 86400) as i64;
    let rem = secs % 86400;
    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y0 = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y0 + 1 } else { y0 };
    format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z",
        y, m, d, rem / 3600, (rem % 3600) / 60, rem % 60
    )
}

fn norm_slashes(x: &str) -> String {
    x.replace('\\', "/")
}

fn strip_unc(x: &str) -> String {
    if let Some(r) = x.strip_prefix("//?/UNC/") {
        format!("//{r}")
    } else if let Some(r) = x.strip_prefix("//?/") {
        r.to_string()
    } else {
        x.to_string()
    }
}

fn abs_location(p: &Path) -> String {
    match fs::canonicalize(p) {
        Ok(a) => strip_unc(&norm_slashes(&a.to_string_lossy())),
        Err(_) => norm_slashes(&p.to_string_lossy()),
    }
}

fn semver_parts(v: &str) -> Option<(u64, u64, u64)> {
    let mut it = v.split('.');
    let a = it.next()?.parse::<u64>().ok()?;
    let b = it.next()?.parse::<u64>().ok()?;
    let c = it.next()?.parse::<u64>().ok()?;
    if it.next().is_some() {
        return None;
    }
    Some((a, b, c))
}

fn semver_cmp(a: &str, b: &str) -> i32 {
    match (semver_parts(a), semver_parts(b)) {
        (Some(x), Some(y)) => {
            if x < y {
                -1
            } else if x > y {
                1
            } else {
                0
            }
        }
        _ => 0,
    }
}

fn issue(code: &str, path: &str, message: impl Into<String>, fix: &str) -> Value {
    json!({"code": code, "path": path, "message": message.into(), "fix": fix})
}

fn sig_obj(
    status: &str,
    signer: Option<&str>,
    fingerprint: Option<&str>,
    trust_digest: Option<&str>,
    reason: &str,
) -> Value {
    json!({
        "status": status,
        "signer": signer,
        "fingerprint": fingerprint,
        "trust_root_digest": trust_digest,
        "reason": reason
    })
}

fn issue_text(i: &Value) -> String {
    format!(
        "{} @ {}: {}",
        s(i, "code").unwrap_or("?"),
        s(i, "path").unwrap_or("$"),
        s(i, "message").unwrap_or("")
    )
}

fn ensure_schema(name: &str, v: &Value) -> Result<(), CoreError> {
    if let Some(i) = validate(name, v).first() {
        return Err(err(
            "NF-PKG-002",
            format!("{name} 自检失败：{} @ {}", i.message, i.path),
        ));
    }
    Ok(())
}

// ------------------------------------------------------------------ trust / signature

fn req_trust(req: &Value) -> Result<(Option<Value>, Option<String>), CoreError> {
    let mut trust: Option<Value> = None;
    if let Some(t) = req.get("trust") {
        if !t.is_null() {
            if !t.is_object() {
                return Err(err("NF-PKG-001", "trust 必须是 nf-trust-root/1 object"));
            }
            trust = Some(t.clone());
        }
    }
    if let Some(tp) = opt_str(req, "trust_path")? {
        if !tp.trim().is_empty() {
            let p = Path::new(tp);
            let bytes = fs::read(p)
                .map_err(|e| err("NF-PKG-018", format!("信任根文件不可读：{tp}（{e}）")))?;
            let v: Value = serde_json::from_slice(&bytes)
                .map_err(|e| err("NF-PKG-018", format!("信任根文件不是合法 JSON：{e}")))?;
            if !v.is_object() {
                return Err(err("NF-PKG-018", "信任根必须是 nf-trust-root/1 object"));
            }
            trust = Some(v);
        }
    }
    match trust {
        None => Ok((None, None)),
        Some(t) => {
            let issues = validate("nf-trust-root", &t);
            if let Some(i) = issues.first() {
                return Err(err(
                    "NF-PKG-018",
                    format!("信任根未过 nf-trust-root/1：{} @ {}", i.message, i.path),
                ));
            }
            let d = canon_sha(&t);
            Ok((Some(t), Some(d)))
        }
    }
}

/// 复算签名状态（不信任清单自报）：valid 签名 + 信任根 active/未吊销/公钥匹配 → verified。
fn eval_signature(manifest: &Value, trust: Option<&Value>) -> Value {
    eval_signature_pre(manifest, trust, None, None)
}

/// 与 eval_signature 同语义；可传已算好的 payload canonical 字节与 trust digest（批量扫描省重复 canonical）。
fn eval_signature_pre(
    manifest: &Value,
    trust: Option<&Value>,
    trust_digest: Option<&str>,
    payload_in: Option<&[u8]>,
) -> Value {
    let Some(sig) = manifest.get("signature").filter(|x| x.is_object()) else {
        return sig_obj("unknown", None, None, None, "unsigned");
    };
    let fp = sig.get("key_fingerprint").and_then(Value::as_str);
    let payload_owned: Vec<u8>;
    let payload: &[u8] = match payload_in {
        Some(p) => p,
        None => match canonical_bytes(&without_key(manifest, "signature")) {
            Ok(b) => {
                payload_owned = b;
                &payload_owned
            }
            Err(e) => return sig_obj("invalid", None, fp, None, &format!("canonical: {}", e.message)),
        },
    };
    if let Err(e) = verify_payload(sig, payload) {
        return sig_obj("invalid", None, fp, None, &format!("bad_signature: {}", e.message));
    }
    let Some(trust) = trust else {
        return sig_obj("unknown", None, fp, None, "no_trust_root");
    };
    let tdig_owned: String;
    let tdig_s: Option<&str> = match trust_digest {
        Some(d) => Some(d),
        None => {
            tdig_owned = canon_sha(trust);
            Some(tdig_owned.as_str())
        }
    };
    let fp_s = fp.unwrap_or("");
    let revoked = trust
        .get("revoked")
        .and_then(Value::as_array)
        .map(|a| a.iter().any(|x| x.as_str() == Some(fp_s)))
        .unwrap_or(false);
    let root = trust.get("roots").and_then(Value::as_array).and_then(|a| {
        a.iter()
            .find(|r| r.get("fingerprint").and_then(Value::as_str) == Some(fp_s))
    });
    let signer = root.and_then(|r| r.get("id")).and_then(Value::as_str);
    if revoked {
        return sig_obj("revoked", signer, fp, tdig_s, "revoked");
    }
    let Some(root) = root else {
        return sig_obj("unknown", None, fp, tdig_s, "unknown_root");
    };
    let status = root.get("status").and_then(Value::as_str).unwrap_or("");
    if status == "revoked" {
        return sig_obj("revoked", signer, fp, tdig_s, "root_revoked");
    }
    if status != "active" {
        return sig_obj("unknown", signer, fp, tdig_s, "root_not_active");
    }
    let root_pk = root.get("public_key").and_then(Value::as_str).unwrap_or("");
    let sig_pk = sig.get("public_key").and_then(Value::as_str).unwrap_or("");
    if root_pk != sig_pk {
        return sig_obj("invalid", signer, fp, tdig_s, "public_key_mismatch");
    }
    sig_obj("verified", signer, fp, tdig_s, "")
}

// ------------------------------------------------------------------ candidate build

#[derive(Clone)]
struct Cand {
    id: String,
    kind: String,
    version: String,
    release_version: u64,
    source_path: String,
    src_kind: String,
    location: String,
    manifest: Value,
    actual: BTreeMap<String, Vec<u8>>,
    issues: Vec<Value>,
    digest: String,
    tree_digest: String,
    manifest_ok: bool,
    files_ok: bool,
    tree_ok: bool,
    valid: bool,
    signature: Value,
    origin: String,
    install_id: Option<String>,
}

fn build_cand(
    source_path: &str,
    manifest: Value,
    actual: BTreeMap<String, Vec<u8>>,
    trust: Option<&Value>,
    trust_digest: Option<&str>,
) -> Cand {
    let mut issues: Vec<Value> = Vec::new();
    let schema_issues = validate("nf-package-manifest", &manifest);
    for i in &schema_issues {
        issues.push(issue(
            "NF-PKG-002",
            &i.path,
            i.message.clone(),
            "修正 nf-package.json（见 app/schema/nf-package-manifest.schema.json）",
        ));
    }
    let files_arr: Vec<Value> = manifest
        .get("files")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let mut manifest_ok = schema_issues.is_empty();
    let mut files_ok = true;
    let mut tree_ok = true;
    // 排序/重复 + 路径安全
    let mut prev_path = String::new();
    let mut expected: BTreeMap<String, (String, u64)> = BTreeMap::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    for (idx, f) in files_arr.iter().enumerate() {
        let path = s(f, "path").unwrap_or("").to_string();
        if idx > 0 && path <= prev_path {
            manifest_ok = false;
            issues.push(issue(
                "NF-PKG-002",
                &format!("$.files[{idx}].path"),
                "files 必须按 path 严格升序且不重复",
                "按 path 码点升序排序 files 后重新签名",
            ));
        }
        prev_path = path.clone();
        if crate::fsutil::validate_rel_path(&path).is_err() || path == MANIFEST_FILE {
            files_ok = false;
            issues.push(issue(
                "NF-PKG-004",
                &format!("$.files[{idx}].path"),
                format!("包内文件路径不安全或占用了清单文件名：{path:?}"),
                "文件必须是包内 POSIX 相对路径且不得叫 nf-package.json",
            ));
        }
        if !seen.insert(path.clone()) {
            files_ok = false;
            issues.push(issue(
                "NF-PKG-005",
                &format!("$.files[{idx}].path"),
                format!("files 中路径重复：{path}"),
                "每文件只登记一次",
            ));
        }
        let sha = s(f, "sha256").unwrap_or("").to_string();
        let size = f.get("size").and_then(Value::as_u64).unwrap_or(u64::MAX);
        expected.insert(path, (sha, size));
    }
    let computed_tree = canon_sha(&Value::Array(files_arr.clone()));
    if !schema_issues.iter().any(|i| i.path.starts_with("$.files")) {
        // 清单声明的 tree_digest 必须等于对 files 的复算
        let declared_tree = s(&manifest, "tree_digest").unwrap_or("").to_string();
        if computed_tree != declared_tree {
            tree_ok = false;
            issues.push(issue(
                "NF-PKG-005",
                "$.tree_digest",
                "tree_digest 与 files 复算不一致（清单被改或 tree_digest 未按 files 计算）",
                "重算 tree_digest = sha256(canonical(files)) 并重新签名",
            ));
        }
        for (path, (sha, size)) in &expected {
            match actual.get(path) {
                None => {
                    files_ok = false;
                    issues.push(issue(
                        "NF-PKG-005",
                        &format!("$.files[{}]", path),
                        format!("清单登记的文件在包内缺失：{path}"),
                        "补齐缺失文件或重新生成清单",
                    ));
                }
                Some(bytes) => {
                    let got = sha256_hex(bytes);
                    if &got != sha || bytes.len() as u64 != *size {
                        files_ok = false;
                        issues.push(issue(
                            "NF-PKG-005",
                            &format!("$.files[{}]", path),
                            format!("文件内容与清单不符：{path}（sha256/size）"),
                            "包内容被改：不要安装；重新打包并重签",
                        ));
                    }
                }
            }
        }
        for path in actual.keys() {
            if !expected.contains_key(path) {
                files_ok = false;
                issues.push(issue(
                    "NF-PKG-005",
                    "$.files",
                    format!("包内有未登记的文件：{path}"),
                    "删除该文件或把它登记进 files 后重算 tree_digest/重签",
                ));
            }
        }
    } else {
        files_ok = false;
    }
    let payload = canonical_bytes(&without_key(&manifest, "signature")).unwrap_or_default();
    let digest = sha256_hex(&payload);
    let signature = eval_signature_pre(&manifest, trust, trust_digest, Some(&payload));
    let valid = manifest_ok && files_ok && tree_ok;
    Cand {
        id: s(&manifest, "id").unwrap_or("").to_string(),
        kind: s(&manifest, "kind").unwrap_or("").to_string(),
        version: s(&manifest, "version").unwrap_or("").to_string(),
        release_version: manifest
            .get("release_version")
            .and_then(Value::as_u64)
            .unwrap_or(0),
        source_path: source_path.to_string(),
        src_kind: String::new(),
        location: String::new(),
        manifest,
        actual,
        issues,
        digest,
        tree_digest: computed_tree,
        manifest_ok,
        files_ok,
        tree_ok,
        valid,
        signature,
        origin: "source".to_string(),
        install_id: None,
    }
}

fn is_listable(manifest: &Value) -> bool {
    let id = s(manifest, "id").unwrap_or("");
    let ver = s(manifest, "version").unwrap_or("");
    let kind = s(manifest, "kind").unwrap_or("");
    let rv = manifest.get("release_version").and_then(Value::as_u64).unwrap_or(0);
    let created = s(manifest, "created_at").unwrap_or("");
    let files_len = manifest.get("files").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
    let tree = s(manifest, "tree_digest").unwrap_or("");
    semver_parts(ver).is_some()
        && !id.is_empty()
        && id
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
        && (kind == "domain-pack" || kind == "template")
        && rv >= 1
        && !created.is_empty()
        && files_len >= 1
        && is_hex64(tree)
}

struct Scan {
    kind: String,
    location: String,
    cands: Vec<Cand>,
    invalid: Vec<Value>,
    /// 全量清单身份（id/kind/version/digest/tree_digest/source_path）；source_digest 的覆盖范围。
    /// 过滤扫描（只构建匹配候选）时仍收集全部身份，保证 source_digest 与全量 list 一致。
    identities: Vec<Value>,
}

fn ident_of(manifest: &Value, source_path: &str) -> Value {
    let payload = canonical_bytes(&without_key(manifest, "signature")).unwrap_or_default();
    json!({
        "id": s(manifest, "id").unwrap_or(""),
        "kind": s(manifest, "kind").unwrap_or(""),
        "version": s(manifest, "version").unwrap_or(""),
        "digest": sha256_hex(&payload),
        "tree_digest": s(manifest, "tree_digest").unwrap_or(""),
        "source_path": source_path
    })
}

fn ident_of_cand(c: &Cand) -> Value {
    json!({
        "id": c.id, "kind": c.kind, "version": c.version, "digest": c.digest,
        "tree_digest": c.tree_digest, "source_path": c.source_path
    })
}

fn dir_prefix(manifest_rel: &str) -> String {
    if manifest_rel == MANIFEST_FILE {
        String::new()
    } else {
        manifest_rel
            .strip_suffix(&format!("/{MANIFEST_FILE}"))
            .unwrap_or("")
            .to_string()
    }
}

fn nested_dirs(all_dirs: &[String], own: &str) -> Vec<String> {
    all_dirs
        .iter()
        .filter(|d| *d != own && (own.is_empty() && !d.is_empty() || d.starts_with(&format!("{own}/"))))
        .cloned()
        .collect()
}

/// 本地 folder 源用的轻量遍历：拒绝 symlink/junction/特殊文件/不安全路径，按相对路径排序。
/// 与 fsutil::walk_files 同类安全口径，但不做硬链 nlink 检查（源只读、不写回；硬链不是逃逸）。
fn walk_source_files(root: &Path) -> Result<Vec<(String, PathBuf)>, CoreError> {
    let md = fs::symlink_metadata(root)
        .map_err(|e| err("NF-PKG-003", format!("读取源目录失败：{e}")))?;
    if crate::fsutil::is_link_like(&md) {
        return Err(err("NF-PKG-004", format!("源目录是符号链接/联接：{}", root.display())));
    }
    if !md.is_dir() {
        return Err(err("NF-PKG-003", format!("不是目录：{}", root.display())));
    }
    let mut out: Vec<(String, PathBuf)> = Vec::new();
    let mut stack: Vec<(PathBuf, String)> = vec![(root.to_path_buf(), String::new())];
    while let Some((dir, prefix)) = stack.pop() {
        let rd = fs::read_dir(&dir).map_err(|e| err("NF-PKG-003", format!("列目录失败：{e}")))?;
        let mut children: Vec<(String, PathBuf, std::fs::FileType)> = Vec::new();
        for ent in rd {
            let ent = ent.map_err(|e| err("NF-PKG-003", format!("列目录失败：{e}")))?;
            let ft = ent.file_type().map_err(|e| err("NF-PKG-003", format!("读取源条目类型失败：{e}")))?;
            children.push((ent.file_name().to_string_lossy().to_string(), ent.path(), ft));
        }
        children.sort_by(|a, b| a.0.cmp(&b.0));
        for (name, p, ft) in children {
            if ft.is_symlink() {
                return Err(err("NF-PKG-004", format!("源内含符号链接/目录联接，拒绝：{name}")));
            }
            let rel = if prefix.is_empty() { name.clone() } else { format!("{prefix}/{name}") };
            if ft.is_dir() {
                // 目录再核一次（联接/reparse point 以 symlink_metadata 为准）
                let md = fs::symlink_metadata(&p)
                    .map_err(|e| err("NF-PKG-003", format!("读取源目录元数据失败：{e}")))?;
                if crate::fsutil::is_link_like(&md) {
                    return Err(err("NF-PKG-004", format!("源内含符号链接/目录联接，拒绝：{name}")));
                }
                stack.push((p, rel));
            } else if ft.is_file() {
                crate::fsutil::validate_rel_path(&rel)
                    .map_err(|e| err("NF-PKG-004", format!("源内路径不安全：{}", e.message)))?;
                out.push((rel, p));
            } else {
                return Err(err("NF-PKG-004", format!("源内含特殊文件，拒绝：{rel}")));
            }
        }
    }
    out.sort_by(|a, b| a.0.cmp(&b.0));
    Ok(out)
}

fn scan_folder(
    path: &Path,
    trust: Option<&Value>,
    want: Option<(&str, Option<&str>)>,
) -> Result<Scan, CoreError> {
    let tdig = trust.map(canon_sha);
    if !path.is_dir() {
        return Err(err(
            "NF-PKG-003",
            format!("本地 folder 源不存在或不是目录：{}", path.display()),
        ));
    }
    let entries = walk_source_files(path)?;
    let manifest_entries: Vec<&(String, PathBuf)> = entries
        .iter()
        .filter(|e| e.0 == MANIFEST_FILE || e.0.ends_with(&format!("/{MANIFEST_FILE}")))
        .collect();
    let all_dirs: Vec<String> = manifest_entries.iter().map(|e| dir_prefix(&e.0)).collect();
    let mut cands: Vec<Cand> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let mut identities: Vec<Value> = Vec::new();
    for (mi, me) in manifest_entries.iter().enumerate() {
        let dir = &all_dirs[mi];
        let disp = if dir.is_empty() { ".".to_string() } else { dir.clone() };
        let bytes = fs::read(&me.1)
            .map_err(|e| err("NF-PKG-003", format!("读取清单失败：{}（{e}）", me.0)))?;
        let manifest: Value = match serde_json::from_slice(&bytes) {
            Ok(v) => v,
            Err(e) => {
                invalid.push(json!({"source_path": disp, "message": format!("清单不是合法 JSON：{e}")}));
                continue;
            }
        };
        if !manifest.is_object() || !is_listable(&manifest) {
            invalid.push(json!({"source_path": disp, "message": "nf-package.json 缺合法 id/kind/version（不能从文件名猜包信息）"}));
            continue;
        }
        identities.push(ident_of(&manifest, &disp));
        if let Some((wand, wver)) = want {
            let mid = s(&manifest, "id").unwrap_or("");
            let mver = s(&manifest, "version").unwrap_or("");
            if mid != wand || wver.map(|v| v != mver).unwrap_or(false) {
                continue;
            }
        }
        let nested = nested_dirs(&all_dirs, dir);
        let mut actual: BTreeMap<String, Vec<u8>> = BTreeMap::new();
        for e in &entries {
            let rel_in_pkg = if dir.is_empty() {
                Some(e.0.as_str())
            } else if let Some(r) = e.0.strip_prefix(&format!("{dir}/")) {
                Some(r)
            } else {
                None
            };
            let Some(rel_in_pkg) = rel_in_pkg else { continue };
            if rel_in_pkg == MANIFEST_FILE {
                continue;
            }
            if nested.iter().any(|nd| e.0.starts_with(&format!("{nd}/"))) {
                continue;
            }
            let b = fs::read(&e.1)
                .map_err(|err2| err("NF-PKG-003", format!("读取包文件失败：{}（{err2}）", e.0)))?;
            actual.insert(rel_in_pkg.to_string(), b);
        }
        let mut c = build_cand(&disp, manifest, actual, trust, tdig.as_deref());
        c.src_kind = "folder".to_string();
        c.location = abs_location(path);
        if !nested.is_empty() {
            c.manifest_ok = false;
            c.valid = false;
            c.issues.push(issue(
                "NF-PKG-002",
                "$.files",
                format!("包目录内嵌套了另一个包：{}", nested.join(",")),
                "一个包目录里不要再放 nf-package.json",
            ));
        }
        cands.push(c);
    }
    cands.sort_by(|a, b| {
        (&a.id, &a.version, &a.digest, &a.source_path).cmp(&(&b.id, &b.version, &b.digest, &b.source_path))
    });
    identities.sort_by(|a, b| {
        (s(a, "id").unwrap_or(""), s(a, "version").unwrap_or(""), s(a, "digest").unwrap_or(""), s(a, "source_path").unwrap_or(""))
            .cmp(&(s(b, "id").unwrap_or(""), s(b, "version").unwrap_or(""), s(b, "digest").unwrap_or(""), s(b, "source_path").unwrap_or("")))
    });
    Ok(Scan {
        kind: "folder".to_string(),
        location: abs_location(path),
        cands,
        invalid,
        identities,
    })
}

fn scan_zip(
    path: &Path,
    trust: Option<&Value>,
    want: Option<(&str, Option<&str>)>,
) -> Result<Scan, CoreError> {
    let tdig = trust.map(canon_sha);
    if !path.is_file() {
        return Err(err(
            "NF-PKG-003",
            format!("本地 zip 源不存在或不是文件：{}", path.display()),
        ));
    }
    let entries = zipsec::read_zip(path).map_err(|e| {
        err(
            "NF-PKG-004",
            format!("zip 源路径不安全或不可解析（zip slip/symlink/bomb/重名）：{}", e.message),
        )
    })?;
    let manifest_names: Vec<String> = entries
        .iter()
        .filter(|e| e.name == MANIFEST_FILE || e.name.ends_with(&format!("/{MANIFEST_FILE}")))
        .map(|e| e.name.clone())
        .collect();
    let all_dirs: Vec<String> = manifest_names.iter().map(|n| dir_prefix(n)).collect();
    let mut cands: Vec<Cand> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let mut identities: Vec<Value> = Vec::new();
    for (mi, mname) in manifest_names.iter().enumerate() {
        let dir = &all_dirs[mi];
        let disp = if dir.is_empty() { ".".to_string() } else { dir.clone() };
        let mbytes = entries
            .iter()
            .find(|e| e.name == *mname)
            .map(|e| e.data.clone())
            .unwrap_or_default();
        let manifest: Value = match serde_json::from_slice(&mbytes) {
            Ok(v) => v,
            Err(e) => {
                invalid.push(json!({"source_path": disp, "message": format!("zip 内清单不是合法 JSON：{e}")}));
                continue;
            }
        };
        if !manifest.is_object() || !is_listable(&manifest) {
            invalid.push(json!({"source_path": disp, "message": "zip 内 nf-package.json 缺合法 id/kind/version"}));
            continue;
        }
        identities.push(ident_of(&manifest, &disp));
        if let Some((wand, wver)) = want {
            let mid = s(&manifest, "id").unwrap_or("");
            let mver = s(&manifest, "version").unwrap_or("");
            if mid != wand || wver.map(|v| v != mver).unwrap_or(false) {
                continue;
            }
        }
        let nested = nested_dirs(&all_dirs, dir);
        let mut actual: BTreeMap<String, Vec<u8>> = BTreeMap::new();
        for e in &entries {
            let rel_in_pkg = if dir.is_empty() {
                Some(e.name.as_str())
            } else if let Some(r) = e.name.strip_prefix(&format!("{dir}/")) {
                Some(r)
            } else {
                None
            };
            let Some(rel_in_pkg) = rel_in_pkg else { continue };
            if rel_in_pkg == MANIFEST_FILE {
                continue;
            }
            if nested.iter().any(|nd| {
                if dir.is_empty() {
                    e.name.starts_with(&format!("{nd}/"))
                } else {
                    e.name.starts_with(&format!("{nd}/"))
                }
            }) {
                continue;
            }
            actual.insert(rel_in_pkg.to_string(), e.data.clone());
        }
        let mut c = build_cand(&disp, manifest, actual, trust, tdig.as_deref());
        c.src_kind = "zip".to_string();
        c.location = abs_location(path);
        if !nested.is_empty() {
            c.manifest_ok = false;
            c.valid = false;
            c.issues.push(issue(
                "NF-PKG-002",
                "$.files",
                format!("zip 包目录内嵌套了另一个包：{}", nested.join(",")),
                "一个包目录里不要再放 nf-package.json",
            ));
        }
        cands.push(c);
    }
    cands.sort_by(|a, b| {
        (&a.id, &a.version, &a.digest, &a.source_path).cmp(&(&b.id, &b.version, &b.digest, &b.source_path))
    });
    identities.sort_by(|a, b| {
        (s(a, "id").unwrap_or(""), s(a, "version").unwrap_or(""), s(a, "digest").unwrap_or(""), s(a, "source_path").unwrap_or(""))
            .cmp(&(s(b, "id").unwrap_or(""), s(b, "version").unwrap_or(""), s(b, "digest").unwrap_or(""), s(b, "source_path").unwrap_or("")))
    });
    Ok(Scan {
        kind: "zip".to_string(),
        location: abs_location(path),
        cands,
        invalid,
        identities,
    })
}

fn reject_url(source: &str) -> Result<(), CoreError> {
    let low = source.to_ascii_lowercase();
    if low.starts_with("http://")
        || low.starts_with("https://")
        || low.starts_with("ftp://")
        || low.starts_with("file://")
        || source.contains("://")
    {
        return Err(err(
            "NF-PKG-001",
            format!("不支持 URL/远端源：{source}（离线包源只读本地 folder/zip/installed）"),
        ));
    }
    Ok(())
}

fn scan_local_source(
    source: &str,
    trust: Option<&Value>,
    want: Option<(&str, Option<&str>)>,
) -> Result<Scan, CoreError> {
    reject_url(source)?;
    let p = Path::new(source);
    let low = source.to_ascii_lowercase();
    if low.ends_with(".zip") {
        scan_zip(p, trust, want)
    } else if p.is_dir() {
        scan_folder(p, trust, want)
    } else if p.is_file() {
        // 按内容嗅探 zip 头（避免只有扩展名才算 zip）
        let head = fs::read(p).map(|b| b.len() >= 4 && &b[0..2] == b"PK").unwrap_or(false);
        if head {
            scan_zip(p, trust, want)
        } else {
            Err(err(
                "NF-PKG-003",
                format!("本地源不是 folder 或 zip：{}", p.display()),
            ))
        }
    } else {
        Err(err(
            "NF-PKG-003",
            format!("本地源不存在或不可读：{}", source),
        ))
    }
}

// ------------------------------------------------------------------ installed records

fn packages_dir(root: &Path) -> PathBuf {
    root.join(PACKAGES_DIR)
}
fn installed_dir(root: &Path) -> PathBuf {
    packages_dir(root).join("installed")
}
fn store_dir(root: &Path) -> PathBuf {
    packages_dir(root).join("store")
}
fn audit_dir(root: &Path) -> PathBuf {
    packages_dir(root).join("audit")
}
fn staging_dir(root: &Path) -> PathBuf {
    packages_dir(root).join("staging")
}

fn load_records(root: &Path) -> Result<Vec<Value>, CoreError> {
    let dir = installed_dir(root);
    let mut out: Vec<Value> = Vec::new();
    if !dir.is_dir() {
        return Ok(out);
    }
    let rd = fs::read_dir(&dir).map_err(|e| err("NF-PKG-015", format!("读取安装记录目录失败：{e}")))?;
    for ent in rd {
        let ent = ent.map_err(|e| err("NF-PKG-015", format!("读取安装记录失败：{e}")))?;
        let p = ent.path();
        if p.extension().and_then(|x| x.to_str()) != Some("json") {
            continue;
        }
        let name = p.file_name().and_then(|x| x.to_str()).unwrap_or("?").to_string();
        let bytes = fs::read(&p).map_err(|e| err("NF-PKG-015", format!("安装记录不可读：{name}（{e}）")))?;
        let v: Value = serde_json::from_slice(&bytes)
            .map_err(|e| err("NF-PKG-015", format!("安装记录不是合法 JSON：{name}（{e}）")))?;
        if let Some(i) = validate("nf-package-install", &v).first() {
            return Err(err(
                "NF-PKG-015",
                format!("安装记录未过 nf-package-install/1：{name}：{} @ {}", i.message, i.path),
            ));
        }
        out.push(v);
    }
    out.sort_by(|a, b| {
        (s(a, "id").unwrap_or(""), s(b, "id").unwrap_or("")).cmp(&(s(b, "id").unwrap_or(""), s(a, "id").unwrap_or("")))
    });
    // stable deterministic: sort by install id
    out.sort_by(|a, b| s(a, "id").unwrap_or("").cmp(s(b, "id").unwrap_or("")));
    Ok(out)
}

fn load_audits(root: &Path) -> Result<Vec<Value>, CoreError> {
    let dir = audit_dir(root);
    let mut out: Vec<Value> = Vec::new();
    if !dir.is_dir() {
        return Ok(out);
    }
    let rd = fs::read_dir(&dir).map_err(|e| err("NF-PKG-015", format!("读取审计目录失败：{e}")))?;
    for ent in rd {
        let ent = ent.map_err(|e| err("NF-PKG-015", format!("读取审计目录失败：{e}")))?;
        let p = ent.path();
        if p.extension().and_then(|x| x.to_str()) != Some("json") {
            continue;
        }
        let name = p.file_name().and_then(|x| x.to_str()).unwrap_or("?").to_string();
        let bytes = fs::read(&p).map_err(|e| err("NF-PKG-015", format!("审计记录不可读：{name}（{e}）")))?;
        let v: Value = serde_json::from_slice(&bytes)
            .map_err(|e| err("NF-PKG-015", format!("审计记录不是合法 JSON：{name}（{e}）")))?;
        if let Some(i) = validate("nf-package-audit", &v).first() {
            return Err(err(
                "NF-PKG-015",
                format!("审计记录未过 nf-package-audit/1：{name}：{} @ {}", i.message, i.path),
            ));
        }
        out.push(v);
    }
    out.sort_by(|a, b| {
        (s(a, "at").unwrap_or(""), s(a, "event_digest").unwrap_or(""))
            .cmp(&(s(b, "at").unwrap_or(""), s(b, "event_digest").unwrap_or("")))
    });
    Ok(out)
}

fn active_record<'a>(records: &'a [Value], id: &str) -> Option<&'a Value> {
    records.iter().find(|r| {
        r.pointer("/package/id").and_then(Value::as_str) == Some(id)
            && r.pointer("/installed/state").and_then(Value::as_str) == Some("installed")
    })
}

fn installed_versions(records: &[Value], id: &str) -> Vec<String> {
    let mut v: Vec<String> = records
        .iter()
        .filter(|r| r.pointer("/package/id").and_then(Value::as_str) == Some(id))
        .filter_map(|r| r.pointer("/package/version").and_then(Value::as_str).map(str::to_string))
        .collect();
    v.sort();
    v.dedup();
    v
}

fn upgrade_available(records: &[Value], id: &str, version: &str) -> bool {
    active_record(records, id)
        .and_then(|r| r.pointer("/package/version").and_then(Value::as_str))
        .map(|cur| semver_cmp(version, cur) > 0)
        .unwrap_or(false)
}

/// 读取已装 store 文件（walk_files 拒绝链接/硬链/设备，保持安全口径）。
fn read_store_files(root: &Path, rel_path: &str) -> Result<BTreeMap<String, Vec<u8>>, CoreError> {
    if crate::fsutil::validate_rel_path(rel_path).is_err() {
        return Err(err("NF-PKG-015", format!("已装内容路径非法：{rel_path}")));
    }
    let mut dir = root.to_path_buf();
    for seg in rel_path.split('/') {
        dir.push(seg);
    }
    if !dir.is_dir() {
        return Err(err("NF-PKG-015", format!("已装内容目录缺失：{rel_path}")));
    }
    let entries = crate::fsutil::walk_files(&dir)
        .map_err(|e| err("NF-PKG-015", format!("已装内容不可读/不安全：{}", e.message)))?;
    let mut out = BTreeMap::new();
    for e in entries {
        let b = fs::read(&e.abs)
            .map_err(|ee| err("NF-PKG-015", format!("读取已装文件失败：{}（{ee}）", e.rel)))?;
        out.insert(e.rel, b);
    }
    Ok(out)
}

fn install_id_of(id: &str, version: &str, digest: &str) -> String {
    let seed = json!({"schema": "nf-package-install-id/1", "id": id, "version": version, "digest": digest});
    format!("pki_{}", &canon_sha(&seed)[..16])
}

fn install_digest_of(record: &Value) -> String {
    let mut v = record.clone();
    if let Some(m) = v.as_object_mut() {
        m.remove("install_digest");
    }
    if let Some(inst) = v.get_mut("installed").and_then(Value::as_object_mut) {
        inst.remove("at");
    }
    canon_sha(&v)
}

fn audit_digest_of(event: &Value) -> String {
    canon_sha(&without_key(event, "event_digest"))
}

// ------------------------------------------------------------------ source views

fn source_digest_of(packages: &[Value]) -> String {
    let rows: Vec<Value> = packages
        .iter()
        .map(|p| {
            json!({
                "id": p.get("id"), "kind": p.get("kind"), "version": p.get("version"),
                "digest": p.get("digest"), "tree_digest": p.get("tree_digest"),
                "source_path": p.get("source_path")
            })
        })
        .collect();
    canon_sha(&Value::Array(rows))
}

fn package_entry(c: &Cand, records: Option<&[Value]>) -> Value {
    let (vers, upg) = match records {
        Some(recs) => (
            installed_versions(recs, &c.id),
            upgrade_available(recs, &c.id, &c.version),
        ),
        None => (Vec::<String>::new(), false),
    };
    let sig_status = s(&c.signature, "status").unwrap_or("unknown");
    json!({
        "id": c.id, "kind": c.kind, "version": c.version,
        "digest": c.digest, "tree_digest": c.tree_digest,
        "source_path": c.source_path, "release_version": c.release_version,
        "title": s(&c.manifest, "title").unwrap_or(""),
        "license": s(&c.manifest, "license").unwrap_or(""),
        "requires": c.manifest.get("requires").cloned().unwrap_or(json!([])),
        "valid": c.valid, "installable": c.valid && sig_status == "verified",
        "issues": c.issues, "signature": c.signature,
        "origin": c.origin, "install_id": c.install_id,
        "installed_versions": vers, "upgrade_available": upg
    })
}

fn source_view(scan: &Scan, trust_digest: Option<&str>, records: Option<&[Value]>) -> Value {
    let packages: Vec<Value> = scan
        .cands
        .iter()
        .map(|c| package_entry(c, records))
        .collect();
    let sd = source_digest_of(&scan.identities);
    json!({
        "schema": SRC_VALUE,
        "source": {"kind": scan.kind, "location": scan.location, "digest": sd, "trust_root_digest": trust_digest},
        "packages": packages,
        "invalid": scan.invalid,
        "generated_at": now_iso(),
        "source_digest": sd
    })
}

// ------------------------------------------------------------------ installed source / v6-17 view

fn v617_installed_entries(root: &Path, trust: Option<&Value>) -> (Vec<Cand>, Vec<Value>) {
    let mut cands: Vec<Cand> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let installed = root.join("domain_packs").join("installed");
    let catalog_path = root.join("domain_packs").join("catalog.json");
    let catalog: Option<Value> = fs::read(&catalog_path)
        .ok()
        .and_then(|b| serde_json::from_slice(&b).ok());
    let entries: Vec<Value> = catalog
        .as_ref()
        .and_then(|c| c.get("entries"))
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    if !installed.is_dir() {
        return (cands, invalid);
    }
    let mut dirs: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(&installed) {
        for ent in rd.flatten() {
            let p = ent.path();
            if p.is_dir() {
                if let Some(name) = p.file_name().and_then(|x| x.to_str()) {
                    dirs.push(name.to_string());
                }
            }
        }
    }
    dirs.sort();
    for name in dirs {
        let Some(entry) = entries
            .iter()
            .find(|e| s(e, "pack_id") == Some(name.as_str()))
        else {
            invalid.push(json!({
                "source_path": format!("domain_packs/installed/{name}"),
                "message": "V6-17 已装域包没有 domain_packs/catalog.json 登记（不猜版本，跳过）"
            }));
            continue;
        };
        let Some(version) = s(entry, "version").filter(|v| semver_parts(v).is_some()) else {
            invalid.push(json!({
                "source_path": format!("domain_packs/installed/{name}"),
                "message": "V6-17 catalog entry 缺合法 version（不猜版本）"
            }));
            continue;
        };
        let cat_files = entry.get("files").and_then(Value::as_array).cloned().unwrap_or_default();
        let mut manifest_files: Vec<Value> = Vec::new();
        let mut actual: BTreeMap<String, Vec<u8>> = BTreeMap::new();
        for f in &cat_files {
            let path = s(f, "path").unwrap_or("").to_string();
            let d = s(f, "digest").unwrap_or("").to_string();
            if crate::fsutil::validate_rel_path(&path).is_err() {
                actual.clear();
                break;
            }
            let abs = installed.join(&name).join(path.replace('/', std::path::MAIN_SEPARATOR_STR));
            let bytes = fs::read(&abs).unwrap_or_default();
            let sz = bytes.len() as u64;
            manifest_files.push(json!({"path": path, "sha256": d, "size": sz}));
            if !bytes.is_empty() || (abs.is_file() && sz == 0) {
                actual.insert(path, bytes);
            }
        }
        manifest_files.sort_by(|a, b| s(a, "path").unwrap_or("").cmp(s(b, "path").unwrap_or("")));
        let tree = canon_sha(&Value::Array(manifest_files.clone()));
        let manifest = json!({
            "schema": "nf-package-manifest/1",
            "id": name, "kind": "domain-pack", "version": version,
            "release_version": 1, "title": s(entry, "title").unwrap_or(""), "license": "未声明",
            "created_at": s(entry, "installed_at").unwrap_or(""),
            "files": manifest_files, "tree_digest": tree,
            "requires": []
        });
        let mut c = build_cand(
            &format!("domain_packs/installed/{name}"),
            manifest,
            actual,
            None,
            None,
        );
        c.src_kind = "installed".to_string();
        c.location = abs_location(root);
        c.origin = "v6-17".to_string();
        c.install_id = None;
        // 没有签名清单：显式 unknown（不冒充 verified）
        c.signature = sig_obj("unknown", None, None, None, "v6_17_unsigned");
        let _ = trust;
        cands.push(c);
    }
    (cands, invalid)
}

/// installed 源：V6-20 安装记录（读 store 重算）+ V6-17 已装域包（catalog 登记）。
fn installed_scan(root: &Path, trust: Option<&Value>) -> Result<Scan, CoreError> {
    let tdig = trust.map(canon_sha);
    let records = load_records(root)?;
    let mut cands: Vec<Cand> = Vec::new();
    for r in &records {
        let rel = r
            .pointer("/installed/path")
            .and_then(Value::as_str)
            .unwrap_or("");
        let manifest = r.get("manifest").cloned().unwrap_or(Value::Null);
        let actual = match read_store_files(root, rel) {
            Ok(a) => a,
            Err(_) => BTreeMap::new(),
        };
        let mut c = build_cand(rel, manifest, actual, trust, tdig.as_deref());
        c.src_kind = "installed".to_string();
        c.location = abs_location(root);
        c.origin = "v6-20".to_string();
        c.install_id = s(r, "id").map(str::to_string);
        if c.valid && c.manifest.get("schema").and_then(Value::as_str) != Some("nf-package-manifest/1") {
            c.valid = false;
        }
        // 安装记录里的 digest 必须与 manifest 复算一致
        let recdig = r.pointer("/package/digest").and_then(Value::as_str).unwrap_or("");
        if c.digest != recdig {
            c.valid = false;
            c.manifest_ok = false;
            c.issues.push(issue(
                "NF-PKG-015",
                "$.package.digest",
                "安装记录的 package.digest 与 manifest 复算不一致",
                "安装记录损坏：重新安装该包",
            ));
        }
        cands.push(c);
    }
    let (mut v617, mut inv) = v617_installed_entries(root, trust);
    cands.append(&mut v617);
    cands.sort_by(|a, b| {
        (&a.id, &a.version, &a.digest, &a.source_path).cmp(&(&b.id, &b.version, &b.digest, &b.source_path))
    });
    let mut invalid = Vec::new();
    invalid.append(&mut inv);
    let identities: Vec<Value> = cands.iter().map(ident_of_cand).collect();
    Ok(Scan {
        kind: "installed".to_string(),
        location: abs_location(root),
        cands,
        invalid,
        identities,
    })
}

fn split_installed_source<'a>(source: &'a str, root_arg: Option<&'a str>) -> Option<&'a str> {
    if source == "installed" {
        return root_arg;
    }
    if let Some(rest) = source.strip_prefix("installed:") {
        return Some(rest);
    }
    if let Some(rest) = source.strip_prefix("installed/") {
        if !rest.is_empty() {
            return Some(rest);
        }
    }
    None
}

// ------------------------------------------------------------------ op: source list / show

fn require_root_exists(root: &Path) -> Result<(), CoreError> {
    if !root.is_dir() {
        return Err(err(
            "NF-PKG-003",
            format!("数据根不存在或不是目录：{}", root.display()),
        ));
    }
    Ok(())
}

fn req_root_str<'a>(req: &'a Value) -> Result<&'a str, CoreError> {
    match req.get("root") {
        Some(Value::String(x)) if !x.trim().is_empty() => Ok(x.as_str()),
        _ => Err(err("NF-PKG-001", "请求缺 root（string，指向数据根目录）")),
    }
}

pub fn package_source_list_op(req: &Value) -> OpOutcome {
    let (trust, tdig) = req_trust(req)?;
    let source = opt_str(req, "source")?
        .ok_or_else(|| err("NF-PKG-001", "package-source-list 需要 source（本地 folder/zip，或 installed[:<root>]）"))?;
    let root_arg = opt_str(req, "root")?.map(str::to_string);
    let (scan, records_owned, records_opt): (Scan, Option<Vec<Value>>, Option<&[Value]>) =
        if let Some(inst_root) = split_installed_source(source, root_arg.as_deref()) {
            let root = Path::new(inst_root);
            require_root_exists(root)?;
            let scan = installed_scan(root, trust.as_ref())?;
            (scan, None, None)
        } else {
            let scan = scan_local_source(source, trust.as_ref(), None)?;
            match &root_arg {
                Some(r) if !r.trim().is_empty() => {
                    let root = Path::new(r);
                    if root.is_dir() {
                        let recs = load_records(root)?;
                        (scan, Some(recs), None)
                    } else {
                        (scan, None, None)
                    }
                }
                _ => (scan, None, None),
            }
        };
    let recs: Option<&[Value]> = records_opt.or(records_owned.as_deref());
    let out = source_view(&scan, tdig.as_deref(), recs);
    ensure_schema("nf-package-source", &out)?;
    Ok((0, out))
}

fn find_cands<'a>(cands: &'a [Cand], id: &str, version: Option<&str>) -> Vec<&'a Cand> {
    cands
        .iter()
        .filter(|c| c.id == id && version.map(|v| c.version == v).unwrap_or(true))
        .collect()
}

fn empty_sig() -> Value {
    sig_obj("unknown", None, None, None, "not_found")
}

fn cand_detail(c: &Cand, context: &str, source_digest: &str, trust_digest: Option<&str>, records: Option<&[Value]>) -> Value {
    let recs = records.unwrap_or(&[]);
    let vers = installed_versions(recs, &c.id);
    let upg = upgrade_available(recs, &c.id, &c.version);
    let sig_status = s(&c.signature, "status").unwrap_or("unknown");
    json!({
        "schema": DETAIL_VALUE,
        "found": true,
        "context": context,
        "package": {
            "id": c.id, "kind": c.kind, "version": c.version, "digest": c.digest,
            "tree_digest": c.tree_digest, "release_version": c.release_version,
            "title": s(&c.manifest, "title").unwrap_or(""),
            "license": s(&c.manifest, "license").unwrap_or(""),
            "created_at": s(&c.manifest, "created_at").unwrap_or(""),
            "requires": c.manifest.get("requires").cloned().unwrap_or(json!([]))
        },
        "source": {"kind": c.src_kind, "location": c.location, "digest": source_digest, "trust_root_digest": trust_digest},
        "source_path": c.source_path,
        "manifest": c.manifest,
        "files": c.manifest.get("files").cloned().unwrap_or(json!([])),
        "signature": c.signature,
        "valid": c.valid,
        "installable": c.valid && sig_status == "verified",
        "issues": c.issues,
        "installed_versions": vers,
        "upgrade_available": upg,
        "record": Value::Null
    })
}

fn not_found_detail(context: &str) -> Value {
    json!({
        "schema": DETAIL_VALUE, "found": false, "context": context,
        "package": Value::Null, "source": Value::Null, "source_path": Value::Null,
        "manifest": Value::Null, "files": [], "signature": empty_sig(),
        "valid": false, "installable": false, "issues": [],
        "installed_versions": [], "upgrade_available": false, "record": Value::Null
    })
}

pub fn package_source_show_op(req: &Value) -> OpOutcome {
    let (trust, tdig) = req_trust(req)?;
    let source = opt_str(req, "source")?
        .ok_or_else(|| err("NF-PKG-001", "package-source-show 需要 source"))?;
    let id = opt_str(req, "id")?.filter(|x| !x.is_empty())
        .ok_or_else(|| err("NF-PKG-001", "package-source-show 需要 id"))?;
    let version = opt_str(req, "version")?;
    let root_arg = opt_str(req, "root")?.map(str::to_string);
    let source_is_installed = split_installed_source(source, root_arg.as_deref()).is_some();
    let root_for_records: Option<PathBuf> = if source_is_installed {
        split_installed_source(source, root_arg.as_deref()).map(PathBuf::from)
    } else {
        root_arg.as_ref().filter(|r| Path::new(r).is_dir()).map(PathBuf::from)
    };
    let records: Vec<Value> = match &root_for_records {
        Some(r) => load_records(r)?,
        None => Vec::new(),
    };
    let (scan, view) = if let Some(inst_root) = split_installed_source(source, root_arg.as_deref()) {
        let root = Path::new(inst_root);
        require_root_exists(root)?;
        let scan = installed_scan(root, trust.as_ref())?;
        let v = source_view(&scan, tdig.as_deref(), Some(&records));
        (scan, v)
    } else {
        let scan = scan_local_source(source, trust.as_ref(), Some((id, version)))?;
        let v = source_view(&scan, tdig.as_deref(), Some(&records));
        (scan, v)
    };
    let sd = s(&view, "source_digest").unwrap_or(ZERO64).to_string();
    let hits = find_cands(&scan.cands, id, version);
    let ctx = if source_is_installed { "installed" } else { "candidate" };
    let out = match hits.len() {
        0 => not_found_detail(ctx),
        1 => cand_detail(hits[0], ctx, &sd, tdig.as_deref(), Some(&records)),
        _ => {
            // 多个同名版本且未指定 version：取最高版本（明确回显）
            let mut sorted: Vec<&&Cand> = hits.iter().collect();
            sorted.sort_by(|a, b| semver_cmp(&b.version, &a.version).cmp(&0));
            cand_detail(sorted[0], ctx, &sd, tdig.as_deref(), Some(&records))
        }
    };
    ensure_schema("nf-package-detail", &out)?;
    Ok((0, out))
}

// ------------------------------------------------------------------ installed list / show

fn record_signature(record: &Value) -> Value {
    let sig = record.get("signature").cloned().unwrap_or(Value::Null);
    json!({
        "status": s(&sig, "status").unwrap_or("unknown"),
        "signer": sig.get("signer").cloned().unwrap_or(Value::Null),
        "fingerprint": sig.get("fingerprint").cloned().unwrap_or(Value::Null),
        "trust_root_digest": sig.get("trust_root_digest").cloned().unwrap_or(Value::Null),
        "reason": s(&sig, "reason").filter(|x| !x.is_empty()).unwrap_or("recorded_at_install")
    })
}

fn record_list_entry(_root: &Path, r: &Value, trust: Option<&Value>, upg_ids: &BTreeSet<String>) -> Value {
    let sig = match trust {
        Some(t) => match r.get("manifest") {
            Some(m) => eval_signature(m, Some(t)),
            None => record_signature(r),
        },
        None => record_signature(r),
    };
    let id = r.pointer("/package/id").and_then(Value::as_str).unwrap_or("");
    json!({
        "install_id": s(r, "id"),
        "id": id,
        "kind": r.pointer("/package/kind").and_then(Value::as_str).unwrap_or(""),
        "version": r.pointer("/package/version").and_then(Value::as_str).unwrap_or(""),
        "release_version": r.pointer("/package/release_version").and_then(Value::as_u64).unwrap_or(0),
        "digest": r.pointer("/package/digest").and_then(Value::as_str).unwrap_or(""),
        "tree_digest": r.pointer("/package/tree_digest").and_then(Value::as_str).unwrap_or(""),
        "state": r.pointer("/installed/state").and_then(Value::as_str).unwrap_or(""),
        "installed_at": r.pointer("/installed/at").and_then(Value::as_str).unwrap_or(""),
        "by": r.pointer("/installed/by").and_then(Value::as_str).unwrap_or(""),
        "path": r.pointer("/installed/path").and_then(Value::as_str).unwrap_or(""),
        "source": r.get("source").cloned().unwrap_or(Value::Null),
        "signature": sig,
        "requires": r.get("requires").cloned().unwrap_or(json!([])),
        "origin": "v6-20",
        "managed": true,
        "install_digest": s(r, "install_digest"),
        "upgrade_available": upg_ids.contains(id)
    })
}

fn external_entries(root: &Path, records: &[Value]) -> (Vec<Value>, Vec<Value>) {
    let mut out: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let installed = root.join("domain_packs").join("installed");
    if !installed.is_dir() {
        return (out, invalid);
    }
    let catalog: Option<Value> = fs::read(root.join("domain_packs").join("catalog.json"))
        .ok()
        .and_then(|b| serde_json::from_slice(&b).ok());
    let entries: Vec<Value> = catalog
        .as_ref()
        .and_then(|c| c.get("entries"))
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let managed_ids: BTreeSet<String> = records
        .iter()
        .filter_map(|r| r.pointer("/package/id").and_then(Value::as_str).map(str::to_string))
        .collect();
    let mut dirs: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(&installed) {
        for ent in rd.flatten() {
            let p = ent.path();
            if p.is_dir() {
                if let Some(n) = p.file_name().and_then(|x| x.to_str()) {
                    dirs.push(n.to_string());
                }
            }
        }
    }
    dirs.sort();
    for name in dirs {
        if managed_ids.contains(&name) {
            continue;
        }
        let Some(e) = entries.iter().find(|e| s(e, "pack_id") == Some(name.as_str())) else {
            invalid.push(json!({
                "source_path": format!("domain_packs/installed/{name}"),
                "message": "V6-17 已装域包没有 catalog 登记（不猜版本，跳过）"
            }));
            continue;
        };
        let Some(version) = s(e, "version").filter(|v| semver_parts(v).is_some()) else {
            invalid.push(json!({"source_path": format!("domain_packs/installed/{name}"), "message": "catalog entry 缺合法 version"}));
            continue;
        };
        let td = s(e, "tree_digest").unwrap_or("").to_string();
        let digest = canon_sha(&json!({"schema": "nf-package-external-id/1", "id": name, "version": version, "tree_digest": td}));
        out.push(json!({
            "install_id": Value::Null,
            "id": name, "kind": "domain-pack", "version": version,
            "release_version": 1, "digest": digest, "tree_digest": if is_hex64(&td) { td.clone() } else { ZERO64.to_string() },
            "state": "installed",
            "installed_at": s(e, "installed_at").unwrap_or(""),
            "by": "v6-17",
            "path": format!("domain_packs/installed/{name}"),
            "source": {"kind": "installed", "location": abs_location(root), "digest": canon_sha(&json!({"schema": "nf-package-external-source/1", "path": format!("domain_packs/installed/{name}"), "version": version, "tree_digest": td}))},
            "signature": sig_obj("unknown", None, None, None, "v6_17_unsigned"),
            "requires": [],
            "origin": "v6-17", "managed": false, "install_digest": Value::Null,
            "upgrade_available": false
        }));
    }
    (out, invalid)
}

fn scan_upgrades(scan: &Scan, records: &[Value]) -> (Vec<Value>, BTreeSet<String>) {
    let mut rows: Vec<Value> = Vec::new();
    let mut ids: BTreeSet<String> = BTreeSet::new();
    for r in records {
        if r.pointer("/installed/state").and_then(Value::as_str) != Some("installed") {
            continue;
        }
        let id = r.pointer("/package/id").and_then(Value::as_str).unwrap_or("");
        let cur = r.pointer("/package/version").and_then(Value::as_str).unwrap_or("");
        let cur_digest = r.pointer("/package/digest").and_then(Value::as_str).unwrap_or("");
        for c in &scan.cands {
            if c.id == id && semver_cmp(&c.version, cur) > 0 {
                ids.insert(id.to_string());
                rows.push(json!({
                    "id": id, "from_version": cur, "from_digest": cur_digest,
                    "to_version": c.version, "to_digest": c.digest, "release_version": c.release_version,
                    "installable": c.valid && s(&c.signature, "status") == Some("verified"),
                    "signature_status": s(&c.signature, "status").unwrap_or("unknown"),
                    "source_path": c.source_path
                }));
            }
        }
    }
    rows.sort_by(|a, b| {
        (s(a, "id").unwrap_or(""), s(a, "to_version").unwrap_or(""))
            .cmp(&(s(b, "id").unwrap_or(""), s(b, "to_version").unwrap_or("")))
    });
    (rows, ids)
}

pub fn package_installed_list_op(req: &Value) -> OpOutcome {
    let (trust, _tdig) = req_trust(req)?;
    let root = Path::new(req_root_str(req)?);
    require_root_exists(root)?;
    let records = load_records(root)?;
    let source = opt_str(req, "source")?;
    let mut upgrades: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let mut upg_ids: BTreeSet<String> = BTreeSet::new();
    if let Some(src) = source.filter(|x| !x.trim().is_empty()) {
        match scan_local_source(src, trust.as_ref(), None) {
            Ok(scan) => {
                let (rows, ids) = scan_upgrades(&scan, &records);
                upgrades = rows;
                upg_ids = ids;
                invalid.extend(scan.invalid.iter().cloned());
            }
            Err(e) => {
                invalid.push(json!({"source_path": src, "message": e.message}));
            }
        }
    }
    let mut installed: Vec<Value> = records
        .iter()
        .map(|r| record_list_entry(root, r, trust.as_ref(), &upg_ids))
        .collect();
    let (ext, mut ext_inv) = external_entries(root, &records);
    installed.extend(ext);
    invalid.append(&mut ext_inv);
    installed.sort_by(|a, b| {
        (
            s(a, "id").unwrap_or(""),
            s(a, "version").unwrap_or(""),
            s(a, "install_id").unwrap_or(""),
        )
            .cmp(&(
                s(b, "id").unwrap_or(""),
                s(b, "version").unwrap_or(""),
                s(b, "install_id").unwrap_or(""),
            ))
    });
    let out = json!({
        "schema": LIST_VALUE, "root": norm_slashes(&root.to_string_lossy()),
        "generated_at": now_iso(), "installed": installed, "upgrades": upgrades, "invalid": invalid
    });
    ensure_schema("nf-package-installed-list", &out)?;
    Ok((0, out))
}

pub fn package_installed_show_op(req: &Value) -> OpOutcome {
    let (trust, tdig) = req_trust(req)?;
    let root = Path::new(req_root_str(req)?);
    require_root_exists(root)?;
    let id = opt_str(req, "id")?.filter(|x| !x.is_empty())
        .ok_or_else(|| err("NF-PKG-001", "package-installed-show 需要 id"))?;
    let version = opt_str(req, "version")?;
    let records = load_records(root)?;
    let rec = records
        .iter()
        .find(|r| {
            r.pointer("/package/id").and_then(Value::as_str) == Some(id)
                && version
                    .map(|v| r.pointer("/package/version").and_then(Value::as_str) == Some(v))
                    .unwrap_or_else(|| r.pointer("/installed/state").and_then(Value::as_str) == Some("installed"))
        })
        .cloned();
    if let Some(r) = rec {
        let mut c = record_to_cand(root, &r, trust.as_ref());
        let sd = r.pointer("/source/digest").and_then(Value::as_str).unwrap_or(ZERO64);
        let _ = &mut c;
        let mut d = cand_detail(&c, "installed", sd, tdig.as_deref(), Some(&records));
        d["record"] = r.clone();
        // valid 需要实际文件复核（cand 构建已按 manifest 校验文件）
        d["source"]["location"] = r.pointer("/source/location").cloned().unwrap_or(Value::Null);
        d["source"]["kind"] = r.pointer("/source/kind").cloned().unwrap_or(Value::Null);
        ensure_schema("nf-package-detail", &d)?;
        return Ok((0, d));
    }
    if let Some(c) = installed_scan(root, trust.as_ref())?
        .cands
        .into_iter()
        .find(|c| c.id == id && version.map(|v| c.version == v).unwrap_or(true))
    {
        if c.origin == "v6-17" {
            let sd = canon_sha(&json!({"schema": "nf-package-external-source/1", "id": c.id, "version": c.version}));
            let d = cand_detail(&c, "installed", &sd, tdig.as_deref(), Some(&records));
            ensure_schema("nf-package-detail", &d)?;
            return Ok((0, d));
        }
    }
    let d = not_found_detail("installed");
    ensure_schema("nf-package-detail", &d)?;
    Ok((0, d))
}

fn record_to_cand(root: &Path, r: &Value, trust: Option<&Value>) -> Cand {
    let rel = r.pointer("/installed/path").and_then(Value::as_str).unwrap_or("");
    let manifest = r.get("manifest").cloned().unwrap_or(Value::Null);
    let actual = read_store_files(root, rel).unwrap_or_default();
    let tdig = trust.map(canon_sha);
    let mut c = build_cand(rel, manifest, actual, trust, tdig.as_deref());
    c.src_kind = "installed".to_string();
    c.location = abs_location(root);
    c.origin = "v6-20".to_string();
    c.install_id = s(r, "id").map(str::to_string);
    c
}

// ------------------------------------------------------------------ op: verify

fn cand_verify_report(c: &Cand, scan: &Scan, records: &[Value], trust_digest: Option<&str>, at: &str) -> Value {
    let sig_status = s(&c.signature, "status").unwrap_or("unknown");
    let mut issues = c.issues.clone();
    if sig_status != "verified" {
        let reason = s(&c.signature, "reason").unwrap_or("");
        issues.push(issue(
            "NF-PKG-006",
            "$.signature",
            format!("签名未验证：status={sig_status}（{reason}）"),
            "用受信任密钥重签清单，并提供正确 --trust-root；坏签/未知根/吊销不可安装",
        ));
    }
    let checks_ok = c.manifest_ok && c.files_ok && c.tree_ok;
    let (ok, verdict) = if checks_ok && sig_status == "verified" {
        (true, "verified")
    } else if checks_ok && sig_status == "unknown" {
        (false, "unverified")
    } else {
        (false, "failed")
    };
    let view = source_view(scan, trust_digest, Some(records));
    let sd = s(&view, "source_digest").unwrap_or(ZERO64);
    json!({
        "schema": VERIFY_VALUE, "ok": ok, "verdict": verdict, "target": "candidate",
        "id": c.id, "version": c.version, "digest": c.digest, "tree_digest": c.tree_digest,
        "checks": {"manifest": c.manifest_ok, "files": c.files_ok, "tree": c.tree_ok, "record": Value::Null, "signature": sig_status == "verified"},
        "signature": c.signature,
        "source": {"kind": c.src_kind, "location": c.location, "digest": sd, "trust_root_digest": trust_digest},
        "checked_at": at,
        "issues": issues
    })
}

fn record_verify_values(root: &Path, r: &Value, trust: Option<&Value>) -> (Value, Vec<Value>, bool, bool, bool, bool) {
    let mut issues: Vec<Value> = Vec::new();
    let mut manifest_ok = true;
    let mut files_ok = true;
    let mut tree_ok = true;
    let mut record_ok = true;
    let manifest = r.get("manifest").cloned().unwrap_or(Value::Null);
    let ms = validate("nf-package-manifest", &manifest);
    if !ms.is_empty() {
        manifest_ok = false;
        for i in &ms {
            issues.push(issue("NF-PKG-002", &format!("manifest.{}", i.path.trim_start_matches("$.")), i.message.clone(), "安装记录里的 manifest 损坏：重新安装该包"));
        }
    }
    // record digest recompute
    let declared_idig = s(r, "install_digest").unwrap_or("");
    let calc_idig = install_digest_of(r);
    if declared_idig != calc_idig {
        record_ok = false;
        issues.push(issue("NF-PKG-015", "$.install_digest", "install_digest 与记录复算不一致（记录被改或损坏）", "重新安装该包；不要手改安装记录"));
    }
    // manifest digest vs record package.digest
    let calc_digest = canon_sha(&without_key(&manifest, "signature"));
    if calc_digest != r.pointer("/package/digest").and_then(Value::as_str).unwrap_or("") {
        record_ok = false;
        issues.push(issue("NF-PKG-015", "$.package.digest", "package.digest 与 manifest 复算不一致", "重新安装该包；不要手改安装记录"));
    }
    // files from store
    let rel = r.pointer("/installed/path").and_then(Value::as_str).unwrap_or("");
    let actual = match read_store_files(root, rel) {
        Ok(a) => a,
        Err(e) => {
            files_ok = false;
            issues.push(issue("NF-PKG-015", "$.installed.path", format!("已装内容不可读/缺失：{}", e.message), "重新安装该包；检查 packages/store 权限"));
            BTreeMap::new()
        }
    };
    let files_arr: Vec<Value> = manifest.get("files").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut expected: BTreeMap<String, (String, u64)> = BTreeMap::new();
    for f in &files_arr {
        if let Some(p) = s(f, "path") {
            expected.insert(
                p.to_string(),
                (s(f, "sha256").unwrap_or("").to_string(), f.get("size").and_then(Value::as_u64).unwrap_or(u64::MAX)),
            );
        }
    }
    for (path, (sha, size)) in &expected {
        match actual.get(path) {
            None => {
                files_ok = false;
                issues.push(issue("NF-PKG-005", &format!("$.files[{path}]"), format!("已装内容缺文件：{path}"), "重新安装该包"));
            }
            Some(b) => {
                if &sha256_hex(b) != sha || b.len() as u64 != *size {
                    files_ok = false;
                    issues.push(issue("NF-PKG-005", &format!("$.files[{path}]"), format!("已装文件内容被改：{path}"), "重新安装该包；不要手改 packages/store"));
                }
            }
        }
    }
    for path in actual.keys() {
        if !expected.contains_key(path) {
            files_ok = false;
            issues.push(issue("NF-PKG-005", "$.files", format!("已装目录有未登记文件：{path}"), "重新安装该包；不要手改 packages/store"));
        }
    }
    let calc_tree = canon_sha(&Value::Array(files_arr.clone()));
    if calc_tree != s(&manifest, "tree_digest").unwrap_or("") || calc_tree != r.pointer("/package/tree_digest").and_then(Value::as_str).unwrap_or("") {
        tree_ok = false;
        issues.push(issue("NF-PKG-005", "$.tree_digest", "tree_digest 与已装文件清单复算不一致", "重新安装该包"));
    }
    let sig = eval_signature(&manifest, trust);
    (sig, issues, manifest_ok && files_ok && tree_ok && record_ok, manifest_ok, files_ok, tree_ok)
}

fn installed_verify_report(root: &Path, r: &Value, trust: Option<&Value>, trust_digest: Option<&str>, at: &str) -> Value {
    let (sig, mut issues, all_ok, manifest_ok, files_ok, tree_ok) = record_verify_values(root, r, trust);
    let record_ok = all_ok; // recompute below for explicit check flag
    let declared_idig = s(r, "install_digest").unwrap_or("");
    let rec_ok = declared_idig == install_digest_of(r)
        && canon_sha(&without_key(&r.get("manifest").cloned().unwrap_or(Value::Null), "signature"))
            == r.pointer("/package/digest").and_then(Value::as_str).unwrap_or("");
    let _ = record_ok;
    let sig_status = s(&sig, "status").unwrap_or("unknown");
    if sig_status != "verified" {
        let reason = s(&sig, "reason").unwrap_or("");
        issues.push(issue(
            "NF-PKG-006",
            "$.signature",
            format!("签名未验证：status={sig_status}（{reason}）"),
            "验已装签名需提供 --trust-root；已吊销/未知根不显示 verified",
        ));
    }
    let content_ok = manifest_ok && files_ok && tree_ok && rec_ok;
    let (ok, verdict) = if content_ok && sig_status == "verified" {
        (true, "verified")
    } else if content_ok && sig_status == "unknown" {
        (false, "unverified")
    } else {
        (false, "failed")
    };
    json!({
        "schema": VERIFY_VALUE, "ok": ok, "verdict": verdict, "target": "installed",
        "id": r.pointer("/package/id").and_then(Value::as_str).unwrap_or(""),
        "version": r.pointer("/package/version").and_then(Value::as_str).unwrap_or(""),
        "digest": r.pointer("/package/digest").and_then(Value::as_str).unwrap_or(""),
        "tree_digest": r.pointer("/package/tree_digest").and_then(Value::as_str).unwrap_or(""),
        "checks": {"manifest": manifest_ok, "files": files_ok, "tree": tree_ok, "record": rec_ok, "signature": sig_status == "verified"},
        "signature": sig,
        "source": {"kind": r.pointer("/source/kind").and_then(Value::as_str).unwrap_or(""),
                   "location": r.pointer("/source/location").and_then(Value::as_str).unwrap_or(""),
                   "digest": r.pointer("/source/digest").and_then(Value::as_str).unwrap_or(""),
                   "trust_root_digest": trust_digest},
        "checked_at": at,
        "issues": issues
    })
}

fn external_verify_report(root: &Path, id: &str, version: Option<&str>, at: &str) -> Option<Value> {
    let installed = root.join("domain_packs").join("installed").join(id);
    if !installed.is_dir() {
        return None;
    }
    let catalog: Option<Value> = fs::read(root.join("domain_packs").join("catalog.json"))
        .ok()
        .and_then(|b| serde_json::from_slice(&b).ok());
    let entry = catalog
        .as_ref()
        .and_then(|c| c.get("entries"))
        .and_then(Value::as_array)
        .and_then(|a| a.iter().find(|e| s(e, "pack_id") == Some(id)).cloned());
    let mut issues: Vec<Value> = Vec::new();
    let mut files_ok = true;
    let mut tree_digest = ZERO64.to_string();
    let mut ver = version.unwrap_or("").to_string();
    match &entry {
        None => {
            files_ok = false;
            issues.push(issue("NF-PKG-015", "$", "V6-17 已装域包没有 catalog 登记（无法复核文件摘要）", "由 V6-17 重新安装/登记该域包"));
        }
        Some(e) => {
            if ver.is_empty() {
                ver = s(e, "version").unwrap_or("").to_string();
            }
            tree_digest = s(e, "tree_digest").unwrap_or(ZERO64).to_string();
            for f in e.get("files").and_then(Value::as_array).cloned().unwrap_or_default() {
                let path = s(&f, "path").unwrap_or("").to_string();
                let digest = s(&f, "digest").unwrap_or("").to_string();
                let abs = installed.join(path.replace('/', std::path::MAIN_SEPARATOR_STR));
                match fs::read(&abs) {
                    Ok(b) => {
                        if sha256_hex(&b) != digest {
                            files_ok = false;
                            issues.push(issue("NF-PKG-005", &format!("$.files[{path}]"), format!("V6-17 已装域包文件与 catalog 摘要不符：{path}"), "由 V6-17 重新安装该域包"));
                        }
                    }
                    Err(_) => {
                        files_ok = false;
                        issues.push(issue("NF-PKG-005", &format!("$.files[{path}]"), format!("V6-17 已装域包缺文件：{path}"), "由 V6-17 重新安装该域包"));
                    }
                }
            }
        }
    }
    issues.push(issue("NF-PKG-006", "$.signature", "签名未验证：status=unknown（V6-17 已装域包没有签名清单）", "该域包由 V6-17 向导安装，无签名清单；本工具不把它显示为 verified"));
    let verdict = if files_ok { "unverified" } else { "failed" };
    Some(json!({
        "schema": VERIFY_VALUE, "ok": false, "verdict": verdict, "target": "installed",
        "id": id, "version": ver, "digest": canon_sha(&json!({"schema": "nf-package-external-id/1", "id": id, "version": ver, "tree_digest": tree_digest})),
        "tree_digest": if is_hex64(&tree_digest) { tree_digest } else { ZERO64.to_string() },
        "checks": {"manifest": false, "files": files_ok, "tree": false, "record": false, "signature": false},
        "signature": sig_obj("unknown", None, None, None, "v6_17_unsigned"),
        "source": {"kind": "installed", "location": abs_location(root), "digest": canon_sha(&json!({"schema": "nf-package-external-source/1", "id": id, "version": ver})), "trust_root_digest": Value::Null},
        "checked_at": at, "issues": issues
    }))
}

pub fn package_verify_op(req: &Value) -> OpOutcome {
    let (trust, tdig) = req_trust(req)?;
    let at = opt_str(req, "at")?.unwrap_or("").to_string();
    let at = if at.is_empty() { now_iso() } else { at };
    let id = opt_str(req, "id")?.filter(|x| !x.is_empty())
        .ok_or_else(|| err("NF-PKG-001", "package-verify 需要 id"))?;
    let version = opt_str(req, "version")?;
    let source = opt_str(req, "source")?.filter(|x| !x.trim().is_empty());
    if let Some(src) = source {
        let root_arg = opt_str(req, "root")?.map(str::to_string);
        let records: Vec<Value> = match root_arg.as_ref().filter(|r| Path::new(r).is_dir()) {
            Some(r) => load_records(Path::new(r))?,
            None => Vec::new(),
        };
        let scan = match split_installed_source(src, root_arg.as_deref()) {
            Some(ir) => {
                let root = Path::new(ir);
                require_root_exists(root)?;
                installed_scan(root, trust.as_ref())?
            }
            None => scan_local_source(src, trust.as_ref(), Some((id, version)))?,
        };
        let hits = find_cands(&scan.cands, id, version);
        let out = match hits.len() {
            0 => {
                let mut issues = vec![issue("NF-PKG-019", "$.id", format!("源内找不到包 {id}（version={version:?}）"), "检查源内 nf-package.json 与 id/version")];
                let _ = &mut issues;
                json!({
                    "schema": VERIFY_VALUE, "ok": false, "verdict": "failed", "target": "candidate",
                    "id": id, "version": version.unwrap_or(""), "digest": ZERO64, "tree_digest": ZERO64,
                    "checks": {"manifest": false, "files": false, "tree": false, "record": Value::Null, "signature": false},
                    "signature": empty_sig(),
                    "source": {"kind": scan.kind, "location": scan.location, "digest": ZERO64, "trust_root_digest": tdig},
                    "checked_at": at, "issues": issues
                })
            }
            1 => cand_verify_report(hits[0], &scan, &records, tdig.as_deref(), &at),
            _ => {
                let mut sorted: Vec<&&Cand> = hits.iter().collect();
                sorted.sort_by(|a, b| semver_cmp(&b.version, &a.version).cmp(&0));
                cand_verify_report(sorted[0], &scan, &records, tdig.as_deref(), &at)
            }
        };
        ensure_schema("nf-package-verify", &out)?;
        return Ok((0, out));
    }
    let root_s = req_root_str(req)?;
    let root = Path::new(root_s);
    require_root_exists(root)?;
    let records = load_records(root)?;
    let rec = records.iter().find(|r| {
        r.pointer("/package/id").and_then(Value::as_str) == Some(id)
            && version
                .map(|v| r.pointer("/package/version").and_then(Value::as_str) == Some(v))
                .unwrap_or_else(|| r.pointer("/installed/state").and_then(Value::as_str) == Some("installed"))
    });
    let out = if let Some(r) = rec {
        installed_verify_report(root, r, trust.as_ref(), tdig.as_deref(), &at)
    } else if let Some(mut ext) = external_verify_report(root, id, version, &at) {
        ext["source"]["trust_root_digest"] = json!(tdig);
        ext
    } else {
        return Err(err(
            "NF-PKG-012",
            format!("没有已安装的 {id}（version={version:?}）；用 nf package installed 查看已装版本"),
        ));
    };
    ensure_schema("nf-package-verify", &out)?;
    Ok((0, out))
}

// ------------------------------------------------------------------ history guard / deps

fn history_guard(audits: &[Value], cand: &Cand) -> Result<(), CoreError> {
    let id = &cand.id;
    let mut max_rv: u64 = 0;
    let mut max_ver: Option<String> = None;
    let mut same_rv_digest: Option<String> = None;
    for a in audits {
        if a.pointer("/package/id").and_then(Value::as_str) != Some(id.as_str()) {
            continue;
        }
        let ver = a.pointer("/package/version").and_then(Value::as_str).unwrap_or("");
        let dig = a.pointer("/package/digest").and_then(Value::as_str).unwrap_or("");
        let rv = a.pointer("/package/release_version").and_then(Value::as_u64).unwrap_or(0);
        if ver == cand.version && dig != cand.digest {
            return Err(err(
                "NF-PKG-007",
                format!(
                    "同版本异内容：{id}@{ver} 已登记 digest={}，候选 digest={}；不允许当作同一个已验包",
                    &dig[..dig.len().min(16)],
                    &cand.digest[..16]
                ),
            ));
        }
        if rv > max_rv {
            max_rv = rv;
            same_rv_digest = Some(dig.to_string());
        }
        if max_ver.as_deref().map(|m| semver_cmp(ver, m) > 0).unwrap_or(true) {
            max_ver = Some(ver.to_string());
        }
    }
    if cand.release_version < max_rv {
        return Err(err(
            "NF-PKG-008",
            format!(
                "拒绝回滚：{id} 候选 release_version={} < 已登记最大 {max_rv}",
                cand.release_version
            ),
        ));
    }
    if cand.release_version == max_rv && max_rv > 0 && same_rv_digest.as_deref() != Some(cand.digest.as_str()) {
        return Err(err(
            "NF-PKG-008",
            format!(
                "拒绝替换：{id} 的 release_version={max_rv} 已登记不同内容（同计数不同 digest）"
            ),
        ));
    }
    if let Some(mv) = max_ver {
        if semver_cmp(&cand.version, &mv) < 0 {
            return Err(err(
                "NF-PKG-008",
                format!("拒绝降级：{id} 候选版本 {} < 已登记最高版本 {mv}（不默认降级）", cand.version),
            ));
        }
    }
    Ok(())
}

fn dep_satisfied(req: &Value, records: &[Value], exclude_install: Option<&str>) -> bool {
    let dep_id = s(req, "id").unwrap_or("");
    let min = s(req, "min").unwrap_or("0.0.0");
    let max = s(req, "max");
    records.iter().any(|r| {
        if r.pointer("/installed/state").and_then(Value::as_str) != Some("installed") {
            return false;
        }
        if exclude_install
            .map(|x| r.pointer("/package/install_id").is_some() && false || s(r, "id") == Some(x))
            .unwrap_or(false)
        {
            return false;
        }
        if r.pointer("/package/id").and_then(Value::as_str) != Some(dep_id) {
            return false;
        }
        let v = r.pointer("/package/version").and_then(Value::as_str).unwrap_or("");
        let mn = semver_cmp(v, min) >= 0;
        let mx = max.map(|m| semver_cmp(v, m) <= 0).unwrap_or(true);
        mn && mx
    })
}

fn check_requires(cand: &Cand, records: &[Value]) -> Result<(), CoreError> {
    let Some(reqs) = cand.manifest.get("requires").and_then(Value::as_array) else {
        return Ok(());
    };
    let mut missing: Vec<String> = Vec::new();
    for rq in reqs {
        if !dep_satisfied(rq, records, None) {
            missing.push(format!(
                "{} >= {}",
                s(rq, "id").unwrap_or("?"),
                s(rq, "min").unwrap_or("?")
            ));
        }
    }
    if missing.is_empty() {
        Ok(())
    } else {
        Err(err(
            "NF-PKG-009",
            format!("缺少依赖：{}；请先安装/升级依赖后再装 {}", missing.join("，"), cand.id),
        ))
    }
}

fn dependents_of(target: &Value, records: &[Value]) -> Vec<Value> {
    let tid = target.pointer("/package/id").and_then(Value::as_str).unwrap_or("");
    let target_install = s(target, "id").unwrap_or("");
    // 若还有其它已装记录能提供同一依赖，则不算缺依赖
    let others: Vec<&Value> = records
        .iter()
        .filter(|r| s(r, "id") != Some(target_install))
        .filter(|r| r.pointer("/installed/state").and_then(Value::as_str) == Some("installed"))
        .collect();
    let mut out: Vec<Value> = Vec::new();
    for r in records {
        if s(r, "id") == Some(target_install) {
            continue;
        }
        if r.pointer("/installed/state").and_then(Value::as_str) != Some("installed") {
            continue;
        }
        let Some(reqs) = r.get("requires").and_then(Value::as_array) else {
            continue;
        };
        for rq in reqs {
            if s(rq, "id") != Some(tid) {
                continue;
            }
            let min = s(rq, "min").unwrap_or("0.0.0");
            let max = s(rq, "max");
            let still = others.iter().any(|o| {
                if o.pointer("/package/id").and_then(Value::as_str) != Some(tid) {
                    return false;
                }
                let v = o.pointer("/package/version").and_then(Value::as_str).unwrap_or("");
                semver_cmp(v, min) >= 0 && max.map(|m| semver_cmp(v, m) <= 0).unwrap_or(true)
            });
            if !still {
                out.push(json!({
                    "id": r.pointer("/package/id").and_then(Value::as_str).unwrap_or(""),
                    "version": r.pointer("/package/version").and_then(Value::as_str).unwrap_or(""),
                    "install_id": s(r, "id").unwrap_or("")
                }));
                break;
            }
        }
    }
    out.sort_by(|a, b| s(a, "id").unwrap_or("").cmp(s(b, "id").unwrap_or("")));
    out
}

// ------------------------------------------------------------------ audit / records write

fn audit_event(action: &str, at: &str, by: &str, pkg: &Value, source: &Value, sig: &Value, install_id: Option<&str>, before: Value, after: Value, dependents: Vec<Value>) -> Value {
    let mut ev = json!({
        "schema": AUDIT_VALUE,
        "action": action,
        "at": at,
        "by": by,
        "package": {
            "id": pkg.get("id").cloned().unwrap_or(Value::Null),
            "kind": pkg.get("kind").cloned().unwrap_or(Value::Null),
            "version": pkg.get("version").cloned().unwrap_or(Value::Null),
            "digest": pkg.get("digest").cloned().unwrap_or(Value::Null),
            "tree_digest": pkg.get("tree_digest").cloned().unwrap_or(Value::Null),
            "release_version": pkg.get("release_version").cloned().unwrap_or(Value::Null)
        },
        "source": {
            "kind": source.get("kind").cloned().unwrap_or(Value::Null),
            "location": source.get("location").cloned().unwrap_or(Value::Null),
            "digest": source.get("digest").cloned().unwrap_or(Value::Null)
        },
        "signature": {
            "status": sig.get("status").cloned().unwrap_or(json!("unknown")),
            "signer": sig.get("signer").cloned().unwrap_or(Value::Null),
            "fingerprint": sig.get("fingerprint").cloned().unwrap_or(Value::Null),
            "trust_root_digest": sig.get("trust_root_digest").cloned().unwrap_or(Value::Null)
        },
        "install_id": install_id,
        "before": before,
        "after": after,
        "dependents": dependents
    });
    let d = audit_digest_of(&ev);
    ev["event_digest"] = Value::String(d);
    ev
}

fn write_audit(root: &Path, ev: &Value, fail_code: &str) -> Result<(), CoreError> {
    ensure_schema("nf-package-audit", ev)?;
    let dg = s(ev, "event_digest").unwrap_or("");
    let path = audit_dir(root).join(format!("{}.json", &dg[..dg.len().min(24)]));
    write_atomic(&path, &canonical_bytes(ev).unwrap_or_default(), fail_code)
}

fn write_atomic(path: &Path, bytes: &[u8], fail_code: &str) -> Result<(), CoreError> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| err(fail_code, format!("创建目录失败（{}）：{e}", parent.display())))?;
    }
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let fname = path.file_name().and_then(|x| x.to_str()).unwrap_or("file");
    let parent = path.parent().unwrap_or_else(|| Path::new("."));
    let tmp = parent.join(format!(".{fname}.tmp-{}-{nanos}", std::process::id()));
    let res = (|| -> std::io::Result<()> {
        let mut f = File::create(&tmp)?;
        f.write_all(bytes)?;
        f.sync_all()?;
        drop(f);
        fs::rename(&tmp, path)?;
        Ok(())
    })();
    if let Err(e) = res {
        let _ = fs::remove_file(&tmp);
        return Err(err(fail_code, format!("写盘失败（{}）：{e}", path.display())));
    }
    Ok(())
}

struct LockGuard {
    path: PathBuf,
}
impl Drop for LockGuard {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.path);
    }
}

fn acquire_lock(root: &Path) -> Result<LockGuard, CoreError> {
    let dir = packages_dir(root);
    fs::create_dir_all(&dir).map_err(|e| err("NF-PKG-011", format!("创建 packages 目录失败：{e}")))?;
    let path = dir.join(".lock");
    match OpenOptions::new().write(true).create_new(true).open(&path) {
        Ok(mut f) => {
            let _ = write!(f, "{}", std::process::id());
            Ok(LockGuard { path })
        }
        Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => Err(err(
            "NF-PKG-016",
            "并发操作：packages/.lock 已存在（另一写操作进行中）；等待结束后重试（崩溃残留可人工确认后删除）",
        )),
        Err(e) => Err(err("NF-PKG-011", format!("无法创建安装库锁：{e}"))),
    }
}

// ------------------------------------------------------------------ local repo view (派生缓存)

fn link_or_copy(src: &Path, dst: &Path, hardlink: bool) -> Result<(), String> {
    if let Some(p) = dst.parent() {
        fs::create_dir_all(p).map_err(|e| format!("创建目录 {} 失败：{e}", p.display()))?;
    }
    if hardlink && fs::hard_link(src, dst).is_ok() {
        return Ok(());
    }
    fs::copy(src, dst).map_err(|e| format!("复制 {} 失败：{e}", src.display()))?;
    Ok(())
}

fn link_tree(src_root: &Path, dst_root: &Path, hardlink: bool) -> Result<(), String> {
    let mut stack = vec![src_root.to_path_buf()];
    while let Some(dir) = stack.pop() {
        let rd = fs::read_dir(&dir).map_err(|e| format!("读取 {} 失败：{e}", dir.display()))?;
        for ent in rd {
            let ent = ent.map_err(|e| format!("读取目录项失败：{e}"))?;
            let p = ent.path();
            let md = fs::symlink_metadata(&p).map_err(|e| format!("读取 {} 失败：{e}", p.display()))?;
            if md.file_type().is_symlink() {
                continue;
            }
            let rel = p.strip_prefix(src_root).map_err(|e| format!("路径错误：{e}"))?;
            let dst = dst_root.join(rel);
            if md.is_dir() {
                fs::create_dir_all(&dst).map_err(|e| format!("创建目录 {} 失败：{e}", dst.display()))?;
                stack.push(p);
            } else if md.is_file() {
                link_or_copy(&p, &dst, hardlink)?;
            }
        }
    }
    Ok(())
}

fn rebuild_local_repo(root: &Path, repo: &Path, records: &[Value]) -> Result<String, String> {
    if !repo.join("04_模块库").is_dir() {
        return Err(format!(
            "repo 下没有 04_模块库（--repo 需指向 NF 仓库根）：{}",
            repo.display()
        ));
    }
    let pk = packages_dir(root);
    let view = pk.join("local_repo");
    let staging_parent = staging_dir(root);
    fs::create_dir_all(&staging_parent).map_err(|e| format!("创建 staging 失败：{e}"))?;
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let staging = staging_parent.join(format!("view-{}-{nanos}", std::process::id()));
    if staging.exists() {
        let _ = fs::remove_dir_all(&staging);
    }
    fs::create_dir_all(staging.join("community")).map_err(|e| format!("创建视图失败：{e}"))?;
    let mut names: BTreeSet<String> = BTreeSet::new();
    for r in records {
        if r.pointer("/installed/state").and_then(Value::as_str) != Some("installed") {
            continue;
        }
        if r.pointer("/package/kind").and_then(Value::as_str) != Some("domain-pack") {
            continue;
        }
        let id = r.pointer("/package/id").and_then(Value::as_str).unwrap_or("");
        let rel = r.pointer("/installed/path").and_then(Value::as_str).unwrap_or("");
        if id.is_empty() || rel.is_empty() {
            continue;
        }
        let src = root.join(rel);
        if !src.join("protocol.yaml").is_file() {
            continue;
        }
        let dst = staging.join("community").join(id);
        // 视图里的包文件用副本（不硬链）：store 文件保持 nlink=1，已装复核的 walk_files 不拒绝自己
        let res = link_tree(&src, &dst, false).map_err(|e| {
            format!("链接本地已装域包 {id} 到视图失败：{e}")
        });
        if let Err(e) = res {
            let _ = fs::remove_dir_all(&staging);
            return Err(e);
        }
        names.insert(id.to_string());
    }
    let v617 = root.join("domain_packs").join("installed");
    if v617.is_dir() {
        if let Ok(rd) = fs::read_dir(&v617) {
            for ent in rd.flatten() {
                let p = ent.path();
                if !p.is_dir() || !p.join("protocol.yaml").is_file() {
                    continue;
                }
                let Some(id) = p.file_name().and_then(|x| x.to_str()).map(str::to_string) else {
                    continue;
                };
                if names.contains(&id) {
                    continue;
                }
                if let Err(e) = link_tree(&p, &staging.join("community").join(&id), false) {
                    let _ = fs::remove_dir_all(&staging);
                    return Err(format!("链接 V6-17 已装域包 {id} 失败：{e}"));
                }
                names.insert(id);
            }
        }
    }
    for name in ["04_模块库", "03_管线库", "protocol", "05_资产库"] {
        let src = repo.join(name);
        if src.is_dir() {
            if let Err(e) = link_tree(&src, &staging.join(name), true) {
                let _ = fs::remove_dir_all(&staging);
                return Err(e);
            }
        }
    }
    for rel in [
        "desktop/src/core/registry.json",
        "02_联动注册表.md",
        "verify.sh",
    ] {
        let src = repo.join(rel.replace('/', std::path::MAIN_SEPARATOR_STR));
        if src.is_file() {
            if let Err(e) = link_or_copy(&src, &staging.join(rel.replace('/', std::path::MAIN_SEPARATOR_STR)), true) {
                let _ = fs::remove_dir_all(&staging);
                return Err(e);
            }
        }
    }
    let old = pk.join(format!("local_repo.old-{nanos}"));
    if view.exists() {
        fs::rename(&view, &old).map_err(|e| {
            let _ = fs::remove_dir_all(&staging);
            format!("替换本地仓视图失败（旧视图重命名）：{e}")
        })?;
    }
    if let Err(e) = fs::rename(&staging, &view) {
        let _ = fs::remove_dir_all(&staging);
        if old.exists() {
            let _ = fs::rename(&old, &view);
        }
        return Err(format!("替换本地仓视图失败：{e}"));
    }
    let _ = fs::remove_dir_all(&old);
    Ok(norm_slashes(&view.to_string_lossy()))
}

fn rebuild_view_best_effort(root: &Path, req: &Value, records: &[Value]) -> (Value, Vec<Value>) {
    let has_dp = records.iter().any(|r| {
        r.pointer("/installed/state").and_then(Value::as_str) == Some("installed")
            && r.pointer("/package/kind").and_then(Value::as_str) == Some("domain-pack")
    }) || root.join("domain_packs").join("installed").is_dir()
        || packages_dir(root).join("local_repo").exists();
    if !has_dp {
        // 没有域包：没有可被 workbench 消费的包，跳过视图构建（省时；模板包操作不需要视图）
        return (Value::Null, Vec::new());
    }
    let repo_s = opt_str(req, "repo").ok().flatten().map(str::to_string);
    let repo = match repo_s.as_deref().filter(|x| !x.trim().is_empty()) {
        Some(r) => PathBuf::from(r),
        None => std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")),
    };
    match rebuild_local_repo(root, &repo, records) {
        Ok(v) => (Value::String(v), Vec::new()),
        Err(e) => (
            Value::Null,
            vec![issue(
                "NF-PKG-020",
                "$.local_repo",
                format!("派生视图 packages/local_repo 未构建（安装成功是事实，视图是派生缓存）：{e}"),
                "用 --repo 指向 NF 仓库根后重新执行任一写操作即可重建视图；不影响安装记录",
            )],
        ),
    }
}

// ------------------------------------------------------------------ op: install

fn pick_cand(scan: &Scan, id: &str, version: Option<&str>, for_upgrade: Option<&str>) -> Result<Cand, CoreError> {
    let hits: Vec<&Cand> = scan
        .cands
        .iter()
        .filter(|c| c.id == id && version.map(|v| c.version == v).unwrap_or(true))
        .collect();
    if hits.is_empty() {
        return Err(err(
            "NF-PKG-019",
            format!("源内找不到包 {id}{}", version.map(|v| format!("@{v}")).unwrap_or_default()),
        ));
    }
    let cand: &Cand = if version.is_some() {
        hits[0]
    } else if hits.len() == 1 {
        hits[0]
    } else {
        // 升级未指定版本：取高于当前版本的最高候选（仅当可由 upgrade 调用方指定 for_upgrade）
        if let Some(cur) = for_upgrade {
            let mut newer: Vec<&&Cand> = hits.iter().filter(|c| semver_cmp(&c.version, cur) > 0).collect();
            if newer.is_empty() {
                return Err(err(
                    "NF-PKG-017",
                    format!("没有可用升级：源内没有高于已装版本 {cur} 的 {id} 候选"),
                ));
            }
            newer.sort_by(|a, b| semver_cmp(&b.version, &a.version).cmp(&0));
            newer[0]
        } else {
            return Err(err(
                "NF-PKG-001",
                format!("源内有 {} 个 {id} 候选版本，请显式指定 version", hits.len()),
            ));
        }
    };
    Ok(cand.clone())
}

fn require_installable(c: &Cand) -> Result<(), CoreError> {
    if !c.valid {
        let first = c.issues.first().map(issue_text).unwrap_or_else(|| "invalid".to_string());
        let code = if c.issues.iter().any(|i| s(i, "code") == Some("NF-PKG-004")) {
            "NF-PKG-004"
        } else if c.issues.iter().any(|i| s(i, "code") == Some("NF-PKG-005")) {
            "NF-PKG-005"
        } else {
            "NF-PKG-002"
        };
        return Err(err(
            code,
            format!("候选包未通过清单/文件完整性校验，拒绝安装：{}：{first}", c.id),
        ));
    }
    let st = s(&c.signature, "status").unwrap_or("unknown");
    if st != "verified" {
        return Err(err(
            "NF-PKG-006",
            format!(
                "签名未验证，拒绝安装：{}@{} status={st}（{}）；坏签/未知根/吊销/缺签不可安装",
                c.id,
                c.version,
                s(&c.signature, "reason").unwrap_or("")
            ),
        ));
    }
    Ok(())
}

fn staging_for(root: &Path, tag: &str) -> Result<PathBuf, CoreError> {
    let parent = staging_dir(root);
    fs::create_dir_all(&parent).map_err(|e| err("NF-PKG-011", format!("创建 staging 目录失败：{e}")))?;
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    Ok(parent.join(format!("{tag}-{}-{nanos}", std::process::id())))
}

fn write_package_files(src_actual: &BTreeMap<String, Vec<u8>>, dst: &Path, fail_code: &str) -> Result<(), CoreError> {
    for (rel, bytes) in src_actual {
        if crate::fsutil::validate_rel_path(rel).is_err() {
            return Err(err("NF-PKG-004", format!("拒绝不安全路径：{rel}")));
        }
        let mut p = dst.to_path_buf();
        for seg in rel.split('/') {
            p.push(seg);
        }
        if let Some(par) = p.parent() {
            fs::create_dir_all(par).map_err(|e| err(fail_code, format!("创建目录失败：{e}")))?;
        }
        fs::write(&p, bytes).map_err(|e| err(fail_code, format!("写包文件失败 {}：{e}", rel)))?;
        let back = fs::read(&p).map_err(|e| err(fail_code, format!("回读包文件失败 {}：{e}", rel)))?;
        if sha256_hex(&back) != sha256_hex(bytes) {
            return Err(err(fail_code, format!("写入后复读 digest 不符：{rel}")));
        }
    }
    Ok(())
}

fn record_package_meta(c: &Cand) -> Value {
    json!({
        "id": c.id, "kind": c.kind, "version": c.version, "digest": c.digest,
        "tree_digest": c.tree_digest, "release_version": c.release_version,
        "title": s(&c.manifest, "title").unwrap_or(""),
        "license": s(&c.manifest, "license").unwrap_or("")
    })
}

fn make_record(c: &Cand, install_id: &str, source_digest: &str, at: &str, by: &str, previous: Value) -> Value {
    let rel_path = format!("packages/store/{install_id}");
    let mut rec = json!({
        "schema": INSTALL_VALUE,
        "id": install_id,
        "package": record_package_meta(c),
        "source": {"kind": c.src_kind, "location": c.location, "digest": source_digest},
        "signature": {
            "status": s(&c.signature, "status").unwrap_or("unknown"),
            "signer": c.signature.get("signer").cloned().unwrap_or(Value::Null),
            "fingerprint": c.signature.get("fingerprint").cloned().unwrap_or(Value::Null),
            "trust_root_digest": c.signature.get("trust_root_digest").cloned().unwrap_or(Value::Null),
            "reason": s(&c.signature, "reason").unwrap_or("")
        },
        "installed": {"state": "installed", "path": rel_path, "at": at, "by": by},
        "previous": previous,
        "upgraded_to": Value::Null,
        "derived_from": {"source_digest": source_digest},
        "requires": c.manifest.get("requires").cloned().unwrap_or(json!([])),
        "files": c.manifest.get("files").cloned().unwrap_or(json!([])),
        "manifest": c.manifest,
        "install_digest": ZERO64
    });
    let d = install_digest_of(&rec);
    rec["install_digest"] = Value::String(d);
    rec
}

fn rec_path(root: &Path, install_id: &str) -> PathBuf {
    installed_dir(root).join(format!("{install_id}.json"))
}

fn store_path(root: &Path, install_id: &str) -> PathBuf {
    store_dir(root).join(install_id)
}

pub fn package_install_op(req: &Value) -> OpOutcome {
    let (trust, tdig) = req_trust(req)?;
    let root_s = req_root_str(req)?;
    let root = Path::new(root_s);
    require_root_exists(root)?;
    let source = opt_str(req, "source")?
        .filter(|x| !x.trim().is_empty())
        .ok_or_else(|| err("NF-PKG-001", "package-install 需要 source（本地 folder/zip）"))?;
    let id = opt_str(req, "id")?.filter(|x| !x.is_empty())
        .ok_or_else(|| err("NF-PKG-001", "package-install 需要 id"))?;
    let version = opt_str(req, "version")?;
    if !opt_bool(req, "confirm")? {
        return Err(err(
            "NF-PKG-010",
            "安装需显式确认（--confirm / MCP consent=true）；无确认零副作用",
        ));
    }
    if split_installed_source(source, Some(root_s)).is_some() {
        return Err(err("NF-PKG-017", "installed 源是只读已装视图，不能从它再安装；请给本地 folder/zip 源"));
    }
    let (at, by) = (
        opt_str(req, "at")?.filter(|x| !x.is_empty()).map(str::to_string).unwrap_or_else(now_iso),
        opt_str(req, "by")?.filter(|x| !x.is_empty()).unwrap_or("local-user").to_string(),
    );
    let scan = scan_local_source(source, trust.as_ref(), None)?;
    let cand = pick_cand(&scan, id, version, None)?;
    require_installable(&cand)?;
    let view = source_view(&scan, tdig.as_deref(), None);
    let sd = s(&view, "source_digest").unwrap_or(ZERO64).to_string();
    let _lock = acquire_lock(root)?;
    let records = load_records(root)?;
    let audits = load_audits(root)?;
    let install_id = install_id_of(&cand.id, &cand.version, &cand.digest);
    history_guard(&audits, &cand)?;
    if let Some(active) = active_record(&records, &cand.id) {
        if s(active, "id") == Some(install_id.as_str()) {
            // 幂等：同 id@version+digest 已安装且内容记录存在 → 不重复写
            let mut out = json!({
                "schema": OP_VALUE, "action": "install", "ok": true,
                "id": cand.id, "version": cand.version, "from_version": Value::Null,
                "already": true, "record": active, "previous_record": Value::Null,
                "removed": Value::Null, "audit": Value::Null,
                "warnings": [], "dependents": [],
                "local_repo": Value::Null,
                "lock_advisory": {"changed": false, "message": LOCK_ADVISORY}
            });
            let (viewp, warns) = rebuild_view_best_effort(root, req, &records);
            out["local_repo"] = viewp;
            out["warnings"] = json!(warns);
            ensure_schema("nf-package-operation", &out)?;
            return Ok((0, out));
        }
        return Err(err(
            "NF-PKG-017",
            format!(
                "已安装 {}@{}（{}）；升级请用 nf package upgrade（显式），不覆盖已装版本",
                cand.id,
                active.pointer("/package/version").and_then(Value::as_str).unwrap_or("?"),
                install_id
            ),
        ));
    }
    check_requires(&cand, &records)?;
    // 写入 staging → store → record → audit（失败逐步清理，旧记录/文件不变）
    let target_store = store_path(root, &install_id);
    if target_store.exists() {
        return Err(err(
            "NF-PKG-011",
            format!("store 目标已存在（不覆盖）：{}；若为残留可确认后人工清理", target_store.display()),
        ));
    }
    let stage = staging_for(root, &format!("install-{install_id}"))?;
    let rec = make_record(&cand, &install_id, &sd, &at, &by, Value::Null);
    ensure_schema("nf-package-install", &rec)?;
    let mut moved = false;
    let mut rec_written = false;
    let res: Result<(), CoreError> = (|| {
        fs::create_dir_all(&stage).map_err(|e| err("NF-PKG-011", format!("创建 staging 失败：{e}")))?;
        write_package_files(&cand.actual, &stage, "NF-PKG-011")?;
        fs::create_dir_all(store_dir(root)).map_err(|e| err("NF-PKG-011", format!("创建 store 目录失败：{e}")))?;
        fs::rename(&stage, &target_store).map_err(|e| err("NF-PKG-011", format!("staging→store 改名失败：{e}")))?;
        moved = true;
        let rp = rec_path(root, &install_id);
        write_atomic(&rp, &canonical_bytes(&rec).unwrap_or_default(), "NF-PKG-011")?;
        rec_written = true;
        let ev = audit_event(
            "install", &at, &by, &record_package_meta(&cand),
            &json!({"kind": cand.src_kind, "location": cand.location, "digest": sd}),
            &rec["signature"], Some(&install_id), Value::Null,
            json!({"id": cand.id, "version": cand.version, "digest": cand.digest}), vec![],
        );
        write_audit(root, &ev, "NF-PKG-011")?;
        Ok(())
    })();
    if let Err(e) = res {
        // 回滚：删除可能写入的记录/store/staging（旧状态未动）
        if rec_written {
            let _ = fs::remove_file(rec_path(root, &install_id));
        }
        if moved {
            let _ = fs::remove_dir_all(&target_store);
        }
        let _ = fs::remove_dir_all(&stage);
        return Err(if e.code == "NF-PKG-011" {
            e
        } else {
            err("NF-PKG-011", format!("安装失败（已回滚，无半成品）：{}", e.message))
        });
    }
    let ev = audit_event(
        "install", &at, &by, &record_package_meta(&cand),
        &json!({"kind": cand.src_kind, "location": cand.location, "digest": sd}),
        &rec["signature"], Some(&install_id), Value::Null,
        json!({"id": cand.id, "version": cand.version, "digest": cand.digest}), vec![],
    );
    let mut records_after = records.clone();
    records_after.push(rec.clone());
    let (viewp, mut warns) = rebuild_view_best_effort(root, req, &records_after);
    if tdig.is_none() {
        warns.push(issue("NF-PKG-020", "$.signature", "未提供信任根：本次安装的签名状态来自本次提供的 trust（verified 需信任根）", "保持 --trust-root 供后续复核"));
    }
    let out = json!({
        "schema": OP_VALUE, "action": "install", "ok": true,
        "id": cand.id, "version": cand.version, "from_version": Value::Null,
        "already": false, "record": rec, "previous_record": Value::Null,
        "removed": Value::Null, "audit": ev,
        "warnings": warns, "dependents": [],
        "local_repo": viewp,
        "lock_advisory": {"changed": false, "message": LOCK_ADVISORY}
    });
    ensure_schema("nf-package-operation", &out)?;
    Ok((0, out))
}

// ------------------------------------------------------------------ op: upgrade

pub fn package_upgrade_op(req: &Value) -> OpOutcome {
    let (trust, tdig) = req_trust(req)?;
    let root_s = req_root_str(req)?;
    let root = Path::new(root_s);
    require_root_exists(root)?;
    let source = opt_str(req, "source")?
        .filter(|x| !x.trim().is_empty())
        .ok_or_else(|| err("NF-PKG-001", "package-upgrade 需要 source（本地 folder/zip）"))?;
    let id = opt_str(req, "id")?.filter(|x| !x.is_empty())
        .ok_or_else(|| err("NF-PKG-001", "package-upgrade 需要 id"))?;
    let version = opt_str(req, "version")?;
    if !opt_bool(req, "confirm")? {
        return Err(err(
            "NF-PKG-010",
            "升级需显式确认（--confirm / MCP consent=true）；无确认零副作用",
        ));
    }
    if split_installed_source(source, Some(root_s)).is_some() {
        return Err(err("NF-PKG-017", "installed 源是只读已装视图，不能作为升级源；请给本地 folder/zip 源"));
    }
    let (at, by) = (
        opt_str(req, "at")?.filter(|x| !x.is_empty()).map(str::to_string).unwrap_or_else(now_iso),
        opt_str(req, "by")?.filter(|x| !x.is_empty()).unwrap_or("local-user").to_string(),
    );
    let _lock = acquire_lock(root)?;
    let records = load_records(root)?;
    let audits = load_audits(root)?;
    let Some(active) = active_record(&records, id).cloned() else {
        return Err(err(
            "NF-PKG-012",
            format!("{id} 没有当前已安装版本（state=installed）；先 nf package install，再显式升级"),
        ));
    };
    let cur_ver = active.pointer("/package/version").and_then(Value::as_str).unwrap_or("").to_string();
    let cur_digest = active.pointer("/package/digest").and_then(Value::as_str).unwrap_or("").to_string();
    let cur_install = s(&active, "id").unwrap_or("").to_string();
    let scan = scan_local_source(source, trust.as_ref(), None)?;
    let cand = pick_cand(&scan, id, version, Some(&cur_ver))?;
    if semver_cmp(&cand.version, &cur_ver) <= 0 {
        return Err(err(
            "NF-PKG-017",
            format!("升级目标必须是更高版本：当前 {cur_ver}，候选 {}（降级/同版本不叫升级）", cand.version),
        ));
    }
    require_installable(&cand)?;
    let view = source_view(&scan, tdig.as_deref(), None);
    let sd = s(&view, "source_digest").unwrap_or(ZERO64).to_string();
    history_guard(&audits, &cand)?;
    let new_install = install_id_of(&cand.id, &cand.version, &cand.digest);
    if rec_path(root, &new_install).exists() {
        return Err(err(
            "NF-PKG-017",
            format!("目标版本记录已存在（{new_install}）；不重复升级"),
        ));
    }
    // 依赖检查：把当前 active 外其它记录视为可用
    let mut dep_records: Vec<Value> = records
        .iter()
        .filter(|r| s(r, "id") != Some(cur_install.as_str()))
        .cloned()
        .collect();
    dep_records.push(active.clone()); // 自身旧版本仅满足自身 requires 不现实；保留供同 id 依赖
    check_requires(&cand, &dep_records)?;
    let target_store = store_path(root, &new_install);
    if target_store.exists() {
        return Err(err(
            "NF-PKG-011",
            format!("store 目标已存在（不覆盖）：{}", target_store.display()),
        ));
    }
    let stage = staging_for(root, &format!("upgrade-{new_install}"))?;
    let previous_obj = json!({"version": cur_ver, "digest": cur_digest, "install_id": cur_install});
    let new_rec = make_record(&cand, &new_install, &sd, &at, &by, previous_obj);
    ensure_schema("nf-package-install", &new_rec)?;
    let mut old_after = active.clone();
    old_after["installed"]["state"] = Value::String("upgraded".to_string());
    old_after["upgraded_to"] = Value::String(new_install.clone());
    let nd = install_digest_of(&old_after);
    old_after["install_digest"] = Value::String(nd);
    ensure_schema("nf-package-install", &old_after)?;
    let old_rp = rec_path(root, &cur_install);
    let old_bytes = fs::read(&old_rp).map_err(|e| err("NF-PKG-011", format!("读取旧安装记录失败：{e}")))?;
    let mut moved = false;
    let mut new_written = false;
    let mut old_written = false;
    let res: Result<(), CoreError> = (|| {
        fs::create_dir_all(&stage).map_err(|e| err("NF-PKG-011", format!("创建 staging 失败：{e}")))?;
        write_package_files(&cand.actual, &stage, "NF-PKG-011")?;
        fs::create_dir_all(store_dir(root)).map_err(|e| err("NF-PKG-011", format!("创建 store 目录失败：{e}")))?;
        fs::rename(&stage, &target_store).map_err(|e| err("NF-PKG-011", format!("staging→store 改名失败：{e}")))?;
        moved = true;
        write_atomic(&rec_path(root, &new_install), &canonical_bytes(&new_rec).unwrap_or_default(), "NF-PKG-011")?;
        new_written = true;
        write_atomic(&old_rp, &canonical_bytes(&old_after).unwrap_or_default(), "NF-PKG-011")?;
        old_written = true;
        let ev = audit_event(
            "upgrade", &at, &by, &record_package_meta(&cand),
            &json!({"kind": cand.src_kind, "location": cand.location, "digest": sd}),
            &new_rec["signature"], Some(&new_install),
            json!({"id": cand.id, "version": cur_ver, "digest": cur_digest}),
            json!({"id": cand.id, "version": cand.version, "digest": cand.digest}), vec![],
        );
        write_audit(root, &ev, "NF-PKG-011")?;
        Ok(())
    })();
    if let Err(e) = res {
        if old_written {
            let _ = write_atomic(&old_rp, &old_bytes, "NF-PKG-011");
        }
        if new_written {
            let _ = fs::remove_file(rec_path(root, &new_install));
        }
        if moved {
            let _ = fs::remove_dir_all(&target_store);
        }
        let _ = fs::remove_dir_all(&stage);
        return Err(if e.code == "NF-PKG-011" {
            e
        } else {
            err("NF-PKG-011", format!("升级失败（已回滚，旧安装保持原状）：{}", e.message))
        });
    }
    let ev = audit_event(
        "upgrade", &at, &by, &record_package_meta(&cand),
        &json!({"kind": cand.src_kind, "location": cand.location, "digest": sd}),
        &new_rec["signature"], Some(&new_install),
        json!({"id": cand.id, "version": cur_ver, "digest": cur_digest}),
        json!({"id": cand.id, "version": cand.version, "digest": cand.digest}), vec![],
    );
    let records_after: Vec<Value> = records
        .iter()
        .map(|r| {
            if s(r, "id") == Some(cur_install.as_str()) {
                old_after.clone()
            } else {
                r.clone()
            }
        })
        .chain(std::iter::once(new_rec.clone()))
        .collect();
    let (viewp, warns) = rebuild_view_best_effort(root, req, &records_after);
    let out = json!({
        "schema": OP_VALUE, "action": "upgrade", "ok": true,
        "id": cand.id, "version": cand.version, "from_version": cur_ver,
        "already": false, "record": new_rec, "previous_record": old_after,
        "removed": Value::Null, "audit": ev,
        "warnings": warns, "dependents": [],
        "local_repo": viewp,
        "lock_advisory": {"changed": false, "message": LOCK_ADVISORY}
    });
    ensure_schema("nf-package-operation", &out)?;
    Ok((0, out))
}

// ------------------------------------------------------------------ op: uninstall

pub fn package_uninstall_op(req: &Value) -> OpOutcome {
    let root_s = req_root_str(req)?;
    let root = Path::new(root_s);
    require_root_exists(root)?;
    let id = opt_str(req, "id")?.filter(|x| !x.is_empty())
        .ok_or_else(|| err("NF-PKG-001", "package-uninstall 需要 id"))?;
    let version = opt_str(req, "version")?;
    if !opt_bool(req, "confirm")? {
        return Err(err(
            "NF-PKG-010",
            "卸载需显式确认（--confirm / MCP consent=true）；无确认零副作用",
        ));
    }
    let (at, by) = (
        opt_str(req, "at")?.filter(|x| !x.is_empty()).map(str::to_string).unwrap_or_else(now_iso),
        opt_str(req, "by")?.filter(|x| !x.is_empty()).unwrap_or("local-user").to_string(),
    );
    let ack = opt_bool(req, "ack_dependents")?;
    let _lock = acquire_lock(root)?;
    let records = load_records(root)?;
    let target: Option<Value> = match version {
        Some(v) => records
            .iter()
            .find(|r| {
                r.pointer("/package/id").and_then(Value::as_str) == Some(id)
                    && r.pointer("/package/version").and_then(Value::as_str) == Some(v)
            })
            .cloned(),
        None => active_record(&records, id).cloned(),
    };
    let Some(target) = target else {
        return Err(err(
            "NF-PKG-012",
            match version {
                Some(v) => format!("没有安装记录 {id}@{v}（或已卸载）"),
                None => format!("{id} 没有当前（state=installed）安装记录；旧版本请带 --version"),
            },
        ));
    };
    let deps = dependents_of(&target, &records);
    if !deps.is_empty() && !ack {
        let names: Vec<String> = deps
            .iter()
            .map(|d| format!("{}@{}", s(d, "id").unwrap_or("?"), s(d, "version").unwrap_or("?")))
            .collect();
        return Err(err(
            "NF-PKG-013",
            format!(
                "卸载被依赖者阻止：{} 依赖 {}；先升级/卸载依赖者，或显式 --ack-dependents（只删本包，不动依赖者）",
                names.join("，"),
                id
            ),
        ));
    }
    let install_id = s(&target, "id").unwrap_or("").to_string();
    let pkg = target.get("package").cloned().unwrap_or(json!({}));
    let rpath = rec_path(root, &install_id);
    let store = store_path(root, &install_id);
    let disposed = staging_for(root, &format!("rm-{install_id}"))?;
    let mut record_moved = false;
    let mut store_moved = false;
    let res: Result<(), CoreError> = (|| {
        fs::create_dir_all(&disposed).map_err(|e| err("NF-PKG-014", format!("创建 staging 失败：{e}")))?;
        if rpath.exists() {
            fs::rename(&rpath, &disposed.with_extension("record.bak"))
                .map_err(|e| err("NF-PKG-014", format!("移走安装记录失败：{e}")))?;
            record_moved = true;
        }
        if store.exists() {
            fs::create_dir_all(disposed.parent().unwrap_or_else(|| Path::new(".")))
                .map_err(|e| err("NF-PKG-014", format!("创建 staging 失败：{e}")))?;
            fs::rename(&store, &disposed.join("store"))
                .map_err(|e| err("NF-PKG-014", format!("移走已装内容失败：{e}")))?;
            store_moved = true;
        }
        let ev = audit_event(
            "uninstall", &at, &by, &pkg,
            &target.get("source").cloned().unwrap_or(json!({})),
            &target.get("signature").cloned().unwrap_or(json!({})),
            Some(&install_id),
            json!({"id": s(&pkg, "id").unwrap_or(""), "version": s(&pkg, "version").unwrap_or(""), "digest": s(&pkg, "digest").unwrap_or("")}),
            Value::Null, deps.clone(),
        );
        write_audit(root, &ev, "NF-PKG-014")?;
        Ok(())
    })();
    if let Err(e) = res {
        // 回滚：恢复记录与 store（旧状态保持）
        if record_moved {
            let _ = fs::rename(disposed.with_extension("record.bak"), &rpath);
        }
        if store_moved {
            let _ = fs::rename(disposed.join("store"), &store);
        }
        let _ = fs::remove_dir_all(&disposed);
        return Err(if e.code == "NF-PKG-014" {
            e
        } else {
            err("NF-PKG-014", format!("卸载失败（已回滚，旧状态保持）：{}", e.message))
        });
    }
    let _ = fs::remove_file(disposed.with_extension("record.bak"));
    let _ = fs::remove_dir_all(&disposed);
    let ev = audit_event(
        "uninstall", &at, &by, &pkg,
        &target.get("source").cloned().unwrap_or(json!({})),
        &target.get("signature").cloned().unwrap_or(json!({})),
        Some(&install_id),
        json!({"id": s(&pkg, "id").unwrap_or(""), "version": s(&pkg, "version").unwrap_or(""), "digest": s(&pkg, "digest").unwrap_or("")}),
        Value::Null, deps.clone(),
    );
    let removed_files: Vec<String> = target
        .get("files")
        .and_then(Value::as_array)
        .map(|a| a.iter().filter_map(|f| s(f, "path").map(str::to_string)).collect())
        .unwrap_or_default();
    let records_after: Vec<Value> = records
        .iter()
        .filter(|r| s(r, "id") != Some(install_id.as_str()))
        .cloned()
        .collect();
    let (viewp, mut warns) = rebuild_view_best_effort(root, req, &records_after);
    if !deps.is_empty() {
        warns.push(issue(
            "NF-PKG-020",
            "$.dependents",
            format!("已按 ack_dependents 卸载；{} 个依赖者保持原样（未删/未回滚）", deps.len()),
            "检查依赖者 require；重新安装该包或升级依赖者",
        ));
    }
    let out = json!({
        "schema": OP_VALUE, "action": "uninstall", "ok": true,
        "id": s(&pkg, "id").unwrap_or(id), "version": s(&pkg, "version").unwrap_or(""),
        "from_version": Value::Null, "already": false,
        "record": Value::Null, "previous_record": target,
        "removed": {
            "install_id": install_id,
            "path": target.pointer("/installed/path").and_then(Value::as_str).unwrap_or(""),
            "record_path": format!("packages/installed/{install_id}.json"),
            "files": removed_files
        },
        "audit": ev, "warnings": warns, "dependents": deps,
        "local_repo": viewp,
        "lock_advisory": {"changed": false, "message": "旧单与旧锁不变；卸载只删该安装记录与它自己的文件，不回滚其它已装内容"}
    });
    ensure_schema("nf-package-operation", &out)?;
    Ok((0, out))
}

// ------------------------------------------------------------------ op: audit list

pub fn package_audit_list_op(req: &Value) -> OpOutcome {
    let root = Path::new(req_root_str(req)?);
    require_root_exists(root)?;
    let audits = load_audits(root)?;
    let out = json!({
        "schema": AUDIT_LIST_VALUE,
        "root": norm_slashes(&root.to_string_lossy()),
        "count": audits.len(),
        "events": audits,
        "generated_at": now_iso()
    });
    ensure_schema("nf-package-audit-list", &out)?;
    Ok((0, out))
}

#[allow(dead_code)]
fn _use_helpers() {
    let _ = (first_issue_text(&[]), is_hex64(""), File::open("."));
}
