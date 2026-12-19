"""V7-34 长短版派生 CLI：nf length-variant build|list|show|links|impact|reproject|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import length_variant as lv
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


def _target_text(v: dict) -> str:
    return "full" if v["kind"] == "full" else str(v["target"])


def _variant_line(v: dict) -> str:
    links = ",".join(k + "→" + v["links"][k] for k in lv.KINDS if k in v["links"]) or "-"
    head = ("  " + v["id"] + " [" + v["kind"] + "] status=" + v["status"] + " actual=" + str(v["actual"])
            + "/target=" + _target_text(v) + " refs=" + str(len(v["unit_refs"])) + " links=[" + links + "]")
    if v["status"] == "done":
        flat = " ".join(v["text"].split())
        return head + " text=" + (flat[:60] + ("…" if len(flat) > 60 else ""))
    return head + " error=" + v["error"]["code"] + ": " + v["error"]["message"]


def _set_lines(s: dict) -> list[str]:
    lines = ["set " + s["id"] + " · " + s["title"] + " · revision=" + str(s["revision"]) + " · mode=" + s["mode"]
             + " · variants=" + str(s["counts"]["total"]) + " (done=" + str(s["counts"]["done"])
             + " · failed=" + str(s["counts"]["failed"]) + ") · set_digest=" + s["set_digest"]]
    lines.append("source=" + s["source"]["id"] + " · path=" + s["source"]["path"] + " · source_digest="
                 + s["source"]["digest"] + " · targets="
                 + ",".join(t["kind"] + "=" + ("full" if t["kind"] == "full" else str(t["target"])) for t in s["targets"]))
    for v in s["variants"]:
        lines.append(_variant_line(v))
        for r in v["unit_refs"]:
            lines.append("      ref " + r["unit_id"] + " range=" + str(r["range"]) + " excerpted="
                         + str(r["excerpted"]).lower() + " digest=" + r["digest"][:16] + "…")
    return lines


def _build_lines(res: dict) -> list[str]:
    prev = res["previous_revision"]
    revtxt = ("revision " + str(prev) + "→" + str(res["revision"])) if prev is not None else ("revision " + str(res["revision"]))
    lines = ["length-variant " + res["action"] + " ✓ · " + res["set_id"] + " · mode=" + res["mode"]
             + (" · idempotent（内容未变，未写）" if res["idempotent"] else "") + " · " + revtxt
             + " · variants=" + str(res["counts"]["total"]) + " (done=" + str(res["counts"]["done"])
             + " · failed=" + str(res["counts"]["failed"]) + ")"]
    lines.append("recomputed=" + str(res["recomputed"]) + " · preserved=" + str(res["preserved"])
                 + " · affected_ids=" + (",".join(res["affected_ids"]) or "-") + " · set_digest=" + res["set_digest"]
                 + " · path=" + res["path"])
    for f in res["failed_variants"]:
        lines.append("  ✗ failed variant " + f["kind"] + " · " + f["code"] + ": " + f["message"]
                     + "（不编造填充；其他长度仍独立生成）")
    if res["preserved_ids"]:
        lines.append("  preserved variants: " + ", ".join(res["preserved_ids"]))
    for vid in res["affected_ids"]:
        lines.append("  ~ affected: " + vid)
    lines.append("字数口径=非空白 Unicode 码点数；抽取式仅取源 unit 原文切片（空行连接），不新增句子/token；同一 source group 各长度双向 links 见 links 命令")
    return lines


def cmd_build(args) -> Outcome:
    res = lv.build(_root(args), getattr(args, "source", None), targets=getattr(args, "targets", None),
                   confirm=bool(getattr(args, "confirm", False)))
    return Outcome(result=res, human="\n".join(_build_lines(res)))


def cmd_reproject(args) -> Outcome:
    res = lv.reproject(_root(args), getattr(args, "target", None), affected_only=bool(getattr(args, "affected_only", False)),
                       targets=getattr(args, "targets", None), confirm=bool(getattr(args, "confirm", False)),
                       set_id=getattr(args, "set_id", None))
    return Outcome(result=res, human="\n".join(_build_lines(res)))


def cmd_show(args) -> Outcome:
    res = lv.show(_root(args), getattr(args, "target", None), set_id=getattr(args, "set_id", None))
    s = res["set"]
    lines = ["length-variant show · state=" + res["state"]
             + ((" · stale_reasons=" + ",".join(res["stale_reasons"])) if res["stale"] else "")]
    lines += _set_lines(s)
    imp = res["impact"]
    if imp is None:
        lines.append("impact: (源文档缺失，无法计算)")
    else:
        lines.append("impact: stale=" + str(imp["stale"]).lower() + " · affected=" + str(imp["counts"]["affected"])
                     + " · unaffected=" + str(imp["counts"]["unaffected"]) + " · changed_units="
                     + (",".join(imp["changed_unit_ids"]) or "-"))
    lines.append("show_digest=" + res["show_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_links(args) -> Outcome:
    res = lv.links(_root(args), getattr(args, "target", None), set_id=getattr(args, "set_id", None))
    lines = ["length-variant links · " + res["set_id"] + " · state=" + res["state"] + " · variants="
             + str(res["counts"]["variants"]) + " · directed_edges=" + str(res["counts"]["edges"])
             + " · all_bidirectional=" + str(res["all_bidirectional"]).lower()]
    for n in res["nodes"]:
        lines.append("  node " + n["id"] + " [" + n["kind"] + "] status=" + n["status"] + " → "
                     + (", ".join(k + "=" + n["links"][k] for k in lv.KINDS if k in n["links"]) or "(only variant)"))
    for e in res["edges"]:
        lines.append("  edge " + e["from"] + " → " + e["to"] + " (" + e["from_kind"] + "→" + e["to_kind"]
                     + ") bidirectional=" + str(e["bidirectional"]).lower())
    lines.append("links_digest=" + res["links_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_impact(args) -> Outcome:
    res = lv.impact(_root(args), getattr(args, "target", None), set_id=getattr(args, "set_id", None),
                    targets=getattr(args, "targets", None))
    c = res["counts"]
    lines = ["length-variant impact · " + res["set_id"] + " · stale=" + str(res["stale"]).lower()
             + " · source_changed=" + str(res["source_changed"]).lower()
             + " · targets_changed=" + str(res["targets_changed"]).lower()]
    lines.append("affected=" + str(c["affected"]) + " · unaffected=" + str(c["unaffected"])
                 + " · added=" + str(c["added"]) + " · removed=" + str(c["removed"])
                 + " · changed_units=" + (",".join(res["changed_unit_ids"]) or "-"))
    for u in res["changed_units"]:
        lines.append("  unit " + u["kind"] + " " + u["id"] + " · old=" + (u["old_digest"] or "-")
                     + " → new=" + (u["new_digest"] or "-"))
    for a in res["affected"]:
        lines.append("  ~ affected " + a["variant_id"] + " [" + a["kind"] + "] · old=" + (a["old_digest"] or "-")
                     + " → new=" + (a["new_digest"] or "-") + " · status " + str(a["old_status"]) + "→"
                     + str(a["new_status"]) + " · reasons=" + ",".join(a["reasons"]) + " · units="
                     + (",".join(a["changed_unit_ids"]) or "-"))
    if not res["affected"]:
        lines.append("  (no affected variants — set is current with the source/targets)")
    for vid in res["unaffected_ids"]:
        lines.append("  = unaffected " + vid)
    lines.append("old_source_digest=" + res["old_source_digest"] + " · current_source_digest=" + res["current_source_digest"])
    lines.append("impact_digest=" + res["impact_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = lv.list_all(_root(args))
    c = res["counts"]
    lines = ["length-variant list · sets=" + str(c["sets"]) + " · current=" + str(c["current"])
             + " · stale=" + str(c["stale"]) + " · invalid=" + str(c["invalid"])]
    for x in res["sets"]:
        lines.append("  " + x["set_id"] + " · " + x["source_id"] + " · " + x["title"] + " · revision="
                     + str(x["revision"]) + " · " + x["state"]
                     + ((" (" + ",".join(x["stale_reasons"]) + ")") if x["stale_reasons"] else "")
                     + " · variants=" + str(x["counts"]["total"]) + " (done=" + str(x["counts"]["done"])
                     + " · failed=" + str(x["counts"]["failed"]) + ") · affected=" + str(x["affected"])
                     + " · set_digest=" + x["set_digest"])
    for inv in res["invalid"]:
        lines.append("  ✗ invalid " + inv["kind"] + " " + inv["file"] + " · " + inv["message"])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = lv.verify(_root(args), getattr(args, "target", None), set_id=getattr(args, "set_id", None))
    c = res["counts"]
    sc = res["scope"]
    lines = ["length-variant verify ✓ · scope=" + sc["kind"] + ((":" + str(sc["target"])) if sc.get("target") else "")
             + " · sets=" + str(c["sets"]) + " · sources=" + str(c["sources"]) + " · variants=" + str(c["variants"])
             + " (done=" + str(c["done"]) + " · failed=" + str(c["failed"]) + ") · stale=" + str(c["stale"])
             + " · invalid=" + str(c["invalid"])]
    for it in res["items"]:
        lines.append("  " + it["kind"] + " " + it["id"] + " · state=" + it["state"] + " · digest=" + it["digest"][:16] + "…")
    lines.append("checks: " + ", ".join(res["checks"]))
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))
