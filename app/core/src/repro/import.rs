//! V6-10 导入：验证 → 把一单（order/recipe/spec/graph/inventory/run 快照 + 整包）装进全新 data_root。
//! 幂等：目标文件已存在且字节相同 → no-op；不同 → NF-REPRO-008（绝不覆盖）。不读写包目录本身。

use super::common::*;
use super::verify::verify_report;
use crate::error::{CoreError, OpOutcome};
use crate::fsutil;
use crate::ops::req_str;
use crate::schema::validate;
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};

pub struct Staged {
    pub order_id: String,
    pub revision: i64,
    pub order_path: String,
    pub recipe_path: String,
    pub spec_path: String,
    pub run_dir: String,
    pub bundle_store: String,
    pub files: Vec<String>,
}

fn ensure_root(root: &Path) -> Result<(), CoreError> {
    if root.exists() {
        let md = fs::symlink_metadata(root).map_err(|e| fsutil::io_error("读取 root 失败", root, e))?;
        if fsutil::is_link_like(&md) {
            return Err(err("NF-REPRO-005", format!("--root 不能是符号链接/联接：{}", root.display())));
        }
        if !md.is_dir() {
            return Err(err("NF-REPRO-008", format!("--root 已存在且不是目录：{}", root.display())));
        }
    } else {
        fs::create_dir_all(root).map_err(|e| fsutil::io_error("创建 root 失败", root, e))?;
    }
    Ok(())
}

fn join_parts(root: &Path, parts: &[&str]) -> PathBuf {
    let mut p = root.to_path_buf();
    for part in parts {
        for seg in part.split('/') {
            if !seg.is_empty() {
                p.push(seg);
            }
        }
    }
    p
}

fn rel_of(target: &Path, root: &Path) -> String {
    let rel = target.strip_prefix(root).unwrap_or(target);
    rel.components()
        .map(|c| c.as_os_str().to_string_lossy().to_string())
        .collect::<Vec<_>>()
        .join("/")
}

/// 把已校验的复现包装进 root。返回安装布局；调用方需先验证且 missing 为空。
pub fn materialize(bundle: &Path, root: &Path, manifest: &Value) -> Result<Staged, CoreError> {
    ensure_root(root)?;
    let reg_digest = manifest.pointer("/capability_snapshot/registry_digest").and_then(Value::as_str).unwrap_or("");
    let _ = reg_digest;
    let order_id = manifest.pointer("/order_ref/order_id").and_then(Value::as_str).unwrap_or("").to_string();
    let bundle_id = manifest.get("bundle_id").and_then(Value::as_str).unwrap_or("").to_string();
    let revision = manifest.pointer("/order_ref/revision").and_then(Value::as_i64).unwrap_or(1);

    let mut files: Vec<String> = Vec::new();
    let mut install = |target: PathBuf, bytes: &[u8]| -> Result<(), CoreError> {
        let shown = rel_of(&target, root);
        install_file(&target, bytes, &shown)?;
        files.push(shown);
        Ok(())
    };

    // 1) order 快照（最终、带 run 引用）
    let order_bytes = fs::read(payload_path(bundle, "order.json"))
        .map_err(|e| fsutil::io_error("读取 order.json 失败", &payload_path(bundle, "order.json"), e))?;
    let order_target = join_parts(root, &["orders", &format!("{order_id}.json")]);
    install(order_target.clone(), &order_bytes)?;

    // 2) recipe / spec / graph / inventory 快照
    let recipe_bytes = fs::read(payload_path(bundle, "recipe/recipe.json"))
        .map_err(|e| fsutil::io_error("读取 recipe 快照失败", &payload_path(bundle, "recipe/recipe.json"), e))?;
    let recipe_doc = read_json_file(&payload_path(bundle, "recipe/recipe.json"))?;
    let recipe_id = recipe_doc.get("id").and_then(Value::as_str).unwrap_or("recipe").to_string();
    let recipe_target = join_parts(root, &["recipes", &format!("{}.json", safe_segment(&recipe_id, "recipe"))]);
    install(recipe_target.clone(), &recipe_bytes)?;

    let spec_bytes = fs::read(payload_path(bundle, "spec.json"))
        .map_err(|e| fsutil::io_error("读取 spec 快照失败", &payload_path(bundle, "spec.json"), e))?;
    let spec_doc = read_json_file(&payload_path(bundle, "spec.json"))?;
    let spec_id = spec_doc.get("id").and_then(Value::as_str).unwrap_or("spec").to_string();
    let spec_target = join_parts(root, &["specs", &format!("{}.json", safe_segment(&spec_id, "spec"))]);
    install(spec_target.clone(), &spec_bytes)?;

    if payload_path(bundle, "graph.json").is_file() {
        let graph_bytes = fs::read(payload_path(bundle, "graph.json"))
            .map_err(|e| fsutil::io_error("读取 graph 快照失败", &payload_path(bundle, "graph.json"), e))?;
        let graph_doc = read_json_file(&payload_path(bundle, "graph.json"))?;
        let graph_id = graph_doc.get("graph").and_then(|g| g.get("id")).and_then(Value::as_str)
            .or_else(|| graph_doc.get("id").and_then(Value::as_str))
            .unwrap_or("graph")
            .to_string();
        let graph_target = join_parts(root, &["graphs", &format!("{}.json", safe_segment(&graph_id, "graph"))]);
        install(graph_target, &graph_bytes)?;
    }
    if payload_path(bundle, "inventory.json").is_file() {
        let inv_bytes = fs::read(payload_path(bundle, "inventory.json"))
            .map_err(|e| fsutil::io_error("读取 inventory 快照失败", &payload_path(bundle, "inventory.json"), e))?;
        let inv_target = join_parts(root, &["inventory.json"]);
        install(inv_target, &inv_bytes)?;
    }

    // 3) run 快照：runs/<order_id>/<run_key>/...（run_ref.run_dir 的尾段）
    let run_dir_rel = manifest.pointer("/run_ref/run_dir").and_then(Value::as_str).unwrap_or("");
    let run_key = safe_segment(run_dir_rel.rsplit('/').next().unwrap_or("run"), "run");
    let run_target_root = join_parts(root, &["runs", &order_id, &run_key]);
    // 用 bundle/data 直接遍历（payload_path(bundle, "") 可能带尾分隔，这里显式拼）。
    let data_root = bundle.join("data");
    for e in fsutil::walk_files(&data_root)? {
        if let Some(rest) = e.rel.strip_prefix("outputs/") {
            let target = join_parts(&run_target_root, &[rest]);
            let bytes = fs::read(&e.abs).map_err(|io| fsutil::io_error("读取 run 输出失败", &e.abs, io))?;
            install(target, &bytes)?;
        }
    }

    // 4) 整包存档：<root>/repro/<bundle_id>/（原样字节；含 tag 文件）
    let bundle_store = join_parts(root, &["repro", &bundle_id]);
    for e in fsutil::walk_files(bundle)? {
        let bytes = fs::read(&e.abs).map_err(|io| fsutil::io_error("读取复现包文件失败", &e.abs, io))?;
        let target = join_parts(&bundle_store, &[&e.rel]);
        install(target, &bytes)?;
    }

    files.sort();
    files.dedup();
    Ok(Staged {
        order_id,
        revision,
        order_path: order_target.display().to_string(),
        recipe_path: recipe_target.display().to_string(),
        spec_path: spec_target.display().to_string(),
        run_dir: run_target_root.display().to_string(),
        bundle_store: bundle_store.display().to_string(),
        files,
    })
}

