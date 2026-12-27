//! V6-01 S2：生产单的纯变换 op。
//!
//! 这里不碰文件系统：store、锁、冲突检测属于控制面层（Python `order_cmd`）。
//! 每个 op 只接收 `order`（nf-production-order/1），经 `crate::production_order` 变换后
//! 返回 `{order, view, canonical_digest, frozen_digest}`；副作用 = none。

use crate::error::{CoreError, OpOutcome};
use crate::ops::{opt_str, req_str, req_value, usage};
use crate::production_order as po;
use serde_json::{json, Value};
use std::fs;
use std::path::Path;

fn req_order(req: &Value) -> Result<Value, CoreError> {
    Ok(req_value(req, "order")?.clone())
}

fn req_at(req: &Value) -> Result<&str, CoreError> {
    req_str(req, "at")
}

fn actor_of(req: &Value) -> Result<&str, CoreError> {
    Ok(opt_str(req, "actor")?.unwrap_or("user"))
}

fn opt_i64(req: &Value, key: &str) -> Result<Option<i64>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(v) => v
            .as_i64()
            .map(Some)
            .ok_or_else(|| usage(format!("请求字段 {key} 必须是整数"))),
    }
}

fn check_expected(order: &Value, req: &Value) -> Result<(), CoreError> {
    if let Some(exp) = opt_i64(req, "expected_revision")? {
        let actual = order.get("revision").and_then(Value::as_i64).unwrap_or(0);
        if exp != actual {
            return Err(CoreError::new("NF-ORD-004")
                .with_message(format!("expected revision={exp}，实际 revision={actual}"))
                .at("$.revision"));
        }
    }
    Ok(())
}

fn outcome(order: Value) -> OpOutcome {
    let digest = po::canonical_digest(&order)?;
    let frozen = po::frozen_digest(&order)?;
    let view = po::view(&order);
    Ok((
        0,
        json!({
            "order": order,
            "view": view,
            "canonical_digest": digest,
            "frozen_digest": frozen
        }),
    ))
}

/// order-new：`title`, `id`, `at`, `patch?`, `actor?`。
pub fn order_new(req: &Value) -> OpOutcome {
    let title = req_str(req, "title")?;
    let id = req_str(req, "id")?;
    let at = req_at(req)?;
    let actor = actor_of(req)?;
    let mut order = po::new_draft(id, title, at)?;
    if let Some(patch) = req.get("patch") {
        if !patch.is_null() {
            if patch.get("delivery_form").is_some() {
                return Err(CoreError::new("NF-DF-006")
                    .with_message("delivery_form 不能经由 patch 写入：用 order-new 的 delivery_form 字段（CLI --form）显式选择")
                    .at("$.patch.delivery_form"));
            }
            order = po::edit_draft(order, patch, at, actor)?;
        }
    }
    // V6-29：新建必须显式选择注册表里的交付形态（记录 id/version/form_digest/source/snapshot）；
    // 仅明确 legacy=true 才允许创建旧式无形态单（旧调用方兼容，preflight 保持旧语义并标 legacy）。
    let df = req.get("delivery_form").filter(|v| !v.is_null());
    let legacy = req.get("legacy").and_then(Value::as_bool) == Some(true);
    if let Some(df) = df {
        let resolved = crate::delivery_form::resolve_order_delivery_form(req, df, at)?;
        order["delivery_form"] = resolved;
        po::ensure_valid(&order)?;
    } else if !legacy {
        return Err(CoreError::new("NF-DF-007")
            .with_message("新建生产单必须选择已注册交付形态：缺 delivery_form（用 nf order new --form <id>）")
            .at("$.delivery_form")
            .with_fix("先 nf form list 看已注册形态（builtin longform/cards/qa + 已装域包 forms），再 --form <id> [--form-version V]；旧式单仅明确 legacy=true"));
    }
    outcome(order)
}

/// order-edit：只允许 draft。`order`, `patch`, `at`, `actor?`, `expected_revision?`。
pub fn order_edit(req: &Value) -> OpOutcome {
    let order = req_order(req)?;
    check_expected(&order, req)?;
    let patch = req_value(req, "patch")?;
    let at = req_at(req)?;
    let actor = actor_of(req)?;
    outcome(po::edit_draft(order, patch, at, actor)?)
}

pub fn order_release(req: &Value) -> OpOutcome {
    let order = req_order(req)?;
    check_expected(&order, req)?;
    let at = req_at(req)?;
    let actor = actor_of(req)?;
    outcome(po::release(order, at, actor)?)
}

