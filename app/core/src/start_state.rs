//! V6-36 按形态起步（nf-start-state/1）：
//! - 首问是 V6-29 registry 的交付形态（longform/cards/qa + 已装域包自定义 forms）；options 从 registry 现算，
//!   不是写死三形，也不含 persona/industry/role 分组。
//! - 选形态后显式列出该形态的 templates/samples/blank（来自 V6-34 注册表）；缺模板/样例显式 missing，blank 仍可用。
//! - 三步：new(step1,step_count=1) -> choose(step2,2) -> start(step3,3) 到真实 nf-production-order；
//!   sample 走 form-sample-open（可装配：真实 order-can-build + witness）；template 走 form-template-start；
//!   blank 走 V6-01 order-new + V6-29 delivery_form。template/blank 是真实 draft，不假称可装配。
//! - state 存 <root>/start-states/<id>.json（canonical JSON + lock + 原子写）；state_digest = 去 state_digest 的
//!   canonical sha256；写面全部要求 confirm=true（MCP 另有 consent + edit grant）。
//! - 恢复/幂等：show 读当前 state；已 created 重复 start 返回 already=true 同 order_id；back 在未创建前回 step1 并记录 replaced。

use crate::canonical::{canonical_bytes, digest_value, sha256_hex};
use crate::delivery_form::build_registry as build_form_registry;
use crate::error::CoreError;
use crate::form_templates::{build_sample_registry, build_template_registry, form_sample_open_op, form_template_start_op};
use crate::production_order as po;
use crate::schema::validate;
use serde_json::{json, Value};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const START_KINDS: [&str; 3] = ["sample", "template", "blank"];
pub const STEP_TOTAL: i64 = 3;

fn err(code: &str, message: impl Into<String>, fix: impl Into<String>, path: &str) -> CoreError {
    CoreError::new(code).with_message(message).with_fix(fix).at(path)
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

// ---------------------------------------------------------------- request helpers

fn need_confirm(req: &Value) -> Result<(), CoreError> {
    match req.get("confirm") {
        Some(Value::Bool(true)) => Ok(()),
        Some(Value::Bool(false)) | None | Some(Value::Null) => Err(err(
            "NF-ST-007",
            "start 写操作（state 文件或订单落盘）需要显式确认 confirm=true / --confirm",
            "CLI 加 --confirm；MCP 需 params._meta.consent=true + 含 edit 的 capability grant；无确认零写入",
            "$.confirm",
        )),
        Some(_) => Err(err("NF-ST-001", "confirm 必须是 bool", "传 confirm=true / false", "$.confirm")),
    }
}

fn opt_s<'a>(req: &'a Value, key: &str) -> Result<Option<&'a str>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s)),
        Some(_) => Err(err("NF-ST-001", format!("请求字段 {key} 必须是 string"), format!("按 CLI --help 传 {key} 字符串"), &format!("$.{key}"))),
    }
}

fn need_s<'a>(req: &'a Value, key: &str) -> Result<&'a str, CoreError> {
    match opt_s(req, key)? {
        Some(s) if !s.trim().is_empty() => Ok(s),
        _ => Err(err("NF-ST-001", format!("请求缺字段 {key}（非空 string）"), format!("按 CLI --help 补 {key}"), &format!("$.{key}"))),
    }
}

fn opt_root(req: &Value) -> Result<Option<PathBuf>, CoreError> {
    match opt_s(req, "root")? {
        Some(s) if !s.trim().is_empty() => Ok(Some(PathBuf::from(s.replace('\\', "/")))),
        _ => Ok(None),
    }
}

fn need_root(req: &Value) -> Result<PathBuf, CoreError> {
    opt_root(req)?.ok_or_else(|| err(
        "NF-ST-001",
        "root 必须是非空 string（数据根路径；state 存 <root>/start-states/，订单写 <root>/orders/）",
        "给 --root <数据根>",
        "$.root",
    ))
}

fn at_of(req: &Value) -> Result<String, CoreError> {
    Ok(opt_s(req, "at")?.filter(|s| !s.trim().is_empty()).map(str::to_string).unwrap_or_else(now_iso))
}

fn actor_of(req: &Value) -> String {
    opt_s(req, "actor").ok().flatten().filter(|s| !s.trim().is_empty()).unwrap_or("user").to_string()
}

// ---------------------------------------------------------------- registries / options

struct Ctx {
    freg: Value,
    treg: Value,
    sreg: Value,
}

fn load_ctx(root: Option<&Path>) -> Ctx {
    let freg = build_form_registry(root);
    let treg = build_template_registry(root, &freg);
    let sreg = build_sample_registry(root, &freg, &treg);
    Ctx { freg, treg, sreg }
}

fn build_options(ctx: &Ctx) -> Vec<Value> {
    let forms = ctx.freg["forms"].as_array().cloned().unwrap_or_default();
    let templates = ctx.treg["templates"].as_array().cloned().unwrap_or_default();
    let samples = ctx.sreg["samples"].as_array().cloned().unwrap_or_default();
    let mut out: Vec<Value> = Vec::new();
    for f in &forms {
        let fid = f["id"].clone();
        let fver = f["version"].clone();
        let fdig = f["form_digest"].clone();
        let ts: Vec<&Value> = templates.iter().filter(|t| t["form_id"] == fid && t["form_version"] == fver && t["form_digest"] == fdig).collect();
        let ss: Vec<&Value> = samples.iter().filter(|s| s["form_id"] == fid && s["form_version"] == fver && s["form_digest"] == fdig).collect();
        let template_ids: Vec<Value> = ts.iter().map(|t| t["id"].clone()).collect();
        let sample_ids: Vec<Value> = ss.iter().map(|s| s["id"].clone()).collect();
        out.push(json!({
            "form_id": f["id"], "title": f["title"], "version": f["version"], "form_digest": f["form_digest"],
            "source": f["source"],
            "template_count": ts.len(), "sample_count": ss.len(),
            "has_template": !ts.is_empty(), "has_sample": !ss.is_empty(),
            "template_ids": template_ids, "sample_ids": sample_ids,
        }));
    }
    out
}

fn digest_options(opts: &[Value]) -> Result<String, CoreError> {
    digest_value(&Value::Array(opts.to_vec()))
}

