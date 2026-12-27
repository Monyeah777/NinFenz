# ADR-0007 · 生产单事务边界：锁所有权、内容 CAS 与 run 登记恢复

- 日期：2026-12-27
- 范围：`app/cli/nf_app/commands/order_cmd.py`、`param_cmd.py`、`cli.py`；`app/windows/src/NFStudio.App.Core/WorkbenchSessionStore.cs`
- 任务：transaction-boundary（tree `tree-1f64f5597aee964a`）
- 状态：已落地（有明确残余，见末节）

## 背景

生产单的写入分属多个进程和窗口：CLI / MCP / Studio × 多窗口 × 多 service 实例共享同一数据根。
r1 的锁只是「O_EXCL 建文件 → 持有期间独占 → finally 删除」：

1. 进程硬崩（被杀/断电）留下 `.lock` 后，后续所有写者（包括 `recover-runs`）永久 NF-ORD-008，只能人工删锁；
2. `revision` 只在 `revise` 时递增，`edit` / `params set` 不递增——`--if-match-revision` 无法识别同 revision 的内容改动；
3. `params set` 在锁**外**读旧 parameters 拼完整补丁，再进锁写，两个写者会静默丢更新；
4. 执行成功到登记 `order.runs` 之间崩溃后的恢复只靠扫 `run.json`：分不清「执行完整成功」与「执行中途失败留下的检查点」；
5. `recover-runs` 用 `run_id` 去重，而 `run_id = plan_digest[..16]`，同一计划重跑会重复——第二个 run 崩溃后永远补不回来；
6. `workbench-session.json` 是两个窗口共享的同一文件，`WorkbenchSessionStore.Save` 无条件覆盖，后写者静默吞掉前一个窗口的回滚栈/选中文档。

## 决策

### 1. 单写入口与锁所有权（order）

- 所有 order 写路径在 `order_cmd._locked(orders_dir, order_id)` 下：读 → 校验 → 核心 op → 原子替换。
- 锁实现复用 `app/cli/nf_app/file_lock.py` 的 `FileLock`（`nf-file-lock/1`）：
  - 路径不变：`<root>/orders/<po_id>.lock`；正文含 `lock_id`（owner token）/`pid`/`host`/`acquired_at`/`expires_at`；
  - 活持有者：`timeout=0` 立即 **NF-ORD-008**，零写；消息保持既有「正被另一个写入者锁住」；
  - 硬崩死锁：同机 `pid` 不存活 → 立即回收；`lease=24h` 让长 run 不会被活着的别人抢锁；
  - 释放只删 `lock_id` 属于自己的锁（不会误删回收后新持有者的锁）；guard 文件瞬时且随上下文清理；
  - 旧版 `{pid, at}` 锁内容先按 `pid` 判活：活 → NF-ORD-008；死 → 回收（防止升级混跑时长 run 被当损坏锁抢走）；
  - 无法解析且新鲜的锁仍 fail-closed（既有 `test_lock_conflict_reports_nf_ord_008` 行为不变）。
- 约定：**任何** order 变更都必须经过 `_locked`；不得在锁外读-算-写。

### 2. revision 与内容 CAS 的分工

- `revision` 是**生命周期版本**（`revise` 时 +1），`order edit`/`params set` 不变；所以 `--if-match-revision` 只防「旧生命周期快照」，不防同 revision 的内容竞争。
- 新增 `--if-match-digest <order-check.canonical_digest>`：内容 CAS，锁内用刚加载的 `order-check` 结果比较；不符 → **NF-ORD-004**，零写，`fix` 要求重新 `order show` 后重做修改。
  - 适用命令：`order edit` / `params set` / `release` / `revise` / `close` / `archive` / `run` / `resume` / `recover-runs`。
  - `_mutate` 统一在锁内做 digest 校验并在调用核心前移除该字段；`order edit` 的外部补丁也须在锁内重读最新 doc。
