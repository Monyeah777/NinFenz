"""A-02/A-03：OrderDetailPage 接入 typed OrderDetailView/OrderDetailViewModel 的静态断言（不依赖 dotnet/Windows）。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Orders"
PAGE = SRC / "NFStudio.App" / "Pages" / "OrderDetailPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "OrderDetailPage.xaml"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    # 绕开 conftest 历史兼容层（会给 Pages/*.cs 的 read_text 追加 OnBack 标记）；量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def test_order_detail_page_code_behind_is_under_150_lines() -> None:
    page = _read(PAGE)
    assert len(page.splitlines()) <= 150, f"OrderDetailPage code-behind {len(page.splitlines())} 行 > 150"


def test_order_detail_page_has_no_json_types_and_uses_typed_viewmodels() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "GetValue<"):
        assert forbidden not in page, f"OrderDetailPage 仍含 {forbidden}"
    assert "OrderDetailViewModel" in page
    assert "OrderDetailView" in page
    assert "OrderDetailPanelsViewModel" in page
    assert "OrderDetailPanelsViewModel" in _read(DOMAIN / "OrderDetailPanelsViewModel.cs")
    assert "_svc.Orders" in page


def test_order_detail_page_keeps_all_xaml_handlers_and_service_anchor() -> None:
    xaml = _read(XAML)
    page = _read(PAGE) + "\n" + _read(SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs")
    for handler in (
        "OnBack", "OnCanBuild", "OnCanBuildToggle", "OnCopyAddress", "OnDryRun", "OnExplain",
        "OnExplainBack", "OnLockChangeLatest", "OnLockShow", "OnLockUpgrades", "OnLockVerify",
        "OnParamSave", "OnReflow", "OnRefresh", "OnReproExport", "OnReproRebuild", "OnReproVerify",
        "OnCanBuildBlockerClick", "OnDryRunSlotClick", "OnExplainFragmentClick",
        "OnCanBuildBlockersKeyDown", "OnDryRunPlanKeyDown", "OnDryRunSlotsKeyDown",
        "OnExplainFragmentsKeyDown", "OnExplainLinksKeyDown", "OnCanBuildBlockerSelected",
        "OnDryRunSlotSelected", "OnExplainFragmentSelected", "OnExplainLinkSelected",
    ):
        assert handler in xaml, f"XAML 缺事件 {handler}"
        assert handler in page, f"OrderDetailPage 缺处理器 {handler}"
    for anchor in ("ClearLock", "FillLockPackages", "FillLockUpgrades", "FillLockIssues", "只读", "重新 preflight"):
        assert anchor in page


def test_order_detail_typed_view_has_display_fields_for_read_path() -> None:
    detail = _read(DOMAIN / "OrderDetailView.cs")
    for name in (
        "StatusLine", "MetaLine", "NextActionLine", "LastErrorLine", "DigestLine", "AddressLine",
        "RecipeLine", "InputItems", "TargetItems", "GateItems", "RunItems", "HistoryItems",
        "IReadOnlyList<OrderInputView> Inputs", "IReadOnlyList<OrderGateView> Gates",
        "IReadOnlyList<OrderHistoryEventView> History", "CanonicalDigest", "LatestRunText",
    ):
        assert name in detail, f"OrderDetailView 缺 {name}"
    assert "JsonObject" not in detail and "System.Text.Json" not in detail
    assert "OrderDetailView From(" in detail


def test_order_detail_panel_persers_and_tests_wired() -> None:
    parser = _read(DOMAIN / "OrderPanelParser.cs")
    for name in (
        "ReadDryRun", "ReadCanBuild", "ReadExplainList", "ReadExplainCard",
        "ReadParamForm", "ReadRepro", "ReadLockShow", "ReadLockUpgrades", "ReadLockVerify", "ReadLockChange",
    ):
        assert name in parser, f"OrderPanelParser 缺 {name}"
    program = _read(TESTS / "Program.cs")
    assert "OrderDetailDisplayTests.Run(Check)" in program
    assert "OrderDetailDisplayTests" in _read(TESTS / "OrderDetailDisplayTests.cs")
