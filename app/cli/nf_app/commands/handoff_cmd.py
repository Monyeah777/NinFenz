"""V7-61 AI 交接续跑 CLI：nf handoff export|show|list|brief|import|accept|resume|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import handoff_pack as hp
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


def _parse_attaches(items) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for item in items or []:
        if not isinstance(item, str) or "=" not in item:
            raise AppError("NF-HND-001", message="--attach 必须形如 ROLE=PATH（如 clarification_context=repo/context.json）；实际 %r" % (item,), fix=hp._FIX["NF-HND-001"])
        role, _, pth = item.partition("=")
        out.append((role.strip(), pth.strip()))
    return out


def cmd_export(args) -> Outcome:
    res = hp.export_pack(
        _root(args), args.chain, args.out,
        by=getattr(args, "by", None) or "agent:relay",
        at=getattr(args, "at", None),
        attachments=_parse_attaches(getattr(args, "attach", None)),
    )
    return _out(res)


def cmd_show(args) -> Outcome:
    return _out(hp.show(_root(args), args.target, expect_digest=getattr(args, "expect_digest", None)))


def cmd_list(args) -> Outcome:
    res = hp.list_handoffs(_root(args))
    return Outcome(result=res, human=res.get("human", ""))


def cmd_brief(args) -> Outcome:
    return _out(hp.brief(_root(args), args.target, expect_digest=getattr(args, "expect_digest", None)))


def cmd_import(args) -> Outcome:
    res = hp.import_pack(args.pack, _root(args), at=getattr(args, "at", None), by=getattr(args, "by", None))
    return _out(res)


def cmd_accept(args) -> Outcome:
    res = hp.accept(
        _root(args), args.handoff,
        confirm=bool(getattr(args, "confirm", False)),
        by=getattr(args, "by", None), reason=getattr(args, "reason", None),
        at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res)


def cmd_resume(args) -> Outcome:
    res = hp.resume(
        _root(args), args.handoff,
        step_ref=getattr(args, "step_ref", None),
        at=getattr(args, "at", None), by=getattr(args, "by", None),
        expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res)


def cmd_verify(args) -> Outcome:
    res = hp.verify(_root(args), args.target, expect_digest=getattr(args, "expect_digest", None))
    state = res.get("state")
    first = (res.get("issues") or [{}])[0]
    if state == "invalid":
        raise AppError("NF-HND-003", message="handoff 校验未通过（invalid）：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), fix=hp._FIX["NF-HND-003"], result=res)
    if state == "stale":
        raise AppError("NF-HND-004", message="handoff 已 stale：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), fix=hp._FIX["NF-HND-004"], result=res)
    return Outcome(result=res, human=res.get("human", ""))
