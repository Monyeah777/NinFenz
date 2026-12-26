# SUBAGENT UX P1-2 CLOSURE REPORT — 保存/撤销/重做可见性与 Ctrl+S 收口

- 时间线：`tree=tree-9feff3696d8fd064`；`task=ux-p1-2`；agent `ux-p12-save-closure`。
- 仓库：`D:\NinFenz`，HEAD `4cc6434a6a50cb801bf6140c64d1adcce01b9be5`。**未 commit**；未改 `GATES.json` / `SELF_AUDIT.json` / baseline / threshold / conftest / tests list。
- 工作区其它改动（`app/core/src/projection_graph.rs`、`app/results/GATES.json`、`app/results/SELF_AUDIT.json`、`.ptc-tmp/`、`SUBAGENT-A05-REPORT.md`、`ux-p2-share-out/`）是并行会话的，本报告不认领。

## 做了什么

### 1. Ctrl+S 全覆盖（只接既有真实保存动作，不新建保存语义）

| 页面 | Ctrl+S 绑定 | 既有保存动作（同一 handler） | 真实落点 |
|---|---|---|---|
| 我的动作 `MyActionsPage` | `Page.KeyboardAccelerators` Ctrl+S → `OnSaveAccel` | `OnSave`（「保存我的动作」） | `MyActionsService.Save` → core `my-action-save`；仍走原 confirm+reason 写门，写 `my-actions/actions/*.json` + versions/v1 |
| 从目标倒推 `OrdersPage` | Ctrl+S → `OnGoalSaveAccel` | `OnFromGoalSaveStatement`（「保存陈述修改」） | `OrdersGoalViewModel.SaveStatement` → core `order-proposal-edit`（`set_requirement`），**提案内存内变更、不落盘**；只有「确认建单（draft）」的 `GoalProposalCreate` 才写生产单 |
| 分享 `SharePage` | Ctrl+S → `OnSaveAccel` | `OnSaveFile`（「Save .md file」） | 真实 `AtomicFile.WriteAllText(share/share-*.md, markdown)`；不是 Save card SVG（那个仍走原按钮） |
| 工作台 `WorkbenchPage` | **原来已有** `Ctrl+S → OnSaveAccel → OnSaveBlock`（未改绑定） | `OnSaveBlock`（「保存块」） | `IadeWorkspaceService.UpdateBlock` → core `iade-update-block`，写回所选块；Ctrl+Enter 装配/校验不是保存，未改绑 |

- 四个 handler 都 `args.Handled = true` 后委托既有保存 handler，没有第二份保存实现，没有绕过 confirm/reason/摘要门。
- MyActions 的 Ctrl+S 是「保存我的动作」(OnSave) 而非 Update（更新新版本仍由原按钮/原 handler 负责）。
- OrdersGoal 的「保存陈述修改」是 core 的真实纯计算 op（重算 proposal_digest），但不是持久化；页面只在 `FromGoalStatusText`/需求行显示结果，**不**调用 `ShellActivity.ReportSaved`，不冒充已落盘。

### 2. 复用并扩展现有保存状态通知 / ShellSaveText

- `MainWindow.ActionHistory.cs`：`RenderShellSaveState` 的显示条件由「仅 MyActions 页」改为 `state.HasStatus`；`OnShellPageChanged` 在换页时若仍有保存状态则 `ShellActivity.ResetSave()`，避免上一页的「已保存」跨页显示。`_currentPageKey` 保留给截图脱敏逻辑。
- 新增壳层保存状态上报：`SharePage.OnSaveFile` → `ReportSaving()` → 成功 `ReportSaved(Path.GetFileName(path))` / 异常 `ReportSaveFailed(ex.Message)`；`WorkbenchPage.OnSaveBlock` → `ReportSaving()` → 成功 `ReportSaved(block)` / 失败 `ReportSaveFailed(error.code)`。
- `MyActionsPage` 原有的 Dirty / Saving / Saved / Failed 上报保持不变（仍是 2 处 save/update 调用各一套）。
- 换页后旧保存状态被清掉；四页都经现有 `ShellActivity` 总线 → `ShellSaveText`，不直接碰 MainWindow 控件。

### 3. UI 文案（resw + UxText / x:Uid，双语言）

- `zh-CN/Resources.resw` 与 `en-US/Resources.resw` 同步：`MyActionsPage_HelpText.Text`、`OrdersPage_TextBlock_04.Text`、`SharePage_TextBlock_02.Text` 加 Ctrl+S 说明；对应 XAML fallback 文本同步。
- `python scripts/windows_i18n_lint.py --check` → `{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 0, "baseline_cjk_code_literals": 0}`。

