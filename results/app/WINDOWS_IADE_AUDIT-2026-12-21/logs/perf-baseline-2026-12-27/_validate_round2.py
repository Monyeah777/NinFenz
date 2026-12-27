import json, subprocess, sys, hashlib, glob
from pathlib import Path
ROOT = Path(__file__).resolve()
while not (ROOT / 'results' / 'app' / 'perf-gate' / 'BASELINE.json').exists():
    ROOT = ROOT.parent
GATE = ROOT / 'results' / 'app' / 'perf-gate'
sys.path.insert(0, str(ROOT / 'app' / 'tests'))
import perf_gate as pg
head = subprocess.run(['git','show','HEAD:results/app/perf-gate/BASELINE.json'], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', check=True).stdout
bp = GATE / 'BASELINE.json'
cur = json.loads(bp.read_text(encoding='utf-8'))
headdoc = json.loads(head)
assert cur == headdoc, 'BASELINE.json differs from HEAD after round-2 retries (expected no change)'
checks = cur['checks']
prov = [k for k,v in checks.items() if v.get('provisional') is True]
print('checks', len(checks), 'provisional', len(prov))
assert len(checks) == 391 and len(prov) == 339 and sorted(cur['capture']['provisional']) == sorted(prov), (len(checks), len(prov), len(cur['capture']['provisional']))
accepted = {
 'v6_30.projection_impact.p95': 141.3336,
 'v6_34.template_list.p95': 68.6861,
 'v6_35.spec_list.p95': 90.8227,
 'v7_27.views20_create_run_verify_pin.sum': 5550.2924,
 'v7_24.q13_shared_block_20_rounds.sum': 8039.5601,
}
remaining = {
 'v6_19.reference_impact.max': (900.0, 900.0),
 'v6_23.digest_sha.avg': (20.0, 20.0),
 'v6_30.digest_recompute.min': (50.0, 50.0),
 'v6_30.projection_reproject.sum': (500.0, 500.0),
 'v6_34.template_start.p95': (300.0, 300.0),
 'v6_35.preview_40.p95': (200.0, 200.0),
 'v6_67.timeout_kill.elapsed': (3500.0, 3500.0),
 'v7_20.cli_main_flow.sum': (30000.0, 30000.0),
 'v7_20.engine_15_rounds.sum': (15000.0, 15000.0),
 'v7_27.verify_20_views.sum': (10000.0, 10000.0),
 'v7_27.views20_run.sum': (10000.0, 10000.0),
}
for k,v in accepted.items():
    c = checks[k]
    assert c['baseline_ms'] == v and 'provisional' not in c and c['capture_rounds'] == 1 and c['capture_rounds_ms'] == [v], k
for k,(b,budget) in remaining.items():
    c = checks[k]
    assert c.get('provisional') is True and c['baseline_ms'] == b == budget == c['budget_ms'] and c['relative_limit'] == 1.3, k
print('original 16 state OK: 5 accepted quiet baselines preserved, 11 still provisional with budget reference unchanged')
# round-2 records for the 11 targets: all rejected as noisy
targets = set(remaining)
seen = {}
for f in sorted(GATE.glob('capture-quiet2-2026-12-27-*.jsonl')):
    for line in f.read_text(encoding='utf-8').splitlines():
        if not line.strip(): continue
        r = json.loads(line)
        cid = r['check_id']
        if cid not in targets: continue
        envs = r['environments']
        assert r['env_noisy'] is True and any(e['noisy'] for e in envs), cid
        e = envs[0]
        seen.setdefault(cid, []).append((f.name, r['measured_ms'], e.get('cpu_busy_pct'), e.get('python_cpu_ratio'), e.get('core_spawn_ratio'), r['env_noise_reasons']))
assert set(seen) == targets, (targets - set(seen))
print('round-2 files:', len(list(GATE.glob('capture-quiet2-2026-12-27-*.jsonl'))))
for cid in sorted(targets):
    for rec in seen[cid]:
        print('ROUND2-REJECTED', cid, 'measured=', rec[1], 'busy=', rec[2], 'py_ratio=', rec[3], 'spawn_ratio=', rec[4], 'reasons=', rec[5], 'file=', rec[0])
print('ROUND2 accepted new targets: 0; all 11 targets remain provisional')
# current-file config load across all 391 baseline checks
doc = pg.load_baseline()
assert doc == cur
specs = [pg.CheckSpec(id=cid, budget_ms=c['budget_ms'], metric=c['metric']) for cid,c in doc['checks'].items()]
res = pg.measure(lambda: [1.0], specs, baseline=doc, persist=False, max_rounds=1, env_provider=lambda r: {'noisy': False})
bad = [(r.check_id, r.verdict) for r in res if r.verdict != 'ok']
assert len(res) == 391 and not bad, bad[:5]
print('VALIDATION OK: all 391 baseline checks load and pass CheckSpec resolution via perf_gate.measure (synthetic 1.0ms config check only)')
print('BASELINE sha256', hashlib.sha256(bp.read_bytes()).hexdigest())
print('current HEAD', subprocess.run(['git','rev-parse','HEAD'], cwd=ROOT, capture_output=True, text=True).stdout.strip())
