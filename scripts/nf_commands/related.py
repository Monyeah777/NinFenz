"""`nf related`：41 波C C4 —— 图书馆 See-Also 人读引用链（含模块级依赖图）。"""
from __future__ import annotations

import json as _json
import os
import re as _re


def run(args, root: str, machine_fail) -> int:
    """nf related：41 波C C4 —— 图书馆 See-Also 人读引用链（含模块级依赖图）。"""
    import json as _json
    import re as _re

    from core import module_lifecycle as ml
    from core.impact_check import impact_of_change
    from core.market_analyzer import related_of
    from core.registry_loader import load_registry
    reg_path = args.registry or os.path.join(root, "desktop", "src", "core", "registry.json")
    # 口径统一（2026-10-01）：目标不在册时**不得**回 rc=0「关联条目：—」——那是**错的事实**
    # （用户会把「名字查错了」读成「它没有关联」）。与同族反查 `nf impact` / `nf who-refers`
    # 用同一判据、同一指引。
    target = str(args.target).strip()          # 标识符入参裁空白（见 who-refers 同款注释）
    probe = impact_of_change(load_registry(reg_path), target)
    if probe.get("error"):
        return machine_fail(
            args, "%s（修复指引：目标须是 registry 在册的 module / protocol id"
                  "（如 M00 / 通用:M10）；`nf market --list` 与 `nf module ls` 可枚举）"
                  % probe["error"], 1)
    try:
        with open(reg_path, encoding="utf-8") as fh:
            reg = _json.load(fh)
        prots = {p["id"]: p for p in reg.get("protocols", [])}
        owner = {}
        for pid in reg.get("protocols", []):
            for m in pid.get("module_ids") or []:
                owner.setdefault(m, pid.get("id"))
        for m in reg.get("modules", []):
            owner.setdefault(m.get("id"), "官方核心")
        fence_re = _re.compile(r"```yaml(.*?)```", _re.S)
        id_re = _re.compile(r"(?m)^\s*id:\s*(M\d+)")
        inp_re = _re.compile(r"(?ms)^\s*inputs:\s*\[(.*?)\]")
        graph = {}
        for rel in ml.iter_module_files(root):
            txt = ml.read_text(root, rel)
            for fence in fence_re.findall(txt):
                if "machine_contract:" not in fence:
                    continue
                im = id_re.search(fence)
                if not im:
                    continue
                iv = inp_re.search(fence)
                ins = set()
                if iv:
                    for x in _re.split(r"[,\s]+", iv.group(1).strip()):
                        if x and not x.startswith("#"):
                            ins.add(x)
                graph.setdefault(im.group(1), set()).update(ins)
        r = related_of(target, prots, module_graph=graph, owner_map=owner)
        if args.json:
            print(_json.dumps(r, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        print("== nf related（See-Also · 相关条目 + 引用链）==")
        print("  目标：%s（%s）" % (r["target"], r["kind"]))
        print("  关联条目（引用了谁 / 依赖链）：%s" % ("、".join(r["refs"]) or "—"))
        print("  反向引用方（谁引用我）：%s" % ("、".join(r["referenced_by"]) or "—"))
        print("  相关模块互见：%s" % ("、".join(r["related_modules"]) or "—"))
        return 0
    except _json.JSONDecodeError as exc:
        # 在场但不是合法 registry JSON（形状不符）⇒ 给口径，不冒裸解析错（2026-09-30 同族扫）。
        return machine_fail(
            args, "registry 不是合法 JSON：%s（修复指引：`--registry` 给 registry.json 的"
                  "**文件**路径（缺省 = desktop/src/core/registry.json）；`nf doctor` 可体检）"
                  % exc)
    except (OSError, ValueError, KeyError) as exc:
        return machine_fail(args, str(exc))
