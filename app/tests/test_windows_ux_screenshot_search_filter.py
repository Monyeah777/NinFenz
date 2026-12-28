"""B5: in screenshot-safe mode, Ctrl+K suggestions must exclude non-whitelisted pages just like navigation does."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAV = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.Navigation.cs"


def test_screenshot_mode_global_search_filters_to_share_safe_pages() -> None:
    src = NAV.read_text(encoding="utf-8")
    assert "using NFStudio.App.Core.Sharing;" in src
    assert "AppSettings.ScreenshotMode ? _navItems.Count + AppSettings.RecentPages.Count : 12" in src
    assert "hits.Where(h => ScreenshotPolicy.IsShareSafe(h.Item.PageKey)).Take(12).ToList()" in src
    block = src.split("private void RefreshGlobalSearch", 1)[1].split("private", 1)[0]
    assert block.index("ScreenshotPolicy.IsShareSafe") < block.index("GlobalSearchList.Items.Add(row);")
