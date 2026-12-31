#!/usr/bin/env python3
"""Build results/app/perf-gate/BASELINE.json from a quiet capture run.

Preferred (fresh quiet capture, PowerShell):
  $env:NF_PERF_GATE_CAPTURE = "results/app/perf-gate/capture.jsonl"
  python -m pytest app/tests/test_v6_30_e2e.py::<perf test> ... -q
  Remove-Item Env:NF_PERF_GATE_CAPTURE
  python scripts/perf_gate_baseline.py

Fallback when no quiet window is available (documented quiet numbers):
  python scripts/perf_gate_baseline.py --from-references results/app/perf-gate/QUIET_REFERENCES.json

The capture is a JSONL written by app/tests/perf_gate.py; it records every round,
every preflight snapshot and the per-round metric. The builder writes the median
round metric as baseline_ms and derives relative_limit from the captured spread.
A capture with any noisy preflight round is rejected unless --allow-noisy (evidence
only; never a quiet reference).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parents[1] / "desktop" / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))
from core import atomic_write  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "app" / "tests"
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

try:
    import perf_gate as pg  # noqa: E402
except ImportError:
    print("✗ 缺 app/tests/perf_gate.py（修复指引：恢复 app/tests/perf_gate.py 后重跑）", file=sys.stderr)
    raise SystemExit(2)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--capture", default=str(pg.GATE_DIR / "capture.jsonl"))
    ap.add_argument("--from-references", default=None,
                    help="documented quiet-reference JSON (fallback when no quiet window exists)")
    ap.add_argument("--out", default=str(pg.BASELINE_PATH))
    ap.add_argument("--allow-noisy", action="store_true",
                    help="build anyway from a busy capture (evidence only; NOT a quiet reference)")
    ap.add_argument("--refresh-calibration", action="store_true",
                    help="only refresh the calibration block of --out from warmed steady-state snapshots (checks untouched)")
    ap.add_argument("--calibration-snapshots", type=int, default=5,
                    help="number of warmed snapshot_environment() samples for --refresh-calibration")
    args = ap.parse_args(argv)
    if args.refresh_calibration:
        out = Path(args.out)
        doc = json.loads(out.read_text(encoding="utf-8"))
        n = max(1, int(args.calibration_snapshots))
        snaps = [pg.snapshot_environment(doc) for _ in range(n)]
        cpu_vals = [float(s["python_cpu_calibration_ms"]) for s in snaps]
        spawn_vals = [float(s["core_spawn_calibration_ms"]) for s in snaps
                      if s.get("core_spawn_calibration_ms") is not None]
        old = doc.get("calibration") or {}
        doc["calibration"] = {
            **old,
            "method": (
                f"{pg._CPU_CALIB_ITERS} SHA-256 of a fixed JSON blob (pure Python), warmed "
                f"{pg._CPU_CALIB_WARMUP_S}s in-process steady state then median of {pg._CPU_CALIB_SAMPLES} "
                f"samples per snapshot; median of {n} preflight snapshots; core_spawn = median of "
                f"{n} snapshots of median {pg._CORE_SPAWN_RUNS} nf-app-core canonical spawns"),
            "python_cpu_ms": round(float(statistics.median(cpu_vals)), 4),
            "core_spawn_ms": (round(float(statistics.median(spawn_vals)), 4) if spawn_vals else old.get("core_spawn_ms")),
            "source": (
                f"perf_gate.snapshot_environment warmed steady state {pg._iso()}: "
                f"python_cpu_calibration_ms={cpu_vals}; core_spawn_calibration_ms={spawn_vals}; "
                f"warmup_s={pg._CPU_CALIB_WARMUP_S}; thresholds/budgets/checks untouched"),
            "warmed": {"warmup_s": pg._CPU_CALIB_WARMUP_S, "snapshots": n,
                       "python_cpu_calibration_ms": cpu_vals,
                       "core_spawn_calibration_ms": spawn_vals},
        }
        doc["updated_at"] = pg._iso()
        atomic_write.write_text(out, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        print(f"calibration refreshed (checks untouched): {out}")
        print(f"  python_cpu_ms={doc['calibration']['python_cpu_ms']} core_spawn_ms={doc['calibration']['core_spawn_ms']} "
              f"checks={len(doc.get('checks', {}))}")
        return 0
    if args.from_references:
        refs = json.loads(Path(args.from_references).read_text(encoding="utf-8"))
        doc = pg.build_baseline_from_references(refs, args.out)
        print(f"baseline written from quiet-reference sources: {args.out}")
    else:
        doc = pg.build_baseline_from_capture(args.capture, args.out, allow_noisy=args.allow_noisy)
        print(f"baseline written: {args.out}")
    print(f"checks: {len(doc['checks'])}  calibration: python_cpu={doc['calibration']['python_cpu_ms']}ms "
          f"core_spawn={doc['calibration']['core_spawn_ms']}ms")
    provisional = [cid for cid, c in sorted(doc["checks"].items()) if c.get("provisional")]
    for cid, c in sorted(doc["checks"].items()):
        tag = " PROVISIONAL" if c.get("provisional") else ""
        extra = f" source={c.get('source', '')[:90]}" if c.get("source") else ""
        print(f"  {cid:44s} budget={c['budget_ms']:>8} baseline={c['baseline_ms']:>10} "
              f"rel_limit={c['relative_limit']}{tag}{extra}")
    if provisional:
        print(f"WARN {len(provisional)} provisional budget-as-reference entries: replace via a quiet capture when possible")
    if doc.get("capture", {}).get("duplicates_last_wins"):
        print("WARN duplicate capture records (last wins): " + ", ".join(doc["capture"]["duplicates_last_wins"]))
    return 0


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
