"""`nf explain`：41 波C C5 —— check 修复指引（缺什么/补什么/示例）。"""
from __future__ import annotations

import sys


def run(args, check_guide) -> int:
    """nf explain：41 波C C5 —— check 修复指引（缺什么/补什么/示例）。"""
    key = args.check.strip().lower()
    if key in ("all", ""):
        print("== nf explain all（check 修复指引全量）==")
        for k in sorted(check_guide):
            print("  check%s：%s" % (k, check_guide[k]))
        return 0
    if key.startswith("check"):
        key = key[5:]
    guide = check_guide.get(key)
    if not guide:
        print("  ✗ 未知 check：%s（可用 all 看全量）" % args.check, file=sys.stderr); return 2
    print("== nf explain check%s ==" % key)
    print("  %s" % guide); return 0
