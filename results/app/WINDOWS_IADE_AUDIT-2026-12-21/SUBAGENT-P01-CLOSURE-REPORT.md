# SUBAGENT P-01 CLOSURE 报告 · Perf harness 生产 Orders 列表口径补齐 + order-list 优化

- Timeline: `tree=tree-8e24d54d8f5d9ac3` / `task=p-01`
- HEAD: `dea57756b2cec16c7726d075c6333af4199e6eac`（未 commit / 未 reset / 未 stash）
- 日期：2026-12-27（Asia/Shanghai）
- 未改：`app/results/GATES.json`、`app/results/SELF_AUDIT.json`、conftest、既有阈值/预算（300ms 等原样）。未触碰其他 agent 的未提交改动。

## 结论（先看）

**P-01 不能标 done。** 把生产 Orders 列表数据路径单独量出来之后，它在 2026-12-27 本机 20 样本、20 成功的实测里是：

| op | p50 ms | p95 ms | max ms | 预算 p95 | 判定 |
|---|---:|---:|---:|---:|---|
| `list-orders-1000-production` | 349.927 | **364.957** | 365.646 | 300 | **BREACHED** |
| `list-orders-1000-fallback-ordercheck` | 499.092 | **512.506** | 513.405 | 300 | **BREACHED** |

（来源：`results/app/WINDOWS_IADE_PERF_ORDERS_PRODUCTION-2026-12-27.json`；nearest-rank，20 个 batch=1 的整页调用样本，ok=20/failed=0，`ui:false`。）

原有 VM-only `list-orders-1000` 的 2026-12-26 实测 p50 0.363 / p95 0.453 ms 只量 `OrderListViewModel` 的 Card 派生 + 排序 + DisplayRows；它仍然不能代表真实 OrdersPage 列表加载。缺口已用独立的生产口径补齐，但量出来超过 blueprint 的 1,000 条初始 ≤300ms，所以不是 done。

## 做了什么

### 1) 把 VM-only 与生产 Orders 列表路径分开（App.Core microbench，不是 UI 测量）

`app/windows/tests/NFStudio.App.Core.Tests/P01PerfHarness.cs`：

- gated 5 条的默认 `--perf-harness` 计划保持原 5 个 workload；`list-orders-1000` 的 op id **不改名**（为了不打断 2026-12-26 的 gated 基线/证据），但其 workload `scope` 加为 `vm-only`，name/description 明确写 VM-only：`FakeOrdersService` 只在内存返回 1,000 条预构造 `OrderRowView`，只量 `OrderListPresentation.Card` 派生 + 默认排序 + DisplayRows；不含 `orders/*.json` I/O、core `order-list`/`order-check`、WinUI XAML/虚拟化/渲染。
- 新 `--orders-production`：只跑 `list-orders-1000-production`（batch=1，整页一次调用）。setup 用真 core `order-new` + `canonical` 在隔离临时 home 写入 1,000 个真实 `orders/po_perf-*.json`（每个带 `delivery_form` snapshot，与 UI CreateDraft 落盘同一形态）。Body：`ProductionOrderService(client, fastHome).ListOrders()`（真 `_client.Call("order-list", dir)` → 批量 IPC → OrderRowView 映射）然后 `OrderListViewModel.LoadSnapshot(snapshot)`，断言 Loaded / TotalCount=1000 / DisplayRows=1000 / Invalid=0。
- 新 `--orders-fallback-evidence`：只跑 `list-orders-1000-fallback-ordercheck`（batch=1）。同一 1,000 单 + 一个 `mixed.JSON`（内容 `[]`），强制走 `ProductionOrderService.ListIndividually()`：C# 逐文件 `File.ReadAllText` + `JsonNode.Parse` + 每单一次 core `order-check`，断言 1000 valid + 1 invalid（文件 `mixed.JSON`）。这是兼容回退，**不是 HEAD 默认 OrdersPage 加载路径**。
- HEAD 默认生产路径（静态核对）：`app/windows/src/NFStudio.App/Pages/OrdersPage.ListUx.cs:28` 已经是 `await PageOps.RunAsync(lease, ct => BackgroundWork.Run(() => svc.ListOrders(), ct), snapshot => { ... vm.LoadSnapshot(snapshot); ... })`（commit `9032c68ce` 起）；`ProductionOrderService.List()` 第 70 行 `_client.Call("order-list", ...)` 批量返回摘要，只有 `_client is null` / 非小写 `.json` 扩展名 / 结果计数不符时才 `ListIndividually()`（第 108 行 `CoreOps.op_order_check`）。所以「真实 OrdersPage 每单 order-check 同步路径」在 HEAD 已不是默认路径；但 reviewer 指出的实质问题（VM-only 数不代表真实列表加载）成立，已用 production op 单列。
- 测量边界（明确）：全部 `ui:false`、App.Core harness。production 样本计时包含 1,000 个真实落盘订单的目录枚举 + core `order-list` + 映射 + `LoadSnapshot`；**不含** WinUI XAML 绑定/虚拟化/渲染/合成、UI 线程调度/帧时间、`EnsureAsync`、点击到可见；也不是 UIA 端到端。`--orders-production` 是证据模式，用 `NF_CORE_DLL`/`CoreTestSupport.TryLoad()` 加载真 `nf_app_core.dll`；core 不可用时样本记 failed（不伪造通过）。
- 其它元数据：workload 增加 `scope` 字段写进 raw JSON；raw 顶层增加 `suite`（`core` / `orders-production` / `orders-fallback-evidence`）。

