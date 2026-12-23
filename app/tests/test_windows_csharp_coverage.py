"""G-04: Windows C# coverage evaluator + baseline shape (no fake green)."""

from __future__ import annotations

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "windows_csharp_coverage.py"
BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_CSHARP_COVERAGE_BASELINE-2026-12-23.json"
CSPROJ = ROOT / "app" / "tests" / "windows_csharp_coverage" / "NFStudio.WindowsCoverage.Tests.csproj"
EVIDENCE = ROOT / "results" / "app" / "WINDOWS_IADE_CSHARP_COVERAGE_MEASURED-2026-12-23"
COBERTURA = EVIDENCE / "coverage.cobertura.xml"


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(ROOT),
                          capture_output=True, text=True)


def _xml(line_rate: str, covered: int, valid: int) -> str:
    return (f'<coverage line-rate="{line_rate}" branch-rate="0" version="1.9" '
            f'lines-covered="{covered}" lines-valid="{valid}" branches-covered="0" branches-valid="0">'
            f'<sources><source>D:\\</source></sources><packages><package name="NFStudio.CoreClient" '
            f'line-rate="{line_rate}" branch-rate="0" complexity="1"><classes></classes></package></packages></coverage>')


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
