//! 提示词编译：prompt-compile —— nf-md-spec/1 + 已给槽位素材 → nf-prompt-pack/1。
//!
//! 定位（与 NF「离线内容 harness」一致）：NF 不联网、不接模型，只把规范编译成
//! 可复制给任意 AI 的提示词包；用户执行后把正文粘回 App 的槽位。
//!
//! 纪律：
//! - 全程确定性：同一输入逐字节相同，不含时间戳/随机数/环境相关字段；
//! - 素材安全：inputs 出现绝对路径或密钥形状即拒绝（exit 1 + NF-AI-003）；
//! - 槽位可见性：visible_if 依赖的素材不满足时 skipped=true，且不进 bundle。

use crate::canonical::digest_value;
use crate::error::{CoreError, OpOutcome};
use crate::limits::limits;
use crate::ops::{ref_id, usage};
use crate::report::Report;
use regex::Regex;
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::sync::OnceLock;

/// 内部失败（exit 1 会转成 nf-validate-report，error 取首条 issue）。
struct Failure {
    code: &'static str,
    path: String,
    message: String,
}

fn fail(code: &'static str, path: impl Into<String>, message: impl Into<String>) -> Failure {
    Failure {
        code,
        path: path.into(),
        message: message.into(),
    }
}

pub fn compile_op(req: &Value) -> OpOutcome {
    let spec = match req.get("spec") {
        Some(v @ Value::Object(_)) => v,
        Some(_) => {
            return Err(usage(
                "请求字段 spec 必须是 object（nf-md-spec/1），请修正后重试",
            ))
        }
        None => return Err(usage("请求缺字段 spec，请提供 nf-md-spec/1 规范对象")),
    };
    let inputs = parse_inputs(req)?;
    let style = opt_string(req, "style")?;
    let lang = opt_string(req, "lang")?;
    match compile(spec, &inputs, style, lang) {
        Ok(result) => Ok((0, result)),
        Err(f) => {
            let mut report = Report::new("L0", spec, "md-spec", &ref_id(spec, "id"));
            report.error(f.code, &f.path, &f.message);
            Ok((1, report.to_value()))
        }
    }
}

fn parse_inputs(req: &Value) -> Result<BTreeMap<String, String>, CoreError> {
    let mut out = BTreeMap::new();
    match req.get("inputs") {
        None | Some(Value::Null) => {}
        Some(Value::Object(map)) => {
            for (k, v) in map {
                match v.as_str() {
                    Some(s) => {
                        out.insert(k.clone(), s.to_string());
                    }
                    None => {
                        return Err(usage(format!(
                            "请求字段 inputs[{k}] 必须是 string 素材文本，请修正后重试"
                        )))
                    }
                }
            }
        }
        Some(_) => {
            return Err(usage(
                "请求字段 inputs 必须是 object（形如 {\"SLT-01\": \"文本\"}），请修正后重试",
            ))
        }
    }
    Ok(out)
}

fn opt_string<'a>(req: &'a Value, key: &str) -> Result<Option<&'a str>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.as_str())),
        Some(_) => Err(usage(format!(
            "请求字段 {key} 必须是字符串，请修正后重试"
        ))),
    }
}

