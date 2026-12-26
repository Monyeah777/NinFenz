using NFStudio.App.Core;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class ImportPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    // `import` op 对 html/docx/pdf/epub 是 fail-closed（app/core/src/ops/import_ops/sniff.rs:12）；
    // 这些格式只能走 IADE 页的 iade-import-file。picker 不再给它们，拖放也先拦。
    private static readonly string[] IadeOnlyExtensions = { ".pdf", ".docx", ".epub", ".html", ".htm", ".png", ".jpg", ".jpeg" };

    private static bool IsIadeOnly(string path) =>
        IadeOnlyExtensions.Contains(Path.GetExtension(path).ToLowerInvariant());

    public ImportPage()
    {
        InitializeComponent();
        BuildHome();
        Loaded += OnHomeLoaded;
    }

    private void OnDragOver(object sender, DragEventArgs e)
    {
        e.AcceptedOperation = Windows.ApplicationModel.DataTransfer.DataPackageOperation.Copy;
    }

    private async void OnDrop(object sender, DragEventArgs e)
    {
        try
        {
            if (!e.DataView.Contains(Windows.ApplicationModel.DataTransfer.StandardDataFormats.StorageItems)) return;
            var items = await e.DataView.GetStorageItemsAsync();
            var file = items.OfType<Windows.Storage.StorageFile>().FirstOrDefault();
            if (file is null) return;
            PathBox.Text = file.Path;
            if (IsIadeOnly(file.Path))
            {
                StatusText.Text = UxText.Get("UxCode_Import_IadeOnlyFormat");
                return;
            }
            if (_svc.Ensure())
            {
                var workbench = _svc.Workbench.Require();
                var ok = workbench.Import(file.Path);
                StatusText.Text = ok ? workbench.Message : workbench.Error;
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnDrop"); }
    }

    private async void OnBrowse(object sender, RoutedEventArgs e)
    {
        try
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
            StatusText.Text = UxText.Format("UxCode_Import_SelectedFormat", file.Name);
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnBrowse"); }
    }

    private void OnSample(object sender, RoutedEventArgs e)
    {
        // UX P1-1：试用样例写入临时区（带标记、可清除），不再写安装目录。
        var sample = CreateTrialSample();
        if (sample.Length == 0) return;
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var workbench = _svc.Workbench.Require();
        var ok = workbench.Import(sample);
        StatusText.Text = ok ? workbench.Message : workbench.Error;
    }

    private void OnImport(object sender, RoutedEventArgs e)
    {
        var path = PathBox.Text.Trim();
        if (path.Length == 0) { StatusText.Text = UxText.Get("UxCode_Import_SelectFileFirst"); return; }
        if (IsIadeOnly(path))
        {
            StatusText.Text = UxText.Get("UxCode_Import_IadeOnlyFormat");
            return;
        }
        if (!_svc.Ensure())
        {
            StatusText.Text = _svc.Error;
            return;
        }
        var workbench = _svc.Workbench.Require();
        var ok = workbench.Import(path);
        StatusText.Text = ok ? workbench.Message : workbench.Error;
    }
}
