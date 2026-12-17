//! V6-28 数据输入映射表（nf-input-mapping/1）：source column → contract field 的命名预设。
//!
//! - 预设：id/name/version/contract_id+contract_version+contract_digest/format/columns[{source,target}]/
//!   extra_columns(error|ignore)/mapping_digest；mapping_digest 由 canonical 复算，改内容必须升 version。
//! - 绑定：target 必须是 V6-22 contract 的列；required target 全部要有 source；不新建第二份 schema。
//! - 应用：preview/apply 将源数据按显式 source 名重排/改名后交给 V6-22 validate_data_mapped（同一类型/约束/
//!   主键/行校验与 dataset_digest）；错列给 NF-MAP-* + path/source_column/target_column/fix/suggestion。
//! - 留档：apply 把 mapping id/version/digest/columns/snapshot/source_header_digest 写进 dataset.input_mapping；
//!   mapping-archive 把它写进生产单 input_mappings（draft 冻结前），mapping-order-view 复核旧单。
//! - 三面：全部经同一 core op（CLI/Studio/MCP 同 digest）；写面（save/apply/archive）必须 confirm（MCP consent）。

use crate::canonical::digest_allow_float;
use crate::dataset::{
    abs_rel, analyze_contract, dataset_id_for, dataset_import_impl, ensure_schema, err_from_issue, fail,
    issue_full, load_contract_checked, mapped_digests, parse_data_req, read_json_file, req_at_by,
    require_confirm, require_root_dir, root_of, sorted_json_files, source_header_of, validate_data_mapped,
    write_text_atomic, MappingPlan,
};
use crate::error::CoreError;
use crate::ops::{opt_str, req_str};
use crate::production_order;
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::path::{Path, PathBuf};

pub const ERROR_CODES: [&str; 25] = [
    "NF-MAP-101", "NF-MAP-102", "NF-MAP-103", "NF-MAP-104", "NF-MAP-105", "NF-MAP-106", "NF-MAP-107",
    "NF-MAP-108", "NF-MAP-109", "NF-MAP-110", "NF-MAP-111", "NF-MAP-112", "NF-MAP-113", "NF-MAP-114",
    "NF-MAP-115", "NF-MAP-116", "NF-MAP-117", "NF-MAP-118", "NF-MAP-119", "NF-MAP-120", "NF-MAP-121",
    "NF-MAP-122", "NF-MAP-123", "NF-MAP-124", "NF-MAP-125",
];

const SCHEMA_VALUE: &str = "nf-input-mapping/1";
const OP_VALUE: &str = "nf-input-mapping-operation/1";
const MAP_DIR: &str = "input-mappings";

fn map_issue(
    code: &str,
    path: impl Into<String>,
    source: Option<&str>,
    target: Option<&str>,
    message: impl Into<String>,
    suggestion: Option<String>,
) -> Value {
    let column = source.or(target);
    let mut it = issue_full(code, path, column, None, None, message);
    if let Some(s) = source {
        it["source_column"] = json!(s);
    }
    if let Some(t) = target {
        it["target_column"] = json!(t);
    }
    if let Some(sg) = suggestion {
        it["suggestion"] = json!(sg);
    }
    it
}

/// mapping_digest：canonical sha256（含 id/name/version/contract 绑定/format/columns(按 target 排序)/extra_columns）。
/// 不含 mapping_digest/created_at/updated_at 自身；改任一语义字段 → 新 digest；调用方必须升 version。
pub(crate) fn mapping_digest_of(m: &Value) -> String {
    let mut cols = m.get("columns").and_then(Value::as_array).cloned().unwrap_or_default();
    cols.sort_by(|a, b| a["target"].as_str().unwrap_or("").cmp(b["target"].as_str().unwrap_or("")));
    digest_allow_float(&json!({
        "schema": "nf-input-mapping-digest/1",
        "id": m.get("id").cloned().unwrap_or(Value::Null),
        "name": m.get("name").cloned().unwrap_or(Value::Null),
        "version": m.get("version").cloned().unwrap_or(Value::Null),
        "contract_id": m.get("contract_id").cloned().unwrap_or(Value::Null),
        "contract_version": m.get("contract_version").cloned().unwrap_or(Value::Null),
        "contract_digest": m.get("contract_digest").cloned().unwrap_or(Value::Null),
        "format": m.get("format").cloned().unwrap_or(Value::Null),
        "columns": cols,
        "extra_columns": m.get("extra_columns").cloned().unwrap_or(Value::Null),
    }))
}

fn header_digest_of(format: &str, header: &[String]) -> String {
    digest_allow_float(&json!({
        "schema": "nf-input-mapping-header/1",
        "format": format,
        "columns": header,
    }))
}

struct Ctx {
    ca: crate::dataset::ContractAnalysis,
    digest: String,
    version: String,
    id: String,
}

/// 从 req.contract（内联草稿）或数据根已注册契约（按 mapping 的 contract_id/version/digest 绑定）解析目标契约。
fn ctx_for_mapping(root: Option<&Path>, req: &Value, def: &Value) -> Result<Ctx, CoreError> {
    if let Some(c) = req.get("contract").filter(|v| v.is_object()) {
        let an = analyze_contract(c);
        if let Some(first) = an.issues.first() {
            return Err(err_from_issue(first));
        }
        return Ok(Ctx {
            id: an.id.clone().unwrap_or_default(),
            version: an.version.clone().unwrap_or_default(),
            digest: an.contract_digest.clone().unwrap_or_default(),
            ca: an,
        });
    }
    let root = root.ok_or_else(|| {
        fail("NF-MAP-107", "缺 root：需要数据根以加载映射绑定的契约（或给内联 contract）")
            .with_fix("给 root=<数据根>，或请求带 contract 对象（仅 validate 草稿用）")
    })?;
    let cid = def
        .get("contract_id")
        .and_then(Value::as_str)
        .filter(|s| !s.is_empty())
        .or_else(|| req.get("contract_id").and_then(Value::as_str).filter(|s| !s.is_empty()))
        .ok_or_else(|| {
            fail("NF-MAP-107", "映射缺 contract_id（必须绑定目标契约）")
                .with_fix("在 mapping 补 contract_id 与 contract_version（nf dataset contract list 可查）")
        })?;
    let ver_hint = def
        .get("contract_version")
        .and_then(Value::as_str)
        .filter(|s| !s.is_empty())
        .or_else(|| req.get("contract_version").and_then(Value::as_str).filter(|s| !s.is_empty()));
    let want_digest = def.get("contract_digest").and_then(Value::as_str).filter(|s| !s.is_empty());
    let lc = match ver_hint {
        Some(v) => load_contract_checked(root, cid, Some(v)).map_err(|e| {
            fail("NF-MAP-107", format!("映射绑定的契约 {cid}@{v} 不可用：{}", e.message))
                .with_fix("先注册契约（nf dataset contract save），或把 mapping.contract_version 改为已存在版本")
        })?,
        None => {
            let dir = root.join("dataset-contracts").join(cid);
            let mut found: Option<crate::dataset::LoadedContract> = None;
            if let Some(wd) = want_digest {
                for p in sorted_json_files(&dir) {
                    let Some(doc) = read_json_file(&p) else { continue; };
                    let an = analyze_contract(&doc);
                    if an.issues.is_empty() && an.contract_digest.as_deref() == Some(wd) {
                        if let Some(stem) = p.file_stem().and_then(|s| s.to_str()) {
                            if let Ok(l) = load_contract_checked(root, cid, Some(stem)) {
                                found = Some(l);
                                break;
                            }
                        }
                    }
                }
            }
            match found {
                Some(l) => l,
                None => load_contract_checked(root, cid, None).map_err(|e| {
                    fail("NF-MAP-107", format!("映射绑定的契约 {cid} 不可用：{}", e.message))
                        .with_fix("先注册契约（nf dataset contract save）再保存/校验映射")
                })?,
            }
        }
    };
    let an = analyze_contract(&lc.contract);
    if let Some(first) = an.issues.first() {
        return Err(err_from_issue(first));
    }
    let version = lc.contract.get("version").and_then(Value::as_str).unwrap_or("").to_string();
    let id = lc.contract.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    Ok(Ctx { ca: an, digest: lc.contract_digest.clone(), version, id })
}

