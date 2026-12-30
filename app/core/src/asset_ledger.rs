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

/// accepted -> canonical. Only an explicit promotion makes an asset canonical.
pub fn promote_asset(doc: &Value, reviewer: &str, at: &str, note: &str) -> Result<Value, CoreError> {
    if !validate_asset(doc).is_empty() { return Err(bad("invalid nf-asset/2 before promotion")); }
    if doc.get("status").and_then(Value::as_str) != Some("accepted") {
        return Err(bad("only accepted assets can be promoted to canonical"));
    }
    if reviewer.trim().is_empty() || at.trim().is_empty() { return Err(bad("reviewer and promoted_at are required")); }
    let mut out = doc.clone();
    out["status"] = json!("canonical");
    out["review"] = json!({"decision": "accept", "reviewed_by": reviewer, "reviewed_at": at, "note": if note.is_empty() { "promoted to canonical" } else { note }});
    out["updated_at"] = json!(at);
    let issues = validate_asset(&out);
    if !issues.is_empty() { return Err(bad(format!("promotion result violates nf-asset/2: {} {}", issues[0].path, issues[0].message))); }
    Ok(out)
}

/// accepted|canonical -> deprecated. Deprecated assets are never route eligible.
pub fn deprecate_asset(doc: &Value, reviewer: &str, at: &str, note: &str) -> Result<Value, CoreError> {
    deprecate_asset_to(doc, reviewer, at, note, None)
}

/// Same as deprecate_asset, optionally recording which asset replaces this one.
pub fn deprecate_asset_to(doc: &Value, reviewer: &str, at: &str, note: &str, replaced_by: Option<&Value>) -> Result<Value, CoreError> {
    if !validate_asset(doc).is_empty() { return Err(bad("invalid nf-asset/2 before deprecation")); }
    if !matches!(doc.get("status").and_then(Value::as_str), Some("accepted") | Some("canonical")) {
        return Err(bad("only accepted or canonical assets can be deprecated"));
    }
    if reviewer.trim().is_empty() || at.trim().is_empty() { return Err(bad("reviewer and deprecated_at are required")); }
    let mut out = doc.clone();
    out["status"] = json!("deprecated");
    out["review"] = json!({"decision": "accept", "reviewed_by": reviewer, "reviewed_at": at, "note": if note.is_empty() { "deprecated" } else { note }});
    if let Some(replacement) = replaced_by {
        let rid = replacement.get("id").and_then(Value::as_str).unwrap_or("");
        if rid.is_empty() { return Err(bad("replaced_by.id is required")); }
        if rid == doc.get("id").and_then(Value::as_str).unwrap_or("") { return Err(bad("asset cannot be replaced by itself")); }
        out["replaced_by"] = replacement.clone();
    }
    out["updated_at"] = json!(at);
    let issues = validate_asset(&out);
    if !issues.is_empty() { return Err(bad(format!("deprecation result violates nf-asset/2: {} {}", issues[0].path, issues[0].message))); }
    Ok(out)
}

/// accepted|canonical -> stale. A stale asset stays in the ledger but is not
/// route eligible until explicitly refreshed.
pub fn mark_asset_stale(doc: &Value, reviewer: &str, at: &str, reason: &str) -> Result<Value, CoreError> {
    if !validate_asset(doc).is_empty() { return Err(bad("invalid nf-asset/2 before marking stale")); }
    if !matches!(doc.get("status").and_then(Value::as_str), Some("accepted") | Some("canonical")) {
        return Err(bad("only accepted or canonical assets can be marked stale"));
    }
    if reviewer.trim().is_empty() || at.trim().is_empty() || reason.trim().is_empty() {
        return Err(bad("reviewer, checked_at and reason are required"));
    }
    let mut out = doc.clone();
    out["freshness"] = json!({"state": "stale", "checked_at": at, "reason": reason, "checked_by": reviewer});
    out["updated_at"] = json!(at);
    let issues = validate_asset(&out);
    if !issues.is_empty() { return Err(bad(format!("stale marking violates nf-asset/2: {} {}", issues[0].path, issues[0].message))); }
    Ok(out)
}