fn compile(
    spec: &Value,
    inputs: &BTreeMap<String, String>,
    style: Option<&str>,
    lang: Option<&str>,
) -> Result<Value, Failure> {
    let slots = match spec.get("slots").and_then(|v| v.as_array()) {
        Some(a) if !a.is_empty() => a,
        _ => {
            return Err(fail(
                "NF-AI-003",
                "$.slots",
                "spec 缺少非空 slots 数组，无法编译提示词包；请在 nf-md-spec/1 的 slots 中至少登记一个槽位后重试。",
            ))
        }
    };

    let issues = crate::schema::validate("nf-md-spec", spec);
    if let Some(first) = issues.first() {
        return Err(fail(
            "NF-AI-003",
            first.path.clone(),
            format!(
                "spec 不符合 nf-md-spec/1（{}）；请按报告修正 spec 后重试。",
                first.message
            ),
        ));
    }

    let mut slot_map: BTreeMap<&str, (usize, &Value)> = BTreeMap::new();
    for (i, slot) in slots.iter().enumerate() {
        if let Some(id) = slot.get("id").and_then(|v| v.as_str()) {
            slot_map.insert(id, (i, slot));
        }
    }
    for key in inputs.keys() {
        if !slot_map.contains_key(key.as_str()) {
            return Err(fail(
                "NF-AI-004",
                "$.inputs",
                format!(
                    "inputs 的 key「{key}」不在 spec.slots 中（未知槽位）；请删除该 key，或先在 spec.slots 登记槽位 {key} 后重试。"
                ),
            ));
        }
    }
    for (key, text) in inputs {
        if let Some(what) = material_risk(text) {
            return Err(fail(
                "NF-AI-003",
                format!("$.inputs[\"{key}\"]"),
                format!(
                    "inputs 的素材「{key}」含{what}；请删除绝对路径与密钥/令牌内容（只保留相对路径和普通文本）后重试。"
                ),
            ));
        }
    }

    let spec_digest = match digest_value(spec) {
        Ok(d) => d,
        Err(e) => {
            return Err(fail(
                "NF-AI-003",
                "$",
                format!(
                    "spec 无法计算规范摘要（{}）；请移除非整数数值等不可规范化的内容后重试。",
                    e.message
                ),
            ))
        }
    };

    let acceptance_defs: Vec<&Value> = spec
        .get("acceptance")
        .and_then(|v| v.as_array())
        .map(|a| a.iter().collect())
        .unwrap_or_default();
    let mut acceptance_map: BTreeMap<&str, &Value> = BTreeMap::new();
    for a in &acceptance_defs {
        if let Some(id) = a.get("id").and_then(|v| v.as_str()) {
            acceptance_map.insert(id, *a);
        }
    }

    let mut sections: Vec<&Value> = spec
        .get("sections")
        .and_then(|v| v.as_array())
        .map(|a| a.iter().collect())
        .unwrap_or_default();
    sections.sort_by_key(|s| {
        s.get("order")
            .and_then(|v| v.as_i64())
            .unwrap_or(i64::MAX)
    });

    let spec_title = spec.get("title").and_then(|v| v.as_str()).unwrap_or("");
    let mut tasks: Vec<Value> = Vec::new();
    let mut bundle_parts: Vec<String> = Vec::new();
    let mut index: usize = 0;
    for (i, sec) in sections.iter().enumerate() {
        let sec_id = sec.get("id").and_then(|v| v.as_str()).unwrap_or("");
        let sec_title = sec.get("title").and_then(|v| v.as_str()).unwrap_or("");
        let sec_slots = match sec.get("slots").and_then(|v| v.as_array()) {
            Some(a) => a,
            None => {
                return Err(fail(
                    "NF-AI-003",
                    format!("$.sections[{i}].slots"),
                    format!(
                        "section「{sec_id}」缺少 slots 数组；请补齐该 section 的槽位列表后重试。"
                    ),
                ))
            }
        };
        for (j, slot_ref) in sec_slots.iter().enumerate() {
            let slot_id = match slot_ref.as_str() {
                Some(s) => s,
                None => {
                    return Err(fail(
                        "NF-AI-003",
                        format!("$.sections[{i}].slots[{j}]"),
                        "section.slots 的每一项都必须是槽位 id 字符串；请修正 spec 后重试。",
                    ))
                }
            };
            let (slot_index, slot) = match slot_map.get(slot_id) {
                Some(v) => *v,
                None => {
                    return Err(fail(
                        "NF-AI-003",
                        format!("$.sections[{i}].slots[{j}]"),
                        format!(
                            "section「{sec_id}」引用了未定义的槽位「{slot_id}」；请先在 spec.slots 中登记该槽位后重试。"
                        ),
                    ))
                }
            };
            index += 1;
            let task_id = format!("T{index:02}");
            let slot_name = slot.get("name").and_then(|v| v.as_str()).unwrap_or(slot_id);
            let kind = slot.get("kind").and_then(|v| v.as_str()).unwrap_or("text");
            let budget = slot.get("budget");
            let max_chars = match budget
                .and_then(|b| b.get("max_chars"))
                .and_then(|v| v.as_u64())
            {
                Some(n) => n,
                None => {
                    return Err(fail(
                        "NF-AI-003",
                        format!("$.slots[{slot_index}].budget.max_chars"),
                        format!("槽位「{slot_id}」缺少 budget.max_chars；请补齐该槽位预算后重试。"),
                    ))
                }
            };
            let max_tokens = budget
                .and_then(|b| b.get("max_tokens"))
                .and_then(|v| v.as_u64());

            let mut task_acceptance: Vec<Value> = Vec::new();
            if let Some(ids) = slot.get("acceptance").and_then(|v| v.as_array()) {
                for (k, id_value) in ids.iter().enumerate() {
                    let id = id_value.as_str().unwrap_or("");
                    let def = match acceptance_map.get(id) {
                        Some(d) => *d,
                        None => {
                            return Err(fail(
                                "NF-AI-003",
                                format!("$.slots[{slot_index}].acceptance[{k}]"),
                                format!(
                                    "槽位「{slot_id}」引用了未定义的验收项「{id}」；请先在 spec.acceptance 中补登记该验收项后重试。"
                                ),
                            ))
                        }
                    };
                    task_acceptance.push(json!({
                        "id": id,
                        "description": def.get("description").and_then(|v| v.as_str()).unwrap_or(""),
                        "severity": def.get("severity").and_then(|v| v.as_str()).unwrap_or("error"),
                    }));
                }
            }

            let skipped = match slot.get("visible_if") {
                Some(vi) if vi.is_object() => {
                    let dep = vi.get("slot").and_then(|v| v.as_str()).unwrap_or("");
                    let equals = vi.get("equals").and_then(|v| v.as_str()).unwrap_or("");
                    let visible = inputs
                        .get(dep)
                        .map(|v| v.as_str() == equals)
                        .unwrap_or(false);
                    !visible
                }
                _ => false,
            };
            let material = inputs.get(slot_id).map(|v| v.as_str());
            let prompt = build_prompt(
                spec_title,
                sec_title,
                slot_id,
                slot,
                material,
                &task_acceptance,
                style,
            );

            let mut task = Map::new();
            task.insert("id".into(), json!(task_id));
            task.insert("section_id".into(), json!(sec_id));
            task.insert("slot_id".into(), json!(slot_id));
            task.insert("title".into(), json!(slot_name));
            task.insert("kind".into(), json!(kind));
            task.insert("prompt".into(), json!(prompt));
            task.insert("max_chars".into(), json!(max_chars));
            if let Some(n) = max_tokens {
                task.insert("max_tokens".into(), json!(n));
            }
            task.insert("acceptance".into(), Value::Array(task_acceptance));
            task.insert("skipped".into(), json!(skipped));
            tasks.push(Value::Object(task));
            if !skipped {
                bundle_parts.push(format!("## {task_id} · {slot_name}\n\n{prompt}"));
            }
        }
    }

    let bundle_markdown = bundle_parts.join("\n---\n");
    let limit = limits().text_max_chars;
    let bundle_chars = bundle_markdown.chars().count() as u64;
    if bundle_chars > limit {
        return Err(fail(
            "NF-AI-003",
            "$.bundle_markdown",
            format!(
                "bundle_markdown 为 {bundle_chars} 字符，超过上限 {limit}；请缩小 inputs 素材或拆分 spec 后重试。"
            ),
        ));
    }

    let mut out = Map::new();
    out.insert("schema".into(), json!("nf-prompt-pack/1"));
    out.insert("spec_digest".into(), json!(spec_digest));
    if let Some(s) = style {
        out.insert("style".into(), json!(s));
    }
    if let Some(l) = lang {
        out.insert("lang".into(), json!(l));
    }
    out.insert("tasks".into(), Value::Array(tasks));
    out.insert("bundle_markdown".into(), json!(bundle_markdown));
    Ok(Value::Object(out))
}

