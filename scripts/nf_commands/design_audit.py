"""`nf design audit`：M_AUDIT 协议设计审计（决策过程质量）。"""
from __future__ import annotations

from pathlib import Path

from core.audit import check_audit, init_audit, scan_audit


def run(args, root: str = ".") -> int:
    """nf design audit：M_AUDIT 协议设计审计（决策过程质量）。

    audit init <question> --target T --mode {steelman,blindspot,full}
    audit --check <file>    # schema/verdict/清单边界；缺文件提示非红
    audit ls [--root]       # 审计记录索引
    """
    from pathlib import Path

    from core.audit import check_audit, init_audit, scan_audit

    if args.check_file:
        p = Path(args.check_file)
        warns = check_audit(p)
        if not warns:
            print(f"  ✓ 审计结构自检通过: {p}")
            return 0
        print(f"== nf design audit --check {p} ==")
        for w in warns:
            print(f"  ⚠ {w}")
        return 1
    if args.action == "init":
        if not args.question:
            print('  ✗ init 需要审计问题: nf design audit init "<问题>" --target T')
            return 2
        if not args.target:
            print('  ✗ init 需要 --target（被审计对象）: 如 --target "38 方案"')
            return 2
        out = Path(args.out) if args.out else Path.cwd() / "audit.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        init_audit(args.question, target=args.target, mode=args.mode,
                   context=args.context, path=out)
        print(f"== nf design audit init（mode={args.mode}）==")
        print(f"  ✓ audit.md 已生成: {out}")
        print("    按引导问卷完成各节回填，然后 --check 自检")
        return 0
    # ls
    root = Path(args.root)
    if not root.is_dir():
        print(f"  ✗ 目录不存在: {root}")
        return 1
    hits = scan_audit(root)
    print("== nf design audit ls ==")
    if not hits:
        print("  （无 audit.md——nf design audit init 生成第一份）")
        return 0
    print(f"  审计记录 {len(hits)} 份:")
    for h in hits:
        print(f"  · {h}")
    return 0
