//! V6-45 槽位任务合同（nf-slot-task/1）：一个 AI 任务 = 给某个已声明槽位填一份可验收输出。
//!
//! - slot(form_id/unit_id/path/template_id) 必须解析到 V6-34 真实模板单元（path=units.<unit_id>）
//!   或 V6-30 真实 projection placement（<root>/projections/*.json，经 schema + projection_digest 校验）。
//! - input_refs / context_refs 带 digest；template/form/projection_graph/placement/file/runtime_variables
//!   会按当前真实对象核对 digest（陈旧→NF-STASK-014）。
//! - output_schema 是封闭 JSON Schema 子集（根 type=object + additionalProperties=false；关键字白名单；
//!   每个 object 节点闭合；未知 keyword fail-closed；无 $ref/$defs/oneOf/...；无 eval/脚本）。
//! - constraints（length_max/length_min/forbid_terms/require_terms/must_cite）与
//!   acceptance（non_empty/schema_required/contains/equals/cites_known_refs）都是数据白名单。
//! - 任务不含 model/provider（schema additionalProperties:false 拒绝）；task_digest 只覆盖合同字段
//!   （schema/title?/slot/input_refs/context_refs/output_schema/constraints/acceptance），
//!   id=st_<task_digest[:16]>；换模型不改任务。
//! - submission：slot-task-submit 只读判定 accepted/rejected；slot-task-accept 写门（confirm+reason）重算同一判定，
//!   无效→零写、exit 1、返回 rejected submission（issues path/fix）；有效→写 submission + acceptance（唯一入稿凭证）。
//! - submission_digest = sha256(canonical({schema,task_id,task_digest,output,status,issues,checks,model}))；
//!   submitted_at/id/output_digest 不进摘要；model 是 submission 独立元数据（不进 task_digest）。
//! - acceptance_digest = sha256(canonical({schema,task_id,task_digest,submission_id,submission_digest,slot,slot_digest,output_digest}))；
//!   accepted_at/by/reason/id 不进摘要；id=acc_<acceptance_digest[:16]>。
//! - 没有把 output 直接写进 order/source 的旁路：入稿 = slot-task-accept 写出的 acceptance 记录。

use crate::canonical::{canonical_string_allow_float, sha256_hex};
use crate::delivery_form;
use crate::error::{CoreError, OpOutcome};
use crate::form_templates;
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const TASK_SCHEMA_NAME: &str = "nf-slot-task";
pub const SUBMISSION_SCHEMA_NAME: &str = "nf-slot-task-submission";
pub const ACCEPTANCE_SCHEMA_NAME: &str = "nf-slot-task-acceptance";
pub const VALIDATE_SCHEMA_NAME: &str = "nf-slot-task-validate";
pub const SLOTS_SCHEMA_NAME: &str = "nf-slot-task-slots";
pub const LIST_SCHEMA_NAME: &str = "nf-slot-task-list";
pub const VERIFY_SCHEMA_NAME: &str = "nf-slot-task-verify";
pub const CHAIN_SCHEMA_NAME: &str = "nf-slot-task-chain";
pub const OPERATION_SCHEMA_NAME: &str = "nf-slot-task-operation";

pub const TASKS_DIR: &str = "slot-tasks";
pub const SUBMISSIONS_DIR: &str = "slot-task-submissions";
pub const ACCEPTANCES_DIR: &str = "slot-task-acceptances";
const PROJECTIONS_DIR: &str = "projections";
const TASK_DIGEST_FIELDS: [&str; 10] = ["schema", "title", "slot", "input_refs", "context_refs", "output_schema", "constraints", "acceptance", "constraint_packs", "provider_needs"];

fn err(code: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message)
}

fn err_at(code: &str, path: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message).at(path)
}

fn sv<'a>(v: &'a Value, k: &str) -> &'a str {
    v.get(k).and_then(Value::as_str).unwrap_or("")
}

fn issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "severity": "error", "path": path, "message": message.into(), "fix": fix.into()})
}

fn stage_issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>, stage: &str, rule_id: Option<&str>) -> Value {
    let mut v = issue(code, path, message, fix);
    if let Some(o) = v.as_object_mut() {
        o.insert("stage".to_string(), json!(stage));
        if let Some(r) = rule_id {
            o.insert("rule_id".to_string(), json!(r));
        }
    }
    v
}

/// canonical 摘要（键排序、紧凑、UTF-8 不转义；允许输出里的浮点数）。
fn dg(v: &Value) -> String {
    sha256_hex(canonical_string_allow_float(v).as_bytes())
}

fn now_iso() -> String {
    crate::runtime_variables::now_iso()
}

fn short_json(v: &Value) -> String {
    let s = canonical_string_allow_float(v);
    if s.chars().count() <= 80 {
        s
    } else {
        let t: String = s.chars().take(77).collect();
        format!("{t}...")
    }
}

fn self_check(name: &str, value: &Value) -> Result<(), CoreError> {
    if let Some(i) = validate(name, value).into_iter().next() {
        return Err(err_at("NF-STASK-034", &i.path, format!("{name} 回执/响应自检失败：{}", i.message)));
    }
    Ok(())
}

fn req_root_opt(req: &Value) -> Result<Option<PathBuf>, CoreError> {
    match req.get("root") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() {
                Err(err_at("NF-STASK-001", "$.root", "root 不能为空字符串"))
            } else {
                Ok(Some(PathBuf::from(t.replace('\\', "/"))))
            }
        }
        Some(_) => Err(err_at("NF-STASK-001", "$.root", "root 必须是 string")),
    }
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    match req_root_opt(req)? {
        Some(p) => Ok(p),
        None => Err(err_at("NF-STASK-001", "$.root", "缺必填字段 root（数据根）")),
    }
}

fn opt_str_field<'a>(req: &'a Value, key: &str) -> Result<Option<&'a str>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.as_str())),
        Some(_) => Err(err_at("NF-STASK-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

// ---------------------------------------------------------------- context: forms/templates/graphs

struct Ctx {
    root: Option<PathBuf>,
    forms: Value,
    templates: Value,
    graphs: Vec<Value>,
    graph_bad: Vec<Value>,
}

impl Ctx {
    fn build(root: Option<&Path>) -> Ctx {
        let freg = delivery_form::build_registry(root);
        let treg = form_templates::build_template_registry(root, &freg);
        let mut graphs: Vec<Value> = Vec::new();
        let mut graph_bad: Vec<Value> = Vec::new();
        if let Some(r) = root {
            let dir = r.join(PROJECTIONS_DIR);
            let mut names: Vec<String> = Vec::new();
            if dir.is_dir() {
                if let Ok(rd) = fs::read_dir(&dir) {
                    for e in rd.flatten() {
                        let p = e.path();
                        if p.is_file() {
                            if let Some(n) = p.file_name().and_then(|x| x.to_str()) {
                                if n.ends_with(".json") {
                                    names.push(n.to_string());
                                }
                            }
                        }
                    }
                }
            }
            names.sort();
            for name in names {
                let rel = format!("{PROJECTIONS_DIR}/{name}");
                let stem = name.trim_end_matches(".json").to_string();
                let raw = fs::read(dir.join(&name)).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok());
                let Some(g) = raw else {
                    graph_bad.push(json!({"id": Value::Null, "path": rel, "error": "不是合法 JSON"}));
                    continue;
                };
                let iv = validate("nf-projection-graph", &g);
                if let Some(i) = iv.first() {
                    graph_bad.push(json!({"id": g.get("id").cloned().unwrap_or(Value::Null), "path": rel,
                        "error": format!("projection graph schema 不合法：{}（path={}）", i.message, i.path)}));
                    continue;
                }
                if sv(&g, "id") != stem {
                    graph_bad.push(json!({"id": g.get("id").cloned().unwrap_or(Value::Null), "path": rel,
                        "error": format!("graph id 与文件名 {stem} 不符")}));
                    continue;
                }
                match crate::projection_graph::projection_digest_of(&g) {
                    Ok(d) if sv(&g, "projection_digest") == d => graphs.push(g),
                    Ok(d) => graph_bad.push(json!({"id": g.get("id").cloned().unwrap_or(Value::Null), "path": rel,
                        "error": format!("projection_digest 复算不符（复算 {d}，声明 {}）：被改/损坏，不作为槽位来源", sv(&g, "projection_digest"))})),
                    Err(e) => graph_bad.push(json!({"id": g.get("id").cloned().unwrap_or(Value::Null), "path": rel,
                        "error": format!("projection_digest 无法复算：{}", e.message)})),
                }
            }
        }
        Ctx { root: root.map(|p| p.to_path_buf()), forms: freg, templates: treg, graphs, graph_bad }
    }

    fn template(&self, id: &str) -> Option<&Value> {
        self.templates.get("templates").and_then(Value::as_array).and_then(|a| a.iter().find(|t| sv(t, "id") == id))
    }

    fn form(&self, id: &str) -> Option<&Value> {
        self.forms.get("forms").and_then(Value::as_array).and_then(|a| a.iter().find(|f| sv(f, "id") == id))
    }
}

/// 解析槽位：模板单元（path=units.<unit_id>）或真实 placement（<root>/projections/*.json 的 form/unit_id/path）。
fn resolve_slot(ctx: &Ctx, slot: &Value) -> Result<Value, Vec<Value>> {
    let sp = "$.slot";
    let form_id = sv(slot, "form_id");
    let unit_id = sv(slot, "unit_id");
    let path = sv(slot, "path");
    let template_id = sv(slot, "template_id");
    let Some(t) = ctx.template(template_id) else {
        return Err(vec![issue("NF-STASK-003", &format!("{sp}.template_id"),
            format!("槽位引用的模板 {template_id:?} 未注册（V6-34 builtin + 已装域包 templates 都没有）"),
            "用 nf slot-task slots --root D 列真实可解析槽位；不要手写不存在的 template_id")]);
    };
    let mut errs: Vec<Value> = Vec::new();
    if sv(t, "form_id") != form_id {
        errs.push(issue("NF-STASK-003", &format!("{sp}.form_id"),
            format!("slot.form_id={form_id:?} 与模板 {template_id} 的 form_id={:?} 不符", sv(t, "form_id")),
            "把 form_id 改成模板所属形态，或用该形态的模板"));
    }
    let tunits = t.get("units").and_then(Value::as_array).cloned().unwrap_or_default();
    let Some(tu) = tunits.iter().find(|u| sv(u, "unit_id") == unit_id) else {
        errs.push(issue("NF-STASK-003", &format!("{sp}.unit_id"),
            format!("unit_id={unit_id:?} 不在模板 {template_id} 的 units 中（可选：{}）",
                tunits.iter().map(|u| sv(u, "unit_id")).collect::<Vec<_>>().join(", ")),
            "选模板声明的 unit_id；用 nf form-template show 查看 units"));
        return Err(errs);
    };
    if !errs.is_empty() {
        return Err(errs);
    }
    let Some(f) = ctx.form(form_id) else {
        return Err(vec![issue("NF-STASK-003", &format!("{sp}.form_id"),
            format!("form_id={form_id:?} 未在 V6-29 交付形态注册表注册"),
            "用 nf form list 查看已注册形态")]);
    };
    let funits = f.get("units").and_then(Value::as_array).cloned().unwrap_or_default();
    if !funits.iter().any(|u| sv(u, "id") == unit_id) {
        return Err(vec![issue("NF-STASK-003", &format!("{sp}.unit_id"),
            format!("unit_id={unit_id:?} 不在形态 {form_id} 的 units 中"),
            "换该形态模板声明的 unit_id")]);
    }
    let template_digest = sv(t, "template_digest").to_string();
    let template_version = sv(t, "version").to_string();
    let form_digest = sv(f, "form_digest").to_string();
    let form_version = sv(f, "version").to_string();
    let unit_required = tu.get("required").and_then(Value::as_bool).unwrap_or(false);
    let unit_prompt = sv(tu, "prompt").to_string();
    let template_path = format!("units.{unit_id}");
    let mode: &str;
    let graph_id: Value;
    let placement_id: Value;
    if path == template_path {
        mode = "template_unit";
        graph_id = Value::Null;
        placement_id = Value::Null;
    } else {
        let mut found: Option<(String, String)> = None;
        for g in &ctx.graphs {
            let gid = sv(g, "id").to_string();
            if let Some(ps) = g.get("placements").and_then(Value::as_array) {
                for p in ps {
                    if sv(p, "form") == form_id && sv(p, "unit_id") == unit_id && sv(p, "path") == path {
                        found = Some((gid.clone(), sv(p, "id").to_string()));
                        break;
                    }
                }
            }
            if found.is_some() {
                break;
            }
        }
        match found {
            Some((g, p)) => {
                mode = "placement";
                graph_id = json!(g);
                placement_id = json!(p);
            }
            None => {
                errs.push(issue("NF-STASK-003", &format!("{sp}.path"),
                    format!("path={path:?} 不是模板 {template_id} 单元 {unit_id} 的声明路径 {template_path:?}，也不是 <root>/projections 下任何真实 placement 的 (form={form_id}, unit_id={unit_id}, path)"),
                    "用 nf slot-task slots --root D 列真实槽位；placement path 必须逐字匹配 projection graph 的 placement"));
                return Err(errs);
            }
        }
    }
    let identity = json!({
        "form_id": form_id, "unit_id": unit_id, "path": path, "template_id": template_id,
        "mode": mode, "template_digest": template_digest, "form_digest": form_digest,
        "graph_id": graph_id, "placement_id": placement_id
    });
    let slot_digest = dg(&identity);
    let res = json!({
        "mode": mode,
        "form_id": form_id, "unit_id": unit_id, "path": path, "template_id": template_id,
        "template_version": template_version, "template_digest": template_digest,
        "form_version": form_version, "form_digest": form_digest,
        "unit_required": unit_required, "unit_prompt": unit_prompt,
        "graph_id": graph_id, "placement_id": placement_id,
        "slot_digest": slot_digest
    });
    if let Some(i) = crate::schema::validate_def("nf-slot-task-validate", "slot_resolution", &res).into_iter().next() {
        return Err(vec![issue("NF-STASK-003", &i.path, format!("slot_resolution 自检失败：{}", i.message), "升级/修复核心")]);
    }
    Ok(res)
}

// ---------------------------------------------------------------- output_schema: closed JSON Schema subset

const OS_KEYWORDS: [&str; 17] = ["type", "properties", "required", "additionalProperties", "items", "minItems", "maxItems", "uniqueItems", "enum", "const", "minimum", "maximum", "minLength", "maxLength", "pattern", "minProperties", "maxProperties"];
const OS_TYPES: [&str; 7] = ["object", "array", "string", "integer", "number", "boolean", "null"];

fn os_issue(path: &str, message: impl Into<String>) -> Value {
    issue("NF-STASK-005", path, message, "按 output_schema 封闭子集修：根 type=object + additionalProperties=false；只用白名单关键字；每个 object 节点 additionalProperties=false；去掉 $ref/$defs/oneOf/anyOf/allOf/not/if/then/else/format/patternProperties 等")
}

fn type_matches(v: &Value, s: &str) -> bool {
    match s {
        "string" => v.is_string(),
        "integer" => v.is_i64() || v.is_u64(),
        "number" => v.is_number(),
        "boolean" => v.is_boolean(),
        "null" => v.is_null(),
        "array" => v.is_array(),
        "object" => v.is_object(),
        _ => false,
    }
}

fn type_matches_any(v: &Value, ty: &Value) -> bool {
    match ty {
        Value::String(s) => type_matches(v, s),
        Value::Array(a) => a.iter().any(|t| t.as_str().map(|s| type_matches(v, s)).unwrap_or(false)),
        _ => false,
    }
}

fn type_desc(ty: &Value) -> String {
    match ty {
        Value::String(s) => s.clone(),
        Value::Array(a) => a.iter().filter_map(Value::as_str).collect::<Vec<_>>().join("|"),
        _ => "?".to_string(),
    }
}

fn actual_type(v: &Value) -> &'static str {
    match v {
        Value::Null => "null",
        Value::Bool(_) => "boolean",
        Value::Number(n) => if n.is_f64() { "number" } else { "integer" },
        Value::String(_) => "string",
        Value::Array(_) => "array",
        Value::Object(_) => "object",
    }
}

