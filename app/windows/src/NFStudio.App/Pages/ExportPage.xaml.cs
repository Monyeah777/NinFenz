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

    private ExportHistory History => new(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "NFStudio"));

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
        var results = new NFStudio.App.Core.ExportVerifier().Verify(OutDirBox.Text.Trim(), new[] { "md", "docx", "zip", "json" });
        StatusText.Text = string.Join("\n", results.Select(r => r.File + ": " + (r.Exists ? r.Sha256[..12] : "缺失")));
    }

    private void OnExportAll(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        var outDir = OutDirBox.Text.Trim();
        var ok = 0;
        foreach (var format in new[] { "md", "docx", "zip", "json" })
            if (AppServices.Workbench!.Export(outDir, format)) ok++;
        StatusText.Text = "已导出 " + ok + "/4 种格式到 " + outDir;
        foreach (var format in new[] { "md", "docx", "zip", "json" })
            History.Record(new ExportRecord(outDir, format, "ok", "batch", DateTime.Now.ToString("O")));
        RefreshHistory();
    }

    private void OnExport(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        var format = (FormatBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "md";
        var ok = AppServices.Workbench!.Export(OutDirBox.Text.Trim(), format);
        StatusText.Text = ok ? AppServices.Workbench.Message : AppServices.Workbench.Error;
        History.Record(new ExportRecord(OutDirBox.Text.Trim(), format, ok ? "ok" : "failed", ok ? AppServices.Workbench.Message : AppServices.Workbench.Error, DateTime.Now.ToString("O")));
        RefreshHistory();
    }
}
