//! C3 后端切片：`plan-replace` 的三方合并判据。
//!
//! 三条规则必须可复算：
//! - 下层未改 → 跟随重编译结果；
//! - 人改过且重编译没动它 → 保留；
//! - 两边都改 → 不静默取一边，报 NF-ASM-014，由 decisions 裁决。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::{json, Value};

fn step(id: &str, module: &str, inputs: &[&str], outputs: &[&str]) -> Value {
    json!({
        "id": id,
        "node": "N".to_string() + &id[1..],
        "stage": "N01",
        "executor": "module",
        "module": module,
        "weight": 10,
        "inputs": inputs,
        "outputs": outputs
    })
}

fn plan(steps: Vec<Value>) -> Value {
    json!({
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "a".repeat(64)},
        "steps": steps,
        "modules": [{"id": "mod-a", "version": "1.0.0"}],
        "assets": [],
        "slots": [],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "granularity": {"module": true, "paragraph": false, "slot": false},
        "provenance": {"graph_digest": "b".repeat(64), "parent_digest": "",
                       "revision": 0, "author": "ai"},
        "digest": "c".repeat(64)
    })
}

fn base_plan() -> Value {
    plan(vec![
        step("S01", "mod-a", &["text"], &["outline"]),
        step("S02", "mod-a", &["outline"], &["draft"]),
        step("S03", "mod-a", &["draft"], &["final"]),
    ])
}

fn replaced_plan() -> Value {
    // 替换 S01 的模块，并把下游 S02/S03 的 inputs 跟着重编译（模拟参数变化）。
    plan(vec![
        step("S01", "mod-b", &["text"], &["outline"]),
        step("S02", "mod-a", &["outline2"], &["draft"]),
        step("S03", "mod-a", &["draft"], &["final"]),
    ])
}

#[test]
fn unedited_downstream_follows_new_plan() {
    let out = run_ok(
        "plan-replace",
        &json!({"old": base_plan(), "new": replaced_plan()}),
    );
    assert_eq!(out["schema"], "nf-plan-replace/1");
    let merged = &out["plan"];
    assert_eq!(merged["steps"][0]["module"], "mod-b");
    assert_eq!(
        merged["steps"][1]["inputs"][0], "outline2",
        "下层未改必须跟随"
    );
    assert_eq!(out["adopted"], json!(["S01", "S02"]));
    assert_eq!(out["kept"], json!([]));
    assert_eq!(out["added"], json!([]));
    assert_eq!(out["removed"], json!([]));
    assert_eq!(out["digest_merged"], merged["digest"]);
    assert_ne!(out["digest_merged"], out["digest_before"]);
}

#[test]
fn both_sides_changed_requires_decision() {
    // 冲突必须以结构化形式回给调用方（exit 1 + conflicts[]），不能只给一句错误文案。
    let env = dispatch(
        "plan-replace",
        &json!({
            "old": base_plan(),
            "new": replaced_plan(),
            "edited": ["S02"]
        }),
    );
    assert_eq!(env.exit, 1);
    let result = env.result.expect("冲突要带结构");
    assert_eq!(result["schema"], "nf-plan-replace-conflict/1");
    assert_eq!(result["conflicts"], json!(["S02"]));
    assert_eq!(
        result["plan"]["steps"][1]["inputs"][0], "outline",
        "预览里先保留人工那份"
    );
}

#[test]
fn decisions_resolve_conflicts_both_ways() {
    // 采用重编译结果
    let adopt = run_ok(
        "plan-replace",
        &json!({
            "old": base_plan(), "new": replaced_plan(),
            "edited": ["S02"], "decisions": {"S02": true}
        }),
    );
    assert_eq!(adopt["plan"]["steps"][1]["inputs"][0], "outline2");
    assert_eq!(adopt["adopted"], json!(["S01", "S02"]));
    assert_eq!(
        adopt["resolved"],
        json!([{"step": "S02", "decision": "new"}])
    );

    // 保留人工那份
    let keep = run_ok(
        "plan-replace",
        &json!({
            "old": base_plan(), "new": replaced_plan(),
            "edited": ["S02"], "decisions": {"S02": false}
        }),
    );
    assert_eq!(
        keep["plan"]["steps"][1]["inputs"][0], "outline",
        "保留人工改动"
    );
    assert_eq!(keep["kept"], json!(["S02"]));
    assert_eq!(
        keep["resolved"],
        json!([{"step": "S02", "decision": "old"}])
    );
}

