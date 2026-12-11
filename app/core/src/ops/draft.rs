//! 草稿：draft-create（正文投影；结构仍由 nf-md-spec 承载）。

use crate::canonical::digest_value;
use crate::error::{CoreError, OpOutcome};
use crate::ops::{opt_str, usage};
use crate::schema::validate;
use serde_json::{json, Map, Value};

fn fail_schema(draft: &Value) -> Option<CoreError> {
    let issues = validate("nf-draft", draft);
    issues.first().map(|issue| {
        CoreError::new("NF-E-002")
            .with_message(format!("草稿不满足 nf-draft/1: {}", issue.message))
            .at(issue.path.clone())
    })
}

fn block_from_text(kind: &str, text: &str, index: usize) -> Value {
    let ty = match kind {
        "heading" => "heading",
        "list" => "list",
        "code" => "code",
        "table" => "table",
        _ => "paragraph",
    };
    let mut block = Map::new();
    block.insert("id".into(), json!(format!("b_{:02}", index + 1)));
    block.insert("type".into(), json!(ty));
    block.insert("text".into(), json!(text));
    if ty == "heading" {
        // Markdown 标题层级是显式信息：# 数决定 level；没有 # 的标题默认 2。
        let hashes = text.chars().take_while(|c| *c == '#').count();
        let level = if hashes == 0 { 2 } else { hashes.clamp(1, 6) };
        block.insert("level".into(), json!(level));
    }
    Value::Object(block)
}

/// 从文本或显式 blocks 生成一个可落盘的草稿对象；不写盘。
pub fn draft_create(req: &Value) -> OpOutcome {
    let title = opt_str(req, "title")?.unwrap_or("未命名草稿").to_string();
    let project_id = opt_str(req, "project_id")?;
    let lang = opt_str(req, "lang")?.unwrap_or("zh").to_string();

    let blocks: Vec<Value> = if let Some(list) = req.get("blocks") {
        let Some(arr) = list.as_array() else {
            return Err(usage("blocks 必须是数组"));
        };
        if arr.is_empty() {
            return Err(usage("blocks 不能为空"));
        }
        arr.clone()
    } else {
        let text = opt_str(req, "text")?.unwrap_or("");
        if text.trim().is_empty() {
            return Err(usage("text 与 blocks 至少给一个（空草稿不能创建）"));
        }
        let doc = crate::zero_slice::parse_markdown(text);
        doc.blocks
            .iter()
            .enumerate()
            .map(|(i, b)| block_from_text(&b.kind, &b.text, i))
            .collect()
    };

    let seed = format!(
        "{}\u{0}{}",
        title,
        serde_json::to_string(&blocks).unwrap_or_default()
    );
    let id = format!(
        "d_{}",
        &digest_value(&Value::String(seed)).unwrap_or_else(|_| "0".repeat(64))[..12]
    );

    let mut draft = json!({
        "schema": "nf-draft/1",
        "id": id,
        "title": title,
        "lang": lang,
        "blocks": blocks,
        "versions": []
    });
    if let Some(pid) = project_id {
        draft["project_id"] = json!(pid);
    }
    let digest = digest_value(&draft)?;
    draft["digest"] = json!(digest);
    if let Some(err) = fail_schema(&draft) {
        return Err(err);
    }
    Ok((0, draft))
}

fn redigest(draft: &mut Value) -> Result<(), CoreError> {
    draft.as_object_mut().map(|m| m.remove("digest"));
    let digest = digest_value(draft)?;
    draft["digest"] = json!(digest);
    Ok(())
}

