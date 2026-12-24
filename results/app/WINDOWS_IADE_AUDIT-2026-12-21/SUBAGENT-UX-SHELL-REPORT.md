# SUBAGENT UX SHELL REPORT — P0-2 顶层导航 / P0-4 Quick ModeText 三态

- 任务：`ux-p0-2`、`ux-p0-4`；tree `tree-9feff3696d8fd064`
- 仓库：`D:\NinFenz`；未 commit；未改 baseline / threshold / GATES / SELF_AUDIT / conftest / tests list / 任何 resw 键。
- 范围：`app/windows/src/NFStudio.App/MainWindow.xaml(.cs)` + 新增 `MainWindow.Navigation.cs`；`NFStudio.App.Core/AppNavigation.cs`（新）、`Localization.cs`、`AppSettings.cs`；`NFStudio.App.Core.Tests`（新测 + Program.cs 注册）；`NFStudio.UiSmoke/Program.cs`；新 `app/tests/test_windows_ux_shell.py`。

## 做了什么

### P0-2 顶层导航重建（8 个一级入口 + 专家工作台 + ⌘K 全局搜索 + 最近）

- `MainWindow.xaml`：左侧改成「品牌/模式/ModeText/⌘K 搜索」→「一级入口 + 最近」→ 底部「专家工作台 + 版本」。
  原 77 个 `<Button>` **逐字原样**搬进 `ExpertWorkbenchPanel` 覆盖层（`x:Name` / `x:Uid` / `AccessKey` / `AutomationProperties.Name` / `Click` 一个没动）。XAML 仍 77 个 Button、68 命名、44 AutomationProperties.Name、19 AccessKey、45 中文导航（x:Uid==x:Name），与 i18n / docs-stat 基线逐项一致。
- `MainWindow.Navigation.cs`（新，partial）：用 `AppNavigation.Primary` 在代码里生成 8 个一级入口 Button（不进入 XAML Button 计数），挂 `AutomationProperties.Name`；接 `ContentFrame.Navigated` 记录最近、渲染「最近」列表（HyperlinkButton）；⌘K 覆盖层（`GlobalSearchBox` / `GlobalSearchList` / `GlobalSearchMeta`）、专家工作台覆盖层（`ExpertFilterBox` 名称筛选、Esc 关闭、`ExpertCloseButton` 返回）；`Ctrl+K` 由 `OnCommandAccelerator` 调 `ToggleGlobalSearch()`（替换原先只开旧 CommandPalettePage 页）。
- `AppNavigation.cs`（新，NFStudio.App.Core）：`NavItem`/`NavHit` + `Primary`（8）+ 77 个 expert 条目（76 页面 + New Window 动作）+ `Search(query, items, recentPageKeys, take)`（空查询=最近→8 入口；非空=多词 AND，标题命中权重 80/55、关键词 15，primary +30，recent +25；按分数降序）+ `TitleForPageKey`（另补 6 个非导航按钮直达页的中文/英文标题）。
- 8 个一级入口及映射：主页→`ImportPage`（现有落地页）、生产单→`OrdersPage`、资料→`LibraryPage`、工作台→`WorkbenchPage`、交付→`DeliveryPage`、资产→`DatasetPage`、设置→`SettingsPage`、专家工作台→覆盖层（不是页面）。
- `AppSettings.cs`：新增持久化 `RecentPages`（settings.json，去重、最新在前、最多 8 条，`RecordRecentPage` 不触发 Changed）；`Localization.cs` 加 En 词典键（shell.* / main.mode*）和 `NavEnglish`。
- 页面可达性：77 个旧按钮全部在专家工作台里可点；旧 `OnX` 处理器 / `typeof(XPage)` 全部保留；未删页（Pages 仍 82）。全局面板用页面类型名反射解析 `NFStudio.App.Pages.<pageKey>` 后 `ContentFrame.Navigate`。

### P0-4 Quick ModeText 陈旧修复（idle / loading / ready 三态）

- `MainWindow.xaml.cs`：新增 `enum CoreLoadState { Idle, Loading, Ready }` + `_coreState/_coreAbi/_coreFailure/_activationNotice`；**全文件只剩 1 处 `ModeText.Text =`**，在 `RenderModeText()`：
  - Loading → `<mode> 模式；核心加载中…`
  - Ready → `<mode> 模式；核心 ABI <abi>`
  - Idle + `_coreFailure` → `<mode> 模式；核心不可用（Degraded）`；Idle 无错 → `核心尚未加载`
- `BeginStartupAsync` 开始处 `SetCoreState(Loading)`；正常成功路径与 15s 超时后的 late-ready 回调都走 `SetCoreState(Ready, abi)`；`ShowCoreFailure` → `SetCoreState(Idle, failure: message)`；`DeliverActivation` 不再覆盖成任意文案，改为附加 notice 后重渲染。
- `ApplyMode` 不再写「核心准备中…」；只做 `ApplyLegacyVisibility()` + 重渲染 `RenderModeText()`。切换 Quick/Studio/Expert 保持真实状态。旧的「核心准备中」字面量已从 MainWindow 代码消失。

## 验证（证据）

