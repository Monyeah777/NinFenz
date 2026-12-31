"""`nf run`：全链装配（管线 → 装配 → 质量门 → 导出）。"""
from __future__ import annotations

import glob
import os
import sys


def run(args, root: str, open_store, seed_store, portable_path) -> int:
    from core.pipeline import PipeOptions, pipe
    from core.pipeline_loader import load_pipeline_file
    _pl_arg = str(args.pipeline)
    _pl_path = _pl_arg if os.path.isfile(_pl_arg) else ""
    _dirs = [os.path.join(root, "03_管线库")] + sorted(
        glob.glob(os.path.join(root, "community", "*", "pipelines")))
    _avail = [os.path.basename(p)[:-3] for d in _dirs
              for p in sorted(glob.glob(os.path.join(d, "*.md")))]
    if not _pl_path:
        for _d in _dirs:
            for _p in sorted(glob.glob(os.path.join(_d, "*.md"))):
                _base = os.path.basename(_p)[:-3]
                if _base.split("_", 1)[0] == _pl_arg or _base == _pl_arg:
                    _pl_path = _p
                    break
            if _pl_path:
                break
    pipeline = load_pipeline_file(_pl_path or _pl_arg)
    if pipeline is None:
        print(f"✗ 管线解析失败：{_pl_arg}", file=sys.stderr)
        print("  修复指引：--pipeline 收**管线 md 路径**（如 03_管线库/P01_标准管线.md）"
              "或在场的管线编号；当前可用：%s"
              % ("（文件在场但解析失败：检查 frontmatter 与结构）" if _pl_path and not _avail
                 else "、".join(_avail) or "（未发现任何管线）"), file=sys.stderr)
        return 1

    store, err = open_store(args, args.store)   # 落点不可用 ⇒ 干净拒绝（含 OSError：盘/权限）
    if err is not None:
        return err
    if args.seed:
        stats = seed_store(store)
        print(f"  seed 装载：官方核心 {stats['core']} 件"
              f" + 轻混组合包 {stats['combo']} 件 → {portable_path(store.home)}")
    else:
        print(f"  store：{portable_path(store.home)}")

    selected = [m.strip() for m in args.modules.split(",") if m.strip()]
    # B2 变体：--variant-add/--variant-remove 经 apply_variant 变换 selected
    if args.variant_add or args.variant_remove:
        from core.variants import apply_variant
        v = apply_variant(selected, {
            "add": [x.strip() for x in args.variant_add.split(",") if x.strip()],
            "remove": [x.strip() for x in args.variant_remove.split(",") if x.strip()],
        })
        selected = v.selected
        print(f"  [变体] selected {args.modules.split(',')} → {selected}"
              + (f"（移除 {args.variant_remove}）" if args.variant_remove else ""))
    dest = args.dest
    r = pipe(
        store,
        pipeline,
        selected,
        opts=PipeOptions(
            include_references=not args.no_include_refs,
            fmt=args.fmt,
            dest_dir=dest,
            fail_on_gate=not args.force_export,
            doc_semantics=args.doc_semantics,
        ),
    )

    print(f"\n== 质量门 ==\n  PASS {r.gate.n_pass} · WARN {r.gate.n_warn}"
          f" · FAIL {r.gate.n_fail}" + ("（可产出）" if r.ok else "（存在 FAIL）"))
    # B1 可解释化：逐条含修复建议（quality_gate 报告样式，warn/fail 都 actionable）
    for issue in r.gate.issues:
        if issue.level in ("fail", "warn"):
            print(f"  [{issue.level.upper()}] {issue.message}")
            if issue.suggestion:
                print(f"      建议：{issue.suggestion}")
    for w in r.warnings:
        print(f"  [INFO] {w}")
    if r.export is not None:
        print("\n== 导出 ==")
        if r.export.files:
            for f in r.export.files:
                print(f"  ✓ {f}")
        if r.export.warnings:
            for w in r.export.warnings:
                print(f"  [导出] {w}")
    if not r.ok:
        print("\n✗ 质量门 FAIL（可信任度不变量）"
              + ("；已按 --force-export 导出诊断产物" if args.force_export
                 else "——修复装配后重跑或加 --force-export 看坏产物"), file=sys.stderr)
        return 1
    print("\n★ 全链管道 PASSED ✓")
    return 0
