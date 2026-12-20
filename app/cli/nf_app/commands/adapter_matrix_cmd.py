"""V7-78 adapter-matrix CLI：nf adapter-matrix show|list|query|loss-check|report|test-report|verify（纯 Python）。"""
from __future__ import annotations

from .. import adapter_matrix as am
from .common import Outcome

NL = chr(10)


def _matrix(args):
    return getattr(args, "matrix", None)


def _samples(args):
    return getattr(args, "samples", None)


def _expect(args):
    return getattr(args, "expect_digest", None)


def _fields_join(items) -> str:
    return ", ".join(items) if items else "(none)"


def _render_list(r: dict) -> str:
    lines = [
        "adapter-matrix list: " + r["id"] + " version=" + r["version"] + " adapters=" + str(r["count"])
        + " pass=" + str(r["summary"]["pass"]) + " fail=" + str(r["summary"]["fail"])
        + " not_tested=" + str(r["summary"]["not_tested"]),
    ]
    for a in r["adapters"]:
        lines.append(
            "  " + a["id"] + " format=" + a["format"] + " direction=" + a["direction"]
            + " adapter_version=" + a["adapter_version"] + " tested_status=" + a["tested_status"]
            + " supported=" + str(a["supported_count"]) + " lossy=" + str(a["lossy_count"])
            + " cases=" + str(a["case_counts"]["total"]) + " (passed=" + str(a["case_counts"]["passed"])
            + ", failed=" + str(a["case_counts"]["failed"]) + ", not_tested=" + str(a["case_counts"]["not_tested"]) + ")"
        )
    lines.append("matrix_digest: " + r["matrix_digest"])
    lines.append("list_digest: " + r["list_digest"])
    return NL.join(lines)


def _render_matrix(m: dict) -> str:
    c = m["counts"]
    lines = [
        "adapter-matrix show: " + m["id"] + " version=" + m["version"] + " generated_at=" + m["generated_at"],
        "  adapters=" + str(c["adapters"]) + " formats=" + str(c["formats"]) + " direction(import/export/both)="
        + str(c["import"]) + "/" + str(c["export"]) + "/" + str(c["both"])
        + " lossy_fields=" + str(c["lossy_fields"]) + " cases=" + str(c["cases"]),
        "  summary: pass=" + str(m["summary"]["pass"]) + " fail=" + str(m["summary"]["fail"])
        + " not_tested=" + str(m["summary"]["not_tested"]),
    ]
    for a in m["adapters"]:
        lines.append(
            "  [" + a["id"] + "] format=" + a["format"] + " direction=" + a["direction"]
            + " adapter_version=" + a["adapter_version"] + " tested_status=" + am._tested_status(a)
        )
        lines.append("    supported_fields: " + _fields_join(a["supported_fields"]))
        if a["lossy_fields"]:
            for l in a["lossy_fields"]:
                lines.append(
                    "    lossy: " + l["field"] + " loss=" + l["loss"] + " impact=" + l["impact"]
                    + " reason=" + l["reason"]
                )
        else:
            lines.append("    lossy_fields: (none)")
        for cse in a["tested_cases"]:
            extra = " tested_at=" + cse["tested_at"] if "tested_at" in cse else ""
            lines.append(
                "    case: " + cse["case_id"] + " status=" + cse["status"] + " sample=" + cse["sample"]
                + " sample_digest=" + cse["sample_digest"] + extra
            )
    lines.append("matrix_digest: " + m["matrix_digest"])
    return NL.join(lines)


def _render_query(r: dict) -> str:
    q = r["query"]
    lines = [
        "adapter-matrix query: format=" + q["format"] + " direction=" + str(q["direction"] or "(any)")
        + " count=" + str(r["count"]),
    ]
    for a in r["adapters"]:
        lines.append(
            "  [" + a["id"] + "] format=" + a["format"] + " direction=" + a["direction"]
            + " adapter_version=" + a["adapter_version"] + " tested_status=" + a["tested_status"]
        )
        lines.append("    supported_fields: " + _fields_join(a["supported_fields"]))
        if a["lossy_fields"]:
            for l in a["lossy_fields"]:
                lines.append(
                    "    lossy: " + l["field"] + " loss=" + l["loss"] + " impact=" + l["impact"]
                    + " reason=" + l["reason"]
                )
        else:
            lines.append("    lossy_fields: (none)")
        cc = a["case_counts"]
        lines.append(
            "    cases: total=" + str(cc["total"]) + " passed=" + str(cc["passed"]) + " failed=" + str(cc["failed"])
            + " not_tested=" + str(cc["not_tested"])
        )
    lines.append("matrix_digest: " + r["matrix_digest"])
    lines.append("query_digest: " + r["query_digest"])
    return NL.join(lines)


def _render_loss(r: dict) -> str:
    lines = [
        "adapter-matrix loss-check: format=" + r["format"] + " direction=" + str(r["direction"] or "(any)")
        + " adapters=" + ",".join(r["adapter_ids"]),
        "  message: " + r["message"],
        "  requested_fields: " + _fields_join(r["requested_fields"]),
        "  supported_fields: " + _fields_join(r["supported_fields"]),
        "  unknown_fields: " + _fields_join(r["unknown_fields"]),
        "  has_loss=" + ("true" if r["has_loss"] else "false") + " warning=" + ("true" if r["warning"] else "false")
        + " safe=" + ("true" if r["safe"] else "false"),
    ]
    if r["lost_fields"]:
        lines.append("  lost_fields（先告知，将丢失）:")
        for e in r["lost_fields"]:
            sev = " severity=" + e["severity"] if "severity" in e else ""
            lines.append(
                "    - " + e["field"] + " loss=" + e["loss"] + " reason=" + e["reason"]
                + " impact=" + e["impact"] + sev + " adapter=" + e["adapter"]
            )
    else:
        lines.append("  lost_fields: (none)")
    lines.append("matrix_digest: " + r["matrix_digest"])
    lines.append("loss_check_digest: " + r["loss_check_digest"])
    return NL.join(lines)


