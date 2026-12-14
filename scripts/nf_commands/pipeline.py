"""`nf pipeline`：P00 骨架派生新管线（v2.8.0 波B S4）。"""
from __future__ import annotations

import json
import os
import sys


def run(args, root: str, machine_fail) -> int:
    """nf pipeline new：P00 骨架派生新管线（v2.8.0 波B S4）。"""
    if getattr(args, "pipeline_cmd", None) == "dryrun":
        import json as json

        from core import pipelinerun as pr
        if args.all or not args.pipeline:
            if getattr(args, "write_advisory", False):
                doc = pr.advisory_report(root, write=True)
                print("  ✓ advisory 台账已写入：共 %d 条 · %s"
                      % (doc["total"], doc["counts"]))
                return 0
            issues, tot = pr.sweep(root)
            if args.json:
                print(json.dumps({"kind": "pipeline-dryrun", "issues": issues,
                                   "stats": {k: v for k, v in tot.items()
                                             if k != "advisory_items"}},
                                  ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print("== nf pipeline dryrun --all ==")
                print("  管线 %d · 模块 %d · 官方核心基座 %d · advisory %d"
                      % (tot["pipelines"], tot["modules"], tot["core_base"],
                         tot["notes"]))
                for cat, n in sorted(tot.get("advisory_buckets", {}).items()):
                    print("    · %-14s %d" % (cat, n))
                for i in issues:
                    print("  [FAIL] %s" % i, file=sys.stderr)
                if not issues:
                    print("  ✓ 全仓管线零 hard 缺陷（advisory 为同层序/跨包事件，不作判死）")
            return 1 if issues else 0
        try:
            g = pr.graph(args.pipeline, root)
        except (OSError, ValueError) as exc:
            return machine_fail(args, str(exc), 1)
        if args.json:
            print(json.dumps({"kind": "pipeline-dryrun", **g},
                              ensure_ascii=False, indent=2, sort_keys=True))
            return 1 if g["issues"] else 0
        print("== nf pipeline dryrun：%s（%s）==" % (g["pipeline"]["id"], g["pipeline"]["name"]))
        print("  层 %d · 模块 %d · token %d · 事件 %d · hard %d · advisory %d"
              % (g["stats"]["layers"], g["stats"]["modules"], g["stats"]["tokens"],
                 g["stats"]["events_published"], g["stats"]["issues"],
                 g["stats"]["notes"]))
        for s in g["steps"]:
            mods = "、".join(m["id"] for m in s["modules"]) or "（空）"
            print("  %2d. %-4s %-14s %s" % (s["index"], s["layer"],
                                            s["layer_name"][:12], mods))
        for i in g["issues"]:
            print("  [FAIL] %s" % i, file=sys.stderr)
        for n in g["notes"][:6]:
            print("  [note] %s" % (n.get("detail") if isinstance(n, dict) else n))
        return 1 if g["issues"] else 0
    from core.pipeline_scaffold import default_filename, scaffold_pipeline
    tmpl = args.template or os.path.join(root, "03_管线库",
                                         "P00_通用文档生成管线.md")
    try:
        with open(tmpl, encoding="utf-8") as fh:
            template = fh.read()
        new_text = scaffold_pipeline(template, args.id, args.name,
                                     domain=args.domain)
    except (OSError, ValueError) as exc:
        return machine_fail(args, str(exc))
    dest = args.dest or os.path.join(root, "03_管线库",
                                     default_filename(args.id.upper(), args.name))
    dest = os.path.abspath(dest)
    if os.path.exists(dest):
        print("  ✗ 目标已存在，不覆盖：%s" % dest, file=sys.stderr)
        return 1
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    from core import atomic_write  # 派生管线（在仓件）：原子写
    atomic_write.write_text(dest, new_text)
    print("== nf pipeline new ==")
    print("  ✓ 派生管线落盘：%s" % dest)
    print("  后续三步：① 按 01 §2 填层名 / default / allowed；② 新模块落 04_模块库 或复用通用件；")
    print("            ③ 登记 02_联动注册表 → Agent 即调度（I5，引擎不改）")
    print("  试跑：python scripts/nf.py run --pipeline %s"
          " --modules <领域模块 full_id> --seed --fmt ccv3" % dest)
    return 0


