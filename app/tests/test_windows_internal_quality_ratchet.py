"""Windows 内部质量度量棘轮：scripts/windows_internal_quality_ratchet.py --check 必须绿。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "windows_internal_quality_ratchet.py"
BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json"


def test_windows_internal_quality_ratchet_green() -> None:
    assert BASELINE.is_file(), "baseline missing"
    doc = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert doc["schema"] == "nf-windows-internal-quality-baseline/1"
    assert doc["metrics"]["members"]["max_lines"] == 143
    assert doc["metrics"]["smells"]["async_void"] == 44
    r = subprocess.run([sys.executable, str(SCRIPT), "--check"], cwd=str(ROOT), capture_output=True, text=True)
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    assert "WINDOWS QUALITY RATCHET: ok" in r.stdout
    r2 = subprocess.run([sys.executable, str(SCRIPT), "--self-test"], cwd=str(ROOT), capture_output=True, text=True)
    assert r2.returncode == 0, (r2.stdout or "") + (r2.stderr or "")
    assert "self-test ok" in r2.stdout

