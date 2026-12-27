# SUBAGENT-PERF-GATE-TAIL-REPORT — 7 条剩余绝对时间断言的 perf_gate 接入

- 归属：`tree=tree-1f64f5597aee964a` / `task=perf-gate-tail`（agent `perf-gate-tail`）
- 基线 HEAD：`772573d994795c22f7a6a2399855876e44d0f77a`（未 commit；未改 GATES/SELF_AUDIT/conftest/P01 SLO）
- 日期：2026-12-27（Asia/Shanghai）；本机 20 逻辑核 Windows；实测期间用户 `ds.exe` 再次运行（~6.6GB，CPU busy 49–92%）

## 0. 结论摘要

上一个 full app/tests run（`.nf-logs/final-full-suite-2-2026-12-27.log`：7 failed, 9494 passed, 20 skipped in 968.74s）的 7 个失败全部是遗产绝对时间预算断言，非功能回归。7 个测试全部改为经 `app/tests/perf_gate.py` 的 `measure()` + `enforce()` 归因：绝对预算保留原值，功能断言原样保留；预算、metric 一致性与基线缺失按 perf_gate fail-closed 规则处理。

在 ds.exe 占用的噪声现场，精确 7 节点串行实测结果：**4 passed, 3 skipped in 264.11s**。20 个 check：**16 ok / 4 noisy_environment / 0 over_budget / 0 regressed**。3 个 skip 均为 `PERF GATE INCONCLUSIVE — noisy_environment is not a pass`（不是 pass）。未跑全量 pytest（按要求）。

## 1. 审计：7 个失败与各自的全部绝对时间断言

失败日志证据（各测试当时的值）：v6_25 `p95_1000=52.50ms > 50`；v7_67 `elapsed=32.05s > 30s`；v6_22 `10k digest verify p95=0.245s > 0.2`；v6_33 `consistency-check median=253.9ms > 200`；v7_27 total `16.05s > 15s`（t_run 14.69s）；v7_24 `15.18s > 15s`；induction `decide p50=3544.8ms > 3000`（start p50 3277.4 < 10000、check p50 6546 < 30000）。

审阅时把每个测试里的**所有**绝对 perf 断言都转入门（不是只修失败的那一条）：

| 测试 | 新 check 数 | 原断言（预算原值） |
|---|---:|---|
| test_v6_25_e2e::test_s5_performance_1000_and_10000_slots | 2 | 1000 槽 CLI 墙钟 p95 ≤ 50ms；10000 槽内部 check_total p95 ≤ 200ms |
| test_v7_67_e2e::test_t14_perf_hygiene_rebuild_no_temp_regression_count | 1 | 60 commit + 60 undo + 60 redo + 20 show < 30s |
| test_v6_22_e2e::test_s5_perf_and_size_limits | 6 | validate p95 ≤ 2s；import ≤ 2s；verify p95 ≤ 0.2s；binding-validate(10k) p95 ≤ 0.5s；binding resolve(small) p95 ≤ 0.05s；slot-show p95 ≤ 0.1s |
| test_v6_33_e2e::test_s5_perf_100_units_many_observations | 2 | consistency-check 中位数 ≤ 200ms；report_digest 复算均值 ≤ 50ms |
| test_v7_27_e2e::test_q14_performance_determinism_and_regression | 3 | create+run+verify+pin 总 < 15s；t_run < 10s；t_verify < 10s |
| test_v7_24_e2e::test_q13_determinism_performance_and_existing_regression | 1 | 20 轮完整共享块主流程 < 15s |
| test_induction_perf::test_induction_perf_10x1000_and_small_fixture | 5 | start p50 < 10s；decide p50 < 3s；check p50 < 30s；small CLI check < 15s；small CLI apply < 15s |

合计新增 **20 checks**。所有调用点仍保留原预算字面值（例如 50.0ms / 200.0ms / 30000.0ms …）；没有改宽任何预算、没有改 P01 SLO。

## 2. 接入方式（统一语义）

