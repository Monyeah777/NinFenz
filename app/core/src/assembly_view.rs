//! V6-62 装配视图（nf-assembly-view/1）：按一个真实生产单把输入槽 → 做法 → 运行 → 产物 → 交付
//! 聚合为有序五段链；每节点带 root 相对 path / sha256 digest / state / links / actions。
//! 只读：assembly-view-show / select / actions（零写 root）。
//! 写面：assembly-view-submit-task（经 V6-58 task-center-submit 真写任务 + 本模块链接记录）、
//!       assembly-view-execute（经 V6-56 human-gate-apply 真闸门；blocked 原样 NF-HC-030 零写）。
//! 所有读取即时从真实 store 重算；不新造输入/做法/运行/产物/交付替身。缺段/缺文件用 not_available + reason。
//! select 对同一 view snapshot 复核 digest；外部变更 → 新 view_digest / 旧 expect 报 NF-AV-010 stale。

use crate::canonical::{canonical_string_allow_float, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::fs;
use std::path::Path;

pub const VIEW_SCHEMA_NAME: &str = "nf-assembly-view";
pub const SELECT_SCHEMA_NAME: &str = "nf-assembly-view-selection";
pub const ACTIONS_SCHEMA_NAME: &str = "nf-assembly-view-actions";
pub const OP_SCHEMA_NAME: &str = "nf-assembly-view-operation";
const LINK_SCHEMA: &str = "nf-assembly-view-link/1";
const VIEW_SCHEMA: &str = "nf-assembly-view/1";
const SELECT_SCHEMA: &str = "nf-assembly-view-selection/1";
const ACTIONS_SCHEMA: &str = "nf-assembly-view-actions/1";
const OP_SCHEMA: &str = "nf-assembly-view-operation/1";
const STAGES: [&str; 5] = ["input", "recipe", "run", "artifact", "delivery"];
const STAGE_LABELS: [&str; 5] = ["输入槽", "做法", "运行", "产物", "交付"];
const PREVIEW_CHARS: usize = 2000;
const DIFF_MAX_LINES: usize = 400;
const LINK_DIR: &str = "assembly-view/links";

fn err(code: &str, message: impl Into<String>) -> CoreError { CoreError::new(code).with_message(message) }
fn err_at(code: &str, path: &str, message: impl Into<String>) -> CoreError { CoreError::new(code).with_message(message).at(path) }
fn sv<'a>(v: &'a Value, k: &str) -> &'a str { v.get(k).and_then(Value::as_str).unwrap_or("") }
fn dg(v: &Value) -> String { sha256_hex(canonical_string_allow_float(v).as_bytes()) }
fn sha(b: &[u8]) -> String { sha256_hex(b) }
fn now_iso() -> String { crate::runtime_variables::now_iso() }
fn self_check(schema: &str, value: &Value) -> Result<(), CoreError> {
    if let Some(i) = validate(schema, value).first() {
        return Err(err("NF-AV-090", format!("内部 schema 自检失败（{schema}）：{} @ {}", i.message, i.path)));
    }
    Ok(())
}
fn reject_unknown(req: &Value, allowed: &[&str]) -> Result<(), CoreError> {
    if let Some(o) = req.as_object() {
        for k in o.keys() {
            if !allowed.contains(&k.as_str()) {
                return Err(err_at("NF-AV-001", &format!("$.{k}"), format!("不接受字段 {k}（只允许 {}）", allowed.join("/"))));
            }
        }
    }
    Ok(())
}
fn opt_str(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.clone())),
        Some(_) => Err(err_at("NF-AV-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}
fn req_root(req: &Value) -> Result<std::path::PathBuf, CoreError> {
    let raw = req.get("root").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-AV-001", "$.root", "缺必填字段 root（NF Studio 数据根）"))?;
    Ok(std::path::PathBuf::from(raw))
}
fn valid_order_id(s: &str) -> bool {
    !s.is_empty() && s.len() <= 80 && s.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-' || c == b'.')
}
fn rel_ok(p: &str) -> bool {
    !p.is_empty() && p.len() <= 400 && !p.starts_with('/') && !p.starts_with('\\') && !p.contains(':')
        && !p.split(['/', '\\']).any(|s| s == "..")
}
fn as_rel(p: &str) -> String { p.replace('\\', "/") }
fn read_json(p: &Path) -> Option<Value> { fs::read(p).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()) }
fn hex64(s: &str) -> bool { s.len() == 64 && s.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)) }
fn reason_of(node: &Value) -> &str { sv(node, "reason") }
fn short(s: &str, n: usize) -> String { let mut out = String::new(); for c in s.chars() { if out.chars().count() >= n { break; } out.push(c); } out }

fn write_gate(req: &Value, op: &str) -> Result<(String, String, String), CoreError> {
    if req.get("confirm").and_then(Value::as_bool) != Some(true) {
        return Err(err_at("NF-AV-020", "$.confirm", format!("{op} 被拒绝：缺显式 confirm=true（CLI --confirm；MCP 还需 consent=true + edit grant）；零写")).with_exit(3));
    }
    let reason = req.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-AV-021", "$.reason", format!("{op} 被拒绝：reason 必须非空；零写")).with_exit(3));
    }
    let by = opt_str(req, "by")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).unwrap_or_else(|| "local".to_string());
    let at = opt_str(req, "at")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).unwrap_or_else(now_iso);
    Ok((by, at, reason))
}

fn load_order(root: &Path, order_id: &str) -> Result<(Value, String), CoreError> {
    if !valid_order_id(order_id) {
        return Err(err_at("NF-AV-001", "$.order_id", format!("order_id 非法：{order_id:?}（仅 [A-Za-z0-9_.-]，1..80）")));
    }
    let rel = format!("orders/{order_id}.json");
    let p = root.join(&rel);
    let bytes = fs::read(&p).map_err(|e| err_at("NF-AV-002", "$.order_id", format!("生产单 {order_id} 不存在或读不到（{rel}）：{e}"))
        .with_fix("确认 --root 与 --order/ORDER_ID 指向真实已存生产单"))?;
    let order: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-AV-003", "$.order_id", format!("生产单 {order_id} 不是合法 JSON：{e}")))?;
    if let Some(i) = validate("nf-production-order", &order).first() {
        return Err(err_at("NF-AV-003", "$.order_id", format!("生产单 {order_id} 不满足 nf-production-order/1：{} @ {}", i.message, i.path)));
    }
    if sv(&order, "id") != order_id {
        return Err(err_at("NF-AV-003", "$.order_id", format!("生产单 id 不符：文件内 id={}，期望 {order_id}", sv(&order, "id"))));
    }
    let od = dg(&order);
    Ok((order, od))
}

fn missing_node(id: &str, kind: &str, title: &str, path: &str, reason: &str) -> Value {
    json!({"id": id, "kind": kind, "title": title, "path": path, "digest": "", "state": "not_available", "links": [], "reason": reason, "actions": []})
}

fn add_missing(missing: &mut Vec<Value>, reasons: &mut Vec<String>, stage: &str, node_id: &str, reason: &str) {
    missing.push(json!({"stage": stage, "node_id": node_id, "reason": reason}));
    if !reasons.iter().any(|r| r == reason) { reasons.push(reason.to_string()); }
}

