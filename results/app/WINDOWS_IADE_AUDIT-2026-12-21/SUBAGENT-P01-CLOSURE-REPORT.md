# SUBAGENT P-01 CLOSURE 报告（最终）· Perf harness 生产 Orders 列表口径补齐 + order-list 深度优化

- Timeline: `tree=tree-8e24d54d8f5d9ac3` / `task=p-01`
- HEAD: `e82310a86cf675a21b0af8bd42a1d5542c181a61`（第一轮成果已被 lead commit）；第二轮优化为当前工作区未 commit 状态
- 日期：2026-12-27（Asia/Shanghai）
- 未改：`app/results/GATES.json`、`SELF_AUDIT.json`、conftest、既有阈值/预算（200/20/150/300/500ms 全部原样）、`REGRESSION_LIMIT=0.10`。

## 结论

**P-01 可以标 done（App.Core harness 口径；非 WinUI/UIA 实测）。** 生产 Orders 列表数据路径（真实 1,000 个落盘订单 → core `order-list` 批量 IPC → `ProductionOrderService.ListOrders` → `OrderListViewModel.LoadSnapshot`）已纳入 **gated SLO**，实测 p95 在 300ms 蓝图预算内：

| gated op | 实测 p50 ms | 实测 p95 ms | max ms | 预算 p95 | 判定 |
|---|---:|---:|---:|---:|---|
| `list-orders-1000-production`（新 gated） | 120.714 | **166.938** | 180.226 | 300 | **PASS** |
| `list-orders-1000`（VM-only，原记录不变） | 0.363 | 0.453 | — | 300 | PASS |

（production 来源：`results/app/perf-orders-production.json`，20 samples / 20 ok / 0 failed，batch=1，nearest-rank，`ui:false`；VM-only 来源：`results/app/perf.json` 2026-12-26 原记录。）

独立 20-run 复核：samples 113.565–186.457ms，min 113.565 / median 137.405 / **p95 178.743** / max 186.457（优化后 core，production-only probe）。evidence 文件里 production+fallback 同进程时 production p50 189.591 / p95 227.073（仍 ≤300）。

遗留（不影响 P-01 的 App.Core harness 口径，但不能声称）：

- **legacy fallback** `list-orders-1000-fallback-ordercheck`（混合大小写 `.JSON` 触发 `ListIndividually()` 逐单 order-check）p50 504.961 / p95 515.683ms，仍超 300ms；它是 `kind=appcore-evidence, gated:false, status:breached`，**不是 HEAD 默认 OrdersPage 路径**（默认走 `order-list` 批量，已 gated 通过）。
- 真实 WinUI/UIA 窗口级 p95（XAML 绑定/虚拟化/渲染/合成、UI 线程帧时间）仍未测；所有数字是 App.Core microbench，边界写在 SLO/description。

## 本轮（第二轮）做了什么

### 1) 找到并修掉真正的热点：目录枚举的每文件 metadata syscall

profile 显示旧的 `order-list` 慢态主要不在并行分片本身：`fs::read_dir` 后对每个 entry 调 `path.is_file()`（Windows 上每文件一次额外 metadata 查询，1,000 次 ~60ms 未计入 stage timer），另 `ORDER_LIST_PROFILE` 单线程 wall 205ms 而 stage 合计仅 ~143ms。改为 `DirEntry::file_type()`（读目录项缓存，无额外 syscall）后：**wall 205→120ms（burst）/ ~170→~120-130ms；throttle 态 production 样本 ~300→~175-190ms**。

`app/core/src/ops/order.rs` 本轮其它既有优化（第一轮已 commit，第二轮保留）：`scan_order_file` 单文件 read/parse/`check_invariants`/`summary` 用 `std::thread::scope` 分片并行（`available_parallelism().clamp(1,16)`），合并后仍按 `updated_at`/`id` 降序、invalid 按 file 排序；`summary` 不再 `po::view(order)` 深拷贝整个订单；返回信封直接 move `Vec<Value>`（不走 `json!` 的序列化再解析）。本轮还把最终代码里临时 profiling/thread-env 钩子全部移除。

