"""`nf license`：图书馆许可证门（登记行 + 内联声明双源）。"""
from __future__ import annotations

import json
import sys

from core import license_gate as lg


def run(args, root: str) -> int:
    """nf license：图书馆许可证门（登记行 + 内联声明双源）。"""
    import json as json

    from core import license_gate as lg
    issues, stats = lg.scan(root)
    if args.json:
        print(json.dumps({"kind": "license", "issues": issues, "stats": stats},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf license（图书馆许可证门）==")
        print("  登记 %d 件 · 已声明 %d · 未声明 %d · 无内联 %d · 双源不一致 %d"
              % (stats["entries"], stats["declared"], len(stats["undeclared"]),
                 len(stats["no_inline"]), len(stats["mismatched"])))
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
        for w in stats["warnings"]:
            print("  [WARN] %s" % w)
        if not issues:
            print("  ✓ 许可面无 FAIL（WARN 为待投稿人回填项，不阻断入库）")
    return 1 if issues else 0
