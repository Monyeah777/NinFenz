"""`nf combine`：域包自由组合（plan / breadth / verify / materialize）。"""
from __future__ import annotations

import json
import sys


def run(args, root: str) -> int:
    """nf combine：域包自由组合（plan / breadth / verify / materialize）。"""
    import json as json

    from core import pack_combo as pc

    sub = getattr(args, "combine_cmd", "") or "plan"
    if sub == "workbench":
        return _run_workbench(args, root)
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


# ------------------------------------------------------------------ V6-14 工作台
def _wb_csv(text) -> list:
    return [x.strip() for x in str(text or "").split(",") if x.strip()]


def _wb_human(doc: dict) -> str:
    res = doc.get("result") or {}
    cnt = (res.get("union") or {}).get("counts") or {}
    lines = [
        "工作台 %s · %s · r%s · state=%s" % (doc.get("id"), doc.get("name"), doc.get("revision"), doc.get("state")),
        "  selection_digest=%s" % doc.get("selection_digest"),
        "  combo_digest=%s · engine_cert=%s · legal=%s" % (res.get("combo_digest"), res.get("engine_certificate_digest"), res.get("legal")),
        "  union: 模块 %s · 资产 %s · 层栈 %s" % (cnt.get("modules"), cnt.get("assets"),
                                              {row.get("layer"): len(row.get("modules") or []) for row in res.get("layer_stacks") or []}),
        "  去重: raw模块 %s → unique %s · raw资产 %s → unique %s · 借入模块 %s" % (
            (res.get("dedupe") or {}).get("raw_module_mentions"), (res.get("dedupe") or {}).get("unique_modules"),
            (res.get("dedupe") or {}).get("raw_assets"), (res.get("dedupe") or {}).get("unique_assets"),
            (res.get("dedupe") or {}).get("borrowed_modules")),
        "  用量: by_pack %s · by_layer %s · by_origin %s" % (
            (res.get("usage") or {}).get("by_pack"), (res.get("usage") or {}).get("by_layer"),
            (res.get("usage") or {}).get("by_origin")),
    ]
    gaps = res.get("gaps") or []
    lines.append("  gaps: %d 条%s" % (len(gaps), "" if gaps else "（无，合法）"))
    for g in gaps:
        lines.append("    [%s] %s · %s · fix: %s" % (g.get("kind"), g.get("target"), g.get("detail"), g.get("fix")))
    if doc.get("materialized"):
        m = doc["materialized"]
        lines.append("  已物化: %s (%s · pipeline %s · digest %s)" % (m.get("package"), m.get("path"), m.get("pipeline"), m.get("digest")))
    if doc.get("order_ref"):
        o = doc["order_ref"]
        lines.append("  已建单: %s@%s（draft，未 release/run）· %s" % (o.get("order_id"), o.get("revision"), o.get("address")))
    fr = doc.get("freshness")
    if isinstance(fr, dict):
        lines.append("  freshness: fresh=%s%s" % (fr.get("fresh"), (" · " + fr.get("reason", "")) if not fr.get("fresh") else ""))
    return "\n".join(lines)