/// order-revise：只允许 released。`expected_revision?` 可选（不传=不比对）。
pub fn order_revise(req: &Value) -> OpOutcome {
    let order = req_order(req)?;
    let at = req_at(req)?;
    let actor = actor_of(req)?;
    let expected = opt_i64(req, "expected_revision")?;
    outcome(po::revise(order, expected, at, actor)?)
}

pub fn order_close(req: &Value) -> OpOutcome {
    let order = req_order(req)?;
    check_expected(&order, req)?;
    let at = req_at(req)?;
    let actor = actor_of(req)?;
    let reason = req_str(req, "reason")?;
    outcome(po::close(order, at, actor, reason)?)
}

/// order-record-run：released 单追加一条 run 引用（append-only；run 状态由 nf-run/1 自己持有）。
pub fn order_record_run(req: &Value) -> OpOutcome {
    let order = req_order(req)?;
    check_expected(&order, req)?;
    let run_ref = req_value(req, "run_ref")?;
    let at = req_at(req)?;
    let actor = actor_of(req)?;
    outcome(po::record_run(order, run_ref, at, actor)?)
}

pub fn order_archive(req: &Value) -> OpOutcome {
    let order = req_order(req)?;
    check_expected(&order, req)?;
    let at = req_at(req)?;
    let actor = actor_of(req)?;
    outcome(po::archive(order, at, actor)?)
}

fn summary(order: &Value) -> Value {
    // Equivalent to view()["latest_run" / "lock_digest" / "next_action"] without deep-cloning the whole order
    // (the delivery_form snapshot is large; the list path only needs these three derived fields).
    let latest = order.get("runs").and_then(Value::as_array).and_then(|a| a.last());
    let lock_digest = latest.and_then(|r| r.get("lock_digest")).cloned().unwrap_or(Value::Null);
    json!({
        "id": order.get("id").cloned().unwrap_or(Value::Null),
        "title": order.get("title").cloned().unwrap_or(Value::Null),
        "state": order.get("state").cloned().unwrap_or(Value::Null),
        "revision": order.get("revision").cloned().unwrap_or(Value::Null),
        "latest_run": latest.cloned().unwrap_or(Value::Null),
        "lock_digest": lock_digest,
        "next_action": json!(po::next_action(order)),
        "updated_at": order.get("updated_at").cloned().unwrap_or(Value::Null),
        "tag_count": order.get("tags").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0),
    })
}

/// order-check：schema + 不变量 + 派生摘要。永远 exit 0；`valid:false` 带 issues（供 list/show 处理）。
pub fn order_check(req: &Value) -> OpOutcome {
    let order = req_order(req)?;
    let issues = po::check_invariants(&order);
    if !issues.is_empty() {
        let rows: Vec<Value> = issues
            .iter()
            .map(|i| json!({"path": i.path, "message": i.message}))
            .collect();
        return Ok((0, json!({"valid": false, "issues": rows})));
    }
    let state = po::state_of(&order).map(|s| s.as_str()).unwrap_or("");
    let next = po::next_action(&order);
    let latest = order
        .get("runs")
        .and_then(Value::as_array)
        .and_then(|a| a.last())
        .cloned()
        .unwrap_or(Value::Null);
    let df_info = match order.get("delivery_form").filter(|v| v.is_object()) {
        Some(d) => json!({"present": true, "legacy": false, "id": d["id"], "version": d["version"],
            "form_digest": d["form_digest"], "archived_snapshot": d.get("snapshot").map(|v| v.is_object()).unwrap_or(false),
            "source": d.get("source").cloned().unwrap_or(Value::Null)}),
        None => json!({"present": false, "legacy": true, "id": null, "version": null, "form_digest": null}),
    };
    Ok((
        0,
        json!({
            "valid": true,
            "state": state,
            "next_action": next,
            "latest_run": latest,
            "lock_digest": po::view(&order).get("lock_digest").cloned().unwrap_or(Value::Null),
            "input_lock_digest": po::view(&order).get("input_lock_digest").cloned().unwrap_or(Value::Null),
            "canonical_digest": po::canonical_digest(&order)?,
            "frozen_digest": po::frozen_digest(&order)?,
            "delivery_form": df_info,
            "summary": summary(&order)
        }),
    ))
}

