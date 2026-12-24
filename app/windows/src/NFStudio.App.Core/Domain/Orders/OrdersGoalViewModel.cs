using NFStudio.App.Core;
using JArray = System.Text.Json.Nodes.JsonArray;
using JNode = System.Text.Json.Nodes.JsonNode;
using JObject = System.Text.Json.Nodes.JsonObject;

namespace NFStudio.App.Core.Domain.Orders;

/// <summary>V6-06 从目标倒推面板的 VM：提案分析/编辑/撤销/建单状态搬离页面，页面只做控件映射。</summary>
public sealed class OrdersGoalPanelViewModel
{
    private readonly ProductionOrderService? _orders;
    private readonly List<string> _reqIds = new();
    private readonly List<string> _reqDetails = new();
    private readonly List<string> _history = new();
    private JObject? _proposal;

    public OrdersGoalPanelViewModel(ProductionOrderService? orders) => _orders = orders;

    public ProductionOrderService? Orders => _orders;
    public string StatusText { get; private set; } = "";
    public string DigestText { get; private set; } = "";
    public string SummaryText { get; private set; } = "";
    public IReadOnlyList<string> RequirementItems { get; private set; } = Array.Empty<string>();
    public string RequirementDetailText { get; private set; } = "";
    public string StatementEditText { get; private set; } = "";
    public IReadOnlyList<string> InputItems { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> PathItems { get; private set; } = Array.Empty<string>();
    public string BuildHintText { get; private set; } = "";
    public bool CanBuild { get; private set; }
    public bool CanUndo { get; private set; }
    public string ResultText { get; private set; } = "";

    public void Analyze(string? samplePath, string? specPath, string? candidatesPath)
    {
        if (_orders is null) { StatusText = "倒推不可用：核心尚未就绪"; return; }
        var res = _orders.GoalProposal((samplePath ?? "").Trim(), (specPath ?? "").Trim(), (candidatesPath ?? "").Trim());
        if (!res.Ok)
        {
            StatusText = "分析被拒：" + (res.Error?.Code ?? "NF-E-005") + " · " + (res.Error?.Message ?? "未知错误") + " · 修复：" + (res.Error?.Fix ?? "");
            return;
        }
        _proposal = res.Result as JObject;
        _history.Clear();
        if (_proposal is null) { StatusText = "分析结果缺失"; return; }
        RenderProposal("分析完成：proposal 已生成（全部 proposed，未确认 → 还不能建单）");
    }

    private void RenderProposal(string headline)
    {
        var proposal = _proposal;
        if (proposal is null) return;
        StatusText = headline;
        DigestText = "proposal_digest: " + Text(proposal["proposal_digest"]);
        var reqs = AsArray(proposal["requirements"]);
        int proposed = 0, confirmed = 0, rejected = 0, unknown = 0;
        var reqItems = new List<string>();
        _reqIds.Clear();
        _reqDetails.Clear();
        foreach (var req in reqs.OfType<JObject>())
        {
            var status = Text(req["status"]);
            switch (status)
            {
                case "confirmed": confirmed++; break;
                case "rejected": rejected++; break;
                case "unknown": unknown++; break;
                default: proposed++; break;
            }
            var id = Text(req["id"]);
            _reqIds.Add(id);
            _reqDetails.Add("需求 " + id + " [" + status + " / " + Text(req["origin"]) + " / " + Text(req["kind"]) + "]\n"
                + Text(req["statement"]) + "\n"
                + "path: " + Text(req["path"]) + " · 怎么验：" + Text(req["verification"]) + "\n"
                + "evidence: " + AsArray(req["evidence"]).ToJsonString());
            reqItems.Add(id + " · [" + status + "/" + Text(req["origin"]) + "] · " + Text(req["statement"]));
        }
        RequirementItems = reqItems;
        var gaps = AsArray(proposal["gaps"]);
        SummaryText = "requirements " + reqs.Count + "（confirmed " + confirmed + " / proposed " + proposed
            + " / rejected " + rejected + " / unknown " + unknown + "） · gaps " + gaps.Count
            + " · inputs_needed " + AsArray(proposal["inputs_needed"]).Count
            + " · candidate_paths " + AsArray(proposal["candidate_paths"]).Count;
        InputItems = BuildInputs(proposal);
        PathItems = BuildPaths(proposal);
        RequirementDetailText = "";
        StatementEditText = "";
        UpdateBuildGate();
    }

    private static IReadOnlyList<string> BuildInputs(JObject proposal)
    {
        var items = new List<string>();
        foreach (var input in AsArray(proposal["inputs_needed"]).OfType<JObject>())
            items.Add((Bool(input["required"]) ? "[必填] " : "[可选] ") + Text(input["slot"]) + " · " + Text(input["hint"]) + " · digest="
                + (input["digest"] is null ? "null" : Text(input["digest"])) + " · 为什么：" + Text(input["why"]));
        return items;
    }

    private static IReadOnlyList<string> BuildPaths(JObject proposal)
    {
        var items = new List<string>();
        foreach (var candidate in AsArray(proposal["candidate_paths"]).OfType<JObject>())
        {
            var selected = Bool(candidate["selected"]);
            items.Add((selected ? "● " : "") + Text(candidate["kind"]) + ":" + Text(candidate["id"])
                + (candidate["version"] is null ? "" : "@" + Text(candidate["version"]))
                + " fit=" + Text(candidate["fit"]) + " · " + Text(candidate["why"])
                + " · 缺：" + AsArray(candidate["missing"]).ToJsonString());
        }
        return items;
    }

    private void UpdateBuildGate()
    {
        var proposal = _proposal;
        if (proposal is null) { CanBuild = false; CanUndo = _history.Count > 0; return; }
        var reqs = AsArray(proposal["requirements"]);
        int remaining = 0, confirmed = 0;
        foreach (var req in reqs.OfType<JObject>())
        {
            var status = Text(req["status"]);
            if (status == "confirmed") confirmed++;
            if (status != "confirmed" && status != "rejected") remaining++;
        }
        var blocker = "";
        foreach (var gap in AsArray(proposal["gaps"]).OfType<JObject>())
        {
            var kind = Text(gap["kind"]);
            if (kind is "conflict" or "ambiguous" or "malformed" or "unknown")
            {
                blocker = Text(gap["id"]) + " [" + kind + "] " + Text(gap["message"]);
                break;
            }
        }
        var can = remaining == 0 && confirmed > 0 && blocker.Length == 0;
        CanBuild = can;
        if (can) BuildHintText = "可以建单：会生成 nf-production-order/1 draft（不 release、不 run）。";
        else if (blocker.Length > 0) BuildHintText = "还不能建单：有未解决的 gap —— " + blocker;
        else if (remaining > 0) BuildHintText = "还不能建单：" + remaining + " 条 requirement 还是 proposed/unknown —— 先逐条确认/拒绝，或点「确认全部」。";
        else BuildHintText = "还不能建单：没有 confirmed 的 requirement。";
        CanUndo = _history.Count > 0;
    }

    public void SelectRequirement(int index)
    {
        if (index < 0 || index >= _reqDetails.Count) return;
        RequirementDetailText = _reqDetails[index];
        var reqs = _proposal is null ? null : AsArray(_proposal["requirements"]);
        if (reqs is not null && index < reqs.Count && reqs[index] is JObject req)
            StatementEditText = Text(req["statement"]);
    }

    public void Accept(int index)
    {
        var id = ReqIdAt(index);
        if (id is null) { StatusText = "先在需求列表里选一条，再点确认"; return; }
        ApplyEdits(new JArray { new JObject { ["op"] = "accept", ["id"] = id } }, "已确认 " + id);
    }

    public void Reject(int index)
    {
        var id = ReqIdAt(index);
        if (id is null) { StatusText = "先在需求列表里选一条，再点拒绝"; return; }
        ApplyEdits(new JArray { new JObject { ["op"] = "reject", ["id"] = id } }, "已拒绝 " + id);
    }

    public void ConfirmAll() =>
        ApplyEdits(new JArray { new JObject { ["op"] = "confirm_all" } }, "已确认全部有证据的 requirement");

    public void SaveStatement(int index, string? text)
    {
        var id = ReqIdAt(index);
        var statement = (text ?? "").Trim();
        if (id is null) { StatusText = "先在需求列表里选一条"; return; }
        if (statement.Length == 0) { StatusText = "statement 不能为空"; return; }
        ApplyEdits(new JArray { new JObject { ["op"] = "set_requirement", ["id"] = id, ["statement"] = statement } },
            "已改写 " + id + " 的 statement");
    }

    public void SelectPath(int index)
    {
        if (index < 0) { StatusText = "先在候选路径列表里选一条"; return; }
        ApplyEdits(new JArray { new JObject { ["op"] = "select_path", ["index"] = index } }, "已选中候选路径 #" + index);
    }

    public void Undo()
    {
        if (_history.Count == 0) return;
        var previous = _history[^1];
        _history.RemoveAt(_history.Count - 1);
        _proposal = JNode.Parse(previous) as JObject;
        if (_proposal is not null) RenderProposal("已撤销上一步（proposal_digest 回到上一版）");
    }

    /// <summary>确认建单（仅 draft）；成功返回新单路径，失败写 ResultText 并返回 null。</summary>
    public string? Build()
    {
        var proposal = _proposal;
        if (proposal is null || _orders is null) return null;
        var res = _orders.GoalProposalCreate(proposal);
        if (!res.Ok)
        {
            ResultText = "建单被拒：" + (res.Error?.Code ?? "NF-GOAL-007") + " · " + (res.Error?.Message ?? "");
            return null;
        }
        var path = (string?)res.Result?["path"] ?? "";
        var digest = Text(res.Result?["proposal_digest"]);
        ResultText = "已建 draft 生产单（state=draft，未 release / 未 run）· proposal_digest=" + digest + " · path=" + path;
        return path.Length > 0 ? path : null;
    }

    private string? ReqIdAt(int index) => index >= 0 && index < _reqIds.Count ? _reqIds[index] : null;

    private void ApplyEdits(JArray edits, string label)
    {
        var proposal = _proposal;
        if (proposal is null || _orders is null) return;
        var res = _orders.GoalProposalEdit(proposal, edits);
        if (!res.Ok)
        {
            StatusText = "编辑被拒：" + (res.Error?.Code ?? "NF-GOAL-006") + " · " + (res.Error?.Message ?? "");
            return;
        }
        var next = res.Result as JObject;
        if (next is null) return;
        _history.Add(proposal.ToJsonString());
        _proposal = next;
        RenderProposal(label);
    }

    private static string Text(JNode? node)
    {
        if (node is null) return "";
        try { return (string?)node ?? ""; }
        catch (Exception) { return node.ToJsonString(); }
    }

    private static bool Bool(JNode? node)
    {
        if (node is null) return false;
        try { return (bool)node; }
        catch (Exception) { return false; }
    }

    private static JArray AsArray(JNode? node) => node as JArray ?? new JArray();
}

/// <summary>V6-07 nf:// 地址解析的 VM：只读解析并返回要打开的生产单路径。</summary>
public sealed class OrdersAddressViewModel
{
    private readonly ProductionOrderService? _orders;

