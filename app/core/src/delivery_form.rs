//! V6-29 交付形态注册表（nf-delivery-form/1）：数据契约 + 注册表 + 通用 validator + 生产单必选/预检。
//!
//! - 内置 longform/cards/qa 三形态是数据文件（app/fixtures/delivery-forms/*.json，include_str! 编译期嵌入）。
//! - 域包可在 <root>/domain_packs/installed/<pack>/forms/*.json 放纯数据 form；registry 合并 builtin + 域包。
//!   同名 id 冲突/内置被覆盖/非法 schema/未知 target format → fail-closed：进 conflicts/invalid，不进可选 forms。
//! - 通用 validator 只按 form 数据（units/required_units/order/target_formats/checks 白名单）对账，无 per-form 分支、无 eval。
//! - 生产单 delivery_form 记录 id/version/form_digest/source/snapshot；旧单缺字段=显式 legacy（可读可查，预检保持旧语义）。
//! - 预检：order-can-build 带 delivery（units/formats）时把 form 校验转成 blockers；缺交付内容/形态不可用/违规 → cannot_build。

use crate::canonical::{digest_value, sha256_hex};
use crate::error::CoreError;
use crate::ops::{opt_str, req_str};
use crate::schema::{validate, SchemaIssue};
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::fs;
use std::path::Path;

pub const ERROR_CODES: [&str; 10] = [
    "NF-DF-001", "NF-DF-002", "NF-DF-003", "NF-DF-004", "NF-DF-005",
    "NF-DF-006", "NF-DF-007", "NF-DF-008", "NF-DF-009", "NF-DF-010",
];

const BUILTIN_FORMS: [(&str, &str); 3] = [
    ("longform", include_str!("../../fixtures/delivery-forms/longform.json")),
    ("cards", include_str!("../../fixtures/delivery-forms/cards.json")),
    ("qa", include_str!("../../fixtures/delivery-forms/qa.json")),
];

pub const SUPPORTED_TARGET_FORMATS: [&str; 7] = ["md", "html", "docx", "pdf", "epub", "txt", "json"];
pub const CHECK_KINDS: [&str; 3] = ["required_units", "ordered_units", "target_formats_supported"];
const MAX_FORM_BYTES: u64 = 512 * 1024;

fn df_err(code: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message)
}

fn esc(path: &str) -> String {
    path.to_string()
}

fn form_issue(code: &str, path: &str, unit_id: Option<&str>, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({
        "code": code,
        "path": esc(path),
        "unit_id": unit_id,
        "message": message.into(),
        "fix": fix.into()
    })
}

/// form_digest：除 source/form_digest 外的契约内容 canonical sha256。
pub fn form_digest_of(form: &Value) -> Result<String, CoreError> {
    let mut m = Map::new();
    for k in ["schema", "id", "title", "version", "units", "required_units", "order", "target_formats", "checks"] {
        m.insert(k.to_string(), form.get(k).cloned().unwrap_or(Value::Null));
    }
    digest_value(&Value::Object(m))
}

fn builtin_source(id: &str) -> Value {
    json!({"kind": "builtin", "pack_id": "builtin", "pack_version": "builtin", "pack_digest": null,
           "path": format!("builtin/{id}.json"), "file_digest": null})
}

fn parse_form(text: &str) -> Option<Value> {
    serde_json::from_str::<Value>(text).ok().filter(|v| v.is_object())
}

