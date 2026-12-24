namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-03：IOrdersService 的内存测试替身（可注入返回/异常并记录调用；未确认不写可由 CreateCalls 断言）。</summary>
public sealed class FakeOrdersService : IOrdersService
{
    public string Root { get; set; } = "mem-orders";
    public OrderListSnapshot ListResult { get; set; } = new(Array.Empty<OrderRowView>(), Array.Empty<OrderIssueView>());
    public Exception? ListException { get; set; }
    public OrderDetailResult DetailResult { get; set; } = OrderDetailResult.Fail(new OrderFailure("NF-ORD-006", "生产单不存在", "检查路径"));
    public Exception? DetailException { get; set; }
    public Func<string, OrderDetailResult>? DetailHandler { get; set; }
    public OrderCreateResult CreateResult { get; set; } = new(true, "", null);
    public Exception? CreateException { get; set; }

    public int ListCalls { get; private set; }
    public int DetailCalls { get; private set; }
    public int CreateCalls { get; private set; }
    public List<string> DetailPaths { get; } = new();
    public List<OrderDraftRequest> CreateRequests { get; } = new();

    public OrderListSnapshot ListOrders()
    {
        ListCalls++;
        if (ListException is not null) throw ListException;
        return ListResult;
    }

    public OrderDetailResult ReadOrderDetail(string path)
    {
        DetailCalls++;
        DetailPaths.Add(path);
        if (DetailException is not null) throw DetailException;
        return DetailHandler is not null ? DetailHandler(path) : DetailResult;
    }

    public OrderCreateResult CreateOrderDraft(string title, string? deliveryFormId)
    {
        CreateCalls++;
        CreateRequests.Add(new OrderDraftRequest(title, deliveryFormId ?? ""));
        if (CreateException is not null) throw CreateException;
        return CreateResult;
    }
}
