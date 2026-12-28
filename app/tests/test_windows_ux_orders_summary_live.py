"""C3: the Orders result summary (count + active filters) is announced politely after a filter/search change."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrdersPage.xaml"


def test_orders_summary_is_a_polite_live_region() -> None:
    line = next(l for l in XAML.read_text(encoding="utf-8").splitlines() if 'x:Name="ListSummaryText"' in l)
    assert 'AutomationProperties.LiveSetting="Polite"' in line
