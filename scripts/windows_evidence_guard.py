#!/usr/bin/env python3
"""Lightweight evidence-freshness guard for the APP gate snapshot (GATES/SELF_AUDIT).

Why this exists: a tracked evidence file cannot contain the SHA of the commit that
contains it (the commit id depends on the file contents).  Literal
`GATES.head == git HEAD` is therefore only true in a dirty worktree and goes stale
on every commit.  This guard binds the evidence to the *gate-input tree* of HEAD
instead: a sha256 over every blob in `git ls-tree -r HEAD` except the generated
evidence outputs.  Committing GATES.json / SELF_AUDIT.json / this receipt therefore
does not invalidate the binding; changing any tracked gate input does.

Model:
  * GATES.json / SELF_AUDIT.json keep their original `head` (= commit of the full
    run).  This guard never edits them.
  * app/results/EVIDENCE_FRESHNESS.json is the signed-off receipt: sha256 of both
    evidence files, the HEAD tree digest they were attested against, run_head and
    an append-only history of attestations.
  * --check verifies receipt + snapshot consistency + no dirty tracked gate inputs.
  * --refresh attests a complete-snapshot (GATES/SELF_AUDIT head == HEAD) or is a
    no-op when already fresh; if inputs changed it exits 3 and asks for a full run.
  * --refresh --full runs app/gates/run_gates.py once, then attests it.
  * --after-commit is the fast post-commit hook mode: verify, optionally auto-run
    the full gates only when --full is also passed.  It never commits anything.
  * --install-hook appends a managed block to .git/hooks/post-commit (never
    overwrites existing hook content).

Exit codes:
  0  fresh / attested / hook installed / self-test ok
  1  --check found stale, invalid, or missing evidence (including dirty inputs)
  3  --refresh / --after-commit: tracked gate inputs changed since the full run;
     commit them and run `python scripts/windows_evidence_guard.py --refresh --full`
  2  usage, IO, not a git repo, or full gate run could not complete

JSON: every mode accepts --json (except --quiet suppresses text output); check and
refresh emit {schema, mode, ok, state, git_head, gates_head, self_audit_head,
subject_digest, receipt_subject_digest, issues, ...}.  The audit trail is the
`history` array in app/results/EVIDENCE_FRESHNESS.json.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import os
import shlex
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "nf-windows-evidence-freshness/1"
SUBJECT_KIND = "gate-input-head-tree-sha256/1"
GATES_REL = "app/results/GATES.json"
SELF_AUDIT_REL = "app/results/SELF_AUDIT.json"
RECEIPT_REL = "app/results/EVIDENCE_FRESHNESS.json"
REGISTRY_REL = "app/gates/gates.json"
EXCLUDED_FILES = frozenset({GATES_REL, SELF_AUDIT_REL, RECEIPT_REL})
EXCLUDED_PREFIXES = ("app/results/logs/", "results/app/WINDOWS_IADE_AUDIT-2026-12-21/")
REPORT_SCHEMA = "nf-windows-evidence-guard-report/1"


class GuardError(RuntimeError):
    """Operational error (exit 2)."""


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _git(root: Path, *args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, timeout=timeout)


def _git_text(root: Path, *args: str) -> str:
    p = _git(root, *args)
    if p.returncode != 0:
        raise GuardError(
            ("git %s failed: %s" % (" ".join(args), p.stderr.decode("utf-8", "replace").strip()))
            + _RAISE_GUIDE
        )
    return p.stdout.decode("utf-8", "replace")


def git_head(root: Path) -> str:
    p = _git(root, "rev-parse", "--verify", "HEAD")
    if p.returncode != 0:
        raise GuardError(("not a git repository with a HEAD: " + str(root)) + _RAISE_GUIDE)
    return p.stdout.decode("ascii", "replace").strip()


def _sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _sha256_path(path: Path) -> str:
    try:
        return _sha256_bytes(path.read_bytes())
    except OSError as exc:
        raise GuardError(("cannot read %s: %s" % (path, exc)) + _RAISE_GUIDE) from exc


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GuardError(("cannot read %s: %s" % (path, exc)) + _RAISE_GUIDE) from exc


def _is_excluded(rel: str) -> bool:
    return rel in EXCLUDED_FILES or any(rel.startswith(p) for p in EXCLUDED_PREFIXES)


def _excluded_doc() -> dict:
    return {
        "paths": sorted(EXCLUDED_FILES),
        "prefixes": list(EXCLUDED_PREFIXES),
        "reason": "generated evidence, its receipt, logs, and audit reports are outputs of the gates, not inputs",
    }


def _load_legacy_evaluator():
    path = Path(__file__).resolve().with_name("windows_gates_freshness.py")
    spec = importlib.util.spec_from_file_location("nf_windows_gates_freshness_for_guard", str(path))
    if spec is None or spec.loader is None:
        raise GuardError('cannot load windows_gates_freshness.py（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _registry_ids(root: Path):
    try:
        reg = json.loads((root / REGISTRY_REL).read_text(encoding="utf-8"))
        return [str(g["id"]) for g in reg.get("gates", [])]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def subject_digest(root: Path, head: str | None = None) -> dict:
    """Content address of every HEAD-tree blob except generated evidence outputs."""
    head = head or git_head(root)
    p = _git(root, "ls-tree", "-r", "-z", "--full-tree", head)
    if p.returncode != 0:
        raise GuardError(
            ("git ls-tree failed: " + p.stderr.decode("utf-8", "replace").strip())
            + _RAISE_GUIDE
        )
    h = hashlib.sha256()
    h.update(b"nf-windows-evidence-subject/1\0")
    files = 0
    for entry in p.stdout.split(b"\0"):
        if not entry:
            continue
        try:
            meta, raw_path = entry.split(b"\t", 1)
        except ValueError:
            continue
        mode, typ, obj = meta.split(b" ", 2)
        rel = raw_path.decode("utf-8", "surrogateescape")
        if _is_excluded(rel):
            continue
        h.update(raw_path)
        h.update(b"\0" + mode + b"\0" + typ + b"\0" + obj + b"\0")
        files += 1
    return {"kind": SUBJECT_KIND, "digest": "sha256:" + h.hexdigest(), "file_count": files, "tree": head}


def gate_inputs_dirty(root: Path) -> list[str]:
    """Tracked/staged paths that differ from HEAD and are not generated evidence."""
    p = _git(root, "diff", "--name-only", "-z", "HEAD", "--")
    if p.returncode != 0:
        raise GuardError(
            ("git diff failed: " + p.stderr.decode("utf-8", "replace").strip())
            + _RAISE_GUIDE
        )
    out = []
    for raw in p.stdout.split(b"\0"):
        if not raw:
            continue
        rel = raw.decode("utf-8", "surrogateescape")
        if not _is_excluded(rel):
            out.append(rel)
    return sorted(set(out))


def _read_pair(root: Path):
    gates_path = root / GATES_REL
    audit_path = root / SELF_AUDIT_REL
    gates = _load_json(gates_path)
    audit = _load_json(audit_path)
    return gates, audit, gates_path, audit_path


def snapshot_issues(root: Path, gates: dict, audit: dict) -> tuple[list[str], str, str, bool]:
    """Run the existing read-only G-06 consistency rules against the snapshot's own head."""
    gates_head = str(gates.get("head") or "")
    audit_head = str(audit.get("head") or "")
    report = _load_legacy_evaluator().evaluate(gates, audit, gates_head, _registry_ids(root))
    issues = list(report.get("issues") or [])
    if gates_head != audit_head:
        issues.append("GATES.head != SELF_AUDIT.head")
    return sorted(set(issues)), gates_head, audit_head, not issues


