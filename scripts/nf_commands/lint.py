"""`nf lint`：机械检查/修复（与 doc_hygiene / prose_lint 同源判据）。"""
from __future__ import annotations

import json
import os
import sys

from core import autofix


def run(args, root: str, machine_fail) -> int:
    """nf lint：机械检查/修复（与 doc_hygiene / prose_lint 同源判据）。"""
    import json as json

    from core import autofix
    if getattr(args, "kinds", False):
        from core import doc_hygiene as dh
        warns = dh.kind_rules(root)
        print("== nf lint --kinds（四型写法判据）==")
        for w in warns:
            print("  [WARN] %s" % w)
        if not warns:
            print("  ✓ 四型写法齐（每型都有该型必备的结构块）")
        return 0
    try:
        if args.target:
            targets = []
            for t in args.target:
                p = t if os.path.isabs(t) else os.path.join(root, t)
                if os.path.isdir(p):
                    for dirpath, _dirs, files in os.walk(p):
                        targets += [os.path.join(dirpath, f) for f in sorted(files)
                                    if f.endswith(".md")]
                elif os.path.exists(p):
                    targets.append(p)
                else:
                    return machine_fail(
                        args, "目标不存在：%s（修复指引：给出在场路径（文件或目录，相对仓库根"
                              "或绝对皆可）；`ls` 列根级面，`nf lint` 缺省扫全仓）" % t)
        else:
            from core import doc_hygiene as dh
            rels = sorted(set(dh.REQUIRED_DOCS) | set(dh.INSTRUCTION_DOCS))
            targets = [os.path.join(root, r) for r in rels
                       if os.path.exists(os.path.join(root, r))]
        reports, prose = [], []
        for p in targets:
            if args.fix:
                rep = autofix.fix_file(p, root=root, dry_run=args.dry_run)
                if rep["rules"]:
                    reports.append(rep)
            else:
                with open(p, encoding="utf-8") as fh:
                    text = fh.read()
                rules = autofix.lint_rules(p, text, root)
                if rules:
                    reports.append({"path": p, "changed": False,
                                    "rules": [r["rule"] for r in rules]})
            if args.prose:
                from core import prose_lint
                extra = prose_lint.load_custom_terms(root)
                with open(p, encoding="utf-8") as fh:
                    for f in prose_lint.lint_text(fh.read(), extra_terms=extra):
                        f = dict(f)
                        f["path"] = os.path.relpath(p, root).replace("\\", "/")
                        prose.append(f)
        if args.json:
            print(json.dumps({"kind": "lint", "mechanical": reports, "prose": prose},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            mode = ("修复（dry-run）" if args.dry_run
                    else "修复" if args.fix else "报告")
            print("== nf lint（%s · %d 目标）==" % (mode, len(targets)))
            for rep in reports:
                rel = os.path.relpath(rep["path"], root).replace("\\", "/")
                print("  %s %s" % ("✎" if rep.get("changed") else "·", rel))
                print("      %s" % "、".join(rep["rules"]))
            if not reports:
                print("  ✓ 机械面无待办")
            if prose:
                print("  正文 lint：%d 条" % len(prose))
                for f in prose[:20]:
                    print("    [%s] %s:%d %s" % (f["rule"], f["path"],
                                                f["line"], f["message"]))
        if args.fix:
            return 0
        return 1 if (reports or prose) else 0
    except (OSError, ValueError) as exc:
        return machine_fail(args, str(exc))