/// stale -> fresh. Only a stale accepted/canonical asset can be refreshed.
pub fn refresh_asset(doc: &Value, reviewer: &str, at: &str, note: &str) -> Result<Value, CoreError> {
    if !validate_asset(doc).is_empty() { return Err(bad("invalid nf-asset/2 before refresh")); }
    if !matches!(doc.get("status").and_then(Value::as_str), Some("accepted") | Some("canonical")) {
        return Err(bad("only accepted or canonical assets can be refreshed"));
    }
    if doc.pointer("/freshness/state").and_then(Value::as_str) != Some("stale") {
        return Err(bad("only stale assets can be refreshed"));
    }
    if reviewer.trim().is_empty() || at.trim().is_empty() { return Err(bad("reviewer and checked_at are required")); }
    let mut fresh = json!({"state": "fresh", "checked_at": at, "checked_by": reviewer});
    if !note.is_empty() { fresh["reason"] = json!(note); }
    let mut out = doc.clone();
    out["freshness"] = fresh;
    out["updated_at"] = json!(at);
    let issues = validate_asset(&out);
    if !issues.is_empty() { return Err(bad(format!("refresh violates nf-asset/2: {} {}", issues[0].path, issues[0].message))); }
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

/// Legacy nf-iade-asset/1 (signed publish envelope) -> a *candidate* nf-asset/2.
/// The signed envelope is preserved in provenance rather than treated as a second truth.
pub fn legacy_iade_manifest_to_candidate(manifest: &Value, content_len: u64, at: &str) -> Result<Value, CoreError> {
    let old_issues = validate("nf-iade-asset", manifest);
    if !old_issues.is_empty() { return Err(bad("input is not a valid nf-iade-asset/1 manifest")); }
    let old_id = manifest.get("id").and_then(Value::as_str).unwrap_or("");
    let digest = manifest.get("digest").and_then(Value::as_str).unwrap_or("");
    let title = manifest.get("title").and_then(Value::as_str).unwrap_or(old_id);
    let old_kind = manifest.get("kind").and_then(Value::as_str).unwrap_or("report");
    let hash = crate::canonical::sha256_hex(format!("nf-iade-asset:{old_id}").as_bytes());
    let id = format!("a_iade-{}", &hash[..12]);
    let signed_at = manifest.get("signed_at").and_then(Value::as_str).unwrap_or(at);
    let mut out = Map::new();
    out.insert("schema".into(), json!(ASSET_V2_SCHEMA));
    out.insert("id".into(), json!(id));
    out.insert("kind".into(), json!("structured"));
    out.insert("name".into(), json!(title));
    out.insert("digest".into(), json!(digest));
    out.insert("size".into(), json!(content_len));
    out.insert("revision".into(), json!(1));
    out.insert("status".into(), json!("candidate"));
    out.insert("license".into(), manifest.get("license").cloned().unwrap_or_else(|| json!("unknown")));
    out.insert("source".into(), json!({"kind":"capture","ref":format!("iade-asset:{old_id}"),"name":title}));
    out.insert("interfaces".into(), json!({
        "provides": [{"port":"legacy", "contract":format!("nf.asset.legacy.iade-{old_kind}@1")}],
        "requires": []
    }));
    out.insert("provenance".into(), json!({
        "source_digest": digest,
        "source_anchor": old_id,
        "extractor": "iade-asset-v1-adapter",
        "captured_at": signed_at,
        "derived_from": {
            "legacy_schema": "nf-iade-asset/1",
            "legacy_id": old_id,
            "legacy_version": manifest.get("version").cloned().unwrap_or(Value::Null),
            "legacy_kind": old_kind,
            "source_ids": manifest.get("source_ids").cloned().unwrap_or_else(|| json!([])),
            "license_status": manifest.get("license_status").cloned().unwrap_or(Value::Null)
        }
    }));
    out.insert("created_at".into(), json!(signed_at));
    out.insert("updated_at".into(), json!(at));
    let result = Value::Object(out);
    let issues = validate_asset(&result);
    if !issues.is_empty() { return Err(bad(format!("iade legacy conversion invalid: {} {}", issues[0].path, issues[0].message))); }
    Ok(result)
}

/// File-level migration: scan the existing <home>/iade/assets/<id>/manifest.json
/// envelope store, convert each valid manifest into a candidate ledger record and
/// preserve its content.md as a read-only source anchor. Never auto-accepts.
pub fn import_iade_home(ledger: &AssetLedger, home: &std::path::Path, at: &str) -> Value {
    let dir = home.join("iade").join("assets");
    let mut imported: Vec<String> = Vec::new();
    let mut skipped: Vec<String> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    if !dir.is_dir() { return json!({"schema":"nf-asset-ledger-import/1","imported":imported,"skipped":skipped,"invalid":invalid}); }
    let mut paths: Vec<_> = std::fs::read_dir(&dir).ok().into_iter().flatten().filter_map(Result::ok)
        .map(|e| e.path().join("manifest.json")).filter(|p| p.is_file()).collect();
    paths.sort();
    for mp in paths {
        let bytes = match std::fs::read(&mp) { Ok(b) => b, Err(e) => { invalid.push(json!({"path":mp.to_string_lossy(),"message":e.to_string()})); continue; } };
        let manifest = match crate::canonical::parse_json_bytes(&bytes) { Ok(v) => v, Err(e) => { invalid.push(json!({"path":mp.to_string_lossy(),"message":e.message})); continue; } };
        let len = std::fs::metadata(mp.with_file_name("content.md")).map(|m| m.len()).unwrap_or(0);
        match legacy_iade_manifest_to_candidate(&manifest, len, at) {
            Ok(candidate) => {
                let id = candidate.get("id").and_then(Value::as_str).unwrap_or("").to_string();
                if ledger.load(&id).is_ok() { skipped.push(id); continue; }
                match ledger.save_candidate(&candidate) { Ok(()) => imported.push(id), Err(e) => invalid.push(json!({"path":mp.to_string_lossy(),"message":e.message})) }
            }
            Err(e) => invalid.push(json!({"path":mp.to_string_lossy(),"message":e.message})),
        }
    }
    json!({"schema":"nf-asset-ledger-import/1","imported":imported,"skipped":skipped,"invalid":invalid})
}

/// File-level migration for reflow export bundles: <export_root>/assets/<id>.json
/// plus <export_root>/assets/content/<digest>. Content hash/size must match the
/// legacy record before a candidate is admitted.
pub fn import_reflow_export(ledger: &AssetLedger, export_root: &std::path::Path, at: &str) -> Value {
    let dir = export_root.join("assets");
    let mut imported: Vec<String> = Vec::new();
    let mut skipped: Vec<String> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    if !dir.is_dir() { return json!({"schema":"nf-asset-ledger-import/1","source":"reflow","imported":imported,"skipped":skipped,"invalid":invalid}); }
    let mut paths: Vec<_> = std::fs::read_dir(&dir).ok().into_iter().flatten().filter_map(Result::ok)
        .map(|e| e.path()).filter(|p| p.is_file() && p.extension().and_then(|s| s.to_str()) == Some("json")).collect();
    paths.sort();
    for jp in paths {
        let bytes = match std::fs::read(&jp) { Ok(b) => b, Err(e) => { invalid.push(json!({"path":jp.to_string_lossy(),"message":e.to_string()})); continue; } };
        let doc = match crate::canonical::parse_json_bytes(&bytes) { Ok(v) => v, Err(e) => { invalid.push(json!({"path":jp.to_string_lossy(),"message":e.message})); continue; } };
        if let Some(first) = validate("nf-asset", &doc).first() { invalid.push(json!({"path":jp.to_string_lossy(),"message":format!("{}: {}", first.path, first.message)})); continue; }
        let digest = doc.get("digest").and_then(Value::as_str).unwrap_or("");
        let cp = dir.join("content").join(digest);
        let content = match std::fs::read(&cp) { Ok(b) => b, Err(e) => { invalid.push(json!({"path":jp.to_string_lossy(),"message":format!("missing content: {e}")})); continue; } };
        if crate::canonical::sha256_hex(&content) != digest { invalid.push(json!({"path":jp.to_string_lossy(),"message":"content digest mismatch"})); continue; }
        if content.len() as u64 != doc.get("size").and_then(Value::as_u64).unwrap_or(u64::MAX) { invalid.push(json!({"path":jp.to_string_lossy(),"message":"content size mismatch"})); continue; }
        match legacy_v1_to_candidate(&doc, at) {
            Ok(candidate) => {
                let id = candidate.get("id").and_then(Value::as_str).unwrap_or("").to_string();
                if ledger.load(&id).is_ok() { skipped.push(id); continue; }
                match ledger.save_candidate(&candidate) { Ok(()) => imported.push(id), Err(e) => invalid.push(json!({"path":jp.to_string_lossy(),"message":e.message})) }
            }
            Err(e) => invalid.push(json!({"path":jp.to_string_lossy(),"message":e.message})),
        }
    }
    json!({"schema":"nf-asset-ledger-import/1","source":"reflow","imported":imported,"skipped":skipped,"invalid":invalid})
}

/// Parse an `<!-- nf-asset: key="..." version="..." status="..." -->` header.
/// Returns Ok(None) when the text carries no nf-asset marker at all; a partial or
/// malformed marker is an error so a half-written header cannot slip through.
fn desktop_nf_asset_header(text: &str) -> Result<Option<(String, String, String)>, String> {
    let mut search = text;
    while let Some(start) = search.find("<!--") {
        let after = &search[start + 4..];
        let Some(end) = after.find("-->") else { break; };
        let inner = after[..end].trim();
        if let Some(rest) = inner.strip_prefix("nf-asset") {
            let Some(rest) = rest.trim_start().strip_prefix(':') else { return Err("nf-asset header is malformed".into()); };
            let field = |name: &str| -> Option<String> {
                let needle = format!("{name}=\"");
                let i = rest.find(&needle)?;
                let tail = &rest[i + needle.len()..];
                let j = tail.find('"')?;
                Some(tail[..j].to_string())
            };
            return match (field("key"), field("version"), field("status")) {
                (Some(k), Some(v), Some(s)) => Ok(Some((k, v, s))),
                _ => Err("nf-asset header is malformed".into()),
            };
        }
        search = &after[end + 3..];
    }
    if text.contains("nf-asset") { return Err("nf-asset header is malformed".into()); }
    Ok(None)
}

/// Convert one desktop provenance.json entry + its markdown file into a candidate.
/// The legacy ledger stays authoritative for key/version/status/source/module; the
/// file bytes supply digest and size. Nothing here accepts an asset.
fn desktop_ledger_entry_to_candidate(root: &std::path::Path, entry: &Value, tier: &str, at: &str) -> Result<Value, CoreError> {
    let key = entry.get("key").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| bad("desktop ledger entry is missing key"))?;
    let file_rel = entry.get("file").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| bad(format!("desktop ledger entry {key} is missing file")))?;
    let source = entry.get("source").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| bad(format!("desktop ledger entry {key} is missing source")))?;
    let version = entry.get("version").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| bad(format!("desktop ledger entry {key} is missing version")))?;
    let status = entry.get("status").and_then(Value::as_str).unwrap_or("");
    if !["active", "deprecated", "retired"].contains(&status) {
        return Err(bad(format!("desktop ledger entry {key} has invalid status: {status}")));
    }
    let normalized = file_rel.replace('\\', "/");
    if normalized.starts_with('/') || normalized.contains(':') || normalized.split('/').any(|seg| seg.is_empty() || seg == ".." || seg == ".") {
        return Err(bad(format!("desktop ledger entry {key} file escapes the assets root: {file_rel}")));
    }
    let full = root.join(&normalized);
    if !full.is_file() { return Err(bad(format!("desktop ledger entry {key} file is missing: {normalized}"))); }
    let bytes = std::fs::read(&full).map_err(|e| io_err("read desktop asset", &full, e))?;
    let text = String::from_utf8(bytes.clone()).map_err(|_| bad(format!("desktop asset is not utf-8 text: {normalized}")))?;
    let header = desktop_nf_asset_header(&text).map_err(|m| bad(format!("desktop ledger entry {key}: {m}")))?;
    let (hk, hv, hs) = header.ok_or_else(|| bad(format!("desktop ledger entry {key} file is missing the nf-asset header: {normalized}")))?;
    if hk != key || hv != version || hs != status {
        return Err(bad(format!("desktop ledger entry {key} header disagrees with the ledger (key={hk} version={hv} status={hs})")));
    }
    let digest = crate::canonical::sha256_hex(&bytes);
    let hash = crate::canonical::sha256_hex(format!("nf-desktop-asset:{key}:{normalized}:{digest}").as_bytes());
    let id = format!("a_desk-{}", &hash[..12]);
    let module = entry.get("module").cloned().unwrap_or(Value::Null);
    let added = entry.get("added").cloned().unwrap_or(Value::Null);
    let candidate = json!({
        "schema": ASSET_V2_SCHEMA,
        "id": id, "kind": "text", "name": key,
        "digest": digest, "size": bytes.len(), "revision": 1, "status": "candidate",
        "mime": "text/markdown",
        "tags": ["desktop-ledger"],
        "license": "unknown",
        "source": {"kind": "capture", "ref": format!("desktop-asset:{key}"), "name": key},
        "interfaces": {"provides": [{"port": "legacy", "contract": "nf.asset.legacy.text@1"}], "requires": []},
        "provenance": {
            "source_digest": digest, "source_anchor": key,
            "extractor": "desktop-asset-ledger-adapter", "captured_at": at,
            "derived_from": {
                "legacy_schema": "desktop-provenance/1", "ledger_schema_version": "1", "tier": tier,
                "legacy_key": key, "legacy_file": normalized, "legacy_version": version,
                "legacy_status": status, "legacy_source": source, "module": module, "added": added
            }
        },
        "created_at": at, "updated_at": at
    });
    let issues = validate_asset(&candidate);
    if !issues.is_empty() { return Err(bad(format!("desktop candidate invalid: {} {}", issues[0].path, issues[0].message))); }
    Ok(candidate)
}

