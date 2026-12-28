"""B2: Home Continue must name its destination instead of a generic Continue-last label."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOME = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "ImportPage.Home.cs"


def test_home_continue_button_shows_the_destination_page_title() -> None:
    src = HOME.read_text(encoding="utf-8")
    block = src.split("private Button BuildContinueButton()", 1)[1].split("private Border BuildRecentCard()", 1)[0]
    assert "var label = HomeCopy.ActionContinueDetail(title);" in block
    assert 'new Button { Name = "HomeContinueButton", Content = label }' in block
    assert "new Button { Content = HomeCopy.ActionContinue() }" not in block
    assert "AutomationProperties.SetName(button, label);" in block
    assert "title = RecentOrderTitleOr(title);" in block


def test_recent_link_also_resolves_actual_recent_order_title() -> None:
    src = HOME.read_text(encoding="utf-8")
    block = src.split("private Border BuildRecentCard()", 1)[1].split("private Border BuildSampleCard()", 1)[0]
    assert "if (string.Equals(key, nameof(OrderDetailPage), StringComparison.Ordinal))" in block
    assert "title = RecentOrderTitleOr(title);" in block


def test_continue_resolves_actual_recent_order_title() -> None:
    src = HOME.read_text(encoding="utf-8")
    helper = src.split("private string RecentOrderTitleOr(string fallback)", 1)[1].split("private Border BuildRecentCard()", 1)[0]
    assert "AppSettings.RecentOrderPath is not { Length: > 0 } path" in helper
    assert "AppSettings.RecentOrderTitle is { Length: > 0 } cachedTitle" in helper
    assert "orders.ListOrders().Orders.FirstOrDefault" in helper
    assert "string.Equals(o.Path, path, StringComparison.Ordinal)" in helper
    assert "AppSettings.RecordRecentOrderTitle(row.Title);" in helper
    assert "if (string.IsNullOrWhiteSpace(row?.Title)) return fallback;" in helper
