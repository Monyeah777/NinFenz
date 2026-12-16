//! V6-03：装配解释（Explain）—— `nf-provenance/1` 图构建 + `nf-source-card/1` 投影 + 独立校验。
//!
//! 只从真实的 order / plan / span(digest) 生成：fragment 是输出文档上的 UTF-16 锚（quote/prefix/suffix），
//! generated_by → act:Sxx → used 输入/资产/变量/模块/gate → order_ref(recipe pin) 的边全部是闭包。
//! 无源不产出：槽没有 step 声明 outputs/produces 含它 → 构建时 NF-EXPL-001（不落半份文件）。
//! 图是可复算的：provenance_digest = 除该字段外整个对象的 canonical sha256（无时间/随机/绝对路径）。

use crate::canonical::{digest_allow_float, digest_value, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::ops::{req_value, usage};
use crate::production_order as po;
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

pub const PROV_SCHEMA_NAME: &str = "nf-provenance";
pub const CARD_SCHEMA_NAME: &str = "nf-source-card";
pub const PROV_SCHEMA_VALUE: &str = "nf-provenance/1";
pub const CARD_SCHEMA_VALUE: &str = "nf-source-card/1";

fn fix_of(code: &str) -> String {
    crate::error::registry()
        .get(code)
        .map(|m| m.fix.clone())
        .unwrap_or_default()
}

fn issue(code: &str, path: &str, message: impl Into<String>) -> Value {
    json!({"code": code, "path": path, "message": message.into(), "fix": fix_of(code)})
}

fn err(code: &str, msg: impl Into<String>, path: &str) -> CoreError {
    CoreError::new(code).with_message(msg).at(path)
}

fn str_array(v: Option<&Value>) -> Vec<String> {
    v.and_then(Value::as_array)
        .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
        .unwrap_or_default()
}

/// step 声明的产出名：outputs ∪ produces（与 V6-02 dry-run 的 producers 同一个口径）。
fn step_produces(step: &Value) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    for key in ["outputs", "produces"] {
        for s in str_array(step.get(key)) {
            if !out.contains(&s) {
                out.push(s);
            }
        }
    }
    out
}

fn sha(s: &str) -> String {
    sha256_hex(s.as_bytes())
}

fn val_digest(v: &Value) -> String {
    digest_value(v).unwrap_or_else(|_| digest_allow_float(v))
}

fn utf16_quote(markdown: &str, start: u64, end: u64) -> Option<String> {
    let units: Vec<u16> = markdown.encode_utf16().collect();
    let (s, e) = (start as usize, end as usize);
    if s > e || e > units.len() {
        return None;
    }
    String::from_utf16(&units[s..e]).ok()
}

fn utf16_context(markdown: &str, start: u64, end: u64, n: usize) -> (String, String) {
    let units: Vec<u16> = markdown.encode_utf16().collect();
    let (s, e) = (start as usize, end as usize);
    let pre_from = s.saturating_sub(n);
    let suf_to = (e + n).min(units.len());
    let pre = String::from_utf16_lossy(&units[pre_from..s.min(units.len())]);
    let suf = String::from_utf16_lossy(&units[e.min(units.len())..suf_to]);
    (pre, suf)
}

fn module_ref(plan: &Value, module_id: &str) -> Value {
    let mods = plan.get("modules").and_then(Value::as_array);
    if let Some(ms) = mods {
        for m in ms {
            if m.get("id").and_then(Value::as_str) == Some(module_id) {
                return m.clone();
            }
        }
    }
    Value::Null
}

