//! V6-10 一键复现包导出：把一张 released 单的最新 completed run 打成 BagIt 目录（确定性、无本机绝对路径）。

use super::common::*;
use super::verify::verify_report;
use crate::error::{CoreError, OpOutcome};
use crate::fsutil;
use crate::ops::{opt_bool, opt_str, req_str};
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

fn jstr<'a>(v: &'a Value, k: &str) -> Option<&'a str> {
    v.get(k).and_then(Value::as_str)
}

fn join_rel(base: &Path, rel: &str) -> PathBuf {
    let mut p = base.to_path_buf();
    for seg in rel.split('/') {
        p.push(seg);
    }
    p
}

fn add_missing(
    missing: &mut Vec<Value>,
    kind: &str,
    slot: Option<&str>,
    reason: &str,
    expected: Option<&str>,
    where_: &str,
    fix: &str,
) {
    let d = match expected {
        Some(s) => json!(s),
        None => Value::Null,
    };
    missing.push(json!({
        "kind": kind,
        "slot": match slot { Some(s) => json!(s), None => Value::Null },
        "reason": reason,
        "expected_digest": d.clone(),
        "digest": d,
        "where": where_,
        "fix": fix,
    }));
}

fn find_recipe_doc(root: &Path, order: &Value) -> Result<Value, CoreError> {
    let Some(rref) = order.get("recipe").filter(|r| r.is_object()) else {
        return Err(err("NF-REPRO-007", "订单缺冻结的 recipe 引用（recipe=null）"));
    };
    let rid = jstr(rref, "id").unwrap_or("");
    let rver = jstr(rref, "version").unwrap_or("");
    let rdir = root.join("recipes");
    let mut fallback: Option<Value> = None;
    if rdir.is_dir() {
        let mut paths: Vec<PathBuf> = fs::read_dir(&rdir)
            .map_err(|e| fsutil::io_error("列 recipes 失败", &rdir, e))?
            .filter_map(|e| e.ok().map(|x| x.path()))
            .filter(|p| p.extension().and_then(|s| s.to_str()) == Some("json"))
            .collect();
        paths.sort();
        for p in paths {
            let doc = match read_json_file(&p) {
                Ok(d) => d,
                Err(_) => continue,
            };
            if jstr(&doc, "id") == Some(rid) {
                if jstr(&doc, "version") == Some(rver) {
                    return Ok(doc);
                }
                if fallback.is_none() {
                    fallback = Some(doc);
                }
            }
        }
    }
    if let Some(fb) = fallback {
        return Err(err(
            "NF-REPRO-006",
            format!(
                "recipe 版本不匹配：order 钉 {rid}@{rver}，<root>/recipes 只有 {}@{}；不接受相近版本",
                jstr(&fb, "id").unwrap_or(""),
                jstr(&fb, "version").unwrap_or("")
            ),
        ));
    }
    Err(CoreError::new("NF-REPRO-006")
        .with_message(format!(
            "找不到与 {rid}@{rver} 一致的 recipe 快照（查 <root>/recipes/*.json 或用 --recipe 指定）"
        ))
        .with_fix("把 recipe（带 parameter_schema 的同一版本）放进 <root>/recipes/ 或显式 --recipe <file> 后重新导出"))
}

fn find_doc_by_digest(dir: &Path, wanted_digest: &str) -> Option<Value> {
    if !dir.is_dir() {
        return None;
    }
    let mut paths: Vec<PathBuf> = fs::read_dir(dir)
        .ok()?
        .filter_map(|e| e.ok().map(|x| x.path()))
        .filter(|p| p.extension().and_then(|s| s.to_str()) == Some("json"))
        .collect();
    paths.sort();
    for p in paths {
        let Ok(doc) = read_json_file(&p) else { continue };
        if crate::canonical::digest_value(&doc).ok().as_deref() == Some(wanted_digest) {
            return Some(doc);
        }
    }
    None
}

fn find_graph_doc(root: &Path, refs: &Value) -> Option<Value> {
    let r = refs.get("graph")?;
    let digest = jstr(r, "digest")?;
    let id = jstr(r, "id").unwrap_or("");
    let dir = root.join("graphs");
    if !dir.is_dir() {
        return None;
    }
    let mut paths: Vec<PathBuf> = fs::read_dir(&dir)
        .ok()?
        .filter_map(|e| e.ok().map(|x| x.path()))
        .filter(|p| p.extension().and_then(|s| s.to_str()) == Some("json"))
        .collect();
    paths.sort();
    for p in paths {
        let Ok(doc) = read_json_file(&p) else { continue };
        if crate::canonical::digest_value(&doc).ok().as_deref() == Some(digest)
            && (id.is_empty() || jstr(&doc, "id").map(|x| x == id).unwrap_or(true))
        {
            return Some(doc);
        }
    }
    None
}

fn load_inputs_map(root: &Path, inputs_path: Option<&str>) -> Result<BTreeMap<String, String>, CoreError> {
    let path: PathBuf = match inputs_path {
        Some(p) => PathBuf::from(p),
        None => {
            let p = root.join("inputs.json");
            if p.is_file() {
                p
            } else {
                return Ok(BTreeMap::new());
            }
        }
    };
    if !path.is_file() {
        return Err(err("NF-REPRO-007", format!("--inputs 指向的文件不存在：{}", path.display())));
    }
    let v = read_json_file(&path)?;
    let Some(o) = v.as_object() else {
        return Err(err("NF-REPRO-007", "--inputs 顶层必须是 {slot: text} 对象"));
    };
    let mut out = BTreeMap::new();
    for (k, val) in o {
        let Some(s) = val.as_str() else {
            return Err(err("NF-REPRO-007", format!("--inputs[{k}] 必须是字符串")));
        };
        out.insert(k.clone(), s.to_string());
    }
    Ok(out)
}

fn inv_has(inv: &Value, arr_key: &str, id_key: &str, id: &str, version: Option<&str>, digest: Option<&str>, digest_key: &str) -> bool {
    let Some(arr) = inv.get(arr_key).and_then(Value::as_array) else { return false };
    for x in arr {
        if x.get(id_key).and_then(Value::as_str) != Some(id) {
            continue;
        }
        if let Some(v) = version {
            if !v.is_empty() && x.get("version").and_then(Value::as_str).map(|x| x != v).unwrap_or(true) {
                continue;
            }
        }
        if let Some(d) = digest {
            if let Some(got) = x.get(digest_key).or_else(|| x.get("digest")).and_then(Value::as_str) {
                if !got.is_empty() && got != d {
                    continue;
                }
            }
        }
        return true;
    }
    false
}

