//! Quick 闭环：草稿 → 结构投影 → 生成式图 → plan → assemble。
//! 不新增装配器；只把既有 draft-to-spec / graph-compile / assemble 串起来。

use crate::error::OpOutcome;
use crate::ops::{req_value, usage};
use serde_json::{json, Map, Value};

fn quick_graph() -> Value {
    json!({
        "schema": "nf-pipeline-graph/1",
        "id": "graph-quick",
        "version": "1.0.0",
        "title": "Quick freeform",
        "mode": "simple",
        "nodes": [
            {"id": "N01", "kind": "stage", "title": "生成", "ports": {"in": [], "out": ["o"]}},
            {"id": "N02", "kind": "module", "title": "正文", "module_ref": {"id": "mod-quick"}, "ports": {"in": ["i"], "out": ["o"]}}
        ],
        "edges": [
            {"id": "E01", "from": "N01", "to": "N02", "from_port": "o", "to_port": "i", "type": "control"}
        ],
        "weights": {"N02": 100},
        "params": {},
        "settings": {"required_stages": ["N01"], "seed": 0}
    })
}

pub fn quick_assemble(req: &Value) -> OpOutcome {
    let draft = req_value(req, "draft")?;
    let (_, spec) = crate::ops::draft::draft_to_spec(&json!({"draft": draft}))?;
    let (_, plan) = crate::ops::graph::graph_compile(&json!({"graph": quick_graph(), "spec": spec.clone()}))?;

    let mut inputs = Map::new();
    let slot_ids: Vec<String> = spec
        .get("slots")
        .and_then(|v| v.as_array())
        .map(|a| a.iter().filter_map(|s| s.get("id").and_then(|v| v.as_str()).map(|s| s.to_string())).collect())
        .unwrap_or_default();
    let texts: Vec<String> = draft
        .get("blocks")
        .and_then(|v| v.as_array())
        .map(|a| a.iter().filter_map(|b| {
            let ty = b.get("type").and_then(|v| v.as_str()).unwrap_or("paragraph");
            if ty == "heading" { None } else { b.get("text").and_then(|v| v.as_str()).map(|s| s.to_string()) }
        }).collect())
        .unwrap_or_default();
    for (i, slot) in slot_ids.iter().enumerate() {
        inputs.insert(slot.clone(), json!(texts.get(i).cloned().unwrap_or_default()));
    }
    // B2：显式槽位值优先于「按块顺序直填」；未知槽位直接报错，不静默吞掉。
    if let Some(explicit) = req.get("inputs") {
        let Some(map) = explicit.as_object() else {
            return Err(usage("inputs 必须是 object"));
        };
        for (slot, value) in map {
            if !slot_ids.iter().any(|id| id == slot) {
                return Err(usage(format!("inputs.{slot} 不在投影出的槽位里")));
            }
            let Some(text) = value.as_str() else {
                return Err(usage(format!("inputs.{slot} 必须是 string")));
            };
            inputs.insert(slot.clone(), json!(text));
        }
    }

    let (exit, mut result) = crate::ops::assemble::assemble(&json!({
        "plan": plan.clone(), "spec": spec.clone(), "inputs": inputs
    }))?;
    if exit != 0 {
        return Ok((exit, result));
    }
    if !result.is_object() {
        return Err(usage("assemble 返回值不是对象"));
    }
    result["spec"] = spec;
    result["plan"] = plan;
    Ok((0, result))
}
