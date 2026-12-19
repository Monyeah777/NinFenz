"""V7-44 只验不建 CLI：nf verify-only verify|show|list（纯 Python，只读零写）。"""
from __future__ import annotations

from .. import verify_only as vo
from ..errors import AppError, error_info
from .common import Outcome


def _finish(doc: dict, human: str, args) -> Outcome:
    code = vo.failure_code(doc)
    if code is None:
        return Outcome(result=doc, human=human)
    msg = "verify-only 校验未通过：" + vo.first_problem(doc)
    if getattr(args, "json", False):
        raise AppError(code, message=msg, result=doc)
    return Outcome(result=doc, human=human, exit=int(error_info(code)["exit"]))


def cmd_verify(args) -> Outcome:
    res = vo.verify(args.manifest, getattr(args, "root", None))
    return _finish(res, vo.render_verify(res), args)


def cmd_show(args) -> Outcome:
    res = vo.show(args.manifest, getattr(args, "root", None))
    return _finish(res, vo.render_show(res), args)


def cmd_list(args) -> Outcome:
    res = vo.list_manifests(getattr(args, "root", None))
    return Outcome(result=res, human=vo.render_list(res))
