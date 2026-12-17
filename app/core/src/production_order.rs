//! nf-production-order/1 — V6-01 S1：跨域生产单的纯内存模型层。
//!
//! S1 只做三件事：JSON Schema 绑定、canonical digest、纯内存状态机；不写盘、不做 CLI/UI。
//!
//! 状态词只描述「意图/承诺」：`draft → released → closed → archived`。
//! `released → draft` 必须经 `revise`（revision + 1，parent_revision = 旧值）；旧 revision 的
//! 值由调用方保留（本层不覆盖调用方的旧 `Value`）。运行状态不在这里：它是 `nf-run/1` /
//! `nf-job/1`，生产单只持 `runs` 引用。

use crate::canonical::digest_value;
use crate::error::CoreError;
use crate::schema::{validate, SchemaIssue};
use serde_json::{json, Value};
use std::collections::BTreeSet;

pub const SCHEMA_NAME: &str = "nf-production-order";
pub const SCHEMA_VALUE: &str = "nf-production-order/1";

/// 只有 draft 可改的字段。其它字段（id/revision/state/runs/history/timestamps）由模型写。
pub const EDITABLE_FIELDS: &[&str] = &[
    "title",
    "intent",
    "inputs",
    "recipe",
    "parameters",
    "parameter_schema_digest",
    // V6-14 组合工作台来源链（只由工作台建单写入；draft 可随 --from 提供，不进 frozen_digest）
    "combo_workbench",
    "targets",
    "gates",
    "tags",
];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum State {
    Draft,
    Released,
    Closed,
    Archived,
}

impl State {
    pub fn as_str(self) -> &'static str {
        match self {
            State::Draft => "draft",
            State::Released => "released",
            State::Closed => "closed",
            State::Archived => "archived",
        }
    }

    pub fn parse(s: &str) -> Option<Self> {
        match s {
            "draft" => Some(State::Draft),
            "released" => Some(State::Released),
            "closed" => Some(State::Closed),
            "archived" => Some(State::Archived),
            _ => None,
        }
    }
}

pub fn state_of(order: &Value) -> Option<State> {
    order.get("state").and_then(Value::as_str).and_then(State::parse)
}

/// 结构层：只读 `app/schema/nf-production-order.schema.json`（嵌在 crate 内）。
pub fn validate_structure(order: &Value) -> Vec<SchemaIssue> {
    validate(SCHEMA_NAME, order)
}

fn issue(path: impl Into<String>, msg: impl Into<String>) -> SchemaIssue {
    SchemaIssue {
        path: path.into(),
        message: msg.into(),
    }
}

fn to_core_error(i: &SchemaIssue) -> CoreError {
    CoreError::new("NF-ORD-001")
        .with_message(format!("生产单不合法：{}（path={}）", i.message, i.path))
        .at(i.path.clone())
}

/// 冻结内容的规范视图：inputs / recipe / parameters / targets / gates。
/// 标题、时间、state、revision、history 都不在这个 digest 里。
fn frozen_content(order: &Value) -> Value {
    let inputs = order.get("inputs").cloned().unwrap_or_else(|| json!([]));
    let recipe = order.get("recipe").cloned().unwrap_or(Value::Null);
    let parameters = order.get("parameters").cloned().unwrap_or_else(|| json!({}));
    let targets = order.get("targets").cloned().unwrap_or_else(|| json!([]));
    let gates = order.get("gates").cloned().unwrap_or_else(|| json!([]));
    json!({
        "inputs": inputs,
        "recipe": recipe,
        "parameters": parameters,
        "targets": targets,
        "gates": gates
    })
}

/// release 时写进 `release_digest` 的那个 digest。
pub fn frozen_digest(order: &Value) -> Result<String, CoreError> {
    digest_value(&frozen_content(order))
}

/// 整个对象的规范 digest（对 key 顺序不敏感、拒绝 float：见 canonical 模块）。
pub fn canonical_digest(order: &Value) -> Result<String, CoreError> {
    digest_value(order)
}

