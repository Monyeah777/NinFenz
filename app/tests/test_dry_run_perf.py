"""V6-02 S5 工程预算（内部，不是外部 gate）。

预算原文：1,000 步 plan 的干跑 p95 ≤ 1 s、内存峰值 ≤ 100 MB；10,000 个槽的摘要 p95 ≤ 2 s。
实测发现的契约上限（先算缺陷，不对外吹）：
- nf-assembly-plan/2 的 step.id 是 ^S[0-9]{2}$ → 合法计划最多 99 步；
- plan.slots 是 ^SLT-[0-9]{2,3}$ → 合法计划最多 1,100 个不同槽名（「00」..「99」+「000」..「999」）。
所以本测试在**当前合法上限**（99 步 / 1,000 槽）测 p95 与峰值内存；超出上限的
1,000 步 / 10,000 槽无法构成合法 plan，缺口见方案 §10 S5 注记。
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
def test_dry_run_budget_at_legal_max(core, tmp_path: Path) -> None:
    _, o, _ = _call(core, "order-new", {"id": "po_perf-0001", "title": "perf", "at": AT})
    order = json.loads(o)["result"]["order"]

    # 99 步 = 当前 schema 合法上限
    o1 = json.loads(json.dumps(order))
    o1["inputs"] = [{"slot": "SLT-001", "uri": "a", "digest": "1" * 64, "kind": "file"}]
    p1 = _plan(99, ["SLT-001"])
    ms1, peaks1 = [], []
    for _ in range(7):
        ms, out, peak = _call(core, "assemble-dry-run", {"order": o1, "plan": p1})
        env = json.loads(out)
        assert env["exit"] == 0 and env["result"]["verdict"] == "ready", env.get("error")
        assert env["result"]["summary"]["steps_total"] == 99
        ms1.append(ms)
        peaks1.append(peak)
    ms1.sort()
    p95_1 = ms1[math.ceil(0.95 * len(ms1)) - 1]
    assert p95_1 <= 1000, (p95_1, ms1)
    peak1 = max(peaks1)
    if psutil is not None:
        assert peak1 <= 100 * 1024 * 1024, peak1 / 1048576

    # 1,000 个槽（000..999）= 当前三位数槽名上限
    slots = [f"SLT-{i:03d}" for i in range(0, 1000)]
    o2 = json.loads(json.dumps(order))
    o2["inputs"] = [{"slot": s, "uri": "a", "digest": "1" * 64, "kind": "file"} for s in slots]
    p2 = _plan(1, slots)
    ms2, peaks2 = [], []
    for _ in range(5):
        ms, out, peak = _call(core, "assemble-dry-run", {"order": o2, "plan": p2})
        env = json.loads(out)
        assert env["exit"] == 0 and env["result"]["verdict"] == "ready", env.get("error")
        assert env["result"]["summary"]["slots_total"] == 1000
        assert env["result"]["summary"]["slots_bound"] == 1000
        ms2.append(ms)
        peaks2.append(peak)
    ms2.sort()
    p95_2 = ms2[math.ceil(0.95 * len(ms2)) - 1]
    assert p95_2 <= 2000, (p95_2, ms2)
    peak2 = max(peaks2)
    if psutil is not None:
        assert peak2 <= 100 * 1024 * 1024, peak2 / 1048576
    print("DRY-RUN PERF 99step_p95_ms=%.1f peak_mb=%.1f | 1000slot_p95_ms=%.1f peak_mb=%.1f"
          % (p95_1, peak1 / 1048576, p95_2, peak2 / 1048576))
