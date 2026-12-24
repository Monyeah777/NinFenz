# SUBAGENT UX P2-4 SHARE REPORT — 可分享截图模式（隐藏证据 / 内部 id）

- Timeline：`tree=tree-9feff3696d8fd064`；`task=ux-p2-4`（ux-share）。
- 仓库：`D:\NinFenz`；共享工作区、**未 commit**、未 reset；未改 baseline / threshold / `GATES` / `SELF_AUDIT` / conftest / tests list；未删功能；未新增 Page。
- 结论：落地一个安全可验证的截图模式批次：壳层开关（持久化 settings，默认关）→ 截图模式下隐藏版本 / ABI / 专家工作台入口并脱敏动作状态；仅 6 个「日常编辑/阅读」页白名单可显示，其余页面内容帧折叠并显示遮罩；Orders 列表走 typed view-model 的 ShareSafe 派生并隐藏 `nf://` 地址行与「从目标倒推」整块（V6-06 / nf-md-spec / digest 都在这里）。退出模式即恢复原样，普通编辑模式不变。

## 做了什么

1. **Core 状态（持久化偏好）**：`AppSettings` 新增 `ScreenshotMode`（默认 false）、`SetScreenshotMode(bool)`、`ToggleScreenshotMode()`；写入 `settings.json` 的 `ScreenshotMode`，读盘/坏文件回落 false；`ResetForTests` 重置；仅值变化时触发既有 `Changed`（界面据此重排）。不写任何核心对象。
2. **Core 纯文本脱敏**：`Core/Sharing/ShareSafeText.cs` 提供 `Sanitize(string?)` / `ContainsInternal(string?)`，把 `V6-nn`、`nf-*`、`nf://...`、带标签的 digest、32+ 位 hex 摘要、`NF-...-nnn` 错误码、常见对象 id 前缀（`po_`/`aip_`/...）、`ABI x.y` 与本机绝对路径替换为 `〔已隐去〕`；普通文本原样返回，幂等；纯逻辑、不依赖 WinUI / JSON DOM。
3. **Core 页面策略（fail-closed 白名单）**：`Core/Sharing/ScreenshotPolicy.cs` 的 `ShareSafePageKeys` 仅 `ImportPage`（主页）、`OrdersPage`、`EditorPage`、`ReaderPage`、`OutlinePage`、`BlocksPage`；未知页面一律 false（遮罩）。未进白名单的页面（装配视图、订单详情、设置、交付、资料库、导出、Workbench、所有 V6 证据页…）在截图模式下整页遮罩。
4. **壳层开关 + 状态可见**：`MainWindow.xaml` 的 ShellBar 右侧（HelpLink 之后）加 `ScreenshotModeLink`（**HyperlinkButton**，不进 77 `<Button>` 基线）；导航栏 `ModeText` 下方加 `ScreenshotModeBadge`（开启时可见，黄字「截图模式 · 已隐藏证据与内部编号」）；`ContentHost` 第 2 行加 `ScreenshotPrivacyMask`（初始 Collapsed，`RequestedTheme=Dark`，子项只有 `ScreenshotPrivacyPanel`，文案全在代码里构建，无 XAML 静态文本 / Button / x:Uid 增量）。
5. **壳层行为（`MainWindow.Screenshot.cs`，新 partial）**：`ApplyScreenshotMode()` 在 `ApplyMode`（包含 settings Changed 回调）和 `OnContentFrameNavigated` 调用：
   - 开启时隐藏 `VersionText`、`ExpertWorkbenchToggle` 与主导航代码生成的「专家工作台」按钮（`AppNavigation.ExpertWorkbenchId`），关闭覆盖层；
   - `RenderModeText` 在截图模式只显示 `Expert 模式`，不追加 ABI 后缀与 activation notice（普通模式保持原样；`ModeText.Text` 仍唯一写入点）；
   - `RenderActionHistory` 的 `ActionStatusText`（含 Target 路径）经 `ShareSafeText.Sanitize` 脱敏；
   - 非白名单页：`ContentFrame.Visibility = Collapsed` + 遮罩显示；遮罩内容（标题/解释/「退出截图模式，恢复此页」链接）代码构建；退出后恢复可见。
