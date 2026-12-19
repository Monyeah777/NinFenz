"""V7-54 澄清问题箱 CLI：nf clarification-box ask|show|list|answer|close|context|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import clarification_box as cb
from ..errors import AppError
from .common import Outcome

NL = chr(10)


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


def _finish(res: dict, *, verify: bool = False) -> Outcome:
    state = res.get("state")
    issues = res.get("issues") or []
    first = issues[0] if issues else {"code": "invalid", "path": "$", "reason": "完整性失败"}
    if state == "invalid":
        raise AppError("NF-CLB-003", message="澄清问题箱校验未通过（invalid）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    if state == "stale" and verify:
        raise AppError("NF-CLB-004", message="澄清问题箱已 stale（V7-53 任务/槽位引用已变）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    human = res.get("human")
    if not isinstance(human, str):
        human = cb.render_verify(res) if state in ("valid", "invalid", "stale") and "checks" in res else str(res)
    return Outcome(result=res, human=human)


def cmd_ask(args) -> Outcome:
    res = cb.ask(_root(args), args.task, args.kind, args.prompt, options=getattr(args, "option", None), blocking=bool(getattr(args, "blocking", True)), at=getattr(args, "at", None), board=getattr(args, "board", None))
    return Outcome(result=res, human=res["human"])


def cmd_show(args) -> Outcome:
    res = cb.show(_root(args), args.box)
    return _finish(res)


def cmd_list(args) -> Outcome:
    res = cb.list_boxes(_root(args))
    return Outcome(result=res, human=cb.render_list(res))


def cmd_answer(args) -> Outcome:
    res = cb.answer(_root(args), args.box, args.question, by=args.by, value=getattr(args, "value", None), text=getattr(args, "text", None), at=getattr(args, "at", None))
    return Outcome(result=res, human=res["human"])


def cmd_close(args) -> Outcome:
    res = cb.close(_root(args), args.box, args.question, by=args.by, reason=args.reason, at=getattr(args, "at", None))
    return Outcome(result=res, human=res["human"])


def cmd_context(args) -> Outcome:
    task_ref = getattr(args, "task", None) or getattr(args, "task_alias", None)
    res = cb.context(_root(args), task_ref)
    return Outcome(result=res, human=cb.render_context(res))


def cmd_verify(args) -> Outcome:
    res = cb.verify(_root(args), args.box)
    return _finish(res, verify=True)
