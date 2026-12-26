# SUBAGENT P-01 报告 · Perf harness / SLO / Myers DiffLines

- Timeline: `tree=tree-8e24d54d8f5d9ac3` / `task=p-01`
- HEAD: `1b0a5b557256f3a2eb34da2f5aa244bfb15708f5`（未 commit / 未 reset / 未 stash）
- 日期：2026-12-26（Asia/Shanghai）
- 未改：GATES / SELF_AUDIT / conftest / 既有 pytest tests list 行 / risk.json / 阈值；既有 `core-startup-abi` 条目 budget 200ms、runs 20、known_flaky 原样保留。

## 做了什么

### 1) 真实 perf.json（App.Core harness，不伪造 UI 数据）
- 新增 `app/windows/tests/NFStudio.App.Core.Tests/P01PerfHarness.cs`，以 `--perf-harness` 模式挂在既有 App.Core.Tests 程序上（Program.cs 入口拦截后直接跑 harness，不新增 csproj，README/docs_stats 测试项目计数仍为 8）。没有可执行 App 也能在 CI 测。
- 5 个真实可测负载（每个样本 = 一批真实调用；`duration_ms` 为该批均值/单次调用；结果校验计入计时）：
  - `startup-appcore-home-diag`：`HomePaths.DataHome()`（建布局）+ `StartupDiag.Init/Mark`（隔离 `NFSTUDIO_HOME`，在程序旁临时目录、finally 清理），batch 100。
  - `startup-capability-catalog`：`CapabilityCatalog.LoadDefault()`（真实读 1.99MB `app/capability-registry.json`、canonical SHA-256 复算、解析），batch 4。
  - `list-orders-1000`：`OrderListViewModel(FakeOrdersService{ListResult=1000 rows}).Refresh()`（真实走 `OrderListPresentation.Card` 派生 + 默认排序 + DisplayRows），batch 200。
  - `diff-5000-lines`：`WorkbenchCodeOps.DiffLines`（Myers）5000 行 / 25 处散点改行，batch 60。
  - `diff-10000-lines-1mb`：10000 行 / 50 处散点改行，≥1,000,000 bytes（约 1MB），batch 30。
- 每个 op：runs=20、warmups=3；output 为 `nf-windows-perf-samples/1` 原始样本，由 gate 用 nearest-rank（与 I-01 同一算法）聚合成 `nf-windows-perf/1`。
- 落盘真实实测：`results/app/perf.json`（source=`appcore-harness`，sample_count=100，100 ok / 0 failed；generated_at 2026-12-26T02:47:08Z）。**这不是 WinUI 帧/交互测量**：harness 的 `ui:false`、每个 workload description 与 SLO 的 surface/budget_basis 都写明仅 App.Core harness。

#### perf.json 实测（2026-12-26 本机，Windows 10.0.26300 / .NET 8.0.34 / 20 logical CPUs）
| op | p50 ms | p95 ms | SLO budget p50/p95 ms | batch | n / failed |
|---|---:|---:|---|---:|---|
| startup-appcore-home-diag | 0.335 | 0.355 | 20 / 20 | 100 | 20 / 0 |
| startup-capability-catalog | 33.482 | 38.778 | 150 / 150 | 4 | 20 / 0 |
| list-orders-1000 | 0.377 | 0.422 | 300 / 300 | 200 | 20 / 0 |
| diff-5000-lines | 1.301 | 1.537 | 500 / 500 | 60 | 20 / 0 |
| diff-10000-lines-1mb | 4.308 | 5.058 | 500 / 500 | 30 | 20 / 0 |