pub fn repro_import_op(req: &Value) -> OpOutcome {
    let bundle_s = req_str(req, "bundle_dir")?;
    let root_s = req_str(req, "root")?;
    let bundle = Path::new(bundle_s);
    let root = Path::new(root_s);
    let report = verify_report(bundle);
    let bag_valid = report.get("bag_valid").and_then(Value::as_bool).unwrap_or(false);
    let crate_valid = report.get("crate_valid").and_then(Value::as_bool).unwrap_or(false);
    let bundle_valid = report.get("bundle_valid").and_then(Value::as_bool).unwrap_or(false);
    if !bag_valid || !crate_valid || !bundle_valid {
        let first = report
            .get("divergences")
            .and_then(Value::as_array)
            .and_then(|a| a.first())
            .cloned()
            .unwrap_or(Value::Null);
        return Err(err("NF-REPRO-001", format!("复现包校验失败，拒绝导入：{}", short(&first))));
    }
    let missing = report.get("missing").and_then(Value::as_array).cloned().unwrap_or_default();
    if !missing.is_empty() {
        let slots: Vec<String> = missing
            .iter()
            .map(|m| {
                let kind = m.get("kind").and_then(Value::as_str).unwrap_or("?");
                let slot = m.get("slot").and_then(Value::as_str).unwrap_or("-");
                format!("{kind}:{slot}:{}", m.get("reason").and_then(Value::as_str).unwrap_or("?"))
            })
            .collect();
        return Err(CoreError::new("NF-REPRO-004")
            .with_message(format!("复现包不完整（missing {} 项），拒绝导入：{}", missing.len(), slots.join(", ")))
            .with_fix("按 missing[].fix 补齐后重新导出完整包；不要接受缺件的近似结果"));
    }
    if !paths_disjoint(bundle, root) {
        return Err(CoreError::new("NF-REPRO-008")
            .with_message("导入目标 root 与复现包目录互不包含（包不能被写进自己，也不能把 root 放在包内）")
            .with_fix("把 --root 指向与包目录并列的全新空目录"));
    }
    let manifest = read_json_file(&payload_path(bundle, "nf-repro.json"))?;
    let staged = materialize(bundle, root, &manifest)?;
    let result = json!({
        "schema": "nf-repro-import/1",
        "ok": true,
        "bundle_id": manifest.get("bundle_id").cloned().unwrap_or(Value::Null),
        "repro_digest": manifest.get("repro_digest").cloned().unwrap_or(Value::Null),
        "order_id": staged.order_id,
        "revision": staged.revision,
        "root": root_s,
        "order_path": staged.order_path,
        "recipe_path": staged.recipe_path,
        "spec_path": staged.spec_path,
        "run_dir": staged.run_dir,
        "bundle_store": staged.bundle_store,
        "files": staged.files,
    });
    if let Some(i) = validate(IMPORT_SCHEMA_NAME, &result).into_iter().next() {
        return Err(err("NF-REPRO-011", format!("nf-repro-import/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, result))
}
