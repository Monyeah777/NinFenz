//! V6-54 最小读集路由（nf-reading-set/1 · 路由索引 · gate · citations）。
//!
//! - 最小读集：按 V6-45 槽位任务的 file refs / 挂接约束包 / 声明路由索引（reading-index.json）与 needs
//!   选取最小必备文档与资产（不是全仓）：每项 id/kind/path/digest/why/required/role/source/tokens。
//!   why 逐项写明“哪条需求 → 哪项”（task.input_refs[i] / task.context_refs[i] / task.constraint_packs[i] / route rid）。
//! - 可复现：reading_set_digest=sha256(canonical({schema,task_id,task_digest,slot,needs,route_index,matched_routes,
//!   items,optional,skipped,token_estimate}))；id=rd_<digest[:16]>；at/by 不进摘要。同 task/needs/index → 同 digest；
//!   文件内容变 → 项 digest 与 reading_set_digest 变（旧门禁 stale）。
//! - 最小性：只收 task 的 file refs、pinned 约束包文件、被声明路由 when 命中的条目；非 file refs 不假装成文本，进 skipped。
//!   重复引用同文件合并 why（同 path 不同 id → 冲突）；缺 required 文件/digest 不符 → build fail-closed；optional 缺失跳过并记录。
//! - gate：校验 required items 存在/可读/digest 匹配/路径安全；缺/坏/stale/无读集/读集无效 → allowed=false、status=blocked、
//!   missing[]+issues[]+fix（fail-closed）；全过且至少 1 个 required item → allowed=true。只读零写。
//! - cites：output.citations（或显式 citations）只能引用读集 items/optional 的 item id；unknown/not_included → issue；
//!   报告 cited/unused/by_item/counts；空引用合法（must cite 由约束包/V6-45 管），不伪造已读。
//! - 持久化/挂接（显式写 op，fs_write+edit+consent+confirm+reason）：save 存 <root>/reading-sets/<id>.json（不可变，同摘要幂等）；
//!   attach 写 <root>/reading-set-attachments/<task_id>.json（任务→读集指针；attachment_digest=整条记录去掉 digest 的摘要；换读集需再次显式 confirm+reason）。
//! - 与 V6-51 local-model run 最小接线：若请求给 reading_set_id 或任务已有 attach 指针，则 run 前必须过 gate（allowed=true），
//!   否则 NF-LMP-047 零写、不调用本地 provider；只读/失败语义沿用 V6-51。未挂接的旧任务保持旧行为（如实记为偏差）。
//! - 无 eval、无脚本执行、无网络；sha256 不加签（能重算摘要并同步改 id 的恶意者不在防护内）。

use crate::canonical::{canonical_string_allow_float, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const SET_SCHEMA: &str = "nf-reading-set";
pub const INDEX_SCHEMA: &str = "nf-reading-route-index";
pub const VERIFY_SCHEMA: &str = "nf-reading-set-verify";
pub const GATE_SCHEMA: &str = "nf-reading-set-gate";
pub const CITES_SCHEMA: &str = "nf-reading-set-cites";
pub const LIST_SCHEMA: &str = "nf-reading-set-list";
pub const OPERATION_SCHEMA: &str = "nf-reading-set-operation";
pub const ATTACHMENT_SCHEMA: &str = "nf-reading-set-attachment";

pub const SETS_DIR: &str = "reading-sets";
pub const ATTACHMENTS_DIR: &str = "reading-set-attachments";
pub const DEFAULT_INDEX: &str = "reading-index.json";
pub const TOKEN_METHOD: &str = "nf-char-ceil-div4";
pub const TOKEN_VERSION: &str = "1";
pub const MAX_ITEM_BYTES: usize = 8 * 1024 * 1024;
pub const MAX_ITEMS: usize = 256;

const SET_DIGEST_FIELDS: [&str; 11] = ["schema", "task_id", "task_digest", "slot", "needs", "route_index",
    "matched_routes", "items", "optional", "skipped", "token_estimate"];
const INDEX_DIGEST_FIELDS: [&str; 4] = ["schema", "id", "routes", "description"];

fn err(code: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message)
}

fn err_at(code: &str, path: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message).at(path)
}

fn sv<'a>(v: &'a Value, k: &str) -> &'a str {
    v.get(k).and_then(Value::as_str).unwrap_or("")
}

fn dg(v: &Value) -> String {
    sha256_hex(canonical_string_allow_float(v).as_bytes())
}

fn now_iso() -> String {
    crate::runtime_variables::now_iso()
}

fn ipath(p: &str) -> String {
    if p.is_empty() { "$".to_string() } else { p.to_string() }
}

fn issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "path": ipath(path), "message": message.into(), "fix": fix.into()})
}

fn valid_rd_id(s: &str) -> bool {
    s.len() == 19 && s.starts_with("rd_") && s[3..].bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

fn valid_id(s: &str) -> bool {
    let b = s.as_bytes();
    b.len() >= 2 && b.len() <= 64 && b[0].is_ascii_lowercase()
        && b.iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'_')
}

fn safe_rel_path(p: &str) -> bool {
    if p.is_empty() || p.len() > 240 || p.contains('\\') || p.contains(':') || p.starts_with('/') {
        return false;
    }
    let path = Path::new(p);
    let mut any = false;
    for c in path.components() {
        match c {
            Component::Normal(s) if !s.is_empty() => any = true,
            _ => return false,
        }
    }
    any
}

fn tokens_for_bytes(bytes: &[u8]) -> u64 {
    let n = String::from_utf8_lossy(bytes).chars().count() as u64;
    if n == 0 { 0 } else { (n + 3) / 4 }
}

fn classify_kind(p: &str) -> &'static str {
    let ext = p.rsplit('.').next().unwrap_or("").to_ascii_lowercase();
    match ext.as_str() {
        "png" | "jpg" | "jpeg" | "gif" | "webp" | "svg" | "pdf" | "docx" | "xlsx" | "pptx" | "zip"
        | "csv" | "tsv" | "mp3" | "wav" | "mp4" | "bin" | "dat" => "asset",
        _ => "document",
    }
}

fn self_check(schema: &str, value: &Value) -> Result<(), CoreError> {
    let issues = validate(schema, value);
    if let Some(i) = issues.first() {
        return Err(err("NF-RDS-060", format!("内部 schema 自检失败（{schema}）：{} @ {}", i.message, ipath(&i.path))));
    }
    Ok(())
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    let raw = req.get("root").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-RDS-001", "$.root", "缺必填字段 root（NF Studio 数据根）"))?;
    Ok(PathBuf::from(raw))
}

fn opt_root(req: &Value) -> Result<Option<PathBuf>, CoreError> {
    match req.get("root") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(Some(PathBuf::from(s.trim()))),
        _ => Err(err_at("NF-RDS-001", "$.root", "root 必须是非空 string")),
    }
}

fn opt_str(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.clone())),
        Some(_) => Err(err_at("NF-RDS-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn reject_unknown(req: &Value, allowed: &[&str]) -> Result<(), CoreError> {
    if let Some(o) = req.as_object() {
        for k in o.keys() {
            if !allowed.contains(&k.as_str()) {
                return Err(err_at("NF-RDS-001", &format!("$.{k}"), format!("不接受字段 {k}（只允许 {}）", allowed.join("/")))
                    .with_fix(format!("只传 {} 中的字段", allowed.join("/"))));
            }
        }
    }
    Ok(())
}

fn write_gate(req: &Value, op: &str) -> Result<(String, String, String), CoreError> {
    let confirm = req.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm {
        return Err(err_at("NF-RDS-012", "$.confirm", format!("{op} 被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写"))
            .with_fix("显式同意写入后加 --confirm（MCP 另需 consent=true + edit grant）并给 --reason；缺 confirm 一律零写"));
    }
    let reason = req.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-RDS-013", "$.reason", format!("{op} 被拒绝：--reason 为空（写盘需显式原因）；零写"))
            .with_fix("给非空 --reason 说明为什么保存/挂接读集；空 reason 零写"));
    }
    let by = req.get("by").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).unwrap_or("local").to_string();
    let at = opt_str(req, "at")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).unwrap_or_else(now_iso);
    Ok((by, at, reason))
}

fn atomic_write(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err("NF-RDS-011", format!("创建目录失败（{}）：{e}", dir.display())));
    }
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-rds-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-RDS-011", format!("写临时文件失败（{}）：{e}", tmp.display())));
    }
    match fs::rename(&tmp, path) {
        Ok(_) => Ok(()),
        Err(first) => {
            if path.exists() {
                let _ = fs::remove_file(path);
                match fs::rename(&tmp, path) {
                    Ok(_) => Ok(()),
                    Err(e) => { let _ = fs::remove_file(&tmp); Err(err("NF-RDS-011", format!("落盘失败（{}）：{e}", path.display()))) }
                }
            } else {
                let _ = fs::remove_file(&tmp);
                Err(err("NF-RDS-011", format!("落盘失败（{}）：{first}", path.display())))
            }
        }
    }
}

// ================================================================ route index

fn index_digest_of(v: &Value) -> String {
    let mut m = Map::new();
    if let Some(o) = v.as_object() {
        for k in INDEX_DIGEST_FIELDS {
            if let Some(x) = o.get(k) { m.insert(k.to_string(), x.clone()); }
        }
    }
    dg(&Value::Object(m))
}

fn check_route_index(v: &Value) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    for i in validate(INDEX_SCHEMA, v) {
        out.push(issue("NF-RDS-017", &i.path, format!("nf-reading-route-index/1 不合法：{}", i.message), "按 app/schema/nf-reading-route-index.schema.json 修路由索引（id/routes/when/items）"));
    }
    if !out.is_empty() {
        return out;
    }
    let routes = v.get("routes").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut route_ids: BTreeSet<String> = BTreeSet::new();
    let mut item_defs: BTreeMap<String, (String, String, String, bool)> = BTreeMap::new();
    for (ri, r) in routes.iter().enumerate() {
        let rp = format!("$.routes[{ri}]");
        let rid = sv(r, "id").to_string();
        if !route_ids.insert(rid.clone()) {
            out.push(issue("NF-RDS-017", &format!("{rp}.id"), format!("路由 id 重复：{rid}"), "每个 route id 唯一"));
        }
        if let Some(ws) = r.get("when").and_then(Value::as_object) {
            if ws.is_empty() {
                out.push(issue("NF-RDS-017", &format!("{rp}.when"), "when 不能为空对象（空 when 会无条件命中所有任务，可能把全仓塞给模型）；要基础路由请写明确条件（如 task_kind=slot_task）", "给 when 至少一个条件：task_kind/form_id/unit_id/template_id/capabilities_any"));
            }
        }
        let items = r.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
        let mut route_paths: BTreeSet<String> = BTreeSet::new();
        for (ii, it) in items.iter().enumerate() {
            let ip = format!("{rp}.items[{ii}]");
            let id = sv(it, "id");
            let kind = sv(it, "kind");
            let path = sv(it, "path");
            let role = sv(it, "role");
            let req = it.get("required").and_then(Value::as_bool).unwrap_or(true);
            if !safe_rel_path(path) {
                out.push(issue("NF-RDS-016", &format!("{ip}.path"), format!("path 不是 root 内安全相对路径（不得以 / 开头、不得含 \\\\ 或 :、不得有 .. 组件）：{path:?}"), "改成 root 内相对路径（如 guides/agent_start.md）"));
            }
            if !route_paths.insert(path.to_string()) {
                out.push(issue("NF-RDS-017", &format!("{ip}.path"), format!("同一路由内 path 重复：{path}"), "同一路由同一文件只保留一个 item"));
            }
            let tuple = (kind.to_string(), path.to_string(), role.to_string(), req);
            if let Some(old) = item_defs.get(id) {
                if old != &tuple {
                    out.push(issue("NF-RDS-017", &format!("{ip}.id"), format!("item id {id} 在不同路由里定义冲突（kind/path/role/required 必须一致才可复用）"), "让同 id 的路由项指向同一文件与角色；否则换唯一 id"));
                }
            } else {
                item_defs.insert(id.to_string(), tuple);
            }
        }
    }
    out
}