- 锁内读-改-写：`_mutate(..., prepare=callable)` 在锁内拿到最新 doc 后生成 `extra`。`param_cmd.cmd_params_set` 已改为 `prepare` 中读 parameters / 校验 schema / 拼 patch（修掉原锁外读导致 lost update）。
- 并发约定：内容 CAS 冲突绝不合并、绝不 last-write-wins；调用方重读后重试。
- 本轮**没有**引入通用请求 ID / 幂等回执表；幂等性由 `--if-match-digest` + run attempt journal + `run_dir` 身份提供（见残余）。

### 3. run attempt journal 与崩溃窗口

位置：`<root>/runs/<order_id>/.attempts/<run_dir 名>.json`（**不放在 run_dir 内**，避免影响 rebuild 清单/digest；也不影响 `order list`）。

文档：`schema = nf-order-run-attempt/1`，含 `order_id` / `revision` / `run_dir`（root 相对 POSIX）/`state` / `started_at` / `updated_at` / `actor`；`ready` 后追加 `run_id` / `plan_digest` / `lock_digest`（及可选 input_lock_digest）；`failed` 带 `error{code,message,fix}`。

状态机：

```
执行前            ── 写 journal state=prepared（在 run_dir 建出后、任何 assemble-run 之前）
assemble-run 成功  ── 校验 lock/input_lock 一致 + rendered 产物写盘完成
                    ── 写 journal state=ready      ← 唯一允许自动补登记的提交凭据
order-record-run  ── 核心校验（released / run_dir 未登记 / revision 一致）
写 orders/<id>.json ── 原子替换（提交点）
                    ── 写 journal state=recorded（best effort）
任何 AppError       ── 写 journal state=failed（best effort）
```

规则：

- `ready` / `recorded`：允许 `recover-runs` 自动补登记；前提是 `run.json` 存在、`order_ref.order_id` 匹配、`order_ref.revision == 当前 revision`、`run_dir` 与 journal 一致、有 `run_id`、旧 run 状态在允许集合（completed/stopped/awaiting_gate）。
- `prepared`（执行中被打断，或 success 后、ready 前被打断）或 `failed`（核心报错/检查点残留）或 journal 损坏 → 进结果 `uncertain[]`，**order 零写**，留待人工核对（看 run.json/产物决定重跑或修复）。
- 没有 journal 的旧 run 目录沿用旧语义（兼容历史数据与 v7 夹具）：按 run.json 的 order_ref 补登；`status` 非上述允许集合 → uncertain。
- **身份 = `run_dir`**。`run_id` 由 plan_digest 派生，同一 plan 多次执行 run_id 相同而 run_dir 不同；旧 `known_ids` 去重会永久漏补重跑，已移除。现有 cmd_run 也允许同 run_id 的多个 run_dir。
- 幂等：已登记 run_dir 跳过；`order.runs` 只在全部候选算完后写一次；写失败则 journal 仍为 ready，下次重试重新计算并补登记一次；重复 `recover-runs` 零副作用。
- `order recover-runs` 新增 `--if-match-revision`（以及统一 `--if-match-digest`）。
- 失败旧语义保留：`assemble-run` 抛错时保持 `last_error` / `run_failed` history，不向 `order.runs` 追加引用；现在失败 run 的 attempt journal 为 failed，不会再被 recover 误登记。

### 4. 跨窗共享工作上下文（workbench-session）

- `WorkbenchSessionStore` 每个实例记住「上次读/写时的文件原文」`_baseline`（构造、`Load()`、成功 `Save()` 时更新）。
- `Save(session)` 返回 `bool`：在会话级 guard（`workbench-session.json.lock`，`FileShare.None`，最多等 2s）内重新读盘，与 `_baseline` 不同 → **零写**、返回 false、写一条 `nf-workbench-session-conflict/1` 到 `<root>/logs/workbench-session-conflicts.ndjson`（`reason: stale-writer`/`lock-busy`），当前文件保持先写者内容；`Load()` 后才获得新基线可再写。
- guard 是 OS 文件句柄互斥，崩溃自动释放，不留僵尸锁。
- 这个约定覆盖「两个窗口/两个 service 实例共享 Home 的同一工作上下文」；`WorkbenchPage` 现有 `SaveSession` 仍吞掉返回值（见残余，未做 UI 提示）。

## 不变量（已用真实 Core/应用测试锁住）

