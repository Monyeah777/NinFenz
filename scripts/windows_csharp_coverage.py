#!/usr/bin/env python3
"""G-04: Windows C# line-coverage evaluator (coverlet.collector Cobertura XML).

Why: the Windows C# suite had no coverage number or threshold. This script reads the
coverage.cobertura.xml produced by `dotnet test --collect:"XPlat Code Coverage"` and
compares the measured line rate with the recorded baseline (ratchet: never below
the threshold, never below a previously recorded measurement).

Usage:
  python scripts/windows_csharp_coverage.py --check --results-dir <dir> [--summary-json <file>]
  python scripts/windows_csharp_coverage.py --check --cobertura <coverage.cobertura.xml>
  python scripts/windows_csharp_coverage.py --self-test
  python scripts/windows_csharp_coverage.py --cobertura <xml>            # print only

Fail-closed: missing XML / malformed XML / zero coverable lines / missing baseline /
rate below threshold all return non-zero. It never invents a number.
"""
from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_CSHARP_COVERAGE_BASELINE-2026-12-23.json"
SCHEMA = "nf-windows-csharp-coverage-baseline/1"


def parse_cobertura(path: Path) -> dict:
    """Return the root counters plus per-class line rates. Raises on malformed XML."""
    tree = ET.parse(path)
    root = tree.getroot()
    if root.tag != "coverage":
        raise ValueError("root element is not <coverage>")
    def num(name: str, cast=float):
        raw = root.get(name)
        if raw is None:
            raise ValueError(f"missing coverage attribute: {name}")
        return cast(raw)
    line_rate = num("line-rate")
    lines_valid = num("lines-valid", int)
    lines_covered = num("lines-covered", int)
    branch_rate = num("branch-rate")
    branches_valid = num("branches-valid", int)
    branches_covered = num("branches-covered", int)
    classes = []
    for cls in root.iter("class"):
        classes.append({
            "name": cls.get("name") or "",
            "filename": (cls.get("filename") or "").replace("\\", "/"),
            "line_rate": float(cls.get("line-rate") or 0.0),
            "lines": [
                {"number": int(ln.get("number")), "hits": int(ln.get("hits") or 0)}
                for ln in cls.findall("./lines/line")
            ],
        })
    return {
        "line_rate": line_rate,
        "line_rate_percent": round(line_rate * 100.0, 2),
        "lines_valid": lines_valid,
        "lines_covered": lines_covered,
        "branch_rate": branch_rate,
        "branch_rate_percent": round(branch_rate * 100.0, 2),
        "branches_valid": branches_valid,
        "branches_covered": branches_covered,
        "classes": classes,
        "source": str(path),
    }


def find_newest(results_dir: Path) -> Path | None:
    hits = sorted(results_dir.rglob("coverage.cobertura.xml"), key=lambda p: p.stat().st_mtime)
    return hits[-1] if hits else None


def evaluate(current: dict, baseline: dict) -> list[str]:
    """Pure comparison used by --check and --self-test."""
    issues: list[str] = []
    if baseline.get("schema") != SCHEMA:
        issues.append(f"baseline schema mismatch: {baseline.get('schema')!r}")
    if not current.get("lines_valid"):
        issues.append("lines_valid == 0: nothing was instrumented (do not treat as coverage)")
        return issues
    threshold = baseline.get("min_line_rate_percent")
    if not isinstance(threshold, (int, float)):
        issues.append("baseline min_line_rate_percent missing/not numeric")
        return issues
    measured = baseline.get("measured") or {}
    prev = measured.get("line_rate_percent") if isinstance(measured, dict) else None
    floor = float(threshold)
    if isinstance(prev, (int, float)):
        floor = max(floor, float(prev))  # ratchet: once measured, never go below it
    cur = float(current.get("line_rate_percent", 0.0))
    if cur < floor:
        issues.append(f"line-rate {cur:.2f}% < floor {floor:.2f}%")
    return issues


def check(args) -> int:
    if not BASELINE.is_file():
        print("CSHARP COVERAGE: baseline missing: " + str(BASELINE))
        return 2
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    xml: Path | None = None
    if args.cobertura:
        xml = Path(args.cobertura)
    elif args.results_dir:
        xml = find_newest(Path(args.results_dir))
    if xml is None or not xml.is_file():
        print("CSHARP COVERAGE: FAIL - coverage.cobertura.xml not found")
        return 2
    try:
        cur = parse_cobertura(xml)
    except (ET.ParseError, ValueError, OSError) as exc:
        print(f"CSHARP COVERAGE: FAIL - cannot parse {xml}: {exc}")
        return 2
    issues = evaluate(cur, baseline)
    summary = {
        "schema": "nf-windows-csharp-coverage-summary/1",
        "line_rate_percent": cur["line_rate_percent"],
        "lines_covered": cur["lines_covered"],
        "lines_valid": cur["lines_valid"],
        "branch_rate_percent": cur["branch_rate_percent"],
        "branches_covered": cur["branches_covered"],
        "branches_valid": cur["branches_valid"],
        "threshold_percent": baseline.get("min_line_rate_percent"),
        "ok": not issues,
        "issues": issues,
        "cobertura": str(xml),
    }
    if args.summary_json:
        out = Path(args.summary_json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if issues:
        print("CSHARP COVERAGE: FAIL")
        return 1
    print(f"CSHARP COVERAGE: ok (line {cur['line_rate_percent']:.2f}% >= {baseline.get('min_line_rate_percent')}%)")
    return 0


def self_test() -> int:
    base = {"schema": SCHEMA, "min_line_rate_percent": 20.0, "measured": {"line_rate_percent": None}}
    ok = {"line_rate_percent": 25.0, "lines_valid": 68}
    low = {"line_rate_percent": 19.99, "lines_valid": 68}
    empty = {"line_rate_percent": 100.0, "lines_valid": 0}
    assert evaluate(ok, base) == [], "above threshold must pass"
    assert evaluate({"line_rate_percent": 20.0, "lines_valid": 68}, base) == [], "equal to threshold passes"
    assert any("line-rate" in i for i in evaluate(low, base)), "below threshold must fail"
    assert any("lines_valid" in i for i in evaluate(empty, base)), "zero instrumented lines must fail"
    ratcheted = {**base, "measured": {"line_rate_percent": 30.0}}
    assert any("line-rate" in i for i in evaluate(ok, ratcheted)), "dropping below a recorded measurement must fail"
    assert evaluate({"line_rate_percent": 30.0, "lines_valid": 68}, ratcheted) == [], "holding a recorded measurement passes"
    assert any("schema" in i for i in evaluate(ok, {**base, "schema": "bad"}))
    assert any("min_line_rate_percent" in i for i in evaluate(ok, {"schema": SCHEMA}))
    print("CSHARP COVERAGE: self-test ok (threshold / ratchet / zero-lines / schema)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Windows C# coverage evaluator (G-04)")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--cobertura", default=None)
    ap.add_argument("--results-dir", default=None)
    ap.add_argument("--summary-json", default=None)
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    if args.check:
        return check(args)
    if args.cobertura:
        print(json.dumps(parse_cobertura(Path(args.cobertura)), ensure_ascii=False, indent=2))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
