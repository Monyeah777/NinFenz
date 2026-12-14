using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class ImportPage : Page
{
    // `import` op 对 html/docx/pdf/epub 是 fail-closed（app/core/src/ops/import_ops/sniff.rs:12）；
    // 这些格式只能走 IADE 页的 iade-import-file。picker 不再给它们，拖放也先拦。
    private static readonly string[] IadeOnlyExtensions = { ".pdf", ".docx", ".epub", ".html", ".htm", ".png", ".jpg", ".jpeg" };

    private static bool IsIadeOnly(string path) =>
        IadeOnlyExtensions.Contains(Path.GetExtension(path).ToLowerInvariant());

    public ImportPage()
    {
        InitializeComponent();
    }

    private void OnDragOver(object sender, DragEventArgs e)
    {
        e.AcceptedOperation = Windows.ApplicationModel.DataTransfer.DataPackageOperation.Copy;
    }

    private async void OnDrop(object sender, DragEventArgs e)
    {
        if (!e.DataView.Contains(Windows.ApplicationModel.DataTransfer.StandardDataFormats.StorageItems)) return;
        var items = await e.DataView.GetStorageItemsAsync();
        var file = items.OfType<Windows.Storage.StorageFile>().FirstOrDefault();
        if (file is null) return;
        PathBox.Text = file.Path;
        if (IsIadeOnly(file.Path))
        {
            StatusText.Text = "该格式不在导入页：请到 IADE 页导入 .pdf/.docx/.epub/.html（图片需 NF_APP_OCR_CMD）。";
            return;
        }
        if (AppServices.Ensure())
        {
            var ok = AppServices.Workbench!.Import(file.Path);
            StatusText.Text = ok ? AppServices.Workbench.Message : AppServices.Workbench.Error;
        }
    }

    private async void OnBrowse(object sender, RoutedEventArgs e)
    {
        var picker = new Windows.Storage.Pickers.FileOpenPicker();
        picker.FileTypeFilter.Add(".md");
        picker.FileTypeFilter.Add(".markdown");
        picker.FileTypeFilter.Add(".txt");
        picker.FileTypeFilter.Add(".json");
        picker.FileTypeFilter.Add(".yaml");
        picker.FileTypeFilter.Add(".yml");
        picker.FileTypeFilter.Add(".csv");
        WindowInterop.InitializePicker(picker, this);
        var file = await picker.PickSingleFileAsync();
        if (file is null) return;
        PathBox.Text = file.Path;
        StatusText.Text = "已选择 " + file.Name;
    }

    private void OnSample(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var sample = Path.Combine(AppContext.BaseDirectory, "sample.md");
        File.WriteAllText(sample, "# 示例\n\n这是一份 P0 示例正文。\n", System.Text.Encoding.UTF8);
        var ok = AppServices.Workbench!.Import(sample);
        StatusText.Text = ok ? AppServices.Workbench.Message : AppServices.Workbench.Error;
    }

    private void OnImport(object sender, RoutedEventArgs e)
    {
        var path = PathBox.Text.Trim();
        if (path.Length == 0) { StatusText.Text = "先选择文件。"; return; }
        if (IsIadeOnly(path))
        {
            StatusText.Text = "该格式不在导入页：请到 IADE 页导入 .pdf/.docx/.epub/.html（图片需 NF_APP_OCR_CMD）。";
            return;
        }
        if (!AppServices.Ensure())
        {
            StatusText.Text = AppServices.Error;
            return;
        }
        var ok = AppServices.Workbench!.Import(path);
        StatusText.Text = ok ? AppServices.Workbench.Message : AppServices.Workbench.Error;
    }
}
