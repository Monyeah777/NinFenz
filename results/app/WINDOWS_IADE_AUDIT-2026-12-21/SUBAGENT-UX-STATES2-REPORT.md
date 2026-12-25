# SUBAGENT UX STATES2 报告 — UX P0-5 共享 StateView 第二批（ux-states3）

- 时间线：tree=`tree-9feff3696d8fd064`；task=`ux-p0-5`；仓库 `D:\NinFenz`；日期 2026-12-25。
- 本子代理未 commit / reset / stash；未改 baseline / threshold / GATES / SELF_AUDIT / conftest / tests list；按任务明确授权把旧内联列表占位棘轮 28 → 16（只降），未选中节点提示 3 不变。
- 并行说明：同时段有 A-05 等子代理在共享工作区改 `CancellablePage` / PageOps 取消 / 质量 baseline / GATES 草案；本报告只把本任务改动计入，冲突点见「并发与遗留」。

## 做了什么

### 1) 第二批 10 页接入共享 StateView（全部 ActionInvoked 有真实处理函数）

第一批已有的 4 页（OrderDetail / Library / Search / ProjectDetail）未改；`OrdersPage` 既有内联 `EmptyStatePanel`（P0-3）未改。本批新增 **10 页 / 23 个 StateView 实例**，共享 StateView 实例总数 5 → 28，累计 **14/82 页**使用共享 StateView（另 OrdersPage 内联 1 页不计）。

| 页面 | 新接 StateView（x:Name） | 删旧列表占位 | CTA 去向（ActionInvoked） |
|---|---|---:|---|
| RebuildPage | EntriesEmptyState / ErrorState | 1 | 空态「重新验证」→ OnVerify；错误「重试」→ OnVerify |
| InputLockPage | EntriesEmptyState / DiffEmptyState / DiffErrorState / ErrorState | 2 | 空态「去生产单绑定输入」→ `Frame.Navigate(typeof(OrdersPage), ServiceGraph.Current)`；错误分别重试 OnBuild / OnDiff |
| RegressionPage | CasesEmptyState / ErrorState | 1 | 空态「重新运行」→ 清空 ChangedBox 后 OnRun；错误重试 OnRun |
| StalePage | AllFreshState / ReportsEmptyState / ErrorState | 2 | 全 fresh「查看已保存报告」→ OnShowReports；无报告「去检查数据陈旧」→ OnCheck；错误重试 OnCheck |
| ConstraintPage | ViolationsEmptyState / ErrorState | 1 | 无违规「清空后继续检测」→ OnClear；错误重试 OnList |
| ReflowPage | IssuesEmptyState / ErrorState | 1 | 无问题「去确认入库」→ 聚焦 ConfirmApplyCheck；错误重试 OnCheck |
| InductionPage | IssuesEmptyState / ErrorState | 1 | 无问题「去确认保存」→ 聚焦 ConfirmApplyCheck；错误重试 OnCheck |
| StartPage | TemplateEmptyState / SampleEmptyState / ErrorState | 2 | 缺模板/缺样例「用空白开单」→ 聚焦 BlankTitleBox；错误重试 RefreshOptions |
| SlotTasksPage | IssuesEmptyState / ErrorState | 1 | 无问题「去确认入稿」→ 聚焦 ConfirmCheckBox；错误重试 OnValidate |
| DomainPackWizardPage | DraftsState（同一个 StateView 承载 Loading / Empty / Error 三态） | 0（原本无占位） | 空态/错误「刷新草案列表」→ LoadDraftsAsync |

