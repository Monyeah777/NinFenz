"""V7-71 window-object CLI：nf window-object init|open|get|commit|conflicts|show-conflict|resolve|verify|list（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import window_object as wo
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


def cmd_init(args) -> Outcome:
    res = wo.init(_root(args), args.name, args.content, at=getattr(args, "at", None))
    return _out(res, res["human"])


def cmd_open(args) -> Outcome:
    res = wo.open_(
        _root(args), args.window, args.object, at=getattr(args, "at", None),
        expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res, res["human"])


def cmd_get(args) -> Outcome:
    res = wo.get(
        _root(args), args.object, version=getattr(args, "version", None),
        expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res, res["human"])


def cmd_commit(args) -> Outcome:
    res = wo.commit(
        _root(args), args.window, args.object, args.proposed, at=getattr(args, "at", None),
        base_version=getattr(args, "base_version", None), expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res, res["human"])


def cmd_conflicts(args) -> Outcome:
    first = getattr(args, "object", None)
    second = getattr(args, "object_opt", None)
    if first and second and first != second:
        raise AppError("NF-WOB-001", message="conflicts 的位置参数 OBJECT 与 --object 不一致：" + repr(first) + " / " + repr(second))
    obj = first or second
    res = wo.conflicts(
        _root(args), obj, status=getattr(args, "status", None),
        expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res, res["human"])


def cmd_show_conflict(args) -> Outcome:
    res = wo.show_conflict(
        _root(args), args.conflict, expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res, res["human"])


def cmd_resolve(args) -> Outcome:
    res = wo.resolve(
        _root(args), args.conflict, getattr(args, "choice", None), by=getattr(args, "by", None),
        reason=getattr(args, "reason", None), at=getattr(args, "at", None),
        expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res, res["human"])


def cmd_verify(args) -> Outcome:
    res = wo.verify(
        _root(args), getattr(args, "target", None), expect_digest=getattr(args, "expect_digest", None),
    )
    human = wo.render_verify(res)
    if res["state"] == "invalid":
        first = next(((it, i) for it in res["items"] for i in it["issues"] if i["kind"] == "integrity"), (None, {}))
        msg = "window-object 校验未通过（invalid/被篡改）：" + (
            ("[" + str(first[1].get("code")) + "] " + str(first[1].get("message")) + " @ "
             + str(first[1].get("path") or "") + " " + str(first[0]["path"] if first[0] else ""))
            if first[1] else "完整性校验失败")
        raise AppError("NF-WOB-003", message=msg, result=res)
    if res["state"] == "stale":
        first = next(((it, i) for it in res["items"] for i in it["issues"] if i["kind"] == "stale"), (None, {}))
        msg = "window-object 已 stale：对象前进/缺失或 --expect-digest 不符 — " + (
            ("[" + str(first[1].get("code")) + "] " + str(first[1].get("message")) + " @ "
             + str(first[1].get("path") or "") + " " + str(first[0]["path"] if first[0] else ""))
            if first[1] else "stale")
        raise AppError("NF-WOB-004", message=msg, result=res)
    return _out(res, human)


def cmd_list(args) -> Outcome:
    res = wo.list_objects(_root(args))
    return _out(res, wo.render_list(res))
