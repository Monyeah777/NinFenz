"""V7-57 项目记忆 CLI：nf memory add|propose|accept|list|show|search|conflict-check|resolve|refresh|revalidate|context|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import project_memory as pm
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


def _source_args(args) -> dict:
    return {"path": getattr(args, "source_path", None), "pointer": getattr(args, "pointer", None),
            "quote": getattr(args, "quote", None), "digest": getattr(args, "digest", None)}


def _out(res: dict) -> Outcome:
    return Outcome(result=res, human=res.get("human", ""))


def cmd_add(args) -> Outcome:
    return _out(pm.add(_root(args), args.kind, args.key, args.value, args.statement, _source_args(args), args.by,
                       at=getattr(args, "at", None), valid_from=getattr(args, "valid_from", None), valid_until=getattr(args, "valid_until", None)))


def cmd_propose(args) -> Outcome:
    return _out(pm.propose(_root(args), args.kind, args.key, args.value, args.statement, _source_args(args), getattr(args, "by", None),
                           at=getattr(args, "at", None), valid_from=getattr(args, "valid_from", None), valid_until=getattr(args, "valid_until", None)))


def cmd_accept(args) -> Outcome:
    return _out(pm.accept(_root(args), args.entry, args.by, at=getattr(args, "at", None), source_args=_source_args(args)))


def cmd_list(args) -> Outcome:
    return _out(pm.list_entries(_root(args), kind=getattr(args, "kind", None), status=getattr(args, "status", None), key=getattr(args, "key", None)))


def cmd_show(args) -> Outcome:
    res = pm.show(_root(args), args.entry)
    if res.get("state") == "invalid":
        issues = res.get("issues") or []
        first = issues[0] if issues else {"code": "invalid", "path": "$", "reason": "完整性失败"}
        raise AppError("NF-PMEM-003", message="记忆条目完整性校验失败（invalid）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    return _out(res)


def cmd_search(args) -> Outcome:
    return _out(pm.search_entries(_root(args), args.query, kind=getattr(args, "kind", None), status=getattr(args, "status", None), key=getattr(args, "key", None)))


def cmd_conflict_check(args) -> Outcome:
    return _out(pm.conflict_check(_root(args)))


def cmd_resolve(args) -> Outcome:
    return _out(pm.resolve(_root(args), args.winner, args.by, args.reason, at=getattr(args, "at", None)))


def cmd_refresh(args) -> Outcome:
    return _out(pm.refresh(_root(args), at=getattr(args, "at", None), ref=getattr(args, "entry", None)))


def cmd_revalidate(args) -> Outcome:
    return _out(pm.revalidate(_root(args), args.entry, args.by, at=getattr(args, "at", None), valid_until=getattr(args, "valid_until", None)))


def cmd_context(args) -> Outcome:
    return _out(pm.context(_root(args), getattr(args, "as_of", None)))


def cmd_verify(args) -> Outcome:
    res = pm.verify(_root(args), getattr(args, "entry", None), expect_digest=getattr(args, "expect_digest", None))
    state = res.get("state")
    issues = res.get("issues") or []
    first = issues[0] if issues else {"code": "invalid", "path": "$", "reason": "完整性失败"}
    if state == "invalid":
        raise AppError("NF-PMEM-003", message="记忆校验未通过（invalid）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    if state == "stale":
        raise AppError("NF-PMEM-004", message="记忆条目/存储已 stale：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    return _out(res)