fn find_form_for_choose(freg: &Value, form_id: &str, version: Option<&str>) -> Result<Value, CoreError> {
    if let Some(c) = freg["conflicts"].as_array().and_then(|a| a.iter().find(|c| c["id"].as_str() == Some(form_id))) {
        return Err(err(
            "NF-ST-005",
            format!("交付形态 {form_id:?} 处于注册表冲突状态（{}），不可选择", c["kind"].as_str().unwrap_or("conflict")),
            "先解决 form 注册表冲突（nf form list 的 conflicts）：换唯一 id 或移除冲突/覆盖内置的 form",
            "$.form_id",
        ));
    }
    let forms: Vec<Value> = freg["forms"].as_array().cloned().unwrap_or_default().into_iter().filter(|f| f["id"].as_str() == Some(form_id)).collect();
    if forms.is_empty() {
        if freg["invalid"].as_array().map(|a| a.iter().any(|x| x["id"].as_str() == Some(form_id))).unwrap_or(false) {
            return Err(err(
                "NF-ST-005",
                format!("交付形态 {form_id:?} 的注册数据非法（见 nf form list 的 invalid），未注册不可选择"),
                "修该 form 数据使其通过 nf-delivery-form/1 schema + 语义校验后重试",
                "$.form_id",
            ));
        }
        return Err(err(
            "NF-ST-004",
            format!("未知交付形态 {form_id:?}（未在 V6-29 注册表登记；也不在已装域包 forms 中）"),
            "用 nf start options 查看已注册形态（builtin + 已装域包 forms）；形态必须来自 registry",
            "$.form_id",
        ));
    }
    if let Some(v) = version {
        if let Some(f) = forms.iter().find(|f| f["version"].as_str() == Some(v)) {
            return Ok(f.clone());
        }
        let avail: Vec<&str> = forms.iter().filter_map(|f| f["version"].as_str()).collect();
        return Err(err(
            "NF-ST-004",
            format!("交付形态 {form_id:?} 没有 version {v:?}（可用：{avail:?}）"),
            "省略 form_version 取注册表当前版本，或改用可用 version",
            "$.form_version",
        ));
    }
    Ok(forms[0].clone())
}

fn choices_for(form: &Value, ctx: &Ctx) -> Value {
    let fid = &form["id"];
    let fver = &form["version"];
    let fdig = &form["form_digest"];
    let fid_s = fid.as_str().unwrap_or("");
    let templates: Vec<Value> = ctx.treg["templates"].as_array().cloned().unwrap_or_default().into_iter()
        .filter(|t| t["form_id"] == *fid && t["form_version"] == *fver && t["form_digest"] == *fdig)
        .map(|t| json!({
            "id": t["id"], "version": t["version"], "title": t["title"],
            "template_digest": t["template_digest"], "source": t["source"],
            "unit_count": t["units"].as_array().map(|a| a.len()).unwrap_or(0),
            "target_formats": t["starter"]["target_formats"],
        })).collect();
    let samples: Vec<Value> = ctx.sreg["samples"].as_array().cloned().unwrap_or_default().into_iter()
        .filter(|s| s["form_id"] == *fid && s["form_version"] == *fver && s["form_digest"] == *fdig)
        .map(|s| json!({
            "id": s["id"], "title": s["title"], "order_id": s["order_id"],
            "sample_digest": s["sample_digest"], "template_id": s["template_id"],
            "export_formats": s["expected"]["export_formats"], "source": s["source"],
        })).collect();
    let mut missing: Vec<Value> = Vec::new();
    if templates.is_empty() {
        missing.push(json!({
            "kind": "template", "available": false, "code": "NF-ST-010",
            "message": format!("形态 {fid_s} 没有已注册模板（显式缺模板；blank 仍可用）"),
            "fix": "用空白开单（--kind blank --title ...）；或在 <root>/domain_packs/installed/<pack>/templates/*.json 提供该形态模板",
        }));
    }
    if samples.is_empty() {
        missing.push(json!({
            "kind": "sample", "available": false, "code": "NF-ST-011",
            "message": format!("形态 {fid_s} 没有已注册样例（显式缺样例；blank 仍可用）"),
            "fix": "用模板起手或空白开单；或在 <root>/domain_packs/installed/<pack>/samples/*.json 提供匹配该形态的完整样例",
        }));
    }
    json!({
        "templates": templates,
        "samples": samples,
        "blank": {"available": true, "requires": ["title"]},
        "missing": missing,
    })
}

// ---------------------------------------------------------------- state storage

fn valid_state_id(id: &str) -> bool {
    if !id.starts_with("start_") || id.len() < 9 || id.len() > 56 { return false; }
    let rest = &id["start_".len()..];
    let mut ch = rest.chars();
    match ch.next() { Some(c) if c.is_ascii_lowercase() || c.is_ascii_digit() => {}, _ => return false }
    rest.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-' || c == '_')
}

fn state_file(root: &Path, id: &str) -> PathBuf {
    root.join("start-states").join(format!("{id}.json"))
}

fn state_digest_of(state: &Value) -> Result<String, CoreError> {
    let mut m = state.as_object().cloned().unwrap_or_default();
    m.remove("state_digest");
    digest_value(&Value::Object(m))
}

fn seal(mut state: Value) -> Result<Value, CoreError> {
    let d = state_digest_of(&state)?;
    state["state_digest"] = json!(d);
    Ok(state)
}

struct StateLock {
    path: PathBuf,
}

impl Drop for StateLock {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.path);
    }
}

fn lock_state(root: &Path, id: &str) -> Result<StateLock, CoreError> {
    let dir = root.join("start-states");
    fs::create_dir_all(&dir).map_err(|e| err(
        "NF-ST-017", format!("创建 start-states 目录失败：{}（{e}）", dir.display()),
        "检查数据根目录写权限与磁盘空间", "$.root",
    ))?;
    let lock_path = dir.join(format!("{id}.lock"));
    let mut lf = fs::OpenOptions::new().write(true).create_new(true).open(&lock_path).map_err(|e| {
        if e.kind() == std::io::ErrorKind::AlreadyExists {
            err(
                "NF-ST-016", format!("start state {id} 正被另一个写入者锁定：{}", lock_path.display()),
                "等另一个写入者完成；确认残留锁后再处理该 .lock 文件（本工具不自动删锁）", "$.id",
            )
        } else {
            err("NF-ST-017", format!("创建 state 锁失败：{}（{e}）", lock_path.display()), "检查数据根目录写权限", "$.root")
        }
    })?;
    let _ = write!(lf, "{}", json!({"pid": std::process::id(), "at": now_iso()}));
    drop(lf);
    Ok(StateLock { path: lock_path })
}

