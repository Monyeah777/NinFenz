"""G-08: structured risk ledger gate (DEBT_LEDGER -> risk.json)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "windows_risk_ledger.py"


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(ROOT),
                          capture_output=True, text=True)


def test_risk_ledger_self_test() -> None:
    r = _run("--self-test")
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    assert "self-test ok" in r.stdout


def test_risk_ledger_is_valid_and_complete() -> None:
    r = _run("--check", "--json")
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    payload = __import__("json").loads(r.stdout)
    assert payload["ok"] is True
    summary = payload["summary"]
    assert summary["total"] == 36
    assert summary["by_status"].get("fixed", 0) >= 1
    assert summary["by_status"].get("open", 0) >= 1