fn build_crate(manifest: &Value, payload: &BTreeMap<String, Vec<u8>>, epoch: i64) -> Value {
    let iso = epoch_to_iso(epoch);
    let bundle_id = jstr(manifest, "bundle_id").unwrap_or("");
    let order_id = manifest.pointer("/order_ref/order_id").and_then(Value::as_str).unwrap_or("");
    let revision = manifest.pointer("/order_ref/revision").and_then(Value::as_i64).unwrap_or(1);

    let mut file_nodes: Vec<Value> = Vec::new();
    let mut has_part: Vec<Value> = Vec::new();
    for (rel, bytes) in payload {
        let name = rel.rsplit('/').next().unwrap_or(rel);
        let sha = sha_bytes(bytes);
        file_nodes.push(json!({
            "@id": rel,
            "@type": "File",
            "name": name,
            "encodingFormat": media_type_for(rel),
            "contentSize": bytes.len(),
            "sha256": sha,
        }));
        has_part.push(json!({"@id": rel}));
    }

    let root_dataset = json!({
        "@id": "./",
        "@type": "Dataset",
        "name": format!("NF repro bundle {bundle_id}"),
        "description": format!("Reproducible bundle for production order {order_id} revision {revision} (nf-repro-bundle/1); BagIt 1.0 payload; deterministic source_date_epoch."),
        "datePublished": iso,
        "license": {"@id": "https://spdx.org/licenses/MIT.html"},
        "conformsTo": {"@id": "https://ninfenz.dev/schema/nf-repro-bundle/1"},
        "about": {"@id": "order.json"},
        "author": {"@id": "#nf-app-core"},
        "hasPart": has_part,
    });
    let descriptor = json!({
        "@id": "ro-crate-metadata.json",
        "@type": "CreativeWork",
        "conformsTo": {"@id": "https://w3id.org/ro/crate/1.2"},
        "about": {"@id": "./"},
    });
    let software = json!({
        "@id": "#nf-app-core",
        "@type": "SoftwareApplication",
        "name": "nf-app-core",
        "softwareVersion": core_version(),
    });
    let mut results: Vec<Value> = Vec::new();
    if let Some(outs) = manifest.get("outputs").and_then(Value::as_array) {
        for o in outs {
            if let Some(p) = jstr(o, "path") {
                results.push(json!({"@id": p}));
            }
        }
    }
    results.push(json!({"@id": "nf-repro.json"}));
    let action = json!({
        "@id": "#create-action",
        "@type": "CreateAction",
        "name": "nf bundle export",
        "agent": {"@id": "#nf-app-core"},
        "instrument": {"@id": "#nf-app-core"},
        "object": {"@id": "order.json"},
        "result": results,
        "startTime": iso,
        "endTime": iso,
    });
    let ctx_defs = vec![
        json!({"@id": "https://w3id.org/ro/crate/1.2", "@type": "CreativeWork", "name": "RO-Crate 1.2"}),
        json!({"@id": "https://spdx.org/licenses/MIT.html", "@type": "CreativeWork", "name": "MIT License"}),
        json!({"@id": "https://ninfenz.dev/schema/nf-repro-bundle/1", "@type": "CreativeWork", "name": "nf-repro-bundle/1"}),
    ];
    let mut graph: Vec<Value> = vec![descriptor, root_dataset, software, action];
    graph.extend(ctx_defs);
    graph.extend(file_nodes);
    json!({
        "@context": "https://w3id.org/ro/crate/1.2/context",
        "@graph": graph,
    })
}

