using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using NFStudio.App.Core.Sharing;
using NFStudio.App.Pages;

namespace NFStudio.App;

/// <summary>
/// UX P1-2 壳层保存/撤销/重做可见性与快捷键：
/// - Ctrl+Z 撤销、Ctrl+Y / Ctrl+Shift+Z 重做：作用于 V6-47 动作 journal 的最近 applied / undone 动作；
///   文本框/富文本/搜索框聚焦时让给控件自己的文本撤销，覆盖层打开时不抢键；
/// - 撤销/重做写门仍走 core 的 action-undo / action-redo（confirm=true，摘要/顺序/保护锁由核心复核）；
/// - 壳层状态条显示下一步可撤销/可重做的动作（动作类别 + target 路径，不显示 digest/V6 编号）；
/// - 保存状态（未保存/保存中/已保存/保存失败）经 ShellActivity 显示在壳层；导航换页时清空，避免陈旧状态跨页；
/// - 「我的动作」链接进入 MyActionsPage；刷新读 action-sessions/journal。
/// 覆盖：只覆盖 action journal 里的动作（slot-edit / block-rewrite / suggestion-insert）。
/// 不覆盖：MyActions 的 save/update/run、OrdersGoal 提案撤销、SharePage 撤销卡片、Workbench Ade Rollback（各自页内状态）。
/// Ctrl+S 由各页自己的 KeyboardAccelerator 接既有保存动作（MyActions / OrdersGoal / Share / Workbench），不进入撤销栈。
/// </summary>
public sealed partial class MainWindow
{
    private ActionUndoState _undoState = ActionUndoState.Empty;
    private bool _undoBusy;
    private string _actionNotice = "";
    private string _currentPageKey = "";
    private bool _actionHistoryHooked;

    /// <summary>窗口构造末尾调用：订阅保存状态与 journal 变更通知，渲染初始状态。</summary>
    private void InitializeActionHistory()
    {
        if (_actionHistoryHooked) return;
        _actionHistoryHooked = true;
        ShellActivity.SaveStateChanged += OnShellSaveStateChanged;
        ShellActivity.ActionJournalChanged += OnActionJournalChanged;
        Closed += (_, _) =>
        {
            ShellActivity.SaveStateChanged -= OnShellSaveStateChanged;
            ShellActivity.ActionJournalChanged -= OnActionJournalChanged;
        };
        RenderActionHistory();
        RenderShellSaveState();
    }

    private void OnShellSaveStateChanged(ShellSaveState state)
    {
        if (DispatcherQueue.HasThreadAccess) RenderShellSaveState();
        else DispatcherQueue.TryEnqueue(RenderShellSaveState);
    }

    private void OnActionJournalChanged()
    {
        if (DispatcherQueue.HasThreadAccess) RefreshActionHistory();
        else DispatcherQueue.TryEnqueue(() => RefreshActionHistory());
    }

    /// <summary>壳层保存状态：显示当前页报告的保存状态；导航换页时重置，别页不冒充全局保存态。</summary>
    private void RenderShellSaveState()
    {
        if (ShellSaveText is null) return;
        var state = ShellActivity.Save.State;
        var show = state.HasStatus;
        var text = show ? state.Text : "";
        ShellSaveText.Text = text;
        ShellSaveText.Visibility = show ? Visibility.Visible : Visibility.Collapsed;
        AutomationProperties.SetName(ShellSaveText, text);
    }

    /// <summary>导航到新页面：清空上一页的保存状态（避免跨页陈旧）；刷新可撤销栈。</summary>
    private void OnShellPageChanged(string pageKey)
    {
        _currentPageKey = pageKey ?? "";
        if (ShellActivity.Save.State.HasStatus) ShellActivity.ResetSave();
        RenderShellSaveState();
        RefreshActionHistory(clearNotice: true);
    }

    /// <summary>核心刚就绪时补一次快照。</summary>
    private void OnCoreReadyForActionHistory()
    {
        if (!_actionHistoryHooked) return;
        RefreshActionHistory();
    }

    private void OnShellHistoryRefreshClick(object sender, RoutedEventArgs e) => RefreshActionHistory(clearNotice: true);

