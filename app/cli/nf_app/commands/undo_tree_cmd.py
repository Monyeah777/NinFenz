"""V7-67 undo-tree CLI：nf undo-tree init|commit|undo|redo|goto|show|tree|branches|list|verify（纯 Python）。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .. import undo_tree as ut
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
            raise AppError("NF-UTR-002", message=what + " 无法从 stdin 读取：" + str(exc)[:160], fix=ut._FIX["NF-UTR-002"], path="-") from exc
    else:
        p = Path(raw).expanduser()
        if p.is_symlink() or not p.is_file():
            raise AppError("NF-UTR-002", message=what + " 文件不存在或不是普通文件：" + str(p), fix=ut._FIX["NF-UTR-002"], path=str(raw))
        try:
            data = p.read_bytes()
        except OSError as exc:
            raise AppError("NF-UTR-002", message=what + " 读取失败：" + str(exc)[:160], fix=ut._FIX["NF-UTR-002"], path=str(raw)) from exc
    try:
        return loads_strict(data)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        raise AppError("NF-UTR-002", message=what + " 不是合法严格 JSON（禁 BOM/重复键/浮点）：" + str(exc)[:200], fix=ut._FIX["NF-UTR-002"], path=str(raw)) from exc


def cmd_init(args) -> Outcome:
    state = _read_json_arg(args.state, "state")
    res = ut.init(_root(args), args.title, state, at=getattr(args, "at", None))
    return _out(res, ut.render_operation(res))


def cmd_commit(args) -> Outcome:
    raw = _read_json_arg(args.changes, "changes")
    if isinstance(raw, dict) and "changes" in raw:
        raw = raw["changes"]
    res = ut.commit(
        _root(args), args.tree, args.kind, args.actor, args.label, raw,
        at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res, ut.render_operation(res))


def cmd_undo(args) -> Outcome:
    res = ut.undo(_root(args), args.tree, at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None))
    return _out(res, ut.render_operation(res))


def cmd_redo(args) -> Outcome:
    res = ut.redo(_root(args), args.tree, child=getattr(args, "child", None), at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None))
    return _out(res, ut.render_operation(res))


def cmd_goto(args) -> Outcome:
    res = ut.goto(_root(args), args.tree, args.node, at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None))
    return _out(res, ut.render_operation(res))


def cmd_show(args) -> Outcome:
    res = ut.show(_root(args), args.tree, expect_digest=getattr(args, "expect_digest", None))
    return _out(res, ut.render_show(res))


def cmd_tree(args) -> Outcome:
    res = ut.tree(_root(args), args.tree, expect_digest=getattr(args, "expect_digest", None))
    return _out(res, ut.render_tree(res))


def cmd_branches(args) -> Outcome:
    res = ut.branches(_root(args), args.tree, expect_digest=getattr(args, "expect_digest", None))
    return _out(res, ut.render_branches(res))


def cmd_list(args) -> Outcome:
    res = ut.list_trees(_root(args))
    return _out(res, ut.render_list(res))


def cmd_verify(args) -> Outcome:
    res = ut.verify(_root(args), getattr(args, "tree", None), expect_digest=getattr(args, "expect_digest", None))
    state = res.get("state")
    if state == "invalid":
        first = (res.get("issues") or [{}])[0]
        raise AppError("NF-UTR-003", message="undo-tree 校验未通过（invalid）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), fix=ut._FIX["NF-UTR-003"], result=res)
    if state == "stale":
        first = (res.get("issues") or [{}])[0]
        raise AppError("NF-UTR-004", message="undo-tree 已 stale：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), fix=ut._FIX["NF-UTR-004"], result=res)
    return _out(res, ut.render_verify(res))