/// 校验一份 form 草稿（schema + 语义）。返回 issues（空=合法）；每项带 code/path/unit_id/message/fix。
pub fn validate_form_draft(form: &Value) -> Vec<Value> {
    let mut out = Vec::new();
    let schema_issues = validate("nf-delivery-form", form);
    if !schema_issues.is_empty() {
        for i in &schema_issues {
            out.push(form_issue(
                "schema_invalid",
                &i.path,
                None,
                format!("nf-delivery-form schema 不合法：{}", i.message),
                "按 app/schema/nf-delivery-form.schema.json 修（units/required_units/order/target_formats/checks/version 等必填且受白名单约束）",
            ));
        }
        return out;
    }
    let units = form["units"].as_array().cloned().unwrap_or_default();
    let mut id_order: BTreeMap<String, i64> = BTreeMap::new();
    let mut seen_orders: BTreeMap<i64, String> = BTreeMap::new();
    let mut req_from_units: Vec<String> = Vec::new();
    for (i, u) in units.iter().enumerate() {
        let id = u["id"].as_str().unwrap_or("").to_string();
        let ord = u["order"].as_i64().unwrap_or(0);
        if id_order.insert(id.clone(), ord).is_some() {
            out.push(form_issue("duplicate_unit", &format!("$.units[{i}].id"), Some(&id),
                format!("unit id 重复：{id}"), "每个 unit id 在 units 中只能出现一次"));
        }
        if let Some(prev) = seen_orders.insert(ord, id.clone()) {
            out.push(form_issue("duplicate_unit_order", &format!("$.units[{i}].order"), Some(&id),
                format!("order={ord} 重复（{prev} 与 {id}）"), "units[].order 必须唯一且构成 1..n"));
        }
        let min = u.get("min").and_then(Value::as_i64).unwrap_or(1);
        let max = u.get("max").and_then(Value::as_i64);
        if u["required"].as_bool() == Some(true) {
            req_from_units.push(id.clone());
            if min < 1 {
                out.push(form_issue("required_min_zero", &format!("$.units[{i}].min"), Some(&id),
                    format!("必填单元 {id} 的 min 必须 >= 1"), "把 min 设为 1（或缺省）"));
            }
        }
        if let Some(mx) = max {
            if mx < min {
                out.push(form_issue("min_gt_max", &format!("$.units[{i}].max"), Some(&id),
                    format!("单元 {id} min={min} > max={mx}"), "调整 min/max 使 min <= max"));
            }
        }
    }
    let n = units.len() as i64;
    let mut sorted_orders: Vec<i64> = seen_orders.keys().cloned().collect();
    sorted_orders.sort();
    if sorted_orders != (1..=n).collect::<Vec<i64>>() {
        out.push(form_issue("unit_order_not_contiguous", "$.units", None,
            format!("units[].order 必须恰为 1..{n} 且唯一（当前 {sorted_orders:?}）"), "按阅读顺序重排 units[].order=1..n"));
    }
    let mut req_from_units_sorted = req_from_units.clone();
    req_from_units_sorted.sort();
    let mut decl_req: Vec<String> = form["required_units"].as_array().map(|a| a.iter().filter_map(Value::as_str).map(str::to_string).collect()).unwrap_or_default();
    decl_req.sort();
    if decl_req != req_from_units_sorted {
        out.push(form_issue("required_units_mismatch", "$.required_units", None,
            format!("required_units（{decl_req:?}）必须恰等于 units 中 required=true 的 id 集合（{req_from_units_sorted:?}）"),
            "同步 required_units 与 units[].required（单一真相，不允许两处互相矛盾）"));
    }
    let order_ids: Vec<String> = form["order"].as_array().map(|a| a.iter().filter_map(Value::as_str).map(str::to_string).collect()).unwrap_or_default();
    let mut by_order: Vec<(i64, String)> = id_order.iter().map(|(k, v)| (*v, k.clone())).collect();
    by_order.sort();
    let expected_order: Vec<String> = by_order.into_iter().map(|(_, k)| k).collect();
    if order_ids != expected_order {
        out.push(form_issue("order_mismatch", "$.order", None,
            format!("order（{order_ids:?}）必须恰是 units 按 order 升序的 id 列表（{expected_order:?}）"),
            "同步 order 与 units[].order（顺序只有一份真相）"));
    }
    let targets: Vec<String> = form["target_formats"].as_array().map(|a| a.iter().filter_map(Value::as_str).map(str::to_string).collect()).unwrap_or_default();
    for (i, t) in targets.iter().enumerate() {
        if !SUPPORTED_TARGET_FORMATS.contains(&t.as_str()) {
            out.push(form_issue("unsupported_target_format", &format!("$.target_formats[{i}]"), None,
                format!("target_format {t:?} 不在 V6-10 支持集 {SUPPORTED_TARGET_FORMATS:?}"), "改为受支持的目标格式"));
        }
    }
    let checks: Vec<String> = form["checks"].as_array().map(|a| a.iter().filter_map(Value::as_str).map(str::to_string).collect()).unwrap_or_default();
    for (i, c) in checks.iter().enumerate() {
        if !CHECK_KINDS.contains(&c.as_str()) {
            out.push(form_issue("unknown_check", &format!("$.checks[{i}]"), None,
                format!("未知 check kind {c:?}（白名单 {CHECK_KINDS:?}；不执行脚本/eval）"), "只使用白名单 check kind"));
        }
    }
    if let Some(decl) = form.get("form_digest").and_then(Value::as_str) {
        match form_digest_of(form) {
            Ok(d) if d == decl => {}
            Ok(d) => out.push(form_issue("digest_mismatch", "$.form_digest", None,
                format!("form_digest 与内容复算不符（声明 {decl}，复算 {d}）"), "删掉 form_digest 让注册表重算，或按内容重新生成")),
            Err(e) => out.push(form_issue("digest_mismatch", "$.form_digest", None, format!("form_digest 无法复算：{}", e.message), "修 units/order 等字段后重算")),
        }
    }
    out
}

fn enrich_form(raw: &Value, source: Value) -> Result<Value, CoreError> {
    let digest = form_digest_of(raw)?;
    let mut obj = raw.as_object().cloned().unwrap_or_default();
    obj.insert("source".to_string(), source);
    obj.insert("form_digest".to_string(), json!(digest));
    Ok(Value::Object(obj))
}

pub fn builtin_forms() -> Vec<Value> {
    let mut out = Vec::new();
    for (id, text) in BUILTIN_FORMS {
        if let Some(raw) = parse_form(text) {
            if let Ok(f) = enrich_form(&raw, builtin_source(id)) {
                out.push(f);
            }
        }
    }
    out
}

fn scan_domain_forms(root: &Path) -> (Vec<(Value, Value, Option<String>)>, Vec<Value>) {
    let mut out: Vec<(Value, Value, Option<String>)> = Vec::new();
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
        let fdir = installed.join(&pack).join("forms");
        if !fdir.is_dir() {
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
        if let Ok(rd) = fs::read_dir(&fdir) {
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
            let rel = format!("forms/{name}");
            let path = fdir.join(&name);
            let mut source = json!({"kind": "domain-pack", "pack_id": pack, "pack_version": if pack_version.is_empty() { Value::Null } else { json!(pack_version) },
                "pack_digest": if pack_digest.is_some() { json!(pack_digest.clone().unwrap()) } else { Value::Null }, "path": rel, "file_digest": null});
            let meta = fs::metadata(&path).ok();
            if meta.as_ref().map(|m| m.len() > MAX_FORM_BYTES).unwrap_or(false) {
                invalid.push(json!({"id": null, "path": rel, "source": source, "code": "form_too_large",
                    "message": format!("form 文件超过 {MAX_FORM_BYTES} 字节上限（不读入）"), "fix": "拆小/只声明数据契约，不含大段内容"}));
                continue;
            }
            let bytes = match fs::read(&path) {
                Ok(b) => b,
                Err(e) => {
                    invalid.push(json!({"id": null, "path": rel, "source": source, "code": "form_unreadable", "message": format!("读取失败：{e}"), "fix": "检查文件权限"}));
                    continue;
                }
            };
            source["file_digest"] = json!(sha256_hex(&bytes));
            let parsed = serde_json::from_slice::<Value>(&bytes).ok().filter(|v| v.is_object());
            match parsed {
                Some(v) => out.push((v, source, Some(pack.clone()))),
                None => invalid.push(json!({"id": null, "path": rel, "source": source, "code": "form_bad_json",
                    "message": "forms/*.json 不是合法 JSON object", "fix": "修 JSON 语法/顶层 object；坏 form 不进入注册表"})),
            }
        }
    }
    (out, invalid)
}

