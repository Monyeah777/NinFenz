"""G-06: read-only GATES freshness check. BLOCKING since GATES/SELF_AUDIT were refreshed by a real gate run."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "windows_gates_freshness.py"
GUARD = ROOT / "scripts" / "windows_evidence_guard.py"
GATES = ROOT / "app" / "results" / "GATES.json"


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(ROOT),
                          capture_output=True, text=True)


def _guard(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(GUARD), "--root", str(ROOT), *args], cwd=str(ROOT),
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
    """BLOCKING: evidence must be bound to the gate-input tree of HEAD.

    `windows_gates_freshness.py --check` remains a read-only diagnostic for the
    snapshot's literal `head`; after an evidence-only commit that literal head is
    necessarily the parent commit (a file cannot contain its own commit SHA).  The
    binding gate is therefore the content-addressed receipt checked by
    `windows_evidence_guard.py --check`: snapshot consistency + evidence sha256 +
    HEAD tree subject digest + no dirty tracked gate inputs.  Refresh with
    `python scripts/windows_evidence_guard.py --refresh --full` after gate inputs change.
    """
    r = _guard("--check", "--json")
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    report = json.loads(r.stdout)
    assert report["ok"] is True and report["state"] == "fresh", report["issues"]
    assert report["snapshot_ok"] is True and report["evidence_sha256_ok"] is True
    assert report["subject_digest"] == report["receipt_subject_digest"]
    assert report["subject_file_count"] > 0, "digest must cover real HEAD tree content"
    assert report["dirty_gate_inputs"] == []
    assert report["gates_head"] and report["self_audit_head"]


def test_report_names_stale_head_when_stale() -> None:
    report = json.loads(_run("--json").stdout)
    gates_head = json.loads(GATES.read_text(encoding="utf-8"))["head"]
    if gates_head != report["git_head"]:
        assert any("stale GATES.head" in i for i in report["issues"])
    missing = set(report.get("gates_expected") or []) - set(report["gates_present"])
    if missing:
        assert any("missing gates" in i for i in report["issues"])