struct Built { stages: Vec<Value>, ordered: Vec<Value>, missing: Vec<Value>, reasons: Vec<String> }

fn build_nodes(root: &Path, order: &Value, order_id: &str) -> Built {
    let mut inputs: Vec<Value> = Vec::new();
    let mut recipes: Vec<Value> = Vec::new();
    let mut runs: Vec<Value> = Vec::new();
    let mut artifacts: Vec<Value> = Vec::new();
    let mut deliveries: Vec<Value> = Vec::new();
    let mut missing: Vec<Value> = Vec::new();
    let mut reasons: Vec<String> = Vec::new();

    // ---------------- input slots
    let recipe_id = if let Some(rc) = order.get("recipe").filter(|v| v.is_object()) {
        format!("recipe:{}@{}", sv(rc, "id"), sv(rc, "version"))
    } else { String::new() };
    let mut input_ids: Vec<String> = Vec::new();
    if let Some(arr) = order.get("inputs").and_then(Value::as_array) {
        for it in arr {
            let slot = sv(it, "slot");
            let uri = sv(it, "uri");
            let expected = sv(it, "digest");
            let id = format!("input:{}", if slot.is_empty() { uri.to_string() } else { slot.to_string() });
            input_ids.push(id.clone());
            let mut links: Vec<Value> = Vec::new();
            if !recipe_id.is_empty() { links.push(json!({"rel": "feeds", "to": recipe_id})); }
            let title = format!("输入槽 {} · {}", slot, uri);
            if rel_ok(uri) {
                let p = root.join(uri);
                match fs::read(&p) {
                    Ok(bytes) => {
                        let actual = sha(&bytes);
                        let modified = hex64(expected) && actual != expected;
                        let mut node = json!({"id": id, "kind": "input", "title": title, "path": uri, "digest": actual,
                            "state": if modified { "modified" } else { "available" }, "links": links, "actions": [],
                            "slot": slot, "input_kind": sv(it, "kind")});
                        if modified { node["reason"] = json!("digest_differs_from_order_recorded_input_digest"); }
                        if hex64(expected) { node["expected_digest"] = json!(expected); }
                        else { node["reason"] = json!("order_input_digest_missing"); }
                        inputs.push(node);
                    }
                    Err(_) => {
                        let mut node = missing_node(&id, "input", &title, uri, "input_file_not_found");
                        node["links"] = json!(links);
                        node["slot"] = json!(slot);
                        node["expected_digest"] = json!(expected);
                        inputs.push(node);
                        add_missing(&mut missing, &mut reasons, "input", &id, "input_file_not_found");
                    }
                }
            } else {
                let node = missing_node(&id, "input", &title, uri, "input_uri_path_unsafe_or_not_file");
                inputs.push(node);
                add_missing(&mut missing, &mut reasons, "input", &id, "input_uri_path_unsafe_or_not_file");
            }
        }
    }
    if inputs.is_empty() {
        let n = missing_node("input:not_available", "input", "输入槽（无记录）", "", "order_has_no_inputs");
        inputs.push(n);
        add_missing(&mut missing, &mut reasons, "input", "input:not_available", "order_has_no_inputs");
    }

    // ---------------- recipe
    if let Some(rc) = order.get("recipe").filter(|v| v.is_object()) {
        let rid = sv(rc, "id"); let rver = sv(rc, "version"); let expected = sv(rc, "digest");
        let id = format!("recipe:{rid}@{rver}");
        let mut links: Vec<Value> = input_ids.iter().map(|i| json!({"rel": "consumes", "to": i})).collect();
        let mut tries: Vec<String> = vec![format!("recipes/{rid}.json")];
        if let Ok(rd) = fs::read_dir(root.join("recipes")) {
            let mut extra: Vec<String> = rd.flatten().filter_map(|e| e.file_name().into_string().ok()).filter(|n| n.ends_with(".json")).map(|n| format!("recipes/{n}")).collect();
            extra.sort();
            for e in extra { if !tries.contains(&e) { tries.push(e); } }
        }
        let mut found: Option<(String, Vec<u8>)> = None;
        for rel in &tries {
            if !rel_ok(rel) { continue; }
            let Ok(bytes) = fs::read(root.join(rel)) else { continue; };
            let Some(doc) = serde_json::from_slice::<Value>(&bytes).ok() else { continue; };
            if sv(&doc, "schema") != "nf-recipe/1" || sv(&doc, "id") != rid { continue; }
            if !rver.is_empty() && sv(&doc, "version") != rver { continue; }
            found = Some((rel.clone(), bytes));
            break;
        }
        match found {
            Some((rel, bytes)) => {
                let doc: Value = serde_json::from_slice(&bytes).unwrap_or(Value::Null);
                let actual = sha(&bytes);
                let modified = hex64(expected) && dg(&doc) != expected;
                let title = if sv(&doc, "title").is_empty() { id.clone() } else { format!("做法 {} · {}", id, sv(&doc, "title")) };
                let mut node = json!({"id": id, "kind": "recipe", "title": title, "path": rel, "digest": actual,
                    "state": if modified { "modified" } else { "available" }, "links": links, "actions": [],
                    "recipe_id": rid, "version": rver, "canonical_digest": dg(&doc)});
                if modified {
                    node["reason"] = json!("recipe_canonical_digest_differs_from_order_recipe_digest");
                    if !reasons.iter().any(|r| r == "recipe_canonical_digest_differs_from_order_recipe_digest") { reasons.push("recipe_canonical_digest_differs_from_order_recipe_digest".into()); }
                }
                if hex64(expected) { node["expected_digest"] = json!(expected); }
                recipes.push(node);
            }
            None => {
                let mut node = missing_node(&id, "recipe", &format!("做法 {}@{}（未找到）", rid, rver), &format!("recipes/{rid}.json"), "recipe_not_found_in_project_store");
                node["links"] = json!(links);
                if hex64(expected) { node["expected_digest"] = json!(expected); }
                recipes.push(node);
                add_missing(&mut missing, &mut reasons, "recipe", &id, "recipe_not_found_in_project_store");
            }
        }
    } else {
        let n = missing_node("recipe:not_available", "recipe", "做法（生产单未绑定 recipe）", "", "order_has_no_recipe");
        recipes.push(n);
        add_missing(&mut missing, &mut reasons, "recipe", "recipe:not_available", "order_has_no_recipe");
    }

    // ---------------- runs
    let mut run_ids: Vec<String> = Vec::new();
    let mut artifact_candidates: Vec<(String, Option<String>, String)> = Vec::new(); // rel, expected digest, run node id
    let mut seen_art: Vec<String> = Vec::new();
    let run_refs: Vec<Value> = order.get("runs").and_then(Value::as_array).cloned().unwrap_or_default();
    if run_refs.is_empty() {
        let n = missing_node("run:not_available", "run", "运行（尚无运行记录）", "", "order_has_no_runs");
        runs.push(n);
        add_missing(&mut missing, &mut reasons, "run", "run:not_available", "order_has_no_runs");
    }
    let mut first_run_id = String::new();
    for rr in &run_refs {
        let run_dir = as_rel(sv(rr, "run_dir"));
        let run_id_txt = sv(rr, "run_id");
        let id = format!("run:{}", if run_id_txt.is_empty() { sv(rr, "run_dir") } else { run_id_txt });
        run_ids.push(id.clone());
        if first_run_id.is_empty() { first_run_id = id.clone(); }
        let mut links: Vec<Value> = Vec::new();
        if !recipe_id.is_empty() { links.push(json!({"rel": "executes", "to": recipe_id})); }
        for i in &input_ids { links.push(json!({"rel": "uses", "to": i})); }
        let run_rel = format!("{run_dir}/run.json");
        if run_dir.is_empty() || !rel_ok(&run_rel) {
            let mut node = missing_node(&id, "run", &format!("运行 {id}"), &run_rel, "run_dir_path_unsafe");
            node["links"] = json!(links);
            runs.push(node);
            add_missing(&mut missing, &mut reasons, "run", &id, "run_dir_path_unsafe");
            continue;
        }
        match fs::read(root.join(&run_rel)) {
            Ok(bytes) => {
                let actual = sha(&bytes);
                let Ok(run_doc) = serde_json::from_slice::<Value>(&bytes) else {
                    let mut node = missing_node(&id, "run", &format!("运行 {}", id), &run_rel, "run_json_not_valid_json");
                    node["links"] = json!(links);
                    runs.push(node);
                    add_missing(&mut missing, &mut reasons, "run", &id, "run_json_not_valid_json");
                    continue;
                };
                let status = sv(&run_doc, "status");
                let expected_lock = sv(rr, "lock_digest");
                let lock_ok = expected_lock.is_empty() || sv(&run_doc, "lock_digest") == expected_lock;
                let order_ok = run_doc.get("order_ref").map(|o| sv(o, "order_id") == order_id).unwrap_or(false);
                let (state, why) = if !order_ok { ("stale", Some("run_order_ref_mismatch")) }
                    else if !lock_ok { ("stale", Some("run_lock_digest_differs_from_order_record")) }
                    else if status != "completed" { ("not_available", Some("run_not_completed")) }
                    else { ("available", None) };
                let title = format!("运行 {} · {}", id, status);
                let mut node = json!({"id": id, "kind": "run", "title": title, "path": run_rel, "digest": actual,
                    "state": state, "links": links, "actions": [], "run_id": sv(&run_doc, "run_id"), "run_status": status,
                    "run_dir": run_dir, "lock_digest": sv(&run_doc, "lock_digest"), "plan_digest": sv(&run_doc, "plan_digest")});
                if let Some(w) = why { node["reason"] = json!(w); if state != "available" { add_missing(&mut missing, &mut reasons, "run", &id, w); } }
                if state == "not_available" && !run_ids.contains(&id) { /* keep */ }
                if state == "not_available" {
                    // status not completed: still a real run record; count as missing state
                    if !missing.iter().any(|m| m["node_id"] == id) { add_missing(&mut missing, &mut reasons, "run", &id, "run_not_completed"); }
                }
                let prov_rel = format!("{run_dir}/provenance.json");
                run_links_add_file(&mut node, root, &prov_rel, "provenance");
                runs.push(node);

                // artifacts declared by this run
                if let Ok(pb) = fs::read(root.join(&prov_rel)) {
                    if let Some(pv) = serde_json::from_slice::<Value>(&pb).ok() {
                        let a = sv(&pv, "artifact");
                        if rel_ok(a) {
                            let rel = as_rel(&format!("{run_dir}/{a}"));
                            artifact_candidates.push((rel, Some(sv(&pv, "artifact_digest").to_string()).filter(|s| hex64(s)), id.clone()));
                        }
                    }
                }
                for st in run_doc.get("steps").and_then(Value::as_array).into_iter().flatten() {
                    let a = sv(st, "artifact");
                    if rel_ok(a) {
                        let rel = as_rel(&format!("{run_dir}/{a}"));
                        artifact_candidates.push((rel, Some(sv(st, "artifact_digest").to_string()).filter(|s| hex64(s)), id.clone()));
                    }
                }
                if rel_ok(&prov_rel) {
                    artifact_candidates.push((prov_rel, None, id.clone()));
                }
            }
            Err(_) => {
                let mut node = missing_node(&id, "run", &format!("运行 {}", id), &run_rel, "run_json_not_found");
                node["links"] = json!(links);
                runs.push(node);
                add_missing(&mut missing, &mut reasons, "run", &id, "run_json_not_found");
            }
        }
    }
    // attach produced artifact ids to run nodes later; build artifacts first
    for (rel, expected, run_node_id) in &artifact_candidates {
        if seen_art.contains(rel) { continue; }
        seen_art.push(rel.clone());
        let aid = format!("artifact:{}", rel);
        let title = format!("产物 {}", rel);
        let mut links: Vec<Value> = vec![json!({"rel": "produced_by", "to": run_node_id})];
        for i in &input_ids { links.push(json!({"rel": "derived_from_input", "to": i})); }
        match fs::read(root.join(rel)) {
            Ok(bytes) => {
                let actual = sha(&bytes);
                let modified = expected.as_deref().map(|e| e != actual).unwrap_or(false);
                let mut node = json!({"id": aid, "kind": "artifact", "title": title, "path": rel, "digest": actual,
                    "state": if modified { "modified" } else { "available" }, "links": links, "actions": []});
                if let Some(e) = expected { node["expected_digest"] = json!(e); }
                if modified {
                    node["reason"] = json!("artifact_digest_differs_from_run_or_provenance_record");
                    if !reasons.iter().any(|r| r == "artifact_digest_differs_from_run_or_provenance_record") { reasons.push("artifact_digest_differs_from_run_or_provenance_record".into()); }
                }
                artifacts.push(node);
            }
            Err(_) => {
                let mut node = missing_node(&aid, "artifact", &title, rel, "artifact_file_not_found");
                node["links"] = json!(links);
                if let Some(e) = expected { node["expected_digest"] = json!(e); }
                artifacts.push(node);
                add_missing(&mut missing, &mut reasons, "artifact", &aid, "artifact_file_not_found");
            }
        }
    }
    // root projection / cards / qa stores (only records that actually mention this order or its run ids)
    for store in ["projections", "card-decks", "qa-sets"] {
        let dir = root.join(store);
        let Ok(rd) = fs::read_dir(&dir) else { continue; };
        let mut names: Vec<String> = rd.flatten().filter_map(|e| e.file_name().into_string().ok()).filter(|n| n.ends_with(".json")).collect();
        names.sort();
        for name in names {
            let rel = format!("{store}/{name}");
            if seen_art.contains(&rel) { continue; }
            let Ok(bytes) = fs::read(root.join(&rel)) else { continue; };
            let Ok(doc) = serde_json::from_slice::<Value>(&bytes) else { continue; };
            let txt = canonical_string_allow_float(&doc);
            let mut linked_run: Option<String> = None;
            if txt.contains(order_id) { linked_run = None; }
            else {
                for rr in &run_refs {
                    let rid = sv(rr, "run_id");
                    if !rid.is_empty() && txt.contains(rid) { linked_run = Some(format!("run:{rid}")); break; }
                }
                if linked_run.is_none() { continue; }
            }
            seen_art.push(rel.clone());
            let aid = format!("artifact:{}", rel);
            let actual = sha(&bytes);
            let mut links: Vec<Value> = Vec::new();
            if let Some(r) = linked_run { links.push(json!({"rel": "produced_by", "to": r})); }
            else if !first_run_id.is_empty() { links.push(json!({"rel": "related_run", "to": first_run_id})); }
            artifacts.push(json!({"id": aid, "kind": "artifact", "title": format!("产物 {}", rel), "path": rel, "digest": actual,
                "state": "available", "links": links, "actions": [], "store": store}));
        }
    }
    if artifacts.is_empty() {
        let n = missing_node("artifact:not_available", "artifact", "产物（尚无已声明产物或投影/卡片/问答记录）", "", "no_artifacts_recorded_for_order");
        artifacts.push(n);
        add_missing(&mut missing, &mut reasons, "artifact", "artifact:not_available", "no_artifacts_recorded_for_order");
    }

    // ---------------- delivery (real V6-43 acceptance store only)
    let acc_dir = root.join("delivery-acceptances");
    let mut acc_ids: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(&acc_dir) {
        let mut names: Vec<String> = rd.flatten().filter_map(|e| e.file_name().into_string().ok()).filter(|n| n.ends_with(".json") && n != "current.json").collect();
        names.sort();
        for name in names {
            let rel = format!("delivery-acceptances/{name}");
            let Ok(bytes) = fs::read(root.join(&rel)) else { continue; };
            let Ok(doc) = serde_json::from_slice::<Value>(&bytes) else { continue; };
            let txt = canonical_string_allow_float(&doc);
            if !txt.contains(order_id) { continue; }
            let aid = format!("delivery:{}", name.trim_end_matches(".json"));
            acc_ids.push(aid.clone());
            let actual = sha(&bytes);
            let mut links: Vec<Value> = Vec::new();
            for n in &artifacts {
                if sv(n, "state") != "not_available" && !sv(n, "id").is_empty() { links.push(json!({"rel": "accepts_artifact", "to": sv(n, "id")})); }
            }
            deliveries.push(json!({"id": aid, "kind": "delivery", "title": format!("交付接受记录 {}", name), "path": rel, "digest": actual,
                "state": "available", "links": links, "actions": [], "acceptance_id": name.trim_end_matches(".json")}));
        }
    }
    if deliveries.is_empty() {
        let form_id = order.get("delivery_form").map(|d| sv(d, "id")).unwrap_or("");
        let title = if form_id.is_empty() { "交付（尚无交付接受记录）".to_string() } else { format!("交付 · 形态 {}（尚无交付接受记录）", form_id) };
        let mut n = missing_node("delivery:not_available", "delivery", &title, "delivery-acceptances/current.json", "no_delivery_acceptance_for_order");
        n["delivery_form_id"] = json!(form_id);
        deliveries.push(n);
        add_missing(&mut missing, &mut reasons, "delivery", "delivery:not_available", "no_delivery_acceptance_for_order");
    }

    // cross-links: append produced artifacts to run nodes; append deliveries to artifacts
    for r in runs.iter_mut() {
        let rid = sv(r, "id").to_string();
        if let Some(obj) = r.as_object_mut() {
            let mut links = obj.get("links").and_then(Value::as_array).cloned().unwrap_or_default();
            for a in &artifacts {
                if sv(a, "kind") == "artifact" && a["links"].as_array().map(|ls| ls.iter().any(|l| sv(l, "to") == rid && sv(l, "rel") == "produced_by")).unwrap_or(false) {
                    links.push(json!({"rel": "produces", "to": sv(a, "id")}));
                }
            }
            obj.insert("links".into(), Value::Array(links));
        }
    }
    for a in artifacts.iter_mut() {
        if let Some(obj) = a.as_object_mut() {
            let mut links = obj.get("links").and_then(Value::as_array).cloned().unwrap_or_default();
            for d in &deliveries {
                if sv(d, "state") == "available" { links.push(json!({"rel": "delivered_as", "to": sv(d, "id")})); }
            }
            obj.insert("links".into(), Value::Array(links));
        }
    }

    let mut stages: Vec<Value> = Vec::new();
    for (i, kind) in STAGES.iter().enumerate() {
        let nodes = match *kind { "input" => inputs.clone(), "recipe" => recipes.clone(), "run" => runs.clone(), "artifact" => artifacts.clone(), _ => deliveries.clone() };
        stages.push(json!({"kind": kind, "label": STAGE_LABELS[i], "nodes": nodes}));
    }
    let ordered: Vec<Value> = stages.iter().flat_map(|s| s["nodes"].as_array().cloned().unwrap_or_default()).collect();
    Built { stages, ordered, missing, reasons }
}