| 不变量 | 测试 |
|---|---|
| 活锁持有者 → NF-ORD-008 且零写；硬崩（`os._exit`）留下的锁按 PID 死亡即时回收 | `test_order_transaction_boundary.py::test_live_lock_blocks_and_dead_owner_lock_is_reclaimed` |
| 执行成功+产物写完、登记前崩溃 → `ready` journal，`recover-runs` 恰好补登记一次；重复恢复零副作用；`--if-match-revision` 冲突 NF-ORD-004 零写 | `::test_recover_after_crash_before_record_is_exactly_once` |
| 检查点已落盘但执行报错 → journal failed；`recover-runs` 不登记，进 uncertain | `::test_failed_attempt_is_uncertain_and_never_auto_registered` |
| 同一 plan 重跑 run_id 相同；第二次崩溃后仍能按 run_dir 恢复且不重复 | `::test_same_plan_rerun_crash_recovery_uses_run_dir_identity` |
| 两个进程并发 `params set --set` 重试后两个键都在（锁内 prepare，no lost update） | `::test_two_processes_param_set_does_not_lose_updates` |
| 同 revision 内容已变：旧 canonical_digest 的 edit 被 NF-ORD-004 拒绝零写 | `::test_digest_cas_rejects_stale_editor_zero_write` |
| 两个进程用同一 digest 抢写：恰好一个赢，另一个 NF-ORD-004，赢家内容保留 | `::test_two_processes_same_digest_only_one_writer_wins` |
| 既有锁冲突文本 / crash-before-replace / concurrent revise / recover once / 参数校验 仍通过 | `app/tests/test_order_cli.py`（22 passed）、`test_param_cli.py` + `test_order_dry_run.py`（合计 36 passed） |
| 两个 `WorkbenchSessionStore` 共享 Home：A 先存，B 旧基线保存返回 false、文件字节不变、冲突落日志；B Load 后可保存；旧读再次保存仍冲突；guard busy 也不写 | `app/windows/tests/NFStudio.App.Core.Tests/TransactionBoundaryTests.cs`（经 `Program.cs` 注册，Core 套件 exit 0） |

## 明确未实现 / 残余（诚实清单）

1. **C# `ProductionOrderService.SetParams` 未接入本约定**：不参与 `<id>.lock`、不传 `expected_revision`/`expected_digest`；仍只有 `AtomicFile.WriteAllTextIfUnchanged` 的「读文本 → 比较 → tmp+rename」内容 CAS（检查与替换之间有窄 TOCTOU 窗口，且不防与 Python 写者交错）。`IOrdersService.SaveOrderParams`/`OrderParamSaveRequest`/详情 VM 不携带读时版本。
2. **WorkbenchSession 冲突尚未在 UI 提示**：`WorkbenchPage.SaveSession` 仍忽略 `Save` 的 bool（但已不覆盖且日志记录冲突）；没有窗口级「重新载入/以我的为准」交互。
3. **未做通用幂等请求 ID**：没有 `(request_id → receipt)` 表；幂等靠内容 CAS、run_dir 身份、attempt journal。将同一意图换个调用方式重试不保证复用同一回执。
4. **`order-*` 其它非 CLI 写入口未全面迁移**：`mapping_cmd` / `recipe_card_cmd` 等直接使用 `_locked` 的独立路径未逐个加 `--if-match-digest`；本轮集中改的是 `order edit/params set/release/revise/close/archive/run/resume/recover-runs`。
5. **`order edit` 仍是字段级补丁语义**：两个写者若都凭最新 digest 依次提交，后者的同名字段覆盖前者属正常最新版本操作；并发凭同一旧 digest 时后者必被 NF-ORD-004 拒绝。未做三路合并。
6. **Python `FileLock` 的 PID 复用**：`file_lock.py` 已按 host+pid 存活/lease 过期回收，但不像 C# `HomePaths` 那样比较进程启动时间；`lease=24h` 降低误判面，未改 `file_lock.py`。
7. **`prepared` 状态的硬崩**：按设计不自动登记（可能执行了一半）。目前只能人工看 run 目录；没有自动判定/自动重放的路径。
8. **本轮未 commit、未改 GATES/SELF_AUDIT/conftest**（按任务边界）。
