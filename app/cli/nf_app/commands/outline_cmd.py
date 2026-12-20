"""V7-30 大纲拖拽双向同步 CLI：nf outline create|move-preview|move-apply|show|list|undo|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import outline as ol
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


def _tree_lines(nodes: list, depth: int) -> list[str]:
    out: list[str] = []
    for n in nodes:
        out.append("  " * depth + n["number"] + " " + n["title"] + "  [" + n["id"] + "]")
        out.extend(_tree_lines(n["children"], depth + 1))
    return out


def _change_lines(plan: dict) -> list[str]:
    lines: list[str] = []
    nc = plan["numbering_changes"]
    lines.append("编号变更 " + str(len(nc)) + " 项：" + ("（无）" if not nc else ""))
    for c in nc:
        lines.append("  " + c["number_before"] + " → " + c["number_after"] + " · " + c["title"] + " · "
                     + c["id_before"] + " → " + c["id_after"])
    ic = plan["id_changes"]
    lines.append("ID 变更 " + str(len(ic)) + " 项：" + ("（无）" if not ic else ""))
    for c in ic:
        lines.append("  " + c["id_before"] + " → " + c["id_after"])
    xc = plan["xref_changes"]
    lines.append("xref 变更 " + str(len(xc)) + " 项：" + ("（无）" if not xc else ""))
    for c in xc:
        lines.append("  " + c["id"] + " (from " + c["from"] + ") · to " + c["to_before"] + " → " + c["to_after"]
                     + " · label 「" + c["label_before"] + "」→「" + c["label_after"] + "」")
    hc = plan["body_heading_changes"]
    lines.append("正文 heading 变更 " + str(len(hc)) + " 项：" + ("（无）" if not hc else ""))
    for c in hc:
        lines.append("  " + c["block_id"] + " · " + c["section_before"] + " → " + c["section_after"]
                     + " · 「" + c["text_before"] + "」→「" + c["text_after"] + "」")
    return lines


def cmd_move_preview(args) -> Outcome:
    root = _root(args)
    plan = ol.preview(root, getattr(args, "id", None), getattr(args, "parent", None),
                      getattr(args, "index", None), doc_id=getattr(args, "doc", None))
    s = plan["summary"]
    lines = [
        "outline move-preview · " + plan["doc_id"] + " rev " + str(plan["base_revision"])
        + " · from=" + plan["from"] + " → parent=" + str(plan["to"]["parent"]) + " index=" + str(plan["to"]["index"])
        + " · moved id " + plan["from"] + " → " + plan["from_after"],
        "before_tree:",
    ]
    lines += ["  " + t for t in _tree_lines(plan["before_tree"], 0)]
    lines.append("after_tree:")
    lines += ["  " + t for t in _tree_lines(plan["after_tree"], 0)]
    lines += _change_lines(plan)
    lines += [
        "内容块：" + str(s["content_blocks"]) + " 个 · content_hash_before=" + plan["content_hash_before"]
        + " · content_hash_after=" + plan["content_hash_after"] + " · preserved=" + str(s["content_preserved"]).lower(),
        "xref 解析：" + str(s["xrefs_resolved"]) + "/" + str(s["xrefs"]) + " · sections=" + str(s["sections"]),
        "plan id=" + plan["id"] + " · preview_digest=" + plan["preview_digest"],
        "preview 只读零写；应用：nf outline move-apply --plan <JSON|FILE|-> --confirm --by <名> --reason <理由>（或 --id/--parent/--index 按当前文档重算）",
    ]
    return Outcome(result=plan, human="\n".join(lines))


def cmd_move_apply(args) -> Outcome:
    root = _root(args)
    plan_src = getattr(args, "plan", None)
    plan_obj = ol.read_input_json(plan_src, what="--plan") if plan_src is not None else None
    res = ol.apply(root, plan_obj, from_id=getattr(args, "id", None), parent=getattr(args, "parent", None),
                   index=getattr(args, "index", None), doc_id=getattr(args, "doc", None),
                   confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                   at=getattr(args, "at", None), reason=getattr(args, "reason", None),
                   expect_plan_digest=getattr(args, "expect_plan_digest", None))
    s = res["summary"]
    lines = [
        "outline move-apply ✓ · plan=" + res["plan_id"] + " · plan_digest=" + res["plan_digest"],
        "回执 " + res["receipt_id"] + " · doc=" + res["doc_id"] + " rev " + str(res["revision"]) + " · " + res["doc_path"],
        "编号变更=" + str(s["numbering_changes"]) + " · ID 变更=" + str(s["id_changes"]) + " · xref 变更=" + str(s["xref_changes"])
        + " · 正文 heading 变更=" + str(s["body_heading_changes"]) + " · 内容块=" + str(s["content_blocks"])
        + " · preserved=" + str(s["content_preserved"]).lower(),
        "旧原文快照 pre_state sha256=" + res["changes"][0]["before_sha256"] + " · 新字节 sha256=" + res["post_doc_sha256"],
        "存档：plan " + res["plan_path"] + " · receipt " + res["receipt_path"] + " · 旧版本 " + res["old_version_path"],
        "post_doc_digest=" + res["post_doc_digest"] + " · receipt_digest=" + res["receipt_digest"] + " · apply_digest=" + res["apply_digest"],
        "next: nf outline show " + res["receipt_id"] + " · nf outline verify " + res["receipt_id"]
        + " · nf outline undo " + res["receipt_id"] + " --confirm",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_undo(args) -> Outcome:
    root = _root(args)
    res = ol.undo(root, getattr(args, "target", None), confirm=bool(getattr(args, "confirm", False)),
                  by=getattr(args, "by", None), at=getattr(args, "at", None), reason=getattr(args, "reason", None),
                  expect_receipt_digest=getattr(args, "expect_receipt_digest", None))
    lines = [
        "outline undo ✓ · receipt=" + res["receipt_id"] + " · undo=" + res["undo_id"],
        "已按 receipt.pre_state 精确恢复 " + str(len(res["files"])) + " 个文档字节：rev " + str(res["restored_revision"])
        + " · sha256=" + res["restored_sha256"],
        "undo 记录 " + res["undo_path"] + " · receipt/plan/旧版本归档保留不变 · undo_digest=" + res["undo_digest"],
        "next: nf outline show " + res["receipt_id"] + " · nf outline verify " + res["receipt_id"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = ol.show(root, getattr(args, "target", None))
    lines = ["outline show · " + res["target_kind"] + " " + res["target"] + " · status=" + res["status"]]
    doc = res.get("doc")
    if doc:
        lines.append("  doc: " + doc["title"] + " · revision=" + str(doc["revision"]) + " · doc_digest=" + doc["doc_digest"])
        lines += ["  " + t for t in _tree_lines(ol._tree_view(doc["sections"]), 0)]
        lines.append("  xrefs=" + str(len(doc["xrefs"])) + " · history=" + str(len(doc["history"])))
    plan = res.get("plan")
    if plan:
        s = plan["summary"]
        lines.append("  plan: " + plan["doc_id"] + " · " + plan["from"] + " → " + plan["from_after"] + " · parent="
                     + str(plan["to"]["parent"]) + " index=" + str(plan["to"]["index"]) + " · numbering="
                     + str(s["numbering_changes"]) + " · xrefs=" + str(s["xref_changes"]) + " · headings=" + str(s["body_heading_changes"]))
        lines.append("    preview_digest=" + plan["preview_digest"])
    rec = res.get("receipt")
    if rec:
        lines.append("  receipt: by=" + rec["by"] + " · at=" + rec["at"] + " · reason=" + rec["reason"]
                     + " · base_revision=" + str(rec["preview"]["base_revision"]) + " → " + str(rec["post_state"]["revision"]))
        lines.append("    receipt_digest=" + rec["receipt_digest"] + " · old_version=" + rec["old_version_path"])
    undo_rec = res.get("undo")
    if undo_rec:
        lines.append("  undo: " + undo_rec["id"] + " · by=" + undo_rec["by"] + " · at=" + undo_rec["at"] + " · reason=" + undo_rec["reason"]
                     + " · restored_revision=" + str(undo_rec["restored_revision"]))
        lines.append("    undo_digest=" + undo_rec["undo_digest"])
    lines.append("current_doc_digest=" + str(res["current_doc_digest"]) + " · current_doc_sha256="
                 + str(res["current_doc_sha256"]) + " · show_digest=" + res["show_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = ol.list_all(root)
    c = res["counts"]
    lines = ["outline list · docs=" + str(c["docs"]) + " · plans=" + str(c["plans"]) + " · receipts=" + str(c["receipts"])
             + " · undos=" + str(c["undos"]) + " · invalid=" + str(c["invalid"])]
    for d in res["docs"]:
        lines.append("  doc " + d["id"] + " · " + d["title"] + " · rev=" + str(d["revision"]) + " · sections=" + str(d["sections"])
                     + " · xrefs=" + str(d["xrefs"]) + " · digest=" + d["doc_digest"][:16])
    for p in res["plans"]:
        lines.append("  plan " + p["id"] + " · " + p["from"] + " → " + p["from_after"] + " · parent=" + str(p["parent"])
                     + " index=" + str(p["index"]) + " · status=" + p["status"])
    for r in res["receipts"]:
        lines.append("  receipt " + r["id"] + " · plan=" + r["plan_id"] + " · by=" + r["by"] + " · at=" + r["at"]
                     + " · status=" + r["status"])
    for u in res["undos"]:
        lines.append("  undo " + u["id"] + " · receipt=" + u["receipt_id"] + " · by=" + u["by"] + " · at=" + u["at"]
                     + " · status=" + u["status"])
    for inv in res["invalid"]:
        lines.append("  ✗ invalid " + inv["kind"] + " " + inv["file"] + " · " + inv["message"])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    plan_src = getattr(args, "plan", None)
    plan_obj = ol.read_input_json(plan_src, what="--plan") if plan_src is not None else None
    res = ol.verify(root, getattr(args, "target", None), plan_obj)
    c = res["counts"]
    sc = res["scope"]
    lines = ["outline verify ✓ · scope=" + sc["kind"] + ((":" + sc["target"]) if sc.get("target") else "")
             + " · docs=" + str(c["docs"]) + " · plans=" + str(c["plans"]) + " · receipts=" + str(c["receipts"])
             + " · undos=" + str(c["undos"]) + " · stale=" + str(c["stale"]) + " · invalid=" + str(c["invalid"])]
    for it in res["items"]:
        lines.append("  " + it["kind"] + " " + it["id"] + " · state=" + it["state"] + " · digest=" + it["digest"][:16])
    lines.append("checks: " + ", ".join(res["checks"]))
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_create(args) -> Outcome:
    res = ol.create_doc(_root(args), getattr(args, "file", None), confirm=bool(getattr(args, "confirm", False)))
    human = ("outline create ✓ · " + res["doc_id"]
             + (" · idempotent（已存在且内容一致，未写）" if res["idempotent"] else " · 已写 " + res["path"])
             + " · revision=1 · sections=" + str(res["sections"]) + " · xrefs=" + str(res["xrefs"])
             + " · doc_digest=" + res["doc_digest"] + " · result_digest=" + res["result_digest"])
    return Outcome(result=res, human=human)
