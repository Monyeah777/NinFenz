"""`nf handover`：接力协议（列表 / 单件机检 / 全量机检）。"""
from __future__ import annotations

import json
import os
import sys

from core import handover as ho


def run(args, root: str, machine_fail) -> int:
    """nf handover：接力协议（列表 / 单件机检 / 全量机检）。"""
    import json as json

    from core import handover as ho
    sub = getattr(args, "handover_cmd", None) or "ls"
    wantjson = bool(getattr(args, "json", False))
    if sub == "check":
        # 形状闸门（2026-10-01）：同 `nf audit check`——此前只吐一行「交接件不存在：docs」。
        ho_path = args.path if os.path.isabs(args.path) else os.path.join(root, args.path)
        if not os.path.isfile(ho_path):
            return machine_fail(
                args, "交接件不存在：%s（修复指引：给**在场**接力件 md 路径（相对仓库根或"
                      "绝对皆可）；`nf handover` 可枚举既有接力件）" % args.path, 1)
        issues, st = ho.check_doc(root, args.path)
        if wantjson:
            print(json.dumps({"kind": "handover-check", "path": args.path,
                               "issues": issues, "stats": st},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf handover check %s（未决 %d 条）==" % (args.path, st.get("pending", 0)))
            for i in issues:
                print("  [FAIL] %s" % i, file=sys.stderr)
            if not issues:
                print("  ✓ 五段齐 · 未决非空且每条带判据 · refs 可解析")
        return 1 if issues else 0
    if sub == "verify":
        issues, warns, stats = ho.scan(root)
        if wantjson:
            print(json.dumps({"kind": "handover-verify", "issues": issues,
                               "warns": warns, "stats": stats},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf handover verify（%d 件 · 未决 %d 条）=="
                  % (stats.get("handovers", 0), stats.get("pending", 0)))
            for w in warns:
                print("  [WARN] %s" % w)
            for i in issues:
                print("  [FAIL] %s" % i, file=sys.stderr)
            if not issues:
                print("  ✓ 声明与全部交接件一致")
        return 1 if issues else 0
    rows = ho.entries(root)
    if wantjson:
        print(json.dumps({"kind": "handover-ls", "count": len(rows),
                           "rows": [{k: e["fm"].get(k) for k in
                                     ("id", "title", "status", "date", "from", "to")}
                                    for e in rows]},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf handover（%d 件）==" % len(rows))
        for e in rows:
            fm = e["fm"]
            print("  %-9s %-7s %-10s %s → %s" % (fm.get("id"), fm.get("status"),
                                                 fm.get("date"), fm.get("from"), fm.get("to")))
    return 0
