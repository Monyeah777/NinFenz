using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class ExportPage : Page
{
    public ExportPage()
    {
        InitializeComponent();
    }

    private void OnExportAll(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        var outDir = OutDirBox.Text.Trim();
        var ok = 0;
        foreach (var format in new[] { "md", "docx", "zip", "json" })
            if (AppServices.Workbench!.Export(outDir, format)) ok++;
        StatusText.Text = "已导出 " + ok + "/4 种格式到 " + outDir;
    }

    private void OnExport(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        var format = (FormatBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "md";
        var ok = AppServices.Workbench!.Export(OutDirBox.Text.Trim(), format);
        StatusText.Text = ok ? AppServices.Workbench.Message : AppServices.Workbench.Error;
    }
}
