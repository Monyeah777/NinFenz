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
    # A-01 把最大成员块从 123 行降到 89 行，A-04 继续降到 58 行；只允许继续收紧。
    assert doc["metrics"]["members"]["max_lines"] <= 58
    assert doc["metrics"]["smells"]["async_void"] == 0
    r = subprocess.run([sys.executable, str(SCRIPT), "--check"], cwd=str(ROOT), capture_output=True, text=True)
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    assert "WINDOWS QUALITY RATCHET: ok" in r.stdout
    r2 = subprocess.run([sys.executable, str(SCRIPT), "--self-test"], cwd=str(ROOT), capture_output=True, text=True)
    assert r2.returncode == 0, (r2.stdout or "") + (r2.stderr or "")
    assert "self-test ok" in r2.stdout



def test_write_requires_force_after_increase(tmp_path, monkeypatch, capsys) -> None:
    import importlib.util
    spec = importlib.util.spec_from_file_location("ratchet_guard_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    doc = json.loads(BASELINE.read_text(encoding="utf-8"))
    lower = json.loads(json.dumps(doc))
    lower["metrics"]["smells"]["null_forgiving"] = -1
    target = tmp_path / "baseline.json"
    target.write_text(json.dumps(lower), encoding="utf-8")
    monkeypatch.setattr(mod, "BASELINE", target)
    monkeypatch.setattr(mod, "collect", lambda: doc)
    monkeypatch.setattr(sys, "argv", ["ratchet", "--write"])
    before = target.read_text(encoding="utf-8")
    assert mod.main() == 1
    assert "REFUSED --write" in capsys.readouterr().out
    assert target.read_text(encoding="utf-8") == before
    monkeypatch.setattr(sys, "argv", ["ratchet", "--write", "--force"])
    assert mod.main() == 0
    assert json.loads(target.read_text(encoding="utf-8"))["metrics"]["smells"]["null_forgiving"] == 0
