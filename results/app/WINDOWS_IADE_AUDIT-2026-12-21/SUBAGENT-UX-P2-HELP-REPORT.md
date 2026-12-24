# SUBAGENT UX P2-2 HELP REPORT — Inline help / tour 重看 / changelog

- Timeline：`tree=tree-9feff3696d8fd064`；`task=ux-p2-2`（ux-p2-help）
- 仓库：`D:\NinFenz`；共享工作区、**未 commit**；未改 baseline / threshold / `GATES` / `SELF_AUDIT` / conftest / tests list；未删功能；未新增 Page。
- 结论：壳层新增可见的「帮助」入口 + F1「帮助与快速说明」覆盖层（快速上手 4 题 + 快捷键 6 条 + 更新日志预览 + 重看 3 步导览 + 打开完整更新日志）；主页新增常驻 inline「快速说明」卡（3 句）；重看导览复用既有 3 步 onboarding（HomeTourReplay 一次性内存请求，不清 `HomeOnboardingDone`）；CHANGELOG.md 随构建复制并只读解析；新增 Core 纯逻辑 tests + 6 条静态合同 + UIA 实测。

## 先看 repo 的结论
- Windows IADE 无独立 Help / Guide / About / Changelog Page（Pages 82 个不变）；已有页面多为页内「帮助/说明」按钮，壳层与 Home 没有统一 help 入口，也没有 changelog 视图。
- Home 已有 3 步导览 + 「重看 3 步导览」链接（P1-1，已提交），因此本批不重写 onboarding，只在壳层帮助里增加第二个入口并复用同一状态机/完成标记。
- 仓库根 `CHANGELOG.md` 存在（约 612 KB，H2 节：未发布 / 0.93 / 0.92 / 0.82 / 0.72 / 历史版本）；之前未随 Windows 应用打包、应用里也无可查看入口。

## 做了什么
1. **Core 帮助内容（唯一文案来源）** `NFStudio.App.Core/Help/HelpCenter.cs`：`HelpTopic` / `HelpShortcut` 记录 + `Topics()`（4 条快速上手）、`Shortcuts()`（Ctrl+K / Ctrl+B / Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z / F1 / Esc）、`InlineTips()`（3 条）与全部界面标签；经 `Localization.IsEnglish` + `HelpTranslations.TryGet` 查英文，不触碰 `Localization.cs` / resw。`HelpTranslations.cs` 35 个 key，按 3 个小词典拆开（成员块 < 60 行）。文案不含 V6-/nf-/digest/schema。
2. **壳层帮助入口 + 覆盖层**：`MainWindow.xaml` 的 ShellBar 新增 `HelpLink`（HyperlinkButton，77 个 `<Button>` 基线不变）+ `KeyboardAccelerator Key="F1" Invoked="OnHelpAccelerator"`；新增 `HelpOverlay`（初始 Collapsed、`RequestedTheme=Dark`、复用 `OnOverlayPreviewKeyDown` 焦点陷阱 + `OnHelpOverlayKeyDown` Esc）。`MainWindow.Help.cs` 在代码里构建 12 个命名控件的内容：标题/4 个主题/快捷键/更新日志预览/「重看 3 步导览」/「打开完整更新日志」/状态行。
3. **重看导览复用既有 onboarding**：新增 `Core/Home/HomeTourReplay.cs`（`Request` / `Consume` / `Pending`，一次性、仅内存、不写盘）。`MainWindow.Help.cs::OnHelpReplayTourClick` → `HomeTourReplay.Request(); CloseOverlays(); ContentFrame.Navigate(typeof(ImportPage), ServiceGraph.Current)`；`ImportPage.Home.cs::BuildHome` 里 `if (HomeTourReplay.Consume()) { _tourReplay = true; _tour.Restart(); }` 后走原 `RenderTour()`，仍是原 3 步 `HomeOnboardingProgress`，完成/跳过只由原 `CompleteHomeOnboarding()` 写标记，重看不清标记。
4. **主页常驻 inline 快速说明**：`ImportPage.Home.cs::BuildHelpCard()` 在 Hero 之后加一张卡（标题「快速说明」/引导句 / 3 条 `HelpCenter.InlineTips()` / 「按 F1 或点顶部工具条的『帮助』…」）；只改代码构建的 HomeRoot，不改 `ImportPage.xaml`（6 x:Uid / 3 Button / 7 静态文本属性全部保持）。
5. **changelog 可查看/链接**：`NFStudio.App.csproj` 新增 `<Content Include="../../../../CHANGELOG.md" Link="CHANGELOG.md" CopyToOutputDirectory="PreserveNewest" />`（只读复制，真源仍是仓库根）；`Core/Help/HelpChangelog.cs` 提供 `Locate`（从应用目录向上找，最多 12 层）/`ReadBundled`（读失败返回 null）/`Latest`（取第一个 H2 节标题 + 前 5 条 `- ` bullet，去 `**`/反引号/链接语法、压空白、超 180 字符截断）/`StripMarkdown`；帮助覆盖层展示该预览（缺失时显示诚实提示）。「打开完整更新日志」先尝试用 shell 打开随应用的本地文件，失败/缺失回退 `https://github.com/Monyeah777/NinFenz/blob/main/CHANGELOG.md`（`Launcher.LaunchUriAsync`），状态行给出反馈。解析器只读（无 File.Write/Append/Delete）。
6. **壳层接线**：`CloseOverlays()` / `CloseOverlays(bool)` / `RememberOverlayOpener()` / `OpenExpertWorkbench()` / `OpenGlobalSearch()` 都纳入 HelpOverlay（互斥 + 焦点归还）；`MainWindow.Responsive.cs::OnRootKeyDown` 的 Esc 也关 Help；`MainWindow.ActionHistory.cs::IsShellHistoryShortcutBlocked` 在 Help 打开时让位 Ctrl+Z/Ctrl+Y；构造里 `InitializeHelp()` 以填链接文案/读屏名。