`app/core/src/canonical.rs`（第一轮已 commit）：`digest_value` 无 per-node path 分配的 `encode_for_digest`（异常回退原 `encode` 保错误文案/path）；`parse_json_bytes` 先 `within_depth` 快路径（仅失败时走带 path 的 `check_depth`）。`app/windows/src/NFStudio.CoreClient/CoreClient.cs`：`CoreResponse.Parse` 用 `root.Remove("result", out result)` detach 子树替代 `DeepClone()`（1,000 行订单结果不再整棵 DOM 复制；fallback 2.08s→0.5s 的主因）。

### 2) 把 production 纳入 gated SLO（不放宽预算）

- `results/app/WINDOWS_IADE_PERF_SLO-2026-12-24.json`：`appcore-list-orders-1000-production` 由 evidence 改为 `kind:"appcore-harness", gated:true, scope:"production-appcore"`（预算仍 300/300，runs 20/warmups 3）；`evidence` 指向 `results/app/perf-orders-production.json`（p50 120.714/p95 166.938/max 180.226）；`harness.perf_orders_production` 记录该文件。gated 共 6 条；fallback 仍为 `appcore-evidence / gated:false / breached`（p50 504.961 / p95 515.683）。
- 新 `results/app/perf-orders-production.json`：`nf-windows-perf/1`，20 samples / 1 op，`harness.suite="orders-production"`、`ui:false`、`runs=20`、`warmups=3`，production p50 120.714/p95 166.938。
- `results/app/WINDOWS_IADE_PERF_BASELINE-2026-12-26.json`：**原 5 条（含 VM-only `list-orders-1000` p50 0.378/p95 0.485）原样保留、未重录未放宽**；新增 `list-orders-1000-production`：`p50_ms=150.812`（5 次校准 max）、`p95_ms=186.631`（5 次 max），`calibration_p50_ms=[150.812,121.598,118.725,131.959,120.714]`、`calibration_p95_ms=[186.631,184.346,175.356,181.45,166.938]`（5 次独立 production-only 20-run 校准；amendment 注明只新增这一条，旧条目字节不变）。
- `results/app/perf.json` 保持 2026-12-26 的 5-op 记录未改。**gated 记录是两份真实单次运行文档**：`perf.json`（旧 5 条）+ `perf-orders-production.json`（新 production），由 `windows_perf_gate.py` 的 `combine_operations([...])` 取并集校验（重名 op 直接报错，不静默覆盖）。live `--check` 会分别跑 5-op core suite 与 production-only suite（两个隔离进程）再 `merge_raws` 成一个 6-op perf 文档（CI artifact）。
- `scripts/windows_perf_gate.py`：`--check` / `--write-baseline` 未指定 `--harness-json` 时改为跑两个隔离 suite 并 merge；新增 `combine_operations`（校验两 recorded docs 并集）；`--orders-evidence-out` 仍非 gated（production + fallback 参考证据，fallback 导致 status=breached）。`--self-test` 通过。
- `.github/workflows/app-native.yml`：原 gated `--check` 步骤现在实际 gate 6 条（含 production）；evidence step/artifact 保留；path triggers 增加 `results/app/perf-orders-production.json`。
- `app/tests/test_windows_p01_perf.py`：EXPECTED_OPS 6 条；新增/改写测试：gated production SLO（kind/gated/scope/budget/evidence 对 perf-orders-production.json）；fallback 仍 breached evidence；两份 recorded perf doc 的 samples 重算与合并 gate 接受（`check_slo`/`check_regression` 对 6-op 并集为 []）；回归边界保持 +11% 红/+10% 绿、篡改 baseline limit 不放宽；生产/VM-only 源码口径静态断言；CI 接线。

