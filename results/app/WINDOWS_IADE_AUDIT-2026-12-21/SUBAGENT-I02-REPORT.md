# SUBAGENT I-02 报告 · Windows 全局无障碍收口（WCAG AA / 200% / 键盘 / 读屏名）

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：重新审计 I-02 现有证据 → 补全局 WCAG AA、200% 文本/缩放约束、键盘-only 与读屏名称覆盖 → 报告。
- 未 commit / 未 git reset / 未 stash；未改 GATES / SELF_AUDIT / conftest / baseline / 阈值。
- 未改 `results/app/WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json`（仍 2009）。

## 一、先重新审计（旧审计数字已过时）

| 证据 | 当前实测 | 说明 |
|---|---|---|
| `python scripts/windows_i18n_lint.py --check` | `ok:true, xaml_untagged:0, cjk_code_literals:2009 == baseline 2009` | 2026-12-21 审计写的 2926 已不是现状；当前恰在棘轮上沿，非 0 |
| `test_windows_ux_a11y.py` | 覆盖 82 Page 的 H1/H2、显式 TabIndex、两个自绘覆盖层焦点陷阱；对比度只测 Workbench 调色板 7 对 + 主窗壳层 3 对 | 不含 MainWindow 94 个交互控件、Controls、代码 `new` 出来的控件；不测全局 ThemeResource/Wb 对比度、不测 200% |
| 全仓硬编码色 `#xxxxxx` | XAML 40 处（Workbench 16、MainWindow 14 之外另有代码 token）；代码里 `Colors.Gray/DarkRed` 与 Workbench 语法/命中色 | 本次按主题逐对算 AA 后发现真实违规（见下） |
| 字体缩放上限 | 旧 `AppearanceOptions.MaxFontScalePercent = 150` | WCAG 1.4.4 要求 200%：真实缺口 |

结论：旧审计的「2,926 棘轮」与「只有 Workbench 7 对对比度」两点需要按当前代码重新落地——本次补了新门并把能静态证明的违规修掉。

## 二、做了什么

### 1) 新门：`app/tests/test_windows_ux_a11y_global.py`（15 tests）

- **全局 WCAG AA 对照**
  - WinUI Fluent 调色板（WindowsAppSDK 1.7.250606001 `generic.xaml` 快照）：4 个正文笔刷 × 9 个标准表面 × Light/Dark = 72 对，先按 alpha 合成再算，全部 ≥ 4.5:1；本机 NuGet 有 SDK 时逐键比对快照，防漂移。
  - **应用全部 XAML**（MainWindow/App/82 Pages/Controls）逐元素：Foreground（字面 hex / 命名色 / WinUI ThemeResource / Wb 调色板）对最近祖先 Background（无则按 Fluent base 与纯白/纯黑两种默认表面）在 Light、Dark 两主题各算一次；覆盖 ≥1800 条（双主题 + 默认表面兜底），而不是只 7 对。
  - Style 的 `Setter Foreground+Background` 对单独按双主题验证。
  - **代码运行时颜色**：`Core/AccessibleCodePalette` 的字符串/注释/数字/关键字 + 命中高亮 + 默认正文，分别对 WbSurfaceCard、WbSurface、`ControlFillColorDefault` 叠在 WbSurfaceCard 上的 RichEditBox 控件底色验证（2 主题 × 6 色 × 3 表面 = 36 对）。
- **200% 文本 / 缩放约束**
  - `MaxFontScalePercent = 200`（原 150）、步进可达 200；Core `AccessibilityZoomLayout` 纯计算 + Core 单测注册。
  - 固定高度且含文本的容器必须容纳一行 200% 行高（`ceil(FontSize × 1.4 × 200%)`，14px→40 DIP）；主窗标题栏/壳层工具条改为 `MinHeight`。
  - 长静态 TextBlock（≥20 字符）必须 `TextWrapping="Wrap"`（防 200% 溢出裁切）。
  - 200% 显示缩放：有效视口 = 窗口 DIP ÷ 2；1366/1920 宽 < 1100 阈值 → 抽屉；2560/3840 → 可停靠；1366×768@200% 的 683×384 低于 880×600 内容底线 → 需滚动路径（公式+Core 单测，不是视觉实测）。
