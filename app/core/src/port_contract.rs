//! NF Port Contract kernel: the semantic contract + provider descriptor vocabulary.
//!
//! This module defines the *normal form* only. Routing, asset lifecycle and graph
//! execution consume these validators; they do not get to invent a second vocabulary.

use crate::error::CoreError;
use crate::schema::{validate, SchemaIssue};
use serde_json::{json, Value};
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
pub fn provider_digest(doc: &Value) -> Result<String, CoreError> {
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

    pub fn contains(&self, id: &str) -> bool { self.by_id.contains_key(id) }

    /// Extend the catalog with extra contract documents (for example a skill
    /// package's nf-provider.json contracts). Duplicate ids are rejected.
    pub fn with_docs(&self, extra: &[Value]) -> Result<Self, Vec<SchemaIssue>> {
        let mut docs: Vec<Value> = self.by_id.values().cloned().collect();
        docs.extend(extra.iter().cloned());
        Self::from_docs(&docs)
    }

    /// Canonical digest over all contract documents, independent of input order.
    pub fn canonical_digest(&self) -> Result<String, CoreError> {
        let docs: Vec<Value> = self.by_id.values().cloned().collect();
        crate::canonical::digest_value(&Value::Array(docs))
    }
}

const SEMANTIC_ASSET_KINDS: [&str; 10] = ["text", "file", "image", "fragment", "quote", "report", "pack", "pipeline", "template", "evidence-set"];
const SEMANTIC_BLOCK_KINDS: [&str; 7] = ["section", "slot", "paragraph", "list", "table", "code", "quote"];

fn semantic_base_contract(id: &str, title: &str) -> Value {
    json!({"schema":CONTRACT_SCHEMA,"id":id,"title":title,"description":"Semantic base contract grounded in an existing NF enum label; only explicit implements participants are compatible.","value_schema":{"type":"object"},"implements":[]})
}

/// Bring one nf-module/1 into the same provider vocabulary without overwriting
/// its existing accepts/emits metadata. Contract ids are version-major opaque;
/// later semantic bindings can relate them to asset/block contracts explicitly.
pub fn module_port_bundle(doc: &Value) -> Result<Value, CoreError> {
    let errs = validate("nf-module", doc);
    if !errs.is_empty() { return Err(CoreError::new("NF-PRT-001").with_message(format!("invalid nf-module/1: {}", errs[0].message))); }
    let id = doc.get("id").and_then(Value::as_str).unwrap_or("");
    let version = doc.get("version").and_then(Value::as_str).unwrap_or("1.0.0");
    let major = version.split('.').next().unwrap_or("1");
    let digest = crate::canonical::digest_value(doc)?;
    let in_contract = format!("nf.module.{id}.request@{major}");
    let out_contract = format!("nf.module.{id}.result@{major}");
    let mut contracts = vec![opaque_contract(&in_contract, &format!("{id} module request")), opaque_contract(&out_contract, &format!("{id} module result"))];
    let mut requires = vec![json!({"port":"request","contract":in_contract,"required":true,"cardinality":"one"})];
    let mut provides = vec![json!({"port":"result","contract":out_contract,"required":true,"cardinality":"many"})];
    // Existing accepts.assets is an allow-list, not an AND requirement: expose its
    // recognized labels as optional semantic input ports and preserve unknown labels
    // only in adapter.accepts. Existing emits.blocks labels become semantic outputs.
    for label in doc.pointer("/accepts/assets").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_str) {
        if !SEMANTIC_ASSET_KINDS.contains(&label) { continue; }
        let cid = format!("nf.asset.{label}@1");
        contracts.push(semantic_base_contract(&cid, &format!("NF asset {label}")));
        requires.push(json!({"port":format!("asset-{label}"),"contract":cid,"required":false,"cardinality":"one"}));
    }
    for label in doc.pointer("/emits/blocks").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_str) {
        if !SEMANTIC_BLOCK_KINDS.contains(&label) { continue; }
        let cid = format!("nf.block.{label}@1");
        contracts.push(semantic_base_contract(&cid, &format!("NF block {label}")));
        provides.push(json!({"port":format!("block-{label}"),"contract":cid,"required":true,"cardinality":"many"}));
    }
    let provider = json!({
        "schema": PROVIDER_SCHEMA, "id": format!("module:{id}@{version}"), "kind": "module",
        "version": version, "digest": digest, "description": doc.get("title").and_then(Value::as_str).unwrap_or(id),
        "requires": requires, "provides": provides,
        "availability":"available", "side_effect":"read", "consent_required":false,
        "adapter": {"source_schema":"nf-module/1","module_id":id,"accepts":doc.get("accepts").cloned().unwrap_or(Value::Null),"emits":doc.get("emits").cloned().unwrap_or(Value::Null)}
    });
    Ok(json!({"contracts":contracts,"provider":provider}))
}

