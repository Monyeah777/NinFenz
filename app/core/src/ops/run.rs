//! 0.4 P1 执行器：`assemble-run / assemble-resume / assemble-rollback / assemble-inspect`。
//!
//! 契约（`app/docs/CONTRACT.md` §5.13）：
//! - 计划只接受 `nf-assembly-plan/2`（v1 没有 executor，不可执行）；
//! - 检查点目录：`run.json`（`nf-run/1`）+ `.journal` + `plan.json` + 每步 `Sxx/artifact.json`；
//! - `mode`：`step`（跑一步）/ `until`（跑到指定步）/ `all`；
//!   V6-02 起旧 `dry_run` 模式已删除：零写盘的装配预报改走 `assemble-dry-run`（nf-dry-run/1），
//!   不再返回看起来已完成的 nf-run/1；本文件只保留真实执行路径；
//! - gate 步不执行，`status=awaiting_gate`；`assemble-resume` 必须显式 `confirm_gate=true`
//!   （`NF-ASM-009`），端壳不得自动置真；
//! - 计划变更后 resume：`inputs_digest` 变化的步及其 outputs→inputs 可达下游标 stale 并报 `NF-ASM-011`；
//!   无法判定依赖时退回保守后缀；`recompute=true` 才重算且跳过仍完成的独立步；
//! - 回滚：按步逆序删除产物、重写状态，目录逐字节回到该检查点（journal 由状态派生，
//!   所以回滚后 journal 也一致，不做「先写完再删」的假回滚）。
//!
//! 纪律：所有落盘内容都是状态的**确定性函数**（无时间戳/无绝对路径/键序固定），
//! 因此「同输入两次运行逐字节一致」与「回滚后逐字节一致」是同一条性质的两面。

use super::*;
use crate::canonical::digest_value;
use crate::fsutil;
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

const RUN_SCHEMA: &str = "nf-run/1";
const ARTIFACT_SCHEMA: &str = "nf-step-artifact/1";
const MODES: [&str; 3] = ["step", "until", "all"];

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
            .with_exit(3)
    })?;
    Ok(v)
}

fn asm_shape(msg: impl Into<String>) -> CoreError {
    CoreError::new("NF-ASM-008").with_message(msg).with_exit(1)
}