struct MappingAnalysis {
    issues: Vec<Value>,
    normalized: Option<Value>,
    digest: Option<String>,
    plan: Option<MappingPlan>,
}

fn analyze_mapping(def: &Value, ca: &crate::dataset::ContractAnalysis, cdig: &str, cver: &str) -> MappingAnalysis {
    let mut issues: Vec<Value> = Vec::new();
    let mut ma = MappingAnalysis { issues: Vec::new(), normalized: None, digest: None, plan: None };
    let Some(obj) = def.as_object() else {
        ma.issues.push(map_issue("NF-MAP-101", "$", None, None, "映射必须是 JSON object", None));
        return ma;
    };
    let allowed = [
        "schema", "id", "name", "version", "description", "contract_id", "contract_version",
        "contract_digest", "format", "columns", "extra_columns", "mapping_digest", "created_at",
        "updated_at",
    ];
    for k in obj.keys() {
        if !allowed.contains(&k.as_str()) {
            issues.push(map_issue(
                "NF-MAP-101", format!("$.{k}"), None, None, format!("映射顶层未知字段：{k}"),
                Some("删除未知字段；允许字段见 nf-input-mapping schema".into()),
            ));
        }
    }
    if obj.get("schema").and_then(Value::as_str) != Some(SCHEMA_VALUE) {
        issues.push(map_issue(
            "NF-MAP-101", "$.schema", None, None, format!("schema 必须是 {SCHEMA_VALUE}"),
            Some("mapping.schema 写 nf-input-mapping/1".into()),
        ));
    }
    let id = obj.get("id").and_then(Value::as_str).unwrap_or("");
    if !crate::dataset::valid_short_id(id) || id.len() < 2 {
        issues.push(map_issue(
            "NF-MAP-102", "$.id", None, None, format!("映射 id 非法：{id:?}（须 ^[a-z][a-z0-9_-]{{1,63}}$）"),
            Some("如 map_sales_zh".into()),
        ));
    }
    let name = obj.get("name").and_then(Value::as_str).unwrap_or("");
    if name.trim().is_empty() || name.chars().count() > 200 {
        issues.push(map_issue(
            "NF-MAP-102", "$.name", None, None, "name 必须是非空字符串（≤200 字符）",
            Some("给用户可读名称，如 销售中文表头预设".into()),
        ));
    }
    let version_ok = obj.get("version").and_then(Value::as_u64).map(|v| (1..=1_000_000).contains(&v)).unwrap_or(false);
    if !version_ok {
        issues.push(map_issue(
            "NF-MAP-102", "$.version", None, None,
            format!("version 必须是 ≥1 的整数，实际 {:?}", obj.get("version")),
            Some("version 从 1 开始，每次改映射升 1（或不写，save 自动 +1）".into()),
        ));
    }
    let want_cid = ca.id.as_deref().unwrap_or("");
    let cid = obj.get("contract_id").and_then(Value::as_str).unwrap_or("");
    if cid != want_cid || cid.is_empty() {
        issues.push(map_issue(
            "NF-MAP-107", "$.contract_id", None, None,
            format!("contract_id 不符/缺失：映射写 {cid:?}，目标契约为 {want_cid:?}"),
            Some(format!("contract_id 写 {want_cid:?}；映射不能跨契约静默复用")),
        ));
    }
    if let Some(cv) = obj.get("contract_version") {
        match cv.as_str() {
            Some(s) if !s.is_empty() && s == cver => {}
            _ => issues.push(map_issue(
                "NF-MAP-107", "$.contract_version", None, None,
                format!("contract_version 不符：映射写 {cv}，解析到的契约版本是 {cver:?}"),
                Some(format!("contract_version 写 {cver:?}；升级契约后为映射存新版本")),
            )),
        }
    }
    if let Some(cd) = obj.get("contract_digest") {
        if cd.as_str() != Some(cdig) {
            issues.push(map_issue(
                "NF-MAP-107", "$.contract_digest", None, None,
                format!("contract_digest 不符：映射写 {}，契约复算为 {cdig}", cd),
                Some("从已注册契约重取 contract_digest（nf dataset contract show），契约改版后升 mapping 版本".into()),
            ));
        }
    }
    let format = match obj.get("format").and_then(Value::as_str) {
        None => "csv",
        Some("csv") => "csv",
        Some("json") => "json",
        Some(other) => {
            issues.push(map_issue(
                "NF-MAP-120", "$.format", None, None, format!("不支持的 format：{other:?}（只支持 csv/json）"),
                Some("format 写 csv 或 json".into()),
            ));
            "csv"
        }
    };
    let extra_columns = match obj.get("extra_columns").and_then(Value::as_str) {
        None => "error",
        Some("error") => "error",
        Some("ignore") => "ignore",
        Some(other) => {
            issues.push(map_issue(
                "NF-MAP-120", "$.extra_columns", None, None,
                format!("extra_columns 策略不支持：{other:?}（v1：error|ignore，默认 error）"),
                Some("写 extra_columns: error 或 ignore".into()),
            ));
            "error"
        }
    };
    if let Some(d) = obj.get("description") {
        if !d.is_string() {
            issues.push(map_issue("NF-MAP-101", "$.description", None, None, "description 必须是字符串", None));
        }
    }
    for k in ["created_at", "updated_at"] {
        if let Some(v) = obj.get(k) {
            if !v.is_string() {
                issues.push(map_issue("NF-MAP-101", format!("$.{k}"), None, None, format!("{k} 必须是字符串"), None));
            }
        }
    }
    let contract_cols: Vec<(String, bool, String)> = ca.columns.iter().map(|c| (c.name.clone(), c.required, c.ty.clone())).collect();
    let col_names: Vec<&str> = contract_cols.iter().map(|(n, _, _)| n.as_str()).collect();
    let mut normalized_cols: Vec<Value> = Vec::new();
    let mut seen_sources: Map<String, Value> = Map::new();
    let mut seen_targets: Map<String, Value> = Map::new();
    let mut targets_set: Vec<String> = Vec::new();
    let raw_cols = obj.get("columns").and_then(Value::as_array);
    if raw_cols.is_none() {
        issues.push(map_issue(
            "NF-MAP-101", "$.columns", None, None, "columns 必须是数组 [{source,target}]",
            Some("columns 至少 1 条 source→target".into()),
        ));
    }
    let cols_arr: Vec<Value> = raw_cols.cloned().unwrap_or_default();
    if raw_cols.is_some() && cols_arr.is_empty() {
        issues.push(map_issue(
            "NF-MAP-101", "$.columns", None, None, "columns 不能为空（至少 1 条 source→target）",
            Some("按契约列写 columns；required 列必须有 source".into()),
        ));
    }
    if cols_arr.len() > 512 {
        issues.push(map_issue(
            "NF-MAP-101", "$.columns", None, None, format!("columns 条数 {} 超过上限 512", cols_arr.len()), None,
        ));
    }
    for (i, c) in cols_arr.iter().enumerate() {
        let base = format!("$.columns[{i}]");
        let Some(co) = c.as_object() else {
            issues.push(map_issue("NF-MAP-101", &base, None, None, "列映射必须是 object {source,target}", None));
            continue;
        };
        for k in co.keys() {
            if k != "source" && k != "target" {
                issues.push(map_issue(
                    "NF-MAP-101", format!("{base}.{k}"), None, None, format!("列映射未知字段：{k}"),
                    Some("每项只允许 source 与 target；不做公式/转换".into()),
                ));
            }
        }
        let source = co.get("source").and_then(Value::as_str).unwrap_or("");
        let target = co.get("target").and_then(Value::as_str).unwrap_or("");
        let mut ok_pair = true;
        if source.trim().is_empty() {
            issues.push(map_issue(
                "NF-MAP-102", format!("{base}.source"), None, if target.is_empty() { None } else { Some(target) },
                "source 不能为空", Some("source 写 CSV 表头/JSON key 原文".into()),
            ));
            ok_pair = false;
        } else if source != source.trim() || source.chars().any(|ch| ch == '\n' || ch == '\r' || ch == '\t') {
            issues.push(map_issue(
                "NF-MAP-102", format!("{base}.source"), Some(source), if target.is_empty() { None } else { Some(target) },
                format!("source {source:?} 含首尾空白/换行；CSV 表头按 trim 后精确匹配"),
                Some(format!("把 source 写成 {:?}", source.trim())),
            ));
            ok_pair = false;
        }
        if target.trim().is_empty() {
            issues.push(map_issue(
                "NF-MAP-102", format!("{base}.target"), if source.is_empty() { None } else { Some(source) }, None,
                "target 不能为空", Some(format!("target 必须是契约列之一：{col_names:?}")),
            ));
            ok_pair = false;
        }
        if !source.trim().is_empty() && seen_sources.contains_key(source) {
            issues.push(map_issue(
                "NF-MAP-103", format!("{base}.source"), Some(source), if target.is_empty() { None } else { Some(target) },
                format!("source 重复：{source:?} 只能映射到一个 target（不按位置猜歧义列）"),
                Some("每个源列只出现一次；同名源列无法区分时先在源数据改表头".into()),
            ));
            ok_pair = false;
        }
        if !target.trim().is_empty() && seen_targets.contains_key(target) {
            issues.push(map_issue(
                "NF-MAP-104", format!("{base}.target"), if source.is_empty() { None } else { Some(source) }, Some(target),
                format!("target 重复：{target:?} 只能有一个 source"),
                Some("删除重复项，保留正确的 source".into()),
            ));
            ok_pair = false;
        }
        if !target.trim().is_empty() && !col_names.contains(&target) {
            issues.push(map_issue(
                "NF-MAP-105", format!("{base}.target"), if source.is_empty() { None } else { Some(source) }, Some(target),
                format!("target {target:?} 不属于契约 {want_cid} 的列"),
                Some(format!("target 必须是契约列之一：{col_names:?}")),
            ));
            ok_pair = false;
        }
        if !source.trim().is_empty() && !seen_sources.contains_key(source) {
            seen_sources.insert(source.to_string(), json!(i));
        }
        if !target.trim().is_empty() && !seen_targets.contains_key(target) {
            seen_targets.insert(target.to_string(), json!(i));
            targets_set.push(target.to_string());
        }
        if ok_pair {
            normalized_cols.push(json!({"source": source, "target": target}));
        }
    }
    if raw_cols.is_some() {
        for (cname, required, ty) in &contract_cols {
            if *required && !targets_set.iter().any(|t| t == cname) {
                issues.push(map_issue(
                    "NF-MAP-106", "$.columns", None, Some(cname),
                    format!("必填契约列 {cname}（{ty}）未在映射中指定 source"),
                    Some(format!("在 columns 增加 {{source: <源列名>, target: \"{cname}\"}}")),
                ));
            }
        }
    }
    if !issues.is_empty() {
        ma.issues = issues;
        return ma;
    }
    let mut norm = Map::new();
    norm.insert("schema".into(), json!(SCHEMA_VALUE));
    norm.insert("id".into(), json!(id));
    norm.insert("name".into(), json!(name));
    norm.insert("version".into(), json!(obj["version"]));
    if let Some(d) = obj.get("description") {
        norm.insert("description".into(), d.clone());
    }
    norm.insert("contract_id".into(), json!(want_cid));
    norm.insert("contract_version".into(), json!(cver));
    norm.insert("contract_digest".into(), json!(cdig));
    norm.insert("format".into(), json!(format));
    norm.insert("columns".into(), Value::Array(normalized_cols));
    norm.insert("extra_columns".into(), json!(extra_columns));
    for k in ["created_at", "updated_at"] {
        if let Some(v) = obj.get(k) {
            norm.insert(k.into(), v.clone());
        }
    }
    let body = Value::Object(norm.clone());
    let computed = mapping_digest_of(&body);
    if let Some(given) = obj.get("mapping_digest") {
        if given.as_str() != Some(computed.as_str()) {
            issues.push(map_issue(
                "NF-MAP-108", "$.mapping_digest", None, None,
                format!("mapping_digest 不符：给定 {given}，复算 {computed}"),
                Some("mapping_digest 由 canonical 复算：删掉该字段让 save 重算，或重新 nf mapping save".into()),
            ));
        }
    }
    if !issues.is_empty() {
        ma.issues = issues;
        return ma;
    }
    norm.insert("mapping_digest".into(), json!(computed));
    let mut source_for_target = std::collections::BTreeMap::new();
    if let Some(arr) = norm.get("columns").and_then(Value::as_array) {
        for c in arr {
            if let (Some(s), Some(t)) = (c["source"].as_str(), c["target"].as_str()) {
                source_for_target.insert(t.to_string(), s.to_string());
            }
        }
    }
    ma.normalized = Some(Value::Object(norm));
    ma.digest = Some(computed);
    ma.plan = Some(MappingPlan { source_for_target, extra_columns: extra_columns.to_string() });
    ma.issues = issues;
    ma
}

