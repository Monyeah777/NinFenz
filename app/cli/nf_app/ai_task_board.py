"""V7-53 AI 任务计划板（nf-ai-task-board/1）纯 Python 引擎。

从真实 nf-production-order/1 的输入槽位派生每槽位一个 AI task（att_ 确定性 id），
任务 slot{slot_id,path,pointer} 指回生产单真实输入槽位对象；depends_on/blocked_by/status
(todo|ready|running|done|failed)/attempt/max_attempts/result/error；start 仅 ready→running；
complete 仅 running 且候选必须真实存在于 V7-17 slot-candidate-set store（nf-slot-candidate-set/1）
且 source.kind=ai_task、source.ref=ai-task-board:<board_id>:<task_id>、候选集合 slot 与本任务
槽位一致，结果写 result{candidate_id,candidate_set_id,candidate_path,digest}，不自动 select；
fail 仅 running→failed+reason；retry 仅 failed→attempt+1（新 attempt 必须 < max_attempts，否则拒绝）。
summary{todo,ready,running,done,failed,blocked} 一眼看阻塞；history 追加 seq；board_digest 覆盖全文。
本工具不调用 AI/LLM/provider，无并发调度；只做计划板/状态机/候选区关联；未接 MCP/Studio。
"""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._lazy_jsonschema import Draft202012Validator

from . import slot_candidates as sc
from .canonical import CanonicalError, JsonParseError, digest, loads_strict, sha256_hex
from .errors import AppError
from .io_utils import write_json_atomic
from .paths import schema_dir

BOARD_SCHEMA = "nf-ai-task-board/1"
PLAN_SCHEMA = "nf-ai-task-plan/1"
VERIFY_SCHEMA = "nf-ai-task-board-verify/1"
SHOW_SCHEMA = "nf-ai-task-board-show/1"
LIST_SCHEMA = "nf-ai-task-board-list/1"
BLOCKERS_SCHEMA = "nf-ai-task-board-blockers/1"
OPERATION_SCHEMA = "nf-ai-task-board-operation/1"
DERIVE_SCHEMA = "nf-ai-task-board-derive/1"
BOARDS_DIR = "ai-task-boards"
DEFAULT_MAX_ATTEMPTS = 3

