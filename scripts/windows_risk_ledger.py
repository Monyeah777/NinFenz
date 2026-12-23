#!/usr/bin/env python3
"""G-08: structured risk ledger gate (DEBT_LEDGER -> risk.json).

Checks results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json:
  * required fields on every item; id/severity/status valid and unique
  * status=open        => owner present
  * status=fixed       => evidence present, every evidence path exists, and at least
                          one test path (contains "test") is cited
  * status=accepted    => accept_reason + deadline present
  * every SR id in findings-security-reliability.md and every Q id in DEBT_LEDGER is present

Usage: --check (exit 1 on any violation), --json, --summary, --self-test.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "results" / "app" / "WINDOWS_IADE_AUDIT-2026-12-21"
LEDGER = AUDIT / "risk.json"
DEBT = AUDIT / "DEBT_LEDGER-2026-12-21.md"
FINDINGS = AUDIT / "findings-security-reliability.md"
SCHEMA = "nf-windows-risk-ledger/1"
SEVERITIES = ("S0", "S1", "S2", "S3")
STATUSES = ("fixed", "accepted", "open")
REQUIRED = ("id", "severity", "found_at", "commit", "status", "owner", "evidence", "deadline", "accept_reason")


def _evidence_paths(item: dict) -> list[str]:
    out = []
    for ev in item.get("evidence") or []:
        if isinstance(ev, str):
            out.append(ev)
        elif isinstance(ev, dict) and ev.get("path"):
            out.append(str(ev["path"]))
    return out


def validate(doc: dict, root: Path = ROOT, source_ids: dict | None = None) -> list[str]:
    """Pure validator. source_ids: {"SR": [...], "Q": [...]} optional completeness refs."""
    issues: list[str] = []
    if doc.get("schema") != SCHEMA:
        issues.append(f"schema != {SCHEMA}")
    items = doc.get("items")
    if not isinstance(items, list) or not items:
        return issues + ["items missing/empty"]
    seen: set[str] = set()
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            issues.append(f"items[{i}] not an object")
            continue
        iid = str(item.get("id") or f"items[{i}]")
        if not re.match(r"^(SR|Q)-\d{2}$", iid):
            issues.append(f"{iid}: id pattern invalid")
        if iid in seen:
            issues.append(f"{iid}: duplicate id")
        seen.add(iid)
        for key in REQUIRED:
            if key not in item:
                issues.append(f"{iid}: missing field {key}")
        if item.get("severity") not in SEVERITIES:
            issues.append(f"{iid}: invalid severity {item.get('severity')!r}")
        status = item.get("status")
        if status not in STATUSES:
            issues.append(f"{iid}: invalid status {status!r}")
            continue
        ev = item.get("evidence")
        if not isinstance(ev, list):
            issues.append(f"{iid}: evidence must be a list")
            ev = []
        paths = _evidence_paths(item)
        for p in paths:
            if not (root / p).exists():
                issues.append(f"{iid}: evidence path missing: {p}")
        if status == "open":
            if not str(item.get("owner") or "").strip():
                issues.append(f"{iid}: open without owner")
        elif status == "fixed":
            if not paths:
                issues.append(f"{iid}: fixed without evidence")
            if not any("test" in p.lower() for p in paths):
                issues.append(f"{iid}: fixed without a test-path evidence")
        elif status == "accepted":
            if not str(item.get("accept_reason") or "").strip():
                issues.append(f"{iid}: accepted without accept_reason")
            if not str(item.get("deadline") or "").strip():
                issues.append(f"{iid}: accepted without deadline")
    if source_ids:
        for kind, ids in source_ids.items():
            for wanted in ids:
                if wanted not in seen:
                    issues.append(f"missing source debt id: {wanted}")
    return issues


def source_ids() -> dict:
    out = {"SR": [], "Q": []}
    if FINDINGS.is_file():
        for line in FINDINGS.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\|\s*(SR-\d+)\s*\|", line)
            if m and m.group(1) not in out["SR"]:
                out["SR"].append(m.group(1))
    if DEBT.is_file():
        for line in DEBT.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\|\s*(Q-\d+)\s*\|", line)
            if m and m.group(1) not in out["Q"]:
                out["Q"].append(m.group(1))
    return out


def summarize(doc: dict) -> dict:
    by_status: dict[str, int] = {}
    by_severity: dict[str, int] = {}
    for item in doc.get("items") or []:
        by_status[item.get("status", "?")] = by_status.get(item.get("status", "?"), 0) + 1
        by_severity[item.get("severity", "?")] = by_severity.get(item.get("severity", "?"), 0) + 1
    return {"total": len(doc.get("items") or []), "by_status": by_status, "by_severity": by_severity}


def self_test() -> int:
    import copy
    test_path = "app/tests/test_windows_risk_ledger.py"
    assert (ROOT / test_path).exists() or (ROOT / "app/tests/test_windows_quality_ratchet.py").exists()
    test_path = "app/tests/test_windows_quality_ratchet.py"
    good = {"schema": SCHEMA, "items": [
        {"id": "SR-99", "severity": "S2", "found_at": "2026-12-21", "commit": "abc", "status": "fixed",
         "owner": "lead", "evidence": [{"path": test_path, "check": "x"}], "deadline": None, "accept_reason": None},
        {"id": "Q-99", "severity": "S2", "found_at": "2026-12-21", "commit": "abc", "status": "open",
         "owner": "lead", "evidence": [], "deadline": None, "accept_reason": None},
        {"id": "SR-98", "severity": "S3", "found_at": "2026-12-21", "commit": "abc", "status": "accepted",
         "owner": "lead", "evidence": [], "deadline": "2027-03-31", "accept_reason": "residual"}
    ]}
    assert validate(good) == [], validate(good)
    bad = copy.deepcopy(good); bad["items"][0]["evidence"] = []
    assert any("fixed without evidence" in i for i in validate(bad)), "fixed without evidence must be red"
    bad = copy.deepcopy(good); bad["items"][1]["owner"] = None
    assert any("open without owner" in i for i in validate(bad)), "open without owner must be red"
    bad = copy.deepcopy(good); bad["items"][2]["accept_reason"] = ""
    assert any("accept_reason" in i for i in validate(bad)), "accepted without accept_reason must be red"
    bad = copy.deepcopy(good); bad["items"][2]["deadline"] = None
    assert any("deadline" in i for i in validate(bad)), "accepted without deadline must be red"
    bad = copy.deepcopy(good); bad["items"][0]["evidence"] = [{"path": "no/such/test_file.py"}]
    assert any("evidence path missing" in i for i in validate(bad)), "missing evidence path must be red"
    bad = copy.deepcopy(good); bad["items"][0]["evidence"] = [{"path": "scripts/windows_risk_ledger.py"}]
    assert any("test-path" in i for i in validate(bad)), "fixed must cite a test path"
    bad = copy.deepcopy(good); bad["items"][1]["status"] = "wat"
    assert any("invalid status" in i for i in validate(bad))
    bad = copy.deepcopy(good); bad["items"].append(copy.deepcopy(good["items"][0]))
    assert any("duplicate id" in i for i in validate(bad))
    assert any("missing source debt id" in i for i in validate(good, source_ids={"Q": ["Q-01"]})), "source completeness enforced"
    print("WINDOWS RISK LEDGER: self-test ok (fixed/no-evidence, open/no-owner, accepted/no-reason, missing path, duplicate, completeness)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="G-08 structured risk ledger gate")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--ledger", default=str(LEDGER))
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    path = Path(args.ledger)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"WINDOWS RISK LEDGER: cannot read {path}: {exc}")
        return 2
    issues = validate(doc, root=ROOT, source_ids=source_ids())
    summary = summarize(doc)
    if args.json:
        print(json.dumps({"ok": not issues, "issues": issues, "summary": summary, "ledger": str(path)}, ensure_ascii=False, indent=2))
    else:
        print("== Windows IADE risk ledger ==")
        print("  items: " + str(summary["total"]) + " | status: " + json.dumps(summary["by_status"], ensure_ascii=False) + " | severity: " + json.dumps(summary["by_severity"], ensure_ascii=False))
        for issue in issues:
            print("  [ISSUE] " + issue)
        print("WINDOWS RISK LEDGER: " + ("ok" if not issues else "FAIL"))
    return 0 if not issues else 1


if __name__ == "__main__":
    sys.exit(main())
