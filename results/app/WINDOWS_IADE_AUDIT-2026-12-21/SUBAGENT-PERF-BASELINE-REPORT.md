# SUBAGENT-PERF-BASELINE-REPORT — provisional perf baseline quiet re-capture

- 首轮时间：2026-12-27 18:39–18:55 Asia/Shanghai（UTC 10:39–10:55）；第二轮重试：2026-12-27 19:18–19:22 Asia/Shanghai（UTC 11:18–11:22）
- 指派：`tree=tree-fab59704479f3feb`，`task=perf-baseline`
- HEAD：首轮开始时 `adcf6ec06e1794fe018cfe2e9315355735502fdd`；第二轮开始时/当前 `151773d843b572bebe757d089fcc1aa538802be2`（lead 已把首轮 5 条重录与 perf-assert-sweep 合入；本代理未 commit）
- 范围：首轮改了 `results/app/perf-gate/BASELINE.json` 的 5 条（已入 HEAD）；第二轮只做被拒重试并更新本报告，**没有改 BASELINE.json**、没有改 GATES/SELF_AUDIT/conftest。

## 0. 结论（做了什么 / 遗留什么 / 第二轮结果）

- **原 16 条 provisional → 首轮重录 5 条真实 quiet 测量并删除其 provisional；第二轮（CPU idle 后 fresh process + ROUNDS=1）重试剩余 11 条，0 条新接受，仍 11 条 provisional。0 条用被噪声污染的值。**
- 当前 HEAD 的 `BASELINE.json` 因另一条工作流 `perf-assert-sweep` 新增 328 条，共 **391 checks / 339 provisional**（`sweep.task=perf-assert-sweep`、`added_checks=328`）；其中本任务的原 16 条里 5 条已是 quiet baseline、11 条仍 provisional，均原样保留。新增的 328 条不在本任务范围，未动。
- 当前 `BASELINE.json`（=HEAD，第二轮未改）sha256：`671206ca5560e4184f9f07399e0237d30d7cf540e5dbbd96f54b3a1df645bc6d`。首轮合并后当时哈希 `76e9e556eac567410cd56f81dcb9b7c24450d9e6b1bb059597b9812795f10429`（63 checks）已被上述 HEAD 推进取代，仅作历史记录。
- 接受的 quiet capture 汇总 sha256：`9b37983adf3204e8bb1faede1ba47a5cd806a0cd2114f949bb1a8130ea8470ef`。
- 全程没有使用 `--allow-noisy`，没有伪造/手填测量值，也没有把 provisional 预算当基线改成数字；未 commit。

## 1. 已重录并合入的 5 条（首轮，真实测量，全部 preflight `env_noisy=false`）

| check | metric | budget_ms（未变） | 旧 provisional baseline | 新 baseline_ms | relative_limit | 捕获轮次与逐轮 metric | recorded_at (UTC) |
|---|---|---:|---:|---:|---:|---|---|
| `v6_30.projection_impact.p95` | p95 | 200 | 200 | **141.3336** | 1.25 | rounds=1，[141.3336] | 2026-12-27T10:45:58Z |
| `v6_34.template_list.p95` | p95 | 100 | 100 | **68.6861** | 1.25 | rounds=1，[68.6861] | 2026-12-27T10:45:36Z |
| `v6_35.spec_list.p95` | p95 | 150 | 150 | **90.8227** | 1.25 | rounds=1，[90.8227] | 2026-12-27T10:45:45Z |
| `v7_27.views20_create_run_verify_pin.sum` | sum | 15000 | 15000 | **5550.2924** | 1.25 | rounds=1，[5550.2924] | 2026-12-27T10:46:08Z |
| `v7_24.q13_shared_block_20_rounds.sum` | sum | 15000 | 15000 | **8039.5601** | 1.25 | rounds=1，[8039.5601] | 2026-12-27T10:48:36Z |

每条被接受记录的 preflight 证据（`environments[0]`；参考 calibration 仍为 python_cpu_ms=33.96 / core_spawn_ms=9.255）：

