//! V6-60 我的动作（用户组合，nf-my-action/1）：命名参数化步骤组合 + 保存/列出/展示/更新/执行。
//!
//! - 动作记录：<root>/my-actions/actions/<id>.json（最新版本，canonical，action_digest=sha256(canonical(record 去掉 action_digest))）；
//!   <root>/my-actions/versions/<id>/v<version>.json（每个版本不可变，历史保留）；
//!   <root>/my-actions/runs/<run_id>.json（每次 run 的记录，run_digest=sha256(canonical(record 去掉 run_id/run_digest))）。
//! - 写 op（fs_write + capability edit + consent；缺 confirm→NF-MA-004、空 reason→NF-MA-005 零写）：
//!   my-action-save / my-action-update。只读：my-action-list / my-action-show。
//!   my-action-run 自身登记为 fs_write + run 能力（落 run record）；每个步骤的读/写按注册表 readOnlyHint 判定：
//!   只读步骤直接执行；写步骤必须同时满足 ① 显式 approve_steps 含该 step id ② NF_CAPABILITY_GRANT 会话 grant 允许该 op 的能力桶
//!   ③ 该 op 契约要求 confirm 时有效参数里显式 confirm=true 且 required 含 reason 时 reason 非空。
//!   任一不满足 → 该步 status=blocked，不调用该 op，后续步骤不执行，run record 保留 error{step_id,op,code,message,fix} 与已完成步/摘要。
//! - op 白名单：编译时内嵌统一能力注册表 app/capability-registry.json；steps[].op 必须是注册表真实成员且不得以 my-action- 开头（防递归）。
//! - 模板：只支持字符串值里的 {{param}}（整值占位保留参数类型；嵌入文本只允许 string/integer/boolean）。
//!   未声明 placeholder / 不配对花括号 / float 一律拒绝；无 eval、无脚本、无 shell、无任意表达式。
//! - 防篡改：action_digest/schema/id/version 与文件不符 → NF-MA-007 fail-closed（list 把坏记录放进 invalid 不静默跳过）。
use crate::canonical::{canonical_string_allow_float, find_float_path, parse_json_bytes, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;
use std::time::{SystemTime, UNIX_EPOCH};

pub const ACTION_SCHEMA: &str = "nf-my-action";
pub const OPERATION_SCHEMA: &str = "nf-my-action-operation";
pub const LIST_SCHEMA: &str = "nf-my-action-list";
pub const SHOW_SCHEMA: &str = "nf-my-action-show";
pub const RUN_SCHEMA: &str = "nf-my-action-run";

const ACTIONS_DIR: &str = "my-actions/actions";
const VERSIONS_DIR: &str = "my-actions/versions";
const RUNS_DIR: &str = "my-actions/runs";
const REGISTRY_JSON: &str = include_str!("../../capability-registry.json");
const PARAM_TYPES: [&str; 5] = ["string", "integer", "boolean", "object", "array"];
const MAX_PARAMS: usize = 64;
const MAX_STEPS: usize = 64;
const MAX_NAME_CHARS: usize = 64;
const MAX_DESC_CHARS: usize = 2000;

fn registry() -> &'static Value {
    static R: OnceLock<Value> = OnceLock::new();
    R.get_or_init(|| serde_json::from_str(REGISTRY_JSON).unwrap_or(Value::Null))
}

fn registry_entry(op: &str) -> Option<&'static Value> {
    registry()
        .get("entries")
        .and_then(Value::as_array)?
        .iter()
        .find(|e| e.get("name").and_then(Value::as_str) == Some(op))
}

fn entry_read_only(e: &Value) -> bool {
    e.pointer("/annotations/readOnlyHint")
        .and_then(Value::as_bool)
        .unwrap_or(false)
}

fn entry_capability(e: &Value) -> Option<String> {
    e.get("capability")
        .and_then(Value::as_str)
        .map(str::to_string)
        .filter(|s| !s.is_empty())
}

fn err(code: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message)
}

fn err_at(code: &str, path: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message).at(path)
}

fn bad(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> CoreError {
    err_at(code, path, message).with_fix(fix)
}

fn sv<'a>(v: &'a Value, k: &str) -> &'a str {
    v.get(k).and_then(Value::as_str).unwrap_or("")
}

/// 允许 float 的 canonical 摘要（步骤 result 可能含子 op 的数值；动作/参数本身禁浮点）。
fn dg(v: &Value) -> String {
    sha256_hex(canonical_string_allow_float(v).as_bytes())
}

fn now_iso() -> String {
    crate::runtime_variables::now_iso()
}

/// 把 root 相对 POSIX 路径逐段 push（避免 Windows 上混用 / 与 \\ 在受限环境里创建目录被拒）。
fn rjoin(root: &Path, rel: &str) -> PathBuf {
    let mut p = root.to_path_buf();
    for seg in rel.split('/') {
        if !seg.is_empty() {
            p.push(seg);
        }
    }
    p
}

fn atomic_write(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    let dir = path
        .parent()
        .map(|p| p.to_path_buf())
        .unwrap_or_else(|| PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err("NF-MA-006", format!("创建目录失败（{}）：{e}", dir.display())));
    }
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let tmp = dir.join(format!(".tmp-ma-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err("NF-MA-006", format!("写临时文件失败（{}）：{e}", tmp.display())));
    }
    if path.exists() {
        let _ = fs::remove_file(path);
    }
    match fs::rename(&tmp, path) {
        Ok(_) => Ok(()),
        Err(e) => {
            let _ = fs::remove_file(&tmp);
            Err(err("NF-MA-006", format!("落盘失败（{}）：{e}", path.display())))
        }
    }
}

fn self_check(schema: &str, value: &Value) -> Result<(), CoreError> {
    let issues = validate(schema, value);
    if let Some(i) = issues.first() {
        return Err(err(
            "NF-MA-043",
            format!("内部 schema 自检失败（{schema}）：{} @ {}", i.message, i.path),
        ));
    }
    Ok(())
}

fn reject_unknown(req: &Value, allowed: &[&str]) -> Result<(), CoreError> {
    if let Some(o) = req.as_object() {
        for k in o.keys() {
            if !allowed.contains(&k.as_str()) {
                return Err(err_at(
                    "NF-MA-001",
                    &format!("$.{k}"),
                    format!("不接受字段 {k}（只允许 {}）", allowed.join("/")),
                ));
            }
        }
    }
    Ok(())
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    let raw = req
        .get("root")
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .ok_or_else(|| {
            err_at("NF-MA-001", "$.root", "缺必填字段 root（NF Studio 数据根）")
        })?;
    Ok(PathBuf::from(raw))
}

fn opt_at(req: &Value) -> Result<String, CoreError> {
    match req.get("at") {
        None | Some(Value::Null) => Ok(now_iso()),
        Some(Value::String(s)) => {
            let t = s.trim().to_string();
            if t.is_empty() || t.len() > 64 {
                Err(err_at("NF-MA-001", "$.at", "at 必须是非空时间字符串（≤64）"))
            } else {
                Ok(t)
            }
        }
        Some(_) => Err(err_at("NF-MA-001", "$.at", "at 必须是 string")),
    }
}

fn opt_by(req: &Value, default: &str) -> Result<String, CoreError> {
    match req.get("by") {
        None | Some(Value::Null) => Ok(default.to_string()),
        Some(Value::String(s)) => {
            let t = s.trim().to_string();
            if t.is_empty() || t.chars().count() > 120 {
                Err(err_at("NF-MA-001", "$.by", "by 必须是非空字符串（≤120）"))
            } else {
                Ok(t)
            }
        }
        Some(_) => Err(err_at("NF-MA-001", "$.by", "by 必须是 string")),
    }
}

fn write_gate(req: &Value, op: &str) -> Result<(String, String, String), CoreError> {
    let confirm = req.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm {
        return Err(bad(
            "NF-MA-004",
            "$.confirm",
            format!(
                "{op} 被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写"
            ),
            "显式同意写入后加 --confirm（MCP 另需 consent=true + edit grant）并给 --reason；缺 confirm 一律零写",
        ));
    }
    let reason = req
        .get("reason")
        .and_then(Value::as_str)
        .map(str::trim)
        .unwrap_or("")
        .to_string();
    if reason.is_empty() {
        return Err(bad(
            "NF-MA-005",
            "$.reason",
            format!("{op} 被拒绝：--reason 为空（写盘需显式原因）；零写"),
            "给非空 --reason 说明为什么保存/更新我的动作",
        ));
    }
    if reason.chars().count() > 2000 {
        return Err(err_at("NF-MA-001", "$.reason", "reason 过长（≤2000）"));
    }
    let by = opt_by(req, "local")?;
    let at = opt_at(req)?;
    Ok((by, at, reason))
}

