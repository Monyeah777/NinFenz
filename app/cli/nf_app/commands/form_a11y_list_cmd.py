"""V7-42 form-a11y list CLI：只读列出 root/form-a11y 下全部报告/预览/回执（纯 Python）。"""
from __future__ import annotations

from .. import form_a11y_list as fl
from .common import Outcome


def cmd_list(args) -> Outcome:
    res = fl.list_artifacts(getattr(args, "root", None))
    c = res["counts"]
    lines = [
        "form-a11y list · ok=" + str(res["ok"]).lower() + " · artifacts=" + str(c["artifacts"])
        + " · valid=" + str(c["valid"]) + " · invalid=" + str(c["invalid"]) + " · stale=" + str(c["stale"]),
    ]
    for it in res["items"]:
        lines.append(
            "  " + it["artifact"] + " · " + it["path"] + " · id=" + str(it["id"])
            + " · valid=" + str(it["valid"]).lower() + " · stale=" + str(it["stale"]).lower()
            + ((" · overall=" + it["overall"]) if "overall" in it else "")
        )
        for iss in it["issues"]:
            lines.append("    ! " + iss["code"] + ": " + iss["message"])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))
