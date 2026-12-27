# SUBAGENT-PERF-BASELINE-REPORT — steady-state calibration fix + provisional baseline clear

- 第三轮时间：2026-12-27 21:31–21:51 Asia/Shanghai（UTC 13:31–13:51）；首轮 18:39–18:55、第二轮 19:18–19:22 的历史见 §7。
- 指派：`tree=tree-b7203ba04c2ddfe4`，`task=perf-baseline`（最新消息）；HEAD：`9314b628ee908e152de93e2643024fb035a8250e`（未 commit）。
- 结果一句话：**修复了校准测量伪影，并重录/合入全部 339 条 provisional；当前 `BASELINE.json` 391 checks、0 provisional、344 条 quiet-capture 实测 baselines（另 47 条原文档参考）。所有 budget/metric 与 HEAD 相同，未放宽任何预算；唯一真实 over-budget 发现见 §4。**

## 0. 最终结论（做了什么 / 遗留什么）

- `results/app/perf-gate/BASELINE.json`：`capture.provisional=[]`，checks 上无 `provisional: true`；391 checks 全部有真实 quiet-capture baseline 或原文档参考。
- 本轮新接受 **339** 条（原剩余 11 + perf-assert-sweep 的 328），全部来自 `env_noisy=false` 且每个 environment `noisy=false` 的 fresh-process capture；另保留首轮已接受的 5 条，quiet-capture baselines 合计 **344**（`capture.records=344`、`quiet_capture.accepted_checks` 344 条）。
- **budgets 未动**：391/391 条 `budget_ms`/`metric` 与 HEAD 相同；**thresholds 未动**；host/created_at/schema/sweep 未动。本轮有意改的是 `calibration`：`python_cpu_ms` 33.96→**52.675**、`core_spawn_ms` 9.255→**10.126**（warmed steady-state reference，方法/原始值写入 calibration.method/source/warmed；理由见 §1–§2）。
- 新 `BASELINE.json` sha256：`8c19b288e03daed4b2256b11dc099a5ec5f52aaf1ef027a2f6256da6a44b073d`；warmed accepted capture（339 records，verbatim）sha256：`ad19a21ba3c7c92974a6f600ef9c6f90e42ad6d278f127f4f9bd475181bb4398`。
- **真实遗留失败**：`v7_20.engine_15_rounds.sum` 的干净 quiet capture 测得 **24439.3877ms > budget 15000ms**（preflight `env_noisy=false`，busy 13.4%，python ratio 0.981）。已按真实测量写入 `baseline_ms=24439.3877`、`relative_limit=1.25`，budget 保持 15000；正常（非 capture）运行将判 `over_budget` 红，这是真实超预算/回归信号，不是噪声，不能靠改预算解决。其余 338 条新接受记录均 `measured<=budget`。
- 全程未用 `--allow-noisy`，没有用噪声读数，没有伪造/手填测量值；未 commit。

## 1. 校准伪影的诊断（可复现实验）

历史问题：旧 reference `python_cpu_ms=33.96` 来自 fresh boost 读数；长时间 pytest 进程中 preflight 的 150k SHA-256 calibration 常读到约 52ms（33.96×1.53），被误判 `python_cpu_calibration_ratio≈1.53>1.35` 为 noisy。第二轮 CPU idle 时仍复现。