BOARD_RE = re.compile(r"^atb_[0-9a-f]{16}$")
TASK_RE = re.compile(r"^att_[0-9a-f]{16}$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
POINTER_RE = re.compile(r"^/inputs/(0|[1-9][0-9]*)$")
STATUSES = ("todo", "ready", "running", "done", "failed")

SCHEMA_FILES = {
    "board": "nf-ai-task-board.schema.json",
    "plan": "nf-ai-task-plan.schema.json",
    "verify": "nf-ai-task-board-verify.schema.json",
    "show": "nf-ai-task-board-show.schema.json",
    "list": "nf-ai-task-board-list.schema.json",
    "blockers": "nf-ai-task-board-blockers.schema.json",
    "operation": "nf-ai-task-board-operation.schema.json",
    "derive": "nf-ai-task-board-derive.schema.json",
}

STALE_CODES = {"order_missing", "order_changed", "order_invalid", "order_id_mismatch", "slot_mismatch"}
CHECK_KEYS = ("schema", "board_digest", "board_id", "task_ids", "dependencies", "task_states", "summary", "history", "order", "candidates")

_FIX = {
    "NF-ATB-001": "按 nf ai-task-board --help 与 app/schema/ai_task_board/ closed schema 修正输入；order 必须是 --root 内真实 nf-production-order/1 且至少一个不重名输入槽位；plan 依赖只能指向已知槽位且不得成环；--at 为 <=64 字符时间戳",
    "NF-ATB-002": "核对 --root、board 引用（atb_ id 或文件路径）、任务（att_ id 或 slot_id）、候选集合与候选 id；不存在/不可读/坏 JSON 不创建不编造",
    "NF-ATB-003": "不要手改 ai-task-boards/ 或 slot-candidate-sets/；用 nf ai-task-board verify BOARD 看 issues[].code/path 定位；候选缺失/被改/候选集合不完整/槽位或 provenance 不匹配/board 或 history 被改都会失败；本工具不自动修复",
    "NF-ATB-004": "生产单或槽位已变（order 文件缺失/非法/摘要不符/槽位指针不再指向同一 slot_id）：board 标记 stale；从当前生产单重新 derive 新 board，不要手改旧 board",
    "NF-ATB-005": "状态机/策略拒绝：start 仅 ready；complete/fail 仅 running；retry 仅 failed 且 attempt+1 < max_attempts；目标 board 已存在不同内容不覆盖；未写任何文件",
}


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=fix or _FIX.get(code, "按 nf ai-task-board --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _at(at: Any) -> str:
    if at is None:
        return now_iso()
    if not isinstance(at, str) or not at.strip() or len(at.strip()) > 64:
        _err("NF-ATB-001", "--at 必须是非空字符串（<=64，如 2026-12-19T02:00:00Z）", path="$.at")
    return at.strip()


def provenance(board_id: str, task_id: str) -> str:
    return "ai-task-board:" + board_id + ":" + task_id


def _schema_root() -> Path:
    return schema_dir() / "ai_task_board"


_VALIDATORS: dict[str, Draft202012Validator] = {}
_ORDER_VALIDATOR: list[Draft202012Validator] = []


def _validator(key: str) -> Draft202012Validator:
    if key not in _VALIDATORS:
        path = _schema_root() / SCHEMA_FILES[key]
        _VALIDATORS[key] = Draft202012Validator(json.loads(path.read_text(encoding="utf-8")))
    return _VALIDATORS[key]


def _order_validator() -> Draft202012Validator:
    if not _ORDER_VALIDATOR:
        _ORDER_VALIDATOR.append(Draft202012Validator(json.loads((schema_dir() / "nf-production-order.schema.json").read_text(encoding="utf-8"))))
    return _ORDER_VALIDATOR[0]


def _epath(err: Any) -> str:
    out = "$"
    for part in err.absolute_path:
        out += "[" + str(part) + "]" if isinstance(part, int) else "." + str(part)
    return out


def _schema_issues(key: str, doc: Any, limit: int = 20) -> list[dict]:
    errs = sorted(_validator(key).iter_errors(doc), key=lambda e: (_epath(e), e.message))
    return [{"code": "schema_invalid", "path": _epath(e), "reason": str(e.message)[:400]} for e in errs[:limit]]


def _check_schema(key: str, doc: Any, what: str) -> None:
    issues = _schema_issues(key, doc)
    if issues:
        first = issues[0]
        _err("NF-ATB-001", what + "不符合 closed schema：" + first["path"] + " " + first["reason"], path=first["path"])


def _strict(data: bytes, code: str, what: str, path: str | None = None) -> Any:
    try:
        return loads_strict(data)
    except JsonParseError as exc:
        _err(code, what + "不是合法严格 JSON（禁浮点/重复键）：" + str(exc), path=path)
    return None  # pragma: no cover


def _rel_inside(root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def _read_arg_file(root: Path, raw: Any, what: str, *, must_be_inside: bool = False) -> tuple[Path, bytes]:
    if raw is None or not str(raw).strip():
        _err("NF-ATB-001", what + " 路径为空", path="$." + what)
    p = Path(str(raw)).expanduser()
    if not p.is_absolute():
        cand = root / p
        if cand.is_file():
            p = cand
    p = p.resolve()
    if not p.is_file():
        _err("NF-ATB-002", what + " 文件不存在或不是普通文件：" + str(p), path="$." + what)
    if must_be_inside and _rel_inside(root, p) is None:
        _err("NF-ATB-001", what + " 必须位于 --root 内（引用按 root 相对 POSIX 路径存储）：" + str(p), path="$." + what)
    try:
        return p, p.read_bytes()
    except OSError as exc:
        _err("NF-ATB-002", what + " 不可读：" + str(p) + ": " + str(exc), path="$." + what)
    raise AssertionError  # pragma: no cover


def _resolve_pointer(doc: Any, pointer: str) -> Any:
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        return None
    cur = doc
    for raw in pointer.split("/")[1:]:
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict) and token in cur:
            cur = cur[token]
        elif isinstance(cur, list) and token.isdigit() and int(token) < len(cur):
            cur = cur[int(token)]
        else:
            return None
    return cur


def _zero_summary() -> dict:
    return {"todo": 0, "ready": 0, "running": 0, "done": 0, "failed": 0, "blocked": 0}


def _summary(tasks: list[dict]) -> dict:
    out = _zero_summary()
    for t in tasks:
        st = t.get("status")
        if st in STATUSES:
            out[st] += 1
        if st == "todo" and t.get("blocked_by"):
            out["blocked"] += 1
    return out


# --------------------------------------------------------------------------- order / plan / derive

def _validate_order(doc: Any, what: str) -> dict:
    errs = sorted(_order_validator().iter_errors(doc), key=lambda e: (_epath(e), e.message))
    if errs:
        _err("NF-ATB-001", what + " 不符合 nf-production-order/1：" + _epath(errs[0]) + " " + str(errs[0].message)[:300], path=_epath(errs[0]))
    assert isinstance(doc, dict)
    inputs = doc.get("inputs")
    if not isinstance(inputs, list) or not inputs:
        _err("NF-ATB-001", what + " 没有任何输入槽位（inputs 为空）；无法派生 AI 任务", path="$.inputs")
    seen: set[str] = set()
    for i, inp in enumerate(inputs):
        sid = inp.get("slot") if isinstance(inp, dict) else None
        if not isinstance(sid, str) or not sid.strip():
            _err("NF-ATB-001", what + " 输入槽位缺 slot 名", path="$.inputs[" + str(i) + "].slot")
        if sid in seen:
            _err("NF-ATB-001", what + " 输入槽位重复：" + sid + "（每槽位必须唯一，拒绝重复派生）", path="$.inputs[" + str(i) + "].slot")
        seen.add(sid)
    return doc


def _task_id(order_id: str, order_digest: str, slot_id: str, pointer: str) -> str:
    seed = {"order_id": order_id, "order_digest": order_digest, "slot_id": slot_id, "pointer": pointer}
    return "att_" + digest(seed)[:16]


def _validate_plan(plan: Any, order: dict) -> None:
    _check_schema("plan", plan, "任务计划（nf-ai-task-plan/1）")
    slots = [inp["slot"] for inp in order["inputs"]]
    slot_set = set(slots)
    deps = plan.get("dependencies", {}) or {}
    for sid in sorted(deps):
        if sid not in slot_set:
            _err("NF-ATB-001", "plan.dependencies 引用了生产单不存在的槽位：" + str(sid), path="$.dependencies")
        seen: set[str] = set()
        for d in deps[sid]:
            if d not in slot_set:
                _err("NF-ATB-001", "槽位 " + sid + " 的 depends_on 引用了未知槽位：" + d, path="$.dependencies." + sid)
            if d == sid:
                _err("NF-ATB-001", "槽位 " + sid + " 不能依赖自身（self dependency）", path="$.dependencies." + sid)
            if d in seen:
                _err("NF-ATB-001", "槽位 " + sid + " 的 depends_on 重复：" + d, path="$.dependencies." + sid)
            seen.add(d)
    for field in ("instructions", "max_attempts"):
        for sid in sorted(plan.get(field, {}) or {}):
            if sid not in slot_set:
                _err("NF-ATB-001", "plan." + field + " 引用了生产单不存在的槽位：" + str(sid), path="$." + field)
    # cycle detection (DFS colours)
    colour: dict[str, int] = {s: 0 for s in slots}

    def visit(s: str, trail: list[str]) -> None:
        colour[s] = 1
        for d in deps.get(s, []) or []:
            if colour[d] == 1:
                _err("NF-ATB-001", "plan.dependencies 存在循环依赖：" + " -> ".join(trail + [d]), path="$.dependencies")
            if colour[d] == 0:
                visit(d, trail + [d])
        colour[s] = 2

    for s in slots:
        if colour[s] == 0:
            visit(s, [s])


def _build_tasks(order: dict, order_digest: str, plan: dict | None) -> list[dict]:
    slots = [inp["slot"] for inp in order["inputs"]]
    by_slot = {sid: _task_id(order["id"], order_digest, sid, "/inputs/" + str(i)) for i, sid in enumerate(slots)}
    deps_plan = (plan or {}).get("dependencies", {}) or {}
    instr = (plan or {}).get("instructions", {}) or {}
    maxes = (plan or {}).get("max_attempts", {}) or {}
    tasks: list[dict] = []
    for i, inp in enumerate(order["inputs"]):
        sid = inp["slot"]
        pointer = "/inputs/" + str(i)
        instruction = instr.get(sid) or ("为生产单 " + order["id"] + " 的槽位「" + sid + "」产出候选并提交候选区。")
        depends_on = [by_slot[d] for d in (deps_plan.get(sid, []) or [])]
        tasks.append({
            "id": by_slot[sid],
            "slot": {"slot_id": sid, "path": "", "pointer": pointer},
            "instruction": instruction,
            "depends_on": depends_on,
            "status": "ready" if not depends_on else "todo",
            "blocked_by": list(depends_on),
            "attempt": 0,
            "max_attempts": int(maxes.get(sid, DEFAULT_MAX_ATTEMPTS)),
            "result": None,
            "error": None,
        })
    return tasks


def _board_seed(order_ref: dict, plan_digest: str | None, tasks: list[dict]) -> dict:
    return {
        "order": order_ref,
        "plan_digest": plan_digest,
        "tasks": [
            {k: t[k] for k in ("id", "slot", "instruction", "depends_on", "max_attempts")}
            for t in tasks
        ],
    }


def _board_id(doc: dict) -> str:
    plan = doc.get("plan")
    plan_digest = plan.get("digest") if isinstance(plan, dict) else None
    return "atb_" + digest(_board_seed(doc["order"], plan_digest, doc["tasks"]))[:16]


def _append_history(history: list[dict], at: str, action: str, task_id: str | None, frm: str | None, to: str | None, attempt: int, detail: str | None = None) -> dict:
    if len(history) >= 2000:
        _err("NF-ATB-005", "history 已达 2000 条上限；拒绝继续追加（不丢旧历史）", path="$.history")
    entry = {"seq": len(history) + 1, "at": at, "action": action, "task_id": task_id, "from": frm, "to": to, "attempt": attempt, "detail": detail}
    history.append(entry)
    return entry


def _recompute(tasks: list[dict]) -> list[tuple[str, str, str]]:
    """依依赖重新计算 blocked_by 与 todo/ready；返回 (task_id, old, new) 变化列表（仅非终态/运行态任务）。"""
    by = {t["id"]: t for t in tasks}
    changes: list[tuple[str, str, str]] = []
    for t in tasks:
        if t["status"] in ("running", "done", "failed"):
            t["blocked_by"] = []
            continue
        unmet = [d for d in t["depends_on"] if by[d]["status"] != "done"]
        t["blocked_by"] = unmet
        target = "todo" if unmet else "ready"
        if t["status"] != target:
            changes.append((t["id"], t["status"], target))
            t["status"] = target
    return changes


def _seal(doc: dict) -> dict:
    doc["summary"] = _summary(doc["tasks"])
    doc["board_digest"] = digest({k: v for k, v in doc.items() if k != "board_digest"})
    issues = _schema_issues("board", doc)
    if issues:  # pragma: no cover - engine guard
        _err("NF-ATB-001", "board 自检 closed schema 失败：" + issues[0]["path"] + " " + issues[0]["reason"], path=issues[0]["path"])
    return doc


def derive(root: Path, order_arg: str, plan_arg: str | None = None, at: str | None = None) -> dict:
    root = Path(root).resolve()
    at_s = _at(at)
    order_path, raw = _read_arg_file(root, order_arg, "order", must_be_inside=True)
    order_rel = _rel_inside(root, order_path)
    assert order_rel is not None
    order = _strict(raw, "NF-ATB-001", "order ", "$.order")
    order = _validate_order(order, "order ")
    order_digest = sha256_hex(raw)
    plan: dict | None = None
    plan_rel: str | None = None
    plan_digest: str | None = None
    if plan_arg is not None:
        ppath, praw = _read_arg_file(root, plan_arg, "plan", must_be_inside=True)
        plan_rel = _rel_inside(root, ppath)
        plan = _strict(praw, "NF-ATB-001", "plan ", "$.plan")
        _validate_plan(plan, order)
        plan_digest = sha256_hex(praw)
    tasks = _build_tasks(order, order_digest, plan)
    for t in tasks:
        t["slot"]["path"] = order_rel
    order_ref = {"id": order["id"], "digest": order_digest, "path": order_rel}
    board_id = "atb_" + digest(_board_seed(order_ref, plan_digest, tasks))[:16]
    plan_ref = {"path": plan_rel, "digest": plan_digest} if plan is not None else None
    history: list[dict] = []
    for t in tasks:
        _append_history(history, at_s, "derive", t["id"], None, t["status"], t["attempt"], "order=" + order["id"] + " slot=" + t["slot"]["slot_id"])
    doc: dict = {
        "schema": BOARD_SCHEMA,
        "id": board_id,
        "order": order_ref,
        "plan": plan_ref,
        "created_at": at_s,
        "tasks": tasks,
        "summary": _zero_summary(),
        "history": history,
        "board_digest": "",
    }
    _seal(doc)
    target = root / BOARDS_DIR / (board_id + ".json")
    rel = BOARDS_DIR + "/" + board_id + ".json"
    if target.exists():
        try:
            existing = loads_strict(target.read_bytes())
        except (OSError, JsonParseError) as exc:
            _err("NF-ATB-003", "目标 board 文件存在但不可读/坏 JSON：" + rel + ": " + str(exc), path=rel)
        rep = _integrity(root, existing)
        if not rep["valid"]:
            _err("NF-ATB-003", "目标 board 已存在但完整性校验失败（tamper）：" + rel, path=rel, result=rep)
        if existing == doc:
            return {"schema": DERIVE_SCHEMA, "written": False, "already": True, "board_path": rel, "board_id": board_id, "board_digest": doc["board_digest"], "board": existing}
        _err("NF-ATB-005", "目标 board id 已存在不同内容（同 order/plan/at 才幂等）：" + rel + "；拒绝覆盖（零写）", path=rel)
    write_json_atomic(target, doc, canonical=True)
    try:
        back = loads_strict(target.read_bytes())
    except (OSError, JsonParseError) as exc:  # pragma: no cover
        _err("NF-ATB-003", "derive 写入后读回失败：" + str(exc), path=rel)
    if back != doc or target.read_bytes() != json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"):  # pragma: no cover
        _err("NF-ATB-003", "derive 写入后字节/digest 自检不符：" + rel, path=rel)
    return {"schema": DERIVE_SCHEMA, "written": True, "already": False, "board_path": rel, "board_id": board_id, "board_digest": doc["board_digest"], "board": doc}

# --------------------------------------------------------------------------- integrity / verify

def _finish_report(doc: Any, board_path: str, issues: list[dict], checks: dict, counts: dict) -> dict:
    hard = [i for i in issues if i["code"] not in STALE_CODES]
    stale_issues = [i for i in issues if i["code"] in STALE_CODES]
    state = "invalid" if hard else ("stale" if stale_issues else "valid")
    summary = _zero_summary()
    if isinstance(doc, dict) and isinstance(doc.get("summary"), dict):
        for k in summary:
            v = doc["summary"].get(k)
            if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                summary[k] = v
    rep: dict = {
        "schema": VERIFY_SCHEMA,
        "board_path": board_path,
        "board_id": doc.get("id") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else "",
        "board_digest": doc.get("board_digest") if isinstance(doc, dict) and isinstance(doc.get("board_digest"), str) else "",
        "state": state,
        "valid": state == "valid",
        "stale": state == "stale",
        "summary": summary,
        "counts": counts,
        "issues": issues,
        "checks": checks,
    }
    rep["verify_digest"] = digest(rep)
    return rep


def _integrity(root: Path, doc: Any, board_path: str = "") -> dict:
    """只读复算：closed schema / board_digest / id / task ids / deps / 状态 / summary / history / order+slot / 结果候选；返回 verify 报告（不抛）。"""
    root = Path(root)
    issues: list[dict] = []
    checks = {k: False for k in CHECK_KEYS}
    counts = {"tasks": 0, "history": 0, "candidates_checked": 0}
    if not isinstance(doc, dict):
        issues.append({"code": "schema_invalid", "path": "$", "reason": "board 不是 JSON 对象"})
        return _finish_report(doc, board_path, issues, checks, counts)
    schema_issues = _schema_issues("board", doc)
    checks["schema"] = not schema_issues
    if schema_issues:
        issues.extend(schema_issues)
        return _finish_report(doc, board_path, issues, checks, counts)
    tasks: list[dict] = doc["tasks"]
    history: list[dict] = doc["history"]
    counts["tasks"] = len(tasks)
    counts["history"] = len(history)

    # board_digest
    want: str | None = None
    try:
        want = digest({k: v for k, v in doc.items() if k != "board_digest"})
    except CanonicalError as exc:
        issues.append({"code": "board_not_canonical", "path": "$", "reason": "board 不可 canonical：" + str(exc)})
    checks["board_digest"] = want == doc["board_digest"]
    if not checks["board_digest"]:
        issues.append({"code": "board_digest_mismatch", "path": "$.board_digest", "reason": "board_digest 复算不符：board/tasks/summary/history 任一字段被改"})

    # board id
    want_id: str | None = None
    try:
        want_id = _board_id(doc)
    except CanonicalError as exc:
        issues.append({"code": "board_not_canonical", "path": "$", "reason": "board id seed 不可 canonical：" + str(exc)})
    checks["board_id"] = want_id == doc["id"]
    if not checks["board_id"]:
        issues.append({"code": "board_id_mismatch", "path": "$.id", "reason": "board id 与 order/plan/tasks 静态种子复算不符"})

    # task ids / slot links
    by: dict[str, dict] = {}
    ids_ok = True
    for i, t in enumerate(tasks):
        tid = t["id"]
        if tid in by:
            ids_ok = False
            issues.append({"code": "duplicate_task", "path": "$.tasks[" + str(i) + "].id", "reason": "任务 id 重复：" + tid})
        else:
            by[tid] = t
        expect_tid = _task_id(doc["order"]["id"], doc["order"]["digest"], t["slot"]["slot_id"], t["slot"]["pointer"])
        if tid != expect_tid:
            ids_ok = False
            issues.append({"code": "task_id_mismatch", "path": "$.tasks[" + str(i) + "].id", "reason": "任务 id 与 order/slot_id/pointer 复算不符"})
        if t["slot"]["path"] != doc["order"]["path"]:
            ids_ok = False
            issues.append({"code": "slot_path_mismatch", "path": "$.tasks[" + str(i) + "].slot.path", "reason": "任务 slot.path 必须等于生产单相对路径"})
    checks["task_ids"] = ids_ok

    # dependencies
    deps_ok = True
    for i, t in enumerate(tasks):
        for d in t["depends_on"]:
            if d == t["id"]:
                deps_ok = False
                issues.append({"code": "self_dependency", "path": "$.tasks[" + str(i) + "].depends_on", "reason": "任务不能依赖自身"})
            elif d not in by:
                deps_ok = False
                issues.append({"code": "unknown_dependency", "path": "$.tasks[" + str(i) + "].depends_on", "reason": "depends_on 指向不存在任务：" + d})
    colour: dict[str, int] = {}

    def _cycle(tid: str) -> bool:
        state = colour.get(tid, 0)
        if state == 1:
            return True
        if state == 2:
            return False
        colour[tid] = 1
        for d in by.get(tid, {}).get("depends_on", []):
            if d in by and _cycle(d):
                return True
        colour[tid] = 2
        return False

    if any(_cycle(tid) for tid in list(by)):
        deps_ok = False
        issues.append({"code": "dependency_cycle", "path": "$.tasks[].depends_on", "reason": "depends_on 存在循环依赖"})
    checks["dependencies"] = deps_ok

    # task states / blocked_by / summary / history
    states_ok = True
    for i, t in enumerate(tasks):
        st = t["status"]
        unmet = [d for d in t["depends_on"] if d not in by or by[d]["status"] != "done"]
        expect_block = unmet if st in ("todo", "ready") else []
        tp = "$.tasks[" + str(i) + "]"
        if t["blocked_by"] != expect_block:
            states_ok = False
            issues.append({"code": "blocked_by_mismatch", "path": tp + ".blocked_by", "reason": "blocked_by 与 depends_on 中未 done 的任务列表不一致"})
        if st == "todo" and not unmet:
            states_ok = False
            issues.append({"code": "task_state_mismatch", "path": tp + ".status", "reason": "todo 必须确有未完成依赖（无阻塞应为 ready）"})
        if st == "ready" and unmet:
            states_ok = False
            issues.append({"code": "task_state_mismatch", "path": tp + ".status", "reason": "ready 任务仍存在未完成依赖（应为 todo/blocked）"})
        if st in ("running", "done", "failed") and unmet:
            states_ok = False
            issues.append({"code": "dependency_not_done", "path": tp + ".status", "reason": st + " 任务的依赖必须全部 done"})
        if not (0 <= t["attempt"] < t["max_attempts"]):
            states_ok = False
            issues.append({"code": "attempt_out_of_range", "path": tp + ".attempt", "reason": "attempt 必须满足 0 <= attempt < max_attempts"})
        if st == "done":
            if t["result"] is None:
                states_ok = False
                issues.append({"code": "task_result_missing", "path": tp + ".result", "reason": "done 任务必须有 result"})
            if t["error"] is not None:
                states_ok = False
                issues.append({"code": "unexpected_error", "path": tp + ".error", "reason": "done 任务不能带 error"})
        elif st == "failed":
            if t["error"] is None:
                states_ok = False
                issues.append({"code": "task_error_missing", "path": tp + ".error", "reason": "failed 任务必须有 error.reason"})
            if t["result"] is not None:
                states_ok = False
                issues.append({"code": "unexpected_result", "path": tp + ".result", "reason": "failed 任务不能带 result"})
        else:
            if t["result"] is not None:
                states_ok = False
                issues.append({"code": "unexpected_result", "path": tp + ".result", "reason": "未完成（" + st + "）任务不能带 result"})
            if t["error"] is not None:
                states_ok = False
                issues.append({"code": "unexpected_error", "path": tp + ".error", "reason": "非 failed 任务不能带 error"})
    if doc["summary"] != _summary(tasks):
        issues.append({"code": "summary_mismatch", "path": "$.summary", "reason": "summary 与 tasks 实际状态计数不一致"})
    else:
        checks["summary"] = True
    checks["task_states"] = states_ok

    h_ok = True
    if not history:
        h_ok = False
        issues.append({"code": "history_empty", "path": "$.history", "reason": "history 不能为空（derive 至少记录每任务一条）"})
    last: dict[str, dict] = {}
    for i, e in enumerate(history):
        hp = "$.history[" + str(i) + "]"
        if e["seq"] != i + 1:
            h_ok = False
            issues.append({"code": "history_seq_mismatch", "path": hp + ".seq", "reason": "history.seq 必须从 1 连续递增"})
        tid = e["task_id"]
        if tid is not None:
            if tid not in by:
                h_ok = False
                issues.append({"code": "history_unknown_task", "path": hp + ".task_id", "reason": "history 指向不存在的任务：" + str(tid)})
            else:
                last[tid] = e
    for i, t in enumerate(tasks):
        e = last.get(t["id"])
        if e is None:
            h_ok = False
            issues.append({"code": "history_missing_task", "path": "$.history", "reason": "任务缺少 history 记录：" + t["id"]})
        elif e["to"] != t["status"] or e["attempt"] != t["attempt"]:
            h_ok = False
            issues.append({"code": "history_state_mismatch", "path": "$.tasks[" + str(i) + "]", "reason": "任务当前 status/attempt 与 history 末条不一致（history 与状态不符）"})
    checks["history"] = h_ok

    # order / slot stale
    order_ok = True
    rel = doc["order"]["path"]
    parts = rel.split("/")
    bad_rel = ("\\" in rel) or rel.startswith("/") or any(p in ("", ".", "..") for p in parts) or ":" in parts[0]
    order_doc: Any = None
    if bad_rel:
        order_ok = False
        issues.append({"code": "order_missing", "path": "$.order.path", "reason": "order.path 不是 --root 内相对 POSIX 路径：" + rel})
    else:
        op = root / rel
        raw: bytes | None = None
        if not op.is_file():
            order_ok = False
            issues.append({"code": "order_missing", "path": "$.order.path", "reason": "生产单文件已缺失：" + rel})
        else:
            try:
                raw = op.read_bytes()
            except OSError as exc:
                order_ok = False
                issues.append({"code": "order_missing", "path": "$.order.path", "reason": "生产单不可读：" + str(exc)})
        if raw is not None:
            if sha256_hex(raw) != doc["order"]["digest"]:
                order_ok = False
                issues.append({"code": "order_changed", "path": "$.order.digest", "reason": "生产单文件字节 sha256 与 board.order.digest 不符（order 已变 → stale）"})
            try:
                order_doc = loads_strict(raw)
            except JsonParseError as exc:
                order_doc = None
                order_ok = False
                issues.append({"code": "order_invalid", "path": "$.order.path", "reason": "生产单不是合法严格 JSON：" + str(exc)})
            if isinstance(order_doc, dict) or order_doc is not None:
                oerrs = sorted(_order_validator().iter_errors(order_doc), key=lambda e: (_epath(e), e.message))
                if oerrs:
                    order_ok = False
                    order_doc = None
                    issues.append({"code": "order_invalid", "path": "$.order.path", "reason": "生产单不符合 nf-production-order/1：" + _epath(oerrs[0]) + " " + str(oerrs[0].message)[:240]})
                elif order_doc.get("id") != doc["order"]["id"]:
                    order_ok = False
                    issues.append({"code": "order_id_mismatch", "path": "$.order.id", "reason": "生产单 id 与 board.order.id 不符"})
    if isinstance(order_doc, dict):
        for i, t in enumerate(tasks):
            obj = _resolve_pointer(order_doc, t["slot"]["pointer"])
            if not isinstance(obj, dict) or obj.get("slot") != t["slot"]["slot_id"]:
                order_ok = False
                issues.append({"code": "slot_mismatch", "path": "$.tasks[" + str(i) + "].slot.pointer", "reason": "slot.path+pointer 不再解析到真实输入槽位 " + t["slot"]["slot_id"]})
    checks["order"] = order_ok

    # done task results -> real V7-17 candidate store
    cand_ok = True
    checked = 0
    for i, t in enumerate(tasks):
        if t["status"] != "done":
            continue
        r = t["result"]
        if not isinstance(r, dict):
            continue
        checked += 1
        tp = "$.tasks[" + str(i) + "].result"
        sid = r["candidate_set_id"]
        expect_path = sc.SETS_DIR + "/" + sid + ".json"
        if r["candidate_path"] != expect_path:
            cand_ok = False
            issues.append({"code": "result_path_mismatch", "path": tp + ".candidate_path", "reason": "candidate_path 必须为 " + expect_path})
        sp = root / expect_path
        if not sp.is_file():
            cand_ok = False
            issues.append({"code": "candidate_set_missing", "path": tp + ".candidate_set_id", "reason": "结果候选集合文件缺失：" + expect_path})
            continue
        try:
            sd = loads_strict(sp.read_bytes())
        except (OSError, JsonParseError) as exc:
            cand_ok = False
            issues.append({"code": "candidate_set_invalid", "path": tp + ".candidate_set_id", "reason": "候选集合不可读/坏 JSON：" + str(exc)})
            continue
        try:
            srep = sc._integrity_report(root, sd)
        except Exception as exc:  # pragma: no cover - defensive
            srep = {"verified": False, "issues": [{"path": "$", "reason": str(exc)}]}
        if not srep.get("verified"):
            cand_ok = False
            slist = srep.get("issues") or []
            first = slist[0] if slist else {"path": "$", "reason": "integrity fail"}
            issues.append({"code": "candidate_set_invalid", "path": tp + ".candidate_set_id", "reason": "候选集合完整性失败：" + str(first.get("path")) + " " + str(first.get("reason"))})
        clist = sd.get("candidates") if isinstance(sd, dict) and isinstance(sd.get("candidates"), list) else []
        cand = next((c for c in clist if isinstance(c, dict) and c.get("id") == r["candidate_id"]), None)
        if cand is None:
            cand_ok = False
            issues.append({"code": "candidate_missing", "path": tp + ".candidate_id", "reason": "候选 " + r["candidate_id"] + " 已不在候选集合 " + sid + " 中"})
            continue
        try:
            cd: str | None = digest(cand)
        except CanonicalError:
            cd = None
        if cd != r["digest"]:
            cand_ok = False
            issues.append({"code": "candidate_changed", "path": tp + ".digest", "reason": "候选内容 canonical 摘要与 result.digest 不符（候选被改）"})
        src = cand.get("source") if isinstance(cand.get("source"), dict) else {}
        if src.get("kind") != "ai_task" or src.get("ref") != provenance(doc["id"], t["id"]):
            cand_ok = False
            issues.append({"code": "candidate_source_invalid", "path": tp + ".candidate_id", "reason": "候选 source 必须为 kind=ai_task 且 ref=" + provenance(doc["id"], t["id"])})
        sslot = sd.get("slot") if isinstance(sd, dict) and isinstance(sd.get("slot"), dict) else {}
        if sslot.get("slot_id") != t["slot"]["slot_id"] or sslot.get("path") != t["slot"]["path"]:
            cand_ok = False
            issues.append({"code": "candidate_slot_mismatch", "path": tp + ".candidate_id", "reason": "候选集合槽位 slot_id/path 与任务槽位不一致"})
        if "object_ref" in sslot:
            oref = sslot.get("object_ref") if isinstance(sslot.get("object_ref"), dict) else {}
            want_ref_id = doc["order"]["id"] + "#" + t["slot"]["pointer"]
            if oref.get("kind") != "production-order-input" or oref.get("id") != want_ref_id or oref.get("digest") != doc["order"]["digest"]:
                cand_ok = False
                issues.append({"code": "candidate_slot_mismatch", "path": tp + ".candidate_id", "reason": "候选集合 slot.object_ref 未指向本任务真实槽位对象 " + want_ref_id})
    counts["candidates_checked"] = checked
    checks["candidates"] = cand_ok
    return _finish_report(doc, board_path, issues, checks, counts)

# --------------------------------------------------------------------------- read ops / render

def _board_ref_path(root: Path, target: Any) -> Path:
    s = str(target).strip()
    if BOARD_RE.fullmatch(s):
        return root / BOARDS_DIR / (s + ".json")
    p = Path(s).expanduser()
    if not p.is_absolute():
        cand = root / s
        if cand.is_file():
            p = cand
    return p.resolve()


def _load_board(root: Path, target: Any) -> tuple[Path, Any, str]:
    p = _board_ref_path(root, target)
    if not p.is_file():
        _err("NF-ATB-002", "board 不存在或不是普通文件：" + str(p) + "（可用 nf ai-task-board list 查看已有 board）", path=str(target))
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-ATB-002", "board 不可读：" + str(p) + ": " + str(exc), path=str(target))
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-ATB-003", "board 不是合法严格 JSON（可能被改/坏文件）：" + str(exc), path=str(target))
    rel = _rel_inside(root, p) or str(p)
    return p, doc, rel


def _by_id(doc: dict) -> dict[str, dict]:
    return {t["id"]: t for t in doc["tasks"]}


def verify(root: Path, target: Any) -> dict:
    root = Path(root).resolve()
    _p, doc, rel = _load_board(root, target)
    return _integrity(root, doc, rel)


def _blocker_label(by: dict[str, dict], d: str) -> str:
    bt = by.get(d)
    if not isinstance(bt, dict):
        return str(d) + "(missing)"
    slot = bt.get("slot") if isinstance(bt.get("slot"), dict) else {}
    return str(slot.get("slot_id")) + "(" + str(bt.get("status")) + ")"


def render_show(show_doc: dict) -> str:
    s = show_doc.get("summary") or _zero_summary()
    lines = ["AI 任务计划板 " + str(show_doc.get("board_id") or "") + " · 状态 " + str(show_doc.get("state")),
             "汇总：todo=%d ready=%d running=%d done=%d failed=%d blocked=%d" % (s.get("todo", 0), s.get("ready", 0), s.get("running", 0), s.get("done", 0), s.get("failed", 0), s.get("blocked", 0))]
    tasks = show_doc.get("tasks") if isinstance(show_doc.get("tasks"), list) else []
    by = {t.get("id"): t for t in tasks if isinstance(t, dict)}
    if not tasks:
        lines.append("（无任务）")
    for t in tasks:
        if not isinstance(t, dict):
            continue
        slot = t.get("slot") if isinstance(t.get("slot"), dict) else {}
        st = t.get("status")
        tail = ""
        if st == "todo" and isinstance(t.get("blocked_by"), list) and t["blocked_by"]:
            tail = " 阻塞于 " + ", ".join(_blocker_label(by, str(d)) for d in t["blocked_by"])
        elif st == "done" and isinstance(t.get("result"), dict):
            tail = " 结果 candidate=" + str(t["result"].get("candidate_id")) + " set=" + str(t["result"].get("candidate_set_id"))
        elif st == "failed" and isinstance(t.get("error"), dict):
            tail = " 错误=" + str(t["error"].get("reason"))
        elif st == "running":
            tail = " 运行中"
        lines.append("- [%s] %s (%s) attempt %s/%s%s" % (st, slot.get("slot_id"), t.get("id"), t.get("attempt"), t.get("max_attempts"), tail))
    issues = show_doc.get("issues") or []
    if issues:
        lines.append("问题 %d 条：" % len(issues))
        for it in issues[:10]:
            lines.append("  - " + str(it.get("code")) + " @ " + str(it.get("path")) + " " + str(it.get("reason")))
    return chr(10).join(lines)


def show(root: Path, target: Any) -> dict:
    root = Path(root).resolve()
    _p, doc, rel = _load_board(root, target)
    rep = _integrity(root, doc, rel)
    order = doc.get("order") if isinstance(doc, dict) and isinstance(doc.get("order"), dict) else {}
    tasks = doc.get("tasks") if isinstance(doc, dict) and isinstance(doc.get("tasks"), list) else []
    out: dict = {
        "schema": SHOW_SCHEMA,
        "board_path": rel,
        "board_id": rep["board_id"],
        "board_digest": rep["board_digest"],
        "state": rep["state"],
        "valid": rep["valid"],
        "stale": rep["stale"],
        "order": order,
        "tasks": tasks,
        "summary": rep["summary"],
        "issues": rep["issues"],
    }
    out["human"] = render_show(out)
    out["show_digest"] = digest(out)
    return out


def render_blockers(payload: dict) -> str:
    s = payload.get("summary") or _zero_summary()
    lines = ["阻塞总览：" + str(payload.get("board_id") or "") + " · 状态 " + str(payload.get("state")),
             "blocked=%d / todo=%d / ready=%d / running=%d / done=%d / failed=%d" % (s.get("blocked", 0), s.get("todo", 0), s.get("ready", 0), s.get("running", 0), s.get("done", 0), s.get("failed", 0))]
    blocked = payload.get("blocked") or []
    if not blocked:
        lines.append("无阻塞任务。")
    for b in blocked:
        parts = [str(x.get("slot_id")) + "(" + str(x.get("task_id")) + " " + str(x.get("status")) + ")" for x in b.get("blocked_by") or []]
        lines.append("- " + str(b.get("slot_id")) + " (" + str(b.get("task_id")) + ") ← " + (", ".join(parts) if parts else "(阻塞原因缺失)"))
    return chr(10).join(lines)


def blockers(root: Path, target: Any) -> dict:
    root = Path(root).resolve()
    _p, doc, rel = _load_board(root, target)
    rep = _integrity(root, doc, rel)
    tasks = doc.get("tasks") if isinstance(doc, dict) and isinstance(doc.get("tasks"), list) else []
    by = {t.get("id"): t for t in tasks if isinstance(t, dict)}
    groups: dict[str, list[str]] = {k: [] for k in STATUSES}
    blocked: list[dict] = []
    for t in tasks:
        if not isinstance(t, dict):
            continue
        tid = t.get("id")
        st = t.get("status")
        if st in groups:
            groups[st].append(tid)
        if st == "todo":
            slot = t.get("slot") if isinstance(t.get("slot"), dict) else {}
            bb = []
            for d in t.get("blocked_by") or []:
                bt = by.get(d) if isinstance(by.get(d), dict) else {}
                bslot = bt.get("slot") if isinstance(bt.get("slot"), dict) else {}
                bb.append({"task_id": d, "slot_id": bslot.get("slot_id", ""), "status": bt.get("status", "todo")})
            blocked.append({"task_id": tid, "slot_id": slot.get("slot_id", ""), "blocked_by": bb})
    out: dict = {
        "schema": BLOCKERS_SCHEMA,
        "board_path": rel,
        "board_id": rep["board_id"],
        "state": rep["state"],
        "valid": rep["valid"],
        "stale": rep["stale"],
        "summary": rep["summary"],
        "blocked": blocked,
        "todo": groups["todo"],
        "ready": groups["ready"],
        "running": groups["running"],
        "done": groups["done"],
        "failed": groups["failed"],
        "issues": rep["issues"],
    }
    out["human"] = render_blockers(out)
    out["blockers_digest"] = digest(out)
    return out


def list_boards(root: Path) -> dict:
    root = Path(root).resolve()
    d = root / BOARDS_DIR
    files = sorted(d.glob("*.json")) if d.is_dir() else []
    entries: list[dict] = []
    for p in files:
        rel = _rel_inside(root, p) or str(p)
        try:
            doc = loads_strict(p.read_bytes())
        except (OSError, JsonParseError):
            entries.append({"board_id": p.stem, "board_path": rel, "order_id": None, "state": "invalid", "valid": False, "stale": False, "task_count": 0, "summary": _zero_summary(), "issues_count": 1})
            continue
        rep = _integrity(root, doc, rel)
        oid = None
        if isinstance(doc, dict) and isinstance(doc.get("order"), dict) and isinstance(doc["order"].get("id"), str):
            oid = doc["order"]["id"]
        entries.append({
            "board_id": rep["board_id"] or p.stem,
            "board_path": rel,
            "order_id": oid,
            "state": rep["state"],
            "valid": rep["valid"],
            "stale": rep["stale"],
            "task_count": rep["counts"]["tasks"],
            "summary": rep["summary"],
            "issues_count": len(rep["issues"]),
        })
    out: dict = {"schema": LIST_SCHEMA, "root": str(root), "count": len(entries), "boards": entries}
    out["list_digest"] = digest(out)
    return out

# --------------------------------------------------------------------------- mutations

def _mutation_context(root: Any, target: Any) -> tuple[Path, Path, str, dict, dict]:
    root = Path(root).resolve()
    p, doc, rel = _load_board(root, target)
    rep = _integrity(root, doc, rel)
    if not rep["valid"]:
        first = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "integrity fail"}
        if rep["state"] == "stale":
            _err("NF-ATB-004", "board 已 stale（order/slot 已变），拒绝写入：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), path=str(first.get("path")), result=rep)
        _err("NF-ATB-003", "board 完整性校验失败，拒绝写入：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), path=str(first.get("path")), result=rep)
    return root, p, rel, doc, rep


def _find_task(doc: dict, ref: Any) -> dict:
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-ATB-001", "缺任务引用（att_ id 或 slot_id）", path="$.task")
    ref = ref.strip()
    for t in doc["tasks"]:
        if t["id"] == ref:
            return t
    hits = [t for t in doc["tasks"] if t["slot"]["slot_id"] == ref]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        _err("NF-ATB-002", "任务不存在：" + repr(ref) + "（可用 nf ai-task-board show BOARD 查看 att_ id/slot_id）", path="$.tasks")
    _err("NF-ATB-001", "slot_id 对应多个任务，请改用 att_ id：" + repr(ref), path="$.tasks")
    raise AssertionError  # pragma: no cover


def _save_board(root: Path, p: Path, rel: str, doc: dict) -> None:
    try:
        write_json_atomic(p, doc, canonical=True)
        back = loads_strict(p.read_bytes())
    except (OSError, JsonParseError) as exc:
        _err("NF-ATB-003", "写回 board 后读回自检失败：" + str(exc), path=rel)
    if back != doc:  # pragma: no cover
        _err("NF-ATB-003", "写回 board 后 digest 自检不符：" + rel, path=rel)


def _op_result(action: str, rel: str, doc: dict, task: dict) -> dict:
    return {"schema": OPERATION_SCHEMA, "action": action, "written": True, "board_path": rel, "board_id": doc["id"], "board_digest": doc["board_digest"], "task": task, "board": doc}


def render_operation(res: dict) -> str:
    t = res["task"]
    s = res["board"].get("summary") or _zero_summary()
    tail = ""
    if isinstance(t.get("result"), dict):
        tail = " · candidate=" + str(t["result"].get("candidate_id")) + " set=" + str(t["result"].get("candidate_set_id"))
    elif isinstance(t.get("error"), dict):
        tail = " · error=" + str(t["error"].get("reason"))
    return ("已 " + res["action"] + "：" + t["slot"]["slot_id"] + " (" + t["id"] + ") → " + t["status"] + " · attempt " + str(t["attempt"]) + "/" + str(t["max_attempts"]) + tail
            + " · board " + res["board_id"] + " " + res["board_digest"][:16]
            + " · 汇总 todo=" + str(s["todo"]) + " ready=" + str(s["ready"]) + " running=" + str(s["running"]) + " done=" + str(s["done"]) + " failed=" + str(s["failed"]) + " blocked=" + str(s["blocked"]))


def _append_refresh(doc: dict, changes: list[tuple[str, str, str]], at_s: str) -> None:
    by = _by_id(doc)
    for tid, frm, to in changes:
        _append_history(doc["history"], at_s, "refresh", tid, frm, to, by[tid]["attempt"], None)


def start(root: Path, target: Any, task_ref: Any, at: str | None = None) -> dict:
    _root, p, rel, doc, rep = _mutation_context(root, target)
    at_s = _at(at)
    t = _find_task(doc, task_ref)
    if t["status"] != "ready":
        extra = (" blocked_by=" + ",".join(t["blocked_by"])) if t["blocked_by"] else ""
        _err("NF-ATB-005", "start 仅允许 status=ready 的任务：slot=" + t["slot"]["slot_id"] + " 当前 status=" + t["status"] + extra, path="$.tasks", result=rep)
    old = t["status"]
    t["status"] = "running"
    t["blocked_by"] = []
    _append_history(doc["history"], at_s, "start", t["id"], old, "running", t["attempt"], None)
    _append_refresh(doc, _recompute(doc["tasks"]), at_s)
    _seal(doc)
    _save_board(_root, p, rel, doc)
    return _op_result("start", rel, doc, t)


def complete(root: Path, target: Any, task_ref: Any, candidate_set: str, candidate_id: str, at: str | None = None) -> dict:
    _root, p, rel, doc, rep = _mutation_context(root, target)
    at_s = _at(at)
    t = _find_task(doc, task_ref)
    if t["status"] != "running":
        _err("NF-ATB-005", "complete 仅允许 status=running 的任务：slot=" + t["slot"]["slot_id"] + " 当前 status=" + t["status"], path="$.tasks", result=rep)
    if not isinstance(candidate_set, str) or not sc.ID_RE.fullmatch(candidate_set):
        _err("NF-ATB-001", "complete 需要合法候选集合 id（scs_<16hex>）：" + repr(candidate_set), path="$.candidate_set_id")
    if not isinstance(candidate_id, str) or not sc.CAND_RE.fullmatch(candidate_id):
        _err("NF-ATB-001", "complete 需要合法候选 id（sc_...）：" + repr(candidate_id), path="$.candidate_id")
    sp = _root / sc.SETS_DIR / (candidate_set + ".json")
    if not sp.is_file():
        _err("NF-ATB-003", "complete 拒绝：候选集合不存在于候选区 store：" + sc.SETS_DIR + "/" + candidate_set + ".json（先经 V7-17 slot-candidates create 入候选区）", path="$.candidate_set_id", result=rep)
    try:
        sd = loads_strict(sp.read_bytes())
    except (OSError, JsonParseError) as exc:
        _err("NF-ATB-003", "complete 拒绝：候选集合不是合法严格 JSON：" + str(exc), path="$.candidate_set_id", result=rep)
    srep = sc._integrity_report(_root, sd)
    if not srep.get("verified"):
        first = (srep.get("issues") or [{"path": "$", "reason": "integrity fail"}])[0]
        _err("NF-ATB-003", "complete 拒绝：候选集合完整性校验失败（tamper/无效）：" + str(first.get("path")) + " " + str(first.get("reason")), path="$.candidate_set_id", result=srep)
    clist = sd.get("candidates") if isinstance(sd, dict) and isinstance(sd.get("candidates"), list) else []
    cand = next((c for c in clist if isinstance(c, dict) and c.get("id") == candidate_id), None)
    if cand is None:
        _err("NF-ATB-003", "complete 拒绝：候选 " + candidate_id + " 不在候选集合 " + candidate_set + " 中（候选不存在）", path="$.candidate_id", result=rep)
    src = cand.get("source") if isinstance(cand.get("source"), dict) else {}
    if src.get("kind") != "ai_task" or src.get("ref") != provenance(doc["id"], t["id"]):
        _err("NF-ATB-003", "complete 拒绝：候选来源必须 kind=ai_task 且 ref=" + provenance(doc["id"], t["id"]) + "（实际 " + str(src.get("kind")) + ":" + str(src.get("ref")) + "）", path="$.candidate.source", result=rep)
    sslot = sd.get("slot") if isinstance(sd.get("slot"), dict) else {}
    if sslot.get("slot_id") != t["slot"]["slot_id"] or sslot.get("path") != t["slot"]["path"]:
        _err("NF-ATB-003", "complete 拒绝：候选集合槽位与任务槽位不匹配（集合 " + str(sslot.get("slot_id")) + "@" + str(sslot.get("path")) + "，任务 " + t["slot"]["slot_id"] + "@" + t["slot"]["path"] + "）", path="$.slot", result=rep)
    if "object_ref" in sslot:
        oref = sslot.get("object_ref") if isinstance(sslot.get("object_ref"), dict) else {}
        want_ref_id = doc["order"]["id"] + "#" + t["slot"]["pointer"]
        if oref.get("kind") != "production-order-input" or oref.get("id") != want_ref_id or oref.get("digest") != doc["order"]["digest"]:
            _err("NF-ATB-003", "complete 拒绝：候选集合 slot.object_ref 未指向本任务真实槽位对象 " + want_ref_id, path="$.slot.object_ref", result=rep)
    result = {"candidate_id": candidate_id, "candidate_set_id": candidate_set, "candidate_path": sc.SETS_DIR + "/" + candidate_set + ".json", "digest": digest(cand)}
    old = t["status"]
    t["status"] = "done"
    t["blocked_by"] = []
    t["result"] = result
    t["error"] = None
    _append_history(doc["history"], at_s, "complete", t["id"], old, "done", t["attempt"], candidate_set + "/" + candidate_id)
    _append_refresh(doc, _recompute(doc["tasks"]), at_s)
    _seal(doc)
    _save_board(_root, p, rel, doc)
    return _op_result("complete", rel, doc, t)


def fail(root: Path, target: Any, task_ref: Any, reason: Any, at: str | None = None) -> dict:
    _root, p, rel, doc, rep = _mutation_context(root, target)
    at_s = _at(at)
    t = _find_task(doc, task_ref)
    if not isinstance(reason, str) or not reason.strip():
        _err("NF-ATB-001", "fail 需要非空 --reason（失败原因会进 error.reason 与 history）", path="$.reason")
    reason_s = reason.strip()
    if len(reason_s) > 1000:
        _err("NF-ATB-001", "fail --reason 最长 1000 字符", path="$.reason")
    if t["status"] != "running":
        _err("NF-ATB-005", "fail 仅允许 status=running 的任务：slot=" + t["slot"]["slot_id"] + " 当前 status=" + t["status"], path="$.tasks", result=rep)
    old = t["status"]
    t["status"] = "failed"
    t["blocked_by"] = []
    t["result"] = None
    t["error"] = {"reason": reason_s, "at": at_s}
    _append_history(doc["history"], at_s, "fail", t["id"], old, "failed", t["attempt"], reason_s)
    _append_refresh(doc, _recompute(doc["tasks"]), at_s)
    _seal(doc)
    _save_board(_root, p, rel, doc)
    return _op_result("fail", rel, doc, t)


def retry(root: Path, target: Any, task_ref: Any, at: str | None = None, reason: str | None = None) -> dict:
    _root, p, rel, doc, rep = _mutation_context(root, target)
    at_s = _at(at)
    t = _find_task(doc, task_ref)
    if t["status"] != "failed":
        _err("NF-ATB-005", "retry 仅允许 status=failed 的任务：slot=" + t["slot"]["slot_id"] + " 当前 status=" + t["status"], path="$.tasks", result=rep)
    new_attempt = t["attempt"] + 1
    if new_attempt >= t["max_attempts"]:
        _err("NF-ATB-005", "retry 拒绝：重试次数已用尽（attempt " + str(t["attempt"]) + " → " + str(new_attempt) + "，max_attempts=" + str(t["max_attempts"]) + "）；不会自动重试，需人工处理", path="$.tasks", result=rep)
    reason_s: str | None = None
    if reason is not None:
        if not isinstance(reason, str) or len(reason.strip()) > 1000:
            _err("NF-ATB-001", "retry --reason 最长 1000 字符", path="$.reason")
        reason_s = reason.strip() or None
    by = _by_id(doc)
    unmet = [d for d in t["depends_on"] if by[d]["status"] != "done"]
    new_status = "todo" if unmet else "ready"
    old = t["status"]
    t["attempt"] = new_attempt
    t["blocked_by"] = unmet
    t["status"] = new_status
    t["result"] = None
    t["error"] = None
    _append_history(doc["history"], at_s, "retry", t["id"], old, new_status, new_attempt, reason_s)
    _append_refresh(doc, _recompute(doc["tasks"]), at_s)
    _seal(doc)
    _save_board(_root, p, rel, doc)
    return _op_result("retry", rel, doc, t)