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

    // SR-17：整根复制+zip/解压移到后台线程（按钮事件本身不阻塞 UI；执行期间禁用重复点击）。
    private bool _busy;

    private void OnExport(object sender, RoutedEventArgs e) =>
        _ = RunAsync("导出", () => "已导出 " + new NFStudio.App.Core.PortableService().Export(RootBox.Text.Trim(), ZipBox.Text.Trim()));

    private void OnImport(object sender, RoutedEventArgs e) =>
        _ = RunAsync("导入", () =>
        {
            var report = new NFStudio.App.Core.PortableService().Import(ZipBox.Text.Trim(), RootBox.Text.Trim(), OverwriteBox.IsChecked == true);
            return report.Message + (report.Conflicts.Count > 0 ? "；冲突 " + report.Conflicts.Count : "");
        });

    private void OnMerge(object sender, RoutedEventArgs e) =>
        _ = RunAsync("合并", () =>
        {
            var report = new NFStudio.App.Core.PortableService().Merge(ZipBox.Text.Trim(), RootBox.Text.Trim());
            return report.Message + (report.Conflicts.Count > 0 ? "；覆盖 " + report.Conflicts.Count : "");
        });

    private async Task RunAsync(string label, Func<string> work)
    {
        if (_busy) { StatusText.Text = "上一项操作仍在进行中…"; return; }
        _busy = true;
        StatusText.Text = label + "中…（后台执行）";
        try { StatusText.Text = await NFStudio.App.Core.BackgroundWork.Run(work); }
        catch (Exception ex) { StatusText.Text = label + "失败：" + ex.Message; }
        finally { _busy = false; }
    }
}
