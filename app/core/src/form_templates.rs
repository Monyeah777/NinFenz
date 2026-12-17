//! V6-34 形态模板与样例（nf-form-template/1 · nf-form-sample/1）：
//! - 以 V6-29 交付形态为 key 的模板库 + 完整起手样例；内置 longform/cards/qa 各 ≥1 套，域包可带
//!   &lt;root&gt;/domain_packs/installed/&lt;pack&gt;/templates/*.json 与 samples/*.json（纯数据，不改核心即可新增形态带模板）。
//! - 模板/样例都是数据，不含脚本/eval；summary/digest 可复算；冲突/坏数据 fail-closed 不进可用列表。
//! - 写面：form-template-start（以模板建新 nf-production-order/1，带 delivery_form + form_origin，模板/样例只读不被修改）、
//!   form-sample-open（把样例内嵌订单写入本机 store，不覆盖不同内容的旧单）、form-sample-export（真实走 V6-10 export
//!   产出 md/html/docx/... + manifest，带 sample→output 摘要链）。三个写 op 都要求 confirm=true（MCP 另走 consent+grant）。
//! - 读面：form-sample-verify 在临时目录真实 export 一次并比对 expected.outputs（清掉临时文件，不写用户数据根）。

use crate::canonical::{canonical_bytes, digest_value, sha256_hex};
use crate::delivery_form::{build_registry as build_form_registry, validate_delivery, SUPPORTED_TARGET_FORMATS};
use crate::error::CoreError;
use crate::ops::{opt_bool, opt_str, req_str};
use crate::production_order as po;
use crate::schema::{validate, SchemaIssue};
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const ERROR_CODES: [&str; 20] = [
    "NF-FT-001", "NF-FT-002", "NF-FT-003", "NF-FT-004", "NF-FT-005",
    "NF-FT-006", "NF-FT-007", "NF-FT-008", "NF-FT-009", "NF-FT-010",
    "NF-FT-011", "NF-FT-012", "NF-FT-013", "NF-FT-014", "NF-FT-015",
    "NF-FT-016", "NF-FT-017", "NF-FT-018", "NF-FT-019", "NF-FT-020",
];

const BUILTIN_TEMPLATES: [(&str, &str); 3] = [
    ("tmpl_longform_start", include_str!("../../fixtures/form-templates/tmpl_longform_start.json")),
    ("tmpl_cards_start", include_str!("../../fixtures/form-templates/tmpl_cards_start.json")),
    ("tmpl_qa_start", include_str!("../../fixtures/form-templates/tmpl_qa_start.json")),
];
const BUILTIN_SAMPLES: [(&str, &str); 3] = [
    ("sample_longform_cost_brief", include_str!("../../fixtures/form-samples/sample_longform_cost_brief.json")),
    ("sample_cards_cost_cards", include_str!("../../fixtures/form-samples/sample_cards_cost_cards.json")),
    ("sample_qa_cost_faq", include_str!("../../fixtures/form-samples/sample_qa_cost_faq.json")),
];
const MAX_TEMPLATE_BYTES: u64 = 256 * 1024;
const MAX_SAMPLE_BYTES: u64 = 2 * 1024 * 1024;

fn err(code: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message)
}

fn issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "path": path, "unit_id": Value::Null, "message": message.into(), "fix": fix.into()})
}

fn schema_issues(issues: &[SchemaIssue], schema_name: &str, fix: &str) -> Vec<Value> {
    issues.iter().map(|i| issue(
        "schema_invalid", &i.path,
        format!("{} schema 不合法：{}", schema_name, i.message), fix,
    )).collect()
}

fn parse_obj(text: &str) -> Option<Value> {
    serde_json::from_str::<Value>(text).ok().filter(|v| v.is_object())
}

fn now_iso() -> String {
    let secs = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0);
    let days = secs.div_euclid(86400);
    let rem = secs.rem_euclid(86400);
    let (h, mi, s) = (rem / 3600, (rem % 3600) / 60, rem % 60);
    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!("{y:04}-{m:02}-{d:02}T{h:02}:{mi:02}:{s:02}Z")
}

// ---------------------------------------------------------------- digests / source

/// template_digest：除 source/template_digest 外全部内容的 canonical sha256。
pub fn template_digest_of(t: &Value) -> Result<String, CoreError> {
    let mut m = t.as_object().cloned().unwrap_or_default();
    m.remove("source");
    m.remove("template_digest");
    digest_value(&Value::Object(m))
}

/// sample_digest：除 source/sample_digest 外全部内容的 canonical sha256。
pub fn sample_digest_of(s: &Value) -> Result<String, CoreError> {
    let mut m = s.as_object().cloned().unwrap_or_default();
    m.remove("source");
    m.remove("sample_digest");
    digest_value(&Value::Object(m))
}

fn builtin_source(path: &str) -> Value {
    json!({"kind": "builtin", "pack_id": "builtin", "pack_version": "builtin", "pack_digest": null,
           "path": path, "file_digest": null})
}

fn source_brief(s: &Value) -> Value {
    json!({"kind": s["kind"], "pack_id": s["pack_id"], "pack_version": s["pack_version"],
           "pack_digest": s["pack_digest"], "path": s["path"]})
}

// ---------------------------------------------------------------- domain pack scan

fn scan_domain_json(root: &Path, subdir: &str, max_bytes: u64) -> (Vec<(Value, Value)>, Vec<Value>) {
    let mut out: Vec<(Value, Value)> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let installed = root.join("domain_packs").join("installed");
    if !installed.is_dir() {
        return (out, invalid);
    }
    let catalog: Option<Value> = fs::read(root.join("domain_packs").join("catalog.json")).ok()
        .and_then(|b| serde_json::from_slice(&b).ok());
    let mut dirs: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(&installed) {
        for ent in rd.flatten() {
            if ent.path().is_dir() {
                if let Some(name) = ent.file_name().to_str() {
                    dirs.push(name.to_string());
                }
            }
        }
    }
    dirs.sort();
    for pack in dirs {
        let ddir = installed.join(&pack).join(subdir);
        if !ddir.is_dir() {
            continue;
        }
        let (pack_version, pack_digest) = catalog.as_ref().and_then(|c| c.get("entries")).and_then(Value::as_array)
            .and_then(|es| es.iter().find(|e| e.get("pack_id").and_then(Value::as_str) == Some(pack.as_str())))
            .map(|e| (
                e.get("version").and_then(Value::as_str).unwrap_or("").to_string(),
                e.get("digest").and_then(Value::as_str).or_else(|| e.get("tree_digest").and_then(Value::as_str)).map(str::to_string),
            ))
            .unwrap_or_else(|| ("".to_string(), None));
        let mut files: Vec<String> = Vec::new();
        if let Ok(rd) = fs::read_dir(&ddir) {
            for ent in rd.flatten() {
                let p = ent.path();
                if p.is_file() {
                    if let Some(name) = p.file_name().and_then(|x| x.to_str()) {
                        if name.ends_with(".json") {
                            files.push(name.to_string());
                        }
                    }
                }
            }
        }
        files.sort();
        for name in files {
            let rel = format!("{subdir}/{name}");
            let path = ddir.join(&name);
            let mut source = json!({"kind": "domain-pack", "pack_id": pack,
                "pack_version": if pack_version.is_empty() { Value::Null } else { json!(pack_version) },
                "pack_digest": if pack_digest.is_some() { json!(pack_digest.clone().unwrap()) } else { Value::Null },
                "path": rel, "file_digest": null});
            if fs::metadata(&path).map(|m| m.len() > max_bytes).unwrap_or(false) {
                invalid.push(json!({"id": null, "path": rel, "source": source, "code": "file_too_large",
                    "message": format!("{rel} 超过 {max_bytes} 字节上限（不读入）"), "fix": "拆小为数据声明；样例文档过长请分开存放/精简"}));
                continue;
            }
            let bytes = match fs::read(&path) {
                Ok(b) => b,
                Err(e) => {
                    invalid.push(json!({"id": null, "path": rel, "source": source, "code": "file_unreadable",
                        "message": format!("读取失败：{e}"), "fix": "检查文件权限"}));
                    continue;
                }
            };
            source["file_digest"] = json!(sha256_hex(&bytes));
            match serde_json::from_slice::<Value>(&bytes).ok().filter(|v| v.is_object()) {
                Some(v) => out.push((v, source)),
                None => invalid.push(json!({"id": null, "path": rel, "source": source, "code": "bad_json",
                    "message": format!("{rel} 不是合法 JSON object"), "fix": "修 JSON 语法/顶层 object；坏文件不进入注册表"})),
            }
        }
    }
    (out, invalid)
}

// ---------------------------------------------------------------- form lookup / helpers

fn resolve_form<'a>(freg: &'a Value, id: &str, version: &str) -> Result<&'a Value, Value> {
    if let Some(c) = freg["conflicts"].as_array().and_then(|a| a.iter().find(|c| c["id"].as_str() == Some(id))) {
        return Err(issue("form_conflict", "$.form_id",
            format!("交付形态 {id:?} 处于注册表冲突状态（{}），不可作为模板/样例所属形态", c["kind"].as_str().unwrap_or("conflict")),
            "先解决 form 注册表冲突（nf form list 的 conflicts）：换唯一 id 或移除冲突/覆盖内置的 form"));
    }
    let forms: &[Value] = freg["forms"].as_array().map(|v| v.as_slice()).unwrap_or(&[]);
    let mut any = false;
    for f in forms {
        if f["id"].as_str() == Some(id) {
            any = true;
            if f["version"].as_str() == Some(version) {
                return Ok(f);
            }
        }
    }
    if !any {
        let inv = freg["invalid"].as_array().map(|a| a.iter().any(|x| x["id"].as_str() == Some(id))).unwrap_or(false);
        if inv {
            return Err(issue("form_invalid", "$.form_id",
                format!("交付形态 {id:?} 的注册数据非法（见 form list 的 invalid），不能作为模板/样例所属形态"),
                "修该 form 数据使其通过 nf-delivery-form/1 + 语义校验后重试"));
        }
        return Err(issue("unknown_form", "$.form_id",
            format!("未知交付形态 {id:?}（未在 V6-29 注册表登记）"),
            "用 nf form list 查看已注册形态（builtin + 已装域包 forms）；模板/样例必须引用已注册形态"));
    }
    let avail: Vec<&str> = forms.iter().filter(|f| f["id"].as_str() == Some(id)).filter_map(|f| f["version"].as_str()).collect();
    Err(issue("form_version_mismatch", "$.form_version",
        format!("交付形态 {id:?} 没有 version {version:?}（可用：{avail:?}）"),
        "改用注册表中的 form version；域包升级后旧模板需显式更新 form_version/form_digest"))
}

