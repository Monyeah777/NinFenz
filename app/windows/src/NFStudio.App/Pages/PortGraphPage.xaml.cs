using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class PortGraphPage : CancellablePage
{
    private readonly PortGraphService? _service;
    private readonly PortGraphPageViewModel? _vm;
    private readonly List<string> _candidateIds = new();

    public PortGraphPage()
    {
        InitializeComponent();
        TitleText.Text = "Port Graph";
        RefreshButton.Content = "刷新账本状态";
        PlanButton.Content = "查看订单路由";
        OrderIdBox.PlaceholderText = "订单 id（po_...）";
        _service = ServiceGraph.Current.PortGraph;
        _vm = _service is null ? null : new PortGraphPageViewModel(_service);
        CandidatesHeader.Text = "候选资产";
        ReviewerBox.PlaceholderText = "审核人";
        ConfirmCheck.Content = "我确认本次写入";
        AcceptButton.Content = "接受";
        RejectButton.Content = "拒绝";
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
        RefreshCandidates();
    }

    private void RefreshCandidates()
    {
        if (_vm is null) return;
        var listed = _vm.LedgerList("candidate");
        _candidateIds.Clear();
        CandidateList.Items.Clear();
        if (listed.Value is { } l)
        {
            CandidatesHeader.Text = "候选资产（candidate）: " + l.Count;
            foreach (var record in l.Records)
            {
                _candidateIds.Add(record.Id);
                CandidateList.Items.Add(record.Id + " · " + record.Status + " · " + record.Digest[..Math.Min(12, record.Digest.Length)]);
            }
        }
        else CandidatesHeader.Text = "候选资产列表失败: " + (listed.Response.Error?.Message ?? "unknown");
    }

    private void OnAcceptClick(object sender, RoutedEventArgs e) => ReviewSelected("accept");

    private void OnRejectClick(object sender, RoutedEventArgs e) => ReviewSelected("reject");

    private void ReviewSelected(string decision)
    {
        if (_service is null) { ReviewText.Text = "PortGraphService 不可用"; return; }
        var index = CandidateList.SelectedIndex;
        if (index < 0 || index >= _candidateIds.Count) { ReviewText.Text = "请先选择候选资产"; return; }
        if (ConfirmCheck.IsChecked != true) { ReviewText.Text = "写入需要勾选确认"; return; }
        var reviewer = (ReviewerBox.Text ?? "").Trim();
        if (reviewer.Length == 0) { ReviewText.Text = "请填写审核人"; return; }
        var at = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss") + "Z";
        var result = _service.LedgerReview(_candidateIds[index], decision, reviewer, at, "studio review", confirm: true);
        ReviewText.Text = result.Ok
            ? "审核完成: " + decision + " " + _candidateIds[index]
            : "审核失败: " + (result.Error?.Message ?? "unknown");
        Refresh();
    }
}