fn os_types(schema: &Value) -> Option<Vec<String>> {
    match schema.get("type") {
        Some(Value::String(t)) => {
            if OS_TYPES.contains(&t.as_str()) {
                Some(vec![t.clone()])
            } else {
                None
            }
        }
        Some(Value::Array(a)) => {
            if a.is_empty() {
                return None;
            }
            let mut out: Vec<String> = Vec::new();
            for x in a {
                let ts = x.as_str()?;
                if !OS_TYPES.contains(&ts) {
                    return None;
                }
                if !out.iter().any(|y| y == ts) {
                    out.push(ts.to_string());
                }
            }
            Some(out)
        }
        _ => None,
    }
}

fn check_os_node(schema: &Value, path: &str, issues: &mut Vec<Value>, depth: usize, nodes: &mut usize) {
    *nodes += 1;
    if depth > 12 {
        issues.push(os_issue(path, "output_schema 嵌套超过 12 层（拒绝过深 schema）"));
        return;
    }
    if *nodes > 500 {
        if *nodes == 501 {
            issues.push(os_issue(path, "output_schema 节点数超过 500（拒绝过大 schema）"));
        }
        return;
    }
    let Some(obj) = schema.as_object() else {
        issues.push(os_issue(path, "output_schema 每个节点必须是 JSON object"));
        return;
    };
    for k in obj.keys() {
        if !OS_KEYWORDS.contains(&k.as_str()) && k != "description" && k != "title" {
            issues.push(os_issue(&format!("{path}.{k}"),
                format!("output_schema 不支持关键字 {k}（封闭子集 fail-closed，不静默忽略；$ref/$defs/oneOf/anyOf/allOf/not/if/then/else/format/patternProperties/$schema 等一律拒绝）")));
        }
    }
    if obj.contains_key("description") && !obj["description"].is_string() {
        issues.push(os_issue(&format!("{path}.description"), "description 必须是 string"));
    }
    if obj.contains_key("title") && !obj["title"].is_string() {
        issues.push(os_issue(&format!("{path}.title"), "title 必须是 string"));
    }
    let types = match os_types(schema) {
        Some(t) => t,
        None => {
            if schema.get("type").is_some() {
                issues.push(os_issue(&format!("{path}.type"), "type 非法：只能是 object/array/string/integer/number/boolean/null 或其非空数组"));
                return;
            }
            if !obj.contains_key("enum") && !obj.contains_key("const") {
                issues.push(os_issue(&format!("{path}.type"), "每个节点必须显式给合法 type（object/array/string/integer/number/boolean/null 或其非空数组），或只给 enum/const"));
                return;
            }
            Vec::new()
        }
    };
    let has_object = types.iter().any(|t| t == "object");
    let has_array = types.iter().any(|t| t == "array");
    let has_string = types.iter().any(|t| t == "string");
    let has_number = types.iter().any(|t| t == "number" || t == "integer");
    match obj.get("additionalProperties") {
        Some(Value::Bool(false)) => {
            if !has_object {
                issues.push(os_issue(&format!("{path}.additionalProperties"), "additionalProperties 只能用于 object 类型"));
            }
        }
        Some(Value::Bool(true)) => issues.push(os_issue(&format!("{path}.additionalProperties"), "additionalProperties 必须为 false（output_schema closed：未知字段拒绝）")),
        Some(_) => issues.push(os_issue(&format!("{path}.additionalProperties"), "additionalProperties 只允许 false（子 schema 展开不是封闭子集；显式列 properties）")),
        None => {
            if has_object {
                issues.push(os_issue(&format!("{path}.additionalProperties"), "每个 object 节点必须显式 additionalProperties:false（output_schema closed）"));
            }
        }
    }
    if let Some(props) = obj.get("properties") {
        if !has_object {
            issues.push(os_issue(&format!("{path}.properties"), "properties 只能用于 type:object 的节点"));
        }
        if let Some(po) = props.as_object() {
            for (name, sub) in po {
                check_os_node(sub, &format!("{path}.properties.{name}"), issues, depth + 1, nodes);
            }
        } else {
            issues.push(os_issue(&format!("{path}.properties"), "properties 必须是对象（字段名 → 子 schema）"));
        }
    }
    if let Some(reqv) = obj.get("required") {
        if !has_object {
            issues.push(os_issue(&format!("{path}.required"), "required 只能用于 type:object 的节点"));
        }
        match reqv.as_array() {
            Some(a) => {
                let mut seen: BTreeSet<String> = BTreeSet::new();
                for (i, r) in a.iter().enumerate() {
                    match r.as_str() {
                        Some(name) => {
                            if !seen.insert(name.to_string()) {
                                issues.push(os_issue(&format!("{path}.required[{i}]"), format!("required 重复：{name}")));
                            }
                            if !obj.get("properties").and_then(Value::as_object).map(|p| p.contains_key(name)).unwrap_or(false) {
                                issues.push(os_issue(&format!("{path}.required[{i}]"), format!("required 字段 {name:?} 必须在 properties 中声明（strict：unlisted 永远不可能通过）")));
                            }
                        }
                        None => issues.push(os_issue(&format!("{path}.required[{i}]"), "required 每项必须是 string")),
                    }
                }
            }
            None => issues.push(os_issue(&format!("{path}.required"), "required 必须是 string 数组")),
        }
    }
    if let Some(items) = obj.get("items") {
        if !has_array {
            issues.push(os_issue(&format!("{path}.items"), "items 只能用于 type:array 的节点"));
        }
        check_os_node(items, &format!("{path}.items"), issues, depth + 1, nodes);
    } else if has_array {
        issues.push(os_issue(&format!("{path}.items"), "array 节点必须给 items（封闭子集：不收无约束数组）"));
    }
    for k in ["minItems", "maxItems", "minLength", "maxLength", "minProperties", "maxProperties"] {
        if let Some(v) = obj.get(k) {
            if v.as_u64().is_none() {
                issues.push(os_issue(&format!("{path}.{k}"), format!("{k} 必须是非负整数")));
            }
            if (k == "minItems" || k == "maxItems") && !has_array {
                issues.push(os_issue(&format!("{path}.{k}"), format!("{k} 只能用于 array 节点")));
            }
            if (k == "minLength" || k == "maxLength") && !has_string {
                issues.push(os_issue(&format!("{path}.{k}"), format!("{k} 只能用于 string 节点")));
            }
            if (k == "minProperties" || k == "maxProperties") && !has_object {
                issues.push(os_issue(&format!("{path}.{k}"), format!("{k} 只能用于 object 节点")));
            }
        }
    }
    if let (Some(lo), Some(hi)) = (obj.get("minItems").and_then(Value::as_u64), obj.get("maxItems").and_then(Value::as_u64)) {
        if lo > hi {
            issues.push(os_issue(&format!("{path}.minItems"), "minItems > maxItems"));
        }
    }
    if let (Some(lo), Some(hi)) = (obj.get("minLength").and_then(Value::as_u64), obj.get("maxLength").and_then(Value::as_u64)) {
        if lo > hi {
            issues.push(os_issue(&format!("{path}.minLength"), "minLength > maxLength"));
        }
    }
    if let (Some(lo), Some(hi)) = (obj.get("minProperties").and_then(Value::as_u64), obj.get("maxProperties").and_then(Value::as_u64)) {
        if lo > hi {
            issues.push(os_issue(&format!("{path}.minProperties"), "minProperties > maxProperties"));
        }
    }
    if let Some(u) = obj.get("uniqueItems") {
        if !u.is_boolean() {
            issues.push(os_issue(&format!("{path}.uniqueItems"), "uniqueItems 必须是 boolean"));
        }
        if !has_array {
            issues.push(os_issue(&format!("{path}.uniqueItems"), "uniqueItems 只能用于 array 节点"));
        }
    }
    if let Some(e) = obj.get("enum") {
        match e.as_array() {
            Some(a) if !a.is_empty() => {}
            _ => issues.push(os_issue(&format!("{path}.enum"), "enum 必须是非空数组")),
        }
    }
    for k in ["minimum", "maximum"] {
        if let Some(v) = obj.get(k) {
            if !v.is_number() {
                issues.push(os_issue(&format!("{path}.{k}"), format!("{k} 必须是 number")));
            } else if !has_number {
                issues.push(os_issue(&format!("{path}.{k}"), format!("{k} 只能用于 number/integer 节点")));
            }
        }
    }
    if let (Some(lo), Some(hi)) = (obj.get("minimum").and_then(Value::as_f64), obj.get("maximum").and_then(Value::as_f64)) {
        if lo > hi {
            issues.push(os_issue(&format!("{path}.minimum"), "minimum > maximum"));
        }
    }
    if let Some(p) = obj.get("pattern") {
        match p.as_str() {
            Some(ps) => {
                if ps.chars().count() > 200 {
                    issues.push(os_issue(&format!("{path}.pattern"), "pattern 过长（>200 字符）"));
                } else if regex::Regex::new(ps).is_err() {
                    issues.push(os_issue(&format!("{path}.pattern"), format!("pattern 不是合法正则：{ps}")));
                }
                if !has_string {
                    issues.push(os_issue(&format!("{path}.pattern"), "pattern 只能用于 string 节点"));
                }
            }
            None => issues.push(os_issue(&format!("{path}.pattern"), "pattern 必须是 string")),
        }
    }
}

fn check_output_schema(root: &Value) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    if !root.is_object() {
        return vec![os_issue("$.output_schema", "output_schema 必须是 JSON object")];
    }
    let mut nodes = 0usize;
    check_os_node(root, "$.output_schema", &mut out, 0, &mut nodes);
    if root.get("type").and_then(Value::as_str) != Some("object") {
        if root.get("type").is_some() && os_types(root).is_some() {
            out.push(os_issue("$.output_schema.type", "output_schema 根 type 必须是 \"object\"（AI 输出是一份 JSON object）"));
        } else if root.get("type").is_none() {
            out.push(os_issue("$.output_schema.type", "output_schema 根必须显式 type:\"object\""));
        }
    }
    if root.get("additionalProperties") != Some(&Value::Bool(false)) {
        out.push(os_issue("$.output_schema.additionalProperties", "output_schema 根必须 additionalProperties:false（closed：未知字段拒绝）"));
    }
    let size = canonical_string_allow_float(root).len();
    if size > 65536 {
        out.push(os_issue("$.output_schema", format!("output_schema 过大（{size} 字节 > 65536）")));
    }
    out
}

fn os_val_issue(path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    stage_issue("NF-STASK-020", path, message, fix, "schema", None)
}

fn check_os_value(schema: &Value, value: &Value, path: &str, out: &mut Vec<Value>, depth: usize) {
    if depth > 64 {
        out.push(os_val_issue(path, "输出嵌套超过 64 层", "降低输出嵌套深度"));
        return;
    }
    let Some(obj) = schema.as_object() else { return };
    if let Some(ty) = obj.get("type") {
        if !type_matches_any(value, ty) {
            out.push(os_val_issue(path, format!("类型不符：期望 {}，实际 {}", type_desc(ty), actual_type(value)),
                format!("按 output_schema 给 {} 类型的值（不做隐式类型转换）", type_desc(ty))));
            return;
        }
    }
    if let Some(e) = obj.get("enum").and_then(Value::as_array) {
        if !e.iter().any(|x| x == value) {
            out.push(os_val_issue(path, format!("值不在 enum 允许集（{} 项）中", e.len()), "改用 enum 允许的值"));
        }
    }
    if let Some(c) = obj.get("const") {
        if c != value {
            out.push(os_val_issue(path, format!("值必须等于 const {}", short_json(c)), "改成 const 指定的值"));
        }
    }
    if let Some(n) = value.as_f64() {
        if let Some(m) = obj.get("minimum").and_then(Value::as_f64) {
            if n < m {
                out.push(os_val_issue(path, format!("{n} < minimum {m}"), "给 >= minimum 的值"));
            }
        }
        if let Some(m) = obj.get("maximum").and_then(Value::as_f64) {
            if n > m {
                out.push(os_val_issue(path, format!("{n} > maximum {m}"), "给 <= maximum 的值"));
            }
        }
    }
    if let Some(s) = value.as_str() {
        let n = s.chars().count() as u64;
        if let Some(m) = obj.get("minLength").and_then(Value::as_u64) {
            if n < m {
                out.push(os_val_issue(path, format!("字符串长度 {n} < minLength {m}"), format!("加长到至少 {m} 字符")));
            }
        }
        if let Some(m) = obj.get("maxLength").and_then(Value::as_u64) {
            if n > m {
                out.push(os_val_issue(path, format!("字符串长度 {n} > maxLength {m}"), format!("截短到至多 {m} 字符（当前超 {}）", n - m)));
            }
        }
        if let Some(p) = obj.get("pattern").and_then(Value::as_str) {
            if let Ok(re) = regex::Regex::new(p) {
                if !re.is_match(s) {
                    out.push(os_val_issue(path, format!("字符串不匹配 pattern {p}"), "按 pattern 格式修改该字符串"));
                }
            }
        }
    }
    if let Some(arr) = value.as_array() {
        let len = arr.len() as u64;
        if let Some(m) = obj.get("minItems").and_then(Value::as_u64) {
            if len < m {
                out.push(os_val_issue(path, format!("数组长度 {len} < minItems {m}"), format!("至少给 {m} 项")));
            }
        }
        if let Some(m) = obj.get("maxItems").and_then(Value::as_u64) {
            if len > m {
                out.push(os_val_issue(path, format!("数组长度 {len} > maxItems {m}"), format!("至多 {m} 项（删 {} 项）", len - m)));
            }
        }
        if obj.get("uniqueItems").and_then(Value::as_bool) == Some(true) {
            let mut seen: BTreeSet<String> = BTreeSet::new();
            for (i, x) in arr.iter().enumerate() {
                let k = canonical_string_allow_float(x);
                if !seen.insert(k) {
                    out.push(os_val_issue(&format!("{path}[{i}]"), "数组项重复（uniqueItems=true）", "去掉重复项"));
                }
            }
        }
        if let Some(items) = obj.get("items") {
            for (i, x) in arr.iter().enumerate() {
                check_os_value(items, x, &format!("{path}[{i}]"), out, depth + 1);
            }
        }
    }
    if let Some(map) = value.as_object() {
        let len = map.len() as u64;
        if let Some(m) = obj.get("minProperties").and_then(Value::as_u64) {
            if len < m {
                out.push(os_val_issue(path, format!("对象字段数 {len} < minProperties {m}"), format!("至少给 {m} 个字段")));
            }
        }
        if let Some(m) = obj.get("maxProperties").and_then(Value::as_u64) {
            if len > m {
                out.push(os_val_issue(path, format!("对象字段数 {len} > maxProperties {m}"), format!("至多 {m} 个字段")));
            }
        }
        let props = obj.get("properties").and_then(Value::as_object);
        if let Some(req) = obj.get("required").and_then(Value::as_array) {
            for r in req {
                if let Some(name) = r.as_str() {
                    if !map.contains_key(name) {
                        out.push(os_val_issue(&format!("{path}.{name}"), format!("缺少必填字段 {name}"), format!("按 output_schema.required 补齐字段 {name}")));
                    }
                }
            }
        }
        for (k, v) in map.iter() {
            match props.and_then(|p| p.get(k)) {
                Some(sub) => check_os_value(sub, v, &format!("{path}.{k}"), out, depth + 1),
                None => {
                    if obj.get("additionalProperties") == Some(&Value::Bool(false)) {
                        out.push(os_val_issue(&format!("{path}.{k}"), format!("未知字段 {k}（additionalProperties:false 封闭）"),
                            format!("删掉未知字段 {k}，或先把它加入 output_schema.properties 重新生成任务")));
                    }
                }
            }
        }
    }
}