fn form_unit_map(form: &Value) -> BTreeMap<String, (i64, bool)> {
    let mut m = BTreeMap::new();
    if let Some(arr) = form["units"].as_array() {
        for u in arr {
            if let Some(id) = u["id"].as_str() {
                m.insert(id.to_string(), (u["order"].as_i64().unwrap_or(0), u["required"].as_bool().unwrap_or(false)));
            }
        }
    }
    m
}

fn str_vec(v: Option<&Value>) -> Vec<String> {
    v.and_then(Value::as_array).map(|a| a.iter().filter_map(Value::as_str).map(str::to_string).collect()).unwrap_or_default()
}

fn starter_units(t: &Value) -> Vec<String> {
    t["units"].as_array().map(|a| a.iter().filter_map(|u| u["unit_id"].as_str()).map(str::to_string).collect()).unwrap_or_default()
}

// ---------------------------------------------------------------- template validation

pub fn validate_template_draft(draft: &Value, freg: &Value, deep: bool) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    let si = validate("nf-form-template", draft);
    if !si.is_empty() {
        out.extend(schema_issues(&si, "nf-form-template",
            "按 app/schema/nf-form-template.schema.json 修（schema/id/version/form_id/form_version/form_digest/units/starter 必填且受约束）"));
        return out;
    }
    let form_id = draft["form_id"].as_str().unwrap_or("");
    let form_version = draft["form_version"].as_str().unwrap_or("");
    let form = match resolve_form(freg, form_id, form_version) {
        Ok(f) => f.clone(),
        Err(i) => { out.push(i); return out; }
    };
    if form["form_digest"].as_str() != draft["form_digest"].as_str() {
        out.push(issue("form_digest_mismatch", "$.form_digest",
            format!("form_digest 与注册表 {}@{} 不一致（请求 {}，注册表 {}）",
                form_id, form_version, draft["form_digest"].as_str().unwrap_or(""),
                form["form_digest"].as_str().unwrap_or("")),
            format!("把 form_digest 改为注册表当前值 {}", form["form_digest"].as_str().unwrap_or("（nf form show）"))));
    }
    let defs = form_unit_map(&form);
    let t_units = draft["units"].as_array().cloned().unwrap_or_default();
    let mut chosen_order: BTreeMap<String, i64> = BTreeMap::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut listed: Vec<String> = Vec::new();
    for (i, u) in t_units.iter().enumerate() {
        let uid = u["unit_id"].as_str().unwrap_or("").to_string();
        let path = format!("$.units[{i}].unit_id");
        if !seen.insert(uid.clone()) {
            out.push(issue("duplicate_unit", &path, format!("模板 unit {uid:?} 重复"), "每个 form unit 在模板中只列一次"));
            continue;
        }
        listed.push(uid.clone());
        match defs.get(&uid) {
            None => out.push(issue("unknown_unit", &path,
                format!("模板 unit {uid:?} 不在形态 {form_id}@{form_version} 的 units 中（允许：{:?}）", defs.keys().collect::<Vec<_>>()),
                "删掉未知 unit 或改用形态声明的 unit_id（nf form show <form_id>）")),
            Some((ord, req)) => {
                chosen_order.insert(uid.clone(), *ord);
                if u["required"].as_bool().unwrap_or(false) != *req {
                    out.push(issue("unit_required_mismatch", &format!("$.units[{i}].required"),
                        format!("模板 unit {uid:?} required={} 与形态声明 required={req} 不一致", u["required"]),
                        format!("把该 unit 的 required 改为 {req}（与 form 契约同源）")));
                }
            }
        }
    }
    let mut sorted: Vec<(i64, String)> = chosen_order.iter().map(|(k, v)| (*v, k.clone())).collect();
    sorted.sort();
    let expected: Vec<String> = sorted.into_iter().map(|(_, k)| k).collect();
    if listed != expected {
        out.push(issue("unit_order_mismatch", "$.units",
            format!("模板 units 顺序必须按形态 order 排列（期望 {expected:?}，当前 {listed:?}）"),
            format!("按 form.order 重排模板 units：{expected:?}")));
    }
    for req in str_vec(form.get("required_units")) {
        if !chosen_order.contains_key(&req) {
            out.push(issue("missing_required_unit", "$.units",
                format!("模板缺形态必填单元 {req:?}（形态 {form_id}@{form_version}）"),
                format!("补上 unit_id={req} 的填写提示（required=true）")));
        }
    }
    // starter.target_formats ⊆ form.target_formats ∩ supported
    let form_targets = str_vec(form.get("target_formats"));
    let starter = &draft["starter"];
    let targets_v = starter["target_formats"].as_array().cloned().unwrap_or_default();
    let mut fmt_issue = false;
    for (i, t) in targets_v.iter().enumerate() {
        let s = t.as_str().unwrap_or("");
        let path = format!("$.starter.target_formats[{i}]");
        if !form_targets.iter().any(|x| x == s) {
            fmt_issue = true;
            out.push(issue("format_not_allowed", &path,
                format!("目标格式 {s:?} 不在形态 {form_id}@{form_version} 的 target_formats（{form_targets:?}）中"),
                format!("改用允许格式之一 {form_targets:?}，或换一个声明了 {s} 的交付形态")));
        } else if !SUPPORTED_TARGET_FORMATS.contains(&s) {
            fmt_issue = true;
            out.push(issue("format_unsupported", &path,
                format!("目标格式 {s:?} 不在 V6-10 支持集 {SUPPORTED_TARGET_FORMATS:?}"),
                "改用受支持格式"));
        }
    }
    if !fmt_issue && !listed.is_empty() {
        let fc = validate_delivery(&form, &json!({"units": listed, "formats": targets_v}));
        for is in fc["issues"].as_array().cloned().unwrap_or_default() {
            let code = is["code"].as_str().unwrap_or("form_check_failed");
            out.push(issue(&format!("form_check_{code}"), "$.units",
                format!("模板 units × form-check 不通过（{}）：{}", code, is["message"].as_str().unwrap_or("")),
                is["fix"].as_str().unwrap_or("按 form 契约修模板 units/target_formats")));
        }
    }
    // recipe lock fields all-or-none
    let has_id = starter.get("recipe_id").and_then(Value::as_str).is_some();
    let has_ver = starter.get("recipe_version").and_then(Value::as_str).is_some();
    let has_dig = starter.get("recipe_digest").and_then(Value::as_str).is_some();
    if has_id && (!has_ver || !has_dig) {
        out.push(issue("incomplete_recipe", "$.starter.recipe_digest",
            "starter.recipe_id 需要同时给 recipe_version 与 recipe_digest（才能锁成 order.recipe）",
            "补 recipe_version（缺省可写 1.0.0）与 recipe_digest（64hex canonical sha256），或三样都给"));
    } else if !has_id && (has_ver || has_dig) {
        out.push(issue("incomplete_recipe", "$.starter.recipe_id",
            "给了 recipe_version/recipe_digest 但缺 recipe_id",
            "补 recipe_id，或删掉 recipe_version/recipe_digest 保持未锁 recipe"));
    }
    // input slots unique
    if let Some(inputs) = starter["inputs"].as_array() {
        let mut slots: BTreeSet<&str> = BTreeSet::new();
        for (i, inp) in inputs.iter().enumerate() {
            let slot = inp["slot"].as_str().unwrap_or("");
            if !slots.insert(slot) {
                out.push(issue("duplicate_input_slot", &format!("$.starter.inputs[{i}].slot"),
                    format!("starter.inputs 槽位 {slot:?} 重复"), "每个 slot 只绑定一个输入条目"));
            }
        }
    }
    if deep {
        let td = template_digest_of(draft).unwrap_or_default();
        match build_order_from_template(draft, &form, "po_validate-template", None,
            "1970-01-01T00:00:00Z", "validator", &td, &json!({"kind": "local"})) {
            Ok(order) => {
                for si in po::check_invariants(&order) {
                    out.push(issue("starter_order_invalid", "$.starter",
                        format!("starter 生成的订单不合法（{}）：{}", si.path, si.message),
                        "按 order schema/不变量修 starter（title/inputs/recipe/targets/gates/target_formats）"));
                }
            }
            Err(e) => out.push(issue("starter_order_invalid", "$.starter",
                format!("starter 无法生成合法订单（{}）：{}", e.code, e.message), e.fix.clone())),
        }
    }
    if let Some(decl) = draft.get("template_digest").and_then(Value::as_str) {
        match template_digest_of(draft) {
            Ok(d) if d == decl => {}
            Ok(d) => out.push(issue("digest_mismatch", "$.template_digest",
                format!("template_digest 与内容复算不符（声明 {decl}，复算 {d}）"),
                "删掉 template_digest 让注册表重算，或按内容重新生成")),
            Err(e) => out.push(issue("digest_mismatch", "$.template_digest", format!("template_digest 无法复算：{}", e.message), "修模板内容后重算")),
        }
    }
    out
}

// ---------------------------------------------------------------- order construction

fn valid_order_id(id: &str) -> bool {
    if !id.starts_with("po_") || id.len() < 5 || id.len() > 66 { return false; }
    let rest = &id[3..];
    let mut ch = rest.chars();
    match ch.next() { Some(c) if c.is_ascii_lowercase() || c.is_ascii_digit() => {}, _ => return false }
    rest.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-')
}

fn build_order_from_template(t: &Value, form: &Value, order_id: &str, title_override: Option<&str>,
                             at: &str, actor: &str, template_digest: &str, template_source: &Value) -> Result<Value, CoreError> {
    let st = &t["starter"];
    let title = title_override.unwrap_or(st["title"].as_str().unwrap_or(""));
    let mut order = po::new_draft(order_id, title, at)?;
    if let Some(intent) = st.get("intent").and_then(Value::as_str) {
        order["intent"] = json!(intent);
    }
    if let Some(rid) = st.get("recipe_id").and_then(Value::as_str) {
        order["recipe"] = json!({
            "id": rid,
            "version": st.get("recipe_version").and_then(Value::as_str).unwrap_or("1.0.0"),
            "digest": st.get("recipe_digest").and_then(Value::as_str).unwrap_or("")
        });
    }
    if let Some(inputs) = st.get("inputs").and_then(Value::as_array) {
        let rows: Vec<Value> = inputs.iter().map(|inp| json!({
            "slot": inp["slot"].clone(),
            "uri": inp.get("uri").cloned().unwrap_or(Value::Null),
            "digest": inp.get("digest").cloned().unwrap_or(Value::Null),
            "kind": inp.get("kind").and_then(Value::as_str).unwrap_or("file"),
        })).collect();
        order["inputs"] = Value::Array(rows);
    }
    if let Some(gates) = st.get("gates").and_then(Value::as_array) {
        order["gates"] = Value::Array(gates.clone());
    }
    if let Some(targets) = st.get("targets").and_then(Value::as_array).filter(|a| !a.is_empty()) {
        order["targets"] = Value::Array(targets.clone());
    } else {
        let fmts = str_vec(st.get("target_formats"));
        let rows: Vec<Value> = fmts.iter().enumerate().map(|(i, f)| json!({
            "form": form["id"], "format": f, "profile": "default", "required": i == 0,
        })).collect();
        order["targets"] = Value::Array(rows);
    }
    if let Some(tags) = st.get("tags").and_then(Value::as_array) {
        order["tags"] = Value::Array(tags.clone());
    }
    order["delivery_form"] = json!({
        "id": form["id"], "version": form["version"], "title": form["title"],
        "form_digest": form["form_digest"], "source": form["source"], "snapshot": form, "selected_at": at,
    });
    order["form_origin"] = json!({
        "kind": "form_template_start", "template_id": t["id"], "template_version": t["version"],
        "template_digest": template_digest, "form_id": form["id"], "form_version": form["version"],
        "form_digest": form["form_digest"], "at": at, "by": actor, "source": template_source,
    });
    if let Some(events) = order["history"].as_array_mut() {
        if let Some(first) = events.first_mut() { first["actor"] = json!(actor); }
        events.push(json!({
            "at": at, "actor": actor, "action": "form_template_start",
            "detail": format!("template {}@{} digest {}", t["id"].as_str().unwrap_or(""), t["version"].as_str().unwrap_or(""), template_digest),
            "revision": 1,
        }));
    }
    po::ensure_valid(&order)?;
    Ok(order)
}

