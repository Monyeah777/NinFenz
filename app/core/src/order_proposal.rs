//! V6-06：从目标倒推生产单（nf-order-proposal/1）。
//!
//! 输入：目标样张（markdown 文本）+ / 或 nf-md-spec/1 交付规格 + 可选候选路径。
//! 输出：可改、可溯源的提案（requirements/slots/inputs_needed/candidate_paths/gaps）。
//! 用户确认后 order-from-proposal 才把提案变成 nf-production-order/1 的 draft。
//!
//! 纪律：确定性（同输入同 digest）、无随机/时间/locale/绝对路径；缺失的输入 digest 保持 null；
//! 无证据不声称；不自动 release / run；proposal 不是 order 的第二真相。

use crate::canonical::digest_value;
use crate::error::{CoreError, OpOutcome};
use crate::ops::{opt_str, req_value, usage};
use crate::production_order as po;
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::BTreeSet;

pub const SCHEMA_NAME: &str = "nf-order-proposal";
pub const POLICY: &str = "goal-infer-v1";
pub const CHECK_SCHEMA: &str = "nf-order-proposal-check/1";

const FORMS: [&str; 4] = ["longform", "cards", "qa", "custom"];
const BUILD_BLOCKING_GAPS: [&str; 4] = ["conflict", "ambiguous", "malformed", "unknown"];

fn err(code: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg)
}

fn recompute_digest(proposal: &mut Value) -> Result<String, CoreError> {
    let mut body = proposal.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("proposal_digest");
    }
    let d = digest_value(&body)?;
    proposal["proposal_digest"] = json!(d.clone());
    Ok(d)
}

fn proposal_body_digest(proposal: &Value) -> Result<String, CoreError> {
    let mut body = proposal.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("proposal_digest");
    }
    digest_value(&body)
}

fn ensure_proposal_schema(proposal: &Value) -> Result<(), CoreError> {
    let issues = validate(SCHEMA_NAME, proposal);
    if let Some(first) = issues.first() {
        return Err(err(
            "NF-GOAL-003",
            format!(
                "提案不是合法 nf-order-proposal/1：{}（path={}）",
                first.message, first.path
            ),
        )
        .at(first.path.clone()));
    }
    Ok(())
}

fn ensure_proposal_digest(proposal: &Value) -> Result<(), CoreError> {
    ensure_proposal_schema(proposal)?;
    let got = proposal
        .get("proposal_digest")
        .and_then(Value::as_str)
        .unwrap_or("");
    let want = proposal_body_digest(proposal)?;
    if got != want {
        return Err(err(
            "NF-GOAL-004",
            format!("proposal_digest 不符（被手改或损坏）：got={got}，重算={want}"),
        )
        .at("$.proposal_digest"));
    }
    Ok(())
}

// ============================================================ markdown 样张观测

#[derive(Clone, Debug)]
struct Heading {
    level: usize,
    text: String,
    line: usize,
}

/// 解析 markdown 标题（跳过 code fence 内的行）；只做可观察的结构测量，不推断内容。
fn parse_headings(text: &str) -> Vec<Heading> {
    let mut out: Vec<Heading> = Vec::new();
    let mut in_fence = false;
    for (i, raw) in text.lines().enumerate() {
        let line = raw.trim_end();
        let trimmed = line.trim_start();
        if trimmed.starts_with("~~~") || trimmed.starts_with("```") {
            in_fence = !in_fence;
            continue;
        }
        if in_fence {
            continue;
        }
        let hashes = line.bytes().take_while(|b| *b == b'#').count();
        if hashes == 0 || hashes > 6 {
            continue;
        }
        let rest = &line[hashes..];
        if !rest.starts_with(' ') && !rest.starts_with('\t') {
            continue;
        }
        let t = rest.trim().trim_end_matches('#').trim();
        if t.is_empty() {
            continue;
        }
        out.push(Heading {
            level: hashes,
            text: t.to_string(),
            line: i + 1,
        });
    }
    out
}

fn push_req(
    reqs: &mut Vec<Value>,
    next: &mut u64,
    statement: String,
    kind: &str,
    origin: &str,
    path: String,
    evidence: Vec<Value>,
    status: &str,
    verification: String,
) -> String {
    let id = format!("req:{}", *next);
    *next += 1;
    reqs.push(json!({
        "id": id,
        "statement": statement,
        "kind": kind,
        "origin": origin,
        "path": path,
        "evidence": evidence,
        "status": status,
        "verification": verification,
    }));
    id
}

fn push_gap(
    gaps: &mut Vec<Value>,
    next: &mut u64,
    kind: &str,
    path: &str,
    message: String,
    fix: &str,
) -> String {
    let id = format!("gap:{}", *next);
    *next += 1;
    gaps.push(json!({
        "id": id,
        "kind": kind,
        "path": path,
        "message": message,
        "fix": fix,
    }));
    id
}

fn constraint_text(c: &Value) -> String {
    let op = c.get("op").and_then(Value::as_str).unwrap_or("");
    let val = match c.get("value") {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Number(n)) => n.to_string(),
        Some(Value::Null) | None => String::new(),
        Some(other) => other.to_string(),
    };
    if val.is_empty() {
        op.to_string()
    } else {
        format!("{op}={val}")
    }
}

fn slot_hint(slot: &Value) -> String {
    let name = slot.get("name").and_then(Value::as_str).unwrap_or("");
    let kind = slot.get("kind").and_then(Value::as_str).unwrap_or("text");
    let mut out = format!("{name}（{kind}）");
    let cons: Vec<String> = slot
        .get("constraints")
        .and_then(Value::as_array)
        .map(|a| a.iter().map(constraint_text).collect())
        .unwrap_or_default();
    if !cons.is_empty() {
        out.push_str("；约束：");
        out.push_str(&cons.join(", "));
    }
    if let Some(b) = slot.get("budget").and_then(Value::as_object) {
        if let Some(v) = b.get("max_chars").and_then(Value::as_u64) {
            out.push_str(&format!("；最多 {v} 字"));
        }
    }
    if let Some(ex) = slot
        .get("examples")
        .and_then(Value::as_array)
        .and_then(|a| a.first())
        .and_then(Value::as_str)
    {
        let short: String = ex.chars().take(40).collect();
        out.push_str(&format!("；示例：{short}"));
    }
    out
}