诊断脚本/输出（均在 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-baseline-2026-12-27/`）：`_diag_artifact_a.py`、`_diag_artifact_b.py`（输出 `diag-artifact-b.txt`）、`_diag_sleepwarm.py`、`_measure_steady_calib.py`。关键观测：

- 同一 fresh 进程连续 120 次 `_cpu_calibration_ms()`（back-to-back）：前 ~2.6s 为 ~34–35ms（first20 median **34.59ms**），约 elapsed 2.7–3.0s 处于 38–44ms 过渡，之后稳定 **51.7–54ms（last20 median 51.82ms）**；等待 1→8s 仍保持 ~52ms。
- fresh 进程 `sleep(3.2)` 后再测：`[52.49, 52.20, 53.77, 58.62]ms`；`sleep(1)` 时 36.93ms，继续 sleep 到 t=3.2s 后 `[52.39,52.13,...]`。说明这是进程启动后数秒的高频/boost 窗口，与是否忙循环基本无关，不是 ds.exe 或其他子代理残留（本轮 CPU load 1–3%）。
- 在父进程持续工作 5s 后启动 fresh child 测 calibration：child 得到 `[40.93,39.83,39.75,39.61]ms`（介于 boost 34 与稳态 52 之间），不稳定，故**不采用子进程 calibration**；同进程先 warm-up 后测到稳定值才可靠。
- `psutil.cpu_freq()` / `powrprof.CallNtPowerInformation` 都只返回固定 2600MHz 名义值，无法显示真实 boost 变化；以上以可重复的计时转变作为证据。

结论：`python_cpu_ms=33.96` 是短 boost 窗口读数，持续测试工作在稳态 ~52ms 被错误归因为 host noise；校准参考必须取稳态值，并先在当前进程 warm-up 再测。

## 2. 修复实现（未放宽 budget/threshold）

### 2.1 `app/tests/perf_gate.py`

- 新增常量：`_CPU_CALIB_WARMUP_S=3.5`、`_CPU_CALIB_SAMPLES=3`、`_CPU_BOOST_FLOOR_RATIO=0.85`、lazy `_CPU_WARM_UNTIL`。
- 新增 `_wait_cpu_steady_state(extra_s=None)`：每进程首次 snapshot 前休眠到 3.5s（lazy deadline），把 CPU 带过 boost 窗口；之后不再额外等待。
- 新增 `_cpu_calibration_steady_ms(ref_cpu=None)`：warm-up 后取 3 个 `_cpu_calibration_ms()` 的中位数；若仍明显快于稳态参考（`<0.85×ref`，表示空闲后重新进入 boost）则再等 3.5s 并重测一次。
- `snapshot_environment()` 改用 `_cpu_calibration_steady_ms(ref_cpu)`；busy 采样移到 calibration 之后、`_core_spawn_calibration_ms()` 之前。返回 schema/字段不变；thresholds/classify/budget 逻辑未改。
- 新增 3 个性能门自测（warm-up 只等一次、boost 快读数会重新 warm、慢中位数不再额外等）；`python -m pytest app/tests/test_perf_gate.py -q` → **24 passed in 4.88s**。

### 2.2 `scripts/perf_gate_baseline.py --refresh-calibration`

- 新增 `--refresh-calibration [--calibration-snapshots 5]`：只更新 `--out` BASELINE 的 `calibration` 块，不碰任何 checks/budgets/thresholds。用 warmed `snapshot_environment()` 取 5 个 snapshot（每 snapshot python 为 3 样本中位数），median 写入。
- 本次实跑：python 5 个 snapshot 值 `[52.724, 52.072, 53.932, 52.675, 52.198]` → **python_cpu_ms=52.675**；core_spawn 值 `[9.804, 10.36, 9.944, 10.126, 10.154]` → **core_spawn_ms=10.126**。参考旧值 33.96/9.255 替换为稳态口径；`thresholds` 与 checks 全部未动（diff 仅 calibration/updated_at）。
- 修复后 fresh snapshot 验证：`python_cpu_calibration_ms=51.891`、ratio 0.985、spawn ratio 0.959、busy 10.0% → **noisy=false**。

### 2.3 `scripts/perf_gate_merge_captures.py`（本轮新增自动合并工具）

- 输入 `--baseline` 与若干 `--capture`（按优先级顺序）；只接受**当前仍 provisional** 的 check，记录必须 `env_noisy=false` 且所有 environments `noisy=false`，否则拒绝（保留 provisional）。
- 选每条 check 的第一个 clean 记录（后续重复 clean 不覆盖）；按 canonical builder 语义：`baseline_ms=median(round_metrics_ms)`、`relative_limit=max(1.25, worst/baseline*1.15)`（本文全部为单轮→1.25）、写 `capture_rounds_ms/capture_rounds/captured_at/source`，删除 `provisional` 与旧占位 source；校验 metric/budget 必须与现有 entry 一致，budget 永不修改。
- 汇总更新 `capture.records/provisional`、`quiet_capture.accepted_checks/accepted_files/merged_batches/last_merge_at`、`updated_at/note`；可 `--accepted-out` 写 verbatim 干净记录、`--manifest` 写每条的源文件/entry/拒绝 record。

## 3. 本轮重录结果（339 条全部成功合入）

### 3.1 原剩余 11 条（第三轮 `capture-quiet3-2026-12-27-*.jsonl`，fresh-process + ROUNDS=1）

| check | 新 baseline_ms | budget_ms（未变） | relative_limit | 源 capture |
|---|---:|---:|---:|---|
| `v6_19.reference_impact.max` | 267.5752 | 900 | 1.25 | quiet3-v6_19 |
| `v6_23.digest_sha.avg` | 0.0356 | 20 | 1.25 | quiet3-v6_23 |
| `v6_30.digest_recompute.min` | 2.1064 | 50 | 1.25 | quiet3-v6_30 |
| `v6_30.projection_reproject.sum` | 184.0034 | 500 | 1.25 | quiet3-v6_30 |
| `v6_34.template_start.p95` | 20.2881 | 300 | 1.25 | quiet3-v6_34 |
| `v6_35.preview_40.p95` | 24.1348 | 200 | 1.25 | quiet3-v6_35 |
| `v6_67.timeout_kill.elapsed` | 1915.7244 | 3500 | 1.25 | quiet3-v6_67 |
| `v7_20.cli_main_flow.sum` | 3078.4061 | 30000 | 1.25 | quiet3-v7_20 |
| `v7_20.engine_15_rounds.sum` | **24439.3877** | **15000** | 1.25 | quiet3-v7_20（真实超预算） |
| `v7_27.verify_20_views.sum` | 256.0286 | 10000 | 1.25 | quiet3-v7_27b |
| `v7_27.views20_run.sum` | 6066.6013 | 10000 | 1.25 | quiet3-v7_27 |

- 这 11 条均 `env_noisy=false`、单轮 metric 如上；`recorded_at` UTC 13:35:59–13:39:09。两次小的重试：`v7_27.verify_20_views.sum` 首跑被 `cpu_busy_pct=30.1>30` 拒 → `v7_27b` 得到 quiet 256.0286（同跑 create_run_verify_pin 被 spawn ratio 2.61 拒，未采用）；`v7_27.views20_run.sum` 首跑 quiet 6066.6013 采用。`capture-quiet3-...-v7_27b.jsonl` 中 quiet 的 views20_run=6022.164 因 first-clean 策略未覆盖首跑值。

### 3.2 sweep 的 328 条（130 个测试模块、133 个测试函数）

- 用 AST 把 `perf-assert-sweep` 的 `wired_checks.csv` 328 行映射到 133 个 pytest node（脚本 `_map_sweep_tests.py`，输出 `_sweep_test_nodes.json`；全部行都落在 test_ 函数，无 helper/unmapped）。
- **pilot**：9 个专用/带环境开关的模块（`bench_replace`、`*_perf.py`；设 `NF_RUN_CAN_BUILD_PERF/DRY_RUN/EXPLAIN/GOAL/ORDER_PERF=1`）→ 26 checks，`9 passed in 62.91s`，**26/26 env_noisy=false**。文件 `capture-sweep-2026-12-27-p1.jsonl`。
- **rest**：其余 124 个 sweep node 一次 pytest → `123 passed, 1 failed in 469.20s`；写入 301 records：**294 quiet + 7 noisy**。失败为 `app/tests/test_v6_58_e2e.py::test_04_progress_each_step_and_cancel_running_immediate`（`task-center-show` 暂时找不到 task；与 perf 判定无关的功能测试竞态），导致该 node 内 `v6_58_e2e.cancel_response.max` 首次缺失。7 条 noisy（busy 36.8–71.5%、spawn ratio 1.62–1.66）：`v7_45_e2e.mod_elapsed.max`、`v7_45_e2e.cli_elapsed.max`、`v7_74_e2e.dt_verify.max`、`v7_74_e2e.dt_preview.max`、`v7_74_e2e.dt_drop.max`、`v7_74_e2e.dt_undo.max`、`v7_78_e2e.elapsed.max`。文件 `capture-sweep-2026-12-27-rest.jsonl`。
- **retry1**：对上述 4 个函数（v6_58、v7_45、v7_74、v7_78）fresh pytest 重跑 → `4 passed in 21.13s`，8 records **全部 env_noisy=false**（busy 8.9–20.0%，python ratio≤1.24），补齐 7 noisy+1 missing。文件 `capture-sweep-2026-12-27-retry1.jsonl`。
- 合计 sweep 328 条全部有 clean 单轮记录：p1 26 + rest 294 + retry1 8 = **328**。所有接受记录均 `rounds=1`、`env_noisy=false`、每 environment `noisy=false`；未使用任何 noisy record。

### 3.3 合并结果

- manifest（`logs/perf-baseline-2026-12-27/merge-manifest-2026-12-27-round3.json`）：**accepted 339，still_provisional 0**；按源文件：quiet3 各原 11、p1 26、rest 294、retry1 8。`merge-round3.out.txt` 为命令输出。
- 合并后：`capture.records=344`；`capture.provisional=[]`；`quiet_capture.accepted_checks` 344 条 = 首轮 5 + 本轮 339；`accepted_files` = `capture-accepted-quiet-2026-12-27.jsonl`（首轮 5）与 `capture-accepted-quiet-2026-12-27-warmed.jsonl`（本轮 339，verbatim）；`merged_batches` 1 批；`updated_at` 更新。

## 4. 重要发现 / 遗留 / 设计偏差

1. **真实 over-budget（未放宽、已暴露）**：`v7_20.engine_15_rounds.sum` 的干净 quiet capture = **24439.3877ms > 15000ms budget**（warmed steady-state；env_noisy=false；busy 13.4%）。旧 provisional 时代它也多次测得 23096–24391ms 但被校准噪声拒绝；修复后确认为真实超预算。已写入真实 baseline_ms=24439.3877，budget 保持 15000。正常模式 `classify` 将是 `over_budget`（measured>budget，ratio≈1.0≤1.25）；需要性能优化或由 lead/owner 决定 SLO，不能改 budget。
2. 首轮已接受的 5 条 quiet baselines（现非 provisional，未在本次重录范围）是在 warm-up 修复前的 boost 状态测得，数值比 warmed 稳态略低：本轮同测得到的 warmed quiet 读数为 v6_30.projection_impact.p95 156.7224 vs 已存 141.3336（ratio 1.11）、v6_34.template_list.p95 83.0521 vs 68.6861（1.21）、v6_35.spec_list.p95 103.3094 vs 90.8227（1.14）、v7_27.views20_create_run_verify_pin.sum 6700.4753 vs 5550.2924（1.21）；均仍 ≤ budget 且 ratio 未超各自 relative_limit(1.25)，故 verdict 仍 ok；v7_24 未重跑。按“只重录 provisional”约束未改这 5 条；若要口径完全统一可后续重录。
3. 本轮新接受 339 条均为**单轮** capture（FRESH process + `NF_PERF_GATE_ROUNDS=1`/`NF_PERF_GATE_CAPTURE_ROUNDS=1`）；`relative_limit=max(1.25, spread*1.15)=1.25`，比旧 provisional 1.3 略严（收紧不是放宽）；`budget_ms` 全未动。当前 344 条 quiet-capture 为 1.25、47 条参考型非 provisional 为 1.3。
4. 校准修复改变的是噪声判定参考口径（稳态 warm-up），不是绝对 budget：`thresholds` 全部原值；`calibration` 改稳态值并记录 warmed 原始样本/方法。`snapshot_environment` 每进程首测多约 3.5s warm-up（第二轮 idle 窗口也已证明不 warm 无法稳定）。
5. 未跑全量 9531 tests；本轮只跑了 133 个 sweep perf node + 原 11 目标所在 8 个测试函数（加 retry），另有 `test_perf_gate.py` 24 passed 与正常模式代表 2 passed。证据详见 §5–§6。
6. 未 commit、未改 GATES/SELF_AUDIT/conftest；tracked 改动 = `app/tests/perf_gate.py`、`app/tests/test_perf_gate.py`、`scripts/perf_gate_baseline.py`、`results/app/perf-gate/BASELINE.json`、本报告；`scripts/perf_gate_merge_captures.py` 为新增 untracked。`results/app/perf.json` 的 M 与无关 untracked 在开工前已存在，未触碰。

## 5. 验证

- `_validate_final.py`（`logs/perf-baseline-2026-12-27/`）通过：
  - 391 checks，`provisional` 标记 0、`capture.provisional=[]`；391/391 `budget_ms`/`metric` 与 HEAD 相同；`thresholds/host/created_at/schema/sweep` 与 HEAD 相同。
  - HEAD 原有 52 条非 provisional entries 逐字段未变；HEAD 339 条 provisional 全部无 `provisional`、`baseline_ms>0`、`capture_rounds=1`、有 `captured_at`/quiet source。
  - `capture-accepted-quiet-2026-12-27-warmed.jsonl` 339 records 均 `env_noisy=false`、所有 env `noisy=false`；逐条复核 `baseline_ms == round(median(round_metrics_ms),4)`、`capture_rounds_ms` 一致、`relative_limit == max(1.25, round(worst/baseline*1.15,2))`、metric/budget 与 HEAD 一致。
  - `baseline_ms > budget_ms` 仅 1 条：`v7_20.engine_15_rounds.sum` 24439.3877 > 15000.0（见 §4）。
  - `perf_gate.load_baseline()` 读新文件，391 条 CheckSpec 以 `perf_gate.measure(..., persist=False, env_provider=lambda r:{'noisy':False})` synthetic 1.0ms 配置加载：**391/391 ok**（仅配置解析，不是性能判定）。
  - 输出：`VALIDATION OK: 391/391 check specs resolve; all provisional cleared; sha256 8c19b288...`；accepted capture sha256 `ad19a21b...`；HEAD `9314b628...`。
- 自测：`python -m pytest app/tests/test_perf_gate.py -q` → **24 passed in 4.88s**（含新增 3 条 warm-up 回归测试）。
- 正常（非 capture）模式抽查：`pytest app/tests/test_bench_replace.py::test_replace_latency_stays_well_under_budget app/tests/test_v6_67_e2e.py::test_q09_timeout_kills_process_and_records -q` → **2 passed in 7.86s**（新 calibration/baseline 在 enforce 下通过）。
- 所有 capture 跑测详情：pilot `9 passed in 62.91s`；rest `123 passed, 1 failed in 469.20s`（仅 v6_58 功能竞态）；retry1 `4 passed in 21.13s`；原 11 目标所在 8 个函数第三轮各 `1 passed`（7.32–46.69s）。

## 6. 证据文件

- 基线：`results/app/perf-gate/BASELINE.json`（391 / 0 provisional，hash 见 §0）。
- 本轮接受 capture（verbatim 339）：`results/app/perf-gate/capture-accepted-quiet-2026-12-27-warmed.jsonl`；首轮接受 5：`capture-accepted-quiet-2026-12-27.jsonl`。
- 本轮原始 capture：`capture-quiet3-2026-12-27-{v6_67,v6_30,v6_34,v6_35,v6_19,v6_23,v7_27,v7_27b,v7_20}.jsonl/.pytest.log`；`capture-sweep-2026-12-27-{p1,rest,retry1}.jsonl/.pytest.log`。此前 rounds 的 rejected/quiet2 文件保留。
- 日志/脚本目录 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-baseline-2026-12-27/`：`_diag_artifact_a.py`、`_diag_artifact_b.py`、`diag-artifact-b.txt`、`_diag_sleepwarm.py`、`_measure_steady_calib.py`、`_map_sweep_tests.py`、`_sweep_test_nodes.json`、`_analyze_merge_candidates.py`、`_analyze_sweep_capture.py`、`_validate_final.py`、`_final_stats.py`、`merge-manifest-2026-12-27-round3.json`、`merge-round3.out.txt`、`BASELINE.before-warmed-merge.json`，以及首轮/第二轮归档脚本。
- 新增 gate 合并工具：`scripts/perf_gate_merge_captures.py`；校准刷新：`scripts/perf_gate_baseline.py --refresh-calibration`。

## 7. 前两轮历史（保留摘要，不改变结论）

- 首轮（HEAD adcf6ec06，63 checks）：fresh-process + ROUNDS=1 重录 5/16（v6_30.projection_impact.p95 141.3336、v6_34.template_list.p95 68.6861、v6_35.spec_list.p95 90.8227、v7_27.views20_create_run_verify_pin.sum 5550.2924、v7_24.q13_shared_block_20_rounds.sum 8039.5601），其余 11 因校准 ratio 噪声被拒。这两轮所有 rejected/quiet2 原始文件仍在 `results/app/perf-gate/`，当时报告已由 84d9c5d81 入库。
- 第二轮（HEAD 151773d84、391 checks/339 provisional 含 sweep 328）：CPU idle 后 fresh-process+ROUNDS=1 再次重试 11 条，全部仍因 python ratio 1.52–1.60 被拒；0 新增。该轮证明“仅降低负载”不能解决，触发本轮 warm-up 修复。
- 首轮之前被拒的 23-record 全量 capture、后续所有 noisy record 均未进入 baseline。

（本报告由子代理 perf-baseline-capture 于 2026-12-27 21:52 Asia/Shanghai 第三轮更新；未 commit。）