fn mapping_columns_view(doc: &Value, ca: &crate::dataset::ContractAnalysis) -> Vec<Value> {
    doc.get("columns").and_then(Value::as_array).map(|arr| {
        arr.iter().map(|c| {
            let t = c["target"].as_str().unwrap_or("");
            let cd = ca.columns.iter().find(|x| x.name == t);
            json!({
                "source": c["source"],
                "target": c["target"],
                "type": cd.map(|x| x.ty.clone()),
                "required": cd.map(|x| x.required).unwrap_or(false),
            })
        }).collect()
    }).unwrap_or_default()
}

fn map_dir(root: &Path) -> PathBuf {
    root.join(MAP_DIR)
}

fn mapping_file(root: &Path, id: &str, version: u64) -> PathBuf {
    map_dir(root).join(format!("{id}@{version}.json"))
}

fn latest_file(root: &Path, id: &str) -> PathBuf {
    map_dir(root).join(format!("{id}.json"))
}

fn load_mapping_doc(root: &Path, id: &str, version: Option<u64>) -> Option<(Value, String)> {
    if !crate::dataset::valid_short_id(id) {
        return None;
    }
    let p = match version {
        Some(v) => mapping_file(root, id, v),
        None => latest_file(root, id),
    };
    let doc = read_json_file(&p)?;
    Some((doc, abs_rel(root, &p)))
}

fn list_mapping_ids(root: &Path) -> Vec<String> {
    let mut ids: Vec<String> = Vec::new();
    for p in sorted_json_files(&map_dir(root)) {
        let Some(stem) = p.file_stem().and_then(|s| s.to_str()) else { continue; };
        if stem.contains('@') {
            continue;
        }
        if !ids.iter().any(|x| x == stem) {
            ids.push(stem.to_string());
        }
    }
    ids.sort();
    ids
}

fn versions_of(root: &Path, id: &str) -> Vec<(u64, String, String)> {
    let mut out: Vec<(u64, String, String)> = Vec::new();
    let prefix = format!("{id}@");
    for p in sorted_json_files(&map_dir(root)) {
        let Some(stem) = p.file_stem().and_then(|s| s.to_str()) else { continue; };
        let Some(rest) = stem.strip_prefix(&prefix) else { continue; };
        let Ok(v) = rest.parse::<u64>() else { continue; };
        let digest = read_json_file(&p).and_then(|d| d.get("mapping_digest").and_then(Value::as_str).map(str::to_string)).unwrap_or_default();
        out.push((v, digest, abs_rel(root, &p)));
    }
    out.sort_by_key(|(v, _, _)| *v);
    out
}

