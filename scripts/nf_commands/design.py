"""`nf design steelman`：钢人论证工作单（v2.6-A，可选决策辅助）。"""
from __future__ import annotations

from pathlib import Path

from core.steelman import check_worksheet, init_worksheet, scan_steelman


def run(args, machine_fail) -> int:
    """nf design steelman：钢人论证工作单（v2.6-A，可选决策辅助）。

    init "<问题>"            → 生成空白工作单（frontmatter + 六段 + 引导模板）
    steelman --check <file>  → 结构自检（缺项 warn 列表，空 = 通过）
    steelman ls [--root]     → 列决策档案索引（已有 steelman.md）
    """
    from pathlib import Path

    from core.steelman import check_worksheet, init_worksheet, scan_steelman

    if args.check_file:
        p = Path(args.check_file)
        if not p.exists():
            print(f"  ✗ 文件不存在: {p}（修复指引：用 `nf design steelman init \\\"<问题>\\\"` "
                  f"先生成工作单，再对该文件跑 --check）")
            return 1
        warns = check_worksheet(p.read_text(encoding="utf-8"))
        if not warns:
            print(f"  ✓ 结构自检通过（四步齐备 + meta 在场）: {p}")
            return 0
        print(f"== nf design steelman --check {p} ==")
        for w in warns:
            print(f"  ⚠ {w}")
        print(f"  → 缺项 {len(warns)} 条（补齐后重跑 --check）")
        return 1
    if args.action == "init":
        if not args.question:
            print("  ✗ init 需要问题描述: nf design steelman init \"<问题>\"")
            return 2
        out = Path(args.out) if args.out else Path.cwd() / "steelman.md"
        # 形状闸门（2026-10-01）：`--out <目录>` 此前落到 write 抛 `[Errno 13]`
        # 冒成「内部错误」（与 attest/st-validate 的 `--out` 同类）。
        if out.is_dir():
            return machine_fail(
                args, "--out 落点是目录：%s（修复指引：`--out` 给**文件**路径（缺省 = "
                      "当前目录 steelman.md））" % args.out, 1)
        out.parent.mkdir(parents=True, exist_ok=True)
        init_worksheet(args.question, context=args.context,
                       decider=args.decider, path=out)
        print("== nf design steelman init ==")
        print(f"  ✓ 工作单已生成: {out}")
        print("    用三套引导模板之一填充六段，然后跑 --check 自检")
        return 0
    # ls
    root = Path(args.root)
    if not root.is_dir():
        print(f"  ✗ 目录不存在: {root}")
        return 1
    hits = scan_steelman(root)
    print("== nf design steelman ls ==")
    if not hits:
        print("  （无 steelman 工作单——nf design steelman init 生成第一份）")
        return 0
    print(f"  决策档案 {len(hits)} 份:")
    for h in hits:
        print(f"  · {h}")
    return 0
