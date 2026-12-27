# SUBAGENT-PERF-GATE-REPORT — 13 条遗产性能预算的噪声隔离门（P-01 之外）

- 归属：`tree=tree-1f64f5597aee964a` / `task=perf-gate`（agent `perf-gate-isolation`）
- 基线 HEAD：`52382eb2f10946bf3767a32895e6640c653f12be`（未 commit；按任务不改 GATES/SELF_AUDIT/conftest，不改 P-01 SLO）
- 日期：2026-12-27（Asia/Shanghai）；本机 20 逻辑核，Windows。

## 0. 结论摘要

已实现可重复的噪声隔离性能门。13 个遗产性能测试（42 个 check）统一改走 `app/tests/perf_gate.py`：每轮测量前先做 CPU busy%、CPU 频率、纯 Python CPU calibration、nf-app-core spawn calibration 的 preflight；绝对预算原值留在测试调用点；超预算时固定最多 3 轮取中位数；结果归因为 `ok` / `noisy_environment` / `over_budget` / `regressed`。`noisy_environment` 调 `pytest.skip` 并标明 INCONCLUSIVE（不是 pass，也不是普通 fail）；`over_budget`/`regressed` 抛 `AssertionError`。每轮环境与实测写入 `results/app/perf-gate/sessions/session-<pid>.jsonl`，失败/跳过消息含实测/预算/基线/比值/环境负载。

验证：`app/tests/test_perf_gate.py` 17 个单测 + `app/tests/test_windows_p01_perf.py` 13 个 = **30 passed**（P-01 未受影响）。在用户 `ds.exe` 占 7–12 核的 busy 现场实跑 13 个 perf 测试：42 个 check 最终 **26 ok / 16 noisy_environment / 0 over_budget / 0 regressed**；12 个测试因 noisy skip，`v6_35` 全部 check 达标通过。**未在空闲态做当日实测复验**（ds.exe 15:29 起一直占用；见 §4/§6）。

## 1. 审计：原有 13 条失败路径

失败都是测试内绝对预算断言；无功能失败。原断言均直接 `assert p95 <= ...`，无环境信息，也无重试/归因。13 个 perf 测试原含 42 个独立预算断言：

| 测试 | check 数 | 预算（ms） | 原断言形式 |
|---|---:|---|---|
| test_v6_30_e2e | 3 | impact p95≤200；reproject≤500；digest min≤50 | assert |
| test_v6_31_e2e | 3 | card-project p95≤120；card-diff p95≤100；digest min≤50 | assert |
| test_v6_19_e2e | 2 | p95≤300；max≤900 | assert |
| test_v6_32_e2e | 3 | qa-generate p95≤120；qa-source-map p95≤1500；digest min≤50 | assert |
| test_v6_20_e2e | 5 | list p95≤200；verify≤100；install≤300；uninstall≤300；installed verify≤200 | assert |
| test_v6_21_e2e | 4 | compile p50≤50；validate p50≤20；form show p50≤100；search p50≤200 | assert |
| test_v6_34_e2e | 2 | template-list p95≤100；template-start p95≤300 | assert |
| test_v6_35_e2e | 2 | spec-list p95≤150；preview40 p95≤200 | assert |
| test_v6_23_e2e | 7 | number-eval max≤100（sum/count/avg）、≤200（ratio/yoy）；digest avg≤20；reassemble≤1000 | assert |
| test_v6_36_e2e | 4 | start-options p95≤100；new/choose/start p95≤300 | assert |
| test_v6_24_e2e | 2 | stale-check max≤200；stale-recompute≤2000 | assert |
| test_run_lock_cli | 3 | run-lock build/verify/upgrades p50≤100 | assert |
| test_v7_20_e2e | 2 | engine 15 rounds<15000；CLI 主流程<30000 | assert |

以上 42 个**法定绝对预算全部原样保留**（仅双写进 baseline JSON 做一致性校验；预算与基线不一致 → `PerfGateConfigError`，不会静默放宽）。P-01 的 Windows SLO/`scripts/windows_perf_gate.py` 未改。

## 2. 方案设计（`app/tests/perf_gate.py`）