fn read_state_file(root: &Path, id: &str) -> Result<Value, CoreError> {
    if !valid_state_id(id) {
        return Err(err(
            "NF-ST-001", format!("start state id 不合法：{id:?}"),
            "用 start_ 开头的小写 id（如 start_<16hex>）；只允许小写字母/数字/-/_，不接收路径", "$.id",
        ));
    }
    let path = state_file(root, id);
    let bytes = fs::read(&path).map_err(|e| {
        if e.kind() == std::io::ErrorKind::NotFound {
            err("NF-ST-002", format!("start state {id:?} 不存在（未在 {} 找到）", path.display()),
                "用 nf start new --root <root> --confirm 新建，或核对 state id 与数据根", "$.id")
        } else {
            err("NF-ST-017", format!("读取 start state 失败：{}（{e}）", path.display()), "检查数据根权限", "$.id")
        }
    })?;
    let doc: Value = serde_json::from_slice(&bytes).map_err(|e| err(
        "NF-ST-003", format!("start state {id:?} 不是合法 JSON：{e}"),
        "坏 state 不继续：用 nf start new 新建（本工具不自动改坏文件）", "$.id",
    ))?;
    if !doc.is_object() {
        return Err(err("NF-ST-003", "start state 顶层不是 JSON object", "用 nf start new 新建 state", "$.id"));
    }
    let issues = validate("nf-start-state", &doc);
    if let Some(first) = issues.first() {
        return Err(err(
            "NF-ST-003", format!("start state 不符合 nf-start-state/1：{}（{}）", first.path, first.message),
            "不要手改 state；用 nf start new 新建 state，或回到最近一次 state_digest 复核", first.path.as_str(),
        ));
    }
    let declared = doc["state_digest"].as_str().unwrap_or("");
    let computed = state_digest_of(&doc).unwrap_or_default();
    if declared != computed {
        return Err(err(
            "NF-ST-003", format!("start state_digest 与内容复算不符（声明 {declared}，复算 {computed}）：state 被改动或损坏"),
            "不要手改 state；用 nf start show 复核，或 start new 新建（不静默信任被改 state）", "$.state_digest",
        ));
    }
    Ok(doc)
}

fn write_state(root: &Path, id: &str, state: &Value) -> Result<(), CoreError> {
    // caller 持有 StateLock
    let dir = root.join("start-states");
    let path = dir.join(format!("{id}.json"));
    let bytes = canonical_bytes(state).map_err(|e| err(
        "NF-ST-017", format!("state canonical 序列化失败：{}", e.message), "state 必须是可 canonical 的 JSON", "$.state",
    ))?;
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-{id}-{}-{nanos}", std::process::id()));
    let mut tf = fs::File::create(&tmp).map_err(|e| err(
        "NF-ST-017", format!("写 state 临时文件失败：{}（{e}）", tmp.display()), "检查数据根写权限", "$.root",
    ))?;
    if let Err(e) = tf.write_all(&bytes) { let _ = fs::remove_file(&tmp); return Err(err("NF-ST-017", format!("写 state 临时文件失败：{e}"), "检查磁盘空间/权限", "$.root")); }
    tf.sync_all().ok();
    drop(tf);
    if let Err(e) = fs::rename(&tmp, &path) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-ST-017", format!("落盘 state 失败：{}（{e}）", path.display()), "检查数据根权限/是否被占用", "$.root"));
    }
    Ok(())
}

fn generate_state_id(root: &Path) -> String {
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    for i in 0..1000u32 {
        let seed = format!("nf-start-state:{}:{}:{}:{}", nanos, std::process::id(), i, root.display());
        let h = sha256_hex(seed.as_bytes());
        let cand = format!("start_{}", &h[..16]);
        if !state_file(root, &cand).exists() && !root.join("start-states").join(format!("{cand}.lock")).exists() {
            return cand;
        }
    }
    format!("start_{}", &sha256_hex(format!("fallback:{}:{}", nanos, std::process::id()).as_bytes())[..16])
}

fn order_id_for_state(id: &str) -> String {
    let rest = id.strip_prefix("start_").unwrap_or(id).replace('_', "-");
    let mut oid = format!("po_st-{rest}");
    if oid.len() > 66 { oid.truncate(66); }
    oid
}

fn order_file(root: &Path, oid: &str) -> PathBuf {
    root.join("orders").join(format!("{oid}.json"))
}

fn write_order_new(root: &Path, oid: &str, order: &Value) -> Result<PathBuf, CoreError> {
    let dir = root.join("orders");
    fs::create_dir_all(&dir).map_err(|e| err(
        "NF-ST-019", format!("创建 orders 目录失败：{}（{e}）", dir.display()), "检查数据根写权限", "$.root",
    ))?;
    let path = dir.join(format!("{oid}.json"));
    if path.exists() {
        return Err(err("NF-ST-014", format!("目标订单已存在：{}（不覆盖）", path.display()), "换一个 state（新 order id）或先处理已有订单", "$.id"));
    }
    let lock_path = dir.join(format!("{oid}.lock"));
    let mut lf = fs::OpenOptions::new().write(true).create_new(true).open(&lock_path).map_err(|e| {
        if e.kind() == std::io::ErrorKind::AlreadyExists {
            err("NF-ST-016", format!("订单 {oid} 正被另一个写入者锁定：{}", lock_path.display()), "等另一个写入者完成；确认残留锁后再处理该 .lock", "$.id")
        } else {
            err("NF-ST-019", format!("创建订单锁失败：{}（{e}）", lock_path.display()), "检查数据根权限", "$.root")
        }
    })?;
    let _ = write!(lf, "{}", json!({"pid": std::process::id(), "at": now_iso()}));
    drop(lf);
    if path.exists() {
        let _ = fs::remove_file(&lock_path);
        return Err(err("NF-ST-014", format!("目标订单已存在（并发写入）：{}（不覆盖）", path.display()), "换一个 state 或先处理已有订单", "$.id"));
    }
    let bytes = match canonical_bytes(order) {
        Ok(b) => b,
        Err(e) => { let _ = fs::remove_file(&lock_path); return Err(err("NF-ST-019", format!("订单 canonical 序列化失败：{}", e.message), "订单必须是可 canonical 的 JSON", "$.order")); }
    };
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-{oid}-{}-{nanos}", std::process::id()));
    let res = (|| -> Result<(), CoreError> {
        let mut tf = fs::File::create(&tmp).map_err(|e| err("NF-ST-019", format!("写订单临时文件失败：{}（{e}）", tmp.display()), "检查数据根权限", "$.root"))?;
        tf.write_all(&bytes).map_err(|e| err("NF-ST-019", format!("写订单临时文件失败：{e}"), "检查磁盘空间", "$.root"))?;
        tf.sync_all().ok();
        drop(tf);
        if let Err(e) = fs::rename(&tmp, &path) {
            return Err(err("NF-ST-019", format!("落盘订单失败：{}（{e}）", path.display()), "检查数据根权限/是否被占用", "$.root"));
        }
        Ok(())
    })();
    let _ = fs::remove_file(&lock_path);
    if let Err(e) = res { let _ = fs::remove_file(&tmp); return Err(e); }
    Ok(path)
}

