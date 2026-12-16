//! V6-06 S1/S3：nf-order-proposal/1 确定性抽取、证据、候选路径、确认闸、过期与建单。

#[path = "common/mod.rs"]
mod common;

use common::*;
use nf_app_core::canonical::digest_value;
use nf_app_core::schema;
use serde_json::{json, Value};

const AT: &str = "2026-12-16T12:00:00+08:00";

fn spec() -> Value {
    json!({
        "schema": "nf-md-spec/1",
        "id": "goal-demo",
        "title": "产品 X 标准说明书",
        "domain": "demo",
        "version": "1.0.0",
        "heading_level": 1,
        "sections": [
            {"id": "SEC-01", "title": "产品概览", "order": 1, "required": true, "slots": ["SLT-01"]},
            {"id": "SEC-02", "title": "功能清单", "order": 2, "required": true, "slots": ["SLT-02"]}
        ],
        "slots": [
            {"id": "SLT-01", "name": "产品摘要", "section": "SEC-01", "kind": "text",
             "required": true, "constraints": [{"op": "min_chars", "value": 1}],
             "examples": ["X 是一款…"], "acceptance": ["A-01"], "budget": {"max_chars": 200}},
            {"id": "SLT-02", "name": "功能列表", "section": "SEC-02", "kind": "list",
             "required": false, "constraints": [], "examples": [], "acceptance": [],
             "budget": {"max_chars": 600}}
        ],
        "constraints": [],
        "acceptance": [{"id": "A-01", "description": "每章至少一段", "severity": "error"}],
        "references": []
    })
}

fn sample() -> &'static str {
    "# 产品概览\n\nX 产品是一款……\n\n# 功能清单\n\n- 功能 A\n- 功能 B\n"
}

fn goal(spec_v: Option<Value>, sample_v: Option<&str>) -> Value {
    let mut req = json!({});
    if let Some(s) = spec_v {
        req["spec"] = s;
    }
    if let Some(s) = sample_v {
        req["sample"] = json!(s);
        req["sample_name"] = json!("sample.md");
    }
    run_ok("order-from-goal", &req)
}

fn confirm_all(p: &Value) -> Value {
    run_ok("order-proposal-edit", &json!({"proposal": p, "edits": [{"op": "confirm_all"}]}))
}

fn build(p: &Value, id: &str) -> Value {
    run_ok("order-from-proposal", &json!({"proposal": p, "id": id, "at": AT}))
}

#[test]
fn from_goal_is_deterministic_and_schema_valid() {
    let a = goal(Some(spec()), Some(sample()));
    let b = goal(Some(spec()), Some(sample()));
    assert_eq!(a, b, "同 sample+spec 两次必须逐字段一致");
    assert_eq!(a["schema"], "nf-order-proposal/1");
    let issues = schema::validate("nf-order-proposal", &a);
    assert!(issues.is_empty(), "proposal 必须过 schema: {:?}", issues);
    // proposal_digest = 除自身外 canonical sha256
    let mut body = a.clone();
    body.as_object_mut().unwrap().remove("proposal_digest");
    assert_eq!(digest_value(&body).unwrap(), a["proposal_digest"].as_str().unwrap());
    // 自带证据 → 全部 proposed（等待用户确认），不是 confirmed
    for r in a["requirements"].as_array().unwrap() {
        assert_eq!(r["status"], "proposed", "初始状态不得冒充已确认");
        assert!(r["statement"].as_str().unwrap().len() > 0);
        assert!(r["verification"].as_str().unwrap().len() > 0);
        assert!(!r["evidence"].as_array().unwrap().is_empty(), "从样张/spec 推出的 requirement 要有 evidence");
        assert!(r["path"].as_str().unwrap().starts_with('$'));
    }
    // 改 sample → 新 digest
    let c = goal(Some(spec()), Some("# 产品概览\n\n改过的内容\n\n# 功能清单\n\n- A\n"));
    assert_ne!(a["proposal_digest"], c["proposal_digest"]);
}

