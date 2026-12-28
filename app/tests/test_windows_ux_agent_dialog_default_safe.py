"""D5: the hand-module-to-agent dialog must open on safe Cancel/Close, not auto-start its Primary action with Enter."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml.cs"


def test_hand_module_to_agent_dialog_defaults_to_safe_close() -> None:
    src = PAGE.read_text(encoding="utf-8")
    block = src.split("UxCode_Workbench_HandModuleToAgent", 1)[1].split("if (await dialog.ShowAsync()", 1)[0]
    assert "DefaultButton = ContentDialogButton.Close" in block
    assert "DefaultButton = ContentDialogButton.Primary" not in block
