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

    private void OnReplay(object sender, RoutedEventArgs e) => _ = ReplayAsync();

    // SR-17：批处理重放移到后台线程；SR-21：取消时给出 cancelled 计数而不是只报成功数。
    private async Task ReplayAsync()
    {
        try
        {
            if (!_svc.Ensure() || ManifestBox.Text.Length == 0) return;
            var manifest = ManifestBox.Text;
            _controller = new BatchController();
            StatusText.Text = "重放中…（后台执行）";
            var result = await BackgroundWork.Run(() => new BatchJobService(new ProductionService(_svc.Workbench.Require().Client))
                .Replay(manifest, Path.Combine(Path.GetDirectoryName(manifest).Require(), "replay"), _controller));
            StatusText.Text = (result.Cancelled ? "已取消；" : "") + "重放 " + result.Results.Count + " 项；" + result.ManifestPath;
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnReplay"); }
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
            var result = await Task.Run(() => new BatchJobService(new ProductionService(_svc.Workbench.Require().Client)).Run(files, outDir, _controller, maxItems));
            ManifestBox.Text = result.ManifestPath;
            StatusText.Text = result.Results.Count(r => r.Ok) + "/" + result.Results.Count + " ok；输出 " + outDir + "\n" +
                              string.Join("\n", result.Results.Where(r => !r.Ok).Take(5).Select(r => Path.GetFileName(r.Path) + ": " + r.Message));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnRun"); }
    }
}
