# SUBAGENT UX-P05-CLOSURE 报告 — UX P0-5 共享 StateView 收口

- 时间线：tree=`tree-9feff3696d8fd064`；task=`ux-p0-5`；仓库 `D:\NinFenz`；HEAD `b0cae665e`。
- 本代理未 commit / reset / stash；未改 GATES.json / SELF_AUDIT.json / conftest / quality baseline。
- 工作区并行脏文件（`app/core/src/projection_graph.rs`、`app/results/GATES.json`、`app/results/SELF_AUDIT.json`、`SUBAGENT-A05-REPORT.md` 等）不属于本任务。

## 结论（可标 done 程度）

**未做到 82/82 全页接入。** 实测从 **14/82 页 / 28 个 StateView 实例 → 50/82 页 / 76 个 StateView 实例**；剩余 **32 页**（均为只用 StatusText、没有 `ErrorText` 控件的页面）没有共享 StateView。

可标 done 的部分（有门锁住、可复跑）：
- 全部带 `ErrorText` 的页面 **43/43** 已至少接入一个共享 StateView（结构门断言，不是抽样）。
- 旧式本地化内联“列表空态”占位 **13 → 0**（旧字面量口径原本已被 i18n 迁移到 0；本轮清的是仍往 ListView.Items 里塞空态文案的 UxText 版本）。新增零预算门。
- 共享 StateView 覆盖面棘轮已按实际收紧并锁住（50 页 / 76 实例）。
- 新增/迁移状态文案全部走 resw + UxText/CoreUxText，CJK lint 仍为 0。

**不要把“每页空/错/加载都统一 StateView”标成 done**：仍有 32 页，且本轮没有给任何新页添加真实 Loading（只接错误/空态；真正异步 Loading 仍只有第二批 DomainPackWizard 草案列表一处）。若 lead 要 82/82，需要下一轮继续处理这 32 个 StatusText-only 页。

## 做了什么

### 1) 35 个 ErrorText 页面接入共享错误 StateView（同一 binder）

新增 `app/windows/src/NFStudio.App/Pages/PageStateBinder.cs`：
- `BindError(StateView stateView, TextBlock errorText)` 用 `errorText.RegisterPropertyChangedCallback(TextBlock.TextProperty, ...)` 订阅；
- 文本非空 → `stateView.Show(PageStates.OperationFailed(detail))`；清空 → `stateView.Hide()`；
- 不修改既有任何 ErrorText 赋值行，不破坏既有精确字符串门。

`CancellablePage` 增加 `protected virtual void OnPageStateReady() { }`，在 `OnNavigatedTo` 的 `base.OnNavigatedTo(e)` 后调用；每个新接页面的 `XxxPage.States.cs` 覆写它调用 `PageStateBinder.BindError(ErrorState, ErrorText)`。XAML 在既有 `ErrorText` 后插入 `<controls:StateView x:Name="ErrorState" ActionInvoked="OnErrorStateAction" />`；ActionInvoked 处理器重试回到该页 Accent 主 CTA 的既有 Click 处理器（`OnPreview` / `OnBuild` / `OnSubmit` 等，按页映射）。

本批 35 页：AiActionsPage、AiLedgerPage、AssemblyViewPage、CandidatesPage、CardPage、ConsistencyPage、ContextPage、DatasetPage、DeliveryFormPage、DiffPage、EnvironmentPage、EvidenceGapPage、FormPreviewPage、FormTemplatePage、HumanConfirmPage、ImpactPage、LengthPage、LocalModelPage、MappingPage、MyActionsPage、NumberPage、ObjectModelerPage、OfflineTaskPackagePage、PackageSourcePage、PointPage、ProjectionPage、ProjectionSpecPage、ProtectionLockPage、ProviderPage、QaPage、ReadingSetPage、ReferenceImpactPage、TaskCenterPage、VariablesPage、WorkspaceBundlePage。

新增 35 个 `Pages/<Page>.States.cs` 状态 partial（含 `OnErrorStateAction`）。

### 2) 旧内联列表占位清零（13 条 → 0），并补 StateView 空态

| 页面 | 清掉的旧占位 | 新 StateView |
|---|---:|---|
| AiActionsPage | IssuesList “UxCode_AiActions_NoIssues” 1 | IssuesEmptyState |
| CandidatesPage | IssuesList “UxCode_Candidates_NoIssues” 1 | IssuesEmptyState |
| ContextPage | Issues 2（NoIssues / NoInvalid） | IssuesEmptyState / InvalidEmptyState |
| DiffPage | ChangesList “IDENTICAL 0 changes …” 1 | ChangesEmptyState |
| PointPage | PointsList / UsageList 2 | PointsEmptyState / UsageEmptyState |
| ProviderPage | CandidateList / MissingList 2 | CandidateEmptyState / MissingEmptyState |
| RecipePage | UpgradeDiffList / UpgradePreviewIssuesList（2 处：preview + rollback preview）/ UpgradeMigrationList 4 | UpgradeDiffEmptyState / UpgradePreviewIssuesEmptyState / UpgradeMigrationEmptyState |
| RecipePage（追加） | 无旧占位，RecipeList 空态顺手接共享组件 | RecipeListEmptyState |

