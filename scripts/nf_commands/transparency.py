"""`nf transparency`：透明日志（哈希链）校验 / 落盘。"""
from __future__ import annotations

import json
import sys

from core import transparency_log as tl


def run(args, root: str) -> int:
    if args.write:
        rel = tl.write(root)
        print("  ✓ 已写入：%s（链头 %s…）" % (rel, tl.build(root)["head"][:16]))
    issues, stats = tl.verify(root)
    if args.json:
        print(json.dumps({"kind": "transparency", "issues": issues, "stats": stats},
                         ensure_ascii=False, indent=2, sort_keys=True))
    else:
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
        if not issues:
            print("  ✓ 链自洽（%d 节 · 链头 %s… · 在盘生成物一致）"
                  % (stats["links"], stats["head"]))
        print("  边界：%s" % tl.BOUNDARY)
    return 1 if issues else 0
