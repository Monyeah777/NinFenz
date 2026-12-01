//! 0.4 P1 执行器：`assemble-run / assemble-resume / assemble-rollback / assemble-inspect`。
//!
//! 契约（`app/docs/CONTRACT.md` §5.13）：
//! - 计划只接受 `nf-assembly-plan/2`（v1 没有 executor，不可执行）；
//! - 检查点目录：`run.json`（`nf-run/1`）+ `.journal` + `plan.json` + 每步 `Sxx/artifact.json`；
//! - `mode`：`dry_run`（零写盘）/ `step`（跑一步）/ `until`（跑到指定步）/ `all`；
//! - gate 步不执行，`status=awaiting_gate`；`assemble-resume` 必须显式 `confirm_gate=true`
//!   （`NF-ASM-009`），端壳不得自动置真；
//! - 计划变更后 resume：首个 `inputs_digest` 变化的步及其下游标 stale 并报 `NF-ASM-011`；
//!   `recompute=true` 才重算；
//! - 回滚：按步逆序删除产物、重写状态，目录逐字节回到该检查点（journal 由状态派生，
//!   所以回滚后 journal 也一致，不做「先写完再删」的假回滚）。
//!
//! 纪律：所有落盘内容都是状态的**确定性函数**（无时间戳/无绝对路径/键序固定），
//! 因此「同输入两次运行逐字节一致」与「回滚后逐字节一致」是同一条性质的两面。

use super::*;
use crate::canonical::digest_value;
use crate::fsutil;
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};

const RUN_SCHEMA: &str = "nf-run/1";
const ARTIFACT_SCHEMA: &str = "nf-step-artifact/1";
const MODES: [&str; 4] = ["dry_run", "step", "until", "all"];

fn io_err(ctx: &str, path: &Path, e: std::io::Error) -> CoreError {
    CoreError::new("NF-E-004")
        .with_message(format!("{ctx}：{}（{e}）", path.display()))
        .with_exit(2)
}

fn read_json(path: &Path, what: &str) -> Result<Value, CoreError> {
    let bytes = fs::read(path).map_err(|e| io_err(&format!("{what} 读不到"), path, e))?;
    let v: Value = crate::canonical::parse_json_bytes(&bytes).map_err(|e| {
        CoreError::new("NF-E-002")
            .with_message(format!("{what} 不是合法 JSON：{}", e.message))
            .with_exit(2)
    })?;
    Ok(v)
}

/// 原子写：先写 `.tmp` 再 rename（同目录内 rename 在各平台都是替换语义）。
fn write_atomic(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    let mut tmp = path.as_os_str().to_os_string();
    tmp.push(".tmp");
    let tmp = PathBuf::from(tmp);
    fsutil::write_bytes(&tmp, bytes)?;
    fs::rename(&tmp, path).map_err(|e| io_err("替换失败", path, e))
}

fn write_json(path: &Path, value: &Value) -> Result<(), CoreError> {
    write_atomic(path, &crate::canonical::canonical_bytes(value)?)
}

fn plan_steps(plan: &Value) -> Result<Vec<Value>, CoreError> {
    let kind = plan.get("schema").and_then(|v| v.as_str()).unwrap_or("");
    if kind != "nf-assembly-plan/2" {
        return Err(CoreError::new("NF-ASM-008")
            .with_message(format!("执行计划必须是 nf-assembly-plan/2（收到 {kind}）"))
            .with_exit(1));
    }
    let steps = plan
        .get("steps")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default();
    if steps.is_empty() {
        return Err(CoreError::new("NF-ASM-008")
            .with_message("计划没有 step，无法执行")
            .with_exit(1));
    }
    // 粒度开关：本版只实现 module 级；paragraph/slot 置 true 必须 fail-closed，
    // 不许静默忽略（否则用户以为切了深度，产物却没变）。
    if let Some(g) = plan.get("granularity") {
        for level in ["paragraph", "slot"] {
            if g.get(level).and_then(|v| v.as_bool()).unwrap_or(false) {
                return Err(CoreError::new("NF-ASM-013")
                    .with_message(format!(
                        "粒度 {level} 尚未实现（本版只支持 module 级装配）；请置 false 或等待后续版本"
                    ))
                    .with_exit(3));
            }
        }
    }
    Ok(steps)
}

fn step_id(step: &Value) -> String {
    step.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string()
}

