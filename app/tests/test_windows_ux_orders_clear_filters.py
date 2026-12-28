"""C3: when filters are active, a visible clear-filters button sits beside the Orders result summary."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrdersPage.xaml"
UX = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrdersPage.ListUx.cs"


def test_orders_clear_filters_button_is_visible_when_a_filter_is_active() -> None:
    xml = XAML.read_text(encoding="utf-8")
    assert 'x:Name="ClearFiltersButton"' in xml
    assert 'Click="OnClearFilters"' in xml
    assert 'Content="清除筛选"' in xml
    src = UX.read_text(encoding="utf-8")
    assert "ClearFiltersButton.Visibility = vm.HasActiveQuery ? Visibility.Visible : Visibility.Collapsed;" in src
    assert "private void OnClearFilters(object sender, RoutedEventArgs e)" in src
    assert "vm.ClearFilters();" in src
    assert "ApplyList();" in src
    assert "ClearFiltersButton.Visibility = Visibility.Collapsed;" in src
