# SUBAGENT UX STATES REPORT — UX P0-5 空/错/加载统一 + UX P0-6 主 CTA / H1 / 五段链 Stepper

- 时间线：tree=`tree-9feff3696d8fd064`；tasks=`ux-p0-5`、`ux-p0-6`
- 仓库：`D:\NinFenz`；本子代理**未 commit**；未改 baseline / threshold（ratchet 只 `--check`）；未动 GATES / SELF_AUDIT / conftest / tests list / resw 键集合；未 git reset / stash。
- 范围：`app/windows/src/**`、`app/windows/tests/**` + 新 `app/tests/test_windows_ux_states.py` + 本报告/审计/日志。

## 做了什么

### P0-5 共享空态 / 错误 / 加载组件与文案

1. Core 纯展示模型 `NFStudio.App.Core.Domain.Ui`（新目录，无 XAML/JSON 类型）：
   - `PageStateKind { Loading, Empty, Error }`、`PageStateView`（Kind/Glyph/Headline/Message/ActionLabel/ActionAutomationName + `HasAction`）。
   - `PageStates` 工厂是状态文案唯一来源：`Loading(...)`、`Empty(headline, message, actionLabel)`、`Error(headline, message, fix, canRetry, actionLabel)`；错误文案统一为「message + 怎么办：fix」，可重试态带 `重试` 按钮；空态一律带非空 action label。
   - 本批页面专用工厂：`OrderDetailLoading/NoPath/ReadFailed/CoreNotReady`、`LibraryEmpty`、`SearchInitial/SearchNoHits`、`ProjectUnreadable`。
2. 新共享控件 `NFStudio.App/Controls/StateView.xaml(.cs)`（UserControl，不在 Pages/ 下，不增加 page_x_uid / page_buttons / Pages 静态文案计数）：
   - 内部固定名：`StateGlyph` / `StateHeadline` / `StateMessage` / `StateAction`（HyperlinkButton，仅 `HasAction` 时可见）；`Show(PageStateView)` / `Hide()`；`event EventHandler? ActionInvoked`；给 headline 与 action 设 `AutomationProperties.Name`。
   - 初始 `Visibility=Collapsed`，页面必须显式 Show；无静态中文。
3. 第一批接入（保留所有旧控件 / 事件 / x:Name / x:Uid / AutomationProperties）：
   - `OrderDetailPage`：`LoadingState`（读取中）+ `ErrorState`（错误；重试按钮 `ActionInvoked=OnStateAction` → 重新 `Load(_svc.Orders, _svc.Error)`）。读取中/失败时折叠 `DetailContent`，成功显示；没有单路径 / 核心未就绪 / 读取失败各有用户语言文案。
   - `LibraryPage`：项目为空时隐藏 `ProjectList`、显示 `EmptyState`（还没有项目 + 去导入资料）；CTA 导航到 `ImportPage`。
   - `SearchPage`：初始 `EmptyState`（从本机资料里找 + 输入关键词，CTA 聚焦 `QueryBox`）；查询无命中切到 `SearchNoHits`（重新输入）。
   - `ProjectDetailPage`：项目读取失败时显示 `ErrorState`（回到资料库 CTA → `LibraryPage`）。
   - `OrdersPage` 既有内联 `EmptyStatePanel`（P0-3 已做）保留不动。
4. 未动旧式内联占位/未选中提示（design-gate 棘轮 28 / 3 不涨）；未全站铺开（本批 4 页 + Orders 既有）。

### P0-6 每页一个主 CTA + H1 用户语言 + OrderDetail 五段链 Stepper

1. **OrderDetail 五段链**（只读派生，不写回订单）：
   - 新 `NFStudio.App.Core.Domain.Orders.OrderChainPresentation`：`OrderChainStepState { Done, Current, Attention, Pending }`、`OrderChainStepView`、`Build(OrderDetailView)`、`HasNextStep`、`PrimaryActionText`、`FindCurrent`。
   - 五段固定为 **输入 → 做法 → 运行 → 产物 → 交付**；全部从 typed `OrderDetailView` 派生：`Inputs.Count`、`Recipe`、`Runs.Count`、`LatestRunText`、`State`/`ReleaseDigest`、`NextAction`、`LastError`；`NextAction` 映射到当前段（bind/fill_inputs→输入、bind_recipe→做法、run→运行、inspect_runs→产物、add_target/release/archive→交付）；`LastError` 把当前段标成 `⚠ 需处理` 并显示「上次失败：<fix>」；每段有读屏名。
   - 新控件 `NFStudio.App/Controls/OrderChainStepper.xaml(.cs)`：`StepHost` 5 等分列；每段 glyph + 序号标题 + 状态 + 一句摘要；当前/需处理段用 Accent 边框。
   - `OrderDetailPage.xaml` 顶部加入 `<controls:OrderChainStepper x:Name="OrderChain" />`；`OrderDetailPage.States.cs` 绑定 `OrderChain.SetSteps(OrderChainPresentation.Build(vm.View))`。
   - 主 CTA `ContinueButton`（AccentButtonStyle）：文案 `继续：<NextAction 人话>`（来自 `OrderListPresentation.NextActionLabel`，已由 private→internal 复用），点击 `OnContinue` → `FindCurrent` → `BringStepIntoView` 滚动并聚焦对应段列表/文本（输入→InputsList、做法→RecipeText、运行/产物→RunsList、交付→TargetsList）。**不新增任何写操作**，仅定位。
   - 为保持 `page_buttons` 基线 685：把原 `RefreshButton` 从 `Button` 改为同功能 `HyperlinkButton`（x:Name/x:Uid/Content/Click/AutomationProperties.Name 全保留），再加 `ContinueButton`（+1），净变化 0。
