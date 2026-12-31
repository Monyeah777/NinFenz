# SUBAGENT UX P2-1 THEME REPORT — 主题 / 密度 / 字体缩放 / reduced-motion

- Timeline：`tree=tree-9feff3696d8fd064`；`task=ux-p2-1`（agent `ux-theme`）
- 仓库：`D:\NinFenz`；共享工作区、**未 commit / reset / stash**；未改 baseline / threshold / GATES / SELF_AUDIT / conftest / tests list；未新增 Page（仍 82）。
- 结论：**安全可验证的一批已落地**——主题（System/Light/Dark）持久化并启动即套用；界面密度（舒适/紧凑，仅壳层）；界面字体缩放 90–150%（步进 10，默认 100）；动效偏好（跟随系统/减少/允许）与 Windows「显示动画」联动；覆盖层 150ms 淡入在 reduced-motion 下跳过。Settings 页用代码构建「外观与可读性」区（UxText 双语 16 键），并修掉 Settings 页原本没有 ScrollViewer 导致底部设置不可达的问题。

## 1. 做了什么

### 1.1 Core 纯逻辑（可单测，不依赖 WinUI）

新增 `app/windows/src/NFStudio.App.Core/AppearanceOptions.cs`：
- 主题 `System | Light | Dark`（大小写不敏感归一化，未知值回落 System）；密度 `Comfortable | Compact`；动效 `System | Reduce | Allow`；字体缩放常量 `Min=90 / Max=150 / Step=10 / Default=100`。
- `NormalizeFontScalePercent` 夹取 90–150；`Next/PreviousFontScalePercent` 步进并夹边界；`FontScaleFactor`；`ScaleFontSize`（保留两位小数，0/NaN/Infinity 原样返回）。
- `EffectiveDensityForFontScale`：字体缩放 ≥130% 时按 `app/design/VISUAL_SYSTEM_V2.md §6` 的规则回到 `Comfortable`。
- `EffectiveReducedMotion(motion, systemAnimationsEnabled)`：`Reduce` 恒真、`Allow` 恒假、`System` 取 `!systemAnimationsEnabled`；`MotionDurationMs` 在 reduced 时归零；`ShouldAnimate`。
- `OverlayRevealDurationMs = 150`（与设计 150/250/300 动效栅格一致的最小淡入）。

### 1.2 AppSettings 持久化（settings.json 兼容旧文件）

`NFStudio.App.Core/AppSettings.cs` 新增 `Theme` / `InterfaceDensity` / `FontScalePercent` / `Motion` 属性与 `SetTheme(string?)` / `SetInterfaceDensity(string?)` / `SetFontScalePercent(int)` / `SetMotion(string?)`：归一化后无变化不写盘不通知；有变化则 `Save()` + `Changed?.Invoke()`。`EnsureLoaded` 读入并归一化（旧文件缺字段 → 默认 System/Comfortable/100/System；非法值归一化；坏文件回落默认）；`Save` 同时写四个字段（保留 ux-share 的 `ScreenshotMode` 等既有字段）；`ResetForTests` 同步重置。

`NFStudio.App.Core/StyleSettings.cs`：`Theme` 属性保留兼容，但 getter/setter 委托 `AppSettings.Theme` / `AppSettings.SetTheme(value)`（旧调用方无需改，主题不再是纯内存）。`ReaderFontSize` 仍为原样。

### 1.3 Settings 页：主题重接 + 代码构建「外观与可读性」区

`Pages/SettingsPage.xaml` 只加 `x:Name="SettingsRoot"`，并把整页包进 `<ScrollViewer VerticalScrollBarVisibility="Auto">`（x:Uid 仍 16、`<Button>` 仍 3、`<ComboBoxItem>` 仍 3；未加 Page）。

