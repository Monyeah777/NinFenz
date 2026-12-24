# SUBAGENT UX RESPONSIVE REPORT — UX P1-5 自适应主窗（1366×768 / 窄窗抽屉 / 主栏可收）

- 时间线：`tree=tree-9feff3696d8fd064`；`task=ux-p1-5`；agent `ux-responsive`。
- 仓库：`D:\NinFenz`。**未 commit**；未改 baseline / threshold（ratchet 只跑 `--check`）；未动 `GATES` / `SELF_AUDIT` / `conftest` / tests list；未 `git reset`；**未改任何 `Pages/*.xaml(.cs)`**（避开 ux-design-gates 正在改的 ReaderPage / WorkbenchPage）。

## 文件

| 状态 | 文件 | 说明 |
|---|---|---|
| A | `app/windows/src/NFStudio.App.Core/ShellLayout.cs` | 纯几何：宽度分档 / 停靠列宽 / 抽屉宽 / 内容区尺寸 / 1366×768 可用判据 |
| A | `app/windows/src/NFStudio.App/MainWindow.Responsive.cs` | 壳层自适应 partial：SizeChanged → ApplyShellLayout；开关、遮罩、Esc、焦点、当前位置 |
| M | `app/windows/src/NFStudio.App/MainWindow.xaml` | `NavColumn`(208) / `NavHost`(跨两列、Canvas.ZIndex=2) / `ShellBar`+`NavToggleButton` / `NavDrawerScrim` / 两个覆盖层 ZIndex=10；Ctrl+B 加速键 |
| M | `app/windows/src/NFStudio.App/MainWindow.xaml.cs` | 首帧 `ApplyShellLayout(RootGrid.ActualWidth)`（1 行 + 注释） |
| M | `app/windows/src/NFStudio.App/MainWindow.Navigation.cs` | 导航后 `UpdateShellContext`；`CloseOverlays`/`OpenExpertWorkbench`/`OpenGlobalSearch` 关抽屉（4 行） |
| M | `app/windows/src/NFStudio.App.Core/Localization.cs` | 8 个 `shell.nav_*` 英文键；`T()` 先查 En，再回退 ux-home 新建的 `HomeTranslations.TryGet`（home.* 已由 ux-home 移出本文件） |
| A | `app/windows/tests/NFStudio.App.Core.Tests/ShellLayoutTests.cs` | 纯逻辑单测（宽度分档、1366×768 可用、停靠收起、抽屉开合、不重排、互不污染、极窄夹取、NaN） |
| M | `app/windows/tests/NFStudio.App.Core.Tests/Program.cs` | 注册 `ShellLayoutTests.Run(Check)` |
| A | `app/tests/test_windows_ux_responsive.py` | P1-5 静态合同 3 条（纯几何 + XAML 区域/ZIndex/不变量 + partial 接线） |
| A | `results/.../logs/ux-responsive-probe.ps1` + `-result.txt` | UIA 真窗探针与结果（DPI 感知） |
| A | `results/.../logs/ux-responsive-resize-debug.ps1`、`ux-responsive-interact-debug.ps1` | 定位外部最小化干扰时用的调试脚本（非门） |

## 做了什么

