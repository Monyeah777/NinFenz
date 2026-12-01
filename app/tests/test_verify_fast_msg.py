"""快车道消息的诚实性：读面数据缺席 ≠ 没有模块要跑。

两种情况的处理方式完全不同（前者要跑全量、后者可以放心），消息必须分开说。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _plan_only() -> str:
    proc = subprocess.run(
        [sys.executable, "scripts/verify_fast.py", "--plan-only"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=300, check=False,
    )
    assert proc.returncode == 0, (proc.returncode, proc.stderr[-500:])
    return proc.stdout + proc.stderr


def test_missing_faces_data_is_not_reported_as_nothing_to_run(repo) -> None:
    text = _plan_only()
    if "读面数据 0/" not in text:
        # 缓存区里有读面数据（例如刚跑过观测），这条前提不成立——不伪造结论
        return
    assert "无法做增量判断" in text, text[:800]
    assert "无待跑模块" not in text, "数据缺席时不能写成「没有模块要跑」"

def test_plan_reports_affected_checks_as_hint(repo) -> None:
    """快车道顺带给出「这次改动会碰到哪些 check」（静态读面推导，仅提示）。"""
    text = _plan_only()
    if "[i] 静态读面推导的受影响 check" not in text:
        # 映射文件缺失时该行不出现；这条用例的前提不成立，不伪造结论
        return
    line = next(l for l in text.splitlines() if "静态读面推导的受影响 check" in l)
    assert "仅提示" in line, line
    assert "子集运行需作者批准" in line, line
