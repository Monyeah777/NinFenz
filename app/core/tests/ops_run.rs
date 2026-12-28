//! 0.4 P1 执行器：run / resume / rollback / inspect 的状态机判据。
//!
//! 覆盖包 §5 的四条硬验收：
//! - 30 步图跑到底（用 3 步图等价验证编排；步数上限另测）；
//! - dry-run 零写盘（目录不存在、事后也不存在）；
//! - 回滚后目录逐字节一致（含 journal，因为 journal 由状态派生）；
//! - gate 阻塞必须人显式确认（NF-ASM-009）；计划变更下游 stale（NF-ASM-011）。

#[path = "common/mod.rs"]
mod common;

use common::*;
use nf_app_core::schema;
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::path::Path;

fn plan(with_gate: bool) -> Value {
    let mut steps = vec![
        json!({"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
               "module": "mod-outline", "weight": 40, "inputs": ["text"], "outputs": ["outline"]}),
        json!({"id": "S02", "node": "N03", "stage": "N01", "executor": "operation",
               "weight": 20, "inputs": ["outline"], "outputs": ["prompt"],
               "effects": [{"kind": "none"}]}),
    ];
    if with_gate {
        steps.push(
            json!({"id": "S03", "node": "N04", "stage": "N01", "executor": "gate",
                          "weight": 10, "inputs": ["prompt"], "outputs": ["prompt"],
                          "gate": {"prompt": "确认提示词可用？", "block_on": "always"}}),
        );
    }
    json!({
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0",
                     "digest": "4a44dc15364204a80fe80e9039455cc1608281820fe2b24f1e5233ade6af1dd5"},
        "steps": steps,
        "modules": [{"id": "mod-outline", "version": "1.0.0"}],
        "assets": [],
        "slots": [],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a".repeat(64), "parent_digest": "",
                       "revision": 0, "author": "ai"},
        "digest": "3fdba35f04dc8c462986c992bcf875546257113072a909c162f7e470e581e278"
    })
}

fn plan_n(n: usize) -> Value {
    let steps: Vec<Value> = (1..=n)
        .map(|i| {
            json!({"id": format!("S{i:02}"), "node": format!("N{i:02}"), "stage": "N01",
                   "executor": "module", "module": format!("m{i}"), "weight": 1,
                   "inputs": [format!("in{i}")], "outputs": [format!("out{i}")]})
        })
        .collect();
    json!({
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo30", "version": "2.0.0", "digest": "b".repeat(64)},
        "steps": steps,
        "modules": [], "assets": [], "slots": [],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 1},
        "provenance": {"graph_digest": "a".repeat(64), "parent_digest": "",
                       "revision": 0, "author": "ai"},
        "digest": "c".repeat(64)
    })
}

fn artifacts(root: &Path) -> BTreeMap<String, Vec<u8>> {
    snapshot(root)
        .into_iter()
        .filter(|(k, _)| k.ends_with("artifact.json"))
        .collect()
}

fn snapshot(root: &Path) -> BTreeMap<String, Vec<u8>> {
    let mut out = BTreeMap::new();
    fn walk(dir: &Path, base: &Path, out: &mut BTreeMap<String, Vec<u8>>) {
        let Ok(rd) = std::fs::read_dir(dir) else {
            return;
        };
        for e in rd.flatten() {
            let p = e.path();
            if p.is_dir() {
                walk(&p, base, out);
            } else {
                let rel = p
                    .strip_prefix(base)
                    .unwrap()
                    .to_string_lossy()
                    .replace('\\', "/");
                out.insert(rel, std::fs::read(&p).unwrap());
            }
        }
    }
    walk(root, root, &mut out);
    out
}

fn run_dir_str(dir: &Path) -> String {
    dir.to_string_lossy().to_string()
}

fn draft_order() -> Value {
    nf_app_core::production_order::new_draft(
        "po_test-0001",
        "run test order",
        "2026-12-15T16:00:00+08:00",
    )
    .expect("draft")
}

