//! V6-16 能力快照 / 依赖锁（nf-run-lock/1）。
//!
//! op：run-lock-build / run-lock-verify / run-lock-upgrades / run-lock-apply-upgrades / run-lock-change。
//! 契约见 app/docs/CONTRACT.md §5.27；schema 见 app/schema/nf-run-lock*.schema.json。
//!
//! 纪律：
//! - lock_digest = canonical digest（去掉 lock_digest 与 created_at；packages/used/sources 排序规范）。
//! - 旧锁永不被升级重解析；升级提示只读；缺旧件/同版本异内容/篡改 fail-closed；换锁只走显式 confirm+reason。

use crate::canonical::{canonical_bytes, digest_value};
use crate::error::{CoreError, OpOutcome};
use crate::fsutil;
use crate::ops::{opt_bool, opt_str, req_str, req_value, usage};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

pub const LOCK_SCHEMA_NAME: &str = "nf-run-lock";

fn err(code: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg)
}

fn err_fix(code: &str, msg: impl Into<String>, fix: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg).with_fix(fix)
}

fn is_hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

fn issue_json(code: &str, path: &str, message: impl Into<String>, fix: &str, expected: Option<Value>, actual: Option<Value>) -> Value {
    let mut m = Map::new();
    m.insert("code".into(), json!(code));
    m.insert("path".into(), json!(path));
    m.insert("message".into(), json!(message.into()));
    m.insert("fix".into(), json!(fix));
    if let Some(e) = expected { m.insert("expected".into(), e); }
    if let Some(a) = actual { m.insert("actual".into(), a); }
    Value::Object(m)
}

fn semver_parts(s: &str) -> Option<(u64, u64, u64)> {
    let p: Vec<&str> = s.split('.').collect();
    if p.len() != 3 { return None; }
    let mut out = [0u64; 3];
    for (i, x) in p.iter().enumerate() {
        if x.is_empty() || !x.bytes().all(|c| c.is_ascii_digit()) { return None; }
        out[i] = x.parse::<u64>().ok()?;
    }
    Some((out[0], out[1], out[2]))
}

fn semver_relation(locked: &str, current: &str) -> &'static str {
    if locked == current { return "same"; }
    match (semver_parts(locked), semver_parts(current)) {
        (Some(a), Some(b)) => {
            if b.0 != a.0 { "major" } else if b.1 != a.1 { "minor" } else { "patch" }
        }
        _ => "unknown",
    }
}

fn is_newer(locked: &str, current: &str) -> bool {
    match (semver_parts(locked), semver_parts(current)) {
        (Some(a), Some(b)) => b > a,
        _ => false,
    }
}

struct RegInfo {
    digest: String,
    entries: Map<String, Value>,
}

fn registry_info() -> Result<RegInfo, CoreError> {
    let (exit, reg) = crate::capability::capability_registry_op(&json!({}))?;
    if exit != 0 {
        return Err(err("NF-LOCK-006", "读取能力注册表失败"));
    }
    let digest = reg.get("registry_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let mut entries = Map::new();
    if let Some(arr) = reg.get("entries").and_then(Value::as_array) {
        for e in arr {
            if let Some(n) = e.get("name").and_then(Value::as_str) {
                entries.insert(n.to_string(), e.clone());
            }
        }
    }
    Ok(RegInfo { digest, entries })
}

fn contract_digest(entries: &Map<String, Value>, name: &str) -> Result<String, CoreError> {
    let e = entries.get(name).ok_or_else(|| {
        err_fix("NF-LOCK-006", format!("能力名不在当前 registry：{name}"), "只引用 app/capability-registry.json 在册的能力名")
    })?;
    digest_value(e)
}

/// 内嵌全部 schema 的 canonical 摘要（稳定排序、无时间；随核心/schema 集合变化）。
pub fn schema_set_digest() -> &'static str {
    static D: OnceLock<String> = OnceLock::new();
    D.get_or_init(|| {
        // schema 中可能有浮点（canonical 禁浮点），所以用名称排序 + serde_json 稳定文本拼接的 sha256，
        // 仍只依赖内嵌 schema 集合、与时间/路径无关。
        let mut buf = String::new();
        for (k, v) in crate::schema::schemas().iter() {
            buf.push_str(k);
            buf.push('\n');
            buf.push_str(&serde_json::to_string(v).unwrap_or_default());
            buf.push('\n');
        }
        crate::canonical::sha256_hex(buf.as_bytes())
    })
}

/// 规范视图：packages/used/sources/unpinned 排序去重；同一 kind+id+version 不同 digest → NF-LOCK-004；
/// pack_set_lock 按嵌入 packs 重排并复算 set_digest；order_ref=null 视为缺省；pack_set_lock=null 移除。
/// 不含 lock_digest（由 seal 重新写入）；created_at 原样保留（不进 digest）。
pub fn normalize_lock(lock: &Value) -> Result<Value, CoreError> {
    let Some(obj) = lock.as_object() else {
        return Err(err("NF-LOCK-001", "运行锁顶层必须是 JSON object"));
    };
    let mut out = obj.clone();

    let mut pkgs: Vec<Value> = Vec::new();
    let mut seen: BTreeMap<(String, String, String), String> = BTreeMap::new();
    for p in obj.get("packages").and_then(Value::as_array).cloned().unwrap_or_default() {
        let kind = p.get("kind").and_then(Value::as_str).unwrap_or("").to_string();
        let id = p.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        let version = p.get("version").and_then(Value::as_str).unwrap_or("").to_string();
        let digest = p.get("digest").and_then(Value::as_str).unwrap_or("").to_string();
        let key = (kind.clone(), id.clone(), version.clone());
        if let Some(prev) = seen.get(&key) {
            if prev != &digest {
                return Err(err_fix(
                    "NF-LOCK-004",
                    format!("同版本异内容冲突：{kind} {id}@{version} 有两个 digest（{prev} / {digest}）"),
                    "确认哪份内容正确；禁止把同版本不同内容当作同一锁",
                ));
            }
        } else {
            seen.insert(key, digest.clone());
        }
        let mut clean = Map::new();
        clean.insert("kind".into(), json!(kind));
        clean.insert("id".into(), json!(id));
        clean.insert("version".into(), json!(version));
        clean.insert("digest".into(), json!(digest));
        if let Some(t) = p.get("tree").and_then(Value::as_str) {
            if is_hex64(t) { clean.insert("tree".into(), json!(t)); }
        }
        pkgs.push(Value::Object(clean));
    }
    pkgs.sort_by(|a, b| {
        let ka = (a["kind"].as_str().unwrap_or("").to_string(), a["id"].as_str().unwrap_or("").to_string(), a["version"].as_str().unwrap_or("").to_string(), a["digest"].as_str().unwrap_or("").to_string());
        let kb = (b["kind"].as_str().unwrap_or("").to_string(), b["id"].as_str().unwrap_or("").to_string(), b["version"].as_str().unwrap_or("").to_string(), b["digest"].as_str().unwrap_or("").to_string());
        ka.cmp(&kb)
    });
    pkgs.dedup();
    out.insert("packages".into(), Value::Array(pkgs));

    // pack_set_lock：保持原 root/packs 内容但排序并复算 set_digest（篡改它仍会改变摘要）
    if let Some(psl) = obj.get("pack_set_lock") {
        if psl.is_object() {
            let root = psl.get("root").and_then(Value::as_str).unwrap_or("nf-run-lock").to_string();
            let mut rows: Vec<Value> = Vec::new();
            for p in psl.get("packs").and_then(Value::as_array).cloned().unwrap_or_default() {
                rows.push(json!({
                    "id": p.get("id").and_then(Value::as_str).unwrap_or(""),
                    "version": p.get("version").and_then(Value::as_str).unwrap_or(""),
                    "tree": p.get("tree").and_then(Value::as_str).unwrap_or(""),
                }));
            }
            rows.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
            let sd = digest_value(&Value::Array(rows.clone()))?;
            out.insert("pack_set_lock".into(), json!({
                "schema": "nf-pack-set-lock/1",
                "root": if root.is_empty() { "nf-run-lock".to_string() } else { root },
                "packs": rows,
                "set_digest": sd,
            }));
        } else if psl.is_null() {
            out.remove("pack_set_lock");
        }
    }

    // capabilities.used 排序去重；同名不同契约 → 冲突
    if let Some(caps) = obj.get("capabilities").and_then(Value::as_object) {
        let mut used: Vec<Value> = Vec::new();
        let mut seen_used: BTreeMap<String, String> = BTreeMap::new();
        for u in caps.get("used").and_then(Value::as_array).cloned().unwrap_or_default() {
            let name = u.get("name").and_then(Value::as_str).unwrap_or("").to_string();
            let cd = u.get("contract_digest").and_then(Value::as_str).unwrap_or("").to_string();
            if let Some(prev) = seen_used.get(&name) {
                if prev != &cd {
                    return Err(err_fix("NF-LOCK-008", format!("能力契约冲突：{name} 有两个 contract_digest"), "同一能力只能有一个契约摘要；重新生成锁"));
                }
            } else {
                seen_used.insert(name.clone(), cd.clone());
            }
            used.push(json!({"name": name, "contract_digest": cd}));
        }
        used.sort_by(|a, b| (a["name"].as_str().unwrap_or(""), a["contract_digest"].as_str().unwrap_or("")).cmp(&(b["name"].as_str().unwrap_or(""), b["contract_digest"].as_str().unwrap_or(""))));
        used.dedup();
        let mut c2 = caps.clone();
        c2.insert("used".into(), Value::Array(used));
        out.insert("capabilities".into(), Value::Object(c2));
    }

    // V6-22：可选 datasets[]（数据槽位数据集摘要）——规范化排序去重，参与 lock_digest。
    if let Some(ds) = obj.get("datasets").and_then(Value::as_array) {
        let mut rows: Vec<Value> = Vec::new();
        for d in ds {
            let mut clean = Map::new();
            clean.insert("id".into(), json!(d.get("id").and_then(Value::as_str).unwrap_or("")));
            clean.insert("slot".into(), json!(d.get("slot").and_then(Value::as_str).unwrap_or("")));
            for key in ["dataset_digest", "schema_digest", "rows_digest", "contract_digest"] {
                clean.insert(key.into(), json!(d.get(key).and_then(Value::as_str).unwrap_or("")));
            }
            if let Some(v) = d.get("contract_id").and_then(Value::as_str) { clean.insert("contract_id".into(), json!(v)); }
            if let Some(v) = d.get("contract_version").and_then(Value::as_str) { clean.insert("contract_version".into(), json!(v)); }
            if let Some(n) = d.get("row_count").and_then(Value::as_u64) { clean.insert("row_count".into(), json!(n)); }
            rows.push(Value::Object(clean));
        }
        rows.sort_by(|a, b| {
            (a["slot"].as_str().unwrap_or(""), a["id"].as_str().unwrap_or(""), a["dataset_digest"].as_str().unwrap_or(""))
                .cmp(&(b["slot"].as_str().unwrap_or(""), b["id"].as_str().unwrap_or(""), b["dataset_digest"].as_str().unwrap_or("")))
        });
        rows.dedup();
        out.insert("datasets".into(), Value::Array(rows));
    }

    if let Some(srcs) = obj.get("sources").and_then(Value::as_array) {
        let mut s: Vec<String> = srcs.iter().filter_map(Value::as_str).map(|x| x.to_string()).collect();
        s.sort();
        s.dedup();
        out.insert("sources".into(), Value::Array(s.into_iter().map(Value::String).collect()));
    }

    // V6-38：可选 input_fingerprints[]（按 slot 的输入内容指纹摘要）——排序去重并参与 lock_digest。
    if let Some(fps) = obj.get("input_fingerprints").and_then(Value::as_array) {
        let mut rows: Vec<Value> = Vec::new();
        for f in fps {
            let mut clean = Map::new();
            clean.insert("slot".into(), json!(f.get("slot").and_then(Value::as_str).unwrap_or("")));
            clean.insert("kind".into(), json!(f.get("kind").and_then(Value::as_str).unwrap_or("")));
            clean.insert("digest".into(), json!(f.get("digest").and_then(Value::as_str).unwrap_or("")));
            clean.insert("bytes".into(), json!(f.get("bytes").and_then(Value::as_u64).unwrap_or(0)));
            for key in ["uri", "source", "dataset_digest"] {
                if let Some(v) = f.get(key) {
                    if !v.is_null() { clean.insert(key.into(), v.clone()); }
                }
            }
            rows.push(Value::Object(clean));
        }
        rows.sort_by(|a, b| {
            (a["slot"].as_str().unwrap_or(""), a["kind"].as_str().unwrap_or(""), a["digest"].as_str().unwrap_or(""))
                .cmp(&(b["slot"].as_str().unwrap_or(""), b["kind"].as_str().unwrap_or(""), b["digest"].as_str().unwrap_or("")))
        });
        rows.dedup();
        out.insert("input_fingerprints".into(), Value::Array(rows));
    }

    if let Some(unp) = obj.get("unpinned").and_then(Value::as_array) {
        let mut rows: Vec<Value> = unp.iter().map(|u| json!({
            "kind": u.get("kind").and_then(Value::as_str).unwrap_or(""),
            "id": u.get("id").and_then(Value::as_str).unwrap_or(""),
            "version": u.get("version").and_then(Value::as_str).unwrap_or(""),
            "reason": u.get("reason").and_then(Value::as_str).unwrap_or("declared_without_digest"),
        })).collect();
        rows.sort_by(|a, b| {
            (a["kind"].as_str().unwrap_or(""), a["id"].as_str().unwrap_or(""), a["version"].as_str().unwrap_or(""), a["reason"].as_str().unwrap_or(""))
                .cmp(&(b["kind"].as_str().unwrap_or(""), b["id"].as_str().unwrap_or(""), b["version"].as_str().unwrap_or(""), b["reason"].as_str().unwrap_or("")))
        });
        rows.dedup();
        out.insert("unpinned".into(), Value::Array(rows));
    }

    if obj.get("order_ref").map(Value::is_null).unwrap_or(false) {
        out.remove("order_ref");
    }
    out.remove("lock_digest");
    Ok(Value::Object(out))
}

