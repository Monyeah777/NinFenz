"""V7-21 失败诊断（nf-failure-diagnosis/1）纯 Python 引擎。

事实边界（如实）：
- 真实失败来源 = V7-14 <root>/debug-sessions/<dbg_...>.json 中 status=failed 的步骤
  （原生失败：前置输入槽未绑定 → NF-DBG-007，step.inputs.missing 列出槽位）。
- nf-run/1 的状态枚举只有 pending/done/stopped/awaiting_gate/completed，没有 failed 步骤，
  因此本版本不把 run 当失败源；没有失败步骤的会话/已完成/未知源一律 NF-FD-002 拒绝。
- 诊断只读来源：只新写 <root>/failure-diagnoses/<fd_...>.json；不改 debug-sessions/、不执行 retry。
- 分类只依据记录里真实存在的 step.inputs.missing 与 error.code/message 字样；缺失证据 → unknown，
  不编造根因。invalid_schema/invalid_input 的 path/expected/actual 只从 error.message 原文正则摘取。
- source.digest = 来源会话文件 bytes 的 sha256；来源被改/缺失 → stale NF-FD-004；诊断自身被改
  （diagnosis_digest 不符或重签后与按来源重算不一致）→ tamper NF-FD-003；均零写、不自动修复。
- copy_text 与 JSON 同源：都由记录字段确定性渲染，show/verify 重算 parity。
"""
from __future__ import annotations

import copy
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import debug_session as dbg
from .canonical import JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .io_utils import write_bytes_atomic
from .paths import schema_dir

DIAG_SCHEMA = "nf-failure-diagnosis/1"
CREATE_SCHEMA = "nf-failure-diagnosis-create/1"
SHOW_SCHEMA = "nf-failure-diagnosis-show/1"
VERIFY_SCHEMA = "nf-failure-diagnosis-verify/1"
LIST_SCHEMA = "nf-failure-diagnosis-list/1"
DIAGNOSES_DIR = "failure-diagnoses"
SOURCE_KIND = "debug_session"
ID_RE = re.compile(r"^fd_[0-9a-f]{16}$")
CLASS_LABELS = {
    "missing_input": "缺失输入",
    "invalid_schema": "结构/schema 不符",
    "invalid_input": "输入/参数非法",
    "timeout": "超时",
    "unknown": "无法确证（unknown）",
}
TIMEOUT_TOKENS = ("timeout", "timed out", "timed_out", "deadline exceeded", "超时")
SCHEMA_TOKENS = ("schema", "结构不合法", "结构校验失败")
INVALID_TOKENS = ("invalid input", "invalid_input", "invalid", "不合法", "非法", "type error", "类型错误", "取值范围")
PATH_RE = re.compile(r"(\$[A-Za-z0-9_.\-\[\]]+)")
EXPECTED_RE = re.compile(r"(?:期望|expected)\s*[:=：]?\s*([^\s，,。;；）)（(]+)", re.IGNORECASE)
ACTUAL_RE = re.compile(r"(?:实际|actual)\s*[:=：]?\s*([^\s，,。;；）)（(]+)", re.IGNORECASE)

_FIX = {
    "NF-FD-001": "按 nf failure-diagnose --help 使用：diagnose --session <dbg_...> / show <fd_...> / list / verify <fd_...>（纯 Python CLI）",
    "NF-FD-002": "失败诊断只接受真实且含 status=failed 步骤的 nf-debug-session/1 会话（版本中 nf-run/1 无 failed 状态，未支持 run/gate 源）；非失败/坏源拒绝且零写",
    "NF-FD-003": "tamper：诊断记录 diagnosis_digest/结构不符，或重签后与按当前来源重算的结果不一致，或来源会话 debug_digest/结构无效；拒绝且零写、不自动修复",
    "NF-FD-004": "stale：来源 debug 会话文件 bytes 相对记录 source.digest 已变化/缺失，或其源计划已变化/缺失；诊断不自动重算，请对当前失败会话重新 diagnose（新 fd id）",
    "NF-FD-005": "目标不存在：诊断 id 非法或 <root>/failure-diagnoses/<fd_...>.json 不存在，或 --session 指定的调试会话不存在；检查 --root 与 nf failure-diagnose list",
    "NF-FD-006": "id 冲突：同一 fd id 的诊断文件已存在但内容不同；拒绝覆盖、零写",
}


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=fix or _FIX.get(code, "按 nf failure-diagnose --help 使用（未写任何文件）"), path=path, result=result)


@lru_cache(maxsize=8)
def _validator(name: str):
    from jsonschema import Draft202012Validator  # noqa: PLC0415

    p = schema_dir() / "failure-diagnosis" / (name + ".schema.json")
    return Draft202012Validator(json.loads(p.read_text(encoding="utf-8")))


