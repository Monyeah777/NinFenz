namespace NFStudio.App.Core.Domain.Projection;

/// <summary>A-02：ProjectionPage 的 typed 状态（替代旧 _graphId/_currentDigest/_placementIds/_selectedPlacement）。
/// 每次切换投影均重置选中项。写入必须同时匹配详情和完整影响报告。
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
        SelectedPlacement = "";
        Impact = null;
        GraphId = id ?? "";
        IsLive = !detail.Historical && detail.Issues.Count == 0;
        CurrentDigest = detail.ProjectionDigest;
        var ids = new string[detail.Placements.Count];
        for (var i = 0; i < ids.Length; i++) ids[i] = detail.Placements[i].Id;
        PlacementIds = ids;
    }

    private bool IsLive { get; set; }
    public ProjectionImpactView? Impact { get; private set; }
    public string ImpactDigest => Impact?.ImpactDigest ?? "";

    public void Clear() => AcceptDetail("", new ProjectionDetailView());
    public void Review(ProjectionImpactView? impact) => Impact =
        IsLive && impact is { ConfirmedComplete: true, Issues.Count: 0, ImpactDigest.Length: > 0 } &&
        impact.GraphId == GraphId && impact.GraphDigest == CurrentDigest && CurrentDigest.Length > 0 &&
        impact.Affected.All(a => PlacementIndex(a.PlacementId) >= 0) ? impact : null;

    public bool CanWrite(string id, bool placement) =>
        GraphId.Length > 0 && id == GraphId && Impact is not null &&
        (!placement || SelectedPlacement.Length > 0 && PlacementIndex(SelectedPlacement) >= 0);

    public void SelectPlacement(string placementId) =>
        SelectedPlacement = PlacementIndex(placementId) >= 0 ? placementId : "";

    /// <summary>旧 _placementIds.IndexOf(pid)：找不到为 -1。</summary>
    public int PlacementIndex(string placementId)
    {
        for (var i = 0; i < PlacementIds.Count; i++)
            if (string.Equals(PlacementIds[i], placementId, StringComparison.Ordinal)) return i;
        return -1;
    }

    public string PlacementIdAt(int index) => index >= 0 && index < PlacementIds.Count ? PlacementIds[index] : "";
}

