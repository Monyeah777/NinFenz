import pathlib,xml.etree.ElementTree as ET,re
root=pathlib.Path(r'D:\NinFenz\app\windows\src\NFStudio.App')
bad=[]; total=0
for p in list(root.glob('*.xaml'))+list((root/'Pages').glob('*.xaml')):
    total+=1
    try: ET.parse(p)
    except Exception as e: bad.append((p.name,str(e)[:200]))
print('xaml',total,'xml invalid',len(bad))
for b in bad: print(b)
