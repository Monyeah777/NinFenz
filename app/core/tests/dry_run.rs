//! V6-02 S1：nf-dry-run/1 纯核心模型（slots/source/producers/blocking/digest）与 S3 同源对照。

#[path = "common/mod.rs"]
mod common;

use common::*;
use nf_app_core::canonical::digest_value;
use nf_app_core::production_order as po;
use nf_app_core::schema;
use serde_json::{json, Value};

const AT: &str = "2026-12-15T16:00:00+08:00";
const D1: &str = "1111111111111111111111111111111111111111111111111111111111111111";

fn plan(slots: &[&str], steps: Vec<Value>) -> Value {
    json!({
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a44dc15364204a80fe80e9039455cc1608281820fe2b24f1e5233ade6af1dd5"},
        "steps": steps,
        "modules": [{"id": "mod-outline", "version": "1.0.0"}],
        "assets": [],
        "slots": slots,
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a".repeat(64), "parent_digest": "", "revision": 0, "author": "ai"},
        "digest": "3fdba35f04dc8c462986c992bcf875546257113072a909c162f7e470e581e278"
    })
}

fn step_module(id: &str, node: &str, inputs: &[&str], outputs: &[&str]) -> Value {
    json!({"id": id, "node": node, "stage": "N01", "executor": "module", "module": "mod-outline",
           "weight": 40, "inputs": inputs, "outputs": outputs})
}

fn step_gate(id: &str, node: &str, inputs: &[&str], outputs: &[&str], prompt: &str) -> Value {
    json!({"id": id, "node": node, "stage": "N01", "executor": "gate", "weight": 10,
           "inputs": inputs, "outputs": outputs, "gate": {"prompt": prompt, "block_on": "always"}})
}

fn draft_with(inputs: Value) -> Value {
    let doc = po::new_draft("po_test-0001", "干跑测试单", AT).unwrap();
    if inputs.is_null() { doc } else { po::edit_draft(doc, &json!({"inputs": inputs}), AT, "user").unwrap() }
}

fn released(inputs: Value) -> Value {
    let doc = draft_with(inputs);
    let patch = json!({
        "recipe": {"id": "creator-pack", "version": "1.2.0", "digest": "b".repeat(64)},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": true}]
    });
    let doc = po::edit_draft(doc, &patch, AT, "user").unwrap();
    po::release(doc, AT, "user").unwrap()
}

fn dry(order: &Value, plan: &Value) -> Value {
    run_ok("assemble-dry-run", &json!({"order": order, "plan": plan}))
}

#[test]
fn dry_run_lists_all_slot_blockers_at_once() {
    // 3 个缺槽 + 1 个 null digest + 1 个正常绑定：缺件一次列全（不半路停）。
    let p = plan(&["SLT-01", "SLT-02", "SLT-03", "SLT-04", "SLT-05"], vec![
        step_module("S01", "N02", &["SLT-01"], &["outline"]),
    ]);
    let inputs = json!([
        {"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"},
        {"slot": "SLT-02", "uri": "b.md", "digest": null, "kind": "file"}
    ]);
    let order = draft_with(inputs);
    let out = dry(&order, &p);
    assert_eq!(out["schema"], "nf-dry-run/1");
    assert_eq!(out["verdict"], "blocked");
    let blocking = out["blocking"].as_array().unwrap();
    assert_eq!(blocking.len(), 4, "应一次列出 4 条（1 pending + 3 missing）：{blocking:?}");
    let codes: Vec<&str> = blocking.iter().map(|b| b["code"].as_str().unwrap()).collect();
    assert_eq!(codes.iter().filter(|c| **c == "NF-DRY-002").count(), 1);
    assert_eq!(codes.iter().filter(|c| **c == "NF-DRY-001").count(), 3);
    for i in 0..blocking.len() {
        assert!(blocking[i]["path"].as_str().unwrap().starts_with("$.slots["));
        assert!(!blocking[i]["message"].as_str().unwrap().is_empty());
        assert!(!blocking[i]["fix"].as_str().unwrap().is_empty());
    }
    let slots = out["slots"].as_array().unwrap();
    assert_eq!(slots.len(), 5, "每个 plan slot 恰好一条");
    let names: Vec<&str> = slots.iter().map(|s| s["slot"].as_str().unwrap()).collect();
    assert_eq!(names, vec!["SLT-01", "SLT-02", "SLT-03", "SLT-04", "SLT-05"]);
    assert_eq!(slots[0]["status"], "bound");
    assert_eq!(slots[0]["source"]["ref"], "$.inputs[0]");
    assert_eq!(slots[0]["source"]["digest"], D1);
    assert_eq!(slots[1]["status"], "pending");
    for i in [1usize, 2, 3, 4] {
        assert!(slots[i]["source"].is_null());
        assert!(!slots[i]["reason"].as_str().unwrap().is_empty(), "非 bound 槽必须给理由");
    }
    for i in [2usize, 3, 4] { assert_eq!(slots[i]["status"], "missing"); }
    assert_eq!(out["summary"]["slots_total"], 5);
    assert_eq!(out["summary"]["slots_bound"], 1);
    assert_eq!(out["summary"]["slots_missing"], 4);
}

