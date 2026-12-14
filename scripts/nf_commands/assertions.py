"""`nf assertions`：跑数据化断言表（封闭 kind 集，不引第三方）。"""
from __future__ import annotations

import json
import sys

from core import assertions as at


def run(args, root: str) -> int:
    """nf assertions：跑数据化断言表（封闭 kind 集，不引第三方）。"""
    import json as json

    from core import assertions as at
    results, issues = at.run(root)
    cap_stats = at.capability_report(root)[1]
    if args.json:
        print(json.dumps({"kind": "assertions", "results": results,
                           "capabilities": cap_stats, "issues": issues},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf assertions（%d 条 · kind 封闭集 %s）=="
              % (len(results), "/".join(at.KINDS)))
        if cap_stats.get("declared"):
            print("  能力面：%d 个能力 · 覆盖 check %d/%d · 挂账断言 %d/%d%s"
                  % (cap_stats["capabilities"], cap_stats["covered"], cap_stats["checks"],
                     cap_stats["mapped_assertions"], cap_stats["assertions"],
                     (" · 聚合独占：%s" % ",".join(str(n) for n in cap_stats["aggregate_only"]))
                     if cap_stats.get("aggregate_only") else ""))
        for r in results:
            print("  [%s] %-38s %s" % ("PASS" if r["ok"] else "FAIL", r["id"], r["detail"]))
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
        if not issues:
            print("  ✓ 断言表全绿（新增规则 = 加一行数据，不必改 check 代码）")
    return 1 if issues else 0
