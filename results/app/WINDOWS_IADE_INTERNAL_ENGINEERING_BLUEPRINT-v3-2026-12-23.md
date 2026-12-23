# Windows IADE · 内部工程卓越蓝图 v3（2026-12-23）

> v2 是施工图；**v3 是把「标准」变成可复跑的门 + 工单**。
> 本轮新增（不是文档）：`scripts/windows_internal_quality_ratchet.py`、`results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json`、`app/tests/test_windows_internal_quality_ratchet.py`，并接进 CI 的 Windows 静态门。20 个结构度量 + pytest 25 passed。
> 基线：HEAD `2fb58146c`；前一天的数字见 v1/v2。

## 0. 本轮落地：把 v2 的数字变成棘轮

### 0.1 命令

- 写/更新基线：`python scripts/windows_internal_quality_ratchet.py --write`
- 闸：`python scripts/windows_internal_quality_ratchet.py --check` → 20 metrics <= baseline
- pytest 包装：`python -m pytest app/tests/test_windows_internal_quality_ratchet.py -q`

### 0.2 当前基线（2026-12-23 实测，ratchet 起点）

| 度量 | 当前 | 优秀线 |
|---|---:|---:|
| async_void | 44 | 0 |
| null_forgiving (!.) | 356 | 0 |
| cancellation_token | 7 | 覆盖所有长操作 |
| task_run | 9 | 只用于真 blocking |
| get_awaiter_result | 5 | 0 |
| thread_sleep | 2 | 0（UI） |
| empty_catch | 6 | 0 |
| json_object | 2,298 | 0（UI 层） |
| json_node | 192 | 0（UI 层） |
| get_value_generic | 276 | 0（UI 层） |
| ensure_calls | 104 | 0 |
| new_core_error | 97 | 统一 Failure |
| todo_markers | 0 | 0 |
| max_member_block_lines | 143（第6轮 A-01 后） | ≤60 |
| member_blocks_ge_60 | 26 | 0 |
| member_blocks_ge_100 | 3 | 0 |
| pages | 82 | (信息) |
| main_window_buttons | 77 | (UX 篇的 8 入口) |
| page_x_uid | 0 | =全部主界面 |
| page_buttons | 685 | (信息) |

（v2 的 json_object 写作 2,305，是手工正则计入词边界/注释的差异；以脚本为准：2,298。）

### 0.3 为什么这是「深化」而不是多写一篇

- **数字有了一条命令**：谁改坏哪个度量，`--check` 立刻红。不再靠人记 165/44/356。
- **棘轮原则**：只有 `--write` 重新记基线，且必须是在「真的变好」后（审阅 diff 中的数字只降不升）。
- **反例**：想通过时不能把基线调大——CI diff 会看出来；所以建议下一步给 `--write` 增加「> baseline 必须 --force 并说明」的防呆（ticket G-02）。
- **可审计**：`head` 写入 baseline，之后可对比。

## 1. 工单制：每一张可验收（按优先级）

### P0（先让「真假」分开）

**G-01 · 拿全 86 F 清单并清零**
- 动作：重跑 `pytest app/tests -q`（上次 3h19m 到 89% 被环境重置杀）；按 file 分桶；修/标 skip（带 tracking id）。
- 验收：退出码 0；0 unexpected failure；`pytest-full.log` 归档。
- 风险：再被杀；用分段（如 `--ignore=慢组`）先跑快组，慢组单独。

**G-02 · 让 ratchet 不能调松 + 反例自测**
- 给 `--write` 加 `--force`；`--check` 以外增加 `--self-test`：注入虚拟违规必须报 1。
- 验收：故意新增 async void 的测试分支 → gate 红；`windows_internal_quality_ratchet.py --check` 返回非 0。

**G-03 · pytest 时间治理**
- 目标 `<10min`：`pytest-xdist -n auto` 或按目录分组；把慢测试标记 `@pytest.mark.slow`；默认 CI 只跑必需组。
- 验收：`time python -m pytest app/tests -q` 输出 <600s；`--collect-only` 仍 8,734（不能删测试换绿）。