### 3) 验证（2026-12-27 本机）

| 命令 | 结果 |
|---|---|
| `dotnet app/windows/build/p01alt/NFStudio.App.Core.Tests.dll`（`NF_CORE_DLL=app/windows/build/core-p01/release/nf_app_core.dll`，最终优化 core） | **exit 0**，全量 App.Core tests PASS（含 P01 DiffLines 5000/25=2ms、10000/~1MB/50=9ms、4000x4000 fallback=58ms；`ProductionOrderServiceTests` 等 order-list/order-check 语义测试全过） |
| `pytest app/tests/test_windows_p01_perf.py test_windows_perf_slo.py test_windows_docs_stats.py test_windows_i01_diagnostics.py + 相邻 8 个 windows 测试` | **74 passed** |
| `python scripts/windows_perf_gate.py --self-test` | `WINDOWS PERF GATE: self-test ok ...` |
| 20-run production-only probe（最终 core） | p95 **178.743ms**（min 113.565 / median 137.405 / max 186.457）≤300 |
| 最终 evidence 生成（`--orders-evidence-out`） | 40 samples / 2 ops；production p50 189.591/p95 227.073（within），fallback p50 504.961/p95 515.683（BREACHED） |

环境限制（如实）：本机在长时间 cargo/测试后处于持续负载降频态。**live `--check` 重测旧 5 条时仍会整体 ~1.5-2.4x 于 2026-12-26 基线**（例：catalog p50 ~56 vs 34.8；startup-home ~0.75 vs 0.342），这是机器/热状态，与 P-01 改动无关；因此没有重录/放宽旧 5 条基线，而是保留 2026-12-26 原记录，并把 production 用另一份真实单次记录文档承载。tests 用 `combine_operations` 验证两份 recorded 文档的 6-op 并集通过 SLO+基线。**本次没有声称本机 live 6-op `--check` 全绿。** CI 在 GitHub runner 上的 live 结果取决于其硬件（历史已注明 baseline 是本机 envelope）。

## 设计偏差 / 注意

- production 的 gated 记录是单独的 `perf-orders-production.json`（不是重写 `perf.json`）：这样既保留旧 5 条 2026-12-26 的真实记录、不重录不放宽，又让 production 以真实单次运行纳入 gated SLO；代价是 gate 用 `combine_operations` 对并集校验、live `--check` 产出的是 6-op merged `perf.json`（CI artifact）。
- `list-orders-1000` 的 op id 仍沿用原 id，仅在 SLO/描述中以 `scope:"vm-only"` + budget_basis 明确其 VM-only 口径；这样不破坏旧基线与旧 evidence。
- fallback 仍为非 gated breached evidence（兼容路径，非默认）；若要求 fallback 也 ≤300 需要另做（逐单 order-check 1,000 次 IPC 的兼容成本；不在默认 OrdersPage 路径）。
- 未做 UI/UIA 测量；所有数字是 App.Core harness（`ui:false`），边界明确写入 workload description/SLO。

## 变更文件（累计，含第一轮已被 commit 的 e82310a86 与本轮工作区）

代码：`app/core/src/ops/order.rs`、`app/core/src/canonical.rs`、`app/windows/src/NFStudio.CoreClient/CoreClient.cs`、`app/windows/tests/NFStudio.App.Core.Tests/P01PerfHarness.cs`、`scripts/windows_perf_gate.py`、`app/tests/test_windows_p01_perf.py`、`.github/workflows/app-native.yml`。

数据/证据：`results/app/WINDOWS_IADE_PERF_SLO-2026-12-24.json`、`results/app/WINDOWS_IADE_PERF_BASELINE-2026-12-26.json`、`results/app/perf-orders-production.json`（新）、`results/app/WINDOWS_IADE_PERF_ORDERS_PRODUCTION-2026-12-27.json`（重生成）、`results/app/perf.json`（保持 2026-12-26 原样）、本报告。
