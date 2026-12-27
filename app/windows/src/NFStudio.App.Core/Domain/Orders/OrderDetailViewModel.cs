namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-03：生产单详情 VM（无 XAML 类型）。Loading→Loaded/Error；Confirm 表示等待确认的动作：
/// 重新载入（不写盘）或保存参数（确认后才经 IOrdersService 写，成功后再重新载入）。</summary>
public sealed class OrderDetailViewModel
{
    private readonly IOrdersService _orders;
    private string _path = "";
    private OrderDetailPending _pending = OrderDetailPending.None;
    private OrderParamSaveRequest? _pendingSave;

    public OrderDetailViewModel(IOrdersService orders)
    {
        ArgumentNullException.ThrowIfNull(orders);
        _orders = orders;
    }

    public IOrdersService Orders => _orders;
    public OrderUiState State { get; private set; } = OrderUiState.Loading;
    /// <summary>Confirm 状态里等待确认的动作；其它状态为 None。</summary>
    public OrderDetailPending Pending => _pending;
    /// <summary>待确认的参数保存请求（RequestSaveParams 之后、ConfirmSaveParams/CancelConfirm 之前非空）。</summary>
    public OrderParamSaveRequest? PendingSave => _pendingSave;
    /// <summary>最近一次参数保存的 typed 状态文案（成功时与旧页面一致）。</summary>
    public string WriteStatusText { get; private set; } = "";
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
        _pending = OrderDetailPending.None;
        _pendingSave = null;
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
                ApplyFailure(result.Error ?? new OrderFailure("NF-E-005", CoreUxText.Get("UxCode_CoreB_OrderDetailVm_001"), CoreUxText.Get("UxCode_CoreB_OrderDetailVm_002")));
                return;
            }
            View = result.View;
            State = OrderUiState.Loaded;
        }
        catch (Exception ex)
        {
            ApplyFailure(new OrderFailure("NF-E-005", CoreUxText.Get("UxCode_CoreB_OrderDetailVm_003") + ex.Message, CoreUxText.Get("UxCode_CoreB_OrderDetailVm_004")));
        }
    }

    /// <summary>Loaded 时请求重新载入 → Confirm（尚未读取）；其它状态返回 false。</summary>
    public bool RequestReload()
    {
        if (State != OrderUiState.Loaded) return false;
        _pending = OrderDetailPending.Reload;
        _pendingSave = null;
        State = OrderUiState.Confirm;
        return true;
    }

    /// <summary>确认重新载入：仅待确认动作为 Reload 时生效，调用 Load 回到 Loaded/Error。</summary>
    public void ConfirmReload()
    {
        if (State != OrderUiState.Confirm || _pending != OrderDetailPending.Reload) return;
        _pending = OrderDetailPending.None;
        Load(_path);
    }

    /// <summary>已载入且尚无待确认动作时提出保存参数意图 → Confirm（不调用服务写）。</summary>
    public bool RequestSaveParams(string orderId, IReadOnlyList<OrderParamInput> inputs)
    {
        if (State != OrderUiState.Loaded || View is null) return false;
        _pendingSave = new OrderParamSaveRequest(orderId ?? "", (inputs ?? Array.Empty<OrderParamInput>()).ToArray(),
            View.Revision, View.CanonicalDigest);
        _pending = OrderDetailPending.SaveParams;
        State = OrderUiState.Confirm;
        return true;
    }

    /// <summary>只有 Confirm 状态的待保存请求才会调用 IOrdersService 写盘；成功后重新载入，失败落 Error（旧文案保留）。</summary>
    public OrderWriteResult? ConfirmSaveParams()
    {
        if (State != OrderUiState.Confirm || _pending != OrderDetailPending.SaveParams || _pendingSave is null)
        {
            FailWrite(new OrderFailure("NF-E-003", OrderPageText.NoPendingParamSave, CoreUxText.Get("UxCode_CoreB_OrderDetailVm_005")), OrderPageText.NoPendingParamSave);
            return null;
        }
        var request = _pendingSave;
        _pendingSave = null;
        _pending = OrderDetailPending.None;
        try
        {
            var result = _orders.SaveOrderParams(request.OrderId, request.Inputs, request.ExpectedRevision, request.ExpectedDigest);
            if (!result.Ok)
            {
                var error = result.Error ?? new OrderFailure("NF-E-005", CoreUxText.Get("UxCode_CoreB_OrderDetailVm_006"), CoreUxText.Get("UxCode_CoreB_OrderDetailVm_004"));
                FailWrite(error, OrderPageText.ParamSaveRejected(error.Code, error.Message, error.Fix));
                return result;
            }
            WriteStatusText = OrderPageText.ParamSaved;
            Load(_path);
            return result;
        }
        catch (Exception ex)
        {
            var error = new OrderFailure("NF-E-005", ex.Message, CoreUxText.Get("UxCode_CoreB_OrderDetailVm_004"));
            FailWrite(error, OrderPageText.ParamSaveRejected(error.Code, error.Message, error.Fix));
            return new OrderWriteResult(false, error);
        }
    }

    /// <summary>取消待确认动作（重载或保存参数），回到 Loaded（保留现有 View；未确认绝不写）。</summary>
    public void CancelConfirm()
    {
        if (State != OrderUiState.Confirm) return;
        _pending = OrderDetailPending.None;
        _pendingSave = null;
        State = OrderUiState.Loaded;
    }

    private void ApplyFailure(OrderFailure failure)
    {
        View = null;
        ErrorCode = failure.Code;
        ErrorFix = failure.Fix;
        ErrorMessage = CoreUxText.Get("UxCode_CoreB_OrderDetailVm_007") + failure.Message;
        State = OrderUiState.Error;
    }

    private void FailWrite(OrderFailure failure, string message)
    {
        View = null;
        ErrorCode = failure.Code;
        ErrorFix = failure.Fix;
        ErrorMessage = message;
        State = OrderUiState.Error;
    }
}
