"""V7-51 长期复现档案 CLI：nf preservation-archive create|add|list|show|open|lookup|verify（纯 Python）。"""
from __future__ import annotations

from .. import preservation_archive as pa
from ..errors import AppError, error_info
from .common import Outcome

NL = chr(10)


def _finish(doc: dict, human: str, args) -> Outcome:
    code = pa.failure_code(doc)
    if code is None:
        return Outcome(result=doc, human=human)
    msg = "preservation-archive 校验未通过：" + pa.first_problem(doc)
    if getattr(args, "json", False):
        raise AppError(code, message=msg, result=doc)
    return Outcome(result=doc, human=human + NL + "错误 " + code + "：" + msg, exit=int(error_info(code)["exit"]))


def _items_from_args(args) -> list[dict]:
    sources = list(getattr(args, "source", None) or [])
    kinds = list(getattr(args, "kind", None) or [])
    names = list(getattr(args, "name", None) or [])
    versions = list(getattr(args, "version", None) or [])
    if not sources:
        pa._err("NF-PAR-001", "create 至少需要一个 --source PATH（并配套 --kind/--name/--version）")
    if not (len(sources) == len(kinds) == len(names) == len(versions)):
        pa._err("NF-PAR-001", "--source/--kind/--name/--version 必须一一对应且数量相同（source=" + str(len(sources))
                + ", kind=" + str(len(kinds)) + ", name=" + str(len(names)) + ", version=" + str(len(versions)) + "）")
    return [{"kind": k, "name": n, "version": v, "source": s} for k, n, v, s in zip(kinds, names, versions, sources)]


def cmd_create(args) -> Outcome:
    items = _items_from_args(args)
    res = pa.archive(items, title=getattr(args, "title", None), by=getattr(args, "by", None),
                     at=getattr(args, "at", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=pa.render_create(res))


def cmd_add(args) -> Outcome:
    res = pa.archive([{"kind": getattr(args, "kind", None), "name": getattr(args, "name", None),
                       "version": getattr(args, "version", None), "source": getattr(args, "source", None)}],
                     title=getattr(args, "title", None), by=getattr(args, "by", None),
                     at=getattr(args, "at", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=pa.render_create(res))


def cmd_show(args) -> Outcome:
    res = pa.show_archive(args.archive, root=getattr(args, "root", None))
    return _finish(res, pa.render_show(res), args)


def cmd_list(args) -> Outcome:
    res = pa.list_archives(root=getattr(args, "root", None))
    return Outcome(result=res, human=pa.render_list(res))


def cmd_open(args) -> Outcome:
    res = pa.open_archive(args.archive, item=getattr(args, "item", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=pa.render_open(res))


def cmd_lookup(args) -> Outcome:
    res = pa.lookup_archive(kind=getattr(args, "kind", None), name=getattr(args, "name", None),
                            version=getattr(args, "version", None), root=getattr(args, "root", None))
    return Outcome(result=res, human=pa.render_lookup(res))


def cmd_verify(args) -> Outcome:
    res = pa.verify(getattr(args, "target", None), root=getattr(args, "root", None))
    return _finish(res, pa.render_verify(res), args)

