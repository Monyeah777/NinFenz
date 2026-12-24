namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-03：生产单列表 VM（无 XAML 类型）。状态：Loading→Loaded/Error；新建需经过 Confirm 显式确认后才写。</summary>
public sealed class OrderListViewModel
{
    private readonly IOrdersService _orders;

    public OrderListViewModel(IOrdersService orders)
    {
        ArgumentNullException.ThrowIfNull(orders);
        _orders = orders;
    }

    public IOrdersService Orders => _orders;
    public OrderUiState State { get; private set; } = OrderUiState.Loading;
    public IReadOnlyList<OrderRowView> Rows { get; private set; } = Array.Empty<OrderRowView>();
    public IReadOnlyList<OrderIssueView> Invalid { get; private set; } = Array.Empty<OrderIssueView>();
    public string StatusText { get; private set; } = "";
    public string InvalidText { get; private set; } = "";
    public string? ErrorMessage { get; private set; }
    public string? CreatedPath { get; private set; }
    public OrderDraftRequest? PendingCreate { get; private set; }

    /// <summary>重新读取列表；结果写入 Rows/Invalid/StatusText，异常转为 Error 状态（不冒泡到 UI 线程）。</summary>
    public void Refresh()
    {
        State = OrderUiState.Loading;
        ErrorMessage = null;
        PendingCreate = null;
        try
        {
            var snapshot = _orders.ListOrders();
            Rows = snapshot.Orders ?? Array.Empty<OrderRowView>();
            Invalid = snapshot.Invalid ?? Array.Empty<OrderIssueView>();
            InvalidText = Invalid.Count > 0 ? "无效文件：" + string.Join(" | ", Invalid.Select(item => item.File + ": " + item.Message)) : "";
            var invalidPart = Invalid.Count > 0 ? "；" + Invalid.Count + " 个文件无效" : "";
            StatusText = Rows.Count == 0
                ? "还没有生产单。输入标题后点「新建生产单」；空草稿会先进入 draft。" + invalidPart
                : "共 " + Rows.Count + " 张生产单" + invalidPart;
            State = OrderUiState.Loaded;
        }
        catch (Exception ex)
        {
            Fail("加载失败：" + ex.Message);
        }
    }

    /// <summary>提交新建意图 → Confirm（不调用服务写）。表单缺交付形态直接 Error。</summary>
    public bool ProposeCreate(string? title, string? deliveryFormId)
    {
        CreatedPath = null;
        PendingCreate = null;
        var formId = (deliveryFormId ?? "").Trim();
        if (formId.Length == 0)
        {
            Fail("新建生产单必须选择交付形态（delivery_form）；先在「交付形态」页查看已注册形态，再在此选择。");
            return false;
        }
        PendingCreate = new OrderDraftRequest(title ?? "", formId);
        ErrorMessage = null;
        State = OrderUiState.Confirm;
        return true;
    }

    /// <summary>只有在 Confirm 状态才调用服务写 draft；成功后 Refresh 回到 Loaded。</summary>
    public OrderCreateResult? ConfirmCreate()
    {
        if (State != OrderUiState.Confirm || PendingCreate is null)
        {
            Fail("没有待确认的新建请求");
            return null;
        }
        var request = PendingCreate;
        try
        {
            var result = _orders.CreateOrderDraft(request.Title, request.DeliveryFormId);
            if (!result.Ok)
            {
                PendingCreate = null;
                Fail("新建失败：" + (result.Error?.Message ?? "未知错误"));
                return result;
            }
            PendingCreate = null;
            CreatedPath = result.Path;
            Refresh();
            return result;
        }
        catch (Exception ex)
        {
            PendingCreate = null;
            Fail("新建失败：" + ex.Message);
            return new OrderCreateResult(false, "", new OrderFailure("NF-E-005", ex.Message, ""));
        }
    }

    /// <summary>取消待确认的新建，不调用服务写。</summary>
    public void CancelCreate()
    {
        if (State != OrderUiState.Confirm) return;
        PendingCreate = null;
        ErrorMessage = null;
        State = OrderUiState.Loaded;
    }

    private void Fail(string message)
    {
        ErrorMessage = message;
        StatusText = message;
        State = OrderUiState.Error;
    }
}
