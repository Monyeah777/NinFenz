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
    let (_, plan) =
        crate::ops::graph::graph_compile(&json!({"graph": quick_graph(), "spec": spec.clone()}))?;

    let mut inputs = Map::new();
    let slot_ids: Vec<String> = spec
        .get("slots")
        .and_then(|v| v.as_array())
        .map(|a| {
            a.iter()
                .filter_map(|s| s.get("id").and_then(|v| v.as_str()).map(|s| s.to_string()))
                .collect()
        })
        .unwrap_or_default();
    // A11：非 heading 块按类型渲染成 markdown 片段再进槽位。
    // list/code/table/json 仍交原文，由 assemble 的「槽位 kind 渲染」负责（避免二次包裹）；
    // quote/divider/math/diagram/image 的槽位 kind 是 text，必须在这里先渲染，否则会退化成段落。
    let texts: Vec<String> = draft
        .get("blocks")
        .and_then(|v| v.as_array())
        .map(|a| {
            a.iter()
                .filter_map(|b| {
                    let ty = b
                        .get("type")
                        .and_then(|v| v.as_str())
                        .unwrap_or("paragraph");
                    if ty == "heading" {
                        None
                    } else {
                        b.get("text").and_then(|v| v.as_str()).map(|t| {
                            let id = b.get("id").and_then(|v| v.as_str()).unwrap_or("fn");
                            text_slot_markdown(ty, t, id)
                        })
                    }
                })
                .collect()
        })
        .unwrap_or_default();
    for (i, slot) in slot_ids.iter().enumerate() {
        inputs.insert(
            slot.clone(),
            json!(texts.get(i).cloned().unwrap_or_default()),
        );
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
        "plan": plan.clone(), "spec": spec.clone(), "inputs": inputs, "with_spans": true
    }))?;
    if exit != 0 {
        return Ok((exit, result));
    }
    if !result.is_object() {
        return Err(usage("assemble 返回值不是对象"));
    }
    // A6：把「槽位在 markdown 中的位置」以 placements 暴露给 Android（UTF-16 code unit 偏移），
    // 便于把图片精确插到对应块之后，而不是靠文本近似匹配。
    if let Some(spans) = result.get("spans").cloned() {
        result["placements"] = spans;
    }
    result.as_object_mut().map(|m| m.remove("spans"));
    if let Some(claims) = req.get("claims").and_then(|v| v.as_array()) {
        let mut md = result["markdown"].as_str().unwrap_or("").to_string();
        let mut uncited: Vec<Value> = Vec::new();
        for claim in claims {
            let id = claim.get("id").and_then(|v| v.as_str()).unwrap_or("");
            let text = claim.get("sentence").and_then(|v| v.as_str())
                .or_else(|| claim.get("text").and_then(|v| v.as_str()))
                .unwrap_or("");
            let needle = claim.get("text").and_then(|v| v.as_str()).unwrap_or(text);
            if id.is_empty() || needle.trim().is_empty() { continue; }
            let marker = format!("[^{id}]");
            if md.contains(&marker) { continue; }
            if let Some(at) = md.find(needle) {
                let end = at + needle.len();
                md.insert_str(end, &format!(" {marker}"));
                let def = format!("

[^{id}]: {}", text.trim());
                if !md.contains(&format!("[^{id}]: ")) { md.push_str(&def); }
            } else {
                uncited.push(Value::String(id.to_string()));
            }
        }
        result["markdown"] = Value::String(md);
        result["uncited_claims"] = Value::Array(uncited);
    }
    result["spec"] = spec;
    result["plan"] = plan;
    Ok((0, result))
}

/// 槽位 kind 为 text 的块类型：把块渲染成 markdown，而不是把纯文本塞进段落。
/// 无法安全渲染的类型一律保留原 text（不丢内容优先）。
fn text_slot_markdown(ty: &str, text: &str, block_id: &str) -> String {
    match ty {
        "quote" => text
            .split('\n')
            .map(|line| {
                let t = line.trim();
                if t.is_empty() {
                    ">".to_string()
                } else {
                    format!("> {t}")
                }
            })
            .collect::<Vec<_>>()
            .join("\n"),
        "divider" => "---".to_string(),
        "math" => {
            let body = text.trim();
            if body.is_empty() || body.contains("$$") {
                text.to_string()
            } else {
                format!("$$\n{body}\n$$")
            }
        }
        "diagram" => fenced("mermaid", text),
        "footnote" => {
            // A11 脚注：正文作为定义 [^block_id]: body；续行缩进 4 空格（CommonMark）。
            let body = text.trim();
            if body.is_empty() {
                String::new()
            } else {
                let mut lines = body.lines();
                let first = lines.next().unwrap_or("");
                let mut out = format!("[^{block_id}]: {first}");
                for line in lines {
                    out.push_str(
                        "
    ",
                    );
                    out.push_str(line);
                }
                out
            }
        }
        // image 的 text 本身就是 data URI markdown 或 alt；不凭空生成图片。
        _ => text.to_string(),
    }
}