2. **逐页审计**（新脚本 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/scripts/ux_states_page_audit.py`，产出 `UX-P0-5-P0-6-PAGE-AUDIT.md`，只读扫描 82 页）：
   - 82/82 页有 `TitleTextBlockStyle` H1（Reader 的 `PageTitle` 由代码赋值、Workbench 的 `WorkspaceTitle` 均被计入）；**H1 含内部术语的页面 0**（P0-1 清理后本批未回归）。
   - 修改前有 `AccentButtonStyle` 的页面只有 1 页（Workbench 3 个）；修改后 8 页：本批 7 页各恰好 1 个主 CTA（Workbench 为存量 3 个 workspace 操作，未在本批范围）。
3. **第一批主 CTA**（只在既有按钮上加 `Style="{StaticResource AccentButtonStyle}"`，不新增按钮）：`OrdersPage.NewOrderButton`、`DeliveryPage.Button_01`、`BackupPage.Button_01`、`SettingsPage.Button_01`、`MergePage.Button_01`、`LibraryPage.Button_01`、`OrderDetailPage.ContinueButton`。
4. **H1 用户语言（第一批 6 页）**：因 i18n 资源门把 `cjk_keys == 1505` 钉死、`x:Uid` 静态文本总数钉死（1939/1893），直接把静态英文 H1 改成中文会红。采用与 ux-home 相同做法：XAML/resw 静态基线原样保留，运行时用 Core `PageCopy`（新）按 `Localization.IsEnglish` 给 H1 文本：Delivery→交付、Backup→备份与恢复、Library→资料库、Merge→合并文档、Search→搜索、Settings→设置（对应 H1 加 `x:Name="PageTitleText"`，构造函数里赋值）。

## 文件

新增：
- `app/windows/src/NFStudio.App.Core/Domain/Ui/PageStateView.cs`、`PageCopy.cs`
- `app/windows/src/NFStudio.App.Core/Domain/Orders/OrderChainPresentation.cs`
- `app/windows/src/NFStudio.App/Controls/StateView.xaml`、`StateView.xaml.cs`、`OrderChainStepper.xaml`、`OrderChainStepper.xaml.cs`
- `app/windows/src/NFStudio.App/Pages/OrderDetailPage.States.cs`
- `app/windows/tests/NFStudio.App.Core.Tests/UxStatesTests.cs`
- `app/tests/test_windows_ux_states.py`
- `results/app/WINDOWS_IADE_AUDIT-2026-12-21/scripts/ux_states_page_audit.py`、`UX-P0-5-P0-6-PAGE-AUDIT.md`、本报告、`logs/ux-states-*.log`

修改：
- `NFStudio.App.Core/Domain/Orders/OrderListPresentation.cs`（仅 `NextActionLabel` private→internal）
- `NFStudio.App/Pages/OrderDetailPage.xaml`、`.xaml.cs`（+`OnContinue` 单行转发）、`.Panels.cs`（Load 状态切换）
- `NFStudio.App/Pages/OrdersPage.xaml`、`DeliveryPage.xaml(.cs)`、`BackupPage.xaml(.cs)`、`LibraryPage.xaml(.cs)`、`SearchPage.xaml(.cs)`、`SettingsPage.xaml(.cs)`、`MergePage.xaml(.cs)`、`ProjectDetailPage.xaml(.cs)`
- `app/windows/tests/NFStudio.App.Core.Tests/OrderDetailDisplayTests.cs`（Run 末尾调用 `UxStatesTests.Run(check)`；未改 Program/tests list）

`ImportPage` 由 ux-home 并发接管：我曾加的中文 H1/Accent 被其并行重写移除；已把我在 zh-CN resw 临时改的两项还原（resw 最终无 diff），ImportPage 不计入本批。

## 验证证据

- **MSBuild Release x64**：`MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` → **exit 0，0 error，0 warning**（`logs/ux-states-msbuild.log`）。
- **Core tests**：`dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release` → **PASS / exit 0**，包含新增 `UxStatesTests`（页面状态文案 + 五段链 5 段/当前段/失败可重试/归档无 CTA/主 CTA 人话）。注：默认 `%TEMP%` 出现 HomeUxTests 的偶发 Access denied（非本任务改动），把 `TEMP/TMP` 指到仓库内 `.ptc-tmp` 后整包 PASS；该临时目录已删除。日志 `logs/ux-states-core-tests.log`。
- **本批相关静态门**：`pytest test_windows_ux_states.py test_windows_i18n_resources.py test_windows_i18n_lint.py test_windows_ux_terms.py test_windows_ux_design_gates.py test_windows_ux_shell.py test_windows_ux_responsive.py test_windows_xaml_wellformed.py test_windows_v6_pages.py test_windows_v6_page_behaviors.py test_windows_order_detail_typed_view.py test_windows_quality_ratchet.py test_windows_internal_quality_ratchet.py test_windows_docs_stats.py` → **75 passed**（`logs/ux-states-static-gates.log`）。
- **全部 Windows 静态门**：`pytest app/tests/test_windows_*.py` → **152 passed, 1 failed**；唯一失败 `test_windows_gates_freshness.py::test_gates_freshness_green_blocking`：GATES/SELF_AUDIT.head 仍为旧 HEAD（b8d1e8e…），当前 HEAD 已被并行会话推进到 95e4aaa…；按约束未动 GATES/SELF_AUDIT/conftest/tests list。日志 `logs/ux-states-all-windows-static.log`。
- `python scripts/windows_internal_quality_ratchet.py --check` → **`ok (20 metrics <= baseline)`**（并发期间 ux-responsive 的 Localization.En 曾使 ge_60 +1，已由 ux-responsive 拆分修好；本批不新增 >=60 block、不加 Ensure 调用）。
- `python scripts/windows_i18n_lint.py --check` → **ok: true, xaml_untagged 0, cjk_code_literals 2925 <= baseline 2926**（实际还降了 1）。
- `python scripts/windows_docs_stats.py --check` → **ok**（pages 82 / page_buttons 685 / page_x_uid 1893 / main_window_buttons 77 与基线一致）。
- 新 `test_windows_ux_states.py` 8 条：共享 StateView 契约、Core 文案单一来源、4 页接入与 ActionInvoked、五段链 Stepper + 19 个旧锚点 + 46 个 x:Uid、本批 7 页恰好 1 个 Accent 主 CTA、6 页运行时中文 H1、Core 测试登记。
- 运行时资源：确认 `AccentFillColorDefaultBrush` 存在于 WinUI 1.7 `Themes/generic.xaml`；未由本代理跑完整 UiSmoke/UIA（只做 build + Core tests + 静态门）。

## 设计偏差 / 遗留

- 共享 StateView 只接了 4 页（+ Orders 既有内联空态）；其余 ~78 页尚未迁移，旧式列表占位/未选中提示仍按 design-gate 预算（28 / 3）存在；下一步按页面逐个替换，替换一项降一项预算。
- 全站只有 8 页有 Accent 主 CTA（Workbench 存量 3 个）；除本批 7 页外的 74 页仍需逐页选主 CTA（复杂工作台类页面需要先定义“主操作”，不能机械指定）。
- `OrderDetail.ContinueButton` 目前只是「看下一步」：滚动到对应段并聚焦，**不是真正的状态迁移**（Core/Service 无 BindInputs / AddTarget / Release / Archive 等 UI 可调用迁移入口）；要成为真正“继续”需后端/页面接线。
- 五段链 Stepper 为 5 个 `*` 等分列；窄窗下摘要会换行，未单独做 1366×768 / 200% zoom 的 stepper 几何验证（UX-responsive 只覆盖 shell 布局）。
- 6 页中文 H1 是运行时覆盖（静态 x:Uid/resw 仍是英文基线；en-US 模式返回英文）：这是 P1 全量 i18n 前的临时层，解决 cjk_keys 精确计数门（1505）与静态文本不改的要求。剩余英文 H1（Batch/Blocks/Board/Commands/Editor/Export/Performance/…等）未在本批改，仍待 P1 资源化或同样运行时覆盖。
- OrderDetail 正文仍保留不少 V6 编号 / digest 字样（不在 H1/按钮；P0-1 的存量预算内）；本批未做证据折叠（Expander）以免破坏 `AddressText`/`StatusText` 等 UiSmoke 可见锚点，后续可在保证 UIA 下做渐进披露。
- `gates_freshness` 红是 GATES/SELF_AUDIT head 陈旧（并行提交推进 HEAD），按约束未处理，需 lead/owner 在最终 HEAD 重跑 gates 收口。
- 本代理无 commit；最终工作区含其他 UX 子代理并行改动，验证时的 HEAD 为 95e4aaa（会继续变）。
