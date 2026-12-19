"""V7-32 冲突内容并列对照 CLI：nf fact-conflict build|show|list|select|history|verify（纯 Python）。"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .. import fact_conflict as fc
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


def _report_lines(rep: dict) -> list[str]:
    lines = [
        "fact-conflict " + rep["id"] + " · fact_key=" + rep["fact_key"] + " · " + rep["label"],
        "state=" + rep["state"] + " · conflict=" + str(rep["conflict"]).lower() + " · conflict_digest="
        + rep["conflict_digest"] + " · report_digest=" + rep["report_digest"],
    ]
    for c in rep["claims"]:
        src = c["source"]
        lines.append("  - claim " + c["id"] + " · value=" + json.dumps(c["value"], ensure_ascii=False) + " · "
                     + c["display"])
        lines.append("      source " + src["kind"] + " · ref=" + src["ref"] + " · " + src["path"] + "#" + src["pointer"]
                     + " · status=" + c["source_status"] + ((" (" + c["source_issue"] + ")") if c["source_issue"] else ""))
        lines.append("      quote: " + src["quote"] + " · digest=" + src["digest"][:16] + "…")
    for r in rep["comparison"]["rows"]:
        lines.append("  row " + r["path"] + " · equal=" + str(r["equal"]).lower() + " · distinct=" + str(r["distinct"])
                     + " · values=" + json.dumps(r["values"], ensure_ascii=False))
    lines.append("  why: " + rep["comparison"]["why"])
    res = rep["resolution"]
    if res:
        lines.append("  authoritative: " + res["claim_id"] + " · by=" + res["by"] + " · at=" + res["at"] + " · reason="
                     + res["reason"] + " · resolution_digest=" + res["resolution_digest"])
    else:
        lines.append("  authoritative: (unresolved — 未显式选权威；所有版本仍并列)")
    lines.append("  history: " + str(len(rep["history"])) + " receipt(s)")
    return lines


def cmd_build(args) -> Outcome:
    res = fc.build(_root(args), getattr(args, "fact_key", None))
    return Outcome(result=res, human="\n".join(_report_lines(res)))


def cmd_show(args) -> Outcome:
    res = fc.show(_root(args), getattr(args, "target", None))
    return Outcome(result=res, human="\n".join(_report_lines(res)))


def cmd_select(args) -> Outcome:
    res = fc.select(_root(args), getattr(args, "target", None), getattr(args, "claim", None),
                    confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                    at=getattr(args, "at", None), reason=getattr(args, "reason", None),
                    expect_conflict_digest=getattr(args, "expect_conflict_digest", None))
    r = res["receipt"]
    lines = [
        "fact-conflict select ✓ · " + res["conflict_id"] + " · claim=" + res["claim_id"] + " · action=" + res["action"]
        + (" (idempotent: 同一 claim 且内容未变，未写)" if res["idempotent"] else ""),
        "authoritative=" + r["claim_id"] + " · by=" + r["by"] + " · at=" + r["at"] + " · reason=" + r["reason"],
        "previous=" + str(r["previous"]) + " · resolution_digest=" + r["resolution_digest"],
        res["resolution_path"] + " · history=" + str(res["history_count"]) + " receipt(s) · conflict_digest="
        + res["conflict_digest"],
        "其他 claims 全部保留、fact-claims/fact-sources 未改；next: nf fact-conflict show " + res["fact_key"]
        + " · history " + res["fact_key"] + " · verify " + res["fact_key"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_history(args) -> Outcome:
    res = fc.history(_root(args), getattr(args, "target", None))
    lines = ["fact-conflict history · " + res["conflict_id"] + " · " + res["fact_key"] + " · state=" + res["state"]
             + " · receipts=" + str(len(res["history"]))]
    for i, r in enumerate(res["history"]):
        lines.append("  " + str(i + 1) + ". claim=" + r["claim_id"] + " · by=" + r["by"] + " · at=" + r["at"]
                     + " · reason=" + r["reason"] + " · previous=" + str(r["previous"]))
        lines.append("     resolution_digest=" + r["resolution_digest"])
    if not res["history"]:
        lines.append("  (unresolved — 尚无显式权威选择；build/show 不自动选择)")
    lines.append("history_digest=" + res["history_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = fc.list_all(_root(args))
    c = res["counts"]
    lines = ["fact-conflict list · facts=" + str(c["facts"]) + " · conflicts=" + str(c["conflicts"]) + " · resolved="
             + str(c["resolved"]) + " · stale=" + str(c["stale"]) + " · unresolved=" + str(c["unresolved"])
             + " · invalid=" + str(c["invalid"])]
    for f in res["facts"]:
        lines.append("  " + f["conflict_id"] + " · " + f["fact_key"] + " · " + f["label"] + " · claims="
                     + str(f["claims"]) + " · conflict=" + str(f["conflict"]).lower() + " · state=" + f["state"]
                     + " · current=" + str(f["current_claim_id"]) + " · history=" + str(f["history"]))
    for inv in res["invalid"]:
        lines.append("  ✗ invalid " + inv["kind"] + " " + inv["file"] + " · " + inv["message"])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    rep_src = getattr(args, "report", None)
    report_obj = fc.read_input_json(rep_src, what="--report") if rep_src is not None else None
    res = fc.verify(root, getattr(args, "target", None), report=report_obj)
    c = res["counts"]
    sc = res["scope"]
    lines = ["fact-conflict verify ✓ · scope=" + sc["kind"] + ((":" + str(sc["target"])) if sc.get("target") else "")
             + " · facts=" + str(c["facts"]) + " · resolutions=" + str(c["resolutions"]) + " · conflicts="
             + str(c["conflicts"]) + " · resolved=" + str(c["resolved"]) + " · stale=" + str(c["stale"])
             + " · invalid=" + str(c["invalid"])]
    for it in res["items"]:
        lines.append("  " + it["kind"] + " " + it["id"] + " · state=" + it["state"] + " · digest=" + it["digest"][:16])
    lines.append("checks: " + ", ".join(res["checks"]))
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))