/// 从 history 折叠出 state：只看状态事件，忽略 edited 等。
pub fn state_from_history(order: &Value) -> Option<State> {
    let events = order.get("history")?.as_array()?;
    let mut state = None;
    for e in events {
        let action = e.get("action").and_then(Value::as_str)?;
        match action {
            "created" | "revised" => state = Some(State::Draft),
            "released" => state = Some(State::Released),
            "closed" => state = Some(State::Closed),
            "archived" => state = Some(State::Archived),
            _ => {}
        }
    }
    state
}

/// schema + 模型不变量。返回空 = 可以进状态机。
pub fn check_invariants(order: &Value) -> Vec<SchemaIssue> {
    let mut issues = validate_structure(order);
    if !issues.is_empty() {
        return issues;
    }
    let Some(state) = state_of(order) else {
        return issues;
    };

    if let Some(inputs) = order.get("inputs").and_then(Value::as_array) {
        let mut seen: BTreeSet<&str> = BTreeSet::new();
        for (i, inp) in inputs.iter().enumerate() {
            let slot = inp.get("slot").and_then(Value::as_str).unwrap_or("");
            if !seen.insert(slot) {
                issues.push(issue(
                    format!("$.inputs[{i}].slot"),
                    format!("槽名重复：{slot:?}（槽名必须唯一）"),
                ));
            }
        }
    }

    let rev = order.get("revision").and_then(Value::as_i64).unwrap_or(1);
    let parent = order.get("parent_revision").and_then(Value::as_i64);
    if rev > 1 {
        if parent != Some(rev - 1) {
            issues.push(issue(
                "$.parent_revision",
                format!("revision>1 必须 parent_revision == revision-1（当前 revision={rev}）"),
            ));
        }
    } else if parent.is_some() {
        issues.push(issue("$.parent_revision", "revision==1 不应有 parent_revision"));
    }

    if let Some(runs) = order.get("runs").and_then(Value::as_array) {
        let mut dirs: BTreeSet<&str> = BTreeSet::new();
        for (i, r) in runs.iter().enumerate() {
            let rrev = r.get("revision").and_then(Value::as_i64).unwrap_or(0);
            if rrev > rev {
                issues.push(issue(
                    format!("$.runs[{i}].revision"),
                    format!("run revision {rrev} > 当前 revision {rev}"),
                ));
            }
            let dir = r.get("run_dir").and_then(Value::as_str).unwrap_or("");
            if !dirs.insert(dir) {
                issues.push(issue(
                    format!("$.runs[{i}].run_dir"),
                    "run_dir 重复（同一 run 不得占两条）",
                ));
            }
        }
    }

    if state == State::Released {
        let expected = frozen_digest(order).ok();
        let actual = order.get("release_digest").and_then(Value::as_str);
        if actual.is_none() || expected.as_deref() != actual {
            issues.push(issue(
                "$.release_digest",
                "released 的 release_digest 必须等于冻结内容（inputs/recipe/parameters/targets/gates）的 canonical digest",
            ));
        }
    }

    // V6-29：已选 delivery_form 的归档 digest/snapshot 一致性；旧单缺字段=显式 legacy（允许，不静默补默认）。
    issues.extend(crate::delivery_form::check_order_delivery_form(order));

    match state_from_history(order) {
        Some(folded) if folded == state => {}
        Some(folded) => issues.push(issue(
            "$.state",
            format!("state={} 与 history 折叠结果 {} 不一致", state.as_str(), folded.as_str()),
        )),
        None => issues.push(issue(
            "$.history",
            "history 没有状态事件（created/released/revised/closed/archived）",
        )),
    }

    if let Some(events) = order.get("history").and_then(Value::as_array) {
        let mut prev_rev = 0i64;
        for (i, e) in events.iter().enumerate() {
            let r = e.get("revision").and_then(Value::as_i64).unwrap_or(0);
            if r > rev {
                issues.push(issue(
                    format!("$.history[{i}].revision"),
                    format!("history revision {r} > 当前 revision {rev}"),
                ));
            }
            if r < prev_rev {
                issues.push(issue(
                    format!("$.history[{i}].revision"),
                    "history revision 不得下降",
                ));
            }
            prev_rev = r;
        }
        if let Some(last) = events
            .last()
            .and_then(|e| e.get("revision"))
            .and_then(Value::as_i64)
        {
            if last != rev {
                issues.push(issue(
                    "$.history",
                    format!("最后一条 history revision={last} 应等于当前 revision={rev}"),
                ));
            }
        }
    }
    issues
}

