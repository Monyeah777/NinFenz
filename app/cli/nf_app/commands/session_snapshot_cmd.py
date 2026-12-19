"""V7-68 session-snapshot CLI：nf session-snapshot save|restore|list|show|verify（纯 Python）。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .. import session_snapshot as ss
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
            raise AppError("NF-SSN-001", message=what + " 无法从 stdin 读取：" + str(exc)[:160], fix=ss._FIX["NF-SSN-001"], path="-") from exc
    else:
        p = Path(raw).expanduser()
        if p.is_symlink() or not p.is_file():
            raise AppError("NF-SSN-001", message=what + " 文件不存在或不是普通文件：" + str(p), fix=ss._FIX["NF-SSN-001"], path=str(raw))
        try:
            data = p.read_bytes()
        except OSError as exc:
            raise AppError("NF-SSN-001", message=what + " 读取失败：" + str(exc)[:160], fix=ss._FIX["NF-SSN-001"], path=str(raw)) from exc
    try:
        return loads_strict(data)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        raise AppError("NF-SSN-001", message=what + " 不是合法严格 JSON（禁 BOM/重复键/浮点）：" + str(exc)[:200], fix=ss._FIX["NF-SSN-001"], path=str(raw)) from exc


def _first_item(res: dict, state: str) -> dict:
    for it in res.get("items") or []:
        if it.get("state") == state:
            return it
    items = res.get("items") or []
    return items[0] if items else {}


def cmd_save(args) -> Outcome:
    raw = _read_json_arg(args.scene, "scene")
    res = ss.save(
        _root(args), args.name, raw, at=getattr(args, "at", None),
        overwrite=bool(getattr(args, "overwrite", False)), workspace_id=getattr(args, "workspace_id", None),
    )
    return _out(res, ss.render_operation(res))


def cmd_restore(args) -> Outcome:
    res = ss.restore(
        _root(args), args.name, fallback=getattr(args, "fallback", None),
        expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res, ss.render_restore(res))


def cmd_list(args) -> Outcome:
    res = ss.list_snapshots(_root(args))
    return _out(res, ss.render_list(res))


def cmd_show(args) -> Outcome:
    res = ss.show(_root(args), args.name, expect_digest=getattr(args, "expect_digest", None))
    return _out(res, ss.render_show(res))


def cmd_verify(args) -> Outcome:
    res = ss.verify(_root(args), getattr(args, "name", None), expect_digest=getattr(args, "expect_digest", None))
    if res["state"] == "corrupt":
        it = _first_item(res, "corrupt")
        iss = (it.get("issues") or [{}])[0]
        raise AppError(
            "NF-SSN-003",
            message="session-snapshot 校验未通过（corrupt）：" + str(it.get("name")) + " " + str(iss.get("code")) + " @ " + str(iss.get("path")) + " " + str(iss.get("reason")),
            fix=ss._FIX["NF-SSN-003"], result=res,
        )
    if res["state"] == "stale":
        it = _first_item(res, "stale")
        iss = (it.get("issues") or [{}])[0]
        raise AppError(
            "NF-SSN-004",
            message="session-snapshot 已 stale：" + str(it.get("name")) + " " + str(iss.get("code")) + " @ " + str(iss.get("path")) + " " + str(iss.get("reason")),
            fix=ss._FIX["NF-SSN-004"], result=res,
        )
    return _out(res, ss.render_verify(res))
