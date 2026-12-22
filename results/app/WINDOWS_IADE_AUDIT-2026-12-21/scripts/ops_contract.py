import json,re,pathlib,collections
root=pathlib.Path(r'D:\NinFenz')
j=json.load(open(root/'app/nf-tools.json',encoding='utf-8'))
ops={o['name']:o for o in j['ops']}
src=root/'app/windows/src'
calls=set()
for p in src.rglob('*.cs'):
    if 'bin' in p.parts or 'obj' in p.parts: continue
    calls.update(re.findall(r'\bCall\(\s*"([a-z][a-z0-9-]*)"', p.read_text(encoding='utf-8',errors='ignore')))
print('calls',len(calls),'registered',len(calls & set(ops)))
und=[c for c in calls if c in ops and not ops[c].get('documented')]
print('undocumented called',len(und))
print('no request_fields',sum(1 for c in calls if c in ops and not ops[c].get('request_fields')))
# side effects classification of called ops
se=collections.Counter(ops[c].get('side_effect') for c in calls if c in ops)
print('side effects',se)
# tops by ends count
print('by prefix',collections.Counter(c.split('-')[0] for c in calls).most_common(15))
# request field names that look unused? print sample of called ops with no request_fields
print('sample undocumented',und[:20])
# compare count of documented ops vs request_fields availability
print('total documented',j.get('documented_count'),'undocumented',j.get('undocumented'))