### 4. 静态门与真窗 UIA/键盘注入测试

- 新增 `app/tests/test_windows_ux_save_shortcuts.py`（6 条）：四页 Ctrl+S 加速键与 handler 委托；走真实保存服务而非假状态；ShellSaveText 泛化 + 换页 ResetSave；四页 ShellActivity 上报；zh/en resw + XAML 都有 Ctrl+S；真窗 UIA 脚本存在且含必要 token。
- `app/tests/test_windows_ux_undo.py` 更新（不是放水）：去掉 `_currentPageKey == nameof(MyActionsPage)` 旧断言，换成 `var show = state.HasStatus;` + 换页 `if (ShellActivity.Save.State.HasStatus) ShellActivity.ResetSave();`；补 MyActions `OnSaveAccel` 复用 `OnSave` 的断言；`test_undo_is_not_claimed_for_non_journal_writes` 改为断言新的诚实边界（`Workbench Ade Rollback` + `Ctrl+S 由各页自己的 KeyboardAccelerator ... 不进入撤销栈`）。
- 新增 `scripts/windows_ux_p12_uia.ps1`（UTF-8 BOM，Windows PowerShell 5.1；真窗 `UIAutomationClient` + `SendKeys` 系统键盘注入）。它在 `.nf-logs/ux-p12-uia-data` 建一次性数据根：写 canonical `nf-ai-doc/1`、用真 core 跑 `action-preview`+`action-apply` 造 applied journal、用 `iade-import-text` 造一块文档；然后启真实 `NFStudio.App.exe`，UIA 找控件、SendKeys 注键、回读磁盘字节验证。

#### 真窗 UIA 实跑通过项（29 个 PASS，0 FAIL；日志 `logs/ux-p12-uia-smoke.log`）

- 撤销/重做：种子 applied 动作下 ShellBar 显示 `可撤销：编辑槽位 · drafts/doc.json`（无 digest）、Undo 可用/Redo 禁用；**Ctrl+Z** 后状态 `已撤销…`、磁盘 target 从 `New slot one (uia).` 回到 `Old slot one.`、Redo 可用；**Ctrl+Y** 后字节回到 `New slot one (uia).`；**Ctrl+Shift+Z** 也完成重做。
- 文本输入让位：焦点真的在 `SpecBox` TextBox 时 **Ctrl+Z 不回退 journal target**、壳层仍显示可撤销；证明 `IsShellHistoryShortcutBlocked`/焦点判断在真窗生效。
- MyActions：UIA 填 read-proof 规格 → ShellSaveText 显示 `未保存的修改`；填原因 + 勾 confirm 后在 TextBox 焦点下 **Ctrl+S** → `ResultText` 出现 `my-action save … read-proof`、ShellSaveText=`已保存：read-proof`、`my-actions/actions` 真落 1 个 action 文件。
- 换页清状态：从 MyActions 去 Workbench 后 ShellSaveText 消失（无陈旧）。
- Workbench：选文档/块、改 `BlockText` 后 **Ctrl+S** → ShellSaveText=`已保存：b_iade-240-0`、`iade/blocks/*.json` 回读含 `Updated by real Ctrl+S UIA.`。
- Share：走真实 Editor `BuildButton` 产出 markdown（`装配完成：Markdown … 字符`）→ 打开 Share → **Ctrl+S** → `share/share-*.md` 真落盘且含装配正文；ShellSaveText=`已保存：share-….md`。
- OrdersGoal：设 goal fixtures → 分析 → 选需求 → 改陈述 → **Ctrl+S** → `已改写 req:1 的 statement`、需求行显示新陈述；同时断言 ShellSaveText 始终缺失（该提案不落盘，不冒充已保存）。

## 验证表（结果 / 命令 / 日志）

| 项 | 结果 | 证据 |
|---|---|---|
| MSBuild Release x64 | **exit 0**（CoreClient → App.Core → App 生成） | `logs/ux-p12-msbuild.log` |
| Core tests `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release` | **exit 0**，末行 PASS | `logs/ux-p12-core-tests.log` |
| `python scripts/windows_i18n_lint.py --check` | ok=true, xaml_untagged=0, **cjk_code_literals=0** | 本次工具输出（targeted 内 test_windows_i18n_lint 通过） |
| `python scripts/windows_internal_quality_ratchet.py --check` | ok（20 metrics <= baseline） | 同上 |
| 定向静态门（new save_shortcuts + ux_undo + xaml_wellformed + i18n_resources + i18n_lint + internal/quality ratchet） | **45 passed** | `logs/ux-p12-targeted-gates.log` |
| 全部 Windows 静态门 `pytest app/tests/test_windows_*.py` | **651 passed, 1 failed**；唯一红：`test_windows_gates_freshness_green_blocking`（GATES/SELF_AUDIT head=`7623f7d…` != HEAD=`4cc6434a…`，既有陈旧，本任务按约束未改这两个文件） | `logs/ux-p12-all-windows-gates.log` |
| 真窗 UIA + 键盘注入 `powershell -File scripts/windows_ux_p12_uia.ps1` | **uia-p12: PASS**，29 PASS / 0 FAIL，exit 0 | `logs/ux-p12-uia-smoke.log` |