fn is_digest(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

/// `S01` / `N02` 这类固定前缀 + 定长数字的 id（不走正则，避免每次装配编译一次）。
fn id_like(v: Option<&Value>, prefix: u8, min: usize, max: usize) -> bool {
    match v.and_then(|x| x.as_str()) {
        Some(s) => {
            let b = s.as_bytes();
            b.len() >= 2
                && b[0] == prefix
                && (min..=max).contains(&(b.len() - 1))
                && b[1..].iter().all(|c| c.is_ascii_digit())
        }
        None => false,
    }
}

fn semver_like(v: Option<&Value>) -> bool {
    let Some(s) = v.and_then(|x| x.as_str()) else {
        return false;
    };
    let parts: Vec<&str> = s.split('.').collect();
    parts.len() == 3
        && parts
            .iter()
            .all(|p| !p.is_empty() && p.bytes().all(|c| c.is_ascii_digit()))
}

/// `^[a-z][a-z0-9-]{1,63}$`（管线 id 不走 S/N + 数字那套编号）。
fn pipe_id_like(v: Option<&Value>) -> bool {
    match v.and_then(|x| x.as_str()) {
        Some(s) => {
            let b = s.as_bytes();
            (2..=64).contains(&b.len())
                && b[0].is_ascii_lowercase()
                && b.iter()
                    .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'-')
        }
        None => false,
    }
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

/// 状态自检：`run.json` 是执行器的对外状态契约（`app/schema/nf-run-state.schema.json`）。
/// 写盘前与读盘后都过一遍——否则「手改 run.json 把 status 写成 done」这类故障
/// 会一路滑到产物侧才暴露。
fn check_state(state: &Value, what: &str) -> Result<(), CoreError> {
    let issues = crate::schema::validate("nf-run-state", state);
    if issues.is_empty() {
        return Ok(());
    }
    Err(CoreError::new("NF-E-002")
        .with_message(format!(
            "{what} 未通过 nf-run-state/1 schema 自检: {}",
            crate::schema::first_issue_text(&issues)
        ))
        .with_exit(3))
}

/// 计划形状：执行器只消费 plan/2 的 pipeline 与 steps，形状不合规必须在**入口**拒
/// （`NF-ASM-008`），不能让非法计划先流进 `run.json` 再被状态 schema 拒——两种错的
/// 修法完全不同，错误码不能混。
fn check_plan_shape(plan: &Value) -> Result<(), CoreError> {
    let pipe = plan
        .get("pipeline")
        .ok_or_else(|| asm_shape("计划缺 pipeline（执行器需要 id/version/digest 三元组）"))?;
    if !pipe_id_like(pipe.get("id")) {
        return Err(asm_shape(
            "计划 pipeline.id 非法（须 ^[a-z][a-z0-9-]{1,63}$）",
        ));
    }
    if !semver_like(pipe.get("version")) {
        return Err(asm_shape("计划 pipeline.version 非法（须 x.y.z）"));
    }
    if !pipe
        .get("digest")
        .and_then(|v| v.as_str())
        .map(is_digest)
        .unwrap_or(false)
    {
        return Err(asm_shape(
            "计划 pipeline.digest 非法（须 64 位小写十六进制）",
        ));
    }
    Ok(())
}

/// 单步形状 + 输入摘要可算（`inputs_digest` 必须真能落到 64 位十六进制，
/// 否则状态 schema 过不去、报出来的错却是「状态坏了」，指错了地方）。
fn check_step_shape(step: &Value) -> Result<(), CoreError> {
    let id = step.get("id").and_then(|v| v.as_str()).unwrap_or("");
    if !id_like(step.get("id"), b'S', 2, 4) {
        return Err(asm_shape(format!(
            "step.id 必是 S 加 2–4 位数字（收到 {id:?}）"
        )));
    }
    if !id_like(step.get("node"), b'N', 2, 3) {
        return Err(asm_shape(format!("step {id} 的 node 非法（须 N02–N999）")));
    }
    let executor = step.get("executor").and_then(|v| v.as_str()).unwrap_or("");
    if !["module", "operation", "gate"].contains(&executor) {
        return Err(asm_shape(format!(
            "step {id} 的 executor 缺失或未登记（收到 {executor:?}）"
        )));
    }
    if let Some(d) = step.get("inputs_digest").and_then(|v| v.as_str()) {
        if !d.is_empty() && !is_digest(d) {
            return Err(asm_shape(format!(
                "step {id} 的 inputs_digest 非法（须 64 位十六进制）"
            )));
        }
    } else {
        // 摘要算不出来（params 含浮点等）→ 由 canonical 面报 NF-E-006，不在这里吞掉。
        digest_value(&json!({
            "inputs": step.get("inputs").cloned().unwrap_or(json!([])),
            "outputs": step.get("outputs").cloned().unwrap_or(json!([])),
            "params": step.get("params").cloned().unwrap_or(json!({})),
            "executor": step.get("executor").cloned().unwrap_or(Value::Null),
            "module": step.get("module").cloned().unwrap_or(Value::Null),
        }))?;
    }
    Ok(())
}

pub(crate) fn plan_steps(plan: &Value) -> Result<Vec<Value>, CoreError> {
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
    check_plan_shape(plan)?;
    let max = crate::limits::limits().run_max_steps as usize;
    if steps.len() > max {
        return Err(asm_shape(format!(
            "计划有 {} 步，超过 limits.run.max_steps={max}",
            steps.len()
        )));
    }
    for step in &steps {
        check_step_shape(step)?;
    }
    // 步 id 是产物目录名（Sxx/artifact.json）：重名会让回滚删错目录、resume 认错步。
    let mut seen = std::collections::BTreeSet::new();
    for step in &steps {
        let id = step_id(step);
        if !seen.insert(id.clone()) {
            return Err(asm_shape(format!(
                "step id 重复：{id}（产物目录会互相覆盖）"
            )));
        }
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

pub(crate) fn step_id(step: &Value) -> String {
    step.get("id")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string()
}

pub(crate) fn step_inputs_digest(step: &Value) -> String {
    if let Some(d) = step.get("inputs_digest").and_then(|v| v.as_str()) {
        if !d.is_empty() {
            return d.to_string();
        }
    }
    // 与 graph-compile 同口径：executor + module 也进摘要（换模块必须让下游变 stale）。
    let base = json!({
        "inputs": step.get("inputs").cloned().unwrap_or(json!([])),
        "outputs": step.get("outputs").cloned().unwrap_or(json!([])),
        "params": step.get("params").cloned().unwrap_or(json!({})),
        "executor": step.get("executor").cloned().unwrap_or(Value::Null),
        "module": step.get("module").cloned().unwrap_or(Value::Null),
    });
    digest_value(&base).unwrap_or_default()
}

pub(crate) fn artifact_for(plan_digest: &str, step: &Value) -> Value {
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
    state
        .get("steps")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default()
}

fn set_steps(state: &mut Value, steps: Vec<Value>) {
    state["steps"] = Value::Array(steps);
}

fn next_pending(steps: &[Value]) -> Value {
    steps
        .iter()
        .find(|s| {
            s.get("status")
                .and_then(|v| v.as_str())
                .unwrap_or("pending")
                == "pending"
        })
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
        let st = s
            .get("status")
            .and_then(|v| v.as_str())
            .unwrap_or("pending");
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
    check_state(state, "run.json")?;
    write_json(&run_dir.join("run.json"), state)?;
    write_atomic(&run_dir.join(".journal"), journal_text(state).as_bytes())?;
    Ok(())
}

fn new_state(plan: &Value, steps: &[Value], mode: &str, order_ref: Option<&Value>) -> Value {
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
    let mut state = json!({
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
    });
    if let Some(oref) = order_ref {
        if !oref.is_null() {
            state["order_ref"] = oref.clone();
        }
    }
    state
}

/// 执行一步；gate 步由调用方拦截，这里只处理可执行步。
fn execute_step(
    state: &mut Value,
    idx: usize,
    step: &Value,
    plan_digest: &str,
    run_dir: &Path,
) -> Result<(), CoreError> {
    // 用计划里的 step（不是 state 行）做 artifact 投影：state 行不含 params/outputs/module，
    // 拿它算会漏掉 step.params（V6-02 would_artifact_digest 与真实 artifact_digest 分叉）。
    let artifact = artifact_for(plan_digest, step);
    let artifact_digest = digest_value(&artifact)?;
    let sid = step_id(step);
    let dir = run_dir.join(&sid);
    write_json(&dir.join("artifact.json"), &artifact)?;
    let mut rows = state_steps(state);
    rows[idx]["status"] = Value::String("done".into());
    rows[idx]["artifact"] = Value::String(format!("{}/artifact.json", sid));
    rows[idx]["artifact_digest"] = Value::String(artifact_digest);
    set_steps(state, rows);
    Ok(())
}

pub(crate) fn is_gate(step: &Value) -> bool {
    step.get("executor").and_then(|v| v.as_str()) == Some("gate")
}

/// 干跑与真实执行共用同一 gate 分类：module/operation → would_run，gate → would_gate。
/// 真实执行路径也用它决定是否停门（is_gate），避免两处分叉。
pub(crate) fn decision_for(step: &Value) -> &'static str {
    if is_gate(step) {
        "would_gate"
    } else {
        "would_run"
    }
}

/// 从 idx 起按 mode 推进；返回停下的原因（completed / stop / gate）。
fn advance(
    state: &mut Value,
    plan_steps: &[Value],
    start: usize,
    mode: &str,
    until: Option<&str>,
    run_dir: &Path,
) -> Result<(), CoreError> {
    let plan_digest = state
        .get("plan_digest")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    for idx in start..plan_steps.len() {
        if state_steps(state).get(idx).and_then(|r| r.get("status")).and_then(|v| v.as_str()) == Some("done") { continue; }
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
        let dir = run_dir;
        execute_step(state, idx, &step, &plan_digest, dir)?;
        state["gate"] = Value::Null;
        // 每步落检查点：进程被杀后 resume 只依赖 run.json 已记录的状态（不靠内存）。
        let rows = state_steps(state);
        state["next"] = next_pending(&rows);
        persist(state, dir)?;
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
        return Err(usage(format!(
            "mode 必须是 {}；零写盘干跑已收敛到 assemble-dry-run（返回 nf-dry-run/1）",
            MODES.join("/")
        )));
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
    let preflight = opt_str(req, "preflight_digest")?.map(|s| s.to_string());
    if let Some(p) = &preflight {
        if !is_digest(p) {
            return Err(usage("preflight_digest 必须是 64 位小写十六进制"));
        }
    }
    let run_dir = match opt_str(req, "run_dir")? {
        Some(d) => {
            if d.is_empty() {
                return Err(usage("run_dir 不能为空"));
            }
            Some(PathBuf::from(d))
        }
        None => None,
    };
    let run_dir = match run_dir {
        Some(d) => {
            fs::create_dir_all(&d).map_err(|e| io_err("run_dir 创建失败", &d, e))?;
            d
        }
        None => return Err(usage("assemble-run 需要 run_dir（干跑请用 assemble-dry-run）")),
    };
    write_json(&run_dir.join("plan.json"), plan)?;
    // V6-38：可选输入指纹锁（order run 必带；直接 assemble-run 不带则保持旧语义）。
    let input_lock_doc = req.get("input_lock").filter(|v| v.is_object()).cloned();
    let input_lock_digest: Option<String> = match &input_lock_doc {
        Some(il) => Some(crate::input_lock::require_valid_lock(il)?),
        None => None,
    };
    if let Some(il) = &input_lock_doc {
        let pd = crate::canonical::digest_value(plan)?;
        let expected_run_id = pd[..16.min(pd.len())].to_string();
        if let Some(rr) = il.get("run_ref").and_then(Value::as_str) {
            if rr != expected_run_id {
                return Err(CoreError::new("NF-FPR-032")
                    .with_message(format!("input_lock.run_ref={rr} 与本次 run_id={expected_run_id} 不符"))
                    .with_fix("input-lock-build 的 run_ref 用 plan_digest[..16]；或留空由 run 记录绑定")
                    .with_exit(1));
            }
        }
    }
    // V6-16：每次 run 都写一份 nf-run-lock/1（显式传入则校验并原样落盘；未传则从 plan 自动生成只读运行锁）。
    // 旧调用方（直接 assemble-run）不需要新增参数也能得到 lock_digest；CLI/order run 传完整 order 绑定锁。
    let mut lock_doc = match req.get("lock").filter(|v| v.is_object()) {
        Some(l) => {
            let mut n = crate::run_lock::seal_lock(l)?;
            let d = crate::run_lock::require_valid_lock(&n, true)?;
            if let (Some(oref), Some(lref)) = (req.get("order_ref").filter(|v| v.is_object()), n.get("order_ref").filter(|v| v.is_object())) {
                let same_id = oref.get("order_id").and_then(Value::as_str) == lref.get("order_id").and_then(Value::as_str);
                let same_rev = oref.get("revision").and_then(Value::as_i64) == lref.get("revision").and_then(Value::as_i64);
                if !same_id || !same_rev {
                    return Err(CoreError::new("NF-LOCK-009")
                        .with_message("assemble-run 的 order_ref 与 lock.order_ref 不一致（order_id/revision）")
                        .with_fix("用同一 order/revision 重新生成锁后再 run"));
                }
            }
            n.as_object_mut().map(|o| { o.insert("lock_digest".into(), json!(d.clone())); });
            let _ = &mut n;
            n
        }
        None => {
            let order = req.get("order").filter(|v| v.is_object());
            let used = vec!["assemble-run".to_string()];
            crate::run_lock::build_lock_value(order, None, Some(plan), None, &used, None)?
        }
    };
    if let Some(il) = &input_lock_doc {
        lock_doc = crate::run_lock::attach_input_lock(&lock_doc, il)?;
    }
    // V6-44：可选运行时变量清单（必须 frozen=true）；挂进 run-lock 后重封，并进 run.json 状态摘要。
    if let Some(rv) = req.get("runtime_variables").filter(|v| v.is_object()) {
        lock_doc = crate::run_lock::attach_runtime_variables(&lock_doc, rv)?;
    }
    let lock_digest = lock_doc.get("lock_digest").and_then(Value::as_str).unwrap_or("").to_string();
    write_json(&run_dir.join("lock.json"), &lock_doc)?;
    if let Some(il) = &input_lock_doc {
        write_json(&run_dir.join("input-lock.json"), il)?;
    }
    let order_ref = req.get("order_ref");
    let mut state = new_state(plan, &steps, mode, order_ref);
    state["lock_digest"] = Value::String(lock_digest);
    if let Some(rv) = lock_doc.get("runtime_variables").filter(|v| v.is_object()) {
        let (rvd, rvid) = crate::runtime_variables::require_valid_manifest(rv)?;
        crate::runtime_variables::require_all_frozen(rv)?;
        state["runtime_variables_digest"] = Value::String(rvd);
        state["runtime_variables_id"] = Value::String(rvid);
    }
    if let Some(d) = &input_lock_digest {
        state["input_lock_digest"] = Value::String(d.clone());
        if let Some(il) = &input_lock_doc {
            if let Some(id) = il.get("id") { state["input_lock_id"] = id.clone(); }
        }
    }
    state["status"] = Value::String("stopped".into());
    if let Some(p) = preflight {
        state["preflight_digest"] = Value::String(p);
    }
    if let Some(cb) = opt_str(req, "can_build_digest")? {
        if !is_digest(cb) {
            return Err(usage("can_build_digest 必须是 64 位小写十六进制"));
        }
        state["can_build_digest"] = Value::String(cb.to_string());
    }
    advance(&mut state, &steps, 0, mode, until, &run_dir)?;
    persist(&state, &run_dir)?;
    Ok((0, state))
}

fn load_run(run_dir: &Path) -> Result<Value, CoreError> {
    let state = read_json(&run_dir.join("run.json"), "run.json")?;
    if state.get("schema").and_then(|v| v.as_str()) != Some(RUN_SCHEMA) {
        return Err(CoreError::new("NF-E-002")
            .with_message("run.json 不是 nf-run/1")
            .with_exit(3));
    }
    check_state(&state, "run.json")?;
    // V6-16：若 run 带 lock_digest，lock.json 必须在场且复算一致（缺件/篡改 fail-closed，绝不重解析最新）。
    if let Some(ld) = state.get("lock_digest").and_then(|v| v.as_str()) {
        let lp = run_dir.join("lock.json");
        if !lp.is_file() {
            return Err(CoreError::new("NF-LOCK-002")
                .with_message(format!("run.json 记录 lock_digest={ld}，但 lock.json 缺失：{}", lp.display()))
                .with_fix("从备份/复现包恢复 lock.json；不得重新解析最新版本代替")
                .with_exit(1));
        }
        let lock = read_json(&lp, "lock.json")?;
        let computed = crate::run_lock::require_valid_lock(&lock, true)?;
        if computed != ld {
            return Err(CoreError::new("NF-LOCK-002")
                .with_message(format!("lock.json 的 lock_digest={computed} 与 run.json 记录 {ld} 不一致"))
                .with_fix("恢复原 lock.json；旧 run 必须按旧锁重建，不能换用其它锁")
                .with_exit(1));
        }
    }
    // V6-38：若 run 带 input_lock_digest，input-lock.json 必须在场且复算一致（缺件/篡改 fail-closed）。
    if let Some(ild) = state.get("input_lock_digest").and_then(|v| v.as_str()) {
        let ip = run_dir.join("input-lock.json");
        if !ip.is_file() {
            return Err(CoreError::new("NF-FPR-022")
                .with_message(format!("run.json 记录 input_lock_digest={ild}，但 input-lock.json 缺失：{}", ip.display()))
                .with_fix("从备份/复现包恢复原 input-lock.json；不得重新生成近似锁冒充旧 run")
                .with_exit(1));
        }
        let il = read_json(&ip, "input-lock.json")?;
        let computed = crate::input_lock::require_valid_lock(&il)?;
        if computed != ild {
            return Err(CoreError::new("NF-FPR-022")
                .with_message(format!("input-lock.json 的 lock_digest={computed} 与 run.json 记录 {ild} 不一致（输入锁被改？）"))
                .with_fix("恢复原 input-lock.json；旧 run 必须按原输入锁重建")
                .with_exit(1));
        }
        if let Some(ld) = state.get("lock_digest").and_then(|v| v.as_str()) {
            let lp = run_dir.join("lock.json");
            if lp.is_file() {
                if let Ok(lock) = read_json(&lp, "lock.json") {
                    if let Some(rd) = lock.get("input_lock_digest").and_then(Value::as_str) {
                        if rd != ild {
                            return Err(CoreError::new("NF-FPR-032")
                                .with_message(format!("run-lock 的 input_lock_digest={rd} 与 run.json 记录 {ild} 不一致"))
                                .with_fix("恢复原 lock.json/input-lock.json；不得混用不同输入指纹锁")
                                .with_exit(1));
                        }
                    } else {
                        let _ = ld;
                    }
                }
            }
        }
    }
    // V6-44：若 run 带 runtime_variables_digest，lock.json.runtime_variables 必须在场且复算一致（缺件/篡改 fail-closed）。
    if let Some(rvd) = state.get("runtime_variables_digest").and_then(|v| v.as_str()) {
        let lp = run_dir.join("lock.json");
        if !lp.is_file() {
            return Err(CoreError::new("NF-VAR-003")
                .with_message(format!("run.json 记录 runtime_variables_digest={rvd}，但 lock.json 缺失：{}", lp.display()))
                .with_fix("从备份/复现包恢复锁与运行时变量清单；不得重新 freeze 近似值冒充旧 run")
                .with_exit(1));
        }
        let lock = read_json(&lp, "lock.json")?;
        match lock.get("runtime_variables").filter(|v| v.is_object()) {
            Some(rv) => {
                let (gotd, gotid) = crate::runtime_variables::require_valid_manifest(rv)?;
                if gotd != rvd {
                    return Err(CoreError::new("NF-VAR-002")
                        .with_message(format!("lock.json.runtime_variables.variables_digest={gotd} 与 run.json 记录 {rvd} 不一致（变量清单被改？）"))
                        .with_fix("恢复原 lock.json；旧 run 必须按旧运行时变量清单重建，不能换成刷新后的值")
                        .with_exit(1));
                }
                if let Some(rid) = state.get("runtime_variables_id").and_then(|v| v.as_str()) {
                    if rid != gotid {
                        return Err(CoreError::new("NF-VAR-002")
                            .with_message(format!("lock.json.runtime_variables.id={gotid} 与 run.json 记录 {rid} 不一致"))
                            .with_fix("恢复原 lock.json；旧 run 的运行时变量清单不可换")
                            .with_exit(1));
                    }
                }
            }
            None => {
                return Err(CoreError::new("NF-VAR-003")
                    .with_message(format!("run.json 记录 runtime_variables_digest={rvd}，但 lock.json 缺少 runtime_variables"))
                    .with_fix("恢复原 lock.json；不得伪造运行时变量清单")
                    .with_exit(1));
            }
        }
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
            "lock_digest": state.get("lock_digest").cloned().unwrap_or(Value::Null),
            "input_lock_digest": state.get("input_lock_digest").cloned().unwrap_or(Value::Null),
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
    let old_suffix = |from: usize| -> Vec<String> {
        let mut out = Vec::new();
        for rec in recorded.iter().skip(from) {
            if let Some(id) = rec.get("id").and_then(|v| v.as_str()) { out.push(id.to_string()); }
        }
        for step in plan_steps.iter().skip(recorded.len()) { out.push(step_id(step)); }
        out
    };
    let deps_known = recorded.len() == plan_steps.len()
        && plan_steps.iter().all(|s| s.get("inputs").and_then(Value::as_array).is_some()
            && s.get("outputs").and_then(Value::as_array).is_some());
    let mut stale_flags = vec![false; plan_steps.len()];
    let mut any = false;
    for (i, rec) in recorded.iter().enumerate() {
        let want = plan_steps.get(i).map(step_inputs_digest).unwrap_or_default();
        let got = rec.get("inputs_digest").and_then(|v| v.as_str()).unwrap_or("");
        let same_id = plan_steps.get(i).map(|p| step_id(p) == rec.get("id").and_then(|v| v.as_str()).unwrap_or("")).unwrap_or(false);
        if !same_id || want != got {
            if !deps_known { return old_suffix(i); }
            stale_flags[i] = true;
            any = true;
        }
    }
    if !any { return Vec::new(); }
    let mut frontier: BTreeSet<String> = BTreeSet::new();
    for (i, step) in plan_steps.iter().enumerate() {
        if !stale_flags[i] { continue; }
        for out in step.get("outputs").and_then(Value::as_array).into_iter().flatten() {
            if let Some(name) = out.as_str() { frontier.insert(name.to_string()); }
        }
    }
    loop {
        let mut grew = false;
        for (i, step) in plan_steps.iter().enumerate() {
            if stale_flags[i] { continue; }
            let dependent = step.get("inputs").and_then(Value::as_array).map(|a| a.iter().filter_map(Value::as_str).any(|name| frontier.contains(name))).unwrap_or(false);
            if !dependent { continue; }
            stale_flags[i] = true;
            grew = true;
            for out in step.get("outputs").and_then(Value::as_array).into_iter().flatten() {
                if let Some(name) = out.as_str() { frontier.insert(name.to_string()); }
            }
        }
        if !grew { break; }
    }
    plan_steps.iter().enumerate().filter(|(i, _)| stale_flags[*i]).map(|(_, s)| step_id(s)).collect()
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
        // 重算：删掉过期步产物，只重置过期步；advance 跳过仍完成的独立步
        for id in &stale {
            let _ = fs::remove_dir_all(run_dir.join(id));
        }
        let mut rows = state_steps(&state);
        for r in rows.iter_mut() {
            let id = r.get("id").and_then(|v| v.as_str()).unwrap_or("");
            if !stale.iter().any(|s| s == id) { continue; }
            r["status"] = Value::String("pending".into());
            r["artifact"] = Value::Null;
            r["artifact_digest"] = Value::Null;
        }
        set_steps(&mut state, rows);
        let idx = steps.iter().position(|s| stale.contains(&step_id(s))).unwrap_or(0);
        if !run_dir.join("plan.json").is_file() {
            write_json(&run_dir.join("plan.json"), &plan)?;
        }
        write_json(&run_dir.join("plan.json"), &plan)?;
        state["plan_digest"] = Value::String(digest_value(&plan)?);
        state["stale"] = json!([]);
        let start = idx;
        advance(
            &mut state,
            &steps,
            start,
            "all",
            None,
            &run_dir,
        )?;
        persist(&state, &run_dir)?;
        return Ok((0, state));
    }

    // gate 放行：必须显式 confirm_gate=true（端壳不得自动置真）。
    let status = state
        .get("status")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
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
    advance(
        &mut state2,
        &plan_steps2,
        start,
        "all",
        None,
        &run_dir,
    )?;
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