// ---------------------------------------------------------------- registries

fn template_summary(t: &Value) -> Value {
    json!({
        "id": t["id"], "version": t["version"], "title": t["title"],
        "form_id": t["form_id"], "form_version": t["form_version"], "form_digest": t["form_digest"],
        "template_digest": t["template_digest"], "source": source_brief(&t["source"]),
        "unit_count": t["units"].as_array().map(|a| a.len()).unwrap_or(0),
        "target_formats": t["starter"]["target_formats"], "recipe_id": t["starter"].get("recipe_id").cloned().unwrap_or(Value::Null),
    })
}

fn sample_summary(s: &Value) -> Value {
    json!({
        "id": s["id"], "title": s["title"],
        "form_id": s["form_id"], "form_version": s["form_version"], "form_digest": s["form_digest"],
        "template_id": s["template_id"], "template_digest": s["template_digest"],
        "sample_digest": s["sample_digest"], "order_id": s["order_id"],
        "export_formats": s["expected"]["export_formats"], "source": source_brief(&s["source"]),
    })
}

fn coverage_without(forms_reg: &Value, valid: &[Value], kind: &str) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    for f in forms_reg["forms"].as_array().map(|a| a.as_slice()).unwrap_or(&[]) {
        let n = valid.iter().filter(|t| t["form_id"] == f["id"] && t["form_version"] == f["version"] && t["form_digest"] == f["form_digest"]).count();
        if n == 0 {
            out.push(json!({"form_id": f["id"], "form_version": f["version"], "form_digest": f["form_digest"], "missing": kind}));
        }
    }
    out
}

/// 模板合并注册表（builtin + 域包 templates）。纯读；冲突/坏数据 fail-closed 不进 templates。
pub fn build_template_registry(root: Option<&Path>, freg: &Value) -> Value {
    let mut cands: Vec<(Value, Value)> = Vec::new();
    for (id, text) in BUILTIN_TEMPLATES {
        if let Some(raw) = parse_obj(text) {
            cands.push((raw, builtin_source(&format!("form-templates/{id}.json"))));
        }
    }
    let mut invalid: Vec<Value> = Vec::new();
    if let Some(r) = root {
        let (mut dom, mut inv) = scan_domain_json(r, "templates", MAX_TEMPLATE_BYTES);
        invalid.append(&mut inv);
        cands.append(&mut dom);
    }
    let mut valid: Vec<Value> = Vec::new();
    for (raw, source) in cands {
        let issues = validate_template_draft(&raw, freg, false);
        let id = raw.get("id").and_then(Value::as_str).map(str::to_string);
        if !issues.is_empty() {
            let first = &issues[0];
            invalid.push(json!({
                "id": id, "path": source["path"], "source": source, "code": first["code"],
                "message": first["message"], "fix": first["fix"], "issues": issues,
            }));
            continue;
        }
        let td = match template_digest_of(&raw) {
            Ok(d) => d,
            Err(e) => { invalid.push(json!({"id": id, "path": source["path"], "source": source, "code": "digest_error",
                "message": e.message, "fix": "修模板数据后重试"})); continue; }
        };
        let mut obj = raw.as_object().cloned().unwrap_or_default();
        obj.insert("source".to_string(), source);
        obj.insert("template_digest".to_string(), json!(td));
        valid.push(Value::Object(obj));
    }
    valid.sort_by(|a, b| {
        (a["id"].as_str().unwrap_or(""), a["version"].as_str().unwrap_or(""), a["source"]["path"].as_str().unwrap_or(""))
            .cmp(&(b["id"].as_str().unwrap_or(""), b["version"].as_str().unwrap_or(""), b["source"]["path"].as_str().unwrap_or("")))
    });
    let mut templates: Vec<Value> = Vec::new();
    let mut conflicts: Vec<Value> = Vec::new();
    let mut i = 0usize;
    while i < valid.len() {
        let id = valid[i]["id"].as_str().unwrap_or("").to_string();
        let mut j = i + 1;
        while j < valid.len() && valid[j]["id"].as_str() == Some(id.as_str()) { j += 1; }
        if j - i == 1 {
            templates.push(valid[i].clone());
        } else {
            let group = &valid[i..j];
            let has_builtin = group.iter().any(|t| t["source"]["kind"].as_str() == Some("builtin"));
            let distinct: BTreeSet<&str> = group.iter().filter_map(|t| t["template_digest"].as_str()).collect();
            let kind = if has_builtin { "builtin_conflict" } else if distinct.len() > 1 { "digest_conflict" } else { "duplicate_id" };
            let message = if has_builtin {
                format!("template id {id:?} 与内置模板冲突（builtin 不可被域包静默覆盖）；该 id 整体不可用")
            } else if distinct.len() > 1 {
                format!("template id {id:?} 在多个来源出现且 template_digest 不同（冲突）；该 id 整体不可用")
            } else {
                format!("template id {id:?} 重复出现（多个来源同 id）；该 id 整体不可用")
            };
            let sources: Vec<Value> = group.iter().map(|t| json!({
                "kind": t["source"]["kind"], "pack_id": t["source"]["pack_id"], "path": t["source"]["path"],
                "version": t["version"], "template_digest": t["template_digest"],
            })).collect();
            conflicts.push(json!({"id": id, "kind": kind, "message": message,
                "fix": "换一个唯一 template id，或移除与内置/其他来源冲突的模板；冲突解决前该模板不可用于起手",
                "sources": sources}));
        }
        i = j;
    }
    conflicts.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    invalid.sort_by(|a, b| (a["path"].as_str().unwrap_or(""), a["code"].as_str().unwrap_or("")).cmp(&(b["path"].as_str().unwrap_or(""), b["code"].as_str().unwrap_or(""))));
    let missing = coverage_without(freg, &templates, "template");
    let mut reg = json!({
        "schema": "nf-form-template-registry/1",
        "forms_registry_digest": freg["registry_digest"],
        "templates": templates,
        "summaries": templates.iter().map(template_summary).collect::<Vec<_>>(),
        "conflicts": conflicts,
        "invalid": invalid,
        "counts": {"templates": templates.len(), "conflicts": conflicts.len(), "invalid": invalid.len()},
        "forms_without_template": missing,
    });
    let d = digest_value(&reg).unwrap_or_default();
    reg["registry_digest"] = json!(d);
    reg
}

fn find_template(reg: &Value, id: &str, version: Option<&str>) -> Result<Value, CoreError> {
    if let Some(c) = reg["conflicts"].as_array().and_then(|a| a.iter().find(|c| c["id"].as_str() == Some(id))) {
        return Err(err("NF-FT-004", format!("模板 {id:?} 处于冲突状态（{}），不可用于起手", c["kind"].as_str().unwrap_or("conflict")))
            .with_fix("先解决模板注册表冲突（nf form-template list 的 conflicts）：换唯一 template id 或移除冲突模板").at("$.template_id"));
    }
    let list = reg["templates"].as_array().cloned().unwrap_or_default();
    let by_id: Vec<&Value> = list.iter().filter(|t| t["id"].as_str() == Some(id)).collect();
    if by_id.is_empty() {
        if let Some(iv) = reg["invalid"].as_array().and_then(|a| a.iter().find(|x| x["id"].as_str() == Some(id))) {
            return Err(err("NF-FT-004", format!("模板 {id:?} 的注册数据非法：{}（{}）", iv["message"].as_str().unwrap_or(""), iv["code"].as_str().unwrap_or("invalid")))
                .with_fix(iv["fix"].as_str().unwrap_or("修模板数据使其通过 nf-form-template/1 校验与 form 引用一致性"))
                .at("$.template_id"));
        }
        return Err(err("NF-FT-003", format!("模板 {id:?} 不存在（未在 builtin 或已装域包 templates 注册）"))
            .with_fix("用 nf form-template list 查看已注册模板；域包放 <root>/domain_packs/installed/<pack>/templates/*.json").at("$.template_id"));
    }
    if let Some(v) = version {
        if let Some(t) = by_id.iter().find(|t| t["version"].as_str() == Some(v)) { return Ok((*t).clone()); }
        let avail: Vec<&str> = by_id.iter().filter_map(|t| t["version"].as_str()).collect();
        return Err(err("NF-FT-003", format!("模板 {id:?} 没有 version {v:?}（可用：{avail:?}）"))
            .with_fix("用 form-template list 看可用版本，或省略 --version 取当前").at("$.version"));
    }
    Ok(by_id[0].clone())
}

static SAMPLE_DEEP: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
fn sample_deep_default() -> bool {
    *SAMPLE_DEEP.get_or_init(|| std::env::var("NF_FORM_SAMPLE_DEEP").map(|v| v != "0").unwrap_or(true))
}