fn valid_action_id(s: &str) -> bool {
    s.len() == 19
        && s.starts_with("ma_")
        && s[3..].bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

fn valid_name(s: &str) -> bool {
    let n = s.chars().count();
    if n == 0 || n > MAX_NAME_CHARS || s.trim() != s || s == "." || s == ".." {
        return false;
    }
    !s.chars()
        .any(|c| c.is_control() || c == '/' || c == '\\' || c == '{' || c == '}')
}

fn valid_param_name(s: &str) -> bool {
    let b = s.as_bytes();
    if b.is_empty() || b.len() > 32 {
        return false;
    }
    if !(b[0].is_ascii_alphabetic() || b[0] == b'_') {
        return false;
    }
    b.iter().all(|c| c.is_ascii_alphanumeric() || *c == b'_')
}

fn valid_step_id(s: &str) -> bool {
    let b = s.as_bytes();
    if b.is_empty() || b.len() > 32 {
        return false;
    }
    if !b[0].is_ascii_alphanumeric() {
        return false;
    }
    b.iter()
        .all(|c| c.is_ascii_alphanumeric() || *c == b'_' || *c == b'.' || *c == b'-')
}

/// 整值占位：字符串恰为 {{name}}（允许 name 两侧空白，不允许夹带其它字符）。
fn whole_placeholder(s: &str) -> Option<String> {
    if !(s.starts_with("{{") && s.ends_with("}}")) || s.len() < 4 {
        return None;
    }
    let inner = &s[2..s.len() - 2];
    if inner.contains("{{") || inner.contains("}}") {
        return None;
    }
    let name = inner.trim();
    if valid_param_name(name) {
        Some(name.to_string())
    } else {
        None
    }
}

/// 扫描字符串里全部 {{param}}；不配对/嵌套/非法名一律 NF-MA-012（不是表达式解析器）。
fn scan_placeholders(s: &str, path: &str) -> Result<Vec<String>, CoreError> {
    let mut names: Vec<String> = Vec::new();
    let mut rest = s;
    loop {
        match rest.find("{{") {
            Some(pos) => {
                if rest[..pos].contains("}}") {
                    return Err(bad(
                        "NF-MA-012",
                        path,
                        "占位符语法非法（发现不配对的 }}）",
                        "只支持 {{param}} 文本占位；不是脚本/表达式；删除多余的 }}/{{",
                    ));
                }
                let after = &rest[pos + 2..];
                let close = match after.find("}}") {
                    Some(c) => c,
                    None => {
                        return Err(bad(
                            "NF-MA-012",
                            path,
                            "占位符语法非法（{{ 未闭合）",
                            "只支持 {{param}} 文本占位；不是脚本/表达式；补齐 }} 或删掉 {{",
                        ))
                    }
                };
                let inner = &after[..close];
                if inner.contains("{{") {
                    return Err(bad(
                        "NF-MA-012",
                        path,
                        "占位符语法非法（嵌套 {{）",
                        "只支持 {{param}} 文本占位；不是脚本/表达式；不支持嵌套",
                    ));
                }
                let name = inner.trim();
                if !valid_param_name(name) {
                    return Err(bad(
                        "NF-MA-012",
                        path,
                        format!("占位符 {{}} 非法：{name:?} 不是合法参数名（^[A-Za-z_][A-Za-z0-9_]{{0,31}}$）"),
                        "占位符只能引用 params 里声明的参数名；不是脚本/表达式",
                    ));
                }
                names.push(name.to_string());
                rest = &after[close + 2..];
            }
            None => {
                if rest.contains("}}") {
                    return Err(bad(
                        "NF-MA-012",
                        path,
                        "占位符语法非法（发现不配对的 }}）",
                        "只支持 {{param}} 文本占位；不是脚本/表达式；删除多余的 }}",
                    ));
                }
                break;
            }
        }
    }
    Ok(names)
}

fn check_args_templates(
    v: &Value,
    params: &BTreeMap<String, String>,
    path: &str,
) -> Result<(), CoreError> {
    match v {
        Value::String(s) => {
            let whole = whole_placeholder(s);
            let names = scan_placeholders(s, path)?;
            for n in &names {
                let ty = match params.get(n) {
                    Some(t) => t,
                    None => {
                        return Err(bad(
                            "NF-MA-012",
                            path,
                            format!("placeholder {{{{{n}}}}} 引用的参数未在 params 声明（未声明 placeholder 一律拒绝）"),
                            "在 params 声明该参数，或把 args 里的占位符改成已声明参数",
                        ))
                    }
                };
                let is_whole = whole.as_deref() == Some(n.as_str());
                if !is_whole && matches!(ty.as_str(), "object" | "array") {
                    return Err(bad(
                        "NF-MA-012",
                        path,
                        format!("参数 {n} 类型 {ty} 只能整值占位（字符串必须恰为 {{{{{n}}}}}），不能嵌入文本"),
                        "把该 args 值改为恰为 {{param}} 的整值占位，或把参数类型改为 string",
                    ));
                }
            }
            Ok(())
        }
        Value::Array(arr) => {
            for (i, item) in arr.iter().enumerate() {
                check_args_templates(item, params, &format!("{path}[{i}]"))?;
            }
            Ok(())
        }
        Value::Object(m) => {
            for (k, item) in m {
                check_args_templates(item, params, &format!("{path}.{k}"))?;
            }
            Ok(())
        }
        _ => Ok(()),
    }
}

fn value_matches_type(ty: &str, v: &Value) -> bool {
    match ty {
        "string" => v.is_string(),
        "integer" => v.is_i64() || v.is_u64(),
        "boolean" => v.is_boolean(),
        "object" => v.is_object(),
        "array" => v.is_array(),
        _ => false,
    }
}

fn forbidden_key(k: &str) -> bool {
    matches!(
        k,
        "script" | "shell" | "eval" | "exec" | "command" | "commands" | "code" | "sh" | "bash" | "powershell"
    )
}

/// 校验并规范化用户的 action 规格（name/description/params/steps）→ 返回规范对象（不含服务端字段）。
fn validate_action_spec(spec: &Value) -> Result<Value, CoreError> {
    let base = "$.action";
    let obj = match spec.as_object() {
        Some(o) => o,
        None => {
            return Err(bad(
                "NF-MA-010",
                base,
                "action 必须是 object（name/description/params/steps）",
                "给 nf-my-action 规格：{name, description?, params?, steps}",
            ))
        }
    };
    for k in obj.keys() {
        match k.as_str() {
            "name" | "description" | "params" | "steps" => {}
            _ if forbidden_key(k) => {
                return Err(bad(
                    "NF-MA-010",
                    &format!("{base}.{k}"),
                    format!("禁止字段 {k}：我的动作不是脚本，只允许引用已注册 op；不支持 raw script/shell/eval 后门"),
                    "删除该字段；steps 里每一步只能 {id, op, args?, label?, why?}，op 必须是能力注册表成员",
                ))
            }
            _ => {
                return Err(bad(
                    "NF-MA-010",
                    &format!("{base}.{k}"),
                    format!("不接受字段 {k}（只允许 name/description/params/steps）"),
                    "只传 name/description/params/steps；id/version/时间/摘要由核心分配",
                ))
            }
        }
    }
    let name = match obj.get("name").and_then(Value::as_str) {
        Some(s) if valid_name(s) => s.to_string(),
        Some(s) => {
            return Err(bad(
                "NF-MA-010",
                &format!("{base}.name"),
                format!("动作 name 非法：{s:?}（1..64 字符、无首尾空白、不含 / \\ {{ }} 或控制字符）"),
                "给合法动作名（如 daily-proof / 每日校对）",
            ))
        }
        None => {
            return Err(bad(
                "NF-MA-010",
                &format!("{base}.name"),
                "缺必填字段 name（动作名，1..64 字符）",
                "给动作起名；同名不能重复，改动用 my-action update 生成新版本",
            ))
        }
    };
    let description = match obj.get("description") {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(s)) => {
            if s.chars().count() > MAX_DESC_CHARS {
                return Err(bad(
                    "NF-MA-010",
                    &format!("{base}.description"),
                    format!("description 过长（≤{MAX_DESC_CHARS} 字符）"),
                    "缩短描述",
                ));
            }
            s.clone()
        }
        Some(_) => {
            return Err(bad(
                "NF-MA-010",
                &format!("{base}.description"),
                "description 必须是 string",
                "给字符串描述或省略",
            ))
        }
    };

    // ---- params ----
    let mut params_out: Vec<Value> = Vec::new();
    let mut ptypes: BTreeMap<String, String> = BTreeMap::new();
    if let Some(pv) = obj.get("params") {
        if !pv.is_null() {
            let arr = match pv.as_array() {
                Some(a) => a,
                None => {
                    return Err(bad(
                        "NF-MA-010",
                        &format!("{base}.params"),
                        "params 必须是数组",
                        "params: [{name,type,required?,default?,description?}]",
                    ))
                }
            };
            if arr.len() > MAX_PARAMS {
                return Err(bad(
                    "NF-MA-010",
                    &format!("{base}.params"),
                    format!("params 过多（{} > {MAX_PARAMS}）", arr.len()),
                    "减少参数个数",
                ));
            }
            for (i, p) in arr.iter().enumerate() {
                let path = format!("{base}.params[{i}]");
                let po = match p.as_object() {
                    Some(o) => o,
                    None => {
                        return Err(bad(
                            "NF-MA-010",
                            &path,
                            "params 元素必须是 object",
                            "每个参数 {name,type,required?,default?,description?}",
                        ))
                    }
                };
                for k in po.keys() {
                    if !["name", "type", "required", "default", "description"].contains(&k.as_str()) {
                        let m = if forbidden_key(k) {
                            format!("禁止字段 {k}：参数声明不支持脚本/表达式")
                        } else {
                            format!("参数声明不接受字段 {k}（只允许 name/type/required/default/description）")
                        };
                        return Err(bad("NF-MA-010", &format!("{path}.{k}"), m, "只传声明的参数元数据字段"));
                    }
                }
                let pn = match po.get("name").and_then(Value::as_str) {
                    Some(s) if valid_param_name(s) => s.to_string(),
                    Some(s) => {
                        return Err(bad(
                            "NF-MA-010",
                            &format!("{path}.name"),
                            format!("参数名非法：{s:?}（^[A-Za-z_][A-Za-z0-9_]{{0,31}}$）"),
                            "用合法参数名（字母或下划线开头）",
                        ))
                    }
                    None => {
                        return Err(bad(
                            "NF-MA-010",
                            &format!("{path}.name"),
                            "参数缺 name",
                            "给参数 name（模板里用 {{name}} 引用）",
                        ))
                    }
                };
                if ptypes.contains_key(&pn) {
                    return Err(bad(
                        "NF-MA-010",
                        &format!("{path}.name"),
                        format!("参数名重复：{pn}"),
                        "每个参数名只能声明一次",
                    ));
                }
                let ty = match po.get("type").and_then(Value::as_str) {
                    Some(t) if PARAM_TYPES.contains(&t) => t.to_string(),
                    Some(t) => {
                        return Err(bad(
                            "NF-MA-010",
                            &format!("{path}.type"),
                            format!("参数 {pn} 的 type 非法：{t}（只允许 {}）", PARAM_TYPES.join("/")),
                            "用 string/integer/boolean/object/array；不支持 float/number/any/script",
                        ))
                    }
                    None => {
                        return Err(bad(
                            "NF-MA-010",
                            &format!("{path}.type"),
                            format!("参数 {pn} 缺 type"),
                            "声明参数类型 string/integer/boolean/object/array",
                        ))
                    }
                };
                let required = match po.get("required") {
                    None | Some(Value::Null) => false,
                    Some(Value::Bool(b)) => *b,
                    Some(_) => {
                        return Err(bad(
                            "NF-MA-010",
                            &format!("{path}.required"),
                            format!("参数 {pn} 的 required 必须是 bool"),
                            "required: true|false",
                        ))
                    }
                };
                let mut np = Map::new();
                np.insert("name".into(), json!(pn));
                np.insert("type".into(), json!(ty));
                np.insert("required".into(), json!(required));
                if let Some(dv) = po.get("description") {
                    if !dv.is_null() {
                        match dv.as_str() {
                            Some(s) if s.chars().count() <= 500 => {
                                np.insert("description".into(), json!(s));
                            }
                            Some(_) => {
                                return Err(bad(
                                    "NF-MA-010",
                                    &format!("{path}.description"),
                                    format!("参数 {pn} 的 description 过长（≤500）"),
                                    "缩短参数描述",
                                ))
                            }
                            None => {
                                return Err(bad(
                                    "NF-MA-010",
                                    &format!("{path}.description"),
                                    format!("参数 {pn} 的 description 必须是 string"),
                                    "给字符串描述或省略",
                                ))
                            }
                        }
                    }
                }
                if let Some(dv) = po.get("default") {
                    if !dv.is_null() {
                        if required {
                            return Err(bad(
                                "NF-MA-010",
                                &format!("{path}.default"),
                                format!("参数 {pn} required=true 时不能再给 default（有默认值即非必填）"),
                                "二选一：required=true 不给 default；或 required=false 给 default",
                            ));
                        }
                        if let Some(fp) = find_float_path(dv, &format!("{path}.default")) {
                            return Err(bad(
                                "NF-MA-010",
                                &format!("{path}.default"),
                                format!("参数 {pn} 的 default 禁浮点（{fp}；canonical 只允许整数）"),
                                "改用整数或字符串",
                            ));
                        }
                        if !value_matches_type(&ty, dv) {
                            return Err(bad(
                                "NF-MA-010",
                                &format!("{path}.default"),
                                format!("参数 {pn} 的 default 与声明类型 {ty} 不符"),
                                "让 default 与 type 一致（null 视为未给默认值）",
                            ));
                        }
                        np.insert("default".into(), dv.clone());
                    }
                }
                ptypes.insert(pn, ty);
                params_out.push(Value::Object(np));
            }
        }
    }

    // ---- steps ----
    let mut steps_out: Vec<Value> = Vec::new();
    let svv = match obj.get("steps") {
        Some(v) => v,
        None => {
            return Err(bad(
                "NF-MA-010",
                &format!("{base}.steps"),
                "缺必填字段 steps（至少 1 步，只引用已注册 op）",
                "steps: [{id, op, args?, label?, why?}]；op 必须是能力注册表成员",
            ))
        }
    };
    let sarr = match svv.as_array() {
        Some(a) => a,
        None => {
            return Err(bad(
                "NF-MA-010",
                &format!("{base}.steps"),
                "steps 必须是数组",
                "steps: [{id, op, args?, label?, why?}]",
            ))
        }
    };
    if sarr.is_empty() || sarr.len() > MAX_STEPS {
        return Err(bad(
            "NF-MA-010",
            &format!("{base}.steps"),
            format!("steps 数量非法：{}（必须 1..{MAX_STEPS}）", sarr.len()),
            "至少 1 步、至多 64 步",
        ));
    }
    let mut seen_ids: BTreeSet<String> = BTreeSet::new();
    for (i, s) in sarr.iter().enumerate() {
        let path = format!("{base}.steps[{i}]");
        let so = match s.as_object() {
            Some(o) => o,
            None => {
                return Err(bad(
                    "NF-MA-010",
                    &path,
                    "steps 元素必须是 object",
                    "每步 {id, op, args?, label?, why?}",
                ))
            }
        };
        for k in so.keys() {
            match k.as_str() {
                "id" | "op" | "args" | "label" | "why" => {}
                _ if forbidden_key(k) => {
                    return Err(bad(
                        "NF-MA-010",
                        &format!("{path}.{k}"),
                        format!("步骤禁止字段 {k}：我的动作只引用已注册 op，不支持 raw script/shell/eval 后门"),
                        "删除该字段；用 op+args 表达步骤（op 必须是注册表真实成员）",
                    ))
                }
                _ => {
                    return Err(bad(
                        "NF-MA-010",
                        &format!("{path}.{k}"),
                        format!("步骤不接受字段 {k}（只允许 id/op/args/label/why）"),
                        "只传 id/op/args/label/why",
                    ))
                }
            }
        }
        let sid = match so.get("id").and_then(Value::as_str) {
            Some(x) if valid_step_id(x) => x.to_string(),
            Some(x) => {
                return Err(bad(
                    "NF-MA-010",
                    &format!("{path}.id"),
                    format!("step id 非法：{x:?}（^[A-Za-z0-9][A-Za-z0-9_.-]{{0,31}}$）"),
                    "用字母数字开头的短 id（如 s1、lookup）",
                ))
            }
            None => {
                return Err(bad(
                    "NF-MA-010",
                    &format!("{path}.id"),
                    "步骤缺 id",
                    "给步骤一个动作内唯一 id（失败定位/--approve 用它）",
                ))
            }
        };
        if !seen_ids.insert(sid.clone()) {
            return Err(bad(
                "NF-MA-010",
                &format!("{path}.id"),
                format!("step id 重复：{sid}"),
                "步骤 id 在动作内必须唯一",
            ));
        }
        let op = match so.get("op").and_then(Value::as_str) {
            Some(x) if !x.trim().is_empty() => x.trim().to_string(),
            _ => {
                return Err(bad(
                    "NF-MA-010",
                    &format!("{path}.op"),
                    "步骤缺 op（必须是能力注册表真实成员）",
                    "给已注册 op 名（nf-app cap list 查看）",
                ))
            }
        };
        if op.starts_with("my-action-") {
            return Err(bad(
                "NF-MA-011",
                &format!("{path}.op"),
                format!("不允许嵌套我的动作：op={op}（禁止 my-action-* 递归组合）"),
                "把被组合动作的步骤展开到本动作；不支持动作嵌套/条件/循环",
            ));
        }
        if registry_entry(&op).is_none() {
            return Err(bad(
                "NF-MA-011",
                &format!("{path}.op"),
                format!("未注册 op：{op}（必须是统一能力注册表当前成员；未知/拼错 op 一律拒绝，零写）"),
                "用 nf-app cap list 查注册表里的真实 op 名；或在能力注册表登记后再用",
            ));
        }
        let args = match so.get("args") {
            None | Some(Value::Null) => json!({}),
            Some(Value::Object(m)) => Value::Object(m.clone()),
            Some(_) => {
                return Err(bad(
                    "NF-MA-010",
                    &format!("{path}.args"),
                    "步骤 args 必须是 object（模板字符串写在值里）",
                    "args: {字段: 值或 {{param}} 占位}",
                ))
            }
        };
        if let Some(fp) = find_float_path(&args, &format!("{path}.args")) {
            return Err(bad(
                "NF-MA-010",
                &format!("{path}.args"),
                format!("args 禁浮点（{fp}；canonical 只允许整数）"),
                "改用整数或字符串",
            ));
        }
        check_args_templates(&args, &ptypes, &format!("{path}.args"))?;
        let mut ns = Map::new();
        ns.insert("id".into(), json!(sid));
        ns.insert("op".into(), json!(op));
        ns.insert("args".into(), args);
        if let Some(l) = so.get("label") {
            if !l.is_null() {
                match l.as_str() {
                    Some(x) if x.chars().count() <= 120 => {
                        ns.insert("label".into(), json!(x));
                    }
                    _ => {
                        return Err(bad(
                            "NF-MA-010",
                            &format!("{path}.label"),
                            "label 必须是 string（≤120 字符）",
                            "给短标签或省略",
                        ))
                    }
                }
            }
        }
        if let Some(w) = so.get("why") {
            if !w.is_null() {
                match w.as_str() {
                    Some(x) if x.chars().count() <= 500 => {
                        ns.insert("why".into(), json!(x));
                    }
                    _ => {
                        return Err(bad(
                            "NF-MA-010",
                            &format!("{path}.why"),
                            "why 必须是 string（≤500 字符）",
                            "给步骤目的说明或省略",
                        ))
                    }
                }
            }
        }
        steps_out.push(Value::Object(ns));
    }

    Ok(json!({
        "name": name,
        "description": description,
        "params": Value::Array(params_out),
        "steps": Value::Array(steps_out),
    }))
}

