"""V7-14 逐步执行 / 调试装配 CLI：nf debug-session start|step|show|skip|edit|abort|verify。

引擎全在 app/cli/nf_app/debug_session.py（纯 Python；不新增 Rust op / MCP / Studio）。
start/step/skip/edit/abort 是写命令，必须显式 --confirm；只写 <root>/debug-sessions/（含临时锁文件在结束时删除）。
show/verify 只读零写；tamper → NF-DBG-003 exit 3；源计划 stale → NF-DBG-004 exit 3；revision 冲突 → NF-DBG-008 exit 3。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .. import debug_session as dbg
from ..canonical import JsonParseError, loads_strict
from ..errors import AppError
from .common import Outcome


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = (os.environ.get("NFSTUDIO_HOME") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        return (Path(local) / "NFStudio").resolve()
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _parse_json_arg(raw, flag: str):
    """--inputs/--params：内联 JSON、@file 或文件路径 → 严格 JSON（禁浮点/重复键）。"""
    text = str(raw).strip()
    if not text:
        raise AppError("NF-DBG-006", message="--%s 为空；未写任何文件" % flag,
                       fix="给 JSON 对象，如 --%s '{}'" % flag, path="$")
    source = text
    data: bytes
    if text.startswith("@"):
        p = Path(text[1:])
        if not p.is_file():
            raise AppError("NF-DBG-006", message="--%s 的 @文件不存在: %s；未写任何文件" % (flag, p),
                           fix="检查 --%s @file.json 路径" % flag, path="$")
        data = p.read_bytes()
        source = str(p)
    elif text[0] in "{[":
        data = text.encode("utf-8")
    else:
        p = Path(text)
        try:
            is_file = len(text) <= 240 and p.is_file()
        except OSError:
            is_file = False
        data = p.read_bytes() if is_file else text.encode("utf-8")
        if is_file:
            source = str(p)
    try:
        return loads_strict(data)
    except (OSError, JsonParseError) as exc:
        raise AppError("NF-DBG-006", message="--%s 不是合法 JSON（或含浮点/重复键）：%s: %s；未写任何文件" % (flag, source, exc),
                       fix="传 JSON（如 --%s @file.json），只含整数/字符串/布尔/null" % flag, path="$") from exc


def _parse_slots(raw: list[str] | None) -> dict:
    """--slot NAME=JSON（可重复）→ {name: value}；形状非法 → NF-DBG-006 零写。"""
    out: dict = {}
    for item in raw or []:
        if not isinstance(item, str) or "=" not in item:
            raise AppError("NF-DBG-006", message="--slot 需要 NAME=JSON（收到 %r）；未写任何文件" % (item,),
                           fix='例：--slot SLT-01="新输入"（JSON 字符串带引号）', path="$")
        name, _, value_text = item.partition("=")
        name = name.strip()
        if not name:
            raise AppError("NF-DBG-006", message="--slot 缺槽名；未写任何文件", fix="例：--slot SLT-01=123", path="$")
        try:
            value = loads_strict(value_text.strip().encode("utf-8"))
        except JsonParseError as exc:
            raise AppError("NF-DBG-006", message="--slot %s 的值不是合法 JSON（或含浮点/重复键）：%s；未写任何文件" % (name, exc),
                           fix='值必须是 JSON：字符串带双引号（--slot SLT-01="文本"）、整数、布尔或对象', path="$") from exc
        out[name] = value
    return out


def _step_line(s: dict) -> str:
    return "  [%s] #%d %s %s · attempt=%d · inputs_digest=%s · outputs_digest=%s%s" % (
        s["status"], s["index"], s["step_id"], s["name"], s["attempt"],
        s["inputs_digest"] or "-", s["outputs_digest"] or "-",
        (" · skip_reason=" + s["skip_reason"]) if s.get("skip_reason") else "")


def _session_lines(session: dict) -> list[str]:
    steps = session["steps"]
    lines = [
        "调试会话 %s · status=%s · cursor=%d/%d · revision=%d · debug_digest=%s" % (
            session["id"], session["status"], session["cursor"], len(steps), session["revision"], session["debug_digest"]),
        "source: %s %s · digest=%s · path=%s" % (session["source"]["kind"], session["source"]["id"],
                                                session["source"]["digest"], session["source"]["path"]),
    ]
    for name in sorted(session["slot_values"]):
        c = session["slot_values"][name]
        v = json.dumps(c["value"], ensure_ascii=False, sort_keys=True) if c["bound"] else "null"
        if len(v) > 160:
            v = v[:157] + "..."
        lines.append("  slot[%s] bound=%s source=%s value=%s value_digest=%s" % (
            name, c["bound"], c["source"], v, c["value_digest"] or "-"))
    for s in steps:
        lines.append(_step_line(s))
    return lines


def cmd_start(args) -> Outcome:
    root = _root(args)
    inputs = _parse_json_arg(args.inputs, "inputs") if getattr(args, "inputs", None) is not None else {}
    if not isinstance(inputs, dict):
        raise AppError("NF-DBG-006", message="--inputs 必须是 JSON 对象 {槽名: 值}；未写任何文件",
                       fix="例：--inputs \"{\\\"SLT-01\\\":\\\"文本\\\"}\"", path="$")
    res = dbg.start_session(root, args.plan, inputs=inputs, session_id=getattr(args, "session_id", None),
                            confirm=bool(getattr(args, "confirm", False)))
    session = res["session"]
    lines = _session_lines(session)
    if res["status"] == "created":
        lines.append("已写入 <root>/debug-sessions/%s.json（只写 debug 区；正式 orders/runs/artifacts 未触碰）" % session["id"])
    else:
        lines.append("already：同来源/同初始 inputs 的会话已存在，未重写（written=false）")
    if session["cursor"] < len(session["steps"]):
        s = session["steps"][session["cursor"]]
        lines.append("下一步 #%d %s %s · 用 nf debug-session step %s --confirm" % (s["index"], s["step_id"], s["name"], session["id"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_step(args) -> Outcome:
    root = _root(args)
    res = dbg.step_session(root, args.session_id, expect_revision=getattr(args, "expect_revision", None),
                           confirm=bool(getattr(args, "confirm", False)))
    session = res["session"]
    s = session["steps"][res["step_index"]]
    lines = ["step #%d %s → %s · attempt=%d · outputs_digest=%s" % (s["index"], s["step_id"], s["status"], s["attempt"], s["outputs_digest"])]
    lines.extend(_session_lines(session))
    if session["status"] == "completed":
        lines.append("全部步骤已 done|skipped：status=completed；仍只在 debug 区，未写正式区")
    elif session["cursor"] < len(session["steps"]):
        nxt = session["steps"][session["cursor"]]
        lines.append("已暂停：下一步 #%d %s %s" % (nxt["index"], nxt["step_id"], nxt["name"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = dbg.show_session(_root(args), ref=getattr(args, "ref", None), file_path=getattr(args, "file", None))
    session = {
        "id": res["session_id"], "status": res["status"], "cursor": res["cursor"], "revision": res["revision"],
        "steps": res["steps"], "slot_values": res["slot_values"], "source": res["source"],
        "debug_digest": res["debug_digest"],
    }
    lines = _session_lines(session)
    ns = res.get("next_step")
    lines.append("next: " + (("#%d %s %s status=%s attempt=%d retry=%s" % (ns["index"], ns["step_id"], ns["name"], ns["status"], ns["attempt"], ns["retry"])) if ns else "null（无下一步：completed/aborted）"))
    lo = res.get("last_output")
    lines.append("last_output: " + (("%s attempt=%d outputs_digest=%s inputs_digest=%s" % (lo["step_id"], lo["attempt"], lo["outputs_digest"], lo["inputs_digest"])) if lo else "null（尚未执行任何步骤）"))
    p = res["progress"]
    lines.append("progress: total=%d done=%d skipped=%d failed=%d pending=%d · history=%d 条 · show_digest=%s" % (
        p["total"], p["done"], p["skipped"], p["failed"], p["pending"], len(res["history"]), res["show_digest"]))
    for c in res["slot_values"].values():
        if c["source"] == "step":
            o = c["value"] or {}
            lines.append("  intermediate %s ← %s.%s artifact{result_digest=%s} （step#%s attempt 输出，见 steps[].outputs）" % (
                c["slot"], c["from_step"], c["from_output"], o.get("result_digest"), c["from_step"]))
    lines.append("只读：未写文件、未推进 cursor")
    return Outcome(result=res, human="\n".join(lines))


def cmd_skip(args) -> Outcome:
    root = _root(args)
    res = dbg.skip_session(root, args.session_id, reason=getattr(args, "reason", None),
                           expect_revision=getattr(args, "expect_revision", None),
                           confirm=bool(getattr(args, "confirm", False)))
    session = res["session"]
    s = session["steps"][res["step_index"]]
    lines = ["skip #%d %s → skipped · reason=%s（未执行该步，attempt=%d 保持）" % (s["index"], s["step_id"], s["skip_reason"], s["attempt"])]
    lines.extend(_session_lines(session))
    if session["status"] == "completed":
        lines.append("全部步骤已 done|skipped：status=completed")
    return Outcome(result=res, human="\n".join(lines))


def cmd_edit(args) -> Outcome:
    root = _root(args)
    params = _parse_json_arg(args.params, "params") if getattr(args, "params", None) is not None else None
    slots = _parse_slots(getattr(args, "slot", None))
    res = dbg.edit_session(root, args.session_id, at=getattr(args, "at", None), params=params, slots=slots,
                           expect_revision=getattr(args, "expect_revision", None),
                           confirm=bool(getattr(args, "confirm", False)))
    session = res["session"]
    s = session["steps"][res["step_index"]]
    edit = res["edit"]
    lines = ["edit at #%d %s → 已重置后续步骤并重走该步 · attempt=%d · status=%s · outputs_digest=%s" % (
        s["index"], s["step_id"], s["attempt"], s["status"], s["outputs_digest"]),
        "旧 attempt/outputs 保留在 history（edit.reset %d 条 + 旧 step 事件）；params 生效=%s · 编辑槽位=%s" % (
            len(edit["reset"]), json.dumps(edit["params_after"], ensure_ascii=False, sort_keys=True),
            ", ".join(sorted(edit["slots_after"])) or "无")]
    lines.extend(_session_lines(session))
    return Outcome(result=res, human="\n".join(lines))


def cmd_abort(args) -> Outcome:
    root = _root(args)
    res = dbg.abort_session(root, args.session_id, reason=getattr(args, "reason", None),
                            expect_revision=getattr(args, "expect_revision", None),
                            confirm=bool(getattr(args, "confirm", False)))
    session = res["session"]
    lines = ["abort → status=aborted · cursor 保持 %d/%d · revision=%d（终端：不可再 step/skip/edit/abort；show/verify 仍可回查）" % (
        session["cursor"], len(session["steps"]), session["revision"])]
    lines.extend(_session_lines(session))
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = dbg.verify_session(_root(args), ref=getattr(args, "ref", None), file_path=getattr(args, "file", None))
    lines = [
        "verify 调试会话：verified=%s · %s · steps_checked=%d · attempts_checked=%d" % (
            res["verified"], res["session_id"], res["steps_checked"], res["attempts_checked"]),
        "checks: " + ", ".join("%s=%s" % (k, v) for k, v in res["checks"].items()) + " · issues=%d" % len(res["issues"]),
        "session_digest=%s · verify_digest=%s" % (res["session_digest"], res["verify_digest"]),
    ]
    return Outcome(result=res, human="\n".join(lines))

