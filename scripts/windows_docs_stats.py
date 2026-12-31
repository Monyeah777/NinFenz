#!/usr/bin/env python3
"""G-07: Windows doc numbers generated from code / baseline (single source).

Collects page/nav/button/test counts from the repository and checks app/windows/README.md
against them and against results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json.

Usage:
  python scripts/windows_docs_stats.py               # print stats JSON
  python scripts/windows_docs_stats.py --check       # exit 1 on README/baseline drift
  python scripts/windows_docs_stats.py --write       # write results snapshot
  python scripts/windows_docs_stats.py --self-test   # prove drift is caught
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parents[1] / "desktop" / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))
from core import atomic_write  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SF_APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
PAGES_DIR = SF_APP / "Pages"
README = ROOT / "app" / "windows" / "README.md"
BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json"
WD_TESTS = ROOT / "app" / "windows" / "tests"
APP_TESTS = ROOT / "app" / "tests"
SNAPSHOT = ROOT / "results" / "app" / "WINDOWS_IADE_DOCS_STATS-2026-12-23.json"
SCHEMA = "nf-windows-docs-stats/1"


def _not_build(p: Path) -> bool:
    return not any(part in ("bin", "obj") for part in p.parts)


def _head() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True).strip()
    except Exception:
        return ""


def collect() -> dict:
    xaml = [p for p in SF_APP.rglob("*.xaml") if _not_build(p)]
    page_xaml = sorted(PAGES_DIR.glob("*.xaml"))
    mw = (SF_APP / "MainWindow.xaml").read_text(encoding="utf-8", errors="ignore")
    mw_cs = (SF_APP / "MainWindow.xaml.cs").read_text(encoding="utf-8", errors="ignore")
    page_text = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in page_xaml)
    csprojs = [p for p in WD_TESTS.rglob("*.csproj") if _not_build(p)]
    smoke = [p for p in csprojs if "Smoke" in p.stem and "<OutputType>Exe</OutputType>" in p.read_text(encoding="utf-8", errors="ignore")]
    return {
        "pages": len(page_xaml),
        "xaml_files": len(xaml),
        "nav_targets": len(set(re.findall(r"typeof\(([A-Za-z0-9_]+Page)\)", mw_cs))),
        "main_window_buttons": len(re.findall(r"<Button\b", mw)),
        "page_buttons": len(re.findall(r"<Button\b", page_text)),
        "page_x_uid": len(re.findall(r"x:Uid=", page_text)),
        "test_projects": len(csprojs),
        "smoke_projects": len(smoke),
        "executable_test_projects": sum(1 for p in csprojs if "<OutputType>Exe</OutputType>" in p.read_text(encoding="utf-8", errors="ignore")),
        "windows_static_test_files": sorted(p.name for p in APP_TESTS.glob("test_windows_*.py")),
        "app_test_files": len(list(APP_TESTS.glob("test_*.py"))),
    }


def evaluate(stats: dict, readme: str, baseline: dict | None) -> list[str]:
    """Pure drift check (used by --check and --self-test)."""
    issues: list[str] = []
    page_claims = [int(x) for x in re.findall(r"(\d+)\s*页", readme)]
    if not page_claims:
        issues.append("README has no 'N 页' claim")
    for n in page_claims:
        if n != stats["pages"]:
            issues.append(f"README page claim {n} != code pages {stats['pages']}")
    m = re.search(r"(\d+)\s*个测试项目", readme)
    if not m:
        issues.append("README has no 'N 个测试项目' claim")
    elif int(m.group(1)) != stats["test_projects"]:
        issues.append(f"README test project claim {m.group(1)} != code {stats['test_projects']}")
    m = re.search(r"(\d+)\s*个可执行冒烟", readme)
    if not m:
        issues.append("README has no 'N 个可执行冒烟' claim")
    elif int(m.group(1)) != stats["smoke_projects"]:
        issues.append(f"README smoke project claim {m.group(1)} != code {stats['smoke_projects']}")
    if "WorkbenchSmoke" in readme:
        issues.append("README still mentions the removed standalone WorkbenchSmoke command")
    if baseline is not None:
        ui = (baseline.get("metrics") or {}).get("ui") or {}
        for key in ("pages", "main_window_buttons", "page_buttons"):
            if key in ui and ui[key] != stats[key]:
                issues.append(f"baseline ui.{key}={ui[key]} != code {stats[key]}")
    return issues


def advisories(stats: dict, readme: str) -> list[str]:
    """Non-blocking notes: README static-gate command should list every test_windows_*.py."""
    missing = [name for name in stats["windows_static_test_files"] if name not in readme]
    return ([f"README static-gate command omits: {', '.join(missing)} (advisory)"] if missing else [])


def self_test() -> int:
    stats = {"pages": 82, "test_projects": 8, "smoke_projects": 6, "main_window_buttons": 77, "page_buttons": 685,
             "windows_static_test_files": ["test_windows_a.py"]}
    readme = "MainWindow + 82 页；8 个测试项目（6 个可执行冒烟）；NFStudio.UiSmoke"
    base = {"metrics": {"ui": {"pages": 82, "main_window_buttons": 77, "page_buttons": 685}}}
    assert evaluate(stats, readme, base) == [], evaluate(stats, readme, base)
    assert any("page claim" in i for i in evaluate({**stats, "pages": 83}, readme, None)), "stale page count must fail"
    assert any("test project claim" in i for i in evaluate({**stats, "test_projects": 9}, readme, None)), "stale test count must fail"
    assert any("smoke project claim" in i for i in evaluate({**stats, "smoke_projects": 7}, readme, None)), "stale smoke count must fail"
    assert any("WorkbenchSmoke" in i for i in evaluate(stats, readme + " WorkbenchSmoke", None)), "legacy name must fail"
    bad_base = {"metrics": {"ui": {"pages": 83, "main_window_buttons": 77, "page_buttons": 685}}}
    assert any("baseline ui.pages" in i for i in evaluate(stats, readme, bad_base)), "baseline drift must fail"
    assert advisories(stats, readme), "missing gate file listing should be advisory"
    print("WINDOWS DOCS STATS: self-test ok (page/test/smoke drift, legacy name, baseline)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="G-07 Windows docs numbers from code/baseline")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    stats = collect()
    baseline = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.is_file() else None
    readme = README.read_text(encoding="utf-8") if README.is_file() else ""
    issues = evaluate(stats, readme, baseline)
    notes = advisories(stats, readme)
    if args.write:
        doc = {"schema": SCHEMA, "generated_at": datetime.now(timezone.utc).isoformat(),
               "head": _head(), "stats": stats, "issues": issues, "advisories": notes}
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        atomic_write.write_text(SNAPSHOT, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        print("wrote " + str(SNAPSHOT))
    if args.check:
        print(json.dumps({"stats": stats, "issues": issues, "advisories": notes}, ensure_ascii=False, indent=2))
        if issues:
            print("WINDOWS DOCS STATS: FAIL")
            return 1
        print("WINDOWS DOCS STATS: ok (README numbers == code; baseline ui.* matches)")
        return 0
    print(json.dumps({"stats": stats, "issues": issues, "advisories": notes}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
