# SUBAGENT-PERF-BASELINE-REPORT — provisional perf baseline quiet re-capture

- 时间：2026-12-27 18:39–18:55 Asia/Shanghai（UTC 10:39–10:55）
- 指派：`tree=tree-fab59704479f3feb`，`task=perf-baseline`
- HEAD：`adcf6ec06e1794fe018cfe2e9315355735502fdd`（未改动、未 commit）
- 范围：只动了 `results/app/perf-gate/BASELINE.json`（tracked）与 perf-gate/审计日志证据；未动 GATES、SELF_AUDIT、conftest。

## 0. 结论（做了什么 / 遗留什么）

- **16 条 provisional → 重录 5 条真实 quiet 测量并删除其 provisional 标记；剩余 11 条仍 provisional，0 条用被噪声污染的值。**
- 全部 63 条 checks 的 `budget_ms`、`metric` 未变；`thresholds`、`calibration`、`host`、`created_at`、47 条原有非 provisional 条目、11 条剩余 provisional 条目均与 HEAD 逐字段相同。
- 新 `BASELINE.json` sha256：`76e9e556eac567410cd56f81dcb9b7c24450d9e6b1bb059597b9812795f10429`（63 checks，11 provisional）。
- 接受的 quiet capture sha256：`9b37983adf3204e8bb1faede1ba47a5cd806a0cd2114f949bb1a8130ea8470ef`。
- 未 commit；没有 `--allow-noisy`，没有伪造/手填测量值，也没有把 provisional 预算当基线改成数字。

## 1. 已重录并合入的 5 条（真实测量，全部 preflight `env_noisy=false`）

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

## 2. 剩余 11 条 provisional（全部因测量时 preflight 判噪而保留）

下表最后一列是**被拒绝的尝试读数（只作证据，没有写入 baseline）**；这些条目的 `baseline_ms` 仍是原标称预算，`provisional: true`、`relative_limit: 1.3`、source 原样未动。

| 仍 provisional 的 check | 保留 baseline_ms=budget_ms | 最后一次被拒尝试 measured（未采用） | 被拒原因（gate preflight） |
|---|---:|---:|---|
| `v6_19.reference_impact.max` | 900 | 267.5452 | python_cpu_ratio=1.532>1.35；core_spawn_ratio=1.738>1.60 |
| `v6_23.digest_sha.avg` | 20 | 0.0364 | python_cpu_ratio=1.529>1.35 |
| `v6_30.digest_recompute.min` | 50 | 2.4136 | python_cpu_ratio=1.600>1.35 |
| `v6_30.projection_reproject.sum` | 500 | 165.0066 | python_cpu_ratio=1.546>1.35 |
| `v6_34.template_start.p95` | 300 | 19.482 | python_cpu_ratio=1.644>1.35 |
| `v6_35.preview_40.p95` | 200 | 19.4711 | python_cpu_ratio=1.524>1.35 |
| `v6_67.timeout_kill.elapsed` | 3500 | 1837.2177（另一次 1801.3264 也被拒） | python_cpu_ratio=1.586>1.35（另次 1.569） |
| `v7_20.cli_main_flow.sum` | 30000 | 2992.3543 | python_cpu_ratio=1.538>1.35 |
| `v7_20.engine_15_rounds.sum` | 15000 | 23856.5541 | python_cpu_ratio=1.578>1.35；core_spawn_ratio=1.704>1.60 |
| `v7_27.verify_20_views.sum` | 10000 | 242.7186 | python_cpu_ratio=1.579>1.35 |
| `v7_27.views20_run.sum` | 10000 | 5858.2676 | python_cpu_ratio=1.527>1.35 |

仍未 provisional（原文）：`v6_19.reference_impact.max`, `v6_23.digest_sha.avg`, `v6_30.digest_recompute.min`, `v6_30.projection_reproject.sum`, `v6_34.template_start.p95`, `v6_35.preview_40.p95`, `v6_67.timeout_kill.elapsed`, `v7_20.cli_main_flow.sum`, `v7_20.engine_15_rounds.sum`, `v7_27.verify_20_views.sum`, `v7_27.views20_run.sum`。