fn step_inputs_digest(step: &Value) -> String {
    if let Some(d) = step.get("inputs_digest").and_then(|v| v.as_str()) {
        if !d.is_empty() {
            return d.to_string();
        }
    }
    let base = json!({
        "inputs": step.get("inputs").cloned().unwrap_or(json!([])),
        "outputs": step.get("outputs").cloned().unwrap_or(json!([])),
        "params": step.get("params").cloned().unwrap_or(json!({})),
    });
    digest_value(&base).unwrap_or_default()
}

fn artifact_for(plan_digest: &str, step: &Value) -> Value {
    let inputs_digest = step_inputs_digest(step);
    let params = step.get("params").cloned().unwrap_or(json!({}));
    let params_digest = digest_value(&params).unwrap_or_default();
    let result_digest = digest_value(&json!({
        "plan_digest": plan_digest,
        "step": step_id(step),
        "node": step.get("node").cloned().unwrap_or(Value::Null),
        "executor": step.get("executor").cloned().unwrap_or(Value::Null),
        "inputs_digest": inputs_digest,
        "params_digest": params_digest,
    }))
    .unwrap_or_default();
    json!({
        "schema": ARTIFACT_SCHEMA,
        "step": step_id(step),
        "node": step.get("node").cloned().unwrap_or(Value::Null),
        "executor": step.get("executor").cloned().unwrap_or(Value::Null),
        "inputs_digest": inputs_digest,
        "params_digest": params_digest,
        "result_digest": result_digest,
    })
}

fn state_steps(state: &Value) -> Vec<Value> {
    state.get("steps").and_then(|v| v.as_array()).cloned().unwrap_or_default()
}

fn set_steps(state: &mut Value, steps: Vec<Value>) {
    state["steps"] = Value::Array(steps);
}

fn next_pending(steps: &[Value]) -> Value {
    steps
        .iter()
        .find(|s| s.get("status").and_then(|v| v.as_str()).unwrap_or("pending") == "pending")
        .and_then(|s| s.get("id").cloned())
        .unwrap_or(Value::Null)
}

/// journal 由状态派生（不是追加日志）：回滚后重写即一致，不存在「删产物但日志留着」的脏态。
fn journal_text(state: &Value) -> String {
    let mut lines: Vec<String> = Vec::new();
    let mut seq = 0u64;
    lines.push(
        json!({
            "seq": seq,
            "event": "run",
            "plan_digest": state.get("plan_digest").cloned().unwrap_or(Value::Null),
            "mode": state.get("mode").cloned().unwrap_or(Value::Null),
        })
        .to_string(),
    );
    for s in state_steps(state) {
        let st = s.get("status").and_then(|v| v.as_str()).unwrap_or("pending");
        if st == "done" {
            seq += 1;
            lines.push(
                json!({
                    "seq": seq,
                    "event": "step",
                    "step": s.get("id").cloned().unwrap_or(Value::Null),
                    "artifact_digest": s.get("artifact_digest").cloned().unwrap_or(Value::Null),
                })
                .to_string(),
            );
        }
    }
    if state.get("status").and_then(|v| v.as_str()) == Some("awaiting_gate") {
        seq += 1;
        lines.push(
            json!({
                "seq": seq,
                "event": "gate",
                "step": state.get("next").cloned().unwrap_or(Value::Null),
            })
            .to_string(),
        );
    }
    let mut out = lines.join("\n");
    out.push('\n');
    out
}

fn persist(state: &Value, run_dir: &Path) -> Result<(), CoreError> {
    write_json(&run_dir.join("run.json"), state)?;
    write_atomic(&run_dir.join(".journal"), journal_text(state).as_bytes())?;
    Ok(())
}

fn new_state(plan: &Value, steps: &[Value], mode: &str) -> Value {
    let plan_digest = digest_value(plan).unwrap_or_default();
    let rows: Vec<Value> = steps
        .iter()
        .map(|s| {
            json!({
                "id": step_id(s),
                "node": s.get("node").cloned().unwrap_or(Value::Null),
                "executor": s.get("executor").cloned().unwrap_or(Value::Null),
                "status": "pending",
                "inputs_digest": step_inputs_digest(s),
                "artifact": Value::Null,
                "artifact_digest": Value::Null,
            })
        })
        .collect();
    let next = next_pending(&rows);
    json!({
        "schema": RUN_SCHEMA,
        "run_id": &plan_digest[..16.min(plan_digest.len())],
        "plan_digest": plan_digest,
        "pipeline": plan.get("pipeline").cloned().unwrap_or(json!({})),
        "mode": mode,
        "status": "stopped",
        "steps": rows,
        "next": next,
        "gate": Value::Null,
        "stale": [],
    })
}

