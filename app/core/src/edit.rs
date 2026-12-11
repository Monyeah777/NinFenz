//! D1：`nf-edit/1` 的追加与重放（块级归属）。
//!
//! 契约（`app/docs/CONTRACT.md` §5.16）：
//! - 一条编辑 = 记录谁（`actor`）、在什么基础上（`basis.digest`）、对哪个块（`target.block`）、做了什么（`patch`）；
//! - 日志靠 `prev` 串成链（`prev` = 上一条的 `entry_digest`），重放时逐条校验 `basis.digest` 与当时的文档摘要；
//!   任何一处对不上 → `NF-EDT-001`，不静默修补；
//! - 块补丁支持 `replace` / `insert` / `delete` / `move`；`set-slot` 明确未实现（`NF-EDT-003`），不假装成功；
//! - 每次改完重算块 hash 与祖先 hash（与 sdir 导入同一口径），所以重放结果可被 `sdir-validate` 验收。

use crate::canonical::digest_value;
use crate::error::{CoreError, OpOutcome};
use crate::ops::{req_value, usage};
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;

const EDIT_SCHEMA: &str = "nf-edit/1";
const SDIR_SCHEMA: &str = "nf-sdir/1";

/// 摘要剔除路径（CONTRACT §7）：`prev` 是链本身、`approval.at` 是人读时间。
const EXCLUDES: [&str; 2] = ["prev", "$.approval.at"];

fn excludes_vec() -> Vec<String> {
    EXCLUDES.iter().map(|s| s.to_string()).collect()
}

fn entry_digest(entry: &Value) -> Result<String, CoreError> {
    crate::canonical::digest_with_excludes(entry, &excludes_vec())
}

fn doc_digest(doc: &Value) -> Result<String, CoreError> {
    digest_value(doc)
}

fn edit_err(code: &str, msg: impl Into<String>) -> CoreError {
    let base = CoreError::new(code).with_message(msg);
    match code {
        "NF-EDT-001" => base.with_exit(1),
        _ => base.with_exit(3),
    }
}

/// 块 hash 与祖先 hash 重算：口径同 `sdir/parse.rs::finalize`
///（type/text/attrs/children 的 hash 列表 + 可选 page/bbox）。
fn rehash(block: &mut Value) -> Result<String, CoreError> {
    let child_hashes: Vec<Value> = {
        let obj = block
            .as_object_mut()
            .ok_or_else(|| edit_err("NF-EDT-002", "块应为对象"))?;
        if let Some(Value::Array(children)) = obj.get_mut("children") {
            let mut out = Vec::new();
            for c in children.iter_mut() {
                out.push(Value::String(rehash(c)?));
            }
            out
        } else {
            Vec::new()
        }
    };
    let obj = block.as_object_mut().unwrap();
    let mut m = Map::new();
    m.insert(
        "type".into(),
        obj.get("type")
            .cloned()
            .unwrap_or(Value::String(String::new())),
    );
    m.insert(
        "text".into(),
        obj.get("text")
            .cloned()
            .unwrap_or(Value::String(String::new())),
    );
    m.insert(
        "attrs".into(),
        obj.get("attrs").cloned().unwrap_or(json!({})),
    );
    m.insert("children".into(), Value::Array(child_hashes));
    if let Some(p) = obj.get("page") {
        m.insert("page".into(), p.clone());
    }
    if let Some(b) = obj.get("bbox") {
        m.insert("bbox".into(), b.clone());
    }
    let hash = digest_value(&Value::Object(m))?;
    obj.insert("hash".into(), Value::String(hash.clone()));
    Ok(hash)
}

/// `target.doc` 与 `basis.digest` 必须指同一份文档：一条编辑不能"改 A 却声称基于 B"。
fn check_target_matches_basis(entry: &Value) -> Result<(), CoreError> {
    let doc = entry
        .get("target")
        .and_then(|t| t.get("doc"))
        .and_then(|d| d.as_str())
        .unwrap_or("");
    let basis = entry
        .get("basis")
        .and_then(|b| b.get("digest"))
        .and_then(|d| d.as_str())
        .unwrap_or("");
    if doc != basis {
        return Err(edit_err(
            "NF-EDT-001",
            format!("target.doc 与 basis.digest 不一致（{doc} / {basis}）：一条编辑只能基于它改的那份文档"),
        ));
    }
    Ok(())
}

