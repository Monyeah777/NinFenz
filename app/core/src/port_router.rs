//! Deterministic port routing: hard contract/state/effect gates, explicit missing
//! reasons, no implicit semantic fallback. LLM suggestions (when added at an op
//! boundary) may only choose among the eligible candidates this module emits.

use crate::canonical::{canonical_string_allow_float, digest_value};
use crate::error::CoreError;
use crate::port_contract::ContractCatalog;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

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

struct Need { contract: String, allow_write: bool, allow_degraded: bool, available: Vec<String> }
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
        let mut available = match r.get("available") { None => Vec::new(), Some(Value::Array(a)) if a.iter().all(Value::is_string) => a.iter().filter_map(Value::as_str).map(str::to_string).collect(), _ => return Err(err(format!("requirements[{i}].available must be an array of contract ids"))) };
        available.sort(); available.dedup();
        needs.push(Need { contract: contract.to_string(), allow_write: r.get("allow_write").and_then(Value::as_bool).unwrap_or(false), allow_degraded: r.get("allow_degraded").and_then(Value::as_bool).unwrap_or(false), available });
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
                let unresolved = p.get("requires").and_then(Value::as_array).map(|items| items.iter().any(|i| {
                    if i.get("required").and_then(Value::as_bool) == Some(false) { return false; }
                    let req = sv(i, "contract");
                    !need.available.iter().any(|seed| catalog.accepts(seed, req))
                })).unwrap_or(false);
                if unresolved { reasons.push("requires_unresolved"); }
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
            let matched: Vec<&Cand> = cands.iter().filter(|c| c.value.get("matched_contract").map(|v| !v.is_null()).unwrap_or(false)).collect();
            if matched.is_empty() { uniq.insert("contract_not_provided".to_string()); }
            else { for c in matched { if let Some(rs) = c.value.get("reasons").and_then(Value::as_array) { for r in rs { if let Some(s) = r.as_str() { uniq.insert(s.to_string()); } } } } }
            if uniq.is_empty() { uniq.insert("no_eligible_provider".to_string()); }
            missing.extend(uniq);
        }
        let satisfied = chosen.is_some();
        if !satisfied { all_satisfied = false; }
        requirement_plans.push(json!({
            "contract": need.contract, "allow_write": need.allow_write, "allow_degraded": need.allow_degraded, "available": need.available,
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

/// Apply a model/user selection proposal only by choosing among already-eligible
/// candidates in a valid plan. The proposal can never change contracts,
/// availability, effect permission or introduce a provider outside candidates.
pub fn apply_port_choices(plan: &Value, choices: &[Value]) -> Result<Value, CoreError> {
    let issues = crate::schema::validate("nf-port-route-plan", plan);
    if !issues.is_empty() { return Err(err(format!("invalid route plan: {} {}", issues[0].path, issues[0].message))); }
    if plan.get("blocked").and_then(Value::as_bool) == Some(true) { return Err(CoreError::new("NF-PTR-002").with_message("blocked route plan cannot accept a selection proposal")); }
    if choices.is_empty() { return Err(CoreError::new("NF-PTR-003").with_message("selection proposal is empty")); }
    let base_digest = sv(plan, "plan_digest").to_string();
    let mut out = plan.clone();
    let mut overridden = Vec::new();
    for (i, choice) in choices.iter().enumerate() {
        let contract = sv(choice, "contract");
        let pid = sv(choice, "provider_id");
        let version = sv(choice, "version");
        if contract.is_empty() || pid.is_empty() || version.is_empty() { return Err(CoreError::new("NF-PTR-003").with_message(format!("choices[{i}] requires contract/provider_id/version"))); }
        let reqs = out.get_mut("requirements").and_then(Value::as_array_mut).ok_or_else(|| err("route plan has no requirements"))?;
        let req = reqs.iter_mut().find(|r| sv(r, "contract") == contract).ok_or_else(|| CoreError::new("NF-PTR-004").with_message(format!("proposal contract not in plan: {contract}")))?;
        let candidates = req.get("candidates").and_then(Value::as_array).ok_or_else(|| err("route requirement has no candidates"))?;
        let wanted_digest = choice.get("digest").cloned().unwrap_or(Value::Null);
        let picked = candidates.iter().find(|c| sv(c, "provider_id") == pid && sv(c, "version") == version && c.get("digest").cloned().unwrap_or(Value::Null) == wanted_digest);
        let picked = picked.ok_or_else(|| CoreError::new("NF-PTR-005").with_message(format!("proposal provider is not a plan candidate: {pid}@{version}")))?;
        if picked.get("eligible").and_then(Value::as_bool) != Some(true) {
            return Err(CoreError::new("NF-PTR-006").with_message(format!("proposal provider is not eligible: {pid}@{version}")));
        }
        req["chosen"] = picked.clone();
        req["satisfied"] = Value::Bool(true);
        if !overridden.contains(&contract.to_string()) { overridden.push(contract.to_string()); }
    }
    out["selection"] = json!({"source":"llm","base_plan_digest":base_digest,"overridden":overridden});
    let routable = out.get("requirements").and_then(Value::as_array).map(|rs| rs.iter().all(|r| r.get("chosen").map(|v| !v.is_null()).unwrap_or(false))).unwrap_or(false) && out.get("blocked").and_then(Value::as_bool) != Some(true);
    out["routable"] = Value::Bool(routable);
    out.as_object_mut().unwrap().remove("plan_digest");
    let digest = digest_value(&out)?;
    out["plan_digest"] = json!(digest);
    let post = crate::schema::validate("nf-port-route-plan", &out);
    if !post.is_empty() { return Err(err(format!("selection produced invalid plan: {} {}", post[0].path, post[0].message))); }
    Ok(out)
}

/// Multi-step forward-chaining closure planner. Providers are monotone rules:
/// when every required input contract is satisfied by a seed or an already
/// applied provider, their provided contracts become reachable. The first
/// deterministic proof for a goal is pruned to only the steps it used.
/// Cycles without any initial seed simply add nothing and stay unreachable.
pub fn plan_port_closure(catalog: &ContractCatalog, providers: &[Value], goal: &str, seeds: &[String], allow_write: bool, allow_degraded: bool) -> Result<Value, CoreError> {
    if goal.is_empty() { return Err(err("goal contract is required")); }
    let catalog_digest = catalog.canonical_digest()?;
    let mut sorted = providers.to_vec();
    sorted.sort_by_key(provider_key);
    let providers_digest = digest_value(&Value::Array(sorted.clone()))?;
    let mut invalid = Vec::new();
    for (i, p) in sorted.iter().enumerate() {
        let es = catalog.validate_provider(p);
        if !es.is_empty() { invalid.push(json!({"index":i,"provider_id":sv(p,"id"),"path":es[0].path,"message":es[0].message})); }
    }
    let blocked = !invalid.is_empty();
    #[derive(Clone, Debug)] enum Origin { Seed, Step(usize) }
    struct StepRec { provider: Value, deps: Vec<(String, String, Origin)>, outs: Vec<String> }
    let mut origins: BTreeMap<String, Origin> = BTreeMap::new();
    for seed in seeds { origins.insert(seed.clone(), Origin::Seed); }
    fn find_source(catalog: &ContractCatalog, origins: &BTreeMap<String, Origin>, required: &str) -> Option<(String, Origin)> {
        let mut hits: Vec<(&String, &Origin)> = origins.iter().filter(|(c, _)| catalog.accepts(c, required)).collect();
        hits.sort_by(|a, b| (!(a.0 == required), format!("{:?}", a.1), a.0).cmp(&(!(b.0 == required), format!("{:?}", b.1), b.0)));
        hits.first().map(|(c, o)| ((*c).clone(), (*o).clone()))
    }
    let mut steps: Vec<StepRec> = Vec::new();
    if !blocked {
        loop {
            let mut grew = false;
            for p in &sorted {
                let avail = p.get("availability").and_then(Value::as_str).unwrap_or("available");
                if avail == "unavailable" || (avail == "degraded" && !allow_degraded) { continue; }
                let effect = p.get("side_effect").and_then(Value::as_str).unwrap_or("mixed");
                if effect != "read" && !allow_write { continue; }
                let mut deps: Vec<(String, String, Origin)> = Vec::new();
                let mut ready = true;
                if let Some(reqs) = p.get("requires").and_then(Value::as_array) {
                    for r in reqs {
                        if r.get("required").and_then(Value::as_bool) == Some(false) { continue; }
                        let needed = sv(r, "contract");
                        match find_source(catalog, &origins, needed) {
                            Some((found, origin)) => deps.push((needed.to_string(), found, origin)),
                            None => { ready = false; break; }
                        }
                    }
                }
                if !ready { continue; }
                let mut new_outs = Vec::new();
                for item in p.get("provides").and_then(Value::as_array).into_iter().flatten() {
                    let c = sv(item, "contract").to_string();
                    if c.is_empty() || origins.contains_key(&c) { continue; }
                    new_outs.push(c);
                }
                if new_outs.is_empty() { continue; }
                let si = steps.len();
                for c in &new_outs { origins.insert(c.clone(), Origin::Step(si)); }
                steps.push(StepRec { provider: p.clone(), deps, outs: new_outs });
                grew = true;
            }
            if !grew { break; }
        }
    }
    let goal_hit = if blocked { None } else { find_source(catalog, &origins, goal) };
    let mut used = BTreeSet::new();
    fn collect(i: usize, steps: &[StepRec], used: &mut BTreeSet<usize>, order: &mut Vec<usize>) {
        if !used.insert(i) { return; }
        for (_, _, origin) in &steps[i].deps { if let Origin::Step(j) = origin { collect(*j, steps, used, order); } }
        order.push(i);
    }
    let mut order = Vec::new();
    if let Some((_, Origin::Step(i))) = goal_hit { collect(i, &steps, &mut used, &mut order); }
    let mut out_steps = Vec::new();
    let mut step_ids: BTreeMap<usize, String> = BTreeMap::new();
    for (n, i) in order.iter().enumerate() { step_ids.insert(*i, format!("S{}", n + 1)); }
    for (n, i) in order.iter().enumerate() {
        let st = &steps[*i];
        let deps: Vec<Value> = st.deps.iter().map(|(need, found, origin)| {
            let by = match origin { Origin::Seed => "seed".to_string(), Origin::Step(j) => step_ids.get(j).cloned().unwrap_or_else(|| format!("S{}", j + 1)) };
            json!({"contract":need,"satisfied_by":by,"via":found})
        }).collect();
        let outs: Vec<Value> = st.outs.iter().map(|c| json!(c)).collect();
        out_steps.push(json!({"step":format!("S{}",n+1),"provider_id":sv(&st.provider,"id"),"kind":sv(&st.provider,"kind"),"version":sv(&st.provider,"version"),"digest":st.provider.get("digest").cloned().unwrap_or(Value::Null),"requires":deps,"provides":outs}));
    }
    let reachable = goal_hit.is_some();
    let mut missing: Vec<String> = Vec::new();
    if !reachable && !blocked {
        let offered = sorted.iter().any(|p| p.get("provides").and_then(Value::as_array).into_iter().flatten().any(|x| catalog.accepts(sv(x,"contract"), goal)));
        if !offered { missing.push("goal_not_provided".to_string()); }
        let mut uniq = BTreeSet::new();
        for p in &sorted {
            if !p.get("provides").and_then(Value::as_array).into_iter().flatten().any(|x| catalog.accepts(sv(x,"contract"), goal)) { continue; }
            for r in p.get("requires").and_then(Value::as_array).into_iter().flatten() {
                if r.get("required").and_then(Value::as_bool) == Some(false) { continue; }
                let c=sv(r,"contract"); if find_source(catalog,&origins,c).is_none() { uniq.insert(c.to_string()); }
            }
        }
        missing.extend(uniq);
        if missing.is_empty() { missing.push("goal_unreachable".to_string()); }
    }
    let mut doc = json!({"schema":"nf-port-closure-plan/1","goal":goal,"seeds":seeds,"allow_write":allow_write,"allow_degraded":allow_degraded,"reachable":reachable,"blocked":blocked,"steps":out_steps,"missing":missing,"invalid_providers":invalid,"catalog_digest":catalog_digest,"providers_digest":providers_digest});
    let d=digest_value(&doc)?; doc["plan_digest"]=json!(d); Ok(doc)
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

    #[test]
    fn model_choice_can_only_choose_an_eligible_candidate_in_plan() {
        let c = cat(&[contract("nf.t.a@1", &[])]);
        let ps = vec![provider("a", "nf.t.a@1", json!({})), provider("z", "nf.t.a@1", json!({}))];
        let base = route_port_requirements(&c, &ps, &[json!({"contract":"nf.t.a@1"})]).unwrap();
        assert_eq!(base["requirements"][0]["chosen"]["provider_id"], "a");
        let chosen = apply_port_choices(&base, &[json!({"contract":"nf.t.a@1","provider_id":"z","version":"1","digest":"a".repeat(64)})]).unwrap();
        assert_eq!(chosen["requirements"][0]["chosen"]["provider_id"], "z");
        assert_eq!(chosen["selection"]["source"], "llm");
        assert_eq!(chosen["selection"]["base_plan_digest"], base["plan_digest"]);
        assert_ne!(chosen["plan_digest"], base["plan_digest"]);
        assert!(crate::schema::validate("nf-port-route-plan", &chosen).is_empty());
        let mut bad = provider("backdoor", "nf.t.a@1", json!({})); bad["side_effect"] = json!("local_write");
        let p = route_port_requirements(&c, &[provider("ok", "nf.t.a@1", json!({})), bad], &[json!({"contract":"nf.t.a@1"})]).unwrap();
        assert!(apply_port_choices(&p, &[json!({"contract":"nf.t.a@1","provider_id":"backdoor","version":"1","digest":"a".repeat(64)})]).is_err());
    }
    #[test]
    fn explicit_available_seeds_satisfy_provider_requires() {
        let c = cat(&[contract("nf.t.in@1", &[]), contract("nf.t.out@1", &[])]);
        let p = provider("op", "nf.t.out@1", json!({"requires":[{"port":"in","contract":"nf.t.in@1","required":true}]}));
        let denied = route_port_requirements(&c, &[p.clone()], &[json!({"contract":"nf.t.out@1"})]).unwrap();
        assert_eq!(denied["routable"], false);
        assert!(denied["requirements"][0]["missing"].as_array().unwrap().iter().any(|r| r == "requires_unresolved"));
        let ok = route_port_requirements(&c, &[p], &[json!({"contract":"nf.t.out@1","available":["nf.t.in@1"]})]).unwrap();
        assert_eq!(ok["routable"], true);
        assert_eq!(ok["requirements"][0]["chosen"]["provider_id"], "op");
    }
    fn cp(id: &str, req: &str, out: &str, extra: Value) -> Value {
        let mut v = json!({"schema":"nf-port-provider/1","id":id,"kind":"plugin","version":"1","digest":"b".repeat(64),"requires": if req.is_empty() { json!([]) } else { json!([{"port":"in","contract":req,"required":true}]) },"provides":[{"port":"out","contract":out}],"availability":"available","side_effect":"read","consent_required":false});
        for (k,val) in extra.as_object().unwrap() { v[k]=val.clone(); }
        v
    }
    #[test]
    fn closure_planner_builds_and_prunes_transitive_chain() {
        let c = cat(&[contract("nf.t.a@1", &[]), contract("nf.t.b@1", &[]), contract("nf.t.c@1", &[])]);
        let ps = vec![cp("p1","","nf.t.a@1",json!({})), cp("p2","nf.t.a@1","nf.t.b@1",json!({})), cp("p3","nf.t.b@1","nf.t.c@1",json!({}))];
        let p = plan_port_closure(&c,&ps,"nf.t.c@1",&[],false,false).unwrap();
        assert_eq!(p["reachable"], true);
        assert!(crate::schema::validate("nf-port-closure-plan", &p).is_empty(), "{:?}", crate::schema::validate("nf-port-closure-plan", &p));
        let ids: Vec<_> = p["steps"].as_array().unwrap().iter().map(|s| s["provider_id"].as_str().unwrap()).collect();
        assert_eq!(ids, vec!["p1","p2","p3"]);
        let seeded = plan_port_closure(&c,&ps,"nf.t.c@1",&["nf.t.a@1".to_string()],false,false).unwrap();
        let ids2: Vec<_> = seeded["steps"].as_array().unwrap().iter().map(|s| s["provider_id"].as_str().unwrap()).collect();
        assert_eq!(ids2, vec!["p2","p3"]);
        let again = plan_port_closure(&c,&ps,"nf.t.c@1",&[],false,false).unwrap();
        assert_eq!(p["plan_digest"], again["plan_digest"]);
    }
    #[test]
    fn closure_planner_reports_missing_dependency_and_write_gate() {
        let c = cat(&[contract("nf.t.b@1", &[]), contract("nf.t.c@1", &[])]);
        let p = plan_port_closure(&c,&[cp("p3","nf.t.b@1","nf.t.c@1",json!({}))],"nf.t.c@1",&[],false,false).unwrap();
        assert_eq!(p["reachable"], false);
        assert!(p["missing"].as_array().unwrap().iter().any(|x| x == "nf.t.b@1"));
        let w = cp("w","","nf.t.c@1",json!({"side_effect":"local_write"}));
        assert_eq!(plan_port_closure(&c,&[w.clone()],"nf.t.c@1",&[],false,false).unwrap()["reachable"], false);
        assert_eq!(plan_port_closure(&c,&[w],"nf.t.c@1",&[],true,false).unwrap()["reachable"], true);
    }

    #[test]
    fn module_semantic_blocks_are_reachable_from_their_declared_request_contract() {
        let module: Value = serde_json::from_str(include_str!("../../fixtures/schema/valid/nf-module/minimal.json")).unwrap();
        let bundle = crate::port_contract::module_port_bundle(&module).unwrap();
        let catalog = ContractCatalog::from_docs(bundle["contracts"].as_array().unwrap()).unwrap();
        let p = plan_port_closure(&catalog, &[bundle["provider"].clone()], "nf.block.section@1", &["nf.module.mod-brief.request@1".to_string()], false, false).unwrap();
        assert_eq!(p["reachable"], true);
        assert_eq!(p["steps"][0]["provider_id"], "module:mod-brief@1.0.0");
    }
}