## 3. Capture 过程（含拒绝记录）

按 `app/tests/perf_gate.py` 与 `scripts/perf_gate_baseline.py` 文档：设 `NF_PERF_GATE_CAPTURE`，跑 perf 测试，由 gate 把每轮 metric + preflight 快照写入 JSONL；任何 noisy preflight 的 capture 都不能作为 quiet reference（builder 默认拒绝）。

1. **全量首测（被拒）**：`NF_PERF_GATE_CAPTURE=…/capture-quiet-2026-12-27.jsonl`、`NF_PERF_GATE_CAPTURE_ROUNDS=1`（普通 measure 仍按 baseline `max_rounds=3` 跑 3 轮；声明 `max_rounds=1` 的 one-shot 仍为 1 轮），一次 pytest 跑 9 个 perf 测试函数（16 条目标 + 同测试内 7 条非 provisional 记录），`9 passed in 234.58s`，共 23 records —— **23/23 全部 `env_noisy=true`**（python_cpu_calibration_ratio 1.52–1.68，阈值 1.35；busy 2.2–26.7% 本身未超 30%）。已在文件名标记 `capture-REJECTED-noisy-2026-12-27T1039.jsonl`，未用 `--allow-noisy` 入库。
2. **v6_30 默认轮次重试（被拒）**：单独 pytest 重跑，3 条记录仍全部 noisy（capture 记为 `capture-REJECTED-noisy-2026-12-27T1044-v6_30.jsonl`）。
3. **逐测试 fresh-process 单轮重试**：`NF_PERF_GATE_CAPTURE_ROUNDS=1` 且 `NF_PERF_GATE_ROUNDS=1`，每个测试函数单独启一个新 pytest 进程、单独 capture 文件。**只接受 preflight 每个 round 都 `noisy=false` 的记录**；同一 capture 文件里若某些 check 的 preflight noisy，则该 check 的读数明确拒绝、仍保留其 provisional（文件保留为证据，不整体算作 quiet）。共做 11 个尝试文件（见下），得到 5 条干净记录。
4. 期间没有任何一次使用 `--allow-noisy`；也没有用拒绝记录的 measured 值改写 `baseline_ms`。`v6_23-r1` 里非目标的 `v6_23.number_eval.sum.max` 有一条干净记录，但它是非 provisional 条目，按“只重录 provisional”的约束**未采用、未改动**。

尝试文件（全部在 `results/app/perf-gate/`，`.pytest.log` 同名对应；`*REJECTED*` 为整体被拒，`capture-quiet-*` 为逐检查筛选的尝试原件）：

- 被拒整体：`capture-REJECTED-noisy-2026-12-27T1039.jsonl`（9 tests，23 records，全 noisy）、`capture-REJECTED-noisy-2026-12-27T1044-v6_30.jsonl`（3 records，全 noisy）。
- 单轮尝试：`capture-quiet-2026-12-27-v6_67.jsonl`（拒）、`…-v6_34.jsonl`（list 接受 / start 拒）、`…-v6_35.jsonl`（spec_list 接受 / preview_40 拒）、`…-v6_30-r1.jsonl`（impact 接受 / reproject、digest 拒）、`…-v7_27-r1.jsonl`（create_run_verify_pin 接受 / run、verify 拒）、`…-v6_19-r1.jsonl`（拒）、`…-v6_23-r1.jsonl`（目标 digest_sha 拒）、`…-v7_20-r1.jsonl`（两条都拒）、`…-v7_24-r1.jsonl`（拒）、`…-v7_24-r1b.jsonl`（拒）、`…-v7_24-r1c.jsonl`（接受）、`…-v6_67-r1b.jsonl`（拒）。
- 汇总干净证据：`capture-accepted-quiet-2026-12-27.jsonl`（恰好 5 条，来自上述尝试里 `check_id ∈ 原16条provisional` 且 `env_noisy=false` 且所有 environments `noisy=false` 的记录，字段原样）。
- gate 的 `sessions/session-<pid>.jsonl` 也保留了这些 rounds 的原始落盘。