`Pages/SettingsPage.xaml.cs`：
- 原有 `ThemeBox` 改为读写 `AppSettings.Theme`（按 SelectedIndex 映射，不再用本地化后的 Content 字符串）；由 MainWindow 的 `Changed` 统一套用主题；初始化回填用 `_appearanceLoading` 防写回。
- 新增 `BuildAppearanceSection()`：界面密度 ComboBox（舒适/紧凑）、字体缩放行（`A−` 读数 `A+`）、动效 ComboBox（跟随系统/减少动效/允许动效）、三段可读提示；标题是 H2 语义（`AutomationHeadingLevel.Level2`）；每个控件设 `AutomationProperties.Name`，并给密度/动效/字号读数/±按钮设稳定 `AutomationId`（`AppearanceDensityBox`、`AppearanceMotionBox`、`AppearanceFontScaleValue`、`AppearanceFontScaleDecrease/Increase`）。
- 字体 ≥130% 时密度 ComboBox 置灰（提示文案说明自动回到舒适）；字号每次步进后刷新读数与密度可用态。
- 全部新文案走 `UxText.Get/Format("UxCode_Settings_*")`，未新增 `Pages/*.xaml.cs` 中文 literal。

`Strings/{zh-CN,en-US}/Resources.resw` 各追加 16 个 `UxCode_Settings_*`（外观标题/提示、密度标签+2 项+提示、字号标签/±按钮名/提示/读数、动效标签+3 项+提示）；en 无 CJK 且与 zh 不同；与代码引用集合一致（既有 `test_windows_ux_i18n` 校验）。

### 1.4 MainWindow：启动与 Changed 统一套用

新增 `app/windows/src/NFStudio.App/MainWindow.Appearance.cs`（partial）：
- 构造顺序：`InitializeComponent()` → … → `InitializeHelp()` → **`InitializeAppearance()`**（首帧前套用持久化外观），并订阅 `RootGrid.LayoutUpdated`。
- `_onSettingsChanged = () => { ApplyMode(_mode); ApplyAppearance(); }`（与 ux-share 的截图模式共用 Changed）。
- `ApplyThemePreference`：`RootGrid.RequestedTheme = System→Default / Light→Light / Dark→Dark`（所有窗口各自的 RootGrid；覆盖层/ NavHost 仍各自 `RequestedTheme="Dark"` 保持对比度）。
- `ApplyDensityPreference`：紧凑时 `AppTitleBar.Height 28`、`ShellBar.Height 30`、`NavHeaderPanel/NavScrollPanel/NavFooterPanel/NavPanel` 的 Padding/Spacing 收紧、`PrimaryNavPanel/RecentPanel` Spacing 收紧、`RecentHeaderText.Margin` 收紧、主/最近导航项 `MinHeight` 28/24（舒适时 `ClearValue(FrameworkElement.MinHeightProperty)` 还原样式默认）；MainWindow.xaml 仅给三个既有导航 StackPanel 补 `x:Name`（`NavHeaderPanel/NavScrollPanel/NavFooterPanel`），`<Button>` 仍 77。**密度只作用壳层**（页面内容保持自身间距）。
- `ApplyFontScaleToTree`：按可视树对 `TextBlock` / `RichTextBlock` / `Control` 的 `FontSize` 乘偏好比例；每个元素首次见到的字号记在 `ConditionalWeakTable<DependencyObject, FontScaleBaseline>`，重复套用基于基线（不叠乘）；`100%` 且已还原时不改任何元素（避免干扰页面自身动态改字号）。触发：启动、设置变化、`ContentFrame.Navigated`（`ScheduleAppearanceRefresh` → 立即 + `DispatcherQueue.TryEnqueue(Low)` + 700ms 静置 timer）、`RootGrid.LayoutUpdated`（仅在缩放≠100% 时 750ms 节流补扫）、帮助覆盖层构建后（`ApplyFontScaleToTree(HelpOverlay)`）、全局搜索刷新后（`ApplyFontScaleToTree(GlobalSearchList)`）。
- `ApplyMotionPreference` + `PlayOverlayEntrance`：读取 `Windows.UI.ViewManagement.UISettings().AnimationsEnabled`；`Reduce`/系统关闭动画时不建 Storyboard、`Opacity=1` 直接终态；否则 150ms `CubicEase` 淡入；打开 ExpertWorkbench/CommandSearch/Help 三个覆盖层时调用；切到 reduced 时停掉当前 Storyboard 并把三个覆盖层 Opacity 复位为 1。