### 2) SLO 扩展（不是只加 core ABI 1 条）
- `results/app/WINDOWS_IADE_PERF_SLO-2026-12-24.json`：原 `core-startup-abi` 不动；新增 5 条 `kind=appcore-harness`、`ui:false` 条目（各带 `harness_op`、runs、warmups、budget_p50_ms、budget_p95_ms、budget_basis、note、evidence）。
- 预算没有放宽：全部 ≤ 蓝图 v2 `G 上限（冷启动 ≤1.5s；列表 1000 初始 ≤300ms；diff 1MB ≤500ms）。startup 两个子步只占冷启动预算的 20ms / 150ms；list 300ms；diff 500ms。evidence 的 p50/p95 直接取 `results/app/perf.json`。

### 3) >10% 回归 gate（常量 0.10，不能由 baseline 文件放宽）
- `scripts/windows_perf_gate.py`：`--check` 跑 harness（或 `--harness-json` 用录好的原始样本）→ 聚合 → 检查：(a) 每条 harness SLO 存在、failed=0、count≥runs、p50/p95≤budget；(b) 当前 p50 或 p95 若 > baseline×1.10 则红，op 缺失/未覆盖/基线缺失也红。`REGRESSION_LIMIT = 0.10` 是脚本常量，baseline 里的 `regression_limit_pct` 仅说明用，不参与放宽。
- 基线：`results/app/WINDOWS_IADE_PERF_BASELINE-2026-12-26.json`，schema `nf-windows-perf-baseline/1`，记录了本机 5 次独立校准 run 的 envelope（每个 op 的 baseline p50/p95 = 5 次中的最大值，并保留 `calibration_p50_ms/p95_ms`；head=1b0a5b557）。这是噪声上限型基线，避免把一次 p95 抖动当回归。
- `--write-baseline PATH [--harness-json raw.json ...]` 只在显式调用时重写基线；`--self-test` 覆盖 percentile/聚合、budget 超限、failed、样本数不足、missing/未覆盖、+10% 边界通过、+11% 的 p50/p95 均红、baseline 篡改 limit 不放宽。
- CI（`.github/workflows/app-native.yml`）：在既有 `dotnet App.Core tests` 之后新增 3 步：`python scripts/windows_perf_gate.py --check --perf-out app/windows/build/perf.json`、新 pytest（单独一步跑 `app/tests/test_windows_p01_perf.py`，未动既有那一行 tests list）、upload `nfstudio-windows-perf` artifact（app/windows/build/perf.json）。push/pull_request paths 增加 perf gate 脚本、startup bench、`results/app/perf.json`、`results/app/WINDOWS_IADE_PERF_*.json`。YAML 可解析（18 steps）。

### 4) DiffLines：整表 LCS DP → Myers O(ND)
- 新增 `app/windows/src/NFStudio.App.Core/MyersLineDiff.cs`：公共前后缀剥离后做 Myers forward 对角搜索 + trace 回溯，O(ND) 时间；trace 上限 `MaxTraceEdits = 3000`（内存上限约 (3001)^2 int）。超过上限才退化为中间段整段删+整段插（内容逐行精确，但不再声称最短编辑脚本）。
- `WorkbenchCodeOps.DiffLines` 改为调用 `MyersLineDiff.Compute(a,b)`，输出格式不变（`  / - / +` 行前缀；CRLF→LF 归一；末尾 AppendLine 语义不变），不再分配 `new int[sa+1, sb+1]` 二维 DP。
- 新 `P01DiffTests.cs` 注册在 Program.cs 失败门之前（仅此一处；删掉了原先在失败门之后、失败也没人看的旧大文件 Check）：
  - 精确性：固定文本断言、空串/CRLF/纯增/纯删/多行替换；200 组随机小输入的逐行重建 + 编辑数对照测试内 LCS DP oracle（最短编辑数相等）。
  - 性能/规模：5000 行 25 处修改、10000 行 ≥1MB 50 处修改，重建 before/after 精确、编辑数最少（25-/25+、50-/50+）、时间断言 <1500ms；另有 4000×4000 全不同输入的兜底测试（重建精确、整段替换、<5000ms）。

### 5) 测试登记
- 新 `app/tests/test_windows_p01_perf.py`（9 项）：SLO 新条目/预算不高于蓝图上限/`core-startup-abi` 仍 200ms；perf.json schema/样本/percentile 与 operations 重算一致；baseline 是 5-run envelope 且 gate 接受；budget 超限/failed/样本不足/missing 必红；+11% 的 p50/p95 必红、恰好 +10% 通过、篡改 baseline limit 不放宽；CI 接线与未新增第 9 个 csproj；源码静态断言 Myers 且无 DP；diff 测试注册在失败门之前且含 5000/10000 行。
- `results/app/WINDOWS_IADE_PERF_SLO-2026-12-24.json` evidence 已更新为本次 `perf.json` 的实测 p50/p95。

## 验证证据（本机 2026-12-26）

| 命令 | 结果 |
|---|---|
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo`（NF_CORE_DLL 指向 release core） | **exit 0**；PASS；P01 DiffLines 5000/25=2ms、10000/~1MB/50=6ms、4000×4000 fallback=43ms |
| `dotnet build app/windows/tests/NFStudio.App.Core.Tests/... -c Release --nologo` | **0 warning / 0 error**（harness 模式集成后） |
| `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` | **exit 0**，CoreClient/App.Core/App 均构建；log 中 `error` 行 0（App 源码在该次之后未变） |
| `python scripts/windows_internal_quality_ratchet.py --check` / `--self-test` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；`self-test ok (3 regressions detected, decrease allowed)` |
| `python scripts/windows_perf_gate.py --self-test` | `WINDOWS PERF GATE: self-test ok ...`（exit 0） |
| `python scripts/windows_perf_gate.py --check --perf-out results/app/perf.json` | **exit 0**，`WINDOWS PERF GATE: ok (5 App.Core harness SLO entries within budget; p50/p95 <= baseline +10%)`；写 100 samples / 5 operations |
| `python -m pytest app/tests/test_windows_p01_perf.py app/tests/test_windows_docs_stats.py app/tests/test_windows_perf_slo.py app/tests/test_windows_i01_diagnostics.py app/tests/test_windows_internal_quality_ratchet.py -q` | **21 passed in 4.75s** |
| 相邻回归 `ops_registered / quality_ratchet / docs_stats / csharp_coverage / a04_block_split / workbench_typed_view / diff_typed_view / feature_ledger` | **47 passed in 6.81s** |