#[test]
fn sample_observations_have_quote_evidence_and_unknown_when_evidence_removed() {
    let p = goal(None, Some(sample()));
    assert_eq!(p["source"]["kind"], "target_sample");
    let reqs = p["requirements"].as_array().unwrap();
    assert!(reqs.iter().any(|r| r["origin"] == "observed" && r["evidence"][0]["kind"] == "quote"));
    assert!(reqs.iter().any(|r| r["statement"].as_str().unwrap().contains("2 个 H1 标题")));
    assert!(format!("{:?}", p["gaps"]).contains("missing_input"));
    // 删掉一条 evidence → 必须标 unknown（不是要求）
    let rid = reqs[0]["id"].as_str().unwrap().to_string();
    let p2 = run_ok("order-proposal-edit", &json!({
        "proposal": p,
        "edits": [{"op": "accept", "id": rid}, {"op": "set_evidence", "id": rid, "evidence": []}]
    }));
    let r2 = p2["requirements"].as_array().unwrap().iter().find(|r| r["id"] == rid).unwrap();
    assert_eq!(r2["status"], "unknown", "没有 evidence 的 requirement 只能 unknown");
    assert_ne!(p["proposal_digest"], p2["proposal_digest"]);
}

#[test]
fn spec_maps_sections_slots_acceptance_and_required_inputs_keep_null_digest() {
    let p = goal(Some(spec()), Some(sample()));
    let req_text = format!("{:?}", p["requirements"]);
    assert!(req_text.contains("SEC-01"), "章节要映射进 requirements");
    assert!(req_text.contains("SLT-01"), "slot 要映射进 requirements");
    assert!(req_text.contains("A-01"), "acceptance 要映射进 requirements");
    let slots = p["slots"].as_array().unwrap();
    assert_eq!(slots.len(), 2);
    assert_eq!(slots[0]["slot"], "SLT-01");
    assert_eq!(slots[0]["need"], "required");
    assert_eq!(slots[1]["need"], "optional");
    let inputs = p["inputs_needed"].as_array().unwrap();
    assert_eq!(inputs.len(), 2);
    for i in inputs {
        assert!(i["digest"].is_null(), "缺输入 digest 必须 null，不许编造");
        assert_eq!(i["kind"], "text");
        assert!(i["hint"].as_str().unwrap().len() > 0);
        assert!(i["why"].as_str().unwrap().contains("req:"));
        assert!(i["slot"].as_str().unwrap().len() > 0);
    }
    assert_eq!(inputs[0]["required"], true);
    assert_eq!(inputs[1]["required"], false);
    // 缺必填输入是 gap（要准备什么），但不算 conflict
    assert!(p["gaps"].as_array().unwrap().iter().any(|g| g["kind"] == "missing_input"));
}

#[test]
fn conflict_and_ambiguity_are_reported_not_silently_resolved() {
    // 标题与 spec 不一致 → conflict
    let bad = "# 完全不同的标题\n\n……\n\n# 功能清单\n\n……\n";
    let p = goal(Some(spec()), Some(bad));
    assert!(p["gaps"].as_array().unwrap().iter().any(|g| g["kind"] == "conflict"));
    assert_eq!(p["gaps"].as_array().unwrap().iter().filter(|g| g["kind"] == "conflict").count(), 1);
    // 数量不同 → conflict
    let p2 = goal(Some(spec()), Some("# 产品概览\n\n……\n"));
    assert!(p2["gaps"].as_array().unwrap().iter().any(|g| g["kind"] == "conflict"));
    // 重复标题 → ambiguous
    let p3 = goal(None, Some("# 同名\n\n甲\n\n# 同名\n\n乙\n"));
    assert!(p3["gaps"].as_array().unwrap().iter().any(|g| g["kind"] == "ambiguous"));
    // 有 conflict 时即使 confirm_all 也不能建单
    let pc = confirm_all(&p);
    let env = dispatch("order-from-proposal", &json!({"proposal": pc, "id": "po_goal-0002", "at": AT}));
    assert_eq!(env.exit, 1);
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-GOAL-007");
}

