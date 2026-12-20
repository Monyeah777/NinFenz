"""V7-36 multiform source-create / item-create CLI：创建多形源与形态项（纯 Python）。"""
from __future__ import annotations

from .. import multiform_create as mc
from .common import Outcome
from .multiform_cmd import _root


def cmd_source_create(args) -> Outcome:
    res = mc.create_source(_root(args), getattr(args, "file", None), confirm=bool(getattr(args, "confirm", False)))
    human = ("multiform source-create ✓ · " + res["source_id"]
             + (" · idempotent（已存在且字节一致，未写）" if res["idempotent"] else " · 已写 " + res["path"])
             + " · paragraphs=" + str(res["paragraphs"]) + " · raw_digest=" + res["raw_digest"]
             + " · result_digest=" + res["result_digest"])
    return Outcome(result=res, human=human)


def cmd_item_create(args) -> Outcome:
    res = mc.create_item(_root(args), getattr(args, "file", None), confirm=bool(getattr(args, "confirm", False)))
    human = ("multiform item-create ✓ · " + res["item_id"] + " [" + res["form"] + "]"
             + (" · idempotent（已存在且字节一致，未写）" if res["idempotent"] else " · 已写 " + res["path"])
             + " · item_digest=" + res["item_digest"] + " · result_digest=" + res["result_digest"])
    return Outcome(result=res, human=human)
