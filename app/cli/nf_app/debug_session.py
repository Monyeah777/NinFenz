"""V7-14 逐步执行 / 调试装配（nf-debug-session/1）纯 Python 引擎。

设计事实（如实）：
- 步骤定义来自真实 `nf-assembly-plan/2`（与 V6-36 `assemble-run` 同一份计划、同一张
  app/schema/nf-assembly-plan-v2.schema.json）；start 把计划原文快照进 source.plan 并钉住
  canonical digest。
- 单步执行规则逐式移植自 Rust `app/core/src/ops/run.rs`：`plan_steps`（形状/重名/粒度/gate）、
  `step_inputs_digest`、`artifact_for`（nf-step-artifact/1，inputs_digest/params_digest/result_digest）。
  Rust 的 execute_step 也只是把 artifact 规范投影写进 run_dir，不调用外部模块；本引擎按同一
  规则把投影写进 debug-sessions/（会话文件内嵌），不调用 Rust 函数本体 —— 同源规则、非同一函数实例。
- 受控确定性执行：无网络/无外部进程/无正式区写入；唯一写面 `<root>/debug-sessions/`。
- debug-step 的前置契约：step.inputs 里的名字必须能在 plan.slots 找到且已绑定（对齐 V6-02 dry-run
  对未绑定 slot 的 blocking 语义）；未绑定 → 该步 failed（NF-DBG-007），会话与历史仍持久化。
"""
from __future__ import annotations

import copy
import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import schemas
from .canonical import CanonicalError, JsonParseError, digest, loads_strict
from .errors import AppError
from .paths import schema_dir

