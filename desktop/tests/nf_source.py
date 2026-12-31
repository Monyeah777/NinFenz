"""nf CLI 源面：scripts/nf.py + scripts/nf_commands/*.py（Port Graph 拆分后的全量命令体）。

为什么集中在一处：多件判据（面判别键 / 写法闸门 / 退出码口径 / 原子写 / 旗标普查）此前
只读 scripts/nf.py 一件；拆分后命令体迁入 scripts/nf_commands/*.py，只读 nf.py 会让
「扫描器不空转」类判据失效（实测只剩 5 个字典面 / 0 个写 sink）。统一走本助手的
nf_source() / nf_files()，新增分片无需再改各判据。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NF = ROOT / "scripts" / "nf.py"
NF_COMMANDS = ROOT / "scripts" / "nf_commands"


def nf_files() -> list:
    """整个 CLI 源面（顺序稳定：nf.py 在先，其后按文件名排的分片）。"""
    return [NF, *sorted(NF_COMMANDS.glob("*.py"))]


def nf_source() -> str:
    """整个 CLI 源面拼成一份文本（只用于子串/正则/ast 扫描，不用于行号定位）。"""
    return "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in nf_files())