6. **Orders 列表 ShareSafe 派生**（typed view-model，未回退 JSON）：
   - `OrderListPresentation.Card(row, now, bool shareSafe = false)`：shareSafe 时副标题去掉 `· rN` 修订号（归档只显示「已归档」）、已交付动作「查看证据」→「打开」、`AddressText`（`nf://order/po_...`）置空；标题/状态徽标/进度/下一步人话/更新时间保留；
   - `OrderListViewModel.ShareSafe` + `SetShareSafe(bool)`：只重算 `DisplayRows` 派生；`Rows` 完整快照、搜索/筛选/排序偏好不变；
   - `OrdersPage.Screenshot.cs`（新 partial）：订阅 `AppSettings.Changed`（Loaded 订阅 / Unloaded 退订）；截图模式隐藏 `AddressRow`（`nf://` 地址输入整行）、`AddressOpenStatusText`、`FromGoalToggleButton` 与 `FromGoalPanel`（V6-06 / nf-md-spec / digest 等，退出恢复进入前的展开态）；列表状态/无效文件文本经 `ShareSafeText.Sanitize`，核心未就绪直写状态也走 `ShowStatus` 脱敏；VM 原值不改；
   - `OrdersPage.xaml` 仅给地址行 StackPanel 加 `x:Name="AddressRow"`（不加 x:Uid / 文本 / Button）；`OrdersPage.xaml.cs` 构造行同行追加 `AttachScreenshotMode();`、`ApplyList` 改调 `ApplyScreenshotToList(vm)`，真实行数 150→149（用 builtin open 计量，绕开 conftest 的历史 test view）。
7. **测试 / 门**：新增 `Core.Tests/ScreenshotModeTests.cs`（文本脱敏、白名单 fail-closed、settings 默认/持久化/坏文件/事件/共存偏好、Orders ShareSafe 派生与恢复）并在 `Program.cs` HelpUxTests 之后注册；新增 `app/tests/test_windows_ux_p2_screenshot.py` 6 条静态合同（壳层无 Page/Button 基线移动、Core 合同、壳层接线、白名单页静态无内部术语、Orders 隐藏子树覆盖其内部术语、typed VM ShareSafe 派生）。

## 触及文件

| 状态 | 文件 | 说明 |
|---|---|---|
| A | `app/windows/src/NFStudio.App.Core/Sharing/ShareSafeText.cs` | 展示层脱敏纯逻辑 |
| A | `app/windows/src/NFStudio.App.Core/Sharing/ScreenshotPolicy.cs` | 6 页白名单 + fail-closed `IsShareSafe` |
| M | `app/windows/src/NFStudio.App.Core/AppSettings.cs` | `ScreenshotMode` 状态/持久化/事件；与 ux-theme 的 Appearance 偏好共存（保留了其字段） |
| M | `app/windows/src/NFStudio.App.Core/Domain/Orders/OrderListPresentation.cs` | `Card(..., bool shareSafe=false)` 展示派生 |
| M | `app/windows/src/NFStudio.App.Core/Domain/Orders/OrderListViewModel.cs` | `ShareSafe` / `SetShareSafe` |
| A | `app/windows/src/NFStudio.App/MainWindow.Screenshot.cs` | 壳层开关/遮罩/文案 |
| M | `app/windows/src/NFStudio.App/MainWindow.xaml` | `ScreenshotModeLink`、`ScreenshotModeBadge`、`ScreenshotPrivacyMask` + `ScreenshotPrivacyPanel` |
| M | `app/windows/src/NFStudio.App/MainWindow.xaml.cs` | `ApplyMode` 调 `ApplyScreenshotMode()`；`RenderModeText` 隐藏 ABI/notice（截图模式） |
| M | `app/windows/src/NFStudio.App/MainWindow.Navigation.cs` | `OnContentFrameNavigated` 调 `ApplyScreenshotMode()` |
| M | `app/windows/src/NFStudio.App/MainWindow.ActionHistory.cs` | `ActionStatusText` 截图模式脱敏 |
| A | `app/windows/src/NFStudio.App/Pages/OrdersPage.Screenshot.cs` | 地址行/目标倒推隐藏 + 列表视图脱敏 |
| M | `app/windows/src/NFStudio.App/Pages/OrdersPage.xaml` | 仅加 `x:Name="AddressRow"` |
| M | `app/windows/src/NFStudio.App/Pages/OrdersPage.xaml.cs` | 同行接线、`ApplyList` 调 `ApplyScreenshotToList`（149 行） |
| A | `app/windows/tests/NFStudio.App.Core.Tests/ScreenshotModeTests.cs` | Core 纯逻辑测试 |
| M | `app/windows/tests/NFStudio.App.Core.Tests/Program.cs` | 注册 `ScreenshotModeTests.Run(Check);` |
| A | `app/tests/test_windows_ux_p2_screenshot.py` | 6 条静态合同门 |
| A | `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/ux-p2-share-*.{log,txt,ps1}` | 验证证据 |
| A | 本文件 | 报告 |

