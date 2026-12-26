using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class PortablePage : CancellablePage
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
        _ = RunAsync(UxText.Get("UxCode_Portable_LabelExport"), ct => UxText.Format("UxCode_Portable_ExportedFormat", new NFStudio.App.Core.PortableService().Export(RootBox.Text.Trim(), ZipBox.Text.Trim(), ct)));

    private void OnImport(object sender, RoutedEventArgs e) =>
        _ = RunAsync(UxText.Get("UxCode_Portable_LabelImport"), ct =>
        {
            var report = new NFStudio.App.Core.PortableService().Import(ZipBox.Text.Trim(), RootBox.Text.Trim(), OverwriteBox.IsChecked == true, ct);
            return report.Message + (report.Conflicts.Count > 0 ? UxText.Format("UxCode_Portable_ConflictsSuffixFormat", report.Conflicts.Count) : "");
        });

    private void OnMerge(object sender, RoutedEventArgs e) =>
        _ = RunAsync(UxText.Get("UxCode_Portable_LabelMerge"), ct =>
        {
            var report = new NFStudio.App.Core.PortableService().Merge(ZipBox.Text.Trim(), RootBox.Text.Trim(), ct);
            return report.Message + (report.Conflicts.Count > 0 ? UxText.Format("UxCode_Portable_OverwrittenSuffixFormat", report.Conflicts.Count) : "");
        });

    private async Task RunAsync(string label, Func<CancellationToken, string> work)
    {
        if (_busy) { StatusText.Text = UxText.Get("UxCode_Portable_Busy"); return; }
        _busy = true;
        var lease = PageOps.Begin();
        StatusText.Text = UxText.Format("UxCode_Portable_RunningFormat", label);
        try
        {
            await PageOps.RunAsync(lease,
                ct => NFStudio.App.Core.BackgroundWork.Run(() => work(ct), ct),
                text => StatusText.Text = text);
        }
        catch (Exception ex) { if (PageOps.IsCurrent(lease)) StatusText.Text = UxText.Format("UxCode_Portable_FailedFormat", label, ex.Message); }
        finally { _busy = false; }
    }
}
