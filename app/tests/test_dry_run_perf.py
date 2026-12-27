"""V6-02 S5 工程预算（内部，不是外部 gate）。

预算原文：1,000 步 plan 的干跑 p95 ≤ 1 s、内存峰值 ≤ 100 MB；10,000 个槽的摘要 p95 ≤ 2 s。
缺口闭合（2026-12-15 二轮）：step.id 放宽 ^S[0-9]{2,4}$（1000 步合法）、plan.slots 放宽
^SLT-[0-9]{2,5}$（10,000 槽合法）、limits.run.max_steps 200→2000、graph-compile 上限 99→9999。
本测试直接按预算原文的 1,000 步 / 10,000 槽构造合法 plan 并测 p95 / 峰值内存。
普通测试不跑（耗时数十秒，需显式 NF_RUN_DRY_RUN_PERF=1）。"""
from __future__ import annotations

import json
import math
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest
import perf_gate

try:
    import psutil  # type: ignore
except Exception:  # pragma: no cover
    psutil = None

AT = "2026-12-15T16:00:00+08:00"


def _plan(nsteps: int, slots: list[str]) -> dict:
    steps = []
    for i in range(1, nsteps + 1):
        steps.append({"id": f"S{i:02d}", "node": "N02", "stage": "N01", "executor": "module",
                      "module": "m", "weight": 1, "inputs": ["x"], "outputs": [f"out{i}"],
                      "inputs_digest": "a" * 64})
    return {"schema": "nf-assembly-plan/2",
            "pipeline": {"id": "perf", "version": "2.0.0", "digest": "4a" * 32},
            "steps": steps, "modules": [{"id": "m"}], "assets": [], "slots": slots,
            "output": {"form": "md", "path": "r.md"},
            "fallback": {"on_failure": "abort", "max_retries": 0}, "settings": {"seed": 1},
            "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
            "digest": "3f" * 32}


def _call(core: Path, op: str, req: dict):
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    t0 = time.perf_counter()
    pr = subprocess.Popen([str(core), op, "--in", "-"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out: dict = {}

    def communicate():
        out["o"], out["e"] = pr.communicate(data)

    th = threading.Thread(target=communicate)
    th.start()
    proc = None
    if psutil is not None:
        try:
            proc = psutil.Process(pr.pid)
        except Exception:
            proc = None
    peak = 0
    while th.is_alive():
        if proc is not None:
            try:
                mi = proc.memory_info()
                peak = max(peak, getattr(mi, "peak_wset", 0) or mi.rss)
            except Exception:
                pass
        time.sleep(0.002)
    th.join()
    return (time.perf_counter() - t0) * 1000, out["o"], peak


@pytest.mark.skipif(os.environ.get("NF_RUN_DRY_RUN_PERF") != "1",
                    reason="set NF_RUN_DRY_RUN_PERF=1")
def test_dry_run_budget_at_1000_steps_and_10000_slots(core, tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    _, o, _ = _call(core, "order-new", {"legacy": True, "id": "po_perf-0001", "title": "perf", "at": AT})
    order = json.loads(o)["result"]["order"]

    # 1,000 步（缺口闭合后的预算原文）
    o1 = json.loads(json.dumps(order))
    o1["inputs"] = [{"slot": "SLT-001", "uri": "a", "digest": "1" * 64, "kind": "file"}]
    p1 = _plan(1000, ["SLT-001"])
    ms1, peaks1 = [], []
    for _ in range(7):
        ms, out, peak = _call(core, "assemble-dry-run", {"order": o1, "plan": p1})
        env = json.loads(out)
        assert env["exit"] == 0 and env["result"]["verdict"] == "ready", env.get("error")
        assert env["result"]["summary"]["steps_total"] == 1000
        ms1.append(ms)
        peaks1.append(peak)
    ms1.sort()
    p95_1 = ms1[math.ceil(0.95 * len(ms1)) - 1]
    perf_results.append(perf_gate.check_samples("dry_run_perf.steps_1000.p95", budget_ms=1000.0, metric="p95", samples_ms=ms1, environment=_perf_env))
    peak1 = max(peaks1)
    if psutil is not None:
        assert peak1 <= 100 * 1024 * 1024, peak1 / 1048576

    # 10,000 个槽（SLT-00000..SLT-09999）
    slots = [f"SLT-{i:05d}" for i in range(0, 10000)]
    o2 = json.loads(json.dumps(order))
    o2["inputs"] = [{"slot": s, "uri": "a", "digest": "1" * 64, "kind": "file"} for s in slots]
    p2 = _plan(1, slots)
    ms2, peaks2 = [], []
    for _ in range(5):
        ms, out, peak = _call(core, "assemble-dry-run", {"order": o2, "plan": p2})
        env = json.loads(out)
        assert env["exit"] == 0 and env["result"]["verdict"] == "ready", env.get("error")
        assert env["result"]["summary"]["slots_total"] == 10000
        assert env["result"]["summary"]["slots_bound"] == 10000
        ms2.append(ms)
        peaks2.append(peak)
    ms2.sort()
    p95_2 = ms2[math.ceil(0.95 * len(ms2)) - 1]
    perf_results.append(perf_gate.check_samples("dry_run_perf.slots_10000.p95", budget_ms=2000.0, metric="p95", samples_ms=ms2, environment=_perf_env))
    peak2 = max(peaks2)
    if psutil is not None:
        assert peak2 <= 100 * 1024 * 1024, peak2 / 1048576
    print("DRY-RUN PERF 1000step_p95_ms=%.1f peak_mb=%.1f | 10000slot_p95_ms=%.1f peak_mb=%.1f"
          % (p95_1, peak1 / 1048576, p95_2, peak2 / 1048576))
    perf_gate.enforce(perf_results)