#[test]
fn dry_run_ready_has_source_producers_and_gate_would_gate() {
    let p = plan(&["SLT-01"], vec![
        step_module("S01", "N02", &["SLT-01"], &["SLT-01"]),
        step_gate("S02", "N03", &["SLT-01"], &["SLT-01"], "确认可用？"),
    ]);
    let inputs = json!([{"slot": "SLT-01", "uri": "brief.md", "digest": D1, "kind": "file"}]);
    let order = draft_with(inputs);
    let out = dry(&order, &p);
    assert_eq!(out["verdict"], "ready", "draft 可干跑，给 warning 不阻断：{:?}", out["blocking"]);
    assert!(out["blocking"].as_array().unwrap().is_empty());
    let s = &out["slots"][0];
    assert_eq!(s["status"], "bound");
    assert_eq!(s["source"]["kind"], "order.input");
    assert_eq!(s["source"]["slot"], "SLT-01");
    assert_eq!(s["source"]["uri"], "brief.md");
    assert_eq!(s["producers"][0], "S01", "producers 只列 plan 声明会产它的 step");
    assert!(!s["candidates"].as_array().unwrap().is_empty());
    let steps = out["steps"].as_array().unwrap();
    assert_eq!(steps.len(), 2);
    assert_eq!(steps[0]["decision"], "would_run");
    assert_eq!(steps[0]["would_artifact_digest"].as_str().unwrap().len(), 64);
    assert_eq!(steps[1]["decision"], "would_gate");
    assert_eq!(steps[1]["would_artifact_digest"], Value::Null);
    assert_eq!(steps[1]["gate"]["prompt"], "确认可用？");
    assert_eq!(out["gates"].as_array().unwrap().len(), 1);
    assert_eq!(out["gates"][0]["step"], "S02");
    for st in steps { assert!(st.get("status").is_none(), "干跑里没有 status=done"); }
    let warnings = out["warnings"].as_array().unwrap();
    assert!(warnings.iter().any(|w| w["code"] == "NF-DRY-W01" && w["path"] == "$.steps[0]"));
    assert!(warnings.iter().any(|w| w["code"] == "NF-DRY-W03"), "draft warning");
    assert_eq!(out["summary"]["would_run"], 1);
    assert_eq!(out["summary"]["would_gate"], 1);
}

#[test]
fn dry_run_digest_is_deterministic_and_covers_whole_object() {
    let p = plan(&["SLT-01"], vec![step_module("S01", "N02", &["SLT-01"], &["outline"])]);
    let order = draft_with(json!([{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}]));
    let a = dry(&order, &p);
    let b = dry(&order, &p);
    assert_eq!(a, b, "同 order+plan 两次干跑必须逐字段一致");
    let mut without = a.clone();
    let claimed = without.as_object_mut().unwrap().remove("dry_run_digest").unwrap();
    assert_eq!(digest_value(&without).unwrap(), claimed.as_str().unwrap());
    let issues = schema::validate("nf-dry-run", &a);
    assert!(issues.is_empty(), "干跑结果必须过 nf-dry-run schema：{issues:?}");
}