/// File-level migration for the desktop asset ledger store: <assets_root>/provenance.json
/// lists markdown files relative to the same root, each carrying an nf-asset header.
/// Entries become candidates only; the legacy ledger and files are never modified.
pub fn import_desktop_ledger(ledger: &AssetLedger, assets_root: &std::path::Path, at: &str) -> Value {
    let mut imported: Vec<String> = Vec::new();
    let mut skipped: Vec<String> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    let report = |imported: &Vec<String>, skipped: &Vec<String>, invalid: &Vec<Value>| json!({"schema":"nf-asset-ledger-import/1","source":"desktop","imported":imported,"skipped":skipped,"invalid":invalid});
    let lp = assets_root.join("provenance.json");
    if !lp.is_file() { return report(&imported, &skipped, &invalid); }
    let bytes = match std::fs::read(&lp) { Ok(b) => b, Err(e) => { invalid.push(json!({"path":lp.to_string_lossy(),"message":e.to_string()})); return report(&imported, &skipped, &invalid); } };
    let doc = match crate::canonical::parse_json_bytes(&bytes) { Ok(v) => v, Err(e) => { invalid.push(json!({"path":lp.to_string_lossy(),"message":e.message})); return report(&imported, &skipped, &invalid); } };
    let tier = doc.get("tier").and_then(Value::as_str).unwrap_or("");
    if doc.get("schema_version").and_then(Value::as_str) != Some("1") || !["official", "community", "experimental"].contains(&tier) {
        invalid.push(json!({"path":lp.to_string_lossy(),"message":"provenance.json is not a desktop ledger (schema_version=1 + valid tier)"}));
        return report(&imported, &skipped, &invalid);
    }
    let entries = match doc.get("assets").and_then(Value::as_array) { Some(a) => a, None => { invalid.push(json!({"path":lp.to_string_lossy(),"message":"provenance.json is missing assets[]"})); return report(&imported, &skipped, &invalid); } };
    let mut seen_keys = std::collections::BTreeSet::new();
    let mut seen_files = std::collections::BTreeSet::new();
    for entry in entries {
        match desktop_ledger_entry_to_candidate(assets_root, entry, tier, at) {
            Ok(candidate) => {
                let derived = candidate.get("provenance").and_then(|p| p.get("derived_from"));
                let key = derived.and_then(|d| d.get("legacy_key")).and_then(Value::as_str).unwrap_or("").to_string();
                let file = derived.and_then(|d| d.get("legacy_file")).and_then(Value::as_str).unwrap_or("").to_string();
                if !seen_keys.insert(key.clone()) || !seen_files.insert(file.clone()) {
                    invalid.push(json!({"path":lp.to_string_lossy(),"message":format!("duplicate desktop ledger entry: key={key} file={file}")}));
                    continue;
                }
                let id = candidate.get("id").and_then(Value::as_str).unwrap_or("").to_string();
                if ledger.load(&id).is_ok() { skipped.push(id); continue; }
                match ledger.save_candidate(&candidate) { Ok(()) => imported.push(id), Err(e) => invalid.push(json!({"path":lp.to_string_lossy(),"message":e.message})) }
            }
            Err(e) => invalid.push(json!({"path":lp.to_string_lossy(),"message":e.message})),
        }
    }
    report(&imported, &skipped, &invalid)
}

