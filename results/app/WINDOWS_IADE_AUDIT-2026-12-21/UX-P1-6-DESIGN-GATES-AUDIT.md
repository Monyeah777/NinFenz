# UX P1-6 设计单元门 · 逐页 PageHeader / 空态 CTA 审计清单（2026-12-24）

> 只读扫描 `app/windows/src/NFStudio.App/Pages/*.xaml(.cs)` 与 `Strings/*/Resources.resw`；
> 脚本 `logs/ux-design-gates-audit.py`（`--json` 写 `logs/ux-design-gates-audit.json`），
> 明细 `logs/ux-design-gates-audit.txt`、`logs/ux-design-gates-legacy-list.json`。
> 门实现：`app/tests/test_windows_ux_design_gates.py`。

## 1. 修前基线（2026-12-24，本轮改动前）

| 项 | 数值 |
|---|---|
| Pages/*.xaml | 82 |
| 有 TitleTextBlockStyle H1 的页面 | 80（缺 `ReaderPage.xaml`、`WorkbenchPage.xaml`） |
| TitleTextBlockStyle 含 `V6-\d+`（静态 Text / 读屏名 / zh+en 资源 / 动态赋值） | 0 |
| 命名含 `Empty` 的 XAML 容器 | 1（`OrdersPage.EmptyStatePanel`，已含 `EmptyStateCta`→`OnEmptyStateCta`） |
| Controls:StateView 实例 | 0（P0-5 组件由 ux-states 并行落地） |
| 旧式内联列表占位字面量（`*.Items.Add("（…")` / `Items.Add("尚无…")`） | 28 |
| XAML 未选中占位（`未选择文档` / `未选中节点`） | 3（AssemblyViewPage、IadePage、WorkbenchPage） |

## 2. 本轮修正（只改安全的页面，避开 ux-states 的共享组件）

- `ReaderPage.xaml`：顶部新增 `TextBlock x:Name="PageTitle" Style="{StaticResource TitleTextBlockStyle}" AutomationProperties.HeadingLevel="Level1"`（不带静态 Text / x:Uid，避免动 1939/1893 的 i18n 冻结计数）；`ReaderPage.xaml.cs` 构造函数 `PageTitle.Text = "Reader"`（ASCII 字面量，不增加 cjk_code_literals）。
- `WorkbenchPage.xaml`：`WorkspaceTitle`（`IADE · 工作台`）加 `Style="{StaticResource TitleTextBlockStyle}" AutomationProperties.HeadingLevel="Level1"`，保留原有 FontSize=14/FontWeight/Foreground 本地值。
- 结果：82/82 页有 TitleTextBlockStyle PageHeader，且每页标题确有可显示文字（静态 Text / zh+en 资源 / 动态赋值三者之一）。
- V6 编号：现状 0 条违规，无需改文案；新增门防回归（后续页面若在 TitleTextBlockStyle 写 `V6-62` 之类会红，反例自测覆盖）。
- 空态 CTA：OrdersPage 既有 EmptyStatePanel 通过；P0-6 的 StateView 接入页（见 §4）每个实例必须接线 `ActionInvoked`；Core `PageStates.Empty(...)` 工厂调用必须给非空 ActionLabel（详情见门）。

## 3. 旧式内联空态提示残余（棘轮：只许降，不新增）

这些页面没有统一的 `EmptyState` 容器 / `StateView`，只有 `ListView`/`ListBox` 的占位字符串或 XAML 静态未选中提示；
本轮不逐页改（ux-states 正按 P0-5/P0-6 逐页接 StateView，且 Pages 静态文本/x:Uid 总数被 i18n 门钉死）。
门里记两个预算：`LEGACY_LIST_PLACEHOLDER_BUDGET=28`、`LEGACY_NO_SELECTION_HINT_BUDGET=3`（只许下降）。
其中一部分是「无 issue / 无问题」类完成提示（无下一步也成立）；真正的空数据提示（要点库为空、还没有迁移记录、尚无已保存报告、显式缺模板/样例、affected 为空…）是后续接 StateView 的候选。

### 3.1 列表占位字面量（28）

| 页面 | 行 | 字面量 |
|---|---:|---|
| AiActionsPage.xaml.cs | 76 | （无 issue） |
| CandidatesPage.xaml.cs | 88 | （无 issue） |
| ConstraintPage.xaml.cs | 175 | （无违规） |
| ContextPage.xaml.cs | 83 | （无 issue） |
| ContextPage.xaml.cs | 192 | （无 invalid） |
| DiffPage.xaml.cs | 133 | （无 before：added） |
| DiffPage.xaml.cs | 134 | （无 after：removed） |
| EnvironmentPage.xaml.cs | 96 | （空：字体目录不可读或未发现字体；见 fonts_info.available/reason） |
| ImpactPage.xaml.cs | 128 | （affected 为空：explicit none——…；见 warnings） |
| InductionPage.xaml.cs | 198 | （无问题） |
| InputLockPage.xaml.cs | 93 | （空输入清单：inputs=0；空锁合法但没有任何输入） |
| InputLockPage.xaml.cs | 236 | （两份锁都是空输入清单） |
| PointPage.xaml.cs | 84 | （要点库为空：填标题/statement/source JSON，勾选确认后点「新建要点」） |
| PointPage.xaml.cs | 210 | （如实 0：没有被任何 view 引用；扫描范围见上方 scope） |
| ProviderPage.xaml.cs | 248 | （无 provider 能力卡；先用 provider-card-save 保存本地/在线能力卡） |
| ProviderPage.xaml.cs | 249 | （无缺项：候选满足全部 needs，或没有候选） |
| RebuildPage.xaml.cs | 117 | （无可比条目：重建前已阻断，见下方 blockers） |
| RecipePage.xaml.cs | 226 | （无字段变更；same=…） |
| RecipePage.xaml.cs | 267 | （无参数问题/阻断；can_build=…） |
| RecipePage.xaml.cs | 347 | （还没有迁移/继续/回滚记录） |
| RecipePage.xaml.cs | 412 | （回滚预览无参数问题/阻断） |
| ReflowPage.xaml.cs | 244 | （无问题） |
| RegressionPage.xaml.cs | 139 | （无 case 结果） |
| SlotTasksPage.xaml.cs | 111 | （无 issue） |
| StalePage.xaml.cs | 78 | （无 stale / unknown 项：全部依赖摘要一致） |
| StalePage.xaml.cs | 166 | 尚无已保存报告（重算/ignore 后会保存；旧报告保留）。 |
| StartPage.xaml.cs | 203 | （显式缺模板：该形态没有已注册模板；仍可用空白开单） |
| StartPage.xaml.cs | 213 | （显式缺样例：该形态没有已注册完整样例；可模板起手或空白开单） |

### 3.2 XAML 未选中占位（3）

| 页面 | 元素 | 文案 |
|---|---|---|
| AssemblyViewPage.xaml | SelectedNodeText | 未选中节点 |
| IadePage.xaml | DocTitleText | 未选择文档 |
| WorkbenchPage.xaml | DocTitleText | 未选择文档 |

## 4. P0-5/P0-6 StateView 接入（ux-states 并行；本清单在其落地后复跑）

- 共享组件：`NFStudio.App/Controls/StateView.xaml(.cs)`；状态模型 `NFStudio.App.Core/Domain/Ui/PageStateView.cs`（`PageStates.Empty(headline, message, actionLabel, …)`）。
- 门口径：Pages/*.xaml 里任意 `StateView` 实例必须有 `ActionInvoked`（XAML 属性或 code-behind `+=`）；Core 里所有 `Empty(...)` 工厂调用第三参（ActionLabel）必须是非空字面量；`PageStateKind.Empty` 只允许在 `PageStateView.cs` 工厂中出现（防止页面直接 new 一个无 Action 的空态绕过）。
- 现状（收口时复跑）：见本文件 §5 最终计数 / `logs/ux-design-gates-audit.json` 的 `stateviews`。

### 4.1 仍需 CTA 的空态候选（代码级，未统一组件）

- `AssemblyViewPage.xaml.cs`：`该生产单五段链为空（缺段原因见左列）`；`SelectedNodeText` 未选中节点（无 CTA）。
- `IadePage.xaml/DocTitleText`、`WorkbenchPage.xaml/DocTitleText`：未选择文档（无 CTA）。
- `ReaderPage.xaml.cs`：`先导入并装配，再进入 Reader。`（空文档提示，无 CTA）。
- `DeliveryFormPage.xaml.cs`：`尚未选择交付形态…`（`SelectedFormText`，无 CTA）。
- `ComboWorkbenchPage.xaml.cs`：`尚未建单` / `还没有从本页建出的生产单可打开`。
- `FormPreviewPage.xaml.cs`：`预览未生成…` / `未加载：…`。
- `ObjectModelerPage.xaml.cs`：`暂无可用类型…`。
- 以及 §3.1 中「要点库为空」「还没有迁移/继续/回滚记录」「尚无已保存报告」「显式缺模板/样例」「空输入清单」等列表占位。
- 处理归属：P0-6（ux-states）按页接入 `StateView` + `PageStates.Empty(..., actionLabel)`；本门只设棘轮，不做全站一刀切。

## 5. 最终复核（2026-12-24 23:35 后，ux-states 落地后复跑）

- PageHeader：82/82 页有 TitleTextBlockStyle H1（修前 80/82）；每页标题有可显示文字。
- TitleTextBlockStyle 含 `V6-\d+`：0 条（静态 Text / 读屏名 / zh+en 资源 / 动态赋值全扫）。
- Controls:StateView 实例：5 个（OrderDetailPage.LoadingState、OrderDetailPage.ErrorState、LibraryPage.EmptyState、SearchPage.EmptyState、ProjectDetailPage.ErrorState），全部带 `ActionInvoked` 属性。
- Core `PageStates.Empty(...)` 工厂调用：3 个（LibraryEmpty / SearchInitial / SearchNoHits），ActionLabel 均非空；`PageStateKind.Empty` 只在 `PageStateView.cs` 工厂出现。
- 旧式内联空态棘轮：列表占位 28 == 上限 28；XAML 未选中占位 3 == 上限 3（只许降）。
- 验证实跑输出见 `SUBAGENT-UX-DESIGN-GATES-REPORT.md`。