/// `assemble` 的 with_provenance=true 出口调用：从 order + plan + markdown + spans 构 provenance。
/// spans 是 UTF-16 [start,end) 的 {slot,section,start,end}（`assemble` 自己产生的）。
pub fn build_for_assemble(
    order: &Value,
    plan: &Value,
    markdown: &str,
    spans: &[Value],
) -> Result<Value, CoreError> {
    let oissues = po::check_invariants(order);
    if let Some(first) = oissues.first() {
        return Err(CoreError::new("NF-ORD-001")
            .with_message(format!("provenance 需要合法生产单：{}（path={}）", first.message, first.path))
            .at(first.path.clone()));
    }
    let plan_digest = digest_value(plan)?;
    let canonical_digest = digest_value(order)?;
    let frozen_digest = po::frozen_digest(order)?;
    let order_id = order.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let revision = order.get("revision").and_then(Value::as_i64).unwrap_or(1);
    let run_id = plan_digest[..16.min(plan_digest.len())].to_string();
    let artifact = "result.md".to_string();
    let artifact_digest = sha(markdown);

    let steps: Vec<Value> = plan.get("steps").and_then(Value::as_array).cloned().unwrap_or_default();
    let inputs: Vec<Value> = order.get("inputs").and_then(Value::as_array).cloned().unwrap_or_default();
    let assets: Vec<Value> = plan.get("assets").and_then(Value::as_array).cloned().unwrap_or_default();
    let modules: Vec<Value> = plan.get("modules").and_then(Value::as_array).cloned().unwrap_or_default();

    let mut input_idx: BTreeMap<String, usize> = BTreeMap::new();
    for (i, inp) in inputs.iter().enumerate() {
        if let Some(s) = inp.get("slot").and_then(Value::as_str) {
            input_idx.entry(s.to_string()).or_insert(i);
        }
    }
    let mut asset_idx: BTreeMap<String, usize> = BTreeMap::new();
    for (i, a) in assets.iter().enumerate() {
        if let Some(k) = a.get("key").and_then(Value::as_str) {
            asset_idx.entry(k.to_string()).or_insert(i);
        }
    }
    // producer：最后一个 outputs∪produces 含该槽的 step（确定性的「最终产出者」）。
    let mut producer: BTreeMap<String, String> = BTreeMap::new();
    for st in &steps {
        let sid = st.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        for name in step_produces(st) {
            producer.insert(name, sid.clone());
        }
    }

    // ---- fragments ----
    let units_len = markdown.encode_utf16().count();
    let mut fragments: Vec<Value> = Vec::new();
    let mut frag_step: Vec<(String, String)> = Vec::new(); // (fragment_id, step id)
    let mut frag_slot: Vec<(String, String)> = Vec::new();
    let mut seen_ids: BTreeSet<String> = BTreeSet::new();
    for (i, span) in spans.iter().enumerate() {
        let slot = span.get("slot").and_then(Value::as_str).unwrap_or("").to_string();
        let start = span.get("start").and_then(Value::as_u64).unwrap_or(0);
        let end = span.get("end").and_then(Value::as_u64).unwrap_or(0);
        if slot.is_empty() || start >= end || (end as usize) > units_len {
            return Err(err("NF-EXPL-001",
                format!("片段没有可锚定的来源/范围：span[{i}] slot={slot:?} start={start} end={end}"),
                &format!("$.spans[{i}]")));
        }
        let Some(quote) = utf16_quote(markdown, start, end) else {
            return Err(err("NF-EXPL-001", format!("span[{i}] 不是合法的 UTF-16 范围"), &format!("$.spans[{i}]")));
        };
        if quote.is_empty() {
            return Err(err("NF-EXPL-001", format!("span[{i}] 切出空片段"), &format!("$.spans[{i}]")));
        }
        let Some(step) = producer.get(&slot) else {
            return Err(err("NF-EXPL-001",
                format!("槽 {slot} 没有声明产出它的 step（plan.steps[].outputs/produces 不含 {slot}）；无源不产出"),
                &format!("$.spans[{i}].slot")));
        };
        let text_digest = sha(&quote);
        let fid_src = json!({"artifact": artifact, "start": start, "end": end, "text_digest": text_digest});
        let mut fid = format!("frag_{}", &digest_value(&fid_src)?[..16]);
        if !seen_ids.insert(fid.clone()) {
            // 同范围同摘要重复（同槽被两节引用）→ 仍给唯一 id（追加序号，确定性）。
            let mut k = 1usize;
            loop {
                let cand = format!("frag_{}", &digest_value(&json!({"src": fid_src, "k": k}))?[..16]);
                if seen_ids.insert(cand.clone()) {
                    fid = cand;
                    break;
                }
                k += 1;
            }
        }
        let (prefix, suffix) = utf16_context(markdown, start, end, 24);
        fragments.push(json!({
            "fragment_id": fid,
            "artifact": artifact,
            "start": start,
            "end": end,
            "text_digest": text_digest,
            "quote": quote,
            "prefix": prefix,
            "suffix": suffix,
            "generated_by": format!("act:{step}")
        }));
        frag_step.push((fid.clone(), step.clone()));
        frag_slot.push((fid, slot));
    }

    // ---- entities ----
    let mut entities: Vec<Value> = Vec::new();
    entities.push(json!({"id": "entity:order", "class": "Plan", "kind": "order", "ref": "order", "digest": canonical_digest}));
    entities.push(json!({"id": "entity:plan", "class": "Plan", "kind": "plan", "ref": "plan", "digest": plan_digest}));
    if let Some(recipe) = order.get("recipe").filter(|r| r.is_object()) {
        let d = recipe.get("digest").and_then(Value::as_str).unwrap_or("").to_string();
        if d.len() == 64 {
            entities.push(json!({"id": "entity:recipe", "class": "Plan", "kind": "recipe", "ref": "order.recipe", "digest": d, "version": recipe.get("version").cloned().unwrap_or(Value::Null)}));
        }
    }
    for (i, inp) in inputs.iter().enumerate() {
        let slot = inp.get("slot").and_then(Value::as_str).unwrap_or("");
        if slot.is_empty() { continue; }
        let mut e = json!({"id": format!("entity:input:{slot}"), "class": "Entity", "kind": "input", "ref": format!("$.inputs[{i}]"), "slot": slot});
        if let Some(d) = inp.get("digest").and_then(Value::as_str) {
            if d.len() == 64 { e["digest"] = json!(d); }
        }
        entities.push(e);
    }
    for (i, a) in assets.iter().enumerate() {
        let key = a.get("key").and_then(Value::as_str).unwrap_or("");
        let mut e = json!({"id": format!("entity:asset:{key}"), "class": "Entity", "kind": "asset", "ref": format!("$.assets[{i}]")});
        if let Some(v) = a.get("version") { if v.is_string() { e["version"] = v.clone(); } }
        if let Some(d) = a.get("digest").and_then(Value::as_str) { e["digest"] = json!(d); }
        entities.push(e);
    }
    for (i, m) in modules.iter().enumerate() {
        let id = m.get("id").and_then(Value::as_str).unwrap_or("");
        let ver = m.get("version").and_then(Value::as_str).unwrap_or("");
        let mut e = json!({"id": format!("entity:module:{id}@{ver}"), "class": "Entity", "kind": "module", "ref": format!("$.modules[{i}]")});
        if !ver.is_empty() { e["version"] = json!(ver); }
        if let Some(d) = m.get("digest").and_then(Value::as_str) { e["digest"] = json!(d); }
        entities.push(e);
    }
    // gate 实体（gate step 的 gate 定义摘要）与 step params 变量实体
    for (i, st) in steps.iter().enumerate() {
        let sid = st.get("id").and_then(Value::as_str).unwrap_or("");
        let ex = st.get("executor").and_then(Value::as_str).unwrap_or("");
        if ex == "gate" {
            if let Some(g) = st.get("gate").filter(|g| g.is_object()) {
                let d = val_digest(g);
                entities.push(json!({"id": format!("entity:gate:{sid}"), "class": "Entity", "kind": "gate", "ref": format!("$.steps[{i}].gate"), "digest": d, "prompt": g.get("prompt").cloned().unwrap_or(Value::Null), "block_on": g.get("block_on").cloned().unwrap_or(Value::Null)}));
            }
        }
        if let Some(params) = st.get("params").and_then(Value::as_object) {
            for (k, v) in params {
                entities.push(json!({"id": format!("entity:variable:{sid}:{k}"), "class": "Entity", "kind": "variable", "ref": format!("$.steps[{i}].params.{k}"), "name": k, "scope": "step", "step": sid, "value_digest": val_digest(v)}));
            }
        }
    }
    if let Some(params) = order.get("parameters").and_then(Value::as_object) {
        for (k, v) in params {
            entities.push(json!({"id": format!("entity:variable:order:{k}"), "class": "Entity", "kind": "variable", "ref": format!("$.parameters.{k}"), "name": k, "scope": "order", "value_digest": val_digest(v)}));
        }
    }

    // ---- activities ----
    let mut activities: Vec<Value> = Vec::new();
    let mut edges: Vec<Value> = Vec::new();
    let mut agents: Vec<Value> = Vec::new();
    let mut seen_agents: BTreeSet<String> = BTreeSet::new();
    let mut gaps: Vec<Value> = Vec::new();
    let mut activities_by_step: BTreeMap<String, usize> = BTreeMap::new();
    for (i, st) in steps.iter().enumerate() {
        let sid = st.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        let ex = st.get("executor").and_then(Value::as_str).unwrap_or("").to_string();
        let step_module = st.get("module").and_then(Value::as_str).unwrap_or("").to_string();
        let mref = if step_module.is_empty() { Value::Null } else { module_ref(plan, &step_module) };
        let module_label: Option<String> = if step_module.is_empty() { None } else {
            let ver = mref.get("version").and_then(Value::as_str).unwrap_or("");
            Some(if ver.is_empty() { step_module.clone() } else { format!("{step_module}@{ver}") })
        };
        let mut used: Vec<String> = Vec::new();
        let mut add_used = |id: String, role: &str, used: &mut Vec<String>, edges: &mut Vec<Value>| {
            if !used.contains(&id) { used.push(id.clone()); }
            edges.push(json!({"rel": "used", "from": format!("act:{sid}"), "to": id, "role": role}));
        };
        // 输入/资产（只记 plan 里显式声明为 inputs 的）
        for name in str_array(st.get("inputs")) {
            if input_idx.contains_key(&name) {
                add_used(format!("entity:input:{name}"), &format!("slot:{name}"), &mut used, &mut edges);
            } else if asset_idx.contains_key(&name) {
                add_used(format!("entity:asset:{name}"), &format!("asset:{name}"), &mut used, &mut edges);
            } else {
                gaps.push(json!({"code": "NF-EXPL-W01", "message": format!("step {sid} 的 input {name} 不是已知 order.input/asset（记入 gaps，不冒充来源）"), "path": format!("$.activities[{i}].used")}));
            }
        }
        // 上下文用的 order/recipe（used, role）；plan 用 hadPlan
        add_used("entity:order".to_string(), "order", &mut used, &mut edges);
        if entities.iter().any(|e| e["id"] == "entity:recipe") {
            add_used("entity:recipe".to_string(), "recipe", &mut used, &mut edges);
        }
        edges.push(json!({"rel": "hadPlan", "from": format!("act:{sid}"), "to": "entity:plan"}));
        if let Some(label) = &module_label {
            let eid = format!("entity:module:{label}");
            if entities.iter().any(|e| e["id"] == eid) {
                add_used(eid, &format!("module:{label}"), &mut used, &mut edges);
            }
            let aid = format!("agent:module:{label}");
            edges.push(json!({"rel": "wasAttributedTo", "from": format!("act:{sid}"), "to": aid}));
            if seen_agents.insert(aid.clone()) {
                agents.push(json!({"id": aid, "class": "SoftwareAgent", "name": step_module}));
            }
        }
        if let Some(params) = st.get("params").and_then(Value::as_object) {
            for k in params.keys() {
                add_used(format!("entity:variable:{sid}:{k}"), &format!("variable:{k}"), &mut used, &mut edges);
            }
        }
        if let Some(params) = order.get("parameters").and_then(Value::as_object) {
            for k in params.keys() {
                add_used(format!("entity:variable:order:{k}"), &format!("parameter:{k}"), &mut used, &mut edges);
            }
        }
        if ex == "gate" && entities.iter().any(|e| e["id"] == format!("entity:gate:{sid}")) {
            add_used(format!("entity:gate:{sid}"), "gate", &mut used, &mut edges);
        }
        let generated: Vec<String> = frag_step.iter().filter(|(_, s)| s == &sid).map(|(f, _)| f.clone()).collect();
        let inputs_digest = st.get("inputs_digest").and_then(Value::as_str).filter(|s| s.len() == 64)
            .map(String::from).unwrap_or_else(|| crate::ops::run::step_inputs_digest(st));
        activities_by_step.insert(sid.clone(), i);
        activities.push(json!({
            "id": format!("act:{sid}"),
            "class": "Activity",
            "step": sid,
            "executor": ex,
            "module": module_label,
            "inputs_digest": inputs_digest,
            "used": used,
            "generated": generated
        }));
    }

    // ---- fragment edges ----
    for (fid, step) in &frag_step {
        edges.push(json!({"rel": "wasGeneratedBy", "from": fid, "to": format!("act:{step}")}));
    }
    for ((fid, _), (_, slot)) in frag_step.iter().zip(frag_slot.iter()) {
        if input_idx.contains_key(slot) {
            edges.push(json!({"rel": "wasDerivedFrom", "from": fid, "to": format!("entity:input:{slot}"), "role": format!("slot:{slot}")}));
        }
    }

    let mut out = json!({
        "schema": PROV_SCHEMA_VALUE,
        "order_ref": {"order_id": order_id, "revision": revision, "canonical_digest": canonical_digest, "frozen_digest": frozen_digest},
        "plan_digest": plan_digest,
        "run_id": run_id,
        "artifact": artifact,
        "artifact_digest": artifact_digest,
        "fragments": fragments,
        "entities": entities,
        "activities": activities,
        "agents": agents,
        "edges": edges,
        "gaps": gaps
    });
    let d = digest_value(&out)?;
    out["provenance_digest"] = Value::String(d);
    let si = validate(PROV_SCHEMA_NAME, &out);
    if let Some(first) = si.first() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!("provenance 未过 nf-provenance schema 自检：{}（path={}）", first.message, first.path))
            .at(first.path.clone())
            .with_exit(3));
    }
    Ok(out)
}

