"""V7-66 task-thread CLI：nf task-thread create|show|context|list|append|search|decide|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import task_thread as tt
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


def _out(res: dict, human: str = "") -> Outcome:
    return Outcome(result=res, human=human)


def cmd_create(args) -> Outcome:
    res = tt.create(_root(args), args.board, args.task, at=getattr(args, "at", None))
    return _out(res, tt.render_operation(res))


def cmd_show(args) -> Outcome:
    res = tt.show(_root(args), args.thread, kinds=getattr(args, "kind", None), expect_digest=getattr(args, "expect_digest", None))
    return _out(res, tt.render_show(res))


def cmd_context(args) -> Outcome:
    res = tt.context(_root(args), args.thread, kinds=getattr(args, "kind", None), expect_digest=getattr(args, "expect_digest", None))
    return _out(res, tt.render_context(res))


def cmd_list(args) -> Outcome:
    res = tt.list_threads(_root(args))
    return _out(res, tt.render_list(res))


def cmd_append(args) -> Outcome:
    res = tt.append(
        _root(args), args.thread, args.kind, args.actor,
        at=getattr(args, "at", None), text=getattr(args, "text", None),
        candidate_set=getattr(args, "set_id", None), candidate_id=getattr(args, "candidate", None),
        candidate_digest=getattr(args, "candidate_digest", None),
        question_id=getattr(args, "question_id", None), answer_id=getattr(args, "answer_id", None),
        by=getattr(args, "by", None), reason=getattr(args, "reason", None),
        expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res, tt.render_operation(res))


def cmd_search(args) -> Outcome:
    res = tt.search(_root(args), args.thread, args.query, kinds=getattr(args, "kind", None), expect_digest=getattr(args, "expect_digest", None))
    return _out(res, tt.render_search(res))


def cmd_decide(args) -> Outcome:
    res = tt.decide(
        _root(args), args.thread, args.candidate, getattr(args, "by", None), getattr(args, "reason", None),
        candidate_set=getattr(args, "set_id", None), at=getattr(args, "at", None), text=getattr(args, "text", None),
        expect_digest=getattr(args, "expect_digest", None), actor=getattr(args, "actor", None),
        candidate_digest=getattr(args, "candidate_digest", None),
    )
    return _out(res, tt.render_operation(res))


def cmd_verify(args) -> Outcome:
    res = tt.verify(_root(args), getattr(args, "thread", None), expect_digest=getattr(args, "expect_digest", None))
    state = res.get("state")
    if state == "invalid":
        first = (res.get("issues") or [{}])[0]
        raise AppError("NF-THR-003", message="task-thread 校验未通过（invalid）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), fix=tt._FIX["NF-THR-003"], result=res)
    if state == "stale":
        first = (res.get("issues") or [{}])[0]
        raise AppError("NF-THR-004", message="task-thread 已 stale：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), fix=tt._FIX["NF-THR-004"], result=res)
    return _out(res, tt.render_verify(res))
