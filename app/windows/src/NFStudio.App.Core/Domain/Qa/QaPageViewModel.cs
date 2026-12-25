namespace NFStudio.App.Core.Domain.Qa;

/// <summary>A-02：QaPage 的 typed 状态：当前集合 id/摘要、上一次写入摘要、选中的 item 与已加载 typed 条目。
/// 页面经 QaService 直接发起核心调用、QaViewParser 在边界转 typed；这里只保存页面已选定的值。</summary>
public sealed class QaPageViewModel
{
    public string SetId { get; private set; } = "";
    public string CurrentDigest { get; private set; } = "";
    public string PreviousDigest { get; private set; } = "";
    public string SelectedItem { get; private set; } = "";
    public IReadOnlyList<QaItemView> Items { get; private set; } = Array.Empty<QaItemView>();

    /// <summary>qa-show 成功后：当前集合 id 取请求值，摘要取响应 set_digest；不改已选 item（旧页字段行为）。</summary>
    public void ApplySet(string id, QaSetView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        SetId = id ?? "";
        CurrentDigest = view.SetDigest;
        Items = view.Items;
    }

    public void SelectItem(QaItemView item)
    {
        ArgumentNullException.ThrowIfNull(item);
        SelectedItem = item.QaId;
    }

    /// <summary>写 op 回执：只有 previous_set_digest 非空才更新上一次摘要（旧页语义）。</summary>
    public void ApplyWrite(QaWriteView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        if (view.PreviousSetDigest.Length > 0) PreviousDigest = view.PreviousSetDigest;
    }
}