fn load_mapping_strict(root: &Path, id: &str, version: Option<u64>, from_default: bool) -> Result<Value, CoreError> {
    if !crate::dataset::valid_short_id(id) {
        return Err(fail("NF-MAP-109", format!("mapping id 非法：{id:?}"))
            .with_fix("mapping id 须 ^[a-z][a-z0-9_-]{1,63}$，如 map_sales_zh"));
    }
    match load_mapping_doc(root, id, version) {
        Some((doc, _p)) => Ok(doc),
        None => {
            let available = list_mapping_ids(root);
            let code = if from_default { "NF-MAP-114" } else { "NF-MAP-109" };
            let what = match version {
                Some(v) => format!("{id}@{v}"),
                None => format!("{id}（任意版本）"),
            };
            let fix = if from_default {
                "把模板/recipe 的 default_mapping:{id,version} 改成已保存 preset，或显式指定 --mapping <id> 覆盖；或先 nf mapping save"
            } else {
                "用 nf mapping list 查看已有 preset；先 nf mapping save <file> --root <数据根> --confirm 保存"
            };
            Err(fail(code, format!("映射预设不存在：{what}；已有 {available:?}")).with_fix(fix).at("$.mapping_id"))
        }
    }
}

fn ensure_mapping_format(doc: &Value, format: &str) -> Result<(), CoreError> {
    let mf = doc.get("format").and_then(Value::as_str).unwrap_or("csv");
    if mf != format {
        return Err(fail("NF-MAP-120", format!("映射绑定格式 {mf}，本次数据格式是 {format}；映射不跨格式复用"))
            .with_fix(format!("用 format={mf} 的映射，或为 {format} 数据另存一个 format=\"{format}\" 的 preset"))
            .at("$.format"));
    }
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn archive_record(
    doc: &Value,
    header: &[String],
    header_digest: Option<&str>,
    slot: &Value,
    dataset_id: &Value,
    dataset_digest: &Value,
    at: &str,
    by: &str,
    source: &str,
    default_mapping: &Value,
    overridden: bool,
) -> Value {
    json!({
        "slot": slot,
        "mapping_id": doc["id"],
        "mapping_version": doc["version"],
        "mapping_digest": doc["mapping_digest"],
        "name": doc["name"],
        "contract_id": doc["contract_id"],
        "contract_version": doc["contract_version"],
        "contract_digest": doc["contract_digest"],
        "format": doc["format"],
        "extra_columns": doc["extra_columns"],
        "columns": doc["columns"],
        "source_header": header,
        "source_header_digest": header_digest,
        "dataset_id": dataset_id,
        "dataset_digest": dataset_digest,
        "mapping_source": source,
        "default_mapping": default_mapping,
        "mapping_overridden": overridden,
        "snapshot": doc.clone(),
        "applied_at": at,
        "applied_by": by,
        "archived_at": at,
        "archived_by": by,
    })
}

// ============================================================ ops

pub fn mapping_validate_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let mut def = req.get("mapping").cloned().ok_or_else(|| {
        fail("NF-MAP-101", "请求缺 mapping 对象").with_fix("请求带 mapping: {schema:\"nf-input-mapping/1\",...}")
    })?;
    if let Some(obj) = def.as_object_mut() {
        if !obj.contains_key("contract_id") {
            if let Some(cid) = opt_str(req, "contract_id")? {
                obj.insert("contract_id".into(), json!(cid));
            }
        }
        if !obj.contains_key("contract_version") {
            if let Some(cv) = opt_str(req, "contract_version")? {
                obj.insert("contract_version".into(), json!(cv));
            }
        }
    }
    let root_opt = opt_str(req, "root")?.filter(|s| !s.is_empty()).map(PathBuf::from);
    let ctx = match ctx_for_mapping(root_opt.as_deref(), req, &def) {
        Ok(c) => c,
        Err(e) => {
            let it = map_issue(&e.code, "$.contract_id", None, None, e.message.clone(), Some(e.fix.clone()));
            let out = json!({
                "schema": OP_VALUE, "action": "validate", "ok": false, "valid": false,
                "mapping_id": def.get("id").cloned().unwrap_or(Value::Null),
                "mapping_version": def.get("version").cloned().unwrap_or(Value::Null),
                "mapping_digest": Value::Null, "contract_id": Value::Null, "contract_version": Value::Null,
                "contract_digest": Value::Null, "mapping_columns": [], "issues": [it],
                "normalized": Value::Null,
            });
            ensure_schema("nf-input-mapping-operation", &out)?;
            return Ok((0, out));
        }
    };
    let an = analyze_mapping(&def, &ctx.ca, &ctx.digest, &ctx.version);
    let valid = an.issues.is_empty();
    let out = json!({
        "schema": OP_VALUE, "action": "validate", "ok": valid, "valid": valid,
        "mapping_id": def.get("id").cloned().unwrap_or(Value::Null),
        "mapping_name": def.get("name").cloned().unwrap_or(Value::Null),
        "mapping_version": def.get("version").cloned().unwrap_or(Value::Null),
        "mapping_digest": an.digest.clone().map(Value::String).unwrap_or(Value::Null),
        "contract_id": ctx.id, "contract_version": ctx.version, "contract_digest": ctx.digest,
        "format": an.normalized.as_ref().map(|n| n["format"].clone()).unwrap_or(json!(def.get("format").cloned().unwrap_or(json!("csv")))),
        "extra_columns": an.normalized.as_ref().map(|n| n["extra_columns"].clone()).unwrap_or(json!("error")),
        "mapping_columns": an.normalized.as_ref().map(|n| mapping_columns_view(n, &ctx.ca)).unwrap_or_default(),
        "issues": an.issues,
        "normalized": an.normalized,
    });
    ensure_schema("nf-input-mapping-operation", &out)?;
    Ok((0, out))
}

pub fn mapping_save_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let (at, by) = req_at_by(req)?;
    let mut def = req.get("mapping").cloned().ok_or_else(|| {
        fail("NF-MAP-101", "请求缺 mapping 对象").with_fix("先 nf mapping validate <file>，再 nf mapping save <file> --root <数据根> --confirm")
    })?;
    if let Some(obj) = def.as_object_mut() {
        if !obj.contains_key("contract_id") {
            if let Some(cid) = opt_str(req, "contract_id")? {
                obj.insert("contract_id".into(), json!(cid));
            }
        }
        if !obj.contains_key("contract_version") {
            if let Some(cv) = opt_str(req, "contract_version")? {
                obj.insert("contract_version".into(), json!(cv));
            }
        }
    }
    let ctx = match ctx_for_mapping(Some(&root), req, &def) {
        Ok(c) => c,
        Err(e) => {
            return Err(fail("NF-MAP-107", format!("无法解析映射绑定的契约：{}", e.message)).with_fix(
                "先注册契约（nf dataset contract save）；mapping 给 contract_id（可带 contract_version；contract_digest 由 save 绑定）",
            ));
        }
    };
    let def_id = def.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let latest = if crate::dataset::valid_short_id(&def_id) { load_mapping_doc(&root, &def_id, None).map(|(d, _)| d) } else { None };
    if def.get("version").is_none() || def.get("version") == Some(&Value::Null) {
        let next = match &latest {
            Some(d) => d.get("version").and_then(Value::as_u64).unwrap_or(0) + 1,
            None => 1,
        };
        if let Some(obj) = def.as_object_mut() {
            obj.insert("version".into(), json!(next));
        }
    }
    let an = analyze_mapping(&def, &ctx.ca, &ctx.digest, &ctx.version);
    if let Some(first) = an.issues.first() {
        return Err(err_from_issue(first));
    }
    let normalized = an.normalized.clone().ok_or_else(|| fail("NF-MAP-101", "映射未通过分析"))?;
    let digest = an.digest.clone().unwrap_or_default();
    let id = normalized["id"].as_str().unwrap_or("").to_string();
    let version = normalized["version"].as_u64().unwrap_or(0);
    let vpath = mapping_file(&root, &id, version);
    let lpath = latest_file(&root, &id);
    if vpath.is_file() {
        let old = read_json_file(&vpath).unwrap_or(Value::Null);
        if old.get("mapping_digest").and_then(Value::as_str) == Some(digest.as_str()) {
            let out = json!({
                "schema": OP_VALUE, "action": "save", "ok": true, "already": true,
                "mapping_id": id, "mapping_version": version, "mapping_digest": digest,
                "contract_id": old.get("contract_id").cloned().unwrap_or(Value::Null),
                "contract_version": old.get("contract_version").cloned().unwrap_or(Value::Null),
                "contract_digest": old.get("contract_digest").cloned().unwrap_or(Value::Null),
                "path": abs_rel(&root, &vpath), "latest_path": abs_rel(&root, &lpath),
                "mapping": old, "issues": [], "at": at, "by": by,
            });
            ensure_schema("nf-input-mapping-operation", &out)?;
            return Ok((0, out));
        }
        return Err(fail(
            "NF-MAP-115",
            format!("映射 {id}@{version} 已存在且内容不同；version 不可变（旧版本保留可查）"),
        )
        .with_fix("改映射请升 version（或不写 version，save 自动取最新+1），旧单仍指向旧 version/digest")
        .at("$.mapping.version"));
    }
    if let Some(old_latest) = &latest {
        let lv = old_latest.get("version").and_then(Value::as_u64).unwrap_or(0);
        if version < lv {
            return Err(fail(
                "NF-MAP-115",
                format!("映射 {id} 已有更高版本 v{lv}；不能补写旧版本 v{version}（旧版本不可变）"),
            )
            .with_fix("用 ≥ 最新版本的 version 保存新版本")
            .at("$.mapping.version"));
        }
    }
    let created_at = versions_of(&root, &id)
        .into_iter()
        .next()
        .and_then(|(_, _, p)| read_json_file(&root.join(p)).and_then(|d| d.get("created_at").and_then(Value::as_str).map(str::to_string)))
        .or_else(|| normalized.get("created_at").and_then(Value::as_str).map(str::to_string))
        .unwrap_or_else(|| at.clone());
    let mut doc = normalized.clone();
    doc["created_at"] = json!(created_at);
    doc["updated_at"] = json!(at);
    let si = validate("nf-input-mapping", &doc);
    if let Some(first) = si.first() {
        return Err(fail(
            "NF-MAP-101",
            format!("映射未过 nf-input-mapping schema：{}（path={}）", first.message, first.path),
        ));
    }
    let text = serde_json::to_string_pretty(&doc).map_err(|e| fail("NF-MAP-122", e.to_string()))?;
    write_text_atomic(&vpath, &text)?;
    write_text_atomic(&lpath, &text)?;
    let out = json!({
        "schema": OP_VALUE, "action": "save", "ok": true, "already": false,
        "mapping_id": id, "mapping_version": version, "mapping_digest": digest,
        "contract_id": doc["contract_id"], "contract_version": doc["contract_version"],
        "contract_digest": doc["contract_digest"],
        "path": abs_rel(&root, &vpath), "latest_path": abs_rel(&root, &lpath),
        "mapping": doc, "issues": [], "at": at, "by": by,
    });
    ensure_schema("nf-input-mapping-operation", &out)?;
    Ok((0, out))
}