/// 单个槽位任务的中文提示词模板（确定性、无环境依赖）。
fn build_prompt(
    spec_title: &str,
    section_title: &str,
    slot_id: &str,
    slot: &Value,
    material: Option<&str>,
    acceptance: &[Value],
    style: Option<&str>,
) -> String {
    let slot_name = slot.get("name").and_then(|v| v.as_str()).unwrap_or(slot_id);
    let kind = slot.get("kind").and_then(|v| v.as_str()).unwrap_or("text");
    let style_clause = style
        .map(|s| format!("\n写作风格：{s}。"))
        .unwrap_or_default();
    let material_block = match material {
        Some(text) => {
            format!("（以下是用户已给素材，原文嵌入；不要改写其中的事实。）\n{text}")
        }
        None => "（未提供素材，请按本节目标与约束自行撰写。）".to_string(),
    };
    let constraint_lines: Vec<String> = slot
        .get("constraints")
        .and_then(|v| v.as_array())
        .map(|a| a.iter().filter_map(constraint_line).collect())
        .unwrap_or_default();
    let constraints_block = if constraint_lines.is_empty() {
        "（无额外约束，只需满足通过标准。）".to_string()
    } else {
        constraint_lines
            .iter()
            .map(|l| format!("- {l}"))
            .collect::<Vec<_>>()
            .join("\n")
    };
    let example_lines: Vec<String> = slot
        .get("examples")
        .and_then(|v| v.as_array())
        .map(|a| {
            a.iter()
                .enumerate()
                .map(|(i, e)| format!("{}. {}", i + 1, e.as_str().unwrap_or("")))
                .collect()
        })
        .unwrap_or_default();
    let examples_block = if example_lines.is_empty() {
        "（无示例。）".to_string()
    } else {
        example_lines.join("\n")
    };
    let acceptance_block = if acceptance.is_empty() {
        "- （无显式验收项，按上文约束执行。）".to_string()
    } else {
        acceptance
            .iter()
            .map(|a| {
                format!(
                    "- {}：{}",
                    a.get("id").and_then(|v| v.as_str()).unwrap_or(""),
                    a.get("description").and_then(|v| v.as_str()).unwrap_or("")
                )
            })
            .collect::<Vec<_>>()
            .join("\n")
    };
    format!(
        "你是 NF 离线内容 harness 的内容执行者（不联网、不接模型），只负责按规范产出正文。{style_clause}\n\n【角色与任务】\n你在执行规范《{spec_title}》中的一个槽位；本提示词只要求你写出这一节的正文 Markdown，供 NF App 之后装配成完整文档。\n\n【本节目标】\n- 章节：{section_title}\n- 槽位：{slot_name}（{slot_id}，类型 {kind}）\n\n【已给素材】\n{material_block}\n\n【约束】\n{constraints_block}\n\n【示例】\n{examples_block}\n\n【输出要求】\n- 只输出这一节的正文 Markdown；不要解释，不要添加标题层级以外的内容。\n- 不要复述本提示词，不要输出与本节无关的内容。\n\n【禁止事项】\n- 不要编造事实；无法确认的信息用「（待补）」占位。\n- 不要输出绝对路径（例如 C:\\ 或 / 开头的路径）。\n- 不要输出密钥/令牌/凭据。\n- 正文内不得出现独占一行的 ---。\n\n【通过标准】\n{acceptance_block}"
    )
}