// ---------------------------------------------------------------- next hints / responses

fn next_for_state(state: &Value, root: &Path) -> Vec<String> {
    let id = state["id"].as_str().unwrap_or("");
    let root_s = root.to_string_lossy().replace('\\', "/");
    let status = state["status"].as_str().unwrap_or("");
    if status == "created" {
        let oid = state["order_id"].as_str().unwrap_or("");
        return vec![
            format!("nf order show {oid} --root {root_s} --json"),
            format!("nf start show {id} --root {root_s} --json  # 恢复/复核；重复 start 同参数幂等返回同一 order_id"),
        ];
    }
    if state["chosen_form"].is_null() {
        return vec![
            format!("nf start choose {id} --form <form_id> --root {root_s} --confirm --json  # 选项见 nf start options"),
        ];
    }
    let mut next = vec![format!("nf start back {id} --root {root_s} --confirm --json  # 未创建前可回 step1 重选（记录 replaced）")];
    if state["choices"]["samples"].as_array().map(|a| !a.is_empty()).unwrap_or(false) {
        next.insert(0, format!("nf start start {id} --kind sample --sample <sample_id> --root {root_s} --confirm --json"));
    }
    if state["choices"]["templates"].as_array().map(|a| !a.is_empty()).unwrap_or(false) {
        next.insert(0, format!("nf start start {id} --kind template --template <template_id> --root {root_s} --confirm --json"));
    }
    next.insert(0, format!("nf start start {id} --kind blank --title <标题> --root {root_s} --confirm --json"));
    next
}

fn show_response(state: &Value, root: &Path) -> Value {
    json!({
        "schema": "nf-start-show/1",
        "state": state,
        "state_digest": state["state_digest"],
        "id": state["id"], "status": state["status"], "step": state["step"], "step_count": state["step_count"],
        "step_total": STEP_TOTAL, "chosen_form": state["chosen_form"], "choices": state["choices"],
        "order_id": state["order_id"], "order_path": state["order_path"], "can_build": state["can_build"],
        "next": next_for_state(state, root),
    })
}

fn start_response(state: &Value, root: &Path, already: bool) -> Value {
    let oid = state["order_id"].as_str().unwrap_or("");
    let root_s = root.to_string_lossy().replace('\\', "/");
    json!({
        "schema": "nf-start-start/1", "ok": true, "already": already,
        "state": state, "state_digest": state["state_digest"],
        "step": state["step"], "step_count": state["step_count"], "step_total": STEP_TOTAL,
        "status": state["status"], "start_kind": state["start_kind"], "start_choice": state["start_choice"],
        "order_id": oid, "order_path": state["order_path"], "rel_path": state["order_path"],
        "order_digest": state["order_digest"], "can_build": state["can_build"],
        "next": [
            format!("nf order show {oid} --root {root_s} --json"),
            format!("nf start show {} --root {root_s} --json", state["id"].as_str().unwrap_or("")),
        ],
    })
}

fn validate_and_seal(mut state: Value) -> Result<Value, CoreError> {
    state = seal(state)?;
    if let Some(first) = validate("nf-start-state", &state).first() {
        return Err(err(
            "NF-ST-003", format!("生成/更新后的 start state 不符合 nf-start-state/1：{}（{}）", first.path, first.message),
            "这是核心不变量缺陷：保留现场并报告；不要手改 state", first.path.as_str(),
        ));
    }
    Ok(state)
}

// ---------------------------------------------------------------- ops: read

/// start-options：只读；首问=交付形态，全部来自 V6-29 registry（builtin + 已装域包 forms），带 templates/samples 计数。
pub fn start_options_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = opt_root(req)?;
    let ctx = load_ctx(root.as_deref());
    let opts = build_options(&ctx);
    let options_digest = digest_options(&opts)?;
    Ok((0, json!({
        "schema": "nf-start-options/1",
        "first_question": "form",
        "options": opts,
        "counts": {"forms": opts.len(), "templates": ctx.treg["templates"].as_array().map(|a| a.len()).unwrap_or(0),
                   "samples": ctx.sreg["samples"].as_array().map(|a| a.len()).unwrap_or(0)},
        "options_digest": options_digest,
        "registry_digest": ctx.freg["registry_digest"],
        "templates_registry_digest": ctx.treg["registry_digest"],
        "samples_registry_digest": ctx.sreg["registry_digest"],
        "conflicts": {"forms": ctx.freg["conflicts"].as_array().map(|a| a.len()).unwrap_or(0),
                      "templates": ctx.treg["conflicts"].as_array().map(|a| a.len()).unwrap_or(0),
                      "samples": ctx.sreg["conflicts"].as_array().map(|a| a.len()).unwrap_or(0)},
        "invalid": {"forms": ctx.freg["invalid"].as_array().map(|a| a.len()).unwrap_or(0),
                    "templates": ctx.treg["invalid"].as_array().map(|a| a.len()).unwrap_or(0),
                    "samples": ctx.sreg["invalid"].as_array().map(|a| a.len()).unwrap_or(0)},
    })))
}

/// start-show：只读；按当前 state 继续（恢复）；返回 next[] 指引但不写盘。
pub fn start_show_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = need_root(req)?;
    let id = need_s(req, "id")?;
    let state = read_state_file(&root, id)?;
    Ok((0, show_response(&state, &root)))
}

// ---------------------------------------------------------------- ops: write

