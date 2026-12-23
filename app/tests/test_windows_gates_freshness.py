"""G-06: read-only GATES freshness check. BLOCKING since GATES/SELF_AUDIT were refreshed by a real gate run."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "windows_gates_freshness.py"
GATES = ROOT / "app" / "results" / "GATES.json"


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(ROOT),
                          capture_output=True, text=True)


def test_gates_freshness_self_test() -> None:
    r = _run("--self-test")
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    assert "self-test ok" in r.stdout


def test_gates_freshness_report_is_read_only_json() -> None:
    before = GATES.read_bytes()
    r = _run("--json")
    assert r.returncode in (0, 1), (r.stdout or "") + (r.stderr or "")
    report = json.loads(r.stdout)
    assert report["gates_head"] == json.loads(before.decode("utf-8"))["head"]
    assert report["git_head"] and report["git_head"] == report["git_head"].strip()
    assert isinstance(report["issues"], list)
    assert GATES.read_bytes() == before, "freshness check must never rewrite GATES.json"


def test_gates_freshness_green_blocking() -> None:
    """BLOCKING: GATES.json/SELF_AUDIT.json must come from a real run on current HEAD.

    Refreshed 2026-12-23 by `python app/gates/run_gates.py` (full QA0..QA8, no --only);
    see results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-CI2-REPORT.md G-06.
    """
    r = _run("--check", "--json")
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    report = json.loads(r.stdout)
    assert report["ok"] is True and report["issues"] == [], report["issues"]
    assert report["gates_head"] == report["git_head"] == report["self_audit_head"]
    assert report["gates_missing"] == [], report["gates_missing"]
    assert report["gates_expected"], "gate registry must be readable (not a vacuous pass)"


def test_report_names_stale_head_when_stale() -> None:
    report = json.loads(_run("--json").stdout)
    gates_head = json.loads(GATES.read_text(encoding="utf-8"))["head"]
    if gates_head != report["git_head"]:
        assert any("stale GATES.head" in i for i in report["issues"])
    missing = set(report.get("gates_expected") or []) - set(report["gates_present"])
    if missing:
        assert any("missing gates" in i for i in report["issues"])
