//! V6-37 形态专用预览（nf-form-preview/1）：
//! - longform ← V6-30 projection_graph（blocks：title/lead/heading/paragraph/source，按形态 unit 顺序 + path 自然序）
//! - cards ← V6-31 card_deck（pages：按 page_capacity 分页，每卡恰好一次，page_index/page_number/page_count）
//! - qa ← V6-32 qa_set（list：问答 items，带 status/resolved/included；deleted 不进导出但在预览中标出）
//! - 每项带 source_refs 与 source_links（唯一 anchor src_NNNN / citation N）；顶层 source_links 为回源索引。
//! - 预览正文只取 artifact 既有文本（rendered/body/question/answer），不重写正文、不另建正文来源。
//! - export_parity：用同一 view model 生成的 markdown 调真实 V6-10 export（与 V6-34 form-sample-export 同一 ops::export::export 路径）
//!   到系统临时目录，从真实导出文件抽取 canonical 可见文本（md/json 经同一 SDIR html 渲染、html 取 main、docx 取 word/document.xml），
//!   与预览 canonical 可见文本比对；aligned=true 才算对齐，mismatch 带 first_diff。临时目录用完清理，不写用户数据根。
//! - preview_digest=sha256(canonical(preview 去 preview_digest))；id=prv_<digest[..16]>；preview_html_digest=sha256(preview_html)。
//! - preview-verify：复算 digest/html/id、重跑 export parity、按 root/artifact 检查 stale 与来源锚点；preview-source：按 item_id/anchor 回源。
//! - 只读：无网络、无脚本、无 eval；HTML 全转义、无 script、链接只用 #source-*/#item-* 安全锚点。
use crate::canonical::{digest_value, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::ops::{opt_str, usage};
use crate::schema::validate;
use serde_json::{json, Value};
use std::fs;
use std::io::Read;
use std::path::{Component, Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

const PREVIEW_SCHEMA: &str = "nf-form-preview";
const DEFAULT_PAGE_CAPACITY: i64 = 3;
const PARITY_FORMATS: [&str; 3] = ["md", "html", "json"];
static TMP_SEQ: AtomicU64 = AtomicU64::new(0);

fn err(code: &str, message: impl Into<String>, fix: impl Into<String>, path: &str) -> CoreError {
    CoreError::new(code).with_message(message).with_fix(fix).at(path)
}

fn issue(code: &str, severity: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "severity": severity, "path": path, "message": message.into(), "fix": fix.into()})
}

fn sha_str(s: &str) -> String {
    sha256_hex(s.as_bytes())
}

fn truncate_chars(s: &str, n: usize) -> String {
    if s.chars().count() <= n {
        s.to_string()
    } else {
        let mut out: String = s.chars().take(n).collect();
        out.push('…');
        out
    }
}

fn normalize_ws(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn natural_key(s: &str) -> String {
    let mut out = String::new();
    let mut digits = String::new();
    for c in s.chars() {
        if c.is_ascii_digit() {
            digits.push(c);
        } else {
            if !digits.is_empty() {
                out.push_str(&format!("{:020}", digits.parse::<u128>().unwrap_or(0)));
                digits.clear();
            }
            out.push(c.to_ascii_lowercase());
        }
    }
    if !digits.is_empty() {
        out.push_str(&format!("{:020}", digits.parse::<u128>().unwrap_or(0)));
    }
    out
}

fn normalize_kind(s: &str) -> Option<&'static str> {
    match s {
        "projection_graph" | "projection-graph" | "projection" | "graph" => Some("projection_graph"),
        "card_deck" | "card-deck" | "deck" | "cards" => Some("card_deck"),
        "qa_set" | "qa-set" | "qaset" | "qa" => Some("qa_set"),
        _ => None,
    }
}

fn kind_from_schema(s: &str) -> Option<&'static str> {
    match s {
        "nf-projection-graph/1" => Some("projection_graph"),
        "nf-card-deck/1" => Some("card_deck"),
        "nf-qa-set/1" => Some("qa_set"),
        _ => None,
    }
}

fn kind_default_form(kind: &str) -> &'static str {
    match kind {
        "projection_graph" => "longform",
        "card_deck" => "cards",
        "qa_set" => "qa",
        _ => "",
    }
}

fn kind_schema(kind: &str) -> &'static str {
    match kind {
        "projection_graph" => "nf-projection-graph/1",
        "card_deck" => "nf-card-deck/1",
        "qa_set" => "nf-qa-set/1",
        _ => "",
    }
}

fn kind_embed(kind: &str) -> &'static str {
    match kind {
        "projection_graph" => "nf-projection-graph",
        "card_deck" => "nf-card-deck",
        "qa_set" => "nf-qa-set",
        _ => "",
    }
}

fn kind_digest_field(kind: &str) -> &'static str {
    match kind {
        "projection_graph" => "projection_digest",
        "card_deck" => "deck_digest",
        "qa_set" => "set_digest",
        _ => "",
    }
}

fn kind_array_field(kind: &str) -> &'static str {
    match kind {
        "projection_graph" => "placements",
        "card_deck" => "cards",
        "qa_set" => "items",
        _ => "",
    }
}

fn kind_dir(kind: &str) -> &'static str {
    match kind {
        "projection_graph" => "projections",
        "card_deck" => "card-decks",
        "qa_set" => "qa-sets",
        _ => "",
    }
}

fn kind_history_dir(kind: &str) -> &'static str {
    match kind {
        "projection_graph" => "projection-history",
        "card_deck" => "card-deck-history",
        "qa_set" => "qa-set-history",
        _ => "",
    }
}

fn artifact_rel_path(kind: &str, id: &str) -> String {
    format!("{}/{}.json", kind_dir(kind), id)
}

fn read_json_file(p: &Path) -> Option<Value> {
    fs::read(p).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok())
}

fn valid_id(s: &str) -> bool {
    !s.is_empty() && s.len() <= 128 && s.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
}

fn recompute_artifact_digest(kind: &str, doc: &Value) -> String {
    let mut c = doc.clone();
    if let Some(o) = c.as_object_mut() {
        for k in [kind_digest_field(kind), "created_at", "updated_at", "by"] {
            o.remove(k);
        }
    }
    digest_value(&c).unwrap_or_default()
}

struct ArtInput {
    doc: Value,
    kind: String,
    root: Option<PathBuf>,
    rel_path: Option<String>,
    historical: bool,
}

fn load_artifact_from_root(root: &Path, kind: &str, id: &str, want: Option<&str>) -> Result<(Value, bool, String), CoreError> {
    if !valid_id(id) {
        return Err(err("NF-PRV-006", format!("artifact id 非法：{id:?}（只允许字母数字下划线连字符，≤128）"), "用 V6-30/31/32 list/show 返回的真实 id；不接受路径", "$.artifact.id"));
    }
    let rel = artifact_rel_path(kind, id);
    let p = root.join(&rel);
    let Some(doc) = read_json_file(&p) else {
        return Err(err("NF-PRV-006", format!("按 root 找不到 artifact：{rel}"), "检查 --root 与 artifact id；确认 projections/card-decks/qa-sets 下存在该文件", "$.artifact.id"));
    };
    if doc.get("id").and_then(Value::as_str) != Some(id) {
        return Err(err("NF-PRV-006", format!("artifact 文件 id 与请求不一致（{rel}）"), "检查 root 中文件是否被手工改名/伪造", "$.artifact.id"));
    }
    let field = kind_digest_field(kind);
    let head_digest = recompute_artifact_digest(kind, &doc);
    if doc.get(field).and_then(Value::as_str) != Some(head_digest.as_str()) {
        return Err(err("NF-PRV-004", format!("root 中 artifact {id} 的 {field} 复算不符（被改/损坏）"), "用对应 V6-30/31/32 op 重建/校验 artifact；不拿坏 artifact 出预览", "$.artifact"));
    }
    if let Some(w) = want {
        if w != head_digest {
            let hrel = format!("{}/{}/{}.json", kind_history_dir(kind), id, w);
            let hp = root.join(&hrel);
            match read_json_file(&hp) {
                Some(hdoc) => {
                    let hd = recompute_artifact_digest(kind, &hdoc);
                    if hd != w {
                        return Err(err("NF-PRV-004", format!("历史快照 {hrel} 的摘要复算不符"), "历史快照被改；用当前 artifact 或真实历史 digest", "$.artifact.digest"));
                    }
                    return Ok((hdoc, true, hrel));
                }
                None => {
                    return Err(err("NF-PRV-004", format!("artifact {id} 没有 digest={w} 的版本（当前 {head_digest}）"), "用当前 digest 或 V6-30/31/32 history 中存在的历史 digest", "$.artifact.digest"));
                }
            }
        }
    }
    Ok((doc, false, rel))
}

