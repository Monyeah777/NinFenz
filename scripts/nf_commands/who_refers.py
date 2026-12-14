"""`nf who-refers <module_id>`：谁在 references 中引用了该模块（A2 反查）。"""
from __future__ import annotations

import os


def run(args, root: str, machine_fail) -> int:
    """nf who-refers <module_id>：谁在 references 中引用了该模块（A2 反查）。"""
    from core.impact_check import impact_of_change
    from core.registry_loader import load_registry
    from core.retriever import referenced_by

    # 口径统一（2026-10-01）：**标识符**输入一律 `strip()`（粘贴时常带看不见的尾随空格）。
    # 实测：`nf who-refers "M90 "` / `nf related "M90 "` / `nf impact "M90 "` 此前判「不在册」
    # ——那是假事实（id 本来就是对的）；而 `library show` / `decisions show` / `patterns show`
    # 早就裁了。**路径类入参不裁**（POSIX 下尾随空格是合法文件名）。
    mid = str(args.module_id).strip()
    reg_path = args.registry or os.path.join(root, "desktop", "src", "core", "registry.json")
    # 口径统一（2026-09-30）：目标不在册时**不得**报「无（无人引用）」——那是**错的事实**
    # （用户会把「查错了名字」读成「没人引用它」）。与 `nf impact`（同族反查）同一判据、
    # 同一指引：先问 `impact_of_change` 目标是否在册，miss 即拒。
    probe = impact_of_change(load_registry(reg_path), mid)
    if probe.get("error"):
        return machine_fail(
            args, "%s（修复指引：目标须是 registry 在册的 module / protocol id"
                  "（如 M00 / 通用:M10）；`nf market --list` 与 `nf module ls` 可枚举）"
                  % probe["error"], 1)
    refs = referenced_by(mid, path=reg_path)
    print(f"== 谁引用了 {mid} ==")
    if not refs:
        print("  无（registry protocols[].references 中无引用）")
        return 0
    for r in refs:
        ro = "只读" if r.get("asset_readonly") else ""
        print(f"  {r['referrer']} → {r['source_package']}.{r['module_id']} {ro}")
    return 0