fn parse_index_value(v: &Value) -> Result<Value, CoreError> {
    let issues = check_route_index(v);
    if let Some(i) = issues.first() {
        return Err(CoreError::new(sv(i, "code")).with_message(format!("路由索引不合法：{}", sv(i, "message")))
            .at(sv(i, "path")).with_fix(sv(i, "fix")));
    }
    Ok(v.clone())
}

fn load_index(root: &Path, req: &Value) -> Result<Option<(Value, String)>, CoreError> {
    let inline = req.get("index");
    let path_opt = opt_str(req, "index_path")?;
    if inline.is_some() && path_opt.is_some() {
        return Err(err_at("NF-RDS-001", "$.index", "index 与 index_path 只能给一个").with_fix("内联 index 或 root 相对 index_path 二选一；省略则尝试 <root>/reading-index.json"));
    }
    if let Some(iv) = inline {
        if !iv.is_object() {
            return Err(err_at("NF-RDS-001", "$.index", "index 必须是 nf-reading-route-index/1 对象"));
        }
        let idx = parse_index_value(iv)?;
        let d = index_digest_of(&idx);
        return Ok(Some((idx, d)));
    }
    let rel = match path_opt {
        Some(s) => {
            let s = s.trim().to_string();
            if !safe_rel_path(&s) {
                return Err(err_at("NF-RDS-016", "$.index_path", format!("index_path 不是安全 root 相对路径：{s:?}")).with_fix("给 root 内相对路径，如 reading-index.json"));
            }
            s
        }
        None => {
            if !root.join(DEFAULT_INDEX).is_file() { return Ok(None); }
            DEFAULT_INDEX.to_string()
        }
    };
    let p = root.join(&rel);
    let bytes = fs::read(&p).map_err(|e| err_at("NF-RDS-025", "$.index_path", format!("读取路由索引 {rel} 失败：{e}")).with_fix("把声明的路由索引放到 root 内该路径，或省略 index_path 使用 reading-index.json"))?;
    if bytes.len() > MAX_ITEM_BYTES {
        return Err(err_at("NF-RDS-023", "$.index_path", format!("路由索引 {rel} 过大（{} 字节 > {MAX_ITEM_BYTES}）", bytes.len())).with_fix("拆分或精简路由索引"));
    }
    let v: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-RDS-017", "$.index_path", format!("路由索引 {rel} 不是合法 JSON：{e}")).with_fix("修 JSON 语法后重试；不要写脚本/eval"))?;
    let idx = parse_index_value(&v)?;
    let d = index_digest_of(&idx);
    Ok(Some((idx, d)))
}

fn describe_when(when: &Value) -> String {
    let mut bits: Vec<String> = Vec::new();
    if let Some(o) = when.as_object() {
        for k in ["task_kind", "form_id", "unit_id", "template_id", "capabilities_any"] {
            if let Some(v) = o.get(k) {
                if let Some(a) = v.as_array() {
                    bits.push(format!("{k}=[{}]", a.iter().filter_map(Value::as_str).collect::<Vec<_>>().join(",")));
                } else if let Some(s) = v.as_str() {
                    bits.push(format!("{k}={s}"));
                }
            }
        }
    }
    bits.join(",")
}

fn when_matches(when: &Value, slot: &Value, needs: &Value, caps: &BTreeSet<String>) -> bool {
    if let Some(v) = when.get("task_kind").and_then(Value::as_str) {
        if v != sv(needs, "task_kind") { return false; }
    }
    if let Some(v) = when.get("form_id").and_then(Value::as_str) {
        if v != sv(slot, "form_id") { return false; }
    }
    if let Some(v) = when.get("unit_id").and_then(Value::as_str) {
        if v != sv(slot, "unit_id") { return false; }
    }
    if let Some(v) = when.get("template_id").and_then(Value::as_str) {
        if v != sv(slot, "template_id") { return false; }
    }
    if let Some(arr) = when.get("capabilities_any").and_then(Value::as_array) {
        if !arr.iter().any(|x| x.as_str().map(|s| caps.contains(s)).unwrap_or(false)) { return false; }
    }
    true
}

// ================================================================ set model

fn set_digest_of(v: &Value) -> String {
    let mut m = Map::new();
    if let Some(o) = v.as_object() {
        for k in SET_DIGEST_FIELDS {
            if let Some(x) = o.get(k) { m.insert(k.to_string(), x.clone()); }
        }
    }
    dg(&Value::Object(m))
}

fn check_reading_set(v: &Value) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    for i in validate(SET_SCHEMA, v) {
        out.push(issue("NF-RDS-030", &i.path, format!("nf-reading-set/1 不合法：{}", i.message), "按 app/schema/nf-reading-set.schema.json 修；不要手改 reading-sets/*.json；用 reading-set build/save 重新生成"));
    }
    if !out.is_empty() {
        return out;
    }
    let recomputed = set_digest_of(v);
    if sv(v, "reading_set_digest") != recomputed {
        out.push(issue("NF-RDS-031", "$.reading_set_digest", format!("reading_set_digest 复算不符（声明 {}，复算 {recomputed}）：读集被改/损坏", sv(v, "reading_set_digest")), "不要手改 reading-sets/*.json；重新 reading-set build/save（文件改动后重新 build）"));
    }
    let want_id = format!("rd_{}", &recomputed[..16.min(recomputed.len())]);
    if sv(v, "id") != want_id {
        out.push(issue("NF-RDS-031", "$.id", format!("读集 id 与 reading_set_digest 不符（声明 {}，期望 {want_id}）", sv(v, "id")), "不要手改 id；重新 reading-set build/save"));
    }
    let items = v.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
    let optional = v.get("optional").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut sum_req: u64 = 0;
    let mut sum_opt: u64 = 0;
    for (label, arr, required_flag) in [("items", &items, true), ("optional", &optional, false)] {
        for (i, it) in arr.iter().enumerate() {
            let p = format!("$.{label}[{i}]");
            let id = sv(it, "id").to_string();
            if !seen.insert(id.clone()) {
                out.push(issue("NF-RDS-032", &format!("{p}.id"), format!("item id 重复：{id}（items 与 optional 统一唯一）"), "给重复项换唯一 id；读集里每个 id 只能出现一次"));
            }
            if it.get("required").and_then(Value::as_bool) != Some(required_flag) {
                out.push(issue("NF-RDS-032", &format!("{p}.required"), format!("{label} 项的 required 必须是 {required_flag}（items=必备，optional=可选）"), "用 reading-set build 生成；不要手改 required"));
            }
            let path = sv(it, "path");
            if !safe_rel_path(path) {
                out.push(issue("NF-RDS-032", &format!("{p}.path"), format!("item path 不是安全 root 相对路径：{path:?}"), "改成 root 内相对路径；拒绝绝对路径、..、反斜杠与盘符"));
            }
            let t = it.get("tokens").and_then(Value::as_u64).unwrap_or(0);
            if required_flag { sum_req = sum_req.saturating_add(t); } else { sum_opt = sum_opt.saturating_add(t); }
        }
    }
    if let Some(te) = v.get("token_estimate") {
        let r = te.get("required").and_then(Value::as_u64).unwrap_or(u64::MAX);
        let o = te.get("optional").and_then(Value::as_u64).unwrap_or(u64::MAX);
        let t = te.get("total").and_then(Value::as_u64).unwrap_or(u64::MAX);
        if r != sum_req || o != sum_opt || t != sum_req.saturating_add(sum_opt) {
            out.push(issue("NF-RDS-033", "$.token_estimate", format!("token_estimate 与逐项 tokens 不一致（声明 required={r} optional={o} total={t}；逐项求和 required={sum_req} optional={sum_opt}）"), "用 reading-set build 重算 token_estimate；不要手改"));
        }
    }
    out
}

