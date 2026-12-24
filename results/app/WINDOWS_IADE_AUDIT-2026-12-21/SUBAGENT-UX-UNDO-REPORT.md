# SUBAGENT UX UNDO REPORT — UX P1-2 保存/撤销/重做可见性与快捷键

- 时间线：`tree=tree-9feff3696d8fd064`；`task=ux-p1-2`；agent `ux-undo`。
- 仓库：`D:\NinFenz`。**未 commit / 未 reset**；未改 baseline / threshold / `GATES` / `SELF_AUDIT` / `conftest` / tests list；ratchet 只跑 `--check`。
- 只改 `app/windows/src/**`、`app/windows/tests/**`（Core tests）、新增 `app/tests/test_windows_ux_undo.py` 与本报告；另有一批并发 agent 在改 Workbench/Combo/UxText/resw，不在本报告范围内。

## 文件

| 状态 | 文件 | 说明 |
|---|---|---|
| A | `app/windows/src/NFStudio.App.Core/ActionUndo.cs` | 纯逻辑：动作 journal → 可撤销/可重做候选 + 本地化文案（用 `JsonElement`，无 WinUI 依赖） |
| A | `app/windows/src/NFStudio.App.Core/ShellSaveStatus.cs` | 保存状态机（Idle/Dirty/Saving/Saved/Failed）+ 页面→壳层通知总线 `ShellActivity` |
| A | `app/windows/src/NFStudio.App/MainWindow.ActionHistory.cs` | 壳层撤销/重做/保存状态接线：快捷键、按钮、状态文案、刷新、文本框/覆盖层让位 |
| M | `app/windows/src/NFStudio.App/MainWindow.xaml` | Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z 加速键；ShellBar 第三列：保存状态、可撤销提示、撤销/重做/我的动作/刷新（全部 HyperlinkButton/TextBlock，未新增 `<Button>`） |
| M | `app/windows/src/NFStudio.App/MainWindow.xaml.cs` | 构造末尾 `InitializeActionHistory()`；`SetCoreState(Ready)` → 刷新可撤销栈 |
| M | `app/windows/src/NFStudio.App/MainWindow.Navigation.cs` | 导航后 `OnShellPageChanged(pageKey)`：刷新可撤销栈、保存状态只在 MyActions 页显示 |
| M | `app/windows/src/NFStudio.App/Pages/AiActionsPage.xaml.cs` | apply/undo/redo/session-undo 成功后 `ShellActivity.NotifyActionJournalChanged()` |
| M | `app/windows/src/NFStudio.App/Pages/MyActionsPage.xaml.cs` | 规格框改动→Dirty；save/update→Saving→Saved/Failed；回填/加载时 ResetSave；不新增 XAML 控件/文本 |
| A | `app/windows/tests/NFStudio.App.Core.Tests/ActionUndoTests.cs` | 纯逻辑单测（投影/选择/文案/状态机/总线） |
| M | `app/windows/tests/NFStudio.App.Core.Tests/Program.cs` | 注册 `ActionUndoTests.Run(Check);` |
| A | `app/tests/test_windows_ux_undo.py` | P1-2 静态合同 10 条 |

## 做了什么

