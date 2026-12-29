//! nf-asset/2: the one asset record vocabulary and its pure lifecycle rules.
//!
//! The ledger owns persistence and user confirmation. This module owns the
//! deterministic parts: validation, eligibility, review transitions and the
//! provider-descriptor projection consumed by the port router.

use crate::error::CoreError;
use crate::schema::{validate, validate_auto, SchemaIssue};
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;

pub const ASSET_V2_SCHEMA: &str = "nf-asset/2";

fn issue(path: &str, message: impl Into<String>) -> SchemaIssue {
    SchemaIssue { path: path.to_string(), message: message.into() }
}

fn bad(message: impl Into<String>) -> CoreError {
    CoreError::new("NF-ASL-001").with_message(message)
}

/// nf-asset/2 structural + lifecycle invariants. Contract-catalog existence is
/// checked separately by the router/provider layer.
pub fn validate_asset(doc: &Value) -> Vec<SchemaIssue> {
    let mut out = validate("nf-asset-v2", doc);
    if !out.is_empty() { return out; }
    let status = doc.get("status").and_then(Value::as_str).unwrap_or("");
    if matches!(status, "accepted" | "canonical" | "rejected") {
        match doc.get("review") {
            Some(r) if r.get("reviewed_by").and_then(Value::as_str).map(|s| !s.trim().is_empty()).unwrap_or(false) => {},
            _ => out.push(issue("$.review", "accepted/canonical/rejected assets require a review record")),
        }
    }
    if matches!(status, "accepted" | "canonical") {
        if doc.pointer("/review/decision").and_then(Value::as_str) != Some("accept") {
            out.push(issue("$.review.decision", "accepted/canonical assets require decision=accept"));
        }
    }
    if status == "rejected" {
        if doc.pointer("/review/decision").and_then(Value::as_str) != Some("reject") {
            out.push(issue("$.review.decision", "rejected assets require decision=reject"));
        }
    }
    if let Some(items) = doc.pointer("/interfaces/provides").and_then(Value::as_array) {
        let mut seen = BTreeSet::new();
        for (i, item) in items.iter().enumerate() {
            let port = item.get("port").and_then(Value::as_str).unwrap_or("");
            if !seen.insert(port) { out.push(issue(&format!("$.interfaces.provides[{i}].port"), "duplicate provided port")); }
        }
    }
    out
}

/// Only accepted/canonical, non-stale assets can enter the port router.
pub fn is_route_eligible(doc: &Value) -> bool {
    if !validate_asset(doc).is_empty() { return false; }
    let status = doc.get("status").and_then(Value::as_str).unwrap_or("");
    let stale = doc.pointer("/freshness/state").and_then(Value::as_str) == Some("stale");
    matches!(status, "accepted" | "canonical") && !stale
}

/// Project a route-eligible nf-asset/2 record into the shared provider descriptor.
/// Candidate/rejected/deprecated/stale assets produce no descriptor.
pub fn provider_descriptor(doc: &Value) -> Option<Value> {
    if !is_route_eligible(doc) { return None; }
    let id = doc.get("id").and_then(Value::as_str)?;
    let revision = doc.get("revision").and_then(Value::as_u64)?;
    let digest = doc.get("digest").and_then(Value::as_str)?;
    let name = doc.get("name").and_then(Value::as_str).unwrap_or(id);
    Some(json!({
        "schema": "nf-port-provider/1",
        "id": format!("asset:{id}"),
        "kind": "asset",
        "version": revision.to_string(),
        "digest": digest,
        "description": name,
        "provides": doc.pointer("/interfaces/provides").cloned().unwrap_or_else(|| json!([])),
        "requires": doc.pointer("/interfaces/requires").cloned().unwrap_or_else(|| json!([])),
        "availability": "available",
        "side_effect": "read",
        "consent_required": false
    }))
}

/// Candidate -> accepted or rejected. Only explicit review can move an asset.
/// Returns a new record; persistence and confirmation are the ledger op boundary.
pub fn review_asset(doc: &Value, decision: &str, reviewer: &str, at: &str, note: &str) -> Result<Value, CoreError> {
    if !validate_asset(doc).is_empty() { return Err(bad("invalid nf-asset/2 before review")); }
    if doc.get("status").and_then(Value::as_str) != Some("candidate") {
        return Err(bad("only candidate assets can be reviewed"));
    }
    if !matches!(decision, "accept" | "reject") { return Err(bad("review decision must be accept or reject")); }
    if reviewer.trim().is_empty() || at.trim().is_empty() { return Err(bad("reviewer and reviewed_at are required")); }
    let mut out = doc.clone();
    out["status"] = json!(if decision == "accept" { "accepted" } else { "rejected" });
    out["review"] = json!({"decision": decision, "reviewed_by": reviewer, "reviewed_at": at, "note": note});
    out["updated_at"] = json!(at);
    let issues = validate_asset(&out);
    if !issues.is_empty() { return Err(bad(format!("review result violates nf-asset/2: {} {}", issues[0].path, issues[0].message))); }
    Ok(out)
}