struct Target {
    id: Option<String>,
    name: Option<String>,
}

fn parse_target(req: &Value) -> Result<Target, CoreError> {
    let id = match req.get("id") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if valid_action_id(s.trim()) => Some(s.trim().to_string()),
        Some(Value::String(s)) => {
            return Err(err_at(
                "NF-MA-001",
                "$.id",
                format!("动作 id 非法：{s:?}（应为 ma_<16hex>）"),
            ))
        }
        Some(_) => return Err(err_at("NF-MA-001", "$.id", "id 必须是 string")),
    };
    let name = match req.get("name") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if valid_name(s.trim()) => Some(s.trim().to_string()),
        Some(Value::String(s)) => {
            return Err(err_at(
                "NF-MA-001",
                "$.name",
                format!("动作 name 非法：{s:?}"),
            ))
        }
        Some(_) => return Err(err_at("NF-MA-001", "$.name", "name 必须是 string")),
    };
    if id.is_some() && name.is_some() {
        return Err(err_at("NF-MA-001", "$.id", "id 与 name 只能给一个（同时给无法判定目标）"));
    }
    if id.is_none() && name.is_none() {
        return Err(err_at("NF-MA-001", "$.name", "缺动作目标：给 name 或 id 之一"));
    }
    Ok(Target { id, name })
}

