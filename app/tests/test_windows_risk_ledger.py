"""G-08: structured risk ledger gate (DEBT_LEDGER -> risk.json)."""

from __future__ import annotations

import subprocess
import sys
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "windows_risk_ledger.py"
LEDGER = ROOT / "results" / "app" / "WINDOWS_IADE_AUDIT-2026-12-21" / "risk.json"
POLICY_AS_OF = "2026-12-27"


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(ROOT),
                          capture_output=True, text=True)


def test_risk_ledger_self_test() -> None:
    r = _run("--self-test")
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    assert "self-test ok" in r.stdout


def test_risk_ledger_is_valid_and_complete() -> None:
    before = LEDGER.read_bytes()
    r = _run("--check", "--json", "--as-of", POLICY_AS_OF)
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    payload = json.loads(r.stdout)
    assert payload["ok"] is True
    summary = payload["summary"]
    assert summary["total"] == 36
    assert summary["by_status"].get("fixed", 0) >= 2
    assert summary["by_status"].get("open", 0) >= 1
    assert LEDGER.read_bytes() == before, "--check must be read-only"


def test_risk_ledger_freshness_is_honest() -> None:
    payload = json.loads(_run("--check", "--json", "--as-of", POLICY_AS_OF).stdout)
    fresh = payload["summary"]["freshness"]
    assert fresh["policy_schema"] == "nf-windows-risk-evidence-policy/1"
    assert fresh["by_state"] == {"current": 1, "stale": 35, "expired": 0, "obsolete": 0}
    assert payload["freshness_ok"] is False, "stale evidence is not current evidence"
    assert fresh["expired_ids"] == []
    assert "SR-23" in [i["id"] for i in json.loads(LEDGER.read_text(encoding="utf-8"))["items"]]
    doc = json.loads(LEDGER.read_text(encoding="utf-8"))
    items = {i["id"]: i for i in doc["items"]}
    sr23 = items["SR-23"]
    assert sr23["status"] == "fixed"
    assert sr23["evidence_freshness"]["state"] == "current"
    assert sr23["evidence_freshness"]["reviewed_at"] == POLICY_AS_OF
    assert any("test" in e["path"] for e in sr23["evidence"])
    assert any("MyersLineDiff.cs" in e["path"] for e in sr23["evidence"])
    for iid, item in items.items():
        f = item["evidence_freshness"]
        assert "verified_at" in f and "age_days" in f and "expires_at" in f, iid
        if iid != "SR-23":
            assert f["state"] == "stale", iid
            assert f["reviewed_at"] is None, iid
        assert iid not in fresh["stale_ids"] or iid != "SR-23"


def test_risk_ledger_expiry_and_strict_freshness_are_gated() -> None:
    before = LEDGER.read_bytes()
    expired = _run("--check", "--json", "--as-of", "2027-04-01")
    assert expired.returncode == 1, expired.stdout + expired.stderr
    payload = json.loads(expired.stdout)
    assert payload["ok"] is False
    assert "SR-23" in payload["expired_ids"]
    assert any("expired" in i for i in payload["issues"])
    strict = _run("--check", "--json", "--as-of", POLICY_AS_OF, "--strict-freshness")
    assert strict.returncode == 1, strict.stdout + strict.stderr
    sp = json.loads(strict.stdout)
    assert len(sp["stale_ids"]) == 35 and any("stale" in i for i in sp["issues"])
    assert LEDGER.read_bytes() == before
