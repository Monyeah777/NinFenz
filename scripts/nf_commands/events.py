"""`nf events`：全仓事件背书核对。"""
from __future__ import annotations

import json
import sys

from core import registry_cross as rx


def run(args, root: str) -> int:
    """nf events：全仓事件背书核对。"""
    import json as json

    from core import registry_cross as rx
    issues, warns, stats = rx.scan(root)
    if args.json:
        print(json.dumps({"kind": "events", "issues": issues, "warns": warns,
                           "stats": stats},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf events（全仓事件背书）==")
        print("  事件 %d · 跨包 %d · 无发布方挂账 %d"
              % (stats["events"], len(stats["cross_pkg"]),
                 len(warns) - len(stats["cross_pkg"])))
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
        for wmsg in warns[:10]:
            print("  [note] %s" % wmsg)
        if not issues:
            print("  ✓ 每个被订阅的事件都有发布方（外部通道已显式挂账）")
    return 1 if issues else 0
