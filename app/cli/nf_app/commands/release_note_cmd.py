"""V7-47 发布说明自动草稿 CLI：nf release-note draft|show|list|edit|finalize|export|verify（纯 Python）。"""
from __future__ import annotations

from .. import release_note as rn
from ..errors import AppError, error_info
from .common import Outcome

NL = chr(10)


def _finish(doc: dict, human: str, args) -> Outcome:
    code = rn.failure_code(doc)
    if code is None:
        return Outcome(result=doc, human=human)
    msg = "release-note 校验未通过：" + rn.first_problem(doc)
    if getattr(args, "json", False):
        raise AppError(code, message=msg, result=doc)
    return Outcome(result=doc, human=human + NL + "错误 " + code + "：" + msg, exit=int(error_info(code)["exit"]))


def cmd_draft(args) -> Outcome:
    res = rn.draft_note(args.set, title=getattr(args, "title", None), version=getattr(args, "version", None), by=getattr(args, "by", None), at=getattr(args, "at", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=rn.render_write(res))


def cmd_edit(args) -> Outcome:
    res = rn.edit_note(args.note, by=args.by, title=getattr(args, "title", None), item_id=getattr(args, "item", None), text=getattr(args, "text", None), section_id=getattr(args, "section", None), heading=getattr(args, "heading", None), add_change_id=getattr(args, "add_change_id", None), add_text=getattr(args, "add_text", None), reason=getattr(args, "reason", None), at=getattr(args, "at", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=rn.render_write(res))


def cmd_finalize(args) -> Outcome:
    res = rn.finalize_note(args.note, by=args.by, reason=getattr(args, "reason", None), confirm=bool(args.confirm), at=getattr(args, "at", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=rn.render_write(res))


def cmd_show(args) -> Outcome:
    res = rn.show_note(args.note, root=getattr(args, "root", None))
    human = res["human"] + NL + "show_digest=" + res["show_digest"]
    return _finish(res, human, args)


def cmd_list(args) -> Outcome:
    res = rn.list_notes(root=getattr(args, "root", None))
    return Outcome(result=res, human=rn.render_list(res))


def cmd_export(args) -> Outcome:
    res = rn.export_note(args.note, getattr(args, "format", "md") or "md", out=getattr(args, "out", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=rn.export_file_text(res))


def cmd_verify(args) -> Outcome:
    res = rn.verify(getattr(args, "note", None), export=getattr(args, "export", None), root=getattr(args, "root", None))
    return _finish(res, rn.render_verify(res), args)

