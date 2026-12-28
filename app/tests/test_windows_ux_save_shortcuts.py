"""UX P1-2 收口静态合同：Ctrl+S 在 MyActions / OrdersGoal / Share / Workbench 走既有保存服务。

只读源码；不依赖 dotnet/WinUI，不改 baseline/threshold。
- 四个页面各有 Ctrl+S KeyboardAccelerator；handler 置 Handled 后调用既有保存按钮的同一 handler；
- MyActions → my-action-save（confirm+reason 仍由原写门校验）；OrdersGoal → order-proposal-edit（提案内，仅建单落盘）；
- Share → AtomicFile 写 share/*.md；Workbench → iade-update-block 写回块；
- ShellSaveText 不再只在 MyActions 显示：state.HasStatus 即显示，换页 ResetSave；
- 帮助文案（zh/en resw + XAML fallback）写明 Ctrl+S；真窗 UIA 脚本存在。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
PAGES = APP / "Pages"
ZH = APP / "Strings" / "zh-CN" / "Resources.resw"
EN = APP / "Strings" / "en-US" / "Resources.resw"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _handler_body(code: str, signature: str, next_marker: str) -> str:
    head = code.split(signature, 1)[1]
    return head.split(next_marker, 1)[0]


def test_each_target_page_wires_ctrl_s_to_its_existing_save_handler() -> None:
    cases = [
        ("MyActionsPage", "OnSaveAccel", "OnSave(this, new RoutedEventArgs());", "OnHelp(", "private void OnSaveAccel("),
        ("OrdersPage", "OnGoalSaveAccel", "OnFromGoalSaveStatement(this, new RoutedEventArgs());", "private void OnFromGoalAccept(", "private void OnGoalSaveAccel("),
        ("SharePage", "OnSaveAccel", "OnSaveFile(this, new RoutedEventArgs());", "private void OnSaveFile(", "private void OnSaveAccel("),
    ]
    for page, invoked, delegated, anchor, signature in cases:
        xaml = _read(PAGES / f"{page}.xaml")
        assert f'<KeyboardAccelerator Key="S" Modifiers="Control" Invoked="{invoked}" />' in xaml, page
        cs = _read(PAGES / f"{page}.xaml.cs")
        assert signature in cs, page
        body = _handler_body(cs, signature, anchor)
        assert "args.Handled = true;" in body, page
        assert body.index("args.Handled = true;") < body.index(delegated), page
        assert delegated in body, page
    # Workbench already had Ctrl+S -> save block; the regression guard stays strict.
    wb = _read(PAGES / "WorkbenchPage.xaml")
    assert '<KeyboardAccelerator Key="S" Modifiers="Control" Invoked="OnSaveAccel" />' in wb
    wbcs = _read(PAGES / "WorkbenchPage.xaml.cs")
    wb_body = _handler_body(wbcs, "private void OnSaveAccel(", "private void OnAssembleAccel(")
    assert "OnSaveBlock(this, new RoutedEventArgs());" in wb_body and "args.Handled = true;" in wb_body


def test_ctrl_s_calls_real_save_services_not_a_fake_status() -> None:
    ma = _read(PAGES / "MyActionsPage.xaml.cs")
    assert "ViewModel().Save(spec, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? \"\");" in ma
    sh = _read(PAGES / "SharePage.xaml.cs")
    assert "AtomicFile.WriteAllText(path, markdown);" in sh
    assert "var markdown = _svc.Workbench.Require().Markdown;" in sh
    wb = _read(PAGES / "WorkbenchPage.xaml.cs")
    assert "ReadBlock(doc, block) != draft.Before" in wb
    assert "var text = AdeNodeDraft.EditedText(draft.Before, BlockText.Text);" in wb
    assert "_svc.IadeWorkspace.Require().UpdateBlock(doc, block, text);" in wb
    assert "NodeWorkspace.Visibility == Visibility.Visible" in wb
    od = _read(PAGES / "OrdersPage.xaml.cs")
    assert "GoalVm().SaveStatement(FromGoalRequirementsList.SelectedIndex, FromGoalEditStatementBox.Text ?? \"\");" in od
    vm = _read(ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "Domain" / "Orders" / "OrdersGoalViewModel.cs")
    assert "GoalProposalEdit(proposal, edits)" in vm
    assert '["op"] = "set_requirement"' in vm
    # OrdersGoal proposal edits are in-memory core state: the page must not claim a durable shell "Saved".
    assert "ShellActivity.ReportSaved" not in od


def test_shell_save_text_is_generic_and_reset_on_navigation() -> None:
    code = _read(APP / "MainWindow.ActionHistory.cs")
    assert "var show = state.HasStatus;" in code
    assert "nameof(MyActionsPage)" not in code
    body = _handler_body(code, "private void OnShellPageChanged(string pageKey)", "private void OnCoreReadyForActionHistory()")
    assert "if (ShellActivity.Save.State.HasStatus) ShellActivity.ResetSave();" in body
    assert "RenderShellSaveState();" in body
    assert "RefreshActionHistory(clearNotice: true);" in body


def test_four_pages_report_save_state_through_shell_activity() -> None:
    ma = _read(PAGES / "MyActionsPage.xaml.cs")
    assert ma.count("ShellActivity.ReportSaving();") == 2
    assert ma.count("ShellActivity.ReportSaved(") == 2
    assert ma.count("ShellActivity.ReportSaveFailed(") == 2
    sh = _read(PAGES / "SharePage.xaml.cs")
    assert "ShellActivity.ReportSaving();" in sh and "ShellActivity.ReportSaved(Path.GetFileName(path));" in sh
    assert "ShellActivity.ReportSaveFailed(ex.Message);" in sh
    wb = _read(PAGES / "WorkbenchPage.xaml.cs")
    block = _handler_body(wb, "private void OnSaveBlock(object sender, RoutedEventArgs e)", "private void OnAnnotate(")
    assert "ShellActivity.ReportSaving();" in block
    assert "ShellActivity.ReportSaved(block);" in block
    assert "ShellActivity.ReportSaveFailed(" in block


def test_help_copy_documents_ctrl_s_in_both_languages() -> None:
    zh = _read(ZH)
    en = _read(EN)
    for key in ("MyActionsPage_HelpText.Text", "OrdersPage_TextBlock_04.Text", "SharePage_TextBlock_02.Text"):
        line_zh = next(l for l in zh.splitlines() if f'name="{key}"' in l)
        line_en = next(l for l in en.splitlines() if f'name="{key}"' in l)
        assert "Ctrl+S" in line_zh, key
        assert "Ctrl+S" in line_en, key
    for page in ("MyActionsPage", "OrdersPage", "SharePage"):
        assert "Ctrl+S" in _read(PAGES / f"{page}.xaml"), page


def test_real_window_uia_keyboard_harness_is_present() -> None:
    script = ROOT / "scripts" / "windows_ui_uia_smoke.ps1"
    assert script.is_file(), "missing real-window UIA/keyboard injection harness"
    text = _read(script)
    for token in ("UIAutomationClient", "SendWait", "SetForegroundWindow", "ActionStatusText", "ShellSaveText",
                  "FromGoalSaveStatementButton", "BlockText", "SpecBox", "FocusedElement",
                  "NFSTUDIO_HOME", "winui-uia-smoke.json", "Focused-Info"):
        assert token in text, token
    assert "PASS" in text and "FAIL" in text and "exit $script:exitCode" in text
    # The old one-off probe is now only a compatibility alias of the canonical harness.
    legacy = _read(ROOT / "scripts" / "windows_ux_p12_uia.ps1")
    assert "windows_ui_uia_smoke.ps1" in legacy and "$LASTEXITCODE" in legacy