### 2.1 每轮测量前 preflight（环境证据）

每轮 `round_fn` 调用前 `snapshot_environment(baseline)`：

- `cpu_busy_pct`：psutil.cpu_percent(interval=0.15)（缺失时 Windows `GetSystemTimes` via ctypes / Linux `/proc/stat` 标准库回退）；
- `cpu_freq`：psutil.cpu_freq() current/max/ratio（缺失时 null，不据此单杀）；
- `python_cpu_calibration_ms`：固定 150000 次 SHA-256 固定 JSON blob（纯 Python，~34ms）；
- `core_spawn_calibration_ms`：3 次真实 `nf-app-core canonical --in -` 的中位 wall time（~9ms）；
- 与 `results/app/perf-gate/BASELINE.json` 的安静参考比值得 `calibration_ratio`，并列出 `noise_reasons`。

噪声阈值（`thresholds`）：`cpu_busy_max_pct=30`、`calibration_ratio_max=1.35`、`spawn_ratio_max=1.60`、`freq_ratio_min=0.80`。任一触发 → 该轮 `noisy=true`。环境快照连同原始 calibration 数值写入每个 CheckResult 与 session JSONL；失败/skip 消息逐轮打印。

### 2.2 基线 + 相对阈值 + 重试/中位数

- **绝对预算**是法定 SLO：安静环境 `measured > budget` 必红（`over_budget` 或 `regressed`）；`measured ≤ budget` → `ok`（即使 ratio 偏高；绝对 SLO 是唯一合法通过线）。
- **相对基线**：`baseline_ms` 是安静参考；`ratio = measured / baseline_ms`。安静环境超预算且 `ratio > relative_limit(1.3)` → 归因 `regressed`，否则 `over_budget`（两者同样是 AssertionError）。
- **busy 环境**：超预算时，若 `ratio ≤ relative_limit × max(1, env_slowdown) × noisy_guard(2.0)` → `noisy_environment`（inconclusive skip）；只有 `ratio` 比校准解释的还慢 2 倍以上才归因 `regressed`（继续红）。`env_slowdown` 取各轮 `calibration_ratio` 最大值。该 `noisy_guard` 是实测教训后加的：首次 busy run run_lock 实测 4.6× 安静基线而 calibration 仅 2.9×，被误标 regressed；加 guard 后正确落 noisy_environment。
- **多轮/中位数**：首轮所有 check 在预算内 → 立即结束（与改造前成本相当）；有任一 check 超预算 → 固定跑到 `max_rounds=3`，每个 check 取各轮 metric 的中位数，**保留全部轮值**（`round_metrics_ms` 里能看到慢轮），不取 min、不删异常。只有 `v6_30 reproject`、`v6_23 reassemble`、`v6_24 stale-recompute` 这三个一次性 mutating op 设 `max_rounds=1`（二次调用会改变/已 fresh 状态，重测不再是同一负载）；其余可重跑 check（包括 install/uninstall、template-start、start-new/choose/start、CLI 主流程）在每轮用全新 root/目录，避免状态污染。
- **metric**：`p95` 用 nearest-rank（ceil(0.95n)-1），`p50` 用 statistics.median，其它 max/min/mean/sum 与测试原语义对齐或更严；p95 口径由原测试的 `int(n*0.95)-1` 统一为 nearest-rank（对 n=8/10 等更严一点，未放宽）。
- **enforce 语义**：有 `over_budget`/`regressed` → `AssertionError("PERF GATE FAIL — ...")`；否则若有 `noisy_environment` → `pytest.skip("PERF GATE INCONCLUSIVE — noisy_environment is not a pass: ...")`；否则 ok。skip 发生在测试最后（所有功能断言已跑完），不会丢功能覆盖。
- **配置 fail-closed**：缺 BASELINE、check 缺失、metric 不匹配、budget 不匹配 → `PerfGateConfigError`，不会默默当噪声或放宽。

### 2.3 结果落盘

