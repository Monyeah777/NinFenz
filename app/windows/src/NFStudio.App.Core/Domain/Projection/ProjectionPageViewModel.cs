namespace NFStudio.App.Core.Domain.Projection;

/// <summary>A-02：ProjectionPage 的 typed 状态（替代旧 _graphId/_currentDigest/_placementIds/_selectedPlacement）。
/// 只保存上次成功加载的 graph id/digest 与 placement id 顺序（旧 _placementIds）；失败加载不改这些状态，与旧页相同。
/// VM 不发服务调用、不碰 UI、不保留 JSON 节点。</summary>
public sealed class ProjectionPageViewModel
{
    public string GraphId { get; private set; } = "";
    public string CurrentDigest { get; private set; } = "";
    public string SelectedPlacement { get; private set; } = "";
    public IReadOnlyList<string> PlacementIds { get; private set; } = Array.Empty<string>();

    /// <summary>旧 LoadProjection 成功分支：_graphId=id; _currentDigest=S(projection_digest); _placementIds 清空后逐个对象 placement 取 id。</summary>
    public void AcceptDetail(string id, ProjectionDetailView detail)
    {
        ArgumentNullException.ThrowIfNull(detail);
        GraphId = id ?? "";
        CurrentDigest = detail.ProjectionDigest;
        var ids = new string[detail.Placements.Count];
        for (var i = 0; i < ids.Length; i++) ids[i] = detail.Placements[i].Id;
        PlacementIds = ids;
    }

    public void SelectPlacement(string placementId) => SelectedPlacement = placementId ?? "";

    /// <summary>旧 _placementIds.IndexOf(pid)：找不到为 -1。</summary>
    public int PlacementIndex(string placementId)
    {
        for (var i = 0; i < PlacementIds.Count; i++)
            if (string.Equals(PlacementIds[i], placementId, StringComparison.Ordinal)) return i;
        return -1;
    }

    public string PlacementIdAt(int index) => index >= 0 && index < PlacementIds.Count ? PlacementIds[index] : "";
}

