"""V7-64 source-coloring CLI：nf source-coloring create|show|view|list|jump|export|verify（纯 Python）。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .. import source_coloring as sc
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
    res = sc.create(_root(args), input=getattr(args, "input", None))
    human = "source-coloring create id=%s action=%s path=%s coloring_digest=%s" % (res["id"], res["action"], res["path"], res["coloring_digest"])
    return _out(res, human)


def cmd_show(args) -> Outcome:
    res = sc.show(
        _root(args), args.coloring, color=getattr(args, "color", None), no_color=bool(getattr(args, "no_color", False)),
        expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res, sc.human_view(res))


def cmd_list(args) -> Outcome:
    res = sc.list_colorings(_root(args))
    return _out(res, sc.human_list(res))


def cmd_jump(args) -> Outcome:
    res = sc.jump(_root(args), args.coloring, args.span_id, expect_digest=getattr(args, "expect_digest", None))
    return _out(res, sc.human_jump(res))


def cmd_verify(args) -> Outcome:
    res = sc.verify(_root(args), getattr(args, "target", None), expect_digest=getattr(args, "expect_digest", None))
    state = res.get("state")
    first = (res.get("issues") or [{}])[0]
    if state == "invalid":
        raise AppError("NF-SCL-003", message="source-coloring 校验未通过（invalid）：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), fix=sc._FIX["NF-SCL-003"], result=res)
    if state == "stale":
        raise AppError("NF-SCL-004", message="source-coloring 已 stale：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), fix=sc._FIX["NF-SCL-004"], result=res)
    return _out(res, sc.human_verify(res))


def cmd_export(args) -> Outcome:
    fmt = getattr(args, "format", None)
    res = sc.export(
        _root(args), args.coloring,
        with_provenance=bool(getattr(args, "with_provenance", False)),
        without_provenance=bool(getattr(args, "without_provenance", False)),
        fmt=fmt, expect_digest=getattr(args, "expect_digest", None),
    )
    if getattr(args, "json", False):
        return _out(res, "")
    if res["format"] == "json":
        sys.stdout.write(json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    elif res["mode"] == "with-provenance":
        sys.stdout.write(res["html"])
    else:
        sys.stdout.write(res["text"])
    sys.stdout.flush()
    return _out(res, "")
