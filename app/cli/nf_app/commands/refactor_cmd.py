"""V7-26 引用重构（重命名/重编号）CLI：nf refactor preview|apply|show|list|undo|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import refactor as rf
from .common import Outcome

_HEX64 = rf.HEX64_RE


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


def cmd_preview(args) -> Outcome:
    root = _root(args)
    plan = rf.preview(root, getattr(args, "kind", None), getattr(args, "old", None), getattr(args, "new", None))
    s = plan["summary"]
    lines = [
        "引用重构预览（只读零写）· kind=" + plan["kind"] + " · " + plan["old"] + " → " + plan["new"],
        "plan_id=" + plan["id"] + " · plan_digest=" + plan["plan_digest"],
        "root_digest=" + plan["root_digest"],
        "targets=" + str(s["targets"]) + " · occurrences=" + str(s["occurrences"])
        + " · definition_refs=" + str(s["definition_refs"]) + " · indexes=" + str(s["indexes"])
        + " · external=" + str(s["external"]) + " · broken=" + str(s["broken"]),
    ]
    for t in plan["targets"]:
        lines.append("  " + t["path"] + " · occurrences=" + str(len(t["occurrences"]))
                     + " · before=" + t["before_digest"][:16] + " → after=" + t["after_digest"][:16])
        for o in t["occurrences"]:
            lines.append("    " + o["role"] + " " + o["pointer"] + ": " + o["old"] + " → " + o["new"])
    for e in plan["external"]:
        lines.append("  EXTERNAL " + e["path"] + " " + e["pointer"] + " · " + e["url"])
    for b in plan["broken"]:
        lines.append("  BROKEN " + b["path"] + " " + b["pointer"] + " · kind=" + b["kind"]
                     + " · from=" + b["from"] + " · target=" + b["target"])
    lines.append("next: 保存本 JSON 为 plan.json 后 nf refactor apply --plan plan.json --confirm --by WHO --reason WHY")
    return Outcome(result=plan, human="\n".join(lines))


def cmd_apply(args) -> Outcome:
    root = _root(args)
    raw = getattr(args, "plan", None)
    plan = None
    if raw is not None:
        if isinstance(raw, str) and _HEX64.fullmatch(raw):
            plan = raw
        else:
            plan = rf.read_input_json(raw, what="--plan")
    res = rf.apply(root, plan, kind=getattr(args, "kind", None), old=getattr(args, "old", None),
                   new=getattr(args, "new", None), confirm=bool(getattr(args, "confirm", False)),
                   by=getattr(args, "by", None), reason=getattr(args, "reason", None), at=getattr(args, "at", None))
    r = res["receipt"]
    lines = [
        "已应用引用重构 " + r["plan_id"] + " · " + r["kind"] + " · " + r["old"] + " → " + r["new"],
        "occurrences=" + str(res["occurrences"]) + " · targets=" + str(len(res["targets"]))
        + " · result_digest=" + res["result_digest"],
        "receipt: " + res["receipt_path"] + " · receipt_id=" + res["receipt_id"]
        + " · receipt_digest=" + res["receipt_digest"],
        "plan archive: " + res["plan_path"],
        "by=" + r["by"] + " · at=" + r["at"] + " · reason=" + r["reason"],
        "next: nf refactor show " + res["receipt_id"] + " 或 nf refactor undo " + res["receipt_id"] + " --confirm",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = rf.show(root, getattr(args, "target", None))
    obj = res["plan"] or res["receipt"]
    lines = [
        "引用重构 " + res["target_kind"] + " " + res["target"] + " · status=" + res["status"],
        "current_tree_digest=" + res["current_tree_digest"],
    ]
    if res["plan"] is not None:
        p = res["plan"]
        lines.append("plan: " + p["kind"] + " · " + p["old"] + " → " + p["new"] + " · targets=" + str(p["summary"]["targets"])
                     + " · occurrences=" + str(p["summary"]["occurrences"]) + " · plan_digest=" + p["plan_digest"])
    if res["receipt"] is not None:
        r = res["receipt"]
        lines.append("receipt: " + r["id"] + " · by=" + r["by"] + " · at=" + r["at"] + " · reason=" + r["reason"]
                     + " · receipt_digest=" + r["receipt_digest"])
    if res["undo"] is not None:
        u = res["undo"]
        lines.append("undo: " + u["id"] + " · by=" + u["by"] + " · at=" + u["at"]
                     + " · undo_digest=" + u["undo_digest"] + " · 已恢复 pre_state 精确字节")
    lines.append("show_digest=" + res["show_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = rf.list_all(root)
    c = res["counts"]
    lines = ["引用重构库（只读零写）· docs=" + str(c["docs"]) + " · plans=" + str(c["plans"])
             + " · receipts=" + str(c["receipts"]) + " · undos=" + str(c["undos"]) + " · invalid=" + str(c["invalid"])]
    for d in res["docs"]:
        lines.append("  doc " + d["path"] + " · " + d["title"] + " · topics=" + str(d["topics"]))
    for p in res["plans"]:
        lines.append("  plan " + p["id"] + " · " + p["kind"] + " " + p["old"] + " → " + p["new"]
                     + " · targets=" + str(p["targets"]) + " · occurrences=" + str(p["occurrences"]))
    for r in res["receipts"]:
        lines.append("  receipt " + r["id"] + " · plan " + r["plan_id"] + " · status=" + r["status"]
                     + " · by=" + r["by"] + " · at=" + r["at"])
    for u in res["undos"]:
        lines.append("  undo " + u["id"] + " · receipt " + u["receipt_id"] + " · by=" + u["by"] + " · at=" + u["at"])
    for b in res["invalid"]:
        lines.append("  invalid " + b["file"] + " · " + b["code"] + " · " + b["message"])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_undo(args) -> Outcome:
    root = _root(args)
    res = rf.undo(root, getattr(args, "target", None), confirm=bool(getattr(args, "confirm", False)),
                  by=getattr(args, "by", None), at=getattr(args, "at", None), reason=getattr(args, "reason", None),
                  expect_receipt_digest=getattr(args, "expect_receipt_digest", None))
    u = res["undo"]
    lines = [
        "已撤销引用重构 · receipt " + res["receipt_id"] + " → 恢复应用前内容树精确字节",
        "restored_tree_digest=" + res["restored_tree_digest"] + " · restored_files=" + str(res["restored_files"]),
        "undo: " + res["undo_path"] + " · undo_id=" + res["undo_id"] + " · undo_digest=" + res["undo_digest"],
        "receipt_digest=" + res["receipt_digest"] + "（receipt/plan/undo 记录保留可追）",
        "by=" + u["by"] + " · at=" + u["at"] + " · reason=" + (u["reason"] or "（无）"),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    res = rf.verify(root, getattr(args, "target", None))
    c = res["counts"]
    lines = ["verify 通过 · scope=" + res["scope"]["kind"] + ((":" + str(res["scope"]["id"])) if res["scope"]["id"] else "")
             + " · docs=" + str(c["docs"]) + " · plans=" + str(c["plans"]) + " · receipts=" + str(c["receipts"])
             + " · undos=" + str(c["undos"]) + " · applied=" + str(c["applied"]) + " · undone=" + str(c["undone"]),
             "verify_digest=" + res["verify_digest"]]
    return Outcome(result=res, human="\n".join(lines))