#[test]
fn run_all_completes_and_writes_checkpoints() {
    let dir = tmpdir("run_all");
    let r = run_ok(
        "assemble-run",
        &json!({"plan": plan(false),
                                           "mode": "all", "run_dir": run_dir_str(&dir)}),
    );
    assert_eq!(r["status"], "completed");
    assert_eq!(r["steps"][0]["status"], "done");
    assert_eq!(r["steps"][1]["status"], "done");
    assert!(dir.join("run.json").is_file());
    assert!(dir.join("plan.json").is_file());
    assert!(dir.join("S01/artifact.json").is_file());
    assert!(dir.join(".journal").is_file());
}

#[test]
fn dry_run_writes_nothing() {
    let dir = tmpdir("run_dry");
    let target = dir.join("would-be-run");
    let before = snapshot(&dir);
    run_err(
        "assemble-run",
        &json!({"plan": plan(false), "mode": "dry_run",
                                           "run_dir": run_dir_str(&target)}),
        2,
        "NF-E-003",
    );
    let after = snapshot(&dir);
    assert_eq!(before, after, "dry_run 不得写任何文件");
    assert!(!target.exists(), "dry_run 不得创建 run_dir");
}

#[test]
fn run_until_then_resume() {
    let dir = tmpdir("run_until");
    let r = run_ok(
        "assemble-run",
        &json!({"plan": plan(false), "mode": "until",
                                           "until": "S01", "run_dir": run_dir_str(&dir)}),
    );
    assert_eq!(r["status"], "stopped");
    assert_eq!(r["next"], "S02");
    assert_eq!(r["steps"][1]["status"], "pending");
    let r2 = run_ok("assemble-resume", &json!({"run_dir": run_dir_str(&dir)}));
    assert_eq!(r2["status"], "completed");
    assert!(dir.join("S02/artifact.json").is_file());
}

#[test]
fn gate_blocks_until_human_confirms() {
    let dir = tmpdir("run_gate");
    let r = run_ok(
        "assemble-run",
        &json!({"plan": plan(true), "mode": "all",
                                           "run_dir": run_dir_str(&dir)}),
    );
    assert_eq!(r["status"], "awaiting_gate");
    assert_eq!(r["next"], "S03");
    assert_eq!(r["gate"]["block_on"], "always");
    // 无 confirm_gate → NF-ASM-009
    let env = dispatch("assemble-resume", &json!({"run_dir": run_dir_str(&dir)}));
    assert_eq!(env.exit, 1);
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-ASM-009");
    // 显式确认 → 继续并完成
    let r2 = run_ok(
        "assemble-resume",
        &json!({"run_dir": run_dir_str(&dir),
                                               "confirm_gate": true}),
    );
    assert_eq!(r2["status"], "completed");
    let marker = std::fs::read_to_string(dir.join("S03/gate.json")).unwrap();
    assert!(marker.contains("\"confirmed\":true"), "{marker}");
}

#[test]
fn rollback_restores_checkpoint_bytes() {
    let dir = tmpdir("run_rollback");
    run_ok(
        "assemble-run",
        &json!({"plan": plan(false), "mode": "until",
                                   "until": "S01", "run_dir": run_dir_str(&dir)}),
    );
    let checkpoint = snapshot(&dir);
    run_ok("assemble-resume", &json!({"run_dir": run_dir_str(&dir)}));
    assert!(dir.join("S02/artifact.json").is_file());
    run_ok(
        "assemble-rollback",
        &json!({"run_dir": run_dir_str(&dir), "to": "S01"}),
    );
    assert!(!dir.join("S02").exists(), "回滚应删除 S02 产物");
    assert_eq!(
        snapshot(&dir),
        checkpoint,
        "回滚后目录必须与 S01 检查点逐字节一致"
    );
}

