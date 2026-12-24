# SUBAGENT UX A11Y REPORT · UX P1-3 无障碍

- Timeline: `tree=tree-9feff3696d8fd064`，`task=ux-p1-3`（agent `ux-a11y`）
- 仓库：`D:\NinFenz`；**未 commit / reset / stash**；未改 baseline/threshold/GATES/SELF_AUDIT/conftest/tests list/resw 键集合；未改任何 `test_windows_*.py` 既有门。
- 约束：不重写全页（82 页只加/改 XAML 属性；唯一 code-behind 行为改动是 `FormPreviewPage` 动态分页按钮的 TabIndex 与 `MainWindow` 两个自绘覆盖层的焦点陷阱）。
- 结论：**静态可验证的一批已落地并通过**；真实读屏器/键盘实机与 UiSmoke 未跑，残留见 §4。

## 1. 做了什么

### 1.1 审计（修前 → 修后，均由 `git show HEAD:` 对照实测）

| 指标 | 修前 | 修后 |
|---|---:|---:|
| 页面数 | 82 | 82 |
| 有真实 H1（`HeadingLevel=Level1` 且是 `TitleTextBlockStyle` PageHeader）的页 | 3 | **82/82（每页恰好 1 个）** |
| `HeadingLevel` 出现数 | Level1=3，Level2=3 | **Level1=82，Level2=239（共 321）** |
| 有真实 H2 的页 | 1 | 54 |
| 有显式 TabIndex 的页 / 交互控件 | 27 页；3 页跳序 + 6 页混合缺项 | **27 页；566 个交互控件全部唯一、非负、随文档序严格递增** |
| 动态 `TabIndex` 撞号 | `FormPreviewPage` 分页按钮固定 `11`，与静态 `SourceList=11` 撞 | 改为 `15 + pageNavIndex++`（静态最大 14 之后，逐按钮唯一） |
| Pages 内 `AutomationProperties.Name` 数 | 1600 | **1651（+51）** |
| 无 Name/Content/Header 的交互控件 | 53（51 个纯静态缺失 + 2 个代码赋值） | **2**（仅剩代码赋值的 `ContinueButton`/`EmptyStateCta`，门认可） |
| Workbench 调色板文本对 AA | 已有 7 对通过 | 7 对 × Light/Dark 全通过；最低 4.96:1（Dark `WbSecondary/WbSurfaceVariant`） |
| 主窗壳层硬编码文本对 | 标题/位置文字通过；**NavHost 浅色主题下主题文字刷落到 #111820 深底（约 2.71:1）** | 通过；`NavHost` 加 `RequestedTheme="Dark"`（与既有深底一致） |

### 1.2 真实 H1→H2（读屏语义）

- 79 个原先只有 `TitleTextBlockStyle`、没有 `HeadingLevel` 的页头补 `AutomationProperties.HeadingLevel="Level1"` → 82/82 页有真实 H1（Reader/Workbench/AssemblyView 原有保留）。
- 229 个 `FontWeight="Bold"` 的静态小节标题（`x:Uid` 或静态 Text；**排除** `AutomationProperties.LiveSetting` 状态行 2 个和空动态 `ChoiceText`）与 7 个 `SubtitleTextBlockStyle` 标题补 `HeadingLevel="Level2"`。
- 未把任何按钮/状态行/纯视觉装饰标成标题；H3+ 本轮未加（残留）。

### 1.3 全 Tab 顺序（静态）

修复 9 页（只改 `TabIndex` 属性，交互控件按文档序重排为 0..N-1，并无重复）：`AssemblyViewPage`、`ContextPage`、`MyActionsPage`、`OfflineTaskPackagePage`、`ProtectionLockPage`、`RecordingPage`、`SlotTasksPage`、`StartPage`、`TaskCenterPage`。

