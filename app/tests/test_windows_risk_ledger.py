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
REVIEWED_HEAD = "f18eda1336b6ccf02ea9ac491db324bf6ba4662b"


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
    # 2026-12-27 full re-review: SR-12/SR-20 (and SR-05/SR-22 already fixed) are fixed;
    # SR-25 (S3 perf check) is explicitly deferred; the rest keep accepted partial fixes.
    assert summary["by_status"] == {"fixed": 22, "accepted": 13, "deferred": 1}
    assert payload["structural_issues"] == []
    assert LEDGER.read_bytes() == before, "--check must be read-only"


def test_risk_ledger_freshness_is_honest() -> None:
    payload = json.loads(_run("--check", "--json", "--as-of", POLICY_AS_OF).stdout)
    fresh = payload["summary"]["freshness"]
    assert fresh["policy_schema"] == "nf-windows-risk-evidence-policy/1"
    assert fresh["as_of"] == POLICY_AS_OF
    assert fresh["by_state"] == {"current": 36, "stale": 0, "expired": 0, "obsolete": 0}
    assert payload["freshness_ok"] is True, "all 36 items were re-reviewed at 2026-12-27"
    assert payload["freshness_issues"] == []
    assert fresh["stale_ids"] == [] and fresh["expired_ids"] == []
    doc = json.loads(LEDGER.read_text(encoding="utf-8"))
    assert doc["head"] == REVIEWED_HEAD
    assert doc["review"]["reviewed_head"] == REVIEWED_HEAD
    assert doc["review"]["reviewed_at"] == POLICY_AS_OF
    assert doc["evidence_policy"]["review_scope"].startswith("2026-12-27 full sweep")
    items = {i["id"]: i for i in doc["items"]}
    assert len(items) == 36
    for iid, item in items.items():
        f = item["evidence_freshness"]
        assert f["state"] == "current", iid
        assert f["verified_at"] == POLICY_AS_OF and f["reviewed_at"] == POLICY_AS_OF, iid
        assert f["age_days"] == 0 and f["max_age_days"] == 90, iid
        assert f["expires_at"] == "2027-03-27", iid
        assert f["reviewed_head"] == REVIEWED_HEAD, iid
        assert isinstance(f.get("reason"), str) and f["reason"].strip(), iid
        assert isinstance(f.get("next"), str) and f["next"].strip(), iid
    # Items re-decided in the 2026-12-27 sweep (not copied from the old stale snapshot).
    for iid in ("SR-05", "SR-12", "SR-20", "SR-22"):
        assert items[iid]["status"] == "fixed", iid
        assert any("test" in e["path"].lower() for e in items[iid]["evidence"]), iid
    sr12 = items["SR-12"]
    assert any("PackInstallerTests.cs" in e["path"] for e in sr12["evidence"])
    assert any("PackInstaller.cs" in e["path"] for e in sr12["evidence"])
    sr20 = items["SR-20"]
    assert any("EnsureConcurrencyTests.cs" in e["path"] for e in sr20["evidence"])
    sr5 = items["SR-05"]
    assert any("SecurityRegressions.cs" in e["path"] for e in sr5["evidence"])
    assert any("iade.rs" in e["path"] for e in sr5["evidence"])
    sr22 = items["SR-22"]
    assert any("SetParamsCasTests.cs" in e["path"] for e in sr22["evidence"])
    assert any("ADR-0007" in e["path"] for e in sr22["evidence"])
    sr25 = items["SR-25"]
    assert sr25["status"] == "deferred"
    assert sr25["defer_reason"].strip() and sr25["review_after"] == "2027-03-31"
    assert sr25["owner"] == "lead"
    assert items["SR-23"]["evidence_freshness"]["state"] == "current"
    assert any("MyersLineDiff.cs" in e["path"] for e in items["SR-23"]["evidence"])


def test_risk_ledger_expiry_and_strict_freshness_are_gated() -> None:
    before = LEDGER.read_bytes()
    strict = _run("--check", "--json", "--as-of", POLICY_AS_OF, "--strict-freshness")
    assert strict.returncode == 0, strict.stdout + strict.stderr
    sp = json.loads(strict.stdout)
    assert sp["ok"] is True and sp["stale_ids"] == [] and sp["freshness_issues"] == []
    assert sp["summary"]["freshness"]["by_state"]["current"] == 36
    expired = _run("--check", "--json", "--as-of", "2027-04-01")
    assert expired.returncode == 1, expired.stdout + expired.stderr
    payload = json.loads(expired.stdout)
    assert payload["ok"] is False
    assert "SR-23" in payload["expired_ids"]
    assert len(payload["expired_ids"]) == 36
    assert any("expired" in i for i in payload["issues"])
    assert LEDGER.read_bytes() == before
