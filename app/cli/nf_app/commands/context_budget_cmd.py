"""V7-58 上下文预算分配 CLI：nf context-budget plan|show|list|adjust|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import context_budget as cb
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


def _out(res: dict) -> Outcome:
    return Outcome(result=res, human=res.get("human", ""))


def cmd_plan(args) -> Outcome:
    budget = cb.parse_int_arg(getattr(args, "budget", None), "--budget", 0, cb.MAX_BUDGET)
    res = cb.plan(_root(args), args.input, budget, at=getattr(args, "at", None))
    return _out(res)


def cmd_adjust(args) -> Outcome:
    budget = cb.parse_int_arg(getattr(args, "budget", None), "--budget", 0, cb.MAX_BUDGET)
    tokens = cb.parse_int_arg(getattr(args, "tokens", None), "--tokens", 0, cb.MAX_BUDGET)
    priority = cb.parse_int_arg(getattr(args, "priority", None), "--priority", 0, cb.MAX_PRIORITY)
    res = cb.adjust(_root(args), args.plan, budget=budget, section=getattr(args, "section", None), tokens=tokens,
                    priority=priority, at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None))
    return _out(res)


def cmd_show(args) -> Outcome:
    res = cb.show(_root(args), args.plan)
    if res.get("state") == "invalid":
        issues = res.get("issues") or []
        first = issues[0] if issues else {"code": "invalid", "path": "$", "reason": "完整性失败"}
        raise AppError("NF-CTB-003", message="预算表完整性校验失败（invalid）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    return _out(res)


def cmd_list(args) -> Outcome:
    res = cb.list_plans(_root(args))
    return Outcome(result=res, human=cb.render_list(res))


def cmd_verify(args) -> Outcome:
    res = cb.verify(_root(args), args.plan, expect_digest=getattr(args, "expect_digest", None))
    state = res.get("state")
    issues = res.get("issues") or []
    first = issues[0] if issues else {"code": "invalid", "path": "$", "reason": "完整性失败"}
    if state == "invalid":
        raise AppError("NF-CTB-003", message="预算表校验未通过（invalid）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    if state == "stale":
        raise AppError("NF-CTB-004", message="预算表已 stale：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    return Outcome(result=res, human="verify valid：%s plan_digest=%s state=valid summary.used=%s/%s dropped=%s" % (
        res.get("plan_id"), res.get("plan_digest"), (res.get("summary") or {}).get("used"), (res.get("summary") or {}).get("requested"),
        (res.get("summary") or {}).get("dropped")))
