//! V6-42 样例回归集：nf-regression-suite/1（包/做法绑定 + 样例输入 digest + 期望 exit/digest/断言 + covers）
//! → 真实执行既有 op（form-sample-verify / rebuild-verify / form-sample-export / order-can-build ...）→
//! nf-regression-report/1（逐例 pass/fail/skipped、expected/actual、断言 path/op/expected/actual/state、
//! expected digest 不符/断言失败的 first_diff 定位），--changed 按 covers/输入文件依赖只重跑受影响样例（无 covers 显式 unknown 并重跑）；
//! 报告/套件可保存、可复核、可列出；regression-deliverable 交付门（无 suite / 0 case / 不可执行 / 版本不符 → deliverable=false + reason/fix）。
//!
//! 纪律：不执行任意脚本/表达式；只允许只读既有 op 白名单；只读运行不写数据根（写只发生 temp 或显式 save）；
//! 无假通过：缺输入/坏引用/超时/摘要不符/断言失败都记 fail 并给出 path；suite_digest/report_digest 可复算。

use crate::canonical::{canonical_bytes, digest_value, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

pub const SUITE_SCHEMA_NAME: &str = "nf-regression-suite";
pub const REPORT_SCHEMA_NAME: &str = "nf-regression-report";
pub const SUITE_DIR: &str = "regression-suites";
pub const REPORT_DIR: &str = "regression-reports";

/// 允许在 case.input.op 中调用的既有 op（只读/仅写系统临时目录；不提供任意执行面）。
pub const CHILD_OPS: &[&str] = &[
    "form-sample-verify",
    "form-sample-export",
    "form-sample-show",
    "form-sample-list",
    "form-sample-validate",
    "form-template-show",
    "form-template-list",
    "form-template-validate",
    "rebuild-verify",
    "rebuild-report-show",
    "rebuild-report-verify",
    "order-can-build",
    "impact-analyze",
    "canonical",
];

pub const ASSERTION_OPS: &[&str] = &[
    "eq", "ne", "contains", "exists", "not_exists", "gt", "gte", "lt", "lte", "in",
];

fn fix_of(code: &str) -> String {
    crate::error::registry().get(code).map(|m| m.fix.clone()).unwrap_or_default()
}

fn err(code: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg).with_fix(fix_of(code)).at("$")
}

fn err_at(code: &str, path: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg).with_fix(fix_of(code)).at(path)
}

fn push_issue(issues: &mut Vec<Value>, code: &str, path: &str, msg: impl Into<String>, fix: &str) {
    issues.push(json!({"code": code, "path": path, "message": msg.into(), "fix": fix}));
}

pub fn now_iso() -> String {
    crate::environment::now_iso()
}

fn valid_hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b >= b'a' && b <= b'f'))
}

fn valid_suite_id(s: &str) -> bool {
    if s.len() < 4 || s.len() > 64 || !s.starts_with("rs_") {
        return false;
    }
    s.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_' || b == b'-')
}

fn valid_report_id(s: &str) -> bool {
    if s.len() != 19 || !s.starts_with("rr_") {
        return false;
    }
    s[3..].bytes().all(|b| b.is_ascii_hexdigit())
}

fn read_json_file(path: &Path) -> Option<Value> {
    let bytes = fs::read(path).ok()?;
    serde_json::from_slice::<Value>(&bytes).ok()
}

fn require_root(req: &Value) -> Result<PathBuf, CoreError> {
    match req.get("root").and_then(Value::as_str) {
        Some(s) if !s.trim().is_empty() => Ok(PathBuf::from(s.replace('\\', "/"))),
        _ => Err(err_at("NF-REG-001", "$.root", "缺 root（数据根路径，非空 string）")),
    }
}

fn suite_core_digest(suite: &Value) -> String {
    let mut v = suite.clone();
    if let Some(o) = v.as_object_mut() {
        o.remove("suite_digest");
    }
    digest_value(&v).unwrap_or_default()
}

fn input_digest_of(input: &Value) -> String {
    digest_value(input).unwrap_or_default()
}

// ---------------------------------------------------------------- JSON path (subset)

#[derive(Debug, Clone, PartialEq)]
enum PathSeg {
    Key(String),
    Index(usize),
}

fn parse_path(path: &str) -> Result<Vec<PathSeg>, String> {
    let b = path.as_bytes();
    if b.is_empty() || b[0] != b'$' {
        return Err("path 必须以 $ 开头".to_string());
    }
    let mut i = 1usize;
    let mut out: Vec<PathSeg> = Vec::new();
    while i < b.len() {
        match b[i] {
            b'.' => {
                i += 1;
                let start = i;
                while i < b.len() && (b[i].is_ascii_alphanumeric() || b[i] == b'_' || b[i] == b'-') {
                    i += 1;
                }
                if i == start {
                    return Err(format!("$ 后缺字段名（位置 {i}）"));
                }
                out.push(PathSeg::Key(path[start..i].to_string()));
            }
            b'[' => {
                i += 1;
                let start = i;
                while i < b.len() && b[i].is_ascii_digit() {
                    i += 1;
                }
                if i == start || i >= b.len() || b[i] != b']' {
                    return Err(format!("[ 后需要非负整数索引（位置 {i}）"));
                }
                let idx: usize = path[start..i].parse().map_err(|_| "索引非法".to_string())?;
                i += 1;
                out.push(PathSeg::Index(idx));
            }
            _ => return Err(format!("非法字符（位置 {i}）；只支持 $.key 与 [index]")),
        }
    }
    Ok(out)
}

fn get_path<'a>(root: &'a Value, path: &str) -> Option<&'a Value> {
    let segs = parse_path(path).ok()?;
    let mut cur = root;
    for seg in segs {
        match seg {
            PathSeg::Key(k) => cur = cur.as_object()?.get(&k)?,
            PathSeg::Index(i) => cur = cur.as_array()?.get(i)?,
        }
    }
    Some(cur)
}

fn cmp_vals(a: &Value, b: &Value) -> Option<std::cmp::Ordering> {
    if let (Some(x), Some(y)) = (a.as_f64(), b.as_f64()) {
        return x.partial_cmp(&y);
    }
    if let (Some(x), Some(y)) = (a.as_str(), b.as_str()) {
        return Some(x.cmp(y));
    }
    None
}

fn eval_assertion(a: &Value, result: &Value) -> Value {
    let path = a.get("path").and_then(Value::as_str).unwrap_or("$");
    let op = a.get("op").and_then(Value::as_str).unwrap_or("eq");
    let expected = a.get("value").cloned().unwrap_or(Value::Null);
    let actual_opt = get_path(result, path);
    let actual = actual_opt.cloned().unwrap_or(Value::Null);
    let pass = match op {
        "exists" => actual_opt.is_some(),
        "not_exists" => actual_opt.is_none(),
        "eq" => actual_opt.is_some() && actual == expected,
        "ne" => actual_opt.is_some() && actual != expected,
        "contains" => match (&actual, &expected) {
            (Value::String(s), Value::String(t)) => s.contains(t.as_str()),
            (Value::Array(arr), v) => arr.iter().any(|x| x == v),
            _ => false,
        },
        "gt" | "gte" | "lt" | "lte" => match cmp_vals(&actual, &expected) {
            Some(ord) => match op {
                "gt" => ord == std::cmp::Ordering::Greater,
                "gte" => ord != std::cmp::Ordering::Less,
                "lt" => ord == std::cmp::Ordering::Less,
                "lte" => ord != std::cmp::Ordering::Greater,
                _ => false,
            },
            None => false,
        },
        "in" => expected.as_array().map(|arr| arr.iter().any(|x| x == &actual)).unwrap_or(false),
        _ => false,
    };
    json!({
        "kind": "assertion", "path": path, "op": op,
        "expected": if op == "exists" { json!(true) } else if op == "not_exists" { json!(false) } else { expected.clone() },
        "actual": if actual_opt.is_some() { actual.clone() } else { Value::Null },
        "present": actual_opt.is_some(),
        "state": if pass { "pass" } else { "fail" },
    })
}

// ---------------------------------------------------------------- first_diff

fn walk_first_diff(e: &Value, a: &Value, path: &str, out: &mut Option<Value>) {
    if out.is_some() {
        return;
    }
    match (e, a) {
        (Value::Object(eo), Value::Object(ao)) => {
            let mut keys: BTreeSet<&String> = eo.keys().collect();
            keys.extend(ao.keys());
            for k in keys {
                let child = format!("{path}.{k}");
                match (eo.get(k), ao.get(k)) {
                    (Some(ev), Some(av)) => walk_first_diff(ev, av, &child, out),
                    (Some(ev), None) => {
                        *out = Some(json!({"path": child, "kind": "missing_in_actual", "expected": ev, "actual": Value::Null,
                            "char_offset": Value::Null, "expected_context": Value::Null, "actual_context": Value::Null}));
                        return;
                    }
                    (None, Some(av)) => {
                        *out = Some(json!({"path": child, "kind": "extra_in_actual", "expected": Value::Null, "actual": av,
                            "char_offset": Value::Null, "expected_context": Value::Null, "actual_context": Value::Null}));
                        return;
                    }
                    _ => {}
                }
                if out.is_some() {
                    return;
                }
            }
        }
        (Value::Array(ea), Value::Array(aa)) => {
            let n = ea.len().max(aa.len());
            for i in 0..n {
                let child = format!("{path}[{i}]");
                match (ea.get(i), aa.get(i)) {
                    (Some(ev), Some(av)) => walk_first_diff(ev, av, &child, out),
                    (Some(ev), None) => {
                        *out = Some(json!({"path": child, "kind": "missing_in_actual", "expected": ev, "actual": Value::Null,
                            "char_offset": Value::Null, "expected_context": Value::Null, "actual_context": Value::Null}));
                        return;
                    }
                    (None, Some(av)) => {
                        *out = Some(json!({"path": child, "kind": "extra_in_actual", "expected": Value::Null, "actual": av,
                            "char_offset": Value::Null, "expected_context": Value::Null, "actual_context": Value::Null}));
                        return;
                    }
                    _ => {}
                }
                if out.is_some() {
                    return;
                }
            }
        }
        _ => {
            if e != a {
                let mut item = json!({"path": path, "kind": "value_diff", "expected": e, "actual": a,
                    "char_offset": Value::Null, "expected_context": Value::Null, "actual_context": Value::Null});
                if let (Some(es), Some(as_)) = (e.as_str(), a.as_str()) {
                    let ec: Vec<char> = es.chars().collect();
                    let ac: Vec<char> = as_.chars().collect();
                    let mut i = 0usize;
                    while i < ec.len() && i < ac.len() && ec[i] == ac[i] {
                        i += 1;
                    }
                    let start = i.saturating_sub(24);
                    let eend = (i + 40).min(ec.len());
                    let aend = (i + 40).min(ac.len());
                    item["char_offset"] = json!(i);
                    let ectx: String = ec[start..eend].iter().collect();
                    let actx: String = ac[start..aend].iter().collect();
                    item["expected_context"] = json!(ectx);
                    item["actual_context"] = json!(actx);
                }
                *out = Some(item);
            }
        }
    }
}

