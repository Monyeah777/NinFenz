//! Pure invalidation closure over typed port-graph check results. A changed
//! node binding (provider id/version/digest or resolution status) and a changed
//! incoming data edge seed staleness; descendants reached through data edges
//! are stale transitively. No unrelated provider pool churn is propagated.

use crate::error::CoreError;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet, VecDeque};

fn sv<'a>(v: &'a Value, k: &str) -> &'a str { v.get(k).and_then(Value::as_str).unwrap_or("") }

fn binding_key(v: &Value) -> String {
    format!("{}|{}|{}|{}|{}", sv(v, "provider_id"), sv(v, "version"), sv(v, "digest"), v.get("resolved").and_then(Value::as_bool).unwrap_or(false), v.get("node").and_then(Value::as_str).unwrap_or(""))
}

fn incoming_by_node(check: &Value) -> BTreeMap<String, Vec<String>> {
    let mut map: BTreeMap<String, Vec<String>> = BTreeMap::new();
    if let Some(es) = check.get("edges").and_then(Value::as_array) {
        for e in es {
            let to = sv(e, "to").to_string();
            map.entry(to).or_default().push(format!("{}:{}:{}:{}:{}", sv(e, "id"), sv(e, "from"), sv(e, "from_port"), sv(e, "to_port"), sv(e, "from_contract")));
        }
    }
    for v in map.values_mut() { v.sort(); }
    map
}

/// Compare two nf-port-graph-check/1 results for the same graph. Returns ids
/// that are stale in the new graph. New nodes, changed bindings, removed nodes
/// and nodes with changed incoming edge signatures are seeds; then closure over
/// current data edges.
pub fn compute_stale_nodes(previous: &Value, current: &Value) -> Result<Vec<String>, CoreError> {
    if previous.get("schema").and_then(Value::as_str) != Some("nf-port-graph-check/1") || current.get("schema").and_then(Value::as_str) != Some("nf-port-graph-check/1") {
        return Err(CoreError::new("NF-PSG-001").with_message("previous/current must be nf-port-graph-check/1 results"));
    }
    if sv(previous, "graph_id") != sv(current, "graph_id") {
        return Err(CoreError::new("NF-PSG-002").with_message("cannot diff different graph ids"));
    }
    let old_b: BTreeMap<String, String> = previous.get("bindings").and_then(Value::as_array).into_iter().flatten().map(|b| (sv(b, "node").to_string(), binding_key(b))).collect();
    let new_b: BTreeMap<String, String> = current.get("bindings").and_then(Value::as_array).into_iter().flatten().map(|b| (sv(b, "node").to_string(), binding_key(b))).collect();
    let mut seeds: BTreeSet<String> = BTreeSet::new();
    for (node, key) in &new_b {
        match old_b.get(node) { Some(old) if old == key => {}, _ => { seeds.insert(node.clone()); } }
    }
    for node in old_b.keys() { if !new_b.contains_key(node) { seeds.insert(node.clone()); } }

    let old_in = incoming_by_node(previous);
    let new_in = incoming_by_node(current);
    let mut all_nodes: BTreeSet<String> = old_in.keys().cloned().chain(new_in.keys().cloned()).collect();
    all_nodes.extend(old_b.keys().cloned()); all_nodes.extend(new_b.keys().cloned());
    for node in all_nodes {
        if old_in.get(&node) != new_in.get(&node) { seeds.insert(node); }
    }

    let mut queue: VecDeque<String> = seeds.iter().cloned().collect();
    let mut stale: BTreeSet<String> = seeds;
    while let Some(u) = queue.pop_front() {
        if let Some(es) = current.get("edges").and_then(Value::as_array) {
            for e in es {
                if sv(e, "from") == u {
                    let to = sv(e, "to").to_string();
                    if stale.insert(to.clone()) { queue.push_back(to); }
                }
            }
        }
    }
    Ok(stale.into_iter().collect())
}

