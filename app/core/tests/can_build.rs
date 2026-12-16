//! V6-05 S1：nf-can-build/1 纯核心模型（三 verdict / witness / blockers / unsat_core / unknown）。

#[path = "common/mod.rs"]
mod common;

use common::*;
use nf_app_core::canonical::digest_value;
use nf_app_core::production_order as po;
use nf_app_core::schema;
use serde_json::{json, Value};
use std::collections::BTreeSet;

const AT: &str = "2026-12-15T16:00:00+08:00";
const D1: &str = "1111111111111111111111111111111111111111111111111111111111111111";
const D2: &str = "2222222222222222222222222222222222222222222222222222222222222222";

fn plan_core(slots: &[&str], modules: Vec<Value>, assets: Vec<Value>) -> Value {
    json!({
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a".repeat(32)},
        "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                   "module": "mod-a", "weight": 40, "inputs": ["SLT-01"],
                   "outputs": ["outline"], "inputs_digest": "a".repeat(64)}],
        "modules": modules,
        "assets": assets,
        "slots": slots,
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a".repeat(64), "parent_digest": "", "revision": 0, "author": "ai"},
        "digest": "3f".repeat(32)
    })
}

fn order_with(inputs: Value, gates: Value) -> Value {
    let doc = po::new_draft("po_test-0001", "预检测试单", AT).unwrap();
    let mut patch = json!({
        "inputs": inputs,
        "recipe": {"id": "rcp", "version": "1.0.0", "digest": "b".repeat(64)},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": true}]
    });
    if !gates.is_null() {
        patch["gates"] = gates;
    }
    let doc = po::edit_draft(doc, &patch, AT, "user").unwrap();
    po::release(doc, AT, "user").unwrap()
}

/// 不 release 的 draft 版本（可带 null digest）：can-build 不要求 released。
fn draft_with(inputs: Value, gates: Value) -> Value {
    let doc = po::new_draft("po_test-0001", "预检测试单", AT).unwrap();
    let mut patch = json!({
        "inputs": inputs,
        "recipe": {"id": "rcp", "version": "1.0.0", "digest": "b".repeat(64)},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": true}]
    });
    if !gates.is_null() {
        patch["gates"] = gates;
    }
    po::edit_draft(doc, &patch, AT, "user").unwrap()
}

fn inv(modules: Vec<Value>, assets: Vec<Value>, gates: Vec<Value>, budget: Option<u64>) -> Value {
    let mut v = json!({
        "schema": "nf-can-build-inventory/1",
        "packs": [],
        "modules": modules,
        "assets": assets,
        "gates": gates,
        "recipes": [{"id": "rcp", "version": "1.0.0", "digest": "b".repeat(64)}]
    });
    if let Some(b) = budget {
        v["budget"] = json!(b);
    }
    v
}

fn cb(order: &Value, plan: &Value, inventory: Option<&Value>, max_nodes: Option<u64>) -> Value {
    let mut req = json!({"order": order, "plan": plan});
    if let Some(i) = inventory {
        req["inventory"] = i.clone();
    }
    if let Some(n) = max_nodes {
        req["max_nodes"] = json!(n);
    }
    let out = run_ok("order-can-build", &req);
    let issues = schema::validate("nf-can-build", &out);
    assert!(issues.is_empty(), "结果必须过 nf-can-build schema: {:?}", issues);
    out
}

/// 把 $.order.inputs[0].digest / $.plan.slots[0] 这类 pointer 解析回 {order, plan, inventory}。
fn resolve_pointer<'a>(root: &'a Value, path: &str) -> Option<&'a Value> {
    let rest = path.strip_prefix('$')?;
    let bytes = rest.as_bytes();
    let mut cur = root;
    let mut i = 0usize;
    while i < bytes.len() {
        match bytes[i] {
            b'.' => {
                i += 1;
                let start = i;
                while i < bytes.len() && bytes[i] != b'.' && bytes[i] != b'[' {
                    i += 1;
                }
                let key = &rest[start..i];
                cur = cur.get(key)?;
            }
            b'[' => {
                let start = i + 1;
                i = start;
                while i < bytes.len() && bytes[i] != b']' {
                    i += 1;
                }
                let idx: usize = rest[start..i].parse().ok()?;
                i += 1;
                cur = cur.get(idx)?;
            }
            _ => return None,
        }
    }
    Some(cur)
}