fn resolve_artifact_input(req: &Value) -> Result<ArtInput, CoreError> {
    let root = opt_str(req, "root")?
        .filter(|s| !s.is_empty())
        .map(|s| PathBuf::from(s.replace('\\', "/")));
    if let Some(av) = req.get("artifact") {
        let Some(obj) = av.as_object() else {
            return Err(err("NF-PRV-001", "请求字段 artifact 必须是 object（内联 artifact 文档或 {kind,id} 引用）", "按 CLI.md §33 传 artifact", "$.artifact"));
        };
        if let Some(schema) = obj.get("schema").and_then(Value::as_str) {
            let kind = kind_from_schema(schema).ok_or_else(|| {
                err("NF-PRV-003", format!("不支持的 artifact schema {schema:?}（仅 nf-projection-graph/1、nf-card-deck/1、nf-qa-set/1）"), "按形态给对应 artifact", "$.artifact.schema")
            })?;
            return Ok(ArtInput { doc: av.clone(), kind: kind.to_string(), root, rel_path: None, historical: false });
        }
        if let (Some(k), Some(id)) = (obj.get("kind").and_then(Value::as_str), obj.get("id").and_then(Value::as_str)) {
            let kind = normalize_kind(k).ok_or_else(|| err("NF-PRV-003", format!("artifact.kind 不支持：{k:?}（projection_graph|card_deck|qa_set）"), "用 projection_graph|card_deck|qa_set", "$.artifact.kind"))?;
            let r = root.as_deref().ok_or_else(|| err("NF-PRV-001", "artifact 只给 {kind,id} 引用时需要 root 才能加载", "加 --root <数据根> 或给内联 artifact 文档", "$.root"))?;
            let want = obj.get("digest").and_then(Value::as_str).filter(|s| !s.is_empty());
            let (doc, historical, rel) = load_artifact_from_root(r, kind, id, want)?;
            return Ok(ArtInput { doc, kind: kind.to_string(), root, rel_path: Some(rel), historical });
        }
        return Err(err("NF-PRV-001", "artifact 既不是内联文档（缺 schema），也不是 {kind,id} 引用", "内联给完整 artifact（含 schema）；或给 root + artifact{kind,id}", "$.artifact"));
    }
    if let (Some(k), Some(id)) = (opt_str(req, "artifact_kind")?, opt_str(req, "artifact_id")?) {
        let kind = normalize_kind(k).ok_or_else(|| err("NF-PRV-003", format!("artifact_kind 不支持：{k:?}"), "用 projection_graph|card_deck|qa_set", "$.artifact_kind"))?;
        let r = root.as_deref().ok_or_else(|| err("NF-PRV-001", "按 root 加载 artifact 需要 root", "加 --root <数据根>", "$.root"))?;
        let want = opt_str(req, "artifact_digest")?.filter(|s| !s.is_empty());
        let (doc, historical, rel) = load_artifact_from_root(r, kind, id, want)?;
        return Ok(ArtInput { doc, kind: kind.to_string(), root, rel_path: Some(rel), historical });
    }
    Err(err("NF-PRV-001", "缺少 artifact：给内联 artifact 文档，或 root + artifact{kind,id}（或 artifact_kind/artifact_id）", "内联 artifact 文档或 root + artifact{kind,id}", "$.artifact"))
}

fn validate_artifact(kind: &str, artifact: &Value) -> Result<(String, String, bool), CoreError> {
    let expected = kind_schema(kind);
    if artifact.get("schema").and_then(Value::as_str) != Some(expected) {
        return Err(err("NF-PRV-003", format!("artifact.schema 应为 {expected}（实际 {:?}）", artifact.get("schema")), "按 kind 给对应 artifact：longform←projection_graph、cards←card_deck、qa←qa_set", "$.artifact.schema"));
    }
    let id = artifact.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    if id.is_empty() {
        return Err(err("NF-PRV-005", "artifact 缺 id", "修 artifact 结构或重取", "$.artifact.id"));
    }
    let field = kind_digest_field(kind);
    let recorded = artifact.get(field).and_then(Value::as_str).unwrap_or("").to_string();
    let is_hex = recorded.len() == 64 && recorded.chars().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase());
    if !is_hex {
        return Err(err("NF-PRV-004", format!("artifact 缺/坏 {field}（摘要必须 64 位小写 hex）"), "不要手改摘要；用 V6-30/31/32 show/validate 重取", &format!("$.artifact.{field}")));
    }
    let calc = recompute_artifact_digest(kind, artifact);
    if calc != recorded {
        return Err(err("NF-PRV-004", format!("artifact {field} 复算不符（声明 {recorded}，复算 {calc}）；artifact 被改或非 canonical"), "重建/重取 artifact；不改摘要伪装一致", &format!("$.artifact.{field}")));
    }
    let arr_field = kind_array_field(kind);
    let Some(arr) = artifact.get(arr_field).and_then(Value::as_array) else {
        return Err(err("NF-PRV-005", format!("artifact 缺数组字段 {arr_field}"), "修 artifact 结构（用对应 V6-30/31/32 op 重新生成）", &format!("$.artifact.{arr_field}")));
    };
    let empty = arr.is_empty();
    if !empty {
        let issues = validate(kind_embed(kind), artifact);
        if !issues.is_empty() {
            let si = &issues[0];
            return Err(err("NF-PRV-005", format!("artifact 未过 {expected} schema：{}（{}）", si.message, si.path), "用对应 V6-30/31/32 op 重建合法 artifact 或按 schema 修源；坏 artifact 不当作预览输入", &format!("$.artifact{}", si.path.trim_start_matches('$'))));
        }
    }
    Ok((id, recorded, empty))
}

fn resolve_form(root: Option<&Path>, requested: Option<&str>) -> Result<Value, CoreError> {
    let fid = requested.unwrap_or("");
    if !["longform", "cards", "qa"].contains(&fid) {
        return Err(err("NF-PRV-002", format!("未知或不支持的交付形态 {fid:?}（V6-37 仅 builtin longform/cards/qa 有专用预览）"), "form_id 用 longform|cards|qa；自定义形态当前没有专用预览，不用长文预览冒充", "$.form_id"));
    }
    let reg = crate::delivery_form::build_registry(root);
    let forms = reg["forms"].as_array().cloned().unwrap_or_default();
    forms
        .iter()
        .find(|f| f["id"].as_str() == Some(fid))
        .cloned()
        .ok_or_else(|| err("NF-PRV-002", format!("形态 {fid:?} 在当前注册表不可用（冲突或未登记）"), "用 nf form list 查看可用形态并解决冲突", "$.form_id"))
}

fn source_path_locator(kind: &str, ref_id: &str, version: Option<i64>) -> (String, String) {
    match kind {
        "point_unit" => (format!("point-units/{}/v{}.json", ref_id, version.unwrap_or(1)), "statement".to_string()),
        "computed_number" => (format!("computed-numbers/{ref_id}.json"), "result.display".to_string()),
        "quantity" => (format!("computed-numbers/{ref_id}.json#quantity"), "result.quantity".to_string()),
        _ => (format!("{ref_id}.json"), "ref".to_string()),
    }
}

fn make_ref(kind: &str, ref_id: &str, source_id: Option<&str>, title: Option<&str>, version: Option<i64>, digest: &str, path: &str, locator: Option<&str>) -> Value {
    let mut r = json!({"kind": kind, "ref": ref_id, "digest": digest, "path": path});
    if let Some(s) = source_id {
        r["source_id"] = json!(s);
    }
    if let Some(t) = title {
        if !t.is_empty() {
            r["title"] = json!(t);
        }
    }
    if let Some(v) = version {
        r["version"] = json!(v);
    }
    if let Some(l) = locator {
        r["locator"] = json!(l);
    }
    if kind == "point_unit" {
        r["point_id"] = json!(ref_id);
    }
    r
}

fn build_longform_items(form: &Value, artifact: &Value, self_ref: &Value) -> Result<Vec<Value>, CoreError> {
    let graph_title = artifact["title"].as_str().unwrap_or("").to_string();
    let sources: Vec<Value> = artifact["sources"].as_array().cloned().unwrap_or_default();
    let placements: Vec<Value> = artifact["placements"].as_array().cloned().unwrap_or_default();
    let fid = form["id"].as_str().unwrap_or("longform");
    let mut pls: Vec<Value> = placements.into_iter().filter(|p| p["form"].as_str() == Some(fid)).collect();
    if pls.is_empty() {
        return Ok(Vec::new());
    }
    let order: Vec<String> = form["order"].as_array().map(|a| a.iter().filter_map(Value::as_str).map(str::to_string).collect()).unwrap_or_default();
    let unit_pos = |u: &str| -> usize { order.iter().position(|x| x == u).unwrap_or(order.len()) };
    pls.sort_by(|a, b| {
        let ua = a["unit_id"].as_str().unwrap_or("");
        let ub = b["unit_id"].as_str().unwrap_or("");
        let ka = natural_key(a["path"].as_str().unwrap_or(""));
        let kb = natural_key(b["path"].as_str().unwrap_or(""));
        (unit_pos(ua), ka, a["id"].as_str().unwrap_or("").to_string()).cmp(&(unit_pos(ub), kb, b["id"].as_str().unwrap_or("").to_string()))
    });
    let mut items: Vec<Value> = Vec::new();
    items.push(json!({
        "id": "blk_title", "ordinal": 0, "role": "title", "text": graph_title, "title": Value::Null, "level": 1,
        "unit_id": "title", "path": "title", "source_refs": [self_ref.clone()], "source_links": []
    }));
    for (i, p) in pls.iter().enumerate() {
        let unit = p["unit_id"].as_str().unwrap_or("");
        let path = p["path"].as_str().unwrap_or("");
        let text = p["rendered"].as_str().unwrap_or("").to_string();
        let (role, level): (&str, Value) = if unit == "lead" {
            ("lead", Value::Null)
        } else if unit == "sources" {
            ("source", Value::Null)
        } else if path.contains("heading") || unit.contains("heading") {
            ("heading", json!(2))
        } else {
            ("paragraph", Value::Null)
        };
        let sid = p["source_id"].as_str().unwrap_or("");
        let sref = match sources.iter().find(|s| s["id"].as_str() == Some(sid)) {
            Some(s) => {
                let skind = s["kind"].as_str().unwrap_or("");
                let sref_id = s["ref"].as_str().unwrap_or("");
                let ver = p["source_version"].as_i64().or(s["version"].as_i64());
                let (sp, loc) = source_path_locator(skind, sref_id, ver);
                let dig = p["source_digest"].as_str().or(s["source_digest"].as_str()).unwrap_or("");
                make_ref(skind, sref_id, Some(sid), s["title"].as_str(), ver, dig, &sp, Some(&loc))
            }
            None => self_ref.clone(),
        };
        let pid = p["id"].as_str().unwrap_or("x");
        items.push(json!({
            "id": format!("blk_{pid}"), "ordinal": i + 1, "role": role, "text": text, "title": Value::Null,
            "level": level, "unit_id": unit, "path": path, "source_refs": [sref], "source_links": []
        }));
    }
    Ok(items)
}

