//! Translate production-template slot contracts into router-ready requirements.
//! Legacy type= remains the old coarse input shape. A required slot without a
//! contract is reported as an explicit unbound obligation, never guessed.

use crate::canonical::digest_value;
use crate::error::CoreError;
use crate::port_contract::ContractCatalog;
use crate::port_router::plan_port_closure;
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


/// Plan closure for every contract-bearing slot. Required slots and unbound
/// required slots determine the template-level routable flag; optional slots keep
/// their individual plans but do not block the template.
pub fn plan_template_closure(catalog: &ContractCatalog, providers: &[Value], template: &Value, seeds: &[String], allow_write: bool, allow_degraded: bool) -> Result<Value, CoreError> {
    let reqs = template_slot_requirements(template)?;
    let mut plans: Vec<Value> = Vec::new();
    let mut all_required_ok = reqs["unbound_required"].as_array().map(|a| a.is_empty()).unwrap_or(false);
    for r in reqs["requirements"].as_array().into_iter().flatten() {
        let required = r["required"].as_bool().unwrap_or(false);
        let contract = r["contract"].as_str().unwrap_or("");
        let p = plan_port_closure(catalog, providers, contract, seeds, allow_write, allow_degraded)?;
        if required && p["reachable"].as_bool() != Some(true) { all_required_ok = false; }
        plans.push(json!({"slot": r["slot"].clone(), "contract": contract, "required": required, "plan": p}));
    }
    let routable = all_required_ok;
    let mut out = json!({
        "schema": "nf-template-route-plan/1",
        "template_id": reqs["template_id"].clone(), "template_version": reqs["template_version"].clone(),
        "requirements_digest": reqs["requirements_digest"].clone(),
        "unbound_required": reqs["unbound_required"].clone(),
        "plans": plans, "routable": routable
    });
    out["plan_digest"] = json!(digest_value(&out)?);
    Ok(out)
}


/// Translate production-order input contracts (propagated from template slots)
/// into router-ready requirements. Orders without contracts stay legacy and are
/// reported as uncontracted rather than guessed.
pub fn order_port_requirements(order: &Value) -> Result<Value, CoreError> {
    let issues = crate::schema::validate("nf-production-order", order);
    if !issues.is_empty() { return Err(CoreError::new("NF-PRT-031").with_message(format!("invalid nf-production-order/1: {} {}", issues[0].path, issues[0].message))); }
    let mut requirements: Vec<Value> = Vec::new();
    let mut uncontracted: Vec<String> = Vec::new();
    for input in order.get("inputs").and_then(Value::as_array).into_iter().flatten() {
        let slot = input.get("slot").and_then(Value::as_str).unwrap_or("");
        match input.get("contract").and_then(Value::as_str) {
            Some(c) if !c.is_empty() => requirements.push(json!({"slot": slot, "contract": c, "required": true})),
            _ => uncontracted.push(slot.to_string()),
        }
    }
    let mut out = json!({
        "schema":"nf-order-port-requirements/1",
        "order_id": order.get("id").cloned().unwrap_or(Value::Null),
        "revision": order.get("revision").cloned().unwrap_or(Value::Null),
        "requirements": requirements, "uncontracted": uncontracted
    });
    out["requirements_digest"] = json!(digest_value(&out)?);
    Ok(out)
}


/// Closure plans for every contract-bearing input of a production order.
/// Legacy orders without any contract stay explicit legacy=true, routable=false.
pub fn plan_order_closure(catalog: &ContractCatalog, providers: &[Value], order: &Value, seeds: &[String], allow_write: bool, allow_degraded: bool) -> Result<Value, CoreError> {
    let reqs = order_port_requirements(order)?;
    let requirements = reqs["requirements"].as_array().cloned().unwrap_or_default();
    let legacy = requirements.is_empty();
    let mut plans: Vec<Value> = Vec::new();
    let mut all_ok = !legacy;
    for r in &requirements {
        let contract = r["contract"].as_str().unwrap_or("");
        let p = plan_port_closure(catalog, providers, contract, seeds, allow_write, allow_degraded)?;
        if p["reachable"].as_bool() != Some(true) { all_ok = false; }
        plans.push(json!({"slot": r["slot"].clone(), "contract": contract, "plan": p}));
    }
    let mut out = json!({
        "schema":"nf-order-route-plan/1", "order_id":reqs["order_id"].clone(), "revision":reqs["revision"].clone(),
        "requirements_digest": reqs["requirements_digest"].clone(), "uncontracted": reqs["uncontracted"].clone(),
        "legacy": legacy, "plans": plans, "routable": all_ok
    });
    out["plan_digest"]=json!(digest_value(&out)?);
    Ok(out)
}