pub fn mapping_list_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let f_contract = opt_str(req, "contract_id")?;
    let mut entries: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for id in list_mapping_ids(&root) {
        let Some((doc, relp)) = load_mapping_doc(&root, &id, None) else { continue; };
        let si = validate("nf-input-mapping", &doc);
        if let Some(first) = si.first() {
            invalid.push(json!({"path": relp, "code": "NF-MAP-117", "message": format!("映射文件未过 schema：{}（path={}）", first.message, first.path)}));
            continue;
        }
        let computed = mapping_digest_of(&doc);
        let stored = doc.get("mapping_digest").and_then(Value::as_str).unwrap_or("");
        if let Some(f) = f_contract {
            if doc.get("contract_id").and_then(Value::as_str) != Some(f) {
                continue;
            }
        }
        let versions: Vec<Value> = versions_of(&root, &id).into_iter().map(|(v, d, p)| json!({"version": v, "mapping_digest": d, "path": p})).collect();
        entries.push(json!({
            "id": id,
            "mapping_id": id,
            "name": doc.get("name").cloned().unwrap_or(Value::Null),
            "version": doc.get("version").cloned().unwrap_or(Value::Null),
            "latest_version": doc.get("version").cloned().unwrap_or(Value::Null),
            "mapping_digest": stored,
            "computed_mapping_digest": computed,
            "digest_ok": stored == computed,
            "contract_id": doc.get("contract_id").cloned().unwrap_or(Value::Null),
            "contract_version": doc.get("contract_version").cloned().unwrap_or(Value::Null),
            "contract_digest": doc.get("contract_digest").cloned().unwrap_or(Value::Null),
            "format": doc.get("format").cloned().unwrap_or(Value::Null),
            "extra_columns": doc.get("extra_columns").cloned().unwrap_or(Value::Null),
            "column_count": doc.get("columns").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0),
            "columns": doc.get("columns").cloned().unwrap_or(Value::Null),
            "updated_at": doc.get("updated_at").cloned().unwrap_or(Value::Null),
            "versions": versions,
            "path": relp,
        }));
    }
    entries.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    let out = json!({
        "schema": OP_VALUE, "action": "list", "ok": true,
        "root": root.display().to_string(),
        "count": entries.len(), "mappings": entries, "invalid": invalid,
        "available_ids": entries.iter().map(|e| e["id"].clone()).collect::<Vec<_>>(),
    });
    ensure_schema("nf-input-mapping-operation", &out)?;
    Ok((0, out))
}

pub fn mapping_show_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let id = req.get("id").and_then(Value::as_str)
        .or_else(|| req.get("mapping_id").and_then(Value::as_str))
        .ok_or_else(|| fail("NF-MAP-109", "请求缺 id（映射 id）").with_fix("nf mapping show <mapping-id> [--version N]"))?;
    if !crate::dataset::valid_short_id(id) {
        return Err(fail("NF-MAP-109", format!("mapping id 非法：{id:?}")).with_fix("mapping id 须 ^[a-z][a-z0-9_-]{1,63}$"));
    }
    let version = match req.get("version") {
        None | Some(Value::Null) => None,
        Some(v) => Some(v.as_u64().ok_or_else(|| fail("NF-MAP-120", "version 必须是 ≥1 的整数"))?),
    };
    let versions: Vec<Value> = versions_of(&root, id).into_iter().map(|(v, d, p)| json!({
        "version": v, "mapping_digest": d, "path": p,
        "current": version.map(|x| x == v).unwrap_or(false),
    })).collect();
    let Some((doc, relp)) = load_mapping_doc(&root, id, version) else {
        let out = json!({
            "schema": OP_VALUE, "action": "show", "ok": true, "found": false, "id": id,
            "version": version.map(Value::from).unwrap_or(Value::Null),
            "mapping": Value::Null, "mapping_digest": Value::Null, "versions": versions,
            "mapping_columns": [], "contract": Value::Null, "issues": [],
            "available_ids": list_mapping_ids(&root), "path": Value::Null,
        });
        ensure_schema("nf-input-mapping-operation", &out)?;
        return Ok((0, out));
    };
    let mut issues: Vec<Value> = Vec::new();
    let si = validate("nf-input-mapping", &doc);
    if let Some(first) = si.first() {
        issues.push(map_issue("NF-MAP-117", "$", None, None, format!("映射文件未过 schema：{}（path={}）", first.message, first.path), Some("重新 nf mapping save 一份合法版本".into())));
    }
    let computed = mapping_digest_of(&doc);
    let stored = doc.get("mapping_digest").and_then(Value::as_str).unwrap_or("").to_string();
    if stored != computed {
        issues.push(map_issue("NF-MAP-108", "$.mapping_digest", None, None, format!("落盘 mapping_digest 复算不符：stored {stored} computed {computed}"), Some("文件被改动或损坏：从版本历史重存或重新 save".into())));
    }
    let mut mapping_columns: Vec<Value> = Vec::new();
    let mut contract_view = Value::Null;
    match ctx_for_mapping(Some(&root), &json!({}), &doc) {
        Ok(ctx) => {
            mapping_columns = mapping_columns_view(&doc, &ctx.ca);
            let mut targets: Vec<String> = Vec::new();
            if let Some(arr) = doc.get("columns").and_then(Value::as_array) {
                for c in arr {
                    if let Some(t) = c.get("target").and_then(Value::as_str) { targets.push(t.to_string()); }
                }
            }
            let unmapped_required: Vec<&str> = ctx.ca.columns.iter().filter(|c| c.required && !targets.iter().any(|t| t == &c.name)).map(|c| c.name.as_str()).collect();
            contract_view = json!({
                "contract_id": ctx.id, "contract_version": ctx.version, "contract_digest": ctx.digest,
                "columns": ctx.ca.columns.iter().map(|c| json!({"name": c.name, "type": c.ty, "required": c.required})).collect::<Vec<_>>(),
                "unmapped_required": unmapped_required,
            });
        }
        Err(e) => {
            issues.push(map_issue("NF-MAP-107", "$.contract_id", None, None, format!("映射绑定的契约不可用：{}", e.message), Some(e.fix.clone())));
        }
    }
    let out = json!({
        "schema": OP_VALUE, "action": "show", "ok": issues.is_empty(), "found": true, "id": id,
        "version": doc.get("version").cloned().unwrap_or(Value::Null),
        "mapping": doc,
        "mapping_id": id,
        "mapping_name": doc.get("name").cloned().unwrap_or(Value::Null),
        "mapping_version": doc.get("version").cloned().unwrap_or(Value::Null),
        "mapping_digest": stored,
        "computed_mapping_digest": computed,
        "digest_ok": stored == computed,
        "contract_id": doc.get("contract_id").cloned().unwrap_or(Value::Null),
        "contract_version": doc.get("contract_version").cloned().unwrap_or(Value::Null),
        "contract_digest": doc.get("contract_digest").cloned().unwrap_or(Value::Null),
        "format": doc.get("format").cloned().unwrap_or(Value::Null),
        "extra_columns": doc.get("extra_columns").cloned().unwrap_or(Value::Null),
        "mapping_columns": mapping_columns,
        "contract": contract_view,
        "versions": versions,
        "issues": issues,
        "path": relp,
    });
    ensure_schema("nf-input-mapping-operation", &out)?;
    Ok((0, out))
}