// ---------------------------------------------------------------- output paths (constraint/acceptance)

enum PathSeg {
    Key(String),
    Index(usize),
    Wildcard,
}

fn parse_path(p: &str) -> Result<Vec<PathSeg>, String> {
    let chars: Vec<char> = p.chars().collect();
    if chars.is_empty() || chars[0] != '$' {
        return Err("path 必须以 $ 开头（如 $、$.text、$.cards[*].line）".to_string());
    }
    let mut i = 1usize;
    let mut segs: Vec<PathSeg> = Vec::new();
    while i < chars.len() {
        if chars[i] == '.' {
            let start = i + 1;
            let mut j = start;
            while j < chars.len() && chars[j] != '.' && chars[j] != '[' {
                j += 1;
            }
            if j == start {
                return Err("path 中 . 后缺字段名".to_string());
            }
            let key: String = chars[start..j].iter().collect();
            if key.contains(']') || key.contains('[') || key == "*" {
                return Err(format!("path 字段名非法：{key}"));
            }
            segs.push(PathSeg::Key(key));
            i = j;
        } else if chars[i] == '[' {
            let mut j = i + 1;
            while j < chars.len() && chars[j] != ']' {
                j += 1;
            }
            if j >= chars.len() {
                return Err("path 缺 ]".to_string());
            }
            let inner: String = chars[i + 1..j].iter().collect();
            if inner == "*" {
                segs.push(PathSeg::Wildcard);
            } else {
                let n: usize = inner.parse().map_err(|_| format!("path 下标只支持非负整数或 *：[{inner}]"))?;
                segs.push(PathSeg::Index(n));
            }
            i = j + 1;
        } else {
            return Err(format!("path 在位置 {i} 出现非法字符 {:?}", chars[i]));
        }
    }
    Ok(segs)
}

fn resolve_nodes<'a>(root: &'a Value, segs: &[PathSeg]) -> Vec<(String, &'a Value)> {
    let mut cur: Vec<(String, &Value)> = vec![("$".to_string(), root)];
    for seg in segs {
        let mut next: Vec<(String, &Value)> = Vec::new();
        for (p, v) in cur {
            match seg {
                PathSeg::Key(k) => {
                    if let Some(o) = v.as_object() {
                        if let Some(x) = o.get(k) {
                            next.push((format!("{p}.{k}"), x));
                        }
                    }
                }
                PathSeg::Index(i) => {
                    if let Some(a) = v.as_array() {
                        if let Some(x) = a.get(*i) {
                            next.push((format!("{p}[{i}]"), x));
                        }
                    }
                }
                PathSeg::Wildcard => match v {
                    Value::Array(a) => {
                        for (i, x) in a.iter().enumerate() {
                            next.push((format!("{p}[{i}]"), x));
                        }
                    }
                    Value::Object(o) => {
                        for (k, x) in o {
                            next.push((format!("{p}.{k}"), x));
                        }
                    }
                    _ => {}
                },
            }
        }
        cur = next;
    }
    cur
}

fn citation_markers(s: &str) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    let mut cur: Option<String> = None;
    for ch in s.chars() {
        match ch {
            '[' => cur = Some(String::new()),
            ']' => {
                if let Some(inner) = cur.take() {
                    let t = inner.trim();
                    if !t.is_empty() && !t.chars().any(|c| c.is_whitespace()) && t.chars().count() <= 64 {
                        out.push(t.to_string());
                    }
                }
            }
            c => {
                if let Some(inner) = cur.as_mut() {
                    if inner.chars().count() < 65 {
                        inner.push(c);
                    } else {
                        cur = None;
                    }
                }
            }
        }
    }
    out
}

// ---------------------------------------------------------------- task validation

struct TaskCheck {
    valid: bool,
    issues: Vec<Value>,
    task_id: Option<String>,
    task_digest: Option<String>,
    task: Option<Value>,
    slot: Option<Value>,
}

fn task_digest_of(task: &Value) -> String {
    let mut m = Map::new();
    if let Some(o) = task.as_object() {
        for k in TASK_DIGEST_FIELDS {
            if let Some(v) = o.get(k) {
                m.insert(k.to_string(), v.clone());
            }
        }
    }
    dg(&Value::Object(m))
}

fn check_refs(task: &Value, ctx: &Ctx) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    for field in ["input_refs", "context_refs"] {
        let Some(arr) = task.get(field).and_then(Value::as_array) else { continue };
        for (i, r) in arr.iter().enumerate() {
            let p = format!("$.{field}[{i}]");
            let kind = sv(r, "kind");
            let id = sv(r, "id");
            let digest = sv(r, "digest");
            match kind {
                "template" => match ctx.template(id) {
                    Some(t) => {
                        let d = sv(t, "template_digest");
                        if d != digest {
                            out.push(issue("NF-STASK-014", &format!("{p}.digest"),
                                format!("ref 指向 template {id}，但 digest {digest} ≠ 当前 template_digest {d}（陈旧/不符）"),
                                "刷新为当前 template_digest 或删掉该 ref 后重新生成任务"));
                        }
                    }
                    None => out.push(issue("NF-STASK-008", &format!("{p}.id"), format!("ref 指向未知 template：{id}（不在 builtin/已装域包 templates 注册表）"), "用 nf form-template list 查已注册模板；或删掉该 ref")),
                },
                "form" => match ctx.form(id) {
                    Some(f) => {
                        let d = sv(f, "form_digest");
                        if d != digest {
                            out.push(issue("NF-STASK-014", &format!("{p}.digest"),
                                format!("ref 指向 form {id}，但 digest {digest} ≠ 当前 form_digest {d}（陈旧/不符）"),
                                "刷新为当前 form_digest 或删掉该 ref 后重新生成任务"));
                        }
                    }
                    None => out.push(issue("NF-STASK-008", &format!("{p}.id"), format!("ref 指向未知 form：{id}（不在 V6-29 交付形态注册表）"), "用 nf form list 查已注册形态；或删掉该 ref")),
                },
                "projection_graph" => {
                    if let Some(g) = ctx.graphs.iter().find(|g| sv(g, "id") == id) {
                        let d = sv(g, "projection_digest");
                        if d != digest {
                            out.push(issue("NF-STASK-014", &format!("{p}.digest"), format!("ref 指向 projection_graph {id}，但 digest {digest} ≠ 当前 projection_digest {d}"), "刷新为当前 projection_digest 或删掉该 ref"));
                        }
                    } else if ctx.root.is_some() {
                        out.push(issue("NF-STASK-008", &format!("{p}.id"), format!("ref 指向未知/损坏的 projection_graph：{id}（<root>/projections/{id}.json 不存在或 projection_digest 不符）"), "用 nf projection list --root D 查看有效投影图；或删掉该 ref"));
                    }
                }
                "placement" => {
                    let mut found: Option<String> = None;
                    for g in &ctx.graphs {
                        if let Some(ps) = g.get("placements").and_then(Value::as_array) {
                            for pl in ps {
                                if sv(pl, "id") == id {
                                    found = Some(sv(pl, "render_digest").to_string());
                                    break;
                                }
                            }
                        }
                        if found.is_some() {
                            break;
                        }
                    }
                    match found {
                        Some(d) => {
                            if d != digest {
                                out.push(issue("NF-STASK-014", &format!("{p}.digest"), format!("ref 指向 placement {id}，但 digest {digest} ≠ 当前 render_digest {d}"), "刷新为当前 render_digest 或删掉该 ref"));
                            }
                        }
                        None => {
                            if ctx.root.is_some() {
                                out.push(issue("NF-STASK-008", &format!("{p}.id"), format!("ref 指向未知 placement：{id}（不在 <root>/projections 的任何有效投影图）"), "用 nf projection show 查 placement id；或删掉该 ref"));
                            }
                        }
                    }
                }
                "runtime_variables" => {
                    if let Some(root) = &ctx.root {
                        let safe = !id.is_empty() && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-');
                        if !safe {
                            out.push(issue("NF-STASK-008", &format!("{p}.id"), format!("runtime_variables ref id 非法：{id:?}（只允许字母数字 _ -）"), "给 rv_<16hex> 或 active"));
                        } else {
                            let path = root.join("runtime-variables").join(format!("{id}.json"));
                            match fs::read(&path).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()) {
                                Some(rv) => {
                                    let d = sv(&rv, "variables_digest");
                                    if d != digest {
                                        out.push(issue("NF-STASK-014", &format!("{p}.digest"), format!("ref 指向 runtime_variables {id}，但 digest {digest} ≠ 当前 variables_digest {d}"), "刷新为当前 variables_digest 或删掉该 ref"));
                                    }
                                }
                                None => out.push(issue("NF-STASK-008", &format!("{p}.id"), format!("ref 指向未知 runtime_variables：{id}（<root>/runtime-variables/{id}.json 不存在或不是合法 JSON）"), "先 nf var freeze 生成清单；或删掉该 ref")),
                            }
                        }
                    }
                }
                "file" => {
                    if let Some(root) = &ctx.root {
                        let rel = Path::new(id);
                        let safe = !id.is_empty()
                            && !id.contains(':')
                            && rel.components().all(|c| matches!(c, Component::Normal(_)));
                        if !safe {
                            out.push(issue("NF-STASK-008", &format!("{p}.id"), format!("file ref id 必须是 root 内的相对路径（不含 .. / 绝对路径 / 盘符）：{id:?}"), "改成相对 root 的路径，如 inputs/source.md"));
                        } else {
                            let fp = root.join(rel);
                            match fs::read(&fp) {
                                Ok(bytes) => {
                                    let d = sha256_hex(&bytes);
                                    if d != digest {
                                        out.push(issue("NF-STASK-014", &format!("{p}.digest"), format!("ref 指向 file {id}，但 digest {digest} ≠ 当前文件 sha256 {d}"), "刷新 file ref digest 为当前字节 sha256 后重新生成任务"));
                                    }
                                }
                                Err(_) => out.push(issue("NF-STASK-008", &format!("{p}.id"), format!("ref 指向的 file 不存在：{id}（root 相对路径）"), "把文件放到 root 内该相对路径，或删掉该 ref")),
                            }
                        }
                    }
                }
                _ => {}
            }
        }
    }
    out
}

fn check_terms(c: &Value, p: &str, out: &mut Vec<Value>) {
    let ok = c.get("terms").and_then(Value::as_array).map(|a| !a.is_empty() && a.iter().all(|t| t.as_str().map(|s| !s.trim().is_empty()).unwrap_or(false))).unwrap_or(false);
    if !ok {
        out.push(issue("NF-STASK-006", &format!("{p}.terms"), "terms 必须是非空非空白字符串数组", "补 terms:[\"禁用词\", ...] 或 [\"必需词\", ...]"));
    }
}

fn check_constraint(i: usize, c: &Value, ids: &mut BTreeSet<String>) -> Vec<Value> {
    let p = format!("$.constraints[{i}]");
    let mut out: Vec<Value> = Vec::new();
    let kind = sv(c, "kind");
    let mut allowed: Vec<&str> = vec!["id", "kind", "path"];
    match kind {
        "length_max" | "length_min" => {
            allowed.push("value");
            if c.get("value").and_then(Value::as_u64).is_none() {
                out.push(issue("NF-STASK-006", &format!("{p}.value"), format!("{kind} 需要非负整数 value（字符数上限/下限）"), "补 value: <整数>，如 {\"kind\":\"length_max\",\"value\":120,\"path\":\"$.text\"}"));
            }
        }
        "forbid_terms" => {
            allowed.push("terms");
            allowed.push("case_insensitive");
            check_terms(c, &p, &mut out);
        }
        "require_terms" => {
            allowed.push("terms");
            allowed.push("all");
            allowed.push("case_insensitive");
            check_terms(c, &p, &mut out);
        }
        "must_cite" => {
            allowed.push("refs");
            allowed.push("required");
            if let Some(r) = c.get("refs") {
                let ok = r.as_array().map(|a| !a.is_empty() && a.iter().all(|x| x.as_str().map(|s| !s.trim().is_empty()).unwrap_or(false))).unwrap_or(false);
                if !ok {
                    out.push(issue("NF-STASK-006", &format!("{p}.refs"), "must_cite.refs 必须是非空非空白字符串数组", "每个 ref 写成要在输出中以 [ref] 出现的引用 id"));
                }
            }
        }
        other => {
            out.push(issue("NF-STASK-006", &format!("{p}.kind"), format!("未知 constraint kind：{other:?}"), "只用 length_max/length_min/forbid_terms/require_terms/must_cite（数据白名单，无 eval/脚本）"));
            return out;
        }
    }
    for k in c.as_object().map(|o| o.keys().cloned().collect::<Vec<_>>()).unwrap_or_default() {
        if !allowed.contains(&k.as_str()) {
            out.push(issue("NF-STASK-006", &format!("{p}.{k}"), format!("constraint kind={kind} 不接受字段 {k}（多余/不适用参数，fail-closed）"), "删掉不适用字段或改用对应 kind"));
        }
    }
    if let Some(idv) = c.get("id") {
        let id = idv.as_str().unwrap_or("");
        if id == "output_schema" || id.starts_with("constraint_") {
            out.push(issue("NF-STASK-006", &format!("{p}.id"), format!("constraint id {id:?} 是保留 id（output_schema / constraint_<n>）"), "换一个不以 constraint_ 开头的唯一 id"));
        } else if !ids.insert(id.to_string()) {
            out.push(issue("NF-STASK-006", &format!("{p}.id"), format!("constraint/acceptance id 重复：{id}"), "每个 constraint/acceptance 的 id 在任务内唯一"));
        }
    }
    let path = c.get("path").and_then(Value::as_str).unwrap_or("$");
    if let Err(e) = parse_path(path) {
        out.push(issue("NF-STASK-006", &format!("{p}.path"), format!("constraint path 非法：{e}"), "path 形如 $、$.text、$.cards[0].line、$.cards[*].line"));
    }
    out
}