### 3.1 为什么持续判噪（诊断证据，仅用于归因，不改 gate 阈值/校准）

- ds.exe 已不在；首测前独立 fresh `snapshot_environment`：busy 8.3%，python_cpu_ms 34.957（ratio 1.029），core_spawn ratio 0.901 → noisy false；首测结束后 fresh 快照又回到 ratio 0.972–1.002 → noisy false。
- 进程内连续复测（归档脚本 `_diag_drift.py`，输出 `logs/perf-baseline-2026-12-27/diag-calibration-drift.txt`）：前 4 个样本 33.49–35.89ms，从第 5 个样本起持续为 51.6–55.6ms（busy 仅 6–25%）；fresh 进程短时测量则始终 ~34ms。即：**持续工作几秒后，本机进程内 python CPU calibration 从 ~34ms 掉到 ~52ms（ratio≈1.53>1.35）**，于是 3 轮/长测试的后续 preflight 必然被判 noisy；这不是 ds.exe 占用，也不能用 `--allow-noisy` 绕过（文档规定那只能做证据、不能做 quiet reference）。因此按任务要求：拒绝被污染 capture，保留 provisional；只接收真正 preflight 干净的记录。

## 4. 合并方式（与脚本直接路径的偏差）

- 没有直接运行 `python scripts/perf_gate_baseline.py` 覆盖 `BASELINE.json`：`build_baseline_from_capture` 输出的是“只含本 capture checks”的新文档（只有 5 条），直接覆盖会丢掉其余 58 条、并重算 calibration/thresholds。
- 实际：把 5 条干净原始记录原样汇为 `capture-accepted-quiet-2026-12-27.jsonl`，用 canonical `perf_gate.build_baseline_from_capture(accepted_capture, preview_path)` 按 builder 语义派生每条 `baseline_ms = median(round_metrics_ms)`、`relative_limit = max(1.25, worst/baseline*1.15)`、`capture_rounds_ms`、`capture_rounds`、`captured_at`（preview 存于 `logs/perf-baseline-2026-12-27/builder_preview_accepted.json`）；然后把 **仅这 5 条** 原 provisional 条目的 `baseline_ms`/`relative_limit` 替换为派生值，删除其 `provisional` 键与旧占位 `source`，写入新的 quiet-capture `source` 溯源；其余 58 条 checks 与 `thresholds`/`calibration`/`host`/`created_at` 原样保留。
- 归档合并脚本：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-baseline-2026-12-27/_merge_quiet_capture.py`（存档记录，带“merge 前必须等于 HEAD”的断言，不要对已合并文件重跑）。
- 顶层 `capture` 元数据更新：`mode: quiet-reference-sources+quiet-capture`，`records: 5`，`checks: 63`，`provisional` 更新为剩余 11 条；新增 `quiet_capture`（accepted_file、accepted_checks、rounds_per_check=1、all_preflight_noisy_false=true、env、rejected_attempts 清单）；`note` 追加本次 5/16 与 11 遗留说明；新增 `updated_at: 2026-12-27T10:49:17+00:00`。

### 设计偏差（如实列出）

1. **5 条新 baseline 都是 1 轮**（gate 默认 capture 为 3 轮）：因持续负载几秒后 python calibration 即 >1.35，3 轮 capture 的所有记录都被判 noisy；only 单轮 fresh-process 的干净 preflight 可用。因此 `baseline_ms` 就是该 1 轮 metric（median of 1 round），没有跨轮 spread。
2. **新 5 条 `relative_limit` 为 1.25**：由 canonical builder 公式在 single-round spread=1.0 时得到 `max(1.25, 1.0*1.15)=1.25`，比原 provisional/其他条目的 1.3 略严（收紧，不是放宽）；`budget_ms` 全未动。
3. **`calibration` 未改成这批 capture 的环境自测值**：保留原安静快照 calibration（python_cpu_ms=33.96、core_spawn_ms=9.255）与 thresholds，避免改变全仓 gate 的噪声判定口径；本次被接受记录的 preflight 就是在该原口径下通过 `noisy=false` 的。
4. 5 条接受条目删除了 `provisional` 键（而非写 false），并替换原占位 source 为 quiet-capture 溯源；11 条剩余条目的 source/provisional/baseline 原样保留。
5. 未 commit、未改 GATES/SELF_AUDIT/conftest；新证据文件为 untracked 增补，留给 lead 统一处理。

## 5. 验证（baseline / checks / 自测）

- 归档验证脚本 `logs/perf-baseline-2026-12-27/_validate_baseline_merge.py` 重新运行通过：
  - `created_at`/`host`/`calibration`/`thresholds`/`note` 以外的未涉及字段与 HEAD 相等；全部 63 条 `metric`、`budget_ms` 与 HEAD 相同；仅 5 条 check 对象变化；11 条剩余 provisional 与 47 条原非 provisional 逐字段等于 HEAD；`capture.provisional` 与 checks 上 provisional 标记一致。
  - 5 条新 baseline 逐条等于 accepted capture 的 `median(round_metrics_ms)`（round 值四舍五入到 4 位）；`capture_rounds_ms` 与原始记录一致；5 条接受 record 均 `rounds=1`、`env_noisy=false`、所有 environment `noisy=false`、`baseline_ms <= budget_ms`。
  - 用 `perf_gate.load_baseline()` 读新文件，并以 63 条 checks 的 metric/budget 构造 `CheckSpec` 调 `perf_gate.measure(..., baseline=doc, persist=False, max_rounds=1)`：63/63 配置解析通过、无 `PerfGateConfigError`（仅验证配置/加载，不当作性能判定）。
  - 输出：`VALIDATION OK: checks= 63 changed= 5 provisional= 11 config-load via perf_gate.measure OK for all 63`；hash 见上。
- 自测：`python -m pytest app/tests/test_perf_gate.py -q --tb=short` → `17 passed in 0.86s`。
- 功能跑测：首测全量 `9 passed in 234.58s`；各 fresh-process 单轮尝试均 `1 passed`（各自的 capture/pytest log 保留）。这些测试在 capture 模式下 `enforce` 不抛红，但只有上面 5 条记录的 preflight 被判 quiet；其余即使测试 passed 也明确 rejected。
- `git diff --numstat -- results/app/perf-gate/BASELINE.json`：`75  30`；本次 tracked 改动仅 `results/app/perf-gate/BASELINE.json`。工作区原有 `M results/app/perf.json` 与若干无关 untracked（`.ptc-scan-tmp.py`、`.ptc-tmp/`、`SUBAGENT-A05-REPORT.md`、`ux-p2-share-out/`）在开工前就存在，未触碰。

## 6. 证据清单 / 遗留

- 证据目录：`results/app/perf-gate/`：`BASELINE.json`（已更新）、`capture-accepted-quiet-2026-12-27.jsonl`、`capture-REJECTED-noisy-2026-12-27T1039.jsonl/.pytest.log`、`capture-REJECTED-noisy-2026-12-27T1044-v6_30.jsonl/.pytest.log`、各 `capture-quiet-2026-12-27-*.jsonl/.pytest.log`（含被拒与混合尝试）、`sessions/session-*.jsonl`。
- 审计日志/脚本目录：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-baseline-2026-12-27/`：`_merge_quiet_capture.py`、`_validate_baseline_merge.py`、`_summarize_capture.py`、`_report_data.py`、`_diag_drift.py`、`_rounds_check.py`、`diag-calibration-drift.txt`、`builder_preview_accepted.json`。
- **遗留 11 条 provisional** 需在“持续进程内 python CPU calibration 能保持 ≤1.35”的安静条件/机器上，或 gate 有官方冷却支持后，再经 `NF_PERF_GATE_CAPTURE` quiet capture 替换；在那之前保持 `provisional=true` + 未改预算为保守参考，不用噪声读数。

（本报告由子代理 perf-baseline-capture 写于 2026-12-27；未 commit。）
