"""V7-29 术语替换影响预检 CLI：nf term-change preview|apply|show|list|undo|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import term_change as tc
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


def _loc(o: dict) -> str:
    r = o["range"]
    return o["path"] + " L" + str(r["line"]) + ":" + str(r["column"]) + "-" + str(r["end_line"]) + ":" + str(r["end_column"])


def cmd_preview(args) -> Outcome:
    root = _root(args)
    plan = tc.preview(root, getattr(args, "old", None), getattr(args, "new", None))
    s = plan["summary"]
    lines = [
        "term-change preview · " + plan["old_term"] + " → " + plan["new_term"]
        + " · docs=" + str(s["docs"]) + " · occurrences=" + str(s["occurrences"])
        + " · replaceable=" + str(s["replaceable"]) + " · protected=" + str(s["protected"]),
    ]
    for o in plan["occurrences"]:
        if o["classification"] == "protected":
            lines.append("  ⊘ " + o["id"] + " " + _loc(o) + " · protected(" + o["protected_kind"] + ") · 不改 · " + o["reason"])
        else:
            lines.append("  • " + o["id"] + " " + _loc(o) + " · replaceable · 「" + o["before"] + "」→「" + o["after"] + "」")
        lines.append("      context: " + o["context"])
    if s["occurrences"] == 0:
        lines.append("  （没有命中：term-docs/ 下未出现旧术语；无需 apply）")
    kinds = ", ".join(k + "=" + str(v) for k, v in s["protected_by_kind"].items())
    lines += [
        "protected 分类计数：" + (kinds or "无"),
        "逐处选择：apply 用 --decisions '{\"occ_0001\":\"replace\",\"occ_0002\":\"keep\"}'（每个 replaceable 必须给 replace|keep；protected 自动 keep，给 replace 会被拒）",
        "plan id=" + plan["id"] + " · plan_digest=" + plan["plan_digest"] + " · root_digest=" + plan["root_digest"],
        "preview 只读零写；完整 JSON 可存为文件后传给 nf term-change apply --plan <file> --decisions <JSON|FILE> --confirm --by <name> --reason <why>",
    ]
    return Outcome(result=plan, human="\n".join(lines))


def cmd_apply(args) -> Outcome:
    root = _root(args)
    plan_src = getattr(args, "plan", None)
    old = getattr(args, "old", None)
    new = getattr(args, "new", None)
    plan_obj = None
    if plan_src is not None:
        if old is not None or new is not None:
            raise AppError("NF-TCP-001", message="不能同时给 --plan 与 --old/--new")
        plan_obj = tc.read_input_json(plan_src, what="--plan")
    elif old is None or new is None:
        raise AppError("NF-TCP-001", message="apply 需要 --plan <JSON|FILE|-> 或同时给 --old 与 --new")
    dec_raw = getattr(args, "decisions", None)
    decisions = tc.read_input_json(dec_raw, what="--decisions") if dec_raw is not None else None
    res = tc.apply(root, plan_obj, old=old, new=new, decisions=decisions,
                   confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                   at=getattr(args, "at", None), reason=getattr(args, "reason", None),
                   expect_plan_digest=getattr(args, "expect_plan_digest", None))
    s = res["summary"]
    lines = [
        "term-change apply ✓ · plan=" + res["plan_id"] + " · plan_digest=" + res["plan_digest"],
        "回执 " + res["receipt_id"] + " · occurrences=" + str(s["occurrences"]) + " · replaced=" + str(s["replaced"])
        + " · kept=" + str(s["kept"]) + " · protected=" + str(s["protected"])
        + "（protected 永不改）· files_changed=" + str(s["files_changed"]),
    ]
    for c in res["changes"]:
        lines.append("  " + c["path"] + " · replaced=" + str(c["replaced"]) + " · " + c["before_sha256"][:12] + " → " + c["after_sha256"][:12])
    lines += [
        "存档：plan " + res["plan_path"] + " · receipt " + res["receipt_path"],
        "post_root_digest=" + res["post_root_digest"] + " · receipt_digest=" + res["receipt_digest"] + " · apply_digest=" + res["apply_digest"],
        "next: nf term-change show " + res["receipt_id"] + " · nf term-change verify " + res["receipt_id"]
        + " · nf term-change undo " + res["receipt_id"] + " --confirm",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_undo(args) -> Outcome:
    root = _root(args)
    res = tc.undo(root, getattr(args, "target", None), confirm=bool(getattr(args, "confirm", False)),
                  by=getattr(args, "by", None), at=getattr(args, "at", None), reason=getattr(args, "reason", None))
    lines = [
        "term-change undo ✓ · receipt=" + res["receipt_id"] + " · undo=" + res["undo_id"],
        "已按 receipt.pre_state 精确恢复 " + str(len(res["files"])) + " 个文档字节；restored_root_digest=" + res["restored_root_digest"],
        "undo 记录 " + res["undo_path"] + " · receipt/plan 存档保留不变 · undo_digest=" + res["undo_digest"],
        "next: nf term-change show " + res["receipt_id"] + " · nf term-change verify " + res["receipt_id"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = tc.show(root, getattr(args, "target", None))
    lines = ["term-change show · " + res["target_kind"] + " " + res["target"] + " · status=" + res["status"]]
    plan = res.get("plan")
    if plan:
        s = plan["summary"]
        lines.append("  plan: " + plan["old_term"] + " → " + plan["new_term"] + " · occurrences=" + str(s["occurrences"])
                     + " · replaceable=" + str(s["replaceable"]) + " · protected=" + str(s["protected"]))
        lines.append("    plan_digest=" + plan["plan_digest"])
    rec = res.get("receipt")
    if rec:
        lines.append("  receipt: by=" + rec["by"] + " · at=" + rec["at"] + " · reason=" + rec["reason"]
                     + " · applied=" + str(len(rec["applied"])) + " · kept=" + str(len(rec["kept"])))
        lines.append("    receipt_digest=" + rec["receipt_digest"] + " · changes=" + str(len(rec["changes"])))
    undo = res.get("undo")
    if undo:
        lines.append("  undo: " + undo["id"] + " · by=" + undo["by"] + " · at=" + undo["at"] + " · reason=" + undo["reason"]
                     + " · restored_root_digest=" + undo["restored_root_digest"])
        lines.append("    undo_digest=" + undo["undo_digest"])
    lines.append("current_root_digest=" + str(res["current_root_digest"]) + " · show_digest=" + res["show_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = tc.list_all(root)
    c = res["counts"]
    lines = ["term-change list · plans=" + str(c["plans"]) + " · receipts=" + str(c["receipts"])
             + " · undos=" + str(c["undos"]) + " · invalid=" + str(c["invalid"])]
    for p in res["plans"]:
        lines.append("  plan " + p["id"] + " · " + p["old_term"] + " → " + p["new_term"] + " · occurrences=" + str(p["occurrences"])
                     + " · replaceable=" + str(p["replaceable"]) + " · protected=" + str(p["protected"]) + " · status=" + p["status"])
    for r in res["receipts"]:
        lines.append("  receipt " + r["id"] + " · plan=" + r["plan_id"] + " · by=" + r["by"] + " · at=" + r["at"]
                     + " · replaced=" + str(r["replaced"]) + " · kept=" + str(r["kept"]) + " · status=" + r["status"])
    for u in res["undos"]:
        lines.append("  undo " + u["id"] + " · receipt=" + u["receipt_id"] + " · by=" + u["by"] + " · at=" + u["at"])
    for inv in res["invalid"]:
        lines.append("  ✗ invalid " + inv["kind"] + " " + inv["file"] + " · " + inv["message"])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    plan_src = getattr(args, "plan", None)
    plan_obj = tc.read_input_json(plan_src, what="--plan") if plan_src is not None else None
    res = tc.verify(root, getattr(args, "target", None), plan_obj)
    c = res["counts"]
    sc = res["scope"]
    lines = ["term-change verify ✓ · scope=" + sc["kind"] + ((":" + sc["target"]) if sc.get("target") else "")
             + " · plans=" + str(c["plans"]) + " · receipts=" + str(c["receipts"]) + " · undos=" + str(c["undos"])
             + " · stale=" + str(c["stale"]) + " · invalid=" + str(c["invalid"])]
    for it in res["items"]:
        lines.append("  " + it["kind"] + " " + it["id"] + " · state=" + it["state"] + " · digest=" + it["digest"][:16])
    lines.append("checks: " + ", ".join(res["checks"]))
    lines.append("current_root_digest=" + str(res["current_root_digest"]) + " · verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))