fn build_card_items(artifact: &Value, capacity: i64, self_ref: &Value) -> Vec<Value> {
    let mut cards: Vec<Value> = artifact["cards"].as_array().cloned().unwrap_or_default();
    cards.sort_by(|a, b| (a["ordinal"].as_i64().unwrap_or(0), a["id"].as_str().unwrap_or("").to_string()).cmp(&(b["ordinal"].as_i64().unwrap_or(0), b["id"].as_str().unwrap_or("").to_string())));
    let mut items: Vec<Value> = Vec::new();
    for (i, c) in cards.iter().enumerate() {
        let role = c["role"].as_str().unwrap_or("point");
        let title: Value = match c.get("title") {
            Some(Value::String(s)) => json!(s),
            _ => Value::Null,
        };
        let body = c["body"].as_str().unwrap_or("").to_string();
        let mut refs = c["source_refs"].as_array().cloned().unwrap_or_default();
        if refs.is_empty() {
            refs.push(self_ref.clone());
        }
        let mut it = json!({
            "id": c["id"].as_str().unwrap_or(""), "ordinal": i, "role": role, "text": body, "title": title,
            "page_index": i as i64 / capacity, "source_refs": refs, "source_links": []
        });
        if let Some(s) = c["source_digest"].as_str() {
            it["source_digest"] = json!(s);
        }
        if let Some(s) = c["render_digest"].as_str() {
            it["render_digest"] = json!(s);
        }
        items.push(it);
    }
    items
}

fn build_qa_items(artifact: &Value, self_ref: &Value) -> Vec<Value> {
    let mut src: Vec<Value> = artifact["items"].as_array().cloned().unwrap_or_default();
    src.sort_by(|a, b| (a["ordinal"].as_i64().unwrap_or(0), a["id"].as_str().unwrap_or("").to_string()).cmp(&(b["ordinal"].as_i64().unwrap_or(0), b["id"].as_str().unwrap_or("").to_string())));
    let mut items: Vec<Value> = Vec::new();
    for (i, it) in src.iter().enumerate() {
        let status = it["status"].as_str().unwrap_or("candidate");
        let question = it["question"].as_str().unwrap_or("").to_string();
        let answer = it["answer"].as_str().unwrap_or("").to_string();
        let mut refs = it["source_refs"].as_array().cloned().unwrap_or_default();
        if refs.is_empty() {
            refs.push(self_ref.clone());
        }
        items.push(json!({
            "id": it["id"].as_str().unwrap_or(""), "ordinal": i, "role": "qa", "text": answer,
            "question": question, "answer": answer, "status": status, "resolved": status == "confirmed",
            "included": status != "deleted", "source_refs": refs, "source_links": []
        }));
    }
    items
}

fn resolve_link(root: &Path, kind: &str, version: Option<i64>, digest: &str, path: &str) -> (String, Option<String>, Option<String>) {
    let base = path.split('#').next().unwrap_or(path);
    let bp = Path::new(base);
    if bp.is_absolute() || bp.components().any(|c| matches!(c, Component::ParentDir | Component::RootDir | Component::Prefix(_))) {
        return ("missing".to_string(), None, None);
    }
    let full = root.join(bp);
    let Some(doc) = read_json_file(&full) else {
        return ("missing".to_string(), None, None);
    };
    let (cur, exc): (Option<String>, Option<String>) = match kind {
        "point_unit" => (doc["point_digest"].as_str().map(str::to_string), doc["statement"].as_str().map(|s| truncate_chars(s, 280))),
        "computed_number" => (doc["computed_digest"].as_str().map(str::to_string), doc["result"]["display"].as_str().map(|s| s.to_string())),
        "quantity" => (doc["quantity"]["display_digest"].as_str().map(str::to_string), doc["quantity"]["display"].as_str().map(|s| s.to_string())),
        "projection_graph" => (doc["projection_digest"].as_str().map(str::to_string), doc["title"].as_str().map(|s| s.to_string())),
        "card_deck" => (doc["deck_digest"].as_str().map(str::to_string), doc["title"].as_str().map(|s| s.to_string())),
        "qa_set" => (doc["set_digest"].as_str().map(str::to_string), doc["title"].as_str().map(|s| s.to_string())),
        _ => (None, None),
    };
    if let (Some(v), Some(dv)) = (version, doc["version"].as_i64()) {
        if kind == "point_unit" && dv != v {
            return ("stale".to_string(), cur, exc);
        }
    }
    let state = if cur.as_deref() == Some(digest) { "fresh" } else { "stale" };
    (state.to_string(), cur, exc)
}

fn attach_source_links(items: &mut [Value], root: Option<&Path>) -> (Vec<Value>, Vec<Value>) {
    let mut links: Vec<Value> = Vec::new();
    let mut keys: std::collections::BTreeMap<String, usize> = std::collections::BTreeMap::new();
    let mut citations: i64 = 0;
    let mut issues: Vec<Value> = Vec::new();
    for item in items.iter_mut() {
        let refs = item["source_refs"].as_array().cloned().unwrap_or_default();
        let mut item_links: Vec<Value> = Vec::new();
        let iid = item["id"].as_str().unwrap_or("").to_string();
        for r in refs {
            let kind = r["kind"].as_str().unwrap_or("").to_string();
            let rf = r["ref"].as_str().unwrap_or("").to_string();
            let digest = r["digest"].as_str().unwrap_or("").to_string();
            let path = r["path"].as_str().unwrap_or("").to_string();
            if kind.is_empty() || rf.is_empty() || digest.is_empty() || path.is_empty() {
                continue;
            }
            let version = r["version"].as_i64();
            let key = format!("{kind}|{rf}|{}|{digest}|{path}", version.map(|v| v.to_string()).unwrap_or_default());
            let idx = match keys.get(&key) {
                Some(i) => *i,
                None => {
                    let anchor = format!("src_{:04}", links.len() + 1);
                    let locator = r["locator"].as_str().map(str::to_string);
                    let title = r["title"].as_str().map(str::to_string);
                    let source_id = r["source_id"].as_str().map(str::to_string);
                    let cit: Option<i64> = if kind == "projection_graph" {
                        None
                    } else {
                        citations += 1;
                        Some(citations)
                    };
                    let label = match cit {
                        Some(n) => format!("来源 {}：{}（{}@v{}）", n, title.clone().filter(|t| !t.is_empty()).unwrap_or_else(|| rf.clone()), rf, version.unwrap_or(1)),
                        None => format!("来源图：{}（{}）", title.clone().filter(|t| !t.is_empty()).unwrap_or_else(|| rf.clone()), rf),
                    };
                    let href = format!("#source-{anchor}");
                    let (state, cur, excerpt) = match root {
                        Some(rt) => resolve_link(rt, &kind, version, &digest, &path),
                        None => ("unverified".to_string(), None, None),
                    };
                    let mut link = json!({"anchor": anchor, "kind": kind, "ref": rf, "digest": digest, "path": path, "label": label, "href": href, "state": state, "citation": cit});
                    if let Some(s) = source_id {
                        link["source_id"] = json!(s);
                    }
                    if let Some(t) = title {
                        link["title"] = json!(t);
                    }
                    if let Some(v) = version {
                        link["version"] = json!(v);
                    }
                    if let Some(l) = locator {
                        link["locator"] = json!(l);
                    }
                    if let Some(c) = cur {
                        link["current_digest"] = json!(c);
                    }
                    if let Some(e) = excerpt {
                        link["excerpt"] = json!(e);
                    }
                    link["items"] = json!([]);
                    links.push(link);
                    keys.insert(key, links.len() - 1);
                    links.len() - 1
                }
            };
            if let Some(arr) = links[idx]["items"].as_array_mut() {
                if !arr.iter().any(|x| x.as_str() == Some(iid.as_str())) {
                    arr.push(json!(iid));
                }
            }
            let mut il = links[idx].clone();
            if let Some(o) = il.as_object_mut() {
                o.remove("items");
            }
            item_links.push(il);
        }
        item["source_links"] = json!(item_links);
        let n = item["source_links"].as_array().map(|a| a.len()).unwrap_or(0);
        if n == 0 {
            issues.push(issue("NF-PRV-031", "error", &format!("$.items[{}].source_refs", item["ordinal"]), format!("item {} 没有可解析的来源链接（每项必须有 source_refs/source_links）", item["id"]), "artifact 每项必须有 source_refs；用 V6-30/31/32 重新生成 artifact"));
        }
    }
    if let Some(_rt) = root {
        for (i, l) in links.iter().enumerate() {
            match l["state"].as_str() {
                Some("missing") => issues.push(issue("NF-PRV-023", "error", &format!("$.source_links[{i}]"), format!("来源 {} 缺失：{}（路径 {}）", l["anchor"], l["ref"], l["path"]), "修 root/源文件或重投影后再预览；不造假链接")),
                Some("stale") => issues.push(issue("NF-PRV-023", "error", &format!("$.source_links[{i}]"), format!("来源 {} 当前 digest 与记录不一致（记录 {}，当前 {}）：{}", l["anchor"], l["digest"], l["current_digest"], l["ref"]), "重投影/reproject 同步来源后再预览；旧记录不冒充当前")),
                _ => {}
            }
        }
    }
    (links, issues)
}

struct Line {
    kind: u8, // 1=H1, 2=H2, 3=P
    text: String,
}

fn citation_markers(item: &Value) -> String {
    let mut ns: Vec<i64> = item["source_links"]
        .as_array()
        .map(|a| a.iter().filter_map(|l| l["citation"].as_i64()).collect())
        .unwrap_or_default();
    ns.sort();
    ns.dedup();
    ns.iter().map(|n| format!("[{n}]")).collect::<Vec<_>>().join("")
}

