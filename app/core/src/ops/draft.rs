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
        block.insert("level".into(), json!(2));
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

    let seed = format!("{}\u{0}{}", title, serde_json::to_string(&blocks).unwrap_or_default());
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
                    if blocks.iter().any(|b| b.get("id").and_then(|v| v.as_str()) == Some(id)) {
                        return Err(usage(format!("块 id 已存在：{id}")));
                    }
                }
                if block.get("id").is_none() {
                    let mut n = blocks.len() + 1;
                    loop {
                        let id = format!("b_{n:02}");
                        if !blocks.iter().any(|b| b.get("id").and_then(|v| v.as_str()) == Some(id.as_str())) {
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
                let Some(pos) = blocks.iter().position(|b| b.get("id").and_then(|v| v.as_str()) == Some(id)) else {
                    return Err(usage(format!("找不到块 {id}")));
                };
                let mut next = patch.clone();
                next["id"] = json!(id);
                blocks[pos] = next;
            }
            "delete" => {
                let id = req_str(req, "block_id")?;
                let Some(pos) = blocks.iter().position(|b| b.get("id").and_then(|v| v.as_str()) == Some(id)) else {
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
                let Some(pos) = blocks.iter().position(|b| b.get("id").and_then(|v| v.as_str()) == Some(id)) else {
                    return Err(usage(format!("找不到块 {id}")));
                };
                let item = blocks.remove(pos);
                let to = to.min(blocks.len());
                blocks.insert(to, item);
            }
            other => return Err(usage(format!("未知 draft-block-op {other}（insert/update/delete/move）"))),
        }
    }
    redigest(&mut out)?;
    if let Some(err) = fail_schema(&out) {
        return Err(err);
    }
    Ok((0, out))
}
