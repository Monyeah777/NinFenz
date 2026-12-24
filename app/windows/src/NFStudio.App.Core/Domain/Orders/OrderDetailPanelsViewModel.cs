using NFStudio.App.Core;
using JNode = System.Text.Json.Nodes.JsonNode;
using JObject = System.Text.Json.Nodes.JsonObject;
using JValue = System.Text.Json.Nodes.JsonValue;

namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-03：详情页辅助面板（干跑/预检/解释/参数/复现包/运行锁）的 VM 门面；页面只做控件绑定，JSON 访问与文案在 Core。</summary>
public sealed class OrderDetailPanelsViewModel
{
    private int _dryVersion = -1;
    private int _canBuildVersion = -1;
    private int _explainVersion = -1;

    public OrderDetailPanelsViewModel(ProductionOrderService? orders)
    {
        Orders = orders;
        DryRun = new OrderDryRunViewModel(orders);
        CanBuild = new OrderCanBuildViewModel(orders);
        Explain = new OrderExplainViewModel(orders);
        Param = new OrderParamPanelViewModel(orders);
        Repro = new OrderReproViewModel(orders);
        Lock = new OrderLockViewModel(orders);
    }

    public ProductionOrderService? Orders { get; }
    public OrderDryRunViewModel DryRun { get; }
    public OrderCanBuildViewModel CanBuild { get; }
    public OrderExplainViewModel Explain { get; }
    public OrderParamPanelViewModel Param { get; }
    public OrderReproViewModel Repro { get; }
    public OrderLockViewModel Lock { get; }

    /// <summary>V6-02：运行干跑；仅当结果被替换/清空（内容代次变化）时返回 true 让页面重绑其它控件。</summary>
    public bool RunDryRun(string orderPath, string planPathInput)
    {
        DryRun.Run(orderPath, planPathInput);
        return ContentChanged(ref _dryVersion, DryRun.ContentVersion);
    }

    /// <summary>V6-05：运行可满足性预检（只读）；内容代次变化时才需要重绑其它控件。</summary>
    public bool RunCanBuild(string orderPath, string planPathInput, string inventoryPathInput)
    {
        CanBuild.Run(orderPath, planPathInput, inventoryPathInput);
        return ContentChanged(ref _canBuildVersion, CanBuild.ContentVersion);
    }

    /// <summary>V6-03：载入装配解释片段；内容代次变化时才需要重绑其它控件。</summary>
    public bool LoadExplain(string orderPath)
    {
        Explain.Load(orderPath);
        return ContentChanged(ref _explainVersion, Explain.ContentVersion);
    }

    public OrderCardApply ShowExplainCard(string orderPath, int index) => Explain.ShowCard(orderPath, index);

    private static bool ContentChanged(ref int seen, int current)
    {
        if (seen == current) return false;
        seen = current;
        return true;
    }

    // ---- V6-05 阻断定位：pointer 文案/索引判定（与旧页面一致；页面只应用返回结果） ----
    private static int PtrIndex(string p, int start)
    {
        if (start < 0 || start >= p.Length) return -1;
        var end = p.IndexOf(']', start);
        if (end <= start) return -1;
        return int.TryParse(p.Substring(start, end - start), out var x) ? x : -1;
    }

    private static string JumpLabel(string p)
    {
        if (p.StartsWith("$.plan.slots[")) return "槽位 plan.slots[" + PtrIndex(p, "$.plan.slots[".Length) + "]";
        if (p.StartsWith("$.plan.steps[")) return "步骤 plan.steps[" + PtrIndex(p, "$.plan.steps[".Length) + "]";
        if (p.StartsWith("$.plan.assets[")) return "资产 plan.assets[" + PtrIndex(p, "$.plan.assets[".Length) + "]";
        if (p.StartsWith("$.plan.modules[")) return "模块 plan.modules[" + PtrIndex(p, "$.plan.modules[".Length) + "]";
        if (p.StartsWith("$.order.gates[")) return "门 order.gates[" + PtrIndex(p, "$.order.gates[".Length) + "]";
        if (p.StartsWith("$.order.inputs[")) return "输入 order.inputs[" + PtrIndex(p, "$.order.inputs[".Length) + "]";
        return "相关字段 " + p;
    }