fn ids_of(prov: &Value) -> BTreeSet<String> {
    let mut ids: BTreeSet<String> = BTreeSet::new();
    for key in ["fragments", "entities", "activities", "agents"] {
        if let Some(arr) = prov.get(key).and_then(Value::as_array) {
            for x in arr {
                if let Some(id) = x.get("fragment_id").or_else(|| x.get("id")).and_then(Value::as_str) {
                    ids.insert(id.to_string());
                }
            }
        }
    }
    ids
}

fn dup_ids(prov: &Value, key: &str, id_key: &str, out: &mut Vec<Value>) {
    let mut seen: BTreeSet<&str> = BTreeSet::new();
    if let Some(arr) = prov.get(key).and_then(Value::as_array) {
        for (i, x) in arr.iter().enumerate() {
            let id = x.get(id_key).and_then(Value::as_str).unwrap_or("");
            if !seen.insert(id) {
                out.push(issue("NF-EXPL-005", &format!("$.{key}[{i}].{id_key}"), format!("id 重复：{id}")));
            }
        }
    }
}

/// 纯校验：schema → digest → 片段摘要 → 引用闭包 → 覆盖。返回 issues（空 = pass）。
pub fn check_internal(prov: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    let si = validate(PROV_SCHEMA_NAME, prov);
    if !si.is_empty() {
        for i in si { issues.push(issue("NF-EXPL-005", &i.path, i.message)); }
        return issues;
    }
    // digest 复算
    let mut without = prov.clone();
    let claimed = without.as_object_mut().and_then(|m| m.remove("provenance_digest"))
        .and_then(|v| v.as_str().map(String::from)).unwrap_or_default();
    match digest_value(&without) {
        Ok(actual) => {
            if actual != claimed {
                issues.push(issue("NF-EXPL-002", "$.provenance_digest",
                    format!("provenance_digest 不符：声明 {claimed}，实际 {actual}（内容被改/损坏）")));
            }
        }
        Err(e) => issues.push(issue("NF-EXPL-002", "$.provenance_digest", format!("provenance 不可 canonical 复算：{}", e.message))),
    }
    dup_ids(prov, "fragments", "fragment_id", &mut issues);
    dup_ids(prov, "entities", "id", &mut issues);
    dup_ids(prov, "activities", "id", &mut issues);
    dup_ids(prov, "agents", "id", &mut issues);
    let ids = ids_of(prov);
    let frags = prov.get("fragments").and_then(Value::as_array).cloned().unwrap_or_default();
    let acts = prov.get("activities").and_then(Value::as_array).cloned().unwrap_or_default();
    let act_ids: BTreeSet<&str> = acts.iter().filter_map(|a| a.get("id").and_then(Value::as_str)).collect();
    let frag_ids: BTreeSet<&str> = frags.iter().filter_map(|f| f.get("fragment_id").and_then(Value::as_str)).collect();
    let edges = prov.get("edges").and_then(Value::as_array).cloned().unwrap_or_default();
    for (i, f) in frags.iter().enumerate() {
        let fid = f.get("fragment_id").and_then(Value::as_str).unwrap_or("");
        let start = f.get("start").and_then(Value::as_u64).unwrap_or(0);
        let end = f.get("end").and_then(Value::as_u64).unwrap_or(0);
        if start >= end {
            issues.push(issue("NF-EXPL-004", &format!("$.fragments[{i}].start"), format!("fragment {fid} 的 start>=end")));
        }
        let quote = f.get("quote").and_then(Value::as_str).unwrap_or("");
        let td = f.get("text_digest").and_then(Value::as_str).unwrap_or("");
        if sha(quote) != td {
            issues.push(issue("NF-EXPL-002", &format!("$.fragments[{i}].text_digest"),
                format!("fragment {fid} 的 text_digest != sha256(quote)（片段被改）")));
        }
        let gen = f.get("generated_by").and_then(Value::as_str).unwrap_or("");
        let wg: Vec<&Value> = edges.iter().filter(|e| e.get("rel").and_then(Value::as_str) == Some("wasGeneratedBy")
            && e.get("from").and_then(Value::as_str) == Some(fid)).collect();
        if !act_ids.contains(gen) || wg.is_empty() {
            issues.push(issue("NF-EXPL-004", &format!("$.fragments[{i}].generated_by"),
                format!("fragment {fid} 没有被任何存在的 activity 生成（unexplained）")));
        } else if wg.len() != 1 || wg[0].get("to").and_then(Value::as_str) != Some(gen) {
            issues.push(issue("NF-EXPL-004", &format!("$.fragments[{i}].generated_by"),
                format!("fragment {fid} 的 wasGeneratedBy 边不唯一或与 generated_by 不一致")));
        }
    }
    for (i, a) in acts.iter().enumerate() {
        let aid = a.get("id").and_then(Value::as_str).unwrap_or("");
        let used: usize = edges.iter().filter(|e| e.get("rel").and_then(Value::as_str) == Some("used")
            && e.get("from").and_then(Value::as_str) == Some(aid)).count();
        if used == 0 {
            issues.push(issue("NF-EXPL-004", &format!("$.activities[{i}].used"), format!("activity {aid} 没有任何 used 边（不知道用了什么）")));
        }
        if let Some(gen) = a.get("generated").and_then(Value::as_array) {
            for g in gen {
                if let Some(s) = g.as_str() {
                    if !frag_ids.contains(s) {
                        issues.push(issue("NF-EXPL-004", &format!("$.activities[{i}].generated"), format!("activity {aid} 声称生成不存在的 fragment {s}")));
                    }
                }
            }
        }
    }
    for (i, e) in edges.iter().enumerate() {
        for end in ["from", "to"] {
            let id = e.get(end).and_then(Value::as_str).unwrap_or("");
            if !ids.contains(id) {
                issues.push(issue("NF-EXPL-004", &format!("$.edges[{i}].{end}"), format!("悬空引用：{id} 不在 fragments/entities/activities/agents 里")));
            }
        }
    }
    issues
}

