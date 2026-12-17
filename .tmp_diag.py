import sys, json, tempfile, shutil, pathlib, copy
sys.path.insert(0, 'app/tests')
import test_v6_40_e2e as t
core = pathlib.Path('app/core/target/release/nf-app-core.exe').resolve()
rep = t._load(t.REPO/'app/fixtures/change-impact/report.json')
ch = rep['changes'][0]
root = pathlib.Path(tempfile.mkdtemp())/'root'
shutil.copytree(t.REPO/'app/fixtures/change-impact/root', root)
cli = t._cli_ok('impact','analyze','--root',str(root),'--kind',ch['kind'],'--target',ch['target'],'--old-digest',ch['old_digest'],'--new-digest',ch['new_digest'],'--at',rep['created_at'])
print('analyze ok', cli.get('report_digest')==rep['report_digest'])
we = t._load(t.REPO/'app/fixtures/capability-golden/write-examples.json')['examples']
inp = copy.deepcopy(we['impact-apply'][0]['input']); inp['root']=str(root)
import os
os.makedirs(str(root/'projection-history'/'proj_4b92ffbab46fb593'), exist_ok=True)
print('precreated')
print('root str', str(root))
env=t._call(core,'impact-apply',inp)
print('exit',env.get('exit'),'ok',env.get('ok'))
print(json.dumps(env.get('error'),ensure_ascii=False)[:8000])
print('root',root)