/// 执行一步；gate 步由调用方拦截，这里只处理可执行步。
fn execute_step(
    state: &mut Value,
    idx: usize,
    plan_digest: &str,
    run_dir: &Path,
    dry: bool,
) -> Result<(), CoreError> {
    let steps = state_steps(state);
    let step = steps[idx].clone();
    let artifact = artifact_for(plan_digest, &step);
    let artifact_digest = digest_value(&artifact)?;
    if !dry {
        let dir = run_dir.join(step_id(&step));
        write_json(&dir.join("artifact.json"), &artifact)?;
    }
    let mut rows = state_steps(state);
    rows[idx]["status"] = Value::String("done".into());
    rows[idx]["artifact"] = Value::String(format!("{}/artifact.json", step_id(&step)));
    rows[idx]["artifact_digest"] = Value::String(artifact_digest);
    set_steps(state, rows);
    Ok(())
}

fn is_gate(step: &Value) -> bool {
    step.get("executor").and_then(|v| v.as_str()) == Some("gate")
}

/// 从 idx 起按 mode 推进；返回停下的原因（completed / stop / gate）。
fn advance(
    state: &mut Value,
    plan_steps: &[Value],
    start: usize,
    mode: &str,
    until: Option<&str>,
    run_dir: Option<&Path>,
    dry: bool,
) -> Result<(), CoreError> {
    let plan_digest = state
        .get("plan_digest")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    for idx in start..plan_steps.len() {
        let step = plan_steps[idx].clone();
        if is_gate(&step) {
            state["status"] = Value::String("awaiting_gate".into());
            state["next"] = step.get("id").cloned().unwrap_or(Value::Null);
            state["gate"] = json!({
                "step": step.get("id").cloned().unwrap_or(Value::Null),
                "prompt": step.get("gate").and_then(|g| g.get("prompt")).cloned()
                    .unwrap_or(Value::Null),
                "block_on": step.get("gate").and_then(|g| g.get("block_on")).cloned()
                    .unwrap_or(Value::Null),
            });
            return Ok(());
        }
        let dir = run_dir.ok_or_else(|| usage("assemble-run 需要 run_dir（dry_run 除外）"))?;
        execute_step(state, idx, &plan_digest, dir, dry)?;
        state["gate"] = Value::Null;
        // 每步落检查点：进程被杀后 resume 只依赖 run.json 已记录的状态（不靠内存）。
        if !dry {
            let rows = state_steps(state);
            state["next"] = next_pending(&rows);
            persist(state, dir)?;
        }
        let reached_until = until.map(|u| u == step_id(&step)).unwrap_or(false);
        if mode == "step" || (mode == "until" && reached_until) {
            let rows = state_steps(state);
            state["status"] = Value::String("stopped".into());
            state["next"] = next_pending(&rows);
            return Ok(());
        }
    }
    state["status"] = Value::String("completed".into());
    state["next"] = Value::Null;
    state["gate"] = Value::Null;
    Ok(())
}

pub fn assemble_run(req: &Value) -> OpOutcome {
    let plan = req_value(req, "plan")?;
    let steps = plan_steps(plan)?;
    let mode = opt_str(req, "mode")?.unwrap_or("all");
    if !MODES.contains(&mode) {
        return Err(usage(format!("mode 必须是 {}", MODES.join("/"))));
    }
    let until = opt_str(req, "until")?;
    if mode == "until" && until.is_none() {
        return Err(usage("mode=until 需要 until=<step id>"));
    }
    if let Some(u) = until {
        if !steps.iter().any(|s| step_id(s) == u) {
            return Err(usage(format!("until 指向不存在的 step：{u}")));
        }
    }
    let dry = mode == "dry_run";
    let run_dir = match opt_str(req, "run_dir")? {
        Some(d) => {
            if d.is_empty() {
                return Err(usage("run_dir 不能为空"));
            }
            Some(PathBuf::from(d))
        }
        None => None,
    };
    let run_dir = if dry {
        // dry_run 零写盘：给一个不落盘的占位目录，execute_step 只在 dry=false 时写。
        run_dir
    } else {
        match run_dir {
            Some(d) => {
                fs::create_dir_all(&d).map_err(|e| io_err("run_dir 创建失败", &d, e))?;
                Some(d)
            }
            None => return Err(usage("assemble-run 需要 run_dir（dry_run 除外）")),
        }
    };
    if !dry {
        if let Some(d) = &run_dir {
            write_json(&d.join("plan.json"), plan)?;
        }
    }
    let mut state = new_state(plan, &steps, mode);
    state["status"] = Value::String("stopped".into());
    advance(&mut state, &steps, 0, mode, until, run_dir.as_deref(), dry)?;
    if !dry {
        if let Some(d) = &run_dir {
            persist(&state, d)?;
        }
    }
    Ok((0, state))
}

