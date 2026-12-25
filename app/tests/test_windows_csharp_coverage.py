"""G-04: Windows C# coverage evaluator + baseline shape (no fake green)."""

from __future__ import annotations

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "windows_csharp_coverage.py"
BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_CSHARP_COVERAGE_BASELINE-2026-12-23.json"
CSPROJ = ROOT / "app" / "tests" / "windows_csharp_coverage" / "NFStudio.WindowsCoverage.Tests.csproj"
EVIDENCE = ROOT / "results" / "app" / "WINDOWS_IADE_CSHARP_COVERAGE_MEASURED-2026-12-23"
COBERTURA = EVIDENCE / "coverage.cobertura.xml"
APPCORE_BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_APPCORE_COVERAGE_BASELINE-2026-12-26.json"
APPCORE_EVIDENCE = ROOT / "results" / "app" / "WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-26-R2"
APPCORE_COBERTURA = APPCORE_EVIDENCE / "coverage.cobertura.xml"


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(ROOT),
                          capture_output=True, text=True)


def _xml(line_rate: str, covered: int, valid: int, *, branch_rate: str = "0",
         branches_covered: int = 0, branches_valid: int = 0) -> str:
    return (f'<coverage line-rate="{line_rate}" branch-rate="{branch_rate}" version="1.9" '
            f'lines-covered="{covered}" lines-valid="{valid}" '
            f'branches-covered="{branches_covered}" branches-valid="{branches_valid}">'
            f'<sources><source>D:\\</source></sources><packages><package name="NFStudio.App.Core" '
            f'line-rate="{line_rate}" branch-rate="{branch_rate}" complexity="1">'
            f'<classes></classes></package></packages></coverage>')


def test_csharp_coverage_self_test() -> None:
    r = _run("--self-test")
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    assert "self-test ok" in r.stdout


def test_coverage_project_uses_coverlet_and_links_existing_tests() -> None:
    assert CSPROJ.is_file(), "coverage project missing"
    text = CSPROJ.read_text(encoding="utf-8")
    assert "coverlet.collector" in text
    assert "CoreResponseTests.cs" in text, "must link the existing xunit test source, not duplicate it"


def test_coverage_baseline_is_well_formed() -> None:
    doc = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert doc["schema"] == "nf-windows-csharp-coverage-baseline/1"
    assert isinstance(doc["min_line_rate_percent"], (int, float))
    assert 0 <= doc["min_line_rate_percent"] <= 100
    assert "measured" in doc


def test_zero_hit_cobertura_is_rejected(tmp_path: Path) -> None:
    xml = tmp_path / "coverage.cobertura.xml"
    xml.write_text(_xml("0", 0, 68), encoding="utf-8")
    r = _run("--check", "--cobertura", str(xml))
    assert r.returncode == 1, (r.stdout or "") + (r.stderr or "")
    assert "line-rate" in r.stdout
    assert "FAIL" in r.stdout


def test_above_floor_cobertura_passes(tmp_path: Path) -> None:
    xml = tmp_path / "coverage.cobertura.xml"
    xml.write_text(_xml("0.30", 20, 68), encoding="utf-8")
    r = _run("--check", "--cobertura", str(xml))
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    assert "CSHARP COVERAGE: ok" in r.stdout


def test_missing_cobertura_fails_closed(tmp_path: Path) -> None:
    r = _run("--check", "--cobertura", str(tmp_path / "nope.xml"))
    assert r.returncode != 0
    assert "not found" in r.stdout or "cannot parse" in r.stdout


