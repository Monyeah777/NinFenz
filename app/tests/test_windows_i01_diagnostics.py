"""I-01: structured core-op diagnostics, same-source perf.json, configurable rotation gates."""
from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "windows_perf_json.py"
SRC = ROOT / "app" / "windows" / "src"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _events() -> list[dict]:
    base = {
        "at": "2026-12-26T00:00:00Z",
        "boot": "run-i01",
        "run": "run-i01",
        "runId": "run-i01",
        "session": "sess-i01",
        "sessionId": "sess-i01",
    }
    events: list[dict] = []
    for index, (op, duration, ok) in enumerate([
        ("canonical", 10.0, True),
        ("canonical", 20.0, True),
        ("canonical", 30.0, False),
        ("canonical", 40.0, True),
        ("canonical", 50.0, True),
        ("order-new", 5.0, True),
        ("order-new", 7.0, True),
    ]):
        op_id = f"op-i01-{index:08x}"
        start = dict(base, stage="core_op_start", event="core_op_start", op_id=op_id, op=op, name=op)
        end = dict(
            base, stage="core_op", event="core_op", op_id=op_id, op=op, name=op,
            duration_ms=duration, ms=duration, ok=ok,
            error_code="" if ok else "NF-E-I01", errorCode="" if ok else "NF-E-I01", exit=0 if ok else 1,
        )
        events.extend([start, end])
    return events


def _write_ndjson(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in _events()) + "\n", encoding="utf-8")


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(ROOT), capture_output=True, text=True)


def test_perf_json_producer_fields_and_consumer_consistency(tmp_path: Path) -> None:
    diag = tmp_path / "startup.ndjson"
    _write_ndjson(diag)
    out = tmp_path / "perf.json"
    produced = _run("--diag", str(diag), "--out", str(out))
    assert produced.returncode == 0, produced.stdout + produced.stderr
    assert json.loads(produced.stdout)["ok"] is True
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["schema"] == "nf-windows-perf/1"
    assert doc["source"] == "startup-diag" and doc["percentile_method"] == "nearest-rank"
    assert doc["run"] == doc["runId"] == "run-i01"
    assert doc["session"] == doc["sessionId"] == "sess-i01"
    assert doc["sample_count"] == len(doc["samples"]) == 7
    for sample in doc["samples"]:
        assert {"op_id", "op", "name", "duration_ms", "ok", "error_code", "exit", "run", "session"} <= set(sample)
        assert sample["op"] == sample["name"] and sample["run"] == "run-i01" and sample["session"] == "sess-i01"
    ops = {op["op"]: op for op in doc["operations"]}
    canonical = ops["canonical"]
    assert (canonical["count"], canonical["ok"], canonical["failed"]) == (5, 4, 1)
    assert (canonical["p50_ms"], canonical["p95_ms"], canonical["max_ms"], canonical["total_ms"]) == (30.0, 50.0, 50.0, 150.0)
    assert canonical["error_codes"] == ["NF-E-I01"]
    order_new = ops["order-new"]
    assert (order_new["count"], order_new["failed"], order_new["p50_ms"], order_new["p95_ms"]) == (2, 0, 5.0, 7.0)

    checked = _run("--diag", str(diag), "--check", str(out))
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "PERF CONSISTENCY: ok" in checked.stdout

    tampered = json.loads(out.read_text(encoding="utf-8"))
    tampered["operations"][0]["p95_ms"] = 999.0
    bad = tmp_path / "perf-tampered.json"
    bad.write_text(json.dumps(tampered), encoding="utf-8")
    rejected = _run("--diag", str(diag), "--check", str(bad))
    assert rejected.returncode == 1 and "PERF CONSISTENCY: FAIL" in rejected.stdout