fn run_links_add_file(node: &mut Value, root: &Path, rel: &str, relation: &str) {
    if let Ok(bytes) = fs::read(root.join(rel)) {
        if let Some(obj) = node.as_object_mut() {
            let mut links = obj.get("links").and_then(Value::as_array).cloned().unwrap_or_default();
            links.push(json!({"rel": relation, "path": rel, "digest": sha(&bytes)}));
            obj.insert("links".into(), Value::Array(links));
        }
    }
}

fn gate_action_for(stage: &str) -> Option<&'static str> {
    match stage { "run" => Some("mark-reviewed"), "artifact" => Some("export"), "delivery" => Some("deliver"), _ => None }
}

fn gate_subject(node: &Value) -> Value {
    json!({"kind": sv(node, "kind"), "id": sv(node, "id"), "digest": sv(node, "digest"), "path": sv(node, "path")})
}

fn gate_info(root: &Path, node: &Value) -> Result<&'static str, String> {
    let stage = sv(node, "kind");
    let Some(ga) = gate_action_for(stage) else { return Err(format!("no_human_gate_action_for_stage:{stage}")); };
    if sv(node, "digest").is_empty() { return Err("node_not_available_no_digest".into()); }
    let req = json!({"root": root.to_string_lossy().replace('\\', "/"), "action": ga, "subject": gate_subject(node)});
    match crate::human_confirmation::human_gate_op(&req) {
        Ok((_, g)) => {
            if g.get("blocked").and_then(Value::as_bool).unwrap_or(true) {
                let rs: Vec<String> = g.get("reasons").and_then(Value::as_array).map(|a| a.iter().filter_map(Value::as_str).map(str::to_string).collect()).unwrap_or_default();
                let miss: Vec<String> = g.get("missing").and_then(Value::as_array).map(|a| a.iter().filter_map(|m| m.get("subject").map(|s| format!("{}:{}@{}", sv(s,"kind"), sv(s,"id"), sv(s,"digest")))).collect()).unwrap_or_default();
                Err(format!("human_gate_blocked:action={ga};reasons={};missing=[{}]", rs.join(","), miss.join(",")))
            } else { Ok(ga) }
        }
        Err(e) => Err(format!("human_gate_error:{}", e.message)),
    }
}

