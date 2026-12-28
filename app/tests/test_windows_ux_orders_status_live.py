"""H5: Orders refresh/stale status is announced politely after it changes."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrdersPage.xaml"


def test_orders_status_text_is_a_polite_live_region() -> None:
    line = next(l for l in XAML.read_text(encoding="utf-8").splitlines() if 'x:Name="StatusText"' in l)
    assert 'AutomationProperties.LiveSetting="Polite"' in line
