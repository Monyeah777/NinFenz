using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class PortablePage : Page
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public string DefaultRoot { get; } = NFStudio.App.Core.HomePaths.DataHome();

    public PortablePage()
    {
        InitializeComponent();
    }

    private void OnExport(object sender, RoutedEventArgs e)
    {
        try
        {
            var zip = new NFStudio.App.Core.PortableService().Export(RootBox.Text.Trim(), ZipBox.Text.Trim());
            StatusText.Text = "已导出 " + zip;
        }
        catch (Exception ex) { StatusText.Text = "导出失败：" + ex.Message; }
    }

    private void OnImport(object sender, RoutedEventArgs e)
    {
        try
        {
            var report = new NFStudio.App.Core.PortableService().Import(ZipBox.Text.Trim(), RootBox.Text.Trim(), OverwriteBox.IsChecked == true);
            StatusText.Text = report.Message + (report.Conflicts.Count > 0 ? "；冲突 " + report.Conflicts.Count : "");
        }
        catch (Exception ex) { StatusText.Text = "导入失败：" + ex.Message; }
    }

    private void OnMerge(object sender, RoutedEventArgs e)
    {
        try
        {
            var report = new NFStudio.App.Core.PortableService().Merge(ZipBox.Text.Trim(), RootBox.Text.Trim());
            StatusText.Text = report.Message + (report.Conflicts.Count > 0 ? "；覆盖 " + report.Conflicts.Count : "");
        }
        catch (Exception ex) { StatusText.Text = "合并失败：" + ex.Message; }
    }
}
