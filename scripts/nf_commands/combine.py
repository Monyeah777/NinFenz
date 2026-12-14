"""`nf combine`：域包自由组合（plan / breadth / verify / materialize）。"""
from __future__ import annotations

import json
import sys

from core import pack_combo as pc


def run(args, root: str) -> int:
    """nf combine：域包自由组合（plan / breadth / verify / materialize）。"""
    import json as json

    from core import pack_combo as pc

    sub = getattr(args, "combine_cmd", "") or "plan"
    if sub == "breadth":
        stats = pc.breadth(
            root,
            opts=pc.BreadthOptions(
                triple_sample=args.triples,
                quad_sample=args.quads,
                quint_sample=args.quints,
                sext_sample=args.sexts,
            ),
        )
        if args.json:
            print(json.dumps({"kind": "combine-breadth", **stats},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("  参与包 %d · 两两 %d/%d 合法 · 三元 %d/%d · 四元 %d/%d · 五元 %d/%d · "
                  "六元 %d/%d · 全合法=%s"
                  % (stats["packs"], stats["pairs_legal"], stats["pairs"],
                     stats["triples_legal"], stats["triples"],
                     stats["quads_legal"], stats["quads"],
                     stats["quints_legal"], stats["quints"],
                     stats["sexts_legal"], stats["sexts"], stats["all_legal"]))
            for f in stats["failures"][:5]:
                print("  [FAIL] %s" % f)
        return 0 if stats["all_legal"] else 1
    if sub == "verify":
        doc = pc.declared(root)
        bad = 0
        rows = []
        for cert in doc.get("certificates") or []:
            issues, st = pc.verify_certificate(root, cert)
            label = cert.get("label") or "+".join(cert.get("packs") or [])
            rows.append({"label": label, "legal": st.get("legal"),
                         "modules": st.get("modules"), "issues": issues})
            bad += 1 if issues else 0
        if args.json:
            print(json.dumps({"kind": "combine-verify", "certificates": len(rows),
                               "failed": bad, "rows": rows},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            for r in rows:
                print("  %s %-34s 模块 %-4s %s"
                      % ("✓" if not r["issues"] else "✗", r["label"], r["modules"],
                         "" if not r["issues"] else r["issues"][:1]))
            print("  —— 证书 %d 条，失败 %d" % (len(rows), bad))
        return 1 if bad else 0
    if sub == "materialize":
        out = pc.materialize(root, packs=[x.strip() for x in args.packs.split(",") if x.strip()],
                             combo_id=args.id, category=args.category, write=args.write)
        if not out.get("ok"):
            print("  ✗ %s" % out.get("reason"), file=sys.stderr)
            if args.json:
                import json as _j
                print(_j.dumps(out, ensure_ascii=False, indent=2, sort_keys=True))
            return 1
        reg = {"02": False, "dom": False, "protocols": ""}
        if args.write:
            r = pc.combo_register(
                root,
                opts=pc.ComboSpec(
                    name=out['package'],
                    category=out['category'],
                    pipeline=out['pipeline'],
                    packages=[x.strip() for x in args.packs.split(',') if x.strip()],
                    refs=out['references'],
                    cert=out['certificate'],
                ),
            )
            reg = {"02": r["section02"], "dom": r["domain_list"],
                   "protocols": r["protocols"]}
        if args.json:
            import json as _j
            print(_j.dumps({"kind": "combine-materialize", **out, "registry": reg},
                           ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("  组合包 %s（管线 %s · 类别 %s）" % (out["package"], out["pipeline"],
                                                    out["category"]))
            print("  借阅模块 %d · references %d · 层栈 %s"
                  % (out["modules"], out["references"],
                     {k: v for k, v in out["layers"].items()}))
            print("  文件 %d 件，%s %d 件%s"
                  % (out["files"], "已落盘" if args.write else "待落盘（--write 才写）",
                     out["written"] if args.write else out["changed"],
                     "" if args.write else "（差异件）"))
            if args.write:
                print("  登记：02 %s · DOMAIN %s · registry %s"
                      % (reg["02"], reg["dom"], reg["protocols"]))
        return 0
    packs = [x.strip() for x in args.packs.split(",") if x.strip()]
    mods = [x.strip() for x in getattr(args, "modules", "").split(",") if x.strip()]
    assets = [x.strip() for x in getattr(args, "assets", "").split(",") if x.strip()]
    if not packs and not mods:
        print("  需给 --packs 或 --modules（也可 `nf combine breadth`）", file=sys.stderr)
        return 2
    cert = pc.combine(root, packs=packs, extra_modules=mods, extra_assets=assets)
    if getattr(args, "certify", False):
        cert = pc.certify(root, packs=packs, label=args.label, note=args.note,
                          extra_modules=mods, write=True)
    if args.json:
        print(json.dumps({"kind": "combine", **cert},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("  组合：%s%s" % ("、".join(cert["packs"]) or "（组件级）",
                              ("＋" + "、".join(cert["extra_modules"])) if cert["extra_modules"] else ""))
        print("  合法=%s · 模块 %d · 层栈 %s"
              % (cert["legal"], cert["module_count"],
                 {r["layer"]: len(r["modules"]) for r in cert["layer_stacks"]}))
        print("  依赖悬挂 %d · 未桥事件 %d · 资产借阅 %d · 摘要 %s"
              % (len(cert["dependency_closure"]["dangling"]),
                 len(cert["event_closure"]["unbridged"]),
                 len(cert["assets_borrowed"]), cert["digest"]))
        # 不在册的包必须**点名**（2026-10-01 全量恶意值扫取证）：此前人读面只给
        # 「合法=False」，读者**分不清**「包名打错了」与「真冲突」——机读面 `unknown_packs`
        # 一直是有的，缺的是人读面把这条决定性事实说出来（与 who-refers/related/impact 同款）。
        if cert.get("unknown_packs"):
            print("  [FAIL] 不在册的包：%s（修复指引：`nf market --list` 可枚举已登记包；"
                  "组件级取用改给 --modules <模块 id>）" % "、".join(cert["unknown_packs"]),
                  file=sys.stderr)
        if getattr(args, "certify", False):
            print("  ✓ 证书已写入 %s" % pc.CERT_REL)
    return 0 if cert["legal"] else 1
