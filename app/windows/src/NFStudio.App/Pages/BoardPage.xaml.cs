using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class BoardPage : Page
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

    private void Refresh()
    {
        var projects = new ProjectStore().List();
        var packs = new PackStore().List();
        SummaryText.Text = projects.Count + " 个项目 · " + packs.Count + " 个 Pack";
        _store = new JobStore(_root);
        JobList.Items.Clear();
        foreach (var job in _store.List()) JobList.Items.Add(job.Title + " · " + job.Status + " · " + job.Id);
    }

    private BoardJobService EnsureJobs()
    {
        _store ??= new JobStore(_root);
        _jobs ??= new BoardJobService(new BatchJobService(new ProductionService(_svc.Workbench!.Client)), _store);
        return _jobs;
    }

    private async void OnQueue(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            var files = Directory.Exists(InputBox.Text)
                ? Directory.EnumerateFiles(InputBox.Text, "*.*", SearchOption.TopDirectoryOnly)
                    .Where(f => new[] { ".md", ".txt", ".json" }.Contains(Path.GetExtension(f).ToLowerInvariant())).ToList()
                : new List<string>();
            if (files.Count == 0) { StatusText.Text = "输入文件夹没有 md/txt/json。"; return; }
            _controller = new BatchController();
            var job = new JobRecord { Title = "Batch " + DateTime.Now.ToString("HHmmss"), OutDir = OutBox.Text, Files = files };
            var result = await Task.Run(() => EnsureJobs().Run(job, _controller));
            StatusText.Text = result.Status + " · " + result.Manifest;
            Refresh();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnQueue"); }
    }

    private void OnPause(object sender, RoutedEventArgs e) => _controller?.Pause();
    private void OnResume(object sender, RoutedEventArgs e) => _controller?.Resume();
    private async void OnRetry(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            var jobs = _store?.List();
            if (jobs is null || JobList.SelectedIndex < 0 || JobList.SelectedIndex >= jobs.Count) { StatusText.Text = "先选一个 job"; return; }
            _controller = new BatchController();
            var target = jobs[JobList.SelectedIndex];
            var retry = await Task.Run(() => EnsureJobs().Retry(target, _controller));
            StatusText.Text = "重试 " + retry.Status;
            Refresh();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnRetry"); }
    }

    private async void OnReplay(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            var jobs = _store?.List();
            if (jobs is null || JobList.SelectedIndex < 0 || JobList.SelectedIndex >= jobs.Count) { StatusText.Text = "先选一个 job"; return; }
            _controller = new BatchController();
            var target = jobs[JobList.SelectedIndex];
            var replay = await Task.Run(() => EnsureJobs().Replay(target, _controller));
            StatusText.Text = "回放 " + replay.Status;
            Refresh();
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
