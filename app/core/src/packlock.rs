//! D2：版本锁 `nf-pack-set-lock/1` 的解析与校验（resolve → lock → verify）。
//!
//! 契约（`app/docs/CONTRACT.md` §5.17）：
//! - `pack-resolve {root, available[]}`：从根 Pack 出发递归解析 `requires[]`（`{id,min,max}` 语义版本区间），
//!   选满足区间的最高版本；解析不出 → `NF-PCK-005`；同一 id+version 出现不同 tree → `NF-PCK-004`；
//! - 结果按 id 升序、`set_digest` 只取 `[{id,version,tree}]`——**同契约的同一组 Pack，不管解析顺序与路径如何，
//!   摘要恒定**，这是「可复现装配」的前提；
//! - `pack-lock-verify {lock, available[]}`：逐条比对锁里的 id/version/tree 与现有 Pack；缺件或树不符 →
//!   `NF-PCK-008`（fail-closed，不「尽量装配」）。

use crate::canonical::digest_value;
use crate::error::{CoreError, OpOutcome};
use crate::ops::{req_value, usage};
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

const SET_LOCK_SCHEMA: &str = "nf-pack-set-lock/1";

fn pack_err(code: &str, msg: impl Into<String>) -> CoreError {
    let e = CoreError::new(code).with_message(msg);
    if code == "NF-PCK-004" {
        e.with_exit(3)
    } else {
        e.with_exit(1)
    }
}

fn semver(v: &str) -> Option<(u64, u64, u64)> {
    crate::ops::pack::parse_semver(v)
}

fn ver_in(version: &str, min: Option<&str>, max: Option<&str>) -> bool {
    let Some(v) = semver(version) else {
        return false;
    };
    if let Some(m) = min {
        match semver(m) {
            Some(mv) if v >= mv => {}
            _ => return false,
        }
    }
    if let Some(mx) = max {
        match semver(mx) {
            Some(mxv) if v <= mxv => {}
            _ => return false,
        }
    }
    true
}

fn manifest_parts(m: &Value) -> Result<(String, String, String), CoreError> {
    let id = m.get("id").and_then(|v| v.as_str()).unwrap_or("");
    let version = m.get("version").and_then(|v| v.as_str()).unwrap_or("");
    let tree = m
        .get("hashes")
        .and_then(|h| h.get("tree"))
        .and_then(|t| t.as_str())
        .unwrap_or("");
    if id.is_empty() || version.is_empty() || tree.is_empty() {
        return Err(CoreError::new("NF-PCK-001")
            .with_message("Pack 清单缺 id/version/hashes.tree")
            .with_exit(1));
    }
    Ok((id.to_string(), version.to_string(), tree.to_string()))
}

fn requires_of(m: &Value) -> Vec<Value> {
    m.get("requires")
        .and_then(|r| r.as_array())
        .cloned()
        .unwrap_or_default()
}

fn set_digest(packs: &BTreeMap<String, (String, String)>) -> Result<String, CoreError> {
    let rows: Vec<Value> = packs
        .iter()
        .map(|(id, (version, tree))| json!({"id": id, "version": version, "tree": tree}))
        .collect();
    digest_value(&Value::Array(rows))
}

fn build_lock(root: &str, packs: BTreeMap<String, (String, String)>) -> Result<Value, CoreError> {
    let rows: Vec<Value> = packs
        .iter()
        .map(|(id, (version, tree))| json!({"id": id, "version": version, "tree": tree}))
        .collect();
    let digest = set_digest(&packs)?;
    let lock = json!({
        "schema": SET_LOCK_SCHEMA,
        "root": root,
        "packs": rows,
        "set_digest": digest,
    });
    let issues = crate::schema::validate("nf-pack-set-lock", &lock);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!(
                "解析出的集合锁未通过自检: {}",
                crate::schema::first_issue_text(&issues)
            ))
            .with_exit(3));
    }
    Ok(lock)
}