fn build_lines(form_id: &str, set_title: &str, items: &[Value]) -> Vec<Line> {
    let mut lines: Vec<Line> = Vec::new();
    let mut push = |kind: u8, text: String| lines.push(Line { kind, text });
    if form_id == "longform" {
        for it in items {
            let role = it["role"].as_str().unwrap_or("");
            let text = format!("{}{}", it["text"].as_str().unwrap_or(""), citation_markers(it));
            match role {
                "title" => push(1, text),
                "heading" => push(2, text),
                _ => push(3, text),
            }
        }
    } else if form_id == "cards" {
        let mut pseq = 0;
        for it in items {
            let role = it["role"].as_str().unwrap_or("point");
            let markers = citation_markers(it);
            let title = it["title"].as_str().unwrap_or("").to_string();
            let body = it["text"].as_str().unwrap_or("").to_string();
            match role {
                "cover" => {
                    push(1, title);
                    if !body.is_empty() {
                        push(3, format!("{body}{markers}"));
                    }
                }
                "point" => {
                    pseq += 1;
                    let mut h = format!("卡 {:02}", pseq);
                    if !title.is_empty() {
                        h.push_str(" · ");
                        h.push_str(&title);
                    }
                    if body.is_empty() {
                        h.push_str(&markers);
                        push(2, h);
                    } else {
                        push(2, h);
                        push(3, format!("{body}{markers}"));
                    }
                }
                "sources" => {
                    if !title.is_empty() {
                        push(2, title.clone());
                    }
                    if !body.is_empty() {
                        push(3, format!("{body}{markers}"));
                    } else if title.is_empty() {
                        push(3, markers);
                    } else if !markers.is_empty() {
                        push(3, markers);
                    }
                }
                _ => {
                    if !title.is_empty() {
                        push(2, title);
                    }
                    if !body.is_empty() {
                        push(3, format!("{body}{markers}"));
                    }
                }
            }
        }
    } else if form_id == "qa" {
        if items.is_empty() {
            return lines;
        }
        push(1, set_title.to_string());
        for it in items {
            if it["included"].as_bool() == Some(false) {
                continue;
            }
            let q = it["question"].as_str().unwrap_or("").to_string();
            let a = it["answer"].as_str().unwrap_or("").to_string();
            let markers = citation_markers(it);
            if a.is_empty() {
                push(2, format!("{q}{markers}"));
            } else {
                push(2, q);
                push(3, format!("{a}{markers}"));
            }
        }
    }
    lines
}

fn render_markdown(lines: &[Line]) -> String {
    let parts: Vec<String> = lines
        .iter()
        .map(|l| match l.kind {
            1 => format!("# {}", l.text),
            2 => format!("## {}", l.text),
            _ => l.text.clone(),
        })
        .collect();
    if parts.is_empty() {
        String::new()
    } else {
        let mut s = parts.join("\n\n");
        s.push('\n');
        s
    }
}

fn canonical_visible_text(lines: &[Line]) -> String {
    let joined = lines.iter().map(|l| strip_md_markers(&l.text)).collect::<Vec<_>>().join("\n");
    normalize_ws(&joined)
}

/// 预览只展示正文可见文本：把 artifact 文本里的 markdown 格式标记（标题/列表/引用/强调/行内代码）按导出渲染的可见结果归一；不改写词句本身。
/// 这样预览 HTML 与真实导出（同一份 markdown 经 SDIR 渲染）的可读文本一致，列表项目符号/强调星号不会造成假差异。
fn strip_md_markers(text: &str) -> String {
    let mut out: Vec<String> = Vec::new();
    for raw in text.lines() {
        let mut t = raw.trim();
        if t.is_empty() || t == "---" || t == "***" || t == "___" {
            continue;
        }
        let hashes = t.chars().take_while(|c| *c == '#').count();
        if (1..=6).contains(&hashes) {
            let rest = &t[hashes..];
            if rest.starts_with(' ') {
                t = rest.trim_start();
            }
        }
        loop {
            if let Some(rest) = t.strip_prefix('>') {
                t = rest.trim_start();
            } else {
                break;
            }
        }
        for pfx in ["- ", "* ", "+ "] {
            if let Some(rest) = t.strip_prefix(pfx) {
                t = rest.trim_start();
                break;
            }
        }
        let digits: String = t.chars().take_while(|c| c.is_ascii_digit()).collect();
        if !digits.is_empty() {
            if let Some(rest) = t[digits.len()..].strip_prefix(". ") {
                t = rest.trim_start();
            }
        }
        let mut s = t.to_string();
        for tok in ["**", "__", "~~", "`"] {
            s = s.replace(tok, "");
        }
        out.push(s.trim().to_string());
    }
    out.join("\n")
}

fn decode_entities(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    let mut chars = s.chars().peekable();
    while let Some(c) = chars.next() {
        if c == '&' {
            let mut ent = String::new();
            let mut closed = false;
            while let Some(&n) = chars.peek() {
                if n == ';' {
                    chars.next();
                    closed = true;
                    break;
                }
                if ent.len() > 12 || n == '&' || n.is_whitespace() {
                    break;
                }
                ent.push(n);
                chars.next();
            }
            if closed {
                let mut handled = true;
                match ent.as_str() {
                    "amp" => out.push('&'),
                    "lt" => out.push('<'),
                    "gt" => out.push('>'),
                    "quot" => out.push('"'),
                    "apos" => out.push('\''),
                    "nbsp" => out.push(' '),
                    _ => {
                        if let Some(rest) = ent.strip_prefix("#x").or_else(|| ent.strip_prefix("#X")) {
                            if let Ok(v) = u32::from_str_radix(rest, 16) {
                                if let Some(ch) = char::from_u32(v) {
                                    out.push(ch);
                                } else {
                                    handled = false;
                                }
                            } else {
                                handled = false;
                            }
                        } else if let Some(rest) = ent.strip_prefix('#') {
                            if let Ok(v) = rest.parse::<u32>() {
                                if let Some(ch) = char::from_u32(v) {
                                    out.push(ch);
                                } else {
                                    handled = false;
                                }
                            } else {
                                handled = false;
                            }
                        } else {
                            handled = false;
                        }
                    }
                }
                if !handled {
                    out.push('&');
                    out.push_str(&ent);
                    out.push(';');
                }
            } else {
                out.push('&');
                out.push_str(&ent);
            }
        } else {
            out.push(c);
        }
    }
    out
}

fn extract_html_main_text(html: &str) -> String {
    let lower = html.to_ascii_lowercase();
    let body: &str = if let Some(i) = lower.find("<main") {
        let start = lower[i..].find('>').map(|x| i + x + 1).unwrap_or(i);
        let end = lower[start..].find("</main>").map(|x| start + x).unwrap_or(html.len());
        &html[start..end]
    } else if let Some(i) = lower.find("<body") {
        let start = lower[i..].find('>').map(|x| i + x + 1).unwrap_or(i);
        let end = lower[start..].find("</body>").map(|x| start + x).unwrap_or(html.len());
        &html[start..end]
    } else {
        html
    };
    let mut s = body.to_string();
    for tag in ["script", "style"] {
        loop {
            let low = s.to_ascii_lowercase();
            let Some(i) = low.find(&format!("<{tag}")) else { break };
            let Some(j) = low[i..].find(&format!("</{tag}>")) else { break };
            let end = i + j + tag.len() + 3;
            s.replace_range(i..end, " ");
        }
    }
    let mut out = String::new();
    let mut in_tag = false;
    for ch in s.chars() {
        if ch == '<' {
            in_tag = true;
            out.push(' ');
        } else if ch == '>' {
            in_tag = false;
            out.push(' ');
        } else if !in_tag {
            out.push(ch);
        }
    }
    normalize_ws(&decode_entities(&out))
}

fn extract_docx_text(bytes: &[u8]) -> Result<String, CoreError> {
    let cursor = std::io::Cursor::new(bytes.to_vec());
    let mut archive = zip::ZipArchive::new(cursor).map_err(|e| err("NF-PRV-009", format!("docx 导出解析失败：{e}"), "检查 docx 导出后端；不要用失败导出冒充 aligned", "$.export_parity"))?;
    let mut f = archive.by_name("word/document.xml").map_err(|e| err("NF-PRV-009", format!("docx 缺 word/document.xml：{e}"), "检查 docx 导出后端", "$.export_parity"))?;
    let mut xml = String::new();
    f.read_to_string(&mut xml).map_err(|e| err("NF-PRV-009", format!("docx document.xml 读取失败：{e}"), "检查 docx 导出文件", "$.export_parity"))?;
    let mut paras: Vec<String> = Vec::new();
    for chunk in xml.split("</w:p>") {
        let mut t = String::new();
        let mut rest = chunk;
        while let Some(i) = rest.find("<w:t") {
            let after = &rest[i..];
            let Some(gt) = after.find('>') else { break };
            let body = &after[gt + 1..];
            let Some(end) = body.find("</w:t>") else { break };
            t.push_str(&decode_entities(&body[..end]));
            rest = &body[end + 6..];
        }
        let t = normalize_ws(&t);
        if !t.is_empty() {
            paras.push(t);
        }
    }
    Ok(normalize_ws(&paras.join("\n")))
}

fn render_md_to_html(md: &str, title: &str) -> Result<String, CoreError> {
    let req = json!({"markdown": md, "title": title, "created_at": "1980-01-01T00:00:00Z"});
    let (code, sdir) = crate::sdir::import_op(&req).map_err(|e| err("NF-PRV-009", format!("md 可见文本路径：sdir import 失败：{} {}", e.code, e.message), "检查导出/渲染后端与输入文本", "$.export_parity"))?;
    if code != 0 {
        return Err(err("NF-PRV-009", format!("md 可见文本路径：sdir import exit={code}"), "检查导出/渲染后端与输入文本", "$.export_parity"));
    }
    let bytes = crate::build::render_one(&sdir, "html", "default").map_err(|e| err("NF-PRV-009", format!("md 可见文本路径：html 渲染失败：{} {}", e.code, e.message), "检查导出/渲染后端", "$.export_parity"))?;
    Ok(String::from_utf8_lossy(&bytes).to_string())
}

fn extract_visible_text(format: &str, bytes: &[u8], title: &str) -> Result<String, CoreError> {
    match format {
        "md" => {
            let md = String::from_utf8_lossy(bytes).to_string();
            let html = render_md_to_html(&md, title)?;
            Ok(extract_html_main_text(&html))
        }
        "json" => {
            let v: Value = serde_json::from_slice(bytes).map_err(|e| err("NF-PRV-009", format!("json 导出解析失败：{e}"), "检查导出后端", "$.export_parity"))?;
            let md = v.get("markdown").and_then(Value::as_str).ok_or_else(|| err("NF-PRV-009", "json 导出缺 markdown 字段（来自 markdown 的 export 应含 markdown）", "检查 json 导出后端", "$.export_parity"))?;
            let html = render_md_to_html(md, title)?;
            Ok(extract_html_main_text(&html))
        }
        "html" => Ok(extract_html_main_text(&String::from_utf8_lossy(bytes))),
        "docx" => extract_docx_text(bytes),
        _ => Err(err("NF-PRV-008", format!("不支持的 parity format {format:?}"), "format 用 md|html|json|docx", "$.format")),
    }
}

