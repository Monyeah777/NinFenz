"""`nf changelog`：从变更条目 + 约定式提交生成版本节（默认预览；--write 落盘并归档）。"""
from __future__ import annotations

import json
import sys

from core import changelog_gen as cg
from core import release_gate as rg


def run(args, root: str) -> int:
    """nf changelog：从变更条目 + 约定式提交生成版本节（默认预览；--write 落盘并归档）。"""
    import json as json

    from core import changelog_gen as cg
    from core import release_gate as rg

    version = getattr(args, "version", None) or rg.release_line(root)
    date = getattr(args, "date", None) or ""
    use_commits = not getattr(args, "no_commits", False)
    if getattr(args, "write", False):
        if not date:
            print("  ✗ --write 需要 --date YYYY-MM-DD（日期不臆造）", file=sys.stderr)
            return 2
        res = cg.write(root, version=version, date=date, use_commits=use_commits)
        if not res.get("ok"):
            print("  ✗ %s" % "；".join(res.get("issues") or []), file=sys.stderr)
            return 2
        print("  ✓ 已写入 CHANGELOG [%s] 并归档 %d 条变更条目到 changes/%s/"
              % (res["version"], len(res["archived"]), res["version"]))
        return 0
    text = cg.render(root, version=version, date=date, use_commits=use_commits)
    if getattr(args, "json", False):
        issues, stats = cg.check(root)
        print(json.dumps({"schema": "nf-changelog/1", "version": version, "date": date,
                           "section": text, "issues": issues, "stats": stats},
                          ensure_ascii=False, indent=2, sort_keys=True))
        return 1 if issues else 0
    print(text, end="")
    return 0