// ============================================================ order-from-goal

fn build_proposal(req: &Value) -> Result<Value, CoreError> {
    let sample_raw: Option<String> = match req.get("sample") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) => Some(s.clone()),
        Some(_) => return Err(err("NF-GOAL-001", "sample 必须是 markdown 文本字符串")),
    };
    let spec_opt: Option<Value> = match req.get("spec") {
        None | Some(Value::Null) => None,
        Some(v @ Value::Object(_)) => Some(v.clone()),
        Some(_) => return Err(err("NF-GOAL-001", "spec 必须是 nf-md-spec/1 JSON 对象")),
    };
    if sample_raw.is_none() && spec_opt.is_none() {
        return Err(err(
            "NF-GOAL-002",
            "没有目标证据：至少给 sample（markdown 文本）或 spec（nf-md-spec/1）之一",
        ));
    }
    if let Some(sp) = &spec_opt {
        let issues = validate("nf-md-spec", sp);
        if let Some(first) = issues.first() {
            return Err(err(
                "NF-GOAL-001",
                format!(
                    "交付规格 spec 不合法（nf-md-spec/1）：{}（path={}）",
                    first.message, first.path
                ),
            )
            .at(first.path.clone()));
        }
    }
    let form = req
        .get("form")
        .and_then(Value::as_str)
        .unwrap_or("longform")
        .to_string();
    if !FORMS.contains(&form.as_str()) {
        return Err(usage("form 必须是 longform/cards/qa/custom"));
    }
    let format = req
        .get("format")
        .and_then(Value::as_str)
        .unwrap_or("md")
        .to_string();
    let profile = req
        .get("profile")
        .and_then(Value::as_str)
        .unwrap_or("standard")
        .to_string();
    let raw_name = req
        .get("sample_name")
        .and_then(Value::as_str)
        .unwrap_or("sample.md")
        .trim()
        .to_string();
    let sample_name = raw_name
        .rsplit(|c| c == '/' || c == '\\')
        .next()
        .unwrap_or("sample.md")
        .to_string();
    let sample_name = if sample_name.is_empty() {
        "sample.md".to_string()
    } else {
        sample_name
    };

    let sample_norm: Option<String> = sample_raw
        .as_ref()
        .map(|s| s.replace("\r\n", "\n").replace('\r', "\n"));
    let sample_digest: Option<String> = match &sample_norm {
        Some(s) => Some(digest_value(&Value::String(s.clone()))?),
        None => None,
    };
    let spec_digest: Option<String> = match &spec_opt {
        Some(sp) => Some(digest_value(sp)?),
        None => None,
    };

    let mut requirements: Vec<Value> = Vec::new();
    let mut gaps: Vec<Value> = Vec::new();
    let mut slots: Vec<Value> = Vec::new();
    let mut inputs_needed: Vec<Value> = Vec::new();
    let mut candidate_paths: Vec<Value> = Vec::new();
    let mut next_req = 1u64;
    let mut next_gap = 1u64;

    // --- 样张观测
    let mut headings: Vec<Heading> = Vec::new();
    if let Some(s) = &sample_norm {
        headings = parse_headings(s);
        let top_level = headings.iter().map(|h| h.level).min().unwrap_or(0);
        let top: Vec<&Heading> = headings.iter().filter(|h| h.level == top_level).collect();
        if top.is_empty() {
            push_gap(
                &mut gaps,
                &mut next_gap,
                "malformed",
                "$sample.headings",
                "样张没有可识别的 Markdown 标题（# / ## 等）；无法推断章节结构".to_string(),
                "给带 Markdown 标题的样张，或改用 --spec nf-md-spec/1",
            );
        } else {
            let quote = format!("{} {}", "#".repeat(top_level), top[0].text);
            push_req(
                &mut requirements,
                &mut next_req,
                format!("目标样张包含 {} 个 H{} 标题", top.len(), top_level),
                "structure",
                "observed",
                "$sample.headings".to_string(),
                vec![json!({
                    "kind": "quote",
                    "ref": format!("sample:{sample_name}:headings"),
                    "quote": quote,
                    "count": top.len(),
                })],
                "proposed",
                format!(
                    "重新解析样张 Markdown 的 H{top_level} 标题，数量应等于 {}",
                    top.len()
                ),
            );
            for (i, h) in top.iter().enumerate() {
                push_req(
                    &mut requirements,
                    &mut next_req,
                    format!("样张第 {} 个 H{} 标题是「{}」", i + 1, top_level, h.text),
                    "structure",
                    "observed",
                    format!("$sample.headings[{i}]"),
                    vec![json!({
                        "kind": "quote",
                        "ref": format!("sample:{sample_name}:headings[{i}]"),
                        "quote": h.text,
                        "count": 1,
                    })],
                    "proposed",
                    "重读样张该位置的标题，文本应一致".to_string(),
                );
            }
            let chars = s.chars().count();
            let lines = s.lines().count();
            push_req(
                &mut requirements,
                &mut next_req,
                format!("目标样张正文共 {chars} 字符 / {lines} 行"),
                "structure",
                "observed",
                "$sample".to_string(),
                vec![json!({
                    "kind": "measure",
                    "ref": format!("sample:{sample_name}:chars"),
                    "count": chars,
                })],
                "proposed",
                format!("统计样张字符数应等于 {chars}（用于量级对照，不是硬性字数目标）"),
            );
            let mut seen: BTreeSet<&str> = BTreeSet::new();
            for h in &top {
                if !seen.insert(h.text.as_str()) {
                    push_gap(
                        &mut gaps,
                        &mut next_gap,
                        "ambiguous",
                        "$sample.headings",
                        format!("样张一级标题「{}」重复出现；章节对应关系有歧义", h.text),
                        "改成不同标题，或改名后用 --spec 明确章节",
                    );
                }
            }
        }
    }

    // --- 规格声明（declared）
    if let Some(sp) = &spec_opt {
        let sections = sp.get("sections").and_then(Value::as_array).cloned().unwrap_or_default();
        let spec_slots = sp.get("slots").and_then(Value::as_array).cloned().unwrap_or_default();
        let acceptance = sp.get("acceptance").and_then(Value::as_array).cloned().unwrap_or_default();
        let constraints = sp.get("constraints").and_then(Value::as_array).cloned().unwrap_or_default();

        for (i, sec) in sections.iter().enumerate() {
            let sid = sec.get("id").and_then(Value::as_str).unwrap_or("");
            let title = sec.get("title").and_then(Value::as_str).unwrap_or("");
            let order = sec.get("order").and_then(Value::as_u64).unwrap_or(0);
            let required = sec.get("required").and_then(Value::as_bool).unwrap_or(false);
            push_req(
                &mut requirements,
                &mut next_req,
                format!(
                    "交付规格章节 {sid}「{title}」存在（order={order}，{}）",
                    if required { "必填" } else { "可选" }
                ),
                "structure",
                "declared",
                format!("$spec.sections[{i}]"),
                vec![json!({
                    "kind": "spec_pointer",
                    "ref": format!("$spec.sections[{i}]"),
                    "quote": title,
                })],
                "proposed",
                format!("产出应包含章节 {sid} 且标题「{title}」一致"),
            );
        }

        for (i, slot) in spec_slots.iter().enumerate() {
            let sid = slot.get("id").and_then(Value::as_str).unwrap_or("");
            let name = slot.get("name").and_then(Value::as_str).unwrap_or("");
            let kind = slot.get("kind").and_then(Value::as_str).unwrap_or("text");
            let required = slot.get("required").and_then(Value::as_bool).unwrap_or(true);
            let rid = push_req(
                &mut requirements,
                &mut next_req,
                format!(
                    "槽位 {sid}「{name}」需要{}内容（{kind}）",
                    if required { "必填" } else { "可选" }
                ),
                "slot",
                "declared",
                format!("$spec.slots[{i}]"),
                vec![json!({
                    "kind": "spec_pointer",
                    "ref": format!("$spec.slots[{i}]"),
                    "quote": name,
                })],
                "proposed",
                format!("槽位 {sid} 需要填值并通过约束与验收检查"),
            );

            let sec_id = slot.get("section").and_then(Value::as_str).unwrap_or("");
            let sec_title = sections
                .iter()
                .find(|s| s.get("id").and_then(Value::as_str) == Some(sec_id))
                .and_then(|s| s.get("title"))
                .and_then(Value::as_str)
                .unwrap_or("");
            slots.push(json!({
                "slot": sid,
                "need": if required { "required" } else { "optional" },
                "why": format!("章节 {sec_id}「{sec_title}」的槽位 {sid}（{name}）"),
                "origin": "declared",
            }));
            inputs_needed.push(json!({
                "slot": sid,
                "kind": "text",
                "hint": slot_hint(slot),
                "source": "declared",
                "digest": null,
                "why": format!("对应需求 {rid}：章节 {sec_id}「{sec_title}」的槽位 {sid}（{name}）"),
                "required": required,
            }));
        }

        for (i, a) in acceptance.iter().enumerate() {
            let aid = a.get("id").and_then(Value::as_str).unwrap_or("");
            let desc = a.get("description").and_then(Value::as_str).unwrap_or("");
            let sev = a.get("severity").and_then(Value::as_str).unwrap_or("error");
            push_req(
                &mut requirements,
                &mut next_req,
                format!("验收 {aid}（{sev}）：{desc}"),
                "acceptance",
                "declared",
                format!("$spec.acceptance[{i}]"),
                vec![json!({
                    "kind": "spec_pointer",
                    "ref": format!("$spec.acceptance[{i}]"),
                    "quote": desc,
                })],
                "proposed",
                format!("按验收 {aid}（{sev}）核对产出"),
            );
        }

        for (i, c) in constraints.iter().enumerate() {
            let txt = constraint_text(c);
            push_req(
                &mut requirements,
                &mut next_req,
                format!("全局约束：{txt}"),
                "constraint",
                "declared",
                format!("$spec.constraints[{i}]"),
                vec![json!({
                    "kind": "spec_pointer",
                    "ref": format!("$spec.constraints[{i}]"),
                })],
                "proposed",
                format!("产出满足约束 {txt}"),
            );
        }

        if let Some(budget) = sp.get("budget").filter(|b| b.is_object()) {
            let mut parts: Vec<String> = Vec::new();
            if let Some(v) = budget.get("max_total_chars").and_then(Value::as_u64) {
                parts.push(format!("max_total_chars<={v}"));
            }
            if let Some(v) = budget.get("max_total_tokens").and_then(Value::as_u64) {
                parts.push(format!("max_total_tokens<={v}"));
            }
            let stmt = format!("总预算：{}", parts.join("，"));
            push_req(
                &mut requirements,
                &mut next_req,
                stmt,
                "budget",
                "declared",
                "$spec.budget".to_string(),
                vec![json!({"kind": "spec_pointer", "ref": "$spec.budget"})],
                "proposed",
                "产出总长度不超过 spec.budget".to_string(),
            );
        }

        if let Some(refs) = sp.get("references").and_then(Value::as_array) {
            for r in refs {
                if r.get("kind").and_then(Value::as_str) == Some("pipeline") {
                    let id = r.get("ref").and_then(Value::as_str).unwrap_or("").to_string();
                    if id.is_empty() {
                        continue;
                    }
                    candidate_paths.push(json!({
                        "kind": "pipeline",
                        "id": id,
                        "digest": r.get("digest").cloned().unwrap_or(Value::Null),
                        "fit": "medium",
                        "why": "spec.references 声明的 pipeline 引用（未声明适用形态，需人工确认）",
                        "missing": [],
                        "selected": false,
                    }));
                }
            }
        }

        if let Some(_s) = &sample_norm {
            let top_level = headings.iter().map(|h| h.level).min().unwrap_or(0);
            let top: Vec<&Heading> = headings.iter().filter(|h| h.level == top_level).collect();
            if !top.is_empty() {
                if top.len() != sections.len() {
                    push_gap(
                        &mut gaps,
                        &mut next_gap,
                        "conflict",
                        "$spec.sections",
                        format!(
                            "样张有 {} 个 H{} 标题，spec 声明 {} 个 sections；两边不一致",
                            top.len(),
                            top_level,
                            sections.len()
                        ),
                        "对齐样张与 spec（改 spec 或换样张），确认哪边为准后重新分析",
                    );
                } else {
                    for (i, (h, sec)) in top.iter().zip(sections.iter()).enumerate() {
                        let title = sec.get("title").and_then(Value::as_str).unwrap_or("");
                        if h.text.trim() != title.trim() {
                            push_gap(
                                &mut gaps,
                                &mut next_gap,
                                "conflict",
                                &format!("$spec.sections[{i}]"),
                                format!(
                                    "样张第 {} 个标题「{}」与 spec 章节 {}「{}」不一致",
                                    i + 1,
                                    h.text,
                                    sec.get("id").and_then(Value::as_str).unwrap_or(""),
                                    title
                                ),
                                "对齐标题文本，或在 --spec 里改正后重新分析",
                            );
                        }
                    }
                }
            }
        }
    } else {
        push_gap(
            &mut gaps,
            &mut next_gap,
            "missing_input",
            "$spec",
            "没有交付规格 spec（nf-md-spec/1）：只能观测样张结构，无法推出槽位与输入清单".to_string(),
            "提供 --spec nf-md-spec/1 后重新分析（v1 支持 longform + md-spec）",
        );
    }

    if form != "longform" {
        push_gap(
            &mut gaps,
            &mut next_gap,
            "unknown",
            "$.target.form",
            format!("v1 只支持 longform 形态的规格倒推；form={form} 尚未支持（fail-closed）"),
            "把目标形态设为 longform（或在后续版本支持 cards/qa/custom）",
        );
    }

    // --- 调用方提供的候选路径
    if let Some(arr) = req.get("candidates").and_then(Value::as_array) {
        for (i, c) in arr.iter().enumerate() {
            if !c.is_object() {
                return Err(err("NF-GOAL-001", format!("candidates[{i}] 必须是对象")));
            }
            let kind = c.get("kind").and_then(Value::as_str).unwrap_or("recipe");
            if !["recipe", "pipeline", "template"].contains(&kind) {
                return Err(err(
                    "NF-GOAL-001",
                    format!("candidates[{i}].kind 必须是 recipe/pipeline/template"),
                ));
            }
            let id = c.get("id").and_then(Value::as_str).unwrap_or("").to_string();
            if id.is_empty() {
                return Err(err("NF-GOAL-001", format!("candidates[{i}].id 缺失")));
            }
            let mut fit = "medium";
            let mut why = c
                .get("why")
                .and_then(Value::as_str)
                .map(String::from)
                .unwrap_or_default();
            if let Some(f) = c.get("form").and_then(Value::as_str) {
                if f == form {
                    fit = "high";
                    if why.is_empty() {
                        why = format!("form 匹配（{form}）");
                    }
                } else {
                    fit = "low";
                    if why.is_empty() {
                        why = format!("form={f} 不匹配目标 {form}");
                    }
                }
            }
            if let Some(fmt) = c.get("format").and_then(Value::as_str) {
                if fmt != format {
                    fit = "low";
                    if why.is_empty() {
                        why = format!("format={fmt} 不匹配目标 {format}");
                    }
                }
            }
            if why.is_empty() {
                why = "候选未声明适用形态：能否适用需人工确认".to_string();
            }
            let missing: Vec<String> = c
                .get("missing")
                .and_then(Value::as_array)
                .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                .unwrap_or_default();
            let mut row = json!({
                "kind": kind,
                "id": id,
                "fit": fit,
                "why": why,
                "missing": missing,
                "selected": false,
            });
            if let Some(v) = c.get("version").and_then(Value::as_str) {
                row["version"] = json!(v);
            }
            if let Some(d) = c.get("digest").and_then(Value::as_str) {
                if d.len() == 64 {
                    row["digest"] = json!(d);
                }
            }
            candidate_paths.push(row);
        }
    }

    let mut seen_paths: BTreeSet<String> = BTreeSet::new();
    candidate_paths.retain(|p| {
        let key = format!(
            "{}|{}|{}",
            p.get("kind").and_then(Value::as_str).unwrap_or(""),
            p.get("id").and_then(Value::as_str).unwrap_or(""),
            p.get("version").and_then(Value::as_str).unwrap_or("")
        );
        seen_paths.insert(key)
    });

    if candidate_paths.is_empty() {
        push_gap(
            &mut gaps,
            &mut next_gap,
            "missing_recipe",
            "$.candidate_paths",
            "没有候选 recipe/pipeline：未提供 candidates，且 spec.references 里没有 pipeline".to_string(),
            "提供候选 recipe/pipeline（--candidates）后重新分析；建单时 recipe 保持 null（不假装已锁做法）",
        );
    }

    for (i, inp) in inputs_needed.iter().enumerate() {
        let required = inp.get("required").and_then(Value::as_bool).unwrap_or(true);
        if required && inp.get("digest").map(Value::is_null).unwrap_or(true) {
            let slot = inp.get("slot").and_then(Value::as_str).unwrap_or("");
            push_gap(
                &mut gaps,
                &mut next_gap,
                "missing_input",
                &format!("$.inputs_needed[{i}]"),
                format!("槽位 {slot} 尚未绑定输入（uri/digest=null）：这是「要准备什么」的一项，不是已就绪"),
                &format!("准备好 {slot} 的内容后用 order edit 绑定 inputs[].uri/digest（本提案不编造）"),
            );
        }
    }

    let title_arg = req
        .get("title")
        .or_else(|| req.get("goal"))
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(String::from);

    let (goal_statement, goal_origin) = if let Some(t) = &title_arg {
        (t.clone(), "declared")
    } else if let Some(sp) = &spec_opt {
        (
            sp.get("title")
                .and_then(Value::as_str)
                .unwrap_or("未命名目标")
                .to_string(),
            "declared",
        )
    } else if let Some(h) = headings.first() {
        (h.text.clone(), "observed")
    } else {
        ("未命名目标".to_string(), "inferred")
    };

    let source_kind = if sample_norm.is_some() {
        "target_sample"
    } else {
        "delivery_spec"
    };
    let source_digest = sample_digest
        .clone()
        .or_else(|| spec_digest.clone())
        .unwrap_or_else(|| "0".repeat(64));

    let mut assumptions: Vec<String> = vec![
        "结构规则只来自样张的 Markdown 标题观测与 nf-md-spec/1 的声明；未推断隐藏章节".to_string(),
        "缺失输入的 uri/digest 保持 null（不编造文件、digest 或内容）".to_string(),
        "v1 只做确定性规则（无 LLM）；不确定一律标 unknown / gap".to_string(),
    ];
    if spec_opt.is_none() {
        assumptions.push("没有 spec 时只给样张观测，不生成槽位清单".to_string());
    }

    let mut proposal = json!({
        "schema": "nf-order-proposal/1",
        "source": {
            "kind": source_kind,
            "uri": if sample_norm.is_some() { json!(sample_name) } else { Value::Null },
            "digest": source_digest,
            "form": form,
            "spec_digest": spec_digest,
        },
        "goal": { "statement": goal_statement, "origin": goal_origin },
        "target": {
            "form": form,
            "format": format,
            "profile": profile,
            "required": true,
        },
        "requirements": requirements,
        "slots": slots,
        "inputs_needed": inputs_needed,
        "candidate_paths": candidate_paths,
        "gaps": gaps,
        "assumptions": assumptions,
        "proposal_digest_meta": { "engine": crate::ABI_VERSION, "policy": POLICY },
    });
    recompute_digest(&mut proposal)?;
    ensure_proposal_schema(&proposal)?;
    Ok(proposal)
}

