//! V6-05 S1：可满足性预检（\`nf-can-build/1\`）——开跑前的只读存在性报告。
//!
//! 输入：order（nf-production-order/1）× plan（nf-assembly-plan/2）× inventory 快照
//! （nf-can-build-inventory/1，可选：缺失时诚实给 unknown，不把候选当已装）。
//! 输出三 verdict：can_build（带 witness）、cannot_build（blockers + unsat_core + reasons）、
//! unknown（搜索界限未决，hit_limit=true，绝不冒充 cannot_build / can_build）。
//!
//! 纪律：
//! - 纯函数：不读盘、不写盘、不拿锁，不创建 run/dry-run；
//! - 缺件一次列全：静态条件（inputs/recipe/targets/gates/modules/assets）与槽位求解一起跑；
//! - 每条 unmet requirement 恰好对应一个 blocker（带 JSON Pointer path、reason_code、fix_options）；
//! - can_build_digest 与 witness_digest 都是 canonical sha256，不含时间/随机/locale/临时路径。

use crate::canonical::digest_value;
use crate::error::{CoreError, OpOutcome};
use crate::ops::req_value;
use crate::production_order as po;
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet, VecDeque};

pub const SCHEMA_NAME: &str = "nf-can-build";
pub const SCHEMA_VALUE: &str = "nf-can-build/1";
pub const INVENTORY_SCHEMA_NAME: &str = "nf-can-build-inventory";
pub const POLICY_VERSION: &str = "can-build-2026-12-15";
pub const DEFAULT_MAX_NODES: u64 = 200_000;
/// MUS 收缩上限：超过这个条件数就只报「报告的核心」（全部候选条件），不做逐个删除的收缩。
const MUS_MAX_ITEMS: usize = 40;

// ============================================================ inventory 数据

#[derive(Clone)]
struct ModInfo {
    id: String,
    version: String,
    provides: Vec<String>,
    requires: Vec<String>,
    conflicts: Vec<String>,
    cost: u64,
    pack: Option<String>,
}

impl ModInfo {
    fn key(&self) -> String {
        format!("{}@{}", self.id, self.version)
    }
}

#[derive(Clone, Default)]
struct InvData {
    packs: Vec<(String, String)>,
    modules: Vec<ModInfo>,
    assets: Vec<String>,
    gates: Vec<(String, Option<String>)>,
    recipes: Vec<(String, String, Option<String>)>,
    budget: Option<u64>,
    c_packs: Vec<(String, String)>,
    c_modules: Vec<ModInfo>,
    c_assets: Vec<String>,
    c_gates: Vec<String>,
    c_recipes: Vec<(String, String)>,
}

fn str_list(v: Option<&Value>) -> Vec<String> {
    v.and_then(Value::as_array)
        .map(|a| {
            a.iter()
                .filter_map(|x| x.as_str().map(String::from))
                .collect()
        })
        .unwrap_or_default()
}

fn parse_mod(m: &Value) -> ModInfo {
    let mut provides = str_list(m.get("provides"));
    provides.sort();
    provides.dedup();
    let mut requires = str_list(m.get("requires"));
    requires.sort();
    let mut conflicts = str_list(m.get("conflicts"));
    conflicts.sort();
    ModInfo {
        id: m.get("id").and_then(Value::as_str).unwrap_or("").to_string(),
        version: m
            .get("version")
            .and_then(Value::as_str)
            .unwrap_or("0.0.0")
            .to_string(),
        provides,
        requires,
        conflicts,
        cost: m.get("cost").and_then(Value::as_u64).unwrap_or(1),
        pack: m.get("pack").and_then(Value::as_str).map(String::from),
    }
}

fn parse_inv(inv: &Value) -> InvData {
    let mut out = InvData::default();
    if let Some(a) = inv.get("packs").and_then(Value::as_array) {
        for p in a {
            out.packs.push((
                p.get("id").and_then(Value::as_str).unwrap_or("").to_string(),
                p.get("version").and_then(Value::as_str).unwrap_or("").to_string(),
            ));
        }
    }
    if let Some(a) = inv.get("modules").and_then(Value::as_array) {
        out.modules = a.iter().map(parse_mod).collect();
    }
    if let Some(a) = inv.get("assets").and_then(Value::as_array) {
        for x in a {
            out.assets
                .push(x.get("key").and_then(Value::as_str).unwrap_or("").to_string());
        }
    }
    if let Some(a) = inv.get("gates").and_then(Value::as_array) {
        for g in a {
            out.gates.push((
                g.get("id").and_then(Value::as_str).unwrap_or("").to_string(),
                g.get("version").and_then(Value::as_str).map(String::from),
            ));
        }
    }
    if let Some(a) = inv.get("recipes").and_then(Value::as_array) {
        for r in a {
            out.recipes.push((
                r.get("id").and_then(Value::as_str).unwrap_or("").to_string(),
                r.get("version").and_then(Value::as_str).unwrap_or("").to_string(),
                r.get("digest").and_then(Value::as_str).map(String::from),
            ));
        }
    }
    out.budget = inv.get("budget").and_then(Value::as_u64);
    if let Some(c) = inv.get("candidates").and_then(Value::as_object) {
        if let Some(a) = c.get("packs").and_then(Value::as_array) {
            for p in a {
                out.c_packs.push((
                    p.get("id").and_then(Value::as_str).unwrap_or("").to_string(),
                    p.get("version").and_then(Value::as_str).unwrap_or("").to_string(),
                ));
            }
        }
        if let Some(a) = c.get("modules").and_then(Value::as_array) {
            out.c_modules = a.iter().map(parse_mod).collect();
        }
        if let Some(a) = c.get("assets").and_then(Value::as_array) {
            for x in a {
                out.c_assets
                    .push(x.get("key").and_then(Value::as_str).unwrap_or("").to_string());
            }
        }
        if let Some(a) = c.get("gates").and_then(Value::as_array) {
            for g in a {
                out.c_gates
                    .push(g.get("id").and_then(Value::as_str).unwrap_or("").to_string());
            }
        }
        if let Some(a) = c.get("recipes").and_then(Value::as_array) {
            for r in a {
                out.c_recipes.push((
                    r.get("id").and_then(Value::as_str).unwrap_or("").to_string(),
                    r.get("version").and_then(Value::as_str).unwrap_or("").to_string(),
                ));
            }
        }
    }
    out
}

// ============================================================ 草稿（requirement + blocker）

struct BlockDraft {
    kind: &'static str,
    path: String,
    message: String,
    reason: String,
    reason_code: String,
    fix_options: Vec<Value>,
    fix_note: Option<String>,
}

struct Draft {
    id: String,
    kind: &'static str,
    path: String,
    text: String,
    status: &'static str, // met | unmet | unknown
    ev_kind: String,
    ev_ref: String,
    ev_detail: String,
    producer: Option<String>,
    blocker: Option<BlockDraft>,
}

fn fix(action: &str, target: &str, why: &str) -> Value {
    json!({"action": action, "target": target, "why": why})
}

fn met(
    id: String,
    kind: &'static str,
    path: String,
    text: String,
    ev_kind: &str,
    ev_ref: String,
    ev_detail: String,
    producer: Option<String>,
) -> Draft {
    Draft {
        id,
        kind,
        path,
        text,
        status: "met",
        ev_kind: ev_kind.to_string(),
        ev_ref,
        ev_detail,
        producer,
        blocker: None,
    }
}

fn unmet(id: String, kind: &'static str, path: String, text: String, b: BlockDraft) -> Draft {
    Draft {
        id,
        kind,
        path,
        text,
        status: "unmet",
        ev_kind: String::new(),
        ev_ref: String::new(),
        ev_detail: String::new(),
        producer: None,
        blocker: Some(b),
    }
}

fn unknown_draft(
    id: String,
    kind: &'static str,
    path: String,
    text: String,
    detail: String,
) -> Draft {
    Draft {
        id,
        kind,
        path,
        text,
        status: "unknown",
        ev_kind: "none".to_string(),
        ev_ref: String::new(),
        ev_detail: detail,
        producer: None,
        blocker: None,
    }
}

fn block(
    kind: &'static str,
    path: String,
    message: String,
    reason: String,
    reason_code: &str,
    fix_options: Vec<Value>,
    fix_note: Option<String>,
) -> BlockDraft {
    BlockDraft {
        kind,
        path,
        message,
        reason,
        reason_code: reason_code.to_string(),
        fix_options,
        fix_note,
    }
}

