
"""Append the sweep's new perf_gate checks to QUIET_REFERENCES.json / BASELINE.json.

Existing entries are left byte-for-byte equivalent (deep-equal); only new
provisional entries are appended and the top-level counts/notes updated.
"""
import ast, json, pathlib, shutil, datetime, sys
ROOT = pathlib.Path('.')
GATE = ROOT / 'results' / 'app' / 'perf-gate'
LOGD = ROOT / 'results' / 'app' / 'WINDOWS_IADE_AUDIT-2026-12-21' / 'logs' / 'perf-assert-sweep-2026-12-27'
BASE = GATE / 'BASELINE.json'
QR = GATE / 'QUIET_REFERENCES.json'
if not (LOGD / 'baseline_before_sweep.json').exists():
    shutil.copyfile(BASE, LOGD / 'baseline_before_sweep.json')
    shutil.copyfile(QR, LOGD / 'quiet_references_before_sweep.json')

calls = []
for p in sorted((ROOT/'app'/'tests').rglob('*.py')):
    src = p.read_text(encoding='utf-8')
    if 'check_samples' not in src:
        continue
    tree = ast.parse(src)
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'check_samples' and isinstance(n.func.value, ast.Name) and n.func.value.id == 'perf_gate':
            assert isinstance(n.args[0], ast.Constant), (p, n.lineno)
            cid = n.args[0].value
            kw = {k.arg: k.value for k in n.keywords}
            assert 'budget_ms' in kw and 'metric' in kw, (p, n.lineno)
            budget = ast.literal_eval(kw['budget_ms'])
            metric = ast.literal_eval(kw['metric'])
            calls.append({'id': cid, 'budget_ms': float(budget), 'metric': metric, 'file': p.as_posix(), 'line': n.lineno})

base = json.loads((LOGD / 'baseline_before_sweep.json').read_text(encoding='utf-8'))
qr = json.loads((LOGD / 'quiet_references_before_sweep.json').read_text(encoding='utf-8'))
assert len(calls) == len({c['id'] for c in calls}), 'duplicate check ids'
existing = set(base['checks'])
new = [c for c in calls if c['id'] not in existing]
pass
now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()
for c in new:
    e = {
        'metric': c['metric'],
        'budget_ms': c['budget_ms'],
        'baseline_ms': c['budget_ms'],
        'relative_limit': 1.3,
        'source': ('provisional: legacy absolute-time budget wired by perf-assert-sweep 2026-12-27; '
                   'no quiet measurement recorded, reference = unchanged nominal budget; '
                   'test=%s:%d' % (c['file'], c['line'])),
        'provisional': True,
    }
    base['checks'][c['id']] = dict(e)
    qr['checks'][c['id']] = dict(e)

base['capture']['checks'] = len(base['checks'])
base['capture']['provisional'] = sorted(k for k, v in base['checks'].items() if v.get('provisional'))
base['note'] = base.get('note', '') + (
    ' Added 2026-12-27 by perf-assert-sweep (task perf-assert-sweep, tree=tree-fab59704479f3feb): '
    + str(len(new)) + ' legacy absolute-time budget asserts in app/tests were wired to perf_gate.check_samples '
    '(one-shot samples judged with the pre-measurement preflight); all new entries are provisional=true with '
    'baseline_ms = the unchanged nominal budget_ms and relative_limit=1.3. Existing entries, budgets, thresholds '
    'and calibration are untouched.')
base['updated_at'] = now
base['sweep'] = {'task': 'perf-assert-sweep', 'at': now, 'added_checks': len(new), 'total_checks': len(base['checks'])}
qr['note'] = qr.get('note', '') + (
    ' Added 2026-12-27 by perf-assert-sweep: ' + str(len(new)) + ' new provisional references (baseline = unchanged nominal budget) '
    'for legacy absolute-time asserts wired to perf_gate.check_samples. Existing references are untouched here; note that the '
    'five quiet-capture updates made to BASELINE.json by perf-baseline on 2026-12-27 were not merged back into this file.')
BASE.write_text(json.dumps(base, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
QR.write_text(json.dumps(qr, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
print('added', len(new), 'total baseline', len(base['checks']), 'total refs', len(qr['checks']), 'provisional', len(base['capture']['provisional']))
(LOGD/'sweep_check_entries.json').write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding='utf-8')