def _ptr(parts: Any) -> str:
    out = "$"
    for part in parts:
        out += "[%d]" % part if isinstance(part, int) else "/" + str(part)
    return out


def schema_errors(name: str, doc: Any) -> list[dict]:
    out = []
    for err in _validator(name).iter_errors(doc):
        out.append({"path": _ptr(list(err.absolute_path)), "message": err.message})
    out.sort(key=lambda e: (e["path"], e["message"]))
    return out


def diagnoses_dir(root: Path | str) -> Path:
    return Path(root) / DIAGNOSES_DIR


def diagnosis_path(root: Path | str, fd_id: str) -> Path:
    return diagnoses_dir(root) / (fd_id + ".json")


def _source_rel(sid: str) -> str:
    return "debug-sessions/%s.json" % sid


def _js(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _inline(value: Any, limit: int = 160) -> str:
    text = _js(value)
    if len(text) <= limit:
        return text
    return text[:limit] + "…(+%d chars)" % (len(text) - limit)


def _extract(message: str, pattern: re.Pattern) -> str | None:
    m = pattern.search(message)
    if not m:
        return None
    value = m.group(1).strip()
    return value[:120] if value else None


def classify_failure(step: dict) -> dict:
    """纯函数：按失败步骤真实记录分类，返回 {class, basis, missing, expected, actual, path}。

    证据优先级：step.inputs.missing 非空 → missing_input；否则 error.code/message 字样：
    超时 → timeout；schema/结构 → invalid_schema；非法/invalid → invalid_input；都没有 → unknown。
    path/expected/actual 仅在 invalid_* 时从 error.message 原文正则摘取（摘不到为 None，不猜）。
    """
    err = step.get("error") if isinstance(step.get("error"), dict) else {}
    code = str(err.get("code") or "")
    msg = str(err.get("message") or "")
    inputs = step.get("inputs") if isinstance(step.get("inputs"), dict) else {}
    raw_missing = inputs.get("missing")
    missing = [m for m in raw_missing if isinstance(m, str)] if isinstance(raw_missing, list) else []
    low = (code + " " + msg).lower()
    if missing:
        return {
            "class": "missing_input", "missing": missing,
            "basis": "error.code=%s 且 step.inputs.missing=%s（失败时这些输入槽 bound=false/不可解析）" % (code, _js(missing)),
            "expected": "bound:" + ",".join(missing), "actual": "unbound:" + ",".join(missing), "path": None,
        }
    timeout_hit = [t for t in TIMEOUT_TOKENS if t in low]
    if timeout_hit:
        return {
            "class": "timeout", "missing": [],
            "basis": "step.inputs.missing 为空；error.code=%s 的 message 含超时特征 %s" % (code, _js(timeout_hit)),
            "expected": None, "actual": None, "path": None,
        }
    schema_hit = [t for t in SCHEMA_TOKENS if t in low]
    if schema_hit:
        return {
            "class": "invalid_schema", "missing": [],
            "basis": "step.inputs.missing 为空；error.code=%s 的 message 含结构/schema 特征 %s" % (code, _js(schema_hit)),
            "expected": _extract(msg, EXPECTED_RE), "actual": _extract(msg, ACTUAL_RE), "path": _extract(msg, PATH_RE),
        }
    invalid_hit = [t for t in INVALID_TOKENS if t in low]
    if invalid_hit:
        return {
            "class": "invalid_input", "missing": [],
            "basis": "step.inputs.missing 为空；error.code=%s 的 message 含非法输入特征 %s" % (code, _js(invalid_hit)),
            "expected": _extract(msg, EXPECTED_RE), "actual": _extract(msg, ACTUAL_RE), "path": _extract(msg, PATH_RE),
        }
    return {
        "class": "unknown", "missing": [],
        "basis": "step.inputs.missing 为空，error.code=%s 的 message 无超时/schema/非法等可确证特征 → 不能确证根因，class=unknown（不编造）" % code,
        "expected": None, "actual": None, "path": None,
    }


def _failed_step(doc: dict) -> tuple[dict, int]:
    steps = doc.get("steps")
    if not isinstance(steps, list) or not steps:
        _err("NF-FD-002", "调试会话没有 steps，不能诊断", path="$.steps")
    failed = [(i, s) for i, s in enumerate(steps) if isinstance(s, dict) and s.get("status") == "failed"]
    if not failed:
        _err("NF-FD-002", "调试会话 %s 没有 status=failed 的步骤（status=%s，非失败源不诊断）" % (doc.get("id"), doc.get("status")),
             path="$.steps")
    cur = doc.get("cursor")
    chosen = next(((i, s) for i, s in failed if i == cur), failed[-1])
    idx, step = chosen
    if not isinstance(step.get("error"), dict) or not step["error"].get("code") or not step["error"].get("message"):
        _err("NF-FD-002", "failed 步骤 %s 缺 error{code,message} 记录，按坏源拒绝诊断" % step.get("step_id"), path="$.steps[%d].error" % idx)
    if not isinstance(step.get("inputs"), dict):
        _err("NF-FD-002", "failed 步骤 %s 缺当时输入快照 step.inputs（object），无法给出当时输入/参数" % step.get("step_id"), path="$.steps[%d].inputs" % idx)
    if not isinstance(step.get("params"), dict):
        _err("NF-FD-002", "failed 步骤 %s 缺 params 快照" % step.get("step_id"), path="$.steps[%d].params" % idx)
    return step, idx


def _retry_possible(doc: dict, step: dict, idx: int) -> bool:
    statuses = doc.get("status")
    cursor = doc.get("cursor")
    step_status = step.get("status")
    if statuses != "active" or cursor != idx or step_status != "failed":
        return False
    steps = doc.get("steps") or []
    if idx < 0 or idx >= len(steps) or steps[idx] is not step:
        return False
    return True


def _build_retry(doc: dict, step: dict, fail: dict, retry_possible: bool) -> dict:
    sid = doc["id"]
    idx = step["index"]
    cls = fail["class"]
    code = step["error"]["code"]
    state_note = "当前会话 status=%s、cursor=%s；失败步骤 index=%d status=%s" % (doc["status"], doc["cursor"], idx, step["status"])
    command = "nf debug-session step %s --confirm" % sid
    if cls in ("missing_input", "invalid_schema", "invalid_input"):
        return {
            "available": False, "command": None,
            "reason": "失败由%s（%s）确定性导致：未按建议修正前直接重试会再次失败。%s。" % (CLASS_LABELS[cls], code, state_note),
        }
    if retry_possible:
        if cls == "timeout":
            reason = "记录明确显示超时；%s，仍指向失败步骤，可 step 重试（attempt 将 +1；不保证成功；未自动执行、不改源）。" % state_note
        else:
            reason = "根因无法确证（unknown）；%s，仍指向失败步骤。重试仅为候选动作，不保证成功；attempt 将 +1，旧 attempt 保留在 history（未自动执行）。" % state_note
        return {"available": True, "command": command, "reason": reason}
    return {
        "available": False, "command": None,
        "reason": "%s，不再指向失败步骤（debug_session 仅在 cursor 指向 pending/failed 时允许 step），不能直接重试；%s。" % (
            state_note, "记录显示超时" if cls == "timeout" else "根因无法确证（unknown）"),
    }


def _edit_available(doc: dict) -> tuple[bool, str]:
    if doc.get("status") == "aborted":
        return False, "；当前会话 status=aborted，debug_session 不允许 edit/step，以下为只读建议"
    return True, ""


def _fix_command(sid: str, step_id: str, path: str | None) -> str:
    low = (path or "").lower()
    if "slot" in low or "inputs" in low:
        return "nf debug-session edit %s --at %s --slot <SLT 槽位>=<JSON 值> --confirm" % (sid, step_id)
    return "nf debug-session edit %s --at %s --params '<修正后的 JSON 参数>' --confirm" % (sid, step_id)


def _build_suggestions(doc: dict, step: dict, fail: dict, retry: dict) -> list[dict]:
    sid = doc["id"]
    step_id = step["step_id"]
    cls = fail["class"]
    code = step["error"]["code"]
    editable, edit_note = _edit_available(doc)
    out: list[dict] = []

    def add(kind: str, title: str, description: str, command: str | None, available: bool, why: str | None) -> None:
        out.append({"id": "s%d" % (len(out) + 1), "kind": kind, "title": title, "description": description,
                    "command": command, "available": bool(available), "why": why})

    if cls == "missing_input":
        resolved = step["inputs"].get("resolved") if isinstance(step["inputs"].get("resolved"), dict) else {}
        for slot in fail["missing"]:
            cell = resolved.get(slot) if isinstance(resolved.get(slot), dict) else {}
            add(
                "provide_slot",
                "补绑输入槽 %s" % slot,
                "失败时 step.inputs.missing 列出 %s；当时槽位 bound=%s、source=%s、value_digest=%s。用 edit 把真实值绑定到 %s 后重走步骤 %s（重置该步及下游；旧 attempt 保留在 history）。" % (
                    slot, str(cell.get("bound")).lower() if "bound" in cell else "（无 cell）", cell.get("source") or "（无）",
                    cell.get("value_digest") or "-", slot, step_id),
                "nf debug-session edit %s --at %s --slot %s=<JSON 值> --confirm" % (sid, step_id, slot),
                editable,
                "命令里的 <JSON 值> 需换为你提供的真实输入（本诊断不编造值）" + edit_note,
            )
    elif cls in ("invalid_schema", "invalid_input"):
        path = fail.get("path")
        title = ("按 schema 期望修正 %s" if cls == "invalid_schema" else "修正非法输入/参数 %s") % (path or "（记录未指明字段）")
        desc = "失败记录 %s 指出字段 %s：期望 %s，实际 %s。按期望修正后用 edit 重走该步；本诊断不自动修改会话。" % (
            code, path or "（记录未指明）", fail.get("expected") or "（记录未给）", fail.get("actual") or "（记录未给）")
        if path:
            add("fix_schema" if cls == "invalid_schema" else "fix_input", title, desc,
                _fix_command(sid, step_id, path), editable,
                "命令里的 <...> 占位需你填入确认后的合法值；path/期望/实际摘自 error.message" + edit_note)
        else:
            add("fix_schema" if cls == "invalid_schema" else "fix_input", title, desc, None, False,
                "记录未给出可定位的字段路径，无法安全生成精确 edit 命令；先查看原始记录再人工修正" + edit_note)
    elif cls == "timeout":
        add("retry", "重试失败步骤（超时；候选动作）",
            "失败记录 %s 的 message 含超时特征。重试只会让该步 attempt+1，旧 attempt 的失败记录保留在 history；不自动执行、不改源。" % code,
            retry["command"], retry["available"], retry["reason"])
        add("reduce_scope", "缩小输入/参数范围后重走",
            "若超时与输入过大或参数耗时相关，可先查看当时输入/参数，再用 edit 缩小范围后重走（edit 会重置该步及下游并立即尝试一次）。记录未说明超时阈值或具体字段，是否相关不能确证。",
            "nf debug-session edit %s --at %s --params '<缩小后的 JSON 参数>' --confirm" % (sid, step_id),
            editable, "记录未说明超时阈值/字段，是否与输入规模相关不能确证；缩小哪些输入/参数需你决定（本诊断不编造参数）" + edit_note)
    else:  # unknown
        add("inspect", "查看原始失败记录（只读）",
            "记录里的 error.code/message 没有缺失列表、超时、schema 或非法输入等可确证特征，因此 class=unknown；不编造根因。先只读查看原始错误、当时输入/参数与 history 再决定下一步。",
            "nf --json debug-session show %s" % sid, True, None)
        add("retry", "重试失败步骤（根因未知；候选动作）",
            "原因不明时可按原输入重试一次；attempt 会 +1，旧 attempt 的失败记录保留在 history；不自动执行、不改源。",
            retry["command"], retry["available"], retry["reason"])

    if not any(s["kind"] == "inspect" for s in out):
        add("inspect", "查看原始失败会话（只读）",
            "只读查看 debug_session 的原始 error、当时 inputs/params/槽位值与 history；不修改任何文件、不执行重试。",
            "nf --json debug-session show %s" % sid, True, None)
    return out


def _object_refs(doc: dict, step: dict, idx: int, fail: dict) -> list[dict]:
    sid = doc["id"]
    rel = _source_rel(sid)
    base = "debug_session:%s#" % sid
    step_id = step["step_id"]

    def ref(label: str, pointer: str) -> dict:
        return {"label": label, "ref": base + pointer, "path": rel, "pointer": pointer}

    refs = [
        ref("调试会话 %s" % sid, ""),
        ref("失败步骤 %s（index=%d）" % (step_id, idx), "/steps/%d" % idx),
        ref("错误记录 %s/%s" % (step_id, step["error"]["code"]), "/steps/%d/error" % idx),
        ref("当时输入快照 %s.inputs" % step_id, "/steps/%d/inputs" % idx),
        ref("当时参数 %s.params" % step_id, "/steps/%d/params" % idx),
        ref("当时槽位快照 slot_values", "/slot_values"),
    ]
    for slot in fail["missing"]:
        refs.append(ref("缺失槽位 %s" % slot, "/slot_values/%s" % slot.replace("~", "~0").replace("/", "~1")))
    hist = doc.get("history") if isinstance(doc.get("history"), list) else []
    for i in range(len(hist) - 1, -1, -1):
        h = hist[i]
        if isinstance(h, dict) and h.get("step_index") == idx and h.get("to_status") == "failed":
            refs.append(ref("失败历史事件 seq=%s" % h.get("seq"), "/history/%d" % i))
            break
    return refs


def _context(doc: dict, step: dict, fail: dict) -> dict:
    slots = {}
    for name in sorted((doc.get("slot_values") or {}).keys()):
        cell = doc["slot_values"][name]
        if not isinstance(cell, dict):
            continue
        slots[name] = {
            "bound": bool(cell.get("bound")), "value": copy.deepcopy(cell.get("value")),
            "source": cell.get("source"), "from_step": cell.get("from_step"), "from_output": cell.get("from_output"),
            "value_digest": cell.get("value_digest"),
        }
    return {
        "inputs": copy.deepcopy(step["inputs"]),
        "params": copy.deepcopy(step["params"]),
        "slots": slots,
        "missing_slots": list(fail["missing"]),
        "inputs_digest": step["inputs_digest"],
        "params_digest": digest(step["params"]),
        "slots_digest": digest(doc["slot_values"]),
    }


def render_copy_text(rec: dict) -> str:
    """由诊断记录字段确定性渲染可复制人读文本（不读 root/绝对路径/时间；与 JSON 同源）。"""
    src = rec["source"]
    st = rec["failed_step"]
    f = rec["failure"]
    ctx = rec["context"]
    lines: list[str] = []
    lines.append("【失败诊断】%s · %s" % (rec["id"], DIAG_SCHEMA))
    lines.append("来源: debug_session %s · %s · revision=%d · 文件sha256=%s · 会话debug_digest=%s" % (
        src["id"], src["path"], src["revision"], src["digest"], src["session_digest"]))
    lines.append("失败步骤: %s（index=%d，第 %d 步）· %s · attempt=%d" % (
        st["id"], st["index"], st["index"] + 1, st["name"], st["attempt"]))
    lines.append("错因: [%s] %s · %s" % (f["class"], f["code"], f["message"]))
    lines.append("分类依据: %s" % f["class_basis"])
    lines.append("缺失: %s" % (", ".join(f["missing"]) if f["missing"] else "无"))
    lines.append("字段: %s · 期望: %s · 实际: %s" % (f["path"] or "-", f["expected"] or "-", f["actual"] or "-"))
    lines.append("原记录修复提示: %s" % f["fix"])
    ins = ctx["inputs"] if isinstance(ctx.get("inputs"), dict) else {}
    lines.append("当时输入快照（inputs_digest=%s）:" % ctx["inputs_digest"])
    lines.append("  plan_digest=%s · step=%s · node=%s · executor=%s · module=%s" % (
        ins.get("plan_digest"), ins.get("step"), ins.get("node"), ins.get("executor"), ins.get("module")))
    lines.append("  definition_digest=%s · missing=%s" % (ins.get("definition_digest"), _inline(ins.get("missing", []))))
    resolved = ins.get("resolved") if isinstance(ins.get("resolved"), dict) else {}
    for name in sorted(resolved):
        cell = resolved[name]
        if isinstance(cell, dict):
            lines.append("  %s: bound=%s · value=%s · source=%s · from_step=%s · from_output=%s · value_digest=%s" % (
                name, str(cell.get("bound")).lower(), _inline(cell.get("value"), 120), cell.get("source"),
                cell.get("from_step") or "-", cell.get("from_output") or "-", cell.get("value_digest") or "-"))
        else:
            lines.append("  %s: %s" % (name, _inline(cell)))
    lines.append("当时参数 params（params_digest=%s）: %s" % (ctx["params_digest"], _inline(ctx["params"], 500)))
    parts = []
    for name in sorted(ctx["slots"]):
        s = ctx["slots"][name]
        if s["bound"]:
            parts.append("%s=value:%s[%s]" % (name, _inline(s["value"], 80), s["source"]))
        else:
            parts.append("%s=unbound[%s]" % (name, s["source"]))
    lines.append("当时槽位 slots（slots_digest=%s）: %s" % (ctx["slots_digest"], "；".join(parts) or "无"))
    lines.append("建议:")
    for i, sg in enumerate(rec["suggestions"], 1):
        lines.append("  %d. [%s] %s" % (i, sg["kind"], sg["title"]))
        lines.append("     %s" % sg["description"])
        if sg.get("command"):
            lines.append("     命令: %s" % sg["command"])
        tail = "可用=%s" % str(sg["available"]).lower()
        if sg.get("why"):
            tail += " · 说明: %s" % sg["why"]
        lines.append("     " + tail)
    rt = rec["retry"]
    lines.append("重试: %s · %s%s" % (
        "可用" if rt["available"] else "不可用", rt["reason"],
        (" · 命令: " + rt["command"]) if rt.get("command") else ""))
    lines.append("对象定位:")
    for r in rec["object_refs"]:
        lines.append("  - %s: %s（%s#%s）" % (r["label"], r["ref"], r["path"], r["pointer"]))
    return "\n".join(lines)


def build_diagnosis_from_session(doc: dict, source_bytes: bytes) -> dict:
    """纯函数：从已校验的 nf-debug-session/1（含 failed 步骤）与源文件 bytes 构建诊断记录。"""
    step, idx = _failed_step(doc)
    fail = classify_failure(step)
    retry_possible = _retry_possible(doc, step, idx)
    retry = _build_retry(doc, step, fail, retry_possible)
    suggestions = _build_suggestions(doc, step, fail, retry)
    src_digest = sha256_hex(source_bytes)
    sid = doc["id"]
    fd_id = "fd_" + digest({"source_id": sid, "source_digest": src_digest, "step_id": step["step_id"],
                            "step_index": idx, "attempt": step["attempt"]})[:16]
    rec: dict[str, Any] = {
        "schema": DIAG_SCHEMA,
        "id": fd_id,
        "source": {
            "kind": SOURCE_KIND, "id": sid, "path": _source_rel(sid), "digest": src_digest,
            "session_digest": doc["debug_digest"], "revision": doc["revision"],
        },
        "failed_step": {"id": step["step_id"], "index": idx, "name": step["name"], "attempt": step["attempt"]},
        "failure": {
            "code": step["error"]["code"], "message": step["error"]["message"], "class": fail["class"],
            "class_basis": fail["basis"], "missing": fail["missing"], "expected": fail["expected"],
            "actual": fail["actual"], "path": fail["path"], "fix": step["error"]["fix"],
        },
        "context": _context(doc, step, fail),
        "suggestions": suggestions,
        "object_refs": _object_refs(doc, step, idx, fail),
        "copy_text": "",
        "retry": retry,
    }
    rec["copy_text"] = render_copy_text(rec)
    rec["diagnosis_digest"] = digest(rec)
    return rec


def _read_source_session(root: Path, sid: str) -> tuple[dict, bytes, str]:
    """只为 diagnose：校验文件存在/严格 JSON/closed schema/debug_digest/源计划新鲜度。"""
    rel = _source_rel(sid)
    p = Path(root) / rel
    if not p.is_file():
        _err("NF-FD-005", "调试会话不存在：%s（%s）" % (sid, rel), path="$")
    raw = p.read_bytes()
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-FD-003", "调试会话不是合法严格 JSON（按 tamper）：%s: %s" % (rel, exc), path="$")
    if not isinstance(doc, dict):
        _err("NF-FD-003", "调试会话顶层必须是 JSON object（%s）" % rel, path="$")
    errs = dbg.schema_errors("nf-debug-session", doc)
    if errs:
        _err("NF-FD-003", "调试会话结构不合法（共 %d 处）：%s @ %s" % (len(errs), errs[0]["message"], errs[0]["path"]), path=errs[0]["path"])
    computed = digest({k: v for k, v in doc.items() if k != "debug_digest"})
    if computed != doc.get("debug_digest"):
        _err("NF-FD-003", "调试会话 debug_digest 不符：记录 %s ≠ 复算 %s（tamper 或手改未重签）" % (doc.get("debug_digest"), computed), path="$.debug_digest")
    fresh, why, cur = dbg._source_state(doc)
    if not fresh:
        _err("NF-FD-004", "调试会话的源计划已 stale（%s）：记录 source.digest=%s，当前=%s；不能据此诊断" % (why, doc["source"]["digest"], cur), path="$.source.digest")
    return doc, raw, sha256_hex(raw)


def diagnose_session(root: Path | str, sid: Any) -> dict:
    root = Path(root)
    if not isinstance(sid, str) or not dbg.ID_RE.match(sid):
        _err("NF-FD-001", "调试会话 id 非法：%r（须 ^dbg_[a-z0-9][a-z0-9_-]{3,63}$）" % (sid,), path="$")
    doc, raw, src_digest = _read_source_session(root, sid)
    rec = build_diagnosis_from_session(doc, raw)
    p = diagnosis_path(root, rec["id"])
    already = False
    if p.exists():
        try:
            existing = loads_strict(p.read_bytes())
        except (JsonParseError, OSError):
            existing = None
        if existing != rec:
            _err("NF-FD-006", "诊断 %s 已存在但内容不同（旧版本或手工改动）；拒绝覆盖、零写" % rec["id"], path="$")
        already = True
    else:
        write_bytes_atomic(p, canonical_bytes(rec))
    return {
        "schema": CREATE_SCHEMA, "id": rec["id"], "already": already, "written": not already,
        "changed": not already, "path": "%s/%s.json" % (DIAGNOSES_DIR, rec["id"]),
        "diagnosis": rec, "diagnosis_digest": rec["diagnosis_digest"],
    }


def load_diagnosis(root: Path | str, fd_id: Any) -> dict:
    """读诊断文件并做 closed schema + diagnosis_digest 自检（tamper→003，缺失/非法 id→005/001）。"""
    if not isinstance(fd_id, str) or not ID_RE.match(fd_id):
        _err("NF-FD-005", "诊断 id 非法或不存在：%r（须 fd_<16hex>；见 nf failure-diagnose list）" % (fd_id,), path="$")
    p = diagnosis_path(root, fd_id)
    if not p.is_file():
        _err("NF-FD-005", "诊断记录不存在：%s（%s/%s.json；见 nf failure-diagnose list）" % (fd_id, DIAGNOSES_DIR, fd_id), path="$")
    try:
        doc = loads_strict(p.read_bytes())
    except (JsonParseError, OSError) as exc:
        _err("NF-FD-003", "诊断文件不是合法严格 JSON（按 tamper）：%s: %s" % (fd_id, exc), path="$")
    if not isinstance(doc, dict):
        _err("NF-FD-003", "诊断文件顶层必须是 JSON object（按 tamper）：%s" % fd_id, path="$")
    errs = schema_errors("nf-failure-diagnosis", doc)
    if errs:
        _err("NF-FD-003", "诊断记录结构不合法（共 %d 处）：%s @ %s" % (len(errs), errs[0]["message"], errs[0]["path"]), path=errs[0]["path"])
    computed = digest({k: v for k, v in doc.items() if k != "diagnosis_digest"})
    if computed != doc["diagnosis_digest"]:
        _err("NF-FD-003", "诊断 diagnosis_digest 不符：记录 %s ≠ 复算 %s（tamper）" % (doc["diagnosis_digest"], computed), path="$.diagnosis_digest")
    return doc


def resolve_object_ref(root: Path | str, ref: Any) -> Any:
    """解析 "debug_session:<dbg_id>#<JSON Pointer>"；失败/不存在返回 None（不抛错，供 verify/测试）。"""
    if not isinstance(ref, str) or not ref.startswith("debug_session:") or "#" not in ref:
        return None
    head, _, pointer = ref.partition("#")
    sid = head[len("debug_session:"):]
    if not dbg.ID_RE.match(sid):
        return None
    p = Path(root) / "debug-sessions" / (sid + ".json")
    if not p.is_file():
        return None
    try:
        doc = loads_strict(p.read_bytes())
    except (JsonParseError, OSError):
        return None
    cur: Any = doc
    if pointer == "":
        return cur
    if not pointer.startswith("/"):
        return None
    for raw_tok in pointer.split("/")[1:]:
        tok = raw_tok.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict) and tok in cur:
            cur = cur[tok]
        elif isinstance(cur, list) and tok.isdigit() and 0 <= int(tok) < len(cur):
            cur = cur[int(tok)]
        else:
            return None
    return cur


