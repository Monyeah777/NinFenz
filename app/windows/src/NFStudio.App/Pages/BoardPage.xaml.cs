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
    private IReadOnlyList<JobRecord> _visibleJobs = Array.Empty<JobRecord>();
    private long _refreshVersion;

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
        var version = ++_refreshVersion;
        try
        {
            await PageOps.RunAsync(lease,
                ct => BackgroundWork.Run(() =>
                    (Projects: new ProjectStore().List().Count, Packs: new PackStore().List().Count, Jobs: store.List()), ct),
                snapshot =>
                {
                    if (version != _refreshVersion) return;
                    SummaryText.Text = UxText.Format("UxCode_Board_SummaryFormat", snapshot.Projects, snapshot.Packs);
                    var selectedId = SelectedJob()?.Id;
                    _visibleJobs = snapshot.Jobs;
                    JobList.Items.Clear();
                    foreach (var job in snapshot.Jobs) JobList.Items.Add(job.Title + " · " + job.Status + " · " + job.Id);
                    JobList.SelectedIndex = _visibleJobs.ToList().FindIndex(job => job.Id == selectedId);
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

    private void OnQueue(object sender, RoutedEventArgs e)
    {
        var input = InputBox.Text;
        var output = OutBox.Text;
        var title = "Batch " + DateTime.Now.ToString("HHmmss");
        var noInputMessage = UxText.Get("UxCode_Board_NoInputFiles");
        _ = RunJobAsync((jobs, controller) =>
        {
            var files = Directory.Exists(input)
                ? Directory.EnumerateFiles(input, "*.*", SearchOption.TopDirectoryOnly)
                    .Where(f => Path.GetExtension(f).ToLowerInvariant() is ".md" or ".txt" or ".json").Take(101).ToList()
                : new List<string>();
            if (files.Count == 0) throw new InvalidOperationException(noInputMessage);
            return jobs.Run(new JobRecord { Title = title, OutDir = output, Files = files }, controller);
        });
    }

    private void OnPause(object sender, RoutedEventArgs e) => _controller?.Pause();
    private void OnResume(object sender, RoutedEventArgs e) => _controller?.Resume();
    private void OnRetry(object sender, RoutedEventArgs e)
    {
        var target = SelectedJob();
        if (target is null) { StatusText.Text = UxText.Get("UxCode_Board_SelectJobFirst"); return; }
        _ = RunJobAsync((jobs, controller) => jobs.Retry(target, controller), result => UxText.Format("UxCode_Board_RetryStatusFormat", result.Status));
    }

    private void OnReplay(object sender, RoutedEventArgs e)
    {
        var target = SelectedJob();
        if (target is null) { StatusText.Text = UxText.Get("UxCode_Board_SelectJobFirst"); return; }
        _ = RunJobAsync((jobs, controller) => jobs.Replay(target, controller), result => UxText.Format("UxCode_Board_ReplayStatusFormat", result.Status));
    }

    private async Task RunJobAsync(Func<BoardJobService, BatchController, JobRecord> execute, Func<JobRecord, string>? message = null)
    {
        if (_controller is not null) { StatusText.Text = UxText.Get("UxCode_Polish_Busy"); return; }
        var lease = PageOps.Begin();
        var controller = _controller = new BatchController();
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            var jobs = EnsureJobs();
            StatusText.Text = UxText.Get("UxCode_Polish_Busy");
            using var registration = lease.Token.Register(controller.Cancel);
            await PageOps.RunAsync(lease,
                ct => BackgroundWork.Run(() => execute(jobs, controller), ct),
                result =>
                {
                    StatusText.Text = message is null ? result.Status + " · " + result.Manifest : message(result);
                    Refresh();
                });
        }
        catch (Exception uiEx) { if (PageOps.IsCurrent(lease)) App.ReportUiException(uiEx, "BoardPage.RunJob"); }
        finally { _controller = null; }
    }

    private JobRecord? SelectedJob() => JobList.SelectedIndex >= 0 && JobList.SelectedIndex < _visibleJobs.Count
        ? _visibleJobs[JobList.SelectedIndex] : null;

    private void OnJobSelected(object sender, SelectionChangedEventArgs e)
    {
        var job = SelectedJob();
        if (job is null) { EventsText.Text = ""; return; }
        EventsText.Text = string.Join("\n", job.Events.TakeLast(8).Select(ev => ev.At + " " + ev.Status + " " + ev.Message));
    }
}
