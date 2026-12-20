"""V7-37 delivery-spec source-create CLI：创建交付源 delivery-sources/<dsrc_id>.json（纯 Python）。"""
from __future__ import annotations

from .. import delivery_spec_source as dss
from .common import Outcome
from .delivery_spec_cmd import _root


def cmd_source_create(args) -> Outcome:
    res = dss.create_source(_root(args), getattr(args, "file", None), confirm=bool(getattr(args, "confirm", False)))
    src = res["source"]
    human = ("delivery-spec source-create ✓ · " + res["id"] + " · " + src["title"]
             + " · fields=" + str(res["fields_count"]) + " · 已写 " + res["path"]
             + " · source_digest=" + res["source_digest"])
    return Outcome(result=res, human=human)