pub fn ensure_valid(order: &Value) -> Result<(), CoreError> {
    if let Some(i) = check_invariants(order).into_iter().next() {
        Err(to_core_error(&i))
    } else {
        Ok(())
    }
}

/// 新建 draft。所有字段走 schema；调用方给的 id / title / at 非法会返回 NF-ORD-001。
pub fn new_draft(id: &str, title: &str, at: &str) -> Result<Value, CoreError> {
    let doc = json!({
        "schema": SCHEMA_VALUE,
        "id": id,
        "revision": 1,
        "title": title,
        "state": "draft",
        "inputs": [],
        "recipe": null,
        "parameters": {},
        "targets": [],
        "gates": [],
        "runs": [],
        "tags": [],
        "release_digest": null,
        "created_at": at,
        "updated_at": at,
        "history": [{"at": at, "actor": "user", "action": "created", "detail": "", "revision": 1}]
    });
    ensure_valid(&doc)?;
    Ok(doc)
}

fn push_history(doc: &mut Value, at: &str, actor: &str, action: &str, detail: &str) {
    let revision = doc.get("revision").and_then(Value::as_i64).unwrap_or(1);
    if let Some(events) = doc.get_mut("history").and_then(Value::as_array_mut) {
        events.push(json!({
            "at": at,
            "actor": actor,
            "action": action,
            "detail": detail,
            "revision": revision
        }));
    }
}

fn state_error(state: State, action: &str) -> CoreError {
    CoreError::new("NF-ORD-002")
        .with_message(format!("state={} 不允许 {action}；先 release / revise / close", state.as_str()))
        .at("$.state")
}

/// 只有 draft 可改。released 后先 `revise` 产生新 revision（回 draft）再改。
pub fn edit_draft(
    mut doc: Value,
    patch: &Value,
    at: &str,
    actor: &str,
) -> Result<Value, CoreError> {
    ensure_valid(&doc)?;
    let state = state_of(&doc).unwrap();
    if state != State::Draft {
        return Err(CoreError::new("NF-ORD-002")
            .with_message(format!(
                "state={} 不允许直接改字段；released 后先 revise 产生新 revision",
                state.as_str()
            ))
            .at("$.state"));
    }
    let Some(obj) = patch.as_object() else {
        return Err(CoreError::new("NF-ORD-001")
            .with_message("edit_draft 的 patch 必须是 JSON object")
            .at("$"));
    };
    for k in obj.keys() {
        if !EDITABLE_FIELDS.contains(&k.as_str()) {
            return Err(CoreError::new("NF-ORD-001")
                .with_message(format!("字段不可直接改：{k}"))
                .at(format!("$.{k}")));
        }
    }
    let changed: Vec<&str> = obj.keys().map(String::as_str).collect();
    for (k, v) in obj {
        doc[k.as_str()] = v.clone();
    }
    doc["updated_at"] = json!(at);
    push_history(&mut doc, at, actor, "edited", &format!("fields: {}", changed.join(",")));
    ensure_valid(&doc)?;
    Ok(doc)
}

fn release_blockers(doc: &Value) -> Vec<String> {
    let mut blockers = Vec::new();
    if doc.get("recipe").map(Value::is_null).unwrap_or(true) {
        blockers.push("recipe 未锁（recipe 仍为 null）".to_string());
    }
    let has_required_target = doc
        .get("targets")
        .and_then(Value::as_array)
        .map(|a| {
            a.iter()
                .any(|t| t.get("required").and_then(Value::as_bool) == Some(true))
        })
        .unwrap_or(false);
    if !has_required_target {
        blockers.push("没有 required target".to_string());
    }
    match doc.get("inputs").and_then(Value::as_array) {
        Some(a) if !a.is_empty() => {
            for (i, inp) in a.iter().enumerate() {
                if inp.get("digest").map(Value::is_null).unwrap_or(true) {
                    let slot = inp.get("slot").and_then(Value::as_str).unwrap_or("");
                    blockers.push(format!("inputs[{i}]（slot={slot}）digest 为 null"));
                }
            }
        }
        _ => blockers.push("inputs 为空".to_string()),
    }
    blockers
}