#[test]
fn plan_change_marks_downstream_stale() {
    let dir = tmpdir("run_stale");
    run_ok(
        "assemble-run",
        &json!({"plan": plan(false), "mode": "all",
                                   "run_dir": run_dir_str(&dir)}),
    );
    let mut changed = plan(false);
    changed["steps"][0]["inputs"] = json!(["text-v2"]);
    let env = dispatch(
        "assemble-resume",
        &json!({"run_dir": run_dir_str(&dir),
                                                  "plan": changed}),
    );
    assert_eq!(env.exit, 1);
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-ASM-011");
    let msg = env.error.unwrap()["message"].as_str().unwrap().to_string();
    assert!(msg.contains("S01") && msg.contains("S02"), "{msg}");
    // recompute=true → 重算并完成
    let r = run_ok(
        "assemble-resume",
        &json!({"run_dir": run_dir_str(&dir),
                                              "plan": changed, "recompute": true}),
    );
    assert_eq!(r["status"], "completed");

    let env2 = dispatch(
        "assemble-resume",
        &json!({"run_dir": run_dir_str(&dir),
                                                   "plan": changed}),
    );
    assert_eq!(env2.error.as_ref().unwrap()["code"], "NF-ASM-011");
}

#[test]
fn inspect_is_read_only_summary() {
    let dir = tmpdir("run_inspect");
    run_ok(
        "assemble-run",
        &json!({"plan": plan(false), "mode": "all",
                                   "run_dir": run_dir_str(&dir)}),
    );
    let before = snapshot(&dir);
    let r = run_ok("assemble-inspect", &json!({"run_dir": run_dir_str(&dir)}));
    assert_eq!(r["status"], "completed");
    assert_eq!(r["steps_done"], 2);
    assert_eq!(r["steps_total"], 2);
    assert_eq!(r["plan_digest"].as_str().unwrap().len(), 64);
    assert_eq!(snapshot(&dir), before, "inspect 不得改目录");
}

#[test]
fn run_rejects_v1_plan() {
    let env = dispatch(
        "assemble-run",
        &json!({"plan": {"schema": "nf-assembly-plan/1",
                                                        "steps": []},
                                               "mode": "all", "run_dir": "x"}),
    );
    assert_eq!(env.exit, 1);
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-ASM-008");
}

#[test]
fn thirty_steps_resume_matches_fresh_run() {
    let fresh = tmpdir("run30_fresh");
    let interrupted = tmpdir("run30_int");
    let p = plan_n(30);
    run_ok(
        "assemble-run",
        &json!({"plan": p, "mode": "all",
                                   "run_dir": run_dir_str(&fresh)}),
    );
    // 模拟「跑到第 15 步进程被杀」：用 until 停在第 15 步，再起新进程 resume。
    run_ok(
        "assemble-run",
        &json!({"plan": p, "mode": "until", "until": "S15",
                                   "run_dir": run_dir_str(&interrupted)}),
    );
    let r = run_ok(
        "assemble-resume",
        &json!({"run_dir": run_dir_str(&interrupted)}),
    );
    assert_eq!(r["status"], "completed");
    assert_eq!(r["steps"].as_array().unwrap().len(), 30);
    assert!(interrupted.join("S30/artifact.json").is_file());
    assert_eq!(
        artifacts(&interrupted),
        artifacts(&fresh),
        "中断后 resume 的每步产物必须与一次跑到底逐字节一致"
    );
}

#[test]
fn assemble_run_rejects_unimplemented_granularity() {
    let mut p = plan(false);
    p["granularity"] = json!({"module": true, "paragraph": true, "slot": false});
    run_err(
        "assemble-dry-run",
        &json!({"order": draft_order(), "plan": p}),
        3,
        "NF-ASM-013",
    );

    let mut p2 = plan(false);
    p2["granularity"] = json!({"module": true, "paragraph": false, "slot": true});
    run_err(
        "assemble-dry-run",
        &json!({"order": draft_order(), "plan": p2}),
        3,
        "NF-ASM-013",
    );
}

