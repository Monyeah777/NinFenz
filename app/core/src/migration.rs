//! nf-migration/1：数据/格式迁移计划与执行；不可逆需显式 confirm。

use crate::error::{CoreError, OpOutcome};
use crate::ops::{opt_str, req_value, usage};
use crate::schema::validate;
use serde_json::{json, Value};

const SCHEMA: &str = "nf-migration/1";

/// 迁移边：from -> to, kind, reversible。链由这些边按 BFS 拼出来（不硬编码单条路径）。
const EDGES: &[(&str, &str, &str, bool)] = &[
    ("nf-draft/1", "nf-doc/1", "draft-to-doc", false),
    ("nf-doc/1", "nf-sdir/1", "sdir-doc-adapter", false),
];

fn find_path(
    from: &str,
    to: &str,
) -> Option<Vec<(&'static str, &'static str, &'static str, bool)>> {
    if from == to {
        return None;
    }
    let mut frontier: Vec<(&str, Vec<usize>)> = vec![(from, Vec::new())];
    let mut seen: std::collections::HashSet<&str> = std::collections::HashSet::new();
    seen.insert(from);
    while !frontier.is_empty() {
        let mut next: Vec<(&str, Vec<usize>)> = Vec::new();
        for (node, used) in frontier {
            for (index, (a, b, _, _)) in EDGES.iter().enumerate() {
                if *a != node || seen.contains(b) {
                    continue;
                }
                let mut path = used.clone();
                path.push(index);
                if *b == to {
                    return Some(path.iter().map(|i| EDGES[*i]).collect());
                }
                seen.insert(b);
                next.push((b, path));
            }
        }
        frontier = next;
    }
    None
}

fn plan_for(from: &str, to: &str) -> Option<Value> {
    let steps: Vec<Value> = if from == to {
        vec![json!({
            "id": "noop", "kind": "noop", "from": from, "to": to, "reversible": true
        })]
    } else {
        let path = find_path(from, to)?;
        path.iter()
            .map(|(a, b, kind, reversible)| {
                json!({
                    "id": kind, "kind": kind, "from": a, "to": b, "reversible": reversible
                })
            })
            .collect()
    };
    let reversible = steps
        .iter()
        .all(|step| step.get("reversible").and_then(|v| v.as_bool()) == Some(true));
    let mut losses: Vec<&str> = Vec::new();
    if from == "nf-draft/1" && to == "nf-sdir/1" {
        losses.push("math/diagram/image 块降级为段落（保留文本）");
    }
    Some(json!({
        "schema": SCHEMA, "from_schema": from, "to_schema": to,
        "steps": steps, "losses": losses, "reversible": reversible
    }))
}

/// nf-draft/1 -> nf-doc/1：标题变 section，正文块保类型；其余块降级为段落（计入 losses）。
fn draft_to_doc(draft: &Value) -> Result<Value, CoreError> {
    let title = draft
        .get("title")
        .and_then(|v| v.as_str())
        .unwrap_or("未命名草稿");
    let sources: Vec<Value> = draft
        .get("sources")
        .and_then(|v| v.as_array())
        .map(|list| {
            list.iter()
                .filter_map(|s| s.get("ref").and_then(|v| v.as_str()).map(|r| json!(r)))
                .collect()
        })
        .unwrap_or_default();
    let blocks = draft
        .get("blocks")
        .and_then(|v| v.as_array())
        .ok_or_else(|| usage("draft-to-doc 需要 doc.blocks"))?;
    let mut out_blocks: Vec<Value> = Vec::new();
    for block in blocks {
        let id = block.get("id").and_then(|v| v.as_str()).unwrap_or("b");
        let kind = block
            .get("type")
            .and_then(|v| v.as_str())
            .unwrap_or("paragraph");
        let text = block.get("text").and_then(|v| v.as_str()).unwrap_or("");
        let mapped = match kind {
            "heading" => json!({"id": id, "type": "section", "title": text, "text": ""}),
            "paragraph" | "list" | "table" | "code" | "quote" => {
                json!({"id": id, "type": kind, "text": text})
            }
            _ => json!({"id": id, "type": "paragraph", "text": text}),
        };
        out_blocks.push(mapped);
    }
    let doc = json!({
        "schema": "nf-doc/1",
        "meta": {"title": title, "sources": sources},
        "blocks": out_blocks
    });
    let issues = validate("nf-doc", &doc);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-MIG-001")
            .with_message(crate::schema::first_issue_text(&issues))
            .with_exit(1));
    }
    Ok(doc)
}

