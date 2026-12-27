import sys, time
sys.path.insert(0, 'app/tests')
import perf_gate as pg
case = sys.argv[1]
def m(n=3): return [round(pg._cpu_calibration_ms(),2) for _ in range(n)]
if case == 'sleep32':
    time.sleep(3.2); print('sleep3.2 then', m(4))
elif case == 'sleep1_22':
    time.sleep(1.0); print('t1', m(1)); time.sleep(2.2); print('t3.2', m(4))
elif case == 'imm_then_sleep28':
    print('t0', m(2)); time.sleep(2.8); print('t~3', m(4))
elif case == 'busy3':
    t0=time.time(); xs=[]
    while time.time()-t0 < 3.0: xs.append(pg._cpu_calibration_ms())
    print('busy count', len(xs), 'first', [round(x,2) for x in xs[:2]], 'last', [round(x,2) for x in xs[-2:]])
    print('after busy3', m(4))
elif case == 'sleep5':
    time.sleep(5.0); print('sleep5 then', m(4))
