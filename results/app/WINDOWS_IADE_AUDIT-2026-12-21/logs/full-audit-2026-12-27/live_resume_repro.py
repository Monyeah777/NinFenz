import json, os, subprocess, sys, tempfile, time, pathlib, shutil
ROOT=pathlib.Path('.').resolve(); sys.path.insert(0, str(ROOT/'app'/'cli'))
from nf_app import core
from nf_app.errors import AppError
root=ROOT/'.nf-logs'/'audit-live-resume-root'
if root.exists(): shutil.rmtree(root)
root.mkdir(parents=True, exist_ok=True)
res=core.call('task-center-submit', {'root':str(root),'kind':'import','title':'live resume race','content':json.dumps([{'i':i} for i in range(20)]),'pace_ms':1500,'confirm':True,'reason':'audit submit'})
if not res.get('ok'):
    print('SUBMIT FAILED', json.dumps(res, ensure_ascii=False)[:2000]); sys.exit(1)
tid=res['result']['task']['id']; print('task',tid)
env=os.environ.copy(); env['PYTHONPATH']=str(ROOT/'app'/'cli')+(os.pathsep+env['PYTHONPATH'] if env.get('PYTHONPATH') else ''); env.setdefault('PYTHONIOENCODING','utf-8')
def spawn(args): return subprocess.Popen([sys.executable,'-X','utf8','-m','nf_app','task-center','--root',str(root),'run','--id',tid,'--confirm','--reason','audit run']+args+['--json'],cwd=str(ROOT),env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',errors='replace')
p1=spawn([])
deadline=time.time()+30; prog=0
while time.time()<deadline:
    try:
        t=core.call('task-center-show',{'root':str(root),'id':tid})['result']; prog=t['progress']['current']
        if t['status']=='running' and prog>=1: break
    except Exception as e: pass
    time.sleep(0.05)
print('progress before resume',prog)
p2=spawn(['--resume'])
try:
    out1,err1=p1.communicate(timeout=60); out2,err2=p2.communicate(timeout=60)
except subprocess.TimeoutExpired:
    p1.kill(); p2.kill(); out1,err1=p1.communicate(); out2,err2=p2.communicate(); print('TIMEOUT')
print('rc1',p1.returncode,'rc2',p2.returncode)
print('out1 tail',out1[-200:]); print('out2 tail',out2[-300:])
try:
    final=core.call('task-center-show',{'root':str(root),'id':tid})['result']
    print('final',final['status'],final['progress'], 'logs',len(final['logs']),'artifacts',len(final['artifacts']),'steps',[s['status'] for s in final['steps']])
    print('verify', core.call('task-center-verify',{'root':str(root),'id':tid})['result'].get('ok'))
    msgs=[l['message'] for l in final['logs']]; print('started logs', sum(1 for m in msgs if 'started:' in m), 'step_done', sum(1 for m in msgs if 'done' in m.lower()))
    print('artifact files', [str(p.relative_to(root)) for p in (root/'task-center'/'artifacts'/tid).rglob('*') if p.is_file()])
except Exception as e: print('final err',type(e).__name__,e)
print('root',root)
