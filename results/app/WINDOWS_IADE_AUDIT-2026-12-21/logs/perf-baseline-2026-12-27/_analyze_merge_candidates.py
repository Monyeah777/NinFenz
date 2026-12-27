import json, glob, collections
base=json.load(open('results/app/perf-gate/BASELINE.json',encoding='utf-8'))
checks=base['checks']; prov=[c for c,v in checks.items() if v.get('provisional')]
files=['results/app/perf-gate/capture-sweep-2026-12-27-p1.jsonl','results/app/perf-gate/capture-sweep-2026-12-27-rest.jsonl','results/app/perf-gate/capture-sweep-2026-12-27-retry1.jsonl']+sorted(glob.glob('results/app/perf-gate/capture-quiet3-2026-12-27-*.jsonl'))
clean={}; allrecs={}
for f in files:
    for l in open(f,encoding='utf-8'):
        if not l.strip(): continue
        r=json.loads(l); cid=r['check_id']
        if cid not in prov: continue
        allrecs.setdefault(cid,[]).append(r)
        envs=r.get('environments') or []
        ok=(envs and r.get('env_noisy') is False and all(e.get('noisy') is False for e in envs))
        if ok and cid not in clean: clean[cid]=r
print('prov total',len(prov),'with clean record',len(clean),'missing',len(prov)-len(clean))
print('missing sample',[c for c in prov if c not in clean][:20])
verdicts=collections.Counter(clean[c].get('verdict') for c in clean)
print('verdicts of clean',verdicts)
over=[(c,clean[c]['measured_ms'],clean[c]['budget_ms'],clean[c].get('verdict'),clean[c]['environments'][0].get('cpu_busy_pct'),clean[c]['environments'][0].get('python_cpu_ratio'),clean[c]['environments'][0].get('core_spawn_ratio')) for c in clean if clean[c]['measured_ms']>clean[c]['budget_ms']]
print('measured > budget count',len(over))
for x in sorted(over,key=lambda x:-x[1]/x[2])[:60]: print(' OVER',x)
print('round counts',collections.Counter(clean[c].get('rounds') for c in clean))
print('sources sweep/orig',collections.Counter('sweep' if 'perf-assert-sweep' in checks[c].get('source','') else 'orig' for c in clean))