1. **宽度分档（纯逻辑）**：`ShellLayout.DockedMinWidth=1100`（XAML 有效像素/DIP）。`>=1100` → 导航停靠第 0 列 208；`<1100` → 第 0 列宽 0，导航以 300 宽抽屉覆盖在内容上（不挤压内容、不引起重排）。`1366×768` 停靠展开时主内容 `1158×700`（扣标题栏 32 + 壳工具条 36），满足 `MinUsableContentWidth=880` / `MinUsableContentHeight=600` 的设计底线；抽屉宽夹取到不超过窗口宽。
2. **导航窄窗折叠为抽屉**：`RootGrid.SizeChanged` → `ApplyShellLayout`：写 `NavColumn.Width`、`NavHost.Width/Visibility`、`NavDrawerScrim.Visibility`。抽屉打开时主区顶部 `ShellBar` 上的 `NavToggleButton`（`☰ 打开导航`，HyperlinkButton，不进 XAML `<Button>` 计数）变为关闭动作；点遮罩(`Tapped`)、按 Esc(`RootGrid.KeyDown`，同时兜底关闭专家工作台/⌘K 覆盖层)、点一级入口导航、打开专家工作台或 ⌘K 都会 `CloseNavDrawer()`。打开时焦点到第一个一级入口，关闭后（显式按钮/Esc/遮罩）焦点回 `NavToggleButton`。
3. **主栏可收**：宽窗停靠态可用 `ShellBar` 的按钮或 `Ctrl+B` 把导航整栏收为 0 宽（内容占满），再点/再按恢复；`_navCollapsedByUser`（停靠折叠偏好）与 `_drawerOpen`（抽屉开合）互不污染：窄窗抽屉不受停靠折叠偏好影响，宽窗时抽屉标志清零。`Ctrl+B` = 新增 `KeyboardAccelerator`（原 `Ctrl+K` 搜索加速键保持）。
4. **壳层工具条**：新增 36px `ShellBar`（`#111820`，含 `NavToggleButton` + `ShellContextText` 当前主栏目名，如「生产单」）。特意放在主区顶部而不是 `SetTitleBar` 的 `AppTitleBar` 里，避免交互控件落在拖拽区不可点；初始 XAML 仍是宽窗停靠态，代码按实测宽度切换。
5. **不破坏 ux-shell**：8 个一级入口（代码生成）、最近、专家工作台 77 个旧按钮、⌘K 搜索覆盖层全部原名/原接线保留；仅给两覆盖层加 `Canvas.ZIndex=10`、`NavHost` 加 `Canvas.ZIndex=2`、遮罩 `=1`，保证覆盖层次（遮罩 < 导航 < 覆盖层）。
6. **无障碍**：`NavToggleButton` 的 `AutomationProperties.Name` 随状态变化（收起导航（Ctrl+B）/ 展开导航（Ctrl+B）/ 打开导航抽屉（Ctrl+B）；Esc 关闭 / 关闭导航抽屉（Esc）），并设 ToolTip；`ShellContextText` 不设 AutomationProperties.Name，UIA Name 即当前页标题文本。

## 验证（证据）

