# SUBAGENT-PERF-ASSERT-SWEEP-REPORT — 全仓遗留绝对时间断言接入 perf_gate

- 归属：`tree=tree-fab59704479f3feb` / `task=perf-assert-sweep`（agent `perf-assert-sweep`）
- HEAD：`adcf6ec06e1794fe018cfe2e9315355735502fdd`（未 commit；工作区原有另一 agent 的 BASELINE 静噪重录已保留）
- 日期：2026-12-27（Asia/Shanghai）；Windows，20 逻辑核
- 范围：`app/tests/**/*.py`、`app/tests/perf_gate.py`、`results/app/perf-gate/{BASELINE,QUIET_REFERENCES}.json` 及本报告/审计日志；未改 `conftest.py`、GATES、SELF_AUDIT、P-01 SLO/脚本

## 0. 结论（做了什么 / 遗留什么 / 偏差）

- **本次新增接入 328 个 check，分布在 130 个测试模块**；绝对预算全部保持原值（不变量校验见 §5），功能断言保留。
- perf_gate 基线 check 总数 **63 → 391**；既有 63 条逐字段不变（含另一 agent 刚重录的 5 条 quiet capture）；新增 328 条全部 `provisional=true`、`baseline_ms=budget_ms`、`relative_limit=1.3`（没有伪造安静实测）。
- **可接入的残留 = 0**（对 `perf_counter`/`monotonic`/`time.time()` 派生数值的数值断言做最终 AST 复扫，仅余 6 条语义超时等待断言，见 §4.3，按设计不接 perf_gate）。
- 真实 perf 预算的遗留项（原任务点名的 `test_can_build_perf` / `test_dry_run_perf` / `test_explain_perf` / `test_order_perf` / `test_recording_perf` / `test_reflow_perf`、`test_v6_18`、`test_v6_26..68` 多个、`test_v7_*` 多个、`test_bench_replace` 等）本任务均已接入；**未见未接的 eligible 断言**。
- 自检：132 个改动 py 文件 `py_compile` 通过；`git diff --check` 通过；`pytest app/tests --collect-only -q` = **9531 tests collected**（50.66s，无 import/collection 破坏）；定向 pytest 全部通过（§6）。
- 偏差：这 328 个体量小的旧断言采用**单轮已测样本回填判定**（`check_samples`，rounds=1，无重试/中位复测），不是 `measure(round_fn)` 的多轮重跑；因为原测量块多含状态变更/只测一次。噪声归因仍用测量**之前**的 `preflight()` 快照。详见 §3/§7。

## 1. 机械扫描口径与审计分级

1. 枚举 `app/tests/**/*.py`（409 个文件）：找出含 `time.perf_counter` / `monotonic` / `time.time()` 的函数；对与计时调用有数据依赖（赋值、append/extend、sort/median/p95 链）的名字做 AST taint，在所有 `assert` 中筛「数值常量比较」。
2. 初轮（改前）：`timing_assert_candidates_v2.json` = **279 条 candidate 断言**（其中 1 条是 chain 语义比较，timing 拆分文件 `timing_assert_timedparts.json` 为 278 条断言 / 305 个 timing 比较），涉及 124 文件；逐条拆出 timing 比较与 functional conjunct。
3. 对 taint 抓不到的「helper 返回的 p95/ms」补人工扫描（`_core_wall`、`statistics.median`、`p95(...)` helper 等），并补扫 `time.time()`（此前只看 perf_counter/monotonic）与「内核回报 duration」字段，得 28 个额外 check（§2 的手工组）。
4. 终轮复扫（改后）：`residual_timing_asserts_final.json` = **6 条**，全部是语义等待（§4.3）。另用关键词（elapsed/duration/p95/timeout/budget/_ms/耗时…）扫剩余数值断言 100 条，逐条确认都是功能/夹具/证据字段（§4.4）、非实时计时预算。

