"""G-07: Windows docs numbers must come from code/baseline (windows_docs_stats.py)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "windows_docs_stats.py"


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(ROOT),
                          capture_output=True, text=True)


def test_windows_docs_stats_self_test() -> None:
    r = _run("--self-test")
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    assert "self-test ok" in r.stdout


def test_windows_docs_stats_green() -> None:
    r = _run("--check")
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    assert "WINDOWS DOCS STATS: ok" in r.stdout
    payload = json.loads(r.stdout[: r.stdout.rfind("WINDOWS DOCS STATS: ok")].strip())
    assert payload["issues"] == []
    stats = payload["stats"]
    assert stats["pages"] == 82
    assert stats["main_window_buttons"] == 77
    assert stats["test_projects"] == 8
    assert stats["smoke_projects"] == 6
