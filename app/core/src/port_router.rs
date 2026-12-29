//! Deterministic port routing: hard contract/state/effect gates, explicit missing
//! reasons, no implicit semantic fallback. LLM suggestions (when added at an op
//! boundary) may only choose among the eligible candidates this module emits.

use crate::canonical::{canonical_string_allow_float, digest_value};
use crate::error::CoreError;
use crate::port_contract::ContractCatalog;
use serde_json::{json, Value};
use std::collections::BTreeSet;

pub const PORT_ROUTE_PLAN_SCHEMA: &str = "nf-port-route-plan/1";

fn sv<'a>(v: &'a Value, k: &str) -> &'a str { v.get(k).and_then(Value::as_str).unwrap_or("") }

fn err(message: impl Into<String>) -> CoreError {
    CoreError::new("NF-PTR-001").with_message(message)
}

fn provider_key(p: &Value) -> (String, String, String, String) {
    (sv(p, "id").to_string(), sv(p, "version").to_string(), sv(p, "digest").to_string(), canonical_string_allow_float(p))
}

fn avail_rank(s: &str) -> u8 { match s { "available" => 0, "degraded" => 1, _ => 2 } }
fn effect_rank(s: &str) -> u8 { match s { "read" => 0, "local_write" => 1, "external" => 2, "mixed" => 3, _ => 4 } }

struct Need { contract: String, allow_write: bool, allow_degraded: bool }
struct Cand { value: Value, provider_id: String, version: String, digest: Option<String>, exact: bool, availability: String, effect: String, eligible: bool }