- 每个断言改成 `perf_gate.measure(round_fn, [{"id":…, "budget_ms":原预算, "metric":…}], unit=…)`，最后在测试所有功能断言之后 `perf_gate.enforce(perf_results)`：有 `over_budget`/`regressed` 仍 `AssertionError`，只有 `noisy_environment` 才 `pytest.skip`（INCONCLUSIVE），不冒充通过。
- 功能断言留在 round_fn 内 / measure 后（如 `valid is True`、`row_count==n`、report_digest 一致、verify 状态、文件计数、target 字节不变、schema 校验、fixture 确定性等），未删除或弱化。
- round_fn 每次返回原始采样（多次调用的时长列表），由 perf_gate 统一算 p50/p95/mean/sum 并跑环境 preflight；p95 为 nearest-rank（对 30/8 个样本比原 `int(n*0.95)-1` 略严，是既有 perf_gate 口径，不放宽）。
- 会修改状态的测试在每轮使用**全新目录/root**：v7_67 每轮新 undo-tree root；v7_24 每轮 `_fresh_targets`（perf0/perf1/perf2）；v7_27 total/run/verify 三类 round 各自新 root；induction 的 CLI check/apply 每轮新 `r<n>` fixture root 并重做 start+accept（不计时）。v6_22 import 幂等（已确认同一内容 `already=True`），单 root 重复 import 仍返回 row_count==10000 的结果。
- v7_27 原本两条独立断言 `t_run<10.0 and t_verify<10.0` 拆为两个独立 check（`v7_27.views20_run.sum`、`v7_27.verify_20_views.sum`）；total 另为 `v7_27.views20_create_run_verify_pin.sum`。run/verify 的建视图 setup 不计时，仅计时原断言对应段。
- induction 的 `t_check`/`t_apply` 原来一次性 CLI 调用改为可重测：每轮重新 start+accept（不计时）后分别计时 check / apply；apply 断言 `applied True + already_applied False` 在每轮新 root 上仍成立。原 `p50_start/decide/check` 的 median 语义保留。

新增 check 明细（预算单位 ms，取自 BASELINE.json）：

| check id | metric | budget | baseline | 来源 |
|---|---|---:|---:|---|
| v6_25.length_check_1000_slots.p95 | p95 | 50 | 30 | V6-25 plan S5：p95≈30.0ms |
| v6_25.length_check_10000_slots.p95 | p95 | 200 | 86 | V6-25 plan S5：check_total median≈82ms / max≈86ms（nearest-rank p95 of 8 = max） |
| v7_67.t14_undo_tree_flow.sum | sum | 30000 | 14000 | V7-67 plan §10：T14 ≈14s |
| v6_22.dataset_validate_10k.p95 | p95 | 2000 | 115 | V6-22 plan S5：0.115s |
| v6_22.dataset_import_10k.sum | sum | 2000 | 122 | V6-22 plan S5：0.122s |
| v6_22.dataset_verify_10k.p95 | p95 | 200 | 83 | V6-22 plan S5：0.083s |
| v6_22.binding_validate_10k.p95 | p95 | 500 | 131 | V6-22 plan S5：0.131s（含全量 digest 复核） |
| v6_22.binding_resolve_small.p95 | p95 | 50 | 20 | V6-22 plan S5：0.020s |
| v6_22.slot_show_10k.p95 | p95 | 100 | 21 | V6-22 plan S5：0.021s |
| v6_33.consistency_check_100_units_700_obs.p50 | p50 | 200 | 67.2 | V6-33 plan S5：median 67.2ms |
| v6_33.report_digest_recompute.mean | mean | 50 | 3.11 | V6-33 plan S5：3.11ms |
| v7_27.views20_create_run_verify_pin.sum | sum | 15000 | 15000 | provisional（无安静实测，参考=原预算） |
| v7_27.views20_run.sum | sum | 10000 | 10000 | provisional（同上） |
| v7_27.verify_20_views.sum | sum | 10000 | 10000 | provisional（同上） |
| v7_24.q13_shared_block_20_rounds.sum | sum | 15000 | 15000 | provisional（plan 只有整条 q13 call 12.16s，含 determinism 流程，不是隔离 20 轮数） |
| induction.start_10x1000_blocks.p50 | p50 | 10000 | 1159.5 | V6-12 plan §10.1 2026-12-16：p50=1159.5ms max=1168.0ms |
| induction.decide_1_candidate.p50 | p50 | 3000 | 1137.6 | V6-12 plan §10.1：p50=1137.6ms |
| induction.check_10x1000_blocks.p50 | p50 | 30000 | 2086.8 | V6-12 plan §10.1：p50=2086.8ms |
| induction.small_fixture_cli_check.sum | sum | 15000 | 194.5 | V6-12 plan §10.1：CLI check wall=194.5ms |
| induction.small_fixture_cli_apply.sum | sum | 15000 | 206.4 | V6-12 plan §10.1：CLI apply wall=206.4ms |

