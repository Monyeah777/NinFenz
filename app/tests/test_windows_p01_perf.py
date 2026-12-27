"""P-01: App.Core perf harness, startup/list/diff SLO, real perf.json, >10% regression gate, Myers DiffLines."""
from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SLO = ROOT / "results" / "app" / "WINDOWS_IADE_PERF_SLO-2026-12-24.json"
BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_PERF_BASELINE-2026-12-26.json"
PERF = ROOT / "results" / "app" / "perf.json"
EVIDENCE = ROOT / "results" / "app" / "WINDOWS_IADE_PERF_ORDERS_PRODUCTION-2026-12-27.json"
PRODUCTION_OPS = {"list-orders-1000-production", "list-orders-1000-fallback-ordercheck"}
GATE = ROOT / "scripts" / "windows_perf_gate.py"
HARNESS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests" / "P01PerfHarness.cs"
WORKFLOW = ROOT / ".github" / "workflows" / "app-native.yml"
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
EXPECTED_OPS = {
    "startup-appcore-home-diag",
    "startup-capability-catalog",
    "list-orders-1000",
    "diff-5000-lines",
    "diff-10000-lines-1mb",
}


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _gate():
    return _load("windows_perf_gate_under_test", GATE)


def test_slo_adds_measurable_appcore_startup_list_diff_entries() -> None:
    doc = _json(SLO)
    assert doc["schema"] == "nf-windows-perf-slo/1"
    harness = [e for e in doc["entries"] if e.get("kind") == "appcore-harness"]
    assert {e["harness_op"] for e in harness} == EXPECTED_OPS
    assert all(e["id"].startswith("appcore-") for e in harness)
    assert len({e["id"] for e in harness}) == len(harness) == 5
    for e in harness:
        assert e["ui"] is False and "App.Core" in e["surface"]
        assert e.get("gated") is True
        assert e["runs"] >= 20 and e["warmups"] >= 1
        assert e["budget_p50_ms"] > 0 and e["budget_p95_ms"] > 0
        assert e["budget_p50_ms"] <= e["budget_p95_ms"]
        assert e["budget_basis"] and e["note"]
        ev = doc["evidence"][e["id"]]
        assert ev["p50_ms"] > 0 and ev["p95_ms"] >= ev["p50_ms"]
        assert ev["measured_at"] == "2026-12-26" and ev["source"] == "results/app/perf.json"
        assert ev["ui"] is False and ev["runs"] == 20
    vm = next(e for e in harness if e["id"] == "appcore-list-orders-1000")
    assert vm["scope"] == "vm-only" and "VM-only" in vm["budget_basis"] and "FakeOrdersService" in vm["budget_basis"]
    assert "production" in vm["budget_basis"]


def test_slo_records_breached_production_orders_evidence_without_gating_it() -> None:
    slo = _json(SLO)
    evdoc = _json(EVIDENCE)
    entries = {e["id"]: e for e in slo["entries"]}
    for eid, op in (("appcore-list-orders-1000-production", "list-orders-1000-production"),
                    ("appcore-list-orders-1000-fallback-ordercheck", "list-orders-1000-fallback-ordercheck")):
        e = entries[eid]
        assert e["kind"] == "appcore-evidence" and e["gated"] is False
        assert e["status"] == "breached" and e["harness_op"] == op
        assert e["ui"] is False and e["runs"] == 20 and e["warmups"] == 3
        assert e["budget_p95_ms"] == 300 and e["budget_p50_ms"] == 300
        ev = slo["evidence"][eid]
        assert ev["source"] == "results/app/WINDOWS_IADE_PERF_ORDERS_PRODUCTION-2026-12-27.json"
        assert ev["gated"] is False and ev["status"] == "breached" and ev["measured_at"] == "2026-12-27"
        op_doc = next(o for o in evdoc["operations"] if o["op"] == op)
        assert ev["p95_ms"] == op_doc["p95_ms"] and ev["p50_ms"] == op_doc["p50_ms"]
        assert ev["p95_ms"] > 300, "recorded production/fallback evidence is still over the blueprint 300ms list budget"
    gated = [e for e in slo["entries"] if e.get("kind") == "appcore-harness"]
    assert len(gated) == 5 and all(e.get("gated") is True for e in gated)
    assert entries["appcore-list-orders-1000"]["scope"] == "vm-only"


