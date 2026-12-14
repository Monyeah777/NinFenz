using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class ExportPage : Page
{
    public ExportPage()
    {
        InitializeComponent();
        RefreshHistory();
    }

    private void OnPreview(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        PreviewBox.Text = AppServices.Workbench!.Markdown;
        SectionList.Items.Clear();
        foreach (var line in PreviewBox.Text.Split('\n').Where(l => l.TrimStart().StartsWith("#"))) SectionList.Items.Add(line.Trim());
        StatusText.Text = SectionList.Items.Count + " 个章节";
    }

    private void OnRetry(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        StatusText.Text = AppServices.Workbench!.Build() ? AppServices.Workbench.Message : AppServices.Workbench.Error;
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
        if (!AppServices.Ensure()) return;
        var outDir = OutDirBox.Text.Trim();
        if (outDir.Length == 0) { StatusText.Text = "先填输出目录。"; return; }
        try { Directory.CreateDirectory(outDir); }
        catch (Exception ex) { StatusText.Text = "输出目录不可用：" + ex.Message; return; }
        var ok = 0;
        var lines = new List<string>();
        foreach (var format in new[] { "md", "docx", "zip", "json", "html", "epub", "pdf" })
        {
            var success = AppServices.Workbench!.Export(outDir, format);
            var message = success ? (AppServices.Workbench.Message ?? "ok") : (AppServices.Workbench.Error ?? "导出失败");
            if (success) ok++; else lines.Add(format + ": " + message);
            History.Record(new ExportRecord(outDir, format, success ? "ok" : "failed", message, DateTime.Now.ToString("O")));
        }
        StatusText.Text = "已导出 " + ok + "/7 种格式到 " + outDir + (lines.Count == 0 ? "" : "\n" + string.Join("\n", lines));
        RefreshHistory();
    }

    private void OnExport(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        var format = (FormatBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "md";
        var outDir = OutDirBox.Text.Trim();
        if (outDir.Length == 0) { StatusText.Text = "先填输出目录。"; return; }
        try { Directory.CreateDirectory(outDir); }
        catch (Exception ex) { StatusText.Text = "输出目录不可用：" + ex.Message; return; }
        var ok = AppServices.Workbench!.Export(outDir, format);
        var detail = ok ? (AppServices.Workbench.Message ?? "ok") : (AppServices.Workbench.Error ?? "导出失败");
        StatusText.Text = detail;
        History.Record(new ExportRecord(outDir, format, ok ? "ok" : "failed", detail, DateTime.Now.ToString("O")));
        RefreshHistory();
    }
}