- **键盘-only**
  - 全部交互控件不得 `IsTabStop="False"`、不得负 TabIndex。
  - 非交互元素上的指针手势全量枚举：只有 2 个（`NavDrawerScrim` 有点击遮罩 + RootGrid Esc 关抽屉；`DocTitleText` 原只有 Tapped 改标题）→ `DocTitleText` 补 F2 键盘快捷键，与 Tapped 走同一 async 方法。
  - 所有 XAML `Click` / `KeyboardAccelerator Invoked` 处理器必须在代码里真实存在；主窗全局加速键 Ctrl+K / Ctrl+B / F1 存在。
- **读屏名称（每交互控件）**
  - XAML：82 Pages + MainWindow（94 个交互控件）+ Controls 全部要求 AutomationProperties.Name / Content / Header / 代码 SetName；来自 `{Binding}` 的不算名称来源。
  - 代码 `new` 出来的交互控件（≥40 处）逐个要求有名称来源：初始化 Content/Header、同方法 SetName、赋值别名、字段稍后 SetName。
- 自测：ARGB/alpha 合成、Firebrick 暗面 2.4:1、白底金高亮 <4.5、200% 行高、绑定不当名称等反例均断言。

### 2) 应用修正（由新门发现）

| 问题（实测） | 修正 |
|---|---|
| 5 个页面的错误文字 `Foreground="Firebrick"`（10 处）：白底 5.99:1 过，暗色默认面 #202020 仅 **2.4:1** | 改 `{ThemeResource SystemFillColorCriticalBrush}`（Light #C42B1C / Dark #FF99A4；对所有标准表面 ≥4.5） |
| Workbench 语法色 `#CE9178/#6A9955/#B5CEA8/#569CD6` 无条件用在浅色底：浅底 1.7–3.3:1；即使暗色 RichEditBox 控件底（#283432）上注释 3.87、关键字 4.38 | 新增 `Core/AccessibleCodePalette.cs` Light/Dark 两套语法色（Light: #A31515/#006400/#0B6E4F/#005A9E；Dark: #E0A57C/#8FCB8F/#B5CEA8/#7CB7FF），`WorkbenchPage.Code.cs` 按 `_layout.DarkTheme` 取 |
| 搜索命中高亮 `#E8B339` 在白底 **1.9:1** | Light 改 #7A4A00（7.48），Dark 保留 #E8B339（8.02）；两处命中高亮都按主题取 |
| `ObjectModelerPage` 动态文字写死 `Colors.Gray`（白底 3.5:1）/`Colors.DarkRed` | App.xaml 新增 `AccessibleHintTextStyle` / `AccessibleErrorTextStyle`（ThemeResource 前景 + Wrap 的样式），代码改赋 Style；删除两处写死颜色 |
| 字体缩放上限 150 → 不满足 WCAG 200% | `MaxFontScalePercent = 200`；更新 `AppearanceSettingsTests` 与 `test_windows_ux_p2_appearance.py` 的 150→200 断言（只提高要求，不放松） |
| 标题栏 Height=32 / ShellBar Height=36 装不下 200% 行高（40 DIP）；代码里密度还回写 `.Height` | 改 `MinHeight`；`MainWindow.Appearance.cs` 的 compact 也改 MinHeight |
| 75 个长静态 TextBlock（跨 29 文件）没有 TextWrapping | 全部加 `TextWrapping="Wrap"` |
| 7 个动态创建控件无读屏名称（Workbench 浮动工作区 ListView、浮动编辑 TextBox、浮动 Agent goal、重命名/编辑正式模块/编辑结构模块对话框 TextBox、资产入槽 ListView）+ Iade 重命名 TextBox + ObjectModeler 编辑器只在调用方命名 | 都补 `AutomationProperties.SetName(...)`：Workbench 用已有 `UxText` key；Iade 用 `box.PlaceholderText`；资产入槽复用 `dialogTitle` 变量（不新增 CJK 字面）；ObjectModeler `BuildFieldEditor` 末尾 `SetName(editor, fo.Label)`（调用方仍覆盖更具体名称） |
| `DocTitleText` 只有 Tapped 改标题，无键盘入口 | `WorkbenchPage.xaml` 加 `<KeyboardAccelerator Key="F2" Invoked="OnRenameAccel" />`；`OnDocTitleTapped` 与 `OnRenameAccel` 共用 `RenameSelectedDocumentAsync()` |

### 3) 新增 Core 纯逻辑与单测

