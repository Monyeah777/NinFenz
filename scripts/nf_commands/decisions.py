"""`nf decisions`：决策记录（列表 / 单条 / 机检 / 投影重建）。"""
from __future__ import annotations

import json
import sys

from core import decisions as dc


def run(args, root: str, machine_fail) -> int:
    """nf decisions：决策记录（列表 / 单条 / 机检 / 投影重建）。"""
    import json as json

    from core import decisions as dc
    sub = getattr(args, "decisions_cmd", None) or "ls"
    wantjson = bool(getattr(args, "json", False))
    if sub == "reindex":
        out = dc.write_projection(root)
        if wantjson:
            # 机器面（2026-10-01 修）：同 `patterns reindex`——声明了 `--json` 却打散文。
            print(json.dumps({"kind": "decisions-reindex", "ok": True,
                               "changed": out["changed"],
                               "note": "decisions/INDEX 投影已重建（真源 = 各 ADR 头）"},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("  ✓ decisions/INDEX 投影已重建：%s"
                  % ("有变化" if out["changed"] else "无变化"))
        return 0
    if sub == "show":
        want = args.id.strip().upper()
        hit = next((e for e in dc.entries(root)
                    if str(e["fm"].get("id")) == want), None)
        if hit is None:
            return machine_fail(args, "未找到：%s（修复指引：nf decisions 可枚举）" % args.id, 1)
        if wantjson:
            print(json.dumps({"kind": "decisions-show", "id": want,
                               "path": hit["path"], "frontmatter": hit["fm"]},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf decisions show %s ==" % want)
            for k in sorted(hit["fm"]):
                print("  %-14s %s" % (k + ":", hit["fm"][k]))
            print()
            print(hit["body"].strip()[:1200])
        return 0
    issues, warns, stats = dc.scan(root)
    proj = dc.check_projection(root)
    if sub == "verify":
        if wantjson:
            print(json.dumps({"kind": "decisions-verify", "issues": issues,
                               "warns": warns, "projection": proj,
                               "stats": stats},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf decisions verify（%d 条 · accepted %d）=="
                  % (stats.get("decisions", 0), stats.get("accepted", 0)))
            for i in list(issues) + list(proj):
                print("  [FAIL] %s" % i, file=sys.stderr)
            if not issues and not proj:
                print("  ✓ 编号/状态/取代链/证据可解析/三段齐/回执锚定 全部一致")
        return 1 if (issues or proj) else 0
    rows = dc.entries(root)
    if wantjson:
        print(json.dumps({"kind": "decisions-ls", "count": len(rows),
                           "rows": [{k: e["fm"].get(k) for k in
                                     ("id", "title", "status", "date", "superseded_by")}
                                    for e in rows]},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf decisions（%d 条）==" % len(rows))
        for e in rows:
            fm = e["fm"]
            print("  %-9s %-11s %-10s %s" % (fm.get("id"), fm.get("status"),
                                             fm.get("date"), fm.get("title")))
    return 0