fn first_issue_error(issues: &[Value]) -> CoreError {
    let first = issues.first().cloned().unwrap_or(Value::Null);
    let code = first.get("code").and_then(Value::as_str).unwrap_or("NF-EXPL-002");
    let msg = first.get("message").and_then(Value::as_str).unwrap_or("provenance 校验失败");
    let path = first.get("path").and_then(Value::as_str).unwrap_or("$");
    CoreError::new(code).with_message(msg.to_string()).at(path.to_string())
}

/// 上下文过期检查：order revision/frozen digest、plan digest、run_id 对不上 → NF-EXPL-003。
/// artifact 文本给出时还复算 artifact_digest（不符 → NF-EXPL-002）。
pub fn check_context(
    prov: &Value,
    order: Option<&Value>,
    plan: Option<&Value>,
    run: Option<&Value>,
    artifact: Option<&str>,
) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    let oref = prov.get("order_ref").cloned().unwrap_or(Value::Null);
    if let Some(o) = order {
        let oid = o.get("id").and_then(Value::as_str).unwrap_or("");
        let rev = o.get("revision").and_then(Value::as_i64).unwrap_or(0);
        if oref.get("order_id").and_then(Value::as_str) != Some(oid)
            || oref.get("revision").and_then(Value::as_i64) != Some(rev) {
            issues.push(issue("NF-EXPL-003", "$.order_ref",
                format!("provenance 属于另一版生产单：{}/r{}，当前 {}/r{}",
                    oref.get("order_id").and_then(Value::as_str).unwrap_or(""),
                    oref.get("revision").and_then(Value::as_i64).unwrap_or(0), oid, rev)));
        } else if let Ok(fd) = po::frozen_digest(o) {
            if oref.get("frozen_digest").and_then(Value::as_str) != Some(fd.as_str()) {
                issues.push(issue("NF-EXPL-003", "$.order_ref.frozen_digest",
                    "order 的 inputs/recipe/parameters/targets/gates 已变（frozen_digest 不同），旧 provenance 过期"));
            }
        }
    }
    if let Some(p) = plan {
        if let Ok(d) = digest_value(p) {
            if prov.get("plan_digest").and_then(Value::as_str) != Some(d.as_str()) {
                issues.push(issue("NF-EXPL-003", "$.plan_digest", "plan digest 与 provenance 记录不符（计划已变），旧解释过期"));
            }
        }
    }
    if let Some(r) = run {
        for (k, path) in [("run_id", "$.run_id"), ("plan_digest", "$.plan_digest")] {
            if r.get(k).and_then(Value::as_str) != prov.get(k).and_then(Value::as_str) {
                issues.push(issue("NF-EXPL-003", path, format!("run.{k} 与 provenance 不符（不是同一次运行）")));
            }
        }
        if let Some(ro) = r.get("order_ref").filter(|x| x.is_object()) {
            if ro.get("order_id").and_then(Value::as_str) != oref.get("order_id").and_then(Value::as_str)
                || ro.get("revision").and_then(Value::as_i64) != oref.get("revision").and_then(Value::as_i64) {
                issues.push(issue("NF-EXPL-003", "$.order_ref", "run.order_ref 与 provenance.order_ref 不一致"));
            }
        }
    }
    if let Some(text) = artifact {
        if sha(text) != prov.get("artifact_digest").and_then(Value::as_str).unwrap_or("") {
            issues.push(issue("NF-EXPL-002", "$.artifact_digest", "artifact 文本 sha256 与 provenance.artifact_digest 不符（产物被改）"));
        }
    }
    issues
}

