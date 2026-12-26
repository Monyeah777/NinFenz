namespace NFStudio.App.Core.Domain.ProjectionSpec;

/// <summary>A-02：ProjectionSpecPage 的旧展示/状态文案逐字搬运到 typed 边界（页面不再拼 JSON 文本）。
/// 所有行格式、空值空格、全角标点与旧页面一致。</summary>
public static class ProjectionSpecPageText
{
    public static string Short(string? v)
    {
        var s = v ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    public static string IssueLine(ProjectionSpecIssueView i) =>
        "[" + i.Code + "] path=" + i.Path + " · " + i.Message + CoreUxText.Get("UxCode_ProjectionSpec_FixInfix") + i.Fix;

    public static string PlacementLine(ProjectionSpecPlacementView p) =>
        p.Id + " · " + p.Form + "/" + p.UnitId + " · " + p.Path +
        " → " + p.Rendered + " · render_digest=" + Short(p.RenderDigest) +
        " · rule=" + p.RuleId + " · template=" + p.Template;

    public static string SpecLine(ProjectionSpecItemView s) =>
        s.Id + "@" + s.Version + " · " + s.Title +
        " · valid=" + (s.Valid ? "true" : "false") +
        " · rules=" + s.RulesCount + " · digest=" + Short(s.SpecDigest) +
        " · source=" + s.Source.Kind + ":" + s.Source.Path;

    public static string InvalidLine(ProjectionSpecInvalidView i) =>
        "INVALID " + i.Id + " [" + i.Code + "] " + i.Message + CoreUxText.Get("UxCode_ProjectionSpec_FixInfix") + i.Fix;

    public static string ListStatus(ProjectionSpecListView list) =>
        CoreUxText.Get("UxCode_ProjectionSpec_ListStatusPrefix") + list.Count + " · invalid=" + list.InvalidCount
        + CoreUxText.Get("UxCode_ProjectionSpec_ListStatusReadOnlyNote");

    public static string DetailDigest(ProjectionSpecDetailView d) =>
        "spec_id=" + d.SpecId + " · spec_version=" + d.SpecVersion +
        " · spec_digest=" + d.SpecDigest + " · declared=" + Short(d.DeclaredSpecDigest);

    public static string LoadedStatus(string id, ProjectionSpecDetailView d) =>
        CoreUxText.Get("UxCode_ProjectionSpec_LoadedPrefix") + id + "（valid=" + (d.Valid ? "true" : "false")
        + CoreUxText.Get("UxCode_ProjectionSpec_LoadedReadOnlySuffix");

    public static string ValidationDigest(ProjectionSpecValidationView v) =>
        "spec_id=" + v.SpecId + " · spec_version=" + v.SpecVersion +
        " · spec_digest=" + v.SpecDigest + " · declared=" + Short(v.DeclaredSpecDigest) +
        " · rules=" + v.RulesCount + " · index_base=" + v.IndexBase;

    public static string ValidationStatus(ProjectionSpecValidationView v) =>
        v.Valid ? CoreUxText.Get("UxCode_ProjectionSpec_ValidationValid")
            : CoreUxText.Get("UxCode_ProjectionSpec_ValidationInvalidPrefix") + v.ErrorCount
              + CoreUxText.Get("UxCode_ProjectionSpec_ValidationInvalidSuffix");

    public static string PreviewDigest(ProjectionSpecPreviewView p) =>
        "spec_digest=" + p.SpecDigest + " · graph_id=" + p.GraphId +
        " · graph_digest=" + p.GraphDigest + " · preview_digest=" + p.PreviewDigest +
        " · placements=" + p.PlacementCount + " · writes=" + p.Writes;

    public static string PreviewStatus(ProjectionSpecPreviewView p) =>
        p.Valid ? CoreUxText.Get("UxCode_ProjectionSpec_PreviewPassedPrefix") + p.PlacementCount
                  + CoreUxText.Get("UxCode_ProjectionSpec_PreviewPassedSuffix")
            : CoreUxText.Get("UxCode_ProjectionSpec_PreviewFailedPrefix") + p.ErrorCount
              + CoreUxText.Get("UxCode_ProjectionSpec_PreviewFailedSuffix");

    public static string ApplyDigest(ProjectionSpecApplyView a) =>
        "graph_id=" + a.GraphId + " · projection_digest=" + a.ProjectionDigest +
        " · graph_digest=" + a.GraphDigest + " · preview_digest=" + a.PreviewDigest +
        " · spec_digest=" + a.SpecDigest + " · path=" + a.Path;

    public static string ApplyStatus(ProjectionSpecApplyView a) =>
        a.Already ? CoreUxText.Get("UxCode_ProjectionSpec_ApplyAlreadyPrefix") + a.GraphId
            : CoreUxText.Get("UxCode_ProjectionSpec_ApplyPrefix") + a.GraphId + " · placements=" + a.PlacementCount
              + CoreUxText.Get("UxCode_ProjectionSpec_ApplyOldGraphSuffix");
}
