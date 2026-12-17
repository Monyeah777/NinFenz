//! V6-50 供应商能力卡 / 模型无关路由
//! （nf-provider-capability/1 · nf-routing-request/1 · nf-route-plan/1 · nf-provider-list/1 ·
//!   nf-provider-validate/1 · nf-route-list/1 · nf-route-verify/1 · nf-provider-needs-attachment/1）。
//!
//! - 能力卡：每个 provider 声明 id/name/version/kind(local|online)/capabilities/context_limit(tokens)/
//!   cost{amount,unit:usd_per_1k_tokens}/privacy_level(public|organization|private|local_only)/
//!   offline/availability(available|degraded|unavailable)/limits/stats；provider_digest=sha256(canonical(归一化卡去掉自身))。
//! - 需求（needs，任务无关）：required_capabilities/min_context_tokens/min_privacy_level/requires_offline/max_cost；
//!   不写 provider/model 名（schema additionalProperties:false + 语义拒绝）。可挂 task/recipe 的 provider_needs
//!   （进 task_digest / recipe canonical digest；换 provider 不改 task/recipe）。
//! - 路由（只读 route-plan）：扫全部能力卡（local+online 永远全部出现在 candidates，不可用也列出并给 missing）；
//!   缺能力/上下文不足/隐私不足/不能离线/超成本/不可用逐项说明 need/value/required/actual/message；
//!   eligible=missing 为空；score 确定（见 SCORING）；chosen 取 eligible 中排序最优，否则 null（不静默 fallback）；
//!   任一能力卡无效/被改 → blocked=true、chosen=null（fail-closed），invalid_providers 逐条列出。
//!   plan_digest=sha256(canonical(计划去掉 id/source/plan_digest))：同 needs+同能力卡目录→同 plan_digest；
//!   不调用任何真实 provider，不联网。
//! - 存储：<root>/provider-cards/<id>.json；<root>/route-plans/rp_<plan_digest[:16]>.json（canonical 原子写）。
//! - 错误码：NF-RTE-001/002/003/004/010/014/020/021/022/032/033/040。
use crate::canonical::{canonical_string_allow_float, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const CARD_SCHEMA_NAME: &str = "nf-provider-capability";
pub const REQUEST_SCHEMA_NAME: &str = "nf-routing-request";
pub const PLAN_SCHEMA_NAME: &str = "nf-route-plan";
pub const LIST_SCHEMA_NAME: &str = "nf-provider-list";
pub const VALIDATE_SCHEMA_NAME: &str = "nf-provider-validate";
pub const ROUTE_LIST_SCHEMA_NAME: &str = "nf-route-list";
pub const ROUTE_VERIFY_SCHEMA_NAME: &str = "nf-route-verify";
pub const ATTACHMENT_SCHEMA_NAME: &str = "nf-provider-needs-attachment";
pub const PROVIDERS_DIR: &str = "provider-cards";
pub const PLANS_DIR: &str = "route-plans";
pub const COST_UNIT: &str = "usd_per_1k_tokens";
pub const SCORING: &str = "nf-route-score/1";
pub const MAX_CAPABILITIES: usize = 64;
pub const MAX_LIMITS: usize = 32;
pub const MAX_NEEDS_CAPS: usize = 64;
pub const PRIVACY_LEVELS: [&str; 4] = ["public", "organization", "private", "local_only"];
pub const PLAN_DIGEST_FIELDS: [&str; 15] = [
    "schema", "needs", "needs_digest", "scoring", "catalog_digest", "candidates", "chosen",
    "routable", "blocked", "candidate_count", "eligible_count", "local_count", "online_count",
    "invalid_providers", "summary",
];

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

fn hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))
}

fn now_iso() -> String {
    crate::runtime_variables::now_iso()
}

fn issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "severity": "error", "path": path, "message": message.into(), "fix": fix.into()})
}

fn first_issue_to_error(issues: &[Value], prefix: &str) -> CoreError {
    let i = issues.first().cloned().unwrap_or(Value::Null);
    let p = sv(&i, "path");
    let path = if p == "$" {
        prefix.to_string()
    } else if p.is_empty() {
        prefix.to_string()
    } else {
        format!("{prefix}{}", &p[1..])
    };
    let code = sv(&i, "code");
    let fix = sv(&i, "fix");
    let e = CoreError::new(if code.is_empty() { "NF-RTE-002" } else { code })
        .with_message(sv(&i, "message").to_string())
        .at(path);
    if fix.is_empty() { e } else { e.with_fix(fix) }
}

fn self_check(code: &str, schema_name: &str, value: &Value) -> Result<(), CoreError> {
    let issues = validate(schema_name, value);
    if issues.is_empty() {
        return Ok(());
    }
    let first = &issues[0];
    Err(err_at(code, &first.path, format!("内部输出不合 {schema_name}：{}", first.message))
        .with_fix("这是核心自检失败（不要手改数据）；请报告问题并保留输入"))
}

fn reject_unknown(req: &Value, allowed: &[&str], op: &str) -> Result<(), CoreError> {
    let Some(o) = req.as_object() else {
        return Err(err_at("NF-RTE-001", "$", format!("{op} 请求必须是 JSON object")));
    };
    for k in o.keys() {
        if !allowed.contains(&k.as_str()) {
            return Err(err_at("NF-RTE-001", &format!("$.{k}"), format!("{op} 不接受字段 {k}（只允许 {}）", allowed.join("/"))));
        }
    }
    Ok(())
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    match req.get("root").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()) {
        Some(r) => Ok(PathBuf::from(r)),
        None => Err(err_at("NF-RTE-001", "$.root", "缺必填字段 root（数据根目录字符串）")),
    }
}

fn opt_root(req: &Value) -> Result<Option<PathBuf>, CoreError> {
    match req.get("root") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(Some(PathBuf::from(s))),
        Some(_) => Err(err_at("NF-RTE-001", "$.root", "root 必须是非空字符串")),
    }
}

fn need_str(req: &Value, key: &str) -> Result<String, CoreError> {
    match req.get(key) {
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(s.trim().to_string()),
        Some(_) => Err(err_at("NF-RTE-001", &format!("$.{key}"), format!("{key} 必须是非空字符串"))),
        None => Err(err_at("NF-RTE-001", &format!("$.{key}"), format!("缺必填字段 {key}"))),
    }
}

fn opt_str(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.clone())),
        Some(_) => Err(err_at("NF-RTE-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

/// 只允许 root 内相对路径（无绝对路径/盘符/.. /空段/反斜杠）。
fn normalize_rel(raw: &str) -> Result<String, String> {
    let s = raw.trim();
    if s.is_empty() { return Err("路径为空".to_string()); }
    if s.len() > 300 { return Err("路径过长".to_string()); }
    if s.starts_with('/') || s.starts_with('\\') || s.contains(':') { return Err("不接受绝对路径/盘符".to_string()); }
    if s.contains('\\') { return Err("用 / 分隔的相对路径".to_string()); }
    let mut segs: Vec<&str> = Vec::new();
    for seg in s.split('/') {
        if seg.is_empty() || seg == "." { continue; }
        if seg == ".." { return Err("不接受 .. 逃逸路径".to_string()); }
        segs.push(seg);
    }
    if segs.is_empty() { return Err("路径为空".to_string()); }
    Ok(segs.join("/"))
}

fn atomic_write(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err("NF-RTE-010", format!("创建目录失败（{}）：{e}", dir.display())));
    }
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-prv-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-RTE-010", format!("写临时文件失败：{e}")));
    }
    if let Err(e) = fs::rename(&tmp, path) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-RTE-010", format!("落盘失败（{}）：{e}", path.display())));
    }
    Ok(())
}

// ================================================================ provider card normalize / digest

fn pv_issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    issue(code, path, message, fix)
}

fn valid_provider_id(s: &str) -> bool {
    let b = s.as_bytes();
    if b.len() < 2 || b.len() > 64 { return false; }
    if !b[0].is_ascii_lowercase() { return false; }
    b.iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'_' || *c == b'-')
}

fn valid_cap_name(s: &str) -> bool {
    let b = s.as_bytes();
    if b.len() < 2 || b.len() > 48 { return false; }
    if !b[0].is_ascii_lowercase() { return false; }
    b.iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'_')
}

fn valid_semver(s: &str) -> bool {
    let parts: Vec<&str> = s.split('.').collect();
    if parts.len() != 3 { return false; }
    for (i, p) in parts.iter().enumerate() {
        if p.is_empty() { return false; }
        if i == 0 && p.len() > 1 && p.starts_with('0') { return false; }
        if !p.bytes().all(|c| c.is_ascii_digit()) { return false; }
    }
    true
}

fn privacy_rank(level: &str) -> i64 {
    match level {
        "public" => 0,
        "organization" => 1,
        "private" => 2,
        "local_only" => 3,
        _ => -1,
    }
}

fn default_privacy() -> &'static str { "public" }

fn card_digest_no_digest(card: &Value) -> String {
    let mut m = card.as_object().cloned().unwrap_or_default();
    m.remove("provider_digest");
    dg(&Value::Object(m))
}