#[test]
fn edited_but_unchanged_by_recompile_is_not_a_conflict() {
    let mut same = replaced_plan();
    same["steps"][2] = base_plan()["steps"][2].clone();
    let out = run_ok(
        "plan-replace",
        &json!({
            "old": base_plan(), "new": same, "edited": ["S03"]
        }),
    );
    assert_eq!(out["kept"], json!(["S03"]));
    assert_eq!(out["plan"]["steps"][2], base_plan()["steps"][2]);
}

#[test]
fn added_and_removed_steps_are_reported() {
    let mut new_plan = replaced_plan();
    new_plan["steps"].as_array_mut().unwrap().pop(); // 去掉 S03
    new_plan["steps"]
        .as_array_mut()
        .unwrap()
        .push(step("S04", "mod-a", &["final"], &["pack"]));
    let out = run_ok(
        "plan-replace",
        &json!({"old": base_plan(), "new": new_plan}),
    );
    assert_eq!(out["added"], json!(["S04"]));
    assert_eq!(out["removed"], json!(["S03"]));
    assert_eq!(out["plan"]["steps"].as_array().unwrap().len(), 3);
}

#[test]
fn merge_is_idempotent_on_identical_plans() {
    // 先合并一次拿到按核心口径重算的摘要，再拿它当输入合并自己：必须完全不变。
    let first = run_ok(
        "plan-replace",
        &json!({"old": base_plan(), "new": base_plan()}),
    );
    let settled = first["plan"].clone();
    let again = run_ok(
        "plan-replace",
        &json!({"old": settled.clone(), "new": settled.clone()}),
    );
    assert_eq!(again["plan"], settled);
    assert_eq!(
        again["digest_merged"], settled["digest"],
        "同计划合并后摘要不应漂移"
    );
}

#[test]
fn rejects_v1_plan_or_bad_decisions() {
    run_err(
        "plan-replace",
        &json!({"old": {"schema": "nf-assembly-plan/1", "steps": []},
                                    "new": replaced_plan()}),
        1,
        "NF-ASM-008",
    );
    run_err(
        "plan-replace",
        &json!({"old": base_plan(), "new": replaced_plan(),
                                    "edited": ["S02"], "decisions": {"S02": "yes"}}),
        2,
        "NF-E-003",
    );
    run_err(
        "plan-replace",
        &json!({"old": base_plan(), "new": replaced_plan(),
                                    "edited": [1]}),
        2,
        "NF-E-003",
    );
}

// --- 与执行器联动：替换后只有下游重算 ---

fn four_steps(second_module: &str) -> Value {
    plan(vec![
        step("S01", "mod-a", &["text"], &["a1"]),
        step("S02", second_module, &["a1"], &["a2"]),
        step("S03", "mod-a", &["a2"], &["a3"]),
        step("S04", "mod-a", &["a3"], &["a4"]),
    ])
}

#[test]
fn replace_then_resume_recomputes_downstream_only() {
    let dir = tmpdir("replace_resume");
    let old = four_steps("mod-a");
    run_ok(
        "assemble-run",
        &json!({"plan": old, "mode": "all", "run_dir": pstr(&dir)}),
    );
    let s01_before = std::fs::read(dir.join("S01/artifact.json")).unwrap();
    let s02_before = std::fs::read(dir.join("S02/artifact.json")).unwrap();

    // 只换 S02 的模块（输入输出参数都不变）
    let merged = run_ok(
        "plan-replace",
        &json!({
            "old": four_steps("mod-a"),
            "new": four_steps("mod-b"),
        }),
    )["plan"]
        .clone();

    // 不带 recompute → 必须先报 stale，不许静默沿用旧产物
    let env = dispatch(
        "assemble-resume",
        &json!({"run_dir": pstr(&dir), "plan": merged}),
    );
    assert_eq!(env.exit, 1, "{env:?}");
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-ASM-011");

    let out = run_ok(
        "assemble-resume",
        &json!({"run_dir": pstr(&dir), "plan": merged,
                                                "recompute": true}),
    );
    assert_eq!(out["status"], "completed");

    let s01_after = std::fs::read(dir.join("S01/artifact.json")).unwrap();
    let s02_after = std::fs::read(dir.join("S02/artifact.json")).unwrap();
    assert_eq!(s01_after, s01_before, "上游不能被重算（换的是 S02）");
    assert_ne!(s02_after, s02_before, "被替换的步必须重算出新产物");
}