**G-04 · C# coverage 数 + 阈值**
- 入口：coverlet / `dotnet test --collect:"XPlat Code Coverage"`；先量，再定阈值（60→80）。
- 验收：`coverage.cobertura.xml` 进 CI artifact；`coverage.yml` 有 dotnet job；gap 只在上升时放行。

**G-05 · NuGet 依赖治理**
- Dependabot `package-ecosystem: nuget`；`packages.lock.json`；`dotnet list package --vulnerable --include-transitive` 0；SBOM。
- 验收：CI 有对应 job；PR 自动。

**G-06 · gate 证据对齐 HEAD**
- 现在 `GATES.json.head=5ab6cba`（12-06）而 HEAD 是 2fb5814；`gates` 只剩 QA8；`open_items` 3 条。
- 验收：`run_gates` 写 head；CI 检查 `head == git rev-parse HEAD`；GATES 与 self_audit 同源。

**G-07 · 文档数字生成器 + README 修正**
- `scripts/windows_docs_stats.py` 从代码产生页数/导航/按钮/测试数；`--check`；README「33 页」→82；旧 WorkbenchSmoke 名清理。

**G-08 · DEBT_LEDGER → 结构化风险台账**
- `risk.json` schema：`id, severity, found_at, commit, status(fixed/accepted/open), owner, evidence, deadline, accept_reason`；所有已修 SR/Q 标 fixed + 测试路径。
- 验收：`status=open` 全部有 owner；`fixed` 无 evidence = gate 红。

### P1（让底层变干净）

**A-01 · ServiceGraph 的原子发布**
- 在 `AppServices.EnsureCore`：拆 `CoreBootstrapper.TryLoad`、`ServiceCatalog.Build`、`ServiceCatalogRegistry.Publish`（`Volatile.Write` 一个不可变 `ServiceCatalog` 引用）。
- 验收：并发测试（读线程只看到全 null→完整两种）；`EnsureCore` <30 行；缩进统一 4 空格。
- 相关：当前“一次性发布”逐条写 static 属性 → **不是原子**（v2 已发现）。

**A-02 · JsonObject 退场**
- 新增 `NFStudio.App.Core/Domain/Orders/`：`OrderId`、`OrderState` enum、`OrderView` record、`OrderParser.Parse(JsonObject) -> Result<OrderView>`、`OrderTransitions`。
- UI 层 `JsonObject` 从 2,298 走 0（按模块迁徙，先 Orders/OrderDetail）。
- 验收：RA-01 后 `app/windows/src/NFStudio.App/**` 不再 using System.Text.Json；`GetValue<` 在 UI 0；新增属性测试。

**A-03 · ViewModel 层（Orders 先行）**
- `OrderListViewModel` / `OrderDetailViewModel`；`OrderDetailView` record（state/title/steps/evidence/nextAction）；`IOrdersService` interface；`FakeOrdersService` 测试替身。
- 验收：页面 code-behind ≤150 行；ViewModel 无 XAML 类型可单测（Loading/Loaded/Error/Confirm 4 态）。

**A-04 · 拆 EnsureCore / OnAdeApply / Display 三块**
- 详 v2 B3：`CoreBootstrapper`、`AdePathPolicy`、`AdeArtifactApplier`、`AdeApplyCoordinator.TryApply -> Outcome`、`FormPreviewRenderer.Render -> PreviewViewModel`。
- 验收：三个块分别 <30/<25/<=20 行；每个 ≥4 条单测；`--check` 的 max_member_block_lines 165→下一档（如 143→…）。