/// lock_digest = sha256(canonical(normalized - lock_digest - created_at))。
pub fn compute_lock_digest(normalized: &Value) -> Result<String, CoreError> {
    let mut body = normalized.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("lock_digest");
        o.remove("created_at");
    }
    digest_value(&body)
}

pub fn seal_lock(lock: &Value) -> Result<Value, CoreError> {
    let mut n = normalize_lock(lock)?;
    let d = compute_lock_digest(&n)?;
    n["lock_digest"] = json!(d);
    Ok(n)
}

/// V6-38：把已校验的 nf-input-fingerprint-lock/1 关联进 nf-run-lock/1。
/// 加入 input_lock_digest / input_lock_id / input_fingerprints[slot,kind,digest,bytes,...] 后重封。
/// 旧锁不含这些字段时不受影响；已有不同 input_lock_digest → NF-FPR-032。
pub fn attach_input_lock(lock: &Value, input_lock: &Value) -> Result<Value, CoreError> {
    let d = crate::input_lock::require_valid_lock(input_lock)?;
    if let Some(prev) = lock.get("input_lock_digest").and_then(Value::as_str) {
        if prev != d {
            return Err(err_fix("NF-FPR-032", format!("run-lock 已有不同 input_lock_digest：{prev} vs {d}"), "用同一 input_lock 重新生成 run-lock；旧锁不静默换输入指纹"));
        }
    }
    let mut fps: Vec<Value> = Vec::new();
    for e in input_lock.get("entries").and_then(Value::as_array).cloned().unwrap_or_default() {
        let mut row = Map::new();
        for key in ["slot", "kind", "uri", "digest", "bytes", "source", "dataset_digest"] {
            if let Some(v) = e.get(key) {
                if !v.is_null() { row.insert(key.into(), v.clone()); }
            }
        }
        fps.push(Value::Object(row));
    }
    let mut doc = lock.clone();
    if let Some(o) = doc.as_object_mut() { o.remove("lock_digest"); }
    doc["input_lock_digest"] = json!(d);
    doc["input_lock_id"] = input_lock.get("id").cloned().unwrap_or(Value::Null);
    doc["input_fingerprints"] = Value::Array(fps);
    let sealed = seal_lock(&doc)?;
    if let Some(i) = validate(LOCK_SCHEMA_NAME, &sealed).into_iter().next() {
        return Err(err_fix("NF-FPR-032", format!("带输入指纹的运行锁未过 nf-run-lock/1 自检：{}（path={}）", i.message, i.path), "核对 input_lock entries；不要手编"));
    }
    Ok(sealed)
}

/// V6-41：把已校验的 nf-environment-fingerprint/1 关联进 nf-run-lock/1（可选 environment 字段）。
/// 加入/替换 environment 后重封（进 lock_digest）；已有不同 environment_digest → NF-ENV-011，不静默换。
pub fn attach_environment(lock: &Value, environment: &Value) -> Result<Value, CoreError> {
    let (digest, _id) = crate::environment::require_valid_fingerprint(environment)?;
    if let Some(prev) = lock.get("environment").filter(|v| v.is_object()) {
        let prev_digest = prev.get("environment_digest").and_then(Value::as_str).unwrap_or("");
        if prev_digest != digest {
            return Err(err_fix("NF-ENV-011", format!("run-lock 已有不同 environment_digest：{prev_digest} vs {digest}"), "用同一环境指纹重新 run-lock-build；旧锁不静默换环境指纹"));
        }
    }
    let mut doc = lock.clone();
    if let Some(o) = doc.as_object_mut() { o.remove("lock_digest"); }
    doc["environment"] = environment.clone();
    let sealed = seal_lock(&doc)?;
    if let Some(i) = validate(LOCK_SCHEMA_NAME, &sealed).into_iter().next() {
        return Err(err_fix("NF-ENV-011", format!("带环境指纹的运行锁未过 nf-run-lock/1 自检：{}（path={}）", i.message, i.path), "核对 environment 指纹；不要手编"));
    }
    Ok(sealed)
}

/// V6-44：把已校验的 nf-runtime-variables/1 关联进 nf-run-lock/1（可选 runtime_variables 字段）。
/// 必须全部 frozen=true（NF-VAR-011）；已有不同 variables_digest → NF-VAR-010，不静默替换。
pub fn attach_runtime_variables(lock: &Value, runtime_variables: &Value) -> Result<Value, CoreError> {
    let (digest, _id) = crate::runtime_variables::require_valid_manifest(runtime_variables)?;
    crate::runtime_variables::require_all_frozen(runtime_variables)?;
    if let Some(prev) = lock.get("runtime_variables").filter(|v| v.is_object()) {
        let prev_digest = prev.get("variables_digest").and_then(Value::as_str).unwrap_or("");
        if prev_digest != digest {
            return Err(err_fix("NF-VAR-010", format!("run-lock 已有不同 variables_digest：{prev_digest} vs {digest}"), "用同一运行时变量清单重新 run-lock-build；旧锁不静默换运行时变量"));
        }
    }
    let mut doc = lock.clone();
    if let Some(o) = doc.as_object_mut() { o.remove("lock_digest"); }
    doc["runtime_variables"] = runtime_variables.clone();
    let sealed = seal_lock(&doc)?;
    if let Some(i) = validate(LOCK_SCHEMA_NAME, &sealed).into_iter().next() {
        return Err(err_fix("NF-VAR-010", format!("带运行时变量清单的运行锁未过 nf-run-lock/1 自检：{}（path={}）", i.message, i.path), "核对 runtime_variables 清单；不要手编"));
    }
    Ok(sealed)
}

// ---------------------------------------------------------------- build

#[derive(Default)]
struct PkgAcc {
    map: BTreeMap<(String, String, String), (String, Option<String>)>,
    unpinned: BTreeSet<(String, String, String, String)>,
}

impl PkgAcc {
    fn add(&mut self, kind: &str, id: &str, version: &str, digest: Option<&str>, tree: Option<&str>) -> Result<(), CoreError> {
        if id.is_empty() { return Ok(()); }
        let dg = digest.map(|s| s.trim()).filter(|s| !s.is_empty());
        let Some(dg) = dg else {
            self.unpinned.insert((kind.to_string(), id.to_string(), version.to_string(), "declared_without_digest".to_string()));
            return Ok(());
        };
        if !is_hex64(dg) {
            return Err(err_fix("NF-LOCK-005", format!("依赖 {kind} {id}@{version} 的 digest 非法（须 64 位小写十六进制）：{dg}"), "在 recipe/plan 中给真实内容摘要；不能用占位值或 latest"));
        }
        let key = (kind.to_string(), id.to_string(), version.to_string());
        let tv = tree.filter(|t| is_hex64(t)).map(|t| t.to_string());
        if let Some((prev, prev_tree)) = self.map.get_mut(&key) {
            if prev != dg {
                return Err(err_fix("NF-LOCK-004", format!("依赖声明冲突：{kind} {id}@{version} 有两个 digest（{prev} / {dg}）"), "确认 recipe/plan 指向同一份内容；同版本异内容不得当同一锁"));
            }
            if prev_tree.is_none() { *prev_tree = tv; }
        } else {
            self.map.insert(key, (dg.to_string(), tv));
        }
        Ok(())
    }