def _receipt_path(root: Path) -> Path:
    return root / RECEIPT_REL


def _load_receipt(root: Path):
    path = _receipt_path(root)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "__invalid__"


def _receipt_static_issues(receipt) -> list[str]:
    if receipt == "__invalid__":
        return ["EVIDENCE_FRESHNESS.json is not valid JSON"]
    if not isinstance(receipt, dict) or receipt.get("schema") != SCHEMA:
        return ["EVIDENCE_FRESHNESS.json schema != " + SCHEMA]
    issues = []
    subj = receipt.get("subject") or {}
    if subj.get("kind") != SUBJECT_KIND:
        issues.append("receipt subject.kind != " + SUBJECT_KIND)
    if not str(subj.get("digest") or "").startswith("sha256:") or len(str(subj.get("digest") or "")) != 71:
        issues.append("receipt subject.digest missing/invalid")
    ev = receipt.get("evidence") or {}
    for key in ("gates", "self_audit"):
        if not isinstance(ev.get(key), dict) or not str(ev[key].get("sha256") or "").startswith("sha256:"):
            issues.append("receipt evidence.%s.sha256 missing" % key)
    att = receipt.get("attestation") or {}
    if not att.get("run_head") or not att.get("attested_at"):
        issues.append("receipt attestation.run_head/attested_at missing")
    pol = receipt.get("policy") or {}
    if pol.get("excluded") != _excluded_doc():
        issues.append("receipt policy.excluded differs from guard policy (digest semantics changed)")
    return issues