| 分类 | 数量 | 处置 |
|---|---:|---|
| 本次接入：自动 taint 转换 | 300 checks（121 文件，274 条原断言拆出） | `perf_gate.check_samples` + preflight，功能 conjunct 保留 |
| 本次接入：手工补接（helper/返回值/time.time） | 28 checks | 同上；含 `test_can_build_perf` 等 7 个专用 perf 模块与 `capability_registry_perf` |
| **本次接入合计** | **328 checks / 130 模块** | 全部写 BASELINE + QUIET_REFERENCES |
| 前序已接（未改预算/条目） | 63 checks（原 BASELINE） | 保持 deep-equal；本次只在 `test_v6_67_e2e.py` 追加 3 条 |
| 残余可接（eligible unwired） | **0** | — |
| 语义等待/不适用（不接） | 6 条断言（§4.3） | 原样保留 |

## 2. 本次接入的 328 个 check（分组）

- 自动转换 300 个：`sweep_convert.py` 读 `timing_assert_timedparts.json`，按文件/行改写（见 `sweep_plan.json` 的 300 行：file/fn/line/original/comparison/check_id/budget_ms/metric/unit）。
- 手工 28 个：
  - `test_can_build_perf.py` 2（1000×1000 p95≤500ms、10000 槽 p95≤2000ms；内存峰值断言保留）
  - `test_dry_run_perf.py` 2（1000 步 p95≤1000ms、10000 槽 p95≤2000ms；峰值内存保留）
  - `test_explain_perf.py` 2（10k 构建 p95≤2000ms、source-card p95≤200ms；≤1MB 大小断言保留）
  - `test_order_from_goal_perf.py` 2（200 槽分析 p95≤1000ms、一键建单 p95≤200ms；≤500KB 与 determinism 保留）
  - `test_order_perf.py` 3（list/filter p95≤200ms、detail p95≤1000ms；自动组里）
  - `test_recording_perf.py` 4（check/replay core-wall p50≤5000ms 2 条手工 + replay/save CLI <10000ms 2 条自动）
  - `test_reflow_perf.py` 5（select p50≤500ms、decide p50≤2000ms 2 条手工 + check p95≤30000ms 等 3 条自动）
  - `test_capability_registry_perf.py` 5（registry_json/cli_help/mcp_tools p95≤200ms、validate p95≤100ms、tui p95≤1000ms；bench 子进程回报的 p95）
  - `test_bench_replace.py` 1（total_ms.p95 ≤3000ms；runs==3 与 p50>0 保留）
  - `test_v6_67_e2e.py` 3（manifest 200 次<10s、8 次 spawn<15s、list30<5s；该文件原有 `timeout_kill.elapsed` gate 未动）
  - `test_v6_52_e2e.py` 4（`time.time()` 计时的 verify/history/export/append：<15s/<15s/<20s/<15s）
  - `test_v6_58_e2e.py` 1（取消响应 <5s，仅在 running 分支采样）
  - `test_v6_68_e2e.py` 1（pack test CLI <20s，`time.time()`）
  - `test_v6_51_e2e.py` 1（内核回报 `run['duration_ms'] < 10000`，追加在既有 4 条自动 check 之后）
- 指标口径：`max` 288、`p95` 36、`p50` 4（自动组按原断言变量命名 p95/p50；多条预算拆分后逐条独立 check）。预算范围 100ms ～ 30,000,000ms（原值；见 §7 的 v6_39 备注）。
- 原预算字面值全部保留到 `budget_ms`；例：`<20.0s → budget_ms=20000.0`、`<=500ms → budget_ms=500.0`、`2000.0 ms → 2000.0`。`timing parts` 的单位判断有 5 条 `ms` 覆盖（v6_18 3、v6_29 2，见 `UNIT_OVERRIDE`）。

### 2.1 改法（统一）

- 在每个改动测试函数顶部（docstring 后）加：`_perf_env = perf_gate.preflight()` + `perf_results: list = []`；函数末尾加 `perf_gate.enforce(perf_results)`。
- 每条 timing 断言替换为 `perf_results.append(perf_gate.check_samples("<id>", budget_ms=<原值×1000/原值>, metric="<p95|p50|max>", samples_ms=[(<原值表达式>)*1000.0 或 原ms], environment=_perf_env))`。原断言中的纯功能 conjunct 保留成 `assert`（消息保留）；原多条件断言按 conjunct 拆分，功能断言未删弱。
- 采样保持原样：原测试里已有的循环/统计（p95/median 等）仍按原样计算并送入 gate；gate 只负责判定/归因/落盘。自动转换 300 条的原始行号→新 check id 映射在 `sweep_plan.json`。

