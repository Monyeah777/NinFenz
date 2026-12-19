"""V7-45 复现失败归因 CLI：nf repro-failure classify|show|verify|list（纯 Python，只读零写）。"""
from __future__ import annotations

from .. import repro_failure as rf
from ..errors import AppError, error_info
from .common import Outcome


def _finish(doc: dict, human: str, args) -> Outcome:
    code = rf.failure_code(doc)
    if code is None:
        return Outcome(result=doc, human=human)
    msg = "repro-failure 报告校验未通过：" + rf.first_problem(doc)
    if getattr(args, "json", False):
        raise AppError(code, message=msg, result=doc)
    return Outcome(result=doc, human=human, exit=int(error_info(code)["exit"]))


def cmd_classify(args) -> Outcome:
    res = rf.classify(args.expected, args.actual, getattr(args, "root", None))
    return Outcome(result=res, human=rf.render_report(res))


def cmd_verify(args) -> Outcome:
    res = rf.verify_report(args.report, getattr(args, "root", None), getattr(args, "expected", None), getattr(args, "actual", None))
    return _finish(res, rf.render_verify(res), args)


def cmd_show(args) -> Outcome:
    res = rf.show(args.report, getattr(args, "root", None), getattr(args, "expected", None), getattr(args, "actual", None))
    return _finish(res, rf.render_show(res), args)


def cmd_list(args) -> Outcome:
    res = rf.list_reports(getattr(args, "root", None))
    return Outcome(result=res, human=rf.render_list(res))