def test_slo_budgets_stay_at_or_below_blueprint_ceilings() -> None:
    doc = _json(SLO)
    by_id = {e["id"]: e for e in doc["entries"]}
    assert by_id["core-startup-abi"]["budget_p95_ms"] == 200
    assert by_id["core-startup-abi"]["runs"] == 20
    for e in doc["entries"]:
        if e.get("kind") != "appcore-harness":
            continue
        if e["id"] in ("appcore-startup-home-diag", "appcore-startup-capability-catalog"):
            assert e["budget_p95_ms"] <= 1500, "blueprint cold-start-to-interactive p95 <= 1.5s"
        if e["id"] == "appcore-list-orders-1000":
            assert e["budget_p95_ms"] <= 300, "blueprint 1000-item list initial <= 300ms"
        if e["id"].startswith("appcore-diff-"):
            assert e["budget_p95_ms"] <= 500, "blueprint diff 1MB <= 500ms"
            assert e["budget_p50_ms"] <= 500
    assert doc["harness"]["runs"] == 20 and doc["harness"]["warmups"] == 3
    assert doc["harness"]["name"] == "NFStudio.App.Core.Tests.P01PerfHarness"
    assert "NFStudio.App.Core.Tests.csproj" in doc["harness"]["project"]
    assert doc["harness"]["gate"] == "scripts/windows_perf_gate.py --check"
    assert "core-startup-abi" in {e["id"] for e in doc["entries"]}


def test_real_perf_json_is_measured_and_internally_consistent() -> None:
    perf = _json(PERF)
    assert perf["schema"] == "nf-windows-perf/1" and perf["source"] == "appcore-harness"
    assert perf["percentile_method"] == "nearest-rank"
    assert perf["harness"]["ui"] is False
    assert perf["harness"]["name"] == "NFStudio.App.Core.Tests.P01PerfHarness"
    assert perf["harness"]["runs"] == 20 and perf["harness"]["warmups"] == 3
    assert perf["harness"]["environment"]["framework"].startswith(".NET")
    assert {w["op"] for w in perf["harness"]["workloads"]} == EXPECTED_OPS
    assert perf["sample_count"] == len(perf["samples"]) == 100
    ops = {o["op"]: o for o in perf["operations"]}
    gate = _gate()
    assert set(ops) == EXPECTED_OPS
    for op, o in ops.items():
        items = [s for s in perf["samples"] if s["op"] == op]
        values = sorted(s["duration_ms"] for s in items)
        assert o["count"] == len(items) == 20 and o["ok"] == 20 and o["failed"] == 0
        assert o["batch"] == next(w["batch"] for w in perf["harness"]["workloads"] if w["op"] == op) and o["batch"] >= 1
        assert o["p50_ms"] == gate.percentile(values, 0.50)
        assert o["p95_ms"] == gate.percentile(values, 0.95)
        assert o["max_ms"] == values[-1] and o["p50_ms"] <= o["p95_ms"] <= o["max_ms"]
        assert o["error_codes"] == []
    for s in perf["samples"]:
        assert {"op_id", "op", "name", "duration_ms", "ok", "error_code", "exit", "run", "session"} <= set(s)
        assert s["op_id"] and s["ok"] is True and s["exit"] == 0
        assert s["run"] == perf["runId"] and s["session"] == perf["sessionId"]
    assert len({s["op_id"] for s in perf["samples"]}) == 100
    # This snapshot is a real App.Core harness measurement, never WinUI; keep that claim explicit.
    assert "App.Core" in perf["harness"]["workloads"][0]["description"]
    assert any("WinUI" in w["description"] for w in perf["harness"]["workloads"])