fn check_acceptance_def(i: usize, a: &Value, ids: &mut BTreeSet<String>) -> Vec<Value> {
    let p = format!("$.acceptance[{i}]");
    let mut out: Vec<Value> = Vec::new();
    let kind = sv(a, "kind");
    let mut allowed: Vec<&str> = vec!["id", "kind", "path"];
    match kind {
        "non_empty" | "cites_known_refs" => {}
        "schema_required" => {
            allowed.push("fields");
            let ok = a.get("fields").and_then(Value::as_array).map(|x| !x.is_empty() && x.iter().all(|f| f.as_str().map(|s| !s.trim().is_empty()).unwrap_or(false))).unwrap_or(false);
            if !ok {
                out.push(issue("NF-STASK-007", &format!("{p}.fields"), "schema_required 需要非空字符串数组 fields（要检查非空/存在的字段名）", "补 fields:[\"text\"]（对应输出对象该层字段）"));
            }
        }
        "contains" => {
            allowed.push("text");
            let ok = a.get("text").and_then(Value::as_str).map(|s| !s.is_empty()).unwrap_or(false);
            if !ok {
                out.push(issue("NF-STASK-007", &format!("{p}.text"), "contains 需要非空字符串 text", "补 text: 必须出现的子串"));
            }
        }
        "equals" => {
            allowed.push("value");
            if !a.as_object().map(|o| o.contains_key("value")).unwrap_or(false) {
                out.push(issue("NF-STASK-007", &format!("{p}.value"), "equals 需要 value（任意 JSON 值）", "补 value: 期望值"));
            }
        }
        other => {
            out.push(issue("NF-STASK-007", &format!("{p}.kind"), format!("未知 acceptance kind：{other:?}"), "只用 non_empty/schema_required/contains/equals/cites_known_refs"));
            return out;
        }
    }
    for k in a.as_object().map(|o| o.keys().cloned().collect::<Vec<_>>()).unwrap_or_default() {
        if !allowed.contains(&k.as_str()) {
            out.push(issue("NF-STASK-007", &format!("{p}.{k}"), format!("acceptance kind={kind} 不接受字段 {k}（多余/不适用参数，fail-closed）"), "删掉不适用字段或改用对应 kind"));
        }
    }
    let id = sv(a, "id");
    if id == "output_schema" || id.starts_with("constraint_") {
        out.push(issue("NF-STASK-007", &format!("{p}.id"), format!("acceptance id {id:?} 是保留 id（output_schema / constraint_<n>）"), "换一个不以 constraint_ 开头的唯一 id"));
    } else if !ids.insert(id.to_string()) {
        out.push(issue("NF-STASK-007", &format!("{p}.id"), format!("constraint/acceptance id 重复：{id}"), "id 在任务内唯一"));
    }
    let path = a.get("path").and_then(Value::as_str).unwrap_or("$");
    if let Err(e) = parse_path(path) {
        out.push(issue("NF-STASK-007", &format!("{p}.path"), format!("acceptance path 非法：{e}"), "path 形如 $、$.text、$.cards[0].line、$.cards[*].line"));
    }
    out
}

fn stask_code_for_path(p: &str) -> &'static str {
    if p == "$.slot" || p.starts_with("$.slot.") || p.starts_with("$.slot[") {
        return "NF-STASK-002";
    }
    if p.starts_with("$.output_schema") {
        return "NF-STASK-005";
    }
    if p.starts_with("$.constraints") {
        return "NF-STASK-006";
    }
    if p.starts_with("$.acceptance") {
        return "NF-STASK-007";
    }
    if p.starts_with("$.input_refs") || p.starts_with("$.context_refs") || p.starts_with("$.constraint_packs") || p.starts_with("$.provider_needs") {
        return "NF-STASK-008";
    }
    if p == "$.task_digest" || p == "$.id" {
        return "NF-STASK-009";
    }
    "NF-STASK-004"
}

fn tailored_issue(p: &str, msg: &str) -> (String, &'static str) {
    if p == "$.slot" && msg.contains("缺少必填字段 slot") {
        return ("任务无槽位：每个 AI 任务必须绑定已声明槽位（无槽位任务不存在，不能创建/提交）".to_string(),
            "补 slot{form_id,unit_id,path,template_id}；用 nf slot-task slots --root D 查看真实可解析槽位");
    }
    if p == "$.slot" || p.starts_with("$.slot.") || p.starts_with("$.slot[") {
        return (format!("slot 不合法/不完整：{msg}（slot 必须含 form_id/unit_id/path/template_id；模板单元 path=units.<unit_id>，placement path 逐字匹配 projection graph）"),
            "按 nf-slot-task/1 $defs.slot 修；用 nf slot-task slots --root D 选真实槽位");
    }
    let model_like = ["$.model", "$.provider", "$.model_provider", "$.model_name"];
    if model_like.iter().any(|x| p == *x || p.starts_with(&format!("{x}."))) {
        return ("任务合同不得包含 model/provider 字段：模型选择不是任务的一部分（换模型不改任务）；model 只作为 submission 的独立可选元数据".to_string(),
            "删掉 model/provider 字段；在 slot-task-submit/accept 的 model 参数里记录模型元数据");
    }
    (format!("nf-slot-task 合同不合法：{msg}"), "按 app/schema/nf-slot-task.schema.json 修（slot/input_refs/context_refs/output_schema/constraints/acceptance 必填；task 无 model/provider）")
}

fn validate_task(task: &Value, ctx: &Ctx) -> TaskCheck {
    let Some(obj) = task.as_object() else {
        return TaskCheck {
            valid: false,
            issues: vec![issue("NF-STASK-001", "$", "task 必须是 JSON object（nf-slot-task/1 草稿或已存任务）",
                "传 {schema:\"nf-slot-task/1\", slot:{...}, input_refs:[...], context_refs:[...], output_schema:{...}, constraints:[...], acceptance:[...]}")],
            task_id: None, task_digest: None, task: None, slot: None,
        };
    };
    let mut candidate = obj.clone();
    candidate.remove("id");
    candidate.remove("task_digest");
    let computed_digest = task_digest_of(&Value::Object(candidate.clone()));
    let computed_id = format!("st_{}", &computed_digest[..16.min(computed_digest.len())]);
    candidate.insert("id".to_string(), json!(computed_id));
    candidate.insert("task_digest".to_string(), json!(computed_digest));
    let candidate_v = Value::Object(candidate);
    let schema_ivs = validate(TASK_SCHEMA_NAME, &candidate_v);
    let mut issues: Vec<Value> = Vec::new();
    for i in &schema_ivs {
        let p = i.path.clone();
        let code = stask_code_for_path(&p);
        let (message, fix) = tailored_issue(&p, &i.message);
        issues.push(issue(code, &p, message, fix));
    }
    if let Some(decl) = obj.get("task_digest").and_then(Value::as_str) {
        if decl != computed_digest && !schema_ivs.iter().any(|i| i.path == "$.task_digest") {
            issues.push(issue("NF-STASK-009", "$.task_digest",
                format!("task_digest 复算不符（声明 {decl}，复算 {computed_digest}）：任务合同被改或摘要伪造"),
                "不要改任务合同；重新 slot-task validate/create 生成 st_<task_digest[:16]>"));
        }
    }
    if let Some(decl) = obj.get("id").and_then(Value::as_str) {
        if decl != computed_id && !schema_ivs.iter().any(|i| i.path == "$.id") {
            issues.push(issue("NF-STASK-009", "$.id",
                format!("id 与合同摘要不符（声明 {decl}，期望 {computed_id} = st_<task_digest[:16]>）"),
                "重新 slot-task validate/create；id 由合同内容派生"));
        }
    }
    let mut slot_res: Option<Value> = None;
    if schema_ivs.is_empty() {
        if let Some(slot) = candidate_v.get("slot") {
            match resolve_slot(ctx, slot) {
                Ok(r) => slot_res = Some(r),
                Err(mut e) => issues.append(&mut e),
            }
        }
        issues.append(&mut check_refs(&candidate_v, ctx));
        // V6-49：挂接的约束包必须存在且摘要与 pinned digest 一致（缺/被改→issue；不静默跳过）。只读校验，不改 V6-45 constraints/acceptance 语义。
        if let (Some(root), Some(arr)) = (&ctx.root, candidate_v.get("constraint_packs").and_then(Value::as_array)) {
            for (i, a) in arr.iter().enumerate() {
                let aid = sv(a, "id");
                let aver = sv(a, "version");
                let adig = sv(a, "digest");
                match crate::constraint_pack::load_pack_by_ref(root, aid, aver, Some(adig)) {
                    Ok(_) => {}
                    Err(e) if e.code == "NF-CPT-004" => issues.push(issue("NF-STASK-008", &format!("$.constraint_packs[{i}].id"),
                        format!("ref 指向未知约束包 {aid}@{aver}：{}", e.message),
                        "先 nf constraint save 保存该包/版本（或检查 attach 的 version），或删掉该挂接后重新生成任务")),
                    Err(e) => issues.push(issue("NF-STASK-014", &format!("$.constraint_packs[{i}].digest"),
                        format!("约束包 {aid}@{aver} 不可用：{}", e.message),
                        "恢复该 pinned 包版本；或把挂接 digest 刷新为当前 pack_digest（改包必须升 version）；不要手改 constraint-packs")),
                }
            }
        }
        issues.append(&mut check_output_schema(candidate_v.get("output_schema").unwrap_or(&Value::Null)));
        let mut ids: BTreeSet<String> = BTreeSet::new();
        if let Some(cons) = candidate_v.get("constraints").and_then(Value::as_array) {
            for (i, c) in cons.iter().enumerate() {
                issues.append(&mut check_constraint(i, c, &mut ids));
            }
        }
        if let Some(accs) = candidate_v.get("acceptance").and_then(Value::as_array) {
            for (i, a) in accs.iter().enumerate() {
                issues.append(&mut check_acceptance_def(i, a, &mut ids));
            }
        }
    }
    let valid = issues.is_empty();
    TaskCheck {
        valid,
        issues,
        task_id: Some(computed_id),
        task_digest: Some(computed_digest),
        task: if valid { Some(candidate_v) } else { None },
        slot: if valid { slot_res } else { None },
    }
}

fn check_of(id: &str, kind: &str, verdict: &str, path: &str, message: String, fix: Option<String>) -> Value {
    let mut v = json!({"id": id, "kind": kind, "verdict": verdict, "path": path, "message": message});
    if let (Some(f), Some(o)) = (fix, v.as_object_mut()) {
        if !f.is_empty() {
            o.insert("fix".to_string(), json!(f));
        }
    }
    v
}

fn non_empty(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::String(s) => !s.trim().is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
        _ => true,
    }
}

fn eval_constraints(task: &Value, output: &Value) -> (Vec<Value>, Vec<Value>) {
    let mut issues: Vec<Value> = Vec::new();
    let mut checks: Vec<Value> = Vec::new();
    let cons = task.get("constraints").and_then(Value::as_array).cloned().unwrap_or_default();
    for (i, c) in cons.iter().enumerate() {
        let kind = sv(c, "kind");
        let cid = c.get("id").and_then(Value::as_str).map(str::to_string).unwrap_or_else(|| format!("constraint_{i}"));
        let raw_path = c.get("path").and_then(Value::as_str).unwrap_or("$");
        let segs = match parse_path(raw_path) {
            Ok(s) => s,
            Err(_) => continue,
        };
        let before = issues.len();
        let mut vacuous = false;
        let targets: Vec<(String, &Value)> = resolve_nodes(output, &segs);
        if targets.is_empty() {
            let first_wild = segs.iter().position(|s| matches!(s, PathSeg::Wildcard));
            let base_nodes = match first_wild {
                Some(k) => resolve_nodes(output, &segs[..k]),
                None => Vec::new(),
            };
            if first_wild.is_some() && !base_nodes.is_empty() {
                vacuous = true;
            } else {
                issues.push(stage_issue("NF-STASK-021", raw_path,
                    format!("constraint {cid} ({kind}) 的 path 未命中输出中的任何值"),
                    format!("修 constraint.path（当前 {raw_path}）或补输出对应字段"), "constraint", Some(&cid)));
            }
        }
        if !targets.is_empty() {
            for (tp, tv) in &targets {
                match kind {
                    "length_max" | "length_min" => {
                        let bound = c.get("value").and_then(Value::as_u64).unwrap_or(0);
                        if let Some(st) = tv.as_str() {
                            let n = st.chars().count() as u64;
                            if kind == "length_max" && n > bound {
                                issues.push(stage_issue("NF-STASK-021", tp,
                                    format!("长度 {n} > length_max {bound}（超 {} 字符；constraint {cid}）", n - bound),
                                    format!("把 {tp} 截短到 ≤ {bound} 字符"), "constraint", Some(&cid)));
                            }
                            if kind == "length_min" && n < bound {
                                issues.push(stage_issue("NF-STASK-021", tp,
                                    format!("长度 {n} < length_min {bound}（缺 {} 字符；constraint {cid}）", bound - n),
                                    format!("把 {tp} 加长到 ≥ {bound} 字符"), "constraint", Some(&cid)));
                            }
                        } else {
                            issues.push(stage_issue("NF-STASK-021", tp,
                                format!("constraint {cid} ({kind}) 需要字符串，实际 {}", actual_type(tv)),
                                format!("把 {tp} 改成字符串或把 constraint.path 指向字符串字段"), "constraint", Some(&cid)));
                        }
                    }
                    "forbid_terms" => {
                        let terms = c.get("terms").and_then(Value::as_array).cloned().unwrap_or_default();
                        let ci = c.get("case_insensitive").and_then(Value::as_bool).unwrap_or(false);
                        if let Some(st) = tv.as_str() {
                            let hay = if ci { st.to_lowercase() } else { st.to_string() };
                            for t in &terms {
                                let term = t.as_str().unwrap_or("");
                                let needle = if ci { term.to_lowercase() } else { term.to_string() };
                                if !needle.is_empty() && hay.contains(&needle) {
                                    issues.push(stage_issue("NF-STASK-021", tp,
                                        format!("出现禁用词 {term:?}（forbid_terms {cid}）"),
                                        format!("删掉/改写 {tp} 中的禁用词 {term:?}"), "constraint", Some(&cid)));
                                }
                            }
                        } else {
                            issues.push(stage_issue("NF-STASK-021", tp, format!("constraint {cid} (forbid_terms) 需要字符串，实际 {}", actual_type(tv)), format!("把 {tp} 改成字符串或修 constraint.path"), "constraint", Some(&cid)));
                        }
                    }
                    "require_terms" => {
                        let terms = c.get("terms").and_then(Value::as_array).cloned().unwrap_or_default();
                        let ci = c.get("case_insensitive").and_then(Value::as_bool).unwrap_or(false);
                        let all = c.get("all").and_then(Value::as_bool).unwrap_or(true);
                        if let Some(st) = tv.as_str() {
                            let hay = if ci { st.to_lowercase() } else { st.to_string() };
                            let hit: Vec<bool> = terms.iter().map(|t| {
                                let term = t.as_str().unwrap_or("");
                                let needle = if ci { term.to_lowercase() } else { term.to_string() };
                                !needle.is_empty() && hay.contains(&needle)
                            }).collect();
                            if all {
                                for (t, h) in terms.iter().zip(hit.iter()) {
                                    if !*h {
                                        let term = t.as_str().unwrap_or("");
                                        issues.push(stage_issue("NF-STASK-021", tp,
                                            format!("缺少必需词 {term:?}（require_terms {cid}，all=true）"),
                                            format!("在 {tp} 中包含必需词 {term:?}"), "constraint", Some(&cid)));
                                    }
                                }
                            } else if !hit.iter().any(|x| *x) {
                                let list = terms.iter().filter_map(Value::as_str).collect::<Vec<_>>().join(" / ");
                                issues.push(stage_issue("NF-STASK-021", tp,
                                    format!("至少需要包含以下词之一：{list}（require_terms {cid}，all=false）"),
                                    format!("在 {tp} 中加入其中之一"), "constraint", Some(&cid)));
                            }
                        } else {
                            issues.push(stage_issue("NF-STASK-021", tp, format!("constraint {cid} (require_terms) 需要字符串，实际 {}", actual_type(tv)), format!("把 {tp} 改成字符串或修 constraint.path"), "constraint", Some(&cid)));
                        }
                    }
                    "must_cite" => {
                        let required = c.get("required").and_then(Value::as_bool).unwrap_or(true);
                        if !required {
                            continue;
                        }
                        if let Some(st) = tv.as_str() {
                            let refs = c.get("refs").and_then(Value::as_array).cloned().unwrap_or_default();
                            if refs.is_empty() {
                                if citation_markers(st).is_empty() {
                                    issues.push(stage_issue("NF-STASK-021", tp,
                                        format!("缺少引用标记（must_cite {cid}：至少一个 [ref] 形式引用）"),
                                        format!("在 {tp} 中以 [ref_id] 形式给出引用（ref_id 来自 task.input_refs/context_refs）"), "constraint", Some(&cid)));
                                }
                            } else {
                                for r in &refs {
                                    let rid = r.as_str().unwrap_or("");
                                    let marker = format!("[{rid}]");
                                    if !st.contains(&marker) {
                                        issues.push(stage_issue("NF-STASK-021", tp,
                                            format!("缺少引用 {marker}（must_cite {cid}）"),
                                            format!("在 {tp} 中以 [{rid}] 形式引用该 ref"), "constraint", Some(&cid)));
                                    }
                                }
                            }
                        } else {
                            issues.push(stage_issue("NF-STASK-021", tp, format!("constraint {cid} (must_cite) 需要字符串，实际 {}", actual_type(tv)), format!("把 {tp} 改成字符串或修 constraint.path"), "constraint", Some(&cid)));
                        }
                    }
                    _ => {}
                }
            }
        }
        let failed = issues.len() > before;
        let check_path = if targets.len() == 1 { targets[0].0.clone() } else { raw_path.to_string() };
        let msg = if failed {
            format!("constraint {cid} ({kind}) 失败：{} 条 issue", issues.len() - before)
        } else if vacuous {
            format!("constraint {cid} ({kind}) 通过（通配路径无匹配项）")
        } else {
            format!("constraint {cid} ({kind}) 通过")
        };
        checks.push(check_of(&cid, kind, if failed { "fail" } else { "pass" }, &check_path, msg, None));
    }
    (issues, checks)
}