/// start-new：写；创建 state（step=1, step_count=1），options 快照来自当前 registry。
pub fn start_new_op(req: &Value) -> Result<(i32, Value), CoreError> {
    need_confirm(req)?;
    let root = need_root(req)?;
    let at = at_of(req)?;
    let actor = actor_of(req);
    let explicit_id = opt_s(req, "id")?.filter(|s| !s.trim().is_empty()).map(str::to_string);
    let id = match explicit_id {
        Some(s) => {
            if !valid_state_id(&s) {
                return Err(err("NF-ST-001", format!("start state id 不合法：{s:?}"),
                    "用 start_ 开头的小写 id（start_[a-z0-9][a-z0-9_-]{3,47}），或省略让核心生成 start_<16hex>", "$.id"));
            }
            s
        }
        None => generate_state_id(&root),
    };
    let ctx = load_ctx(Some(&root));
    let opts = build_options(&ctx);
    let options_digest = digest_options(&opts)?;
    let _lock = lock_state(&root, &id)?;
    if state_file(&root, &id).exists() {
        return Err(err("NF-ST-018", format!("start state {id:?} 已存在（new 不覆盖已有 state）"),
            "省略 --id 生成新 state，或 nf start show <已有 id> 恢复后再操作", "$.id"));
    }
    let state = validate_and_seal(json!({
        "schema": "nf-start-state/1", "id": id, "step": 1, "step_count": 1, "status": "open",
        "options": opts, "options_digest": options_digest,
        "registry_digest": ctx.freg["registry_digest"],
        "templates_registry_digest": ctx.treg["registry_digest"],
        "samples_registry_digest": ctx.sreg["registry_digest"],
        "chosen_form": Value::Null, "choices": Value::Null, "start_kind": Value::Null, "start_choice": Value::Null,
        "order_id": Value::Null, "order_path": Value::Null, "order_digest": Value::Null, "can_build": Value::Null,
        "created_at": at, "updated_at": at,
        "history": [{"at": at, "actor": actor, "action": "new", "detail": "首问=形态；options 来自 V6-29 registry"}],
    }))?;
    write_state(&root, &id, &state)?;
    let root_s = root.to_string_lossy().replace('\\', "/");
    Ok((0, json!({
        "schema": "nf-start-new/1", "ok": true, "already": false,
        "state": state, "state_digest": state["state_digest"],
        "step": state["step"], "step_count": state["step_count"], "step_total": STEP_TOTAL,
        "next": [format!("nf start choose {id} --form <form_id> --root {root_s} --confirm --json")],
    })))
}

/// start-choose：写；只接受 registry 已注册 form；记录 chosen_form(version/form_digest)，展示 templates/samples/blank/missing。
/// 未创建前可重选（history 记录 replaced_form）。
pub fn start_choose_op(req: &Value) -> Result<(i32, Value), CoreError> {
    need_confirm(req)?;
    let root = need_root(req)?;
    let id = need_s(req, "id")?;
    let form_id = need_s(req, "form_id")?;
    let version = opt_s(req, "form_version")?.filter(|s| !s.trim().is_empty());
    let at = at_of(req)?;
    let actor = actor_of(req);
    let _lock = lock_state(&root, id)?;
    let mut state = read_state_file(&root, id)?;
    let status = state["status"].as_str().unwrap_or("").to_string();
    if status == "created" {
        return Err(err(
            "NF-ST-009", "该 start state 已创建生产单，不能再换形态（不静默覆盖已创建的单）",
            "要换形态请 nf start new 新建一个 state；原单保持不动（nf start show 可看原 order_id）", "$.status",
        ));
    }
    if status != "open" {
        return Err(err("NF-ST-009", format!("start state 状态为 {status:?}（非 open），不能 choose"),
            "新建 state；blocked/cancelled 状态不继续写入", "$.status"));
    }
    if state["step"].as_i64() != Some(1) && state["step"].as_i64() != Some(2) {
        return Err(err("NF-ST-008", "open state 的 step 只能是 1 或 2", "state 不一致：用 nf start new 新建", "$.step"));
    }
    let ctx = load_ctx(Some(&root));
    let form = find_form_for_choose(&ctx.freg, form_id, version)?;
    let opts = build_options(&ctx);
    let options_digest = digest_options(&opts)?;
    let fd = form["form_digest"].as_str().unwrap_or("").to_string();
    let fv = form["version"].as_str().unwrap_or("").to_string();
    let ft = form["title"].as_str().unwrap_or("").to_string();
    let cur = state["chosen_form"].clone();
    if cur.is_object() && cur["form_id"].as_str() == Some(form_id) && cur["version"].as_str() == Some(fv.as_str())
        && cur["form_digest"].as_str() == Some(fd.as_str()) && state["step"].as_i64() == Some(2) {
        return Ok((0, json!({
            "schema": "nf-start-choose/1", "ok": true, "already": true, "state": state, "state_digest": state["state_digest"],
            "step": state["step"], "step_count": state["step_count"], "step_total": STEP_TOTAL,
            "chosen_form": cur, "choices": state["choices"], "next": next_for_state(&state, &root),
        })));
    }
    let choices = choices_for(&form, &ctx);
    let new_chosen = json!({
        "form_id": form_id, "version": fv, "title": ft, "form_digest": fd, "source": form["source"],
    });
    let prev_id = cur["form_id"].clone();
    let prev_ver = cur["version"].clone();
    state["options"] = json!(opts);
    state["options_digest"] = json!(options_digest);
    state["registry_digest"] = ctx.freg["registry_digest"].clone();
    state["templates_registry_digest"] = ctx.treg["registry_digest"].clone();
    state["samples_registry_digest"] = ctx.sreg["registry_digest"].clone();
    state["chosen_form"] = new_chosen.clone();
    state["choices"] = choices.clone();
    state["start_kind"] = Value::Null;
    state["start_choice"] = Value::Null;
    state["order_id"] = Value::Null;
    state["order_path"] = Value::Null;
    state["order_digest"] = Value::Null;
    state["can_build"] = Value::Null;
    state["step"] = json!(2);
    state["step_count"] = json!(2);
    state["updated_at"] = json!(at);
    let mut ev = json!({"at": at, "actor": actor, "action": "choose", "form_id": form_id, "form_version": fv, "form_digest": fd, "detail": format!("step1 形态 → step2 起点：{} 个模板 / {} 个样例 / blank", choices["templates"].as_array().map(|a| a.len()).unwrap_or(0), choices["samples"].as_array().map(|a| a.len()).unwrap_or(0))});
    if cur.is_object() {
        ev["replaced_form"] = cur.clone();
        ev["replaced_form_id"] = prev_id;
        ev["replaced_form_version"] = prev_ver;
        ev["detail"] = json!(format!("换形态（原选择 replaced）：{} → {form_id}@{fv}；step 回到 2", ev["detail"].as_str().unwrap_or("")));
    }
    if let Some(h) = state["history"].as_array_mut() { h.push(ev); } else { state["history"] = json!([ev]); }
    let state = validate_and_seal(state)?;
    write_state(&root, id, &state)?;
    Ok((0, json!({
        "schema": "nf-start-choose/1", "ok": true, "already": false,
        "state": state, "state_digest": state["state_digest"],
        "step": state["step"], "step_count": state["step_count"], "step_total": STEP_TOTAL,
        "chosen_form": state["chosen_form"], "choices": choices, "next": next_for_state(&state, &root),
    })))
}