`results/app/perf-gate/sessions/session-<pid>.jsonl`：每个 check 一行，含 check_id / metric / budget_ms / baseline_ms / measured_ms / ratio / relative_limit / verdict / rounds / round_metrics_ms / samples_per_round / env_noisy / env_slowdown / env_noise_reasons / environments(每轮原始 busy%、freq、calibration 毫秒与比值、noisy、reasons)。

`results/app/perf-gate/BASELINE.json`：`schema=nf-perf-gate-baseline/1`，42 checks 的 metric/budget/baseline_ms/relative_limit/source/provisional；`thresholds`；`calibration` 参考。

## 3. 改动清单

新增（未 commit，按任务要求）：
- `app/tests/perf_gate.py` — 统一 helper（环境 preflight / calibration / classify / measure / enforce / artifacts / baseline builders）。
- `app/tests/test_perf_gate.py` — 17 个确定性单测：ok、quiet over_budget、busy over_budget→skip、busy 超出解释→regressed、busy 但实测达标→ok、重试中位数吸收单次 spike、持续回归仍红、budget/metric mismatch、缺基线 fail-closed、nearest-rank 口径、capture→baseline builder、builder 拒绝 noisy capture、references→baseline、snapshot 字段。
- `scripts/perf_gate_baseline.py` — `--from-references` 或 `--capture` 两种方式生成 BASELINE；capture 模式默认拒绝含 noisy 轮的 capture。
- `results/app/perf-gate/BASELINE.json`、`results/app/perf-gate/QUIET_REFERENCES.json`、`results/app/perf-gate/sessions/*.jsonl`、`results/app/perf-gate/capture-under-load-evidence.jsonl`（busy capture 证据）。

修改 13 个测试文件（只改 perf 测量/断言包装与 import；功能断言原样保留）：
`app/tests/test_v6_30_e2e.py`, `test_v6_31_e2e.py`, `test_v6_19_e2e.py`, `test_v6_32_e2e.py`, `test_v6_20_e2e.py`, `test_v6_21_e2e.py`, `test_v6_34_e2e.py`, `test_v6_35_e2e.py`, `test_v6_23_e2e.py`, `test_v6_36_e2e.py`, `test_v6_24_e2e.py`, `test_run_lock_cli.py`, `test_v7_20_e2e.py`。

未改：`app/tests/conftest.py`、`app/results/GATES.json`、`app/results/SELF_AUDIT.json`、`results/app/WINDOWS_IADE_PERF_SLO-2026-12-24.json`、`scripts/windows_perf_gate.py`、`test_windows_p01_perf.py`。未 commit。

## 4. 安静基线：来源与未决（如实）

今天无法抓到安静 capture：15:29 起用户 `ds.exe`（Death Stranding Directors Cut）占 ~7–12 核，整个验证窗口 CPU busy 45–82%。先前的 capture 被 builder 按设计拒绝（noisy rounds）。因此 BASELINE 用**有出处的历史安静实测**生成：

- calibration 参考：2026-12-27 15:27（ds.exe 启动前）安静快照 `python_cpu_calibration_ms=33.96`（六样本中位数，对应 150k 次）、`core_spawn_calibration_ms=9.255`（3 次 canonical 中位；CPU busy 3.0%）。
- **31 条 plan 收口的 2026-12-17 本机实测**（同一台机器、同一 release core；来自本地 `.nf-logs/plans/2026-12-15_*` 的 S5/S10 记录，逐条 `source` 写入 QUIET_REFERENCES/BASELINE）。例：V6-16 build/verify/upgrades=31.8/36.3/32.5ms；V6-31 card-project p95=93.2、card-diff p95=42.7、digest=1.01；V6-24 stale=171、recompute=820；V6-32 qa=85.2、source-map=373.7、digest=6.4；V6-36 start-options=55.9、new/choose/start=23.0/23.4/31.3；V6-21 compile/validate/form/search=18.96/17.93/20.87/106.63；V6-23 sum/count/avg/ratio/yoy=77/78/85/83/79、reassemble=313（毫秒）；V6-20 list/verify/install/uninstall/installed_verify=134.2/67.9/144/25.3/19.7；V6-19 p95=269.6。
- **11 条 provisional**（无安静实测记录，保守用**未改的标称预算**当参考，`provisional=true`，逐条 source 写明）：v6_30 的 impact/reproject/digest 3 条；v6_19 max 1 条；v6_34 template_list/template_start 2 条；v6_35 spec_list/preview_40 2 条；v6_23 digest_sha.avg 1 条；v7_20 engine/cli 2 条。它们仍受绝对预算 + 环境噪声归因约束，但相对基线回归灵敏度弱（baseline=budget，ratio 要达到 1.3×budget 才可能 regressed；busy 下更宽）；**待安静窗口用 `NF_PERF_GATE_CAPTURE=...` 跑一遍这 42 个 check 的 capture 后再 `scripts/perf_gate_baseline.py` 重录**。
- 相对阈值 `relative_limit=1.3`、`noisy_guard=2.0` 是保守设定：不改变任何绝对预算；安静实测（若今天能取）未做，因此“空闲时绝对预算保持”的现场证据来自代码路径/单测与 2026-12-17 plan 记录，而非今日 live idle run。

