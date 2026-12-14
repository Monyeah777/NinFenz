"""`nf rfc`：协议件 RFC 索引与 supersede 链自检（从 scripts/nf.py 绞杀出的第一命令）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from core import rfc as rf


def run(args, root: str) -> int:
    issues, warns, stats = rf.scan(root)
    idx = rf.index(root)
    if args.json:
        print(json.dumps({"kind": "rfc", "index": idx, "issues": issues,
                          "warns": warns, "stats": stats},
                         ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf rfc（协议件版本史）==")
        for item in idx.get("docs") or []:
            head = rf.parse_head((Path(root) / item["path"]).read_text(encoding="utf-8"))
            print("  %-9s %-34s %-16s %-9s %s"
                  % (item.get("rfc"), item.get("path"), head.get("cat", "-"),
                     head.get("status", "-"), head.get("date", "-")))
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
        if not issues:
            print("  ✓ %d 件 RFC 头齐备且链可解析" % stats.get("docs", 0))
    return 1 if issues else 0