/// start-back：写；仅在未创建（open, step=2）允许回到 step1 重选；记录 replaced_form；已创建不可 back。
pub fn start_back_op(req: &Value) -> Result<(i32, Value), CoreError> {
    need_confirm(req)?;
    let root = need_root(req)?;
    let id = need_s(req, "id")?;
    let at = at_of(req)?;
    let actor = actor_of(req);
    let _lock = lock_state(&root, id)?;
    let mut state = read_state_file(&root, id)?;
    let status = state["status"].as_str().unwrap_or("").to_string();
    if status == "created" {
        return Err(err("NF-ST-009", "该 start state 已创建生产单，不能后退/换形态（已创建不可静默改）",
            "要重新选择请 nf start new；原单保持不动", "$.status"));
    }
    if status != "open" {
        return Err(err("NF-ST-009", format!("start state 状态为 {status:?}（非 open），不能 back"), "新建 state 后重试", "$.status"));
    }
    if state["step"].as_i64() == Some(1) {
        return Ok((0, json!({
            "schema": "nf-start-back/1", "ok": true, "already": true, "state": state, "state_digest": state["state_digest"],
            "step": state["step"], "step_count": state["step_count"], "step_total": STEP_TOTAL,
            "next": next_for_state(&state, &root),
        })));
    }
    if state["step"].as_i64() != Some(2) || state["chosen_form"].is_null() {
        return Err(err("NF-ST-008", "back 只允许从 step2（已 choose 未创建）回到 step1", "用 nf start show 查看当前 step/status", "$.step"));
    }
    let replaced = state["chosen_form"].clone();
    state["chosen_form"] = Value::Null;
    state["choices"] = Value::Null;
    state["start_kind"] = Value::Null;
    state["start_choice"] = Value::Null;
    state["step"] = json!(1);
    state["step_count"] = json!(1);
    state["updated_at"] = json!(at);
    let ev = json!({"at": at, "actor": actor, "action": "back", "from_step": 2, "to_step": 1, "replaced_form": replaced,
        "detail": format!("back：{} 已 replaced，可重选形态", replaced["form_id"].as_str().unwrap_or(""))});
    if let Some(h) = state["history"].as_array_mut() { h.push(ev); } else { state["history"] = json!([ev]); }
    let state = validate_and_seal(state)?;
    write_state(&root, id, &state)?;
    Ok((0, json!({
        "schema": "nf-start-back/1", "ok": true, "already": false, "state": state, "state_digest": state["state_digest"],
        "step": state["step"], "step_count": state["step_count"], "step_total": STEP_TOTAL,
        "next": next_for_state(&state, &root),
    })))
}

// ---------------------------------------------------------------- start helpers

fn template_compatible(cur: &Value, chosen: &Value, template: &Value) -> bool {
    cur["id"].as_str().is_some()
        && cur["form_origin"]["template_id"] == template["id"]
        && cur["form_origin"]["template_digest"] == template["template_digest"]
        && cur["form_origin"]["form_id"] == chosen["form_id"]
        && cur["delivery_form"]["id"] == chosen["form_id"]
        && cur["delivery_form"]["version"] == chosen["version"]
}

fn blank_compatible(cur: &Value, chosen: &Value, title: &str) -> bool {
    cur["title"].as_str() == Some(title)
        && cur["delivery_form"]["id"] == chosen["form_id"]
        && cur["delivery_form"]["version"] == chosen["version"]
        && cur["delivery_form"]["form_digest"] == chosen["form_digest"]
}

fn summarize_sample_can_build(root: &Path, order: &Value, sample: &Value) -> Value {
    let plan = sample["build"]["plan"].clone();
    let inv = sample["build"]["inventory"].clone();
    let delivery = sample["build"]["delivery"].clone();
    let req = json!({"order": order, "plan": plan, "inventory": inv, "delivery": delivery, "root": root.to_string_lossy().replace('\\', "/")});
    match crate::can_build::order_can_build(&req) {
        Ok((_code, cb)) => {
            let verdict = cb["verdict"].as_str().unwrap_or("unknown").to_string();
            let passed = verdict == "can_build";
            let blockers = cb["blockers"].clone();
            let n = blockers.as_array().map(|a| a.len()).unwrap_or(0);
            json!({
                "evaluated": true, "verdict": verdict, "passed": passed, "can_build": passed,
                "can_build_digest": cb["can_build_digest"], "witness_present": !cb["witness"].is_null(),
                "blocker_count": n, "blockers": blockers, "reasons": cb["reasons"], "summary": cb["summary"],
                "fix": if passed { String::new() } else { "按 blockers[].path/fix 修 order/plan/inventory/delivery 后用 nf order can-build 复核；绝不假称可装配".to_string() },
            })
        }
        Err(e) => json!({
            "evaluated": false, "verdict": "error", "passed": false, "can_build": false,
            "blocker_count": 1,
            "blockers": [{"code": e.code, "path": e.path.clone().unwrap_or_else(|| "$".to_string()), "message": e.message, "fix": e.fix}],
            "reasons": [format!("order-can-build 拒绝：{}", e.code)],
            "fix": "按 blockers[].path/fix 修 order/plan/inventory/delivery 后用 nf order can-build 复核"
        }),
    }
}

fn summarize_not_evaluated(kind: &str, order_id: &str) -> Value {
    json!({
        "evaluated": false, "verdict": "not_evaluated", "passed": false, "can_build": false,
        "blocker_count": 2,
        "blockers": [
            {"code": "missing_plan", "path": "$.build.plan", "message": format!("{kind} 起手生成的是真实 draft 订单；该起点没有内嵌装配计划（plan），未运行 order-can-build，不宣称可装配"),
             "fix": format!("准备 nf-assembly-plan/2 后运行 nf order can-build {order_id} --root <root> --plan <plan.json> [--inventory <inventory.json>] [--delivery <delivery.json>]")},
            {"code": "missing_inventory", "path": "$.build.inventory", "message": "尚无 inventory 快照；can-build 需要已装资产/模块/recipe 的 inventory 才能给 can_build 见证",
             "fix": "准备 nf-can-build-inventory/1 快照后运行 nf order can-build（或省略以得到 unknown 而不是假通过）"},
        ],
        "reasons": [format!("{kind} 起点 = 真实 draft 订单（delivery_form 已归档）；缺 plan/inventory，故 can_build 未评估")],
        "fix": format!("按 blockers[].fix 准备 plan/inventory 后运行 nf order can-build {order_id} 复核；未评估 ≠ 可装配"),
    })
}

// ---------------------------------------------------------------- start op