fn parse_action_bytes(bytes: &[u8], rel: &str) -> Result<Value, CoreError> {
    parse_json_bytes(bytes).map_err(|e| {
        err_at(
            "NF-MA-007",
            "$",
            format!("动作记录不是合法 JSON（{rel}）：{}", e.message),
        )
        .with_fix("不要手改 my-actions/actions/** 或 my-actions/versions/**；用 show/list 查可读记录，重新 update/save 新版本")
    })
}

/// 复核记录：schema、action_digest 复算、id 模式、与文件名 id/version 一致。不一致 fail-closed → NF-MA-007。
fn check_action_record(
    rec: &Value,
    rel: &str,
    expect_id: Option<&str>,
    expect_version: Option<u64>,
) -> Result<Value, CoreError> {
    if !rec.is_object() {
        return Err(err_at("NF-MA-007", "$", format!("动作记录顶层必须是 object（{rel}）"))
            .with_fix("不要手改 my-actions/**；用 show/list 查可读记录"));
    }
    let issues = validate(ACTION_SCHEMA, rec);
    if let Some(i) = issues.first() {
        return Err(bad(
            "NF-MA-007",
            &i.path,
            format!("动作记录 schema 不符（{rel}）：{}", i.message),
            "记录被改/损坏；不要手改 my-actions/**，用 list 看 invalid 或重新 save/update",
        ));
    }
    let mut body = rec.as_object().cloned().unwrap_or_default();
    let recorded = sv(rec, "action_digest").to_string();
    body.remove("action_digest");
    let recomputed = dg(&Value::Object(body));
    if recorded != recomputed {
        return Err(bad(
            "NF-MA-007",
            "$.action_digest",
            format!("动作记录被改：action_digest 不符（记录 {recorded}，复算 {recomputed}；{rel}）"),
            "不要手改 my-actions/actions/** 或 my-actions/versions/**；重新 save/update 生成新记录",
        ));
    }
    let rid = sv(rec, "id");
    if !valid_action_id(rid) {
        return Err(err_at("NF-MA-007", "$.id", format!("动作记录 id 非法：{rid:?}（{rel}）")));
    }
    if let Some(eid) = expect_id {
        if rid != eid {
            return Err(err_at(
                "NF-MA-007",
                "$.id",
                format!("动作记录 id 与文件名不符：record={rid} file={eid}（{rel}）"),
            ));
        }
    }
    let ver = rec.get("version").and_then(Value::as_u64).unwrap_or(0);
    if let Some(ev) = expect_version {
        if ver != ev {
            return Err(err_at(
                "NF-MA-007",
                "$.version",
                format!("版本文件 v{ev}.json 内 version={ver} 与文件名不符（{rel}）"),
            ));
        }
    }
    // 语义复核（schema 不覆盖的部分）：动作名/step id/参数名/op 白名单/占位符仍须合法。
    let spec = json!({
        "name": rec.get("name").cloned().unwrap_or(Value::Null),
        "description": rec.get("description").cloned().unwrap_or(json!("")),
        "params": rec.get("params").cloned().unwrap_or(json!([])),
        "steps": rec.get("steps").cloned().unwrap_or(json!([])),
    });
    let norm = validate_action_spec(&spec).map_err(|e| {
        err_at(
            "NF-MA-007",
            "$",
            format!("动作记录语义复核失败（{rel}）：{}", e.message),
        )
        .with_fix("记录被改/来自不兼容版本；重新 save/update")
    })?;
    if norm != spec {
        return Err(err_at(
            "NF-MA-007",
            "$",
            format!("动作记录未规范化（params/steps 形状或字段与规范不符；{rel}）"),
        ));
    }
    Ok(rec.clone())
}

fn action_files(root: &Path) -> Result<Vec<PathBuf>, CoreError> {
    let dir = rjoin(root, ACTIONS_DIR);
    let rd = match fs::read_dir(&dir) {
        Ok(r) => r,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(vec![]),
        Err(e) => return Err(err("NF-MA-006", format!("读 my-actions/actions 失败：{e}"))),
    };
    let mut out: Vec<PathBuf> = Vec::new();
    for ent in rd.flatten() {
        let p = ent.path();
        if p.extension().and_then(|s| s.to_str()) == Some("json") {
            out.push(p);
        }
    }
    out.sort();
    Ok(out)
}

fn load_action_file(root: &Path, rel: &str, expect_id: &str, expect_version: Option<u64>) -> Result<Value, CoreError> {
    let path = rjoin(root, rel);
    let bytes = fs::read(&path).map_err(|e| {
        if e.kind() == std::io::ErrorKind::NotFound {
            if expect_version.is_some() {
                err("NF-MA-008", format!("历史版本不存在：{rel}"))
            } else {
                err("NF-MA-002", format!("动作不存在：{rel}（用 nf my-action list 查看）"))
            }
        } else {
            err("NF-MA-006", format!("读动作记录失败（{rel}）：{e}"))
        }
    })?;
    let rec = parse_action_bytes(&bytes, rel)?;
    check_action_record(&rec, rel, Some(expect_id), expect_version)
}

fn load_latest_by_id(root: &Path, id: &str) -> Result<Value, CoreError> {
    load_action_file(root, &format!("{ACTIONS_DIR}/{id}.json"), id, None)
}

fn load_version(root: &Path, id: &str, version: u64) -> Result<Value, CoreError> {
    load_action_file(root, &format!("{VERSIONS_DIR}/{id}/v{version}.json"), id, Some(version))
}

fn find_by_name(root: &Path, name: &str) -> Result<Value, CoreError> {
    let mut hits: Vec<Value> = Vec::new();
    let mut first_bad: Option<CoreError> = None;
    for p in action_files(root)? {
        let fname = p.file_name().and_then(|s| s.to_str()).unwrap_or("");
        let id = fname.strip_suffix(".json").unwrap_or("");
        if !valid_action_id(id) {
            continue;
        }
        let rel = format!("{ACTIONS_DIR}/{fname}");
        let bytes = match fs::read(&p) {
            Ok(b) => b,
            Err(_) => continue,
        };
        // 先看原始 JSON 里的 name：记录被改但 name 仍匹配 → 必须报 NF-MA-007（而不是假装不存在）。
        let raw: Value = match parse_json_bytes(&bytes) {
            Ok(r) => r,
            Err(_) => continue,
        };
        if sv(&raw, "name") != name {
            continue;
        }
        match check_action_record(&raw, &rel, Some(id), None) {
            Ok(rec) => hits.push(rec),
            Err(e) => {
                if first_bad.is_none() {
                    first_bad = Some(e);
                }
            }
        }
    }
    if let Some(e) = first_bad {
        return Err(e);
    }
    match hits.len() {
        1 => Ok(hits.remove(0)),
        0 => Err(err("NF-MA-002", format!("动作不存在：name={name}（用 nf my-action list 查看）"))),
        _ => Err(err(
            "NF-MA-007",
            format!("存在多条同名动作记录：name={name}（动作存储被改/重复；fail-closed）"),
        )),
    }
}

fn resolve_latest(root: &Path, req: &Value) -> Result<Value, CoreError> {
    let t = parse_target(req)?;
    match (&t.id, &t.name) {
        (Some(id), None) => load_latest_by_id(root, id),
        (None, Some(name)) => find_by_name(root, name),
        _ => unreachable!(),
    }
}

fn resolve_action_for(req: &Value, root: &Path) -> Result<Value, CoreError> {
    let t = parse_target(req)?;
    let version = match req.get("version") {
        None | Some(Value::Null) => None,
        Some(Value::Number(n)) if n.as_u64().map(|v| v >= 1).unwrap_or(false) => n.as_u64(),
        _ => {
            return Err(err_at(
                "NF-MA-001",
                "$.version",
                "version 必须是 ≥1 的整数",
            ))
        }
    };
    let latest = match (&t.id, &t.name) {
        (Some(id), None) => load_latest_by_id(root, id)?,
        (None, Some(name)) => find_by_name(root, name)?,
        _ => unreachable!(),
    };
    if let Some(v) = version {
        let id = sv(&latest, "id").to_string();
        let latest_ver = latest.get("version").and_then(Value::as_u64).unwrap_or(0);
        if v > latest_ver {
            return Err(err(
                "NF-MA-008",
                format!("历史版本不存在：{} v{v}（当前最新 v{latest_ver}）", id),
            ));
        }
        return load_version(root, &id, v);
    }
    Ok(latest)
}

struct ParamAnalysis {
    effective: BTreeMap<String, Value>,
    missing: Vec<String>,
    unknown: Vec<String>,
    issues: Vec<Value>,
}