**A-05 · async void 归零 + Every long op gets CancellationToken**
- 用 `SafeAsync(Func<Task>)` 统一事件边界；每页 `CancellationTokenSource` 在 `OnNavigatedFrom` cancel；`LoadCatalogAsync/LoadDraftsAsync` 加 token。
- 验收：`async_void=0`（或批准白名单仅限 WinUI 事件签名）；`--check` 数字下降并刷新基线。
- 反例：离开页面后后台回调不再触碰已卸载 UI。

**A-06 · 进程生命周期**
- `ProcessRunner.RunAsync(psi, ct, timeout)` + `ProcessRegistry`；关窗 `Kill(entireProcessTree:true)`；超时/取消皆杀。
- 验收：修掉 3h 孤儿复現；`ProcessRunnerTests`：超时被杀/取消被杀/退出清理。
- 应用：`ComboWorkbenchService`、`DomainPackWizardService` 的 4 个 `GetAwaiter().GetResult()` 同时换掉。

**A-07 · 消 `!` 356**
- 从 `ServiceGraph` 非空化 interface 开始；或每取用一个 `TryGet…`；只许新代码 0。
- 验收：`null_forgiving=0`；nullable 警告仍 0。

**A-08 · 空 catch 清到 0 + 失败分类**
- `catch(Exception)` 200+ 处加边界；`CoreError` 加 `Kind`/`Retryable`；页面按 Kind 决定下一步。
- 验收：`empty_catch=0`；`FailureKind` 有 enum 单测。

### P1/P2（产品内部品质）

**T-01 · 每页行为断言**：49 V6 + 33 旧页，每页 ≥1 happy + ≥1 error 路径；feature ledger 8 列。
**T-02 · E2E journey 3 条**（v2 D2）：建单→交付 / 倒推→预检→修 / 导入 IADE→验签→回滚。
**P-01 · Perf harness + SLO**：`perf.json`、startup_bench 进 CI、`DiffLines` 换算法、`.Orders 1000 行` 虚拟化。
**I-01 · Diagnostics 结构化**：JSONL event/runId/duration；`诊断包` 导出 + 脱敏测试。
**I-02 · i18n/a11y 门**：x:Uid 100% 主界面、硬编码 CJK lint、WCAG AA 对照。
**R-01 · 风险台账、ADR、季度反例红队**。

## 2. 每张工单的 Definition of Done（统一模板）

1. 有一条先红后绿的测试（修 bug 前 fail）或反例 gate。
2. 实现最小化；公共 API 有 XML doc。
3. 数字已下降；`windows_internal_quality_ratchet.py --write` 更新并审 diff；不允许涨。
4. `DEBT_LEDGER/risk.json` 行 + `REMEDIATION` 记录（含 commit）。
5. 没有新增 `!`/`async void`/空 catch/`JsonObject` 跨层；若必须 defer，写 `// approved: ticket`。
6. 跑：msbuild 0 warning；`pytest` 静态门；必要 smoke。

## 3. 门禁的「度量定义」（防口径漂移）

- **member block**：对 `.cs` 文本做字符串/注释遮罩后，从 depth1→2 到返回 depth1 的行跨度。生成代码（`CoreOps.g.cs` 等）不豁免除非列白名单。
- **smell 计数**：正则；`null_forgiving = '!.'`（不是所有 !）。`--check` 对每个数字只许降（cancellation_token 只许升）。
- **pytest 时间**：从 `python -m pytest app/tests -q` 起止墙钟；含收尾；在无并发负载机器。
- **coverage**：行/branch；新代码/全仓分开统计。
- **performance**：cold = 新进程首帧；warm = 同进程再进；p50/p95 取 ≥20 次。
- 反例：每个脚本 Gate 必须有 `--self-test`，无自测不算门。

## 4. 90 天怎么落地（每 2 周 check-in 一次）