#[test]
fn dry_run_digest_changes_when_order_plan_or_input_changes() {
    let p = plan(&["SLT-01"], vec![step_module("S01", "N02", &["SLT-01"], &["outline"])]);
    let order = released(json!([{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}]));
    let base = dry(&order, &p);
    assert_eq!(base["verdict"], "ready");
    // 输入 digest 变 → order.canonical_digest 变 → digest 变。
    let o2 = released(json!([{"slot": "SLT-01", "uri": "a.md", "digest": "2".repeat(64), "kind": "file"}]));
    let d2 = dry(&o2, &p);
    assert_ne!(base["dry_run_digest"], d2["dry_run_digest"]);
    assert_ne!(base["order_ref"]["canonical_digest"], d2["order_ref"]["canonical_digest"]);
    // plan 变 → plan_digest 变 → digest 变。
    let mut p2 = p.clone();
    p2["steps"][0]["weight"] = json!(41);
    let d3 = dry(&order, &p2);
    assert_ne!(base["plan_digest"], d3["plan_digest"]);
    assert_ne!(base["dry_run_digest"], d3["dry_run_digest"]);
    // order revision 变 → order_ref 变 → digest 变。
    let revised = po::revise(order.clone(), Some(1), AT, "user").unwrap();
    let d4 = dry(&revised, &p);
    assert_ne!(base["order_ref"]["revision"], d4["order_ref"]["revision"]);
    assert_ne!(base["dry_run_digest"], d4["dry_run_digest"]);
}

#[test]
fn dry_run_rejects_invalid_plan_with_json_pointer() {
    let order = draft_with(json!([]));
    let mut bad = plan(&[], vec![step_module("S01", "N02", &["x"], &["y"])]);
    bad["steps"][0].as_object_mut().unwrap().remove("executor");
    let env = run_err("assemble-dry-run", &json!({"order": order, "plan": bad}), 1, "NF-DRY-006");
    let path = env.error.as_ref().unwrap()["path"].as_str().unwrap();
    assert!(path.starts_with("$.steps[0]"), "错步要指到 JSON Pointer：{path}");
    assert!(env.result.is_some(), "exit 1 必须带 nf-validate-report，不是半份干跑结果");
    assert_eq!(env.result.as_ref().unwrap()["schema"], "nf-validate-report/1");

    let mut wrong = plan(&[], vec![step_module("S01", "N02", &["x"], &["y"])]);
    wrong["schema"] = json!("nf-assembly-plan/1");
    let env2 = run_err("assemble-dry-run", &json!({"order": order, "plan": wrong}), 1, "NF-DRY-006");
    assert_eq!(env2.error.as_ref().unwrap()["path"], "$.schema");
}

#[test]
fn dry_run_does_not_write_or_mutate_order() {
    let dir = tmpdir("dry_run_nowrite");
    let before = {
        let p = plan(&["SLT-01"], vec![step_module("S01", "N02", &["SLT-01"], &["outline"])]);
        let order = draft_with(json!([{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}]));
        let order_before = canon(&order);
        let out = dry(&order, &p);
        assert_eq!(out["verdict"], "ready");
        assert_eq!(order_before, canon(&order), "干跑不得改 order");
        assert!(!dir.join("run.json").exists());
        std::fs::read_dir(&dir).unwrap().count()
    };
    assert_eq!(before, 0, "干跑不得在 run_dir 写任何东西（目录仍为空）");
}

#[test]
fn dry_run_artifact_digest_matches_real_run_steps() {
    let p = plan(&["SLT-01"], vec![
        step_module("S01", "N02", &["SLT-01"], &["outline"]),
        step_gate("S02", "N03", &["outline"], &["outline"], "确认？"),
    ]);
    let order = released(json!([{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}]));
    let dr = dry(&order, &p);
    assert_eq!(dr["verdict"], "ready");
    let dir = tmpdir("dry_run_same_path");
    let state = run_ok("assemble-run", &json!({"plan": p, "mode": "all", "run_dir": pstr(&dir)}));
    assert_eq!(state["status"], "awaiting_gate");
    let ds = dr["steps"].as_array().unwrap();
    let rs = state["steps"].as_array().unwrap();
    assert_eq!(ds.len(), rs.len());
    for i in 0..ds.len() {
        assert_eq!(ds[i]["id"], rs[i]["id"], "步骤顺序必须一致");
        assert_eq!(ds[i]["executor"], rs[i]["executor"]);
        let dry_gate = ds[i]["decision"] == "would_gate";
        assert_eq!(dry_gate, rs[i]["executor"] == "gate", "gate 位置一致");
        if !dry_gate && rs[i]["status"] == "done" {
            assert_eq!(ds[i]["would_artifact_digest"], rs[i]["artifact_digest"], "预测与真实 artifact_digest 对得上");
        }
    }
    // compare op：同 run 对照 match=true；改坏 artifact_digest 后列出 divergence。
    let cmp = run_ok("dry-run-compare", &json!({"dry_run": dr, "run": state}));
    assert_eq!(cmp["schema"], "nf-dry-run-compare/1");
    assert_eq!(cmp["match"], true, "同 plan 的干跑与 run 应 match：{cmp}");
    let mut bad = state.clone();
    bad["steps"][0]["artifact_digest"] = json!("0".repeat(64));
    let cmp2 = run_ok("dry-run-compare", &json!({"dry_run": dr, "run": bad}));
    assert_eq!(cmp2["match"], false);
    assert!(cmp2["divergences"].as_array().unwrap().iter().any(|d| d["kind"] == "artifact_digest_mismatch"));
}

