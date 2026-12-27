# SUBAGENT TRANSACTION-BOUNDARY REPORT

- Timeline：`tree=tree-1f64f5597aee964a` / `task=transaction-boundary` / 父 `lead`
- 起点 HEAD：`52382eb2f10946bf3767a32895e6640c653f12be`
- 未 commit；未改 `app/results/GATES.json` / `SELF_AUDIT.json` / `conftest.py`；未覆盖并行 agent 的 i18n/perf/并发改动。

## 做了什么（实际代码）

| 文件 | 改动 |
|---|---|
| `app/cli/nf_app/commands/order_cmd.py` | ① `_locked` 改用既有 `file_lock.FileLock`（`nf-file-lock/1`，owner token + `pid/host/lease`；活持有者 NF-ORD-008；死 PID 即时回收；release 只删自己的 `lock_id`；兼容旧 `{pid,at}` 锁按 pid 判活）；② 新增 `--if-match-digest` 内容 CAS（对比 `order-check.canonical_digest`，不符 NF-ORD-004 零写，适用 edit/release/revise/close/archive/run/resume/recover-runs/params set）；③ `_mutate(..., prepare=...)` 允许锁内基于最新 doc 生成补丁；④ `cmd_run` 新建 `runs/<oid>/.attempts/<run>.json`（`nf-order-run-attempt/1`）状态机 `prepared → ready → recorded`，`AppError → failed`；⑤ `cmd_recover_runs` 只自动补登记 ready/recorded 且 run.json/order_ref/revision/journal 校验通过的 run；prepared/failed/坏 journal 进 `uncertain[]` 零写；移除按 `run_id` 去重，改以 `run_dir` 为 attempt 身份（修同计划重跑无法恢复）；新增 `--if-match-revision`/`--if-match-digest` 支持；登记消息指向 `order recover-runs`。 |
| `app/cli/nf_app/commands/param_cmd.py` | 修真实 lost update：`cmd_params_set` 原来在订单锁外读 `parameters` 拼完整补丁（revision 不随 edit 递增 → 并发写互相覆盖）；现通过 `_mutate(prepare=...)` 在锁内基于最新 doc 读/校验/拼补丁，并透传 `--if-match-digest`。 |
| `app/cli/nf_app/cli.py` | 9 个 order 写/恢复 leaf 增加 `--if-match-digest`（其中 `recover-runs` 同时新增 `--if-match-revision`）。 |
| `app/windows/src/NFStudio.App.Core/WorkbenchSessionStore.cs` | 跨窗/跨进程共享 Home 的 `workbench-session.json` 乐观并发：实例记住 `_baseline`（构造/Load/成功 Save 更新）；Save 在旁路 `workbench-session.json.lock`（`FileShare.None`，2s 超时）内比较当前原文与 baseline；不等 → 返回 false + 零写 + 追加 `nf-workbench-session-conflict/1` 到 `<root>/logs/workbench-session-conflicts.ndjson`（`stale-writer`/`lock-busy`）。`Save` 返回类型 `void→bool`（语句调用源兼容）。 |
| `app/tests/test_order_transaction_boundary.py`（新，7 tests） | 真实 Rust core + 真实 nf_app CLI（含真子进程 `os._exit`）覆盖锁/崩溃/幂等/并发 CAS/锁内 prepare。 |
| `app/windows/tests/NFStudio.App.Core.Tests/TransactionBoundaryTests.cs`（新） | 两个 `WorkbenchSessionStore` 实例共享 Home：后写者 stale 冲突零覆盖、冲突记录、Load 后可写、guard busy fail-closed、坏文件/回滚栈上限旧语义保留。已在 `Program.cs` 注册（`HumanConfirmationServiceTests` 之后、`if (failures.Count > 0)` 之前）。 |
| `results/app/WINDOWS_IADE_AUDIT-2026-12-21/ADR-0007-order-transaction-boundary.md`（新） | 明确设计文档：锁所有权、revision vs 内容 digest CAS 的分工、run attempt 状态机与恢复规则、跨窗 workbench-session 约定、不变量→测试映射、残余清单。 |

### 行为要点（给复审）

- **崩溃窗口**：`assemble-run` 成功后先把 `render`/产物写完，再写 journal `state=ready`，才调用 `order-record-run` 并写 order；任何 ready 之后注册前崩溃 → `recover-runs` 恰好补登记一次。执行中硬崩是 `prepared`，核心报错是 `failed`；两者都进 `uncertain`，**绝不自动入单**。
- **为何移除 known_ids**：`run_id = plan_digest[..16]`，同一 plan 重跑 `cmd_run` 合法产生两个不同 `run_dir` 的 ref；旧 `recover-runs` 因 `run_id` 已在 order.runs 而跳过第二个 → 崩溃后永远补不回。现在 attempt 身份 = `run_dir`。
- **为何加 digest CAS**：`order edit`/`params set` 不递增 `revision`，所以两写者都带 `--if-match-revision 1` 都能提交；`--if-match-digest` 才防同 revision 内容覆盖。revision 仍保留为生命周期版本。
- **attempt journal 位置**：`runs/<order_id>/.attempts/<run_dir 名>.json`，不在 run_dir 内，避免破坏 `rebuild-verify` 的 run_dir manifest/digest。
- **工作上下文**：`WorkbenchSessionStore` 仍保留原有 `workbench-session.json` 的 schema/字段/回滚栈上限与坏文件回退；新增冲突只拒绝覆盖并记日志。

