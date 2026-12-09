using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class BatchPage : Page
{
    public BatchPage()
    {
        InitializeComponent();
    }

    private async void OnRun(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var picker = new Windows.Storage.Pickers.FolderPicker();
        picker.FileTypeFilter.Add("*");
        if (App.MainWindow is not null)
            WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(App.MainWindow));
        var folder = await picker.PickSingleFolderAsync();
        if (folder is null) return;
        var outDir = Path.Combine(folder.Path, "nf-batch-out");
        var files = Directory.EnumerateFiles(folder.Path, "*.*", SearchOption.TopDirectoryOnly)
            .Where(f => new[] { ".md", ".txt", ".json" }.Contains(Path.GetExtension(f).ToLowerInvariant()));
        var batch = new BatchService(new ProductionService(AppServices.Workbench!.Client));
        var results = batch.Run(files, outDir);
        StatusText.Text = results.Count(r => r.Ok) + "/" + results.Count + " ok；输出 " + outDir + "\n" +
                          string.Join("\n", results.Where(r => !r.Ok).Take(5).Select(r => Path.GetFileName(r.Path) + ": " + r.Message));
    }
}