// ============================================================ 求解器

#[derive(Clone, Debug)]
enum SolveOutcome {
    Sat {
        selection: Vec<String>,
        fills: BTreeMap<String, String>,
        cost: u64,
        nodes: u64,
    },
    Unsat {
        nodes: u64,
    },
    Limit {
        nodes: u64,
    },
}

struct Solver {
    mods: Vec<ModInfo>,
    by_id: BTreeMap<String, Vec<usize>>,
    assets: BTreeSet<String>,
    budget: Option<u64>,
    slots: Vec<String>,
    cands: Vec<Vec<usize>>,
    selected: Vec<bool>,
    selected_ids: BTreeSet<String>,
    conflicts: BTreeMap<String, usize>,
    cost: u64,
    fills: BTreeMap<String, String>,
    nodes: u64,
    limit: u64,
    hit_limit: bool,
}

impl Solver {
    fn new(
        mods: Vec<ModInfo>,
        assets: BTreeSet<String>,
        slots: Vec<String>,
        budget: Option<u64>,
        limit: u64,
    ) -> Solver {
        let mut by_id: BTreeMap<String, Vec<usize>> = BTreeMap::new();
        for (i, m) in mods.iter().enumerate() {
            by_id.entry(m.id.clone()).or_default().push(i);
        }
        for list in by_id.values_mut() {
            list.sort_by(|&a, &b| {
                (mods[a].cost, &mods[a].version).cmp(&(mods[b].cost, &mods[b].version))
            });
        }
        let wanted: BTreeSet<String> = slots.iter().cloned().collect();
        let mut prov: BTreeMap<String, Vec<usize>> = BTreeMap::new();
        for (i, m) in mods.iter().enumerate() {
            for s in &m.provides {
                if wanted.contains(s) {
                    prov.entry(s.clone()).or_default().push(i);
                }
            }
        }
        for list in prov.values_mut() {
            list.sort_by(|&a, &b| {
                (mods[a].cost, &mods[a].id, &mods[a].version).cmp(&(
                    mods[b].cost,
                    &mods[b].id,
                    &mods[b].version,
                ))
            });
        }
        let cands: Vec<Vec<usize>> = slots
            .iter()
            .map(|s| prov.get(s).cloned().unwrap_or_default())
            .collect();
        let n = mods.len();
        Solver {
            mods,
            by_id,
            assets,
            budget,
            slots,
            cands,
            selected: vec![false; n],
            selected_ids: BTreeSet::new(),
            conflicts: BTreeMap::new(),
            cost: 0,
            fills: BTreeMap::new(),
            nodes: 0,
            limit,
            hit_limit: false,
        }
    }

    fn undo(&mut self, added: &[usize]) {
        for &m in added.iter().rev() {
            self.selected[m] = false;
            self.selected_ids.remove(&self.mods[m].id);
            self.cost -= self.mods[m].cost;
            let confs = self.mods[m].conflicts.clone();
            for c in &confs {
                if let Some(v) = self.conflicts.get_mut(c) {
                    *v -= 1;
                    if *v == 0 {
                        self.conflicts.remove(c);
                    }
                }
            }
        }
    }

    /// 选一个模块并把它的 requires 闭包一起选上（按 id 查；同 id 多版本按 cost/version 先取）。
    /// 失败时已产生的加入记录留在 added 里，由调用方 undo。
    fn try_apply(&mut self, start: usize, added: &mut Vec<usize>) -> bool {
        let mut queue: VecDeque<usize> = VecDeque::new();
        queue.push_back(start);
        while let Some(m) = queue.pop_front() {
            if self.selected[m] || self.selected_ids.contains(&self.mods[m].id) {
                continue;
            }
            let id = self.mods[m].id.clone();
            if self.conflicts.contains_key(&id) {
                return false;
            }
            let c = self.mods[m].cost;
            if let Some(b) = self.budget {
                if self.cost.saturating_add(c) > b {
                    return false;
                }
            }
            self.cost += c;
            self.selected[m] = true;
            self.selected_ids.insert(id.clone());
            let confs = self.mods[m].conflicts.clone();
            for cf in &confs {
                *self.conflicts.entry(cf.clone()).or_insert(0) += 1;
            }
            added.push(m);
            let requires = self.mods[m].requires.clone();
            for r in &requires {
                if let Some(a) = r.strip_prefix("asset:") {
                    if !self.assets.contains(a) {
                        return false;
                    }
                } else if self.selected_ids.contains(r) {
                    // 已被选中，满足
                } else {
                    let Some(list) = self.by_id.get(r).cloned() else {
                        return false;
                    };
                    let mut pick: Option<usize> = None;
                    for j in list {
                        if self.selected[j] {
                            continue;
                        }
                        if self.conflicts.contains_key(&self.mods[j].id) {
                            continue;
                        }
                        pick = Some(j);
                        break;
                    }
                    match pick {
                        Some(j) => queue.push_back(j),
                        None => return false,
                    }
                }
            }
        }
        true
    }

    fn dfs(&mut self, i: usize) -> bool {
        if self.hit_limit {
            return false;
        }
        if i == self.slots.len() {
            return true;
        }
        let slot = self.slots[i].clone();
        let cands = self.cands[i].clone();
        for m in cands {
            if self.hit_limit {
                return false;
            }
            self.nodes += 1;
            if self.nodes > self.limit {
                self.hit_limit = true;
                return false;
            }
            if self.selected[m] {
                let key = self.mods[m].key();
                let prev = self.fills.insert(slot.clone(), key);
                if self.dfs(i + 1) {
                    return true;
                }
                match prev {
                    Some(p) => {
                        self.fills.insert(slot.clone(), p);
                    }
                    None => {
                        self.fills.remove(&slot);
                    }
                }
                continue;
            }
            let mut added: Vec<usize> = Vec::new();
            if self.try_apply(m, &mut added) {
                let key = self.mods[m].key();
                let prev = self.fills.insert(slot.clone(), key);
                if self.dfs(i + 1) {
                    return true;
                }
                match prev {
                    Some(p) => {
                        self.fills.insert(slot.clone(), p);
                    }
                    None => {
                        self.fills.remove(&slot);
                    }
                }
            }
            self.undo(&added);
            if self.hit_limit {
                return false;
            }
        }
        false
    }

    fn run(mut self) -> SolveOutcome {
        // 低界：每个槽至少一个提供者，每个提供者成本 ≥ 该槽最小成本 → 总成本 ≥ max_j mincost(j)。
        if let Some(b) = self.budget {
            let mut lb = 0u64;
            for cs in &self.cands {
                if cs.is_empty() {
                    return SolveOutcome::Unsat { nodes: 0 };
                }
                let mc = cs.iter().map(|&i| self.mods[i].cost).min().unwrap_or(0);
                if mc > lb {
                    lb = mc;
                }
            }
            if lb > b {
                return SolveOutcome::Unsat { nodes: 0 };
            }
        }
        let ok = self.dfs(0);
        if ok {
            let mut selection: Vec<String> = (0..self.mods.len())
                .filter(|i| self.selected[*i])
                .map(|i| self.mods[i].key())
                .collect();
            selection.sort();
            SolveOutcome::Sat {
                selection,
                fills: self.fills.clone(),
                cost: self.cost,
                nodes: self.nodes,
            }
        } else if self.hit_limit {
            SolveOutcome::Limit { nodes: self.nodes }
        } else {
            SolveOutcome::Unsat { nodes: self.nodes }
        }
    }
}

fn run_solver(
    inv: &InvData,
    slots: &[String],
    budget: Option<u64>,
    limit: u64,
) -> SolveOutcome {
    let mods = inv.modules.clone();
    let assets: BTreeSet<String> = inv.assets.iter().cloned().collect();
    let slots_owned: Vec<String> = slots.to_vec();
    let handle = std::thread::Builder::new()
        .stack_size(64 * 1024 * 1024)
        .spawn(move || {
            let s = Solver::new(mods, assets, slots_owned, budget, limit);
            s.run()
        });
    match handle {
        Ok(h) => match h.join() {
            Ok(out) => out,
            Err(_) => SolveOutcome::Limit { nodes: 0 },
        },
        Err(_) => {
            let s = Solver::new(inv.modules.clone(), inv.assets.iter().cloned().collect(), slots.to_vec(), budget, limit);
            s.run()
        }
    }
}