/// 样例校验：schema + form/template 引用一致 + 内嵌订单不变量/delivery_form/form_origin + 文档输入绑定 +
/// form-check + 真实 can-build（verdict==can_build）+ expected 形状 + digest 复算。
pub fn validate_sample_draft(draft: &Value, freg: &Value, treg: &Value, deep: bool) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    let si = validate("nf-form-sample", draft);
    if !si.is_empty() {
        out.extend(schema_issues(&si, "nf-form-sample",
            "按 app/schema/nf-form-sample.schema.json 修（form/template/digest/order_id/order/document/build/expected 必填且受约束）"));
        return out;
    }
    let form_id = draft["form_id"].as_str().unwrap_or("");
    let form_version = draft["form_version"].as_str().unwrap_or("");
    let form = match resolve_form(freg, form_id, form_version) {
        Ok(f) => f.clone(),
        Err(i) => { out.push(i); return out; }
    };
    if form["form_digest"].as_str() != draft["form_digest"].as_str() {
        out.push(issue("form_digest_mismatch", "$.form_digest",
            format!("样例 form_digest 与注册表 {}@{} 不一致（样例 {}，注册表 {}）",
                form_id, form_version, draft["form_digest"].as_str().unwrap_or(""), form["form_digest"].as_str().unwrap_or("")),
            "重新生成样例或把 form_digest 更新为注册表当前值"));
    }
    // template reference
    let tid = draft["template_id"].as_str().unwrap_or("");
    let template = if let Some(c) = treg["conflicts"].as_array().and_then(|a| a.iter().find(|c| c["id"].as_str() == Some(tid))) {
        out.push(issue("template_conflict", "$.template_id",
            format!("样例引用的模板 {tid:?} 处于冲突状态（{}），不可用", c["kind"].as_str().unwrap_or("conflict")),
            "先解决模板注册表冲突（nf form-template list 的 conflicts）"));
        None
    } else if let Some(t) = treg["templates"].as_array().and_then(|a| a.iter().find(|t| t["id"].as_str() == Some(tid))).cloned() {
        if t["template_digest"].as_str() != draft["template_digest"].as_str() {
            out.push(issue("template_digest_mismatch", "$.template_digest",
                format!("样例 template_digest 与当前注册表模板 {tid} 不一致（样例 {}，当前 {}）——样例可能已过期",
                    draft["template_digest"].as_str().unwrap_or(""), t["template_digest"].as_str().unwrap_or("")),
                "用当前模板重新生成样例并更新 template_digest/order.form_origin/expected.outputs；旧样例不冒充当前"));
        }
        if t["form_id"] != draft["form_id"] || t["form_version"] != draft["form_version"] || t["form_digest"] != draft["form_digest"] {
            out.push(issue("template_form_mismatch", "$.template_id",
                format!("模板 {tid} 所属形态（{}@{}）与样例声明（{form_id}@{form_version}）不一致", t["form_id"], t["form_version"]),
                "样例必须引用同一 form 的模板；重新生成或改正 template_id/form_id"));
        }
        Some(t)
    } else {
        let inv = treg["invalid"].as_array().and_then(|a| a.iter().find(|x| x["id"].as_str() == Some(tid)));
        if let Some(iv) = inv {
            out.push(issue("template_invalid", "$.template_id",
                format!("样例引用的模板 {tid:?} 非法（{}）：{}", iv["code"].as_str().unwrap_or("invalid"), iv["message"].as_str().unwrap_or("")),
                iv["fix"].as_str().unwrap_or("修模板数据或引用已注册合法模板")));
        } else {
            out.push(issue("unknown_template", "$.template_id",
                format!("样例引用的模板 {tid:?} 未注册"), "先注册模板（builtin 或 <root>/domain_packs/installed/<pack>/templates/*.json）"));
        }
        None
    };
    // order invariants
    let order = &draft["order"];
    let mut order_ok = true;
    for si in po::check_invariants(order) {
        order_ok = false;
        out.push(issue("order_invalid", &format!("$.order{}", if si.path == "$" { String::new() } else { format!(".{}", si.path.trim_start_matches("$.")) }),
            format!("内嵌生产单不合法：{}", si.message),
            "修复 order 使其通过 nf-production-order/1 schema + 不变量（delivery_form snapshot/digest 一致）"));
    }
    if order["id"].as_str() != draft["order_id"].as_str() {
        out.push(issue("order_id_mismatch", "$.order_id",
            format!("order_id={} 与 order.id={} 不一致", draft["order_id"].as_str().unwrap_or(""), order["id"].as_str().unwrap_or("")),
            "把 order_id 改成 order.id（单一真相）"));
    }
    if order["delivery_form"]["id"].as_str() != Some(form_id) || order["delivery_form"]["version"].as_str() != Some(form_version)
        || order["delivery_form"]["form_digest"].as_str() != draft["form_digest"].as_str() {
        out.push(issue("order_delivery_form_mismatch", "$.order.delivery_form",
            format!("order.delivery_form（{}@{}）与样例 form_id/form_version/form_digest 不一致", order["delivery_form"]["id"], order["delivery_form"]["version"]),
            "样例内嵌订单必须归档同一交付形态（id/version/form_digest/snapshot）"));
    }
    let origin = &order["form_origin"];
    let origin_ok = origin.is_object()
        && origin["template_id"].as_str() == Some(tid)
        && origin["template_digest"].as_str() == draft["template_digest"].as_str()
        && origin["form_id"].as_str() == Some(form_id)
        && origin["form_digest"].as_str() == draft["form_digest"].as_str()
        && matches!(origin["kind"].as_str(), Some("form_template_start") | Some("form_sample_open"));
    if !origin_ok {
        out.push(issue("form_origin_mismatch", "$.order.form_origin",
            "内嵌订单缺 form_origin 或与样例 template_id/template_digest/form_id/form_digest 不一致（来源链不可追）",
            "订单须带 form_origin{kind:form_template_start|form_sample_open,template_id,template_version,template_digest,form_id,form_version,form_digest,at}"));
    }
    // document binding: sha256(markdown) must be one of order.inputs[].digest
    let md = draft["document"]["markdown"].as_str().unwrap_or("");
    let md_sha = sha256_hex(md.as_bytes());
    let bound = order["inputs"].as_array().map(|a| a.iter().any(|i| i["digest"].as_str() == Some(md_sha.as_str()))).unwrap_or(false);
    if !bound {
        out.push(issue("document_not_bound", "$.order.inputs",
            format!("样例文档 sha256={md_sha} 未绑定为 order.inputs[].digest（无真实输入绑定）"),
            "把 order.inputs 中至少一个 digest 设为 document.markdown 的 sha256（按 UTF-8 字节），使其成为真实输入"));
    }
    // template consistency (units/format/form-check) & expected
    let units = template.as_ref().map(starter_units).unwrap_or_default();
    let delivery_units = str_vec(draft["build"]["delivery"].get("units"));
    let delivery_formats = str_vec(draft["build"]["delivery"].get("formats"));
    let expected_formats = str_vec(draft["expected"].get("export_formats"));
    if !units.is_empty() && delivery_units != units {
        out.push(issue("delivery_units_mismatch", "$.build.delivery.units",
            format!("build.delivery.units（{delivery_units:?}）必须等于模板 units 顺序（{units:?}）"),
            "按模板/形态的 units 顺序填 delivery.units（form-check 要求顺序）"));
    }
    if delivery_formats != expected_formats {
        out.push(issue("delivery_formats_mismatch", "$.build.delivery.formats",
            format!("build.delivery.formats（{delivery_formats:?}）必须等于 expected.export_formats（{expected_formats:?}）"),
            "让预检交付格式与样例声明会导出的格式一致，且都在 form.target_formats 内"));
    }
    let form_targets = str_vec(form.get("target_formats"));
    for (i, f) in expected_formats.iter().enumerate() {
        if !form_targets.iter().any(|x| x == f) {
            out.push(issue("format_not_allowed", &format!("$.expected.export_formats[{i}]"),
                format!("导出格式 {f:?} 不在形态 {form_id}@{form_version} 的 target_formats（{form_targets:?}）"),
                format!("改用形态允许的格式 {form_targets:?}")));
        }
    }
    if let Some(t) = &template {
        let fc = validate_delivery(&form, &draft["build"]["delivery"]);
        if fc["passed"].as_bool() != Some(true) {
            for is in fc["issues"].as_array().cloned().unwrap_or_default() {
                out.push(issue("form_check_failed", &format!("$.build.delivery{}", is["path"].as_str().unwrap_or("").trim_start_matches('$')),
                    format!("样例交付清单未过 form-check（{}）：{}", is["code"].as_str().unwrap_or(""), is["message"].as_str().unwrap_or("")),
                    is["fix"].as_str().unwrap_or("按 form 契约修 build.delivery.units/formats")));
            }
        }
        // template units × expected formats must pass too
        if !units.is_empty() {
            let fct = validate_delivery(&form, &json!({"units": units, "formats": expected_formats}));
            if fct["passed"].as_bool() != Some(true) {
                out.push(issue("template_form_check_failed", "$.expected.export_formats",
                    "模板 units × 样例导出格式未过 form-check", "修 expected.export_formats 为形态允许且覆盖模板 units 的格式"));
            }
        }
        let _ = t;
    }
    // expected.outputs covers export_formats exactly
    let mut out_formats: Vec<String> = Vec::new();
    let mut out_names: BTreeSet<String> = BTreeSet::new();
    for (i, o) in draft["expected"]["outputs"].as_array().cloned().unwrap_or_default().iter().enumerate() {
        let f = o["format"].as_str().unwrap_or("").to_string();
        out_formats.push(f.clone());
        let nm = o["name"].as_str().unwrap_or("").to_string();
        if !out_names.insert(nm.clone()) {
            out.push(issue("duplicate_output_name", &format!("$.expected.outputs[{i}].name"),
                format!("expected.outputs 文件名 {nm:?} 重复"), "每个导出格式给不同文件名（result.md/result.html/...）"));
        }
        if !expected_formats.contains(&f) {
            out.push(issue("expected_output_unexpected", &format!("$.expected.outputs[{i}].format"),
                format!("expected.outputs 含未在 export_formats 声明的格式 {f:?}"), "同步 export_formats 与 outputs"));
        }
    }
    let mut a = out_formats.clone(); a.sort(); a.dedup();
    let mut b = expected_formats.clone(); b.sort(); b.dedup();
    if a != b {
        out.push(issue("expected_outputs_mismatch", "$.expected.outputs",
            format!("expected.outputs 的格式集合（{a:?}）必须恰等于 export_formats（{b:?}）"),
            "每个声明会导出的格式给一条 output{format,name,sha256,bytes}"));
    }
    // recipe descriptor digest == order.recipe.digest (when order has recipe; complete sample requires it)
    if order["recipe"].is_object() {
        match draft["build"].get("recipe_descriptor") {
            None | Some(Value::Null) => out.push(issue("recipe_descriptor_missing", "$.build.recipe_descriptor",
                "order.recipe 已锁但样例缺 build.recipe_descriptor（无法复核 recipe 摘要来源）",
                "在 build.recipe_descriptor 放 recipe 描述对象；其 canonical sha256 必须等于 order.recipe.digest")),
            Some(desc) => match digest_value(desc) {
                Ok(d) if order["recipe"]["digest"].as_str() == Some(d.as_str()) => {}
                Ok(d) => out.push(issue("recipe_digest_mismatch", "$.build.recipe_descriptor",
                    format!("recipe_descriptor canonical sha256={d} 与 order.recipe.digest={} 不一致", order["recipe"]["digest"].as_str().unwrap_or("")),
                    "使 order.recipe.digest = sha256(canonical(build.recipe_descriptor))，或修 recipe_descriptor")),
                Err(_) => out.push(issue("recipe_digest_mismatch", "$.build.recipe_descriptor",
                    "recipe_descriptor 无法 canonical 复算摘要", "改成可 canonical 化的 JSON object")),
            },
        }
    }
    // real can-build as part of validation (fail-closed sample must actually build)
    if deep && order_ok {
        match crate::can_build::build_can_build(order, &draft["build"]["plan"], Some(&draft["build"]["inventory"]), 5000, None, None) {
            Ok(cb) => {
                if cb["verdict"].as_str() != Some("can_build") {
                    let reasons: Vec<String> = cb["reasons"].as_array().map(|a| a.iter().filter_map(Value::as_str).map(str::to_string).collect()).unwrap_or_default();
                    out.push(issue("can_build_failed", "$.build",
                        format!("样例真实 order-can-build 未得到 can_build（verdict={}）：{}", cb["verdict"].as_str().unwrap_or("?"), reasons.join("；")),
                        "修 build.plan/inventory/delivery 或 order.targets/recipe/inputs/gates；样例必须真实可装配，不允许假通过"));
                }
            }
            Err(e) => out.push(issue("can_build_invalid", "$.build",
                format!("样例内嵌构建输入不合法（{}）：{}", e.code, e.message), e.fix.clone())),
        }
    }
    if let Some(decl) = draft.get("sample_digest").and_then(Value::as_str) {
        match sample_digest_of(draft) {
            Ok(d) if d == decl => {}
            Ok(d) => out.push(issue("digest_mismatch", "$.sample_digest",
                format!("sample_digest 与内容复算不符（声明 {decl}，复算 {d}）"),
                "删掉 sample_digest 让注册表重算，或按内容重新生成")),
            Err(e) => out.push(issue("digest_mismatch", "$.sample_digest", format!("sample_digest 无法复算：{}", e.message), "修样例内容后重算")),
        }
    }
    out
}