| check | preflight captured_at (UTC) | cpu_busy_pct | python_cpu_ms（ratio） | core_spawn_ms（ratio） | noisy / reasons | 原始 attempt 文件 |
|---|---|---:|---|---|---|---|
| `v6_30.projection_impact.p95` | 2026-12-27T10:45:55Z | 10.2 | 34.844（1.026） | 13.591（1.469） | false / [] | `capture-quiet-2026-12-27-v6_30-r1.jsonl` |
| `v6_34.template_list.p95` | 2026-12-27T10:45:35Z | 19.3 | 34.313（1.010） | 10.675（1.153） | false / [] | `capture-quiet-2026-12-27-v6_34.jsonl` |
| `v6_35.spec_list.p95` | 2026-12-27T10:45:44Z | 16.8 | 33.529（0.987） | 11.606（1.254） | false / [] | `capture-quiet-2026-12-27-v6_35.jsonl` |
| `v7_27.views20_create_run_verify_pin.sum` | 2026-12-27T10:46:03Z | 10.8 | 34.121（1.005） | 10.052（1.086） | false / [] | `capture-quiet-2026-12-27-v7_27-r1.jsonl` |
| `v7_24.q13_shared_block_20_rounds.sum` | 2026-12-27T10:48:28Z | 14.8 | 33.408（0.984） | 10.533（1.138） | false / [] | `capture-quiet-2026-12-27-v7_24-r1c.jsonl` |

注：`v6_30.projection_impact` 的 `calibration_ratio=1.469` 来自 core_spawn ratio（阈值 1.60），python ratio 1.026 低于 1.35，故 gate 判定不 noisy；`snapshot_environment` 用各自阈值判 `noisy`，此处如实引用 gate 结果。

## 2. 剩余 11 条 provisional（两轮都被 gate preflight 判噪，全部保持原样）

下表被拒读数是**未采用、没有写入 baseline 的证据**；这些条目的 `baseline_ms` 仍是原标称预算，`provisional: true`、`relative_limit: 1.3`、source 原样未动。第二轮为 lead 通知其他子代理停止后（fresh snapshot：busy 12.1%，python_cpu_ratio=1.009，core_spawn_ratio=0.91 → noisy=false）做的 fresh-process + `NF_PERF_GATE_ROUNDS=1`/`NF_PERF_GATE_CAPTURE_ROUNDS=1` 尝试。

| 仍 provisional 的 check | 保留 baseline_ms=budget_ms | 第二轮被拒 measured（未采用） | 第二轮 preflight（busy / python ratio / spawn ratio） | 首轮被拒读数与原因（历史） |
|---|---:|---:|---|---|
| `v6_19.reference_impact.max` | 900 | 262.3042 | 6.4% / 1.569 / 1.330 → python ratio>1.35 | 267.5452；py 1.532 + spawn 1.738 |
| `v6_23.digest_sha.avg` | 20 | 0.036 | 9.6% / 1.546 / 1.444 → python ratio>1.35 | 0.0364；py 1.529 |
| `v6_30.digest_recompute.min` | 50 | 2.3362 | 11.7% / 1.527 / 1.263 → python ratio>1.35 | 2.4136；py 1.600 |
| `v6_30.projection_reproject.sum` | 500 | 170.2477 | 19.9% / 1.534 / 1.403 → python ratio>1.35 | 165.0066；py 1.546 |
| `v6_34.template_start.p95` | 300 | 26.3838 | 9.1% / 1.596 / 1.368 → python ratio>1.35 | 19.482；py 1.644 |
| `v6_35.preview_40.p95` | 200 | 27.2965 | 5.5% / 1.550 / 1.365 → python ratio>1.35 | 19.4711；py 1.524 |
| `v6_67.timeout_kill.elapsed` | 3500 | 1900.357 | 2.7% / 1.570 / 1.353 → python ratio>1.35 | 1801.3264 py1.569、1837.2177 py1.586 |
| `v7_20.cli_main_flow.sum` | 30000 | 3051.0218 | 6.7% / 1.550 / 1.327 → python ratio>1.35 | 2992.3543；py 1.538 |
| `v7_20.engine_15_rounds.sum` | 15000 | 24391.5855 | 4.8% / 1.520 / 1.360 → python ratio>1.35 | 23856.5541；py 1.578 + spawn 1.704 |
| `v7_27.verify_20_views.sum` | 10000 | 254.6926 | 4.9% / 1.532 / 1.309 → python ratio>1.35 | 242.7186；py 1.579 |
| `v7_27.views20_run.sum` | 10000 | 6033.6138 | 8.6% / 1.526 / 1.405 → python ratio>1.35 | 5858.2676；py 1.527 |

第二轮 11 条目标记录全部 `env_noisy=true`，gate reasons 全是 `python_cpu_calibration_ratio=1.52–1.60>1.35`；busy 2.7–19.9% 均低于 30%，spawn ratio 均低于 1.6。**第二轮新增接受 = 0。**

