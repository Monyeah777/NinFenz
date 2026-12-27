import json, sys
from pathlib import Path
p = Path(sys.argv[1])
recs = [json.loads(l) for l in p.read_text(encoding='utf-8').splitlines() if l.strip()]
print('records', len(recs))
for r in recs:
    envs = r.get('environments') or []
    print(f"{r['check_id']:48s} rounds={r['rounds']} metrics={r['round_metrics_ms']} measured={r['measured_ms']} budget={r['budget_ms']} env_noisy={r['env_noisy']} reasons={r['env_noise_reasons']} busy={[e.get('cpu_busy_pct') for e in envs]} cal={[e.get('calibration_ratio') for e in envs]}")
print('any_noisy_env', any(e.get('noisy') for r in recs for e in r.get('environments') or []))
print('max_busy', max([e.get('cpu_busy_pct') or 0 for r in recs for e in r.get('environments') or []] or [0]))
print('max_cal', max([e.get('calibration_ratio') or 0 for r in recs for e in r.get('environments') or []] or [0]))