/// 样例合并注册表（builtin + 域包 samples）。
pub fn build_sample_registry(root: Option<&Path>, freg: &Value, treg: &Value) -> Value {
    let mut cands: Vec<(Value, Value)> = Vec::new();
    for (id, text) in BUILTIN_SAMPLES {
        if let Some(raw) = parse_obj(text) {
            cands.push((raw, builtin_source(&format!("form-samples/{id}.json"))));
        }
    }
    let mut invalid: Vec<Value> = Vec::new();
    if let Some(r) = root {
        let (mut dom, mut inv) = scan_domain_json(r, "samples", MAX_SAMPLE_BYTES);
        invalid.append(&mut inv);
        cands.append(&mut dom);
    }
    let deep = sample_deep_default();
    let mut valid: Vec<Value> = Vec::new();
    for (raw, source) in cands {
        let issues = validate_sample_draft(&raw, freg, treg, deep);
        let id = raw.get("id").and_then(Value::as_str).map(str::to_string);
        if !issues.is_empty() {
            let first = &issues[0];
            invalid.push(json!({
                "id": id, "path": source["path"], "source": source, "code": first["code"],
                "message": first["message"], "fix": first["fix"], "issues": issues,
            }));
            continue;
        }
        let sd = match sample_digest_of(&raw) {
            Ok(d) => d,
            Err(e) => { invalid.push(json!({"id": id, "path": source["path"], "source": source, "code": "digest_error",
                "message": e.message, "fix": "修样例数据后重试"})); continue; }
        };
        let mut obj = raw.as_object().cloned().unwrap_or_default();
        obj.insert("source".to_string(), source);
        obj.insert("sample_digest".to_string(), json!(sd));
        valid.push(Value::Object(obj));
    }
    valid.sort_by(|a, b| {
        (a["id"].as_str().unwrap_or(""), a["source"]["path"].as_str().unwrap_or(""))
            .cmp(&(b["id"].as_str().unwrap_or(""), b["source"]["path"].as_str().unwrap_or("")))
    });
    let mut samples: Vec<Value> = Vec::new();
    let mut conflicts: Vec<Value> = Vec::new();
    let mut i = 0usize;
    while i < valid.len() {
        let id = valid[i]["id"].as_str().unwrap_or("").to_string();
        let mut j = i + 1;
        while j < valid.len() && valid[j]["id"].as_str() == Some(id.as_str()) { j += 1; }
        if j - i == 1 {
            samples.push(valid[i].clone());
        } else {
            let group = &valid[i..j];
            let has_builtin = group.iter().any(|t| t["source"]["kind"].as_str() == Some("builtin"));
            let distinct: BTreeSet<&str> = group.iter().filter_map(|t| t["sample_digest"].as_str()).collect();
            let kind = if has_builtin { "builtin_conflict" } else if distinct.len() > 1 { "digest_conflict" } else { "duplicate_id" };
            let message = if has_builtin {
                format!("sample id {id:?} 与内置样例冲突（builtin 不可被域包静默覆盖）；该 id 整体不可用")
            } else if distinct.len() > 1 {
                format!("sample id {id:?} 在多个来源出现且 sample_digest 不同（冲突）；该 id 整体不可用")
            } else {
                format!("sample id {id:?} 重复出现（多个来源同 id）；该 id 整体不可用")
            };
            let sources: Vec<Value> = group.iter().map(|t| json!({
                "kind": t["source"]["kind"], "pack_id": t["source"]["pack_id"], "path": t["source"]["path"],
                "sample_digest": t["sample_digest"],
            })).collect();
            conflicts.push(json!({"id": id, "kind": kind, "message": message,
                "fix": "换一个唯一 sample id，或移除与内置/其他来源冲突的样例；冲突解决前该样例不可用",
                "sources": sources}));
        }
        i = j;
    }
    conflicts.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    invalid.sort_by(|a, b| (a["path"].as_str().unwrap_or(""), a["code"].as_str().unwrap_or("")).cmp(&(b["path"].as_str().unwrap_or(""), b["code"].as_str().unwrap_or(""))));
    let forms_without_sample = coverage_without(freg, &samples, "sample");
    let mut templates_without_sample: Vec<Value> = Vec::new();
    for t in treg["templates"].as_array().map(|a| a.as_slice()).unwrap_or(&[]) {
        let n = samples.iter().filter(|s| s["template_id"] == t["id"] && s["template_digest"] == t["template_digest"]).count();
        if n == 0 {
            templates_without_sample.push(json!({"template_id": t["id"], "version": t["version"], "template_digest": t["template_digest"], "form_id": t["form_id"]}));
        }
    }
    let mut reg = json!({
        "schema": "nf-form-sample-registry/1",
        "templates_registry_digest": treg["registry_digest"],
        "samples": samples,
        "summaries": samples.iter().map(sample_summary).collect::<Vec<_>>(),
        "conflicts": conflicts,
        "invalid": invalid,
        "counts": {"samples": samples.len(), "conflicts": conflicts.len(), "invalid": invalid.len()},
        "forms_without_sample": forms_without_sample,
        "templates_without_sample": templates_without_sample,
    });
    let d = digest_value(&reg).unwrap_or_default();
    reg["registry_digest"] = json!(d);
    reg
}

fn find_sample(reg: &Value, id: &str) -> Result<Value, CoreError> {
    if let Some(c) = reg["conflicts"].as_array().and_then(|a| a.iter().find(|c| c["id"].as_str() == Some(id))) {
        return Err(err("NF-FT-006", format!("样例 {id:?} 处于冲突状态（{}），不可用", c["kind"].as_str().unwrap_or("conflict")))
            .with_fix("先解决样例注册表冲突（nf form-sample list 的 conflicts）：换唯一 sample id 或移除冲突样例").at("$.id"));
    }
    if let Some(s) = reg["samples"].as_array().and_then(|a| a.iter().find(|s| s["id"].as_str() == Some(id))) {
        return Ok(s.clone());
    }
    if let Some(iv) = reg["invalid"].as_array().and_then(|a| a.iter().find(|x| x["id"].as_str() == Some(id))) {
        let extra: Vec<String> = iv["issues"].as_array().map(|a| a.iter().take(4).map(|i| format!("{}@{}: {}", i["code"].as_str().unwrap_or(""), i["path"].as_str().unwrap_or(""), i["message"].as_str().unwrap_or(""))).collect()).unwrap_or_default();
        return Err(err("NF-FT-006", format!("样例 {id:?} 校验不过（{}）：{} · {}", iv["code"].as_str().unwrap_or("invalid"), iv["message"].as_str().unwrap_or(""), extra.join(" | ")))
            .with_fix(iv["fix"].as_str().unwrap_or("用 nf form-sample validate <样例.json> 看 issues[].path/fix")).at("$.id"));
    }
    Err(err("NF-FT-005", format!("样例 {id:?} 不存在（未在 builtin 或已装域包 samples 注册）"))
        .with_fix("用 nf form-sample list 查看已注册样例；域包放 <root>/domain_packs/installed/<pack>/samples/*.json").at("$.id"))
}

// ---------------------------------------------------------------- write helpers

fn root_required(req: &Value) -> Result<PathBuf, CoreError> {
    let root_s = req_str(req, "root")?;
    if root_s.trim().is_empty() {
        return Err(err("NF-FT-001", "root 必须是非空 string（数据根路径）").at("$.root"));
    }
    Ok(PathBuf::from(root_s.replace('\\', "/")))
}

fn atomic_write_locked(root: &Path, id: &str, order: &Value, exists_code: &str) -> Result<PathBuf, CoreError> {
    let dir = root.join("orders");
    fs::create_dir_all(&dir).map_err(|e| err("NF-FT-020", format!("创建 orders 目录失败：{}（{e}）", dir.display())))?;
    let path = dir.join(format!("{id}.json"));
    if path.exists() {
        return Err(err(exists_code, format!("目标订单已存在：{}（不覆盖旧单）", path.display()))
            .with_fix("换一个 --id，或先用 nf order show 查看已有订单；模板起手/样例打开不会覆盖旧单").at("$.id"));
    }
    let lock = dir.join(format!("{id}.lock"));
    let mut lf = fs::OpenOptions::new().write(true).create_new(true).open(&lock).map_err(|e| {
        if e.kind() == std::io::ErrorKind::AlreadyExists {
            err(exists_code, format!("订单 {id} 正被另一个写入者锁定：{}", lock.display()))
                .with_fix("等另一个写入者完成；确认残留锁后再删该 .lock").at("$.id")
        } else {
            err("NF-FT-020", format!("创建订单锁失败：{}（{e}）", lock.display()))
        }
    })?;
    let _ = write!(lf, "{}", json!({"pid": std::process::id(), "at": now_iso()}));
    drop(lf);
    let cleanup = |tmp: &Option<PathBuf>| {
        if let Some(t) = tmp { let _ = fs::remove_file(t); }
        let _ = fs::remove_file(&lock);
    };
    if path.exists() {
        cleanup(&None);
        return Err(err(exists_code, format!("目标订单已存在（并发写入）：{}", path.display()))
            .with_fix("换一个 --id 后重试；不覆盖旧单").at("$.id"));
    }
    let bytes = canonical_bytes(order).map_err(|e| err("NF-FT-020", format!("订单 canonical 序列化失败：{}", e.message)))?;
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-{id}-{}-{nanos}", std::process::id()));
    let mut tf = fs::File::create(&tmp).map_err(|e| { cleanup(&None); err("NF-FT-020", format!("写临时文件失败：{}（{e}）", tmp.display())) })?;
    tf.write_all(&bytes).map_err(|e| { cleanup(&Some(tmp.clone())); err("NF-FT-020", format!("写订单临时文件失败：{e}")) })?;
    tf.sync_all().ok();
    drop(tf);
    if let Err(e) = fs::rename(&tmp, &path) {
        cleanup(&Some(tmp.clone()));
        return Err(err("NF-FT-020", format!("落盘订单失败：{}（{e}）", path.display())));
    }
    let _ = fs::remove_file(&lock);
    Ok(path)
}

