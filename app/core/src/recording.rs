//! V6-13 录制为做法（nf-recipe-recording/1 + nf-recipe-recording-replay/1 + nf-recipe-recording-check/1）。
//!
//! 用户显式 start 后，只记录语义白名单动作（slot.set / slot.edit / param.set / assemble / export）；
//! 每步有 seq/prev/entry_digest 链、可读 label、target、before/after state digest。
//! 敏感字段（字段名命中 secret/token/password/apikey 等词典）只记 exposure=redacted + value_digest
//! （或 skipped），状态里只有 "[redacted:sha256:<digest>]" 哨兵，绝不保存原文。
//! replay 只依赖 source.base_snapshot 的干净副本逐步对账，最终 state digest 一致才 replay_ok；
//! 通过后 save 生成新 nf-recipe/1（新 id/version，derived_from{kind:"recipe-recording"}），旧对象不变。

use crate::canonical::{canonical_bytes, digest_value, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

pub const REC_SCHEMA: &str = "nf-recipe-recording";
pub const REPLAY_SCHEMA: &str = "nf-recipe-recording-replay";
pub const CHECK_SCHEMA: &str = "nf-recipe-recording-check";
pub const STATE_SCHEMA_VALUE: &str = "nf-recording-state/1";
pub const ACTIONS: &[&str] = &["slot.set", "slot.edit", "param.set", "assemble", "export"];
pub const SENSITIVE_TOKENS: &[&str] = &[
    "secret", "token", "password", "passwd", "api_key", "apikey", "api-key",
    "credential", "private_key", "privatekey", "private-key", "access_key",
    "accesskey", "access-key", "authorization", "auth_key", "authkey",
    "cookie", "session_key", "sessionkey", "bearer",
];
const REDACTED_PREVIEW: &str = "[redacted]";
const SKIPPED_PREVIEW: &str = "[skipped]";
const SENTINEL_PREFIX: &str = "[redacted:sha256:";

fn err(code: &str, msg: impl Into<String>, path: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg).at(path)
}

fn s<'a>(v: &'a Value, key: &str) -> &'a str {
    v.get(key).and_then(Value::as_str).unwrap_or("")
}

fn need<'a>(req: &'a Value, key: &str) -> Result<&'a Value, CoreError> {
    req.get(key)
        .ok_or_else(|| err("NF-REC-001", format!("请求缺字段 {key}"), format!("$.{key}")))
}

fn req_string(req: &Value, key: &str) -> Result<String, CoreError> {
    match req.get(key) {
        Some(Value::String(x)) if !x.trim().is_empty() => Ok(x.clone()),
        Some(Value::String(_)) => Err(err("NF-REC-001", format!("请求字段 {key} 不能为空"), format!("$.{key}"))),
        Some(_) => Err(err("NF-REC-001", format!("请求字段 {key} 必须是字符串"), format!("$.{key}"))),
        None => Err(err("NF-REC-001", format!("请求缺字段 {key}"), format!("$.{key}"))),
    }
}

fn opt_string(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(x)) => Ok(Some(x.clone())),
        Some(_) => Err(err("NF-REC-001", format!("请求字段 {key} 必须是字符串"), format!("$.{key}"))),
    }
}

fn is_hex64(x: &str) -> bool {
    x.len() == 64 && x.chars().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
}

pub fn is_sensitive(name: &str) -> bool {
    let l = name.to_ascii_lowercase();
    SENSITIVE_TOKENS.iter().any(|t| l.contains(t))
}

fn sentinel(value_digest: &str) -> String {
    format!("{SENTINEL_PREFIX}{value_digest}]")
}

fn is_sentinel(v: &Value) -> bool {
    v.as_str().map(|x| x.starts_with(SENTINEL_PREFIX)).unwrap_or(false)
}

