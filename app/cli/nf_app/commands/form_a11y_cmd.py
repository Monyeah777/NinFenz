"""V7-42 形态可访问性检查 CLI：nf form-a11y check|show|fix-preview|fix-apply|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import form_a11y as fa
from .common import Outcome


def _root(args) -> Path | None:
    explicit = getattr(args, "root", None)
    return Path(explicit).expanduser().resolve() if explicit else None


def _status_word(passed: bool) -> str:
    return "PASS" if passed else "FAIL"


def _per_form_lines(res: dict) -> list[str]:
    lines = []
    for form in fa.FORMS:
        pf = res["per_form"][form]
        lines.append("  " + form + ": " + _status_word(pf["pass"]) + " · errors=" + str(pf["errors"])
                     + " · warns=" + str(pf["warns"]))
    return lines


def _issue_lines(res: dict) -> list[str]:
    lines = []
    for iss in res["issues"]:
        lines.append("  ✗ [" + iss["severity"] + "] " + iss["rule_id"] + " · form=" + iss["form"]
                     + " · path=" + iss["path"] + " · pointer=" + iss["pointer"])
        lines.append("      " + iss["message"])
        lines.append("      why: " + iss["why"])
        fx = iss.get("fix") or {}
        if fx.get("repairable"):
            lines.append("      fix: 可修（from=" + str(fx.get("from")) + "）候选 alt=" + str(fx.get("suggested_alt")))
        else:
            lines.append("      fix: unrepairable — " + str(fx.get("reason")))
    return lines


def _summary(res: dict) -> str:
    c = res["counts"]
    return ("overall=" + res["overall"] + " · issues=" + str(c["issues"]) + " · errors=" + str(c["errors"])
            + " · warns=" + str(c["warns"]) + " · forms_passed=" + str(c["forms_passed"]) + "/" + str(c["forms_checked"]))


def cmd_check(args) -> Outcome:
    res = fa.check(args.docs, _root(args), at=getattr(args, "at", None), out=getattr(args, "out", None))
    lines = [
        "form-a11y check · " + _summary(res),
        "  ruleset=" + res["ruleset"]["id"] + " v" + str(res["ruleset"]["version"])
        + " · digest=" + res["ruleset"]["digest"],
    ]
    for d in res["docs"]:
        lines.append("  doc: form=" + d["form"] + " · id=" + d["doc_id"] + " · path=" + d["path"]
                     + " · sha256=" + d["sha256"])
    lines.extend(_per_form_lines(res))
    lines.extend(_issue_lines(res))
    out = getattr(args, "out", None)
    if out:
        lines.append("  report written: " + str(_resolve_out(out)))
    lines.append("id=" + res["id"] + " · result_digest=" + res["result_digest"])
    return Outcome(result=res, human="\n".join(lines))


def _resolve_out(out: str) -> Path:
    return Path(out).expanduser().resolve()


def cmd_fix_preview(args) -> Outcome:
    res = fa.fix_preview(
        args.docs, _root(args), at=getattr(args, "at", None), expires_at=getattr(args, "expires_at", None),
        report=getattr(args, "report", None), out=getattr(args, "out", None),
    )
    lines = [
        "form-a11y fix-preview · result=" + res["result"]["id"] + " · result_digest=" + res["result"]["result_digest"],
        "  changes=" + str(res["counts"]["changes"]) + " · unrepairable=" + str(res["counts"]["unrepairable"])
        + " · expires_at=" + str(res.get("expires_at")),
    ]
    for c in res["changes"]:
        old = "(missing)" if c["old"] is None else repr(c["old"])
        lines.append("  ~ change [" + c["rule_id"] + "] form=" + c["form"] + " · path=" + c["path"]
                     + " · pointer=" + c["pointer"])
        lines.append("      old=" + old + " → new=" + repr(c["new"]) + " · issue=" + c["issue_id"])
    if res["diff"]:
        lines.append("  diff:")
        lines.extend("    " + ln for ln in res["diff"].splitlines())
    for u in res["unrepairable"]:
        lines.append("  ! unrepairable [" + u["rule_id"] + "] form=" + u["form"] + " · path=" + u["path"]
                     + " · pointer=" + u["pointer"] + " · " + u["reason"])
    out = getattr(args, "out", None)
    if out:
        lines.append("  preview written: " + str(_resolve_out(out)))
    lines.append("id=" + res["id"] + " · preview_digest=" + res["preview_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_fix_apply(args) -> Outcome:
    res = fa.apply_fix(
        args.preview, _root(args), confirm=bool(getattr(args, "confirm", False)),
        by=getattr(args, "by", None), reason=getattr(args, "reason", None), at=getattr(args, "at", None),
    )
    rc = res["receipt"]
    lines = [
        "form-a11y fix-apply ✓ · changed=true · overall=" + res["overall"] + " · at=" + res["at"],
        "  by=" + rc["by"] + " · reason=" + rc["reason"],
        "  receipt=" + res["receipt_path"] + " · receipt_digest=" + rc["receipt_digest"],
        "  applied=" + str(len(rc["changes"])) + " · resolved=" + str(len(res["resolved_issue_ids"]))
        + " · remaining=" + str(len(res["remaining_issues"]))
        + " · all_applied_resolved=" + str(res["all_applied_resolved"]).lower(),
    ]
    for c in rc["changes"]:
        old = "(missing)" if c["old"] is None else repr(c["old"])
        lines.append("  ~ [" + c["rule_id"] + "] form=" + c["form"] + " · path=" + c["path"]
                     + " · pointer=" + c["pointer"] + " · old=" + old + " → new=" + repr(c["new"]))
    lines.extend(_per_form_lines(res["recheck"]))
    lines.extend(_issue_lines(res["recheck"]))
    lines.append("recheck id=" + res["recheck"]["id"] + " · result_digest=" + res["recheck"]["result_digest"])
    lines.append("apply_digest=" + res["apply_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = fa.show(args.report, _root(args))
    lines = [
        "form-a11y show · " + res["report_path"] + " · state=" + res["state"] + " · " + _summary(res),
        "  ruleset=" + res["report"]["ruleset"]["id"] + " v" + str(res["report"]["ruleset"]["version"])
        + " · digest=" + res["report"]["ruleset"]["digest"],
    ]
    lines.extend(_per_form_lines(res))
    lines.extend(_issue_lines(res))
    for p in res["problems"]:
        lines.append("  ! " + p["code"] + ": " + p["message"])
    lines.append("id=" + res["report"]["id"] + " · result_digest=" + res["report"]["result_digest"]
                 + " · show_digest=" + res["show_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = fa.verify(getattr(args, "artifact", None), _root(args))
    c = res["counts"]
    lines = [
        "form-a11y verify ✓ · verified=" + str(res["verified"]).lower() + " · scope=" + res["scope"]["kind"]
        + ("(" + str(res["scope"]["artifact"]) + ":" + str(res["scope"]["target"]) + ")" if res["scope"]["target"] else "")
        + " · artifacts=" + str(c["artifacts"]) + " · valid=" + str(c["valid"])
        + " · invalid=" + str(c["invalid"]) + " · stale=" + str(c["stale"]),
        "  checks: " + ", ".join(res["checks"]),
    ]
    for it in res["items"]:
        lines.append("  " + it["artifact"] + " · " + it["path"] + " · id=" + str(it["id"]) + " · valid="
                     + str(it["valid"]).lower() + " · stale=" + str(it["stale"]).lower()
                     + ((" · overall=" + it["overall"]) if "overall" in it else ""))
        for iss in it["issues"]:
            lines.append("    ! " + iss["code"] + ": " + iss["message"])
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))
