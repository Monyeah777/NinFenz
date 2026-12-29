"""p31: Orders delivery-form choices persist as a convenience default and can be reselected."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "AppSettings.cs"
PAGES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages"


def test_orders_remembers_last_delivery_form() -> None:
    settings = CORE.read_text(encoding="utf-8")
    assert "LastDeliveryFormId" in settings
    assert "SetLastDeliveryFormId" in settings
    assert "_lastDeliveryFormId = string.IsNullOrWhiteSpace(doc.LastDeliveryFormId)" in settings
    assert "LastDeliveryFormId = _lastDeliveryFormId" in settings
    main = (PAGES / "OrdersPage.xaml.cs").read_text(encoding="utf-8")
    assert "IndexOf(NFStudio.App.Core.AppSettings.LastDeliveryFormId)" in (PAGES / "OrdersPage.Templates.cs").read_text(encoding="utf-8")
    xaml = (PAGES / "OrdersPage.xaml").read_text(encoding="utf-8")
    assert 'SelectionChanged="OnDeliveryFormChanged"' in xaml
    templates = (PAGES / "OrdersPage.Templates.cs").read_text(encoding="utf-8")
    assert "private void OnDeliveryFormChanged" in templates
    assert "AppSettings.SetLastDeliveryFormId(id)" in templates
    assert "DeliveryMemoryHint" in xaml and "DeliveryMemoryHint.Text" in templates
    assert "private bool _loadingDeliveryForms;" in templates
    assert "if (_loadingDeliveryForms) return;" in templates
    assert "SelectRememberedDeliveryForm();" in main
    assert "UxCode_Orders_DeliveryMemoryUsed" in templates
