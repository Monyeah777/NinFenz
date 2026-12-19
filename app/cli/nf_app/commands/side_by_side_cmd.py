"""V7-70 side-by-side CLI：nf side-by-side create|show|view|scroll|jump|verify|list（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import side_by_side as sb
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
    res = sb.create(
        _root(args), args.left, args.right, left_kind=getattr(args, "left_kind", "doc"),
        right_kind=getattr(args, "right_kind", "doc"), left_label=getattr(args, "left_label", None),
        right_label=getattr(args, "right_label", None), by=getattr(args, "by", None), at=getattr(args, "at", None),
    )
    return _out(res, sb.render_operation(res))


def cmd_show(args) -> Outcome:
    res = sb.show(_root(args), args.view, expect_digest=getattr(args, "expect_digest", None))
    return _out(res, res["human"] + sb.NL + "show_digest=" + res["show_digest"])


def cmd_view(args) -> Outcome:
    res = sb.view(
        _root(args), args.view, offset=getattr(args, "offset", None), limit=getattr(args, "limit", None),
        all_rows=bool(getattr(args, "all", False)), expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res, res["human"])


def cmd_scroll(args) -> Outcome:
    res = sb.scroll(
        _root(args), args.view, to_row=getattr(args, "to_row", None), offset=getattr(args, "offset", None),
        ratio=getattr(args, "ratio", None), expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res, res["human"])


def cmd_jump(args) -> Outcome:
    res = sb.jump(_root(args), args.view, args.row, args.side, expect_digest=getattr(args, "expect_digest", None))
    return _out(res, res["human"])


def cmd_verify(args) -> Outcome:
    res = sb.verify(_root(args), getattr(args, "view", None), expect_digest=getattr(args, "expect_digest", None))
    human = sb.render_verify(res)
    if res["state"] == "invalid":
        first = next(((it, i) for it in res["items"] for i in it["issues"] if i["kind"] == "integrity"), (None, {}))
        msg = "side-by-side 校验未通过（invalid/被篡改）：" + (("[%s] %s @ %s %s" % (first[1].get("code"), first[1].get("message"), first[1].get("path") or "", first[0]["path"] if first[0] else "")) if first[1] else "完整性校验失败")
        raise AppError("NF-SBS-003", message=msg, result=res)
    if res["state"] == "stale":
        first = next(((it, i) for it in res["items"] for i in it["issues"] if i["kind"] == "stale"), (None, {}))
        msg = "side-by-side 已 stale：来源变化/缺失或 --expect-digest 不符 — " + (("[%s] %s @ %s %s" % (first[1].get("code"), first[1].get("message"), first[1].get("path") or "", first[0]["path"] if first[0] else "")) if first[1] else "stale")
        raise AppError("NF-SBS-004", message=msg, result=res)
    return _out(res, human)


def cmd_list(args) -> Outcome:
    res = sb.list_views(_root(args))
    return _out(res, sb.render_list(res))