pub fn repro_export_op(req: &Value) -> OpOutcome {
    let root_s = req_str(req, "root")?;
    let order_id = req_str(req, "order_id")?;
    let out_s = req_str(req, "out_dir")?;
    let run_sel = opt_str(req, "run")?.unwrap_or("latest");
    let recipe_path = opt_str(req, "recipe_path")?;
    let spec_path = opt_str(req, "spec_path")?;
    let graph_path = opt_str(req, "graph_path")?;
    let inputs_path_opt = opt_str(req, "inputs_path")?;
    let inventory_path_opt = opt_str(req, "inventory_path")?;
    let digest_only = opt_bool(req, "digest_only")?;
    let include_inputs = req.get("include_inputs").and_then(Value::as_bool).unwrap_or(true);
    let epoch_opt: Option<i64> = match req.get("source_date_epoch") {
        None | Some(Value::Null) => None,
        Some(Value::Number(n)) => n.as_i64().or_else(|| n.as_u64().map(|u| u as i64)),
        Some(_) => return Err(crate::ops::usage("source_date_epoch 必须是整秒 Unix epoch")),
    };

    if order_id.contains('/') || order_id.contains('\\') || order_id.contains("..") || !order_id.starts_with("po_") {
        return Err(err("NF-REPRO-007", format!("order_id 不合法：{order_id}")));
    }
    let root = PathBuf::from(root_s);
    let out_path = PathBuf::from(out_s);
    if !root.is_dir() {
        return Err(err("NF-REPRO-007", format!("--root 不是目录或不存在：{}", root.display())));
    }
    // 目标目录：必须为空或不存在；绝不覆盖（在重活件之前先判，fail-fast）。
    ensure_clean_out_dir(&out_path)?;

    let order_path = root.join("orders").join(format!("{order_id}.json"));
    if !order_path.is_file() {
        return Err(err("NF-REPRO-007", format!("生产单不存在：{}", order_path.display())));
    }
    let order = read_json_file(&order_path).map_err(|e| err("NF-REPRO-007", format!("生产单不是合法 JSON：{}", e.message)))?;
    if let Some(i) = crate::production_order::check_invariants(&order).into_iter().next() {
        return Err(err_at("NF-REPRO-007", format!("生产单不变量不合法：{}", i.message), &i.path));
    }
    if jstr(&order, "state") != Some("released") {
        return Err(err("NF-REPRO-007", format!("复现包只能由 released 生产单导出（当前 state={}）", jstr(&order, "state").unwrap_or("?"))));
    }
    let order_cd = crate::canonical::digest_value(&order)?;
    let order_fd = crate::production_order::frozen_digest(&order)?;
    let revision = order.get("revision").and_then(Value::as_i64).unwrap_or(1);

    let runs = order.get("runs").and_then(Value::as_array).cloned().unwrap_or_default();
    if runs.is_empty() {
        return Err(err("NF-REPRO-007", "生产单还没有 run（runs=[]）：先 order release 并带 --spec/--inputs 运行一次"));
    }
    let sel_idx: Option<usize> = if run_sel.is_empty() || run_sel == "latest" {
        Some(runs.len() - 1)
    } else {
        let mut hit = None;
        for (i, r) in runs.iter().enumerate() {
            let rd = jstr(r, "run_dir").unwrap_or("");
            let rid = jstr(r, "run_id").unwrap_or("");
            let base = rd.rsplit('/').next().unwrap_or(rd);
            let abs_match = if Path::new(run_sel).is_absolute() {
                fs::canonicalize(run_sel).ok().zip(fs::canonicalize(join_rel(&root, rd)).ok()).map(|(a, b)| a == b).unwrap_or(false)
            } else {
                false
            };
            if rid == run_sel || rd == run_sel || base == run_sel || abs_match {
                hit = Some(i);
                break;
            }
        }
        hit
    };
    let Some(sel_idx) = sel_idx else {
        return Err(err("NF-REPRO-007", format!("找不到指定 run：{run_sel}（用 order show 看 runs[] 的 run_id / run_dir）")));
    };
    if sel_idx != runs.len() - 1 {
        return Err(err("NF-REPRO-007", "v1 只支持打包生产单的最新 run（历史 run 的 pre-run order 无法从最终快照反推）"));
    }
    let run_ref_full = runs[sel_idx].clone();
    let run_id = jstr(&run_ref_full, "run_id").unwrap_or("").to_string();
    let run_dir_rel = jstr(&run_ref_full, "run_dir").unwrap_or("").to_string();
    let run_rev = run_ref_full.get("revision").and_then(Value::as_i64).unwrap_or(0);
    if run_rev != revision {
        return Err(err("NF-REPRO-007", format!("最新 run 的 revision={run_rev} 不等于 order.revision={revision}；先修正引用/重新运行")));
    }
    if fsutil::validate_rel_path(&run_dir_rel).is_err() {
        return Err(err("NF-REPRO-005", format!("run_ref.run_dir 不是安全的相对 POSIX 路径：{run_dir_rel}")));
    }
    let run_path = join_rel(&root, &run_dir_rel);
    if !run_path.is_dir() || !fsutil::is_under(&root, &run_path) {
        return Err(err("NF-REPRO-007", format!("run_dir 不存在或越出 --root：{run_dir_rel}")));
    }
    let run_json_path = run_path.join("run.json");
    let run_json = read_json_file(&run_json_path).map_err(|e| err("NF-REPRO-007", format!("run.json 不合法：{}", e.message)))?;
    if let Some(i) = validate("nf-run-state", &run_json).into_iter().next() {
        return Err(err_at("NF-REPRO-007", format!("run.json 不满足 nf-run/1：{}", i.message), &i.path));
    }
    if jstr(&run_json, "status") != Some("completed") {
        return Err(err("NF-REPRO-007", format!("v1 只支持 completed 的 run（当前 status={}）", jstr(&run_json, "status").unwrap_or("?"))));
    }
    if jstr(&run_json, "run_id") != Some(run_id.as_str()) {
        return Err(err("NF-REPRO-007", "run.json.run_id 与 order.runs[].run_id 不一致"));
    }
    if run_json.pointer("/order_ref/order_id").and_then(Value::as_str) != Some(order_id)
        || run_json.pointer("/order_ref/revision").and_then(Value::as_i64) != Some(revision)
    {
        return Err(err("NF-REPRO-007", "run.json.order_ref 与生产单不一致"));
    }
    // V6-16：运行锁随 run 快照一起导出；lock_digest 进 manifest + lock_ref（字节摘要）。
    // 旧 run 无 lock_digest → 如如实输出 null，不冒充有锁。
    let lock_path = run_path.join("lock.json");
    let mut lock_doc: Option<Value> = None;
    let mut lock_manifest_digest: Value = Value::Null;
    let mut lock_ref_manifest: Value = Value::Null;
    if let Some(ld) = jstr(&run_json, "lock_digest") {
        if !lock_path.is_file() {
            return Err(err("NF-REPRO-006", format!("run.json 记录 lock_digest={ld}，但 run_dir 缺 lock.json；拒绝导出（不能重解析最新代替）")));
        }
        let lock = read_json_file(&lock_path).map_err(|e| err("NF-REPRO-006", format!("lock.json 不合法：{}", e.message)))?;
        let computed = crate::run_lock::require_valid_lock(&lock, false).map_err(|e| err("NF-REPRO-006", format!("运行锁校验失败：{}", e.message)))?;
        if computed != ld {
            return Err(err("NF-REPRO-006", format!("lock.json 复算 lock_digest={computed} 与 run.json.lock_digest={ld} 不符（锁被改过）")));
        }
        if lock.pointer("/order_ref/order_id").and_then(Value::as_str) != Some(order_id)
            || lock.pointer("/order_ref/revision").and_then(Value::as_i64) != Some(revision)
        {
            return Err(err("NF-REPRO-006", "lock.json 的 order_ref(order_id/revision) 与生产单不一致"));
        }
        // order_ref.canonical_digest 是 run 前 order 快照摘要（与 provenance.order_ref 同源，避免自引用）；
        // 它与 provenance 的一致性由 verify_report 在打包前/导出后自检时核对。
        let lb = canon(&lock)?;
        lock_ref_manifest = json!({"path": "lock.json", "sha256": sha_bytes(&lb), "digest": ld});
        lock_manifest_digest = json!(ld);
        lock_doc = Some(lock);
    }
    let plan_path = run_path.join("plan.json");
    if !plan_path.is_file() {
        return Err(err("NF-REPRO-007", "run_dir 缺 plan.json（无法重建）"));
    }
    let plan = read_json_file(&plan_path).map_err(|e| err("NF-REPRO-007", format!("plan.json 不合法：{}", e.message)))?;
    if let Some(i) = validate("nf-assembly-plan-v2", &plan).into_iter().next() {
        return Err(err_at("NF-REPRO-006", format!("plan 快照不满足 nf-assembly-plan/2：{}", i.message), &i.path));
    }
    let plan_digest = crate::canonical::digest_value(&plan)?;
    if jstr(&run_json, "plan_digest") != Some(plan_digest.as_str()) {
        return Err(err("NF-REPRO-006", format!("plan.json 的 canonical 摘要与 run.json.plan_digest 不一致（计划被改过）：{}", plan_digest)));
    }
    let missing_run_inputs: Vec<&str> = ["result.md", "result.meta.json", "provenance.json"]
        .into_iter()
        .filter(|n| !run_path.join(n).is_file())
        .collect();
    if !missing_run_inputs.is_empty() {
        return Err(CoreError::new("NF-REPRO-007")
            .with_message(format!(
                "run_dir 缺 {}：该 run 不是带 --spec/--inputs 生成的完整产物，v1 无法重建",
                missing_run_inputs.join("、")
            ))
            .with_fix("用 order run --spec <spec.json> --inputs <{slot:text}.json> 重跑出 completed 的 run，再导出"));
    }
    let provenance = read_json_file(&run_path.join("provenance.json")).map_err(|e| err("NF-REPRO-007", format!("provenance.json 不合法：{}", e.message)))?;
    let provenance_digest = jstr(&provenance, "provenance_digest").ok_or_else(|| err("NF-REPRO-007", "provenance.json 缺 provenance_digest"))?.to_string();
    let result_meta = read_json_file(&run_path.join("result.meta.json")).map_err(|e| err("NF-REPRO-007", format!("result.meta.json 不合法：{}", e.message)))?;

    // ---- source_date_epoch：显式优先；否则来自记录中的 logical 时间（order.updated_at），绝不使用本机时钟/mtime ----
    let epoch = match epoch_opt {
        Some(e) => {
            if e < 0 {
                return Err(err("NF-REPRO-007", "source_date_epoch 必须是 >= 0 的整秒 Unix epoch"));
            }
            e
        }
        None => {
            let ts = jstr(&order, "updated_at").unwrap_or("");
            match iso8601_to_epoch(ts) {
                Some(e) if e >= 0 => e,
                _ => return Err(CoreError::new("NF-REPRO-007")
                    .with_message(format!("order.updated_at 不可解析为 ISO-8601 时间：{ts:?}；请显式 --source-date-epoch N"))
                    .with_fix("传 --source-date-epoch <整秒 Unix epoch>；绝不使用本机 mtime/系统时钟")),
            }
        }
    };

    // ---- recipe ----
    let recipe_raw = match recipe_path {
        Some(p) => read_json_file(Path::new(p)).map_err(|e| err("NF-REPRO-006", format!("--recipe 读取失败：{}", e.message)))?,
        None => find_recipe_doc(&root, &order)?,
    };
    if let Some(i) = validate("nf-recipe", &recipe_raw).into_iter().next() {
        return Err(err_at("NF-REPRO-006", format!("recipe 快照不满足 nf-recipe/1：{}", i.message), &i.path));
    }
    let recipe_digest = crate::canonical::digest_value(&recipe_raw)?;
    let or_recipe = order.get("recipe").cloned().unwrap_or(Value::Null);
    if jstr(&or_recipe, "id") != jstr(&recipe_raw, "id") || jstr(&or_recipe, "version") != jstr(&recipe_raw, "version") {
        return Err(err("NF-REPRO-006", format!(
            "recipe 与 order.recipe 不一致：order={}@{} recipe={}@{}",
            jstr(&or_recipe, "id").unwrap_or(""), jstr(&or_recipe, "version").unwrap_or(""),
            jstr(&recipe_raw, "id").unwrap_or(""), jstr(&recipe_raw, "version").unwrap_or("")
        )));
    }
    if jstr(&or_recipe, "digest") != Some(recipe_digest.as_str()) {
        return Err(err("NF-REPRO-006", format!(
            "recipe 快照 canonical digest 与 order.recipe.digest 不一致：expected {} actual {recipe_digest}（不接受相近版本）",
            jstr(&or_recipe, "digest").unwrap_or("")
        )));
    }

    // ---- 本机绝对路径泄漏闸（order.inputs[].uri / recipe.refs.*.path） ----
    let mut leaks: Vec<String> = Vec::new();
    find_abs_field(&order, "order", &["uri", "path"], &mut leaks);
    find_abs_field(&recipe_raw, "recipe", &["uri", "path"], &mut leaks);
    if !leaks.is_empty() {
        return Err(err_at(
            "NF-REPRO-010",
            format!("快照里的寻址字段是本机绝对路径（拒绝写入包）：{}", leaks.join(", ")),
            "$.uri",
        ));
    }

    // ---- inputs map（重建 assemble 需要的 {slot: text}） ----
    let inputs_map = load_inputs_map(&root, inputs_path_opt)?;

    // ---- spec ----
    let expected_spec_digest_opt = jstr(&result_meta, "spec_digest").map(|s| s.to_string());
    let refs = recipe_raw.get("refs").cloned().unwrap_or_else(|| json!({}));
    let refs_spec_digest = refs.pointer("/spec/digest").and_then(Value::as_str).map(|s| s.to_string());
    let spec_raw = match spec_path {
        Some(p) => {
            let doc = read_json_file(Path::new(p)).map_err(|e| err("NF-REPRO-006", format!("--spec 读取失败：{}", e.message)))?;
            let d = crate::canonical::digest_value(&doc)?;
            if let Some(exp) = &expected_spec_digest_opt {
                if exp != &d {
                    return Err(err("NF-REPRO-006", format!("--spec 的 digest 与该 run 的 result.meta.spec_digest 不符：expected {exp} actual {d}（不接受相近 spec）")));
                }
            }
            doc
        }
        None => {
            let want = expected_spec_digest_opt.clone().or_else(|| refs_spec_digest.clone()).ok_or_else(|| {
                err("NF-REPRO-006", "既没有 result.meta.spec_digest 也没有 recipe.refs.spec.digest，无法定位 spec 快照（用 --spec 指定）")
            })?;
            find_doc_by_digest(&root.join("specs"), &want).ok_or_else(|| {
                CoreError::new("NF-REPRO-006")
                    .with_message(format!("找不到 digest={want} 的 spec 快照（查 <root>/specs/*.json 或用 --spec 指定）"))
                    .with_fix("把该 run 使用的 spec（nf-md-spec/1）放进 <root>/specs/ 或显式 --spec <file> 后重新导出")
            })?
        }
    };
    if let Some(i) = validate("nf-md-spec", &spec_raw).into_iter().next() {
        return Err(err_at("NF-REPRO-006", format!("spec 快照不满足 nf-md-spec/1：{}", i.message), &i.path));
    }
    let spec_digest = crate::canonical::digest_value(&spec_raw)?;
    if let Some(exp) = &expected_spec_digest_opt {
        if exp != &spec_digest {
            return Err(err("NF-REPRO-006", format!("spec 快照 digest 与 result.meta.spec_digest 不符：expected {exp} actual {spec_digest}")));
        }
    }
    if let Some(exp) = &refs_spec_digest {
        if exp != &spec_digest {
            return Err(err("NF-REPRO-006", format!("spec 快照 digest 与 recipe.refs.spec.digest 不符：expected {exp} actual {spec_digest}")));
        }
    }

    // ---- graph（可选：能按 digest 解析就带进包并核对） ----
    let graph_raw: Option<Value> = match graph_path {
        Some(p) => {
            let doc = read_json_file(Path::new(p)).map_err(|e| err("NF-REPRO-006", format!("--graph 读取失败：{}", e.message)))?;
            let d = crate::canonical::digest_value(&doc)?;
            let exp = refs.pointer("/graph/digest").and_then(Value::as_str).unwrap_or("");
            if !exp.is_empty() && exp != d {
                return Err(err("NF-REPRO-006", format!("--graph 的 digest 与 recipe.refs.graph.digest 不符：expected {exp} actual {d}")));
            }
            Some(doc)
        }
        None => match find_graph_doc(&root, &refs) {
            Some(doc) => Some(doc),
            None => None,
        },
    };

    // ---- inventory（V6-05 依赖闭包快照；可选） ----
    let inventory: Option<Value> = match inventory_path_opt {
        Some(p) => {
            let inv = read_json_file(Path::new(p)).map_err(|e| err("NF-REPRO-006", format!("--inventory 读取失败：{}", e.message)))?;
            if let Some(i) = validate("nf-can-build-inventory", &inv).into_iter().next() {
                return Err(err_at("NF-REPRO-006", format!("inventory 不满足 nf-can-build-inventory/1：{}", i.message), &i.path));
            }
            Some(inv)
        }
        None => {
            let p = root.join("inventory.json");
            if p.is_file() {
                let inv = read_json_file(&p)?;
                if let Some(i) = validate("nf-can-build-inventory", &inv).into_iter().next() {
                    return Err(err_at("NF-REPRO-006", format!("inventory 不满足 nf-can-build-inventory/1：{}", i.message), &i.path));
                }
                Some(inv)
            } else {
                None
            }
        }
    };

    // ---- 参数（V6-09） ----
    let params = compute_params(&recipe_raw, &order)?;

    // ---- 组包 payload（内存） ----
    let mut payload: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    payload.insert("order.json".to_string(), canon(&order)?);
    payload.insert("recipe/recipe.json".to_string(), canon(&recipe_raw)?);
    payload.insert("spec.json".to_string(), canon(&spec_raw)?);
    if let Some(g) = &graph_raw {
        payload.insert("graph.json".to_string(), canon(g)?);
    }
    let registry = current_registry()?;
    let cap_bytes = canon(&registry)?;
    let cap_sha = sha_bytes(&cap_bytes);
    payload.insert("capability-snapshot.json".to_string(), cap_bytes);
    let mut inventory_ref = Value::Null;
    if let Some(inv) = &inventory {
        let inv_bytes = canon(inv)?;
        let inv_digest = crate::canonical::digest_value(inv)?;
        inventory_ref = json!({"digest": inv_digest, "path": "inventory.json"});
        payload.insert("inventory.json".to_string(), inv_bytes);
    }

    // ---- inputs：一次把缺件列全（不静默近似） ----
    let mut missing: Vec<Value> = Vec::new();
    let mut dep_missing: Vec<Value> = Vec::new();
    let mut inputs_out: Vec<Value> = Vec::new();
    let mut inputs_json: BTreeMap<String, String> = BTreeMap::new();
    let mut used_segments: BTreeSet<String> = BTreeSet::new();
    let order_inputs = order.get("inputs").and_then(Value::as_array).cloned().unwrap_or_default();
    for (i, inp) in order_inputs.iter().enumerate() {
        let slot = jstr(inp, "slot").unwrap_or("").to_string();
        let kind = jstr(inp, "kind").unwrap_or("file").to_string();
        let digest = jstr(inp, "digest").map(|s| s.to_string());
        let uri = jstr(inp, "uri").map(|s| s.to_string());
        let where_base = match &uri {
            Some(u) => format!("order.inputs[{i}](slot={slot},uri={u})"),
            None => format!("order.inputs[{i}](slot={slot})"),
        };
        let make_excluded = |reason: &str, fix: &str| -> Value {
            json!({
                "slot": slot,
                "kind": kind,
                "digest": digest,
                "included": false,
                "path": Value::Null,
                "bytes": Value::Null,
                "uri": uri,
                "why": reason,
                "_fix": fix,
            })
        };
        let Some(dg) = digest.clone() else {
            missing.push(json!({
                "kind": "input", "slot": slot, "reason": "input_digest_missing",
                "expected_digest": Value::Null, "digest": Value::Null,
                "where": where_base,
                "fix": "在 order.inputs 里绑定该槽位的 digest（并重新 release）后再导出",
            }));
            let mut e = make_excluded("input_digest_missing", "");
            e.as_object_mut().unwrap().remove("_fix");
            inputs_out.push(e);
            continue;
        };
        if digest_only || !include_inputs {
            missing.push(json!({
                "kind": "input", "slot": slot, "reason": "digest_only_not_included",
                "expected_digest": dg, "digest": dg,
                "where": where_base,
                "fix": format!("提供 sha256={dg} 的输入后重跑；或导出时不要 --digest-only"),
            }));
            let mut e = make_excluded("digest_only_not_included", "");
            e.as_object_mut().unwrap().remove("_fix");
            inputs_out.push(e);
            continue;
        }
        // 解析内容：inputs map 的文本优先（assemble 实际消费的值）；否则 kind=file 的 uri 文件。
        let mut content: Option<Vec<u8>> = None;
        let mut mismatch: Option<String> = None;
        if let Some(txt) = inputs_map.get(&slot) {
            let bytes = txt.as_bytes().to_vec();
            let sha = sha_bytes(&bytes);
            if sha == dg {
                content = Some(bytes);
            } else {
                mismatch = Some(sha);
            }
        } else if kind == "file" {
            if let Some(u) = &uri {
                if !looks_abs_local(u) {
                    let cand = [root.join(u), PathBuf::from(u)];
                    for p in cand.iter() {
                        if p.is_file() {
                            if let Ok(bytes) = fs::read(p) {
                                let sha = sha_bytes(&bytes);
                                if sha == dg {
                                    content = Some(bytes);
                                } else {
                                    mismatch = Some(sha);
                                }
                                break;
                            }
                        }
                    }
                }
            }
        }
        match content {
            None => {
                let (reason, actual_sha) = if let Some(a) = &mismatch {
                    ("digest_mismatch", Some(a.clone()))
                } else {
                    ("input_not_found", None)
                };
                let fix = if reason == "digest_mismatch" {
                    "提供与 order.inputs[].digest 逐字节一致的文件/文本；不能拿相近内容替代"
                } else {
                    "把该输入的文本放进 --inputs（{slot:text}）或把 kind=file 的文件放到 --root/<uri> 下后重新导出"
                };
                let mut m = json!({
                    "kind": "input", "slot": slot, "reason": reason,
                    "expected_digest": dg, "digest": dg,
                    "where": where_base,
                    "fix": fix,
                });
                if let Some(a) = actual_sha {
                    m["actual_digest"] = json!(a);
                }
                missing.push(m);
                let mut e = make_excluded(reason, "");
                e.as_object_mut().unwrap().remove("_fix");
                inputs_out.push(e);
            }
            Some(bytes) => {
                let Ok(text) = std::str::from_utf8(&bytes) else {
                    missing.push(json!({
                        "kind": "input", "slot": slot, "reason": "binary_input_not_supported",
                        "expected_digest": dg, "digest": dg,
                        "where": where_base,
                        "fix": "v1 的 assemble 输入只支持文本；把该二进制输入转成 UTF-8 文本或拆分后重新建单/运行",
                    }));
                    let mut e = make_excluded("binary_input_not_supported", "");
                    e.as_object_mut().unwrap().remove("_fix");
                    inputs_out.push(e);
                    continue;
                };
                let mut seg = safe_segment(&slot, "slot");
                let key = seg.to_ascii_lowercase();
                if !used_segments.insert(key) {
                    seg = format!("{seg}-{}", i + 1);
                    used_segments.insert(seg.to_ascii_lowercase());
                }
                let fname_src = uri.as_deref().and_then(|u| u.rsplit(|c| c == '/' || c == '\\').next()).unwrap_or("");
                let mut fname = safe_segment(fname_src, if kind == "text" { "input.txt" } else { "input.bin" });
                if fname.is_empty() { fname = "input.bin".to_string(); }
                let rel = format!("inputs/{seg}/{fname}");
                if fsutil::validate_rel_path(&rel).is_err() {
                    return Err(err("NF-REPRO-005", format!("生成的输入路径不安全：{rel}")));
                }
                payload.insert(rel.clone(), bytes.clone());
                inputs_json.insert(slot.clone(), text.to_string());
                inputs_out.push(json!({
                    "slot": slot,
                    "kind": kind,
                    "digest": dg,
                    "included": true,
                    "path": rel,
                    "bytes": bytes.len(),
                    "uri": uri,
                    "why": Value::Null,
                }));
            }
        }
    }
    payload.insert("inputs.json".to_string(), canon(&json!(inputs_json))?);

    // ---- 依赖闭包 missing（recipe.refs + order.gates + inventory） ----
    let from_ref = |kind: &str, id: &str, version: &str, digest: Option<&str>, from: &str| -> Value {
        json!({
            "kind": kind, "id": id, "version": version,
            "digest": match digest { Some(d) => json!(d), None => Value::Null },
            "from": from,
        })
    };
    let mut source_versions: Vec<Value> = Vec::new();
    let pack = refs.get("pack").cloned().unwrap_or(Value::Null);
    let pack_id = jstr(&pack, "id").unwrap_or("");
    let pack_ver = jstr(&pack, "version").unwrap_or("");
    let pack_tree = jstr(&pack, "tree");
    source_versions.push(from_ref("pack", pack_id, pack_ver, pack_tree, "recipe.refs.pack"));
    if let Some(proto) = refs.get("protocol") {
        source_versions.push(from_ref(
            "protocol",
            jstr(proto, "id").unwrap_or(""),
            jstr(proto, "version").unwrap_or(""),
            jstr(proto, "digest"),
            "recipe.refs.protocol",
        ));
    }
    let spec_id = refs.pointer("/spec/id").and_then(Value::as_str).or_else(|| jstr(&spec_raw, "id")).unwrap_or("");
    source_versions.push(from_ref(
        "spec",
        spec_id,
        refs.pointer("/spec/version").and_then(Value::as_str).unwrap_or(""),
        Some(&spec_digest),
        "recipe.refs.spec",
    ));
    let g_ref = refs.get("graph").cloned().unwrap_or(Value::Null);
    let graph_actual_digest = match &graph_raw {
        Some(g) => {
            let d = crate::canonical::digest_value(g)?;
            if let Some(exp) = jstr(&g_ref, "digest") {
                if exp != d {
                    return Err(err("NF-REPRO-006", format!("graph 快照 digest 与 recipe.refs.graph.digest 不符：expected {exp} actual {d}")));
                }
            }
            Some(d)
        }
        None => None,
    };
    let graph_digest_final = graph_actual_digest.clone().or_else(|| jstr(&g_ref, "digest").map(|s| s.to_string()));
    source_versions.push(from_ref(
        "graph",
        jstr(&g_ref, "id").unwrap_or(""),
        jstr(&g_ref, "version").unwrap_or(""),
        graph_digest_final.as_deref(),
        "recipe.refs.graph",
    ));
    let modules_refs = refs.get("modules").and_then(Value::as_array).cloned().unwrap_or_default();
    for (i, m) in modules_refs.iter().enumerate() {
        let id = jstr(m, "id").unwrap_or("");
        let ver = jstr(m, "version").unwrap_or("");
        let dg = jstr(m, "digest").filter(|s| !s.is_empty());
        source_versions.push(from_ref("module", id, ver, dg, &format!("recipe.refs.modules[{i}]")));
        if dg.is_none() {
            dep_missing.push(json!({
                "kind": "module", "slot": Value::Null, "reason": "dependency_unpinned",
                "expected_digest": Value::Null, "digest": Value::Null,
                "where": format!("recipe.refs.modules[{i}](id={id})"),
                "fix": "在 recipe.refs.modules 里为该模块锁定 version+digest 后重新 release/导出；不能静默用『最新版』",
            }));
        }
        if let Some(inv) = &inventory {
            if !inv_has(inv, "modules", "id", id, Some(ver), None, "digest") {
                dep_missing.push(json!({
                    "kind": "module", "slot": Value::Null, "reason": "dependency_not_in_inventory",
                    "expected_digest": dg, "digest": dg,
                    "where": format!("inventory.json#modules(id={id})"),
                    "fix": "在重建机安装与 recipe 锁定一致的模块（或把正确的 inventory 随包带入）后重跑",
                }));
            }
        }
    }
    let assets_refs = refs.get("assets").and_then(Value::as_array).cloned().unwrap_or_default();
    for (i, a) in assets_refs.iter().enumerate() {
        let key = jstr(a, "key").unwrap_or("");
        let ver = jstr(a, "version").unwrap_or("");
        let dg = jstr(a, "digest").filter(|s| !s.is_empty());
        source_versions.push(from_ref("asset", key, ver, dg, &format!("recipe.refs.assets[{i}]")));
        if dg.is_none() {
            dep_missing.push(json!({
                "kind": "asset", "slot": Value::Null, "reason": "dependency_unpinned",
                "expected_digest": Value::Null, "digest": Value::Null,
                "where": format!("recipe.refs.assets[{i}](key={key})"),
                "fix": "在 recipe.refs.assets 里为该资产锁定 version+digest 后重新 release/导出；不能静默用相近资产",
            }));
        }
        if let Some(inv) = &inventory {
            if !inv_has(inv, "assets", "key", key, Some(ver), None, "digest") {
                dep_missing.push(json!({
                    "kind": "asset", "slot": Value::Null, "reason": "dependency_not_in_inventory",
                    "expected_digest": dg, "digest": dg,
                    "where": format!("inventory.json#assets(key={key})"),
                    "fix": "在重建机安装与 recipe 锁定一致的资产（或把正确的 inventory 随包带入）后重跑",
                }));
            }
        }
    }
    if let Some(inv) = &inventory {
        if !inv_has(inv, "packs", "id", pack_id, Some(pack_ver), pack_tree, "tree") {
            dep_missing.push(json!({
                "kind": "pack", "slot": Value::Null, "reason": "dependency_not_in_inventory",
                "expected_digest": pack_tree, "digest": pack_tree,
                "where": format!("inventory.json#packs(id={pack_id}@{pack_ver})"),
                "fix": "在重建机安装与 recipe 锁定一致的 pack（id@version + tree）后重跑",
            }));
        }
        if !inv_has(inv, "recipes", "id", jstr(&recipe_raw, "id").unwrap_or(""), jstr(&recipe_raw, "version"), Some(&recipe_digest), "digest") {
            dep_missing.push(json!({
                "kind": "recipe", "slot": Value::Null, "reason": "dependency_not_in_inventory",
                "expected_digest": recipe_digest, "digest": recipe_digest,
                "where": "inventory.json#recipes",
                "fix": "在重建机安装与包内快照一致的 recipe（id@version + digest）后重跑",
            }));
        }
        for (i, g) in order.get("gates").and_then(Value::as_array).cloned().unwrap_or_default().iter().enumerate() {
            let gid = jstr(g, "id").unwrap_or("");
            if !inv_has(inv, "gates", "id", gid, None, None, "digest") {
                dep_missing.push(json!({
                    "kind": "gate", "slot": Value::Null, "reason": "dependency_not_in_inventory",
                    "expected_digest": Value::Null, "digest": Value::Null,
                    "where": format!("inventory.json#gates(id={gid})"),
                    "fix": "在重建机安装/登记 order.gates 声明的门（如 preflight）后重跑；重建不跳过 gate",
                }));
            }
            let _ = i;
        }
    }
    if inventory.is_none() && jstr(&run_json, "can_build_digest").map(|s| !s.is_empty()).unwrap_or(false) {
        let cb = jstr(&run_json, "can_build_digest").unwrap_or("");
        dep_missing.push(json!({
            "kind": "inventory", "slot": Value::Null, "reason": "inventory_not_included",
            "expected_digest": cb, "digest": cb,
            "where": "run.json.can_build_digest",
            "fix": "导出时用 --inventory 传入当时的 nf-can-build-inventory/1 快照，才能重算并核对 can_build_digest",
        }));
    }
    missing.extend(dep_missing);

    // ---- outputs：把整个 run 目录逐文件入清单（exact_bytes / canonical_json） ----
    let run_entries = fsutil::walk_files(&run_path).map_err(|e| err("NF-REPRO-005", format!("run_dir 遍历失败：{}", e.message)))?;
    let mut outputs: Vec<Value> = Vec::new();
    for e in &run_entries {
        if let Err(ve) = fsutil::validate_rel_path(&e.rel) {
            return Err(err("NF-REPRO-005", format!("run_dir 内路径不安全：{}", ve.message)));
        }
        let bytes = fs::read(&e.abs).map_err(|io| fsutil::io_error("读取 run 输出失败", &e.abs, io))?;
        let sha = sha_bytes(&bytes);
        let path = format!("outputs/{}", e.rel);
        payload.insert(path.clone(), bytes.clone());
        outputs.push(json!({
            "path": path,
            "sha256": sha,
            "bytes": bytes.len(),
            "mediaType": media_type_for(&e.rel),
            "compare_rule": compare_rule_for(&e.rel),
        }));
    }
    outputs.sort_by(|a, b| jstr(a, "path").cmp(&jstr(b, "path")));
    payload.insert("run/run.json".to_string(), canon(&run_json)?);
    payload.insert("plan.json".to_string(), canon(&plan)?);
    if let Some(l) = &lock_doc {
        payload.insert("lock.json".to_string(), canon(l)?);
    }

    let mut run_ref_manifest = json!({"run_id": run_id, "revision": revision, "run_dir": run_dir_rel});
    if let Some(ld) = run_json.get("lock_digest").and_then(Value::as_str) {
        run_ref_manifest["lock_digest"] = json!(ld);
    }
    let output_for_rebuild = match payload.get("outputs/provenance.json") {
        Some(_) => "outputs",
        None => "outputs",
    };
    let _ = output_for_rebuild;

    // ---- 组装 nf-repro.json + 摘要 ----
    let mut manifest = json!({
        "schema": BUNDLE_SCHEMA,
        "bundle_id": "",
        "source_date_epoch": epoch,
        "state": if missing.is_empty() { "complete" } else { "incomplete" },
        "order_ref": {
            "order_id": order_id,
            "revision": revision,
            "canonical_digest": order_cd,
            "frozen_digest": order_fd,
        },
        "recipe_ref": {
            "id": jstr(&recipe_raw, "id").unwrap_or(""),
            "version": jstr(&recipe_raw, "version").unwrap_or(""),
            "digest": recipe_digest,
        },
        "parameters_digest": params.digest,
        "parameters_effective": params.effective,
        "parameter_schema_digest": match &params.schema_digest { Some(s) => json!(s), None => Value::Null },
        "plan_digest": plan_digest,
        "spec_digest": spec_digest,
        "provenance_digest": provenance_digest,
        "run_ref": run_ref_manifest,
        "run_status": jstr(&run_json, "status").unwrap_or("completed"),
        "inputs": inputs_out,
        "source_versions": source_versions,
        "capability_snapshot": {
            "registry_digest": registry.get("registry_digest").cloned().unwrap_or(Value::Null),
            "registry_version": registry.get("version").cloned().unwrap_or(Value::Null),
            "tool_versions": {"nf-app-core": core_version()},
            "snapshot_path": "capability-snapshot.json",
            "snapshot_sha256": cap_sha,
        },
        "inventory_ref": inventory_ref,
        "outputs": outputs,
        "rebuild": {
            "command": REBUILD_COMMAND,
            "deterministic": "SOURCE_DATE_EPOCH",
            "expected": ["outputs"],
            "compare_rules": ["exact_bytes", "canonical_json"],
        },
        "missing": missing,
        "lock_digest": lock_manifest_digest,
        "lock_ref": lock_ref_manifest,
        "repro_digest": "",
    });
    let bid = compute_bundle_id(&manifest)?;
    manifest["bundle_id"] = json!(bid);
    let rd = compute_repro_digest(&manifest)?;
    manifest["repro_digest"] = json!(rd);
    if let Some(i) = validate(BUNDLE_SCHEMA_NAME, &manifest).into_iter().next() {
        return Err(err("NF-REPRO-011", format!("生成的 nf-repro.json 未过 nf-repro-bundle/1 自检：{}（path={}）", i.message, i.path)));
    }
    let state_complete = missing.is_empty();
    let manifest_bytes = canon(&manifest)?;
    payload.insert("nf-repro.json".to_string(), manifest_bytes.clone());
    let crate_doc = build_crate(&manifest, &payload, epoch);
    let crate_bytes = canon(&crate_doc)?;
    payload.insert("ro-crate-metadata.json".to_string(), crate_bytes);

    // ---- 写盘：data/ payload + BagIt tag 文件 + 清单 ----
    let out_path = PathBuf::from(out_s);
    write_payload(&out_path, &payload)?;

    let mut data_entries: BTreeMap<String, String> = BTreeMap::new();
    for (rel, bytes) in &payload {
        data_entries.insert(format!("data/{rel}"), sha_bytes(bytes));
    }
    let manifest_txt = manifest_text(&data_entries);
    fsutil::write_bytes(&out_path.join("manifest-sha256.txt"), manifest_txt.as_bytes())?;
    let bagit_text = "BagIt-Version: 1.0\nTag-File-Character-Encoding: UTF-8\n";
    fsutil::write_bytes(&out_path.join("bagit.txt"), bagit_text.as_bytes())?;
    let bag_info = format!(
        "Source-Organization: NinFenz\nNF-Order-Id: {order_id}\nNF-Revision: {revision}\nNF-Bundle-Id: {}\nNF-Repro-Digest: {}\nSource-Date-Epoch: {epoch}\nBag-Software-Agent: nf-app-core/{}\n",
        jstr(&manifest, "bundle_id").unwrap_or(""),
        jstr(&manifest, "repro_digest").unwrap_or(""),
        core_version()
    );
    fsutil::write_bytes(&out_path.join("bag-info.txt"), bag_info.as_bytes())?;
    let mut tag_entries: BTreeMap<String, String> = BTreeMap::new();
    tag_entries.insert("bag-info.txt".to_string(), sha_bytes(bag_info.as_bytes()));
    tag_entries.insert("bagit.txt".to_string(), sha_bytes(bagit_text.as_bytes()));
    tag_entries.insert("manifest-sha256.txt".to_string(), sha_bytes(manifest_txt.as_bytes()));
    fsutil::write_bytes(&out_path.join("tagmanifest-sha256.txt"), manifest_text(&tag_entries).as_bytes())?;

    normalize_mtimes(&out_path, epoch);

    // ---- 自检：写出的包必须通过 verify（incomplete 允许仅缺 missing） ----
    let report = verify_report(&out_path);
    let bag_valid = report.get("bag_valid").and_then(Value::as_bool).unwrap_or(false);
    let crate_valid = report.get("crate_valid").and_then(Value::as_bool).unwrap_or(false);
    let bundle_valid = report.get("bundle_valid").and_then(Value::as_bool).unwrap_or(false);
    if !bag_valid || !crate_valid || !bundle_valid || (state_complete && report.get("ok").and_then(Value::as_bool) != Some(true)) {
        let first = report
            .get("divergences")
            .and_then(Value::as_array)
            .and_then(|a| a.first())
            .cloned()
            .unwrap_or(Value::Null);
        return Err(err(
            "NF-REPRO-011",
            format!(
                "导出自检失败：bag_valid={bag_valid} crate_valid={crate_valid} bundle_valid={bundle_valid} 首条={}",
                short(&first)
            ),
        ));
    }

    let mut result = manifest.clone();
    result["bundle_dir"] = json!(out_s);
    result["ok"] = json!(state_complete);
    result["written"] = json!(true);
    Ok((0, result))
}
