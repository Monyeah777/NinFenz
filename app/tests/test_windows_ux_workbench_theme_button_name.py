"""P18: Workbench ThemeButton accessible name says the action and current theme, not just the current value."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CS = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml.cs"


def test_workbench_theme_button_has_action_oriented_name() -> None:
    src = CS.read_text(encoding="utf-8")
    assert 'AutomationProperties.SetName(ThemeButton, UxText.Format("UxCode_Workbench_ThemeToggleName"' in src
    assert '_layout.DarkTheme ? UxText.Get("UxCode_Workbench_ThemeDark") : UxText.Get("UxCode_Workbench_ThemeLight")));' in src
