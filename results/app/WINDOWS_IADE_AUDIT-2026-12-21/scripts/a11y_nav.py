import re,pathlib,collections
t=pathlib.Path(r'D:\NinFenz\app\windows\src\NFStudio.App\MainWindow.xaml').read_text(encoding='utf-8')
btns=re.findall(r'<Button\b[^>]*>',t,flags=re.S)
print('button tags',len(btns))
aks=[]; noauto=0
for b in btns:
    m=re.search(r'AccessKey="([^"]+)"',b); 
    if m: aks.append(m.group(1))
    if 'AutomationProperties.Name' not in b: noauto+=1
print('accesskeys',len(aks),'distinct',len(set(aks)),'dups',{k:v for k,v in collections.Counter(aks).items() if v>1})
print('buttons without AutomationProperties.Name',noauto)
m=re.search(r'<Window[^>]*>',t); print('window min size search:')