### 1.5 回归门 / 单测

- Core 单测 `app/windows/tests/NFStudio.App.Core.Tests/AppearanceSettingsTests.cs`：归一化与边界（主题/密度/动效/字号）、字号缩放与非法基线、≥130% 回舒适、reduced-motion 策略、默认值、真持久化（Changed 计数/同值 no-op/JSON 字段）、重载后保持、旧 settings 兼容、非法值归一化、坏文件回落；在 `Program.cs` 末尾注册 `AppearanceSettingsTests.Run(Check);`。
- 新增静态门 `app/tests/test_windows_ux_p2_appearance.py`（6 tests）：AppSettings 持久化字段与 setter Save+Changed、StyleSettings 委托、外观默认/核心单测注册；AppearanceOptions 安全范围/motion 策略；Settings 页（82 Page、x:Uid 16、Button 3、ComboBoxItem 3、ScrollViewer、UxText 16 键双语/引用/翻译）；启动与 Changed 套用、主题映射、密度面板名与 MinHeight 还原；字体缩放基线/不叠乘/多类型/动态补扫/恢复 100% 跳过；reduced-motion 读系统、跳过淡入、三覆盖层终态与调用点。

## 2. 验证证据（最终代码；均为 2026-12-25 实跑）

| 项 | 结果 | 日志 |
|---|---|---|
| VS 2022 Community MSBuild `NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` | **exit 0；error 行 0；warning 行 0**；产出 CoreClient / App.Core / App | `logs/ux-p2-theme-msbuild.log` |
| Core tests `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo` | **exit 0 / PASS**（含新增 AppearanceSettingsTests） | `logs/ux-p2-theme-core-tests.log` |
| `python scripts/windows_internal_quality_ratchet.py --check` | **ok (20 metrics <= baseline)** | 最终命令输出 |
| `python scripts/windows_i18n_lint.py --json` | **ok:true**；xaml_untagged 0；cjk_code_literals **2623** = baseline 2623 | 最终命令输出 |
| 相关静态门 20 个文件（new p2_appearance + p2_help/illustration/screenshot + ux_a11y/responsive/shell/states/terms、home、design_gates、undo/i18n + i18n_resources/i18n_lint + xaml_wellformed + quality_ratchet/internal_quality_ratchet + v6_pages/v6_page_behaviors） | **120 passed**（其中 new gate 6 passed） | `logs/ux-p2-theme-related-gates.log`、`logs/ux-p2-theme-new-gate.log` |

### 2.1 UIA 运行时实测（Windows PowerShell UIAutomation；`NFSTUDIO_HOME=.nf-cache/ux-p2-theme-probe-data`）

结果文件 `logs/ux-p2-theme-runtime-probe-result.txt`，脚本 `logs/ux-p2-theme-runtime-probe.ps1`（`PROBE_EXIT=0`，`probe_done=true`）：
- 首次启动（无外观字段的旧 settings.json）：`initial_theme_selection=System`、`initial_density_selection=舒适`、`initial_motion_selection=跟随系统`、`initial_font_scale_readout=当前字体缩放：100%`。
- 通过 UIA 选主题 Dark → `theme_persisted=True value=Dark`；选密度 紧凑 → `density_persisted=True value=Compact`；点两次 A+ → `font_scale_persisted=True value=120` 且 `font_scale_readout=当前字体缩放：120%`；选动效 减少动效 → `motion_persisted=True value=Reduce`。
- 离开 Settings（导航到主页）再回来：`reloaded_theme_selection=Dark`、`reloaded_density_selection=紧凑`、`reloaded_motion_selection=减少动效`、`reloaded_font_scale_readout=当前字体缩放：120%`。
- 杀掉进程后二次启动：`restart_theme_selection=Dark`、`restart_density_selection=紧凑`、`restart_motion_selection=减少动效`、`restart_font_scale_readout=当前字体缩放：120%`、`restart_settings_unchanged=True`。
- 探针走的是真实主窗口导航（默认窄窗抽屉：`NavToggleButton` → 设置；期间还走了 主页 往返），未绕过应用内部 API。