pub fn order_from_goal(req: &Value) -> OpOutcome {
    Ok((0, build_proposal(req)?))
}

// ============================================================ order-proposal-check

fn req_status_counts(p: &Value) -> (usize, usize, usize, usize) {
    let mut proposed = 0;
    let mut confirmed = 0;
    let mut rejected = 0;
    let mut unknown = 0;
    if let Some(a) = p.get("requirements").and_then(Value::as_array) {
        for r in a {
            match r.get("status").and_then(Value::as_str).unwrap_or("") {
                "proposed" => proposed += 1,
                "confirmed" => confirmed += 1,
                "rejected" => rejected += 1,
                "unknown" => unknown += 1,
                _ => {}
            }
        }
    }
    (proposed, confirmed, rejected, unknown)
}

fn build_blockers(p: &Value) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    if let Some(a) = p.get("requirements").and_then(Value::as_array) {
        for r in a {
            let st = r.get("status").and_then(Value::as_str).unwrap_or("");
            if st != "confirmed" && st != "rejected" {
                out.push(format!(
                    "requirement {} 还是 {}（需 accept 或 reject）",
                    r.get("id").and_then(Value::as_str).unwrap_or("?"),
                    st
                ));
            }
        }
    }
    let (_, confirmed, _, _) = req_status_counts(p);
    if confirmed == 0 {
        out.push("没有 confirmed 的 requirement".to_string());
    }
    if let Some(a) = p.get("gaps").and_then(Value::as_array) {
        for g in a {
            let k = g.get("kind").and_then(Value::as_str).unwrap_or("");
            if BUILD_BLOCKING_GAPS.contains(&k) {
                out.push(format!(
                    "{} {}：{}",
                    g.get("id").and_then(Value::as_str).unwrap_or("?"),
                    k,
                    g.get("message").and_then(Value::as_str).unwrap_or("")
                ));
            }
        }
    }
    out
}

