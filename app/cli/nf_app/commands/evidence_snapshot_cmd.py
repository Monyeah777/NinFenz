"""V7-49 证据快照 CLI：nf evidence-snapshot capture|show|list|open|compare|verify（纯 Python）。"""
from __future__ import annotations

from .. import evidence_snapshot as es
from ..errors import AppError, error_info
from .common import Outcome

NL = chr(10)


def _finish(doc: dict, human: str, args) -> Outcome:
    code = es.failure_code(doc)
    if code is None:
        return Outcome(result=doc, human=human)
    msg = "evidence-snapshot 校验未通过：" + es.first_problem(doc)
    if getattr(args, "json", False):
        raise AppError(code, message=msg, result=doc)
    return Outcome(result=doc, human=human + NL + "错误 " + code + "：" + msg, exit=int(error_info(code)["exit"]))


def cmd_capture(args) -> Outcome:
    res = es.capture(
        list(getattr(args, "source", None) or []), as_of=getattr(args, "as_of", None),
        by=getattr(args, "by", None), at=getattr(args, "at", None), role=getattr(args, "role", None),
        item_id=getattr(args, "item_id", None), root=getattr(args, "root", None),
    )
    return Outcome(result=res, human=es.render_capture(res))


def cmd_show(args) -> Outcome:
    res = es.show_snapshot(args.snapshot, root=getattr(args, "root", None))
    human = res["human"] + NL + "show_digest=" + res["show_digest"]
    return _finish(res, human, args)


def cmd_list(args) -> Outcome:
    res = es.list_snapshots(root=getattr(args, "root", None))
    return Outcome(result=res, human=es.render_list(res))


def cmd_open(args) -> Outcome:
    res = es.open_snapshot(args.snapshot, item=getattr(args, "item", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=es.render_open(res))


def cmd_compare(args) -> Outcome:
    res = es.compare_current(
        args.snapshot, by=getattr(args, "by", None), at=getattr(args, "at", None),
        save=bool(getattr(args, "save", False)), root=getattr(args, "root", None),
    )
    human = es.render_compare(res)
    if getattr(args, "save", False):
        human += NL + "saved=" + es.COMPARE_DIR + "/" + res["id"] + ".json"
    return Outcome(result=res, human=human)


def cmd_verify(args) -> Outcome:
    res = es.verify(getattr(args, "target", None), root=getattr(args, "root", None))
    return _finish(res, es.render_verify(res), args)