/// AI 不得自签：需要批准时 `by` 不能为空，也不能等于操作者自己。
fn check_no_self_sign(entry: &Value) -> Result<(), CoreError> {
    let required = entry
        .get("approval")
        .and_then(|a| a.get("required"))
        .and_then(|r| r.as_bool())
        .unwrap_or(false);
    if !required {
        return Ok(());
    }
    let by = entry
        .get("approval")
        .and_then(|a| a.get("by"))
        .and_then(|b| b.as_str())
        .unwrap_or("");
    if by.is_empty() {
        return Err(edit_err("NF-EDT-001", "需要人工批准但 approval.by 为空"));
    }
    let actor_id = entry
        .get("actor")
        .and_then(|a| a.get("id"))
        .and_then(|i| i.as_str())
        .unwrap_or("");
    let actor_kind = entry
        .get("actor")
        .and_then(|a| a.get("kind"))
        .and_then(|k| k.as_str())
        .unwrap_or("");
    if actor_kind == "ai" && by == actor_id {
        return Err(edit_err(
            "NF-EDT-001",
            format!("AI 不得自签：approval.by（{by}）不能是操作者自己"),
        ));
    }
    Ok(())
}

fn find_block_id<'a>(v: &'a Value, id: &str) -> Option<&'a Value> {
    if v.get("id").and_then(|x| x.as_str()) == Some(id) {
        return Some(v);
    }
    for c in v
        .get("children")
        .and_then(|x| x.as_array())
        .into_iter()
        .flatten()
    {
        if let Some(f) = find_block_id(c, id) {
            return Some(f);
        }
    }
    None
}

/// 在树里就地改块；返回是否命中。`f` 拿到的是块对象。
fn mutate_block(
    v: &mut Value,
    id: &str,
    f: &mut dyn FnMut(&mut Value) -> Result<(), CoreError>,
) -> bool {
    if v.get("id").and_then(|x| x.as_str()) == Some(id) {
        return f(v).map(|_| true).unwrap_or(false);
    }
    if let Some(children) = v.get_mut("children").and_then(|c| c.as_array_mut()) {
        for c in children.iter_mut() {
            if mutate_block(c, id, f) {
                return true;
            }
        }
    }
    false
}

/// 从父块的 children 里移除指定 id（delete / move 用）；返回是否找到父块。
fn detach(v: &mut Value, id: &str) -> Option<Value> {
    let in_children = v
        .get("children")
        .and_then(|c| c.as_array())
        .map(|a| {
            a.iter()
                .any(|x| x.get("id").and_then(|i| i.as_str()) == Some(id))
        })
        .unwrap_or(false);
    if in_children {
        let children = v.get_mut("children").unwrap().as_array_mut().unwrap();
        let pos = children
            .iter()
            .position(|x| x.get("id").and_then(|i| i.as_str()) == Some(id))?;
        return Some(children.remove(pos));
    }
    if let Some(children) = v.get_mut("children").and_then(|c| c.as_array_mut()) {
        for c in children.iter_mut() {
            if let Some(found) = detach(c, id) {
                return Some(found);
            }
        }
    }
    None
}

fn insert_after(v: &mut Value, anchor: &str, block: Value) -> bool {
    let children = match v.get_mut("children").and_then(|c| c.as_array_mut()) {
        Some(c) => c,
        None => return false,
    };
    if let Some(pos) = children
        .iter()
        .position(|x| x.get("id").and_then(|i| i.as_str()) == Some(anchor))
    {
        children.insert(pos + 1, block);
        return true;
    }
    children
        .iter_mut()
        .any(|c| insert_after(c, anchor, block.clone()))
}

fn blocks_mut(doc: &mut Value) -> &mut Vec<Value> {
    doc.get_mut("blocks")
        .and_then(|b| b.as_array_mut())
        .expect("check_sdir 已保证 blocks 存在")
}