/// Build a *candidate* nf-asset/2 record from an actual nf-provenance/1 artifact
/// record. Stable id includes artifact digest, plan digest and run id; provenance
/// keeps order/run/plan/artifact references so a reviewer can trace it back.
pub fn candidate_from_provenance(prov: &Value, content_len: u64, contract: &str, at: &str) -> Result<Value, CoreError> {
    let issues = validate("nf-provenance", prov);
    if !issues.is_empty() { return Err(bad("input is not a valid nf-provenance/1 document")); }
    let artifact_digest = prov.get("artifact_digest").and_then(Value::as_str).unwrap_or("");
    let plan_digest = prov.get("plan_digest").and_then(Value::as_str).unwrap_or("");
    let run_id = prov.get("run_id").and_then(Value::as_str).unwrap_or("");
    let artifact = prov.get("artifact").and_then(Value::as_str).unwrap_or("artifact");
    let h = crate::canonical::sha256_hex(format!("nf-asset:artifact:{artifact_digest}:{plan_digest}:{run_id}:{artifact}").as_bytes());
    let id = format!("a_art-{}", &h[..12]);
    let candidate = json!({
        "schema":ASSET_V2_SCHEMA, "id":id, "kind":"structured", "name":artifact,
        "digest":artifact_digest, "size":content_len, "revision":1, "status":"candidate",
        "tags":["reentry"],
        "source":{"kind":"capture","ref":format!("run:{run_id}:{artifact}")},
        "interfaces":{"provides":[{"port":"out","contract":contract,"required":true,"cardinality":"one"}],"requires":[]},
        "provenance":{"source_digest":artifact_digest,"source_anchor":format!("run:{run_id}:{artifact}"),
            "extractor":"artifact-reentry-v1","captured_at":at,
            "derived_from":{"provenance_schema":"nf-provenance/1","provenance_digest":prov.get("provenance_digest").cloned().unwrap_or(Value::Null),"order_ref":prov.get("order_ref").cloned().unwrap_or(Value::Null),"run_id":run_id,"plan_digest":plan_digest,"artifact":artifact,"artifact_digest":artifact_digest}},
        "created_at":at,"updated_at":at
    });
    let out_issues = validate_asset(&candidate);
    if !out_issues.is_empty() { return Err(bad(format!("artifact reentry candidate invalid: {} {}", out_issues[0].path, out_issues[0].message))); }
    Ok(candidate)
}

/// Canonical disk ledger for nf-asset/2. This is the only writer of the
/// new asset record family; legacy stores are adapters feeding candidates.
pub struct AssetLedger { root: std::path::PathBuf }

impl AssetLedger {
    pub fn new(data_root: &std::path::Path) -> Self {
        AssetLedger { root: data_root.join("asset-ledger") }
    }

    pub fn root(&self) -> &std::path::Path { &self.root }

    fn dir_for(&self, status: &str) -> std::path::PathBuf { self.root.join(status) }

    fn checked_path(&self, status: &str, id: &str) -> Result<std::path::PathBuf, CoreError> {
        if !is_safe_asset_id(id) { return Err(bad(format!("unsafe asset id: {id}"))); }
        Ok(self.dir_for(status).join(format!("{id}.json")))
    }

    /// Write a new candidate. Existing records are never overwritten.
    pub fn save_candidate(&self, doc: &Value) -> Result<(), CoreError> {
        let issues = validate_asset(doc);
        if !issues.is_empty() { return Err(bad(format!("invalid nf-asset/2: {} {}", issues[0].path, issues[0].message))); }
        if doc.get("status").and_then(Value::as_str) != Some("candidate") { return Err(bad("only candidate assets can enter the candidate ledger")); }
        let id = doc.get("id").and_then(Value::as_str).unwrap_or("");
        let path = self.checked_path("candidate", id)?;
        if path.exists() { return Err(bad(format!("candidate already exists: {id}"))); }
        atomic_write_json(&path, doc)
    }

    pub fn load(&self, id: &str) -> Result<Value, CoreError> {
        for status in ["candidate", "accepted", "canonical", "deprecated", "rejected"] {
            let path = self.checked_path(status, id)?;
            if path.is_file() { return load_json(&path); }
        }
        Err(bad(format!("asset not found: {id}")))
    }

    pub fn list_status(&self, status: &str) -> Result<Vec<Value>, CoreError> {
        if !["candidate", "accepted", "canonical", "deprecated", "rejected"].contains(&status) { return Err(bad(format!("unknown status: {status}"))); }
        let dir = self.dir_for(status);
        if !dir.is_dir() { return Ok(vec![]); }
        let mut names: Vec<_> = std::fs::read_dir(&dir).map_err(|e| io_err("list asset ledger", &dir, e))?
            .filter_map(Result::ok).map(|e| e.path()).filter(|p| p.extension().and_then(|s| s.to_str()) == Some("json")).collect();
        names.sort();
        let mut out = Vec::new();
        for p in names { out.push(load_json(&p)?); }
        Ok(out)
    }

    fn move_reviewed(&self, id: &str, decision: &str, reviewer: &str, at: &str, note: &str) -> Result<Value, CoreError> {
        let from = self.checked_path("candidate", id)?;
        if !from.is_file() { return Err(bad(format!("candidate not found: {id}"))); }
        let doc = load_json(&from)?;
        let next = review_asset(&doc, decision, reviewer, at, note)?;
        let to_status = if decision == "accept" { "accepted" } else { "rejected" };
        let to = self.checked_path(to_status, id)?;
        atomic_write_json(&to, &next)?;
        std::fs::remove_file(&from).map_err(|e| io_err("remove reviewed candidate", &from, e))?;
        Ok(next)
    }

    pub fn accept_candidate(&self, id: &str, reviewer: &str, at: &str, note: &str) -> Result<Value, CoreError> {
        self.move_reviewed(id, "accept", reviewer, at, note)
    }

    pub fn reject_candidate(&self, id: &str, reviewer: &str, at: &str, note: &str) -> Result<Value, CoreError> {
        self.move_reviewed(id, "reject", reviewer, at, note)
    }

    fn move_status(&self, from_status: &str, id: &str, to_status: &str, next: &Value) -> Result<Value, CoreError> {
        let from = self.checked_path(from_status, id)?;
        if !from.is_file() { return Err(bad(format!("{from_status} asset not found: {id}"))); }
        let to = self.checked_path(to_status, id)?;
        if to.exists() { return Err(bad(format!("{to_status} asset already exists: {id}"))); }
        atomic_write_json(&to, next)?;
        std::fs::remove_file(&from).map_err(|e| io_err("remove source asset", &from, e))?;
        Ok(next.clone())
    }