fn all_pointers_resolve(out: &Value, root: &Value) -> bool {
    for r in out["requirements"].as_array().unwrap() {
        let p = r["path"].as_str().unwrap();
        assert!(p.starts_with("$."), "pointer 形状: {p}");
        assert!(resolve_pointer(root, p).is_some(), "requirement path 解析不到: {p}");
    }
    for b in out["blockers"].as_array().unwrap() {
        let p = b["path"].as_str().unwrap();
        assert!(resolve_pointer(root, p).is_some(), "blocker path 解析不到: {p}");
        for f in b["fix_options"].as_array().unwrap() {
            let t = f["target"].as_str().unwrap();
            assert!(!t.is_empty());
        }
    }
    true
}

fn w_ok() -> Value {
    // mod-a(SLT-01,cost1) + mod-b(SLT-02,cost2,requires asset:asset-1) + budget 5 + gate-01
    inv(
        vec![
            json!({"id": "mod-a", "version": "1.0.0", "provides": ["SLT-01"], "cost": 1}),
            json!({"id": "mod-b", "version": "1.0.0", "provides": ["SLT-02"], "requires": ["asset:asset-1"], "cost": 2}),
        ],
        vec![json!({"key": "asset-1"})],
        vec![json!({"id": "gate-01"})],
        Some(5),
    )
}

fn w_plan() -> Value {
    plan_core(
        &["SLT-01", "SLT-02"],
        vec![json!({"id": "mod-a", "version": "1.0.0"}), json!({"id": "mod-b", "version": "1.0.0"})],
        vec![json!({"key": "asset-1"})],
    )
}

fn w_order() -> Value {
    order_with(
        json!([
            {"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"},
            {"slot": "SLT-02", "uri": "b.md", "digest": D2, "kind": "file"}
        ]),
        json!([{"id": "gate-01", "mode": "block"}]),
    )
}

#[test]
fn can_build_gives_complete_witness_and_is_deterministic() {
    let order = w_order();
    let plan = w_plan();
    let inventory = w_ok();
    let a = cb(&order, &plan, Some(&inventory), None);
    let b = cb(&order, &plan, Some(&inventory), None);
    assert_eq!(a, b, "同 order+plan+inventory 连续两次结果必须逐字段一致");
    assert_eq!(a["verdict"], "can_build");
    assert_eq!(a["blockers"].as_array().unwrap().len(), 0);
    assert!(a["unsat_core"].as_array().unwrap().is_empty());
    let w = &a["witness"];
    assert_eq!(w["selection"], json!(["mod-a@1.0.0", "mod-b@1.0.0"]));
    assert_eq!(w["fills"], json!({"SLT-01": "mod-a@1.0.0", "SLT-02": "mod-b@1.0.0"}));
    assert_eq!(w["cost"], 3);
    assert_eq!(a["search"]["hit_limit"], false);
    assert_eq!(a["search"]["exhausted"], false);
    // 覆盖 requirements 全绿：每个 requirement 都是 met 且 id 在 covered_requirements 里
    let covered: BTreeSet<&str> = w["covered_requirements"]
        .as_array()
        .unwrap()
        .iter()
        .map(|x| x.as_str().unwrap())
        .collect();
    for r in a["requirements"].as_array().unwrap() {
        assert_eq!(r["status"], "met", "can_build 时 requirements 必须全绿: {r}");
        assert!(covered.contains(r["id"].as_str().unwrap()), "未覆盖的 requirement: {r}");
    }
    // 覆盖 8 类条件
    let kinds: BTreeSet<&str> = a["requirements"]
        .as_array()
        .unwrap()
        .iter()
        .map(|r| r["kind"].as_str().unwrap())
        .collect();
    for k in ["slot", "input", "module", "asset", "gate", "recipe", "target", "budget"] {
        assert!(kinds.contains(k), "缺 requirement 类 {k}: {kinds:?}");
    }
    // 摘要一致
    assert_eq!(a["summary"]["requirements_total"], a["requirements"].as_array().unwrap().len());
    assert_eq!(a["summary"]["met"], a["requirements"].as_array().unwrap().len());
    assert_eq!(a["summary"]["unmet"], 0);
    assert_eq!(a["summary"]["unknown"], 0);
    // pointers 可复验
    let root = json!({"order": order, "plan": plan, "inventory": inventory});
    assert!(all_pointers_resolve(&a, &root));
    // digests 可复算
    let mut no_digest = a.clone();
    no_digest.as_object_mut().unwrap().remove("can_build_digest");
    assert_eq!(digest_value(&no_digest).unwrap(), a["can_build_digest"].as_str().unwrap());
    let mut w_no = w.clone();
    w_no.as_object_mut().unwrap().remove("witness_digest");
    assert_eq!(digest_value(&w_no).unwrap(), w["witness_digest"].as_str().unwrap());
    // 变化即新 digest
    let mut changed = inventory.clone();
    changed["modules"][0]["cost"] = json!(3);
    let c = cb(&order, &plan, Some(&changed), None);
    assert_ne!(a["can_build_digest"], c["can_build_digest"]);
    assert_ne!(a["inventory_digest"], c["inventory_digest"]);
}

