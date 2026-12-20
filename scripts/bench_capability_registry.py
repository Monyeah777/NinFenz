#!/usr/bin/env python
"""V6-04 S5 性能基准：1000 个能力契约的生成/投影耗时（内部预算，不是外部 gate）。

用法：python scripts/bench_capability_registry.py [--times 9] [--json]
说明：用现有 entry 克隆出 1000 条唯一 name 的合成注册表，只测投影/序列化/校验函数；
不执行任何 op、不写仓库。--check 的真实全量另见 app/tests/perf 记录与计划 §10。
"""
from __future__ import annotations

import argparse
import copy
import gc
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import nf_capabilities as nc  # noqa: E402
try:
    from nf_app.capability_contract import validate_instance  # noqa: E402
except ImportError as exc:
    raise SystemExit("缺少 nf_app.capability_contract（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc


def synthetic_doc(n: int = 1000) -> dict:
    base = nc.build()
    src = base["entries"]
    entries = []
    for i in range(n):
        e = copy.deepcopy(src[i % len(src)])
        e["name"] = "bench-%04d" % i
        e["title"] = "Bench %04d" % i
        if isinstance(e.get("surfaces", {}).get("cli"), dict):
            e["surfaces"]["cli"]["command"] = e["name"]
        if isinstance(e.get("surfaces", {}).get("mcp"), dict):
            e["surfaces"]["mcp"]["tool"] = e["name"]
        entries.append(e)
    doc = copy.deepcopy(base)
    doc["entries"] = entries
    # 仅用于投影函数计时；不把合成文档写成文件。
    return doc


def _p95(xs: list[float]) -> float:
    return statistics.quantiles(xs, n=20, method="inclusive")[18] if len(xs) >= 2 else xs[0]


def run(times: int = 9) -> dict:
    doc = synthetic_doc()
    sample_input = {"name": "bench-0000"}
    sample_schema = doc["entries"][0]["input_schema"]
    cases = {}

    def measure(label, fn):
        samples = []
        for _ in range(times):
            gc.collect()
            t0 = time.perf_counter()
            fn()
            samples.append((time.perf_counter() - t0) * 1000.0)
        cases[label] = {
            "median_ms": round(statistics.median(samples), 3),
            "p95_ms": round(_p95(samples), 3),
            "samples": times,
        }

    measure("registry_json_1000", lambda: nc.render(doc))
    measure("cli_help_1000", lambda: nc.help_module_text(doc))
    measure("mcp_tools_1000", lambda: nc.mcp_payload(doc))
    measure("tui_catalog_1000", lambda: nc.tui_catalog_text(doc))
    measure("validate_instance_once", lambda: validate_instance(sample_input, sample_schema))
    return {
        "schema": "nf-capability-bench/1",
        "entries": len(doc["entries"]),
        "times": times,
        "cases": cases,
        "budget_note": "内部预算：1k cap list --json p95 <= 200ms；全量 --check p95 <= 1s；"
                       "单卡渲染 p95 <= 100ms。本脚本只测纯函数，不含核心子进程启动。",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--times", type=int, default=9)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    out = run(max(1, args.times))
    print(json.dumps(out, ensure_ascii=False, indent=2) if args.json
          else json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
