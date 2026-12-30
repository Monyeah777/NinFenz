//! Core op surface for the port-contract runtime. Read-only first; write/conserve
//! boundaries stay with the AssetLedger and existing consent mechanisms.

use crate::asset_ledger::AssetLedger;
use crate::error::{CoreError, OpOutcome};
use crate::port_graph::check_port_graph;
use crate::port_runtime::PortRuntime;
use crate::port_scheduler::compute_stale_nodes;
use serde_json::{json, Value};
use std::path::Path;

fn err(message: impl Into<String>) -> CoreError { CoreError::new("NF-PTR-020").with_message(message) }

fn runtime_for(req: &Value) -> Result<PortRuntime, CoreError> {
    let mut rt = PortRuntime::bundled()?;
    if let Some(root) = req.get("root").and_then(Value::as_str) { if !root.is_empty() { rt = rt.with_ledger(&AssetLedger::new(Path::new(root)))?; } }
    if let Some(extra) = req.get("providers").and_then(Value::as_array) { rt = rt.with_providers(extra); }
    if let Some(extra) = req.get("contracts").and_then(Value::as_array) { rt = rt.with_contracts(extra)?; }
    Ok(rt)
}

/// Read-only: route requirements with bundled catalog + optional accepted assets + extra providers.
pub fn port_route(req: &Value) -> OpOutcome {
    let requirements = req.get("requirements").and_then(Value::as_array).ok_or_else(|| err("requirements array is required"))?;
    let rt = runtime_for(req)?;
    Ok((0, rt.route(requirements)?))
}

/// Read-only: closure planning over contract-bearing inputs of a production order.
pub fn order_port_plan(req: &Value) -> OpOutcome {
    let order = req.get("order").ok_or_else(|| err("order is required"))?;
    let seeds: Vec<String> = match req.get("seeds") { None => Vec::new(), Some(Value::Array(a)) if a.iter().all(Value::is_string) => a.iter().filter_map(Value::as_str).map(str::to_string).collect(), _ => return Err(err("seeds must be an array of contract ids")) };
    let allow_write = req.get("allow_write").and_then(Value::as_bool).unwrap_or(false);
    let allow_degraded = req.get("allow_degraded").and_then(Value::as_bool).unwrap_or(false);
    let rt = runtime_for(req)?;
    Ok((0, crate::template_ports::plan_order_closure(rt.catalog(), rt.providers(), order, &seeds, allow_write, allow_degraded)?))
}

/// Read-only: closure planning over a production order batch matched by order_id.
pub fn order_batch_port_plan(req: &Value) -> OpOutcome {
    let batch = req.get("batch").ok_or_else(|| err("batch is required"))?;
    let orders: Vec<Value> = match req.get("orders") { None => Vec::new(), Some(Value::Array(a)) => a.clone(), _ => return Err(err("orders must be an array of production orders")) };
    let seeds: Vec<String> = match req.get("seeds") { None => Vec::new(), Some(Value::Array(a)) if a.iter().all(Value::is_string) => a.iter().filter_map(Value::as_str).map(str::to_string).collect(), _ => return Err(err("seeds must be an array of contract ids")) };
    let allow_write = req.get("allow_write").and_then(Value::as_bool).unwrap_or(false);
    let allow_degraded = req.get("allow_degraded").and_then(Value::as_bool).unwrap_or(false);
    let rt = runtime_for(req)?;
    Ok((0, crate::template_ports::plan_batch_port_closure(rt.catalog(), rt.providers(), batch, &orders, &seeds, allow_write, allow_degraded)?))
}

/// Read-only: recompute the route plan for the same identity against the current
/// provider pool/ledger and diff it against a previously saved plan.
pub fn port_plan_stale(req: &Value) -> OpOutcome {
    let previous = req.get("previous").ok_or_else(|| err("previous is required"))?;
    let schema = previous.get("schema").and_then(Value::as_str).unwrap_or("");
    let seeds: Vec<String> = match req.get("seeds") {
        None => if schema == "nf-port-closure-plan/1" { previous.get("seeds").and_then(Value::as_array).map(|a| a.iter().filter_map(Value::as_str).map(str::to_string).collect()).unwrap_or_default() } else { Vec::new() },
        Some(Value::Array(a)) if a.iter().all(Value::is_string) => a.iter().filter_map(Value::as_str).map(str::to_string).collect(),
        _ => return Err(err("seeds must be an array of contract ids")),
    };
    let flag = |name: &str| -> bool {
        match req.get(name).and_then(Value::as_bool) { Some(b) => b, None => if schema == "nf-port-closure-plan/1" { previous.get(name).and_then(Value::as_bool).unwrap_or(false) } else { false } }
    };
    let allow_write = flag("allow_write");
    let allow_degraded = flag("allow_degraded");
    let rt = runtime_for(req)?;
    let current = match schema {
        "nf-template-route-plan/1" => { let template = req.get("template").ok_or_else(|| err("template is required for nf-template-route-plan/1"))?; crate::template_ports::plan_template_closure(rt.catalog(), rt.providers(), template, &seeds, allow_write, allow_degraded)? }
        "nf-order-route-plan/1" => { let order = req.get("order").ok_or_else(|| err("order is required for nf-order-route-plan/1"))?; crate::template_ports::plan_order_closure(rt.catalog(), rt.providers(), order, &seeds, allow_write, allow_degraded)? }
        "nf-order-batch-route-plan/1" => {
            let batch = req.get("batch").ok_or_else(|| err("batch is required for nf-order-batch-route-plan/1"))?;
            let orders: Vec<Value> = match req.get("orders") { None => Vec::new(), Some(Value::Array(a)) => a.clone(), _ => return Err(err("orders must be an array of production orders")) };
            crate::template_ports::plan_batch_port_closure(rt.catalog(), rt.providers(), batch, &orders, &seeds, allow_write, allow_degraded)?
        }
        "nf-port-closure-plan/1" => {
            let goal = previous.get("goal").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("previous closure plan has no goal"))?;
            crate::port_router::plan_port_closure(rt.catalog(), rt.providers(), goal, &seeds, allow_write, allow_degraded)?
        }
    _ => return Err(err("previous must be a supported route plan (template/order/batch/closure)")),
    };
    let mut diff = crate::port_scheduler::diff_route_plan_staleness(previous, &current)?;
    diff["refreshed_plan"] = current;
    Ok((0, diff))
}

/// Read-only: route exactly one requirement and execute the chosen read-only
/// core_op provider with the supplied request. Write/plugin/skill providers and
/// self-recursion are refused, so this never bypasses a capability bucket.
pub fn port_call(req: &Value) -> OpOutcome {
    let requirements = req.get("requirements").and_then(Value::as_array).ok_or_else(|| err("requirements array is required"))?;
    if requirements.len() != 1 { return Err(err("port-call accepts exactly one requirement")); }
    let request = req.get("request").ok_or_else(|| err("request is required"))?;
    if !request.is_object() { return Err(err("request must be an object")); }
    let rt = runtime_for(req)?;
    let plan = rt.route(requirements)?;
    if plan.get("routable").and_then(Value::as_bool) != Some(true) {
        return Err(CoreError::new("NF-PTR-021").with_message(format!("requirement is not routable: {}", plan.pointer("/requirements/0/missing").cloned().unwrap_or(Value::Null))));
    }
    let chosen = plan.pointer("/requirements/0/chosen").ok_or_else(|| CoreError::new("NF-PTR-021").with_message("no chosen provider"))?;
    let pid = chosen.get("provider_id").and_then(Value::as_str).unwrap_or("");
    let op = pid.strip_prefix("core_op:").ok_or_else(|| CoreError::new("NF-PTR-022").with_message(format!("port-call can only execute core_op providers, got {pid}")))?;
    if op == "port-call" { return Err(CoreError::new("NF-PTR-022").with_message("port-call cannot execute itself")); }
    let provider = rt.providers().iter().find(|p| p.get("id").and_then(Value::as_str) == Some(pid))
        .ok_or_else(|| CoreError::new("NF-PTR-022").with_message(format!("chosen provider {pid} missing from runtime")))?;
    let read_only = provider.get("side_effect").and_then(Value::as_str) == Some("read")
        && provider.get("kind").and_then(Value::as_str) == Some("core_op")
        && provider.get("consent_required").and_then(Value::as_bool) != Some(true);
    if !read_only {
        return Err(CoreError::new("NF-PTR-022").with_message(format!("port-call only executes read-only core_op providers; {pid} refused")));
    }
    let env = crate::ops::dispatch(op, request);
    Ok((0, json!({
        "schema":"nf-port-exec-result/1", "ok":env.ok, "provider_id":pid, "op":op,
        "requirement":plan.pointer("/requirements/0/contract").cloned().unwrap_or(Value::Null),
        "route_plan_digest":plan.get("plan_digest").cloned().unwrap_or(Value::Null),
        "result":env.result, "error":env.error
    })))
}

