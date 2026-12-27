import sys, time, os, ctypes, subprocess, statistics
sys.path.insert(0, 'app/tests')
import perf_gate as pg
def mhz():
    try:
        class PPI(ctypes.Structure):
            _fields_=[('NumberOfProcessors',ctypes.c_ulong),('MaxMhz',ctypes.c_ulong),('CurrentMhz',ctypes.c_ulong),('MhzLimit',ctypes.c_ulong),('MaxIdleState',ctypes.c_ulong),('CurrentIdleState',ctypes.c_ulong)]
        n=os.cpu_count() or 1
        buf=(PPI*n)()
        rc=ctypes.windll.powrprof.CallNtPowerInformation(11,None,0,buf,ctypes.sizeof(buf))
        return rc, sorted(set((x.MaxMhz,x.CurrentMhz,x.MhzLimit) for x in buf))[:4]
    except Exception as e:
        return 'err', str(e)
print('start mhz', mhz(), flush=True)
t0=time.perf_counter()
xs=[]
for i in range(120):
    t=pg._cpu_calibration_ms(); xs.append(t)
    el=time.perf_counter()-t0
    print(f'{i:3d} el={el:6.2f} cal={t:6.2f} mhz={mhz()}', flush=True)
print('BACK2BACK_MEDIAN_FIRST20', round(statistics.median(xs[:20]),2), 'LAST20', round(statistics.median(xs[-20:]),2), flush=True)
code="import sys; sys.path.insert(0,'app/tests'); import perf_gate as pg; print([round(pg._cpu_calibration_ms(),2) for _ in range(4)])"
r=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=60)
print('CHILD_WHILE_PARENT_SUSTAINED', r.stdout.strip(), flush=True)
print('PARENT_AFTER_CHILD', round(pg._cpu_calibration_ms(),2), 'mhz', mhz(), flush=True)
for pause in (1,2,4,8):
    time.sleep(pause)
    print('AFTER_SLEEP', pause, [round(pg._cpu_calibration_ms(),2) for _ in range(3)], 'mhz', mhz(), flush=True)
print('end mhz', mhz())