/// 围栏长度至少比正文里最长的反引号串长 1（与 assemble 的 code 槽位同一策略）。
fn fenced(lang: &str, value: &str) -> String {
    let mut max_run = 0usize;
    let mut run = 0usize;
    for ch in value.chars() {
        if ch == '\u{60}' {
            run += 1;
            max_run = max_run.max(run);
        } else {
            run = 0;
        }
    }
    let fence = "\u{60}".repeat((max_run + 1).max(3));
    format!("{fence}{lang}\n{value}\n{fence}")
}

#[cfg(test)]
mod footnote_tests {
    use super::text_slot_markdown;

    #[test]
    fn footnote_renders_definition_with_continuation() {
        assert_eq!(
            text_slot_markdown("footnote", "第一行\n第二行", "b_7"),
            "[^b_7]: 第一行\n    第二行"
        );
    }

    #[test]
    fn empty_footnote_is_empty() {
        assert_eq!(text_slot_markdown("footnote", "  ", "b_7"), "");
    }
}


/// 统一工作台的报告主链：draft → spec → graph/2 → plan/2 → assemble。
/// 与 quick-assemble 的区别：显式产出 plan/2，带 stage/module/gate 执行器；输入映射仍按草稿块顺序。
pub fn workbench_assemble_v2(req: &Value) -> OpOutcome {
    let draft = req_value(req, "draft")?;
    let (_, spec) = crate::ops::draft::draft_to_spec(&json!({"draft": draft.clone()}))?;
    let module_id = req.get("module").and_then(|m| m.get("id")).and_then(|v| v.as_str()).unwrap_or("mod-brief");
    let module_version = req.get("module").and_then(|m| m.get("version")).and_then(|v| v.as_str()).unwrap_or("1.0.0");
    let graph = json!({
        "schema": "nf-pipeline-graph/2",
        "id": "graph-workbench-report",
        "version": "1.0.0",
        "title": "Workbench report",
        "mode": "pro",
        "nodes": [
            {"id": "N01", "kind": "stage", "title": "输入", "ports": {"in": [], "out": ["text"]}},
            {"id": "N02", "kind": "module", "title": "报告正文", "module_ref": {"id": module_id, "version": module_version}, "ports": {"in": ["text"], "out": ["out"]}},
            {"id": "N03", "kind": "gate", "title": "交付确认", "gate": {"prompt": "确认报告可交付？", "block_on": "always"}, "ports": {"in": ["out"], "out": ["out"]}}
        ],
        "edges": [
            {"id": "E01", "from": "N01", "to": "N02", "from_port": "text", "to_port": "text", "type": "data"},
            {"id": "E02", "from": "N02", "to": "N03", "from_port": "out", "to_port": "out", "type": "data"}
        ],
        "weights": {"N01": 30, "N02": 50, "N03": 20},
        "params": {},
        "settings": {"required_stages": ["N01"], "seed": 0}
    });
    let (_, plan) = crate::ops::graph::graph_compile(&json!({"graph": graph, "spec": spec.clone()}))?;

    let slot_ids: Vec<String> = spec
        .get("slots")
        .and_then(|v| v.as_array())
        .map(|a| a.iter().filter_map(|s| s.get("id").and_then(|v| v.as_str()).map(|s| s.to_string())).collect())
        .unwrap_or_default();
    let mut inputs = Map::new();
    let texts: Vec<String> = draft
        .get("blocks")
        .and_then(|v| v.as_array())
        .map(|a| a.iter().filter_map(|b| {
            let ty = b.get("type").and_then(|v| v.as_str()).unwrap_or("paragraph");
            if ty == "heading" { None } else {
                b.get("text").and_then(|v| v.as_str()).map(|t| text_slot_markdown(ty, t, b.get("id").and_then(|v| v.as_str()).unwrap_or("fn")))
            }
        }).collect())
        .unwrap_or_default();
    for (i, slot) in slot_ids.iter().enumerate() {
        inputs.insert(slot.clone(), json!(texts.get(i).cloned().unwrap_or_default()));
    }
    if let Some(explicit) = req.get("inputs") {
        let Some(map) = explicit.as_object() else { return Err(usage("inputs 必须是 object")); };
        for (slot, value) in map {
            if !slot_ids.iter().any(|id| id == slot) {
                return Err(usage(format!("inputs.{slot} 不在投影出的槽位里")));
            }
            let Some(text) = value.as_str() else { return Err(usage(format!("inputs.{slot} 必须是 string"))); };
            inputs.insert(slot.clone(), json!(text));
        }
    }

    let (exit, mut result) = crate::ops::assemble::assemble(&json!({
        "plan": plan.clone(), "spec": spec.clone(), "inputs": inputs, "with_spans": true
    }))?;
    if exit != 0 { return Ok((exit, result)); }
    if let Some(claims) = req.get("claims").and_then(|v| v.as_array()) {
        let mut md = result["markdown"].as_str().unwrap_or("").to_string();
        let mut uncited: Vec<Value> = Vec::new();
        for claim in claims {
            let id = claim.get("id").and_then(|v| v.as_str()).unwrap_or("");
            let text = claim.get("sentence").and_then(|v| v.as_str())
                .or_else(|| claim.get("text").and_then(|v| v.as_str()))
                .unwrap_or("");
            let needle = claim.get("text").and_then(|v| v.as_str()).unwrap_or(text);
            if id.is_empty() || needle.trim().is_empty() { continue; }
            let marker = format!("[^{id}]");
            if md.contains(&marker) { continue; }
            if let Some(at) = md.find(needle) {
                let end = at + needle.len();
                md.insert_str(end, &format!(" {marker}"));
                let def = format!("

[^{id}]: {}", text.trim());
                if !md.contains(&format!("[^{id}]: ")) { md.push_str(&def); }
            } else {
                uncited.push(Value::String(id.to_string()));
            }
        }
        result["markdown"] = Value::String(md);
        result["uncited_claims"] = Value::Array(uncited);
    }
    result["spec"] = spec;
    result["plan"] = plan;
    Ok((0, result))
}


/// Agent/CCOS 报告执行：策略解析 → workbench v2 装配 →（有 out_dir 且非只读）导出。
/// 不是通用 agent 执行器；只做报告这一条可审计的写路径。
pub fn agent_report_v2(req: &Value) -> OpOutcome {
    let draft = req_value(req, "draft")?;
    let policy = req.get("policy").cloned().unwrap_or_else(|| json!({
        "schema": "nf-agent-policy/1",
        "id": "policy-default",
        "default_profile": "safe",
        "os_scope": "workspace",
        "audit": "off",
        "evidence": true,
        "disclaimer": {"accepted": false}
    }));
    let (_, resolved) = crate::capability::agent_policy_resolve(&json!({
        "policy": policy,
        "profile": req.get("profile").cloned().unwrap_or(Value::Null)
    }))?;
    let read_only = resolved["effective_grant"]["read_only"].as_bool().unwrap_or(true);
    let out_dir = req.get("out_dir").and_then(|v| v.as_str());
    if out_dir.is_some() && read_only {
        return Err(usage("只读策略不允许导出/写盘；先解锁 Balanced/Power 并接受免责声明"));
    }
    let title = req.get("title").and_then(|v| v.as_str()).unwrap_or("Agent report");
    let (exit, mut result) = workbench_assemble_v2(&json!({
        "draft": draft,
        "module": req.get("module").cloned().unwrap_or(Value::Null),
        "inputs": req.get("inputs").cloned().unwrap_or(json!({}))
    }))?;
    if exit != 0 { return Ok((exit, result)); }
    if let Some(out) = out_dir {
        let (ee, exported) = crate::ops::export::export(&json!({
            "markdown": result["markdown"].clone(),
            "format": "md",
            "out_dir": out,
            "title": title
        }))?;
        if ee != 0 { return Ok((ee, exported)); }
        result["export"] = exported;
    }
    result["agent_policy"] = resolved;
    Ok((0, result))
}
