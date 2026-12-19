"""V7-39 多形态一致性修复 CLI：nf form-consistency check|show|fix-preview|fix-apply|receipts|verify（纯 Python）。"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .. import form_consistency as fc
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


def _j(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def _parse_manual(items) -> dict | None:
    if not items:
        return None
    out: dict[str, str] = {}
    for item in items:
        if not isinstance(item, str) or "=" not in item:
            raise AppError("NF-FCO-001", message="--manual 需要 form=value 形式（可重复四次），实际 " + repr(item),
                           path="$.manual")
        form, value = item.split("=", 1)
        if form in out:
            raise AppError("NF-FCO-001", message="--manual 形态重复：" + form, path="$.manual")
        out[form] = value
    return out


def _doc_lines(res: dict) -> list[str]:
    out = ["  docs:"]
    for d in res["checked_docs"]:
        out.append("    " + d["form"] + " · " + d["path"] + " · doc_digest=" + d["doc_digest"])
    return out


def _issue_lines(issue: dict) -> list[str]:
    out = ["    ! " + issue["id"] + " · " + issue["kind"] + " · distinct_values=" + _j(issue["distinct_values"])]
    for e in issue["forms"]:
        val = "(缺失)" if e["value"] is None else _j(e["value"])
        out.append("        " + e["form"] + " " + e["path"] + " " + e["pointer"] + " = " + val)
    return out


def _print_report(res: dict, title: str) -> list[str]:
    c = res["counts"]
    head = title + (" ✓" if res["consistent"] else " ✗") + " · consistent=" + str(res["consistent"]).lower() \
        + " · issues=" + str(c["issues"]) + " · docs=" + str(c["docs"]) + " · facts=" + str(c["facts"]) \
        + " · value_mismatch=" + str(c["value_mismatch"]) + " · missing=" + str(c["missing"]) \
        + " · report_id=" + res["id"]
    lines = [head]
    lines += _doc_lines(res)
    for issue in res["issues"]:
        lines += _issue_lines(issue)
    lines.append("report_digest=" + res["report_digest"])
    return lines


def _print_preview(res: dict) -> list[str]:
    lines = ["form-consistency fix-preview · issue=" + res["issue_id"] + " · fact=" + res["fact"]
             + " · mode=" + res["mode"]
             + (" · authority_form=" + str(res["authority_form"]) if res["mode"] == "authority"
                else " · manual=" + _j(res["manual"])),
             "  changes=" + str(len(res["changes"])) + " · affected_forms="
             + ",".join(a["form"] for a in res["affected"]),
             "  report_id=" + res["report_id"] + " · report_digest=" + res["report_digest"]]
    for ch in res["changes"]:
        old = "(缺失)" if ch["old"] is None else _j(ch["old"])
        lines.append("  " + ch["form"] + " " + ch["path"] + " " + ch["pointer"] + " : " + old + " → " + _j(ch["new"]))
    for line in res["diff"].splitlines():
        lines.append("    " + line)
    lines.append("preview_digest=" + res["preview_digest"])
    return lines


def _print_receipt(res: dict) -> list[str]:
    rc = res["recheck"]
    lines = ["form-consistency receipt · " + res["id"] + " · issue=" + res["issue_id"] + " · fact=" + res["fact"]
             + " · mode=" + res["mode"] + (" authority=" + str(res["authority_form"]) if res["mode"] == "authority" else ""),
             "  by=" + res["by"] + " · applied_at=" + res["applied_at"] + " · reason=" + res["reason"],
             "  recheck: consistent=" + str(rc["consistent"]).lower() + " · target_issue_eliminated="
             + str(rc["target_issue_eliminated"]).lower() + " · remaining_issue_ids="
             + ",".join(rc["remaining_issue_ids"]),
             "  preview_digest=" + res["preview_digest"],
             "  report_digest=" + res["report_digest"] + " → recheck_report_digest=" + rc["report_digest"]]
    for ch in res["changes"]:
        old = "(缺失)" if ch["old"] is None else _j(ch["old"])
        lines.append("  " + ch["form"] + " " + ch["pointer"] + " : " + old + " → " + _j(ch["new"]))
    for b, a in zip(res["before"], res["after"]):
        lines.append("  " + b["form"] + " doc_digest " + b["doc_digest"] + " → " + a["doc_digest"])
    lines.append("receipt_digest=" + res["receipt_digest"])
    return lines


def cmd_check(args) -> Outcome:
    res = fc.check(_root(args))
    return Outcome(result=res, human="\n".join(_print_report(res, "form-consistency check")))


def cmd_show(args) -> Outcome:
    res = fc.show(_root(args), getattr(args, "target", None))
    if res.get("schema") == fc.RECEIPT_SCHEMA:
        human = "\n".join(_print_receipt(res))
    else:
        human = "\n".join(_print_report(res, "form-consistency show"))
    return Outcome(result=res, human=human)


def cmd_fix_preview(args) -> Outcome:
    res = fc.fix_preview(_root(args), getattr(args, "issue_id", None), mode=getattr(args, "mode", None),
                         authority_form=getattr(args, "authority_form", None),
                         manual=_parse_manual(getattr(args, "manual", None)))
    return Outcome(result=res, human="\n".join(_print_preview(res)))


def cmd_fix_apply(args) -> Outcome:
    artifact = None
    if getattr(args, "preview", None):
        artifact = fc.load_artifact_file(args.preview, "preview")
    res = fc.fix_apply(_root(args), getattr(args, "issue_id", None), mode=getattr(args, "mode", None),
                       authority_form=getattr(args, "authority_form", None),
                       manual=_parse_manual(getattr(args, "manual", None)),
                       preview_digest=getattr(args, "preview_digest", None), preview=artifact,
                       confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                       reason=getattr(args, "reason", None), at=getattr(args, "at", None))
    rec = res["receipt"]
    lines = ["form-consistency fix-apply ✓ · applied=true · idempotent=false · receipt=" + rec["id"]
             + " · preview_digest=" + res["preview_digest"],
             "  consistent=" + str(res["consistent"]).lower() + " · target_issue_eliminated="
             + str(res["target_issue_eliminated"]).lower() + " · remaining_issue_ids="
             + ",".join(res["remaining_issue_ids"]),
             "  receipt_path=" + res["receipt_path"]]
    for ch in rec["changes"]:
        old = "(缺失)" if ch["old"] is None else _j(ch["old"])
        lines.append("  " + ch["form"] + " " + ch["pointer"] + " : " + old + " → " + _j(ch["new"]))
    for b, a in zip(rec["before"], rec["after"]):
        lines.append("  " + b["form"] + " doc_digest " + b["doc_digest"] + " → " + a["doc_digest"])
    lines.append("  recheck_report_digest=" + rec["recheck"]["report_digest"])
    lines.append("receipt_digest=" + rec["receipt_digest"])
    lines.append("apply_digest=" + res["apply_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_receipts(args) -> Outcome:
    res = fc.receipts(_root(args))
    lines = ["form-consistency receipts · count=" + str(res["counts"]["receipts"])]
    for r in res["receipts"]:
        lines.append("  " + r["id"] + " · " + r["issue_id"] + " · mode=" + r["mode"] + " · by=" + r["by"]
                     + " · at=" + r["applied_at"] + " · receipt_digest=" + r["receipt_digest"])
        for ch in r["changes"]:
            old = "(缺失)" if ch["old"] is None else _j(ch["old"])
            lines.append("      " + ch["form"] + " " + ch["pointer"] + " : " + old + " → " + _j(ch["new"]))
    lines.append("receipts_digest=" + res["receipts_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = fc.verify(_root(args), report_path=getattr(args, "report", None),
                    preview_path=getattr(args, "preview", None))
    sc = res["scope"]
    c = res["counts"]
    lines = ["form-consistency verify ✓ · scope=" + sc["kind"] + (" · target=" + str(sc["target"]) if sc["target"] else "")
             + " · verified=" + str(res["verified"]).lower() + " · consistent=" + str(res["consistent"]).lower(),
             "  report_id=" + res["report_id"] + " · report_digest=" + res["report_digest"]
             + (" · artifact_digest=" + str(res["artifact_digest"]) if res["artifact_digest"] else ""),
             "  counts: docs=" + str(c["docs"]) + " facts=" + str(c["facts"]) + " issues=" + str(c["issues"])
             + " receipts=" + str(c["receipts"]),
             "  checks: " + ", ".join(res["checks"])]
    for it in res["items"]:
        lines.append("  " + it["kind"] + " " + it["id"] + " · digest=" + it["digest"])
    for iid in res["issue_ids"]:
        lines.append("    ! " + iid)
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))
