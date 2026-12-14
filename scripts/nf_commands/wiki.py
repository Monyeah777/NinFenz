"""`nf wiki`：LLMWiki 编译/自检/取页/检索/邻居/上下文（投影，非第二真源）。"""
from __future__ import annotations

import json
import sys

from core import wiki_compiler as wc


def run(args, root: str) -> int:
    """nf wiki：LLMWiki 编译/自检/取页/检索/邻居/上下文（投影，非第二真源）。"""
    import json as json

    from core import wiki_compiler as wc
    cmd = getattr(args, "wiki_cmd", None)
    if cmd == "build":
        if getattr(args, "write", False):
            issues, stats = wc.write(root)
        else:
            pages_doc, rest = wc.build(root)
            issues, stats = [], {"pages": len(pages_doc["pages"]),
                                 "expected": rest["expected"]}
            args._wiki_expected = rest["expected"]
        doc = {"schema": "nf-wiki-build/1", "issues": issues, "stats": stats,
               "written": bool(getattr(args, "write", False))}
        if getattr(args, "json", False):
            print(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf wiki build ==")
            print("  页面 %s · 文件 %s" % (stats.get("pages", "-"), stats.get("files", "-")))
            for item in issues[:10]:
                print("  ✗ %s" % item)
        return 0 if not issues else 1
    if cmd == "check":
        issues = wc.check(root)
        doc = {"schema": "nf-wiki-check/1", "issues": issues, "ok": not issues}
        if getattr(args, "json", False):
            print(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf wiki check ==")
            print("  ✓ 通过（pages/index/graph/llms/mcp 与真源一致）" if not issues
                  else "  判据 %d 条未过" % len(issues))
            for item in issues[:10]:
                print("  ✗ %s" % item)
        return 0 if not issues else 1
    if cmd == "get":
        page = wc.get(args.id)
        if page is None:
            print("✗ 未找到页面：%s" % args.id, file=sys.stderr)
            return 2
        print(json.dumps(page, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if cmd == "search":
        rows = wc.search(args.q)
        print(json.dumps([{"id": p["id"], "type": p["type"], "summary": p["summary"]}
                           for p in rows], ensure_ascii=False, indent=2))
        return 0 if rows else 2
    if cmd == "related":
        print(json.dumps(wc.related(args.id), ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if cmd == "context":
        if getattr(args, "role", ""):
            from core import context_packer as cp
            try:
                pack = cp.pack_ids(args.ids, root, args.budget, args.role)
            except cp.PackError as exc:
                print("✗ %s：%s" % (exc.code, exc.message), file=sys.stderr)
                return 2
            issues = cp.validate_pack(pack)
            if issues:
                for item in issues[:5]:
                    print("  ✗ %s" % item, file=sys.stderr)
                return 1
            print(cp.render(pack), end="")
            return 0
        print(json.dumps(wc.context(args.ids, args.budget), ensure_ascii=False, indent=2,
                          sort_keys=True))
        return 0
    print("用法：nf wiki {build|check|get|search|related|context}", file=sys.stderr)
    return 2