    private void OnShellHistoryClick(object sender, RoutedEventArgs e)
        => ContentFrame.Navigate(typeof(MyActionsPage), _svc);

    private void OnUndoClick(object sender, RoutedEventArgs e) => RunUndo();
    private void OnRedoClick(object sender, RoutedEventArgs e) => RunRedo();

    /// <summary>文本框/富文本/搜索框聚焦时，Ctrl+Z/Ctrl+Y 留给控件自己的文本撤销。</summary>
    private bool IsTextInputFocused()
    {
        var xamlRoot = RootGrid.XamlRoot;
        if (xamlRoot is null) return false;
        var focused = FocusManager.GetFocusedElement(xamlRoot);
        return focused is TextBox or RichEditBox or PasswordBox or AutoSuggestBox;
    }

    /// <summary>覆盖层打开或文本控件聚焦时，壳层快捷键让位（不置 Handled）。</summary>
    private bool IsShellHistoryShortcutBlocked()
        => ExpertWorkbenchPanel.Visibility == Visibility.Visible
           || CommandSearchOverlay.Visibility == Visibility.Visible
           || HelpOverlay.Visibility == Visibility.Visible
           || ReviewPane.Visibility == Visibility.Visible
           || IsTextInputFocused()
           || IsFocusOutsideRootForShortcut();

    private void OnUndoAccelerator(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        if (IsShellHistoryShortcutBlocked()) return;
        args.Handled = true;
        RunUndo();
    }

    private void OnRedoAccelerator(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        if (IsShellHistoryShortcutBlocked()) return;
        args.Handled = true;
        RunRedo();
    }

    /// <summary>读 sessions → 最近候选会话的 journal → 投影可撤销/可重做（同步，本地小文件）。</summary>
    private bool ReloadActionUndoState()
    {
        var svc = _svc.AiActions;
        if (svc is null || _coreState != CoreLoadState.Ready)
        {
            _undoState = ActionUndoState.Empty;
            return false;
        }
        try
        {
            var sessions = svc.Sessions();
            if (!sessions.Ok)
            {
                _undoState = ActionUndoState.Empty;
                _actionNotice = ActionUndoCopy.Failed(sessions.Error?.Code ?? "", sessions.Error?.Message ?? "");
                return false;
            }
            var sessionList = ActionUndoInputFactory.Sessions(sessions);
            if (sessionList is null) { _undoState = ActionUndoState.Empty; return true; }
            // A-02：JSON 读取收敛到 Core 的 typed 输入工厂；壳层只做候选选择与服务调用。
            var inputs = new List<ActionJournalInput>();
            foreach (var sid in ActionUndoPlanner.CandidateSessionIds(sessionList, ActionUndoPlanner.DefaultMaxSessions))
            {
                var journal = svc.Journal(sid);
                var input = ActionUndoInputFactory.Journal(sid, journal);
                if (input is not null) inputs.Add(input);
            }
            _undoState = ActionUndoPlanner.FromJournals(inputs);
            return true;
        }
        catch (Exception ex)
        {
            _undoState = ActionUndoState.Empty;
            _actionNotice = ActionUndoCopy.Failed("", ex.Message);
            return false;
        }
    }

    /// <summary>刷新可撤销栈并重绘；清空上一条结果提示（导航/手动刷新时）。</summary>
    private void RefreshActionHistory(bool clearNotice = false)
    {
        if (_undoBusy) return;
        if (clearNotice) _actionNotice = "";
        ReloadActionUndoState();
        RenderActionHistory();
    }