    fn packages(&self) -> Vec<Value> {
        let mut rows: Vec<Value> = Vec::new();
        for ((kind, id, version), (dg, tree)) in &self.map {
            let mut m = Map::new();
            m.insert("kind".into(), json!(kind));
            m.insert("id".into(), json!(id));
            m.insert("version".into(), json!(version));
            m.insert("digest".into(), json!(dg));
            if let Some(t) = tree { m.insert("tree".into(), json!(t)); }
            rows.push(Value::Object(m));
        }
        rows.sort_by(|a, b| {
            (a["kind"].as_str().unwrap_or(""), a["id"].as_str().unwrap_or(""), a["version"].as_str().unwrap_or(""), a["digest"].as_str().unwrap_or(""))
                .cmp(&(b["kind"].as_str().unwrap_or(""), b["id"].as_str().unwrap_or(""), b["version"].as_str().unwrap_or(""), b["digest"].as_str().unwrap_or("")))
        });
        rows
    }
}

/// 从 order（以及可选 recipe / plan）构造规范 nf-run-lock/1（含 lock_digest）。
pub fn build_lock_value(order: Option<&Value>, recipe: Option<&Value>, plan: Option<&Value>, catalog: Option<&Value>, used: &[String], at: Option<&str>) -> Result<Value, CoreError> {
    build_lock_value_with_datasets(order, recipe, plan, catalog, used, at, None)
}

/// V6-22：带可选 datasets 的运行锁构建（run-lock-build 请求可带 datasets[]，进 lock_digest）。
pub fn build_lock_value_with_datasets(order: Option<&Value>, recipe: Option<&Value>, plan: Option<&Value>, catalog: Option<&Value>, used: &[String], at: Option<&str>, datasets: Option<&[Value]>) -> Result<Value, CoreError> {
    let reg = registry_info()?;
    if reg.digest.is_empty() {
        return Err(err("NF-LOCK-006", "当前能力注册表缺 registry_digest"));
    }
    let mut acc = PkgAcc::default();
    let mut sources: BTreeSet<String> = BTreeSet::new();
    sources.insert(format!("nf://capability-registry/{}", reg.digest));

    let mut order_ref: Option<Value> = None;
    if let Some(o) = order {
        if let Some(oid) = o.get("id").and_then(Value::as_str) {
            let rev = o.get("revision").and_then(Value::as_i64).unwrap_or(1);
            let cd = digest_value(o)?;
            order_ref = Some(json!({"order_id": oid, "revision": rev, "canonical_digest": cd}));
            sources.insert(format!("nf://order/{oid}@r{rev}"));
        }
        if let Some(rref) = o.get("recipe").filter(|r| r.is_object()) {
            let rid = rref.get("id").and_then(Value::as_str).unwrap_or("");
            let rv = rref.get("version").and_then(Value::as_str).unwrap_or("");
            let rd = rref.get("digest").and_then(Value::as_str).unwrap_or("");
            if !rid.is_empty() { sources.insert(format!("nf://recipe/{rid}@{rv}#{rd}")); }
            if let Some(r) = recipe {
                let got = digest_value(r)?;
                if !rd.is_empty() && got != rd {
                    return Err(err_fix("NF-LOCK-016", format!("recipe 快照 digest 与 order.recipe.digest 不一致：expected {rd} actual {got}"), "用与 order 冻结引用一致的 recipe 快照构建锁；不要用相近版本"));
                }
            }
        }
    }

    // recipe.refs → packages
    if let Some(r) = recipe {
        if let Some(refs) = r.get("refs") {
            if let Some(p) = refs.get("pack").filter(|v| v.is_object()) {
                let id = p.get("id").and_then(Value::as_str).unwrap_or("");
                let ver = p.get("version").and_then(Value::as_str).unwrap_or("");
                let tree = p.get("tree").and_then(Value::as_str);
                acc.add("pack", id, ver, tree, tree)?;
            }
            if let Some(p) = refs.get("protocol").filter(|v| v.is_object()) {
                acc.add("protocol", p.get("id").and_then(Value::as_str).unwrap_or(""), p.get("version").and_then(Value::as_str).unwrap_or(""), p.get("digest").and_then(Value::as_str), None)?;
            }
            for m in refs.get("modules").and_then(Value::as_array).cloned().unwrap_or_default() {
                acc.add("module", m.get("id").and_then(Value::as_str).unwrap_or(""), m.get("version").and_then(Value::as_str).unwrap_or(""), m.get("digest").and_then(Value::as_str), None)?;
            }
            for a in refs.get("assets").and_then(Value::as_array).cloned().unwrap_or_default() {
                let id = a.get("key").or_else(|| a.get("id")).and_then(Value::as_str).unwrap_or("");
                acc.add("asset", id, a.get("version").and_then(Value::as_str).unwrap_or(""), a.get("digest").and_then(Value::as_str), None)?;
            }
        }
    }

    // plan → modules/assets/pipeline source
    if let Some(pl) = plan {
        let pd = digest_value(pl)?;
        sources.insert(format!("nf://plan/{pd}"));
        if let Some(pipe) = pl.get("pipeline").filter(|v| v.is_object()) {
            let pid = pipe.get("id").and_then(Value::as_str).unwrap_or("");
            let pv = pipe.get("version").and_then(Value::as_str).unwrap_or("");
            let pg = pipe.get("digest").and_then(Value::as_str).unwrap_or("");
            if !pid.is_empty() { sources.insert(format!("nf://pipeline/{pid}@{pv}#{pg}")); }
        }
        for m in pl.get("modules").and_then(Value::as_array).cloned().unwrap_or_default() {
            let id = m.get("id").or_else(|| m.get("name")).and_then(Value::as_str).unwrap_or("");
            acc.add("module", id, m.get("version").and_then(Value::as_str).unwrap_or(""), m.get("digest").and_then(Value::as_str), None)?;
        }
        for a in pl.get("assets").and_then(Value::as_array).cloned().unwrap_or_default() {
            let id = a.get("key").or_else(|| a.get("id")).and_then(Value::as_str).unwrap_or("");
            acc.add("asset", id, a.get("version").and_then(Value::as_str).unwrap_or(""), a.get("digest").and_then(Value::as_str), None)?;
        }
    }

    if let Some(cat) = catalog {
        if let Some(i) = validate("nf-run-lock-catalog", cat).into_iter().next() {
            return Err(err_fix("NF-LOCK-014", format!("catalog 不满足 nf-run-lock-catalog/1：{}（path={}）", i.message, i.path), "按 schema 修正 catalog.json；每项必须有 kind/id/version/digest"));
        }
        let cd = digest_value(cat)?;
        sources.insert(format!("nf://catalog/{cd}"));
    }

    let packages = acc.packages();

    // capabilities.used
    let mut used_names: Vec<String> = used.to_vec();
    used_names.sort();
    used_names.dedup();
    let mut used_rows: Vec<Value> = Vec::new();
    for name in &used_names {
        let cd = contract_digest(&reg.entries, name)?;
        used_rows.push(json!({"name": name, "contract_digest": cd}));
    }

    let mut doc = Map::new();
    doc.insert("schema".into(), json!("nf-run-lock/1"));
    if let Some(or) = order_ref { doc.insert("order_ref".into(), or); }
    doc.insert("packages".into(), Value::Array(packages.clone()));
    doc.insert("capabilities".into(), json!({"registry_digest": reg.digest, "used": used_rows}));
    doc.insert("tool".into(), json!({"nf_app_core": crate::CORE_VERSION, "schema_set_digest": schema_set_digest()}));
    doc.insert("sources".into(), Value::Array(sources.into_iter().map(Value::String).collect()));
    if let Some(u) = acc.unpinned.iter().next() { let _ = u; }
    if !acc.unpinned.is_empty() {
        let rows: Vec<Value> = acc.unpinned.iter().map(|(k, id, v, reason)| json!({"kind": k, "id": id, "version": v, "reason": reason})).collect();
        doc.insert("unpinned".into(), Value::Array(rows));
    }
    // pack_set_lock 兼容视图（真实 nf-pack-set-lock/1；无 pack 时省略）
    let pack_rows: Vec<Value> = packages.iter().filter(|p| p["kind"] == "pack").map(|p| json!({
        "id": p["id"], "version": p["version"],
        "tree": p.get("tree").cloned().unwrap_or_else(|| p["digest"].clone()),
    })).collect();
    if !pack_rows.is_empty() {
        let mut rows = pack_rows;
        rows.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
        let sd = digest_value(&Value::Array(rows.clone()))?;
        let root = order.and_then(|o| o.get("id")).and_then(Value::as_str).unwrap_or("nf-run-lock").to_string();
        doc.insert("pack_set_lock".into(), json!({
            "schema": "nf-pack-set-lock/1", "root": root, "packs": rows, "set_digest": sd,
        }));
    }
    // V6-22：可选 datasets[]（nf-dataset/1 或已简化的摘要项）→ 只保留摘要字段进锁，参与 lock_digest。
    if let Some(ds_list) = datasets {
        let mut rows: Vec<Value> = Vec::new();
        for d in ds_list {
            let id = d.get("id").and_then(Value::as_str).unwrap_or("");
            let dg = d.get("dataset_digest").and_then(Value::as_str).unwrap_or("");
            let sd = d.get("schema_digest").and_then(Value::as_str).unwrap_or("");
            let rd = d.get("rows_digest").and_then(Value::as_str).unwrap_or("");
            let slot = d.get("slot").and_then(Value::as_str).unwrap_or("");
            if id.is_empty() || dg.len() != 64 || sd.len() != 64 || rd.len() != 64 || slot.is_empty() {
                return Err(err_fix("NF-LOCK-017", "datasets[] 项缺少 id/slot/dataset_digest/schema_digest/rows_digest（64hex）", "从 nf dataset show/list 取 nf-dataset/1（含摘要字段）再放进 datasets[]；不要手编摘要"));
            }
            let mut row = Map::new();
            row.insert("id".into(), json!(id));
            row.insert("slot".into(), json!(slot));
            row.insert("dataset_digest".into(), json!(dg));
            row.insert("schema_digest".into(), json!(sd));
            row.insert("rows_digest".into(), json!(rd));
            if let Some(v) = d.get("contract_digest").and_then(Value::as_str) { if v.len() == 64 { row.insert("contract_digest".into(), json!(v)); } }
            if let Some(v) = d.get("contract_id").and_then(Value::as_str) { row.insert("contract_id".into(), json!(v)); }
            if let Some(v) = d.get("contract_version").and_then(Value::as_str) { row.insert("contract_version".into(), json!(v)); }
            if let Some(n) = d.get("row_count").and_then(Value::as_u64) { if n >= 1 { row.insert("row_count".into(), json!(n)); } }
            rows.push(Value::Object(row));
        }
        rows.sort_by(|a, b| {
            (a["slot"].as_str().unwrap_or(""), a["id"].as_str().unwrap_or(""), a["dataset_digest"].as_str().unwrap_or(""))
                .cmp(&(b["slot"].as_str().unwrap_or(""), b["id"].as_str().unwrap_or(""), b["dataset_digest"].as_str().unwrap_or("")))
        });
        rows.dedup();
        if !rows.is_empty() {
            doc.insert("datasets".into(), Value::Array(rows));
        }
    }
    if let Some(a) = at.filter(|s| !s.is_empty()) { doc.insert("created_at".into(), json!(a)); }

    let sealed = seal_lock(&Value::Object(doc))?;
    if let Some(i) = validate(LOCK_SCHEMA_NAME, &sealed).into_iter().next() {
        return Err(err_fix("NF-LOCK-001", format!("生成的 nf-run-lock/1 未过自检：{}（path={}）", i.message, i.path), "核对 order/recipe/plan 的依赖声明；不要手编锁"));
    }
    Ok(sealed)
}