fn load_run(run_dir: &Path) -> Result<Value, CoreError> {
    let state = read_json(&run_dir.join("run.json"), "run.json")?;
    if state.get("schema").and_then(|v| v.as_str()) != Some(RUN_SCHEMA) {
        return Err(CoreError::new("NF-E-002")
            .with_message("run.json 不是 nf-run/1")
            .with_exit(2));
    }
    Ok(state)
}

pub fn assemble_inspect(req: &Value) -> OpOutcome {
    let run_dir = PathBuf::from(req_str(req, "run_dir")?);
    let state = load_run(&run_dir)?;
    let plan = read_json(&run_dir.join("plan.json"), "plan.json")?;
    let steps = state_steps(&state);
    let done = steps
        .iter()
        .filter(|s| s.get("status").and_then(|v| v.as_str()) == Some("done"))
        .count();
    let journal = fs::read_to_string(run_dir.join(".journal")).unwrap_or_default();
    Ok((
        0,
        json!({
            "schema": "nf-run-inspect/1",
            "status": state.get("status").cloned().unwrap_or(Value::Null),
            "run_id": state.get("run_id").cloned().unwrap_or(Value::Null),
            "plan_digest": state.get("plan_digest").cloned().unwrap_or(Value::Null),
            "plan_steps": plan.get("steps").and_then(|v| v.as_array()).map(|a| a.len()).unwrap_or(0),
            "steps_total": steps.len(),
            "steps_done": done,
            "next": state.get("next").cloned().unwrap_or(Value::Null),
            "gate": state.get("gate").cloned().unwrap_or(Value::Null),
            "journal_lines": journal.lines().count(),
            "journal_digest": digest_value(&Value::String(journal))?,
        }),
    ))
}

fn stale_steps(recorded: &[Value], plan_steps: &[Value]) -> Vec<String> {
    let mut stale = Vec::new();
    for (i, rec) in recorded.iter().enumerate() {
        let want = plan_steps.get(i).map(step_inputs_digest).unwrap_or_default();
        let got = rec.get("inputs_digest").and_then(|v| v.as_str()).unwrap_or("");
        let same_id = plan_steps
            .get(i)
            .map(|p| step_id(p) == rec.get("id").and_then(|v| v.as_str()).unwrap_or(""))
            .unwrap_or(false);
        if !same_id || want != got {
            stale.extend(recorded[i..].iter().filter_map(|s| {
                s.get("id").and_then(|v| v.as_str()).map(|x| x.to_string())
            }));
            break;
        }
    }
    stale
}

