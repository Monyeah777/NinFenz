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
        "[" + i.Code + "] path=" + i.Path + " · " + i.Message + " → 修：" + i.Fix;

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
        "INVALID " + i.Id + " [" + i.Code + "] " + i.Message + " → 修：" + i.Fix;

    public static string ListStatus(ProjectionSpecListView list) =>
        "投影声明列表已刷新：specs=" + list.Count + " · invalid=" + list.InvalidCount + "（只读，未写盘）";

    public static string DetailDigest(ProjectionSpecDetailView d) =>
        "spec_id=" + d.SpecId + " · spec_version=" + d.SpecVersion +
        " · spec_digest=" + d.SpecDigest + " · declared=" + Short(d.DeclaredSpecDigest);

    public static string LoadedStatus(string id, ProjectionSpecDetailView d) =>
        "已加载声明 " + id + "（valid=" + (d.Valid ? "true" : "false") + "；只读）";

    public static string ValidationDigest(ProjectionSpecValidationView v) =>
        "spec_id=" + v.SpecId + " · spec_version=" + v.SpecVersion +
        " · spec_digest=" + v.SpecDigest + " · declared=" + Short(v.DeclaredSpecDigest) +
        " · rules=" + v.RulesCount + " · index_base=" + v.IndexBase;

    public static string ValidationStatus(ProjectionSpecValidationView v) =>
        v.Valid ? "声明合法（未写盘）" : "声明不合法：issues=" + v.ErrorCount + "（未写盘，见问题列表）";

    public static string PreviewDigest(ProjectionSpecPreviewView p) =>
        "spec_digest=" + p.SpecDigest + " · graph_id=" + p.GraphId +
        " · graph_digest=" + p.GraphDigest + " · preview_digest=" + p.PreviewDigest +
        " · placements=" + p.PlacementCount + " · writes=" + p.Writes;

    public static string PreviewStatus(ProjectionSpecPreviewView p) =>
        p.Valid ? "预览通过：将生成 " + p.PlacementCount + " 个放置（只读零写盘；确认后点应用）"
            : "预览不通过：issues=" + p.ErrorCount + "（只读零写盘；见问题列表）";

    public static string ApplyDigest(ProjectionSpecApplyView a) =>
        "graph_id=" + a.GraphId + " · projection_digest=" + a.ProjectionDigest +
        " · graph_digest=" + a.GraphDigest + " · preview_digest=" + a.PreviewDigest +
        " · spec_digest=" + a.SpecDigest + " · path=" + a.Path;

    public static string ApplyStatus(ProjectionSpecApplyView a) =>
        a.Already ? "已存在同内容 graph（幂等，未重写）：" + a.GraphId
            : "已应用：生成 graph " + a.GraphId + " · placements=" + a.PlacementCount + "（旧 graph 不重写）";
}
