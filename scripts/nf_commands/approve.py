"""`nf approve`：内容绑定批准记录（生成 / 校验）。"""
from __future__ import annotations

import json
import sys

from core import approval


def run(args, root: str, machine_fail) -> int:
    """nf approve：内容绑定批准记录（生成 / 校验）。"""
    import json as json

    from core import approval
    if args.list:
        rows = approval.list_records(root)
        if args.json:
            print(json.dumps({"kind": "approve-ls", "count": len(rows),
                               "rows": rows},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf approve --list（%d 条）==" % len(rows))
            for r in rows:
                print("  %s %-42s by %-12s %s%s"
                      % ("✗失效" if r["stale"] else "✓有效", r["subject"],
                         r["approved_by"] or "-", r["approved_at"],
                         ("　· " + r["note"][:30]) if r["note"] else ""))
            if not rows:
                print("  （暂无记录）")
        return 0
    if args.verify:
        issues, stats = approval.verify(root)
        if args.json:
            print(json.dumps({"kind": "approve-verify", "issues": issues,
                               "stats": stats},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf approve --verify（%d 条）==" % stats.get("records", 0))
            for i in issues:
                print("  [FAIL] %s" % i, file=sys.stderr)
            if not issues:
                print("  ✓ 全部批准记录有效（内容绑定未失效）")
        return 1 if issues else 0
    if not args.subject:
        print("  ✗ 需要被批准对象路径（或 --verify）（修复指引：nf approve <path> --by <人>）",
              file=sys.stderr)
        return 2
    try:
        rel = approval.approve(root, args.subject, args.by, args.note)
    except (OSError, ValueError) as exc:
        return machine_fail(args, str(exc))
    if args.json:
        print(json.dumps({"kind": "approve", "ok": True, "record": rel},
                          ensure_ascii=False, indent=2))
    else:
        print("  ✓ 批准记录已写入：%s（对象改动即自动失效）" % rel)
    return 0
