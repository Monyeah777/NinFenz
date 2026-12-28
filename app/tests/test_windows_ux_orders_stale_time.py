"""H5: the Orders stale-result hint includes when the shown rows were last successfully loaded."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrdersPage.xaml.cs"
UX = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrdersPage.ListUx.cs"


def test_orders_stale_hint_includes_last_success_time() -> None:
    src = PAGE.read_text(encoding="utf-8")
    assert "UxCode_Orders_StaleResultAtFormat" in src
    assert "at.ToLocalTime().ToString(\"yyyy-MM-dd HH:mm\")" in src
    ux = UX.read_text(encoding="utf-8")
    assert "private DateTimeOffset? _listLoadedAt;" in ux
    assert "_listLoadedAt = DateTimeOffset.Now;" in ux