## 触及文件
| 状态 | 文件 | 说明 |
|---|---|---|
| A | `app/windows/src/NFStudio.App.Core/Help/HelpCenter.cs` | 帮助/快速说明文案与主题、快捷键、inline tips |
| A | `app/windows/src/NFStudio.App.Core/Help/HelpTranslations.cs` | 35 个英文 key（3 个小词典） |
| A | `app/windows/src/NFStudio.App.Core/Help/HelpChangelog.cs` | CHANGELOG 定位 + 只读解析 |
| A | `app/windows/src/NFStudio.App.Core/Home/HomeTourReplay.cs` | 一次内存请求（重看导览） |
| A | `app/windows/src/NFStudio.App/MainWindow.Help.cs` | 帮助覆盖层代码构建与事件 |
| M | `app/windows/src/NFStudio.App/MainWindow.xaml` | F1、HelpLink、HelpOverlay（不新增 `<Button>` / Page） |
| M | `app/windows/src/NFStudio.App/MainWindow.xaml.cs` | `InitializeHelp();` |
| M | `app/windows/src/NFStudio.App/MainWindow.Navigation.cs` | HelpOverlay 加入覆盖层开关/焦点/互斥 |
| M | `app/windows/src/NFStudio.App/MainWindow.Responsive.cs` | 根 Esc 也关 Help |
| M | `app/windows/src/NFStudio.App/MainWindow.ActionHistory.cs` | Help 打开时壳层撤销/重做让位 |
| M | `app/windows/src/NFStudio.App/Pages/ImportPage.Home.cs` | 消费 replay 请求 + `BuildHelpCard()` |
| M | `app/windows/src/NFStudio.App/NFStudio.App.csproj` | CHANGELOG.md Content 复制到输出 |
| A | `app/windows/tests/NFStudio.App.Core.Tests/HelpUxTests.cs` | 纯逻辑单测（replay/内容/changelog/英文） |
| M | `app/windows/tests/NFStudio.App.Core.Tests/Program.cs` | 注册 `HelpUxTests.Run(Check);` |
| A | `app/tests/test_windows_ux_p2_help.py` | 6 条静态合同（入口/焦点/replay/inline/changelog/基线） |
| A | `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/ux-p2-help-*.ps1|txt|log` | MSBuild/Core/探针证据 |
| A | 本文件 | 报告 |