fn find_in_doc<'a>(doc: &'a Value, id: &str) -> Option<&'a Value> {
    doc.get("blocks")
        .and_then(|b| b.as_array())
        .into_iter()
        .flatten()
        .find_map(|b| find_block_id(b, id))
}

fn mutate_in_doc(
    doc: &mut Value,
    id: &str,
    f: &mut dyn FnMut(&mut Value) -> Result<(), CoreError>,
) -> bool {
    for b in blocks_mut(doc).iter_mut() {
        if mutate_block(b, id, f) {
            return true;
        }
    }
    false
}

fn detach_from_doc(doc: &mut Value, id: &str) -> Option<Value> {
    for b in blocks_mut(doc).iter_mut() {
        if let Some(found) = detach(b, id) {
            return Some(found);
        }
    }
    None
}

fn insert_in_doc(doc: &mut Value, anchor: &str, block: Value) -> bool {
    for b in blocks_mut(doc).iter_mut() {
        if insert_after(b, anchor, block.clone()) {
            return true;
        }
    }
    false
}

fn rehash_doc(doc: &mut Value) -> Result<(), CoreError> {
    for b in blocks_mut(doc).iter_mut() {
        rehash(b)?;
    }
    Ok(())
}

/// 新块要能进 SDIR：必须同时补 provenance 与 accessibility（见 sdir/validate.rs 的两条完整性判据）。
/// 归属来源取锚点块：插入内容通常来自同一份素材，把断链留在文档里比报错更糟。
fn attach_new_block(doc: &mut Value, anchor: &str, new_id: &str) -> Result<(), CoreError> {
    let prov = doc
        .get("provenance")
        .and_then(|p| p.as_array())
        .and_then(|arr| {
            arr.iter()
                .find(|e| e.get("block").and_then(|b| b.as_str()) == Some(anchor))
                .cloned()
        })
        .ok_or_else(|| {
            edit_err(
                "NF-EDT-002",
                format!("锚点块 {anchor} 没有溯源，无法给新块定归属"),
            )
        })?;
    let a11y = doc
        .get("accessibility")
        .and_then(|p| p.as_array())
        .and_then(|arr| {
            arr.iter()
                .find(|e| e.get("block").and_then(|b| b.as_str()) == Some(anchor))
                .cloned()
        })
        .ok_or_else(|| {
            edit_err(
                "NF-EDT-002",
                format!("锚点块 {anchor} 没有可访问性记录，无法给新块补"),
            )
        })?;

    let max_order = doc
        .get("accessibility")
        .and_then(|a| a.as_array())
        .map(|arr| {
            arr.iter()
                .filter_map(|e| e.get("reading_order").and_then(|v| v.as_u64()))
                .max()
                .unwrap_or(0)
        })
        .unwrap_or(0);

    let mut prov_new = prov;
    prov_new["block"] = Value::String(new_id.to_string());
    prov_new["transform"] = json!(["edit-insert"]);

    let mut a11y_new = a11y;
    a11y_new["block"] = Value::String(new_id.to_string());
    a11y_new["reading_order"] = json!(max_order + 1);
    a11y_new["missing"] = json!([]);

    if let Some(arr) = doc.get_mut("provenance").and_then(|p| p.as_array_mut()) {
        arr.push(prov_new);
    }
    if let Some(arr) = doc.get_mut("accessibility").and_then(|p| p.as_array_mut()) {
        arr.push(a11y_new);
    }
    Ok(())
}

/// 删块时把它在 provenance / accessibility / relations 里的引用一起收掉，避免留下悬空引用。
fn detach_block_records(doc: &mut Value, id: &str) {
    for key in ["provenance", "accessibility"] {
        if let Some(arr) = doc.get_mut(key).and_then(|p| p.as_array_mut()) {
            arr.retain(|e| e.get("block").and_then(|b| b.as_str()) != Some(id));
        }
    }
    if let Some(arr) = doc.get_mut("relations").and_then(|p| p.as_array_mut()) {
        arr.retain(|r| {
            let from = r.get("from").and_then(|x| x.as_str()).unwrap_or("");
            let to = r.get("to").and_then(|x| x.as_str()).unwrap_or("");
            from != id && to != id
        });
    }
}