fn eval_acceptance(task: &Value, output: &Value) -> (Vec<Value>, Vec<Value>) {
    let mut issues: Vec<Value> = Vec::new();
    let mut checks: Vec<Value> = Vec::new();
    let accs = task.get("acceptance").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut known: BTreeSet<String> = BTreeSet::new();
    for f in ["input_refs", "context_refs"] {
        if let Some(a) = task.get(f).and_then(Value::as_array) {
            for r in a {
                if let Some(id) = r.get("id").and_then(Value::as_str) {
                    known.insert(id.to_string());
                }
            }
        }
    }
    for a in accs.iter() {
        let id = sv(a, "id");
        let kind = sv(a, "kind");
        let raw_path = a.get("path").and_then(Value::as_str).unwrap_or("$");
        let segs = parse_path(raw_path).unwrap_or_default();
        let nodes = resolve_nodes(output, &segs);
        let before = issues.len();
        let mut main_path = raw_path.to_string();
        if nodes.len() != 1 {
            issues.push(stage_issue("NF-STASK-022", raw_path,
                format!("acceptance {id} ({kind}) 的 path {raw_path} 命中 {} 个值（需要恰好 1 个）", nodes.len()),
                "修 acceptance.path 指向单个输出值（不要用通配/越界下标）", "acceptance", Some(id)));
        } else {
            let (tp, tv) = &nodes[0];
            main_path = tp.clone();
            match kind {
                "non_empty" => {
                    if !non_empty(tv) {
                        issues.push(stage_issue("NF-STASK-022", tp,
                            format!("acceptance {id}: 值必须非空（当前 {}）", if tv.is_string() { "空字符串/纯空白" } else { "空值" }),
                            format!("给 {tp} 一个非空值（非空白文本/非空数组/非空对象）"), "acceptance", Some(id)));
                    }
                }
                "schema_required" => {
                    let fields = a.get("fields").and_then(Value::as_array).cloned().unwrap_or_default();
                    if let Some(obj) = tv.as_object() {
                        for fv in &fields {
                            let fname = fv.as_str().unwrap_or("");
                            match obj.get(fname) {
                                None => issues.push(stage_issue("NF-STASK-022", &format!("{tp}.{fname}"), format!("acceptance {id}: 缺字段 {fname}"), format!("补 {tp}.{fname}（非空）"), "acceptance", Some(id))),
                                Some(x) => {
                                    if !non_empty(x) {
                                        issues.push(stage_issue("NF-STASK-022", &format!("{tp}.{fname}"), format!("acceptance {id}: 字段 {fname} 存在但为空"), format!("给 {tp}.{fname} 填非空值"), "acceptance", Some(id)));
                                    }
                                }
                            }
                        }
                    } else {
                        issues.push(stage_issue("NF-STASK-022", tp, format!("acceptance {id} (schema_required): {tp} 必须是 object，实际 {}", actual_type(tv)), format!("让 {tp} 为含 fields 的 object"), "acceptance", Some(id)));
                    }
                }
                "contains" => {
                    let text = a.get("text").and_then(Value::as_str).unwrap_or("");
                    if let Some(st) = tv.as_str() {
                        if !st.contains(text) {
                            issues.push(stage_issue("NF-STASK-022", tp, format!("acceptance {id}: 文本缺少必需子串 {text:?}"), format!("在 {tp} 中包含 {text:?}"), "acceptance", Some(id)));
                        }
                    } else {
                        issues.push(stage_issue("NF-STASK-022", tp, format!("acceptance {id} (contains) 需要字符串，实际 {}", actual_type(tv)), format!("把 {tp} 改成字符串或修 acceptance.path"), "acceptance", Some(id)));
                    }
                }
                "equals" => {
                    let expected = a.get("value").cloned().unwrap_or(Value::Null);
                    if *tv != &expected {
                        issues.push(stage_issue("NF-STASK-022", tp, format!("acceptance {id}: 值必须等于 {}（实际 {}）", short_json(&expected), short_json(tv)), format!("把 {tp} 改成期望值"), "acceptance", Some(id)));
                    }
                }
                "cites_known_refs" => {
                    if let Some(st) = tv.as_str() {
                        let markers = citation_markers(st);
                        if markers.is_empty() {
                            let ex = known.iter().next().cloned().unwrap_or_else(|| "src_1".to_string());
                            issues.push(stage_issue("NF-STASK-022", tp, format!("acceptance {id}: 没有 [ref_id] 形式引用"), format!("在 {tp} 中引用 task.input_refs/context_refs 的 id，如 [{ex}]"), "acceptance", Some(id)));
                        } else {
                            for m in &markers {
                                if !known.contains(m) {
                                    let avail = if known.is_empty() { "（task 未声明任何 input_refs/context_refs）".to_string() } else { format!("可用：{}", known.iter().cloned().collect::<Vec<_>>().join(", ")) };
                                    issues.push(stage_issue("NF-STASK-022", tp, format!("acceptance {id}: 引用 [{m}] 不是 task 声明的 input_refs/context_refs id {avail}"), "改为引用 task 已声明的 ref id；或把该来源加入 input_refs/context_refs 并重新生成任务", "acceptance", Some(id)));
                                }
                            }
                        }
                    } else {
                        issues.push(stage_issue("NF-STASK-022", tp, format!("acceptance {id} (cites_known_refs) 需要字符串，实际 {}", actual_type(tv)), format!("把 {tp} 改成字符串或修 acceptance.path"), "acceptance", Some(id)));
                    }
                }
                _ => {}
            }
        }
        let failed = issues.len() > before;
        let msg = if failed { format!("acceptance {id} ({kind}) 失败：{} 条 issue", issues.len() - before) } else { format!("acceptance {id} ({kind}) 通过") };
        checks.push(check_of(id, kind, if failed { "fail" } else { "pass" }, &main_path, msg, None));
    }
    (issues, checks)
}

fn evaluate_output(task: &Value, output: &Value) -> (Vec<Value>, Vec<Value>, bool) {
    let mut issues: Vec<Value> = Vec::new();
    let schema = task.get("output_schema").cloned().unwrap_or(Value::Null);
    check_os_value(&schema, output, "$", &mut issues, 0);
    let schema_fail = !issues.is_empty();
    let mut checks: Vec<Value> = vec![check_of("output_schema", "schema",
        if schema_fail { "fail" } else { "pass" }, "$",
        if schema_fail { format!("output 不满足 output_schema：{} 条 issue", issues.len()) } else { "output 满足 output_schema".to_string() }, None)];
    let (ci, mut cc) = eval_constraints(task, output);
    issues.extend(ci);
    checks.append(&mut cc);
    let (ai, mut ac) = eval_acceptance(task, output);
    issues.extend(ai);
    checks.append(&mut ac);
    let accepted = issues.is_empty() && checks.iter().all(|c| sv(c, "verdict") == "pass");
    (issues, checks, accepted)
}


// ---------------------------------------------------------------- submission / acceptance records

fn submission_digest_of(sub: &Value) -> String {
    let mut m = Map::new();
    for k in ["schema", "task_id", "task_digest", "output", "status", "issues", "checks", "model"] {
        if let Some(v) = sub.get(k) {
            m.insert(k.to_string(), v.clone());
        }
    }
    dg(&Value::Object(m))
}

fn acceptance_digest_of(acc: &Value) -> String {
    let mut m = Map::new();
    for k in ["schema", "task_id", "task_digest", "submission_id", "submission_digest", "slot", "slot_digest", "output_digest"] {
        if let Some(v) = acc.get(k) {
            m.insert(k.to_string(), v.clone());
        }
    }
    dg(&Value::Object(m))
}

fn build_submission(task: &Value, output: &Value, model: Option<&Value>, submitted_at: Option<&str>) -> Value {
    let (issues, checks, accepted) = evaluate_output(task, output);
    let status = if accepted { "accepted" } else { "rejected" };
    let output_digest = dg(output);
    let mut obj = Map::new();
    obj.insert("schema".to_string(), json!("nf-slot-task-submission/1"));
    obj.insert("task_id".to_string(), task.get("id").cloned().unwrap_or(Value::Null));
    obj.insert("task_digest".to_string(), task.get("task_digest").cloned().unwrap_or(Value::Null));
    obj.insert("output".to_string(), output.clone());
    obj.insert("output_digest".to_string(), json!(output_digest));
    obj.insert("status".to_string(), json!(status));
    obj.insert("issues".to_string(), json!(issues));
    obj.insert("checks".to_string(), json!(checks));
    obj.insert("model".to_string(), match model {
        Some(m) => m.clone(),
        None => Value::Null,
    });
    if let Some(t) = submitted_at {
        obj.insert("submitted_at".to_string(), json!(t));
    }
    let digest = submission_digest_of(&Value::Object(obj.clone()));
    obj.insert("id".to_string(), json!(format!("sub_{}", &digest[..16])));
    obj.insert("submission_digest".to_string(), json!(digest));
    Value::Object(obj)
}

fn build_acceptance(task: &Value, resolution: &Value, submission: &Value, at: &str, by: &str, reason: &str) -> Value {
    let mut obj = Map::new();
    obj.insert("schema".to_string(), json!("nf-slot-task-acceptance/1"));
    obj.insert("task_id".to_string(), task.get("id").cloned().unwrap_or(Value::Null));
    obj.insert("task_digest".to_string(), task.get("task_digest").cloned().unwrap_or(Value::Null));
    obj.insert("submission_id".to_string(), submission.get("id").cloned().unwrap_or(Value::Null));
    obj.insert("submission_digest".to_string(), submission.get("submission_digest").cloned().unwrap_or(Value::Null));
    obj.insert("slot".to_string(), task.get("slot").cloned().unwrap_or(Value::Null));
    obj.insert("slot_digest".to_string(), resolution.get("slot_digest").cloned().unwrap_or(Value::Null));
    obj.insert("output_digest".to_string(), submission.get("output_digest").cloned().unwrap_or(Value::Null));
    let digest = acceptance_digest_of(&Value::Object(obj.clone()));
    obj.insert("id".to_string(), json!(format!("acc_{}", &digest[..16])));
    obj.insert("acceptance_digest".to_string(), json!(digest));
    obj.insert("accepted_at".to_string(), json!(at));
    obj.insert("by".to_string(), json!(by));
    obj.insert("reason".to_string(), json!(reason));
    Value::Object(obj)
}

fn validation_report(tc: &TaskCheck, source: &str, path: Option<String>) -> Value {
    let mut m = Map::new();
    m.insert("schema".to_string(), json!("nf-slot-task-validate/1"));
    m.insert("valid".to_string(), json!(tc.valid));
    m.insert("issues".to_string(), json!(tc.issues));
    m.insert("task_id".to_string(), json!(tc.task_id));
    m.insert("task_digest".to_string(), json!(tc.task_digest));
    m.insert("task".to_string(), tc.task.clone().unwrap_or(Value::Null));
    m.insert("slot".to_string(), tc.slot.clone().unwrap_or(Value::Null));
    m.insert("source".to_string(), json!(source));
    m.insert("path".to_string(), json!(path));
    let d = dg(&Value::Object(m.clone()));
    m.insert("validate_digest".to_string(), json!(d));
    Value::Object(m)
}

fn read_json(path: &Path) -> Option<Value> {
    fs::read(path).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok())
}

fn atomic_write_json(path: &Path, value: &Value) -> Result<(), CoreError> {
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err("NF-STASK-034", format!("创建目录失败（{}）：{e}", dir.display())));
    }
    let bytes = canonical_string_allow_float(value).into_bytes();
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, &bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-STASK-034", format!("写临时文件失败：{e}")));
    }
    if let Err(e) = fs::rename(&tmp, path) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-STASK-034", format!("落盘失败（{}）：{e}", path.display())));
    }
    Ok(())
}

