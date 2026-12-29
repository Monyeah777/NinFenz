"""p28 first slice: read-only order-batch list bridge and Orders entry, no writes without CLI confirm."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVICE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "OrderBatchService.cs"
TEMPLATES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrdersPage.Templates.cs"
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrdersPage.xaml"


def test_order_batch_readonly_bridge_and_button() -> None:
    service = SERVICE.read_text(encoding="utf-8")
    assert 'public CoreResponse ListBatches() => Run("list");' in service
    assert "OrderBatchService.ReadSummaries" in (TEMPLATES.read_text(encoding="utf-8"))
    assert "bridge.ListBatches()" in TEMPLATES.read_text(encoding="utf-8")
    assert "OnBatchList" in XAML.read_text(encoding="utf-8")
    assert "Confirm" not in service and '"run"' not in service and '"retry"' not in service
    assert "batches" in service and "succeeded" in service