/// Batch-level closure planning: every succeeded row is matched to its
/// production order by order_id and planned with the order planner. Missing
/// orders, legacy uncontracted orders, and unroutable rows block routable=true;
/// failed/queued rows are listed but never planned.
pub fn plan_batch_port_closure(catalog: &ContractCatalog, providers: &[Value], batch: &Value, orders: &[Value], seeds: &[String], allow_write: bool, allow_degraded: bool) -> Result<Value, CoreError> {
    if batch.get("schema").and_then(Value::as_str) != Some("nf-order-batch/1") {
        return Err(CoreError::new("NF-PRT-032").with_message("invalid nf-order-batch/1: schema must be nf-order-batch/1"));
    }
    let batch_id = batch.get("id").and_then(Value::as_str).ok_or_else(|| CoreError::new("NF-PRT-032").with_message("invalid nf-order-batch/1: id is required"))?;
    let rows = batch.get("rows").and_then(Value::as_array).filter(|r| !r.is_empty()).ok_or_else(|| CoreError::new("NF-PRT-032").with_message("invalid nf-order-batch/1: rows must be a non-empty array"))?;
    let mut by_id: std::collections::HashMap<&str, &Value> = std::collections::HashMap::new();
    for o in orders {
        if let Some(id) = o.get("id").and_then(Value::as_str) { by_id.entry(id).or_insert(o); }
    }
    let mut out_rows: Vec<Value> = Vec::new();
    let (mut total, mut succeeded, mut failed, mut queued, mut planned, mut missing, mut legacy_orders) = (0u64, 0u64, 0u64, 0u64, 0u64, 0u64, 0u64);
    let mut all_ok = true;
    for row in rows {
        total += 1;
        let rno = row.get("row").cloned().unwrap_or(Value::Null);
        let key = row.get("key").cloned().unwrap_or(Value::Null);
        let status = row.get("status").and_then(Value::as_str).unwrap_or("queued");
        if status == "succeeded" {
            succeeded += 1;
            let order_id = row.get("order_id").cloned().unwrap_or(Value::Null);
            match order_id.as_str().and_then(|id| by_id.get(id)) {
                Some(order) => {
                    let plan = plan_order_closure(catalog, providers, order, seeds, allow_write, allow_degraded)?;
                    if plan["legacy"].as_bool() == Some(true) { legacy_orders += 1; }
                    if plan["routable"].as_bool() != Some(true) { all_ok = false; }
                    planned += 1;
                    out_rows.push(json!({"row":rno,"key":key,"status":"succeeded","order_id":order_id,"route_plan":plan}));
                }
                None => {
                    missing += 1; all_ok = false;
                    out_rows.push(json!({"row":rno,"key":key,"status":"succeeded","order_id":order_id,"route_plan":Value::Null,"error":"missing_order"}));
                }
            }
        } else if status == "failed" { failed += 1; out_rows.push(json!({"row":rno,"key":key,"status":"failed"})); }
        else { queued += 1; out_rows.push(json!({"row":rno,"key":key,"status":"queued"})); }
    }
    let routable = planned > 0 && missing == 0 && all_ok;
    let mut out = json!({
        "schema":"nf-order-batch-route-plan/1", "batch_id": batch_id,
        "summary":{"total":total,"succeeded":succeeded,"failed":failed,"queued":queued,"planned":planned,"missing_orders":missing},
        "rows": out_rows, "legacy_orders": legacy_orders, "routable": routable
    });
    out["plan_digest"] = json!(digest_value(&out)?);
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

#[cfg(test)]
mod template_closure_tests {
    use super::*;
    use crate::port_contract::ContractCatalog;
    fn template() -> Value {
        let mut v: Value = serde_json::from_str(include_str!("../../fixtures/production-template/valid/nf-production-template.json")).unwrap();
        v["slots"][0]["contract"] = json!("nf.asset.text@1");
        v
    }
    fn cat() -> ContractCatalog {
        ContractCatalog::from_docs(&[json!({"schema":"nf-port-contract/1","id":"nf.asset.text@1","title":"text","description":"d","value_schema":{"type":"object"},"implements":[]}),json!({"schema":"nf-port-contract/1","id":"nf.asset.image@1","title":"image","description":"d","value_schema":{"type":"object"},"implements":[]})]).unwrap()
    }
    fn provider(contracts: &[&str]) -> Value {
        let provides: Vec<Value> = contracts.iter().map(|c| json!({"port":"out","contract":c})).collect();
        json!({"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":"a".repeat(64),"provides":provides,"requires":[],"availability":"available","side_effect":"read","consent_required":false})
    }
    #[test]
    fn required_slot_is_routable_with_matching_provider_and_optional_gap_does_not_block() {
        let mut t = template(); t["slots"][1]["contract"] = json!("nf.asset.image@1");
        let out = plan_template_closure(&cat(), &[provider(&["nf.asset.text@1"])], &t, &[], false, false).unwrap();
        assert!(crate::schema::validate("nf-template-route-plan", &out).is_empty(), "{:?}", crate::schema::validate("nf-template-route-plan", &out));
        assert_eq!(out["routable"], true);
        assert_eq!(out["plans"].as_array().unwrap().len(), 2);
        assert_eq!(out["plans"][0]["plan"]["reachable"], true);
        assert_eq!(out["plans"][1]["required"], false);
        assert_eq!(out["plans"][1]["plan"]["reachable"], false);
        assert_eq!(out["unbound_required"].as_array().unwrap().len(), 0);
    }
    #[test]
    fn unbound_required_slot_makes_template_not_routable() {
        let mut t = template(); t["slots"][0].as_object_mut().unwrap().remove("contract");
        let out = plan_template_closure(&cat(), &[provider(&["nf.asset.text@1"])], &t, &[], false, false).unwrap();
        assert_eq!(out["routable"], false);
        assert_eq!(out["unbound_required"][0], "brief");
    }
}

#[cfg(test)]
mod order_contract_tests {
    use super::*;
    fn order() -> Value { serde_json::from_str(include_str!("../../fixtures/schema/valid/nf-production-order/basic.json")).unwrap() }
    #[test]
    fn order_input_contracts_become_required_router_requirements() {
        let mut o = order(); o["inputs"][0]["contract"] = json!("nf.asset.text@1");
        let r = order_port_requirements(&o).unwrap();
        assert_eq!(r["requirements"][0]["slot"], "brief");
        assert_eq!(r["requirements"][0]["contract"], "nf.asset.text@1");
        assert_eq!(r["requirements"][0]["required"], true);
        assert_eq!(r["uncontracted"].as_array().unwrap().len(), 0);
        assert_eq!(r["requirements_digest"].as_str().unwrap().len(), 64);
        let legacy = order_port_requirements(&order()).unwrap();
        assert_eq!(legacy["requirements"].as_array().unwrap().len(), 0);
        assert_eq!(legacy["uncontracted"][0], "brief");
    }
}

#[cfg(test)]
mod order_closure_tests {
    use super::*;
    fn order() -> Value {
        let mut v: Value = serde_json::from_str(include_str!("../../fixtures/schema/valid/nf-production-order/basic.json")).unwrap();
        v["inputs"][0]["contract"] = json!("nf.asset.text@1");
        v
    }
    fn provider() -> Value {
        json!({"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":"a".repeat(64),"provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],"availability":"available","side_effect":"read","consent_required":false})
    }
    #[test]
    fn contracted_order_plans_and_legacy_order_is_explicitly_not_routable() {
        let cat = ContractCatalog::from_docs(&[json!({"schema":"nf-port-contract/1","id":"nf.asset.text@1","title":"text","description":"d","value_schema":{"type":"object"},"implements":[]})]).unwrap();
        let out = plan_order_closure(&cat, &[provider()], &order(), &[], false, false).unwrap();
        assert!(crate::schema::validate("nf-order-route-plan", &out).is_empty(), "{:?}", crate::schema::validate("nf-order-route-plan", &out));
        assert_eq!(out["routable"], true);
        assert_eq!(out["legacy"], false);
        assert_eq!(out["plans"][0]["plan"]["steps"][0]["provider_id"], "asset:a_text");
        let legacy_order: Value = serde_json::from_str(include_str!("../../fixtures/schema/valid/nf-production-order/basic.json")).unwrap();
        let legacy = plan_order_closure(&cat, &[provider()], &legacy_order, &[], false, false).unwrap();
        assert_eq!(legacy["routable"], false);
        assert_eq!(legacy["legacy"], true);
        assert_eq!(legacy["uncontracted"][0], "brief");
    }
}

#[cfg(test)]
mod batch_closure_tests {
    use super::*;
    fn cat() -> ContractCatalog {
        ContractCatalog::from_docs(&[json!({"schema":"nf-port-contract/1","id":"nf.asset.text@1","title":"text","description":"d","value_schema":{"type":"object"},"implements":[]})]).unwrap()
    }
    fn provider() -> Value {
        json!({"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":"a".repeat(64),"provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],"availability":"available","side_effect":"read","consent_required":false})
    }
    fn order(id: &str, with_contract: bool) -> Value {
        let mut v: Value = serde_json::from_str(include_str!("../../fixtures/schema/valid/nf-production-order/basic.json")).unwrap();
        v["id"] = json!(id);
        if with_contract { v["inputs"][0]["contract"] = json!("nf.asset.text@1"); }
        v
    }
    fn batch(rows: Value) -> Value {
        json!({"schema":"nf-order-batch/1","id":"ob_t-0001","rows":rows})
    }
    #[test]
    fn succeeded_rows_are_planned_and_failed_or_queued_rows_listed_only() {
        let b = batch(json!([
            {"row":1,"key":"A","status":"succeeded","order_id":"po_alpha"},
            {"row":2,"key":"B","status":"failed"},
            {"row":3,"key":"C","status":"queued"}
        ]));
        let out = plan_batch_port_closure(&cat(), &[provider()], &b, &[order("po_alpha", true)], &[], false, false).unwrap();
        let issues = crate::schema::validate("nf-order-batch-route-plan", &out);
        assert!(issues.is_empty(), "{:?}", issues);
        assert_eq!(out["routable"], true);
        assert_eq!(out["summary"]["planned"], 1);
        assert_eq!(out["summary"]["failed"], 1);
        assert_eq!(out["summary"]["queued"], 1);
        assert_eq!(out["rows"][0]["route_plan"]["routable"], true);
        assert!(out["rows"][1].get("route_plan").is_none());
        assert_eq!(out["legacy_orders"], 0);
    }
    #[test]
    fn missing_order_and_legacy_order_both_block_routable() {
        let b = batch(json!([{"row":1,"key":"A","status":"succeeded","order_id":"po_missing-01"}]));
        let missing = plan_batch_port_closure(&cat(), &[provider()], &b, &[], &[], false, false).unwrap();
        assert_eq!(missing["routable"], false);
        assert_eq!(missing["summary"]["missing_orders"], 1);
        assert_eq!(missing["rows"][0]["error"], "missing_order");
        assert_eq!(missing["rows"][0]["route_plan"], Value::Null);
        let b2 = batch(json!([{"row":1,"key":"A","status":"succeeded","order_id":"po_legacy"}]));
        let legacy = plan_batch_port_closure(&cat(), &[provider()], &b2, &[order("po_legacy", false)], &[], false, false).unwrap();
        assert_eq!(legacy["routable"], false);
        assert_eq!(legacy["legacy_orders"], 1);
        assert_eq!(legacy["rows"][0]["route_plan"]["legacy"], true);
    }
}
