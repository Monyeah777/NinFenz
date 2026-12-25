"""A-03：OrderDetail 详情 code-behind 三文件总行数闸 + Confirm 写迁移（经 IOrdersService / Fake）。

只读源码；不改 baseline/threshold；补充 test_windows_order_detail_typed_view.py 只量主 .xaml.cs 的口径。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
PAGES = SRC / "NFStudio.App" / "Pages"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Orders"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _lines(path: Path) -> int:
    return len(_read(path).splitlines())


def test_order_detail_code_behind_three_files_total_under_150_lines() -> None:
    files = ("OrderDetailPage.xaml.cs", "OrderDetailPage.Panels.cs", "OrderDetailPage.Params.cs")
    counts = {name: _lines(PAGES / name) for name in files}
    assert sum(counts.values()) <= 150, counts
    assert counts["OrderDetailPage.xaml.cs"] <= 150


def test_order_detail_binding_helper_is_controls_only() -> None:
    binding = _read(PAGES / "OrderDetailPage.Binding.cs")
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "GetValue<", ".SetParams(", "SaveOrderParams("):
        assert forbidden not in binding, forbidden
    for needed in ("OrderDetailPanelsViewModel", "OrderDetailViewModel", "RequestSaveParams", "ConfirmSaveParams"):
        assert needed in binding, needed


def test_order_detail_panels_vms_take_i_orders_service_interface() -> None:
    panels = _read(DOMAIN / "OrderDetailPanelsViewModel.cs")
    assert "public OrderDetailPanelsViewModel(IOrdersService? orders)" in panels
    assert "ProductionOrderService?" not in panels
    for name in ("OrderDryRunViewModel", "OrderCanBuildViewModel", "OrderExplainViewModel",
                 "OrderParamPanelViewModel", "OrderReproViewModel", "OrderLockViewModel"):
        assert "public " + name + "(IOrdersService? orders)" in panels, name
    assert "IOrdersService" in _read(DOMAIN / "OrderDetailViewModel.cs")


def test_detail_confirm_can_write_params_not_only_reload() -> None:
    detail = _read(DOMAIN / "OrderDetailViewModel.cs")
    for token in ("RequestSaveParams(", "ConfirmSaveParams(", "SaveOrderParams(",
                  "OrderDetailPending.SaveParams", "OrderDetailPending.Reload", "PendingSave"):
        assert token in detail, token
    contracts = _read(DOMAIN / "OrderServiceContracts.cs")
    assert "OrderWriteResult SaveOrderParams(" in contracts
    assert "OrderParamSaveRequest" in contracts and "OrderDetailPending" in contracts
    fake = _read(DOMAIN / "FakeOrdersService.cs")
    for token in ("SaveParamsCalls", "SaveOrderParams(", "SaveParamsException"):
        assert token in fake, token
    service = _read(SRC / "NFStudio.App.Core" / "ProductionOrderService.cs")
    assert "public OrderWriteResult SaveOrderParams(" in service
    assert "SetParams(orderId, OrderParamValues.Build(inputs))" in service


def test_detail_write_confirm_tests_cover_call_no_write_failure() -> None:
    tests = _read(TESTS / "OrderViewModelTests.cs")
    for token in (
        "DetailWriteConfirm",
        "detail save request does not write or reload",
        "detail cancel save does not write",
        "detail confirm save writes once through IOrdersService",
        "detail confirm save returns failed result",
        "detail save exception becomes error result",
        "confirm without pending does not write",
        "confirm reload does not consume pending save",
        "PanelServiceViaInterface",
    ):
        assert token in tests, token


def test_order_detail_state_and_panel_anchors_preserved_in_expected_files() -> None:
    states = _read(PAGES / "OrderDetailPage.States.cs")
    panels = _read(PAGES / "OrderDetailPage.Panels.cs")
    assert "LoadingState.Show(PageStates.OrderDetailLoading())" in states
    assert "ErrorState.Show(state)" in states
    assert "ShowLoading();" in panels and "ShowReadFailure(PageStates." in panels and "ShowDetail(vm);" in panels
    assert "private async Task CopyAddressAsync()" in panels
    assert "await Task.Delay(120, lease.Token)" in panels and "Thread.Sleep" not in panels