// ---------------------------------------------------------------- ops: read

pub fn form_template_list_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root_s = opt_str(req, "root")?.filter(|s| !s.is_empty()).map(str::to_string);
    let root = root_s.as_deref().map(Path::new);
    let freg = build_form_registry(root);
    let treg = build_template_registry(root, &freg);
    Ok((0, treg))
}

pub fn form_template_show_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let id = req_str(req, "id")?;
    let root_s = opt_str(req, "root")?.filter(|s| !s.is_empty()).map(str::to_string);
    let root = root_s.as_deref().map(Path::new);
    let freg = build_form_registry(root);
    let treg = build_template_registry(root, &freg);
    let version = opt_str(req, "version")?.filter(|s| !s.is_empty());
    let t = find_template(&treg, id, version)?;
    let form = resolve_form(&freg, t["form_id"].as_str().unwrap_or(""), t["form_version"].as_str().unwrap_or(""))
        .map_err(|i| err("NF-FT-004", format!("模板引用的形态不可用：{}", i["message"].as_str().unwrap_or(""))).with_fix(i["fix"].as_str().unwrap_or("")))?
        .clone();
    let fc = validate_delivery(&form, &json!({"units": starter_units(&t), "formats": t["starter"]["target_formats"]}));
    let sreg = build_sample_registry(root, &freg, &treg);
    let samples: Vec<Value> = sreg["samples"].as_array().map(|a| a.iter().filter(|s| s["template_id"] == t["id"] && s["template_digest"] == t["template_digest"])
        .map(|s| json!({"id": s["id"], "sample_digest": s["sample_digest"], "title": s["title"]})).collect()).unwrap_or_default();
    Ok((0, json!({
        "schema": "nf-form-template-show/1", "found": true, "template": t,
        "form": {"id": form["id"], "version": form["version"], "title": form["title"], "form_digest": form["form_digest"], "source": form["source"]},
        "form_check": fc, "samples": samples,
        "registry_digest": treg["registry_digest"], "forms_registry_digest": freg["registry_digest"],
        "conflicts": treg["conflicts"].as_array().map(|a| a.len()).unwrap_or(0),
        "invalid": treg["invalid"].as_array().map(|a| a.len()).unwrap_or(0),
    })))
}

pub fn form_template_validate_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let draft = req.get("template").filter(|v| v.is_object()).ok_or_else(|| {
        err("NF-FT-001", "form-template-validate 需要 template 对象（nf-form-template/1 草稿）").with_fix("传 {\"template\": {...}}").at("$.template")
    })?;
    let root_s = opt_str(req, "root")?.filter(|s| !s.is_empty()).map(str::to_string);
    let root = root_s.as_deref().map(Path::new);
    let freg = build_form_registry(root);
    let issues = validate_template_draft(draft, &freg, true);
    let valid = issues.is_empty();
    let digest = if valid { template_digest_of(draft).ok() } else { None };
    Ok((0, json!({
        "schema": "nf-form-template-validate/1", "valid": valid, "issues": issues,
        "id": draft.get("id").cloned().unwrap_or(Value::Null),
        "version": draft.get("version").cloned().unwrap_or(Value::Null),
        "form_id": draft.get("form_id").cloned().unwrap_or(Value::Null),
        "form_version": draft.get("form_version").cloned().unwrap_or(Value::Null),
        "template_digest": digest,
    })))
}

pub fn form_sample_list_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root_s = opt_str(req, "root")?.filter(|s| !s.is_empty()).map(str::to_string);
    let root = root_s.as_deref().map(Path::new);
    let freg = build_form_registry(root);
    let treg = build_template_registry(root, &freg);
    let sreg = build_sample_registry(root, &freg, &treg);
    Ok((0, sreg))
}

pub fn form_sample_show_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let id = req_str(req, "id")?;
    let root_s = opt_str(req, "root")?.filter(|s| !s.is_empty()).map(str::to_string);
    let root = root_s.as_deref().map(Path::new);
    let freg = build_form_registry(root);
    let treg = build_template_registry(root, &freg);
    let sreg = build_sample_registry(root, &freg, &treg);
    let s = find_sample(&sreg, id)?;
    let t = find_template(&treg, s["template_id"].as_str().unwrap_or(""), None)?;
    let form = resolve_form(&freg, s["form_id"].as_str().unwrap_or(""), s["form_version"].as_str().unwrap_or(""))
        .map_err(|i| err("NF-FT-004", format!("样例引用的形态不可用：{}", i["message"].as_str().unwrap_or(""))).with_fix(i["fix"].as_str().unwrap_or("")))?
        .clone();
    Ok((0, json!({
        "schema": "nf-form-sample-show/1", "found": true, "sample": s,
        "template": {"id": t["id"], "version": t["version"], "title": t["title"], "template_digest": t["template_digest"], "form_id": t["form_id"], "form_version": t["form_version"], "form_digest": t["form_digest"], "source": t["source"]},
        "form": {"id": form["id"], "version": form["version"], "title": form["title"], "form_digest": form["form_digest"], "target_formats": form["target_formats"], "source": form["source"]},
        "registry_digest": sreg["registry_digest"], "templates_registry_digest": treg["registry_digest"],
        "conflicts": sreg["conflicts"].as_array().map(|a| a.len()).unwrap_or(0),
        "invalid": sreg["invalid"].as_array().map(|a| a.len()).unwrap_or(0),
        "next": ["nf form-sample verify <id>", "nf form-sample open <id> --root <root> --confirm", "nf form-sample export <id> --format <fmt> --root <root> --confirm"],
    })))
}

pub fn form_sample_validate_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let draft = req.get("sample").filter(|v| v.is_object()).ok_or_else(|| {
        err("NF-FT-001", "form-sample-validate 需要 sample 对象（nf-form-sample/1 草稿）").with_fix("传 {\"sample\": {...}}").at("$.sample")
    })?;
    let root_s = opt_str(req, "root")?.filter(|s| !s.is_empty()).map(str::to_string);
    let root = root_s.as_deref().map(Path::new);
    let freg = build_form_registry(root);
    let treg = build_template_registry(root, &freg);
    let issues = validate_sample_draft(draft, &freg, &treg, true);
    let valid = issues.is_empty();
    let digest = if valid { sample_digest_of(draft).ok() } else { None };
    Ok((0, json!({
        "schema": "nf-form-sample-validate/1", "valid": valid, "issues": issues,
        "id": draft.get("id").cloned().unwrap_or(Value::Null),
        "form_id": draft.get("form_id").cloned().unwrap_or(Value::Null),
        "template_id": draft.get("template_id").cloned().unwrap_or(Value::Null),
        "sample_digest": digest,
    })))
}

// ---------------------------------------------------------------- verify (read-only: temp export only)

