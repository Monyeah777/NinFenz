#!/usr/bin/env python3
"""启动链 3.1 里程碑契约检查：顺序 + 关键阶段在场 + SLO 预算（读 StartupDiag NDJSON）。

用法: python app/windows/check_startup_trace.py [startup-*.ndjson]
"""
from __future__ import annotations
import json, sys
from datetime import datetime
from pathlib import Path

REQUIRED = ["app_ctor_begin", "app_ctor_end", "on_launched_begin", "activation_kind",
            "window_ctor_begin", "window_ctor_end", "window_activated", "first_frame",
            "orchestrator_begin", "core_ready", "ready"]
ORDER = ["app_ctor_begin", "app_ctor_end", "on_launched_begin", "window_activated", "first_frame", "ready"]
BUDGET = {"T1_ms": 250, "T2_ms": 800, "T4_ms": 2000}


def pick() -> Path:
    root = Path(__file__).resolve().parents[2] / ".nf-logs" / "startup-bench"
    files = sorted(root.rglob("startup-*.ndjson"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        raise SystemExit("no startup trace found")
    return files[0]


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else pick()
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    if not rows:
        print("FAIL empty trace"); return 1
    start = max(i for i, r in enumerate(rows) if r.get("stage") == "app_ctor_begin")
    rows = rows[start:]
    by = {}
    for r in rows:
        by.setdefault(r.get("stage"), r)
    missing = [s for s in REQUIRED if s not in by]
    if missing:
        print("FAIL missing stages:", missing); return 1
    idx = {s: next(i for i, r in enumerate(rows) if r.get("stage") == s) for s in ORDER}
    bad = [(a, b) for a, b in zip(ORDER, ORDER[1:]) if idx[a] >= idx[b]]
    if bad:
        print("FAIL order:", bad); return 1
    def ts(s):
        return datetime.fromisoformat(by[s]["at"]).timestamp()
    t1 = (ts("window_activated") - ts("app_ctor_begin")) * 1000
    t2 = (ts("first_frame") - ts("app_ctor_begin")) * 1000
    t4 = (ts("ready") - ts("app_ctor_begin")) * 1000
    print(f"PASS {path.name}: T1={t1:.0f}ms T2={t2:.0f}ms T4={t4:.0f}ms")
    over = [k for k, v in zip(("T1_ms", "T2_ms", "T4_ms"), (t1, t2, t4)) if v > BUDGET[k]]
    if over:
        print("SLO FAIL:", over); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