fn analyze_params(action: &Value, provided: &Value) -> Result<ParamAnalysis, CoreError> {
    let provided_obj = match provided {
        Value::Null => Map::new(),
        Value::Object(m) => m.clone(),
        _ => {
            return Err(err_at(
                "NF-MA-001",
                "$.params",
                "params 必须是 object（参数名 → 值）",
            ))
        }
    };
    let defs = action.get("params").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut declared: BTreeMap<String, Value> = BTreeMap::new();
    for d in &defs {
        declared.insert(sv(d, "name").to_string(), d.clone());
    }
    let mut unknown: Vec<String> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    for k in provided_obj.keys() {
        if !declared.contains_key(k) {
            unknown.push(k.clone());
            issues.push(json!({
                "code": "NF-MA-021",
                "path": format!("$.params.{k}"),
                "message": format!("未知参数：{k}（未在动作 params 声明）"),
            }));
        }
    }
    let mut effective: BTreeMap<String, Value> = BTreeMap::new();
    let mut missing: Vec<String> = Vec::new();
    for (name, d) in &declared {
        let ty = sv(d, "type");
        let required = d.get("required").and_then(Value::as_bool).unwrap_or(false);
        if let Some(v) = provided_obj.get(name) {
            let mut ok = value_matches_type(ty, v);
            if ok && find_float_path(v, &format!("$.params.{name}")).is_some() {
                ok = false;
            }
            if ok {
                effective.insert(name.clone(), v.clone());
            } else {
                issues.push(json!({
                    "code": "NF-MA-022",
                    "path": format!("$.params.{name}"),
                    "message": format!("参数 {name} 声明类型 {ty}，实际值不匹配（禁浮点/禁 null）"),
                }));
            }
        } else if let Some(dv) = d.get("default") {
            effective.insert(name.clone(), dv.clone());
        } else if required {
            missing.push(name.clone());
        }
    }
    Ok(ParamAnalysis {
        effective,
        missing,
        unknown,
        issues,
    })
}

fn enforce_params(a: &ParamAnalysis) -> Result<(), CoreError> {
    if let Some(k) = a.unknown.first() {
        return Err(bad(
            "NF-MA-021",
            &format!("$.params.{k}"),
            format!("未知参数：{k}（未在动作 params 声明）"),
            "只传动作声明的参数；用 nf my-action show 查看 params",
        ));
    }
    if let Some(k) = a.missing.first() {
        return Err(bad(
            "NF-MA-020",
            &format!("$.params.{k}"),
            format!("缺必填参数：{k}（无 default）"),
            format!("加 --param {k}=<value>（或 --params JSON）；未执行任何步骤"),
        ));
    }
    if let Some(first) = a.issues.first() {
        let code = sv(first, "code");
        if code == "NF-MA-022" {
            return Err(bad(
                "NF-MA-022",
                sv(first, "path"),
                sv(first, "message"),
                "按 show 显示的参数类型传值（string/integer/boolean/object/array；禁浮点/null）；未执行任何步骤",
            ));
        }
    }
    Ok(())
}

fn stringify_param(v: &Value, path: &str) -> Result<String, CoreError> {
    match v {
        Value::String(s) => Ok(s.clone()),
        Value::Number(n) => Ok(n.to_string()),
        Value::Bool(b) => Ok(b.to_string()),
        _ => Err(bad(
            "NF-MA-012",
            path,
            "object/array 参数只能整值占位（不能嵌入文本）",
            "把该 args 值改为恰为 {{param}} 的整值占位",
        )),
    }
}

fn subst_value(
    v: &Value,
    values: &BTreeMap<String, Value>,
    unresolved: &mut BTreeSet<String>,
) -> Result<Value, CoreError> {
    match v {
        Value::String(s) => {
            if let Some(name) = whole_placeholder(s) {
                if let Some(val) = values.get(&name) {
                    return Ok(val.clone());
                }
                unresolved.insert(name);
                return Ok(Value::String(s.clone()));
            }
            let mut out = String::new();
            let mut rest = s.as_str();
            loop {
                match rest.find("{{") {
                    Some(pos) => {
                        out.push_str(&rest[..pos]);
                        let after = &rest[pos + 2..];
                        let close = after.find("}}").unwrap_or(after.len());
                        let name = after[..close].trim();
                        if let Some(val) = values.get(name) {
                            out.push_str(&stringify_param(val, "$.args")?);
                        } else {
                            unresolved.insert(name.to_string());
                            out.push_str(&format!("{{{{{name}}}}}"));
                        }
                        rest = if close + 2 <= after.len() {
                            &after[close + 2..]
                        } else {
                            ""
                        };
                    }
                    None => {
                        out.push_str(rest);
                        break;
                    }
                }
            }
            Ok(Value::String(out))
        }
        Value::Array(arr) => {
            let mut out: Vec<Value> = Vec::new();
            for item in arr {
                out.push(subst_value(item, values, unresolved)?);
            }
            Ok(Value::Array(out))
        }
        Value::Object(m) => {
            let mut out = Map::new();
            for (k, val) in m {
                out.insert(k.clone(), subst_value(val, values, unresolved)?);
            }
            Ok(Value::Object(out))
        }
        _ => Ok(v.clone()),
    }
}

fn step_placeholders(args: &Value, out: &mut BTreeSet<String>) {
    match args {
        Value::String(s) => {
            if let Ok(names) = scan_placeholders(s, "$.args") {
                for n in names {
                    out.insert(n);
                }
            }
        }
        Value::Array(a) => {
            for x in a {
                step_placeholders(x, out);
            }
        }
        Value::Object(m) => {
            for x in m.values() {
                step_placeholders(x, out);
            }
        }
        _ => {}
    }
}

fn build_history(root: &Path, id: &str) -> Result<Vec<Value>, CoreError> {
    let dir = rjoin(root, VERSIONS_DIR).join(id);
    let rd = match fs::read_dir(&dir) {
        Ok(r) => r,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(vec![]),
        Err(e) => return Err(err("NF-MA-006", format!("读历史版本目录失败：{e}"))),
    };
    let mut rows: Vec<(u64, Value)> = Vec::new();
    for ent in rd.flatten() {
        let fname = ent.file_name();
        let fname = fname.to_string_lossy().to_string();
        let ver: u64 = match fname.strip_prefix('v').and_then(|x| x.strip_suffix(".json")).and_then(|x| x.parse().ok()) {
            Some(v) if v >= 1 => v,
            _ => continue,
        };
        let rel = format!("{VERSIONS_DIR}/{id}/{fname}");
        let rec = load_version(root, id, ver)?;
        rows.push((
            ver,
            json!({
                "version": ver,
                "action_digest": sv(&rec, "action_digest"),
                "updated_at": sv(&rec, "updated_at"),
                "by": sv(&rec, "by"),
                "path": rel,
            }),
        ));
    }
    rows.sort_by_key(|(v, _)| *v);
    Ok(rows.into_iter().map(|(_, r)| r).collect())
}

fn write_action_files(root: &Path, rec: &Value) -> Result<(), CoreError> {
    let id = sv(rec, "id");
    let ver = rec.get("version").and_then(Value::as_u64).unwrap_or(0);
    let vrel = format!("{VERSIONS_DIR}/{id}/v{ver}.json");
    let vpath = rjoin(root, &vrel);
    if vpath.exists() {
        return Err(bad(
            "NF-MA-007",
            "$.version",
            format!("版本文件已存在，拒绝覆盖：{vrel}（动作存储被改/版本冲突）"),
            "不要手改 my-actions/**；用 show/list 查可读记录",
        ));
    }
    let bytes = canonical_string_allow_float(rec).into_bytes();
    atomic_write(&vpath, &bytes)?;
    let arel = format!("{ACTIONS_DIR}/{id}.json");
    if let Err(e) = atomic_write(&rjoin(root, &arel), &bytes) {
        let _ = fs::remove_file(&vpath);
        return Err(e);
    }
    Ok(())
}

fn action_state(action: &Value) -> (String, String, u64, String, String) {
    (
        sv(action, "id").to_string(),
        sv(action, "name").to_string(),
        action.get("version").and_then(Value::as_u64).unwrap_or(0),
        sv(action, "action_digest").to_string(),
        sv(action, "created_at").to_string(),
    )
}

fn spec_of(action: &Value) -> Value {
    json!({
        "name": action.get("name").cloned().unwrap_or(Value::Null),
        "description": action.get("description").cloned().unwrap_or(json!("")),
        "params": action.get("params").cloned().unwrap_or(json!([])),
        "steps": action.get("steps").cloned().unwrap_or(json!([])),
    })
}

// ------------------------------------------------------------------ ops