fn form_summary(f: &Value) -> Value {
    json!({
        "id": f["id"], "title": f["title"], "version": f["version"], "form_digest": f["form_digest"],
        "source": {"kind": f.pointer("/source/kind").cloned().unwrap_or(Value::Null), "pack_id": f.pointer("/source/pack_id").cloned().unwrap_or(Value::Null), "path": f.pointer("/source/path").cloned().unwrap_or(Value::Null)},
        "unit_count": f["units"].as_array().map(|a| a.len()).unwrap_or(0),
        "required_units": f["required_units"], "target_formats": f["target_formats"], "checks": f["checks"]
    })
}

/// 构建合并注册表（builtin + 域包 forms）。纯读、确定性；冲突/坏数据 fail-closed（不进 forms）。
pub fn build_registry(root: Option<&Path>) -> Value {
    let mut cands: Vec<(Value, Value)> = Vec::new();
    for (id, text) in BUILTIN_FORMS {
        if let Some(raw) = parse_form(text) {
            cands.push((raw, builtin_source(id)));
        }
    }
    let mut invalid: Vec<Value> = Vec::new();
    if let Some(r) = root {
        let (mut dom, mut inv) = scan_domain_forms(r);
        invalid.append(&mut inv);
        for (raw, source, _pack) in dom.drain(..) {
            cands.push((raw, source));
        }
    }
    let mut valid: Vec<Value> = Vec::new();
    for (raw, source) in cands {
        let issues = validate_form_draft(&raw);
        let id = raw.get("id").and_then(Value::as_str).map(str::to_string);
        if !issues.is_empty() {
            let first = &issues[0];
            invalid.push(json!({
                "id": id, "path": source.get("path").cloned().unwrap_or(Value::Null), "source": source,
                "code": first["code"], "message": first["message"], "fix": first["fix"], "issues": issues
            }));
            continue;
        }
        match enrich_form(&raw, source.clone()) {
            Ok(f) => valid.push(f),
            Err(e) => invalid.push(json!({"id": id, "path": source.get("path").cloned().unwrap_or(Value::Null), "source": source,
                "code": "form_digest_error", "message": e.message, "fix": "修 form 数据后重试"})),
        }
    }
    valid.sort_by(|a, b| {
        (a["id"].as_str().unwrap_or(""), a["version"].as_str().unwrap_or(""), a.pointer("/source/path").and_then(Value::as_str).unwrap_or(""))
            .cmp(&(b["id"].as_str().unwrap_or(""), b["version"].as_str().unwrap_or(""), b.pointer("/source/path").and_then(Value::as_str).unwrap_or("")))
    });
    let mut forms: Vec<Value> = Vec::new();
    let mut conflicts: Vec<Value> = Vec::new();
    let mut i = 0usize;
    while i < valid.len() {
        let id = valid[i]["id"].as_str().unwrap_or("").to_string();
        let mut j = i + 1;
        while j < valid.len() && valid[j]["id"].as_str() == Some(id.as_str()) { j += 1; }
        if j - i == 1 {
            forms.push(valid[i].clone());
        } else {
            let group = &valid[i..j];
            let has_builtin = group.iter().any(|f| f.pointer("/source/kind").and_then(Value::as_str) == Some("builtin"));
            let distinct: std::collections::BTreeSet<&str> = group.iter().filter_map(|f| f["form_digest"].as_str()).collect();
            let kind = if has_builtin { "builtin_conflict" } else if distinct.len() > 1 { "digest_conflict" } else { "duplicate_id" };
            let message = if has_builtin {
                format!("form id {id:?} 与内置形态冲突（builtin 不可被域包静默覆盖）；该 id 整体不可选")
            } else if distinct.len() > 1 {
                format!("form id {id:?} 在多个来源出现且 digest 不同（冲突）；该 id 整体不可选")
            } else {
                format!("form id {id:?} 重复出现（多个来源同 id）；该 id 整体不可选")
            };
            let sources: Vec<Value> = group.iter().map(|f| json!({
                "kind": f.pointer("/source/kind").cloned().unwrap_or(Value::Null),
                "pack_id": f.pointer("/source/pack_id").cloned().unwrap_or(Value::Null),
                "path": f.pointer("/source/path").cloned().unwrap_or(Value::Null),
                "version": f["version"], "form_digest": f["form_digest"]
            })).collect();
            conflicts.push(json!({"id": id, "kind": kind, "message": message,
                "fix": "换一个唯一 form id，或从域包移除与内置/其他来源冲突的 form；冲突解决前该 id 不可选、不可用于建单",
                "sources": sources}));
        }
        i = j;
    }
    conflicts.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    invalid.sort_by(|a, b| (a["path"].as_str().unwrap_or(""), a["code"].as_str().unwrap_or("")).cmp(&(b["path"].as_str().unwrap_or(""), b["code"].as_str().unwrap_or(""))));
    let mut reg = json!({
        "schema": "nf-delivery-form-registry/1",
        "forms": forms,
        "summaries": forms.iter().map(form_summary).collect::<Vec<_>>(),
        "conflicts": conflicts,
        "invalid": invalid,
        "counts": {"forms": forms.len(), "conflicts": conflicts.len(), "invalid": invalid.len()},
    });
    let digest = digest_value(&reg).unwrap_or_default();
    reg["registry_digest"] = json!(digest);
    reg
}