fn branch_steps_value(plan: &Value) -> Value {
    json!({"steps": plan.get("steps").cloned().unwrap_or_else(|| json!([])), "reachable": plan.get("reachable").cloned().unwrap_or(Value::Null)})
}

fn extract_plan_branches(plan: &Value) -> Result<BTreeMap<String, Value>, CoreError> {
    let schema = sv(plan, "schema");
    let mut out: BTreeMap<String, Value> = BTreeMap::new();
    match schema {
        "nf-port-closure-plan/1" => { out.insert("goal".into(), branch_steps_value(plan)); }
        "nf-template-route-plan/1" | "nf-order-route-plan/1" => {
            for p in plan.get("plans").and_then(Value::as_array).into_iter().flatten() {
                let slot = sv(p, "slot");
                let inner = p.get("plan").cloned().unwrap_or(Value::Null);
                let mut v = branch_steps_value(&inner);
                v["contract"] = p.get("contract").cloned().unwrap_or(Value::Null);
                out.insert(format!("slot:{slot}"), v);
            }
        }
        "nf-order-batch-route-plan/1" => {
            for r in plan.get("rows").and_then(Value::as_array).into_iter().flatten() {
                let row = r.get("row").map(|v| v.to_string()).unwrap_or_else(|| "?".into());
                let route = r.get("route_plan");
                let mut any = false;
                if let Some(route) = route.filter(|v| v.is_object()) {
                    for p in route.get("plans").and_then(Value::as_array).into_iter().flatten() {
                        let slot = sv(p, "slot");
                        let inner = p.get("plan").cloned().unwrap_or(Value::Null);
                        let mut v = branch_steps_value(&inner);
                        v["contract"] = p.get("contract").cloned().unwrap_or(Value::Null);
                        out.insert(format!("row:{row}/slot:{slot}"), v);
                        any = true;
                    }
                }
                if !any {
                    let route = route.filter(|v| v.is_object());
                    out.insert(format!("row:{row}"), json!({
                        "route_routable": route.and_then(|r| r.get("routable")).cloned().unwrap_or(Value::Null),
                        "route_legacy": route.and_then(|r| r.get("legacy")).cloned().unwrap_or(Value::Null),
                        "route_uncontracted": route.and_then(|r| r.get("uncontracted")).cloned().unwrap_or(Value::Null),
                        "error": r.get("error").cloned().unwrap_or(Value::Null),
                        "status": r.get("status").cloned().unwrap_or(Value::Null)
                    }));
                }
            }
        }
        _ => return Err(CoreError::new("NF-PSG-003").with_message(format!("unsupported plan schema: {schema}"))),
    }
    Ok(out)
}

fn provider_sig(step: Option<&Value>) -> Option<String> {
    step.map(|s| format!("{}@{}:{}", sv(s, "provider_id"), sv(s, "version"), sv(s, "digest")))
}