#[test]
fn assemble_run_carries_optional_preflight_digest_only_when_given() {
    let p = plan(&[], vec![step_module("S01", "N02", &["x"], &["y"])]);
    let dir = tmpdir("dry_run_preflight");
    let state = run_ok("assemble-run", &json!({"plan": p, "mode": "all", "run_dir": pstr(&dir),
                                               "preflight_digest": "a".repeat(64)}));
    assert_eq!(state["preflight_digest"], "a".repeat(64));
    let disk: Value = serde_json::from_slice(&std::fs::read(dir.join("run.json")).unwrap()).unwrap();
    assert_eq!(disk["preflight_digest"], "a".repeat(64));
    assert!(schema::validate("nf-run-state", &disk).is_empty());
    let dir2 = tmpdir("dry_run_no_preflight");
    let state2 = run_ok("assemble-run", &json!({"plan": p, "mode": "all", "run_dir": pstr(&dir2)}));
    assert!(state2.get("preflight_digest").is_none(), "不带 from-dry-run 时旧形状不变");
}

#[test]
fn legacy_dry_run_mode_is_removed_and_writes_nothing() {
    let dir = tmpdir("dry_run_legacy");
    let target = dir.join("would-be");
    let env = run_err("assemble-run", &json!({"plan": plan(&[], vec![step_module("S01", "N02", &["x"], &["y"])]),
                                    "mode": "dry_run", "run_dir": pstr(&target)}), 2, "NF-E-003");
    assert!(env.result.is_none());
    assert!(!target.exists(), "旧 dry_run 模式已删除，不得建 run_dir");
}

#[test]
fn dry_run_candidate_order_is_deterministic_and_explained() {
    // 无绑定输入：候选来自两个 step，按 plan 顺序稳定列出（plan.step [0] → [1]）。
    let p = plan(&["SLT-01"], vec![
        step_module("S01", "N02", &["a"], &["SLT-01"]),
        step_module("S02", "N03", &["b"], &["SLT-01"]),
    ]);
    let order = draft_with(json!([]));
    let out = dry(&order, &p);
    let slot = &out["slots"][0];
    assert_eq!(slot["status"], "candidate");
    let cands = slot["candidates"].as_array().unwrap();
    assert_eq!(cands.len(), 2);
    assert_eq!(cands[0]["kind"], "plan.step");
    assert_eq!(cands[0]["ref"], "$.steps[0]");
    assert_eq!(cands[1]["ref"], "$.steps[1]");
    assert!(cands.iter().all(|c| !c["why"].as_str().unwrap().is_empty()));
    assert_eq!(slot["producers"], json!(["S01", "S02"]));
    assert!(slot["source"].is_null());
    assert_eq!(out["verdict"], "blocked");
    assert_eq!(dry(&order, &p), out, "候选顺序必须稳定可复算");

    // 有绑定输入时 source 单独进 source；候选按 plan.asset → plan.step 列出（不再重复自己）。
    let mut p2 = p.clone();
    p2["assets"] = json!([{"key": "SLT-01", "digest": "c".repeat(64)}]);
    let order2 = draft_with(json!([{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}]));
    let out2 = dry(&order2, &p2);
    let s2 = &out2["slots"][0];
    assert_eq!(s2["status"], "bound");
    let kinds: Vec<&str> = s2["candidates"].as_array().unwrap().iter()
        .map(|c| c["kind"].as_str().unwrap()).collect();
    assert_eq!(kinds, vec!["plan.asset", "plan.step", "plan.step"], "已绑定源的输入不进 candidates（它是 source，不是“还有谁”）");
}