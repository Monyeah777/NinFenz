import json, subprocess, sys, statistics, hashlib
from pathlib import Path
ROOT = Path(__file__).resolve()
while not (ROOT / 'results' / 'app' / 'perf-gate' / 'BASELINE.json').exists(): ROOT = ROOT.parent
GATE = ROOT / 'results' / 'app' / 'perf-gate'
sys.path.insert(0, str(ROOT / 'app' / 'tests'))
import perf_gate as pg
head_txt = subprocess.run(['git','show','HEAD:results/app/perf-gate/BASELINE.json'], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', check=True).stdout
head = json.loads(head_txt)
bp = GATE / 'BASELINE.json'
cur = json.loads(bp.read_text(encoding='utf-8'))
checks, old = cur['checks'], head['checks']
assert list(checks) == list(old) and len(checks) == 391
assert cur['thresholds'] == head['thresholds'] and cur['host'] == head['host'] and cur['schema'] == head['schema'] and cur['created_at'] == head['created_at'] and cur.get('sweep') == head.get('sweep')
print('budgets/metrics unchanged:', all(checks[c]['budget_ms']==old[c]['budget_ms'] and checks[c]['metric']==old[c]['metric'] for c in checks), 'checks', len(checks))
prov_head=[c for c,v in old.items() if v.get('provisional')]
nonprov_head=[c for c in old if c not in prov_head]
assert len(prov_head)==339 and len(nonprov_head)==52
assert all(not checks[c].get('provisional') for c in checks)
assert cur['capture']['provisional']==[] and cur['capture']['checks']==391 and cur['capture']['records']==344
for c in nonprov_head:
    assert checks[c]==old[c], ('non-provisional HEAD entry changed', c)
print('52 HEAD non-provisional entries unchanged; 339 HEAD provisional entries now quiet-capture baselines')
for c in prov_head:
    e=checks[c]
    assert 'provisional' not in e and e['baseline_ms']>0 and e['capture_rounds']==1 and len(e['capture_rounds_ms'])==1 and e.get('captured_at') and e.get('source','').startswith('quiet capture'), c
    assert e['budget_ms']==old[c]['budget_ms'] and e['metric']==old[c]['metric'], c
acc=[json.loads(l) for l in (GATE/'capture-accepted-quiet-2026-12-27-warmed.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()]
assert len(acc)==339 and {r['check_id'] for r in acc}==set(prov_head)
for r in acc:
    cid=r['check_id']; e=checks[cid]; envs=r['environments']
    assert envs and r['env_noisy'] is False and all(x.get('noisy') is False for x in envs), cid
    rms=[float(x) for x in r['round_metrics_ms']]
    assert e['baseline_ms']==round(float(statistics.median(rms)),4), cid
    assert e['capture_rounds_ms']==[round(x,4) for x in rms] and e['capture_rounds']==len(rms), cid
    assert e['relative_limit']==max(1.25, round(max(rms)/e['baseline_ms']*1.15,2)), cid
print('accepted warm capture records validated:', len(acc))
over=[(c,checks[c]['measured_ms'] if 'measured_ms' in checks[c] else checks[c]['baseline_ms'],checks[c]['budget_ms']) for c in prov_head if checks[c]['baseline_ms']>checks[c]['budget_ms']]
print('baseline_ms > budget_ms:', len(over), over)
assert len(over)==1 and over[0][0]=='v7_20.engine_15_rounds.sum'
qc=cur['capture']['quiet_capture']
captured=sorted(c for c,e in checks.items() if 'capture_rounds_ms' in e and not e.get('provisional'))
assert sorted(qc['accepted_checks'])==captured and len(captured)==344, (len(captured), len(qc['accepted_checks']))
print('quiet_capture accepted_checks:', len(qc['accepted_checks']), 'files', qc.get('accepted_files'))
print('calibration:', {k:cur['calibration'].get(k) for k in ('python_cpu_ms','core_spawn_ms')}, 'thresholds changed?', cur['thresholds'] != head['thresholds'])
doc=pg.load_baseline()
assert doc==cur
specs=[pg.CheckSpec(id=cid,budget_ms=c['budget_ms'],metric=c['metric']) for cid,c in doc['checks'].items()]
res=pg.measure(lambda:[1.0], specs, baseline=doc, persist=False, max_rounds=1, env_provider=lambda r:{'noisy':False})
assert len(res)==391 and all(r.verdict=='ok' for r in res)
print('VALIDATION OK: 391/391 check specs resolve; all provisional cleared; sha256', hashlib.sha256(bp.read_bytes()).hexdigest())
print('accepted capture sha256', hashlib.sha256((GATE/'capture-accepted-quiet-2026-12-27-warmed.jsonl').read_bytes()).hexdigest())
print('current HEAD', subprocess.run(['git','rev-parse','HEAD'],cwd=ROOT,capture_output=True,text=True).stdout.strip())
