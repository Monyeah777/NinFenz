import sys, time, json, gc, subprocess
sys.path.insert(0, 'app/tests')
import perf_gate as pg
print('cpu_count', __import__('os').cpu_count())
try:
    import psutil
    print('psutil cpu_freq', psutil.cpu_freq(), 'percpu', psutil.cpu_freq(percpu=True)[:4])
    print('affinity', psutil.Process().cpu_affinity())
except Exception as e: print('psutil err', e)
def bench(tag, n=14, pause=0.0):
    xs=[]
    for i in range(n):
        t=pg._cpu_calibration_ms(); xs.append(round(t,2))
        print(tag, i, xs[-1], 'gc', gc.get_count(), flush=True)
        if pause: time.sleep(pause)
    return xs
x1=bench('A-backtoback', 16)
print('AFTER_LOOP_PARENT', round(pg._cpu_calibration_ms(),2), flush=True)
code="import sys; sys.path.insert(0,'app/tests'); import perf_gate as pg; print([round(pg._cpu_calibration_ms(),2) for _ in range(4)])"
for k in range(2):
    r=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=60)
    print('C-child-while-parent-slow',k,r.stdout.strip(),r.stderr.strip()[:200],flush=True)
print('AFTER_CHILD_PARENT', round(pg._cpu_calibration_ms(),2), flush=True)
time.sleep(4)
x2=bench('B-after-sleep4', 6)
print('DONE')
