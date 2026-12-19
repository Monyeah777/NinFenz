"""V7-33 版本矩阵 CLI：nf version-matrix build|list|show|impact|rebuild|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import version_matrix as vm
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


def _grid_lines(m: dict) -> list[str]:
    dims = m["dimensions"]
    by = {c["key"]: c for c in m["cells"]}
    colw = 24
    lines = ["grid (rows=audience × length; cols=language):"]
    lines.append("  " + "audience".ljust(10) + " " + "length".ljust(7) + " | " + " | ".join(lang.ljust(colw) for lang in dims["language"]))
    for aud in dims["audience"]:
        for length in dims["length"]:
            row = []
            for lang in dims["language"]:
                c = by[aud + "|" + lang + "|" + length]
                s = "done" if c["status"] == "done" else "failed:" + c["error"]["code"]
                row.append(s.ljust(colw))
            lines.append("  " + aud.ljust(10) + " " + length.ljust(7) + " | " + " | ".join(row))
    lines.append("rules: audience→select units where audiences includes value; language→use unit.texts[value] verbatim (no translation engine); length→select units where lengths includes value + join (full: blank line; others: newline)")
    lines.append("每格 conditions / depends_on / 摘要（done）或错误（failed）：")
    for c in m["cells"]:
        cond = "; ".join(x["dimension"] + "=" + x["value"] for x in c["conditions"])
        units = ",".join(c["source_unit_ids"]) or "-"
        if c["status"] == "done":
            tail = "text≈" + c["summary"]
        else:
            tail = "error=" + c["error"]["code"] + ": " + c["error"]["message"]
        lines.append("  " + c["key"] + " [" + c["status"] + "] conditions=[" + cond + "] units=" + units + " digest=" + c["cell_digest"][:16] + "… " + tail)
    return lines


def _show_lines(res: dict) -> list[str]:
    m = res["matrix"]
    head = ("version-matrix show · state=" + res["state"] + ((" · stale_reasons=" + ",".join(res["stale_reasons"])) if res["stale"] else "") + " · " + m["id"] + " · " + m["title"] + " · revision=" + str(m["revision"]) + " · mode=" + m["mode"] + " · cells=" + str(m["counts"]["total"]) + " (done=" + str(m["counts"]["done"]) + " · failed=" + str(m["counts"]["failed"]) + ")")
    lines = [head]
    lines.append("source=" + m["source"]["id"] + " · path=" + m["source"]["path"] + " · source_digest=" + m["source"]["digest"] + " · matrix_digest=" + m["matrix_digest"])
    imp = res["impact"]
    if imp is not None:
        units = ",".join(imp["changed_unit_ids"]) or "-"
        lines.append("impact: stale=" + str(imp["stale"]).lower() + " · affected=" + str(imp["counts"]["affected"]) + " · unaffected=" + str(imp["counts"]["unaffected"]) + " · changed_units=" + units)
        for a in imp["affected"]:
            lines.append("  ~ " + a["key"] + " · old=" + str(a["old_digest"])[:16] + " → new=" + str(a["new_digest"])[:16] + " · reasons=" + ",".join(a["reasons"]) + " · units=" + (",".join(a["changed_unit_ids"]) or "-"))
    else:
        lines.append("impact: (源文档缺失，无法计算)")
    lines += _grid_lines(m)
    return lines


def _build_lines(res: dict, show_res: dict | None = None) -> list[str]:
    prev = res["previous_revision"]
    revtxt = ("revision " + str(prev) + "→" + str(res["revision"])) if prev is not None else ("revision " + str(res["revision"]))
    lines = ["version-matrix " + res["action"] + " ✓ · " + res["matrix_id"] + " · mode=" + res["mode"] + (" · idempotent（内容未变，未写）" if res["idempotent"] else "") + " · " + revtxt + " · cells=" + str(res["counts"]["total"]) + " (done=" + str(res["counts"]["done"]) + " · failed=" + str(res["counts"]["failed"]) + ")"]
    lines.append("recomputed=" + str(res["recomputed"]) + " · preserved=" + str(res["preserved"]) + " · affected=" + str(len(res["affected_keys"])) + " · matrix_digest=" + res["matrix_digest"] + " · path=" + res["path"])
    for f in res["failed_cells"]:
        lines.append("  ✗ failed cell " + f["key"] + " · " + f["code"] + ": " + f["message"] + "（仅该格失败，其他格仍独立生成）")
    if res["preserved_keys"]:
        lines.append("  preserved cells: " + ", ".join(res["preserved_keys"]))
    if show_res is not None:
        lines += _grid_lines(show_res["matrix"])
    return lines


def cmd_build(args) -> Outcome:
    root = _root(args)
    res = vm.build(root, getattr(args, "source", None), confirm=bool(getattr(args, "confirm", False)))
    show_res = vm.show(root, res["matrix_id"])
    return Outcome(result=res, human="\n".join(_build_lines(res, show_res)))


def cmd_rebuild(args) -> Outcome:
    root = _root(args)
    res = vm.rebuild(root, getattr(args, "target", None), affected_only=bool(getattr(args, "affected_only", False)), confirm=bool(getattr(args, "confirm", False)), matrix=getattr(args, "matrix", None))
    show_res = vm.show(root, res["matrix_id"])
    return Outcome(result=res, human="\n".join(_build_lines(res, show_res)))


def cmd_show(args) -> Outcome:
    res = vm.show(_root(args), getattr(args, "target", None), matrix=getattr(args, "matrix", None))
    return Outcome(result=res, human="\n".join(_show_lines(res)))


def cmd_impact(args) -> Outcome:
    res = vm.impact(_root(args), getattr(args, "target", None), matrix=getattr(args, "matrix", None))
    c = res["counts"]
    lines = ["version-matrix impact · " + res["matrix_id"] + " · stale=" + str(res["stale"]).lower() + " · source_changed=" + str(res["source_changed"]).lower() + " · dimensions_changed=" + str(res["dimensions_changed"]).lower()]
    lines.append("affected=" + str(c["affected"]) + " · unaffected=" + str(c["unaffected"]) + " · added=" + str(c["added"]) + " · removed=" + str(c["removed"]) + " · changed_units=" + (",".join(res["changed_unit_ids"]) or "-"))
    for u in res["changed_units"]:
        lines.append("  unit " + u["kind"] + " " + u["id"] + " · old=" + (u["old_digest"] or "-") + " → new=" + (u["new_digest"] or "-"))
    for a in res["affected"]:
        lines.append("  ~ affected " + a["key"] + " · old=" + (a["old_digest"] or "-") + " → new=" + (a["new_digest"] or "-") + " · status " + str(a["old_status"]) + "→" + str(a["new_status"]) + " · reasons=" + ",".join(a["reasons"]) + " · units=" + (",".join(a["changed_unit_ids"]) or "-"))
    if not res["affected"]:
        lines.append("  (no affected cells — matrix is current with the source)")
    for k in res["unaffected_keys"]:
        lines.append("  = unaffected " + k)
    lines.append("old_source_digest=" + res["old_source_digest"] + " · current_source_digest=" + res["current_source_digest"])
    lines.append("impact_digest=" + res["impact_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = vm.list_all(_root(args))
    c = res["counts"]
    lines = ["version-matrix list · matrices=" + str(c["matrices"]) + " · current=" + str(c["current"]) + " · stale=" + str(c["stale"]) + " · invalid=" + str(c["invalid"])]
    for x in res["matrices"]:
        detail = ("  " + x["matrix_id"] + " · " + x["source_id"] + " · " + x["title"] + " · revision=" + str(x["revision"]) + " · " + x["state"] + ((" (" + ",".join(x["stale_reasons"]) + ")") if x["stale_reasons"] else "") + " · cells=" + str(x["counts"]["total"]) + " (done=" + str(x["counts"]["done"]) + " · failed=" + str(x["counts"]["failed"]) + ") · affected=" + str(x["affected"]) + " · matrix_digest=" + x["matrix_digest"])
        lines.append(detail)
    for inv in res["invalid"]:
        lines.append("  ✗ invalid " + inv["kind"] + " " + inv["file"] + " · " + inv["message"])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = vm.verify(_root(args), getattr(args, "target", None), matrix=getattr(args, "matrix", None))
    c = res["counts"]
    sc = res["scope"]
    lines = ["version-matrix verify ✓ · scope=" + sc["kind"] + ((":" + str(sc["target"])) if sc.get("target") else "") + " · matrices=" + str(c["matrices"]) + " · sources=" + str(c["sources"]) + " · cells=" + str(c["cells"]) + " (done=" + str(c["done"]) + " · failed=" + str(c["failed"]) + ") · stale=" + str(c["stale"]) + " · invalid=" + str(c["invalid"])]
    for it in res["items"]:
        lines.append("  " + it["kind"] + " " + it["id"] + " · state=" + it["state"] + " · digest=" + it["digest"][:16] + "…")
    lines.append("checks: " + ", ".join(res["checks"]))
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))

