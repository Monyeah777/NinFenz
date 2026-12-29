"""p32: batch source fields offer a file picker so CSV/JSON paths need not be typed by hand."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrdersPage.Templates.cs"


def test_batch_source_picker_is_csv_json_only_and_accessible() -> None:
    src = SRC.read_text(encoding="utf-8")
    assert "private async void OnBatchSourceBrowse" in src
    assert "new Windows.Storage.Pickers.FileOpenPicker()" in src
    assert 'picker.FileTypeFilter.Add(".csv")' in src
    assert 'picker.FileTypeFilter.Add(".json")' in src
    assert "WindowInterop.InitializePicker(picker, this)" in src
    assert "if (file is not null) box.Text = file.Path" in src
    assert "App.ReportUiException(ex, \"Orders.BatchSourceBrowse\")" in src
    assert src.count("sourceRow.Children.Add(MakeBatchSourceButton(sourceBox))") == 3
    assert 'AutomationProperties.SetName(button, UxText.Get("UxCode_Orders_BatchBrowseButton"))' in src
