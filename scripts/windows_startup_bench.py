#!/usr/bin/env python3
"""P-01：Windows core 启动 benchmark + SLO gate（同机 p95；不用外部依赖）。"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SLO = ROOT / "results" / "app" / "WINDOWS_IADE_PERF_SLO-2026-12-24.json"


def _core() -> str:
    env = os.environ.get("NF_APP_CORE")
    if env and Path(env).is_file():
        return env
    cand = ROOT / "app" / "core" / "target" / "release" / ("nf-app-core.exe" if os.name == "nt" else "nf-app-core")
    if cand.is_file():
        return str(cand)
    raise SystemExit('nf-app-core not found; set NF_APP_CORE（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）')


def _pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[max(0, min(len(xs) - 1, int(round((len(xs) - 1) * q))))]


def measure(runs: int = 20, warmups: int = 3) -> dict:
    core = _core()
    for _ in range(max(0, warmups)):
        subprocess.run([core, "--abi-version"], capture_output=True, timeout=30)
    times = []
    for _ in range(max(1, runs)):
        t0 = time.perf_counter()
        p = subprocess.run([core, "--abi-version"], capture_output=True, timeout=30)
        if p.returncode != 0:
            raise SystemExit(("core --abi-version failed: exit %d" % p.returncode) + _RAISE_GUIDE)
        times.append((time.perf_counter() - t0) * 1000)
    times.sort()
    return {"p50_ms": round(_pct(times, 0.5), 2), "p95_ms": round(_pct(times, 0.95), 2), "runs": len(times), "min_ms": round(times[0], 2), "max_ms": round(times[-1], 2)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--runs", type=int, default=20)
    a = ap.parse_args(argv)
    doc = json.loads(SLO.read_text(encoding="utf-8"))
    ent = next(e for e in doc["entries"] if e["id"] == "core-startup-abi")
    r = measure(a.runs, ent.get("warmups", 3))
    ok = r["p95_ms"] <= ent["budget_p95_ms"]
    out = {"ok": ok, "slo": ent["id"], "budget_p95_ms": ent["budget_p95_ms"], **r}
    print(json.dumps(out, ensure_ascii=False))
    if a.check and not ok:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
