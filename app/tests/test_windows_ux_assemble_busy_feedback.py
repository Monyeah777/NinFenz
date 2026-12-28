"""H4: assembly gives immediate busy feedback and cannot be double-triggered while building."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASM = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.Assemble.cs"
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml"


def test_assemble_shows_busy_state_before_synchronous_build() -> None:
    src = ASM.read_text(encoding="utf-8")
    wrapper = src.split("private async Task RunAssembleWithFeedbackAsync", 1)[1].split("private bool RunAssemble", 1)[0]
    assert "if (_assembleBusy) return;" in wrapper
    assert "AssembleButton.IsEnabled = false;" in wrapper
    assert "AssembleAllButton.IsEnabled = false;" in wrapper
    assert 'var pending = UxText.Get("UxCode_Workbench_Assembling");' in wrapper
    assert "AssembleStatus.Text = pending;" in wrapper
    assert "await Task.Yield();" in wrapper
    assert "AssembleStatus.Text == pending" in wrapper
    assert "AssembleButton.IsEnabled = wasAssembleEnabled;" in wrapper
    assert 'AutomationProperties.LiveSetting="Polite"' in XAML.read_text(encoding="utf-8")
