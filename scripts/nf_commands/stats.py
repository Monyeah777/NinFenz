"""`nf stats`：自述数字实算（出口自动化 · check38 子扫描 1）。"""
from __future__ import annotations

import json
import sys

from core import repo_stats as rs


def run(args, root: str) -> int:
    if args.write:
        issues, stats = rs.write(root)
    else:
        issues, stats = rs.check(root)
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf stats（自述数字实算 · 真源 protocol/repo_stats.json）==")
        print("  官方核心：模块 %d · 管线 %s"
              % (stats["core_modules"], " / ".join(stats.get("core_pipelines") or [])))
        print("  社区规模：登记包 %d · 资产档 %d · 概念图 %d · 域包 %d/%d 细分"
              % (stats["registered_packs"], stats["pack_assets"], stats["concept_graphs"],
                 stats["domain_packs"], stats["subdivisions_total"]))
        print("  标准目录：%d 条（可达 %d / 不可达 %d · 机构 %d · %d 边） · 绑定 %d 条"
              % (stats["standards_total"], stats["standards_reachable"],
                 stats["standards_unreachable"], stats["standards_bodies"],
                 stats["standards_edges"], stats["standard_bindings"]))
        label = stats.get("check_label") or ("check1-" + str(stats["verify_checks"]))
        print("  质量凭证：verify %s 常驻（脚本 v%s） · 馆藏 %d 件"
              % (label, stats["verify_version"], stats["library_items"]))
        print("  模式：%s" % ("write（已重写生成区）" if args.write else "check（只校验）"))
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
    return 1 if issues else 0
