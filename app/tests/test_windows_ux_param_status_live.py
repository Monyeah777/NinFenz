"""D3/D1: OrderDetail parameter save/validation status changes should be announced politely."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrderDetailPage.xaml"


def test_param_status_is_polite_live_region() -> None:
    line = next(l for l in XAML.read_text(encoding="utf-8").splitlines() if 'x:Name="ParamStatusText"' in l)
    assert 'AutomationProperties.LiveSetting="Polite"' in line