    pub fn promote_accepted(&self, id: &str, reviewer: &str, at: &str, note: &str) -> Result<Value, CoreError> {
        let from = self.checked_path("accepted", id)?;
        if !from.is_file() { return Err(bad(format!("accepted asset not found: {id}"))); }
        let doc = load_json(&from)?;
        let next = promote_asset(&doc, reviewer, at, note)?;
        self.move_status("accepted", id, "canonical", &next)
    }

    pub fn deprecate(&self, id: &str, reviewer: &str, at: &str, note: &str) -> Result<Value, CoreError> {
        self.deprecate_to(id, reviewer, at, note, None)
    }

    pub fn deprecate_to(&self, id: &str, reviewer: &str, at: &str, note: &str, replaced_by: Option<&Value>) -> Result<Value, CoreError> {
        for from_status in ["accepted", "canonical"] {
            let from = self.checked_path(from_status, id)?;
            if from.is_file() {
                let doc = load_json(&from)?;
                let next = deprecate_asset_to(&doc, reviewer, at, note, replaced_by)?;
                return self.move_status(from_status, id, "deprecated", &next);
            }
        }
        Err(bad(format!("accepted or canonical asset not found: {id}")))
    }

    fn update_eligible(&self, id: &str, next: impl Fn(&Value) -> Result<Value, CoreError>) -> Result<Value, CoreError> {
        for status in ["accepted", "canonical"] {
            let path = self.checked_path(status, id)?;
            if path.is_file() {
                let doc = load_json(&path)?;
                let next = next(&doc)?;
                atomic_write_json(&path, &next)?;
                return Ok(next);
            }
        }
        Err(bad(format!("accepted or canonical asset not found: {id}")))
    }

    /// Read-only integrity report across every ledger partition.
    pub fn verify(&self) -> Result<Value, CoreError> {
        let statuses = ["candidate", "accepted", "canonical", "deprecated", "rejected"];
        let mut issues: Vec<Value> = Vec::new();
        let mut by_id: std::collections::BTreeMap<String, Vec<String>> = std::collections::BTreeMap::new();
        let mut counts = serde_json::Map::new();
        let mut records_by_status = serde_json::Map::new();
        let mut total: u64 = 0;
        for status in statuses {
            let dir = self.dir_for(status);
            let mut recs: Vec<Value> = Vec::new();
            if dir.is_dir() {
                let mut paths: Vec<std::path::PathBuf> = std::fs::read_dir(&dir)
                    .map_err(|e| io_err("list asset ledger", &dir, e))?
                    .filter_map(Result::ok).map(|e| e.path()).collect();
                paths.sort();
                for path in paths {
                    let display = path.display().to_string();
                    if path.is_dir() {
                        issues.push(json!({"code":"unexpected_directory","path":display,"message":"asset ledger partition must contain only json records"}));
                        continue;
                    }
                    if path.extension().and_then(|s| s.to_str()) != Some("json") {
                        issues.push(json!({"code":"unexpected_file","path":display,"message":"asset ledger partition contains a non-json file"}));
                        continue;
                    }
                    let stem = path.file_stem().and_then(|s| s.to_str()).unwrap_or("").to_string();
                    match load_json(&path) {
                        Err(e) => issues.push(json!({"code":"invalid_json","path":display,"message":e.message})),
                        Ok(doc) => {
                            let id = doc.get("id").and_then(Value::as_str).unwrap_or("").to_string();
                            if id != stem {
                                issues.push(json!({"code":"id_filename_mismatch","path":display,"message":format!("file stem {stem} != record id {id}")}));
                            }
                            if doc.get("status").and_then(Value::as_str) != Some(status) {
                                issues.push(json!({"code":"status_partition_mismatch","path":display,"message":format!("record status != partition {status}")}));
                            }
                            let v = validate_asset(&doc);
                            if !v.is_empty() {
                                issues.push(json!({"code":"invalid_asset","path":display,"message":format!("{} {}", v[0].path, v[0].message)}));
                            }
                            by_id.entry(id).or_default().push(status.to_string());
                            recs.push(doc);
                        }
                    }
                }
            }
            recs.sort_by(|a, b| a.get("id").and_then(Value::as_str).unwrap_or("").cmp(b.get("id").and_then(Value::as_str).unwrap_or("")));
            total += recs.len() as u64;
            counts.insert(status.to_string(), json!(recs.len()));
            records_by_status.insert(status.to_string(), Value::Array(recs));
        }
        counts.insert("total".to_string(), json!(total));
        for (id, mut parts) in by_id {
            parts.sort();
            parts.dedup();
            if parts.len() > 1 {
                issues.push(json!({"code":"duplicate_id","path":id,"message":format!("asset id present in multiple partitions: {}", parts.join(", "))}));
            }
        }
        let mut out = json!({
            "schema":"nf-asset-ledger-verify/1",
            "ok": issues.is_empty(),
            "counts": counts,
            "issues": issues
        });
        let records_payload = json!({"records": records_by_status});
        out["records_digest"] = json!(crate::canonical::digest_value(&records_payload)?);
        Ok(out)
    }

    pub fn mark_stale(&self, id: &str, reviewer: &str, at: &str, reason: &str) -> Result<Value, CoreError> {
        self.update_eligible(id, |doc| mark_asset_stale(doc, reviewer, at, reason))
    }

    pub fn refresh(&self, id: &str, reviewer: &str, at: &str, note: &str) -> Result<Value, CoreError> {
        self.update_eligible(id, |doc| refresh_asset(doc, reviewer, at, note))
    }
}

fn is_safe_asset_id(id: &str) -> bool {
    id.starts_with("a_") && id.len() >= 4 && id.len() <= 64
        && id[2..].bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
        && id.as_bytes()[2] != b'-'
}

fn io_err(what: &str, path: &std::path::Path, e: std::io::Error) -> CoreError {
    CoreError::new("NF-ASL-002").with_message(format!("{what}: {} ({e})", path.display())).with_exit(2)
}

fn load_json(path: &std::path::Path) -> Result<Value, CoreError> {
    let bytes = std::fs::read(path).map_err(|e| io_err("read asset", path, e))?;
    crate::canonical::parse_json_bytes(&bytes)
}

