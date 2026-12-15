"""V6-04 S5：1000 条能力契约的投影/序列化性能预算（内部工程预算，不是外部 gate）。"""
from __future__ import annotations

import json
import subprocess
import sys

from conftest import REPO


def test_1000_capability_projection_budget_and_shape():
    p = subprocess.run(
        [sys.executable, "scripts/bench_capability_registry.py", "--times", "5", "--json"],
        cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", timeout=180,
    )
    assert p.returncode == 0, p.stderr
    bench = json.loads(p.stdout)
    assert bench["schema"] == "nf-capability-bench/1"
    assert bench["entries"] == 1000
    cases = bench["cases"]
    # 1k 注册表 JSON 序列化 p95 <= 200ms（计划 §3.1 内部预算）。
    assert cases["registry_json_1000"]["p95_ms"] <= 200.0, cases["registry_json_1000"]
    assert cases["cli_help_1000"]["p95_ms"] <= 200.0
    assert cases["mcp_tools_1000"]["p95_ms"] <= 200.0
    # 单次 schema 校验不因生成器体积退化；1000 条 TUI 文件投影放宽到 1s。
    assert cases["validate_instance_once"]["p95_ms"] <= 100.0
    assert cases["tui_catalog_1000"]["p95_ms"] <= 1000.0
