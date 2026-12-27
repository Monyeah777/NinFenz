import json
d=json.load(open('results/app/perf-gate/BASELINE.json',encoding='utf-8'))
ours=['v6_19.reference_impact.max','v6_23.digest_sha.avg','v6_30.digest_recompute.min','v6_30.projection_reproject.sum','v6_34.template_start.p95','v6_35.preview_40.p95','v6_67.timeout_kill.elapsed','v7_20.cli_main_flow.sum','v7_20.engine_15_rounds.sum','v7_27.verify_20_views.sum','v7_27.views20_run.sum']
print('NOTE:', d.get('note','')[:500], '...')
print('SWEEP:', json.dumps(d.get('sweep'), ensure_ascii=False)[:1500])
for k in ours:
    print(k, '=>', json.dumps(d['checks'].get(k), ensure_ascii=False))
print('sample non-ours provisional:')
n=0
for k,v in d['checks'].items():
    if v.get('provisional') and k not in ours:
        print(' ', k, '=>', json.dumps(v, ensure_ascii=False)[:300]); n+=1
        if n>=3: break
prov=[k for k,v in d['checks'].items() if v.get('provisional')]
print('total provisional', len(prov), 'first20', prov[:20])
print('our11 in prov', {k:(k in prov) for k in ours})