## 验证证据（最终代码）

| 项 | 结果 |
|---|---|
| VS 2022 Community MSBuild（`NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal`），**隔离输出** `-p:OutDir=D:\NinFenz\ux-p2-share-out\` | **exit 0**；日志 `ux-p2-share-msbuild-altout.log` 中 ` error ` / ` warning ` 行数 **0**；产出 `NFStudio.CoreClient` / `NFStudio.App.Core` / `NFStudio.App`。 |
| 默认输出（`bin\x64\Release\...`）的最终两次重试 | 被并发会话另一个 `NFStudio.App.exe`（例如 PID 27344/23116）锁定 DLL → MSB3026/MSB3027 **文件占用**（不是编译错误）；未杀别人进程，故最终代码用隔离 OutDir 构建取证；日志 `ux-p2-share-msbuild.log` 保留该锁冲突。 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0**，PASS（含新增 `ScreenshotModeTests`）；日志 `ux-p2-share-core-tests.log`。 |
| `python scripts/windows_internal_quality_ratchet.py --check` | **ok（20 metrics <= baseline）**；日志 `ux-p2-share-ratchet.log`。 |
| `python scripts/windows_i18n_lint.py --json` | **ok:true**；xaml_untagged 0；cjk_code_literals **2623** = baseline 2623；日志 `ux-p2-share-i18n-lint.log`。 |
| 相关静态门（new p2_screenshot + ux_shell/p2_help/terms/design_gates/states/home/a11y/responsive/i18n/undo + i18n_resources/i18n_lint/xaml_wellformed/orders_typed_view/quality_ratchet/internal_quality_ratchet/v6_pages/v6_page_behaviors） | **113 passed**；日志 `ux-p2-share-related-gates.log`（其中 new p2_screenshot 6 passed）。 |
| 全量 Windows 静态门 `app/tests/test_windows_*.py` | **234 passed, 1 failed**；唯一失败 `test_windows_gates_freshness.py::test_gates_freshness_green_blocking`：GATES/SELF_AUDIT 的 head `a119481…` ≠ 当前 git HEAD `37bafac…`（本批未触碰这两份台账，按约束不改）；日志 `ux-p2-share-all-windows-static.log`。（含本批新增 p2_screenshot 的 6 条） |

### UIA 运行时实测（隔离构建输出 exe，Windows PowerShell + UIAutomation）

- 脚本：`logs/ux-p2-share-runtime-probe.ps1`（UTF-8 BOM；临时数据根 `D:\NinFenz\ux-p2-share-probe-data`，探针结束清理；`NFSTUDIO_HOME` 指向它，`NF_CORE_DLL=app/core/target/release/nf_app_core.dll`）。
- 结果：`logs/ux-p2-share-runtime-probe-result.txt`，全部关键行 true：
  - `before_version_visible=True`、`before_mode_has_abi=True`（`before_mode_name=Expert 模式；核心 ABI nf-app-core/1`）、`before_expert_toggle=True`、`before_badge_absent=True`、`before_link_name=开启截图模式：隐藏证据与内部编号，便于分享截图`；
  - 点击开关后：`toggle_on_invoked=True`、`after_link_name=退出截图模式：恢复显示证据与内部编号`、`after_home_still_visible=True`、`after_settings_screenshot=True`（settings.json 持久化）；打开导航抽屉后 `on_badge_present=True`、`on_version_hidden=True`、`on_mode_no_abi=True`（`on_mode_name=Expert 模式`）、`on_expert_toggle_hidden=True`；
  - 打开导航抽屉点「生产单」：`orders_nav_invoked=True`、`orders_visible=True`、`orders_address_hidden=True`（AddressBox 不在 UIA 树）、`orders_goal_hidden=True`（FromGoalToggleButton 不在 UIA 树）、`orders_search_visible=True`；
  - 抽屉点「工作台」（非白名单）：`workbench_nav_invoked=True`、`mask_title=True`、`mask_body=True`、`mask_exit_link=True`、`masked_content_absent=True`（WorkspaceTitle 不在 UIA 树）；
  - 点遮罩内「退出截图模式，恢复此页」：`mask_exit_invoked=True`、`after_exit_mask_gone=True`、`after_exit_content_visible=True`、`after_exit_settings_screenshot=False`；再开抽屉 `after_exit_version_visible=True`、`after_exit_expert_toggle=True`、`after_exit_mode_has_abi=True`、`after_exit_badge_absent_open=True`。

## 设计偏差 / 残留（如实）

1. **是整页遮罩，不是逐元素隐藏所有证据**：非白名单页面在截图模式直接折叠 `ContentFrame` + 显示遮罩，退出后原页状态恢复；它不改变页面内部逻辑，也意味着截图模式下这些页不能边看边编辑/截图（需要退出模式）。对 82 页逐一做证据面板级隐藏不在本批安全范围内（残留）。
2. **白名单较窄且是静态结论**：仅 6 页可截图（Home / Orders / Editor / Reader / Outline / Blocks）。Settings、Delivery、Library、Export 因为运行时显示 Core 路径/ABI/data root/摘要前缀（`SettingsPage` 的 Core/ABI、`DeliveryPage` 的 DefaultRoot/RootBox、`LibraryPage` 的 RootText、`ExportPage` 的 Sha256 前 12 位）已从白名单剔除 → 截图模式下被遮罩。白名单页动态用户内容（用户导入的文件路径、用户自己写的文字）没有逐项扫描；例如 Home 的 `PathBox` 在选择本地文件后会显示绝对路径，Home 排队项 Tooltip 带 `item.Path`（非点击不显示）。
3. **Orders 隐藏范围**：截图模式隐藏整个 `AddressRow` 和「从目标倒推」子面板（含标题/说明/所有子控件），`FromGoalToggleButton.Content` 里 V6-06 文案随之不可见；退出恢复进入前的展开状态。列表卡片只去掉修订号/「证据」动作/nf 地址；搜索仍按标题/id/地址匹配（搜索结果文本不显示 id），`ListSummaryText`/空态说明等静态文案中的 `draft` 等词未改（非 V6/nf/digest）。`StatusText`/`InvalidText` 与 `ShowStatus` 已按截图模式做 `ShareSafeText` 脱敏。
4. **壳层仍可能展示的内容**：`ShellContextText` 是用户语言页名、`RecentPanel` 是页名、`ShellSaveText` 仅保存态（「已保存」等）、`StartupBanner`（启动/数据根提示）未在截图模式隐藏或脱敏；若启动横幅含数据根路径，仍可能在截图出现（残留）。`ActionStatusText` 已脱敏（路径/编号/错误码）。
5. **持久化与发现性**：截图模式是持久化偏好（重启仍开，默认关），所以不是一次性的；宽窗/抽屉打开时导航栏有黄色 badge，窄窗抽屉关闭时只有 ShellBar 链接文案变为「退出截图模式」。切换入口只加在 ShellBar（SettingsPage 被遮罩，未加页内开关）；新文案是中文硬编码（MainWindow.xaml / MainWindow.Screenshot.cs / Core 文案），未接入 Localization 英文翻译 / .resw（不新增 x:Uid 基线）；英文界面下这批文案仍是中文。
6. **视觉/截图未实测**：没有做真实像素截图或对比度/布局溢出审计；badge 原先放在 ShellBar 右侧但为避免窄窗工具栏过挤，最终移到导航栏 `ModeText` 下方（宽窗/抽屉打开可见）。UIA 只验证了控件可达性、隐藏/恢复、文案与 settings。
7. **并发风险**：共享文件 Concurrent 编辑由 ux-theme / ux-illustration 同时进行（AppSettings 的 Theme/Density/...、MainWindow.xaml 的导航 StackPanel x:Name、SettingsPage.xaml/cs、Program.cs 等）；本批改动按定点 patch 保留其内容，最终相关门/全量静态门通过。`ux-p2-share-out/` 是本批验证用的隔离输出目录（构建产物，不是源文件）。
8. **未改**：没有改 baseline/threshold/GATES/SELF_AUDIT/conftest/tests list；未 commit/reset；未新增 Page/XAML Button/x:Uid。`gates_freshness` 的 1 failed 是 HEAD/台账陈旧（其他会话使 HEAD 前进），不属于本批。

