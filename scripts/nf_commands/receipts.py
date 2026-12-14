"""`nf receipts`：协议层回执单根（生成 / 校验 / 单条验证）。"""
from __future__ import annotations

import json
import os
import sys

from core import receipts as rc


def run(args, root: str, machine_fail) -> int:
    """nf receipts：协议层回执单根（生成 / 校验 / 单条验证）。"""
    import json as json

    from core import receipts as rc
    path = os.path.join(root, rc.PROTOCOL_RECEIPTS_REL)
    if args.write:
        rel = rc.write_scope(root, scope=args.scope)
        doc = rc.build_scope(root, scope=args.scope)
        print("  ✓ 协议层回执已写入：%s（根 %s · %d 件）"
              % (rel, doc["root"][:16], doc["count"]))
        # 派生面联动刷新（真实事故驱动）：in-toto / SLSA / PROV / CID 等派生面与透明日志
        # 都绑定回执根——重签后不刷新，check31/check33 会红（本波实测踩到一次）。
        refreshed = []
        try:
            from core import transparency_log as _tl
            if os.path.isfile(os.path.join(root, _tl.GENERATED_REL)):
                _tl.write(root)
                refreshed.append(_tl.GENERATED_REL)
        except Exception as exc:            # 不静默：刷新失败要看得见
            print("  [warn] 透明日志未刷新：%s" % exc, file=sys.stderr)
        interop_dir = os.path.join(root, "results", "interop")
        if os.path.isdir(interop_dir):
            try:
                from core import interop_export as _ie
                for kind in _ie.KINDS:
                    with open(os.path.join(interop_dir, "%s.json" % kind), "wb") as fh:
                        fh.write(_ie.render(kind, root))
                refreshed.append("results/interop/*.json（%d 面）" % len(_ie.KINDS))
            except Exception as exc:
                print("  [warn] 互操作入仓面未刷新：%s" % exc, file=sys.stderr)
        if refreshed:
            print("  ↻ 派生面联动刷新：%s" % " · ".join(refreshed))
        return 0
    if not os.path.exists(path):
        print("  ✗ 缺协议层回执（修复指引：nf receipts --write）", file=sys.stderr)
        return 1
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    if args.entry:
        hit = next((e for e in doc.get("entries") or []
                    if e.get("id") == args.entry), None)
        if hit is None:
            return machine_fail(args, "回执中没有该件：%s（修复指引：`nf receipts` 列全量；"
                                 "路径按仓库相对写法，如 protocol/CONFORMANCE.md）" % args.entry, 1)
        folded = rc.fold_proof(str(hit["leaf"]), hit.get("proof") or [])
        ok = folded == str(doc.get("root"))
        print("== nf receipts --entry %s ==" % hit["id"])
        print("  折叠 %s · 根 %s → %s"
              % (folded[:16], str(doc.get("root"))[:16], "✓ 一致" if ok else "✗ 不一致"))
        return 0 if ok else 1
    issues, stats = rc.verify_scope(doc, root)
    if args.json:
        print(json.dumps({"kind": "receipts", "issues": issues, "stats": stats},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf receipts --scope %s（%d 件 · root=%s）=="
              % (args.scope, stats.get("entries", 0), str(stats.get("root"))[:16]))
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
        if not issues:
            print("  ✓ 每条回执折叠到根，且根与实时重算一致")
    return 1 if issues else 0
