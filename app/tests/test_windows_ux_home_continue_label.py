"""B2: Home Continue must name its destination instead of a generic Continue-last label."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOME = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "ImportPage.Home.cs"


def test_home_continue_button_shows_the_destination_page_title() -> None:
    src = HOME.read_text(encoding="utf-8")
    block = src.split("private Button BuildContinueButton()", 1)[1].split("private Border BuildRecentCard()", 1)[0]
    assert "var label = HomeCopy.ActionContinueDetail(title);" in block
    assert "new Button { Content = label }" in block
    assert "new Button { Content = HomeCopy.ActionContinue() }" not in block
    assert "AutomationProperties.SetName(button, label);" in block
