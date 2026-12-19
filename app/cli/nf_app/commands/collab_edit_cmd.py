"""V7-63 人机协作编辑 CLI：nf collab-edit create|show|list|edit|ai-edit|rollback|accept|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import collab_edit as ce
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


def cmd_create(args) -> Outcome:
    res = ce.create(
        _root(args), source=getattr(args, "source", None), candidate=getattr(args, "candidate", None),
        task_id=getattr(args, "task_id", None), slot_id=getattr(args, "slot_id", None),
        agent=getattr(args, "agent", None), at=getattr(args, "at", None),
    )
    return _out(res)


def cmd_show(args) -> Outcome:
    res = ce.show(_root(args), args.collab, expect_digest=getattr(args, "expect_digest", None))
    return _out(res)


def cmd_list(args) -> Outcome:
    res = ce.list_collabs(_root(args))
    return _out(res)


def cmd_edit(args) -> Outcome:
    res = ce.edit(
        _root(args), args.collab, paragraph=getattr(args, "paragraph", None), by=getattr(args, "by", None),
        text=getattr(args, "text", None), reason=getattr(args, "reason", None),
        at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res)


def cmd_ai_edit(args) -> Outcome:
    res = ce.ai_edit(
        _root(args), args.collab, paragraph=getattr(args, "paragraph", None), agent=getattr(args, "agent", None),
        text=getattr(args, "text", None), reason=getattr(args, "reason", None),
        at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res)


def cmd_rollback(args) -> Outcome:
    res = ce.rollback(
        _root(args), args.collab, paragraph=getattr(args, "paragraph", None), to=getattr(args, "to", None),
        by=getattr(args, "by", None), reason=getattr(args, "reason", None),
        at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res)


def cmd_accept(args) -> Outcome:
    res = ce.accept(
        _root(args), args.collab, confirm=bool(getattr(args, "confirm", False)),
        by=getattr(args, "by", None), reason=getattr(args, "reason", None),
        at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res)


def cmd_verify(args) -> Outcome:
    res = ce.verify(_root(args), getattr(args, "target", None), expect_digest=getattr(args, "expect_digest", None))
    state = res.get("state")
    first = (res.get("issues") or [{}])[0]
    if state == "invalid":
        raise AppError("NF-CED-003", message="collab-edit 校验未通过（invalid）：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), fix=ce._FIX["NF-CED-003"], result=res)
    if state == "stale":
        raise AppError("NF-CED-004", message="collab-edit 已 stale：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), fix=ce._FIX["NF-CED-004"], result=res)
    human = "collab-edit verify target=%s state=%s issues=%d collabs=%d paragraphs=%d revisions=%d history=%d" % (
        res.get("target") or "all", state, len(res.get("issues") or []),
        res["checks"]["collabs"], res["checks"]["paragraphs"], res["checks"]["revisions"], res["checks"]["history"],
    )
    return Outcome(result=res, human=human)

