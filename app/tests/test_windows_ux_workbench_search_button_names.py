"""P18: ambiguous short-text Workbench search/history buttons get descriptive accessible names."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CS = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.NodeCanvas.cs"


def test_workbench_short_search_history_buttons_have_descriptive_names() -> None:
    src = CS.read_text(encoding="utf-8")
    assert 'SetName(ClearSearchButton, UxText.Get("UxCode_Workbench_ClearSearchName"))' in src
    assert 'SetName(ClearHistoryButton, UxText.Get("UxCode_Workbench_ClearHistoryName"))' in src
    assert 'SetName(DeleteHistoryButton, UxText.Get("UxCode_Workbench_DeleteHistoryName"))' in src
