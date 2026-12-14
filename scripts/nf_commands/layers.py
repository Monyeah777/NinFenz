"""`nf layers`：抽象阶梯（真源 protocol/LAYERS.json 的投影 + 体检）。"""
from __future__ import annotations

import json

from core import layer_model as lm


def run(args, root: str, machine_fail) -> int:
    if args.write:
        try:
            rel = lm.write_region(root)
        except ValueError as exc:
            return machine_fail(args, str(exc), 1)
        if args.json:
            print(json.dumps({"kind": "layers-write", "ok": True, "refreshed": rel,
                              "note": "生成区真源 protocol/LAYERS.json"},
                             ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        print("  ✓ 生成区已刷新：%s（真源 protocol/LAYERS.json）" % rel)
        return 0

    doc = lm.load(root)
    issues, stats = lm.scan(root)

    if args.verify:
        if args.json:
            print(json.dumps({"kind": "layers-verify", "ok": not issues, "issues": issues,
                              "stats": stats}, ensure_ascii=False, indent=2, sort_keys=True))
            return 0 if not issues else 1
        print("== nf layers --verify（阶梯体检 · 与 verify check27 R7 同源）==")
        for i in issues:
            print("  [FAIL] %s" % i)
        ok = not issues
        print("  阶 %d · 资产子级 %d · 入口面 %d · 纵切件 %d · 规则 %d → %s"
              % (stats["tiers"], stats["asset_levels"], stats["surfaces"],
                 stats.get("crosscut", 0), stats["rules"],
                 "通过" if ok else "FAIL %d" % len(issues)))
        return 0 if ok else 1

    if args.json:
        print(json.dumps({
            "kind": "layers", "schema": doc.get("schema"),
            "rules": doc.get("rules"), "tiers": doc.get("tiers"),
            "asset_levels": doc.get("asset_levels"),
            "surfaces": doc.get("surfaces"), "crosscut": doc.get("crosscut"),
            "derived": doc.get("derived"), "retirement": doc.get("retirement"),
            "issues": issues, "stats": stats,
        }, ensure_ascii=False, indent=2))
        return 0 if not issues else 1

    print("== nf layers（NF 抽象阶梯 · 两轴 + 纵切）==")
    for t in doc.get("tiers") or []:
        print("[%s] %s（%s · 变更档 %s）"
              % (t.get("order"), t.get("name"), t.get("status"), t.get("change_tier")))
        print("    真源面：%s" % "、".join((t.get("source") or {}).get("globs") or []))
        print("    接口面：%s" % "、".join((t.get("interface") or {}).get("globs") or []))
        print("    实现面：%s" % (t.get("implementation") or {}).get("note", ""))
        print("    判据：%s" % "、".join(t.get("judged_by") or []))
    print("  资产阶五子级：%s"
          % " → ".join(str(lv.get("name")) for lv in doc.get("asset_levels") or []))
    print("  入口面（不作为真源）：%s"
          % "、".join(str(sf.get("name")) for sf in doc.get("surfaces") or []))
    print("  验证纵切：%s"
          % "、".join(str(c.get("id"))
                      for c in (doc.get("crosscut") or {}).get("components") or []))
    print("  体检：nf layers --verify（改真源后跑 --write 刷新 docs/layers.md 生成区）")
    return 0