fn invoke_plan_in_bucket(req: &Value, bucket: &str, label: &str) -> OpOutcome {
    if req.get("requirements").is_some() || req.get("request").is_some() {
        return Err(err(format!("{label}: provide either requirements+request or plan+requests, not both")));
    }
    let plan = req.get("plan").ok_or_else(|| err(format!("{label}: plan is required")))?;
    if plan.get("schema").and_then(Value::as_str) != Some("nf-port-closure-plan/1") { return Err(err(format!("{label}: plan must be nf-port-closure-plan/1"))); }
    if plan.get("reachable").and_then(Value::as_bool) != Some(true) { return Err(CoreError::new("NF-PTR-021").with_message(format!("{label}: closure plan is not reachable; refusing execution"))); }
    let steps = plan.get("steps").and_then(Value::as_array).filter(|s| !s.is_empty()).ok_or_else(|| err(format!("{label}: plan.steps must be a non-empty array")))?;
    let requests = req.get("requests").and_then(Value::as_object).ok_or_else(|| err(format!("{label}: requests must be an object keyed by step id")))?;
    let mut step_ids: std::collections::BTreeSet<String> = std::collections::BTreeSet::new();
    for step in steps {
        let sid = step.get("step").and_then(Value::as_str).filter(|x| !x.is_empty()).ok_or_else(|| err(format!("{label}: every step needs a step id")))?;
        step_ids.insert(sid.to_string());
    }
    let keys: std::collections::BTreeSet<String> = requests.keys().cloned().collect();
    if keys != step_ids { return Err(err(format!("{label}: requests keys must exactly match plan step ids: expected {:?}, got {:?}", step_ids, keys))); }
    let rt = runtime_for(req)?;
    let mut prepared: Vec<(String, String, String, &Value)> = Vec::new();
    for step in steps {
        let sid = step.get("step").and_then(Value::as_str).unwrap_or("").to_string();
        let pid = step.get("provider_id").and_then(Value::as_str).unwrap_or("");
        let op = pid.strip_prefix("core_op:").ok_or_else(|| CoreError::new("NF-PTR-022").with_message(format!("{label} can only execute core_op providers, got {pid}")))?;
        if op.starts_with("port-") { return Err(CoreError::new("NF-PTR-022").with_message(format!("{label} cannot execute port op {op}"))); }
        let provider = rt.providers().iter().find(|p| p.get("id").and_then(Value::as_str) == Some(pid))
            .ok_or_else(|| CoreError::new("NF-PTR-022").with_message(format!("{label}: provider {pid} missing from runtime")))?;
        let version_ok = provider.get("version").and_then(Value::as_str) == step.get("version").and_then(Value::as_str);
        let digest_ok = provider.get("digest").and_then(Value::as_str) == step.get("digest").and_then(Value::as_str);
        if !version_ok || !digest_ok { return Err(CoreError::new("NF-PTR-022").with_message(format!("{label}: step {sid} provider binding differs from current runtime; plan is stale"))); }
        let allowed = provider.get("kind").and_then(Value::as_str) == Some("core_op")
            && provider.pointer("/adapter/capability").and_then(Value::as_str) == Some(bucket)
            && provider.get("side_effect").and_then(Value::as_str) == Some("local_write");
        if !allowed { return Err(CoreError::new("NF-PTR-022").with_message(format!("{label}: step {sid} provider {pid} is not {bucket}-bucket write core_op"))); }
        let request = requests.get(&sid).ok_or_else(|| err(format!("{label}: missing request for step {sid}")))?;
        if !request.is_object() { return Err(err(format!("{label}: request for {sid} must be an object"))); }
        prepared.push((sid, op.to_string(), pid.to_string(), request));
    }
    let mut results: Vec<Value> = Vec::new();
    let mut remaining: Vec<String> = Vec::new();
    let mut ok_all = true;
    let mut stopped_at: Option<String> = None;
    for (sid, op, pid, request) in prepared {
        if !ok_all { remaining.push(sid); continue; }
        let env = crate::ops::dispatch(&op, request);
        results.push(json!({"step":sid,"provider_id":pid,"op":op,"ok":env.ok,"result":env.result,"error":env.error}));
        if !env.ok { ok_all = false; stopped_at = Some(sid.clone()); }
    }
    Ok((0, json!({
        "schema":"nf-port-plan-exec/1", "ok":ok_all,
        "goal":plan.get("goal").cloned().unwrap_or(Value::Null),
        "plan_digest":plan.get("plan_digest").cloned().unwrap_or(Value::Null),
        "executed":results.len(), "results":results, "remaining":remaining, "stopped_at":stopped_at
    })))
}

fn invoke_core_in_bucket(req: &Value, bucket: &str, label: &str) -> OpOutcome {
    if req.get("plan").is_some() { return invoke_plan_in_bucket(req, bucket, label); }
    let requirements = req.get("requirements").and_then(Value::as_array).ok_or_else(|| err(format!("{label}: requirements array is required")))?;
    if requirements.len() != 1 { return Err(err(format!("{label} accepts exactly one requirement"))); }
    let request = req.get("request").ok_or_else(|| err(format!("{label}: request is required")))?;
    if !request.is_object() { return Err(err(format!("{label}: request must be an object"))); }
    let rt = runtime_for(req)?;
    let plan = rt.route(requirements)?;
    if plan.get("routable").and_then(Value::as_bool) != Some(true) {
        return Err(CoreError::new("NF-PTR-021").with_message(format!("{label} requirement is not routable: {}", plan.pointer("/requirements/0/missing").cloned().unwrap_or(Value::Null))));
    }
    let chosen = plan.pointer("/requirements/0/chosen").ok_or_else(|| CoreError::new("NF-PTR-021").with_message("no chosen provider"))?;
    let pid = chosen.get("provider_id").and_then(Value::as_str).unwrap_or("");
    let op = pid.strip_prefix("core_op:").ok_or_else(|| CoreError::new("NF-PTR-022").with_message(format!("{label} can only execute core_op providers, got {pid}")))?;
    if op.starts_with("port-") {
        return Err(CoreError::new("NF-PTR-022").with_message(format!("{label} cannot execute port op {op}")));
    }
    let provider = rt.providers().iter().find(|p| p.get("id").and_then(Value::as_str) == Some(pid))
        .ok_or_else(|| CoreError::new("NF-PTR-022").with_message(format!("chosen provider {pid} missing from runtime")))?;
    let allowed = provider.get("kind").and_then(Value::as_str) == Some("core_op")
        && provider.pointer("/adapter/capability").and_then(Value::as_str) == Some(bucket)
        && provider.get("side_effect").and_then(Value::as_str) == Some("local_write");
    if !allowed {
        return Err(CoreError::new("NF-PTR-022").with_message(format!("{label} only executes {bucket}-bucket write core_op providers; {pid} refused")));
    }
    let env = crate::ops::dispatch(op, request);
    Ok((0, json!({
        "schema":"nf-port-exec-result/1", "ok":env.ok, "provider_id":pid, "op":op,
        "requirement":plan.pointer("/requirements/0/contract").cloned().unwrap_or(Value::Null),
        "route_plan_digest":Value::Null,
        "result":env.result, "error":env.error
    })))
}