1. **全局撤销/重做快捷键（壳层）**：`MainWindow.xaml` 的 `RootGrid.KeyboardAccelerators` 新增 Ctrl+Z → `OnUndoAccelerator`、Ctrl+Y / Ctrl+Shift+Z → `OnRedoAccelerator`；原 Ctrl+K、Ctrl+B 不变。`MainWindow.ActionHistory.cs` 用按钮同一路径执行：读取 `AiActionsService.Sessions()` → 最多 12 个最近更新且有 applied/undone 的会话 `Journal()` → `ActionUndoPlanner.FromJournals` 投影候选 → `AiActionsService.Undo/Redo(actionId, sessionId, confirm:true)`。写门仍由 core 复核（摘要、顺序、保护锁、journal 校验）；失败把 core 的 code+message 显示在状态区。
2. **可撤销动作可见性（所有页面壳层）**：ShellBar 新增 `ActionStatusText`（「可撤销：编辑槽位 · drafts/doc.json」/「可重做：…」/「没有可撤销的动作」/「已撤销：…（Ctrl+Y 可重做）」）；`UndoLink`/`RedoLink` 的 `IsEnabled` 随状态变化，tooltip 与 AutomationProperties.Name 写明 Ctrl+Z / Ctrl+Y 及目标动作；`HistoryRefreshLink` 手动刷新；`HistoryLink` 进入「我的动作」。动作类别经 `ActionUndoCopy.KindLabel` 映射成用户词（编辑槽位/改写块/插入建议），不显示 V6 编号/digest。
3. **「我的动作」编辑器保存状态可见性**：`MyActionsPage` 的规格框 `TextChanged`（未在回填时）→ `ShellActivity.ReportDirty()`；保存/更新前 `ReportSaving()`，成功 `ReportSaved(name)`，失败 `ReportSaveFailed(code)`；`ResetSave()` 在导航/Show 回填后。壳层 `ShellSaveText` 只在「我的动作」页显示（未保存的修改 / 保存中… / 已保存：name / 保存失败：NF-MA-004），其它页面隐藏，不冒充全局保存态。
4. **与「我的动作」打通**：壳层 `HistoryLink` 直接 `ContentFrame.Navigate(typeof(MyActionsPage))`；AI 动作页写入成功后通知壳层刷新可撤销栈（不用手动刷新）。MyActions 的 save/update 是 shell 保存状态的来源。
5. **不让 Ctrl+Z 破坏文本编辑**：`IsShellHistoryShortcutBlocked()` 在 `ExpertWorkbenchPanel`/`CommandSearchOverlay` 打开或焦点在 `TextBox/RichEditBox/PasswordBox/AutoSuggestBox` 时直接 `return`（不设 Handled，交给控件自己的文本撤销）；点击壳层「撤销/重做」按钮不受此限制。
6. **棘轮受控**：`ActionUndo.cs` / `ShellSaveStatus.cs` 不引用 WinUI，也不引入 JsonNode/JsonObject/GetValue<T>；投影层用 `JsonElement`（MainWindow 用 `JsonSerializer.SerializeToElement` 转换）；`FromJournals` < 60 行、`RenderShow` 保持 < 60 行（`_fillingSpec` 守卫压到一行）。

## 覆盖页面 / 缺失（如实）

| 范围 | 状态 |
|---|---|
| 壳层（任意页面）Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z 与撤销/重做/我的动作/刷新入口 | 已接 |
| V6-47 动作 journal：slot-edit / block-rewrite / suggestion-insert 的 applied / undone 动作 | 已覆盖（核心 Undo/Redo confirm=true；读路径只做选择，真写门在 core） |
| AI 动作页 apply/undo/redo/session-undo 后壳层状态更新 | 已通知刷新 |
| 「我的动作」页 save/update 的保存状态（未保存/保存中/已保存/失败） | 已覆盖；**仅显示在本页** |
| 「我的动作」的 save/update 本身、my-action-run 的各步写操作 | **不可撤销/重做**：core 的 my-action-run 直接 `ops::dispatch` 每步，不走 action journal（Rust 源码已核实） |
| OrdersPage 从目标倒推提案的「撤销上一步」（OrdersGoalPanelViewModel 本地 history） | 未接壳层 Ctrl+Z（页内按钮保持不变） |
| SharePage「Undo last card」、ExportPage「Redo last」、WorkbenchPage Ctrl+S / Ade Rollback 等 | 未接；仍各自页内语义 |
| previewed / rejected 动作、只读 query/validate（`journaled=false`） | 不进入撤销/重做栈 |
| 更多会话 | 只取 `updated_at` 最新的至多 12 个有 applied/undone 的会话；更旧的需去 AiActionsPage 用显式 action_id/session 操作 |
| 文本框/覆盖层聚焦时 | Ctrl+Z/Ctrl+Y 不触发壳层撤销（让给文本编辑/覆盖层）；用按钮仍可撤销 |
| 真机 UIA / 真实键盘注入 | **未做**：只有静态合同 + 纯逻辑单测；WinUI `KeyboardAccelerator` 的真实按键路径未在真窗验证 |