fn check_sdir(doc: &Value) -> Result<(), CoreError> {
    let kind = doc.get("schema").and_then(|v| v.as_str()).unwrap_or("");
    if kind != SDIR_SCHEMA {
        return Err(usage(format!(
            "编辑只能作用于 {SDIR_SCHEMA} 文档（收到 {kind}）"
        )));
    }
    Ok(())
}

fn apply_patch(doc: &mut Value, entry: &Value) -> Result<String, CoreError> {
    let patch = entry
        .get("patch")
        .ok_or_else(|| edit_err("NF-EDT-003", "编辑缺 patch"))?;
    let kind = patch.get("kind").and_then(|v| v.as_str()).unwrap_or("");
    let value = patch.get("value").cloned().unwrap_or(json!({}));
    let block_id = entry
        .get("target")
        .and_then(|t| t.get("block"))
        .and_then(|b| b.as_str())
        .unwrap_or("")
        .to_string();

    match kind {
        "replace" => {
            if find_in_doc(doc, &block_id).is_none() {
                return Err(edit_err("NF-EDT-002", format!("块不存在：{block_id}")));
            }
            let text = value
                .get("text")
                .and_then(|v| v.as_str())
                .ok_or_else(|| usage("replace 需要 patch.value.text"))?
                .to_string();
            mutate_in_doc(doc, &block_id, &mut |b| {
                b.as_object_mut()
                    .unwrap()
                    .insert("text".into(), Value::String(text.clone()));
                Ok(())
            });
            Ok(block_id)
        }
        "delete" => {
            if detach_from_doc(doc, &block_id).is_none() {
                return Err(edit_err("NF-EDT-002", format!("块不存在：{block_id}")));
            }
            detach_block_records(doc, &block_id);
            Ok(block_id)
        }
        "insert" => {
            let new_id = value
                .get("id")
                .and_then(|v| v.as_str())
                .ok_or_else(|| usage("insert 需要 patch.value.id"))?
                .to_string();
            if find_in_doc(doc, &new_id).is_some() {
                return Err(edit_err("NF-EDT-002", format!("块 id 已存在：{new_id}")));
            }
            let node = json!({
                "id": new_id,
                "type": value.get("type").and_then(|v| v.as_str()).unwrap_or("paragraph"),
                "text": value.get("text").and_then(|v| v.as_str()).unwrap_or(""),
                "attrs": value.get("attrs").cloned().unwrap_or(json!({})),
            });
            if !insert_in_doc(doc, &block_id, node) {
                return Err(edit_err(
                    "NF-EDT-002",
                    format!("插入锚点不存在：{block_id}"),
                ));
            }
            attach_new_block(doc, &block_id, &new_id)?;
            Ok(new_id)
        }
        "move" => {
            let after = value
                .get("after")
                .and_then(|v| v.as_str())
                .ok_or_else(|| usage("move 需要 patch.value.after"))?
                .to_string();
            if block_id == after {
                return Err(usage("move 的锚点不能是它自己"));
            }
            let node = detach_from_doc(doc, &block_id)
                .ok_or_else(|| edit_err("NF-EDT-002", format!("块不存在：{block_id}")))?;
            if !insert_in_doc(doc, &after, node) {
                return Err(edit_err("NF-EDT-002", format!("移动锚点不存在：{after}")));
            }
            Ok(block_id)
        }
        "set-slot" => Err(edit_err(
            "NF-EDT-003",
            "set-slot 尚未实现（槽位级编辑等 nf-edit/2）；请改用块级 replace",
        )),
        other => Err(edit_err("NF-EDT-003", format!("未知补丁类型：{other}"))),
    }
}

