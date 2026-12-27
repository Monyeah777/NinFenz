"""Tests for the standing Windows low-level defect hunter (scripts/windows_defect_hunter.py).

Covers: every rule's positive + negative fixtures (via the script's self-test),
severity ordering / fingerprint uniqueness / exemptions expiry semantics, CLI
exit codes, and one well-formedness snapshot over the real repository.
The real scan asserts invariants only, never a fixed finding count (the repo
is a moving target and the hunter exists to drive that number down).
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "windows_defect_hunter.py"
AS_OF = "2026-12-27"
RULES = (
    "jsonnode-reuse", "unlocked-write", "rust-rename-gap", "async-void", "empty-catch",
    "absolute-timing-assert", "copy-anchor", "stale-evidence", "weak-assertion",
)


def _load():
    spec = importlib.util.spec_from_file_location("windows_defect_hunter_testmod", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _run(*args: str, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args], cwd=str(ROOT),
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )


def test_self_test_passes_with_all_synthetic_positives_negatives_and_mutants() -> None:
    r = _run("--self-test")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "windows_defect_hunter self-test ok" in r.stdout


def test_rule_list_covers_required_defect_classes() -> None:
    r = _run("--list")
    assert r.returncode == 0, r.stderr
    for rule in RULES:
        assert rule in r.stdout, f"missing hunter rule {rule}"
    assert "mutation-survivor" in r.stdout  # opt-in probe rule is listed separately


def test_synthetic_snapshot_is_sorted_unique_and_severity_coded(tmp_path: Path) -> None:
    mod = _load()
    mod._selftest_fixture(tmp_path)
    report = mod.build_report(tmp_path.resolve(), None, date(2026, 12, 27), None, "S2")
    by_rule = report["summary"]["by_rule"]
    expected = {
        "jsonnode-reuse": 3, "unlocked-write": 2, "rust-rename-gap": 1, "async-void": 3,
        "empty-catch": 4, "absolute-timing-assert": 3, "copy-anchor": 1, "stale-evidence": 2,
        "weak-assertion": 4,
    }
    assert by_rule == expected, by_rule
    assert report["summary"]["total_findings_raw"] == sum(expected.values())
    assert report["summary"]["active"] == sum(expected.values())
    assert report["verdict"] == "fail"
    assert report["summary"]["by_severity"]["S1"] == 0

    rank = {"S1": 1, "S2": 2, "S3": 3}
    keys = [(rank[f["severity"]], f["rule"], f["path"], f["line"], f["symbol"]) for f in report["findings"]]
    assert keys == sorted(keys), "findings must be severity-ordered"
    fps = [f["fingerprint"] for f in report["findings"]]
    assert len(fps) == len(set(fps))
    for f in report["findings"]:
        assert (tmp_path / f["path"]).exists(), f["path"]
        assert f["message"] and f["fix"], f

    pass_report = mod.build_report(tmp_path.resolve(), None, date(2026, 12, 27), None, "S1")
    assert pass_report["verdict"] == "pass"
    none_report = mod.build_report(tmp_path.resolve(), None, date(2026, 12, 27), None, "none")
    assert none_report["verdict"] == "pass"


def test_exemptions_suppress_only_live_entries_and_go_stale(tmp_path: Path) -> None:
    mod = _load()
    mod._selftest_fixture(tmp_path)
    findings = mod.run_hunters(tmp_path, ["absolute-timing-assert"], date(2026, 12, 27))[0].findings
    assert len(findings) >= 1
    entries = [
        mod.ExemptionEntry(f.rule, f.fingerprint, f.path, f.symbol, "fixture reason", "qa", "2027-01-01")
        for f in findings
    ]
    active, suppressed, expired, stale = mod.apply_exemptions(findings, entries, date(2026, 12, 27))
    assert active == [] and len(suppressed) == len(findings) and not expired and not stale
    assert all(s["exemption"]["owner"] == "qa" for s in suppressed)

    active2, _s2, expired2, _st2 = mod.apply_exemptions(findings, entries, date(2027, 1, 2))
    assert len(active2) == len(findings), "expired exemption must reactivate the finding"
    assert len(expired2) == len(findings)
    stale_one = [mod.ExemptionEntry("x", "0" * 20, "p", "s", "gone", "qa", "2099-01-01")]
    _a, _s, _e, st = mod.apply_exemptions(findings, stale_one, date(2026, 12, 27))
    assert len(st) == 1
    stale_findings = mod.exemption_findings([], st, "exemptions.json")
    assert stale_findings and stale_findings[0].rule == "stale-exemption"
    assert "no longer matches" in stale_findings[0].message


def test_effective_evidence_state_recomputes_ttl_and_rejects_wrongly_current() -> None:
    mod = _load()
    ok = {"evidence_freshness": {"state": "current", "verified_at": "2026-12-20", "reviewed_at": "2026-12-20"}}
    assert mod.effective_evidence_state(ok, date(2026, 12, 27), 90)[0] == "current"
    assert mod.effective_evidence_state(ok, date(2027, 4, 1), 90)[0] == "expired"
    stale = {"evidence_freshness": {"state": "stale", "verified_at": "2026-12-20", "reviewed_at": None}}
    assert mod.effective_evidence_state(stale, date(2026, 12, 27), 90)[0] == "stale"
    obsolete = {"evidence_freshness": {"state": "obsolete", "verified_at": "2020-01-01"}}
    assert mod.effective_evidence_state(obsolete, date(2027, 12, 31), 90)[0] == "obsolete"


def test_cli_exit_codes_json_and_out_file(tmp_path: Path) -> None:
    mod = _load()
    mod._selftest_fixture(tmp_path)
    out = tmp_path / "report.json"
    r = _run("--root", str(tmp_path), "--json", "--as-of", AS_OF, "--no-exemptions",
             "--fail-on", "S2", "--out", str(out))
    assert r.returncode == 1, r.stderr
    data = json.loads(r.stdout)
    assert data["schema"] == "nf-windows-defect-hunter/1"
    assert data["verdict"] == "fail" and data["fail_on"] == "S2"
    assert data["summary"]["active"] == data["summary"]["total_findings_raw"] == sum(
        data["summary"]["by_rule"].values())
    assert json.loads(out.read_text(encoding="utf-8"))["summary"]["active"] == data["summary"]["active"]

    r0 = _run("--root", str(tmp_path), "--json", "--as-of", AS_OF, "--no-exemptions", "--fail-on", "S1")
    assert r0.returncode == 0, r0.stdout + r0.stderr
    assert json.loads(r0.stdout)["verdict"] == "pass"

    rn = _run("--root", str(tmp_path), "--json", "--as-of", AS_OF, "--no-exemptions", "--fail-on", "none")
    assert rn.returncode == 0
    assert json.loads(rn.stdout)["verdict"] == "pass"

    bad = _run("--root", str(tmp_path / "missing-root"))
    assert bad.returncode == 2


def test_real_repo_snapshot_is_well_formed_and_hunters_are_not_vacuous() -> None:
    r = _run("--json", "--as-of", AS_OF, "--no-exemptions")
    assert r.returncode in (0, 1), r.stderr
    data = json.loads(r.stdout)
    assert data["schema"] == "nf-windows-defect-hunter/1"
    assert [row["rule"] for row in data["rules"]] == list(RULES)
    assert data["verdict"] == ("fail" if r.returncode == 1 else "pass")
    rank = {"S1": 1, "S2": 2, "S3": 3}
    keys = [(rank[f["severity"]], f["rule"], f["path"], f["line"], f["symbol"]) for f in data["findings"]]
    assert keys == sorted(keys)
    assert len({f["fingerprint"] for f in data["findings"]}) == len(data["findings"])
    for f in data["findings"]:
        assert (ROOT / f["path"]).is_file(), f["path"]
        assert f["severity"] in rank and f["fix"] and f["message"]
    stats = {row["rule"]: row["stats"] for row in data["rules"]}
    assert stats["jsonnode-reuse"]["files_scanned"] > 50
    assert stats["rust-rename-gap"]["findings"] == 0, "F1: no Rust atomic write may delete its target before rename"
    assert stats["copy-anchor"]["files_scanned"] > 0
    assert stats["weak-assertion"]["asserts_seen"] > 1000
    assert stats["stale-evidence"]["total"] >= 1


def test_mutation_probe_generates_deterministic_described_mutants() -> None:
    mod = _load()
    src = "def f(a, b):\n    if a > b and a == 1:\n        return True\n    return False\n"
    a = mod.generate_mutants(src, max_mutants=10)
    b = mod.generate_mutants(src, max_mutants=10)
    assert [m["desc"] for m in a] == [m["desc"] for m in b]
    assert a, "must generate comparison/boolean mutants"
    assert any("Gt -> GtE" in m["desc"] for m in a)
    assert any("And -> swapped" in m["desc"] for m in a)
    for m in a:
        assert m["source"] != src and m["line"] > 0
    assert mod.generate_mutants(src, max_mutants=1) and len(mod.generate_mutants(src, max_mutants=1)) == 1