fn find_form(reg: &Value, id: &str, version: Option<&str>, digest: Option<&str>) -> Result<Value, CoreError> {
    if let Some(c) = reg["conflicts"].as_array().and_then(|a| a.iter().find(|c| c["id"].as_str() == Some(id))) {
        return Err(df_err("NF-DF-004", format!("交付形态 {id:?} 处于注册表冲突状态（{}），不可选择", c["kind"].as_str().unwrap_or("conflict")))
            .with_fix("先解决注册表冲突（见 form list 的 conflicts）：换唯一 id 或移除冲突/覆盖内置的 form")
            .at("$.delivery_form.id"));
    }
    let forms = reg["forms"].as_array().cloned().unwrap_or_default();
    let by_id: Vec<&Value> = forms.iter().filter(|f| f["id"].as_str() == Some(id)).collect();
    if by_id.is_empty() {
        if reg["invalid"].as_array().map(|a| a.iter().any(|x| x["id"].as_str() == Some(id))).unwrap_or(false) {
            return Err(df_err("NF-DF-005", format!("交付形态 {id:?} 的注册数据非法（见 form list 的 invalid），未注册不可选择"))
                .with_fix("修该 form 数据使其通过 nf-delivery-form/1 schema + 语义校验").at("$.delivery_form.id"));
        }
        return Err(df_err("NF-DF-001", format!("未知交付形态 {id:?}（未在注册表登记）"))
            .with_fix("用 nf form list 查看已注册形态（builtin + 已装域包 forms）").at("$.delivery_form.id"));
    }
    let mut chosen: Option<&Value> = None;
    if let Some(v) = version {
        chosen = by_id.iter().copied().find(|f| f["version"].as_str() == Some(v));
        if chosen.is_none() {
            return Err(df_err("NF-DF-002", format!("交付形态 {id:?} 的 version {v:?} 不在注册表（可用：{:?}）", by_id.iter().filter_map(|f| f["version"].as_str()).collect::<Vec<_>>()))
                .with_fix("改用 form list 里的 version，或安装/发布对应版本域包").at("$.delivery_form.version"));
        }
    } else {
        chosen = by_id.first().copied();
    }
    let f = chosen.unwrap();
    if let Some(d) = digest {
        if f["form_digest"].as_str() != Some(d) {
            return Err(df_err("NF-DF-003", format!("交付形态 {id}@{version:?} 的 form_digest 与注册表不一致（请求 {d}）"))
                .with_fix("不要手改 digest；用注册表当前的 form_digest（旧单用其归档 snapshot 校验）").at("$.delivery_form.form_digest"));
        }
    }
    Ok(f.clone())
}

/// 解析生产单新建时的 delivery_form 选择（id 字符串或 {id,version?,digest?}）→ 归档对象（id/version/form_digest/source/snapshot）。
pub fn resolve_order_delivery_form(req: &Value, df: &Value, at: &str) -> Result<Value, CoreError> {
    let root_s = opt_str(req, "root")?.filter(|s| !s.is_empty());
    let root = root_s.map(Path::new);
    let (id, version, digest) = if let Some(s) = df.as_str() {
        (s.to_string(), None, None)
    } else if let Some(o) = df.as_object() {
        let id = o.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        if id.is_empty() {
            return Err(df_err("NF-DF-006", "delivery_form 必须是已注册 form id 或含 id 的对象").with_fix("例：--form longform 或 {\"id\":\"longform\"}").at("$.delivery_form.id"));
        }
        let v = o.get("version").and_then(Value::as_str).map(str::to_string);
        let d = o.get("form_digest").or_else(|| o.get("digest")).and_then(Value::as_str).map(str::to_string);
        (id, v, d)
    } else {
        return Err(df_err("NF-DF-006", "delivery_form 必须是已注册 form id 字符串或 {id,version?,form_digest?} 对象").at("$.delivery_form"));
    };
    let reg = build_registry(root);
    let form = find_form(&reg, &id, version.as_deref(), digest.as_deref())?;
    Ok(json!({
        "id": form["id"], "version": form["version"], "form_digest": form["form_digest"], "title": form["title"],
        "source": form["source"], "snapshot": form, "selected_at": at
    }))
}

/// 生产单不变量：已选 delivery_form 的归档 digest 必须与 snapshot（或内置数据）复算一致；旧单缺失=legacy 允许。
pub fn check_order_delivery_form(order: &Value) -> Vec<SchemaIssue> {
    let mut issues = Vec::new();
    let Some(df) = order.get("delivery_form").filter(|v| !v.is_null()) else { return issues; };
    if !df.is_object() {
        issues.push(SchemaIssue { path: "$.delivery_form".to_string(), message: "delivery_form 必须是对象（id/version/form_digest/snapshot）".to_string() });
        return issues;
    }
    let id = df["id"].as_str().unwrap_or("");
    let version = df["version"].as_str().unwrap_or("");
    let digest = df["form_digest"].as_str().unwrap_or("");
    if let Some(snap) = df.get("snapshot").filter(|v| v.is_object()) {
        match form_digest_of(snap) {
            Ok(d) if d == digest => {}
            Ok(d) => issues.push(SchemaIssue { path: "$.delivery_form.form_digest".to_string(),
                message: format!("delivery_form.form_digest={digest} 与 snapshot 复算 digest {d} 不一致（归档被改/损坏）") }),
            Err(_) => issues.push(SchemaIssue { path: "$.delivery_form.snapshot".to_string(), message: "delivery_form.snapshot 无法复算 form_digest".to_string() }),
        }
        if snap["id"].as_str() != Some(id) || snap["version"].as_str() != Some(version) {
            issues.push(SchemaIssue { path: "$.delivery_form.snapshot".to_string(),
                message: format!("delivery_form snapshot id/version（{}@{}）与归档 id/version（{id}@{version}）不一致", snap["id"], snap["version"]) });
        }
    } else if let Some(text) = BUILTIN_FORMS.iter().find(|(bid, _)| *bid == id).map(|(_, t)| *t) {
        if let Some(raw) = parse_form(text) {
            match form_digest_of(&raw) {
                Ok(d) if d == digest && raw["version"].as_str() == Some(version) => {}
                _ => issues.push(SchemaIssue { path: "$.delivery_form.form_digest".to_string(),
                    message: format!("delivery_form {id}@{version} digest 与内置形态不一致，且无 snapshot 可追") }),
            }
        }
    } else {
        issues.push(SchemaIssue { path: "$.delivery_form.snapshot".to_string(),
            message: format!("delivery_form {id}@{version} 不是内置形态且缺 snapshot：无法在域包卸载后追溯校验") });
    }
    issues
}

