"""I-01: perf.json producer + consumer for StartupDiag core-op diagnostics.

The producer reads the same NDJSON records the diagnostics bundle ships (`stage == "core_op"`)
and writes `nf-windows-perf/1`.  The consumer re-derives the document from that same source and
compares it semantically (ignoring `generated_at`), so a hand-edited/stale perf.json fails.

Usage:
  python scripts/windows_perf_json.py --diag <ndjson|dir|zip> --out perf.json
  python scripts/windows_perf_json.py --diag <ndjson|dir|zip> --check perf.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

_SRC_DIR = Path(__file__).resolve().parents[1] / "desktop" / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from core import atomic_write  # noqa: E402

SCHEMA = "nf-windows-perf/1"
PERCENTILE_METHOD = "nearest-rank"


def _ndjson_texts(diag: Path) -> Iterator[str]:
    if diag.is_dir():
        logs = diag / "logs" if (diag / "logs").is_dir() else diag
        files = sorted(logs.glob("startup-*.ndjson"))
        if not files:
            files = sorted(logs.glob("*.ndjson"))
        for path in files:
            yield path.read_text(encoding="utf-8", errors="replace")
        return
    if diag.suffix.lower() == ".zip":
        with zipfile.ZipFile(diag) as archive:
            names = sorted(n for n in archive.namelist() if n.startswith("logs/") and n.endswith(".ndjson"))
            for name in names:
                yield archive.read(name).decode("utf-8", errors="replace")
        return
    yield diag.read_text(encoding="utf-8", errors="replace")


def _samples(diag: Path) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    for text in _ndjson_texts(diag):
        for line_no, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f'invalid JSON in diagnostics at line {line_no}: {exc}（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）') from exc
            if event.get("stage") != "core_op":
                continue
            op = str(event.get("op") or event.get("name") or "")
            error_code = event.get("error_code", event.get("errorCode", ""))
            samples.append({
                "op_id": str(event.get("op_id") or ""),
                "op": op,
                "name": op,
                "duration_ms": round(float(event.get("duration_ms", 0)), 3),
                "ok": bool(event.get("ok", False)),
                "error_code": str(error_code or ""),
                "exit": int(event.get("exit", 0) or 0),
                "run": str(event.get("runId") or event.get("run") or ""),
                "session": str(event.get("sessionId") or event.get("session") or ""),
            })
    samples.sort(key=lambda s: (s["op_id"], s["op"]))
    return samples


def _percentile(sorted_values: list[float], percentile: float) -> float:
    if not sorted_values:
        return 0
    rank = math.ceil(percentile * len(sorted_values))
    rank = max(1, min(rank, len(sorted_values)))
    return round(sorted_values[rank - 1], 3)


def _operations(samples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for sample in samples:
        grouped.setdefault(sample["op"], []).append(sample)
    operations: list[dict[str, Any]] = []
    for op in sorted(grouped):
        items = grouped[op]
        durations = sorted(s["duration_ms"] for s in items)
        operations.append({
            "op": op,
            "name": op,
            "count": len(items),
            "ok": sum(1 for s in items if s["ok"]),
            "failed": sum(1 for s in items if not s["ok"]),
            "p50_ms": _percentile(durations, 0.50),
            "p95_ms": _percentile(durations, 0.95),
            "max_ms": round(durations[-1], 3) if durations else 0,
            "total_ms": round(sum(durations), 3),
            "error_codes": sorted({s["error_code"] for s in items if s["error_code"]}),
        })
    return operations


def _single(values: set[str]) -> str:
    if not values:
        return ""
    return next(iter(values)) if len(values) == 1 else "mixed"


def build(diag: Path, generated_at: str | None = None) -> dict[str, Any]:
    samples = _samples(diag)
    runs = {s["run"] for s in samples if s["run"]}
    sessions = {s["session"] for s in samples if s["session"]}
    run = _single(runs)
    session = _single(sessions)
    return {
        "schema": SCHEMA,
        "source": "startup-diag",
        "generated_at": generated_at or datetime.now(timezone.utc).isoformat(),
        "boot": run,
        "run": run,
        "runId": run,
        "session": session,
        "sessionId": session,
        "sample_count": len(samples),
        "percentile_method": PERCENTILE_METHOD,
        "operations": _operations(samples),
        "samples": samples,
    }


COMPARE_KEYS = (
    "schema", "source", "boot", "run", "runId", "session", "sessionId", "sample_count",
    "percentile_method", "operations", "samples",
)


def compare(actual: dict[str, Any], expected: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    for key in COMPARE_KEYS:
        if actual.get(key) != expected.get(key):
            issues.append(key)
    return issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="I-01 perf.json producer/consumer for StartupDiag core-op events")
    parser.add_argument("--diag", required=True, help="diagnostics NDJSON file, diagnostics root dir, or bundle zip")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", help="write perf.json produced from --diag")
    mode.add_argument("--check", help="verify an existing perf.json against --diag (same source)")
    args = parser.parse_args(argv)
    try:
        diag = Path(args.diag)
        if not diag.exists():
            raise FileNotFoundError(str(diag))
        expected = build(diag)
        if args.out:
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            atomic_write.write_text(out, json.dumps(expected, ensure_ascii=False, indent=2) + "\n")
            print(json.dumps({"ok": True, "schema": SCHEMA, "out": str(out), "samples": expected["sample_count"]}, ensure_ascii=False))
            return 0
        actual = json.loads(Path(args.check).read_text(encoding="utf-8"))
        issues = compare(actual, expected)
        if issues:
            print("PERF CONSISTENCY: FAIL: " + ", ".join(issues))
            return 1
        print(f"PERF CONSISTENCY: ok ({expected['sample_count']} samples, schema {SCHEMA})")
        return 0
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print("PERF CONSISTENCY: ERROR: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