/// Write (edit capability bucket): route one requirement and execute the chosen
/// edit-bucket write core_op. Same-bucket-only keeps the outer edit consent gate
/// authoritative and refuses run/export/audit/recursive providers.
pub fn port_invoke(req: &Value) -> OpOutcome { invoke_core_in_bucket(req, "edit", "port-invoke") }

/// Write (run capability bucket): route one requirement and execute the chosen
/// run-bucket write core_op under the outer run consent gate.
pub fn port_run(req: &Value) -> OpOutcome { invoke_core_in_bucket(req, "run", "port-run") }

/// Write (export capability bucket): route one requirement and execute the
/// chosen export-bucket write core_op under the outer export consent gate.
pub fn port_export(req: &Value) -> OpOutcome { invoke_core_in_bucket(req, "export", "port-export") }

/// Write (audit capability bucket): route one requirement and execute the
/// chosen audit-bucket write core_op under the outer audit consent gate.
pub fn port_audit(req: &Value) -> OpOutcome { invoke_core_in_bucket(req, "audit", "port-audit") }

/// Write (pack capability bucket): execute the chosen pack-bucket write core_op.
pub fn port_pack(req: &Value) -> OpOutcome { invoke_core_in_bucket(req, "pack", "port-pack") }

/// Write (import capability bucket): execute the chosen import-bucket write core_op.
pub fn port_import(req: &Value) -> OpOutcome { invoke_core_in_bucket(req, "import", "port-import") }

/// Write (evidence capability bucket): execute the chosen evidence-bucket write core_op.
pub fn port_evidence(req: &Value) -> OpOutcome { invoke_core_in_bucket(req, "evidence", "port-evidence") }

/// Write (ccos capability bucket): execute the chosen ccos-bucket write core_op.
pub fn port_ccos(req: &Value) -> OpOutcome { invoke_core_in_bucket(req, "ccos", "port-ccos") }

/// Write (trust capability bucket): execute the chosen trust-bucket write core_op.
pub fn port_trust(req: &Value) -> OpOutcome { invoke_core_in_bucket(req, "trust", "port-trust") }

/// Read-only: execute every step of a reachable closure plan in order when all
/// steps are read-only core_op providers and the caller supplies one request per
/// step id. All steps are validated against the current runtime before any op runs.
pub fn port_plan_call(req: &Value) -> OpOutcome {
    let plan = req.get("plan").ok_or_else(|| err("plan is required"))?;
    if plan.get("schema").and_then(Value::as_str) != Some("nf-port-closure-plan/1") { return Err(err("plan must be nf-port-closure-plan/1")); }
    if plan.get("reachable").and_then(Value::as_bool) != Some(true) { return Err(CoreError::new("NF-PTR-021").with_message("closure plan is not reachable; refusing execution")); }
    let steps = plan.get("steps").and_then(Value::as_array).filter(|s| !s.is_empty()).ok_or_else(|| err("plan.steps must be a non-empty array"))?;
    let requests = req.get("requests").and_then(Value::as_object).ok_or_else(|| err("requests must be an object keyed by step id"))?;
    let mut step_ids: std::collections::BTreeSet<String> = std::collections::BTreeSet::new();
    for step in steps {
        let sid = step.get("step").and_then(Value::as_str).filter(|x| !x.is_empty()).ok_or_else(|| err("every step needs a step id"))?;
        step_ids.insert(sid.to_string());
    }
    let keys: std::collections::BTreeSet<String> = requests.keys().cloned().collect();
    if keys != step_ids { return Err(err(format!("requests keys must exactly match plan step ids: expected {:?}, got {:?}", step_ids, keys))); }
    let rt = runtime_for(req)?;
    let mut prepared: Vec<(String, String, String, &Value)> = Vec::new();
    for step in steps {
        let sid = step.get("step").and_then(Value::as_str).unwrap_or("").to_string();
        let pid = step.get("provider_id").and_then(Value::as_str).unwrap_or("");
        let op = pid.strip_prefix("core_op:").ok_or_else(|| CoreError::new("NF-PTR-022").with_message(format!("port-plan-call only executes core_op providers, got {pid}")))?;
        if op.starts_with("port-") { return Err(CoreError::new("NF-PTR-022").with_message(format!("port-plan-call cannot execute port op {op}"))); }
        let provider = rt.providers().iter().find(|p| p.get("id").and_then(Value::as_str) == Some(pid))
            .ok_or_else(|| CoreError::new("NF-PTR-022").with_message(format!("provider {pid} missing from runtime")))?;
        let version_ok = provider.get("version").and_then(Value::as_str) == step.get("version").and_then(Value::as_str);
        let digest_ok = provider.get("digest").and_then(Value::as_str) == step.get("digest").and_then(Value::as_str);
        if !version_ok || !digest_ok { return Err(CoreError::new("NF-PTR-022").with_message(format!("step {sid} provider binding differs from current runtime; plan is stale"))); }
        let read_only = provider.get("kind").and_then(Value::as_str) == Some("core_op")
            && provider.get("side_effect").and_then(Value::as_str) == Some("read")
            && provider.get("consent_required").and_then(Value::as_bool) != Some(true);
        if !read_only { return Err(CoreError::new("NF-PTR-022").with_message(format!("port-plan-call only executes read-only core_op providers; {pid} refused"))); }
        let request = requests.get(&sid).ok_or_else(|| err(format!("missing request for step {sid}")))?;
        if !request.is_object() { return Err(err(format!("request for {sid} must be an object"))); }
        prepared.push((sid, op.to_string(), pid.to_string(), request));
    }
    let mut results: Vec<Value> = Vec::new();
    let mut remaining: Vec<String> = Vec::new();
    let mut ok_all = true;
    let mut stopped_at: Option<String> = None;
    let total = prepared.len();
    for (i, (sid, op, pid, request)) in prepared.into_iter().enumerate() {
        if !ok_all { remaining.push(sid); continue; }
        let env = crate::ops::dispatch(&op, request);
        results.push(json!({"step":sid,"provider_id":pid,"op":op,"ok":env.ok,"result":env.result,"error":env.error}));
        if !env.ok { ok_all = false; stopped_at = Some(sid.clone()); }
        if i + 1 == total && remaining.is_empty() { }
    }
    Ok((0, json!({
        "schema":"nf-port-plan-exec/1", "ok":ok_all,
        "goal":plan.get("goal").cloned().unwrap_or(Value::Null),
        "plan_digest":plan.get("plan_digest").cloned().unwrap_or(Value::Null),
        "executed":results.len(), "results":results, "remaining":remaining, "stopped_at":stopped_at
    })))
}

/// Read-only: template-level closure planning over all contract-bearing slots.
pub fn template_port_plan(req: &Value) -> OpOutcome {
    let template = req.get("template").ok_or_else(|| err("template is required"))?;
    let seeds: Vec<String> = match req.get("seeds") { None => Vec::new(), Some(Value::Array(a)) if a.iter().all(Value::is_string) => a.iter().filter_map(Value::as_str).map(str::to_string).collect(), _ => return Err(err("seeds must be an array of contract ids")) };
    let allow_write = req.get("allow_write").and_then(Value::as_bool).unwrap_or(false);
    let allow_degraded = req.get("allow_degraded").and_then(Value::as_bool).unwrap_or(false);
    let rt = runtime_for(req)?;
    Ok((0, crate::template_ports::plan_template_closure(rt.catalog(), rt.providers(), template, &seeds, allow_write, allow_degraded)?))
}