- 旧模板文案 key 保留并继续被使用为 StateView message（Context/Point 从页面经 UxText 传入；其余经 CoreUxText 或页面传入），既有 typed-view 旧文案锚点不回归。
- 所有新空态都带非空 ActionLabel，ActionInvoked 接回该页可做的下一步（重新预览/提交/装配/比较/聚焦新建要点/重新看引用/重新计算路线/迁移预览/刷新迁移记录/从样例起做法等）。
- RecipePage 的 `UpgradePreviewIssuesList` 两处空态共用同一 StateView，页面用 `_previewIssuesRollback` 记录来源，CTA 回到对应 preview/rollback-preview。

### 3) 共享模型与双语文案（resw + UxText）

`NFStudio.App.Core/Domain/Ui/PageStateView.cs` 的 `PageStates` 新增 16 个工厂：
- 通用错误：`OperationFailed(detail)`、`ServiceUnavailable(detail)`（供 binder/后续页复用）；
- 空态：`AiActionsNoIssues`、`CandidatesNoIssues`、`ContextNoIssues`、`ContextNoInvalid`、`DiffNoChanges`、`PointLibraryEmpty`、`PointNoUsage`、`ProviderNoCandidates`、`ProviderNoMissing`、`RecipeNoFieldChanges`、`RecipePreviewNoIssues`、`RecipeNoMigrationRecords`、`RecipeRollbackPreviewNoIssues`、`RecipeLibraryEmpty`。

zh-CN 与 en-US 的 `Resources.resw` 各新增 32 个 `UxCode_PageState_*` key（4 个通用错误 + 28 个空态 headline/action）。全部 en 译文非空、非 CJK、与 zh 不同；全部经 `CoreUxText.Get` 引用。既有的 13 个旧占位 key 均未删除（旧文案锚点仍在 resw）。

### 4) Gate 收紧 / 新增（未放松任何断言）

`app/tests/test_windows_ux_design_gates.py`：
- `LEGACY_LIST_PLACEHOLDER_BUDGET = 16 → 0`（实测字面量旧占位为 0）；
- 新增 `LEGACY_LOCALIZED_LIST_PLACEHOLDER_KEYS`（13 个 key）+ `LEGACY_LOCALIZED_LIST_PLACEHOLDER_BUDGET = 0` + `_localized_list_placeholders()` + `test_localized_inline_list_placeholders_are_gone`（扫描 `.Items.Add(UxText.Get/Format("旧空态 key")`，再回来即红）；
- `LEGACY_NO_SELECTION_HINT_BUDGET` 保持 3（实际仍 3，未动）。

`app/tests/test_windows_ux_states.py`：
- 新增 `STATE_VIEW_PAGE_FLOOR = 50`、`STATE_VIEW_INSTANCE_FLOOR = 76`；
- 新增 `test_all_pages_with_an_error_surface_use_the_shared_state_view`：所有 XAML 带 `x:Name="ErrorText"` 的页面必须有 StateView（当前 43/43 全过）+ 页面/实例地板；
- 新增 `test_closure_state_factories_and_error_binder_are_shared`：16 个新工厂与 binder 调用的存在断言 + 35 个 `*.States.cs` 都走 `PageStateBinder.BindError(ErrorState, ErrorText)` 且有 `OnErrorStateAction`；
- 原有第二批测试里的 `LEGACY_LIST_PLACEHOLDER_BUDGET = 16` 期望同步改为 `= 0`（收紧不放松）。

typed-view 既有精确 XAML 断言同步（不是放松，是把新 StateView / handler 列入预期，旧锚点全保留）：
`test_windows_aiactions_typed_view.py`（x:Name 精确表 + `IssuesEmptyState`/`ErrorState`）、`test_windows_context_typed_view.py`（handler 集合 + 允许 States partial 定义 handler）、`test_windows_evidencegap_typed_view.py`、`test_windows_humanconfirm_typed_view.py`、`test_windows_localmodel_typed_view.py`、`test_windows_offlinetaskpackage_typed_view.py`、`test_windows_readingset_typed_view.py`、`test_windows_taskcenter_typed_view.py`、`test_windows_workspacebundle_typed_view.py`（这 7 个只加 `OnErrorStateAction` 并允许从 `XxxPage.States.cs` 读取 handler 定义）。

## 验证证据