仍未 provisional（原文）：`v6_19.reference_impact.max`, `v6_23.digest_sha.avg`, `v6_30.digest_recompute.min`, `v6_30.projection_reproject.sum`, `v6_34.template_start.p95`, `v6_35.preview_40.p95`, `v6_67.timeout_kill.elapsed`, `v7_20.cli_main_flow.sum`, `v7_20.engine_15_rounds.sum`, `v7_27.verify_20_views.sum`, `v7_27.views20_run.sum`。

## 3. Capture 过程（含两轮全部拒绝记录）

按 `app/tests/perf_gate.py` 与 `scripts/perf_gate_baseline.py` 文档：设 `NF_PERF_GATE_CAPTURE`，跑 perf 测试，由 gate 把每轮 metric + preflight 快照写入 JSONL；任何 noisy preflight 的 capture 都不能作为 quiet reference（builder 默认拒绝）。

1. **全量首测（被拒）**：`NF_PERF_GATE_CAPTURE=…/capture-quiet-2026-12-27.jsonl`、`NF_PERF_GATE_CAPTURE_ROUNDS=1`（普通 measure 仍按 baseline `max_rounds=3` 跑 3 轮；声明 `max_rounds=1` 的 one-shot 仍为 1 轮），一次 pytest 跑 9 个 perf 测试函数（16 条目标 + 同测试内 7 条非 provisional 记录），`9 passed in 234.58s`，共 23 records —— **23/23 全部 `env_noisy=true`**（python_cpu_calibration_ratio 1.52–1.68，阈值 1.35；busy 2.2–26.7% 本身未超 30%）。已标记 `capture-REJECTED-noisy-2026-12-27T1039.jsonl`，未用 `--allow-noisy` 入库。
2. **v6_30 默认轮次重试（被拒）**：单独 pytest 重跑，3 条记录仍全部 noisy（`capture-REJECTED-noisy-2026-12-27T1044-v6_30.jsonl`）。
3. **首轮逐测试 fresh-process 单轮重试**：`NF_PERF_GATE_CAPTURE_ROUNDS=1` 且 `NF_PERF_GATE_ROUNDS=1`，每个测试函数单独启一个新 pytest 进程、单独 capture 文件。**只接受 preflight 每个 round 都 `noisy=false` 的记录**；同一 capture 文件里若某些 check 的 preflight noisy，则该 check 的读数明确拒绝、仍保留其 provisional。共 12 个单轮尝试文件（另有 2 个首轮整体被拒文件），得到 5 条干净记录（见 §1）。
4. 首轮没有任何一次使用 `--allow-noisy`；也没有用拒绝记录的 measured 值改写 `baseline_ms`。首轮 `v6_23-r1` 里非目标的 `v6_23.number_eval.sum.max` 有一条干净记录，但它是非 provisional 条目，按“只重录 provisional”的约束**未采用、未改动**。
5. **第二轮重试（被拒，0 新增）**：lead 于 2026-12-27 19:18 左右通知其他子代理已停止、CPU idle 后，本代理重新做 fresh snapshot（busy 12.1%、python_cpu_ratio 1.009、core_spawn_ratio 0.91 → noisy=false），随后对 8 个含目标 11 条的测试函数分别启动 fresh pytest 进程，设 `NF_PERF_GATE_ROUNDS=1` 与 `NF_PERF_GATE_CAPTURE_ROUNDS=1`，每条 1 轮。8 次 pytest 均 `1 passed`（耗时 3.73–42.44s）；新写 `capture-quiet2-2026-12-27-<tag>.jsonl`（tags：`v6_67`, `v6_30`, `v6_34`, `v6_35`, `v6_19`, `v6_23`, `v7_27`, `v7_20`），共 22 records。**11 条目标记录全部 `env_noisy=true`（python_cpu_calibration_ratio 1.52–1.60>1.35），0 条新接受。** 同轮测试内非目标且 preflight quiet 的 5 条记录（`v6_30.projection_impact.p95` 149.0513、`v6_34.template_list.p95` 73.1391、`v6_35.spec_list.p95` 102.6741、`v6_23.number_eval.sum.max` 90.497、`v7_27.views20_create_run_verify_pin.sum` 5864.8062）均不是 provisional 目标（已是既有 baseline 条目），按“只对 provisional 检查重录”未采用、未改动；其余非目标记录也 noisy、全部拒绝。

