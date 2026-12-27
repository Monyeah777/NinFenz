"""V6-04 S5：1000 条能力契约的投影/序列化性能预算（内部工程预算，不是外部 gate）。"""
from __future__ import annotations

import json
import subprocess
import sys

from conftest import REPO
import perf_gate


def test_1000_capability_projection_budget_and_shape():
    _perf_env = perf_gate.preflight()
    perf_results: list = []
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
    perf_results.append(perf_gate.check_samples("capability_registry_perf.registry_json_1000.p95", budget_ms=200.0, metric="p95", samples_ms=[cases["registry_json_1000"]["p95_ms"]], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("capability_registry_perf.cli_help_1000.p95", budget_ms=200.0, metric="p95", samples_ms=[cases["cli_help_1000"]["p95_ms"]], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("capability_registry_perf.mcp_tools_1000.p95", budget_ms=200.0, metric="p95", samples_ms=[cases["mcp_tools_1000"]["p95_ms"]], environment=_perf_env))
    # 单次 schema 校验不因生成器体积退化；1000 条 TUI 文件投影放宽到 1s。
    perf_results.append(perf_gate.check_samples("capability_registry_perf.validate_instance_once.p95", budget_ms=100.0, metric="p95", samples_ms=[cases["validate_instance_once"]["p95_ms"]], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("capability_registry_perf.tui_catalog_1000.p95", budget_ms=1000.0, metric="p95", samples_ms=[cases["tui_catalog_1000"]["p95_ms"]], environment=_perf_env))
    perf_gate.enforce(perf_results)


def test_cli_cold_start_does_not_import_jsonschema_for_cap_projection():
    """冷启动优化守卫：cap show/list 不需要 jsonschema（此前约 1s 导入成本）。"""
    import os
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO / "app" / "cli") + os.pathsep + env.get("PYTHONPATH", "")
    p = subprocess.run(
        [sys.executable, "-c",
         "import nf_app.cli, sys; print('jsonschema' in sys.modules)"],
        cwd=str(REPO), env=env, capture_output=True, text=True, timeout=60,
    )
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == "False"