/// 块级操作：insert/update/delete/move；只改正文块，不动结构。
pub fn draft_block_op(req: &Value) -> OpOutcome {
    use crate::ops::{req_str, req_value};
    let draft = req_value(req, "draft")?;
    if let Some(err) = fail_schema(draft) {
        return Err(err);
    }
    let op = req_str(req, "op")?;
    let mut out = draft.clone();
    {
        let blocks = out
            .get_mut("blocks")
            .and_then(|v| v.as_array_mut())
            .ok_or_else(|| usage("draft.blocks 必须是数组"))?;
        match op {
            "insert" => {
                let mut block = req_value(req, "block")?.clone();
                if let Some(id) = block.get("id").and_then(|v| v.as_str()) {
                    if blocks
                        .iter()
                        .any(|b| b.get("id").and_then(|v| v.as_str()) == Some(id))
                    {
                        return Err(usage(format!("块 id 已存在：{id}")));
                    }
                }
                if block.get("id").is_none() {
                    let mut n = blocks.len() + 1;
                    loop {
                        let id = format!("b_{n:02}");
                        if !blocks
                            .iter()
                            .any(|b| b.get("id").and_then(|v| v.as_str()) == Some(id.as_str()))
                        {
                            block["id"] = json!(id);
                            break;
                        }
                        n += 1;
                    }
                }
                let idx = req
                    .get("index")
                    .and_then(|v| v.as_u64())
                    .map(|v| v as usize)
                    .unwrap_or(blocks.len())
                    .min(blocks.len());
                blocks.insert(idx, block);
            }
            "update" => {
                let id = req_str(req, "block_id")?;
                let patch = req_value(req, "block")?;
                let Some(pos) = blocks
                    .iter()
                    .position(|b| b.get("id").and_then(|v| v.as_str()) == Some(id))
                else {
                    return Err(usage(format!("找不到块 {id}")));
                };
                let mut next = patch.clone();
                next["id"] = json!(id);
                blocks[pos] = next;
            }
            "delete" => {
                let id = req_str(req, "block_id")?;
                let Some(pos) = blocks
                    .iter()
                    .position(|b| b.get("id").and_then(|v| v.as_str()) == Some(id))
                else {
                    return Err(usage(format!("找不到块 {id}")));
                };
                if blocks.len() <= 1 {
                    return Err(usage("草稿至少保留 1 个块（空草稿不能落盘）"));
                }
                blocks.remove(pos);
            }
            "move" => {
                let id = req_str(req, "block_id")?;
                let to = req
                    .get("index")
                    .and_then(|v| v.as_u64())
                    .ok_or_else(|| usage("move 需要 index"))? as usize;
                let Some(pos) = blocks
                    .iter()
                    .position(|b| b.get("id").and_then(|v| v.as_str()) == Some(id))
                else {
                    return Err(usage(format!("找不到块 {id}")));
                };
                let item = blocks.remove(pos);
                let to = to.min(blocks.len());
                blocks.insert(to, item);
            }
            other => {
                return Err(usage(format!(
                    "未知 draft-block-op {other}（insert/update/delete/move）"
                )))
            }
        }
    }
    redigest(&mut out)?;
    if let Some(err) = fail_schema(&out) {
        return Err(err);
    }
    Ok((0, out))
}

fn suggestion_error(sug: &Value) -> Option<CoreError> {
    validate("nf-suggestion", sug).first().map(|issue| {
        CoreError::new("NF-E-002")
            .with_message(format!("建议不满足 nf-suggestion/1: {}", issue.message))
            .at(issue.path.clone())
    })
}