| 时段 | 目标 | 可复跑判据 |
|---|---|---|
| D0–D3 | 拿 86F 清单；xdist；GATES head；doc numbers；baseline check 进 CI | 全量 <30min；`--check` 绿 |
| W1–W2 | C# coverage；NuGet audit；A-01 原子发布；A-06 cancel；A-05 中一部分 | coverage 数首次有；async_void 44→≤20 |
| W3–W6 | A-02/A-03 Orders typed + VM；A-04 拆三块；i18n 主界面 | JsonObject UI 0（Orders）；最大块 ≤60；页面 ≤150 |
| W6–W10 | perf harness/SLO；T-01/T-02；诊断；WCAG | p95 有数；每页 ≥1 行为断言 |
| W10–D90 | SR 全关 fixed/accepted；risk.json；季度反例红队 | 退出标准（v2 O）全绿 |

## 5. 风险与反制

- **造假绿**：只跑简单子集/删测试/调大阈值 → `--collect-only` 数 + 反例自测 + baseline 只降。
- **大爆炸重构**：typed model/ViewModel 一次全改 → 按模块（先 Orders）独立 PR。
- **门看数字不看语义**：复杂度低但错 → 行为断言 + 领域测试；mutation optional.
- **文档通胀**：每篇文档都要有「对应 ticket 或 gate」；无对应→不写。
- **时间假象**：所有数字带 generated_at + head；3 天后再测要说明 drift。

## 6. 本轮做了什么（证据）

- 新增 `scripts/windows_internal_quality_ratchet.py`（stdout 写 JSON；--write/--check）。
- 新增 `results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json`（20 度量 + targets + head=2fb58146c）。
- 新增 `app/tests/test_windows_internal_quality_ratchet.py`；把该 test 加进 `.github/workflows/app-native.yml` 的 pytest 步。
- 复跑：`--check` → ok (20 metrics <= baseline)；六大 Windows 静态门 → **25 passed**。
- 没有改业务代码；没有把基线放松。

## 7. 局限

- 度量脚本是启发式（regex/brace 遮罩）；要马上补 Roslyn 版本比较（不是替代）。
- 尚未把 86 F 清零；未跑 coverage；本基线只是「不更坏」不是「好」。
- 本 v3 增加的可执行门比前几版少「空话」；但真正的大头（typed model/ViewModel/cancel）仍是待办，不是已做。

## 8. 第 2 轮执行记录（2026-12-23）

- **G-02 部分完成**：`windows_internal_quality_ratchet.py --self-test`：async_void/null_forgiving 增加会被抓、cancellation_token 减少会被抓、下降允许。pytest 包装里同时跑 --check 与 --self-test。
- **G-07 第一步完成**：app/windows/README.md 33 页→82 页；旧 WorkbenchSmoke 命令→NFStudio.UiSmoke 命令；补静态门命令含内部质量棘轮。新增 `app/tests/test_windows_doc_numbers.py` 验证 README 页数==baseline.ui.pages 且无旧名。
- 两个新 test 都接进 .github/workflows/app-native.yml 的 pytest 步；静态门复跑 **27 passed**。
- 剩余：G-01 86F、G-03 pytest 时长、G-04 coverage、G-05 NuGet、G-06 GATES head、G-08 risk.json；A 系列全部未动。

## 9. 第 3 轮执行记录（G-01 第一段）

- 清掉 lastfailed 里可复现的一批：app ops fixture、capability-index/consistency-matrix、Rust core rebuild（offline, cwd=app/core）、context-action-bar bindings digest、test_nf_forward 陈旧 count(4→6 真实能力)。
- 新发现：cargo build 113 warnings；cargo 必须 cwd=app/core 才能用 .cargo config（README 命令从根跑会 attempt crates.io 失败）。
- 尚未：全量 pytest 重跑、86F 剩余清单。

## 10. 第 6 轮执行记录（A-01 原子发布）

- ServiceCatalog + Volatile.Read/Write 原子 publish；AppServices 63 静态属性只读转发；EnsureCore → BuildServiceCatalog；Publish 在 error/success 分支都调用。
- ratchet: max_member_block_lines 165→143（baseline 已更新）；静态门 28 passed。
- 新静态门 test_servicegraph_atomic_catalog_publish。