fn find_entity<'a>(prov: &'a Value, id: &str) -> Option<&'a Value> {
    prov.get("entities").and_then(Value::as_array).and_then(|a| a.iter().find(|e| e.get("id").and_then(Value::as_str) == Some(id)))
}

fn role_name(role: &str) -> (&str, &str) {
    role.split_once(':').unwrap_or((role, ""))
}

/// 由 provenance 图上的一条 fragment 投影出 nf-source-card/1（只读，不新增真相）。
pub fn source_card(prov: &Value, fragment_id: &str) -> Result<Value, CoreError> {
    let frags = prov.get("fragments").and_then(Value::as_array).cloned().unwrap_or_default();
    let (fi, f) = frags.iter().enumerate().find(|(_, x)| x.get("fragment_id").and_then(Value::as_str) == Some(fragment_id))
        .ok_or_else(|| err("NF-EXPL-006", format!("fragment 不存在：{fragment_id}（用 --list 看全部 fragment_id）"), "$.fragment_id"))?;
    let acts = prov.get("activities").and_then(Value::as_array).cloned().unwrap_or_default();
    let gen = f.get("generated_by").and_then(Value::as_str).unwrap_or("");
    let (ai, a) = acts.iter().enumerate().find(|(_, x)| x.get("id").and_then(Value::as_str) == Some(gen))
        .ok_or_else(|| err("NF-EXPL-004", format!("fragment 的 generated_by 不存在：{gen}"), "$.fragments.generated_by"))?;
    let edges = prov.get("edges").and_then(Value::as_array).cloned().unwrap_or_default();
    let used_edges: Vec<&Value> = edges.iter().filter(|e| e.get("rel").and_then(Value::as_str) == Some("used")
        && e.get("from").and_then(Value::as_str) == Some(gen)).collect();
    let mut slots: Vec<Value> = Vec::new();
    let mut assets: Vec<Value> = Vec::new();
    let mut variables: Vec<Value> = Vec::new();
    let mut gate: Value = Value::Null;
    let mut links: Vec<Value> = Vec::new();
    links.push(json!({"kind": "fragment", "id": fragment_id, "doc": "provenance", "ref": format!("$.fragments[{fi}]")}));
    links.push(json!({"kind": "activity", "id": gen, "doc": "provenance", "ref": format!("$.activities[{ai}]")}));
    links.push(json!({"kind": "order", "id": "entity:order", "doc": "order", "ref": "$"}));
    links.push(json!({"kind": "plan", "id": "entity:plan", "doc": "plan", "ref": "$"}));
    if find_entity(prov, "entity:recipe").is_some() {
        links.push(json!({"kind": "recipe", "id": "entity:recipe", "doc": "order", "ref": "$.recipe"}));
    }
    for e in &used_edges {
        let to = e.get("to").and_then(Value::as_str).unwrap_or("");
        let role = e.get("role").and_then(Value::as_str).unwrap_or("");
        let (kind, name) = role_name(role);
        let Some(ent) = find_entity(prov, to) else { continue };
        match kind {
            "slot" => {
                slots.push(json!({"slot": ent.get("slot").and_then(Value::as_str).unwrap_or(name),
                    "ref": ent.get("ref").cloned().unwrap_or(Value::Null),
                    "digest": ent.get("digest").cloned().unwrap_or(Value::Null)}));
                links.push(json!({"kind": "input", "id": to, "doc": "order", "ref": ent.get("ref").cloned().unwrap_or(Value::Null)}));
            }
            "asset" => {
                assets.push(json!({"key": name, "version": ent.get("version").cloned().unwrap_or(Value::Null),
                    "digest": ent.get("digest").cloned().unwrap_or(Value::Null), "ref": ent.get("ref").cloned().unwrap_or(Value::Null)}));
                links.push(json!({"kind": "asset", "id": to, "doc": "plan", "ref": ent.get("ref").cloned().unwrap_or(Value::Null)}));
            }
            "variable" | "parameter" => {
                variables.push(json!({"name": name, "scope": if kind == "parameter" { "order" } else { "step" },
                    "value_digest": ent.get("value_digest").cloned().unwrap_or(Value::Null),
                    "ref": ent.get("ref").cloned().unwrap_or(Value::Null)}));
                let doc = if kind == "parameter" { "order" } else { "plan" };
                links.push(json!({"kind": "variable", "id": to, "doc": doc, "ref": ent.get("ref").cloned().unwrap_or(Value::Null)}));
            }
            "gate" => {
                gate = json!({"step": a.get("step").cloned().unwrap_or(Value::Null),
                    "prompt": ent.get("prompt").cloned().unwrap_or(Value::Null),
                    "block_on": ent.get("block_on").cloned().unwrap_or(Value::Null),
                    "digest": ent.get("digest").cloned().unwrap_or(Value::Null),
                    "ref": ent.get("ref").cloned().unwrap_or(Value::Null)});
                links.push(json!({"kind": "gate", "id": to, "doc": "plan", "ref": ent.get("ref").cloned().unwrap_or(Value::Null)}));
            }
            "module" => { links.push(json!({"kind": "module", "id": to, "doc": "plan", "ref": ent.get("ref").cloned().unwrap_or(Value::Null)})); }
            _ => {}
        }
    }
    // V6-07：links[] 附加统一地址（原 kind/id/doc/ref 字段保留，兼容 V6-03）。
    {
        let oref_v = prov.get("order_ref").cloned().unwrap_or(Value::Null);
        let oid = oref_v.get("order_id").and_then(Value::as_str).unwrap_or("");
        let rev = oref_v.get("revision").and_then(Value::as_i64);
        for l in links.iter_mut() {
            let kind = l.get("kind").and_then(Value::as_str).unwrap_or("").to_string();
            let id = l.get("id").and_then(Value::as_str).unwrap_or("").to_string();
            let addr: Option<String> = match kind.as_str() {
                "order" => crate::address::order_uri(oid, rev),
                "input" => {
                    let slot = id.strip_prefix("entity:input:").unwrap_or(id.as_str());
                    crate::address::order_slot_uri(oid, rev, slot)
                }
                "module" => {
                    let label = id.strip_prefix("entity:module:").unwrap_or(id.as_str());
                    match label.rsplit_once('@') {
                        Some((mid, ver)) => crate::address::module_uri(mid, ver),
                        None => crate::address::module_uri(label, ""),
                    }
                }
                "asset" => {
                    let key = id.strip_prefix("entity:asset:").unwrap_or(id.as_str());
                    crate::address::asset_uri(key)
                }
                _ => None,
            };
            if let Some(x) = addr {
                l["address"] = json!(x);
            }
        }
    }

    let module_label = a.get("module").and_then(Value::as_str).map(String::from);
    let module = match &module_label {
        None => Value::Null,
        Some(label) => {
            let id = label.split('@').next().unwrap_or(label);
            let ver = label.split_once('@').map(|(_, v)| v).unwrap_or("");
            let ent = find_entity(prov, &format!("entity:module:{label}"));
            let mut m = json!({"id": id, "version": if ver.is_empty() { Value::Null } else { Value::String(ver.to_string()) },
                "digest": ent.and_then(|e| e.get("digest")).cloned().unwrap_or(Value::Null),
                "ref": ent.and_then(|e| e.get("ref")).cloned().unwrap_or(Value::Null)});
            m["agent"] = json!(format!("agent:module:{label}"));
            m
        }
    };
    let transforms = json!([{"step": a.get("step").cloned().unwrap_or(Value::Null),
        "executor": a.get("executor").cloned().unwrap_or(Value::Null),
        "inputs_digest": a.get("inputs_digest").cloned().unwrap_or(Value::Null),
        "module": a.get("module").cloned().unwrap_or(Value::Null)}]);
    let anchor = json!({"start": f["start"], "end": f["end"], "text_digest": f["text_digest"],
        "quote": f["quote"], "prefix": f["prefix"], "suffix": f["suffix"]});
    let mut card = json!({
        "schema": CARD_SCHEMA_VALUE,
        "fragment_id": fragment_id,
        "anchor": anchor,
        "order_ref": prov["order_ref"],
        "plan_digest": prov["plan_digest"],
        "run_id": prov["run_id"],
        "artifact": prov["artifact"],
        "slots": slots,
        "module": module,
        "assets": assets,
        "variables": variables,
        "transforms": transforms,
        "gate": gate,
        "links": links,
        "gaps": prov["gaps"],
        "provenance_digest": prov["provenance_digest"]
    });
    let ci = validate(CARD_SCHEMA_NAME, &card);
    if let Some(first) = ci.first() {
        return Err(CoreError::new("NF-EXPL-005")
            .with_message(format!("来源卡未过 nf-source-card schema：{}（path={}）", first.message, first.path))
            .at(first.path.clone()));
    }
    // card 只读投影：不需要额外 digest；原样附带 provenance_digest 供三面对照。
    let _ = &mut card;
    Ok(card)
}