### 2) core order-list / CoreClient 优化（保留，用于把 ~500ms 往下压；仍未 <300）

原瓶颈（本机 profile，慢态 1,000 单单线程）：`fs::read` ~195ms、parse ~35ms、`check_invariants` ~93ms、summary ~16ms，另有输出/解析开销；`raw client.Call(order-list)` ≈ 490-515ms；`OrderListViewModel.LoadSnapshot` 仅 ~0.6ms。

- `app/core/src/ops/order.rs`：`order_list` 的单文件 `fs::read`+parse+`check_invariants`+`summary` 抽为 `scan_order_file`，用 `std::thread::scope` 按 `available_parallelism().clamp(1,16)` 分片并行，合并后仍按 `updated_at`/`id` 倒序排序，invalid 按 file 排序（语义/输出形状不变）。`summary` 不再调 `po::view(order)`（那会 deep clone 整个 order 含大 snapshot），直接读 `runs.last().lock_digest`/`latest_run` 与 `next_action`。返回信封用 `serde_json::Map` 直接 move `Vec<Value>`，不再 `json!({... valid ...})` 触发的“序列化再解析”。
- `app/core/src/canonical.rs`：`digest_value` 增加无 per-node path 分配的 `encode_for_digest`（与 canonical 字节规则一致：key 排序、紧凑、UTF-8、禁 float/depth），遇 float/超深时回退原 `encode` 以保持原错误文案/path；`parse_json_bytes` 先走无分配 `within_depth`，仅失败时才调用原 path-building `check_depth`。
- `app/windows/src/NFStudio.CoreClient/CoreClient.cs`：`CoreResponse.Parse` 改 `root.Remove("result", out result)` detach 子树，去掉每次 `Call` 的 `root["result"].DeepClone()`（1,000 行结果整棵 DOM 的复制）。这对 fallback 的 1,000 次 order-check 收益最大。
- 实测效果（本机 probe，非最终 evidence）：生产路径约 **500ms → 293-316ms**（不同批次，runs=4/8/10）；fallback 约 **2,080ms → 490-570ms**；最终 20-run 证据见上表 349.9/365.0、499.1/512.5（长跑后机器进入持续负载下的降频/配额态，比短 probe 慢）。仍未 <300ms。

### 3) SLO / baseline / perf.json / gate / CI（不放宽任何既有断言/阈值）

