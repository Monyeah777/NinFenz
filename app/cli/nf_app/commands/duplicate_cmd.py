"""V7-31 重复内容合并 CLI：nf duplicate scan|merge|show|list|undo|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import duplicate as dup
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


def _scan_args(args) -> dict:
    threshold = getattr(args, "threshold", None)
    return {
        "threshold_ppm": dup._parse_threshold(threshold) if threshold is not None else dup.DEFAULT_THRESHOLD_PPM,
        "shingle": getattr(args, "shingle", dup.DEFAULT_SHINGLE),
        "min_tokens": getattr(args, "min_tokens", dup.DEFAULT_MIN_TOKENS),
    }


def _group_lines(g: dict, indent: str = "  ") -> list[str]:
    lines = [indent + g["kind"] + " " + g["id"] + " · similarity=" + format(g["similarity"], ".6f")
             + " (" + str(g["similarity_ppm"]) + " ppm) · occurrences=" + str(len(g["occurrences"]))]
    for o in g["occurrences"]:
        lines.append(indent + "  - " + o["doc_id"] + " " + o["path"] + "#" + o["pointer"] + " · block=" + o["block_id"]
                     + " · " + o["preview"])
    return lines


def cmd_scan(args) -> Outcome:
    root = _root(args)
    res = dup.scan(root, **_scan_args(args))
    c = res["counts"]
    m = res["method"]
    lines = [
        "duplicate scan · " + res["id"] + " · scan_digest=" + res["scan_digest"],
        "docs=" + str(c["documents"]) + " · blocks=" + str(c["blocks"]) + " · groups=" + str(c["groups"])
        + " (exact=" + str(c["groups_exact"]) + ", near=" + str(c["groups_near"]) + ") · occurrences="
        + str(c["occurrences"]) + " · skipped_tiny=" + str(c["skipped_tiny"]) + " · skipped_refs=" + str(c["skipped_refs"]),
        "method: " + m["normalization"] + " · " + m["tokenization"] + " · shingle=" + str(m["shingle"])
        + " · threshold=" + format(m["threshold"], ".6f") + " · min_tokens=" + str(m["min_tokens"]),
    ]
    if not res["groups"]:
        lines.append("(no duplicate/similar group at this threshold)")
    for g in res["groups"]:
        lines += _group_lines(g)
    lines.append("scan 只读零写；合并：nf duplicate merge --group <dg_...> --confirm --by <名> --reason <理由>")
    return Outcome(result=res, human="\n".join(lines))


def cmd_merge(args) -> Outcome:
    root = _root(args)
    plan_src = getattr(args, "plan", None)
    plan_obj = dup.read_input_json(plan_src, what="--plan") if plan_src is not None else None
    kw = _scan_args(args) if plan_obj is None else {}
    res = dup.merge(root, getattr(args, "group", None), plan=plan_obj, confirm=bool(getattr(args, "confirm", False)),
                    by=getattr(args, "by", None), at=getattr(args, "at", None), reason=getattr(args, "reason", None),
                    expect_scan_digest=getattr(args, "expect_scan_digest", None), **kw)
    s = res["summary"]
    lines = [
        "duplicate merge ✓ · group=" + res["group_id"] + " · kind=" + s["kind"] + " · similarity_ppm="
        + str(s["similarity_ppm"]) + " · occurrences=" + str(s["occurrences"]),
        "shared block " + res["block"]["id"] + " · rev " + str(res["block"]["revision"]) + " · digest="
        + res["block"]["digest"] + " · " + res["block"]["path"],
        "docs changed=" + str(s["documents_changed"]) + " · blocks replaced=" + str(s["blocks_replaced"]),
    ]
    for ch in res["changes"]:
        lines.append("  " + ch["path"] + " · " + ch["old_sha256"][:16] + " → " + ch["new_sha256"][:16]
                     + " · blocks=" + str(ch["replaced"]))
    lines += [
        "plan " + res["plan_id"] + " · " + res["plan_path"] + " · receipt " + res["receipt_id"] + " · "
        + res["receipt_path"],
        "pre_root_digest=" + res["pre_root_digest"] + " · post_root_digest=" + res["post_root_digest"],
        "merge_digest=" + res["merge_digest"],
        "next: nf duplicate show " + res["receipt_id"] + " · nf duplicate verify " + res["receipt_id"]
        + " · nf duplicate undo " + res["receipt_id"] + " --confirm",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_undo(args) -> Outcome:
    root = _root(args)
    res = dup.undo(root, getattr(args, "target", None), confirm=bool(getattr(args, "confirm", False)),
                   by=getattr(args, "by", None), at=getattr(args, "at", None), reason=getattr(args, "reason", None),
                   expect_receipt_digest=getattr(args, "expect_receipt_digest", None))
    lines = [
        "duplicate undo ✓ · receipt=" + res["receipt_id"] + " · undo=" + res["undo_id"] + " · " + res["undo_path"],
        "精确恢复 " + str(len(res["files"])) + " 个文档字节 · restored_root_digest=" + res["restored_root_digest"],
        "共享块 " + res["shared_block"]["id"] + " 已归档（" + res["shared_block"]["archive_path"] + "）；receipt/plan/scan 保留",
        "undo_digest=" + res["undo_digest"] + " · undo_result_digest=" + res["undo_result_digest"],
        "next: nf duplicate show " + res["receipt_id"] + " · nf duplicate verify " + res["receipt_id"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = dup.show(root, getattr(args, "target", None))
    lines = ["duplicate show · " + res["target_kind"] + " " + res["target"] + " · status=" + res["status"]]
    scan_obj = res.get("scan")
    if scan_obj:
        c = scan_obj["counts"]
        lines.append("  scan " + scan_obj["id"] + " · docs=" + str(c["documents"]) + " · groups=" + str(c["groups"])
                     + " · occurrences=" + str(c["occurrences"]) + " · scan_digest=" + scan_obj["scan_digest"])
        for g in scan_obj["groups"]:
            lines += _group_lines(g, "    ")
    plan = res.get("plan")
    if plan:
        lines.append("  plan " + plan["id"] + " · group=" + plan["group_id"] + " · " + plan["group"]["kind"]
                     + " · similarity_ppm=" + str(plan["group"]["similarity_ppm"]) + " · block=" + plan["block_id"])
        lines.append("    title=" + plan["title"] + " · body_sha256=" + plan["body_sha256"] + " · plan_digest=" + plan["plan_digest"])
    rec = res.get("receipt")
    if rec:
        lines.append("  receipt " + rec["id"] + " · by=" + rec["by"] + " · at=" + rec["at"] + " · reason=" + rec["reason"])
        lines.append("    block=" + rec["shared_block"]["id"] + " · digest=" + rec["shared_block"]["digest"]
                     + " · replaced=" + str(rec["replaced"]) + " · receipt_digest=" + rec["receipt_digest"])
        for ch in rec["changes"]:
            lines.append("    " + ch["path"] + " rev " + str(ch["old"]["revision"]) + "→" + str(ch["new"]["revision"])
                         + " · old=" + ch["old"]["sha256"][:16] + " new=" + ch["new"]["sha256"][:16])
    undo_rec = res.get("undo")
    if undo_rec:
        lines.append("  undo " + undo_rec["id"] + " · by=" + undo_rec["by"] + " · at=" + undo_rec["at"] + " · reason="
                     + undo_rec["reason"] + " · archived_block=" + undo_rec["archived_shared_block"]["archive_path"])
    lines.append("current_root_digest=" + str(res["current_root_digest"]) + " · show_digest=" + res["show_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = dup.list_all(root)
    c = res["counts"]
    lines = ["duplicate list · scans=" + str(c["scans"]) + " · plans=" + str(c["plans"]) + " · receipts="
             + str(c["receipts"]) + " · undos=" + str(c["undos"]) + " · invalid=" + str(c["invalid"])]
    for s in res["scans"]:
        lines.append("  scan " + s["id"] + " · groups=" + str(s["groups"]) + " · occurrences=" + str(s["occurrences"])
                     + " · scan_digest=" + s["scan_digest"][:16])
    for p in res["plans"]:
        lines.append("  plan " + p["id"] + " · group=" + p["group_id"] + " · kind=" + p["kind"])
    for r in res["receipts"]:
        lines.append("  receipt " + r["id"] + " · plan=" + r["plan_id"] + " · block=" + r["block_id"] + " · by=" + r["by"]
                     + " · at=" + r["at"])
    for u in res["undos"]:
        lines.append("  undo " + u["id"] + " · receipt=" + u["receipt_id"] + " · by=" + u["by"] + " · at=" + u["at"])
    for inv in res["invalid"]:
        lines.append("  ✗ invalid " + inv["kind"] + " " + inv["file"] + " · " + inv["message"])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    scan_src = getattr(args, "scan", None)
    plan_src = getattr(args, "plan", None)
    scan_obj = dup.read_input_json(scan_src, what="--scan") if scan_src is not None else None
    plan_obj = dup.read_input_json(plan_src, what="--plan") if plan_src is not None else None
    res = dup.verify(root, getattr(args, "target", None), scan=scan_obj, plan=plan_obj)
    c = res["counts"]
    sc = res["scope"]
    lines = ["duplicate verify ✓ · scope=" + sc["kind"] + ((":" + sc["target"]) if sc.get("target") else "")
             + " · scans=" + str(c["scans"]) + " · plans=" + str(c["plans"]) + " · receipts=" + str(c["receipts"])
             + " · undos=" + str(c["undos"]) + " · stale=" + str(c["stale"]) + " · invalid=" + str(c["invalid"])]
    for it in res["items"]:
        lines.append("  " + it["kind"] + " " + it["id"] + " · state=" + it["state"] + " · digest=" + it["digest"][:16])
    lines.append("checks: " + ", ".join(res["checks"]))
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))
