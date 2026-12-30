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
        _ = RunAsync(UxText.Get("UxCode_Portable_LabelExport"), (root, zip, overwrite, ct) => UxText.Format("UxCode_Portable_ExportedFormat", new NFStudio.App.Core.PortableService().Export(root, zip, ct)));

    private void OnImport(object sender, RoutedEventArgs e) =>
        _ = RunAsync(UxText.Get("UxCode_Portable_LabelImport"), (root, zip, overwrite, ct) =>
        {
            var report = new NFStudio.App.Core.PortableService().Import(zip, root, overwrite, ct);
            return report.Message + (report.Conflicts.Count > 0 ? UxText.Format("UxCode_Portable_ConflictsSuffixFormat", report.Conflicts.Count) : "") + "\n" + string.Join("\n", report.Conflicts);
        });

    private void OnMerge(object sender, RoutedEventArgs e) =>
        _ = RunAsync(UxText.Get("UxCode_Portable_LabelMerge"), (root, zip, overwrite, ct) =>
        {
            var report = new NFStudio.App.Core.PortableService().Merge(zip, root, ct);
            return report.Message + (report.Conflicts.Count > 0 ? UxText.Format("UxCode_Portable_OverwrittenSuffixFormat", report.Conflicts.Count) : "") + "\n" + string.Join("\n", report.Conflicts);
        });

    private async Task RunAsync(string label, Func<string, string, bool, CancellationToken, string> work)
    {
        if (_busy) { StatusText.Text = UxText.Get("UxCode_Portable_Busy"); return; }
        var root = RootBox.Text.Trim();
        var zip = ZipBox.Text.Trim();
        var overwrite = OverwriteBox.IsChecked == true;
        if (root.Length == 0 || zip.Length == 0) { StatusText.Text = UxText.Get("UxCode_Polish_PathRequired"); return; }
        _busy = true;
        RootBox.IsEnabled = ZipBox.IsEnabled = OverwriteBox.IsEnabled = false;
        var lease = PageOps.Begin();
        StatusText.Text = UxText.Format("UxCode_Portable_RunningFormat", label);
        try
        {
            await PageOps.RunAsync(lease,
                ct => NFStudio.App.Core.BackgroundWork.Run(() => work(root, zip, overwrite, ct), ct),
                text => StatusText.Text = label + " · " + root + " · " + zip + "\n" + text);
        }
        catch (Exception ex) { if (PageOps.IsCurrent(lease)) StatusText.Text = UxText.Format("UxCode_Portable_FailedFormat", label, ex.Message); }
        finally { _busy = false; RootBox.IsEnabled = ZipBox.IsEnabled = OverwriteBox.IsEnabled = true; }
    }
}
