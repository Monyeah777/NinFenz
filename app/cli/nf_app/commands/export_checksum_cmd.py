"""V7-52 导出校验清单 CLI：nf export-checksum generate|verify|show|list（纯 Python）。"""
from __future__ import annotations

from .. import export_checksum as xc
from ..errors import AppError, error_info
from .common import Outcome

NL = chr(10)


def _dir_arg(args) -> str | None:
    return getattr(args, "dir_opt", None) or getattr(args, "dir", None)


def _finish(doc: dict, human: str, args) -> Outcome:
    code = xc.failure_code(doc)
    if code is None:
        return Outcome(result=doc, human=human)
    msg = "export-checksum 校验未通过：" + xc.first_problem(doc)
    if getattr(args, "json", False):
        raise AppError(code, message=msg, result=doc)
    return Outcome(result=doc, human=human + NL + "错误 " + code + "：" + msg, exit=int(error_info(code)["exit"]))


def cmd_generate(args) -> Outcome:
    res = xc.generate(_dir_arg(args), from_receipt=getattr(args, "from_receipt", None),
                      at=getattr(args, "at", None), by=getattr(args, "by", None))
    return Outcome(result=res, human=xc.render_generate(res))


def cmd_verify(args) -> Outcome:
    res = xc.verify(_dir_arg(args), receipt=getattr(args, "receipt", None))
    return _finish(res, xc.render_verify(res), args)


def cmd_show(args) -> Outcome:
    res = xc.show(_dir_arg(args))
    return _finish(res, xc.render_show(res), args)


def cmd_list(args) -> Outcome:
    res = xc.list_manifests(_dir_arg(args))
    return Outcome(result=res, human=xc.render_list(res))