## 3. perf_gate 助手改动（`app/tests/perf_gate.py`）

- 新增 `preflight(baseline=None) -> dict`：加载 BASELINE（缺/坏 fail-closed）后 `snapshot_environment(doc)`，用于在一次性计时块**之前**取环境快照。
- 新增 `check_samples(check_id, *, budget_ms, metric, samples_ms, environment, unit="ms", relative_limit=None, baseline=None, persist=True) -> CheckResult`：把已采样本当作**单轮**（`measure(..., max_rounds=1, env_provider=<传入快照>)`）套用与 measure 完全相同的绝对预算/基线比值/噪声归因；返回 CheckResult（不 enforce，由调用方收齐后在功能断言之后 enforce）。
  - 缺 environment、metric/budget 与基线不匹配、未知 metric 等全部 `PerfGateConfigError`（fail-closed）；`unit='s'` 会 ×1000 后判定。
  - 不重跑 round_fn、不放宽预算、不丢原样本；每 check 落一条 `session-<pid>.jsonl`。
- `test_perf_gate.py` 追加 4 个单测：prerecorded 样本单轮判定（rounds=1、环境快照原样带入）、quiet over_budget→AssertionError / busy 超预算→noisy skip（不冒充 pass）、s→ms 换算、缺环境/budget/metric mismatch fail-closed；另有无真实负载的 `preflight()` 结构测试。

## 4. 完整审计清单

### 4.1 本次接入（按模块，130 行全量；每 check 的 id/预算/metric 见 `wired_checks.csv`）