- 典型跳序：`ContextPage` 的 TaskJson/RefsJson（原 4/5）排在 6..9 之后；`OfflineTaskPackagePage` 的 `RunIdBox` 原 27 夹在 7 与 8 之间；`SlotTasksPage` 的 15..17 排在 5 之前。
- 补 `TabIndex`：`AssemblyViewPage.ActionTemplateText`、`MyActions/ProtectionLock/TaskCenter.HelpButton`、`RecordingPage.ReplayList`、`StartPage.BlockerList`。
- `FormPreviewPage.xaml.cs`：`var pageNavIndex = 0;` + `TabIndex = 15 + pageNavIndex++`；静态 TabIndex 0..14 不动。
- 55 个没有显式 TabIndex 的页仍走 WinUI 默认文档序（残留 §4）。

### 1.4 焦点陷阱（自绘覆盖层）

- 纯 Core：新增 `app/windows/src/NFStudio.App.Core/AccessibilitySemantics.cs` → `FocusTrapPolicy`（`ShouldWrap`/`ShouldEnterScope`/`NextIndex` 回卷环）、`HeadingOutline`（不跳级/唯一 H1）、`WcagContrast`（sRGB 亮度 + 对比度比值）。
- `MainWindow.xaml`：`ExpertWorkbenchPanel` 与 `CommandSearchOverlay` 各加 `PreviewKeyDown="OnOverlayPreviewKeyDown"`（既有 `KeyDown` Esc 处理器保留）。
- `MainWindow.Navigation.cs`：`OnOverlayPreviewKeyDown` 在 Tab / Shift+Tab 时用 `FocusManager.FindNextFocusableElement` 预判下一焦点，`IsWithinScope` 判断是否仍在覆盖层；`FocusTrapPolicy.ShouldWrap/ShouldEnterScope` 决策；出界时 `FindFirstFocusableElement`/`FindLastFocusableElement` 回卷；`_overlayOpener` 记住来源，`CloseOverlays(restoreFocus: true)` 归还焦点（`IsLoaded && Visible` 才 Focus）。
- 保留既有 `private void CloseOverlays()`（无参）签名 → `test_windows_ux_responsive` 的旧断言仍绿；新增 `CloseOverlays(bool restoreFocus)` 重载，Esc/关闭按钮/Ctrl+K 切换/根 Esc 走归还；导航（`OnContentFrameNavigated`）走无参不抢焦点。
- **未动 `Modal` 语义**：当前源码没有名为 `Modal` 的控件；11 处平台 `ContentDialog` 一行未改（自带模态焦点圈）；drawer 仍非模态。

### 1.5 对比度审计（扩大）

- 保留并复跑 Workbench 7 对（Light/Dark），最低 4.96:1。
- 主窗壳层硬编码文本对：`White/#111820` = 17.87:1；`#C9D3DD/#111820` = 11.78:1；`NavToggleButton` White/`#111820` 通过。
- **修**：`NavHost` 加 `RequestedTheme="Dark"`。浅色主题下其 `ThemeResource` 次要文字（约 #5D5D5D）落在硬编码 #111820 上约 2.71:1，属真实 AA 违规；之前没有静态门覆盖。
- 新门扩展：硬编码深色背景若依赖主题前景刷且没有 `RequestedTheme=Dark` → 红；同元素 literal Foreground/Background 低于 4.5 → 红；覆盖 `MainWindow.xaml`/`App.xaml`/`Pages/*.xaml`/`Controls/*.xaml`。
- **非文本边框（仅记录、未加门槛）**：`#3A4552/#111820`=1.83、`#3A4552/#1F242B`=1.60；`WbOutlineVariant` 在 Light/Dark 三种表面上 1.07–1.92（均 <3:1 非文本 AA）。它们是分隔线/装饰性边框，不是文字面；是否提升为必须 3:1 需设计/审计裁定（§4）。

### 1.6 可访问名称（审计顺手补齐）

- 给 51 个交互控件补 `AutomationProperties.Name`（ListView 列表、Workbench 的 ComboBox/TextBox、StylePage `FontSlider`、两个无标签搜索框等）；全部是人话中文、未写内部术语。
- 剩 2 个由代码给名：`OrderDetailPage.ContinueButton`（`AutomationProperties.SetName(ContinueButton, text)`）、`OrdersPage.EmptyStateCta`（`EmptyStateCta.Content = vm.EmptyStateCtaText`）。新门认可 `SetName(Name,` 与 `Name.Content/Header =`。