fn mismatch_value(expected: &str, actual: &str) -> Value {
    let ec: Vec<char> = expected.chars().collect();
    let ac: Vec<char> = actual.chars().collect();
    let mut i = 0usize;
    while i < ec.len() && i < ac.len() && ec[i] == ac[i] {
        i += 1;
    }
    let start = i.saturating_sub(20);
    let e_s: String = ec[start..(i + 20).min(ec.len())].iter().collect();
    let a_s: String = ac[start..(i + 20).min(ac.len())].iter().collect();
    json!({
        "path": "$.export_parity",
        "expected_text_digest": sha_str(expected),
        "actual_text_digest": sha_str(actual),
        "first_diff": {"at_char": i, "expected": e_s, "actual": a_s}
    })
}

fn compute_parity(markdown: &str, format: &str, title: &str, preview_norm: &str) -> Result<Value, CoreError> {
    let seq = TMP_SEQ.fetch_add(1, Ordering::SeqCst);
    let dir = std::env::temp_dir().join(format!("nf-form-preview-{}-{}", std::process::id(), seq));
    fs::create_dir_all(&dir).map_err(|e| err("NF-PRV-009", format!("无法创建临时导出目录：{e}"), "检查系统临时目录可写性", "$.export_parity"))?;
    let out_s = dir.to_string_lossy().replace('\\', "/");
    let req_e = json!({"markdown": markdown, "format": format, "out_dir": out_s, "manifest": true, "title": title});
    let res: Result<(Value, Vec<u8>, Value), CoreError> = (|| {
        match crate::ops::export::export(&req_e) {
            Err(e) => Err(err("NF-PRV-009", format!("真实导出失败（{}）：{}", e.code, e.message), "检查导出后端/临时目录权限；修源后再预览", "$.export_parity")),
            Ok((code, manifest)) => {
                if code != 0 {
                    return Err(err("NF-PRV-009", format!("真实导出返回 exit={code}：{}", manifest["message"].as_str().unwrap_or("")), "检查导出后端与输入文本", "$.export_parity"));
                }
                let files = manifest["files"].as_array().cloned().unwrap_or_default();
                let Some(f0) = files.first().cloned() else {
                    return Err(err("NF-PRV-009", "真实导出 manifest.files 为空（不当作通过）", "检查导出后端", "$.export_parity"));
                };
                let name = f0["name"].as_str().unwrap_or("").to_string();
                let bytes = fs::read(dir.join(&name)).map_err(|e| err("NF-PRV-009", format!("导出文件缺失：{name}（{e}）"), "检查临时目录权限后重跑", "$.export_parity"))?;
                let sha = sha256_hex(&bytes);
                if sha != f0["sha256"].as_str().unwrap_or("") || bytes.len() as u64 != f0["bytes"].as_u64().unwrap_or(u64::MAX) {
                    return Err(err("NF-PRV-009", format!("导出文件 {name} 与 manifest 的 sha/bytes 不一致（不当作通过）"), "重跑导出；不要手改导出文件", "$.export_parity"));
                }
                Ok((json!({"name": name, "sha256": sha, "bytes": bytes.len()}), bytes, manifest))
            }
        }
    })();
    let _ = fs::remove_dir_all(&dir);
    let (export_file, bytes, manifest) = res?;
    let expected = extract_visible_text(format, &bytes, title)?;
    let aligned = expected == preview_norm;
    let preview_digest = sha_str(preview_norm);
    let expected_digest = sha_str(&expected);
    let export_digest = export_file["sha256"].as_str().unwrap_or("").to_string();
    let manifest_digest = digest_value(&manifest).unwrap_or_default();
    let mismatch = if aligned { Value::Null } else { mismatch_value(&expected, preview_norm) };
    Ok(json!({
        "format": format, "aligned": aligned, "method": "real_export_canonical_visible_text",
        "preview_text_digest": preview_digest, "expected_text_digest": expected_digest,
        "export_digest": export_digest, "export_file": export_file,
        "export_manifest_digest": manifest_digest, "mismatch": mismatch, "empty": false
    }))
}

fn esc(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&#39;"),
            _ => out.push(c),
        }
    }
    out
}

fn state_label(state: &str) -> &'static str {
    match state {
        "fresh" => "已验证（fresh）",
        "stale" => "已过期（stale）",
        "missing" => "缺失（missing）",
        _ => "未校验（unverified，未给 root）",
    }
}

fn link_html_for_item(item: &Value) -> String {
    let mut pairs: Vec<(i64, Value)> = item["source_links"]
        .as_array()
        .map(|a| a.iter().filter_map(|l| l["citation"].as_i64().map(|c| (c, l.clone()))).collect())
        .unwrap_or_default();
    pairs.sort_by_key(|x| x.0);
    let mut s = String::new();
    for (cit, l) in pairs {
        let href = l["href"].as_str().unwrap_or("#");
        let label = l["label"].as_str().unwrap_or("来源");
        s.push_str(&format!(" <a class=\"src-link\" href=\"{}\" aria-label=\"{}\">[{}]</a>", esc(href), esc(label), cit));
    }
    s
}

fn render_html(form_id: &str, title: &str, items: &[Value], pages: &[Value], links: &[Value], empty: bool) -> String {
    let mut h = String::new();
    h.push_str("<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head>\n<meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n<title>");
    h.push_str(&esc(title));
    h.push_str("</title>\n</head>\n<body>\n");
    if form_id == "cards" && !pages.is_empty() {
        h.push_str("<nav id=\"page-nav\" aria-label=\"卡片分页\">");
        for p in pages {
            h.push_str(&format!("<a href=\"#page-{}\">第 {} 页</a> ", p["page_index"], p["page_number"]));
        }
        h.push_str("</nav>\n");
    }
    h.push_str("<main id=\"preview-content\">\n");
    if empty {
        // explicit empty：不伪造正文
    } else if form_id == "longform" {
        for it in items {
            let id = it["id"].as_str().unwrap_or("");
            let text = it["text"].as_str().unwrap_or("");
            let role = it["role"].as_str().unwrap_or("");
            let links_html = link_html_for_item(it);
            let (tag, cls) = match role {
                "title" => ("h1", "preview-title"),
                "heading" => ("h2", "preview-heading"),
                "lead" => ("p", "preview-lead"),
                "source" => ("p", "preview-source"),
                _ => ("p", "preview-paragraph"),
            };
            h.push_str(&format!("<{tag} class=\"{cls}\" id=\"item-{}\">{}{}</{tag}>\n", esc(id), esc(&strip_md_markers(text)), links_html));
        }
    } else if form_id == "cards" {
        let mut pseq = 0;
        for p in pages {
            let pi = p["page_index"].as_i64().unwrap_or(0);
            let pn = p["page_number"].as_i64().unwrap_or(0);
            let pc = p["page_count"].as_i64().unwrap_or(0);
            h.push_str(&format!("<section class=\"page\" id=\"page-{pi}\" data-page-index=\"{pi}\" data-page-number=\"{pn}\" data-page-count=\"{pc}\" aria-label=\"第 {pn} 页，共 {pc} 页\">\n"));
            for it in p["items"].as_array().cloned().unwrap_or_default() {
                let id = it["id"].as_str().unwrap_or("");
                let role = it["role"].as_str().unwrap_or("point");
                let title_s = it["title"].as_str().unwrap_or("");
                let body = it["text"].as_str().unwrap_or("");
                let links_html = link_html_for_item(&it);
                match role {
                    "cover" => {
                        h.push_str(&format!("<article class=\"card card-cover\" id=\"item-{}\" data-role=\"cover\"><h1>{}</h1>", esc(id), esc(&strip_md_markers(title_s))));
                        if !body.is_empty() {
                            h.push_str(&format!("<p>{}{}</p>", esc(&strip_md_markers(body)), links_html));
                        }
                        h.push_str("</article>\n");
                    }
                    "point" => {
                        pseq += 1;
                        let mut heading = format!("卡 {pseq:02}");
                        if !title_s.is_empty() {
                            heading.push_str(" · ");
                            heading.push_str(&strip_md_markers(title_s));
                        }
                        h.push_str(&format!("<article class=\"card card-point\" id=\"item-{}\" data-role=\"point\"><h2>{}</h2>", esc(id), esc(&heading)));
                        if !body.is_empty() {
                            h.push_str(&format!("<p>{}{}</p>", esc(&strip_md_markers(body)), links_html));
                        } else if !links_html.is_empty() {
                            h.push_str(&format!("<p class=\"card-links\">{}</p>", links_html));
                        }
                        h.push_str("</article>\n");
                    }
                    "sources" => {
                        h.push_str(&format!("<article class=\"card card-sources\" id=\"item-{}\" data-role=\"sources\">", esc(id)));
                        if !title_s.is_empty() {
                            h.push_str(&format!("<h2>{}</h2>", esc(&strip_md_markers(title_s))));
                        }
                        if !body.is_empty() {
                            h.push_str(&format!("<p>{}{}</p>", esc(&strip_md_markers(body)), links_html));
                        } else if title_s.is_empty() && !links_html.is_empty() {
                            h.push_str(&format!("<p>{}</p>", links_html));
                        } else if !links_html.is_empty() {
                            h.push_str(&format!("<p>{}</p>", links_html));
                        }
                        h.push_str("</article>\n");
                    }
                    _ => {
                        if !title_s.is_empty() {
                            h.push_str(&format!("<article class=\"card\" id=\"item-{}\"><h2>{}</h2>", esc(id), esc(&strip_md_markers(title_s))));
                        } else {
                            h.push_str(&format!("<article class=\"card\" id=\"item-{}\">", esc(id)));
                        }
                        if !body.is_empty() {
                            h.push_str(&format!("<p>{}{}</p>", esc(&strip_md_markers(body)), links_html));
                        }
                        h.push_str("</article>\n");
                    }
                }
            }
            h.push_str("</section>\n");
        }
    } else if form_id == "qa" {
        h.push_str(&format!("<h1 id=\"preview-title\">{}</h1>\n", esc(title)));
        h.push_str("<ol class=\"qa-list\">\n");
        for it in items {
            let id = it["id"].as_str().unwrap_or("");
            let q = it["question"].as_str().unwrap_or("");
            let a = it["answer"].as_str().unwrap_or("");
            let st = it["status"].as_str().unwrap_or("candidate");
            let resolved = it["resolved"].as_bool().unwrap_or(false);
            let links_html = link_html_for_item(it);
            let label = match st {
                "confirmed" => "已确认",
                "needs_review" => "待复核",
                "deleted" => "已删除（不进导出）",
                _ => "待确认",
            };
            h.push_str(&format!(
                "<li id=\"item-{}\" data-status=\"{}\" data-ordinal=\"{}\"><article><h2>{}</h2><p class=\"answer\">{}{}</p><p class=\"qa-status\" data-resolved=\"{}\">状态：{}</p></article></li>\n",
                esc(id), esc(st), it["ordinal"], esc(&strip_md_markers(q)), esc(&strip_md_markers(a)), links_html, resolved, label
            ));
        }
        h.push_str("</ol>\n");
    }
    h.push_str("</main>\n");
    h.push_str("<section id=\"sources\" aria-labelledby=\"sources-heading\">\n<h2 id=\"sources-heading\">来源与回源</h2>\n");
    if links.is_empty() {
        h.push_str("<p>无来源</p>\n");
    } else {
        h.push_str("<ol class=\"source-list\">\n");
        for l in links {
            let anchor = l["anchor"].as_str().unwrap_or("");
            let kind = l["kind"].as_str().unwrap_or("");
            let rf = l["ref"].as_str().unwrap_or("");
            let path = l["path"].as_str().unwrap_or("");
            let digest = l["digest"].as_str().unwrap_or("");
            let state = l["state"].as_str().unwrap_or("unverified");
            let label = l["label"].as_str().unwrap_or("");
            let cit = l["citation"].as_i64().map(|n| format!("[{n}]")).unwrap_or_else(|| "[图]".to_string());
            let first_item = l["items"].as_array().and_then(|a| a.first()).and_then(Value::as_str).unwrap_or("");
            h.push_str(&format!(
                "<li id=\"source-{}\" data-anchor=\"{}\" data-kind=\"{}\" data-ref=\"{}\" data-path=\"{}\" data-digest=\"{}\" data-state=\"{}\"><span class=\"src-num\">{}</span> <span class=\"src-label\">{}</span> <code>{}/{}</code> <code>{}</code> <code>{}</code> <span class=\"src-state\">来源状态：{}</span>",
                esc(anchor), esc(anchor), esc(kind), esc(rf), esc(path), esc(digest), esc(state),
                esc(&cit), esc(label), esc(kind), esc(rf), esc(path), esc(digest), esc(state_label(state))
            ));
            if !first_item.is_empty() {
                h.push_str(&format!(" <a class=\"backlink\" href=\"#item-{}\">返回正文</a>", esc(first_item)));
            }
            h.push_str("</li>\n");
        }
        h.push_str("</ol>\n");
    }
    h.push_str("</section>\n</body>\n</html>\n");
    h
}