pub fn order_proposal_check(req: &Value) -> OpOutcome {
    let p = req_value(req, "proposal")?;
    let mut issues: Vec<Value> = Vec::new();
    let schema_issues = validate(SCHEMA_NAME, p);
    for i in &schema_issues {
        issues.push(json!({"code": "schema_invalid", "path": i.path, "message": i.message}));
    }
    let mut digest_ok = false;
    if schema_issues.is_empty() {
        digest_ok = proposal_body_digest(p)
            .map(|d| Some(d.as_str()) == p.get("proposal_digest").and_then(Value::as_str))
            .unwrap_or(false);
        if !digest_ok {
            issues.push(json!({
                "code": "digest_mismatch", "path": "$.proposal_digest",
                "message": "proposal_digest 与内容不符（被手改或损坏）"
            }));
        }
        let mut ids: BTreeSet<String> = BTreeSet::new();
        for (i, r) in p["requirements"].as_array().unwrap().iter().enumerate() {
            let id = r["id"].as_str().unwrap_or("").to_string();
            if !ids.insert(id.clone()) {
                issues.push(json!({"code": "duplicate_id", "path": format!("$.requirements[{i}].id"), "message": format!("重复的 requirement id: {id}")}));
            }
            let ev_empty = r["evidence"].as_array().map(|a| a.is_empty()).unwrap_or(true);
            let st = r["status"].as_str().unwrap_or("");
            if ev_empty && st != "unknown" {
                issues.push(json!({"code": "evidence_missing", "path": format!("$.requirements[{i}].evidence"), "message": format!("requirement {id} 没有 evidence，只能是 unknown（当前 {st}）")}));
            }
        }
        let selected = p["candidate_paths"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|x| x["selected"].as_bool() == Some(true))
            .count();
        if selected > 1 {
            issues.push(json!({"code": "multiple_selected_paths", "path": "$.candidate_paths", "message": "selected=true 的候选路径多于 1 条"}));
        }
        let slot_names: BTreeSet<&str> = p["slots"].as_array().unwrap().iter().filter_map(|x| x["slot"].as_str()).collect();
        for (i, inp) in p["inputs_needed"].as_array().unwrap().iter().enumerate() {
            if let Some(s) = inp["slot"].as_str() {
                if !slot_names.contains(s) {
                    issues.push(json!({"code": "input_slot_unknown", "path": format!("$.inputs_needed[{i}].slot"), "message": format!("inputs_needed 的 slot {s} 不在 slots[] 里")}));
                }
            }
        }
    }
    let (proposed, confirmed, rejected, unknown) = req_status_counts(p);
    let blockers = build_blockers(p);
    Ok((
        0,
        json!({
            "schema": CHECK_SCHEMA,
            "ok": issues.is_empty(),
            "issues": issues,
            "digest_ok": digest_ok,
            "status": {"proposed": proposed, "confirmed": confirmed, "rejected": rejected, "unknown": unknown},
            "buildable": issues.is_empty() && blockers.is_empty(),
            "build_blockers": blockers,
        }),
    ))
}