- `app/windows/src/NFStudio.App.Core/AccessibilityZoomLayout.cs`：`RequiredTextScalePercent=200`、`LineHeightFactor=1.4`、`RequiredLineHeight`、`FixedHeightFits`、`EffectiveViewport`、`DockedMinWindowWidthAtZoom`、`ModeAtZoom`、`IsUsableAtZoom`。
- `app/windows/src/NFStudio.App.Core/AccessibleCodePalette.cs`：Light/Dark 语法色、高亮色、默认正文色。
- `app/windows/tests/NFStudio.App.Core.Tests/AccessibilityZoomLayoutTests.cs`（注册在 Program.cs）：200% 可达、行高、32/36 固定高装不下 40 行高、1366@200% = 683×384/抽屉、2200 DIP 才停靠等。

### 4) CJK 棘轮

- 尝试把 Workbench 里 21 处与已有 UxCode_ 资源值相同的字面（`core 未加载` / `回滚失败：` / `全部` / `先选 ADE 节点` 等）替换成 `UxText.Get(...)`，但 `test_windows_workbench_typed_view.py` 的旧文案锚点要求这些字面仍出现在 pages+domain 文本中 → **已按字节回退**（`WorkbenchPage.Agent.cs/.Ade.cs/.Assemble.cs` 中的该批替换不保留）。
- 当前 `cjk_code_literals = 2009 == baseline 2009`：**没有净降低**。本次只做了「不新增」：4 个动态控件名称用已有 UxText key / 变量，资产入槽复用 dialogTitle 变量；Iade 用既有 PlaceholderText，ObjectModeler 用 fo.Label。新增 `"资产列表"` 的写法已放弃。
- 遗留说明：剩余 2009 是棘轮预算，不等于已迁。要真降必须先改锚点测试或把页面字面迁到资源（会碰旧文案锚点合同，本轮未做）。

## 三、验证证据（本机 2026-12-26，均为最终工作区实跑）

| 命令 | 结果 |
|---|---|
| `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` | **MSBUILD_EXIT=0**；CoreClient→App.Core→App 生成；首次因 `HitView` static 访问 `_layout` 报 CS0120，已改实例方法后复跑通过 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **CORE_EXIT=0 / PASS**（含 `AccessibilityZoomLayoutTests` + 既有 Appearance/Diagnostics） |
| `python -X utf8 -m pytest app/tests/test_windows_ux_a11y_global.py -q` | **15 passed** |
| 定向组合：`test_windows_ux_a11y_global.py` + `test_windows_ux_a11y.py` + `test_windows_ux_p2_appearance.py` + `test_windows_workbench_typed_view.py` + `test_windows_i18n_lint.py` + `test_windows_i18n_resources.py` + `test_windows_xaml_wellformed.py` | **51 passed** |
| 先前相关组合（a11y/responsive/i18n/xaml/quality/perf_slo/p2_appearance 等 11 文件） | **70 passed** |
| `test_windows_v6_pages.py`、`v6_page_behaviors`、`ux_design_gates`、`ux_home`、`ux_shell`、`ux_states`、`ux_terms`、`ux_undo`、`ux_p2_help/illustration/screenshot`、`xaml_wellformed` | **77 passed** |
| `pytest app/tests -k typed_view` | 首跑 392 passed / 1 failed（Workbench 旧文案锚点，源于我替换 CJK 字面）→ 回退后 `test_windows_workbench_typed_view.py` 在 51 定向组中通过（typed_view 全组未再整跑） |
| 其余快速门：docs_stats、feature_ledger、q0_encoding、a05_cancellation、a03_order_detail_migration、a04_block_split/3/blocks1、a02_app_json_cleanup、i01_diagnostics、workspacebundle_typed_view | **44 passed** |
| `python scripts/windows_internal_quality_ratchet.py --check` | **ok (20 metrics <= baseline)** |
| `python scripts/windows_i18n_lint.py --check` | **ok:true, xaml_untagged:0, cjk_code_literals:2009 <= 2009** |
| 全量 `app/tests` 无 xdist | **未跑完**：两次运行超时（第二次被 lead 停掉），未拿全绿；只以定向门为证据 |

## 四、遗留 / 未做（如实）

