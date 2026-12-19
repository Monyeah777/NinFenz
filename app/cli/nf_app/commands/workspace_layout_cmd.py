"""V7-69 workspace-layout CLI：nf workspace-layout list|show|save|switch|current|resolve|reset-default|verify（纯 Python）。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .. import workspace_layout as wl
from ..canonical import CanonicalError, JsonParseError, loads_strict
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


def _read_json_arg(raw: str, what: str):
    if raw == "-":
        try:
            data = sys.stdin.buffer.read()
        except OSError as exc:
            raise AppError("NF-WLT-002", message=what + " 无法从 stdin 读取：" + str(exc)[:160], path="-") from exc
    else:
        p = Path(raw).expanduser()
        if p.is_symlink() or not p.is_file():
            raise AppError("NF-WLT-002", message=what + " 文件不存在或不是普通文件：" + str(p), path=str(raw))
        try:
            data = p.read_bytes()
        except OSError as exc:
            raise AppError("NF-WLT-002", message=what + " 读取失败：" + str(exc)[:160], path=str(raw)) from exc
    try:
        return loads_strict(data)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        raise AppError("NF-WLT-001", message=what + " 不是合法严格 JSON（禁 BOM/重复键/浮点）：" + str(exc)[:200], path=str(raw)) from exc


def cmd_save(args) -> Outcome:
    definition = _read_json_arg(args.layout_file, "layout") if args.layout_file is not None else None
    res = wl.save_layout(
        _root(args), args.name, source=getattr(args, "from_layout", None), definition=definition,
        at=getattr(args, "at", None), by=getattr(args, "by", None),
    )
    return _out(res, wl.render_operation(res))


def cmd_switch(args) -> Outcome:
    res = wl.switch_layout(_root(args), args.name, at=getattr(args, "at", None))
    return _out(res, wl.render_operation(res))


def cmd_reset_default(args) -> Outcome:
    res = wl.reset_default(_root(args), at=getattr(args, "at", None))
    return _out(res, wl.render_operation(res))


def cmd_list(args) -> Outcome:
    res = wl.list_layouts(_root(args))
    return _out(res, wl.render_list(res))


def cmd_show(args) -> Outcome:
    res = wl.show_layout(_root(args), args.name, expect_digest=getattr(args, "expect_digest", None))
    return _out(res, wl.render_show(res))


def cmd_current(args) -> Outcome:
    res = wl.current_layout(_root(args))
    return _out(res, wl.render_current(res))


def cmd_resolve(args) -> Outcome:
    res = wl.resolve_layout(_root(args), getattr(args, "name", None), getattr(args, "viewport", wl.DEFAULT_VIEWPORT))
    return _out(res, wl.render_resolve(res))


def cmd_verify(args) -> Outcome:
    resolved = None
    label = None
    if getattr(args, "resolved", None) is not None:
        resolved = _read_json_arg(args.resolved, "resolved")
        label = "stdin:resolved" if args.resolved == "-" else args.resolved
    res = wl.verify(
        _root(args), getattr(args, "name", None), expect_digest=getattr(args, "expect_digest", None),
        resolved=resolved, resolved_label=label,
    )
    if res["state"] == "corrupt":
        it = next((x for x in res.get("items", []) if x.get("state") == "corrupt"), {})
        iss = (it.get("issues") or [{}])[0]
        raise AppError(
            "NF-WLT-003",
            message="workspace-layout 校验未通过（corrupt）：" + str(it.get("name")) + " " + str(iss.get("code")) + " @ " + str(iss.get("path")) + " " + str(iss.get("reason")),
            result=res,
        )
    if res["state"] == "stale":
        it = next((x for x in res.get("items", []) if x.get("state") == "stale"), {})
        iss = (it.get("issues") or [{}])[0]
        raise AppError(
            "NF-WLT-004",
            message="workspace-layout 已 stale：" + str(it.get("name")) + " " + str(iss.get("code")) + " @ " + str(iss.get("path")) + " " + str(iss.get("reason")),
            result=res,
        )
    return _out(res, wl.render_verify(res))
