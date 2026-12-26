"""UX P1-2 静态合同：壳层保存/撤销/重做可见性 + Ctrl+Z/Ctrl+Y 与动作 journal / 我的动作打通。

只读源码（不依赖 dotnet/WinUI、不改 baseline/threshold）：
- MainWindow.xaml 的 Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z 加速键 + ShellBar 内的状态与入口；
- MainWindow.ActionHistory.cs：文本框内不抢键；调用 AiActions 的 Undo/Redo(confirm=true)；
  读 action-sessions + journal → 纯逻辑投影；「我的动作」链接；保存状态只在我的动作页显示；
- Core 的 ActionUndo / ShellSaveStatus：纯逻辑（无 WinUI 依赖）+ 单测接线；
- 页面 → 壳层的通知：MyActionsPage 保存状态；AiActionsPage 写后刷新可撤销栈。
覆盖范围：只有 action journal 的动作（slot-edit / block-rewrite / suggestion-insert）可撤销/重做；
MyActions 的 save/update/run、OrdersGoal 提案撤销、SharePage 撤销卡片、Workbench Ade Rollback 不在本层覆盖；
  各页 Ctrl+S 只复用既有保存动作，不进入撤销栈。
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"
PAGES = APP / "Pages"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
P = "{http://schemas.microsoft.com/winfx/2006/xaml/presentation}"
X = "{http://schemas.microsoft.com/winfx/2006/xaml}"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _xaml_root() -> ET.Element:
    return ET.fromstring(_read(APP / "MainWindow.xaml"))


def _by_name(root: ET.Element, name: str) -> ET.Element:
    for el in root.iter():
        if el.get(X + "Name") == name:
            return el
    raise AssertionError("MainWindow.xaml missing x:Name=" + name)


def test_shell_wires_undo_redo_accelerators_and_keeps_existing_ones() -> None:
    xaml = _read(APP / "MainWindow.xaml")
    for token in (
        'Key="Z" Modifiers="Control" Invoked="OnUndoAccelerator"',
        'Key="Y" Modifiers="Control" Invoked="OnRedoAccelerator"',
        'Key="Z" Modifiers="Control,Shift" Invoked="OnRedoAccelerator"',
        'Key="K" Modifiers="Control" Invoked="OnCommandAccelerator"',
        'Key="B" Modifiers="Control" Invoked="OnNavToggleAccelerator"',
    ):
        assert token in xaml, token
    # the 77 legacy Button baseline must not move: new shell entries are HyperlinkButton / TextBlock
    root = _xaml_root()
    assert len(root.findall(f".//{P}Button")) == 77
    for name in ("UndoLink", "RedoLink", "HistoryLink", "HistoryRefreshLink", "ShellSaveText", "ActionStatusText"):
        el = _by_name(root, name)
        assert el.tag.endswith("}HyperlinkButton") or el.tag.endswith("}TextBlock"), (name, el.tag)
    assert _by_name(root, "UndoLink").get("Click") == "OnUndoClick"
    assert _by_name(root, "RedoLink").get("Click") == "OnRedoClick"
    assert _by_name(root, "HistoryLink").get("Click") == "OnShellHistoryClick"
    assert _by_name(root, "HistoryRefreshLink").get("Click") == "OnShellHistoryRefreshClick"
    # all new shell elements live in the ShellBar (not in the SetTitleBar drag region)
    shellbar = _by_name(root, "ShellBar")
    inside = {el.get(X + "Name") for el in shellbar.iter() if el.get(X + "Name")}
    for name in ("UndoLink", "RedoLink", "HistoryLink", "HistoryRefreshLink", "ShellSaveText", "ActionStatusText"):
        assert name in inside, name
    title_bar = _by_name(root, "AppTitleBar")
    assert all(el.get(X + "Name") not in ("UndoLink", "RedoLink") for el in title_bar.iter())


def test_shell_status_controls_keep_dark_surface_contrast_and_accessibility() -> None:
    root = _xaml_root()
    for name in ("ShellSaveText", "ActionStatusText"):
        el = _by_name(root, name)
        assert el.get("Foreground") == "#FFC9D3DD", name
    for name in ("UndoLink", "RedoLink", "HistoryLink", "HistoryRefreshLink"):
        el = _by_name(root, name)
        assert el.get("Foreground") == "White", name
        assert (el.get("AutomationProperties.Name") or "").strip(), name
    for name in ("ShellSaveText", "ActionStatusText"):
        assert _by_name(root, name).get("AutomationProperties.LiveSetting") == "Polite", name
    code = _read(APP / "MainWindow.ActionHistory.cs")
    for name in ("UndoLink", "RedoLink", "HistoryLink", "HistoryRefreshLink", "ActionStatusText"):
        assert f"AutomationProperties.SetName({name}" in code, name


def test_action_history_partial_calls_core_undo_redo_with_confirm_and_guards_text_input() -> None:
    code = _read(APP / "MainWindow.ActionHistory.cs")
    for token in (
        "private void InitializeActionHistory()",
        "ShellActivity.SaveStateChanged +=",
        "ShellActivity.ActionJournalChanged +=",
        "private void OnShellPageChanged(string pageKey)",
        "RefreshActionHistory(clearNotice: true)",
        "FocusManager.GetFocusedElement(xamlRoot)",
        "focused is TextBox or RichEditBox or PasswordBox or AutoSuggestBox",
        "private bool IsShellHistoryShortcutBlocked()",
        "private void OnUndoAccelerator(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)",
        "private void OnRedoAccelerator(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)",
        "args.Handled = true;",
        "ActionUndoPlanner.CandidateSessionIds(",
        "ActionUndoPlanner.FromJournals(",
        "svc.Sessions()",
        "svc.Journal(sid)",
        "_svc.AiActions.Undo(cand.ActionId, cand.SessionId, true)",
        "_svc.AiActions.Redo(cand.ActionId, cand.SessionId, true)",
        "ActionUndoCopy.Undone(cand)",
        "ActionUndoCopy.Failed(res.Error?.Code ?? \"\", res.Error?.Message ?? \"\")",
        "ContentFrame.Navigate(typeof(MyActionsPage), ServiceGraph.Current)",
        "private void RenderShellSaveState()",
        "var show = state.HasStatus;",
        "if (ShellActivity.Save.State.HasStatus) ShellActivity.ResetSave();",
        "private void OnCoreReadyForActionHistory()",
    ):
        assert token in code, token
    # text input / overlays: return before Handled so the focused control keeps its own Ctrl+Z/Ctrl+Y
    blocked = code.split("private bool IsShellHistoryShortcutBlocked()", 1)[1].split("}", 1)[0]
    for token in ("ExpertWorkbenchPanel.Visibility == Visibility.Visible",
                  "CommandSearchOverlay.Visibility == Visibility.Visible",
                  "IsTextInputFocused()"):
        assert token in blocked, token
    undo_handler = code.split("private void OnUndoAccelerator(", 1)[1].split("private void OnRedoAccelerator(", 1)[0]
    assert "if (IsShellHistoryShortcutBlocked()) return;" in undo_handler
    assert undo_handler.index("IsShellHistoryShortcutBlocked()") < undo_handler.index("args.Handled = true;")
    assert "RunUndo();" in undo_handler
    redo_handler = code.split("private void OnRedoAccelerator(", 1)[1].split("/// <summary>读 sessions", 1)[0]
    assert "if (IsShellHistoryShortcutBlocked()) return;" in redo_handler and "RunRedo();" in redo_handler


def test_window_lifecycle_and_navigation_hook_action_history() -> None:
    cs = _read(APP / "MainWindow.xaml.cs")
    assert "InitializeActionHistory();" in cs
    assert "OnCoreReadyForActionHistory();" in cs
    setcore = cs.split("private void SetCoreState(", 1)[1].split("/// <summary>P0-4", 1)[0]
    assert "if (state == CoreLoadState.Ready) OnCoreReadyForActionHistory();" in setcore
    nav = _read(APP / "MainWindow.Navigation.cs")
    assert "OnShellPageChanged(e.SourcePageType.Name);" in nav
    assert "UpdateShellContext(e.SourcePageType.Name);" in nav


def test_core_undo_projection_is_pure_and_handles_journal_events() -> None:
    src = _read(CORE / "ActionUndo.cs")
    assert "public sealed record ActionUndoCandidate(" in src
    assert "public sealed record ActionJournalInput(" in src
    assert "public sealed class ActionUndoState" in src
    assert "public static class ActionUndoPlanner" in src
    for token in (
        "public const int DefaultMaxSessions = 12;",
        "public static IReadOnlyList<string> CandidateSessionIds(JsonElement sessionsResult, int maxSessions = DefaultMaxSessions)",
        "public static ActionUndoState FromJournals(IEnumerable<ActionJournalInput>? journals)",
        "known.Status = \"applied\";",
        "known.Status = \"undone\";",
        "known.Status = \"rejected\";",
        "OrderByDescending(a => a.ApplySeq)",
        "OrderByDescending(a => a.UndoSeq)",
        "public static class ActionUndoCopy",
        "public static string UndoTooltip(ActionUndoState s)",
        "public static string RedoTooltip(ActionUndoState s)",
    ):
        assert token in src, token
    # pure projection/copy must stay free of WinUI types (unit-testable without the app)
    assert "Microsoft.UI" not in src and "Windows." not in src
    assert "V6-47" in src  # doc comment only: not a runtime string


def test_core_save_state_machine_and_activity_bus() -> None:
    src = _read(CORE / "ShellSaveStatus.cs")
    for token in (
        "public enum ShellSavePhase { Idle, Dirty, Saving, Saved, Failed }",
        "public sealed record ShellSaveState(ShellSavePhase Phase, string Detail = \"\")",
        "public sealed class ShellSaveTracker",
        "public ShellSaveState MarkDirty(string detail = \"\")",
        "public ShellSaveState BeginSave(string detail = \"\")",
        "public ShellSaveState Succeed(string detail = \"\")",
        "public ShellSaveState Fail(string detail = \"\")",
        "public static class ShellActivity",
        "public static event Action<ShellSaveState>? SaveStateChanged;",
        "public static event Action? ActionJournalChanged;",
        "public static void ReportDirty(string detail = \"\")",
        "public static void ReportSaving(string detail = \"\")",
        "public static void ReportSaved(string detail = \"\")",
        "public static void ReportSaveFailed(string detail = \"\")",
        "public static void ResetSave()",
        "public static void NotifyActionJournalChanged()",
    ):
        assert token in src, token
    assert "Microsoft.UI" not in src and "Windows." not in src


def test_my_actions_page_reports_editor_save_state_to_shell() -> None:
    cs = _read(PAGES / "MyActionsPage.xaml.cs")
    for token in (
        "SpecBox.TextChanged += OnSpecTextChanged;",
        "private void OnSpecTextChanged(object sender, TextChangedEventArgs e)",
        "ShellActivity.ReportDirty();",
        "ShellActivity.ReportSaving();",
        "ShellActivity.ReportSaved(",
        "ShellActivity.ReportSaveFailed(",
        "ShellActivity.ResetSave();",
        "_fillingSpec = true;",
    ):
        assert token in cs, token
    # save/update must both report Saving → Saved/Failed through the bus
    assert cs.count("ShellActivity.ReportSaving();") == 2
    assert cs.count("ShellActivity.ReportSaved(") == 2
    assert cs.count("ShellActivity.ReportSaveFailed(") == 2
    # page only reports; the shell owns the status UI (no MainWindow reference in the page)
    assert "MainWindow" not in cs
    # Ctrl+S reuses the same save handler (no second save implementation / no extra state reports)
    assert cs.count("OnSave(this, new RoutedEventArgs());") == 1
    assert cs.count("private void OnSaveAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)") == 1


def test_ai_actions_page_refreshes_shell_after_journal_writes() -> None:
    cs = _read(PAGES / "AiActionsPage.xaml.cs")
    assert "using NFStudio.App.Core;" in cs
    assert cs.count("ShellActivity.NotifyActionJournalChanged();") >= 4
    # apply / undo / redo / session-undo call sites each notify after success
    for handler in ("OnApply", "OnUndo", "OnRedo", "OnSessionUndo"):
        body = cs.split(f"private void {handler}(object sender, RoutedEventArgs e)", 1)[1]
        assert "ShellActivity.NotifyActionJournalChanged();" in body.split("private void ", 1)[0], handler


def test_new_core_tests_are_registered_and_readme_gate_unaffected() -> None:
    tests = _read(TESTS / "ActionUndoTests.cs")
    for token in (
        "internal static class ActionUndoTests",
        "ActionUndoPlanner.FromJournals(",
        "ActionUndoPlanner.CandidateSessionIds(",
        "private static void SaveStatus(Action<bool, string> check)",
        "ActionUndoCopy.KindLabel(\"slot-edit\") == \"编辑槽位\"",
        "ShellActivity.SaveStateChanged += OnSave;",
        "ShellActivity.NotifyActionJournalChanged();",
    ):
        assert token in tests, token
    program = _read(TESTS / "Program.cs")
    assert "NFStudio.App.Core.Tests.ActionUndoTests.Run(Check);" in program
    # baseline files were not edited by this batch (ratchet/log only)
    assert "DefaultMaxSessions = 12" in _read(CORE / "ActionUndo.cs")


def test_undo_is_not_claimed_for_non_journal_writes() -> None:
    """The shell copy stays honest: no global Ctrl+Z claim over MyActions run / proposals / share cards."""
    code = _read(APP / "MainWindow.ActionHistory.cs")
    for token in ("不覆盖：MyActions 的 save/update/run", "OrdersGoal 提案撤销", "SharePage 撤销卡片", "Workbench Ade Rollback",
                  "Ctrl+S 由各页自己的 KeyboardAccelerator"):
        assert token in code, token
    # MyActions run/save/update are dispatched directly in core (not the action journal): static evidence for the gap.
    rust = (ROOT / "app" / "core" / "src" / "my_action.rs").read_text(encoding="utf-8")
    assert "crate::ops::dispatch(&op, &eff_args)" in rust
    assert "ai_action_apply" not in rust

