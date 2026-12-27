
"""Mechanical conversion of legacy absolute-time asserts to perf_gate.check_samples.

Reads timing_assert_timedparts.json (AST-taint analysis), rewrites the selected
asserts, inserts perf_gate.preflight() at the top of each touched test function
and perf_gate.enforce(perf_results) at its end. Prints a plan; --apply writes.
"""
import ast, json, pathlib, re, sys
CAND = pathlib.Path('results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-assert-sweep-2026-12-27')
APPLY = '--apply' in sys.argv
EXCLUDE = {
    ('test_plugin_sandbox.py', 409),        # timeout kill semantic wait
    ('test_v6_51_e2e.py', 376),             # timeout must terminate < 4s (semantic)
    ('test_v6_51_e2e.py', 563),             # timeout failure loop semantic wait
    ('test_v7_network_http_e2e.py', 401),   # http timeout fail-fast semantic
    ('test_v7_network_http_e2e.py', 831),   # http timeout fail-fast semantic
}
UNIT_OVERRIDE = {
    ('test_v6_18_e2e.py', 927): 'ms', ('test_v6_18_e2e.py', 928): 'ms', ('test_v6_18_e2e.py', 929): 'ms',
    ('test_v6_29_e2e.py', 644): 'ms', ('test_v6_29_e2e.py', 645): 'ms',
}
records = json.loads((CAND / 'timing_assert_timedparts.json').read_text(encoding='utf-8'))
byfile = {}
for r in records:
    if (pathlib.Path(r['file']).name, r['line']) in EXCLUDE:
        continue
    byfile.setdefault(r['file'], []).append(r)

def sanitize(s):
    s = re.sub(r'[^0-9A-Za-z_]+', '_', s).strip('_')
    return s or 'x'

def label_for(e):
    if isinstance(e, ast.Name):
        return sanitize(e.id)
    if isinstance(e, ast.Call):
        fn = ast.unparse(e.func)
        if fn.endswith('median') and e.args:
            return label_for(e.args[0]) + '.p50'
        if fn.endswith('mean') and e.args:
            return label_for(e.args[0]) + '.mean'
        if fn in ('max', 'min', 'sorted') and e.args:
            return label_for(e.args[0]) + '.' + fn
        a = label_for(e.args[0]) if e.args else 'x'
        return sanitize(fn.split('.')[-1] + '_' + a)
    if isinstance(e, ast.BinOp) and isinstance(e.op, ast.Sub):
        if isinstance(e.left, ast.Call) and isinstance(e.left.func, ast.Attribute) and e.left.func.attr in ('perf_counter', 'monotonic', 'process_time'):
            return 'elapsed_' + label_for(e.right)
        return label_for(e.left) + '_minus_' + label_for(e.right)
    if isinstance(e, ast.Subscript):
        return label_for(e.value)
    return sanitize(ast.unparse(e))

def metric_for(e, label):
    src = ast.unparse(e)
    l = label.lower()
    if 'p50' in l or 'median' in src:
        return 'p50'
    if 'p95' in l:
        return 'p95'
    if 'p99' in l:
        return 'p99'
    if l.endswith('.max') or src.startswith('max('):
        return 'max'
    if l.endswith('.mean') or 'mean' in src:
        return 'mean'
    return 'max'