    public OrdersAddressViewModel(ProductionOrderService? orders) => _orders = orders;

    public ProductionOrderService? Orders => _orders;
    public string StatusText { get; private set; } = "";

    public string? Resolve(string? raw)
    {
        if (_orders is null) { StatusText = "地址解析不可用：核心尚未就绪"; return null; }
        var text = (raw ?? "").Trim();
        if (text.Length == 0) { StatusText = "先在地址框里粘贴 nf:// 地址"; return null; }
        var res = _orders.AddressResolve(text);
        if (!res.Ok)
        {
            StatusText = "解析被拒：" + (res.Error?.Code ?? "NF-ADDR-008") + " · " + (res.Error?.Message ?? "") + " · 修复：" + (res.Error?.Fix ?? "");
            return null;
        }
        var state = Text(res.Result?["state"]);
        var code = Text(res.Result?["code"]);
        var msg = Text(res.Result?["message"]);
        var fix = Text(res.Result?["fix"]);
        var successor = Text(res.Result?["successor"]);
        var kind = Text(res.Result?["object"]?["kind"]);
        var orderId = Text(res.Result?["object"]?["id"]);
        if (state == "resolved" && kind == "order" && orderId.Length > 0)
        {
            var path = Path.Combine(_orders.Root, orderId + ".json");
            StatusText = "resolved " + Text(res.Result?["address"]) + " → 打开 " + orderId;
            return path;
        }
        StatusText = state + " " + code + " · " + msg + " · 修复：" + fix + (successor.Length > 0 ? " · successor: " + successor : "");
        return null;
    }

    private static string Text(JNode? node)
    {
        if (node is null) return "";
        try { return (string?)node ?? ""; }
        catch (Exception) { return node.ToJsonString(); }
    }
}

/// <summary>列表页交付形态下拉的 typed 读取（把表单 JSON 提取留在 Core）。</summary>
public static class OrdersPageQueries
{
    public static IReadOnlyList<string> DeliveryFormIds(DeliveryFormService? forms)
    {
        var ids = new List<string>();
        if (forms is null) return ids;
        var res = forms.List();
        if (res.Result is JObject registry && registry["forms"] is JArray list)
        {
            foreach (var form in list)
                if (form is JObject item) ids.Add(Text(item["id"]));
        }
        return ids;
    }

    private static string Text(JNode? node)
    {
        if (node is null) return "";
        try { return (string?)node ?? ""; }
        catch (Exception) { return node.ToJsonString(); }
    }
}