尝试文件（全部在 `results/app/perf-gate/`，`.pytest.log` 同名对应；`*REJECTED*` 为首轮整体被拒，`capture-quiet-*` 为首轮逐检查筛选尝试原件，`capture-quiet2-*` 为第二轮重试原件）：

- 首轮整体被拒：`capture-REJECTED-noisy-2026-12-27T1039.jsonl`（9 tests，23 records，全 noisy）、`capture-REJECTED-noisy-2026-12-27T1044-v6_30.jsonl`（3 records，全 noisy）。
- 首轮单轮尝试：`capture-quiet-2026-12-27-v6_67.jsonl`（拒）、`…-v6_34.jsonl`（list 接受 / start 拒）、`…-v6_35.jsonl`（spec_list 接受 / preview_40 拒）、`…-v6_30-r1.jsonl`（impact 接受 / reproject、digest 拒）、`…-v7_27-r1.jsonl`（create_run_verify_pin 接受 / run、verify 拒）、`…-v6_19-r1.jsonl`（拒）、`…-v6_23-r1.jsonl`（目标 digest_sha 拒）、`…-v7_20-r1.jsonl`（两条都拒）、`…-v7_24-r1.jsonl`（拒）、`…-v7_24-r1b.jsonl`（拒）、`…-v7_24-r1c.jsonl`（接受）、`…-v6_67-r1b.jsonl`（拒）。
- 第二轮重试（全部拒）：`capture-quiet2-2026-12-27-v6_67.jsonl`、`…-v6_30.jsonl`、`…-v6_34.jsonl`、`…-v6_35.jsonl`、`…-v6_19.jsonl`、`…-v6_23.jsonl`、`…-v7_27.jsonl`、`…-v7_20.jsonl`（及同名 `.pytest.log`）。
- 首轮干净汇总证据：`capture-accepted-quiet-2026-12-27.jsonl`（恰好 5 条，来自首轮 `check_id ∈ 原16条provisional` 且 `env_noisy=false` 且所有 environments `noisy=false` 的记录，字段原样）；第二轮没有新增 accepted。
- gate 的 `sessions/session-<pid>.jsonl` 保留 rounds 原始落盘；第二轮因 PID 复用，gate 把新记录追加进了两个已 tracked 的旧 session 文件（`session-13704.jsonl`、`session-16256.jsonl`），并新建 6 个 untracked session 文件（见 §5 状态说明）。

### 3.1 为什么持续判噪（两轮证据；仅用于归因，不改 gate 阈值/校准）

- ds.exe 已不在；首轮前独立 fresh `snapshot_environment`：busy 8.3%，python_cpu_ms 34.957（ratio 1.029），core_spawn ratio 0.901 → noisy false；首测结束后 fresh 快照又回到 ratio 0.972–1.002 → noisy false。第二轮前 CPU 更低（load 3%，snapshot busy 12.1%）仍 quiet false。
- 进程内连续复测（归档脚本 `_diag_drift.py`，输出 `logs/perf-baseline-2026-12-27/diag-calibration-drift.txt`）：前 4 个样本 33.49–35.89ms，从第 5 个样本起持续为 51.6–55.6ms（busy 仅 6–25%）；fresh 进程短时测量则始终 ~34ms。
- 第二轮在其他人停止后的 idle 窗口再次复现：`v6_67` 整条测试仅 3.73s，preflight 时 busy 仅 2.7%，python ratio 仍 1.569>1.35；所有 11 条第二轮目标的 python ratio 1.52–1.60，而 spawn ratio 最高 1.444，均 <1.6。即：**持续工作几秒后，本机进程内 python CPU calibration 从 ~34ms 掉到 ~52ms（ratio≈1.53>1.35）**，与 ds.exe 或其他子代理负载无关，是同一进程内持续负载后降速。因此不能用 `--allow-noisy` 绕过（文档规定那只能做证据、不能做 quiet reference），也不能拿被污染读数做 baseline。

## 4. 合并方式（与脚本直接路径的偏差）