/// Same for nf-recipe/1. Recipe execution is treated as possibly mutating until
/// a more specific effect declaration is available, so consent stays required.
pub fn recipe_port_bundle(doc: &Value) -> Result<Value, CoreError> {
    let errs = validate("nf-recipe", doc);
    if !errs.is_empty() { return Err(CoreError::new("NF-PRT-001").with_message(format!("invalid nf-recipe/1: {}", errs[0].message))); }
    let id = doc.get("id").and_then(Value::as_str).unwrap_or("");
    let version = doc.get("version").and_then(Value::as_str).unwrap_or("1.0.0");
    let major = version.split('.').next().unwrap_or("1");
    let digest = crate::canonical::digest_value(doc)?;
    let in_contract = format!("nf.recipe.{id}.request@{major}");
    let out_contract = format!("nf.recipe.{id}.result@{major}");
    let contracts = vec![opaque_contract(&in_contract, &format!("{id} recipe request")), opaque_contract(&out_contract, &format!("{id} recipe result"))];
    let provider = json!({
        "schema": PROVIDER_SCHEMA, "id": format!("recipe:{id}@{version}"), "kind": "recipe",
        "version": version, "digest": digest, "description": doc.get("title").and_then(Value::as_str).unwrap_or(id),
        "requires": [{"port":"request","contract":in_contract,"required":true,"cardinality":"one"}],
        "provides": [{"port":"result","contract":out_contract,"required":true,"cardinality":"one"}],
        "availability":"available", "side_effect":"mixed", "consent_required":true,
        "adapter": {"source_schema":"nf-recipe/1","recipe_id":id,"form":doc.get("form").cloned().unwrap_or(Value::Null)}
    });
    Ok(json!({"contracts":contracts,"provider":provider}))
}

fn opaque_contract(id: &str, title: &str) -> Value {
    json!({"schema":CONTRACT_SCHEMA,"id":id,"title":title,"description":format!("Generated opaque interface for {title}; compatible only with itself unless explicitly bound."),"value_schema":{"type":"object"},"implements":[]})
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
        assert_eq!(providers.len(), 877);
        assert_eq!(catalog.ids().count(), 1781);
        for p in providers {
            let issues = catalog.validate_provider(p);
            assert!(issues.is_empty(), "{}: {}", p["id"], issues[0].message);
        }
    }

    #[test]
    fn module_and_recipe_bundles_join_the_contract_catalog() {
        let module: Value = serde_json::from_str(include_str!("../../fixtures/schema/valid/nf-module/minimal.json")).unwrap();
        let mb = module_port_bundle(&module).unwrap();
        let cat = ContractCatalog::from_docs(mb["contracts"].as_array().unwrap()).unwrap();
        assert!(cat.validate_provider(&mb["provider"]).is_empty());
        assert_eq!(mb["provider"]["kind"], "module");
        assert!(mb["provider"]["provides"].as_array().unwrap().iter().any(|p| p["contract"] == "nf.block.section@1"));
        assert!(mb["provider"]["provides"].as_array().unwrap().iter().any(|p| p["contract"] == "nf.block.paragraph@1"));
        let report_req = mb["provider"]["requires"].as_array().unwrap().iter().find(|p| p["contract"] == "nf.asset.report@1").unwrap();
        assert_eq!(report_req["required"], false);
        assert_eq!(mb["provider"]["adapter"]["emits"]["blocks"][0], "section");
        let recipe: Value = serde_json::from_str(include_str!("../../fixtures/schema/valid/nf-recipe/minimal.json")).unwrap();
        let rb = recipe_port_bundle(&recipe).unwrap();
        let cat2 = ContractCatalog::from_docs(rb["contracts"].as_array().unwrap()).unwrap();
        assert!(cat2.validate_provider(&rb["provider"]).is_empty());
        assert_eq!(rb["provider"]["kind"], "recipe");
        assert_eq!(rb["provider"]["consent_required"], true);
    }
}
