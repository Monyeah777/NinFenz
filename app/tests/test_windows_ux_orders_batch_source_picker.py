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
    assert "if (file is not null) { box.Text = file.Path; ShowStatus(UxText.Format(\"UxCode_Orders_BatchSourceChosenFormat\", Path.GetFileName(file.Path))); }" in src
    assert "App.ReportUiException(ex, \"Orders.BatchSourceBrowse\")" in src
    assert src.count("sourceRow.Children.Add(MakeBatchSourceButton(sourceBox))") == 3
    assert 'AutomationProperties.SetName(button, UxText.Get("UxCode_Orders_BatchBrowseButton"))' in src


def test_batch_source_fields_accept_csv_json_drops() -> None:
    src = SRC.read_text(encoding="utf-8")
    assert src.count("sourceBox.AllowDrop = true; sourceBox.DragOver += OnBatchSourceDragOver; sourceBox.Drop += OnBatchSourceDrop;") == 3
    assert "private void OnBatchSourceDragOver" in src
    assert "private async void OnBatchSourceDrop" in src
    assert "GetStorageItemsAsync()" in src
    assert 'f.FileType.Equals(".csv", StringComparison.OrdinalIgnoreCase)' in src
    assert 'f.FileType.Equals(".json", StringComparison.OrdinalIgnoreCase)' in src
    assert "if (file is null)" in src and "UxCode_Orders_BatchDropUnsupported" in src
    assert "App.ReportUiException(ex, \"Orders.BatchSourceDrop\")" in src


def test_batch_source_picker_and_drop_confirm_selected_filename() -> None:
    src = SRC.read_text(encoding="utf-8")
    assert src.count("UxText.Format(\"UxCode_Orders_BatchSourceChosenFormat\", Path.GetFileName(file.Path))") == 2
    assert "UxCode_Orders_BatchSourceChosenFormat" in src