fn undo_candidate(root: &Path, path: &str, node_digest: &str) -> Option<(String, String, bool)> {
    let dir = root.join("agent-sessions");
    let rd = fs::read_dir(&dir).ok()?;
    let mut out: Option<(String, String, bool)> = None;
    let mut dirs: Vec<String> = rd.flatten().filter_map(|e| e.file_name().into_string().ok()).collect();
    dirs.sort();
    for sid in dirs {
        let Some(j) = read_json(&dir.join(&sid).join("journal.json")) else { continue; };
        let Some(entries) = j.get("entries").and_then(Value::as_array) else { continue; };
        for e in entries {
            let payload = e.get("payload").cloned().unwrap_or(Value::Null);
            if sv(&payload, "target_path") != path { continue; }
            let ev = sv(e, "event");
            if ev == "undo" { out = None; continue; }
            if ev == "apply" || ev == "redo" {
                let aid = sv(e, "action_id").to_string();
                let after = sv(&payload, "after_digest");
                out = Some((aid, sid.clone(), !node_digest.is_empty() && after == node_digest));
            }
        }
    }
    out
}

fn actions_for(root: &Path, node: &Value) -> Vec<Value> {
    let oid = sv(node, "order_id_hint");
    let _ = oid;
    let id = sv(node, "id");
    let state = sv(node, "state");
    let file_present = state == "available" || state == "modified";
    let mut a: Vec<Value> = Vec::new();
    a.push(json!({"action": "view", "available": true, "why": "read_only_same_snapshot_detail_preview",
        "input_template": {"op": "assembly-view-select", "node_id": id}}));
    a.push(json!({"action": "diff", "available": file_present,
        "why": if file_present { "deterministic_line_diff_with_optional_against_node" } else { "node_not_available_no_content" },
        "input_template": {"op": "assembly-view-select", "node_id": id, "against": "<optional other node id>"}}));
    let task_kind = match sv(node, "kind") { "input" => "import", "recipe" => "assemble", "run" => "assemble", "artifact" => "export", _ => "export" };
    a.push(json!({"action": "submit-task", "available": true,
        "why": "writes_via_v6_58_task_center_requires_confirm_and_reason",
        "input_template": {"op": "assembly-view-submit-task", "node_id": id, "kind": task_kind, "confirm": true, "reason": "<non-empty reason>"}}));
    let stage = sv(node, "kind");
    match gate_action_for(stage) {
        None => a.push(json!({"action": "execute", "available": false, "why": format!("no_human_gate_action_for_stage:{stage}"),
            "input_template": {"op": "assembly-view-execute", "node_id": id}})),
        Some(_) => match gate_info(root, node) {
            Ok(ga) => a.push(json!({"action": "execute", "available": true, "why": format!("human_gate_allowed:action={ga}"),
                "input_template": {"op": "assembly-view-execute", "node_id": id, "gate_action": ga, "confirm": true, "reason": "<non-empty reason>"}})),
            Err(why) => a.push(json!({"action": "execute", "available": false, "why": why,
                "input_template": {"op": "assembly-view-execute", "node_id": id, "gate_action": gate_action_for(stage).unwrap_or("")}})),
        },
    }
    match undo_candidate(root, sv(node, "path"), sv(node, "digest")) {
        Some((aid, sid, live)) => a.push(json!({"action": "rollback", "available": live,
            "why": if live { "v6_47_undo_eligible_live_matches_after_digest" } else { "v6_47_action_found_but_target_digest_changed_stale" },
            "input_template": {"op": "action-undo", "action_id": aid, "session_id": sid, "confirm": true, "reason": "<non-empty reason>"}})),
        None => a.push(json!({"action": "rollback", "available": false, "why": "no_v6_47_applied_action_for_node_no_snapshot",
            "input_template": {"op": "action-undo", "note": "requires existing V6-47 applied action targeting this node path"}})),
    }
    a
}

