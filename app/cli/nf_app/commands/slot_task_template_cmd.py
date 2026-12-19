"""V7-65 slot-template CLI：nf slot-template publish|list|show|diff|instantiate(render)|instances|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import slot_task_template as stt
from ..errors import AppError
from .common import Outcome


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = (os.environ.get("NFSTUDIO_HOME") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        return (Path(local) / "NFStudio").resolve()
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _out(res: dict, human: str = "") -> Outcome:
    return Outcome(result=res, human=human)


def cmd_publish(args) -> Outcome:
    res = stt.publish(_root(args), input=getattr(args, "input", None))
    return _out(res, stt.human_publish(res))


def cmd_list(args) -> Outcome:
    res = stt.list_templates(_root(args), name=getattr(args, "name", None))
    return _out(res, stt.human_list(res))


def cmd_show(args) -> Outcome:
    res = stt.show(_root(args), args.template_ref, expect_digest=getattr(args, "expect_digest", None))
    return _out(res, stt.human_show(res))


def cmd_diff(args) -> Outcome:
    res = stt.diff(_root(args), args.name, args.old, args.new)
    return _out(res, stt.human_diff(res))


def cmd_instantiate(args) -> Outcome:
    pos = getattr(args, "template_ref", None)
    opt = getattr(args, "template_opt", None)
    if pos is not None and opt is not None and pos != opt:
        raise AppError("NF-STT-001", message="位置参数模板引用 %r 与 --template %r 冲突，只能给一个" % (pos, opt), fix=stt._FIX["NF-STT-001"], path="$.template")
    ref = pos if pos is not None else opt
    res = stt.instantiate(
        _root(args), ref, doc=getattr(args, "doc", None), slot_id=getattr(args, "slot_id", None),
        variables=getattr(args, "variables", None), by=getattr(args, "by", None), at=getattr(args, "at", None),
    )
    return _out(res, stt.human_instantiate(res))


def cmd_instances(args) -> Outcome:
    res = stt.list_instances(_root(args))
    return _out(res, stt.human_instances(res))


def cmd_verify(args) -> Outcome:
    res = stt.verify(_root(args), getattr(args, "target", None), expect_digest=getattr(args, "expect_digest", None))
    state = res.get("state")
    first = (res.get("issues") or [{}])[0]
    if state == "invalid":
        raise AppError("NF-STT-003", message="slot-template 校验未通过（invalid）：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), fix=stt._FIX["NF-STT-003"], result=res)
    if state == "stale":
        raise AppError("NF-STT-004", message="slot-template 已 stale：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), fix=stt._FIX["NF-STT-004"], result=res)
    return _out(res, stt.human_verify(res))