def test_gate_accepts_recorded_perf_against_slo_and_baseline() -> None:
    gate = _gate()
    perf, slo, baseline = _json(PERF), _json(SLO), _json(BASELINE)
    assert gate.REGRESSION_LIMIT == 0.10
    assert baseline["schema"] == "nf-windows-perf-baseline/1"
    assert baseline["regression_limit_pct"] == 10
    assert baseline["calibration"]["run_count"] >= 3
    assert baseline["calibration"]["aggregate"].startswith("max over calibration runs")
    assert set(baseline["operations"]) == EXPECTED_OPS
    for op, b in baseline["operations"].items():
        assert b["p50_ms"] == max(b["calibration_p50_ms"])
        assert b["p95_ms"] == max(b["calibration_p95_ms"])
        assert b["p50_ms"] > 0 and b["p95_ms"] >= b["p50_ms"]
    assert gate.check_slo(perf, slo) == []
    assert gate.check_regression(perf, baseline) == []
    proc = subprocess.run([sys.executable, str(GATE), "--self-test"], cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "WINDOWS PERF GATE: self-test ok" in proc.stdout


def test_gate_rejects_budget_overrun_failed_samples_and_missing_operations() -> None:
    gate = _gate()
    perf, slo = _json(PERF), _json(SLO)
    scaled = copy.deepcopy(perf)
    scaled["operations"][0]["p95_ms"] = 1_000_000.0
    issues = gate.check_slo(scaled, slo)
    assert any("p95" in i and "budget" in i for i in issues), issues
    scaled = copy.deepcopy(perf)
    scaled["operations"][0]["p50_ms"] = 1_000_000.0
    assert any("p50" in i and "budget" in i for i in gate.check_slo(scaled, slo))
    failed = copy.deepcopy(perf)
    failed["operations"][0]["failed"] = 1
    assert any("failed" in i for i in gate.check_slo(failed, slo))
    short = copy.deepcopy(perf)
    short["operations"][0]["count"] = 5
    assert any("samples" in i for i in gate.check_slo(short, slo))
    missing = copy.deepcopy(perf)
    missing["operations"] = missing["operations"][1:]
    assert any("missing" in i for i in gate.check_slo(missing, slo))
    assert any("no appcore-harness" in i for i in gate.check_slo(perf, {"entries": []}))


def test_gate_rejects_more_than_ten_percent_regression_on_p50_and_p95() -> None:
    gate = _gate()
    perf, baseline = _json(PERF), _json(BASELINE)
    for metric in ("p50_ms", "p95_ms"):
        regressed = copy.deepcopy(perf)
        for o in regressed["operations"]:
            o[metric] = round(baseline["operations"][o["op"]][metric] * 1.11, 3)
        issues = gate.check_regression(regressed, baseline)
        assert any(metric in i and "limit" in i for i in issues), (metric, issues)
        exact = copy.deepcopy(perf)
        for o in exact["operations"]:
            o[metric] = baseline["operations"][o["op"]][metric] * 1.10
        assert gate.check_regression(exact, baseline) == [], metric
    # A tampered limit field in the baseline JSON must not loosen the constant 10% gate.
    tampered = copy.deepcopy(baseline)
    tampered["regression_limit_pct"] = 500
    regressed = copy.deepcopy(perf)
    for o in regressed["operations"]:
        o["p95_ms"] = round(baseline["operations"][o["op"]]["p95_ms"] * 1.11, 3)
    assert gate.check_regression(regressed, tampered), "baseline JSON must not override the 10% constant"
    missing = copy.deepcopy(perf)
    missing["operations"] = missing["operations"][1:]
    assert any("missing" in i for i in gate.check_regression(missing, baseline))
    extra = copy.deepcopy(perf)
    extra["operations"].append(dict(extra["operations"][0], op="new-op"))
    assert any("not covered" in i for i in gate.check_regression(extra, baseline))


def test_gate_and_new_pytest_file_are_wired_into_ci() -> None:
    wf = WORKFLOW.read_text(encoding="utf-8")
    assert "scripts/windows_perf_gate.py --check" in wf
    assert "test_windows_p01_perf.py" in wf
    assert "scripts/windows_startup_bench.py --check" in wf, "existing core bench gate must stay"
    assert "test_windows_perf_slo.py" in wf, "existing pytest list must stay"
    assert not (ROOT / "app" / "windows" / "tests" / "NFStudio.PerfHarness").exists(), "perf harness must not add a 9th test project (docs_stats/README count stays 8)"
    assert len(list((ROOT / "app" / "windows" / "tests").rglob("*.csproj"))) == 8
    gate_text = GATE.read_text(encoding="utf-8")
    assert "NFStudio.App.Core.Tests.csproj" in gate_text and '"--perf-harness"' in gate_text
    program = (TESTS / "Program.cs").read_text(encoding="utf-8")
    assert 'args[0] == "--perf-harness"' in program, "tests program must enter harness mode before running tests"
    assert HARNESS.is_file()
    harness = HARNESS.read_text(encoding="utf-8")
    assert "public static class P01PerfHarness" in harness
    for needle in ("startup-appcore-home-diag", "startup-capability-catalog", "list-orders-1000", "diff-5000-lines", "diff-10000-lines-1mb", "WorkbenchCodeOps.DiffLines", "NFSTUDIO_HOME"):
        assert needle in harness, needle


def test_diff_lines_uses_myers_not_full_table_dp() -> None:
    code = (CORE / "WorkbenchCodeOps.cs").read_text(encoding="utf-8")
    myers = (CORE / "MyersLineDiff.cs").read_text(encoding="utf-8")
    assert "MyersLineDiff.Compute(a, b)" in code
    for banned in ("new int[", "dp[", "dp[i", "dp[x"):
        assert banned not in code, banned
    assert "MaxTraceEdits" in myers and "Backtrack" in myers and "AppendMiddle" in myers
    assert "AppendReplace" in myers, "bounded fallback for huge divergence must stay explicit"
    assert "O(ND)" in myers and "O(n*m)" in code


def test_diff_accuracy_and_5000_10000_line_perf_tests_are_registered_before_failure_gate() -> None:
    program = (TESTS / "Program.cs").read_text(encoding="utf-8")
    tests = (TESTS / "P01DiffTests.cs").read_text(encoding="utf-8")
    assert program.count("P01DiffTests.Run(Check)") == 1, "only the pre-gate registration may remain"
    gate_index = program.index("if (failures.Count > 0)")
    assert program.index("P01DiffTests.Run(Check)") < gate_index
    assert "DiffLines big trim exact" not in program, "dead post-gate check must not be kept as coverage"
    for needle in ("Large5000", "Large10000", "DivergentFallback", "RandomInputsMatchOracle", "Lcs(", "Encoding.UTF8.GetByteCount(a) >= 1_000_000", "5000 lines reconstructs exactly", "10000 lines/1MB reconstructs exactly", "1500ms"):
        assert needle in tests, needle


def test_orders_production_evidence_is_real_measured_and_over_budget() -> None:
    doc = _json(EVIDENCE)
    gate = _gate()
    assert doc["schema"] == "nf-windows-perf/1" and doc["source"] == "appcore-harness"
    assert doc["evidence_only"] is True
    assert doc["gate"]["gated"] is False and doc["gate"]["status"] == "breached"
    assert doc["gate"]["budget_p95_ms"] == 300
    assert doc["harness"]["ui"] is False and doc["harness"]["runs"] == 20 and doc["harness"]["warmups"] == 3
    assert doc["harness"]["suite"] == "orders-production+orders-fallback-evidence"
    assert {w["op"] for w in doc["harness"]["workloads"]} == PRODUCTION_OPS
    scopes = {w["op"]: w.get("scope") for w in doc["harness"]["workloads"]}
    assert scopes == {"list-orders-1000-production": "production-appcore",
                      "list-orders-1000-fallback-ordercheck": "fallback-ordercheck-appcore"}
    assert doc["sample_count"] == len(doc["samples"]) == 40
    ops = {o["op"]: o for o in doc["operations"]}
    assert set(ops) == PRODUCTION_OPS
    for op, o in ops.items():
        items = [s for s in doc["samples"] if s["op"] == op]
        values = sorted(s["duration_ms"] for s in items)
        assert o["count"] == len(items) == 20 and o["ok"] == 20 and o["failed"] == 0 and o["batch"] == 1
        assert o["p50_ms"] == gate.percentile(values, 0.50)
        assert o["p95_ms"] == gate.percentile(values, 0.95)
        assert o["p95_ms"] > 300.0, op + " must stay recorded as over the 300ms blueprint list budget"
        assert o["error_codes"] == []
    assert ops["list-orders-1000-production"]["p95_ms"] < ops["list-orders-1000-fallback-ordercheck"]["p95_ms"]
    # The gated 5-op snapshot must not silently include the breached evidence ops.
    assert {o["op"] for o in _json(PERF)["operations"]} == EXPECTED_OPS
    assert not (PRODUCTION_OPS & {o["op"] for o in _json(PERF)["operations"]})


def test_production_orders_list_path_is_measured_separately_from_vm_only() -> None:
    harness = HARNESS.read_text(encoding="utf-8")
    assert "AddProductionListWorkloads" in harness
    assert "ProductionOrderService(client, fastHome)" in harness
    assert "ProductionOrderService(client, fallbackHome)" in harness
    assert 'client.Call("order-new"' in harness and 'client.Call("canonical"' in harness
    for needle in ('"list-orders-1000-production"', '"list-orders-1000-fallback-ordercheck"', "--orders-production", "--orders-fallback-evidence"):
        assert needle in harness, needle
    vm = harness[harness.index("private static P01Workload BuildListWorkload()"):harness.index("private static void AddProductionListWorkloads")]
    assert "FakeOrdersService" in vm and "ProductionOrderService" not in vm
    page = (ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrdersPage.ListUx.cs").read_text(encoding="utf-8")
    assert "BackgroundWork.Run(() => svc.ListOrders(), ct)" in page
    prod = (CORE / "ProductionOrderService.cs").read_text(encoding="utf-8")
    assert '_client.Call("order-list"' in prod
    # conftest rewrites CoreOps.op_* to op-name strings for legacy test modules.
    assert "ListIndividually()" in prod and ("op_order_check" in prod or '"order-check"' in prod)


def test_ci_runs_the_orders_production_evidence_without_gating_it() -> None:
    wf = WORKFLOW.read_text(encoding="utf-8")
    assert "--orders-evidence-out" in wf
    assert "nfstudio-windows-perf-orders-evidence" in wf
    assert "python scripts/windows_perf_gate.py --check --perf-out app/windows/build/perf.json" in wf