// ------------------------------------------------------------------ 通用 validator

fn delivery_units(delivery: &Value) -> (Vec<String>, Vec<Value>, bool) {
    // returns (unit ids in delivery order, malformed issue descriptors, ok)
    let mut ids: Vec<String> = Vec::new();
    let mut bad: Vec<Value> = Vec::new();
    let arr = delivery.get("units").and_then(Value::as_array).cloned().unwrap_or_default();
    for (i, u) in arr.iter().enumerate() {
        if let Some(s) = u.as_str() {
            ids.push(s.to_string());
        } else if let Some(id) = u.get("id").and_then(Value::as_str) {
            ids.push(id.to_string());
        } else {
            bad.push(json!({"i": i, "message": "units[] 项必须是 unit id 字符串或含 id 的对象"}));
        }
    }
    (ids, bad, true)
}

fn delivery_formats(delivery: &Value) -> (Vec<String>, Option<Value>) {
    let v = delivery.get("formats").or_else(|| delivery.get("target_formats"));
    match v {
        None | Some(Value::Null) => (Vec::new(), None),
        Some(Value::Array(a)) => {
            let mut out = Vec::new();
            for (i, x) in a.iter().enumerate() {
                match x.as_str() {
                    Some(s) => out.push(s.to_string()),
                    None => return (out, Some(json!({"i": i, "message": "formats[] 必须是字符串数组"}))),
                }
            }
            (out, None)
        }
        Some(_) => (Vec::new(), Some(json!({"i": 0, "message": "formats 必须是字符串数组"}))),
    }
}

/// 通用校验：form（已注册 enriched 契约）× delivery（{units:[id|{id,kind?}], formats:[...]}）→ nf-delivery-form-check/1。
pub fn validate_delivery(form: &Value, delivery: &Value) -> Value {
    let mut issues: Vec<Value> = Vec::new();
    let units_def = form["units"].as_array().cloned().unwrap_or_default();
    let mut defs: BTreeMap<String, Value> = BTreeMap::new();
    for u in &units_def {
        if let Some(id) = u["id"].as_str() {
            defs.insert(id.to_string(), u.clone());
        }
    }
    let checks: Vec<String> = form["checks"].as_array().map(|a| a.iter().filter_map(Value::as_str).map(str::to_string).collect()).unwrap_or_default();
    let has_check = |name: &str| checks.iter().any(|c| c == name);
    let targets: Vec<String> = form["target_formats"].as_array().map(|a| a.iter().filter_map(Value::as_str).map(str::to_string).collect()).unwrap_or_default();
    let (ids, bad, _) = delivery_units(delivery);
    for b in &bad {
        let i = b["i"].as_u64().unwrap_or(0);
        issues.push(form_issue("invalid_unit_entry", &format!("$.units[{i}]"), None, b["message"].as_str().unwrap_or(""), "每项给 unit id 字符串或 {id,kind?}"));
    }
    let (formats, fmt_bad) = delivery_formats(delivery);
    if let Some(b) = &fmt_bad {
        let i = b["i"].as_u64().unwrap_or(0);
        issues.push(form_issue("invalid_formats", &format!("$.formats[{i}]"), None, b["message"].as_str().unwrap_or(""), "formats 给字符串数组（可选，缺省不限定请求格式）"));
    }
    let mut counts: BTreeMap<String, usize> = BTreeMap::new();
    let mut first_idx: BTreeMap<String, usize> = BTreeMap::new();
    for (i, id) in ids.iter().enumerate() {
        counts.entry(id.clone()).or_insert(0);
        *counts.get_mut(id).unwrap() += 1;
        if !defs.contains_key(id) {
            let allowed: Vec<&str> = defs.keys().map(String::as_str).collect();
            issues.push(form_issue("unknown_unit", &format!("$.units[{i}].id"), Some(id),
                format!("未知单元 {id:?}：不在形态 {}@{} 的 units 中（允许：{allowed:?}）", form["id"], form["version"]),
                format!("删掉未知单元 {id} 或改用形态声明的单元 id（{allowed:?}）")));
        } else {
            first_idx.entry(id.clone()).or_insert(i);
        }
    }
    // required_units check (also always enforce max on declared units to catch duplicate overflow)
    for (uid, u) in &defs {
        let min = u.get("min").and_then(Value::as_u64).unwrap_or(1) as usize;
        let max = u.get("max").and_then(Value::as_u64).map(|x| x as usize);
        let required = u["required"].as_bool().unwrap_or(false);
        let c = counts.get(uid).cloned().unwrap_or(0);
        if has_check("required_units") && required && c < min.max(1) {
            issues.push(form_issue("missing_required_unit", &format!("$.units.{uid}"), Some(uid),
                format!("缺必填单元 {uid:?}（kind={}；至少需要 {} 个，当前 {} 个）", u["kind"].as_str().unwrap_or(""), min.max(1), c),
                format!("补上必填单元 {uid}（kind={}）；所属形态 {}@{}", u["kind"].as_str().unwrap_or(""), form["id"], form["version"])));
        }
        if has_check("required_units") && !required && c > 0 && c < min {
            issues.push(form_issue("min_units", &format!("$.units.{uid}"), Some(uid),
                format!("单元 {uid:?} 出现 {c} 次，少于 min={min}"), format!("补到至少 {min} 个 {uid} 单元或删掉该单元")));
        }
        if let Some(mx) = max {
            if c > mx {
                issues.push(form_issue("too_many_units", &format!("$.units.{uid}"), Some(uid),
                    format!("单元 {uid:?} 出现 {c} 次，超过 max={mx}"), format!("删到最多 {mx} 个 {uid} 单元")));
            }
        }
    }
    // order check
    if has_check("ordered_units") {
        let mut last_idx: Option<usize> = None;
        let mut last_id: Option<String> = None;
        for (i, id) in ids.iter().enumerate() {
            let Some(u) = defs.get(id) else { continue; };
            let ord = u["order"].as_u64().unwrap_or(0) as usize;
            if let Some(prev) = last_idx {
                if ord < prev {
                    let expected: Vec<&str> = {
                        let mut v: Vec<(&str, u64)> = defs.iter().map(|(k, x)| (k.as_str(), x["order"].as_u64().unwrap_or(0))).collect();
                        v.sort_by_key(|(_, o)| *o);
                        v.into_iter().map(|(k, _)| k).collect()
                    };
                    issues.push(form_issue("out_of_order", &format!("$.units[{i}].id"), Some(id),
                        format!("单元顺序不符：{id:?}（order={ord}）出现在 {:?} 之后（order={prev}）；形态要求 {:?}", last_id, expected),
                        format!("把 {id} 移到 {} 之前/按 order 排列：{expected:?}", last_id.clone().unwrap_or_default())));
                }
            }
            if last_idx.map(|p| ord >= p).unwrap_or(true) {
                last_idx = Some(ord);
                last_id = Some(id.clone());
            }
        }
    }
    // target formats
    if has_check("target_formats_supported") {
        for (i, f) in formats.iter().enumerate() {
            if !targets.contains(f) {
                issues.push(form_issue("format_not_allowed", &format!("$.formats[{i}]"), None,
                    format!("目标格式 {f:?} 不在形态 {}@{} 的 target_formats（{targets:?}）中", form["id"], form["version"]),
                    format!("改用允许的格式之一 {targets:?}，或换一个声明了 {f} 的交付形态")));
            } else if !SUPPORTED_TARGET_FORMATS.contains(&f.as_str()) {
                issues.push(form_issue("format_unsupported", &format!("$.formats[{i}]"), None,
                    format!("目标格式 {f:?} 不在 V6-10 支持集"), "改用受支持格式"));
            }
        }
        for (i, t) in targets.iter().enumerate() {
            if !SUPPORTED_TARGET_FORMATS.contains(&t.as_str()) {
                issues.push(form_issue("format_unsupported", &format!("$.formats[{i}]"), None,
                    format!("形态声明了不受支持的目标格式 {t:?}"), "修 form.target_formats 为受支持集合"));
            }
        }
    }
    let passed = issues.is_empty();
    let mut report = json!({
        "schema": "nf-delivery-form-check/1",
        "passed": passed,
        "form_id": form["id"].clone(), "form_version": form["version"].clone(), "form_digest": form["form_digest"].clone(),
        "target_formats": targets, "requested_formats": formats,
        "checked": if has_check("required_units") && has_check("ordered_units") && has_check("target_formats_supported") { json!(CHECK_KINDS) } else { json!(checks.iter().filter(|c| CHECK_KINDS.contains(&c.as_str())).collect::<Vec<_>>()) },
        "issues": issues,
    });
    let d = digest_value(&report).unwrap_or_default();
    report["check_digest"] = json!(d);
    report
}