def test_measured_baseline_matches_real_cobertura_evidence() -> None:
    """The measured.* block must be backed by an actual coverlet XML, not a guessed number."""
    doc = json.loads(BASELINE.read_text(encoding="utf-8"))
    m = doc["measured"]
    assert m["status"] == "measured"
    for key in ("line_rate_percent", "lines_covered", "lines_valid", "branch_rate_percent"):
        assert isinstance(m[key], (int, float)), key
    assert m["lines_valid"] > 0 and 0 <= m["lines_covered"] <= m["lines_valid"]
    assert abs(m["line_rate_percent"] - m["lines_covered"] / m["lines_valid"] * 100) <= 0.05
    assert abs(m["branch_rate_percent"] - m["branches_covered"] / m["branches_valid"] * 100) <= 0.05
    assert m["line_rate_percent"] >= doc["min_line_rate_percent"]

    assert COBERTURA.is_file(), "measured cobertura evidence missing"
    root = ET.parse(COBERTURA).getroot()
    assert int(root.get("lines-valid")) == m["lines_valid"]
    assert int(root.get("lines-covered")) == m["lines_covered"]
    assert int(root.get("branches-valid")) == m["branches_valid"]
    assert int(root.get("branches-covered")) == m["branches_covered"]
    assert round(float(root.get("line-rate")) * 100, 2) == m["line_rate_percent"]
    assert round(float(root.get("branch-rate")) * 100, 2) == m["branch_rate_percent"]
    assert float(root.get("line-rate")) > 0, "a 0-hit XML is not a measurement"
    assert [c.get("name") for c in root.iter("class")]

    result = _run("--check", "--cobertura", str(COBERTURA))
    assert result.returncode == 0, (result.stdout or "") + (result.stderr or "")
    summary = json.loads((EVIDENCE / "summary.json").read_text(encoding="utf-8"))
    assert summary["ok"] is True
    assert summary["lines_valid"] == m["lines_valid"]
    assert summary["lines_covered"] == m["lines_covered"]


def test_appcore_baseline_is_measured_and_floor_is_not_loosened() -> None:
    doc = json.loads(APPCORE_BASELINE.read_text(encoding="utf-8"))
    assert doc["schema"] == "nf-windows-csharp-coverage-baseline/1"
    assert doc["scope"]["id"] == "appcore"
    assert "NFStudio.App.Core.Tests.csproj" in doc["scope"]["project"]
    assert doc["min_line_rate_percent"] >= 60, "the App.Core line floor must not be loosened"
    assert isinstance(doc["min_branch_rate_percent"], (int, float))
    assert 0 < doc["min_branch_rate_percent"] <= 100
    m = doc["measured"]
    assert m["status"] == "measured"
    for key in ("line_rate_percent", "lines_covered", "lines_valid",
                "branch_rate_percent", "branches_covered", "branches_valid"):
        assert isinstance(m[key], (int, float)), key
    assert m["lines_valid"] > 0 and 0 < m["lines_covered"] <= m["lines_valid"]
    assert m["branches_valid"] > 0 and 0 < m["branches_covered"] <= m["branches_valid"]
    assert abs(m["line_rate_percent"] - m["lines_covered"] / m["lines_valid"] * 100) <= 0.05
    assert abs(m["branch_rate_percent"] - m["branches_covered"] / m["branches_valid"] * 100) <= 0.05
    assert m["line_rate_percent"] >= doc["min_line_rate_percent"]
    assert m["branch_rate_percent"] >= doc["min_branch_rate_percent"]
    targets = doc["targets"]
    assert targets["line_rate_percent"] == 60
    assert targets["branch_rate_percent"] == 70
    # Met flags must follow the measurement: the acceptance target is not inflated by the
    # measured-value ratchet floor (2026-12-26: line met, branch 59.70% < 70% not met).
    assert targets["line_target_met"] == (m["line_rate_percent"] >= targets["line_rate_percent"])
    assert targets["branch_target_met"] == (m["branch_rate_percent"] >= targets["branch_rate_percent"])
    assert targets["goal_met"] == (m["line_rate_percent"] >= targets["goal_percent"]
                                   and m["branch_rate_percent"] >= targets["goal_percent"])


