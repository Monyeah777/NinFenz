namespace NFStudio.App.Core.Domain.Orders;

/// <summary>空状态的唯一主动作（页面按它决定聚焦新建入口还是清除筛选）。</summary>
public enum OrderListEmptyAction
{
    None,
    NewOrder,
    ClearFilters,
}

/// <summary>A-03：生产单列表 VM（无 XAML 类型）。状态：Loading→Loaded/Error；新建需经过 Confirm 显式确认后才写。
/// UX P0-3：在 typed Row 之上提供搜索/状态筛选/排序/空状态文案；Rows 仍保留完整快照，DisplayRows 是当前可见卡片。</summary>
public sealed class OrderListViewModel
{
    private readonly IOrdersService _orders;
    private readonly Func<DateTimeOffset> _clock;
    private static readonly OrderListStatus[] FilterStates = Enum.GetValues<OrderListStatus>();
    private static readonly string[] Sorts = { CoreUxText.Get("UxCode_OrderListVm_001"), CoreUxText.Get("UxCode_OrderListVm_002"), CoreUxText.Get("UxCode_OrderListVm_003"), CoreUxText.Get("UxCode_OrderListVm_004") };

    public OrderListViewModel(IOrdersService orders) : this(orders, null) { }

    public OrderListViewModel(IOrdersService orders, Func<DateTimeOffset>? clock)
    {
        ArgumentNullException.ThrowIfNull(orders);
        _orders = orders;
        _clock = clock ?? (() => DateTimeOffset.UtcNow);
    }

    public IOrdersService Orders => _orders;
    public OrderUiState State { get; private set; } = OrderUiState.Loading;
    public IReadOnlyList<OrderRowView> Rows { get; private set; } = Array.Empty<OrderRowView>();
    public IReadOnlyList<OrderListRow> DisplayRows { get; private set; } = Array.Empty<OrderListRow>();
    public IReadOnlyList<OrderIssueView> Invalid { get; private set; } = Array.Empty<OrderIssueView>();
    public string StatusText { get; private set; } = "";
    public string InvalidText { get; private set; } = "";
    public string? ErrorMessage { get; private set; }
    public string? CreatedPath { get; private set; }
    public OrderDraftRequest? PendingCreate { get; private set; }

    // ---- UX P0-3：列表工具栏状态与文案（页面只绑定，不拼 UI 文案） ----
    public IReadOnlyList<string> FilterOptions =>
        FilterStates.Select(OrderListPresentation.Label).Prepend(CoreUxText.Get("UxCode_Studio_All")).ToArray();
    public IReadOnlyList<string> SortOptions => Sorts;
    public string SearchPlaceholder => CoreUxText.Get("UxCode_OrderListVm_005");
    public string FilterHeader => CoreUxText.Get("UxCode_OrderListVm_006");
    public string SortHeader => CoreUxText.Get("UxCode_OrderListVm_007");
    public string SearchText { get; private set; } = "";
    public int FilterIndex { get; private set; }
    public int SortIndex { get; private set; }
    /// <summary>UX P2-4：截图模式下卡片不复述修订号/证据入口/对象地址（Rows 完整快照不变）。</summary>
    public bool ShareSafe { get; private set; }
    public int TotalCount => Rows.Count;
    public int VisibleCount => DisplayRows.Count;
    public bool HasActiveQuery => SearchText.Length > 0 || FilterIndex > 0;
    public bool ShowEmptyState => State == OrderUiState.Loaded && ErrorMessage is null && DisplayRows.Count == 0;
    public OrderListEmptyAction EmptyAction => Rows.Count == 0 ? OrderListEmptyAction.NewOrder : OrderListEmptyAction.ClearFilters;
    public string EmptyStateGlyph => Rows.Count == 0 ? CoreUxText.Get("UxCode_OrderListVm_008") : "⌕";
    public string EmptyStateTitle => Rows.Count == 0 ? CoreUxText.Get("UxCode_OrderListVm_009") : CoreUxText.Get("UxCode_OrderListVm_010");
    public string EmptyStateExplain => Rows.Count == 0
        ? CoreUxText.Get("UxCode_OrderListVm_011")
        : CoreUxText.Get("UxCode_OrderListVm_012") + Rows.Count + CoreUxText.Get("UxCode_OrderListVm_013");
    public string EmptyStateCtaText => Rows.Count == 0 ? CoreUxText.Get("UxCode_OrderListVm_014") : CoreUxText.Get("UxCode_OrderListVm_015");
    /// <summary>C3: name the conditions producing the visible count; counts alone hide why the list is partial.</summary>
    public string ActiveFilterSummary
    {
        get
        {
            var parts = new System.Collections.Generic.List<string>();
            if (SearchText.Length > 0)
                parts.Add(CoreUxText.Get("UxCode_OrderListVm_ActiveFilterSearch") + SearchText);
            if (FilterIndex > 0 && FilterIndex < FilterOptions.Count)
                parts.Add(CoreUxText.Get("UxCode_OrderListVm_ActiveFilterStatus") + FilterOptions[FilterIndex]);
            return string.Join(" · ", parts);
        }
    }

    public string ListSummaryText
    {
        get
        {
            if (Rows.Count == 0) return CoreUxText.Get("UxCode_OrderListVm_016");
            var summary = HasActiveQuery
                ? CoreUxText.Get("UxCode_OrderListVm_017") + DisplayRows.Count + CoreUxText.Get("UxCode_OrderListVm_018") + Rows.Count + CoreUxText.Get("UxCode_OrderListVm_019")
                : CoreUxText.Get("UxCode_OrderListVm_020") + Rows.Count + CoreUxText.Get("UxCode_OrderListVm_019");
            var active = ActiveFilterSummary;
            return active.Length > 0 ? summary + " · " + active : summary;
        }
    }

