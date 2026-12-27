import json, glob, os
GATE='results/app/perf-gate/'
prov=set(json.loads(open(GATE+'BASELINE.json',encoding='utf-8').read())['capture']['provisional'])
orig=['v6_19.reference_impact.max','v6_23.digest_sha.avg','v6_30.digest_recompute.min','v6_30.projection_impact.p95','v6_30.projection_reproject.sum','v6_34.template_list.p95','v6_34.template_start.p95','v6_35.preview_40.p95','v6_35.spec_list.p95','v6_67.timeout_kill.elapsed','v7_20.cli_main_flow.sum','v7_20.engine_15_rounds.sum','v7_24.q13_shared_block_20_rounds.sum','v7_27.verify_20_views.sum','v7_27.views20_create_run_verify_pin.sum','v7_27.views20_run.sum']
files=['capture-REJECTED-noisy-2026-12-27T1039.jsonl','capture-REJECTED-noisy-2026-12-27T1044-v6_30.jsonl','capture-quiet-2026-12-27-v6_67.jsonl','capture-quiet-2026-12-27-v6_34.jsonl','capture-quiet-2026-12-27-v6_35.jsonl','capture-quiet-2026-12-27-v6_30-r1.jsonl','capture-quiet-2026-12-27-v7_27-r1.jsonl','capture-quiet-2026-12-27-v6_19-r1.jsonl','capture-quiet-2026-12-27-v6_23-r1.jsonl','capture-quiet-2026-12-27-v7_20-r1.jsonl','capture-quiet-2026-12-27-v7_24-r1.jsonl','capture-quiet-2026-12-27-v7_24-r1b.jsonl','capture-quiet-2026-12-27-v7_24-r1c.jsonl','capture-quiet-2026-12-27-v6_67-r1b.jsonl']
for f in files:
    short=f.replace('capture-quiet-2026-12-27-','').replace('capture-REJECTED-noisy-2026-12-27','REJ').replace('.jsonl','')
    for l in open(GATE+f,encoding='utf-8'):
        if not l.strip(): continue
        r=json.loads(l)
        if r['check_id'] not in orig: continue
        envs=r['environments']
        st='ACCEPT' if not r['env_noisy'] and all(not e['noisy'] for e in envs) else 'REJECT'
        print(f"{short:32s} {st:6s} {r['check_id']:44s} rounds={r['rounds']} measured={r['measured_ms']} noisy={r['env_noisy']} reasons={r['env_noise_reasons']}")
        for e in envs:
            print(f"      round{e['round']} cap={e.get('captured_at')} busy={e.get('cpu_busy_pct')} py_ms={e.get('python_cpu_calibration_ms')} py_ratio={e.get('python_cpu_ratio')} spawn_ms={e.get('core_spawn_calibration_ms')} spawn_ratio={e.get('core_spawn_ratio')} cal={e.get('calibration_ratio')}")
print('--- accepted final entries ---')
doc=json.loads(open(GATE+'BASELINE.json',encoding='utf-8').read())
for cid in orig:
    c=doc['checks'][cid]
    print(cid, 'provisional=', c.get('provisional'), 'baseline_ms=',c['baseline_ms'],'budget=',c['budget_ms'],'rel=',c['relative_limit'],'rounds=',c.get('capture_rounds_ms'))