（未列 relative_limit 的均沿用 thresholds.relative_limit=1.3；新增 20 条里 16 条有 plan 记录的安静/收口实测（provisional=false），4 条 provisional=true（v7_24 1 + v7_27 3）。）

## 3. 基线文件变更

- 修改 `results/app/perf-gate/QUIET_REFERENCES.json`：加入 v6_67 现存项（原已在 BASELINE 但不在 references 中，防止重建丢失）与新增 20 条；note 追加 tail 说明。
- 用 `python -X utf8 scripts/perf_gate_baseline.py --from-references results/app/perf-gate/QUIET_REFERENCES.json` 重建 `results/app/perf-gate/BASELINE.json`：checks 43 → **63**；`capture.checks` 从旧元数据的 42 修正为 63；`capture.provisional` 共 16 条（原有 12 + 新 4）。calibration（python_cpu_ms=33.96 / core_spawn_ms=9.255）与 thresholds 未动。
- 没有伪造安静 capture：今天 ds.exe 再次占用，无法做 quiet capture；provisional 条目保持“未改的标称预算当保守参考”，待安静窗口用 `NF_PERF_GATE_CAPTURE=...` + builder 重录。

## 4. 验证证据

### 4.1 精确 7 节点（串行，无 xdist）

命令（后台跑完，输出在 `.nf-logs/perf-gate-tail-7-2026-12-27.log`）：

```powershell
python -X utf8 -m pytest `
  app/tests/test_v6_25_e2e.py::test_s5_performance_1000_and_10000_slots `
  app/tests/test_v7_67_e2e.py::test_t14_perf_hygiene_rebuild_no_temp_regression_count `
  app/tests/test_v6_22_e2e.py::test_s5_perf_and_size_limits `
  app/tests/test_v6_33_e2e.py::test_s5_perf_100_units_many_observations `
  app/tests/test_v7_27_e2e.py::test_q14_performance_determinism_and_regression `
  app/tests/test_v7_24_e2e.py::test_q13_determinism_performance_and_existing_regression `
  app/tests/test_induction_perf.py::test_induction_perf_10x1000_and_small_fixture -q -rs --durations=10
