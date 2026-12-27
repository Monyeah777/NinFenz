import ast, csv, collections, json, pathlib
rows=list(csv.DictReader(open('results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-assert-sweep-2026-12-27/wired_checks.csv',encoding='utf-8')))
byfile=collections.defaultdict(list)
for r in rows: byfile[r['file']].append(r)
nodes=collections.defaultdict(list); helpers=[]; errors=[]
for f,rs in byfile.items():
    try: tree=ast.parse(pathlib.Path(f).read_text(encoding='utf-8'))
    except Exception as e: errors.append((f,str(e))); continue
    funcs={}
    for node in tree.body:
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
            funcs[(node.lineno,node.end_lineno)]=(node.name, 'module')
        elif isinstance(node,ast.ClassDef):
            for m in node.body:
                if isinstance(m,(ast.FunctionDef,ast.AsyncFunctionDef)):
                    funcs[(m.lineno,m.end_lineno)]=(node.name+'::'+m.name,'class')
    for r in rs:
        line=int(r['line']); cand=[(s,e,v) for (s,e),v in funcs.items() if s<=line<=e]
        if not cand: helpers.append((f,line,r['id'],'NO_FUNC')); continue
        s,e,(name,kind)=min(cand,key=lambda x:x[1]-x[0])
        nid=f+'::'+name
        if not name.split('::')[-1].startswith('test'): helpers.append((f,line,r['id'],name)); continue
        nodes[nid].append((r['id'],line,r['budget_ms'],r['metric']))
print('rows',len(rows),'files',len(byfile),'unique_nodes',len(nodes),'helper/unmapped',len(helpers),'errors',errors)
for h in helpers[:20]: print('HELPER',h)
print('top nodes by checks:')
for n,cs in sorted(nodes.items(), key=lambda kv:-len(kv[1]))[:20]: print(' ',len(cs),n)
json.dump({'nodes':{k:[c[0] for c in v] for k,v in nodes.items()},'helper':helpers},open('results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-baseline-2026-12-27/_sweep_test_nodes.json','w',encoding='utf-8'),ensure_ascii=False,indent=1)
print('check ids unique in nodes',len({c[0] for v in nodes.values() for c in v}))