SESSION_SCHEMA = "nf-debug-session/1"
SHOW_SCHEMA = "nf-debug-session-show/1"
VERIFY_SCHEMA = "nf-debug-session-verify/1"
OPERATION_SCHEMA = "nf-debug-session-operation/1"
SOURCE_KIND = "assembly_plan"
PLAN_SCHEMA = "nf-assembly-plan/2"
ARTIFACT_SCHEMA = "nf-step-artifact/1"
SESSIONS_DIR = "debug-sessions"
MAX_STEPS = 2000
ID_RE = re.compile(r"^dbg_[a-z0-9][a-z0-9_-]{3,63}$")
STEP_ID_RE = re.compile(r"^S[0-9]{2,4}$")
NODE_RE = re.compile(r"^N[0-9]{2,3}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
EXECUTORS = ("module", "operation", "gate")
STEP_STATUSES = ("pending", "done", "skipped", "failed")
SESSION_STATUSES = ("active", "completed", "aborted")
HISTORY_ACTIONS = ("start", "step", "skip", "edit", "abort")


# --------------------------------------------------------------------------- small helpers

def _issue(code: str, path: str, reason: str, fix: str) -> dict:
    return {"code": code, "path": path, "reason": reason, "fix": fix}


def _bad(code: str, message: str, fix: str, path: str | None = None, result: Any = None,
         exit: int | None = None) -> AppError:
    return AppError(code, message=message, fix=fix, path=path, result=result, exit=exit)


def _ptr(parts: Any) -> str:
    out = ""
    for part in parts:
        if isinstance(part, int):
            out += "[%d]" % part
        else:
            out += "/" + str(part)
    return "$" + out


@lru_cache(maxsize=8)
def _validator(name: str):
    from jsonschema import Draft202012Validator  # noqa: PLC0415  (延迟导入：只读/帮助命令不付代价)
    p = schema_dir() / "debug-session" / (name + ".schema.json")
    return Draft202012Validator(json.loads(p.read_text(encoding="utf-8")))


def schema_errors(name: str, doc: Any) -> list[dict]:
    """本地结构校验：返回 [{path,message}]；name ∈ nf-debug-session / ...-show / ...-verify。"""
    out = []
    for err in _validator(name).iter_errors(doc):
        out.append({"path": _ptr(list(err.absolute_path)), "message": err.message})
    out.sort(key=lambda e: (e["path"], e["message"]))
    return out


def _canon(value: Any, what: str) -> str:
    try:
        return digest(value)
    except CanonicalError as exc:
        raise _bad("NF-DBG-001", "%s 不能 canonical 化（禁浮点/非字符串键/过深）: %s" % (what, exc),
                   "只使用 JSON 字符串/整数/布尔/null/对象/数组（整数不做浮点）", path="$") from exc


# --------------------------------------------------------------------------- same contract as ops/run.rs

def step_id(step: dict) -> str:
    return str(step.get("id", ""))


def step_produces(step: dict) -> list[str]:
    """与 Rust dry_run::step_produces 同口径：outputs ∪ produces（保序去重）。"""
    out: list[str] = []
    for key in ("outputs", "produces"):
        arr = step.get(key)
        if isinstance(arr, list):
            for v in arr:
                if isinstance(v, str) and v not in out:
                    out.append(v)
    return out


def step_inputs_digest(step: dict) -> str:
    """逐式移植 Rust ops/run.rs::step_inputs_digest。"""
    declared = step.get("inputs_digest")
    if isinstance(declared, str) and declared:
        return declared
    base = {
        "inputs": step.get("inputs", []),
        "outputs": step.get("outputs", []),
        "params": step.get("params", {}),
        "executor": step.get("executor"),
        "module": step.get("module"),
    }
    return digest(base)


def artifact_for(plan_digest: str, step: dict) -> dict:
    """逐式移植 Rust ops/run.rs::artifact_for（nf-step-artifact/1）。"""
    inputs_digest = step_inputs_digest(step)
    params = step.get("params", {})
    params_digest = digest(params)
    result_digest = digest({
        "plan_digest": plan_digest,
        "step": step_id(step),
        "node": step.get("node"),
        "executor": step.get("executor"),
        "inputs_digest": inputs_digest,
        "params_digest": params_digest,
    })
    return {
        "schema": ARTIFACT_SCHEMA,
        "step": step_id(step),
        "node": step.get("node"),
        "executor": step.get("executor"),
        "inputs_digest": inputs_digest,
        "params_digest": params_digest,
        "result_digest": result_digest,
    }


def effective_step(plan_step: dict, params: dict) -> dict:
    """源计划 step 的深拷贝，仅 params 替换为会话内生效值；源计划永不改。"""
    out = copy.deepcopy(plan_step)
    out["params"] = copy.deepcopy(params)
    return out


def _step_name(step: dict) -> str:
    mod = step.get("module")
    if isinstance(mod, str) and mod:
        return mod
    return "%s@%s" % (step.get("executor"), step.get("node"))


def _plan_semantic_issues(plan: dict) -> list[dict]:
    """与 Rust run::plan_steps 同口径的形状检查 + V7-14 边界（gate 不在本版调试范围）。"""
    issues: list[dict] = []
    steps = plan.get("steps") or []
    if len(steps) > MAX_STEPS:
        issues.append(_issue("NF-DBG-002", "$.steps", "计划有 %d 步，超过 max_steps=%d" % (len(steps), MAX_STEPS), "缩小计划"))
    seen: set[str] = set()
    for i, s in enumerate(steps):
        sid = step_id(s)
        if not STEP_ID_RE.match(sid):
            issues.append(_issue("NF-DBG-002", "$.steps[%d].id" % i, "step.id 必是 S 加 2–4 位数字（收到 %r）" % sid, "按 nf-assembly-plan/2 修复 step.id"))
        if not NODE_RE.match(str(s.get("node", ""))):
            issues.append(_issue("NF-DBG-002", "$.steps[%d].node" % i, "step %s 的 node 非法（须 N02–N999）" % sid, "按 nf-assembly-plan/2 修复 node"))
        if s.get("executor") not in EXECUTORS:
            issues.append(_issue("NF-DBG-002", "$.steps[%d].executor" % i, "step %s 的 executor 未登记（module|operation|gate）" % sid, "修 executor 或重新 graph-compile"))
        if s.get("executor") == "gate":
            issues.append(_issue("NF-DBG-002", "$.steps[%d].executor" % i,
                                 "step %s 是 gate 门步骤：V7-14 调试会话不自动过门/不执行人工确认（本版明确不支持）" % sid,
                                 "请从计划里排除 gate 步骤，或对无 gate 计划开调试会话；当前版本绝不静默跳过/假装通过"))
        if sid in seen:
            issues.append(_issue("NF-DBG-002", "$.steps[%d].id" % i, "step id 重复：%s（产物会互相覆盖）" % sid, "修计划使 step id 唯一"))
        seen.add(sid)
        d = s.get("inputs_digest")
        if d is not None and not (isinstance(d, str) and (d == "" or HEX64_RE.match(d))):
            issues.append(_issue("NF-DBG-002", "$.steps[%d].inputs_digest" % i, "step %s 的 inputs_digest 非法（须 64 位十六进制）" % sid, "修 inputs_digest 或省略让摘要由内容派生"))
    g = plan.get("granularity")
    if isinstance(g, dict):
        for level in ("paragraph", "slot"):
            if g.get(level) is True:
                issues.append(_issue("NF-DBG-002", "$.granularity.%s" % level,
                                     "粒度 %s 尚未实现（本版只支持 module 级装配）；不静默忽略" % level,
                                     "置 %s=false 或等待后续版本" % level))
    slots = plan.get("slots") or []
    if len(set(slots)) != len(slots):
        issues.append(_issue("NF-DBG-002", "$.slots", "plan.slots 有重复槽名", "使 plan.slots 唯一"))
    return issues


# --------------------------------------------------------------------------- cells

def _make_cell(slot: str, *, value: Any = None, source: str = "unbound", from_step: str | None = None,
               from_output: str | None = None) -> dict:
    bound = source != "unbound"
    vd = digest(value) if bound else None
    return {
        "slot": slot,
        "bound": bound,
        "value": copy.deepcopy(value) if bound else None,
        "source": source,
        "from_step": from_step if source == "step" else None,
        "from_output": from_output if source == "step" else None,
        "artifact_digest": vd if source == "step" else None,
        "value_digest": vd,
    }


def _seal(session: dict) -> None:
    session["debug_digest"] = digest({k: v for k, v in session.items() if k != "debug_digest"})


def _append_history(session: dict, entry: dict) -> None:
    new_rev = int(session["revision"]) + 1
    full = {
        "seq": len(session["history"]) + 1,
        "action": entry["action"],
        "step_index": entry.get("step_index"),
        "step_id": entry.get("step_id"),
        "attempt": entry.get("attempt"),
        "from_status": entry.get("from_status"),
        "to_status": entry.get("to_status"),
        "revision": new_rev,
        "inputs_digest": entry.get("inputs_digest"),
        "outputs_digest": entry.get("outputs_digest"),
        "outputs": copy.deepcopy(entry.get("outputs")),
        "error": copy.deepcopy(entry.get("error")),
        "skip_reason": entry.get("skip_reason"),
        "edit": copy.deepcopy(entry.get("edit")),
        "note": entry.get("note"),
    }
    session["history"].append(full)
    session["revision"] = new_rev
    _seal(session)


def _next_pending(steps: list[dict]) -> int | None:
    for i, s in enumerate(steps):
        if s["status"] == "pending":
            return i
    return None


# --------------------------------------------------------------------------- store / lock / load

def sessions_dir(root: Path | str) -> Path:
    return Path(root) / SESSIONS_DIR


def session_path(root: Path | str, sid: str) -> Path:
    return sessions_dir(root) / (sid + ".json")


def _check_id(sid: Any) -> str:
    if not isinstance(sid, str) or not ID_RE.match(sid):
        raise _bad("NF-DBG-006", "会话 id 非法：%r（须 ^dbg_[a-z0-9][a-z0-9_-]{3,63}$）" % (sid,),
                   "用 nf debug-session start 返回的 dbg_... id", path="$")
    return sid


def _save_session(root: Path | str, session: dict) -> Path:
    p = session_path(root, session["id"])
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(session, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    tmp = p.with_name(p.name + ".tmp-%d" % os.getpid())
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)
    return p


class _SessionLock:
    """同 id 互斥：O_EXCL 锁文件；拿不到 → NF-DBG-008（不覆盖、不排队重放）。"""

    def __init__(self, root: Path | str, sid: str):
        self.path = sessions_dir(root) / (sid + ".lock")
        self.fd: int | None = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as exc:
            raise _bad("NF-DBG-008", "会话 %s 正在被另一个操作推进（锁 %s 存在）" % (self.path.stem, self.path.name),
                       "等对方结束后用 show 看新 revision，再带 --expect-revision 重试", path="$") from exc
        os.write(self.fd, str(os.getpid()).encode("ascii"))
        return self

    def __exit__(self, *exc):  # noqa: ANN002
        try:
            if self.fd is not None:
                os.close(self.fd)
        finally:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
        return False


def _source_state(session: dict) -> tuple[bool, str | None, str | None]:
    """源计划新鲜度：文件仍在且 canonical digest 与 source.digest 相同、内嵌 plan 同 digest。"""
    src = session.get("source") or {}
    raw = src.get("path")
    if not isinstance(raw, str) or not raw:
        return False, "source_path_missing", None
    p = Path(raw)
    if not p.is_file():
        return False, "source_missing", None
    try:
        plan = loads_strict(p.read_bytes())
    except Exception:  # noqa: BLE001
        return False, "source_unreadable", None
    try:
        cur = digest(plan)
    except CanonicalError:
        return False, "source_not_canonical", None
    if cur != src.get("digest"):
        return False, "source_changed", cur
    try:
        embedded = digest(src.get("plan"))
    except CanonicalError:
        return False, "embedded_plan_invalid", cur
    if embedded != src.get("digest"):
        return False, "embedded_plan_digest_mismatch", cur
    return True, None, cur


def _read_json_file(path: Path) -> Any:
    if not path.is_file():
        raise _bad("NF-DBG-005", "会话文件不存在：%s" % path, "检查 id 或 --file 路径；start 会产生 <root>/debug-sessions/<id>.json",
                   exit=2, path="$")
    try:
        return loads_strict(path.read_bytes())
    except (OSError, JsonParseError) as exc:
        raise _bad("NF-DBG-003", "会话文件不是合法 canonical JSON（按 tamper 处理）：%s: %s" % (path, exc),
                   "不要手改会话文件；从干净快照回退或用 verify 复核", exit=3, path="$") from exc


def load_session(root: Path | str, *, ref: str | None = None, file_path: str | None = None) -> dict:
    """读 + 结构 + debug_digest(tamper) + 源新鲜度(stale) 全部通过才返回。"""
    if bool(ref) == bool(file_path):
        raise _bad("NF-DBG-006", "需要且只能给一个会话 id 或 --file <session.json>", "例如 nf debug-session show dbg_...", path="$")
    if file_path:
        p = Path(str(file_path)).expanduser()
        if not p.is_absolute():
            p = (Path.cwd() / p).resolve()
        doc = _read_json_file(p)
    else:
        sid = _check_id(ref)
        doc = _read_json_file(session_path(root, sid))
    if not isinstance(doc, dict):
        raise _bad("NF-DBG-001", "会话顶层必须是 JSON object", "按 nf-debug-session/1 schema 修复", path="$")
    errs = schema_errors("nf-debug-session", doc)
    if errs:
        first = errs[0]
        raise _bad("NF-DBG-001", "调试会话结构不合法（共 %d 处）：%s" % (len(errs), first["message"]),
                   "按 app/schema/debug-session/nf-debug-session.schema.json 修复该 path", path=first["path"])
    computed = digest({k: v for k, v in doc.items() if k != "debug_digest"})
    if computed != doc["debug_digest"]:
        raise _bad("NF-DBG-003", "调试会话 debug_digest 不符：记录 %s ≠ 复算 %s（tamper 或手改未重签）" % (doc["debug_digest"], computed),
                   "不要直接改会话文件；用 verify 复核并从干净快照重来", exit=3, path="$.debug_digest",
                   result={"recorded_digest": doc["debug_digest"], "recomputed_digest": computed})
    fresh, why, cur = _source_state(doc)
    if not fresh:
        raise _bad("NF-DBG-004", "调试会话源计划已 stale（%s）：记录的 source.digest=%s，当前=%s" % (why, doc["source"]["digest"], cur),
                   "源计划已变：用新计划重新 start（新 --id）；不要用旧会话继续执行/校验", exit=3, path="$.source.digest",
                   result={"recorded_source_digest": doc["source"]["digest"], "current_source_digest": cur, "reason": why})
    return doc


def _check_expect(session: dict, expect_revision: int | None) -> None:
    if expect_revision is None:
        return
    if not isinstance(expect_revision, int) or isinstance(expect_revision, bool):
        raise _bad("NF-DBG-006", "--expect-revision 必须是整数", "先 show 看 revision", path="$")
    if expect_revision != session["revision"]:
        raise _bad("NF-DBG-008", "会话已被推进：期望 revision=%s，当前=%s（stale cursor/并发保护）" % (expect_revision, session["revision"]),
                   "先 nf debug-session show 看最新状态，再用新的 revision 重试", exit=3, path="$.revision",
                   result={"expected_revision": expect_revision, "current_revision": session["revision"]})


# --------------------------------------------------------------------------- start

def start_session(root: Path | str, plan_path: str | Path, *, inputs: Any = None, session_id: str | None = None,
                  confirm: bool = False) -> dict:
    if not confirm:
        raise _bad("NF-DBG-006", "start 需要显式 --confirm（才允许在 debug-sessions/ 建会话）；未写任何文件",
                   "加 --confirm 重试", path="$")
    root = Path(root)
    p = Path(plan_path).expanduser()
    if not p.is_absolute():
        p = (Path.cwd() / p).resolve()
    else:
        p = p.resolve()
    if not p.is_file():
        raise _bad("NF-DBG-005", "步骤源计划文件不存在：%s；未写任何文件" % p,
                   "给一个真实 nf-assembly-plan/2 JSON 路径", exit=2, path="$")
    try:
        plan = loads_strict(p.read_bytes())
    except (OSError, JsonParseError) as exc:
        raise _bad("NF-DBG-001", "步骤源计划不是合法 canonical JSON：%s: %s；未写任何文件" % (p, exc),
                   "用 nf-assembly-plan/2 合法 JSON（无浮点/重复键）", path="$") from exc
    if not isinstance(plan, dict):
        raise _bad("NF-DBG-001", "步骤源计划顶层必须是 JSON object", "按 nf-assembly-plan/2 修复", path="$")
    serrs = schemas.validate("nf-assembly-plan-v2", plan)
    if serrs:
        first = serrs[0]
        raise _bad("NF-DBG-002", "步骤源计划未过 nf-assembly-plan/2 结构校验（共 %d 处）：%s" % (len(serrs), first["message"]),
                   "先修计划（与 V6-36 assemble-run 同一份 schema）", path=first["path"])
    pissues = _plan_semantic_issues(plan)
    if pissues:
        first = pissues[0]
        raise _bad(first["code"], "步骤源计划不可用于调试：%s（共 %d 处）" % (first["reason"], len(pissues)),
                   first["fix"], path=first["path"])
    plan_digest = _canon(plan, "步骤源计划")
    slots: list[str] = list(plan.get("slots") or [])
    if inputs is None:
        inputs = {}
    if not isinstance(inputs, dict):
        raise _bad("NF-DBG-006", "--inputs 必须是 JSON 对象 {槽名: 值}；未写任何文件", "例：--inputs '{\"SLT-01\":\"文本\"}'", path="$")
    for name in inputs:
        if name not in slots:
            raise _bad("NF-DBG-002", "未知槽位 %r（plan.slots 声明：%s）；未写任何文件" % (name, ", ".join(slots) or "无"),
                       "只用计划声明的 SLT-xx 槽位", path="$.inputs.%s" % name)
    _canon(inputs, "初始 inputs")
    sid = session_id if session_id else "dbg_" + plan_digest[:16]
    sid = _check_id(sid)
    target = session_path(root, sid)
    if target.exists():
        existing = load_session(root, ref=sid)
        if existing["source"]["digest"] != plan_digest or existing["source"].get("inputs", {}) != inputs:
            raise _bad("NF-DBG-002", "会话 id %s 已存在且来源/初始 inputs 不同；拒绝覆盖（零写）" % sid,
                       "换 --id 开新会话，或复现原来源/inputs 走幂等 already", path="$.source")
        return {"schema": OPERATION_SCHEMA, "action": "start", "status": "already", "changed": False,
                "written": False, "session_id": sid, "session": existing}
    steps: list[dict] = []
    for i, s in enumerate(plan["steps"]):
        steps.append({
            "index": i,
            "step_id": step_id(s),
            "name": _step_name(s),
            "executor": s["executor"],
            "node": s["node"],
            "module": s.get("module") if isinstance(s.get("module"), str) else None,
            "status": "pending",
            "attempt": 0,
            "params": copy.deepcopy(s.get("params", {})),
            "inputs": None,
            "inputs_digest": None,
            "outputs": None,
            "outputs_digest": None,
            "error": None,
            "skip_reason": None,
        })
    slot_values = {name: (_make_cell(name, value=inputs[name], source="input") if name in inputs else _make_cell(name))
                   for name in slots}
    session = {
        "schema": SESSION_SCHEMA,
        "id": sid,
        "revision": 0,
        "status": "active",
        "cursor": 0,
        "source": {
            "kind": SOURCE_KIND,
            "id": plan["pipeline"]["id"],
            "schema": PLAN_SCHEMA,
            "digest": plan_digest,
            "path": str(p),
            "inputs": copy.deepcopy(inputs),
            "plan": copy.deepcopy(plan),
        },
        "steps": steps,
        "slot_values": slot_values,
        "history": [],
        "debug_digest": "",
    }
    _append_history(session, {"action": "start", "from_status": None, "to_status": "active", "note": "created"})
    errs = schema_errors("nf-debug-session", session)
    if errs:  # pragma: no cover - 内部自检
        raise _bad("NF-DBG-002", "内部错误：新建会话未过 closed schema：%s @ %s" % (errs[0]["message"], errs[0]["path"]),
                   "报告实现缺陷", path=errs[0]["path"])
    _save_session(root, session)
    return {"schema": OPERATION_SCHEMA, "action": "start", "status": "created", "changed": True,
            "written": True, "session_id": sid, "session": session}


# --------------------------------------------------------------------------- step / skip / edit / abort

def _execute_core(session: dict, idx: int) -> tuple[bool, dict | None]:
    """执行 steps[idx] 一次：更新 step 记录 / slot_values / cursor / history / digest。不写盘。"""
    steps = session["steps"]
    step = steps[idx]
    plan = session["source"]["plan"]
    plan_step = plan["steps"][idx]
    defn = effective_step(plan_step, step["params"])
    sid = step["step_id"]
    resolved: dict[str, Any] = {}
    missing: list[str] = []
    for name in defn.get("inputs", []):
        cell = session["slot_values"].get(name)
        if cell is None:
            resolved[name] = None
            missing.append(name)
        else:
            resolved[name] = copy.deepcopy(cell)
            if not cell["bound"]:
                missing.append(name)
    snapshot = {
        "plan_digest": session["source"]["digest"],
        "step": sid,
        "node": step["node"],
        "executor": step["executor"],
        "module": step["module"],
        "params": copy.deepcopy(step["params"]),
        "definition_digest": step_inputs_digest(defn),
        "resolved": resolved,
        "missing": missing,
    }
    prev = step["status"]
    step["attempt"] = int(step["attempt"]) + 1
    step["inputs"] = snapshot
    step["inputs_digest"] = digest(snapshot)
    if missing:
        err = {"code": "NF-DBG-007",
               "message": "步骤 %s 前置条件不满足：输入槽未绑定/不可解析：%s" % (sid, ", ".join(missing)),
               "fix": "用 nf debug-session edit <id> --slot <槽名>=<JSON> 绑定输入后重走（或 start 时给 --inputs）"}
        step["status"] = "failed"
        step["outputs"] = None
        step["outputs_digest"] = None
        step["error"] = err
        step["skip_reason"] = None
        session["cursor"] = idx
        _append_history(session, {
            "action": "step", "step_index": idx, "step_id": sid, "attempt": step["attempt"],
            "from_status": prev, "to_status": "failed", "inputs_digest": step["inputs_digest"],
            "outputs_digest": None, "outputs": None, "error": err, "skip_reason": None, "edit": None,
            "note": "precondition_failed",
        })
        return False, err
    artifact = artifact_for(session["source"]["digest"], defn)
    step["status"] = "done"
    step["outputs"] = artifact
    step["outputs_digest"] = digest(artifact)
    step["error"] = None
    step["skip_reason"] = None
    for name in step_produces(defn):
        if name in session["slot_values"]:
            session["slot_values"][name] = _make_cell(name, value=copy.deepcopy(artifact), source="step",
                                                      from_step=sid, from_output=name)
    nxt = _next_pending(steps)
    if nxt is None:
        session["status"] = "completed"
        session["cursor"] = len(steps)
    else:
        session["status"] = "active"
        session["cursor"] = nxt
    _append_history(session, {
        "action": "step", "step_index": idx, "step_id": sid, "attempt": step["attempt"],
        "from_status": prev, "to_status": "done", "inputs_digest": step["inputs_digest"],
        "outputs_digest": step["outputs_digest"], "outputs": artifact, "error": None,
        "skip_reason": None, "edit": None, "note": None,
    })
    return True, None


def _op_result(action: str, session: dict, **extra: Any) -> dict:
    out = {"schema": OPERATION_SCHEMA, "action": action, "changed": True, "session_id": session["id"],
           "session": session}
    out.update(extra)
    return out


def step_session(root: Path | str, session_id: str, *, expect_revision: int | None = None,
                 confirm: bool = False) -> dict:
    if not confirm:
        raise _bad("NF-DBG-006", "step 需要显式 --confirm；未写任何文件", "加 --confirm 重试", path="$")
    _check_id(session_id)
    with _SessionLock(root, session_id):
        session = load_session(root, ref=session_id)
        _check_expect(session, expect_revision)
        if session["status"] != "active":
            raise _bad("NF-DBG-009", "会话 %s 状态为 %s：不能再 step（终态/非 active）" % (session_id, session["status"]),
                       "completed 会话只读回查；aborted 终端不可恢复；要重走用 edit（仅 active/completed）", exit=3, path="$.status")
        idx = session["cursor"]
        steps = session["steps"]
        if idx >= len(steps) or steps[idx]["status"] not in ("pending", "failed"):
            raise _bad("NF-DBG-002", "cursor=%d 不是待执行步骤（pending/failed）；会话不变量被破坏" % idx,
                       "用 verify 复核；不要手改会话", path="$.cursor")
        ok, err = _execute_core(session, idx)
        _save_session(root, session)
        res = _op_result("step", session, step_index=idx, step_id=steps[idx]["step_id"], ok=ok)
    if not ok and err is not None:
        raise _bad("NF-DBG-007", err["message"], err["fix"], path="$.steps[%d]" % idx, result=res)
    return res


def skip_session(root: Path | str, session_id: str, *, reason: str | None = None,
                 expect_revision: int | None = None, confirm: bool = False) -> dict:
    if not confirm:
        raise _bad("NF-DBG-006", "skip 需要显式 --confirm；未写任何文件", "加 --confirm 重试", path="$")
    _check_id(session_id)
    if reason is None:
        reason = "user_skipped"
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
        raise _bad("NF-DBG-006", "skip 的 --reason 必须是非空字符串且 ≤500；未写入", "给 --reason 说明为何跳过该步", path="$")
    with _SessionLock(root, session_id):
        session = load_session(root, ref=session_id)
        _check_expect(session, expect_revision)
        if session["status"] != "active":
            raise _bad("NF-DBG-009", "会话 %s 状态为 %s：不能 skip" % (session_id, session["status"]),
                       "completed/aborted 会话不可再修改", exit=3, path="$.status")
        idx = session["cursor"]
        steps = session["steps"]
        if idx >= len(steps) or steps[idx]["status"] not in ("pending", "failed"):
            raise _bad("NF-DBG-002", "cursor=%d 不是待执行步骤（pending/failed），不能 skip" % idx,
                       "用 show 确认当前步骤", path="$.cursor")
        step = steps[idx]
        prev = step["status"]
        step["status"] = "skipped"
        step["skip_reason"] = reason
        step["error"] = None
        step["inputs"] = None
        step["inputs_digest"] = None
        step["outputs"] = None
        step["outputs_digest"] = None
        nxt = _next_pending(steps)
        if nxt is None:
            session["status"] = "completed"
            session["cursor"] = len(steps)
        else:
            session["status"] = "active"
            session["cursor"] = nxt
        _append_history(session, {
            "action": "skip", "step_index": idx, "step_id": step["step_id"], "attempt": None,
            "from_status": prev, "to_status": "skipped", "inputs_digest": None, "outputs_digest": None,
            "outputs": None, "error": None, "skip_reason": reason, "edit": None, "note": "skipped_without_executing",
        })
        _save_session(root, session)
        return _op_result("skip", session, step_index=idx, step_id=step["step_id"], skip_reason=reason)


def _resolve_at(steps: list[dict], at: Any) -> int:
    """--at 接受 0 基下标或 step_id（S01）。不存在 → NF-DBG-002。"""
    if isinstance(at, bool):
        raise _bad("NF-DBG-006", "--at 非法：%r" % (at,), "给 step_id（如 S01）或 0 基下标", path="$")
    if isinstance(at, int):
        idx = at
    elif isinstance(at, str) and at.strip().isdigit():
        idx = int(at.strip())
    elif isinstance(at, str):
        hits = [i for i, s in enumerate(steps) if s["step_id"] == at.strip()]
        if len(hits) != 1:
            raise _bad("NF-DBG-002", "edit --at 指向不存在的步骤：%r（可用：%s）" % (at, ", ".join(s["step_id"] for s in steps)),
                       "用 show 里的 step_id 或 0 基下标", path="$.steps")
        idx = hits[0]
    else:
        raise _bad("NF-DBG-006", "--at 类型非法：%r" % (at,), "给 step_id（如 S01）或 0 基下标", path="$")
    if idx < 0 or idx >= len(steps):
        raise _bad("NF-DBG-002", "edit --at 下标越界：%d（共 %d 步）" % (idx, len(steps)),
                   "用 show 里的 step_id 或 0..%d 的下标" % (len(steps) - 1), path="$.steps")
    return idx


def edit_session(root: Path | str, session_id: str, *, at: Any = None, params: Any = None, slots: Any = None,
                 expect_revision: int | None = None, confirm: bool = False) -> dict:
    """改 params/槽位值 → 从目标步起重置并立刻重走目标步一次（旧 attempt/outputs 入 history）。"""
    if not confirm:
        raise _bad("NF-DBG-006", "edit 需要显式 --confirm；未写任何文件", "加 --confirm 重试", path="$")
    _check_id(session_id)
    if params is None and not slots:
        raise _bad("NF-DBG-006", "edit 至少需要一个 --params 或 --slot <名>=<JSON>；未写任何文件",
                   "例：nf debug-session edit dbg_... --at S01 --params '{\"tone\":\"温暖\"}' --confirm", path="$")
    if params is not None:
        if not isinstance(params, dict):
            raise _bad("NF-DBG-006", "--params 必须是 JSON 对象；未写任何文件", "传 {\"key\":value} 形状", path="$")
        _canon(params, "edit params")
    if slots is None:
        slots = {}
    if not isinstance(slots, dict):
        raise _bad("NF-DBG-006", "--slot 解析失败（须 name=JSON 可重复）；未写任何文件", "例：--slot SLT-01=\"文本\"", path="$")
    for name in slots:
        _canon(slots[name], "edit slot %s" % name)
    with _SessionLock(root, session_id):
        session = load_session(root, ref=session_id)
        _check_expect(session, expect_revision)
        if session["status"] == "aborted":
            raise _bad("NF-DBG-009", "会话 %s 已 aborted：终端不可 edit/重走" % session_id,
                       "开新会话（start）重新调试；aborted 状态只读回查", exit=3, path="$.status")
        steps = session["steps"]
        cursor = session["cursor"]
        if at is None:
            if session["status"] != "active":
                raise _bad("NF-DBG-002", "会话已完成：edit 必须显式 --at <step_id|index> 指定重走起点",
                           "例：--at S02 从第 2 步重走", path="$.cursor")
            idx = cursor
        else:
            idx = _resolve_at(steps, at)
        if session["status"] == "active" and idx > cursor:
            raise _bad("NF-DBG-002", "不能越过 cursor：当前 cursor=%d，--at=%d 是后续尚未到达的步骤；未写入" % (cursor, idx),
                       "只能 edit 当前步或 cursor 之前的已完成步骤", path="$.cursor")
        for name in slots:
            if name not in session["slot_values"]:
                raise _bad("NF-DBG-002", "未知槽位 %r（可用：%s）；未写入" % (name, ", ".join(session["slot_values"]) or "无"),
                           "只用 plan.slots 声明的 SLT-xx 槽位", path="$.slot_values.%s" % name)
        step = steps[idx]
        old_session_status = session["status"]
        params_before = copy.deepcopy(step["params"])
        slots_before = {name: copy.deepcopy(session["slot_values"][name]) for name in slots}
        reset: list[dict] = []
        reset_ids: set[str] = set()
        for i in range(idx, len(steps)):
            s = steps[i]
            if s["status"] != "pending":
                reset.append({
                    "index": i, "step_id": s["step_id"], "from_status": s["status"], "attempt": s["attempt"],
                    "inputs_digest": s["inputs_digest"], "outputs_digest": s["outputs_digest"],
                    "outputs": copy.deepcopy(s["outputs"]),
                })
                reset_ids.add(s["step_id"])
            s["status"] = "pending"
            s["inputs"] = None
            s["inputs_digest"] = None
            s["outputs"] = None
            s["outputs_digest"] = None
            s["error"] = None
            s["skip_reason"] = None
        for name, cell in list(session["slot_values"].items()):
            if cell["source"] == "step" and cell["from_step"] in reset_ids:
                session["slot_values"][name] = _make_cell(name)
        if params is not None:
            step["params"] = copy.deepcopy(params)
        for name, value in slots.items():
            session["slot_values"][name] = _make_cell(name, value=copy.deepcopy(value), source="edit")
        slots_after = {name: copy.deepcopy(session["slot_values"][name]) for name in slots}
        session["cursor"] = idx
        session["status"] = "active"
        edit_info = {
            "at_index": idx,
            "at_step_id": step["step_id"],
            "params_before": params_before,
            "params_after": copy.deepcopy(step["params"]),
            "slots_before": slots_before,
            "slots_after": slots_after,
            "reset": reset,
            "rerun": True,
        }
        _append_history(session, {
            "action": "edit", "step_index": idx, "step_id": step["step_id"], "attempt": None,
            "from_status": old_session_status, "to_status": "active", "inputs_digest": None,
            "outputs_digest": None, "outputs": None, "error": None, "skip_reason": None,
            "edit": edit_info, "note": "params" if params is not None else "slots",
        })
        ok, err = _execute_core(session, idx)
        _save_session(root, session)
        res = _op_result("edit", session, step_index=idx, step_id=step["step_id"], edit=edit_info, ok=ok)
        if not ok and err is not None:
            raise _bad("NF-DBG-007", err["message"], err["fix"], path="$.steps[%d]" % idx, result=res)
        return res


def abort_session(root: Path | str, session_id: str, *, reason: str | None = None,
                  expect_revision: int | None = None, confirm: bool = False) -> dict:
    if not confirm:
        raise _bad("NF-DBG-006", "abort 需要显式 --confirm；未写任何文件", "加 --confirm 重试", path="$")
    _check_id(session_id)
    if reason is not None and (not isinstance(reason, str) or len(reason) > 500):
        raise _bad("NF-DBG-006", "abort 的 --reason 必须是字符串且 ≤500", "给简短原因或省略", path="$")
    with _SessionLock(root, session_id):
        session = load_session(root, ref=session_id)
        _check_expect(session, expect_revision)
        if session["status"] != "active":
            raise _bad("NF-DBG-009", "会话 %s 状态为 %s：不能 abort（只允许 active → aborted）" % (session_id, session["status"]),
                       "completed 只读回查；aborted 已终态", exit=3, path="$.status")
        old_cursor = session["cursor"]
        session["status"] = "aborted"
        _append_history(session, {
            "action": "abort", "step_index": None, "step_id": None, "attempt": None,
            "from_status": "active", "to_status": "aborted", "inputs_digest": None, "outputs_digest": None,
            "outputs": None, "error": None, "skip_reason": None, "edit": None,
            "note": reason if reason else "aborted_by_user",
        })
        _save_session(root, session)
        return _op_result("abort", session, cursor_preserved=old_cursor)


# --------------------------------------------------------------------------- show

def _source_summary(session: dict) -> dict:
    src = session["source"]
    return {"kind": src["kind"], "id": src["id"], "schema": src["schema"], "digest": src["digest"],
            "path": src["path"], "inputs": copy.deepcopy(src["inputs"])}


def show_session(root: Path | str, *, ref: str | None = None, file_path: str | None = None) -> dict:
    session = load_session(root, ref=ref, file_path=file_path)
    steps = session["steps"]
    cursor = session["cursor"]
    status = session["status"]
    current = None
    nxt = None
    if status == "active" and 0 <= cursor < len(steps):
        s = steps[cursor]
        current = {"index": s["index"], "step_id": s["step_id"], "name": s["name"], "executor": s["executor"],
                   "status": s["status"], "attempt": s["attempt"]}
        nxt = {"index": s["index"], "step_id": s["step_id"], "name": s["name"], "executor": s["executor"],
               "status": s["status"], "attempt": s["attempt"], "retry": s["status"] == "failed"}
    last_output = None
    for entry in reversed(session["history"]):
        if entry["action"] == "step" and entry["outputs"] is not None:
            last_output = {"step_index": entry["step_index"], "step_id": entry["step_id"],
                           "attempt": entry["attempt"], "inputs_digest": entry["inputs_digest"],
                           "outputs_digest": entry["outputs_digest"], "outputs": copy.deepcopy(entry["outputs"])}
            break
    progress = {"total": len(steps), "done": 0, "skipped": 0, "failed": 0, "pending": 0}
    for s in steps:
        progress[s["status"]] += 1
    res = {
        "schema": SHOW_SCHEMA,
        "session_id": session["id"],
        "revision": session["revision"],
        "status": status,
        "cursor": cursor,
        "source": _source_summary(session),
        "steps": copy.deepcopy(steps),
        "slot_values": copy.deepcopy(session["slot_values"]),
        "current": current,
        "next_step": nxt,
        "last_output": last_output,
        "progress": progress,
        "history": copy.deepcopy(session["history"]),
        "debug_digest": session["debug_digest"],
    }
    res["show_digest"] = digest(res)
    return res


# --------------------------------------------------------------------------- verify

def _semantic_issues(session: dict) -> tuple[dict[str, bool], list[dict], int]:
    """复算会话全部语义不变量；返回 (checks, issues, attempts_checked)。"""
    checks = {"cursor_status": True, "steps": True, "digests": True, "artifacts": True,
              "slots": True, "history": True}
    issues: list[dict] = []

    def bad(check: str, path: str, reason: str) -> None:
        checks[check] = False
        issues.append(_issue("NF-DBG-002", path, reason, "debug session 只能由 debug-session 命令推进；用干净快照重来"))

    steps = session["steps"]
    plan = session["source"]["plan"]
    plan_digest = session["source"]["digest"]
    status = session["status"]
    cursor = session["cursor"]
    plan_steps = plan.get("steps") or []
    if len(steps) != len(plan_steps):
        bad("steps", "$.steps", "steps 数量 %d ≠ 源计划 %d" % (len(steps), len(plan_steps)))
    for i, s in enumerate(steps):
        p = "$.steps[%d]" % i
        if s["index"] != i:
            bad("steps", p + ".index", "index 应为 %d，收到 %s" % (i, s["index"]))
        if i < len(plan_steps):
            ps = plan_steps[i]
            if s["step_id"] != step_id(ps):
                bad("steps", p + ".step_id", "step_id %s ≠ 源计划 %s" % (s["step_id"], step_id(ps)))
            if s["executor"] != ps.get("executor") or s["node"] != ps.get("node") or s["module"] != ps.get("module"):
                bad("steps", p, "executor/node/module 与源计划不一致")
        st = s["status"]
        if st == "pending":
            if s["attempt"] < 0 or s["outputs"] is not None or s["outputs_digest"] is not None or s["error"] is not None or s["skip_reason"] is not None or s["inputs"] is not None or s["inputs_digest"] is not None:
                bad("steps", p, "pending 步不应带 inputs/outputs/error/skip_reason")
        elif st == "skipped":
            if not (isinstance(s["skip_reason"], str) and s["skip_reason"]) or s["outputs"] is not None or s["outputs_digest"] is not None or s["error"] is not None or s["inputs"] is not None:
                bad("steps", p, "skipped 步必须有 skip_reason 且无执行产物/错误/输入快照")
        elif st in ("done", "failed"):
            if s["attempt"] < 1:
                bad("steps", p + ".attempt", "%s 步 attempt 必须 ≥1" % st)
            if s["inputs"] is None or s["inputs_digest"] is None:
                bad("steps", p, "%s 步必须保留最近一次 inputs 快照与 inputs_digest" % st)
            elif s["inputs_digest"] != digest(s["inputs"]):
                bad("digests", p + ".inputs_digest", "inputs_digest 不能复算 inputs 快照")
            if st == "done":
                if s["outputs"] is None or s["outputs_digest"] is None or s["error"] is not None or s["skip_reason"] is not None:
                    bad("steps", p, "done 步必须有 outputs/outputs_digest 且无 error/skip_reason")
                elif s["outputs_digest"] != digest(s["outputs"]):
                    bad("digests", p + ".outputs_digest", "outputs_digest 不能复算 outputs")
            else:
                if s["error"] is None or s["outputs"] is not None or s["outputs_digest"] is not None or s["skip_reason"] is not None:
                    bad("steps", p, "failed 步必须有 error 且无 outputs/skip_reason")
        else:
            bad("steps", p + ".status", "未知 status=%r" % st)
        if i < len(plan_steps) and st in ("done", "failed"):
            defn = effective_step(plan_steps[i], s["params"])
            exp = artifact_for(plan_digest, defn)
            snap = s["inputs"] or {}
            if snap.get("definition_digest") != exp["inputs_digest"]:
                bad("artifacts", p + ".inputs.definition_digest", "definition_digest 与同源 step_inputs_digest 不一致")
            if snap.get("params") != s["params"]:
                bad("artifacts", p + ".inputs.params", "inputs.params 与生效 params 不一致")
            if snap.get("plan_digest") != plan_digest or snap.get("step") != s["step_id"]:
                bad("artifacts", p + ".inputs", "inputs 快照的 plan_digest/step 与源不一致")
            if st == "done" and s["outputs"] != exp:
                bad("artifacts", p + ".outputs", "outputs 与 artifact_for(plan_digest, effective_step) 不一致")
            if st == "done" and exp["params_digest"] != digest(s["params"]):
                bad("artifacts", p + ".params_digest", "params_digest 不能复算生效 params")
            if st == "done" and exp["result_digest"] != digest({"plan_digest": plan_digest, "step": s["step_id"], "node": s["node"], "executor": s["executor"], "inputs_digest": exp["inputs_digest"], "params_digest": exp["params_digest"]}):
                bad("artifacts", p + ".result_digest", "result_digest 不能复算")
            if st == "done" and snap.get("missing"):
                bad("artifacts", p + ".inputs.missing", "done 步的 inputs 仍有 missing 输入")
        if st == "done":
            snap = s["inputs"] or {}
            resolved = snap.get("resolved") or {}
            if any(isinstance(c, dict) and not c.get("bound") for c in resolved.values()) or snap.get("missing"):
                bad("artifacts", p + ".inputs.resolved", "done 步存在未绑定输入")
    # ---- cursor/status invariants
    if status == "completed":
        if cursor != len(steps):
            bad("cursor_status", "$.cursor", "completed 会话 cursor 应为 %d，收到 %d" % (len(steps), cursor))
        for i, s in enumerate(steps):
            if s["status"] not in ("done", "skipped"):
                bad("cursor_status", "$.steps[%d].status" % i, "completed 会话所有步须 done|skipped，收到 %s" % s["status"])
    elif status in ("active", "aborted"):
        if not (0 <= cursor < len(steps)):
            bad("cursor_status", "$.cursor", "%s 会话 cursor=%d 必须落在 0..%d" % (status, cursor, len(steps) - 1))
        else:
            for i, s in enumerate(steps):
                if i < cursor and s["status"] not in ("done", "skipped"):
                    bad("cursor_status", "$.steps[%d].status" % i, "cursor 之前只能是 done|skipped，收到 %s" % s["status"])
                if i == cursor and s["status"] not in ("pending", "failed"):
                    bad("cursor_status", "$.steps[%d].status" % i, "cursor 指向的步必须是 pending|failed，收到 %s" % s["status"])
                if i > cursor and s["status"] != "pending":
                    bad("cursor_status", "$.steps[%d].status" % i, "cursor 之后必须是 pending，收到 %s" % s["status"])
    else:
        bad("cursor_status", "$.status", "未知 status=%r" % status)

    # ---- slots + history replay
    history = session["history"]
    attempts_checked = 0
    replay: dict[str, dict] = {}
    seq_attempt: dict[int, int] = {}
    for n, e in enumerate(history):
        hp = "$.history[%d]" % n
        if e["seq"] != n + 1:
            bad("history", hp + ".seq", "history seq 必须从 1 连续，收到 %s" % e["seq"])
        if e["revision"] != n + 1:
            bad("history", hp + ".revision", "history revision 应等于 seq=%d，收到 %s" % (n + 1, e["revision"]))
        if n == 0 and e["action"] != "start":
            bad("history", hp + ".action", "首条 history 必须是 start")
        if n > 0 and e["action"] == "start":
            bad("history", hp + ".action", "start 只能出现一次且在首条")
        act = e["action"]
        if act == "start":
            src_inputs = session["source"].get("inputs") or {}
            replay = {name: (_make_cell(name, value=src_inputs[name], source="input") if name in src_inputs else _make_cell(name))
                      for name in (plan.get("slots") or [])}
        elif act == "step":
            attempts_checked += 1
            idx = e["step_index"]
            if not isinstance(idx, int) or idx < 0 or idx >= len(steps):
                bad("history", hp + ".step_index", "step 事件 step_index 非法：%r" % (idx,))
                continue
            s = steps[idx]
            if e["step_id"] != s["step_id"]:
                bad("history", hp + ".step_id", "step 事件 step_id 与 steps[%d] 不一致" % idx)
            seq_attempt[idx] = seq_attempt.get(idx, 0) + 1
            if e["attempt"] != seq_attempt[idx]:
                bad("history", hp + ".attempt", "steps[%d] 第 %d 次 step 事件 attempt 应为 %d，收到 %s" % (idx, seq_attempt[idx], seq_attempt[idx], e["attempt"]))
            if e["to_status"] == "done":
                if e["outputs"] is None or e["outputs_digest"] != digest(e["outputs"]):
                    bad("history", hp + ".outputs", "done 事件必须保留可复算的 outputs/outputs_digest")
                if e["error"] is not None:
                    bad("history", hp + ".error", "done 事件不应带 error")
                if e["outputs"] is not None:
                    for name in step_produces(effective_step(plan_steps[idx], s["params"])):
                        if name in replay:
                            replay[name] = _make_cell(name, value=copy.deepcopy(e["outputs"]), source="step",
                                                      from_step=s["step_id"], from_output=name)
            elif e["to_status"] == "failed":
                if e["outputs"] is not None or e["outputs_digest"] is not None or e["error"] is None:
                    bad("history", hp, "failed 事件必须带 error 且无 outputs")
            else:
                bad("history", hp + ".to_status", "step 事件的 to_status 必须是 done|failed，收到 %r" % e["to_status"])
        elif act == "skip":
            if not e["skip_reason"]:
                bad("history", hp + ".skip_reason", "skip 事件必须有 skip_reason")
            if e["outputs"] is not None or e["outputs_digest"] is not None:
                bad("history", hp, "skip 事件不应带 outputs")
        elif act == "edit":
            ed = e.get("edit")
            if not isinstance(ed, dict) or not isinstance(ed.get("reset"), list):
                bad("history", hp + ".edit", "edit 事件必须带 edit{reset[],slots_after{}}")
                continue
            reset_ids = {r.get("step_id") for r in ed["reset"] if isinstance(r, dict)}
            for name, cell in list(replay.items()):
                if cell["source"] == "step" and cell["from_step"] in reset_ids:
                    replay[name] = _make_cell(name)
            for name, cell in (ed.get("slots_after") or {}).items():
                if name not in replay:
                    bad("history", hp + ".edit.slots_after", "edit 槽位 %r 不在 plan.slots" % name)
                else:
                    replay[name] = copy.deepcopy(cell)
            for r in ed["reset"]:
                if isinstance(r, dict) and r.get("outputs") is not None and r.get("outputs_digest") != digest(r["outputs"]):
                    bad("history", hp + ".edit.reset", "reset 里保留的旧 outputs_digest 不能复算旧 outputs")
        elif act == "abort":
            if n != len(history) - 1:
                bad("history", hp + ".action", "abort 必须是最后一条 history")
        if act in ("skip", "edit", "abort") and e["action"] != "step":
            idx = e["step_index"]
            if act in ("skip", "edit") and isinstance(idx, int) and 0 <= idx < len(steps):
                if e["step_id"] != steps[idx]["step_id"]:
                    bad("history", hp + ".step_id", "%s 事件 step_id 与 steps[%d] 不一致" % (act, idx))
    if session["revision"] != len(history):
        bad("history", "$.revision", "revision=%s 应等于 history 长度 %d（每次变更 +1）" % (session["revision"], len(history)))
    if history and history[-1]["revision"] != session["revision"]:
        bad("history", "$.history[-1].revision", "最后一条 history revision 与当前 revision 不一致")
    last_act = history[-1]["action"] if history else None
    if last_act == "abort" and status != "aborted":
        bad("history", "$.history[-1]", "最后一条是 abort，但会话 status=%s" % status)
    if last_act != "abort" and status == "aborted":
        bad("history", "$.history[-1]", "会话 status=aborted，但最后一条 history 不是 abort")
    for i, s in enumerate(steps):
        if s["attempt"] != seq_attempt.get(i, 0):
            bad("history", "$.steps[%d].attempt" % i, "attempt=%d ≠ history 中该步 step 事件数 %d" % (s["attempt"], seq_attempt.get(i, 0)))
    # ---- slot_values replay + cell well-formedness
    actual = session["slot_values"]
    if set(actual) != set(plan.get("slots") or []):
        bad("slots", "$.slot_values", "slot_values 键与 plan.slots 不一致")
    for name, cell in actual.items():
        cp = "$.slot_values.%s" % name
        if cell["slot"] != name:
            bad("slots", cp + ".slot", "cell.slot=%r ≠ 键 %r" % (cell["slot"], name))
        if cell["source"] == "unbound":
            if cell["bound"] or cell["value"] is not None or cell["value_digest"] is not None or cell["artifact_digest"] is not None or cell["from_step"] is not None or cell["from_output"] is not None:
                bad("slots", cp, "unbound cell 必须全空")
        else:
            if not cell["bound"]:
                bad("slots", cp + ".bound", "source=%s 的 cell 必须 bound=true" % cell["source"])
            try:
                if cell["value_digest"] != digest(cell["value"]):
                    bad("slots", cp + ".value_digest", "value_digest 不能复算 value")
            except CanonicalError:
                bad("slots", cp + ".value", "value 不能 canonical 化")
            if cell["source"] == "step":
                if cell["artifact_digest"] != cell["value_digest"]:
                    bad("slots", cp + ".artifact_digest", "step 来源 cell 的 artifact_digest 应等于 value_digest")
                if not cell["from_step"] or not cell["from_output"]:
                    bad("slots", cp, "step 来源 cell 必须有 from_step/from_output")
            elif cell["artifact_digest"] is not None or cell["from_step"] is not None or cell["from_output"] is not None:
                bad("slots", cp, "input/edit 来源 cell 不应带 from_step/artifact_digest")
    if replay != actual:
        bad("slots", "$.slot_values", "slot_values 与按 history 重放的结果不一致（中间态/槽位值不可信）")
    return checks, issues, attempts_checked


def verify_session(root: Path | str, *, ref: str | None = None, file_path: str | None = None) -> dict:
    """只读强校验：schema + debug_digest + 源新鲜 + 步骤/摘要/产物/槽位/历史重放；任何不符按码拒绝。"""
    if bool(ref) == bool(file_path):
        raise _bad("NF-DBG-006", "需要且只能给一个会话 id 或 --file <session.json>", "例如 nf debug-session verify dbg_...", path="$")
    if file_path:
        p = Path(str(file_path)).expanduser()
        if not p.is_absolute():
            p = (Path.cwd() / p).resolve()
    else:
        sid = _check_id(ref)
        p = session_path(root, sid)
    doc = _read_json_file(p)
    if not isinstance(doc, dict):
        raise _bad("NF-DBG-001", "会话顶层必须是 JSON object", "按 nf-debug-session/1 修复", path="$")
    checks = {"schema": True, "digest": True, "source": True, "cursor_status": True, "steps": True,
              "digests": True, "artifacts": True, "slots": True, "history": True}
    issues: list[dict] = []
    steps_checked = 0
    attempts_checked = 0
    session_digest = doc.get("debug_digest") if isinstance(doc.get("debug_digest"), str) else None
    errs = schema_errors("nf-debug-session", doc)
    if errs:
        checks["schema"] = False
        for e in errs:
            issues.append(_issue("NF-DBG-001", e["path"], e["message"], "按 app/schema/debug-session/nf-debug-session.schema.json 修复"))
    else:
        steps_checked = len(doc["steps"])
        computed = digest({k: v for k, v in doc.items() if k != "debug_digest"})
        if computed != doc["debug_digest"]:
            checks["digest"] = False
            issues.append(_issue("NF-DBG-003", "$.debug_digest",
                                 "debug_digest 不符：记录 %s ≠ 复算 %s（tamper）" % (doc["debug_digest"], computed),
                                 "不要手改会话文件；从干净快照重来"))
        fresh, why, cur = _source_state(doc)
        if not fresh:
            checks["source"] = False
            issues.append(_issue("NF-DBG-004", "$.source.digest",
                                 "源计划 stale（%s）：记录 %s，当前 %s" % (why, doc["source"]["digest"], cur),
                                 "用新计划重新 start（新 --id）；旧会话不能继续/校验"))
        sem_checks, sem_issues, attempts_checked = _semantic_issues(doc)
        checks.update(sem_checks)
        issues.extend(sem_issues)
    report = {
        "schema": VERIFY_SCHEMA,
        "session_id": doc.get("id") if isinstance(doc.get("id"), str) else None,
        "verified": not issues,
        "checks": checks,
        "issues": issues,
        "steps_checked": steps_checked,
        "attempts_checked": attempts_checked,
        "session_digest": session_digest,
    }
    report["verify_digest"] = digest(report)
    if not issues:
        return report
    codes = [i["code"] for i in issues]
    for code, exit_code in (("NF-DBG-001", 1), ("NF-DBG-003", 3), ("NF-DBG-004", 3)):
        if code in codes:
            first = next(i for i in issues if i["code"] == code)
            raise AppError(code, message="verify 未通过：%s：%s（共 %d 条 issue）" % (first["path"], first["reason"], len(issues)),
                           fix=first["fix"], path=first["path"], exit=exit_code, result=report)
    first = issues[0]
    raise AppError("NF-DBG-002", message="verify 未通过：%s：%s（共 %d 条 issue）" % (first["path"], first["reason"], len(issues)),
                   fix=first["fix"], path=first["path"], exit=1, result=report)

