"""V7-46 变更集 CLI：nf change-set diff|create|update|review|show|list|search|export|link-release|verify（纯 Python）。"""
from __future__ import annotations

from .. import change_set as cs
from ..canonical import canonical_text
from ..errors import AppError, error_info
from .common import Outcome

NL = chr(10)


def _finish(doc: dict, human: str, args) -> Outcome:
    code = cs.failure_code(doc)
    if code is None:
        return Outcome(result=doc, human=human)
    msg = "change-set 校验未通过：" + cs.first_problem(doc)
    if getattr(args, "json", False):
        raise AppError(code, message=msg, result=doc)
    return Outcome(result=doc, human=human + NL + "错误 " + code + "：" + msg, exit=int(error_info(code)["exit"]))


def cmd_diff(args) -> Outcome:
    res = cs.diff_sources(args.old, args.new, root=getattr(args, "root", None))
    return Outcome(result=res, human=cs.render_diff(res))


def cmd_create(args) -> Outcome:
    res = cs.create_set(args.old, args.new, title=getattr(args, "title", None), by=getattr(args, "by", None), at=getattr(args, "at", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=cs.render_write(res))


def cmd_update(args) -> Outcome:
    res = cs.update_set(args.set, title=getattr(args, "title", None), by=getattr(args, "by", None), at=getattr(args, "at", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=cs.render_write(res))


def cmd_review(args) -> Outcome:
    decision = "accepted" if args.accept else "rejected"
    res = cs.review_set(args.set, change_id=args.id, decision=decision, by=args.by, at=getattr(args, "at", None),
                        why=getattr(args, "why", None), impact=getattr(args, "impact", None),
                        category=getattr(args, "category", None), reason=getattr(args, "reason", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=cs.render_write(res))


def cmd_show(args) -> Outcome:
    res = cs.show_set(args.set, root=getattr(args, "root", None))
    human = res["human"] + NL + "show_digest=" + res["show_digest"]
    return _finish(res, human, args)


def cmd_list(args) -> Outcome:
    res = cs.list_sets(root=getattr(args, "root", None))
    return Outcome(result=res, human=cs.render_list(res))


def cmd_search(args) -> Outcome:
    res = cs.search_set(args.set, term=getattr(args, "term", None), path=getattr(args, "path", None), category=getattr(args, "category", None), kind=getattr(args, "kind", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=cs.render_search(res))


def cmd_export(args) -> Outcome:
    res = cs.export_set(args.set, args.format, out=getattr(args, "out", None), root=getattr(args, "root", None))
    human = res["content"] if res["format"] == "md" else canonical_text(res["content"])
    return Outcome(result=res, human=human)


def cmd_link_release(args) -> Outcome:
    res = cs.link_release(args.set, version=args.version, release_id=args.release_id, by=args.by, confirm=bool(args.confirm), at=getattr(args, "at", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=cs.render_write(res))


def cmd_verify(args) -> Outcome:
    res = cs.verify(getattr(args, "set", None), export=getattr(args, "export", None), root=getattr(args, "root", None))
    return _finish(res, cs.render_verify(res), args)