/// 归一化 + 语义校验；返回不含 provider_digest 的归一化卡（默认 version/limits/availability/stats 显式补齐）。
fn normalize_card(raw: &Value) -> Result<Value, Vec<Value>> {
    let Some(ro) = raw.as_object() else {
        return Err(vec![pv_issue("NF-RTE-002", "$", "provider 能力卡必须是 JSON object（nf-provider-capability/1）", "按 app/schema/nf-provider-capability.schema.json 写能力卡")]);
    };
    let mut probe = ro.clone();
    if !probe.contains_key("version") { probe.insert("version".into(), json!("1.0.0")); }
    if !probe.contains_key("limits") { probe.insert("limits".into(), json!([])); }
    if !probe.contains_key("availability") { probe.insert("availability".into(), json!("available")); }
    if !probe.contains_key("stats") { probe.insert("stats".into(), json!({})); }
    if !probe.contains_key("provider_digest") { probe.insert("provider_digest".into(), json!("0".repeat(64))); }
    let pv = Value::Object(probe.clone());
    let svs = validate(CARD_SCHEMA_NAME, &pv);
    if !svs.is_empty() {
        let mut out: Vec<Value> = Vec::new();
        for i in &svs {
            let code = if i.path.starts_with("$.provider_digest") { "NF-RTE-014" } else { "NF-RTE-002" };
            out.push(pv_issue(code, &i.path, format!("nf-provider-capability/1 不合法：{}", i.message), "按 app/schema/nf-provider-capability.schema.json 修；用 nf provider validate 定位 path"));
        }
        return Err(out);
    }
    let mut issues: Vec<Value> = Vec::new();
    let id = sv(&pv, "id").to_string();
    if !valid_provider_id(&id) {
        issues.push(pv_issue("NF-RTE-002", "$.id", format!("provider id 非法：{id:?}（^[a-z][a-z0-9_-]{{1,63}}$）"), "用小写字母开头的 2..64 位 [a-z0-9_-] id"));
    }
    let version = sv(&pv, "version").to_string();
    if !valid_semver(&version) {
        issues.push(pv_issue("NF-RTE-002", "$.version", format!("version 非法：{version:?}（semver x.y.z）"), "写 semver，如 1.0.0"));
    }
    // capabilities：排序去重（重复是语义错误）
    let mut caps: Vec<String> = Vec::new();
    let mut seen_caps: BTreeSet<String> = BTreeSet::new();
    if let Some(arr) = pv.get("capabilities").and_then(Value::as_array) {
        if arr.len() > MAX_CAPABILITIES {
            issues.push(pv_issue("NF-RTE-002", "$.capabilities", format!("capabilities 超过 {MAX_CAPABILITIES} 项"), "只声明需要的白名单能力名（小写 a-z0-9_）"));
        }
        for (i, c) in arr.iter().enumerate() {
            let s = c.as_str().unwrap_or("").to_string();
            if !valid_cap_name(&s) {
                issues.push(pv_issue("NF-RTE-002", &format!("$.capabilities[{i}]"), format!("能力名非法：{s:?}（^[a-z][a-z0-9_]{{1,47}}$）"), "用 text/json_schema/long_context 这类小写能力名"));
                continue;
            }
            if !seen_caps.insert(s.clone()) {
                issues.push(pv_issue("NF-RTE-003", &format!("$.capabilities[{i}]"), format!("能力名重复：{s}"), "每个能力名只声明一次"));
                continue;
            }
            caps.push(s);
        }
    }
    caps.sort();
    // limits：非空、≤240 字符、≤32 条
    let mut limits: Vec<String> = Vec::new();
    if let Some(arr) = pv.get("limits").and_then(Value::as_array) {
        if arr.len() > MAX_LIMITS {
            issues.push(pv_issue("NF-RTE-002", "$.limits", format!("limits 超过 {MAX_LIMITS} 条"), "限制说明归并成 ≤32 条短文本"));
        }
        for (i, l) in arr.iter().enumerate() {
            let s = l.as_str().unwrap_or("");
            if s.trim().is_empty() {
                issues.push(pv_issue("NF-RTE-002", &format!("$.limits[{i}]"), "limits 项不能为空字符串", "写该 provider 的已知限制（如需联网/需先拉取模型）；没有可写 []"));
                continue;
            }
            if s.chars().count() > 240 {
                issues.push(pv_issue("NF-RTE-002", &format!("$.limits[{i}]"), "limits 项超过 240 字符", "每条限制精简到 ≤240 字符"));
                continue;
            }
            limits.push(s.to_string());
        }
    }
    // stats：只保留白名单三个非负整数键
    let mut stats = Map::new();
    if let Some(so) = pv.get("stats").and_then(Value::as_object) {
        for k in ["latency_ms_p50", "throughput_tokens_per_second", "max_output_tokens"] {
            if let Some(x) = so.get(k) {
                stats.insert(k.to_string(), x.clone());
            }
        }
    }
    // cost 固定 unit
    let cost_amount = pv.get("cost").and_then(|c| c.get("amount")).and_then(Value::as_u64).unwrap_or(0);
    let cost = json!({"amount": cost_amount, "unit": COST_UNIT});
    if !issues.is_empty() {
        return Err(issues);
    }
    let mut norm = Map::new();
    norm.insert("schema".into(), json!("nf-provider-capability/1"));
    norm.insert("id".into(), json!(id));
    norm.insert("name".into(), json!(sv(&pv, "name")));
    norm.insert("version".into(), json!(version));
    norm.insert("kind".into(), json!(sv(&pv, "kind")));
    norm.insert("capabilities".into(), json!(caps));
    norm.insert("context_limit".into(), pv.get("context_limit").cloned().unwrap_or(json!(0)));
    norm.insert("cost".into(), cost);
    norm.insert("privacy_level".into(), json!(sv(&pv, "privacy_level")));
    norm.insert("offline".into(), pv.get("offline").cloned().unwrap_or(json!(false)));
    norm.insert("limits".into(), json!(limits));
    norm.insert("availability".into(), json!(sv(&pv, "availability")));
    norm.insert("stats".into(), Value::Object(stats));
    Ok(Value::Object(norm))
}

/// 归一化 + 计算/核对 provider_digest；raw 带 provider_digest 但不符→NF-RTE-014。
fn finalize_card(raw: &Value) -> Result<Value, Vec<Value>> {
    let mut norm = normalize_card(raw)?;
    let digest = card_digest_no_digest(&norm);
    if let Some(decl) = raw.get("provider_digest").and_then(Value::as_str) {
        if decl != digest {
            return Err(vec![pv_issue("NF-RTE-014", "$.provider_digest", format!("provider_digest 复算不符（声明 {decl}，按归一化内容复算 {digest}）：能力卡被改或摘要伪造"), "不要手改 provider_digest；用 nf provider save 重新保存能力卡；改内容后旧 route plan 会判过期")]);
        }
    }
    if let Some(o) = norm.as_object_mut() {
        o.insert("provider_digest".into(), json!(digest));
    }
    Ok(norm)
}

fn provider_path(root: &Path, id: &str) -> Result<PathBuf, CoreError> {
    if !valid_provider_id(id) {
        return Err(err_at("NF-RTE-001", "$.provider_id", format!("provider_id 非法：{id:?}（^[a-z][a-z0-9_-]{{1,63}}$）")));
    }
    Ok(root.join(PROVIDERS_DIR).join(format!("{id}.json")))
}

