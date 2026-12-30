using System.Text.Json.Nodes;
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
        PlanButton.Content = "查看订单路由";
        OrderIdBox.PlaceholderText = "订单 id（po_...）";
        var service = ServiceGraph.Current.PortGraph;
        _vm = service is null ? null : new PortGraphPageViewModel(service);
        Refresh();
    }

    private void OnRefreshClick(object sender, RoutedEventArgs e) => Refresh();

    private void OnPlanClick(object sender, RoutedEventArgs e)
    {
        if (_vm is null) { PlanText.Text = "PortGraphService 不可用"; return; }
        var id = (OrderIdBox.Text ?? "").Trim();
        if (id.Length == 0 || id.Contains("/") || id.Contains("\\") || id.Contains("..")) { PlanText.Text = "请输入合法订单 id"; return; }
        var path = System.IO.Path.Combine(_vm.Root, "orders", id + ".json");
        if (!System.IO.File.Exists(path)) { PlanText.Text = "找不到订单文件: " + path; return; }
        try
        {
            var order = JsonNode.Parse(System.IO.File.ReadAllText(path)) as JsonObject;
            if (order is null) { PlanText.Text = "订单文件不是 JSON 对象"; return; }
            var result = _vm.OrderPlan(new JsonObject { ["order"] = order, ["root"] = _vm.Root });
            if (result.Value is { } plan)
                PlanText.Text = "订单路由: routable=" + (plan.Routable ? "true" : "false") + " legacy=" + (plan.Legacy ? "true" : "false")
                    + " plans=" + plan.Plans + " digest=" + (plan.PlanDigest ?? "-");
            else
                PlanText.Text = "订单路由失败: " + (result.Response.Error?.Message ?? "unknown");
        }
        catch (Exception ex) { PlanText.Text = "订单解析失败: " + ex.Message; }
    }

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
