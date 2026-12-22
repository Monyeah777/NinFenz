using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class BatchPage : Page
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public BatchPage()
    {
        InitializeComponent();
    }

    private BatchController? _controller;

    private void OnPause(object sender, RoutedEventArgs e) => _controller?.Pause();
    private void OnResume(object sender, RoutedEventArgs e) => _controller?.Resume();
    private void OnCancel(object sender, RoutedEventArgs e) => _controller?.Cancel();

    private void OnReplay(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure() || ManifestBox.Text.Length == 0) return;
        var result = new BatchJobService(new ProductionService(_svc.Workbench!.Client))
            .Replay(ManifestBox.Text, Path.Combine(Path.GetDirectoryName(ManifestBox.Text)!, "replay"));
        StatusText.Text = "重放 " + result.Results.Count + " 项；" + result.ManifestPath;
    }

    private async void OnRun(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            var picker = new Windows.Storage.Pickers.FolderPicker();
            picker.FileTypeFilter.Add("*");
            WindowInterop.InitializePicker(picker, this);
            var folder = await picker.PickSingleFolderAsync();
            if (folder is null) return;
            var outDir = Path.Combine(folder.Path, "nf-batch-out");
            var files = Directory.EnumerateFiles(folder.Path, "*.*", SearchOption.TopDirectoryOnly)
                .Where(f => new[] { ".md", ".txt", ".json" }.Contains(Path.GetExtension(f).ToLowerInvariant()));
            _controller = new BatchController();
            var maxItems = int.TryParse(MaxItemsBox.Text, out var parsed) ? Math.Max(1, parsed) : 100;
            var result = await Task.Run(() => new BatchJobService(new ProductionService(_svc.Workbench!.Client)).Run(files, outDir, _controller, maxItems));
            ManifestBox.Text = result.ManifestPath;
            StatusText.Text = result.Results.Count(r => r.Ok) + "/" + result.Results.Count + " ok；输出 " + outDir + "\n" +
                              string.Join("\n", result.Results.Where(r => !r.Ok).Take(5).Select(r => Path.GetFileName(r.Path) + ": " + r.Message));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnRun"); }
    }
}