/// order-list：一次读取目录（仅顶层 *.json），逐条 check_invariants + 摘要，排序 desc。
/// 返回 {total, orders:[{id,title,state,revision,latest_run,next_action,updated_at,tag_count,file}], invalid:[{file,error}]}。
/// 10k 列表只付一次进程启动；不再 per-file 调 order-check。
/// 单文件读取/解析/不变量校验/摘要互相独立，按可用并行度（上限 8）分片并行后合并；输出仍按 updated_at/id 排序，invalid 按 file 排序。
fn scan_order_file(path: &Path, fname: &str) -> Result<Value, String> {
    let bytes = fs::read(path).map_err(|e| format!("读取失败：{e}"))?;
    let doc = crate::canonical::parse_json_bytes(&bytes).map_err(|e| e.message)?;
    if !doc.is_object() { return Err("顶层不是 JSON object".to_string()); }
    let issues = po::check_invariants(&doc);
    if let Some(i) = issues.first() {
        return Err(format!("{}（path={}）", i.message, i.path));
    }
    let mut s = summary(&doc);
    s["file"] = json!(fname);
    Ok(s)
}

pub fn order_list(req: &Value) -> OpOutcome {
    let dir = req_str(req, "dir")?;
    let p = Path::new(dir);
    let mut valid: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    if p.is_dir() {
        let entries = fs::read_dir(p).map_err(|e| {
            CoreError::new("NF-E-004").with_message(format!("读 orders 目录失败：{dir}: {e}"))
        })?;
        let files: Vec<(String, std::path::PathBuf)> = entries
            .flatten()
            .map(|ent| ent.path())
            .filter(|path| path.is_file())
            .filter_map(|path| {
                let fname = path.file_name().and_then(|s| s.to_str()).unwrap_or("").to_string();
                if fname.ends_with(".json") { Some((fname, path)) } else { None }
            })
            .collect();
        let threads = std::thread::available_parallelism()
            .map(|n| n.get())
            .unwrap_or(1)
            .clamp(1, 16)
            .min(files.len().max(1));
        if threads <= 1 {
            for (fname, path) in &files {
                match scan_order_file(path, fname) {
                    Ok(s) => valid.push(s),
                    Err(msg) => invalid.push(json!({"file": fname, "error": {"code": "NF-ORD-007", "message": msg}})),
                }
            }
        } else {
            let chunk_size = (files.len() + threads - 1) / threads;
            let parts: Vec<(Vec<Value>, Vec<Value>)> = std::thread::scope(|scope| {
                let handles: Vec<_> = files
                    .chunks(chunk_size)
                    .map(|chunk| {
                        scope.spawn(move || {
                            let mut ok: Vec<Value> = Vec::new();
                            let mut bad: Vec<Value> = Vec::new();
                            for (fname, path) in chunk {
                                match scan_order_file(path, fname) {
                                    Ok(s) => ok.push(s),
                                    Err(msg) => bad.push(json!({"file": fname, "error": {"code": "NF-ORD-007", "message": msg}})),
                                }
                            }
                            (ok, bad)
                        })
                    })
                    .collect();
                let mut out: Vec<(Vec<Value>, Vec<Value>)> = Vec::new();
                for h in handles {
                    match h.join() {
                        Ok(v) => out.push(v),
                        Err(e) => std::panic::resume_unwind(e),
                    }
                }
                out
            });
            for (ok, bad) in parts {
                valid.extend(ok);
                invalid.extend(bad);
            }
        }
    }
    valid.sort_by(|a, b| {
        let ka = (
            a["updated_at"].as_str().unwrap_or(""),
            a["id"].as_str().unwrap_or(""),
        );
        let kb = (
            b["updated_at"].as_str().unwrap_or(""),
            b["id"].as_str().unwrap_or(""),
        );
        kb.cmp(&ka)
    });
    invalid.sort_by(|a, b| a["file"].as_str().unwrap_or("").cmp(b["file"].as_str().unwrap_or("")));
    // Build the envelope by moving the already-parsed row Values: json!({... valid ...}) would run serde_json::to_value
    // on the whole Vec (serialize + re-parse), which was the dominant cost after the parallel scan.
    let mut out = serde_json::Map::new();
    out.insert("total".to_string(), json!(valid.len()));
    out.insert("orders".to_string(), Value::Array(valid));
    out.insert("invalid".to_string(), Value::Array(invalid));
    Ok((0, Value::Object(out)))
}
