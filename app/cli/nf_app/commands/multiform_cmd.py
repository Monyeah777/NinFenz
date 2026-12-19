"""V7-36 多形互链 CLI：nf multiform build|show|links|trace|graph|check|verify|list（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import multiform as mf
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


def _map_arg(args) -> str | None:
    opt = getattr(args, "map_id", None)
    pos = getattr(args, "map_pos", None)
    if opt is not None and pos is not None:
        from ..errors import AppError
        raise AppError("NF-MFM-001", message="map 只能以位置参数或 --map 给出其一", path="$.map")
    return opt if opt is not None else pos


def _broken_lines(broken: list[dict]) -> list[str]:
    lines = []
    for b in broken:
        lines.append("  ! broken " + b["reason"] + " · unit=" + str(b["unit_id"] or "-")
                     + " · item=" + str(b["item_id"] or "-") + " · path=" + str(b["path"] or "-")
                     + " · affected=" + ",".join(b["affected_items"]))
    return lines


def cmd_build(args) -> Outcome:
    res = mf.build(_root(args), getattr(args, "source", None), confirm=bool(getattr(args, "confirm", False)))
    human = ("multiform build ✓ · " + res["source_id"] + " → " + res["map_id"]
             + (" · idempotent（已存在且等价，未写）" if res["idempotent"] else " · 已写 " + res["path"])
             + " · units=" + str(res["counts"]["units"]) + " · items=" + str(res["counts"]["items"])
             + "(long=" + str(res["counts"]["long"]) + ",card=" + str(res["counts"]["card"])
             + ",qa=" + str(res["counts"]["qa"]) + ") · links=" + str(res["counts"]["links"])
             + " · map_digest=" + res["map_digest"])
    return Outcome(result=res, human=human)


def cmd_show(args) -> Outcome:
    res = mf.show(_root(args), _map_arg(args))
    c = res["counts"]
    lines = ["multiform show · map=" + res["map_id"] + " · source=" + res["source_id"] + " (" + res["title"] + ")"
             + " · state=" + res["state"]
             + ((" · stale_reasons=" + ",".join(res["stale_reasons"])) if res["stale_reasons"] else ""),
             "units=" + str(c["units"]) + " · items=" + str(c["items"]) + " (long=" + str(c["long"]) + ",card="
             + str(c["card"]) + ",qa=" + str(c["qa"]) + ") · links=" + str(c["links"])
             + " · map_digest=" + res["map_digest"]]
    for u in res["units"]:
        r = u["ref"]
        lines.append("unit " + u["id"] + " · " + r["path"] + " " + r["pointer"] + " · digest=" + r["digest"][:16] + "…")
        lines.append("  " + u["paragraph"].replace("\n", "\\n"))
    for it in res["items"]:
        head = it["question"] if it["form"] == "qa" else it["title"]
        body = ("Q: " + it["question"] + " | A: " + it["answer"]) if it["form"] == "qa" else it["text"]
        lines.append("  [" + it["form"] + "] " + it["id"] + " · " + head + " · projects=" + ",".join(it["projects"]))
        lines.append("    " + body.replace("\n", "\\n")[:160])
    lines += _broken_lines(res["broken_links"])
    if res["broken_links"]:
        lines.append("affected_items: " + ",".join(res["affected_items"]))
    lines.append("show_digest=" + res["show_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_links(args) -> Outcome:
    res = mf.links(_root(args), getattr(args, "target", None), _map_arg(args))
    c = res["counts"]
    lines = ["multiform links · target=" + res["target"] + " [" + res["target_kind"] + "] · map=" + res["map_id"]
             + " · state=" + res["state"] + " · forms: long=" + str(c["long"]) + " card=" + str(c["card"])
             + " qa=" + str(c["qa"]) + " total=" + str(c["total"])]
    for uv in res["units"]:
        r = uv["ref"]
        lines.append("source unit " + uv["id"] + " · " + r["status"] + " · " + r["path"] + " " + r["pointer"]
                     + " · digest=" + r["digest"][:16] + "…")
        lines.append("  " + uv["paragraph"].replace("\n", "\\n"))
    for v in res["items"]:
        sr = v["source_ref"]
        lines.append("  " + ("* " if v["is_self"] else "- ") + "[" + v["form"] + "] " + v["id"]
                     + " · link=" + v["link_status"] + " · source_ref=" + sr["status"] + " " + sr["path"] + " "
                     + sr["pointer"] + " · digest=" + sr["digest"][:16] + "…")
    for l in res["links"]:
        lines.append("  link " + l["from"] + " ↔ " + l["to"] + " · unit=" + l["unit_id"]
                     + " · cross_form=" + str(l["cross_form"]).lower())
    for b in res["broken_links"]:
        lines.append("  ! broken " + b["reason"] + " · path=" + str(b["path"] or "-") + " · unit=" + str(b["unit_id"] or "-")
                     + " · affected=" + ",".join(b["affected_items"]))
    lines.append("links_digest=" + res["links_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_trace(args) -> Outcome:
    res = mf.trace(_root(args), getattr(args, "item", None), _map_arg(args))
    lines = ["multiform trace · item=" + res["item_id"] + " · map=" + res["map_id"] + " · state=" + res["state"]]
    for s in res["steps"]:
        if s["step"] == "item":
            lines.append("step 1 item → " + s["item_id"] + " [" + res["start"]["form"] + "]")
        elif s["step"] == "unit":
            lines.append("step 2 unit → " + s["unit_id"])
        elif s["step"] == "other_forms":
            lines.append("step 3 other_forms → long=" + ",".join(s["forms"]["long"]) + " card="
                         + ",".join(s["forms"]["card"]) + " qa=" + ",".join(s["forms"]["qa"]))
        else:
            lines.append("step 4 return → " + s["item_id"])
    for p in res["return_paths"]:
        lines.append("  path " + " → ".join(p["path"]) + " · closed=" + str(p["closed"]).lower()
                     + " · forward=" + str(p["forward_edge"]).lower() + " · reverse=" + str(p["reverse_edge"]).lower())
    for b in res["broken_links"]:
        lines.append("  ! broken " + b["reason"] + " · path=" + str(b["path"] or "-") + " · affected="
                     + ",".join(b["affected_items"]))
    lines.append("trace_digest=" + res["trace_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_graph(args) -> Outcome:
    res = mf.graph(_root(args), _map_arg(args))
    lines = ["multiform graph · map=" + res["map_id"] + " · source=" + res["source_id"] + " · state=" + res["state"]
             + " · nodes=" + str(len(res["nodes"])) + " · edges=" + str(len(res["edges"]))]
    for p in res["projections"]:
        lines.append("  " + p["unit_id"] + " → long=[" + ",".join(p["forms"]["long"]) + "] card=["
                     + ",".join(p["forms"]["card"]) + "] qa=[" + ",".join(p["forms"]["qa"]) + "] · ref="
                     + p["ref"]["status"])
    lines.append("graph_digest=" + res["graph_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_check(args) -> Outcome:
    res = mf.check(_root(args), _map_arg(args))
    lines = ["multiform check ✓ · state=" + res["state"] + " · scope=" + res["scope"]["kind"]
             + ((":" + str(res["scope"]["map_id"])) if res["scope"].get("map_id") else "")
             + " · maps=" + str(len(res["maps"])) + " · broken=0 · stale=0"]
    lines.append("check_digest=" + res["check_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = mf.verify(_root(args), _map_arg(args))
    c = res["counts"]
    lines = ["multiform verify ✓ · scope=" + res["scope"]["kind"]
             + ((":" + str(res["scope"]["map_id"])) if res["scope"].get("map_id") else "")
             + " · maps=" + str(c["maps"]) + " · sources=" + str(c["sources"]) + " · units=" + str(c["units"])
             + " · items=" + str(c["items"]) + " · long=" + str(c["long"]) + " · card=" + str(c["card"])
             + " · qa=" + str(c["qa"]) + " · links=" + str(c["links"]) + " · broken=" + str(c["broken"])
             + " · stale=" + str(c["stale"])]
    for it in res["items"]:
        lines.append("  " + it["kind"] + " " + it["id"] + " · state=" + it["state"] + " · digest=" + it["digest"][:16] + "…")
    lines.append("checks: " + ", ".join(res["checks"]))
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = mf.list_multiform(_root(args))
    c = res["counts"]
    lines = ["multiform list · maps=" + str(c["maps"]) + " · sources=" + str(c["sources"]) + " · items="
             + str(c["items"]) + " · invalid=" + str(len(res["invalid"]))]
    for m in res["maps"]:
        lines.append("  map " + m["map_id"] + " · source=" + str(m["source_id"]) + " · state=" + m["state"]
                     + " · valid=" + str(m["valid"]).lower()
                     + ((" · items=" + str(m["counts"]["items"])) if m["counts"] else "")
                     + ((" · broken=" + str(m["broken_count"])) if m["broken_count"] else ""))
    for s in res["sources"]:
        lines.append("  source " + s["id"] + " · paragraphs=" + str(s["paragraphs"]) + " · digest=" + s["raw_digest"][:16] + "…")
    for it in res["items"]:
        lines.append("  item [" + it["form"] + "] " + it["id"] + " · projects=" + ",".join(it["projects"]))
    for iv in res["invalid"]:
        lines.append("  invalid " + iv["path"] + " · " + iv["code"] + " · " + iv["message"][:120])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))
