"""P-01: Windows perf SLO schema/existence + core startup benchmark."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SLO = ROOT / "results" / "app" / "WINDOWS_IADE_PERF_SLO-2026-12-24.json"


def test_windows_perf_slo_schema() -> None:
    doc = json.loads(SLO.read_text(encoding="utf-8"))
    assert doc["schema"] == "nf-windows-perf-slo/1"
    ids = [e["id"] for e in doc["entries"]]
    assert "core-startup-abi" in ids
    e = next(x for x in doc["entries"] if x["id"] == "core-startup-abi")
    assert e["budget_p95_ms"] > 0 and e["runs"] >= 1
    assert (ROOT / "scripts" / "windows_startup_bench.py").is_file()


def test_windows_core_startup_bench_meets_slo() -> None:
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "windows_startup_bench.py"), "--check", "--runs", "5"], cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    doc = json.loads(p.stdout.strip().splitlines()[-1])
    assert doc["ok"] is True and doc["p95_ms"] <= doc["budget_p95_ms"]


def test_startup_bench_is_wired_into_ci() -> None:
    wf = (ROOT / ".github" / "workflows" / "app-native.yml").read_text(encoding="utf-8")
    assert "windows_startup_bench.py --check" in wf
    assert "test_windows_perf_slo.py" in wf


def test_orders_list_is_virtualized_listview_not_scrollviewer_stack() -> None:
    xaml = (ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrdersPage.xaml").read_text(encoding="utf-8")
    assert 'x:Name="OrderList"' in xaml and "<ListView" in xaml
    line = next(l for l in xaml.splitlines() if 'x:Name="OrderList"' in l)
    assert 'Grid.Row="1"' in line and 'IsItemClickEnabled="True"' in line
    assert 'RowDefinition Height="*"' in xaml
    assert "<ScrollViewer" not in xaml, "ScrollViewer wrapper would disable ListView virtualization"