fn valid_task_id(id: &str) -> bool {
    let b = id.as_bytes();
    b.len() == 19 && id.starts_with("st_") && b[3..].iter().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))
}

fn load_task_check(ctx: &Ctx, root: &Path, id: &str) -> Result<TaskCheck, CoreError> {
    if !valid_task_id(id) {
        return Err(err_at("NF-STASK-001", "$.task_id", format!("task_id 非法：{id:?}（应为 st_<16 位小写 hex>；id = st_<task_digest[:16]>）")));
    }
    let rel = format!("{TASKS_DIR}/{id}.json");
    let p = root.join(TASKS_DIR).join(format!("{id}.json"));
    if !p.is_file() {
        return Err(err_at("NF-STASK-010", "$.task_id", format!("任务 {id} 不存在（{rel} 未找到）；先 slot-task create 或 list 查看")));
    }
    let raw = read_json(&p).ok_or_else(|| err_at("NF-STASK-012", "$.task_id", format!("已存任务文件不是合法 JSON（{rel}）：被改/损坏；不要手改，恢复原任务")))?;
    if raw.get("id").and_then(Value::as_str) != Some(id) {
        return Err(err_at("NF-STASK-012", "$.id", format!("已存任务文件 {id}.json 内的 id 与文件名不符（{}）：被改/损坏", raw.get("id").map(short_json).unwrap_or_else(|| "缺失".to_string()))));
    }
    let tc = validate_task(&raw, ctx);
    if !tc.valid {
        let first = tc.issues.first().cloned().unwrap_or(Value::Null);
        let mut code = sv(&first, "code").to_string();
        let mut msg = format!("已存任务 {id} 复核不过（{}）：{}", sv(&first, "path"), sv(&first, "message"));
        let fix = sv(&first, "fix").to_string();
        let path = sv(&first, "path").to_string();
        if code == "NF-STASK-003" {
            code = "NF-STASK-013".to_string();
            msg = format!("已存任务 {id} 的槽位当前无法解析（模板/形态/placement 已变或不再对应）：{}", sv(&first, "message"));
        }
        if code.is_empty() {
            code = "NF-STASK-012".to_string();
        }
        return Err(CoreError::new(&code).with_message(msg).at(if path.is_empty() { "$".to_string() } else { path }).with_fix(fix));
    }
    Ok(tc)
}

fn req_model(req: &Value) -> Result<Option<Value>, CoreError> {
    match req.get("model") {
        None | Some(Value::Null) => Ok(None),
        Some(m) => {
            let iv = crate::schema::validate_def(SUBMISSION_SCHEMA_NAME, "model", m);
            if let Some(i) = iv.first() {
                let p = if i.path == "$" { "$.model".to_string() } else { format!("$.model{}", &i.path[1..]) };
                return Err(err_at("NF-STASK-001", &p, format!("model 元数据非法：{}（model 只能含 provider/name/id/note，均为字符串；它是 submission 独立元数据，不进 task_digest）", i.message)));
            }
            Ok(Some(m.clone()))
        }
    }
}

fn resolve_submit_task(req_obj: &Map<String, Value>, ctx: &Ctx, root: Option<&Path>) -> Result<Value, CoreError> {
    if let Some(task) = req_obj.get("task") {
        let tc = validate_task(task, ctx);
        if !tc.valid {
            let first = tc.issues.first().cloned().unwrap_or(Value::Null);
            let code = sv(&first, "code").to_string();
            let code = if code.is_empty() { "NF-STASK-004".to_string() } else { code };
            let msg = format!("task 校验不过（{}）：{}", sv(&first, "path"), sv(&first, "message"));
            let path = sv(&first, "path").to_string();
            let fix = sv(&first, "fix").to_string();
            return Err(CoreError::new(&code).with_message(msg).at(path).with_fix(fix));
        }
        return Ok(tc.task.unwrap_or(Value::Null));
    }
    let id = req_obj.get("task_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).map(str::to_string)
        .ok_or_else(|| err_at("NF-STASK-001", "$.task_id", "缺 task_id（已存任务）或 task（任务对象）"))?;
    let root = root.ok_or_else(|| err_at("NF-STASK-001", "$.root", "按 task_id 提交需要 root（数据根）"))?;
    let tc = load_task_check(ctx, root, &id)?;
    Ok(tc.task.unwrap_or(Value::Null))
}

// ---------------------------------------------------------------- read ops

pub fn slot_task_slots_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-STASK-001", "slot-task-slots 请求必须是 JSON object"));
    }
    let root = req_root_opt(req)?;
    let graph_filter = opt_str_field(req, "graph_id")?.map(str::trim).filter(|s| !s.is_empty()).map(str::to_string);
    let ctx = Ctx::build(root.as_deref());
    let mut out: Vec<Value> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    let templates = ctx.templates.get("templates").and_then(Value::as_array).cloned().unwrap_or_default();
    for t in &templates {
        if let Some(units) = t.get("units").and_then(Value::as_array) {
            for u in units {
                let slot = json!({
                    "form_id": sv(t, "form_id"), "unit_id": sv(u, "unit_id"),
                    "path": format!("units.{}", sv(u, "unit_id")), "template_id": sv(t, "id")
                });
                if let Ok(res) = resolve_slot(&ctx, &slot) {
                    let d = sv(&res, "slot_digest").to_string();
                    if seen.insert(d) {
                        out.push(res);
                    }
                }
            }
        }
    }
    let forms = ctx.forms.get("forms").and_then(Value::as_array).cloned().unwrap_or_default();
    for g in &ctx.graphs {
        let gid = sv(g, "id");
        if let Some(gf) = &graph_filter {
            if gid != gf {
                continue;
            }
        }
        let Some(ps) = g.get("placements").and_then(Value::as_array) else { continue };
        for p in ps {
            let form_id = sv(p, "form");
            let unit_id = sv(p, "unit_id");
            let path = sv(p, "path");
            if !forms.iter().any(|f| sv(f, "id") == form_id) {
                continue;
            }
            for t in &templates {
                if sv(t, "form_id") != form_id {
                    continue;
                }
                if !t.get("units").and_then(Value::as_array).map(|us| us.iter().any(|u| sv(u, "unit_id") == unit_id)).unwrap_or(false) {
                    continue;
                }
                let slot = json!({"form_id": form_id, "unit_id": unit_id, "path": path, "template_id": sv(t, "id")});
                if let Ok(res) = resolve_slot(&ctx, &slot) {
                    let d = sv(&res, "slot_digest").to_string();
                    if seen.insert(d) {
                        out.push(res);
                    }
                }
            }
        }
    }
    out.sort_by(|a, b| {
        (sv(a, "form_id"), sv(a, "unit_id"), sv(a, "path"), sv(a, "template_id"), sv(a, "mode"))
            .cmp(&(sv(b, "form_id"), sv(b, "unit_id"), sv(b, "path"), sv(b, "template_id"), sv(b, "mode")))
    });
    let tu = out.iter().filter(|r| sv(r, "mode") == "template_unit").count();
    let pl = out.len() - tu;
    let mut graphs_out: Vec<Value> = Vec::new();
    let mut valid_graphs = 0usize;
    for g in &ctx.graphs {
        let gid = sv(g, "id").to_string();
        if let Some(gf) = &graph_filter {
            if &gid != gf {
                continue;
            }
        }
        valid_graphs += 1;
        graphs_out.push(json!({
            "id": gid, "path": format!("{PROJECTIONS_DIR}/{}.json", sv(g, "id")),
            "placements": g.get("placements").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0),
            "valid": true
        }));
    }
    for b in &ctx.graph_bad {
        let bp = sv(b, "path").to_string();
        if let Some(gf) = &graph_filter {
            if !bp.contains(gf.as_str()) {
                continue;
            }
        }
        let gid = b.get("id").cloned().unwrap_or(Value::Null);
        graphs_out.push(json!({
            "id": if gid.is_null() { Value::Null } else { gid },
            "path": bp, "placements": 0, "valid": false, "error": sv(b, "error")
        }));
    }
    let mut report = Map::new();
    report.insert("schema".to_string(), json!("nf-slot-task-slots/1"));
    report.insert("root".to_string(), json!(root.as_ref().map(|p| p.to_string_lossy().replace('\\', "/"))));
    report.insert("count".to_string(), json!(out.len()));
    report.insert("slots".to_string(), json!(out));
    report.insert("counts".to_string(), json!({"template_units": tu, "placements": pl, "graphs": valid_graphs}));
    report.insert("graphs".to_string(), json!(graphs_out));
    let d = dg(&Value::Object(report.clone()));
    report.insert("slots_digest".to_string(), json!(d));
    let v = Value::Object(report);
    self_check(SLOTS_SCHEMA_NAME, &v)?;
    Ok((0, v))
}

pub fn slot_task_validate_op(req: &Value) -> OpOutcome {
    let Some(req_obj) = req.as_object() else {
        return Err(err("NF-STASK-001", "slot-task-validate 请求必须是 JSON object"));
    };
    let Some(task) = req_obj.get("task") else {
        return Err(err_at("NF-STASK-001", "$.task", "缺必填字段 task（nf-slot-task/1 草稿）"));
    };
    let root = req_root_opt(req)?;
    let ctx = Ctx::build(root.as_deref());
    let tc = validate_task(task, &ctx);
    let exit = if tc.valid { 0 } else { 1 };
    let report = validation_report(&tc, "draft", None);
    self_check(VALIDATE_SCHEMA_NAME, &report)?;
    Ok((exit, report))
}

