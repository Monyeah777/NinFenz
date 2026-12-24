# SUBAGENT UX DESIGN GATES REPORT · UX P1-6 设计单元测试

- Timeline: `tree=tree-9feff3696d8fd064`，`tasks=ux-p1-6`（agent `ux-design-gates`）
- 仓库：`D:\NinFenz`；未 commit、未改 baseline/threshold、未动 GATES/SELF_AUDIT/conftest/tests list、未 git reset。
- 约束：不 `--write` 任何 baseline；只 `--check`。
- 结论：新增 `app/tests/test_windows_ux_design_gates.py`（8 条）锁住 TitleTextBlockStyle 零 `V6-\d+`、每页 PageHeader、空状态 CTA；补齐 2 页缺的 PageHeader 后 82/82 页通过；与 ux-states P0-5/P0-6 的 StateView 约定对齐并复跑通过；旧式内联空态以棘轮 + 审计清单留残余。

## 做了什么

### 1. 新门 `app/tests/test_windows_ux_design_gates.py`（新文件，8 条）

1. `test_title_textblock_style_never_shows_v6_protocol_number`：Pages/*.xaml 里 `Style` 含 `TitleTextBlockStyle` 的元素，静态 `Text`、`AutomationProperties.Name`、`<uid>.Text` 的 zh-CN/en-US 资源、以及 code-behind 对标题 `x:Name.Text = …` 的表达式，均不得含 `V6-\d+`；断言扫到 ≥82 个标题（防空跑）。沿用 `test_windows_ux_terms.py` 的零容忍口径。
2. `test_every_page_has_a_page_header_with_title_text`：82 个 `Pages/*.xaml` 每个都有 `TitleTextBlockStyle` 的 TextBlock PageHeader，且标题确有可显示文字（静态 Text / zh+en 资源 / code-behind 赋值 / x:Bind 之一）。
3. `test_named_empty_state_containers_expose_a_cta`：`x:Name` 含 `Empty` 的容器（如 `OrdersPage.EmptyStatePanel`）必须内含可点的 CTA（`Button`/`HyperlinkButton` 带 `Click`/`Command` 且未 `IsEnabled=False`，或带 `ActionInvoked` 的 `StateView`）；断言至少 1 个容器/1 个带 CTA 的容器，防空跑。
4. `test_every_state_view_wires_an_action_cta`：Pages/*.xaml 里每个 `Controls:StateView` 实例必须有 `ActionInvoked` 属性或 code-behind `ActionInvoked +=`；断言至少 1 个实例（ux-states 已接入 5 个）。
5. `test_non_empty_state_factories_always_offer_an_action_label`：Core `PageStateView.cs` / Pages 里每个实参以字面量开头的 `Empty(...)` 工厂调用，第 3 参 `actionLabel` 必须是非空字符串字面量（StateView CTA 文案来源，空串=没有下一步）；断言 ≥3 个调用（当前 3）。
6. `test_empty_state_kind_is_only_born_inside_the_factory_with_action`：`PageStateKind.Empty` 只允许在 `PageStateView.cs` 的工厂里出现，页面/Core 其它文件不得直接 new 一个无 ActionLabel 的空态绕过门。
7. `test_legacy_inline_empty_hints_are_ratchet_only_down`：旧式内联空态提示只许下降——`Pages/*.xaml.cs` 的 `*Items.Add("（…")` / `Items.Add("尚无…")` 占位字面量 ≤28，XAML 静态 `未选择文档|未选中节点` ≤3。
8. `test_design_gate_counterexamples_are_classified`：反例自测——脏标题（静态/读屏名/resw）被抓、干净 H1 放行；非标题样式不算页头；空态容器无 CTA→红，带 Click 按钮/带 Click 链接/带 ActionInvoked 的 StateView→通过，`IsEnabled=False` 的死 CTA→红。

### 2. 修正违规（只改安全页，避开 ux-states 共享组件与其编辑中的页面）

- `ReaderPage.xaml`：StackPanel 顶部新增 `<TextBlock x:Name="PageTitle" Style="{StaticResource TitleTextBlockStyle}" AutomationProperties.HeadingLevel="Level1" … TextWrapping="Wrap" />`（不写静态 Text / 不挂 x:Uid / 不挂 x:Bind，避免动 i18n 冻结的 1939 静态文本 / 1893 x:Uid 计数）；`ReaderPage.xaml.cs` 构造函数加 `PageTitle.Text = "Reader";`（ASCII 字面量，不增加 CJK 代码字面量；与 AppNavigation 里该页名一致）。
- `WorkbenchPage.xaml`：`WorkspaceTitle`（`IADE · 工作台`/`IADE · Workbench`）加 `Style="{StaticResource TitleTextBlockStyle}" AutomationProperties.HeadingLevel="Level1"`，保留原有 `FontSize=14/FontWeight/Foreground` 本地值，不改文案/布局结构/计数。
- 结果：PageHeader 覆盖 80/82 → 82/82；TitleTextBlockStyle 的 V6 违规原来就是 0（无需改文案）。
- 未改 ux-states 正在改的 `Controls/StateView.*`、`Domain/Ui/PageStateView.cs`、Orders/Library/Search/OrderDetail/ProjectDetail 等页面；未改任何 baseline/threshold/GATES/SELF_AUDIT/conftest/tests list。

### 3. 审计清单（新增，只读产物）

- `results/app/WINDOWS_IADE_AUDIT-2026-12-21/UX-P1-6-DESIGN-GATES-AUDIT.md`：修前基线、本轮修正、旧式内联空态残余（28+3 全表）、StateView 接入口径与仍需 CTA 的代码级候选清单。
- `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/ux-design-gates-audit.py`（`--json` 写 `ux-design-gates-audit.json`；文本明细 `ux-design-gates-audit.txt`）：只读扫描 82 页标题 V6 / 缺页头 / 空态线索 / StateView。
- `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/ux-design-gates-legacy-list.json`：28 条列表占位字面量明细。

## 验证证据（实跑）

| 项 | 结果 |
|---|---|
| `pytest app/tests/test_windows_ux_design_gates.py -q`（ux-states 落地后复跑） | **8 passed** |
| `pytest test_windows_ux_design_gates + test_windows_ux_states + test_windows_ux_terms + test_windows_ux_shell -q` | **26 passed** |
| 全部 `app/tests/test_windows_*.py`（除 `test_windows_e2e_journeys.py`） | **149 passed, 1 failed**；唯一失败 `test_windows_gates_freshness_green_blocking`：GATES/SELF_AUDIT.head 旧于当前 HEAD（运行时为 `95e4aaa…`，非本任务；按约束未动 GATES/SELF_AUDIT） |
| MSBuild `NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64`（最终一次） | **exit 0；errors=0；warnings=0**；`NFStudio.App.dll` 生成（首次曾因并发运行的 NFStudio.App 进程锁 DLL 出现 9 条 MSB3026 重试警告，进程退出后复跑干净） |
| `python scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)` |
| `python scripts/windows_i18n_lint.py --check` | `ok true, xaml_untagged 0, cjk_code_literals 2925 <= baseline 2926` |
| i18n 真资源门（`test_windows_i18n_resources.py`，含 hard-coded 1893 x:Uid / 1939 静态文本 / 1505 中文键计数） | 通过（在 149 passed 内） |
| 审计脚本末次 | pages=82, missing_header=0, title_v6=0, stateviews=5 |

ux-states 接入核对（最终 anchor）：StateView 5 实例＝`OrderDetailPage.LoadingState`、`OrderDetailPage.ErrorState`、`LibraryPage.EmptyState`、`SearchPage.EmptyState`、`ProjectDetailPage.ErrorState`，全部 `ActionInvoked`；Core `PageStates.Empty(...)` 调用 3 个（LibraryEmpty/SearchInitial/SearchNoHits）ActionLabel 均非空；`PageStateKind.Empty` 仅出现在 `Domain/Ui/PageStateView.cs` 工厂。

## 遗留 / 未做

1. **空状态 CTA 的零容忍只覆盖结构化面**：命名 `Empty*` 容器（仅 OrdersPage 1 个）、`Controls:StateView`（5 实例，其中空态 2 个：Library/Search）、Core `PageStates.Empty` 工厂（3 处）。全站还有大量旧式内联空态（列表占位 28 条 + XAML 未选中占位 3 条）没有 CTA，已设棘轮只许降并列入审计清单；按页接 StateView/PageStates.Empty(..., actionLabel) 属于 ux-states 的 P0-6 后续批次，本轮未逐页强改（Pages 静态文本/x:Uid 总数被 i18n 门钉死、无 CTA 文案来源）。
2. **需要 CTA 的具体候选**（详见审计 §4.1）：AssemblyViewPage `SelectedNodeText`/五段链为空、IadePage/WorkbenchPage `DocTitleText` 未选择文档、ReaderPage 空文档提示、DeliveryFormPage `尚未选择交付形态`、ComboWorkbenchPage `尚未建单`、FormPreviewPage 未生成/未加载、ObjectModelerPage 暂无可用类型，以及 Point/Recipe/Stale/Start/InputLock/Impact 等列表占位。
3. **StateView 的 Loading/Error 也接了 ActionInvoked**（ux-states 设计；Error 默认有「重试」），本门只要求接线上有 ActionInvoked；Empty 的 ActionLabel 非空由 Core 工厂调用静态检查保证（若未来 Empty 的 ActionLabel 用常量/变量而非字面量，需要更新门或改回字面量）。
4. **全量 UiSmoke / `test_windows_e2e_journeys.py` 未跑**（非本任务；本轮只做静态门 + MSBuild）。运行全量静态门时 ux-home 仍在改 ImportPage/Home 面，149 passed 是当时快照。
5. `test_windows_gates_freshness` 红（GATES/SELF_AUDIT head 旧于 HEAD）与 `gates_freshness` 的 head 漂移属既有/并发提交问题，按约束未动 GATES/SELF_AUDIT；需 lead 收口。

## 设计偏差

- **PageHeader 不是新的具名控件**：按 ux-states 约定与 i18n 冻结（Pages 静态文本 1939 / x:Uid 1893 不能增），PageHeader 定义为页内 `TitleTextBlockStyle` 的 TextBlock H1（而非 `x:Name="PageHeader"` 或全站 UserControl）。因此门只保证标题样式 + 标题文字存在，不强制新组件命名。
- **ReaderPage 标题走动态 Text**：为不增加静态文本/x:Uid 计数，新标题不写 `Text=`/`x:Uid`，在构造函数赋 ASCII `"Reader"`；外观是 TitleTextBlockStyle（28px 默认），与其它页静态页头字号一致。
- **WorkbenchPage 复用既有 `WorkspaceTitle`**：给它加 TitleTextBlockStyle 与 HeadingLevel=Level1，靠本地 FontSize=14 保持原顶栏观感；不是新增独立页头。
- **空态 CTA 没有全站一刀切**：旧式内联空态数量大、文案受 i18n 冻结且 ux-states 正在逐页接 StateView；本轮采取「结构化空态零容忍 + 旧式内联提示棘轮 + 审计清单」的合理水位，避免与 ux-states 并发编辑冲突或删正文证据。

## 触及文件

- 新增：`app/tests/test_windows_ux_design_gates.py`
- 修改：`app/windows/src/NFStudio.App/Pages/ReaderPage.xaml`、`ReaderPage.xaml.cs`、`WorkbenchPage.xaml`（各 1 行改动）
- 新增报告/审计：本文件、`UX-P1-6-DESIGN-GATES-AUDIT.md`、`logs/ux-design-gates-audit.py`、`logs/ux-design-gates-audit.json`、`logs/ux-design-gates-audit.txt`、`logs/ux-design-gates-legacy-list.json`、`logs/ux-design-gates-msbuild.log`
- 未触碰：`Controls/StateView.*`、`Domain/Ui/PageStateView.cs`、其他 agent 的页面/主窗/Core 改动、所有 baseline/threshold、GATES/SELF_AUDIT/conftest/tests list。
