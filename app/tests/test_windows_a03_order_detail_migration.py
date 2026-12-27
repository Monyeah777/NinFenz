"""A-03：OrderDetail 全部 partial 的 code-behind 行数闸 + Core 声明式绑定/动作单测接线。

只读源码；不改 baseline/threshold。页面只留控件适配（UiSurfaceBinder 套 Core 产出的 UiSurface）。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
PAGES = SRC / "NFStudio.App" / "Pages"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Orders"
UI = SRC / "NFStudio.App.Core" / "Domain" / "Ui"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _lines(path: Path) -> int:
    return len(_read(path).splitlines())


def test_order_detail_code_behind_all_partials_total_under_150_lines() -> None:
    # 收口口径：OrderDetailPage*.cs 全部 partial 一起算；新增 OrderDetailPage.*.cs 借壳也会计入/报错。
    files = sorted(p.name for p in PAGES.glob("OrderDetailPage*.cs"))
    assert files == [
        "OrderDetailPage.Binding.cs", "OrderDetailPage.Panels.cs", "OrderDetailPage.Params.cs",
        "OrderDetailPage.States.cs", "OrderDetailPage.xaml.cs",
    ], files
    counts = {name: _lines(PAGES / name) for name in files}
    assert sum(counts.values()) <= 150, counts
    assert counts["OrderDetailPage.xaml.cs"] <= 150


def test_order_detail_binding_helper_is_controls_only() -> None:
    binding = _read(PAGES / "OrderDetailPage.Binding.cs")
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "GetValue<", ".SetParams(", "SaveOrderParams("):
        assert forbidden not in binding, forbidden
    for needed in ("OrderDetailPanelsViewModel", "OrderDetailViewModel", "RequestSaveParams", "ConfirmSaveParams"):
        assert needed in binding, needed
    # 绑定层不再自己写展示映射：控件名/文案只在 Core 的 surfaces 里出现。
    for control in ("TitleText", "StatusText", "InputsList", "DryRunSlotsList", "CanBuildToggleButton",
                    "ExplainLinksList", "ReproOutputsList", "LockPackagesList", "ParamSaveButton", "ParamStatusText"):
        assert control not in binding, control


def test_order_detail_binding_logic_lives_in_testable_core_surface_and_actions() -> None:
    surface = _read(UI / "UiSurface.cs")
    for name in ("UiText", "UiItems", "UiShown", "UiEnabled", "UiSelected", "UiSurface"):
        assert name in surface, name
    surfaces = _read(DOMAIN / "OrderDetailSurfaces.cs")
    for token in ("Detail(", "DetailCleared(", "DryRun(", "DryRunStatus(", "DryRunSlotDetail(", "CanBuild(",
                  "CanBuildToggle(", "BlockerJump(", "Explain(", "ExplainCard(", "ExplainJump(", "Repro(",
                  "ReproCleared(", "Lock(", "LockCleared(", "ReflowStatus(", "ParamForm(", "ParamStatus("):
        assert token in surfaces, token
    actions = _read(DOMAIN / "OrderDetailActions.cs")
    assert "interface IOrderDetailHost" in actions
    for action in ("DetailBound(", "DryRun(", "DryRunSlot(", "ToggleCanBuild(", "CanBuild(", "Blocker(",
                   "ExplainLoad(", "ExplainCard(", "ExplainLink(", "ExplainBack(", "ReproExport(",
                   "ReproVerify(", "ReproRebuild(", "LockShow(", "LockUpgrades(", "LockVerify(",
                   "LockChangeLatest(", "Reflow("):
        assert action in actions, action
    for text in (surface, surfaces, actions):
        assert "Microsoft.UI.Xaml" not in text
    program = _read(TESTS / "Program.cs")
    assert "OrderDetailBindingTests.Run(Check)" in program
    tests = _read(TESTS / "OrderDetailBindingTests.cs")
    for token in ("IOrderDetailHost", "FakeHost", "OrderDetailSurfaces.Detail(", "OrderDetailSurfaces.DryRun(",
                  "OrderDetailSurfaces.BlockerJump(", "OrderDetailActions.DryRun(", "OrderDetailActions.Blocker(",
                  "OrderDetailActions.ReproRebuild(", "OrderDetailActions.LockChangeLatest(", "OrderDetailActions.DetailBound("):
        assert token in tests, token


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
    assert "SetParams(orderId, OrderParamValues.Build(inputs), expectedRevision, expectedDigest)" in service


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