// ------------------------------------------------------------------ ops

fn root_of_req(req: &Value) -> Result<Option<String>, CoreError> {
    Ok(opt_str(req, "root")?.filter(|s| !s.is_empty()).map(str::to_string))
}

pub fn form_list_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root_s = root_of_req(req)?;
    let reg = build_registry(root_s.as_deref().map(Path::new));
    Ok((0, reg))
}

pub fn form_show_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let id = req_str(req, "id")?;
    let root_s = root_of_req(req)?;
    let reg = build_registry(root_s.as_deref().map(Path::new));
    let version = opt_str(req, "version")?.filter(|s| !s.is_empty());
    let digest = opt_str(req, "form_digest")?.filter(|s| !s.is_empty());
    let form = find_form(&reg, id, version, digest)?;
    Ok((0, json!({"schema": "nf-delivery-form-show/1", "found": true, "form": form,
        "registry_digest": reg["registry_digest"], "conflicts": reg["conflicts"].as_array().map(|a| a.len()).unwrap_or(0),
        "invalid": reg["invalid"].as_array().map(|a| a.len()).unwrap_or(0)})))
}

pub fn form_validate_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let form = req.get("form").filter(|v| v.is_object()).ok_or_else(|| {
        df_err("NF-DF-006", "form-validate 需要 form 对象（nf-delivery-form/1 草稿）").with_fix("传 {\"form\": {...}}").at("$.form")
    })?;
    let issues = validate_form_draft(form);
    let valid = issues.is_empty();
    let digest = if valid { form_digest_of(form).ok() } else { None };
    Ok((0, json!({
        "schema": "nf-delivery-form-validate/1", "valid": valid, "issues": issues,
        "id": form.get("id").cloned().unwrap_or(Value::Null), "version": form.get("version").cloned().unwrap_or(Value::Null),
        "form_digest": digest
    })))
}