used_ids = set()
plan = []
for f, items in byfile.items():
    src = pathlib.Path(f).read_text(encoding='utf-8')
    tree = ast.parse(src)
    lines = src.splitlines()
    stem = pathlib.Path(f).stem
    if stem.startswith('test_'):
        stem = stem[5:]
    edits = []   # (start_line_1based, end_line_1based, replacement_lines)
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    done_lines = set()
    for fn in funcs:
        fites = [x for x in items if x['fn'] == fn.name]
        if not fites:
            continue
        assert fn.col_offset == 0
        amap = {n.lineno: n for n in ast.walk(fn) if isinstance(n, ast.Assert)}
        first_body = fn.body[0]
        has_doc = isinstance(first_body, ast.Expr) and isinstance(first_body.value, ast.Constant) and isinstance(first_body.value.value, str)
        anchor = first_body.end_lineno if has_doc else first_body.lineno - 1
        indent = ' ' * fn.body[0].col_offset
        new_assert_lines = []
        for rec in sorted(fites, key=lambda x: x['line']):
            node = amap.get(rec['line'])
            if node is None:
                print('MISSING AST', f, rec['line']); continue
            if node.lineno in done_lines: continue
            done_lines.add(node.lineno)
            parts = rec['parts']
            # rebuild condition split using AST nodes: timing compares are those unparsed in parts
            timing_codes = {p['code'] for p in parts}
            if isinstance(node.test, ast.BoolOp) and isinstance(node.test.op, ast.And):
                conjuncts = [c for v in node.test.values for c in ([v] if not (isinstance(v, ast.BoolOp) and isinstance(v.op, ast.And)) else v.values)]
            else:
                conjuncts = [node.test]
            func_nodes = [c for c in conjuncts if ast.unparse(c) not in timing_codes]
            # sanity: number of timing comparisons matches count of parts
            ntiming = sum(1 for c in conjuncts if ast.unparse(c) in timing_codes)
            assert ntiming == len(parts), (f, rec['line'], ntiming, parts)
            body = []
            if func_nodes:
                cond = ' and '.join('(' + ast.unparse(c) + ')' if isinstance(c, (ast.BoolOp, ast.IfExp)) else ast.unparse(c) for c in func_nodes)
                msg = (', ' + ast.unparse(node.msg)) if node.msg is not None else ''
                body.append(indent + 'assert ' + cond + msg)
            for p in parts:
                unit = UNIT_OVERRIDE.get((pathlib.Path(f).name, rec['line']), p['unit'])
                expr = p['expr']
                label = label_for(ast.parse(expr, mode='eval').body)
                metric = metric_for(ast.parse(expr, mode='eval').body, label)
                base = f'{stem}.{label}.{metric}'
                cid = base
                n = 2
                while cid in used_ids:
                    cid = f'{base}_{n}'; n += 1
                used_ids.add(cid)
                const = p['const']
                if unit == 's':
                    budget_ms = float(const) * 1000.0
                    samples = f'[({expr}) * 1000.0]'
                else:
                    budget_ms = float(const)
                    samples = f'[({expr})]'
                body.append(indent + f'perf_results.append(perf_gate.check_samples("{cid}", budget_ms={budget_ms!r}, metric="{metric}", samples_ms={samples}, environment=_perf_env))')
                plan.append({'check_id': cid, 'file': f, 'fn': fn.name, 'line': rec['line'], 'budget_ms': budget_ms,
                             'metric': metric, 'unit': unit, 'original': rec['code'], 'comparison': p['code']})
            edits.append((node.lineno, node.end_lineno, body))
        # insert preflight + list right after docstring
        edits.append((anchor + 1, anchor, [indent + '_perf_env = perf_gate.preflight()', indent + 'perf_results: list = []']))
        # enforce at end of function
        edits.append((fn.end_lineno + 1, fn.end_lineno, [indent + 'perf_gate.enforce(perf_results)']))
    # assemble: replacements are keyed by start line; inserts are anchored after a line number
    lines = src.splitlines()
    repl_by_start = {}
    after = {}
    for start, end, repl in edits:
        if end == start - 1:
            after.setdefault(start - 1, []).extend(repl)
        else:
            assert start not in repl_by_start, (f, start)
            repl_by_start[start] = (end, repl)
    out = []
    i = 1
    while i <= len(lines):
        out.extend(after.get(i - 1, []))
        if i in repl_by_start:
            end, repl = repl_by_start[i]
            out.extend(repl)
            i = end + 1
        else:
            out.append(lines[i - 1])
            i += 1
    out.extend(after.get(len(lines), []))
    new = '\n'.join(out) + ('\n' if src.endswith('\n') else '')
    # insert import after last top-level import
    t2 = ast.parse(new)
    last = None
    for node in t2.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            last = node
    assert last is not None, f
    newlines = new.splitlines()
    newlines.insert(last.end_lineno, 'import perf_gate')
    new = '\n'.join(newlines) + '\n'
    ast.parse(new)
    if APPLY:
        pathlib.Path(f).write_text(new, encoding='utf-8', newline='\n')
    plan_here = [p for p in plan if p['file'] == f]
    print(('APPLIED ' if APPLY else 'PLAN ') + f + ' checks=' + str(len(plan_here)))
(CAND / 'sweep_plan.json').write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding='utf-8')
print('TOTAL checks', len(plan), 'files', len(byfile))