/// Route a list of contract requirements against a provider pool.
/// Any invalid descriptor blocks the whole plan (fail-closed). Unavailable,
/// wrong contract, insufficient effect permission and disallowed degraded
/// providers are never chosen. This is a single requirement set, not a full
/// multi-node graph planner yet; the graph layer composes these bindings.
pub fn route_port_requirements(catalog: &ContractCatalog, providers: &[Value], requirements: &[Value]) -> Result<Value, CoreError> {
    if requirements.is_empty() { return Err(err("at least one requirement is required")); }
    let mut needs = Vec::new();
    for (i, r) in requirements.iter().enumerate() {
        if !r.is_object() { return Err(err(format!("requirements[{i}] must be an object"))); }
        let contract = sv(r, "contract");
        if contract.is_empty() { return Err(err(format!("requirements[{i}].contract is required"))); }
        if let Some(v) = r.get("allow_write") { if !v.is_boolean() { return Err(err(format!("requirements[{i}].allow_write must be boolean"))); } }
        if let Some(v) = r.get("allow_degraded") { if !v.is_boolean() { return Err(err(format!("requirements[{i}].allow_degraded must be boolean"))); } }
        needs.push(Need { contract: contract.to_string(), allow_write: r.get("allow_write").and_then(Value::as_bool).unwrap_or(false), allow_degraded: r.get("allow_degraded").and_then(Value::as_bool).unwrap_or(false) });
    }
    let catalog_digest = catalog.canonical_digest()?;
    let mut sorted_providers = providers.to_vec();
    sorted_providers.sort_by_key(provider_key);
    let providers_digest = digest_value(&Value::Array(sorted_providers.clone()))?;

    let mut invalid: Vec<Value> = Vec::new();
    let mut valid: Vec<&Value> = Vec::new();
    for (i, p) in sorted_providers.iter().enumerate() {
        let issues = catalog.validate_provider(p);
        if issues.is_empty() { valid.push(p); }
        else {
            let first = &issues[0];
            invalid.push(json!({"index": i, "provider_id": sv(p, "id"), "path": first.path, "message": first.message}));
        }
    }
    let blocked = !invalid.is_empty();
    let mut requirement_plans: Vec<Value> = Vec::new();
    let mut all_satisfied = true;

    for need in &needs {
        let known = catalog.contains(&need.contract);
        let mut cands: Vec<Cand> = Vec::new();
        if known {
            for p in &valid {
                let mut matched: Option<&str> = None;
                let mut exact = false;
                if let Some(items) = p.get("provides").and_then(Value::as_array) {
                    for item in items {
                        let provided = sv(item, "contract");
                        if catalog.accepts(provided, &need.contract) {
                            if matched.is_none() || (provided == need.contract && !exact) { matched = Some(provided); exact = provided == need.contract; }
                        }
                    }
                }
                let mut reasons: Vec<&'static str> = Vec::new();
                if matched.is_none() { reasons.push("contract_not_provided"); }
                let availability = p.get("availability").and_then(Value::as_str).unwrap_or("available").to_string();
                if availability == "unavailable" { reasons.push("provider_unavailable"); }
                if availability == "degraded" && !need.allow_degraded { reasons.push("degraded_not_allowed"); }
                let effect = p.get("side_effect").and_then(Value::as_str).unwrap_or("mixed").to_string();
                if !need.allow_write && effect != "read" { reasons.push("write_not_allowed"); }
                let eligible = reasons.is_empty();
                let value = json!({
                    "provider_id": sv(p, "id"), "kind": sv(p, "kind"), "version": sv(p, "version"),
                    "digest": p.get("digest").cloned().unwrap_or(Value::Null),
                    "eligible": eligible,
                    "matched_contract": matched,
                    "match": if matched.is_none() { Value::Null } else if exact { json!("exact") } else { json!("implements") },
                    "reasons": reasons
                });
                cands.push(Cand { value, provider_id: sv(p, "id").to_string(), version: sv(p, "version").to_string(), digest: p.get("digest").and_then(Value::as_str).map(str::to_string), exact, availability, effect, eligible });
            }
            cands.sort_by(|a, b| (a.provider_id.clone(), a.version.clone(), a.digest.clone().unwrap_or_default()).cmp(&(b.provider_id.clone(), b.version.clone(), b.digest.clone().unwrap_or_default())));
        }
        let mut eligible_idx: Vec<usize> = cands.iter().enumerate().filter(|(_, c)| c.eligible).map(|(i, _)| i).collect();
        eligible_idx.sort_by(|&a, &b| {
            let x = &cands[a]; let y = &cands[b];
            (!x.exact, avail_rank(&x.availability), effect_rank(&x.effect), x.provider_id.clone(), x.version.clone(), x.digest.clone().unwrap_or_default())
                .cmp(&(!y.exact, avail_rank(&y.availability), effect_rank(&y.effect), y.provider_id.clone(), y.version.clone(), y.digest.clone().unwrap_or_default()))
        });
        let chosen = if blocked { None } else { eligible_idx.first().map(|&i| cands[i].value.clone()) };
        let mut missing: Vec<String> = Vec::new();
        if !known { missing.push("contract_not_in_catalog".to_string()); }
        else if chosen.is_none() && !blocked {
            let mut uniq = BTreeSet::new();
            for c in &cands { if let Some(rs) = c.value.get("reasons").and_then(Value::as_array) { for r in rs { if let Some(s) = r.as_str() { uniq.insert(s.to_string()); } } } }
            if uniq.is_empty() { uniq.insert("no_eligible_provider".to_string()); }
            missing.extend(uniq);
        }
        let satisfied = chosen.is_some();
        if !satisfied { all_satisfied = false; }
        requirement_plans.push(json!({
            "contract": need.contract, "allow_write": need.allow_write, "allow_degraded": need.allow_degraded,
            "eligible_count": eligible_idx.len(), "satisfied": satisfied, "chosen": chosen,
            "candidates": cands.into_iter().map(|c| c.value).collect::<Vec<_>>(), "missing": missing
        }));
    }
    let routable = all_satisfied && !blocked;
    let mut plan = json!({
        "schema": PORT_ROUTE_PLAN_SCHEMA, "requirements": requirement_plans,
        "routable": routable, "blocked": blocked, "invalid_providers": invalid,
        "catalog_digest": catalog_digest, "providers_digest": providers_digest
    });
    let digest = digest_value(&plan)?;
    plan["plan_digest"] = json!(digest);
    Ok(plan)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::port_contract::CONTRACT_SCHEMA;
    use serde_json::json;

    fn cat(docs: &[Value]) -> ContractCatalog { ContractCatalog::from_docs(docs).unwrap() }
    fn contract(id: &str, implements: &[&str]) -> Value { json!({"schema":CONTRACT_SCHEMA,"id":id,"title":id,"description":"test","value_schema":{"type":"object"},"implements":implements}) }
    fn provider(id: &str, contract: &str, extra: Value) -> Value {
        let mut v = json!({"schema":"nf-port-provider/1","id":id,"kind":"core_op","version":"1","digest":"a".repeat(64),"provides":[{"port":"out","contract":contract}],"requires":[],"availability":"available","side_effect":"read","consent_required":false});
        for (k,val) in extra.as_object().unwrap() { v[k] = val.clone(); }
        v
    }

    #[test]
    fn deterministic_choice_and_missing_explanation() {
        let c = cat(&[contract("nf.t.a@1", &[])]);
        let ps = vec![provider("z", "nf.t.a@1", json!({})), provider("a", "nf.t.a@1", json!({}))];
        let p = route_port_requirements(&c, &ps, &[json!({"contract":"nf.t.a@1"})]).unwrap();
        assert!(crate::schema::validate("nf-port-route-plan", &p).is_empty(), "{:?}", crate::schema::validate("nf-port-route-plan", &p));
        assert_eq!(p["routable"], true);
        assert_eq!(p["requirements"][0]["chosen"]["provider_id"], "a");
        assert_eq!(p["requirements"][0]["eligible_count"], 2);
        let p2 = route_port_requirements(&c, &ps, &[json!({"contract":"nf.t.a@1"})]).unwrap();
        assert_eq!(p["plan_digest"], p2["plan_digest"]);
    }

    #[test]
    fn candidate_rejected_and_write_without_permission_are_not_chosen() {
        let c = cat(&[contract("nf.t.a@1", &[])]);
        let mut bad = provider("bad", "nf.t.a@1", json!({})); bad["availability"] = json!("unavailable");
        let write = provider("write", "nf.t.a@1", json!({"side_effect":"local_write"}));
        let p = route_port_requirements(&c, &[bad, write.clone()], &[json!({"contract":"nf.t.a@1"})]).unwrap();
        assert_eq!(p["routable"], false);
        assert_eq!(p["requirements"][0]["chosen"], Value::Null);
        assert_eq!(p["requirements"][0]["eligible_count"], 0);
        let p2 = route_port_requirements(&c, &[write], &[json!({"contract":"nf.t.a@1","allow_write":true})]).unwrap();
        assert_eq!(p2["routable"], true);
        assert_eq!(p2["requirements"][0]["chosen"]["provider_id"], "write");
    }

    #[test]
    fn invalid_provider_blocks_whole_plan_and_unknown_contract_is_missing() {
        let c = cat(&[contract("nf.t.a@1", &[])]);
        let mut bad = provider("bad", "nf.t.a@1", json!({})); bad["provides"] = json!([]);
        let p = route_port_requirements(&c, &[provider("ok", "nf.t.a@1", json!({})), bad], &[json!({"contract":"nf.t.a@1"})]).unwrap();
        assert_eq!(p["blocked"], true);
        assert_eq!(p["routable"], false);
        assert_eq!(p["requirements"][0]["chosen"], Value::Null);
        assert_eq!(p["invalid_providers"].as_array().unwrap().len(), 1);
        let p2 = route_port_requirements(&c, &[provider("ok", "nf.t.a@1", json!({}))], &[json!({"contract":"nf.t.none@1"})]).unwrap();
        assert_eq!(p2["requirements"][0]["missing"][0], "contract_not_in_catalog");
    }

    #[test]
    fn explicit_implements_is_eligible_and_exact_match_wins() {
        let c = cat(&[contract("nf.t.base@1", &[]), contract("nf.t.sub@1", &["nf.t.base@1"])]);
        let ps = vec![provider("sub", "nf.t.sub@1", json!({})), provider("base", "nf.t.base@1", json!({}))];
        let p = route_port_requirements(&c, &ps, &[json!({"contract":"nf.t.base@1"})]).unwrap();
        assert_eq!(p["requirements"][0]["chosen"]["provider_id"], "base");
        assert_eq!(p["requirements"][0]["eligible_count"], 2);
        assert_eq!(p["requirements"][0]["candidates"][1]["match"], "implements");
    }
}
