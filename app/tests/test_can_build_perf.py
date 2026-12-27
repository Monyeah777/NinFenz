"""V6-05 S5 工程预算（内部，不是外部 gate）。

预算原文：1,000 个模块候选 × 1,000 个槽位的预检 p95 ≤ 500 ms；10,000 槽 ≤ 2 s；
1,000 项 blockers.json ≤ 1 MB；读扫描不写盘。

普通测试不跑（耗时数十秒，需显式 NF_RUN_CAN_BUILD_PERF=1）。
"""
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


def _plan(slots: list[str], modules: list[dict] | None = None) -> dict:
    return {"schema": "nf-assembly-plan/2",
            "pipeline": {"id": "perf", "version": "2.0.0", "digest": "4a" * 32},
            "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                       "module": "m00000", "weight": 1, "inputs": ["x"], "outputs": ["out"],
                       "inputs_digest": "a" * 64}],
            "modules": modules if modules is not None else [{"id": "m00000", "version": "1.0.0"}],
            "assets": [], "slots": slots,
            "output": {"form": "md", "path": "r.md"},
            "fallback": {"on_failure": "abort", "max_retries": 0}, "settings": {"seed": 1},
            "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
            "digest": "3f" * 32}


def _order_draft(order_id: str = "po_perf-0001") -> dict:
    return {"schema": "nf-production-order/1", "id": order_id, "revision": 1, "title": "perf",
            "state": "draft", "inputs": [], "recipe": None, "parameters": {}, "targets": [],
            "gates": [], "runs": [], "tags": [], "release_digest": None,
            "created_at": AT, "updated_at": AT,
            "history": [{"at": AT, "actor": "user", "action": "created", "detail": "", "revision": 1}]}


def _release_order(order_id: str, slots: list[str]) -> dict:
    o = _order_draft(order_id)
    o["state"] = "released"
    o["inputs"] = [{"slot": s, "uri": "a", "digest": "1" * 64, "kind": "file"} for s in slots]
    o["recipe"] = {"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64}
    o["targets"] = [{"form": "longform", "format": "docx", "profile": "default", "required": True}]
    o["history"].append({"at": AT, "actor": "user", "action": "released", "detail": "r1", "revision": 1})
    # release_digest 由核心算：不手算，改用 order-new → order-release 太重；can-build 只读 order 的
    # 字段，不校验 release_digest 之外……但 check_invariants 会校验。这里直接用核心 order-release 补。
    return o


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


def _make_released(core: Path, slots: list[str], order_id: str) -> dict:
    env = json.loads(_call(core, "order-new", {"legacy": True, "id": order_id, "title": "perf", "at": AT})[1])
    order = env["result"]["order"]
    patch = {"inputs": [{"slot": s, "uri": "a", "digest": "1" * 64, "kind": "file"} for s in slots],
             "recipe": {"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64},
             "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}]}
    env = json.loads(_call(core, "order-edit", {"order": order, "patch": patch, "at": AT, "actor": "user"})[1])
    assert env["ok"], env
    env = json.loads(_call(core, "order-release", {"order": env["result"]["order"], "at": AT, "actor": "user"})[1])
    assert env["ok"], env
    return env["result"]["order"]


def _inv(n: int, budget: int | None = None) -> dict:
    mods = []
    for i in range(n):
        mods.append({"id": f"m{i:05d}", "version": "1.0.0",
                     "provides": [f"SLT-{(i + k) % n:05d}" for k in range(5)],
                     "cost": 1})
    inv = {"schema": "nf-can-build-inventory/1", "source": "perf", "packs": [],
           "modules": mods, "assets": [], "gates": [],
           "recipes": [{"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64}]}
    if budget is not None:
        inv["budget"] = budget
    return inv


@pytest.mark.skipif(os.environ.get("NF_RUN_CAN_BUILD_PERF") != "1",
                    reason="set NF_RUN_CAN_BUILD_PERF=1")
def test_can_build_budget_at_1000x1000_and_10000_slots(core, tmp_path: Path) -> None:
    # ---- 1,000 模块 × 1,000 槽
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    slots = [f"SLT-{i:05d}" for i in range(1000)]
    order = _make_released(core, slots, "po_perf-0001")
    plan = _plan(slots)
    inv = _inv(1000, budget=5000)
    ms1, peaks1 = [], []
    for _ in range(5):
        ms, out, peak = _call(core, "order-can-build", {"order": order, "plan": plan, "inventory": inv})
        env = json.loads(out)
        assert env["exit"] == 0 and env["result"]["verdict"] == "can_build", env.get("error")
        assert len(env["result"]["witness"]["fills"]) == 1000
        ms1.append(ms)
        peaks1.append(peak)
    ms1.sort()
    p95_1 = ms1[math.ceil(0.95 * len(ms1)) - 1]
    perf_results.append(perf_gate.check_samples("can_build_perf.can_build_1000x1000.p95", budget_ms=500.0, metric="p95", samples_ms=ms1, environment=_perf_env))

    # ---- 10,000 槽（10,000 模块，各 provides 5 槽 → 50,000 provides 边）
    slots2 = [f"SLT-{i:05d}" for i in range(10000)]
    order2 = _make_released(core, slots2, "po_perf-0002")
    plan2 = _plan(slots2)
    inv2 = _inv(10000, budget=50000)
    ms2, peaks2 = [], []
    for _ in range(3):
        ms, out, peak = _call(core, "order-can-build", {"order": order2, "plan": plan2, "inventory": inv2})
        env = json.loads(out)
        assert env["exit"] == 0 and env["result"]["verdict"] == "can_build", env.get("error")
        assert len(env["result"]["witness"]["fills"]) == 10000
        ms2.append(ms)
        peaks2.append(peak)
    ms2.sort()
    p95_2 = ms2[-1]
    perf_results.append(perf_gate.check_samples("can_build_perf.can_build_10000x10000.p95", budget_ms=2000.0, metric="p95", samples_ms=ms2, environment=_perf_env))

    # ---- 1,000 项 blockers ≤ 1 MB
    order3 = _order_draft("po_perf-0003")
    slots3 = [f"SLT-{i:05d}" for i in range(1000)]
    plan3 = _plan(slots3)
    inv3 = {"schema": "nf-can-build-inventory/1", "source": "perf", "packs": [],
            "modules": [{"id": "m00000", "version": "1.0.0", "provides": [], "cost": 1}],
            "assets": [], "gates": [], "recipes": []}
    ms3, out3, _ = _call(core, "order-can-build", {"order": order3, "plan": plan3, "inventory": inv3})
    env3 = json.loads(out3)
    assert env3["exit"] == 0 and env3["result"]["verdict"] == "cannot_build", env3.get("error")
    blockers = env3["result"]["blockers"]
    assert len(blockers) >= 1000
    blob = json.dumps(blockers, ensure_ascii=False).encode("utf-8")
    (tmp_path / "blockers.json").write_bytes(blob)
    assert len(blob) <= 1_000_000, len(blob)

    print("CAN-BUILD PERF 1000x1000_p95_ms=%.1f peak_mb=%.1f | 10000slot_ms=%.1f peak_mb=%.1f | blockers_bytes=%d"
          % (p95_1, max(peaks1) / 1048576, p95_2, max(peaks2) / 1048576, len(blob)))
    perf_gate.enforce(perf_results)