fn build_preview(art: &Value, kind: &str, req_form: Option<&str>, root: Option<&Path>, format_req: Option<&str>, page_capacity: Option<i64>, rel_path: Option<&str>, historical: bool) -> Result<Value, CoreError> {
    let format = format_req.unwrap_or("md");
    if !PARITY_FORMATS.contains(&format) {
        return Err(err("NF-PRV-008", format!("不支持的 parity format {format:?}（仅 md/html/json）"), "format 用 md|html|json；预览不新增导出后端", "$.format"));
    }
    let inferred = kind_default_form(kind);
    let requested_form = req_form.filter(|s| !s.is_empty());
    let fid = requested_form.unwrap_or(inferred);
    let form = resolve_form(root, Some(fid))?;
    if inferred != fid {
        return Err(err("NF-PRV-003", format!("artifact kind {kind} 对应形态 {inferred}，与请求 form_id {fid:?} 不匹配"), "longform←projection_graph、cards←card_deck、qa←qa_set", "$.form_id"));
    }
    let (aid, adigest, _arr_empty) = validate_artifact(kind, art)?;
    if kind == "projection_graph" {
        if let Some(ids) = art["delivery_form_ids"].as_array() {
            if !ids.is_empty() && !ids.iter().any(|x| x.as_str() == Some(fid)) {
                return Err(err("NF-PRV-003", format!("projection_graph 未声明 {fid} 形态投影（delivery_form_ids 不含 {fid}）"), "用含该形态的 graph，或换 form_id；不把其它形态的图当本形态预览", "$.artifact.delivery_form_ids"));
            }
        }
    }
    let cap = match page_capacity {
        Some(c) => {
            if !(1..=50).contains(&c) {
                return Err(err("NF-PRV-010", format!("page_capacity={c} 非法（必须 1..=50 的整数）"), "CLI --page-capacity 取 1..50；默认 3", "$.page_capacity"));
            }
            c
        }
        None => DEFAULT_PAGE_CAPACITY,
    };
    let form_version = form["version"].as_str().unwrap_or("1.0.0").to_string();
    let form_digest = form["form_digest"].as_str().unwrap_or("").to_string();
    let title = art["title"].as_str().unwrap_or("").to_string();
    let rel = rel_path.map(str::to_string).unwrap_or_else(|| artifact_rel_path(kind, &aid));
    let self_r = json!({"kind": kind, "ref": aid, "digest": adigest, "path": rel});
    let mut items: Vec<Value> = match fid {
        "longform" => build_longform_items(&form, art, &self_r)?,
        "cards" => build_card_items(art, cap, &self_r),
        "qa" => build_qa_items(art, &self_r),
        _ => Vec::new(),
    };
    let empty = items.is_empty();
    let (top_links, mut issues) = attach_source_links(&mut items, root);
    let lines = build_lines(fid, &title, &items);
    let markdown = render_markdown(&lines);
    let preview_norm = canonical_visible_text(&lines);
    let eff_format = if empty { "md" } else { format };
    let mut parity = compute_parity(&markdown, eff_format, &title, &preview_norm)?;
    parity["empty"] = json!(empty);
    if parity["aligned"].as_bool() != Some(true) {
        issues.push(issue("NF-PRV-007", "error", "$.export_parity", format!("预览与真实导出可见文本不一致（format={eff_format}）：aligned=false"), "看 export_parity.mismatch.first_diff；修 artifact/导出源；不得伪装 aligned"));
    }
    if empty {
        issues.push(issue("empty_view", "warning", "$.items", "该形态 artifact 没有可预览项 → 显式 empty（items/pages 为空，不丢弃数据、不伪造正文）", "空 deck/graph 用显式 empty；补源后重建预览"));
    }
    let pages: Vec<Value> = if fid == "cards" && !empty {
        let total = items.len() as i64;
        let page_count = (total + cap - 1) / cap;
        let mut ps: Vec<Value> = Vec::new();
        for pi in 0..page_count {
            let chunk: Vec<Value> = items.iter().filter(|it| it["page_index"].as_i64() == Some(pi)).cloned().collect();
            ps.push(json!({
                "page_index": pi, "page_number": pi + 1, "page_count": page_count,
                "title": format!("第 {} 页 / 共 {} 页", pi + 1, page_count),
                "item_count": chunk.len(), "items": chunk
            }));
        }
        ps
    } else {
        Vec::new()
    };
    let view_kind = match fid {
        "longform" => "blocks",
        "cards" => "pages",
        _ => "list",
    };
    let mut view = json!({"kind": view_kind, "item_count": items.len(), "empty": empty});
    if fid == "cards" {
        view["page_capacity"] = json!(cap);
        view["page_count"] = json!(pages.len());
    }
    let preview_html = render_html(fid, &title, &items, &pages, &top_links, empty);
    let html_digest = sha_str(&preview_html);
    let mut artifact_obj = json!({"kind": kind, "id": aid, "digest": adigest});
    if rel_path.is_some() {
        artifact_obj["path"] = json!(rel);
    }
    if historical {
        artifact_obj["historical"] = json!(true);
    }
    let mut body = json!({
        "schema": "nf-form-preview/1",
        "form_id": fid, "form_version": form_version, "form_digest": form_digest, "title": title,
        "artifact": artifact_obj, "view": view, "items": items, "pages": pages,
        "source_links": top_links, "export_parity": parity,
        "preview_html": preview_html, "preview_html_digest": html_digest, "issues": issues
    });
    let content_hash = digest_value(&body).unwrap_or_default();
    let id = format!("prv_{}", &content_hash[..16]);
    body["id"] = json!(id);
    let digest = digest_value(&body).unwrap_or_default();
    body["preview_digest"] = json!(digest);
    let si = validate(PREVIEW_SCHEMA, &body);
    if !si.is_empty() {
        return Err(err("NF-PRV-030", format!("preview 输出未过 nf-form-preview schema 自检：{}（{}）", si[0].message, si[0].path), "核心与 schema 版本不一致或实现缺陷；报告可复现输入", "$"));
    }
    Ok(body)
}

fn page_capacity_from_req(req: &Value) -> Result<Option<i64>, CoreError> {
    match req.get("page_capacity") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::Number(n)) => match n.as_i64() {
            Some(i) => Ok(Some(i)),
            None => Err(err("NF-PRV-010", "page_capacity 必须是整数（1..=50）", "CLI --page-capacity 取 1..50；默认 3", "$.page_capacity")),
        },
        Some(_) => Err(err("NF-PRV-010", "page_capacity 必须是整数（1..=50）", "CLI --page-capacity 取 1..50；默认 3", "$.page_capacity")),
    }
}

