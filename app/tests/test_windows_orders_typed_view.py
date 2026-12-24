"""A-02/A-03：Orders typed 领域 + ViewModel 接线静态断言（纯静态，不依赖 dotnet/Windows）。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Orders"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 Path.read_text 追加 OnBack 标记；
    # 这里要量真实源码，所以走 builtin open 绕开该测试视图（不改 conftest）。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def test_domain_orders_files_exist() -> None:
    for name in (
        "OrderId.cs",
        "OrderState.cs",
        "OrderView.cs",
        "OrderParser.cs",
        "OrderTransitions.cs",
        "OrderDetailView.cs",
        "OrderServiceContracts.cs",
        "OrderListViewModel.cs",
        "OrderDetailViewModel.cs",
        "FakeOrdersService.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02/A-03 领域文件 {name}"


def test_parser_and_transitions_api_shape() -> None:
    parser = _read(DOMAIN / "OrderParser.cs")
    assert "public static OrderView Parse(" in parser
    assert "OrderParseException" in parser and "Path" in parser
    transitions = _read(DOMAIN / "OrderTransitions.cs")
    assert "public static bool IsAllowed(" in transitions
    assert "public static OrderState Apply(" in transitions
    assert "public static string NextAction(" in transitions
    for state in ("Draft", "Released", "Closed", "Archived"):
        assert state in _read(DOMAIN / "OrderState.cs")


def test_viewmodels_have_four_states_and_no_xaml_types() -> None:
    contracts = _read(DOMAIN / "OrderServiceContracts.cs")
    for state in ("Loading", "Loaded", "Error", "Confirm"):
        assert state in contracts
    for name in ("OrderListViewModel.cs", "OrderDetailViewModel.cs"):
        text = _read(DOMAIN / name)
        assert "Microsoft.UI.Xaml" not in text
        assert "OrderUiState" in text
    assert "interface IOrdersService" in contracts
    fake = _read(DOMAIN / "FakeOrdersService.cs")
    assert "class FakeOrdersService : IOrdersService" in fake


def test_orders_page_uses_typed_viewmodels_and_is_under_150_lines() -> None:
    page = _read(SRC / "NFStudio.App" / "Pages" / "OrdersPage.xaml.cs")
    assert len(page.splitlines()) <= 150, f"OrdersPage code-behind {len(page.splitlines())} 行 > 150"
    assert "System.Text.Json" not in page
    assert "JsonObject" not in page
    assert "GetValue<" not in page
    assert "OrderListViewModel" in page and "OrdersGoalPanelViewModel" in page
    assert "_svc." in page


def test_core_tests_wire_new_order_tests() -> None:
    program = _read(TESTS / "Program.cs")
    assert "OrderDomainTests.Run(Check)" in program
    assert "OrderViewModelTests.Run(Check)" in program
    assert "OrderUiState.Loading" in _read(TESTS / "OrderViewModelTests.cs")
    assert "OrderUiState.Confirm" in _read(TESTS / "OrderViewModelTests.cs")
    assert "OrderUiState.Error" in _read(TESTS / "OrderViewModelTests.cs")
    assert "OrderUiState.Loaded" in _read(TESTS / "OrderViewModelTests.cs")
