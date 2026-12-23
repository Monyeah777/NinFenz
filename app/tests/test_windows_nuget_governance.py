"""G-05: NuGet lock file / vulnerability audit / CycloneDX SBOM contract (no fake green)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
AUDIT = SCRIPTS / "windows_nuget_audit.py"
SBOM = SCRIPTS / "windows_nuget_sbom.py"
WORKFLOW = ROOT / ".github" / "workflows" / "windows-nuget-governance.yml"
COVERAGE = ROOT / "app" / "tests" / "windows_csharp_coverage"
LOCK = COVERAGE / "packages.lock.json"
CSPROJ = COVERAGE / "NFStudio.WindowsCoverage.Tests.csproj"
AUDIT_SNAPSHOT = ROOT / "results" / "app" / "WINDOWS_IADE_NUGET_AUDIT-2026-12-23.json"
SBOM_SNAPSHOT = ROOT / "results" / "app" / "WINDOWS_IADE_NUGET_SBOM-2026-12-23.cdx.json"


def _run(script: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(script), *args], cwd=str(ROOT),
                          capture_output=True, text=True)


def test_nuget_audit_self_test() -> None:
    r = _run(AUDIT, "--self-test")
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    assert "self-test ok" in r.stdout


def test_nuget_sbom_self_test() -> None:
    r = _run(SBOM, "--self-test")
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    assert "self-test ok" in r.stdout


def test_audit_uses_dotnet_vulnerable_with_transitive_and_is_fail_closed() -> None:
    text = AUDIT.read_text(encoding="utf-8")
    assert '"--vulnerable"' in text and '"--include-transitive"' in text, (
        "the audit must run dotnet list package --vulnerable --include-transitive")
    assert "--format" in text and "json" in text.lower()
    # fail-closed signals parsed from output
    for marker in ("NU190", "warning", "warning/error", "no audit sources", "sources"):
        assert marker.lower() in text.lower(), marker
    # self-test proves NU1900 / no sources / garbage are rejected
    assert "NU1900 must be fail-closed" in text


def test_packages_lock_covers_all_direct_packages() -> None:
    assert LOCK.is_file(), "packages.lock.json missing"
    raw = LOCK.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r\n" not in raw, (
        "lock file must be LF/UTF-8 (app/tests is scanned by test_text_hygiene)")
    doc = json.loads(raw.decode("utf-8"))
    assert doc.get("version") == 1
    deps = doc["dependencies"]["net8.0"]
    for name, ver in (("coverlet.collector", "6.0.0"), ("Microsoft.NET.Test.Sdk", "17.11.1"),
                      ("xunit", "2.9.2"), ("xunit.runner.visualstudio", "2.8.2")):
        entry = deps[name]
        assert entry["type"] == "Direct" and entry["resolved"] == ver, (name, entry)
        assert entry.get("contentHash"), "locked package must carry a contentHash"
    # every resolved package pinned by version+hash, including transitive ones
    for name, entry in deps.items():
        assert entry.get("type") in ("Direct", "Transitive", "Project"), (name, entry)
        if entry.get("type") == "Project":
            continue
        assert entry.get("resolved") and entry.get("contentHash"), (name, entry)


def test_coverage_csproj_enables_lock_file() -> None:
    text = CSPROJ.read_text(encoding="utf-8")
    assert "<RestorePackagesWithLockFile>true</RestorePackagesWithLockFile>" in text


def test_governance_workflow_runs_audit_sbom_and_lock_mode() -> None:
    assert WORKFLOW.is_file(), "windows-nuget-governance.yml missing"
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    triggers = doc.get("on", doc.get(True))
    assert isinstance(triggers, dict)
    for name in ("push", "pull_request", "schedule", "workflow_dispatch"):
        assert name in triggers, f"missing trigger {name}"
    assert doc.get("permissions") == {"contents": "read"}, "must be least-privilege"
    jobs = doc.get("jobs") or {}
    assert jobs, "workflow has no jobs"
    runs: list[str] = []
    uses: list[str] = []
    for job in jobs.values():
        for step in job.get("steps") or []:
            if step.get("uses"):
                uses.append(str(step["uses"]))
            if step.get("run"):
                runs.append(str(step["run"]))
    joined = "\n".join(runs)
    assert "windows_nuget_audit.py" in joined
    assert "windows_nuget_sbom.py" in joined
    assert "--locked-mode" in joined
    assert "RestoreLockedMode" in (ROOT / ".github" / "workflows" / "coverage.yml").read_text(encoding="utf-8")
    assert any("upload-artifact" in u for u in uses), "audit/SBOM artifacts must be uploaded"
    pin = re.compile(r"^[^@/\s]+/[^@\s]+@[0-9a-f]{40}$")
    for u in uses:
        assert pin.match(u), f"action not pinned to a 40-char SHA: {u}"


def test_audit_snapshot_lists_four_surfaces_with_no_vulnerabilities() -> None:
    doc = json.loads(AUDIT_SNAPSHOT.read_text(encoding="utf-8"))
    assert doc["schema"] == "nf-windows-nuget-audit/1"
    assert doc["ok"] is True and doc["vulnerability_count"] == 0
    projects = doc["projects"]
    assert len(projects) == 4, [p["project"] for p in projects]
    names = {p["project"] for p in projects}
    assert "app/windows/src/NFStudio.App/NFStudio.App.csproj" in names
    assert "app/windows/src/NFStudio.App.Core/NFStudio.App.Core.csproj" in names
    assert "app/windows/tests/NFStudio.CoreClient.Tests/NFStudio.CoreClient.Tests.csproj" in names
    assert "app/tests/windows_csharp_coverage/NFStudio.WindowsCoverage.Tests.csproj" in names
    for p in projects:
        assert p["ok"] is True and p["issues"] == [] and p["vulnerabilities"] == [], p
        assert p["sources"], "audit snapshot must show which sources answered"


def test_sbom_snapshot_is_cyclonedx_with_purls_and_hashes() -> None:
    doc = json.loads(SBOM_SNAPSHOT.read_text(encoding="utf-8"))
    assert doc["bomFormat"] == "CycloneDX"
    assert doc["specVersion"] == "1.5"
    assert doc["version"] == 1
    assert doc["serialNumber"].startswith("urn:uuid:")
    comps = doc["components"]
    assert len(comps) >= 19, len(comps)
    refs = [c["bom-ref"] for c in comps]
    assert len(refs) == len(set(refs)), "duplicate bom-refs"
    for c in comps:
        assert c["type"] == "library"
        assert c["purl"] == "pkg:nuget/%s@%s" % (c["name"], c["version"])
        assert c["purl"] == c["bom-ref"]
        assert c["hashes"], "every package component must carry a hash"
        for h in c["hashes"]:
            assert h["alg"] == "SHA-512" and re.fullmatch(r"[0-9a-f]{128}", h["content"]), h
    by_purl = {c["purl"]: c for c in comps}
    assert "pkg:nuget/coverlet.collector@6.0.0" in by_purl
    assert "pkg:nuget/BouncyCastle.Cryptography@2.4.0" in by_purl
    assert "pkg:nuget/Microsoft.WindowsAppSDK@1.7.250606001" in by_purl
    refs_in_deps = {d["ref"] for d in doc["dependencies"]}
    assert "ninfenz-windows-csharp" in refs_in_deps
    assert set(refs) <= refs_in_deps, "every component should appear in dependencies"
    root_children = next(d["dependsOn"] for d in doc["dependencies"] if d["ref"] == "ninfenz-windows-csharp")
    assert len(root_children) == 4
