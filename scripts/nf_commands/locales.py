"""`nf locales`：语言面自检；--write 重签文档译件的源件摘要。"""
from __future__ import annotations

import json
import sys

from core import locales as lc


def run(args, root: str) -> int:
    """nf locales：语言面自检；--write 重签文档译件的源件摘要。"""
    import json as json

    from core import locales as lc

    if getattr(args, "write", False):
        res = lc.stamp(root, write=True)
        if not res.get("ok"):
            print("  ✗ %s" % "；".join(res.get("issues") or []), file=sys.stderr)
            return 2
        print("  ✓ 已重签 %d 条文档译件的源件摘要" % len(res["stamped"]))
        return 0
    issues, stats = lc.check(root)
    if getattr(args, "json", False):
        print(json.dumps({"schema": "nf-locales-report/1", "issues": issues, "stats": stats},
                          ensure_ascii=False, indent=2, sort_keys=True))
        return 1 if issues else 0
    print("== nf locales（语言面）==")
    print("  语言：%s · 文档译件 %d 件"
          % ("、".join(stats.get("locales", [])), stats.get("translations", 0)))
    for i in issues:
        print("  [FAIL] %s" % i, file=sys.stderr)
    return 1 if issues else 0


