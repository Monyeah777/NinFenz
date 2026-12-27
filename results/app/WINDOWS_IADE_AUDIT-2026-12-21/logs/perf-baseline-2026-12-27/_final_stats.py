import json, collections
cur=json.load(open('results/app/perf-gate/BASELINE.json',encoding='utf-8'))
man=json.load(open('results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-baseline-2026-12-27/merge-manifest-2026-12-27-round3.json',encoding='utf-8'))
print('manifest accepted',len(man['accepted']),'still_provisional',man['still_provisional_count'],'rejected_for_targets',len(man['rejected_for_targets']))
print('by source capture:',dict(collections.Counter(a['source_capture'] for a in man['accepted'])))
orig11=['v6_19.reference_impact.max','v6_23.digest_sha.avg','v6_30.digest_recompute.min','v6_30.projection_reproject.sum','v6_34.template_start.p95','v6_35.preview_40.p95','v6_67.timeout_kill.elapsed','v7_20.cli_main_flow.sum','v7_20.engine_15_rounds.sum','v7_27.verify_20_views.sum','v7_27.views20_run.sum']
print('--- original 11 final ---')
for c in orig11:
    e=cur['checks'][c]
    src=[a['source_capture'] for a in man['accepted'] if a['check_id']==c][0]
    print(c,'baseline',e['baseline_ms'],'budget',e['budget_ms'],'rel',e['relative_limit'],'at',e['captured_at'],'src',src)
print('--- over budget ---')
for c,e in cur['checks'].items():
    if e['baseline_ms']>e['budget_ms']: print(c,e['baseline_ms'],'>',e['budget_ms'],'rel',e['relative_limit'])
print('--- final meta ---')
print('prov',sum(1 for v in cur['checks'].values() if v.get('provisional')),'capture.provisional',len(cur['capture']['provisional']),'records',cur['capture']['records'],'accepted_checks',len(cur['capture']['quiet_capture']['accepted_checks']))
print('accepted_files',cur['capture']['quiet_capture'].get('accepted_files'))
print('batches',len(cur['capture']['quiet_capture']['merged_batches']))
print('warmed meta',cur['calibration'].get('warmed'))
print('budgets distribution rel limits',collections.Counter(e['relative_limit'] for e in cur['checks'].values()))