```

结果：**4 passed, 3 skipped in 264.11s**。逐测试：

- passed：`test_v7_67_e2e::test_t14_…` (29.56s)、`test_v6_22_e2e::test_s5_perf_and_size_limits` (12.67s)、`test_v6_33_e2e::test_s5_perf_100_units_many_observations` (2.70s)、`test_induction_perf::test_induction_perf_10x1000_and_small_fixture` (46.35s)
- skipped (INCONCLUSIVE noisy_environment，非绿色)：`test_v6_25_e2e::test_s5_performance_1000_and_10000_slots` (15.86s)、`test_v7_27_e2e::test_q14_…` (92.17s)、`test_v7_24_e2e::test_q13_…` (55.25s)

现场环境：ds.exe 在跑，CPU busy 49.5–92.1%；每轮 calibration_ratio 1.76–4.73（python_cpu / core_spawn 均超阈）→ env_noisy=True。每轮原始值/环境在 `results/app/perf-gate/sessions/session-25440.jsonl` 与 skip 消息。

20 个 check 的最终（session-25440）结果：

| check_id | metric | budget_ms | baseline_ms | measured_ms | rounds | verdict |
|---|---|---:|---:|---:|---:|---|
| v6_25.length_check_1000_slots.p95 | p95 | 50 | 30 | 61.969 | 3 | noisy_environment |
| v6_25.length_check_10000_slots.p95 | p95 | 200 | 86 | 236.1886 | 3 | noisy_environment |
| v7_67.t14_undo_tree_flow.sum | sum | 30000 | 14000 | 27751.2703 | 1 | ok |
| v6_22.dataset_validate_10k.p95 | p95 | 2000 | 115 | 390.8996 | 1 | ok |
| v6_22.dataset_import_10k.sum | sum | 2000 | 122 | 263.4862 | 1 | ok |
| v6_22.dataset_verify_10k.p95 | p95 | 200 | 83 | 194.0173 | 1 | ok |
| v6_22.binding_validate_10k.p95 | p95 | 500 | 131 | 415.6609 | 3 | ok |
| v6_22.binding_resolve_small.p95 | p95 | 50 | 20 | 42.4078 | 1 | ok |
| v6_22.slot_show_10k.p95 | p95 | 100 | 21 | 35.8866 | 1 | ok |
| v6_33.consistency_check_100_units_700_obs.p50 | p50 | 200 | 67.2 | 174.4963 | 1 | ok |
| v6_33.report_digest_recompute.mean | mean | 50 | 3.11 | 12.7597 | 1 | ok |
| v7_27.views20_create_run_verify_pin.sum | sum | 15000 | 15000 | 15408.7418 | 3 | noisy_environment |
| v7_27.views20_run.sum | sum | 10000 | 10000 | 7744.5446 | 3 | ok |
| v7_27.verify_20_views.sum | sum | 10000 | 10000 | 492.1936 | 1 | ok |
| v7_24.q13_shared_block_20_rounds.sum | sum | 15000 | 15000 | 16988.9302 | 3 | noisy_environment |
| induction.start_10x1000_blocks.p50 | p50 | 10000 | 1159.5 | 2527.1774 | 1 | ok |
| induction.decide_1_candidate.p50 | p50 | 3000 | 1137.6 | 2297.9688 | 1 | ok |
| induction.check_10x1000_blocks.p50 | p50 | 30000 | 2086.8 | 4775.1283 | 1 | ok |
| induction.small_fixture_cli_check.sum | sum | 15000 | 194.5 | 1108.9517 | 1 | ok |
| induction.small_fixture_cli_apply.sum | sum | 15000 | 206.4 | 1165.8523 | 1 | ok |

注意：`ok` 表示绝对预算实际达标（即使 env_noisy=True 且 ratio>1.3，绝对 SLO 是唯一法定通过线）；`noisy_environment` 是 inconclusive skip，未算通过。0 个 `over_budget`/`regressed`。

### 4.2 相关自测

- `python -X utf8 -m pytest app/tests/test_perf_gate.py -q` → **17 passed in 76.84s**（噪声下）。
- `python -X utf8 -m pytest app/tests/test_windows_p01_perf.py -q` → **13 passed in 4.34s**（P01 SLO 未改）。
- `python -X utf8 -m py_compile` 对 7 个改动测试全部通过；`git diff --check -- app/tests results/app/perf-gate` 无空白错误。

## 5. 改动清单（未 commit）

修改 7 个测试：`app/tests/test_v6_25_e2e.py`、`test_v7_67_e2e.py`、`test_v6_22_e2e.py`、`test_v6_33_e2e.py`、`test_v7_27_e2e.py`、`test_v7_24_e2e.py`、`test_induction_perf.py`（仅加 `import perf_gate`、把绝对 perf 断言改为 measure/enforce、必要的 fresh-root round 包装；功能断言与预算值保留）。
修改 2 个基线文件：`results/app/perf-gate/QUIET_REFERENCES.json`、`results/app/perf-gate/BASELINE.json`。
新增证据（untracked）：`results/app/perf-gate/sessions/session-25440.jsonl`（本次 7 节点 20 checks）及 `.nf-logs/perf-gate-tail-7-2026-12-27.log`。
未改：`app/tests/perf_gate.py`、`scripts/perf_gate_baseline.py`、`app/tests/test_perf_gate.py`、P01（`scripts/windows_perf_gate.py` / `test_windows_p01_perf.py` / P01 SLO 证据）、`conftest.py`、`GATES.json`、`SELF_AUDIT.json`。未 commit。

## 6. 残留 / 风险 / 偏差（如实）

1. **今日仍无安静 live 验证**：验证窗口 `ds.exe` 在跑（~6.6GB），64–92% busy；本次 3 个测试只能得到 noisy skip，未得到“安静下全绿”的现场证据。绝对预算仍原值；等 ds.exe 关闭后建议复跑上述 7 节点确认 ok/是否真实 over_budget。
2. **4 条新 provisional baseline**（v7_24 1、v7_27 3）没有可用 quiet 实测，用未改的标称预算当参考（provisional=true，source 写明）；需安静窗口 capture 后替换。v7_67 baseline≈14s 来自 plan §10 约数（非精确测量），也建议 quiet capture 校准。原有 provisional（12 条）同样仍在。
3. **全仓还有其它未接 perf_gate 的绝对时间断言**：按任务“grep 其余所有 absolute perf断言”做了全仓扫描（app/tests 非 perf_gate 文件的 `assert` 数值比较，约 970 行候选，筛掉功能/长度/计数断言后仍有很多真 perf 预算未接），例如 `test_can_build_perf.py`（p95≤500/2000）、`test_dry_run_perf.py`（p95≤1000/2000）、`test_explain_perf.py`、`test_order_perf.py`、`test_order_from_goal_perf.py`、`test_recording_perf.py`、`test_reflow_perf.py`、`test_v6_18_e2e.py`、`test_v6_26_e2e.py`～`test_v6_65_e2e.py` 多个、`test_v7_*_e2e.py` 多个等。它们不在本次 7 个失败/任务收尾范围内，本次未动（避免扩大改动面）；如需“底层整改全做”的完整口径，应另起 task 统一接入（每个都需补 baseline）。
4. 本次把 p95 统一为 perf_gate 的 nearest-rank（比原 `int(n*0.95)-1` 对 30/8 样本略严），v6_25 的 10000 槽基线取 plan 的 max≈86ms 而不是 median≈82ms 与之匹配；未放宽预算。
5. v7_27 为 3 个独立 measure（total/run/verify），噪声下每类最多 3 轮、run/verify 的建视图 setup 重复执行（不计时），总耗时由 ~16s 增至本次 92s（噪声重测放大）；这是为保留原三条断言与独立归因的代价。v7_24/v7_67/induction 的 fresh root 亦同理增加 setup 成本。
6. `test_v7_67_e2e.py` 文件头 T14 文案写“< 20s”，而原代码断言是 `elapsed < 30.0`；本次保持原断言 30s 未改（不放宽/不收紧预算），仅按 30s 写 baseline；文案不一致是既有问题，未动文案。
7. 未跑全量 pytest（约 968s，超出指示的 12min 限制且噪声下更长）；未改 GATES/SELF_AUDIT/conftest。

## 7. 复跑命令

```powershell
# 精确 7 节点（串行）
python -X utf8 -m pytest `
  app/tests/test_v6_25_e2e.py::test_s5_performance_1000_and_10000_slots `
  app/tests/test_v7_67_e2e.py::test_t14_perf_hygiene_rebuild_no_temp_regression_count `
  app/tests/test_v6_22_e2e.py::test_s5_perf_and_size_limits `
  app/tests/test_v6_33_e2e.py::test_s5_perf_100_units_many_observations `
  app/tests/test_v7_27_e2e.py::test_q14_performance_determinism_and_regression `
  app/tests/test_v7_24_e2e.py::test_q13_determinism_performance_and_existing_regression `
  app/tests/test_induction_perf.py::test_induction_perf_10x1000_and_small_fixture -q -rs

# 相关自测
python -X utf8 -m pytest app/tests/test_perf_gate.py app/tests/test_windows_p01_perf.py -q

# 安静窗口重录（capture 模式不 enforce；builder 会拒绝 noisy capture）
$env:NF_PERF_GATE_CAPTURE = "results/app/perf-gate/capture.jsonl"
python -X utf8 -m pytest <上述 7 节点> -q
Remove-Item Env:NF_PERF_GATE_CAPTURE
python -X utf8 scripts/perf_gate_baseline.py --capture results/app/perf-gate/capture.jsonl
```

## 8. 关键文件索引

- helper：`app/tests/perf_gate.py`（未改）；单测：`app/tests/test_perf_gate.py`
- baseline：`results/app/perf-gate/BASELINE.json`（63 checks）、`results/app/perf-gate/QUIET_REFERENCES.json`（63 refs）
- 本次证据：`results/app/perf-gate/sessions/session-25440.jsonl`、`.nf-logs/perf-gate-tail-7-2026-12-27.log`
- 失败原始日志：`.nf-logs/final-full-suite-2-2026-12-27.log`（7 failed 段）