| 项 | 结果 |
|---|---|
| MSBuild `NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal`（最终，HEAD 已到 95e4aaa01） | **MSBUILD_EXIT=0**；CoreClient→App.Core→App 三个程序集生成，无 error 行 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/... -c Release --nologo` | **CORE_EXIT=0**，`PASS: ...`（含新增 `ShellLayoutTests` 全部 check） |
| `python -m pytest test_windows_ux_responsive.py test_windows_ux_shell.py test_windows_docs_stats.py test_windows_i18n_resources.py test_windows_xaml_wellformed.py test_windows_internal_quality_ratchet.py test_windows_i18n_lint.py test_windows_quality_ratchet.py -q` | **38 passed** |
| 全部 `app/tests/test_windows_*.py` | **152 passed, 1 failed**；唯一失败 `test_windows_gates_freshness::test_gates_freshness_green_blocking`：GATES/SELF_AUDIT.head=`b8d1e8e…` != HEAD `95e4aaa…`（别人已提交新 HEAD；按约束未动 GATES/SELF_AUDIT） |
| `python scripts/windows_internal_quality_ratchet.py --check` | **ok (20 metrics <= baseline)** —— 期间 ux-states 报过 En 字典块 93 行导致 `member_blocks_ge_60 21→22`；ux-home 把 home.* 移到 `Home/HomeTranslations.cs` 后我收口：En 只剩 35 行 shell 词典，`T` 回退 HomeTranslations，现已回绿 |
| `python scripts/windows_i18n_lint.py --check` | `ok: true, xaml_untagged: 0, cjk_code_literals: 2925, baseline 2926` |
| UIA 真窗探针（最终二进制，DPI=144/150%，`ux-responsive-probe.ps1` → `-result.txt`） | **18 PASS / 0 FAIL，`RESULT failures=0`，PROBE_EXIT=0**：见下 |

UIA 探针要点（有效像素按 150% 缩放换算成物理像素）：
- 初始窗口 client 938×629 px（≈625×419 DIP，历史保存放置）→ 抽屉模式：`ModeBox` 不在 UIA 树，toggle 名「打开导航抽屉（Ctrl+B）；Esc 关闭」；
- 1000×640 DIP（1500×960 px）→ invoke toggle 打开抽屉：`ModeBox`/一级入口进入 UIA 树、toggle 名变「关闭导航抽屉（Esc）」、`ModeText = Expert 模式；核心 ABI nf-app-core/1`；invoke「生产单」→ 导航成功、抽屉自动收起、`ShellContextText` 变「生产单」；重开抽屉后 toggle 收起正常；
- 1366×768 DIP（2049×1152 px）→ 导航停靠可见，toggle「收起导航（Ctrl+B）」；invoke → `ModeBox` 从 UIA 树消失（收起为 0 列），toggle 变「展开导航（Ctrl+B）」；再 invoke → 导航回来、toggle 变「收起导航（Ctrl+B）」；
- 再缩回 1000×640 DIP → 回到抽屉模式且抽屉默认关闭，重新打开成功（停靠折叠偏好未污染抽屉）。
- 说明：并发 agent 的 UIA 活动会偶发把本窗最小化（探针日志里的 `wake: window was minimized (external interference) -> SW_RESTORE`，`IsIconic` 实测），探针 `SW_RESTORE` 后继续并全部通过；另 `PostMessage WM_KEYDOWN ESC` 对 WinUI 无效（非真实按键注入），**Esc / Ctrl+B 的真实键盘路径只做了静态合同 + 纯逻辑验证，未做真实按键运行时验证**。

## 设计偏差 / 解释（必须说明）

- **「两张主栏可收」的落地解释**：壳层可收的两张主栏 = ① 导航主栏（`NavColumn` 208→0 整栏收起；窄窗 0 列 + 300 宽抽屉覆盖）、② 主内容栏（`*` 自适应：停靠 1366 时 1158×700、抽屉时占满窗口，不再被固定 208 列挤压）。**页面内**的 Workbench 两张 lane（`LeftLane`/`RightLane`）原本已有「收起」(`OnCollapseLeft/Right` + `LeftCollapsed/RightCollapsed` 持久化)，本轮**没有**改 WorkbenchPage（在别人手上 + 页面 ratchet 限制）；如需「收起后仍可见的展开入口」，见遗留。
- 停靠阈值 1100 DIP 由我定：1366×768 DIP 窗口停靠；1366×768 物理屏 100% 缩放默认放置 1092 宽会走抽屉（内容全宽）。XAML 宽度是 DIP，高分屏需按缩放换算（探针 150% 下 1366 DIP=2049 px）。
- 壳层新增 36px `ShellBar`（内容高度扣 36 + 标题栏 32）；`NavToggleButton` 用 `HyperlinkButton`，未新增 `<Button>` → MainWindow XAML `<Button>` 仍 77、`main_window_buttons=77`。
- 状态不持久化：停靠折叠偏好/抽屉开合只在本次窗口会话内有效，重启回到默认（宽窗停靠展开、窄窗抽屉关闭）；跨阈值 resize 会清抽屉开合但保留停靠折叠偏好。
- 并发协作：`Localization.cs` 同期被 ux-home 修改（home.* → `Home/HomeTranslations.cs`）；我保留/接入其回退，未删其键（已在消息里互相告知）；`git status` 中其他 Pages 改动均属别的 UX 子代理，我未触碰。

## 遗留

1. **Workbench 两张 lane 收起后的显式展开入口**：现有 `收起` 按钮随 lane 一起隐藏，只能靠顶栏「恢复默认」恢复（并会重置其他布局项）。需要改 Pages/WorkbenchPage（加控件/文案会触 page_buttons / page_x_uid / cjk_code_literals 棘轮，需 owner 同意或降棘轮以外的设计），本轮未做。
2. `Esc`、`Ctrl+B` 的真实键盘运行时注入未验证（静态合同 + ShellLayout/CloseNavDrawer 纯逻辑已测；UIA Invoke 的开关/收起/展开/导航已真窗验证）。
3. 只用 UIA 验证了壳层；**未截图/未做真人可用性/200% 缩放视觉审计**；其他页面内部固定宽工具栏在 1366 停靠（内容 1158）下是否溢出未逐页审计（不在 MainWindow 文件面）。
4. 全量 Windows 静态门的唯一红是 `gates_freshness`（GATES/SELF_AUDIT.head 落后当前 HEAD）；按约束未动，需要 lead 收口时重跑 gates。
5. 并发构建期间 MSBuild 曾一次报 `CS2012 ... NFStudio.App.dll 正由另一进程使用`（别的 agent 同时在 build 同一 obj）；等待 20s 重试后 0 error，非代码问题。
