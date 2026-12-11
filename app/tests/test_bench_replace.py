"""替换重算的核心耗时：给 C3 的「≤1s」一个可复跑的下界。

口径：只量 graph-compile + plan-replace（含进程启动），不含 App UI 与设备。
断言用宽松上界（3s），只为抓"慢到离谱"的回归；真实预算 1s 的判定看脚本输出。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("bench_replace", ROOT / "scripts" / "bench_replace.py")
MOD = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MOD)


def test_replace_latency_stays_well_under_budget(core) -> None:
    if not MOD.CORE.is_file():
        pytest.skip("release 核心不在（先 cargo build --release）")
    result = MOD.run(3)
    assert result["runs"] == 3
    assert result["total_ms"]["p95"] <= 3000, result
    # 报告里必须带上实际数字，避免"通过"却没有证据
    assert result["compile_ms"]["p50"] > 0 and result["replace_ms"]["p50"] > 0, result