#[test]
fn candidate_paths_fit_and_select_and_map_to_recipe() {
    let mut req = json!({"sample": sample(), "sample_name": "sample.md", "spec": spec()});
    req["candidates"] = json!([
        {"kind": "recipe", "id": "rcp-long", "version": "1.2.0", "digest": "c".repeat(64),
         "form": "longform", "format": "md"},
        {"kind": "recipe", "id": "rcp-cards", "version": "1.0.0", "digest": "d".repeat(64),
         "form": "cards", "format": "md"}
    ]);
    let p = run_ok("order-from-goal", &req);
    let paths = p["candidate_paths"].as_array().unwrap();
    assert_eq!(paths.len(), 2, "多个候选都要列出，不隐藏");
    assert_eq!(paths[0]["fit"], "high");
    assert_eq!(paths[1]["fit"], "low");
    assert!(paths.iter().any(|c| c["why"].as_str().unwrap().contains("不匹配")));
    assert!(paths.iter().all(|c| c["selected"] == false));

    // 未选时 recipe = null
    let confirmed = confirm_all(&p);
    let o = build(&confirmed, "po_goal-0010");
    assert!(o["order"]["recipe"].is_null(), "未选路径 recipe=null，不假装锁做法");

    // 选择 high 的 recipe → 进 order.recipe
    let selected = run_ok("order-proposal-edit", &json!({
        "proposal": p, "edits": [{"op": "confirm_all"}, {"op": "select_path", "index": 0}]
    }));
    assert_eq!(selected["candidate_paths"][0]["selected"], true);
    let o2 = build(&selected, "po_goal-0011");
    assert_eq!(o2["order"]["recipe"]["id"], "rcp-long");
    assert_eq!(o2["order"]["recipe"]["version"], "1.2.0");
    assert_eq!(o2["order"]["recipe"]["digest"], "c".repeat(64));
    assert_eq!(o2["proposal_digest"], selected["proposal_digest"]);
}

#[test]
fn confirm_gate_and_from_proposal_creates_valid_draft_without_auto_release_or_run() {
    let p = goal(Some(spec()), Some(sample()));
    // 未确认 → NF-GOAL-005
    let env = dispatch("order-from-proposal", &json!({"proposal": p, "id": "po_goal-0001", "at": AT}));
    assert_eq!(env.exit, 1);
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-GOAL-005");

    let p2 = confirm_all(&p);
    let out = build(&p2, "po_goal-0001");
    let order = &out["order"];
    assert_eq!(order["schema"], "nf-production-order/1");
    assert_eq!(order["state"], "draft");
    assert_eq!(order["id"], "po_goal-0001");
    assert!(order["runs"].as_array().unwrap().is_empty());
    assert_eq!(order["release_digest"], Value::Null);
    assert_eq!(order["recipe"], Value::Null);
    assert_eq!(order["inputs"].as_array().unwrap().len(), 2);
    for i in order["inputs"].as_array().unwrap() {
        assert!(i["digest"].is_null() && i["uri"].is_null(), "建单不编造 digest/uri");
    }
    assert_eq!(order["targets"][0]["form"], "longform");
    assert_eq!(order["targets"][0]["required"], true);
    assert_eq!(order["intent"], "产品 X 标准说明书");
    // history 带 proposal_digest
    let hist = format!("{:?}", order["history"]);
    assert!(hist.contains("from_proposal"));
    assert!(hist.contains(p2["proposal_digest"].as_str().unwrap()));
    let check = run_ok("order-check", &json!({"order": order}));
    assert_eq!(check["valid"], true, "draft 必须合法: {check}");
    // 已建草稿仍可 order edit
    let edited = run_ok("order-edit", &json!({
        "order": order, "patch": {"title": "改过标题"}, "at": AT, "actor": "user"
    }));
    assert_eq!(edited["order"]["title"], "改过标题");
}

#[test]
fn stale_proposal_is_refused_after_source_or_spec_change() {
    let p = goal(Some(spec()), Some(sample()));
    let p2 = confirm_all(&p);
    // 同一 sample/spec → 建单成功
    let ok = run_ok("order-from-proposal", &json!({"proposal": p2, "id": "po_goal-0020", "at": AT,
        "sample": sample(), "spec": spec()}));
    assert_eq!(ok["order"]["state"], "draft");
    // 样张变了 → NF-GOAL-004
    let env = dispatch("order-from-proposal", &json!({"proposal": p2, "id": "po_goal-0021", "at": AT,
        "sample": "# 产品概览\n\n改了\n\n# 功能清单\n\n- A\n"}));
    assert_eq!(env.exit, 3);
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-GOAL-004");
    // spec 变了 → NF-GOAL-004
    let mut sp2 = spec();
    sp2["title"] = json!("另一个标题");
    let env2 = dispatch("order-from-proposal", &json!({"proposal": p2, "id": "po_goal-0022", "at": AT,
        "spec": sp2}));
    assert_eq!(env2.exit, 3);
    assert_eq!(env2.error.as_ref().unwrap()["code"], "NF-GOAL-004");
    // 手改 proposal 内容而不重算 digest → NF-GOAL-004
    let mut tampered = p2.clone();
    tampered["goal"]["statement"] = json!("篡改");
    let env3 = dispatch("order-from-proposal", &json!({"proposal": tampered, "id": "po_goal-0023", "at": AT}));
    assert_eq!(env3.exit, 3);
    assert_eq!(env3.error.as_ref().unwrap()["code"], "NF-GOAL-004");
}