fn atomic_write_json(path: &std::path::Path, value: &Value) -> Result<(), CoreError> {
    let bytes = crate::canonical::canonical_bytes(value)?;
    if let Some(parent) = path.parent() { std::fs::create_dir_all(parent).map_err(|e| io_err("create asset dir", parent, e))?; }
    let tmp = path.with_extension(format!("tmp-{}", std::process::id()));
    std::fs::write(&tmp, &bytes).map_err(|e| io_err("write asset tmp", &tmp, e))?;
    if let Err(e) = std::fs::rename(&tmp, path) {
        let _ = std::fs::remove_file(&tmp);
        return Err(io_err("commit asset", path, e));
    }
    Ok(())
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

#[cfg(test)]
mod store_tests {
    use super::*;
    use serde_json::json;
    fn tmp_root() -> std::path::PathBuf {
        std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("target").join(format!("asset-ledger-test-{}-{}", std::process::id(), std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()))
    }
    fn candidate() -> Value {
        json!({"schema":ASSET_V2_SCHEMA,"id":"a_test-1","kind":"structured","name":"Test","digest":"a".repeat(64),"size":1,"revision":1,"status":"candidate",
            "interfaces":{"provides":[{"port":"out","contract":"nf.test.card@1"}],"requires":[]},
            "provenance":{"source_digest":"b".repeat(64),"captured_at":"2026-01-01T00:00:00Z"}})
    }
    #[test]
    fn candidate_is_written_then_accepted_moves_partitions() {
        let root = tmp_root(); let ledger = AssetLedger::new(&root);
        ledger.save_candidate(&candidate()).unwrap();
        assert!(root.join("asset-ledger/candidate/a_test-1.json").is_file());
        assert_eq!(ledger.list_status("candidate").unwrap().len(), 1);
        let accepted = ledger.accept_candidate("a_test-1", "user", "2026-01-02T00:00:00Z", "checked").unwrap();
        assert_eq!(accepted["status"], "accepted");
        assert!(root.join("asset-ledger/accepted/a_test-1.json").is_file());
        assert!(!root.join("asset-ledger/candidate/a_test-1.json").exists());
        assert!(is_route_eligible(&ledger.load("a_test-1").unwrap()));
        let _ = std::fs::remove_dir_all(root);
    }
    #[test]
    fn accepted_asset_can_be_promoted_then_deprecated_with_explicit_reviewer() {
        let root = tmp_root(); let ledger = AssetLedger::new(&root);
        ledger.save_candidate(&candidate()).unwrap();
        ledger.accept_candidate("a_test-1", "user", "2026-01-02T00:00:00Z", "checked").unwrap();
        let canonical = ledger.promote_accepted("a_test-1", "curator", "2026-01-03T00:00:00Z", "stable").unwrap();
        assert_eq!(canonical["status"], "canonical");
        assert_eq!(canonical["review"]["reviewed_by"], "curator");
        assert!(root.join("asset-ledger/canonical/a_test-1.json").is_file());
        assert!(!root.join("asset-ledger/accepted/a_test-1.json").exists());
        assert!(is_route_eligible(&ledger.load("a_test-1").unwrap()));
        assert!(ledger.promote_accepted("a_test-1", "curator", "2026-01-04T00:00:00Z", "again").is_err());
        let deprecated = ledger.deprecate("a_test-1", "curator", "2026-01-05T00:00:00Z", "superseded").unwrap();
        assert_eq!(deprecated["status"], "deprecated");
        assert!(root.join("asset-ledger/deprecated/a_test-1.json").is_file());
        assert!(!root.join("asset-ledger/canonical/a_test-1.json").exists());
        assert!(!is_route_eligible(&ledger.load("a_test-1").unwrap()));
        assert!(provider_descriptor(&ledger.load("a_test-1").unwrap()).is_none());
        assert!(ledger.deprecate("a_test-1", "curator", "2026-01-06T00:00:00Z", "again").is_err());
        let _ = std::fs::remove_dir_all(root);
    }
    #[test]
    fn ledger_verify_reports_intact_and_detects_tampering() {
        let root = tmp_root(); let ledger = AssetLedger::new(&root);
        let empty = ledger.verify().unwrap();
        assert_eq!(empty["ok"], true);
        assert_eq!(empty["counts"]["total"], 0);
        ledger.save_candidate(&candidate()).unwrap();
        let ok = ledger.verify().unwrap();
        assert_eq!(ok["ok"], true, "{:?}", ok["issues"]);
        assert_eq!(ok["counts"]["candidate"], 1);
        assert_eq!(ok["records_digest"].as_str().unwrap().len(), 64);
        ledger.accept_candidate("a_test-1", "user", "2026-01-02T00:00:00Z", "checked").unwrap();
        let issues = crate::schema::validate("nf-asset-ledger-verify", &ledger.verify().unwrap());
        assert!(issues.is_empty(), "{:?}", issues);
        std::fs::write(root.join("asset-ledger/accepted/junk.json"), b"{not json").unwrap();
        let bad = ledger.verify().unwrap();
        assert_eq!(bad["ok"], false);
        assert!(bad["issues"].as_array().unwrap().iter().any(|i| i["code"] == "invalid_json"));
        let mut mismatched = ledger.load("a_test-1").unwrap();
        mismatched["status"] = json!("accepted");
        mismatched["id"] = json!("a_other-1");
        std::fs::create_dir_all(root.join("asset-ledger/canonical")).unwrap();
        std::fs::write(root.join("asset-ledger/canonical/a_wrong-name.json"), crate::canonical::canonical_bytes(&mismatched).unwrap()).unwrap();
        let duplicate = ledger.load("a_test-1").unwrap();
        std::fs::write(root.join("asset-ledger/canonical/a_test-1.json"), crate::canonical::canonical_bytes(&duplicate).unwrap()).unwrap();
        let bad2 = ledger.verify().unwrap();
        let codes: Vec<&str> = bad2["issues"].as_array().unwrap().iter().filter_map(|i| i["code"].as_str()).collect();
        assert!(codes.contains(&"id_filename_mismatch"), "{:?}", codes);
        assert!(codes.contains(&"status_partition_mismatch"), "{:?}", codes);
        assert!(codes.contains(&"duplicate_id"), "{:?}", codes);
        let _ = std::fs::remove_dir_all(root);
    }
    #[test]
    fn deprecation_records_replacement_and_refuses_self_reference() {
        let root = tmp_root(); let ledger = AssetLedger::new(&root);
        ledger.save_candidate(&candidate()).unwrap();
        let accepted = ledger.accept_candidate("a_test-1", "user", "2026-01-02T00:00:00Z", "checked").unwrap();
        let replacement = json!({"id":"a_next-1","digest":"c".repeat(64),"revision":1,"relation":"superseded-by"});
        let dep = ledger.deprecate_to("a_test-1", "curator", "2026-01-05T00:00:00Z", "superseded", Some(&replacement)).unwrap();
        assert_eq!(dep["status"], "deprecated");
        assert_eq!(dep["replaced_by"]["id"], "a_next-1");
        assert_eq!(dep["replaced_by"]["relation"], "superseded-by");
        assert!(validate_asset(&dep).is_empty());
        let self_ref = json!({"id":"a_test-1","digest":"a".repeat(64)});
        assert!(deprecate_asset_to(&accepted, "curator", "2026-01-05T00:00:00Z", "", Some(&self_ref)).is_err());
        let missing_id = json!({"digest":"c".repeat(64)});
        assert!(deprecate_asset_to(&accepted, "curator", "2026-01-05T00:00:00Z", "", Some(&missing_id)).is_err());
        let _ = std::fs::remove_dir_all(root);
    }
    #[test]
    fn stale_marking_removes_route_eligibility_until_explicit_refresh() {
        let root = tmp_root(); let ledger = AssetLedger::new(&root);
        ledger.save_candidate(&candidate()).unwrap();
        ledger.accept_candidate("a_test-1", "user", "2026-01-02T00:00:00Z", "checked").unwrap();
        assert!(mark_asset_stale(&ledger.load("a_test-1").unwrap(), "", "2026-01-05T00:00:00Z", "source changed").is_err());
        let stale = ledger.mark_stale("a_test-1", "curator", "2026-01-05T00:00:00Z", "source changed").unwrap();
        assert_eq!(stale["status"], "accepted");
        assert_eq!(stale["freshness"]["state"], "stale");
        assert_eq!(stale["freshness"]["checked_by"], "curator");
        assert!(validate_asset(&stale).is_empty());
        assert!(!is_route_eligible(&stale));
        assert!(provider_descriptor(&stale).is_none());
        assert!(ledger.refresh("a_test-1", "", "2026-01-06T00:00:00Z", "").is_err());
        let fresh = ledger.refresh("a_test-1", "curator", "2026-01-06T00:00:00Z", "source reconciled").unwrap();
        assert_eq!(fresh["freshness"]["state"], "fresh");
        assert_eq!(fresh["freshness"]["checked_by"], "curator");
        assert!(is_route_eligible(&fresh));
        assert!(ledger.refresh("a_test-1", "curator", "2026-01-07T00:00:00Z", "").is_err());
        let _ = std::fs::remove_dir_all(root);
    }
    #[test]
    fn canonical_asset_can_be_marked_stale_and_non_eligible_statuses_refused() {
        let root = tmp_root(); let ledger = AssetLedger::new(&root);
        ledger.save_candidate(&candidate()).unwrap();
        assert!(mark_asset_stale(&candidate(), "curator", "2026-01-05T00:00:00Z", "reason").is_err());
        ledger.accept_candidate("a_test-1", "user", "2026-01-02T00:00:00Z", "checked").unwrap();
        ledger.promote_accepted("a_test-1", "curator", "2026-01-03T00:00:00Z", "stable").unwrap();
        let stale = ledger.mark_stale("a_test-1", "curator", "2026-01-05T00:00:00Z", "source changed").unwrap();
        assert_eq!(stale["status"], "canonical");
        assert_eq!(stale["freshness"]["state"], "stale");
        assert!(root.join("asset-ledger/canonical/a_test-1.json").is_file());
        assert!(!is_route_eligible(&stale));
        let _ = std::fs::remove_dir_all(root);
    }
    #[test]
    fn deprecation_works_from_accepted_and_rejects_blank_reviewer() {
        let root = tmp_root(); let ledger = AssetLedger::new(&root);
        ledger.save_candidate(&candidate()).unwrap();
        let accepted = ledger.accept_candidate("a_test-1", "user", "2026-01-02T00:00:00Z", "checked").unwrap();
        assert!(deprecate_asset(&accepted, "", "2026-01-03T00:00:00Z", "").is_err());
        let deprecated = ledger.deprecate("a_test-1", "curator", "2026-01-03T00:00:00Z", "").unwrap();
        assert_eq!(deprecated["status"], "deprecated");
        assert_eq!(deprecated["review"]["decision"], "accept");
        assert!(!is_route_eligible(&deprecated));
        let _ = std::fs::remove_dir_all(root);
    }
    #[test]
    fn duplicate_candidate_and_unsafe_id_are_refused() {
        let root = tmp_root(); let ledger = AssetLedger::new(&root);
        ledger.save_candidate(&candidate()).unwrap();
        assert!(ledger.save_candidate(&candidate()).is_err());
        assert!(ledger.load("../escape").is_err());
        let _ = std::fs::remove_dir_all(root);
    }
}

#[cfg(test)]
mod iade_legacy_tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn iade_manifest_stays_candidate_with_legacy_provenance() {
        let m = json!({"schema":"nf-iade-asset/1","id":"as_0123456789abcdef","version":"0.1.0","kind":"report",
            "title":"报告资产","source_ids":["doc1"],"files":[{"path":"content.md","digest":"d".repeat(64)}],
            "license":"unknown","digest":"d".repeat(64),"signature":"sig","signed_at":"2026-01-01T00:00:00Z"});
        let c = legacy_iade_manifest_to_candidate(&m, 123, "2026-01-02T00:00:00Z").unwrap();
        assert_eq!(c["schema"], "nf-asset/2");
        assert_eq!(c["status"], "candidate");
        assert_eq!(c["size"], 123);
        assert_eq!(c["provenance"]["derived_from"]["legacy_id"], "as_0123456789abcdef");
        assert_eq!(c["interfaces"]["provides"][0]["contract"], "nf.asset.legacy.iade-report@1");
        assert!(!is_route_eligible(&c));
        assert!(validate_asset(&c).is_empty());
    }
}