#[test]
fn cannot_build_lists_all_blockers_at_once_with_fix_options() {
    let order = draft_with(
        json!([{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"},
               {"slot": "SLT-02", "uri": "b.md", "digest": null, "kind": "file"}]),
        json!([{"id": "gate-x", "mode": "block"}]),
    );
    let plan = plan_core(
        &["SLT-01", "SLT-02", "SLT-03", "SLT-04"],
        vec![json!({"id": "mod-a", "version": "1.0.0"})],
        vec![json!({"key": "asset-x"})],
    );
    let mut inventory = inv(
        vec![json!({"id": "mod-a", "version": "1.0.0", "provides": ["SLT-01"], "cost": 1})],
        vec![],
        vec![],
        None,
    );
    inventory["candidates"] = json!({
        "modules": [{"id": "mod-c", "version": "1.0.0", "provides": ["SLT-03"], "cost": 1},
                     {"id": "mod-d", "version": "1.0.0", "provides": ["SLT-04"], "cost": 1}],
        "assets": [{"key": "asset-x"}],
        "gates": [{"id": "gate-x"}]
    });
    let out = cb(&order, &plan, Some(&inventory), None);
    assert_eq!(out["verdict"], "cannot_build");
    assert!(out["witness"].is_null(), "cannot_build 必须 witness=null");
    let blockers = out["blockers"].as_array().unwrap();
    // 缺 SLT-02/03/04 三槽 + 缺 gate-x + 缺 asset-x + 缺 input digest(SLT-02) = 6 条
    assert!(blockers.len() >= 5, "缺件要一次列全: {}", blockers.len());
    let kinds: Vec<&str> = blockers.iter().map(|b| b["kind"].as_str().unwrap()).collect();
    assert_eq!(kinds.iter().filter(|k| **k == "missing_module").count(), 3, "{kinds:?}");
    assert!(kinds.contains(&"missing_gate"));
    assert!(kinds.contains(&"missing_asset"));
    assert!(kinds.contains(&"missing_input"));
    let req_ids: BTreeSet<&str> = out["requirements"]
        .as_array()
        .unwrap()
        .iter()
        .map(|r| r["id"].as_str().unwrap())
        .collect();
    for b in blockers {
        assert!(!b["path"].as_str().unwrap().is_empty());
        assert!(!b["reason"].as_str().unwrap().is_empty());
        assert!(!b["reason_code"].as_str().unwrap().is_empty());
        let fo = b["fix_options"].as_array().unwrap();
        assert!(!fo.is_empty(), "每个 blocker 至少 1 个 fix（或 fix_note）: {b}");
        let refs = b["requirements"].as_array().unwrap();
        assert!(!refs.is_empty());
        for x in refs {
            assert!(req_ids.contains(x.as_str().unwrap()), "悬空 requirement 引用: {x}");
        }
        for f in fo {
            assert!(!f["why"].as_str().unwrap().is_empty());
        }
    }
    // 每条 unmet requirement 都有 blocker 引用
    let blocked: BTreeSet<&str> = blockers
        .iter()
        .flat_map(|b| b["requirements"].as_array().unwrap().iter().map(|x| x.as_str().unwrap()))
        .collect();
    for r in out["requirements"].as_array().unwrap() {
        if r["status"] == "unmet" {
            assert!(blocked.contains(r["id"].as_str().unwrap()), "unmet requirement 无 blocker: {r}");
        }
    }
    assert!(out["summary"]["unmet"].as_u64().unwrap() >= 5);
    assert!(!out["unsat_core"].as_array().unwrap().is_empty());
    assert!(!out["reasons"].as_array().unwrap().is_empty());
    let root = json!({"order": order, "plan": plan, "inventory": inventory});
    assert!(all_pointers_resolve(&out, &root));
}

#[test]
fn hit_limit_is_unknown_never_cannot_build() {
    let order = w_order();
    let plan = w_plan();
    let inventory = w_ok();
    let out = cb(&order, &plan, Some(&inventory), Some(1));
    assert_eq!(out["verdict"], "unknown", "max_nodes 触顶必须是 unknown: {out}");
    assert_eq!(out["search"]["hit_limit"], true);
    assert_eq!(out["search"]["limit"], 1);
    assert!(out["witness"].is_null());
    assert!(out["blockers"].as_array().unwrap().is_empty());
    assert!(out["unsat_core"].as_array().unwrap().is_empty(), "未穷尽不得给 core");
    assert!(!out["gaps"].as_array().unwrap().is_empty());
    for r in out["requirements"].as_array().unwrap() {
        assert_ne!(r["status"], "unmet");
    }
}

#[test]
fn missing_inventory_is_unknown_not_can_build() {
    let order = w_order();
    let plan = w_plan();
    let out = cb(&order, &plan, None, None);
    assert_eq!(out["verdict"], "unknown", "没有 inventory 不能猜成可构建: {out}");
    assert!(out["witness"].is_null());
    assert!(out["blockers"].as_array().unwrap().is_empty());
    assert!(out["summary"]["unknown"].as_u64().unwrap() > 0);
}

#[test]
fn unsat_core_is_irreducible_for_a_small_conflict() {
    let order = order_with(
        json!([{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}]),
        Value::Null,
    );
    let plan = plan_core(&["SLT-01", "SLT-02"], vec![], vec![]);
    let plan = plan_core(&["SLT-01", "SLT-02"], vec![json!({"id": "mA", "version": "1.0.0"})], vec![]);
    let inv_no_recipe = json!({
        "schema": "nf-can-build-inventory/1",
        "packs": [], "assets": [], "gates": [],
        "recipes": [{"id": "rcp", "version": "1.0.0", "digest": "b".repeat(64)}],
        "modules": [
            {"id": "mA", "version": "1.0.0", "provides": ["SLT-01"], "conflicts": ["mB"], "cost": 1},
            {"id": "mB", "version": "1.0.0", "provides": ["SLT-02"], "conflicts": ["mA"], "cost": 1}
        ]
    });
    let out = cb(&order, &plan, Some(&inv_no_recipe), None);
    assert_eq!(out["verdict"], "cannot_build");
    assert_eq!(out["search"]["exhausted"], true);
    let core: Vec<String> = out["unsat_core"]
        .as_array()
        .unwrap()
        .iter()
        .map(|x| x.as_str().unwrap().to_string())
        .collect();
    assert!(!core.is_empty());
    assert_eq!(core.iter().collect::<BTreeSet<_>>().len(), core.len(), "core 不应重复");
    let req_ids: BTreeSet<&str> = out["requirements"]
        .as_array()
        .unwrap()
        .iter()
        .map(|r| r["id"].as_str().unwrap())
        .collect();
    for c in &core {
        assert!(req_ids.contains(c.as_str()), "core id 必须可解析: {c}");
    }
    // 移除任意一个 core 条件即可满足（MUS 性质）
    for drop_id in &core {
        let rest: Vec<&str> = core.iter().filter(|x| *x != drop_id).map(|s| s.as_str()).collect();
        // 用 0 个 slot 之外没有别的静态阻断 → 逐 subset 复核：只要求 core 里的槽位。
        let mut sub_slots: Vec<String> = Vec::new();
        for c in &rest {
            if let Some(slot) = c.strip_prefix("req:slot:") {
                sub_slots.push(slot.to_string());
            }
        }
        let sub_plan = plan_core(&sub_slots.iter().map(|s| s.as_str()).collect::<Vec<_>>(), vec![json!({"id": "mA", "version": "1.0.0"})], vec![]);
        let o2 = cb(&order, &sub_plan, Some(&inv_no_recipe), None);
        assert_eq!(o2["verdict"], "can_build", "移除 {drop_id} 后应可满足: {}", o2["reasons"]);
    }
}

#[test]
fn budget_blocker_offers_raise_budget_with_real_target() {
    let order = w_order();
    let plan = w_plan();
    let mut inventory = w_ok();
    inventory["budget"] = json!(2); // witness 需 3
    let out = cb(&order, &plan, Some(&inventory), None);
    assert_eq!(out["verdict"], "cannot_build");
    let bb = out["blockers"]
        .as_array()
        .unwrap()
        .iter()
        .find(|b| b["kind"] == "budget")
        .expect("应有 budget blocker");
    let fo = bb["fix_options"].as_array().unwrap();
    assert!(fo.iter().any(|f| f["action"] == "raise_budget" && f["target"] == "3"), "{fo:?}");
    let budget_req = out["requirements"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["id"] == "req:budget")
        .unwrap();
    assert_eq!(budget_req["status"], "unmet");
}

#[test]
fn requires_and_conflicts_are_enforced_by_solver() {
    // mod-b requires asset:asset-1，缺 asset 时不可满足。
    let order = w_order();
    let plan = w_plan();
    let mut inventory = w_ok();
    inventory["assets"] = json!([]);
    inventory["budget"] = json!(null);
    inventory.as_object_mut().unwrap().remove("budget");
    let out = cb(&order, &plan, Some(&inventory), None);
    assert_eq!(out["verdict"], "cannot_build", "requires 缺失的资产必须阻断");
    assert!(out["blockers"]
        .as_array()
        .unwrap()
        .iter()
        .any(|b| b["requirements"].to_string().contains("SLT-02")));
    // 同名版本不符
    let mut inventory2 = w_ok();
    inventory2["modules"][0]["version"] = json!("2.0.0");
    let out2 = cb(&order, &plan, Some(&inventory2), None);
    assert_eq!(out2["verdict"], "cannot_build");
    assert!(out2["blockers"].as_array().unwrap().iter().any(|b| b["kind"] == "version" || b["kind"] == "missing_module"));
}

#[test]
fn invalid_plan_and_inventory_have_their_own_error_codes() {
    let order = w_order();
    let plan = w_plan();
    let inventory = w_ok();
    let mut bad_plan = plan.clone();
    bad_plan["slots"] = json!(["not-a-slot"]);
    let env = dispatch("order-can-build", &json!({"order": order, "plan": bad_plan, "inventory": inventory}));
    assert_eq!(env.exit, 1);
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-CAN-002");

    let mut bad_inv = inventory.clone();
    bad_inv["modules"][0]["cost"] = json!("cheap");
    let env2 = dispatch("order-can-build", &json!({"order": order, "plan": plan, "inventory": bad_inv}));
    assert_eq!(env2.exit, 1);
    assert_eq!(env2.error.as_ref().unwrap()["code"], "NF-CAN-001");
}

#[test]
fn plan_solve_hit_limit_reports_unknown_not_unsat() {
    let out = run_ok("plan-solve", &json!({
        "slots": ["s1", "s2"],
        "modules": [
            {"id": "m1", "provides": ["s1"], "cost": 1},
            {"id": "m2", "provides": ["s2"], "cost": 1}
        ],
        "max_nodes": 1
    }));
    assert_eq!(out["verdict"], "unknown", "hit_limit 不能报 satisfiable:false: {out}");
    assert_eq!(out["hit_limit"], true);
    assert_eq!(out["search_exhausted"], false);
    assert!(out["unsat_core"].as_array().unwrap().is_empty(), "未穷尽不得给 unsat_core");
    assert!(out["satisfiable"].is_null());
}
