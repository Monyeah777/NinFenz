"""V6-01 S5 工程预算：10,000 张单的 list/state-filter 热缓存 p95 ≤ 200 ms；详情 p95 ≤ 1 s。

普通测试套不跑（耗时约 6-10s，需显式 NF_RUN_ORDER_PERF=1）。证据记录见 benchmark §10。
"""
from __future__ import annotations

import json
import math
import os
import time
from types import SimpleNamespace

import pytest

from nf_app.commands import order_cmd
import perf_gate


@pytest.mark.skipif(os.environ.get("NF_RUN_ORDER_PERF") != "1", reason="set NF_RUN_ORDER_PERF=1")
def test_10k_list_filter_and_detail_budget(tmp_path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    home = tmp_path / "data"
    orders_dir = home / "orders"
    orders_dir.mkdir(parents=True)
    at = "2026-12-15T14:00:00+08:00"
    template = ("{\"schema\":\"nf-production-order/1\",\"id\":\"%s\",\"revision\":1,"
                "\"title\":\"生产单 %d\",\"state\":\"draft\",\"inputs\":[],\"recipe\":null,"
                "\"parameters\":{},\"targets\":[],\"gates\":[],\"runs\":[],\"tags\":[\"perf\"],"
                "\"release_digest\":null,\"created_at\":\"%s\",\"updated_at\":\"%s\","
                "\"history\":[{\"at\":\"%s\",\"actor\":\"user\",\"action\":\"created\","
                "\"detail\":\"\",\"revision\":1}]}")
    for i in range(10000):
        oid = "po_perf-%05d" % i
        (orders_dir / (oid + ".json")).write_text(template % (oid, i, at, at, at), encoding="utf-8")

    ns = SimpleNamespace(root=str(home), state=None)
    t0 = time.perf_counter()
    first = order_cmd.cmd_list(ns).result
    cold_ms = (time.perf_counter() - t0) * 1000
    assert first["total"] == 10000 and first["invalid"] == []
    assert (orders_dir / ".list-cache").is_file()

    list_ms = []
    for _ in range(30):
        t0 = time.perf_counter()
        got = order_cmd.cmd_list(ns).result
        list_ms.append((time.perf_counter() - t0) * 1000)
        assert got["total"] == 10000
    list_ms.sort()
    p95 = list_ms[math.ceil(0.95 * len(list_ms)) - 1]
    perf_results.append(perf_gate.check_samples("order_perf.p95.p95", budget_ms=200.0, metric="p95", samples_ms=[(p95)], environment=_perf_env))

    filter_ns = SimpleNamespace(root=str(home), state="draft")
    filt_ms = []
    for _ in range(20):
        t0 = time.perf_counter()
        got = order_cmd.cmd_list(filter_ns).result
        filt_ms.append((time.perf_counter() - t0) * 1000)
        assert got["total"] == 10000
    filt_ms.sort()
    fp95 = filt_ms[math.ceil(0.95 * len(filt_ms)) - 1]
    perf_results.append(perf_gate.check_samples("order_perf.fp95.p95", budget_ms=200.0, metric="p95", samples_ms=[(fp95)], environment=_perf_env))

    show_ns = SimpleNamespace(root=str(home), order_id="po_perf-00000", revision=None)
    show_ms = []
    for _ in range(10):
        t0 = time.perf_counter()
        got = order_cmd.cmd_show(show_ns).result
        show_ms.append((time.perf_counter() - t0) * 1000)
        assert got["order"]["id"] == "po_perf-00000"
    show_ms.sort()
    sp95 = show_ms[math.ceil(0.95 * len(show_ms)) - 1]
    perf_results.append(perf_gate.check_samples("order_perf.sp95.p95", budget_ms=1000.0, metric="p95", samples_ms=[(sp95)], environment=_perf_env))
    print("PERF cold_ms=%.1f list_p95=%.1f filter_p95=%.1f detail_p95=%.1f" % (cold_ms, p95, fp95, sp95))
    perf_gate.enforce(perf_results)