    private void RenderActionHistory()
    {
        if (UndoLink is null) return;
        UndoLink.Content = ActionUndoCopy.UndoButton();
        RedoLink.Content = ActionUndoCopy.RedoButton();
        HistoryLink.Content = ActionUndoCopy.HistoryLink();
        HistoryRefreshLink.Content = ActionUndoCopy.RefreshLink();

        UndoLink.IsEnabled = _undoState.CanUndo && !_undoBusy;
        RedoLink.IsEnabled = _undoState.CanRedo && !_undoBusy;
        HistoryRefreshLink.IsEnabled = !_undoBusy;

        var scope = UxText.Get("UxCode_Polish_ScopeHint");
        var undoTip = AppSettings.ScreenshotMode ? scope : ActionUndoCopy.UndoTooltip(_undoState) + " " + scope;
        var redoTip = AppSettings.ScreenshotMode ? scope : ActionUndoCopy.RedoTooltip(_undoState) + " " + scope;
        AutomationProperties.SetName(UndoLink, undoTip);
        AutomationProperties.SetName(RedoLink, redoTip);
        ToolTipService.SetToolTip(UndoLink, undoTip);
        ToolTipService.SetToolTip(RedoLink, redoTip);
        AutomationProperties.SetName(HistoryLink, ActionUndoCopy.HistoryTooltip());
        ToolTipService.SetToolTip(HistoryLink, ActionUndoCopy.HistoryTooltip());
        AutomationProperties.SetName(HistoryRefreshLink, ActionUndoCopy.RefreshTooltip());
        ToolTipService.SetToolTip(HistoryRefreshLink, ActionUndoCopy.RefreshTooltip());

        var status = _actionNotice.Length > 0 ? _actionNotice : ActionUndoCopy.Status(_undoState);
        // P2-4：截图模式把动作状态里的路径/编号/错误码脱敏（普通模式原样）。
        var shown = AppSettings.ScreenshotMode ? ShareSafeText.Sanitize(status) : status;
        ActionStatusText.Text = shown;
        AutomationProperties.SetName(ActionStatusText, shown);
    }

    /// <summary>撤销最近 applied 动作（core action-undo，confirm=true；只对所选 action_id+session_id 生效）。</summary>
    private void RunUndo()
    {
        if (_undoBusy) { _actionNotice = ActionUndoCopy.Busy(); RenderActionHistory(); return; }
        if (_coreState != CoreLoadState.Ready || _svc.AiActions is null)
        {
            _actionNotice = ActionUndoCopy.CoreNotReady();
            RenderActionHistory();
            return;
        }
        _undoBusy = true;
        try
        {
            var shown = _undoState.Undo;
            if (!ReloadActionUndoState()) return;
            var cand = _undoState.Undo;
            if (shown != cand) { _actionNotice = UxText.Get("UxCode_Polish_ActionChanged"); return; }
            if (cand is null) { _actionNotice = ActionUndoCopy.NothingToUndo(); return; }
            var res = _svc.AiActions.Undo(cand.ActionId, cand.SessionId, true);
            if (res.Ok)
            {
                _actionNotice = ActionUndoCopy.Undone(cand);
                ReloadActionUndoState();
            }
            else
            {
                _actionNotice = ActionUndoCopy.Failed(res.Error?.Code ?? "", res.Error?.Message ?? "");
            }
        }
        catch (Exception ex)
        {
            _actionNotice = ActionUndoCopy.Failed("", ex.Message);
        }
        finally
        {
            _undoBusy = false;
            RenderActionHistory();
        }
    }

    /// <summary>重做最近 undone 动作（core action-redo，confirm=true；target 摘要与顺序由核心复核）。</summary>
    private void RunRedo()
    {
        if (_undoBusy) { _actionNotice = ActionUndoCopy.Busy(); RenderActionHistory(); return; }
        if (_coreState != CoreLoadState.Ready || _svc.AiActions is null)
        {
            _actionNotice = ActionUndoCopy.CoreNotReady();
            RenderActionHistory();
            return;
        }
        _undoBusy = true;
        try
        {
            var shown = _undoState.Redo;
            if (!ReloadActionUndoState()) return;
            var cand = _undoState.Redo;
            if (shown != cand) { _actionNotice = UxText.Get("UxCode_Polish_ActionChanged"); return; }
            if (cand is null) { _actionNotice = ActionUndoCopy.NothingToRedo(); return; }
            var res = _svc.AiActions.Redo(cand.ActionId, cand.SessionId, true);
            if (res.Ok)
            {
                _actionNotice = ActionUndoCopy.Redone(cand);
                ReloadActionUndoState();
            }
            else
            {
                _actionNotice = ActionUndoCopy.Failed(res.Error?.Code ?? "", res.Error?.Message ?? "");
            }
        }
        catch (Exception ex)
        {
            _actionNotice = ActionUndoCopy.Failed("", ex.Message);
        }
        finally
        {
            _undoBusy = false;
            RenderActionHistory();
        }
    }
}