fn handle_build(req: &Value) -> Result<(i32, Value), CoreError> {
    let format = opt_str(req, "format")?.filter(|s| !s.is_empty());
    if let Some(f) = format {
        if !PARITY_FORMATS.contains(&f) {
            return Err(err("NF-PRV-008", format!("不支持的 parity format {f:?}（仅 md/html/json）"), "format 用 md|html|json；预览不新增导出后端", "$.format"));
        }
    }
    let cap = page_capacity_from_req(req)?;
    let form_req = opt_str(req, "form_id")?.filter(|s| !s.is_empty());
    let art = resolve_artifact_input(req)?;
    let preview = build_preview(&art.doc, &art.kind, form_req, art.root.as_deref(), format, cap, art.rel_path.as_deref(), art.historical)?;
    Ok((0, preview))
}

fn resolve_source_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let Some(preview_v) = req.get("preview") else {
        return Err(err("NF-PRV-001", "preview-source 需要 preview 对象", "传入 preview-build 的完整输出（JSON）", "$.preview"));
    };
    if !preview_v.is_object() {
        return Err(usage("请求字段 preview 必须是 object"));
    }
    let root = opt_str(req, "root")?.filter(|s| !s.is_empty()).map(|s| PathBuf::from(s.replace('\\', "/")));
    let item_id = opt_str(req, "item_id")?.filter(|s| !s.is_empty()).map(str::to_string);
    let anchor_q = opt_str(req, "anchor")?.filter(|s| !s.is_empty()).map(str::to_string);
    if item_id.is_none() && anchor_q.is_none() {
        return Err(err("NF-PRV-024", "preview-source 需要 item_id 或 anchor（两者至少给一个）", "用 --item <preview.items[].id> 或 --anchor <preview.source_links[].anchor>", "$.item_id"));
    }
    let items = preview_v["items"].as_array().cloned().unwrap_or_default();
    let mut selected_item: Option<Value> = None;
    let mut picked_anchor: Option<String> = None;
    let mut raw_links: Vec<Value> = Vec::new();
    if let Some(iid) = &item_id {
        let found = items.iter().find(|it| it["id"].as_str() == Some(iid.as_str())).cloned();
        let Some(it) = found else {
            return Err(err("NF-PRV-024", format!("preview 中没有 item_id={iid:?}"), "用 preview.items[].id；或按 --anchor 查", "$.item_id"));
        };
        raw_links = it["source_links"].as_array().cloned().unwrap_or_default();
        picked_anchor = raw_links.first().and_then(|l| l["anchor"].as_str()).map(str::to_string);
        selected_item = Some(it);
    } else if let Some(an) = &anchor_q {
        if let Some(it) = items
            .iter()
            .find(|it| it["source_links"].as_array().map(|a| a.iter().any(|l| l["anchor"].as_str() == Some(an.as_str()))).unwrap_or(false))
            .cloned()
        {
            if let Some(l) = it["source_links"].as_array().and_then(|a| a.iter().find(|l| l["anchor"].as_str() == Some(an.as_str()))).cloned() {
                raw_links.push(l);
            }
            selected_item = Some(it);
        } else if let Some(l) = preview_v["source_links"].as_array().and_then(|a| a.iter().find(|l| l["anchor"].as_str() == Some(an.as_str()))).cloned() {
            raw_links.push(l);
        } else {
            return Err(err("NF-PRV-024", format!("preview 中没有 anchor={an:?}"), "用 preview.source_links[].anchor（src_NNNN）", "$.anchor"));
        }
        picked_anchor = Some(an.clone());
    }
    let mut issues: Vec<Value> = Vec::new();
    if root.is_none() {
        issues.push(issue("source_unverified", "warning", "$.links", "未给 root：只能解析锚点到 path/locator/digest，无法真实读源文件复算 digest（state=unverified）", "CLI 加 --root <数据根> 以真实读源文件并复算 digest"));
    }
    let mut links_out: Vec<Value> = Vec::new();
    for mut l in raw_links {
        let kind = l["kind"].as_str().unwrap_or("").to_string();
        let rf = l["ref"].as_str().unwrap_or("").to_string();
        let digest = l["digest"].as_str().unwrap_or("").to_string();
        let path = l["path"].as_str().unwrap_or("").to_string();
        let version = l["version"].as_i64();
        let mut state = "unverified".to_string();
        let mut cur: Option<String> = None;
        let mut exc: Option<String> = None;
        if let Some(rt) = root.as_deref() {
            let (s, c, e) = resolve_link(rt, &kind, version, &digest, &path);
            state = s;
            cur = c;
            exc = e;
        }
        l["state"] = json!(state);
        if let Some(c) = cur {
            l["current_digest"] = json!(c);
        }
        if let Some(e) = exc {
            l["excerpt"] = json!(e);
        }
        let resolved_one = root.is_none() || state == "fresh";
        l["resolved"] = json!(resolved_one);
        if root.is_some() && state != "fresh" {
            issues.push(issue("NF-PRV-023", "error", &format!("$.links[{}]", links_out.len()), format!("来源 {} 状态 {state}（ref={rf} path={path}）", l["anchor"]), "检查 root/源文件或重新投影；不造假链接"));
        }
        links_out.push(l);
    }
    let resolved = !links_out.is_empty() && (root.is_none() || links_out.iter().all(|l| l["state"].as_str() == Some("fresh")));
    let mut report = json!({
        "schema": "nf-form-preview-source/1",
        "preview_id": preview_v["id"].clone(), "form_id": preview_v["form_id"].clone(), "artifact": preview_v["artifact"].clone(),
        "query": {"item_id": item_id, "anchor": anchor_q},
        "item": selected_item.unwrap_or(Value::Null),
        "anchor": picked_anchor,
        "links": links_out,
        "resolved": resolved,
        "issues": issues
    });
    let d = digest_value(&report).unwrap_or_default();
    report["source_digest"] = json!(d);
    Ok((0, report))
}