// ---------------------------------------------------------------- verify

struct CatalogView<'a> {
    entries: BTreeMap<(String, String, String), Vec<&'a Value>>,
}

fn catalog_view(cat: &Value) -> CatalogView<'_> {
    let mut entries: BTreeMap<(String, String, String), Vec<&Value>> = BTreeMap::new();
    for p in cat.get("packages").and_then(Value::as_array).cloned().unwrap_or_default().iter() {
        let _ = p;
    }
    if let Some(arr) = cat.get("packages").and_then(Value::as_array) {
        for p in arr {
            let key = (
                p.get("kind").and_then(Value::as_str).unwrap_or("").to_string(),
                p.get("id").and_then(Value::as_str).unwrap_or("").to_string(),
                p.get("version").and_then(Value::as_str).unwrap_or("").to_string(),
            );
            entries.entry(key).or_default().push(p);
        }
    }
    CatalogView { entries }
}

/// 与 V6-10 provenance/derive_pre_run_order 同口径：run 前 order 快照的 canonical digest。
/// lock.order_ref.canonical_digest 绑定 run 前快照（不绑定含本次 run_ref.lock_digest 的最终 order，避免自引用）。
fn pre_run_digest(order: &Value) -> Option<String> {
    let mut pre = order.clone();
    {
        let runs = pre.get_mut("runs")?.as_array_mut()?;
        runs.pop()?;
    }
    {
        let hist = pre.get_mut("history")?.as_array_mut()?;
        let ev = hist.last()?.clone();
        if ev.get("action").and_then(Value::as_str) != Some("run_recorded") { return None; }
        hist.pop();
        let prev_at = hist.last()?.get("at")?.as_str()?.to_string();
        pre["updated_at"] = Value::String(prev_at);
    }
    digest_value(&pre).ok()
}

fn sha256_file(path: &Path) -> Option<String> {
    let bytes = fs::read(path).ok()?;
    Some(crate::canonical::sha256_hex(&bytes))
}

