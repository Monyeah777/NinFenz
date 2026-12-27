import sys, time, json
sys.path.insert(0, 'app/tests')
import perf_gate as pg
for i in range(25):
    t = pg._cpu_calibration_ms()
    print(i, round(t, 2), 'busy', pg._cpu_busy_pct(), flush=True)
    time.sleep(0.6)
