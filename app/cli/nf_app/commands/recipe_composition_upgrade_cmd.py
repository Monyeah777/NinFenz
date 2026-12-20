"""V7-11 recipe-composition apply-upgrade CLI：真实升级组合组件钉住版本并写新版组合（纯 Python）。"""
from __future__ import annotations

from .. import recipe_composition_upgrade as rcu
from .common import Outcome
from .recipe_composition_cmd import _root


def cmd_apply_upgrade(args) -> Outcome:
    res = rcu.apply_upgrade(_root(args), getattr(args, "ref", None), file_path=getattr(args, "file", None),
                            new_id=getattr(args, "new_id", None), new_version=getattr(args, "version", None),
                            allow_breaking=bool(getattr(args, "allow_breaking", False)),
                            only_steps=getattr(args, "step", None), confirm=bool(getattr(args, "confirm", False)))
    lines = ["recipe-composition apply-upgrade · action=" + res["action"] + " · " + res["source_id"] + " v"
             + str(res["source_version"]) + " → " + res["new_id"] + " v" + str(res["new_version"])
             + (" · 已写 " + res["target_path"] if res["written"] else (" · idempotent（目标已存在且等价）" if res["idempotent"] else " · 未写"))]
    for u in res["upgraded"]:
        lines.append("  ↑ " + u["step_id"] + " " + u["recipe_id"] + " " + u["from_version"] + " → " + u["to_version"]
                     + " · digest " + u["from_digest"][:12] + "… → " + u["to_digest"][:12] + "…")
    if res["skipped_breaking"]:
        lines.append("  跳过 breaking 接口组件（默认不自动升级；确认兼容后可 --allow-breaking）：" + ",".join(res["skipped_breaking"]))
    if res["new_digest"]:
        lines.append("  composition_digest=" + res["new_digest"])
    lines.append("target_path=" + res["target_path"])
    lines.append("result_digest=" + res["result_digest"])
    return Outcome(result=res, human="\n".join(lines))