/// Compare two route plans with the same identity and report whether the chosen
/// provider chain became stale. Changes to unrelated providers only alter the
/// plan/providers digest and intentionally do NOT mark the plan stale.
pub fn diff_route_plan_staleness(previous: &Value, current: &Value) -> Result<Value, CoreError> {
    let schema = sv(previous, "schema");
    if schema.is_empty() || schema != sv(current, "schema") {
        return Err(CoreError::new("NF-PSG-003").with_message("previous/current must share the same route plan schema"));
    }
    match schema {
        "nf-template-route-plan/1" => if sv(previous, "template_id") != sv(current, "template_id") { return Err(CoreError::new("NF-PSG-004").with_message("cannot diff different template ids")); },
        "nf-order-route-plan/1" => if sv(previous, "order_id") != sv(current, "order_id") { return Err(CoreError::new("NF-PSG-004").with_message("cannot diff different order ids")); },
        "nf-order-batch-route-plan/1" => if sv(previous, "batch_id") != sv(current, "batch_id") { return Err(CoreError::new("NF-PSG-004").with_message("cannot diff different batch ids")); },
        "nf-port-closure-plan/1" => if sv(previous, "goal") != sv(current, "goal") { return Err(CoreError::new("NF-PSG-004").with_message("cannot diff different closure goals")); },
        _ => return Err(CoreError::new("NF-PSG-003").with_message(format!("unsupported plan schema: {schema}"))),
    }
    let old_b = extract_plan_branches(previous)?;
    let new_b = extract_plan_branches(current)?;
    let mut reasons: Vec<Value> = Vec::new();
    let mut stale_branches: Vec<String> = Vec::new();
    let mut changed_providers: Vec<Value> = Vec::new();
    let fields: &[&str] = match schema {
        "nf-port-closure-plan/1" => &["seeds", "allow_write", "allow_degraded"],
        "nf-template-route-plan/1" => &["template_version", "requirements_digest", "unbound_required"],
        "nf-order-route-plan/1" => &["revision", "requirements_digest", "uncontracted", "legacy"],
        "nf-order-batch-route-plan/1" => &["summary", "legacy_orders"],
        _ => &[],
    };
    for f in fields {
        let a = previous.get(*f); let b = current.get(*f);
        if a != b { reasons.push(json!({"code":"field_changed","path":*f,"detail":format!("{} → {}", a.map(Value::to_string).unwrap_or_else(|| "null".into()), b.map(Value::to_string).unwrap_or_else(|| "null".into()))})); }
    }
    let routable_field = if schema == "nf-port-closure-plan/1" { "reachable" } else { "routable" };
    let pr = previous.get(routable_field).and_then(Value::as_bool);
    let cr = current.get(routable_field).and_then(Value::as_bool);
    if pr != cr { reasons.push(json!({"code":"routability_changed","path":routable_field,"detail":format!("{:?} → {:?}", pr, cr)})); }
    let mut keys: BTreeSet<String> = old_b.keys().cloned().collect();
    keys.extend(new_b.keys().cloned());
    for key in keys {
        match (old_b.get(&key), new_b.get(&key)) {
            (None, Some(_)) => { stale_branches.push(key.clone()); reasons.push(json!({"code":"branch_added","path":key,"detail":"branch was not in previous plan"})); }
            (Some(_), None) => { stale_branches.push(key.clone()); reasons.push(json!({"code":"branch_removed","path":key,"detail":"branch missing in current plan"})); }
            (Some(o), Some(n)) if o != n => {
                stale_branches.push(key.clone());
                let o_steps = o.get("steps"); let n_steps = n.get("steps");
                if o_steps != n_steps {
                    reasons.push(json!({"code":"steps_changed","path":key,"detail":"closure steps changed"}));
                    if let (Some(os), Some(ns)) = (o_steps.and_then(Value::as_array), n_steps.and_then(Value::as_array)) {
                        for i in 0..os.len().max(ns.len()) {
                            let (a, b) = (provider_sig(os.get(i)), provider_sig(ns.get(i)));
                            if a != b { changed_providers.push(json!({"branch":key,"step":i,"before":a,"after":b})); }
                        }
                    }
                } else {
                    reasons.push(json!({"code":"branch_changed","path":key,"detail":"branch metadata changed"}));
                }
            }
            _ => {}
        }
    }
    let stale = !reasons.is_empty();
    let mut out = json!({
        "schema":"nf-port-plan-stale-diff/1", "plan_schema":schema, "stale":stale,
        "previous_plan_digest":previous.get("plan_digest").cloned().unwrap_or(Value::Null),
        "current_plan_digest":current.get("plan_digest").cloned().unwrap_or(Value::Null),
        "reasons":reasons, "stale_branches":stale_branches, "changed_providers":changed_providers,
        "previous_routable":pr, "current_routable":cr
    });
    out["previous_plan_digest"]=previous.get("plan_digest").cloned().unwrap_or(Value::Null);
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::port_contract::{ContractCatalog, CONTRACT_SCHEMA};
    use crate::port_graph::check_port_graph;
    use serde_json::json;

    fn contract(id: &str) -> Value { json!({"schema":CONTRACT_SCHEMA,"id":id,"title":id,"description":"d","value_schema":{"type":"object"},"implements":[]}) }
    fn node(id: &str, pid: &str, cin: &str, cout: &str) -> Value {
        let mut n=json!({"id":id,"kind":"operation","title":id,"provider_ref":{"id":pid},"ports":{"in":[],"out":[]},"params":{}});
        let mut pc=json!({"in":{},"out":{}});
        if !cin.is_empty(){n["ports"]["in"]=json!(["in"]);pc["in"]["in"]=json!(cin);}
        if !cout.is_empty(){n["ports"]["out"]=json!(["out"]);pc["out"]["out"]=json!(cout);}
        n["port_contracts"]=pc; n
    }
    fn p(id: &str, cin: Option<&str>, cout: Option<&str>, digest: &str) -> Value {
        let req=cin.map(|c|vec![json!({"port":"in","contract":c})]).unwrap_or_default();
        let pro=cout.map(|c|vec![json!({"port":"out","contract":c})]).unwrap_or_default();
        json!({"schema":"nf-port-provider/1","id":id,"kind":"core_op","version":"1","digest":digest.repeat(64),"provides":pro,"requires":req,"availability":"available","side_effect":"read","consent_required":false})
    }
    fn graph() -> Value { json!({"schema":"nf-pipeline-graph/2","id":"g-test","version":"1.0.0","mode":"simple","nodes":[node("N01","p1","","nf.t.a@1"),node("N02","p2","nf.t.a@1","nf.t.b@1")],"edges":[{"id":"E01","from":"N01","to":"N02","from_port":"out","to_port":"in","type":"data"}],"weights":{},"params":{},"settings":{"required_stages":[]}}) }
    fn check(d1: &str, d2: &str) -> Value {
        let c=ContractCatalog::from_docs(&[contract("nf.t.a@1"),contract("nf.t.b@1")]).unwrap();
        check_port_graph(&c, &[p("p1",None,Some("nf.t.a@1"),d1),p("p2",Some("nf.t.a@1"),Some("nf.t.b@1"),d2)], &graph()).unwrap()
    }
    #[test]
    fn changed_upstream_binding_stales_downstream_only_where_referenced() {
        let old=check("a","b"); let new=check("c","b");
        let stale=compute_stale_nodes(&old,&new).unwrap();
        assert_eq!(stale, vec!["N01".to_string(),"N02".to_string()]);
        let new2=check("a","c");
        let stale2=compute_stale_nodes(&old,&new2).unwrap();
        assert_eq!(stale2, vec!["N02".to_string()]);
    }
    #[test]
    fn identical_check_has_empty_closure() {
        let a=check("a","b"); let b=check("a","b");
        assert!(compute_stale_nodes(&a,&b).unwrap().is_empty());
    }
    fn scat() -> ContractCatalog {
        ContractCatalog::from_docs(&[json!({"schema":"nf-port-contract/1","id":"nf.t.a@1","title":"a","description":"d","value_schema":{"type":"object"},"implements":[]})]).unwrap()
    }
    fn sprov(digest: &str) -> Value {
        json!({"schema":"nf-port-provider/1","id":"asset:a","kind":"asset","version":"1","digest":digest.repeat(64),"provides":[{"port":"out","contract":"nf.t.a@1"}],"requires":[],"availability":"available","side_effect":"read","consent_required":false})
    }
    fn sclosure(digest: &str) -> Value {
        crate::port_router::plan_port_closure(&scat(), &[sprov(digest)], "nf.t.a@1", &[], false, false).unwrap()
    }
    #[test]
    fn changed_chosen_provider_stales_closure_plan_but_unrelated_pool_churn_does_not() {
        let old = sclosure("a"); let new = sclosure("b");
        let d = diff_route_plan_staleness(&old, &new).unwrap();
        let issues = crate::schema::validate("nf-port-plan-stale-diff", &d);
        assert!(issues.is_empty(), "{:?}", issues);
        assert_eq!(d["stale"], true);
        assert!(d["reasons"].as_array().unwrap().iter().any(|r| r["code"] == "steps_changed"));
        assert!(d["changed_providers"].as_array().unwrap().iter().any(|c| c["before"].as_str().unwrap().contains("asset:a@1:") && c["after"].as_str().unwrap().contains(&"b".repeat(64))));
        let extra = json!({"schema":"nf-port-provider/1","id":"asset:unrelated","kind":"asset","version":"1","digest":"c".repeat(64),"provides":[{"port":"out","contract":"nf.t.a@1"}],"requires":[],"availability":"available","side_effect":"read","consent_required":false});
        let pool = crate::port_router::plan_port_closure(&scat(), &[sprov("a"), extra], "nf.t.a@1", &[], false, false).unwrap();
        let d2 = diff_route_plan_staleness(&old, &pool).unwrap();
        assert_eq!(d2["stale"], false, "{:?}", d2["reasons"]);
    }
    fn sorder() -> Value {
        let mut v: Value = serde_json::from_str(include_str!("../../fixtures/schema/valid/nf-production-order/basic.json")).unwrap();
        v["inputs"][0]["contract"] = json!("nf.asset.text@1");
        v
    }
    fn sorder_plan(digest: &str) -> Value {
        let cat = ContractCatalog::from_docs(&[json!({"schema":"nf-port-contract/1","id":"nf.asset.text@1","title":"text","description":"d","value_schema":{"type":"object"},"implements":[]})]).unwrap();
        let p = json!({"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":digest.repeat(64),"provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],"availability":"available","side_effect":"read","consent_required":false});
        crate::template_ports::plan_order_closure(&cat, &[p], &sorder(), &[], false, false).unwrap()
    }
    #[test]
    fn order_plan_provider_digest_change_stales_slot_branch() {
        let d = diff_route_plan_staleness(&sorder_plan("a"), &sorder_plan("b")).unwrap();
        let issues = crate::schema::validate("nf-port-plan-stale-diff", &d);
        assert!(issues.is_empty(), "{:?}", issues);
        assert_eq!(d["stale"], true);
        assert!(d["stale_branches"].as_array().unwrap().iter().any(|x| x == "slot:brief"));
        let cp = d["changed_providers"].as_array().unwrap();
        assert!(cp.iter().any(|c| c["branch"] == "slot:brief"));
        let mut other = sorder_plan("b"); other["order_id"] = json!("po_other-0001");
        assert_eq!(diff_route_plan_staleness(&sorder_plan("a"), &other).unwrap_err().code, "NF-PSG-004");
    }
    #[test]
    fn batch_plan_provider_change_stales_matched_row_slot_branch() {
        let cat = ContractCatalog::from_docs(&[json!({"schema":"nf-port-contract/1","id":"nf.asset.text@1","title":"text","description":"d","value_schema":{"type":"object"},"implements":[]})]).unwrap();
        let batch = json!({"schema":"nf-order-batch/1","id":"ob_t-0001","rows":[{"row":1,"key":"A","status":"succeeded","order_id":"po_fixture-0001"}]});
        let mk = |digest: &str| { let p = json!({"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":digest.repeat(64),"provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],"availability":"available","side_effect":"read","consent_required":false}); crate::template_ports::plan_batch_port_closure(&cat, &[p], &batch, &[sorder()], &[], false, false).unwrap() };
        let d = diff_route_plan_staleness(&mk("a"), &mk("b")).unwrap();
        let issues = crate::schema::validate("nf-port-plan-stale-diff", &d);
        assert!(issues.is_empty(), "{:?}", issues);
        assert_eq!(d["stale"], true);
        assert!(d["stale_branches"].as_array().unwrap().iter().any(|x| x == "row:1/slot:brief"));
    }

}
