"""V7-10 生产单时间线 CLI：nf order-timeline show|verify。

全部走 app/cli/nf_app/order_timeline.py 纯 Python 引擎；没有任何写入命令/写入参数。
show 只读返回 nf-order-timeline/1；verify 只读校验（live 或 --file 快照；stale/tamper fail-closed）。
"""
from __future__ import annotations

import os
from pathlib import Path

from .. import order_timeline as ot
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


def _filters(args) -> dict:
    return {"kinds": getattr(args, "kind", None), "failed": bool(getattr(args, "failed", False)),
            "delivered": bool(getattr(args, "delivered", False))}


def cmd_show(args) -> Outcome:
    f = _filters(args)
    doc = ot.show_timeline(_root(args), args.order_id, kinds=f["kinds"], failed=f["failed"], delivered=f["delivered"])
    return Outcome(result=doc, human=ot.render_human(doc))


def cmd_verify(args) -> Outcome:
    ref = getattr(args, "ref", None)
    file_path = getattr(args, "file", None)
    if ref and file_path:
        raise AppError("NF-OTL-005", message="verify 的 ref 与 --file 只能给一个",
                       fix="用 nf order-timeline verify po_... 或 --file <timeline.json>", path="$")
    root = _root(args)
    f = _filters(args)
    if file_path is not None:
        res = ot.verify_timeline(root, file_path=file_path, **f)
    elif ref is not None:
        if ot.ORDER_ID_RE.fullmatch(ref):
            res = ot.verify_timeline(root, order_id=ref, **f)
        elif ref.lower().endswith(".json") or Path(ref).is_file():
            res = ot.verify_timeline(root, file_path=ref, **f)
        else:
            raise AppError("NF-OTL-005", message=f"verify 目标必须是 po_... 或 timeline JSON 文件: {ref!r}",
                           fix="用 nf order-timeline verify po_... 或 verify --file timeline.json", path="$.ref")
    else:
        raise AppError("NF-OTL-005", message="verify 需要订单 id（po_...）或 --file <timeline.json>",
                       fix="用 nf order-timeline verify po_... 或 verify --file timeline.json", path="$")
    lines = [
        f"verify 时间线：verified={res['verified']} · mode={res['mode']} · order={res['order_id']} · stale={res['stale']}",
        f"timeline_digest={res['timeline_digest']} · refs_checked={res['refs_checked']} · sources_checked={res['sources_checked']}",
        "checks: " + ", ".join(f"{k}={v}" for k, v in res["checks"].items()),
    ]
    if res.get("path"):
        lines.append(f"path: {res['path']}")
    return Outcome(result=res, human="\n".join(lines))
