import re,pathlib
src=pathlib.Path('D:/NinFenz/app/windows/src')
files=[p for p in src.rglob('*.cs') if 'bin' not in p.parts and 'obj' not in p.parts]
a=set();b=set();ta=0;tb=0
for p in files:
    t=p.read_text(encoding='utf-8',errors='ignore')
    m1=re.findall(r'\.Call\(\s*"([a-z][a-z0-9-]*)"', t)
    m2=re.findall(r'\bCall\(\s*"([a-z][a-z0-9-]*)"',t)
    ta+=len(m1); tb+=len(m2); a.update(m1); b.update(m2)
print('.Call matches',ta,'unique',len(a))
print('bare Call matches',tb,'unique',len(b))
print('only in .Call', sorted(a-b)[:20])