pub fn form_check_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root_s = root_of_req(req)?;
    let form: Value;
    if let Some(inline) = req.get("form").filter(|v| v.is_object()) {
        let issues = validate_form_draft(inline);
        if !issues.is_empty() {
            return Err(df_err("NF-DF-005", format!("form 契约不合法，无法用于交付校验：{}", issues[0]["message"].as_str().unwrap_or("")))
                .with_fix(issues[0]["fix"].as_str().unwrap_or("先 nf form validate 修 form"))
                .at(issues[0]["path"].as_str().unwrap_or("$.form")));
        }
        let mut f = inline.clone();
        let d = form_digest_of(inline)?;
        f["form_digest"] = json!(d);
        if f.get("source").is_none() {
            f["source"] = json!({"kind": "local", "pack_id": null, "pack_version": null, "pack_digest": null, "path": null, "file_digest": null});
        }
        form = f;
    } else {
        let id = req_str(req, "id")?;
        let reg = build_registry(root_s.as_deref().map(Path::new));
        let version = opt_str(req, "version")?.filter(|s| !s.is_empty());
        let digest = opt_str(req, "form_digest")?.filter(|s| !s.is_empty());
        form = find_form(&reg, id, version, digest)?;
    }
    let delivery = req.get("delivery").filter(|v| v.is_object()).cloned().unwrap_or_else(|| {
        let mut m = Map::new();
        if let Some(u) = req.get("units") { m.insert("units".to_string(), u.clone()); }
        if let Some(f) = req.get("formats") { m.insert("formats".to_string(), f.clone()); }
        Value::Object(m)
    });
    let report = validate_delivery(&form, &delivery);
    let self_issues = validate("nf-delivery-form-check", &report);
    if let Some(first) = self_issues.first() {
        return Err(df_err("NF-DF-010", format!("交付校验报告未过 nf-delivery-form-check schema 自检：{}（{}）", first.message, first.path)));
    }
    Ok((0, report))
}

// ------------------------------------------------------------------ preflight integration

fn rebuild_can_build_tail(report: &mut Value) -> Result<(), CoreError> {
    let blockers = report["blockers"].as_array().cloned().unwrap_or_default();
    let requirements = report["requirements"].as_array().cloned().unwrap_or_default();
    let old_verdict = report["verdict"].as_str().unwrap_or("unknown").to_string();
    let any_unknown_req = requirements.iter().any(|r| r["status"].as_str() == Some("unknown"));
    let hit_limit = report["search"]["hit_limit"].as_bool().unwrap_or(false);
    let verdict = if !blockers.is_empty() {
        "cannot_build"
    } else if any_unknown_req || hit_limit {
        "unknown"
    } else if old_verdict == "can_build" {
        "can_build"
    } else {
        old_verdict.as_str()
    };
    report["verdict"] = json!(verdict);
    if verdict != "can_build" {
        report["witness"] = Value::Null;
    }
    let count_status = |s: &str| -> usize {
        requirements.iter().filter(|r| r.get("status").and_then(Value::as_str) == Some(s)).count()
    };
    let blockers_with_fix = blockers.iter().filter(|b| b.get("fix_options").and_then(Value::as_array).map(|a| !a.is_empty()).unwrap_or(false)).count();
    report["summary"]["requirements_total"] = json!(requirements.len());
    report["summary"]["met"] = json!(count_status("met"));
    report["summary"]["unmet"] = json!(count_status("unmet"));
    report["summary"]["unknown"] = json!(count_status("unknown"));
    report["summary"]["blockers"] = json!(blockers.len());
    report["summary"]["blockers_with_fix"] = json!(blockers_with_fix);
    if verdict == "cannot_build" {
        let mut reasons: Vec<String> = blockers.iter().filter_map(|b| b.get("message").and_then(Value::as_str).map(String::from)).collect();
        reasons.sort();
        reasons.dedup();
        report["reasons"] = Value::Array(reasons.into_iter().map(Value::String).collect());
        let core_empty = report["unsat_core"].as_array().map(|a| a.is_empty()).unwrap_or(true);
        if core_empty {
            if let Some(rid) = requirements.iter().find(|r| r["status"].as_str() == Some("unmet")).and_then(|r| r["id"].as_str()).map(String::from) {
                report["unsat_core"] = json!([rid]);
            }
        }
    }
    let mut body = report.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("can_build_digest");
    }
    let d = digest_value(&body)?;
    report["can_build_digest"] = json!(d);
    let self_issues = validate("nf-can-build", report);
    if let Some(first) = self_issues.first() {
        return Err(CoreError::new("NF-CAN-003")
            .with_message(format!("可满足性预检结果（含 delivery_form）未过 nf-can-build schema 自检：{}（path={}）", first.message, first.path))
            .at(first.path.clone()).with_exit(3));
    }
    Ok(())
}

