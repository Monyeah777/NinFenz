//! 同步 v1：状态比较、导出包、三方合并、冲突应用。
//!
//! 纯 JSON 计算，不写盘、不联网；文件选择/原子写由端壳负责。
//! 规范与冲突矩阵见 `app/docs/SYNC.md`。

use crate::canonical::digest_value;
use crate::error::{CoreError, OpOutcome};
use crate::ops::usage;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

const KINDS: &[&str] = &["project", "draft", "asset", "pack", "style", "settings"];

fn arr<'a>(value: &'a Value, key: &str) -> Result<&'a Vec<Value>, CoreError> {
    match value.get(key) {
        Some(Value::Array(rows)) => Ok(rows),
        Some(_) => Err(usage(format!("字段 {key} 必须是数组"))),
        None => Err(usage(format!("缺字段 {key}"))),
    }
}

fn opt_arr<'a>(value: &'a Value, key: &str) -> Result<&'a [Value], CoreError> {
    match value.get(key) {
        None | Some(Value::Null) => Ok(&[]),
        Some(Value::Array(rows)) => Ok(rows.as_slice()),
        Some(_) => Err(usage(format!("字段 {key} 必须是数组"))),
    }
}

fn text<'a>(value: &'a Value, key: &str) -> Result<&'a str, CoreError> {
    value
        .get(key)
        .and_then(|v| v.as_str())
        .ok_or_else(|| usage(format!("对象缺字段 {key}")))
}

