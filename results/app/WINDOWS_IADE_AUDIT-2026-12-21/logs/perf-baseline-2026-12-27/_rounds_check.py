import json
for f in ['results/app/perf-gate/capture-REJECTED-noisy-2026-12-27T1039.jsonl','results/app/perf-gate/capture-REJECTED-noisy-2026-12-27T1044-v6_30.jsonl']:
    for l in open(f, encoding='utf-8'):
        r=json.loads(l)
        print(f.split('-')[-1], r['check_id'], 'rounds', r['rounds'])