### 1.7 新门 `app/tests/test_windows_ux_a11y.py`（8 条，含反例自测）

1. `test_every_page_has_exactly_one_real_h1`：82 页每页恰好 1 个 `TitleTextBlockStyle` 且恰好 1 个 `Level1`。
2. `test_section_headings_are_real_h2_and_outline_never_skips`：小节标题候选（≥230）必须 `Level2`；文档序首标题为 H1、不跳级、唯一 H1；H2 页面 ≥50（实测 54）。
3. `test_explicit_tabindex_is_complete_unique_and_follows_document_order`：声明 TabIndex 的页（≥27 页/≥540 控件）必须全交互控件都有、唯一、非负、严格递增。
4. `test_code_created_tabindex_does_not_collide_with_static_page_indices`：Pages 代码里 `TabIndex = <n> [+]` 的基值不得撞静态集合并须在静态最大值之后；钉住分页逐按钮不同。
5. `test_custom_overlays_trap_tab_and_restore_focus_to_the_opener`：两覆盖层 `PreviewKeyDown` + Esc 既有 handler；Navigation 接线 `FocusTrapPolicy`/`FocusManager`/`_overlay_opener`/`restoreFocus: true`；Responsive 根 Esc 归还；Core 纯策略存在；页面 ContentDialog 不被本 trap 改写。
6. `test_shell_and_workbench_palettes_meet_wcag_aa_text_contrast`：Workbench 7 对 × 2 主题 + 主窗壳层 3 对 ≥4.5；`NavHost`/两覆盖层 `RequestedTheme=Dark`；所有 XAML 深色面主题前景风险 + literal 前景/背景对。
7. `test_every_interactive_control_has_an_accessible_name_source`：全部交互控件（实测 1502）有 Name/Content/Header 或代码命名。
8. `test_a11y_gate_counterexamples_are_classified`：标题跳级/双 H1、混合/重复/逆序 TabIndex、LiveSetting 非标题、对比度值、命名来源、深色面规则的反例全红/干净样本放行。

### 1.8 Core 单测（新增）

- `app/windows/tests/NFStudio.App.Core.Tests/AccessibilityTests.cs`：`FocusTrapPolicy`（wrap/enter/环回卷/越界）、`HeadingOutline`（空/单 H1/合法 H1→H2→H3/跳级/双 H1/0 级）、`WcagContrast`（黑白 21:1、#777/#fff 4.478、壳层两对 AA、短 hex 拒绝）。
- `Program.cs` 在 `HomeUxTests.Run(Check)` 后加 `AccessibilityTests.Run(Check)`。

## 2. 验证证据（最终实跑，日志在 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/`）

| 项 | 结果 | 日志 |
|---|---|---|
| 新门 `python -m pytest app/tests/test_windows_ux_a11y.py -q` | **8 passed** | `ux-a11y-new-gate.log` |
| 相关门 15 个文件（a11y + ux_design_gates/terms/shell/states/responsive/home + i18n_resources/i18n_lint + quality_ratchet/internal_quality_ratchet + xaml_wellformed + v6_pages/v6_page_behaviors + docs_stats） | **83 passed** | `ux-a11y-relevant-gates.log` |
| 全部 `app/tests/test_windows_*.py` | **160 passed, 1 failed**；唯一失败 `test_windows_gates_freshness_green_blocking`（GATES/SELF_AUDIT.head=a1194815… 旧于 HEAD=86d6532f…；**这两个文件在本轮开始前就已是 M 状态，本轮未触碰**） | `ux-a11y-all-windows-gates.log` |
| Core tests：`dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release`（TEMP/TMP 指到仓库 `.ptc-tmp` 规避本机 %TEMP% 拒绝） | **PASS / exit 0**（含新增 `AccessibilityTests`） | `ux-a11y-core-tests.log` |
| MSBuild `NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` | **exit 0；errors=0；warnings=0**；生成 `NFStudio.App.dll`（x64 Release） | `ux-a11y-msbuild.log` |
| `python scripts/windows_internal_quality_ratchet.py --check` | **`WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`** | `ux-a11y-ratchet.log` |
| `python scripts/windows_i18n_lint.py --check` | `ok true, xaml_untagged 0, cjk_code_literals 2925 <= baseline 2925` | （同上相关门输出） |