pub fn form_sample_verify_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let id = req_str(req, "id")?;
    let root_s = opt_str(req, "root")?.filter(|s| !s.is_empty()).map(str::to_string);
    let root = root_s.as_deref().map(Path::new);
    let freg = build_form_registry(root);
    let treg = build_template_registry(root, &freg);
    let sreg = build_sample_registry(root, &freg, &treg);
    let sample = find_sample(&sreg, id)?;
    let sd = sample["sample_digest"].as_str().unwrap_or("").to_string();
    let td = sample["template_digest"].as_str().unwrap_or("").to_string();
    let template = find_template(&treg, sample["template_id"].as_str().unwrap_or(""), None);
    let form = resolve_form(&freg, sample["form_id"].as_str().unwrap_or(""), sample["form_version"].as_str().unwrap_or(""))
        .map_err(|i| err("NF-FT-004", format!("样例引用的形态不可用：{}", i["message"].as_str().unwrap_or(""))).with_fix(i["fix"].as_str().unwrap_or("")))?
        .clone();
    let order = sample["order"].clone();
    let mut issues: Vec<Value> = Vec::new();
    // open
    let open_issues: Vec<Value> = po::check_invariants(&order).into_iter().map(|i| issue("open_invalid", &i.path, i.message, "内嵌订单必须通过 nf-production-order/1 + 不变量")).collect();
    if !open_issues.is_empty() { issues.extend(open_issues.clone()); }
    let open = json!({
        "order_id": order["id"], "title": order["title"], "state": order["state"], "valid": open_issues.is_empty(), "issues": open_issues,
        "delivery_form": {"id": order["delivery_form"]["id"], "version": order["delivery_form"]["version"], "form_digest": order["delivery_form"]["form_digest"]},
        "form_origin": order["form_origin"], "input_count": order["inputs"].as_array().map(|a| a.len()).unwrap_or(0),
    });
    // form check on build.delivery
    let fc = validate_delivery(&form, &sample["build"]["delivery"]);
    if fc["passed"].as_bool() != Some(true) {
        issues.push(issue("form_check_failed", "$.build.delivery", format!("form-check 不通过：{:?}", fc["issues"]), "修样例 build.delivery 或模板/形态 units"));
    }
    // can-build
    let mut cb_ok = false;
    let cb_val: Value;
    match crate::can_build::build_can_build(&order, &sample["build"]["plan"], Some(&sample["build"]["inventory"]), 5000, None, None) {
        Ok(cb) => {
            cb_ok = cb["verdict"].as_str() == Some("can_build");
            if !cb_ok {
                let reasons: Vec<String> = cb["reasons"].as_array().map(|a| a.iter().filter_map(Value::as_str).map(str::to_string).collect()).unwrap_or_default();
                issues.push(issue("can_build_failed", "$.build", format!("真实 order-can-build verdict={}：{}", cb["verdict"].as_str().unwrap_or("?"), reasons.join("；")), "修 build.plan/inventory/delivery 或 order；不得假通过"));
            }
            cb_val = json!({
                "verdict": cb["verdict"], "passed": cb_ok, "can_build_digest": cb["can_build_digest"],
                "witness_present": !cb["witness"].is_null(), "blocker_count": cb["blockers"].as_array().map(|a| a.len()).unwrap_or(0),
                "summary": cb["summary"], "delivery_form": cb.get("delivery_form").cloned().unwrap_or(Value::Null),
            });
        }
        Err(e) => {
            cb_val = json!({"verdict": "error", "passed": false, "error": {"code": e.code, "message": e.message, "fix": e.fix}});
            issues.push(issue("can_build_invalid", "$.build", format!("order-can-build 拒绝：{} {}", e.code, e.message), e.fix.clone()));
        }
    }
    // real export in temp dir and compare expected sha
    let md = sample["document"]["markdown"].as_str().unwrap_or("");
    let doc_title = sample["document"]["title"].as_str().unwrap_or("");
    let expected = sample["expected"]["outputs"].as_array().cloned().unwrap_or_default();
    let export_formats = str_vec(sample["expected"].get("export_formats"));
    let temp_base = std::env::temp_dir().join(format!("nf-form-sample-verify-{}-{}", std::process::id(), &sd[..sd.len().min(12)]));
    let _ = fs::remove_dir_all(&temp_base);
    let mut export_rows: Vec<Value> = Vec::new();
    let mut exports_ok = true;
    if export_formats.is_empty() {
        exports_ok = false;
        issues.push(issue("export_missing", "$.expected.export_formats", "样例未声明 export_formats（无法真实导出验证）", "至少声明一个 form.target_formats 内的格式"));
    }
    for fmt in &export_formats {
        let od = temp_base.join(fmt);
        let mut row = json!({"format": fmt, "ok": false});
        let mk = fs::create_dir_all(&od);
        if let Err(e) = mk {
            exports_ok = false;
            row["error"] = json!(format!("创建临时导出目录失败：{e}"));
            export_rows.push(row);
            issues.push(issue("export_failed", "$.expected.export_formats", format!("导出 {fmt} 失败：无法创建临时目录（{e}）"), "检查系统临时目录可写性"));
            continue;
        }
        let out_s = od.to_string_lossy().replace('\\', "/");
        let req_e = json!({
            "markdown": md, "format": fmt, "out_dir": out_s, "manifest": true, "title": doc_title,
            "plan_digest": td, "spec_digest": sd,
        });
        match crate::ops::export::export(&req_e) {
            Ok((code, manifest)) => {
                if code != 0 {
                    exports_ok = false;
                    row["error"] = json!(format!("export exit={code}: {}", manifest["message"].as_str().unwrap_or("failed")));
                    issues.push(issue("export_failed", "$.expected.export_formats", format!("导出 {fmt} 失败（exit={code}）：{}", manifest["message"].as_str().unwrap_or("")), "按导出失败报告修复；不要用失败导出当证据"));
                    export_rows.push(row);
                    continue;
                }
                let files = manifest["files"].as_array().cloned().unwrap_or_default();
                let mut f_ok = !files.is_empty();
                let mut names: Vec<Value> = Vec::new();
                let mut actual_sha = String::new();
                let mut actual_bytes: i64 = 0;
                for f in &files {
                    let name = f["name"].as_str().unwrap_or("");
                    let p = od.join(name);
                    match fs::read(&p) {
                        Ok(bytes) => {
                            let sha = sha256_hex(&bytes);
                            let bytes_ok = bytes.len() as u64 == f["bytes"].as_u64().unwrap_or(u64::MAX) && !bytes.is_empty();
                            let sha_ok = sha == f["sha256"].as_str().unwrap_or("");
                            if !(bytes_ok && sha_ok) { f_ok = false; }
                            if actual_sha.is_empty() { actual_sha = sha.clone(); actual_bytes = bytes.len() as i64; }
                            names.push(json!({"name": name, "sha256": sha, "bytes": bytes.len(), "manifest_sha_matches": sha_ok}));
                        }
                        Err(e) => { f_ok = false; issues.push(issue("export_file_missing", "$.expected.outputs", format!("导出 {fmt} 声明文件 {name} 不存在/不可读：{e}"), "重跑导出或检查 out_dir 权限")); }
                    }
                }
                let manifest_sha = digest_value(&manifest).unwrap_or_default();
                let exp = expected.iter().find(|o| o["format"].as_str() == Some(fmt.as_str()));
                let matches_expected = match exp {
                    Some(e) => {
                        let file0 = files.first().cloned().unwrap_or(Value::Null);
                        e["sha256"].as_str() == Some(actual_sha.as_str())
                            && e["bytes"].as_i64() == Some(actual_bytes)
                            && e["name"].as_str() == file0["name"].as_str()
                            && files.len() == 1
                    }
                    None => false,
                };
                if !matches_expected {
                    exports_ok = false;
                    issues.push(issue("export_output_mismatch", "$.expected.outputs",
                        format!("导出 {fmt} 实际 sha256={actual_sha} bytes={actual_bytes} 与 expected.outputs 声明不一致（或 schema/名称不符）"),
                        "用当前样例文档重新导出并把实际 sha256/bytes/name 写回 expected.outputs；或修回文档内容"));
                }
                if !f_ok { exports_ok = false; issues.push(issue("export_manifest_mismatch", "$.expected.outputs", format!("导出 {fmt} 实际文件与 export manifest 的 sha/bytes 不一致"), "重跑导出；不要手改输出或 manifest")); }
                row = json!({"format": fmt, "ok": f_ok && matches_expected, "outputs": names, "manifest_sha256": manifest_sha,
                    "manifest_source": manifest["source"], "expected_matches": matches_expected, "actual_sha256": actual_sha, "actual_bytes": actual_bytes});
            }
            Err(e) => {
                exports_ok = false;
                row["error"] = json!(format!("{} {}", e.code, e.message));
                issues.push(issue("export_failed", "$.expected.export_formats", format!("导出 {fmt} 失败：{} {}", e.code, e.message), e.fix.clone()));
            }
        }
        export_rows.push(row);
    }
    let _ = fs::remove_dir_all(&temp_base);
    let template_matches = template.as_ref().map(|t| t["template_digest"].as_str() == Some(td.as_str())).unwrap_or(false);
    if !template_matches {
        issues.push(issue("stale_template", "$.template_digest", "当前注册表模板 digest 与样例不一致（样例已过期）", "用当前模板重新生成样例并更新 template_digest/expected outputs"));
    }
    let open_ok = open["valid"].as_bool().unwrap_or(false);
    let fc_ok = fc["passed"].as_bool().unwrap_or(false);
    let passed = open_ok && fc_ok && cb_ok && exports_ok && issues.is_empty();
    let mut report = json!({
        "schema": "nf-form-sample-verify/1",
        "sample_id": sample["id"], "sample_digest": sd,
        "template_id": sample["template_id"], "template_version": template.as_ref().map(|t| t["version"].clone()).unwrap_or(Value::Null), "template_digest": td,
        "form_id": sample["form_id"], "form_version": sample["form_version"], "form_digest": sample["form_digest"],
        "order_id": sample["order_id"],
        "passed": passed, "issues": issues,
        "open": open,
        "form_check": {"passed": fc_ok, "check_digest": fc["check_digest"], "form_digest": fc["form_digest"], "issues": fc["issues"]},
        "can_build": cb_val,
        "export": {"passed": exports_ok, "formats": export_rows},
        "stale": {"is_current": template_matches, "template_found": template.is_ok(), "template_digest_matches": template_matches,
                  "sample_digest_matches": true},
        "source": {"kind": sample["source"]["kind"], "pack_id": sample["source"]["pack_id"], "path": sample["source"]["path"]},
    });
    let d = digest_value(&report).unwrap_or_default();
    report["verify_digest"] = json!(d);
    Ok((0, report))
}

// ---------------------------------------------------------------- ops: write

pub fn form_template_start_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let tid = req_str(req, "template_id")?;
    let root = root_required(req)?;
    if opt_bool(req, "confirm")? != true {
        return Err(err("NF-FT-007", "form-template-start 是写操作（在数据根 orders/ 下新建生产单），需要显式确认 confirm=true / --confirm")
            .with_fix("CLI 加 --confirm；MCP 需 params._meta.consent=true + 含 edit 的 capability grant；无确认零写入").at("$.confirm"));
    }
    let freg = build_form_registry(Some(&root));
    let treg = build_template_registry(Some(&root), &freg);
    let template = find_template(&treg, tid, opt_str(req, "version")?.filter(|s| !s.is_empty()))?;
    let issues = validate_template_draft(&template, &freg, true);
    if let Some(first) = issues.first() {
        return Err(err("NF-FT-009", format!("模板 {tid:?} 无法起手：{}", first["message"].as_str().unwrap_or("")))
            .with_fix(first["fix"].as_str().unwrap_or("用 nf form-template validate 修模板")).at(first["path"].as_str().unwrap_or("$.template_id")));
    }
    let form = resolve_form(&freg, template["form_id"].as_str().unwrap_or(""), template["form_version"].as_str().unwrap_or(""))
        .map_err(|i| err("NF-FT-009", format!("模板所属形态不可用：{}", i["message"].as_str().unwrap_or(""))).with_fix(i["fix"].as_str().unwrap_or("")))?;
    let at = opt_str(req, "at")?.filter(|s| !s.is_empty()).map(str::to_string).unwrap_or_else(now_iso);
    let actor = opt_str(req, "actor")?.filter(|s| !s.is_empty()).unwrap_or("user");
    let id = match opt_str(req, "id")?.filter(|s| !s.is_empty()) {
        Some(s) => {
            if !valid_order_id(s) {
                return Err(err("NF-FT-001", format!("订单 id 不合法：{s:?}"))
                    .with_fix("用 --id po_...（小写字母/数字/连字符，2..63 位）或省略让模板起手生成")
                    .at("$.id"));
            }
            s.to_string()
        }
        None => {
            let base: String = tid.replace('_', "-").chars().filter(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == '-').collect();
            let base = if base.len() > 46 { base[..46].to_string() } else { base };
            let mut chosen = String::new();
            let orders_dir = root.join("orders");
            for n in 1..10000 {
                let cand = format!("po_ft-{base}-{n:03}");
                if !orders_dir.join(format!("{cand}.json")).exists() && !orders_dir.join(format!("{cand}.lock")).exists() { chosen = cand; break; }
            }
            if chosen.is_empty() { return Err(err("NF-FT-020", "无法为起手订单生成唯一 id（尝试 9999 次）").with_fix("显式传 --id po_...")); }
            chosen
        }
    };
    let td = template["template_digest"].as_str().unwrap_or("").to_string();
    let title_override = opt_str(req, "title")?.filter(|s| !s.is_empty());
    let order = build_order_from_template(&template, form, &id, title_override, &at, actor, &td, &template["source"])
        .map_err(|e| err("NF-FT-009", format!("无法按模板生成合法订单（{}）：{}", e.code, e.message)).with_fix(e.fix.clone()).at(e.path.clone().unwrap_or_else(|| "$.starter".to_string())))?;
    let path = atomic_write_locked(&root, &id, &order, "NF-FT-008")?;
    let path_s = path.to_string_lossy().replace('\\', "/");
    Ok((0, json!({
        "schema": "nf-form-template-start/1", "ok": true, "created": true,
        "order_id": id, "order": order, "path": path_s, "rel_path": format!("orders/{id}.json"),
        "template_id": template["id"], "template_version": template["version"], "template_digest": td,
        "form_id": form["id"], "form_version": form["version"], "form_digest": form["form_digest"],
        "delivery_units": starter_units(&template), "target_formats": template["starter"]["target_formats"],
        "derived_from": {"kind": "form_template_start", "template_id": template["id"], "template_version": template["version"],
                         "template_digest": td, "form_id": form["id"], "form_version": form["version"], "form_digest": form["form_digest"],
                         "source": template["source"]},
        "at": at, "by": actor,
        "next": [format!("nf order show {id} --root <root>"), format!("nf order can-build {id} --root <root> --plan <plan.json> --inventory <inv.json> --delivery <delivery.json>")],
    })))
}

