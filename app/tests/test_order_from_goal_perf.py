"""V6-06 S5 工程预算（内部，不是外部 gate）。

预算原文：200 个槽位/章节的目标规格分析 p95 ≤ 1 s；proposal 输出 ≤ 500 KB；
一键建单 p95 ≤ 200 ms；同一输入重复分析 deterministic。
普通测试不跑（需显式 NF_RUN_GOAL_PERF=1）。
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import time
from pathlib import Path

import pytest
import perf_gate

try:
    import psutil  # type: ignore
except Exception:  # pragma: no cover
    psutil = None

AT = "2026-12-16T12:00:00+08:00"


def _spec(nslots: int = 200) -> dict:
    slots = []
    sections = [
        {"id": "SEC-01", "title": "产品概览", "order": 1, "required": True, "slots": []},
        {"id": "SEC-02", "title": "功能清单", "order": 2, "required": True, "slots": []},
    ]
    for i in range(1, nslots + 1):
        sid = f"SLT-{i:05d}"
        sec = sections[0] if i <= nslots // 2 else sections[1]
        sec["slots"].append(sid)
        slots.append({
            "id": sid, "name": f"槽位名{i}", "section": sec["id"],
            "kind": "text" if i % 2 else "list", "required": i <= 5,
            "constraints": [{"op": "min_chars", "value": 1}] if i % 3 == 0 else [],
            "examples": [f"示例{i}"] if i % 5 == 0 else [],
            "acceptance": [f"A-{((i - 1) % 99) + 1:02d}"] if i % 4 == 0 else [],
            "budget": {"max_chars": 200},
        })
    acc = [{"id": f"A-{i:02d}", "description": f"验收条件 {i}", "severity": "error" if i % 2 else "warn"}
           for i in range(1, 100)]
    return {
        "schema": "nf-md-spec/1", "id": "goal-perf", "title": "性能目标说明书",
        "domain": "demo", "version": "1.0.0", "heading_level": 1,
        "sections": sections, "slots": slots, "constraints": [], "acceptance": acc,
        "references": [],
    }


def _call(core: Path, op: str, req: dict):
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    t0 = time.perf_counter()
    pr = subprocess.Popen([str(core), op, "--in", "-"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out: dict = {}

    def communicate():
        out["o"], out["e"] = pr.communicate(data)

    import threading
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


@pytest.mark.skipif(os.environ.get("NF_RUN_GOAL_PERF") != "1", reason="set NF_RUN_GOAL_PERF=1")
def test_goal_inference_budget_200_slots_and_build(core):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    spec = _spec(200)
    sample = "# 产品概览\n\n简介内容\n\n# 功能清单\n\n- 功能 A\n"
    ms1 = []
    proposal = None
    for _ in range(5):
        ms, out, _ = _call(core, "order-from-goal", {"sample": sample, "sample_name": "sample.md", "spec": spec})
        env = json.loads(out)
        assert env["exit"] == 0, env.get("error")
        proposal = env["result"]
        ms1.append(ms)
        assert len(proposal["inputs_needed"]) == 200
        assert proposal["proposal_digest"]
    ms1.sort()
    p95_1 = ms1[math.ceil(0.95 * len(ms1)) - 1]
    perf_results.append(perf_gate.check_samples("order_from_goal_perf.analyze_200.p95", budget_ms=1000.0, metric="p95", samples_ms=ms1, environment=_perf_env))

    blob = json.dumps(proposal, ensure_ascii=False).encode("utf-8")
    assert len(blob) <= 500 * 1024, len(blob)

    # determinism
    ms, out2, _ = _call(core, "order-from-goal", {"sample": sample, "sample_name": "sample.md", "spec": spec})
    assert json.loads(out2)["result"]["proposal_digest"] == proposal["proposal_digest"]

    # 确认（一次性）→ 一键建单 p95 ≤ 200 ms
    env = json.loads(_call(core, "order-proposal-edit", {"proposal": proposal,
                                                         "edits": [{"op": "confirm_all"}]})[1])
    assert env["exit"] == 0, env.get("error")
    confirmed = env["result"]
    ms2 = []
    for i in range(5):
        ms, out, _ = _call(core, "order-from-proposal", {"proposal": confirmed,
                                                          "id": f"po_perf-goal-{i:04d}",
                                                          "at": AT})
        e = json.loads(out)
        assert e["exit"] == 0, e.get("error")
        assert e["result"]["order"]["state"] == "draft"
        ms2.append(ms)
    ms2.sort()
    p95_2 = ms2[math.ceil(0.95 * len(ms2)) - 1]
    perf_results.append(perf_gate.check_samples("order_from_goal_perf.build_one.p95", budget_ms=200.0, metric="p95", samples_ms=ms2, environment=_perf_env))
    print("GOAL PERF 200slot_analyze_p95_ms=%.1f | proposal_bytes=%d | build_p95_ms=%.1f"
          % (p95_1, len(blob), p95_2))
    perf_gate.enforce(perf_results)
