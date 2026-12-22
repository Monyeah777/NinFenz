import os,re,json,pathlib
root=pathlib.Path(r'D:\NinFenz')
src=root/'app/windows/src'
def lines(fs):
    return sum(len(f.read_text(encoding='utf-8',errors='ignore').splitlines()) for f in fs)
allcs=list(src.rglob('*.cs')); print('all incl bin obj', len(allcs), lines(allcs))
f=[p for p in allcs if 'bin' not in p.parts and 'obj' not in p.parts]
print('excl', len(f), lines(f))
tf=list((root/'app/windows/tests').rglob('*.cs')); print('tests',len(tf),lines(tf))
print('sum src+tests', lines(f)+lines(tf))
r=re.compile(r'\bCall\(\s*"([a-z][a-z0-9-]*)"')
calls=set()
for p in f: calls.update(r.findall(p.read_text(encoding='utf-8',errors='ignore')))
print('doc regex ops',len(calls))
# newline-count based
nl=0
for p in f: nl += p.read_bytes().count(b'\n')
print('newline count',nl)
# count per extension files
for ext in ('xaml','cs'): print(ext,len(list(src.rglob('*.'+ext))))