/// Read-only: turn production-template slot contracts into router requirements.
pub fn template_port_requirements(req: &Value) -> OpOutcome {
    let template = req.get("template").ok_or_else(|| err("template is required"))?;
    Ok((0, crate::template_ports::template_slot_requirements(template)?))
}

/// Read-only: multi-step forward-chaining closure planning for one goal contract.
pub fn port_plan(req: &Value) -> OpOutcome {
    let goal = req.get("goal").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("goal contract is required"))?;
    let seeds: Vec<String> = match req.get("seeds") { None => Vec::new(), Some(Value::Array(a)) if a.iter().all(Value::is_string) => a.iter().filter_map(Value::as_str).map(str::to_string).collect(), _ => return Err(err("seeds must be an array of contract ids")) };
    let allow_write = req.get("allow_write").and_then(Value::as_bool).unwrap_or(false);
    let allow_degraded = req.get("allow_degraded").and_then(Value::as_bool).unwrap_or(false);
    let rt = runtime_for(req)?;
    Ok((0, crate::port_router::plan_port_closure(rt.catalog(), rt.providers(), goal, &seeds, allow_write, allow_degraded)?))
}

/// Read-only: validate typed overlays and bind explicit provider_refs in a graph.
pub fn port_graph_check(req: &Value) -> OpOutcome {
    let graph = req.get("graph").ok_or_else(|| err("graph is required"))?;
    let rt = runtime_for(req)?;
    Ok((0, check_port_graph(rt.catalog(), rt.providers(), graph)?))
}

/// Read-only: compare two graph-check reports and return stale node ids.
pub fn port_stale_diff(req: &Value) -> OpOutcome {
    let previous = req.get("previous").ok_or_else(|| err("previous check report is required"))?;
    let current = req.get("current").ok_or_else(|| err("current check report is required"))?;
    let stale = compute_stale_nodes(previous, current)?;
    Ok((0, json!({"schema":"nf-port-stale-diff/1","stale":stale,"previous_plan_digest":previous.get("plan_digest").cloned().unwrap_or(Value::Null),"current_plan_digest":current.get("plan_digest").cloned().unwrap_or(Value::Null)})))
}

/// Write: accepted -> canonical. Explicit reviewer/at required; outer capability gate owns consent.
pub fn asset_ledger_promote(req: &Value) -> OpOutcome {
    let root = req.get("root").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("root is required"))?;
    let id = req.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("id is required"))?;
    let reviewer = req.get("reviewer").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("reviewer is required"))?;
    let at = req.get("at").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("at is required"))?;
    let note = req.get("note").and_then(Value::as_str).unwrap_or("");
    let ledger = AssetLedger::new(Path::new(root));
    let rec = ledger.promote_accepted(id, reviewer, at, note)?;
    Ok((0, json!({"schema":"nf-asset-ledger-entry/1","status":rec.get("status").cloned().unwrap_or(Value::Null),"id":id,"record":rec})))
}

/// Write: accepted|canonical -> deprecated. Deprecated assets stop being route eligible.
pub fn asset_ledger_deprecate(req: &Value) -> OpOutcome {
    let root = req.get("root").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("root is required"))?;
    let id = req.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("id is required"))?;
    let reviewer = req.get("reviewer").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("reviewer is required"))?;
    let at = req.get("at").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("at is required"))?;
    let note = req.get("note").and_then(Value::as_str).unwrap_or("");
    let replacement = match req.get("replaced_by") { None => None, Some(v) if v.is_object() => Some(v), _ => return Err(err("replaced_by must be an object")) };
    let ledger = AssetLedger::new(Path::new(root));
    let rec = ledger.deprecate_to(id, reviewer, at, note, replacement)?;
    Ok((0, json!({"schema":"nf-asset-ledger-entry/1","status":rec.get("status").cloned().unwrap_or(Value::Null),"id":id,"record":rec})))
}

/// Write: accepted|canonical -> stale. Asset stays in its partition but stops routing.
pub fn asset_ledger_mark_stale(req: &Value) -> OpOutcome {
    let root = req.get("root").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("root is required"))?;
    let id = req.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("id is required"))?;
    let reviewer = req.get("reviewer").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("reviewer is required"))?;
    let at = req.get("at").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("at is required"))?;
    let reason = req.get("reason").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("reason is required"))?;
    let ledger = AssetLedger::new(Path::new(root));
    let rec = ledger.mark_stale(id, reviewer, at, reason)?;
    Ok((0, json!({"schema":"nf-asset-ledger-entry/1","status":rec.get("status").cloned().unwrap_or(Value::Null),"id":id,"record":rec})))
}

/// Write: stale -> fresh. Restores route eligibility for accepted/canonical assets.
pub fn asset_ledger_refresh(req: &Value) -> OpOutcome {
    let root = req.get("root").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("root is required"))?;
    let id = req.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("id is required"))?;
    let reviewer = req.get("reviewer").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("reviewer is required"))?;
    let at = req.get("at").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("at is required"))?;
    let note = req.get("note").and_then(Value::as_str).unwrap_or("");
    let ledger = AssetLedger::new(Path::new(root));
    let rec = ledger.refresh(id, reviewer, at, note)?;
    Ok((0, json!({"schema":"nf-asset-ledger-entry/1","status":rec.get("status").cloned().unwrap_or(Value::Null),"id":id,"record":rec})))
}

/// Read-only: integrity report over the whole asset ledger (never writes).
pub fn asset_ledger_verify(req: &Value) -> OpOutcome {
    let root = req.get("root").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("root is required"))?;
    let ledger = AssetLedger::new(Path::new(root));
    Ok((0, ledger.verify()?))
}

