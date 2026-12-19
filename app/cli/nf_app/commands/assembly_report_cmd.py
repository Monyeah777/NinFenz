"""V7-50 装配说明报告 CLI：nf assembly-report generate|show|list|attach|omit|verify（纯 Python）。"""
from __future__ import annotations

from .. import assembly_report as ar
from ..errors import AppError, error_info
from .common import Outcome

NL = chr(10)


def _finish(doc: dict, human: str, args) -> Outcome:
    code = ar.failure_code(doc)
    if code is None:
        return Outcome(result=doc, human=human)
    msg = "assembly-report 校验未通过：" + ar.first_problem(doc)
    if getattr(args, "json", False):
        raise AppError(code, message=msg, result=doc)
    return Outcome(result=doc, human=human + NL + "错误 " + code + "：" + msg, exit=int(error_info(code)["exit"]))


def cmd_generate(args) -> Outcome:
    if getattr(args, "include", False):
        include = True
    elif getattr(args, "omit", False) or getattr(args, "no_report", False):
        include = False
    else:
        include = None
    res = ar.generate(
        args.receipt, root=getattr(args, "root", None), gaps=getattr(args, "gaps", None),
        deliverable=getattr(args, "deliverable", None), by=getattr(args, "by", None),
        at=getattr(args, "at", None), include=include, omit_reason=getattr(args, "omit_reason", None),
    )
    r = res["report"]
    human = r["human"] + NL + "report_id=" + res["id"] + " report_digest=" + res["report_digest"] + " attached=" + ("true" if res["attached"] else "false")
    if not res["attached"]:
        human += " omit_reason=" + str(res.get("omit_reason", "")) + "（关闭此可选说明不影响交付）"
    human += NL + "report_path=" + res["report_path"] + " changed=" + ("true" if res["changed"] else "false")
    return Outcome(result=res, human=human)


def cmd_show(args) -> Outcome:
    res = ar.show_report(args.report, root=getattr(args, "root", None))
    human = res["human"] + NL + "state=" + res["state"] + " report_digest=" + str(res["report_digest"] or "") + NL + "show_digest=" + res["show_digest"]
    return _finish(res, human, args)


def cmd_list(args) -> Outcome:
    res = ar.list_reports(root=getattr(args, "root", None))
    return Outcome(result=res, human=ar.render_list(res))


def cmd_attach(args) -> Outcome:
    res = ar.attach(args.report, root=getattr(args, "root", None), by=getattr(args, "by", None),
                    at=getattr(args, "at", None), reason=getattr(args, "reason", None))
    human = ("装配说明报告 " + res["id"] + " 已附加到交付（attached=true，changed="
             + ("true" if res["changed"] else "false") + "）；report_digest=" + res["report_digest"] + "；不影响既有来源记录")
    return Outcome(result=res, human=human)


def cmd_omit(args) -> Outcome:
    res = ar.omit(args.report, root=getattr(args, "root", None), by=getattr(args, "by", None),
                  at=getattr(args, "at", None), reason=getattr(args, "reason", None))
    human = ("装配说明报告 " + res["id"] + " 未附加到交付（attached=false，changed="
             + ("true" if res["changed"] else "false") + "，omit_reason=" + str(res.get("omit_reason", ""))
             + "）；关闭此可选说明不影响交付；report_digest=" + res["report_digest"])
    return Outcome(result=res, human=human)


def cmd_verify(args) -> Outcome:
    res = ar.verify(getattr(args, "report", None), root=getattr(args, "root", None))
    return _finish(res, ar.render_verify(res), args)