fn task_links(root: &Path, order_id: &str, node: &Value) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    let dir = root.join(LINK_DIR);
    let Ok(rd) = fs::read_dir(&dir) else { return out; };
    let mut names: Vec<String> = rd.flatten().filter_map(|e| e.file_name().into_string().ok()).filter(|n| n.ends_with(".json")).collect();
    names.sort();
    for name in names {
        let rel = format!("{LINK_DIR}/{name}");
        let Some(doc) = read_json(&root.join(&rel)) else { continue; };
        if sv(&doc, "order_id") != order_id || sv(&doc, "node_id") != sv(node, "id") { continue; }
        let actual = fs::read(root.join(&rel)).map(|b| sha(&b)).unwrap_or_default();
        out.push(json!({"rel": "task", "to": sv(&doc, "task_id"), "path": rel, "digest": actual,
            "link_id": sv(&doc, "id"), "link_digest": sv(&doc, "link_digest"), "task_digest": sv(&doc, "task_digest")}));
    }
    out
}

fn build_view(root: &Path, order_id: &str) -> Result<(Value, Vec<Value>), CoreError> {
    let (order, order_digest) = load_order(root, order_id)?;
    let Built { stages, mut ordered, missing, reasons } = build_nodes(root, &order, order_id);
    let mut final_stages: Vec<Value> = Vec::new();
    let mut indexed: Vec<Value> = Vec::new();
    for stage in &stages {
        let mut ns: Vec<Value> = Vec::new();
        for n in stage["nodes"].as_array().cloned().unwrap_or_default() {
            let mut n = n;
            let mut actions = actions_for(root, &n);
            // add order context to read-only templates
            for act in actions.iter_mut() {
                if let Some(o) = act.get_mut("input_template").and_then(Value::as_object_mut) {
                    o.insert("order_id".into(), json!(order_id));
                    if o.contains_key("order_id") { o.insert("root".into(), json!(root.to_string_lossy().replace('\\', "/"))); }
                }
            }
            let tlinks = task_links(root, order_id, &n);
            if let Some(obj) = n.as_object_mut() {
                let mut links = obj.get("links").and_then(Value::as_array).cloned().unwrap_or_default();
                links.extend(tlinks);
                obj.insert("links".into(), Value::Array(links));
                obj.insert("actions".into(), Value::Array(actions));
            }
            ns.push(n.clone());
            indexed.push(n);
        }
        final_stages.push(json!({"kind": stage["kind"], "label": stage["label"], "nodes": ns}));
    }
    ordered = indexed;
    let available = ordered.iter().filter(|n| sv(n, "state") != "not_available").count();
    let missing_count = ordered.iter().filter(|n| sv(n, "state") == "not_available").count();
    let mut index = Map::new();
    for n in &ordered { index.insert(sv(n, "id").to_string(), n.clone()); }
    let title = sv(&order, "title").to_string();
    let summary = json!({"nodes": ordered.len(), "stages": STAGES.len(), "available": available, "missing": missing_count,
        "missing_ids": missing.iter().map(|m| sv(m, "node_id")).collect::<Vec<_>>(),
        "states": {"available": ordered.iter().filter(|n| sv(n,"state")=="available").count(),
                   "modified": ordered.iter().filter(|n| sv(n,"state")=="modified").count(),
                   "stale": ordered.iter().filter(|n| sv(n,"state")=="stale").count(),
                   "not_available": missing_count}});
    let mut view = json!({
        "schema": VIEW_SCHEMA, "id": "", "order_id": order_id, "order_digest": order_digest, "title": title,
        "order_revision": order.get("revision").cloned().unwrap_or(Value::Null),
        "stages": final_stages, "nodes_index": Value::Object(index),
        "summary": summary, "missing": missing, "reasons": reasons, "view_digest": ""
    });
    let vd = dg(&view);
    view["id"] = json!(format!("av_{}", &vd[..16]));
    view["view_digest"] = json!(vd);
    self_check(VIEW_SCHEMA_NAME, &view)?;
    Ok((view, ordered))
}