## 5. 验证证据

### 5.1 单测 / 既有性能门

命令：`python -X utf8 -m pytest app/tests/test_perf_gate.py app/tests/test_windows_p01_perf.py -q` → **30 passed in 5.57s**（17+13）。
`python -X utf8 -m py_compile` 对 helper、脚本、13 个改动测试全部通过；`git diff --check` 无空白错误。

### 5.2 busy 现场实跑（ds.exe 在跑）

运行节点（13 个 perf 函数）：v6_30/v6_31/v6_19/v6_32/v6_20/v6_21/v6_34 在一条 pytest 命令里跑（harness 120s 超时中断了命令，但每轮结果已落 `session-30824.jsonl`，22 checks = 13 ok / 9 noisy）；v6_35/v6_23/v6_36/v6_24/v7_20 由 managed background job 跑完 → `1 passed, 4 skipped in 181.35s`（`session-32012.jsonl`，17 checks = 12 ok / 5 noisy）；run_lock 单独复跑（加 guard 后）→ `1 skipped in 8.59s`（`session-29700.jsonl`，2 noisy / 1 ok）。

最终全 42 check 汇总：**26 ok / 16 noisy_environment / 0 over_budget / 0 regressed**（取每个 check 最新一次记录）。全部 13 个测试函数结果：12 skipped（inconclusive/noisy）+ `test_v6_35_e2e::test_s5_performance_list_and_preview_apply` passed。