- `results/app/perf.json` 与 `results/app/WINDOWS_IADE_PERF_BASELINE-2026-12-26.json` **恢复为 HEAD 字节相同的 2026-12-26 gated 记录**（5 条、基线数值与 calibration 数组原样：vm-only p50 0.378 / p95 0.485）。未重新校准、未放宽 `REGRESSION_LIMIT=0.10`、未改任何既有预算（core 200 / startup 20/150 / list 300 / diff 500）。
- `results/app/WINDOWS_IADE_PERF_SLO-2026-12-24.json`：gated 5 条补 `gated:true`；`appcore-list-orders-1000` 加 `scope:"vm-only"` 并把 `budget_basis`/`note` 改成明确 VM-only（预算 300、id、证据值不动）。新增两条 `kind:"appcore-evidence"`、`gated:false`、`status:"breached"` 的条目（预算仍 300）：`appcore-list-orders-1000-production`、`appcore-list-orders-1000-fallback-ordercheck`，`evidence` 里写实测 p50/p95/max 与 source；`harness.orders_production_evidence` 指向证据文件。**production 没有进 gated 通过集合**（见“遗留”）。
- 新证据文件 `results/app/WINDOWS_IADE_PERF_ORDERS_PRODUCTION-2026-12-27.json`：`nf-windows-perf/1`，40 samples / 2 operations，`harness.suite="orders-production+orders-fallback-evidence"`、`ui:false`、`runs=20`、`warmups=3`；`evidence_only:true`；`gate={gated:false,budget_p95_ms:300,status:"breached"}`。每 op 由 gate 的 nearest-rank 重新聚合，测试会按 samples 重算核对。
- `scripts/windows_perf_gate.py`：docstring/aggregate 增加 suite；新增 `merge_raws`（把隔离的 core/production/fallback raw 合并）；`run_harness` 支持 `--orders-production` / `--orders-fallback-evidence`；新增 `--orders-evidence-out PATH`（各跑一次隔离的 production-only、fallback-only harness，合并、聚合、写证据 JSON，打印 BREACHED，exit 0 表示证据收集成功）。`--check` 的 gated 5-op 行为、`REGRESSION_LIMIT=0.10`、self-test 全部不变并通过。
- `.github/workflows/app-native.yml`：在既有 gate 步骤后新增非 gating 步骤 `Orders production list evidence (not gated; currently over the 300ms budget)`（`python scripts/windows_perf_gate.py --orders-evidence-out app/windows/build/perf-orders-production.json`）+ 新 artifact `nfstudio-windows-perf-orders-evidence` 上传。原 gated step、pytest list、core bench 未动。
- `app/tests/test_windows_p01_perf.py`：原断言保留并新增：SLO gated 5 条/evidence 两条 breached 字段/数值与证据文件一致；证据文件 samples 重算 p50/p95、40 samples、2 ops、scope 区分、两 op 都 >300；源码静态断言生产路径使用 `ProductionOrderService`+`order-new`+`canonical`、VM-only 段只用 `FakeOrdersService`、`OrdersPage.ListUx.cs` 走 `BackgroundWork.Run(() => svc.ListOrders(), ct)`、`ProductionOrderService` 默认 `order-list` 且有 `ListIndividually` 回退；CI 里 evidence 步骤/artifact 存在且 gated step 仍在。

## 验证证据（2026-12-27 本机）

| 命令 | 结果 |
|---|---|
| `dotnet app/windows/build/p01alt/NFStudio.App.Core.Tests.dll`（`NF_CORE_DLL=app/windows/build/core-p01/release/nf_app_core.dll`，源=当前修改） | **exit 0**，全量 App.Core tests PASS（含 P01 DiffLines 5000/25=2ms、10000/~1MB/50=9ms、4000x4000 fallback=78ms 等）；`app/windows/build/p01alt`、`app/windows/build/core-p01` 是本地隔离构建产物，不入库 |
| `dotnet build app/windows/tests/NFStudio.App.Core.Tests/... -c Release`（隔离 OutputPath） | 0 errors（最终 harness 源码编译通过） |
| `python -m pytest app/tests/test_windows_p01_perf.py app/tests/test_windows_perf_slo.py app/tests/test_windows_docs_stats.py app/tests/test_windows_i01_diagnostics.py -q` | **23 passed** |
| 相邻 `internal_quality_ratchet / quality_ratchet / ops_registered / csharp_coverage / feature_ledger / orders_typed_view / diff_typed_view / workbench_typed_view` | **51 passed** |
| `python scripts/windows_perf_gate.py --self-test` | `WINDOWS PERF GATE: self-test ok ...` |
| `python scripts/windows_perf_gate.py --orders-evidence-out results/app/WINDOWS_IADE_PERF_ORDERS_PRODUCTION-2026-12-27.json` | exit 0；production p50=349.927/p95=364.957、fallback p50=499.092/p95=512.506，均打印 BREACHED 300ms |