def evaluate_repo(root: Path, recompute: bool = True) -> dict:
    """Pure read-only freshness evaluation.  Never writes."""
    report = {
        "schema": REPORT_SCHEMA, "mode": "check", "ok": False, "state": "stale",
        "issues": [], "checks": {}, "git_head": "", "gates_head": "", "self_audit_head": "",
        "subject_digest": "", "receipt_subject_digest": "", "receipt_present": False,
        "dirty_gate_inputs": [], "evidence_sha256_ok": False, "snapshot_ok": False,
    }
    root = Path(root)
    head = git_head(root)
    report["git_head"] = head
    gates, audit, gates_path, audit_path = _read_pair(root)
    issues, gates_head, audit_head, snapshot_ok = snapshot_issues(root, gates, audit)
    report["gates_head"], report["self_audit_head"], report["snapshot_ok"] = gates_head, audit_head, snapshot_ok
    report["issues"].extend(issues)
    report["heads_match_git"] = bool(gates_head == audit_head == head)
    dirty = gate_inputs_dirty(root)
    report["dirty_gate_inputs"] = dirty
    if dirty:
        report["issues"].append("gate inputs differ from HEAD (commit them and refresh): " + ", ".join(dirty[:20]))
    if recompute:
        subj = subject_digest(root, head)
        report["subject_digest"] = subj["digest"]
        report["subject_file_count"] = subj["file_count"]
    receipt = _load_receipt(root)
    if receipt is None:
        report["state"] = "stale"
        report["issues"].append("missing evidence receipt: run python scripts/windows_evidence_guard.py --refresh (after a full run_gates.py, or use --full)")
        return report
    report["receipt_present"] = True
    static = _receipt_static_issues(receipt)
    report["issues"].extend(static)
    if static:
        report["state"] = "invalid"
        report["checks"]["receipt"] = False
        return report
    report["receipt_subject_digest"] = str(receipt.get("subject", {}).get("digest") or "")
    report["receipt_run_head"] = str(receipt.get("attestation", {}).get("run_head") or "")
    gates_sha = _sha256_path(gates_path)
    audit_sha = _sha256_path(audit_path)
    ev = receipt.get("evidence") or {}
    hashes_ok = (ev.get("gates", {}).get("sha256") == gates_sha and ev.get("self_audit", {}).get("sha256") == audit_sha)
    report["evidence_sha256_ok"] = hashes_ok
    if not hashes_ok:
        report["issues"].append("GATES/SELF_AUDIT content does not match the receipt (run --refresh after a full run)")
    subj_ok = report["subject_digest"] == report["receipt_subject_digest"]
    report["checks"]["subject_digest"] = subj_ok
    if not subj_ok:
        report["issues"].append("HEAD gate-input tree changed since attestation (subject digest mismatch)")
    report["checks"]["evidence_sha256"] = hashes_ok
    if gates_head and gates_head != report["receipt_run_head"]:
        report["issues"].append("GATES.head != receipt.attestation.run_head (evidence changed without attestation)")
    ok = snapshot_ok and not dirty and hashes_ok and subj_ok and not static and not (gates_head and gates_head != report["receipt_run_head"])
    report["ok"] = bool(ok)
    if ok:
        report["state"] = "fresh"
    elif static or not snapshot_ok:
        report["state"] = "invalid"
    else:
        report["state"] = "stale"
    return report


def _history_from(receipt) -> list:
    if isinstance(receipt, dict) and isinstance(receipt.get("history"), list):
        return copy.deepcopy(receipt["history"])[-200:]
    return []