def test_appcore_measured_baseline_matches_real_cobertura_evidence() -> None:
    """The App.Core numbers must come from the real dotnet-coverage Cobertura XML."""
    doc = json.loads(APPCORE_BASELINE.read_text(encoding="utf-8"))
    m = doc["measured"]
    assert APPCORE_COBERTURA.is_file(), "App.Core coverage evidence missing"
    root = ET.parse(APPCORE_COBERTURA).getroot()
    assert int(root.get("lines-valid")) == m["lines_valid"]
    assert int(root.get("lines-covered")) == m["lines_covered"]
    assert int(root.get("branches-valid")) == m["branches_valid"]
    assert int(root.get("branches-covered")) == m["branches_covered"]
    assert round(float(root.get("line-rate")) * 100, 2) == m["line_rate_percent"]
    assert round(float(root.get("branch-rate")) * 100, 2) == m["branch_rate_percent"]
    assert float(root.get("branch-rate")) > 0, "a 0-hit branch XML is not a measurement"
    assert [p.get("name") for p in root.iter("package")] == ["NFStudio.App.Core"]
    classes = list(root.iter("class"))
    assert len(classes) == m["per_file_summary"]["classes"] > 100
    assert len({c.get("filename") for c in classes}) == m["per_file_summary"]["files"]
    assert any(int(ln.get("hits") or 0) > 0 for c in classes for ln in c.findall("./lines/line")), \
        "the XML must contain real hit data"
    result = _run("--check", "--scope", "appcore", "--cobertura", str(APPCORE_COBERTURA))
    assert result.returncode == 0, (result.stdout or "") + (result.stderr or "")
    assert "CSHARP COVERAGE: ok" in result.stdout
    summary = json.loads((APPCORE_EVIDENCE / "summary.json").read_text(encoding="utf-8"))
    assert summary["ok"] is True
    assert summary["scope"] == "appcore"
    assert summary["lines_valid"] == m["lines_valid"]
    assert summary["lines_covered"] == m["lines_covered"]
    assert summary["branches_valid"] == m["branches_valid"]
    assert summary["branches_covered"] == m["branches_covered"]
    assert summary["effective_line_floor_percent"] == max(doc["min_line_rate_percent"], m["line_rate_percent"])
    assert summary["effective_branch_floor_percent"] == max(doc["min_branch_rate_percent"], m["branch_rate_percent"])


def test_appcore_branch_regression_fails_even_when_line_passes(tmp_path: Path) -> None:
    xml = tmp_path / "coverage.cobertura.xml"
    # 90% line is above the measured 76.69% floor, but 50% branch is below the
    # recorded 59.70% branch floor: the evaluator must not go green.
    xml.write_text(_xml("0.90", 90, 100, branch_rate="0.50", branches_covered=50, branches_valid=100),
                   encoding="utf-8")
    r = _run("--check", "--scope", "appcore", "--cobertura", str(xml))
    assert r.returncode == 1, (r.stdout or "") + (r.stderr or "")
    assert "branch-rate" in r.stdout
    assert "FAIL" in r.stdout


def test_appcore_zero_branch_data_is_rejected(tmp_path: Path) -> None:
    xml = tmp_path / "coverage.cobertura.xml"
    xml.write_text(_xml("0.90", 90, 100), encoding="utf-8")
    r = _run("--check", "--scope", "appcore", "--cobertura", str(xml))
    assert r.returncode == 1, (r.stdout or "") + (r.stderr or "")
    assert "branches_valid == 0" in r.stdout


def test_workflow_runs_appcore_console_coverage_with_pinned_tool() -> None:
    workflow = (ROOT / ".github" / "workflows" / "coverage.yml").read_text(encoding="utf-8")
    doc = yaml.safe_load(workflow)
    job = doc["jobs"]["windows-appcore-coverage"]
    runs = "\n".join(str(step.get("run") or "") for step in job["steps"])
    assert "dotnet-coverage" in runs and "18.12.0" in runs, "collector version must be pinned"
    assert "NFStudio.App.Core.Tests.csproj" in runs
    assert "NFStudio.App.Core.dll" in runs, "must instrument the real App.Core assembly"
    assert "--scope appcore" in runs
    assert "windows_csharp_coverage.py" in runs
    assert any("upload-artifact" in str(step.get("uses") or "") for step in job["steps"]), \
        "App.Core coverage evidence must be uploaded"