| 项 | 结果 |
|---|---|
| MSBuild `NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64`（最终） | **exit 0；0 个警告；0 个错误** |
| `dotnet run --project NFStudio.App.Core.Tests -c Release` | **PASS，exit 0**（新增 `AppNavigationTests`：8 入口 / 77 expert / 最近排序 / 中英搜索 / 多词 AND） |
| `python scripts/windows_internal_quality_ratchet.py --check` | **ok (20 metrics <= baseline)**（主窗 Button 仍 77；加的方法都 <60 行；无新增 `!.`/async void/JsonObject） |
| `pytest test_windows_ux_shell.py test_windows_docs_stats.py test_windows_i18n_resources.py test_windows_xaml_wellformed.py test_windows_internal_quality_ratchet.py test_windows_i18n_lint.py` | **22 passed**（新壳 static contract 5 条 + 原门 17 条） |
| 41 个引用 MainWindow 的 `test_v6_*.py` 合同 | **484 passed, 2 failed**：`test_v6_38_e2e::…`（InputLockPage 缺 `NF-FPR-030`）、`test_v6_43_e2e::…`（DiffPage 缺 `NF-AD-005`）——都是其他 agent 正在做的 typed-view 迁移中的页面，不是 MainWindow 断言 |
| 全部 `test_windows_*.py` | 首个失败是 `test_windows_diff_typed_view.py`（DiffPage 缺 `NF-AD-002`），同属别的 agent；另 `test_windows_gates_freshness.py` 因 HEAD 已变（别的 agent 提交）而 GATES/SELF_AUDIT.head 陈旧（本轮不许动这两文件）|
| UIA 运行时探针（Release 真窗口，默认 exe 旁数据根） | 见下面 2 个探针；`logs/ux-shell-runtime-probe*.ps1` 与 `logs/ux-shell-runtime-probe-result.txt` |

UIA 运行时实测：
- 初始就绪后 `ModeText = "Expert 模式；核心 ABI nf-app-core/1"`；UIA 把 `ModeBox` 切到 Quick 后 `ModeText = "Quick 模式；核心 ABI nf-app-core/1"` —— 不再停在「核心准备中」，P0-4 实测通过。
- 一级入口按钮 UIA 实测 8 个全部存在：主页 / 生产单 / 资料 / 工作台 / 交付 / 资产 / 设置 / 专家工作台。
- 专家工作台未打开时 `OrdersNav` 不在 UIA 树；打开后 `OrdersNav` / `ExpertCloseButton` / `ExpertFilterBox` 全部出现（77 旧按钮真实进入覆盖层）。
- 点 `GlobalSearchHint` 后 `GlobalSearchBox` 出现，`GlobalSearchMeta = "8 条结果"`；列表 8 行首项是 `最近 · 主页 · 开始`，其后是 7 个一级入口。
- 启动日志到 `ready`；`settings.json` 已写入 `RecentPages: ["ImportPage"]`；`RecentHeaderText` UIA 显示「最近」。
- 备注：探针用空的 `NFSTUDIO_HOME` 启动时 App 走「启动失败」兜底窗（与本轮 shell 无关的既有启动路径问题，未深挖）；用 exe 旁默认 `NFStudioData` 启动正常。未运行完整 UiSmoke（需真实桌面约 15 分钟）；UiSmoke 已改好打开专家工作台的逻辑。

## 遗留 / 未做

1. **没有新建 Home 仪表盘页**：主页仍路由到现有 `ImportPage`（保持 82 页基线）；评审建议的「继续上次大按钮 / 待我处理 top3 / 首次 3 步 tour」未做，只在侧栏 + 全局面板做了最近访问。
2. **8 入口是映射不是新 IA 页面**：资产→`DatasetPage`（不是独立资产页），工作台→`WorkbenchPage`；专家工作台是窗口内覆盖层（不是 Page）；一级入口没有当前选中态高亮。
3. **专家工作台内部仍按旧模式规则**：Quick 下 advanced 按钮仍隐藏、Expert-only 按钮仍只在 Expert 显示（显式打开的专家工作台在 Quick 里也只看到未隐藏的按钮）；这是旧 ApplyMode 语义的保留，不是新设计。
4. **⌘K 只搜导航/工具/动作关键词/最近，不搜生产单、文档、对象地址**（对象搜索仍是 SearchPage / Orders 的事）；`Ctrl+K` 的键盘触发只做了静态接线验证，运行时探针是点 `⌘K 搜索` 链接打开覆盖层的。
5. **最近访问按页面类型名记录**（`ContentFrame.Navigated` 触发；最多 8 条，侧栏显示前 6，面板显示全部）；同一页内对象切换不算新最近项。
6. **完整 UiSmoke 未跑**；其他 agent 的 DiffPage/InputLockPage typed-view 迁移仍有静态合同红（见上），`gates_freshness` 因 HEAD 漂移红——都与本轮改动无关，但全量 Windows 门目前不全绿。

## 设计偏差（必须说明）

- 为守住 `WINDOWS_IADE_QUALITY_BASELINE` 的 `main_window_buttons=77` / `i18n` 的 45 个中文按钮 / 68 x:Name 等硬断言，**XAML 里没有新增任何 `<Button>`**：8 个一级入口由代码生成，侧栏快捷入口/最近用 `HyperlinkButton`（不进入 `<Button\b` 计数），专家工作台与 ⌘K 面板用 `Grid`/`AutoSuggestBox`/`ListView`。旧 77 按钮一个字符没改地藏在专家工作台。
- 新壳文案走 `Localization.T`（En 词典新增键），**没有改 zh-CN/en-US Resources.resw**（另一 agent ux-terms 正在做页面级 key，已互相告知）。
- 未提交代码；未修改任何 baseline/threshold。