#[test]
fn assemble_run_accepts_module_only_granularity() {
    let mut p = plan(false);
    p["granularity"] = json!({"module": true, "paragraph": false, "slot": false});
    run_ok(
        "assemble-dry-run",
        &json!({"order": draft_order(), "plan": p}),
    );
}

// --- B3：run.json 是正式契约（app/schema/nf-run-state.schema.json） ---

#[test]
fn run_json_matches_run_state_schema() {
    let dir = tmpdir("run_schema");
    run_ok(
        "assemble-run",
        &json!({"plan": plan(false), "mode": "all",
                                   "run_dir": pstr(&dir)}),
    );
    let state: Value = serde_json::from_slice(&std::fs::read(dir.join("run.json")).unwrap())
        .expect("run.json 是 JSON");
    let issues = schema::validate("nf-run-state", &state);
    assert!(issues.is_empty(), "run.json 应过 nf-run-state：{issues:?}");
    assert_eq!(state["status"], "completed");

    // gate 停在中间的状态同样必须合法（awaiting_gate 是正式枚举值，不是特例）。
    let gate_dir = tmpdir("run_schema_gate");
    run_ok(
        "assemble-run",
        &json!({"plan": plan(true), "mode": "all",
                                   "run_dir": pstr(&gate_dir)}),
    );
    let gate_state: Value =
        serde_json::from_slice(&std::fs::read(gate_dir.join("run.json")).unwrap()).unwrap();
    assert_eq!(gate_state["status"], "awaiting_gate");
    let issues = schema::validate("nf-run-state", &gate_state);
    assert!(issues.is_empty(), "gate 状态应过 nf-run-state：{issues:?}");
}

#[test]
fn corrupt_run_json_is_rejected_on_read() {
    let dir = tmpdir("run_corrupt");
    run_ok(
        "assemble-run",
        &json!({"plan": plan(false), "mode": "all",
                                   "run_dir": pstr(&dir)}),
    );
    let path = dir.join("run.json");
    let mut state: Value = serde_json::from_slice(&std::fs::read(&path).unwrap()).unwrap();
    // 手改成「不存在的 status」：既不是 stopped/awaiting_gate/completed。
    state["status"] = json!("done");
    std::fs::write(&path, serde_json::to_vec(&state).unwrap()).unwrap();

    let env = dispatch("assemble-inspect", &json!({"run_dir": pstr(&dir)}));
    assert_eq!(env.exit, 3, "{env:?}");
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-E-002");

    let env = dispatch("assemble-resume", &json!({"run_dir": pstr(&dir)}));
    assert_eq!(env.exit, 3, "{env:?}");
    assert_eq!(env.error.unwrap()["code"], "NF-E-002");
}

#[test]
fn run_json_is_byte_identical_across_dirs() {
    let a = tmpdir("run_det_a");
    let b = tmpdir("run_det_b");
    run_ok(
        "assemble-run",
        &json!({"plan": plan(true), "mode": "all",
                                   "run_dir": pstr(&a)}),
    );
    run_ok(
        "assemble-run",
        &json!({"plan": plan(true), "mode": "all",
                                   "run_dir": pstr(&b)}),
    );
    assert_eq!(
        std::fs::read(a.join("run.json")).unwrap(),
        std::fs::read(b.join("run.json")).unwrap(),
        "同输入两次运行的 run.json 必须逐字节一致（无时间戳/无绝对路径）"
    );
}

#[test]
fn dry_run_needs_no_run_dir() {
    // V6-02：旧 assemble-run --mode dry_run 已删除（干跑走 assemble-dry-run）；不能再拿它当预演。
    run_err(
        "assemble-run",
        &json!({"plan": plan(false), "mode": "dry_run"}),
        2,
        "NF-E-003",
    );
}

