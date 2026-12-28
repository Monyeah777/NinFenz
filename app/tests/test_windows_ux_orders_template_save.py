"""p30: save-as-template UI must be explicit, cancellable, name-validated and backed by the CLI bridge."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages"
TEMPLATES = PAGES / "OrdersPage.Templates.cs"
XAML = PAGES / "OrdersPage.xaml"


def test_orders_save_template_dialog_is_safe_and_confirmed() -> None:
    src = TEMPLATES.read_text(encoding="utf-8")
    assert "private async void OnSaveTemplate" in src
    assert "DefaultButton = ContentDialogButton.Close" in src
    assert "if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;" in src
    assert "if (name.Length == 0)" in src
    assert "bridge.SaveTemplate(row.Id, name)" in src
    assert "AutomationProperties.SetName(nameBox" in src
    assert "App.ReportUiException(ex, \"Orders.SaveTemplate\")" in src
    assert 'x:Name="SaveTemplateButton"' in XAML.read_text(encoding="utf-8")
