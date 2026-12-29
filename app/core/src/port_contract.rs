//! NF Port Contract kernel: the semantic contract + provider descriptor vocabulary.
//!
//! This module defines the *normal form* only. Routing, asset lifecycle and graph
//! execution consume these validators; they do not get to invent a second vocabulary.

use crate::schema::{validate, SchemaIssue};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

pub const CONTRACT_SCHEMA: &str = "nf-port-contract/1";
pub const PROVIDER_SCHEMA: &str = "nf-port-provider/1";

fn issue(path: &str, message: impl Into<String>) -> SchemaIssue {
    SchemaIssue { path: path.to_string(), message: message.into() }
}

fn contract_id<'a>(doc: &'a Value, path: &str) -> Option<&'a str> {
    doc.get(path).and_then(Value::as_str)
}

/// Syntax + semantic checks for one nf-port-contract/1 document.
/// Checks duplicate/self implements and replacement references locally;
/// catalog-wide checks (unknown/cycles) are in `ContractCatalog::from_docs`.
pub fn validate_contract(doc: &Value) -> Vec<SchemaIssue> {
    let mut out = validate("nf-port-contract", doc);
    if !out.is_empty() { return out; }
    let id = contract_id(doc, "id").unwrap_or("");
    let mut seen = BTreeSet::new();
    if let Some(items) = doc.get("implements").and_then(Value::as_array) {
        for (i, item) in items.iter().enumerate() {
            let imp = item.as_str().unwrap_or("");
            if imp == id { out.push(issue(&format!("$.implements[{i}]"), "contract cannot implement itself")); }
            if !seen.insert(imp) { out.push(issue(&format!("$.implements[{i}]"), "duplicate implements contract")); }
        }
    }
    if doc.get("deprecated").and_then(Value::as_bool) == Some(true) {
        if let Some(replacement) = doc.get("replaced_by").and_then(Value::as_str) {
            if replacement == id { out.push(issue("$.replaced_by", "deprecated contract cannot be replaced by itself")); }
        }
    }
    out
}

/// Syntax + local semantic checks for one nf-port-provider/1 document.
pub fn validate_provider_descriptor(doc: &Value) -> Vec<SchemaIssue> {
    let mut out = validate("nf-port-provider", doc);
    if !out.is_empty() { return out; }
    for side in ["provides", "requires"] {
        let mut seen = BTreeSet::new();
        if let Some(items) = doc.get(side).and_then(Value::as_array) {
            for (i, item) in items.iter().enumerate() {
                let port = item.get("port").and_then(Value::as_str).unwrap_or("");
                if !seen.insert(port) { out.push(issue(&format!("$.{side}[{i}].port"), "duplicate port id in the same direction")); }
            }
        }
    }
    out
}

/// Digest of a provider descriptor as canonical JSON; route plans must pin it.
pub fn provider_digest(doc: &Value) -> Result<String, crate::error::CoreError> {
    crate::canonical::digest_value(doc)
}

/// Validated, immutable contract catalog. Compatibility is **nominal** only:
/// exact contract id or a declared `implements` chain. No structural inference.
#[derive(Clone, Debug)]
pub struct ContractCatalog { by_id: BTreeMap<String, Value> }

impl ContractCatalog {
    pub fn from_docs(docs: &[Value]) -> Result<Self, Vec<SchemaIssue>> {
        let mut by_id = BTreeMap::new();
        let mut errors = Vec::new();
        for (i, doc) in docs.iter().enumerate() {
            for mut e in validate_contract(doc) {
                e.path = format!("$[{i}].{}", e.path.trim_start_matches("$."));
                errors.push(e);
            }
            let id = doc.get("id").and_then(Value::as_str).unwrap_or("");
            if id.is_empty() { continue; }
            if by_id.insert(id.to_string(), doc.clone()).is_some() {
                errors.push(issue(&format!("$[{i}].id"), format!("duplicate port contract id: {id}")));
            }
        }
        if !errors.is_empty() { return Err(errors); }
        let mut out = ContractCatalog { by_id };
        for (id, doc) in out.by_id.clone() {
            if let Some(items) = doc.get("implements").and_then(Value::as_array) {
                for (i, item) in items.iter().enumerate() {
                    let imp = item.as_str().unwrap_or("");
                    if !out.by_id.contains_key(imp) {
                        errors.push(issue(&format!("$.{id}.implements[{i}]"), format!("unknown implemented contract: {imp}")));
                    }
                }
            }
            let mut visiting = BTreeSet::new();
            if out.cycle(&id, &id, &mut visiting) {
                errors.push(issue(&format!("$.{id}.implements"), "implements cycle"));
            }
        }
        if errors.is_empty() { Ok(out) } else { Err(errors) }
    }

    fn cycle(&self, id: &str, target: &str, visiting: &mut BTreeSet<String>) -> bool {
        if !visiting.insert(id.to_string()) { return false; }
        if let Some(doc) = self.by_id.get(id) {
            if let Some(items) = doc.get("implements").and_then(Value::as_array) {
                for item in items {
                    let next = item.as_str().unwrap_or("");
                    if next == target { return true; }
                    if self.cycle(next, target, visiting) { return true; }
                }
            }
        }
        false
    }

