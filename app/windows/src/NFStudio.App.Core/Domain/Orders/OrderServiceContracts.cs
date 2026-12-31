using System.Globalization;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Orders;

/// <summary>ViewModel 四态：Loading / Loaded / Error / Confirm（不依赖 XAML）。</summary>
public enum OrderUiState
{
    Loading,
    Loaded,
    Error,
    Confirm,
}

public sealed record OrderFailure(string Code, string Message, string Fix);

public sealed record OrderIssueView(string File, string Message);

/// <summary>A-02：生产单一行的 typed 摘要（替代 UI 层读 JsonObject）。</summary>
public sealed record OrderRowView(
    OrderId Id,
    string Title,
    OrderState State,
    long Revision,
    string NextAction,
    string UpdatedAt,
    string LatestRun,
    string Path)
{
    // Parse once per snapshot. A record copied with a different wire value must get a new sort key.
    private readonly string _updatedAt = UpdatedAt;
    public string UpdatedAt
    {
        get => _updatedAt;
        init
        {
            _updatedAt = value;
            UpdatedAtValue = ParseUpdatedAt(value);
        }
    }

    internal DateTimeOffset UpdatedAtValue { get; private init; } = ParseUpdatedAt(UpdatedAt);

    private static DateTimeOffset ParseUpdatedAt(string? text)
    {
        const DateTimeStyles styles = DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal;
        var invariant = CultureInfo.InvariantCulture;
        if (DateTimeOffset.TryParseExact(text, "O", invariant, styles, out var parsed)) return parsed;
        return DateTimeOffset.TryParse(text, invariant, styles, out parsed) ? parsed : DateTimeOffset.MinValue;
    }

    public string DisplayText => "● " + OrderStates.ToWire(State) + " · " + Title + " · " + Id + " · r" + Revision + CoreUxText.Get("UxCode_CoreB_OrderService_001") + NextAction + " · " + UpdatedAt;

    public static OrderRowView FromSummary(ProductionOrderSummary summary)
    {
        if (summary is null) throw new OrderParseException("$", CoreUxText.Get("UxCode_CoreB_OrderService_002"));
        var id = OrderId.Parse(summary.Id);
        if (!OrderStates.TryParse(summary.State, out var state))
            throw new OrderParseException("$.state", CoreUxText.Get("UxCode_CoreB_OrderService_003") + summary.State);
        return new OrderRowView(id, summary.Title, state, summary.Revision, summary.NextAction, summary.UpdatedAt, summary.LatestRun, summary.Path);
    }
}

public sealed record OrderListSnapshot(IReadOnlyList<OrderRowView> Orders, IReadOnlyList<OrderIssueView> Invalid);

public sealed record OrderDetailResult(OrderDetailView? View, OrderFailure? Error)
{
    public bool Ok => View is not null && Error is null;
    public static OrderDetailResult Success(OrderDetailView view) => new(view, null);
    public static OrderDetailResult Fail(OrderFailure error) => new(null, error);
}

public sealed record OrderCreateResult(bool Ok, string Path, OrderFailure? Error);

public sealed record OrderDraftRequest(string Title, string DeliveryFormId);

/// <summary>A-03：详情页参数保存的待确认请求（OrderDetailViewModel 在 Confirm 前不调用服务）。
/// ExpectedRevision/ExpectedDigest 是 Load 时读到的版本：写入在订单锁内按它做 CAS，旧快照不得覆盖新内容。</summary>
public sealed record OrderParamSaveRequest(string OrderId, IReadOnlyList<OrderParamInput> Inputs,
    long? ExpectedRevision = null, string? ExpectedDigest = null);

/// <summary>A-03：typed 写结果；VM 不再直接解析服务信封。</summary>
public sealed record OrderWriteResult(bool Ok, OrderFailure? Error);

/// <summary>A-03：详情 VM 的 Confirm 状态等待确认的动作（重新载入 / 保存参数）。</summary>
public enum OrderDetailPending
{
    None,
    Reload,
    SaveParams,
}

/// <summary>A-03：订单列表/详情 ViewModel 依赖的最小服务面；ProductionOrderService 为生产实现，FakeOrdersService 为测试替身。</summary>
public interface IOrdersService
{
    string Root { get; }

    /// <summary>只读列表（含无效文件问题）；实现应保留原有列表行为，不抛业务异常。</summary>
    OrderListSnapshot ListOrders();

    /// <summary>只读详情；失败以 typed OrderFailure 返回（缺文件/损坏/不合法可区分）。</summary>
    OrderDetailResult ReadOrderDetail(string path);

    /// <summary>创建 draft；成功返回写入路径。标题/形态校验由实现与核心负责。</summary>
    OrderCreateResult CreateOrderDraft(string title, string? deliveryFormId);

    /// <summary>V6-02：干跑（只读预演）。</summary>
    CoreResponse DryRun(string orderPath, string planPath);

    /// <summary>V6-03：装配解释（列表 / 单片段来源卡）。</summary>
    CoreResponse Explain(string orderPath, string? fragmentId = null);

    /// <summary>V6-05：可满足性预检（只读）。</summary>
    CoreResponse CanBuild(string orderPath, string planPath, string inventoryPath = "");

    /// <summary>V6-09：读取装配参数表视图。</summary>
    CoreResponse ParamsViewAt(string orderPath);

    /// <summary>V6-09/A-03：写装配参数（只允许 draft）；写入是否成功以 typed 结果返回。
    /// expectedRevision/expectedDigest 传读时版本：订单锁内比对，旧摘要/旧 revision → NF-ORD-004 零写。</summary>
    OrderWriteResult SaveOrderParams(string orderId, IReadOnlyList<OrderParamInput> inputs,
        long? expectedRevision = null, string? expectedDigest = null);

    /// <summary>V6-10：复现包导出 / 校验 / 重建。</summary>
    CoreResponse ExportReproBundle(string orderId, string outDir);
    CoreResponse VerifyReproBundle(string bundleDir);
    CoreResponse RebuildReproBundle(string bundleDir, string outRoot, bool confirmGates);

    /// <summary>V6-16：运行锁只读展示 / 升级提示 / 校验 / 显式换锁。</summary>
    CoreResponse LockShow(string orderId);
    CoreResponse LockUpgrades(string orderId);
    CoreResponse LockVerify(string orderId);
    CoreResponse LockChangeLatest(string orderId, string reason, string by, bool confirm, string expectedDigest = "");
}
