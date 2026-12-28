"""D6: undo/redo tooltips and accessible names must say which action/object will change."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "ActionUndo.cs"
WIN = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.ActionHistory.cs"


def test_undo_redo_names_include_action_and_target() -> None:
    core = CORE.read_text(encoding="utf-8")
    assert 'KindLabel(c.Kind) + " · " + c.TargetPath' in core
    assert "Label(s.Undo!)" in core and "Label(s.Redo!)" in core
    win = WIN.read_text(encoding="utf-8")
    assert "AutomationProperties.SetName(UndoLink, undoTip);" in win
    assert "AutomationProperties.SetName(RedoLink, redoTip);" in win
    assert "ToolTipService.SetToolTip(UndoLink, undoTip);" in win
    assert "ToolTipService.SetToolTip(RedoLink, redoTip);" in win