struct Resolved {
    doc: Value,
    source: String,
    default_mapping: Value,
    overridden: bool,
    ctx: Ctx,
    plan: MappingPlan,
}

fn default_decl_of(req: &Value) -> Option<Value> {
    req.get("default_mapping").filter(|v| v.is_object()).cloned()
        .or_else(|| req.get("recipe").and_then(|v| v.get("default_mapping")).filter(|v| v.is_object()).cloned())
        .or_else(|| req.get("template").and_then(|v| v.get("default_mapping")).filter(|v| v.is_object()).cloned())
}

fn resolve_mapping(root: &Path, req: &Value, allow_inline: bool) -> Result<Resolved, CoreError> {
    let default_decl = default_decl_of(req);
    let doc: Value;
    let source: String;
    let overridden: bool;
    if let Some(m) = req.get("mapping").filter(|v| v.is_object()) {
        if !allow_inline {
            return Err(fail(
                "NF-MAP-113",
                "apply/archive 需要已保存的命名预设（mapping_id + 可选 mapping_version）；inline 草稿只能用于 validate/preview",
            )
            .with_fix("先 nf mapping save <file> --root <数据根> --confirm，再用 --mapping <id> [--mapping-version N]"));
        }
        let mut d = m.clone();
        if d.get("contract_id").is_none() {
            if let Some(cid) = opt_str(req, "contract_id")? { d["contract_id"] = json!(cid); }
        }
        if d.get("contract_version").is_none() {
            if let Some(cv) = opt_str(req, "contract_version")? { d["contract_version"] = json!(cv); }
        }
        doc = d;
        source = "inline".into();
        overridden = default_decl.is_some();
    } else if let Some(mid) = opt_str(req, "mapping_id")?.filter(|s| !s.is_empty()) {
        let mv = req.get("mapping_version");
        let ver = match mv {
            None | Some(Value::Null) => None,
            Some(v) => Some(v.as_u64().filter(|n| *n >= 1).ok_or_else(|| fail("NF-MAP-120", "mapping_version 必须是 ≥1 的整数"))?),
        };
        doc = load_mapping_strict(root, mid, ver, false)?;
        source = "explicit".into();
        overridden = match &default_decl {
            Some(d) => !(d.get("id").and_then(Value::as_str) == doc.get("id").and_then(Value::as_str)
                && (d.get("version").is_none() || d.get("version").and_then(Value::as_u64) == doc.get("version").and_then(Value::as_u64))),
            None => false,
        };
    } else if let Some(d) = &default_decl {
        let did = d.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| {
            fail("NF-MAP-114", "default_mapping 缺 id 或 id 非字符串")
                .with_fix("模板/recipe 的 default_mapping 写成 {id: <已保存 preset id>, version?: <整数>}")
        })?;
        let dver = match d.get("version") {
            None | Some(Value::Null) => None,
            Some(v) => Some(v.as_u64().filter(|n| *n >= 1).ok_or_else(|| {
                fail("NF-MAP-114", "default_mapping.version 必须是 ≥1 的整数")
                    .with_fix("修正模板/recipe default_mapping.version 或删掉它用最新版本")
            })?),
        };
        doc = load_mapping_strict(root, did, dver, true)?;
        source = "default".into();
        overridden = false;
    } else {
        return Err(fail(
            "NF-MAP-113",
            "未指定映射：请给 mapping_id，或让模板/recipe 声明 default_mapping（不按列名/位置猜列）",
        )
        .with_fix("先 nf mapping list 看已保存 preset，再传 --mapping <id>；模板/recipe 可写 default_mapping:{id,version}"));
    }
    let ctx = ctx_for_mapping(Some(root), &json!({}), &doc)?;
    let an = analyze_mapping(&doc, &ctx.ca, &ctx.digest, &ctx.version);
    if let Some(first) = an.issues.first() {
        return Err(err_from_issue(first));
    }
    let plan = an.plan.ok_or_else(|| fail("NF-MAP-101", "映射未通过分析，无法构造 apply 计划"))?;
    Ok(Resolved { doc, source, default_mapping: default_decl.unwrap_or(Value::Null), overridden, ctx, plan })
}

fn extras_of(header: &[String], plan: &MappingPlan) -> Vec<String> {
    if plan.extra_columns != "ignore" {
        return Vec::new();
    }
    header.iter().filter(|h| !h.is_empty() && !plan.source_for_target.values().any(|s| s == *h)).cloned().collect()
}

pub fn mapping_preview_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let r = resolve_mapping(&root, req, true)?;
    let mut dreq = req.clone();
    if dreq.get("format").and_then(Value::as_str).map(|s| s.is_empty()).unwrap_or(true) && dreq.get("format").map(Value::is_null).unwrap_or(true) {
        dreq["format"] = r.doc["format"].clone();
    }
    let (format, text, source_name) = parse_data_req(&dreq)?;
    ensure_mapping_format(&r.doc, &format)?;
    let header = source_header_of(&format, &text);
    let hdr_digest = header_digest_of(&format, &header);
    let slot = opt_str(req, "slot")?.filter(|s| !s.is_empty());
    if let Some(s) = slot {
        if !crate::dataset::valid_short_id(s) {
            return Err(fail("NF-DS-004", format!("slot 非法：{s:?}（须 ^[a-z][a-z0-9_-]{{0,63}}$）")));
        }
    }
    let preview = validate_data_mapped(&r.ctx.ca.columns, &r.ctx.ca.primary_key, &format, &text, &source_name, &r.plan);
    let valid = preview.valid;
    let mut rows_digest = Value::Null;
    let mut dataset_digest = Value::Null;
    let mut ds_id = Value::Null;
    if valid {
        if let Some((rd, dd)) = mapped_digests(&preview, &r.ctx.ca) {
            rows_digest = json!(rd);
            if let Some(s) = slot {
                ds_id = json!(dataset_id_for(s, &dd));
            }
            dataset_digest = json!(dd);
        }
    }
    let out = json!({
        "schema": OP_VALUE, "action": "preview", "ok": valid, "valid": valid,
        "mapping_id": r.doc["id"], "mapping_name": r.doc["name"], "mapping_version": r.doc["version"],
        "mapping_digest": r.doc["mapping_digest"], "mapping_source": r.source,
        "default_mapping": r.default_mapping, "mapping_overridden": r.overridden,
        "contract_id": r.ctx.id, "contract_version": r.ctx.version, "contract_digest": r.ctx.digest,
        "format": format, "extra_columns": r.doc["extra_columns"],
        "extra_columns_policy": r.doc["extra_columns"],
        "mapping_columns": mapping_columns_view(&r.doc, &r.ctx.ca),
        "columns": preview.columns,
        "source_name": preview.source_name, "source_digest": preview.source_digest,
        "source_bytes": preview.source_bytes,
        "source_header": header, "source_header_digest": hdr_digest,
        "extras_ignored": extras_of(&header, &r.plan),
        "slot": slot, "id": ds_id,
        "row_count": preview.row_count, "rows_digest": rows_digest, "dataset_digest": dataset_digest,
        "issues": preview.issues, "warnings": preview.warnings,
        "issue_count": preview.issue_count, "issues_truncated": preview.issues_truncated,
        "formula_risk_count": preview.formula_risk_count,
    });
    ensure_schema("nf-input-mapping-operation", &out)?;
    Ok((0, out))
}