/// 单条追加：校验 schema → 校验 seq/prev 接得上 → 返回新日志。
pub fn edit_append(req: &Value) -> OpOutcome {
    let log = req
        .get("log")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default();
    let entry = req_value(req, "edit")?;

    let issues = crate::schema::validate("nf-edit", entry);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!(
                "编辑记录未通过 nf-edit/1 自检: {}",
                crate::schema::first_issue_text(&issues)
            ))
            .with_exit(3));
    }

    let want_seq = log.len() as u64;
    let seq = entry
        .get("seq")
        .and_then(|v| v.as_u64())
        .unwrap_or(u64::MAX);
    if seq != want_seq {
        return Err(edit_err(
            "NF-EDT-001",
            format!("seq 应为 {want_seq}（追加位置），收到 {seq}"),
        ));
    }
    let prev_want = match log.last() {
        None => String::new(),
        Some(last) => entry_digest(last)?,
    };
    let prev = entry.get("prev").and_then(|v| v.as_str()).unwrap_or("");
    if prev != prev_want {
        return Err(edit_err(
            "NF-EDT-001",
            format!("prev 与上一条摘要不一致（期望 {prev_want}，收到 {prev}）"),
        ));
    }

    check_target_matches_basis(entry)?;
    check_no_self_sign(entry)?;

    let mut out = log.clone();
    out.push(entry.clone());
    Ok((
        0,
        json!({
            "schema": "nf-edit-log/1",
            "count": out.len(),
            "op_digest": entry_digest(entry)?,
            "log": out,
        }),
    ))
}

/// 重放：按 seq 依次校验链与 basis，应用补丁，返回结果文档与逐条归属。
pub fn edit_replay(req: &Value) -> OpOutcome {
    let mut doc = req_value(req, "doc")?.clone();
    check_sdir(&doc)?;
    let log = req
        .get("log")
        .and_then(|v| v.as_array())
        .cloned()
        .ok_or_else(|| usage("edit-replay 需要 log 数组"))?;

    let mut sorted = log.clone();
    sorted.sort_by_key(|e| e.get("seq").and_then(|v| v.as_u64()).unwrap_or(u64::MAX));

    let mut applied: Vec<Value> = Vec::new();
    let mut seen_seq: BTreeSet<u64> = BTreeSet::new();
    let mut prev_expect = String::new();

    for entry in &sorted {
        let issues = crate::schema::validate("nf-edit", entry);
        if !issues.is_empty() {
            return Err(CoreError::new("NF-E-002")
                .with_message(format!(
                    "日志里有不合 nf-edit/1 的记录: {}",
                    crate::schema::first_issue_text(&issues)
                ))
                .with_exit(3));
        }
        let seq = entry
            .get("seq")
            .and_then(|v| v.as_u64())
            .unwrap_or(u64::MAX);
        if !seen_seq.insert(seq) {
            return Err(edit_err("NF-EDT-001", format!("seq 重复：{seq}")));
        }
        let prev = entry.get("prev").and_then(|v| v.as_str()).unwrap_or("");
        if prev != prev_expect {
            return Err(edit_err(
                "NF-EDT-001",
                format!("第 {seq} 条的 prev 与链不一致（期望 {prev_expect}，收到 {prev}）"),
            ));
        }
        let basis = entry
            .get("basis")
            .and_then(|b| b.get("digest"))
            .and_then(|d| d.as_str())
            .unwrap_or("");
        let actual = doc_digest(&doc)?;
        if basis != actual {
            return Err(edit_err(
                "NF-EDT-001",
                format!("第 {seq} 条的 basis 与当前文档摘要不一致（期望 {basis}，实际 {actual}）"),
            ));
        }
        check_target_matches_basis(entry)?;
        check_no_self_sign(entry)?;

        let touched = apply_patch(&mut doc, entry)?;
        rehash_doc(&mut doc)?;
        prev_expect = entry_digest(entry)?;
        applied.push(json!({
            "op_id": entry.get("op_id").cloned().unwrap_or(Value::Null),
            "seq": seq,
            "actor": entry.get("actor").cloned().unwrap_or(Value::Null),
            "block": touched,
            "kind": entry.get("patch").and_then(|p| p.get("kind")).cloned().unwrap_or(Value::Null),
        }));
    }

    Ok((
        0,
        json!({
            "schema": "nf-edit-replay/1",
            "doc": doc,
            "doc_digest": doc_digest(&doc)?,
            "applied": applied,
            "log_digest": if prev_expect.is_empty() { Value::Null } else { Value::String(prev_expect) },
        }),
    ))
}