pub fn form_sample_open_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let id = req_str(req, "id")?;
    let root = root_required(req)?;
    if opt_bool(req, "confirm")? != true {
        return Err(err("NF-FT-013", "form-sample-open 是写操作（把样例内嵌订单写入数据根 orders/），需要显式确认 confirm=true / --confirm")
            .with_fix("CLI 加 --confirm；MCP 需 params._meta.consent=true + 含 edit 的 capability grant；open 不覆盖内容不同的旧单").at("$.confirm"));
    }
    let freg = build_form_registry(Some(&root));
    let treg = build_template_registry(Some(&root), &freg);
    let sreg = build_sample_registry(Some(&root), &freg, &treg);
    let sample = find_sample(&sreg, id)?;
    let order = sample["order"].clone();
    let oid = order["id"].as_str().unwrap_or("").to_string();
    if !valid_order_id(&oid) {
        return Err(err("NF-FT-016", format!("样例内嵌订单 id 不合法：{oid:?}")));
    }
    let path = root.join("orders").join(format!("{oid}.json"));
    let mut already = false;
    if path.exists() {
        match fs::read(&path).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()) {
            Some(cur) if cur == order => { already = true; }
            _ => {
                return Err(err("NF-FT-014", format!("样例订单 {oid} 已存在于 {}，且与样例内容不同（不覆盖旧单）", path.display()))
                    .with_fix("换一个 --root，或先处理已有订单；样例打开不会覆盖内容不同的旧单").at("$.id"));
            }
        }
    }
    if !already {
        let _ = atomic_write_locked(&root, &oid, &order, "NF-FT-014")?;
    }
    let path_s = path.to_string_lossy().replace('\\', "/");
    Ok((0, json!({
        "schema": "nf-form-sample-open/1", "ok": true, "already": already,
        "order_id": oid, "order": order, "path": path_s, "rel_path": format!("orders/{oid}.json"),
        "sample_id": sample["id"], "sample_digest": sample["sample_digest"],
        "template_id": sample["template_id"], "template_digest": sample["template_digest"],
        "form_id": sample["form_id"], "form_version": sample["form_version"], "form_digest": sample["form_digest"],
        "next": [format!("nf order show {oid} --root <root>"), format!("nf form-sample verify {id} --root <root>")],
    })))
}

pub fn form_sample_export_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let id = req_str(req, "id")?;
    let fmt = req_str(req, "format")?;
    if opt_bool(req, "confirm")? != true {
        return Err(err("NF-FT-010", "form-sample-export 是写操作（在 out_dir 真实导出文件 + manifest），需要显式确认 confirm=true / --confirm")
            .with_fix("CLI 加 --confirm；MCP 需 params._meta.consent=true + 含 edit 的 capability grant").at("$.confirm"));
    }
    let root_s = opt_str(req, "root")?.filter(|s| !s.is_empty()).map(str::to_string);
    let root = root_s.as_deref().map(Path::new);
    let freg = build_form_registry(root);
    let treg = build_template_registry(root, &freg);
    let sreg = build_sample_registry(root, &freg, &treg);
    let sample = find_sample(&sreg, id)?;
    let form = resolve_form(&freg, sample["form_id"].as_str().unwrap_or(""), sample["form_version"].as_str().unwrap_or(""))
        .map_err(|i| err("NF-FT-011", format!("样例所属形态不可用：{}", i["message"].as_str().unwrap_or(""))).with_fix(i["fix"].as_str().unwrap_or("")))?;
    let form_targets = str_vec(form.get("target_formats"));
    if !form_targets.iter().any(|x| x == fmt) {
        return Err(err("NF-FT-011", format!("导出格式 {fmt:?} 不在形态 {}@{} 的 target_formats（{form_targets:?}）中", sample["form_id"], sample["form_version"]))
            .with_fix(format!("改用形态允许格式之一 {form_targets:?}")).at("$.format"));
    }
    let exp_formats = str_vec(sample["expected"].get("export_formats"));
    if !exp_formats.iter().any(|x| x == fmt) {
        return Err(err("NF-FT-011", format!("导出格式 {fmt:?} 未在样例 expected.export_formats（{exp_formats:?}）声明"))
            .with_fix(format!("只导出样例声明的格式 {exp_formats:?}，或更新样例 expected 后重验")).at("$.format"));
    }
    let out_dir: PathBuf = match opt_str(req, "out_dir")?.filter(|s| !s.is_empty()) {
        Some(s) => PathBuf::from(s.replace('\\', "/")),
        None => {
            let r = root.ok_or_else(|| err("NF-FT-001", "form-sample-export 需要 root（默认 out_dir=<root>/form-sample-exports/<id>/<format>）或显式 out_dir")
                .with_fix("给 --root <数据根>，或 --out <导出目录>").at("$.root"))?;
            r.join("form-sample-exports").join(id).join(fmt)
        }
    };
    fs::create_dir_all(&out_dir).map_err(|e| err("NF-FT-016", format!("创建导出目录失败：{}（{e}）", out_dir.display())).with_fix("换可写的 out_dir/root 或检查权限"))?;
    let sd = sample["sample_digest"].as_str().unwrap_or("").to_string();
    let td = sample["template_digest"].as_str().unwrap_or("").to_string();
    let md = sample["document"]["markdown"].as_str().unwrap_or("");
    let title = opt_str(req, "title")?.filter(|s| !s.is_empty()).unwrap_or(sample["document"]["title"].as_str().unwrap_or(""));
    let at = opt_str(req, "at")?.filter(|s| !s.is_empty()).map(str::to_string).unwrap_or_else(now_iso);
    let by = opt_str(req, "by")?.filter(|s| !s.is_empty()).unwrap_or("user");
    let out_s = out_dir.to_string_lossy().replace('\\', "/");
    let req_e = json!({
        "markdown": md, "format": fmt, "out_dir": out_s, "manifest": true, "title": title,
        "plan_digest": td, "spec_digest": sd,
    });
    let (code, manifest) = match crate::ops::export::export(&req_e) {
        Ok(x) => x,
        Err(e) => return Err(err("NF-FT-012", format!("样例导出失败（{}）：{}", e.code, e.message)).with_fix(e.fix.clone()).at("$.format")),
    };
    if code != 0 {
        return Err(err("NF-FT-012", format!("样例导出失败（exit={code}）：{}", manifest["message"].as_str().unwrap_or("export failed")))
            .with_fix(manifest["fix"].as_str().unwrap_or("检查 out_dir 可写与导出格式")).at("$.format"));
    }
    let files = manifest["files"].as_array().cloned().unwrap_or_default();
    if files.is_empty() { return Err(err("NF-FT-012", "导出成功但 manifest.files 为空（不当作通过）").with_fix("检查核心 export 行为")); }
    let mut out_files: Vec<Value> = Vec::new();
    for f in &files {
        let name = f["name"].as_str().unwrap_or("");
        let p = out_dir.join(name);
        let bytes = fs::read(&p).map_err(|e| err("NF-FT-012", format!("导出文件缺失/不可读：{}（{e}）", p.display())).with_fix("检查 out_dir 权限后重跑导出"))?;
        if bytes.is_empty() { return Err(err("NF-FT-012", format!("导出文件为空：{}", p.display())).with_fix("检查样例文档非空；重跑导出")); }
        let sha = sha256_hex(&bytes);
        if sha != f["sha256"].as_str().unwrap_or("") || bytes.len() as u64 != f["bytes"].as_u64().unwrap_or(u64::MAX) {
            return Err(err("NF-FT-012", format!("导出文件 {} 实际 sha/bytes 与 manifest 不一致（不当作通过）", p.display()))
                .with_fix("重跑导出；不要手改输出文件或 manifest"));
        }
        out_files.push(json!({"name": name, "sha256": sha, "bytes": bytes.len(), "path": p.to_string_lossy().replace('\\', "/")}));
    }
    let manifest_path = out_dir.join("manifest.json");
    let manifest_sha = digest_value(&manifest).unwrap_or_default();
    let exp = sample["expected"]["outputs"].as_array().and_then(|a| a.iter().find(|o| o["format"].as_str() == Some(fmt))).cloned();
    let actual_first = out_files.first().cloned().unwrap_or(Value::Null);
    let expected_matches = match &exp {
        Some(e) => e["sha256"].as_str() == actual_first["sha256"].as_str() && e["bytes"].as_i64() == actual_first["bytes"].as_i64()
            && e["name"].as_str() == actual_first["name"].as_str() && out_files.len() == 1,
        None => false,
    };
    let mut report = json!({
        "schema": "nf-form-sample-export/1", "ok": true,
        "sample_id": sample["id"], "sample_digest": sd,
        "template_id": sample["template_id"], "template_digest": td,
        "form_id": sample["form_id"], "form_version": sample["form_version"], "form_digest": sample["form_digest"],
        "order_id": sample["order_id"], "format": fmt,
        "out_dir": out_s, "files": out_files, "manifest": manifest,
        "manifest_path": manifest_path.to_string_lossy().replace('\\', "/"), "manifest_sha256": manifest_sha,
        "expected": exp.clone().unwrap_or(Value::Null), "expected_matches": expected_matches,
        "exported_at": at, "by": by,
        "chain": {"sample_digest": sd, "template_digest": td, "markdown_digest": manifest["source"]["markdown_digest"],
                  "manifest_source": manifest["source"], "output_sha256": actual_first["sha256"]},
    });
    let d = digest_value(&report).unwrap_or_default();
    report["export_digest"] = json!(d);
    Ok((0, report))
}
