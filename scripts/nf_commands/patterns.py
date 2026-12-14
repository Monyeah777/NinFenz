"""`nf patterns`：实践包（ls/show/for/verify/reindex）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from core import patterns as pt


def run(args, root: str, machine_fail, trust_note, trust_line) -> int:
    sub = getattr(args, "patterns_cmd", None) or "ls"
    want_json = bool(getattr(args, "json", False))
    if sub == "ls":
        rows = pt.entries(root)
        if want_json:
            print(json.dumps({"kind": "patterns-ls", "count": len(rows),
                              "rows": [{"id": e["fm"].get("id"), "name": e["fm"].get("name"),
                                        "status": e["fm"].get("status"),
                                        "applies_to": e["fm"].get("applies_to")}
                                       for e in rows]},
                             ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf patterns ls（%d 条）==" % len(rows))
            for e in rows:
                fm = e["fm"]
                print("  %-28s %-10s %s" % (fm.get("id", e["dir"]),
                                            fm.get("status", ""), fm.get("name", "")))
        return 0
    if sub == "show":
        want = args.id.strip()
        hit = next((e for e in pt.entries(root)
                    if str(e["fm"].get("id") or e["dir"]) == want), None)
        if hit is None:
            return machine_fail(args, "pattern 未找到：%s（修复指引：nf patterns ls 可枚举）"
                                % args.id, 1)
        text = (Path(root) / hit["path"]).read_text(encoding="utf-8")
        note = trust_note(hit["path"], text)
        if want_json:
            print(json.dumps({"kind": "patterns-show", "id": want, "path": hit["path"],
                              "frontmatter": hit["fm"], "_meta": note},
                             ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf patterns show %s ==" % want)
            if note:
                print(trust_line(note))
            for k in sorted(hit["fm"]):
                print("  %-12s %s" % (k + ":", hit["fm"][k]))
            print()
            print(text.split("---", 2)[-1].strip()[:1200])
        return 0
    if sub == "for":
        hits = pt.for_path(root, args.target)
        if want_json:
            print(json.dumps({"kind": "patterns-for", "target": args.target,
                              "count": len(hits), "rows": hits},
                             ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf patterns for %s（%d 条适用）==" % (args.target, len(hits)))
            for h in hits:
                print("  %-28s %s（命中 %s）" % (h["id"], h["name"], h["matched"]))
        return 0
    if sub == "reindex":
        out = pt.write_projection(root)
        if want_json:
            print(json.dumps({"kind": "patterns-reindex", "ok": True,
                              "changed": out["changed"],
                              "note": "patterns/INDEX 投影已重建（真源 = 各 PATTERN.md 头）"},
                             ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("  ✓ patterns/INDEX 投影已重建：%s"
                  % ("有变化" if out["changed"] else "无变化"))
        return 0
    issues, warns, stats = pt.scan(root)
    proj = pt.check_projection(root)
    if want_json:
        print(json.dumps({"kind": "patterns-verify", "issues": issues,
                          "warns": warns, "projection": proj, "stats": stats},
                         ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf patterns verify（%d 条）==" % stats.get("patterns", 0))
        for i in list(issues) + list(proj):
            print("  [FAIL] %s" % i, file=sys.stderr)
        for w in warns:
            print("  [WARN] %s" % w)
        if not issues and not proj:
            print("  ✓ 格式合规 + 适用面/证据可证 + INDEX 投影一致")
    return 1 if (issues or proj) else 0
