namespace NFStudio.App.Core.Domain.ComboWorkbench;

/// <summary>A-02：ComboWorkbenchPage 的 typed 状态（旧 `_catalog / _doc / _compat / _id / _lastOrderId / _suppress /
/// _compatFilter / _compatFindings` 的归位）与旧筛选规则。页面仍直接调 ComboWorkbenchService（V6 静态契约），
/// 本 VM 只持有解析后的 typed 结果，不碰 UI、不读写 JSON。</summary>
public sealed class ComboWorkbenchViewModel
{
    private readonly List<ComboCompatFinding> _compatFindings = new();

    public ComboCatalog? Catalog { get; private set; }
    public ComboWorkbenchDoc? Doc { get; private set; }
    public ComboCompatReport? Compat { get; private set; }
    public string Id { get; private set; } = "";
    public string LastOrderId { get; set; } = "";
    public bool Suppress { get; set; }
    public string CompatFilter { get; private set; } = "";
    public IReadOnlyList<ComboCompatFinding> CompatFindings => _compatFindings;

    /// <summary>等价旧 LoadCatalog 后写 _catalog。</summary>
    public void ApplyCatalog(ComboCatalog? catalog) => Catalog = catalog;

    /// <summary>等价旧 SetDoc 的头两行：_doc = d；d 为 null 时直接返回（旧 _id 保持原值）。</summary>
    public void ApplyDoc(ComboWorkbenchDoc? doc)
    {
        Doc = doc;
        if (doc is null) return;
        Id = doc.Id;
    }

    /// <summary>等价旧 ResetCompat 的状态部分：清报告、清 findings、清筛选。</summary>
    public void ResetCompat()
    {
        Compat = null;
        _compatFindings.Clear();
        CompatFilter = "";
    }

    /// <summary>等价旧 RenderCompat 的状态切换：null 走 ResetCompat；非 null 记住报告并按当前筛选重建 findings。</summary>
    public void ApplyCompat(ComboCompatReport? report)
    {
        if (report is null) { ResetCompat(); return; }
        Compat = report;
        RebuildCompatFindings();
    }

    /// <summary>等价旧 OnCompatFilter 的 _compatFilter 赋值 + RenderCompatFindings 的重建。</summary>
    public void SetCompatFilter(string filter)
    {
        CompatFilter = filter ?? "";
        RebuildCompatFindings();
    }

    /// <summary>旧 RenderCompatFindings：对象型 finding 中 category == 当前筛选（空=全部）的条目。</summary>
    public void RebuildCompatFindings()
    {
        _compatFindings.Clear();
        if (Compat is null) return;
        foreach (var f in Compat.Findings)
            if (CompatFilter.Length == 0 || f.Category == CompatFilter) _compatFindings.Add(f);
    }

    /// <summary>旧 SelectedCompatFinding：下标在 _compatFindings 范围内才取值。</summary>
    public ComboCompatFinding? SelectedCompatFinding(int index) =>
        index >= 0 && index < _compatFindings.Count ? _compatFindings[index] : null;
}