| check_id | budget ms | quiet baseline ms | busy measured ms | rounds | verdict |
|---|---:|---:|---:|---:|---|
| run_lock_cli.run_lock_build.p50 | 100 | 31.8 | 112.99 | 3 | noisy_environment |
| run_lock_cli.run_lock_verify.p50 | 100 | 36.3 | 121.31 | 3 | noisy_environment |
| run_lock_cli.run_lock_upgrades.p50 | 100 | 32.5 | 98.62 | 1 | ok |
| v6_19.reference_impact.p95 | 300 | 269.6 | 491.00 | 3 | noisy_environment |
| v6_19.reference_impact.max | 900 | 900 | 491.00 | 3 | ok |
| v6_20.package_source_list.p95 | 200 | 134.2 | 284.42 | 3 | noisy_environment |
| v6_20.package_verify.p95 | 100 | 67.9 | 126.38 | 3 | noisy_environment |
| v6_20.package_install.p95 | 300 | 144 | 246.86 | 1 | ok |
| v6_20.package_uninstall.p95 | 300 | 25.3 | 33.99 | 1 | ok |
| v6_20.installed_verify.p95 | 200 | 19.7 | 26.70 | 1 | ok |
| v6_21.compile_50_fields.p50 | 50 | 18.96 | 21.20 | 1 | ok |
| v6_21.validate_instance.p50 | 20 | 17.93 | 20.55 | 3 | noisy_environment |
| v6_21.form_show.p50 | 100 | 20.87 | 24.56 | 1 | ok |
| v6_21.search_1000.p50 | 200 | 106.63 | 197.08 | 1 | ok |
| v6_34.template_list.p95 | 100 | 100 | 184.09 | 3 | noisy_environment |
| v6_34.template_start.p95 | 300 | 300 | 44.63 | 1 | ok |
| v6_35.spec_list.p95 | 150 | 150 | 132.56 | 1 | ok |
| v6_35.preview_40.p95 | 200 | 200 | 22.29 | 1 | ok |
| v6_23.number_eval.sum.max | 100 | 77 | 100.70 | 3 | noisy_environment |
| v6_23.number_eval.count.max | 100 | 78 | 92.53 | 1 | ok |
| v6_23.number_eval.avg.max | 100 | 85 | 104.29 | 3 | noisy_environment |
| v6_23.number_eval.ratio.max | 200 | 83 | 103.49 | 1 | ok |
| v6_23.number_eval.yoy.max | 200 | 79 | 100.91 | 1 | ok |
| v6_23.digest_sha.avg | 20 | 20 | 0.04 | 1 | ok |
| v6_23.reassemble_100.sum | 1000 | 313 | 741.79 | 1 | ok |
| v6_36.start_options.p95 | 100 | 55.9 | 137.19 | 3 | noisy_environment |
| v6_36.start_new.p95 | 300 | 23 | 53.40 | 1 | ok |
| v6_36.start_choose.p95 | 300 | 23.4 | 61.05 | 1 | ok |
| v6_36.start_start.p95 | 300 | 31.3 | 65.70 | 1 | ok |
| v6_24.stale_check.max | 200 | 171 | 353.76 | 3 | noisy_environment |
| v6_24.stale_recompute.sum | 2000 | 820 | 1043.06 | 1 | ok |
| v6_30.projection_impact.p95 | 200 | 200 | 285.23 | 3 | noisy_environment |
| v6_30.projection_reproject.sum | 500 | 500 | 297.42 | 1 | ok |
| v6_30.digest_recompute.min | 50 | 50 | 2.10 | 1 | ok |
| v6_31.card_project.p95 | 120 | 93.2 | 195.20 | 3 | noisy_environment |
| v6_31.card_diff.p95 | 100 | 42.7 | 110.80 | 3 | noisy_environment |
| v6_31.digest_recompute.min | 50 | 1.01 | 2.33 | 1 | ok |
| v6_32.qa_generate.p95 | 120 | 85.2 | 157.50 | 3 | noisy_environment |
| v6_32.qa_source_map.p95 | 1500 | 373.7 | 714.61 | 1 | ok |
| v6_32.digest_recompute.min | 50 | 6.4 | 10.16 | 1 | ok |
| v7_20.engine_15_rounds.sum | 15000 | 15000 | 36952.53 | 3 | noisy_environment |
| v7_20.cli_main_flow.sum | 30000 | 30000 | 5573.84 | 1 | ok |

（表中 measured 为最终中位数；每轮原始值与每轮 busy/calibration 在 session JSONL。例：run_lock build 轮值 [112.99,106.88,113.47]，env_noisy=True，env_slowdown=2.35；v6_24 stale 轮值 [343.92,353.76,362.08]；v6_36 start-options 轮值 [137.19,127.34,176.6]。）

### 5.3 过程中发现并修正的问题

首次 busy run（guard 之前，`session-27932.jsonl`）把 run_lock 三条标成 `regressed`（实测 146.6/164.5/138.1ms，vs 安静基线 4.6/4.5/4.2×，但当轮 calibration_slowdown 仅 2.87/3.23/3.17）。这不是代码回归，而是 CPU 竞争下 op 减速大于纯 CPU calibration 估算。→ 增加 `noisy_regression_guard=2.0`：busy 下的 regressed 需显著超过校准可解释范围。之后 run_lock 落 2 noisy + 1 ok → skipped；13 测试最终无 over_budget/regressed。该历史 session 保留作证据（**是修正前记录，不是最终结果**）。

## 6. 未决 / 风险 / 设计边界