/// Legacy nf-asset/1 -> one candidate nf-asset/2. Never promoted automatically.
/// Legacy had no semantic contract; the only interface is an explicit opaque one.
pub fn legacy_v1_to_candidate(doc: &Value, at: &str) -> Result<Value, CoreError> {
    let old_issues = validate("nf-asset", doc);
    if !old_issues.is_empty() { return Err(bad("input is not a valid nf-asset/1 document")); }
    let kind = doc.get("kind").and_then(Value::as_str).unwrap_or("text");
    let digest = doc.get("digest").and_then(Value::as_str).unwrap_or("");
    let created = doc.get("created_at").and_then(Value::as_str).unwrap_or(at);
    let mut out = Map::new();
    out.insert("schema".into(), json!(ASSET_V2_SCHEMA));
    for k in ["id", "kind", "name", "digest", "size", "mime", "tags", "license", "source", "created_at"] {
        if let Some(v) = doc.get(k) { out.insert(k.to_string(), v.clone()); }
    }
    out.insert("revision".into(), json!(1));
    out.insert("status".into(), json!("candidate"));
    out.insert("interfaces".into(), json!({
        "provides": [{"port": "legacy", "contract": format!("nf.asset.legacy.{kind}@1")}],
        "requires": []
    }));
    let mut prov = Map::new();
    prov.insert("source_digest".into(), json!(digest));
    prov.insert("captured_at".into(), json!(created));
    prov.insert("extractor".into(), json!("legacy-v1-adapter"));
    if let Some(d) = doc.get("derived_from") { prov.insert("derived_from".into(), d.clone()); }
    out.insert("provenance".into(), Value::Object(prov));
    out.entry("updated_at").or_insert_with(|| json!(at));
    let result = Value::Object(out);
    let issues = validate_asset(&result);
    if !issues.is_empty() { return Err(bad(format!("legacy conversion invalid: {} {}", issues[0].path, issues[0].message))); }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    fn digest(ch: char) -> String { ch.to_string().repeat(64) }
    fn asset(status: &str) -> Value {
        let mut v = json!({
            "schema": ASSET_V2_SCHEMA, "id": "a_test-1", "kind": "structured", "name": "Test card",
            "digest": digest('a'), "size": 1, "revision": 1, "status": status,
            "interfaces": {"provides": [{"port":"out","contract":"nf.test.card@1"}], "requires": []},
            "provenance": {"source_digest": digest('b'), "captured_at": "2026-01-01T00:00:00Z"}
        });
        if status != "candidate" { v["review"] = json!({"decision": if status == "rejected" {"reject"} else {"accept"}, "reviewed_by": "user", "reviewed_at": "2026-01-01T00:00:00Z", "note": ""}); }
        v
    }

    #[test]
    fn candidate_is_valid_but_not_route_eligible() {
        let a = asset("candidate");
        assert!(validate_asset(&a).is_empty());
        assert!(!is_route_eligible(&a));
        assert!(provider_descriptor(&a).is_none());
    }

    #[test]
    fn accepted_requires_review_and_maps_to_provider_descriptor() {
        let a = asset("accepted");
        assert!(validate_asset(&a).is_empty());
        assert!(is_route_eligible(&a));
        let d = provider_descriptor(&a).unwrap();
        assert_eq!(d["schema"], "nf-port-provider/1");
        assert_eq!(d["kind"], "asset");
        assert_eq!(d["provides"][0]["contract"], "nf.test.card@1");
        let mut bad = a.clone(); bad.as_object_mut().unwrap().remove("review");
        assert!(!validate_asset(&bad).is_empty());
    }

    #[test]
    fn only_explicit_review_moves_candidate_state() {
        let c = asset("candidate");
        let accepted = review_asset(&c, "accept", "user", "2026-01-02T00:00:00Z", "checked").unwrap();
        assert_eq!(accepted["status"], "accepted");
        assert!(review_asset(&accepted, "reject", "user", "2026-01-02T00:00:00Z", "").is_err());
        let rejected = review_asset(&c, "reject", "user", "2026-01-02T00:00:00Z", "bad").unwrap();
        assert_eq!(rejected["status"], "rejected");
        assert!(!is_route_eligible(&rejected));
    }

    #[test]
    fn stale_accepted_asset_is_not_routed() {
        let mut a = asset("accepted"); a["freshness"] = json!({"state":"stale"});
        assert!(validate_asset(&a).is_empty());
        assert!(!is_route_eligible(&a));
    }

    #[test]
    fn legacy_v1_becomes_candidate_with_opaque_port() {
        let v1 = json!({"schema":"nf-asset/1","id":"a_legacy-1","kind":"text","name":"Legacy",
            "digest":digest('c'),"size":42,"created_at":"2026-01-01T00:00:00Z",
            "source":{"kind":"import","ref":"x.md","name":"Legacy"}});
        let v2 = legacy_v1_to_candidate(&v1, "2026-02-01T00:00:00Z").unwrap();
        assert_eq!(v2["schema"], "nf-asset/2");
        assert_eq!(v2["status"], "candidate");
        assert_eq!(v2["interfaces"]["provides"][0]["contract"], "nf.asset.legacy.text@1");
        assert!(!is_route_eligible(&v2));
    }
}
