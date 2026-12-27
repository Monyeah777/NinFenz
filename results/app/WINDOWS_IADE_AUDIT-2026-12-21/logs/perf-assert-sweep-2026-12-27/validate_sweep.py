
import json, pathlib, ast, sys
sys.path.insert(0, 'app/tests')
import perf_gate as pg
LOGD=pathlib.Path('results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-assert-sweep-2026-12-27')
cur=json.loads(pathlib.Path('results/app/perf-gate/BASELINE.json').read_text(encoding='utf-8'))
pre=json.loads((LOGD/'baseline_before_sweep.json').read_text(encoding='utf-8'))
qr=json.loads(pathlib.Path('results/app/perf-gate/QUIET_REFERENCES.json').read_text(encoding='utf-8'))
qpre=json.loads((LOGD/'quiet_references_before_sweep.json').read_text(encoding='utf-8'))
# existing entries untouched
assert set(pre['checks']) <= set(cur['checks']) and len(cur['checks'])==391, (len(pre['checks']),len(cur['checks']))
for k,v in pre['checks'].items():
    assert cur['checks'][k]==v, 'changed existing '+k
    assert qr['checks'][k]==qpre['checks'][k], 'changed qr existing '+k
for key in ('schema','created_at','host','calibration','thresholds'):
    assert cur[key]==pre[key], key
assert len(cur['checks'])==391 and len(qr['checks'])==391
# new entries: provisional baseline = unchanged budget
new=[k for k in cur['checks'] if k not in pre['checks']]
assert len(new)==328
for k in new:
    e=cur['checks'][k]
    assert e['provisional'] is True and e['baseline_ms']==e['budget_ms'] and e['relative_limit']==1.3, k
    assert {kk:e[kk] for kk in ('metric','budget_ms','baseline_ms','relative_limit')} == {kk:qr['checks'][k][kk] for kk in ('metric','budget_ms','baseline_ms','relative_limit')}, k
assert cur['capture']['checks']==391
assert sorted(new)==cur['capture']['provisional'] or set(cur['capture']['provisional'])=={k for k,v in cur['checks'].items() if v.get('provisional')}
# every check_samples call matches baseline metric+budget
calls=[]
for p in sorted(pathlib.Path('app/tests').rglob('*.py')):
    src=p.read_text(encoding='utf-8')
    if 'check_samples(' not in src or p.name=='perf_gate.py': continue
    tree=ast.parse(src)
    for n in ast.walk(tree):
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='check_samples' and isinstance(n.func.value,ast.Name) and n.func.value.id=='perf_gate':
            cid=n.args[0].value; kw={k.arg:k.value for k in n.keywords}
            calls.append(cid)
            e=cur['checks'][cid]
            assert float(ast.literal_eval(kw['budget_ms']))==e['budget_ms'], cid
            assert ast.literal_eval(kw['metric'])==e['metric'], cid
assert len(calls)==328 and len(set(calls))==328
# plan entries match baseline budget/metric too
plan=json.loads((LOGD/'sweep_plan.json').read_text(encoding='utf-8'))
for pl in plan:
    e=cur['checks'][pl['check_id']]
    assert e['budget_ms']==pl['budget_ms'] and e['metric']==pl['metric'], pl['check_id']
# config resolution for all 380 via measure with synthetic env (no real timing)
import time
for k,e in cur['checks'].items():
    r=pg.measure(lambda:[e['budget_ms']*0.5],[{'id':k,'budget_ms':e['budget_ms'],'metric':e['metric']}], baseline=cur, env_provider=lambda n:{'noisy':False,'noise_reasons':[],'calibration_ratio':1.0}, persist=False)
    assert r[0].verdict=='ok', k
print('VALIDATION OK: checks 63->391 (+328), existing 63 intact, all configs resolve, all call budgets match')
print('provisional entries now', len(cur['capture']['provisional']))
print('new by file count:', len(set(c for c in calls)))