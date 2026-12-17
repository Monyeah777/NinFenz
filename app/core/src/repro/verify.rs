//! V6-10 只读验证：BagIt 逐文件校验 + RO-Crate 实体闭包 + nf-repro 字段/digest/引用交叉核对。

use super::common::*;
use crate::error::{CoreError, OpOutcome};
use crate::fsutil;
use crate::ops::req_str;
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::Path;

pub fn repro_verify_op(req: &Value) -> OpOutcome {
    let dir = req_str(req, "dir")?;
    let root = Path::new(dir);
    let md = fs::symlink_metadata(root).map_err(|e| fsutil::io_error("复现包目录不存在/不可读", root, e))?;
    if fsutil::is_link_like(&md) || !md.is_dir() {
        return Err(err("NF-E-004", format!("复现包路径不是普通目录：{dir}")));
    }
    let report = verify_report(root);
    let issues = validate(VERIFY_SCHEMA_NAME, &report);
    if !issues.is_empty() {
        return Err(err(
            "NF-REPRO-011",
            format!("nf-repro-verify/1 自检失败：{}", crate::schema::first_issue_text(&issues)),
        ));
    }
    Ok((0, report))
}

fn push_div(
    v: &mut Vec<Value>,
    stage: &str,
    code: &str,
    path: impl Into<String>,
    message: impl Into<String>,
    fix: &str,
    expected: Option<Value>,
    actual: Option<Value>,
) {
    let mut m = json!({
        "code": code,
        "stage": stage,
        "path": path.into(),
        "message": message.into(),
        "fix": fix,
    });
    if let Some(e) = expected {
        m["expected"] = e;
    }
    if let Some(a) = actual {
        m["actual"] = a;
    }
    v.push(m);
}

fn finish(
    bag: Vec<Value>,
    crate_d: Vec<Value>,
    bundle: Vec<Value>,
    missing: Vec<Value>,
    bundle_id: Value,
    repro_digest: Value,
    state: Value,
    outputs: Vec<Value>,
) -> Value {
    let bag_valid = bag.is_empty();
    let crate_valid = crate_d.is_empty();
    let bundle_valid = bundle.is_empty();
    let mut divergences: Vec<Value> = Vec::new();
    divergences.extend(bag);
    divergences.extend(crate_d);
    divergences.extend(bundle);
    if !missing.is_empty() {
        divergences.push(json!({
            "code": "NF-REPRO-004",
            "stage": "bundle",
            "path": "$.missing",
            "message": format!("复现包不完整：missing[] 有 {} 项（fail-closed，拒绝重建）", missing.len()),
            "fix": "按 missing[].fix 补齐后重新导出完整包；不要接受近似结果"
        }));
    }
    let ok = bag_valid && crate_valid && bundle_valid && missing.is_empty() && divergences.is_empty();
    json!({
        "schema": "nf-repro-verify/1",
        "ok": ok,
        "verdict": if ok { "pass" } else { "fail" },
        "bag_valid": bag_valid,
        "crate_valid": crate_valid,
        "bundle_valid": bundle_valid,
        "bundle_id": bundle_id,
        "repro_digest": repro_digest,
        "state": state,
        "missing": missing,
        "outputs": outputs,
        "divergences": divergences,
    })
}

fn arr<'a>(v: &'a Value, k: &str) -> &'a [Value] {
    v.get(k).and_then(Value::as_array).map(|a| a.as_slice()).unwrap_or(&[])
}

fn payload_text(root: &Path, rel: &str) -> Option<String> {
    fs::read_to_string(payload_path(root, rel)).ok()
}

fn payload_json(root: &Path, rel: &str) -> Result<Value, CoreError> {
    read_json_file(&payload_path(root, rel))
}

fn check_str(divs: &mut Vec<Value>, got: Option<&str>, want: Option<&str>, path: &str, what: &str) {
    if let (Some(w), Some(g)) = (want, got) {
        if w != g {
            push_div(
                divs,
                "bundle",
                "NF-REPRO-006",
                path,
                format!("{what} 不一致：expected {w} actual {g}"),
                "不要用相近版本替代；用与快照一致的源重新导出或重建",
                Some(json!(w)),
                Some(json!(g)),
            );
        }
    }
}

