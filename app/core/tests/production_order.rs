//! V6-01 S1：nf-production-order/1 模型层（schema + canonical digest + 状态机）单测。
//! 只测纯内存模型；不涉及文件存储/CLI/UI。

use nf_app_core::production_order::*;
use nf_app_core::schema;
use serde_json::{json, Value};

const T0: &str = "2026-12-15T12:00:00+08:00";
const T1: &str = "2026-12-15T12:01:00+08:00";

fn hex(c: char) -> String {
    c.to_string().repeat(64)
}

fn ready_patch() -> Value {
    json!({
        "inputs": [{
            "slot": "brief",
            "uri": "brief.md",
            "digest": hex('a'),
            "kind": "file"
        }],
        "recipe": {"id": "creator-pack", "version": "1.2.0", "digest": hex('b')},
        "parameters": {"language": "zh-CN"},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": true}],
        "gates": [{"id": "preflight", "mode": "block"}]
    })
}

fn fresh_draft() -> Value {
    new_draft("po_demo-0001", "示例生产单", T0).expect("new_draft 应合法")
}

fn ready_draft() -> Value {
    let d = fresh_draft();
    edit_draft(d, &ready_patch(), T1, "user").expect("edit_draft 应合法")
}

fn released_order() -> Value {
    release(ready_draft(), T1, "user").expect("release 应合法")
}

#[test]
fn schema_registered_and_structurally_valid_draft_passes() {
    assert!(schema::schema("nf-production-order").is_some());
    let d = fresh_draft();
    assert!(validate_structure(&d).is_empty(), "{:?}", validate_structure(&d));
    assert!(check_invariants(&d).is_empty(), "{:?}", check_invariants(&d));
    assert_eq!(state_of(&d), Some(State::Draft));
    assert_eq!(d["id"], "po_demo-0001");
    assert_eq!(d["revision"], 1);
}

#[test]
fn schema_rejects_unknown_field_and_missing_required_field() {
    let mut d = fresh_draft();
    d["unexpected"] = json!(true);
    assert!(!schema::validate("nf-production-order", &d).is_empty());

    let mut missing = fresh_draft();
    if let Some(o) = missing.as_object_mut() {
        o.remove("inputs");
    }
    assert!(!schema::validate("nf-production-order", &missing).is_empty());
}

#[test]
fn new_draft_rejects_bad_id() {
    let e = new_draft("bad id", "标题", T0).unwrap_err();
    assert_eq!(e.code, "NF-ORD-001");
}

#[test]
fn edit_draft_records_history_and_updated_at() {
    let d = ready_draft();
    assert_eq!(d["updated_at"], T1);
    let h = d["history"].as_array().unwrap();
    assert_eq!(h.len(), 2);
    assert_eq!(h[1]["action"], "edited");
    assert_eq!(h[1]["revision"], 1);
    assert_eq!(next_action(&d), "release");
}

#[test]
fn fresh_draft_next_action_is_bind_inputs() {
    assert_eq!(next_action(&fresh_draft()), "bind_inputs");
}

#[test]
fn release_requires_inputs_recipe_and_required_target() {
    let e = release(fresh_draft(), T1, "user").unwrap_err();
    assert_eq!(e.code, "NF-ORD-003");
    assert!(e.message.contains("inputs"), "message: {}", e.message);
    assert!(e.message.contains("recipe"));

    let mut p = ready_patch();
    p["recipe"] = Value::Null;
    let d = edit_draft(fresh_draft(), &p, T1, "user").unwrap();
    let e = release(d, T1, "user").unwrap_err();
    assert_eq!(e.code, "NF-ORD-003");
    assert!(e.message.contains("recipe"));

    let mut p = ready_patch();
    p["targets"][0]["required"] = json!(false);
    let d = edit_draft(fresh_draft(), &p, T1, "user").unwrap();
    let e = release(d, T1, "user").unwrap_err();
    assert_eq!(e.code, "NF-ORD-003");
    assert!(e.message.contains("required target"));
}

#[test]
fn release_requires_non_null_input_digest() {
    let mut p = ready_patch();
    p["inputs"][0]["digest"] = Value::Null;
    let d = edit_draft(fresh_draft(), &p, T1, "user").unwrap();
    let e = release(d, T1, "user").unwrap_err();
    assert_eq!(e.code, "NF-ORD-003");
    assert!(e.message.contains("digest"), "message: {}", e.message);
}

