"""P5: Home recent/continue must reopen the actual OrderDetail path, not call the detail page with no parameter."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "AppSettings.cs"
NAV = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.Navigation.cs"
HOME = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "ImportPage.Home.cs"


def test_home_recent_order_restores_the_concrete_order_path() -> None:
    settings = SETTINGS.read_text(encoding="utf-8")
    assert "private static string? _recentOrderPath;" in settings
    assert "public static string? RecentOrderPath" in settings
    assert "public static string? RecentOrderTitle" in settings
    assert "public static void RecordRecentOrderTitle(string? title)" in settings
    assert "RecentOrderTitle = _recentOrderTitle" in settings
    assert "public static void RecordRecentOrderPath(string? orderPath)" in settings
    assert "RecentOrderPath = _recentOrderPath" in settings
    assert "public string? RecentOrderPath { get; set; }" in settings
    nav = NAV.read_text(encoding="utf-8")
    assert 'e.SourcePageType.Name, "OrderDetailPage", StringComparison.Ordinal' in nav
    assert 'e.Parameter is string orderPath' in nav
    assert "AppSettings.RecordRecentOrderPath(orderPath);" in nav
    shell_nav = nav.split("private void NavigateToPage(string pageKey)", 1)[1].split("private void ActivateDestination", 1)[0]
    assert "AppSettings.RecentOrderPath is { Length: > 0 } recentOrderPath" in shell_nav
    assert "ContentFrame.Navigate(typeof(Pages.OrderDetailPage), recentOrderPath);" in shell_nav
    assert "ContentFrame.Navigate(typeof(Pages.OrdersPage), _svc);" in shell_nav
    recent = nav.split("private void RenderRecent()", 1)[1].split("private void NavigateToPage(string pageKey)", 1)[0]
    assert "AppSettings.RecentOrderTitle is { Length: > 0 } recentOrderTitle" in recent
    home = HOME.read_text(encoding="utf-8")
    assert "string.Equals(pageKey, nameof(OrderDetailPage), StringComparison.Ordinal)" in home
    block = home.split("private void NavigateToPageKey(string pageKey)", 1)[1].split("private static TextBlock Heading", 1)[0]
    assert "AppSettings.RecentOrderPath is { Length: > 0 } recentOrderPath" in block
    assert "Frame.Navigate(typeof(OrderDetailPage), recentOrderPath);" in block
    assert "Frame.Navigate(typeof(OrdersPage), ServiceGraph.Current);" in block