    /// True iff a port provided as `provided` satisfies a required `required`.
    pub fn accepts(&self, provided: &str, required: &str) -> bool {
        if provided == required { return true; }
        let mut pending = vec![provided.to_string()];
        let mut seen = BTreeSet::new();
        while let Some(cur) = pending.pop() {
            if !seen.insert(cur.clone()) { continue; }
            if let Some(doc) = self.by_id.get(&cur) {
                if let Some(items) = doc.get("implements").and_then(Value::as_array) {
                    for item in items {
                        let next = item.as_str().unwrap_or("");
                        if next == required { return true; }
                        pending.push(next.to_string());
                    }
                }
            }
        }
        false
    }

    /// Extend a local provider check: every declared contract must exist in this catalog.
    pub fn validate_provider(&self, doc: &Value) -> Vec<SchemaIssue> {
        let mut out = validate_provider_descriptor(doc);
        if !out.is_empty() { return out; }
        for side in ["provides", "requires"] {
            if let Some(items) = doc.get(side).and_then(Value::as_array) {
                for (i, item) in items.iter().enumerate() {
                    if let Some(c) = item.get("contract").and_then(Value::as_str) {
                        if !self.by_id.contains_key(c) { out.push(issue(&format!("$.{side}[{i}].contract"), format!("contract not in catalog: {c}"))); }
                    }
                }
            }
        }
        out
    }

    pub fn ids(&self) -> impl Iterator<Item = &str> { self.by_id.keys().map(String::as_str) }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn contract(id: &str, implements: &[&str]) -> Value {
        json!({"schema":CONTRACT_SCHEMA,"id":id,"title":id,"description":"test contract",
               "value_schema":{"type":"object"},"implements":implements})
    }
    fn port(port: &str, contract: &str) -> Value {
        json!({"port":port,"contract":contract,"required":true,"cardinality":"one"})
    }

    #[test]
    fn contract_schema_and_self_implements_are_checked() {
        assert!(validate_contract(&contract("nf.test.a@1", &[])).is_empty());
        let mut bad = contract("Not-A-Contract", &[]);
        bad["title"] = json!("");
        assert!(!validate_contract(&bad).is_empty());
        assert!(!validate_contract(&contract("nf.test.a@1", &["nf.test.a@1"])).is_empty());
    }

    #[test]
    fn nominal_compatibility_is_reflexive_and_explicitly_transitive() {
        let docs = vec![contract("nf.test.a@1", &[]), contract("nf.test.b@1", &["nf.test.a@1"])];
        let cat = ContractCatalog::from_docs(&docs).unwrap();
        assert!(cat.accepts("nf.test.b@1", "nf.test.b@1"));
        assert!(cat.accepts("nf.test.b@1", "nf.test.a@1"));
        assert!(!cat.accepts("nf.test.a@1", "nf.test.b@1"));
    }

    #[test]
    fn catalog_rejects_unknown_implements_and_cycles() {
        assert!(ContractCatalog::from_docs(&[contract("nf.test.a@1", &["nf.test.missing@1"])]).is_err());
        assert!(ContractCatalog::from_docs(&[contract("nf.test.a@1", &["nf.test.b@1"]), contract("nf.test.b@1", &["nf.test.a@1"])]).is_err());
    }

    #[test]
    fn provider_requires_existing_contracts_and_unique_ports() {
        let cat = ContractCatalog::from_docs(&[contract("nf.test.a@1", &[]), contract("nf.test.b@1", &[])]).unwrap();
        let good = json!({"schema":PROVIDER_SCHEMA,"id":"op:test","kind":"core_op","version":"1",
                         "provides":[port("out","nf.test.b@1")],"requires":[port("in","nf.test.a@1")]});
        assert!(cat.validate_provider(&good).is_empty());
        let mut dup = good.clone(); dup["provides"].as_array_mut().unwrap().push(port("out","nf.test.a@1"));
        assert!(!validate_provider_descriptor(&dup).is_empty());
        let mut unknown = good.clone(); unknown["requires"][0]["contract"] = json!("nf.test.none@1");
        assert!(!cat.validate_provider(&unknown).is_empty());
    }

    #[test]
    fn provider_digest_is_stable() {
        let d = json!({"schema":PROVIDER_SCHEMA,"id":"asset:a","kind":"asset","version":"1","provides":[port("out","nf.test.a@1")],"requires":[]});
        assert_eq!(provider_digest(&d).unwrap(), provider_digest(&d.clone()).unwrap());
    }

    #[test]
    fn generated_all_op_catalog_is_valid() {
        let doc: Value = serde_json::from_str(include_str!("../../port-capability-catalog.json")).unwrap();
        let catalog = ContractCatalog::from_docs(doc["contracts"].as_array().unwrap()).unwrap();
        let providers = doc["providers"].as_array().unwrap();
        assert_eq!(providers.len(), 855);
        assert_eq!(catalog.ids().count(), 1710);
        for p in providers {
            let issues = catalog.validate_provider(p);
            assert!(issues.is_empty(), "{}: {}", p["id"], issues[0].message);
        }
    }
}