/// draft → released：先跑释放前置检查；通过后把冻结内容的 digest 写进 release_digest。
pub fn release(mut doc: Value, at: &str, actor: &str) -> Result<Value, CoreError> {
    ensure_valid(&doc)?;
    let state = state_of(&doc).unwrap();
    if state != State::Draft {
        return Err(state_error(state, "release"));
    }
    let blockers = release_blockers(&doc);
    if !blockers.is_empty() {
        return Err(CoreError::new("NF-ORD-003")
            .with_message(format!("release 前置不满足：{}", blockers.join("；")))
            .at("$"));
    }
    let d = frozen_digest(&doc)?;
    let revision = doc.get("revision").and_then(Value::as_i64).unwrap_or(1);
    doc["state"] = json!("released");
    doc["release_digest"] = json!(d);
    doc["updated_at"] = json!(at);
    push_history(&mut doc, at, actor, "released", &format!("revision {revision}"));
    ensure_valid(&doc)?;
    Ok(doc)
}

/// released → draft（新 revision）：旧 revision 的值由调用方保留，这里不修改传入的旧值。
pub fn revise(
    mut doc: Value,
    expected_revision: Option<i64>,
    at: &str,
    actor: &str,
) -> Result<Value, CoreError> {
    ensure_valid(&doc)?;
    let state = state_of(&doc).unwrap();
    if state != State::Released {
        return Err(state_error(state, "revise"));
    }
    let old = doc.get("revision").and_then(Value::as_i64).unwrap_or(1);
    if let Some(exp) = expected_revision {
        if exp != old {
            return Err(CoreError::new("NF-ORD-004")
                .with_message(format!("expected revision={exp}，实际 revision={old}"))
                .at("$.revision"));
        }
    }
    let next = old + 1;
    doc["revision"] = json!(next);
    doc["parent_revision"] = json!(old);
    doc["state"] = json!("draft");
    doc["release_digest"] = Value::Null;
    doc["updated_at"] = json!(at);
    push_history(&mut doc, at, actor, "revised", &format!("revision {old} → {next}"));
    ensure_valid(&doc)?;
    Ok(doc)
}

/// released → closed（必须给显式 reason；交付结果接入后可作为第二来源）。
pub fn close(
    mut doc: Value,
    at: &str,
    actor: &str,
    reason: &str,
) -> Result<Value, CoreError> {
    ensure_valid(&doc)?;
    let state = state_of(&doc).unwrap();
    if state != State::Released {
        return Err(state_error(state, "close"));
    }
    if reason.trim().is_empty() {
        return Err(CoreError::new("NF-ORD-005")
            .with_message("close 需要非空 reason（或显式交付结果）")
            .at("$"));
    }
    doc["state"] = json!("closed");
    doc["updated_at"] = json!(at);
    push_history(&mut doc, at, actor, "closed", reason);
    ensure_valid(&doc)?;
    Ok(doc)
}

/// closed → archived；draft 可直接 archived（放弃草稿只用 archive，不删除）。
pub fn archive(mut doc: Value, at: &str, actor: &str) -> Result<Value, CoreError> {
    ensure_valid(&doc)?;
    let state = state_of(&doc).unwrap();
    if state != State::Closed && state != State::Draft {
        return Err(state_error(state, "archive"));
    }
    doc["state"] = json!("archived");
    doc["updated_at"] = json!(at);
    push_history(&mut doc, at, actor, "archived", "");
    ensure_valid(&doc)?;
    Ok(doc)
}