fn first_diff(expected: &Value, actual: &Value) -> Value {
    let mut out: Option<Value> = None;
    if expected != actual {
        walk_first_diff(expected, actual, "$", &mut out);
    }
    out.unwrap_or(Value::Null)
}

fn count_diffs(e: &Value, a: &Value) -> u64 {
    if e == a {
        return 0;
    }
    match (e, a) {
        (Value::Object(eo), Value::Object(ao)) => {
            let mut keys: BTreeSet<&String> = eo.keys().collect();
            keys.extend(ao.keys());
            let mut n = 0u64;
            for k in keys {
                match (eo.get(k), ao.get(k)) {
                    (Some(ev), Some(av)) => n += count_diffs(ev, av),
                    _ => n += 1,
                }
            }
            n
        }
        (Value::Array(ea), Value::Array(aa)) => {
            let mut n = 0u64;
            for i in 0..ea.len().max(aa.len()) {
                match (ea.get(i), aa.get(i)) {
                    (Some(ev), Some(av)) => n += count_diffs(ev, av),
                    _ => n += 1,
                }
            }
            n
        }
        _ => 1,
    }
}

// ---------------------------------------------------------------- suite validation

fn binding_of(suite: &Value) -> (Option<String>, Option<String>, Option<String>, Option<String>) {
    let g = |k: &str| suite.get(k).and_then(Value::as_str).filter(|s| !s.is_empty()).map(str::to_string);
    (g("pack_id"), g("pack_version"), g("recipe_id"), g("recipe_version"))
}

pub fn validate_suite(suite: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    for i in validate(SUITE_SCHEMA_NAME, suite) {
        push_issue(&mut issues, "schema_invalid", &i.path, i.message, "按 app/schema/nf-regression-suite.schema.json 修复 schema 形状");
    }
    let (pack_id, pack_version, recipe_id, recipe_version) = binding_of(suite);
    if pack_id.is_none() && recipe_id.is_none() {
        push_issue(&mut issues, "binding_missing", "$.pack_id",
            "suite 必须绑定 pack_id+pack_version 或 recipe_id+recipe_version（suite/pack 版本绑定）",
            "补 pack_id/pack_version（或 recipe_id/recipe_version）；缺绑定不算可交付");
    }
    if pack_id.is_some() != pack_version.is_some() {
        push_issue(&mut issues, "binding_incomplete", "$.pack_version", "pack_id 与 pack_version 必须同时给出", "同时补 pack_id 与 pack_version");
    }
    if recipe_id.is_some() != recipe_version.is_some() {
        push_issue(&mut issues, "binding_incomplete", "$.recipe_version", "recipe_id 与 recipe_version 必须同时给出", "同时补 recipe_id 与 recipe_version");
    }
    let recorded_digest = suite.get("suite_digest").and_then(Value::as_str).unwrap_or("");
    let computed = suite_core_digest(suite);
    if recorded_digest != computed {
        issues.push(json!({"code": "suite_digest_mismatch", "path": "$.suite_digest",
            "message": format!("suite_digest 与内容复算不一致（被改或未重算）：记录 {recorded_digest}，复算 {computed}"),
            "fix": "改完 suite 任一字段后重算 suite_digest = sha256(canonical(suite 去掉 suite_digest))（nf regression suite validate 会显示当前复算值）",
            "expected": computed, "actual": if recorded_digest.is_empty() { Value::Null } else { json!(recorded_digest) }}));
    }
    let cases = match suite.get("cases").and_then(Value::as_array) {
        Some(a) => a,
        None => return issues,
    };
    if cases.is_empty() {
        push_issue(&mut issues, "empty_cases", "$.cases", "suite 的 cases 为空：0 case 不可执行、不算可交付",
            "至少加入 1 个带输入 digest 与 expected digest/断言的 case");
        return issues;
    }
    let mut seen_ids: BTreeSet<String> = BTreeSet::new();
    for (i, c) in cases.iter().enumerate() {
        let cp = format!("$.cases[{i}]");
        let cid = c.get("id").and_then(Value::as_str).unwrap_or("");
        if !cid.is_empty() && !seen_ids.insert(cid.to_string()) {
            push_issue(&mut issues, "duplicate_case_id", &format!("{cp}.id"), format!("case id 重复：{cid}"), "每个 case id 在 suite 内唯一");
        }
        if let Some(input) = c.get("input") {
            let rec = c.get("input_digest").and_then(Value::as_str).unwrap_or("");
            let comp = input_digest_of(input);
            if rec != comp {
                issues.push(json!({"code": "input_digest_mismatch", "path": format!("{cp}.input_digest"),
                    "message": format!("input_digest 与 input 复算不一致：记录 {rec}，复算 {comp}"),
                    "fix": "input_digest = sha256(canonical(case.input))（修改 input 后重算）", "expected": comp, "actual": rec}));
            }
            let op = input.get("op").and_then(Value::as_str).unwrap_or("");
            if !CHILD_OPS.contains(&op) {
                push_issue(&mut issues, "unknown_op", &format!("{cp}.input.op"),
                    format!("case.input.op 不在允许的既有只读/临时导出 op 白名单：{op:?}"),
                    "只允许 form-sample-verify/export、rebuild-verify、order-can-build、impact-analyze 等既有 op（见 CONTRACT §5.52）");
            }
            if let Some(files) = input.get("files").and_then(Value::as_array) {
                let mut slots: BTreeSet<String> = BTreeSet::new();
                for (j, f) in files.iter().enumerate() {
                    let fp = format!("{cp}.input.files[{j}]");
                    if let Some(slot) = f.get("slot").and_then(Value::as_str) {
                        if !slots.insert(slot.to_string()) {
                            push_issue(&mut issues, "duplicate_input_slot", &format!("{fp}.slot"), format!("input.files slot 重复：{slot}"), "每个输入文件 slot 唯一");
                        }
                    }
                    let p = f.get("path").and_then(Value::as_str).unwrap_or("");
                    if p.trim().is_empty() {
                        push_issue(&mut issues, "input_path_empty", &format!("{fp}.path"), "input.files[].path 为空", "给 base_dir 内的相对路径或绝对路径（必须在 base_dir 内）");
                    }
                    let d = f.get("digest").and_then(Value::as_str).unwrap_or("");
                    if !valid_hex64(d) {
                        push_issue(&mut issues, "input_file_digest_invalid", &format!("{fp}.digest"), "input.files[].digest 不是 64 位小写 sha256", "填输入文件字节的 sha256（64hex）");
                    }
                }
            }
        }
        if let Some(expected) = c.get("expected") {
            let digest_present = expected.get("digest").and_then(Value::as_str).map(|s| !s.is_empty()).unwrap_or(false);
            let assertions = expected.get("assertions").and_then(Value::as_array);
            let non_empty_assertions = assertions.map(|a| !a.is_empty()).unwrap_or(false);
            if !digest_present && !non_empty_assertions {
                push_issue(&mut issues, "expected_weak", &format!("{cp}.expected"),
                    "expected 既没有 digest 也没有非空 assertions：这种 case 没有可判定期望（不能假通过）",
                    "给 expected.digest（结果摘要）或至少一条 expected.assertions[{path,op,value}]");
            }
            if let Some(v) = expected.get("value") {
                if !digest_present {
                    push_issue(&mut issues, "expected_value_needs_digest", &format!("{cp}.expected.value"),
                        "expected.value 必须与 expected.digest 成对给出（digest 才进比较；value 仅用于 first_diff 定位）",
                        "补 expected.digest = sha256(canonical(expected.value))");
                } else if let Some(d) = expected.get("digest").and_then(Value::as_str) {
                    let vd = digest_value(v).unwrap_or_default();
                    if vd != d {
                        issues.push(json!({"code": "expected_value_digest_mismatch", "path": format!("{cp}.expected.digest"),
                            "message": format!("expected.digest 与 expected.value 复算不一致：digest={d}，value 复算={vd}"),
                            "fix": "expected.digest = sha256(canonical(expected.value))，或去掉 expected.value", "expected": vd, "actual": d}));
                    }
                }
            }
            if let Some(path) = expected.get("digest_path").and_then(Value::as_str) {
                if let Err(e) = parse_path(path) {
                    push_issue(&mut issues, "invalid_digest_path", &format!("{cp}.expected.digest_path"), format!("digest_path 非法：{e}"), "用 $.key / [index] 子集指针（根为 child result）");
                }
            }
            if let Some(assertions) = assertions {
                for (k, a) in assertions.iter().enumerate() {
                    let ap = format!("{cp}.expected.assertions[{k}]");
                    let path = a.get("path").and_then(Value::as_str).unwrap_or("");
                    if let Err(e) = parse_path(path) {
                        push_issue(&mut issues, "invalid_assertion_path", &format!("{ap}.path"), format!("断言 path 非法：{e}"), "断言 path 是 child result 上的 $.key / [index] 子集指针");
                    }
                    let op = a.get("op").and_then(Value::as_str).unwrap_or("");
                    if !ASSERTION_OPS.contains(&op) {
                        push_issue(&mut issues, "unknown_assertion_op", &format!("{ap}.op"), format!("断言 op 不在白名单：{op:?}"), "允许 eq/ne/contains/exists/not_exists/gt/gte/lt/lte/in");
                    }
                    if op != "exists" && op != "not_exists" && a.get("value").is_none() {
                        push_issue(&mut issues, "assertion_value_missing", &format!("{ap}.value"), format!("断言 op={op} 需要 value"), "补 value（期望值/数组/字符串/数字）");
                    }
                }
            }
        }
        if let Some(covers) = c.get("covers").and_then(Value::as_array) {
            let mut seen: BTreeSet<String> = BTreeSet::new();
            for (k, cv) in covers.iter().enumerate() {
                let s = cv.as_str().unwrap_or("");
                if s.trim().is_empty() {
                    push_issue(&mut issues, "covers_empty_item", &format!("{cp}.covers[{k}]"), "covers[] 不允许空字符串", "删除空项或填 asset:/module:/recipe:/core: 等覆盖标");
                } else if !seen.insert(s.to_string()) {
                    push_issue(&mut issues, "covers_duplicate", &format!("{cp}.covers[{k}]"), format!("covers 重复：{s}"), "去重");
                }
            }
        }
    }
    issues
}

