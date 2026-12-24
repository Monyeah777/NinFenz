using NFStudio.App.Core;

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
    public string DisplayText => "● " + OrderStates.ToWire(State) + " · " + Title + " · " + Id + " · r" + Revision + " · 下一步 " + NextAction + " · " + UpdatedAt;

    public static OrderRowView FromSummary(ProductionOrderSummary summary)
    {
        if (summary is null) throw new OrderParseException("$", "生产单摘要为空");
        var id = OrderId.Parse(summary.Id);
        if (!OrderStates.TryParse(summary.State, out var state))
            throw new OrderParseException("$.state", "生产单状态不合法：" + summary.State);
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
}