| 模块（app/tests/…） | 新增 check 数 |
|---|---:|
| test_bench_replace.py | 1 |
| test_can_build_perf.py | 2 |
| test_capability_registry_perf.py | 5 |
| test_dry_run_perf.py | 2 |
| test_explain_perf.py | 2 |
| test_order_from_goal_perf.py | 2 |
| test_order_perf.py | 3 |
| test_recording_perf.py | 4 |
| test_reflow_perf.py | 5 |
| test_v6_18_e2e.py | 3 |
| test_v6_26_e2e.py | 3 |
| test_v6_27_e2e.py | 2 |
| test_v6_28_e2e.py | 2 |
| test_v6_29_e2e.py | 2 |
| test_v6_37_e2e.py | 1 |
| test_v6_38_e2e.py | 3 |
| test_v6_39_e2e.py | 1 |
| test_v6_40_e2e.py | 1 |
| test_v6_41_e2e.py | 1 |
| test_v6_42_e2e.py | 4 |
| test_v6_43_e2e.py | 4 |
| test_v6_44_e2e.py | 2 |
| test_v6_45_e2e.py | 4 |
| test_v6_46_e2e.py | 4 |
| test_v6_47_e2e.py | 5 |
| test_v6_48_e2e.py | 4 |
| test_v6_49_e2e.py | 1 |
| test_v6_50_e2e.py | 2 |
| test_v6_51_e2e.py | 5 |
| test_v6_52_e2e.py | 4 |
| test_v6_53_e2e.py | 8 |
| test_v6_54_e2e.py | 2 |
| test_v6_55_e2e.py | 1 |
| test_v6_56_e2e.py | 2 |
| test_v6_58_e2e.py | 4 |
| test_v6_59_e2e.py | 5 |
| test_v6_60_e2e.py | 3 |
| test_v6_61_e2e.py | 2 |
| test_v6_62_e2e.py | 2 |
| test_v6_63_e2e.py | 1 |
| test_v6_64_e2e.py | 2 |
| test_v6_65_e2e.py | 7 |
| test_v6_66_e2e.py | 2 |
| test_v6_67_e2e.py | 3 |
| test_v6_68_e2e.py | 1 |
| test_v7_01_e2e.py | 3 |
| test_v7_02_e2e.py | 4 |
| test_v7_03_e2e.py | 3 |
| test_v7_04_e2e.py | 4 |
| test_v7_05_e2e.py | 3 |
| test_v7_06_e2e.py | 3 |
| test_v7_07_e2e.py | 3 |
| test_v7_08_e2e.py | 3 |
| test_v7_09_e2e.py | 3 |
| test_v7_10_e2e.py | 2 |
| test_v7_11_e2e.py | 4 |
| test_v7_12_e2e.py | 5 |
| test_v7_13_e2e.py | 4 |
| test_v7_14_e2e.py | 2 |
| test_v7_15_e2e.py | 1 |
| test_v7_16_e2e.py | 2 |
| test_v7_17_e2e.py | 2 |
| test_v7_18_e2e.py | 2 |
| test_v7_19_e2e.py | 2 |
| test_v7_21_e2e.py | 2 |
| test_v7_22_e2e.py | 2 |
| test_v7_23_e2e.py | 1 |
| test_v7_25_e2e.py | 1 |
| test_v7_26_e2e.py | 2 |
| test_v7_28_e2e.py | 3 |
| test_v7_29_e2e.py | 3 |
| test_v7_30_e2e.py | 4 |
| test_v7_31_e2e.py | 4 |
| test_v7_32_e2e.py | 4 |
| test_v7_33_e2e.py | 5 |
| test_v7_34_e2e.py | 7 |
| test_v7_35_e2e.py | 1 |
| test_v7_36_e2e.py | 1 |
| test_v7_37_e2e.py | 1 |
| test_v7_38_e2e.py | 1 |
| test_v7_39_e2e.py | 2 |
| test_v7_40_e2e.py | 3 |
| test_v7_41_docx_e2e.py | 1 |
| test_v7_41_e2e.py | 2 |
| test_v7_41_pdf_epub_e2e.py | 1 |
| test_v7_42_e2e.py | 3 |
| test_v7_43_e2e.py | 3 |
| test_v7_44_e2e.py | 2 |
| test_v7_45_e2e.py | 2 |
| test_v7_46_e2e.py | 2 |
| test_v7_47_e2e.py | 2 |
| test_v7_48_e2e.py | 5 |
| test_v7_49_e2e.py | 3 |
| test_v7_50_e2e.py | 1 |
| test_v7_51_e2e.py | 1 |
| test_v7_52_e2e.py | 1 |
| test_v7_53_e2e.py | 1 |
| test_v7_54_e2e.py | 1 |
| test_v7_55_e2e.py | 1 |
| test_v7_56_e2e.py | 1 |
| test_v7_57_e2e.py | 1 |
| test_v7_58_e2e.py | 1 |
| test_v7_59_e2e.py | 1 |
| test_v7_60_e2e.py | 4 |
| test_v7_61_e2e.py | 1 |
| test_v7_62_e2e.py | 1 |
| test_v7_63_e2e.py | 2 |
| test_v7_64_e2e.py | 1 |
| test_v7_65_e2e.py | 1 |
| test_v7_66_e2e.py | 1 |
| test_v7_68_e2e.py | 1 |
| test_v7_69_e2e.py | 2 |
| test_v7_70_e2e.py | 1 |
| test_v7_71_e2e.py | 1 |
| test_v7_72_e2e.py | 2 |
| test_v7_73_e2e.py | 3 |
| test_v7_74_e2e.py | 4 |
| test_v7_75_e2e.py | 1 |
| test_v7_76_e2e.py | 1 |
| test_v7_77_e2e.py | 1 |
| test_v7_78_e2e.py | 1 |
| test_v7_79_e2e.py | 3 |
| test_v7_80_e2e.py | 5 |
| test_v7_81_e2e.py | 4 |
| test_v7_82_e2e.py | 1 |
| test_v7_83_docx_render_e2e.py | 1 |
| test_v7_83_e2e.py | 1 |
| test_v7_84_e2e.py | 3 |
| test_v7_85_e2e.py | 7 |
| test_v7_86_e2e.py | 7 |

完整逐条：`logs/perf-assert-sweep-2026-12-27/wired_checks.csv`（328 行：file,line,id,budget_ms,metric）+ `sweep_plan.json`（自动 300 条原断言/原比较）+ `audit_wired_files.json`。

### 4.2 前序已接（本次未改，仅保留）