## 验证（均为本轮最终状态实测）

| 命令 | 结果 |
|---|---|
| `python -m pytest app/tests/test_order_transaction_boundary.py -q -x --durations=10` | **7 passed in 35.50s**（live/dead lock、ready 崩溃恢复恰好一次、failed 不自动登记、同 plan 重跑恢复、并发 param set 不丢更新、stale digest 零写、并发同 digest 唯一写者） |
| `python -m pytest app/tests/test_param_cli.py app/tests/test_order_cli.py app/tests/test_order_dry_run.py -q --durations=5` | **36 passed in 166.96s** |
| `python -m pytest app/tests/test_v7_01_e2e.py -q` | **14 passed in 15.44s** |
| `python -m pytest app/tests/test_v7_03_e2e.py app/tests/test_v7_07_e2e.py -q` | **28 passed in 24.92s** |
| `dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Debug --nologo -v q` | **成功，0 warning / 0 error** |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Debug --no-build` | **exit 0**；末尾 `PASS: layout clamp/roundtrip + ... + session store + ...`（含新增 `TransactionBoundaryTests`，以及 test-depth 新增的 6 套真实 Core 测试） |
| 相关 Windows gates：`test_windows_workbench_typed_view.py` `test_windows_orders_typed_view.py` `test_windows_order_detail_typed_view.py` `test_windows_a03_order_detail_migration.py` `test_windows_quality_ratchet.py` `test_windows_csharp_coverage.py` `test_windows_docs_stats.py` `test_windows_internal_quality_ratchet.py` | **56 passed in 13.75s** |
| `python scripts/windows_internal_quality_ratchet.py --check` | **ok (20 metrics <= baseline)**（初次 `Thread.Sleep`/`!` 计数回退已改为 `SpinWait.SpinUntil`/`??` 后重跑转绿） |
| `python -m ruff check app/cli/nf_app/commands/order_cmd.py app/cli/nf_app/commands/param_cmd.py app/tests/test_order_transaction_boundary.py` | **All checks passed!** |

并行协作说明：`test_windows_workbench_typed_view.py` 曾因 error-concurrency 同时段把 `ModuleRunJson` 从 page 下沉到 `WorkbenchJsonBoundary` 失败，peer 已修（补 combined haystack）；不是本任务改动导致，现 56 相关 gate 全通过。未运行全量 verify.sh/GATES/SELF_AUDIT（任务明确要求不 commit、不改它们）。

## 未实现 / 残余（按优先级）

1. **C# `ProductionOrderService.SetParams` 未接入本事务约定**：仍不拿 `<id>.lock`、不向 core 传 `expected_revision`/`expected_digest`，只靠 `AtomicFile.WriteAllTextIfUnchanged` 的文件文本 CAS；「比较→tmp+rename」之间仍有窄 TOCTOU，且与 Python 写者未互斥。`IOrdersService.SaveOrderParams` / `OrderParamSaveRequest` / 详情 VM 不携带读时版本。若要闭环，需把读时 `canonical_digest` 或 revision 随 UI 请求传入并统一用 `orders/<id>.lock`。
2. **WorkbenchSession 冲突没有 UI 提示**：`Save` 已返回 false 且不覆盖、已写冲突日志；`WorkbenchPage.SaveSession` 的现有 `catch{}` 仍忽略返回值，未加「另一窗口已修改，重新载入」对话框。
3. **未做通用幂等请求 ID/回执表**：按任务「revision/CAS 冲突**或**幂等请求 ID」选了内容 CAS 路线；幂等靠 `--if-match-digest` + `run_dir` + attempt journal。没有 `request_id → 原回执` 表。
4. **其它写入口未全面迁移**：`mapping_cmd` / `recipe_card_cmd` 等直接 `_locked` 的独立写路径未逐个加 `--if-match-digest`；本轮集中覆盖 `order edit/params set/release/revise/close/archive/run/resume/recover-runs`。C# MappingPage 归档与 RecipeCard 写文件仍各自 CAS/原子写，不在此锁协议内。
5. **`order edit` 字段级顺序覆盖属正常**：两个写者若先后凭最新 digest 提交，同名字段后写覆盖前写是正常最新版本语义；并发凭同一旧 digest 后写必被 NF-ORD-004 拒绝。未做三路合并。
6. **`prepared` 硬崩不自动恢复**：按设计只进 `uncertain`（执行可能一半）；需要人工看 run 目录/产物决定重跑或修复，没有自动重放。
7. **Python `FileLock` 未比较进程启动时间**：按 host+pid 存活 + lease 过期回收；`lease=24h`，PID 复用理论风险未改 `file_lock.py` 消除（C# 的 HomePaths 已有 start-time 对照）。
8. **未 commit / 未动 GATES/SELF_AUDIT/conftest**（按要求）；也未写全量 `verify.sh` 结果，不声称全仓门全绿。
