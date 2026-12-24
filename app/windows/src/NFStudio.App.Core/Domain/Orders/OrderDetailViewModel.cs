namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-03：生产单详情 VM（无 XAML 类型）。Loading→Loaded/Error；Confirm 表示等待确认重新载入（不写盘）。</summary>
public sealed class OrderDetailViewModel
{
    private readonly IOrdersService _orders;
    private string _path = "";

    public OrderDetailViewModel(IOrdersService orders)
    {
        ArgumentNullException.ThrowIfNull(orders);
        _orders = orders;
    }

    public IOrdersService Orders => _orders;
    public OrderUiState State { get; private set; } = OrderUiState.Loading;
    public OrderDetailView? View { get; private set; }
    public string? ErrorMessage { get; private set; }
    public string? ErrorCode { get; private set; }
    public string? ErrorFix { get; private set; }
    public string Path => _path;

    // A-03：详情页绑定用展示属性（旧页面文案由 OrderDetailView 统一产出；无 View 时给空串）。
    public string OrderIdText => View?.Id.Value ?? "";
    public string TitleText => View?.Title ?? "";
    public string StatusLineText => View?.StatusLine ?? "";
    public string MetaText => View?.MetaLine ?? "";
    public string NextActionText => View?.NextActionLine ?? "";
    public string LastErrorText => View?.LastErrorLine ?? "";
    public string DigestText => View?.DigestLine ?? "";
    public string AddressText => View?.AddressLine ?? "";
    public string RecipeText => View?.RecipeLine ?? "";
    public IReadOnlyList<string> InputItems => View?.InputItems() ?? Array.Empty<string>();
    public IReadOnlyList<string> TargetItems => View?.TargetItems() ?? Array.Empty<string>();
    public IReadOnlyList<string> GateItems => View?.GateItems() ?? Array.Empty<string>();
    public IReadOnlyList<string> RunItems => View?.RunItems() ?? Array.Empty<string>();
    public IReadOnlyList<string> HistoryItems => View?.HistoryItems() ?? Array.Empty<string>();

    /// <summary>读取并解析详情。失败（缺文件/损坏/不合法/异常）统一落入 Error，带 code/message/fix。</summary>
    public void Load(string path)
    {
        State = OrderUiState.Loading;
        ErrorMessage = null;
        ErrorCode = null;
        ErrorFix = null;
        _path = path ?? "";
        try
        {
            var result = _orders.ReadOrderDetail(_path);
            if (!result.Ok || result.View is null)
            {
                ApplyFailure(result.Error ?? new OrderFailure("NF-E-005", "读取结果为空", "重新加载"));
                return;
            }
            View = result.View;
            State = OrderUiState.Loaded;
        }
        catch (Exception ex)
        {
            ApplyFailure(new OrderFailure("NF-E-005", "读取生产单失败：" + ex.Message, "稍后重试"));
        }
    }

    /// <summary>Loaded 时请求重新载入 → Confirm（尚未读取）；其它状态返回 false。</summary>
    public bool RequestReload()
    {
        if (State != OrderUiState.Loaded) return false;
        State = OrderUiState.Confirm;
        return true;
    }

    /// <summary>确认重新载入：仅 Confirm 状态生效，调用 Load 回到 Loaded/Error。</summary>
    public void ConfirmReload()
    {
        if (State != OrderUiState.Confirm) return;
        Load(_path);
    }

    /// <summary>取消确认，回到 Loaded（保留现有 View）。</summary>
    public void CancelConfirm()
    {
        if (State == OrderUiState.Confirm) State = OrderUiState.Loaded;
    }

    private void ApplyFailure(OrderFailure failure)
    {
        View = null;
        ErrorCode = failure.Code;
        ErrorFix = failure.Fix;
        ErrorMessage = "读取失败：" + failure.Message;
        State = OrderUiState.Error;
    }
}