pub fn my_action_save_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-MA-001", "my-action-save 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "action", "confirm", "reason", "by", "at"])?;
    let root = req_root(req)?;
    let (by, at, reason) = write_gate(req, "my-action-save")?;
    let spec = req
        .get("action")
        .ok_or_else(|| err_at("NF-MA-001", "$.action", "缺必填字段 action（{name,description?,params?,steps}）"))?;
    let norm = validate_action_spec(spec)?;
    let name = sv(&norm, "name").to_string();

    // 同名唯一：先按 name 查找已有合法最新记录。同规格 → 幂等 already=true；异规格 → NF-MA-003（必须用 update 生成新版本）。
    let actions_dir = rjoin(&root, ACTIONS_DIR);
    for p in action_files(&root)? {
        let fname = p.file_name().and_then(|s| s.to_str()).unwrap_or("");
        let eid = fname.strip_suffix(".json").unwrap_or("");
        if !valid_action_id(eid) {
            continue;
        }
        let rel = format!("{ACTIONS_DIR}/{fname}");
        let bytes = match fs::read(&p) {
            Ok(b) => b,
            Err(_) => continue,
        };
        let rec = match parse_json_bytes(&bytes) {
            Ok(r) => r,
            Err(_) => continue,
        };
        if check_action_record(&rec, &rel, Some(eid), None).is_ok() && sv(&rec, "name") == name {
            if spec_of(&rec) == norm {
                let (aid, aname, ver, adigest, _) = action_state(&rec);
                let history = build_history(&root, &aid)?;
                let mut result = json!({
                    "schema": "nf-my-action-operation/1",
                    "action": "save",
                    "ok": true,
                    "already": true,
                    "changed": false,
                    "confirm": true,
                    "action_id": aid,
                    "name": aname,
                    "version": ver,
                    "previous_version": Value::Null,
                    "action_digest": adigest,
                    "action_path": format!("{ACTIONS_DIR}/{aid}.json"),
                    "version_path": format!("{VERSIONS_DIR}/{aid}/v{ver}.json"),
                    "history": history,
                    "record": rec,
                    "by": by,
                    "at": rec.get("created_at").cloned().unwrap_or(json!(at)),
                    "reason": reason,
                });
                let rd = dg(&result);
                result["receipt_digest"] = json!(rd);
                self_check(OPERATION_SCHEMA, &result)?;
                return Ok((0, result));
            }
            return Err(bad(
                "NF-MA-003",
                "$.action.name",
                format!("同名动作已存在：{name}（id={eid}）；save 不覆盖/不新建同名动作"),
                format!("用 nf my-action update --name {name} --file <新规格> 生成新版本；或换一个 name"),
            ));
        }
    }

    // 生成不冲突的动作 id（name+at+spec+nonce；改名释放旧名后再 save 不会撞旧 id）。
    let mut id = String::new();
    for nonce in 0u64..1000 {
        let h = dg(&json!({"name": name, "at": at, "spec": norm, "nonce": nonce}));
        let cand = format!("ma_{}", &h[..16]);
        if !actions_dir.join(format!("{cand}.json")).exists() {
            id = cand;
            break;
        }
    }
    if id.is_empty() {
        return Err(err("NF-MA-006", "无法生成不冲突的动作 id（重试或换一个 name）"));
    }

    let mut rec = json!({
        "schema": "nf-my-action/1",
        "id": id,
        "name": name,
        "description": sv(&norm, "description"),
        "params": norm.get("params").cloned().unwrap_or(json!([])),
        "steps": norm.get("steps").cloned().unwrap_or(json!([])),
        "version": 1,
        "created_at": at,
        "updated_at": at,
        "by": by,
    });
    let ad = dg(&rec);
    rec["action_digest"] = json!(ad);
    self_check(ACTION_SCHEMA, &rec)?;
    check_action_record(&rec, &format!("{ACTIONS_DIR}/{id}.json"), Some(&id), Some(1))?;
    write_action_files(&root, &rec)?;
    let history = build_history(&root, &id)?;
    let mut result = json!({
        "schema": "nf-my-action-operation/1",
        "action": "save",
        "ok": true,
        "already": false,
        "changed": true,
        "confirm": true,
        "action_id": id,
        "name": name,
        "version": 1,
        "previous_version": Value::Null,
        "action_digest": ad,
        "action_path": format!("{ACTIONS_DIR}/{id}.json"),
        "version_path": format!("{VERSIONS_DIR}/{id}/v1.json"),
        "history": history,
        "record": rec,
        "by": by,
        "at": at,
        "reason": reason,
    });
    let rd = dg(&result);
    result["receipt_digest"] = json!(rd);
    self_check(OPERATION_SCHEMA, &result)?;
    Ok((0, result))
}

pub fn my_action_update_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-MA-001", "my-action-update 请求必须是 JSON object"));
    }
    reject_unknown(
        req,
        &["root", "id", "name", "action", "expected_version", "confirm", "reason", "by", "at"],
    )?;
    let root = req_root(req)?;
    let (by, at, reason) = write_gate(req, "my-action-update")?;
    let current = resolve_latest(&root, req)?;
    let (cur_id, cur_name, cur_ver, cur_digest, cur_created) = action_state(&current);
    if let Some(ev) = req.get("expected_version") {
        if !ev.is_null() {
            let ev = ev.as_u64().filter(|v| *v >= 1).ok_or_else(|| {
                err_at("NF-MA-001", "$.expected_version", "expected_version 必须是 ≥1 的整数")
            })?;
            if ev != cur_ver {
                return Err(bad(
                    "NF-MA-009",
                    "$.expected_version",
                    format!("版本冲突：当前最新 version={cur_ver}，expected_version={ev}（零写）"),
                    "先用 nf my-action show 查看最新版本再改（不要覆盖别人刚保存的版本）",
                ));
            }
        }
    }
    let spec = req
        .get("action")
        .ok_or_else(|| err_at("NF-MA-001", "$.action", "缺必填字段 action（新的完整规格 {name,description?,params?,steps}）"))?;
    let norm = validate_action_spec(spec)?;
    let name = sv(&norm, "name").to_string();

    // 改名时也要保持同名唯一
    if name != cur_name {
        for p in action_files(&root)? {
            let fname = p.file_name().and_then(|s| s.to_str()).unwrap_or("");
            let eid = fname.strip_suffix(".json").unwrap_or("");
            if !valid_action_id(eid) || eid == cur_id {
                continue;
            }
            let rel = format!("{ACTIONS_DIR}/{fname}");
            let bytes = match fs::read(&p) {
                Ok(b) => b,
                Err(_) => continue,
            };
            let rec = match parse_json_bytes(&bytes) {
                Ok(r) => r,
                Err(_) => continue,
            };
            if check_action_record(&rec, &rel, Some(eid), None).is_ok() && sv(&rec, "name") == name {
                return Err(bad(
                    "NF-MA-003",
                    "$.action.name",
                    format!("同名动作已存在：{name}（id={eid}）；不能改成已被占用的 name"),
                    "换一个 name，或先更新那个同名动作",
                ));
            }
        }
    }

    if spec_of(&current) == norm {
        let history = build_history(&root, &cur_id)?;
        let mut result = json!({
            "schema": "nf-my-action-operation/1",
            "action": "update",
            "ok": true,
            "already": true,
            "changed": false,
            "confirm": true,
            "action_id": cur_id,
            "name": cur_name,
            "version": cur_ver,
            "previous_version": Value::Null,
            "action_digest": cur_digest,
            "action_path": format!("{ACTIONS_DIR}/{cur_id}.json"),
            "version_path": format!("{VERSIONS_DIR}/{cur_id}/v{cur_ver}.json"),
            "history": history,
            "record": current,
            "by": by,
            "at": at,
            "reason": reason,
        });
        let rd = dg(&result);
        result["receipt_digest"] = json!(rd);
        self_check(OPERATION_SCHEMA, &result)?;
        return Ok((0, result));
    }

    let new_ver = cur_ver + 1;
    let mut rec = json!({
        "schema": "nf-my-action/1",
        "id": cur_id,
        "name": name,
        "description": sv(&norm, "description"),
        "params": norm.get("params").cloned().unwrap_or(json!([])),
        "steps": norm.get("steps").cloned().unwrap_or(json!([])),
        "version": new_ver,
        "created_at": cur_created,
        "updated_at": at,
        "by": by,
    });
    let ad = dg(&rec);
    rec["action_digest"] = json!(ad);
    self_check(ACTION_SCHEMA, &rec)?;
    check_action_record(&rec, &format!("{ACTIONS_DIR}/{cur_id}.json"), Some(&cur_id), Some(new_ver))?;
    write_action_files(&root, &rec)?;
    let history = build_history(&root, &cur_id)?;
    let mut result = json!({
        "schema": "nf-my-action-operation/1",
        "action": "update",
        "ok": true,
        "already": false,
        "changed": true,
        "confirm": true,
        "action_id": cur_id,
        "name": name,
        "version": new_ver,
        "previous_version": cur_ver,
        "action_digest": ad,
        "action_path": format!("{ACTIONS_DIR}/{cur_id}.json"),
        "version_path": format!("{VERSIONS_DIR}/{cur_id}/v{new_ver}.json"),
        "history": history,
        "record": rec,
        "by": by,
        "at": at,
        "reason": reason,
    });
    let rd = dg(&result);
    result["receipt_digest"] = json!(rd);
    self_check(OPERATION_SCHEMA, &result)?;
    Ok((0, result))
}

pub fn my_action_list_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-MA-001", "my-action-list 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root"])?;
    let root = req_root(req)?;
    let mut actions: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for p in action_files(&root)? {
        let fname = p.file_name().and_then(|s| s.to_str()).unwrap_or("").to_string();
        let id = fname.strip_suffix(".json").unwrap_or("").to_string();
        let rel = format!("{ACTIONS_DIR}/{fname}");
        if !valid_action_id(&id) {
            invalid.push(json!({
                "path": rel,
                "code": "NF-MA-007",
                "message": format!("动作文件名不是 ma_<16hex>.json：{fname}"),
            }));
            continue;
        }
        let bytes = match fs::read(&p) {
            Ok(b) => b,
            Err(e) => {
                invalid.push(json!({"path": rel, "code": "NF-MA-006", "message": format!("读失败：{e}")}));
                continue;
            }
        };
        let rec = match parse_action_bytes(&bytes, &rel) {
            Ok(r) => r,
            Err(e) => {
                invalid.push(json!({"path": rel, "code": e.code, "message": e.message}));
                continue;
            }
        };
        match check_action_record(&rec, &rel, Some(&id), None) {
            Ok(rec) => {
                let steps = rec.get("steps").and_then(Value::as_array).cloned().unwrap_or_default();
                let mut writes = 0u64;
                for s in &steps {
                    let op = sv(s, "op");
                    if let Some(e) = registry_entry(op) {
                        if !entry_read_only(e) {
                            writes += 1;
                        }
                    }
                }
                let params = rec.get("params").and_then(Value::as_array).cloned().unwrap_or_default();
                actions.push(json!({
                    "id": sv(&rec, "id"),
                    "name": sv(&rec, "name"),
                    "description": sv(&rec, "description"),
                    "version": rec.get("version").cloned().unwrap_or(json!(1)),
                    "param_count": params.len(),
                    "step_count": steps.len(),
                    "write_step_count": writes,
                    "created_at": sv(&rec, "created_at"),
                    "updated_at": sv(&rec, "updated_at"),
                    "by": sv(&rec, "by"),
                    "action_digest": sv(&rec, "action_digest"),
                    "path": rel,
                }));
            }
            Err(e) => {
                invalid.push(json!({"path": rel, "code": e.code, "message": e.message}));
            }
        }
    }
    actions.sort_by(|a, b| {
        (sv(a, "name"), sv(a, "id")).cmp(&(sv(b, "name"), sv(b, "id")))
    });
    invalid.sort_by(|a, b| sv(a, "path").cmp(sv(b, "path")));
    let total = actions.len();
    let count = total;
    let invalid_count = invalid.len();
    let mut report = json!({
        "schema": "nf-my-action-list/1",
        "root": root.to_string_lossy().replace('\\', "/"),
        "count": count,
        "total": total,
        "invalid_count": invalid_count,
        "actions": actions,
        "invalid": invalid,
    });
    let ld = dg(&report);
    report["list_digest"] = json!(ld);
    self_check(LIST_SCHEMA, &report)?;
    Ok((0, report))
}