fn find_node<'a>(view: &'a Value, node_id: &str) -> Option<&'a Value> {
    view.get("nodes_index").and_then(|i| i.get(node_id))
}

fn read_for_node(root: &Path, node: &Value) -> Result<Option<Vec<u8>>, CoreError> {
    let path = sv(node, "path");
    if sv(node, "digest").is_empty() || !rel_ok(path) { return Ok(None); }
    let bytes = fs::read(root.join(path)).map_err(|e| err_at("NF-AV-011", "$.node_id", format!("节点 {} 文件读不到（{path}）：{e}（stale）", sv(node, "id"))))?;
    if sha(&bytes) != sv(node, "digest") {
        return Err(err_at("NF-AV-011", "$.node_id", format!("节点 {} 文件在组装后被改动（快照 digest 不一致，stale）；重新 show/select", sv(node, "id"))).with_exit(3));
    }
    Ok(Some(bytes))
}

fn truncate_chars(s: &str, n: usize) -> (String, bool) {
    let total = s.chars().count();
    if total <= n { return (s.to_string(), false); }
    let out: String = s.chars().take(n).collect();
    (out, true)
}

fn line_diff(a: &str, b: &str) -> Value {
    let al: Vec<&str> = a.lines().take(DIFF_MAX_LINES).collect();
    let bl: Vec<&str> = b.lines().take(DIFF_MAX_LINES).collect();
    let truncated = a.lines().count() > DIFF_MAX_LINES || b.lines().count() > DIFF_MAX_LINES;
    let n = al.len(); let m = bl.len();
    let mut dp = vec![vec![0u32; m + 1]; n + 1];
    for i in (0..n).rev() {
        for j in (0..m).rev() {
            dp[i][j] = if al[i] == bl[j] { dp[i + 1][j + 1] + 1 } else { dp[i + 1][j].max(dp[i][j + 1]) };
        }
    }
    let mut lines: Vec<Value> = Vec::new();
    let (mut i, mut j) = (0usize, 0usize);
    let mut added = 0u64; let mut removed = 0u64;
    while i < n && j < m {
        if al[i] == bl[j] { lines.push(json!({"op": " ", "text": al[i]})); i += 1; j += 1; }
        else if dp[i + 1][j] >= dp[i][j + 1] { lines.push(json!({"op": "-", "text": al[i]})); removed += 1; i += 1; }
        else { lines.push(json!({"op": "+", "text": bl[j]})); added += 1; j += 1; }
    }
    while i < n { lines.push(json!({"op": "-", "text": al[i]})); removed += 1; i += 1; }
    while j < m { lines.push(json!({"op": "+", "text": bl[j]})); added += 1; j += 1; }
    json!({"available": true, "kind": "deterministic_line_diff", "same": added == 0 && removed == 0,
        "summary": format!("+{added} -{removed}"), "added": added, "removed": removed, "lines": lines, "truncated": truncated})
}

fn select_inner(root: &Path, order_id: &str, node_id: &str, against: Option<&str>) -> Result<Value, CoreError> {
    let (view, _) = build_view(root, order_id)?;
    let Some(node) = find_node(&view, node_id) else {
        return Err(err_at("NF-AV-004", "$.node_id", format!("未知节点选择 {node_id}（不在装配视图 {} 中）；用 show 的 nodes_index 查可选 id", view["id"])).with_exit(1));
    };
    let nd = sv(node, "digest").to_string();
    let bytes = read_for_node(root, node)?;
    let media = match sv(node, "path").rsplit('.').next().unwrap_or("") { "json" => "application/json", "md" => "text/markdown", "txt" => "text/plain", _ => "application/octet-stream" };
    let (content, truncated, text_opt) = match &bytes {
        Some(b) => {
            let s = String::from_utf8_lossy(b).to_string();
            let (c, t) = truncate_chars(&s, PREVIEW_CHARS);
            (c, t, Some(s))
        }
        None => (String::new(), false, None),
    };
    let preview = if bytes.is_some() {
        json!({"media_type": media, "content": content, "truncated": truncated, "chars": content.chars().count(), "digest": nd})
    } else {
        json!({"media_type": media, "content": "", "truncated": false, "chars": 0, "digest": nd,
            "reason": if reason_of(node).is_empty() { "node_not_available" } else { reason_of(node) }})
    };
    let mut diff = if bytes.is_some() {
        json!({"available": false, "kind": "none", "digest": nd, "reason": "no_baseline_given_use_against_node_id"})
    } else {
        json!({"available": false, "kind": "none", "digest": nd, "reason": if reason_of(node).is_empty() { "node_not_available" } else { reason_of(node) }})
    };
    if let Some(other_id) = against {
        let Some(other) = find_node(&view, other_id) else {
            return Err(err_at("NF-AV-004", "$.against", format!("未知对照节点 {other_id}（不在同一装配视图 {} 中）", view["id"])));
        };
        let ob = read_for_node(root, other)?;
        match (&text_opt, &ob) {
            (Some(at), Some(bb)) => {
                let bt = String::from_utf8_lossy(bb).to_string();
                let mut d = line_diff(at, &bt);
                d["against_node_id"] = json!(other_id);
                d["against_digest"] = json!(sv(other, "digest"));
                d["digest"] = json!(nd);
                diff = d;
            }
            _ => {
                diff = json!({"available": false, "kind": "none", "digest": nd, "reason": "selected_or_against_node_not_available",
                    "against_node_id": other_id});
            }
        }
    }
    let mut detail = node.clone();
    if let Some(o) = detail.as_object_mut() {
        o.insert("bytes".into(), json!(bytes.as_ref().map(|b| b.len()).unwrap_or(0)));
        o.insert("media_type".into(), json!(media));
        o.insert("order_id".into(), json!(order_id));
        o.insert("order_digest".into(), json!(view["order_digest"]));
        o.insert("view_digest".into(), json!(view["view_digest"]));
    }
    let selection = json!({"node_id": node_id, "digest": nd, "node_digest": nd, "view_digest": view["view_digest"], "view_id": view["id"],
        "detail_digest": nd, "preview_digest": nd, "diff_digest": nd});
    let out = json!({"schema": SELECT_SCHEMA, "view_id": view["id"], "view_digest": view["view_digest"],
        "order_id": order_id, "order_digest": view["order_digest"], "node_id": node_id, "node_digest": nd,
        "selection": selection, "detail": detail, "preview": preview, "diff": diff});
    self_check(SELECT_SCHEMA_NAME, &out)?;
    Ok(out)
}

fn base_view_req(req: &Value, allowed: &[&str]) -> Result<(std::path::PathBuf, String), CoreError> {
    reject_unknown(req, allowed)?;
    let root = req_root(req)?;
    let order_id = opt_str(req, "order_id")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-AV-001", "$.order_id", "缺必填字段 order_id"))?;
    Ok((root, order_id))
}