fn ensure_valid_suite(suite: &Value, issues: &[Value]) -> Result<(), CoreError> {
    let _ = suite;
    if issues.is_empty() {
        return Ok(());
    }
    if issues.iter().all(|i| i.get("code").and_then(Value::as_str) == Some("empty_cases")) {
        let first = &issues[0];
        return Err(err_at("NF-REG-004", first["path"].as_str().unwrap_or("$.cases"), "suite 无 case：0 case 不可执行、不算可交付"));
    }
    let first = &issues[0];
    Err(err_at("NF-REG-003", first["path"].as_str().unwrap_or("$"),
        format!("suite 校验失败（{} 个 issue）：[{}] {}", issues.len(),
            first["code"].as_str().unwrap_or(""), first["message"].as_str().unwrap_or(""))))
}

// ---------------------------------------------------------------- loading suites / reports

fn load_suite_file(p: &Path, field: &str) -> Result<Value, CoreError> {
    let bytes = fs::read(p).map_err(|e| err_at("NF-REG-002", field, format!("suite 文件不可读：{}（{e}）", p.display())))?;
    let v: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-REG-002", field, format!("suite 文件不是合法 JSON：{}（{e}）", p.display())))?;
    if !v.is_object() {
        return Err(err_at("NF-REG-002", field, format!("suite 文件必须是 JSON object：{}", p.display())));
    }
    Ok(v)
}

/// 从请求取 suite：suite 对象 / suite_path / suite_id（root/<SUITE_DIR>/<id>.json）。返回 (suite, source_kind, file_dir)。
fn suite_from_req(req: &Value, root: &Path) -> Result<(Value, &'static str, Option<PathBuf>), CoreError> {
    if let Some(v) = req.get("suite").filter(|v| v.is_object()) {
        return Ok((v.clone(), "inline", None));
    }
    if let Some(p) = req.get("suite_path").or_else(|| req.get("path")).and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
        let pb = PathBuf::from(p);
        let v = load_suite_file(&pb, "$.suite_path")?;
        let dir = pb.parent().map(|d| d.to_path_buf());
        return Ok((v, "file", dir));
    }
    let id_opt = req.get("suite_id").and_then(Value::as_str).or_else(|| req.get("id").and_then(Value::as_str));
    if let Some(id) = id_opt.filter(|s| !s.is_empty()) {
        if !valid_suite_id(id) {
            return Err(err_at("NF-REG-001", "$.suite_id", format!("suite id 非法（须 rs_ 开头小写字母/数字/_-，4..64）：{id:?}")));
        }
        let p = root.join(SUITE_DIR).join(format!("{id}.json"));
        if !p.is_file() {
            return Err(err_at("NF-REG-002", "$.suite_id", format!("suite 不存在：{id}（{}）", p.display())));
        }
        let v = load_suite_file(&p, "$.suite_id")?;
        return Ok((v, "root", None));
    }
    Err(err_at("NF-REG-001", "$.suite", "缺少 suite 对象 / suite_id / suite_path"))
}

fn report_from_req(req: &Value, root: Option<&Path>) -> Result<Value, CoreError> {
    if let Some(v) = req.get("report").filter(|v| v.is_object()) {
        return Ok(v.clone());
    }
    if let Some(p) = req.get("report_path").or_else(|| req.get("path")).and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
        let bytes = fs::read(p).map_err(|e| err_at("NF-REG-012", "$.report_path", format!("报告文件不可读：{p}（{e}）")))?;
        let v: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-REG-012", "$.report_path", format!("报告文件不是合法 JSON：{p}（{e}）")))?;
        if !v.is_object() {
            return Err(err_at("NF-REG-012", "$.report_path", "报告必须是 JSON object"));
        }
        return Ok(v);
    }
    if let Some(id) = req.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()) {
        if !valid_report_id(id) {
            return Err(err_at("NF-REG-001", "$.id", format!("report id 非法（rr_+16hex）：{id:?}")));
        }
        let root = root.ok_or_else(|| err_at("NF-REG-001", "$.root", "用 report id 需要 root"))?;
        let p = root.join(REPORT_DIR).join(format!("{id}.json"));
        let bytes = fs::read(&p).map_err(|e| err_at("NF-REG-012", "$.id", format!("报告不存在或不可读：{id}（{}；{e}）", p.display())))?;
        let v: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-REG-012", "$.id", format!("报告文件不是合法 JSON：{}（{e}）", p.display())))?;
        return Ok(v);
    }
    Err(err_at("NF-REG-001", "$.report", "缺少 report 对象 / report_path / id"))
}

fn report_core_digest(report: &Value) -> String {
    let mut body = report.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("report_digest");
        o.remove("id");
        o.remove("created_at");
        o.remove("metrics");
    }
    digest_value(&body).unwrap_or_default()
}

fn summary_from_cases(cases: &[Value]) -> Value {
    let total = cases.len();
    let mut passed = 0usize;
    let mut failed = 0usize;
    let mut skipped = 0usize;
    let mut errors = 0usize;
    let mut assertions_total = 0usize;
    let mut assertions_failed = 0usize;
    for c in cases {
        match c.get("status").and_then(Value::as_str) {
            Some("pass") => passed += 1,
            Some("fail") => failed += 1,
            Some("skipped") => skipped += 1,
            Some("error") => errors += 1,
            _ => {}
        }
        if let Some(arr) = c.get("assertions").and_then(Value::as_array) {
            assertions_total += arr.len();
            assertions_failed += arr.iter().filter(|a| a.get("state").and_then(Value::as_str) == Some("fail")).count();
        }
    }
    let selected = passed + failed + errors;
    let verdict = if failed > 0 || errors > 0 {
        "failed"
    } else if selected == 0 {
        "empty_selection"
    } else {
        "passed"
    };
    json!({
        "total": total, "selected": selected, "executed": selected,
        "passed": passed, "failed": failed, "skipped": skipped, "errors": errors,
        "assertions_total": assertions_total, "assertions_failed": assertions_failed,
        "verdict": verdict
    })
}

/// 报告完整性复核：schema + report_digest/id 复算 + summary 复算自洽。
pub fn report_integrity_issues(report: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    for i in validate(REPORT_SCHEMA_NAME, report) {
        push_issue(&mut issues, "schema_invalid", &i.path, i.message, "按 app/schema/nf-regression-report.schema.json 修复/重跑生成报告");
    }
    let mut body = report.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("report_digest");
        o.remove("id");
        o.remove("created_at");
        o.remove("metrics");
    }
    let computed = digest_value(&body).unwrap_or_default();
    let recorded = report.get("report_digest").and_then(Value::as_str).unwrap_or("");
    if recorded != computed {
        issues.push(json!({"code": "report_digest_mismatch", "path": "$.report_digest",
            "message": format!("report_digest 与内容复算不一致（被改或未重算）：记录 {recorded}，复算 {computed}"),
            "fix": "不得手改报告；重跑 regression run 或用未改的原报告", "expected": computed, "actual": recorded}));
    }
    let expected_id = format!("rr_{}", &computed[..computed.len().min(16)]);
    let rid = report.get("id").and_then(Value::as_str).unwrap_or("");
    if rid != expected_id {
        issues.push(json!({"code": "report_id_mismatch", "path": "$.id",
            "message": format!("report.id 与 report_digest 派生不一致：记录 {rid}，复算 {expected_id}"),
            "fix": "id = rr_ + report_digest 前 16 位；不得手改", "expected": expected_id, "actual": rid}));
    }
    if let Some(cases) = report.get("cases").and_then(Value::as_array) {
        let want = summary_from_cases(cases);
        if let Some(got) = report.get("summary").and_then(Value::as_object) {
            for k in ["total", "selected", "executed", "passed", "failed", "skipped", "errors",
                      "assertions_total", "assertions_failed", "verdict"] {
                if got.get(k) != want.get(k) {
                    issues.push(json!({"code": "summary_mismatch", "path": format!("$.summary.{k}"),
                        "message": format!("summary.{k} 与 cases 复算不一致：记录 {:?}，复算 {:?}", got.get(k), want.get(k)),
                        "fix": "summary 必须由 cases 复算；不得手改报告", "expected": want.get(k).cloned().unwrap_or(Value::Null), "actual": got.get(k).cloned().unwrap_or(Value::Null)}));
                }
            }
        } else {
            push_issue(&mut issues, "summary_missing", "$.summary", "报告缺 summary", "重跑生成完整 nf-regression-report/1");
        }
    }
    issues
}

fn verify_report_doc(report: &Value, root: Option<&Path>) -> Value {
    let issues = report_integrity_issues(report);
    let mut body = report.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("report_digest");
        o.remove("id");
        o.remove("created_at");
        o.remove("metrics");
    }
    let recomputed = digest_value(&body).unwrap_or_default();
    let recorded = report.get("report_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let rid = report.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let computed_id = format!("rr_{}", &recomputed[..recomputed.len().min(16)]);
    let (current, stale, suite_found, suite_digest_matches) = match root {
        Some(r) => {
            let sid = report.get("suite_id").and_then(Value::as_str).unwrap_or("");
            if valid_suite_id(sid) {
                let p = r.join(SUITE_DIR).join(format!("{sid}.json"));
                if let Some(s) = read_json_file(&p) {
                    let d = suite_core_digest(&s);
                    let m = report.get("suite_digest").and_then(Value::as_str) == Some(d.as_str());
                    (Some(m), Some(!m), true, m)
                } else {
                    (Some(false), Some(true), false, false)
                }
            } else {
                (Some(false), Some(true), false, false)
            }
        }
        None => (None, None, false, false),
    };
    let valid = issues.is_empty();
    let mut out = json!({
        "schema": "nf-regression-report-verify/1",
        "ok": valid, "valid": valid,
        "report_id": rid, "report_digest": recorded, "recomputed_digest": recomputed,
        "computed_id": computed_id,
        "current": current, "stale": stale,
        "suite_found": suite_found, "suite_digest_matches": suite_digest_matches,
        "issues": issues,
    });
    let vd = digest_value(&out).unwrap_or_default();
    out["verify_digest"] = json!(vd);
    out
}

// ---------------------------------------------------------------- selection (--changed)

fn strip_cover_kind(s: &str) -> (&str, &str) {
    match s.split_once(':') {
        Some((k, rest)) if !k.is_empty() && !k.contains('/') && !k.contains('\\') => (k, rest),
        _ => ("", s),
    }
}

fn norm_pathish(s: &str) -> String {
    let mut t = s.replace('\\', "/");
    while t.starts_with("./") {
        t = t[2..].to_string();
    }
    t.to_lowercase()
}

