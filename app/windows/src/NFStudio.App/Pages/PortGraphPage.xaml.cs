using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class PortGraphPage : CancellablePage
{
    private readonly PortGraphPageViewModel? _vm;

    public PortGraphPage()
    {
        InitializeComponent();
        TitleText.Text = "Port Graph";
        RefreshButton.Content = "刷新账本状态";
        var service = ServiceGraph.Current.PortGraph;
        _vm = service is null ? null : new PortGraphPageViewModel(service);
        Refresh();
    }

    private void OnRefreshClick(object sender, RoutedEventArgs e) => Refresh();

    private void Refresh()
    {
        if (_vm is null) { StatusText.Text = "PortGraphService 不可用"; return; }
        var verify = _vm.LedgerVerify();
        var listed = _vm.LedgerList("accepted", routeEligible: true);
        var lines = new List<string>();
        if (verify.Value is { } v)
            lines.Add("账本完整性: ok=" + (v.Ok ? "true" : "false") + " total=" + v.Total
                + " issues=" + v.IssueCodes.Count + " digest=" + (v.RecordsDigest ?? "-"));
        else if (!verify.Response.Ok)
            lines.Add("账本校验失败: " + (verify.Response.Error?.Message ?? "unknown"));
        if (listed.Value is { } l)
            lines.Add("可路由 accepted 资产: " + l.Count);
        else if (!listed.Response.Ok)
            lines.Add("资产列表失败: " + (listed.Response.Error?.Message ?? "unknown"));
        StatusText.Text = string.Join("\n", lines);
    }
}