/// 只读校验核心：结构 + lock_digest 复算 + 规范化 + pack_set_lock 一致性 + registry/能力契约 + 可选 catalog/root/order。
pub fn verify_lock_report(lock: &Value, catalog: Option<&Value>, root: Option<&Path>, order: Option<&Value>) -> Value {
    let mut issues: Vec<Value> = Vec::new();
    let mut missing: Vec<Value> = Vec::new();
    let mut catalog_checked = false;
    let mut content_checked = false;
    let mut packages_checked = 0i64;

    let (computed, self_issues) = lock_self_issues(lock);
    issues.extend(self_issues);

    // 只有结构有效时才做后续检查（避免 cascade 假问题）
    let schema_ok = validate(LOCK_SCHEMA_NAME, lock).is_empty();
    let stored = lock.get("lock_digest").and_then(Value::as_str).map(|s| s.to_string());
    let mut registry_match = true;
    // normalized 字段只反映「规范排序/派生视图」，即使 digest 本身能复算也如实为 false；
    // ok 仍由 issues（含 NF-LOCK-002/003）与 digest_match 共同决定。
    let mut normalized_ok = computed.is_some() && !issues.iter().any(|i| {
        matches!(i.get("code").and_then(Value::as_str), Some("NF-LOCK-003") | Some("NF-LOCK-001"))
    });

    if schema_ok {
        // V6-38：输入指纹链接字段必须成对完整（旧锁无这些字段不受影响）。
        if lock.get("input_fingerprints").is_some() || lock.get("input_lock_digest").is_some() || lock.get("input_lock_id").is_some() {
            let d_ok = lock.get("input_lock_digest").and_then(Value::as_str).map(is_hex64).unwrap_or(false);
            let n = lock.get("input_fingerprints").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
            if !d_ok || n == 0 {
                issues.push(issue_json("NF-LOCK-001", "$.input_fingerprints", "运行锁声明了输入指纹但缺 input_lock_digest（64hex）或 input_fingerprints 为空（V6-38）", "用带 input_lock 的 run-lock-build 重新生成锁；不得手工拼缺字段的锁", Some(json!(n)), lock.get("input_lock_digest").cloned()));
            }
        }
        let reg = match registry_info() {
            Ok(r) => Some(r),
            Err(e) => {
                registry_match = false;
                issues.push(issue_json(&e.code, "$.capabilities", e.message.clone(), &e.fix, None, None));
                None
            }
        };
        if let Some(reg) = &reg {
            let recorded = lock.pointer("/capabilities/registry_digest").and_then(Value::as_str).unwrap_or("");
            if recorded != reg.digest {
                registry_match = false;
                issues.push(issue_json(
                    "NF-LOCK-007", "$.capabilities.registry_digest",
                    format!("当前能力注册表 digest 与锁记录不符：expected {} actual {}", recorded, reg.digest),
                    "用当前 registry 重新生成新单的锁；旧单如需按旧能力重建，使用原复现包/原 registry，不静默替换",
                    Some(json!(recorded)), Some(json!(reg.digest)),
                ));
            }
            if let Some(used) = lock.pointer("/capabilities/used").and_then(Value::as_array) {
                for (i, u) in used.iter().enumerate() {
                    let name = u.get("name").and_then(Value::as_str).unwrap_or("");
                    let recorded_cd = u.get("contract_digest").and_then(Value::as_str).unwrap_or("");
                    match contract_digest(&reg.entries, name) {
                        Err(e) => issues.push(issue_json(&e.code, &format!("$.capabilities.used[{i}].name"), e.message.clone(), &e.fix, None, Some(json!(name)))),
                        Ok(want) => {
                            if want != recorded_cd {
                                issues.push(issue_json(
                                    "NF-LOCK-008", &format!("$.capabilities.used[{i}].contract_digest"),
                                    format!("能力 {name} 的契约摘要与当前 registry 不符：expected {} actual {}", recorded_cd, want),
                                    "核对 registry 条目；旧锁要原样重建需同一 registry，或显式换锁生成新锁记录",
                                    Some(json!(recorded_cd)), Some(json!(want)),
                                ));
                            }
                        }
                    }
                }
            }
            let cur_ver = crate::CORE_VERSION;
            let rec_ver = lock.pointer("/tool/nf_app_core").and_then(Value::as_str).unwrap_or("");
            if rec_ver != cur_ver {
                issues.push(issue_json("NF-LOCK-015", "$.tool.nf_app_core", format!("锁生成的 nf-app-core 版本与当前不同：recorded {rec_ver} current {cur_ver}"), "用当前核心重新生成新单锁；旧锁按原复现包重建", Some(json!(rec_ver)), Some(json!(cur_ver))));
            }
            let rec_sd = lock.pointer("/tool/schema_set_digest").and_then(Value::as_str).unwrap_or("");
            let cur_sd = schema_set_digest();
            if rec_sd != cur_sd {
                issues.push(issue_json("NF-LOCK-015", "$.tool.schema_set_digest", format!("锁记录的 schema_set_digest 与当前核心不同：recorded {rec_sd} current {cur_sd}"), "用当前核心重新生成新单锁；旧锁按原复现包重建", Some(json!(rec_sd)), Some(json!(cur_sd))));
            }
        }

        if let Some(o) = order {
            match lock.get("order_ref").filter(|v| v.is_object()) {
                None => issues.push(issue_json("NF-LOCK-009", "$.order_ref", "锁缺 order_ref，无法绑定当前生产单", "从该 order 重新生成锁；必须绑定 order_id/revision/canonical_digest", None, None)),
                Some(oref) => {
                    let oid = o.get("id").and_then(Value::as_str).unwrap_or("");
                    let rev = o.get("revision").and_then(Value::as_i64).unwrap_or(0);
                    let cd = digest_value(o).unwrap_or_default();
                    let lock_oid = oref.get("order_id").and_then(Value::as_str).unwrap_or("");
                    let lock_rev = oref.get("revision").and_then(Value::as_i64).unwrap_or(0);
                    let lock_cd = oref.get("canonical_digest").and_then(Value::as_str).unwrap_or("");
                    let cd_ok = lock_cd == cd || pre_run_digest(o).as_deref() == Some(lock_cd);
                    if lock_oid != oid || lock_rev != rev || !cd_ok {
                        issues.push(issue_json("NF-LOCK-009", "$.order_ref", format!("锁的 order_ref 与当前生产单不符：lock={lock_oid}@r{lock_rev}#{lock_cd} current={oid}@r{rev}#{cd}"), "从该 order 当前 revision 重新生成锁；旧 revision 的锁只能配旧 revision 快照/run", Some(json!({"order_id": lock_oid, "revision": lock_rev, "canonical_digest": lock_cd})), Some(json!({"order_id": oid, "revision": rev, "canonical_digest": cd}))));
                    }
                }
            }
        }

        // catalog 解析
        if let Some(cat) = catalog {
            match validate("nf-run-lock-catalog", cat).into_iter().next() {
                Some(i) => issues.push(issue_json("NF-LOCK-014", &format!("$.catalog{}", i.path.trim_start_matches('$')), format!("catalog 不满足 nf-run-lock-catalog/1：{}", i.message), "按 schema 修正 catalog.json；每项必须有 kind/id/version/digest", None, None)),
                None => {
                    catalog_checked = true;
                    let view = catalog_view(cat);
                    let pkgs = lock.get("packages").and_then(Value::as_array).cloned().unwrap_or_default();
                    for p in &pkgs {
                        packages_checked += 1;
                        let kind = p.get("kind").and_then(Value::as_str).unwrap_or("").to_string();
                        let id = p.get("id").and_then(Value::as_str).unwrap_or("").to_string();
                        let version = p.get("version").and_then(Value::as_str).unwrap_or("").to_string();
                        let want = p.get("digest").and_then(Value::as_str).unwrap_or("").to_string();
                        let key = (kind.clone(), id.clone(), version.clone());
                        match view.entries.get(&key) {
                            None => {
                                missing.push(json!({
                                    "kind": kind, "id": id, "version": version, "expected_digest": want,
                                    "reason": "not_in_catalog",
                                    "fix": format!("把 {} {}@{} 的原内容（digest={}）恢复到 catalog/内容库后重试；不要用最新版本或近似版本代替", kind, id, version, want),
                                }));
                                issues.push(issue_json("NF-LOCK-010", &format!("$.packages[{kind} {id}]"), format!("旧件缺失：catalog 中没有 {kind} {id}@{version}（expected digest {want}）；不静默换最新版"), "按 missing[].fix 恢复锁要求的精确旧内容；禁止 fallback 到 latest", Some(json!(want)), None));
                            }
                            Some(cands) => {
                                let exact = cands.iter().find(|c| c.get("digest").and_then(Value::as_str) == Some(want.as_str()));
                                let ds: BTreeSet<String> = cands.iter().filter_map(|c| c.get("digest").and_then(Value::as_str).map(|s| s.to_string())).collect();
                                let _ = &ds;
                                match exact {
                                    None => {
                                        let actual = cands.first().and_then(|c| c.get("digest")).cloned().unwrap_or(Value::Null);
                                        missing.push(json!({
                                            "kind": kind, "id": id, "version": version, "expected_digest": want,
                                            "actual_digest": actual, "reason": "catalog_conflict",
                                            "fix": format!("catalog 对 {kind} {id}@{version} 给出的内容摘要与锁不同；恢复锁要求的旧内容 {want}，或显式换锁（不能把它视为同一锁）"),
                                        }));
                                        issues.push(issue_json("NF-LOCK-011", &format!("$.packages[{kind} {id}]"), format!("同版本异内容冲突：{kind} {id}@{version} 锁要求 {want}，catalog 给出 {actual}"), "确认哪份内容正确；旧单不会被自动视为新 digest，需显式换锁或恢复旧内容", Some(json!(want)), Some(actual)));
                                    }
                                    Some(c) => {
                                        if let Some(rel) = c.get("path").and_then(Value::as_str) {
                                            if let Some(rt) = root {
                                                content_checked = true;
                                                if fsutil::validate_rel_path(rel).is_err() {
                                                    issues.push(issue_json("NF-LOCK-012", "$.catalog", format!("catalog 条目 {kind} {id}@{version} 的 path 不安全：{rel}"), "catalog.path 必须是 data root 下的相对 POSIX 路径", None, None));
                                                } else {
                                                    let mut pth = rt.to_path_buf();
                                                    for seg in rel.split('/') { pth.push(seg); }
                                                    match sha256_file(&pth) {
                                                        None => {
                                                            missing.push(json!({
                                                                "kind": kind, "id": id, "version": version, "expected_digest": want,
                                                                "reason": "content_file_missing",
                                                                "fix": format!("把原内容放回 {}（sha256 必须等于 {}）；不要用新版文件冒充", pth.display(), want),
                                                            }));
                                                            issues.push(issue_json("NF-LOCK-012", &format!("$.content[{rel}]"), format!("旧内容文件缺失：{kind} {id}@{version} expected {}", want), "按 missing[].fix 放回精确旧内容；不要用新版冒充", Some(json!(want)), None));
                                                        }
                                                        Some(actual) => {
                                                            if actual != want {
                                                                missing.push(json!({
                                                                    "kind": kind, "id": id, "version": version, "expected_digest": want,
                                                                    "actual_digest": actual, "reason": "content_digest_mismatch",
                                                                    "fix": format!("{} 的内容摘要不符；恢复与 expected_digest 一致的原内容，禁止接受被改/被换内容", rel),
                                                                }));
                                                                issues.push(issue_json("NF-LOCK-013", &format!("$.content[{rel}]"), format!("旧内容文件被改/被替换：{kind} {id}@{version} expected {want} actual {actual}"), "恢复与 expected_digest 一致的原内容；不接受近似内容或最新版", Some(json!(want)), Some(json!(actual))));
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
    }

    let digest_match = match (&stored, &computed) {
        (Some(s), Some(c)) => s == c,
        _ => false,
    };
    if !schema_ok { normalized_ok = false; }
    let ok = issues.is_empty() && missing.is_empty() && digest_match && registry_match && normalized_ok;
    json!({
        "schema": "nf-run-lock-verify/1",
        "ok": ok,
        "verdict": if ok { "pass" } else { "fail" },
        "lock_digest": stored,
        "computed_digest": computed,
        "digest_match": digest_match,
        "normalized": normalized_ok,
        "registry_match": registry_match,
        "catalog_checked": catalog_checked,
        "content_checked": content_checked,
        "packages_checked": packages_checked,
        "issues": issues,
        "missing": missing,
    })
}

/// 自检（结构 + 摘要复算 + 规范化 + pack_set_lock 一致性）：返回 (computed_digest, issues)。
pub fn lock_self_issues(lock: &Value) -> (Option<String>, Vec<Value>) {
    let mut issues: Vec<Value> = Vec::new();
    let schema_issues = validate(LOCK_SCHEMA_NAME, lock);
    if !schema_issues.is_empty() {
        for i in &schema_issues {
            issues.push(issue_json("NF-LOCK-001", &i.path, format!("运行锁不满足 nf-run-lock/1：{}", i.message), "按 schema 修正 lock.json；不得手编缺 digest 的锁", None, None));
        }
        return (None, issues);
    }
    if let Some(env) = lock.get("environment").filter(|v| v.is_object()) {
        for i in crate::environment::fingerprint_integrity_issues(env) {
            issues.push(issue_json("NF-LOCK-001", i.get("path").and_then(Value::as_str).unwrap_or("$.environment"),
                format!("lock.environment 非法/被改（NF-ENV-002）：{}", i.get("message").and_then(Value::as_str).unwrap_or("")),
                "重新捕获环境指纹并用 run-lock-build 重新生成锁；不要手改 lock.json 的 environment", None, None));
        }
    }
    if let Some(rv) = lock.get("runtime_variables").filter(|v| v.is_object()) {
        for i in crate::runtime_variables::manifest_integrity_issues(rv) {
            issues.push(issue_json("NF-LOCK-001", i.get("path").and_then(Value::as_str).unwrap_or("$.runtime_variables"),
                format!("lock.runtime_variables 非法/被改（NF-VAR-002）：{}", i.get("message").and_then(Value::as_str).unwrap_or("")),
                "重新 freeze/refresh 运行时变量并用 run-lock-build 重新生成锁；不要手改 lock.json 的 runtime_variables", None, None));
        }
    }
    let norm = match normalize_lock(lock) {
        Ok(n) => n,
        Err(e) => {
            issues.push(issue_json(&e.code, e.path.as_deref().unwrap_or("$.packages"), e.message.clone(), &e.fix, None, None));
            return (None, issues);
        }
    };
    let computed = compute_lock_digest(&norm).ok();
    let stored = lock.get("lock_digest").and_then(Value::as_str).unwrap_or("").to_string();
    if computed.as_deref() != Some(stored.as_str()) {
        issues.push(issue_json(
            "NF-LOCK-002", "$.lock_digest",
            format!("lock_digest 与规范化复算不一致：expected {} actual {}", computed.clone().unwrap_or_default(), stored),
            "重新生成锁（run-lock-build）或按复算修复；不得忽略摘要不符",
            computed.clone().map(Value::String), Some(json!(stored)),
        ));
    }
    let mut a = lock.clone();
    let mut b = norm.clone();
    if let Some(o) = a.as_object_mut() { o.remove("lock_digest"); o.remove("created_at"); }
    if let Some(o) = b.as_object_mut() { o.remove("lock_digest"); o.remove("created_at"); }
    if a != b {
        issues.push(issue_json("NF-LOCK-003", "$.packages", "运行锁未规范化（packages/used/sources 未排序、有重复或 pack_set_lock 与规范视图不一致）", "交给 run-lock-build / apply-upgrades 重新生成规范锁；不要手改顺序", None, None));
    }
    // pack_set_lock 与 packages 的 pack 项必须一致
    if let Some(psl) = lock.get("pack_set_lock").filter(|v| v.is_object()) {
        let mut want: Vec<String> = lock.get("packages").and_then(Value::as_array).cloned().unwrap_or_default().iter()
            .filter(|p| p.get("kind").and_then(Value::as_str) == Some("pack"))
            .map(|p| format!("{}@{}#{}", p.get("id").and_then(Value::as_str).unwrap_or(""), p.get("version").and_then(Value::as_str).unwrap_or(""), p.get("tree").or_else(|| p.get("digest")).and_then(Value::as_str).unwrap_or("")))
            .collect();
        want.sort();
        let mut got: Vec<String> = psl.get("packs").and_then(Value::as_array).cloned().unwrap_or_default().iter()
            .map(|p| format!("{}@{}#{}", p.get("id").and_then(Value::as_str).unwrap_or(""), p.get("version").and_then(Value::as_str).unwrap_or(""), p.get("tree").and_then(Value::as_str).unwrap_or("")))
            .collect();
        got.sort();
        if want != got {
            issues.push(issue_json("NF-LOCK-003", "$.pack_set_lock", "内嵌 nf-pack-set-lock 的 packs 与 packages 里的 pack 项不一致", "重新生成锁；pack_set_lock 只是 packages 的 pack 子集兼容视图", Some(json!(want)), Some(json!(got))));
        }
    }
    (computed, issues)
}

/// 严格自检（给 run/repro 用）：失败即返回带码错误。
pub fn require_valid_lock(lock: &Value, require_current_registry: bool) -> Result<String, CoreError> {
    let (computed, issues) = lock_self_issues(lock);
    if let Some(i) = issues.first() {
        let code = i.get("code").and_then(Value::as_str).unwrap_or("NF-LOCK-002");
        let msg = i.get("message").and_then(Value::as_str).unwrap_or("运行锁自检失败");
        let fix = i.get("fix").and_then(Value::as_str).unwrap_or("重新生成锁");
        return Err(CoreError::new(code).with_message(msg).with_fix(fix).at(i.get("path").and_then(Value::as_str).unwrap_or("$").to_string()));
    }
    let Some(computed) = computed else {
        return Err(err("NF-LOCK-001", "运行锁无法复算 lock_digest"));
    };
    if require_current_registry {
        let reg = registry_info()?;
        let recorded = lock.pointer("/capabilities/registry_digest").and_then(Value::as_str).unwrap_or("");
        if recorded != reg.digest {
            return Err(err_fix("NF-LOCK-007", format!("当前能力注册表 digest 与锁记录不符：recorded {recorded} current {}", reg.digest), "用当前 registry 重新生成锁；旧锁需原复现包/原 registry，不能静默替换"));
        }
        if let Some(used) = lock.pointer("/capabilities/used").and_then(Value::as_array) {
            for u in used {
                let name = u.get("name").and_then(Value::as_str).unwrap_or("");
                let want = u.get("contract_digest").and_then(Value::as_str).unwrap_or("");
                let got = contract_digest(&reg.entries, name)?;
                if got != want {
                    return Err(err_fix("NF-LOCK-008", format!("能力 {name} 的契约摘要与锁记录不符"), "核对 registry 条目；需显式换锁或原 registry 重建"));
                }
            }
        }
    }
    Ok(computed)
}

// ---------------------------------------------------------------- upgrade / apply

fn pick_highest<'a>(cands: impl Iterator<Item = &'a Value>, locked: &str) -> Option<&'a Value> {
    let mut best: Option<&Value> = None;
    for c in cands {
        let v = c.get("version").and_then(Value::as_str).unwrap_or("");
        if !is_newer(locked, v) { continue; }
        match best {
            None => best = Some(c),
            Some(b) => {
                let bv = b.get("version").and_then(Value::as_str).unwrap_or("");
                if semver_parts(v) > semver_parts(bv) { best = Some(c); }
            }
        }
    }
    best
}

pub fn compute_upgrades(lock: &Value, catalog: &Value) -> Result<Value, CoreError> {
    let reg = registry_info()?;
    let pkgs = lock.get("packages").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut by_id: BTreeMap<(String, String), Vec<&Value>> = BTreeMap::new();
    if let Some(arr) = catalog.get("packages").and_then(Value::as_array) {
        for p in arr {
            by_id.entry((
                p.get("kind").and_then(Value::as_str).unwrap_or("").to_string(),
                p.get("id").and_then(Value::as_str).unwrap_or("").to_string(),
            )).or_default().push(p);
        }
    }
    let mut avail: Vec<Value> = Vec::new();
    for p in &pkgs {
        let kind = p.get("kind").and_then(Value::as_str).unwrap_or("").to_string();
        let id = p.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        let lv = p.get("version").and_then(Value::as_str).unwrap_or("").to_string();
        let ld = p.get("digest").and_then(Value::as_str).unwrap_or("").to_string();
        let Some(cands) = by_id.get(&(kind.clone(), id.clone())) else { continue };
        // 同版本异内容（digest drift）必须显式暴露、不能被升级掩盖
        let drift: Vec<&&Value> = cands.iter().filter(|c| c.get("version").and_then(Value::as_str) == Some(lv.as_str()) && c.get("digest").and_then(Value::as_str) != Some(ld.as_str())).collect();
        for c in drift {
            let cd = c.get("digest").and_then(Value::as_str).unwrap_or("");
            avail.push(json!({
                "kind": kind, "id": id, "locked_version": lv, "locked_digest": ld,
                "current_version": lv, "current_digest": cd,
                "semver_relation": "same", "incompatible": true, "change": "digest_drift",
            }));
        }
        if let Some(best) = pick_highest(cands.iter().copied(), &lv) {
            let cv = best.get("version").and_then(Value::as_str).unwrap_or("");
            let cd = best.get("digest").and_then(Value::as_str).unwrap_or("");
            let rel = semver_relation(&lv, cv);
            avail.push(json!({
                "kind": kind, "id": id, "locked_version": lv, "locked_digest": ld,
                "current_version": cv, "current_digest": cd,
                "semver_relation": rel, "incompatible": rel == "major" || rel == "unknown", "change": "upgrade",
            }));
        }
    }
    avail.sort_by(|a, b| (a["kind"].as_str().unwrap_or(""), a["id"].as_str().unwrap_or(""), a["change"].as_str().unwrap_or("")).cmp(&(b["kind"].as_str().unwrap_or(""), b["id"].as_str().unwrap_or(""), b["change"].as_str().unwrap_or(""))));
    let recorded_reg = lock.pointer("/capabilities/registry_digest").and_then(Value::as_str).unwrap_or("");
    let registry_match = recorded_reg == reg.digest;
    let report = json!({
        "schema": "nf-run-lock-upgrades/1",
        "lock_digest": lock.get("lock_digest").cloned().unwrap_or(Value::Null),
        "advisory": true,
        "changes_lock": false,
        "registry_match": registry_match,
        "registry_digest_recorded": recorded_reg,
        "registry_digest_current": reg.digest,
        "catalog_digest": digest_value(catalog)?,
        "available_upgrades": avail,
    });
    Ok(report)
}

fn rebuild_pack_set_lock(doc: &mut Map<String, Value>) -> Result<(), CoreError> {
    let pkgs = doc.get("packages").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut rows: Vec<Value> = pkgs.iter().filter(|p| p.get("kind").and_then(Value::as_str) == Some("pack")).map(|p| json!({
        "id": p.get("id").and_then(Value::as_str).unwrap_or(""),
        "version": p.get("version").and_then(Value::as_str).unwrap_or(""),
        "tree": p.get("tree").or_else(|| p.get("digest")).and_then(Value::as_str).unwrap_or(""),
    })).collect();
    if rows.is_empty() {
        doc.remove("pack_set_lock");
        return Ok(());
    }
    rows.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    let sd = digest_value(&Value::Array(rows.clone()))?;
    let root = doc.get("pack_set_lock").and_then(|v| v.get("root")).and_then(Value::as_str).unwrap_or("nf-run-lock").to_string();
    doc.insert("pack_set_lock".into(), json!({"schema": "nf-pack-set-lock/1", "root": if root.is_empty() { "nf-run-lock".to_string() } else { root }, "packs": rows, "set_digest": sd}));
    Ok(())
}

/// 将可用升级（change=upgrade，排除 digest_drift）应用到锁副本并重新 seal。只读计算，不写旧锁。
pub fn apply_upgrades(lock: &Value, catalog: &Value, only: Option<&[String]>, at: Option<&str>, order: Option<&Value>) -> Result<Value, CoreError> {
    if let Some(i) = validate("nf-run-lock-catalog", catalog).into_iter().next() {
        return Err(err_fix("NF-LOCK-014", format!("catalog 不满足 nf-run-lock-catalog/1：{}（path={}）", i.message, i.path), "按 schema 修正 catalog.json"));
    }
    let _ = require_valid_lock(lock, false)?;
    let up = compute_upgrades(lock, catalog)?;
    let entries = up.get("available_upgrades").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut norm = normalize_lock(lock)?;
    let mut pkgs = norm.get("packages").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut applied: Vec<Value> = Vec::new();
    let mut drift_blocked: Vec<String> = Vec::new();
    for u in &entries {
        let kind = u["kind"].as_str().unwrap_or("");
        let id = u["id"].as_str().unwrap_or("");
        let label = format!("{kind}:{id}");
        if let Some(sel) = only { if !sel.is_empty() && !sel.iter().any(|s| s == &label || s == id) { continue; } }
        let change = u["change"].as_str().unwrap_or("");
        if change == "digest_drift" {
            if only.map(|s| !s.is_empty()).unwrap_or(false) {
                drift_blocked.push(label);
            }
            continue;
        }
        let cv = u["current_version"].as_str().unwrap_or("");
        let cd = u["current_digest"].as_str().unwrap_or("");
        // 该版本在 catalog 中出现冲突 digest → 不可自动应用
        if let Some(arr) = catalog.get("packages").and_then(Value::as_array) {
            let conflict = arr.iter().any(|c| c.get("kind").and_then(Value::as_str) == Some(kind) && c.get("id").and_then(Value::as_str) == Some(id) && c.get("version").and_then(Value::as_str) == Some(cv) && c.get("digest").and_then(Value::as_str) != Some(cd));
            if conflict { drift_blocked.push(label.clone()); continue; }
        }
        let tree = catalog.get("packages").and_then(Value::as_array).and_then(|arr| arr.iter().find(|c| c.get("kind").and_then(Value::as_str) == Some(kind) && c.get("id").and_then(Value::as_str) == Some(id) && c.get("version").and_then(Value::as_str) == Some(cv) && c.get("digest").and_then(Value::as_str) == Some(cd))).and_then(|c| c.get("tree").or_else(|| if kind == "pack" { c.get("digest") } else { None })).and_then(Value::as_str).map(|s| s.to_string());
        let mut hit = false;
        for p in pkgs.iter_mut() {
            if p["kind"] == kind && p["id"] == id && p["version"] == u["locked_version"] && p["digest"] == u["locked_digest"] {
                p["version"] = json!(cv);
                p["digest"] = json!(cd);
                if let Some(t) = &tree { p["tree"] = json!(t); } else if p.get("tree").is_some() && kind == "pack" { p["tree"] = json!(cd); }
                hit = true;
            }
        }
        if hit {
            applied.push(json!({"kind": kind, "id": id, "from": u["locked_version"], "to": cv, "digest": cd}));
        }
    }
    if applied.is_empty() {
        if !drift_blocked.is_empty() {
            return Err(err_fix("NF-LOCK-011", format!("catalog 对同版本给出不同内容（digest_drift）或有冲突，拒绝自动『升级』：{}", drift_blocked.join(", ")), "这属于同版本异内容冲突，需人工确认哪份内容正确；显式提供 --to-lock 或恢复旧内容，不能用 latest 自动替换"));
        }
        return Err(err_fix("NF-LOCK-024", "没有可应用的可用升级（或选择的升级不在 catalog）", "等待新版本进入 catalog 或检查 --only 选择；无变化不产生新锁"));
    }
    norm["packages"] = Value::Array(pkgs);
    if let Some(o) = norm.as_object_mut() {
        let cd = digest_value(catalog)?;
        if let Some(srcs) = o.get_mut("sources").and_then(Value::as_array_mut) {
            srcs.push(json!(format!("nf://catalog/{cd}")));
        }
        // 换锁目标绑定当前 order revision 的规范化摘要（避免沿用旧 run 的 run 前摘要导致后续校验/换锁链断裂）
        if let Some(od) = order {
            if let Some(oid) = od.get("id").and_then(Value::as_str) {
                let rev = od.get("revision").and_then(Value::as_i64).unwrap_or(1);
                let ocd = digest_value(od)?;
                o.insert("order_ref".into(), json!({"order_id": oid, "revision": rev, "canonical_digest": ocd}));
                if let Some(srcs) = o.get_mut("sources").and_then(Value::as_array_mut) {
                    srcs.push(json!(format!("nf://order/{oid}@r{rev}")));
                }
            }
        }
        rebuild_pack_set_lock(o)?;
        if let Some(a) = at.filter(|s| !s.is_empty()) { o.insert("created_at".into(), json!(a)); }
    }
    let sealed = seal_lock(&norm)?;
    if let Some(i) = validate(LOCK_SCHEMA_NAME, &sealed).into_iter().next() {
        return Err(err_fix("NF-LOCK-022", format!("升级后的锁未过 nf-run-lock/1 自检：{}（path={}）", i.message, i.path), "检查 catalog 的版本/digest；重新生成锁"));
    }
    Ok(sealed)
}

// ---------------------------------------------------------------- ops

pub fn run_lock_build_op(req: &Value) -> OpOutcome {
    let order = req.get("order").filter(|v| v.is_object());
    let recipe = req.get("recipe").filter(|v| v.is_object());
    let plan = req.get("plan").filter(|v| v.is_object());
    let catalog = req.get("catalog").filter(|v| v.is_object());
    if order.is_none() && plan.is_none() {
        return Err(usage("run-lock-build 需要 order 或 plan 至少一个"));
    }
    let mut used: Vec<String> = Vec::new();
    if let Some(arr) = req.get("used").and_then(Value::as_array) {
        for v in arr {
            let Some(s) = v.as_str() else { return Err(usage("used 必须是能力名数组")); };
            used.push(s.to_string());
        }
    }
    if used.is_empty() {
        used.push("run-lock-build".to_string());
        if req.get("plan").is_some() { used.push("assemble-run".to_string()); }
    }
    let at = opt_str(req, "at")?;
    let datasets_owned = req.get("datasets").and_then(Value::as_array).cloned();
    let mut lock = build_lock_value_with_datasets(order, recipe, plan, catalog, &used, at, datasets_owned.as_deref())?;
    if let Some(il) = req.get("input_lock").filter(|v| v.is_object()) {
        if let (Some(o), Some(oref)) = (order, il.get("order_ref").and_then(Value::as_str)) {
            if o.get("id").and_then(Value::as_str) != Some(oref) {
                return Err(err_fix("NF-FPR-019", format!("input_lock.order_ref={oref} 与 run-lock-build 的 order 不符"), "用同一 order 的 input_lock 构建 run 锁"));
            }
        }
        lock = attach_input_lock(&lock, il)?;
    }
    match req.get("environment") {
        None | Some(Value::Null) => {}
        Some(v) if v.is_object() => { lock = attach_environment(&lock, v)?; }
        Some(_) => return Err(err("NF-ENV-001", "run-lock-build 的 environment 必须是 nf-environment-fingerprint/1 对象")),
    }
    match req.get("runtime_variables") {
        None | Some(Value::Null) => {}
        Some(v) if v.is_object() => { lock = attach_runtime_variables(&lock, v)?; }
        Some(_) => return Err(err("NF-VAR-001", "run-lock-build 的 runtime_variables 必须是 nf-runtime-variables/1 对象")),
    }
    Ok((0, lock))
}

pub fn run_lock_verify_op(req: &Value) -> OpOutcome {
    let lock = req_value(req, "lock")?;
    let catalog = req.get("catalog").filter(|v| v.is_object());
    let order = req.get("order").filter(|v| v.is_object());
    let root_s = opt_str(req, "root")?;
    let root = root_s.filter(|s| !s.is_empty()).map(PathBuf::from);
    let report = verify_lock_report(lock, catalog, root.as_deref(), order);
    if let Some(i) = validate("nf-run-lock-verify", &report).into_iter().next() {
        return Err(err("NF-LOCK-001", format!("nf-run-lock-verify/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, report))
}

pub fn run_lock_upgrades_op(req: &Value) -> OpOutcome {
    let lock = req_value(req, "lock")?;
    let catalog = req_value(req, "catalog")?;
    if let Some(i) = validate("nf-run-lock-catalog", catalog).into_iter().next() {
        return Err(err_fix("NF-LOCK-014", format!("catalog 不满足 nf-run-lock-catalog/1：{}（path={}）", i.message, i.path), "按 schema 修正 catalog.json"));
    }
    require_valid_lock(lock, false)?;
    let report = compute_upgrades(lock, catalog)?;
    if let Some(i) = validate("nf-run-lock-upgrades", &report).into_iter().next() {
        return Err(err("NF-LOCK-001", format!("nf-run-lock-upgrades/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, report))
}

pub fn run_lock_apply_upgrades_op(req: &Value) -> OpOutcome {
    let lock = req_value(req, "lock")?;
    let catalog = req_value(req, "catalog")?;
    let only: Option<Vec<String>> = req.get("only").and_then(Value::as_array).map(|a| a.iter().filter_map(Value::as_str).map(|s| s.to_string()).collect());
    let at = opt_str(req, "at")?;
    let order = req.get("order").filter(|v| v.is_object());
    let new_lock = apply_upgrades(lock, catalog, only.as_deref(), at, order)?;
    Ok((0, json!({"schema": "nf-run-lock-apply/1", "lock": new_lock, "lock_digest": new_lock["lock_digest"]})))
}

// ---------------------------------------------------------------- change (explicit lock revision)

fn read_json_file(path: &Path, what: &str) -> Result<Value, CoreError> {
    let bytes = fsutil::read_bytes(path, crate::limits::limits().json_max_bytes).map_err(|e| {
        err_fix("NF-LOCK-025", format!("读取 {what} 失败（{}）：{}", path.display(), e.message), "确认该 order 已有 run/lock 记录；先 order run 生成旧锁")
    })?;
    crate::canonical::parse_json_bytes(&bytes).map_err(|e| err("NF-LOCK-001", format!("{what} 不是合法 JSON：{}", e.message)))
}

fn write_atomic(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    let mut tmp = path.as_os_str().to_os_string();
    tmp.push(".tmp");
    let tmp = PathBuf::from(tmp);
    fsutil::write_bytes(&tmp, bytes).map_err(|e| err_fix("NF-LOCK-026", format!("写盘失败（{}）：{}", path.display(), e.message), "检查数据根权限/磁盘后重试；旧锁未被覆盖"))?;
    fs::rename(&tmp, path).map_err(|e| err_fix("NF-LOCK-026", format!("替换失败（{}）：{e}", path.display()), "检查数据根权限后重试；旧锁未被覆盖"))
}

fn valid_order_id(s: &str) -> bool {
    let b = s.as_bytes();
    if !s.starts_with("po_") || !(5..=66).contains(&b.len()) { return false; }
    (b[3].is_ascii_lowercase() || b[3].is_ascii_digit())
        && b[3..].iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'-')
}

fn rel_join(root: &Path, rel: &str) -> Result<PathBuf, CoreError> {
    if fsutil::validate_rel_path(rel).is_err() {
        return Err(err("NF-LOCK-026", format!("拒绝不安全相对路径：{rel}")));
    }
    let mut p = root.to_path_buf();
    for seg in rel.split('/') { p.push(seg); }
    Ok(p)
}

fn package_row(p: &Value) -> Value {
    json!({"kind": p.get("kind").cloned().unwrap_or(Value::Null), "id": p.get("id").cloned().unwrap_or(Value::Null), "version": p.get("version").cloned().unwrap_or(Value::Null), "digest": p.get("digest").cloned().unwrap_or(Value::Null)})
}

fn build_diff(old: &Value, new: &Value) -> Value {
    let old_list = old.get("packages").and_then(Value::as_array).cloned().unwrap_or_default();
    let new_list = new.get("packages").and_then(Value::as_array).cloned().unwrap_or_default();
    let old_p: BTreeMap<(String, String), &Value> = old_list.iter().map(|p| ((p["kind"].as_str().unwrap_or("").to_string(), p["id"].as_str().unwrap_or("").to_string()), p)).collect();
    let new_p: BTreeMap<(String, String), &Value> = new_list.iter().map(|p| ((p["kind"].as_str().unwrap_or("").to_string(), p["id"].as_str().unwrap_or("").to_string()), p)).collect();
    let mut added: Vec<Value> = Vec::new();
    let mut removed: Vec<Value> = Vec::new();
    let mut changed: Vec<Value> = Vec::new();
    for (k, p) in &new_p {
        match old_p.get(k) {
            None => added.push(package_row(p)),
            Some(o) => {
                if o["version"] != p["version"] || o["digest"] != p["digest"] {
                    let ov = o["version"].as_str().unwrap_or("");
                    let nv = p["version"].as_str().unwrap_or("");
                    let rel = semver_relation(ov, nv);
                    let same_ver_diff = ov == nv && o["digest"] != p["digest"];
                    changed.push(json!({
                        "kind": k.0, "id": k.1,
                        "before": {"version": ov, "digest": o["digest"]},
                        "after": {"version": nv, "digest": p["digest"]},
                        "semver_relation": rel,
                        "incompatible": same_ver_diff || rel == "major" || rel == "unknown",
                    }));
                }
            }
        }
    }
    for (k, o) in &old_p {
        if !new_p.contains_key(k) { removed.push(package_row(o)); }
    }
    added.sort_by(|a, b| (a["kind"].as_str().unwrap_or(""), a["id"].as_str().unwrap_or("")).cmp(&(b["kind"].as_str().unwrap_or(""), b["id"].as_str().unwrap_or(""))));
    changed.sort_by(|a, b| (a["kind"].as_str().unwrap_or(""), a["id"].as_str().unwrap_or("")).cmp(&(b["kind"].as_str().unwrap_or(""), b["id"].as_str().unwrap_or(""))));
    removed.sort_by(|a, b| (a["kind"].as_str().unwrap_or(""), a["id"].as_str().unwrap_or("")).cmp(&(b["kind"].as_str().unwrap_or(""), b["id"].as_str().unwrap_or(""))));
    json!({
        "added": added, "removed": removed, "changed": changed,
        "capabilities_changed": old.get("capabilities") != new.get("capabilities"),
        "tool_changed": old.get("tool") != new.get("tool"),
    })
}

pub fn run_lock_change_op(req: &Value) -> OpOutcome {
    let root = PathBuf::from(req_str(req, "root")?);
    let order_id = req_str(req, "order_id")?;
    if !valid_order_id(order_id) {
        return Err(usage(format!("order_id 不合法：{order_id}")));
    }
    let new_lock_req = req_value(req, "new_lock")?;
    let confirm = opt_bool(req, "confirm")?;
    let reason = opt_str(req, "reason")?.unwrap_or("").trim().to_string();
    let by = opt_str(req, "by")?.unwrap_or("user").to_string();
    let at = opt_str(req, "at")?.unwrap_or("").to_string();
    let expected_old = opt_str(req, "expected_lock_digest")?.map(|s| s.to_string());

    // 显式闸：未 confirm / 空 reason 拒绝（在任何写盘之前）
    if !confirm {
        return Err(CoreError::new("NF-LOCK-020").with_exit(3));
    }
    if reason.is_empty() {
        return Err(CoreError::new("NF-LOCK-021").with_exit(3));
    }
    if at.is_empty() {
        return Err(usage("run-lock-change 需要 at（ISO 时间；写入 change 记录）"));
    }

    let order_path = root.join("orders").join(format!("{order_id}.json"));
    let order = read_json_file(&order_path, "order")?;
    if !validate("nf-production-order", &order).is_empty() {
        return Err(err_fix("NF-LOCK-028", "生产单不满足 nf-production-order/1，不能换锁", "修复生产单后再换锁"));
    }
    if order.get("state").and_then(Value::as_str) != Some("released") {
        return Err(err_fix("NF-LOCK-028", format!("生产单 state={} 不允许换锁（需 released 的当前 revision）", order.get("state").and_then(Value::as_str).unwrap_or("?")), "对 released 的当前 revision 换锁；要改单先 revise 并重新 run"));
    }
    let rev = order.get("revision").and_then(Value::as_i64).unwrap_or(1);
    let canonical = digest_value(&order)?;

    // 并发守卫：order 写锁存在 → 忙
    let order_lock = root.join("orders").join(format!("{order_id}.lock"));
    if order_lock.exists() {
        return Err(err_fix("NF-LOCK-026", format!("生产单正被另一个写入者锁住：{}", order_lock.display()), "等另一个写入者完成；确认残留锁后重试"));
    }
    let locks_dir = root.join("locks").join(order_id);
    fs::create_dir_all(&locks_dir).map_err(|e| err_fix("NF-LOCK-026", format!("创建 locks 目录失败：{}", e), "检查数据根权限"))?;
    let guard = locks_dir.join(".lock");
    match fs::OpenOptions::new().write(true).create_new(true).open(&guard) {
        Ok(_) => {}
        Err(_) => return Err(err_fix("NF-LOCK-026", format!("换锁锁文件被占用：{}", guard.display()), "等另一个写者完成；确认是残留锁后删除该 .lock 再重试")),
    }
    let result = (|| -> Result<Value, CoreError> {
        let head_path = locks_dir.join("head.json");
        let head = if head_path.is_file() { Some(read_json_file(&head_path, "lock head")?) } else { None };
        // 旧锁：先在 head 里找与本 order revision 匹配的；否则用最近一次 run 的 lock.json
        let mut old_lock: Option<Value> = None;
        let mut old_path_rel: Option<String> = None;
        let mut old_rev: i64 = 1;
        let mut parent_head_rev: Option<i64> = None;
        if let Some(h) = &head {
            let h_cd = h.get("order_canonical_digest").and_then(Value::as_str).unwrap_or("");
            let h_rev = h.get("lock_revision").and_then(Value::as_i64).unwrap_or(1);
            if h_cd == canonical {
                if let Some(rel) = h.get("lock_path").and_then(Value::as_str) {
                    let p = rel_join(&root, rel)?;
                    if p.is_file() {
                        old_lock = Some(read_json_file(&p, "old lock")?);
                        old_path_rel = Some(rel.to_string());
                        old_rev = h_rev;
                    }
                }
            }
            parent_head_rev = Some(h_rev);
        }
        if old_lock.is_none() {
            if let Some(runs) = order.get("runs").and_then(Value::as_array) {
                for r in runs.iter().rev() {
                    let Some(rd) = r.get("run_dir").and_then(Value::as_str) else { continue };
                    let p = rel_join(&root, &format!("{rd}/lock.json")).ok();
                    if let Some(p) = p.filter(|p| p.is_file()) {
                        old_lock = Some(read_json_file(&p, "run lock")?);
                        old_path_rel = Some(format!("{rd}/lock.json"));
                        old_rev = 1;
                        break;
                    }
                }
            }
        }
        let (Some(old_lock), Some(old_path_rel)) = (old_lock, old_path_rel) else {
            return Err(err_fix("NF-LOCK-025", "找不到该 order 的旧锁（尚无 run 锁或换锁记录）", "先对该单执行 order run 生成旧锁；旧锁是换锁 diff 的基准"));
        };
        let old_digest = require_valid_lock(&old_lock, false)?;
        if let Some(exp) = &expected_old {
            if exp != &old_digest {
                return Err(err_fix("NF-LOCK-027", format!("expected_lock_digest 不符：expected {exp} actual {old_digest}"), "用 lock show 读当前 lock_digest 后重新确认 diff 再换锁"));
            }
        }

        // 校验目标锁
        let (_, target_issues) = lock_self_issues(new_lock_req);
        if let Some(i) = target_issues.first() {
            let code = i.get("code").and_then(Value::as_str).unwrap_or("NF-LOCK-022");
            let msg = i.get("message").and_then(Value::as_str).unwrap_or("换锁目标不合法");
            return Err(err_fix("NF-LOCK-022", format!("换锁目标不合法（{}）：{msg}", code), "用 run-lock-build 或 run-lock-apply-upgrades 生成合法 new_lock 后再发起换锁"));
        }
        let new_lock = seal_lock(new_lock_req)?;
        let new_digest = new_lock.get("lock_digest").and_then(Value::as_str).unwrap_or("").to_string();
        let noref = new_lock.get("order_ref").filter(|v| v.is_object());
        let (Some(nr), Some(_)) = (noref, Some(&order)) else {
            return Err(err_fix("NF-LOCK-023", "换锁目标缺 order_ref（必须绑定当前 order id/revision/canonical_digest）", "针对当前 order 重新生成目标锁"));
        };
        let ok_ref = nr.get("order_id").and_then(Value::as_str) == Some(order_id)
            && nr.get("revision").and_then(Value::as_i64) == Some(rev)
            && nr.get("canonical_digest").and_then(Value::as_str) == Some(canonical.as_str());
        if !ok_ref {
            return Err(err_fix("NF-LOCK-023", format!("换锁目标 order_ref 与当前生产单不一致（需 {order_id}@r{rev}#{canonical}）"), "换锁只能针对当前 order id/revision/canonical_digest 生成的目标锁"));
        }
        if new_digest == old_digest {
            return Err(err_fix("NF-LOCK-024", format!("换锁目标与旧锁相同（{old_digest}），没有变化"), "无需换锁；如要升级先让 catalog 出现新版本并生成不同锁"));
        }
        if let Some(oref) = old_lock.get("order_ref").filter(|v| v.is_object()) {
            let old_cd = oref.get("canonical_digest").and_then(Value::as_str).unwrap_or("");
            // 旧 run 锁绑定 run 前 order 快照摘要；head 锁绑定换锁时的当前 order 摘要。两者都属于当前 revision。
            let cd_ok = old_cd == canonical || pre_run_digest(&order).as_deref() == Some(old_cd);
            let same = oref.get("order_id").and_then(Value::as_str) == Some(order_id)
                && oref.get("revision").and_then(Value::as_i64) == Some(rev)
                && cd_ok;
            if !same {
                return Err(err_fix("NF-LOCK-028", "当前 head/旧锁不属于该 order 的当前 revision；换锁必须针对同一 revision", "对新 revision 先 order run 生成新锁后再换锁"));
            }
        }

        let change_rev = parent_head_rev.unwrap_or(1).max(old_rev) + 1;
        let diff = build_diff(&old_lock, &new_lock);
        let lock_rel = format!("locks/{order_id}/r{change_rev}.json");
        let change_rel = format!("locks/{order_id}/changes/r{change_rev}.json");
        let new_bytes = canonical_bytes(&new_lock)?;
        let mut record = json!({
            "schema": "nf-run-lock-change/1",
            "order_ref": {"order_id": order_id, "revision": rev, "canonical_digest": canonical},
            "change_revision": change_rev,
            "old_lock_digest": old_digest,
            "new_lock_digest": new_digest,
            "at": at,
            "by": by,
            "reason": reason,
            "confirm": true,
            "diff": diff,
            "lock_path": lock_rel,
            "change_path": change_rel,
            "previous_lock_path": old_path_rel,
        });
        if let Some(i) = validate("nf-run-lock-change", &record).into_iter().next() {
            return Err(err_fix("NF-LOCK-022", format!("change 记录未过 nf-run-lock-change/1 自检：{}（path={}）", i.message, i.path), "检查 new_lock/order_ref 与 diff"));
        }
        let new_lock_file = locks_dir.join(format!("r{change_rev}.json"));
        let changes_dir = locks_dir.join("changes");
        fs::create_dir_all(&changes_dir).map_err(|e| err_fix("NF-LOCK-026", format!("创建 changes 目录失败：{}", e), "检查数据根权限"))?;
        let change_file = changes_dir.join(format!("r{change_rev}.json"));
        write_atomic(&new_lock_file, &new_bytes)?;
        let rec_bytes = canonical_bytes(&record)?;
        write_atomic(&change_file, &rec_bytes)?;
        let head_doc = json!({
            "schema": "nf-run-lock-head/1",
            "order_id": order_id,
            "order_revision": rev,
            "order_canonical_digest": canonical,
            "lock_revision": change_rev,
            "lock_digest": new_digest,
            "previous_lock_digest": old_digest,
            "previous_lock_revision": old_rev,
            "lock_path": lock_rel,
            "change_path": change_rel,
            "previous_lock_path": old_path_rel,
            "at": at,
            "by": by,
            "reason": reason,
        });
        write_atomic(&head_path, &canonical_bytes(&head_doc)?)?;
        Ok(record)
    })();
    let _ = fs::remove_file(&guard);
    match result {
        Ok(rec) => Ok((0, rec)),
        Err(e) => Err(e),
    }
}