fn coverage_unexplained(prov: &Value) -> Vec<String> {
    let acts: BTreeSet<String> = prov.get("activities").and_then(Value::as_array)
        .map(|a| a.iter().filter_map(|x| x.get("id").and_then(Value::as_str).map(String::from)).collect())
        .unwrap_or_default();
    let mut out: Vec<String> = Vec::new();
    if let Some(fr) = prov.get("fragments").and_then(Value::as_array) {
        for f in fr {
            let fid = f.get("fragment_id").and_then(Value::as_str).unwrap_or("").to_string();
            let gen = f.get("generated_by").and_then(Value::as_str).unwrap_or("");
            if fid.is_empty() || !acts.contains(gen) {
                out.push(fid);
            }
        }
    }
    out
}

/// op `assemble-explain`：读 provenance（+ 可选上下文做 stale 检查）→ 来源卡或 coverage。
/// 不给 fragment_id → nf-explain-coverage/1（全部 fragment_id + unexplained[]）。
pub fn assemble_explain(req: &Value) -> OpOutcome {
    let prov = req_value(req, "provenance")?;
    // 读路径的预算：10,000 片段 provenance 上单次来源卡 p95 ≤ 200 ms。整图 schema+digest+闭包复算
    // 交给独立的 assemble-explain-check；assemble-explain 只做廉价形状门 + 上下文 stale 检查 + 投影。
    if prov.get("schema").and_then(Value::as_str) != Some(PROV_SCHEMA_VALUE) {
        return Err(CoreError::new("NF-EXPL-005")
            .with_message("provenance 不是 nf-provenance/1（先用 assemble-explain-check 校验）")
            .at("$.provenance.schema"));
    }
    let ctx = check_context(prov, req.get("order"), req.get("plan"), req.get("run"),
        req.get("artifact").and_then(Value::as_str));
    if !ctx.is_empty() {
        return Err(first_issue_error(&ctx));
    }
    if let Some(fid) = req.get("fragment_id").and_then(Value::as_str) {
        let card = source_card(prov, fid)?;
        return Ok((0, card));
    }
    let frags = prov.get("fragments").and_then(Value::as_array).cloned().unwrap_or_default();
    let acts = prov.get("activities").and_then(Value::as_array).cloned().unwrap_or_default();
    let edges = prov.get("edges").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut rows: Vec<Value> = Vec::new();
    for f in &frags {
        let fid = f.get("fragment_id").and_then(Value::as_str).unwrap_or("");
        let gen = f.get("generated_by").and_then(Value::as_str).unwrap_or("");
        let slot = acts.iter().find(|a| a.get("id").and_then(Value::as_str) == Some(gen))
            .and_then(|_| edges.iter().find(|e| e.get("rel").and_then(Value::as_str) == Some("used")
                && e.get("from").and_then(Value::as_str) == Some(gen)
                && e.get("role").and_then(Value::as_str).map(|r| r.starts_with("slot:")).unwrap_or(false))
                .and_then(|e| e.get("role").and_then(Value::as_str)).map(|r| r.trim_start_matches("slot:").to_string()));
        rows.push(json!({
            "fragment_id": fid,
            "artifact": f.get("artifact").cloned().unwrap_or(Value::Null),
            "start": f.get("start").cloned().unwrap_or(Value::Null),
            "end": f.get("end").cloned().unwrap_or(Value::Null),
            "text_digest": f.get("text_digest").cloned().unwrap_or(Value::Null),
            "generated_by": gen,
            "slot": slot
        }));
    }
    let unexplained = coverage_unexplained(prov);
    let total = frags.len();
    Ok((0, json!({
        "schema": "nf-explain-coverage/1",
        "order_ref": prov["order_ref"],
        "plan_digest": prov["plan_digest"],
        "run_id": prov["run_id"],
        "total": total,
        "explained": total - unexplained.len(),
        "unexplained": unexplained,
        "fragments": rows,
        "provenance_digest": prov["provenance_digest"]
    })))
}