// ============================================================ order-proposal-edit

fn bad_edit(msg: impl Into<String>) -> CoreError {
    CoreError::new("NF-GOAL-006").with_message(msg.into())
}

fn req_array_mut(p: &mut Value) -> &mut Vec<Value> {
    p["requirements"].as_array_mut().unwrap()
}

fn apply_edit(p: &mut Value, e: &Value) -> Result<(), CoreError> {
    let op = e.get("op").and_then(Value::as_str).unwrap_or("");
    match op {
        "accept" | "reject" | "reopen" => {
            let id = e.get("id").and_then(Value::as_str).unwrap_or("");
            let arr = req_array_mut(p);
            let i = arr
                .iter()
                .position(|r| r.get("id").and_then(Value::as_str) == Some(id))
                .ok_or_else(|| bad_edit(format!("未知 requirement id: {id}")))?;
            let status = match op {
                "accept" => "confirmed",
                "reject" => "rejected",
                _ => "proposed",
            };
            if status == "confirmed"
                && arr[i]
                    .get("evidence")
                    .and_then(Value::as_array)
                    .map(|a| a.is_empty())
                    .unwrap_or(true)
            {
                return Err(err(
                    "NF-GOAL-005",
                    format!("requirement {id} 没有 evidence，不能 confirmed（无证据不声称）"),
                ));
            }
            arr[i]["status"] = json!(status);
            Ok(())
        }
        "confirm_all" => {
            let arr = req_array_mut(p);
            for r in arr.iter_mut() {
                if r.get("status").and_then(Value::as_str) == Some("proposed") {
                    let ev_empty = r
                        .get("evidence")
                        .and_then(Value::as_array)
                        .map(|a| a.is_empty())
                        .unwrap_or(true);
                    if !ev_empty {
                        r["status"] = json!("confirmed");
                    }
                }
            }
            Ok(())
        }
        "set_requirement" => {
            let id = e.get("id").and_then(Value::as_str).unwrap_or("");
            let arr = req_array_mut(p);
            let r = arr
                .iter_mut()
                .find(|r| r.get("id").and_then(Value::as_str) == Some(id))
                .ok_or_else(|| bad_edit(format!("未知 requirement id: {id}")))?;
            if let Some(o) = e.as_object() {
                for k in ["statement", "verification", "kind", "origin"] {
                    if let Some(v) = o.get(k) {
                        r[k] = v.clone();
                    }
                }
            }
            Ok(())
        }
        "set_evidence" => {
            let id = e.get("id").and_then(Value::as_str).unwrap_or("");
            let arr = req_array_mut(p);
            let r = arr
                .iter_mut()
                .find(|r| r.get("id").and_then(Value::as_str) == Some(id))
                .ok_or_else(|| bad_edit(format!("未知 requirement id: {id}")))?;
            r["evidence"] = e.get("evidence").cloned().unwrap_or(json!([]));
            Ok(())
        }
        "set_input" => {
            let slot = e.get("slot").and_then(Value::as_str).unwrap_or("").to_string();
            let i = p["inputs_needed"]
                .as_array()
                .unwrap()
                .iter()
                .position(|r| r.get("slot").and_then(Value::as_str) == Some(slot.as_str()))
                .ok_or_else(|| bad_edit(format!("未知 inputs_needed slot: {slot}")))?;
            if let Some(new_slot) = e.get("new_slot").and_then(Value::as_str) {
                if new_slot.is_empty() {
                    return Err(bad_edit("new_slot 不能为空"));
                }
                let dup = p["inputs_needed"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .enumerate()
                    .any(|(j, x)| {
                        j != i && x.get("slot").and_then(Value::as_str) == Some(new_slot)
                    });
                if dup {
                    return Err(bad_edit(format!("new_slot 重复: {new_slot}")));
                }
                p["inputs_needed"][i]["slot"] = json!(new_slot);
                if let Some(sl) = p["slots"]
                    .as_array_mut()
                    .unwrap()
                    .iter_mut()
                    .find(|x| x.get("slot").and_then(Value::as_str) == Some(slot.as_str()))
                {
                    sl["slot"] = json!(new_slot);
                }
            }
            if let Some(map) = e.get("set").and_then(Value::as_object) {
                for (k, v) in map {
                    if !["hint", "required", "kind", "source", "why"].contains(&k.as_str()) {
                        return Err(bad_edit(format!("set_input 不允许改字段 {k}")));
                    }
                    p["inputs_needed"][i][k.as_str()] = v.clone();
                }
            }
            if let Some(h) = e.get("hint").and_then(Value::as_str) {
                p["inputs_needed"][i]["hint"] = json!(h);
            }
            if let Some(r) = e.get("required").and_then(Value::as_bool) {
                p["inputs_needed"][i]["required"] = json!(r);
            }
            if let Some(k) = e.get("kind").and_then(Value::as_str) {
                p["inputs_needed"][i]["kind"] = json!(k);
            }
            Ok(())
        }
        "set_slot" => {
            let slot = e.get("slot").and_then(Value::as_str).unwrap_or("");
            let arr = p["slots"].as_array_mut().unwrap();
            let i = arr
                .iter()
                .position(|r| r.get("slot").and_then(Value::as_str) == Some(slot))
                .ok_or_else(|| bad_edit(format!("未知 slot: {slot}")))?;
            if let Some(n) = e.get("need").and_then(Value::as_str) {
                arr[i]["need"] = json!(n);
            }
            if let Some(w) = e.get("why").and_then(Value::as_str) {
                arr[i]["why"] = json!(w);
            }
            Ok(())
        }
        "select_path" => {
            let arr = p["candidate_paths"].as_array_mut().unwrap();
            if e.get("index").map(Value::is_null).unwrap_or(false)
                || e.get("clear").and_then(Value::as_bool) == Some(true)
            {
                for c in arr.iter_mut() {
                    c["selected"] = json!(false);
                }
                return Ok(());
            }
            if let Some(id) = e.get("id").and_then(Value::as_str) {
                let hit: Vec<usize> = arr
                    .iter()
                    .enumerate()
                    .filter(|(_, c)| c.get("id").and_then(Value::as_str) == Some(id))
                    .map(|(i, _)| i)
                    .collect();
                if hit.len() != 1 {
                    return Err(bad_edit(format!(
                        "select_path 的 id 命中 {n} 条（必须恰好 1 条）: {id}",
                        n = hit.len()
                    )));
                }
                for c in arr.iter_mut() {
                    c["selected"] = json!(false);
                }
                arr[hit[0]]["selected"] = json!(true);
                return Ok(());
            }
            match e.get("index") {
                Some(v) => {
                    let idx = v.as_u64().ok_or_else(|| bad_edit("select_path.index 必须是整数"))? as usize;
                    if idx >= arr.len() {
                        return Err(bad_edit(format!("select_path.index 越界: {idx}")));
                    }
                    for c in arr.iter_mut() {
                        c["selected"] = json!(false);
                    }
                    arr[idx]["selected"] = json!(true);
                    Ok(())
                }
                None => Err(bad_edit("select_path 需要 index 或 id（或 index:null 清除）")),
            }
        }
        "remove_gap" => {
            let id = e.get("id").and_then(Value::as_str).unwrap_or("");
            let arr = p["gaps"].as_array_mut().unwrap();
            let before = arr.len();
            arr.retain(|g| g.get("id").and_then(Value::as_str) != Some(id));
            if arr.len() == before {
                return Err(bad_edit(format!("未知 gap id: {id}")));
            }
            Ok(())
        }
        "set_goal" => {
            if let Some(s) = e.get("statement").and_then(Value::as_str) {
                if s.trim().is_empty() {
                    return Err(bad_edit("goal.statement 不能为空"));
                }
                p["goal"]["statement"] = json!(s);
            }
            if let Some(o) = e.get("origin").and_then(Value::as_str) {
                p["goal"]["origin"] = json!(o);
            }
            Ok(())
        }
        "set_target" => {
            if let Some(o) = p.get_mut("target").and_then(Value::as_object_mut) {
                for k in ["form", "format", "profile"] {
                    if let Some(v) = e.get(k).and_then(Value::as_str) {
                        o.insert(k.into(), json!(v));
                    }
                }
                if let Some(r) = e.get("required").and_then(Value::as_bool) {
                    o.insert("required".into(), json!(r));
                }
            }
            Ok(())
        }
        other => Err(bad_edit(format!("未知 edit op: {other:?}"))),
    }
}

pub fn order_proposal_edit(req: &Value) -> OpOutcome {
    let p = req_value(req, "proposal")?;
    ensure_proposal_digest(p)?;
    let edits = match req.get("edits") {
        Some(Value::Array(a)) => a.clone(),
        None => return Err(usage("order-proposal-edit 需要 edits: [ ... ]")),
        Some(_) => return Err(usage("edits 必须是数组")),
    };
    let mut new = p.clone();
    for e in &edits {
        if !e.is_object() {
            return Err(bad_edit("edits[] 的每一项必须是对象"));
        }
        apply_edit(&mut new, e)?;
    }
    if let Some(arr) = new.get_mut("requirements").and_then(Value::as_array_mut) {
        for r in arr.iter_mut() {
            let ev_empty = r
                .get("evidence")
                .and_then(Value::as_array)
                .map(|a| a.is_empty())
                .unwrap_or(true);
            if ev_empty {
                r["status"] = json!("unknown");
            }
        }
    }
    recompute_digest(&mut new)?;
    ensure_proposal_schema(&new)?;
    Ok((0, new))
}

// ============================================================ order-from-proposal

pub fn order_from_proposal(req: &Value) -> OpOutcome {
    let p = req_value(req, "proposal")?;
    ensure_proposal_digest(p)?;
    let id = opt_str(req, "id")?.unwrap_or("");
    if id.is_empty() {
        return Err(usage("order-from-proposal 需要 id（po_...）"));
    }
    let at = opt_str(req, "at")?.unwrap_or("");
    if at.is_empty() {
        return Err(usage("order-from-proposal 需要 at（确定性时间戳）"));
    }
    let actor = opt_str(req, "actor")?.unwrap_or("user");

    if let Some(sample) = req.get("sample").and_then(Value::as_str) {
        let norm = sample.replace("\r\n", "\n").replace('\r', "\n");
        let d = digest_value(&Value::String(norm))?;
        if p["source"]["digest"].as_str() != Some(d.as_str()) {
            return Err(err(
                "NF-GOAL-004",
                "提案已过期：当前 sample 的 digest 与提案 source.digest 不同；旧提案不能建单",
            )
            .at("$.source.digest"));
        }
    }
    if let Some(spec) = req.get("spec").filter(|v| !v.is_null()) {
        let d = digest_value(spec)?;
        if p["source"]["spec_digest"].as_str() != Some(d.as_str()) {
            return Err(err(
                "NF-GOAL-004",
                "提案已过期：当前 spec 的 digest 与提案 source.spec_digest 不同；旧提案不能建单",
            )
            .at("$.source.spec_digest"));
        }
    }

    let blockers = build_blockers(p);
    let (_, confirmed, _, _) = req_status_counts(p);
    let unconfirmed: Vec<String> = p["requirements"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|r| {
            let st = r["status"].as_str().unwrap_or("");
            st != "confirmed" && st != "rejected"
        })
        .filter_map(|r| r["id"].as_str().map(String::from))
        .collect();
    if !unconfirmed.is_empty() {
        return Err(err(
            "NF-GOAL-005",
            format!(
                "提案未确认：{} 条 requirement 仍是 proposed/unknown（{}）；先用 proposal-edit accept/reject 确认",
                unconfirmed.len(),
                unconfirmed.join(",")
            ),
        )
        .at("$.requirements"));
    }
    if confirmed == 0 {
        return Err(err("NF-GOAL-005", "提案没有 confirmed 的 requirement，不能建单"));
    }
    if !blockers.is_empty() {
        return Err(err(
            "NF-GOAL-007",
            format!("建单被阻断（冲突/歧义/未知未解决）：{}", blockers.join("；")),
        )
        .at("$.gaps"));
    }

    let title = opt_str(req, "title")?
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| p["goal"]["statement"].as_str().unwrap_or(""));
    if title.trim().is_empty() {
        return Err(usage("title 为空"));
    }

    let mut draft = po::new_draft(id, title, at)?;

    let inputs: Vec<Value> = p["inputs_needed"]
        .as_array()
        .unwrap()
        .iter()
        .map(|i| {
            json!({
                "slot": i["slot"].clone(),
                "uri": Value::Null,
                "digest": Value::Null,
                "kind": i["kind"].clone(),
            })
        })
        .collect();

    let target = p["target"].clone();
    let targets = vec![json!({
        "form": target["form"].clone(),
        "format": target["format"].clone(),
        "profile": target["profile"].clone(),
        "required": target["required"].clone(),
    })];

    let selected: Vec<&Value> = p["candidate_paths"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|c| c["selected"].as_bool() == Some(true))
        .collect();
    if selected.len() > 1 {
        return Err(bad_edit("selected=true 的候选路径多于 1 条"));
    }
    let mut recipe = Value::Null;
    let mut path_note = "none".to_string();
    if let Some(c) = selected.first() {
        let kind = c["kind"].as_str().unwrap_or("");
        if kind == "recipe" {
            let ver = c["version"].as_str().unwrap_or("");
            let dig = c["digest"].as_str().unwrap_or("");
            if ver.is_empty() || dig.len() != 64 {
                return Err(err(
                    "NF-GOAL-007",
                    "选中的 recipe 路径缺 version(语义化) 或 digest(64hex)，不能锁进 order.recipe",
                ));
            }
            recipe = json!({"id": c["id"], "version": ver, "digest": dig});
            path_note = format!("recipe:{}@{}", c["id"].as_str().unwrap_or(""), ver);
        } else {
            path_note = format!("{kind}:{}", c["id"].as_str().unwrap_or(""));
        }
    }

    let mut patch = json!({
        "intent": p["goal"]["statement"].clone(),
        "inputs": inputs,
        "targets": targets,
    });
    if !recipe.is_null() {
        patch["recipe"] = recipe;
    }
    draft = po::edit_draft(draft, &patch, at, actor)?;
    // V6-29：from-proposal 可选 delivery_form（--form）；未给=旧调用方显式 legacy（不静默补默认）。
    if let Some(df) = req.get("delivery_form").filter(|v| !v.is_null()) {
        let resolved = crate::delivery_form::resolve_order_delivery_form(req, df, at)?;
        draft["delivery_form"] = resolved;
    }
    let pd = p["proposal_digest"].as_str().unwrap_or("").to_string();
    if let Some(hist) = draft.get_mut("history").and_then(Value::as_array_mut) {
        hist.push(json!({
            "at": at,
            "actor": actor,
            "action": "from_proposal",
            "detail": format!("proposal_digest={pd}; path={path_note}"),
            "revision": 1,
        }));
    }
    if let Some(issue) = po::check_invariants(&draft).first() {
        return Err(err(
            "NF-GOAL-007",
            format!(
                "从 proposal 建出的 draft 不合法：{}（path={}）",
                issue.message, issue.path
            ),
        ));
    }
    let cdig = digest_value(&draft)?;
    let fdig = po::frozen_digest(&draft)?;
    Ok((
        0,
        json!({
            "order": draft,
            "view": po::view(&draft),
            "canonical_digest": cdig,
            "frozen_digest": fdig,
            "proposal_digest": pd,
        }),
    ))
}
