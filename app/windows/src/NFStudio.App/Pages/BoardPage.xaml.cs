using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class BoardPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly string _root = HomePaths.DataHome();
    private JobStore? _store;
    private BoardJobService? _jobs;
    private BatchController? _controller;

    public BoardPage()
    {
        InitializeComponent();
        Refresh();
    }

    // SR-17：项目/Pack/Job 列表读盘移到后台，UI 线程只填控件。
    private void Refresh() => _ = RefreshAsync();

    private async Task RefreshAsync()
    {
        _store ??= new JobStore(_root);
        var store = _store;
        var lease = PageOps.Begin();
        try
        {
            await PageOps.RunAsync(lease,
                ct => BackgroundWork.Run(() =>
                    (Projects: new ProjectStore().List().Count, Packs: new PackStore().List().Count, Jobs: store.List()), ct),
                snapshot =>
                {
                    SummaryText.Text = UxText.Format("UxCode_Board_SummaryFormat", snapshot.Projects, snapshot.Packs);
                    JobList.Items.Clear();
                    foreach (var job in snapshot.Jobs) JobList.Items.Add(job.Title + " · " + job.Status + " · " + job.Id);
                });
        }
        catch (Exception ex) { if (PageOps.IsCurrent(lease)) App.ReportUiException(ex, "BoardPage.Refresh"); }
    }

    /// <summary>A-05: leaving the page cancels a running batch and invalidates late UI callbacks.</summary>
    protected override void OnNavigatedFrom(Microsoft.UI.Xaml.Navigation.NavigationEventArgs e)
    {
        _controller?.Cancel();
        base.OnNavigatedFrom(e);
    }

    private BoardJobService EnsureJobs()
    {
        _store ??= new JobStore(_root);
        _jobs ??= new BoardJobService(new BatchJobService(new ProductionService(_svc.Workbench.Require().Client)), _store);
        return _jobs;
    }

    private async void OnQueue(object sender, RoutedEventArgs e)
    {
        var lease = PageOps.Begin();
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            var files = Directory.Exists(InputBox.Text)
                ? Directory.EnumerateFiles(InputBox.Text, "*.*", SearchOption.TopDirectoryOnly)
                    .Where(f => new[] { ".md", ".txt", ".json" }.Contains(Path.GetExtension(f).ToLowerInvariant())).ToList()
                : new List<string>();
            if (files.Count == 0) { StatusText.Text = UxText.Get("UxCode_Board_NoInputFiles"); return; }
            _controller = new BatchController();
            var job = new JobRecord { Title = "Batch " + DateTime.Now.ToString("HHmmss"), OutDir = OutBox.Text, Files = files };
            await PageOps.RunAsync(lease,
                ct => BackgroundWork.Run(() => EnsureJobs().Run(job, _controller), ct),
                result =>
                {
                    StatusText.Text = result.Status + " · " + result.Manifest;
                    Refresh();
                });
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnQueue"); }
    }

    private void OnPause(object sender, RoutedEventArgs e) => _controller?.Pause();
    private void OnResume(object sender, RoutedEventArgs e) => _controller?.Resume();
    private async void OnRetry(object sender, RoutedEventArgs e)
    {
        var lease = PageOps.Begin();
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            var jobs = _store?.List();
            if (jobs is null || JobList.SelectedIndex < 0 || JobList.SelectedIndex >= jobs.Count) { StatusText.Text = UxText.Get("UxCode_Board_SelectJobFirst"); return; }
            _controller = new BatchController();
            var target = jobs[JobList.SelectedIndex];
            await PageOps.RunAsync(lease,
                ct => BackgroundWork.Run(() => EnsureJobs().Retry(target, _controller), ct),
                retry =>
                {
                    StatusText.Text = UxText.Format("UxCode_Board_RetryStatusFormat", retry.Status);
                    Refresh();
                });
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnRetry"); }
    }

    private async void OnReplay(object sender, RoutedEventArgs e)
    {
        var lease = PageOps.Begin();
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            var jobs = _store?.List();
            if (jobs is null || JobList.SelectedIndex < 0 || JobList.SelectedIndex >= jobs.Count) { StatusText.Text = UxText.Get("UxCode_Board_SelectJobFirst"); return; }
            _controller = new BatchController();
            var target = jobs[JobList.SelectedIndex];
            await PageOps.RunAsync(lease,
                ct => BackgroundWork.Run(() => EnsureJobs().Replay(target, _controller), ct),
                replay =>
                {
                    StatusText.Text = UxText.Format("UxCode_Board_ReplayStatusFormat", replay.Status);
                    Refresh();
                });
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnReplay"); }
    }

    private void OnJobSelected(object sender, SelectionChangedEventArgs e)
    {
        var jobs = _store?.List();
        if (jobs is null || JobList.SelectedIndex < 0 || JobList.SelectedIndex >= jobs.Count) return;
        var job = jobs[JobList.SelectedIndex];
        EventsText.Text = string.Join("\n", job.Events.TakeLast(8).Select(ev => ev.At + " " + ev.Status + " " + ev.Message));
    }
}