    /// <summary>V6-05：按选中 blocker 生成详情/定位文案；jump=true 时给出要选中的干跑槽位。</summary>
    public OrderBlockerJump JumpToBlocker(int index, bool jump)
    {
        var vm = CanBuild;
        var detail = vm.BlockerDetailAt(index);
        var p = vm.BlockerPathAt(index);
        if (p is null) return new OrderBlockerJump(false, -1, detail, "");
        if (!jump) return new OrderBlockerJump(false, -1, detail, "跳到：" + JumpLabel(p) + "（Enter 定位）");
        // 跳到相关槽：干跑列表已有结果时直接选中对应项；资产/模块/门按 pointer 文案定位。
        var idx = -1;
        if (p.StartsWith("$.plan.slots[")) idx = PtrIndex(p, "$.plan.slots[".Length);
        if (p.StartsWith("$.plan.slots[") && idx >= 0 && idx < DryRun.Slots.Count)
            return new OrderBlockerJump(true, idx, detail, "跳到：槽位 plan.slots[" + idx + "] · 已在干跑槽列表定位（" + DryRun.Slots[idx] + "）");
        if (p.StartsWith("$.plan.steps[") && idx >= 0 && idx < DryRun.Steps.Count)
            return new OrderBlockerJump(false, -1, detail, "跳到：步骤 plan.steps[" + idx + "] · 已在干跑步骤列表定位");
        return new OrderBlockerJump(false, -1, detail, "跳到：" + JumpLabel(p) + "（按 path 定位；干跑列表未加载时先点「干跑」）");
    }
}

/// <summary>A-03：V6-02 干跑面板 VM（只读预演；状态在 VM，页面绑定字符串/列表）。</summary>
public sealed class OrderDryRunViewModel
{
    private readonly ProductionOrderService? _orders;

    public OrderDryRunViewModel(ProductionOrderService? orders) => _orders = orders;