#[cfg(test)]
mod import_tests {
    use super::*;
    use serde_json::json;
    fn root() -> std::path::PathBuf { std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("target").join(format!("asset-ledger-import-test-{}-{}", std::process::id(), std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos())) }
    #[test]
    fn iade_home_import_is_idempotent_and_never_accepts() {
        let home = root(); let d = home.join("iade/assets/as_0123456789abcdef"); std::fs::create_dir_all(&d).unwrap();
        let manifest = json!({"schema":"nf-iade-asset/1","id":"as_0123456789abcdef","version":"0.1.0","kind":"report","title":"Report","source_ids":["doc1"],"files":[{"path":"content.md","digest":"d".repeat(64)}],"license":"unknown","digest":"d".repeat(64),"signature":"sig","signed_at":"2026-01-01T00:00:00Z"});
        std::fs::write(d.join("manifest.json"), serde_json::to_vec(&manifest).unwrap()).unwrap();
        std::fs::write(d.join("content.md"), "hello").unwrap();
        let ledger = AssetLedger::new(&home);
        let first = import_iade_home(&ledger, &home, "2026-01-02T00:00:00Z");
        assert_eq!(first["imported"].as_array().unwrap().len(), 1);
        assert_eq!(first["invalid"].as_array().unwrap().len(), 0);
        let id = first["imported"][0].as_str().unwrap();
        assert_eq!(ledger.load(id).unwrap()["status"], "candidate");
        let second = import_iade_home(&ledger, &home, "2026-01-02T00:00:00Z");
        assert_eq!(second["skipped"].as_array().unwrap().len(), 1);
        assert_eq!(second["imported"].as_array().unwrap().len(), 0);
        let _ = std::fs::remove_dir_all(home);
    }
}

