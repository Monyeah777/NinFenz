"""V7-55 任务链（多步）· nf-action-chain/1 纯 Python 引擎。

一个任务 = 一条有序类型化步骤链（query|draft|edit|verify|custom）：
- create 声明步骤与初始输入，steps[0] ready、其余 pending，chain status=paused、cursor=0；
- step/resume 只执行 cursor 当前 ready 一步：内置确定性纯函数产出 output，记录 input/output/摘要/attempt/step+chain history，然后 cursor+1 并立刻暂停；下一步 input = 上一步 output；
- fail 仅当前 ready 步 -> failed+error{reason,at}，chain status=failed、cursor 不动；前序 done 步不动；
- rollback 仅当前 failed 步 -> 清 output/output_digest/error 恢复 ready（保留 input/input_digest/attempt 与全部 history），chain 回 paused；不可回退 done 步；
- 每次写入 canonical JSON（chain_digest 覆盖全文）落盘 <root>/action-chains/<acl_id>.json，新进程 resume 只从存储状态继续下一步，不重跑已完成前序；
- verify 只读复算 schema/chain_digest/chain_id/steps/history/state/连续输入链；tamper 检出；
- --expect-digest 为乐观并发前置条件：与当前 chain_digest 不符 -> stale（NF-ACL-004 exit3 零写）；
- 不调用 AI/LLM/provider/外部工具；未接 MCP/Studio。
"""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._lazy_jsonschema import Draft202012Validator

from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict
from .errors import AppError
from .io_utils import write_json_atomic
from .paths import schema_dir

CHAIN_SCHEMA = "nf-action-chain/1"
OPERATION_SCHEMA = "nf-action-chain-operation/1"
SHOW_SCHEMA = "nf-action-chain-show/1"
LIST_SCHEMA = "nf-action-chain-list/1"
VERIFY_SCHEMA = "nf-action-chain-verify/1"
CHAINS_DIR = "action-chains"

