"""`nf driver`：指令档机器面路由解析/自检。"""
from __future__ import annotations

import json
import sys

from core import driver


def run(args, root: str) -> int:
    issues, warns, stats = driver.scan(root)
    if args.workflow:
        r = driver.resolve(root, args.workflow)
        if args.json:
            print(json.dumps({"kind": "driver-resolve", "resolve": r,
                              "issues": issues, "warns": warns},
                             ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf driver %s ==" % args.workflow)
            print("  路径：%s" % ("MCP（机器面）" if r["mode"] == "mcp" else r["mode"]))
            if r.get("prompt"):
                print("  提示：%s" % r["prompt"])
            if r.get("tools"):
                print("  工具：%s" % "、".join(r["tools"]))
            print("  文本 fallback：%s" % r.get("fallback", "-"))
            print("  派发失败：%s" % r.get("on_dispatch_failure", "-"))
            for i in issues:
                print("  [FAIL] %s" % i, file=sys.stderr)
        return 1 if issues else 0
    if args.json:
        doc = driver.load(root)
        print(json.dumps({"kind": "driver", "driver": doc, "issues": issues,
                          "warns": warns, "stats": stats},
                         ensure_ascii=False, indent=2, sort_keys=True))
    else:
        doc = driver.load(root)
        print("== nf driver（指令档机器面路由）==")
        for name, wf in sorted((doc.get("workflows") or {}).items()):
            print("  %-12s MCP：%-28s fallback：%s"
                  % (name, "、".join(wf.get("mcp_tools") or []) or "-",
                     wf.get("fallback", "-")))
        for w in warns:
            print("  [note] %s" % w)
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
        if not issues:
            print("  ✓ 工作流映射/工具名/fallback/文档声明块全部一致（fail-closed 已声明）")
    return 1 if issues else 0
