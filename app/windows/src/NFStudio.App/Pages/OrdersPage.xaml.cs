using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class OrdersPage : Page
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private List<ProductionOrderSummary> _rows = new();
    private readonly List<string> _goalReqIds = new();
    private readonly List<string> _goalReqDetails = new();
    private readonly List<string> _goalHistory = new();
    private JsonObject? _goalProposal;

    public OrdersPage()
    {
        InitializeComponent();
        LoadDeliveryForms();
        Refresh();
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => Refresh();

    private void OnOrderKeyDown(object sender, Microsoft.UI.Xaml.Input.KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter && OrderList.SelectedIndex >= 0)
        {
            var idx = OrderList.SelectedIndex;
            if (idx < _rows.Count)
            {
                e.Handled = true;
                Frame.Navigate(typeof(OrderDetailPage), _rows[idx].Path);
            }
        }
    }

    private void OnOrderClick(object sender, ItemClickEventArgs e)
    {
        var text = e.ClickedItem as string;
        var idx = OrderList.Items.IndexOf(text);
        if (idx >= 0 && idx < _rows.Count)
            Frame.Navigate(typeof(OrderDetailPage), _rows[idx].Path);
    }

    private void LoadDeliveryForms()
    {
        DeliveryFormBox.Items.Clear();
        var dsvc = _svc.DeliveryForms;
        if (dsvc is null) return;
        var fres = dsvc.List();
        if (fres.Result is JsonObject reg && reg["forms"] is JsonArray forms)
            foreach (var f in forms)
                if (f is JsonObject fo) DeliveryFormBox.Items.Add(S(fo["id"]));
        if (DeliveryFormBox.Items.Count > 0) DeliveryFormBox.SelectedIndex = 0;
    }

    private void OnNewOrder(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Orders;
        if (svc is null)
        {
            StatusText.Text = "核心尚未就绪：" + (_svc.Error ?? "请稍后重试");
            return;
        }
        var formId = DeliveryFormBox.SelectedItem?.ToString() ?? "";
        if (formId.Length == 0) { StatusText.Text = "新建生产单必须选择交付形态（delivery_form）；先在「交付形态」页查看已注册形态，再在此选择。"; return; }
        var res = svc.CreateDraft(NewTitleBox.Text ?? "", formId);
        if (!res.Ok)
        {
            StatusText.Text = "新建失败：" + (res.Error?.Message ?? "未知错误");
            return;
        }
        var path = res.Result?["path"]?.GetValue<string>() ?? "";
        NewTitleBox.Text = "";
        Refresh();
        if (path.Length > 0) Frame.Navigate(typeof(OrderDetailPage), path);
    }

    private void Refresh()
    {
        _rows = new List<ProductionOrderSummary>();
        OrderList.Items.Clear();
        InvalidText.Text = "";
        var svc = _svc.Orders;
        if (svc is null)
        {
            StatusText.Text = "核心尚未就绪：" + (_svc.Error ?? "请稍后重试");
            return;
        }
        var list = svc.List();
        _rows.AddRange(list.Items);
        foreach (var row in _rows)
            OrderList.Items.Add("● " + row.State + " · " + row.Title + " · " + row.Id + " · r" + row.Revision + " · 下一步 " + row.NextAction + " · " + row.UpdatedAt);
        var invalidPart = list.Invalid.Count > 0 ? "；" + list.Invalid.Count + " 个文件无效" : "";
        StatusText.Text = list.Items.Count == 0
            ? "还没有生产单。输入标题后点「新建生产单」；空草稿会先进入 draft。" + invalidPart
            : "共 " + list.Items.Count + " 张生产单" + invalidPart;
        if (list.Invalid.Count > 0)
            InvalidText.Text = "无效文件：" + string.Join(" | ", list.Invalid.Select(x => x.File + ": " + x.Message));
    }

    // ---- V6-06 从目标倒推（样张 / spec → 可编辑提案 → 确认后建 draft） ----

    private static string GStr(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private void OnFromGoalToggle(object sender, RoutedEventArgs e)
    {
        var show = FromGoalPanel.Visibility != Visibility.Visible;
        FromGoalPanel.Visibility = show ? Visibility.Visible : Visibility.Collapsed;
        FromGoalToggleButton.Content = show ? "收起「从目标倒推」(V6-06)" : "展开「从目标倒推」(V6-06)";
    }

    private void OnFromGoalAnalyze(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Orders;
        if (svc is null) { FromGoalStatusText.Text = "倒推不可用：核心尚未就绪"; return; }
        var res = svc.GoalProposal((FromGoalSamplePathBox.Text ?? "").Trim(),
                                   (FromGoalSpecPathBox.Text ?? "").Trim(),
                                   (FromGoalCandidatesPathBox.Text ?? "").Trim());
        if (!res.Ok)
        {
            FromGoalStatusText.Text = "分析被拒：" + (res.Error?.Code ?? "NF-E-005") + " · " + (res.Error?.Message ?? "未知错误") + " · 修复：" + (res.Error?.Fix ?? "");
            return;
        }
        _goalProposal = res.Result as JsonObject;
        _goalHistory.Clear();
        if (_goalProposal is null) { FromGoalStatusText.Text = "分析结果缺失"; return; }
        RenderGoalProposal("分析完成：proposal 已生成（全部 proposed，未确认 → 还不能建单）");
    }

    private void RenderGoalProposal(string headline)
    {
        var p = _goalProposal;
        if (p is null) return;
        FromGoalStatusText.Text = headline;
        FromGoalDigestText.Text = "proposal_digest: " + GStr(p["proposal_digest"]);
        var reqs = p["requirements"] as JsonArray ?? new JsonArray();
        int proposed = 0, confirmed = 0, rejected = 0, unknown = 0;
        foreach (var rr in reqs.OfType<JsonObject>())
        {
            switch (GStr(rr["status"]))
            {
                case "confirmed": confirmed++; break;
                case "rejected": rejected++; break;
                case "unknown": unknown++; break;
                default: proposed++; break;
            }
        }
        var gaps = p["gaps"] as JsonArray ?? new JsonArray();
        FromGoalSummaryText.Text = "requirements " + reqs.Count + "（confirmed " + confirmed + " / proposed " + proposed
            + " / rejected " + rejected + " / unknown " + unknown + "） · gaps " + gaps.Count
            + " · inputs_needed " + ((p["inputs_needed"] as JsonArray)?.Count ?? 0)
            + " · candidate_paths " + ((p["candidate_paths"] as JsonArray)?.Count ?? 0);
        FromGoalRequirementsList.Items.Clear();
        _goalReqIds.Clear();
        _goalReqDetails.Clear();
        foreach (var r in reqs.OfType<JsonObject>())
        {
            var id = GStr(r["id"]);
            _goalReqIds.Add(id);
            var ev = r["evidence"] as JsonArray ?? new JsonArray();
            _goalReqDetails.Add("需求 " + id + " [" + GStr(r["status"]) + " / " + GStr(r["origin"]) + " / " + GStr(r["kind"]) + "]\n"
                + GStr(r["statement"]) + "\n"
                + "path: " + GStr(r["path"]) + " · 怎么验：" + GStr(r["verification"]) + "\n"
                + "evidence: " + ev.ToJsonString());
            FromGoalRequirementsList.Items.Add(id + " · [" + GStr(r["status"]) + "/" + GStr(r["origin"]) + "] · " + GStr(r["statement"]));
        }
        FromGoalInputsList.Items.Clear();
        foreach (var i in (p["inputs_needed"] as JsonArray ?? new JsonArray()).OfType<JsonObject>())
            FromGoalInputsList.Items.Add((i["required"]?.GetValue<bool>() == true ? "[必填] " : "[可选] ")
                + GStr(i["slot"]) + " · " + GStr(i["hint"]) + " · digest="
                + (i["digest"] is null ? "null" : GStr(i["digest"])) + " · 为什么：" + GStr(i["why"]));
        FromGoalPathsList.Items.Clear();
        foreach (var c in (p["candidate_paths"] as JsonArray ?? new JsonArray()).OfType<JsonObject>())
        {
            var sel = c["selected"]?.GetValue<bool>() == true;
            FromGoalPathsList.Items.Add((sel ? "● " : "") + GStr(c["kind"]) + ":" + GStr(c["id"])
                + (c["version"] is null ? "" : "@" + GStr(c["version"]))
                + " fit=" + GStr(c["fit"]) + " · " + GStr(c["why"])
                + " · 缺：" + (c["missing"] as JsonArray ?? new JsonArray()).ToJsonString());
        }
        FromGoalRequirementDetailText.Text = "";
        FromGoalEditStatementBox.Text = "";
        UpdateGoalBuildGate();
    }

    private void UpdateGoalBuildGate()
    {
        var p = _goalProposal;
        if (p is null) { FromGoalBuildButton.IsEnabled = false; return; }
        var reqs = p["requirements"] as JsonArray ?? new JsonArray();
        int remaining = 0, confirmed = 0;
        foreach (var r in reqs.OfType<JsonObject>())
        {
            var st = GStr(r["status"]);
            if (st == "confirmed") confirmed++;
            if (st != "confirmed" && st != "rejected") remaining++;
        }
        string blocker = "";
        foreach (var g in (p["gaps"] as JsonArray ?? new JsonArray()).OfType<JsonObject>())
        {
            var k = GStr(g["kind"]);
            if (k == "conflict" || k == "ambiguous" || k == "malformed" || k == "unknown")
            {
                blocker = GStr(g["id"]) + " [" + k + "] " + GStr(g["message"]);
                break;
            }
        }
        var can = remaining == 0 && confirmed > 0 && blocker.Length == 0;
        FromGoalBuildButton.IsEnabled = can;
        if (can)
            FromGoalBuildHintText.Text = "可以建单：会生成 nf-production-order/1 draft（不 release、不 run）。";
        else if (blocker.Length > 0)
            FromGoalBuildHintText.Text = "还不能建单：有未解决的 gap —— " + blocker;
        else if (remaining > 0)
            FromGoalBuildHintText.Text = "还不能建单：" + remaining + " 条 requirement 还是 proposed/unknown —— 先逐条确认/拒绝，或点「确认全部」。";
        else
            FromGoalBuildHintText.Text = "还不能建单：没有 confirmed 的 requirement。";
        FromGoalUndoButton.IsEnabled = _goalHistory.Count > 0;
    }

    private void OnFromGoalReqSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = FromGoalRequirementsList.SelectedIndex;
        if (i < 0 || i >= _goalReqDetails.Count) return;
        FromGoalRequirementDetailText.Text = _goalReqDetails[i];
        var p = _goalProposal;
        if (p is not null && i < (p["requirements"] as JsonArray)?.Count)
            FromGoalEditStatementBox.Text = GStr(((JsonObject)((JsonArray)p["requirements"]!)[i]!)["statement"]);
    }

    private string? SelectedGoalReqId()
    {
        var i = FromGoalRequirementsList.SelectedIndex;
        return i >= 0 && i < _goalReqIds.Count ? _goalReqIds[i] : null;
    }

    private void ApplyGoalEdits(JsonArray edits, string label)
    {
        var p = _goalProposal;
        var svc = _svc.Orders;
        if (p is null || svc is null) return;
        var res = svc.GoalProposalEdit(p, edits);
        if (!res.Ok)
        {
            FromGoalStatusText.Text = "编辑被拒：" + (res.Error?.Code ?? "NF-GOAL-006") + " · " + (res.Error?.Message ?? "");
            return;
        }
        var next = res.Result as JsonObject;
        if (next is null) return;
        _goalHistory.Add(p.ToJsonString());
        _goalProposal = next;
        RenderGoalProposal(label);
    }

    private void OnFromGoalAccept(object sender, RoutedEventArgs e)
    {
        var id = SelectedGoalReqId();
        if (id is null) { FromGoalStatusText.Text = "先在需求列表里选一条，再点确认"; return; }
        ApplyGoalEdits(new JsonArray { new JsonObject { ["op"] = "accept", ["id"] = id } }, "已确认 " + id);
    }

    private void OnFromGoalReject(object sender, RoutedEventArgs e)
    {
        var id = SelectedGoalReqId();
        if (id is null) { FromGoalStatusText.Text = "先在需求列表里选一条，再点拒绝"; return; }
        ApplyGoalEdits(new JsonArray { new JsonObject { ["op"] = "reject", ["id"] = id } }, "已拒绝 " + id);
    }

    private void OnFromGoalConfirmAll(object sender, RoutedEventArgs e)
    {
        ApplyGoalEdits(new JsonArray { new JsonObject { ["op"] = "confirm_all" } }, "已确认全部有证据的 requirement");
    }

    private void OnFromGoalSaveStatement(object sender, RoutedEventArgs e)
    {
        var id = SelectedGoalReqId();
        var text = (FromGoalEditStatementBox.Text ?? "").Trim();
        if (id is null) { FromGoalStatusText.Text = "先在需求列表里选一条"; return; }
        if (text.Length == 0) { FromGoalStatusText.Text = "statement 不能为空"; return; }
        ApplyGoalEdits(new JsonArray { new JsonObject { ["op"] = "set_requirement", ["id"] = id, ["statement"] = text } }, "已改写 " + id + " 的 statement");
    }

    private void OnFromGoalUndo(object sender, RoutedEventArgs e)
    {
        if (_goalHistory.Count == 0) return;
        var prev = _goalHistory[^1];
        _goalHistory.RemoveAt(_goalHistory.Count - 1);
        _goalProposal = JsonNode.Parse(prev) as JsonObject;
        if (_goalProposal is not null) RenderGoalProposal("已撤销上一步（proposal_digest 回到上一版）");
    }

    private void OnFromGoalSelectPath(object sender, RoutedEventArgs e)
    {
        var i = FromGoalPathsList.SelectedIndex;
        if (i < 0) { FromGoalStatusText.Text = "先在候选路径列表里选一条"; return; }
        ApplyGoalEdits(new JsonArray { new JsonObject { ["op"] = "select_path", ["index"] = i } }, "已选中候选路径 #" + i);
    }

    private void OnFromGoalBuild(object sender, RoutedEventArgs e)
    {
        var p = _goalProposal;
        var svc = _svc.Orders;
        if (p is null || svc is null) return;
        var res = svc.GoalProposalCreate(p);
        if (!res.Ok)
        {
            FromGoalResultText.Text = "建单被拒：" + (res.Error?.Code ?? "NF-GOAL-007") + " · " + (res.Error?.Message ?? "");
            return;
        }
        var path = res.Result?["path"]?.GetValue<string>() ?? "";
        var dig = GStr(res.Result?["proposal_digest"]);
        FromGoalResultText.Text = "已建 draft 生产单（state=draft，未 release / 未 run）· proposal_digest=" + dig + " · path=" + path;
        if (path.Length > 0) Frame.Navigate(typeof(OrderDetailPage), path);
    }

    // ---- V6-07 对象地址：粘贴 nf:// 地址 → 解析 → 打开对应对象 ----
    private void OnAddressOpen(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Orders;
        if (svc is null) { AddressOpenStatusText.Text = "地址解析不可用：核心尚未就绪"; return; }
        var raw = (AddressBox.Text ?? "").Trim();
        if (raw.Length == 0) { AddressOpenStatusText.Text = "先在地址框里粘贴 nf:// 地址"; return; }
        var res = svc.AddressResolve(raw);
        if (!res.Ok)
        {
            AddressOpenStatusText.Text = "解析被拒：" + (res.Error?.Code ?? "NF-ADDR-008") + " · " + (res.Error?.Message ?? "") + " · 修复：" + (res.Error?.Fix ?? "");
            return;
        }
        var state = GStr(res.Result?["state"]);
        var code = GStr(res.Result?["code"]);
        var msg = GStr(res.Result?["message"]);
        var fix = GStr(res.Result?["fix"]);
        var succ = GStr(res.Result?["successor"]);
        var kind = GStr(res.Result?["object"]?["kind"]);
        var oid = GStr(res.Result?["object"]?["id"]);
        if (state == "resolved" && kind == "order" && oid.Length > 0)
        {
            var path = Path.Combine(svc.Root, oid + ".json");
            AddressOpenStatusText.Text = "resolved " + GStr(res.Result?["address"]) + " → 打开 " + oid;
            Frame.Navigate(typeof(OrderDetailPage), path);
            return;
        }
        AddressOpenStatusText.Text = state + " " + code + " · " + msg + " · 修复：" + fix + (succ.Length > 0 ? " · successor: " + succ : "");
    }
}