pub fn verify_report(root: &Path) -> Value {
    let mut bag: Vec<Value> = Vec::new();
    let mut crate_d: Vec<Value> = Vec::new();
    let mut bundle: Vec<Value> = Vec::new();
    let mut missing: Vec<Value> = Vec::new();
    let mut bundle_id = Value::Null;
    let mut repro_digest = Value::Null;
    let mut state = Value::Null;
    let mut verify_outputs: Vec<Value> = Vec::new();

    // ---- 1. 安全遍历（symlink / hardlink / 设备 / 路径语法在 walk_files 里 fail-closed） ----
    let entries = match fsutil::walk_files(root) {
        Ok(e) => e,
        Err(e) => {
            push_div(
                &mut bag,
                "bag",
                "NF-REPRO-005",
                e.path.clone().unwrap_or_else(|| "$".to_string()),
                e.message.clone(),
                "只接受标准 BagIt 形状的普通文件与相对 POSIX 路径；重新导出，不要补链接",
                None,
                None,
            );
            return finish(bag, crate_d, bundle, missing, bundle_id, repro_digest, state, verify_outputs);
        }
    };

    let lim = crate::limits::limits();
    let mut file_info: BTreeMap<String, (u64, String)> = BTreeMap::new();
    let mut seen_fold: BTreeMap<String, String> = BTreeMap::new();
    let mut total: u64 = 0;
    for e in &entries {
        total = total.saturating_add(e.size);
        let fold = e.rel.to_lowercase();
        if let Some(prev) = seen_fold.insert(fold, e.rel.clone()) {
            if prev != e.rel {
                push_div(
                    &mut bag,
                    "bag",
                    "NF-REPRO-005",
                    e.rel.clone(),
                    format!("路径大小写冲突：{prev} 与 {}", e.rel),
                    "包内路径必须大小写唯一（跨平台可搬）；重新导出",
                    Some(json!(prev)),
                    Some(json!(e.rel)),
                );
            }
        }
        if e.size > lim.pack_max_file_bytes {
            push_div(
                &mut bag,
                "bag",
                "NF-REPRO-005",
                e.rel.clone(),
                format!("单文件 {} 字节超过上限 {}", e.size, lim.pack_max_file_bytes),
                "拆小输入/输出或提高显式上限并记录；默认 fail-closed",
                None,
                None,
            );
        }
        match fs::read(&e.abs) {
            Ok(bytes) => {
                let sha = sha_bytes(&bytes);
                file_info.insert(e.rel.clone(), (bytes.len() as u64, sha));
            }
            Err(io) => {
                push_div(
                    &mut bag,
                    "bag",
                    "NF-E-004",
                    e.rel.clone(),
                    format!("读取文件失败：{io}"),
                    "检查文件权限/完整性后重试",
                    None,
                    None,
                );
            }
        }
    }
    if entries.len() as u64 > lim.pack_max_items {
        push_div(
            &mut bag,
            "bag",
            "NF-REPRO-005",
            "$",
            format!("文件数 {} 超过上限 {}", entries.len(), lim.pack_max_items),
            "拆分或提高显式上限并记录；默认 fail-closed",
            None,
            None,
        );
    }
    if total > lim.pack_max_total_bytes {
        push_div(
            &mut bag,
            "bag",
            "NF-REPRO-005",
            "$",
            format!("包总字节 {total} 超过上限 {}", lim.pack_max_total_bytes),
            "拆分或提高显式上限并记录；默认 fail-closed",
            None,
            None,
        );
    }

    // ---- 2. BagIt 必备文件与 bagit.txt ----
    for need in ["bagit.txt", "bag-info.txt", "manifest-sha256.txt", "tagmanifest-sha256.txt"] {
        if !file_info.contains_key(need) {
            push_div(
                &mut bag,
                "bag",
                "NF-REPRO-001",
                need,
                format!("BagIt 缺少必备 tag 文件：{need}"),
                "按 RFC 8493 BagIt 形状重新导出；不要手工补清单",
                None,
                None,
            );
        }
    }
    if !root.join("data").is_dir() {
        push_div(
            &mut bag,
            "bag",
            "NF-REPRO-001",
            "data/",
            "BagIt 缺少 payload 目录 data/",
            "按 BagIt 形状重新导出",
            None,
            None,
        );
    }
    if let Some(text) = fs::read_to_string(root.join("bagit.txt")).ok() {
        let lines: Vec<String> = text
            .lines()
            .map(|l| l.trim_end_matches('\r').to_string())
            .filter(|l| !l.is_empty())
            .collect();
        let want = ["BagIt-Version: 1.0", "Tag-File-Character-Encoding: UTF-8"];
        if lines.len() != 2 || lines[0] != want[0] || lines[1] != want[1] {
            push_div(
                &mut bag,
                "bag",
                "NF-REPRO-001",
                "bagit.txt",
                "bagit.txt 必须恰好两行：BagIt-Version: 1.0 / Tag-File-Character-Encoding: UTF-8",
                "按 RFC 8493 BagIt 1.0 重新导出；不要手改 bagit.txt",
                Some(json!(want.join("\n"))),
                Some(json!(lines.join("\n"))),
            );
        }
    }

    // ---- 3. manifest-sha256.txt 覆盖 data/ 下每个 payload 文件 ----
    let mut manifest_hashes: BTreeSet<String> = BTreeSet::new();
    if let Some(text) = fs::read_to_string(root.join("manifest-sha256.txt")).ok() {
        let (map, _bad, errs) = parse_checksum_manifest(&text, true);
        for e in &errs {
            push_div(
                &mut bag,
                "bag",
                "NF-REPRO-001",
                "manifest-sha256.txt",
                e.clone(),
                "按 BagIt 清单格式重新导出（<64hex> 两个空格 data/<rel>）",
                None,
                None,
            );
        }
        for (rel, sha) in &map {
            manifest_hashes.insert(rel.clone());
            match file_info.get(rel) {
                None => push_div(
                    &mut bag,
                    "bag",
                    "NF-REPRO-001",
                    rel.clone(),
                    format!("manifest 列出的 payload 文件不存在：{rel}"),
                    "从原始复现包恢复该文件；找不到则重新导出",
                    Some(json!(sha)),
                    None,
                ),
                Some((size, actual)) if actual != sha => push_div(
                    &mut bag,
                    "bag",
                    "NF-REPRO-001",
                    rel.clone(),
                    format!(
                        "payload 摘要不符：{rel}（expected sha256={sha} actual sha256={actual} size={size}）"
                    ),
                    "文件被改动或截断；从原始包恢复或重新导出，不要接受改过的 payload",
                    Some(json!({"sha256": sha})),
                    Some(json!({"sha256": actual, "bytes": size})),
                ),
                _ => {}
            }
        }
        for rel in file_info.keys() {
            if rel.starts_with("data/") && !manifest_hashes.contains(rel) {
                push_div(
                    &mut bag,
                    "bag",
                    "NF-REPRO-001",
                    rel.clone(),
                    format!("payload 文件未被 manifest 覆盖：{rel}"),
                    "多出的文件会被视为篡改；移除并重新导出",
                    None,
                    Some(json!(file_info.get(rel).map(|x| x.1.clone()).unwrap_or_default())),
                );
            }
        }
    }

    // ---- 4. tagmanifest-sha256.txt 覆盖除自身外的全部 tag 文件 ----
    let mut tag_hashes: BTreeSet<String> = BTreeSet::new();
    if let Some(text) = fs::read_to_string(root.join("tagmanifest-sha256.txt")).ok() {
        let (map, _bad, errs) = parse_checksum_manifest(&text, false);
        for e in &errs {
            push_div(
                &mut bag,
                "bag",
                "NF-REPRO-001",
                "tagmanifest-sha256.txt",
                e.clone(),
                "按 BagIt tagmanifest 格式重新导出（不覆盖 data/ 与自身）",
                None,
                None,
            );
        }
        for (rel, sha) in &map {
            tag_hashes.insert(rel.clone());
            match file_info.get(rel) {
                None => push_div(
                    &mut bag,
                    "bag",
                    "NF-REPRO-001",
                    rel.clone(),
                    format!("tagmanifest 列出的 tag 文件不存在：{rel}"),
                    "恢复 tag 文件或重新导出",
                    Some(json!(sha)),
                    None,
                ),
                Some((size, actual)) if actual != sha => push_div(
                    &mut bag,
                    "bag",
                    "NF-REPRO-001",
                    rel.clone(),
                    format!(
                        "tag 文件摘要不符：{rel}（expected sha256={sha} actual sha256={actual} size={size}）"
                    ),
                    "tag 文件被改动；从原始包恢复或重新导出",
                    Some(json!({"sha256": sha})),
                    Some(json!({"sha256": actual, "bytes": size})),
                ),
                _ => {}
            }
        }
        for rel in file_info.keys() {
            if !rel.starts_with("data/") && rel != "tagmanifest-sha256.txt" && !tag_hashes.contains(rel) {
                push_div(
                    &mut bag,
                    "bag",
                    "NF-REPRO-001",
                    rel.clone(),
                    format!("tag 文件未被 tagmanifest 覆盖：{rel}"),
                    "多出的 tag 文件会被视为篡改；移除并重新导出",
                    None,
                    None,
                );
            }
        }
    }

    let bag_info = fs::read_to_string(root.join("bag-info.txt"))
        .map(|t| parse_bag_info(&t))
        .unwrap_or_default();
    for k in ["Source-Organization", "NF-Order-Id", "NF-Revision", "NF-Bundle-Id", "NF-Repro-Digest", "Source-Date-Epoch"] {
        if !bag_info.contains_key(k) {
            push_div(
                &mut bag,
                "bag",
                "NF-REPRO-001",
                "bag-info.txt",
                format!("bag-info.txt 缺字段：{k}"),
                "重新导出（bag-info 必须带 Source-Organization/NF-Order-Id/NF-Revision/NF-Bundle-Id/NF-Repro-Digest/Source-Date-Epoch）",
                None,
                None,
            );
        }
    }

    // ---- 5. nf-repro.json：schema、自摘要、各快照交叉核对 ----
    let manifest: Option<Value> = match payload_json(root, "nf-repro.json") {
        Ok(v) => {
            let issues = validate(BUNDLE_SCHEMA_NAME, &v);
            for i in &issues {
                let p = i.path.strip_prefix('$').unwrap_or(&i.path).to_string();
                push_div(
                    &mut bundle,
                    "bundle",
                    "NF-REPRO-001",
                    format!("$.nf-repro{p}"),
                    format!("nf-repro.json 不满足 nf-repro-bundle/1：{}", i.message),
                    "重新导出生成合法的 nf-repro.json；不要手改清单",
                    None,
                    None,
                );
            }
            if let Some(id) = v.get("bundle_id").and_then(Value::as_str) {
                bundle_id = json!(id);
            }
            if let Some(d) = v.get("repro_digest").and_then(Value::as_str) {
                repro_digest = json!(d);
            }
            if let Some(st) = v.get("state").and_then(Value::as_str) {
                state = json!(st);
            }
            if let Some(arr) = v.get("missing").and_then(Value::as_array) {
                missing = arr.clone();
            }
            Some(v)
        }
        Err(e) => {
            push_div(
                &mut bundle,
                "bundle",
                "NF-REPRO-001",
                "data/nf-repro.json",
                format!("缺 data/nf-repro.json 或不是合法 JSON：{}", e.message),
                "按 nf-repro-bundle/1 重新导出",
                None,
                None,
            );
            None
        }
    };

    let mut run_status_str: Option<String> = None;
    if let Some(m) = &manifest {

        // bag-info ↔ nf-repro
        check_str(&mut bundle,
            bag_info.get("NF-Order-Id").map(String::as_str),
            m.pointer("/order_ref/order_id").and_then(Value::as_str),
            "bag-info.txt#NF-Order-Id",
            "NF-Order-Id",
        );
        check_str(&mut bundle,
            bag_info.get("NF-Bundle-Id").map(String::as_str),
            m.get("bundle_id").and_then(Value::as_str),
            "bag-info.txt#NF-Bundle-Id",
            "NF-Bundle-Id",
        );
        check_str(&mut bundle,
            bag_info.get("NF-Repro-Digest").map(String::as_str),
            m.get("repro_digest").and_then(Value::as_str),
            "bag-info.txt#NF-Repro-Digest",
            "NF-Repro-Digest",
        );
        let want_rev = m.pointer("/order_ref/revision").and_then(Value::as_i64).map(|n| n.to_string());
        check_str(&mut bundle,
            bag_info.get("NF-Revision").map(String::as_str),
            want_rev.as_deref(),
            "bag-info.txt#NF-Revision",
            "NF-Revision",
        );
        let want_epoch = m.get("source_date_epoch").and_then(Value::as_i64).map(|n| n.to_string());
        check_str(&mut bundle,
            bag_info.get("Source-Date-Epoch").map(String::as_str),
            want_epoch.as_deref(),
            "bag-info.txt#Source-Date-Epoch",
            "Source-Date-Epoch",
        );

        // 自摘要
        match compute_bundle_id(m) {
            Ok(calc) => {
                if m.get("bundle_id").and_then(Value::as_str) != Some(calc.as_str()) {
                    push_div(
                        &mut bundle,
                        "bundle",
                        "NF-REPRO-006",
                        "$.bundle_id",
                        format!("bundle_id 不能由 source_date_epoch + 核心引用 + 输出清单复算：expected {calc} actual {}", m.get("bundle_id").unwrap_or(&Value::Null)),
                        "重新导出；bundle_id 必须由包内字段确定性生成",
                        Some(json!(calc)),
                        m.get("bundle_id").cloned(),
                    );
                }
            }
            Err(e) => push_div(&mut bundle, "bundle", "NF-REPRO-006", "$.bundle_id", format!("bundle_id 复算失败：{}", e.message), "检查清单字段类型", None, None),
        }
        match compute_repro_digest(m) {
            Ok(calc) => {
                if m.get("repro_digest").and_then(Value::as_str) != Some(calc.as_str()) {
                    push_div(
                        &mut bundle,
                        "bundle",
                        "NF-REPRO-006",
                        "$.repro_digest",
                        format!("repro_digest 不能复算（不含时间的 canonical 摘要）：expected {calc} actual {}", m.get("repro_digest").unwrap_or(&Value::Null)),
                        "重新导出；repro_digest 必须由包内字段确定性生成",
                        Some(json!(calc)),
                        m.get("repro_digest").cloned(),
                    );
                }
            }
            Err(e) => push_div(&mut bundle, "bundle", "NF-REPRO-006", "$.repro_digest", format!("repro_digest 复算失败：{}", e.message), "检查清单字段类型", None, None),
        }

        // state ↔ missing
        let want_state = if missing.is_empty() { "complete" } else { "incomplete" };
        if m.get("state").and_then(Value::as_str) != Some(want_state) {
            push_div(
                &mut bundle,
                "bundle",
                "NF-REPRO-004",
                "$.state",
                format!("state 与 missing[] 不一致：missing={} 应为 {want_state}", missing.len()),
                "缺件必须如实标 incomplete；不要手改 state",
                Some(json!(want_state)),
                m.get("state").cloned(),
            );
        }
        for (i, item) in missing.iter().enumerate() {
            if item.get("expected_digest") != item.get("digest") {
                push_div(
                    &mut bundle,
                    "bundle",
                    "NF-REPRO-001",
                    format!("$.missing[{i}]"),
                    "missing 项 expected_digest 与 digest 必须一致（兼容字段）",
                    "重新导出生成一致的 missing 记录",
                    item.get("expected_digest").cloned(),
                    item.get("digest").cloned(),
                );
            }
        }

        // ---- order.json ----
        let order = match payload_json(root, "order.json") {
            Ok(v) => Some(v),
            Err(e) => {
                push_div(&mut bundle, "bundle", "NF-REPRO-006", "data/order.json", format!("缺 order.json 或不是合法 JSON：{}", e.message), "重新导出；order 快照必须随包携带", None, None);
                None
            }
        };
        if let Some(order) = &order {
            let issues = crate::production_order::check_invariants(order);
            if let Some(i) = issues.first() {
                push_div(&mut bundle, "bundle", "NF-REPRO-006", format!("order.json{}", i.path.trim_start_matches('$')), format!("order 快照不满足 nf-production-order/1 不变量：{}", i.message), "从原始已释放单快照恢复；不要手改 order.json", None, None);
            }
            if let Ok(cd) = crate::canonical::digest_value(order) {
                if m.pointer("/order_ref/canonical_digest").and_then(Value::as_str) != Some(cd.as_str()) {
                    push_div(&mut bundle, "bundle", "NF-REPRO-006", "$.order_ref.canonical_digest", format!("order_ref.canonical_digest 与 order.json 的 canonical 摘要不符：actual {cd}"), "不要手改 order 快照或引用；重新导出", m.pointer("/order_ref/canonical_digest").cloned(), Some(json!(cd)));
                }
            }
            if let Ok(fd) = crate::production_order::frozen_digest(order) {
                if m.pointer("/order_ref/frozen_digest").and_then(Value::as_str) != Some(fd.as_str()) {
                    push_div(&mut bundle, "bundle", "NF-REPRO-006", "$.order_ref.frozen_digest", format!("order_ref.frozen_digest 与 order.json 的冻结内容摘要不符：actual {fd}"), "不要手改 order 快照或引用；重新导出", m.pointer("/order_ref/frozen_digest").cloned(), Some(json!(fd)));
                }
            }
            check_str(&mut bundle, order.get("id").and_then(Value::as_str), m.pointer("/order_ref/order_id").and_then(Value::as_str), "order.json#id", "order.id");
            if order.get("revision").and_then(Value::as_i64) != m.pointer("/order_ref/revision").and_then(Value::as_i64) {
                push_div(&mut bundle, "bundle", "NF-REPRO-006", "$.order_ref.revision", "order_ref.revision 与 order.json 不一致", "重新导出", m.pointer("/order_ref/revision").cloned(), order.get("revision").cloned());
            }
            if order.get("state").and_then(Value::as_str) != Some("released") {
                push_div(&mut bundle, "bundle", "NF-REPRO-006", "order.json#state", "复现包只能由 released 生产单快照构成", "先 release 再 run 后导出", None, order.get("state").cloned());
            }
            check_str(&mut bundle,
                order.pointer("/recipe/id").and_then(Value::as_str),
                m.pointer("/recipe_ref/id").and_then(Value::as_str),
                "order.json#recipe.id",
                "order.recipe.id",
            );
            check_str(&mut bundle,
                order.pointer("/recipe/version").and_then(Value::as_str),
                m.pointer("/recipe_ref/version").and_then(Value::as_str),
                "order.json#recipe.version",
                "order.recipe.version",
            );
            check_str(&mut bundle,
                order.pointer("/recipe/digest").and_then(Value::as_str),
                m.pointer("/recipe_ref/digest").and_then(Value::as_str),
                "order.json#recipe.digest",
                "order.recipe.digest",
            );
        }

        // ---- recipe + parameters ----
        let recipe = match payload_json(root, "recipe/recipe.json") {
            Ok(v) => Some(v),
            Err(e) => {
                push_div(&mut bundle, "bundle", "NF-REPRO-006", "data/recipe/recipe.json", format!("缺 recipe 快照或不是合法 JSON：{}", e.message), "重新导出；recipe 快照必须随包携带", None, None);
                None
            }
        };
        let mut params_ok = false;
        if let Some(recipe) = &recipe {
            let issues = validate("nf-recipe", recipe);
            if let Some(i) = issues.first() {
                push_div(&mut bundle, "bundle", "NF-REPRO-006", format!("recipe.json{}", i.path.trim_start_matches('$')), format!("recipe 快照不满足 nf-recipe/1：{}", i.message), "从原始 recipe 恢复；不要手改", None, None);
            }
            if let Ok(d) = crate::canonical::digest_value(recipe) {
                if m.pointer("/recipe_ref/digest").and_then(Value::as_str) != Some(d.as_str()) {
                    push_div(&mut bundle, "bundle", "NF-REPRO-006", "$.recipe_ref.digest", format!("recipe_ref.digest 与 recipe 快照 canonical 摘要不符：actual {d}"), "不要用相近版本替代；重新导出", m.pointer("/recipe_ref/digest").cloned(), Some(json!(d)));
                }
            }
            check_str(&mut bundle, recipe.get("id").and_then(Value::as_str), m.pointer("/recipe_ref/id").and_then(Value::as_str), "recipe.json#id", "recipe.id");
            check_str(&mut bundle, recipe.get("version").and_then(Value::as_str), m.pointer("/recipe_ref/version").and_then(Value::as_str), "recipe.json#version", "recipe.version");
            check_str(&mut bundle, recipe.get("id").and_then(Value::as_str), m.pointer("/recipe_ref/id").and_then(Value::as_str), "recipe.json#id", "recipe.id");
            if let Some(order) = &order {
                match compute_params(recipe, order) {
                    Ok(pi) => {
                        params_ok = true;
                        if m.get("parameters_effective") != Some(&pi.effective) {
                            push_div(&mut bundle, "bundle", "NF-REPRO-009", "$.parameters_effective", "parameters_effective 与 recipe.parameter_schema + order.parameters 复算结果不同", "按 recipe.parameter_schema 修正参数后重新导出；不能静默近似", Some(pi.effective.clone()), m.get("parameters_effective").cloned());
                        }
                        if m.get("parameters_digest").and_then(Value::as_str) != Some(pi.digest.as_str()) {
                            push_div(&mut bundle, "bundle", "NF-REPRO-009", "$.parameters_digest", format!("parameters_digest 与 effective 参数复算不符：actual {}", pi.digest), "重新导出；parameters_digest 必须由 effective 参数 canonical 摘要生成", m.get("parameters_digest").cloned(), Some(json!(pi.digest)));
                        }
                        let want_schema = match &pi.schema_digest { Some(s) => json!(s), None => Value::Null };
                        if m.get("parameter_schema_digest") != Some(&want_schema) {
                            push_div(&mut bundle, "bundle", "NF-REPRO-009", "$.parameter_schema_digest", "parameter_schema_digest 与 recipe.parameter_schema 复算不符", "重新导出；参数 schema 变了要重新确认参数，不能沿用旧值", Some(want_schema), m.get("parameter_schema_digest").cloned());
                        }
                    }
                    Err(e) => push_div(&mut bundle, "bundle", e.code.as_str(), e.path.clone().unwrap_or_else(|| "$.parameters".to_string()), e.message.clone(), &e.fix, None, None),
                }
            }
        }
        let _ = params_ok;

        // ---- spec / plan / run / provenance ----
        if let Some(spec) = payload_json(root, "spec.json").ok() {
            if let Ok(d) = crate::canonical::digest_value(&spec) {
                if m.get("spec_digest").and_then(Value::as_str) != Some(d.as_str()) {
                    push_div(&mut bundle, "bundle", "NF-REPRO-006", "$.spec_digest", format!("spec_digest 与 spec.json canonical 摘要不符：actual {d}"), "重新导出；不要用相近 spec", m.get("spec_digest").cloned(), Some(json!(d)));
                }
            }
            let issues = validate("nf-md-spec", &spec);
            if let Some(i) = issues.first() {
                push_div(&mut bundle, "bundle", "NF-REPRO-006", format!("spec.json{}", i.path.trim_start_matches('$')), format!("spec 快照不满足 nf-md-spec/1：{}", i.message), "从原始 spec 恢复；不要手改", None, None);
            }
            if let Some(meta) = payload_json(root, "outputs/result.meta.json").ok() {
                check_str(&mut bundle, meta.get("spec_digest").and_then(Value::as_str), m.get("spec_digest").and_then(Value::as_str), "result.meta.json#spec_digest", "result.meta.spec_digest");
            }
        } else {
            push_div(&mut bundle, "bundle", "NF-REPRO-006", "data/spec.json", "缺 spec 快照或不是合法 JSON", "重新导出；spec 快照必须随包携带", None, None);
        }

        let plan = payload_json(root, "plan.json").ok();
        if let Some(plan) = &plan {
            if let Ok(d) = crate::canonical::digest_value(plan) {
                if m.get("plan_digest").and_then(Value::as_str) != Some(d.as_str()) {
                    push_div(&mut bundle, "bundle", "NF-REPRO-006", "$.plan_digest", format!("plan_digest 与 plan.json canonical 摘要不符：actual {d}"), "重新导出；rebuild 必须用记录的同一份 plan", m.get("plan_digest").cloned(), Some(json!(d)));
                }
            }
        } else {
            push_div(&mut bundle, "bundle", "NF-REPRO-006", "data/plan.json", "缺 plan 快照或不是合法 JSON", "重新导出", None, None);
        }

        let run_json = payload_json(root, "outputs/run.json").ok();
        if let Some(run) = &run_json {
            let issues = validate("nf-run-state", run);
            if let Some(i) = issues.first() {
                push_div(&mut bundle, "bundle", "NF-REPRO-006", format!("outputs/run.json{}", i.path.trim_start_matches('$')), format!("run 快照不满足 nf-run/1：{}", i.message), "重新导出；不要手改 run.json", None, None);
            }
            check_str(&mut bundle, run.get("run_id").and_then(Value::as_str), m.pointer("/run_ref/run_id").and_then(Value::as_str), "run.json#run_id", "run_id");
            check_str(&mut bundle, run.get("plan_digest").and_then(Value::as_str), m.get("plan_digest").and_then(Value::as_str), "run.json#plan_digest", "run.plan_digest");
            check_str(&mut bundle,
                run.get("status").and_then(Value::as_str),
                m.get("run_status").and_then(Value::as_str),
                "run.json#status",
                "run.status",
            );
            check_str(&mut bundle,
                run.pointer("/order_ref/order_id").and_then(Value::as_str),
                m.pointer("/order_ref/order_id").and_then(Value::as_str),
                "run.json#order_ref.order_id",
                "run.order_ref.order_id",
            );
            if run.pointer("/order_ref/revision").and_then(Value::as_i64) != m.pointer("/order_ref/revision").and_then(Value::as_i64) {
                push_div(&mut bundle, "bundle", "NF-REPRO-006", "run.json#order_ref.revision", "run.order_ref.revision 与 order_ref.revision 不一致", "重新导出", m.pointer("/order_ref/revision").cloned(), run.pointer("/order_ref/revision").cloned());
            }
            run_status_str = run.get("status").and_then(Value::as_str).map(|s| s.to_string());
            if run.get("status").and_then(Value::as_str) != Some("completed") {
                push_div(&mut bundle, "bundle", "NF-REPRO-006", "run.json#status", "复现包只接受 completed 的运行快照（v1）", "用完成的运行重新导出", Some(json!("completed")), run.get("status").cloned());
            }
        } else {
            push_div(&mut bundle, "bundle", "NF-REPRO-006", "data/outputs/run.json", "缺 run 快照或不是合法 JSON", "重新导出", None, None);
        }
        // ---- V6-16 运行锁：lock_digest 进 manifest/run.json，lock.json + lock_ref 可复算；篡改/缺件 fail-closed ----
        let manifest_lock_digest = m.get("lock_digest").and_then(Value::as_str).filter(|s| !s.is_empty()).map(|s| s.to_string());
        if let Some(rr_ld) = m.pointer("/run_ref/lock_digest").and_then(Value::as_str) {
            if m.get("lock_digest").and_then(Value::as_str) != Some(rr_ld) {
                push_div(&mut bundle, "bundle", "NF-LOCK-009", "$.run_ref.lock_digest", "manifest.run_ref.lock_digest 与 manifest.lock_digest 不一致", "重新导出；同一 run 的锁摘要必须一致", Some(json!(rr_ld)), m.get("lock_digest").cloned());
            }
        }
        match &manifest_lock_digest {
            Some(ld) => {
                if let Some(run) = &run_json {
                    check_str(&mut bundle, run.get("lock_digest").and_then(Value::as_str), Some(ld.as_str()), "run.json#lock_digest", "run.lock_digest");
                }
                match payload_json(root, "lock.json") {
                    Ok(l) => {
                        let (computed, self_issues) = crate::run_lock::lock_self_issues(&l);
                        for i in self_issues {
                            let code = i.get("code").and_then(Value::as_str).unwrap_or("NF-LOCK-001");
                            let path = i.get("path").and_then(Value::as_str).unwrap_or("$");
                            push_div(&mut bundle, "bundle", code, format!("lock.json#{}", path.trim_start_matches("$.")), i.get("message").and_then(Value::as_str).unwrap_or("运行锁自检失败"), i.get("fix").and_then(Value::as_str).unwrap_or("重新导出/按锁修复"), i.get("expected").cloned(), i.get("actual").cloned());
                        }
                        if computed.as_deref() != Some(ld.as_str()) {
                            push_div(&mut bundle, "bundle", "NF-LOCK-002", "lock.json#lock_digest", format!("lock.json 复算 lock_digest 与 manifest.lock_digest 不符：expected {ld} actual {}", computed.clone().unwrap_or_default()), "恢复原 lock.json；旧单必须按旧锁重建，不得替换为最新", Some(json!(ld)), computed.clone().map(Value::String));
                        }
                        check_str(&mut bundle, l.pointer("/order_ref/order_id").and_then(Value::as_str), m.pointer("/order_ref/order_id").and_then(Value::as_str), "lock.json#order_ref.order_id", "lock.order_ref.order_id");
                        if l.pointer("/order_ref/revision").and_then(Value::as_i64) != m.pointer("/order_ref/revision").and_then(Value::as_i64) {
                            push_div(&mut bundle, "bundle", "NF-LOCK-009", "lock.json#order_ref.revision", "lock.order_ref.revision 与 manifest.order_ref.revision 不一致", "重新导出或恢复原锁；不得把旧 revision 的锁用于新 revision", m.pointer("/order_ref/revision").cloned(), l.pointer("/order_ref/revision").cloned());
                        }
                        if let Ok(prov) = payload_json(root, "outputs/provenance.json") {
                            if let Some(pcd) = prov.pointer("/order_ref/canonical_digest").and_then(Value::as_str) {
                                if l.pointer("/order_ref/canonical_digest").and_then(Value::as_str) != Some(pcd) {
                                    push_div(&mut bundle, "bundle", "NF-LOCK-009", "lock.json#order_ref.canonical_digest", "lock.order_ref.canonical_digest 与 provenance.order_ref（run 前 order 快照）不一致", "恢复原锁或从原单重新导出；锁契约与 provenance 同源", Some(json!(pcd)), l.pointer("/order_ref/canonical_digest").cloned());
                                }
                            }
                        }
                    }
                    Err(_) => push_div(&mut bundle, "bundle", "NF-LOCK-010", "data/lock.json", "manifest.lock_digest 非空但缺 lock.json 或不是合法 JSON", "从原 run 重新导出；缺旧锁时不得伪造/重解析最新", Some(json!(ld)), None),
                }
                match m.get("lock_ref").filter(|v| v.is_object()) {
                    Some(lr) => {
                        if lr.get("digest").and_then(Value::as_str) != Some(ld.as_str()) {
                            push_div(&mut bundle, "bundle", "NF-LOCK-009", "$.lock_ref.digest", "manifest.lock_ref.digest 与 manifest.lock_digest 不一致", "重新导出", Some(json!(ld)), lr.get("digest").cloned());
                        }
                        let want = lr.get("sha256").and_then(Value::as_str).unwrap_or("");
                        match file_info.get("data/lock.json") {
                            Some((_, got)) if got == want => {}
                            Some((_, got)) => push_div(&mut bundle, "bundle", "NF-LOCK-013", "data/lock.json", format!("lock.json 字节摘要与 manifest.lock_ref.sha256 不符（被改/被换）：expected {want} actual {got}"), "恢复原 lock.json；不接受被修改的锁", Some(json!(want)), Some(json!(got))),
                            None => push_div(&mut bundle, "bundle", "NF-LOCK-010", "data/lock.json", "manifest.lock_ref 指向的 data/lock.json 不存在", "从原 run 重新导出", Some(json!(want)), None),
                        }
                    }
                    None => push_div(&mut bundle, "bundle", "NF-LOCK-009", "$.lock_ref", "manifest.lock_digest 非空但缺 lock_ref", "重新导出；锁摘要必须可由包内 lock.json 字节复算", None, None),
                }
            }
            None => {
                if run_json.as_ref().and_then(|r| r.get("lock_digest")).and_then(Value::as_str).is_some() {
                    push_div(&mut bundle, "bundle", "NF-LOCK-009", "$.lock_digest", "run.json 记录了 lock_digest，但 manifest.lock_digest 为空（不允许丢掉锁引用冒充旧包）", "重新导出；若为旧 run 无锁，run.json 也不应有 lock_digest", None, run_json.as_ref().and_then(|r| r.get("lock_digest")).cloned());
                }
                if m.get("lock_ref").map(|v| !v.is_null()).unwrap_or(false) {
                    push_div(&mut bundle, "bundle", "NF-LOCK-009", "$.lock_ref", "manifest.lock_digest 为空但 lock_ref 非空", "重新导出", None, None);
                }
            }
        }
        // run/run.json 必须与 outputs/run.json 字节一致；plan.json 同理
        for (a, b) in [("data/run/run.json", "data/outputs/run.json"), ("data/plan.json", "data/outputs/plan.json")] {
            match (file_info.get(a), file_info.get(b)) {
                (Some((_, sa)), Some((_, sb))) => {
                    if sa != sb {
                        push_div(&mut bundle, "bundle", "NF-REPRO-001", a, format!("{a} 与 {b} 不一致（同一快照的两次落点必须同字节）"), "重新导出；不要分别改两份快照", Some(json!(sb)), Some(json!(sa)));
                    }
                }
                (None, _) => push_div(&mut bundle, "bundle", "NF-REPRO-001", a, format!("缺少快照文件 {a}"), "重新导出", None, None),
                _ => {}
            }
        }
        // provenance
        match payload_json(root, "outputs/provenance.json") {
            Ok(prov) => {
                check_str(&mut bundle, prov.get("provenance_digest").and_then(Value::as_str), m.get("provenance_digest").and_then(Value::as_str), "provenance.json#provenance_digest", "provenance_digest");
                if let (Some(order), Some(run_dir_rel)) = (&order, m.pointer("/run_ref/run_dir").and_then(Value::as_str)) {
                    match derive_pre_run_order(order, run_dir_rel) {
                        Some((pre, _, _)) => {
                            let pre_cd = crate::canonical::digest_value(&pre).ok();
                            let pre_fd = crate::production_order::frozen_digest(&pre).ok();
                            let p_cd = prov.pointer("/order_ref/canonical_digest").and_then(Value::as_str);
                            let p_fd = prov.pointer("/order_ref/frozen_digest").and_then(Value::as_str);
                            if pre_cd.as_deref() != p_cd || pre_fd.as_deref() != p_fd {
                                push_div(&mut bundle, "bundle", "NF-REPRO-006", "$.provenance.order_ref", "无法由最终 order 快照反推出 assemble 当时的 pre-run order（provenance.order_ref 对不上，重建不能逐字节复现 provenance.json）", "重新从原单导出；v1 只支持最新 run 且 release 后未再改其它字段", Some(json!({"canonical_digest": p_cd, "frozen_digest": p_fd})), Some(json!({"canonical_digest": pre_cd, "frozen_digest": pre_fd})));
                            }
                        }
                        None => push_div(&mut bundle, "bundle", "NF-REPRO-006", "$.provenance.order_ref", "无法从 order 快照定位本次 run 的 pre-run 状态（run 必须是最新且末条 history=run_recorded）", "重新导出；v1 只支持最新 run", None, None),
                    }
                }
            }
            Err(e) => push_div(&mut bundle, "bundle", "NF-REPRO-006", "data/outputs/provenance.json", format!("缺 provenance 快照或不是合法 JSON：{}", e.message), "用带 --spec/--inputs 的运行重新导出", None, None),
        }

        // ---- inputs[] / inputs.json / inputs/ payload ----
        let inputs_map: BTreeMap<String, String> = match payload_json(root, "inputs.json") {
            Ok(v) => match v.as_object() {
                Some(o) => {
                    let mut m2 = BTreeMap::new();
                    for (k, val) in o {
                        match val.as_str() {
                            Some(s) => { m2.insert(k.clone(), s.to_string()); }
                            None => push_div(&mut bundle, "bundle", "NF-REPRO-001", format!("$.inputs.json.{k}"), "inputs.json 的值必须是字符串", "重新导出", None, None),
                        }
                    }
                    m2
                }
                None => {
                    push_div(&mut bundle, "bundle", "NF-REPRO-001", "data/inputs.json", "inputs.json 顶层必须是对象（slot→text）", "重新导出", None, None);
                    BTreeMap::new()
                }
            },
            Err(e) => {
                push_div(&mut bundle, "bundle", "NF-REPRO-001", "data/inputs.json", format!("缺 inputs.json 或不是合法 JSON：{}", e.message), "重新导出", None, None);
                BTreeMap::new()
            }
        };
        let mut declared_inputs: BTreeSet<String> = BTreeSet::new();
        let mut included_slots: BTreeSet<String> = BTreeSet::new();
        let mut missing_input_slots: BTreeSet<String> = BTreeSet::new();
        for mi in &missing {
            if mi.get("kind").and_then(Value::as_str) == Some("input") {
                if let Some(s) = mi.get("slot").and_then(Value::as_str) {
                    missing_input_slots.insert(s.to_string());
                }
            }
        }
        for (i, inp) in arr(m, "inputs").iter().enumerate() {
            let slot = inp.get("slot").and_then(Value::as_str).unwrap_or("");
            let included = inp.get("included").and_then(Value::as_bool).unwrap_or(false);
            let digest = inp.get("digest").and_then(Value::as_str);
            if included {
                included_slots.insert(slot.to_string());
                let path = inp.get("path").and_then(Value::as_str).unwrap_or("");
                if !path.starts_with("inputs/") {
                    push_div(&mut bundle, "bundle", "NF-REPRO-001", format!("$.inputs[{i}].path"), format!("included 输入的 path 必须位于 inputs/ 之下：{path}"), "重新导出", None, None);
                    continue;
                }
                if fsutil::validate_rel_path(path).is_err() {
                    push_div(&mut bundle, "bundle", "NF-REPRO-005", format!("$.inputs[{i}].path"), format!("输入路径不安全：{path}"), "重新导出；拒绝绝对/../反斜杠路径", None, None);
                    continue;
                }
                declared_inputs.insert(path.to_string());
                let full = format!("data/{path}");
                match file_info.get(&full) {
                    None => push_div(&mut bundle, "bundle", "NF-REPRO-001", full.clone(), format!("included 输入的 payload 文件不存在：{full}"), "从原始包恢复该输入文件，或重新导出", digest.map(|d| json!(d)), None),
                    Some((size, sha)) => {
                        if digest != Some(sha.as_str()) || inp.get("bytes").and_then(Value::as_u64) != Some(*size) {
                            push_div(&mut bundle, "bundle", "NF-REPRO-001", full.clone(), format!("输入摘要/字节数与声明不符：{slot} expected {} actual {sha} size={size}", digest.unwrap_or("")), "不要用相近内容替代输入；重新导出并核对 digest", digest.map(|d| json!(d)), Some(json!({"sha256": sha, "bytes": size})));
                        }
                    }
                }
                match inputs_map.get(slot) {
                    None => push_div(&mut bundle, "bundle", "NF-REPRO-001", format!("$.inputs.json.{slot}"), format!("included 输入 {slot} 缺 inputs.json 文本（assemble 重建需要）"), "重新导出", None, None),
                    Some(txt) => {
                        let thumb = sha_bytes(txt.as_bytes());
                        if digest != Some(thumb.as_str()) {
                            push_div(&mut bundle, "bundle", "NF-REPRO-001", format!("$.inputs.json.{slot}"), format!("inputs.json 中 {slot} 的文本摘要与输入 digest 不符：expected {} actual {thumb}", digest.unwrap_or("")), "重新导出；inputs.json 必须与 order.inputs.digest 一致", digest.map(|d| json!(d)), Some(json!(thumb)));
                        }
                        if let Ok(bytes) = fs::read(payload_path(root, path)) {
                            if bytes != txt.as_bytes() {
                                push_div(&mut bundle, "bundle", "NF-REPRO-001", full.clone(), format!("输入文件与 inputs.json 文本不一致：{slot}"), "重新导出", None, None);
                            }
                        }
                    }
                }
            } else {
                if !missing_input_slots.contains(slot) {
                    push_div(&mut bundle, "bundle", "NF-REPRO-001", format!("$.inputs[{i}]"), format!("included=false 的输入 {slot} 必须进入 missing[]（reason+fix）"), "缺件要显式声明；重新导出", None, None);
                }
                if inp.get("path").map(|v| !v.is_null()).unwrap_or(false) || inp.get("bytes").map(|v| !v.is_null()).unwrap_or(false) {
                    push_div(&mut bundle, "bundle", "NF-REPRO-001", format!("$.inputs[{i}]"), format!("included=false 的输入 {slot} 的 path/bytes 必须为 null"), "重新导出", None, None);
                }
            }
        }
        for key in inputs_map.keys() {
            if !included_slots.contains(key) {
                push_div(&mut bundle, "bundle", "NF-REPRO-001", format!("$.inputs.json.{key}"), format!("inputs.json 含未声明为 included 的槽位：{key}"), "重新导出；inputs.json 只能含 included 输入", None, None);
            }
        }
        for rel in file_info.keys() {
            if let Some(rest) = rel.strip_prefix("data/inputs/") {
                let p = format!("inputs/{rest}");
                if !declared_inputs.contains(&p) {
                    push_div(&mut bundle, "bundle", "NF-REPRO-001", rel.clone(), format!("未声明的 inputs/ payload 文件：{rel}"), "重新导出；inputs/ 下不能有清单外的文件", None, None);
                }
            }
        }

        // ---- outputs[] 与 data/outputs/ 全文件对账 ----
        let mut declared_outputs: BTreeSet<String> = BTreeSet::new();
        for (i, out) in arr(m, "outputs").iter().enumerate() {
            let path = out.get("path").and_then(Value::as_str).unwrap_or("");
            let exp_sha = out.get("sha256").and_then(Value::as_str);
            let exp_bytes = out.get("bytes").and_then(Value::as_u64);
            let rule = out.get("compare_rule").and_then(Value::as_str);
            let full = format!("data/{path}");
            let valid_path = path.starts_with("outputs/") && fsutil::validate_rel_path(path).is_ok();
            if !valid_path {
                push_div(&mut bundle, "bundle", "NF-REPRO-005", format!("$.outputs[{i}].path"), format!("输出路径不安全/不在 outputs/ 下：{path}"), "重新导出；输出必须位于 outputs/ 的 POSIX 相对路径", None, None);
                continue;
            }
            let rel = path.strip_prefix("outputs/").unwrap_or(path).to_string();
            declared_outputs.insert(rel.clone());
            match file_info.get(&full) {
                None => {
                    verify_outputs.push(json!({"path": path, "state": "missing", "expected_sha256": exp_sha, "expected_bytes": exp_bytes, "actual_sha256": Value::Null, "actual_bytes": Value::Null, "compare_rule": rule}));
                    push_div(&mut bundle, "bundle", "NF-REPRO-001", full.clone(), format!("声明的输出文件不在 payload：{path}"), "从原始包恢复输出或重新导出；不要接受缺输出的包", exp_sha.map(|s| json!(s)), None);
                }
                Some((size, sha)) => {
                    let matched = exp_sha == Some(sha.as_str()) && exp_bytes == Some(*size);
                    verify_outputs.push(json!({"path": path, "state": if matched { "matched" } else { "differs" }, "expected_sha256": exp_sha, "expected_bytes": exp_bytes, "actual_sha256": sha, "actual_bytes": size, "compare_rule": rule}));
                    if !matched {
                        push_div(&mut bundle, "bundle", "NF-REPRO-001", full.clone(), format!("输出摘要/字节数与声明不符：{path} expected sha256={} bytes={} actual sha256={sha} bytes={size}", exp_sha.unwrap_or(""), exp_bytes.map(|n| n.to_string()).unwrap_or_default()), "输出被改动/截断；重新导出，不要接受改过的输出", Some(json!({"sha256": exp_sha, "bytes": exp_bytes})), Some(json!({"sha256": sha, "bytes": size})));
                    }
                }
            }
        }
        for rel in file_info.keys() {
            if let Some(rest) = rel.strip_prefix("data/outputs/") {
                if !declared_outputs.contains(rest) {
                    let path = format!("outputs/{rest}");
                    let (size, sha) = file_info.get(rel).cloned().unwrap_or((0, String::new()));
                    verify_outputs.push(json!({"path": path, "state": "extra", "expected_sha256": Value::Null, "expected_bytes": Value::Null, "actual_sha256": sha, "actual_bytes": size, "compare_rule": Value::Null}));
                    push_div(&mut bundle, "bundle", "NF-REPRO-001", rel.clone(), format!("outputs/ 下存在未在 outputs[] 声明的文件：{rel}"), "多出的输出也是偏差；重新导出完整清单", None, Some(json!({"sha256": sha, "bytes": size})));
                }
            }
        }

        // ---- category snapshot（依赖闭包：capability/tool 版本与 digest） ----
        match payload_json(root, "capability-snapshot.json") {
            Ok(cap) => {
                let cap_sha = file_info.get("data/capability-snapshot.json").map(|x| x.1.clone()).unwrap_or_default();
                let cs = m.get("capability_snapshot").cloned().unwrap_or(Value::Null);
                check_str(&mut bundle, Some(cap.get("schema").and_then(Value::as_str).unwrap_or("")), Some("nf-capability-registry/1"), "capability-snapshot.json#schema", "capability snapshot schema");
                check_str(&mut bundle, cap_sha.as_str().into(), cs.get("snapshot_sha256").and_then(Value::as_str), "capability-snapshot.json#sha256", "capability snapshot sha256");
                check_str(&mut bundle, cap.get("registry_digest").and_then(Value::as_str), cs.get("registry_digest").and_then(Value::as_str), "capability-snapshot.json#registry_digest", "registry_digest");
                check_str(&mut bundle, cap.get("version").and_then(Value::as_str), cs.get("registry_version").and_then(Value::as_str), "capability-snapshot.json#version", "registry_version");
                let mut body = cap.as_object().cloned().unwrap_or_default();
                body.remove("registry_digest");
                match crate::canonical::digest_value(&Value::Object(body)) {
                    Ok(calc) => {
                        if cap.get("registry_digest").and_then(Value::as_str) != Some(calc.as_str()) {
                            push_div(&mut bundle, "bundle", "NF-REPRO-006", "capability-snapshot.json#registry_digest", format!("能力快照 registry_digest 不能复算：expected {calc} actual {}", cap.get("registry_digest").unwrap_or(&Value::Null)), "重新导出；能力摘要必须覆盖快照内容", Some(json!(calc)), cap.get("registry_digest").cloned());
                        }
                    }
                    Err(e) => push_div(&mut bundle, "bundle", "NF-REPRO-006", "capability-snapshot.json#registry_digest", format!("能力快照无法 canonical 化：{}", e.message), "重新导出", None, None),
                }
                let issues = validate("nf-capability-registry", &cap);
                if let Some(i) = issues.first() {
                    push_div(&mut bundle, "bundle", "NF-REPRO-006", format!("capability-snapshot.json{}", i.path.trim_start_matches('$')), format!("能力快照不满足 nf-capability-registry/1：{}", i.message), "重新导出", None, None);
                }
                let has_tool = cs.pointer("/tool_versions/nf-app-core").and_then(Value::as_str).map(|s| !s.is_empty()).unwrap_or(false);
                if !has_tool {
                    push_div(&mut bundle, "bundle", "NF-REPRO-006", "$.capability_snapshot.tool_versions", "capability_snapshot.tool_versions 缺 nf-app-core 版本声明", "重新导出；tool_versions 是环境声明，不能为空", None, None);
                }
                let _ = run_status_str.clone();
            }
            Err(e) => push_div(&mut bundle, "bundle", "NF-REPRO-006", "data/capability-snapshot.json", format!("缺能力快照或不是合法 JSON：{}", e.message), "重新导出；能力快照必须随包携带", None, None),
        }

        // ---- source_versions：spec 的 digest 必须对上（依赖锁快照） ----
        let svers = arr(m, "source_versions");
        if svers.is_empty() {
            push_div(&mut bundle, "bundle", "NF-REPRO-006", "$.source_versions", "source_versions 为空：缺依赖闭包快照", "重新导出；pack/graph/spec/modules/assets 的版本与 digest 必须快照", None, None);
        } else if let Some(specd) = m.get("spec_digest").and_then(Value::as_str) {
            let ok_spec = svers.iter().any(|sv| sv.get("kind").and_then(Value::as_str) == Some("spec") && sv.get("digest").and_then(Value::as_str) == Some(specd));
            if !ok_spec {
                push_div(&mut bundle, "bundle", "NF-REPRO-006", "$.source_versions", "source_versions 里没有与 spec_digest 一致的 spec 快照", "重新导出；依赖闭包必须包含 spec 版本与 digest", Some(json!(specd)), None);
            }
        }
    }

    // ---- 6. RO-Crate 元数据（独立于 nf-repro 的实体闭包） ----
    crate_d.extend(check_crate(root, &file_info));

    finish(bag, crate_d, bundle, missing, bundle_id, repro_digest, state, verify_outputs)
}