- BASELINE 原有 63 checks：`v6_31/v6_19/v6_20/v6_21/v6_23/v6_36/v6_24/v6_32/v6_30/v6_34/v6_35/v6_67/v6_25/v6_22/v6_33/v7_20/v7_24/v7_27/v7_67/v6_12 induction` + `run_lock_cli` 等（见 `baseline_before_sweep.json` 的 checks 与原始 `SUBAGENT-PERF-GATE-REPORT.md` / `-TAIL-REPORT.md`）。
- 这些文件的 21 个未改动模块仍保持原样：`test_induction_perf.py`, `test_run_lock_cli.py`, `test_v6_19..25/30..36_e2e.py`, `test_v7_20/24/27/67_e2e.py`, `test_windows_p01_perf.py`。
- 其中 `test_v6_67_e2e.py` 本次另有 3 条新 check（§2），原 `v6_67.timeout_kill.elapsed` 条目未动。

### 4.3 剩余（不接）：6 条语义超时等待（原样保留，非吞吐/延迟预算）

| 文件:行 | 断言 | 为什么不接 |
|---|---|---|
| `test_integrity_lock.py:100` | `0.15 <= elapsed < 3.0` | FileLock waiter timeout=0.18s：等待时长本身就是行为（下界也要成立），不是性能回归上界 |
| `test_plugin_sandbox.py:409` | `rec['duration_ms'] >= 250 and elapsed < 15` | infinite-loop 故意 timeout_ms=300 的 kill 语义（配合 250 下界），非 perf 预算 |
| `test_v6_51_e2e.py:377` | `dt < 4.0` | local-model-check 配置 timeout_ms=250 必须及时超时返回 |
| `test_v6_51_e2e.py:564` | `perf_counter()-t0 < 4.0` | 失败模式循环含 sleep/timeout_ms=250，验证超时返回语义 |
| `test_v7_network_http_e2e.py:401` | `elapsed < 5.0` | 慢 HTTP 源按配置 timeout=0.2s fail-fast |
| `test_v7_network_http_e2e.py:831` | `monotonic()-started < 1.5` | provider /slow 按 timeout=0.25s 失败 |

（这些断言若接入 gate，会把「故意等待 timeout」的语义误当吞吐预算；故不接。除此之外 AST 复扫无 timing-derived 数值断言残留。）

### 4.4 无需接（非实时计时预算，保留原断言）

- **内存/体积类**：can_build `len(blob)<=1_000_000`、dry_run `peak<=100MB`、explain `size<=1MB`、goal `len(blob)<=500KB`、order_from_goal determinism、v6_43 `metrics.elapsed_ms>=0` 等：不是时间预算。
- **固定夹具/证据字段**：如 `test_v7_59` `duration_ms==1800`、`test_v7_86` event duration 等值、`test_v6_67` `timeout_ms==300/250<=duration<3000`、`test_v6_51` `latency_ms>=0`、`test_windows_i01_diagnostics` 期望 p50/p95 常量、`test_v7_60` 固定 tokens 等——在断言输出数据的确定性，不是测量实时耗时。
- **P-01 / Windows SLO 自有门**：`test_windows_p01_perf.py`（已用 perf_gate；本次未改）、`test_windows_perf_slo.py` + `scripts/windows_startup_bench.py --check`（脚本内建 gate；本次未改）、`WINDOWS_IADE_PERF_SLO-2026-12-24.json` 也未改——按任务不碰 P-01 SLO。
- **只打印不断言的度量**：如 order_perf `cold_ms`、recording/reflow print 段等（无断言，不构成预算）；`time.time()` deadline 轮询（`test_run_contract.py`、`test_task198_guard_and_archive_txn.py`、`test_v6_58:91/493` 等）是等待机制不是预算；`perf_counter_ns()` 仅用于临时文件名（v7_59）。
- 关键词复扫剩余的 100 条数值断言（`residual_keyword_asserts.json`）逐条确认都属于上面类别或纯功能断言（例如 token budget、status、数量、pinned duration、SLO 文档字段等）；清单在 `logs/perf-assert-sweep-2026-12-27/`（原始 `timing_assert_candidates_v2.json` + `residual_timing_asserts_final.json`）。

## 5. BASELINE / QUIET_REFERENCES 变更（可核对）

