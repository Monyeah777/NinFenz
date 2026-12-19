"""V7-48 任意两版比较 CLI：nf compare-version versions|diff|save|jump|list|show|verify（纯 Python）。"""
from __future__ import annotations

from .. import compare_version as cv
from ..errors import AppError, error_info
from .common import Outcome

NL = chr(10)


def _finish(doc: dict, human: str, args) -> Outcome:
    code = cv.failure_code(doc)
    if code is None:
        return Outcome(result=doc, human=human)
    msg = "compare-version 校验未通过：" + cv.first_problem(doc)
    if getattr(args, "json", False):
        raise AppError(code, message=msg, result=doc)
    return Outcome(result=doc, human=human + NL + "错误 " + code + "：" + msg, exit=int(error_info(code)["exit"]))


def _only_changes(args) -> bool:
    return not bool(getattr(args, "all_rows", False))


def cmd_versions(args) -> Outcome:
    res = cv.list_versions(root=getattr(args, "root", None))
    return Outcome(result=res, human=cv.render_versions(res))


def cmd_diff(args) -> Outcome:
    if getattr(args, "save", False):
        res = cv.save_report(args.a, args.b, only_changes=_only_changes(args), by=getattr(args, "by", None), at=getattr(args, "at", None), root=getattr(args, "root", None))
        return Outcome(result=res, human=cv.render_write(res) + NL + NL + cv.render_report(res["report"]))
    res = cv.compare(args.a, args.b, only_changes=_only_changes(args), by=getattr(args, "by", None), at=getattr(args, "at", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=cv.render_report(res))


def cmd_save(args) -> Outcome:
    res = cv.save_report(args.a, args.b, only_changes=_only_changes(args), by=getattr(args, "by", None), at=getattr(args, "at", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=cv.render_write(res))


def cmd_jump(args) -> Outcome:
    res = cv.jump(args.report, args.row, args.side, root=getattr(args, "root", None))
    return Outcome(result=res, human=res["human"])


def cmd_show(args) -> Outcome:
    res = cv.show_report(args.report, root=getattr(args, "root", None))
    human = res["human"] + NL + "show_digest=" + res["show_digest"]
    return _finish(res, human, args)


def cmd_list(args) -> Outcome:
    res = cv.list_reports(root=getattr(args, "root", None))
    return Outcome(result=res, human=cv.render_list(res))


def cmd_verify(args) -> Outcome:
    res = cv.verify(getattr(args, "report", None), root=getattr(args, "root", None))
    return _finish(res, cv.render_verify(res), args)
