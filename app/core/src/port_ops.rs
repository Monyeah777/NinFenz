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
    Ok(rt)
}

/// Read-only: route requirements with bundled catalog + optional accepted assets + extra providers.
pub fn port_route(req: &Value) -> OpOutcome {
    let requirements = req.get("requirements").and_then(Value::as_array).ok_or_else(|| err("requirements array is required"))?;
    let rt = runtime_for(req)?;
    Ok((0, rt.route(requirements)?))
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

/// Read-only: list asset-ledger records by status.
pub fn asset_ledger_list(req: &Value) -> OpOutcome {
    let root = req.get("root").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("root is required"))?;
    let status = req.get("status").and_then(Value::as_str).unwrap_or("candidate");
    let ledger = AssetLedger::new(Path::new(root));
    let records = ledger.list_status(status)?;
    Ok((0, json!({"schema":"nf-asset-ledger-list/1","status":status,"count":records.len(),"records":records})))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::asset_ledger::legacy_v1_to_candidate;
    use serde_json::json;

    fn tmp_root() -> std::path::PathBuf {
        std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("target").join(format!("port-ops-test-{}-{}", std::process::id(), std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()))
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
}