pub fn migrate_plan(req: &Value) -> OpOutcome {
    let from = opt_str(req, "from_schema")?
        .filter(|s| !s.is_empty())
        .ok_or_else(|| usage("migrate-plan 需要 from_schema"))?;
    let to = opt_str(req, "to_schema")?
        .filter(|s| !s.is_empty())
        .ok_or_else(|| usage("migrate-plan 需要 to_schema"))?;
    let plan = plan_for(from, to).ok_or_else(|| {
        CoreError::new("NF-MIG-001")
            .with_message(format!("没有 {from} -> {to} 的迁移路径"))
            .with_exit(1)
    })?;
    let issues = validate("nf-migration", &plan);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-MIG-001")
            .with_message(crate::schema::first_issue_text(&issues))
            .with_exit(1));
    }
    Ok((0, json!({"schema": SCHEMA, "plan": plan})))
}

pub fn migrate_apply(req: &Value) -> OpOutcome {
    let plan = req_value(req, "plan")?;
    let issues = validate("nf-migration", plan);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-MIG-001")
            .with_message(crate::schema::first_issue_text(&issues))
            .with_exit(1));
    }
    let from = plan
        .get("from_schema")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    let to = plan.get("to_schema").and_then(|v| v.as_str()).unwrap_or("");
    let reversible = plan
        .get("reversible")
        .and_then(|v| v.as_bool())
        .unwrap_or(false);
    if !reversible && req.get("confirm").and_then(|v| v.as_bool()) != Some(true) {
        return Err(CoreError::new("NF-MIG-001")
            .with_message("不可逆迁移需要 confirm=true")
            .with_exit(1));
    }
    let doc = req_value(req, "doc")?;
    let steps = plan
        .get("steps")
        .and_then(|v| v.as_array())
        .ok_or_else(|| usage("迁移计划缺 steps"))?;
    let mut value = doc.clone();
    for step in steps {
        let kind = step.get("kind").and_then(|v| v.as_str()).unwrap_or("");
        match kind {
            "noop" => {}
            "draft-to-doc" => {
                value = draft_to_doc(&value)?;
            }
            "sdir-doc-adapter" => {
                let created_at = opt_str(req, "created_at")?
                    .filter(|s| !s.is_empty())
                    .ok_or_else(|| usage("迁移需要显式 created_at"))?;
                let mut sub = json!({"doc": value, "created_at": created_at, "lang": req.get("lang").cloned().unwrap_or(json!("und"))});
                if let Some(s) = req.get("source") {
                    sub.as_object_mut()
                        .unwrap()
                        .insert("source".into(), s.clone());
                }
                let (code, sdir) = crate::sdir::import_doc(&sub)?;
                if code != 0 {
                    return Ok((code, sdir));
                }
                value = sdir;
            }
            other => {
                return Err(CoreError::new("NF-MIG-001")
                    .with_message(format!("迁移步骤不支持：{other}"))
                    .with_exit(1));
            }
        }
    }
    Ok((
        0,
        json!({
            "schema": "nf-migration-result/1",
            "from_schema": from,
            "to_schema": to,
            "sdir": value,
            "losses": plan.get("losses").cloned().unwrap_or(json!([]))
        }),
    ))
}

pub fn migrate_plan_op(req: &Value) -> OpOutcome {
    migrate_plan(req)
}
pub fn migrate_apply_op(req: &Value) -> OpOutcome {
    migrate_apply(req)
}