pub fn my_action_show_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-MA-001", "my-action-show 请求必须是 JSON object"));
    }
    reject_unknown(req, &["root", "id", "name", "version", "params"])?;
    let root = req_root(req)?;
    let provided = match req.get("params") {
        None | Some(Value::Null) => json!({}),
        Some(Value::Object(m)) => Value::Object(m.clone()),
        Some(_) => {
            return Err(err_at("NF-MA-001", "$.params", "params 必须是 object（参数名 → 值）"))
        }
    };
    let action = resolve_action_for(req, &root)?;
    let version = action.get("version").and_then(Value::as_u64).unwrap_or(1);
    let source = if req.get("version").map(|v| !v.is_null()).unwrap_or(false) {
        "version"
    } else {
        "latest"
    };
    let pa = analyze_params(&action, &provided)?;
    let steps = action.get("steps").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut steps_out: Vec<Value> = Vec::new();
    let mut all_valid = pa.unknown.is_empty() && pa.missing.is_empty() && pa.issues.is_empty();
    for (i, step) in steps.iter().enumerate() {
        let sid = sv(step, "id");
        let op = sv(step, "op");
        let args = step.get("args").cloned().unwrap_or(json!({}));
        let entry = registry_entry(op);
        let write = entry.map(entry_read_only).map(|r| !r).unwrap_or(false);
        let capability = entry.and_then(entry_capability).map(Value::String).unwrap_or(Value::Null);
        let mut issues: Vec<Value> = Vec::new();
        let mut unresolved: BTreeSet<String> = BTreeSet::new();
        if entry.is_none() {
            issues.push(json!({
                "code": "NF-MA-041",
                "path": "$.op",
                "message": format!("op {op} 已不在能力注册表（记录来自旧注册表或注册表变更）"),
            }));
        }
        let effective_args: Value;
        if !pa.unknown.is_empty() || !pa.issues.is_empty() {
            // 未知参数/类型错误：不替换该步（显示原模板），只列出这个步骤引用的未解析占位符
            step_placeholders(&args, &mut unresolved);
            for u in &unresolved {
                issues.push(json!({
                    "code": "NF-MA-020",
                    "path": "$.args",
                    "message": format!("缺少参数值：{u}"),
                }));
            }
            effective_args = args.clone();
        } else {
            match subst_value(&args, &pa.effective, &mut unresolved) {
                Ok(v) => effective_args = v,
                Err(e) => {
                    issues.push(json!({"code": e.code, "path": e.path.clone().unwrap_or_else(|| "$.args".to_string()), "message": e.message}));
                    effective_args = args.clone();
                }
            }
            for u in &unresolved {
                issues.push(json!({
                    "code": "NF-MA-020",
                    "path": "$.args",
                    "message": format!("缺少参数值：{u}（未提供且无 default）"),
                }));
            }
        }
        let valid = issues.is_empty();
        if !valid {
            all_valid = false;
        }
        let eff_digest = dg(&effective_args);
        steps_out.push(json!({
            "index": i,
            "id": sid,
            "op": op,
            "label": step.get("label").cloned().unwrap_or(Value::Null),
            "why": step.get("why").cloned().unwrap_or(Value::Null),
            "write": write,
            "capability": capability,
            "args": args,
            "effective_args": effective_args,
            "effective_args_digest": eff_digest,
            "unresolved": unresolved.into_iter().collect::<Vec<String>>(),
            "valid": valid,
            "issues": issues,
        }));
    }
    if !pa.unknown.is_empty() || !pa.missing.is_empty() || !pa.issues.is_empty() {
        all_valid = false;
    }
    let mut out = json!({
        "schema": "nf-my-action-show/1",
        "action": action,
        "source": source,
        "version": version,
        "params": {
            "provided": provided,
            "effective": Value::Object(pa.effective.into_iter().collect()),
            "missing": pa.missing,
            "unknown": pa.unknown,
            "issues": pa.issues,
        },
        "steps": steps_out,
        "all_valid": all_valid,
    });
    let sd = dg(&out);
    out["show_digest"] = json!(sd);
    self_check(SHOW_SCHEMA, &out)?;
    Ok((0, out))
}

fn grant_check(cap: &str) -> Result<(), (String, String)> {
    let path = std::env::var("NF_CAPABILITY_GRANT").unwrap_or_default();
    let path = path.trim().to_string();
    if path.is_empty() {
        return Err((
            format!("写步骤未授权能力 {cap}（NF-AUTH-001）：未设置 NF_CAPABILITY_GRANT（会话 grant 缺失）"),
            format!("设置 NF_CAPABILITY_GRANT=<grant.json>（nf-capability-grant/1，granted 含 {cap} 或 * 且未被 denied）；不自动授权"),
        ));
    }
    let bytes = match fs::read(&path) {
        Ok(b) => b,
        Err(e) => {
            return Err((
                format!("写步骤未授权能力 {cap}（NF-AUTH-001）：授权文件不可读（{e}）"),
                "把 NF_CAPABILITY_GRANT 指向可读的 nf-capability-grant/1 JSON；不自动授权".to_string(),
            ))
        }
    };
    let grant: Value = match serde_json::from_slice(&bytes) {
        Ok(v) => v,
        Err(e) => {
            return Err((
                format!("写步骤未授权能力 {cap}（NF-AUTH-001）：授权文件不是合法 JSON（{e}）"),
                "按 app/schema/nf-capability-grant.schema.json 写；不自动授权".to_string(),
            ))
        }
    };
    let issues = validate("nf-capability-grant", &grant);
    if let Some(i) = issues.first() {
        return Err((
            format!("写步骤未授权能力 {cap}（NF-AUTH-001）：授权文件不合 nf-capability-grant/1（{} @ {}）", i.message, i.path),
            "按 app/schema/nf-capability-grant.schema.json 修正 grant；不自动授权".to_string(),
        ));
    }
    if !crate::capability::allows(&grant, cap) {
        return Err((
            format!("写步骤未授权能力 {cap}（NF-AUTH-001）：会话 grant 未授予（默认拒绝；denied 优先于 granted）"),
            format!("在会话 grant 的 granted 里加入 {cap}（或 *）且不要放进 denied；不自动授权"),
        ));
    }
    Ok(())
}

fn confirm_check(entry: &Value, eff_args: &Value, step_id: &str, op: &str) -> Result<(), (String, String)> {
    let props = entry.pointer("/input_schema/properties").and_then(Value::as_object);
    let has_confirm = props.map(|p| p.contains_key("confirm")).unwrap_or(false);
    if has_confirm {
        let ok = eff_args.get("confirm").and_then(Value::as_bool) == Some(true);
        if !ok {
            return Err((
                format!("写步骤 {step_id}({op}) 缺显式 confirm=true（有效参数里没有 confirm=true；不自动添加 consent/confirm）"),
                format!("在动作该步 args 里显式写 \"confirm\": true（或通过参数传入），核对后重跑；或从动作中移除该写步骤"),
            ));
        }
    }
    let reason_required = entry
        .pointer("/input_schema/required")
        .and_then(Value::as_array)
        .map(|a| a.iter().any(|x| x.as_str() == Some("reason")))
        .unwrap_or(false);
    if reason_required {
        let ok = eff_args
            .get("reason")
            .and_then(Value::as_str)
            .map(|s| !s.trim().is_empty())
            .unwrap_or(false);
        if !ok {
            return Err((
                format!("写步骤 {step_id}({op}) 的 reason 为空（写 op 契约要求非空 reason；不自动填写）"),
                "在动作该步 args 里显式写非空 \"reason\"（或通过参数传入），核对后重跑".to_string(),
            ));
        }
    }
    Ok(())
}

fn step_error_from_env(env: &crate::error::Envelope, op: &str) -> (String, String, String, Option<String>) {
    if let Some(e) = &env.error {
        let code = e.get("code").and_then(Value::as_str).unwrap_or("NF-MA-040").to_string();
        let msg = e.get("message").and_then(Value::as_str).unwrap_or("步骤执行失败").to_string();
        let fix = e
            .get("fix")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
            .unwrap_or("按该步 op 的错误/修复指引修正参数或前置条件后重跑")
            .to_string();
        let path = e.get("path").and_then(Value::as_str).map(str::to_string);
        return (code, msg, fix, path);
    }
    if let Some(res) = &env.result {
        if let Some(issues) = res.get("issues").and_then(Value::as_array) {
            if let Some(i) = issues
                .iter()
                .find(|i| i.get("severity").and_then(Value::as_str) == Some("error"))
                .or_else(|| issues.first())
            {
                let code = i.get("code").and_then(Value::as_str).unwrap_or("NF-MA-040").to_string();
                let msg = i.get("message").and_then(Value::as_str).unwrap_or("步骤执行失败").to_string();
                let fix = i
                    .get("fix")
                    .and_then(Value::as_str)
                    .filter(|s| !s.is_empty())
                    .unwrap_or("按该步 issues 的 path/message 修正后重跑")
                    .to_string();
                let path = i.get("path").and_then(Value::as_str).map(str::to_string);
                return (code, msg, fix, path);
            }
        }
    }
    (
        "NF-MA-040".to_string(),
        format!("步骤 op {op} 执行失败（exit={}）", env.exit),
        "查看该步结果/输出并修复参数或前置条件后重跑；run record 保留已完成步骤与摘要".to_string(),
        None,
    )
}