fn load_card_by_id(root: &Path, id: &str) -> Result<Value, CoreError> {
    let path = provider_path(root, id)?;
    let rel = format!("{PROVIDERS_DIR}/{id}.json");
    if !path.is_file() {
        return Err(err_at("NF-RTE-004", "$.provider_id", format!("provider 能力卡不存在：{id}（{rel} 未找到）"))
            .with_fix("先用 nf provider save --root D --card card.json 保存能力卡；或 nf provider list --root D 查看已有卡"));
    }
    let bytes = fs::read(&path).map_err(|e| err_at("NF-RTE-014", "$.provider_id", format!("provider 能力卡不可读（{rel}）：{e}")).with_fix("检查 <root>/provider-cards 权限/恢复文件"))?;
    let v: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-RTE-014", "$.provider_digest", format!("provider 能力卡不是合法 JSON（{rel}，被改/损坏）：{e}")).with_fix("恢复该能力卡文件；不要手改 provider-cards/*.json"))?;
    let norm = finalize_card(&v).map_err(|is| {
        let first = is.first().cloned().unwrap_or(Value::Null);
        let code = sv(&first, "code");
        let c = if code == "NF-RTE-014" { "NF-RTE-014" } else { "NF-RTE-014" };
        err_at(c, &sv(&first, "path"), format!("provider 能力卡 {rel} 不可用（被改/损坏/非归一化）：{}", sv(&first, "message")))
            .with_fix("恢复原能力卡文件；改能力卡用 nf provider save（旧 route plan 会判过期）；不要手改 provider-cards/*.json")
    })?;
    if sv(&norm, "id") != id {
        return Err(err_at("NF-RTE-014", "$.id", format!("provider 能力卡 {rel} 内 id（{}）与文件名不符（被改名/移动）", sv(&norm, "id")))
            .with_fix("恢复原文件名 <id>.json；或删除后用 nf provider save 保存正确 id 的卡"));
    }
    Ok(norm)
}

// ================================================================ catalog

struct Catalog {
    cards: Vec<Value>,
    invalid: Vec<Value>,
    digest: String,
}

fn catalog(root: &Path) -> Catalog {
    let base = root.join(PROVIDERS_DIR);
    let mut files: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(&base) {
        for ent in rd.flatten() {
            let path = ent.path();
            if !path.is_file() { continue; }
            let name = ent.file_name().to_string_lossy().to_string();
            if name.ends_with(".json") { files.push(name); }
        }
    }
    files.sort();
    let mut cards: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let mut entries: Vec<Value> = Vec::new();
    for f in files {
        let stem = f.strip_suffix(".json").unwrap_or(&f).to_string();
        let rel = format!("{PROVIDERS_DIR}/{f}");
        let path = base.join(&f);
        let check = (|| -> Result<Value, String> {
            if !valid_provider_id(&stem) { return Err(format!("文件名 provider id 非法：{stem:?}（^[a-z][a-z0-9_-]{{1,63}}$）")); }
            let bytes = fs::read(&path).map_err(|e| format!("能力卡不可读：{e}"))?;
            let v: Value = serde_json::from_slice(&bytes).map_err(|e| format!("能力卡不是合法 JSON（被改/损坏）：{e}"))?;
            let norm = finalize_card(&v).map_err(|is| {
                let first = is.first().cloned().unwrap_or(Value::Null);
                format!("能力卡不合法/被改：{} {}（path {}）", sv(&first, "code"), sv(&first, "message"), sv(&first, "path"))
            })?;
            if sv(&norm, "id") != stem {
                return Err(format!("能力卡内 id（{}）与文件名 {stem}.json 不符（被改名/移动）", sv(&norm, "id")));
            }
            Ok(norm)
        })();
        match check {
            Ok(card) => {
                entries.push(json!({"provider_id": stem, "provider_digest": sv(&card, "provider_digest")}));
                cards.push(card);
            }
            Err(msg) => {
                invalid.push(json!({"provider_id": stem, "path": rel, "code": "NF-RTE-014", "message": msg,
                    "fix": "恢复该能力卡原文件；或删除它后用 nf provider save 重新保存合法能力卡；不要手改 provider-cards/*.json"}));
                entries.push(json!({"provider_id": stem, "provider_digest": "invalid"}));
            }
        }
    }
    let digest = dg(&json!({"providers": entries}));
    Catalog { cards, invalid, digest }
}

fn card_summary(card: &Value) -> Value {
    json!({
        "id": sv(card, "id"), "name": sv(card, "name"), "version": sv(card, "version"),
        "kind": sv(card, "kind"), "capabilities": card.get("capabilities").cloned().unwrap_or(json!([])),
        "context_limit": card.get("context_limit").cloned().unwrap_or(json!(0)),
        "cost": card.get("cost").cloned().unwrap_or(json!({"amount": 0, "unit": COST_UNIT})),
        "privacy_level": sv(card, "privacy_level"), "offline": card.get("offline").cloned().unwrap_or(json!(false)),
        "availability": sv(card, "availability"), "limits": card.get("limits").cloned().unwrap_or(json!([])),
        "stats": card.get("stats").cloned().unwrap_or(json!({})), "provider_digest": sv(card, "provider_digest"),
    })
}

// ================================================================ needs / request

/// 归一化 needs（bare 对象）；返回不含 provider/model 的规范 needs。
fn normalize_needs_raw(raw: &Value) -> Result<Value, Vec<Value>> {
    if raw.as_object().is_none() {
        return Err(vec![pv_issue("NF-RTE-003", "$", "needs 必须是 JSON object（required_capabilities/min_context_tokens/min_privacy_level/requires_offline?/max_cost?）", "按 app/schema/nf-routing-request.schema.json $defs.needs 写需求；不写 provider/model 名")]);
    }
    let probe = json!({"schema": "nf-routing-request/1", "needs": raw});
    let ivs = validate(REQUEST_SCHEMA_NAME, &probe);
    if !ivs.is_empty() {
        let mut out: Vec<Value> = Vec::new();
        for i in &ivs {
            let p = if i.path == "$.needs" {
                "$".to_string()
            } else if let Some(rest) = i.path.strip_prefix("$.needs.") {
                format!("$.{rest}")
            } else if let Some(rest) = i.path.strip_prefix("$.needs[") {
                format!("$[{rest}")
            } else { i.path.clone() };
            out.push(pv_issue("NF-RTE-003", &p, format!("needs 不合法：{}", i.message), "按 app/schema/nf-routing-request.schema.json $defs.needs 修；needs 只接受 required_capabilities/min_context_tokens/min_privacy_level/requires_offline/max_cost（不得写 provider/model 名）"));
        }
        return Err(out);
    }
    let o = raw.as_object().unwrap();
    let mut caps: Vec<String> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    if let Some(arr) = o.get("required_capabilities").and_then(Value::as_array) {
        if arr.len() > MAX_NEEDS_CAPS {
            return Err(vec![pv_issue("NF-RTE-003", "$.required_capabilities", format!("required_capabilities 超过 {MAX_NEEDS_CAPS} 项"), "只声明真正必需的能力（≤64）")]);
        }
        for (i, c) in arr.iter().enumerate() {
            let s = c.as_str().unwrap_or("").to_string();
            if !valid_cap_name(&s) {
                return Err(vec![pv_issue("NF-RTE-003", &format!("$.required_capabilities[{i}]"), format!("能力名非法：{s:?}（^[a-z][a-z0-9_]{{1,47}}$）"), "用小写能力名（text/json_schema/vision 等）")]);
            }
            if !seen.insert(s.clone()) {
                return Err(vec![pv_issue("NF-RTE-003", &format!("$.required_capabilities[{i}]"), format!("能力名重复：{s}"), "每个能力名只声明一次")]);
            }
            caps.push(s);
        }
    }
    caps.sort();
    let min_ctx = o.get("min_context_tokens").and_then(Value::as_u64).unwrap_or(0);
    let priv_level = sv(raw, "min_privacy_level").to_string();
    if privacy_rank(&priv_level) < 0 {
        return Err(vec![pv_issue("NF-RTE-003", "$.min_privacy_level", format!("未知隐私级别：{priv_level:?}（只允许 public|organization|private|local_only）"), "按 public < organization < private < local_only 选最低可接受级别")]);
    }
    let offline = raw.get("requires_offline").and_then(Value::as_bool).unwrap_or(false);
    let max_cost = match raw.get("max_cost") {
        None | Some(Value::Null) => None,
        Some(Value::Number(n)) => Some(n.as_u64().unwrap_or(0)),
        Some(_) => return Err(vec![pv_issue("NF-RTE-003", "$.max_cost", "max_cost 必须是非负整数或 null", "max_cost 单位同 cost.unit（usd_per_1k_tokens），如 0 表示只用免费 provider")]),
    };
    Ok(json!({
        "required_capabilities": caps,
        "min_context_tokens": min_ctx,
        "min_privacy_level": priv_level,
        "requires_offline": offline,
        "max_cost": max_cost.map(|v| json!(v)).unwrap_or(Value::Null),
    }))
}

fn request_id_for(needs_digest: &str) -> String {
    format!("rr_{}", &needs_digest[..16])
}

/// 归一化 nf-routing-request/1 → (归一化 request(含 request_digest), needs, needs_digest)。
fn normalize_request(raw: &Value) -> Result<(Value, Value, String), CoreError> {
    let Some(ro) = raw.as_object() else {
        return Err(err_at("NF-RTE-003", "$.request", "request 必须是 JSON object（nf-routing-request/1）"));
    };
    let raw_needs = ro.get("needs").cloned().unwrap_or(Value::Null);
    let needs = normalize_needs_raw(&raw_needs).map_err(|is| first_issue_to_error(&is, "$.request.needs"))?;
    let needs_digest = dg(&needs);
    let derived_id = request_id_for(&needs_digest);
    let mut probe = ro.clone();
    probe.insert("needs".into(), needs.clone());
    if !probe.contains_key("id") { probe.insert("id".into(), json!(derived_id)); }
    if !probe.contains_key("request_digest") { probe.insert("request_digest".into(), json!("0".repeat(64))); }
    let pv = Value::Object(probe.clone());
    let ivs = validate(REQUEST_SCHEMA_NAME, &pv);
    if let Some(i) = ivs.first() {
        return Err(err_at("NF-RTE-003", &format!("$.request{}", if i.path == "$" { String::new() } else { i.path[1..].to_string() }),
            format!("nf-routing-request/1 不合法：{}", i.message))
            .with_fix("按 app/schema/nf-routing-request.schema.json 修；request 只带 id/needs/task_id/recipe_path/request_digest（provider 不在需求里）"));
    }
    if let Some(decl) = ro.get("id").and_then(Value::as_str) {
        if decl != derived_id {
            return Err(err_at("NF-RTE-014", "$.request.id", format!("request id {decl} 与 needs 派生 id {derived_id} 不符（id=rr_<needs_digest[:16]>）")).with_fix("删掉手写 id 让核心派生，或改成正确的 rr_…"));
        }
    }
    let task_id = opt_str(raw, "task_id")?;
    let recipe_path = opt_str(raw, "recipe_path")?;
    if task_id.is_some() && recipe_path.is_some() {
        return Err(err_at("NF-RTE-001", "$.request", "request 的 task_id 与 recipe_path 只能给一个（来源二选一）"));
    }
    let mut out = Map::new();
    out.insert("schema".into(), json!("nf-routing-request/1"));
    out.insert("id".into(), json!(derived_id));
    out.insert("needs".into(), needs.clone());
    if let Some(t) = &task_id { out.insert("task_id".into(), json!(t)); }
    if let Some(p) = &recipe_path { out.insert("recipe_path".into(), json!(p)); }
    let mut req = Value::Object(out);
    let rd = dg(&req);
    if let Some(decl) = ro.get("request_digest").and_then(Value::as_str) {
        if decl != rd {
            return Err(err_at("NF-RTE-014", "$.request.request_digest", format!("request_digest 复算不符（声明 {decl}，复算 {rd}）：请求被改/伪造")).with_fix("不要手改 request_digest；让 nf route plan --request 归一化计算，或删掉该字段重算"));
        }
    }
    if let Some(o) = req.as_object_mut() { o.insert("request_digest".into(), json!(rd)); }
    Ok((req, needs, needs_digest))
}

// ================================================================ route computation

fn need_met(need: &str, value: &str, required: Value, actual: Value) -> Value {
    json!({"need": need, "value": value, "required": required, "actual": actual})
}

fn need_missing(need: &str, value: &str, required: Value, actual: Value, message: impl Into<String>) -> Value {
    json!({"need": need, "value": value, "required": required, "actual": actual, "message": message.into()})
}

struct Eval {
    eligible: bool,
    met: Vec<Value>,
    missing: Vec<Value>,
    score: i64,
}

fn evaluate_card(card: &Value, needs: &Value) -> Eval {
    let caps: BTreeSet<String> = card.get("capabilities").and_then(Value::as_array).map(|a| {
        a.iter().filter_map(|v| v.as_str().map(str::to_string)).collect()
    }).unwrap_or_default();
    let req_caps: Vec<String> = needs.get("required_capabilities").and_then(Value::as_array).map(|a| {
        a.iter().filter_map(|v| v.as_str().map(str::to_string)).collect()
    }).unwrap_or_default();
    let mut met: Vec<Value> = Vec::new();
    let mut missing: Vec<Value> = Vec::new();
    for c in &req_caps {
        if caps.contains(c) {
            met.push(need_met("capability", c, json!(true), json!(true)));
        } else {
            missing.push(need_missing("capability", c, json!(true), json!(false), format!("缺能力：未声明 {c}")));
        }
    }
    let min_ctx = needs.get("min_context_tokens").and_then(Value::as_u64).unwrap_or(0) as i64;
    let ctx_limit = card.get("context_limit").and_then(Value::as_u64).unwrap_or(0) as i64;
    if ctx_limit >= min_ctx {
        met.push(need_met("context", "min_context_tokens", json!(min_ctx), json!(ctx_limit)));
    } else {
        missing.push(need_missing("context", "min_context_tokens", json!(min_ctx), json!(ctx_limit),
            format!("上下文上限不足：{ctx_limit} tokens < 需要 {min_ctx} tokens（差 {}）", min_ctx - ctx_limit)));
    }
    let need_priv = sv(needs, "min_privacy_level");
    let card_priv = sv(card, "privacy_level");
    if privacy_rank(card_priv) >= privacy_rank(need_priv) {
        met.push(need_met("privacy", "min_privacy_level", json!(need_priv), json!(card_priv)));
    } else {
        missing.push(need_missing("privacy", "min_privacy_level", json!(need_priv), json!(card_priv),
            format!("隐私级别不足：{card_priv} < 需要 {need_priv}（public < organization < private < local_only）")));
    }
    let requires_offline = needs.get("requires_offline").and_then(Value::as_bool).unwrap_or(false);
    let offline = card.get("offline").and_then(Value::as_bool).unwrap_or(false);
    if requires_offline {
        if offline {
            met.push(need_met("offline", "requires_offline", json!(true), json!(true)));
        } else {
            missing.push(need_missing("offline", "requires_offline", json!(true), json!(false),
                "不能离线运行：offline=false，需要离线可用"));
        }
    }
    if let Some(max_cost) = needs.get("max_cost").and_then(Value::as_u64) {
        let cost = card.get("cost").and_then(|c| c.get("amount")).and_then(Value::as_u64).unwrap_or(0);
        if cost <= max_cost {
            met.push(need_met("cost", "max_cost", json!(max_cost), json!(cost)));
        } else {
            missing.push(need_missing("cost", "max_cost", json!(max_cost), json!(cost),
                format!("成本超预算：{cost} > 上限 {max_cost}（单位 {COST_UNIT}）")));
        }
    }
    let availability = sv(card, "availability");
    if availability == "unavailable" {
        missing.push(need_missing("availability", "availability", json!("available"), json!("unavailable"),
            "provider 当前不可用：availability=unavailable"));
    } else {
        met.push(need_met("availability", "availability", json!("available"), json!(availability)));
    }
    // score：确定性偏好分（只在 eligible 间排序；不可用/被改卡不参与）
    let mut score: i64 = 100;
    score += privacy_rank(card_priv).max(0) * 10;
    if offline { score += 10; }
    if sv(card, "kind") == "local" { score += 10; }
    if ctx_limit > min_ctx { score += ((ctx_limit - min_ctx) / 1024).min(20); }
    let cost = card.get("cost").and_then(|c| c.get("amount")).and_then(Value::as_u64).unwrap_or(0) as i64;
    score -= cost.min(20);
    if availability == "degraded" { score -= 5; }
    Eval { eligible: missing.is_empty(), met, missing, score }
}

fn plan_digest_of(plan: &Value) -> String {
    let mut m = Map::new();
    if let Some(o) = plan.as_object() {
        for k in PLAN_DIGEST_FIELDS {
            if let Some(v) = o.get(k) {
                m.insert(k.to_string(), v.clone());
            }
        }
    }
    dg(&Value::Object(m))
}

fn join_missing(msgs: &[String]) -> String {
    msgs.join("；")
}

fn build_plan(root: &Path, needs: &Value, source: Value) -> Value {
    let cat = catalog(root);
    let mut rows: Vec<(Value, Eval)> = Vec::new();
    for card in &cat.cards {
        let ev = evaluate_card(card, needs);
        rows.push((card.clone(), ev));
    }
    let blocked = !cat.invalid.is_empty();
    let eligible_count = rows.iter().filter(|(_, e)| e.eligible).count();
    let mut winner: Option<usize> = None;
    if !blocked {
        for (i, (card, ev)) in rows.iter().enumerate() {
            if !ev.eligible { continue; }
            let cost = card.get("cost").and_then(|c| c.get("amount")).and_then(Value::as_u64).unwrap_or(0);
            let ctx = card.get("context_limit").and_then(Value::as_u64).unwrap_or(0);
            let pid = sv(card, "id");
            winner = match winner {
                None => Some(i),
                Some(b) => {
                    let bc = &rows[b].0;
                    let bev = &rows[b].1;
                    let bcost = bc.get("cost").and_then(|c| c.get("amount")).and_then(Value::as_u64).unwrap_or(0);
                    let bctx = bc.get("context_limit").and_then(Value::as_u64).unwrap_or(0);
                    let bpid = sv(bc, "id");
                    let better = ev.score > bev.score
                        || (ev.score == bev.score && cost < bcost)
                        || (ev.score == bev.score && cost == bcost && ctx > bctx)
                        || (ev.score == bev.score && cost == bcost && ctx == bctx && pid < bpid);
                    if better { Some(i) } else { Some(b) }
                }
            };
        }
    }
    let winner_id = winner.map(|i| sv(&rows[i].0, "id").to_string());
    let mut candidates: Vec<Value> = Vec::new();
    for (i, (card, ev)) in rows.iter().enumerate() {
        let cost = card.get("cost").and_then(|c| c.get("amount")).and_then(Value::as_u64).unwrap_or(0);
        let ctx = card.get("context_limit").and_then(Value::as_u64).unwrap_or(0);
        let pid = sv(card, "id");
        let chosen = winner == Some(i);
        let why = if !ev.eligible {
            let mut msgs: Vec<String> = ev.missing.iter().filter_map(|m| m.get("message").and_then(Value::as_str).map(str::to_string)).collect();
            if ev.missing.is_empty() { msgs.push("不满足需求".to_string()); }
            format!("不合格：{}", join_missing(&msgs))
        } else if blocked {
            "合格，但存在无效 provider 能力卡（blocked fail-closed）：本次不选择任何 provider".to_string()
        } else if chosen {
            let mut s = format!("合格且被选中：按 score 降序/cost 升序/context_limit 降序/provider_id 升序排序第一（score={}, cost={}, context_limit={}）", ev.score, cost, ctx);
            if sv(card, "availability") == "degraded" { s.push_str("；availability=degraded（已扣 5 分）"); }
            s
        } else {
            let mut s = format!("合格但未选中：排序在 {} 之后（score={}, cost={}, context_limit={}）", winner_id.clone().unwrap_or_default(), ev.score, cost, ctx);
            if sv(card, "availability") == "degraded" { s.push_str("；availability=degraded（已扣 5 分）"); }
            s
        };
        let mut cand = card_summary(card);
        if let Some(co) = cand.as_object_mut() { co.remove("schema"); }
        let mut m = cand.as_object().cloned().unwrap_or_default();
        m.insert("provider_id".into(), json!(pid));
        m.remove("id");
        m.insert("eligible".into(), json!(ev.eligible));
        m.insert("met".into(), Value::Array(ev.met.clone()));
        m.insert("missing".into(), Value::Array(ev.missing.clone()));
        m.insert("score".into(), json!(ev.score));
        m.insert("why".into(), json!(why));
        m.insert("chosen".into(), json!(chosen));
        candidates.push(Value::Object(m));
    }
    let chosen = winner.map(|i| {
        let card = &rows[i].0;
        let ev = &rows[i].1;
        json!({
            "provider_id": sv(card, "id"), "name": sv(card, "name"), "kind": sv(card, "kind"),
            "provider_digest": sv(card, "provider_digest"), "score": ev.score,
        })
    }).unwrap_or(Value::Null);
    let local_count = cat.cards.iter().filter(|c| sv(c, "kind") == "local").count();
    let online_count = cat.cards.iter().filter(|c| sv(c, "kind") == "online").count();
    let routable = !blocked && eligible_count > 0;
    let summary = if blocked {
        let ids: Vec<String> = cat.invalid.iter().filter_map(|i| i.get("provider_id").and_then(Value::as_str).map(str::to_string)).collect();
        format!("blocked：存在 {} 张无效 provider 能力卡（{}），fail-closed 不做路由选择（chosen=null）；候选 {}（local {} / online {}），其中符合需求 {}，但仍不选择；用 nf provider list 查看 invalid",
            cat.invalid.len(), ids.join(","), candidates.len(), local_count, online_count, eligible_count)
    } else if candidates.is_empty() {
        "无 provider 能力卡：无法路由（chosen=null）；先用 nf provider save --root D --card card.json 保存本地/在线能力卡".to_string()
    } else if winner.is_none() {
        format!("无合格 provider：候选 {}（local {} / online {}）均不满足需求（chosen=null）；逐项缺项见 candidates[].missing", candidates.len(), local_count, online_count)
    } else {
        format!("候选 {}（local {} / online {}）；符合需求 {}；chosen={}（score={}）",
            candidates.len(), local_count, online_count, eligible_count,
            winner_id.clone().unwrap_or_default(), rows[winner.unwrap()].1.score)
    };
    let mut plan = Map::new();
    plan.insert("schema".into(), json!("nf-route-plan/1"));
    plan.insert("needs".into(), needs.clone());
    plan.insert("needs_digest".into(), json!(dg(needs)));
    plan.insert("scoring".into(), json!(SCORING));
    plan.insert("catalog_digest".into(), json!(cat.digest));
    plan.insert("candidates".into(), Value::Array(candidates));
    plan.insert("chosen".into(), chosen);
    plan.insert("routable".into(), json!(routable));
    plan.insert("blocked".into(), json!(blocked));
    plan.insert("candidate_count".into(), json!(rows.len()));
    plan.insert("eligible_count".into(), json!(eligible_count));
    plan.insert("local_count".into(), json!(local_count));
    plan.insert("online_count".into(), json!(online_count));
    plan.insert("invalid_providers".into(), Value::Array(cat.invalid.clone()));
    plan.insert("summary".into(), json!(summary));
    let mut plan_v = Value::Object(plan.clone());
    let pd = plan_digest_of(&plan_v);
    let id = format!("rp_{}", &pd[..16]);
    if let Some(o) = plan_v.as_object_mut() {
        o.insert("id".into(), json!(id));
        o.insert("source".into(), source);
        o.insert("plan_digest".into(), json!(pd));
    }
    plan_v
}

/// route-plan / route-save 共用：解析来源（needs | request | task_id | recipe_path）并计算计划。
fn compute_plan_from_req(req: &Value) -> Result<(Value, PathBuf), CoreError> {
    let root = req_root(req)?;
    let has_needs = req.get("needs").filter(|v| !v.is_null()).is_some();
    let has_request = req.get("request").filter(|v| !v.is_null()).is_some();
    let has_task = opt_str(req, "task_id")?.map(|s| !s.trim().is_empty()).unwrap_or(false);
    let has_recipe = opt_str(req, "recipe_path")?.map(|s| !s.trim().is_empty()).unwrap_or(false);
    let n = (has_needs as u8) + (has_request as u8) + (has_task as u8) + (has_recipe as u8);
    if n != 1 {
        return Err(err_at("NF-RTE-001", "$.needs", "needs / request / task_id / recipe_path 必须且只能给一个（内联需求、routing-request、或挂接 provider_needs 的 task/recipe）"));
    }
    let (needs, source): (Value, Value);
    if has_needs {
        let raw = req.get("needs").cloned().unwrap_or(Value::Null);
        needs = normalize_needs_raw(&raw).map_err(|is| first_issue_to_error(&is, "$.needs"))?;
        source = json!({"kind": "needs"});
    } else if has_request {
        let raw = req.get("request").cloned().unwrap_or(Value::Null);
        let (norm_req, n, _nd) = normalize_request(&raw)?;
        needs = n;
        source = json!({"kind": "request", "id": sv(&norm_req, "id")});
    } else if has_task {
        let task_id = opt_str(req, "task_id")?.unwrap_or_default().trim().to_string();
        if !(task_id.len() == 19 && task_id.starts_with("st_") && task_id[3..].bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))) {
            return Err(err_at("NF-RTE-021", "$.task_id", format!("task_id 非法：{task_id:?}（应为 st_<16 位小写 hex>）")));
        }
        let shown = match crate::slot_task::slot_task_show_op(&json!({"root": root.to_string_lossy(), "task_id": task_id})) {
            Ok((0, r)) => r,
            Ok((_, r)) => {
                let is = r.get("issues").and_then(Value::as_array).cloned().unwrap_or_default();
                let first = is.first().cloned().unwrap_or(Value::Null);
                return Err(err_at("NF-RTE-021", "$.task_id", format!("任务 {task_id} 校验不过，无法读取 provider_needs：{}", sv(&first, "message"))).with_fix(sv(&first, "fix")));
            }
            Err(e) => return Err(err_at("NF-RTE-021", "$.task_id", format!("读取/校验任务 {task_id} 失败：{} [{}]", e.message, e.code)).with_fix("用 nf slot-task show --root D --id st_… 核对任务；被改的任务不要用")),
        };
        let Some(task) = shown.get("task").filter(|v| v.is_object()) else {
            return Err(err_at("NF-RTE-021", "$.task_id", format!("任务 {task_id} 的校验报告缺 task（内部不一致）")));
        };
        let Some(pn) = task.get("provider_needs") else {
            return Err(err_at("NF-RTE-003", "$.provider_needs", format!("任务 {task_id} 未声明 provider_needs（不能用 --task-id 路由）")).with_fix("用 nf route attach-needs --target task --task-id … --needs needs.json --confirm --reason … 挂接需求（生成新 task 版本）；或改用 --request/--needs"));
        };
        needs = normalize_needs_raw(pn).map_err(|is| first_issue_to_error(&is, "$.provider_needs"))?;
        source = json!({"kind": "task", "id": task_id});
    } else {
        let raw = opt_str(req, "recipe_path")?.unwrap_or_default();
        let rel = normalize_rel(&raw).map_err(|e| err_at("NF-RTE-022", "$.recipe_path", format!("recipe_path 非法：{e}（{raw:?}）")).with_fix("给 root 内相对路径，如 recipes/rcp-xxx.json"))?;
        let path = root.join(&rel);
        if !path.is_file() {
            return Err(err_at("NF-RTE-022", "$.recipe_path", format!("recipe 不存在：{rel}（root 内相对路径）")).with_fix("给已存在的 nf-recipe/1 文件路径（<root>/recipes/*.json）"));
        }
        let bytes = fs::read(&path).map_err(|e| err_at("NF-RTE-022", "$.recipe_path", format!("读取 recipe 失败（{rel}）：{e}")))?;
        let recipe: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-RTE-022", "$.recipe_path", format!("recipe 不是合法 JSON（{rel}）：{e}")))?;
        let ivs = validate("nf-recipe", &recipe);
        if let Some(i) = ivs.first() {
            return Err(err_at("NF-RTE-022", &i.path, format!("recipe 不合 nf-recipe/1（{rel}）：{}", i.message)).with_fix("先用 nf recipe validate 校验配方，再路由"));
        }
        let Some(pn) = recipe.get("provider_needs") else {
            return Err(err_at("NF-RTE-003", "$.provider_needs", format!("recipe {rel} 未声明 provider_needs（不能用 --recipe-path 路由）")).with_fix("用 nf route attach-needs --target recipe --recipe-path … --needs needs.json --confirm --reason … 挂接需求；或改用 --request/--needs"));
        };
        needs = normalize_needs_raw(pn).map_err(|is| first_issue_to_error(&is, "$.provider_needs"))?;
        source = json!({"kind": "recipe", "path": rel});
    }
    let plan = build_plan(&root, &needs, source);
    self_check("NF-RTE-040", PLAN_SCHEMA_NAME, &plan)?;
    Ok((plan, root))
}

// ================================================================ ops: provider cards

fn validate_op_result(source: &str, card: Option<Value>, issues: Vec<Value>, digest: Option<String>) -> Value {
    let ok = issues.is_empty();
    let mut report = json!({
        "schema": "nf-provider-validate/1", "ok": ok, "source": source,
        "card": card.unwrap_or(Value::Null),
        "provider_digest": digest.map(|d| json!(d)).unwrap_or(Value::Null),
        "issues": issues,
    });
    let vd = dg(&report);
    if let Some(o) = report.as_object_mut() { o.insert("validate_digest".into(), json!(vd)); }
    report
}

pub fn provider_card_save_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "card"], "provider-card-save")?;
    let root = req_root(req)?;
    let Some(raw) = req.get("card") else {
        return Err(err_at("NF-RTE-001", "$.card", "缺必填字段 card（nf-provider-capability/1 对象）"));
    };
    let norm = finalize_card(raw).map_err(|is| first_issue_to_error(&is, "$.card"))?;
    let id = sv(&norm, "id").to_string();
    let digest = sv(&norm, "provider_digest").to_string();
    let path = provider_path(&root, &id)?;
    let rel = format!("{PROVIDERS_DIR}/{id}.json");
    if path.is_file() {
        let bytes = fs::read(&path).map_err(|e| err_at("NF-RTE-010", "$.card", format!("读取已存在能力卡 {rel} 失败：{e}")).with_fix("检查 <root>/provider-cards 权限后重试"))?;
        if let Ok(existing) = serde_json::from_slice::<Value>(&bytes) {
            if let Ok(ex) = finalize_card(&existing) {
                if sv(&ex, "id") == id && sv(&ex, "provider_digest") == digest && ex == norm {
                    return Ok((0, ex));
                }
            }
        }
        // 已存在同 id 不同内容/被改：显式 save 覆盖为新的合法归一化卡（新 provider_digest；旧 route plan 将判过期）
    }
    let bytes = canonical_string_allow_float(&norm).into_bytes();
    atomic_write(&path, &bytes)?;
    self_check("NF-RTE-040", CARD_SCHEMA_NAME, &norm)?;
    Ok((0, norm))
}

pub fn provider_card_show_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "provider_id"], "provider-card-show")?;
    let root = req_root(req)?;
    let id = need_str(req, "provider_id")?;
    let card = load_card_by_id(&root, &id)?;
    Ok((0, card))
}

pub fn provider_card_list_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root"], "provider-card-list")?;
    let root = req_root(req)?;
    let cat = catalog(&root);
    let providers: Vec<Value> = cat.cards.iter().map(card_summary).collect();
    let local_count = cat.cards.iter().filter(|c| sv(c, "kind") == "local").count();
    let online_count = cat.cards.iter().filter(|c| sv(c, "kind") == "online").count();
    let list_digest = dg(&json!({"providers": providers, "invalid": cat.invalid}));
    let out = json!({
        "schema": "nf-provider-list/1", "count": providers.len(),
        "local_count": local_count, "online_count": online_count,
        "providers": providers, "invalid": cat.invalid, "list_digest": list_digest,
    });
    self_check("NF-RTE-040", LIST_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

pub fn provider_card_validate_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "card", "provider_id"], "provider-card-validate")?;
    let has_card = req.get("card").filter(|v| !v.is_null()).is_some();
    let has_id = opt_str(req, "provider_id")?.map(|s| !s.trim().is_empty()).unwrap_or(false);
    if has_card && has_id {
        return Err(err_at("NF-RTE-001", "$.card", "card 与 provider_id 只能给一个（内联卡或已存卡）"));
    }
    if !has_card && !has_id {
        return Err(err_at("NF-RTE-001", "$.card", "缺必填：给 card（内联能力卡）或 root+provider_id（已存卡）"));
    }
    let (source, card_opt, issues, dig):
        (&str, Option<Value>, Vec<Value>, Option<String>);
    if has_card {
        let raw = req.get("card").cloned().unwrap_or(Value::Null);
        match finalize_card(&raw) {
            Ok(c) => {
                dig = Some(sv(&c, "provider_digest").to_string());
                card_opt = Some(c);
                issues = Vec::new();
            }
            Err(is) => {
                let mut mapped: Vec<Value> = Vec::new();
                for mut i in is {
                    let p = sv(&i, "path").to_string();
                    if let Some(o) = i.as_object_mut() {
                        let np = if p == "$" { "$.card".to_string() } else { format!("$.card{}", &p[1..]) };
                        o.insert("path".into(), json!(np));
                        o.insert("severity".into(), json!("error"));
                    }
                    mapped.push(i);
                }
                card_opt = None;
                issues = mapped;
                dig = None;
            }
        }
        source = "inline";
    } else {
        source = "stored";
        let id = opt_str(req, "provider_id")?.unwrap_or_default();
        let res = match req_root(req) {
            Ok(root) => load_card_by_id(&root, id.trim()),
            Err(e) => Err(e),
        };
        match res {
            Ok(c) => {
                dig = Some(sv(&c, "provider_digest").to_string());
                card_opt = Some(c);
                issues = Vec::new();
            }
            Err(e) => {
                issues = vec![issue(&e.code, e.path.as_deref().unwrap_or("$"), e.message, e.fix)];
                card_opt = None;
                dig = None;
            }
        }
    }
    let report = validate_op_result(source, card_opt, issues, dig);
    self_check("NF-RTE-040", VALIDATE_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

// ================================================================ ops: route

pub fn route_plan_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "needs", "request", "task_id", "recipe_path"], "route-plan")?;
    let (plan, _root) = compute_plan_from_req(req)?;
    Ok((0, plan))
}

pub fn route_save_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "needs", "request", "task_id", "recipe_path"], "route-save")?;
    let (plan, root) = compute_plan_from_req(req)?;
    let id = sv(&plan, "id").to_string();
    let digest = sv(&plan, "plan_digest").to_string();
    let dir = root.join(PLANS_DIR);
    let path = dir.join(format!("{id}.json"));
    let rel = format!("{PLANS_DIR}/{id}.json");
    if path.is_file() {
        let bytes = fs::read(&path).map_err(|e| err_at("NF-RTE-010", "$.root", format!("读取已存在路线计划 {rel} 失败：{e}")).with_fix("检查 <root>/route-plans 权限后重试"))?;
        let existing: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-RTE-014", "$.plan_id", format!("已存在路线计划 {rel} 不是合法 JSON（被改/损坏）：{e}")).with_fix("恢复该计划文件；不要手改 route-plans/*.json"))?;
        let ex_ok = validate(PLAN_SCHEMA_NAME, &existing).is_empty()
            && sv(&existing, "plan_digest") == plan_digest_of(&existing)
            && sv(&existing, "plan_digest") == digest
            && existing == plan;
        if ex_ok {
            return Ok((0, existing));
        }
        return Err(err_at("NF-RTE-014", "$.plan_id", format!("路线计划 {rel} 已存在但内容/摘要与本次重算不一致（被改/伪造）：拒覆盖")).with_fix("恢复/删除被改的路线计划后重跑 nf route save；不要手改 route-plans/*.json"));
    }
    let bytes = canonical_string_allow_float(&plan).into_bytes();
    atomic_write(&path, &bytes)?;
    self_check("NF-RTE-040", PLAN_SCHEMA_NAME, &plan)?;
    Ok((0, plan))
}

fn load_plan_by_id(root: &Path, plan_id: &str) -> Result<Value, CoreError> {
    let ok_id = plan_id.len() == 19 && plan_id.starts_with("rp_") && plan_id[3..].bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'));
    if !ok_id {
        return Err(err_at("NF-RTE-001", "$.plan_id", format!("plan_id 非法：{plan_id:?}（应为 rp_<16 位小写 hex>）")));
    }
    let path = root.join(PLANS_DIR).join(format!("{plan_id}.json"));
    let rel = format!("{PLANS_DIR}/{plan_id}.json");
    if !path.is_file() {
        return Err(err_at("NF-RTE-004", "$.plan_id", format!("路线计划不存在：{rel}")).with_fix("用 nf route list --root D 查看已存计划；或 nf route save --root D --request req.json 保存计划"));
    }
    let bytes = fs::read(&path).map_err(|e| err_at("NF-RTE-014", "$.plan_id", format!("路线计划不可读（{rel}）：{e}")).with_fix("检查 <root>/route-plans 权限/恢复文件"))?;
    let v: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-RTE-014", "$.plan_digest", format!("路线计划不是合法 JSON（{rel}，被改/损坏）：{e}")).with_fix("恢复该计划文件；不要手改 route-plans/*.json"))?;
    let ivs = validate(PLAN_SCHEMA_NAME, &v);
    if let Some(i) = ivs.first() {
        return Err(err_at("NF-RTE-014", &i.path, format!("路线计划 {rel} 不合 nf-route-plan/1（被改/损坏）：{}", i.message)).with_fix("恢复原计划文件；用 nf route plan/route save 重新生成"));
    }
    let decl = sv(&v, "plan_digest").to_string();
    let computed = plan_digest_of(&v);
    if decl != computed {
        return Err(err_at("NF-RTE-014", "$.plan_digest", format!("路线计划 {plan_id} plan_digest 复算不符（声明 {decl}，复算 {computed}）：被改/伪造")).with_fix("不要手改路线计划；用 nf route plan 重新计算并 route save"));
    }
    let want_id = format!("rp_{}", &computed[..16]);
    if sv(&v, "id") != want_id {
        return Err(err_at("NF-RTE-014", "$.id", format!("路线计划 id {} 与 plan_digest 派生 id {want_id} 不符", sv(&v, "id"))).with_fix("不要手改路线计划；用 nf route plan 重新计算并 route save"));
    }
    Ok(v)
}

pub fn route_show_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "plan_id"], "route-show")?;
    let root = req_root(req)?;
    let id = need_str(req, "plan_id")?;
    let plan = load_plan_by_id(&root, &id)?;
    Ok((0, plan))
}

pub fn route_list_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root"], "route-list")?;
    let root = req_root(req)?;
    let base = root.join(PLANS_DIR);
    let mut files: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(&base) {
        for ent in rd.flatten() {
            if !ent.path().is_file() { continue; }
            let name = ent.file_name().to_string_lossy().to_string();
            if name.ends_with(".json") { files.push(name); }
        }
    }
    files.sort();
    let mut plans: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for f in files {
        let rel = format!("{PLANS_DIR}/{f}");
        let path = base.join(&f);
        let stem = f.strip_suffix(".json").unwrap_or(&f).to_string();
        let check = (|| -> Result<Value, CoreError> {
            let bytes = fs::read(&path).map_err(|e| err("NF-RTE-014", format!("计划不可读：{e}")))?;
            let v: Value = serde_json::from_slice(&bytes).map_err(|e| err("NF-RTE-014", format!("计划不是合法 JSON：{e}")))?;
            if !validate(PLAN_SCHEMA_NAME, &v).is_empty() { return Err(err("NF-RTE-014", "计划不合 nf-route-plan/1（被改/损坏）")); }
            let computed = plan_digest_of(&v);
            if sv(&v, "plan_digest") != computed { return Err(err("NF-RTE-014", format!("plan_digest 复算不符（声明 {}，复算 {computed}）", sv(&v, "plan_digest")))); }
            if sv(&v, "id") != stem { return Err(err("NF-RTE-014", format!("计划内 id（{}）与文件名 {stem}.json 不符（被改名/移动）", sv(&v, "id")))); }
            Ok(json!({
                "id": sv(&v, "id"), "plan_digest": computed,
                "needs_digest": sv(&v, "needs_digest"),
                "chosen_provider_id": v.get("chosen").and_then(|c| c.get("provider_id")).and_then(Value::as_str).map(|s| json!(s)).unwrap_or(Value::Null),
                "candidate_count": v.get("candidate_count").cloned().unwrap_or(json!(0)),
                "eligible_count": v.get("eligible_count").cloned().unwrap_or(json!(0)),
                "routable": v.get("routable").cloned().unwrap_or(json!(false)),
                "blocked": v.get("blocked").cloned().unwrap_or(json!(false)),
            }))
        })();
        match check {
            Ok(s) => plans.push(s),
            Err(e) => invalid.push(json!({"path": rel, "plan_id": stem, "code": "NF-RTE-014", "message": e.message,
                "fix": "恢复该路线计划原文件；或删除后重新 nf route save；不要手改 route-plans/*.json"})),
        }
    }
    let list_digest = dg(&json!({"plans": plans, "invalid": invalid}));
    let out = json!({"schema": "nf-route-list/1", "count": plans.len(), "plans": plans, "invalid": invalid, "list_digest": list_digest});
    self_check("NF-RTE-040", ROUTE_LIST_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

pub fn route_verify_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "plan", "plan_id"], "route-verify")?;
    let root = req_root(req)?;
    let has_plan = req.get("plan").filter(|v| !v.is_null()).is_some();
    let has_id = opt_str(req, "plan_id")?.map(|s| !s.trim().is_empty()).unwrap_or(false);
    if has_plan == has_id {
        return Err(err_at("NF-RTE-001", "$.plan", "plan 与 plan_id 必须且只能给一个（内联计划或已存计划）"));
    }
    let (source, plan_opt, mut issues): (&str, Option<Value>, Vec<Value>);
    if has_plan {
        source = "inline";
        let p = req.get("plan").cloned().unwrap_or(Value::Null);
        if p.as_object().is_none() {
            return Err(err_at("NF-RTE-001", "$.plan", "plan 必须是 nf-route-plan/1 object"));
        }
        plan_opt = Some(p);
        issues = Vec::new();
    } else {
        source = "stored";
        let pid = opt_str(req, "plan_id")?.unwrap_or_default();
        let pid = pid.trim().to_string();
        let ok_id = pid.len() == 19 && pid.starts_with("rp_") && pid[3..].bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'));
        if !ok_id {
            return Err(err_at("NF-RTE-001", "$.plan_id", format!("plan_id 非法：{pid:?}（应为 rp_<16 位小写 hex>）")));
        }
        let path = root.join(PLANS_DIR).join(format!("{pid}.json"));
        let rel = format!("{PLANS_DIR}/{pid}.json");
        match fs::read(&path) {
            Err(_) => {
                issues = vec![issue("NF-RTE-004", "$.plan_id", format!("路线计划不存在：{rel}"), "用 nf route list --root D 查看已存计划；或 nf route save 保存")];
                plan_opt = None;
            }
            Ok(bytes) => match serde_json::from_slice::<Value>(&bytes) {
                Err(e) => {
                    issues = vec![issue("NF-RTE-014", "$", format!("路线计划不是合法 JSON（{rel}，被改/损坏）：{e}"), "恢复该计划文件；不要手改 route-plans/*.json")];
                    plan_opt = None;
                }
                Ok(v) => {
                    issues = Vec::new();
                    plan_opt = Some(v);
                }
            },
        }
    }
    let cur = catalog(&root);
    let mut declared_digest: Option<String> = None;
    let mut recomputed: Option<String> = None;
    let mut plan_id: Option<String> = None;
    let mut stale = false;
    if let Some(plan) = &plan_opt {
        let pv = validate(PLAN_SCHEMA_NAME, plan);
        for i in &pv {
            issues.push(issue("NF-RTE-020", &i.path, format!("路线计划不合 nf-route-plan/1：{}", i.message), "重新 nf route plan / route save；不要手改计划"));
        }
        let dd = sv(plan, "plan_digest").to_string();
        let rc = plan_digest_of(plan);
        plan_id = plan.get("id").and_then(Value::as_str).map(str::to_string);
        if !dd.is_empty() && dd != rc {
            issues.push(issue("NF-RTE-014", "$.plan_digest", format!("plan_digest 复算不符（声明 {dd}，复算 {rc}）：被改/伪造"), "不要手改路线计划；用 nf route plan 重新计算并 route save"));
        }
        if !dd.is_empty() { declared_digest = Some(dd.clone()); }
        recomputed = Some(rc.clone());
        let plan_cat = sv(plan, "catalog_digest").to_string();
        if plan_cat != cur.digest {
            stale = true;
            issues.push(issue("NF-RTE-014", "$.catalog_digest", format!("provider 能力卡目录已变化（计划 {plan_cat} ≠ 当前 {}）：计划过期/陈旧；旧计划仍保留但不代表当前候选，按当前能力卡重算", cur.digest), "用 nf provider list 查看当前/无效能力卡；重新 nf route plan 并 route save 生成新计划"));
        } else if pv.is_empty() {
            // 目录未变且 schema 通过：按 needs 重算，比较整个 plan_digest（防候选/chosen/why 被改）
            match normalize_needs_raw(plan.get("needs").unwrap_or(&Value::Null)) {
                Ok(norm_needs) => {
                    let src = plan.get("source").cloned().filter(|s| s.is_object()).unwrap_or_else(|| json!({"kind": "needs"}));
                    let expected = build_plan(&root, &norm_needs, src);
                    let want = sv(&expected, "plan_digest").to_string();
                    if dd != want || rc != want {
                        issues.push(issue("NF-RTE-020", "$", format!("路线计划与按当前能力卡重算结果不一致（声明 {dd}，重算 {want}）：候选/chosen/缺项/理由被改，或 scoring/算法版本不符"), "不要手改路线计划；用 nf route plan 重新计算并 route save"));
                    }
                    if plan_id.as_deref() != Some(sv(&expected, "id")) {
                        issues.push(issue("NF-RTE-020", "$.id", format!("路线计划 id {:?} 与重算派生 id {} 不符", plan_id.clone().unwrap_or_default(), sv(&expected, "id")), "不要手改路线计划 id；用 nf route plan / route save 重新生成"));
                    }
                }
                Err(_) => {
                    issues.push(issue("NF-RTE-020", "$.needs", "路线计划 needs 不合法，无法重算", "重新 nf route plan；needs 只接受 required_capabilities/min_context_tokens/min_privacy_level/requires_offline/max_cost"));
                }
            }
        }
    }
    let ok = issues.is_empty();
    let mut report = json!({
        "schema": "nf-route-verify/1", "ok": ok, "source": source,
        "plan_id": plan_id.map(|s| json!(s)).unwrap_or(Value::Null),
        "plan_digest": declared_digest.map(|s| json!(s)).unwrap_or(Value::Null),
        "recomputed_plan_digest": recomputed.map(|s| json!(s)).unwrap_or(Value::Null),
        "current_catalog_digest": cur.digest, "stale": stale,
        "issues": issues,
    });
    let vd = dg(&report);
    if let Some(o) = report.as_object_mut() { o.insert("verify_digest".into(), json!(vd)); }
    self_check("NF-RTE-040", ROUTE_VERIFY_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

// ================================================================ op: provider-needs-attach

pub fn provider_needs_attach_op(req: &Value) -> OpOutcome {
    reject_unknown(req, &["root", "target", "task_id", "recipe_path", "needs", "confirm", "reason", "by", "at"], "provider-needs-attach")?;
    let root = req_root(req)?;
    let confirm = req.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm {
        return Err(err_at("NF-RTE-032", "$.confirm", "provider-needs-attach 被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写"));
    }
    let reason = req.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-RTE-033", "$.reason", "provider-needs-attach 被拒绝：reason 为空（挂接需显式原因）；零写"));
    }
    let target = need_str(req, "target")?;
    if target != "task" && target != "recipe" {
        return Err(err_at("NF-RTE-001", "$.target", format!("未知 target {target:?}（只允许 task|recipe）")));
    }
    let by = opt_str(req, "by")?.unwrap_or_else(|| "local".to_string());
    let at = opt_str(req, "at")?.unwrap_or_else(now_iso);
    let Some(raw_needs) = req.get("needs").filter(|v| !v.is_null()) else {
        return Err(err_at("NF-RTE-003", "$.needs", "缺必填字段 needs（nf-routing-request/1 的 needs 对象）"));
    };
    let needs = normalize_needs_raw(raw_needs).map_err(|is| first_issue_to_error(&is, "$.needs"))?;
    let needs_digest = dg(&needs);
    let (target_kind, target_id, previous_target_id, target_path, target_digest, already, changed): (&str, String, Value, String, String, bool, bool);
    if target == "task" {
        let task_id = need_str(req, "task_id")?;
        if req.get("recipe_path").filter(|v| !v.is_null()).is_some() {
            return Err(err_at("NF-RTE-001", "$.recipe_path", "target=task 时不能给 recipe_path"));
        }
        if !(task_id.len() == 19 && task_id.starts_with("st_") && task_id[3..].bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))) {
            return Err(err_at("NF-RTE-021", "$.task_id", format!("task_id 非法：{task_id:?}（应为 st_<16 位小写 hex>）")));
        }
        let shown = match crate::slot_task::slot_task_show_op(&json!({"root": root.to_string_lossy(), "task_id": task_id})) {
            Ok((0, r)) => r,
            Ok((_, r)) => {
                let is = r.get("issues").and_then(Value::as_array).cloned().unwrap_or_default();
                let first = is.first().cloned().unwrap_or(Value::Null);
                return Err(err_at("NF-RTE-021", "$.task_id", format!("任务 {task_id} 校验不过，无法挂接 needs：{}", sv(&first, "message"))).with_fix(sv(&first, "fix")));
            }
            Err(e) => {
                return Err(err_at("NF-RTE-021", "$.task_id", format!("读取/校验任务 {task_id} 失败：{} [{}]", e.message, e.code)).with_fix("用 nf slot-task show --root D --id st_… 核对任务；被改的任务不要用"));
            }
        };
        let Some(mut draft) = shown.get("task").cloned().filter(|v| v.is_object()) else {
            return Err(err_at("NF-RTE-021", "$.task_id", format!("任务 {task_id} 的校验报告缺 task（内部不一致）")));
        };
        if let Some(o) = draft.as_object_mut() {
            // 旧 id/task_digest 是旧合同派生值：去掉后由 slot-task-create 重新派生（旧任务文件不动=旧引用仍钉旧合同）。
            o.remove("id");
            o.remove("task_digest");
            o.insert("provider_needs".into(), needs.clone());
        }
        let created = crate::slot_task::slot_task_create_op(&json!({"root": root.to_string_lossy(), "task": draft, "confirm": true, "reason": reason, "by": by, "at": at}));
        match created {
            Ok((0, r)) => {
                already = r.get("already").and_then(Value::as_bool).unwrap_or(false);
                changed = r.get("changed").and_then(Value::as_bool).unwrap_or(!already);
                target_kind = "task";
                target_id = sv(&r, "task_id").to_string();
                previous_target_id = json!(task_id);
                target_path = sv(&r, "task_path").to_string();
                target_digest = sv(&r, "task_digest").to_string();
            }
            Ok((_, r)) => {
                let is = r.get("issues").and_then(Value::as_array).cloned().unwrap_or_default();
                let first = is.first().cloned().unwrap_or(Value::Null);
                return Err(err_at("NF-RTE-021", "$.task_id", format!("挂接 provider_needs 后任务校验不过：{}", sv(&first, "message"))).with_fix(sv(&first, "fix")));
            }
            Err(e) => {
                let code = if e.code == "NF-STASK-034" { "NF-RTE-010" } else { "NF-RTE-021" };
                return Err(err_at(code, "$.task_id", format!("写入新任务版本失败：{} [{}]", e.message, e.code)).with_fix(e.fix));
            }
        }
    } else {
        let recipe_path_raw = need_str(req, "recipe_path")?;
        if req.get("task_id").filter(|v| !v.is_null()).is_some() {
            return Err(err_at("NF-RTE-001", "$.task_id", "target=recipe 时不能给 task_id"));
        }
        let rel = normalize_rel(&recipe_path_raw).map_err(|e| err_at("NF-RTE-022", "$.recipe_path", format!("recipe_path 非法：{e}（{recipe_path_raw:?}）")).with_fix("给 root 内相对路径，如 recipes/rcp-xxx.json"))?;
        let path = root.join(&rel);
        if !path.is_file() {
            return Err(err_at("NF-RTE-022", "$.recipe_path", format!("recipe 不存在：{rel}（root 内相对路径）")).with_fix("给已存在的 nf-recipe/1 文件路径（<root>/recipes/*.json）"));
        }
        let bytes = fs::read(&path).map_err(|e| err_at("NF-RTE-022", "$.recipe_path", format!("读取 recipe 失败（{rel}）：{e}")))?;
        let mut recipe: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-RTE-022", "$.recipe_path", format!("recipe 不是合法 JSON（{rel}）：{e}")))?;
        if let Some(i) = validate("nf-recipe", &recipe).first() {
            return Err(err_at("NF-RTE-022", &i.path, format!("recipe 不合 nf-recipe/1（{rel}）：{}", i.message)).with_fix("先用 nf recipe validate 校验配方，再挂接 needs"));
        }
        let existing_same = recipe.get("provider_needs").map(|v| normalize_needs_raw(v).map(|n| n == needs).unwrap_or(false)).unwrap_or(false);
        if existing_same {
            already = true; changed = false;
        } else {
            already = false; changed = true;
            if let Some(o) = recipe.as_object_mut() { o.insert("provider_needs".into(), needs.clone()); }
            if let Some(i) = validate("nf-recipe", &recipe).first() {
                return Err(err_at("NF-RTE-022", &i.path, format!("挂接 needs 后 recipe 不合 nf-recipe/1：{}", i.message)));
            }
            let b = canonical_string_allow_float(&recipe).into_bytes();
            atomic_write(&path, &b).map_err(|e| err_at("NF-RTE-022", "$.recipe_path", format!("写回 recipe 失败（{rel}）：{}", e.message)))?;
        }
        target_kind = "recipe";
        target_id = sv(&recipe, "id").to_string();
        previous_target_id = Value::Null;
        target_path = rel;
        target_digest = dg(&recipe);
    }
    let mut receipt = json!({
        "schema": "nf-provider-needs-attachment/1",
        "ok": true, "already": already, "changed": changed,
        "target_kind": target_kind, "target_id": target_id, "previous_target_id": previous_target_id,
        "target_path": target_path, "provider_needs": needs, "needs_digest": needs_digest,
        "target_digest": target_digest, "at": at, "by": by, "reason": reason,
    });
    let rd = dg(&receipt);
    if let Some(o) = receipt.as_object_mut() { o.insert("receipt_digest".into(), json!(rd)); }
    self_check("NF-RTE-040", ATTACHMENT_SCHEMA_NAME, &receipt)?;
    Ok((0, receipt))
}

// keep clippy quiet about helper used only in schema docs/tests
#[allow(dead_code)]
fn _default_privacy_is_public() -> &'static str { default_privacy() }