def _wb_err(args, exc) -> int:
    if getattr(args, "json", False):
        print(json.dumps(exc.to_envelope(), ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("  ✗ %s %s" % (exc.code, exc.message), file=sys.stderr)
        if exc.fix:
            print("    修复指引：%s" % exc.fix, file=sys.stderr)
        if exc.path:
            print("    path: %s" % exc.path, file=sys.stderr)
    return int(exc.exit_code or 1)


def _run_workbench(args, repo_default: str) -> int:
    """nf combine workbench：new/list/show/edit/save/solve/catalog/materialize/create-order."""
    from core import combo_workbench as cw
    from core.combo_workbench import WorkbenchError
    verb = getattr(args, "workbench_cmd", "") or ""
    root = getattr(args, "root", None) or str(cw.default_data_root())
    repo = getattr(args, "repo", None) or repo_default
    try:
        if verb in ("compat", "compat-list", "compat-show", "compat-check", "compat-save", "compat-ack"):
            return _run_compat(args, root, repo, verb)
        if verb == "catalog":
            res = cw.catalog(repo)
            q = (getattr(args, "query", None) or "").strip().lower()
            if q:
                packs = [p for p in res["packs"] if q in p["name"].lower()]
                modules = [m for m in res["modules"] if q in m["id"].lower() or q in m["pack"].lower()]
                assets = [a for a in res["assets"] if q in a["spec"].lower()]
                res = {**res, "packs": packs, "modules": modules, "assets": assets,
                       "counts": {"packs": len(packs), "modules": len(modules), "assets": len(assets)}}
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print("候选：%d 包 · %d 模块 · %d 资产" % (res["counts"]["packs"], res["counts"]["modules"], res["counts"]["assets"]))
                for p in res["packs"]:
                    print("  pack %s（%d 模块 · %d 资产 · %d 引用）" % (p["name"], p["module_count"], len(p["assets"]), p["references"]))
            return 0
        if verb == "list":
            res = cw.list_workbenches(root)
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print("工作台 %d 个（root=%s）" % (res["count"], res["root"]))
                for w in res["workbenches"]:
                    print("  %s · %s · r%s · %s · legal=%s · %s" % (w["id"], w["name"], w["revision"], w["state"], w["legal"], w["combo_digest"]))
                for bad in res["invalid"]:
                    print("  坏文件 %s：%s %s" % (bad["file"], bad["error"]["code"], bad["error"]["message"]))
            return 0
        if verb == "show":
            doc = cw.show_workbench(root, repo, args.id, revision=getattr(args, "revision", None))
            if args.json:
                print(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print(_wb_human(doc))
            return 0
        if verb == "solve":
            if getattr(args, "id", None):
                if getattr(args, "packs", None) is not None or getattr(args, "modules", None) is not None or getattr(args, "assets", None) is not None:
                    raise WorkbenchError("NF-CWB-011", "--id 与 --packs/--modules/--assets 只能给一种",
                                         fix="看已保存工作台用 --id；直接试算用 --packs/--modules/--assets")
                res = cw.solve(repo, root=root, wb_id=args.id, revision=getattr(args, "revision", None), at=getattr(args, "at", None))
            else:
                if getattr(args, "packs", None) is None and getattr(args, "modules", None) is None and getattr(args, "assets", None) is None:
                    raise WorkbenchError("NF-CWB-011", "solve 需要 --id 或 --packs/--modules/--assets 之一",
                                         fix="给工作台 id，或直接给选择数组")
                sel = {"packs": _wb_csv(getattr(args, "packs", "")),
                       "modules": _wb_csv(getattr(args, "modules", "")),
                       "assets": _wb_csv(getattr(args, "assets", ""))}
                res = cw.solve(repo, root=root, selection=sel, at=getattr(args, "at", None))
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                r = res["result"]
                print("求解：legal=%s · state=%s · selection_digest=%s · combo_digest=%s" % (res["legal"], res["state"], res["selection_digest"], r["combo_digest"]))
                print("  union 模块 %d · 资产 %d · 去重 raw %d→%d · 缺口 %d" % (len(r["union"]["modules"]), len(r["union"]["assets"]), r["dedupe"]["raw_module_mentions"], r["dedupe"]["unique_modules"], len(r["gaps"])))
                for g in r["gaps"]:
                    print("    [%s] %s · fix: %s" % (g["kind"], g["target"], g["fix"]))
            return 0
        if verb in ("new", "edit", "save"):
            if verb == "new":
                sel = {"packs": _wb_csv(args.packs), "modules": _wb_csv(args.modules), "assets": _wb_csv(args.assets)}
                doc = cw.new_workbench(root, repo, args.name, sel, at=getattr(args, "at", None),
                                       actor=getattr(args, "actor", "user") or "user",
                                       confirm=bool(getattr(args, "confirm", False)),
                                       nonce=getattr(args, "nonce", None))
            else:
                replace_flags = [getattr(args, f, None) for f in ("packs", "modules", "assets")]
                add_flags = [_wb_csv(getattr(args, "add_packs", "")), _wb_csv(getattr(args, "add_modules", "")),
                             _wb_csv(getattr(args, "add_assets", ""))]
                remove_flags = [_wb_csv(getattr(args, "remove_packs", "")),
                                _wb_csv(getattr(args, "remove_modules", "")),
                                _wb_csv(getattr(args, "remove_assets", ""))]
                has_replace = any(x is not None for x in replace_flags)
                has_addremove = any(add_flags) or any(remove_flags)
                if has_replace and has_addremove:
                    raise WorkbenchError("NF-CWB-011", "替换型 --packs/--modules/--assets 与 --add-*/--remove-* 不能同时给",
                                         fix="二选一：整体替换或增量增删")
                sel_patch = None
                if has_replace:
                    cur = cw.load_workbench(root, repo, args.id)["selection"]
                    sel_patch = {"packs": _wb_csv(args.packs) if args.packs is not None else list(cur["packs"]),
                                 "modules": _wb_csv(args.modules) if args.modules is not None else list(cur["modules"]),
                                 "assets": _wb_csv(args.assets) if args.assets is not None else list(cur["assets"])}
                add = {"packs": add_flags[0], "modules": add_flags[1], "assets": add_flags[2]} if has_addremove else None
                remove = {"packs": remove_flags[0], "modules": remove_flags[1], "assets": remove_flags[2]} if has_addremove else None
                doc = cw.save_workbench(root, repo, args.id, getattr(args, "expected_revision", None),
                                        name=getattr(args, "name", None), selection=sel_patch,
                                        add=add, remove=remove, at=getattr(args, "at", None),
                                        actor=getattr(args, "actor", "user") or "user",
                                        confirm=bool(getattr(args, "confirm", False)),
                                        action=("saved" if verb == "save" else "edited"))
            if args.json:
                print(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print(_wb_human(doc))
            return 0
        if verb == "materialize":
            if getattr(args, "write", False):
                res = cw.materialize_workbench(root, repo, args.id,
                                               expected_revision=getattr(args, "expected_revision", None),
                                               package_name=getattr(args, "package_name", None),
                                               category=getattr(args, "category", None),
                                               at=getattr(args, "at", None),
                                               actor=getattr(args, "actor", "user") or "user",
                                               confirm=bool(getattr(args, "confirm", False)),
                                               report_id=getattr(args, "report", None))
            else:
                res = cw.preview_materialize(root, repo, args.id,
                                             expected_revision=getattr(args, "expected_revision", None),
                                             package_name=getattr(args, "package_name", None),
                                             category=getattr(args, "category", None))
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print("物化%s：package=%s · path=%s · pipeline=%s · category=%s" % (
                    "预览（dry-run，不写盘）" if res.get("dry_run") else "完成", res.get("package"), res.get("path"), res.get("pipeline"), res.get("category")))
                print("  层栈 %s · references %s · 文件 %s 件 · 待写/已写 %s/%s" % (res.get("layers"), res.get("references"), res.get("files"), res.get("will_write"), res.get("written")))
                for p in res.get("paths") or []:
                    print("    %s" % p)
                if not res.get("dry_run"):
                    print("  新包 digest=%s · registered=%s" % (res.get("package_digest"), res.get("registered")))
                    cp = res.get("compat") or {}
                    print("  相容性报告：%s · digest=%s · acks=%s" % (cp.get("report_id"), cp.get("report_digest"), len(cp.get("acks") or [])))
                    wb = res.get("workbench") or {}
                    print("  工作台 → r%s state=%s" % (wb.get("revision"), wb.get("state")))
                else:
                    print("  确认写盘：加 --write --confirm")
            return 0
        if verb == "create-order":
            patch = None
            pf = getattr(args, "from_file", None)
            if pf:
                from pathlib import Path as _P
                p = _P(pf)
                if not p.is_file():
                    raise WorkbenchError("NF-CWB-011", "--from 文件不存在：%s" % pf, fix="给 JSON patch 文件路径")
                try:
                    patch = json.loads(p.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    raise WorkbenchError("NF-CWB-011", "--from 不是合法 JSON：%s" % exc, fix="检查 JSON 语法") from exc
            res = cw.create_order(root, repo, args.id,
                                  expected_revision=getattr(args, "expected_revision", None),
                                  order_id=getattr(args, "order_id", None),
                                  title=getattr(args, "title", None), patch=patch,
                                  at=getattr(args, "at", None),
                                  actor=getattr(args, "actor", "user") or "user",
                                  confirm=bool(getattr(args, "confirm", False)),
                                  report_id=getattr(args, "report", None))
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                o = res["order"]
                print("已建生产单 draft：%s@r%s（未 release、未 run）· %s" % (o.get("id"), o.get("revision"), res["links"]["order"]))
                print("  selection_digest=%s · combo_digest=%s" % (res["combo_workbench"]["selection_digest"], res["combo_workbench"]["combo_digest"]))
                print("  来源：工作台 %s@r%s · 源包 %s" % (res["combo_workbench"]["workbench_id"], res["combo_workbench"]["workbench_revision"], ", ".join(res["combo_workbench"]["source_packs"]) or "（组件级）"))
                cp = res["combo_workbench"].get("compat") or {}
                print("  相容性报告：%s · digest=%s · acks=%s" % (cp.get("report_id"), cp.get("report_digest"), len(cp.get("acks") or [])))
                print("  工作台 → r%s state=%s · 下一单预检：nf-app order can-build %s --plan <nf-assembly-plan/2> --root <root>" % (res["workbench"].get("revision"), res["workbench"].get("state"), o.get("id")))
            return 0
        raise WorkbenchError("NF-CWB-011", "未知 workbench 子命令：%r" % verb, fix="new/list/show/edit/save/solve/catalog/materialize/create-order")
    except WorkbenchError as exc:
        return _wb_err(args, exc)


# ------------------------------------------------------------------ V6-15 相容性报告
def _compat_human(rep: dict) -> str:
    s = rep.get("summary") or {}
    wb = rep.get("workbench_ref") or {}
    lines = [
        "相容性报告 %s · digest=%s · state=%s · fresh=%s%s" % (
            rep.get("id"), rep.get("report_digest"), rep.get("state"), rep.get("fresh"),
            (" · reason=" + str(rep.get("stale_reason"))) if rep.get("stale_reason") else ""),
        "  绑定：工作台 %s@r%s · selection_digest=%s · combo_digest=%s" % (
            wb.get("workbench_id"), wb.get("workbench_revision"), wb.get("selection_digest"), wb.get("combo_digest")),
        "  summary: hard=%s · soft=%s · info=%s · acked=%s · soft_unacked=%s · can_materialize=%s · can_create_order=%s" % (
            s.get("hard"), s.get("soft"), s.get("info"), s.get("acked"), s.get("soft_unacked"),
            s.get("can_materialize"), s.get("can_create_order")),
    ]
    for f in rep.get("findings") or []:
        lines.append("  [%s] %s %s %s · %s" % (f.get("severity"), f.get("id"), f.get("code"), f.get("category"), f.get("message")))
        lines.append("      path=%s · target=%s" % (f.get("path"), f.get("target")))
        lines.append("      fix: %s" % f.get("fix"))
        lines.append("      evidence: %s" % "; ".join("%s:%s" % (e.get("kind"), str(e.get("path") or e.get("pack") or "")[:60]) for e in f.get("evidence") or []))
    cov = rep.get("delivery_coverage") or []
    lines.append("  交付形态覆盖：%s" % (", ".join("%s=%s" % (c.get("form"), c.get("status")) for c in cov) or "（无声明/无证据）"))
    acks = rep.get("acks") or []
    if acks:
        lines.append("  显式 ack：%s" % ", ".join("%s(by %s @ %s)" % (a.get("finding_id"), a.get("by"), a.get("at")) for a in acks))
    if rep.get("disclaimer"):
        lines.append("  声明：%s" % rep.get("disclaimer"))
    return "\n".join(lines)


def _run_compat(args, root: str, repo: str, verb: str) -> int:
    """nf combine workbench compat / compat-list / compat-show / compat-check / compat-save / compat-ack."""
    from core import combo_compat as cc
    if verb == "compat":
        rep = cc.generate_report(root, repo, args.id, revision=getattr(args, "revision", None))
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(_compat_human(rep))
        return 0 if rep.get("fresh") and rep.get("state") == "ok" else 1
    if verb == "compat-list":
        res = cc.list_reports(root, repo)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("已保存相容性报告 %d 个（root=%s）" % (res["count"], res["root"]))
            for w in res["reports"]:
                print("  %s · %s@r%s · state=%s · fresh=%s · saved_at=%s" % (
                    w["id"], w["workbench_id"], w["workbench_revision"], w["state"], w["fresh"], w.get("saved_at")))
            for bad in res["invalid"]:
                print("  坏文件 %s：%s %s" % (bad["file"], bad["error"]["code"], bad["error"]["message"]))
        return 0
    if verb in ("compat-show", "compat-check"):
        rep = cc.show_report(root, repo, args.id)
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(_compat_human(rep))
        if verb == "compat-check" and not (rep.get("fresh") and rep.get("state") == "ok"):
            print("  ✗ 未通过：fresh=%s state=%s（blocked/warn/stale 都不可作通过凭据）"
                  % (rep.get("fresh"), rep.get("state")), file=sys.stderr)
            return 1
        return 0
    if verb == "compat-save":
        rep = cc.save_report(root, repo, args.id, revision=getattr(args, "revision", None),
                             at=getattr(args, "at", None), actor=getattr(args, "actor", "user") or "user",
                             confirm=bool(getattr(args, "confirm", False)))
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(_compat_human(rep))
            print("  已保存：%s（combos/compat_reports/%s.json）" % (rep["id"], rep["id"]))
        return 0
    if verb == "compat-ack":
        rep = cc.ack_finding(root, repo, args.id, args.finding,
                             by=getattr(args, "by", "local-user") or "local-user",
                             at=getattr(args, "at", None), note=getattr(args, "note", None),
                             confirm=bool(getattr(args, "confirm", False)))
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(_compat_human(rep))
            print("  已记录显式 ack：finding=%s · by=%s · report_digest=%s" % (args.finding, getattr(args, "by", "local-user"), rep.get("report_digest")))
        return 0
    return 2