/// 应用一条 AI 建议：唯一落盘路径；patch 确定性应用。
pub fn suggestion_apply(req: &Value) -> OpOutcome {
    use crate::ops::{req_str, req_value};
    let draft = req_value(req, "draft")?;
    let sug = req_value(req, "suggestion")?;
    if let Some(err) = fail_schema(draft) {
        return Err(err);
    }
    if let Some(err) = suggestion_error(sug) {
        return Err(err);
    }
    let target_draft = sug
        .get("target")
        .and_then(|t| t.get("draft_id"))
        .and_then(|v| v.as_str())
        .ok_or_else(|| usage("suggestion.target.draft_id 缺失"))?;
    let draft_id = draft.get("id").and_then(|v| v.as_str()).unwrap_or("");
    if target_draft != draft_id {
        return Err(usage(format!(
            "建议目标草稿 {target_draft} 与当前草稿 {draft_id} 不一致"
        )));
    }
    let patch = sug
        .get("patch")
        .and_then(|v| v.as_object())
        .ok_or_else(|| usage("suggestion.patch 必须是 object"))?;
    let op = patch.get("op").and_then(|v| v.as_str()).unwrap_or("");
    let target_ids: Vec<&str> = sug
        .get("target")
        .and_then(|t| t.get("block_ids"))
        .and_then(|v| v.as_array())
        .map(|a| a.iter().filter_map(|v| v.as_str()).collect())
        .unwrap_or_default();
    if op != "insert" {
        let id = patch
            .get("block_id")
            .and_then(|v| v.as_str())
            .ok_or_else(|| usage("patch.block_id 缺失"))?;
        if !target_ids.contains(&id) {
            return Err(usage(format!("建议目标未包含块 {id}（target.block_ids）")));
        }
    }
    let mut out = draft.clone();
    {
        let blocks = out
            .get_mut("blocks")
            .and_then(|v| v.as_array_mut())
            .ok_or_else(|| usage("draft.blocks 必须是数组"))?;
        match op {
            "replace" => {
                let id = patch
                    .get("block_id")
                    .and_then(|v| v.as_str())
                    .ok_or_else(|| usage("replace 需要 patch.block_id"))?;
                let Some(pos) = blocks
                    .iter()
                    .position(|b| b.get("id").and_then(|v| v.as_str()) == Some(id))
                else {
                    return Err(usage(format!("找不到块 {id}")));
                };
                let mut next = patch
                    .get("block")
                    .cloned()
                    .ok_or_else(|| usage("replace 需要 patch.block"))?;
                next["id"] = json!(id);
                blocks[pos] = next;
            }
            "insert" => {
                let mut block = patch
                    .get("block")
                    .cloned()
                    .ok_or_else(|| usage("insert 需要 patch.block"))?;
                if let Some(id) = block.get("id").and_then(|v| v.as_str()) {
                    if blocks
                        .iter()
                        .any(|b| b.get("id").and_then(|v| v.as_str()) == Some(id))
                    {
                        return Err(usage(format!("块 id 已存在：{id}")));
                    }
                } else {
                    let mut n = blocks.len() + 1;
                    loop {
                        let id = format!("b_{n:02}");
                        if !blocks
                            .iter()
                            .any(|b| b.get("id").and_then(|v| v.as_str()) == Some(id.as_str()))
                        {
                            block["id"] = json!(id);
                            break;
                        }
                        n += 1;
                    }
                }
                let idx = patch
                    .get("index")
                    .and_then(|v| v.as_u64())
                    .map(|v| v as usize)
                    .unwrap_or(blocks.len())
                    .min(blocks.len());
                blocks.insert(idx, block);
            }
            "delete" => {
                let id = patch
                    .get("block_id")
                    .and_then(|v| v.as_str())
                    .ok_or_else(|| usage("delete 需要 patch.block_id"))?;
                let Some(pos) = blocks
                    .iter()
                    .position(|b| b.get("id").and_then(|v| v.as_str()) == Some(id))
                else {
                    return Err(usage(format!("找不到块 {id}")));
                };
                if blocks.len() <= 1 {
                    return Err(usage("草稿至少保留 1 个块"));
                }
                blocks.remove(pos);
            }
            other => return Err(usage(format!("未知 patch.op {other}"))),
        }
    }
    redigest(&mut out)?;
    if let Some(err) = fail_schema(&out) {
        return Err(err);
    }
    Ok((0, out))
}

/// 块级 diff：added/removed/changed/moved；不写盘。
pub fn draft_diff(req: &Value) -> OpOutcome {
    use crate::ops::req_value;
    let from = req_value(req, "from")?;
    let to = req_value(req, "to")?;
    if let Some(err) = fail_schema(from) {
        return Err(err);
    }
    if let Some(err) = fail_schema(to) {
        return Err(err);
    }
    let from_blocks = from
        .get("blocks")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default();
    let to_blocks = to
        .get("blocks")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default();
    let mut changes = Vec::new();
    for (i, b) in from_blocks.iter().enumerate() {
        let id = b.get("id").and_then(|v| v.as_str()).unwrap_or("");
        match to_blocks
            .iter()
            .position(|x| x.get("id").and_then(|v| v.as_str()) == Some(id))
        {
            None => changes.push(json!({"op":"removed","block_id":id,"before":b})),
            Some(j) => {
                let after = &to_blocks[j];
                if digest_value(b)? != digest_value(after)? {
                    changes.push(json!({"op":"changed","block_id":id,"before":b,"after":after}));
                } else if i != j {
                    changes.push(json!({"op":"moved","block_id":id,"from":i,"to":j}));
                }
            }
        }
    }
    for b in &to_blocks {
        let id = b.get("id").and_then(|v| v.as_str()).unwrap_or("");
        if !from_blocks
            .iter()
            .any(|x| x.get("id").and_then(|v| v.as_str()) == Some(id))
        {
            changes.push(json!({"op":"added","block_id":id,"after":b}));
        }
    }
    Ok((
        0,
        json!({
            "schema": "nf-draft-diff/1",
            "from": from.get("digest"),
            "to": to.get("digest"),
            "changes": changes,
        }),
    ))
}

