"""`nf toolface`：浏览模块工具面（machine_contract.tool_face）。"""
from __future__ import annotations

import json
import sys

from core import tool_face as tf


def run(args, root: str) -> int:
    """nf toolface：浏览模块工具面（machine_contract.tool_face）。"""
    import json as json

    from core import tool_face as tf

    issues, stats = tf.scan(root)
    if args.json:
        print(json.dumps({"kind": "toolface", "issues": issues, "stats": stats},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf toolface（模块工具面 · AI 裁量不入门禁）==")
        print("  模块 %d · 条目 %d · 候选工具链接 %d"
              % (stats["modules"], stats["entries"], stats["candidates"]))
        for f in stats["faces"]:
            print("  · %s（%s · %d 条目）"
                  % (f["module"], f["source"], f["entries"]))
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
    return 1 if issues else 0
