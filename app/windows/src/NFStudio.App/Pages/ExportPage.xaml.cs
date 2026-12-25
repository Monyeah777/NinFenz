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
        RefreshHistory();
    }

    private void OnPreview(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        PreviewBox.Text = _svc.Workbench.Require().Markdown;
        SectionList.Items.Clear();
        foreach (var line in PreviewBox.Text.Split('\n').Where(l => l.TrimStart().StartsWith("#"))) SectionList.Items.Add(line.Trim());
        StatusText.Text = SectionList.Items.Count + " 个章节";
    }

    private void OnRetry(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        var workbench = _svc.Workbench.Require();
        StatusText.Text = workbench.Build() ? workbench.Message : workbench.Error;
    }

    private ExportHistory History => new(NFStudio.App.Core.HomePaths.DataHome());

    private void RefreshHistory()
    {
        HistoryList.Items.Clear();
        foreach (var record in History.List().Take(10)) HistoryList.Items.Add(record.At + " · " + record.Format + " · " + record.Status + " · " + record.OutDir);
    }

    private void OnRedo(object sender, RoutedEventArgs e)
    {
        var last = History.Latest;
        if (last is null) { StatusText.Text = "没有导出历史"; return; }
        OutDirBox.Text = last.OutDir;
        for (var i = 0; i < FormatBox.Items.Count; i++)
            if ((FormatBox.Items[i] as ComboBoxItem)?.Content?.ToString() == last.Format) FormatBox.SelectedIndex = i;
        OnExport(sender, e);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        var results = new NFStudio.App.Core.ExportVerifier().Verify(OutDirBox.Text.Trim(), new[] { "md", "docx", "zip", "json", "html", "epub", "pdf" });
        StatusText.Text = string.Join("\n", results.Select(r => Path.GetFileName(r.Path) + ": " + (r.Exists ? r.Sha256[..12] : "缺失")));
    }

    private void OnExportAll(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        var outDir = OutDirBox.Text.Trim();
        if (outDir.Length == 0) { StatusText.Text = "先填输出目录。"; return; }
        try { Directory.CreateDirectory(outDir); }
        catch (Exception ex) { StatusText.Text = "输出目录不可用：" + ex.Message; return; }
        var ok = 0;
        var lines = new List<string>();
        foreach (var format in new[] { "md", "docx", "zip", "json", "html", "epub", "pdf" })
        {
            var workbench = _svc.Workbench.Require();
            var success = workbench.Export(outDir, format);
            var message = success ? (workbench.Message ?? "ok") : (workbench.Error ?? "导出失败");
            if (success) ok++; else lines.Add(format + ": " + message);
            History.Record(new ExportRecord(outDir, format, success ? "ok" : "failed", message, DateTime.Now.ToString("O")));
        }
        StatusText.Text = "已导出 " + ok + "/7 种格式到 " + outDir + (lines.Count == 0 ? "" : "\n" + string.Join("\n", lines));
        RefreshHistory();
    }

    private void OnExport(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        var format = (FormatBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "md";
        var outDir = OutDirBox.Text.Trim();
        if (outDir.Length == 0) { StatusText.Text = "先填输出目录。"; return; }
        try { Directory.CreateDirectory(outDir); }
        catch (Exception ex) { StatusText.Text = "输出目录不可用：" + ex.Message; return; }
        var workbench = _svc.Workbench.Require();
        var ok = workbench.Export(outDir, format);
        var detail = ok ? (workbench.Message ?? "ok") : (workbench.Error ?? "导出失败");
        StatusText.Text = detail;
        History.Record(new ExportRecord(outDir, format, ok ? "ok" : "failed", detail, DateTime.Now.ToString("O")));
        RefreshHistory();
    }
}
