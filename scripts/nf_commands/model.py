"""`nf model`：内容建模三件（词表 / 规范说明件 / 数据契约）。"""
from __future__ import annotations

import json
import sys

from core import modeling as M


def run(args, root: str) -> int:
    """nf model：内容建模三件（词表 / 规范说明件 / 数据契约）。"""
    import json as json

    from core import modeling as M
    part = getattr(args, "part", "") or ""
    fns = {"vocab": M.verify_vocabularies,
           "normative": M.verify_normative,
           "contracts": M.verify_contracts}
    picked = [k for k in fns if not part or k == part]
    issues, warns, stats = [], [], {}
    for k in picked:
        i, w, s = fns[k](root)
        issues += i
        warns += w
        stats[k] = s
    if args.json:
        print(json.dumps({"kind": "model", "issues": issues, "warns": warns,
                           "stats": stats},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf model（内容建模三件%s）==" % (" · " + part if part else ""))
        for k in picked:
            print("  %-10s %s" % (k, stats.get(k, {})))
        for w in warns:
            print("  [WARN] %s" % w)
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
        if not issues:
            print("  ✓ 词表与真源一致 · 规范件皆有主 · 说明件未被当规范 · 契约 quality_rule 全部解"
                "析")
    return 1 if issues else 0
