"""`nf output`：产出形态面（清单 / 判件 / 全量机检 / 渲染 / 机验率）。"""
from __future__ import annotations

import json
import os
import sys

from core import output_forms as of


def run(args, root: str) -> int:
    """nf output：产出形态面（清单 / 判件 / 全量机检 / 渲染 / 机验率）。"""
    import json as json

    from core import output_forms as of

    sub = getattr(args, "output_cmd", "") or "verify"
    if sub == "list":
        reg = of.load_registry(root)
        rows = []
        for f in reg.get("forms") or []:
            if args.status and f.get("status") != args.status:
                continue
            if args.category and f.get("category") != args.category:
                continue
            if args.tier and f.get("tier") != args.tier:
                continue
            rows.append(f)
        if args.json:
            print(json.dumps({"kind": "output-list", "count": len(rows),
                               "rows": rows},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("  %-28s %-14s %-4s %-12s %s"
                  % ("形态", "类别", "档位", "状态", "规范入口/备注"))
            for f in rows:
                print("  %-28s %-14s %-4s %-12s %s"
                      % (f.get("id"), f.get("category"), f.get("tier"),
                         f.get("status"), (f.get("spec") or {}).get("uri", "")))
            cov = reg.get("coverage") or {}
            print("  —— 共 %d 条（可达 %s / 不可达 %s）；状态 %s；档位 %s"
                  % (cov.get("forms", 0), cov.get("reachable"),
                     cov.get("unreachable"), cov.get("by_status"), cov.get("by_tier")))
        return 0
    if sub == "check":
        blob = []
        bad = 0
        for p in args.paths:
            rel = p
            if os.path.isabs(p):
                rel = os.path.relpath(p, os.path.abspath(root)).replace(os.sep, "/")
            if not os.path.isfile(os.path.join(root, rel.replace("/", os.sep))):
                blob.append({"path": rel, "error": "文件不存在"}); bad += 1; continue
            form, tier = of.detect(root, rel)
            issues = of._FORM_CHECK.get(form, lambda r, x: [])(root, rel)
            blob.append({"path": rel, "form": form, "max_tier": tier,
                         "issues": issues})
            bad += 1 if issues else 0
        if args.json:
            print(json.dumps({"kind": "output-check", "count": len(blob),
                               "rows": blob},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            for r in blob:
                if r.get("error"):
                    print("  [FAIL] %s %s" % (r["path"], r["error"])); continue
                mark = "✗" if r["issues"] else "✓"
                print("  %s %-46s 形态=%-14s 上限档位=%s"
                      % (mark, r["path"], r["form"], r["max_tier"]))
                for i in r["issues"]:
                    print("      - %s" % i)
            if bad:
                # 失败即给可执行口径（2026-10-01）：此前只吐「文件不存在」这一行，读者
                # 不知道去哪儿找正确路径。
                print("  修复指引：`--paths` 给**在场文件**路径（相对仓库根或绝对皆可）；"
                      "`nf output list` 可枚举产出形态与规范入口。", file=sys.stderr)
        return 1 if bad else 0
    if sub == "render":
        issues, rows = of.render_outputs(root, package=args.package, write=args.write)
        if args.json:
            print(json.dumps({"kind": "output-render", "issues": issues,
                               "rows": rows},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            for r in rows:
                print("  %s %-52s 生成器=%-24s %s"
                      % ("改" if r["changed"] else "同", r["path"], r["generator"],
                         "已落盘" if r["written"] else "未落盘（--write 才写）"))
            for i in issues:
                print("  [FAIL] %s" % i, file=sys.stderr)
        return 1 if issues else 0
    if sub == "meter":
        if args.write:
            doc = of.write_baseline(root)
            if not args.json:
                print("  已重签 %s" % of.BASELINE_REL)
                _st = doc
        _, _st = of.meter(root)
        if args.json:
            print(json.dumps({"kind": "output-meter", **_st},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("  %-18s %-8s %-8s %-10s %s"
                  % ("包", "机验面", "功能面", "散文资产", "机验率"))
            for pkg, s in (_st.get("packages") or {}).items():
                print("  %-18s %-8s %-8s %-10s %s"
                      % (pkg, s["machine_verifiable"], s["functional"],
                         s["prose_assets"], s["machine_verifiable_ratio"]))
            print("  合计：%s" % _st.get("totals"))
        return 0
    issues, stats = of.scan(root)
    if args.json:
        print(json.dumps({"kind": "output-verify", "issues": issues,
                           "stats": stats},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
        if not issues:
            reg = stats.get("registry") or {}
            print("  ✓ 产出形态面一致：形态 %s 条（可达 %s）；包级产出 %s 件；机验率 %s"
                  % (reg.get("forms"), reg.get("forms", 0) - reg.get("unreachable", 0),
                     (stats.get("index") or {}).get("outputs"),
                     {k: v["machine_verifiable_ratio"]
                      for k, v in (stats.get("meter") or {}).items()}))
    return 1 if issues else 0