fn token_matches(cover: &str, changed: &str) -> bool {
    if cover == changed {
        return true;
    }
    let (ck, cr) = strip_cover_kind(cover.trim());
    let (hk, hr) = strip_cover_kind(changed.trim());
    if cr == hr && (ck == hk || ck.is_empty() || hk.is_empty()) {
        return true;
    }
    let a = norm_pathish(cr);
    let b = norm_pathish(hr);
    if a.is_empty() || b.is_empty() {
        return false;
    }
    a == b || a.ends_with(&format!("/{b}")) || b.ends_with(&format!("/{a}"))
        || a.starts_with(&format!("{b}/")) || b.starts_with(&format!("{a}/"))
}

fn case_selected(case: &Value, changed: &[String]) -> (bool, String, Vec<String>) {
    let mut matched: Vec<String> = Vec::new();
    let mut tokens: Vec<String> = Vec::new();
    if let Some(covers) = case.get("covers").and_then(Value::as_array) {
        for c in covers {
            if let Some(s) = c.as_str() {
                if !s.trim().is_empty() {
                    tokens.push(s.trim().to_string());
                }
            }
        }
    }
    let explicit_covers = tokens.len();
    if let Some(files) = case.pointer("/input/files").and_then(Value::as_array) {
        for f in files {
            if let Some(p) = f.get("path").and_then(Value::as_str) {
                if !p.is_empty() {
                    tokens.push(p.to_string());
                }
            }
        }
    }
    let has_deps = tokens.len() > explicit_covers;
    for t in &tokens {
        for ch in changed {
            if token_matches(t, ch) && !matched.contains(t) {
                matched.push(t.clone());
            }
        }
    }
    if !matched.is_empty() {
        return (true, "changed_match".to_string(), matched);
    }
    if explicit_covers == 0 && !has_deps {
        // 无 covers 且无输入文件依赖：无法判定是否受影响 → fail-safe 重跑并显式标 unknown，不静默漏跑
        return (true, "no_covers_rerun".to_string(), vec![]);
    }
    (false, "unaffected".to_string(), vec![])
}

// ---------------------------------------------------------------- run helpers

fn subst_templates(v: &Value, root: &str, base: &str, tmp: &str) -> Value {
    match v {
        Value::String(s) => Value::String(s.replace("${root}", root).replace("${base}", base).replace("${tmp}", tmp)),
        Value::Array(a) => Value::Array(a.iter().map(|x| subst_templates(x, root, base, tmp)).collect()),
        Value::Object(o) => {
            let mut m = serde_json::Map::new();
            for (k, val) in o {
                m.insert(k.clone(), subst_templates(val, root, base, tmp));
            }
            Value::Object(m)
        }
        _ => v.clone(),
    }
}

/// 检查 case.input.files（相对 base_dir 解析；必须在 base_dir 内、存在、可读、digest 相符）。issues 的 path 相对 case。
fn check_input_files(case: &Value, base_canon: &Path) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    let files = match case.pointer("/input/files").and_then(Value::as_array) {
        Some(a) => a,
        None => return issues,
    };
    for (j, f) in files.iter().enumerate() {
        let rel = f.get("path").and_then(Value::as_str).unwrap_or("");
        let declared = f.get("digest").and_then(Value::as_str).unwrap_or("");
        let field = format!("$.input.files[{j}]");
        let raw = Path::new(rel);
        let cand = if raw.is_absolute() { raw.to_path_buf() } else { base_canon.join(raw) };
        match fs::canonicalize(&cand) {
            Err(e) => issues.push(json!({"code": "input_missing", "path": format!("{field}.path"),
                "message": format!("输入文件缺失或不可达：{rel}（base={}；{e}）", base_canon.display()),
                "fix": "补输入文件或把 path 指向 base_dir 内真实存在的文件；并重算 input.files[].digest", "expected": declared, "actual": Value::Null})),
            Ok(canon) => {
                if !canon.starts_with(base_canon) {
                    issues.push(json!({"code": "input_outside_base", "path": format!("{field}.path"),
                        "message": format!("输入文件逃出 base_dir（拒绝读取）：{rel} → {}", canon.display()),
                        "fix": "输入文件必须在 suite 的 base_dir 之内（相对路径或绝对路径 canonical 后都必须在前缀内）", "expected": Value::Null, "actual": Value::Null}));
                    continue;
                }
                match fs::read(&canon) {
                    Err(e) => issues.push(json!({"code": "input_unreadable", "path": format!("{field}.path"),
                        "message": format!("输入文件不可读：{rel}（{e}）"), "fix": "检查文件权限/路径后重跑", "expected": declared, "actual": Value::Null})),
                    Ok(bytes) => {
                        let actual = sha256_hex(&bytes);
                        if actual != declared {
                            issues.push(json!({"code": "input_digest_mismatch", "path": format!("{field}.digest"),
                                "message": format!("输入文件摘要不符（文件被改/期望过期）：{rel} 记录 {declared}，实际 {actual}（{} 字节）", bytes.len()),
                                "fix": "若输入是刻意更新：基于新输入重跑并更新 suite 的 input.files[].digest/input_digest/expected；否则修回输入文件",
                                "expected": declared, "actual": actual}));
                        }
                    }
                }
            }
        }
    }
    issues
}

fn result_issues(result: &Value) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    if let Some(arr) = result.get("issues").and_then(Value::as_array) {
        for it in arr.iter().take(100) {
            if it.is_object() {
                let mut m = it.clone();
                if m.get("fix").is_none() {
                    m["fix"] = json!("");
                }
                if m.get("code").is_none() {
                    m["code"] = json!("child_issue");
                }
                if m.get("path").is_none() {
                    m["path"] = json!("$");
                }
                if m.get("message").is_none() {
                    m["message"] = json!("");
                }
                out.push(m);
            } else {
                out.push(json!({"code": "child_issue", "path": "$", "message": it.to_string(), "fix": ""}));
            }
        }
    }
    out
}