/// Read-only: list asset-ledger records by status.
pub fn asset_ledger_list(req: &Value) -> OpOutcome {
    let root = req.get("root").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("root is required"))?;
    let status = req.get("status").and_then(Value::as_str).unwrap_or("candidate");
    let contract = req.get("contract").and_then(Value::as_str).filter(|s| !s.is_empty());
    let route_eligible = req.get("route_eligible").and_then(Value::as_bool);
    let ledger = AssetLedger::new(Path::new(root));
    let mut records = ledger.list_status(status)?;
    if let Some(c) = contract {
        records.retain(|r| r.pointer("/interfaces/provides").and_then(Value::as_array)
            .map(|a| a.iter().any(|p| p.get("contract").and_then(Value::as_str) == Some(c))).unwrap_or(false));
    }
    if let Some(want) = route_eligible {
        records.retain(|r| crate::asset_ledger::is_route_eligible(r) == want);
    }
    Ok((0, json!({"schema":"nf-asset-ledger-list/1","status":status,"contract":contract,"route_eligible":route_eligible,"count":records.len(),"records":records})))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::asset_ledger::legacy_v1_to_candidate;
    use serde_json::json;

    fn tmp_root() -> std::path::PathBuf {
        static SEQ: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
        let n = SEQ.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("target").join(format!("port-ops-test-{}-{}-{}", std::process::id(), std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos(), n))
    }

    #[test]
    fn port_route_op_accepts_extra_skill_contracts_and_provider() {
        let bundle = crate::skillpack::skill_port_bundle("demo-project", "演示技能", "a", "b", "c").unwrap();
        let plan = port_route(&json!({"requirements":[{"contract":"nf.skill.demo-project.result@1","available":["nf.skill.demo-project.request@1"]}],"contracts":bundle["contracts"],"providers":[bundle["provider"].clone()]})).unwrap().1;
        assert_eq!(plan["routable"], true);
        assert_eq!(plan["requirements"][0]["chosen"]["provider_id"], "skill:demo-project@0.1.0");
    }
    #[test]
    fn port_call_executes_chosen_read_op_and_refuses_write_or_self() {
        let ok = port_call(&json!({"requirements":[{"contract":"nf.op.canonical.out@1","available":["nf.op.canonical.in@1"]}],"request":{"value":{"a":1}}})).unwrap().1;
        assert_eq!(ok["ok"], true, "{:?}", ok);
        assert_eq!(ok["provider_id"], "core_op:canonical");
        assert_eq!(ok["op"], "canonical");
        assert_eq!(ok["result"]["canonical"], "{\"a\":1}");
        assert!(crate::schema::validate("nf-port-exec-result", &ok).is_empty());
        let write = port_call(&json!({"requirements":[{"contract":"nf.op.asset-ledger-propose.out@1","allow_write":true,"available":["nf.op.asset-ledger-propose.in@1"]}],"request":{"x":1}}));
        assert!(write.is_err());
        let not_routable = port_call(&json!({"requirements":[{"contract":"nf.op.canonical.out@1"}],"request":{"value":1}}));
        assert!(not_routable.is_err());
        let itself = port_call(&json!({"requirements":[{"contract":"nf.op.port-call.out@1","available":["nf.op.port-call.in@1"]}],"request":{"x":1}}));
        assert!(itself.is_err());
    }
    #[test]
    fn port_pack_import_evidence_ccos_trust_execute_own_buckets_only() {
        let reg: Value = serde_json::from_str(include_str!("../../capability-registry.json")).unwrap();
        let ex = |name: &str| reg["entries"].as_array().unwrap().iter().find(|e| e["name"] == name).unwrap()["examples"][0]["input"].clone();
        let req = |inner: &str| json!({"requirements":[{"contract":format!("nf.op.{inner}.out@1"),"allow_write":true,"available":[format!("nf.op.{inner}.in@1")]}],"request":ex(inner)});
        for (label, out, inner) in [
            ("port-pack", port_pack(&req("preset-apply")).unwrap().1, "preset-apply"),
            ("port-import", port_import(&req("portable-import")).unwrap().1, "portable-import"),
            ("port-evidence", port_evidence(&req("evidence-keygen")).unwrap().1, "evidence-keygen"),
            ("port-ccos", port_ccos(&req("ccos-import-result")).unwrap().1, "ccos-import-result"),
            ("port-trust", port_trust(&req("trust-root-add")).unwrap().1, "trust-root-add"),
        ] {
            assert_eq!(out["ok"], true, "{}: {:?}", label, out);
            assert_eq!(out["provider_id"], format!("core_op:{inner}"));
            assert!(crate::schema::validate("nf-port-exec-result", &out).is_empty());
        }
        assert!(port_pack(&req("trust-root-add")).is_err());
        assert!(port_trust(&req("preset-apply")).is_err());
        assert!(port_ccos(&req("evidence-keygen")).is_err());
    }
    #[test]
    fn port_export_and_port_audit_execute_their_own_buckets_only() {
        let reg: Value = serde_json::from_str(include_str!("../../capability-registry.json")).unwrap();
        let ex = |name: &str| reg["entries"].as_array().unwrap().iter().find(|e| e["name"] == name).unwrap()["examples"][0]["input"].clone();
        let out = port_export(&json!({"requirements":[{"contract":"nf.op.portable-export.out@1","allow_write":true,"available":["nf.op.portable-export.in@1"]}],"request":ex("portable-export")})).unwrap().1;
        assert_eq!(out["ok"], true, "{:?}", out);
        assert_eq!(out["provider_id"], "core_op:portable-export");
        assert!(crate::schema::validate("nf-port-exec-result", &out).is_empty());
        let audited = port_audit(&json!({"requirements":[{"contract":"nf.op.claim-add.out@1","allow_write":true,"available":["nf.op.claim-add.in@1"]}],"request":ex("claim-add")})).unwrap().1;
        assert_eq!(audited["ok"], true, "{:?}", audited);
        assert_eq!(audited["provider_id"], "core_op:claim-add");
        assert!(port_export(&json!({"requirements":[{"contract":"nf.op.claim-add.out@1","allow_write":true,"available":["nf.op.claim-add.in@1"]}],"request":ex("claim-add")})).is_err());
        assert!(port_audit(&json!({"requirements":[{"contract":"nf.op.portable-export.out@1","allow_write":true,"available":["nf.op.portable-export.in@1"]}],"request":ex("portable-export")})).is_err());
        assert!(port_audit(&json!({"requirements":[{"contract":"nf.op.port-run.out@1","allow_write":true,"available":["nf.op.port-run.in@1"]}],"request":{"x":1}})).is_err());
    }
    #[test]
    fn port_run_executes_run_bucket_provider_only() {
        let reg: Value = serde_json::from_str(include_str!("../../capability-registry.json")).unwrap();
        let input = reg["entries"].as_array().unwrap().iter().find(|e| e["name"] == "workbench-assemble-v2").unwrap()["examples"][0]["input"].clone();
        let out = port_run(&json!({"requirements":[{"contract":"nf.op.workbench-assemble-v2.out@1","allow_write":true,"available":["nf.op.workbench-assemble-v2.in@1"]}],"request":input})).unwrap().1;
        assert_eq!(out["ok"], true, "{:?}", out);
        assert_eq!(out["provider_id"], "core_op:workbench-assemble-v2");
        assert!(out["result"]["markdown"].is_string());
        assert!(crate::schema::validate("nf-port-exec-result", &out).is_empty());
        let edit_op = port_run(&json!({"requirements":[{"contract":"nf.op.asset-ledger-propose.out@1","allow_write":true,"available":["nf.op.asset-ledger-propose.in@1"]}],"request":{"x":1}}));
        assert!(edit_op.is_err());
        let read_op = port_run(&json!({"requirements":[{"contract":"nf.op.canonical.out@1","available":["nf.op.canonical.in@1"]}],"request":{"value":1}}));
        assert!(read_op.is_err());
        let itself = port_run(&json!({"requirements":[{"contract":"nf.op.port-run.out@1","allow_write":true,"available":["nf.op.port-run.in@1"]}],"request":{"x":1}}));
        assert!(itself.is_err());
        let export_it = port_export(&json!({"requirements":[{"contract":"nf.op.port-run.out@1","allow_write":true,"available":["nf.op.port-run.in@1"]}],"request":{"x":1}}));
        assert!(export_it.is_err());
    }
    #[test]
    fn port_invoke_executes_multi_step_edit_plan_only_in_bucket() {
        let rt = PortRuntime::bundled().unwrap();
        let provider = |id: &str| rt.providers().iter().find(|p| p.get("id").and_then(Value::as_str) == Some(id)).unwrap().clone();
        let step = |sid: &str, p: &Value| json!({"step":sid,"provider_id":p["id"],"kind":p["kind"],"version":p["version"],"digest":p["digest"],"requires":[],"provides":[]});
        let p1 = provider("core_op:quantity-render");
        let plan = json!({"schema":"nf-port-closure-plan/1","goal":"x","seeds":[],"allow_write":true,"allow_degraded":false,"reachable":true,"blocked":false,
            "steps":[step("S1",&p1),step("S2",&p1)],"missing":[],"invalid_providers":[],"catalog_digest":"c".repeat(64),"providers_digest":"d".repeat(64),"plan_digest":"e".repeat(64)});
        let requests = json!({"S1":{"value":"1.5","unit":"kg","precision":{"decimals":2,"rounding":"half_even"},"locale":"en-US","title":"a"},"S2":{"value":"2.5","unit":"kg","precision":{"decimals":2,"rounding":"half_even"},"locale":"en-US","title":"b"}});
        let out = port_invoke(&json!({"plan":plan,"requests":requests})).unwrap().1;
        assert_eq!(out["ok"], true, "{:?}", out);
        assert_eq!(out["executed"], 2);
        assert_eq!(out["results"][1]["op"], "quantity-render");
        assert!(crate::schema::validate("nf-port-plan-exec", &out).is_empty());
        assert!(port_run(&json!({"plan":plan,"requests":requests})).is_err());
        let mut stale = plan.clone(); stale["steps"][0]["digest"] = json!("0".repeat(64));
        assert!(port_invoke(&json!({"plan":stale,"requests":requests})).is_err());
        assert!(port_invoke(&json!({"plan":plan,"requests":requests,"requirements":[]})).is_err());
        let mut mixed = plan.clone(); mixed["steps"][0] = step("S1", &provider("core_op:workbench-assemble-v2"));
        assert!(port_invoke(&json!({"plan":mixed,"requests":requests})).is_err());
    }
    #[test]
    fn port_invoke_executes_edit_bucket_provider_only() {
        let root = tmp_root();
        let asset = json!({"schema":"nf-asset/2","id":"a_invoke-1","kind":"text","name":"invoke asset","digest":"a".repeat(64),"size":1,"revision":1,"status":"candidate","interfaces":{"provides":[{"port":"legacy","contract":"nf.asset.legacy.text@1"}],"requires":[]},"provenance":{"source_digest":"b".repeat(64),"captured_at":"2026-01-01T00:00:00Z"}});
        let out = port_invoke(&json!({"requirements":[{"contract":"nf.op.asset-ledger-propose.out@1","allow_write":true,"available":["nf.op.asset-ledger-propose.in@1"]}],"request":{"root":root.to_string_lossy(),"asset":asset}})).unwrap().1;
        assert_eq!(out["ok"], true, "{:?}", out);
        assert_eq!(out["provider_id"], "core_op:asset-ledger-propose");
        assert!(root.join("asset-ledger/candidate/a_invoke-1.json").is_file());
        assert!(crate::schema::validate("nf-port-exec-result", &out).is_empty());
        let read = port_invoke(&json!({"requirements":[{"contract":"nf.op.canonical.out@1","available":["nf.op.canonical.in@1"]}],"request":{"value":1}}));
        assert!(read.is_err());
        let run_bucket = port_invoke(&json!({"requirements":[{"contract":"nf.op.assemble.out@1","allow_write":true,"available":["nf.op.assemble.in@1"]}],"request":{}}));
        assert!(run_bucket.is_err());
        let itself = port_invoke(&json!({"requirements":[{"contract":"nf.op.port-invoke.out@1","allow_write":true,"available":["nf.op.port-invoke.in@1"]}],"request":{"x":1}}));
        assert!(itself.is_err());
        let _ = std::fs::remove_dir_all(root);
    }
    #[test]
    fn port_plan_call_executes_read_only_closure_steps_in_order() {
        let plan = port_plan(&json!({"goal":"nf.op.canonical.out@1","seeds":["nf.op.canonical.in@1"]})).unwrap().1;
        assert_eq!(plan["reachable"], true, "{:?}", plan);
        let out = port_plan_call(&json!({"plan":plan,"requests":{"S1":{"value":{"a":1}}}})).unwrap().1;
        assert_eq!(out["ok"], true, "{:?}", out);
        assert_eq!(out["executed"], 1);
        assert_eq!(out["results"][0]["op"], "canonical");
        assert_eq!(out["results"][0]["result"]["canonical"], "{\"a\":1}");
        assert!(crate::schema::validate("nf-port-plan-exec", &out).is_empty());
        let rt = PortRuntime::bundled().unwrap();
        let provider = |id: &str| rt.providers().iter().find(|p| p.get("id").and_then(Value::as_str) == Some(id)).unwrap().clone();
        let step = |sid: &str, p: &Value| json!({"step":sid,"provider_id":p["id"],"kind":p["kind"],"version":p["version"],"digest":p["digest"],"requires":[],"provides":[]});
        let p1 = provider("core_op:canonical"); let p2 = provider("core_op:capability-get");
        let two = json!({"schema":"nf-port-closure-plan/1","goal":"x","seeds":[],"allow_write":false,"allow_degraded":false,"reachable":true,"blocked":false,
            "steps":[step("S1",&p1),step("S2",&p2)],"missing":[],"invalid_providers":[],"catalog_digest":"c".repeat(64),"providers_digest":"d".repeat(64),"plan_digest":"e".repeat(64)});
        let two_out = port_plan_call(&json!({"plan":two,"requests":{"S1":{"value":{"a":1}},"S2":{"name":"canonical"}}})).unwrap().1;
        assert_eq!(two_out["ok"], true, "{:?}", two_out);
        assert_eq!(two_out["executed"], 2);
        assert_eq!(two_out["results"][1]["op"], "capability-get");
        let failing = port_plan_call(&json!({"plan":two,"requests":{"S1":{},"S2":{"name":"canonical"}}})).unwrap().1;
        assert_eq!(failing["ok"], false);
        assert_eq!(failing["executed"], 1);
        assert_eq!(failing["remaining"][0], "S2");
        assert_eq!(failing["stopped_at"], "S1");
        assert!(port_plan_call(&json!({"plan":two,"requests":{"S1":{"value":1}}})).is_err());
        let mut unreachable = plan.clone(); unreachable["reachable"] = json!(false);
        assert!(port_plan_call(&json!({"plan":unreachable,"requests":{"S1":{"value":1}}})).is_err());
        let mut write_step = two.clone(); write_step["steps"][0] = step("S1", &provider("core_op:asset-ledger-propose"));
        assert!(port_plan_call(&json!({"plan":write_step,"requests":{"S1":{},"S2":{"name":"canonical"}}})).is_err());
        let mut stale_step = two.clone(); stale_step["steps"][0]["digest"] = json!("0".repeat(64));
        assert!(port_plan_call(&json!({"plan":stale_step,"requests":{"S1":{"value":1},"S2":{"name":"canonical"}}})).is_err());
        let mut port_step = two.clone(); port_step["steps"][0] = step("S1", &provider("core_op:port-call"));
        assert!(port_plan_call(&json!({"plan":port_step,"requests":{"S1":{},"S2":{"name":"canonical"}}})).is_err());
    }
    #[test]
    fn port_plan_stale_returns_refreshed_plan_that_executes() {
        let plan = port_plan(&json!({"goal":"nf.op.canonical.out@1","seeds":["nf.op.canonical.in@1"]})).unwrap().1;
        let fresh = port_plan_stale(&json!({"previous":plan.clone()})).unwrap().1;
        assert_eq!(fresh["stale"], false);
        assert_eq!(fresh["refreshed_plan"]["plan_digest"], plan["plan_digest"]);
        assert!(crate::schema::validate("nf-port-plan-stale-diff", &fresh).is_empty());
        let rt = PortRuntime::bundled().unwrap();
        let mut provider = rt.providers().iter().find(|p| p.get("id").and_then(Value::as_str) == Some("core_op:canonical")).unwrap().clone();
        provider["version"] = json!("9.9.9");
        let changed = port_plan_stale(&json!({"previous":plan,"providers":[provider.clone()]})).unwrap().1;
        assert_eq!(changed["stale"], true, "{:?}", changed);
        assert!(changed["refreshed_plan"].is_object());
        let refreshed = changed["refreshed_plan"].clone();
        assert_eq!(refreshed["reachable"], true);
        assert_eq!(refreshed["steps"][0]["version"], "9.9.9");
        assert_eq!(changed["current_plan_digest"], refreshed["plan_digest"]);
        let exec = port_plan_call(&json!({"plan":refreshed,"requests":{"S1":{"value":{"a":1}}},"providers":[provider]})).unwrap().1;
        assert_eq!(exec["ok"], true, "{:?}", exec);
        assert_eq!(exec["results"][0]["result"]["canonical"], "{\"a\":1}");
    }
    #[test]
    fn port_route_op_does_not_claim_op_is_routable_with_unresolved_inputs() {
        let plan = port_route(&json!({"requirements":[{"contract":"nf.op.assemble.out@1","allow_write":true}]})).unwrap().1;
        assert_eq!(plan["routable"], false);
        let cand = plan["requirements"][0]["candidates"].as_array().unwrap().iter().find(|c| c["provider_id"] == "core_op:assemble").unwrap();
        assert_eq!(cand["eligible"], false);
        assert!(cand["reasons"].as_array().unwrap().iter().any(|r| r == "requires_unresolved"));
        assert!(plan["requirements"][0]["missing"].as_array().unwrap().iter().any(|r| r == "requires_unresolved"));
        assert!(plan["requirements"][0]["missing"].as_array().unwrap().iter().all(|r| r != "contract_not_provided"));
        let supplied = port_route(&json!({"requirements":[{"contract":"nf.op.assemble.out@1","allow_write":true,"available":["nf.op.assemble.in@1"]}]})).unwrap().1;
        assert_eq!(supplied["routable"], true);
        assert_eq!(supplied["requirements"][0]["chosen"]["provider_id"], "core_op:assemble");
    }

    #[test]
    fn port_route_op_reads_accepted_assets_from_ledger() {
        let root = tmp_root();
        let ledger = AssetLedger::new(&root);
        let v1 = json!({"schema":"nf-asset/1","id":"a_ops-1","kind":"text","name":"ops asset","digest":"a".repeat(64),"size":1});
        let c = legacy_v1_to_candidate(&v1, "2026-01-01T00:00:00Z").unwrap();
        ledger.save_candidate(&c).unwrap();
        ledger.accept_candidate("a_ops-1", "user", "2026-01-02T00:00:00Z", "ok").unwrap();
        let plan = port_route(&json!({"root":root.to_string_lossy(),"requirements":[{"contract":"nf.asset.legacy.text@1"}]})).unwrap().1;
        assert_eq!(plan["routable"], true);
        assert_eq!(plan["requirements"][0]["chosen"]["provider_id"], "asset:a_ops-1");
        let listed = asset_ledger_list(&json!({"root":root.to_string_lossy(),"status":"accepted"})).unwrap().1;
        assert_eq!(listed["count"], 1);
        let _ = std::fs::remove_dir_all(root);
    }
    #[test]
    fn asset_ledger_list_filters_by_contract_and_route_eligibility() {
        let root = tmp_root(); let ledger = AssetLedger::new(&root);
        let v1 = json!({"schema":"nf-asset/1","id":"a_ops-filter","kind":"text","name":"filter asset","digest":"a".repeat(64),"size":1});
        let c = legacy_v1_to_candidate(&v1, "2026-01-01T00:00:00Z").unwrap();
        ledger.save_candidate(&c).unwrap();
        ledger.accept_candidate("a_ops-filter", "user", "2026-01-02T00:00:00Z", "ok").unwrap();
        let hit = asset_ledger_list(&json!({"root":root.to_string_lossy(),"status":"accepted","contract":"nf.asset.legacy.text@1","route_eligible":true})).unwrap().1;
        assert_eq!(hit["count"], 1);
        assert_eq!(hit["contract"], "nf.asset.legacy.text@1");
        assert_eq!(hit["route_eligible"], true);
        let miss = asset_ledger_list(&json!({"root":root.to_string_lossy(),"status":"accepted","contract":"nf.asset.text@1"})).unwrap().1;
        assert_eq!(miss["count"], 0);
        ledger.mark_stale("a_ops-filter", "curator", "2026-01-03T00:00:00Z", "source changed").unwrap();
        let none = asset_ledger_list(&json!({"root":root.to_string_lossy(),"status":"accepted","contract":"nf.asset.legacy.text@1","route_eligible":true})).unwrap().1;
        assert_eq!(none["count"], 0);
        let stale = asset_ledger_list(&json!({"root":root.to_string_lossy(),"status":"accepted","route_eligible":false})).unwrap().1;
        assert_eq!(stale["count"], 1);
        let _ = std::fs::remove_dir_all(root);
    }
    #[test]
    fn ledger_propose_review_flow_accepts_only_after_explicit_review() {
        let root = tmp_root();
        let v1 = json!({"schema":"nf-asset/1","id":"a_ops-2","kind":"text","name":"ops asset two","digest":"b".repeat(64),"size":1});
        let c = legacy_v1_to_candidate(&v1, "2026-01-01T00:00:00Z").unwrap();
        let proposed = asset_ledger_propose(&json!({"root":root.to_string_lossy(),"asset":c})).unwrap().1;
        assert_eq!(proposed["status"], "candidate");
        let ledger = AssetLedger::new(&root);
        assert!(!is_route_eligible_hint(&ledger.load("a_ops-2").unwrap()));
        let reviewed = asset_ledger_review(&json!({"root":root.to_string_lossy(),"id":"a_ops-2","decision":"accept","reviewer":"user","at":"2026-01-02T00:00:00Z","note":"ok"})).unwrap().1;
        assert_eq!(reviewed["status"], "accepted");
        assert_eq!(ledger.load("a_ops-2").unwrap()["status"], "accepted");
        let _ = std::fs::remove_dir_all(root);
    }
    fn is_route_eligible_hint(doc: &Value) -> bool { doc.get("status").and_then(Value::as_str).map(|s| s == "accepted").unwrap_or(false) }
    #[test]
    fn port_plan_operator_builds_a_seeded_two_step_closure_over_bundled_catalog() {
        let bridge = json!({"schema":"nf-port-provider/1","id":"plugin:closure-bridge@1","kind":"plugin","version":"1","digest":"c".repeat(64),"requires":[{"port":"in","contract":"nf.op.assemble.out@1","required":true}],"provides":[{"port":"out","contract":"nf.asset.legacy.text@1"}],"availability":"available","side_effect":"read","consent_required":false});
        let out = port_plan(&json!({"goal":"nf.asset.legacy.text@1","seeds":["nf.op.assemble.in@1"],"allow_write":true,"providers":[bridge]})).unwrap().1;
        assert_eq!(out["reachable"], true);
        let ids: Vec<&str> = out["steps"].as_array().unwrap().iter().filter_map(|s| s["provider_id"].as_str()).collect();
        assert_eq!(ids, vec!["core_op:assemble", "plugin:closure-bridge@1"]);
        assert!(crate::schema::validate("nf-port-closure-plan", &out).is_empty());
    }
    #[test]
    fn template_port_plan_op_returns_required_slot_routability() {
        let mut t: Value = serde_json::from_str(include_str!("../../fixtures/production-template/valid/nf-production-template.json")).unwrap();
        t["slots"][0]["contract"] = json!("nf.asset.text@1");
        let provider = json!({"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":"a".repeat(64),"provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],"availability":"available","side_effect":"read","consent_required":false});
        let out = template_port_plan(&json!({"template":t,"providers":[provider]})).unwrap().1;
        assert_eq!(out["schema"], "nf-template-route-plan/1");
        assert_eq!(out["routable"], true);
        assert_eq!(out["plans"][0]["plan"]["steps"][0]["provider_id"], "asset:a_text");
        assert!(crate::schema::validate("nf-template-route-plan", &out).is_empty());
    }

    #[test]
    fn asset_ledger_import_creates_only_candidates_from_iade_home() {
        let root = tmp_root();
        let source = tmp_root().join("iade-home");
        let d = source.join("iade/assets/as_0123456789abcdef");
        std::fs::create_dir_all(&d).unwrap();
        let manifest = json!({"schema":"nf-iade-asset/1","id":"as_0123456789abcdef","version":"0.1.0","kind":"report","title":"Report","source_ids":["doc1"],"files":[{"path":"content.md","digest":"d".repeat(64)}],"license":"unknown","digest":"d".repeat(64),"signature":"sig","signed_at":"2026-01-01T00:00:00Z"});
        std::fs::write(d.join("manifest.json"), serde_json::to_vec(&manifest).unwrap()).unwrap();
        std::fs::write(d.join("content.md"), "hello").unwrap();
        let report = asset_ledger_import(&json!({"root":root.to_string_lossy(),"source":"iade","source_root":source.to_string_lossy(),"at":"2026-01-02T00:00:00Z"})).unwrap().1;
        assert_eq!(report["imported"].as_array().unwrap().len(), 1);
        let id = report["imported"][0].as_str().unwrap();
    let ledger = AssetLedger::new(&root);
    assert_eq!(ledger.load(id).unwrap()["status"], "candidate");
    let src2 = tmp_root();
    std::fs::create_dir_all(src2.join("a")).unwrap();
    std::fs::write(src2.join("a/k.md"), "<!-- nf-asset: key=\"k\" version=\"1.0\" status=\"active\" -->\n# K\n").unwrap();
    std::fs::write(src2.join("provenance.json"), serde_json::to_vec(&json!({"schema_version":"1","tier":"official","assets":[{"file":"a/k.md","key":"k","source":"upload","version":"1.0","status":"active"}]})).unwrap()).unwrap();
    let desk = asset_ledger_import(&json!({"root":root.to_string_lossy(),"source":"desktop","source_root":src2.to_string_lossy(),"at":"2026-01-02T00:00:00Z"})).unwrap().1;
    assert_eq!(desk["source"], "desktop");
    assert_eq!(desk["imported"].as_array().unwrap().len(), 1);
    assert_eq!(desk["invalid"].as_array().unwrap().len(), 0);
    let _ = std::fs::remove_dir_all(&src2);
    assert!(asset_ledger_import(&json!({"root":root.to_string_lossy(),"source":"bogus","source_root":source.to_string_lossy(),"at":"2026-01-02T00:00:00Z"})).is_err());
        let _ = std::fs::remove_dir_all(&root);
        let _ = std::fs::remove_dir_all(&source);
    }

    #[test]
    fn asset_ledger_reenter_creates_candidate_only_from_provenance() {
        let root = tmp_root();
        let prov: Value = serde_json::from_str(include_str!("../../fixtures/schema/valid/nf-provenance/minimal.json")).unwrap();
        let out = asset_ledger_reenter(&json!({"root":root.to_string_lossy(),"provenance":prov,"content_len":3,"contract":"nf.asset.text@1","at":"2026-01-02T00:00:00Z"})).unwrap().1;
        assert_eq!(out["status"], "candidate");
        let id = out["id"].as_str().unwrap().to_string();
        let ledger = AssetLedger::new(&root);
        assert_eq!(ledger.load(&id).unwrap()["status"], "candidate");
        assert!(out["record"]["provenance"]["derived_from"]["provenance_digest"].is_string());
        let again = asset_ledger_reenter(&json!({"root":root.to_string_lossy(),"provenance":prov,"content_len":3,"contract":"nf.asset.text@1","at":"2026-02-02T00:00:00Z"})).unwrap().1;
        assert_eq!(again["status"], "candidate");
        assert!(asset_ledger_reenter(&json!({"root":root.to_string_lossy(),"provenance":prov,"content_len":4,"contract":"nf.asset.text@1","at":"2026-02-02T00:00:00Z"})).is_err());
        ledger.accept_candidate(&id, "user", "2026-01-03T00:00:00Z", "ok").unwrap();
        let after = asset_ledger_reenter(&json!({"root":root.to_string_lossy(),"provenance":prov,"content_len":3,"contract":"nf.asset.text@1","at":"2026-03-02T00:00:00Z"})).unwrap().1;
        assert_eq!(after["status"], "accepted");
        assert_eq!(ledger.load(&id).unwrap()["status"], "accepted");
        let _ = std::fs::remove_dir_all(root);
    }

}

/// Write: admit a caller-supplied nf-asset/2 candidate. Never accepts it.
pub fn asset_ledger_propose(req: &Value) -> OpOutcome {
    let root = req.get("root").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("root is required"))?;
    let asset = req.get("asset").ok_or_else(|| err("asset is required"))?;
    let ledger = AssetLedger::new(Path::new(root));
    ledger.save_candidate(asset)?;
    Ok((0, json!({"schema":"nf-asset-ledger-entry/1","status":"candidate","id":asset.get("id").cloned().unwrap_or(Value::Null),"record":asset})))
}

