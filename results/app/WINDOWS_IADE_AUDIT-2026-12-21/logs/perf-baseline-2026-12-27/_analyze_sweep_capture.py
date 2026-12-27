import json, glob
base=json.load(open('results/app/perf-gate/BASELINE.json',encoding='utf-8'))
sweep=[cid for cid,v in base['checks'].items() if v.get('provisional') and 'perf-assert-sweep' in v.get('source','')]
orig=[cid for cid,v in base['checks'].items() if v.get('provisional') and 'perf-assert-sweep' not in v.get('source','')]
print('sweep total',len(sweep),'orig',len(orig))
recs={}
for f in ['results/app/perf-gate/capture-sweep-2026-12-27-p1.jsonl','results/app/perf-gate/capture-sweep-2026-12-27-rest.jsonl']:
    for l in open(f,encoding='utf-8'):
        if l.strip():
            r=json.loads(l)
            recs[r['check_id']]=r
missing=[c for c in sweep if c not in recs]
noisy=[c for c in sweep if c in recs and recs[c]['env_noisy']]
quiet=[c for c in sweep if c in recs and not recs[c]['env_noisy']]
print('sweep recs',len([c for c in sweep if c in recs]),'quiet',len(quiet),'noisy',len(noisy),'missing',len(missing))
print('NOISY:')
for c in noisy:
    r=recs[c]
    e=r['environments'][0]
    print(' ',c,'reasons=',r['env_noise_reasons'],'busy=',e.get('cpu_busy_pct'),'pyratio=',e.get('python_cpu_ratio'),'spawnratio=',e.get('core_spawn_ratio'),'measured=',r['measured_ms'])
print('MISSING:',missing)
m=json.load(open('results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-baseline-2026-12-27/_sweep_test_nodes.json'))
need=set(noisy+missing)
for node,ids in m['nodes'].items():
    hit=[i for i in ids if i in need]
    if hit: print('NODE',node,'->',hit)
print('orig quiet3 status:')
origrecs={}
for f in sorted(glob.glob('results/app/perf-gate/capture-quiet3-2026-12-27-*.jsonl')):
    for l in open(f,encoding='utf-8'):
        r=json.loads(l)
        if r['check_id'] in orig:
            origrecs.setdefault(r['check_id'],[]).append((f.split('-')[-1],r['env_noisy'],r['measured_ms']))
for c in orig: print(' ',c, origrecs.get(c))