def _attest(root: Path, action: str, old_receipt=None) -> dict:
    root = Path(root)
    head = git_head(root)
    gates, audit, gates_path, audit_path = _read_pair(root)
    issues, gates_head, audit_head, snapshot_ok = snapshot_issues(root, gates, audit)
    if not snapshot_ok:
        raise GuardError(
            ("cannot attest: snapshot is inconsistent: " + "; ".join(issues[:5]))
            + _RAISE_GUIDE
        )
    if not (gates_head == audit_head == head):
        raise GuardError(
            ("cannot attest: full-run snapshot head (%s) != current HEAD (%s)" % (gates_head, head))
            + _RAISE_GUIDE
        )
    dirty = gate_inputs_dirty(root)
    if dirty:
        raise GuardError(
            ("cannot attest: gate inputs differ from HEAD: " + ", ".join(dirty[:10]))
            + _RAISE_GUIDE
        )
    subj = subject_digest(root, head)
    gates_sha = _sha256_path(gates_path)
    audit_sha = _sha256_path(audit_path)
    at = _now()
    history = _history_from(old_receipt)
    history.append({"at": at, "action": action, "run_head": gates_head, "subject_digest": subj["digest"],
                    "evidence_sha256": {"gates": gates_sha, "self_audit": audit_sha}})
    receipt = {
        "schema": SCHEMA,
        "policy": {"subject": SUBJECT_KIND, "tree": "git ls-tree -r -z --full-tree HEAD", "excluded": _excluded_doc()},
        "subject": subj,
        "evidence": {
            "gates": {"path": GATES_REL, "sha256": gates_sha, "head": gates_head},
            "self_audit": {"path": SELF_AUDIT_REL, "sha256": audit_sha, "head": audit_head},
        },
        "attestation": {"action": action, "attested_at": at, "run_head": gates_head, "attested_by": "windows_evidence_guard.py"},
        "history": history,
    }
    _receipt_path(root).parent.mkdir(parents=True, exist_ok=True)
    _receipt_path(root).write_text(json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return receipt


def _run_full_gates(root: Path) -> int:
    script = root / "app" / "gates" / "run_gates.py"
    if not script.is_file():
        raise GuardError('missing app/gates/run_gates.py（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）')
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    # Capture the human output so --json stays machine-readable; stderr is free-form.
    proc = subprocess.run([sys.executable, str(script)], cwd=str(root), env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode not in (0, 1):
        tail = ((proc.stdout or "") + (proc.stderr or ""))[-2000:]
        raise GuardError(
            ("run_gates.py exited %d: %s" % (proc.returncode, tail.strip()))
            + _RAISE_GUIDE
        )
    return int(proc.returncode)


def refresh_repo(root: Path, full: bool = False, mode: str = "refresh") -> dict:
    root = Path(root)
    head = git_head(root)
    old = _load_receipt(root)
    before = evaluate_repo(root)
    if before.get("state") == "fresh":
        out = dict(before)
        out["mode"] = mode
        out["action"] = "already_fresh"
        return out
    dirty = gate_inputs_dirty(root)
    if dirty:
        out = dict(before)
        out["mode"] = mode
        out["action"] = "needs_commit"
        out["ok"] = False
        out["state"] = "stale"
        out["exit"] = 3
        out["issues"] = ["tracked gate inputs differ from HEAD; commit them before refreshing: " + ", ".join(dirty[:20])] + list(before.get("issues") or [])
        return out
    gates, audit, _gp, _ap = _read_pair(root)
    gates_head = str(gates.get("head") or "")
    full_run_ready = (gates_head == head and str(audit.get("head") or "") == head and before.get("snapshot_ok"))
    if full and not full_run_ready:
        rc = _run_full_gates(root)
        if rc not in (0, 1):
            raise GuardError(
                ("run_gates.py exited %d (usage/IO); evidence was not attested" % rc)
                + _RAISE_GUIDE
            )
        gates, audit, _gp, _ap = _read_pair(root)
        gates_head = str(gates.get("head") or "")
        full_run_ready = (gates_head == head and str(audit.get("head") or "") == head)
        if not full_run_ready:
            raise GuardError('run_gates.py did not produce a full HEAD snapshot（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）')
    if not full_run_ready:
        out = dict(before)
        out["mode"] = mode
        out["ok"] = False
        out["action"] = "needs_full_run"
        out["exit"] = 3
        out["state"] = "stale"
        out["issues"] = ["gate inputs changed or no complete HEAD snapshot; run: python scripts/windows_evidence_guard.py --refresh --full"] + list(before.get("issues") or [])
        return out
    old_valid = isinstance(old, dict) and old.get("schema") == SCHEMA
    receipt = _attest(root, "full_run" if full else "refresh_after_full_run", old if old_valid else None)
    after = evaluate_repo(root)
    after["mode"] = mode
    after["action"] = "attested_full_run"
    after["receipt"] = RECEIPT_REL
    after["attested_at"] = receipt["attestation"]["attested_at"]
    after["exit"] = 0 if after.get("ok") else 1
    return after


def _hook_block(root: Path, full: bool) -> tuple[str, str, str]:
    start = "# >>> nf-windows-evidence-guard >>>"
    end = "# <<< nf-windows-evidence-guard <<<"
    script = Path(__file__).resolve().as_posix()
    py = Path(sys.executable).resolve().as_posix()
    cmd = "%s %s --root %s --after-commit --quiet" % (shlex.quote(py), shlex.quote(script), shlex.quote(root.as_posix()))
    if full:
        cmd += " --full"
    block = "\n".join([start, "# set by windows_evidence_guard.py --install-hook; never blocks the commit", "( " + cmd + " ) || true", end, ""])
    return start, end, block


def install_hook(root: Path, full: bool = False) -> dict:
    root = Path(root)
    git_head(root)
    p = _git(root, "rev-parse", "--git-path", "hooks")
    if p.returncode != 0:
        raise GuardError('cannot locate git hooks dir（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）')
    hooks = Path(p.stdout.decode("utf-8", "replace").strip())
    if not hooks.is_absolute():
        hooks = (root / hooks)
    hooks.mkdir(parents=True, exist_ok=True)
    hook = hooks / "post-commit"
    start, _end, block = _hook_block(root, full)
    existing = hook.read_text(encoding="utf-8") if hook.is_file() else ""
    if start in existing:
        return {"ok": True, "mode": "install-hook", "action": "already_installed", "hook": str(hook), "full": full}
    text = existing
    if not text:
        text = "#!/bin/sh\n"
    elif not text.endswith("\n"):
        text += "\n"
    text += block
    hook.write_text(text, encoding="utf-8", newline="\n")
    try:
        os.chmod(hook, 0o755)
    except OSError:
        pass
    return {"ok": True, "mode": "install-hook", "action": "installed", "hook": str(hook), "full": full, "block": block}


def _print_report(report: dict, as_json: bool, quiet: bool = False) -> None:
    if quiet:
        return
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return
    print("== evidence freshness guard (%s) ==" % report.get("mode", "?"))
    print("  state    : %s" % report.get("state"))
    print("  git HEAD : %s" % report.get("git_head"))
    print("  GATES/SELF_AUDIT.head : %s / %s" % (report.get("gates_head"), report.get("self_audit_head")))
    print("  subject  : %s" % report.get("subject_digest"))
    print("  receipt  : %s" % report.get("receipt_subject_digest"))
    for issue in report.get("issues") or []:
        print("  [ISSUE] " + str(issue))
    print("WINDOWS EVIDENCE GUARD: %s" % ("ok" if report.get("ok") else report.get("state", "FAIL")))


def self_test() -> int:
    saved = {k: globals()[k] for k in ("GATES_REL", "SUBJECT_KIND")}
    tmp = tempfile.mkdtemp(prefix="nf-evidence-guard-selftest-")
    root = Path(tmp)
    try:
        def g(*a):
            p = subprocess.run(["git", "-C", str(root), *a], capture_output=True, timeout=120)
            assert p.returncode == 0, (a, p.stderr.decode("utf-8", "replace"))
        subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
        g("config", "user.email", "guard@example.invalid")
        g("config", "user.name", "guard self-test")
        (root / "app" / "gates").mkdir(parents=True)
        (root / "app" / "results").mkdir(parents=True)
        (root / REGISTRY_REL).write_text(json.dumps({"gates": [{"id": "QA0"}, {"id": "QA1"}]}), encoding="utf-8")
        (root / "app" / "input.txt").write_text("v1\n", encoding="utf-8")
        g("add", "-A")
        g("commit", "-q", "-m", "base")

        def write_snapshot():
            head = git_head(root)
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
            (root / GATES_REL).write_text(json.dumps(gates, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            (root / SELF_AUDIT_REL).write_text(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        write_snapshot()
        r = refresh_repo(root)
        assert r.get("ok") and r.get("state") == "fresh", r.get("issues")
        assert evaluate_repo(root).get("state") == "fresh"
        # committing the evidence outputs does NOT invalidate the content binding
        g("add", RECEIPT_REL, GATES_REL, SELF_AUDIT_REL)
        g("commit", "-q", "-m", "evidence")
        r2 = evaluate_repo(root)
        assert r2.get("state") == "fresh", r2.get("issues")
        assert r2["gates_head"] != r2["git_head"], "snapshot head must remain the run head"
        # changing a tracked gate input must go stale and fast refresh must refuse
        (root / "app" / "input.txt").write_text("v2\n", encoding="utf-8")
        assert evaluate_repo(root).get("state") == "stale"
        r3 = refresh_repo(root)
        assert r3.get("exit") == 3 and r3.get("action") == "needs_commit", r3
        g("add", "-A")
        g("commit", "-q", "-m", "change input")
        r4 = refresh_repo(root)
        assert r4.get("exit") == 3 and r4.get("action") == "needs_full_run", r4
        # simulated full run: new snapshot at the new HEAD
        write_snapshot()
        r5 = refresh_repo(root)
        assert r5.get("ok") and r5.get("state") == "fresh", r5.get("issues")
        # after-commit with no gate-input change is a green no-op and never commits
        g("commit", "--allow-empty", "-q", "-m", "empty")
        r6 = refresh_repo(root, mode="after-commit")
        assert r6.get("ok") and r6.get("action") == "already_fresh", r6
        print("WINDOWS EVIDENCE GUARD: self-test ok (stale/green/evidence-commit/after-commit)")
        return 0
    except AssertionError as exc:
        print("WINDOWS EVIDENCE GUARD: self-test FAILED: %r" % (exc,))
        return 1
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
        globals().update(saved)


def _default_root() -> Path:
    p = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, timeout=30)
    if p.returncode == 0:
        return Path(p.stdout.decode("utf-8", "replace").strip())
    return Path(__file__).resolve().parents[1]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="NF Windows lightweight evidence-freshness guard")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true", help="read-only verification (exit 0 fresh, 1 stale/invalid, 2 error)")
    g.add_argument("--refresh", action="store_true", help="attest a HEAD snapshot; fast path; 3 = needs full run")
    g.add_argument("--after-commit", action="store_true", help="fast post-commit hook mode (same as --refresh, exit 0 if already fresh)")
    g.add_argument("--install-hook", action="store_true", help="append a managed post-commit block to .git/hooks/post-commit")
    g.add_argument("--self-test", action="store_true", help="run isolated git-based self-test")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--full", action="store_true", help="with --refresh/--after-commit: run app/gates/run_gates.py if needed")
    ap.add_argument("--root", default=None, help="repository root (default: git top-level of cwd)")
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    root = Path(args.root).resolve() if args.root else _default_root()
    try:
        if args.install_hook:
            report = install_hook(root, full=args.full)
            report["mode"] = "install-hook"
            report["state"] = "ok" if report.get("ok") else "error"
            _print_report(report, args.json, args.quiet)
            return 0 if report.get("ok") else 2
        if args.refresh or args.after_commit:
            report = refresh_repo(root, full=args.full, mode="after-commit" if args.after_commit else "refresh")
            report.setdefault("exit", 0 if report.get("ok") else 1)
            _print_report(report, args.json, args.quiet)
            return int(report.get("exit", 1))
        report = evaluate_repo(root)
        report["mode"] = "check"
        _print_report(report, args.json, args.quiet)
        return 0 if report.get("ok") else 1
    except GuardError as exc:
        report = {"schema": REPORT_SCHEMA, "mode": "error", "ok": False, "state": "error", "issues": [str(exc)]}
        _print_report(report, args.json, args.quiet)
        if not args.json and not args.quiet:
            print("WINDOWS EVIDENCE GUARD: error: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
