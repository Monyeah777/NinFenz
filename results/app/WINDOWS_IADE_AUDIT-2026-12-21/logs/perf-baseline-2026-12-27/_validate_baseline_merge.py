import json, subprocess, sys, statistics, hashlib
from pathlib import Path
ROOT = Path(__file__).resolve()
while not (ROOT / 'results' / 'app' / 'perf-gate' / 'BASELINE.json').exists():
    ROOT = ROOT.parent
GATE = ROOT / 'results' / 'app' / 'perf-gate'
sys.path.insert(0, str(ROOT / 'app' / 'tests'))
import perf_gate as pg
orig = json.loads(subprocess.run(['git','show','HEAD:results/app/perf-gate/BASELINE.json'], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', check=True).stdout)
bp = GATE / 'BASELINE.json'
new = json.loads(bp.read_text(encoding='utf-8'))
exp_accepted = ['v6_30.projection_impact.p95','v6_34.template_list.p95','v6_35.spec_list.p95','v7_24.q13_shared_block_20_rounds.sum','v7_27.views20_create_run_verify_pin.sum']
assert list(new['checks']) == list(orig['checks'])
changed = [cid for cid in orig['checks'] if new['checks'][cid] != orig['checks'][cid]]
assert set(changed) == set(exp_accepted) and len(changed) == 5, changed
for cid, c in new['checks'].items():
    o = orig['checks'][cid]
    assert c['budget_ms'] == o['budget_ms'], cid
    assert c['metric'] == o['metric'], cid
    assert isinstance(c['baseline_ms'], (int,float)) and c['baseline_ms'] > 0, cid
    assert isinstance(c['relative_limit'], (int,float)) and c['relative_limit'] > 0, cid
acc = [json.loads(l) for l in (GATE / 'capture-accepted-quiet-2026-12-27.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()]
assert sorted(r['check_id'] for r in acc) == sorted(exp_accepted)
for r in acc:
    c = new['checks'][r['check_id']]
    assert r['env_noisy'] is False and all(e['noisy'] is False for e in r['environments']) and r['environments'], r['check_id']
    assert r['rounds'] == 1 and len(r['round_metrics_ms']) == 1
    assert c['baseline_ms'] == round(statistics.median(r['round_metrics_ms']), 4)
    assert c['capture_rounds_ms'] == [round(x, 4) for x in r['round_metrics_ms']]
    assert c['capture_rounds'] == 1 and c['captured_at'] == r['recorded_at'] or c['captured_at'] == r.get('recorded_at')
    assert 'provisional' not in c and c['budget_ms'] == r['budget_ms'] and c['metric'] == r['metric']
    assert c['baseline_ms'] <= c['budget_ms']
    print('QUIET-OK', r['check_id'], 'baseline_ms=', c['baseline_ms'], 'budget_ms=', c['budget_ms'], 'relative_limit=', c['relative_limit'], 'rounds=', c['capture_rounds_ms'])
rem = new['capture']['provisional']
assert rem == sorted(cid for cid,c in new['checks'].items() if c.get('provisional') is True)
assert new['capture']['mode'] == 'quiet-reference-sources+quiet-capture' and new['capture']['checks'] == 63 and new['capture']['records'] == 5
assert new['thresholds'] == orig['thresholds'] and new['calibration'] == orig['calibration']
assert new['host'] == orig['host'] and new['created_at'] == orig['created_at']
assert len(rem) == 11 and set(orig['capture']['provisional']) - set(exp_accepted) == set(rem)
for cid in rem:
    assert new['checks'][cid] == orig['checks'][cid], cid
doc = pg.load_baseline()
assert doc['checks'] == new['checks']
specs = [pg.CheckSpec(id=cid, budget_ms=c['budget_ms'], metric=c['metric']) for cid,c in doc['checks'].items()]
res = pg.measure(lambda: [1.0], specs, baseline=doc, persist=False, max_rounds=1, env_provider=lambda r: {'noisy': False})
assert len(res) == 63 and all(r.verdict == 'ok' for r in res), [(r.check_id, r.verdict) for r in res if r.verdict != 'ok']
print('VALIDATION OK: checks=', len(new['checks']), 'changed=', len(changed), 'provisional=', len(rem), 'config-load via perf_gate.measure OK for all 63')
print('sha256(BASELINE.json)=', hashlib.sha256(bp.read_bytes()).hexdigest())
print('sha256(accepted capture)=', hashlib.sha256((GATE / 'capture-accepted-quiet-2026-12-27.jsonl').read_bytes()).hexdigest())
print('remaining_provisional:', rem)
