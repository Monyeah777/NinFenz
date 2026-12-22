import re,pathlib
root=pathlib.Path(r'D:\NinFenz\app/windows/src')
pages={}
for p in (root/'NFStudio.App/Pages').glob('*.xaml'):
    t=p.read_text(encoding='utf-8',errors='ignore')
    m=re.search(r'x:Class="([^"]+)"',t)
    if m: pages[m.group(1).split('.')[-1]]=p.name
print('pages',len(pages))
mw=(root/'NFStudio.App/MainWindow.xaml.cs').read_text(encoding='utf-8')
nav=re.findall(r'Navigate\(typeof\(([A-Za-z0-9_]+)\)',mw)
print('mw nav types',len(nav),'distinct',len(set(nav)))
allnav=set()
for p in root.rglob('*.cs'):
    if 'bin' in p.parts or 'obj' in p.parts: continue
    allnav.update(re.findall(r'Navigate\(typeof\(([A-Za-z0-9_]+)\)',p.read_text(encoding='utf-8',errors='ignore')))
print('all nav types distinct',len(allnav))
miss=sorted(set(pages)-allnav); print('pages never Navigate(typeof):',len(miss),miss)
unknown=sorted(allnav-set(pages)); print('nav types not in Pages xaml:',unknown)
x=(root/'NFStudio.App/MainWindow.xaml').read_text(encoding='utf-8')
clicks=re.findall(r'Click="([^"]+)"',x)
print('click handlers',len(clicks),'distinct',len(set(clicks)))
cs=mw
missingclk=[c for c in set(clicks) if ('void '+c+'(') not in cs and (' '+c+'(') not in cs]
print('missing click handlers:',missingclk[:20])
np=re.findall(r'<Button\b[^>]*x:Name="([^"]+)"',x)
print('named buttons',len(np))