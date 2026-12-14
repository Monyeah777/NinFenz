"""`nf keywords`：§17 标签/关键词索引 + §18 扩展口一致性检查。"""
from __future__ import annotations

import json
import sys

from core import keywords as kw


def run(args, root: str) -> int:
    """nf keywords：§17 标签/关键词索引 + §18 扩展口一致性检查。"""
    import json as json

    from core import keywords as kw
    cmd = getattr(args, "keywords_cmd", None)
    if cmd != "check":
        print("用法：nf keywords check [--json]", file=sys.stderr)
        return 2
    issues = kw.check(root)
    if getattr(args, "json", False):
        print(json.dumps({"schema": "nf-keywords-check/1", "issues": issues,
                          "summary": kw.summary(root)},
                         ensure_ascii=False, indent=2))
        return 0 if not issues else 1
    for item in issues:
        print("  ✗ %s" % item, file=sys.stderr)
    if issues:
        print("关键词检查：%d 个问题（修复指引：见上）" % len(issues), file=sys.stderr)
        return 1
    s = kw.summary(root)
    print("关键词检查通过：标签 %d · 关键词 %d · 中英对照 %d · 扩展口 %d（open %d / partial %d / closed %d）"
          % (s["tags"], s["keywords"], s["synonyms"], s["openings"],
             s["openings_by_status"]["open"], s["openings_by_status"]["partial"],
             s["openings_by_status"]["closed"]))
    return 0


