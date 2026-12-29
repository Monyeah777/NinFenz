//! Typed pipeline-graph binding check. Existing nf-pipeline-graph/2 documents stay
//! legacy-compatible; nodes may opt in to provider_ref + port_contracts. All data
//! edges between annotated nodes must obey the same nominal contract rules.

use crate::canonical::{canonical_string_allow_float, digest_value};
use crate::error::CoreError;
use crate::port_contract::ContractCatalog;
use serde_json::{json, Value};
use std::collections::BTreeSet;

fn sv<'a>(v: &'a Value, k: &str) -> &'a str { v.get(k).and_then(Value::as_str).unwrap_or("") }

fn pairs(items: &Value, port_key: &str) -> BTreeSet<(String, String)> {
    items.as_array().map(|arr| arr.iter().filter_map(|p| {
        let port = p.get(port_key).and_then(Value::as_str)?;
        let c = p.get("contract").and_then(Value::as_str)?;
        Some((port.to_string(), c.to_string()))
    }).collect()).unwrap_or_default()
}

fn add_issue(issues: &mut Vec<Value>, path: &str, code: &str, message: impl AsRef<str>) {
    issues.push(json!({"path": path, "code": code, "message": message.as_ref()}));
}

/// Validate an optional typed overlay on nf-pipeline-graph/2 and bind explicit
/// provider refs from the provider pool. No provider is guessed from a node.
pub fn check_port_graph(catalog: &ContractCatalog, providers: &[Value], graph: &Value) -> Result<Value, CoreError> {
    let schema_issues = crate::schema::validate("nf-pipeline-graph-v2", graph);
    if !schema_issues.is_empty() {
        return Err(CoreError::new("NF-PGG-001").with_message(format!("invalid nf-pipeline-graph/2: {} {}", schema_issues[0].path, schema_issues[0].message)));
    }
    let nodes = graph["nodes"].as_array().cloned().unwrap_or_default();
    let edges = graph["edges"].as_array().cloned().unwrap_or_default();
    let by_id: std::collections::BTreeMap<String, Value> = nodes.iter().map(|n| (sv(n, "id").to_string(), n.clone())).collect();

    let mut sorted_providers = providers.to_vec();
    sorted_providers.sort_by_key(|p| (sv(p, "id").to_string(), sv(p, "version").to_string(), sv(p, "digest").to_string(), canonical_string_allow_float(p)));
    let providers_digest = digest_value(&Value::Array(sorted_providers.clone()))?;
    let catalog_digest = catalog.canonical_digest()?;
    let graph_digest = digest_value(graph)?;

    let mut invalid_providers: Vec<Value> = Vec::new();
    for (i, p) in sorted_providers.iter().enumerate() {
        let es = catalog.validate_provider(p);
        if !es.is_empty() { invalid_providers.push(json!({"index":i,"provider_id":sv(p,"id"),"path":es[0].path,"message":es[0].message})); }
    }

    let mut issues: Vec<Value> = Vec::new();
    let mut bindings: Vec<Value> = Vec::new();
    let mut untyped_nodes: Vec<String> = Vec::new();

    for (i, node) in nodes.iter().enumerate() {
        let nid = sv(node, "id");
        let pc = node.get("port_contracts");
        let pref = node.get("provider_ref");
        if pc.is_none() {
            untyped_nodes.push(nid.to_string());
            if pref.is_some() { add_issue(&mut issues, &format!("$.nodes[{i}].provider_ref"), "provider_ref_without_port_contracts", "provider_ref requires port_contracts for typed binding"); }
            continue;
        }
        let pc = pc.unwrap();
        let ports = &node["ports"];
        for (side, pside) in [("in", "in"), ("out", "out")] {
            let declared: BTreeSet<String> = ports.get(pside).and_then(Value::as_array).map(|a| a.iter().filter_map(Value::as_str).map(str::to_string).collect()).unwrap_or_default();
            let map = pc.get(side).and_then(Value::as_object);
            let Some(map) = map else { continue; };
            for port in &declared { if !map.contains_key(port) { add_issue(&mut issues, &format!("$.nodes[{i}].port_contracts.{side}"), "missing_port_contract", format!("port {port} has no contract")); } }
            for port in map.keys() { if !declared.contains(port) { add_issue(&mut issues, &format!("$.nodes[{i}].port_contracts.{side}.{port}"), "unknown_contract_port", "port_contracts names a port not in node.ports"); } }
        }
        let Some(pref) = pref else { add_issue(&mut issues, &format!("$.nodes[{i}].provider_ref"), "provider_ref_missing", "typed node requires provider_ref"); continue; };
        let pid = sv(pref, "id"); let pver = pref.get("version").and_then(Value::as_str); let pdg = pref.get("digest").and_then(Value::as_str);
        let hits: Vec<&Value> = sorted_providers.iter().filter(|p| sv(p, "id") == pid && pver.map(|v| sv(p, "version") == v).unwrap_or(true) && pdg.map(|d| sv(p, "digest") == d).unwrap_or(true)).collect();
        if hits.is_empty() { add_issue(&mut issues, &format!("$.nodes[{i}].provider_ref"), "provider_not_found", format!("no provider matches {pid}")); bindings.push(json!({"node":nid,"provider_id":pid,"resolved":false})); continue; }
        if hits.len() > 1 { add_issue(&mut issues, &format!("$.nodes[{i}].provider_ref"), "provider_ambiguous", format!("{pid} matches more than one provider")); bindings.push(json!({"node":nid,"provider_id":pid,"resolved":false})); continue; }
        let p = hits[0];
        let n_pairs: BTreeSet<(String,String)> = ["in","out"].iter().flat_map(|s| pc.get(*s).and_then(Value::as_object).map(|m| m.iter().filter_map(|(k,v)| v.as_str().map(|c|(k.clone(),c.to_string()))).collect::<Vec<_>>()).unwrap_or_default()).collect();
        let p_pairs: BTreeSet<(String,String)> = pairs(&p["requires"], "port").into_iter().chain(pairs(&p["provides"], "port")).collect();
        if n_pairs != p_pairs { add_issue(&mut issues, &format!("$.nodes[{i}].port_contracts"), "port_contract_mismatch", format!("node ports do not match declared provider {pid}")); }
        bindings.push(json!({"node":nid,"provider_id":sv(p,"id"),"version":sv(p,"version"),"digest":sv(p,"digest"),"resolved":true}));
    }

    let mut edge_rows: Vec<Value> = Vec::new();
    let mut untyped_edges: Vec<String> = Vec::new();
    let mut typed = untyped_nodes.is_empty();
    for (i, e) in edges.iter().enumerate() {
        if e.get("type").and_then(Value::as_str) != Some("data") { continue; }
        let eid = sv(e, "id"); let from = sv(e, "from"); let to = sv(e, "to"); let fp = sv(e, "from_port"); let tp = sv(e, "to_port");
        let (Some(fnode), Some(tnode)) = (by_id.get(from), by_id.get(to)) else { add_issue(&mut issues, &format!("$.edges[{i}]"), "edge_endpoint_missing", "edge endpoint is not a graph node"); continue; };
        let fc = fnode.pointer(&format!("/port_contracts/out/{fp}")).and_then(Value::as_str);
        let tc = tnode.pointer(&format!("/port_contracts/in/{tp}")).and_then(Value::as_str);
        let (Some(fc), Some(tc)) = (fc, tc) else { untyped_edges.push(eid.to_string()); typed = false; continue; };
        let compatible = catalog.accepts(fc, tc);
        edge_rows.push(json!({"id":eid,"from":from,"to":to,"from_port":fp,"to_port":tp,"from_contract":fc,"to_contract":tc,"compatible":compatible}));
        if !compatible { add_issue(&mut issues, &format!("$.edges[{i}]"), "contract_mismatch", format!("{} is not compatible with {}", fc, tc)); }
    }
    if !untyped_edges.is_empty() { typed = false; }

    let routable = typed && issues.is_empty() && invalid_providers.is_empty();
    let mut doc = json!({
        "schema":"nf-port-graph-check/1", "graph_id":sv(graph,"id"), "graph_digest":graph_digest,
        "typed":typed, "routable":routable, "bindings":bindings, "edges":edge_rows, "issues":issues,
        "untyped_nodes":untyped_nodes, "untyped_edges":untyped_edges, "invalid_providers":invalid_providers,
        "catalog_digest":catalog_digest, "providers_digest":providers_digest
    });
    let d = digest_value(&doc)?;
    doc["plan_digest"] = json!(d);
    Ok(doc)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::port_contract::CONTRACT_SCHEMA;
    use serde_json::json;

    fn base_graph(node1: Value, node2: Value) -> Value { json!({"schema":"nf-pipeline-graph/2","id":"g-test","version":"1.0.0","mode":"simple","nodes":[node1,node2],"edges":[{"id":"E01","from":"N01","to":"N02","from_port":"out","to_port":"in","type":"data"}],"weights":{},"params":{},"settings":{"required_stages":[]}}) }
    fn node(id: &str, provider: &str, contract_in: &str, contract_out: &str) -> Value {
        let refv = if provider.is_empty() { Value::Null } else { json!({"id":provider}) };
        let mut v = json!({"id":id,"kind":"operation","title":id,"ports":{"in":[],"out":[]},"params":{}});
        if !contract_in.is_empty() { v["ports"]["in"] = json!(["in"]); }
        if !contract_out.is_empty() { v["ports"]["out"] = json!(["out"]); }
        if !provider.is_empty() { v["provider_ref"] = refv; }
        if contract_in.is_empty() && contract_out.is_empty() { return v; }
        let mut pc = json!({"in":{},"out":{}});
        if !contract_in.is_empty() { pc["in"]["in"] = json!(contract_in); }
        if !contract_out.is_empty() { pc["out"]["out"] = json!(contract_out); }
        v["port_contracts"] = pc; v
    }
    fn cat() -> ContractCatalog { ContractCatalog::from_docs(&[json!({"schema":CONTRACT_SCHEMA,"id":"nf.t.a@1","title":"a","description":"d","value_schema":{"type":"object"},"implements":[]}),json!({"schema":CONTRACT_SCHEMA,"id":"nf.t.b@1","title":"b","description":"d","value_schema":{"type":"object"},"implements":[]})]).unwrap() }
    fn prov(id: &str, cin: Option<&str>, cout: Option<&str>) -> Value {
        let req = cin.map(|c| vec![json!({"port":"in","contract":c,"required":true,"cardinality":"one"})]).unwrap_or_default();
        let pro = cout.map(|c| vec![json!({"port":"out","contract":c,"required":true,"cardinality":"one"})]).unwrap_or_default();
        json!({"schema":"nf-port-provider/1","id":id,"kind":"core_op","version":"1","digest":"a".repeat(64),"provides":pro,"requires":req,"availability":"available","side_effect":"read","consent_required":false})
    }
    #[test]
    fn annotated_chain_binds_and_matches_contracts() {
        let g=base_graph(node("N01","p1","", "nf.t.a@1"), node("N02","p2","nf.t.a@1", "nf.t.b@1"));
        let d=check_port_graph(&cat(), &[prov("p1",None,Some("nf.t.a@1")),prov("p2",Some("nf.t.a@1"),Some("nf.t.b@1"))], &g).unwrap();
        assert_eq!(d["typed"],true); assert_eq!(d["routable"],true); assert_eq!(d["bindings"].as_array().unwrap().len(),2); assert_eq!(d["edges"][0]["compatible"],true);
    }
    #[test]
    fn contract_mismatch_and_unknown_provider_are_explained() {
        let mut g=base_graph(node("N01","p1","", "nf.t.b@1"), node("N02","p2","nf.t.a@1", "nf.t.b@1"));
        g["nodes"][0]["port_contracts"]["out"]["out"]=json!("nf.t.b@1");
        let d=check_port_graph(&cat(), &[prov("p1",None,Some("nf.t.b@1")),prov("p2",Some("nf.t.a@1"),Some("nf.t.b@1"))], &g).unwrap();
        assert_eq!(d["routable"],false);
        assert!(d["issues"].as_array().unwrap().iter().any(|x| x["code"]=="contract_mismatch"));
        let g2=base_graph(node("N01","missing","", "nf.t.a@1"), node("N02","p2","nf.t.a@1", "nf.t.b@1"));
        let d2=check_port_graph(&cat(), &[prov("p2",Some("nf.t.a@1"),Some("nf.t.b@1"))], &g2).unwrap();
        assert!(d2["issues"].as_array().unwrap().iter().any(|x| x["code"]=="provider_not_found"));
    }
    #[test]
    fn legacy_unannotated_graph_stays_typed_false_not_blocked() {
        let g=base_graph(node("N01","", "", ""), node("N02","", "", ""));
        let d=check_port_graph(&cat(), &[], &g).unwrap();
        assert_eq!(d["typed"],false); assert_eq!(d["routable"],false); assert!(d["untyped_nodes"].as_array().unwrap().len()==2);
    }
}