- **MSBuild Release x64**：`MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` → **exit 0**。日志：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/ux-p05-closure-msbuild.log`。
- **Core tests**：`dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release`（TEMP/TMP 指向仓库内 `.ptc-tmp`）→ **exit 0，PASS**。日志：`.../logs/ux-p05-closure-core-tests.log`。
- **i18n lint**：`python scripts/windows_i18n_lint.py --check` → `ok: true, xaml_untagged: 0, cjk_code_literals: 0, baseline: 0`。
- **docs stats**：`python scripts/windows_docs_stats.py --check` → ok（pages/buttons/x:Uid 等计数未破坏）。
- **quality ratchet**：`python scripts/windows_internal_quality_ratchet.py --check` → ok（20 metrics <= baseline）。
- **全部 windows gates**：`app/tests/test_windows_*.py` 全量 → **645 passed, 1 failed**，唯一失败 `test_windows_gates_freshness.py::test_gates_freshness_green_blocking`。原因：工作区 GATES.json / SELF_AUDIT.json 的 head 仍是 `7623f7d572862dda9d1b0a3af8a0ebc7fb46e1c4`，而 git HEAD 是 `b0cae665e35b0b5fce79cd6cd1a9797a16d872e1`（`stale GATES.head` / `stale SELF_AUDIT.head`），是并行 agent 脏文件/未刷新，不是本任务改动；单跑该文件同样失败。本代理按任务要求未改 GATES/SELF_AUDIT。日志：`.../logs/ux-p05-closure-all-windows-gates.log`。
- 聚焦复跑（最终态）：`test_windows_ux_states.py` + `test_windows_ux_design_gates.py` + `test_windows_ux_i18n.py` + `test_windows_i18n_resources.py` + `test_windows_ux_p2_illustration.py` → **63 passed**；Above 9 个 typed-view gate + Recipe/Point/Provider/Diff/Context/Candidates/AiActions 等均通过（全量 645 passed 已覆盖）。
- 未实机跑 WinUI / 屏幕阅读器 / UI smoke（与既有批次口径一致：build + Core tests + 静态门）。

## 遗留 / 设计偏差（如实）

1. **剩余 32 页没有 StateView**（状态只由 StatusText 承载、无 ErrorText，未硬接）：AgentPage、AiPage、BackupPage、BatchPage、BlocksPage、BoardPage、CcosPage、ComboWorkbenchPage、CommandPalettePage、DeliveryPage、EditorPage、ExportPage、IadePage、ImportPage、IncrementalPage、MergePage、MigrationPage、OrdersPage、OutlinePage、PackPage、PerformancePage、PortablePage、ReaderPage、RecordingPage、ReviewPage、SecurityPage、SettingsPage、SharePage、StylePage、TranslatePage、ValidationPage、WorkbenchPage。其中 OrdersPage 保留既有 P0-3 的命名 `EmptyStatePanel` 内联空态（未迁共享 StateView，避免破坏其既有门/结构）。
2. **未选择提示 3 条仍在**：AssemblyViewPage（未选中节点）、IadePage / WorkbenchPage（未选择文档）。它们是 x:Uid 静态 Text，受 `PAGE_XUID_TOTAL=1893 / PAGE_TEXT_PROP_TOTAL=1939 / cjk_keys=1517` 精确计数保护；本轮没有为清零去改这些静态计数。`LEGACY_NO_SELECTION_HINT_BUDGET` 保持 3。
3. **Loading 未新增**：本轮 35+1 页均是同步/既有异步路径，没有伪造 Loading；真正 Loading 仍只有既有 DomainPackWizard 草案列表。
4. **ErrorText 自动绑定口径**：任何非空 ErrorText（包括表单校验类错误）都会同时显示通用 ErrorState（headline `这一步没有完成` + 原文 + fix）；原有 ErrorText 仍保留在页面（会出现文字与状态卡并存的重复）。这是为了不改写各既有 handler 行、保住既有精确字符串门；后续若要减噪可逐页把 ErrorText 显示收敛到 StateView。
5. **错误态重试**：`OnErrorStateAction` 统一回到该页 Accent 主 CTA 处理器；个别页的“重试”语义上等于重跑主操作（与第二批做法一致），不是每个子操作单独重试。
6. **Recipe 部分空态文案仍用旧 key 原文**（如 “（无参数问题/阻断；can_build=…）”“（还没有迁移/继续/回滚记录）”），因为 typed-view 测试逐字锁旧文案；新 headline 已改为用户语言，旧文案作为 message 保留。
7. **并发**：GATES/SELF_AUDIT freshness 在本任务开工前就已是 stale（工作区 M），全量 windows gates 的唯一红点由它造成；本代理不改 GATES/SELF_AUDIT，也不 commit，请 lead 在最终收口时处理。
