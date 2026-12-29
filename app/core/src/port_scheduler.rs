//! Pure invalidation closure over typed port-graph check results. A changed
//! node binding (provider id/version/digest or resolution status) and a changed
//! incoming data edge seed staleness; descendants reached through data edges
//! are stale transitively. No unrelated provider pool churn is propagated.

use crate::error::CoreError;
use serde_json::Value;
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
}