def test_perf_json_consumes_diagnostics_dir_and_bundle_zip(tmp_path: Path) -> None:
    diag_root = tmp_path / "diag"
    _write_ndjson(diag_root / "logs" / "startup-20261226.1.ndjson")
    from_dir = tmp_path / "from-dir.json"
    produced = _run("--diag", str(diag_root), "--out", str(from_dir))
    assert produced.returncode == 0, produced.stdout + produced.stderr
    dir_doc = json.loads(from_dir.read_text(encoding="utf-8"))
    assert dir_doc["sample_count"] == 7

    bundle = tmp_path / "diag.zip"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.write(diag_root / "logs" / "startup-20261226.1.ndjson", "logs/startup-20261226.1.ndjson")
        archive.writestr("manifest.json", "{}")
    checked = _run("--diag", str(bundle), "--check", str(from_dir))
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "PERF CONSISTENCY: ok" in checked.stdout


def test_core_op_trace_is_wired_at_the_unified_coreclient_exit() -> None:
    core_client = (SRC / "NFStudio.CoreClient" / "CoreClient.cs").read_text(encoding="utf-8")
    hook = (SRC / "NFStudio.CoreClient" / "CoreOpTrace.cs").read_text(encoding="utf-8")
    diag = (SRC / "NFStudio.App.Core" / "StartupDiag.cs").read_text(encoding="utf-8")
    bridge = (SRC / "NFStudio.App.Core" / "CoreOpDiagnostics.cs").read_text(encoding="utf-8")
    assert "CoreOpTrace.NotifyStart(opId, op)" in core_client
    assert "CoreOpTrace.NotifyEnd(opId, op, clock.Elapsed.TotalMilliseconds, ok, code, response?.Exit ?? -1)" in core_client
    assert "Stopwatch.StartNew()" in core_client and "errorCode = ex.GetType().Name" in core_client
    assert "void OnOpStart(string opId, string op, string opName)" in hook
    assert "void OnOpEnd(string opId, string op, string opName, double durationMs, bool ok, string errorCode, int exit)" in hook
    assert "CoreOpTrace.Observer = CoreOpDiagnostics.Instance" in diag
    assert "AsyncLocal<OpScope?>" in bridge and "public static string? CurrentOpId" in bridge
    for field in (r'["op_id"]', r'["op"]', r'["name"]', r'["duration_ms"]', r'["ok"]', r'["error_code"]', r'["errorCode"]', r'["runId"]', r'["session"]', r'["sessionId"]'):
        assert field in diag, f"StartupDiag missing {field}"
    # every op must pass through the single CoreClient.Call exit, not per-service manual code
    notify_files = []
    for path in SRC.rglob("*.cs"):
        if any(part in ("bin", "obj") for part in path.parts):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "CoreOpTrace.NotifyStart(" in text or "CoreOpTrace.NotifyEnd(" in text:
            notify_files.append(path.name)
    assert notify_files == ["CoreClient.cs"], notify_files


def test_configurable_rotation_defaults_and_tests_are_registered() -> None:
    diag = (SRC / "NFStudio.App.Core" / "StartupDiag.cs").read_text(encoding="utf-8")
    assert "DefaultMaxLogBytes = 10L * 1024 * 1024" in diag
    assert "DefaultMaxLogFiles = 50" in diag
    assert "public static void ConfigureRotation(long maxLogBytes, int maxLogFiles, int maxCrashFiles = DefaultMaxCrashFiles)" in diag
    assert "TrimOldLogs(dir, path)" in diag and "File.Move(from, to, true)" in diag
    assert "WriteZipText(zip, \"perf.json\", BuildPerfJson())" in diag
    assert "public static string? ExportPerf(string path)" in diag and "public static string BuildPerfJson()" in diag

    program = (TESTS / "Program.cs").read_text(encoding="utf-8")
    assert "I01DiagnosticsLifecycleTests.Run(Check)" in program
    lifecycle = (TESTS / "I01DiagnosticsLifecycleTests.cs").read_text(encoding="utf-8")
    for needle in ("op_id", "duration_ms", "error_code", "errorCode", "runId", "sessionId", "ConfigureRotation(2048, 50, 3)", "logs.Length == 50", "ExportPerf", "diag.zip"):
        assert needle in lifecycle, f"I01 test missing {needle}"

    # existing diagnostics test must keep passing (no deletion of prior coverage)
    prior = (TESTS / "DiagnosticsTests.cs").read_text(encoding="utf-8")
    assert "StartupDiag.ExportBundle" in prior and "diag zip redacts secrets" in prior
