#!/usr/bin/env python3
"""G-04: Windows C# coverage evaluator (Cobertura XML).

Two scopes are measured separately (never mixed into one rate):

* ``coreclient`` — xunit/coverlet.collector output from
  ``dotnet test app/tests/windows_csharp_coverage/NFStudio.WindowsCoverage.Tests.csproj
  --collect "XPlat Code Coverage"``. Scope = NFStudio.CoreClient.
* ``appcore`` — dotnet-coverage 18.12.0 attached to the existing console test runner
  ``dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release``.
  Scope = NFStudio.App.Core.dll only (the console runner itself is not measured).

The evaluator compares the measured line rate with the recorded baseline
(ratchet: never below the declared threshold, never below a previously recorded
measurement). A scope may also declare ``min_branch_rate_percent``; the measured
branch rate is then ratcheted the same way.

Usage:
  python scripts/windows_csharp_coverage.py --check --results-dir <dir> [--summary-json <file>]
  python scripts/windows_csharp_coverage.py --check --scope appcore --cobertura <coverage.cobertura.xml>
  python scripts/windows_csharp_coverage.py --check --scope {coreclient,appcore} ...
  python scripts/windows_csharp_coverage.py --self-test
  python scripts/windows_csharp_coverage.py --cobertura <xml>            # print only

The default scope is ``coreclient`` (the original 2026-12-23 measurement).

Fail-closed: missing XML / malformed XML / zero coverable lines / missing baseline /
rate below threshold all return non-zero. It never invents a number.
"""
from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parents[1] / "desktop" / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))
from core import atomic_write  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_CSHARP_COVERAGE_BASELINE-2026-12-23.json"
APP_CORE_BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_APPCORE_COVERAGE_BASELINE-2026-12-26.json"
BASELINES = {"coreclient": BASELINE, "appcore": APP_CORE_BASELINE}
DEFAULT_SCOPE = "coreclient"
SCHEMA = "nf-windows-csharp-coverage-baseline/1"


def parse_cobertura(path: Path) -> dict:
    """Return the root counters plus per-class line rates. Raises on malformed XML."""
    tree = ET.parse(path)
    root = tree.getroot()
    if root.tag != "coverage":
        raise ValueError('root element is not <coverage>（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）')
    def num(name: str, cast=float):
        raw = root.get(name)
        if raw is None:
            raise ValueError(f'missing coverage attribute: {name}（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）')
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


def ratchet_floor(baseline: dict, threshold_key: str, measured_key: str) -> float | None:
    """Declared floor raised by the recorded measurement (None when no floor is declared)."""
    threshold = baseline.get(threshold_key)
    if not isinstance(threshold, (int, float)):
        return None
    measured = baseline.get("measured") or {}
    prev = measured.get(measured_key) if isinstance(measured, dict) else None
    floor = float(threshold)
    if isinstance(prev, (int, float)):
        floor = max(floor, float(prev))  # ratchet: once measured, never go below it
    return floor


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
    floor = ratchet_floor(baseline, "min_line_rate_percent", "line_rate_percent") or 0.0
    cur = float(current.get("line_rate_percent", 0.0))
    if cur < floor:
        issues.append(f"line-rate {cur:.2f}% < floor {floor:.2f}%")
    branch_threshold = baseline.get("min_branch_rate_percent")
    if branch_threshold is not None:
        if not isinstance(branch_threshold, (int, float)):
            issues.append("baseline min_branch_rate_percent missing/not numeric")
        elif not current.get("branches_valid"):
            issues.append("branches_valid == 0: branch floor cannot be verified")
        else:
            bfloor = ratchet_floor(baseline, "min_branch_rate_percent", "branch_rate_percent") or 0.0
            bcur = float(current.get("branch_rate_percent", 0.0))
            if bcur < bfloor:
                issues.append(f"branch-rate {bcur:.2f}% < floor {bfloor:.2f}%")
    return issues


def check(args) -> int:
    scope = getattr(args, "scope", None) or DEFAULT_SCOPE
    baseline_path = BASELINES[scope]
    if not baseline_path.is_file():
        print("CSHARP COVERAGE: baseline missing: " + str(baseline_path))
        return 2
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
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
    line_floor = ratchet_floor(baseline, "min_line_rate_percent", "line_rate_percent")
    branch_floor = ratchet_floor(baseline, "min_branch_rate_percent", "branch_rate_percent")
    summary = {
        "schema": "nf-windows-csharp-coverage-summary/1",
        "scope": scope,
        "line_rate_percent": cur["line_rate_percent"],
        "lines_covered": cur["lines_covered"],
        "lines_valid": cur["lines_valid"],
        "branch_rate_percent": cur["branch_rate_percent"],
        "branches_covered": cur["branches_covered"],
        "branches_valid": cur["branches_valid"],
        "threshold_percent": baseline.get("min_line_rate_percent"),
        "effective_line_floor_percent": line_floor,
        "branch_threshold_percent": baseline.get("min_branch_rate_percent"),
        "effective_branch_floor_percent": branch_floor,
        "ok": not issues,
        "issues": issues,
        "cobertura": str(xml),
    }
    if args.summary_json:
        out = Path(args.summary_json)
        out.parent.mkdir(parents=True, exist_ok=True)
        atomic_write.write_text(out, json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if issues:
        print("CSHARP COVERAGE: FAIL")
        return 1
    message = f"CSHARP COVERAGE: ok (scope {scope}; line {cur['line_rate_percent']:.2f}% >= {line_floor:.2f}%"
    if branch_floor is not None:
        message += f"; branch {cur['branch_rate_percent']:.2f}% >= {branch_floor:.2f}%"
    print(message + ")")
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
    # Optional branch floor (used by the NFStudio.App.Core baseline).
    branch_floor = {**base, "min_branch_rate_percent": 70.0}
    rated = {"line_rate_percent": 25.0, "lines_valid": 68,
             "branch_rate_percent": 70.0, "branches_valid": 100}
    assert evaluate(rated, branch_floor) == [], "branch rate at the floor passes"
    assert any("branch-rate" in i for i in evaluate({**rated, "branch_rate_percent": 69.99}, branch_floor)), \
        "branch rate below the floor must fail"
    assert any("branches_valid" in i for i in evaluate({**rated, "branches_valid": 0}, branch_floor)), \
        "zero branches must fail when a branch floor is declared"
    assert evaluate(ok, base) == [], "a baseline without a branch floor keeps the old line-only contract"
    ratcheted_branch = {**branch_floor, "measured": {"branch_rate_percent": 72.0}}
    assert any("branch-rate" in i for i in evaluate({**rated, "branch_rate_percent": 71.0}, ratcheted_branch)), \
        "dropping below a recorded branch measurement must fail"
    print("CSHARP COVERAGE: self-test ok (threshold / ratchet / zero-lines / schema / branch floor)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Windows C# coverage evaluator (G-04)")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--scope", choices=sorted(BASELINES), default=DEFAULT_SCOPE,
                    help="coverage scope whose baseline is evaluated (default: coreclient)")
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