/// released 时登记一条 run 引用（append-only）。
/// `run_ref` 必须是 `{run_id, revision, run_dir}`，其中 revision 必须等于当前 order revision；
/// 同一 run_dir 只能出现一次。run 的实际状态不写到这里——读 run.json（nf-run/1）。
pub fn record_run(
    mut doc: Value,
    run_ref: &Value,
    at: &str,
    actor: &str,
) -> Result<Value, CoreError> {
    ensure_valid(&doc)?;
    let state = state_of(&doc).unwrap();
    if state != State::Released {
        return Err(state_error(state, "record run"));
    }
    let Some(obj) = run_ref.as_object() else {
        return Err(CoreError::new("NF-ORD-001")
            .with_message("run_ref 必须是 JSON object")
            .at("$.run_ref"));
    };
    let rev = doc.get("revision").and_then(Value::as_i64).unwrap_or(1);
    if obj.get("revision").and_then(Value::as_i64) != Some(rev) {
        return Err(CoreError::new("NF-ORD-001")
            .with_message(format!("run_ref.revision 必须等于当前 order revision={rev}"))
            .at("$.run_ref.revision"));
    }
    let run_dir = run_ref.get("run_dir").and_then(Value::as_str).unwrap_or("");
    if run_dir.is_empty() {
        return Err(CoreError::new("NF-ORD-001")
            .with_message("run_ref.run_dir 不能为空")
            .at("$.run_ref.run_dir"));
    }
    if let Some(runs) = doc.get("runs").and_then(Value::as_array) {
        if runs
            .iter()
            .any(|r| r.get("run_dir").and_then(Value::as_str) == Some(run_dir))
        {
            return Err(CoreError::new("NF-ORD-001")
                .with_message(format!("run_dir 已登记：{run_dir}"))
                .at("$.runs"));
        }
    }
    if let Some(runs) = doc.get_mut("runs").and_then(Value::as_array_mut) {
        runs.push(run_ref.clone());
    }
    doc["updated_at"] = json!(at);
    push_history(&mut doc, at, actor, "run_recorded", run_dir);
    ensure_valid(&doc)?;
    Ok(doc)
}

/// 派生 `next_action`：只计算、不落盘为第二真相。
pub fn next_action(order: &Value) -> &'static str {
    match state_of(order) {
        Some(State::Draft) => {
            let inputs = order.get("inputs").and_then(Value::as_array);
            if inputs.map(|a| a.is_empty()).unwrap_or(true) {
                return "bind_inputs";
            }
            if inputs
                .unwrap()
                .iter()
                .any(|i| i.get("digest").map(Value::is_null).unwrap_or(true))
            {
                return "fill_inputs";
            }
            if order.get("recipe").map(Value::is_null).unwrap_or(true) {
                return "bind_recipe";
            }
            let ready_target = order
                .get("targets")
                .and_then(Value::as_array)
                .map(|a| {
                    a.iter()
                        .any(|t| t.get("required").and_then(Value::as_bool) == Some(true))
                })
                .unwrap_or(false);
            if !ready_target {
                return "add_target";
            }
            "release"
        }
        Some(State::Released) => {
            let has_run = order
                .get("runs")
                .and_then(Value::as_array)
                .map(|a| !a.is_empty())
                .unwrap_or(false);
            if has_run { "inspect_runs" } else { "run" }
        }
        Some(State::Closed) => "archive",
        Some(State::Archived) => "none",
        None => "invalid",
    }
}

/// 派生读视图：`latest_run` = runs 的最后一项；`next_action` 按当前字段计算。
/// 这两个字段不写回存储对象，避免成为第二真相。
pub fn view(order: &Value) -> Value {
    let mut out = order.clone();
    if order.is_object() {
        let latest = order
            .get("runs")
            .and_then(Value::as_array)
            .and_then(|a| a.last())
            .cloned()
            .unwrap_or(Value::Null);
        out["lock_digest"] = latest.get("lock_digest").cloned().unwrap_or(Value::Null);
        out["input_lock_digest"] = latest.get("input_lock_digest").cloned().unwrap_or(Value::Null);
        out["latest_run"] = latest;
        out["next_action"] = json!(next_action(order));
    }
    out
}