fn error_obj(code: &str, message: &str, fix: &str, path: Option<&str>) -> Value {
    let mut m = Map::new();
    m.insert("code".into(), json!(code));
    m.insert("message".into(), json!(message));
    m.insert("fix".into(), json!(fix));
    if let Some(p) = path {
        m.insert("path".into(), json!(p));
    }
    Value::Object(m)
}

pub fn my_action_run_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-MA-001", "my-action-run 请求必须是 JSON object"));
    }
    reject_unknown(
        req,
        &["root", "id", "name", "version", "params", "approve_steps", "at", "by"],
    )?;
    let root = req_root(req)?;
    let at = opt_at(req)?;
    let by = opt_by(req, "local")?;
    let provided = match req.get("params") {
        None | Some(Value::Null) => json!({}),
        Some(Value::Object(m)) => Value::Object(m.clone()),
        Some(_) => {
            return Err(err_at("NF-MA-001", "$.params", "params 必须是 object（参数名 → 值）"))
        }
    };
    let action = resolve_action_for(req, &root)?;
    let action_id = sv(&action, "id").to_string();
    let action_name = sv(&action, "name").to_string();
    let action_version = action.get("version").and_then(Value::as_u64).unwrap_or(1);
    let action_digest = sv(&action, "action_digest").to_string();
    let steps = action.get("steps").and_then(Value::as_array).cloned().unwrap_or_default();

    let mut approve: Vec<String> = Vec::new();
    if let Some(av) = req.get("approve_steps") {
        if !av.is_null() {
            let arr = av.as_array().ok_or_else(|| {
                err_at("NF-MA-001", "$.approve_steps", "approve_steps 必须是步骤 id 字符串数组")
            })?;
            let step_ids: BTreeSet<&str> = steps.iter().map(|s| sv(s, "id")).collect();
            for x in arr {
                let s = x.as_str().ok_or_else(|| {
                    err_at("NF-MA-001", "$.approve_steps", "approve_steps 元素必须是 string")
                })?;
                if !step_ids.contains(s) {
                    return Err(err_at(
                        "NF-MA-001",
                        "$.approve_steps",
                        format!("approve_steps 含不存在的 step id：{s}（动作内步骤：{}）", step_ids.iter().cloned().collect::<Vec<_>>().join(",")),
                    ));
                }
                if !approve.iter().any(|a| a == s) {
                    approve.push(s.to_string());
                }
            }
        }
    }

    let pa = analyze_params(&action, &provided)?;
    enforce_params(&pa)?;
    let params_digest = dg(&Value::Object(pa.effective.clone().into_iter().collect()));
    let param_names: Vec<String> = pa.effective.keys().cloned().collect();

    // 预先分类写步骤（供 run record 显示）
    let write_steps: Vec<String> = steps
        .iter()
        .filter(|s| registry_entry(sv(s, "op")).map(|e| !entry_read_only(e)).unwrap_or(false))
        .map(|s| sv(s, "id").to_string())
        .collect();

    let mut steps_out: Vec<Value> = Vec::new();
    let mut completed: Vec<String> = Vec::new();
    let mut status = "succeeded".to_string();
    let mut top_error: Value = Value::Null;
    let mut attempted = 0usize;

    for (i, step) in steps.iter().enumerate() {
        let sid = sv(step, "id").to_string();
        let op = sv(step, "op").to_string();
        let label = step.get("label").cloned().unwrap_or(Value::Null);
        let why = step.get("why").cloned().unwrap_or(Value::Null);
        let args = step.get("args").cloned().unwrap_or(json!({}));
        let entry = registry_entry(&op);
        let (write, capability) = match entry {
            Some(e) => (!entry_read_only(e), entry_capability(e)),
            None => (false, None),
        };
        let mut unresolved: BTreeSet<String> = BTreeSet::new();
        let eff_args = subst_value(&args, &pa.effective, &mut unresolved)?;
        if let Some(u) = unresolved.iter().next() {
            return Err(bad(
                "NF-MA-020",
                "$.params",
                format!("步骤 {sid} 仍缺参数值：{u}"),
                "补齐必填参数后重跑；未执行任何步骤",
            ));
        }
        let eff_digest = dg(&eff_args);
        attempted = i + 1;

        let mut blocked: Option<(String, String, String)> = None;
        if entry.is_none() {
            blocked = Some((
                "NF-MA-041".to_string(),
                format!("步骤 {sid} 的 op {op} 已不在统一能力注册表（注册表变更/记录来自旧版；零执行该步及后续）"),
                "用 nf my-action show 查看该步并用 update 改成已注册 op（或删除该步）；不会执行未知 op".to_string(),
            ));
        } else if write {
            if !approve.iter().any(|a| a == &sid) {
                blocked = Some((
                    "NF-MA-030".to_string(),
                    format!("写步骤 {sid}({op}) 缺显式批准：step id 不在 approve_steps（不会自动添加 consent/confirm）"),
                    format!("核对有效参数后重跑并显式批准该步：nf my-action run … --approve {sid}（或 MCP approve_steps 含 {sid}）"),
                ));
            } else if let Some(cap) = &capability {
                if let Err((m, f)) = grant_check(cap) {
                    blocked = Some(("NF-MA-031".to_string(), m, f));
                }
            } else {
                blocked = Some((
                    "NF-MA-031".to_string(),
                    format!("写步骤 {sid}({op}) 缺 capability 桶：统一能力注册表未登记写能力（fail-closed，不调用）"),
                    "在 protocol/capabilities.json 登记该写 op 的能力桶并重生成注册表后再用；不绕过".to_string(),
                ));
            }
            if blocked.is_none() {
                if let Some(e) = entry {
                    if let Err((m, f)) = confirm_check(e, &eff_args, &sid, &op) {
                        blocked = Some(("NF-MA-032".to_string(), m, f));
                    }
                }
            }
        }

        if let Some((code, message, fix)) = blocked {
            let err = error_obj(&code, &message, &fix, None);
            steps_out.push(json!({
                "index": i,
                "id": sid,
                "op": op,
                "label": label,
                "why": why,
                "write": write,
                "capability": capability,
                "effective_args_digest": eff_digest,
                "status": "blocked",
                "result": Value::Null,
                "result_digest": Value::Null,
                "error": err,
            }));
            status = "blocked".to_string();
            top_error = json!({
                "step_id": sid, "step_index": i, "op": op,
                "code": code, "message": message, "fix": fix,
            });
            break;
        }

        let env = crate::ops::dispatch(&op, &eff_args);
        if env.ok && env.exit == 0 {
            let result = env.result.clone().unwrap_or(Value::Null);
            let rd = dg(&result);
            steps_out.push(json!({
                "index": i,
                "id": sid,
                "op": op,
                "label": label,
                "why": why,
                "write": write,
                "capability": capability,
                "effective_args_digest": eff_digest,
                "status": "succeeded",
                "result": result,
                "result_digest": rd,
                "error": Value::Null,
            }));
            completed.push(sid);
        } else {
            let (code, message, fix, path) = step_error_from_env(&env, &op);
            let err = error_obj(&code, &message, &fix, path.as_deref());
            let result = env.result.clone().unwrap_or(Value::Null);
            let rd = dg(&result);
            steps_out.push(json!({
                "index": i,
                "id": sid,
                "op": op,
                "label": label,
                "why": why,
                "write": write,
                "capability": capability,
                "effective_args_digest": eff_digest,
                "status": "failed",
                "result": result,
                "result_digest": rd,
                "error": err,
            }));
            status = "failed".to_string();
            let mut te = Map::new();
            te.insert("step_id".into(), json!(sid));
            te.insert("step_index".into(), json!(i));
            te.insert("op".into(), json!(op));
            te.insert("code".into(), json!(code));
            te.insert("message".into(), json!(message));
            te.insert("fix".into(), json!(fix));
            if let Some(p) = path {
                te.insert("path".into(), json!(p));
            }
            top_error = Value::Object(te);
            break;
        }
    }

    let pending: Vec<String> = steps
        .iter()
        .skip(attempted)
        .map(|s| sv(s, "id").to_string())
        .collect();
    let mut rec = json!({
        "schema": "nf-my-action-run/1",
        "action_id": action_id,
        "action_name": action_name,
        "action_version": action_version,
        "action_digest": action_digest,
        "params_digest": params_digest,
        "param_names": param_names,
        "approve_steps": approve,
        "status": status,
        "write_steps": write_steps,
        "steps": steps_out,
        "completed_steps": completed,
        "pending_steps": pending,
        "error": top_error,
        "at": at,
        "by": by,
    });
    let rd = dg(&rec);
    rec["run_id"] = json!(format!("mar_{}", &rd[..16]));
    rec["run_digest"] = json!(rd);
    self_check(RUN_SCHEMA, &rec)?;
    let run_id = sv(&rec, "run_id").to_string();
    let rel = format!("{RUNS_DIR}/{run_id}.json");
    let path = rjoin(&root, &rel);
    let bytes = canonical_string_allow_float(&rec).into_bytes();
    if path.exists() {
        match fs::read(&path) {
            Ok(old) if old == bytes => {}
            Ok(_) => {
                return Err(bad(
                    "NF-MA-007",
                    "$.run_id",
                    format!("run 记录已存在且内容不同（{rel}）：拒绝覆盖（被改/冲突）"),
                    "不要手改 my-actions/runs/**；换一个 at 或重新 run",
                ))
            }
            Err(e) => return Err(err("NF-MA-006", format!("读已有 run 记录失败（{rel}）：{e}"))),
        }
    } else {
        atomic_write(&path, &bytes)?;
    }
    Ok((0, rec))
}