/// op `assemble-explain-check`：独立复算 coverage + 引用闭包 + digest + 上下文 stale。
/// 返回 nf-explain-check/1；`verdict=fail` 时 dispatch 的 maybe_fail 把它变成 exit 1。
pub fn assemble_explain_check(req: &Value) -> OpOutcome {
    let prov = req_value(req, "provenance")?;
    let mut issues = check_internal(prov);
    issues.extend(check_context(prov, req.get("order"), req.get("plan"), req.get("run"),
        req.get("artifact").and_then(Value::as_str)));
    let total = prov.get("fragments").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
    let unexplained = coverage_unexplained(prov);
    let pass = issues.is_empty();
    Ok((0, json!({
        "schema": "nf-explain-check/1",
        "ok": pass,
        "verdict": if pass { "pass" } else { "fail" },
        "issues": issues,
        "coverage": {
            "total": total,
            "explained": total - unexplained.len(),
            "unexplained": unexplained
        },
        "provenance_digest": prov.get("provenance_digest").cloned().unwrap_or(Value::Null)
    })))
}

/// op `assemble-explain-state`：失败/门停时的状态解释（不依赖已产出的 provenance）。
/// 只读 run state + plan：卡在哪一步、读了什么 input、门 prompt/block_on、哪些步没产出。
pub fn assemble_explain_state(req: &Value) -> OpOutcome {
    let run = req_value(req, "run")?;
    let plan = req_value(req, "plan")?;
    let psteps = plan.get("steps").and_then(Value::as_array).cloned().unwrap_or_default();
    let rsteps = run.get("steps").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut produced: Vec<Value> = Vec::new();
    let mut not_produced: Vec<Value> = Vec::new();
    for s in &rsteps {
        let id = s.get("id").cloned().unwrap_or(Value::Null);
        if s.get("status").and_then(Value::as_str) == Some("done") {
            produced.push(id);
        } else {
            not_produced.push(id);
        }
    }
    let next = run.get("next").and_then(Value::as_str).unwrap_or("");
    let blocked_step = if next.is_empty() {
        Value::Null
    } else {
        match psteps.iter().find(|s| s.get("id").and_then(Value::as_str) == Some(next)) {
            Some(st) => {
                let mut b = json!({
                    "step": next,
                    "executor": st.get("executor").cloned().unwrap_or(Value::Null),
                    "inputs": st.get("inputs").cloned().unwrap_or(json!([])),
                    "input_digest": st.get("inputs_digest").cloned().unwrap_or(Value::Null),
                    "module": st.get("module").cloned().unwrap_or(Value::Null),
                    "gate": st.get("gate").cloned().unwrap_or(Value::Null),
                    "missing": [],
                    "unknowns": ["本步尚未产出；未产出的片段不冒充存在"]
                });
                if let Some(g) = st.get("gate") {
                    b["prompt"] = g.get("prompt").cloned().unwrap_or(Value::Null);
                    b["block_on"] = g.get("block_on").cloned().unwrap_or(Value::Null);
                }
                b
            }
            None => json!({"step": next, "note": "run.next 不在 plan.steps 里"})
        }
    };
    Ok((0, json!({
        "schema": "nf-state-explanation/1",
        "run_id": run.get("run_id").cloned().unwrap_or(Value::Null),
        "status": run.get("status").cloned().unwrap_or(Value::Null),
        "next": run.get("next").cloned().unwrap_or(Value::Null),
        "gate": run.get("gate").cloned().unwrap_or(Value::Null),
        "blocked_step": blocked_step,
        "produced_steps": produced,
        "not_produced_steps": not_produced,
        "note": "未产出的片段不冒充存在：只有已 done 的 step 才有 artifact；provenance.fragments 只记录真实产出"
    })))
}