def _first_diff(a: Any, b: Any, path: str = "$") -> str | None:
    if type(a) is not type(b):
        return path
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a:
                return "%s.%s（记录缺少）" % (path, k)
            if k not in b:
                return "%s.%s（记录多出）" % (path, k)
            d = _first_diff(a[k], b[k], "%s.%s" % (path, k))
            if d:
                return d
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return "%s（长度 %d≠%d）" % (path, len(a), len(b))
        for i, (x, y) in enumerate(zip(a, b)):
            d = _first_diff(x, y, "%s[%d]" % (path, i))
            if d:
                return d
        return None
    return None if a == b else path


def _check_diagnosis(root: Path | str, fd_id: Any) -> tuple[dict, dict]:
    root = Path(root)
    rec = load_diagnosis(root, fd_id)
    src = rec["source"]
    rel = src["path"]
    sp = root / rel
    if not sp.is_file():
        _err("NF-FD-004", "诊断来源会话文件已不存在（stale）：%s（记录 digest=%s）；诊断不自动修复" % (rel, src["digest"]),
             path="$.source.digest")
    raw = sp.read_bytes()
    cur = sha256_hex(raw)
    if cur != src["digest"]:
        _err("NF-FD-004", "诊断来源会话已变化（stale）：记录 source.digest=%s，当前文件 sha256=%s；请对当前失败会话重新 diagnose（新 fd id）；不自动重算" % (src["digest"], cur),
             path="$.source.digest", result={"recorded_digest": src["digest"], "current_digest": cur})
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-FD-003", "诊断来源会话不是合法严格 JSON（按 tamper）：%s" % exc, path="$.source")
    errs = dbg.schema_errors("nf-debug-session", doc) if isinstance(doc, dict) else [{"path": "$", "message": "非 object"}]
    if errs:
        _err("NF-FD-003", "诊断来源会话结构不合法（按 tamper）：%s @ %s" % (errs[0]["message"], errs[0]["path"]), path="$.source")
    computed = digest({k: v for k, v in doc.items() if k != "debug_digest"})
    if computed != doc.get("debug_digest"):
        _err("NF-FD-003", "诊断来源会话 debug_digest 不符（tamper）：记录 %s ≠ 复算 %s" % (doc.get("debug_digest"), computed),
             path="$.source.session_digest")
    fresh, why, cur_plan = dbg._source_state(doc)
    if not fresh:
        _err("NF-FD-004", "诊断来源会话的源计划已 stale/missing（%s）；无法复算诊断" % why, path="$.source")
    rebuilt = build_diagnosis_from_session(doc, raw)
    if rec["id"] != rebuilt["id"]:
        _err("NF-FD-003", "诊断 id 与来源/失败步骤的确定性派生不符：记录 %s ≠ 重算 %s（tamper）" % (rec["id"], rebuilt["id"]), path="$.id")
    diff = _first_diff(rec, rebuilt)
    if diff is not None:
        _err("NF-FD-003", "诊断记录与从真实来源重算的结果不一致（tamper 或实现版本不匹配）：首个差异 %s；不自动修复" % diff, path=diff)
    checks: dict[str, bool] = {
        "schema": True, "diagnosis_digest": True, "id": True, "source_digest": True, "source_diagnosable": True,
        "rederived": True, "copy_text": rec["copy_text"] == render_copy_text(rec),
        "context_snapshot": rec["context"] == rebuilt["context"],
        "suggestions": rec["suggestions"] == rebuilt["suggestions"],
        "retry": rec["retry"] == rebuilt["retry"],
        "object_refs": True,
    }
    if rec["copy_text"] != render_copy_text(rec):
        _err("NF-FD-003", "copy_text 与记录字段重算不一致（json/human 不 parity）", path="$.copy_text")
    for r in rec["object_refs"]:
        if r.get("path") != rel or resolve_object_ref(root, r.get("ref")) is None:
            _err("NF-FD-003", "object_ref 不可解析或 path 与来源不符：%s" % r.get("ref"), path="$.object_refs")
    if not all(checks.values()):  # pragma: no cover - 防御
        _err("NF-FD-003", "诊断校验项不全为真：%s" % _js(checks), path="$")
    res: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "id": rec["id"], "verified": True, "issues": [], "checks": checks,
        "diagnosis_digest": rec["diagnosis_digest"], "source_digest": rec["source"]["digest"], "verify_digest": "",
    }
    res["verify_digest"] = digest({k: v for k, v in res.items() if k != "verify_digest"})
    return rec, res