    /// <summary>内容代次：仅当结果被替换/清空时递增（早退只改 StatusText，不重绑其它控件）。</summary>
    public int ContentVersion { get; private set; }
    public string StatusText { get; private set; } = "";
    public string DigestText { get; private set; } = "";
    public string SummaryText { get; private set; } = "";
    public string SlotDetailText { get; private set; } = "";
    public IReadOnlyList<string> Slots { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> SlotDetails { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> Steps { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> Issues { get; private set; } = Array.Empty<string>();

    public string SlotDetailAt(int index) => index >= 0 && index < SlotDetails.Count ? SlotDetails[index] : "";

    public void Clear()
    {
        StatusText = "";
        DigestText = "";
        SummaryText = "";
        SlotDetailText = "";
        Slots = Array.Empty<string>();
        SlotDetails = Array.Empty<string>();
        Steps = Array.Empty<string>();
        Issues = Array.Empty<string>();
        ContentVersion++;
    }

    public void Run(string orderPath, string planPathInput)
    {
        if (_orders is null) { StatusText = "干跑不可用：核心尚未就绪"; return; }
        if (string.IsNullOrWhiteSpace(orderPath)) { StatusText = "干跑不可用：没有生产单路径"; return; }
        var planPath = (planPathInput ?? "").Trim();
        if (planPath.Length == 0)
        {
            StatusText = "干跑未执行：先填 nf-assembly-plan/2 JSON 路径（原页面状态未变）";
            return;
        }
        var res = _orders.DryRun(orderPath, planPath);
        if (!res.Ok)
        {
            Clear();
            StatusText = "干跑被拒：" + (res.Error?.Code ?? "NF-E-005") + " · " + (res.Error?.Message ?? "未知错误") + " · 修复：" + (res.Error?.Fix ?? "");
            return;
        }
        var view = OrderPanelParser.ReadDryRun(res.Result);
        if (view is null) { StatusText = "干跑结果缺失（result 不是对象）"; return; }
        StatusText = view.StatusText;
        DigestText = view.DigestText;
        SummaryText = view.SummaryText;
        SlotDetailText = "";
        Slots = view.SlotItems;
        SlotDetails = view.SlotDetails;
        Steps = view.StepItems;
        Issues = view.IssueItems;
        ContentVersion++;
    }
}

/// <summary>A-03：V6-05 可满足性预检面板 VM（只读）。</summary>
public sealed class OrderCanBuildViewModel
{
    private readonly ProductionOrderService? _orders;

    public OrderCanBuildViewModel(ProductionOrderService? orders) => _orders = orders;

    public int ContentVersion { get; private set; }
    public string VerdictText { get; private set; } = "";
    public string DigestText { get; private set; } = "";
    public string SummaryText { get; private set; } = "";
    public string BlockerDetailText { get; private set; } = "";
    public string JumpText { get; private set; } = "";
    public IReadOnlyList<string> RequirementItems { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> BlockerItems { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> BlockerDetails { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> BlockerPaths { get; private set; } = Array.Empty<string>();

    public string BlockerDetailAt(int index) => index >= 0 && index < BlockerDetails.Count ? BlockerDetails[index] : "";

    public string? BlockerPathAt(int index) => index >= 0 && index < BlockerPaths.Count ? BlockerPaths[index] : null;

    public void Clear()
    {
        VerdictText = "";
        DigestText = "";
        SummaryText = "";
        BlockerDetailText = "";
        JumpText = "";
        RequirementItems = Array.Empty<string>();
        BlockerItems = Array.Empty<string>();
        BlockerDetails = Array.Empty<string>();
        BlockerPaths = Array.Empty<string>();
        ContentVersion++;
    }

    public void Run(string orderPath, string planPathInput, string inventoryPathInput)
    {
        if (_orders is null) { VerdictText = "预检不可用：核心尚未就绪"; return; }
        if (string.IsNullOrWhiteSpace(orderPath)) { VerdictText = "预检不可用：没有生产单路径"; return; }
        var planPath = (planPathInput ?? "").Trim();
        if (planPath.Length == 0)
        {
            VerdictText = "预检未执行：先在上方填 nf-assembly-plan/2 JSON 路径（原页面状态未变）";
            return;
        }
        var invPath = (inventoryPathInput ?? "").Trim();
        var res = _orders.CanBuild(orderPath, planPath, invPath);
        if (!res.Ok)
        {
            Clear();
            VerdictText = "预检被拒：" + (res.Error?.Code ?? "NF-E-005") + " · " + (res.Error?.Message ?? "未知错误") + " · 修复：" + (res.Error?.Fix ?? "");
            return;
        }
        var view = OrderPanelParser.ReadCanBuild(res.Result);
        if (view is null) { VerdictText = "预检结果缺失（result 不是对象）"; return; }
        VerdictText = view.VerdictText;
        DigestText = view.DigestText;
        SummaryText = view.SummaryText;
        RequirementItems = view.RequirementItems;
        BlockerItems = view.BlockerItems;
        BlockerDetails = view.BlockerDetails;
        BlockerPaths = view.BlockerPaths;
        BlockerDetailText = "";
        JumpText = "";
        ContentVersion++;
    }
}

/// <summary>A-03：V6-03 装配解释 VM（片段列表 + 来源卡 + links 跳转文案）。</summary>
public sealed class OrderExplainViewModel
{
    private readonly ProductionOrderService? _orders;

    public OrderExplainViewModel(ProductionOrderService? orders) => _orders = orders;

    public int ContentVersion { get; private set; }
    public string StatusText { get; private set; } = "";
    public string CardText { get; private set; } = "";
    public string JumpText { get; private set; } = "";
    public IReadOnlyList<string> FragmentIds { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> FragmentItems { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> LinkItems { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> LinkKinds { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> LinkDocs { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> LinkRefs { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> LinkIds { get; private set; } = Array.Empty<string>();

    public void Load(string orderPath)
    {
        if (_orders is null) { StatusText = "解释不可用：核心尚未就绪"; return; }
        if (string.IsNullOrWhiteSpace(orderPath)) { StatusText = "解释不可用：没有生产单路径"; return; }
        var res = _orders.Explain(orderPath);
        if (!res.Ok)
        {
            StatusText = "解释不可用：" + (res.Error?.Code ?? "NF-E-005") + " · " + (res.Error?.Message ?? "未知错误");
            ClearContent();
            return;
        }
        var view = OrderPanelParser.ReadExplainList(res.Result);
        if (view is null) { StatusText = "解释结果缺失"; return; }
        StatusText = view.StatusText;
        FragmentIds = view.FragmentIds;
        FragmentItems = view.FragmentItems;
        ClearSelection();
    }

    private void ClearContent()
    {
        FragmentIds = Array.Empty<string>();
        FragmentItems = Array.Empty<string>();
        CardText = "";
        LinkItems = Array.Empty<string>();
        LinkKinds = Array.Empty<string>();
        LinkDocs = Array.Empty<string>();
        LinkRefs = Array.Empty<string>();
        LinkIds = Array.Empty<string>();
        JumpText = "";
        ContentVersion++;
    }

    private void ClearSelection()
    {
        CardText = "";
        LinkItems = Array.Empty<string>();
        LinkKinds = Array.Empty<string>();
        LinkDocs = Array.Empty<string>();
        LinkRefs = Array.Empty<string>();
        LinkIds = Array.Empty<string>();
        JumpText = "";
        ContentVersion++;
    }

    /// <summary>None=不更新（越界/无服务）；TextOnly=只写来源卡文本（错误）；Full=文本+links+jump 全量刷新。</summary>
    public OrderCardApply ShowCard(string orderPath, int index)
    {
        if (index < 0 || index >= FragmentIds.Count) return OrderCardApply.None;
        if (_orders is null) return OrderCardApply.None;
        var res = _orders.Explain(orderPath, FragmentIds[index]);
        if (!res.Ok)
        {
            CardText = "来源卡不可用：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "");
            return OrderCardApply.TextOnly;
        }
        var view = OrderPanelParser.ReadExplainCard(res.Result);
        if (view is null) return OrderCardApply.TextOnly;
        CardText = view.CardText;
        LinkItems = view.LinkItems;
        LinkKinds = view.LinkKinds;
        LinkDocs = view.LinkDocs;
        LinkRefs = view.LinkRefs;
        LinkIds = view.LinkIds;
        JumpText = "";
        return OrderCardApply.Full;
    }

    public string? LinkJumpTextAt(int index) => index >= 0 && index < LinkKinds.Count
        ? "跳到源对象 → " + LinkKinds[index] + " · " + LinkDocs[index] + ":" + LinkRefs[index] + " · id=" + LinkIds[index]
        : null;

    public void ResetJump() => JumpText = "";
}

/// <summary>A-03：V6-09 装配参数面板 VM（参数表 → typed 字段；保存时把控件值转回 parameters）。</summary>
public sealed class OrderParamPanelViewModel
{
    private readonly ProductionOrderService? _orders;

    public OrderParamPanelViewModel(ProductionOrderService? orders) => _orders = orders;

    public string StatusText { get; private set; } = "";

    public OrderParamFormView Load(string orderId, string orderPath)
    {
        if (_orders is null) return new OrderParamFormView(orderId, false, false, "", Array.Empty<OrderParamFieldView>());
        var res = _orders.ParamsViewAt(orderPath);
        if (!res.Ok)
            return new OrderParamFormView(orderId, false, false, "参数表不可用：" + (res.Error?.Message ?? ""), Array.Empty<OrderParamFieldView>());
        return OrderPanelParser.ReadParamForm(orderId, res.Result);
    }

    public bool Save(string orderId, IReadOnlyList<OrderParamInput> inputs)
    {
        if (_orders is null) { StatusText = "核心尚未就绪"; return false; }
        var vals = BuildValues(inputs);
        var res = _orders.SetParams(orderId, vals);
        if (!res.Ok)
        {
            StatusText = "保存被拒：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · " + (res.Error?.Fix ?? "");
            return false;
        }
        StatusText = "已保存 parameters（draft）";
        return true;
    }

    private static JObject BuildValues(IReadOnlyList<OrderParamInput> inputs)
    {
        var vals = new JObject();
        foreach (var input in inputs)
        {
            switch (input.Kind)
            {
                case OrderParamInputKind.Enum: vals[input.Name] = input.Text; break;
                case OrderParamInputKind.Boolean: vals[input.Name] = input.Checked; break;
                default: vals[input.Name] = ParseRawValue(input.Text); break;
            }
        }
        return vals;
    }

    private static JNode? ParseRawValue(string? raw)
    {
        var text = raw ?? "";
        JNode? parsed = null;
        try { parsed = JNode.Parse(text); }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        return parsed is JValue ? parsed : JValue.Create(text);
    }
}

/// <summary>A-03：V6-10 复现包面板 VM（导出 / 只读校验 / 重建；失败 fail-closed 文案不变）。</summary>
public sealed class OrderReproViewModel
{
    private readonly ProductionOrderService? _orders;

    public OrderReproViewModel(ProductionOrderService? orders) => _orders = orders;

    public string StatusText { get; private set; } = "";
    public string DigestText { get; private set; } = "";
    public string BundleDir { get; private set; } = "";
    public IReadOnlyList<string> OutputItems { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> MissingItems { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> DivergenceItems { get; private set; } = Array.Empty<string>();

    public void Clear()
    {
        StatusText = "";
        DigestText = "";
        BundleDir = "";
        OutputItems = Array.Empty<string>();
        MissingItems = Array.Empty<string>();
        DivergenceItems = Array.Empty<string>();
    }

    private void Apply(OrderReproView view)
    {
        StatusText = view.StatusText;
        DigestText = view.DigestText;
        BundleDir = view.BundleDir;
        OutputItems = view.OutputItems;
        MissingItems = view.MissingItems;
        DivergenceItems = view.DivergenceItems;
    }

    public bool Export(string orderId, string outDir, string? coreError = null)
    {
        Clear();
        if (_orders is null) { StatusText = OrderPageText.CoreNotReady(coreError); return false; }
        var res = _orders.ExportReproBundle(orderId, outDir);
        if (!res.Ok)
        {
            StatusText = "导出失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? "");
            return false;
        }
        Apply(OrderPanelParser.ReadRepro(res.Result, OrderReproMode.Export));
        return true;
    }

    public void Verify(string dir, string? coreError = null)
    {
        Clear();
        if (_orders is null) { StatusText = OrderPageText.CoreNotReady(coreError); return; }
        var res = _orders.VerifyReproBundle(dir);
        if (!res.Ok)
        {
            StatusText = "校验失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? "");
            return;
        }
        Apply(OrderPanelParser.ReadRepro(res.Result, OrderReproMode.Verify));
    }

    public void Rebuild(string dir, string outRoot, bool confirm, string? coreError = null)
    {
        Clear();
        if (_orders is null) { StatusText = OrderPageText.CoreNotReady(coreError); return; }
        var res = _orders.RebuildReproBundle(dir, outRoot, confirm);
        if (!res.Ok)
        {
            StatusText = "重建失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? "");
            return;
        }
        Apply(OrderPanelParser.ReadRepro(res.Result, OrderReproMode.Rebuild));
    }
}

/// <summary>A-03：V6-16 运行锁面板 VM（只读展示/校验/升级提示；换锁仍走显式 confirm+reason 的 core op）。</summary>
public sealed class OrderLockViewModel
{
    private readonly ProductionOrderService? _orders;

    public OrderLockViewModel(ProductionOrderService? orders) => _orders = orders;

    public string DigestText { get; private set; } = "";
    public string StatusText { get; private set; } = "";
    public IReadOnlyList<string> PackageItems { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> UpgradeItems { get; private set; } = Array.Empty<string>();
    public IReadOnlyList<string> IssueItems { get; private set; } = Array.Empty<string>();

    public void Clear()
    {
        DigestText = "";
        StatusText = "";
        PackageItems = Array.Empty<string>();
        UpgradeItems = Array.Empty<string>();
        IssueItems = Array.Empty<string>();
    }

    private void Apply(OrderLockView view)
    {
        DigestText = view.DigestText;
        StatusText = view.StatusText;
        PackageItems = view.PackageItems;
        UpgradeItems = view.UpgradeItems;
        IssueItems = view.IssueItems;
    }

    public void Show(string orderId, string? coreError = null)
    {
        Clear();
        if (_orders is null || string.IsNullOrWhiteSpace(orderId)) { StatusText = OrderPageText.LockNotReady(coreError); return; }
        var res = _orders.LockShow(orderId);
        if (!res.Ok)
        {
            StatusText = "读取运行锁失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? "");
            return;
        }
        Apply(OrderPanelParser.ReadLockShow(res.Result));
    }

    public void ShowUpgrades(string orderId, string? coreError = null)
    {
        Clear();
        if (_orders is null || string.IsNullOrWhiteSpace(orderId)) { StatusText = OrderPageText.LockNotReady(coreError); return; }
        var res = _orders.LockUpgrades(orderId);
        if (!res.Ok)
        {
            StatusText = "读取升级提示失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? "");
            return;
        }
        Apply(OrderPanelParser.ReadLockUpgrades(res.Result));
    }

    public void Verify(string orderId, string? coreError = null)
    {
        Clear();
        if (_orders is null || string.IsNullOrWhiteSpace(orderId)) { StatusText = OrderPageText.LockNotReady(coreError); return; }
        var res = _orders.LockVerify(orderId);
        if (!res.Ok)
        {
            StatusText = "校验运行锁失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? "");
            return;
        }
        Apply(OrderPanelParser.ReadLockVerify(res.Result));
    }

    public void ChangeLatest(string orderId, string reason, bool confirm, string? coreError = null)
    {
        Clear();
        if (_orders is null || string.IsNullOrWhiteSpace(orderId)) { StatusText = OrderPageText.LockNotReady(coreError); return; }
        var res = _orders.LockChangeLatest(orderId, reason, "ui", confirm);
        if (!res.Ok)
        {
            StatusText = "换锁被拒绝/失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? "");
            return;
        }
        Apply(OrderPanelParser.ReadLockChange(res.Result));
    }
}