## 验证（证据）

| 项 | 结果 |
|---|---|
| MSBuild `NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` | **MSBUILD_EXIT=0**，无 error（CoreClient/App.Core/App 均生成） |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **CORE_EXIT=0**，PASS（含新增 `ActionUndoTests`） |
| `python scripts/windows_internal_quality_ratchet.py --check` | **ok（20 metrics <= baseline）** |
| `python scripts/windows_i18n_lint.py --check` | **ok: true, xaml_untagged 0, cjk_code_literals 2623 <= 2925** |
| `python -m pytest app/tests/test_windows_ux_undo.py` | **10 passed** |
| `pytest`：ux_undo + ux_shell + ux_responsive + ux_a11y + ux_terms + ux_design_gates + ux_states + ux_home + i18n_resources + i18n_lint + xaml_wellformed + quality_ratchet + internal_quality_ratchet | **80 passed** |

新单测 `ActionUndoTests` 覆盖：空 journal / 仅 previewed / applied / 最近 apply 胜出 / undo 后下一个 applied 与 redo 候选 / redo 后重新可撤销 / rejected+previewed 排除 / `journaled=false` 排除 / 坏 journal 不抛异常 / 跨会话按 apply seq 选候选 / 候选会话按 updated_at 倒序 + cap / zh+en 文案无内部术语 / `ShellSaveTracker` 状态迁移与 `ShellActivity` 通知顺序。

静态合同 `test_windows_ux_undo.py` 覆盖：加速键与 77 Button 基线不涨；ShellBar 内新控件、前景对比色、LiveSetting、读屏名；partial 的关键 token（confirm=true、CandidateSessionIds/FromJournals、文本框/覆盖层让位、MyActions 链接）；窗口生命周期/导航接线；Core 纯逻辑与状态机/总线；MyActionsPage 4 处保存状态调用；AiActionsPage 4 个写成功通知；新 Core tests 注册。

## 设计偏差 / 解释

- 撤销栈不是新的 UI 层：它只读 V6-47 的 append-only `action-sessions`/`action-journal`，不另存状态、不重算 digest；选择是纯函数，实际写由 core 的 undo/redo 守卫。
- Ctrl+Z/Ctrl+Y 按下即等同 AiActionsPage 的「撤销/重做」按钮（带 confirm=true），不是静默写：状态区在按键前就显示目标动作及 target 路径；失败原样显示 core 错误码。
- 「保存」不是全局保存：没有全局文档模型；本批只把「我的动作」编辑器的保存状态接进壳层（与 P1-2 的 MyActions 打通一致）。没有新增 Ctrl+S（各页已有自己的保存按钮/语义，WorkbenchPage 已有 Ctrl+S）。
- 只用新 Core 文件（`JsonElement`）避开内部质量棘轮：`JsonNode`/`JsonObject`/`GetValue<` 计数不涨，`member_blocks_ge_60` 不涨。

## 残留

1. 未做真窗 UIA 或真实键盘注入验证 Ctrl+Z/Ctrl+Y（WinUI Accelerator 已静态接线 + 纯逻辑投影/状态机已测；`KeyboardAccelerator` 在 TextBox 聚焦时是否先被控件消费也依赖框架顺序，本轮用 `IsShellHistoryShortcutBlocked` 兜底让位）。
2. MyActions save/update/run 不能撤销/重做；Order goal proposal undo / SharePage undo / Workbench save 未统一进壳层 Ctrl+Z（要「我的动作」全链路可撤销需要 core 层面把 my-action-run 步进接入 action journal，非本轮 app/windows/src 范围）。
3. 只取最多 12 个会话做全局选择；更旧会话可在 AiActionsPage 手动处理。
4. 保存状态仅 MyActions 页有（Dirty/Saving/Saved/Failed）；其它编辑页仍无统一保存态。
5. 未做真人可用性测试/截图；全量 Windows 静态门中 `gates_freshness` 可能因别人已提交新 HEAD（GATES/SELF_AUDIT 按约束未改）而红，与本次无关。