def verify_diagnosis(root: Path | str, fd_id: Any) -> dict:
    return _check_diagnosis(root, fd_id)[1]


def show_diagnosis(root: Path | str, fd_id: Any) -> dict:
    root = Path(root)
    rec, ver = _check_diagnosis(root, fd_id)
    res: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "id": rec["id"], "diagnosis_digest": rec["diagnosis_digest"],
        "diagnosis": rec, "copy_text": rec["copy_text"],
        "verify": {"verified": True, "checks": ver["checks"], "verify_digest": ver["verify_digest"]},
        "show_digest": "",
    }
    res["show_digest"] = digest({k: v for k, v in res.items() if k != "show_digest"})
    return res


def list_diagnoses(root: Path | str) -> dict:
    root = Path(root)
    d = diagnoses_dir(root)
    rows: list[dict] = []
    invalid: list[dict] = []
    files = sorted(d.glob("*.json")) if d.is_dir() else []
    for p in files:
        rel = "%s/%s" % (DIAGNOSES_DIR, p.name)
        try:
            rec, _ = _check_diagnosis(root, p.stem)
            rows.append({
                "id": rec["id"], "source_kind": rec["source"]["kind"], "source_id": rec["source"]["id"],
                "source_path": rec["source"]["path"], "failed_step_id": rec["failed_step"]["id"],
                "failed_step_index": rec["failed_step"]["index"], "failure_class": rec["failure"]["class"],
                "failure_code": rec["failure"]["code"], "retry_available": rec["retry"]["available"],
                "suggestions_count": len(rec["suggestions"]), "diagnosis_digest": rec["diagnosis_digest"],
            })
        except AppError as exc:
            invalid.append({"path": rel, "code": exc.code, "reason": str(exc.message)})
    res: dict[str, Any] = {
        "schema": LIST_SCHEMA, "diagnoses": rows, "invalid": invalid,
        "count": len(rows), "invalid_count": len(invalid), "list_digest": "",
    }
    res["list_digest"] = digest({k: v for k, v in res.items() if k != "list_digest"})
    return res