pub fn assembly_view_show_op(req: &Value) -> OpOutcome {
    if !req.is_object() { return Err(err("NF-AV-001", "assembly-view-show 请求必须是 JSON object")); }
    let (root, order_id) = base_view_req(req, &["root", "order_id"])?;
    let (view, _) = build_view(&root, &order_id)?;
    Ok((0, view))
}

pub fn assembly_view_select_op(req: &Value) -> OpOutcome {
    if !req.is_object() { return Err(err("NF-AV-001", "assembly-view-select 请求必须是 JSON object")); }
    let (root, order_id) = base_view_req(req, &["root", "order_id", "node_id", "against", "expected_view_digest", "expected_node_digest"])?;
    let node_id = opt_str(req, "node_id")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-AV-001", "$.node_id", "缺必填字段 node_id（要选中的节点 id）"))?;
    let against = opt_str(req, "against")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    let ev = opt_str(req, "expected_view_digest")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    let en = opt_str(req, "expected_node_digest")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    // fresh build for staleness comparison first, then select_inner rebuilds once more (still same read)
    if ev.is_some() || en.is_some() {
        let (view, _) = build_view(&root, &order_id)?;
        let cur = sv(&view, "view_digest").to_string();
        if let Some(e) = &ev { if e != &cur {
            return Err(err_at("NF-AV-010", "$.expected_view_digest", format!("装配视图已 stale：期望 view_digest={e}，当前={cur}；外部已变更，请重新 show/select 获取新 digest")).with_exit(3));
        }}
        if let Some(e) = &en {
            let Some(n) = find_node(&view, &node_id) else { return Err(err_at("NF-AV-004", "$.node_id", format!("未知节点选择 {node_id}（不在装配视图 {} 中）", view["id"]))); };
            let cur_n = sv(n, "digest");
            if e != cur_n {
                return Err(err_at("NF-AV-010", "$.expected_node_digest", format!("节点 {node_id} 已 stale：期望 digest={e}，当前={cur_n}")).with_exit(3));
            }
        }
    }
    let out = select_inner(&root, &order_id, &node_id, against.as_deref())?;
    // second staleness check against the actual returned view_digest
    if let Some(e) = &ev { if e != sv(&out, "view_digest") {
        return Err(err_at("NF-AV-010", "$.expected_view_digest", format!("装配视图在读取期间发生变化（期望 {e}，当前 {}）；请重试 select", sv(&out, "view_digest"))).with_exit(3));
    }}
    Ok((0, out))
}