## 3. 触及文件

- 新增：`app/windows/src/NFStudio.App.Core/AccessibilitySemantics.cs`
- 新增：`app/windows/tests/NFStudio.App.Core.Tests/AccessibilityTests.cs`；改 `Program.cs`（调用一行）
- 改：`app/windows/src/NFStudio.App/MainWindow.xaml`（NavHost `RequestedTheme=Dark`；两覆盖层 `PreviewKeyDown`）
- 改：`MainWindow.Navigation.cs`（焦点陷阱/归还/opener；保留无参 `CloseOverlays()`）与 `MainWindow.Responsive.cs`（根 Esc 归还一行）
- 改：82 个 `Pages/*.xaml`（只加/改 `AutomationProperties.HeadingLevel`、`TabIndex`、`AutomationProperties.Name` 属性）；`Pages/FormPreviewPage.xaml.cs`（动态分页 TabIndex，2 行）
- 新增：`app/tests/test_windows_ux_a11y.py`
- 新增报告：本文件；日志 6 个（见 §2）

## 4. 遗留 / 未做 / 设计偏差

1. **未做真实读屏器/键盘实机 / UiSmoke**：本轮只做静态门 + Core 单测 + MSBuild。`PreviewKeyDown` 焦点陷阱在真实 WinUI 运行时未执行（Esc 归还、Tab 回卷、AutoSuggestBox 弹出层等需 UiSmoke/Narrator 验证）；没有 `Windows IADE UX P1-3` 的动态验收。
2. **Tab 顺序仅覆盖显式声明页**：55/82 页走默认文档序（未与视觉逐项核对）；`StateView`/`OrderChainStepper` 内部焦点、ListView item 模板、动态生成的控件不在静态门范围。`FormPreviewPage` 分页按钮现在排在所有静态控件之后（TabIndex 15+），可用但非理想顺序。
3. **标题层级**：只用到 H1/H2；28 页没有可识别的小节标题只有 H1；SemiBold/普通字号视觉标题未被识别为 H2；H3+ 未引入。既有 UX terms 的 H1/按钮内部术语存量预算未动（本轮未清理）。
4. **对比度范围**：只验证自定义 Workbench 调色板与主窗硬编码文字对；WinUI 系统 ThemeResource（系统高对比/强调色）未逐控件实测；非文本边框 1.07–1.92:1 只记录不加门槛（分隔线，是否必须 3:1 待裁定）；未做 200% 缩放/实际截图测量。
5. **焦点陷阱范围**：仅两个自绘覆盖层；`NavDrawer` 保持原有非模态抽屉行为（打开 focus 第一项、Esc 回 toggle）；11 处 `ContentDialog` 一行未改，依赖平台自带模态焦点管理；未验证嵌套 Popup/Flyout。
6. **可访问名称的 i18n**：新补 51 个 `AutomationProperties.Name` 是静态中文（与现有 1600 个相同口径），未进 .resw/双语；i18n gate 的冻结口径不含 Name，因此未破门，但英文 UI 的读屏名仍是中文（存量问题）。
7. **`test_windows_gates_freshness` 红**：GATES/SELF_AUDIT.head 过期（本轮前即 M，受约束不触碰），由 lead 刷新/收口；非本批引入。
8. **偏差**：给 `NavHost` 加 `RequestedTheme="Dark"` 后，浅色主题下整个导航栏会变暗（与其已硬编码的 #111820 深底一致）；这是为对比度做的视觉变化，需设计确认。保留无参 `CloseOverlays()` 并新增 bool 重载，是为不改既有 `test_windows_ux_responsive.py` 的契约。
