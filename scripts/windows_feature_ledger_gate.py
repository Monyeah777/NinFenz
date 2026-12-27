#!/usr/bin/env python3
"""T-01: feature ledger <-> evidence consistency gate (read-only, replayable).

Checks the 82-page Windows feature ledger against its companion evidence JSON:
  * 82 unique page ids exactly match the page files on disk; 8 declared columns intact
  * every page's requirement is page-specific and names a success and a failure path
  * status=done => >=1 happy + >=1 error executable assertion whose anchor really exists
    in the cited test file; page wiring anchor exists in the page source; no gaps allowed
  * status=partial => explicit gap text; static-only evidence cannot be marked done
  * ledger.test must point at an existing file and, for done, at a cited behavior test

Usage: --check [--json] | --self-test
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "results" / "app" / "WINDOWS_IADE_AUDIT-2026-12-21"
LEDGER = AUDIT / "WINDOWS_IADE_FEATURE_LEDGER-2026-12-24.json"
EVIDENCE = AUDIT / "WINDOWS_IADE_FEATURE_LEDGER_EVIDENCE-2026-12-27.json"
PAGES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages"
LEDGER_SCHEMA = "nf-windows-feature-ledger/1"
EVIDENCE_SCHEMA = "nf-windows-feature-ledger-evidence/1"
COLUMNS = ["id", "title", "requirement", "status", "owner", "evidence", "test", "notes"]
BEHAVIOR_LEVELS = {"viewmodel-domain", "service-pure", "service-core"}
EVIDENCE_NAME = EVIDENCE.name


def _load() -> tuple[dict, dict]:
    return (json.loads(LEDGER.read_text(encoding="utf-8")),
            json.loads(EVIDENCE.read_text(encoding="utf-8")))


def _pages_text(title: str) -> str:
    parts = sorted(PAGES.glob(title + "*.cs"))
    return "\n".join(p.read_text(encoding="utf-8") for p in parts)


def validate(ledger: dict, evidence: dict, root: Path = ROOT) -> list[str]:
    issues: list[str] = []
    if ledger.get("schema") != LEDGER_SCHEMA:
        issues.append("ledger schema mismatch")
    if evidence.get("schema") != EVIDENCE_SCHEMA:
        issues.append("evidence schema mismatch")
    if ledger.get("columns") != COLUMNS:
        issues.append("ledger columns must be exactly the 8 declared columns")
    entries = ledger.get("entries") or []
    ev_entries = evidence.get("entries") or []
    if len(entries) != 82:
        issues.append(f"ledger must have 82 entries, got {len(entries)}")
    if len(ev_entries) != 82:
        issues.append(f"evidence must have 82 entries, got {len(ev_entries)}")
    ids = [e.get("id") for e in entries]
    if len(set(ids)) != len(ids):
        issues.append("ledger ids not unique")
    ev_by_id = {e.get("id"): e for e in ev_entries}
    if len(ev_by_id) != len(ev_entries):
        issues.append("evidence ids not unique")
    present_pages = {p.stem for p in PAGES.glob("*.xaml")}
    page_ids = {"WIN-" + p for p in present_pages}
    if set(ids) != page_ids:
        issues.append("ledger ids do not exactly match the 82 page files on disk")
    if set(ev_by_id) != set(ids):
        issues.append("ledger/evidence id sets differ")

    requirements: dict[str, str] = {}
    for e in entries:
        eid = str(e.get("id") or "<missing>")
        title = str(e.get("title") or "")
        status = e.get("status")
        if status not in ("done", "partial"):
            issues.append(f"{eid}: invalid status {status!r}")
            continue
        for col in COLUMNS:
            if col not in e:
                issues.append(f"{eid}: missing column {col}")
        req = str(e.get("requirement") or "")
        if title not in req or "成功" not in req or "失败" not in req:
            issues.append(f"{eid}: requirement must be page-specific and name success+failed paths")
        if req in ("页面对应的 Windows 功能可打开且有服务行为锚点/可见反馈锚点", ""):
            issues.append(f"{eid}: requirement is the old generic copy")
        if req in requirements:
            issues.append(f"{eid}: requirement duplicates {requirements[req]}")
        requirements[req] = eid
        ev_path = root / str(e.get("evidence") or "")
        if not ev_path.is_file():
            issues.append(f"{eid}: evidence path missing: {e.get('evidence')}")
        elif ev_path.name != title + ".xaml.cs":
            issues.append(f"{eid}: evidence file does not match page title {title}")
        test_ref = str(e.get("test") or "")
        if not (root / test_ref).is_file():
            issues.append(f"{eid}: test path missing: {test_ref}")
        if EVIDENCE_NAME not in str(e.get("notes") or ""):
            issues.append(f"{eid}: notes must cite {EVIDENCE_NAME}")
        if not str(e.get("owner") or "").strip():
            issues.append(f"{eid}: owner missing")
        ev = ev_by_id.get(eid) or {}
        if ev.get("status") != status:
            issues.append(f"{eid}: ledger/evidence status mismatch")
        happy = ev.get("happy") or []
        err = ev.get("error") or []
        gaps = ev.get("gaps") or []
        behavior_tests: set[str] = set()
        for kind, behaviors in (("happy", happy), ("error", err)):
            for b in behaviors:
                bpath = str((b or {}).get("test") or "")
                anchor = str((b or {}).get("anchor") or "")
                level = str((b or {}).get("level") or "")
                if not anchor:
                    issues.append(f"{eid}: {kind} behavior has empty anchor")
                    continue
                if bpath not in str(test_ref) and bpath not in requirements.get(req, ""):
                    pass
                if not (root / bpath).is_file():
                    issues.append(f"{eid}: {kind} test file missing: {bpath}")
                    continue
                behavior_tests.add(bpath)
                if anchor not in (root / bpath).read_text(encoding="utf-8"):
                    issues.append(f"{eid}: {kind} anchor not found in {bpath}: {anchor!r}")
                if level not in BEHAVIOR_LEVELS:
                    issues.append(f"{eid}: {kind} behavior level not executable: {level!r}")
        if status == "done":
            if not happy or not err:
                issues.append(f"{eid}: done requires at least one happy and one error assertion")
            if not gaps:
                pass
            else:
                issues.append(f"{eid}: done must not carry gaps")
            if ev.get("layer") not in BEHAVIOR_LEVELS:
                issues.append(f"{eid}: done layer must be executable behavior, got {ev.get('layer')!r}")
            if test_ref not in behavior_tests:
                issues.append(f"{eid}: ledger.test must be one of the cited behavior test files")
            wiring = ev.get("wiring") or {}
            anchors = wiring.get("anchors") or []
            if not anchors:
                issues.append(f"{eid}: done requires page wiring anchors")
            page_txt = _pages_text(title)
            for w in anchors:
                if not str(w).strip() or str(w) not in page_txt:
                    issues.append(f"{eid}: wiring anchor not found in page source: {w!r}")
            static_gate = str(wiring.get("static_gate") or "")
            if not static_gate or not (root / static_gate).is_file():
                issues.append(f"{eid}: static gate missing")
            notes = str(e.get("notes") or "")
            if "happy=" not in notes or "error=" not in notes:
                issues.append(f"{eid}: done notes must name happy and error anchors")
            # requirement must be traceable to this evidence's anchors
            for kind, behaviors in (("happy", happy), ("error", err)):
                if behaviors and str(behaviors[0].get("anchor")) not in req:
                    issues.append(f"{eid}: requirement does not cite the {kind} anchor")
        else:
            if not gaps:
                issues.append(f"{eid}: partial requires an explicit gap")
    counts = evidence.get("counts") or {}
    if counts.get("total") != len(entries) or counts.get("done") != sum(1 for e in entries if e.get("status") == "done"):
        issues.append("evidence counts out of sync")
    summary = ledger.get("summary") or {}
    if summary.get("total") != len(entries) or summary.get("done") != sum(1 for e in entries if e.get("status") == "done"):
        issues.append("ledger summary out of sync")
    if not any(e.get("status") == "done" for e in entries):
        issues.append("no page is done; gate would be vacuous")
    # Evidence strength must be declared explicitly: this ledger is Core behavior + static wiring, not WinUI/UIA.
    strength = ledger.get("evidence_strength")
    if not isinstance(strength, dict) or not str(strength.get("summary") or "").strip():
        issues.append("ledger missing evidence_strength summary")
    elif (strength.get("uia") is not False or strength.get("winui_click_e2e") is not False
          or strength.get("real_window_smoke") is not False):
        issues.append("ledger evidence_strength must state uia/winui_click_e2e/real_window_smoke=false")
    if evidence.get("evidence_strength") != strength:
        issues.append("evidence.evidence_strength must equal ledger.evidence_strength")
    return issues


def self_test() -> tuple[bool, list[str]]:
    ledger, evidence = _load()
    problems: list[str] = []
    base = validate(ledger, evidence)
    if base:
        return False, ["baseline invalid: " + base[0]] + base[:5]
    done_ev = next(e for e in evidence["entries"] if e["status"] == "done")
    done_id = done_ev["id"]
    # each mutation must be caught
    m1 = copy.deepcopy(evidence); next(e for e in m1["entries"] if e["id"] == done_id)["error"] = []
    if not validate(ledger, m1): problems.append("mutant missing error anchors passed")
    m2 = copy.deepcopy(evidence); next(e for e in m2["entries"] if e["id"] == done_id)["error"][0]["anchor"] = "__no_such_anchor__"
    if not validate(ledger, m2): problems.append("mutant bogus anchor passed")
    m3 = copy.deepcopy(ledger); next(e for e in m3["entries"] if e["id"] == done_id)["requirement"] = "页面对应的 Windows 功能可打开且有服务行为锚点/可见反馈锚点"
    if not validate(m3, evidence): problems.append("mutant generic requirement passed")
    m4 = copy.deepcopy(ledger); next(e for e in m4["entries"] if e["id"] == done_id)["status"] = "partial"
    if not validate(m4, evidence): problems.append("mutant ledger/evidence status mismatch passed")
    m5 = copy.deepcopy(evidence); m5["entries"] = [e for e in m5["entries"] if e["id"] != done_id]
    if not validate(ledger, m5): problems.append("mutant missing evidence row passed")
    m6 = copy.deepcopy(evidence); next(e for e in m6["entries"] if e["id"] == done_id)["layer"] = "static-only"
    if not validate(ledger, m6): problems.append("mutant static-only done passed")
    m7 = copy.deepcopy(evidence); next(e for e in m7["entries"] if e["id"] == done_id)["wiring"]["anchors"] = ["__no_such_wiring__"]
    if not validate(ledger, m7): problems.append("mutant missing wiring passed")
    m8 = copy.deepcopy(evidence); m8l = copy.deepcopy(ledger)
    p = next(e for e in m8["entries"] if e["id"] == done_id); p["status"] = "partial"; p["gaps"] = []
    next(e for e in m8l["entries"] if e["id"] == done_id)["status"] = "partial"
    if not validate(m8l, m8): problems.append("mutant partial without gap passed")
    m9l = copy.deepcopy(ledger); m9l.pop("evidence_strength", None)
    if not validate(m9l, evidence): problems.append("mutant missing evidence_strength passed")
    m10l = copy.deepcopy(ledger); m10l["evidence_strength"]["uia"] = True
    if not validate(m10l, evidence): problems.append("mutant uia=true without UIA evidence passed")
    return (not problems), problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        ok, problems = self_test()
        if args.json:
            print(json.dumps({"selftest": ok, "problems": problems}, ensure_ascii=False))
        else:
            print("self-test ok" if ok else "self-test FAIL: " + "; ".join(problems))
        return 0 if ok else 1
    if not args.check:
        ap.error("use --check or --self-test")
    ledger, evidence = _load()
    issues = validate(ledger, evidence)
    report = {"ok": not issues, "issues": issues,
              "counts": {"total": len(ledger.get("entries") or []),
                          "done": sum(1 for e in (ledger.get("entries") or []) if e.get("status") == "done"),
                          "partial": sum(1 for e in (ledger.get("entries") or []) if e.get("status") == "partial")}}
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(("ok" if report["ok"] else "FAIL") + f" total={report['counts']['total']} done={report['counts']['done']} partial={report['counts']['partial']}")
        for i in issues:
            print("- " + i)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