pub fn slot_task_show_op(req: &Value) -> OpOutcome {
    let Some(req_obj) = req.as_object() else {
        return Err(err("NF-STASK-001", "slot-task-show 请求必须是 JSON object"));
    };
    let root = req_root(req)?;
    let id = opt_str_field(req, "id")?.map(str::trim).filter(|s| !s.is_empty()).map(str::to_string)
        .or_else(|| req_obj.get("task_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).map(str::to_string))
        .ok_or_else(|| err_at("NF-STASK-001", "$.id", "缺必填字段 id（st_<16hex>）"))?;
    let ctx = Ctx::build(Some(&root));
    let tc = load_task_check(&ctx, &root, &id)?;
    let report = validation_report(&tc, "stored", Some(format!("{TASKS_DIR}/{id}.json")));
    self_check(VALIDATE_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

pub fn slot_task_create_op(req: &Value) -> OpOutcome {
    let Some(req_obj) = req.as_object() else {
        return Err(err("NF-STASK-001", "slot-task-create 请求必须是 JSON object"));
    };
    let root = req_root(req)?;
    let confirm = req_obj.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm {
        return Err(err_at("NF-STASK-030", "$.confirm", "slot-task-create 被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写"));
    }
    let reason = req_obj.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-STASK-031", "$.reason", "slot-task-create 被拒绝：--reason 为空（写盘需显式原因）；零写"));
    }
    let Some(task) = req_obj.get("task") else {
        return Err(err_at("NF-STASK-001", "$.task", "缺必填字段 task（nf-slot-task/1 草稿）"));
    };
    let by = req_obj.get("by").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).unwrap_or("local").to_string();
    let at = opt_str_field(req, "at")?.map(str::trim).filter(|s| !s.is_empty()).map(str::to_string).unwrap_or_else(now_iso);
    let ctx = Ctx::build(Some(&root));
    let tc = validate_task(task, &ctx);
    if !tc.valid {
        let report = validation_report(&tc, "draft", None);
        self_check(VALIDATE_SCHEMA_NAME, &report)?;
        return Ok((1, report));
    }
    let mut stored_task = tc.task.clone().unwrap_or(Value::Null);
    if let Some(o) = stored_task.as_object_mut() {
        if !o.contains_key("created_at") {
            o.insert("created_at".to_string(), json!(at));
        }
        if !o.contains_key("by") {
            o.insert("by".to_string(), json!(by));
        }
    }
    self_check(TASK_SCHEMA_NAME, &stored_task)?;
    let id = sv(&stored_task, "id").to_string();
    let digest = sv(&stored_task, "task_digest").to_string();
    let rel = format!("{TASKS_DIR}/{id}.json");
    let path = root.join(TASKS_DIR).join(format!("{id}.json"));
    let mut already = false;
    if path.is_file() {
        let existing = read_json(&path).ok_or_else(|| err_at("NF-STASK-011", "$.id", format!("已存在 {rel} 但不是合法 JSON（已损坏）；不可变记录不覆盖")))?;
        if existing.get("task_digest").and_then(Value::as_str) != Some(digest.as_str()) || existing.get("id").and_then(Value::as_str) != Some(id.as_str()) {
            return Err(err_at("NF-STASK-011", "$.id", format!("已存在 {rel} 但 id/task_digest 不符（内容不同或损坏）；不可变记录不覆盖")));
        }
        let etc = validate_task(&existing, &ctx);
        if !etc.valid {
            return Err(err_at("NF-STASK-011", "$.id", format!("已存在 {rel} 但合同复核不过；不可变记录不覆盖（用 slot-task verify 定位）")));
        }
        already = true;
        stored_task = etc.task.unwrap_or(Value::Null);
    } else {
        atomic_write_json(&path, &stored_task).map_err(|e| CoreError::new("NF-STASK-034").with_message(format!("写任务 {rel} 失败：{}", e.message)).at("$.root"))?;
    }
    let slot = tc.slot.clone().unwrap_or(Value::Null);
    let receipt = json!({
        "schema": "nf-slot-task-operation/1",
        "action": "create",
        "ok": true,
        "already": already,
        "changed": !already,
        "confirm": true,
        "by": by,
        "reason": reason,
        "at": at,
        "task_id": id,
        "task_digest": digest,
        "task_path": rel,
        "task": stored_task,
        "slot": slot,
    });
    self_check(OPERATION_SCHEMA_NAME, &receipt)?;
    Ok((0, receipt))
}

pub fn slot_task_submit_op(req: &Value) -> OpOutcome {
    let Some(req_obj) = req.as_object() else {
        return Err(err("NF-STASK-001", "slot-task-submit 请求必须是 JSON object"));
    };
    let Some(output) = req_obj.get("output") else {
        return Err(err_at("NF-STASK-001", "$.output", "缺必填字段 output（AI 输出 JSON）"));
    };
    let root_opt = req_root_opt(req)?;
    let ctx = Ctx::build(root_opt.as_deref());
    let task = resolve_submit_task(req_obj, &ctx, root_opt.as_deref())?;
    let model = req_model(req)?;
    let at = opt_str_field(req, "at")?.map(str::trim).filter(|s| !s.is_empty()).map(str::to_string);
    let sub = build_submission(&task, output, model.as_ref(), at.as_deref());
    self_check(SUBMISSION_SCHEMA_NAME, &sub)?;
    let accepted = sv(&sub, "status") == "accepted";
    Ok((if accepted { 0 } else { 1 }, sub))
}

pub fn slot_task_accept_op(req: &Value) -> OpOutcome {
    let Some(req_obj) = req.as_object() else {
        return Err(err("NF-STASK-001", "slot-task-accept 请求必须是 JSON object"));
    };
    let root = req_root(req)?;
    let confirm = req_obj.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm {
        return Err(err_at("NF-STASK-032", "$.confirm", "slot-task-accept 被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写"));
    }
    let reason = req_obj.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-STASK-033", "$.reason", "slot-task-accept 被拒绝：--reason 为空（入稿需显式原因）；零写"));
    }
    let Some(output) = req_obj.get("output") else {
        return Err(err_at("NF-STASK-001", "$.output", "缺必填字段 output（AI 输出 JSON）"));
    };
    let id = req_obj.get("task_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).map(str::to_string)
        .ok_or_else(|| err_at("NF-STASK-001", "$.task_id", "缺必填字段 task_id（st_<16hex>；先 slot-task create）"))?;
    let by = req_obj.get("by").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).unwrap_or("local").to_string();
    let at = opt_str_field(req, "at")?.map(str::trim).filter(|s| !s.is_empty()).map(str::to_string).unwrap_or_else(now_iso);
    let model = req_model(req)?;
    let ctx = Ctx::build(Some(&root));
    let tc = load_task_check(&ctx, &root, &id)?;
    let task = tc.task.clone().unwrap_or(Value::Null);
    let resolution = tc.slot.clone().unwrap_or(Value::Null);
    let sub = build_submission(&task, output, model.as_ref(), Some(&at));
    if sv(&sub, "status") != "accepted" {
        self_check(SUBMISSION_SCHEMA_NAME, &sub)?;
        return Ok((1, sub));
    }
    let sub_id = sv(&sub, "id").to_string();
    let sub_digest = sv(&sub, "submission_digest").to_string();
    let sub_rel = format!("{SUBMISSIONS_DIR}/{sub_id}.json");
    let sub_path = root.join(SUBMISSIONS_DIR).join(format!("{sub_id}.json"));
    let mut sub_record = sub.clone();
    if sub_path.is_file() {
        let existing = read_json(&sub_path).ok_or_else(|| err_at("NF-STASK-011", "$.submission_id", format!("已存在 {sub_rel} 但不是合法 JSON（损坏）；不可变记录不覆盖")))?;
        if existing.get("submission_digest").and_then(Value::as_str) != Some(sub_digest.as_str()) || existing.get("id").and_then(Value::as_str) != Some(sub_id.as_str()) {
            return Err(err_at("NF-STASK-011", "$.submission_id", format!("已存在 {sub_rel} 但 id/submission_digest 不符（内容不同或损坏）；不可变记录不覆盖")));
        }
        sub_record = existing;
    } else {
        atomic_write_json(&sub_path, &sub_record).map_err(|e| CoreError::new("NF-STASK-034").with_message(format!("写 submission {sub_rel} 失败：{}", e.message)).at("$.root"))?;
    }
    let mut acc = build_acceptance(&task, &resolution, &sub_record, &at, &by, &reason);
    let acc_id = sv(&acc, "id").to_string();
    let acc_digest = sv(&acc, "acceptance_digest").to_string();
    let acc_rel = format!("{ACCEPTANCES_DIR}/{acc_id}.json");
    let acc_path = root.join(ACCEPTANCES_DIR).join(format!("{acc_id}.json"));
    let mut already = false;
    if acc_path.is_file() {
        let existing = read_json(&acc_path).ok_or_else(|| err_at("NF-STASK-011", "$.acceptance_id", format!("已存在 {acc_rel} 但不是合法 JSON（损坏）；不可变记录不覆盖")))?;
        if existing.get("acceptance_digest").and_then(Value::as_str) != Some(acc_digest.as_str()) || existing.get("id").and_then(Value::as_str) != Some(acc_id.as_str()) {
            return Err(err_at("NF-STASK-011", "$.acceptance_id", format!("已存在 {acc_rel} 但 id/acceptance_digest 不符（内容不同或损坏）；不可变记录不覆盖")));
        }
        already = true;
        acc = existing;
    } else {
        atomic_write_json(&acc_path, &acc).map_err(|e| CoreError::new("NF-STASK-034").with_message(format!("写 acceptance {acc_rel} 失败：{}", e.message)).at("$.root"))?;
    }
    let receipt = json!({
        "schema": "nf-slot-task-operation/1",
        "action": "accept",
        "ok": true,
        "already": already,
        "changed": !already,
        "confirm": true,
        "by": by,
        "reason": reason,
        "at": at,
        "task_id": id,
        "task_digest": sv(&task, "task_digest"),
        "task": task,
        "slot": resolution,
        "submission_id": sub_id,
        "submission_digest": sub_digest,
        "submission_path": sub_rel,
        "submission": sub_record,
        "acceptance_id": acc_id,
        "acceptance_digest": acc_digest,
        "acceptance_path": acc_rel,
        "acceptance": acc,
    });
    self_check(OPERATION_SCHEMA_NAME, &receipt)?;
    Ok((0, receipt))
}

// ---------------------------------------------------------------- verify / chain

struct SubCheck {
    valid: bool,
    issues: Vec<Value>,
}

fn verify_submission_record(rec: &Value, task: Option<&Value>, _ctx: &Ctx) -> SubCheck {
    let mut issues: Vec<Value> = Vec::new();
    let iv = validate(SUBMISSION_SCHEMA_NAME, rec);
    let schema_ok = iv.is_empty();
    for i in &iv {
        issues.push(issue("NF-STASK-024", &i.path, format!("submission schema 不合法：{}", i.message), "恢复原 submission 记录；不要手改；如输出已改请重新 slot-task accept"));
    }
    let declared = sv(rec, "submission_digest").to_string();
    let computed = submission_digest_of(rec);
    let digest_match = !declared.is_empty() && declared == computed;
    if schema_ok && !digest_match {
        issues.push(issue("NF-STASK-024", "$.submission_digest", format!("submission_digest 复算不符（声明 {declared}，复算 {computed}）：记录被改"), "不要手改 slot-task-submissions/*.json；重新 slot-task accept 生成"));
    }
    if schema_ok {
        let id = sv(rec, "id");
        let expect_id = format!("sub_{}", &computed[..16.min(computed.len())]);
        if id != expect_id {
            issues.push(issue("NF-STASK-024", "$.id", format!("submission id 与摘要不符（声明 {id}，期望 {expect_id}）"), "恢复原记录或重新 accept"));
        }
        if let Some(t) = task {
            if sv(rec, "task_id") != sv(t, "id") || sv(rec, "task_digest") != sv(t, "task_digest") {
                issues.push(issue("NF-STASK-023", "$.task_digest", format!("submission 绑定 task_id/task_digest 与任务不符（submission {} / {}，任务 {} / {}）", sv(rec, "task_id"), sv(rec, "task_digest"), sv(t, "id"), sv(t, "task_digest")), "按当前任务重新 submit/accept；submission 不能跨任务复用"));
            } else {
                let output = rec.get("output").cloned().unwrap_or(Value::Null);
                let (ri, _rc, accepted) = evaluate_output(t, &output);
                let recomputed = if accepted { "accepted" } else { "rejected" };
                if sv(rec, "status") != recomputed {
                    issues.push(issue("NF-STASK-024", "$.status", format!("submission.status={} 与按任务重算的判定 {} 不一致（被改或输出失效）", sv(rec, "status"), recomputed), "不要改 status；用当前输出重新 submit/accept"));
                }
                if sv(rec, "status") == "accepted" && !accepted {
                    for x in ri.iter().take(3) {
                        issues.push(x.clone());
                    }
                }
            }
        }
    }
    SubCheck { valid: issues.is_empty(), issues }
}

fn verify_acceptance_record(acc: &Value, task: &Value, subs: &BTreeMap<String, Value>, ctx: &Ctx, resolution: &Value) -> SubCheck {
    let mut issues: Vec<Value> = Vec::new();
    let iv = validate(ACCEPTANCE_SCHEMA_NAME, acc);
    if let Some(i) = iv.first() {
        issues.push(issue("NF-STASK-025", &i.path, format!("acceptance schema 不合法：{}", i.message), "恢复原 acceptance 记录；不要手改"));
        return SubCheck { valid: false, issues };
    }
    let computed = acceptance_digest_of(acc);
    let declared = sv(acc, "acceptance_digest").to_string();
    if declared != computed {
        issues.push(issue("NF-STASK-025", "$.acceptance_digest", format!("acceptance_digest 复算不符（声明 {declared}，复算 {computed}）：记录被改"), "不要手改 slot-task-acceptances/*.json；重新 slot-task accept 生成"));
    }
    let expect_id = format!("acc_{}", &computed[..16.min(computed.len())]);
    if sv(acc, "id") != expect_id {
        issues.push(issue("NF-STASK-025", "$.id", format!("acceptance id 与摘要不符（声明 {}，期望 {expect_id}）", sv(acc, "id")), "恢复原记录或重新 accept"));
    }
    if sv(acc, "task_id") != sv(task, "id") || sv(acc, "task_digest") != sv(task, "task_digest") {
        issues.push(issue("NF-STASK-025", "$.task_digest", "acceptance 绑定的 task_id/task_digest 与任务不符（被改/串单）", "重新 slot-task accept 生成"));
    }
    if acc.get("slot") != task.get("slot") {
        issues.push(issue("NF-STASK-025", "$.slot", "acceptance.slot 与任务 slot 不符", "重新 slot-task accept 生成"));
    }
    if sv(acc, "slot_digest") != sv(resolution, "slot_digest") {
        issues.push(issue("NF-STASK-025", "$.slot_digest", "acceptance.slot_digest 与当前槽位解析不符（模板/placement 已变）", "用当前槽位重新 validate/create/accept"));
    }
    let sid = sv(acc, "submission_id");
    match subs.get(sid) {
        None => issues.push(issue("NF-STASK-026", "$.submission_id", format!("acceptance 引用的 submission {sid} 不存在（链断）"), "恢复被引用 submission 记录，或重新 slot-task accept")),
        Some(sub) => {
            if sv(sub, "submission_digest") != sv(acc, "submission_digest") {
                issues.push(issue("NF-STASK-026", "$.submission_digest", format!("acceptance.submission_digest 与 {sid} 记录不符（链断/被改）"), "恢复原 submission 或重新 accept"));
            } else if sv(sub, "status") != "accepted" {
                issues.push(issue("NF-STASK-027", "$.status", format!("acceptance 指向的 submission {sid} status={}（不是 accepted）；无效入稿", sv(sub, "status")), "只有 schema+constraints+acceptance 全过的 submission 才可 accepted；重新 slot-task accept"));
            } else {
                let sc = verify_submission_record(sub, Some(task), ctx);
                if !sc.valid {
                    issues.push(issue("NF-STASK-027", "$.submission_id", format!("acceptance 指向的 submission {sid} 重算验收不过（被改/无效入稿）"), "重新 slot-task accept 生成"));
                    for x in sc.issues.into_iter().take(3) {
                        issues.push(x);
                    }
                }
                if sv(sub, "output_digest") != sv(acc, "output_digest") {
                    issues.push(issue("NF-STASK-025", "$.output_digest", "acceptance.output_digest 与 submission.output_digest 不符", "恢复原记录或重新 accept"));
                }
            }
        }
    }
    SubCheck { valid: issues.is_empty(), issues }
}

fn scan_json_dir(dir: &Path) -> (Vec<(String, Value)>, Vec<(String, String)>) {
    let mut ok: Vec<(String, Value)> = Vec::new();
    let mut bad: Vec<(String, String)> = Vec::new();
    let mut names: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(dir) {
        for e in rd.flatten() {
            let p = e.path();
            if p.is_file() {
                if let Some(n) = p.file_name().and_then(|x| x.to_str()) {
                    if n.ends_with(".json") {
                        names.push(n.to_string());
                    }
                }
            }
        }
    }
    names.sort();
    let dname = dir.file_name().and_then(|x| x.to_str()).unwrap_or("");
    for n in names {
        let rel = format!("{dname}/{n}");
        match read_json(&dir.join(&n)) {
            Some(v) if v.is_object() => ok.push((rel, v)),
            Some(_) => bad.push((rel, "顶层不是 JSON object".to_string())),
            None => bad.push((rel, "不是合法 JSON".to_string())),
        }
    }
    (ok, bad)
}

fn chain_report(ctx: &Ctx, root: &Path, task: &Value, resolution: &Value) -> Value {
    let mut issues: Vec<Value> = Vec::new();
    let task_id = sv(task, "id").to_string();
    let task_digest = sv(task, "task_digest").to_string();
    let mut subs_by_id: BTreeMap<String, Value> = BTreeMap::new();
    let mut sub_summaries: Vec<Value> = Vec::new();
    let (mut parsed_subs, bad_subs) = scan_json_dir(&root.join(SUBMISSIONS_DIR));
    parsed_subs.sort_by(|a, b| a.0.cmp(&b.0));
    for (rel, errmsg) in &bad_subs {
        issues.push(issue("NF-STASK-024", rel, format!("slot-task-submissions 下有坏记录：{errmsg}"), "恢复或移除损坏记录；不要手改"));
    }
    for (rel, rec) in parsed_subs {
        if sv(&rec, "task_id") != task_id {
            continue;
        }
        if let Some(sid) = rec.get("id").and_then(Value::as_str) {
            subs_by_id.entry(sid.to_string()).or_insert_with(|| rec.clone());
            let fname = rel.rsplit('/').next().unwrap_or("");
            if fname != format!("{sid}.json") {
                issues.push(issue("NF-STASK-024", &rel, format!("submission 文件名与 id 不符（文件名 {fname}，记录 id {sid}）"), "文件名应为 <submission_id>.json"));
            }
        }
        let sc = verify_submission_record(&rec, Some(task), ctx);
        for x in &sc.issues {
            issues.push(x.clone());
        }
        sub_summaries.push(json!({
            "id": rec.get("id").cloned().unwrap_or(Value::Null),
            "submission_digest": rec.get("submission_digest").cloned().unwrap_or(Value::Null),
            "status": rec.get("status").cloned().unwrap_or(Value::Null),
            "output_digest": rec.get("output_digest").cloned().unwrap_or(Value::Null),
            "valid": sc.valid,
            "issues_count": sc.issues.len(),
            "path": rel,
            "model": rec.get("model").cloned().unwrap_or(Value::Null),
            "submitted_at": rec.get("submitted_at").cloned().unwrap_or(Value::Null),
        }));
    }
    // Include submissions addressed by acceptances even if their record was missing from the map above (already flagged).
    let (mut parsed_accs, bad_accs) = scan_json_dir(&root.join(ACCEPTANCES_DIR));
    parsed_accs.sort_by(|a, b| a.0.cmp(&b.0));
    for (rel, errmsg) in &bad_accs {
        issues.push(issue("NF-STASK-025", rel, format!("slot-task-acceptances 下有坏记录：{errmsg}"), "恢复或移除损坏记录；不要手改"));
    }
    let mut valid_accs: Vec<Value> = Vec::new();
    for (rel, rec) in parsed_accs {
        if sv(&rec, "task_id") != task_id {
            continue;
        }
        let ac = verify_acceptance_record(&rec, task, &subs_by_id, ctx, resolution);
        for x in &ac.issues {
            issues.push(x.clone());
        }
        if let Some(aid) = rec.get("id").and_then(Value::as_str) {
            let fname = rel.rsplit('/').next().unwrap_or("");
            if fname != format!("{aid}.json") {
                issues.push(issue("NF-STASK-025", &rel, format!("acceptance 文件名与 id 不符（文件名 {fname}，记录 id {aid}）"), "文件名应为 <acceptance_id>.json"));
            }
        }
        if ac.valid {
            valid_accs.push(rec.clone());
        }
    }
    valid_accs.sort_by(|a, b| sv(a, "id").cmp(sv(b, "id")));
    let acceptance = valid_accs.first().cloned().unwrap_or(Value::Null);
    let accepted = !valid_accs.is_empty();
    let mut m = Map::new();
    m.insert("schema".to_string(), json!("nf-slot-task-chain/1"));
    m.insert("task_id".to_string(), json!(task_id));
    m.insert("task_digest".to_string(), json!(task_digest));
    m.insert("task".to_string(), task.clone());
    m.insert("slot".to_string(), resolution.clone());
    m.insert("submissions".to_string(), json!(sub_summaries));
    m.insert("accepted".to_string(), json!(accepted));
    m.insert("acceptance".to_string(), acceptance);
    m.insert("issues".to_string(), json!(issues));
    let cd = dg(&Value::Object(m.clone()));
    m.insert("chain_digest".to_string(), json!(cd));
    Value::Object(m)
}

pub fn slot_task_chain_op(req: &Value) -> OpOutcome {
    let Some(req_obj) = req.as_object() else {
        return Err(err("NF-STASK-001", "slot-task-chain 请求必须是 JSON object"));
    };
    let root = req_root(req)?;
    let id = req_obj.get("task_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).map(str::to_string)
        .ok_or_else(|| err_at("NF-STASK-001", "$.task_id", "缺必填字段 task_id"))?;
    let ctx = Ctx::build(Some(&root));
    let tc = load_task_check(&ctx, &root, &id)?;
    let task = tc.task.unwrap_or(Value::Null);
    let resolution = tc.slot.unwrap_or(Value::Null);
    let chain = chain_report(&ctx, &root, &task, &resolution);
    self_check(CHAIN_SCHEMA_NAME, &chain)?;
    let ok = chain.get("issues").and_then(Value::as_array).map(|a| a.is_empty()).unwrap_or(false);
    Ok((if ok { 0 } else { 1 }, chain))
}

pub fn slot_task_list_op(req: &Value) -> OpOutcome {
    let root = req_root(req)?;
    let ctx = Ctx::build(Some(&root));
    let root_s = root.to_string_lossy().replace('\\', "/");
    let (mut task_files, bad_tasks) = scan_json_dir(&root.join(TASKS_DIR));
    let (mut sub_files, bad_subs) = scan_json_dir(&root.join(SUBMISSIONS_DIR));
    let (mut acc_files, bad_accs) = scan_json_dir(&root.join(ACCEPTANCES_DIR));
    task_files.sort_by(|a, b| a.0.cmp(&b.0));
    sub_files.sort_by(|a, b| a.0.cmp(&b.0));
    acc_files.sort_by(|a, b| a.0.cmp(&b.0));
    let mut invalid: Vec<Value> = Vec::new();
    for (rel, msg) in &bad_tasks {
        invalid.push(json!({"path": rel, "code": "NF-STASK-012", "message": format!("任务记录不是合法 JSON：{msg}")}));
    }
    for (rel, msg) in &bad_subs {
        invalid.push(json!({"path": rel, "code": "NF-STASK-024", "message": format!("submission 记录坏：{msg}")}));
    }
    for (rel, msg) in &bad_accs {
        invalid.push(json!({"path": rel, "code": "NF-STASK-025", "message": format!("acceptance 记录坏：{msg}")}));
    }
    let mut tasks: Vec<Value> = Vec::new();
    for (rel, raw) in &task_files {
        let fname = rel.rsplit('/').next().unwrap_or("");
        let stem = fname.strip_suffix(".json").unwrap_or(fname);
        let tc = validate_task(raw, &ctx);
        if !valid_task_id(stem) || raw.get("id").and_then(Value::as_str) != Some(stem) || !tc.valid {
            let code = tc.issues.first().map(|i| sv(i, "code").to_string()).filter(|s| !s.is_empty()).unwrap_or_else(|| "NF-STASK-012".to_string());
            let msg = if raw.get("id").and_then(Value::as_str) != Some(stem) {
                format!("文件名 {fname} 与记录 id 不符")
            } else {
                tc.issues.first().map(|i| format!("{}: {}", sv(i, "path"), sv(i, "message"))).unwrap_or_else(|| "任务复核不过".to_string())
            };
            invalid.push(json!({"path": rel, "code": code, "message": msg}));
            continue;
        }
        let task = tc.task.clone().unwrap_or(Value::Null);
        let tid = sv(&task, "id").to_string();
        let td = sv(&task, "task_digest").to_string();
        let resolution = tc.slot.clone().unwrap_or(Value::Null);
        let mut sub_count = 0usize;
        let mut valid_subs: BTreeMap<String, Value> = BTreeMap::new();
        for (srel, s) in &sub_files {
            if sv(s, "task_id") != tid {
                continue;
            }
            let sc = verify_submission_record(s, Some(&task), &ctx);
            if sc.valid {
                sub_count += 1;
                if let Some(sid) = s.get("id").and_then(Value::as_str) {
                    valid_subs.insert(sid.to_string(), s.clone());
                }
            } else if let Some(first) = sc.issues.first() {
                invalid.push(json!({"path": srel, "code": sv(first, "code"), "message": sv(first, "message")}));
            }
        }
        let mut accepted = false;
        let mut acceptance_id: Option<String> = None;
        for (arel, a) in &acc_files {
            if sv(a, "task_id") != tid {
                continue;
            }
            let ac = verify_acceptance_record(a, &task, &valid_subs, &ctx, &resolution);
            if ac.valid {
                accepted = true;
                if acceptance_id.is_none() {
                    acceptance_id = a.get("id").and_then(Value::as_str).map(str::to_string);
                }
            } else if let Some(first) = ac.issues.first() {
                invalid.push(json!({"path": arel, "code": sv(first, "code"), "message": sv(first, "message")}));
            }
        }
        tasks.push(json!({
            "id": tid, "task_digest": td,
            "title": task.get("title").cloned().unwrap_or(Value::Null),
            "slot": task.get("slot").cloned().unwrap_or(Value::Null),
            "valid": true, "issues_count": 0,
            "submissions_count": sub_count,
            "accepted": accepted, "acceptance_id": acceptance_id,
            "path": rel,
            "created_at": task.get("created_at").cloned().unwrap_or(Value::Null),
        }));
    }
    tasks.sort_by(|a, b| sv(a, "id").cmp(sv(b, "id")));
    invalid.sort_by(|a, b| sv(a, "path").cmp(&sv(b, "path")));
    let mut m = Map::new();
    m.insert("schema".to_string(), json!("nf-slot-task-list/1"));
    m.insert("root".to_string(), json!(root_s));
    m.insert("count".to_string(), json!(tasks.len()));
    m.insert("tasks".to_string(), json!(tasks));
    m.insert("invalid".to_string(), json!(invalid));
    let d = dg(&Value::Object(m.clone()));
    m.insert("list_digest".to_string(), json!(d));
    let v = Value::Object(m);
    self_check(LIST_SCHEMA_NAME, &v)?;
    Ok((0, v))
}

pub fn slot_task_verify_op(req: &Value) -> OpOutcome {
    let Some(req_obj) = req.as_object() else {
        return Err(err("NF-STASK-001", "slot-task-verify 请求必须是 JSON object"));
    };
    let root_opt = req_root_opt(req)?;
    let ctx = Ctx::build(root_opt.as_deref());
    let mut kind = "task";
    let mut issues: Vec<Value> = Vec::new();
    let mut id: Option<String> = None;
    let mut digest: Option<String> = None;
    let mut declared: Option<String> = None;
    let mut digest_match: Option<bool> = None;
    let mut schema_ok: Option<bool> = None;
    let mut slot_resolves: Option<bool> = None;
    let mut stale: Option<bool> = None;
    let mut checked: Option<u64> = None;

    if let Some(sub) = req_obj.get("submission") {
        kind = "submission";
        let task = if let Some(t) = req_obj.get("task") {
            validate_task(t, &ctx).task
        } else if let Some(r) = &root_opt {
            let tid = sub.get("task_id").and_then(Value::as_str).unwrap_or("");
            if valid_task_id(tid) { load_task_check(&ctx, r, tid).ok().and_then(|tc| tc.task) } else { None }
        } else {
            None
        };
        schema_ok = Some(validate(SUBMISSION_SCHEMA_NAME, sub).is_empty());
        let computed = submission_digest_of(sub);
        declared = sub.get("submission_digest").and_then(Value::as_str).map(str::to_string);
        digest_match = Some(declared.as_deref() == Some(computed.as_str()));
        digest = Some(computed.clone());
        id = sub.get("id").and_then(Value::as_str).map(str::to_string);
        if let Some(t) = &task {
            let sc = verify_submission_record(sub, Some(t), &ctx);
            issues.extend(sc.issues);
            slot_resolves = Some(true);
        } else {
            issues.push(issue("NF-STASK-023", "$.task_id", "无法解析 submission 绑定的任务（缺 root/task，或任务不存在/被改/槽位失效）", "给 root 与已存任务，或同时给 task；先用 slot-task show 复核任务"));
        }
    } else if let Some(acc) = req_obj.get("acceptance") {
        kind = "acceptance";
        schema_ok = Some(validate(ACCEPTANCE_SCHEMA_NAME, acc).is_empty());
        let computed = acceptance_digest_of(acc);
        declared = acc.get("acceptance_digest").and_then(Value::as_str).map(str::to_string);
        digest_match = Some(declared.as_deref() == Some(computed.as_str()));
        digest = Some(computed.clone());
        id = acc.get("id").and_then(Value::as_str).map(str::to_string);
        if let Some(r) = &root_opt {
            let tid = acc.get("task_id").and_then(Value::as_str).unwrap_or("");
            match load_task_check(&ctx, r, tid) {
                Ok(tc) => {
                    let task = tc.task.unwrap_or(Value::Null);
                    let resolution = tc.slot.unwrap_or(Value::Null);
                    slot_resolves = Some(true);
                    let (subs, _bad) = scan_json_dir(&r.join(SUBMISSIONS_DIR));
                    let mut map: BTreeMap<String, Value> = BTreeMap::new();
                    for (_, v) in subs {
                        if let Some(s) = v.get("id").and_then(Value::as_str) {
                            map.insert(s.to_string(), v);
                        }
                    }
                    let ac = verify_acceptance_record(acc, &task, &map, &ctx, &resolution);
                    issues.extend(ac.issues);
                }
                Err(e) => {
                    slot_resolves = Some(false);
                    issues.push(issue(e.code.as_str(), "$.task_id", format!("acceptance 绑定的任务无法加载/复核：{}", e.message), "恢复任务文件或重新 slot-task accept"));
                }
            }
        } else {
            issues.push(issue("NF-STASK-001", "$.root", "复核 acceptance 需要 root（加载任务与 submission 链）", "加 root"));
        }
    } else if req_obj.get("task").is_some() || req_obj.get("task_id").is_some() {
        if let Some(t) = req_obj.get("task") {
            kind = "task";
            let tc = validate_task(t, &ctx);
            slot_resolves = Some(tc.slot.is_some());
            schema_ok = Some(validate(TASK_SCHEMA_NAME, t).is_empty());
            let computed = task_digest_of(t);
            declared = t.get("task_digest").and_then(Value::as_str).map(str::to_string);
            digest_match = Some(declared.as_deref() == Some(computed.as_str()));
            digest = Some(computed);
            id = tc.task_id.clone();
            if !tc.issues.is_empty() && tc.issues.iter().any(|i| sv(i, "code") == "NF-STASK-003" || sv(i, "code") == "NF-STASK-013" || sv(i, "code") == "NF-STASK-014") {
                stale = Some(true);
            }
            issues.extend(tc.issues);
        } else {
            let root = root_opt.clone().ok_or_else(|| err_at("NF-STASK-001", "$.root", "按 task_id 复核需要 root"))?;
            let tid = req_obj.get("task_id").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
            if tid.is_empty() {
                return Err(err_at("NF-STASK-001", "$.task_id", "task_id 不能为空"));
            }
            match load_task_check(&ctx, &root, &tid) {
                Ok(tc) => {
                    kind = "chain";
                    let task = tc.task.unwrap_or(Value::Null);
                    let resolution = tc.slot.unwrap_or(Value::Null);
                    id = task.get("id").and_then(Value::as_str).map(str::to_string);
                    digest = task.get("task_digest").and_then(Value::as_str).map(str::to_string);
                    declared = digest.clone();
                    digest_match = Some(true);
                    schema_ok = Some(true);
                    slot_resolves = Some(true);
                    let chain = chain_report(&ctx, &root, &task, &resolution);
                    let sub_n = chain.get("submissions").and_then(Value::as_array).map(|a| a.len() as u64).unwrap_or(0);
                    let acc_n = if chain.get("acceptance").map(|a| !a.is_null()).unwrap_or(false) { 1 } else { 0 };
                    checked = Some(sub_n + acc_n + 1);
                    if let Some(a) = chain.get("issues").and_then(Value::as_array) {
                        issues.extend(a.iter().cloned());
                    }
                }
                Err(e) => {
                    kind = "chain";
                    id = Some(tid.clone());
                    let code: String = if e.code == "NF-STASK-010" { "NF-STASK-010".to_string() } else if e.code == "NF-STASK-013" || e.code == "NF-STASK-014" { e.code.clone() } else { "NF-STASK-012".to_string() };
                    issues.push(issue(&code, "$.task_id", format!("已存任务无法作为链锚点：{}", e.message), "恢复任务文件或重新 slot-task create/validate"));
                    schema_ok = Some(false);
                    digest_match = Some(false);
                    slot_resolves = Some(false);
                    if e.code == "NF-STASK-013" || e.code == "NF-STASK-014" || e.code == "NF-STASK-009" {
                        stale = Some(true);
                    }
                }
            }
        }
    } else {
        return Err(err_at("NF-STASK-001", "$", "slot-task-verify 需要 task / (task_id+root) / submission / acceptance 之一"));
    }
    let ok = issues.is_empty();
    let mut m = Map::new();
    m.insert("schema".to_string(), json!("nf-slot-task-verify/1"));
    m.insert("kind".to_string(), json!(kind));
    m.insert("ok".to_string(), json!(ok));
    m.insert("verdict".to_string(), json!(if ok { "pass" } else { "fail" }));
    m.insert("issues".to_string(), json!(issues));
    m.insert("id".to_string(), json!(id));
    m.insert("digest".to_string(), json!(digest));
    m.insert("declared_digest".to_string(), json!(declared));
    m.insert("digest_match".to_string(), json!(digest_match));
    m.insert("schema_ok".to_string(), json!(schema_ok));
    m.insert("slot_resolves".to_string(), json!(slot_resolves));
    m.insert("stale".to_string(), json!(stale));
    m.insert("checked".to_string(), json!(checked));
    let d = dg(&Value::Object(m.clone()));
    m.insert("verify_digest".to_string(), json!(d));
    let v = Value::Object(m);
    self_check(VERIFY_SCHEMA_NAME, &v)?;
    Ok((if ok { 0 } else { 1 }, v))
}