- XAML：每页加 `xmlns:controls="using:NFStudio.App.Controls"`，只在列表/错误区旁插入 `<controls:StateView ... ActionInvoked="..."/>`。**没有新增 Pages 内的 Button / x:Uid / 静态 Text**，不触 page_buttons(685)/page_x_uid(1893)/static text(1939) / CJK XAML 计数。
- 保留所有既有控件 x:Name、事件处理器、x:Uid、AutomationProperties.Name、错误码文案与列表项文本；旧占位只是不再写入列表，改为共享 StateView 的「空/错误」面。
- 新状态文案统一放 Core `NFStudio.App.Core/Domain/Ui/PageStateView.cs` 的 `PageStates` 工厂（37 个第二批工厂：Rebuild*/InputLock*/Regression*/Stale*/Constraint*/Reflow*/Induction*/Start*/SlotTasks*/DomainPack*），页面不写状态文案字面量。
- 每页新增 `XxxPage.States.cs` partial（共 10 个）承载 Show/Hide/Reset 与 ActionInvoked 处理器；既有 Click 处理器仍留在原 `.xaml.cs`（满足 `test_windows_v6_page_behaviors` 的 handler body 口径）。
- 错误态接线口径：服务未就绪 + 核心调用失败（`res.Result` 非对象）走共享 ErrorState；表单校验类错误（缺 id/缺确认/空原因等）仍保留原 `ErrorText`，不把小校验错误放大成整块页面错误态。成功后按路径 Hide/Reset，避免残留。
- 列表空态出现时折叠对应 ListView，StateView.Hide 时恢复 Visible，避免空 ListView 与 StateView 叠着占高度。
- 真正的 Loading：仅 `DomainPackWizardPage` 的已保存草案列表（现有 PageOps/BackgroundWork 异步 `svc.List`，ShowDraftsLoading 在 await 之前 Show；完成 0 条 → Empty，失败 → Error，有数据 → Hide）。其余 9 页经同步 service 调用（无真实异步等待），未假装展示 Loading，避免 UI 线程阻塞下永远看不到的假加载态。

### 2) 旧内联占位棘轮（只降）

- `app/tests/test_windows_ux_design_gates.py`：`LEGACY_LIST_PLACEHOLDER_BUDGET` **28 → 16**（实测剩余 16 条，覆盖掉的 12 条 = 上表 1+2+1+2+1+1+1+2+1）；`LEGACY_NO_SELECTION_HINT_BUDGET` 仍为 **3**（AssemblyView/Iade/Workbench 的 `未选中节点`/`未选择文档`；它们是 `x:Uid` + 静态 Text，受 `PAGE_TEXT_PROP_TOTAL=1939 / cjk_keys=1505` 精确计数保护，不在本批改，留给后续批次）。
- 残留 16 条分布：AiActionsPage 1、CandidatesPage 1、ContextPage 2、DiffPage 2、EnvironmentPage 1、ImpactPage 1、PointPage 2、ProviderPage 2、RecipePage 4。

### 3) tests 更新

- `app/tests/test_windows_ux_states.py`：新增第二批 4 个测试（10 页 StateView 名称集合 + ActionInvoked 处理函数存在 + 旧占位不在；37 个 Core 工厂存在且 Empty 工厂带 ActionLabel + 真实 Loading 顺序；逐页接线 token 与旧占位字面量消失 + 棘轮 16；Core 测试登记）。原首批测试未改，原 `test_first_batch_pages_wire_shared_state_view` 仍通过。
- `app/windows/tests/NFStudio.App.Core.Tests/UxStatesTests.cs`：新增 `Batch2StateCopy(check)` 并由既有已注册的 `OrderDetailDisplayTests.Run` 调用；覆盖 13 个 Empty 状态都有 CTA/读屏名、DomainPackDraftsLoading 无死 CTA、DomainPackDraftsFailed 保留 detail + fix、10 个失败态可行动、10 个服务未就绪态。
- 未新增测试文件（不涨 docs stats 的 app_test_files）；未动 conftest/tests list。

## 文件清单

新增：
- `app/windows/src/NFStudio.App/Pages/{RebuildPage,InputLockPage,RegressionPage,StalePage,ConstraintPage,ReflowPage,InductionPage,StartPage,SlotTasksPage,DomainPackWizardPage}.States.cs`（10 个 partial）
- 本报告 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-UX-STATES2-REPORT.md`
- 日志 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/ux-states3-{msbuild,core-tests,all-windows-static}.log`

修改（本任务归属）：
- Core `app/windows/src/NFStudio.App.Core/Domain/Ui/PageStateView.cs`（只在 PageStates 末尾加第二批工厂，原有一批工厂/插画映射未改）
- 10 个页面的 `.xaml` + `.xaml.cs`
- `app/tests/test_windows_ux_states.py`、`app/tests/test_windows_ux_design_gates.py`
- `app/windows/tests/NFStudio.App.Core.Tests/UxStatesTests.cs`

注：工作区同时含其他 agent 的改动（所有 Page 基类改 `CancellablePage`、PageOps/BackgroundWork 取消层、DomainPackWizard 等异步页改造、质量 baseline/GATES/SELF_AUDIT 草案）。它们不属于本报告交付；本报告验证运行时点见下。

