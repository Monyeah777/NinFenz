namespace NFStudio.App.Core.Domain.AssemblyView;

/// <summary>A-02：AssemblyViewPage 的 typed 状态：订单、当前 view/selection、view_digest、选中 id 与填充标记。
/// 不接触 JSON 或 XAML、不发服务调用、不保留原始响应。</summary>
public sealed class AssemblyViewPageViewModel
{
    public string Order { get; private set; } = "";
    public string ViewDigest { get; private set; } = "";
    public string SelectedId { get; private set; } = "";
    public AssemblyViewView? View { get; private set; }
    public AssemblyViewSelectionView? Selection { get; private set; }
    /// <summary>旧 _loadingLists：列表填充期间抑制 SelectionChanged 的自动选中。</summary>
    public bool Loading { get; private set; }

    public void SetOrder(string? order) => Order = order ?? "";

    public void BeginLoading() => Loading = true;
    public void EndLoading() => Loading = false;

    /// <summary>旧 OnShow 成功：_view / _viewDigest 替换，_selection = null，_selectedId = ""。</summary>
    public void AcceptView(AssemblyViewView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        View = view;
        ViewDigest = view.ViewDigest;
        Selection = null;
        SelectedId = "";
    }

    /// <summary>旧 SelectNode 失败：只把 _selection 置 null，不改 _selectedId。</summary>
    public void DropSelection() => Selection = null;

    /// <summary>旧 SelectNode 的早退条件：同 id、已有 selection 且 selection.view_digest == 当前 view_digest。</summary>
    public bool IsCurrentSelection(string id) =>
        id == SelectedId && Selection is not null && Selection.ViewDigest == ViewDigest;

    /// <summary>旧 SelectNode/OnDiff 成功：_selection 替换、_selectedId = id。</summary>
    public void AcceptSelection(string id, AssemblyViewSelectionView selection)
    {
        ArgumentNullException.ThrowIfNull(selection);
        Selection = selection;
        SelectedId = id ?? "";
    }

    /// <summary>旧 ActionNode：在 selection.detail.actions 里按 action 文本取第一条，没有为 null。</summary>
    public AssemblyViewActionView? Action(string action) =>
        Selection is { } sel ? sel.Detail.Actions.FirstOrDefault(a => a.Action == action) : null;

    /// <summary>清空当前视图状态（初始/重置用；旧页无显式路径，等价于选区与 view 尚未接受）。</summary>
    public void ClearView()
    {
        View = null;
        ViewDigest = "";
        Selection = null;
        SelectedId = "";
    }
}
