"""Lightweight evidence-freshness guard tests (isolated git repos; never touch repo evidence)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "windows_evidence_guard.py"
RECEIPT = "app/results/EVIDENCE_FRESHNESS.json"
GATES = "app/results/GATES.json"
SELF_AUDIT = "app/results/SELF_AUDIT.json"


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    p = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, (args, p.stdout, p.stderr)
    return p


def _head(root: Path) -> str:
    return _git(root, "rev-parse", "HEAD").stdout.strip()


def _guard(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), *args], cwd=str(root),
                          capture_output=True, text=True, encoding="utf-8")


def _json(result: subprocess.CompletedProcess) -> dict:
    try:
        return json.loads(result.stdout)
    except ValueError:  # pragma: no cover - failure detail for debugging
        raise AssertionError("not JSON: " + result.stdout[:500] + result.stderr[:500])


def _write_snapshot(root: Path) -> None:
    """Write a self-consistent GATES/SELF_AUDIT snapshot for the current HEAD."""
    head = _head(root)
    dims = [{"id": "S0", "status": "covered"}]
    results = [{"gate": "QA0", "check": "a", "status": "PASS"},
               {"gate": "QA1", "check": "b", "status": "OPEN"}]
    summary = {"dimensions": 1, "covered": 1, "gap": 0, "open": 0, "p0": 0, "p1": 0}
    open_items = [{"id": "S3", "title": "x", "owner": "lead", "next": "x"}]
    gates = {"schema": "nf-app-gates/1", "head": head, "dimensions": dims,
             "open_items": open_items, "self_audit": summary, "results": results,
             "gates": {"QA0": {"checks": 1, "pass": 1, "fail": 0, "open": 0},
                       "QA1": {"checks": 1, "pass": 0, "fail": 0, "open": 1}}}
    audit = {"schema": "nf-app-self-audit/1", "head": head, "summary": summary,
             "dimensions": dims, "open_items": open_items}
    (root / GATES).write_text(json.dumps(gates, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (root / SELF_AUDIT).write_text(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _make_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "guard-test@example.invalid")
    _git(root, "config", "user.name", "evidence guard test")
    _git(root, "config", "commit.gpgsign", "false")
    (root / "app" / "gates").mkdir(parents=True)
    (root / "app" / "results").mkdir(parents=True)
    (root / "app" / "gates" / "gates.json").write_text(
        json.dumps({"gates": [{"id": "QA0"}, {"id": "QA1"}]}), encoding="utf-8")
    (root / "app" / "input.txt").write_text("v1\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    return root


def _fresh_repo(tmp_path: Path) -> Path:
    root = _make_repo(tmp_path)
    _write_snapshot(root)
    r = _guard(root, "--refresh", "--json")
    assert r.returncode == 0, r.stdout + r.stderr
    assert _json(r)["state"] == "fresh"
    return root


def test_guard_self_test() -> None:
    r = subprocess.run([sys.executable, str(SCRIPT), "--self-test"], cwd=str(ROOT),
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "self-test ok" in r.stdout


def test_evidence_commit_stays_fresh_after_head_moves(tmp_path: Path) -> None:
    root = _fresh_repo(tmp_path)
    before = _head(root)
    _git(root, "add", GATES, SELF_AUDIT, RECEIPT)
    _git(root, "commit", "-q", "-m", "commit evidence only")
    after = _head(root)
    assert after != before
    r = _guard(root, "--check", "--json")
    assert r.returncode == 0, r.stdout + r.stderr
    report = _json(r)
    assert report["ok"] is True and report["state"] == "fresh"
    assert report["gates_head"] == before and report["self_audit_head"] == before
    assert report["git_head"] == after
    assert report["heads_match_git"] is False
    assert report["subject_digest"] == report["receipt_subject_digest"]
    # GATES.head stays the run head by design: literal self-reference is impossible
    assert json.loads((root / GATES).read_text(encoding="utf-8"))["head"] == before


def test_untracked_snapshot_is_attested_and_then_check_is_read_only(tmp_path: Path) -> None:
    root = _make_repo(tmp_path)
    _write_snapshot(root)
    assert _guard(root, "--check", "--json").returncode == 1, "missing receipt must not be green"
    r = _guard(root, "--refresh", "--json")
    assert r.returncode == 0, r.stdout + r.stderr
    receipt = json.loads((root / RECEIPT).read_text(encoding="utf-8"))
    assert receipt["schema"] == "nf-windows-evidence-freshness/1"
    assert receipt["subject"]["kind"] == "gate-input-head-tree-sha256/1"
    assert receipt["evidence"]["gates"]["sha256"].startswith("sha256:")
    watched = [root / GATES, root / SELF_AUDIT, root / RECEIPT]
    snap = [p.read_bytes() for p in watched]
    r2 = _guard(root, "--check", "--json")
    assert r2.returncode == 0 and _json(r2)["state"] == "fresh"
    assert [p.read_bytes() for p in watched] == snap, "--check must never rewrite evidence"


def test_stale_input_refuses_fast_refresh_and_keeps_evidence_bytes(tmp_path: Path) -> None:
    root = _fresh_repo(tmp_path)
    _git(root, "add", GATES, SELF_AUDIT, RECEIPT)
    _git(root, "commit", "-q", "-m", "evidence")
    watched = [root / GATES, root / SELF_AUDIT, root / RECEIPT]
    snap = [p.read_bytes() for p in watched]
    (root / "app" / "input.txt").write_text("v2-uncommitted\n", encoding="utf-8")
    r = _guard(root, "--check", "--json")
    assert r.returncode == 1
    report = _json(r)
    assert report["state"] == "stale" and report["dirty_gate_inputs"] == ["app/input.txt"]
    r2 = _guard(root, "--refresh", "--json")
    assert r2.returncode == 3, r2.stdout + r2.stderr
    assert _json(r2)["action"] == "needs_commit"
    assert [p.read_bytes() for p in watched] == snap, "refused refresh must not rewrite evidence"
    _git(root, "add", "app/input.txt")
    _git(root, "commit", "-q", "-m", "change gate input")
    r3 = _guard(root, "--check", "--json")
    assert r3.returncode == 1
    report3 = _json(r3)
    assert report3["dirty_gate_inputs"] == []
    assert any("subject digest mismatch" in i for i in report3["issues"])
    r4 = _guard(root, "--refresh", "--json")
    assert r4.returncode == 3 and _json(r4)["action"] == "needs_full_run"
    assert [p.read_bytes() for p in watched] == snap
    # simulate a completed full run at the new HEAD, then fast attest
    _write_snapshot(root)
    r5 = _guard(root, "--refresh", "--json")
    assert r5.returncode == 0 and _json(r5)["state"] == "fresh"
    assert _guard(root, "--check", "--json").returncode == 0


def test_after_commit_is_green_only_when_binding_survives(tmp_path: Path) -> None:
    root = _fresh_repo(tmp_path)
    _git(root, "add", GATES, SELF_AUDIT, RECEIPT)
    _git(root, "commit", "-q", "-m", "evidence")
    _git(root, "commit", "--allow-empty", "-q", "-m", "empty commit")
    r = _guard(root, "--after-commit", "--json")
    assert r.returncode == 0, r.stdout + r.stderr
    assert _json(r)["action"] == "already_fresh"
    (root / "app" / "input.txt").write_text("changed\n", encoding="utf-8")
    _git(root, "add", "app/input.txt")
    _git(root, "commit", "-q", "-m", "gate input change")
    r2 = _guard(root, "--after-commit", "--json")
    assert r2.returncode == 3, r2.stdout + r2.stderr
    assert _json(r2)["action"] == "needs_full_run"
    # automation must not create commits or silently bind changed inputs
    assert _head(root) == _git(root, "rev-parse", "HEAD").stdout.strip()
    assert _guard(root, "--check", "--json").returncode == 1


def test_install_hook_preserves_existing_content_and_is_idempotent(tmp_path: Path) -> None:
    root = _make_repo(tmp_path)
    hooks = root / ".git" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    hook = hooks / "post-commit"
    hook.write_text("#!/bin/sh\necho my-existing-hook\n", encoding="utf-8")
    r = _guard(root, "--install-hook", "--json")
    assert r.returncode == 0, r.stdout + r.stderr
    report = _json(r)
    assert report["ok"] is True and report["action"] == "installed"
    text = hook.read_text(encoding="utf-8")
    assert "echo my-existing-hook" in text and "# >>> nf-windows-evidence-guard >>>" in text
    assert "--after-commit --quiet" in text
    r2 = _guard(root, "--install-hook", "--json")
    assert r2.returncode == 0 and _json(r2)["action"] == "already_installed"
    assert hook.read_text(encoding="utf-8") == text, "installer must be idempotent"


def test_tampered_evidence_is_not_green(tmp_path: Path) -> None:
    root = _fresh_repo(tmp_path)
    gates = json.loads((root / GATES).read_text(encoding="utf-8"))
    gates["results"][0]["status"] = "FAIL"  # tally now lies / content hash differs
    (root / GATES).write_text(json.dumps(gates, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    r = _guard(root, "--check", "--json")
    assert r.returncode == 1
    report = _json(r)
    assert report["ok"] is False and report["evidence_sha256_ok"] is False
    assert any("does not match the receipt" in i for i in report["issues"])
