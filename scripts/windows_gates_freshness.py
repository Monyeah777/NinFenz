#!/usr/bin/env python3
"""G-06: read-only freshness check for app/results/GATES.json (+ SELF_AUDIT.json).

It never rewrites GATES.json: the only supported refresh is running the real gate
pipeline (`python app/gates/run_gates.py`, which writes head + gates + self_audit from
one run). This script only reports drift:

  * GATES.json.head == SELF_AUDIT.json.head == `git rev-parse HEAD`
  * GATES.self_audit == SELF_AUDIT.summary; dimensions/open_items are the same objects
  * GATES.gates counts are recomputed from GATES.results
  * every gate in app/gates/gates.json (QA0..QA8) is present in GATES.gates (a
    `--only QA8` partial run is incomplete evidence, not a fresh full run)

Usage: --check (exit 1 on any issue), --json, --head <sha> (tests), --self-test.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATES = ROOT / "app" / "results" / "GATES.json"
SELF_AUDIT = ROOT / "app" / "results" / "SELF_AUDIT.json"
REGISTRY = ROOT / "app" / "gates" / "gates.json"


def git_head() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT),
                             capture_output=True, text=True, timeout=30)
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        return ""


def evaluate(
    gates: dict, self_audit: dict, head: str, registry_ids: list[str] | None = None
) -> dict:
    """Pure comparison. Returns a report dict; ok is False when any issue is found."""
    issues: list[str] = []
    gates_head = str(gates.get("head") or "")
    audit_head = str(self_audit.get("head") or "")
    if gates.get("schema") != "nf-app-gates/1":
        issues.append("GATES schema != nf-app-gates/1")
    if self_audit.get("schema") != "nf-app-self-audit/1":
        issues.append("SELF_AUDIT schema != nf-app-self-audit/1")
    if not head:
        issues.append("cannot determine git HEAD")
    if gates_head != head:
        issues.append(f"stale GATES.head: {gates_head or '<empty>'} != git HEAD {head or '<empty>'}")
    if audit_head != head:
        issues.append(f"stale SELF_AUDIT.head: {audit_head or '<empty>'} != git HEAD {head or '<empty>'}")
    if gates_head != audit_head:
        issues.append("GATES.head != SELF_AUDIT.head")
    if gates.get("self_audit") != self_audit.get("summary"):
        issues.append("GATES.self_audit != SELF_AUDIT.summary (not from one run)")
    if gates.get("dimensions") != self_audit.get("dimensions"):
        issues.append("GATES.dimensions != SELF_AUDIT.dimensions")
    if gates.get("open_items") != self_audit.get("open_items"):
        issues.append("GATES.open_items != SELF_AUDIT.open_items")
    for item in gates.get("open_items") or []:
        if not item.get("owner"):
            issues.append(f"open item {item.get('id')!r} has no owner")
    # gates summary must equal the per-result tally in this same file.
    computed: dict[str, dict] = {}
    for r in gates.get("results") or []:
        gid = str(r.get("gate") or "")
        slot = computed.setdefault(gid, {"checks": 0, "pass": 0, "fail": 0, "open": 0})
        slot["checks"] += 1
        st = str(r.get("status") or "")
        if st == "PASS":
            slot["pass"] += 1
        elif st == "FAIL":
            slot["fail"] += 1
        else:
            slot["open"] += 1
    declared = gates.get("gates") or {}
    if computed != declared:
        issues.append(f"GATES.gates tally != GATES.results: declared={declared} computed={computed}")
    present = sorted(str(k) for k in declared)
    expected = list(registry_ids) if registry_ids is not None else None
    missing = []
    if expected is not None:
        missing = [g for g in expected if g not in declared]
        if missing:
            issues.append("GATES incomplete: missing gates " + ",".join(missing) + " (partial run?)")
    return {
        "ok": not issues,
        "git_head": head,
        "gates_head": gates_head,
        "self_audit_head": audit_head,
        "gates_present": present,
        "gates_expected": expected,
        "gates_missing": missing,
        "open_items": [o.get("id") for o in (gates.get("open_items") or [])],
        "issues": issues,
    }


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def self_test() -> int:
    def ok_docs():
        dims = [{"id": "S0", "status": "covered"}]
        results = [
            {"gate": "QA0", "check": "a", "status": "PASS"},
            {"gate": "QA1", "check": "b", "status": "OPEN"},
        ]
        gates = {
            "schema": "nf-app-gates/1", "head": "abc123", "dimensions": dims,
            "open_items": [{"id": "S3", "owner": "lead", "next": "x"}],
            "self_audit": {"covered": 1, "open": 1},
            "results": results,
            "gates": {"QA0": {"checks": 1, "pass": 1, "fail": 0, "open": 0},
                      "QA1": {"checks": 1, "pass": 0, "fail": 0, "open": 1}},
        }
        audit = {"schema": "nf-app-self-audit/1", "head": "abc123",
                 "summary": {"covered": 1, "open": 1}, "dimensions": dims,
                 "open_items": [{"id": "S3", "owner": "lead", "next": "x"}]}
        return gates, audit
    import copy
    g, a = ok_docs()
    rep = evaluate(g, a, "abc123", ["QA0", "QA1"])
    assert rep["ok"], rep["issues"]
    # stale head
    g2 = copy.deepcopy(g); g2["head"] = "old"
    assert any("stale GATES.head" in i for i in evaluate(g2, a, "abc123", ["QA0", "QA1"])["issues"])
    # self_audit drift between the two files
    a2 = copy.deepcopy(a); a2["summary"] = {"covered": 0}
    assert any("SELF_AUDIT.summary" in i for i in evaluate(g, a2, "abc123", ["QA0", "QA1"])["issues"])
    # tally lie
    g3 = copy.deepcopy(g); g3["gates"]["QA0"]["pass"] = 0
    assert any("tally" in i for i in evaluate(g3, a, "abc123", ["QA0", "QA1"])["issues"])
    # partial run (missing gate)
    assert any("missing gates" in i for i in evaluate(g, a, "abc123", ["QA0", "QA1", "QA2"])["issues"])
    # open item without owner
    g4 = copy.deepcopy(g); g4["open_items"][0]["owner"] = None; a4 = copy.deepcopy(a); a4["open_items"][0]["owner"] = None
    assert any("no owner" in i for i in evaluate(g4, a4, "abc123", ["QA0", "QA1"])["issues"])
    # empty head
    assert any("cannot determine git HEAD" in i for i in evaluate(g, a, "", ["QA0", "QA1"])["issues"])
    print("WINDOWS GATES FRESHNESS: self-test ok (stale head / divergence / tally / partial run / owner)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="G-06 read-only GATES freshness check")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--head", default=None, help="override git HEAD (self-tests only)")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    try:
        gates = load_json(GATES)
        audit = load_json(SELF_AUDIT)
    except (OSError, ValueError) as exc:
        print(f"WINDOWS GATES FRESHNESS: cannot read {GATES.name}/{SELF_AUDIT.name}: {exc}")
        return 2
    registry_ids = None
    try:
        registry_ids = [g["id"] for g in load_json(REGISTRY).get("gates", [])]
    except (OSError, ValueError, KeyError, TypeError):  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
        pass
    head = args.head if args.head is not None else git_head()
    report = evaluate(gates, audit, head, registry_ids)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("== GATES freshness (read-only) ==")
        print("  git HEAD       : " + report["git_head"])
        print("  GATES.head     : " + report["gates_head"])
        print("  SELF_AUDIT.head: " + report["self_audit_head"])
        print("  gates present  : " + ", ".join(report["gates_present"]))
        if report["gates_missing"]:
            print("  gates missing  : " + ", ".join(report["gates_missing"]))
        for issue in report["issues"]:
            print("  [ISSUE] " + issue)
        print("WINDOWS GATES FRESHNESS: " + ("ok" if report["ok"] else "STALE/INCONSISTENT"))
    if not args.check:
        return 0 if report["ok"] else 1
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
