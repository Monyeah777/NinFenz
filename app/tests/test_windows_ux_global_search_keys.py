"""Ctrl+K result selection: Enter must open the highlighted row, and arrows must move it."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"


def test_global_search_enter_uses_selected_result_and_arrows_move_selection() -> None:
    nav = (APP / "MainWindow.Navigation.cs").read_text(encoding="utf-8")
    block = nav.split("private void OnGlobalSearchQuerySubmitted", 1)[1].split("private void OnGlobalSearchItemClick", 1)[0]
    assert "GlobalSearchList.SelectedItem is PaletteRow row" in block
    assert "_paletteRows[0].Hit.Item" not in block
    assert "OnGlobalSearchBoxKeyDown" in nav
    assert "VirtualKey.Down" in nav and "VirtualKey.Up" in nav
    assert "GlobalSearchList.SelectedIndex = next;" in nav
    assert "GlobalSearchList.ScrollIntoView(GlobalSearchList.SelectedItem);" in nav
    xaml = (APP / "MainWindow.xaml").read_text(encoding="utf-8")
    box = xaml.split("x:Name=\"GlobalSearchBox\"", 1)[1].split("/>", 1)[0]
    assert 'KeyDown="OnGlobalSearchBoxKeyDown"' in box
    assert "↑↓ 选择 · Enter 打开" in xaml