1. **没有真实运行 UI 读屏**：未启动 Narrator/UIA 逐控件读名，也没有新的 UIA 运行时快照；读屏名称是静态合同（XAML AutomationProperties.Name / Content / Header / SetName / 代码名称来源），代码 `new` 控件的覆盖是正则+语句块启发式，不是运行时验证。
2. **没有真实键盘-only 走查**：Tab 顺序/焦点陷阱沿用既有静态门与 Core FocusTrapPolicy 单测；F2 重命名、Esc 关抽屉只做了静态接线 + 既有 Esc 逻辑（未做真实 SendKeys/UIA 注入）；未逐控件实测 Enter/Space 激活。
3. **200% 是约束不是视觉回归**：未在 1366×768@200% 下逐页截图；未审计横向 `StackPanel` 固定宽输入框在 683 DIP 有效宽度下的横向溢出；`HorizontalScrollBarVisibility=Disabled` 的外层页面仍可能裁切。
4. **28 个页面没有任何 ScrollViewer**（如 Agent/Ai/Backup/…/Orders 等）。本轮未给它们加 ScrollViewer：OrdersPage 被 `test_windows_perf_slo.py` 明确要求不得有 ScrollViewer（保护 ListView 虚拟化），其它页有 ListView 固定 Height。因此「小视口仍可达全部内容」在 200% 下**没有保证**，只是把可计算约束（行高/标题栏/壳层/视口分档）钉住了。
5. **未审计**：Windows 高对比度主题；系统 accent 派生笔刷（`AccentFillColorDefaultBrush`/`AccentTextFillColor*` 未纳入，当前 XAML 里它们只用于插画描边/填充或 AccentButton 隐式样式，文本前景未直接使用）；WinUI 禁用色（`TextFillColorDisabled` 3.x:1，WCAG 对禁用控件豁免）；`TextFillColorTertiary` 在本应用只做 StateIllustration 的虚线描边（非文本），浅色它只有 3.28:1；ComboBox/TextBox 等控件的隐式控件样式未逐状态（hover/pressed/disabled）算。
6. **CJK 未降**：2009 == baseline；上面第 4 节解释尝试被旧锚点测试挡回。
7. `WorkbenchPage.xaml` 等 75 个 TextBlock 加 Wrap 是机械改动；长英文译文在 200% 下是否更易换行/撑高未逐页实测。
8. `test_windows_perf_slo.py`、`test_windows_p01_perf.py`、`test_windows_gates_freshness.py`、`test_windows_csharp_coverage.py`、`test_windows_e2e_journeys.py`、`test_windows_on06_slice.py`、`test_windows_on10_migration_guard.py`、`test_windows_nuget_governance.py` 等未在本次定向跑（其中 gates_freshness 的 GATES/SELF_AUDIT 修改在本会话开始前已存在，非本任务触碰）。
9. 未改任何 baseline/threshold；唯一改过的既有测试是 150→200 的能力上界（`test_windows_ux_p2_appearance.py`、`AppearanceSettingsTests.cs`，属于提高要求）。未改 GATES/SELF_AUDIT/conftest。

## 五、触及文件（摘要）

- 新：`app/tests/test_windows_ux_a11y_global.py`；`app/windows/src/NFStudio.App.Core/{AccessibilityZoomLayout.cs,AccessibleCodePalette.cs}`；`app/windows/tests/NFStudio.App.Core.Tests/AccessibilityZoomLayoutTests.cs`；本报告。
- 改：`AppearanceOptions.cs`；`AppearanceSettingsTests.cs`；`Program.cs`（注册）；`App.xaml`（2 个 Accessible*TextStyle）；`MainWindow.xaml`（MinHeight×2 + 1 个 TextBlock Wrap）；`MainWindow.Appearance.cs`（MinHeight）；`MainWindow.Navigation.cs` 未改；`WorkbenchPage.xaml`（F2 加速键/若干 Wrap）；`WorkbenchPage.Code.cs`（语法色主题化+ToColor）；`WorkbenchPage.xaml.cs`（命中高亮主题化、动态控件名称、F2/重命名重构、HitView 实例化）；`WorkbenchPage.Assemble.cs`（资产列表名称）；`IadePage.xaml.cs`（重命名 TextBox 名称）；`ObjectModelerPage.xaml.cs`（样式替换写死色、字段名）；5 个 Firebrick 页面与 29 个加 TextWrapping 的 Page XAML；`test_windows_ux_p2_appearance.py`（150→200）。
- 未改：baseline JSON、GATES/SELF_AUDIT、conftest、tests list；未 commit。`app/results/GATES.json` 与 `SELF_AUDIT.json` 的 M 在本会话开始前已存在。