fn node_count(o: &SolveOutcome) -> u64 {
    match o {
        SolveOutcome::Sat { nodes, .. } => *nodes,
        SolveOutcome::Unsat { nodes } => *nodes,
        SolveOutcome::Limit { nodes } => *nodes,
    }
}

// ============================================================ 需求草稿构造

fn input_by_slot<'a>(index: usize, inputs: &'a [Value]) -> Option<&'a Value> {
    inputs.get(index)
}

/// 为「槽位缺提供者」生成修复选项：候选模块/候选包/已装替选/未绑输入。
fn slot_fix_options(inv: &InvData, slot: &str, order_inputs: &[Value], take: usize) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    let mut n = 0usize;
    for m in inv.c_modules.iter().filter(|m| m.provides.iter().any(|s| s == slot)) {
        if n >= take {
            break;
        }
        out.push(fix(
            "install_module",
            &m.key(),
            &format!("候选可装模块 {} 提供槽位 {slot}", m.key()),
        ));
        if let Some(p) = &m.pack {
            if inv.c_packs.iter().any(|(pid, _)| pid == p) {
                out.push(fix(
                    "install_pack",
                    p,
                    &format!("候选包 {p} 带可装模块 {}（提供 {slot}）", m.key()),
                ));
            }
        }
        n += 1;
    }
    for m in inv.modules.iter().filter(|m| m.provides.iter().any(|s| s == slot)) {
        out.push(fix(
            "use_alternative",
            &m.key(),
            &format!("已装模块 {} 提供槽位 {slot}", m.key()),
        ));
        if out.len() >= take * 2 {
            break;
        }
    }
    for (i, inp) in order_inputs.iter().enumerate() {
        if inp.get("slot").and_then(Value::as_str) == Some(slot) {
            let d = inp.get("digest").and_then(Value::as_str);
            if d.is_none() {
                out.push(fix(
                    "bind_input",
                    &format!("$.order.inputs[{i}].digest"),
                    &format!("把槽位 {slot} 的同名输入绑定到 64 位 sha256"),
                ));
            }
        }
    }
    out
}

fn module_alternatives(inv: &InvData, id: &str, version: Option<&str>) -> Vec<Value> {
    // 由候选（同 id）的 provides 找已装替选；找不到 provides 信息就只有 install 类修法。
    let mut out: Vec<Value> = Vec::new();
    let mut wanted_provides: BTreeSet<String> = BTreeSet::new();
    for m in &inv.c_modules {
        if m.id == id {
            wanted_provides.extend(m.provides.iter().cloned());
        }
    }
    for m in &inv.modules {
        if m.id == id {
            continue;
        }
        if wanted_provides.iter().any(|s| m.provides.contains(s)) {
            out.push(fix(
                "use_alternative",
                &m.key(),
                &format!("已装模块 {} 可提供相同的槽位", m.key()),
            ));
            if out.len() >= 3 {
                break;
            }
        }
    }
    if out.is_empty() {
        if let Some(ver) = version {
            for m in &inv.modules {
                if m.id == id && m.version != ver {
                    out.push(fix(
                        "change_version",
                        &m.key(),
                        &format!("已装同 id 的另一版本 {}（计划 pin 的是 {ver}）", m.key()),
                    ));
                }
            }
        }
    }
    out
}

// ============================================================ 主评估

