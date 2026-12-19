"""V7-60 单次成本上限 CLI：nf cost-limit create|authorize|record|status|bill|raise|raise-limit|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import cost_limit as cl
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


def _parse_task_limit(text: str, flag: str) -> tuple[str, int]:
    if not isinstance(text, str) or "=" not in text:
        raise AppError("NF-CST-001", message="%s 必须形如 TASK=N（如 --task-token-limit att_0123456789abcdef=4000）；实际 %r" % (flag, text), fix=cl._FIX["NF-CST-001"])
    tid, _, raw = text.partition("=")
    tid = tid.strip()
    raw = raw.strip()
    try:
        value = int(raw, 10)
    except (TypeError, ValueError):
        raise AppError("NF-CST-001", message="%s 的额度必须是十进制整数（实际 %r）" % (flag, raw), fix=cl._FIX["NF-CST-001"]) from None
    if str(value) != raw.lstrip("+") and not (raw.isdigit()):
        # 拒绝 1_000 / 3.5 / 带空格 hex 等非规范写法（int("1_000") 会接受，这里明确按十进制数字）
        raise AppError("NF-CST-001", message="%s 的额度必须是纯十进制非负整数（实际 %r）" % (flag, raw), fix=cl._FIX["NF-CST-001"])
    return tid, value


def _parse_task_tokens(items, flag: str) -> dict:
    out: dict[str, int] = {}
    for item in items or []:
        tid, value = _parse_task_limit(item, flag)
        if tid in out:
            raise AppError("NF-CST-001", message="%s 对任务 %s 重复设置；每个任务每类限额只给一次（零写）" % (flag, tid), fix=cl._FIX["NF-CST-001"])
        out[tid] = value
    return out


def cmd_create(args) -> Outcome:
    task_limits: dict[str, dict] = {}
    for tid, value in _parse_task_tokens(getattr(args, "task_token_limit", None), "--task-token-limit").items():
        task_limits.setdefault(tid, {})["tokens"] = value
    for tid, value in _parse_task_tokens(getattr(args, "task_cost_limit", None), "--task-cost-limit").items():
        task_limits.setdefault(tid, {})["amount_micro"] = value
    res = cl.create(
        _root(args), order_id=args.order, currency=args.currency,
        order_tokens=args.order_token_limit, order_amount_micro=args.order_cost_limit,
        task_limits=task_limits, declared_tasks=getattr(args, "task", None) or [],
        by=getattr(args, "by", None), at=getattr(args, "at", None),
    )
    return _out(res)


def cmd_authorize(args) -> Outcome:
    res = cl.authorize(
        _root(args), args.ledger, task_id=args.task,
        estimated_tokens=args.estimated_tokens, estimated_cost_micro=args.estimated_cost,
        at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None),
    )
    if not res.get("allowed"):
        lim = res.get("limit") or {}
        detail = ""
        if lim:
            detail = "；which=%s kind=%s limit=%s used=%s remaining=%s projected=%s over_by=%s" % (
                lim.get("which"), lim.get("kind"), lim.get("limit"), lim.get("used"), lim.get("remaining"),
                lim.get("projected"), lim.get("over_by"))
        raise AppError(
            "NF-CST-006",
            message="authorize denied（%s）：%s%s；未写入账本" % (res.get("reason"), res.get("human", "").split("\n")[0], detail),
            fix=cl._FIX["NF-CST-006"], result=res,
        )
    return _out(res)


def cmd_record(args) -> Outcome:
    res = cl.record_usage(
        _root(args), args.ledger, task_id=args.task, purpose=args.purpose,
        tokens_in=args.tokens_in, tokens_out=args.tokens_out, amount_micro=args.amount_micro,
        status=args.status, provider=getattr(args, "provider", None), ref_text=getattr(args, "ref", None),
        error=getattr(args, "error", None), at=getattr(args, "at", None),
        usage_id=getattr(args, "usage_id", None), expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res)


def cmd_status(args) -> Outcome:
    return _out(cl.status(_root(args), args.ledger, expect_digest=getattr(args, "expect_digest", None)))


def cmd_bill(args) -> Outcome:
    return _out(cl.bill(_root(args), args.ledger, expect_digest=getattr(args, "expect_digest", None)))


def cmd_raise(args) -> Outcome:
    res = cl.raise_limits(
        _root(args), args.ledger, order_tokens=args.order_token_limit,
        order_amount_micro=args.order_cost_limit,
        task_tokens=_parse_task_tokens(getattr(args, "task_token_limit", None), "--task-token-limit") or None,
        task_amounts=_parse_task_tokens(getattr(args, "task_cost_limit", None), "--task-cost-limit") or None,
        confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
        reason=getattr(args, "reason", None), at=getattr(args, "at", None),
        expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res)


def cmd_verify(args) -> Outcome:
    res = cl.verify(_root(args), args.ledger, expect_digest=getattr(args, "expect_digest", None))
    state = res.get("state")
    issues = res.get("issues") or []
    first = issues[0] if issues else {"code": "invalid", "path": "$", "reason": "完整性失败"}
    if state == "invalid":
        raise AppError(
            "NF-CST-003",
            message="cost ledger 校验未通过（invalid）：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")),
            fix=cl._FIX["NF-CST-003"], result=res,
        )
    if state == "stale":
        raise AppError(
            "NF-CST-004",
            message="cost ledger 已 stale：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")),
            fix=cl._FIX["NF-CST-004"], result=res,
        )
    return Outcome(result=res, human=cl.render_verify(res))