fn trunc_chars(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

fn preview_of(v: &Value) -> String {
    let raw = match v {
        Value::String(x) => x.clone(),
        other => other.to_string(),
    };
    let t = raw.replace('\n', "\\n").replace('\r', "\\r");
    let count = t.chars().count();
    let mut out = trunc_chars(&t, 80);
    if count > 80 {
        out.push('…');
    }
    out
}

fn valid_slot_name(x: &str) -> bool {
    if x.is_empty() || x.len() > 64 {
        return false;
    }
    let mut cs = x.chars();
    match cs.next() {
        Some(c) if c.is_ascii_lowercase() => {}
        _ => return false,
    }
    x.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_' || c == '-')
}

fn valid_param_name(x: &str) -> bool {
    if x.is_empty() || x.len() > 64 {
        return false;
    }
    let mut cs = x.chars();
    match cs.next() {
        Some(c) if c.is_ascii_lowercase() => {}
        _ => return false,
    }
    x.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_' || c == '-' || c == '.')
}

fn valid_rec_id(x: &str) -> bool {
    x.len() == 20 && x.starts_with("rec_") && x[4..].chars().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
}

fn actor_from(req: &Value) -> Value {
    match req.get("actor") {
        Some(Value::String(x)) if !x.is_empty() => json!({"kind": "user", "id": x}),
        Some(Value::Object(m)) => {
            let kind = match m.get("kind").and_then(Value::as_str) {
                Some("system") => "system",
                _ => "user",
            };
            let id = m.get("id").and_then(Value::as_str).filter(|x| !x.is_empty()).unwrap_or("local-user");
            json!({"kind": kind, "id": id})
        }
        _ => json!({"kind": "user", "id": "local-user"}),
    }
}

// ---------------------------------------------------------------- digest 口径

/// state digest 的投影：slots / parameters（含敏感哨兵，绝无原文）+ assembly digest + exports。
fn state_projection(state: &Value) -> Value {
    let assembly = match state.get("assembly") {
        Some(a) if a.is_object() => json!({
            "markdown_digest": a.get("markdown_digest").cloned().unwrap_or(Value::Null),
            "result_digest": a.get("result_digest").cloned().unwrap_or(Value::Null),
            "spec_digest": a.get("spec_digest").cloned().unwrap_or(Value::Null),
            "plan_digest": a.get("plan_digest").cloned().unwrap_or(Value::Null),
        }),
        _ => Value::Null,
    };
    let exports: Vec<Value> = state
        .get("exports")
        .and_then(Value::as_array)
        .map(|a| {
            a.iter()
                .map(|e| {
                    json!({
                        "format": s(e, "format"),
                        "name": s(e, "name"),
                        "sha256": s(e, "sha256"),
                        "bytes": e.get("bytes").cloned().unwrap_or(json!(0)),
                    })
                })
                .collect()
        })
        .unwrap_or_default();
    json!({
        "schema": "nf-recording-state-projection/1",
        "title": state.get("title").cloned().unwrap_or(json!("")),
        "recipe_ref": state.get("recipe_ref").cloned().unwrap_or(Value::Null),
        "slots": state.get("slots").cloned().unwrap_or(json!({})),
        "parameters": state.get("parameters").cloned().unwrap_or(json!({})),
        "assembly": assembly,
        "exports": exports,
    })
}

fn state_digest(state: &Value) -> Result<String, CoreError> {
    digest_value(&state_projection(state))
}

/// recording_digest = digest_value(body)，body 为 draft 去掉 recording_digest/state/recipe/started_at/stopped_at。
/// 无系统时钟；source/steps/redactions/replay 全在摘要内。
fn compute_recording_digest(draft: &Value) -> Result<String, CoreError> {
    let mut body = draft.clone();
    if let Some(m) = body.as_object_mut() {
        for k in ["recording_digest", "state", "recipe", "started_at", "stopped_at"] {
            m.remove(k);
        }
    }
    digest_value(&body)
}

fn step_entry_digest(step: &Value) -> Result<String, CoreError> {
    let mut c = step.clone();
    if let Some(m) = c.as_object_mut() {
        m.remove("entry_digest");
    }
    digest_value(&c)
}

/// 重排 seq/id/prev + 复算全部 entry_digest（编辑/删除后用新 digest 重链）。
fn relink_steps(steps: &mut Vec<Value>) -> Result<(), CoreError> {
    let mut prev: Value = Value::Null;
    for (i, st) in steps.iter_mut().enumerate() {
        let seq = (i + 1) as i64;
        if let Some(m) = st.as_object_mut() {
            m.insert("seq".into(), json!(seq));
            m.insert("id".into(), json!(format!("rst_{:03}", seq)));
            m.insert("prev".into(), prev.clone());
            m.remove("entry_digest");
        }
        let dg = digest_value(&*st)?;
        st["entry_digest"] = json!(dg);
        prev = st["entry_digest"].clone();
    }
    Ok(())
}

// ---------------------------------------------------------------- 动作应用（真实 core 计算）

fn quick_graph() -> Value {
    json!({
        "schema": "nf-pipeline-graph/1",
        "id": "graph-recording-quick",
        "version": "1.0.0",
        "title": "Recording quick assemble",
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

/// assemble：由当前 state 的 slots（排序后）合成 nf-draft → draft-to-spec → graph-compile → assemble
/// （真实核心装配，确定性 markdown）。markdown 中出现敏感字段时只有哨兵，不含原文。
fn compute_assembly(state: &Value) -> Result<Value, CoreError> {
    let title = match s(state, "title") {
        "" => "录制文档",
        x => x,
    };
    let slots = state.get("slots").and_then(Value::as_object).cloned().unwrap_or_default();
    let mut names: Vec<String> = slots.keys().cloned().collect();
    names.sort();
    let mut blocks: Vec<Value> = vec![json!({"id": "b_title", "type": "heading", "text": title, "level": 1})];
    let mut inputs = Map::new();
    for (i, name) in names.iter().enumerate() {
        let sid = format!("SLT-{:02}", i + 1);
        let text = slots.get(name).and_then(Value::as_str).unwrap_or("");
        blocks.push(json!({
            "id": format!("b_s{:02}", i + 1),
            "type": "paragraph",
            "text": text,
            "slot_ref": sid
        }));
        inputs.insert(sid, json!(text));
    }
    if names.is_empty() {
        blocks.push(json!({"id": "b_s01", "type": "paragraph", "text": "", "slot_ref": "SLT-01"}));
        inputs.insert("SLT-01".to_string(), json!(""));
    }
    let mut draft = json!({
        "schema": "nf-draft/1",
        "id": "d_recording",
        "project_id": "recording",
        "title": title,
        "lang": "zh",
        "blocks": blocks,
        "versions": []
    });
    let dd = digest_value(&draft)?;
    draft["digest"] = json!(dd);
    let (_, spec) = crate::ops::draft::draft_to_spec(&json!({"draft": draft}))?;
    let (_, plan) = crate::ops::graph::graph_compile(&json!({"graph": quick_graph(), "spec": spec.clone()}))?;
    let (exit, result) = crate::ops::assemble::assemble(&json!({
        "plan": plan.clone(),
        "spec": spec.clone(),
        "inputs": Value::Object(inputs),
        "with_spans": true
    }))?;
    if exit != 0 {
        return Err(err("NF-REC-010", "装配（quick 路径）未成功：assemble 返回非零", "$.steps"));
    }
    let markdown = result.get("markdown").and_then(Value::as_str).unwrap_or("").to_string();
    let meta = result.get("meta").cloned().unwrap_or(Value::Null);
    let markdown_digest = sha256_hex(markdown.as_bytes());
    let result_digest = digest_value(&json!({"markdown": markdown, "meta": meta}))?;
    let spec_digest = digest_value(&spec)?;
    let plan_digest = digest_value(&plan)?;
    Ok(json!({
        "markdown": markdown,
        "markdown_digest": markdown_digest,
        "result_digest": result_digest,
        "spec_digest": spec_digest,
        "plan_digest": plan_digest,
        "meta": meta
    }))
}

fn param_public_values(params: &Value) -> Value {
    let mut out = Map::new();
    if let Some(m) = params.as_object() {
        for (k, v) in m {
            if is_sentinel(v) {
                continue;
            }
            out.insert(k.clone(), v.clone());
        }
    }
    Value::Object(out)
}

/// 把一步的 input 应用到 state。input 已脱敏（敏感值只以 value_digest 存在 → 哨兵）。
/// 失败的 CoreError.message 不含任何参数值原文。
fn apply_action(state: &mut Value, action: &str, input: &Value) -> Result<(), CoreError> {
    match action {
        "slot.set" | "slot.edit" => {
            let slot = s(input, "slot");
            if !valid_slot_name(slot) {
                return Err(err("NF-REC-001", "slot 名不合法", "$.input.slot"));
            }
            let value: String = if let Some(v) = input.get("value") {
                match v {
                    Value::String(x) => x.clone(),
                    _ => return Err(err("NF-REC-002", "slot 值必须是字符串", "$.input.value")),
                }
            } else if let Some(dg) = input.get("value_digest").and_then(Value::as_str) {
                sentinel(dg)
            } else {
                String::new()
            };
            if action == "slot.edit" {
                let exists = state.get("slots").and_then(Value::as_object).map(|m| m.contains_key(slot)).unwrap_or(false);
                if !exists {
                    return Err(err(
                        "NF-REC-007",
                        format!("slot.edit 的槽位「{slot}」在当前状态不存在（缺前序 slot.set 产生的槽位）"),
                        "$.input.slot",
                    ));
                }
            }
            let mut slots = state.get("slots").and_then(Value::as_object).cloned().unwrap_or_default();
            slots.insert(slot.to_string(), json!(value));
            state["slots"] = Value::Object(slots);
            Ok(())
        }
        "param.set" => {
            let param = s(input, "param");
            if !valid_param_name(param) {
                return Err(err("NF-REC-001", "param 名不合法", "$.input.param"));
            }
            let (value, public) = if let Some(v) = input.get("value") {
                (v.clone(), true)
            } else if let Some(dg) = input.get("value_digest").and_then(Value::as_str) {
                (json!(sentinel(dg)), false)
            } else {
                (Value::Null, true)
            };
            let mut params = state.get("parameters").and_then(Value::as_object).cloned().unwrap_or_default();
            params.insert(param.to_string(), value);
            let params = Value::Object(params);
            if public {
                if let Some(schema) = state.get("parameter_schema").filter(|x| x.is_object()) {
                    // 有 redacted 参数时跳过 schema 校验（哨兵不是真实值）；否则走真实 core param-validate。
                    let public_params = param_public_values(&params);
                    let has_sentinel = params.as_object().map(|m| m.values().any(is_sentinel)).unwrap_or(false);
                    if !has_sentinel {
                        let (exit, out) = crate::param::param_validate(&json!({
                            "schema": schema, "values": public_params
                        }))?;
                        let ok = exit == 0 && out.get("ok").and_then(Value::as_bool).unwrap_or(false);
                        if !ok {
                            let first = out.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(json!({}));
                            let icode = s(&first, "code");
                            let ipath = s(&first, "path");
                            // 不把 issue.message 拼进来：param-check 的 message 可能含值原文。
                            return Err(err(
                                "NF-REC-013",
                                format!("参数「{param}」不符合 recipe.parameter_schema（{} @ {}）", icode, ipath),
                                "$.input.value",
                            ).with_fix("按 nf order params 的参数表修正该步的值（错误不回显参数值原文）"));
                        }
                    }
                }
            }
            state["parameters"] = params;
            Ok(())
        }
        "assemble" => {
            let asm = compute_assembly(state)?;
            state["assembly"] = asm;
            Ok(())
        }
        "export" => {
            let format = s(input, "format");
            if format != "md" && format != "json" {
                return Err(err("NF-REC-001", "export 只支持 md|json", "$.input.format"));
            }
            let asm = match state.get("assembly") {
                Some(a) if a.is_object() => a.clone(),
                _ => {
                    return Err(err(
                        "NF-REC-007",
                        "缺少前序 kept 的 assemble 产生的装配结果（export 无法执行）",
                        "$.input.format",
                    ));
                }
            };
            let md = s(&asm, "markdown").to_string();
            let (name, bytes): (&str, Vec<u8>) = match format {
                "md" => ("result.md", md.into_bytes()),
                _ => {
                    let result = json!({"markdown": md, "meta": asm.get("meta").cloned().unwrap_or(Value::Null)});
                    ("result.json", canonical_bytes(&result)?)
                }
            };
            let sha = sha256_hex(&bytes);
            let row = json!({"format": format, "name": name, "sha256": sha, "bytes": bytes.len() as u64});
            let mut exports = state.get("exports").and_then(Value::as_array).cloned().unwrap_or_default();
            exports.push(row);
            state["exports"] = Value::Array(exports);
            Ok(())
        }
        other => Err(err("NF-REC-002", format!("动作不在白名单：{other}"), "$.action")),
    }
}

// ---------------------------------------------------------------- 读取步骤输入 / 生成 steps

/// 校验并（对敏感字段）脱敏一步的原始 input。返回 (sanitized input, exposure, preview, field, redaction)
fn prepare_step_input(
    action: &str,
    raw: &Value,
    seq: i64,
) -> Result<(Value, String, String, Option<String>, Option<Value>), CoreError> {
    let obj = raw
        .as_object()
        .ok_or_else(|| err("NF-REC-001", "input 必须是 JSON object", "$.input"))?;
    let keys: Vec<&String> = obj.keys().collect();
    match action {
        "slot.set" | "slot.edit" => {
            for k in &keys {
                if !["slot", "value"].contains(&k.as_str()) {
                    return Err(err(
                        "NF-REC-002",
                        "input 含不在白名单的字段（slot 动作只收 slot/value；不接受 command/script/eval/value_digest）",
                        "$.input",
                    ));
                }
            }
            let slot = match obj.get("slot").and_then(Value::as_str) {
                Some(x) if valid_slot_name(x) => x.to_string(),
                _ => return Err(err("NF-REC-001", "slot.set/slot.edit 需要合法 slot 名", "$.input.slot")),
            };
            let value = match obj.get("value") {
                Some(Value::String(x)) => x.clone(),
                Some(_) => return Err(err("NF-REC-001", "slot 值必须是字符串", "$.input.value")),
                None => return Err(err("NF-REC-001", "slot.set/slot.edit 需要 value", "$.input.value")),
            };
            let exposure = if is_sensitive(&slot) { "redacted" } else { "public" };
            if exposure == "redacted" {
                let dg = sha256_hex(value.as_bytes());
                let red = json!({"seq": seq, "field": slot, "reason": "secret", "exposure": "redacted"});
                Ok((json!({"slot": slot, "value_digest": dg}), "redacted".into(), REDACTED_PREVIEW.into(), Some(slot), Some(red)))
            } else {
                Ok((json!({"slot": slot, "value": value}), "public".into(), preview_of(&Value::String(value)), Some(slot), None))
            }
        }
        "param.set" => {
            for k in &keys {
                if !["param", "value"].contains(&k.as_str()) {
                    return Err(err(
                        "NF-REC-002",
                        "input 含不在白名单的字段（param.set 只收 param/value；不接受 command/script/eval/value_digest）",
                        "$.input",
                    ));
                }
            }
            let param = match obj.get("param").and_then(Value::as_str) {
                Some(x) if valid_param_name(x) => x.to_string(),
                _ => return Err(err("NF-REC-001", "param.set 需要合法 param 名", "$.input.param")),
            };
            let value = match obj.get("value") {
                Some(v) => v.clone(),
                None => return Err(err("NF-REC-001", "param.set 需要 value", "$.input.value")),
            };
            let exposure = if is_sensitive(&param) { "redacted" } else { "public" };
            if exposure == "redacted" {
                let cv = canonical_bytes(&value)?;
                let dg = sha256_hex(&cv);
                let red = json!({"seq": seq, "field": param, "reason": "secret", "exposure": "redacted"});
                Ok((json!({"param": param, "value_digest": dg}), "redacted".into(), REDACTED_PREVIEW.into(), Some(param), Some(red)))
            } else {
                let pv = preview_of(&value);
                Ok((json!({"param": param, "value": value}), "public".into(), pv, Some(param), None))
            }
        }
        "assemble" => {
            if !keys.is_empty() {
                return Err(err("NF-REC-002", "assemble 的 input 必须是空对象", "$.input"));
            }
            Ok((json!({}), "public".into(), String::new(), None, None))
        }
        "export" => {
            for k in &keys {
                if k.as_str() != "format" {
                    return Err(err("NF-REC-002", "export 的 input 只收 format", "$.input"));
                }
            }
            let format = match obj.get("format").and_then(Value::as_str) {
                Some(x) if x == "md" || x == "json" => x.to_string(),
                _ => return Err(err("NF-REC-001", "export 需要 format=md|json", "$.input.format")),
            };
            Ok((json!({"format": format}), "public".into(), String::new(), None, None))
        }
        other => Err(err("NF-REC-002", format!("动作不在白名单：{other}"), "$.action")),
    }
}

fn default_label(action: &str, input: &Value) -> String {
    match action {
        "slot.set" => format!("设置槽位「{}」", s(input, "slot")),
        "slot.edit" => format!("修改槽位「{}」", s(input, "slot")),
        "param.set" => format!("设置参数「{}」", s(input, "param")),
        "assemble" => "装配当前文档".to_string(),
        "export" => format!("导出 {}", s(input, "format")),
        _ => "录制步骤".to_string(),
    }
}

fn target_for(draft: &Value, action: &str, input: &Value) -> String {
    let rec_id = s(draft, "id");
    let order_ref = draft.pointer("/source/order_ref").filter(|x| x.is_object());
    let (prefix, frag) = match order_ref {
        Some(o) => (
            format!("nf://order/{}@{}", s(o, "order_id"), o.get("revision").and_then(Value::as_i64).unwrap_or(1)),
            "",
        ),
        None => (format!("nf://recording/{rec_id}"), ""),
    };
    match action {
        "slot.set" | "slot.edit" => format!("{prefix}/slot/{}", s(input, "slot")),
        "param.set" => {
            if order_ref.is_some() { format!("{prefix}#param/{}", s(input, "param")) }
            else { format!("{prefix}/param/{}", s(input, "param")) }
        }
        "assemble" => {
            if order_ref.is_some() { format!("{prefix}#assemble") } else { format!("{prefix}/assemble") }
        }
        "export" => {
            if order_ref.is_some() { format!("{prefix}#export/{}", s(input, "format")) }
            else { format!("{prefix}/export/{}", s(input, "format")) }
        }
        _ => format!("{prefix}{frag}"),
    }
}

// ---------------------------------------------------------------- 完整性校验（check）

#[derive(Clone)]
struct Issue {
    code: String,
    path: String,
    seq: Option<i64>,
    message: String,
    fix: String,
    expected: String,
    actual: String,
}

impl Issue {
    fn new(code: &str, path: impl Into<String>, message: impl Into<String>, fix: impl Into<String>) -> Self {
        Issue {
            code: code.to_string(),
            path: path.into(),
            seq: None,
            message: message.into(),
            fix: fix.into(),
            expected: String::new(),
            actual: String::new(),
        }
    }
    fn seq(mut self, seq: i64) -> Self {
        self.seq = Some(seq);
        self
    }
    fn expected(mut self, e: impl Into<String>, a: impl Into<String>) -> Self {
        self.expected = e.into();
        self.actual = a.into();
        self
    }
    fn to_json(&self) -> Value {
        let mut m = Map::new();
        m.insert("code".into(), json!(self.code));
        m.insert("path".into(), json!(self.path));
        if let Some(x) = self.seq {
            m.insert("seq".into(), json!(x));
        }
        m.insert("message".into(), json!(self.message));
        m.insert("fix".into(), json!(self.fix));
        Value::Object(m)
    }
}

struct CheckOutcome {
    issues: Vec<Issue>,
    chain_ok: bool,
    deps_ok: bool,
    digest_ok: bool,
    base_ok: bool,
    deps: Vec<Value>,
}

fn validate_step_semantics(_draft: &Value, i: usize, step: &Value, redactions: &[Value]) -> Vec<Issue> {
    let mut out: Vec<Issue> = Vec::new();
    let seq = step.get("seq").and_then(Value::as_i64).unwrap_or((i + 1) as i64);
    let base_path = format!("$.steps[{i}]");
    let action = s(step, "action");
    let exposure = s(step, "exposure");
    let input = step.get("input").cloned().unwrap_or(json!({}));
    let obj = input.as_object().cloned().unwrap_or_default();
    let keys: Vec<&String> = obj.keys().collect();
    let preview = s(step, "preview");
    match action {
        "slot.set" | "slot.edit" => {
            for k in &keys {
                if !["slot", "value", "value_digest"].contains(&k.as_str()) {
                    out.push(Issue::new("NF-REC-002", format!("{base_path}.input"), "input 含不在白名单的字段（slot 动作只收 slot/value/value_digest）", "只保留白名单字段").seq(seq));
                }
            }
            let slot = s(&input, "slot");
            if !valid_slot_name(slot) {
                out.push(Issue::new("NF-REC-001", format!("{base_path}.input.slot"), "slot 名不合法", "用小写字母开头的 [a-z0-9_-]{0,63}").seq(seq));
            }
            let has_value = obj.contains_key("value");
            let has_digest = obj.contains_key("value_digest");
            match exposure {
                "public" => {
                    if !has_value || has_digest {
                        out.push(Issue::new("NF-REC-008", format!("{base_path}.input"), "exposure=public 的步骤必须且只能带 value（不得带 value_digest）", "重新录制该步；敏感字段必须 redacted").seq(seq));
                    }
                    if has_value && !obj.get("value").map(Value::is_string).unwrap_or(false) {
                        out.push(Issue::new("NF-REC-002", format!("{base_path}.input.value"), "slot 值必须是字符串", "改为字符串").seq(seq));
                    }
                }
                "redacted" => {
                    if has_value || !has_digest {
                        out.push(Issue::new("NF-REC-008", format!("{base_path}.input"), "exposure=redacted 的步骤不得带 value 明文，且必须有 value_digest", "删去 value，只保留 value_digest").seq(seq));
                    }
                    if preview != REDACTED_PREVIEW {
                        out.push(Issue::new("NF-REC-008", format!("{base_path}.preview"), "redacted 步骤的 preview 必须是 [redacted]（不得含原文）", "把 preview 置为 [redacted]").seq(seq));
                    }
                }
                "skipped" => {
                    if has_value || has_digest {
                        out.push(Issue::new("NF-REC-008", format!("{base_path}.input"), "exposure=skipped 的步骤不得带 value/value_digest", "只保留字段名").seq(seq));
                    }
                    if preview != SKIPPED_PREVIEW {
                        out.push(Issue::new("NF-REC-008", format!("{base_path}.preview"), "skipped 步骤的 preview 必须是 [skipped]", "把 preview 置为 [skipped]").seq(seq));
                    }
                }
                _ => {}
            }
            if is_sensitive(slot) && exposure == "public" {
                out.push(Issue::new("NF-REC-008", format!("{base_path}.exposure"), format!("敏感字段名「{slot}」不得以 public 记录"), "敏感字段只记 redacted/skipped + value_digest").seq(seq));
            }
            if exposure != "public" {
                let exists = redactions.iter().any(|r| {
                    r.get("seq").and_then(Value::as_i64) == Some(seq)
                        && s(r, "field") == slot
                        && s(r, "exposure") == exposure
                });
                if !exists {
                    out.push(Issue::new("NF-REC-008", format!("{base_path}.exposure"), "redacted/skipped 步骤缺 redactions 登记", "在 redactions[] 记 {seq, field, reason:secret, exposure}").seq(seq));
                }
            }
        }
        "param.set" => {
            for k in &keys {
                if !["param", "value", "value_digest"].contains(&k.as_str()) {
                    out.push(Issue::new("NF-REC-002", format!("{base_path}.input"), "input 含不在白名单的字段（param.set 只收 param/value/value_digest）", "只保留白名单字段").seq(seq));
                }
            }
            let param = s(&input, "param");
            if !valid_param_name(param) {
                out.push(Issue::new("NF-REC-001", format!("{base_path}.input.param"), "param 名不合法", "用小写字母开头的 [a-z0-9_.-]{0,63}").seq(seq));
            }
            let has_value = obj.contains_key("value");
            let has_digest = obj.contains_key("value_digest");
            match exposure {
                "public" => {
                    if !has_value || has_digest {
                        out.push(Issue::new("NF-REC-008", format!("{base_path}.input"), "exposure=public 的步骤必须且只能带 value", "重新录制该步；敏感字段必须 redacted").seq(seq));
                    }
                }
                "redacted" => {
                    if has_value || !has_digest {
                        out.push(Issue::new("NF-REC-008", format!("{base_path}.input"), "exposure=redacted 的步骤不得带 value 明文，且必须有 value_digest", "删去 value，只保留 value_digest").seq(seq));
                    }
                    if preview != REDACTED_PREVIEW {
                        out.push(Issue::new("NF-REC-008", format!("{base_path}.preview"), "redacted 步骤的 preview 必须是 [redacted]", "把 preview 置为 [redacted]").seq(seq));
                    }
                }
                "skipped" => {
                    if has_value || has_digest {
                        out.push(Issue::new("NF-REC-008", format!("{base_path}.input"), "exposure=skipped 的步骤不得带 value/value_digest", "只保留字段名").seq(seq));
                    }
                    if preview != SKIPPED_PREVIEW {
                        out.push(Issue::new("NF-REC-008", format!("{base_path}.preview"), "skipped 步骤的 preview 必须是 [skipped]", "把 preview 置为 [skipped]").seq(seq));
                    }
                }
                _ => {}
            }
            if is_sensitive(param) && exposure == "public" {
                out.push(Issue::new("NF-REC-008", format!("{base_path}.exposure"), format!("敏感字段名「{param}」不得以 public 记录"), "敏感字段只记 redacted/skipped + value_digest").seq(seq));
            }
            if exposure != "public" {
                let exists = redactions.iter().any(|r| {
                    r.get("seq").and_then(Value::as_i64) == Some(seq)
                        && s(r, "field") == param
                        && s(r, "exposure") == exposure
                });
                if !exists {
                    out.push(Issue::new("NF-REC-008", format!("{base_path}.exposure"), "redacted/skipped 步骤缺 redactions 登记", "在 redactions[] 记 {seq, field, reason:secret, exposure}").seq(seq));
                }
            }
        }
        "assemble" => {
            if !keys.is_empty() {
                out.push(Issue::new("NF-REC-002", format!("{base_path}.input"), "assemble 的 input 必须是空对象", "不要把命令/脚本/输入放进 assemble 步骤").seq(seq));
            }
            if exposure != "public" {
                out.push(Issue::new("NF-REC-008", format!("{base_path}.exposure"), "assemble 步骤 exposure 必须是 public", "无输入的动作固定 public").seq(seq));
            }
        }
        "export" => {
            let ok_keys = keys.len() == 1 && keys[0].as_str() == "format";
            if !ok_keys {
                out.push(Issue::new("NF-REC-002", format!("{base_path}.input"), "export 的 input 只收 format", "input={\"format\":\"md\"|\"json\"}").seq(seq));
            }
            let fmt = s(&input, "format");
            if fmt != "md" && fmt != "json" {
                out.push(Issue::new("NF-REC-001", format!("{base_path}.input.format"), "export format 只支持 md|json", "用 md 或 json").seq(seq));
            }
            if exposure != "public" {
                out.push(Issue::new("NF-REC-008", format!("{base_path}.exposure"), "export 步骤 exposure 必须是 public", "无输入的动作固定 public").seq(seq));
            }
        }
        _ => {
            out.push(Issue::new("NF-REC-002", format!("{base_path}.action"), format!("动作不在白名单：{action}"), "只允许 slot.set/slot.edit/param.set/assemble/export").seq(seq));
        }
    }
    out
}

fn check_internal(draft: &Value) -> Result<CheckOutcome, CoreError> {
    let steps = draft["steps"].as_array().cloned().unwrap_or_default();
    let redactions = draft["redactions"].as_array().cloned().unwrap_or_default();
    let mut issues: Vec<Issue> = Vec::new();
    let mut chain_ok = true;
    let mut deps_ok = true;
    let mut digest_ok = true;
    let mut base_ok = true;
    let mut deps: Vec<Value> = Vec::new();

    let computed = compute_recording_digest(draft)?;
    if computed != s(draft, "recording_digest") {
        digest_ok = false;
        issues.push(
            Issue::new("NF-REC-005", "$.recording_digest", "recording_digest 复算不符：草案被手改/未重算摘要", "重新录制，或从原始草案恢复；手改不能经 check 洗白")
                .expected(s(draft, "recording_digest"), computed),
        );
    }
    let base_actual = state_digest(&draft["source"]["base_snapshot"])?;
    let base_stored = s(&draft["source"], "base_state_digest").to_string();
    if base_actual != base_stored {
        base_ok = false;
        issues.push(
            Issue::new("NF-REC-006", "$.source.base_state_digest", "base_state_digest 与 base_snapshot 复算不一致（基准快照被改/换基准）", "恢复原 base_snapshot；或重新录制（不能用换基准后的快照回放成功）")
                .expected(base_stored.clone(), base_actual.clone()),
        );
    }

    // chain: seq / id / prev / entry_digest
    let mut prev_dg: Value = Value::Null;
    for (i, st) in steps.iter().enumerate() {
        let want_seq = (i + 1) as i64;
        let want_id = format!("rst_{:03}", want_seq);
        if st.get("seq").and_then(Value::as_i64) != Some(want_seq) {
            chain_ok = false;
            issues.push(
                Issue::new("NF-REC-005", format!("$.steps[{i}].seq"), format!("seq 不连续：期望 {want_seq}"), "按 1..N 连续编号（删除保留 removed 记录，不重排留洞）")
                    .seq(want_seq)
                    .expected(want_seq.to_string(), st.get("seq").cloned().unwrap_or(Value::Null).to_string()),
            );
        }
        if s(st, "id") != want_id {
            chain_ok = false;
            issues.push(
                Issue::new("NF-REC-005", format!("$.steps[{i}].id"), format!("id 与 seq 不对应：期望 {want_id}"), "id 必须是 rst_<seq 3 位>")
                    .seq(want_seq)
                    .expected(want_id, s(st, "id")),
            );
        }
        if st.get("prev") != Some(&prev_dg) {
            chain_ok = false;
            issues.push(
                Issue::new("NF-REC-005", format!("$.steps[{i}].prev"), format!("第 {want_seq} 步 prev 未接上一步 entry_digest（乱序/删改链）"), "恢复原步骤或其 entry_digest；用 decide 删改会重链")
                    .seq(want_seq)
                    .expected(prev_dg.to_string(), st.get("prev").cloned().unwrap_or(Value::Null).to_string()),
            );
        }
        let stored_entry = s(st, "entry_digest").to_string();
        let actual_entry = step_entry_digest(st)?;
        if stored_entry != actual_entry {
            chain_ok = false;
            issues.push(
                Issue::new("NF-REC-005", format!("$.steps[{i}].entry_digest"), format!("第 {want_seq} 步 entry_digest 与步骤内容不符（篡改/手改未重算）"), "恢复原步骤内容，或用 decide 编辑（会重算链与 recording_digest）")
                    .seq(want_seq)
                    .expected(stored_entry, actual_entry),
            );
        }
        prev_dg = st.get("entry_digest").cloned().unwrap_or(Value::Null);
        let sem = validate_step_semantics(draft, i, st, &redactions);
        if !sem.is_empty() {
            issues.extend(sem);
        }
    }
    // redactions 审计
    for (ri, r) in redactions.iter().enumerate() {
        let rseq = r.get("seq").and_then(Value::as_i64).unwrap_or(-1);
        let ok_seq = rseq == 0 || (rseq >= 1 && (rseq as usize) <= steps.len());
        if !ok_seq {
            issues.push(Issue::new("NF-REC-008", format!("$.redactions[{ri}].seq"), "redaction.seq 超出步骤范围", "seq 只能是 0（基准）或 1..N").seq(rseq.max(0)));
            continue;
        }
        if s(r, "reason") != "secret" {
            issues.push(Issue::new("NF-REC-008", format!("$.redactions[{ri}].reason"), "redaction.reason 必须是 secret", "改 reason 或删掉该登记").seq(rseq.max(0)));
        }
        if rseq == 0 {
            continue;
        }
        let st = &steps[(rseq - 1) as usize];
        let input = st.get("input").cloned().unwrap_or(json!({}));
        let field = if s(st, "action") == "param.set" { s(&input, "param") } else { s(&input, "slot") };
        if s(r, "field") != field || s(r, "exposure") != s(st, "exposure") {
            issues.push(Issue::new("NF-REC-008", format!("$.redactions[{ri}]"), "redaction 与对应步骤的字段/exposure 不一致", "按步骤的字段名与 exposure 登记").seq(rseq));
        }
    }
    // 静态依赖：slot.edit 需要已有槽位；export 需要前序 kept assemble
    let base = &draft["source"]["base_snapshot"];
    let mut present: BTreeSet<String> = base
        .get("slots")
        .and_then(Value::as_object)
        .map(|m| m.keys().cloned().collect())
        .unwrap_or_default();
    let mut has_asm = base.get("assembly").map(Value::is_object).unwrap_or(false);
    let mut removed_slot: BTreeMap<String, i64> = BTreeMap::new();
    let mut removed_asm: Option<i64> = None;
    for (i, st) in steps.iter().enumerate() {
        let seq = (i + 1) as i64;
        let action = s(st, "action");
        let status = s(st, "status");
        let input = st.get("input").cloned().unwrap_or(json!({}));
        if status == "removed" {
            if action == "slot.set" || action == "slot.edit" {
                removed_slot.insert(s(&input, "slot").to_string(), seq);
            }
            if action == "assemble" {
                removed_asm = Some(seq);
            }
            continue;
        }
        match action {
            "slot.set" => {
                present.insert(s(&input, "slot").to_string());
            }
            "slot.edit" => {
                let slot = s(&input, "slot");
                if !present.contains(slot) {
                    deps_ok = false;
                    let needs = removed_slot.get(slot).copied();
                    deps.push(json!({"seq": seq, "needs_seq": needs.map(|x| json!(x)).unwrap_or(Value::Null), "what": format!("slot {slot}")}));
                    issues.push(
                        Issue::new("NF-REC-007", format!("$.steps[{i}]"), format!("第 {seq} 步 slot.edit 缺少前序槽位「{slot}」：既不在基础快照，也没有 kept 的 slot.set 产生它"), match needs { Some(n) => format!("恢复第 {n} 步（产生槽位「{slot}」），或改用 slot.set 新建"), None => "先加一步 slot.set 新建该槽位，或改用 slot.set".to_string() })
                            .seq(seq),
                    );
                }
            }
            "assemble" => has_asm = true,
            "export" => {
                if !has_asm {
                    deps_ok = false;
                    deps.push(json!({"seq": seq, "needs_seq": removed_asm.map(|x| json!(x)).unwrap_or(Value::Null), "what": "assembly"}));
                    issues.push(
                        Issue::new("NF-REC-007", format!("$.steps[{i}]"), format!("第 {seq} 步 export 缺少前序 kept 的 assemble 产生的装配结果"), match removed_asm { Some(n) => format!("恢复第 {n} 步 assemble，或在 export 前补一步 assemble"), None => "在 export 前补一步 assemble".to_string() })
                            .seq(seq),
                    );
                }
            }
            _ => {}
        }
    }
    Ok(CheckOutcome { issues, chain_ok, deps_ok, digest_ok, base_ok, deps })
}

fn report_from_outcome(draft: &Value, out: &CheckOutcome) -> Value {
    let steps = draft["steps"].as_array().cloned().unwrap_or_default();
    let total = steps.len() as i64;
    let mut kept = 0i64;
    let mut edited = 0i64;
    let mut removed = 0i64;
    let mut redacted = 0i64;
    for st in &steps {
        match s(st, "status") {
            "removed" => removed += 1,
            _ => kept += 1,
        }
        if s(st, "status") == "edited" {
            edited += 1;
        }
        if s(st, "exposure") != "public" {
            redacted += 1;
        }
    }
    let ok = out.issues.is_empty() && out.chain_ok && out.deps_ok && out.digest_ok && out.base_ok;
    let verdict = if !out.base_ok || !out.digest_ok {
        "stale"
    } else if ok {
        "verified"
    } else {
        "blocked"
    };
    let mut issue_rows: Vec<Issue> = out.issues.clone();
    issue_rows.sort_by_key(|i| (i.seq.is_none(), i.seq.unwrap_or(0)));
    let issue_json: Vec<Value> = issue_rows.iter().map(|i| i.to_json()).collect();
    json!({
        "schema": "nf-recipe-recording-check/1",
        "recording_id": s(draft, "id"),
        "recording_digest": s(draft, "recording_digest"),
        "state": s(draft, "state"),
        "ok": ok,
        "verdict": verdict,
        "chain_ok": out.chain_ok,
        "dependencies_ok": out.deps_ok,
        "digest_ok": out.digest_ok,
        "base_ok": out.base_ok,
        "summary": {"steps": total, "kept": kept, "edited": edited, "removed": removed, "redacted": redacted},
        "issues": issue_json,
        "dependencies": out.deps.clone()
    })
}

// ---------------------------------------------------------------- 回放（干净 base_snapshot 逐步对账）

/// 逐步回放前的前置依赖检查（优先于 before_digest 比较，给出 NF-REC-007 而不是笼统的摘要不一致）。
fn dependency_error(state: &Value, action: &str, input: &Value) -> Option<(String, String)> {
    match action {
        "export" => {
            if state.get("assembly").map(Value::is_object).unwrap_or(false) {
                None
            } else {
                Some((
                    "缺少前序 kept 的 assemble 产生的装配结果（export 无法执行）".to_string(),
                    "恢复被删除/改写的 assemble 步骤，或在 export 前补一步 assemble；再 recompile/replay".to_string(),
                ))
            }
        }
        "slot.edit" => {
            let slot = s(input, "slot");
            if state.get("slots").and_then(Value::as_object).map(|m| m.contains_key(slot)).unwrap_or(false) {
                None
            } else {
                Some((
                    format!("slot.edit 的槽位「{slot}」在回放当前状态不存在（缺前序 slot.set 产生的槽位）"),
                    "恢复产生该槽位的步骤，或改用 slot.set 新建；再 recompile/replay".to_string(),
                ))
            }
        }
        _ => None,
    }
}

fn run_replay(draft: &Value) -> Result<(Value, Option<Value>), CoreError> {
    let steps = draft["steps"].as_array().cloned().unwrap_or_default();
    let base = draft["source"]["base_snapshot"].clone();
    let base_actual = state_digest(&base)?;
    let base_stored = s(&draft["source"], "base_state_digest").to_string();
    let kept: Vec<&Value> = steps.iter().filter(|x| s(x, "status") != "removed").collect();
    let removed = steps.len() - kept.len();
    let kept_count = kept.len();
    let expected_final = kept
        .last()
        .map(|x| s(x, "after_digest").to_string())
        .unwrap_or_else(|| base_stored.clone());
    let chk = check_internal(draft)?;
    let mut issues_for_gate: Vec<&Issue> = Vec::new();
    for i in &chk.issues {
        if i.code == "NF-REC-005" || i.code == "NF-REC-006" {
            issues_for_gate.push(i);
        }
    }
    // 指步号优先：有 seq 的链问题先于整体 recording_digest 复算失败（后者没有 seq）；
    // 都没有 seq 时，基准不符（NF-REC-006，换基准）优先于整体摘要复算（NF-REC-005）。
    issues_for_gate.sort_by_key(|i| (i.seq.is_none(), if i.code == "NF-REC-006" { 0 } else { 1 }, i.seq.unwrap_or(0)));
    let mut out_steps: Vec<Value> = Vec::new();
    let mut failure: Option<Value> = None;
    let mut matched = 0i64;
    let mut mismatched = 0i64;
    let mut final_digest: Option<String> = None;
    let mut final_state: Option<Value> = None;

    if let Some(first) = issues_for_gate.first() {
        failure = Some(json!({
            "seq": first.seq.unwrap_or(0),
            "code": first.code,
            "message": first.message,
            "fix": first.fix,
            "expected": first.expected,
            "actual": first.actual
        }));
    } else {
        let mut state = base.clone();
        for st in &kept {
            let seq = st.get("seq").and_then(Value::as_i64).unwrap_or(0);
            let action = s(st, "action");
            let input = st.get("input").cloned().unwrap_or(json!({}));
            let expected_before = s(st, "before_digest").to_string();
            let expected_after = s(st, "after_digest").to_string();
            let actual_before = state_digest(&state)?;
            let mut row = json!({
                "seq": seq, "id": s(st, "id"), "action": action, "status": "mismatch", "match": false,
                "expected_before": expected_before, "actual_before": actual_before,
                "expected_after": expected_after, "actual_after": Value::Null
            });
            if let Some((msg, fix)) = dependency_error(&state, action, &input) {
                row["status"] = json!("dependency_missing");
                failure = Some(json!({
                    "seq": seq, "code": "NF-REC-007",
                    "message": format!("第 {seq} 步（{action}）无法执行：{msg}"),
                    "fix": fix, "expected": expected_after, "actual": ""
                }));
                mismatched += 1;
                out_steps.push(row);
                break;
            }
            if expected_before != actual_before {
                failure = Some(json!({
                    "seq": seq, "code": "NF-REC-011",
                    "message": format!("第 {seq} 步（{action}）期望的进入状态与回放实际不一致（前序步骤被删/改，或基准不同）"),
                    "fix": "若刚编辑/删除过前序步骤，运行 nf record recompile 按当前步骤重算期望再回放；否则恢复步骤/基准后重放",
                    "expected": expected_before, "actual": actual_before
                }));
                mismatched += 1;
                out_steps.push(row);
                break;
            }
            if let Err(e) = apply_action(&mut state, action, &input) {
                row["status"] = json!("dependency_missing");
                failure = Some(json!({
                    "seq": seq, "code": e.code,
                    "message": format!("第 {seq} 步（{action}）无法执行：{}", e.message),
                    "fix": e.fix, "expected": expected_after, "actual": ""
                }));
                mismatched += 1;
                out_steps.push(row);
                break;
            }
            let actual_after = state_digest(&state)?;
            if expected_after != actual_after {
                row["status"] = json!("mismatch");
                row["match"] = json!(false);
                row["actual_after"] = json!(actual_after);
                failure = Some(json!({
                    "seq": seq, "code": "NF-REC-011",
                    "message": format!("第 {seq} 步（{action}）回放后的状态摘要与记录期望不一致"),
                    "fix": "若刚编辑/删除过该步或前序步骤，运行 nf record recompile 按当前步骤重算期望再回放；否则把该步编辑回原值/恢复步骤，或重新录制",
                    "expected": expected_after, "actual": actual_after
                }));
                mismatched += 1;
                out_steps.push(row);
                break;
            }
            row["status"] = json!("match");
            row["match"] = json!(true);
            row["actual_after"] = json!(actual_after);
            out_steps.push(row);
            matched += 1;
        }
        if failure.is_none() {
            let final_dg = state_digest(&state)?;
            if final_dg != expected_final {
                let seq = kept.last().and_then(|x| x.get("seq")).and_then(Value::as_i64).unwrap_or(0);
                failure = Some(json!({
                    "seq": seq, "code": "NF-REC-011",
                    "message": "回放最终状态摘要与记录的最终期望不一致",
                    "fix": "重新 replay 核对；仍不一致则重新录制",
                    "expected": expected_final, "actual": final_dg
                }));
                mismatched += 1;
            } else if let Some(first) = chk.issues.first() {
                failure = Some(json!({
                    "seq": first.seq.unwrap_or(0), "code": first.code,
                    "message": first.message, "fix": first.fix,
                    "expected": first.expected, "actual": first.actual
                }));
            } else {
                final_digest = Some(final_dg);
                final_state = Some(state);
            }
        }
    }
    let ok = failure.is_none();
    if ok && final_digest.is_none() {
        final_digest = Some(state_digest(&base)?);
        final_state = Some(base.clone());
    }
    let mut report = json!({
        "schema": "nf-recipe-recording-replay/1",
        "recording_id": s(draft, "id"),
        "ok": ok,
        "fresh_root": true,
        "base_digest": base_actual,
        "final_digest": final_digest.clone().map(Value::String).unwrap_or(Value::Null),
        "expected_final_digest": expected_final,
        "steps": out_steps,
        "summary": {
            "total": steps.len(),
            "kept": kept_count,
            "matched": matched,
            "mismatched": mismatched,
            "removed": removed
        },
        "failure": failure.clone().unwrap_or(Value::Null),
        "replay_digest": ""
    });
    let dg = digest_value(&report)?;
    report["replay_digest"] = json!(dg);
    Ok((report, if ok { final_state } else { None }))
}

// ---------------------------------------------------------------- 文件读写（root/recordings）

fn recordings_dir(root: &str) -> PathBuf {
    PathBuf::from(root.replace('\\', "/")).join("recordings")
}

fn draft_path(root: &str, recording_id: &str) -> PathBuf {
    recordings_dir(root).join(format!("{recording_id}.json"))
}

fn active_path(root: &str) -> PathBuf {
    recordings_dir(root).join("active.json")
}

fn read_active(root: &str) -> Option<String> {
    let raw = fs::read(active_path(root)).ok()?;
    let v: Value = serde_json::from_slice(&raw).ok()?;
    let id = v.get("recording_id").and_then(Value::as_str).unwrap_or("").to_string();
    if valid_rec_id(&id) { Some(id) } else { None }
}

fn set_active(root: &str, recording_id: &str) -> Result<(), CoreError> {
    let dir = recordings_dir(root);
    fs::create_dir_all(&dir).map_err(|e| err("NF-REC-010", format!("创建 recordings 目录失败：{e}"), "$.root"))?;
    let bytes = canonical_bytes(&json!({"schema": "nf-recording-active/1", "recording_id": recording_id}))?;
    let p = active_path(root);
    let tmp = p.with_file_name(format!(".rectmp-active-{}", std::process::id()));
    fs::write(&tmp, &bytes).map_err(|e| err("NF-REC-010", format!("写 active 失败：{e}"), "$.root"))?;
    fs::rename(&tmp, &p).map_err(|e| err("NF-REC-010", format!("写 active 失败：{e}"), "$.root"))?;
    Ok(())
}

fn clear_active(root: &str, recording_id: &str) -> Result<(), CoreError> {
    if read_active(root).as_deref() == Some(recording_id) {
        let p = active_path(root);
        if p.exists() {
            fs::remove_file(&p).map_err(|e| err("NF-REC-010", format!("清 active 失败：{e}"), "$.root"))?;
        }
    }
    Ok(())
}

fn validate_draft_schema(draft: &Value) -> Result<(), CoreError> {
    if let Some(first) = validate(REC_SCHEMA, draft).first() {
        return Err(err(
            "NF-REC-012",
            format!("草案未过 nf-recipe-recording/1：{} @ {}", first.message, first.path),
            first.path.clone(),
        ));
    }
    Ok(())
}

fn load_draft(root: &str, recording_id: &str) -> Result<Value, CoreError> {
    if !valid_rec_id(recording_id) {
        return Err(err("NF-REC-014", format!("recording_id 不合法：{recording_id}（应为 rec_<16hex>）"), "$.recording_id"));
    }
    let p = draft_path(root, recording_id);
    let bytes = fs::read(&p).map_err(|e| err("NF-REC-014", format!("录制草案不存在或不可读：{recording_id}（{e}）"), "$.recording_id"))?;
    let v: Value = serde_json::from_slice(&bytes).map_err(|e| err("NF-REC-014", format!("录制草案不是合法 JSON：{recording_id}（{e}）"), "$.recording_id"))?;
    validate_draft_schema(&v)?;
    Ok(v)
}

fn write_draft(root: &str, draft: &Value) -> Result<(), CoreError> {
    validate_draft_schema(draft)?;
    let dir = recordings_dir(root);
    fs::create_dir_all(&dir).map_err(|e| err("NF-REC-010", format!("创建 recordings 目录失败：{e}"), "$.root"))?;
    let bytes = canonical_bytes(draft)?;
    let target = draft_path(root, s(draft, "id"));
    let tmp = target.with_file_name(format!(".rectmp-{}-{}", std::process::id(), s(draft, "id")));
    fs::write(&tmp, &bytes).map_err(|e| err("NF-REC-010", format!("写草案临时文件失败：{e}"), "$.root"))?;
    fs::rename(&tmp, &target).map_err(|e| err("NF-REC-010", format!("写草案失败：{e}"), "$.root"))?;
    Ok(())
}

fn require_chain_ok(draft: &Value) -> Result<(), CoreError> {
    let out = check_internal(draft)?;
    if let Some(first) = out.issues.iter().find(|i| i.code == "NF-REC-005" || i.code == "NF-REC-006") {
        return Err(CoreError::new(&first.code)
            .with_message(format!("{}（{}）", first.message, first.path))
            .at(first.path.clone())
            .with_fix(first.fix.clone()));
    }
    Ok(())
}

fn resolve_draft(req: &Value) -> Result<Value, CoreError> {
    if let Some(d) = req.get("draft").filter(|x| x.is_object()) {
        let d = d.clone();
        validate_draft_schema(&d)?;
        Ok(d)
    } else {
        let root = req_string(req, "root")?;
        let id = req_string(req, "recording_id")?;
        load_draft(&root, &id)
    }
}

// ---------------------------------------------------------------- ops

pub fn recording_start(req: &Value) -> OpOutcome {
    let root = req_string(req, "root")?;
    let at = req_string(req, "at")?;
    if let Some(active) = read_active(&root) {
        if let Ok(d) = load_draft(&root, &active) {
            if s(&d, "state") == "recording" {
                return Err(err(
                    "NF-REC-003",
                    format!("已有进行中的录制 {active}；先 stop 或 cancel 再开始新的录制"),
                    "$.root",
                ));
            }
        }
    }
    let mut recipe_ref: Value = Value::Null;
    let mut parameter_schema: Value = Value::Null;
    let mut title = match req.get("title").and_then(Value::as_str) {
        Some(t) if !t.trim().is_empty() => trunc_chars(t.trim(), 200),
        _ => String::new(),
    };
    if let Some(recipe) = req.get("recipe").filter(|x| x.is_object()) {
        if let Some(first) = validate("nf-recipe", recipe).first() {
            return Err(err("NF-REC-001", format!("recipe 未过 nf-recipe/1：{} @ {}", first.message, first.path), "$.recipe"));
        }
        let dg = digest_value(recipe)?;
        recipe_ref = json!({"id": s(recipe, "id"), "version": s(recipe, "version"), "digest": dg});
        if let Some(ps) = recipe.get("parameter_schema").filter(|x| x.is_object()) {
            parameter_schema = ps.clone();
        }
        if title.is_empty() {
            let rt = s(recipe, "title");
            if !rt.is_empty() {
                title = trunc_chars(rt, 200);
            }
        }
    }
    let mut order_ref: Value = Value::Null;
    if let Some(order) = req.get("order").filter(|x| x.is_object()) {
        if let Some(first) = validate("nf-production-order", order).first() {
            return Err(err("NF-REC-001", format!("order 未过 nf-production-order/1：{} @ {}", first.message, first.path), "$.order"));
        }
        let dg = digest_value(order)?;
        order_ref = json!({
            "order_id": s(order, "id"),
            "revision": order.get("revision").cloned().unwrap_or(json!(1)),
            "canonical_digest": dg
        });
    } else if let Some(or) = req.get("order_ref").filter(|x| x.is_object()) {
        let oid = s(or, "order_id");
        if !oid.starts_with("po_") || or.get("revision").and_then(Value::as_i64).unwrap_or(0) < 1 || !is_hex64(s(or, "canonical_digest")) {
            return Err(err("NF-REC-001", "order_ref 不合法（需要 order_id/revision/canonical_digest）", "$.order_ref"));
        }
        order_ref = or.clone();
    }
    if title.is_empty() {
        title = "录制做法".to_string();
    }
    let mut redactions: Vec<Value> = Vec::new();
    let mut slots = Map::new();
    if let Some(m) = req.get("slots").and_then(Value::as_object) {
        for (k, v) in m {
            if !valid_slot_name(k) {
                return Err(err("NF-REC-001", format!("槽位名不合法：{k}"), "$.slots"));
            }
            let txt = match v.as_str() {
                Some(x) => x,
                None => return Err(err("NF-REC-001", "初始槽位值必须是字符串", format!("$.slots.{k}"))),
            };
            if is_sensitive(k) {
                let dg = sha256_hex(txt.as_bytes());
                slots.insert(k.clone(), json!(sentinel(&dg)));
                redactions.push(json!({"seq": 0, "field": k, "reason": "secret", "exposure": "redacted"}));
            } else {
                slots.insert(k.clone(), v.clone());
            }
        }
    } else if req.get("slots").map(|v| !v.is_null()).unwrap_or(false) {
        return Err(err("NF-REC-001", "slots 必须是 {slot: text} object", "$.slots"));
    }
    let mut parameters = Map::new();
    if let Some(m) = req.get("parameters").and_then(Value::as_object) {
        for (k, v) in m {
            if !valid_param_name(k) {
                return Err(err("NF-REC-001", format!("参数名不合法：{k}"), "$.parameters"));
            }
            if is_sensitive(k) {
                let cv = canonical_bytes(v)?;
                let dg = sha256_hex(&cv);
                parameters.insert(k.clone(), json!(sentinel(&dg)));
                redactions.push(json!({"seq": 0, "field": k, "reason": "secret", "exposure": "redacted"}));
            } else {
                parameters.insert(k.clone(), v.clone());
            }
        }
    } else if req.get("parameters").map(|v| !v.is_null()).unwrap_or(false) {
        return Err(err("NF-REC-001", "parameters 必须是 object", "$.parameters"));
    }
    let snapshot = json!({
        "schema": STATE_SCHEMA_VALUE,
        "title": title,
        "recipe_ref": recipe_ref,
        "parameter_schema": parameter_schema,
        "slots": Value::Object(slots),
        "parameters": Value::Object(parameters),
        "assembly": Value::Null,
        "exports": []
    });
    let base_digest = state_digest(&snapshot)?;
    let nonce = req.get("nonce").and_then(Value::as_str).unwrap_or("0").to_string();
    let seed = digest_value(&json!({
        "schema": "nf-recipe-recording-id/1",
        "base_state_digest": base_digest,
        "at": at,
        "nonce": nonce
    }))?;
    let id = format!("rec_{}", &seed[..16]);
    let mut draft = json!({
        "schema": "nf-recipe-recording/1",
        "id": id,
        "state": "recording",
        "title": title,
        "actor": actor_from(req),
        "started_at": at,
        "stopped_at": Value::Null,
        "source": {
            "order_ref": order_ref,
            "recipe_ref": recipe_ref,
            "base_state_digest": base_digest,
            "base_snapshot": snapshot
        },
        "steps": [],
        "redactions": redactions,
        "replay": Value::Null,
        "recipe": Value::Null,
        "recording_digest": ""
    });
    let dg = compute_recording_digest(&draft)?;
    draft["recording_digest"] = json!(dg);
    if let Some(first) = validate(REC_SCHEMA, &draft).first() {
        return Err(err("NF-REC-012", format!("recording-start 输出未过 nf-recipe-recording/1：{} @ {}", first.message, first.path), "$"));
    }
    write_draft(&root, &draft)?;
    set_active(&root, s(&draft, "id"))?;
    Ok((0, draft))
}

pub fn recording_step(req: &Value) -> OpOutcome {
    let root = req_string(req, "root")?;
    let id = req_string(req, "recording_id")?;
    let mut draft = load_draft(&root, &id)?;
    if s(&draft, "state") != "recording" {
        return Err(err("NF-REC-003", format!("state={} 不允许追加步骤（先 start 新的录制；stop 后冻结）", s(&draft, "state")), "$.state"));
    }
    require_chain_ok(&draft)?;
    let action = req.get("action").and_then(Value::as_str).unwrap_or("");
    if !ACTIONS.contains(&action) {
        return Err(err(
            "NF-REC-002",
            format!("动作不在白名单：{action:?}（只允许 slot.set/slot.edit/param.set/assemble/export；不接受任意 command/script/eval）"),
            "$.action",
        ));
    }
    let raw_input = req.get("input").cloned().unwrap_or(json!({}));
    if !raw_input.is_object() {
        return Err(err("NF-REC-001", "input 必须是 JSON object", "$.input"));
    }
    let mut steps = draft["steps"].as_array().cloned().unwrap_or_default();
    let seq = steps.len() as i64 + 1;
    let mut redactions = draft["redactions"].as_array().cloned().unwrap_or_default();
    let (input, exposure, mut preview, _field, redaction) = prepare_step_input(action, &raw_input, seq)?;
    // 当前状态：从 base_snapshot 重放已录步骤（全部 kept）
    let mut state = draft["source"]["base_snapshot"].clone();
    for st in &steps {
        apply_action(&mut state, s(st, "action"), &st["input"])?;
    }
    let before = state_digest(&state)?;
    apply_action(&mut state, action, &input)?;
    let after = state_digest(&state)?;
    if action == "assemble" {
        let asm = state.get("assembly").cloned().unwrap_or(json!({}));
        let n = state.get("slots").and_then(Value::as_object).map(|m| m.len()).unwrap_or(0);
        preview = format!("装配 {n} 个槽位 → markdown_digest {}", &s(&asm, "markdown_digest")[..s(&asm, "markdown_digest").len().min(12)]);
    } else if action == "export" {
        if let Some(last) = state.get("exports").and_then(Value::as_array).and_then(|a| a.last()) {
            preview = format!("导出 {} · {} bytes · sha256 {}", s(last, "name"), last.get("bytes").cloned().unwrap_or(json!(0)), &s(last, "sha256")[..s(last, "sha256").len().min(12)]);
        }
    }
    let label_in = req.get("label").and_then(Value::as_str).unwrap_or("");
    let label = if label_in.trim().is_empty() {
        default_label(action, &input)
    } else {
        trunc_chars(label_in.trim(), 120)
    };
    let target = target_for(&draft, action, &input);
    let prev = steps.last().map(|x| x.get("entry_digest").cloned().unwrap_or(Value::Null)).unwrap_or(Value::Null);
    let mut step = json!({
        "seq": seq,
        "id": format!("rst_{:03}", seq),
        "prev": prev,
        "action": action,
        "label": label,
        "target": target,
        "input": input,
        "exposure": exposure,
        "preview": preview,
        "before_digest": before,
        "after_digest": after,
        "status": "kept",
        "original": Value::Null,
        "entry_digest": ""
    });
    let entry = step_entry_digest(&step)?;
    step["entry_digest"] = json!(entry);
    if let Some(r) = redaction {
        redactions.push(r);
    }
    steps.push(step);
    draft["steps"] = Value::Array(steps);
    draft["redactions"] = Value::Array(redactions);
    let dg = compute_recording_digest(&draft)?;
    draft["recording_digest"] = json!(dg);
    write_draft(&root, &draft)?;
    Ok((0, draft))
}

pub fn recording_stop(req: &Value) -> OpOutcome {
    let root = req_string(req, "root")?;
    let id = req_string(req, "recording_id")?;
    let mut draft = load_draft(&root, &id)?;
    if s(&draft, "state") != "recording" {
        return Err(err("NF-REC-003", format!("state={} 不允许 stop（只有 recording 可停止）", s(&draft, "state")), "$.state"));
    }
    require_chain_ok(&draft)?;
    let at = opt_string(req, "at")?;
    draft["state"] = json!("stopped");
    draft["stopped_at"] = match at {
        Some(x) if !x.trim().is_empty() => json!(x),
        _ => Value::Null,
    };
    let dg = compute_recording_digest(&draft)?;
    draft["recording_digest"] = json!(dg);
    write_draft(&root, &draft)?;
    clear_active(&root, &id)?;
    Ok((0, draft))
}

pub fn recording_cancel(req: &Value) -> OpOutcome {
    let root = req_string(req, "root")?;
    let id = req_string(req, "recording_id")?;
    let mut draft = load_draft(&root, &id)?;
    if draft.get("recipe").map(Value::is_object).unwrap_or(false) {
        return Err(err("NF-REC-003", "已保存的做法不可 cancel（如需新做法请重新录制）", "$.state"));
    }
    if s(&draft, "state") == "rejected" {
        return Ok((0, draft));
    }
    draft["state"] = json!("rejected");
    draft["replay"] = Value::Null;
    let dg = compute_recording_digest(&draft)?;
    draft["recording_digest"] = json!(dg);
    write_draft(&root, &draft)?;
    clear_active(&root, &id)?;
    Ok((0, draft))
}

fn req_i64(req: &Value, key: &str) -> Result<i64, CoreError> {
    req.get(key)
        .and_then(Value::as_i64)
        .ok_or_else(|| err("NF-REC-004", format!("请求缺整数 {key}"), format!("$.{key}")))
}

pub fn recording_decide(req: &Value) -> OpOutcome {
    let root = req_string(req, "root")?;
    let recording_id = req_string(req, "recording_id")?;
    let mut draft = load_draft(&root, &recording_id)?;
    require_chain_ok(&draft)?;
    if draft.get("recipe").map(Value::is_object).unwrap_or(false) {
        return Err(err("NF-REC-003", "已保存的做法不可再编辑/删除步骤（旧做法不可变；重新录制得到新做法）", "$.state"));
    }
    let state = s(&draft, "state").to_string();
    if state == "recording" {
        return Err(err("NF-REC-003", "录制中不可审阅编辑：先 nf record stop", "$.state"));
    }
    if state == "rejected" || state == "stale" {
        return Err(err("NF-REC-003", format!("state={state} 不允许编辑（先重新录制）"), "$.state"));
    }
    let seq = req_i64(req, "seq")?;
    let decision = req.get("action").and_then(Value::as_str).unwrap_or("");
    let mut steps = draft["steps"].as_array().cloned().unwrap_or_default();
    if seq < 1 || seq as usize > steps.len() {
        return Err(err("NF-REC-004", format!("步骤 seq={seq} 不存在（共 {} 步）", steps.len()), "$.seq"));
    }
    let idx = (seq - 1) as usize;
    let old = steps[idx].clone();
    let old_status = s(&old, "status").to_string();
    let mut redactions = draft["redactions"].as_array().cloned().unwrap_or_default();
    match decision {
        "remove" => {
            if old_status == "removed" {
                return Err(err("NF-REC-004", format!("第 {seq} 步已经是 removed"), "$.seq"));
            }
            steps[idx]["status"] = json!("removed");
        }
        "restore" => {
            if old_status != "removed" {
                return Err(err("NF-REC-004", format!("第 {seq} 步不是 removed，无需 restore"), "$.seq"));
            }
            let st = if old.get("original").map(Value::is_object).unwrap_or(false) { "edited" } else { "kept" };
            steps[idx]["status"] = json!(st);
        }
        "edit" => {
            if old_status == "removed" {
                return Err(err("NF-REC-004", format!("第 {seq} 步是 removed：先 restore 再编辑"), "$.seq"));
            }
            let action = s(&old, "action").to_string();
            let orig_step = old
                .get("original")
                .and_then(|o| o.get("step"))
                .cloned()
                .unwrap_or_else(|| old.clone());
            let mut new = old.clone();
            let mut touched = false;
            if let Some(l) = req.get("label") {
                let ls = l.as_str().ok_or_else(|| err("NF-REC-004", "label 必须是字符串", "$.label"))?;
                if ls.trim().is_empty() {
                    return Err(err("NF-REC-004", "label 不能为空", "$.label"));
                }
                new["label"] = json!(trunc_chars(ls.trim(), 120));
                touched = true;
            }
            if let Some(v) = req.get("value") {
                match action.as_str() {
                    "slot.set" | "slot.edit" => {
                        let slot = s(&old["input"], "slot").to_string();
                        if new["input"].get("slot").and_then(Value::as_str).is_none() {
                            new["input"] = json!({"slot": slot});
                        }
                        let txt = match v.as_str() {
                            Some(x) => x,
                            None => return Err(err("NF-REC-004", "slot 值必须是字符串", "$.value")),
                        };
                        if is_sensitive(&slot) {
                            let dg = sha256_hex(txt.as_bytes());
                            new["input"] = json!({"slot": slot, "value_digest": dg});
                            new["exposure"] = json!("redacted");
                            new["preview"] = json!(REDACTED_PREVIEW);
                            redactions.retain(|r| r.get("seq").and_then(Value::as_i64) != Some(seq));
                            redactions.push(json!({"seq": seq, "field": slot, "reason": "secret", "exposure": "redacted"}));
                        } else {
                            new["input"] = json!({"slot": slot, "value": txt});
                            new["exposure"] = json!("public");
                            new["preview"] = json!(preview_of(&Value::String(txt.to_string())));
                            redactions.retain(|r| r.get("seq").and_then(Value::as_i64) != Some(seq));
                        }
                    }
                    "param.set" => {
                        let param = s(&old["input"], "param").to_string();
                        if is_sensitive(&param) {
                            let cv = canonical_bytes(v)?;
                            let dg = sha256_hex(&cv);
                            new["input"] = json!({"param": param, "value_digest": dg});
                            new["exposure"] = json!("redacted");
                            new["preview"] = json!(REDACTED_PREVIEW);
                            redactions.retain(|r| r.get("seq").and_then(Value::as_i64) != Some(seq));
                            redactions.push(json!({"seq": seq, "field": param, "reason": "secret", "exposure": "redacted"}));
                        } else {
                            new["input"] = json!({"param": param, "value": v.clone()});
                            new["exposure"] = json!("public");
                            new["preview"] = json!(preview_of(v));
                            redactions.retain(|r| r.get("seq").and_then(Value::as_i64) != Some(seq));
                        }
                    }
                    _ => {
                        return Err(err("NF-REC-004", format!("第 {seq} 步是 {action}，没有可改的 value 字段（只可改 label）"), "$.value"));
                    }
                }
                touched = true;
            }
            if let Some(f) = req.get("format") {
                if action != "export" {
                    return Err(err("NF-REC-004", "只有 export 步骤可改 format", "$.format"));
                }
                let fs_ = match f.as_str() {
                    Some(x) if x == "md" || x == "json" => x,
                    _ => return Err(err("NF-REC-004", "format 只支持 md|json", "$.format")),
                };
                new["input"] = json!({"format": fs_});
                touched = true;
            }
            if !touched {
                return Err(err("NF-REC-004", "edit 需要至少一个可改字段（label/value/format）", "$"));
            }
            // diff vs 原始记录
            let mut diff: Vec<Value> = Vec::new();
            if orig_step.get("label") != new.get("label") {
                diff.push(json!({"path": "$.label", "from": orig_step.get("label").cloned().unwrap_or(Value::Null), "to": new.get("label").cloned().unwrap_or(Value::Null)}));
            }
            let oi = orig_step.get("input").and_then(Value::as_object).cloned().unwrap_or_default();
            let ni = new.get("input").and_then(Value::as_object).cloned().unwrap_or_default();
            let mut keys: BTreeSet<String> = BTreeSet::new();
            for k in oi.keys() {
                keys.insert(k.clone());
            }
            for k in ni.keys() {
                keys.insert(k.clone());
            }
            for k in keys {
                let a = oi.get(&k).cloned().unwrap_or(Value::Null);
                let b = ni.get(&k).cloned().unwrap_or(Value::Null);
                if a != b {
                    diff.push(json!({"path": format!("$.input.{k}"), "from": a, "to": b}));
                }
            }
            if diff.is_empty() {
                new["status"] = json!("kept");
                new["original"] = Value::Null;
            } else {
                new["status"] = json!("edited");
                new["original"] = json!({"step": orig_step, "diff": diff});
            }
            steps[idx] = new;
        }
        other => {
            return Err(err("NF-REC-004", format!("未知 decide action={other:?}（edit/remove/restore）"), "$.action"));
        }
    }
    relink_steps(&mut steps)?;
    draft["steps"] = Value::Array(steps);
    draft["redactions"] = Value::Array(redactions);
    draft["state"] = json!("stopped");
    draft["replay"] = Value::Null;
    let dg = compute_recording_digest(&draft)?;
    draft["recording_digest"] = json!(dg);
    write_draft(&root, &draft)?;
    Ok((0, draft))
}

pub fn recording_recompile(req: &Value) -> OpOutcome {
    let root = req_string(req, "root")?;
    let id = req_string(req, "recording_id")?;
    let mut draft = load_draft(&root, &id)?;
    require_chain_ok(&draft)?;
    if draft.get("recipe").map(Value::is_object).unwrap_or(false) {
        return Err(err("NF-REC-003", "已保存的做法不可 recompile（旧做法不可变）", "$.state"));
    }
    let state = s(&draft, "state").to_string();
    if state == "recording" || state == "rejected" {
        return Err(err("NF-REC-003", format!("state={state} 不允许 recompile（先 stop 并修正草案）"), "$.state"));
    }
    let base_actual = state_digest(&draft["source"]["base_snapshot"])?;
    if base_actual != s(&draft["source"], "base_state_digest") {
        return Err(err("NF-REC-006", "基准快照与 base_state_digest 不一致，不能按当前步骤重算期望（换基准/篡改）", "$.source.base_state_digest"));
    }
    let mut state_v = draft["source"]["base_snapshot"].clone();
    let mut steps = draft["steps"].as_array().cloned().unwrap_or_default();
    let mut _changed = 0i64;
    for (i, st) in steps.iter_mut().enumerate() {
        if s(st, "status") == "removed" {
            continue;
        }
        let seq = (i + 1) as i64;
        let action = s(st, "action").to_string();
        let input = st.get("input").cloned().unwrap_or(json!({}));
        let before = state_digest(&state_v)?;
        if let Err(mut e) = apply_action(&mut state_v, &action, &input) {
            e.message = format!("第 {seq} 步（{action}）无法按当前步骤重算：{}", e.message);
            return Err(e);
        }
        let after = state_digest(&state_v)?;
        if st.get("before_digest").and_then(Value::as_str) != Some(before.as_str())
            || st.get("after_digest").and_then(Value::as_str) != Some(after.as_str())
        {
            _changed += 1;
        }
        st["before_digest"] = json!(before);
        st["after_digest"] = json!(after);
    }
    relink_steps(&mut steps)?;
    draft["steps"] = Value::Array(steps);
    draft["state"] = json!("compiled");
    draft["replay"] = Value::Null;
    let dg = compute_recording_digest(&draft)?;
    draft["recording_digest"] = json!(dg);
    write_draft(&root, &draft)?;
    Ok((0, draft))
}

pub fn recording_check_op(req: &Value) -> OpOutcome {
    let draft = resolve_draft(req)?;
    let out = check_internal(&draft)?;
    let report = report_from_outcome(&draft, &out);
    if let Some(first) = validate(CHECK_SCHEMA, &report).first() {
        return Err(err("NF-REC-012", format!("check 报告未过 nf-recipe-recording-check/1：{} @ {}", first.message, first.path), "$"));
    }
    Ok((0, report))
}

pub fn recording_replay(req: &Value) -> OpOutcome {
    let draft = resolve_draft(req)?;
    let state = s(&draft, "state");
    if state == "recording" {
        return Err(err("NF-REC-003", "录制中不可回放：先 stop 冻结步骤", "$.state"));
    }
    if state == "rejected" {
        return Err(err("NF-REC-003", "state=rejected 的录制不可回放/保存", "$.state"));
    }
    let (report, _final_state) = run_replay(&draft)?;
    if let Some(first) = validate(REPLAY_SCHEMA, &report).first() {
        return Err(err("NF-REC-012", format!("replay 报告未过 nf-recipe-recording-replay/1：{} @ {}", first.message, first.path), "$"));
    }
    let ok = report.get("ok").and_then(Value::as_bool).unwrap_or(false);
    let fail_code = report.pointer("/failure/code").and_then(Value::as_str).unwrap_or("");
    let next_state = if ok {
        "replay_ok"
    } else if fail_code == "NF-REC-006" {
        "stale"
    } else {
        "replay_failed"
    };
    let mut updated = draft.clone();
    updated["replay"] = report.clone();
    updated["state"] = json!(next_state);
    let dg = compute_recording_digest(&updated)?;
    updated["recording_digest"] = json!(dg);
    if let Some(first) = validate(REC_SCHEMA, &updated).first() {
        return Err(err("NF-REC-012", format!("replay 后的草案未过 nf-recipe-recording/1：{} @ {}", first.message, first.path), "$"));
    }
    Ok((0, json!({"report": report, "draft": updated})))
}

pub fn recording_show(req: &Value) -> OpOutcome {
    let root = req_string(req, "root")?;
    let id = req_string(req, "recording_id")?;
    let draft = load_draft(&root, &id)?;
    Ok((0, draft))
}

fn path_of(root: &Path, rel: &str) -> PathBuf {
    root.join(rel.replace('/', std::path::MAIN_SEPARATOR_STR))
}

fn atomic_write_many(root: &Path, pending: &[(String, Vec<u8>)]) -> Result<(), CoreError> {
    let pid = std::process::id();
    let mut temps: Vec<(PathBuf, PathBuf)> = Vec::new();
    for (i, (rel, bytes)) in pending.iter().enumerate() {
        let target = path_of(root, rel);
        if let Some(parent) = target.parent() {
            fs::create_dir_all(parent).map_err(|e| err("NF-REC-010", format!("创建目录失败 {}：{e}", parent.display()), "$.root"))?;
        }
        let tmp = target.with_file_name(format!(".rectmp-{pid}-{i}"));
        if let Err(e) = fs::write(&tmp, bytes) {
            for (t, _) in &temps {
                let _ = fs::remove_file(t);
            }
            let _ = fs::remove_file(&tmp);
            return Err(err("NF-REC-010", format!("写临时文件失败 {}：{e}", tmp.display()), "$.root"));
        }
        temps.push((tmp, target));
    }
    let mut done: Vec<(PathBuf, Option<Vec<u8>>)> = Vec::new();
    for (tmp, target) in &temps {
        let prev = if target.exists() { Some(fs::read(target).unwrap_or_default()) } else { None };
        if let Err(e) = fs::rename(tmp, target) {
            for (t, _) in &temps {
                let _ = fs::remove_file(t);
            }
            for (t, p) in done.iter().rev() {
                match p {
                    Some(b) => {
                        let _ = fs::write(t, b);
                    }
                    None => {
                        let _ = fs::remove_file(t);
                    }
                }
            }
            return Err(err("NF-REC-010", format!("保存写盘失败，已回滚：{e}"), "$.root"));
        }
        done.push((target.clone(), prev));
    }
    Ok(())
}

/// 由 replay 通过的录制草案生成新 recipe/spec/graph（不写盘）。
fn build_artifacts(draft: &Value, final_state: &Value) -> Result<(Value, Value, Value, Value), CoreError> {
    let rec_id = s(draft, "id").to_string();
    let rec_dg = s(draft, "recording_digest").to_string();
    let seed = digest_value(&json!({
        "schema": "nf-recipe-recording-plan/1",
        "recording_id": rec_id,
        "recording_digest": rec_dg
    }))?;
    let s12 = &seed[..12];
    let rid = format!("rcp-rec-{s12}");
    let sid = format!("rec-spec-{s12}");
    let gid = format!("rec-graph-{s12}");
    let pid = format!("rec-pack-{s12}");
    let title = s(draft, "title").to_string();
    let slots_obj = final_state["slots"].as_object().cloned().unwrap_or_default();
    let mut names: Vec<String> = slots_obj.keys().cloned().collect();
    names.sort();
    let mut slot_ids: Vec<Value> = Vec::new();
    let mut spec_slots: Vec<Value> = Vec::new();
    for (i, name) in names.iter().enumerate() {
        let si = format!("SLT-{:02}", i + 1);
        slot_ids.push(json!(si));
        spec_slots.push(json!({
            "id": si,
            "name": name,
            "section": "SEC-01",
            "kind": "text",
            "required": true,
            "constraints": [],
            "examples": [],
            "acceptance": [],
            "budget": {"max_chars": 2000}
        }));
    }
    if slot_ids.is_empty() {
        slot_ids.push(json!("SLT-01"));
        spec_slots.push(json!({
            "id": "SLT-01", "name": "正文", "section": "SEC-01", "kind": "text",
            "required": true, "constraints": [], "examples": [], "acceptance": [],
            "budget": {"max_chars": 2000}
        }));
    }
    let spec = json!({
        "schema": "nf-md-spec/1",
        "id": sid,
        "title": format!("{title} · 录制规范"),
        "domain": "recording",
        "version": "0.1.0",
        "heading_level": 2,
        "sections": [{"id": "SEC-01", "title": "正文", "order": 1, "required": true, "slots": slot_ids.clone()}],
        "slots": spec_slots,
        "constraints": [],
        "acceptance": [],
        "references": []
    });
    let srep = crate::ops::spec::validate_spec(&spec);
    if srep.has_error() {
        return Err(err("NF-REC-010", "新 spec 未过 spec-validate", "$.recipe"));
    }
    let graph = json!({
        "schema": "nf-pipeline-graph/2",
        "id": gid,
        "version": "0.1.0",
        "title": format!("{title} · 录制骨架图"),
        "mode": "simple",
        "nodes": [{
            "id": "N01", "kind": "stage", "title": "录制回放骨架（slots）",
            "ports": {"in": slot_ids.clone(), "out": ["markdown"]}
        }],
        "edges": [],
        "weights": {"N01": 100},
        "params": {},
        "settings": {"required_stages": ["N01"]}
    });
    if let Some(first) = validate("nf-pipeline-graph-v2", &graph).first() {
        return Err(err("NF-REC-010", format!("新 graph 未过 nf-pipeline-graph/2：{} @ {}", first.message, first.path), "$.recipe"));
    }
    let spec_dg = digest_value(&spec)?;
    let graph_dg = digest_value(&graph)?;
    let tree = digest_value(&json!({
        "schema": "nf-recording-pack/1",
        "recording_id": rec_id,
        "recording_digest": rec_dg,
        "spec_digest": spec_dg,
        "graph_digest": graph_dg
    }))?;
    let derived_steps: Vec<Value> = draft["steps"]
        .as_array()
        .map(|a| {
            a.iter()
                .filter(|st| s(st, "status") != "removed")
                .map(|st| {
                    let label = s(st, "label");
                    json!({
                        "seq": st.get("seq").cloned().unwrap_or(json!(0)),
                        "id": s(st, "id"),
                        "action": s(st, "action"),
                        "label": label,
                        "status": if s(st, "status") == "edited" { "edited" } else { "kept" },
                        "after_digest": s(st, "after_digest")
                    })
                })
                .collect()
        })
        .unwrap_or_default();
    let mut derived = json!({
        "kind": "recipe-recording",
        "recording_id": rec_id,
        "recording_digest": rec_dg,
        "base_state_digest": s(&draft["source"], "base_state_digest"),
        "steps": derived_steps
    });
    if let Some(or) = draft.pointer("/source/order_ref").filter(|x| x.is_object()) {
        derived["order_ref"] = or.clone();
    }
    let mut pub_params = Map::new();
    if let Some(m) = final_state.get("parameters").and_then(Value::as_object) {
        for (k, v) in m {
            if is_sensitive(k) || is_sentinel(v) {
                continue;
            }
            pub_params.insert(k.clone(), v.clone());
        }
    }
    let mut recipe = json!({
        "schema": "nf-recipe/1",
        "id": rid,
        "version": "0.1.0",
        "title": format!("{title} · 录制做法"),
        "form": "other",
        "refs": {
            "pack": {"id": pid, "version": "0.1.0", "tree": tree},
            "graph": {"id": gid, "version": "0.1.0", "digest": graph_dg},
            "spec": {"id": sid, "version": "0.1.0", "digest": spec_dg}
        },
        "output_presets": ["md-recording"],
        "overrides": {"params": Value::Object(pub_params)},
        "derived_from": derived
    });
    if let Some(ps) = draft.pointer("/source/base_snapshot/parameter_schema").filter(|x| x.is_object()) {
        recipe["parameter_schema"] = ps.clone();
    }
    if let Some(first) = validate("nf-recipe", &recipe).first() {
        return Err(err("NF-REC-010", format!("新 recipe 未过 nf-recipe/1：{} @ {}", first.message, first.path), "$.recipe"));
    }
    Ok((recipe, spec, graph, derived))
}

pub fn recording_save(req: &Value) -> OpOutcome {
    let root = req_string(req, "root")?;
    let id = req_string(req, "recording_id")?;
    let draft = load_draft(&root, &id)?;
    if req.get("confirm").and_then(Value::as_bool) != Some(true) {
        return Err(err(
            "NF-REC-009",
            "save 需要显式 confirm（--confirm / params._meta.consent=true）才能写库；未确认不写任何文件",
            "$.confirm",
        ));
    }
    require_chain_ok(&draft)?;
    let root_path = PathBuf::from(root.replace('\\', "/"));
    if !root_path.is_dir() {
        return Err(err("NF-REC-010", format!("root 不存在或不是目录：{root}"), "$.root"));
    }
    // 重复 save：幂等
    if let Some(r) = draft.get("recipe").filter(|x| x.is_object()) {
        let rid = s(r, "id").to_string();
        let rpath = path_of(&root_path, &format!("recipes/{rid}.json"));
        let rbytes = fs::read(&rpath).map_err(|e| err("NF-REC-009", format!("草案记有 recipe={rid} 但库中缺文件：{e}"), "$.recipe"))?;
        let rdoc: Value = serde_json::from_slice(&rbytes).map_err(|e| err("NF-REC-009", format!("库中 recipe 不可读：{e}"), "$.recipe"))?;
        let rdg = digest_value(&rdoc)?;
        if s(r, "digest") != rdg {
            return Err(err("NF-REC-009", format!("草案记的 recipe.digest 与库中不一致：{rid}"), "$.recipe"));
        }
        let sref = rdoc.pointer("/refs/spec").cloned().unwrap_or(json!({}));
        let gref = rdoc.pointer("/refs/graph").cloned().unwrap_or(json!({}));
        let res = json!({
            "applied": true,
            "already_saved": true,
            "recording_id": id,
            "recording_digest": s(&draft, "recording_digest"),
            "recipe": {"id": rid, "version": s(&rdoc, "version"), "digest": rdg, "path": format!("recipes/{rid}.json")},
            "spec": {"id": s(&sref, "id"), "version": s(&sref, "version"), "digest": s(&sref, "digest"), "path": format!("specs/{}.json", s(&sref, "id"))},
            "graph": {"id": s(&gref, "id"), "version": s(&gref, "version"), "digest": s(&gref, "digest"), "path": format!("graphs/{}.json", s(&gref, "id"))},
            "derived_from": rdoc.get("derived_from").cloned().unwrap_or(Value::Null),
            "paths": [],
            "root": root,
            "draft": draft
        });
        return Ok((0, res));
    }
    if let Some(exp) = req.get("expect_digest").and_then(Value::as_str) {
        if !exp.is_empty() && exp != s(&draft, "recording_digest") {
            return Err(err("NF-REC-009", format!("expect_digest={exp} 与当前 recording_digest={} 不符（草案已改或未重新 replay）", s(&draft, "recording_digest")), "$.expect_digest"));
        }
    }
    if s(&draft, "state") != "replay_ok" || draft.get("replay").map(Value::is_null).unwrap_or(true) {
        return Err(err("NF-REC-009", format!("state={}：未通过回放（replay_ok）不得保存", s(&draft, "state")), "$.state"));
    }
    let (report, final_state) = run_replay(&draft)?;
    if report.get("ok").and_then(Value::as_bool) != Some(true) {
        let f = report.get("failure").cloned().unwrap_or(json!({}));
        return Err(err("NF-REC-009", format!("保存前重跑回放失败（seq={}）：{}", f.get("seq").cloned().unwrap_or(json!(0)), s(&f, "message")), "$.replay").with_fix("先 nf record replay 修到 replay_ok 再 save"));
    }
    let embedded = draft.get("replay").cloned().unwrap_or(Value::Null);
    if s(&embedded, "replay_digest") != s(&report, "replay_digest") {
        return Err(err("NF-REC-009", "嵌入的 replay 报告与当前重算不一致（草案改过但未重新 replay）", "$.replay"));
    }
    let final_state = final_state.ok_or_else(|| err("NF-REC-009", "回放通过但没有最终状态（内部不一致）", "$.replay"))?;
    let (recipe, spec, graph, derived) = build_artifacts(&draft, &final_state)?;
    let rid = s(&recipe, "id").to_string();
    let sid = s(&spec, "id").to_string();
    let gid = s(&graph, "id").to_string();
    let rdg = digest_value(&recipe)?;
    let sdg = digest_value(&spec)?;
    let gdg = digest_value(&graph)?;
    let mut updated = draft.clone();
    updated["recipe"] = json!({"id": rid, "version": "0.1.0", "digest": rdg});
    if let Some(first) = validate(REC_SCHEMA, &updated).first() {
        return Err(err("NF-REC-012", format!("save 后的草案未过 nf-recipe-recording/1：{} @ {}", first.message, first.path), "$"));
    }
    let mut files: Vec<(String, Vec<u8>)> = vec![
        (format!("recipes/{rid}.json"), canonical_bytes(&recipe)?),
        (format!("specs/{sid}.json"), canonical_bytes(&spec)?),
        (format!("graphs/{gid}.json"), canonical_bytes(&graph)?),
        (format!("recordings/{id}.json"), canonical_bytes(&updated)?),
    ];
    files.sort_by(|a, b| a.0.cmp(&b.0));
    let mut pending: Vec<(String, Vec<u8>)> = Vec::new();
    for (rel, bytes) in &files {
        let p = path_of(&root_path, rel);
        if p.exists() {
            if p.is_dir() {
                return Err(err("NF-REC-009", format!("目标路径是目录，拒绝覆盖：{rel}"), "$.root"));
            }
            let cur = fs::read(&p).map_err(|e| err("NF-REC-010", format!("读取已有文件失败 {rel}：{e}"), "$.root"))?;
            if &cur != bytes && rel != &format!("recordings/{id}.json") {
                return Err(err("NF-REC-009", format!("目标库已存在不同内容，拒绝覆盖：{rel}（重新录制得到新 recording）"), "$.root"));
            }
            if &cur == bytes {
                continue;
            }
        }
        pending.push((rel.clone(), bytes.clone()));
    }
    atomic_write_many(&root_path, &pending)?;
    let res = json!({
        "applied": true,
        "already_saved": false,
        "recording_id": id,
        "recording_digest": s(&draft, "recording_digest"),
        "recipe": {"id": rid, "version": "0.1.0", "digest": rdg, "path": format!("recipes/{rid}.json")},
        "spec": {"id": sid, "version": "0.1.0", "digest": sdg, "path": format!("specs/{sid}.json")},
        "graph": {"id": gid, "version": "0.1.0", "digest": gdg, "path": format!("graphs/{gid}.json")},
        "derived_from": derived,
        "paths": files.iter().map(|(p, _)| p.clone()).collect::<Vec<_>>(),
        "root": root,
        "draft": updated
    });
    Ok((0, res))
}

/// 供 CLI 与测试复算的辅助：从草案（已 replay_ok）算最终 state digest；只读，不写。
pub fn recording_state_digest_of_base(base: &Value) -> Result<String, CoreError> {
    state_digest(base)
}
