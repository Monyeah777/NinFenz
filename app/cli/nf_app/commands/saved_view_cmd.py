"""V7-27 保存查询 / 智能视图 CLI：nf saved-view create|list|show|run|pin|unpin|sidebar|verify|resolve（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import saved_view as sv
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


def cmd_create(args) -> Outcome:
    root = _root(args)
    query = sv.read_input_json(getattr(args, "query", None), what="--query")
    res = sv.create(root, getattr(args, "name", None), query, description=getattr(args, "description", None),
                    confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                    at=getattr(args, "at", None))
    v = res["view"]
    head = "视图已存在（幂等，未重写）" if res["already"] else "已保存视图"
    lines = [
        head + " " + v["id"] + " · " + v["name"] + " · view_digest=" + v["view_digest"],
        "path: " + res["view_path"] + " · created=" + v["created"] + " · updated=" + v["updated"] + " · by=" + v["by"],
        "next: nf saved-view run " + v["id"] + "  ·  nf saved-view pin " + v["id"] + " --confirm",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = sv.list_views(root)
    lines = ["保存视图库（只读零写）· total=" + str(res["total"]) + " · invalid=" + str(len(res["invalid"]))]
    for v in res["views"]:
        lines.append("  " + v["id"] + " · " + v["name"] + " · view_digest=" + v["view_digest"][:16]
                     + " · created=" + v["created"] + " · by=" + v["by"])
    for b in res["invalid"]:
        lines.append("  INVALID " + b["file"] + " · " + b["code"] + " · " + b["message"])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = sv.show(root, getattr(args, "target", None))
    v = res["view"]
    lines = [
        "保存视图 " + v["id"] + " · " + v["name"] + " · view_digest=" + v["view_digest"],
        "created=" + v["created"] + " · updated=" + v["updated"] + " · by=" + v["by"]
        + ((" · description=" + v["description"]) if "description" in v else ""),
        "query: " + sv.canonical_bytes(v["query"]).decode("utf-8"),
        "pinned=" + ("true" if res["pinned"] else "false")
        + ((" · pinned_index=" + str(res["pinned_index"])) if res["pinned"] else "")
        + " · sidebar_digest=" + res["sidebar_digest"],
        "show_digest=" + res["show_digest"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_run(args) -> Outcome:
    root = _root(args)
    res = sv.run(root, getattr(args, "target", None),
                 expect_view_digest=getattr(args, "expect_view_digest", None),
                 expect_dataset_digest=getattr(args, "expect_dataset_digest", None))
    lines = [
        "视图求值（实时，不缓存）· " + res["view_id"] + " · " + res["view_name"]
        + " · total=" + str(res["total"]) + " / dataset_count=" + str(res["dataset_count"]),
        "view_digest=" + res["view_digest"] + " · dataset_digest=" + res["dataset_digest"],
        "result_digest=" + res["result_digest"],
    ]
    for it in res["items"]:
        lines.append("  ✓ " + it["id"] + " (" + it["kind"] + ") · " + it["object_ref"] + " · "
                     + it["path"] + " " + it["pointer"] + " · digest=" + it["digest"][:16])
    if not res["items"]:
        lines.append("  （空匹配：当前数据集没有 item 满足全部条件）")
    lines.append("next: nf saved-view resolve <object_ref> 可跳到实际 item；--json 取完整 explain")
    return Outcome(result=res, human="\n".join(lines))


def _pin_outcome(res: dict) -> Outcome:
    verb = "已固定到侧栏" if res["action"] == "pin" else "已从侧栏移除"
    if res["already"]:
        verb = "已在目标状态（幂等，未重写侧栏）"
    lines = [
        verb + " · " + res["view_id"] + " · " + res["view_name"] + " · action=" + res["action"],
        "pinned=[" + ", ".join(res["pinned"]) + "] · sidebar_digest=" + res["sidebar_digest"],
        "sidebar: " + res["sidebar_path"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_pin(args) -> Outcome:
    root = _root(args)
    res = sv.pin(root, getattr(args, "target", None), confirm=bool(getattr(args, "confirm", False)),
                 expect_sidebar_digest=getattr(args, "expect_sidebar_digest", None))
    return _pin_outcome(res)


def cmd_unpin(args) -> Outcome:
    root = _root(args)
    res = sv.unpin(root, getattr(args, "target", None), confirm=bool(getattr(args, "confirm", False)),
                   expect_sidebar_digest=getattr(args, "expect_sidebar_digest", None))
    return _pin_outcome(res)


def cmd_sidebar(args) -> Outcome:
    root = _root(args)
    res = sv.sidebar_view(root)
    lines = ["侧栏固定视图（顺序即 pinned 数组顺序）· count=" + str(res["count"])
             + " · sidebar_digest=" + res["sidebar_digest"]]
    for e in res["entries"]:
        lines.append("  #" + str(e["index"]) + " " + e["id"] + " · " + e["name"] + " · view_digest=" + e["view_digest"][:16])
    lines.append("show_digest=" + res["show_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_resolve(args) -> Outcome:
    root = _root(args)
    res = sv.resolve(root, getattr(args, "target", None), pointer=getattr(args, "pointer", "$"))
    item = res["item"]
    lines = [
        "解析成功 ✓ " + res["object_ref"] + " → " + res["path"] + " " + res["pointer"],
        "digest=" + res["digest"] + " · dataset_digest=" + res["dataset_digest"],
        "item: id=" + item["id"] + " · kind=" + item["kind"] + " · title=" + item["title"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    raw = getattr(args, "result", None)
    result_obj = sv.read_input_json(raw, what="--result") if raw is not None else None
    res = sv.verify(root, getattr(args, "target", None), result=result_obj)
    c = res["counts"]
    lines = [
        "verify 通过 ✓ · scope=" + res["scope"]["kind"] + ((":" + str(res["scope"]["id"])) if res["scope"]["id"] else "")
        + " · views=" + str(c["views"]) + " · items=" + str(c["items"]) + " · pinned=" + str(c["pinned"])
        + " · result_items=" + str(c["result_items"]),
        "dataset_digest=" + res["dataset_digest"] + " · verify_digest=" + res["verify_digest"],
    ]
    for r in res["runs"]:
        lines.append("  run " + r["view_id"] + " · " + r["view_name"] + " · total=" + str(r["total"])
                     + " · result_digest=" + r["result_digest"])
    for x in res["resolved"]:
        lines.append("  resolved ✓ " + x["object_ref"] + " · " + x["path"] + " " + x["pointer"] + " · digest=" + x["digest"][:16])
    if res["result"] is not None:
        lines.append("result: view_id=" + res["result"]["view_id"] + " · result_digest=" + res["result"]["result_digest"])
    return Outcome(result=res, human="\n".join(lines))