- 用 `logs/perf-assert-sweep-2026-12-27/merge_baseline.py` 从**改前快照**（`baseline_before_sweep.json` / `quiet_references_before_sweep.json`，均为开始本任务时的副本）重建：原 63 条深比较全等（`validate_sweep.py` 逐条断言），`schema/created_at/host/calibration/thresholds` 全等；只追加 328 条并更新 `capture.checks`、`capture.provisional`、note、`updated_at`、`sweep` 元数据。
- 现 BASELINE：**391 checks** = 52 非 provisional（47 旧计划参考 + 5 条另一 agent 的 quiet capture）+ **339 provisional**（11 旧 + 328 新）。每条新条目的 `source` 写明 `provisional … test=<file>:<line>`；`baseline_ms == budget_ms`，`relative_limit=1.3`。
- 哈希：`BASELINE.json` sha256 `671206CA5560E4184F9F07399E0237D30D7CF540E5DBBD96F54B3A1DF645BC6D`；`QUIET_REFERENCES.json` sha256 `3AC9204131248BBA250AD68E3A9626C074D308EA4F64B9C1F3DB010FE6A1E50B`。
- QUIET_REFERENCES 同步追加 328 条同一 provisional 参考（现 391 条）。**注意既有分歧**：另一 agent 只把 5 条 quiet capture 合入 BASELINE，未回写 QUIET_REFERENCES；因此直接 `python scripts/perf_gate_baseline.py --from-references QUIET_REFERENCES.json` 会丢掉那 5 条 quiet 值。本次不擅自回写别人产物，留 note 提醒；勿盲跑 rebuild。
- 没有伪造安静 capture，没有 `--allow-noisy`，没有改任何阈值/校准。

## 6. 验证证据

- `validate_sweep.py`：`VALIDATION OK: checks 63->391 (+328), existing 63 intact, all configs resolve, all call budgets match`（用 `perf_gate.measure` 以 synthetic env 对 391 条全部配置解析，无 PerfGateConfigError；并逐条比对 328 个调用点 budget/metric 与 BASELINE 一致）。
- `python -X utf8 -m pytest app/tests/test_perf_gate.py app/tests/test_windows_p01_perf.py -q` → **34 passed in 2.26s**（21 + 13；含新增 4 个单测）。
- `python -X utf8 -m pytest app/tests/test_capability_registry_perf.py app/tests/test_recording_perf.py -q` → **3 passed in 11.87s**。
- `python -X utf8 -m pytest app/tests/test_reflow_perf.py app/tests/test_v7_35_e2e.py::test_13_cli_human_help_verify_perf_and_docs app/tests/test_v6_44_e2e.py::test_q14_perf_and_regressions app/tests/test_v6_53_e2e.py::test_13_performance_export_verify_inspect_list_import_confirm app/tests/test_v6_18_e2e.py::test_s5_performance_budget_100_orders -q` → **5 passed in 18.12s**。
- 带 opt-in 环境变量的专用 perf 模块：
  - `NF_RUN_ORDER_PERF=1 NF_RUN_GOAL_PERF=1 NF_RUN_EXPLAIN_PERF=1 pytest app/tests/test_order_perf.py app/tests/test_order_from_goal_perf.py app/tests/test_explain_perf.py -q` → **4 passed in 27.03s**。
  - `NF_RUN_CAN_BUILD_PERF=1 NF_RUN_DRY_RUN_PERF=1 pytest app/tests/test_can_build_perf.py app/tests/test_dry_run_perf.py -q` → **2 passed in 9.08s**。
- 其它手工接入定向：`test_v6_67_e2e.py::test_q14_performance_docs_and_regression` 1 passed (3.85s)；`test_v6_58_e2e.py::test_04... + test_v6_68_e2e.py::test_q14...` 2 passed (10.67s)；`test_v6_52_e2e.py::test_13...` 1 passed (5.97s)；`test_v6_51_e2e.py::test_13... + test_bench_replace.py` 2 passed (2.88s)。
- `python -X utf8 -m py_compile` 132 个改动 py 文件 → bad 0；`git diff --check -- app/tests results/app/perf-gate` → exit 0（已修掉尾部空行后复验）。
- `python -X utf8 -m pytest app/tests --collect-only -q` → **9531 tests collected in 50.66s**（全部模块可 import/collect）。
- 现场 verdict 证据（`verdict_tally.json`，来自 `results/app/perf-gate/sessions/session-*.jsonl`）：本次实际跑到的 18 个模块里共 **54 个新 check 有落盘记录，54/54 `ok`、0 over_budget、0 regressed、0 noisy_environment**；其中 33 条 `env_noisy=true` 但 measured 仍 ≤ 绝对预算（gate 规则：达标即 ok），21 条安静。`rounds=1`、`captured=false`。
- **未跑全量 pytest**（9531 tests，正常运行约 16 分钟；只做 collect 与定向）；未做安静窗口重录（新 328 条仍 provisional）。

