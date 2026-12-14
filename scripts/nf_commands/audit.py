"""`nf audit`：审计/验收（列表 / 单件机检 / 全量机检）。"""
from __future__ import annotations

import json
import os
import sys

from core import audit as au


def run(args, root: str, machine_fail) -> int:
    """nf audit：审计/验收（列表 / 单件机检 / 全量机检）。"""
    import json as json

    from core import audit as au
    sub = getattr(args, "audit_cmd", None) or "ls"
    wantjson = bool(getattr(args, "json", False))
    if sub == "rebind":
        issues, st = au.rebind(root, note=args.note, dry_run=bool(args.dry_run))
        if wantjson:
            print(json.dumps({"kind": "audit-rebind", "issues": issues, "stats": st},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf audit rebind%s ==" % ("（dry-run）" if args.dry_run else ""))
            print("  %s" % st.get("note"))
            print("  审计件 %d · 重绑 %d 件 / %d 条摘要 · 跳过（legacy）%d 件"
                  % (st.get("records", 0), st.get("rechained", 0), st.get("subjects", 0),
                     st.get("skipped", 0)))
            for i in issues:
                print("  [FAIL] %s" % i, file=sys.stderr)
        return 1 if issues else 0
    if sub == "check":
        # 形状闸门（2026-10-01）：`nf audit check <目录>` 此前只吐一行「审计件不存在：docs」
        # 的 [FAIL]（**零指引**）——先判形状，给可执行口径（与 `nf postmortem check` 同规）。
        ap_path = args.path if os.path.isabs(args.path) else os.path.join(root, args.path)
        if not os.path.isfile(ap_path):
            return machine_fail(
                args, "审计件不存在：%s（修复指引：给**在场**审计件 md 路径（相对仓库根或"
                      "绝对皆可）；`nf audit` 可枚举既有审计件）" % args.path, 1)
        issues, st = au.check_doc(root, args.path)
        if wantjson:
            print(json.dumps({"kind": "audit-check", "path": args.path,
                               "issues": issues, "stats": st},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf audit check %s%s ==" % (
                args.path, "（legacy：无审计头，按 WARN 挂账）" if st.get("legacy") else ""))
            for i in issues:
                print("  [FAIL] %s" % i, file=sys.stderr)
            if not issues and not st.get("legacy"):
                print("  ✓ 必填齐 · verdict 在册 · 结论绑定对象 digest · 签收双要素")
        return 1 if issues else 0
    if sub == "verify":
        issues, warns, stats = au.scan(root)
        if wantjson:
            print(json.dumps({"kind": "audit-verify", "issues": issues,
                               "warns": warns, "stats": stats},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf audit verify（%d 件 · 带审计头 %d · legacy %d）=="
                  % (stats.get("audits", 0), stats.get("with_header", 0), stats.get("legacy", 0)))
            for w in warns:
                print("  [WARN] %s" % w)
            for i in issues:
                print("  [FAIL] %s" % i, file=sys.stderr)
            if not issues:
                print("  ✓ 声明与全部审计件一致（legacy 只挂账不判死）")
        return 1 if issues else 0
    rows = au.entries(root)
    if wantjson:
        print(json.dumps({"kind": "audit-ls", "count": len(rows),
                           "rows": [{k: e["fm"].get(k) for k in
                                     ("id", "date", "scope", "verdict", "auditor")}
                                    for e in rows]},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf audit（%d 件）==" % len(rows))
        for e in rows:
            fm = e["fm"]
            print("  %-11s %-6s %-11s %s" % (fm.get("id") or "(legacy)",
                                             fm.get("verdict") or "-",
                                             fm.get("date") or "-", e["file"]))
    return 0
