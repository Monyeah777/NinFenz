"""V7-09 人读读集（接手包）CLI：nf order-handoff generate|show|verify|export。

全部走 app/cli/nf_app/order_handoff.py 纯 Python 引擎（不新增 Rust op / MCP / Studio 页）。
generate/show/verify 只读零写；export 不带 --out 只读，带 --out 写文件必须显式 --confirm。
"""
from __future__ import annotations

import os
from pathlib import Path

from .. import order_handoff as oh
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


def cmd_generate(args) -> Outcome:
    h = oh.generate_handoff(_root(args), args.order_id)
    return Outcome(result=h, human=oh.render_markdown(h))


def cmd_show(args) -> Outcome:
    res = oh.show_handoff(_root(args), args.order_id)
    return Outcome(result=res, human=res["markdown"])


def cmd_verify(args) -> Outcome:
    ref = getattr(args, "ref", None)
    file_path = getattr(args, "file", None)
    if ref and file_path:
        raise AppError("NF-OCH-006", message="verify 的 ref 与 --file 只能给一个", fix="用 nf order-handoff verify po_... 或 --file <handoff.json>", path="$")
    root = _root(args)
    if file_path is not None:
        res = oh.verify_handoff(root, file_path=file_path)
    elif ref is not None:
        if oh.ORDER_ID_RE.fullmatch(ref):
            res = oh.verify_handoff(root, order_id=ref)
        elif ref.lower().endswith(".json") or Path(ref).is_file():
            res = oh.verify_handoff(root, file_path=ref)
        else:
            raise AppError("NF-OCH-006", message=f"verify 目标必须是 po_... 或 handoff JSON 文件: {ref!r}",
                           fix="用 nf order-handoff verify po_... 或 nf order-handoff verify --file handoff.json", path="$.ref")
    else:
        raise AppError("NF-OCH-006", message="verify 需要订单 id（po_...）或 --file <handoff.json>",
                       fix="用 nf order-handoff verify po_... 或 nf order-handoff verify --file handoff.json", path="$")
    lines = [
        f"verify 接手包：verified={res['verified']} · mode={res['mode']} · order={res['order_id']} · stale={res['stale']}",
        f"handoff_digest={res['handoff_digest']} · order_digest={res['order_digest']} · source_digest={res['source_digest']}",
        f"word_count={res['word_count']} · estimated_read_seconds={res['estimated_read_seconds']} · truncated={res['truncated']} · live_checked={res['live_checked']} · refs_checked={res['refs_checked']}",
        "checks: " + ", ".join(f"{k}={v}" for k, v in res["checks"].items()),
    ]
    if res.get("path"):
        lines.append(f"path: {res['path']}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_export(args) -> Outcome:
    res = oh.export_handoff(_root(args), args.order_id, fmt=getattr(args, "format", "md"),
                            out=getattr(args, "out", None), confirm=bool(getattr(args, "confirm", False)))
    if res["written"]:
        human = (f"已导出接手包 {res['order_id']} · format={res['format']} · {res['bytes']} bytes · "
                 f"word_count={res['word_count']} · estimated_read_seconds={res['estimated_read_seconds']} · truncated={res['truncated']} → {res['out']}")
    else:
        human = res["content"]
    return Outcome(result=res, human=human)
