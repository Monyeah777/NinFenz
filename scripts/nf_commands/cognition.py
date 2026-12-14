"""`nf cognition`：行话术语表 / 执行分档 / 研究计划（切片 + 检索词 + 方法论路径）。"""
from __future__ import annotations

import json
import sys

from core import cognition as cg
from core import cognition_plan as cp


def run(args, root: str, machine_fail, rel_out, rel_display) -> int:
    """nf cognition：行话术语表 / 执行分档 / **研究计划**（切片 + 检索词 + 方法论路径）。"""
    import json as json

    from core import cognition as cg
    from core import cognition_plan as cp
    if getattr(args, "pack_checklist", None):
        from core import method_pack as mpk
        try:
            doc = mpk.checklist(mpk.load_pack(root, str(args.pack_checklist)))
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        print("== 方法包清单：" + doc["pack"] + "（" + doc["domain"] + "）==")
        for it in doc["items"]:
            print("  " + str(it["step"]) + ". " + it["do"] + " —— " + it["why"])
        for st in doc["evidence_standards"]:
            print("  证据（" + st["claim_kind"] + "）：" + " / ".join(st["required"]))
        if doc.get("runnable"):
            # 第 144 轮：清单给出「这个域怎么跑」，包不再是纯描述。
            print("  可跑入口：" + " │ ".join(doc["runnable"]))
        return 0
    if getattr(args, "packs_list", False):
        from core import method_pack as mpk
        packs = mpk.list_packs(root)
        if args.json:
            print(json.dumps({"kind": "method-packs", "packs": packs},
                              ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        print(f"== nf cognition --packs-list（{len(packs)} 个领域方法包）==")
        for p in packs:
            try:
                full = mpk.load_pack(root, p["id"])
            except ValueError as exc:
                print(f"  ✗ {p['id']}：{exc}", file=sys.stderr)
                continue
            print(f"  {p['id']} v{p['version']} · {full['domain']}")
            print(f"      专家动作 {len(full['expert_moves'])} · "
                  f"证据标准 {len(full['evidence_standards'])}")
        return 0
    if getattr(args, "list_methods", False):
        lib = cp.load_methods(root)
        print(f"== nf cognition --list-methods（{len(lib['methods'])} 条方法论）==")
        for m in lib["methods"]:
            print(f"  {m['id']} · {m['title']}")
            print(f"      何时用：{m['when']}")
            print(f"      产出：{m['output']}")
        return 0
    if getattr(args, "research_topic", ""):
        try:
            methods = ([x.strip() for x in args.methods.split(",") if x.strip()]
                       if args.methods else None)
            doc = cp.plan(args.research_topic, depth=args.depth, methods=methods, root=root,
                          pack_ids=list(getattr(args, "packs", []) or []))
        except (OSError, ValueError) as exc:
            return machine_fail(args, str(exc), 1)
        if args.out:
            from core import atomic_write
            atomic_write.write_text(rel_out(args.out),
                                    json.dumps(doc, ensure_ascii=False, indent=2,
                                                sort_keys=True) + chr(10))
        if args.json:
            print(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(f"== nf cognition --plan（{doc['topic']} · depth {doc['depth']}）==")
            print(f"  切片 {len(doc['slices'])} · 方法论路径 {len(doc['paths'])}")
            for sl in doc["slices"]:
                print(f"\n  [{sl['id']}] {sl['title']}（方法 {','.join(sl['methods'])}）")
                print(f"    问题：{sl['question']}")
                print(f"    检索词 zh：{' ｜ '.join(sl['terms']['zh'])}")
                print(f"    检索词 en：{' ｜ '.join(sl['terms']['en'])}")
                print(f"    操作股：{' ｜ '.join(sl['terms']['ops'])}")
                print(f"    要交出的证据：{'；'.join(sl['evidence_owed'])}")
                print(f"    证伪：{sl['falsifier']}")
            print("\n  方法论路径：")
            for pa in doc["paths"]:
                print(f"    {pa['order']}. {pa['method']} {pa['title']}")
            if doc.get("domain"):
                print("\n  领域方法包：" + " + ".join(doc["domain"]["packs"]))
                for mv in doc["domain"]["expert_moves"]:
                    maps = ",".join(mv["maps_to"])
                    print(f"    · {mv['id']} {mv['name']}（{mv['from']}）→ {maps}")
                for st in doc["domain"]["evidence_standards"]:
                    print(f"    证据标准[{st['claim_kind']}]：{'；'.join(st['required'][:3])}…")
                print("    常见错法：" + "；".join(doc["domain"]["common_failures"][:2]))
            print("\n  台账规则：" + doc["ledger"]["rule"])
            if args.out:
                print(f"  已写入：{rel_display(rel_out(args.out))}")
        return 0

    part = getattr(args, "part", "") or ""
    fns = {"glossary": cg.verify_glossary, "modes": cg.verify_modes}
    picked = [k for k in fns if not part or k == part]
    issues, warns, stats = [], [], {}
    for k in picked:
        i, w, s = fns[k](root)
        issues += i
        warns += w
        stats[k] = s
    if args.json:
        print(json.dumps({"kind": "cognition", "issues": issues,
                           "warns": warns, "stats": stats},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        g, m = stats.get("glossary", {}), stats.get("modes", {})
        print("== nf cognition（术语 %d 条 · 使用面 %d · 执行档 %d · 合格实例 %d）=="
              % (g.get("terms", 0), g.get("uses", 0), m.get("modes", 0), m.get("instances_ok", 0)))
        for w in warns:
            print("  [WARN] %s" % w)
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
        if not issues:
            print("  ✓ 术语在真源与使用面逐字可核 · 每档实例含必备结构块")
    return 1 if issues else 0
