"""`nf market`：依赖闭包 + 挂载冲突预检（B4 CLI 先行；信息查询，冲突不阻断）。"""
from __future__ import annotations

import json
import os
import sys

from core import json_doc
from core.market_analyzer import conflicts, dependencies, grades_of_package, list_market
from core.registry_loader import load_registry
from core.registry_sync import check_registerable


def run(args, root: str, machine_fail) -> int:
    """nf market：依赖闭包 + 挂载冲突预检（B4 CLI 先行；信息查询，冲突不阻断）。"""
    import json

    from core.market_analyzer import conflicts, dependencies, grades_of_package, list_market
    from core.registry_loader import load_registry
    from core.registry_sync import check_registerable

    reg_path = args.registry or os.path.join(root, "desktop", "src", "core", "registry.json")
    doc_path = os.path.join(root, "02_联动注册表.md")

    # ---- list 目录视图（v2.5.0 Wave3）----
    if args.list:
        reg = load_registry(reg_path)
        items = list_market(reg, tier=args.tier)
        if args.json:
            import json as _json
            print(_json.dumps({
                "kind": "market-list",
                "tier": args.tier,
                "items": items,
            }, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        print(f"== nf market list{'（tier=' + args.tier + '）' if args.tier else ''} ==")
        _badge = {"official": "🏛官方", "community": "🌐社区", "experimental": "🧪实验"}
        for it in items:
            if it["kind"] == "module":
                print(f"  [{_badge[it['grade']]}] 模块 {it['id']} · {it['name']}")
            else:
                print(f"  [{_badge[it['grade']]}] 包 {it['id']} v{it['version']}"
                      f"（{it['modules']} 模块）")
        return 0

    if not args.pkg_dir:
        print("✗ 缺 pkg_dir（或加 --list 列目录）", file=sys.stderr)
        return 2
    pkg_id = os.path.basename(args.pkg_dir.rstrip("/\\"))

    with open(reg_path, encoding="utf-8") as f:
        reg = json_doc.loads(f.read(), dict, what=reg_path)
    prots = {p["id"]: p for p in reg.get("protocols", [])}
    with open(doc_path, encoding="utf-8") as f:
        doc = f.read()

    # 登记状态（复用 registry_sync 三要件校验；issue 即未就绪提示，不阻断查询）
    reg_issues = check_registerable(args.pkg_dir, doc)
    if pkg_id not in prots:
        if args.json:
            print(json.dumps({
                "kind": "market-package",
                "pkg_id": pkg_id,
                "registered": False,
                "issues": reg_issues,
            }, ensure_ascii=False, indent=2, sort_keys=True))
            return 1 if reg_issues else 0
        print("  ✗ 包 %s 不在 registry protocols[]——无 references 可查"
              "（修复指引：核对包名（`nf market --list` 可枚举已登记包）；若是新包，"
              "先按 02 §8.3 登记三要件完成登记）" % pkg_id)
        return 1 if reg_issues else 0

    # 加载各包 protocol.yaml 内容（data 供 dependencies/conflicts 用）
    import glob

    from core import lazy_yaml as _ly
    _yaml = _ly.module()
    if _yaml is None:
        # 审计 Y6（P1）：缺 PyYAML 不裸崩成「内部错误」，给可执行指引（降级靠 lazy_yaml 出声）。
        return machine_fail(args, "缺 PyYAML：无法读各包 protocol.yaml 的声明"
                                   "（修复指引：pip install pyyaml）", 1)
    data = {}
    for pf in sorted(glob.glob(os.path.join(root, "community", "*", "protocol.yaml"))):
        try:
            with open(pf, encoding="utf-8") as f:
                raw = _yaml.safe_load(f)
            data[raw["package"]["id"]] = raw
        except Exception:  # 尽力而为：跳过不可读/不可解析项（该类缺口由对应门禁与 AUD-0016 静默跳过清单另行报出）  # nosec B112 —— 尽力而为：跳过不可读/不可解析项（对应门禁另报；见 AUD-0016）
            continue  # best-effort 显式忽略（不可读/不可用属预期，由上层门禁另行报出）

    seen, dep_issues = dependencies(pkg_id, prots, data)
    cfl = conflicts(pkg_id, prots, data)
    # A6 质量分级徽章（v2.4.0）：官方核心/社区/实验
    grades = grades_of_package(prots, pkg_id)
    if args.json:
        print(json.dumps({
            "kind": "market-package",
            "pkg_id": pkg_id,
            "registered": True,
            "issues": reg_issues,
            "dependencies": sorted(seen),
            "dependency_issues": dep_issues,
            "conflicts": cfl,
            "grades": grades,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    print(f"== nf market {pkg_id} ==")
    print("  登记状态: %s" % ("在册（02 §8 + registry protocols[]）"
                              if not reg_issues else "; ".join(reg_issues)))
    if grades:
        _badge = {"official": "🏛官方", "community": "🌐社区", "experimental": "🧪实验"}
        badge_line = ", ".join(f"{m}({_badge[g]})" for m, g in grades.items())
        print(f"  分级徽章: {badge_line}")
    print("  依赖闭包: %s" % (", ".join(sorted(seen)) if seen else "无跨包引用"))
    for i in dep_issues:
        print(f"  [依赖] {i}")
    if cfl:
        for i in cfl:
            print(f"  [冲突] {i}")
    else:
        print("  挂载冲突: 无")
    return 0