pub fn regression_run_op(req: &Value) -> OpOutcome {
    let root_pb = require_root(req)?;
    if !root_pb.is_dir() {
        return Err(err_at("NF-REG-001", "$.root", format!("root 不存在或不是目录：{}", root_pb.display())));
    }
    let root_str = root_pb.to_string_lossy().replace('\\', "/");
    let (suite, source_kind, file_dir) = suite_from_req(req, &root_pb)?;
    let sissues = validate_suite(&suite);
    ensure_valid_suite(&suite, &sissues)?;

    let base_raw = match req.get("base_dir").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
        Some(s) => s.replace('\\', "/"),
        None => match &file_dir {
            Some(d) => d.to_string_lossy().replace('\\', "/"),
            None => root_str.clone(),
        },
    };
    let base_canon = fs::canonicalize(&base_raw).map_err(|e| err_at("NF-REG-001", "$.base_dir", format!("base_dir 不存在或不可用：{base_raw}（{e}）")))?;
    if !base_canon.is_dir() {
        return Err(err_at("NF-REG-001", "$.base_dir", format!("base_dir 不是目录：{base_raw}")));
    }
    let base_str = base_canon.to_string_lossy().replace('\\', "/");

    let changed: Vec<String> = match req.get("changed") {
        None | Some(Value::Null) => Vec::new(),
        Some(Value::Array(a)) => {
            let mut out: Vec<String> = Vec::new();
            for x in a {
                match x.as_str() {
                    Some(s) if !s.trim().is_empty() => out.push(s.trim().to_string()),
                    _ => return Err(err_at("NF-REG-001", "$.changed", "changed 必须是非空字符串数组（asset:/module:/路径）")),
                }
            }
            out
        }
        _ => return Err(err_at("NF-REG-001", "$.changed", "changed 必须是字符串数组")),
    };
    let case_filter: Vec<String> = match req.get("case_ids") {
        None | Some(Value::Null) => Vec::new(),
        Some(Value::Array(a)) => {
            let mut out: Vec<String> = Vec::new();
            for x in a {
                match x.as_str() {
                    Some(s) if !s.trim().is_empty() => out.push(s.to_string()),
                    _ => return Err(err_at("NF-REG-001", "$.case_ids", "case_ids 必须是字符串数组")),
                }
            }
            out
        }
        _ => return Err(err_at("NF-REG-001", "$.case_ids", "case_ids 必须是字符串数组")),
    };
    let timeout_ms: Option<u64> = match req.get("timeout_ms") {
        None | Some(Value::Null) => None,
        Some(v) => match v.as_u64() {
            Some(n) if n >= 1 => Some(n),
            _ => return Err(err_at("NF-REG-001", "$.timeout_ms", "timeout_ms 必须是 >=1 的整数（毫秒，每 case 墙钟上限）")),
        },
    };
    let at = req.get("at").and_then(Value::as_str).filter(|s| !s.trim().is_empty()).map(str::to_string).unwrap_or_else(now_iso);

    let suite_digest = suite_core_digest(&suite);
    let suite_id = suite.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let suite_version = suite.get("version").and_then(Value::as_str).unwrap_or("").to_string();
    let cases = suite.get("cases").and_then(Value::as_array).cloned().unwrap_or_default();

    // 1) selection
    let mut warnings: Vec<Value> = Vec::new();
    let mut selected_flags: Vec<bool> = Vec::new();
    let mut selection_cases: Vec<Value> = Vec::new();
    for (i, c) in cases.iter().enumerate() {
        let cid = c.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        let (mut sel, mut reason, matched) = if changed.is_empty() {
            (true, "all".to_string(), Vec::<String>::new())
        } else {
            case_selected(c, &changed)
        };
        if !case_filter.is_empty() && !case_filter.contains(&cid) {
            sel = false;
            reason = "filtered_by_case_ids".to_string();
        }
        if sel && reason == "no_covers_rerun" {
            warnings.push(json!({"code": "uncovered_case_rerun", "case_id": cid, "path": format!("$.cases[{i}].covers"),
                "message": format!("case {cid} 没有 covers 也没有输入文件依赖：--changed 下无法判断是否受影响，已按 fail-safe 重跑（不是静默通过）；建议补 covers[]")}));
        }
        selection_cases.push(json!({"case_id": cid, "selected": sel, "reason": reason, "matched": matched}));
        selected_flags.push(sel);
    }
    let affected: Vec<String> = selection_cases.iter().filter(|r| r["selected"].as_bool() == Some(true))
        .filter_map(|r| r["case_id"].as_str().map(str::to_string)).collect();
    let unaffected: Vec<String> = selection_cases.iter().filter(|r| r["selected"].as_bool() == Some(false))
        .filter_map(|r| r["case_id"].as_str().map(str::to_string)).collect();
    let unknown: Vec<String> = selection_cases.iter().filter(|r| r["reason"].as_str() == Some("no_covers_rerun"))
        .filter_map(|r| r["case_id"].as_str().map(str::to_string)).collect();
    if !changed.is_empty() && affected.is_empty() {
        warnings.push(json!({"code": "no_affected_cases", "path": "$.changed", "message": "changed 未匹配任何 case 的 covers/输入文件依赖；全部 case 未选中（不重跑）"}));
    }
    let matched_changed: Vec<String> = {
        let mut set: BTreeSet<String> = BTreeSet::new();
        for sc in &selection_cases {
            if let Some(a) = sc.get("matched").and_then(Value::as_array) {
                for x in a {
                    if let Some(s) = x.as_str() {
                        set.insert(s.to_string());
                    }
                }
            }
        }
        set.into_iter().collect()
    };

    // 2) run selected cases (in suite order)
    let run_start = Instant::now();
    let mut case_results: Vec<Value> = Vec::new();
    let mut metrics_cases: Vec<Value> = Vec::new();
    for (i, c) in cases.iter().enumerate() {
        let cid = c.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        let kind = c.get("kind").and_then(Value::as_str).unwrap_or("").to_string();
        let expected = c.get("expected").cloned().unwrap_or_else(|| json!({}));
        let sel = selection_cases[i].clone();
        if !selected_flags[i] {
            let skip_reason = sel["reason"].as_str().unwrap_or("unaffected").to_string();
            case_results.push(json!({
                "case_id": cid, "kind": kind, "status": "skipped",
                "skip_reason": skip_reason,
                "selection": sel,
                "expected": expected,
                "actual": Value::Null,
                "assertions": [],
                "issues": [],
                "diff": Value::Null,
                "first_diff": Value::Null,
            }));
            continue;
        }
        let file_issues = check_input_files(c, &base_canon);
        if !file_issues.is_empty() {
            let first = file_issues[0].clone();
            case_results.push(json!({
                "case_id": cid, "kind": kind, "status": "fail",
                "selection": sel,
                "expected": expected,
                "actual": {"exit": Value::Null, "digest": Value::Null,
                           "digest_path": expected.get("digest_path").and_then(Value::as_str).unwrap_or("$"),
                           "error": Value::Null, "executed": false},
                "assertions": [],
                "issues": file_issues,
                "diff": {"kind": "input", "path": first["path"], "expected": first["expected"], "actual": first["actual"],
                         "message": first["message"], "first_diff": Value::Null},
                "first_diff": Value::Null,
            }));
            metrics_cases.push(json!({"case_id": cid, "elapsed_ms": 0}));
            continue;
        }
        let input = c.get("input").cloned().unwrap_or_else(|| json!({}));
        let op = input.get("op").and_then(Value::as_str).unwrap_or("").to_string();
        let args = input.get("args").cloned().unwrap_or_else(|| json!({}));
        let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
        let tmp_pb = std::env::temp_dir().join(format!("nf-regression-{}-{}-{}", std::process::id(), i, nanos));
        let _ = fs::remove_dir_all(&tmp_pb);
        let _ = fs::create_dir_all(&tmp_pb);
        let tmp_str = tmp_pb.to_string_lossy().replace('\\', "/");
        let child_req = subst_templates(&args, &root_str, &base_str, &tmp_str);
        let t0 = Instant::now();
        let env = crate::ops::dispatch(&op, &child_req);
        let elapsed_ms = t0.elapsed().as_millis() as u64;
        let result = env.result.clone().unwrap_or(Value::Null);
        let digest_path = expected.get("digest_path").and_then(Value::as_str).unwrap_or("$").to_string();
        let actual_opt = get_path(&result, &digest_path);
        let actual_digest: Option<String> = actual_opt.and_then(|v| digest_value(v).ok());
        let mut checks: Vec<Value> = Vec::new();
        let mut issues: Vec<Value> = Vec::new();
        let exp_exit = expected.get("exit").and_then(Value::as_i64).unwrap_or(0);
        checks.push(json!({"kind": "exit", "path": "$.expected.exit", "op": "eq",
            "expected": exp_exit, "actual": env.exit, "state": if exp_exit == env.exit as i64 { "pass" } else { "fail" }}));
        if let Some(ed) = expected.get("digest").and_then(Value::as_str) {
            let pass = actual_digest.as_deref() == Some(ed);
            checks.push(json!({"kind": "digest", "path": "$.expected.digest", "digest_path": digest_path, "op": "eq",
                "expected": ed, "actual": actual_digest, "state": if pass { "pass" } else { "fail" }}));
            if actual_digest.is_none() {
                issues.push(json!({"code": "digest_path_missing", "path": "$.expected.digest_path",
                    "message": format!("child result 中找不到 digest_path={digest_path}（实际结果无该路径）"),
                    "fix": "检查 expected.digest_path 是否指向 child op 返回 result 的真实字段（根为 result）", "expected": ed, "actual": Value::Null}));
            }
        }
        if let Some(asserts) = expected.get("assertions").and_then(Value::as_array) {
            for k in 0..asserts.len() {
                let mut row = eval_assertion(&asserts[k], &result);
                if let Some(obj) = row.as_object_mut() {
                    obj.insert("index".to_string(), json!(k));
                }
                checks.push(row);
            }
        }
        if let Some(t) = timeout_ms {
            if elapsed_ms > t {
                checks.push(json!({"kind": "timeout", "path": "$.timeout_ms", "op": "lte",
                    "expected": t, "actual": elapsed_ms, "state": "fail"}));
                issues.push(json!({"code": "case_timeout", "path": "$.timeout_ms",
                    "message": format!("case {cid} 墙钟耗时 {elapsed_ms}ms 超过 timeout_ms={t}（事后判定；已完成的输出不得当作通过）"),
                    "fix": "增大 timeout_ms 或在 case.input 缩小工作量/换样例；或检查被调 op 是否退化", "expected": t, "actual": elapsed_ms}));
            }
        }
        if let Some(e) = env.error.clone() {
            let p = e.get("path").and_then(Value::as_str).unwrap_or("$.error").to_string();
            issues.push(json!({"code": e.get("code").cloned().unwrap_or(json!("child_error")), "path": p,
                "message": e.get("message").cloned().unwrap_or(json!("child op 返回错误")),
                "fix": e.get("fix").cloned().unwrap_or(json!("")), "source": "child_error"}));
        }
        if env.exit != 0 && env.error.is_none() {
            issues.push(json!({"code": "child_nonzero_exit", "path": "$.exit",
                "message": format!("child op {op} 返回非零 exit={}（无 error 对象）", env.exit), "fix": "见 child result/issues"}));
        }
        for it in result_issues(&result) {
            issues.push(it);
        }
        let mut diff = Value::Null;
        let mut top_first_diff = Value::Null;
        for chk in &checks {
            if chk.get("state").and_then(Value::as_str) != Some("fail") {
                continue;
            }
            match chk.get("kind").and_then(Value::as_str).unwrap_or("") {
                "exit" => {
                    diff = json!({"kind": "exit", "path": "$.expected.exit", "expected": chk["expected"], "actual": chk["actual"],
                        "message": format!("child op {op} 返回 exit={}，期望 exit={}（看 issues 的 child error/结果）", chk["actual"], chk["expected"])});
                }
                "digest" => {
                    let (fd, diff_count) = match expected.get("value") {
                        Some(ev) => {
                            let actual_val = actual_opt.cloned().unwrap_or(Value::Null);
                            (first_diff(ev, &actual_val), count_diffs(ev, &actual_val))
                        }
                        None => (Value::Null, 0u64),
                    };
                    if !fd.is_null() {
                        top_first_diff = fd.clone();
                    }
                    diff = json!({"kind": "digest", "path": "$.expected.digest", "digest_path": digest_path,
                        "expected": chk["expected"], "actual": chk["actual"], "resolved": actual_opt.is_some(),
                        "first_diff": fd, "diff_count": diff_count,
                        "message": if actual_opt.is_some() {
                            format!("结果摘要不符：expected={} actual={}（digest_path={digest_path}）。{}", chk["expected"], chk["actual"],
                                if fd.is_null() { "未声明 expected.value，无法逐字段定位；看 issues/assertions（在 suite 补 expected.value 可获得 first_diff）".to_string() }
                                else { format!("first_diff 在 {}（{diff_count} 处差异）", top_first_diff["path"].as_str().unwrap_or("$")) })
                        } else { format!("结果中不存在 digest_path={digest_path}，无法计算 actual digest") }});
                }
                "assertion" => {
                    let op_a = chk["op"].as_str().unwrap_or("");
                    let fd = if matches!(op_a, "eq" | "ne") { first_diff(&chk["expected"], &chk["actual"]) } else { Value::Null };
                    if !fd.is_null() {
                        top_first_diff = fd.clone();
                    }
                    diff = json!({"kind": "assertion", "path": chk["path"], "op": op_a,
                        "expected": chk["expected"], "actual": chk["actual"], "present": chk.get("present").cloned().unwrap_or(json!(false)),
                        "first_diff": fd,
                        "message": format!("断言失败：path={} op={} expected={} actual={}", chk["path"], op_a, chk["expected"], chk["actual"])});
                }
                "timeout" => {
                    diff = json!({"kind": "timeout", "path": "$.timeout_ms", "expected": chk["expected"], "actual": chk["actual"],
                        "message": format!("case 耗时 {}ms 超过 timeout_ms={}", chk["actual"], chk["expected"])});
                }
                _ => {}
            }
            break;
        }
        let any_fail = checks.iter().any(|chk| chk.get("state").and_then(Value::as_str) == Some("fail"));
        let status = if any_fail { "fail" } else { "pass" };
        let actual_obj = json!({
            "exit": env.exit,
            "digest": actual_digest,
            "digest_path": digest_path,
            "value_present": actual_opt.is_some(),
            "error": env.error,
            "executed": true,
        });
        case_results.push(json!({
            "case_id": cid, "kind": kind, "status": status,
            "selection": sel,
            "expected": expected,
            "actual": actual_obj,
            "assertions": checks,
            "issues": issues,
            "diff": diff,
            "first_diff": top_first_diff,
        }));
        metrics_cases.push(json!({"case_id": cid, "elapsed_ms": elapsed_ms}));
        let _ = fs::remove_dir_all(&tmp_pb);
    }

    let summary = summary_from_cases(&case_results);
    let metrics = json!({"elapsed_ms": run_start.elapsed().as_millis() as u64, "cases": metrics_cases});
    let selection = json!({
        "mode": if changed.is_empty() { "all" } else { "changed" },
        "changed": changed,
        "policy": "uncovered_cases_rerun",
        "affected": affected,
        "unaffected": unaffected,
        "unknown": unknown,
        "matched_changed": matched_changed,
        "case_ids_filter": case_filter,
        "cases": selection_cases,
    });
    let (pack_id, pack_version, recipe_id, recipe_version) = binding_of(&suite);
    let mut report = json!({
        "schema": "nf-regression-report/1",
        "id": "",
        "suite_id": suite_id,
        "suite_version": suite_version,
        "suite_digest": suite_digest,
        "suite_source": {"kind": source_kind},
        "pack_id": pack_id,
        "pack_version": pack_version,
        "recipe_id": recipe_id,
        "recipe_version": recipe_version,
        "created_at": at,
        "timeout_ms": timeout_ms,
        "selection": selection,
        "cases": case_results,
        "summary": summary,
        "warnings": warnings,
        "metrics": metrics,
    });
    let body_digest = report_core_digest(&report);
    report["report_digest"] = json!(body_digest);
    report["id"] = json!(format!("rr_{}", &body_digest[..body_digest.len().min(16)]));
    if let Some(i) = validate(REPORT_SCHEMA_NAME, &report).into_iter().next() {
        return Err(err("NF-REG-003", format!("nf-regression-report/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, report))
}

// ---------------------------------------------------------------- ops: suite

pub fn regression_suite_validate_op(req: &Value) -> OpOutcome {
    let suite = match req.get("suite").filter(|v| v.is_object()) {
        Some(v) => v.clone(),
        None => return Err(err_at("NF-REG-001", "$.suite", "缺 suite（nf-regression-suite/1 草稿对象）")),
    };
    let issues = validate_suite(&suite);
    let valid = issues.is_empty();
    let cases = suite.get("cases").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
    let computed = suite_core_digest(&suite);
    let out = json!({
        "schema": "nf-regression-suite-validate/1",
        "valid": valid,
        "issues": issues,
        "suite_id": suite.get("id").cloned().unwrap_or(Value::Null),
        "version": suite.get("version").cloned().unwrap_or(Value::Null),
        "case_count": cases,
        "suite_digest": computed,
        "pack_id": suite.get("pack_id").cloned().unwrap_or(Value::Null),
        "pack_version": suite.get("pack_version").cloned().unwrap_or(Value::Null),
        "recipe_id": suite.get("recipe_id").cloned().unwrap_or(Value::Null),
        "recipe_version": suite.get("recipe_version").cloned().unwrap_or(Value::Null),
    });
    if let Some(i) = validate("nf-regression-suite-validate", &out).into_iter().next() {
        return Err(err("NF-REG-003", format!("nf-regression-suite-validate/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, out))
}

pub fn regression_suite_show_op(req: &Value) -> OpOutcome {
    let root = match req.get("root").and_then(Value::as_str).filter(|s| !s.trim().is_empty()) {
        Some(s) => PathBuf::from(s.replace('\\', "/")),
        None => PathBuf::from("."),
    };
    let (suite, _src, _dir) = suite_from_req(req, &root)?;
    let issues = validate_suite(&suite);
    if !issues.is_empty() {
        let first = &issues[0];
        return Err(err_at("NF-REG-003", first["path"].as_str().unwrap_or("$"),
            format!("suite 校验失败（{} 个 issue）：[{}] {}", issues.len(), first["code"].as_str().unwrap_or(""), first["message"].as_str().unwrap_or(""))));
    }
    Ok((0, suite))
}

pub fn regression_suite_list_op(req: &Value) -> OpOutcome {
    let root = require_root(req)?;
    let dir = root.join(SUITE_DIR);
    let mut rows: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    if dir.is_dir() {
        let mut paths: Vec<PathBuf> = fs::read_dir(&dir).ok().into_iter().flatten().flatten()
            .map(|e| e.path()).filter(|p| p.extension().and_then(|x| x.to_str()) == Some("json")).collect();
        paths.sort();
        for p in paths {
            let rel = format!("{SUITE_DIR}/{}", p.file_name().and_then(|x| x.to_str()).unwrap_or("?"));
            let stem = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
            let suite = match read_json_file(&p) {
                Some(v) if v.is_object() => v,
                _ => {
                    invalid.push(json!({"path": rel, "code": "bad_json", "message": "suite 文件不可读或不是 JSON object"}));
                    continue;
                }
            };
            let issues = validate_suite(&suite);
            let valid = issues.is_empty();
            let name_ok = valid_suite_id(&stem);
            if !name_ok {
                invalid.push(json!({"path": rel, "code": "bad_suite_id", "message": format!("suite 文件名不是合法 suite id：{stem}")}));
            }
            rows.push(json!({
                "id": suite.get("id").cloned().unwrap_or(Value::Null),
                "path": rel,
                "valid": valid && name_ok,
                "issues_count": issues.len(),
                "case_count": suite.get("cases").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0),
                "version": suite.get("version").cloned().unwrap_or(Value::Null),
                "pack_id": suite.get("pack_id").cloned().unwrap_or(Value::Null),
                "pack_version": suite.get("pack_version").cloned().unwrap_or(Value::Null),
                "recipe_id": suite.get("recipe_id").cloned().unwrap_or(Value::Null),
                "recipe_version": suite.get("recipe_version").cloned().unwrap_or(Value::Null),
                "suite_digest": suite.get("suite_digest").cloned().unwrap_or(Value::Null),
                "computed_suite_digest": suite_core_digest(&suite),
            }));
        }
    }
    rows.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    let out = json!({
        "schema": "nf-regression-suite-list/1",
        "root": root.to_string_lossy().replace('\\', "/"),
        "count": rows.len(),
        "suites": rows,
        "invalid": invalid,
    });
    if let Some(i) = validate("nf-regression-suite-list", &out).into_iter().next() {
        return Err(err("NF-REG-003", format!("nf-regression-suite-list/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, out))
}

pub fn regression_suite_save_op(req: &Value) -> OpOutcome {
    let root = require_root(req)?;
    let suite = match req.get("suite").filter(|v| v.is_object()) {
        Some(v) => v.clone(),
        None => return Err(err_at("NF-REG-001", "$.suite", "缺 suite（nf-regression-suite/1 对象）")),
    };
    if !matches!(req.get("confirm"), Some(Value::Bool(true))) {
        return Err(err_at("NF-REG-005", "$.confirm", "保存 suite 被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）"));
    }
    let reason = match req.get("reason").and_then(Value::as_str) {
        Some(s) if !s.trim().is_empty() => s.trim().to_string(),
        _ => return Err(err_at("NF-REG-006", "$.reason", "保存 suite 被拒绝：--reason 为空")),
    };
    let issues = validate_suite(&suite);
    ensure_valid_suite(&suite, &issues)?;
    let at = req.get("at").and_then(Value::as_str).filter(|s| !s.is_empty()).map(str::to_string).unwrap_or_else(now_iso);
    let by = req.get("by").and_then(Value::as_str).map(|s| s.trim()).filter(|s| !s.is_empty()).unwrap_or("local").to_string();
    let id = suite.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let digest = suite_core_digest(&suite);
    let dir = root.join(SUITE_DIR);
    let path = dir.join(format!("{id}.json"));
    let rel = format!("{SUITE_DIR}/{id}.json");
    let make_receipt = |already: bool| -> Result<Value, CoreError> {
        let doc = json!({
            "schema": "nf-regression-suite-save/1", "saved": true, "already": already,
            "suite_id": id, "version": suite.get("version").cloned().unwrap_or(Value::Null),
            "suite_digest": digest, "case_count": suite.get("cases").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0),
            "path": rel, "at": at, "by": by, "reason": reason, "confirm": true, "suite": suite,
        });
        if let Some(i) = validate("nf-regression-suite-save", &doc).into_iter().next() {
            return Err(err("NF-REG-003", format!("nf-regression-suite-save/1 自检失败：{}（path={}）", i.message, i.path)));
        }
        Ok(doc)
    };
    if path.exists() {
        match read_json_file(&path) {
            Some(existing) => {
                if validate_suite(&existing).is_empty() && suite_core_digest(&existing) == digest {
                    return Ok((0, make_receipt(true)?));
                }
                return Err(err_at("NF-REG-007", "$.suite.id", format!("suite {id} 已存在且摘要/内容不同：旧 suite 不可变，不覆盖（换 id 或改版本后另存）")));
            }
            None => return Err(err_at("NF-REG-007", &rel, "已存在的 suite 文件不是合法 JSON；拒绝覆盖旧 suite")),
        }
    }
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err_at("NF-REG-013", "$.root", format!("创建 {SUITE_DIR} 目录失败：{e}")));
    }
    let bytes = match canonical_bytes(&suite) {
        Ok(b) => b,
        Err(e) => return Err(err("NF-REG-013", format!("suite 无法 canonical 序列化：{}", e.message))),
    };
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, &bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err_at("NF-REG-013", "$.root", format!("写临时 suite 文件失败：{e}")));
    }
    if let Err(e) = fs::rename(&tmp, &path) {
        let _ = fs::remove_file(&tmp);
        return Err(err_at("NF-REG-013", "$.root", format!("落盘 suite 失败：{e}")));
    }
    Ok((0, make_receipt(false)?))
}

// ---------------------------------------------------------------- ops: report

pub fn regression_report_show_op(req: &Value) -> OpOutcome {
    let root_s = req.get("root").and_then(Value::as_str).filter(|s| !s.trim().is_empty()).map(str::to_string);
    let root_pb = root_s.as_ref().map(|s| PathBuf::from(s.replace('\\', "/")));
    let report = report_from_req(req, root_pb.as_deref())?;
    let issues = report_integrity_issues(&report);
    if !issues.is_empty() {
        let first = &issues[0];
        return Err(err_at("NF-REG-011", first["path"].as_str().unwrap_or("$"),
            format!("报告校验失败（{} 个 issue）：[{}] {}；被改/不自洽的报告不得冒充有效", issues.len(),
                first["code"].as_str().unwrap_or(""), first["message"].as_str().unwrap_or(""))));
    }
    Ok((0, report))
}

pub fn regression_report_verify_op(req: &Value) -> OpOutcome {
    let root_s = req.get("root").and_then(Value::as_str).filter(|s| !s.trim().is_empty()).map(str::to_string);
    let root_pb = root_s.as_ref().map(|s| PathBuf::from(s.replace('\\', "/")));
    let report = report_from_req(req, root_pb.as_deref())?;
    let out = verify_report_doc(&report, root_pb.as_deref());
    if let Some(i) = validate("nf-regression-report-verify", &out).into_iter().next() {
        return Err(err("NF-REG-011", format!("nf-regression-report-verify/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, out))
}

pub fn regression_report_list_op(req: &Value) -> OpOutcome {
    let root = require_root(req)?;
    let dir = root.join(REPORT_DIR);
    let mut rows: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    if dir.is_dir() {
        let mut paths: Vec<PathBuf> = fs::read_dir(&dir).ok().into_iter().flatten().flatten()
            .map(|e| e.path()).filter(|p| p.extension().and_then(|x| x.to_str()) == Some("json")).collect();
        paths.sort();
        for p in paths {
            let rel = format!("{REPORT_DIR}/{}", p.file_name().and_then(|x| x.to_str()).unwrap_or("?"));
            let stem = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
            let report = match read_json_file(&p) {
                Some(v) if v.is_object() => v,
                _ => {
                    invalid.push(json!({"path": rel, "code": "bad_json", "message": "报告文件不可读或不是 JSON object"}));
                    continue;
                }
            };
            let issues = report_integrity_issues(&report);
            let name_ok = valid_report_id(&stem);
            if !name_ok {
                invalid.push(json!({"path": rel, "code": "bad_report_id", "message": format!("报告文件名不是合法 report id：{stem}")}));
            }
            let sm = report.get("summary").cloned().unwrap_or_else(|| json!({}));
            rows.push(json!({
                "id": report.get("id").cloned().unwrap_or(Value::Null),
                "path": rel,
                "valid": issues.is_empty() && name_ok,
                "issues_count": issues.len(),
                "suite_id": report.get("suite_id").cloned().unwrap_or(Value::Null),
                "suite_digest": report.get("suite_digest").cloned().unwrap_or(Value::Null),
                "verdict": sm.get("verdict").cloned().unwrap_or(Value::Null),
                "passed": sm.get("passed").cloned().unwrap_or(Value::Null),
                "failed": sm.get("failed").cloned().unwrap_or(Value::Null),
                "skipped": sm.get("skipped").cloned().unwrap_or(Value::Null),
                "total": sm.get("total").cloned().unwrap_or(Value::Null),
                "report_digest": report.get("report_digest").cloned().unwrap_or(Value::Null),
                "created_at": report.get("created_at").cloned().unwrap_or(Value::Null),
            }));
        }
    }
    rows.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    let out = json!({
        "schema": "nf-regression-report-list/1",
        "root": root.to_string_lossy().replace('\\', "/"),
        "count": rows.len(),
        "reports": rows,
        "invalid": invalid,
    });
    if let Some(i) = validate("nf-regression-report-list", &out).into_iter().next() {
        return Err(err("NF-REG-011", format!("nf-regression-report-list/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, out))
}

pub fn regression_report_save_op(req: &Value) -> OpOutcome {
    let root = require_root(req)?;
    let report = match req.get("report").filter(|v| v.is_object()) {
        Some(v) => v.clone(),
        None => return Err(err_at("NF-REG-001", "$.report", "缺 report（nf-regression-report/1 对象）")),
    };
    if !matches!(req.get("confirm"), Some(Value::Bool(true))) {
        return Err(err_at("NF-REG-008", "$.confirm", "保存回归报告被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）"));
    }
    let reason = match req.get("reason").and_then(Value::as_str) {
        Some(s) if !s.trim().is_empty() => s.trim().to_string(),
        _ => return Err(err_at("NF-REG-009", "$.reason", "保存回归报告被拒绝：--reason 为空")),
    };
    let issues = report_integrity_issues(&report);
    if !issues.is_empty() {
        let first = &issues[0];
        return Err(err_at("NF-REG-011", first["path"].as_str().unwrap_or("$"),
            format!("保存前复核失败（{} 个 issue）：[{}] {}；被改/不自洽的报告零写入", issues.len(),
                first["code"].as_str().unwrap_or(""), first["message"].as_str().unwrap_or(""))));
    }
    let at = req.get("at").and_then(Value::as_str).filter(|s| !s.is_empty()).map(str::to_string).unwrap_or_else(now_iso);
    let by = req.get("by").and_then(Value::as_str).map(|s| s.trim()).filter(|s| !s.is_empty()).unwrap_or("local").to_string();
    let id = report.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let digest = report.get("report_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let dir = root.join(REPORT_DIR);
    let path = dir.join(format!("{id}.json"));
    let rel = format!("{REPORT_DIR}/{id}.json");
    let sm = report.get("summary").cloned().unwrap_or_else(|| json!({}));
    let make_receipt = |already: bool| -> Result<Value, CoreError> {
        let doc = json!({
            "schema": "nf-regression-report-save/1", "saved": true, "already": already,
            "report_id": id, "report_digest": digest, "suite_id": report.get("suite_id").cloned().unwrap_or(Value::Null),
            "suite_digest": report.get("suite_digest").cloned().unwrap_or(Value::Null),
            "verdict": sm.get("verdict").cloned().unwrap_or(Value::Null),
            "passed": sm.get("passed").cloned().unwrap_or(Value::Null),
            "failed": sm.get("failed").cloned().unwrap_or(Value::Null),
            "path": rel, "at": at, "by": by, "reason": reason, "confirm": true, "report": report,
        });
        if let Some(i) = validate("nf-regression-report-save", &doc).into_iter().next() {
            return Err(err("NF-REG-011", format!("nf-regression-report-save/1 自检失败：{}（path={}）", i.message, i.path)));
        }
        Ok(doc)
    };
    if path.exists() {
        match read_json_file(&path) {
            Some(existing) => {
                if report_integrity_issues(&existing).is_empty() && existing.get("report_digest").and_then(Value::as_str) == Some(digest.as_str()) {
                    return Ok((0, make_receipt(true)?));
                }
                return Err(err_at("NF-REG-010", "$.report.id", format!("report {id} 已存在且摘要/内容不同：旧报告不可变，不覆盖")));
            }
            None => return Err(err_at("NF-REG-010", &rel, "已存在的报告文件不是合法 JSON；拒绝覆盖旧报告")),
        }
    }
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err_at("NF-REG-013", "$.root", format!("创建 {REPORT_DIR} 目录失败：{e}")));
    }
    let bytes = match canonical_bytes(&report) {
        Ok(b) => b,
        Err(e) => return Err(err("NF-REG-013", format!("报告无法 canonical 序列化：{}", e.message))),
    };
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, &bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err_at("NF-REG-013", "$.root", format!("写临时报告文件失败：{e}")));
    }
    if let Err(e) = fs::rename(&tmp, &path) {
        let _ = fs::remove_file(&tmp);
        return Err(err_at("NF-REG-013", "$.root", format!("落盘报告失败：{e}")));
    }
    Ok((0, make_receipt(false)?))
}

// ---------------------------------------------------------------- deliverable gate

fn installed_pack_version(root: &Path, pack_id: &str) -> Option<(String, &'static str)> {
    if let Some(cat) = read_json_file(&root.join("domain_packs").join("catalog.json")) {
        if let Some(es) = cat.get("entries").and_then(Value::as_array) {
            for e in es {
                if e.get("pack_id").and_then(Value::as_str) == Some(pack_id) {
                    if let Some(v) = e.get("version").and_then(Value::as_str).filter(|s| !s.is_empty()) {
                        return Some((v.to_string(), "catalog"));
                    }
                }
            }
        }
    }
    let dir = root.join("packages").join("installed");
    if let Ok(rd) = fs::read_dir(&dir) {
        let mut paths: Vec<PathBuf> = rd.flatten().map(|e| e.path()).filter(|p| p.extension().and_then(|x| x.to_str()) == Some("json")).collect();
        paths.sort();
        for p in paths {
            if let Some(rec) = read_json_file(&p) {
                if rec.pointer("/package/id").and_then(Value::as_str) == Some(pack_id)
                    && rec.pointer("/installed/state").and_then(Value::as_str) == Some("installed") {
                    if let Some(v) = rec.pointer("/package/version").and_then(Value::as_str).filter(|s| !s.is_empty()) {
                        return Some((v.to_string(), "installed"));
                    }
                }
            }
        }
    }
    None
}

fn installed_recipe_version(root: &Path, recipe_id: &str) -> Option<String> {
    if recipe_id.contains('/') || recipe_id.contains('\\') || recipe_id.contains("..") {
        return None;
    }
    let v = read_json_file(&root.join("recipes").join(format!("{recipe_id}.json")))?;
    v.get("version").and_then(Value::as_str).filter(|s| !s.is_empty()).map(str::to_string)
}

pub fn regression_deliverable_op(req: &Value) -> OpOutcome {
    let root = require_root(req)?;
    if !root.is_dir() {
        return Err(err_at("NF-REG-001", "$.root", format!("root 不存在或不是目录：{}", root.display())));
    }
    let root_canon = fs::canonicalize(&root).unwrap_or_else(|_| root.clone());
    let req_pack = req.get("pack_id").and_then(Value::as_str).filter(|s| !s.trim().is_empty()).map(str::to_string);
    let req_pack_ver = req.get("pack_version").and_then(Value::as_str).filter(|s| !s.trim().is_empty()).map(str::to_string);
    let req_recipe = req.get("recipe_id").and_then(Value::as_str).filter(|s| !s.trim().is_empty()).map(str::to_string);
    let req_recipe_ver = req.get("recipe_version").and_then(Value::as_str).filter(|s| !s.trim().is_empty()).map(str::to_string);
    let req_suite = req.get("suite_id").and_then(Value::as_str).filter(|s| !s.trim().is_empty()).map(str::to_string);
    if req_pack.is_none() && req_recipe.is_none() && req_suite.is_none() {
        return Err(err_at("NF-REG-001", "$.pack_id", "deliverable 需要 pack_id 或 recipe_id 或 suite_id（目标）"));
    }
    let mut suites: Vec<(String, Value)> = Vec::new();
    let dir = root.join(SUITE_DIR);
    if dir.is_dir() {
        let mut paths: Vec<PathBuf> = fs::read_dir(&dir).ok().into_iter().flatten().flatten()
            .map(|e| e.path()).filter(|p| p.extension().and_then(|x| x.to_str()) == Some("json")).collect();
        paths.sort();
        for p in paths {
            if let Some(v) = read_json_file(&p) {
                if v.is_object() {
                    suites.push((format!("{SUITE_DIR}/{}", p.file_name().and_then(|x| x.to_str()).unwrap_or("?")), v));
                }
            }
        }
    }
    let mut reasons: Vec<Value> = Vec::new();
    let mut target_type = "pack".to_string();
    let mut target_id = String::new();
    let mut target_version: Option<String> = None;
    let mut version_source = "none".to_string();
    let mut candidates: Vec<(String, Value)> = Vec::new();
    let mut stale_versions: Vec<(String, String)> = Vec::new();
    if let Some(sid) = &req_suite {
        match suites.iter().find(|(_, s)| s.get("id").and_then(Value::as_str) == Some(sid.as_str())) {
            None => {
                target_type = "suite".to_string();
                target_id = sid.clone();
                reasons.push(json!({"code": "no_suite", "path": "$.suite_id",
                    "message": format!("root 的 {SUITE_DIR}/ 下找不到 suite {sid}"),
                    "fix": "先 nf regression suite save <suite.json> --root <root> --confirm --reason <原因>；或给正确 suite_id"}));
            }
            Some((rel, s)) => {
                let (pid, pv, rid, rv) = binding_of(s);
                if let (Some(pid), Some(pv)) = (pid.clone(), pv.clone()) {
                    target_type = "pack".to_string();
                    target_id = pid;
                    target_version = Some(pv.clone());
                    version_source = "suite_binding".to_string();
                    if let Some((iv, _)) = installed_pack_version(&root, &target_id) {
                        if iv != pv {
                            target_version = Some(iv);
                            version_source = "catalog".to_string();
                        }
                    }
                } else if let (Some(rid), Some(rv)) = (rid.clone(), rv.clone()) {
                    target_type = "recipe".to_string();
                    target_id = rid;
                    target_version = Some(rv.clone());
                    version_source = "suite_binding".to_string();
                    if let Some(iv) = installed_recipe_version(&root, &target_id) {
                        if iv != rv {
                            target_version = Some(iv);
                            version_source = "recipe".to_string();
                        }
                    }
                } else {
                    target_type = "suite".to_string();
                    target_id = sid.clone();
                }
                candidates.push((rel.clone(), s.clone()));
            }
        }
    } else if let Some(pid) = &req_pack {
        target_type = "pack".to_string();
        target_id = pid.clone();
        if let Some(v) = &req_pack_ver {
            target_version = Some(v.clone());
            version_source = "request".to_string();
        } else if let Some((v, src)) = installed_pack_version(&root, pid) {
            target_version = Some(v);
            version_source = src.to_string();
        }
        if target_version.is_none() {
            reasons.push(json!({"code": "target_not_found", "path": "$.pack_version",
                "message": format!("root 未登记已安装 pack {pid} 的版本，且请求未给 pack_version；无法确定 suite/pack 版本绑定"),
                "fix": "先安装该包（V6-17/V6-20）或用 --pack-version 显式给目标版本"}));
        } else {
            for (rel, s) in &suites {
                let (p, pv, _, _) = binding_of(s);
                if p.as_deref() == Some(pid.as_str()) {
                    let ver_ok = pv.as_deref() == target_version.as_deref();
                    if ver_ok {
                        candidates.push((rel.clone(), s.clone()));
                    } else {
                        stale_versions.push((rel.clone(), pv.unwrap_or_default()));
                    }
                }
            }
        }
    } else if let Some(rid) = &req_recipe {
        target_type = "recipe".to_string();
        target_id = rid.clone();
        if let Some(v) = &req_recipe_ver {
            target_version = Some(v.clone());
            version_source = "request".to_string();
        } else if let Some(v) = installed_recipe_version(&root, rid) {
            target_version = Some(v);
            version_source = "recipe".to_string();
        }
        if target_version.is_none() {
            reasons.push(json!({"code": "target_not_found", "path": "$.recipe_version",
                "message": format!("root/recipes 下没有 recipe {rid} 的版本，且请求未给 recipe_version；无法确定 suite/recipe 版本绑定"),
                "fix": "先保存 recipe 到 <root>/recipes/ 或用 --recipe-version 显式给目标版本"}));
        } else {
            for (rel, s) in &suites {
                let (_, _, r, rv) = binding_of(s);
                if r.as_deref() == Some(rid.as_str()) {
                    let ver_ok = rv.as_deref() == target_version.as_deref();
                    if ver_ok {
                        candidates.push((rel.clone(), s.clone()));
                    } else {
                        stale_versions.push((rel.clone(), rv.unwrap_or_default()));
                    }
                }
            }
        }
    }
    if candidates.is_empty() && target_version.is_some() && req_suite.is_none() && !stale_versions.is_empty() {
        let (rel, bv) = &stale_versions[0];
        reasons.push(json!({"code": "version_mismatch", "path": if target_type == "pack" { "$.pack_version" } else { "$.recipe_version" },
            "message": format!("找到 {target_type} {target_id} 的 suite {rel}，但绑定版本 {bv} 与目标版本 {:?} 不符（不得用旧版本 suite 充当当前可交付证据）", target_version),
            "fix": format!("为 {target_type} {target_id}@{} 写/更新 nf-regression-suite/1（绑定当前版本）并 save", target_version.clone().unwrap_or_default())}));
    }
    if candidates.is_empty() && target_version.is_some() && req_suite.is_none() && stale_versions.is_empty() {
        reasons.push(json!({"code": "no_suite", "path": if target_type == "pack" { "$.pack_id" } else { "$.recipe_id" },
            "message": format!("{target_type} {target_id}@{:?} 没有绑定它的 nf-regression-suite/1（root/{SUITE_DIR}/ 中 0 个候选）：新包不配样例不算可交付", target_version),
            "fix": format!("写 nf-regression-suite/1 绑定 {}_id={} 与当前 version，至少 1 个带输入 digest 与 expected digest/断言的 case；nf regression suite save <suite.json> --root <root> --confirm --reason <原因>", target_type, target_id)}));
    }

    // evaluate candidates (prefer first valid & executable & version-matching)
    let mut best: Option<(String, Value, Vec<Value>, usize, usize, bool)> = None;
    for (rel, s) in &candidates {
        let issues = validate_suite(s);
        let total = s.get("cases").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
        let mut cand_reasons: Vec<Value> = Vec::new();
        for it in &issues {
            let code = it["code"].as_str().unwrap_or("");
            let mapped = if code == "empty_cases" { "empty_cases" } else { "suite_invalid" };
            cand_reasons.push(json!({"code": mapped,
                "path": format!("{rel}#{}", it["path"].as_str().unwrap_or("$")),
                "issue": code,
                "message": format!("suite {rel} 不合法：{}", it["message"].as_str().unwrap_or("")),
                "fix": it["fix"].as_str().unwrap_or("修复 suite（nf regression suite validate 查看全部 issues）再保存")}));
        }
        let (_, pv, _, rv) = binding_of(s);
        let bound = if target_type == "pack" { pv } else if target_type == "recipe" { rv } else { None };
        let bound_ok = match (&target_version, &bound) {
            (Some(tv), Some(bv)) => tv == bv,
            _ => target_type == "suite",
        };
        if !bound_ok {
            cand_reasons.push(json!({"code": "version_mismatch", "path": format!("{rel}#$.{}_version", target_type),
                "message": format!("suite {rel} 绑定版本 {:?} 与目标版本 {:?} 不符（suite 过期）", bound, target_version),
                "fix": "按当前版本重做样例回归并另存新 suite；旧 suite/旧报告保留可追"}));
        }
        let mut exec_cases = 0usize;
        if let Some(cases) = s.get("cases").and_then(Value::as_array) {
            for (i, c) in cases.iter().enumerate() {
                let mut ok = true;
                for fi in check_input_files(c, &root_canon) {
                    ok = false;
                    cand_reasons.push(json!({"code": "not_executable", "path": format!("{rel}#$.cases[{i}].{}", fi["path"].as_str().unwrap_or("$").trim_start_matches("$.")),
                        "issue": fi["code"], "message": format!("suite {rel} case[{}] 不可执行：{}", i, fi["message"].as_str().unwrap_or("")), "fix": fi["fix"].as_str().unwrap_or("")}));
                }
                let expected = c.get("expected").cloned().unwrap_or_else(|| json!({}));
                let has_digest = expected.get("digest").and_then(Value::as_str).is_some();
                let has_asserts = expected.get("assertions").and_then(Value::as_array).map(|a| !a.is_empty()).unwrap_or(false);
                if !has_digest && !has_asserts {
                    ok = false;
                    cand_reasons.push(json!({"code": "not_executable", "path": format!("{rel}#$.cases[{i}].expected"),
                        "issue": "expected_weak", "message": format!("suite {rel} case[{}] 没有 expected digest 也没有非空 assertions：不可执行", i),
                        "fix": "补 expected.digest / expected.assertions"}));
                }
                if ok {
                    exec_cases += 1;
                }
            }
        }
        let ok = cand_reasons.is_empty();
        let take = match &best {
            None => true,
            Some(b) => ok && !b.5,
        };
        if take {
            best = Some((rel.clone(), s.clone(), cand_reasons, total, exec_cases, ok));
        }
    }
    let mut deliverable = false;
    let mut final_suite_id = Value::Null;
    let mut final_suite_version = Value::Null;
    let mut final_suite_digest = Value::Null;
    let mut cases_total = 0usize;
    let mut cases_executable = 0usize;
    let mut suite_bound_version: Option<String> = None;
    if let Some((_rel, s, cand_reasons, total, exec_cases, ok)) = best {
        deliverable = ok;
        final_suite_id = s.get("id").cloned().unwrap_or(Value::Null);
        final_suite_version = s.get("version").cloned().unwrap_or(Value::Null);
        final_suite_digest = s.get("suite_digest").cloned().unwrap_or(Value::Null);
        cases_total = total;
        cases_executable = exec_cases;
        let (_, pv, _, rv) = binding_of(&s);
        suite_bound_version = if target_type == "pack" { pv } else if target_type == "recipe" { rv } else { None };
        if !ok {
            for r in cand_reasons {
                let dup = reasons.iter().any(|x| x["code"] == r["code"] && x["message"] == r["message"]);
                if !dup {
                    reasons.push(r);
                }
            }
        }
    }
    let reason_code = reasons.first().and_then(|r| r["code"].as_str()).map(str::to_string);
    let fix_text = reasons.first().and_then(|r| r["fix"].as_str()).map(str::to_string);
    let out = json!({
        "schema": "nf-regression-deliverable/1",
        "deliverable": deliverable,
        "target_type": target_type,
        "target_id": target_id,
        "target_version": target_version,
        "version_source": version_source,
        "suite_id": final_suite_id,
        "suite_version": final_suite_version,
        "suite_digest": final_suite_digest,
        "suite_bound_version": suite_bound_version,
        "cases_total": cases_total,
        "cases_executable": cases_executable,
        "reasons": reasons,
        "reason": reason_code,
        "fix": fix_text,
        "checked_at": now_iso(),
    });
    if let Some(i) = validate("nf-regression-deliverable", &out).into_iter().next() {
        return Err(err("NF-REG-001", format!("nf-regression-deliverable/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, out))
}