#[test]
fn release_sets_state_and_freezes_digest() {
    let d = ready_draft();
    let before = frozen_digest(&d).unwrap();
    let r = release(d, T1, "user").unwrap();
    assert_eq!(r["state"], "released");
    assert_eq!(r["release_digest"], before);
    assert_eq!(frozen_digest(&r).unwrap(), before);
    assert!(check_invariants(&r).is_empty(), "{:?}", check_invariants(&r));
    assert_eq!(next_action(&r), "run");
}

#[test]
fn released_order_cannot_be_edited_in_place() {
    let r = released_order();
    let e = edit_draft(r, &json!({"title": "改标题"}), T1, "user").unwrap_err();
    assert_eq!(e.code, "NF-ORD-002");
}

#[test]
fn tampering_released_content_is_caught_by_release_digest() {
    let mut r = released_order();
    r["inputs"][0]["digest"] = json!(hex('c'));
    let issues = check_invariants(&r);
    assert!(!issues.is_empty());
    assert!(
        issues.iter().any(|i| i.path == "$.release_digest"),
        "应指出 release_digest 不等：{:?}",
        issues
    );
}

#[test]
fn revise_requires_released_and_makes_new_revision_draft() {
    let d = fresh_draft();
    assert_eq!(revise(d.clone(), None, T1, "user").unwrap_err().code, "NF-ORD-002");

    let r = released_order();
    let old_release = r["release_digest"].clone();
    let rev = revise(r.clone(), Some(1), T1, "user").unwrap();
    assert_eq!(rev["revision"], 2);
    assert_eq!(rev["parent_revision"], 1);
    assert_eq!(rev["state"], "draft");
    assert!(rev["release_digest"].is_null());
    assert_eq!(rev["history"].as_array().unwrap().last().unwrap()["action"], "revised");
    assert!(check_invariants(&rev).is_empty(), "{:?}", check_invariants(&rev));
    // 传入的旧值没被改写：还是 released rev1 的合法值。
    assert_eq!(r["state"], "released");
    assert_eq!(r["release_digest"], old_release);
    assert!(check_invariants(&r).is_empty());
}

#[test]
fn revise_conflict_when_expected_revision_mismatches() {
    let e = revise(released_order(), Some(2), T1, "user").unwrap_err();
    assert_eq!(e.code, "NF-ORD-004");
}

#[test]
fn revise_new_revision_can_edit_and_release_again_with_new_digest() {
    let rev = revise(released_order(), Some(1), T1, "user").unwrap();
    let edited = edit_draft(rev, &json!({"title": "新版"}), T1, "user").unwrap();
    let again = release(edited, T1, "user").unwrap();
    assert_eq!(again["revision"], 2);
    assert_eq!(again["state"], "released");
    assert_eq!(again["release_digest"], frozen_digest(&again).unwrap());
    assert!(check_invariants(&again).is_empty());
}

#[test]
fn close_requires_released_and_reason_then_archives() {
    let e = close(fresh_draft(), T1, "user", "done").unwrap_err();
    assert_eq!(e.code, "NF-ORD-002");
    let e = close(released_order(), T1, "user", "   ").unwrap_err();
    assert_eq!(e.code, "NF-ORD-005");
    let c = close(released_order(), T1, "user", "验收通过").unwrap();
    assert_eq!(c["state"], "closed");
    assert_eq!(c["history"].as_array().unwrap().last().unwrap()["action"], "closed");
    assert_eq!(next_action(&c), "archive");
    let a = archive(c, T1, "user").unwrap();
    assert_eq!(a["state"], "archived");
    assert_eq!(next_action(&a), "none");
}

#[test]
fn draft_can_archive_but_released_cannot() {
    let a = archive(fresh_draft(), T1, "user").unwrap();
    assert_eq!(a["state"], "archived");
    let e = archive(released_order(), T1, "user").unwrap_err();
    assert_eq!(e.code, "NF-ORD-002");
}

#[test]
fn invariants_catch_state_history_mismatch() {
    let mut d = fresh_draft();
    d["state"] = json!("released");
    let issues = check_invariants(&d);
    assert!(!issues.is_empty());
    assert!(issues.iter().any(|i| i.path == "$.release_digest"), "{:?}", issues);
}

