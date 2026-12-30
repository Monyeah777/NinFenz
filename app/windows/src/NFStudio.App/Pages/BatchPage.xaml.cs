using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class BatchPage : CancellablePage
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

    /// <summary>A-05: leaving the page cancels a running batch and invalidates late UI callbacks.</summary>
    protected override void OnNavigatedFrom(Microsoft.UI.Xaml.Navigation.NavigationEventArgs e)
    {
        _controller?.Cancel();
        base.OnNavigatedFrom(e);
    }

    private void OnReplay(object sender, RoutedEventArgs e) => _ = ReplayAsync();

    // SR-17：批处理重放移到后台线程；SR-21：取消时给出 cancelled 计数而不是只报成功数。
    private async Task ReplayAsync()
    {
        if (_controller != null) { StatusText.Text = UxText.Get("UxCode_Polish_Busy"); return; }
        var lease = PageOps.Begin();
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            if (string.IsNullOrWhiteSpace(ManifestBox.Text)) { StatusText.Text = UxText.Get("UxCode_Polish_PathRequired"); return; }
            var manifest = Path.GetFullPath(ManifestBox.Text.Trim());
            var batch = _controller = new BatchController();
            StatusText.Text = UxText.Get("UxCode_Batch_Replaying");
            await PageOps.RunAsync(lease,
                ct => BackgroundWork.Run(() => new BatchJobService(new ProductionService(_svc.Workbench.Require().Client))
                    .Replay(manifest, Path.Combine(Path.GetDirectoryName(manifest).Require(), "replay"), batch), ct),
                result => StatusText.Text = (result.Cancelled ? UxText.Get("UxCode_Batch_CancelledPrefix") : "") + UxText.Format("UxCode_Batch_ReplayResultFormat", result.Results.Count, result.ManifestPath));
        }
        catch (Exception uiEx) { if (PageOps.IsCurrent(lease)) App.ReportUiException(uiEx, "OnReplay"); }
        finally { _controller = null; }
    }

    private async void OnRun(object sender, RoutedEventArgs e)
    {
        if (_controller != null) { StatusText.Text = UxText.Get("UxCode_Polish_Busy"); return; }
        var batch = _controller = new BatchController();
        var lease = PageOps.Begin();
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            var picker = new Windows.Storage.Pickers.FolderPicker();
            picker.FileTypeFilter.Add("*");
            WindowInterop.InitializePicker(picker, this);
            var folder = await picker.PickSingleFolderAsync();
            if (folder is null || !PageOps.IsCurrent(lease)) return;
            var outDir = Path.Combine(folder.Path, "nf-batch-out");
            var files = Directory.EnumerateFiles(folder.Path, "*.*", SearchOption.TopDirectoryOnly)
                .Where(f => new[] { ".md", ".txt", ".json" }.Contains(Path.GetExtension(f).ToLowerInvariant()));
            StatusText.Text = UxText.Get("UxCode_Polish_Busy");
            var maxItems = int.TryParse(MaxItemsBox.Text, out var parsed) ? Math.Max(1, parsed) : 100;
            await PageOps.RunAsync(lease,
                ct => BackgroundWork.Run(() => new BatchJobService(new ProductionService(_svc.Workbench.Require().Client)).Run(files, outDir, batch, maxItems), ct),
                result =>
                {
                    ManifestBox.Text = result.ManifestPath;
                    StatusText.Text = (result.Cancelled ? UxText.Get("UxCode_Batch_CancelledPrefix") : "") +
                        UxText.Format("UxCode_Batch_RunSummaryFormat", result.Results.Count(r => r.Ok), result.Results.Count, outDir) + "\n" +
                        string.Join("\n", result.Results.Select(r => (r.Ok ? "✓ " : "× ") + Path.GetFileName(r.Path) + " · " + r.Message +
                            (r.OutputPath.Length > 0 ? "\n" + r.OutputPath : "")));
                });
        }
        catch (Exception uiEx) { if (PageOps.IsCurrent(lease)) App.ReportUiException(uiEx, "OnRun"); }
        finally { _controller = null; }
    }
}