pub fn mapping_apply_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let (at, by) = req_at_by(req)?;
    let r = resolve_mapping(&root, req, false)?;
    let mut dreq = req.clone();
    if dreq.get("format").and_then(Value::as_str).map(|s| s.is_empty()).unwrap_or(true) && dreq.get("format").map(Value::is_null).unwrap_or(true) {
        dreq["format"] = r.doc["format"].clone();
    }
    let (format, text, source_name) = parse_data_req(&dreq)?;
    ensure_mapping_format(&r.doc, &format)?;
    let slot = req_str(req, "slot")?.to_string();
    if !crate::dataset::valid_short_id(&slot) {
        return Err(fail("NF-DS-004", format!("slot 非法：{slot:?}（须 ^[a-z][a-z0-9_-]{{0,63}}$）")));
    }
    let header = source_header_of(&format, &text);
    let hdr_digest = header_digest_of(&format, &header);
    let archive = archive_record(
        &r.doc, &header, Some(&hdr_digest), &json!(slot), &Value::Null, &Value::Null, &at, &by,
        &r.source, &r.default_mapping, r.overridden,
    );
    let mut import_req = req.clone();
    if let Some(o) = import_req.as_object_mut() {
        o.insert("contract_id".into(), json!(r.ctx.id));
        o.insert("contract_version".into(), json!(r.ctx.version));
        o.insert("format".into(), json!(format));
        o.insert("confirm".into(), json!(true));
        o.insert("at".into(), json!(at));
        o.insert("by".into(), json!(by));
        o.remove("contract");
    }
    let (code, value) = dataset_import_impl(&import_req, Some((&r.plan, &archive)))?;
    let mut out = value;
    out["schema"] = json!(OP_VALUE);
    out["action"] = json!("apply");
    out["ok"] = json!(code == 0);
    if code != 0 {
        out["valid"] = json!(false);
        out["mapping_columns"] = json!([]);
    } else {
        out["valid"] = json!(true);
    }
    out["mapping_id"] = r.doc["id"].clone();
    out["mapping_name"] = r.doc["name"].clone();
    out["mapping_version"] = r.doc["version"].clone();
    out["mapping_digest"] = r.doc["mapping_digest"].clone();
    out["mapping_source"] = json!(r.source);
    out["default_mapping"] = r.default_mapping.clone();
    out["mapping_overridden"] = json!(r.overridden);
    out["contract_id"] = json!(r.ctx.id);
    out["contract_version"] = json!(r.ctx.version);
    out["contract_digest"] = json!(r.ctx.digest);
    out["format"] = json!(format);
    out["extra_columns"] = r.doc["extra_columns"].clone();
    out["source_header"] = json!(header);
    out["source_header_digest"] = json!(hdr_digest);
    out["extras_ignored"] = json!(extras_of(&header, &r.plan));
    out["archive"] = archive;
    out["source_name"] = json!(source_name);
    out["row_count"] = out.get("row_count").cloned().unwrap_or(json!(0));
    ensure_schema("nf-input-mapping-operation", &out)?;
    Ok((code, out))
}

/// V6-28：把预设快照归档进生产单（draft 才可写；旧单没有 input_mappings 仍合法）。
pub fn mapping_archive_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let (at, by) = req_at_by(req)?;
    let mut order = req.get("order").filter(|v| v.is_object()).cloned().ok_or_else(|| {
        fail("NF-MAP-119", "请求缺 order 对象（nf-production-order/1）").with_fix("先 nf order show <id>，把 order JSON 传给 mapping-archive")
    })?;
    if order.get("state").and_then(Value::as_str) != Some("draft") {
        return Err(fail(
            "NF-MAP-119",
            format!("生产单 state={:?} 不允许再改映射归档；归档只在 draft 写入，released 之后旧单不可变", order.get("state")),
        )
        .with_fix("在 draft 阶段先 nf mapping archive，再 release 冻结；已 released 的单请 revise 新 revision"));
    }
    if req.get("mapping").is_some() {
        return Err(fail("NF-MAP-113", "归档只接受已保存 preset（mapping_id[/version]），不接受 inline mapping")
            .with_fix("先 nf mapping save，再用 nf mapping archive --mapping <id> [--mapping-version N]"));
    }
    let r = resolve_mapping(&root, req, false)?;
    let slot = opt_str(req, "slot")?.filter(|s| !s.is_empty());
    if let Some(s) = slot {
        if !crate::dataset::valid_short_id(s) {
            return Err(fail("NF-DS-004", format!("slot 非法：{s:?}")));
        }
    }
    let dataset_id = opt_str(req, "dataset_id")?.filter(|s| !s.is_empty());
    let mut header: Vec<String> = Vec::new();
    let mut hdr_digest: Option<String> = None;
    let mut ds_id_v = Value::Null;
    let mut ds_digest_v = Value::Null;
    let mut dataset_archive: Option<Value> = None;
    if let Some(did) = dataset_id {
        let p = root.join("datasets").join(format!("{did}.json"));
        let ds = read_json_file(&p).ok_or_else(|| fail("NF-MAP-119", format!("数据集 {did} 不存在")).with_fix("给已存在的 dataset_id 或去掉它只归档映射快照"))?;
        let ma = ds.get("input_mapping").filter(|v| v.is_object()).cloned().ok_or_else(|| {
            fail("NF-MAP-119", format!("数据集 {did} 不是用输入映射导入的，没有映射来源可归档")).with_fix("先用 nf mapping apply 导入该数据，或只归档预设快照（不给 dataset_id）")
        })?;
        if ma.get("mapping_digest").and_then(Value::as_str) != Some(r.doc["mapping_digest"].as_str().unwrap_or("")) {
            return Err(fail(
                "NF-MAP-119",
                format!("数据集 {did} 归档的映射 {}@{} 与所选映射 {}@{} 不一致", ma["mapping_id"], ma["mapping_version"], r.doc["id"], r.doc["version"]),
            )
            .with_fix("用该数据集实际使用的 --mapping/--mapping-version，或换用对应数据集"));
        }
        if let Some(s) = slot {
            if ma.get("slot").and_then(Value::as_str) != Some(s) {
                return Err(fail("NF-MAP-119", format!("数据集 {did} 归档的槽位 {:?} 与 --slot {s:?} 不一致", ma.get("slot"))).with_fix("修正 --slot 或去掉它"));
            }
        }
        header = ma.get("source_header").and_then(Value::as_array).map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
        hdr_digest = ma.get("source_header_digest").and_then(Value::as_str).map(str::to_string);
        ds_id_v = ds.get("id").cloned().unwrap_or(Value::Null);
        ds_digest_v = ds.get("dataset_digest").cloned().unwrap_or(Value::Null);
        dataset_archive = Some(ma);
    } else if let Some(hd) = opt_str(req, "source_header_digest")?.filter(|s| !s.is_empty()) {
        if !crate::dataset::is_hex64(hd) {
            return Err(fail("NF-MAP-120", "source_header_digest 必须是 64 位小写 hex").with_fix("从 nf mapping apply 结果的 source_header_digest 取；或给 dataset_id 自动带出"));
        }
        hdr_digest = Some(hd.to_string());
    }
    let slot_v = match slot { Some(s) => json!(s), None => dataset_archive.as_ref().and_then(|m| m.get("slot")).cloned().unwrap_or(Value::Null) };
    let mut rec = archive_record(&r.doc, &header, hdr_digest.as_deref(), &slot_v, &ds_id_v, &ds_digest_v, &at, &by, &r.source, &r.default_mapping, r.overridden);
    rec["dataset_id"] = ds_id_v.clone();
    rec["dataset_digest"] = ds_digest_v.clone();
    let existing = order.get("input_mappings").and_then(Value::as_array).cloned().unwrap_or_default();
    let same_key = |x: &Value| -> bool {
        if !slot_v.is_null() {
            x.get("slot") == Some(&slot_v)
        } else {
            x.get("mapping_id") == rec.get("mapping_id") && x.get("mapping_version") == rec.get("mapping_version")
        }
    };
    if let Some(old) = existing.iter().find(|x| same_key(x)) {
        let same_mapping = old.get("mapping_digest") == rec.get("mapping_digest");
        let same_header = old.get("source_header_digest") == rec.get("source_header_digest");
        let same_ds = old.get("dataset_id") == rec.get("dataset_id") && old.get("dataset_digest") == rec.get("dataset_digest");
        if same_mapping && same_header && same_ds {
            let out = json!({
                "schema": OP_VALUE, "action": "archive", "ok": true, "already": true,
                "mapping_id": r.doc["id"], "mapping_version": r.doc["version"], "mapping_digest": r.doc["mapping_digest"],
                "slot": slot_v, "archive": old, "order": order, "issues": [], "at": at, "by": by,
            });
            ensure_schema("nf-input-mapping-operation", &out)?;
            return Ok((0, out));
        }
        return Err(fail(
            "NF-MAP-119",
            format!("生产单该{}已归档另一份映射/数据（{}@{} → {}@{}）；同一单不能静默改映射归档", if slot_v.is_null() { "" } else { "槽位" }, old["mapping_id"], old["mapping_version"], r.doc["id"], r.doc["version"]),
        )
        .with_fix("draft 阶段如需换映射：先 order edit 去掉旧 input_mappings 条目再归档（显式），或新建生产单"));
    }
    let mut list = existing;
    list.push(rec.clone());
    order["input_mappings"] = Value::Array(list);
    order["updated_at"] = json!(at);
    production_order::ensure_valid(&order)?;
    let out = json!({
        "schema": OP_VALUE, "action": "archive", "ok": true, "already": false,
        "mapping_id": r.doc["id"], "mapping_version": r.doc["version"], "mapping_digest": r.doc["mapping_digest"],
        "slot": slot_v, "archive": rec, "order": order, "issues": [], "at": at, "by": by,
    });
    ensure_schema("nf-input-mapping-operation", &out)?;
    Ok((0, out))
}

