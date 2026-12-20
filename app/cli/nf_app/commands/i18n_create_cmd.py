"""V7-38 i18n asset-create CLI：创建多语言源 / 术语表 / 翻译记忆（纯 Python）。"""
from __future__ import annotations

from .. import i18n_create as ic
from .common import Outcome
from .i18n_cmd import _root


def _human(res: dict) -> str:
    return ("i18n " + res["action"] + " ✓ · " + ("id=" + res["id"] if res["id"] else "locale=" + str(res["locale"]))
            + (" · idempotent（已存在且字节一致，未写）" if res["idempotent"] else " · 已写 " + res["path"])
            + " · items=" + str(res["items"]) + " · digest=" + res["digest"]
            + " · result_digest=" + res["result_digest"])


def cmd_source_create(args) -> Outcome:
    res = ic.create_source(_root(args), getattr(args, "file", None), confirm=bool(getattr(args, "confirm", False)))
    return Outcome(result=res, human=_human(res))


def cmd_termbase_create(args) -> Outcome:
    res = ic.create_termbase(_root(args), getattr(args, "file", None), confirm=bool(getattr(args, "confirm", False)))
    return Outcome(result=res, human=_human(res))


def cmd_tm_create(args) -> Outcome:
    res = ic.create_tm(_root(args), getattr(args, "file", None), confirm=bool(getattr(args, "confirm", False)))
    return Outcome(result=res, human=_human(res))