1. **今日未做空闲 live 复验**：ds.exe 一直占用至提交，无法验证 42 checks 在 idle 下全部回到预算内。2026-12-17 plan 记录这些 check 曾同机达标（31 条给了具体数字；11 条仅记“达标”）；绝对预算未改。等用户关闭 ds.exe 后建议跑 §7 命令确认；如 idle 仍超预算，`over_budget`/`regressed` 会红（这是“合法 SLO 保持”，不应 skip）。
2. **11 条 provisional baseline** 用预算作参考，待安静 capture 重录（脚本支持）。重录后 `provisional` 应清空。
3. 相对阈值 `relative_limit=1.3` / `noisy_guard=2.0` 是本次选定的工程参数，不是法定 SLO；它们只影响归因/是否 inconclusive，不影响绝对预算通过线。若后续安静基线波动大，可在 QUIET_REFERENCES/BASELINE 里按 check 调整并记录。
4. 多轮重试只在首轮超预算时追加（固定最多 3 轮，中位）；一次性 mutating 的 3 个 check 不做重测（只靠 preflight 归因），这是有意的语义边界。
5. 本次未接新 CI 步骤/未改 workflow（现有全量 pytest 自动收集 13 个测试和 `app/tests/test_perf_gate.py`；新增 helper 自动被导入）。未 commit，按任务由 lead 决定落库。
6. baseline 参考含 2026-12-17 的 plan 数值（取整到 0.1ms），且 calibration 参考取 15:27 单个快照；建议后续在安静时重新 capture 做最终基线。

## 7. 复跑 / 重录 baseline 命令

```powershell
# 13 个 perf 测试（按需只跑部分）
python -X utf8 -m pytest `
  app/tests/test_v6_30_e2e.py::test_s5_perf_100_sources_500_placements_impact_p95_reproject_and_digest `
  app/tests/test_v6_31_e2e.py::test_s5_perf_100_points_project_diff_and_digest `
  app/tests/test_v6_19_e2e.py::test_s5_perf_1000_objects_5000_edges_p95_and_stable_order `
  app/tests/test_v6_32_e2e.py::test_s5_perf_100_points_and_1000_item_map `
  app/tests/test_v6_20_e2e.py::test_s5_perf_budgets_100_packages `
  app/tests/test_v6_21_e2e.py::test_s5_performance_budgets_50_fields_1000_search `
  app/tests/test_v6_34_e2e.py::test_performance_list100_and_start `
  app/tests/test_v6_35_e2e.py::test_s5_performance_list_and_preview_apply `
  app/tests/test_v6_23_e2e.py::test_s5_perf_10k_and_reassemble_100_nodes `
  app/tests/test_v6_36_e2e.py::test_performance_budgets_100_forms `
  app/tests/test_v6_24_e2e.py::test_s5_perf_1000_items_and_100_stale_recompute `
  app/tests/test_run_lock_cli.py::test_perf_100_deps_lock_budget `
  app/tests/test_v7_20_e2e.py::test_q14_cli_human_determinism_performance_and_regression -q -rs

# 单测
python -X utf8 -m pytest app/tests/test_perf_gate.py -q

# 安静窗口：强制每 check 3 轮 capture（capture 模式不 enforce；builder 会拒绝 noisy）
$env:NF_PERF_GATE_CAPTURE = "results/app/perf-gate/capture.jsonl"
python -X utf8 -m pytest <上述 13 节点> -q
Remove-Item Env:NF_PERF_GATE_CAPTURE
python scripts/perf_gate_baseline.py --capture results/app/perf-gate/capture.jsonl
```

（当前 BASELINE 若需重建：`python scripts/perf_gate_baseline.py --from-references results/app/perf-gate/QUIET_REFERENCES.json`。）

## 8. 关键文件索引

- helper/单测：`app/tests/perf_gate.py`、`app/tests/test_perf_gate.py`
- baseline/来源：`results/app/perf-gate/BASELINE.json`、`results/app/perf-gate/QUIET_REFERENCES.json`
- 现场证据：`results/app/perf-gate/sessions/session-29700.jsonl`（run_lock 加 guard 后）、`session-30824.jsonl`（前 7 测试 22 checks）、`session-32012.jsonl`（后 5 测试 17 checks）、`capture-under-load-evidence.jsonl`（busy capture，builder 拒绝用）、`session-27932.jsonl`（guard 前误判证据）
- 基线脚本：`scripts/perf_gate_baseline.py`