pub fn assemble_resume(req: &Value) -> OpOutcome {
    let run_dir = PathBuf::from(req_str(req, "run_dir")?);
    let mut state = load_run(&run_dir)?;
    let stored_plan = read_json(&run_dir.join("plan.json"), "plan.json")?;
    let plan = match req.get("plan") {
        None | Some(Value::Null) => stored_plan.clone(),
        Some(v) => v.clone(),
    };
    let steps = plan_steps(&plan)?;
    let recorded = state_steps(&state);

    // 计划变更 → 下游 stale；除非显式 recompute。
    let stale = stale_steps(&recorded, &steps);
    let recompute = opt_bool(req, "recompute")?;
    if !stale.is_empty() {
        if !recompute {
            state["stale"] = json!(stale);
            return Err(CoreError::new("NF-ASM-011")
                .with_message(format!(
                    "计划已变更，以下 step 及下游过期（stale）：{}；确认重算请传 recompute=true",
                    stale.join(",")
                ))
                .with_exit(1));
        }
        // 重算：删掉过期步产物并从首个过期步重跑
        for id in &stale {
            let _ = fs::remove_dir_all(run_dir.join(id));
        }
        let first = stale[0].clone();
        let mut rows = state_steps(&state);
        let mut idx = 0usize;
        for (i, r) in rows.iter_mut().enumerate() {
            if r.get("id").and_then(|v| v.as_str()) == Some(first.as_str()) {
                idx = i;
                break;
            }
        }
        for r in rows.iter_mut().skip(idx) {
            r["status"] = Value::String("pending".into());
            r["artifact"] = Value::Null;
            r["artifact_digest"] = Value::Null;
        }
        set_steps(&mut state, rows);
        if !run_dir.join("plan.json").is_file() {
            write_json(&run_dir.join("plan.json"), &plan)?;
        }
        write_json(&run_dir.join("plan.json"), &plan)?;
        state["plan_digest"] = Value::String(digest_value(&plan)?);
        state["stale"] = json!([]);
        let start = idx;
        advance(&mut state, &steps, start, "all", None, Some(&run_dir), false)?;
        persist(&state, &run_dir)?;
        return Ok((0, state));
    }

    // gate 放行：必须显式 confirm_gate=true（端壳不得自动置真）。
    let status = state.get("status").and_then(|v| v.as_str()).unwrap_or("").to_string();
    if status == "awaiting_gate" {
        if !opt_bool(req, "confirm_gate")? {
            return Err(CoreError::new("NF-ASM-009")
                .with_message("gate 未确认：assemble-resume 需显式 confirm_gate=true（由人确认）")
                .with_exit(1));
        }
        let gate_id = state
            .get("next")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string();
        let step = steps
            .iter()
            .find(|s| step_id(s) == gate_id)
            .cloned()
            .ok_or_else(|| usage(format!("gate step 不在计划里：{gate_id}")))?;
        let marker = json!({
            "schema": "nf-gate-confirm/1",
            "step": gate_id,
            "prompt": step.get("gate").and_then(|g| g.get("prompt")).cloned().unwrap_or(Value::Null),
            "confirmed": true,
            "by": "human",
        });
        write_json(&run_dir.join(&gate_id).join("gate.json"), &marker)?;
        let mut rows = state_steps(&state);
        for r in rows.iter_mut() {
            if r.get("id").and_then(|v| v.as_str()) == Some(gate_id.as_str()) {
                r["status"] = Value::String("done".into());
                r["artifact"] = Value::String(format!("{gate_id}/gate.json"));
                r["artifact_digest"] = Value::String(digest_value(&marker)?);
            }
        }
        set_steps(&mut state, rows);
        state["gate"] = Value::Null;
        state["status"] = Value::String("stopped".into());
    }
    if status == "completed" {
        return Ok((0, state));
    }
    let current = state_steps(&state);
    let start = current
        .iter()
        .position(|s| s.get("status").and_then(|v| v.as_str()) != Some("done"))
        .unwrap_or(current.len());
    let mut state2 = state.clone();
    let plan_steps2 = steps.clone();
    advance(&mut state2, &plan_steps2, start, "all", None, Some(&run_dir), false)?;
    persist(&state2, &run_dir)?;
    Ok((0, state2))
}

pub fn assemble_rollback(req: &Value) -> OpOutcome {
    let run_dir = PathBuf::from(req_str(req, "run_dir")?);
    let mut state = load_run(&run_dir)?;
    let to = opt_str(req, "to")?;
    let rows = state_steps(&state);
    let keep = match to {
        Some(id) => {
            let idx = rows
                .iter()
                .position(|s| s.get("id").and_then(|v| v.as_str()) == Some(id))
                .ok_or_else(|| usage(format!("to 指向不存在的 step：{id}")))?;
            idx + 1
        }
        None => 0,
    };
    // 逆序删产物（effects 逆序的简化面：当前产物只有 artifact/gate 两类）。
    for r in rows.iter().skip(keep) {
        if let Some(id) = r.get("id").and_then(|v| v.as_str()) {
            let _ = fs::remove_dir_all(run_dir.join(id));
        }
    }
    let mut rows2 = rows.clone();
    for r in rows2.iter_mut().skip(keep) {
        r["status"] = Value::String("pending".into());
        r["artifact"] = Value::Null;
        r["artifact_digest"] = Value::Null;
    }
    set_steps(&mut state, rows2);
    state["status"] = Value::String("stopped".into());
    state["next"] = next_pending(&state_steps(&state));
    state["gate"] = Value::Null;
    state["stale"] = json!([]);
    persist(&state, &run_dir)?;
    Ok((0, state))
}