#[test]
fn plan_shape_violations_are_nf_asm_008() {
    let mut no_pipeline = plan(false);
    no_pipeline.as_object_mut().unwrap().remove("pipeline");
    run_err(
        "assemble-run",
        &json!({"plan": no_pipeline, "mode": "all"}),
        1,
        "NF-ASM-008",
    );

    let mut no_executor = plan(false);
    no_executor["steps"][1]
        .as_object_mut()
        .unwrap()
        .remove("executor");
    run_err(
        "assemble-run",
        &json!({"plan": no_executor, "mode": "all"}),
        1,
        "NF-ASM-008",
    );

    let mut bad_id = plan(false);
    bad_id["steps"][0]["id"] = json!("step-1");
    run_err(
        "assemble-run",
        &json!({"plan": bad_id, "mode": "all"}),
        1,
        "NF-ASM-008",
    );
}

#[test]
fn stale_recompute_reuses_unchanged_prefix_artifacts() {
    let dir = tmpdir("run_stale_partial");
    run_ok(
        "assemble-run",
        &json!({"plan": plan(false), "mode": "all", "run_dir": run_dir_str(&dir)}),
    );
    let before = artifacts(&dir);
    let s01_mtime = std::fs::metadata(dir.join("S01/artifact.json")).unwrap().modified().unwrap();
    let mut changed = plan(false);
    changed["steps"][1]["inputs"] = json!(["outline-v2"]);
    let stale_env = dispatch(
        "assemble-resume",
        &json!({"run_dir": run_dir_str(&dir), "plan": changed}),
    );
    assert_eq!(stale_env.error.as_ref().unwrap()["code"], "NF-ASM-011");
    let msg = stale_env.error.unwrap()["message"].as_str().unwrap().to_string();
    assert!(msg.contains("S02") && !msg.contains("S01"), "{msg}");
    run_ok(
        "assemble-resume",
        &json!({"run_dir": run_dir_str(&dir), "plan": changed, "recompute": true}),
    );
    let after = artifacts(&dir);
    assert_eq!(before.get("S01/artifact.json"), after.get("S01/artifact.json"), "unchanged prefix artifact bytes");
    assert_eq!(s01_mtime, std::fs::metadata(dir.join("S01/artifact.json")).unwrap().modified().unwrap(), "unchanged prefix artifact must not be rewritten");
    assert_ne!(before.get("S02/artifact.json"), after.get("S02/artifact.json"), "stale suffix artifact must be regenerated");
}

#[test]
fn stale_recompute_skips_unrelated_later_branch() {
    let dir = tmpdir("run_stale_independent");
    let mut plan_all = plan(false);
    plan_all["steps"].as_array_mut().unwrap().push(json!({
        "id": "S03", "node": "N05", "stage": "N01", "executor": "operation",
        "weight": 10, "inputs": ["other"], "outputs": ["spare"],
        "effects": [{"kind": "none"}]
    }));
    run_ok("assemble-run", &json!({"plan": plan_all, "mode": "all", "run_dir": run_dir_str(&dir)}));
    let before = artifacts(&dir);
    let s03_mtime = std::fs::metadata(dir.join("S03/artifact.json")).unwrap().modified().unwrap();
    let mut changed = plan_all.clone();
    changed["steps"][0]["inputs"] = json!(["text-v2"]);
    let env = dispatch("assemble-resume", &json!({"run_dir": run_dir_str(&dir), "plan": changed}));
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-ASM-011");
    let msg = env.error.unwrap()["message"].as_str().unwrap().to_string();
    assert!(msg.contains("S01") && msg.contains("S02"), "{msg}");
    assert!(!msg.contains("S03"), "independent branch must not be stale: {msg}");
    let done = run_ok("assemble-resume", &json!({"run_dir": run_dir_str(&dir), "plan": changed, "recompute": true}));
    assert_eq!(done["status"], "completed");
    let after = artifacts(&dir);
    assert_eq!(before.get("S03/artifact.json"), after.get("S03/artifact.json"), "independent later artifact bytes");
    assert_eq!(s03_mtime, std::fs::metadata(dir.join("S03/artifact.json")).unwrap().modified().unwrap(), "independent later artifact must not be rewritten");
}