## 遗留 / 设计偏差（如实）

- **未做 WinUI 实测**：没有进行真实 WinUI 冷启动到可交互、切页、列表 1000 条渲染/≥55fps、UI 线程 1MB diff 后台化、同步段 <16ms 的测量；本任务全部数值是 App.Core harness（`ui:false`），不能把 checklist `G` 的 UI 行标成 implemented。`Thread.Sleep(120)`（OrderDetail）/App.xaml GetAwaiter/搜索 debounce 未动，也不在本任务可改面内。P-01 仍未 fully done（perf framework/SLO/gate/Diff 算法这几项从 missing/open 推进）。
- harness 两个 startup 负载只是 App.Core 子集：`home-diag` 含 Resolve/数据根布局/diag init+Mark，不含单实例、互斥锁、迁移维护、StartupDiag.BeginBoot/CompleteBoot、核心 ABI、WinUI 自定义控件/渲染/合成、点击到可交互；`capability-catalog` 是 App 启动后命令面板才读的 2MB registry 加载，用来代表 App.Core 启动路径里可复现的重活，不是 App 构造器必经步骤。
- 测量单位/噪声：一个样本是 batch 内多次真实调用的**均值**（batch 100/4/200/60/30），p50/p95 是对 20 个样本均值做 nearest-rank；不是对每一次单请求的原始尾延迟。批大小用来压抖动（单独样本时 p95 飘 2–4 倍）。本机并发环境下的 p95 天然有 ±5–15% 波动，所以 baseline 取 5 次独立校准 run 的 max envelope（p50 也同样取 max），并在 `calibration_*` 保留各次值；`+10%` 阈值本身未放宽。
- **CI 硬件差异风险（未验证）**：本地没有运行 GitHub Actions；baseline 是本机 5 次校准的 envelope，windows-latest 的 CPU/磁盘可能比本机慢或快，首次 CI 若因为机器差异红，需要 owner 在目标 runner 上用 `--write-baseline` 重录并记录依据（不能改 gate 常量）。本次只在本机验证 gate/自测/workflow 配置，不声称云端全绿。
- Myers 兜底：当最短编辑数 > `MaxTraceEdits=3000` 时，中间段用整段删除+插入（逐行内容精确、仍 O(n+m) 完成，但不是最短脚本）；5000/10000 散点场景 D=50/100，走精确最短路径（随机 200 对与 oracle 对照）。歧义输入下的删除/插入先后次序可能与旧 DP 不同（同为最短脚本）；未发现调用方依赖该次序（既有断言只检查包含行）。
- baseline 生成后，harness 从临时独立项目并入既有 App.Core.Tests 的 `--perf-harness` 模式（避免 README/docs_stats 测试项目计数 8→9 的越权改动）；baseline 的 5 次校准 run 是并入前同一实现、同一机器上的实测 envelope；并入后的 `perf.json` 是重新实测的最终数据，gate 在该数据上通过。
- SR-23 risk.json 状态仍 open（owner lead，本任务未改 risk.json/GATES/SELF_AUDIT）；建议 lead 用本报告与测试作为 fixed 证据更新台账。没有跑全量 pytest / 全量 app-native workflow；只跑了上述受影响面与本机 gate。
- 并发工作区：开始前已存在的 `app/results/GATES.json`、`app/results/SELF_AUDIT.json` 修改及 `.ptc-*`、`SUBAGENT-A05-REPORT.md`、`ux-p2-share-out/` 未触碰。

## 变更文件

修改：`.github/workflows/app-native.yml`、`app/windows/src/NFStudio.App.Core/WorkbenchCodeOps.cs`、`app/windows/tests/NFStudio.App.Core.Tests/Program.cs`、`results/app/WINDOWS_IADE_PERF_SLO-2026-12-24.json`

新增：`app/windows/src/NFStudio.App.Core/MyersLineDiff.cs`、`app/windows/tests/NFStudio.App.Core.Tests/P01DiffTests.cs`、`app/windows/tests/NFStudio.App.Core.Tests/P01PerfHarness.cs`、`scripts/windows_perf_gate.py`、`app/tests/test_windows_p01_perf.py`、`results/app/perf.json`、`results/app/WINDOWS_IADE_PERF_BASELINE-2026-12-26.json`、本报告。