#[test]
fn edits_are_user_controlled_and_rejected_rows_are_not_claimed() {
    let p = goal(Some(spec()), Some(sample()));
    let r1 = p["requirements"][0]["id"].as_str().unwrap().to_string();
    // accept 一条、reject 一条、改一条 statement
    let edited = run_ok("order-proposal-edit", &json!({
        "proposal": p,
        "edits": [
            {"op": "accept", "id": r1},
            {"op": "reject", "id": "req:2"},
            {"op": "set_requirement", "id": "req:3", "statement": "改过的陈述"}
        ]
    }));
    assert_ne!(edited["proposal_digest"], p["proposal_digest"], "改后 digest 必须变");
    assert_eq!(edited["requirements"][0]["status"], "confirmed");
    assert_eq!(edited["requirements"][1]["status"], "rejected");
    assert_eq!(edited["requirements"][2]["statement"], "改过的陈述");
    // 未全部确认 → 仍不能建单
    let env = dispatch("order-from-proposal", &json!({"proposal": edited, "id": "po_goal-0030", "at": AT}));
    assert_eq!(env.exit, 1);
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-GOAL-005");
    // confirm_all 会跳过 rejected
    let all = run_ok("order-proposal-edit", &json!({"proposal": edited, "edits": [{"op": "confirm_all"}]}));
    assert_eq!(all["requirements"][1]["status"], "rejected");
    assert_eq!(all["requirements"][0]["status"], "confirmed");
    let out = build(&all, "po_goal-0030");
    assert_eq!(out["order"]["state"], "draft");
    // 未知 edit op → NF-GOAL-006
    let env2 = dispatch("order-proposal-edit", &json!({"proposal": p, "edits": [{"op": "nope"}]}));
    assert_eq!(env2.exit, 1);
    assert_eq!(env2.error.as_ref().unwrap()["code"], "NF-GOAL-006");
}

#[test]
fn check_op_flags_digest_and_evidence_problems() {
    let p = goal(Some(spec()), Some(sample()));
    let c = run_ok("order-proposal-check", &json!({"proposal": p}));
    assert_eq!(c["ok"], true);
    assert_eq!(c["digest_ok"], true);
    assert_eq!(c["buildable"], false);
    assert!(!c["build_blockers"].as_array().unwrap().is_empty());

    let bad = p.clone();
    let mut tampered = bad.clone();
    tampered["goal"]["statement"] = json!("篡改");
    let c2 = run_ok("order-proposal-check", &json!({"proposal": tampered}));
    assert_eq!(c2["ok"], false);
    assert_eq!(c2["digest_ok"], false);
    assert!(c2["issues"].as_array().unwrap().iter().any(|i| i["code"] == "digest_mismatch"));
}

#[test]
fn errors_for_missing_evidence_bad_spec_and_empty_goal() {
    let env = dispatch("order-from-goal", &json!({}));
    assert_eq!(env.exit, 1);
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-GOAL-002");
    let mut bad = spec();
    bad["sections"] = json!([]);
    let env2 = dispatch("order-from-goal", &json!({"spec": bad}));
    assert_eq!(env2.exit, 1);
    assert_eq!(env2.error.as_ref().unwrap()["code"], "NF-GOAL-001");
    // 无 spec 的样张 → 有 structure 观测但缺槽位清单 gap，不伪造槽位
    let p = goal(None, Some(sample()));
    assert!(p["slots"].as_array().unwrap().is_empty());
    assert!(p["inputs_needed"].as_array().unwrap().is_empty());
}
