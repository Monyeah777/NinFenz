using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class PortGraphPage : CancellablePage
{
    private readonly ServiceGraph _svc = ServiceGraph.Current;
    private readonly PortGraphService? _service;
    private readonly PortGraphPageViewModel? _vm;
    private readonly List<string> _candidateIds = new();
    private readonly List<string> _assetIds = new();

    public PortGraphPage()
    {
        InitializeComponent();
        RefreshButton.Content = "刷新账本状态";
        PlanButton.Content = "查看订单路由";
        OrderIdBox.PlaceholderText = "订单 id（po_...）";
        _service = _svc.PortGraph;
        _vm = _service is null ? null : new PortGraphPageViewModel(_service);
        CandidatesHeader.Text = "候选资产";
        ReviewerBox.PlaceholderText = "审核人";
        ConfirmCheck.Content = "我确认本次写入";
        AcceptButton.Content = "接受";
        RejectButton.Content = "拒绝";
        ExecHeader.Text = "执行同一桶写计划（closure plan + requests）";
        PlanPathBox.PlaceholderText = "plan.json 路径（nf-port-closure-plan/1）";
        RequestsPathBox.PlaceholderText = "requests.json 路径（按 step id 键控）";
        ExecConfirmCheck.Content = "我确认执行这个写计划";
        ExecButton.Content = "执行写计划";
        ReadPlanButton.Content = "只读执行 closure 计划";
        StalePlanButton.Content = "检查计划失效";
        foreach (var bucket in new[] { "edit", "run", "export", "audit", "pack", "import", "evidence", "ccos", "trust" })
            BucketBox.Items.Add(bucket);
        BucketBox.SelectedIndex = 0;
        LifecycleHeader.Text = "资产生命周期（accepted / canonical）";
        AssetIdBox.PlaceholderText = "资产 id（a_...）";
        LifecycleNoteBox.PlaceholderText = "备注 / 原因";
        LifecycleButton.Content = "执行生命周期动作";
        foreach (var action in new[] { "promote", "deprecate", "mark-stale", "refresh" })
            LifecycleActionBox.Items.Add(action);
        LifecycleActionBox.SelectedIndex = 0;
        ImportHeader.Text = "导入旧资产台账（iade / reflow / desktop）";
        ImportRootBox.PlaceholderText = "旧台账根目录（iade home / reflow 导出根 / desktop assets 根）";
        ImportButton.Content = "导入为候选资产";
        foreach (var src in new[] { "iade", "reflow", "desktop" })
            ImportSourceBox.Items.Add(src);
        ImportSourceBox.SelectedIndex = 0;
        AssetListHeader.Text = "资产分区";
        foreach (var status in new[] { "accepted", "canonical", "candidate", "deprecated", "rejected" })
            AssetFilterBox.Items.Add(status);
        AssetFilterBox.SelectedIndex = 0;
        AssetFilterBox.SelectionChanged += (_, _) => RefreshAssets();
        RouteContractBox.PlaceholderText = "结果合同（如 nf.asset.text@1）";
        RouteAvailableBox.PlaceholderText = "可用合同（逗号分隔，可选）";
        RouteWriteCheck.Content = "允许写 provider";
        RouteButton.Content = "查看合同路由";
        TemplatePathBox.PlaceholderText = "模板文件路径（nf-production-template/1）";
        TemplateButton.Content = "查看模板路由";
        BatchPathBox.PlaceholderText = "批次文件路径（nf-order-batch/1）";
        OrdersDirBox.PlaceholderText = "订单 JSON 目录";
        BatchButton.Content = "查看批次路由";
        ReenterHeader.Text = "产物回槽（nf-provenance/1 → candidate）";
        ProvenancePathBox.PlaceholderText = "provenance JSON 文件路径";
        ContentLenBox.PlaceholderText = "内容字节数";
        ContractBox.PlaceholderText = "结果合同（如 nf.asset.text@1）";
        ReenterButton.Content = "回槽为候选资产";
        Refresh();
    }

    private void OnRefreshClick(object sender, RoutedEventArgs e)
    {
        if (_svc.PortGraph is null) { StatusText.Text = "PortGraphService 不可用"; return; }
        Refresh();
    }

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
        RefreshAssets();
    }

    private void RefreshAssets()
    {
        if (_vm is null) return;
        var status = (AssetFilterBox.SelectedItem as string) ?? "accepted";
        var listed = _vm.LedgerList(status);
        _assetIds.Clear();
        AssetList.Items.Clear();
        if (listed.Value is { } l)
        {
            AssetListHeader.Text = "资产（" + status + "）: " + l.Count;
            foreach (var record in l.Records)
            {
                _assetIds.Add(record.Id);
                AssetList.Items.Add(record.Id + " · " + record.Status + " · " + record.Digest[..Math.Min(12, record.Digest.Length)]);
            }
        }
        else AssetListHeader.Text = "资产（" + status + "）查询失败: " + (listed.Response.Error?.Message ?? "unknown");
    }

    private void OnAssetSelected(object sender, SelectionChangedEventArgs e)
    {
        var index = AssetList.SelectedIndex;
        if (index >= 0 && index < _assetIds.Count)
            AssetIdBox.Text = _assetIds[index];
    }

    private void OnRouteClick(object sender, RoutedEventArgs e)
    {
        if (_vm is null) { RouteText.Text = "PortGraphService 不可用"; return; }
        var contract = (RouteContractBox.Text ?? "").Trim();
        if (contract.Length == 0) { RouteText.Text = "请填写结果合同"; return; }
        var requirement = new JsonObject { ["contract"] = contract };
        var availableRaw = (RouteAvailableBox.Text ?? "").Trim();
        if (availableRaw.Length > 0)
        {
            var available = new JsonArray();
            foreach (var item in availableRaw.Split(','))
            {
                var trimmed = item.Trim();
                if (trimmed.Length > 0) available.Add(trimmed);
            }
            if (available.Count > 0) requirement["available"] = available;
        }
        if (RouteWriteCheck.IsChecked == true) requirement["allow_write"] = true;
        var result = _vm.Route(new JsonObject { ["requirements"] = new JsonArray { requirement }, ["root"] = _vm.Root });
        if (result.Value is { } route)
        {
            var rootObj = result.Response.Result as JsonObject;
            var reqs = rootObj?["requirements"] as JsonArray;
            var chosen = ((reqs?[0] as JsonObject)?["chosen"] as JsonObject)?["provider_id"]?.ToString() ?? "-";
            RouteText.Text = "合同路由: routable=" + (route.Routable ? "true" : "false")
                + " requirements=" + route.Requirements + " chosen=" + chosen
                + " digest=" + (route.PlanDigest ?? "-");
        }
        else RouteText.Text = "合同路由失败: " + (result.Response.Error?.Message ?? "unknown");
    }

    private void OnTemplateClick(object sender, RoutedEventArgs e)
    {
        if (_vm is null) { TemplateText.Text = "PortGraphService 不可用"; return; }
        var path = (TemplatePathBox.Text ?? "").Trim();
        if (path.Length == 0) { TemplateText.Text = "请填写模板文件路径"; return; }
        if (!System.IO.File.Exists(path)) { TemplateText.Text = "找不到模板文件"; return; }
        try
        {
            var template = JsonNode.Parse(System.IO.File.ReadAllText(path)) as JsonObject;
            if (template is null) { TemplateText.Text = "模板文件不是 JSON 对象"; return; }
            var result = _vm.TemplatePlan(new JsonObject { ["template"] = template, ["root"] = _vm.Root });
            if (result.Value is { } plan)
                TemplateText.Text = "模板路由: routable=" + (plan.Routable ? "true" : "false") + " legacy=" + (plan.Legacy ? "true" : "false")
                    + " plans=" + plan.Plans + " digest=" + (plan.PlanDigest ?? "-");
            else
                TemplateText.Text = "模板路由失败: " + (result.Response.Error?.Message ?? "unknown");
        }
        catch (Exception ex) { TemplateText.Text = "模板解析失败: " + ex.Message; }
    }

    private void OnReenterClick(object sender, RoutedEventArgs e)
    {
        if (_svc.PortGraph is null) { ReenterText.Text = "PortGraphService 不可用"; return; }
        if (ConfirmCheck.IsChecked != true) { ReenterText.Text = "回槽写入需要勾选确认"; return; }
        var path = (ProvenancePathBox.Text ?? "").Trim();
        var contract = (ContractBox.Text ?? "").Trim();
        if (path.Length == 0 || contract.Length == 0) { ReenterText.Text = "请填写 provenance 文件与结果合同"; return; }
        if (!System.IO.File.Exists(path)) { ReenterText.Text = "找不到 provenance 文件"; return; }
        if (!long.TryParse((ContentLenBox.Text ?? "").Trim(), out var contentLen) || contentLen < 0)
        {
            ReenterText.Text = "内容字节数必须是非负整数";
            return;
        }
        try
        {
            var provenance = JsonNode.Parse(System.IO.File.ReadAllText(path)) as JsonObject;
            if (provenance is null) { ReenterText.Text = "provenance 文件不是 JSON 对象"; return; }
            var at = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss") + "Z";
            var result = _svc.PortGraph.LedgerReenter(provenance, contentLen, contract, at, confirm: true);
            if (result.Ok && result.Result is JsonObject obj)
                ReenterText.Text = "回槽完成: id=" + (obj["id"]?.ToString() ?? "-") + " status=" + (obj["status"]?.ToString() ?? "-");
            else
                ReenterText.Text = "回槽失败: " + (result.Error?.Message ?? "unknown");
        }
        catch (Exception ex) { ReenterText.Text = "provenance 解析失败: " + ex.Message; }
        Refresh();
    }

    private void OnBatchClick(object sender, RoutedEventArgs e)
    {
        if (_vm is null) { BatchText.Text = "PortGraphService 不可用"; return; }
        var batchPath = (BatchPathBox.Text ?? "").Trim();
        var ordersDir = (OrdersDirBox.Text ?? "").Trim();
        if (batchPath.Length == 0 || ordersDir.Length == 0) { BatchText.Text = "请填写批次文件与订单目录"; return; }
        if (!System.IO.File.Exists(batchPath)) { BatchText.Text = "找不到批次文件"; return; }
        if (!System.IO.Directory.Exists(ordersDir)) { BatchText.Text = "找不到订单目录"; return; }
        try
        {
            var batch = JsonNode.Parse(System.IO.File.ReadAllText(batchPath)) as JsonObject;
            if (batch is null) { BatchText.Text = "批次文件不是 JSON 对象"; return; }
            var orders = new JsonArray();
            foreach (var file in System.IO.Directory.GetFiles(ordersDir, "*.json"))
            {
                var order = JsonNode.Parse(System.IO.File.ReadAllText(file)) as JsonObject;
                if (order is not null) orders.Add(order);
            }
            var result = _vm.OrderBatchPlan(new JsonObject { ["batch"] = batch, ["orders"] = orders, ["root"] = _vm.Root });
            if (result.Value is { } plan)
            {
                var raw = result.Response.Result as JsonObject;
                var summary = raw?["summary"] as JsonObject;
                var planned = (summary?["planned"] as JsonValue)?.GetValue<int>() ?? 0;
                var legacyOrders = (raw?["legacy_orders"] as JsonValue)?.GetValue<int>() ?? 0;
                BatchText.Text = "批次路由: routable=" + (plan.Routable ? "true" : "false") + " planned=" + planned
                    + " legacy_orders=" + legacyOrders + " orders=" + orders.Count + " digest=" + (plan.PlanDigest ?? "-");
            }
            else
                BatchText.Text = "批次路由失败: " + (result.Response.Error?.Message ?? "unknown");
        }
        catch (Exception ex) { BatchText.Text = "批次解析失败: " + ex.Message; }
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

    private void OnExecClick(object sender, RoutedEventArgs e)
    {
        if (_service is null) { ExecText.Text = "PortGraphService 不可用"; return; }
        if (ExecConfirmCheck.IsChecked != true) { ExecText.Text = "执行写计划需要勾选确认"; return; }
        var bucket = (BucketBox.SelectedItem as string) ?? "";
        var planPath = (PlanPathBox.Text ?? "").Trim();
        var requestsPath = (RequestsPathBox.Text ?? "").Trim();
        if (bucket.Length == 0) { ExecText.Text = "请选择能力桶"; return; }
        if (planPath.Length == 0 || requestsPath.Length == 0) { ExecText.Text = "请填写 plan 与 requests 文件路径"; return; }
        if (!System.IO.File.Exists(planPath) || !System.IO.File.Exists(requestsPath)) { ExecText.Text = "找不到 plan 或 requests 文件"; return; }
        try
        {
            var plan = JsonNode.Parse(System.IO.File.ReadAllText(planPath)) as JsonObject;
            var requests = JsonNode.Parse(System.IO.File.ReadAllText(requestsPath)) as JsonObject;
            if (plan is null || requests is null) { ExecText.Text = "plan/requests 必须是 JSON 对象"; return; }
            var req = new JsonObject { ["plan"] = plan, ["requests"] = requests };
            var result = bucket switch
            {
                "run" => _service.PortRun(req, confirm: true),
                "export" => _service.PortExport(req, confirm: true),
                "audit" => _service.PortAudit(req, confirm: true),
                "pack" => _service.PortPack(req, confirm: true),
                "import" => _service.PortImport(req, confirm: true),
                "evidence" => _service.PortEvidence(req, confirm: true),
                "ccos" => _service.PortCcos(req, confirm: true),
                "trust" => _service.PortTrust(req, confirm: true),
                _ => _service.PortInvoke(req, confirm: true),
            };
            if (result.Result is JsonObject ok)
                ExecText.Text = "写计划已执行: ok=" + ((ok["ok"]?.GetValue<bool>() ?? false) ? "true" : "false")
                    + " executed=" + (ok["executed"]?.GetValue<int>() ?? 0)
                    + " stopped_at=" + (ok["stopped_at"]?.ToString() ?? "-");
            else
                ExecText.Text = "写计划执行失败: " + (result.Error?.Message ?? "unknown");
        }
        catch (Exception ex) { ExecText.Text = "plan/requests 解析失败: " + ex.Message; }
    }

    private void OnReadPlanClick(object sender, RoutedEventArgs e)
    {
        if (_svc.PortGraph is null) { ReadPlanText.Text = "PortGraphService 不可用"; return; }
        var planPath = (PlanPathBox.Text ?? "").Trim();
        var requestsPath = (RequestsPathBox.Text ?? "").Trim();
        if (planPath.Length == 0 || requestsPath.Length == 0) { ReadPlanText.Text = "请填写 plan 与 requests 文件路径"; return; }
        if (!System.IO.File.Exists(planPath) || !System.IO.File.Exists(requestsPath)) { ReadPlanText.Text = "找不到 plan 或 requests 文件"; return; }
        try
        {
            var plan = JsonNode.Parse(System.IO.File.ReadAllText(planPath)) as JsonObject;
            var requests = JsonNode.Parse(System.IO.File.ReadAllText(requestsPath)) as JsonObject;
            if (plan is null || requests is null) { ReadPlanText.Text = "plan/requests 必须是 JSON 对象"; return; }
            var result = _svc.PortGraph.PlanCall(new JsonObject { ["plan"] = plan, ["requests"] = requests });
            if (result.Result is JsonObject ok)
                ReadPlanText.Text = "只读计划已执行: ok=" + ((ok["ok"]?.GetValue<bool>() ?? false) ? "true" : "false")
                    + " executed=" + (ok["executed"]?.GetValue<int>() ?? 0)
                    + " stopped_at=" + (ok["stopped_at"]?.ToString() ?? "-");
            else
                ReadPlanText.Text = "只读计划执行失败: " + (result.Error?.Message ?? "unknown");
        }
        catch (Exception ex) { ReadPlanText.Text = "plan/requests 解析失败: " + ex.Message; }
    }

    private void OnStalePlanClick(object sender, RoutedEventArgs e)
    {
        if (_svc.PortGraph is null) { StalePlanText.Text = "PortGraphService 不可用"; return; }
        var planPath = (PlanPathBox.Text ?? "").Trim();
        if (planPath.Length == 0) { StalePlanText.Text = "请填写 plan 文件路径"; return; }
        if (!System.IO.File.Exists(planPath)) { StalePlanText.Text = "找不到 plan 文件"; return; }
        try
        {
            var plan = JsonNode.Parse(System.IO.File.ReadAllText(planPath)) as JsonObject;
            if (plan is null) { StalePlanText.Text = "plan 必须是 JSON 对象"; return; }
            var result = _svc.PortGraph.PlanStale(new JsonObject { ["previous"] = plan, ["root"] = _svc.PortGraph.Root });
            if (result.Result is JsonObject ok)
                StalePlanText.Text = "计划失效检查: stale=" + ((ok["stale"]?.GetValue<bool>() ?? false) ? "true" : "false")
                    + " stale_branches=" + ((ok["stale_branches"] as JsonArray)?.Count ?? 0)
                    + " current_digest=" + (ok["current_plan_digest"]?.ToString() ?? "-");
            else
                StalePlanText.Text = "计划失效检查失败: " + (result.Error?.Message ?? "unknown");
        }
        catch (Exception ex) { StalePlanText.Text = "plan 解析失败: " + ex.Message; }
    }

    private void OnLifecycleClick(object sender, RoutedEventArgs e)
    {
        if (_svc.PortGraph is null) { LifecycleText.Text = "PortGraphService 不可用"; return; }
        if (ConfirmCheck.IsChecked != true) { LifecycleText.Text = "生命周期写入需要勾选确认"; return; }
        var id = (AssetIdBox.Text ?? "").Trim();
        var reviewer = (ReviewerBox.Text ?? "").Trim();
        var note = (LifecycleNoteBox.Text ?? "").Trim();
        var action = (LifecycleActionBox.SelectedItem as string) ?? "";
        if (id.Length == 0) { LifecycleText.Text = "请填写资产 id"; return; }
        if (reviewer.Length == 0) { LifecycleText.Text = "请填写审核人"; return; }
        if (action.Length == 0) { LifecycleText.Text = "请选择生命周期动作"; return; }
        var at = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss") + "Z";
        var result = action switch
        {
            "promote" => _svc.PortGraph.LedgerPromote(id, reviewer, at, note, confirm: true),
            "deprecate" => _svc.PortGraph.LedgerDeprecate(id, reviewer, at, note, null, confirm: true),
            "mark-stale" => _svc.PortGraph.LedgerMarkStale(id, reviewer, at, note, confirm: true),
            _ => _svc.PortGraph.LedgerRefresh(id, reviewer, at, note, confirm: true),
        };
        LifecycleText.Text = result.Ok
            ? "生命周期动作完成: " + action + " " + id
            : "生命周期动作失败: " + (result.Error?.Message ?? "unknown");
        Refresh();
    }

    private void OnImportClick(object sender, RoutedEventArgs e)
    {
        if (_svc.PortGraph is null) { ImportText.Text = "PortGraphService 不可用"; return; }
        if (ConfirmCheck.IsChecked != true) { ImportText.Text = "导入旧台账需要勾选确认"; return; }
        var source = (ImportSourceBox.SelectedItem as string) ?? "";
        var rootPath = (ImportRootBox.Text ?? "").Trim();
        if (source.Length == 0) { ImportText.Text = "请选择旧台账来源"; return; }
        if (rootPath.Length == 0) { ImportText.Text = "请填写旧台账根目录"; return; }
        if (!System.IO.Directory.Exists(rootPath)) { ImportText.Text = "找不到旧台账目录: " + rootPath; return; }
        var at = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss") + "Z";
        var result = _svc.PortGraph.LedgerImport(source, rootPath, at, confirm: true);
        if (result.Result is JsonObject obj)
        {
            var imported = (obj["imported"] as JsonArray)?.Count ?? 0;
            var skipped = (obj["skipped"] as JsonArray)?.Count ?? 0;
            var invalid = (obj["invalid"] as JsonArray)?.Count ?? 0;
            ImportText.Text = "导入完成: source=" + source + " imported=" + imported
                + " skipped=" + skipped + " invalid=" + invalid;
        }
        else
            ImportText.Text = "导入失败: " + (result.Error?.Message ?? "unknown");
        Refresh();
    }
}