/// Write: import legacy IADE or reflow assets into the unified ledger as candidates.
pub fn asset_ledger_import(req: &Value) -> OpOutcome {
    let root = req.get("root").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("root is required"))?;
    let source = req.get("source").and_then(Value::as_str).ok_or_else(|| err("source is required"))?;
    let source_root = req.get("source_root").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("source_root is required"))?;
    let at = req.get("at").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("at is required"))?;
    let ledger = AssetLedger::new(Path::new(root));
    let report = match source {
    "iade" => crate::asset_ledger::import_iade_home(&ledger, Path::new(source_root), at),
    "reflow" => crate::asset_ledger::import_reflow_export(&ledger, Path::new(source_root), at),
    "desktop" => crate::asset_ledger::import_desktop_ledger(&ledger, Path::new(source_root), at),
    _ => return Err(err("source must be iade, reflow or desktop")),
    };
    Ok((0, report))
}

/// Write: reenter an artifact from nf-provenance/1 as a candidate (never accepted).
pub fn asset_ledger_reenter(req: &Value) -> OpOutcome {
    let root = req.get("root").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("root is required"))?;
    let prov = req.get("provenance").ok_or_else(|| err("provenance is required"))?;
    let content_len = req.get("content_len").and_then(Value::as_u64).ok_or_else(|| err("content_len is required as unsigned integer"))?;
    let contract = req.get("contract").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("contract is required"))?;
    let at = req.get("at").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("at is required"))?;
    let candidate = crate::asset_ledger::candidate_from_provenance(prov, content_len, contract, at)?;
    let ledger = AssetLedger::new(Path::new(root));
    let id = candidate.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    if let Ok(existing) = ledger.load(&id) {
        let same = existing.get("digest") == candidate.get("digest")
            && existing.get("size") == candidate.get("size")
            && existing.get("interfaces") == candidate.get("interfaces")
            && existing.pointer("/provenance/derived_from") == candidate.pointer("/provenance/derived_from");
        if same { return Ok((0, json!({"schema":"nf-asset-ledger-entry/1","status":existing.get("status").cloned().unwrap_or(Value::Null),"id":id,"record":existing}))); }
        return Err(CoreError::new("NF-ASL-003").with_message("same reentry id already exists with different content/interface/provenance"));
    }
    ledger.save_candidate(&candidate)?;
    Ok((0, json!({"schema":"nf-asset-ledger-entry/1","status":"candidate","id":id,"record":candidate})))
}

/// Write: explicit candidate review (accept/reject) with reviewer and timestamp.
/// The outer capability/MCP gate owns consent; this op never promotes automatically.
pub fn asset_ledger_review(req: &Value) -> OpOutcome {
    let root = req.get("root").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("root is required"))?;
    let id = req.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("id is required"))?;
    let decision = req.get("decision").and_then(Value::as_str).ok_or_else(|| err("decision is required"))?;
    if decision != "accept" && decision != "reject" { return Err(err("decision must be accept or reject")); }
    let reviewer = req.get("reviewer").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("reviewer is required"))?;
    let at = req.get("at").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("at is required"))?;
    let note = req.get("note").and_then(Value::as_str).unwrap_or("");
    let ledger = AssetLedger::new(Path::new(root));
    let rec = if decision == "accept" { ledger.accept_candidate(id, reviewer, at, note)? } else { ledger.reject_candidate(id, reviewer, at, note)? };
    Ok((0, json!({"schema":"nf-asset-ledger-entry/1","status":rec.get("status").cloned().unwrap_or(Value::Null),"id":id,"record":rec})))
}