fn constraint_line(c: &Value) -> Option<String> {
    let op = c.get("op").and_then(|v| v.as_str())?;
    let num = c.get("value").and_then(|v| v.as_u64());
    let text = c.get("value").and_then(|v| v.as_str());
    Some(match op {
        "min_chars" => format!("至少 {} 个字符（按 Unicode 字符计）", num.unwrap_or(0)),
        "max_chars" => format!("不超过 {} 个字符", num.unwrap_or(0)),
        "max_tokens" => format!(
            "不超过 {} 个 token（按 4 字符≈1 token 估算）",
            num.unwrap_or(0)
        ),
        "non_empty" => "内容不得为空".to_string(),
        "starts_with" => format!("必须以「{}」开头", text.unwrap_or("")),
        "ends_with" => format!("必须以「{}」结尾", text.unwrap_or("")),
        "pattern" => format!("必须匹配正则 {}", text.unwrap_or("")),
        _ => format!("未知约束 op {op}"),
    })
}

/// 素材安全体检：绝对路径 / 密钥形状 → 拒绝（返回中文原因）。
fn material_risk(text: &str) -> Option<&'static str> {
    for token in text.split_whitespace() {
        let cleaned = token.trim_matches(|c: char| {
            matches!(
                c,
                '"' | '\''
                    | '('
                    | ')'
                    | '['
                    | ']'
                    | '（'
                    | '）'
                    | '，'
                    | '。'
                    | '；'
                    | '：'
                    | ','
                    | ';'
                    | ':'
                    | '、'
            )
        });
        if is_absolute_path(cleaned) {
            return Some("绝对路径");
        }
    }
    for needle in ["sk-", "ghp_", "AKIA", "-----BEGIN"] {
        if text.contains(needle) {
            return Some("密钥形状内容");
        }
    }
    if text.to_ascii_lowercase().contains("bearer ") {
        return Some("密钥形状内容");
    }
    if contains_secret_field(text) {
        return Some("密钥/令牌字段名");
    }
    None
}

fn is_absolute_path(token: &str) -> bool {
    if token.starts_with("\\\\") {
        return true;
    }
    if token.starts_with('/') {
        return token.chars().count() > 1;
    }
    let bytes = token.as_bytes();
    bytes.len() >= 3
        && bytes[0].is_ascii_alphabetic()
        && bytes[1] == b':'
        && (bytes[2] == b'\\' || bytes[2] == b'/')
}

fn contains_secret_field(text: &str) -> bool {
    static RE: OnceLock<Regex> = OnceLock::new();
    let re = RE.get_or_init(|| {
        Regex::new(
            r#"(?i)(api[_-]?key|access[_-]?token|auth[_-]?token|token|secret|password)\s*["']?\s*[:：=]"#,
        )
        .expect("密钥字段名正则必须合法")
    });
    re.is_match(text)
}
