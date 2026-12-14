"""`nf impact <target>`：拟删除目标（module/protocol）的破坏性影响预检（A4 前置）。"""
from __future__ import annotations

import os

from core.impact_check import impact_of_change
from core.registry_loader import load_registry


def run(args, root: str) -> int:
    """nf impact <target>：拟删除目标（module/protocol）的破坏性影响预检（A4 前置）。

    --check 门禁模式：破坏性变更（module 被引用/官方在册，或整包删除有引用方）
    exit 1——镜像 verify 铁律，供变更前门禁接线。
    """
    from core.impact_check import impact_of_change
    from core.registry_loader import load_registry

    target = str(args.target).strip()          # 标识符入参裁空白（见 who-refers 同款注释）
    reg_path = args.registry or os.path.join(root, "desktop", "src", "core", "registry.json")
    reg = load_registry(reg_path)
    im = impact_of_change(reg, target)
    print(f"== 删除影响面预检: {target} ==")
    if im.get("error"):
        print(f"  [拒绝] {im['error']}（修复指引：目标须是 registry 在册的 module / protocol id"
              f"（如 M00 / 通用:M10 / legacy-sample-a）；`nf market --list` 与 `nf module ls` 可枚举"
                  f"）")
        return 1

    if "module_id" in im:                     # module 级
        refs = im["referenced_by"]
        print(f"  类型: module（官方在册 {im['in_official_core'] or '无'} · "
              f"属包 {im['in_packages'] or '无'}）")
        if not refs and not im["in_official_core"]:
            print("  无破坏性影响（无引用方且非官方核心——可安全移除）")
            return 0
        for r in refs:
            ro = "只读" if r.get("asset_readonly") else ""
            print(f"  破坏性: 被 {r['protocol']} 引用（引用声明源 {r['source_package']}"
                  f"，asset_readonly {ro or 'false'}）")
        if im["in_official_core"]:
            print(f"  破坏性: 官方核心在册 {im['in_official_core']}（删官方核心 = 协议事故）")
        return 1 if args.mode == "check" else 0
    # protocol 级（整包删除）
    refs = im["referenced_by_packages"]
    print(f"  类型: protocol 整包（module_ids {im['module_ids'] or '无'}）")
    if not refs:
        print("  无破坏性影响（无其它包引用本包模块——可安全移除，自身 references 随之消失）")
        return 0
    for r in refs:
        print(f"  破坏性: 被 {r['protocol']} 引用（引用声明源 {r['source_package']}）")
    return 1 if args.mode == "check" else 0
