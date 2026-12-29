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
    assert "bridge.RunBatch" in TEMPLATES.read_text(encoding="utf-8")
    assert "bridge.RetryBatch" in TEMPLATES.read_text(encoding="utf-8")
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


def test_orders_batch_run_dialog_is_confirmed_and_preflighted() -> None:
    src = TEMPLATES.read_text(encoding="utf-8")
    assert "private async Task ShowBatchRunDialogAsync" in src
    assert "private async Task RunConfirmedBatchAsync" in src
    assert "DefaultButton = ContentDialogButton.Close" in src
    assert "if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;" in src
    assert "private async void OnBatchRun" in src
    assert "App.ReportUiException(ex, \"Orders.BatchRun\")" in src
    assert src.index("bridge.PlanBatch(templateId, source, mapping, version)") < src.index("bridge.RunBatch(templateId, source, mapping, version)")
    assert "if (plan is null || !plan.Valid)" in src
    assert "OrderBatchService.ReadRunSummary(runResponse)" in src
    assert "UxCode_Orders_BatchRunSummaryFormat" in src
    assert 'x:Name="BatchRunButton"' in XAML.read_text(encoding="utf-8")


def test_orders_batch_retry_dialog_is_confirmed_and_row_scoped() -> None:
    src = TEMPLATES.read_text(encoding="utf-8")
    assert "private async Task ShowBatchRetryDialogAsync" in src
    assert "private async void OnBatchRetry" in src
    assert "App.ReportUiException(ex, \"Orders.BatchRetry\")" in src
    assert "DefaultButton = ContentDialogButton.Close" in src
    assert "if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;" in src
    assert "if (!int.TryParse(rowText, out var row) || row < 1)" in src
    assert "bridge.RetryBatch(id, row, source.Length > 0 ? source : null)" in src
    assert "UxCode_Orders_BatchRetrySummaryFormat" in src
    assert "UxCode_Orders_BatchRetryRowInvalid" in src
    assert 'x:Name="BatchRetryButton"' in XAML.read_text(encoding="utf-8")


def test_orders_batch_detail_dialog_is_readonly_and_shows_failed_rows() -> None:
    src = TEMPLATES.read_text(encoding="utf-8")
    assert "private async Task ShowBatchDetailDialogAsync" in src
    assert "private async void OnBatchShow" in src
    assert "App.ReportUiException(ex, \"Orders.BatchShow\")" in src
    assert "DefaultButton = ContentDialogButton.Close" in src
    assert "if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;" in src
    assert "bridge.ShowBatch(id)" in src
    assert "OrderBatchService.ReadDetail(response)" in src
    assert "UxCode_Orders_BatchShowFailedRowFormat" in src
    assert "UxCode_Orders_BatchShowMoreFormat" in src
    assert 'x:Name="BatchShowButton"' in XAML.read_text(encoding="utf-8")


def test_batch_plan_invalid_rows_show_first_issue() -> None:
    src = TEMPLATES.read_text(encoding="utf-8")
    assert "private static string BatchPlanIssueText(OrderBatchPlanSummary plan)" in src
    assert "plan.Issues.Take(3)" in src
    assert "UxCode_Orders_BatchPlanIssueFormat" in src
    assert "UxCode_Orders_BatchPlanMoreIssuesFormat" in src
    assert "BatchPlanIssueText(badPlan)" in src and "BatchPlanIssueText(plan)" in src


def test_batch_long_reads_announce_busy_state() -> None:
    src = TEMPLATES.read_text(encoding="utf-8")
    for key in ("BatchPlanPending", "BatchRunPending", "BatchRetryPending", "BatchShowPending"):
        assert f"UxText.Get(\"UxCode_Orders_{key}\")" in src
        assert src.index(f"UxCode_Orders_{key}") < src.index("await Task.Yield();", src.index(f"UxCode_Orders_{key}"))
    assert "await RunConfirmedBatchAsync(bridge, templateId, source, mapping, version);" in src



def test_batch_preflight_prefilled_reopens_on_invalid_plan() -> None:
    src = TEMPLATES.read_text(encoding="utf-8")
    assert "private async Task ShowBatchPlanDialogAsync(string templateId = \"\", string source = \"\", string mapping = \"\", string versionText = \"\")" in src
    assert "Text = templateId" in src and "Text = source" in src and "Text = mapping" in src and "Text = versionText" in src
    assert src.count("await ShowBatchPlanDialogAsync(templateId, source, mapping, versionText);") == 3
    assert "templateId = templateBox.Text.Trim(); source = sourceBox.Text.Trim(); mapping = mappingBox.Text.Trim(); versionText = versionBox.Text.Trim();" in src