/// start-start：写；仅 open + step2 + chosen_form 可创建（step3, step_count=3）。
/// sample → form-sample-open（真实 order + 真实 order-can-build/witness）；template → form-template-start；
/// blank → order-new + V6-29 delivery_form。created 后同参数重复调用幂等返回 already=true 同 order_id。
pub fn start_start_op(req: &Value) -> Result<(i32, Value), CoreError> {
    need_confirm(req)?;
    let root = need_root(req)?;
    let id = need_s(req, "id")?;
    let kind = need_s(req, "kind")?;
    if !START_KINDS.contains(&kind) {
        return Err(err(
            "NF-ST-006", format!("start_kind 必须是 sample|template|blank 之一，收到 {kind:?}"),
            "用 --kind sample（样例起手）| --kind template（模板起手）| --kind blank（空白开单）", "$.kind",
        ));
    }
    let sample_id = opt_s(req, "sample_id")?.filter(|s| !s.trim().is_empty()).map(str::to_string);
    let template_id = opt_s(req, "template_id")?.filter(|s| !s.trim().is_empty()).map(str::to_string);
    let title = opt_s(req, "title")?.filter(|s| !s.trim().is_empty()).map(|s| s.trim().to_string());
    let at = at_of(req)?;
    let actor = actor_of(req);
    let root_s = root.to_string_lossy().replace('\\', "/");
    let _lock = lock_state(&root, id)?;
    let mut state = read_state_file(&root, id)?;
    let status = state["status"].as_str().unwrap_or("").to_string();
    if status == "created" {
        let same_kind = state["start_kind"].as_str() == Some(kind);
        let sc = state["start_choice"].clone();
        let same_sel = match kind {
            "sample" => sample_id.as_deref() == sc["sample_id"].as_str(),
            "template" => template_id.as_deref() == sc["template_id"].as_str(),
            "blank" => title.as_deref() == sc["title"].as_str(),
            _ => false,
        };
        if same_kind && same_sel {
            return Ok((0, start_response(&state, &root, true)));
        }
        return Err(err(
            "NF-ST-013", format!("该 start state 已创建订单 {}（kind={}），本次 start 的参数与已创建起点不一致；不重复建单/不改已创建单", state["order_id"].as_str().unwrap_or(""), state["start_kind"].as_str().unwrap_or("")),
            "重复同一请求（同 kind 与同 sample/template/title）幂等返回 already=true；要换起点/形态请 nf start new 新建 state", "$.kind",
        ));
    }
    if status != "open" {
        return Err(err("NF-ST-009", format!("start state 状态为 {status:?}（非 open），不能 start"), "用 nf start new 新建 state", "$.status"));
    }
    if state["step"].as_i64() != Some(2) || !state["chosen_form"].is_object() {
        return Err(err("NF-ST-008", "尚未 choose 形态（当前 step=1），不能 start；三步为 new → choose → start",
            "先 nf start choose <state_id> --form <form_id> --confirm，再 start", "$.chosen_form"));
    }
    let chosen = state["chosen_form"].clone();
    let form_id = chosen["form_id"].as_str().unwrap_or("").to_string();
    let form_version = chosen["version"].as_str().unwrap_or("").to_string();
    let form_digest = chosen["form_digest"].as_str().unwrap_or("").to_string();
    let ctx = load_ctx(Some(&root));
    let cur_form = find_form_for_choose(&ctx.freg, &form_id, Some(&form_version)).map_err(|e| {
        err(e.code.as_str(), format!("已选形态当前不可用：{}", e.message), e.fix.clone(), "$.chosen_form")
    })?;
    if cur_form["form_digest"].as_str() != Some(form_digest.as_str()) {
        return Err(err(
            "NF-ST-005", format!("形态 {form_id}@{form_version} 的 form_digest 已变化（选择时 {form_digest}，当前 {}）；state 选择过期", cur_form["form_digest"].as_str().unwrap_or("")),
            "registry 变化后不静默沿用旧选择：nf start choose 重新选择（或 nf start new）", "$.chosen_form.form_digest",
        ));
    }
    let mut oid = order_id_for_state(id);
    let mut already_order = false;
    let order: Value;
    let start_choice: Value;
    let mut sample_for_cb: Option<Value> = None;
    match kind {
        "sample" => {
            let sid = match sample_id.as_deref() {
                Some(s) => s,
                None => return Err(err("NF-ST-012", "sample 起点必须显式给 sample_id（不静默默认/不猜样例）",
                    "从 nf start choose 输出的 choices.samples[].id 里选一个，传 --sample <sample_id>", "$.sample_id")),
            };
            let samples = ctx.sreg["samples"].as_array().cloned().unwrap_or_default();
            let any_for_form = samples.iter().any(|s| s["form_id"].as_str() == Some(form_id.as_str()) && s["form_version"].as_str() == Some(form_version.as_str()) && s["form_digest"].as_str() == Some(form_digest.as_str()));
            if !any_for_form {
                return Err(err("NF-ST-011", format!("形态 {form_id}@{form_version} 没有可用样例（显式缺样例），不能 sample 起手"),
                    "改用 --kind template（若有模板）或 --kind blank --title <标题>；不要伪造样例起手", "$.sample_id"));
            }
            let s = match samples.iter().find(|s| s["id"].as_str() == Some(sid)) {
                Some(s) => s.clone(),
                None => return Err(err("NF-ST-012", format!("样例 {sid:?} 不存在或未注册（不在 builtin / 已装域包 samples 中）"),
                    format!("可用样例：{:?}", samples.iter().filter(|s| s["form_id"].as_str() == Some(form_id.as_str())).filter_map(|s| s["id"].as_str()).collect::<Vec<_>>()), "$.sample_id")),
            };
            if s["form_id"].as_str() != Some(form_id.as_str()) || s["form_version"].as_str() != Some(form_version.as_str()) || s["form_digest"].as_str() != Some(form_digest.as_str()) {
                return Err(err("NF-ST-012", format!("样例 {sid:?} 不属于已选形态 {form_id}@{form_version}"),
                    "只选该形态的样例（见 nf start choose / nf form-sample list）", "$.sample_id"));
            }
            let (_, resp) = form_sample_open_op(&json!({"root": root_s, "id": sid, "confirm": true}))?;
            already_order = resp["already"].as_bool() == Some(true);
            oid = resp["order_id"].as_str().unwrap_or("").to_string();
            order = resp["order"].clone();
            start_choice = json!({"kind": "sample", "sample_id": sid, "sample_digest": s["sample_digest"], "template_id": s["template_id"]});
            sample_for_cb = Some(s);
        }
        "template" => {
            let tid = match template_id.as_deref() {
                Some(t) => t,
                None => return Err(err("NF-ST-012", "template 起点必须显式给 template_id（不静默默认模板）",
                    "从 nf start choose 输出的 choices.templates[].id 里选一个，传 --template <template_id>", "$.template_id")),
            };
            let templates = ctx.treg["templates"].as_array().cloned().unwrap_or_default();
            let any_for_form = templates.iter().any(|t| t["form_id"].as_str() == Some(form_id.as_str()) && t["form_version"].as_str() == Some(form_version.as_str()) && t["form_digest"].as_str() == Some(form_digest.as_str()));
            if !any_for_form {
                return Err(err("NF-ST-010", format!("形态 {form_id}@{form_version} 没有可用模板（显式缺模板），不能 template 起手"),
                    "改用 --kind sample（若有样例）或 --kind blank --title <标题>；域包可在 templates/*.json 带该形态模板", "$.template_id"));
            }
            let t = match templates.iter().find(|t| t["id"].as_str() == Some(tid)) {
                Some(t) => t.clone(),
                None => return Err(err("NF-ST-012", format!("模板 {tid:?} 不存在或未注册（不在 builtin / 已装域包 templates 中）"),
                    format!("可用模板：{:?}", templates.iter().filter(|t| t["form_id"].as_str() == Some(form_id.as_str())).filter_map(|t| t["id"].as_str()).collect::<Vec<_>>()), "$.template_id")),
            };
            if t["form_id"].as_str() != Some(form_id.as_str()) || t["form_version"].as_str() != Some(form_version.as_str()) || t["form_digest"].as_str() != Some(form_digest.as_str()) {
                return Err(err("NF-ST-012", format!("模板 {tid:?} 不属于已选形态 {form_id}@{form_version}"),
                    "只选该形态的模板（见 nf start choose / nf form-template list）", "$.template_id"));
            }
            let ofp = order_file(&root, &oid);
            if ofp.exists() {
                let cur = read_order_for_reuse(&ofp)?;
                if template_compatible(&cur, &chosen, &t) {
                    order = cur; already_order = true;
                } else {
                    return Err(err("NF-ST-014", format!("目标订单已存在且不是本 state 模板起手生成的同内容订单（不覆盖）：{}", ofp.display()),
                        "换一个 start state（新 order id）；不覆盖已有订单", "$.id"));
                }
            } else {
                let mut r = json!({"root": root_s, "template_id": tid, "confirm": true, "id": oid, "at": at, "actor": actor});
                if let Some(tt) = &title { r["title"] = json!(tt); }
                let (_, resp) = form_template_start_op(&r)?;
                order = resp["order"].clone();
            }
            let mut sc = json!({"kind": "template", "template_id": tid, "template_digest": t["template_digest"]});
            if let Some(tt) = &title { sc["title"] = json!(tt); }
            start_choice = sc;
        }
        "blank" => {
            let tt = match title.as_deref() {
                Some(s) => s,
                None => return Err(err("NF-ST-015", "blank 起点必须显式给 title（空白开单不静默默认标题）",
                    "传 --title <标题>（非空）；blank 只要求标题，其余用 V6-01 order-new 默认 draft 结构", "$.title")),
            };
            let ofp = order_file(&root, &oid);
            if ofp.exists() {
                let cur = read_order_for_reuse(&ofp)?;
                if blank_compatible(&cur, &chosen, tt) {
                    order = cur; already_order = true;
                } else {
                    return Err(err("NF-ST-014", format!("目标订单已存在且与本次空白开单不一致（不覆盖）：{}", ofp.display()),
                        "换一个 start state（新 order id）；不覆盖已有订单", "$.id"));
                }
            } else {
                let (_, resp) = crate::ops::order::order_new(&json!({
                    "id": oid, "title": tt, "at": at, "actor": actor, "root": root_s,
                    "delivery_form": {"id": form_id, "version": form_version, "form_digest": form_digest},
                }))?;
                let candidate = resp["order"].clone();
                write_order_new(&root, &oid, &candidate)?;
                order = candidate;
            }
            start_choice = json!({"kind": "blank", "title": tt});
        }
        _ => unreachable!(),
    }
    if let Some(first) = po::check_invariants(&order).first() {
        return Err(err(
            "NF-ST-014", format!("创建出的订单未通过 nf-production-order/1 不变量：{}（{}）", first.path, first.message),
            "不把不合法订单交给下一步；保留现场并报告（不写 created state）", "$.order",
        ));
    }
    let can_build = if kind == "sample" {
        match &sample_for_cb {
            Some(s) => summarize_sample_can_build(&root, &order, s),
            None => summarize_not_evaluated(kind, &oid),
        }
    } else {
        summarize_not_evaluated(kind, &oid)
    };
    let order_digest = po::canonical_digest(&order)?;
    let _rel = format!("orders/{oid}.json");
    state["status"] = json!("created");
    state["step"] = json!(3);
    state["step_count"] = json!(3);
    state["start_kind"] = json!(kind);
    state["start_choice"] = start_choice;
    state["order_id"] = json!(oid);
    state["order_path"] = json!(format!("orders/{oid}.json"));
    state["order_digest"] = json!(order_digest);
    state["can_build"] = can_build.clone();
    state["updated_at"] = json!(at);
    state["completed_at"] = json!(at);
    let ev = json!({"at": at, "actor": actor, "action": "start", "kind": kind, "order_id": oid,
        "can_build_verdict": can_build["verdict"], "order_already": already_order});
    if let Some(h) = state["history"].as_array_mut() { h.push(ev); } else { state["history"] = json!([ev]); }
    let state = validate_and_seal(state)?;
    write_state(&root, id, &state)?;
    let mut resp = start_response(&state, &root, false);
    resp["order"] = order;
    resp["order_already"] = json!(already_order);
    Ok((0, resp))
}

fn read_order_for_reuse(path: &Path) -> Result<Value, CoreError> {
    let bytes = fs::read(path).map_err(|e| err("NF-ST-014", format!("读取已有订单失败：{}（{e}）", path.display()), "检查订单文件权限；不覆盖已有订单", "$.order"))?;
    let doc: Value = serde_json::from_slice(&bytes).map_err(|e| err("NF-ST-014", format!("已有订单不是合法 JSON：{}（{e}）", path.display()), "不覆盖坏/不明订单；换一个 state", "$.order"))?;
    if !doc.is_object() {
        return Err(err("NF-ST-014", "已有订单顶层不是 object（不覆盖）", "换一个 state；不覆盖已有订单", "$.order"));
    }
    Ok(doc)
}