/// 预检接入：order.delivery_form（+ req.delivery）→ blockers/summary；旧单无 form 且未给 delivery → 不改报告（旧语义/digest 不变）。
pub fn apply_to_can_build(report: &mut Value, order: &Value, root: Option<&Path>, delivery: Option<&Value>) -> Result<(), CoreError> {
    let df = order.get("delivery_form").filter(|v| v.is_object());
    let Some(df) = df else {
        if delivery.is_some() {
            report["delivery_form"] = json!({"counted": false, "legacy": true, "state": "legacy_without_form", "blocking": false});
            rebuild_can_build_tail(report)?;
        }
        return Ok(());
    };
    let mut blockers = report["blockers"].as_array().cloned().unwrap_or_default();
    let mut requirements = report["requirements"].as_array().cloned().unwrap_or_default();
    let id = df["id"].as_str().unwrap_or("").to_string();
    let version = df["version"].as_str().unwrap_or("").to_string();
    let archived_digest = df["form_digest"].as_str().unwrap_or("").to_string();
    // 旧单优先用归档 snapshot（不被 registry 升级/卸载静默改）；无 snapshot 再查注册表。
    let mut form: Option<Value> = None;
    let mut archived = false;
    if let Some(snap) = df.get("snapshot").filter(|v| v.is_object()) {
        if form_digest_of(snap).ok().as_deref() == Some(archived_digest.as_str()) && snap["id"].as_str() == Some(id.as_str()) && snap["version"].as_str() == Some(version.as_str()) {
            form = Some(snap.clone());
            archived = true;
        }
    }
    if form.is_none() {
        let reg = build_registry(root);
        if let Ok(f) = find_form(&reg, &id, Some(&version), Some(&archived_digest)) {
            form = Some(f);
        }
    }
    let Some(form) = form else {
        let bid = format!("blk:{}", blockers.len() + 1);
        let req_id = "req:delivery_form:unavailable".to_string();
        blockers.push(json!({
            "id": bid, "kind": "delivery_form", "path": "$.order.delivery_form",
            "message": format!("订单归档的交付形态 {id}@{version}（digest {archived_digest}）已不可用/归档损坏：缺有效 snapshot 且注册表找不到；无法预检交付结构"),
            "reason": format!("delivery_form {id}@{version} unavailable; digest={archived_digest}"),
            "reason_code": "delivery_form_unavailable",
            "requirements": [req_id],
            "fix_options": [{"action": "none", "target": format!("{id}@{version}"), "why": "重新安装该版本域包，或新建订单选择当前注册表中存在的形态；旧单归档不应被静默改写"}]
        }));
        requirements.push(json!({
            "id": req_id, "kind": "delivery_form", "path": "$.order.delivery_form",
            "text": format!("所选交付形态 {id}@{version} 可从归档 snapshot 或注册表解析"),
            "status": "unmet", "evidence": {"kind": "blocker", "ref": bid, "detail": archived_digest}
        }));
        report["delivery_form"] = json!({"counted": true, "legacy": false, "state": "unavailable", "blocking": true,
            "form_id": id, "form_version": version, "form_digest": archived_digest, "archived": false, "passed": false,
            "issues": [], "summary": {"issues": 1, "blocking": 1}});
        report["blockers"] = Value::Array(blockers);
        report["requirements"] = Value::Array(requirements);
        rebuild_can_build_tail(report)?;
        return Ok(());
    };
    let Some(delivery) = delivery.filter(|v| v.is_object() || v.is_array()) else {
        let bid = format!("blk:{}", blockers.len() + 1);
        let req_id = "req:delivery_form:missing".to_string();
        blockers.push(json!({
            "id": bid, "kind": "delivery_form", "path": "$.delivery",
            "message": format!("订单已选交付形态 {id}@{version}，但预检未提供交付单元清单（delivery units/formats）；缺交付内容不得当通过"),
            "reason": format!("delivery missing; form={id}@{version} digest={archived_digest}"),
            "reason_code": "delivery_form_missing",
            "requirements": [req_id],
            "fix_options": [{"action": "none", "target": "delivery", "why": "给 order can-build --delivery units.json（{units:[...], formats:[...]}，或 MCP 传 delivery 对象）后重跑预检"}]
        }));
        requirements.push(json!({
            "id": req_id, "kind": "delivery_form", "path": "$.delivery",
            "text": format!("提供交付单元清单以按 {id}@{version} 校验必备单元/顺序/目标格式"),
            "status": "unmet", "evidence": {"kind": "blocker", "ref": bid, "detail": "$.delivery"}
        }));
        report["delivery_form"] = json!({"counted": true, "legacy": false, "state": "missing", "blocking": true,
            "form_id": id, "form_version": version, "form_digest": archived_digest, "archived": archived, "passed": null,
            "issues": [], "summary": {"issues": 1, "blocking": 1}});
        report["blockers"] = Value::Array(blockers);
        report["requirements"] = Value::Array(requirements);
        rebuild_can_build_tail(report)?;
        return Ok(());
    };
    let dv = if delivery.is_array() { json!({"units": delivery}) } else { delivery.clone() };
    let check = validate_delivery(&form, &dv);
    let passed = check["passed"].as_bool().unwrap_or(false);
    let issues = check["issues"].as_array().cloned().unwrap_or_default();
    let mut block_rows: Vec<Value> = Vec::new();
    if passed {
        requirements.push(json!({
            "id": "req:delivery_form", "kind": "delivery_form", "path": "$.delivery",
            "text": format!("交付单元满足形态 {id}@{version}（必备单元/顺序/目标格式）"),
            "status": "met", "evidence": {"kind": "order", "ref": format!("{id}@{version}"), "detail": check["check_digest"].as_str().unwrap_or("")}
        }));
    } else {
        for (j, is) in issues.iter().enumerate() {
            let bid = format!("blk:{}", blockers.len() + 1);
            let req_id = format!("req:delivery_form:{j}");
            let path = is["path"].as_str().unwrap_or("$.delivery");
            let uid = is["unit_id"].as_str().unwrap_or("");
            let code = is["code"].as_str().unwrap_or("delivery_form_violation");
            block_rows.push(json!({
                "code": code, "path": path, "unit_id": is["unit_id"], "message": is["message"], "fix": is["fix"]
            }));
            blockers.push(json!({
                "id": bid, "kind": "delivery_form", "path": format!("$.delivery.issues[{j}]"),
                "message": format!("{}（form {id}@{version} · unit={uid} · path={path}）", is["message"].as_str().unwrap_or("交付形态校验不通过")),
                "reason": format!("delivery_form {id}@{version} issue {code} path={path} unit={uid}"),
                "reason_code": code,
                "requirements": [req_id],
                "fix_options": [{"action": "none", "target": if uid.is_empty() { "delivery" } else { uid }, "why": is["fix"].as_str().unwrap_or("按 fix 修正交付单元后重跑预检")}]
            }));
            requirements.push(json!({
                "id": req_id, "kind": "delivery_form", "path": "$.delivery",
                "text": format!("交付单元满足形态 {id}@{version}：{}", is["message"].as_str().unwrap_or("")),
                "status": "unmet", "evidence": {"kind": "blocker", "ref": bid, "detail": path}
            }));
        }
    }
    report["delivery_form"] = json!({
        "counted": true, "legacy": false,
        "state": if passed { "passed" } else { "violations" }, "blocking": !passed,
        "form_id": id, "form_version": version, "form_digest": archived_digest, "archived": archived,
        "passed": passed, "check_digest": check["check_digest"],
        "issues": block_rows,
        "summary": {"issues": block_rows.len(), "blocking": block_rows.len(), "form_id": id, "form_version": version}
    });
    report["blockers"] = Value::Array(blockers);
    report["requirements"] = Value::Array(requirements);
    rebuild_can_build_tail(report)?;
    Ok(())
}
