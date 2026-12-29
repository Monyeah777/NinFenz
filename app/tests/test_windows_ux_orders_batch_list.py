"""p28 first slice: read-only order-batch list bridge and Orders entry, no writes without CLI confirm."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVICE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "OrderBatchService.cs"
TEMPLATES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrdersPage.Templates.cs"
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrdersPage.xaml"


def test_order_batch_readonly_bridge_and_button() -> None:
    service = SERVICE.read_text(encoding="utf-8")
    assert 'public CoreResponse ListBatches() => Run("list");' in service
    assert 'public CoreResponse ShowBatch(string id)' in service
    assert 'Run("show", "--id", id)' in service
    assert 'public CoreResponse PlanBatch(' in service
    assert '"--mapping", mappingJson' in service
    assert 'public static OrderBatchPlanSummary? ReadPlan(CoreResponse response)' in service
    assert 'NF-OBD-005' in (ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests" / "ProductionServiceTests.cs").read_text(encoding="utf-8")
    assert "OrderBatchService.ReadSummaries" in (TEMPLATES.read_text(encoding="utf-8"))
    assert "bridge.ListBatches()" in TEMPLATES.read_text(encoding="utf-8")
    assert "OnBatchList" in XAML.read_text(encoding="utf-8")
    assert 'args.Add("--confirm")' in service
    assert "public CoreResponse RunBatch(" in service and "public CoreResponse RetryBatch(" in service
    assert "public static OrderBatchRunSummary? ReadRunSummary(CoreResponse response)" in service
    assert "bridge.RunBatch" not in TEMPLATES.read_text(encoding="utf-8")
    assert "bridge.RetryBatch" not in TEMPLATES.read_text(encoding="utf-8")
    assert "batches" in service and "succeeded" in service


def test_orders_batch_preflight_dialog_is_readonly_and_confirmed() -> None:
    src = TEMPLATES.read_text(encoding="utf-8")
    assert "private async Task ShowBatchPlanDialogAsync" in src
    assert "DefaultButton = ContentDialogButton.Close" in src
    assert "if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;" in src
    assert "bridge.PlanBatch(templateId, source, mapping, version)" in src
    assert "OrderBatchService.ReadPlan(response)" in src
    assert "UxCode_Orders_BatchPlanRequired" in src
    assert "UxCode_Orders_BatchPlanVersionInvalid" in src
    assert 'x:Name="BatchPlanButton"' in XAML.read_text(encoding="utf-8")
