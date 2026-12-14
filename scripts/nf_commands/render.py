"""`nf render <pkg_dir> --fmt`：协议多出口渲染（A3：protocol.yaml → rules）。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from core.rules_render import render_protocol


def run(args, machine_fail) -> int:
    """nf render <pkg_dir> --fmt：协议多出口渲染（A3：protocol.yaml → rules）。"""
    from pathlib import Path

    from core.rules_render import render_protocol

    pkg_dir = Path(args.pkg_dir)
    if not (pkg_dir / "protocol.yaml").is_file():
        # 全命令面系统扫（2026-09-30）唯一余项：修复前这里漏成「内部错误：No such file …」
        print("  ✗ 不是协议包目录：%s（缺 protocol.yaml）"
              "（修复指引：给出含 protocol.yaml 的包目录，如 `community/技术文档域包`；"
              "`nf market --list` 可枚举已登记包）" % pkg_dir, file=sys.stderr)
        return 2
    # 形状闸门（2026-10-01）：`--dest <文件>` 此前落到 makedirs 抛 `[WinError 183]`，
    # 冒到 CLI 兜底报「内部错误」并回吐机器绝对路径（与 `--out`/`--store` 同类）。
    if args.dest and os.path.exists(args.dest) and not os.path.isdir(args.dest):
        return machine_fail(
            args, "--dest 落点是文件：%s（修复指引：`--dest` 给**目录**（相对仓库根或绝对皆可，"
                  "不存在会自动建）；产物文件名由本命令决定）" % args.dest, 2)
    try:
        txt = render_protocol(args.pkg_dir, args.fmt)
    except (OSError, ValueError) as exc:
        print("  ✗ 渲染失败：%s（修复指引：核对包内 protocol.yaml 是否合 01 §6.1 Schema）" % exc,
              file=sys.stderr)
        return 1
    out_name = {"agents": "AGENTS.md", "claude": "CLAUDE.md", "skill": "SKILL.md"}[args.fmt]
    dest = Path(args.dest) if args.dest else Path.cwd()
    dest.mkdir(parents=True, exist_ok=True)
    out_path = dest / out_name
    from core import atomic_write  # 交付件：原子写（2026-10-01 全量普查补齐）
    atomic_write.write_text(out_path, txt)
    pkg_basename = os.path.basename(args.pkg_dir.rstrip("/\\"))
    print(f"== nf render {pkg_basename} → {args.fmt} ==")
    print(f"  ✓ {out_path}")
    return 0