未跑/未绿的项（如实）：

- **live `--check` gate 在本机未绿**：长时间编译/probe 后本机处于降频/配额态，重测旧 5 条也整体约 1.5-2.4x 于 2026-12-26 基线（例：catalog p50 56.9 vs 基线 34.8；diff-10000 p50 7.2 vs 4.7；startup-home 0.785 vs 0.342）。我没有因此改基线或放宽阈值，恢复了 2026-12-26 的 `perf.json`/baseline；`pytest` 对 recorded `perf.json`+SLO+baseline 的 gate 断言通过。早先机器未降频时的旧 5-op probe 接近基线。**本机这次 live gate 不声称通过。**
- 未跑全量 Windows pytest（100+ 文件）与 GitHub Actions 云端；未跑 `cargo test` 全量 Rust 单测（时间/锁原因），但 App.Core tests 全量在优化后的 core 上 exit 0。
- 未做 WinUI/UIA 窗口级测量（时间/桌面条件）；所有数字是 App.Core harness。

## 遗留 / 设计偏差

- **P-01 not done**：生产路径 p95 364.957ms 仍 > 300ms 蓝图预算；fallback 512.506ms。要把 production 纳入 gated SLO，需要再降 20% 左右（目标 p95<300，且要在持续负载慢态下稳定），或 owner 明确改变蓝图预算（本次不允许，未做）。
- **production 未进 gated SLO**：SLO 中已登记为 `kind=appcore-evidence, gated=false, status=breached`；`windows_perf_gate.py --check` 的通过集合仍是旧 5 条。强行把 production 加入 gated 断言会立即红，违背“保持全部测试过/不放宽”，所以保留为可见的 breached evidence。
- 真实 UI p95/冷启动到可交互/p50/p95 帧率仍未测；生产 op 只是 `OrdersPage.RefreshListAsync` 所 await 的数据面（不含 `EnsureAsync`、XAML、虚拟化、合成）。
- 进一步优化线索：剩余热点未再细分（最终 Rust 代码保留并行分片上限 16 + 快 digest/depth + summary 去 clone）；慢态下 1,000 单仍有大量 `fs::read` 与 schema/invariant 校验；如继续，需要再 profile 后决定是否改动验证强度/缓存策略（缓存验证结果有陈旧/安全风险，不应草率做）。`summary` 优化与 `CoreResponse.Parse` detach 是通用路径改动，已由全量 App.Core tests 覆盖。
- `app/windows/src/NFStudio.App/Pages/PerformancePage.xaml.cs`、Program.cs、feature ledger 等文件在工作区有其他 agent 的未提交修改，本报告未把它们计为本任务改动。

## 变更文件

修改（本任务）：`.github/workflows/app-native.yml`、`app/core/src/canonical.rs`、`app/core/src/ops/order.rs`、`app/windows/src/NFStudio.CoreClient/CoreClient.cs`、`app/windows/tests/NFStudio.App.Core.Tests/P01PerfHarness.cs`、`scripts/windows_perf_gate.py`、`app/tests/test_windows_p01_perf.py`、`results/app/WINDOWS_IADE_PERF_SLO-2026-12-24.json`。

新增：`results/app/WINDOWS_IADE_PERF_ORDERS_PRODUCTION-2026-12-27.json`、本报告。

**未改但已恢复为 HEAD**：`results/app/perf.json`、`results/app/WINDOWS_IADE_PERF_BASELINE-2026-12-26.json`（gated 数值与 2026-12-26 完全一致；恢复用 git show 读取 blob 字节写回，非 checkout/reset/stash）。