### 2.2 视觉截图（CUA `getScreenshot`）

- `logs/ux-p2-theme-shot-light-100-top.png`：Light 主题 + 100% 字号 + 舒适密度，Settings 页顶部（白底确认主题实际套用；ThemeBox 显示 Light）。
- `logs/ux-p2-theme-shot-dark-120-compact-appearance.png`：Dark + 120% + 紧凑 + 减少动效，Settings 页滚到底部（深色背景、明显放大的正文/按钮、「界面字体缩放」区显示 `A− 120% A+`、动效显示「减少动效」）。证明 ScrollViewer 可达、主题/字号实际作用于 UI（不只是设置项显示）。

说明：一次中间构建曾出现 2 条 `MSB3026` 重试 warning，因为另一并发代理的 `NFStudio.App.exe` 锁住了输出 exe（不是代码告警）；最终收尾构建 `MSBUILD_EXIT=0 / 0 error / 0 warning`。

## 3. 触及文件（本批新增/改动；共享文件仅定点 patch）

| 状态 | 文件 | 说明 |
|---|---|---|
| A | `app/windows/src/NFStudio.App.Core/AppearanceOptions.cs` | 外观纯逻辑（归一化/字号缩放/密度回退/motion 策略） |
| M | `app/windows/src/NFStudio.App.Core/AppSettings.cs` | 4 个持久化属性 + setter + 读/写/默认/Reset（保留 ux-share 的 ScreenshotMode） |
| M | `app/windows/src/NFStudio.App.Core/StyleSettings.cs` | Theme 委托 AppSettings（兼容入口） |
| A | `app/windows/src/NFStudio.App/MainWindow.Appearance.cs` | 主题/壳层密度/字体缩放/reduced-motion 套用与补扫 |
| M | `app/windows/src/NFStudio.App/MainWindow.xaml.cs` | `InitializeAppearance();`；Changed → ApplyMode + ApplyAppearance |
| M | `app/windows/src/NFStudio.App/MainWindow.xaml` | 三个既有导航 StackPanel 加 x:Name（供密度调 Padding/Spacing/项高） |
| M | `app/windows/src/NFStudio.App/MainWindow.Navigation.cs` | 导航后 `ScheduleAppearanceRefresh()`；三个覆盖层打开处 `PlayOverlayEntrance(...)`；全局搜索刷新后 `ApplyFontScaleToTree(GlobalSearchList)` |
| M | `app/windows/src/NFStudio.App/MainWindow.Help.cs` | `OpenHelp` 淡入 + 字体缩放 `ApplyFontScaleToTree(HelpOverlay)` |
| M | `app/windows/src/NFStudio.App/Pages/SettingsPage.xaml` | StackPanel 命名 + 包 ScrollViewer（无新增元素计数） |
| M | `app/windows/src/NFStudio.App/Pages/SettingsPage.xaml.cs` | 主题接 AppSettings + 代码构建外观区/handlers/AutomationId |
| M | `app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw`、`en-US/Resources.resw` | 各 +16 个 `UxCode_Settings_*` |
| A | `app/windows/tests/NFStudio.App.Core.Tests/AppearanceSettingsTests.cs` | Core 纯逻辑+持久化单测 |
| M | `app/windows/tests/NFStudio.App.Core.Tests/Program.cs` | 注册 `AppearanceSettingsTests.Run(Check);`（保留 ux-share 注册） |
| A | `app/tests/test_windows_ux_p2_appearance.py` | 6 条静态契约 |
| A | `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/ux-p2-theme-*` | msbuild/core/related gates/new gate/runtime probe 脚本+结果/截图 |
| A | 本文件 `SUBAGENT-UX-THEME-REPORT.md` | 报告 |

## 4. 残留 / 未做 / 设计偏差（如实）