## 验证证据

- **MSBuild Release x64**：`MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` → **exit 0，0 error，0 warning**（`logs/ux-states3-msbuild.log`，最后一次构建含本批全部 10 页 + Core 工厂）。第一次构建撞上并行 agent 的 `CancellablePage` 半程（CS0263 全页基类不一致），待其 XAML root 同步后重跑已绿，非本批代码错误。
- **Core tests**：`dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release`（TEMP/TMP 指向仓库内 `.ptc-tmp`）→ **exit 0 / PASS**，含 `UxStatesTests.Batch2StateCopy`（`logs/ux-states3-core-tests.log`；本套输出只打印一行 PASS，失败时走 stderr + exit 1）。
- **ratchet --check**：`python scripts/windows_internal_quality_ratchet.py --check` → **ok (20 metrics <= baseline)**。说明：并行 A-05 把 `cancellation_token` 基线从 10 更新到 26（修改 `results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json`，非本代理改动；本批没有添加 CancellationToken，最初一次 check 因该并行改动报 REGRESSED 10→26，待并行方更新 baseline 后已绿）。
- **i18n lint**：`python scripts/windows_i18n_lint.py --check` → **ok: true, xaml_untagged 0, cjk_code_literals 2550 <= baseline 2623**（因删旧占位与把字面量归并进 `.States.cs`，实际下降 73）。
- **docs stats**：`python scripts/windows_docs_stats.py --check` → **ok**（82 pages / 685 page_buttons / 1893 page_x_uid / 77 main_window_buttons 不变）。
- **相关静态门**：受影响面 16 个 `test_windows_*.py` 文件合跑 → **101 passed, exit 0**（`logs/ux-states3-static-gates.log`）；其中 `test_windows_ux_design_gates.py` 8 passed、`test_windows_ux_states.py` 12 passed。另外尝试了全套 `test_windows_*.py` 后台运行：因含无关慢用例，数分钟只到 29%，已主动停止（`logs/ux-states3-all-windows-static.log` 仅部分进度），**不声称全套全绿**；结论以 101 passed 的受影响面为准。
- **相关 V6 静态契约（聚焦）**：`test_v6_39_e2e / test_v6_38_e2e / test_v6_42_e2e / test_v6_24_contract / test_v6_49_e2e / test_induction_cli / test_v6_36_e2e / test_v6_45_e2e` 中 studio/wizard 静态用例 → **8 passed**。`test_v6_17_contract.py::test_studio_wizard_static_accessibility_and_no_fake_green` 失败于 **并行 A-05 改 `DomainPackWizardService.List(CancellationToken)`** 后精确字面 `Run("list"` 不再存在（该文件非本代理改动；本批只改 Page 的状态接线）。若需该门转绿，由 A-05/lead 把断言改为 `List(` 或保留 `Run("list"` 调用形态。

## 设计偏差 / 遗留

- 仅 1 页（DomainPackWizard 草案列表）有真实 Loading；其余 9 页的 service 是同步调用，按「不假装 Loading」处理，只接空态/错误态。若后续把这些 service 改异步，可复用既有 StateView Loading 工厂。
- 错误态 CTA 由页面主操作兜底重试：例如 Rebuild/Regression/Reflow/Induction/Stale 的错误重试回到各自主操作（OnVerify/OnRun/OnCheck）；InputLock 拆出 DiffErrorState 错开 OnDiff 与 OnBuild。少数子操作失败后点重试是重跑该页主操作而非原子操作，属于第二轮可细化的粒度。
- 无新 UIA/实机屏幕阅读器运行（同首批口径：build + Core tests + 静态门证据）。`OrdersPage` 内联空态按指示未迁移；第一批 Library/Search/OrderDetail/ProjectDetail 未改。
- 旧占位还余 16 条（9 页）+ 未选中提示 3 条；保留页含用户确认/写门/内部编号较密集的页面（Recipe、Provider、Point、Context、Diff、Candidates、AiActions、Impact、Environment）与 3 个 static hint 页面。
- 并行工作区会让 GATES/SELF_AUDIT freshness 与 v6_17 契约处于变动中；本代理不修改这些文件，也不 commit。最终收口请 lead 在当前 HEAD 复核 GATES freshness 与并行 A-05 的 v6_17 断言。
