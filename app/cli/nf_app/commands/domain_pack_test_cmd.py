"""V6-68 域包契约测试套件 CLI：nf pack test <dir|zip> / nf pack verify-report --file <report.json>。

只读：不改 pack.json/contract.json/包内任何文件；失败 check 走报告（AppError NF-DPT-001 带 result=report）。
"""
from __future__ import annotations

import json
from pathlib import Path

from .. import domain_pack_test as engine
from ..errors import AppError
from .common import Outcome


def _convert(exc: engine.DomainPackTestError) -> AppError:
    return AppError(exc.code, message=exc.message, fix=exc.fix, path=exc.path)


def _loc(check: dict) -> str:
    loc = check.get("location") or {}
    text = str(loc.get("file") or "$")
    path = str(loc.get("path") or "$")
    if path != "$":
        text += "#" + path
    if loc.get("line"):
        text += ":%s" % loc["line"]
    return text


def _human(report: dict) -> str:
    s = report["summary"]
    head = "nf pack test %s · pack=%s@%s digest=%s · %s · total=%d passed=%d failed=%d skipped=%d · report_digest=%s" % (
        report["source"]["path"], report["pack"]["id"] or "-", report["pack"]["version"] or "-",
        report["pack"]["digest"] or "-", "OK" if report["ok"] else "FAIL",
        s["total"], s["passed"], s["failed"], s["skipped"], report["report_digest"])
    lines = [head]
    for c in report["checks"]:
        code = (" [" + c["code"] + "]") if c.get("code") else ""
        lines.append("  %-4s %-11s %s%s @ %s" % (c["status"].upper(), c["kind"], c["id"], code, _loc(c)))
        if c["status"] != "pass":
            lines.append("       %s" % c["message"])
            if c.get("fix"):
                lines.append("       fix: %s" % c["fix"])
    return "\n".join(lines)


def cmd_test(args) -> Outcome:
    try:
        report = engine.test_pack(getattr(args, "target"), profile_path=getattr(args, "profile", None))
    except engine.DomainPackTestError as exc:
        raise _convert(exc) from exc
    if report["ok"]:
        return Outcome(result=report, human=_human(report), exit=0)
    failed = [c for c in report["checks"] if c["status"] == "fail"]
    first = failed[0] if failed else {}
    s = report["summary"]
    raise AppError(
        "NF-DPT-001",
        message="域包契约测试失败：total=%d passed=%d failed=%d skipped=%d；首错 [%s] %s @ %s：%s" % (
            s["total"], s["passed"], s["failed"], s["skipped"], first.get("kind", "?"), first.get("id", "?"),
            _loc(first), first.get("message", "")),
        fix=first.get("fix") or "按 report.checks 逐项修复后重跑 nf pack test",
        path=first.get("location", {}).get("path", "$"),
        result=report,
    )


def cmd_verify_report(args) -> Outcome:
    p = Path(args.file)
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except OSError as exc:
        raise AppError("NF-DPT-002", message="报告文件不可读：%s（%s）" % (args.file, exc),
                       fix="给 nf pack test --json 保存下来的报告文件（JSON 对象）", path=str(args.file)) from exc
    except ValueError as exc:
        raise AppError("NF-DPT-002", message="报告文件不是合法 JSON：%s（%s）" % (args.file, exc),
                       fix="提交 nf-domain-pack-test-report/1 JSON", path=str(args.file)) from exc
    res = engine.verify_report(doc)
    if not res["ok"]:
        first = res["issues"][0] if res["issues"] else {}
        raise AppError("NF-DPT-005",
                       message="测试报告校验失败（%d 项）：[%s] %s at %s：%s" % (
                           len(res["issues"]), first.get("code", "?"), first.get("message", ""),
                           first.get("path", "$"), ""),
                       fix=first.get("fix") or "用 nf pack test 重新生成报告；不要手改 report_digest/summary/checks",
                       path=first.get("path", "$"), result=res)
    human = "nf pack test report VERIFY OK · checks=%d · report_digest=%s · computed=%s" % (
        res["checks"], res["report_digest"], res["computed"])
    return Outcome(result=res, human=human)