#[cfg(test)]
mod reflow_import_tests {
    use super::*;
    use serde_json::json;
    fn root() -> std::path::PathBuf { std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("target").join(format!("asset-ledger-reflow-test-{}-{}", std::process::id(), std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos())) }
    #[test]
    fn reflow_export_verifies_content_and_imports_candidate_once() {
        let r = root(); let ad = r.join("assets"); let cd = ad.join("content"); std::fs::create_dir_all(&cd).unwrap();
        let content = "asset body bytes";
        let digest = crate::canonical::sha256_hex(content.as_bytes());
        let doc = json!({"schema":"nf-asset/1","id":"a_rfl-0123456789ab","kind":"text","name":"Asset","digest":digest,"size":content.len(),"created_at":"2026-01-01T00:00:00Z"});
        std::fs::write(ad.join("a_rfl-0123456789ab.json"), serde_json::to_vec(&doc).unwrap()).unwrap();
        std::fs::write(cd.join(&digest), content).unwrap();
        let ledger = AssetLedger::new(&r);
        let first = import_reflow_export(&ledger, &r, "2026-01-02T00:00:00Z");
        assert_eq!(first["imported"].as_array().unwrap().len(), 1);
        assert_eq!(first["invalid"].as_array().unwrap().len(), 0);
        assert_eq!(ledger.load("a_rfl-0123456789ab").unwrap()["status"], "candidate");
        let second = import_reflow_export(&ledger, &r, "2026-01-02T00:00:00Z");
        assert_eq!(second["skipped"].as_array().unwrap().len(), 1);
        std::fs::write(cd.join(&digest), "tampered").unwrap();
        let bad = import_reflow_export(&ledger, &r, "2026-01-02T00:00:00Z");
        assert_eq!(bad["invalid"].as_array().unwrap().len(), 1);
        let _ = std::fs::remove_dir_all(r);
    }
}

#[cfg(test)]
mod desktop_import_tests {
    use super::*;
    use serde_json::json;
    fn root() -> std::path::PathBuf { std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("target").join(format!("asset-ledger-desktop-test-{}-{}", std::process::id(), std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos())) }
    #[test]
    fn desktop_ledger_imports_header_checked_candidates_only() {
        let src = root();
        std::fs::create_dir_all(src.join("pack/assets")).unwrap();
        let body = "<!-- nf-asset: key=\"k1\" version=\"1.0\" status=\"active\" -->\n# Hello\n";
        std::fs::write(src.join("pack/assets/k1.md"), body).unwrap();
        let doc = json!({"schema_version":"1","tier":"official","assets":[{"file":"pack/assets/k1.md","key":"k1","source":"upload","version":"1.0","status":"active","module":"m","added":"2026-01-01"}]});
        std::fs::write(src.join("provenance.json"), serde_json::to_vec(&doc).unwrap()).unwrap();
        let ledger = AssetLedger::new(&src);
        let first = import_desktop_ledger(&ledger, &src, "2026-01-02T00:00:00Z");
        assert_eq!(first["source"], "desktop");
        assert_eq!(first["imported"].as_array().unwrap().len(), 1);
        assert_eq!(first["invalid"].as_array().unwrap().len(), 0);
        let id = first["imported"][0].as_str().unwrap().to_string();
        assert!(id.starts_with("a_desk-"));
        let rec = ledger.load(&id).unwrap();
        assert_eq!(rec["status"], "candidate");
        assert_eq!(rec["provenance"]["derived_from"]["legacy_key"], "k1");
        assert_eq!(rec["provenance"]["derived_from"]["tier"], "official");
        assert_eq!(rec["provenance"]["derived_from"]["legacy_status"], "active");
        assert_eq!(rec["interfaces"]["provides"][0]["contract"], "nf.asset.legacy.text@1");
        assert_eq!(rec["digest"], crate::canonical::sha256_hex(body.as_bytes()));
        assert_eq!(rec["size"], body.len());
        let second = import_desktop_ledger(&ledger, &src, "2026-01-02T00:00:00Z");
        assert_eq!(second["skipped"].as_array().unwrap().len(), 1);
        // Path escape, header disagreement and missing file are rejected as invalid, never written.
        let bad = json!({"schema_version":"1","tier":"official","assets":[
            {"file":"../escape.md","key":"k2","source":"upload","version":"1.0","status":"active"},
            {"file":"pack/assets/k1.md","key":"k3","source":"upload","version":"1.0","status":"active"},
            {"file":"pack/assets/missing.md","key":"k4","source":"upload","version":"1.0","status":"active"}]});
        std::fs::write(src.join("provenance.json"), serde_json::to_vec(&bad).unwrap()).unwrap();
        let third = import_desktop_ledger(&ledger, &src, "2026-01-02T00:00:00Z");
        assert_eq!(third["imported"].as_array().unwrap().len(), 0);
        assert_eq!(third["invalid"].as_array().unwrap().len(), 3);
        let _ = std::fs::remove_dir_all(src);
    }
}

#[cfg(test)]
mod reentry_tests {
    use super::*;
    use crate::port_contract::ContractCatalog;
    use crate::port_router::route_port_requirements;

    #[test]
    fn provenance_artifact_becomes_routeable_candidate_only_after_review() {
        let prov: Value = serde_json::from_str(include_str!("../../fixtures/schema/valid/nf-provenance/minimal.json")).unwrap();
        let c1 = candidate_from_provenance(&prov, 3, "nf.asset.text@1", "2026-01-02T00:00:00Z").unwrap();
        let c2 = candidate_from_provenance(&prov, 3, "nf.asset.text@1", "2026-01-02T00:00:00Z").unwrap();
        assert_eq!(c1, c2);
        assert_eq!(c1["status"], "candidate");
        assert_eq!(c1["interfaces"]["provides"][0]["contract"], "nf.asset.text@1");
        assert_eq!(c1["provenance"]["derived_from"]["run_id"], "0123456789abcdef");
        assert_eq!(c1["provenance"]["derived_from"]["plan_digest"], prov["plan_digest"]);
        assert!(validate_asset(&c1).is_empty());
        assert!(provider_descriptor(&c1).is_none());
        let root = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("target").join(format!("asset-reentry-test-{}", std::process::id()));
        let ledger = AssetLedger::new(&root); let _ = std::fs::remove_dir_all(&root);
        ledger.save_candidate(&c1).unwrap();
        let accepted = ledger.accept_candidate(c1["id"].as_str().unwrap(), "user", "2026-01-03T00:00:00Z", "ok").unwrap();
        let provider = provider_descriptor(&accepted).unwrap();
        let cat = ContractCatalog::from_docs(&[json!({"schema":"nf-port-contract/1","id":"nf.asset.text@1","title":"text","description":"d","value_schema":{"type":"object"},"implements":[]})]).unwrap();
        let plan = route_port_requirements(&cat, &[provider], &[json!({"contract":"nf.asset.text@1"})]).unwrap();
        assert_eq!(plan["routable"], true);
        assert_eq!(plan["requirements"][0]["chosen"]["provider_id"], format!("asset:{}", c1["id"].as_str().unwrap()));
        let _ = std::fs::remove_dir_all(&root);
    }
}