/// 把草稿投影成 nf-md-spec/1（Quick 的“结构投影”；不复制正文）。
pub fn draft_to_spec(req: &Value) -> OpOutcome {
    use crate::ops::{opt_str, req_value};
    let draft = req_value(req, "draft")?;
    if let Some(err) = fail_schema(draft) {
        return Err(err);
    }
    let draft_id = draft.get("id").and_then(|v| v.as_str()).unwrap_or("draft");
    let title = opt_str(req, "title")?
        .map(|s| s.to_string())
        .or_else(|| {
            draft
                .get("title")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string())
        })
        .unwrap_or_else(|| "草稿".to_string());
    let spec_id = opt_str(req, "id")?
        .map(|s| s.to_string())
        .unwrap_or_else(|| format!("spec-{}", draft_id.trim_start_matches("d_")));

    let blocks = draft
        .get("blocks")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default();
    let mut sections: Vec<Value> = Vec::new();
    let mut slots: Vec<Value> = Vec::new();
    let mut current: Option<usize> = None;
    let mut slot_n = 0usize;
    let mut section_n = 0usize;

    for block in blocks {
        let ty = block
            .get("type")
            .and_then(|v| v.as_str())
            .unwrap_or("paragraph");
        let text = block.get("text").and_then(|v| v.as_str()).unwrap_or("");
        if ty == "heading" {
            section_n += 1;
            let sec_id = format!("SEC-{section_n:02}");
            let heading = text.trim().trim_start_matches('#').trim();
            // A11：标题层级来自块自身（缺省 1），让投影出的 spec 能保真渲染 # 数。
            let level = block
                .get("level")
                .and_then(|v| v.as_u64())
                .map(|v| (v as usize).clamp(1, 6))
                .unwrap_or(1);
            sections.push(json!({
                "id": sec_id,
                "title": if heading.is_empty() { "未命名章节" } else { heading },
                "order": section_n,
                "required": true,
                "slots": [],
                "level": level
            }));
            current = Some(sections.len() - 1);
        } else {
            if current.is_none() {
                section_n += 1;
                sections.push(json!({
                    "id": format!("SEC-{section_n:02}"),
                    "title": "正文",
                    "order": section_n,
                    "required": true,
                    "slots": []
                }));
                current = Some(sections.len() - 1);
            }
            slot_n += 1;
            let slot_id = format!("SLT-{slot_n:02}");
            let sec_id = sections[current.unwrap()]["id"]
                .as_str()
                .unwrap_or("SEC-01")
                .to_string();
            let kind = match ty {
                "list" => "list",
                "code" => "code",
                "table" => "table",
                "json" => "json",
                _ => "text",
            };
            let max_chars = text.chars().count().max(200) as u64;
            slots.push(json!({
                "id": slot_id,
                "name": format!("{}块 {:02}", ty, slot_n),
                "section": sec_id,
                "kind": kind,
                "required": true,
                "constraints": [],
                "examples": [],
                "acceptance": [],
                "budget": {"max_chars": max_chars}
            }));
            if let Some(sec) = sections.get_mut(current.unwrap()) {
                sec["slots"].as_array_mut().unwrap().push(json!(slot_id));
            }
        }
    }
    if slots.is_empty() {
        section_n += 1;
        let sec_id = format!("SEC-{section_n:02}");
        sections.push(json!({"id": sec_id, "title": "正文", "order": section_n, "required": true, "slots": ["SLT-01"]}));
        slots.push(json!({
            "id": "SLT-01", "name": "正文", "section": sec_id, "kind": "text",
            "required": true, "constraints": [], "examples": [], "acceptance": [],
            "budget": {"max_chars": 200}
        }));
    }

    let spec = json!({
        "schema": "nf-md-spec/1",
        "id": spec_id,
        "title": title,
        "domain": "freeform",
        "version": "1.0.0",
        "heading_level": 2,
        "sections": sections,
        "slots": slots,
        "constraints": [],
        "acceptance": [],
        "references": []
    });
    let issues = validate("nf-md-spec", &spec);
    if let Some(issue) = issues.first() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!("草稿投影不满足 nf-md-spec/1: {}", issue.message))
            .at(issue.path.clone()));
    }
    Ok((0, spec))
}
