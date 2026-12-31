#!/usr/bin/env python3
"""G-08: structured risk ledger gate (DEBT_LEDGER -> risk.json) with evidence ageing.

Checks results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json:
  * required fields on every item; id/severity/status valid and unique
  * status=open        => owner present
  * status=deferred    => owner + defer_reason + review_after present
  * status=fixed       => evidence present, every evidence path exists, and at least
                          one test path (contains "test") is cited
  * status=accepted    => accept_reason + deadline present
  * every SR id in findings-security-reliability.md and every Q id in DEBT_LEDGER is present
  * evidence_policy + per-item evidence_freshness (verified_at, reviewed_at, age_days,
    max_age_days, expires_at, state, reason, next) are present and internally consistent
  * a current item must carry reviewed_at; a stale item must not.  --strict-freshness
    requires every item to be current (or obsolete) at --as-of.

Freshness semantics (2026-12-27 policy):
  current   re-reviewed under this policy and within max_age_days
  stale     not re-reviewed in the current sweep; must not be read as current evidence
  expired   verified_at + max_age_days < --as-of (default: today); --check exits 1
  obsolete  superseded finding, kept for history

`--check` exits 0 when the ledger is structurally valid and has no expired item even if
some items are honestly marked stale (the default for all unreviewed items).  Use
`--strict-freshness` to make any stale item exit 1.  Reports always expose stale_ids,
expired_ids and by_state so a stale item is never reported as current.

Usage: --check [--json] [--as-of YYYY-MM-DD] [--strict-freshness], --summary, --self-test.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "results" / "app" / "WINDOWS_IADE_AUDIT-2026-12-21"
LEDGER = AUDIT / "risk.json"
DEBT = AUDIT / "DEBT_LEDGER-2026-12-21.md"
FINDINGS = AUDIT / "findings-security-reliability.md"
SCHEMA = "nf-windows-risk-ledger/1"
FRESHNESS_SCHEMA = "nf-windows-risk-evidence-policy/1"
SEVERITIES = ("S0", "S1", "S2", "S3")
STATUSES = ("fixed", "accepted", "open", "deferred")
FRESHNESS_STATES = ("current", "stale", "expired", "obsolete")
DEFAULT_MAX_AGE_DAYS = 90
REQUIRED = ("id", "severity", "found_at", "commit", "status", "owner", "evidence", "deadline", "accept_reason")


def _evidence_paths(item: dict) -> list[str]:
    out = []
    for ev in item.get("evidence") or []:
        if isinstance(ev, str):
            out.append(ev)
        elif isinstance(ev, dict) and ev.get("path"):
            out.append(str(ev["path"]))
    return out


def _parse_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:  # 静默理由：不可读/解析失败 → 返回空值（调用方按缺失如实呈现）
        return None


def _max_age(doc: dict) -> int:
    policy = doc.get("evidence_policy") if isinstance(doc.get("evidence_policy"), dict) else {}
    value = policy.get("max_age_days")
    return value if isinstance(value, int) and value > 0 else DEFAULT_MAX_AGE_DAYS


def effective_state(item: dict, as_of: date, max_age_days: int) -> tuple[str, int | None]:
    """Derive the state at a date; do not trust a stored `current` after TTL."""
    f = item.get("evidence_freshness") if isinstance(item.get("evidence_freshness"), dict) else {}
    stored = str(f.get("state") or "")
    verified = _parse_date(f.get("verified_at"))
    age = (as_of - verified).days if verified is not None else None
    if stored == "obsolete":
        return "obsolete", age
    if age is not None and age > max_age_days:
        return "expired", age
    if stored == "stale" or f.get("reviewed_at") is None:
        return "stale", age
    if stored == "current":
        return "current", age
    if stored == "expired":
        return "expired", age
    return stored or "stale", age


def validate(doc: dict, root: Path = ROOT, source_ids: dict | None = None, as_of: date | None = None) -> list[str]:
    """Pure structural validator.  Time-based expiry is reported by summarize()/main()."""
    issues: list[str] = []
    if doc.get("schema") != SCHEMA:
        issues.append(f"schema != {SCHEMA}")
    policy = doc.get("evidence_policy")
    max_age = _max_age(doc)
    policy_as_of = None
    if not isinstance(policy, dict):
        issues.append("evidence_policy missing")
    else:
        if policy.get("schema") != FRESHNESS_SCHEMA:
            issues.append(f"evidence_policy.schema != {FRESHNESS_SCHEMA}")
        policy_as_of = _parse_date(policy.get("as_of"))
        if policy_as_of is None:
            issues.append("evidence_policy.as_of missing/invalid")
        if not isinstance(policy.get("max_age_days"), int) or policy.get("max_age_days") <= 0:
            issues.append("evidence_policy.max_age_days must be a positive integer")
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
        elif status == "deferred":
            if not str(item.get("owner") or "").strip():
                issues.append(f"{iid}: deferred without owner")
            if not str(item.get("defer_reason") or "").strip():
                issues.append(f"{iid}: deferred without defer_reason")
            if _parse_date(item.get("review_after")) is None:
                issues.append(f"{iid}: deferred without valid review_after")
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
        # ---- evidence freshness metadata (required for every item) ----
        f = item.get("evidence_freshness")
        if not isinstance(f, dict):
            issues.append(f"{iid}: missing evidence_freshness")
            continue
        state = f.get("state")
        if state not in FRESHNESS_STATES:
            issues.append(f"{iid}: invalid evidence_freshness.state {state!r}")
        verified = _parse_date(f.get("verified_at"))
        if verified is None:
            issues.append(f"{iid}: evidence_freshness.verified_at invalid")
        reviewed_raw = f.get("reviewed_at")
        reviewed = None if reviewed_raw is None else _parse_date(reviewed_raw)
        if reviewed_raw is not None and reviewed is None:
            issues.append(f"{iid}: evidence_freshness.reviewed_at invalid")
        if state == "current" and reviewed is None:
            issues.append(f"{iid}: current without reviewed_at")
        if state == "stale" and reviewed is not None:
            issues.append(f"{iid}: stale must not carry reviewed_at")
        if not str(f.get("reason") or "").strip():
            issues.append(f"{iid}: evidence_freshness.reason missing")
        if not str(f.get("next") or "").strip():
            issues.append(f"{iid}: evidence_freshness.next missing")
        if f.get("max_age_days") != max_age:
            issues.append(f"{iid}: evidence_freshness.max_age_days {f.get('max_age_days')!r} != policy {max_age}")
        if verified is not None:
            expires = _parse_date(f.get("expires_at"))
            if expires != verified + timedelta(days=max_age):
                issues.append(f"{iid}: evidence_freshness.expires_at != verified_at + max_age_days")
            if policy_as_of is not None:
                if verified > policy_as_of:
                    issues.append(f"{iid}: evidence_freshness.verified_at is after policy.as_of")
                if f.get("age_days") != (policy_as_of - verified).days:
                    issues.append(f"{iid}: evidence_freshness.age_days != (policy.as_of - verified_at)")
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


def summarize(doc: dict, as_of: date | None = None) -> dict:
    as_of = as_of or date.today()
    max_age = _max_age(doc)
    by_status: dict[str, int] = {}
    by_severity: dict[str, int] = {}
    by_state: Counter = Counter()
    stale_ids, expired_ids, obsolete_ids = [], [], []
    verified_dates = []
    for item in doc.get("items") or []:
        iid = str(item.get("id") or "?")
        by_status[item.get("status", "?")] = by_status.get(item.get("status", "?"), 0) + 1
        by_severity[item.get("severity", "?")] = by_severity.get(item.get("severity", "?"), 0) + 1
        state, _age = effective_state(item, as_of, max_age)
        by_state[state] += 1
        if state == "stale":
            stale_ids.append(iid)
        elif state == "expired":
            expired_ids.append(iid)
        elif state == "obsolete":
            obsolete_ids.append(iid)
        f = item.get("evidence_freshness") if isinstance(item.get("evidence_freshness"), dict) else {}
        d = _parse_date(f.get("verified_at"))
        if d is not None:
            verified_dates.append((d, iid))
    oldest = min(verified_dates) if verified_dates else None
    policy = doc.get("evidence_policy") if isinstance(doc.get("evidence_policy"), dict) else {}
    return {
        "total": len(doc.get("items") or []), "by_status": by_status, "by_severity": by_severity,
        "freshness": {
            "as_of": as_of.isoformat(), "max_age_days": max_age,
            "by_state": {s: by_state.get(s, 0) for s in FRESHNESS_STATES},
            "stale_ids": stale_ids, "expired_ids": expired_ids, "obsolete_ids": obsolete_ids,
            "oldest_verified_at": oldest[0].isoformat() if oldest else None,
            "oldest_verified_id": oldest[1] if oldest else None,
            "policy_as_of": policy.get("as_of"),
            "policy_schema": policy.get("schema"),
        },
    }


def self_test() -> int:
    import copy
    test_path = "app/tests/test_windows_risk_ledger.py"
    assert (ROOT / test_path).exists() or (ROOT / "app/tests/test_windows_quality_ratchet.py").exists()
    test_path = "app/tests/test_windows_quality_ratchet.py"
    policy_as_of = date(2026, 12, 27)
    max_age = 90

    def fresh(state, verified, reviewed, age):
        v = date.fromisoformat(verified)
        return {"state": state, "verified_at": verified, "reviewed_at": reviewed,
                "age_days": age, "max_age_days": max_age,
                "expires_at": (v + timedelta(days=max_age)).isoformat(),
                "reason": "self-test fixture", "next": "self-test next"}

    good = {"schema": SCHEMA, "evidence_policy": {"schema": FRESHNESS_SCHEMA, "as_of": "2026-12-27", "max_age_days": max_age},
            "items": [
        {"id": "SR-99", "severity": "S2", "found_at": "2026-12-21", "commit": "abc", "status": "fixed",
         "owner": "lead", "evidence": [{"path": test_path, "check": "x"}], "deadline": None, "accept_reason": None,
         "evidence_freshness": fresh("current", "2026-12-27", "2026-12-27", 0)},
        {"id": "Q-99", "severity": "S2", "found_at": "2026-12-21", "commit": "abc", "status": "open",
         "owner": "lead", "evidence": [], "deadline": None, "accept_reason": None,
         "evidence_freshness": fresh("stale", "2026-12-23", None, 4)},
        {"id": "SR-98", "severity": "S3", "found_at": "2026-12-21", "commit": "abc", "status": "accepted",
         "owner": "lead", "evidence": [], "deadline": "2027-03-31", "accept_reason": "residual",
         "evidence_freshness": fresh("current", "2026-12-27", "2026-12-27", 0)},
    ]}
    assert validate(good) == [], validate(good)
    s = summarize(good, policy_as_of)["freshness"]
    assert s["by_state"]["current"] == 2 and s["by_state"]["stale"] == 1 and s["expired_ids"] == [], s
    s_future = summarize(good, date(2027, 4, 1))["freshness"]
    assert s_future["by_state"]["expired"] == 3, s_future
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
    bad = copy.deepcopy(good); del bad["items"][0]["evidence_freshness"]
    assert any("missing evidence_freshness" in i for i in validate(bad)), "freshness metadata required"
    bad = copy.deepcopy(good); bad["items"][0]["evidence_freshness"]["reviewed_at"] = None
    assert any("current without reviewed_at" in i for i in validate(bad)), "current needs review date"
    bad = copy.deepcopy(good); bad["items"][0]["evidence_freshness"]["expires_at"] = "2030-01-01"
    assert any("expires_at" in i for i in validate(bad)), "expires_at must derive from verified_at"
    bad = copy.deepcopy(good); bad["items"][0]["evidence_freshness"]["next"] = ""
    assert any("next missing" in i for i in validate(bad)), "every item needs a next step"
    deferred = copy.deepcopy(good["items"][2]); deferred.update({"id": "Q-98", "status": "deferred", "deadline": None,
        "accept_reason": None, "defer_reason": "later sweep", "review_after": "2027-03-31"})
    good_deferred = {"schema": SCHEMA, "evidence_policy": good["evidence_policy"], "items": [good["items"][0], deferred]}
    assert validate(good_deferred) == [], validate(good_deferred)
    assert summarize(good_deferred, policy_as_of)["by_status"].get("deferred") == 1
    bad = copy.deepcopy(good_deferred); del bad["items"][1]["defer_reason"]
    assert any("deferred without defer_reason" in i for i in validate(bad)), "deferred needs defer_reason"
    bad = copy.deepcopy(good_deferred); bad["items"][1]["review_after"] = None
    assert any("deferred without valid review_after" in i for i in validate(bad)), "deferred needs review_after"
    print("WINDOWS RISK LEDGER: self-test ok (fixed/no-evidence, open/no-owner, accepted/no-reason, deferred/reason+review_after, missing path, duplicate, completeness, freshness current/stale/expired, reason+next)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="G-08 structured risk ledger gate + evidence freshness")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--ledger", default=str(LEDGER))
    ap.add_argument("--as-of", default=None, help="evaluate expiry at YYYY-MM-DD (default: today)")
    ap.add_argument("--strict-freshness", action="store_true", help="exit 1 when any item is stale (not just expired)")
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    path = Path(args.ledger)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"WINDOWS RISK LEDGER: cannot read {path}: {exc}")
        return 2
    try:
        as_of = date.fromisoformat(args.as_of) if args.as_of else date.today()
    except ValueError:
        print(f"WINDOWS RISK LEDGER: invalid --as-of {args.as_of!r}")
        return 2
    issues = validate(doc, root=ROOT, source_ids=source_ids())
    summary = summarize(doc, as_of)
    fresh = summary["freshness"]
    freshness_issues = []
    for iid in fresh["expired_ids"]:
        freshness_issues.append(f"{iid}: evidence expired (as_of {fresh['as_of']}, max_age_days {fresh['max_age_days']})")
    if args.strict_freshness:
        for iid in fresh["stale_ids"]:
            freshness_issues.append(f"{iid}: evidence stale (not re-reviewed; strict freshness)")
    all_issues = issues + freshness_issues
    ok = not all_issues
    if args.json:
        print(json.dumps({"ok": ok, "issues": all_issues, "structural_issues": issues,
                          "freshness_issues": freshness_issues, "summary": summary,
                          "ledger": str(path), "as_of": as_of.isoformat(),
                          "strict_freshness": bool(args.strict_freshness),
                          "freshness_ok": not fresh["expired_ids"] and not fresh["stale_ids"],
                          "stale_ids": fresh["stale_ids"], "expired_ids": fresh["expired_ids"]},
                         ensure_ascii=False, indent=2))
    else:
        print("== Windows IADE risk ledger ==")
        print("  items: " + str(summary["total"]) + " | status: " + json.dumps(summary["by_status"], ensure_ascii=False) + " | severity: " + json.dumps(summary["by_severity"], ensure_ascii=False))
        print("  evidence freshness (as of " + fresh["as_of"] + "): " + json.dumps(fresh["by_state"], ensure_ascii=False) + " | stale=" + str(len(fresh["stale_ids"])) + " expired=" + str(len(fresh["expired_ids"])))
        for issue in all_issues:
            print("  [ISSUE] " + issue)
        print("WINDOWS RISK LEDGER: " + ("ok" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