## 诚实边界 / 未覆盖

- **OrdersGoal 没有 durable 保存语义**：`order-proposal-edit` 只把新 proposal 留在 `OrdersGoalPanelViewModel._proposal`（内存 + 本地 `_history`），换页/重启即失；Ctrl+S 只等同于页内「保存陈述修改」按钮（same core op）。真实落盘只有「确认建单（draft）」→ `GoalProposalCreate` → 写 `orders/*.json`。若产品想要「Ctrl+S 保存提案为可恢复草稿」，需要新增 core 持久化 op，本批不造假。
- **Workbench 的 Ctrl+S 本来就是保存块**（未改绑）；「装配并校验」只写内存并可选 provenance，不是持久化保存，未拿它冒充 Ctrl+S。
- **Share 的 Ctrl+S 是保存 .md**，不含 Save card SVG；Share 的「Undo last card」/ 导出历史「Redo last」/ OrdersGoal 的「撤销上一步」仍为各自页内语义，不在壳层 Ctrl+Z 撤销栈。
- 撤销/重做仍只覆盖 action journal 动作（slot-edit / block-rewrite / suggestion-insert）；MyActions save/update/run、Share card undo、Workbench Ade Rollback 不进撤销栈（文档注释与静态门都按此写）。Ctrl+S 写出的文件不在撤销栈。
- MyActions 的 Ctrl+S 复用 Save（新建）；Update（新版本）仍靠原按钮，未另设快捷键。
- 真窗 UIA 测试是独立的 PowerShell 脚本（要求已构建 Release exe + 真桌面），**未接进 CI/pytest 自动执行**；pytest 侧只做脚本存在与 token 的静态门。本次实跑通过不代表 CI 环境可跑。
- 换页清状态后，之前页的 ShellSaveText 记录不再可见（只保留页内状态文本）；这是有意的「不跨页冒充」。多个 MainWindow 共用静态 `ShellActivity.Save` 的既有设计未改。
- 唯一未绿 Windows 门是既有的 GATES/SELF_AUDIT freshness：按约束不能改 `GATES.json`/`SELF_AUDIT.json`，也不能 commit，因此需要 lead 在最终提交后刷新 GATES/SELF_AUDIT（或按既有流程处理）。

## 文件清单（本任务改动）

| 状态 | 文件 |
|---|---|
| M | `app/windows/src/NFStudio.App/MainWindow.ActionHistory.cs` |
| M | `app/windows/src/NFStudio.App/Pages/MyActionsPage.xaml` |
| M | `app/windows/src/NFStudio.App/Pages/MyActionsPage.xaml.cs` |
| M | `app/windows/src/NFStudio.App/Pages/OrdersPage.xaml` |
| M | `app/windows/src/NFStudio.App/Pages/OrdersPage.xaml.cs` |
| M | `app/windows/src/NFStudio.App/Pages/SharePage.xaml` |
| M | `app/windows/src/NFStudio.App/Pages/SharePage.xaml.cs` |
| M | `app/windows/src/NFStudio.App/Pages/WorkbenchPage.xaml.cs` |
| M | `app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw` |
| M | `app/windows/src/NFStudio.App/Strings/en-US/Resources.resw` |
| M | `app/tests/test_windows_ux_undo.py` |
| A | `app/tests/test_windows_ux_save_shortcuts.py` |
| A | `scripts/windows_ux_p12_uia.ps1` |
| A | 本报告 |
| A | `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/ux-p12-*.log`（msbuild / core-tests / targeted-gates / all-windows-gates / uia-smoke） |

## 可标 done 程度

**建议 `ux-p1-2` 标 done（任务范围内）**：保存状态/撤销重做可见性、Ctrl+Z/Y/Shift+Z 与 Ctrl+S 的页面覆盖、双语言 UI 文案、静态门、Core tests、真窗 UIA+键盘注入 都有本轮实测证据。附条件：全量 windows gates 仅余 `gates_freshness` 红（既有 GATES/SELF_AUDIT head 陈旧，按本任务约束不可动、且未 commit）；lead 提交后需刷新 GATES/SELF_AUDIT 才能全绿。
