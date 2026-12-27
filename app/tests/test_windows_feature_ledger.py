"""T-01: feature-ledger consistency gate (82 pages, evidence anchors, negative self-test)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / "results" / "app" / "WINDOWS_IADE_AUDIT-2026-12-21"
LEDGER = AUDIT / "WINDOWS_IADE_FEATURE_LEDGER-2026-12-24.json"
EVIDENCE = AUDIT / "WINDOWS_IADE_FEATURE_LEDGER_EVIDENCE-2026-12-27.json"
SCRIPT = ROOT / "scripts" / "windows_feature_ledger_gate.py"


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(ROOT),
                          capture_output=True, text=True)


def test_feature_ledger_has_8_columns_82_unique_page_rows_and_evidence() -> None:
    doc = json.loads(LEDGER.read_text(encoding="utf-8"))
    assert doc["schema"] == "nf-windows-feature-ledger/1"
    assert doc["columns"] == ["id", "title", "requirement", "status", "owner", "evidence", "test", "notes"]
    entries = doc["entries"]
    assert len(entries) == 82 and len({e["id"] for e in entries}) == 82
    for e in entries:
        assert set(doc["columns"]) <= set(e)
        assert e["status"] in ("done", "partial")
        assert (ROOT / e["evidence"]).is_file(), e["evidence"]
        assert (ROOT / e["test"]).is_file(), e["test"]
        assert "成功" in e["requirement"] and "失败" in e["requirement"], e["id"]
    counts = doc["summary"]
    done = sum(1 for e in entries if e["status"] == "done")
    partial = sum(1 for e in entries if e["status"] == "partial")
    assert counts["total"] == 82 and counts["done"] == done and counts["partial"] == partial
    assert done > 0 and done + partial == 82, "coverage must be real, not all-partial or fabricated"
    evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    assert evidence["schema"] == "nf-windows-feature-ledger-evidence/1"
    assert len(evidence["entries"]) == 82
    assert evidence["counts"] == {"total": 82, "done": done, "partial": partial}


def test_feature_ledger_gate_check_passes_and_matches_summary() -> None:
    r = _run("--check", "--json")
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    report = json.loads(r.stdout)
    assert report["ok"] is True and report["issues"] == [], report["issues"]
    doc = json.loads(LEDGER.read_text(encoding="utf-8"))["summary"]
    assert report["counts"] == {"total": doc["total"], "done": doc["done"], "partial": doc["partial"]}


def test_feature_ledger_gate_rejects_bad_evidence_and_bad_status() -> None:
    r = _run("--self-test", "--json")
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    report = json.loads(r.stdout)
    assert report["selftest"] is True and report["problems"] == [], report["problems"]


def test_feature_ledger_states_evidence_strength_is_core_and_static_not_winui_uia() -> None:
    """T-01 ledger must state its evidence strength: Core behavior + static wiring, NOT WinUI/UIA."""
    from collections import Counter

    ledger = json.loads(LEDGER.read_text(encoding="utf-8"))
    evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    strength = ledger["evidence_strength"]
    assert strength == evidence["evidence_strength"]
    assert strength["uia"] is False and strength["winui_click_e2e"] is False and strength["real_window_smoke"] is False
    assert "not winui" in strength["summary"].lower() and "not uia" in strength["summary"].lower()
    assert strength["page_wiring"] == "static-only"
    layers = dict(sorted(Counter(e.get("layer") for e in evidence["entries"]).items()))
    assert strength["counts_by_layer"] == layers
    assert "evidence_strength" in ledger["summary"]
    assert all("非 WinUI 点击/UIA" in e["notes"] for e in ledger["entries"])
