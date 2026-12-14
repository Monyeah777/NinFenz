"""`nf workloop`：决策模型挑活 → 工单（只落内部档案）→ 收口记档。"""
from __future__ import annotations

import json

from core import workloop as wl


def run(args, root: str) -> int:
    if args.close:
        rel = wl.close(root, args.close, args.outcome or "landed", args.gate or "unknown",
                       args.note)
        print("  ✓ 已收口：%s（结果 %s · 门禁 %s）"
              % (rel, args.outcome or "landed", args.gate or "unknown"))
        return 0
    if args.list:
        rows = wl.items(root, limit=max(1, args.top), source=args.source)
        if args.json:
            print(json.dumps({"kind": "workloop-ls", "count": len(rows), "rows": rows},
                             ensure_ascii=False, indent=2, sort_keys=True))
        else:
            for it in rows:
                print("  %-28s %-16s %s" % (it["id"], it["kind"], it["title"]))
            print("  （共 %d 项在册%s；这是决策层的候选面）"
                  % (len(wl.items(root, source=args.source)),
                     "（来源限定 %s）" % args.source if args.source else ""))
        return 0
    doc = wl.plan(root, adapter=args.adapter, top=max(1, args.top),
                  endpoint=args.endpoint, timeout=args.timeout, source=args.source)
    if args.json:
        print(json.dumps({"kind": "workloop", **doc},
                         ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(wl.render_brief(doc))
    if args.write and doc.get("status") == "ok":
        rel = wl.write_order(root, doc)
        if not args.json:
            print("\n  工单已落内部档案：%s（计划类产品内部消化，不入公开仓）" % rel)
    return 0 if doc.get("status") == "ok" else 1