    /// <summary>搜索标题 / id / nf://order/ 对象地址 / 文件路径；空串恢复全部。</summary>
    public void SetSearch(string? text)
    {
        SearchText = (text ?? "").Trim();
        ApplyView();
    }

    /// <summary>0=全部，其余对应 <see cref="OrderListStatus"/> 的展示状态（+1）。越界回落到全部。</summary>
    public void SetFilter(int index)
    {
        FilterIndex = index >= 0 && index <= FilterStates.Length ? index : 0;
        ApplyView();
    }

    /// <summary>0=更新时间新→旧（默认），1=旧→新，2=标题 A→Z，3=标题 Z→A。越界回落默认。</summary>
    public void SetSort(int index)
    {
        SortIndex = index >= 0 && index < Sorts.Length ? index : 0;
        ApplyView();
    }

    /// <summary>清除搜索与状态筛选，保留当前排序。</summary>
    public void ClearFilters()
    {
        SearchText = "";
        FilterIndex = 0;
        ApplyView();
    }

    /// <summary>截图模式开关（只影响 DisplayRows 的展示派生；搜索/筛选/排序偏好与 Rows 不变）。</summary>
    public void SetShareSafe(bool value)
    {
        if (ShareSafe == value) return;
        ShareSafe = value;
        ApplyView();
    }

    public void LoadSnapshot(OrderListSnapshot snapshot)
    {
        ErrorMessage = null;
        PendingCreate = null;
        Rows = snapshot.Orders ?? Array.Empty<OrderRowView>();
        Invalid = snapshot.Invalid ?? Array.Empty<OrderIssueView>();
        InvalidText = Invalid.Count > 0 ? CoreUxText.Get("UxCode_OrderListVm_021") + string.Join(" | ", Invalid.Select(item => item.File + ": " + item.Message)) : "";
        var invalidPart = Invalid.Count > 0 ? CoreUxText.Get("UxCode_OrderListVm_022") + Invalid.Count + CoreUxText.Get("UxCode_OrderListVm_023") : "";
        StatusText = Rows.Count == 0
            ? CoreUxText.Get("UxCode_OrderListVm_024") + invalidPart
            : CoreUxText.Get("UxCode_OrderListVm_020") + Rows.Count + CoreUxText.Get("UxCode_OrderListVm_025") + invalidPart;
        State = OrderUiState.Loaded;
        ApplyView();
    }

    /// <summary>重新读取列表；结果写入 Rows/Invalid/StatusText，异常转为 Error 状态（不冒泡到 UI 线程）。
    /// 搜索/筛选/排序偏好跨刷新保留，刷新后重算 DisplayRows。</summary>
    public void Refresh()
    {
        State = OrderUiState.Loading;
        ErrorMessage = null;
        PendingCreate = null;
        try
        {
            LoadSnapshot(_orders.ListOrders());
        }
        catch (Exception ex)
        {
            Rows = Array.Empty<OrderRowView>();
            DisplayRows = Array.Empty<OrderListRow>();
            Invalid = Array.Empty<OrderIssueView>();
            InvalidText = "";
            Fail(CoreUxText.Get("UxCode_OrderListVm_026") + ex.Message);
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
            Fail(CoreUxText.Get("UxCode_OrderListVm_027"));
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
            Fail(CoreUxText.Get("UxCode_OrderListVm_028"));
            return null;
        }
        var request = PendingCreate;
        try
        {
            var result = _orders.CreateOrderDraft(request.Title, request.DeliveryFormId);
            if (!result.Ok)
            {
                PendingCreate = null;
                Fail(CoreUxText.Get("UxCode_OrderListVm_029") + (result.Error?.Message ?? CoreUxText.Get("UxCode_OrderListVm_030")));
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
            Fail(CoreUxText.Get("UxCode_OrderListVm_029") + ex.Message);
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
        DisplayRows = Array.Empty<OrderListRow>();
    }

    private void ApplyView()
    {
        if (State == OrderUiState.Error)
        {
            DisplayRows = Array.Empty<OrderListRow>();
            return;
        }
        var now = _clock();
        IEnumerable<OrderRowView> filtered = Rows;
        if (SearchText.Length > 0) filtered = filtered.Where(row => OrderListPresentation.Matches(row, SearchText));
        if (FilterIndex > 0)
        {
            var wanted = FilterStates[FilterIndex - 1];
            filtered = filtered.Where(row => OrderListPresentation.Classify(row).Status == wanted);
        }
        var cards = filtered.Select(row => OrderListPresentation.Card(row, now, ShareSafe));
        cards = SortIndex switch
        {
            1 => cards.OrderBy(card => card.UpdatedAtValue).ThenBy(card => card.Id, StringComparer.Ordinal),
            2 => cards.OrderBy(card => card.Title, StringComparer.CurrentCultureIgnoreCase).ThenBy(card => card.Id, StringComparer.Ordinal),
            3 => cards.OrderByDescending(card => card.Title, StringComparer.CurrentCultureIgnoreCase).ThenBy(card => card.Id, StringComparer.Ordinal),
            _ => cards.OrderByDescending(card => card.UpdatedAtValue).ThenBy(card => card.Id, StringComparer.Ordinal),
        };
        DisplayRows = cards.ToList();
    }
}
