"""`nf endpoint`：服务端点契约自检（proposed）。"""
from __future__ import annotations

import json
import sys

from core import endpoint


def run(args, root: str) -> int:
    issues, warns, stats = endpoint.scan(root)
    doc = endpoint.load(root)
    if args.json:
        print(json.dumps({"kind": "endpoint", "contract": doc, "issues": issues,
                          "warns": warns, "stats": stats},
                         ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf endpoint（服务端点契约 · %s）==" % stats.get("status", "?"))
        for ep in doc.get("endpoints") or []:
            print("  %-8s %-22s %-9s %s"
                  % (ep.get("method"), ep.get("path"),
                     "SSE" if ep.get("streaming") else "单发", ep.get("maps_to")))
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
        for w in warns:
            print("  [note] %s" % w)
        if not issues:
            print("  ✓ 每个端点都映射到现存 CLI 子命令或 MCP 工具（契约不指向空气）")
    return 1 if issues else 0
