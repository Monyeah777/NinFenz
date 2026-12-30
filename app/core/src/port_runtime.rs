//! Runtime composition of contract catalog + core-op providers + accepted asset
//! providers. This is the piece that lets the AssetLedger actually feed routing.

use crate::asset_ledger::{provider_descriptor, AssetLedger};
use crate::error::CoreError;
use crate::port_contract::ContractCatalog;
use crate::port_router::route_port_requirements;
use serde_json::Value;

pub struct PortRuntime { catalog: ContractCatalog, providers: Vec<Value> }

impl PortRuntime {
    pub fn from_catalog_value(doc: &Value) -> Result<Self, CoreError> {
        if doc.get("schema").and_then(Value::as_str) != Some("nf-port-capability-catalog/1") {
            return Err(CoreError::new("NF-PRT-010").with_message("expected nf-port-capability-catalog/1"));
        }
        let contracts = doc.get("contracts").and_then(Value::as_array).cloned().ok_or_else(|| CoreError::new("NF-PRT-010").with_message("catalog missing contracts"))?;
        let catalog = ContractCatalog::from_docs(&contracts).map_err(|es| CoreError::new("NF-PRT-011").with_message(format!("invalid contract catalog: {} {}", es[0].path, es[0].message)))?;
        let providers = doc.get("providers").and_then(Value::as_array).cloned().ok_or_else(|| CoreError::new("NF-PRT-010").with_message("catalog missing providers"))?;
        Ok(PortRuntime { catalog, providers })
    }

    /// The generated all-op + legacy-asset catalog compiled into core. Rebuild is
    /// required when scripts/nf_port_catalog.py changes its output.
    pub fn bundled() -> Result<Self, CoreError> {
        let doc: Value = serde_json::from_str(include_str!("../../port-capability-catalog.json"))
            .map_err(|e| CoreError::new("NF-PRT-010").with_message(format!("bundled port catalog parse: {e}")))?;
        Self::from_catalog_value(&doc)
    }

    /// Merge all accepted/canonical non-stale asset records as provider nodes.
    /// Their contract ids are validated by routing (an unknown contract makes
    /// that descriptor invalid and blocks the plan, fail-closed).
    pub fn with_ledger(mut self, ledger: &AssetLedger) -> Result<Self, CoreError> {
        for status in ["accepted", "canonical"] {
            for doc in ledger.list_status(status)? {
                if let Some(p) = provider_descriptor(&doc) {
                    let pid = p.get("id").and_then(Value::as_str).unwrap_or("").to_string();
                    self.providers.retain(|x| x.get("id").and_then(Value::as_str) != Some(pid.as_str()));
                    self.providers.push(p);
                }
            }
        }
        Ok(self)
    }

    /// Add already-validated external providers (for example plugin/skill projections).
    /// Contract existence is enforced by route()/graph checks, not guessed here.
    pub fn with_providers(mut self, extra: &[Value]) -> Self {
        for p in extra {
            let pid = p.get("id").and_then(Value::as_str).unwrap_or("").to_string();
            self.providers.retain(|x| x.get("id").and_then(Value::as_str) != Some(pid.as_str()));
            self.providers.push(p.clone());
        }
        self
    }

    /// Extend the contract catalog with explicitly supplied nf-port-contract/1
    /// documents (for example skill package contracts). Invalid or duplicate
    /// contracts fail closed before routing.
    pub fn with_contracts(mut self, extra: &[Value]) -> Result<Self, CoreError> {
        self.catalog = self.catalog.with_docs(extra)
            .map_err(|es| CoreError::new("NF-PRT-011").with_message(format!("invalid extra contract: {} {}", es[0].path, es[0].message)))?;
        Ok(self)
    }

    pub fn route(&self, requirements: &[Value]) -> Result<Value, CoreError> {
        route_port_requirements(&self.catalog, &self.providers, requirements)
    }

    pub fn catalog(&self) -> &ContractCatalog { &self.catalog }
    pub fn providers(&self) -> &[Value] { &self.providers }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::asset_ledger::{legacy_v1_to_candidate, ASSET_V2_SCHEMA};
    use serde_json::json;

    fn tmp_root() -> std::path::PathBuf {
        std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("target").join(format!("port-runtime-test-{}-{}", std::process::id(), std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()))
    }

    #[test]
    fn bundled_catalog_and_an_accepted_asset_join_routing() {
        let root = tmp_root();
        let ledger = AssetLedger::new(&root);
        let v1 = json!({"schema":"nf-asset/1","id":"a_rt-1","kind":"text","name":"Runtime asset","digest":"a".repeat(64),"size":1});
        let candidate = legacy_v1_to_candidate(&v1, "2026-01-01T00:00:00Z").unwrap();
        assert_eq!(candidate["interfaces"]["provides"][0]["contract"], "nf.asset.legacy.text@1");
        ledger.save_candidate(&candidate).unwrap();
        ledger.accept_candidate("a_rt-1", "user", "2026-01-02T00:00:00Z", "ok").unwrap();
        let runtime = PortRuntime::bundled().unwrap().with_ledger(&ledger).unwrap();
        assert_eq!(runtime.providers().len(), 876);
        let plan = runtime.route(&[json!({"contract":"nf.asset.legacy.text@1"})]).unwrap();
        assert_eq!(plan["routable"], true);
        assert_eq!(plan["requirements"][0]["chosen"]["provider_id"], "asset:a_rt-1");
        let base_plan = runtime.route(&[json!({"contract":"nf.asset.text@1"})]).unwrap();
        assert_eq!(base_plan["requirements"][0]["chosen"]["provider_id"], "asset:a_rt-1");
        assert_eq!(base_plan["requirements"][0]["chosen"]["match"], "implements");
        let _ = std::fs::remove_dir_all(root);
    }
    #[test]
    fn extra_skill_contracts_and_provider_route_together() {
        let bundle = crate::skillpack::skill_port_bundle("demo-project", "演示技能", "a", "b", "c").unwrap();
        let contracts = bundle["contracts"].as_array().unwrap();
        let rt = PortRuntime::bundled().unwrap().with_contracts(contracts).unwrap().with_providers(&[bundle["provider"].clone()]);
        let in_id = "nf.skill.demo-project.request@1"; let out_id = "nf.skill.demo-project.result@1";
        let plan = rt.route(&[json!({"contract": out_id, "available":[in_id]})]).unwrap();
        assert_eq!(plan["routable"], true);
        assert_eq!(plan["requirements"][0]["chosen"]["provider_id"], "skill:demo-project@0.1.0");
        assert_eq!(plan["requirements"][0]["chosen"]["kind"], "skill");
        let base = PortRuntime::bundled().unwrap().with_providers(&[bundle["provider"].clone()]);
        let denied = base.route(&[json!({"contract": out_id, "available":[in_id]})]).unwrap();
        assert_eq!(denied["routable"], false);
        let dup = json!({"schema":"nf-port-contract/1","id":"nf.asset.text@1","title":"dup","description":"d","value_schema":{"type":"object"},"implements":[]});
        assert!(PortRuntime::bundled().unwrap().with_contracts(&[dup]).is_err());
    }

}