fn check_crate(root: &Path, file_info: &BTreeMap<String, (u64, String)>) -> Vec<Value> {
    let mut d: Vec<Value> = Vec::new();
    let meta = match read_json_file(&payload_path(root, "ro-crate-metadata.json")) {
        Ok(v) => v,
        Err(e) => {
            push_div(&mut d, "crate", "NF-REPRO-001", "data/ro-crate-metadata.json", format!("缺 RO-Crate metadata 或不是合法 JSON：{}", e.message), "重新导出；data/ro-crate-metadata.json 必须存在且是合法 JSON-LD", None, None);
            return d;
        }
    };
    let Some(graph) = meta.get("@graph").and_then(Value::as_array) else {
        push_div(&mut d, "crate", "NF-REPRO-001", "ro-crate-metadata.json#@graph", "RO-Crate metadata 缺 @graph 数组", "重新导出；RO-Crate 需要 @graph 实体图", None, None);
        return d;
    };
    let mut nodes: BTreeMap<String, Value> = BTreeMap::new();
    for (i, node) in graph.iter().enumerate() {
        let Some(id) = node.get("@id").and_then(Value::as_str) else {
            push_div(&mut d, "crate", "NF-REPRO-001", format!("@graph[{i}]"), "RO-Crate 实体缺 @id", "重新导出；每个实体必须有 @id", None, None);
            continue;
        };
        if nodes.insert(id.to_string(), node.clone()).is_some() {
            push_div(&mut d, "crate", "NF-REPRO-001", id.to_string(), format!("RO-Crate @id 重复：{id}"), "重新导出；实体 id 必须唯一", None, None);
        }
    }
    let has_type = |node: &Value, ty: &str| -> bool {
        match node.get("@type") {
            Some(Value::String(s)) => s == ty,
            Some(Value::Array(a)) => a.iter().any(|x| x.as_str() == Some(ty)),
            _ => false,
        }
    };
    let Some(root_ds) = nodes.get("./") else {
        push_div(&mut d, "crate", "NF-REPRO-001", "./", "RO-Crate 缺 Root Data Entity（@id=./）", "重新导出；Root Dataset 是必需实体", None, None);
        return d;
    };
    if !has_type(root_ds, "Dataset") {
        push_div(&mut d, "crate", "NF-REPRO-001", "./", "Root Data Entity 的 @type 必须是 Dataset", "重新导出", None, None);
    }
    let Some(meta_node) = nodes.get("ro-crate-metadata.json") else {
        push_div(&mut d, "crate", "NF-REPRO-001", "ro-crate-metadata.json", "RO-Crate 缺 metadata descriptor 实体（@id=ro-crate-metadata.json）", "重新导出；descriptor 必须声明 conformsTo/about", None, None);
        return d;
    };
    // conformsTo（descriptor 或 Root Dataset）必须声明 RO-Crate 1.2
    let ct_text = |n: &Value| -> String {
        let v = n.get("conformsTo").cloned().unwrap_or(Value::Null);
        v.to_string()
    };
    let ct = format!("{} {}", ct_text(meta_node), ct_text(root_ds));
    if !(ct.contains("ro/crate/1.2") || ct.contains("ro-crate/1.2") || ct.contains("ro/crate/1.2/")) {
        push_div(&mut d, "crate", "NF-REPRO-001", "ro-crate-metadata.json#conformsTo", "RO-Crate metadata 缺 conformsTo RO-Crate 1.2", "重新导出；descriptor 必须 conformsTo RO-Crate 1.2", None, None);
    }
    if meta_node.get("about").is_none() {
        push_div(&mut d, "crate", "NF-REPRO-001", "ro-crate-metadata.json#about", "RO-Crate metadata descriptor 缺 about（→ ./）", "重新导出；descriptor 必须 about Root Data Entity", None, None);
    }
    if root_ds.get("license").is_none() {
        push_div(&mut d, "crate", "NF-REPRO-001", "./#license", "RO-Crate Root Data Entity 缺 license", "重新导出；Root Dataset 必须声明 license", None, None);
    }
    if !nodes.values().any(|n| has_type(n, "SoftwareApplication")) {
        push_div(&mut d, "crate", "NF-REPRO-001", "@graph", "RO-Crate 缺 SoftwareApplication 实体（工具版本）", "重新导出；需要 SoftwareApplication（name/softwareVersion）", None, None);
    }
    // 引用闭包：所有 {"@id": x} 引用必须指向 @graph 中的实体，无悬空
    fn collect_refs(v: &Value, out: &mut Vec<String>) {
        match v {
            Value::Object(m) => {
                if let Some(id) = m.get("@id").and_then(Value::as_str) {
                    if m.len() == 1 {
                        out.push(id.to_string());
                        return;
                    }
                }
                for (k, val) in m {
                    if k == "@id" {
                        continue;
                    }
                    collect_refs(val, out);
                }
            }
            Value::Array(a) => {
                for x in a {
                    collect_refs(x, out);
                }
            }
            _ => {}
        }
    }
    let mut refs: Vec<String> = Vec::new();
    for node in graph {
        collect_refs(node, &mut refs);
    }
    let mut dangling: BTreeSet<String> = BTreeSet::new();
    for r in &refs {
        if !nodes.contains_key(r) {
            dangling.insert(r.clone());
        }
    }
    for r in &dangling {
        push_div(&mut d, "crate", "NF-REPRO-001", r.clone(), format!("RO-Crate @id 悬空（引用指向不存在的实体）：{r}"), "重新导出；所有 @id 必须在 @graph 可解析", None, None);
    }

    // File 实体 ↔ payload 文件（metadata descriptor 自身除外）
    let mut payload_files: BTreeMap<String, (u64, String)> = BTreeMap::new();
    for (rel, meta2) in file_info {
        if let Some(stripped) = rel.strip_prefix("data/") {
            if stripped == "ro-crate-metadata.json" {
                continue;
            }
            payload_files.insert(stripped.to_string(), meta2.clone());
        }
    }
    let mut file_node_ids: BTreeSet<String> = BTreeSet::new();
    for (rel, (size, sha)) in &payload_files {
        match nodes.get(rel) {
            None => push_div(&mut d, "crate", "NF-REPRO-001", rel.clone(), format!("payload 文件缺 RO-Crate File 实体：{rel}"), "重新导出；每个 payload 都需要 File 实体（name/contentSize/sha256）", Some(json!({"sha256": sha, "bytes": size})), None),
            Some(n) => {
                file_node_ids.insert(rel.clone());
                if !has_type(n, "File") {
                    push_div(&mut d, "crate", "NF-REPRO-001", rel.clone(), format!("RO-Crate 实体 {rel} 的 @type 必须是 File"), "重新导出", None, None);
                }
                let name = rel.rsplit('/').next().unwrap_or(rel);
                if n.get("name").and_then(Value::as_str) != Some(name) {
                    push_div(&mut d, "crate", "NF-REPRO-001", rel.clone(), format!("RO-Crate File 实体 {rel} 的 name 应为 {name}"), "重新导出", Some(json!(name)), n.get("name").cloned());
                }
                if n.get("sha256").and_then(Value::as_str) != Some(sha.as_str()) {
                    push_div(&mut d, "crate", "NF-REPRO-001", rel.clone(), format!("RO-Crate File 实体 {rel} 的 sha256 与 payload 不符"), "重新导出；metadata 必须与 payload 字节对账", Some(json!(sha)), n.get("sha256").cloned());
                }
                if n.get("contentSize").and_then(Value::as_u64) != Some(*size) {
                    push_div(&mut d, "crate", "NF-REPRO-001", rel.clone(), format!("RO-Crate File 实体 {rel} 的 contentSize 与 payload 字节数不符"), "重新导出", Some(json!(size)), n.get("contentSize").cloned());
                }
            }
        }
    }
    for (id, node) in &nodes {
        if has_type(node, "File") && !file_node_ids.contains(id) {
            push_div(&mut d, "crate", "NF-REPRO-001", id.clone(), format!("RO-Crate File 实体指向不存在的 payload 文件：{id}"), "重新导出；File 实体必须逐一对应真实 payload 文件", None, None);
        }
    }
    // CreateAction
    let actions: Vec<&Value> = nodes.values().filter(|n| has_type(n, "CreateAction")).collect();
    if actions.is_empty() {
        push_div(&mut d, "crate", "NF-REPRO-001", "@graph", "RO-Crate 缺 CreateAction 实体（做法/动作）", "重新导出；需要 CreateAction（agent/object/result）", None, None);
    } else {
        let mut action_ok = false;
        for a in &actions {
            let agent_id = a.pointer("/agent/@id").and_then(Value::as_str);
            let agent_ok = agent_id
                .and_then(|id| nodes.get(id))
                .map(|n| has_type(n, "SoftwareApplication"))
                .unwrap_or(false);
            let mut results: Vec<String> = Vec::new();
            match a.get("result") {
                Some(Value::Array(arr)) => {
                    for x in arr {
                        if let Some(id) = x.get("@id").and_then(Value::as_str) {
                            results.push(id.to_string());
                        }
                    }
                }
                Some(x) => {
                    if let Some(id) = x.get("@id").and_then(Value::as_str) {
                        results.push(id.to_string());
                    }
                }
                None => {}
            }
            let result_ok = !results.is_empty() && results.iter().all(|id| nodes.contains_key(id));
            if agent_ok && result_ok {
                action_ok = true;
            }
        }
        if !action_ok {
            push_div(&mut d, "crate", "NF-REPRO-001", "CreateAction", "RO-Crate CreateAction 的 agent 不是可解析的 SoftwareApplication，或 result 为空/悬空", "重新导出；CreateAction 必须连接 agent(SoftwareApplication) 与 result(payload 文件)", None, None);
        }
    }
    // hasPart 必须覆盖所有 File 实体
    let mut parts: BTreeSet<String> = BTreeSet::new();
    if let Some(arrp) = root_ds.get("hasPart").and_then(Value::as_array) {
        for x in arrp {
            if let Some(id) = x.get("@id").and_then(Value::as_str) {
                parts.insert(id.to_string());
            }
        }
    }
    for id in &file_node_ids {
        if !parts.contains(id) {
            push_div(&mut d, "crate", "NF-REPRO-001", id.clone(), format!("Root Data Entity 的 hasPart 未列出 payload 文件：{id}"), "重新导出；hasPart 必须覆盖全部 File 实体", None, None);
        }
    }
    // about（Root Dataset 或 metadata descriptor 至少一处声明；若为引用，前面的闭包已保证可解析）
    if root_ds.get("about").is_none() && meta_node.get("about").is_none() {
        push_div(&mut d, "crate", "NF-REPRO-001", "./#about", "RO-Crate 缺 about（研究对象/订单）", "重新导出；Root Dataset 或 metadata descriptor 应 about order.json", None, None);
    }
    d
}