fn load_stored_set(root: &Path, id: &str) -> Result<Value, CoreError> {
    if !valid_rd_id(id) {
        return Err(err_at("NF-RDS-001", "$.reading_set_id", format!("reading_set_id 非法：{id:?}（应为 rd_<16 位小写 hex>）")).with_fix("给 rd_<16hex>；用 reading-set build 返回的 id"));
    }
    let rel = format!("{SETS_DIR}/{id}.json");
    let p = root.join(SETS_DIR).join(format!("{id}.json"));
    if !p.is_file() {
        return Err(err_at("NF-RDS-004", "$.reading_set_id", format!("读集 {id} 不存在（{rel} 未找到）；先 reading-set build + save，或用 reading-set list 查看已存读集"))
            .with_fix(format!("用 nf reading-set build ... 得到读集后 nf reading-set save --root D --set <file> --confirm --reason R，再传 --set-id {id}")));
    }
    let bytes = fs::read(&p).map_err(|e| err_at("NF-RDS-040", "$.reading_set_id", format!("读取读集 {rel} 失败：{e}")).with_fix("检查 reading-sets 权限/恢复文件"))?;
    let v: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-RDS-040", "$.reading_set_id", format!("读集 {rel} 不是合法 JSON（被改/损坏）：{e}")).with_fix("不要手改 reading-sets/*.json；重新 reading-set build/save"))?;
    let issues = check_reading_set(&v);
    if let Some(i) = issues.first() {
        return Err(CoreError::new("NF-RDS-040").with_message(format!("读集 {id} 复核不过：{}", sv(i, "message"))).at(sv(i, "path")).with_fix(sv(i, "fix")));
    }
    if sv(&v, "id") != id {
        return Err(err_at("NF-RDS-040", "$.reading_set_id", format!("文件名 {id}.json 与读集内 id {} 不符（被改名/移动）", sv(&v, "id"))).with_fix("恢复原文件名 <id>.json；不要手改 reading-sets"));
    }
    Ok(v)
}

struct ItemBuilder {
    id: String,
    kind: String,
    path: String,
    digest: String,
    whys: Vec<String>,
    required: bool,
    role: String,
    source: String,
    source_digest: Option<String>,
    tokens: u64,
}

impl ItemBuilder {
    fn to_json(&self) -> Value {
        let mut m = Map::new();
        m.insert("id".into(), json!(self.id));
        m.insert("kind".into(), json!(self.kind));
        m.insert("path".into(), json!(self.path));
        m.insert("digest".into(), json!(self.digest));
        m.insert("why".into(), json!(self.whys.join("; ")));
        m.insert("required".into(), json!(self.required));
        m.insert("role".into(), json!(self.role));
        m.insert("source".into(), json!(self.source));
        if let Some(sd) = &self.source_digest { m.insert("source_digest".into(), json!(sd)); }
        m.insert("tokens".into(), json!(self.tokens));
        Value::Object(m)
    }
}

fn insert_item(items: &mut Vec<ItemBuilder>, by_id: &mut BTreeMap<String, usize>, by_path: &mut BTreeMap<String, usize>,
               cand: ItemBuilder, merge_same_path: bool) -> Result<(), CoreError> {
    if let Some(&idx) = by_id.get(&cand.id) {
        let ex = &mut items[idx];
        if ex.path != cand.path || ex.kind != cand.kind || ex.digest != cand.digest || ex.required != cand.required || ex.role != cand.role {
            return Err(err_at("NF-RDS-014", "$.items", format!("item id {} 冲突：同一 id 被不同 kind/path/digest/role/required 复用（已有 {} / {}，新 {} / {}）", cand.id, ex.kind, ex.path, cand.kind, cand.path))
                .with_fix("让读集项 id 唯一；同一 id 只能指向同一文件与角色"));
        }
        for w in cand.whys { if !ex.whys.contains(&w) { ex.whys.push(w); } }
        if ex.source_digest.is_none() { ex.source_digest = cand.source_digest; }
        return Ok(());
    }
    if let Some(&idx) = by_path.get(&cand.path) {
        let ex = &mut items[idx];
        if merge_same_path && ex.digest == cand.digest && ex.required == cand.required {
            for w in cand.whys { if !ex.whys.contains(&w) { ex.whys.push(w); } }
            return Ok(());
        }
        return Err(err_at("NF-RDS-015", "$.items", format!("同一 path {} 被不同 item id 指向（已有 {}，新 {}；digest 是否一致：{}）", cand.path, ex.id, cand.id, ex.digest == cand.digest))
            .with_fix("每个文件只保留一个读集 item id；让路由索引复用已有 id，或删掉重复项"));
    }
    let idx = items.len();
    by_id.insert(cand.id.clone(), idx);
    by_path.insert(cand.path.clone(), idx);
    items.push(cand);
    Ok(())
}

fn read_item_file(root: &Path, rel: &str, required: bool) -> Result<Option<(Vec<u8>, String)>, CoreError> {
    let p = root.join(rel);
    match fs::read(&p) {
        Err(e) => {
            if required {
                Err(err_at("NF-RDS-020", "$.items", format!("必读项文件缺失/不可读：{rel}（{e}）；requird item 不能缺席，读集未生成"))
                    .with_fix(format!("把文件放回 root 内 {rel} 或修 task ref/路由路径；或不要把它声明为 required")))
            } else {
                Ok(None)
            }
        }
        Ok(bytes) => {
            if bytes.len() > MAX_ITEM_BYTES {
                if required {
                    Err(err_at("NF-RDS-023", "$.items", format!("必读项文件过大：{rel}（{} 字节 > {MAX_ITEM_BYTES}）；拒绝把大文件塞进读集", bytes.len()))
                        .with_fix("把必要内容拆成较小的读集文档；或不要把它声明为必读项"))
                } else {
                    Ok(None)
                }
            } else {
                let d = sha256_hex(&bytes);
                Ok(Some((bytes, d)))
            }
        }
    }
}

fn parse_needs(req: &Value, task: &Value) -> Result<(Value, BTreeSet<String>), CoreError> {
    let mut task_kind = "slot_task".to_string();
    let mut req_caps: Vec<String> = Vec::new();
    let mut route_ids: Vec<String> = Vec::new();
    let mut include_optional = true;
    let mut max_tokens: Option<u64> = None;
    if let Some(nv) = req.get("needs") {
        let o = nv.as_object().ok_or_else(|| err_at("NF-RDS-001", "$.needs", "needs 必须是 object（task_kind?/capabilities?/route_ids?/include_optional?/max_tokens?）"))?;
        for k in o.keys() {
            if !["task_kind", "capabilities", "route_ids", "include_optional", "max_tokens"].contains(&k.as_str()) {
                return Err(err_at("NF-RDS-001", &format!("$.needs.{k}"), format!("needs 不接受字段 {k}（只允许 task_kind/capabilities/route_ids/include_optional/max_tokens）")));
            }
        }
        if let Some(tk) = o.get("task_kind") {
            let s = tk.as_str().ok_or_else(|| err_at("NF-RDS-001", "$.needs.task_kind", "task_kind 必须是 string"))?;
            if !valid_id(s) || s.len() > 40 { return Err(err_at("NF-RDS-001", "$.needs.task_kind", format!("task_kind 非法：{s:?}（^[a-z][a-z0-9_]{{1,39}}$）"))); }
            task_kind = s.to_string();
        }
        if let Some(cv) = o.get("capabilities") {
            let arr = cv.as_array().ok_or_else(|| err_at("NF-RDS-001", "$.needs.capabilities", "capabilities 必须是 string 数组"))?;
            if arr.len() > 64 { return Err(err_at("NF-RDS-001", "$.needs.capabilities", "capabilities 最多 64 项")); }
            for (i, c) in arr.iter().enumerate() {
                let s = c.as_str().ok_or_else(|| err_at("NF-RDS-001", &format!("$.needs.capabilities[{i}]"), "capability 必须是 string"))?;
                if !valid_id(s) || s.len() > 48 { return Err(err_at("NF-RDS-001", &format!("$.needs.capabilities[{i}]"), format!("capability 非法：{s:?}"))); }
                req_caps.push(s.to_string());
            }
        }
        if let Some(rv) = o.get("route_ids") {
            let arr = rv.as_array().ok_or_else(|| err_at("NF-RDS-001", "$.needs.route_ids", "route_ids 必须是 string 数组"))?;
            if arr.len() > 64 { return Err(err_at("NF-RDS-001", "$.needs.route_ids", "route_ids 最多 64 项")); }
            for (i, c) in arr.iter().enumerate() {
                let s = c.as_str().ok_or_else(|| err_at("NF-RDS-001", &format!("$.needs.route_ids[{i}]"), "route id 必须是 string"))?;
                if !valid_id(s) { return Err(err_at("NF-RDS-001", &format!("$.needs.route_ids[{i}]"), format!("route id 非法：{s:?}"))); }
                route_ids.push(s.to_string());
            }
        }
        if let Some(iv) = o.get("include_optional") {
            include_optional = iv.as_bool().ok_or_else(|| err_at("NF-RDS-001", "$.needs.include_optional", "include_optional 必须是 boolean"))?;
        }
        if let Some(mv) = o.get("max_tokens") {
            let n = mv.as_u64().ok_or_else(|| err_at("NF-RDS-001", "$.needs.max_tokens", "max_tokens 必须是非负整数"))?;
            if n > 10_000_000 { return Err(err_at("NF-RDS-001", "$.needs.max_tokens", "max_tokens 过大（> 10000000）")); }
            max_tokens = Some(n);
        }
    }
    if let Some(arr) = task.get("provider_needs").and_then(|p| p.get("required_capabilities")).and_then(Value::as_array) {
        for c in arr {
            if let Some(s) = c.as_str() { req_caps.push(s.to_string()); }
        }
    }
    let cap_set: BTreeSet<String> = req_caps.into_iter().collect();
    let route_set: BTreeSet<String> = route_ids.into_iter().collect();
    let mut m = Map::new();
    m.insert("task_kind".into(), json!(task_kind));
    m.insert("capabilities".into(), json!(cap_set.iter().cloned().collect::<Vec<_>>()));
    m.insert("route_ids".into(), json!(route_set.iter().cloned().collect::<Vec<_>>()));
    m.insert("include_optional".into(), json!(include_optional));
    if let Some(n) = max_tokens { m.insert("max_tokens".into(), json!(n)); }
    Ok((Value::Object(m), cap_set))
}

// ================================================================ build

pub fn reading_set_build_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-RDS-001", "reading-set-build 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "task_id", "task", "needs", "index", "index_path", "at", "by"])?;
    let root = req_root(req)?;
    let root_str = root.to_string_lossy().replace('\\', "/");
    let by = req.get("by").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).unwrap_or("local").to_string();
    let at = opt_str(req, "at")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).unwrap_or_else(now_iso);
    let task_id = opt_str(req, "task_id")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    let task_inline = req.get("task");
    if task_id.is_some() == task_inline.is_some() {
        return Err(err_at("NF-RDS-001", "$.task_id", "task_id 与 task 必须且只能给一个（V6-45 已存任务或内联 nf-slot-task/1）").with_fix("用 --task-id st_… 或 --task-file task.json 二选一"));
    }
    let task: Value = if let Some(tid) = &task_id {
        let res = crate::slot_task::slot_task_show_op(&json!({"root": root_str, "task_id": tid}))
            .map_err(|e| CoreError::new("NF-RDS-003").with_message(format!("读取 V6-45 槽位任务 {tid} 失败：{}", e.message)).at("$.task_id").with_fix(e.fix))?;
        res.1.get("task").cloned().unwrap_or(Value::Null)
    } else {
        let tv = task_inline.cloned().unwrap_or(Value::Null);
        let res = crate::slot_task::slot_task_validate_op(&json!({"root": root_str, "task": tv}))
            .map_err(|e| CoreError::new("NF-RDS-003").with_message(format!("校验内联 V6-45 任务失败：{}", e.message)).at("$.task").with_fix(e.fix))?;
        let rep = res.1;
        if rep.get("valid").and_then(Value::as_bool) != Some(true) {
            let first = rep.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
            return Err(err_at("NF-RDS-003", "$.task", format!("内联 V6-45 任务不合法：{} @ {}", sv(&first, "message"), sv(&first, "path")))
                .with_fix(if sv(&first, "fix").is_empty() { "先用 nf slot-task validate 修任务".to_string() } else { sv(&first, "fix").to_string() }));
        }
        rep.get("task").cloned().unwrap_or(Value::Null)
    };
    let task_id_s = sv(&task, "id").to_string();
    let task_digest = sv(&task, "task_digest").to_string();
    if task_id_s.is_empty() || task_digest.len() != 64 {
        return Err(err_at("NF-RDS-003", "$.task", "任务缺合法 id/task_digest；拒绝生成读集"));
    }
    let slot = task.get("slot").cloned().unwrap_or(Value::Null);
    let (needs, caps) = parse_needs(req, &task)?;
    let include_optional = needs.get("include_optional").and_then(Value::as_bool).unwrap_or(true);
    let route_filter: BTreeSet<String> = needs.get("route_ids").and_then(Value::as_array).map(|a| a.iter().filter_map(Value::as_str).map(str::to_string).collect()).unwrap_or_default();

    let (index_opt, index_digest_opt) = match load_index(&root, req)? { Some((a, b)) => (Some(a), Some(b)), None => (None, None) };
    let mut route_index: Value = Value::Null;
    if let (Some(idx), Some(dig)) = (&index_opt, &index_digest_opt) {
        route_index = json!({"id": sv(idx, "id"), "digest": dig});
    }
    let mut matched_routes: Vec<String> = Vec::new();
    let mut skipped: Vec<Value> = Vec::new();
    if let Some(idx) = &index_opt {
        let routes = idx.get("routes").and_then(Value::as_array).cloned().unwrap_or_default();
        let known: BTreeSet<String> = routes.iter().map(|r| sv(r, "id").to_string()).collect();
        for rid in &route_filter {
            if !known.contains(rid) {
                return Err(err_at("NF-RDS-018", "$.needs.route_ids", format!("route_ids 指定了不存在的路由 {rid:?}（索引 {} 没有该 route）", sv(idx, "id")))
                    .with_fix("用 reading-index.json 里实际声明的 route id；或删掉 route_ids 让 when 自动匹配"));
            }
        }
    } else if !route_filter.is_empty() {
        return Err(err_at("NF-RDS-018", "$.needs.route_ids", format!("route_ids 非空（{}）但当前没有路由索引（root/reading-index.json 不存在、未给 index/index_path）", route_filter.iter().cloned().collect::<Vec<_>>().join(",")))
            .with_fix("放 <root>/reading-index.json，或用 --index/--index-path 提供声明的 nf-reading-route-index/1；或删掉 route_ids"));
    }

    let mut items: Vec<ItemBuilder> = Vec::new();
    let mut by_id: BTreeMap<String, usize> = BTreeMap::new();
    let mut by_path: BTreeMap<String, usize> = BTreeMap::new();

    // 1) task file refs: input_refs
    let mut in_idx = 0usize;
    for (i, r) in task.get("input_refs").and_then(Value::as_array).cloned().unwrap_or_default().iter().enumerate() {
        let kind = sv(r, "kind");
        let id = sv(r, "id");
        if kind != "file" {
            skipped.push(json!({"field": format!("input_refs[{i}]"), "id": id, "kind": kind, "reason": "non_file_ref_kind",
                "message": "非 file 引用不直接物化为读集项；由槽位/路由索引声明其读面"}));
            continue;
        }
        if !safe_rel_path(id) {
            return Err(err_at("NF-RDS-016", &format!("$.task.input_refs[{i}].id"), format!("file ref id 不是 root 内安全相对路径：{id:?}")).with_fix("改成 root 内相对路径（如 inputs/brief.md）；拒绝绝对路径/.. /反斜杠/盘符"));
        }
        let declared = sv(r, "digest");
        let (bytes, actual) = read_item_file(&root, id, true)?.ok_or_else(|| err("NF-RDS-020", format!("必读文件不可用：{id}")))?;
        if actual != declared {
            return Err(err_at("NF-RDS-022", &format!("$.task.input_refs[{i}].digest"), format!("task.input_refs[{i}] 指向 file {id}，但声明 digest {declared} ≠ 当前字节 sha256 {actual}（陈旧/不符）"))
                .with_fix("恢复文件内容，或刷新 task ref digest 并重建任务（slot-task create）后再 build 读集"));
        }
        let item_id = format!("rd_input_{in_idx}");
        in_idx += 1;
        let cand = ItemBuilder { id: item_id, kind: classify_kind(id).to_string(), path: id.to_string(), digest: actual,
            whys: vec![format!("need:task.input_refs[{i}] → file {id}（role=input）")], required: true, role: "input".to_string(),
            source: format!("task.input_refs[{i}]"), source_digest: Some(declared.to_string()), tokens: tokens_for_bytes(&bytes) };
        insert_item(&mut items, &mut by_id, &mut by_path, cand, true)?;
    }

    // 2) task file refs: context_refs
    let mut ctx_idx = 0usize;
    for (i, r) in task.get("context_refs").and_then(Value::as_array).cloned().unwrap_or_default().iter().enumerate() {
        let kind = sv(r, "kind");
        let id = sv(r, "id");
        if kind != "file" {
            skipped.push(json!({"field": format!("context_refs[{i}]"), "id": id, "kind": kind, "reason": "non_file_ref_kind",
                "message": "非 file 引用不直接物化为读集项；由槽位/路由索引声明其读面"}));
            continue;
        }
        if !safe_rel_path(id) {
            return Err(err_at("NF-RDS-016", &format!("$.task.context_refs[{i}].id"), format!("file ref id 不是 root 内安全相对路径：{id:?}")).with_fix("改成 root 内相对路径（如 inputs/brief.md）；拒绝绝对路径/.. /反斜杠/盘符"));
        }
        let declared = sv(r, "digest");
        let (bytes, actual) = read_item_file(&root, id, true)?.ok_or_else(|| err("NF-RDS-020", format!("必读文件不可用：{id}")))?;
        if actual != declared {
            return Err(err_at("NF-RDS-022", &format!("$.task.context_refs[{i}].digest"), format!("task.context_refs[{i}] 指向 file {id}，但声明 digest {declared} ≠ 当前字节 sha256 {actual}（陈旧/不符）"))
                .with_fix("恢复文件内容，或刷新 task ref digest 并重建任务（slot-task create）后再 build 读集"));
        }
        let item_id = format!("rd_context_{ctx_idx}");
        ctx_idx += 1;
        let cand = ItemBuilder { id: item_id, kind: classify_kind(id).to_string(), path: id.to_string(), digest: actual,
            whys: vec![format!("need:task.context_refs[{i}] → file {id}（role=context）")], required: true, role: "context".to_string(),
            source: format!("task.context_refs[{i}]"), source_digest: Some(declared.to_string()), tokens: tokens_for_bytes(&bytes) };
        insert_item(&mut items, &mut by_id, &mut by_path, cand, true)?;
    }

    // 3) pinned constraint packs attached to task
    if let Some(packs) = task.get("constraint_packs").and_then(Value::as_array) {
        for (i, r) in packs.iter().enumerate() {
            let pid = sv(r, "id");
            let ver = sv(r, "version");
            let pinned = sv(r, "digest");
            let rel = format!("constraint-packs/{pid}/{ver}.json");
            let _pack = crate::constraint_pack::load_pack_by_ref(&root, pid, ver, Some(pinned))
                .map_err(|e| err_at("NF-RDS-022", &format!("$.task.constraint_packs[{i}]"), format!("约束包 {pid}@{ver} 复核失败（挂接陈旧/包被改）：{}", e.message)).with_fix(e.fix))?;
            let bytes = fs::read(root.join(&rel)).map_err(|e| err_at("NF-RDS-020", &format!("$.task.constraint_packs[{i}]"), format!("必读约束包文件缺失/不可读：{rel}（{e}）")).with_fix("恢复/重新保存约束包并重挂接任务"))?;
            if bytes.len() > MAX_ITEM_BYTES {
                return Err(err_at("NF-RDS-023", &format!("$.task.constraint_packs[{i}]"), format!("约束包文件过大：{rel}（{} 字节）", bytes.len())));
            }
            let actual = sha256_hex(&bytes);
            let cand = ItemBuilder { id: format!("rd_constraint_{i}"), kind: "constraint".to_string(), path: rel.clone(), digest: actual,
                whys: vec![format!("need:task.constraint_packs[{i}] → 约束包 {pid}@{ver}（pack_digest {pinned}）")], required: true, role: "constraints".to_string(),
                source: format!("task.constraint_packs[{i}]"), source_digest: Some(pinned.to_string()), tokens: tokens_for_bytes(&bytes) };
            insert_item(&mut items, &mut by_id, &mut by_path, cand, true)?;
        }
    }

    // 4) declared route index items matched by needs/slot
    if let Some(idx) = &index_opt {
        let mut routes = idx.get("routes").and_then(Value::as_array).cloned().unwrap_or_default();
        routes.sort_by(|a, b| sv(a, "id").cmp(sv(b, "id")));
        for route in &routes {
            let rid = sv(route, "id").to_string();
            if !route_filter.is_empty() && !route_filter.contains(&rid) { continue; }
            let when = route.get("when").cloned().unwrap_or(Value::Null);
            if !when_matches(&when, &slot, &needs, &caps) { continue; }
            matched_routes.push(rid.clone());
            let rdesc = describe_when(&when);
            let route_why = sv(route, "why");
            let ritems = route.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
            for (j, it) in ritems.iter().enumerate() {
                let id = sv(it, "id").to_string();
                let kind = sv(it, "kind").to_string();
                let rel = sv(it, "path").to_string();
                let role = sv(it, "role").to_string();
                let req = it.get("required").and_then(Value::as_bool).unwrap_or(false);
                let field = format!("route:{rid}.items[{j}]");
                if !req && !include_optional {
                    skipped.push(json!({"field": field, "id": id, "kind": kind, "path": rel, "reason": "optional_not_requested", "message": "needs.include_optional=false"}));
                    continue;
                }
                if !safe_rel_path(&rel) {
                    return Err(err_at("NF-RDS-016", &format!("$.index.routes[{rid}].items[{j}].path"), format!("路由项 path 不安全：{rel:?}")).with_fix("改成 root 内相对路径；拒绝绝对路径/.. /反斜杠/盘符"));
                }
                let got = match read_item_file(&root, &rel, req) {
                    Ok(v) => v,
                    Err(e) if req => return Err(e),
                    Err(_) => None,
                };
                let Some((bytes, actual)) = got else {
                    skipped.push(json!({"field": field, "id": id, "kind": kind, "path": rel, "reason": if req { "optional_missing" } else { "optional_missing" }, "message": "optional 项缺失/不可读/过大，未纳入读集（不阻断）"}));
                    continue;
                };
                let why = if route_why.is_empty() {
                    format!("need:route {rid}（when:{rdesc}） → {rel}（role={role}）")
                } else {
                    format!("need:route {rid}（when:{rdesc}） → {rel}（role={role}）：{route_why}")
                };
                let cand = ItemBuilder { id: id.clone(), kind: kind.clone(), path: rel.clone(), digest: actual,
                    whys: vec![why], required: req, role: role.clone(), source: format!("reading-index:{}:route:{rid}", sv(idx, "id")),
                    source_digest: None, tokens: tokens_for_bytes(&bytes) };
                insert_item(&mut items, &mut by_id, &mut by_path, cand, false)?;
            }
        }
    }

    let req_items: Vec<ItemBuilder> = items.iter().filter(|b| b.required).map(|b| ItemBuilder { id: b.id.clone(), kind: b.kind.clone(), path: b.path.clone(), digest: b.digest.clone(), whys: b.whys.clone(), required: true, role: b.role.clone(), source: b.source.clone(), source_digest: b.source_digest.clone(), tokens: b.tokens }).collect();
    let opt_items: Vec<ItemBuilder> = items.iter().filter(|b| !b.required).map(|b| ItemBuilder { id: b.id.clone(), kind: b.kind.clone(), path: b.path.clone(), digest: b.digest.clone(), whys: b.whys.clone(), required: false, role: b.role.clone(), source: b.source.clone(), source_digest: b.source_digest.clone(), tokens: b.tokens }).collect();
    if req_items.is_empty() {
        // fall through to error before emitting an empty/schema-invalid set
        return Err(err_at("NF-RDS-024", "$.items", format!("未选出任何 required 读集项（任务 {task_id_s} 没有 file refs/挂接约束包，路由索引也未命中必读项）：拒绝生成空读集（不能缺读集仍放行）"))
            .with_fix("给任务加 file refs 或挂 pin 约束包；或在 <root>/reading-index.json 声明匹配 needs（task_kind/form_id/unit_id/template_id/capabilities_any）的 required 路由项；可选 needs.route_ids 显式选路由"));
    }
    let sum_req: u64 = req_items.iter().map(|b| b.tokens).sum();
    let sum_opt: u64 = opt_items.iter().map(|b| b.tokens).sum();
    let items_json: Vec<Value> = req_items.iter().map(|b| b.to_json()).collect();
    let opt_json: Vec<Value> = opt_items.iter().map(|b| b.to_json()).collect();
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-reading-set/1"));
    m.insert("task_id".into(), json!(task_id_s));
    m.insert("task_digest".into(), json!(task_digest));
    m.insert("slot".into(), slot);
    m.insert("needs".into(), needs);
    m.insert("route_index".into(), route_index);
    m.insert("matched_routes".into(), json!(matched_routes));
    m.insert("items".into(), Value::Array(items_json));
    m.insert("optional".into(), Value::Array(opt_json));
    m.insert("skipped".into(), Value::Array(skipped));
    m.insert("token_estimate".into(), json!({"method": TOKEN_METHOD, "version": TOKEN_VERSION, "required": sum_req, "optional": sum_opt, "total": sum_req + sum_opt}));
    let digest = set_digest_of(&Value::Object(m.clone()));
    m.insert("reading_set_digest".into(), json!(digest));
    m.insert("id".into(), json!(format!("rd_{}", &digest[..16])));
    m.insert("at".into(), json!(at));
    m.insert("by".into(), json!(by));
    let out = Value::Object(m);
    self_check(SET_SCHEMA, &out)?;
    Ok((0, out))
}

// ================================================================ show / verify / list

pub fn reading_set_show_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-RDS-001", "reading-set-show 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "reading_set_id", "id"])?;
    let root = req_root(req)?;
    let id = req.get("reading_set_id").and_then(Value::as_str).or_else(|| req.get("id").and_then(Value::as_str))
        .map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-RDS-001", "$.reading_set_id", "缺必填字段 reading_set_id（rd_<16hex>）"))?;
    let v = load_stored_set(&root, id)?;
    Ok((0, v))
}

fn verify_report(v: &Value, source: &str, issues: Vec<Value>) -> Value {
    let recomputed = if v.is_object() { Some(set_digest_of(v)) } else { None };
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-reading-set-verify/1"));
    m.insert("ok".into(), json!(issues.is_empty()));
    m.insert("source".into(), json!(source));
    m.insert("reading_set_id".into(), v.get("id").cloned().unwrap_or(Value::Null));
    m.insert("reading_set_digest".into(), v.get("reading_set_digest").cloned().unwrap_or(Value::Null));
    m.insert("recomputed_digest".into(), json!(recomputed));
    m.insert("issues".into(), Value::Array(issues));
    let d = dg(&Value::Object(m.clone()));
    m.insert("verify_digest".into(), json!(d));
    Value::Object(m)
}

pub fn reading_set_verify_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-RDS-001", "reading-set-verify 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "reading_set", "reading_set_id"])?;
    let inline = req.get("reading_set");
    let id = opt_str(req, "reading_set_id")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    if inline.is_some() == id.is_some() {
        return Err(err_at("NF-RDS-001", "$.reading_set", "reading_set 与 reading_set_id 必须且只能给一个").with_fix("内联 --set-file 或已存 --set-id 二选一"));
    }
    if let Some(v) = inline {
        let issues = check_reading_set(v);
        let report = verify_report(v, "inline", issues);
        self_check(VERIFY_SCHEMA, &report)?;
        return Ok((0, report));
    }
    let root = req_root(req)?;
    let id = id.unwrap();
    if !valid_rd_id(&id) {
        return Err(err_at("NF-RDS-001", "$.reading_set_id", format!("reading_set_id 非法：{id:?}（应为 rd_<16 位小写 hex>）")));
    }
    let rel = format!("{SETS_DIR}/{id}.json");
    let p = root.join(SETS_DIR).join(format!("{id}.json"));
    if !p.is_file() {
        return Err(err_at("NF-RDS-004", "$.reading_set_id", format!("读集 {id} 不存在（{rel} 未找到）；先 build+save 或 reading-set list 查看")).with_fix("用 reading-set list 查已存 id；先 reading-set build+save"));
    }
    let bytes = fs::read(&p).map_err(|e| err_at("NF-RDS-040", "$.reading_set_id", format!("读取读集 {rel} 失败：{e}")))?;
    let v: Value = match serde_json::from_slice(&bytes) {
        Ok(v) => v,
        Err(e) => {
            let issues = vec![issue("NF-RDS-040", "$", format!("读集 {rel} 不是合法 JSON（被改/损坏）：{e}"), "不要手改 reading-sets/*.json；重新 reading-set build/save")];
            let report = verify_report(&Value::Null, "stored", issues);
            self_check(VERIFY_SCHEMA, &report)?;
            return Ok((0, report));
        }
    };
    let mut issues = check_reading_set(&v);
    if issues.is_empty() && sv(&v, "id") != id {
        issues.push(issue("NF-RDS-031", "$.id", format!("文件名 {id}.json 与读集内 id {} 不符（被改名/移动）", sv(&v, "id")), "恢复原文件名 <id>.json；不要手改 reading-sets"));
    }
    let report = verify_report(&v, "stored", issues);
    self_check(VERIFY_SCHEMA, &report)?;
    Ok((0, report))
}

pub fn reading_set_list_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-RDS-001", "reading-set-list 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root"])?;
    let root = req_root(req)?;
    let dir = root.join(SETS_DIR);
    let mut sets: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let mut names: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        for e in rd.flatten() {
            let name = e.file_name().to_string_lossy().into_owned();
            if name.starts_with('.') || !name.ends_with(".json") { continue; }
            names.push(name);
        }
    }
    names.sort();
    for name in names {
        let rel = format!("{SETS_DIR}/{name}");
        let p = dir.join(&name);
        let stem = name.trim_end_matches(".json").to_string();
        let parsed: Result<Value, String> = fs::read(&p).map_err(|e| e.to_string()).and_then(|b| serde_json::from_slice::<Value>(&b).map_err(|e| e.to_string()));
        match parsed {
            Err(e) => invalid.push(json!({"path": rel, "id": Value::Null, "code": "NF-RDS-040", "message": format!("读集文件不可读/非合法 JSON：{e}"), "fix": "不要手改 reading-sets/*.json；重新 reading-set build/save"})),
            Ok(v) => {
                let mut issues = check_reading_set(&v);
                if issues.is_empty() && sv(&v, "id") != stem {
                    issues.push(issue("NF-RDS-031", "$.id", format!("文件名 {stem}.json 与读集内 id {} 不符（被改名/移动）", sv(&v, "id")), "恢复原文件名 <id>.json；不要手改 reading-sets"));
                }
                if let Some(i) = issues.first() {
                    invalid.push(json!({"path": rel, "id": v.get("id").cloned().unwrap_or(Value::Null), "code": sv(i, "code"), "message": sv(i, "message"), "fix": sv(i, "fix")}));
                } else {
                    let items = v.get("items").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
                    let optional = v.get("optional").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
                    let te = v.get("token_estimate").cloned().unwrap_or(Value::Null);
                    sets.push(json!({
                        "id": sv(&v, "id"), "task_id": sv(&v, "task_id"), "task_digest": sv(&v, "task_digest"),
                        "reading_set_digest": sv(&v, "reading_set_digest"), "item_count": items, "optional_count": optional,
                        "required_tokens": te.get("required").cloned().unwrap_or(json!(0)), "optional_tokens": te.get("optional").cloned().unwrap_or(json!(0)),
                        "total_tokens": te.get("total").cloned().unwrap_or(json!(0)),
                        "at": v.get("at").cloned().unwrap_or(Value::Null), "by": v.get("by").cloned().unwrap_or(Value::Null), "path": rel
                    }));
                }
            }
        }
    }
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-reading-set-list/1"));
    m.insert("root".into(), json!(root.to_string_lossy().replace('\\', "/")));
    m.insert("count".into(), json!(sets.len()));
    m.insert("sets".into(), Value::Array(sets.clone()));
    m.insert("invalid".into(), Value::Array(invalid.clone()));
    let d = dg(&json!({"sets": sets, "invalid": invalid}));
    m.insert("list_digest".into(), json!(d));
    let out = Value::Object(m);
    self_check(LIST_SCHEMA, &out)?;
    Ok((0, out))
}

// ================================================================ gate

fn blocker(id: &str, path: &str, reason: &str, message: impl Into<String>, fix: impl Into<String>, expected: Option<&str>, actual: Option<&str>) -> Value {
    let mut m = Map::new();
    m.insert("id".into(), json!(id));
    m.insert("path".into(), json!(path));
    m.insert("reason".into(), json!(reason));
    m.insert("message".into(), json!(message.into()));
    m.insert("fix".into(), json!(fix.into()));
    if let Some(e) = expected { m.insert("expected_digest".into(), json!(e)); }
    if let Some(a) = actual { m.insert("actual_digest".into(), json!(a)); }
    Value::Object(m)
}

fn gate_issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>, item_id: Option<&str>) -> Value {
    let mut o = Map::new();
    o.insert("code".into(), json!(code));
    o.insert("path".into(), json!(path));
    o.insert("message".into(), json!(message.into()));
    o.insert("fix".into(), json!(fix.into()));
    if let Some(id) = item_id { o.insert("item_id".into(), json!(id)); }
    Value::Object(o)
}

fn checked_item(it: &Value, root: &Path) -> (Value, Option<Value>, Option<Value>) {
    // returns (report item, blocker option, issue option)
    let id = sv(it, "id").to_string();
    let kind = sv(it, "kind").to_string();
    let path = sv(it, "path").to_string();
    let role = sv(it, "role").to_string();
    let required = it.get("required").and_then(Value::as_bool).unwrap_or(false);
    let recorded = sv(it, "digest").to_string();
    let tokens = it.get("tokens").and_then(Value::as_u64).unwrap_or(0);
    let mut actual: Option<String> = None;
    let (status, reason, message, fix): (&str, &str, String, String) = if !safe_rel_path(&path) {
        ("invalid", "unsafe_path", format!("item {id} path 不是 root 内安全相对路径：{path:?}"), "修路由/读集路径为 root 内相对路径；拒绝绝对路径/.. /反斜杠/盘符".to_string())
    } else {
        match fs::read(root.join(&path)) {
            Err(e) => {
                let is_missing = e.kind() == std::io::ErrorKind::NotFound;
                let (st, rs, msg, fx) = if is_missing {
                    ("missing", "missing_file", format!("必读项 {id} 文件缺失：{path}"), format!("把文件放回 root 内 {path} 后重跑；或重新 reading-set build 以反映当前任务/路由需求"))
                } else {
                    ("unreadable", "unreadable", format!("必读项 {id} 文件不可读：{path}（{e}）"), format!("修复 root 内 {path} 的读取权限/类型（须为普通文件）后重跑"))
                };
                (st, rs, msg, fx)
            }
            Ok(bytes) => {
                let d = sha256_hex(&bytes);
                actual = Some(d.clone());
                if d != recorded {
                    let fx = format!("重新 nf reading-set build ... 生成新读集（id/digest 会变），再 save 并 attach 到任务；旧读集标 stale 不放行");
                    ("stale", "digest_mismatch", format!("必读项 {id} 内容已变（stale）：{path} 声明 digest {recorded} ≠ 当前 sha256 {d}"), fx)
                } else {
                    ("ok", "ok", String::new(), String::new())
                }
            }
        }
    };
    let ok = status == "ok";
    let mut rep = Map::new();
    rep.insert("id".into(), json!(id));
    rep.insert("kind".into(), json!(kind));
    rep.insert("path".into(), json!(path));
    rep.insert("role".into(), json!(role));
    rep.insert("required".into(), json!(required));
    rep.insert("status".into(), json!(status));
    rep.insert("recorded_digest".into(), json!(recorded));
    rep.insert("actual_digest".into(), match &actual { Some(a) => json!(a), None => Value::Null });
    rep.insert("tokens".into(), json!(tokens));
    if ok {
        return (Value::Object(rep), None, None);
    }
    let blk = if required {
        Some(blocker(&sv(it, "id"), &path, reason, &message, &fix, Some(&recorded), actual.as_deref()))
    } else { None };
    let (code, issue_path) = match status {
        "missing" => ("NF-RDS-050", format!("$.items[{id}]")),
        "stale" => ("NF-RDS-051", format!("$.items[{id}]")),
        "unreadable" => ("NF-RDS-052", format!("$.items[{id}]")),
        _ => ("NF-RDS-053", format!("$.items[{id}]")),
    };
    let iss = if required { Some(gate_issue(code, &issue_path, &message, &fix, Some(&id))) } else { None };
    (Value::Object(rep), blk, iss)
}

fn gate_report_empty(req_task_id: Option<&str>, source: &str) -> Map<String, Value> {
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-reading-set-gate/1"));
    m.insert("allowed".into(), json!(false));
    m.insert("status".into(), json!("blocked"));
    m.insert("reason".into(), json!(""));
    m.insert("source".into(), json!(source));
    m.insert("task_id".into(), match req_task_id { Some(t) => json!(t), None => Value::Null });
    m.insert("task_digest".into(), Value::Null);
    m.insert("reading_set_id".into(), Value::Null);
    m.insert("reading_set_digest".into(), Value::Null);
    m.insert("missing".into(), json!([]));
    m.insert("items".into(), json!([]));
    m.insert("optional".into(), json!([]));
    m.insert("issues".into(), json!([]));
    m.insert("counts".into(), json!({"required": 0, "required_ok": 0, "required_bad": 0, "optional": 0, "optional_ok": 0, "optional_bad": 0}));
    m.insert("fix".into(), json!(""));
    m
}

fn finish_gate(mut m: Map<String, Value>) -> Result<Value, CoreError> {
    let d = dg(&Value::Object(m.clone()));
    m.insert("gate_digest".into(), json!(d));
    let out = Value::Object(m);
    self_check(GATE_SCHEMA, &out)?;
    Ok(out)
}

fn blocked_gate(task_id: Option<&str>, source: &str, reason: &str, blk: Value, issue: Value, reading_set: Option<&Value>) -> Result<Value, CoreError> {
    let mut m = gate_report_empty(task_id, source);
    if let Some(rs) = reading_set {
        m.insert("task_id".into(), rs.get("task_id").cloned().unwrap_or(Value::Null));
        m.insert("task_digest".into(), rs.get("task_digest").cloned().unwrap_or(Value::Null));
        m.insert("reading_set_id".into(), rs.get("id").cloned().unwrap_or(Value::Null));
        m.insert("reading_set_digest".into(), rs.get("reading_set_digest").cloned().unwrap_or(Value::Null));
    }
    m.insert("reason".into(), json!(reason));
    let fix = sv(&blk, "fix").to_string();
    m.insert("fix".into(), json!(fix));
    m.insert("missing".into(), json!([blk]));
    m.insert("issues".into(), json!([issue]));
    finish_gate(m)
}

fn evaluate_set_gate(root: &Path, rs: &Value, source: &str) -> Result<Value, CoreError> {
    let mut m = gate_report_empty(None, source);
    m.insert("task_id".into(), rs.get("task_id").cloned().unwrap_or(Value::Null));
    m.insert("task_digest".into(), rs.get("task_digest").cloned().unwrap_or(Value::Null));
    m.insert("reading_set_id".into(), rs.get("id").cloned().unwrap_or(Value::Null));
    m.insert("reading_set_digest".into(), rs.get("reading_set_digest").cloned().unwrap_or(Value::Null));
    let issues_rs = check_reading_set(rs);
    if !issues_rs.is_empty() {
        let first = &issues_rs[0];
        let blk = blocker(sv(rs, "id"), "$", "invalid_reading_set", sv(first, "message"), sv(first, "fix"), None, None);
        m.insert("allowed".into(), json!(false));
        m.insert("status".into(), json!("blocked"));
        m.insert("reason".into(), json!("invalid_reading_set"));
        m.insert("fix".into(), json!(sv(first, "fix")));
        m.insert("missing".into(), json!([blk]));
        let mapped: Vec<Value> = issues_rs.iter().map(|i| gate_issue(sv(i, "code"), sv(i, "path"), sv(i, "message"), sv(i, "fix"), None)).collect();
        m.insert("issues".into(), Value::Array(mapped));
        return finish_gate(m);
    }
    let items = rs.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
    let optional = rs.get("optional").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut checked_req: Vec<Value> = Vec::new();
    let mut checked_opt: Vec<Value> = Vec::new();
    let mut blockers: Vec<Value> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    let mut req_ok = 0u64; let mut req_bad = 0u64; let mut opt_ok = 0u64; let mut opt_bad = 0u64;
    for it in &items {
        let (rep, blk, iss) = checked_item(it, root);
        if rep.get("status").and_then(Value::as_str) == Some("ok") { req_ok += 1; } else { req_bad += 1; }
        if let Some(b) = blk { blockers.push(b); }
        if let Some(i) = iss { issues.push(i); }
        checked_req.push(rep);
    }
    for it in &optional {
        let (rep, _blk_ignored, _iss_ignored) = checked_item(it, root);
        // optional: gate never blocks; but report status + counts; keep only a non-blocking issue? none.
        if rep.get("status").and_then(Value::as_str) == Some("ok") { opt_ok += 1; } else { opt_bad += 1; }
        checked_opt.push(rep);
    }
    if items.is_empty() {
        let msg = "读集没有任何 required 项（空读集不能放行任务）".to_string();
        let fx = "给任务加 file refs/约束包或声明带 required 项的路由；重新 reading-set build".to_string();
        let blk = blocker(sv(rs, "id"), "$.items", "no_required_items", &msg, &fx, None, None);
        blockers.push(blk);
        issues.push(gate_issue("NF-RDS-054", "$.items", msg, fx, None));
    }
    let counts = json!({"required": items.len(), "required_ok": req_ok, "required_bad": req_bad, "optional": optional.len(), "optional_ok": opt_ok, "optional_bad": opt_bad});
    m.insert("items".into(), Value::Array(checked_req.clone()));
    m.insert("optional".into(), Value::Array(checked_opt.clone()));
    m.insert("counts".into(), counts);
    if blockers.is_empty() {
        m.insert("allowed".into(), json!(true));
        m.insert("status".into(), json!("allowed"));
        m.insert("reason".into(), json!("allowed"));
        m.insert("missing".into(), json!([]));
        m.insert("issues".into(), json!([]));
        m.insert("fix".into(), json!(""));
    } else {
        let first = &blockers[0];
        m.insert("allowed".into(), json!(false));
        m.insert("status".into(), json!("blocked"));
        m.insert("reason".into(), json!(sv(first, "reason")));
        m.insert("fix".into(), json!(sv(first, "fix")));
        m.insert("missing".into(), Value::Array(blockers));
        m.insert("issues".into(), Value::Array(issues));
    }
    finish_gate(m)
}

fn read_attachment(root: &Path, task_id: &str) -> Result<Option<Value>, CoreError> {
    let p = root.join(ATTACHMENTS_DIR).join(format!("{task_id}.json"));
    if !p.is_file() { return Ok(None); }
    let bytes = fs::read(&p).map_err(|e| err_at("NF-RDS-041", "$.task_id", format!("读取读集挂接记录失败：{e}")).with_fix("检查 reading-set-attachments 权限/恢复记录；或重新 reading-set attach"))?;
    let v: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-RDS-041", "$.task_id", format!("读集挂接记录不是合法 JSON（被改/损坏）：{e}")).with_fix("不要手改 reading-set-attachments/*.json；重新 reading-set attach"))?;
    let issues = validate(ATTACHMENT_SCHEMA, &v);
    if let Some(i) = issues.first() {
        return Err(err_at("NF-RDS-041", &i.path, format!("读集挂接记录不合法：{}", i.message)).with_fix("不要手改 reading-set-attachments/*.json；重新 reading-set attach"));
    }
    let recomputed = attachment_digest_of(&v);
    if sv(&v, "attachment_digest") != recomputed {
        return Err(err_at("NF-RDS-041", "$.attachment_digest", format!("挂接记录 attachment_digest 复算不符（声明 {}，复算 {recomputed}）：被改/损坏", sv(&v, "attachment_digest"))).with_fix("不要手改 reading-set-attachments/*.json；重新 reading-set attach"));
    }
    if sv(&v, "task_id") != task_id {
        return Err(err_at("NF-RDS-041", "$.task_id", format!("挂接记录文件名 {task_id}.json 与记录内 task_id {} 不符（被改名/移动）", sv(&v, "task_id"))).with_fix("恢复原文件名；不要手改 reading-set-attachments"));
    }
    Ok(Some(v))
}

pub fn reading_set_attachment_get(root: &Path, task_id: &str) -> Result<Option<Value>, CoreError> {
    read_attachment(root, task_id)
}

pub fn reading_set_gate_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-RDS-001", "reading-set-gate 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "reading_set", "reading_set_id", "task_id"])?;
    let root = req_root(req)?;
    let inline = req.get("reading_set");
    let rs_id = opt_str(req, "reading_set_id")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    let task_id = opt_str(req, "task_id")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    let n = (inline.is_some() as u8) + (rs_id.is_some() as u8) + (task_id.is_some() as u8);
    if n != 1 {
        return Err(err_at("NF-RDS-001", "$.reading_set", "reading_set / reading_set_id / task_id 必须且只能给一个").with_fix("内联 --set-file、已存 --set-id、或按任务 --task-id 三选一"));
    }
    if let Some(v) = inline {
        let report = evaluate_set_gate(&root, v, "inline")?;
        return Ok((0, report));
    }
    if let Some(id) = rs_id {
        if !valid_rd_id(&id) {
            return Err(err_at("NF-RDS-001", "$.reading_set_id", format!("reading_set_id 非法：{id:?}（应为 rd_<16 位小写 hex>）")));
        }
        let rel = format!("{SETS_DIR}/{id}.json");
        let p = root.join(SETS_DIR).join(format!("{id}.json"));
        if !p.is_file() {
            let msg = format!("读集 {id} 不存在（{rel} 未找到）：没有读集不能放行任务");
            let fx = format!("先 nf reading-set build ... 并 save/attach；用 reading-set list 查看已存 id");
            let blk = blocker(&id, &rel, "reading_set_not_found", msg.clone(), fx.clone(), None, None);
            let iss = gate_issue("NF-RDS-055", "$.reading_set_id", msg, fx, None);
            let report = blocked_gate(None, "stored", "reading_set_not_found", blk, iss, None)?;
            return Ok((0, report));
        }
        let parsed: Result<Value, String> = fs::read(&p).map_err(|e| e.to_string()).and_then(|b| serde_json::from_slice::<Value>(&b).map_err(|e| e.to_string()));
        match parsed {
            Err(e) => {
                let msg = format!("读集 {rel} 不可读/非合法 JSON（被改/损坏）：{e}");
                let fx = "不要手改 reading-sets/*.json；重新 reading-set build/save".to_string();
                let blk = blocker(&id, &rel, "invalid_reading_set", msg.clone(), fx.clone(), None, None);
                let iss = gate_issue("NF-RDS-056", "$.reading_set_id", msg, fx, None);
                let report = blocked_gate(None, "stored", "invalid_reading_set", blk, iss, None)?;
                return Ok((0, report));
            }
            Ok(v) => {
                if sv(&v, "id") != id {
                    let msg = format!("文件名 {id}.json 与读集内 id {} 不符（被改名/移动）", sv(&v, "id"));
                    let fx = "恢复原文件名 <id>.json；不要手改 reading-sets".to_string();
                    let blk = blocker(&id, &rel, "invalid_reading_set", msg.clone(), fx.clone(), None, None);
                    let iss = gate_issue("NF-RDS-056", "$.reading_set_id", msg, fx, None);
                    let report = blocked_gate(None, "stored", "invalid_reading_set", blk, iss, None)?;
                    return Ok((0, report));
                }
                let report = evaluate_set_gate(&root, &v, "stored")?;
                return Ok((0, report));
            }
        }
    }
    // task_id mode: require an attached reading set; absent → blocked (fail-closed)
    let task_id = task_id.unwrap();
    if task_id.len() != 19 || !task_id.starts_with("st_") {
        return Err(err_at("NF-RDS-001", "$.task_id", format!("task_id 非法：{task_id:?}（应为 st_<16 位小写 hex>）")));
    }
    let att = match read_attachment(&root, &task_id) {
        Err(e) => {
            let fx = if e.fix.is_empty() { "修/重建挂接记录：nf reading-set attach --root D --task-id ... --set-id ... --confirm --reason R".to_string() } else { e.fix.clone() };
            let blk = blocker(&task_id, &format!("{ATTACHMENTS_DIR}/{task_id}.json"), "invalid_attachment", e.message.clone(), fx.clone(), None, None);
            let iss = gate_issue("NF-RDS-056", "$.task_id", e.message, fx, None);
            let report = blocked_gate(Some(&task_id), "task", "invalid_attachment", blk, iss, None)?;
            return Ok((0, report));
        }
        Ok(v) => v,
    };
    let Some(att) = att else {
        let msg = format!("任务 {task_id} 未挂接读集：缺读集不能放行任务");
        let fx = format!("先 nf reading-set build --root D --task-id {task_id} ...；再 nf reading-set save --root D --set <file> --confirm --reason R；再 nf reading-set attach --root D --task-id {task_id} --set-id <rd_…> --confirm --reason R");
        let blk = blocker(&task_id, &format!("{ATTACHMENTS_DIR}/{task_id}.json"), "no_reading_set", msg.clone(), fx.clone(), None, None);
        let iss = gate_issue("NF-RDS-055", "$.task_id", msg, fx, None);
        let report = blocked_gate(Some(&task_id), "task", "no_reading_set", blk, iss, None)?;
        return Ok((0, report));
    };
    let rsid = sv(&att, "reading_set_id").to_string();
    let p = root.join(SETS_DIR).join(format!("{rsid}.json"));
    if !p.is_file() {
        let msg = format!("任务 {task_id} 挂接的读集 {rsid} 不存在（已删/路径损坏）：不能放行");
        let fx = format!("重新 reading-set build/save 并 attach 到任务 {task_id}（新读集需重新 attach）");
        let blk = blocker(&rsid, &format!("{SETS_DIR}/{rsid}.json"), "missing_reading_set", msg.clone(), fx.clone(), None, None);
        let iss = gate_issue("NF-RDS-055", "$.reading_set_id", msg, fx, None);
        let mut report = blocked_gate(Some(&task_id), "task", "missing_reading_set", blk, iss, None)?;
        if let Some(o) = report.as_object_mut() { o.insert("reading_set_id".into(), json!(rsid)); o.insert("reading_set_digest".into(), json!(sv(&att, "reading_set_digest"))); }
        // recompute gate_digest after adding ids
        let mut tmp = report.as_object().cloned().unwrap_or_default(); tmp.remove("gate_digest");
        let d = dg(&Value::Object(tmp)); if let Some(o) = report.as_object_mut() { o.insert("gate_digest".into(), json!(d)); }
        return Ok((0, report));
    }
    let rs: Value = match fs::read(&p).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()) {
        Some(v) => v,
        None => {
            let msg = format!("任务 {task_id} 挂接的读集 {rsid} 不可读/非合法 JSON（被改/损坏）");
            let fx = "重新 reading-set build/save 并 attach 新读集到任务".to_string();
            let blk = blocker(&rsid, &format!("{SETS_DIR}/{rsid}.json"), "invalid_reading_set", msg.clone(), fx.clone(), None, None);
            let iss = gate_issue("NF-RDS-056", "$.reading_set_id", msg, fx, None);
            let report = blocked_gate(Some(&task_id), "task", "invalid_reading_set", blk, iss, None)?;
            return Ok((0, report));
        }
    };
    // attachment must match reading set's task/digest and live task's digest
    let mismatch = |what: &str, detail: String, fix: String| -> Result<(i32, Value), CoreError> {
        let blk = blocker(&rsid, &format!("{ATTACHMENTS_DIR}/{task_id}.json"), "task_mismatch", detail.clone(), fix.clone(), None, None);
        let iss = gate_issue("NF-RDS-057", "$.task_id", detail, fix, None);
        Ok((0, blocked_gate(Some(&task_id), "task", what, blk, iss, Some(&rs))?))
    };
    if sv(&rs, "task_id") != task_id || sv(&rs, "task_digest") != sv(&att, "task_digest") || sv(&rs, "reading_set_digest") != sv(&att, "reading_set_digest") {
        return mismatch("task_mismatch", format!("任务 {task_id} 的挂接记录与读集 {rsid} 不一致（task/digest 不符）：拒绝放行"), format!("重新 reading-set attach 到当前任务读集；或重新 build/save/attach"));
    }
    // live task check: if task file exists it must still hash to the attached digest
    let task_path = root.join("slot-tasks").join(format!("{task_id}.json"));
    if task_path.is_file() {
        match fs::read(&task_path) {
            Ok(bytes) => {
                if let Ok(tv) = serde_json::from_slice::<Value>(&bytes) {
                    if sv(&tv, "task_digest") != sv(&att, "task_digest") {
                        return mismatch("task_mismatch", format!("任务 {task_id} 已变更（当前 task_digest {} ≠ 读集挂接的 {}）：读集陈旧", sv(&tv, "task_digest"), sv(&att, "task_digest")), "重建任务/读集并重新 attach（旧读集不自动跟随）".to_string());
                    }
                }
            }
            Err(e) => return mismatch("task_mismatch", format!("任务 {task_id} 文件不可读（{e}）：不能放行"), "恢复任务文件或重新 slot-task create / reading-set build".to_string()),
        }
    }
    let mut report = evaluate_set_gate(&root, &rs, "task")?;
    if let Some(o) = report.as_object_mut() {
        o.insert("source".into(), json!("task"));
        // evaluate_set_gate used set.task_id; it's equal to task_id
    }
    Ok((0, report))
}

// ================================================================ cites

fn parse_citations(req: &Value) -> Result<Vec<String>, CoreError> {
    let raw: Vec<Value> = if let Some(cv) = req.get("citations") {
        let arr = cv.as_array().ok_or_else(|| err_at("NF-RDS-044", "$.citations", "citations 必须是数组（item id 字符串或 {item_id} 对象）"))?;
        arr.clone()
    } else if let Some(ov) = req.get("output") {
        match ov.get("citations") {
            None | Some(Value::Null) => Vec::new(),
            Some(Value::Array(a)) => a.clone(),
            Some(_) => return Err(err_at("NF-RDS-044", "$.output.citations", "output.citations 必须是数组（item id 字符串或 {item_id} 对象）")),
        }
    } else {
        return Err(err_at("NF-RDS-044", "$.citations", "cites 需要 output（取其 citations[]）或显式 citations[] 之一"));
    };
    if raw.len() > 1000 {
        return Err(err_at("NF-RDS-044", "$.citations", format!("citations 最多 1000 条（实际 {}）", raw.len())));
    }
    let mut out: Vec<String> = Vec::new();
    for (i, c) in raw.iter().enumerate() {
        let id = match c {
            Value::String(s) if !s.trim().is_empty() => s.trim().to_string(),
            Value::Object(o) => {
                let cand = o.get("item_id").and_then(Value::as_str).or_else(|| o.get("id").and_then(Value::as_str)).unwrap_or("");
                if cand.trim().is_empty() { return Err(err_at("NF-RDS-044", &format!("$.citations[{i}]"), "citation 对象必须含非空 item_id（或 id）字符串")); }
                cand.trim().to_string()
            }
            _ => return Err(err_at("NF-RDS-044", &format!("$.citations[{i}]"), "citation 必须是 item id 字符串或 {item_id} 对象")),
        };
        out.push(id);
    }
    Ok(out)
}

pub fn reading_set_cites_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-RDS-001", "reading-set-cites 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "reading_set", "reading_set_id", "citations", "output"])?;
    let root_opt = opt_root(req)?;
    let inline = req.get("reading_set");
    let rs_id = opt_str(req, "reading_set_id")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    if inline.is_some() == rs_id.is_some() {
        return Err(err_at("NF-RDS-001", "$.reading_set", "reading_set 与 reading_set_id 必须且只能给一个").with_fix("内联 --set-file 或已存 --set-id 二选一"));
    }
    if req.get("output").is_none() && req.get("citations").is_none() {
        return Err(err_at("NF-RDS-044", "$.output", "cites 需要 output（取其 citations[]）或显式 citations[] 之一").with_fix("给 --output-file 输出 JSON（含 citations[]），或 --citations/--citations-file"));
    }
    let rs: Value = if let Some(v) = inline {
        v.clone()
    } else {
        let root = root_opt.ok_or_else(|| err_at("NF-RDS-001", "$.root", "用 reading_set_id 时必须给 root"))?;
        load_stored_set(&root, rs_id.as_deref().unwrap_or(""))?
    };
    let issues_rs = check_reading_set(&rs);
    if let Some(i) = issues_rs.first() {
        return Err(err_at("NF-RDS-040", sv(i, "path"), format!("读集复核不过，拒绝用其校验引用：{}", sv(i, "message"))).with_fix(sv(i, "fix")));
    }
    let ids = parse_citations(req)?;
    let items = rs.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
    let optional = rs.get("optional").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut allowed: BTreeMap<String, (Value, &'static str)> = BTreeMap::new();
    for it in &items { allowed.insert(sv(it, "id").to_string(), (it.clone(), "items")); }
    for it in &optional { allowed.insert(sv(it, "id").to_string(), (it.clone(), "optional")); }
    let skipped_ids: BTreeSet<String> = rs.get("skipped").and_then(Value::as_array).map(|a| a.iter().filter_map(|x| x.get("id").and_then(Value::as_str).map(str::to_string)).collect()).unwrap_or_default();
    let mut cit_entries: Vec<Value> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    let mut counts_by: BTreeMap<String, u64> = BTreeMap::new();
    let mut cited: Vec<String> = Vec::new();
    let mut valid_n = 0u64; let mut unknown_n = 0u64; let mut notincl_n = 0u64;
    for (i, id) in ids.iter().enumerate() {
        if let Some((it, _listed)) = allowed.get(id) {
            valid_n += 1;
            *counts_by.entry(id.clone()).or_insert(0) += 1;
            if !cited.contains(id) { cited.push(id.clone()); }
            cit_entries.push(json!({"item_id": id, "status": "valid", "path": sv(it, "path"), "kind": sv(it, "kind"), "required": it.get("required").cloned().unwrap_or(Value::Null)}));
        } else if skipped_ids.contains(id) {
            notincl_n += 1;
            let msg = format!("citation[{i}] 引用了 {id}，但该来源未纳入读集（skipped，非可读文件/optional 未纳入）：不能声称已读");
            let fx = format!("改成引用读集 items/optional 里实际存在的 item id；或让路由/任务把该来源纳入读集后重新 build");
            issues.push(gate_issue("NF-RDS-046", &format!("$.citations[{i}]"), msg, fx, Some(id)));
            cit_entries.push(json!({"item_id": id, "status": "not_included", "path": "", "kind": "", "required": Value::Null}));
        } else {
            unknown_n += 1;
            let msg = format!("citation[{i}] 引用了未知/未纳入的读集项 {id:?}：只可引用本次读集 items/optional 的 item id");
            let fx = format!("用 reading-set show 查读集 id；改为引用列表里的 item id，或把该来源加入任务/路由并重新 build+gate");
            issues.push(gate_issue("NF-RDS-045", &format!("$.citations[{i}]"), msg, fx, Some(id)));
            cit_entries.push(json!({"item_id": id, "status": "unknown", "path": "", "kind": "", "required": Value::Null}));
        }
    }
    let mut by_item: Vec<Value> = Vec::new();
    let mut unused: Vec<String> = Vec::new();
    let mut listed_order: Vec<(String, &'static str)> = Vec::new();
    for it in &items { listed_order.push((sv(it, "id").to_string(), "items")); }
    for it in &optional { listed_order.push((sv(it, "id").to_string(), "optional")); }
    for (id, listed) in &listed_order {
        let it = &allowed.get(id).unwrap().0;
        let c = *counts_by.get(id).unwrap_or(&0);
        let is_cited = cited.contains(id);
        if !is_cited { unused.push(id.clone()); }
        by_item.push(json!({"item_id": id, "kind": sv(it, "kind"), "path": sv(it, "path"), "required": it.get("required").cloned().unwrap_or(Value::Null), "listed": listed, "cited": is_cited, "count": c}));
    }
    let output_digest = req.get("output").map(|o| dg(o));
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-reading-set-cites/1"));
    m.insert("ok".into(), json!(issues.is_empty()));
    m.insert("reading_set_id".into(), json!(sv(&rs, "id")));
    m.insert("reading_set_digest".into(), json!(sv(&rs, "reading_set_digest")));
    m.insert("output_digest".into(), match output_digest { Some(d) => json!(d), None => Value::Null });
    m.insert("citations".into(), Value::Array(cit_entries.clone()));
    m.insert("cited".into(), json!(cited));
    m.insert("unused".into(), json!(unused));
    m.insert("by_item".into(), Value::Array(by_item));
    m.insert("issues".into(), Value::Array(issues.clone()));
    let counts = json!({
        "citations": ids.len(), "distinct_cited": cited.len(), "valid": valid_n, "invalid": unknown_n + notincl_n,
        "unknown": unknown_n, "not_included": notincl_n, "items": items.len(), "optional": optional.len(), "unused": unused.len()
    });
    m.insert("counts".into(), counts);
    let d = dg(&Value::Object(m.clone()));
    m.insert("cites_digest".into(), json!(d));
    let out = Value::Object(m);
    self_check(CITES_SCHEMA, &out)?;
    Ok((0, out))
}

// ================================================================ save / attach

fn attachment_digest_of(rec: &Value) -> String {
    let mut m = rec.as_object().cloned().unwrap_or_default();
    m.remove("attachment_digest");
    dg(&Value::Object(m))
}

pub fn reading_set_save_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-RDS-001", "reading-set-save 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "reading_set", "confirm", "reason", "by", "at"])?;
    let root = req_root(req)?;
    let (by, at, reason) = write_gate(req, "reading-set-save")?;
    let v = req.get("reading_set").cloned().ok_or_else(|| err_at("NF-RDS-001", "$.reading_set", "缺必填字段 reading_set（nf-reading-set/1 对象）"))?;
    let issues = check_reading_set(&v);
    if let Some(i) = issues.first() {
        return Err(err_at("NF-RDS-042", sv(i, "path"), format!("待保存读集不合法：{}", sv(i, "message"))).with_fix(sv(i, "fix")));
    }
    let id = sv(&v, "id").to_string();
    if !valid_rd_id(&id) {
        return Err(err_at("NF-RDS-001", "$.reading_set.id", format!("读集 id 非法：{id:?}")));
    }
    let rel = format!("{SETS_DIR}/{id}.json");
    let path = root.join(SETS_DIR).join(format!("{id}.json"));
    let mut already = false;
    if path.is_file() {
        let existing = fs::read(&path).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok());
        match existing {
            Some(ex) if check_reading_set(&ex).is_empty() && sv(&ex, "reading_set_digest") == sv(&v, "reading_set_digest") && sv(&ex, "id") == id => { already = true; }
            _ => return Err(err_at("NF-RDS-043", "$.reading_set.id", format!("已存在 {rel} 但内容/摘要不同或被改；读集不可变，拒绝覆盖")).with_fix("不要覆盖旧读集：文件/需求变了就重新 reading-set build 得到新 id 再 save；或恢复旧文件")),
        }
    } else {
        let bytes = canonical_string_allow_float(&v).into_bytes();
        atomic_write(&path, &bytes)?;
    }
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-reading-set-operation/1"));
    m.insert("action".into(), json!("save"));
    m.insert("ok".into(), json!(true));
    m.insert("already".into(), json!(already));
    m.insert("changed".into(), json!(!already));
    m.insert("confirm".into(), json!(true));
    m.insert("by".into(), json!(by));
    m.insert("reason".into(), json!(reason));
    m.insert("at".into(), json!(at));
    m.insert("reading_set_id".into(), json!(id));
    m.insert("reading_set_digest".into(), json!(sv(&v, "reading_set_digest")));
    m.insert("task_id".into(), json!(sv(&v, "task_id")));
    m.insert("task_digest".into(), json!(sv(&v, "task_digest")));
    m.insert("path".into(), json!(rel));
    let d = dg(&Value::Object(m.clone()));
    m.insert("receipt_digest".into(), json!(d));
    let out = Value::Object(m);
    self_check(OPERATION_SCHEMA, &out)?;
    Ok((0, out))
}

pub fn reading_set_attach_op(req: &Value) -> OpOutcome {
    if req.as_object().is_none() {
        return Err(err("NF-RDS-001", "reading-set-attach 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "task_id", "reading_set_id", "confirm", "reason", "by", "at"])?;
    let root = req_root(req)?;
    let root_str = root.to_string_lossy().replace('\\', "/");
    let (by, at, reason) = write_gate(req, "reading-set-attach")?;
    let task_id = req.get("task_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-RDS-001", "$.task_id", "缺必填字段 task_id（st_<16hex>）"))?.to_string();
    let rs_id = req.get("reading_set_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-RDS-001", "$.reading_set_id", "缺必填字段 reading_set_id（rd_<16hex>）"))?.to_string();
    let tshow = crate::slot_task::slot_task_show_op(&json!({"root": root_str, "task_id": task_id}))
        .map_err(|e| CoreError::new("NF-RDS-003").with_message(format!("读取 V6-45 任务 {task_id} 失败：{}", e.message)).at("$.task_id").with_fix(e.fix))?;
    let task = tshow.1.get("task").cloned().unwrap_or(Value::Null);
    let task_digest = sv(&task, "task_digest").to_string();
    let rs = load_stored_set(&root, &rs_id)?;
    if sv(&rs, "task_id") != task_id || sv(&rs, "task_digest") != task_digest {
        return Err(err_at("NF-RDS-042", "$.reading_set_id", format!("读集 {rs_id} 属于另一任务/旧任务版本（set task_id={} task_digest={}；当前 task_id={task_id} task_digest={task_digest}）：拒绝挂接", sv(&rs, "task_id"), sv(&rs, "task_digest")))
            .with_fix("对当前任务重新 nf reading-set build 得到新读集并 save，再 attach 新 id；旧读集保持不可变"));
    }
    let rel = format!("{ATTACHMENTS_DIR}/{task_id}.json");
    let path = root.join(ATTACHMENTS_DIR).join(format!("{task_id}.json"));
    let mut previous: Option<String> = None;
    let mut already = false;
    if path.is_file() {
        match read_attachment(&root, &task_id) {
            Ok(Some(old)) => {
                if sv(&old, "reading_set_id") == rs_id && sv(&old, "reading_set_digest") == sv(&rs, "reading_set_digest") && sv(&old, "task_digest") == task_digest {
                    already = true;
                } else {
                    previous = Some(sv(&old, "reading_set_id").to_string());
                }
            }
            Ok(None) => {}
            Err(e) => return Err(e),
        }
    }
    let mut rec = Map::new();
    rec.insert("schema".into(), json!("nf-reading-set-attachment/1"));
    rec.insert("task_id".into(), json!(task_id));
    rec.insert("task_digest".into(), json!(task_digest));
    rec.insert("reading_set_id".into(), json!(rs_id));
    rec.insert("reading_set_digest".into(), json!(sv(&rs, "reading_set_digest")));
    if let Some(prev) = &previous { rec.insert("previous_reading_set_id".into(), json!(prev)); }
    rec.insert("at".into(), json!(at));
    rec.insert("by".into(), json!(by));
    rec.insert("reason".into(), json!(reason));
    let ad = attachment_digest_of(&Value::Object(rec.clone()));
    rec.insert("attachment_digest".into(), json!(ad));
    let record = Value::Object(rec);
    self_check(ATTACHMENT_SCHEMA, &record)?;
    if !already {
        let bytes = canonical_string_allow_float(&record).into_bytes();
        atomic_write(&path, &bytes)?;
    }
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-reading-set-operation/1"));
    m.insert("action".into(), json!("attach"));
    m.insert("ok".into(), json!(true));
    m.insert("already".into(), json!(already));
    m.insert("changed".into(), json!(!already));
    m.insert("confirm".into(), json!(true));
    m.insert("by".into(), json!(record.get("by").cloned().unwrap_or(json!(by))));
    m.insert("reason".into(), json!(record.get("reason").cloned().unwrap_or(json!(reason))));
    m.insert("at".into(), json!(record.get("at").cloned().unwrap_or(json!(at))));
    m.insert("reading_set_id".into(), json!(rs_id));
    m.insert("reading_set_digest".into(), json!(sv(&rs, "reading_set_digest")));
    m.insert("task_id".into(), json!(task_id));
    m.insert("task_digest".into(), json!(task_digest));
    m.insert("path".into(), json!(rel));
    m.insert("attachment_path".into(), json!(rel));
    m.insert("attachment_digest".into(), json!(ad));
    m.insert("previous_reading_set_id".into(), match &previous { Some(p) => json!(p), None => Value::Null });
    let d = dg(&Value::Object(m.clone()));
    m.insert("receipt_digest".into(), json!(d));
    let out = Value::Object(m);
    self_check(OPERATION_SCHEMA, &out)?;
    Ok((0, out))
}