CHAIN_RE = re.compile(r"^acl_[0-9a-f]{16}$")
STEP_RE = re.compile(r"^acs_[0-9a-f]{16}$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
TYPES = ("query", "draft", "edit", "verify", "custom")
STEP_STATUSES = ("pending", "ready", "done", "failed")
CHAIN_STATUSES = ("paused", "completed", "failed")
ACTIONS = ("step", "fail", "rollback")
MAX_STEPS = 20
MAX_TITLE = 200
MAX_TASK_REF = 200
MAX_NAME = 120
MAX_REASON = 1000
MAX_AT = 64
MAX_HISTORY = 4000
STALE_CODES = {"expected_digest_mismatch"}
CHECK_KEYS = ("schema", "chain_digest", "chain_id", "steps", "history", "state", "expected_digest")

SCHEMA_FILES = {
    "chain": "nf-action-chain.schema.json",
    "operation": "nf-action-chain-operation.schema.json",
    "show": "nf-action-chain-show.schema.json",
    "list": "nf-action-chain-list.schema.json",
    "verify": "nf-action-chain-verify.schema.json",
}

_FIX = {
    "NF-ACL-001": "按 nf action-chain --help 与 app/schema/action_chain/ closed schema 修正输入：create 需非空 title(<=200)、1..20 个 --step TYPE:NAME（TYPE=query|draft|edit|verify|custom，name 非空<=120）、合法 JSON --input/--input-file（禁浮点）；fail 需非空 --reason(<=1000)；--at 非空<=64；--expect-digest 为 64 位小写 hex",
    "NF-ACL-002": "核对 --root 与引用：chain 为 action-chains/ 下 acl_ id 或真实 JSON 路径；step 为当前链内 acs_ id 或 seq；不存在/不可读/坏 JSON 不创建不编造",
    "NF-ACL-003": "不要手改 action-chains/*.json；用 nf action-chain verify CHAIN 看 issues[].code/path 定位；chain/step 摘要、状态、history、输入链被改都会失败；本工具不自动修复",
    "NF-ACL-004": "stale：调用方 --expect-digest 与当前存储 chain_digest 不一致（读到的是旧版本，链已被 step/fail/rollback 推进）；先重新 show 取最新 digest 再决定下一步；拒绝零写",
    "NF-ACL-005": "状态机拒绝：仅 paused 且当前 step ready 可 step/fail/resume；completed 后拒绝 step/resume/fail/rollback；failed 链需先 rollback 当前 failed 步才能 step/resume；--step 只能指 cursor 当前步（不可越步/不可重跑已完成前序）；rollback 仅当前 failed 步（不可回退 done 步）；零写",
}


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=fix or _FIX.get(code, "按 nf action-chain --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _at(at: Any) -> str:
    if at is None:
        return now_iso()
    if not isinstance(at, str) or not at.strip() or len(at.strip()) > MAX_AT:
        _err("NF-ACL-001", "--at 必须是非空字符串（<=" + str(MAX_AT) + "，如 2026-12-19T03:00:00Z）", path="$.at")
    return at.strip()


def _text(value: Any, what: str, *, max_len: int, path: str) -> str:
    if not isinstance(value, str):
        _err("NF-ACL-001", what + " 必须是非空字符串", path=path)
    s = value.strip()
    if not s:
        _err("NF-ACL-001", what + " 不能为空（拒绝空/纯空白）", path=path)
    if len(s) > max_len:
        _err("NF-ACL-001", what + " 过长（<=" + str(max_len) + " 字符，实际 " + str(len(s)) + "）", path=path)
    return s


def _task_ref(task_ref: Any) -> str | None:
    if task_ref is None:
        return None
    if not isinstance(task_ref, str):
        _err("NF-ACL-001", "--task-ref 必须是字符串", path="$.task_ref")
    s = task_ref.strip()
    if not s:
        return None
    if len(s) > MAX_TASK_REF:
        _err("NF-ACL-001", "--task-ref 过长（<=" + str(MAX_TASK_REF) + " 字符）", path="$.task_ref")
    return s


def _canon_value(value: Any, what: str, path: str) -> Any:
    try:
        canonical_bytes(value)
    except CanonicalError as exc:
        _err("NF-ACL-001", what + " 不是 canonical JSON 值（禁浮点/非字符串键/超深）：" + str(exc)[:200], path=path)
    return copy.deepcopy(value)


def _norm_expect(expect_digest: Any) -> str | None:
    if expect_digest is None:
        return None
    if not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest.strip()):
        _err("NF-ACL-001", "--expect-digest 必须是 64 位小写十六进制 sha256", path="$.expect_digest")
    return expect_digest.strip()


def parse_step_spec(spec: Any) -> tuple[str, str]:
    """解析 TYPE:NAME：只在第一个冒号处切分；type 必须在 TYPES；name 非空<=120。"""
    if not isinstance(spec, str) or ":" not in spec:
        _err("NF-ACL-001", "--step 必须形如 TYPE:NAME（TYPE=query|draft|edit|verify|custom），实际：" + repr(spec), path="$.steps")
    raw_type, raw_name = spec.split(":", 1)
    t = raw_type.strip()
    if t not in TYPES:
        _err("NF-ACL-001", "--step 的 TYPE 必须为 query|draft|edit|verify|custom，实际：" + repr(raw_type), path="$.steps")
    n = raw_name.strip()
    if not n:
        _err("NF-ACL-001", "--step 的 NAME 不能为空（TYPE:NAME）", path="$.steps")
    if len(n) > MAX_NAME:
        _err("NF-ACL-001", "--step 的 NAME 过长（<=" + str(MAX_NAME) + " 字符）", path="$.steps")
    return t, n


def _normalize_steps(steps: Any) -> list[tuple[str, str]]:
    if not isinstance(steps, (list, tuple)):
        _err("NF-ACL-001", "steps 必须是 1..20 个 TYPE:NAME 声明", path="$.steps")
    if len(steps) < 1:
        _err("NF-ACL-001", "任务链至少需要 1 个步骤（--step TYPE:NAME）", path="$.steps")
    if len(steps) > MAX_STEPS:
        _err("NF-ACL-001", "任务链至多 " + str(MAX_STEPS) + " 个步骤，实际 " + str(len(steps)), path="$.steps")
    out: list[tuple[str, str]] = []
    for s in steps:
        if isinstance(s, dict):
            t = s.get("type")
            n = s.get("name")
            if t not in TYPES:
                _err("NF-ACL-001", "step.type 必须为 query|draft|edit|verify|custom，实际：" + repr(t), path="$.steps")
            n2 = _text(n, "step.name", max_len=MAX_NAME, path="$.steps")
            out.append((t, n2))
        else:
            out.append(parse_step_spec(s))
    return out


def _schema_root() -> Path:
    return schema_dir() / "action_chain"


_VALIDATORS: dict[str, Draft202012Validator] = {}


def _validator(key: str) -> Draft202012Validator:
    if key not in _VALIDATORS:
        path = _schema_root() / SCHEMA_FILES[key]
        _VALIDATORS[key] = Draft202012Validator(json.loads(path.read_text(encoding="utf-8")))
    return _VALIDATORS[key]


def _epath(err: Any) -> str:
    out = "$"
    for part in err.absolute_path:
        out += "[" + str(part) + "]" if isinstance(part, int) else "." + str(part)
    return out


def _schema_issues(key: str, doc: Any, limit: int = 20) -> list[dict]:
    errs = sorted(_validator(key).iter_errors(doc), key=lambda e: (_epath(e), e.message))
    return [{"code": "schema_invalid", "path": _epath(e), "reason": str(e.message)[:400]} for e in errs[:limit]]


# --------------------------------------------------------------------------- deterministic builtins / ids

def execute_builtin(step_type: str, value: Any, *, root: Any = None) -> dict:
    """步骤真实/兼容执行：输入为 {"op": <allowlist 只读能力>, "input": {...}} 时调用 real_readonly_ops 真实引擎
    （schema-gen.validate / adapter.transform / adapter.validate-package / text.stats / json.canonicalize），
    输出带 mode=real_readonly_op/engine/input_digest/result_digest；写或未允许能力→NF-ACL-005 零写。
    其余普通输入保持旧版确定性直通 {"type": <type>, "result": <入参深拷贝>}（verify 额外 ok:true）以兼容既有链。"""
    if step_type not in TYPES:
        _err("NF-ACL-001", "未知步骤类型：" + repr(step_type), path="$.type")
    v = _canon_value(value, "step input", "$.input")
    if isinstance(v, dict) and set(v) == {"op", "input"}:
        from . import real_readonly_ops as _rro
        op = v["op"]
        try:
            res = _rro.run_readonly(op, v["input"], root=root)
        except _rro.OpRejected as exc:
            _err("NF-ACL-005", "步骤真实执行被拒（写/未允许只读能力）：" + str(exc), fix="仅允许 allowlist 只读能力：" + ",".join(_rro.ALLOWLIST), path="$.input.op")
        except _rro.OpInputError as exc:
            _err("NF-ACL-001", "真实只读能力入参/执行错误：" + str(exc), fix="按该能力输入结构调整；未写任何链文件", path="$.input")
        out = {"type": step_type, "mode": "real_readonly_op", "op": op, "engine": _rro.engine_for(op),
               "input_digest": digest(v["input"]), "result": res, "result_digest": digest(res),
               "ok": bool(res.get("valid")) if isinstance(res, dict) and "valid" in res else True}
        try:
            canonical_bytes(out)
        except CanonicalError as exc:
            _err("NF-ACL-001", "真实只读能力输出不可 canonical：" + str(exc)[:200], path="$.output")
        return out
    out = {"type": step_type, "result": v}
    if step_type == "verify":
        out["ok"] = True
    try:
        canonical_bytes(out)
    except CanonicalError as exc:  # pragma: no cover - defensive
        _err("NF-ACL-001", "内置执行函数输出不可 canonical：" + str(exc)[:200], path="$.output")
    return out


def chain_id_for(title: str, task_ref: str | None, steps: list[tuple[str, str]], initial_input: Any) -> str:
    seed = {
        "title": title,
        "task_ref": task_ref if task_ref is not None else None,
        "steps": [{"seq": i + 1, "type": t, "name": n} for i, (t, n) in enumerate(steps)],
        "input": initial_input,
    }
    return "acl_" + digest(seed)[:16]


def step_id_for(chain_id: str, seq: int, step_type: str, name: str) -> str:
    return "acs_" + digest({"chain_id": chain_id, "seq": seq, "type": step_type, "name": name})[:16]


def chain_id_from_doc(doc: dict) -> str | None:
    steps = doc.get("steps")
    if not isinstance(steps, list) or not steps:
        return None
    try:
        decl = [(s["type"], s["name"]) for s in steps]
        first_input = steps[0].get("input")
        return chain_id_for(doc["title"], doc.get("task_ref"), decl, first_input)
    except (KeyError, TypeError):
        return None


# --------------------------------------------------------------------------- storage / loading

def _chain_ref_path(root: Path, ref: Any) -> Path:
    s = str(ref or "").strip()
    if CHAIN_RE.fullmatch(s):
        return root / CHAINS_DIR / (s + ".json")
    p = Path(s).expanduser()
    if not p.is_absolute():
        cand = root / s
        if cand.is_file():
            p = cand
    return p.resolve()


def _rel_inside(root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def _load_chain(root: Path, target: Any) -> tuple[Path, Any, str]:
    p = _chain_ref_path(root, target)
    if not p.is_file():
        _err("NF-ACL-002", "任务链不存在或不是普通文件：" + str(p) + "（可用 nf action-chain list 查看已有链）", path=str(target))
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-ACL-002", "任务链不可读：" + str(p) + ": " + str(exc), path=str(target))
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-ACL-002", "任务链不是合法严格 JSON（可能被改/坏文件）：" + str(exc), path=str(target))
    rel = _rel_inside(root, p) or str(p)
    return p, doc, rel


def _save_checked(root: Path, path: Path, doc: dict, what: str) -> None:
    try:
        write_json_atomic(path, doc, canonical=True)
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-ACL-003", "写入 " + what + " 失败：" + str(exc), path=str(path))
    if raw != canonical_bytes(doc):  # pragma: no cover
        _err("NF-ACL-003", what + " 写入后字节/canonical 自检不符：" + str(path), path=str(path))


def _seal(doc: dict) -> dict:
    doc["chain_digest"] = digest({k: v for k, v in doc.items() if k != "chain_digest"})
    issues = _schema_issues("chain", doc)
    if issues:  # pragma: no cover - engine guard
        _err("NF-ACL-001", "chain 自检 closed schema 失败：" + issues[0]["path"] + " " + issues[0]["reason"], path=issues[0]["path"])
    return doc


# --------------------------------------------------------------------------- verify

def _zero_summary() -> dict:
    return {"steps": 0, "pending": 0, "ready": 0, "done": 0, "failed": 0}


def _summary_of(doc: Any) -> dict:
    s = _zero_summary()
    if isinstance(doc, dict) and isinstance(doc.get("steps"), list):
        for st in doc["steps"]:
            if not isinstance(st, dict):
                continue
            s["steps"] += 1
            status = st.get("status")
            if status in STEP_STATUSES:
                s[status] += 1
    return s


def _finish_report(doc: Any, chain_path: str, issues: list[dict], checks: dict, counts: dict, summary: dict) -> dict:
    hard = [i for i in issues if i["code"] not in STALE_CODES]
    stale = [i for i in issues if i["code"] in STALE_CODES]
    state = "invalid" if hard else ("stale" if stale else "valid")
    rep: dict = {
        "schema": VERIFY_SCHEMA,
        "chain_path": chain_path,
        "chain_id": doc.get("id") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else "",
        "chain_digest": doc.get("chain_digest") if isinstance(doc, dict) and isinstance(doc.get("chain_digest"), str) else "",
        "state": state,
        "valid": state == "valid",
        "stale": state == "stale",
        "summary": summary,
        "counts": counts,
        "checks": checks,
        "issues": issues,
    }
    rep["verify_digest"] = digest(rep)
    return rep


def _verify_chain(root: Path, doc: Any, chain_path: str, expect_digest: str | None = None) -> dict:
    """只读复算（不抛）：closed schema/digest/id/steps+连续输入链/history/state/expect。返回 nf-action-chain-verify/1。"""
    issues: list[dict] = []
    checks: dict[str, bool] = {k: False for k in CHECK_KEYS}
    checks["expected_digest"] = True
    counts = {"steps": 0, "history": 0, "step_history": 0}
    summary = _zero_summary()
    if not isinstance(doc, dict):
        issues.append({"code": "schema_invalid", "path": "$", "reason": "chain 不是 JSON 对象"})
        return _finish_report(doc, chain_path, issues, checks, counts, summary)
    summary = _summary_of(doc)
    schema_issues = _schema_issues("chain", doc)
    checks["schema"] = not schema_issues
    if schema_issues:
        issues.extend(schema_issues)
        return _finish_report(doc, chain_path, issues, checks, counts, summary)
    steps: list[dict] = doc["steps"]
    history: list[dict] = doc["history"]
    counts["steps"] = len(steps)
    counts["history"] = len(history)
    counts["step_history"] = sum(len(s["history"]) for s in steps)

    # chain_digest
    try:
        want = digest({k: v for k, v in doc.items() if k != "chain_digest"})
    except CanonicalError as exc:
        want = None
        issues.append({"code": "chain_not_canonical", "path": "$", "reason": "chain 不可 canonical：" + str(exc)})
    checks["chain_digest"] = want == doc["chain_digest"]
    if not checks["chain_digest"]:
        issues.append({"code": "chain_digest_mismatch", "path": "$.chain_digest", "reason": "chain_digest 复算不符：chain/steps/history 任一字段被改"})
    # chain id（确定性种子：title/task_ref/步骤声明/初始输入 steps[0].input）
    want_id = chain_id_from_doc(doc)
    checks["chain_id"] = want_id is not None and want_id == doc["id"]
    if not checks["chain_id"]:
        issues.append({"code": "chain_id_mismatch", "path": "$.id", "reason": "chain id 与 title/task_ref/步骤声明/初始输入 的确定性种子复算不符"})

    # steps
    steps_ok = True
    seen_ids: set[str] = set()
    for i, s in enumerate(steps):
        sp = "$.steps[" + str(i) + "]"
        if s["seq"] != i + 1:
            steps_ok = False
            issues.append({"code": "step_seq_mismatch", "path": sp + ".seq", "reason": "step.seq 必须从 1 连续递增，实际 " + str(s["seq"])})
        want_sid = step_id_for(doc["id"], s["seq"], s["type"], s["name"])
        if s["id"] != want_sid:
            steps_ok = False
            issues.append({"code": "step_id_mismatch", "path": sp + ".id", "reason": "step id 与 chain_id/seq/type/name 复算不符"})
        if s["id"] in seen_ids:
            steps_ok = False
            issues.append({"code": "step_id_duplicate", "path": sp + ".id", "reason": "step id 重复：" + s["id"]})
        seen_ids.add(s["id"])
        if "input" in s:
            try:
                in_ok = digest(s["input"]) == s.get("input_digest")
            except CanonicalError:
                in_ok = False
            if not in_ok:
                steps_ok = False
                issues.append({"code": "step_input_digest_mismatch", "path": sp + ".input_digest", "reason": "input_digest 复算不符（step.input 被改）"})
        if "output" in s:
            try:
                out_ok = digest(s["output"]) == s.get("output_digest")
            except CanonicalError:
                out_ok = False
            if not out_ok:
                steps_ok = False
                issues.append({"code": "step_output_digest_mismatch", "path": sp + ".output_digest", "reason": "output_digest 复算不符（step.output 被改）"})
        sh = s["history"]
        counter = 0
        for j, e in enumerate(sh):
            hp = sp + ".history[" + str(j) + "]"
            if e["seq"] != j + 1:
                steps_ok = False
                issues.append({"code": "step_history_seq_mismatch", "path": hp + ".seq", "reason": "step history.seq 必须从 1 连续递增"})
            if e["action"] in ("step", "fail"):
                counter += 1
            if e["attempt"] != counter:
                steps_ok = False
                issues.append({"code": "step_history_attempt_mismatch", "path": hp + ".attempt", "reason": "step history.attempt 必须等于该步累计 step/fail 次数"})
        if s["attempt"] != counter:
            steps_ok = False
            issues.append({"code": "step_attempt_mismatch", "path": sp + ".attempt", "reason": "step.attempt 必须等于 history 中 step/fail 事件数（实际 " + str(counter) + "）"})
        st = s["status"]
        last = sh[-1] if sh else None
        state_ok = True
        if st == "pending":
            if s["attempt"] != 0 or sh or "input" in s:
                state_ok = False
        elif st == "ready":
            if last is not None and not (last["action"] == "rollback" and last["to"] == "ready"):
                state_ok = False
            if last is None and s["attempt"] != 0:
                state_ok = False
        elif st == "done":
            if last is None or last["action"] != "step" or last["to"] != "done":
                state_ok = False
        elif st == "failed":
            if last is None or last["action"] != "fail" or last["to"] != "failed":
                state_ok = False
            elif s["error"]["reason"] != last["detail"] or s["error"]["at"] != last["at"]:
                state_ok = False
                steps_ok = False
                issues.append({"code": "step_error_mismatch", "path": sp + ".error", "reason": "error.reason/at 必须与末条 fail history 的 detail/at 一致"})
        if not state_ok:
            steps_ok = False
            issues.append({"code": "step_state_invalid", "path": sp, "reason": "step.status=" + str(st) + " 与 attempt/history/字段不一致"})
    # 连续输入链：后续步 input 必须等于前序 done 步的 output（深相等）
    for i in range(1, len(steps)):
        s = steps[i]
        prev = steps[i - 1]
        if "input" in s:
            if prev["status"] != "done" or "output" not in prev or s["input"] != prev["output"]:
                steps_ok = False
                issues.append({"code": "step_input_mismatch", "path": "$.steps[" + str(i) + "].input", "reason": "step.input 必须等于前序 done 步的 output（from prev output 派生）"})
    checks["steps"] = steps_ok

    # history（chain history = [create] + 按 seq 依次展开的每一步 history 投影）
    hist_ok = True
    if not history:
        hist_ok = False
        issues.append({"code": "history_missing", "path": "$.history", "reason": "chain history 至少应有 create 事件"})
    else:
        first = history[0]
        if not (first["action"] == "create" and first["step_id"] is None and first["step_seq"] is None and first["from"] is None
                and first["to"] == "paused" and first["attempt"] is None and first["detail"] is None and first["at"] == doc["created_at"]):
            hist_ok = False
            issues.append({"code": "history_mismatch", "path": "$.history[0]", "reason": "chain history[0] 必须是 create 事件（at=created_at，to=paused，step/attempt/detail 为 null）"})
        expected_events: list[dict] = []
        for s in steps:
            for e in s["history"]:
                expected_events.append({"at": e["at"], "action": e["action"], "step_id": s["id"], "step_seq": s["seq"], "from": e["from"], "to": e["to"], "attempt": e["attempt"], "detail": e["detail"]})
        actual_events = [{k: e[k] for k in ("at", "action", "step_id", "step_seq", "from", "to", "attempt", "detail")} for e in history[1:]]
        if actual_events != expected_events:
            hist_ok = False
            issues.append({"code": "history_mismatch", "path": "$.history", "reason": "chain history 必须等于 [create] + 各步 step.history 按 seq 顺序的精确投影（事件/时间/attempt/detail 任一被改即不符）"})
        for j, e in enumerate(history):
            if e["seq"] != j + 1:
                hist_ok = False
                issues.append({"code": "history_seq_mismatch", "path": "$.history[" + str(j) + "].seq", "reason": "chain history.seq 必须从 1 连续递增"})
        if history[-1]["at"] != doc["updated_at"]:
            hist_ok = False
            issues.append({"code": "updated_at_mismatch", "path": "$.updated_at", "reason": "updated_at 必须等于末条 history 事件的 at"})
    checks["history"] = hist_ok

    # state / cursor
    state_ok = True
    n = len(steps)
    cur = doc["cursor"]
    if cur < 0 or cur > n:
        state_ok = False
        issues.append({"code": "cursor_out_of_range", "path": "$.cursor", "reason": "cursor 必须在 0..steps 数量 之间"})
    else:
        for i in range(cur):
            if steps[i]["status"] != "done":
                state_ok = False
                issues.append({"code": "cursor_state_mismatch", "path": "$.steps[" + str(i) + "].status", "reason": "cursor 之前的步骤必须全部 done"})
                break
        if cur < n:
            if steps[cur]["status"] not in ("ready", "failed"):
                state_ok = False
                issues.append({"code": "cursor_state_mismatch", "path": "$.steps[" + str(cur) + "].status", "reason": "cursor 当前步必须为 ready（paused）或 failed（failed）"})
            for i in range(cur + 1, n):
                if steps[i]["status"] != "pending":
                    state_ok = False
                    issues.append({"code": "cursor_state_mismatch", "path": "$.steps[" + str(i) + "].status", "reason": "cursor 之后的步骤必须全部 pending"})
                    break
            if steps[cur]["status"] == "failed":
                want_status = "failed"
            elif steps[cur]["status"] == "ready":
                want_status = "paused"
            else:
                want_status = None
        else:
            want_status = "completed"
        if doc["status"] != want_status:
            state_ok = False
            issues.append({"code": "chain_status_mismatch", "path": "$.status", "reason": "chain.status 必须为 " + str(want_status) + "（由 cursor 与当前步状态决定），实际 " + str(doc["status"])})
    checks["state"] = state_ok

    # 乐观并发前置条件（stale）
    if expect_digest is not None:
        exp_ok = doc["chain_digest"] == expect_digest
        checks["expected_digest"] = exp_ok
        if not exp_ok:
            issues.append({"code": "expected_digest_mismatch", "path": "$.chain_digest", "reason": "调用方 --expect-digest 与当前存储 chain_digest 不一致（stale：读到的是旧版本，链已被推进）"})
    return _finish_report(doc, chain_path, issues, checks, counts, summary)


# --------------------------------------------------------------------------- history helpers

def _push_step_history(step: dict, at: str, action: str, frm: str, to: str, attempt: int, detail: str | None) -> dict:
    if len(step["history"]) >= MAX_HISTORY:
        _err("NF-ACL-005", "step history 已达 " + str(MAX_HISTORY) + " 条上限；拒绝继续追加（不丢旧历史）", path="$.history")
    entry = {"seq": len(step["history"]) + 1, "at": at, "action": action, "from": frm, "to": to, "attempt": attempt, "detail": detail}
    step["history"].append(entry)
    return entry


def _push_chain_history(doc: dict, at: str, action: str, step: dict | None, frm: str | None, to: str | None, attempt: int | None, detail: str | None) -> dict:
    if len(doc["history"]) >= MAX_HISTORY:
        _err("NF-ACL-005", "chain history 已达 " + str(MAX_HISTORY) + " 条上限；拒绝继续追加（不丢旧历史）", path="$.history")
    entry = {
        "seq": len(doc["history"]) + 1,
        "at": at,
        "action": action,
        "step_id": step["id"] if step is not None else None,
        "step_seq": step["seq"] if step is not None else None,
        "from": frm,
        "to": to,
        "attempt": attempt if step is not None else None,
        "detail": detail,
    }
    doc["history"].append(entry)
    return entry


# --------------------------------------------------------------------------- render

def _short(value: Any, limit: int = 320) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):  # pragma: no cover - defensive
        text = str(value)
    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text


def _next_summary(doc: dict) -> dict | None:
    cur = doc.get("cursor")
    steps = doc.get("steps")
    if not isinstance(cur, int) or not isinstance(steps, list) or cur < 0 or cur >= len(steps):
        return None
    st = steps[cur]
    if not isinstance(st, dict):
        return None
    return {"seq": st.get("seq"), "id": st.get("id"), "type": st.get("type"), "name": st.get("name"), "status": st.get("status")}


def _step_line(step: dict, *, full: bool = True) -> str:
    line = "  #" + str(step.get("seq")) + " [" + str(step.get("status")) + "] " + str(step.get("id")) + " (" + str(step.get("type")) + ") " + str(step.get("name")) + " · attempt=" + str(step.get("attempt"))
    if "input" in step:
        line += " · 输入=" + _short(step.get("input")) + " · in=" + str(step.get("input_digest", ""))[:16]
    if "output" in step:
        line += " · 输出=" + _short(step.get("output")) + " · out=" + str(step.get("output_digest", ""))[:16]
    if isinstance(step.get("error"), dict):
        line += " · 错误=" + str(step["error"].get("reason")) + " @" + str(step["error"].get("at"))
    if full and step.get("history"):
        line += " · history=" + str(len(step["history"])) + " 条"
    return line


def render_operation(res: dict) -> str:
    chain = res.get("chain") or {}
    s = _summary_of(chain)
    verb = "already（幂等未重写）" if res.get("already") else "已写入"
    lines = [
        "任务链 " + str(res.get("chain_id")) + " · " + str(res.get("action")) + " " + verb + " · " + str(res.get("chain_path")),
        "标题「" + str(chain.get("title")) + "」· 状态 " + str(chain.get("status")) + " · 进度 done=" + str(s["done"]) + "/" + str(s["steps"])
        + " · cursor=" + str(chain.get("cursor")) + " · digest=" + str(res.get("chain_digest", ""))[:16],
    ]
    step = res.get("step")
    if isinstance(step, dict):
        lines.append("本次步骤：" + _step_line(step))
    nxt = res.get("next")
    if isinstance(nxt, dict):
        lines.append("下一步：[" + str(nxt.get("status")) + "] #" + str(nxt.get("seq")) + " " + str(nxt.get("id")) + " (" + str(nxt.get("type")) + ") " + str(nxt.get("name")) + "（暂停中，逐步执行）")
    else:
        lines.append("下一步：无（全部步骤已完成）")
    if chain.get("status") == "failed":
        lines.append("当前步 failed：先 nf action-chain rollback 回退该失败步，再 step/resume 重试；前序 done 步不重跑")
    return chr(10).join(lines)


def render_show(show_doc: dict) -> str:
    chain = show_doc.get("chain") or {}
    s = show_doc.get("summary") or _zero_summary()
    lines = [
        "任务链 " + str(show_doc.get("chain_id") or "") + " · 状态 " + str(show_doc.get("state") or "") + " · 链状态 " + str(show_doc.get("status") or ""),
        "标题「" + str(show_doc.get("title") or "") + "」" + ((" · task_ref=" + str(show_doc.get("task_ref"))) if show_doc.get("task_ref") else "") + " · cursor=" + str(show_doc.get("cursor")),
        "进度 done=" + str(s.get("done", 0)) + "/" + str(s.get("steps", 0)) + " pending=" + str(s.get("pending", 0)) + " ready=" + str(s.get("ready", 0)) + " failed=" + str(s.get("failed", 0)) + " · digest=" + str(show_doc.get("chain_digest") or "")[:16],
    ]
    for step in show_doc.get("steps") or []:
        if isinstance(step, dict):
            lines.append(_step_line(step))
    nxt = show_doc.get("next")
    if isinstance(nxt, dict):
        lines.append("下一步：[" + str(nxt.get("status")) + "] #" + str(nxt.get("seq")) + " " + str(nxt.get("id")) + " (" + str(nxt.get("type")) + ") " + str(nxt.get("name")))
    else:
        lines.append("下一步：无（全部步骤已完成）")
    issues = show_doc.get("issues") or []
    if issues:
        lines.append("问题 " + str(len(issues)) + " 条：")
        for it in issues[:20]:
            lines.append("  - " + str(it.get("code")) + " @ " + str(it.get("path")) + " " + str(it.get("reason")))
    return chr(10).join(lines)


def render_list(res: dict) -> str:
    lines = ["任务链列表 · count=" + str(res.get("count", 0)) + " · root=" + str(res.get("root"))]
    for c in res.get("chains") or []:
        s = c.get("summary") or {}
        tail = (" · error=" + str(c.get("error"))) if c.get("error") else ""
        lines.append("- " + str(c.get("chain_id")) + " [" + str(c.get("state")) + "] 「" + str(c.get("title")) + "」 status=" + str(c.get("status"))
                     + " cursor=" + str(c.get("cursor")) + " done=" + str(s.get("done", 0)) + "/" + str(s.get("steps", 0)) + " failed=" + str(s.get("failed", 0)) + " issues=" + str(c.get("issues_count", 0)) + tail)
    if not res.get("chains"):
        lines.append("（空：尚无 action-chains/*.json）")
    return chr(10).join(lines)


def render_verify(res: dict) -> str:
    s = res.get("summary") or _zero_summary()
    lines = [
        "任务链 verify " + str(res.get("chain_path") or "") + " · state=" + str(res.get("state")) + " · valid=" + ("true" if res.get("valid") else "false"),
        "summary: steps=%d pending=%d ready=%d done=%d failed=%d" % (s.get("steps", 0), s.get("pending", 0), s.get("ready", 0), s.get("done", 0), s.get("failed", 0)),
        "checks: " + ", ".join(k + "=" + ("ok" if v else "fail") for k, v in (res.get("checks") or {}).items()),
        "counts: steps=%d history=%d step_history=%d" % (res.get("counts", {}).get("steps", 0), res.get("counts", {}).get("history", 0), res.get("counts", {}).get("step_history", 0)),
    ]
    issues = res.get("issues") or []
    if issues:
        lines.append("issues " + str(len(issues)) + " 条：")
        for it in issues[:30]:
            lines.append("  - " + str(it.get("code")) + " @ " + str(it.get("path")) + " " + str(it.get("reason")))
    else:
        lines.append("chain/steps/history/状态机/连续输入链全部一致。")
    return chr(10).join(lines)


# --------------------------------------------------------------------------- mutation context / op

def _mutation_context(root: Any, target: Any, expect_digest: str | None = None) -> tuple[Path, Path, str, dict, dict]:
    root = Path(root).resolve()
    p, doc, rel = _load_chain(root, target)
    rep = _verify_chain(root, doc, rel, expect_digest=expect_digest)
    if rep["state"] == "invalid":
        first = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "integrity fail"}
        _err("NF-ACL-003", "任务链完整性校验失败，拒绝写入：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:300], path=str(first.get("path")), result=rep)
    if rep["state"] == "stale":
        first = rep["issues"][0] if rep["issues"] else {"code": "expected_digest_mismatch", "path": "$.chain_digest", "reason": "stale"}
        _err("NF-ACL-004", "任务链已 stale（--expect-digest 与当前存储 chain_digest 不一致，读到的是旧版本），拒绝写入：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:300], path=str(first.get("path")), result=rep)
    return root, p, rel, doc, rep


def _op(action: str, written: bool, already: bool, doc: dict, rel: str, step: dict | None) -> dict:
    res: dict = {
        "schema": OPERATION_SCHEMA,
        "action": action,
        "written": written,
        "already": already,
        "chain_path": rel,
        "chain_id": doc["id"],
        "chain_digest": doc["chain_digest"],
        "chain": doc,
        "step": step,
        "next": _next_summary(doc),
        "human": "",
    }
    res["human"] = render_operation(res)
    return res


def _step_selector_index(doc: dict, selector: Any) -> int:
    """step 引用 = seq（整数或纯数字字符串）或 acs_ id；找不到 -> NF-ACL-002。"""
    steps = doc["steps"]
    if isinstance(selector, bool):
        _err("NF-ACL-001", "step 引用不能是 bool", path="$.step")
    if isinstance(selector, int):
        for i, st in enumerate(steps):
            if st["seq"] == selector:
                return i
        _err("NF-ACL-002", "step 不存在：seq=" + str(selector), path="$.step")
    if not isinstance(selector, str) or not selector.strip():
        _err("NF-ACL-002", "step 引用不存在：" + repr(selector), path="$.step")
    s = selector.strip()
    if s.isdigit():
        seq = int(s)
        for i, st in enumerate(steps):
            if st["seq"] == seq:
                return i
        _err("NF-ACL-002", "step 不存在：seq=" + s, path="$.step")
    for i, st in enumerate(steps):
        if st["id"] == s:
            return i
    _err("NF-ACL-002", "step 不存在：" + repr(selector) + "（用 nf action-chain show CHAIN 查看 acs_ id/seq）", path="$.step")
    raise AssertionError  # pragma: no cover


def _check_selector_current(doc: dict, selector: Any) -> int:
    cur = doc["cursor"]
    if selector is None:
        return cur
    idx = _step_selector_index(doc, selector)
    if idx != cur:
        cur_step = doc["steps"][cur] if cur < len(doc["steps"]) else None
        _err("NF-ACL-005", "只能操作 cursor 当前步：#" + str(cur_step["seq"] if cur_step else "?") + " " + str(cur_step["id"] if cur_step else "") + "；--step 指向了已完成前序/后续步骤（不可越步、不可重跑/回退已完成前序），拒绝零写", path="$.step")
    return cur


# --------------------------------------------------------------------------- create / step / fail / rollback / resume

def create(root: Path, title: Any, steps: Any, input_value: Any, *, task_ref: Any = None, at: str | None = None) -> dict:
    """创建任务链：steps[0] ready（input=initial input），其余 pending；返回 nf-action-chain-operation/1。"""
    root = Path(root).resolve()
    at_s = _at(at)
    title_c = _text(title, "title", max_len=MAX_TITLE, path="$.title")
    tref = _task_ref(task_ref)
    specs = _normalize_steps(steps)
    inp = _canon_value(input_value, "initial input", "$.input")
    cid = chain_id_for(title_c, tref, specs, inp)
    rel = CHAINS_DIR + "/" + cid + ".json"
    target = root / rel
    if target.is_file():
        _root, _p, rel2, doc, _rep = _mutation_context(root, cid)
        return _op("create", False, True, doc, rel2, None)
    steps_doc: list[dict] = []
    for i, (t, n) in enumerate(specs):
        st: dict = {"seq": i + 1, "id": step_id_for(cid, i + 1, t, n), "type": t, "name": n, "status": "pending", "attempt": 0, "history": []}
        if i == 0:
            st["status"] = "ready"
            st["input"] = copy.deepcopy(inp)
            st["input_digest"] = digest(inp)
        steps_doc.append(st)
    doc: dict = {
        "schema": CHAIN_SCHEMA,
        "id": cid,
        "title": title_c,
    }
    if tref is not None:
        doc["task_ref"] = tref
    doc.update({
        "status": "paused",
        "cursor": 0,
        "steps": steps_doc,
        "history": [],
        "created_at": at_s,
        "updated_at": at_s,
        "chain_digest": "",
    })
    _push_chain_history(doc, at_s, "create", None, None, "paused", None, None)
    _seal(doc)
    _save_checked(root, target, doc, "action chain")
    return _op("create", True, False, doc, rel, None)


def _advance(root: Any, target: Any, action: str, step_ref: Any, at: str | None, expect_digest: str | None) -> dict:
    exp = _norm_expect(expect_digest)
    root2, p, rel, doc, _rep = _mutation_context(root, target, exp)
    at_s = _at(at)
    if doc["status"] == "completed":
        _err("NF-ACL-005", "任务链已完成（completed），拒绝 " + action + "：全部步骤 done，无当前可执行步", path="$.status")
    if doc["status"] == "failed":
        cur_step = doc["steps"][doc["cursor"]]
        _err("NF-ACL-005", "当前步 #" + str(cur_step["seq"]) + " " + cur_step["id"] + " 处于 failed；先 rollback 回退该失败步恢复 ready，再 " + action + " 重试（不可跳过/推进 failed 步）", path="$.steps[" + str(doc["cursor"]) + "].status")
    cur = _check_selector_current(doc, step_ref)
    step = doc["steps"][cur]
    if step["status"] != "ready":  # pragma: no cover - verify guarantees
        _err("NF-ACL-005", "当前步不是 ready：" + str(step["status"]), path="$.steps[" + str(cur) + "].status")
    output = execute_builtin(step["type"], copy.deepcopy(step["input"]), root=root2)
    attempt = step["attempt"] + 1
    detail = "resume" if action == "resume" else None
    step["status"] = "done"
    step["output"] = output
    step["output_digest"] = digest(output)
    step["attempt"] = attempt
    _push_step_history(step, at_s, "step", "ready", "done", attempt, detail)
    _push_chain_history(doc, at_s, "step", step, "ready", "done", attempt, detail)
    doc["cursor"] = cur + 1
    doc["updated_at"] = at_s
    if doc["cursor"] < len(doc["steps"]):
        nxt = doc["steps"][doc["cursor"]]
        nxt["status"] = "ready"
        nxt["input"] = copy.deepcopy(output)
        nxt["input_digest"] = digest(output)
        doc["status"] = "paused"
    else:
        doc["status"] = "completed"
    _seal(doc)
    _save_checked(root2, p, doc, "action chain")
    return _op(action, True, False, doc, rel, step)


def step(root: Path, chain_ref: Any, *, step_ref: Any = None, at: str | None = None, expect_digest: str | None = None) -> dict:
    """只执行 cursor 当前 ready 一步并立刻暂停；记录 input/output/digest/attempt/history。"""
    return _advance(root, chain_ref, "step", step_ref, at, expect_digest)


def resume(root: Path, chain_ref: Any, *, step_ref: Any = None, at: str | None = None, expect_digest: str | None = None) -> dict:
    """断点续跑：从存储状态继续 cursor 当前步（只一步后暂停），不重跑已完成前序；completed/failed 拒绝。"""
    return _advance(root, chain_ref, "resume", step_ref, at, expect_digest)


def fail(root: Path, chain_ref: Any, *, reason: Any, step_ref: Any = None, at: str | None = None, expect_digest: str | None = None) -> dict:
    """仅当前 ready 步 -> failed + error{reason,at}；chain status=failed、cursor 不动、前序 done 步原样。"""
    exp = _norm_expect(expect_digest)
    root2, p, rel, doc, _rep = _mutation_context(root, chain_ref, exp)
    at_s = _at(at)
    reason_c = _text(reason, "--reason", max_len=MAX_REASON, path="$.reason")
    if doc["status"] == "completed":
        _err("NF-ACL-005", "任务链已完成（completed），无当前步可 fail", path="$.status")
    if doc["status"] == "failed":
        _err("NF-ACL-005", "当前步已 failed；请先 rollback 回退该失败步再重试，不可重复 fail 或推进", path="$.status")
    cur = _check_selector_current(doc, step_ref)
    step_d = doc["steps"][cur]
    if step_d["status"] != "ready":  # pragma: no cover - verify guarantees
        _err("NF-ACL-005", "只能 fail 当前 ready 步，当前 status=" + str(step_d["status"]), path="$.steps[" + str(cur) + "].status")
    attempt = step_d["attempt"] + 1
    step_d["status"] = "failed"
    step_d["error"] = {"reason": reason_c, "at": at_s}
    step_d["attempt"] = attempt
    _push_step_history(step_d, at_s, "fail", "ready", "failed", attempt, reason_c)
    _push_chain_history(doc, at_s, "fail", step_d, "ready", "failed", attempt, reason_c)
    doc["status"] = "failed"
    doc["updated_at"] = at_s
    _seal(doc)
    _save_checked(root2, p, doc, "action chain")
    return _op("fail", True, False, doc, rel, step_d)


def rollback(root: Path, chain_ref: Any, *, step_ref: Any = None, at: str | None = None, expect_digest: str | None = None) -> dict:
    """只回退当前 failed 步：清 output/output_digest/error 恢复 ready（保留 input/input_digest/attempt/history）；前序 done 步原样不动。"""
    exp = _norm_expect(expect_digest)
    root2, p, rel, doc, _rep = _mutation_context(root, chain_ref, exp)
    at_s = _at(at)
    if doc["status"] != "failed":
        _err("NF-ACL-005", "仅 failed 链的当前 failed 步可 rollback；当前 status=" + str(doc["status"]) + "（completed/paused 不可回退；已完成前序步永不回退）", path="$.status")
    cur = _check_selector_current(doc, step_ref)
    step_d = doc["steps"][cur]
    if step_d["status"] != "failed":  # pragma: no cover - verify guarantees
        _err("NF-ACL-005", "只能回退当前 failed 步，当前 status=" + str(step_d["status"]), path="$.steps[" + str(cur) + "].status")
    step_d.pop("output", None)
    step_d.pop("output_digest", None)
    step_d.pop("error", None)
    step_d["status"] = "ready"
    _push_step_history(step_d, at_s, "rollback", "failed", "ready", step_d["attempt"], None)
    _push_chain_history(doc, at_s, "rollback", step_d, "failed", "ready", step_d["attempt"], None)
    doc["status"] = "paused"
    doc["updated_at"] = at_s
    _seal(doc)
    _save_checked(root2, p, doc, "action chain")
    return _op("rollback", True, False, doc, rel, step_d)


# --------------------------------------------------------------------------- read ops: show / list / verify

def show(root: Path, target: Any) -> dict:
    root = Path(root).resolve()
    _p, doc, rel = _load_chain(root, target)
    rep = _verify_chain(root, doc, rel)
    valid = rep["valid"]
    steps = doc.get("steps") if valid and isinstance(doc.get("steps"), list) else (doc.get("steps") if isinstance(doc, dict) and isinstance(doc.get("steps"), list) else [])
    out: dict = {
        "schema": SHOW_SCHEMA,
        "chain_path": rel,
        "chain_id": rep["chain_id"],
        "chain_digest": rep["chain_digest"],
        "title": doc.get("title") if isinstance(doc, dict) and isinstance(doc.get("title"), str) else "",
        "task_ref": doc.get("task_ref") if isinstance(doc, dict) and isinstance(doc.get("task_ref"), str) else None,
        "state": rep["state"],
        "valid": valid,
        "status": doc.get("status") if isinstance(doc, dict) and isinstance(doc.get("status"), str) else "",
        "cursor": doc.get("cursor") if isinstance(doc, dict) and isinstance(doc.get("cursor"), int) and not isinstance(doc.get("cursor"), bool) else 0,
        "next": _next_summary(doc) if isinstance(doc, dict) else None,
        "steps": steps,
        "history": doc.get("history") if isinstance(doc, dict) and isinstance(doc.get("history"), list) else [],
        "summary": rep["summary"],
        "issues": rep["issues"],
        "chain": doc if isinstance(doc, dict) else {},
    }
    out["human"] = render_show(out)
    out["show_digest"] = digest(out)
    return out


def list_chains(root: Path) -> dict:
    root = Path(root).resolve()
    d = root / CHAINS_DIR
    files = sorted(d.glob("*.json")) if d.is_dir() else []
    entries: list[dict] = []
    for p in files:
        rel = _rel_inside(root, p) or str(p)
        try:
            raw = p.read_bytes()
            doc = loads_strict(raw)
        except (OSError, JsonParseError) as exc:
            entries.append({"chain_id": p.stem, "chain_path": rel, "title": "", "task_ref": None, "state": "invalid", "valid": False, "status": "", "cursor": 0,
                            "summary": _zero_summary(), "issues_count": 1, "error": str(exc)[:200]})
            continue
        rep = _verify_chain(root, doc, rel)
        entries.append({
            "chain_id": rep["chain_id"] or p.stem,
            "chain_path": rel,
            "title": doc.get("title") if isinstance(doc, dict) and isinstance(doc.get("title"), str) else "",
            "task_ref": doc.get("task_ref") if isinstance(doc, dict) and isinstance(doc.get("task_ref"), str) else None,
            "state": rep["state"],
            "valid": rep["valid"],
            "status": doc.get("status") if isinstance(doc, dict) and isinstance(doc.get("status"), str) else "",
            "cursor": doc.get("cursor") if isinstance(doc, dict) and isinstance(doc.get("cursor"), int) and not isinstance(doc.get("cursor"), bool) else 0,
            "summary": rep["summary"],
            "issues_count": len(rep["issues"]),
            "error": "",
        })
    out: dict = {"schema": LIST_SCHEMA, "root": str(root), "count": len(entries), "chains": entries}
    out["list_digest"] = digest(out)
    return out


def verify(root: Path, target: Any, *, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    exp = _norm_expect(expect_digest)
    _p, doc, rel = _load_chain(root, target)
    return _verify_chain(root, doc, rel, expect_digest=exp)