/// V6-28：只读查看生产单归档的输入映射并复核 snapshot/digest（旧无映射单兼容，legacy=true）。
pub fn mapping_order_view_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let order = req.get("order").filter(|v| v.is_object()).cloned().ok_or_else(|| {
        fail("NF-MAP-119", "请求缺 order 对象").with_fix("把生产单 JSON 放到 order 字段")
    })?;
    let mut entries: Vec<Value> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    let mut covered_slots: Vec<String> = Vec::new();
    if let Some(arr) = order.get("input_mappings").and_then(Value::as_array) {
        for (i, rec) in arr.iter().enumerate() {
            let snap = rec.get("snapshot").cloned().unwrap_or(Value::Null);
            let computed = mapping_digest_of(&snap);
            let stored = rec.get("mapping_digest").and_then(Value::as_str).unwrap_or("");
            let digest_ok = stored == computed;
            let cols_ok = rec.get("columns") == snap.get("columns");
            let contract_ok = rec.get("contract_digest") == snap.get("contract_digest") && rec.get("contract_digest").and_then(Value::as_str).map(|c| !c.is_empty()).unwrap_or(false);
            if !digest_ok {
                issues.push(map_issue("NF-MAP-108", format!("$.input_mappings[{i}].mapping_digest"), None, None, format!("归档 mapping_digest 不符：stored {stored} snapshot 复算 {computed}"), Some("归档被改动：从原始预设/历史备份恢复；不要手改 snapshot".into())));
            }
            if !cols_ok {
                issues.push(map_issue("NF-MAP-108", format!("$.input_mappings[{i}].columns"), None, None, "归档 columns 与 snapshot.columns 不一致", Some("恢复归档文件；不要手改".into())));
            }
            if !contract_ok {
                issues.push(map_issue("NF-MAP-107", format!("$.input_mappings[{i}].contract_digest"), None, None, "归档 contract_digest 与 snapshot.contract_digest 不一致", Some("恢复归档文件；必要时重新归档".into())));
            }
            if let Some(s) = rec.get("slot").and_then(Value::as_str) {
                covered_slots.push(s.to_string());
            }
            entries.push(json!({
                "slot": rec.get("slot").cloned().unwrap_or(Value::Null),
                "mapping_id": rec.get("mapping_id").cloned().unwrap_or(Value::Null),
                "name": rec.get("name").cloned().unwrap_or(Value::Null),
                "mapping_version": rec.get("mapping_version").cloned().unwrap_or(Value::Null),
                "mapping_digest": stored,
                "computed_mapping_digest": computed,
                "digest_ok": digest_ok,
                "columns_ok": cols_ok,
                "contract_ok": contract_ok,
                "contract_id": rec.get("contract_id").cloned().unwrap_or(Value::Null),
                "contract_version": rec.get("contract_version").cloned().unwrap_or(Value::Null),
                "contract_digest": rec.get("contract_digest").cloned().unwrap_or(Value::Null),
                "format": rec.get("format").cloned().unwrap_or(Value::Null),
                "extra_columns": rec.get("extra_columns").cloned().unwrap_or(Value::Null),
                "mapping_columns": rec.get("columns").cloned().unwrap_or(Value::Null),
                "source_header": rec.get("source_header").cloned().unwrap_or(Value::Null),
                "source_header_digest": rec.get("source_header_digest").cloned().unwrap_or(Value::Null),
                "dataset_id": rec.get("dataset_id").cloned().unwrap_or(Value::Null),
                "dataset_digest": rec.get("dataset_digest").cloned().unwrap_or(Value::Null),
                "mapping_source": rec.get("mapping_source").cloned().unwrap_or(Value::Null),
                "mapping_overridden": rec.get("mapping_overridden").cloned().unwrap_or(Value::Null),
                "archived_at": rec.get("archived_at").cloned().unwrap_or(Value::Null),
                "archived_by": rec.get("archived_by").cloned().unwrap_or(Value::Null),
                "snapshot": snap,
                "state": if digest_ok && cols_ok && contract_ok { "ok" } else { "tampered" },
            }));
        }
    }
    let input_slots: Vec<String> = order.get("inputs").and_then(Value::as_array).map(|a| a.iter().filter_map(|x| x.get("slot").and_then(Value::as_str).map(str::to_string)).collect()).unwrap_or_default();
    let uncovered: Vec<String> = input_slots.iter().filter(|s| !covered_slots.iter().any(|c| c == *s)).cloned().collect();
    let legacy = entries.is_empty();
    let out = json!({
        "schema": OP_VALUE, "action": "order-view", "ok": issues.is_empty(), "valid": issues.is_empty(),
        "order_id": order.get("id").cloned().unwrap_or(Value::Null),
        "order_revision": order.get("revision").cloned().unwrap_or(Value::Null),
        "order_state": order.get("state").cloned().unwrap_or(Value::Null),
        "count": entries.len(),
        "entries": entries,
        "legacy_without_mapping": legacy,
        "slots_without_mapping": uncovered,
        "issues": issues,
        "root": root.display().to_string(),
    });
    ensure_schema("nf-input-mapping-operation", &out)?;
    Ok((0, out))
}