#[test]
fn duplicate_slots_are_rejected() {
    let mut p = ready_patch();
    let one = p["inputs"][0].clone();
    p["inputs"] = json!([one.clone(), one]);
    let e = edit_draft(fresh_draft(), &p, T1, "user").unwrap_err();
    assert_eq!(e.code, "NF-ORD-001");
    assert!(e.message.contains("槽名重复"), "message: {}", e.message);
}

#[test]
fn frozen_digest_ignores_title_time_and_history() {
    let d = ready_draft();
    let before = frozen_digest(&d).unwrap();
    let d2 = edit_draft(d, &json!({"title": "换个标题"}), T1, "user").unwrap();
    assert_eq!(frozen_digest(&d2).unwrap(), before);
    assert_ne!(canonical_digest(&d2).unwrap(), canonical_digest(&ready_draft()).unwrap());
}

#[test]
fn canonical_digest_is_key_order_independent() {
    let a = fresh_draft();
    let x: Value = serde_json::from_str(r#"{"b":1,"a":"文本"}"#).unwrap();
    let y: Value = serde_json::from_str(r#"{"a":"文本","b":1}"#).unwrap();
    assert_eq!(canonical_digest(&x).unwrap(), canonical_digest(&y).unwrap());
    assert_eq!(canonical_digest(&a).unwrap().len(), 64);
}

fn run_ref(run_id: &str, revision: i64, run_dir: &str) -> Value {
    json!({"run_id": run_id, "revision": revision, "run_dir": run_dir})
}

#[test]
fn view_derives_latest_run_and_does_not_mutate_stored_object() {
    let mut r = released_order();
    let one = run_ref("0123456789abcdef", 1, "runs/po_demo-0001/r1-01");
    let two = run_ref("1111111111111111", 1, "runs/po_demo-0001/r1-02");
    r["runs"] = json!([one, two.clone()]);
    let v = view(&r);
    assert_eq!(v["latest_run"], two);
    assert_eq!(v["next_action"], "inspect_runs");
    assert!(r.get("next_action").is_none(), "view 不得回写存储对象");
    assert!(r.get("latest_run").is_none());
}

#[test]
fn record_run_requires_released_and_current_revision() {
    let r1 = run_ref("0123456789abcdef", 1, "runs/po_demo-0001/r1-01");
    assert_eq!(
        record_run(fresh_draft(), &r1, T1, "user").unwrap_err().code,
        "NF-ORD-002"
    );
    let wrong = run_ref("0123456789abcdef", 2, "runs/po_demo-0001/r2-01");
    assert_eq!(
        record_run(released_order(), &wrong, T1, "user").unwrap_err().code,
        "NF-ORD-001"
    );
}

#[test]
fn record_run_appends_ref_derives_latest_and_rejects_duplicate_dir() {
    let r1 = run_ref("0123456789abcdef", 1, "runs/po_demo-0001/r1-01");
    let r2 = run_ref("1111111111111111", 1, "runs/po_demo-0001/r1-02");
    let r = record_run(released_order(), &r1, T1, "user").unwrap();
    assert_eq!(r["runs"].as_array().unwrap().len(), 1);
    assert_eq!(r["state"], "released");
    assert_eq!(r["history"].as_array().unwrap().last().unwrap()["action"], "run_recorded");
    assert_eq!(view(&r)["latest_run"], r1);
    assert_eq!(next_action(&r), "inspect_runs");
    assert!(check_invariants(&r).is_empty(), "{:?}", check_invariants(&r));

    let r2doc = record_run(r, &r2, T1, "user").unwrap();
    assert_eq!(r2doc["runs"].as_array().unwrap().len(), 2);
    assert_eq!(view(&r2doc)["latest_run"], r2);

    let dup = record_run(r2doc, &r2, T1, "user").unwrap_err();
    assert_eq!(dup.code, "NF-ORD-001");
    assert!(dup.message.contains("run_dir"), "{}", dup.message);
}

#[test]
fn run_ref_with_future_revision_is_an_invariant_issue() {
    let mut r = released_order();
    r["runs"] = json!([run_ref("0123456789abcdef", 2, "runs/po_demo-0001/r2-01")]);
    let issues = check_invariants(&r);
    assert!(issues.iter().any(|i| i.path == "$.runs[0].revision"), "{:?}", issues);
}


#[test]
fn schema_and_model_agree_on_valid_released() {
    let r = released_order();
    assert!(schema::validate("nf-production-order", &r).is_empty());
    assert!(check_invariants(&r).is_empty());
}