fn verify_preview(req: &Value) -> Result<(i32, Value), CoreError> {
    let Some(preview_v) = req.get("preview") else {
        return Err(err("NF-PRV-001", "preview-verify 需要 preview 对象", "传入 preview-build 的完整输出（JSON）", "$.preview"));
    };
    if !preview_v.is_object() {
        return Err(usage("请求字段 preview 必须是 object"));
    }
    let root = opt_str(req, "root")?.filter(|s| !s.is_empty()).map(|s| PathBuf::from(s.replace('\\', "/")));
    let has_art_req = req.get("artifact").is_some() || req.get("artifact_kind").is_some();
    let mut issues: Vec<Value> = Vec::new();
    let schema_issues = validate(PREVIEW_SCHEMA, preview_v);
    for si in schema_issues.iter().take(20) {
        issues.push(issue("NF-PRV-020", "error", &si.path, format!("preview 未过 nf-form-preview schema：{}", si.message), "修 preview JSON 或重新 preview-build；坏 preview 不算通过"));
    }
    let recorded_digest = preview_v["preview_digest"].as_str().unwrap_or("").to_string();
    let mut body = preview_v.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("preview_digest");
    }
    let computed_digest = digest_value(&body).unwrap_or_default();
    let digest_matches = !recorded_digest.is_empty() && recorded_digest == computed_digest;
    let recorded_html = preview_v["preview_html_digest"].as_str().unwrap_or("").to_string();
    let computed_html = sha_str(preview_v["preview_html"].as_str().unwrap_or(""));
    let html_matches = !recorded_html.is_empty() && recorded_html == computed_html;
    let id_s = preview_v["id"].as_str().unwrap_or("").to_string();
    let mut id_body = body.clone();
    if let Some(o) = id_body.as_object_mut() {
        o.remove("id");
    }
    let content_hash = digest_value(&id_body).unwrap_or_default();
    let want_id = if content_hash.len() >= 16 { format!("prv_{}", &content_hash[..16]) } else { String::new() };
    let id_matches = !want_id.is_empty() && id_s == want_id;
    if !digest_matches {
        issues.push(issue("NF-PRV-021", "error", "$.preview_digest", format!("preview_digest 复算不符（记录 {recorded_digest}，复算 {computed_digest}）：预览内容被改"), "用 preview-build 重建；不要手改 items/text/html/摘要"));
    }
    if !html_matches {
        issues.push(issue("NF-PRV-021", "error", "$.preview_html_digest", format!("preview_html_digest 复算不符（记录 {recorded_html}，复算 {computed_html}）"), "用 preview-build 重建；不要手改 preview_html"));
    }
    if !id_matches {
        issues.push(issue("NF-PRV-021", "error", "$.id", format!("preview id 与 digest 不符（id={id_s}，应为 {want_id}）"), "用 preview-build 重建；id 必须是 prv_<preview_digest[..16]>"));
    }
    // 已记录的 error 级 issue 也参与 valid 判定（warning 不拦）
    if let Some(arr) = preview_v["issues"].as_array() {
        for it in arr {
            if it["severity"].as_str() == Some("error") {
                issues.push(it.clone());
            }
        }
    }
    let form_id = preview_v["form_id"].as_str().unwrap_or("").to_string();
    let title = preview_v["title"].as_str().unwrap_or("").to_string();
    let pformat = preview_v["export_parity"]["format"].as_str().unwrap_or("md").to_string();
    let stored_cap = preview_v["view"]["page_capacity"].as_i64();
    let recorded_aligned = preview_v["export_parity"]["aligned"].as_bool().unwrap_or(false);
    let recorded_expected = preview_v["export_parity"]["expected_text_digest"].as_str().unwrap_or("").to_string();
    let recorded_export = preview_v["export_parity"]["export_digest"].as_str().unwrap_or("").to_string();
    let recorded_preview_text = preview_v["export_parity"]["preview_text_digest"].as_str().unwrap_or("").to_string();
    // freshness + authoritative rebuilt view
    let mut freshness_checked = false;
    let mut stale = false;
    let mut current_artifact_digest: Option<String> = None;
    let mut current_preview_digest: Option<String> = None;
    let mut current_matches: Option<bool> = None;
    let mut rebuilt_parity: Option<Value> = None;
    let art_input_res: Option<Result<ArtInput, CoreError>> = if has_art_req { Some(resolve_artifact_input(req)) } else { None };
    let mut current_art: Option<ArtInput> = None;
    if let Some(r) = art_input_res {
        let ai = r?;
        let (_, adig, _) = validate_artifact(&ai.kind, &ai.doc)?;
        current_artifact_digest = Some(adig.clone());
        freshness_checked = true;
        let recorded_art = preview_v["artifact"]["digest"].as_str().unwrap_or("").to_string();
        if adig != recorded_art {
            stale = true;
            issues.push(issue("NF-PRV-022", "error", "$.artifact.digest", format!("preview 已过期 stale：artifact 当前 digest {adig} 与记录 {recorded_art} 不同"), "用当前 artifact 重新 preview-build；旧 preview 保留但不算当前"));
        }
        current_art = Some(ai);
    } else if let Some(rt) = root.as_deref() {
        let kind_s = preview_v["artifact"]["kind"].as_str().unwrap_or("");
        let id_s2 = preview_v["artifact"]["id"].as_str().unwrap_or("");
        match normalize_kind(kind_s) {
            Some(kind) if !id_s2.is_empty() => {
                match load_artifact_from_root(rt, kind, id_s2, None) {
                    Ok((doc, historical, rel)) => {
                        let (_, adig, _) = validate_artifact(kind, &doc)?;
                        current_artifact_digest = Some(adig.clone());
                        freshness_checked = true;
                        let recorded_art = preview_v["artifact"]["digest"].as_str().unwrap_or("").to_string();
                        if adig != recorded_art {
                            stale = true;
                            issues.push(issue("NF-PRV-022", "error", "$.artifact.digest", format!("preview 已过期 stale：root 当前 artifact digest {adig} 与记录 {recorded_art} 不同"), "用当前 artifact 重新 preview-build；旧 preview 保留但不算当前"));
                        }
                        current_art = Some(ArtInput { doc, kind: kind.to_string(), root: Some(rt.to_path_buf()), rel_path: Some(rel), historical });
                    }
                    Err(e) => {
                        freshness_checked = true;
                        issues.push(issue("NF-PRV-023", "error", "$.artifact", format!("root 中无法读取 preview 记录的 artifact：{} {}", e.code, e.message), "检查 --root/artifact 文件；缺失或损坏时不冒充当前"));
                    }
                }
            }
            _ => {}
        }
    }
    if let Some(ai) = current_art.as_ref() {
        // 只有能复现同样来源状态（给了 root 或原预览来源全是 unverified）时才对比 current_preview_digest，避免假 stale
        let all_unverified = preview_v["source_links"]
            .as_array()
            .map(|a| a.iter().all(|l| l["state"].as_str() == Some("unverified")))
            .unwrap_or(true);
        if root.is_some() || all_unverified {
            let cur = build_preview(&ai.doc, &ai.kind, Some(form_id.as_str()), ai.root.as_deref().or(root.as_deref()), Some(pformat.as_str()), stored_cap, ai.rel_path.as_deref(), ai.historical)?;
            let cdig = cur["preview_digest"].as_str().unwrap_or("").to_string();
            current_preview_digest = Some(cdig.clone());
            let same = cdig == recorded_digest;
            current_matches = Some(same);
            rebuilt_parity = Some(cur["export_parity"].clone());
            if !same && !stale {
                issues.push(issue("NF-PRV-021", "error", "$.preview_digest", format!("按当前/给定 artifact 重建 preview 的 digest {cdig} 与记录 {recorded_digest} 不同（内容被改或来源状态不符）"), "用 preview-build 重建；不手改预览"));
            }
        }
    }
    // 即使无法重建（无 artifact/root），也从存储的 preview items 重新渲染并真实导出比对（能检出被改文本与整体伪造）
    let items_arr = preview_v["items"].as_array().cloned().unwrap_or_default();
    let lines = build_lines(&form_id, &title, &items_arr);
    let md = render_markdown(&lines);
    let preview_norm = canonical_visible_text(&lines);
    let eff_format = if items_arr.is_empty() { "md" } else { pformat.as_str() };
    let stored_parity = compute_parity(&md, eff_format, &title, &preview_norm)?;
    let parity_authority = rebuilt_parity.unwrap_or_else(|| stored_parity.clone());
    let re_aligned = parity_authority["aligned"].as_bool().unwrap_or(false);
    let re_expected = parity_authority["expected_text_digest"].as_str().unwrap_or("").to_string();
    let re_export = parity_authority["export_digest"].as_str().unwrap_or("").to_string();
    let re_preview_text = parity_authority["preview_text_digest"].as_str().unwrap_or("").to_string();
    let digests_match = recorded_expected == re_expected && recorded_export == re_export && recorded_preview_text == re_preview_text;
    if !re_aligned {
        issues.push(issue("NF-PRV-025", "error", "$.export_parity", "重算的真实导出可见文本与预览可见文本不一致（aligned=false）", "看 export_parity.mismatch.first_diff；修文本/导出源，不改摘要"));
    }
    if !recorded_aligned {
        issues.push(issue("NF-PRV-025", "error", "$.export_parity.aligned", "记录 export_parity.aligned=false（预览未对齐导出，不算通过）", "修 parity 后重新 preview-build"));
    }
    if !digests_match {
        issues.push(issue("NF-PRV-021", "error", "$.export_parity", format!("记录的 export parity 摘要与重算不一致（expected {recorded_expected} vs {re_expected}；export {recorded_export} vs {re_export}；preview_text {recorded_preview_text} vs {re_preview_text}）"), "用 preview-build 重建；不要手改 items/parity 摘要"));
    }
    // source link anchors 内部一致性
    let top_links = preview_v["source_links"].as_array().cloned().unwrap_or_default();
    let mut seen_anchors: std::collections::BTreeSet<String> = std::collections::BTreeSet::new();
    let mut dup = false;
    for l in &top_links {
        let a = l["anchor"].as_str().unwrap_or("").to_string();
        if !seen_anchors.insert(a) {
            dup = true;
        }
    }
    if dup {
        issues.push(issue("NF-PRV-031", "error", "$.source_links", "source_links 中 anchor 重复（必须唯一）", "用 preview-build 重建"));
    }
    let mut dangling = false;
    for it in &items_arr {
        let ls = it["source_links"].as_array().cloned().unwrap_or_default();
        if ls.is_empty() {
            dangling = true;
        }
        for l in ls {
            if !seen_anchors.contains(l["anchor"].as_str().unwrap_or("")) {
                dangling = true;
            }
        }
    }
    if dangling {
        issues.push(issue("NF-PRV-031", "error", "$.items[].source_links", "有 item 缺 source_links 或 anchor 不在顶层 source_links（悬空）", "用 preview-build 重建；每项必须有 source_refs/source_links 且 anchor 可解析"));
    }
    // 来源状态（给了 root 才真实读源）
    if let Some(rt) = root.as_deref() {
        for (i, l) in top_links.iter().enumerate() {
            let kind = l["kind"].as_str().unwrap_or("");
            let rf = l["ref"].as_str().unwrap_or("");
            let digest = l["digest"].as_str().unwrap_or("");
            let path = l["path"].as_str().unwrap_or("");
            let version = l["version"].as_i64();
            let (state, _, _) = resolve_link(rt, kind, version, digest, path);
            if state != "fresh" {
                issues.push(issue("NF-PRV-023", "error", &format!("$.source_links[{i}]"), format!("来源 {} 状态 {state}（ref={rf} path={path}）：当前 digest 与记录不符或文件缺失", l["anchor"]), "检查 root/源文件或重新投影；不造假链接"));
            }
        }
    }
    let error_count = issues.iter().filter(|i| i["severity"].as_str() == Some("error")).count();
    let valid = schema_issues.is_empty() && digest_matches && html_matches && id_matches && re_aligned && recorded_aligned && digests_match && !stale && error_count == 0;
    let effective_aligned = re_aligned && recorded_aligned && digests_match && digest_matches && html_matches && id_matches && !stale && current_matches != Some(false);
    let mut ep = parity_authority;
    ep["aligned"] = json!(effective_aligned);
    ep["recomputed_aligned"] = json!(re_aligned);
    if !effective_aligned && ep["mismatch"].is_null() {
        ep["mismatch"] = json!({"path": "$.export_parity", "expected_text_digest": recorded_expected, "actual_text_digest": re_expected, "first_diff": {"at_char": 0, "expected": "", "actual": ""}});
    }
    ep["recorded_aligned"] = json!(recorded_aligned);
    ep["recorded_expected_text_digest"] = json!(recorded_expected);
    ep["recorded_export_digest"] = json!(recorded_export);
    ep["recorded_preview_text_digest"] = json!(recorded_preview_text);
    ep["digests_match"] = json!(digests_match);
    let mut report = json!({
        "schema": "nf-form-preview-verify/1",
        "preview_id": preview_v["id"].clone(), "form_id": preview_v["form_id"].clone(), "artifact": preview_v["artifact"].clone(),
        "valid": valid, "stale": stale, "freshness_checked": freshness_checked,
        "preview_digest_recorded": recorded_digest, "preview_digest_computed": computed_digest, "preview_digest_matches": digest_matches,
        "preview_html_digest_recorded": recorded_html, "preview_html_digest_computed": computed_html, "preview_html_digest_matches": html_matches,
        "id_matches": id_matches,
        "export_parity": ep,
        "current_preview_digest": current_preview_digest, "current_matches": current_matches,
        "current_artifact_digest": current_artifact_digest,
        "issues": issues
    });
    let d = digest_value(&report).unwrap_or_default();
    report["verify_digest"] = json!(d);
    Ok((0, report))
}

pub fn preview_build_op(req: &Value) -> OpOutcome {
    handle_build(req)
}

pub fn preview_show_op(req: &Value) -> OpOutcome {
    handle_build(req)
}

pub fn preview_verify_op(req: &Value) -> OpOutcome {
    verify_preview(req)
}

pub fn preview_source_op(req: &Value) -> OpOutcome {
    resolve_source_op(req)
}
