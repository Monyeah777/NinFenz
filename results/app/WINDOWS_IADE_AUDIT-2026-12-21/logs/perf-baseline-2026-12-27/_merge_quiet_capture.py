import json, subprocess, sys, statistics, hashlib
from pathlib import Path
from datetime import datetime, timezone
ROOT = Path(__file__).resolve()
while not (ROOT / 'results' / 'app' / 'perf-gate' / 'BASELINE.json').exists():
    ROOT = ROOT.parent
GATE = ROOT / 'results' / 'app' / 'perf-gate'
sys.path.insert(0, str(ROOT / 'app' / 'tests'))
import perf_gate as pg

bp = GATE / 'BASELINE.json'
orig_text = subprocess.run(['git', 'show', 'HEAD:results/app/perf-gate/BASELINE.json'], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', check=True).stdout
orig = json.loads(orig_text)
doc = json.loads(bp.read_text(encoding='utf-8'))
assert doc == orig, 'worktree baseline differs from HEAD before merge'
prov0 = set(orig['capture']['provisional'])
assert prov0 == {k for k, v in orig['checks'].items() if v.get('provisional') is True}

attempt_files = [
    'capture-quiet-2026-12-27-v6_30-r1.jsonl',
    'capture-quiet-2026-12-27-v6_34.jsonl',
    'capture-quiet-2026-12-27-v6_35.jsonl',
    'capture-quiet-2026-12-27-v7_27-r1.jsonl',
    'capture-quiet-2026-12-27-v7_24-r1c.jsonl',
]
accepted = []
for name in attempt_files:
    for line in (GATE / name).read_text(encoding='utf-8').splitlines():
        if not line.strip(): continue
        rec = json.loads(line)
        envs = rec.get('environments') or []
        clean = (not rec.get('env_noisy')) and bool(envs) and all(not e.get('noisy') for e in envs)
        if rec['check_id'] in prov0 and clean:
            rec2 = dict(rec)
            rec2['_attempt_file'] = name
            accepted.append(rec2)
accepted.sort(key=lambda r: r['check_id'])
assert len(accepted) == 5, [r['check_id'] for r in accepted]
assert len({r['check_id'] for r in accepted}) == 5
for r in accepted:
    assert r['rounds'] == 1 and len(r['round_metrics_ms']) == 1

# canonical accepted-quiet capture evidence: only clean provisional-target records, verbatim fields
acc_path = GATE / 'capture-accepted-quiet-2026-12-27.jsonl'
with open(acc_path, 'w', encoding='utf-8', newline='\n') as fh:
    for r in accepted:
        r2 = {k: v for k, v in r.items() if k != '_attempt_file'}
        fh.write(json.dumps(r2, ensure_ascii=False, sort_keys=True) + '\n')

# derive baseline_ms / relative_limit with the canonical builder from the accepted quiet capture
preview = GATE / '_builder_preview_accepted.json'
built = pg.build_baseline_from_capture(acc_path, preview)
assert len(built['checks']) == 5

for r in accepted:
    cid = r['check_id']
    old = doc['checks'][cid]
    new = built['checks'][cid]
    assert old.get('provisional') is True
    assert old['budget_ms'] == r['budget_ms'] == new['budget_ms'], cid
    assert old['metric'].lower() == r['metric'].lower() == new['metric'].lower(), cid
    e = r['environments'][0]
    entry = {
        'metric': new['metric'],
        'budget_ms': new['budget_ms'],
        'baseline_ms': new['baseline_ms'],
        'relative_limit': new['relative_limit'],
        'capture_rounds_ms': new['capture_rounds_ms'],
        'capture_rounds': new['capture_rounds'],
        'captured_at': new['captured_at'],
        'source': (f"quiet capture {r['recorded_at']} via NF_PERF_GATE_CAPTURE ({r['_attempt_file']}); "
                   f"preflight env_noisy=false cpu_busy_pct={e.get('cpu_busy_pct')} "
                   f"python_cpu_ratio={e.get('python_cpu_ratio')} core_spawn_ratio={e.get('core_spawn_ratio')} "
                   f"python_cpu_ms={e.get('python_cpu_calibration_ms')} core_spawn_ms={e.get('core_spawn_calibration_ms')}"),
    }
    assert 'provisional' not in entry
    doc['checks'][cid] = entry

remaining = sorted(cid for cid, c in doc['checks'].items() if c.get('provisional'))
assert remaining == sorted(prov0 - {r['check_id'] for r in accepted})
assert len(remaining) == 11
for cid in remaining:
    assert doc['checks'][cid] == orig['checks'][cid], cid
for cid in doc['checks']:
    if cid not in prov0:
        assert doc['checks'][cid] == orig['checks'][cid], cid
assert doc['thresholds'] == orig['thresholds']
assert doc['calibration'] == orig['calibration']
assert len(doc['checks']) == 63

doc['updated_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
doc['note'] = orig['note'] + (
    ' Updated 2026-12-27 18:45-18:49 local: 5 of the 16 provisional entries were replaced by real quiet captures '
    '(NF_PERF_GATE_CAPTURE, single round each, preflight env_noisy=false; builder-derived median/spread). '
    '11 remain provisional because their capture preflights were marked noisy under sustained host load. '
    'All budgets, thresholds and calibration are unchanged; see results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-PERF-BASELINE-REPORT.md.')
doc['capture'] = {
    'mode': 'quiet-reference-sources+quiet-capture',
    'records': len(accepted),
    'checks': len(doc['checks']),
    'provisional': remaining,
    'quiet_capture': {
        'accepted_file': 'results/app/perf-gate/capture-accepted-quiet-2026-12-27.jsonl',
        'accepted_checks': [r['check_id'] for r in accepted],
        'rounds_per_check': 1,
        'all_preflight_noisy_false': True,
        'env': 'NF_PERF_GATE_CAPTURE=<accepted file>; NF_PERF_GATE_CAPTURE_ROUNDS=1; NF_PERF_GATE_ROUNDS=1',
        'rejected_attempts': [
            'capture-REJECTED-noisy-2026-12-27T1039.jsonl (9 tests, default 3 rounds; all 23 records noisy)',
            'capture-REJECTED-noisy-2026-12-27T1044-v6_30.jsonl (v6_30, default 3 rounds; all 3 records noisy)',
            'capture-quiet-2026-12-27-v6_67.jsonl (v6_67, round=1; noisy)',
            'capture-quiet-2026-12-27-v6_34.jsonl (v6_34, round=1; template_list quiet accepted, template_start noisy rejected)',
            'capture-quiet-2026-12-27-v6_35.jsonl (v6_35, round=1; spec_list quiet accepted, preview_40 noisy rejected)',
            'capture-quiet-2026-12-27-v6_30-r1.jsonl (v6_30, round=1; projection_impact quiet accepted, reproject+digest noisy rejected)',
            'capture-quiet-2026-12-27-v7_27-r1.jsonl (v7_27, round=1; create_run_verify_pin quiet accepted, views20_run+verify_20_views noisy rejected)',
            'capture-quiet-2026-12-27-v6_19-r1.jsonl (v6_19, round=1; noisy)',
            'capture-quiet-2026-12-27-v7_24-r1.jsonl (v7_24, round=1; noisy)',
            'capture-quiet-2026-12-27-v6_23-r1.jsonl (v6_23, round=1; target digest_sha.avg noisy)',
            'capture-quiet-2026-12-27-v7_20-r1.jsonl (v7_20, round=1; noisy)',
            'capture-quiet-2026-12-27-v7_24-r1b.jsonl (v7_24, round=1; noisy)',
            'capture-quiet-2026-12-27-v7_24-r1c.jsonl (v7_24, round=1; quiet accepted)',
            'capture-quiet-2026-12-27-v6_67-r1b.jsonl (v6_67, round=1; noisy)',
        ],
    },
}
bp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
print('merged; remaining provisional:', len(remaining))
for cid in [r['check_id'] for r in accepted]:
    c = doc['checks'][cid]
    print(cid, 'baseline_ms=', c['baseline_ms'], 'relative_limit=', c['relative_limit'], 'rounds=', c['capture_rounds_ms'])
print('sha256', hashlib.sha256(bp.read_bytes()).hexdigest())