fn hex64(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

fn object_key(value: &Value) -> Result<String, CoreError> {
    let kind = text(value, "kind")?;
    if !KINDS.contains(&kind) {
        return Err(usage(format!("未知对象 kind: {kind}")));
    }
    let id = text(value, "id")?;
    if id.is_empty() {
        return Err(usage("对象 id 不能为空"));
    }
    Ok(format!("{kind}:{id}"))
}

fn object_digest(value: &Value) -> Result<&str, CoreError> {
    let digest = text(value, "digest")?;
    if !hex64(digest) {
        return Err(usage(format!(
            "对象 digest 不是 64 位小写十六进制: {digest}"
        )));
    }
    Ok(digest)
}

fn object_map(rows: &[Value]) -> Result<BTreeMap<String, Value>, CoreError> {
    let mut out = BTreeMap::new();
    for row in rows {
        let key = object_key(row)?;
        object_digest(row)?;
        if out.insert(key.clone(), row.clone()).is_some() {
            return Err(usage(format!("对象重复: {key}")));
        }
    }
    Ok(out)
}

fn deleted(value: Option<&Value>) -> bool {
    value
        .and_then(|v| v.get("deleted"))
        .and_then(|v| v.as_bool())
        .unwrap_or(false)
}

fn digest_of(value: Option<&Value>) -> Option<&str> {
    value.and_then(|v| v.get("digest")).and_then(|v| v.as_str())
}

fn tombstone(kind: &str, id: &str, deleted_at: &str) -> Value {
    json!({"kind": kind, "id": id, "deleted_at": deleted_at})
}

fn conflict_value(
    project_id: &str,
    kind: &str,
    id: &str,
    base: Option<&Value>,
    local: Option<&Value>,
    remote: Option<&Value>,
    blocks: Vec<Value>,
) -> Value {
    json!({
        "schema": "nf-conflict/1",
        "project_id": project_id,
        "object_kind": kind,
        "object_id": id,
        "base_digest": digest_of(base).unwrap_or(""),
        "local_digest": digest_of(local).unwrap_or(""),
        "remote_digest": digest_of(remote).unwrap_or(""),
        "blocks": blocks,
        "resolution": "unresolved"
    })
}

fn payload_blocks(value: &Value) -> Option<Vec<Value>> {
    value
        .get("payload")
        .and_then(|p| p.get("blocks"))
        .and_then(|b| b.as_array())
        .cloned()
}

fn block_text(value: &Value) -> String {
    value
        .get("text")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string()
}

fn merge_draft(
    project_id: &str,
    kind: &str,
    id: &str,
    base: Option<&Value>,
    local: Option<&Value>,
    remote: Option<&Value>,
) -> Result<(Value, Vec<Value>), CoreError> {
    let base_blocks = base.and_then(payload_blocks).unwrap_or_default();
    let local_blocks = local.and_then(payload_blocks).unwrap_or_default();
    let remote_blocks = remote.and_then(payload_blocks).unwrap_or_default();
    let base_map: BTreeMap<String, Value> = base_blocks
        .into_iter()
        .filter_map(|b| {
            let id = b.get("id").and_then(|v| v.as_str()).map(str::to_string);
            id.map(|id| (id, b))
        })
        .collect();
    let local_map: BTreeMap<String, Value> = local_blocks
        .into_iter()
        .filter_map(|b| {
            let id = b.get("id").and_then(|v| v.as_str()).map(str::to_string);
            id.map(|id| (id, b))
        })
        .collect();
    let remote_map: BTreeMap<String, Value> = remote_blocks
        .into_iter()
        .filter_map(|b| {
            let id = b.get("id").and_then(|v| v.as_str()).map(str::to_string);
            id.map(|id| (id, b))
        })
        .collect();
    let mut keys: BTreeSet<String> = BTreeSet::new();
    keys.extend(base_map.keys().cloned());
    keys.extend(local_map.keys().cloned());
    keys.extend(remote_map.keys().cloned());
    let mut merged_blocks: Vec<Value> = Vec::new();
    let mut conflicts: Vec<Value> = Vec::new();
    for block in keys {
        let b = base_map.get(&block);
        let l = local_map.get(&block);
        let r = remote_map.get(&block);
        let bd = b.map(|v| v.to_string()).unwrap_or_default();
        let ld = l.map(|v| v.to_string()).unwrap_or_default();
        let rd = r.map(|v| v.to_string()).unwrap_or_default();
        if ld == rd {
            if let Some(v) = l.or(r) {
                merged_blocks.push(v.clone());
            }
            continue;
        }
        if bd == ld {
            if let Some(v) = r {
                merged_blocks.push(v.clone());
            }
            continue;
        }
        if bd == rd {
            if let Some(v) = l {
                merged_blocks.push(v.clone());
            }
            continue;
        }
        let base_text = b.map(block_text).unwrap_or_default();
        let local_text = l.map(block_text).unwrap_or_default();
        let remote_text = r.map(block_text).unwrap_or_default();
        conflicts.push(json!({
            "block_id": block,
            "base": base_text,
            "local": local_text,
            "remote": remote_text
        }));
        if let Some(v) = l {
            merged_blocks.push(v.clone());
        }
    }
    let mut merged = local
        .or(remote)
        .cloned()
        .ok_or_else(|| usage("草稿冲突缺少 local/remote 对象"))?;
    let mut payload = merged
        .get("payload")
        .and_then(|p| p.as_object())
        .cloned()
        .ok_or_else(|| usage("草稿对象缺 payload"))?;
    payload.insert("blocks".to_string(), Value::Array(merged_blocks));
    let payload_value = Value::Object(payload);
    let digest = digest_value(&payload_value)?;
    merged["payload"] = payload_value;
    merged["digest"] = Value::String(digest);
    merged["source"] = Value::String("merged".to_string());
    let _ = (project_id, kind, id);
    Ok((merged, conflicts))
}

fn merge_objects(
    project_id: &str,
    base: &[Value],
    local: &[Value],
    remote: &[Value],
) -> Result<(Vec<Value>, Vec<Value>), CoreError> {
    let base_map = object_map(base)?;
    let local_map = object_map(local)?;
    let remote_map = object_map(remote)?;
    let mut keys: BTreeSet<String> = BTreeSet::new();
    keys.extend(base_map.keys().cloned());
    keys.extend(local_map.keys().cloned());
    keys.extend(remote_map.keys().cloned());
    let mut objects: Vec<Value> = Vec::new();
    let mut conflicts: Vec<Value> = Vec::new();
    for key in keys {
        let b = base_map.get(&key);
        let l = local_map.get(&key);
        let r = remote_map.get(&key);
        let bd = digest_of(b);
        let ld = digest_of(l);
        let rd = digest_of(r);
        let kind = l
            .or(r)
            .or(b)
            .map(|v| text(v, "kind"))
            .transpose()?
            .unwrap_or("");
        let id = l
            .or(r)
            .or(b)
            .map(|v| text(v, "id"))
            .transpose()?
            .unwrap_or("");

        // 一边缺失：新增/删除
        if l.is_none() || r.is_none() {
            if l.is_none() && r.is_none() {
                continue;
            }
            if let Some(v) = r {
                if l.is_none() && b.is_none() {
                    objects.push(v.clone());
                    continue;
                }
            }
            if let Some(v) = l {
                if r.is_none() && b.is_none() {
                    objects.push(v.clone());
                    continue;
                }
            }
            // 一边删除、一边编辑（或删除）：删除优先但保留编辑冲突
            let survivor = l.or(r).cloned().unwrap_or(Value::Null);
            conflicts.push(conflict_value(project_id, kind, id, b, l, r, Vec::new()));
            let mut obj = survivor;
            if obj.is_object() {
                obj["deleted"] = Value::Bool(true);
                obj["source"] = Value::String("deleted".to_string());
            }
            objects.push(obj);
            continue;
        }

        if ld == rd {
            objects.push(l.unwrap().clone());
            continue;
        }
        if bd == ld {
            objects.push(r.unwrap().clone());
            continue;
        }
        if bd == rd {
            objects.push(l.unwrap().clone());
            continue;
        }

        // 两边都改：草稿走块级合并，其他保留 local + 冲突
        if kind == "draft" && payload_blocks(l.unwrap()).is_some() {
            let (merged, blocks) = merge_draft(project_id, kind, id, b, l, r)?;
            if !blocks.is_empty() {
                conflicts.push(conflict_value(project_id, kind, id, b, l, r, blocks));
            }
            objects.push(merged);
        } else {
            conflicts.push(conflict_value(project_id, kind, id, b, l, r, Vec::new()));
            let mut obj = l.unwrap().clone();
            obj["source"] = Value::String("local".to_string());
            objects.push(obj);
        }
    }
    objects.sort_by_key(|v| {
        (
            v.get("kind")
                .and_then(|x| x.as_str())
                .unwrap_or("")
                .to_string(),
            v.get("id")
                .and_then(|x| x.as_str())
                .unwrap_or("")
                .to_string(),
        )
    });
    Ok((objects, conflicts))
}

pub fn sync_status(req: &Value) -> OpOutcome {
    let objects = arr(req, "objects")?;
    let state = req.get("state").and_then(|v| v.as_object());
    let mut previous: BTreeMap<String, String> = BTreeMap::new();
    if let Some(state) = state {
        if let Some(rows) = state.get("objects").and_then(|v| v.as_object()) {
            for (key, value) in rows {
                if let Some(digest) = value.get("digest").and_then(|v| v.as_str()) {
                    previous.insert(key.clone(), digest.to_string());
                }
            }
        }
    }
    let mut current: BTreeMap<String, String> = BTreeMap::new();
    let mut removed: Vec<Value> = Vec::new();
    for object in objects {
        let key = object_key(object)?;
        let digest = object_digest(object)?.to_string();
        if deleted(Some(object)) {
            removed.push(
                json!({"kind": text(object, "kind")?, "id": text(object, "id")?, "digest": digest}),
            );
        } else {
            current.insert(key, digest);
        }
    }
    let mut added = Vec::new();
    let mut changed = Vec::new();
    for (key, digest) in &current {
        match previous.get(key) {
            None => added.push(json!({"key": key, "digest": digest})),
            Some(old) if old != digest => {
                changed.push(json!({"key": key, "old_digest": old, "new_digest": digest}))
            }
            _ => {}
        }
    }
    for (key, digest) in &previous {
        if !current.contains_key(key) {
            removed.push(json!({"key": key, "digest": digest}));
        }
    }
    Ok((
        0,
        json!({
            "schema": "nf-sync-status/1",
            "project_id": state.and_then(|s| s.get("project_id")).and_then(|v| v.as_str()).unwrap_or(""),
            "added": added,
            "changed": changed,
            "removed": removed,
            "counts": {"added": added.len(), "changed": changed.len(), "removed": removed.len()}
        }),
    ))
}

pub fn sync_export(req: &Value) -> OpOutcome {
    let project_id = req
        .get("project_id")
        .and_then(|v| v.as_str())
        .ok_or_else(|| usage("缺字段 project_id"))?;
    let device_id = req
        .get("device_id")
        .and_then(|v| v.as_str())
        .ok_or_else(|| usage("缺字段 device_id"))?;
    let created_at = req
        .get("created_at")
        .and_then(|v| v.as_str())
        .ok_or_else(|| usage("缺字段 created_at（同步包必须显式时间）"))?;
    let state = req.get("state").and_then(|v| v.as_object());
    let base_digest = state
        .and_then(|s| s.get("base_digest"))
        .and_then(|v| v.as_str())
        .or_else(|| req.get("base_digest").and_then(|v| v.as_str()))
        .unwrap_or("");
    let mut previous: BTreeMap<String, String> = BTreeMap::new();
    if let Some(state) = state {
        if let Some(rows) = state.get("objects").and_then(|v| v.as_object()) {
            for (key, value) in rows {
                if let Some(digest) = value.get("digest").and_then(|v| v.as_str()) {
                    previous.insert(key.clone(), digest.to_string());
                }
            }
        }
    }
    let mut objects: Vec<Value> = Vec::new();
    let mut tombstones: Vec<Value> = Vec::new();
    for object in arr(req, "objects")? {
        let key = object_key(object)?;
        let digest = object_digest(object)?.to_string();
        if deleted(Some(object)) {
            tombstones.push(tombstone(
                text(object, "kind")?,
                text(object, "id")?,
                object
                    .get("deleted_at")
                    .and_then(|v| v.as_str())
                    .unwrap_or(created_at),
            ));
            continue;
        }
        if previous.get(&key) == Some(&digest) {
            continue;
        }
        let mut item = json!({
            "kind": text(object, "kind")?,
            "id": text(object, "id")?,
            "digest": digest,
            "deleted": false,
            "version_vector": object.get("version_vector").cloned().unwrap_or(json!({}))
        });
        if let Some(prev) = previous.get(&key) {
            item["prev_digest"] = Value::String(prev.clone());
        }
        objects.push(item);
    }
    for row in opt_arr(req, "tombstones")? {
        tombstones.push(row.clone());
    }
    // 去重墓碑
    let mut seen: BTreeSet<String> = BTreeSet::new();
    tombstones.retain(|t| {
        let key = format!(
            "{}:{}",
            t.get("kind").and_then(|v| v.as_str()).unwrap_or(""),
            t.get("id").and_then(|v| v.as_str()).unwrap_or("")
        );
        seen.insert(key)
    });
    objects.sort_by_key(|v| {
        (
            v.get("kind")
                .and_then(|x| x.as_str())
                .unwrap_or("")
                .to_string(),
            v.get("id")
                .and_then(|x| x.as_str())
                .unwrap_or("")
                .to_string(),
        )
    });
    let manifest = json!({
        "project_id": project_id,
        "base_digest": base_digest,
        "objects": objects,
        "tombstones": tombstones
    });
    let manifest_sha256 = digest_value(&manifest)?;
    let bundle_id = format!("sb_{}", &manifest_sha256[..20]);
    Ok((
        0,
        json!({
            "schema": "nf-sync-bundle/1",
            "bundle_id": bundle_id,
            "project_id": project_id,
            "base_digest": base_digest,
            "created_at": created_at,
            "device_id": device_id,
            "objects": objects,
            "tombstones": tombstones,
            "manifest_sha256": manifest_sha256
        }),
    ))
}

pub fn sync_merge(req: &Value) -> OpOutcome {
    let project_id = req
        .get("project_id")
        .and_then(|v| v.as_str())
        .ok_or_else(|| usage("缺字段 project_id"))?;
    let (objects, conflicts) = merge_objects(
        project_id,
        opt_arr(req, "base")?,
        opt_arr(req, "local")?,
        opt_arr(req, "remote")?,
    )?;
    Ok((
        0,
        json!({
            "schema": "nf-sync-merge/1",
            "project_id": project_id,
            "objects": objects,
            "conflicts": conflicts,
            "ok": conflicts.is_empty(),
            "counts": {"objects": objects.len(), "conflicts": conflicts.len()}
        }),
    ))
}

pub fn sync_apply(req: &Value) -> OpOutcome {
    let project_id = req
        .get("project_id")
        .and_then(|v| v.as_str())
        .ok_or_else(|| usage("缺字段 project_id"))?;
    let base = opt_arr(req, "base")?;
    let local = opt_arr(req, "local")?;
    let remote = opt_arr(req, "remote")?;
    let (mut objects, mut conflicts) = merge_objects(project_id, base, local, remote)?;
    let local_map = object_map(local)?;
    let remote_map = object_map(remote)?;
    let mut applied = Vec::new();
    for row in opt_arr(req, "resolutions")? {
        let kind = row
            .get("object_kind")
            .and_then(|v| v.as_str())
            .ok_or_else(|| usage("resolution 缺 object_kind"))?;
        let id = row
            .get("object_id")
            .and_then(|v| v.as_str())
            .ok_or_else(|| usage("resolution 缺 object_id"))?;
        let resolution = row
            .get("resolution")
            .and_then(|v| v.as_str())
            .ok_or_else(|| usage("resolution 缺 resolution"))?;
        if !["keep_local", "keep_remote", "merge"].contains(&resolution) {
            return Err(usage(format!("未知 resolution: {resolution}")));
        }
        let key = format!("{kind}:{id}");
        if resolution != "merge" {
            let source = if resolution == "keep_local" {
                &local_map
            } else {
                &remote_map
            };
            let value = source
                .get(&key)
                .ok_or_else(|| usage(format!("resolution 对象不存在: {key}")))?
                .clone();
            if let Some(slot) = objects.iter_mut().find(|v| {
                v.get("kind").and_then(|x| x.as_str()) == Some(kind)
                    && v.get("id").and_then(|x| x.as_str()) == Some(id)
            }) {
                *slot = value;
            } else {
                objects.push(value);
            }
            conflicts.retain(|c| {
                !(c.get("object_kind").and_then(|x| x.as_str()) == Some(kind)
                    && c.get("object_id").and_then(|x| x.as_str()) == Some(id))
            });
        }
        applied.push(json!({"object_kind": kind, "object_id": id, "resolution": resolution}));
    }
    objects.sort_by_key(|v| {
        (
            v.get("kind")
                .and_then(|x| x.as_str())
                .unwrap_or("")
                .to_string(),
            v.get("id")
                .and_then(|x| x.as_str())
                .unwrap_or("")
                .to_string(),
        )
    });
    Ok((
        0,
        json!({
            "schema": "nf-sync-apply/1",
            "project_id": project_id,
            "objects": objects,
            "conflicts": conflicts,
            "applied": applied,
            "ok": conflicts.is_empty(),
            "counts": {"objects": objects.len(), "unresolved": conflicts.len()}
        }),
    ))
}
