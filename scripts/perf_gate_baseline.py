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
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "app" / "tests"
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

import perf_gate as pg  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--capture", default=str(pg.GATE_DIR / "capture.jsonl"))
    ap.add_argument("--from-references", default=None,
                    help="documented quiet-reference JSON (fallback when no quiet window exists)")
    ap.add_argument("--out", default=str(pg.BASELINE_PATH))
    ap.add_argument("--allow-noisy", action="store_true",
                    help="build anyway from a busy capture (evidence only; NOT a quiet reference)")
    args = ap.parse_args(argv)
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
    raise SystemExit(main())
