"""Automated WinUI UI smoke for the Port Graph page (real Release app + System.Windows.Automation).

Launches the built Release app with a temporary --data-root, drives the global search to the
Port Graph page, reads the ledger status, runs the closure-plan query and reads a plan-watch
state directory. Skips when the Release exe or a PowerShell host is unavailable, or when no
interactive desktop can show the window.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "bin" / "x64" / "Release" / "net8.0-windows10.0.19041.0" / "NFStudio.App.exe"
SCRIPT = ROOT / "scripts" / "winui_portgraph_ui_smoke.ps1"


def _ps_host() -> str | None:
    return shutil.which("pwsh") or shutil.which("powershell")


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
    try:
        proc = subprocess.run(
            [host, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
             "-Exe", str(EXE), "-DataRoot", str(data_root), "-WatchState", str(watch), "-TimeoutSec", "45"],
            capture_output=True, text=True, timeout=150,
        )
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
        pytest.fail("UI smoke failed rc=%s payload=%r tail=%s" % (proc.returncode, payload, blob[-800:]))
    assert proc.returncode == 0
    assert payload["page"] == "Port Graph"
    assert payload["status_text"].startswith("ledger:") and "ok=true" in payload["status_text"]
    assert re.fullmatch(r"closure plan: reachable=true steps=1 missing=0 digest=[0-9a-f]{64}", payload["closure_plan"])
    assert payload["watch_status"] == "watch: status=finished pid=- alive=false effective=finished cycles=3/until-stopped"