- 首轮没有直接运行 `python scripts/perf_gate_baseline.py` 覆盖 `BASELINE.json`：`build_baseline_from_capture` 输出的是“只含本 capture checks”的新文档（只有 5 条），直接覆盖会丢掉其余 58 条（当时）、并重算 calibration/thresholds。
- 首轮实际：把 5 条干净原始记录原样汇为 `capture-accepted-quiet-2026-12-27.jsonl`，用 canonical `perf_gate.build_baseline_from_capture(accepted_capture, preview_path)` 按 builder 语义派生每条 `baseline_ms = median(round_metrics_ms)`、`relative_limit = max(1.25, worst/baseline*1.15)`、`capture_rounds_ms`、`capture_rounds`、`captured_at`（preview 存于 `logs/perf-baseline-2026-12-27/builder_preview_accepted.json`）；然后把 **仅这 5 条** 原 provisional 条目的 `baseline_ms`/`relative_limit` 替换为派生值，删除其 `provisional` 键与旧占位 `source`，写入新的 quiet-capture `source` 溯源；当时其余 58 条 checks 与 `thresholds`/`calibration`/`host`/`created_at` 原样保留。这 5 条及 metadata 已由 lead 合入 HEAD。
- 归档合并脚本：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-baseline-2026-12-27/_merge_quiet_capture.py`（首轮存档记录，带“merge 前必须等于 HEAD adcf6ec06”的断言，只对首轮前快照有意义，不要对当前文件重跑）。
- 首轮顶层 `capture` 元数据更新（现仍在 HEAD）：`mode: quiet-reference-sources+quiet-capture`，`records: 5`，`checks` 随 sweep 现为 391，`provisional` 列表含 339 条（原 11 + sweep 328）；`quiet_capture` 保留 accepted_file、accepted_checks、rounds_per_check=1、all_preflight_noisy_false=true、env、首轮 rejected_attempts 清单；`note` 追加首轮 5/16 与 11 遗留说明。**第二轮未改这些 metadata**（第二轮只有被拒证据，无 accepted 可合并）；第二轮证据在报告、`capture-quiet2-*`、日志与 session 原始落盘。

### 设计偏差（如实列出）

1. **5 条新 baseline 都是 1 轮**（gate 默认 capture 为 3 轮）：因持续负载几秒后 python calibration 即 >1.35，3 轮 capture 的所有记录都被判 noisy；only 单轮 fresh-process 的干净 preflight 可用。因此 `baseline_ms` 就是该 1 轮 metric（median of 1 round），没有跨轮 spread。
2. **新 5 条 `relative_limit` 为 1.25**：由 canonical builder 公式在 single-round spread=1.0 时得到 `max(1.25, 1.0*1.15)=1.25`，比原 provisional/其他条目的 1.3 略严（收紧，不是放宽）；`budget_ms` 全未动。
3. **`calibration` 未改成这批 capture 的环境自测值**：保留原安静快照 calibration（python_cpu_ms=33.96、core_spawn_ms=9.255）与 thresholds，避免改变全仓 gate 的噪声判定口径；本次被接受记录的 preflight 就是在该原口径下通过 `noisy=false` 的。
4. 5 条接受条目删除了 `provisional` 键（而非写 false），并替换原占位 source 为 quiet-capture 溯源；11 条剩余条目的 source/provisional/baseline 原样保留。
5. 第二轮遵守“能录多少录多少、仍拒绝任何 noisy”：全部 11 条被拒后没有为了凑数改 BASELINE、没有采用噪声读数、没有修改 gate 阈值/校准；当前 BASELINE 与 HEAD 完全一致。
6. 未 commit、未改 GATES/SELF_AUDIT/conftest；新证据文件为 untracked 增补，留给 lead 统一处理。

## 5. 验证（baseline / checks / 自测）

- **当前 HEAD 状态校验（第二轮，`logs/perf-baseline-2026-12-27/_validate_round2.py` 重新运行通过）**：
  - `BASELINE.json` 与 `git show HEAD:results/app/perf-gate/BASELINE.json` 完全相等（第二轮未改 baseline）；`checks=391`、`provisional=339`、`capture.provisional` 与 checks 的 provisional 标记集合一致。
  - 原 16 条状态：5 条 accepted（无 `provisional`、`capture_rounds=1`、`capture_rounds_ms==[baseline_ms]`、baseline_ms 依次 141.3336 / 68.6861 / 90.8227 / 5550.2924 / 8039.5601）保留；11 条目标均 `provisional=true`、`baseline_ms==budget_ms`（900/20/50/500/300/200/3500/30000/15000/10000/10000）、`relative_limit=1.3`。
  - 第二轮 8 个 capture 文件、11 条目标记录均存在且全部 `env_noisy=true`（每条至少一个 environment noisy）；0 条新 accepted。
  - `perf_gate.load_baseline()` 读当前文件；用 391 条 checks 的 metric/budget 构造 `CheckSpec` 调 `perf_gate.measure(..., baseline=doc, persist=False, max_rounds=1)`：**391/391 配置解析通过**、无 `PerfGateConfigError`（synthetic 1.0ms 仅验证配置/加载，不当作性能判定）。输出：`VALIDATION OK: all 391 baseline checks load and pass CheckSpec resolution via perf_gate.measure (synthetic 1.0ms config check only)`；`BASELINE sha256 671206ca5560e4184f9f07399e0237d30d7cf540e5dbbd96f54b3a1df645bc6d`；`current HEAD 151773d843b572bebe757d089fcc1aa538802be2`。
- **首轮历史验证**（HEAD adcf6ec06、63 checks 当时）：`_validate_baseline_merge.py` 通过，输出 `VALIDATION OK: checks= 63 changed= 5 provisional= 11 config-load via perf_gate.measure OK for all 63`；该脚本断言语义绑定当时 HEAD，已不再适用于当前 391-check HEAD，只作历史存档。
- **自测**：当前 HEAD 重新运行 `python -m pytest app/tests/test_perf_gate.py -q --tb=short` → **21 passed in 1.13s**（首轮当时为 17 passed in 0.86s，HEAD 推进后新增测试）。
- **功能跑测**：首轮全量 `9 passed in 234.58s`；两轮各 fresh-process 单轮尝试均 `1 passed`（各自 capture/pytest log 保留）。这些测试在 capture 模式下 `enforce` 不抛红，但只有首轮 5 条记录的 preflight 被判 quiet；其余即使测试 passed 也明确 rejected。
- **工作区状态（重要，供 lead 提交时参考）**：本轮未改 `BASELINE.json`；`git status` 显示 tracked 改动为本报告 + `sessions/session-13704.jsonl`、`sessions/session-16256.jsonl`（这是 gate `_record` 在第二轮因 PID 复用自动追加的记录，记录时间 2026-12-27T11:18Z 前后，不是手改；其余 session 是新 untracked 文件 `session-15572/16532/24036/24520/3212/5408.jsonl`）。此外 untracked 增补：8 个 `capture-quiet2-2026-12-27-*.jsonl` 及同名 `.pytest.log`、本报告目录下新校验脚本 `_inspect_new_baseline.py`/`_validate_round2.py`。工作区原有 `M results/app/perf.json` 与若干无关 untracked（`.ptc-scan-tmp.py`、`.ptc-tmp/`、`SUBAGENT-A05-REPORT.md`、`ux-p2-share-out/`）在开工前就存在，未触碰。

## 6. 证据清单 / 遗留

- 证据目录：`results/app/perf-gate/`：`BASELINE.json`（当前=HEAD，391 checks / 339 provisional）、`capture-accepted-quiet-2026-12-27.jsonl`（5 条 accepted）、`capture-REJECTED-noisy-2026-12-27T1039.jsonl/.pytest.log`、`capture-REJECTED-noisy-2026-12-27T1044-v6_30.jsonl/.pytest.log`、首轮 `capture-quiet-2026-12-27-*.jsonl/.pytest.log`（含被拒与混合尝试）、第二轮 `capture-quiet2-2026-12-27-*.jsonl/.pytest.log`（8 个测试函数，11 条目标全拒）、`sessions/session-*.jsonl`。
- 审计日志/脚本目录：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-baseline-2026-12-27/`：`_merge_quiet_capture.py`（首轮存档）、`_validate_baseline_merge.py`（首轮历史）、`_validate_round2.py`（当前验证，可重跑）、`_inspect_new_baseline.py`、`_summarize_capture.py`、`_report_data.py`、`_diag_drift.py`、`_rounds_check.py`、`diag-calibration-drift.txt`、`builder_preview_accepted.json`。
- **遗留 11 条 provisional** 需在“持续进程内 python CPU calibration 能保持 ≤1.35”的安静条件/机器上，或 gate 有官方冷却支持后，再经 `NF_PERF_GATE_CAPTURE` quiet capture 替换；second round 已证明仅“其他进程停止/CPU load 低”不足以让同一进程内持续工作几秒后的 python calibration 达标。在那之前保持 `provisional=true` + 未改预算为保守参考，不用噪声读数。

（本报告由子代理 perf-baseline-capture 首轮写于 2026-12-27 18:xx，第二轮重试后更新于 2026-12-27 19:22 Asia/Shanghai；未 commit。）