## 验证证据（最终代码）
| 项 | 结果 |
|---|---|
| Visual Studio 2022 MSBuild（Community，`NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal`） | **exit 0**；产出 `NFStudio.CoreClient` / `NFStudio.App.Core` / `NFStudio.App`；日志里 ` error ` / ` warning ` 行数为 **0**；`CHANGELOG.md` 已复制到输出目录 (`changelog_copied=True`)。日志：`logs/ux-p2-help-msbuild.log` |
| Core tests `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0**，PASS（含新增 `HelpUxTests`）；日志：`logs/ux-p2-help-core-tests.log` |
| `python scripts/windows_internal_quality_ratchet.py --check` | **ok (20 metrics <= baseline)** |
| `python scripts/windows_i18n_lint.py --json` | **ok:true**，xaml_untagged 0，cjk_code_literals **2623**（= baseline 2623；未新增 Pages 代码中文） |
| `python -m pytest` 相关门（new p2_help + ux_home/shell/responsive/a11y/undo/i18n/states/terms/design_gates + i18n_lint/i18n_resources + xaml_wellformed + internal_quality_ratchet/quality_ratchet + v6_pages/v6_page_behaviors） | **102 passed**（其中 new p2_help 6 passed） |
| **UIA 运行时实测**（Windows PowerShell UIAutomation；`NFSTUDIO_HOME=D:\NinFenz\ux-p2-help-probe-data`，预写 `HomeOnboardingDone=true`；结果 `logs/ux-p2-help-runtime-probe-result.txt`） | 见下 |

UIA 实测关键行：`before_step1=False`（已完成标记生效、不自动弹导览）；`before_replay_link=True`、`before_inline_help=True`、`before_inline_tip=True`、`before_shell_help_link=True`；调用 `HelpLink` 的 InvokePattern → `help_link_invoked=true`，随后 `help_title=True`、`help_quick_heading=True`、`help_topic_home=True`、`help_shortcuts=True`、`help_changelog_heading=True`、`help_changelog_source=True`（含 CHANGELOG.md）、`help_changelog_link=True`、`help_replay_link=True`、`help_status_hint=True`；调用 Help 覆盖层 `HelpReplayTourLink`（AutomationId）→ `replay_invoked=true`、`after_step1=True`、`after_step1_title=True`（一张生产单，收好一次交付）、`after_next=True`、`after_help_closed=True`、`after_help_intro_gone=True`、`settings_still_done=True`（重看后完成标记仍为 true）。探针脚本：`logs/ux-p2-help-runtime-probe.ps1`，临时数据根在探针末尾清理。

## 验证过程中的偏差 / 注意
- 先按字面用 `dotnet build … -p:Platform=x64` 试了一次，遇到 **MSB4062**：dotnet SDK 9.0.321 缺 `Microsoft.Build.Packaging.Pri.Tasks.dll` 的 Appx/PRI 任务（仓库 `app/windows/README.md` 已写明：WinUI 构建必须用 VS 的 MSBuild，`dotnet build` 会缺 Appx/PRI 目标）。随后改用 VS 2022 Community 的 `MSBuild.exe`，即上表 exit 0。这是工具链选择问题，不是代码编译错误。
- UIA 探针第一次用名字找「重看 3 步导览」时命中背景 Home 中同名链接（不是本批 bug，但说明两处同名链接在 UIA 树里都可见）；已改为按 Help 覆盖层的 AutomationId `HelpReplayTourLink` 点击并复核关闭/标记，最终结果见上。
- 运行期只验证了帮助入口、内容、重看导览；**没有**在探针里点「打开完整更新日志」（会拉起外部应用），其本地 shell 打开 + GitHub 回退路径只有静态/编译证据；**没有**做真实键盘 F1 注入（F1 加速键是 XAML 静态声明 + 编译通过，入口通过 HelpLink 点击验证）；英文 UI 只做了 Core 单测与静态 key 完整度检查，未做英文运行时截图。

## 残留（如实）
1. 更新日志预览是仓库根 CHANGELOG.md 的**第一个 H2 节前 5 条 bullet**（当前是 `[未发布]` 的长条目，文案为仓库原文；不是 Windows 专属更新日志）。「历史版本」不对应用单独汇总；如需按版本浏览/折叠需后续迭代。
2. 「打开完整更新日志」依赖 Windows 对 `.md` 的文件关联；无关联时 `Process.Start` 失败会回退 GitHub URL（需要联网，验证未覆盖该回退点击）。
3. 帮助面板不含插画/图标（P2-2 只做 help/tour/changelog；插画属 P2-3 范围）；不新增 About 页面/设置页入口（避免动 82 Page / 1893 x:Uid / 1939 静态文本 / 685 Button 基线）。设置页未加 changelog 链接（统一从顶部工具条「帮助」或 F1 进入）。
4. 帮助面板内容在首次打开时构建一次并缓存（`_helpBuilt`），运行中 CHANGELOG 不会热更新（重启应用生效）；与其他覆盖层一样，没有做真机读屏器（Narrator）逐项播报验证；没有新做全量 `test_windows_*.py` 扫（只跑了上列相关门；gates_freshness 等外部台账门不在本批范围）。
5. 工作区在我开始时已有 `app/results/GATES.json`、`app/results/SELF_AUDIT.json` 的并发改动（非本批产生，未触碰）；此外 lead/其他代理可能仍有未提交文件。本批未 commit。
6. `HomeTourReplay` 是进程级静态一次性请求：两个 MainWindow 同时存在时共享同一 pending 标志（极端并发下可能被另一窗口的 Home 先消费）；单窗口正常路径由 UIA 验证。