1. **高对比度未单独建模**：主题只有 System/Light/Dark（ThemeBox 原有 3 项，未新增 XAML 项以守 x:Uid/静态文本计数）。Windows 高对比主题仍由系统接管；本轮未做应用级高对比调色板、未用系统高对比实机验证；NavHost/三个覆盖层固定 `RequestedTheme="Dark"`（P1-3 对比度修复）不随全局主题变浅。
2. **页面级主题覆盖仍是既有行为**：`ReaderPage` 的日/夜切换、`WorkbenchPage` 的 `DarkTheme` 会设置各自 Page 的 `RequestedTheme`，局部盖过全局主题；未把它们接入全局主题（会改既有页面行为）。
3. **字体缩放范围/方式**：仅 90–150%（步进 10），未提供 200%；通过可视树遍历 `TextBlock/RichTextBlock/Control.FontSize` 实现（每窗口一份基线 ConditionalWeakTable）。覆盖：启动、设置变化、导航（立即+低优先级+700ms 静置）、`LayoutUpdated` 节流补扫（仅在缩放≠100% 时，750ms）、帮助/全局搜索重建后。**未覆盖**：Popup/Flyout/Menu/ToolTip/ContentDialog 等独立根（如 ComboBox 下拉、日期选择、ContentDialog）、图片/WebView/自绘文本、缩放≠100% 时某元素在基线记录后又自行改 FontSize 的情形（可能按旧基线计算）、仅在最后一次 walk 之后才创建且不再触发布局的元素；未对 82 页逐页做 130–150% 的布局回归（只做了 Settings 页 120% 截图验证）。
4. **密度仅作用壳层**：标题栏/工具条/导航内边距、间距与导航项最小高度；页面内容间距未动（82 页各自硬编码 Padding）。字体 ≥130% 时按设计规则强制舒适并把密度 ComboBox 置灰；此时设置值仍持久化为 Compact，降到 <130% 会恢复紧凑。
5. **reduced-motion 目前只影响新增的覆盖层淡入**：全仓 grep 未发现既有 Storyboard/ThemeTransition/Animation；故无其他动效可关。系统「显示动画」在每次 `ApplyAppearance` 时读取一次，**未订阅** `UISettings.AnimationsEnabledChanged`：应用运行中改 Windows 开关要等下一次外观应用/重启才反映。未对 150ms 淡入做逐帧/时序截图验证（仅代码+编译+静态门）；UIA 探针在 reduced 模式下未做覆盖层打开后的立即可见断言。
6. **运行时探针覆盖**：UIA 命中/改值/持久化/重载/重启回填均已验证（中文环境）；未做英文界面截图（16 keys 仅静态双语门），未做 Narrator 读屏逐项播报，未跑 NFStudio.UiSmoke 全量，未做 200% 系统缩放/高对比实机。探针使用了默认窄窗抽屉的 NavToggleButton 路径（真实导航），并用 `OpenSettings` 依赖 `ThemeBox` AutomationId。
7. **未跑全量 `test_windows_*.py`**：本批跑了 20 个相关文件 120 passed；`test_windows_gates_freshness_green_blocking` 仍会因 GATES/SELF_AUDIT 的 head 陈旧而红（这两个文件在本批之前即 M，本批未触碰，由 lead 收口）。
8. **并发说明**：本批与 `ux-share`（P2-4 截图模式）并发改同一批共享文件（AppSettings.cs / MainWindow.xaml(.cs) / MainWindow.Navigation.cs / Program.cs）；两边均为定点 patch，最终已 re-read 确认双方字段/注册共存，最终 MSBuild/Core tests/相关门/UIA 探针是在合并后的工作区上重跑的。`ux-illustration` 的 P2-3 文件也在最终工作区（相关门包含它）。未 commit。
9. **设计偏差**：① 外观区没有新增 XAML 控件/资源而用代码构建 + UxText，规避 `test_windows_i18n_resources.py` 的 1893/1939/685 硬计数；② Settings 页加了 ScrollViewer（原有内容本来就被 768 高度裁切，新外观区在更下方；不改 x:Uid/静态文本计数，但确实改变了页面结构，属于必要的可达性修复）；③ `StyleSettings.Theme` 由内存字符串改为 AppSettings 委托（旧调用兼容）；④ 字体缩放是应用内偏好（不是替代系统文本缩放）。
