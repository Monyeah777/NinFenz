"""V6-03 S5 工程预算（内部，不是外部 gate）：
- 10,000 片段 provenance 索引构建 p95 ≤ 2 s；
- 单个来源卡 p95 ≤ 200 ms（读路径不重算整图）；
- 1000 片段 explain --json ≤ 1 MB。
gated by NF_RUN_EXPLAIN_PERF=1（耗时数十秒）。"""
from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import time

import pytest
import perf_gate

AT = "2026-12-15T20:00:00+08:00"


def _call(core, op, req):
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    t0 = time.perf_counter()
    p = subprocess.run([str(core), op, "--in", "-"], input=data,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    ms = (time.perf_counter() - t0) * 1000
    return ms, p


def _canon(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _build_fixture(core, n: int):
    slots = [f"SLT-{i:05d}" for i in range(n)]
    nsec = max(1, n // 100)
    secs = [{"id": f"SEC-{k:02d}", "title": f"节{k}", "order": k + 1, "required": False,
             "slots": slots[k * 100:(k + 1) * 100]} for k in range(nsec)]
    spec = {"schema": "nf-md-spec/1", "id": "perf-spec", "title": "perf", "domain": "demo",
            "version": "1.0.0", "heading_level": 2, "sections": secs,
            "slots": [{"id": s, "name": s, "section": f"SEC-{min(i // 100, nsec - 1):02d}", "kind": "text",
                       "required": False, "constraints": [], "examples": [], "acceptance": [],
                       "budget": {"max_chars": 200}} for i, s in enumerate(slots)],
            "constraints": [], "acceptance": [], "references": []}
    plan = {"schema": "nf-assembly-plan/2",
            "pipeline": {"id": "perf", "version": "2.0.0", "digest": "4a" * 32},
            "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                       "module": "mod-x", "weight": 1, "inputs": ["SLT-00000"], "outputs": slots}],
            "modules": [{"id": "mod-x", "version": "1.0.0", "digest": "a" * 64}], "assets": [],
            "slots": slots, "output": {"form": "md", "path": "result.md"},
            "fallback": {"on_failure": "abort", "max_retries": 0}, "settings": {"seed": 1},
            "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"}}
    plan["digest"] = hashlib.sha256(_canon(plan)).hexdigest()
    inputs = {s: "x" for s in slots}
    patch = {"inputs": [{"slot": s, "uri": "a", "digest": hashlib.sha256(b"x").hexdigest(), "kind": "text"} for s in slots],
             "recipe": {"id": "r", "version": "1.0.0", "digest": "b" * 64},
             "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
             "parameters": {}}
    _, p = _call(core, "order-new", {"legacy": True, "id": "po_perf-0001", "title": "perf", "at": AT, "patch": patch})
    order = json.loads(p.stdout)["result"]["order"]
    _, p = _call(core, "order-release", {"order": order, "at": AT, "actor": "user"})
    order = json.loads(p.stdout)["result"]["order"]
    return {"plan": plan, "spec": spec, "inputs": inputs, "order": order}


@pytest.mark.skipif(os.environ.get("NF_RUN_EXPLAIN_PERF") != "1",
                    reason="set NF_RUN_EXPLAIN_PERF=1")
def test_explain_budget_at_10k_fragments(core):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    fx = _build_fixture(core, 10000)
    req = {"plan": fx["plan"], "spec": fx["spec"], "inputs": fx["inputs"],
           "with_spans": True, "with_provenance": True, "order": fx["order"]}
    times = []
    for _ in range(5):
        ms, p = _call(core, "assemble", req)
        assert p.returncode == 0, p.stdout[:300]
        times.append(ms)
    times.sort()
    p95 = times[math.ceil(0.95 * len(times)) - 1]
    perf_results.append(perf_gate.check_samples("explain_perf.build_10k.p95", budget_ms=2000.0, metric="p95", samples_ms=times, environment=_perf_env))
    res = json.loads(p.stdout)["result"]
    prov = res["provenance"]
    assert len(prov["fragments"]) == 10000
    fid = prov["fragments"][0]["fragment_id"]
    cms = []
    for _ in range(5):
        ms, p = _call(core, "assemble-explain", {"provenance": prov, "fragment_id": fid})
        assert p.returncode == 0, p.stdout[:300]
        cms.append(ms)
    cms.sort()
    cp95 = cms[math.ceil(0.95 * len(cms)) - 1]
    perf_results.append(perf_gate.check_samples("explain_perf.card_10k.p95", budget_ms=200.0, metric="p95", samples_ms=cms, environment=_perf_env))
    card = json.loads(p.stdout)["result"]
    assert card["schema"] == "nf-source-card/1"
    assert card["provenance_digest"] == prov["provenance_digest"]
    print("EXPLAIN PERF 10k_build_p95_ms=%.1f card_p95_ms=%.1f" % (p95, cp95))
    perf_gate.enforce(perf_results)


@pytest.mark.skipif(os.environ.get("NF_RUN_EXPLAIN_PERF") != "1",
                    reason="set NF_RUN_EXPLAIN_PERF=1")
def test_explain_1000_fragment_json_under_1mb(core):
    fx = _build_fixture(core, 1000)
    _, p = _call(core, "assemble", {"plan": fx["plan"], "spec": fx["spec"], "inputs": fx["inputs"],
                                    "with_spans": True, "with_provenance": True, "order": fx["order"]})
    assert p.returncode == 0, p.stdout[:300]
    prov = json.loads(p.stdout)["result"]["provenance"]
    assert len(prov["fragments"]) == 1000
    _, p = _call(core, "assemble-explain", {"provenance": prov})
    assert p.returncode == 0
    out = json.loads(p.stdout)["result"]
    assert out["schema"] == "nf-explain-coverage/1" and out["total"] == 1000
    size = len(json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    assert size <= 1_000_000, size
    print("EXPLAIN PERF 1000_fragment_explain_json_bytes=%d" % size)