## 7. 遗留 / 风险 / 设计偏差（如实）

1. **328 条新基线全是 provisional**（无安静实测；按前例用未改标称预算当保守参照）：绝对 SLO 与噪声归因有效，但相对回归灵敏度弱（要 ratio>1.3×budget 才 regressed）——待安静窗口 `NF_PERF_GATE_CAPTURE` capture 后用 builder 替换；不要用 noisy capture。
2. **328 条均为单轮快照判定（check_samples）**，没有 `measure` 的多轮重试/中位吸收单次 spike。原因：这些旧计时块多为一次性/会改状态/自跑循环后已聚合，重跑需要重构 fresh root（本轮未做）。噪声下超预算会 `noisy_environment`→skip（inconclusive），安静超预算会 over_budget/regressed 抛红；但单次 spike 不会像 measure 三取中那样被吸收。若后续需要更强抗噪，可为具体模块改成多轮 replay。
3. **preflight 快照位置**：统一插在每个测试函数顶部（docstring 后），在该函数第一个计时块之前；不是紧贴每个计时块之前。若函数含大量前置 setup（可能耗几十秒），快照可能早于实际计时环境；环境归因仍是真实测量前的证据。
4. 比较运算符：原断言多为严格 `<`，`check_samples` 与既有 gate 一样判 `measured <= budget_ms`；数值预算未改（仅边界等号由 fail 变 pass，浮点上无实际放宽）。原有 p95 口径（有的用 `int(n*0.95)-1`、有的自写 ceil）未改——自动/手工都传入原始样本或原统计值，`metric` 按变量名选 p95/p50/max；对 `p95` 单值样本等价原值。
5. 原 `test_v6_39_e2e.py` 的 `dt <= 30000.0`（消息写 `{dt:.2f}s`）疑似原意 30000ms 的单位笔误，但任务要求不改预算，本次保留原值 30,000,000ms（`v6_39_e2e.dt.max`）。这是既有可疑预算，不是本轮改动造成。
6. 既有 `QUIET_REFERENCES` 与 BASELINE 的 5 条 quiet capture 分歧（§5）留给 lead/基线 owner 决定是否回写；本次未动那 5 条既有条目。
7. 未 commit；未碰 `GATES.json` / `SELF_AUDIT.json` / `conftest.py` / P01 SLO / `scripts/windows_perf_gate.py`。工作区原有 `.ptc-*`、`perf.json`、其它 agent 的 BASELINE/untracked 证据保持原样。

## 8. 产物 / 复跑

- 本报告：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-PERF-ASSERT-SWEEP-REPORT.md`
- 审计目录 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-assert-sweep-2026-12-27/`：
  - `timing_assert_candidates.json` / `timing_assert_candidates_v2.json` / `timing_assert_timedparts.json`（改前 AST 候选/拆分）
  - `sweep_convert.py`（自动转换器，支持 dry-run/--apply）、`sweep_plan.json`（300 条映射）、`merge_baseline.py`、`validate_sweep.py`、`audit_tally.py`
  - `wired_checks.csv`（全部 328 行）、`audit_wired_files.json`、`audit_summary.json`、`verdict_tally.json`、`residual_timing_asserts_final.json`、`not_applicable_semantic.json`
  - `baseline_before_sweep.json` / `quiet_references_before_sweep.json`（改前快照，供 diff/核对）
- 复跑：
  ```powershell
  python -X utf8 -m pytest app/tests/test_perf_gate.py app/tests/test_windows_p01_perf.py -q
  python -X utf8 results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-assert-sweep-2026-12-27/validate_sweep.py
  git diff --check -- app/tests results/app/perf-gate
  ```
