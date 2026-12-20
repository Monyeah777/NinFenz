"""V7-05 watch edit/delete CLI：编辑/归档删除 watch 规则（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import watch_admin as wa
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


def cmd_edit(args) -> Outcome:
    watches = getattr(args, "watches", None)
    if watches is None:
        wl = getattr(args, "watch", None) or None
        watches = wl
    res = wa.edit_watch(_root(args), getattr(args, "watch_id", None), name=getattr(args, "name", None),
                        action=getattr(args, "action", None), watches=watches, by=getattr(args, "by", ""),
                        reason=getattr(args, "reason", ""), at=getattr(args, "at", None),
                        confirm=bool(getattr(args, "confirm", False)))
    human = ("watch edit ✓ · " + res["watch_id"] + " · action=" + res["action"]
             + (" · changed=" + ",".join(res["changed_fields"]) if res["changed_fields"] else " · 无变化（未写）")
             + " · written=" + ("true" if res["written"] else "false")
             + " · watch_digest=" + res["watch_digest"] + " · sources=" + ",".join(sorted(res["watch"]["baseline"].keys())))
    return Outcome(result=res, human=human)


def cmd_delete(args) -> Outcome:
    res = wa.delete_watch(_root(args), getattr(args, "watch_id", None), by=getattr(args, "by", ""),
                          reason=getattr(args, "reason", ""), at=getattr(args, "at", None),
                          confirm=bool(getattr(args, "confirm", False)))
    human = ("watch delete ✓ · " + res["watch_id"] + " · 已归档 " + res["archived_path"]
             + " · 活动规则已移除 · watch_digest=" + res["watch_digest"]
             + " · 事件/pending/订单未改")
    return Outcome(result=res, human=human)
