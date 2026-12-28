"""E2: window-level shortcuts must not run while focus is inside a popup/modal outside RootGrid."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"


def test_global_shortcuts_yield_when_modal_popup_owns_focus() -> None:
    nav = (APP / "MainWindow.Navigation.cs").read_text(encoding="utf-8")
    assert "private bool IsFocusOutsideRootForShortcut()" in nav
    assert "FocusManager.GetFocusedElement(xamlRoot) is DependencyObject focused" in nav
    assert "!IsWithinScope(RootGrid, focused)" in nav
    code = (APP / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    block = code.split("private void OnCommandAccelerator", 1)[1].split("{", 1)[1].split("}", 1)[0]
    assert "if (IsFocusOutsideRootForShortcut()) return;" in block
    help = (APP / "MainWindow.Help.cs").read_text(encoding="utf-8")
    block = help.split("private void OnHelpAccelerator", 1)[1].split("{", 1)[1].split("}", 1)[0]
    assert "if (IsFocusOutsideRootForShortcut()) return;" in block
    resp = (APP / "MainWindow.Responsive.cs").read_text(encoding="utf-8")
    block = resp.split("private void OnNavToggleAccelerator", 1)[1].split("{", 1)[1].split("}", 1)[0]
    assert "if (IsFocusOutsideRootForShortcut()) return;" in block
    hist = (APP / "MainWindow.ActionHistory.cs").read_text(encoding="utf-8")
    assert "IsTextInputFocused()" in hist and "IsFocusOutsideRootForShortcut();" in hist
