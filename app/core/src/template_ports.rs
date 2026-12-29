//! Translate production-template slot contracts into router-ready requirements.
//! Legacy type= remains the old coarse input shape. A required slot without a
//! contract is reported as an explicit unbound obligation, never guessed.

use crate::canonical::digest_value;
use crate::error::CoreError;
use serde_json::{json, Value};

pub const TEMPLATE_REQUIREMENTS_SCHEMA: &str = "nf-template-port-requirements/1";

pub fn template_slot_requirements(doc: &Value) -> Result<Value, CoreError> {
    if doc.get("schema").and_then(Value::as_str) != Some("nf-production-template/1") {
        return Err(CoreError::new("NF-PRT-030").with_message("expected nf-production-template/1"));
    }
    let slots = doc.get("slots").and_then(Value::as_array).ok_or_else(|| CoreError::new("NF-PRT-030").with_message("template slots missing"))?;
    let mut requirements: Vec<Value> = Vec::new();
    let mut unbound_required: Vec<String> = Vec::new();
    for slot in slots {
        let name = slot.get("name").and_then(Value::as_str).unwrap_or("");
        let required = slot.get("required").and_then(Value::as_bool).unwrap_or(false);
        match slot.get("contract").and_then(Value::as_str) {
            Some(c) if !c.is_empty() => requirements.push(json!({
                "slot": name, "contract": c, "required": required,
                "legacy_type": slot.get("type").cloned().unwrap_or(Value::Null)
            })),
            _ if required => unbound_required.push(name.to_string()),
            _ => {}
        }
    }
    let mut out = json!({
        "schema": TEMPLATE_REQUIREMENTS_SCHEMA,
        "template_id": doc.get("id").cloned().unwrap_or(Value::Null),
        "template_version": doc.get("version").cloned().unwrap_or(Value::Null),
        "requirements": requirements,
        "unbound_required": unbound_required
    });
    out["requirements_digest"] = json!(digest_value(&out)?);
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::port_contract::ContractCatalog;
    use crate::port_router::plan_port_closure;

    fn template() -> Value {
        let mut v: Value = serde_json::from_str(include_str!("../../fixtures/production-template/valid/nf-production-template.json")).unwrap();
        v["slots"][0]["contract"] = json!("nf.asset.text@1");
        v
    }

    #[test]
    fn slot_contracts_become_router_requirements_and_required_gap_is_explicit() {
        let r = template_slot_requirements(&template()).unwrap();
        let reqs = r["requirements"].as_array().unwrap();
        assert_eq!(reqs.len(), 1);
        assert_eq!(reqs[0]["slot"], "brief");
        assert_eq!(reqs[0]["contract"], "nf.asset.text@1");
        assert_eq!(reqs[0]["required"], true);
        assert!(r["requirements_digest"].as_str().unwrap().len() == 64);
        let mut missing = template(); missing["slots"][0].as_object_mut().unwrap().remove("contract");
        let r2 = template_slot_requirements(&missing).unwrap();
        assert_eq!(r2["unbound_required"][0], "brief");
    }

    #[test]
    fn template_contract_plans_against_a_provider_using_the_same_contract() {
        let reqs = template_slot_requirements(&template()).unwrap();
        let contract = reqs["requirements"][0]["contract"].as_str().unwrap().to_string();
        let c = json!({"schema":"nf-port-contract/1","id":contract,"title":"text","description":"d","value_schema":{"type":"object"},"implements":[]});
        let p = json!({"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":"a".repeat(64),"provides":[{"port":"out","contract":contract}],"requires":[],"availability":"available","side_effect":"read","consent_required":false});
        let cat = ContractCatalog::from_docs(&[c]).unwrap();
        let plan = plan_port_closure(&cat, &[p], &contract, &[], false, false).unwrap();
        assert_eq!(plan["reachable"], true);
    }
}
