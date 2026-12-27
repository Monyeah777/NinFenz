
import json, pathlib, subprocess
LOGD=pathlib.Path('results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-assert-sweep-2026-12-27')
base=json.loads(pathlib.Path('results/app/perf-gate/BASELINE.json').read_text(encoding='utf-8'))
pre=json.loads((LOGD/'baseline_before_sweep.json').read_text(encoding='utf-8'))
newids=sorted(set(base['checks'])-set(pre['checks']))
wired=json.loads((LOGD/'audit_wired_files.json').read_text(encoding='utf-8'))
id2file={c['id']:w['file'] for w in wired for c in w['checks']}
latest={}
for p in pathlib.Path('results/app/perf-gate/sessions').glob('session-*.jsonl'):
    for line in p.read_text(encoding='utf-8',errors='replace').splitlines():
        try: rec=json.loads(line)
        except: continue
        cid=rec.get('check_id')
        if cid in newids: latest[cid]={'verdict':rec.get('verdict'),'measured_ms':rec.get('measured_ms'),'budget_ms':rec.get('budget_ms'),'rounds':rec.get('rounds'),'env_noisy':rec.get('env_noisy'),'ratio':rec.get('ratio'),'session':p.name,'file':id2file.get(cid)}
from collections import Counter
tally={'new_checks':len(newids),'recorded':len(latest),'verdicts':dict(Counter(v['verdict'] for v in latest.values())),'env_noisy':dict(Counter(str(v['env_noisy']) for v in latest.values())),'modules':sorted({v['file'] for v in latest.values()}),'checks':latest}
(LOGD/'verdict_tally.json').write_text(json.dumps(tally,ensure_ascii=False,indent=1),encoding='utf-8')
print('recorded',len(latest),'modules',len(tally['modules']),'verdicts',tally['verdicts'],'env_noisy',tally['env_noisy'])
# not applicable list
semantic=[
 {'file':'app/tests/test_integrity_lock.py','line':100,'assert':'0.15 <= elapsed < 3.0','reason':'lock timeout semantics: waiter timeout=0.18s must actually wait >=0.15s and return <3s; wait duration is the behavior under test, not throughput'},
 {'file':'app/tests/test_plugin_sandbox.py','line':409,'assert':"rec['duration_ms'] >= 250 and elapsed < 15",'reason':'infinite-loop sandbox kill: deliberate timeout=300ms; assertions are timeout/kill semantics'},
 {'file':'app/tests/test_v6_51_e2e.py','line':377,'assert':'dt < 4.0','reason':'local-model-check timeout_ms=250 must terminate promptly; timeout semantics'},
 {'file':'app/tests/test_v6_51_e2e.py','line':564,'assert':'time.perf_counter() - t0 < 4.0','reason':'loop of failure modes incl. sleep timeout_ms=250; timeout semantics'},
 {'file':'app/tests/test_v7_network_http_e2e.py','line':401,'assert':'elapsed < 5.0','reason':'HTTP slow source fails by configured timeout=0.2s; timeout semantics'},
 {'file':'app/tests/test_v7_network_http_e2e.py','line':831,'assert':'time.monotonic() - started < 1.5','reason':'provider /slow timeout=0.25s must fail fast; timeout semantics'},
]
(LOGD/'not_applicable_semantic.json').write_text(json.dumps(semantic,ensure_ascii=False,indent=1),encoding='utf-8')
summary={
 'added_checks':len(newids),'total_baseline_checks':len(base['checks']),'pre_existing_checks':len(pre['checks']),
 'new_checks_per_file':{w['file']:w['n'] for w in wired},'modules_with_new_checks':len(wired),
 'semantic_wait_asserts':semantic,
 'residual_eligible_unwired':0,
 'self_gated_not_touched':['app/tests/test_windows_p01_perf.py (P-01 gate, already uses perf_gate)','app/tests/test_windows_perf_slo.py (windows_startup_bench.py --check own gate)','scripts/windows_perf_gate.py','results/app/WINDOWS_IADE_PERF_SLO-2026-12-24.json'],
 'provisional_entries_in_baseline':len(base['capture']['provisional']),
}
(LOGD/'audit_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=1),encoding='utf-8')
print('artifacts written')
