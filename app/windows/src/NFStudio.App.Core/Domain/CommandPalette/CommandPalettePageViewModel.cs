namespace NFStudio.App.Core.Domain.CommandPalette;

/// <summary>A-02：CommandPalettePage 的 typed 状态：能力目录实例、当前筛选结果与填表抑制标记。
/// 不接触 JSON 或 XAML、不发服务调用、不保留原始响应。</summary>
public sealed class CommandPalettePageViewModel
{
    public CapabilityCatalog? Catalog { get; private set; }
    public IReadOnlyList<StudioCapability> ShownCapabilities { get; private set; } = Array.Empty<StudioCapability>();
    /// <summary>旧 _fillingCapabilities：填充能力列表期间抑制 SelectionChanged 的详情刷新。</summary>
    public bool FillingCapabilities { get; private set; }

    public void AcceptCatalog(CapabilityCatalog catalog)
    {
        ArgumentNullException.ThrowIfNull(catalog);
        Catalog = catalog;
    }

    /// <summary>旧 catch 分支：_catalog = null; _shownCapabilities = Array.Empty&lt;StudioCapability&gt;()。</summary>
    public void ClearCatalog()
    {
        Catalog = null;
        ShownCapabilities = Array.Empty<StudioCapability>();
    }

    public void BeginCapabilities() => FillingCapabilities = true;
    public void EndCapabilities() => FillingCapabilities = false;

    /// <summary>旧 _shownCapabilities = _catalog.Search(query)。</summary>
    public void SearchCapabilities(string query)
    {
        ShownCapabilities = Catalog is null ? Array.Empty<StudioCapability>() : Catalog.Search(query);
    }

    /// <summary>旧 _shownCapabilities[index]；调用方先按 ShownCapabilities.Count 判边界。</summary>
    public StudioCapability CapabilityAt(int index) => ShownCapabilities[index];
}