pub fn assembly_view_actions_op(req: &Value) -> OpOutcome {
    if !req.is_object() { return Err(err("NF-AV-001", "assembly-view-actions 请求必须是 JSON object")); }
    let (root, order_id) = base_view_req(req, &["root", "order_id", "node_id"])?;
    let node_id = opt_str(req, "node_id")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    let (view, _) = build_view(&root, &order_id)?;
    let out = if let Some(nid) = node_id {
        let Some(node) = find_node(&view, &nid) else {
            return Err(err_at("NF-AV-004", "$.node_id", format!("未知节点选择 {nid}（不在装配视图 {} 中）", view["id"])));
        };
        json!({"schema": ACTIONS_SCHEMA, "view_id": view["id"], "view_digest": view["view_digest"], "order_id": order_id,
            "node_id": nid, "node_digest": node["digest"], "actions": node["actions"], "count": node["actions"].as_array().map(|a| a.len()).unwrap_or(0)})
    } else {
        let nodes: Vec<Value> = view.get("nodes_index").and_then(Value::as_object).map(|m| m.values().map(|n| json!({"node_id": n["id"], "node_digest": n["digest"], "state": n["state"], "actions": n["actions"]})).collect()).unwrap_or_default();
        json!({"schema": ACTIONS_SCHEMA, "view_id": view["id"], "view_digest": view["view_digest"], "order_id": order_id,
            "nodes": nodes, "count": nodes.len()})
    };
    self_check(ACTIONS_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

fn write_link(root: &Path, doc: &Value) -> Result<String, CoreError> {
    let dir = root.join(LINK_DIR);
    fs::create_dir_all(&dir).map_err(|e| err("NF-AV-022", format!("无法创建链接目录 {LINK_DIR}：{e}")))?;
    let rel = format!("{LINK_DIR}/{}.json", sv(doc, "task_id"));
    let p = root.join(&rel);
    let bytes = canonical_string_allow_float(doc).into_bytes();
    if p.exists() {
        let old = fs::read(&p).map_err(|e| err("NF-AV-022", format!("已存在链接记录读不到（{rel}）：{e}")))?;
        let old_doc: Value = serde_json::from_slice(&old).map_err(|_| err("NF-AV-022", format!("已有链接记录不是合法 JSON（{rel}），拒绝覆盖")))?;
        if sv(&old_doc, "link_digest") == sv(doc, "link_digest") && sv(&old_doc, "task_id") == sv(doc, "task_id") { return Ok(rel); }
        return Err(err("NF-AV-022", format!("已有不同链接记录（{rel}），拒绝覆盖")));
    }
    fs::write(&p, bytes).map_err(|e| err("NF-AV-022", format!("链接记录写盘失败（{rel}）：{e}")))?;
    Ok(rel)
}

pub fn assembly_view_submit_task_op(req: &Value) -> OpOutcome {
    if !req.is_object() { return Err(err("NF-AV-001", "assembly-view-submit-task 请求必须是 JSON object")); }
    let allowed = ["root", "order_id", "node_id", "kind", "title", "input", "content", "idempotency_key", "submitted_via", "confirm", "reason", "by", "at", "expected_view_digest", "expected_node_digest"];
    let (root, order_id) = base_view_req(req, &allowed)?;
    let (by, at, reason) = write_gate(req, "assembly-view-submit-task")?;
    let node_id = opt_str(req, "node_id")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-AV-001", "$.node_id", "缺必填字段 node_id"))?;
    let (view, _) = build_view(&root, &order_id)?;
    if let Some(e) = opt_str(req, "expected_view_digest")?.filter(|s| !s.trim().is_empty()) {
        if e.trim() != sv(&view, "view_digest") {
            return Err(err_at("NF-AV-010", "$.expected_view_digest", format!("装配视图已 stale：期望 {}，当前 {}", e.trim(), sv(&view, "view_digest"))).with_exit(3));
        }
    }
    let Some(node) = find_node(&view, &node_id) else {
        return Err(err_at("NF-AV-004", "$.node_id", format!("未知节点选择 {node_id}（不在装配视图 {} 中）", view["id"])));
    };
    if let Some(e) = opt_str(req, "expected_node_digest")?.filter(|s| !s.trim().is_empty()) {
        if e.trim() != sv(node, "digest") {
            return Err(err_at("NF-AV-010", "$.expected_node_digest", format!("节点 {node_id} 已 stale：期望 {}，当前 {}", e.trim(), sv(node, "digest"))).with_exit(3));
        }
    }
    let stage = sv(node, "kind");
    let default_kind = match stage { "input" => "import", "recipe" => "assemble", "run" => "assemble", "artifact" => "export", _ => "export" };
    let kind = opt_str(req, "kind")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).unwrap_or_else(|| default_kind.to_string());
    let title = opt_str(req, "title")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty())
        .unwrap_or_else(|| format!("装配视图任务 {} · {} · {}", order_id, node_id, short(sv(node, "title"), 60)));
    let input = opt_str(req, "input")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    let content = opt_str(req, "content")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    if input.is_some() && content.is_some() {
        return Err(err_at("NF-AV-001", "$.input", "input 与 content 只能给一个（或都不给：模板自动附装配视图节点上下文）"));
    }
    let payload = json!({"schema": "nf-assembly-view-task-request/1",
        "order_id": order_id, "order_digest": view["order_digest"], "node_id": node_id, "node_digest": node["digest"],
        "node_kind": stage, "node_path": node["path"], "node_state": node["state"], "title": title});
    let auto_content = serde_json::to_string(&payload).unwrap_or_default();
    let mut task_req = Map::new();
    task_req.insert("root".into(), json!(root.to_string_lossy().replace('\\', "/")));
    task_req.insert("kind".into(), json!(kind));
    task_req.insert("title".into(), json!(short(&title, 190)));
    if let Some(i) = &input { task_req.insert("input".into(), json!(i)); }
    else if let Some(c) = &content { task_req.insert("content".into(), json!(c)); }
    else { task_req.insert("content".into(), json!(auto_content)); }
    task_req.insert("submitted_via".into(), json!(opt_str(req, "submitted_via")?.filter(|s| !s.trim().is_empty()).unwrap_or_else(|| "cli".into())));
    task_req.insert("confirm".into(), json!(true));
    task_req.insert("reason".into(), json!(reason));
    task_req.insert("by".into(), json!(by));
    task_req.insert("at".into(), json!(at));
    if let Some(k) = opt_str(req, "idempotency_key")?.filter(|s| !s.trim().is_empty()) { task_req.insert("idempotency_key".into(), json!(k)); }
    let (_, tres) = crate::task_center::task_center_submit_op(&Value::Object(task_req))?;
    let task = tres.get("task").cloned().unwrap_or(Value::Null);
    if task.is_null() || sv(&task, "id").is_empty() {
        return Err(err("NF-AV-024", "task-center-submit 未返回任务记录（V6-58 契约不符）"));
    }
    let candidate_rel = format!("{LINK_DIR}/{}.json", sv(&task, "id"));
    let mut reused_link: Option<Value> = None;
    if let Some(old) = read_json(&root.join(&candidate_rel)) {
        if sv(&old, "order_id") == order_id && sv(&old, "node_id") == node_id
            && sv(&old, "node_digest") == sv(node, "digest") && sv(&old, "task_id") == sv(&task, "id")
            && sv(&old, "task_digest") == sv(&task, "task_digest") && sv(&old, "link_digest").len() == 64 {
            reused_link = Some(old);
        }
    }
    let mut link;
    let rel;
    if let Some(old) = reused_link {
        link = old;
        rel = candidate_rel;
    } else {
        link = json!({"schema": LINK_SCHEMA, "id": "", "view_id": view["id"], "view_digest": view["view_digest"],
            "order_id": order_id, "order_digest": view["order_digest"], "node_id": node_id, "node_digest": node["digest"],
            "node_kind": stage, "task_id": task["id"], "task_kind": task["kind"], "task_digest": task["task_digest"],
            "task_status": task["status"], "created_at": at, "by": by, "reason": reason, "link_digest": ""});
        let ld = dg(&link);
        link["id"] = json!(format!("avl_{}", &ld[..16]));
        link["link_digest"] = json!(ld);
        rel = write_link(&root, &link)?;
    }
    let already = tres.get("already").and_then(Value::as_bool).unwrap_or(false);
    let out = json!({"schema": OP_SCHEMA, "action": "submit-task", "ok": true, "already": already, "changed": !already,
        "view_id": view["id"], "view_digest": view["view_digest"], "order_id": order_id, "node_id": node_id, "node_digest": node["digest"],
        "task_id": task["id"], "task_digest": task["task_digest"], "task": task, "link_id": link["id"], "link_digest": link["link_digest"],
        "link_path": rel, "link": link});
    self_check(OP_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

pub fn assembly_view_execute_op(req: &Value) -> OpOutcome {
    if !req.is_object() { return Err(err("NF-AV-001", "assembly-view-execute 请求必须是 JSON object")); }
    let allowed = ["root", "order_id", "node_id", "confirm", "reason", "by", "at", "expected_view_digest", "expected_node_digest"];
    let (root, order_id) = base_view_req(req, &allowed)?;
    let (by, at, reason) = write_gate(req, "assembly-view-execute")?;
    let node_id = opt_str(req, "node_id")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-AV-001", "$.node_id", "缺必填字段 node_id"))?;
    let (view, _) = build_view(&root, &order_id)?;
    if let Some(e) = opt_str(req, "expected_view_digest")?.filter(|s| !s.trim().is_empty()) {
        if e.trim() != sv(&view, "view_digest") {
            return Err(err_at("NF-AV-010", "$.expected_view_digest", format!("装配视图已 stale：期望 {}，当前 {}", e.trim(), sv(&view, "view_digest"))).with_exit(3));
        }
    }
    let Some(node) = find_node(&view, &node_id) else {
        return Err(err_at("NF-AV-004", "$.node_id", format!("未知节点选择 {node_id}（不在装配视图 {} 中）", view["id"])));
    };
    if let Some(e) = opt_str(req, "expected_node_digest")?.filter(|s| !s.trim().is_empty()) {
        if e.trim() != sv(node, "digest") {
            return Err(err_at("NF-AV-010", "$.expected_node_digest", format!("节点 {node_id} 已 stale：期望 {}，当前 {}", e.trim(), sv(node, "digest"))).with_exit(3));
        }
    }
    let stage = sv(node, "kind");
    let Some(ga) = gate_action_for(stage) else {
        return Err(err_at("NF-AV-023", "$.node_id", format!("节点 {node_id}（{stage}）没有可执行的 V6-56 闸门动作；execute 不可用（不是写后门）")).with_exit(3));
    };
    if sv(node, "digest").is_empty() || sv(node, "state") == "not_available" {
        return Err(err_at("NF-AV-024", "$.node_id", format!("节点 {node_id} 为 not_available / 无 digest，不能执行")));
    }
    let gate_req = json!({"root": root.to_string_lossy().replace('\\', "/"), "action": ga, "subject": gate_subject(node),
        "confirm": true, "reason": reason, "by": by, "at": at});
    let (_, grec) = crate::human_confirmation::human_gate_apply_op(&gate_req)?;
    let out = json!({"schema": OP_SCHEMA, "action": "execute", "ok": true, "changed": true, "view_id": view["id"], "view_digest": view["view_digest"],
        "order_id": order_id, "node_id": node_id, "node_digest": node["digest"], "gate_action": ga, "gate_record": grec,
        "record_id": grec.get("id").cloned().unwrap_or(Value::Null), "already": grec.get("already").cloned().unwrap_or(json!(false)),
        "gate_digest": grec.get("gate_digest").cloned().unwrap_or(Value::Null)});
    self_check(OP_SCHEMA_NAME, &out)?;
    Ok((0, out))
}
