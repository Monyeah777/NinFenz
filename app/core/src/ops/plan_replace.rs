//! C3 后端切片：`plan-replace` —— 替换模块后的三方合并（合并旧计划 / 重编译计划 / 人工改动）。
//!
//! 契约（`app/docs/CONTRACT.md` §5.15）：
//! - 输入 `old`（用户手上那份 plan/2）、`new`（替换模块后重新编译的 plan/2）、`edited[]`（人改过的步）、
//!   `decisions{step: bool}`（true=采用重编译结果、false=保留人工改动）；
//! - 三条规则：**下层未改 → 跟随**；**下层改过 → 保留**；**两边都改 → 必须人工裁决**（`NF-ASM-014`）；
//! - 输出合并后的 plan/2（重算 digest、过 schema 自检）与逐项台账（adopted/kept/added/removed）；
//! - 冲突不静默取一边：未裁决就报错，让人看见。
//!
//! 为什么放在核心而不是 UI：这三条规则是「谁的改动优先」的判定，写进 UI 就只能靠人点、
//! 没法复算也没法被契约测试钉住。

use super::*;
use crate::canonical::digest_value;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

const PLAN_SCHEMA: &str = "nf-assembly-plan/2";
const REPLACE_SCHEMA: &str = "nf-plan-replace/1";

fn plan_steps_of(plan: &Value) -> Vec<Value> {
    plan.get("steps")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default()
}

fn step_key(step: &Value) -> String {
    step.get("id")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string()
}

fn check_plan(plan: &Value, what: &str) -> Result<(), CoreError> {
    let kind = plan.get("schema").and_then(|v| v.as_str()).unwrap_or("");
    if kind != PLAN_SCHEMA {
        return Err(CoreError::new("NF-ASM-008")
            .with_message(format!("{what} 必须是 {PLAN_SCHEMA}（收到 {kind}）"))
            .with_exit(1));
    }
    Ok(())
}

fn parse_edited(req: &Value) -> Result<BTreeSet<String>, CoreError> {
    let mut out = BTreeSet::new();
    match req.get("edited") {
        None | Some(Value::Null) => {}
        Some(Value::Array(a)) => {
            for v in a {
                let s = v
                    .as_str()
                    .ok_or_else(|| usage("edited 必须是步骤 id 字符串数组"))?;
                out.insert(s.to_string());
            }
        }
        Some(_) => return Err(usage("edited 必须是步骤 id 字符串数组")),
    }
    Ok(out)
}

fn parse_decisions(req: &Value) -> Result<BTreeMap<String, bool>, CoreError> {
    let mut out = BTreeMap::new();
    match req.get("decisions") {
        None | Some(Value::Null) => {}
        Some(Value::Object(m)) => {
            for (k, v) in m {
                let b = v
                    .as_bool()
                    .ok_or_else(|| usage(format!("decisions[{k}] 必须是 bool")))?;
                out.insert(k.clone(), b);
            }
        }
        Some(_) => return Err(usage("decisions 必须是 {step: bool} 对象")),
    }
    Ok(out)
}

/// 冲突时的预览：骨架用重编译结果，被保留的人工步替换回去。只用于展示，不作为正式产物。
fn merged_plan_preview(new: &Value, steps: Vec<Value>) -> Value {
    let mut p = new.clone();
    p["steps"] = Value::Array(steps);
    p
}

pub fn plan_replace(req: &Value) -> OpOutcome {
    let old = req_value(req, "old")?;
    let new = req_value(req, "new")?;
    check_plan(old, "old")?;
    check_plan(new, "new")?;

    let edited = parse_edited(req)?;
    let decisions = parse_decisions(req)?;

    let old_steps = plan_steps_of(old);
    let new_steps = plan_steps_of(new);
    let old_by_id: BTreeMap<String, Value> =
        old_steps.iter().map(|s| (step_key(s), s.clone())).collect();
    let new_ids: BTreeSet<String> = new_steps.iter().map(step_key).collect();

    let mut merged_steps: Vec<Value> = Vec::new();
    let mut adopted: Vec<String> = Vec::new();
    let mut kept: Vec<String> = Vec::new();
    let mut added: Vec<String> = Vec::new();
    let mut conflicts: Vec<String> = Vec::new();
    let mut resolved: Vec<Value> = Vec::new();

    for step in &new_steps {
        let id = step_key(step);
        let Some(old_step) = old_by_id.get(&id) else {
            added.push(id);
            merged_steps.push(step.clone());
            continue;
        };
        let same = old_step == step;
        if !edited.contains(&id) {
            // 下层未改 → 跟随重编译结果
            if !same {
                adopted.push(id);
            }
            merged_steps.push(step.clone());
            continue;
        }
        if same {
            // 人改过，但重编译没动它 → 原样保留
            kept.push(id);
            merged_steps.push(old_step.clone());
            continue;
        }
        match decisions.get(&id) {
            Some(true) => {
                adopted.push(id.clone());
                merged_steps.push(step.clone());
                resolved.push(json!({"step": id, "decision": "new"}));
            }
            Some(false) => {
                kept.push(id.clone());
                merged_steps.push(old_step.clone());
                resolved.push(json!({"step": id, "decision": "old"}));
            }
            None => {
                // 两边都改 → 必须人工裁决；先把人工那份放进去，报错让人决定
                conflicts.push(id);
                merged_steps.push(old_step.clone());
            }
        }
    }

    if !conflicts.is_empty() {
        // 冲突不放 error 里、放进 result：调用方要能**结构化**拿到是哪几步，
        // 从错误消息里抠 step id 是脆的（消息一改就崩）。
        return Ok((
            1,
            json!({
                "schema": "nf-plan-replace-conflict/1",
                "conflicts": conflicts,
                "message": format!(
                    "{} 步两边都改过，需人工裁决（decisions 里 true=采用重编译结果，false=保留人工改动）",
                    conflicts.len()
                ),
                "plan": merged_plan_preview(new, merged_steps),
            }),
        ));
    }

    let removed: Vec<String> = old_steps
        .iter()
        .map(step_key)
        .filter(|id| !new_ids.contains(id))
        .collect();

    let mut merged = new.clone();
    merged["steps"] = Value::Array(merged_steps);
    // 摘要口径与 graph-compile 一致：整份计划去掉 digest 字段后取 canonical 摘要。
    let mut body = merged.clone();
    if let Some(obj) = body.as_object_mut() {
        obj.remove("digest");
    }
    let new_digest = digest_value(&body)?;
    merged["digest"] = Value::String(new_digest.clone());

    let issues = crate::schema::validate("nf-assembly-plan-v2", &merged);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!(
                "合并后的计划未通过 plan/2 自检: {}",
                crate::schema::first_issue_text(&issues)
            ))
            .with_exit(3));
    }

    Ok((
        0,
        json!({
            "schema": REPLACE_SCHEMA,
            "digest_before": old.get("digest").cloned().unwrap_or(Value::Null),
            "digest_new": new.get("digest").cloned().unwrap_or(Value::Null),
            "digest_merged": new_digest,
            "edited": edited.into_iter().collect::<Vec<String>>(),
            "adopted": adopted,
            "kept": kept,
            "added": added,
            "removed": removed,
            "resolved": resolved,
            "plan": merged,
        }),
    ))
}