def _render_report(r: dict) -> str:
    c = r["cases"]
    lines = [
        "adapter-matrix report: " + r["id"] + " version=" + r["version"] + " generated_at=" + r["generated_at"],
        "  adapters=" + str(r["count"]) + " cases: total=" + str(c["total"]) + " passed=" + str(c["passed"])
        + " failed=" + str(c["failed"]) + " not_tested=" + str(c["not_tested"]),
        "  summary: pass=" + str(r["summary"]["pass"]) + " fail=" + str(r["summary"]["fail"])
        + " not_tested=" + str(r["summary"]["not_tested"]),
    ]
    for a in r["adapters"]:
        cc = a["case_counts"]
        lines.append(
            "  [" + a["id"] + "] format=" + a["format"] + " direction=" + a["direction"]
            + " adapter_version=" + a["adapter_version"] + " tested_status=" + a["tested_status"]
            + " cases=" + str(cc["total"]) + " (passed=" + str(cc["passed"]) + ", failed=" + str(cc["failed"])
            + ", not_tested=" + str(cc["not_tested"]) + ")"
        )
        for cse in a["tested_cases"]:
            lines.append(
                "    - " + cse["case_id"] + " status=" + cse["status"] + " sample=" + cse["sample"]
                + " sample_digest=" + cse["sample_digest"]
            )
    lines.append("matrix_digest: " + r["matrix_digest"])
    lines.append("report_digest: " + r["report_digest"])
    return NL.join(lines)


def _render_verify(r: dict) -> str:
    c = r["counts"]
    lines = [
        "adapter-matrix verify: " + str(r["id"]) + " state=" + r["state"]
        + " verified=" + ("true" if r["verified"] else "false") + " scope=" + r["scope"],
        "  counts: adapters=" + str(c["adapters"]) + " formats=" + str(c["formats"]) + " cases=" + str(c["cases"])
        + " passed=" + str(c["passed"]) + " failed=" + str(c["failed"]) + " not_tested=" + str(c["not_tested"])
        + " lossy_fields=" + str(c["lossy_fields"]) + " issues=" + str(c["issues"])
        + " invalid=" + str(c["invalid"]) + " stale=" + str(c["stale"]),
        "  issues:",
    ]
    for i in r["issues"]:
        lines.append("    - [" + i["kind"] + "] " + i["code"] + ": " + i["message"] + " (" + i["path"] + ")")
    if not r["issues"]:
        lines.append("    (none)")
    lines.append("verify_digest: " + r["verify_digest"])
    return NL.join(lines)


def cmd_show(args) -> Outcome:
    rec = am.show(matrix=_matrix(args), samples=_samples(args), expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_matrix(rec))


def cmd_list(args) -> Outcome:
    rec = am.list_adapters(matrix=_matrix(args), samples=_samples(args), expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_list(rec))


def cmd_query(args) -> Outcome:
    rec = am.query(getattr(args, "format"), direction=getattr(args, "direction", None), matrix=_matrix(args),
                   samples=_samples(args), expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_query(rec))


def cmd_loss_check(args) -> Outcome:
    rec = am.loss_check(getattr(args, "format"), getattr(args, "fields"), direction=getattr(args, "direction", None),
                        matrix=_matrix(args), samples=_samples(args), expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_loss(rec))


def cmd_report(args) -> Outcome:
    rec = am.report(matrix=_matrix(args), samples=_samples(args), expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_report(rec))


def cmd_verify(args) -> Outcome:
    rec = am.verify(matrix=_matrix(args), samples=_samples(args), expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_verify(rec))

def _render_test_report(r: dict) -> str:
    c = r["cases"]
    lines = [
        "adapter-matrix test-report: " + r["id"] + " version=" + r["version"]
        + " execution=" + r["execution"] + " verdict=" + r["verdict"],
        "  cases: total=" + str(c["total"]) + " passed=" + str(c["passed"])
        + " failed=" + str(c["failed"]) + " not_tested=" + str(c["not_tested"])
        + " · summary: pass=" + str(r["summary"]["pass"]) + " fail=" + str(r["summary"]["fail"])
        + " not_tested=" + str(r["summary"]["not_tested"]),
    ]
    for a in r["adapters"]:
        lines.append("  [" + a["id"] + "] format=" + a["format"] + " direction=" + a["direction"]
                     + " tested_status=" + a["tested_status"])
        for cse in a["cases"]:
            lines.append("    - " + cse["case_id"] + " declared=" + cse["declared_status"]
                         + " verdict=" + cse["verdict"] + " sample=" + cse["sample"]
                         + " sha256=" + cse["sample_sha256"] + " bytes=" + str(cse["sample_bytes"]))
    lines.append("matrix_digest: " + r["matrix_digest"])
    lines.append("test_report_digest: " + r["test_report_digest"])
    return NL.join(lines)


def cmd_test_report(args) -> Outcome:
    rec = am.test_report(matrix=_matrix(args), samples=_samples(args), expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_test_report(rec))
