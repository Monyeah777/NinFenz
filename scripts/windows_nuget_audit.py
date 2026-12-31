#!/usr/bin/env python3
"""G-05: fail-closed NuGet vulnerability audit for the Windows C# package surfaces.

Why: dependabot only *proposes* updates; it is not a gate. This runs the real NuGet
vulnerability audit (`dotnet list <project> package --vulnerable --include-transitive`)
for every C# project that declares a <PackageReference> and fails the build when any
known-vulnerable package is reported.

Fail-closed rules (never a silent green):
  * non-zero exit from dotnet                       -> fail
  * no JSON / unparsable JSON / no projects[]      -> fail
  * no audit sources listed (audit did not run)    -> fail
  * warning/error text around the JSON             -> fail (e.g. NU1900 offline)
  * any vulnerabilities[] entry                    -> fail (with id/version/severity)

Usage:
  python scripts/windows_nuget_audit.py                # all 4 package surfaces
  python scripts/windows_nuget_audit.py --json --out results.json
  python scripts/windows_nuget_audit.py --self-test
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parents[1] / "desktop" / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))
from core import atomic_write  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIRS = ("app/windows/src", "app/windows/tests", "app/tests/windows_csharp_coverage")
PKG_RE = re.compile(r"<PackageReference\b", re.I)
WARN_RE = re.compile(
    r"(?i)(?:\bNU190[0-4]\b|\bwarning\b|\berror\b|unable to load|failed to load|could not load)"
)


def discover_projects(root: Path = ROOT) -> list[Path]:
    """Every csproj under the known surfaces that declares a PackageReference."""
    out: list[Path] = []
    for rel in DEFAULT_DIRS:
        base = root / rel
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.csproj")):
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            if PKG_RE.search(text):
                out.append(path)
    return out


def _rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.name


def parse_result(raw: str, project_rel: str) -> dict:
    """Parse the JSON emitted by `dotnet list package --vulnerable --format json`.

    Returns {"issues": [...], "vulnerabilities": [...], "sources": [...], "audited": bool}.
    Pure function (used by the self-test). Fail-closed on anything unexpected.
    """
    issues: list[str] = []
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end < start:
        return {"issues": ["no JSON found in dotnet output"], "vulnerabilities": [],
                "sources": [], "audited": False}
    try:
        doc = json.loads(raw[start:end + 1])
    except ValueError as exc:
        return {"issues": ["cannot parse dotnet JSON: %s" % exc], "vulnerabilities": [],
                "sources": [], "audited": False}
    if not isinstance(doc, dict):
        return {"issues": ["dotnet JSON root is not an object"], "vulnerabilities": [],
                "sources": [], "audited": False}
    around = raw[:start] + "\n" + raw[end + 1:]
    if WARN_RE.search(around):
        snippet = " ".join(around.split())[:240]
        issues.append("dotnet emitted warning/error text around the JSON: " + snippet)
    sources = doc.get("sources")
    if not isinstance(sources, list) or not sources:
        issues.append("dotnet JSON lists no audit sources (vulnerability audit did not run)")
        sources = []
    projects = doc.get("projects")
    if not isinstance(projects, list) or not projects:
        issues.append("dotnet JSON has no projects[] entries")
        return {"issues": issues, "vulnerabilities": [], "sources": sources, "audited": False}
    wanted = project_rel.replace("\\", "/").lower()
    matched = [p for p in projects if isinstance(p, dict)
               and str(p.get("path", "")).replace("\\", "/").lower().endswith(wanted)]
    if not matched:
        issues.append("dotnet JSON does not contain this project: " + project_rel)
        return {"issues": issues, "vulnerabilities": [], "sources": sources, "audited": False}
    vulns: list[dict] = []
    for proj in matched:
        frameworks = proj.get("frameworks")
        if frameworks is None:
            continue  # --vulnerable omits frameworks when there is nothing to report
        if not isinstance(frameworks, list):
            issues.append("frameworks[] is not a list for " + project_rel)
            continue
        for fw in frameworks:
            if not isinstance(fw, dict):
                continue
            fw_name = str(fw.get("framework") or "")
            for kind in ("topLevelPackages", "transitivePackages"):
                for pkg in fw.get(kind) or []:
                    if not isinstance(pkg, dict):
                        continue
                    for vul in pkg.get("vulnerabilities") or []:
                        if not isinstance(vul, dict):
                            vul = {}
                        vulns.append({
                            "project": project_rel,
                            "framework": fw_name,
                            "id": str(pkg.get("id") or ""),
                            "version": str(pkg.get("resolvedVersion") or ""),
                            "severity": vul.get("severity"),
                            "advisoryUrl": vul.get("advisoryUrl") or "",
                        })
    return {"issues": issues, "vulnerabilities": vulns, "sources": sources, "audited": True}


def run_audit(project: Path, root: Path = ROOT, dotnet: str = "dotnet") -> dict:
    rel = _rel(project, root)
    env = dict(os.environ)
    env["DOTNET_CLI_UI_LANGUAGE"] = "en"
    env["DOTNET_NOLOGO"] = "1"
    argv = [dotnet, "list", str(project), "package", "--vulnerable", "--include-transitive",
            "--format", "json"]
    try:
        proc = subprocess.run(argv, cwd=str(root), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=900, env=env)
    except FileNotFoundError:
        return {"project": rel, "ok": False, "exit": None, "sources": [], "vulnerabilities": [],
                "issues": ["dotnet executable not found"]}
    except subprocess.TimeoutExpired:
        return {"project": rel, "ok": False, "exit": None, "sources": [], "vulnerabilities": [],
                "issues": ["dotnet list package --vulnerable timed out after 900s"]}
    raw = (proc.stdout or "") + "\n" + (proc.stderr or "")
    parsed = parse_result(raw, rel)
    issues = list(parsed["issues"])
    if proc.returncode != 0:
        issues.insert(0, "dotnet list exited %s" % proc.returncode)
    for v in parsed["vulnerabilities"]:
        issues.append("vulnerable %s %s (severity %s) in %s %s" % (
            v["id"], v["version"], v["severity"], v["project"], v["advisoryUrl"]))
    return {"project": rel, "ok": not issues, "exit": proc.returncode,
            "sources": parsed["sources"], "vulnerabilities": parsed["vulnerabilities"],
            "issues": issues}


def self_test() -> int:
    clean = json.dumps({"version": 1, "sources": ["https://api.nuget.org/v3/index.json"],
                        "projects": [{"path": "D:/repo/app/x/Proj.csproj"}]})
    r = parse_result(clean, "app/x/Proj.csproj")
    assert r["audited"] and not r["issues"] and not r["vulnerabilities"], r
    vuln_doc = {"version": 1, "sources": ["https://api.nuget.org/v3/index.json"],
                "projects": [{"path": "D:/repo/app/x/Proj.csproj", "frameworks": [
                    {"framework": "net8.0", "topLevelPackages": [], "transitivePackages": [
                        {"id": "Bad.Pkg", "resolvedVersion": "1.0.0",
                         "vulnerabilities": [{"severity": 2, "advisoryUrl": "https://x/advisory"}]}]}]}]}
    r = parse_result(json.dumps(vuln_doc), "app/x/Proj.csproj")
    assert len(r["vulnerabilities"]) == 1 and r["vulnerabilities"][0]["id"] == "Bad.Pkg", r
    assert parse_result(json.dumps({"version": 1, "sources": [], "projects": []}),
                        "app/x/Proj.csproj")["issues"], "no sources must be reported"
    noisy = "warning NU1900: Unable to load vulnerability data\n" + clean
    r = parse_result(noisy, "app/x/Proj.csproj")
    assert any("warning" in i for i in r["issues"]), "NU1900 must be fail-closed"
    assert parse_result("not json at all", "app/x/Proj.csproj")["issues"], "garbage must fail"
    assert parse_result(json.dumps({"version": 1, "sources": ["s"], "projects": []}),
                        "app/x/Proj.csproj")["issues"], "missing projects must fail"
    assert parse_result(clean, "app/other/Proj.csproj")["issues"], "wrong project must fail"
    print("WINDOWS NUGET AUDIT: self-test ok (clean / vulnerable / no-sources / NU1900 / garbage / wrong-project)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="fail-closed NuGet vulnerability audit (G-05)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", default=None)
    ap.add_argument("--project", action="append", default=None,
                    help="explicit csproj (repeatable); default = discover PackageReference projects")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    projects = ([ROOT / p for p in args.project] if args.project
                else discover_projects(ROOT))
    if not projects:
        print("NUGET AUDIT: FAIL - no csproj with PackageReference found")
        return 1
    results = [run_audit(p, ROOT) for p in projects]
    ok = all(r["ok"] for r in results)
    summary = {"schema": "nf-windows-nuget-audit/1", "ok": ok,
               "projects": results,
               "vulnerability_count": sum(len(r["vulnerabilities"]) for r in results)}
    if args.out:
        atomic_write.write_text(
            Path(args.out), json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        for r in results:
            mark = "ok" if r["ok"] else "FAIL"
            print("NUGET AUDIT: %-4s %s (vulns=%d)" % (
                mark, r["project"], len(r["vulnerabilities"])))
            for issue in r["issues"]:
                print("  [ISSUE] " + issue)
        print("NUGET AUDIT: " + ("ok" if ok else "FAIL") + " (%d projects)" % len(results))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
