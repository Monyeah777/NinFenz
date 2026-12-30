"""Automated WinUI UI smoke for the Port Graph page (real Release app + System.Windows.Automation).

Launches the built Release app with a temporary --data-root, drives the global search to the
Port Graph page, checks empty-input/missing-file error paths, reads the ledger status, runs
closure-plan/graph/stale/routing queries, performs IADE/reflow/desktop legacy imports,
candidate acceptance/rejection, lifecycle promote/mark-stale/refresh/deprecate and provenance
reentry writes, asset-partition browsing, edit/run-bucket write-plan execution, live/dead handcrafted and real one-cycle watcher
status reads, and a plan-stale check, and reads a plan-watch state directory.
Skips when the Release exe or a PowerShell host is unavailable, or when no interactive desktop
can show the window.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import run_cli

ROOT = Path(__file__).resolve().parents[2]
EXE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "bin" / "x64" / "Release" / "net8.0-windows10.0.19041.0" / "NFStudio.App.exe"
SCRIPT = ROOT / "scripts" / "winui_portgraph_ui_smoke.ps1"


def _ps_host() -> str | None:
    return shutil.which("pwsh") or shutil.which("powershell")


def _kill_studio_for_root(root: Path) -> None:
    if os.name != "nt":
        return
    script = ("Get-CimInstance Win32_Process -Filter \"Name='NFStudio.App.exe'\" | "
              "Where-Object { $_.CommandLine -like '*" + str(root) + "*' } | "
              "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, timeout=30)
    except Exception:
        pass


def test_portgraph_page_real_winui_smoke(tmp_path):
    if os.name != "nt":
        pytest.skip("WinUI smoke requires Windows")
    host = _ps_host()
    if host is None:
        pytest.skip("no PowerShell host available")
    if not EXE.is_file():
        pytest.skip("Release NFStudio.App.exe not built")
    if not SCRIPT.is_file():
        pytest.skip("UI smoke script missing")
    if os.environ.get("NF_SKIP_WINUI_UI") == "1":
        pytest.skip("NF_SKIP_WINUI_UI=1")
    import tempfile
    build = ROOT / "app" / "windows" / "build"
    build.mkdir(parents=True, exist_ok=True)
    smoke_root = Path(tempfile.mkdtemp(prefix="ui-smoke-", dir=str(build)))
    data_root = smoke_root / "ui-data"
    data_root.mkdir()
    watch = smoke_root / "watch-state"
    watch.mkdir()
    state = {"schema": "nf-port-plan-watch/1", "status": "finished", "pid": None, "cycles": 0,
             "cycles_completed": 3, "last": None, "error": None}
    (watch / "state.json").write_text(json.dumps(state), encoding="utf-8")
    graph = ROOT / "app" / "fixtures" / "schema" / "valid" / "nf-pipeline-graph-v2" / "minimal.json"
    prev = {"schema": "nf-port-graph-check/1", "graph_id": "g-ui-smoke",
            "bindings": [{"node": "N1", "provider_id": "core_op:canonical", "version": "1",
                          "digest": "a" * 64, "resolved": True}], "edges": []}
    cur = {"schema": "nf-port-graph-check/1", "graph_id": "g-ui-smoke",
           "bindings": [{"node": "N1", "provider_id": "core_op:canonical", "version": "2",
                         "digest": "b" * 64, "resolved": True}], "edges": []}
    prev_path = smoke_root / "prev-check.json"
    cur_path = smoke_root / "cur-check.json"
    prev_path.write_text(json.dumps(prev), encoding="utf-8")
    cur_path.write_text(json.dumps(cur), encoding="utf-8")
    orders = data_root / "orders"
    orders.mkdir(parents=True)
    shutil.copyfile(ROOT / "app" / "fixtures" / "schema" / "valid" / "nf-production-order" / "basic.json",
                    orders / "o1.json")
    template = ROOT / "app" / "fixtures" / "production-template" / "valid" / "nf-production-template.json"
    batch = ROOT / "app" / "fixtures" / "order-batch" / "valid" / "nf-order-batch.json"
    plan_env = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    assert plan_env["ok"] is True and plan_env["result"]["reachable"] is True
    plan_path = smoke_root / "plan.json"
    requests_path = smoke_root / "requests.json"
    plan_path.write_text(json.dumps(plan_env["result"]), encoding="utf-8")
    requests_path.write_text(json.dumps({"S1": {"value": {"a": 1}}}), encoding="utf-8")
    write_plan_env = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.quantity-render.out@1", "seeds": ["nf.op.quantity-render.in@1"], "allow_write": True}), "--json").envelope()
    assert write_plan_env["ok"] is True and write_plan_env["result"]["reachable"] is True
    write_plan = write_plan_env["result"]
    assert write_plan["schema"] == "nf-port-closure-plan/1" and write_plan["steps"][0]["provider_id"] == "core_op:quantity-render"
    rendered_dir = data_root / "rendered"
    write_requests = {write_plan["steps"][0]["step"]: {
        "value": "1.5", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_even"},
        "locale": "en-US", "title": "ui write plan", "targets": ["md", "html"],
        "out_dir": str(rendered_dir), "confirm": True}}
    write_plan_path = smoke_root / "write-plan.json"
    write_requests_path = smoke_root / "write-requests.json"
    write_plan_path.write_text(json.dumps(write_plan), encoding="utf-8")
    write_requests_path.write_text(json.dumps(write_requests), encoding="utf-8")
    registry = json.loads((ROOT / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    run_entry = next(e for e in registry["entries"] if e["name"] == "workbench-assemble-v2")
    run_plan_env = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.workbench-assemble-v2.out@1", "seeds": ["nf.op.workbench-assemble-v2.in@1"], "allow_write": True}), "--json").envelope()
    assert run_plan_env["ok"] is True and run_plan_env["result"]["reachable"] is True
    run_plan = run_plan_env["result"]
    assert run_plan["schema"] == "nf-port-closure-plan/1" and run_plan["steps"][0]["provider_id"] == "core_op:workbench-assemble-v2"
    run_requests = {run_plan["steps"][0]["step"]: run_entry["examples"][0]["input"]}
    run_plan_path = smoke_root / "run-plan.json"
    run_requests_path = smoke_root / "run-requests.json"
    run_plan_path.write_text(json.dumps(run_plan), encoding="utf-8")
    run_requests_path.write_text(json.dumps(run_requests), encoding="utf-8")
    watch_live = smoke_root / "watch-live"
    watch_live.mkdir()
    live_state = {"schema": "nf-port-plan-watch/1", "status": "running", "pid": os.getpid(), "cycles": 5,
                  "cycles_completed": 2, "last": {"stale": 0, "fresh": 1, "exec": {"ok": 1, "failed": 0}},
                  "error": None}
    (watch_live / "state.json").write_text(json.dumps(live_state), encoding="utf-8")
    with subprocess.Popen([sys.executable, "-c", "pass"]) as dead_proc:
        dead_proc.wait()
        dead_pid = dead_proc.pid
    watch_dead = smoke_root / "watch-dead"
    watch_dead.mkdir()
    dead_state = {"schema": "nf-port-plan-watch/1", "status": "running", "pid": dead_pid, "cycles": 0,
                  "cycles_completed": 1, "last": {"stale": 0, "fresh": 1, "exec": {"ok": 0, "failed": 0}},
                  "error": None}
    (watch_dead / "state.json").write_text(json.dumps(dead_state), encoding="utf-8")
    watch_real = smoke_root / "watch-real"
    trace_file = smoke_root / "ui-smoke.trace"
    reflow_root = smoke_root / "reflow-export"
    reflow_assets = reflow_root / "assets"
    (reflow_assets / "content").mkdir(parents=True)
    reflow_body = b"asset body bytes"
    reflow_digest = hashlib.sha256(reflow_body).hexdigest()
    reflow_doc = {"schema": "nf-asset/1", "id": "a_rfl-0123456789ab", "kind": "text", "name": "Reflow Asset",
                  "digest": reflow_digest, "size": len(reflow_body), "created_at": "2026-01-01T00:00:00Z"}
    (reflow_assets / "a_rfl-0123456789ab.json").write_text(json.dumps(reflow_doc), encoding="utf-8")
    (reflow_assets / "content" / reflow_digest).write_bytes(reflow_body)
    desktop_root = smoke_root / "desktop-src"
    desktop_pack = desktop_root / "pack" / "assets"
    desktop_pack.mkdir(parents=True)
    (desktop_pack / "k1.md").write_text('<!-- nf-asset: key="k1" version="1.0" status="active" -->\n# Hello\n', encoding="utf-8")
    desktop_doc = {"schema_version": "1", "tier": "official", "assets": [
        {"file": "pack/assets/k1.md", "key": "k1", "source": "upload", "version": "1.0",
         "status": "active", "module": "m", "added": "2026-01-01"}]}
    (desktop_root / "provenance.json").write_text(json.dumps(desktop_doc), encoding="utf-8")
    refresh_probe = {"schema": "nf-asset/2", "id": "a_refresh-probe", "kind": "text", "name": "Refresh probe",
                     "digest": "c" * 64, "size": 1, "revision": 1, "status": "candidate",
                     "interfaces": {"provides": [{"port": "legacy", "contract": "nf.asset.legacy.text@1"}], "requires": []},
                     "provenance": {"source_digest": "d" * 64, "captured_at": "2026-01-01T00:00:00Z"}}
    refresh_probe_path = smoke_root / "refresh-probe.json"
    refresh_probe_path.write_text(json.dumps(refresh_probe), encoding="utf-8")
    provenance = ROOT / "app" / "fixtures" / "schema" / "valid" / "nf-provenance" / "minimal.json"
    iade_home = smoke_root / "iade-home"
    asset_dir = iade_home / "iade" / "assets" / "as_demo1"
    asset_dir.mkdir(parents=True)
    shutil.copyfile(ROOT / "app" / "fixtures" / "schema" / "valid" / "nf-iade-asset" / "minimal.json",
                    asset_dir / "manifest.json")
    (asset_dir / "content.md").write_text("hello iade\n", encoding="utf-8")
    try:
        watch_plans = smoke_root / "watch-plans"
        watch_plans.mkdir()
        watch_plan_env = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
            {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
        assert watch_plan_env["ok"] is True
        (watch_plans / "a.json").write_text(json.dumps(watch_plan_env["result"]), encoding="utf-8")
        watch_start = run_cli("dev", "plan-watch", "start", "--dir", str(watch_plans),
                              "--state", str(watch_real), "--interval", "0.05", "--cycles", "1", "--json").envelope()
        assert watch_start["ok"] is True and watch_start["result"]["schema"] == "nf-port-plan-watch-start/1"
        watch_state = None
        deadline = time.time() + 30
        while time.time() < deadline:
            if (watch_real / "state.json").is_file():
                watch_state = json.loads((watch_real / "state.json").read_text(encoding="utf-8"))
                if watch_state.get("status") in ("finished", "failed", "stopped"):
                    break
            time.sleep(0.1)
        assert watch_state is not None and watch_state["status"] == "finished", watch_state
        assert watch_state["cycles_completed"] == 1 and watch_state["last"]["fresh"] == 1 and watch_state["last"]["stale"] == 0
        try:
            proc = subprocess.run(
                [host, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
             "-Exe", str(EXE), "-DataRoot", str(data_root), "-WatchState", str(watch),
             "-GraphPath", str(graph), "-PrevCheck", str(prev_path), "-CurCheck", str(cur_path),
             "-TemplatePath", str(template), "-OrderId", "o1",
             "-PlanPath", str(plan_path), "-RequestsPath", str(requests_path),
             "-BatchPath", str(batch), "-OrdersDir", str(orders), "-ImportRoot", str(iade_home),
             "-ReflowRoot", str(reflow_root), "-DesktopRoot", str(desktop_root),
             "-ProvenancePath", str(provenance), "-Contract", "nf.asset.text@1", "-ContentLen", "3",
             "-WritePlanPath", str(write_plan_path), "-WriteRequestsPath", str(write_requests_path),
             "-WritePlanDigest", write_plan["plan_digest"],
             "-RunPlanPath", str(run_plan_path), "-RunRequestsPath", str(run_requests_path),
             "-WatchStateLive", str(watch_live),
             "-WatchStateDead", str(watch_dead),
             "-WatchStateReal", str(watch_real),
             "-RefreshProbePath", str(refresh_probe_path),
             "-TraceFile", str(trace_file),
             "-TimeoutSec", "45"],
                capture_output=True, text=True, timeout=300,
            )
        except subprocess.TimeoutExpired as exc:
            trace_tail = trace_file.read_text(encoding="utf-8", errors="replace")[-3000:] if trace_file.is_file() else "<no trace>"
            _kill_studio_for_root(data_root)
            pytest.fail("UI smoke timed out after %ss; trace tail:\n%s" % (exc.timeout, trace_tail))
        canonical = run_cli("dev", "run", "--op", "asset-ledger-list", "--input", json.dumps(
            {"root": str(data_root), "status": "canonical"}), "--json").envelope()
        candidates = run_cli("dev", "run", "--op", "asset-ledger-list", "--input", json.dumps(
            {"root": str(data_root), "status": "candidate"}), "--json").envelope()
        rejected = run_cli("dev", "run", "--op", "asset-ledger-list", "--input", json.dumps(
            {"root": str(data_root), "status": "rejected"}), "--json").envelope()
        deprecated = run_cli("dev", "run", "--op", "asset-ledger-list", "--input", json.dumps(
            {"root": str(data_root), "status": "deprecated"}), "--json").envelope()
        rendered_md = (rendered_dir / "result.md").read_text(encoding="utf-8") if (rendered_dir / "result.md").is_file() else None
        rendered_manifest = json.loads((rendered_dir / "manifest.json").read_text(encoding="utf-8")) if (rendered_dir / "manifest.json").is_file() else None
        trace_text = trace_file.read_text(encoding="utf-8", errors="replace") if trace_file.is_file() else ""
    finally:
        shutil.rmtree(smoke_root, ignore_errors=True)
    lines_out = [l.strip() for l in (proc.stdout or "").splitlines() if l.strip()]
    payload = None
    for line in reversed(lines_out):
        if line.startswith("{"):
            try:
                payload = json.loads(line)
                break
            except ValueError:
                continue
    if payload is None or payload.get("ok") is not True:
        blob = (proc.stdout or "") + "\n" + (proc.stderr or "")
        if "main window not ready" in blob or "app exited early" in blob:
            pytest.skip("no interactive desktop for WinUI window: " + blob[-300:])
        pytest.fail("UI smoke failed rc=%s payload=%r tail=%s trace=%s" % (proc.returncode, payload, blob[-800:], trace_text[-1500:]))
    assert proc.returncode == 0
    assert payload["page"] == "Port Graph"
    neg = payload["negative"]
    assert neg["order_empty"] == "invalid order id"
    assert neg["template_empty"] == "template path is required"
    assert neg["graph_empty"] == "graph path is required"
    assert neg["diff_empty"] == "previous and current graph-check paths are required"
    assert neg["batch_empty"] == "batch file and orders directory are required"
    assert neg["route_empty"] == "contract is required"
    assert neg["closure_empty"] == "goal contract is required"
    assert neg["watch_empty"] == "watch state directory is required"
    assert neg["read_empty"] == "plan and requests paths are required"
    assert neg["stale_plan_empty"] == "plan path is required"
    assert neg["review_empty"] == "select a candidate asset first"
    assert neg["order_missing"].startswith("order file missing: ")
    assert neg["template_missing"] == "template file missing"
    assert neg["graph_missing"] == "graph file missing"
    assert neg["diff_missing"] == "graph-check file missing"
    assert neg["batch_missing"] == "batch file missing"
    assert neg["read_missing"] == "plan or requests file missing"
    assert neg["stale_plan_missing"] == "plan file missing"
    assert neg["watch_missing"] == "watch state file missing"
    assert payload["status_text"].startswith("ledger:") and "ok=true" in payload["status_text"]
    assert re.fullmatch(r"closure plan: reachable=true steps=1 missing=0 digest=[0-9a-f]{64}", payload["closure_plan"])
    assert payload["watch_status"] == "watch: status=finished pid=- alive=false effective=finished cycles=3/until-stopped"
    assert payload["graph_check"].startswith("graph check: typed=false routable=false bindings=0 edges=0 issues=0 digest=")
    assert payload["stale_diff"] == "stale diff: stale=true count=1 nodes=N1 current_digest=-"
    assert payload["route_text"].startswith("contract route: routable=true requirements=1 chosen=core_op:canonical digest=")
    assert payload["write_route_text"].startswith("contract route: routable=true requirements=1 chosen=core_op:quantity-render digest=")
    assert payload["write_closure_text"] == "closure plan: reachable=true steps=1 missing=0 digest=" + write_plan["plan_digest"]
    assert payload["order_text"].startswith("order route: routable=") and " digest=" in payload["order_text"]
    assert payload["template_text"].startswith("template route: routable=") and " digest=" in payload["template_text"]
    assert payload["read_plan_text"] == "read plan: ok=true executed=1 stopped_at=-"
    assert payload["batch_text"].startswith("batch route:") and " orders=1 " in payload["batch_text"]
    assert payload["candidates_header"] == "candidates (candidate): 0"
    assert payload["assets_header"] == "assets (accepted): 0"
    assert payload["import_done_text"] == "import done: source=iade imported=1 skipped=0 invalid=0"
    assert payload["candidates_after_import"] == "candidates (candidate): 1"
    review_match = re.fullmatch(r"review done: accept (a_iade-[0-9a-f]{12})", payload["review_text"])
    assert review_match is not None
    assert payload["assets_after_review"] == "assets (accepted): 1"
    assert payload["candidates_after_review"] == "candidates (candidate): 0"
    asset_id = review_match.group(1)
    assert payload["asset_id_from_list"] == asset_id
    assert payload["lifecycle_text"] == "lifecycle done: promote " + asset_id
    assert payload["assets_after_promote"] == "assets (accepted): 0"
    assert payload["assets_canonical"] == "assets (canonical): 1"
    assert payload["mark_stale_text"] == "lifecycle done: mark-stale " + asset_id
    assert payload["assets_after_mark_stale"] == "assets (canonical): 1"
    assert payload["refresh_text"] == "lifecycle done: refresh " + asset_id
    assert payload["assets_after_refresh"] == "assets (canonical): 1"
    assert payload["deprecate_text"] == "lifecycle done: deprecate " + asset_id
    assert payload["assets_after_deprecate"] == "assets (canonical): 0"
    assert payload["assets_deprecated"] == "assets (deprecated): 1"
    reenter_match = re.fullmatch(r"reenter done: id=(a_art-[0-9a-f]{12}) status=candidate", payload["reenter_text"])
    assert reenter_match is not None
    assert payload["candidates_after_reenter"] == "candidates (candidate): 1"
    reject_match = re.fullmatch(r"review done: reject (a_art-[0-9a-f]{12})", payload["reject_text"])
    assert reject_match is not None and reject_match.group(1) == reenter_match.group(1)
    assert payload["candidates_after_reject"] == "candidates (candidate): 0"
    assert re.fullmatch(r"plan stale check: stale=false stale_branches=0 current_digest=[0-9a-f]{64}", payload["stale_plan_text"])
    assert canonical["ok"] is True and canonical["result"]["records"] == []
    assert deprecated["ok"] is True and [r["id"] for r in deprecated["result"]["records"]] == [asset_id]
    freshness = deprecated["result"]["records"][0]["freshness"]
    assert freshness["state"] == "fresh" and freshness["checked_by"] == "tester" and freshness["reason"] == "ui smoke refresh"
    candidate_ids = sorted(r["id"] for r in candidates["result"]["records"])
    assert {"a_rfl-0123456789ab", "a_refresh-probe"} <= set(candidate_ids) and len(candidate_ids) == 3
    assert any(re.fullmatch(r"a_desk-[0-9a-f]{12}", i) for i in candidate_ids)
    assert rejected["ok"] is True and [r["id"] for r in rejected["result"]["records"]] == [reenter_match.group(1)]
    assert payload["reflow_import_text"] == "import done: source=reflow imported=1 skipped=0 invalid=0"
    assert payload["candidates_after_reflow"] == "candidates (candidate): 1"
    assert payload["reflow_reimport_text"] == "import done: source=reflow imported=0 skipped=1 invalid=0"
    assert payload["desktop_import_text"] == "import done: source=desktop imported=1 skipped=0 invalid=0"
    assert payload["candidates_after_desktop"] == "candidates (candidate): 2"
    assert payload["assets_candidate"] == "assets (candidate): 2"
    assert payload["assets_rejected"] == "assets (rejected): 1"
    assert payload["candidates_after_refresh"] == "candidates (candidate): 3"
    assert payload["refresh_status_text"].startswith("ledger: ok=true ")
    assert payload["write_plan_text"] == "write plan: ok=true executed=1 stopped_at=-"
    assert payload["run_plan_error_text"] in {"write plan requires the confirm checkbox", "plan and requests paths are required"}
    assert payload["run_plan_text"] == "write plan: ok=true executed=1 stopped_at=-"
    assert re.fullmatch(
        r"watch: status=finished pid=" + str(watch_state["pid"])
        + r" alive=(?:true|false) effective=finished cycles=1/1 stale=0 fresh=1",
        payload["watch_real_status"])
    assert payload["watch_dead_status"] == (
        f"watch: status=running pid={dead_pid} alive=false effective=dead "
        "cycles=1/until-stopped stale=0 fresh=1 exec_ok=0 exec_failed=0")
    assert payload["watch_live_status"] == (
        f"watch: status=running pid={os.getpid()} alive=true effective=running "
        "cycles=2/5 stale=0 fresh=1 exec_ok=1 exec_failed=0")
    assert rendered_md == "1.50 kg\n"
    assert rendered_manifest is not None and rendered_manifest["title"] == "ui write plan"
    assert sorted(f["target"] for f in rendered_manifest["files"]) == ["html", "md"]
    assert payload["exec_gate"] == "write plan requires the confirm checkbox"
    assert payload["lifecycle_gate"] == "lifecycle write requires the confirm checkbox"
    assert payload["import_gate"] == "legacy import requires the confirm checkbox"
    assert payload["reenter_gate"] == "reentry write requires the confirm checkbox"
    if os.environ.get("NF_WINUI_UI_TRACE") == "1":
        print("UI smoke trace:\n" + trace_text)
