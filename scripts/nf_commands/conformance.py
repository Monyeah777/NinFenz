"""`nf conformance`：一致性报告工件（从 scripts/nf.py 绞杀出的第二命令）。"""
from __future__ import annotations

import json
import sys

from core import conformance_report as cr


def run(args, root: str) -> int:
    if args.write:
        doc = cr.run(root)
        rel = cr.write(root, doc=doc)
        print("== nf conformance --write ==")
        print("  报告已写入：%s" % rel)
        print("  verdict：%s（%d/%d 契约通过）· root=%s"
              % (doc["verdict"], doc["passed"], doc["total"], doc["root"][:16]))
        return 0 if doc["verdict"] == "conformant" else 1
    doc = cr.run(root)
    issues, _stats = cr.verify_committed(root, live=doc)
    if args.json:
        print(json.dumps({"kind": "conformance", "report": doc, "issues": issues},
                         ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf conformance（一致性报告）==")
        print("  %s · %d/%d 契约 · root=%s"
              % (doc["verdict"], doc["passed"], doc["total"], doc["root"][:16]))
        for c in doc["contracts"]:
            print("  %s %-30s %s" % ("✓" if c["ok"] else "✗", c["id"], c["detail"][:60]))
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
    return 0 if doc["verdict"] == "conformant" and not issues else 1
