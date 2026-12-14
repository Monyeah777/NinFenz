"""`nf review`：缺口逐行审查（模型判 + 证据复核）。"""
from __future__ import annotations

import json
import os
import sys

from core import gap_review as gr


def run(args, root: str) -> int:
    scope = tuple(s for s in (args.scope or "").split(",") if s)
    bad = gr.unknown_classes(scope)
    if bad:
        print("  ✗ 未知 --scope：%s（可枚举：%s）"
              "（修复指引：--scope 只收这些类别，逗号分隔；不带 --scope 即全类）"
              % ("、".join(bad), " / ".join(gr.CLASSES)), file=sys.stderr)
        return 2
    doc = gr.review(
        root,
        opts=gr.ReviewOptions(
            adapter=args.adapter,
            endpoint=args.endpoint,
            limit=args.limit,
            batch=max(1, args.batch),
            timeout=args.timeout,
            classes=scope,
        ),
    )
    if args.json:
        print(json.dumps({"kind": "review", **doc},
                         ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf review（逐行缺口审查 · 适配器 %s）==" % args.adapter)
        print("  %s" % gr.summary(doc))
        for i in doc.get("issues") or []:
            print("  [FAIL] %s" % i, file=sys.stderr)
        for r in doc["fixable"][:40]:
            print("  [可修] %-22s %s:%s  p=%s sev=%s | %s"
                  % (r["class"], r["file"], r["line"],
                     ("%.2f" % r["model_gap_p"]) if r["model_gap_p"] is not None else "-",
                     ("%.2f" % r["model_severity"]) if r["model_severity"] is not None else "-",
                     r["evidence"][:88]))
        if doc["suspected"]:
            print("  —— 模型怀疑但**无证据**（不修，只挂账）%d 条" % len(doc["suspected"]))
    if args.write:
        if args.write.replace("\\", "/").startswith("protocol/"):
            print("  ✗ 报告不得写入协议层 protocol/（修复指引：写 results/ 或 .rivet/）",
                  file=sys.stderr)
            return 2
        dest = os.path.join(root, args.write)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        from core import atomic_write
        atomic_write.write_text(dest, json.dumps(
            doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        print("  报告已写入：%s" % args.write)
    return 2 if (doc.get("issues") or []) else 0
