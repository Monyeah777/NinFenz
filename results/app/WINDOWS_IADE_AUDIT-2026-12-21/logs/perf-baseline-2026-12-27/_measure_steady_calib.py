import sys, time, json, statistics
sys.path.insert(0, 'app/tests')
import perf_gate as pg
time.sleep(3.5)
cals=[pg._cpu_calibration_ms() for _ in range(7)]
spawns=[pg._core_spawn_calibration_ms(runs=1) for _ in range(3)]
print(json.dumps({'cals':[round(x,3) for x in cals],'cal_median':round(statistics.median(cals),3),'spawns':[round(x,3) for x in spawns],'spawn_median':round(statistics.median(spawns),3)}))
