namespace NFStudio.App.Core.Domain.Projection;

/// <summary>A-02：ProjectionPage 的旧展示/状态文案逐字搬运到 typed 边界（页面不再拼 JSON 文本）。
/// 所有行格式、空值空格、全角标点与旧页面一致。</summary>
public static class ProjectionPageText
{
    public static string Short(string? v)
    {
        var s = v ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    public static string ListLine(ProjectionListItemView p) =>
        p.Id + " · " + p.Title + " · state=" + p.State +
        " · affected=" + p.Affected + " · fresh=" + p.Fresh +
        " · placements=" + p.PlacementCount + " · digest=" + Short(p.ProjectionDigest);

    public static string ListStatus(ProjectionListView list) =>
        CoreUxText.Format("UxCode_Projection_ListStatusFormat", list.Count);

    public static string SourceLine(ProjectionSourceView s) =>
        s.Id + " · " + s.Kind + " · ref=" + s.Ref +
        " · recorded=" + Short(s.RecordedDigest) + " · current=" + Short(s.CurrentDigest) +
        " · state=" + s.State + " · link=" + s.LinkPath;

    public static string PlacementLine(ProjectionPlacementView p)
    {
        var tag = p.State == "affected" ? "[AFFECTED]" : (p.State == "fresh" ? "[fresh]" : "[" + p.State + "]");
        return tag + " " + p.Id + " · form=" + p.Form + " · unit=" + p.UnitId +
            " · path=" + p.Path + " · src=" + p.SourceId + " · digest=" + Short(p.SourceDigest) +
            " · tweaked=" + (p.HasTweak ? "true" : "false") + " · render=" + Short(p.RenderDigest);
    }

    public static string DetailSummary(ProjectionDetailView d) =>
        "projection_digest=" + d.ProjectionDigest + " · state=" + d.State +
        " · fresh=" + d.Fresh + " · affected=" + d.Affected +
        (d.Historical ? " · historical snapshot" : "");

    public static string IssueLines(IReadOnlyList<ProjectionIssueView> issues)
    {
        var lines = new List<string>(issues.Count);
        foreach (var i in issues)
            lines.Add(CoreUxText.Format("UxCode_Projection_IssueLineFormat", i.Code, i.Path, i.Message, i.Fix));
        return string.Join("\n", lines);
    }

    public static string LoadedStatus(string id, int placementCount) =>
        CoreUxText.Format("UxCode_Projection_LoadedStatusFormat", id, placementCount);

    public static string ImpactLine(ProjectionImpactAffectedView a) =>
        a.PlacementId + " · form=" + a.Form + " · unit=" + a.UnitId +
        " · path=" + a.Path + " · source=" + a.SourceId + " · tweaked=" + (a.Tweaked ? "true" : "false") +
        " · old=" + Short(a.OldDigest) + " → new=" + Short(a.NewDigest) +
        " · old_render=" + Short(a.OldRenderDigest) + " → new_render=" + Short(a.NewRenderDigest);

    public static string ChangedSources(IReadOnlyList<ProjectionChangedSourceView> sources)
    {
        var parts = new List<string>(sources.Count);
        foreach (var c in sources) parts.Add(c.Id + ":" + Short(c.OldDigest) + "→" + Short(c.NewDigest));
        return string.Join(", ", parts);
    }

    public static string ImpactStatus(ProjectionImpactView imp) =>
        CoreUxText.Format("UxCode_Projection_ImpactStatusFormat",
            imp.Summary.Affected, imp.Summary.Fresh, imp.Summary.TweakedAffected,
            ChangedSources(imp.ChangedSources), Short(imp.ImpactDigest),
            imp.IsIncomplete ? CoreUxText.Get("UxCode_Projection_ImpactIncompleteSuffix") : "");

    public static string PlacementDetail(ProjectionPlacementView p, string selectedPlacement) =>
        "placement " + selectedPlacement + " · state=" + p.State +
        " · rendered: " + p.Rendered + " · render_digest=" + p.RenderDigest +
        " · source_id=" + p.SourceId + " · source_version=" + p.SourceVersion + " · source_digest=" + p.SourceDigest +
        " · tweak=" + p.TweakText + " · tweak_digest=" + p.TweakDigest;

    public static string WriteStatus(string okMessage, ProjectionWriteView w) =>
        okMessage + " · changed=" + w.ChangedCount + " · untouched=" + w.Untouched +
        " · projection_digest=" + Short(w.ProjectionDigest) + (w.Already ? CoreUxText.Get("UxCode_Projection_AlreadyNote") : "");
}

