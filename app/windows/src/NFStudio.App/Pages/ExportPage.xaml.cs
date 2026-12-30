using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class ExportPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public ExportPage()
    {
        InitializeComponent();
        ReuseExport.Content = UxText.Get("UxCode_Polish_Reuse");
        AllowReplace.Content = UxText.Get("UxCode_Polish_AllowReplace");
        OutDirBox.RegisterPropertyChangedCallback(TextBox.TextProperty, (_, _) => ResetTargets());
        FormatBox.SelectionChanged += (_, _) => ResetTargets();
        RefreshHistory();
    }

    private void OnPreview(object sender, RoutedEventArgs e)
    {
        CancelVerification();
        if (!_svc.Ensure()) return;
        var workbench = _svc.Workbench.Require();
        PreviewBox.Text = workbench.Markdown;
        SectionList.Items.Clear();
        if (workbench.CurrentOutput is null)
        {
            PreviewBox.Text = workbench.PreviousOutput?.Markdown ?? "";
            StatusText.Text = workbench.OutputHint;
            return;
        }
        foreach (var line in PreviewBox.Text.Split('\n').Where(l => l.TrimStart().StartsWith("#"))) SectionList.Items.Add(line.Trim());
        StatusText.Text = UxText.Format("UxCode_Export_SectionCountFormat", SectionList.Items.Count);
    }

    private void OnRetry(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        var workbench = _svc.Workbench.Require();
        var built = workbench.Build();
        OnPreview(sender, e);
        StatusText.Text = built ? workbench.Message : workbench.Error + " " + workbench.OutputHint;
    }

    private ExportHistory History => new(NFStudio.App.Core.HomePaths.DataHome());
    private ExportRecord[] _history = Array.Empty<ExportRecord>();
    private string? _lastTargets;
    private CancellationTokenSource? _verification;
    private static readonly string[] Formats = { "md", "docx", "zip", "json", "html", "epub", "pdf" };

    private void CancelVerification()
    {
        if (_verification is not { } active) return;
        _verification = null;
        active.Cancel();
        StatusText.Text = "";
    }

    private void ResetTargets()
    {
        CancelVerification();
        _lastTargets = null;
        AllowReplace.IsChecked = false;
        AllowReplace.Visibility = Visibility.Collapsed;
        ExportTargets.Text = "";
    }

    private bool CheckTargets(string outDir, IEnumerable<string> formats)
    {
        try
        {
            var targets = formats.Select(f => new FileInfo(Path.Combine(outDir, "result." + f))).ToList();
            var report = string.Join("\n", targets.Select(file => file.FullName + " · " +
                (file.Exists ? UxText.Get("UxCode_Polish_Exists") + " " + file.LastWriteTimeUtc.ToString("O") + " · " + file.Length
                    : UxText.Get("UxCode_Polish_Fresh"))));
            var exists = targets.Any(file => file.Exists);
            var allowed = !exists || (_lastTargets == report && AllowReplace.IsChecked == true);
            _lastTargets = report;
            ExportTargets.Text = report;
            AllowReplace.IsChecked = false;
            AllowReplace.Visibility = exists ? Visibility.Visible : Visibility.Collapsed;
            if (!allowed)
            {
                StatusText.Text = UxText.Get("UxCode_Polish_AllowReplace");
                AllowReplace.Focus(FocusState.Programmatic);
                ExportTargets.StartBringIntoView();
            }
            return allowed;
        }
        catch (Exception ex) { StatusText.Text = UxText.Format("UxCode_Export_OutputDirUnavailableFormat", ex.Message); return false; }
    }

    private void OnReuseExport(object sender, RoutedEventArgs e)
    {
        CancelVerification();
        var index = HistoryList.SelectedIndex;
        if (index < 0 || index >= _history.Length) { StatusText.Text = UxText.Get("UxCode_Polish_SelectHistory"); return; }
        var record = _history[index];
        for (int i = 0; i < FormatBox.Items.Count; i++)
        {
            if ((FormatBox.Items[i] as ComboBoxItem)?.Content?.ToString() != record.Format) continue;
            OutDirBox.Text = record.OutDir;
            FormatBox.SelectedIndex = i;
            ResetTargets();
            StatusText.Text = record.Format + " · " + record.OutDir + "\n" + record.Message;
            OutDirBox.Focus(FocusState.Programmatic);
            return;
        }
        StatusText.Text = UxText.Get("UxCode_Polish_UnknownFormat");
    }

    private void RefreshHistory()
    {
        HistoryList.Items.Clear();
        _history = History.List().Take(10).ToArray();
        foreach (var record in _history) HistoryList.Items.Add(record.At + " · " + record.Format + " · " + record.Status + " · " + record.OutDir);
    }

    private void OnRedo(object sender, RoutedEventArgs e)
    {
        CancelVerification();
        var last = _history.FirstOrDefault();
        if (last is null) { StatusText.Text = UxText.Get("UxCode_Export_NoHistory"); return; }
        if (History.Latest != last) { RefreshHistory(); StatusText.Text = UxText.Get("UxCode_Polish_Reload"); return; }
        OutDirBox.Text = last.OutDir;
        for (var i = 0; i < FormatBox.Items.Count; i++)
            if ((FormatBox.Items[i] as ComboBoxItem)?.Content?.ToString() == last.Format) FormatBox.SelectedIndex = i;
        if ((FormatBox.SelectedItem as ComboBoxItem)?.Content?.ToString() == last.Format) OnExport(sender, e);
        else StatusText.Text = UxText.Get("UxCode_Polish_UnknownFormat");
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (string.IsNullOrWhiteSpace(OutDirBox.Text)) { StatusText.Text = UxText.Get("UxCode_Export_OutputDirRequired"); return; }
        _ = VerifyAsync(OutDirBox.Text.Trim());
    }

    private async Task VerifyAsync(string directory)
    {
        CancelVerification();
        var lease = PageOps.Begin();
        using var source = CancellationTokenSource.CreateLinkedTokenSource(lease.Token);
        _verification = source;
        try
        {
            StatusText.Text = UxText.Get("UxCode_Polish_Busy");
            var results = await BackgroundWork.Run(() => new ExportVerifier().Verify(directory, Formats, source.Token), source.Token);
            if (PageOps.IsCurrent(lease) && !source.IsCancellationRequested) ShowVerification(results);
        }
        catch (OperationCanceledException) when (source.IsCancellationRequested) { return; }
        catch (Exception ex)
        {
            if (PageOps.IsCurrent(lease) && !source.IsCancellationRequested)
                StatusText.Text = UxText.Format("UxCode_Export_OutputDirUnavailableFormat", ex.Message);
        }
        finally { if (ReferenceEquals(_verification, source)) _verification = null; }
    }

    private void ShowVerification(IReadOnlyList<ExportVerify> results)
    {
        var lines = results.Select(r => Path.GetFileName(r.Path) + ": " + (r.ReadFailed ? UxText.Get("UxCode_Export_ReadFailed")
            : r.Exists ? r.Sha256[..12] : UxText.Get("UxCode_Export_Missing"))).ToList();
        if (results.Any(r => !r.Exists)) lines.Add(UxText.Get("UxCode_Export_MissingHint"));
        StatusText.Text = string.Join("\n", lines);
    }

    private bool CheckOutput()
    {
        CancelVerification();
        var workbench = _svc.Workbench.Require();
        if (workbench.CurrentOutput is null) { StatusText.Text = workbench.OutputHint; return false; }
        if (PreviewBox.Text.Length == 0 || PreviewBox.Text.ReplaceLineEndings() == workbench.Markdown.ReplaceLineEndings()) return true;
        StatusText.Text = UxText.Get("UxCode_Studio_RefreshPreview");
        return false;
    }

    private void OnExportAll(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        if (!CheckOutput()) return;
        var outDir = OutDirBox.Text.Trim();
        if (outDir.Length == 0) { StatusText.Text = UxText.Get("UxCode_Export_OutputDirRequired"); return; }
        if (!CheckTargets(outDir, Formats)) return;
        try { Directory.CreateDirectory(outDir); }
        catch (Exception ex) { StatusText.Text = UxText.Format("UxCode_Export_OutputDirUnavailableFormat", ex.Message); return; }
        var ok = 0;
        var workbench = _svc.Workbench.Require();
        var lines = new List<string>();
        var records = new List<ExportRecord>();
        foreach (var format in Formats)
        {
            var success = workbench.Export(outDir, format);
            var message = success ? (workbench.Message ?? "ok") : (workbench.Error ?? UxText.Get("UxCode_Export_FailedFallback"));
            if (success) ok++;
            lines.Add((success ? "✓ " : "× ") + format + " · " + message);
            records.Add(new ExportRecord(outDir, format, success ? "ok" : "failed", message, DateTime.Now.ToString("O")));
        }
        var suffix = lines.Count == 0 ? "" : "\n" + string.Join("\n", lines);
        StatusText.Text = UxText.Format("UxCode_Export_ExportedFormatsFormat", ok, outDir, suffix);
        SaveHistory(records);
    }

    private void OnExport(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        var format = (FormatBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "md";
        if (!CheckOutput()) return;
        var outDir = OutDirBox.Text.Trim();
        if (outDir.Length == 0) { StatusText.Text = UxText.Get("UxCode_Export_OutputDirRequired"); return; }
        if (!CheckTargets(outDir, new[] { format })) return;
        try { Directory.CreateDirectory(outDir); }
        catch (Exception ex) { StatusText.Text = UxText.Format("UxCode_Export_OutputDirUnavailableFormat", ex.Message); return; }
        var workbench = _svc.Workbench.Require();
        var ok = workbench.Export(outDir, format);
        var detail = ok ? (workbench.Message ?? "ok") : (workbench.Error ?? UxText.Get("UxCode_Export_FailedFallback"));
        StatusText.Text = detail;
        SaveHistory(new[] { new ExportRecord(outDir, format, ok ? "ok" : "failed", detail, DateTime.Now.ToString("O")) });
    }

    private void SaveHistory(IReadOnlyList<ExportRecord> records)
    {
        try { History.RecordRange(records); RefreshHistory(); }
        catch (Exception ex)
        {
            StatusText.Text += "\n" + UxText.Get("UxCode_Export_HistoryUnavailable");
            StartupDiag.WriteCrash(ex, "export_history");
        }
    }
}
