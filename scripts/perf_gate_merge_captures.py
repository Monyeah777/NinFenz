#!/usr/bin/env python3
"""Merge clean quiet-capture records into results/app/perf-gate/BASELINE.json.

Only entries that are currently provisional are replaced. A record is adopted only
when the gate marked it env_noisy=false for its single/available rounds and every
preflight environment is noisy=false; budgets never change. baseline_ms and
relative_limit follow perf_gate.build_baseline_from_capture semantics
(median of the captured round metrics; max(1.25, worst/baseline*1.15)).
"""
from __future__ import annotations

import argparse
import glob as globmod
import hashlib
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parents[1] / "desktop" / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))
from core import atomic_write  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / 'app' / 'tests'
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))
try:
    import perf_gate as pg  # noqa: E402
except ImportError:
    print("✗ 缺 app/tests/perf_gate.py（修复指引：恢复 app/tests/perf_gate.py 后重跑）", file=sys.stderr)
    raise SystemExit(2)

REPORT = 'results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-PERF-BASELINE-REPORT.md'


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--baseline', default=str(pg.BASELINE_PATH))
    ap.add_argument('--capture', action='append', default=[], help='capture JSONL (repeatable, globs allowed) in preference order')
    ap.add_argument('--accepted-out', default=None, help='write verbatim adopted records to this JSONL')
    ap.add_argument('--manifest', default=None, help='optional JSON report of this merge')
    args = ap.parse_args(argv)

    bp = Path(args.baseline)
    doc = json.loads(bp.read_text(encoding='utf-8'))
    checks = doc['checks']
    provisional = {cid for cid, c in checks.items() if c.get('provisional') is True}
    cap = doc.setdefault('capture', {})
    files: list[str] = []
    for pat in args.capture:
        matched = sorted(globmod.glob(pat)) if any(ch in pat for ch in '*?[') else [pat]
        for m in matched:
            p = Path(m)
            if not p.is_absolute():
                p = (Path.cwd() / p).resolve()
            if str(p) not in files:
                files.append(str(p))
    if not files:
        ap.error('at least one --capture is required')

    accepted: list[dict] = []
    accepted_src: list[str] = []
    chosen_entry: dict[str, dict] = {}
    rejected: list[dict] = []
    seen_noisy: dict[str, int] = {}
    for f in files:
        for line in Path(f).read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            cid = rec.get('check_id')
            if cid not in provisional or cid in chosen_entry:
                continue
            envs = rec.get('environments') or []
            clean = bool(envs) and rec.get('env_noisy') is False and all(e.get('noisy') is False for e in envs)
            if not clean:
                seen_noisy[cid] = seen_noisy.get(cid, 0) + 1
                rejected.append({'check_id': cid, 'file': Path(f).name, 'measured_ms': rec.get('measured_ms'),
                                 'reasons': rec.get('env_noise_reasons') or []})
                continue
            old = checks[cid]
            if str(rec.get('metric', '')).lower() != str(old['metric']).lower():
                raise pg.PerfGateConfigError(f"{cid}: metric mismatch capture={rec.get('metric')} baseline={old['metric']}（修复指引：按报错说明修正输入或环境后重试）")
            if abs(float(rec['budget_ms']) - float(old['budget_ms'])) > 1e-6:
                raise pg.PerfGateConfigError(f"{cid}: budget mismatch capture={rec['budget_ms']} baseline={old['budget_ms']}（修复指引：按报错说明修正输入或环境后重试）")
            rms = [float(x) for x in (rec.get('round_metrics_ms') or [])]
            if not rms:
                raise pg.PerfGateConfigError(f'{cid}: clean capture record has no round metrics（修复指引：按报错说明修正输入或环境后重试）')
            baseline_ms = round(float(statistics.median(rms)), 4)
            worst = max(rms)
            spread_ratio = (worst / baseline_ms) if baseline_ms > 0 else 1.0
            rel = max(pg.DEFAULT_RELATIVE_LIMIT, round(spread_ratio * 1.15, 2))
            env = envs[0]
            src = (f"quiet capture {rec.get('recorded_at')} via NF_PERF_GATE_CAPTURE ({Path(f).name}); "
                   f"preflight env_noisy=false cpu_busy_pct={env.get('cpu_busy_pct')} "
                   f"python_cpu_ratio={env.get('python_cpu_ratio')} core_spawn_ratio={env.get('core_spawn_ratio')} "
                   f"python_cpu_ms={env.get('python_cpu_calibration_ms')} core_spawn_ms={env.get('core_spawn_calibration_ms')}")
            chosen_entry[cid] = {
                'metric': old['metric'],
                'budget_ms': old['budget_ms'],
                'baseline_ms': baseline_ms,
                'relative_limit': rel,
                'capture_rounds_ms': [round(x, 4) for x in rms],
                'capture_rounds': len(rms),
                'captured_at': rec.get('recorded_at'),
                'source': src,
            }
            accepted.append(rec)
            accepted_src.append(f)

    if not accepted:
        print('merge: no new clean records for currently provisional checks; baseline untouched')
        return 0

    for cid, entry in chosen_entry.items():
        checks[cid] = entry

    remaining = sorted(cid for cid, c in checks.items() if c.get('provisional') is True)
    cap['mode'] = 'quiet-reference-sources+quiet-capture'
    cap['checks'] = len(checks)
    cap['provisional'] = remaining
    qc = cap.setdefault('quiet_capture', {})
    all_quiet_capture = sorted(cid for cid, c in checks.items() if 'capture_rounds' in c and c.get('provisional') is not True)
    qc['accepted_checks'] = all_quiet_capture
    qc['rounds_per_check'] = 1
    qc['all_preflight_noisy_false'] = True
    qc.setdefault('env', 'NF_PERF_GATE_CAPTURE=<accepted file>; NF_PERF_GATE_CAPTURE_ROUNDS=1; NF_PERF_GATE_ROUNDS=1')
    prev_files = list(qc.get('accepted_files') or ([qc['accepted_file']] if qc.get('accepted_file') else []))
    if args.accepted_out:
        out = Path(args.accepted_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        atomic_write.write_text(out, ''.join(json.dumps(r, ensure_ascii=False, sort_keys=True) + '\n' for r in accepted))
        try:
            relout = str(out.resolve().relative_to(ROOT)).replace('\\', '/')
        except ValueError:
            relout = str(out)
        if relout not in prev_files:
            prev_files.append(relout)
        qc['accepted_file'] = prev_files[0]
        qc['accepted_files'] = prev_files
        out_sha = hashlib.sha256(out.read_bytes()).hexdigest()
    else:
        out_sha = None
    cap['records'] = len(all_quiet_capture)
    now = _iso()
    batches = list(qc.get('merged_batches') or [])
    batch = {'at': now, 'capture_files': [str(Path(x).name) for x in files],
             'accepted': len(accepted), 'accepted_checks': sorted(chosen_entry),
             'accepted_out': (qc.get('accepted_files') or [None])[-1] if args.accepted_out else None,
             'accepted_out_sha256': out_sha,
             'rejected_records_for_targets': len(rejected), 'still_provisional': len(remaining)}
    batches.append(batch)
    qc['merged_batches'] = batches
    qc['last_merge_at'] = now
    doc['updated_at'] = now

    # keep the original note + sweep provenance; replace the older round-1 update tail
    note = doc.get('note', '')
    marker = ' Updated 2026-12-27 18:45-18:49 local:'
    sweep_marker = ' Added 2026-12-27 by perf-assert-sweep'
    base = note.split(marker)[0]
    sweep_txt = ''
    if sweep_marker in note:
        sweep_txt = note[note.index(sweep_marker):]
    cal = doc.get('calibration', {})
    new_update = (f" Updated {now}: fixed the short process-start boost-window calibration artifact by warming CPU calibration "
                  f"({pg._CPU_CALIB_WARMUP_S}s, steady-state in-process) and re-recording the calibration reference "
                  f"(python_cpu_ms={cal.get('python_cpu_ms')}, core_spawn_ms={cal.get('core_spawn_ms')}); budgets and thresholds unchanged. "
                  f"{len(all_quiet_capture)} checks now carry measured quiet-capture baselines (each from a capture whose preflight env_noisy=false); "
                  f"{len(remaining)} provisional entries remain (unchanged nominal-budget references). See {REPORT}.")
    doc['note'] = base + sweep_txt + new_update

    atomic_write.write_text(bp, json.dumps(doc, ensure_ascii=False, indent=2) + '\n')
    print(f'merge: accepted {len(accepted)} provisional checks; quiet-capture baselines {len(all_quiet_capture)}; provisional remaining {len(remaining)}')
    for cid in sorted(chosen_entry):
        c = checks[cid]
        print(f'  {cid:52s} baseline_ms={c["baseline_ms"]} rel={c["relative_limit"]} budget={c["budget_ms"]}')
    if args.manifest:
        atomic_write.write_text(Path(args.manifest), json.dumps({
            'at': now, 'baseline': str(bp), 'baseline_sha256': hashlib.sha256(bp.read_bytes()).hexdigest(),
            'accepted': [{'check_id': cid, 'source_capture': Path(accepted_src[i]).name, 'entry': chosen_entry[cid]} for i, cid in enumerate(chosen_entry)],
            'rejected_for_targets': rejected, 'still_provisional': remaining, 'still_provisional_count': len(remaining),
        }, ensure_ascii=False, indent=2) + '\n')
    return 0


if __name__ == '__main__':
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