/// 解析：根 Pack + 递归 requires → 集合锁。
pub fn pack_resolve(req: &Value) -> OpOutcome {
    let root_manifest = req_value(req, "root")?;
    let (root_id, root_version, root_tree) = manifest_parts(root_manifest)?;
    let available: Vec<Value> = req
        .get("available")
        .and_then(|a| a.as_array())
        .cloned()
        .unwrap_or_default();

    // id → version → tree；同 id+version 不同 tree 必须报冲突，不能悄悄取其一。
    let mut by_id: BTreeMap<String, BTreeMap<String, String>> = BTreeMap::new();
    for m in &available {
        let (id, version, tree) = manifest_parts(m)?;
        let slot = by_id.entry(id.clone()).or_default();
        if let Some(prev) = slot.get(&version) {
            if prev != &tree {
                return Err(pack_err(
                    "NF-PCK-004",
                    format!("Pack {id}@{version} 出现两个不同 tree（{prev} / {tree}）"),
                ));
            }
        }
        slot.insert(version, tree);
    }
    // 根 Pack 自己也进候选，便于它在 available 里缺席时仍能解析自身依赖。
    by_id
        .entry(root_id.clone())
        .or_default()
        .insert(root_version.clone(), root_tree.clone());

    let mut chosen: BTreeMap<String, (String, String)> = BTreeMap::new();
    chosen.insert(root_id.clone(), (root_version, root_tree));

    let mut queue: Vec<Value> = vec![root_manifest.clone()];
    let mut seen: BTreeSet<String> = BTreeSet::new();
    seen.insert(root_id.clone());

    while let Some(m) = queue.pop() {
        for req_item in requires_of(&m) {
            let dep_id = req_item.get("id").and_then(|v| v.as_str()).unwrap_or("");
            if dep_id.is_empty() {
                return Err(usage("requires[] 缺 id"));
            }
            let min = req_item.get("min").and_then(|v| v.as_str());
            let max = req_item.get("max").and_then(|v| v.as_str());
            let versions = by_id
                .get(dep_id)
                .ok_or_else(|| pack_err("NF-PCK-005", format!("依赖 {dep_id} 不在可用 Pack 里")))?;
            let picked = versions
                .keys()
                .filter(|v| ver_in(v, min, max))
                .max_by_key(|v| semver(v).unwrap_or((0, 0, 0)))
                .cloned();
            let Some(picked_ver) = picked else {
                return Err(pack_err(
                    "NF-PCK-005",
                    format!(
                        "依赖 {dep_id} 没有满足区间 {}..{} 的版本",
                        min.unwrap_or("-"),
                        max.unwrap_or("-")
                    ),
                ));
            };
            let picked_tree = versions.get(&picked_ver).unwrap().clone();
            chosen.insert(
                dep_id.to_string(),
                (picked_ver.clone(), picked_tree.clone()),
            );
            if seen.insert(dep_id.to_string()) {
                let dep_manifest = available
                    .iter()
                    .find(|a| {
                        a.get("id").and_then(|v| v.as_str()) == Some(dep_id)
                            && a.get("version").and_then(|v| v.as_str())
                                == Some(picked_ver.as_str())
                    })
                    .cloned()
                    .unwrap_or_else(
                        || json!({"id": dep_id, "version": picked_ver, "requires": []}),
                    );
                queue.push(dep_manifest);
            }
        }
    }

    Ok((0, build_lock(&root_id, chosen)?))
}

/// 校验：锁 vs 现有 Pack（id+version → tree）。任一不符即 fail-closed。
pub fn pack_lock_verify(req: &Value) -> OpOutcome {
    let lock = req_value(req, "lock")?;
    let issues = crate::schema::validate("nf-pack-set-lock", lock);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!(
                "集合锁未通过 nf-pack-set-lock/1 自检: {}",
                crate::schema::first_issue_text(&issues)
            ))
            .with_exit(3));
    }
    let available: Vec<Value> = req
        .get("available")
        .and_then(|a| a.as_array())
        .cloned()
        .unwrap_or_default();
    let mut present: BTreeMap<(String, String), String> = BTreeMap::new();
    for m in &available {
        let (id, version, tree) = manifest_parts(m)?;
        present.insert((id, version), tree);
    }

    let packs = lock
        .get("packs")
        .and_then(|p| p.as_array())
        .cloned()
        .unwrap_or_default();
    let mut checked = 0u64;
    for p in &packs {
        let id = p.get("id").and_then(|v| v.as_str()).unwrap_or("");
        let version = p.get("version").and_then(|v| v.as_str()).unwrap_or("");
        let tree = p.get("tree").and_then(|v| v.as_str()).unwrap_or("");
        checked += 1;
        match present.get(&(id.to_string(), version.to_string())) {
            None => {
                return Err(pack_err(
                    "NF-PCK-008",
                    format!("锁里的 Pack 不在现场：{id}@{version}"),
                ))
            }
            Some(actual) if actual != tree => {
                return Err(pack_err(
                    "NF-PCK-008",
                    format!("Pack {id}@{version} 树不符（锁 {tree} / 实际 {actual}）"),
                ))
            }
            _ => {}
        }
    }
    let re = build_lock(
        lock.get("root").and_then(|r| r.as_str()).unwrap_or(""),
        packs
            .iter()
            .map(|p| {
                (
                    p.get("id")
                        .and_then(|v| v.as_str())
                        .unwrap_or("")
                        .to_string(),
                    (
                        p.get("version")
                            .and_then(|v| v.as_str())
                            .unwrap_or("")
                            .to_string(),
                        p.get("tree")
                            .and_then(|v| v.as_str())
                            .unwrap_or("")
                            .to_string(),
                    ),
                )
            })
            .collect(),
    )?;
    let recomputed = re.get("set_digest").cloned().unwrap_or(Value::Null);
    if recomputed != lock.get("set_digest").cloned().unwrap_or(Value::Null) {
        return Err(pack_err(
            "NF-PCK-008",
            "set_digest 与 packs 内容不一致（锁被改过）",
        ));
    }
    Ok((
        0,
        json!({
            "schema": "nf-pack-lock-verify/1",
            "ok": true,
            "checked": checked,
            "set_digest": lock.get("set_digest").cloned().unwrap_or(Value::Null),
        }),
    ))
}