pub fn build_can_build(
    order: &Value,
    plan: &Value,
    inventory: Option<&Value>,
    max_nodes: u64,
    datasets: Option<&[Value]>,
    stale: Option<&Value>,
) -> Result<Value, CoreError> {
    // ---- 入口校验
    if let Some(first) = po::check_invariants(order).first() {
        return Err(CoreError::new("NF-ORD-001")
            .with_message(format!(
                "生产单不合法，可满足性预检拒绝：{}（path={}）",
                first.message, first.path
            ))
            .at(first.path.clone()));
    }
    let pissues = validate("nf-assembly-plan-v2", plan);
    if let Some(first) = pissues.first() {
        return Err(CoreError::new("NF-CAN-002")
            .with_message(format!(
                "装配计划不合法，可满足性预检拒绝：{}（path={}）",
                first.message, first.path
            ))
            .at(format!("$.plan{}", &first.path[1..])));
    }
    if let Err(e) = crate::ops::run::plan_steps(plan) {
        return Err(CoreError::new("NF-CAN-002")
            .with_message(format!("装配计划不合法：{}", e.message))
            .at("$.plan")
            .with_exit(1));
    }
    if let Some(inv) = inventory {
        let iissues = validate(INVENTORY_SCHEMA_NAME, inv);
        if let Some(first) = iissues.first() {
            return Err(CoreError::new("NF-CAN-001")
                .with_message(format!(
                    "inventory 快照不合法：{}（path={}）",
                    first.message, first.path
                ))
                .at(format!("$.inventory{}", &first.path[1..])));
        }
    }
    if max_nodes == 0 {
        return Err(crate::ops::usage("max_nodes 必须 >= 1"));
    }
    // V6-24：可选 stale 报告（nf-data-stale/1）；给了就必须计入预检（stale/unknown → blocker + cannot_build）。
    if let Some(sv) = stale {
        let sissues = validate("nf-data-stale", sv);
        if let Some(first) = sissues.first() {
            return Err(CoreError::new("NF-STALE-009")
                .with_message(format!(
                    "stale 报告不合法：{}（path={}）",
                    first.message, first.path
                ))
                .at(format!("$.stale{}", &first.path[1..]))
                .with_exit(1));
        }
    }

    let plan_digest = digest_value(plan)?;
    let inventory_digest = digest_value(inventory.unwrap_or(&Value::Null))?;
    let canonical_digest = digest_value(order)?;
    let order_id = order.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let revision = order.get("revision").and_then(Value::as_i64).unwrap_or(1);

    let inv_opt: Option<InvData> = inventory.map(parse_inv);
    let empty = InvData::default();
    let inv: &InvData = inv_opt.as_ref().unwrap_or(&empty);
    let have_inventory = inv_opt.is_some();

    let inputs: Vec<Value> = order
        .get("inputs")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let plan_slots: Vec<String> = str_list(plan.get("slots"));
    let plan_modules: Vec<Value> = plan
        .get("modules")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let plan_assets: Vec<Value> = plan
        .get("assets")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let order_gates: Vec<Value> = order
        .get("gates")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();

    // ---- 输入绑定：digest 非 null 才把槽位视为「已由输入满足」。
    let mut bound_slot_input: BTreeMap<String, usize> = BTreeMap::new();
    for (i, inp) in inputs.iter().enumerate() {
        let slot = inp.get("slot").and_then(Value::as_str).unwrap_or("").to_string();
        let has_digest = inp
            .get("digest")
            .and_then(Value::as_str)
            .map(|s| s.len() == 64)
            .unwrap_or(false);
        if has_digest {
            bound_slot_input.entry(slot).or_insert(i);
        }
    }

    // 去重槽位（保留首次出现下标）。
    let mut seen_slots: BTreeSet<String> = BTreeSet::new();
    let mut uniq_slots: Vec<(String, usize)> = Vec::new();
    for (i, s) in plan_slots.iter().enumerate() {
        if seen_slots.insert(s.clone()) {
            uniq_slots.push((s.clone(), i));
        }
    }
    // V6-05：槽位需求一律要由已装模块提供（plan-solve 口径：slots × modules）；
    // order.input 的 digest 是另一条独立 requirement，不拿来顶替槽位提供者。
    let need_slots: Vec<String> = uniq_slots.iter().map(|(s, _)| s.clone()).collect();

    // ---- 求解（只在 inventory 存在时）。搜索只针对未被已绑输入满足的槽位。
    let mut outcome: Option<SolveOutcome> = None;
    let mut budget_cause: Option<u64> = None; // 去掉预算约束后可满足时的最省成本
    if have_inventory {
        let out = run_solver(inv, &need_slots, inv.budget, max_nodes);
        if let SolveOutcome::Unsat { .. } = out {
            if inv.budget.is_some() && !need_slots.is_empty() {
                if let SolveOutcome::Sat { cost, .. } =
                    run_solver(inv, &need_slots, None, max_nodes)
                {
                    budget_cause = Some(cost);
                }
            }
        }
        outcome = Some(out);
    } else if need_slots.is_empty() {
        outcome = Some(SolveOutcome::Sat {
            selection: vec![],
            fills: BTreeMap::new(),
            cost: 0,
            nodes: 0,
        });
    }

    let search_result = outcome.clone();
    let hit_limit = matches!(search_result, Some(SolveOutcome::Limit { .. }));
    let solved_unsat = matches!(search_result, Some(SolveOutcome::Unsat { .. }));
    let solved_sat = matches!(search_result, Some(SolveOutcome::Sat { .. }));
    let witness_ok = solved_sat && !hit_limit;

    let mut slot_drafts: Vec<Draft> = Vec::new();
    let mut input_drafts: Vec<Draft> = Vec::new();
    let mut module_drafts: Vec<Draft> = Vec::new();
    let mut asset_drafts: Vec<Draft> = Vec::new();
    let mut gate_drafts: Vec<Draft> = Vec::new();
    let mut recipe_draft: Option<Draft> = None;
    let mut target_draft: Option<Draft> = None;
    let mut budget_draft: Option<Draft> = None;
    let mut static_unmet: Vec<String> = Vec::new();
    let mut gaps: Vec<Value> = Vec::new();

    // ---- slots
    for (slot, idx) in &uniq_slots {
        let id = format!("req:slot:{slot}");
        let path = format!("$.plan.slots[{idx}]");
        let text = format!("槽位 {slot} 需要一个提供者（已绑输入或已装模块）");
        if !have_inventory {
            let detail = format!("没有 inventory 快照：槽位 {slot} 是否有已装提供者不可判定");
            gaps.push(json!({"requirement": id, "message": detail}));
            slot_drafts.push(unknown_draft(id, "slot", path, text, detail));
            continue;
        }
        match &search_result {
            Some(SolveOutcome::Sat { fills, .. }) => {
                let key = fills.get(slot).cloned();
                match key {
                    Some(k) => {
                        let prod = k.clone();
                        slot_drafts.push(met(
                            id,
                            "slot",
                            path,
                            text,
                            "witness",
                            format!("witness.fills.{slot}"),
                            format!("由 {} 填充", k),
                            Some(prod),
                        ));
                    }
                    None => {
                        slot_drafts.push(met(
                            id,
                            "slot",
                            path,
                            text,
                            "witness",
                            "witness.fills".to_string(),
                            "witness 覆盖该槽位".to_string(),
                            None,
                        ));
                    }
                }
            }
            Some(SolveOutcome::Unsat { .. }) => {
                let provider_count = inv
                    .modules
                    .iter()
                    .filter(|m| m.provides.iter().any(|s| s == slot))
                    .count();
                let fix_opts = slot_fix_options(inv, slot, &inputs, 3);
                let note = if fix_opts.is_empty() {
                    Some("已装清单与候选清单里都没有可指向的真实模块/包；先提供模块或绑定输入".to_string())
                } else {
                    None
                };
                let (bkind, reason_code, message, reason) = if provider_count == 0 {
                    (
                        "missing_module",
                        "no_installed_provider",
                        format!("槽位 {slot} 没有已装模块提供（也没有已绑定输入）"),
                        "no installed module provides this slot".to_string(),
                    )
                } else {
                    (
                        "conflict",
                        "no_compatible_assignment",
                        format!(
                            "槽位 {slot} 有 {provider_count} 个已装提供者，但与其它槽位的要求（冲突/依赖/预算）不能同时满足"
                        ),
                        "providers exist but no compatible assignment".to_string(),
                    )
                };
                slot_drafts.push(unmet(
                    id,
                    "slot",
                    path.clone(),
                    text,
                    block(
                        bkind,
                        path.clone(),
                        message,
                        reason,
                        reason_code,
                        fix_opts,
                        note,
                    ),
                ));
            }
            _ => {
                // Limit 或缺失 outcome：未知
                let detail = format!("搜索到 max_nodes 上限仍未决（槽位 {slot} 未被证明可满足/不可满足）");
                gaps.push(json!({"requirement": id, "message": detail}));
                slot_drafts.push(unknown_draft(id, "slot", path, text, detail));
            }
        }
    }

    // ---- inputs
    for (i, inp) in inputs.iter().enumerate() {
        let slot = inp.get("slot").and_then(Value::as_str).unwrap_or("").to_string();
        let id = format!("req:input:{slot}");
        let path = format!("$.order.inputs[{i}]");
        let text = format!("输入槽 {slot} 需要绑定 64 位 digest");
        let d = inp.get("digest").cloned().unwrap_or(Value::Null);
        let has = d.as_str().map(|s| s.len() == 64).unwrap_or(false);
        let input_kind = inp.get("kind").and_then(Value::as_str).unwrap_or("");
        if has {
            if input_kind == "dataset" {
                // V6-22：kind=dataset 的输入必须能在 datasets[] 清单中找到同 digest、内部一致且 slot 匹配的数据集；
                // 缺清单/缺数据集/坏 digest/slot 不符 → fail-closed（blocker），不把缺数据当作可装配。
                let digest_s = d.as_str().unwrap_or("");
                let mut ds_problem: Option<(&'static str, String)> = None;
                let mut ds_detail = String::new();
                let mut fo: Vec<Value> = Vec::new();
                match datasets {
                    None => {
                        ds_problem = Some(("dataset_missing", format!("输入槽 {slot} kind=dataset 但请求未提供 datasets[] 清单（缺 dataset listing，不当作可装配）")));
                        fo.push(fix("bind_input", &path, "order-can-build 请求带 datasets[]（nf-dataset/1 对象，从 nf dataset show/list 取）"));
                    }
                    Some(list) => {
                        let hit = list.iter().find(|x| x.get("dataset_digest").and_then(Value::as_str) == Some(digest_s));
                        match hit {
                            None => {
                                ds_problem = Some(("dataset_missing", format!("输入槽 {slot} 的 dataset digest {digest_s} 不在 datasets 清单中")));
                                fo.push(fix("bind_input", &path, "nf dataset import ... 或把对应 nf-dataset/1 放进 datasets[]"));
                            }
                            Some(ds) => {
                                if let Some(msg) = crate::dataset::dataset_integrity_problem(ds) {
                                    ds_problem = Some(("dataset_invalid", format!("输入槽 {slot} 的 dataset {digest_s} 内部一致性复核失败：{msg}")));
                                    fo.push(fix("bind_input", &path, "按 dataset-verify 修复/重新导入；不要用坏 digest 的数据集"));
                                } else {
                                    // order.inputs[].slot 是订单槽位，dataset.slot 是数据槽位库的槽位名：允许不同名（按 digest 钉住内容）。
                                    ds_detail = format!(
                                        "dataset_digest={} schema_digest={} rows_digest={} row_count={} dataset_slot={}",
                                        ds.get("dataset_digest").and_then(Value::as_str).unwrap_or(""),
                                        ds.get("schema_digest").and_then(Value::as_str).unwrap_or(""),
                                        ds.get("rows_digest").and_then(Value::as_str).unwrap_or(""),
                                        ds.get("row_count").and_then(Value::as_u64).unwrap_or(0),
                                        ds.get("slot").and_then(Value::as_str).unwrap_or(""),
                                    );
                                }
                            }
                        }
                    }
                }
                match ds_problem {
                    None => {
                        input_drafts.push(met(
                            id,
                            "input",
                            path,
                            text,
                            "order",
                            format!("$.order.inputs[{i}].digest"),
                            format!("dataset 输入 digest 已绑定（{ds_detail}）"),
                            None,
                        ));
                    }
                    Some((reason_code, message)) => {
                        static_unmet.push(id.clone());
                        input_drafts.push(unmet(
                            id,
                            "input",
                            path.clone(),
                            text,
                            block(
                                "missing_input",
                                path,
                                message,
                                "dataset input cannot be verified".to_string(),
                                reason_code,
                                fo,
                                None,
                            ),
                        ));
                    }
                }
            } else {
                input_drafts.push(met(
                    id,
                    "input",
                    path,
                    text,
                    "order",
                    format!("$.order.inputs[{i}].digest"),
                    "输入 digest 已绑定（64hex）".to_string(),
                    None,
                ));
            }
        } else {
            let mut fo = vec![fix(
                "bind_input",
                &format!("$.order.inputs[{i}].digest"),
                &format!("把槽位 {slot} 的输入绑定到 64 位 sha256"),
            )];
            if have_inventory {
                for m in inv
                    .modules
                    .iter()
                    .filter(|m| m.provides.iter().any(|s| s == &slot))
                    .take(1)
                {
                    fo.push(fix(
                        "use_alternative",
                        &m.key(),
                        &format!("或用已装模块 {} 的输出来满足槽位 {slot}", m.key()),
                    ));
                }
            }
            static_unmet.push(id.clone());
            input_drafts.push(unmet(
                id,
                "input",
                path.clone(),
                text,
                block(
                    "missing_input",
                    path,
                    format!("槽位 {slot} 的输入 digest 为 null（未绑定内容摘要）"),
                    "input digest is null".to_string(),
                    "input_digest_null",
                    fo,
                    None,
                ),
            ));
        }
    }

    // ---- plan.modules (module / version)
    for (i, m) in plan_modules.iter().enumerate() {
        let mid = m.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        let mv = m.get("version").and_then(Value::as_str).map(String::from);
        let id = match &mv {
            Some(v) => format!("req:module:{mid}@{v}"),
            None => format!("req:module:{mid}"),
        };
        let path = format!("$.plan.modules[{i}]");
        let text = match &mv {
            Some(v) => format!("模块 {mid}@{v} 需要已装"),
            None => format!("模块 {mid} 需要已装"),
        };
        if !have_inventory {
            let detail = format!("没有 inventory 快照：模块 {mid} 是否已装不可判定");
            gaps.push(json!({"requirement": id, "message": detail}));
            module_drafts.push(unknown_draft(id, "module", path, text, detail));
            continue;
        }
        let hit = inv.modules.iter().enumerate().find(|(_, x)| {
            x.id == mid && mv.as_deref().map(|v| v == x.version).unwrap_or(true)
        });
        if let Some((j, x)) = hit {
            module_drafts.push(met(
                id,
                "module",
                path,
                text,
                "inventory",
                format!("$.inventory.modules[{j}]"),
                "已装 inventory 快照中存在该模块".to_string(),
                Some(x.key()),
            ));
        } else {
            let same_id_other: Vec<(usize, &ModInfo)> = inv
                .modules
                .iter()
                .enumerate()
                .filter(|(_, x)| x.id == mid)
                .collect();
            let (bkind, reason_code) = if !same_id_other.is_empty() {
                ("version", "module_version_mismatch")
            } else {
                ("missing_module", "module_not_installed")
            };
            let mut fo: Vec<Value> = Vec::new();
            for (j, x) in same_id_other.iter().take(2) {
                fo.push(fix(
                    "change_version",
                    &x.key(),
                    &format!("inventory.modules[{j}] 已装 id={mid} 的版本 {}", x.version),
                ));
            }
            for cm in inv.c_modules.iter().filter(|x| x.id == mid).take(3) {
                fo.push(fix(
                    "install_module",
                    &cm.key(),
                    &format!("候选清单中的可装模块 {}", cm.key()),
                ));
                if let Some(p) = &cm.pack {
                    if inv.c_packs.iter().any(|(pid, _)| pid == p) {
                        fo.push(fix(
                            "install_pack",
                            p,
                            &format!("候选包 {p} 带可装模块 {}", cm.key()),
                        ));
                    }
                }
            }
            if mv.is_some() || same_id_other.is_empty() {
                fo.extend(module_alternatives(inv, &mid, mv.as_deref()));
            }
            let note = if fo.is_empty() {
                Some("候选清单里也没有该模块/同 id 的已装版本；先提供模块或安装包后再预检".to_string())
            } else {
                None
            };
            static_unmet.push(id.clone());
            module_drafts.push(unmet(
                id,
                "module",
                path.clone(),
                text,
                block(
                    bkind,
                    path,
                    format!("计划声明的模块 {mid} 未安装（plan.modules[{i}]）"),
                    "required module is not installed".to_string(),
                    reason_code,
                    fo,
                    note,
                ),
            ));
        }
    }

    // ---- plan.assets
    for (i, a) in plan_assets.iter().enumerate() {
        let key = a.get("key").and_then(Value::as_str).unwrap_or("").to_string();
        let id = format!("req:asset:{key}");
        let path = format!("$.plan.assets[{i}]");
        let text = format!("资产 {key} 需要已装");
        if !have_inventory {
            let detail = format!("没有 inventory 快照：资产 {key} 是否已装不可判定");
            gaps.push(json!({"requirement": id, "message": detail}));
            asset_drafts.push(unknown_draft(id, "asset", path, text, detail));
            continue;
        }
        let hit = inv.assets.iter().position(|x| x == &key);
        if let Some(j) = hit {
            asset_drafts.push(met(
                id,
                "asset",
                path,
                text,
                "inventory",
                format!("$.inventory.assets[{j}]"),
                "已装 inventory 快照中存在该资产".to_string(),
                Some(key.clone()),
            ));
        } else {
            let mut fo: Vec<Value> = Vec::new();
            if inv.c_assets.iter().any(|x| x == &key) {
                fo.push(fix(
                    "install_asset",
                    &key,
                    "候选清单中有该可装资产",
                ));
            }
            for m in inv
                .c_modules
                .iter()
                .filter(|m| m.provides.iter().any(|s| s == &key))
                .take(2)
            {
                fo.push(fix(
                    "install_module",
                    &m.key(),
                    &format!("候选模块 {} 提供该资产", m.key()),
                ));
            }
            let note = if fo.is_empty() {
                Some("候选清单里也没有该资产；先提供资产后再预检".to_string())
            } else {
                None
            };
            static_unmet.push(id.clone());
            asset_drafts.push(unmet(
                id,
                "asset",
                path.clone(),
                text,
                block(
                    "missing_asset",
                    path,
                    format!("计划声明的资产 {key} 未安装（plan.assets[{i}]）"),
                    "required asset is not installed".to_string(),
                    "asset_not_installed",
                    fo,
                    note,
                ),
            ));
        }
    }

    // ---- order.gates
    let mut gate_ids_seen: BTreeSet<String> = BTreeSet::new();
    for (i, g) in order_gates.iter().enumerate() {
        let gid = g.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        let mut id = format!("req:gate:{gid}");
        let mut suffix = 2;
        while gate_ids_seen.contains(&id) {
            id = format!("req:gate:{gid}#{suffix}");
            suffix += 1;
        }
        gate_ids_seen.insert(id.clone());
        let path = format!("$.order.gates[{i}]");
        let text = format!("门 {gid} 需要已装");
        if !have_inventory {
            let detail = format!("没有 inventory 快照：门 {gid} 是否已装不可判定");
            gaps.push(json!({"requirement": id, "message": detail}));
            gate_drafts.push(unknown_draft(id, "gate", path, text, detail));
            continue;
        }
        let hit = inv.gates.iter().position(|(x, _)| x == &gid);
        if let Some(j) = hit {
            gate_drafts.push(met(
                id,
                "gate",
                path,
                text,
                "inventory",
                format!("$.inventory.gates[{j}]"),
                "已装 inventory 快照中存在该门".to_string(),
                Some(gid.clone()),
            ));
        } else {
            let mut fo: Vec<Value> = Vec::new();
            if inv.c_gates.iter().any(|x| x == &gid) {
                fo.push(fix(
                    "install_gate",
                    &gid,
                    "候选清单中有该可装门",
                ));
            }
            let note = if fo.is_empty() {
                Some("候选清单里也没有该门；先提供/安装 gate 后再预检".to_string())
            } else {
                None
            };
            static_unmet.push(id.clone());
            gate_drafts.push(unmet(
                id,
                "gate",
                path.clone(),
                text,
                block(
                    "missing_gate",
                    path,
                    format!("生产单要求的门 {gid} 未安装（order.gates[{i}]）"),
                    "required gate is not installed".to_string(),
                    "gate_not_installed",
                    fo,
                    note,
                ),
            ));
        }
    }

    // ---- recipe
    let recipe = order.get("recipe").cloned().unwrap_or(Value::Null);
    if recipe.is_null() {
        let mut fo: Vec<Value> = Vec::new();
        for (rid, rv) in inv.c_recipes.iter().take(2) {
            fo.push(fix(
                "install_recipe",
                &format!("{rid}@{rv}"),
                "候选清单中的可装配方",
            ));
        }
        static_unmet.push("req:recipe".to_string());
        let note = if fo.is_empty() {
            Some("候选清单里没有可装配方；先在 order.recipe 绑定 id/version/digest".to_string())
        } else {
            None
        };
        recipe_draft = Some(unmet(
            "req:recipe".to_string(),
            "recipe",
            "$.order.recipe".to_string(),
            "做法锁（recipe）需要绑定".to_string(),
            block(
                "missing_recipe",
                "$.order.recipe".to_string(),
                "生产单 recipe 仍为 null（未锁做法）".to_string(),
                "recipe is not pinned".to_string(),
                "recipe_missing",
                fo,
                note,
            ),
        ));
    } else {
        let rid = recipe.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        let rv = recipe.get("version").and_then(Value::as_str).unwrap_or("").to_string();
        let rd = recipe.get("digest").and_then(Value::as_str).map(String::from);
        if !have_inventory {
            let detail = format!("没有 inventory 快照：recipe {rid}@{rv} 是否已装不可判定");
            gaps.push(json!({"requirement": "req:recipe", "message": detail}));
            recipe_draft = Some(unknown_draft(
                "req:recipe".to_string(),
                "recipe",
                "$.order.recipe".to_string(),
                format!("做法锁 {rid}@{rv} 需要已装"),
                detail,
            ));
        } else {
            let hit = inv
                .recipes
                .iter()
                .enumerate()
                .find(|(_, (i, v, _))| i == &rid && v == &rv);
            match hit {
                Some((j, (_, _, idig))) => {
                    let digest_ok = match (rd.as_deref(), idig.as_deref()) {
                        (Some(a), Some(b)) => a == b,
                        _ => true,
                    };
                    if digest_ok {
                        recipe_draft = Some(met(
                            "req:recipe".to_string(),
                            "recipe",
                            "$.order.recipe".to_string(),
                            format!("做法锁 {rid}@{rv} 需要已装"),
                            "inventory",
                            format!("$.inventory.recipes[{j}]"),
                            "已装 inventory 快照中存在同 id+version 的 recipe（digest 相符）"
                                .to_string(),
                            Some(format!("{rid}@{rv}")),
                        ));
                    } else {
                        let path = "$.order.recipe.digest".to_string();
                        static_unmet.push("req:recipe".to_string());
                        recipe_draft = Some(unmet(
                            "req:recipe".to_string(),
                            "recipe",
                            path.clone(),
                            format!("做法锁 {rid}@{rv} 的 digest 必须相符"),
                            block(
                                "version",
                                path,
                                format!("recipe {rid}@{rv} 的 digest 与已装快照不一致"),
                                "recipe digest mismatch".to_string(),
                                "recipe_digest_mismatch",
                                vec![fix(
                                    "bind_recipe",
                                    "$.order.recipe.digest",
                                    "把 order.recipe.digest 改成已装 recipe 的 digest（或重新安装该 recipe）",
                                )],
                                None,
                            ),
                        ));
                    }
                }
                None => {
                    let mut fo: Vec<Value> = Vec::new();
                    let same_other: Vec<(String, String)> = inv
                        .recipes
                        .iter()
                        .filter(|(i, _, _)| i == &rid)
                        .map(|(_, v, _)| (rid.clone(), v.clone()))
                        .collect();
                    for (i2, v2) in same_other.iter().take(2) {
                        fo.push(fix(
                            "change_version",
                            &format!("{i2}@{v2}"),
                            "已装同 id 的另一版本",
                        ));
                    }
                    for (i2, v2) in inv.c_recipes.iter().filter(|(i, _)| i == &rid).take(2) {
                        fo.push(fix(
                            "install_recipe",
                            &format!("{i2}@{v2}"),
                            "候选清单中的同 id 可装配方",
                        ));
                    }
                    let note = if fo.is_empty() {
                        Some("候选清单里没有该 recipe；先提供 recipe 包后再预检".to_string())
                    } else {
                        None
                    };
                    static_unmet.push("req:recipe".to_string());
                    recipe_draft = Some(unmet(
                        "req:recipe".to_string(),
                        "recipe",
                        "$.order.recipe".to_string(),
                        format!("做法锁 {rid}@{rv} 需要已装"),
                        block(
                            if same_other.is_empty() {
                                "missing_recipe"
                            } else {
                                "version"
                            },
                            "$.order.recipe".to_string(),
                            format!("做法锁 {rid}@{rv} 未在 inventory.recipes 里找到"),
                            "recipe is not installed at the pinned version".to_string(),
                            if same_other.is_empty() {
                                "recipe_not_installed"
                            } else {
                                "recipe_version_mismatch"
                            },
                            fo,
                            note,
                        ),
                    ));
                }
            }
        }
    }

    // ---- targets（至少一个 required）
    let has_required_target = order
        .get("targets")
        .and_then(Value::as_array)
        .map(|a| {
            a.iter()
                .any(|t| t.get("required").and_then(Value::as_bool) == Some(true))
        })
        .unwrap_or(false);
    if has_required_target {
        target_draft = Some(met(
            "req:target:required".to_string(),
            "target",
            "$.order.targets".to_string(),
            "至少一个 required 输出目标".to_string(),
            "order",
            "$.order.targets".to_string(),
            "存在 required=true 的 target".to_string(),
            None,
        ));
    } else {
        static_unmet.push("req:target:required".to_string());
        target_draft = Some(unmet(
            "req:target:required".to_string(),
            "target",
            "$.order.targets".to_string(),
            "至少一个 required 输出目标".to_string(),
            block(
                "missing_target",
                "$.order.targets".to_string(),
                "生产单没有 required=true 的输出目标".to_string(),
                "no required target".to_string(),
                "required_target_missing",
                vec![fix(
                    "add_target",
                    "$.order.targets",
                    "加一个 required:true 的 {form,format,profile} 目标",
                )],
                None,
            ),
        ));
    }

    // ---- budget
    if let Some(b) = inv.budget {
        let bpath = "$.inventory.budget".to_string();
        let btext = format!("总成本 ≤ 预算 {b}");
        match &search_result {
            Some(SolveOutcome::Sat { cost, .. }) => {
                if *cost <= b {
                    budget_draft = Some(met(
                        "req:budget".to_string(),
                        "budget",
                        bpath,
                        btext,
                        "witness",
                        "witness.cost".to_string(),
                        format!("witness.cost={cost} ≤ budget={b}"),
                        None,
                    ));
                } else {
                    budget_draft = Some(unmet(
                        "req:budget".to_string(),
                        "budget",
                        bpath.clone(),
                        btext,
                        block(
                            "budget",
                            bpath,
                            format!("witness.cost={cost} 超过预算 {b}"),
                            "cost exceeds budget".to_string(),
                            "budget_exceeded",
                            vec![fix("raise_budget", &cost.to_string(), "预算至少提高到 witness 成本")],
                            None,
                        ),
                    ));
                }
            }
            Some(SolveOutcome::Unsat { .. }) => {
                if let Some(min_cost) = budget_cause {
                    budget_draft = Some(unmet(
                        "req:budget".to_string(),
                        "budget",
                        bpath.clone(),
                        btext,
                        block(
                            "budget",
                            bpath,
                            format!("预算 {b} 太低：去掉预算后可满足，最省成本 {min_cost}"),
                            "budget too low for any feasible assignment".to_string(),
                            "budget_exceeded",
                            vec![fix(
                                "raise_budget",
                                &min_cost.to_string(),
                                &format!("把 budget 至少提高到 {min_cost}（去掉预算约束后的可满足成本）"),
                            )],
                            None,
                        ),
                    ));
                } else if have_inventory {
                    let detail = format!("预算 {b} 不是阻断的主因（无可满足方案）；未把预算记作满足");
                    gaps.push(json!({"requirement": "req:budget", "message": detail}));
                    budget_draft = Some(unknown_draft(
                        "req:budget".to_string(),
                        "budget",
                        bpath,
                        btext,
                        detail,
                    ));
                }
            }
            _ => {
                let detail = format!("搜索到 max_nodes 上限仍未决：预算 {b} 下是否可满足未证明");
                gaps.push(json!({"requirement": "req:budget", "message": detail}));
                budget_draft = Some(unknown_draft(
                    "req:budget".to_string(),
                    "budget",
                    bpath,
                    btext,
                    detail,
                ));
            }
        }
    } else if have_inventory && hit_limit {
        // no budget requirement: nothing extra
    }

    // ---- 汇总 drafts（固定顺序：slot → input → module → asset → gate → recipe → target → budget）
    let mut drafts: Vec<Draft> = Vec::new();
    drafts.extend(slot_drafts);
    drafts.extend(input_drafts);
    drafts.extend(module_drafts);
    drafts.extend(asset_drafts);
    drafts.extend(gate_drafts);
    if let Some(d) = recipe_draft {
        drafts.push(d);
    }
    if let Some(d) = target_draft {
        drafts.push(d);
    }
    if let Some(d) = budget_draft {
        drafts.push(d);
    }

    // ---- 生成 requirements + blockers（blocker id 依出现顺序分配）
    let mut requirements: Vec<Value> = Vec::with_capacity(drafts.len());
    let mut blockers: Vec<Value> = Vec::with_capacity(drafts.len());
    for d in &drafts {
        if let Some(b) = &d.blocker {
            let bid = format!("blk:{}", blockers.len() + 1);
            let mut ev = json!({"kind": "blocker", "ref": bid});
            if !b.reason.is_empty() {
                ev["detail"] = json!(b.reason);
            }
            let mut bo = json!({
                "id": bid,
                "kind": b.kind,
                "path": b.path,
                "message": b.message,
                "reason": b.reason,
                "reason_code": b.reason_code,
                "requirements": [d.id],
                "fix_options": b.fix_options,
            });
            if let Some(note) = &b.fix_note {
                bo["fix_note"] = json!(note);
            }
            blockers.push(bo);
            requirements.push(json!({
                "id": d.id, "kind": d.kind, "path": d.path, "text": d.text,
                "status": d.status, "evidence": ev
            }));
        } else {
            let mut ev = json!({"kind": d.ev_kind, "ref": d.ev_ref});
            if !d.ev_detail.is_empty() {
                ev["detail"] = json!(d.ev_detail);
            }
            if let Some(p) = &d.producer {
                ev["producer"] = json!(p);
            }
            requirements.push(json!({
                "id": d.id, "kind": d.kind, "path": d.path, "text": d.text,
                "status": d.status, "evidence": ev
            }));
        }
    }

    // ---- 未知需求进 gaps（未知 status 的草稿统一补一条 gap）
    for d in &drafts {
        if d.status == "unknown" && !gaps.iter().any(|g| g.get("requirement") == Some(&json!(d.id))) {
            gaps.push(json!({"requirement": d.id, "message": format!("{}：未知（inventory 缺失或搜索未决）", d.text)}));
        }
    }
    if hit_limit {
        gaps.push(json!({"message": format!("搜索节点达到 max_nodes={max_nodes} 上限仍未决（hit_limit=true）；未给出 cannot_build 结论")}));
    }
    if !have_inventory {
        gaps.push(json!({"message": "没有提供 inventory 快照（inventory=null）：不把候选清单当成已装；inventory 依赖的 requirements 为 unknown"}));
    }

    // ---- V6-24：stale 报告计入预检（stale/unknown 均阻断交付；ignore ack 不解除阻断）
    let mut stale_summary_value: Option<Value> = None;
    let mut stale_unknown = false;
    if let Some(sv) = stale {
        let summary = &sv["summary"];
        let stale_n = summary["stale"].as_u64().unwrap_or(0);
        let unknown_n = summary["unknown"].as_u64().unwrap_or(0);
        let state = sv["state"].as_str().unwrap_or("unknown");
        let blocking = stale_n > 0 || unknown_n > 0;
        let rd = sv["report_digest"].as_str().unwrap_or("");
        stale_summary_value = Some(json!({
            "counted": true, "state": state, "blocking": blocking, "can_deliver": !blocking,
            "report_digest": rd,
            "summary": {
                "stale": stale_n, "fresh": summary["fresh"].as_u64().unwrap_or(0),
                "unknown": unknown_n, "stale_outputs": summary["stale_outputs"].as_u64().unwrap_or(0),
            },
        }));
        if stale_n > 0 {
            let bid = format!("blk:{}", blockers.len() + 1);
            let req_id = "req:stale:data".to_string();
            blockers.push(json!({
                "id": bid, "kind": "stale", "path": "$.stale",
                "message": format!("数据陈旧：{stale_n} 个 stale 项、{unknown_n} 个 unknown 项未处理（state={state}）——旧稿可看，但不得当新数交付"),
                "reason": "stale data: recorded digest != current active dataset/value digest",
                "reason_code": "data_stale",
                "requirements": [req_id],
                "fix_options": [{
                    "action": "none", "target": "stale-recompute",
                    "why": "运行 nf stale recompute --confirm 只重算受影响项；ignore 仅记录 ack，不解除交付阻断",
                }],
            }));
            requirements.push(json!({
                "id": req_id, "kind": "stale", "path": "$.stale", "text": "数据依赖新鲜（stale_data）",
                "status": "unmet", "evidence": {"kind": "blocker", "ref": bid, "detail": rd},
            }));
        }
        if unknown_n > 0 {
            let bid = format!("blk:{}", blockers.len() + 1);
            let req_id = if stale_n > 0 { "req:stale:unknown".to_string() } else { "req:stale:data".to_string() };
            blockers.push(json!({
                "id": bid, "kind": "stale", "path": "$.stale",
                "message": format!("数据依赖无法确认：{unknown_n} 个 unknown 项（state={state}）——unknown 不等于 fresh，不得当新数交付"),
                "reason": "unknown data dependency: no recorded digest or slot/dataset/node unresolved",
                "reason_code": "data_stale_unknown",
                "requirements": [req_id],
                "fix_options": [{
                    "action": "none", "target": "stale-check",
                    "why": "修复缺失槽位/数据集/节点/输出 manifest 后重跑 nf stale check；unknown 不可当 fresh 交付",
                }],
            }));
            requirements.push(json!({
                "id": req_id, "kind": "stale", "path": "$.stale", "text": "数据依赖可确认（unknown != fresh）",
                "status": if stale_n > 0 { "unmet" } else { "unknown" },
                "evidence": {"kind": "blocker", "ref": bid, "detail": rd},
            }));
            stale_unknown = true;
        }
    }

    let unmet_ids: Vec<String> = drafts
        .iter()
        .filter(|d| d.status == "unmet")
        .map(|d| d.id.clone())
        .collect();
    let any_unknown = drafts.iter().any(|d| d.status == "unknown") || stale_unknown;
    let has_blockers = !blockers.is_empty();

    let verdict = if has_blockers {
        "cannot_build"
    } else if any_unknown || hit_limit {
        "unknown"
    } else if witness_ok {
        "can_build"
    } else {
        "cannot_build"
    };

    // ---- unsat_core / reasons
    let mut unsat_core: Vec<String> = Vec::new();
    let mut reasons: Vec<String> = Vec::new();
    if verdict == "cannot_build" {
        for b in &blockers {
            if let Some(m) = b.get("message").and_then(Value::as_str) {
                reasons.push(m.to_string());
            }
        }
        if !reasons.is_empty() {
            reasons.sort();
            reasons.dedup();
        }
        if !static_unmet.is_empty() {
            unsat_core = vec![static_unmet[0].clone()];
        } else if solved_unsat {
            let core = compute_mus(inv, &need_slots, inv.budget, max_nodes);
            unsat_core = core;
        }
        if unsat_core.is_empty() {
            if let Some(first) = unmet_ids.first() {
                unsat_core = vec![first.clone()];
            }
        }
        if unsat_core.is_empty() && stale.is_some() {
            let sv = stale.unwrap();
            if sv["summary"]["stale"].as_u64().unwrap_or(0) > 0 || sv["summary"]["unknown"].as_u64().unwrap_or(0) > 0 {
                unsat_core = vec!["req:stale:data".to_string()];
            }
        }
    }

    // ---- witness
    let mut witness_value = Value::Null;
    if verdict == "can_build" {
        if let Some(SolveOutcome::Sat {
            selection,
            fills,
            cost,
            ..
        }) = &search_result
        {
            let mut covered: Vec<String> = requirements
                .iter()
                .filter(|r| r.get("status").and_then(Value::as_str) == Some("met"))
                .filter_map(|r| r.get("id").and_then(Value::as_str).map(String::from))
                .collect();
            covered.sort();
            covered.dedup();
            let mut fills_obj = serde_json::Map::new();
            for (k, v) in fills {
                fills_obj.insert(k.clone(), json!(v));
            }
            let mut w = json!({
                "selection": selection,
                "fills": Value::Object(fills_obj),
                "cost": cost,
                "covered_requirements": covered,
            });
            let wd = digest_value(&w)?;
            w["witness_digest"] = json!(wd);
            witness_value = w;
        }
    }

    // ---- search 统计
    let (nodes, limit, hit, exhausted) = match &search_result {
        Some(SolveOutcome::Sat { nodes, .. }) => (*nodes, max_nodes, false, false),
        Some(SolveOutcome::Unsat { nodes }) => (*nodes, max_nodes, false, true),
        Some(SolveOutcome::Limit { nodes }) => (*nodes, max_nodes, true, false),
        None => (0, max_nodes, false, false),
    };

    // ---- summary
    let count_status = |s: &str| -> usize {
        requirements
            .iter()
            .filter(|r| r.get("status").and_then(Value::as_str) == Some(s))
            .count()
    };
    let blockers_with_fix = blockers
        .iter()
        .filter(|b| {
            b.get("fix_options")
                .and_then(Value::as_array)
                .map(|a| !a.is_empty())
                .unwrap_or(false)
        })
        .count();

    let mut report = json!({
        "schema": SCHEMA_VALUE,
        "verdict": verdict,
        "order_ref": {
            "order_id": order_id,
            "revision": revision,
            "canonical_digest": canonical_digest,
        },
        "plan_digest": plan_digest,
        "inventory_digest": inventory_digest,
        "policy_version": POLICY_VERSION,
        "requirements": requirements,
        "blockers": blockers,
        "witness": witness_value,
        "unsat_core": unsat_core,
        "reasons": reasons,
        "search": {
            "engine": "plan-solve",
            "nodes": nodes,
            "limit": limit,
            "hit_limit": hit,
            "timed_out": false,
            "exhausted": exhausted,
        },
        "assumptions": {
            "plan_engine": crate::ABI_VERSION,
            "inventory_source": inventory
                .and_then(|i| i.get("source"))
                .and_then(Value::as_str)
                .unwrap_or(if have_inventory { "inline" } else { "missing" }),
        },
        "summary": {
            "requirements_total": requirements.len(),
            "met": count_status("met"),
            "unmet": count_status("unmet"),
            "unknown": count_status("unknown"),
            "blockers": blockers.len(),
            "blockers_with_fix": blockers_with_fix,
        },
        "gaps": gaps,
    });
    if let Some(ss) = stale_summary_value {
        report["stale"] = ss;
    }
    let d = digest_value(&report)?;
    report["can_build_digest"] = Value::String(d);

    let self_issues = validate(SCHEMA_NAME, &report);
    if let Some(first) = self_issues.first() {
        return Err(CoreError::new("NF-CAN-003")
            .with_message(format!(
                "可满足性预检结果未过 nf-can-build schema 自检：{}（path={}）",
                first.message, first.path
            ))
            .at(first.path.clone())
            .with_exit(3));
    }
    Ok(report)
}

/// 删除式收缩：从「全部槽位需求 + 预算」里逐个删，仍 unsat 就删掉；留下一个报告核心。
/// 只在求解完全耗尽（Unsat）时调用。不超过 MUS_MAX_ITEMS 才收缩，否则如实报全集。
fn compute_mus(inv: &InvData, need_slots: &[String], budget: Option<u64>, limit: u64) -> Vec<String> {
    let n_slots = need_slots.len();
    let has_budget = budget.is_some();
    let total = n_slots + if has_budget { 1 } else { 0 };
    let ids_of = |idx: &BTreeSet<usize>| -> Vec<String> {
        let mut out: Vec<String> = Vec::new();
        for &i in idx {
            if i < n_slots {
                out.push(format!("req:slot:{}", need_slots[i]));
            } else {
                out.push("req:budget".to_string());
            }
        }
        out
    };
    let solve_subset = |idx: &BTreeSet<usize>| -> SolveOutcome {
        let slots: Vec<String> = idx
            .iter()
            .filter(|i| **i < n_slots)
            .map(|i| need_slots[*i].clone())
            .collect();
        let b = if has_budget && idx.contains(&n_slots) {
            budget
        } else {
            None
        };
        run_solver(inv, &slots, b, limit)
    };
    let full: BTreeSet<usize> = (0..total).collect();
    if total == 0 || total > MUS_MAX_ITEMS {
        return ids_of(&full);
    }
    match solve_subset(&full) {
        SolveOutcome::Unsat { .. } => {}
        _ => return ids_of(&full),
    }
    let mut core = full;
    for i in 0..total {
        if !core.contains(&i) {
            continue;
        }
        let mut trial = core.clone();
        trial.remove(&i);
        match solve_subset(&trial) {
            SolveOutcome::Unsat { .. } => {
                core = trial;
            }
            _ => {}
        }
    }
    let mut out = ids_of(&core);
    out.sort();
    out.dedup();
    out
}

/// op \`order-can-build\`：{order, plan, inventory?, max_nodes?} → nf-can-build/1（exit 0）。
/// 只读纯函数；verdict 是答案不是错误（cannot_build/unknown 都 exit 0）。
pub fn order_can_build(req: &Value) -> OpOutcome {
    let order = req_value(req, "order")?;
    let plan = req_value(req, "plan")?;
    let inventory = match req.get("inventory") {
        None | Some(Value::Null) => None,
        Some(v) => Some(v),
    };
    let max_nodes = match req.get("max_nodes") {
        None | Some(Value::Null) => DEFAULT_MAX_NODES,
        Some(v) => v
            .as_u64()
            .ok_or_else(|| crate::ops::usage("max_nodes 必须是正整数"))?,
    };
    // V6-22：可选 datasets[]（nf-dataset/1 对象）用于 kind=dataset 的输入校验；不给则 dataset 输入 fail-closed。
    let datasets_owned = req.get("datasets").and_then(Value::as_array).cloned();
    // V6-24：可选 stale 报告（nf-data-stale/1）；给了就计入 stale 统计 + blocker（stale/unknown 阻断）。
    let stale_owned: Option<Value> = match req.get("stale") {
        None | Some(Value::Null) => None,
        Some(v) if v.is_object() => Some(v.clone()),
        Some(_) => {
            return Err(CoreError::new("NF-STALE-009")
                .with_message("stale 必须是 nf-data-stale/1 报告对象")
                .at("$.stale")
                .with_exit(1))
        }
    };
    let report = build_can_build(order, plan, inventory, max_nodes, datasets_owned.as_deref(), stale_owned.as_ref())?;
    // V6-25：可选长度预算检查/复核（nf-length-check/1 或 nf-length-verify/1）；计入 length blockers。
    let mut report = report;
    if let Some(lv) = req.get("length").filter(|v| !v.is_null()) {
        crate::length_budget::apply_to_can_build(&mut report, lv)?;
    }
    // V6-29：交付形态预检（order.delivery_form × 可选 delivery={units:[id|{id,kind?}],formats:[...]}）。
    // 旧单无 delivery_form 且未给 delivery → 不改报告（旧 digest 不变，显式 legacy 语义）。
    let delivery_owned: Option<Value> = match req.get("delivery") {
        None | Some(Value::Null) => None,
        Some(v) if v.is_object() || v.is_array() => Some(v.clone()),
        Some(_) => {
            return Err(CoreError::new("NF-DF-006")
                .with_message("delivery 必须是 {units:[...], formats:[...]} 对象或 units 数组")
                .at("$.delivery")
                .with_exit(3));
        }
    };
    let root_s = req.get("root").and_then(Value::as_str).filter(|s| !s.is_empty());
    crate::delivery_form::apply_to_can_build(&mut report, order, root_s.map(std::path::Path::new), delivery_owned.as_ref())?;
    Ok((0, report))
}
