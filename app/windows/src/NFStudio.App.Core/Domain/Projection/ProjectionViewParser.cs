using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Projection;

/// <summary>A-02：ProjectionService 的 CoreResponse -> typed view 的唯一边界。
/// 顶层 result 不是 JSON 对象返回 null，由页面沿用旧 Err；字段级读取与旧页的 S / as 对象 / is 数组 容错语义一致，
/// 展示列表只收对象条目；issues 与 changed_sources 保留数组原始逐项条目。</summary>
public static class ProjectionViewParser
{
    public static ProjectionListView? Listing(CoreResponse response)
    {
        var root = ProjectionJson.Root(response);
        if (root is not { } r) return null;
        var projections = new List<ProjectionListItemView>();
        foreach (var item in ProjectionJson.ObjectItems(r, "projections")) projections.Add(ParseListItem(item));
        return new ProjectionListView
        {
            Count = ProjectionJson.Text(r, "count"),
            Projections = projections,
        };
    }

    public static ProjectionDetailView? Detail(CoreResponse response)
    {
        var root = ProjectionJson.Root(response);
        if (root is not { } r) return null;
        var sources = new List<ProjectionSourceView>();
        foreach (var item in ProjectionJson.ObjectItems(r, "sources")) sources.Add(ParseSource(item));
        var placements = new List<ProjectionPlacementView>();
        foreach (var item in ProjectionJson.ObjectItems(r, "placements")) placements.Add(ParsePlacement(item));
        return new ProjectionDetailView
        {
            ProjectionDigest = ProjectionJson.Text(r, "projection_digest"),
            State = ProjectionJson.Text(r, "state"),
            Fresh = ProjectionJson.Text(r, "fresh"),
            Affected = ProjectionJson.Text(r, "affected"),
            Historical = ProjectionJson.IsTrue(r, "historical"),
            Sources = sources,
            Placements = placements,
            Issues = ParseIssues(r),
        };
    }

    public static ProjectionImpactView? Impact(CoreResponse response)
    {
        var root = ProjectionJson.Root(response);
        if (root is not { } r) return null;
        var affected = new List<ProjectionImpactAffectedView>();
        foreach (var item in ProjectionJson.ObjectItems(r, "affected")) affected.Add(ParseAffected(item));
        var changed = new List<ProjectionChangedSourceView>();
        foreach (var item in ProjectionJson.AnyItems(r, "changed_sources")) changed.Add(ParseChangedSource(item));
        return new ProjectionImpactView
        {
            Affected = affected,
            Summary = ProjectionJson.Object(r, "summary") is { } summary ? ParseSummary(summary) : new ProjectionImpactSummaryView(),
            ChangedSources = changed,
            GraphId = ProjectionJson.Text(r, "graph_id"),
            GraphDigest = ProjectionJson.Text(r, "graph_projection_digest"),
            ConfirmedComplete = response.Ok && ProjectionJson.IsTrue(r, "complete"),
            ImpactDigest = ProjectionJson.Text(r, "impact_digest"),
            IsIncomplete = ProjectionJson.IsFalse(r, "complete"),
            Issues = ParseIssues(r),
        };
    }

    public static ProjectionWriteView? Write(CoreResponse response)
    {
        var root = ProjectionJson.Root(response);
        if (root is not { } r) return null;
        return new ProjectionWriteView
        {
            ChangedCount = ProjectionJson.ArrayCount(r, "changed"),
            Untouched = ProjectionJson.Text(r, "untouched"),
            ProjectionDigest = ProjectionJson.Text(r, "projection_digest"),
            Already = ProjectionJson.IsTrue(r, "already"),
        };
    }

    private static ProjectionListItemView ParseListItem(JsonElement p) => new()
    {
        Id = ProjectionJson.Text(p, "id"),
        Title = ProjectionJson.Text(p, "title"),
        State = ProjectionJson.Text(p, "state"),
        Affected = ProjectionJson.Text(p, "affected"),
        Fresh = ProjectionJson.Text(p, "fresh"),
        PlacementCount = ProjectionJson.Text(p, "placement_count"),
        ProjectionDigest = ProjectionJson.Text(p, "projection_digest"),
    };

    private static ProjectionSourceView ParseSource(JsonElement s) => new()
    {
        Id = ProjectionJson.Text(s, "id"),
        Kind = ProjectionJson.Text(s, "kind"),
        Ref = ProjectionJson.Text(s, "ref"),
        RecordedDigest = ProjectionJson.Text(s, "recorded_digest"),
        CurrentDigest = ProjectionJson.Text(s, "current_digest"),
        State = ProjectionJson.Text(s, "state"),
        LinkPath = ProjectionJson.Object(s, "link") is { } link ? ProjectionJson.Text(link, "path") : "",
    };

    private static ProjectionPlacementView ParsePlacement(JsonElement p)
    {
        var tweak = ProjectionJson.Object(p, "tweak");
        return new ProjectionPlacementView
        {
            Id = ProjectionJson.Text(p, "id"),
            State = ProjectionJson.Text(p, "state"),
            Form = ProjectionJson.Text(p, "form"),
            UnitId = ProjectionJson.Text(p, "unit_id"),
            Path = ProjectionJson.Text(p, "path"),
            SourceId = ProjectionJson.Text(p, "source_id"),
            SourceDigest = ProjectionJson.Text(p, "source_digest"),
            RenderDigest = ProjectionJson.Text(p, "render_digest"),
            Rendered = ProjectionJson.Text(p, "rendered"),
            SourceVersion = ProjectionJson.Text(p, "source_version"),
            TweakDigest = ProjectionJson.Text(p, "tweak_digest"),
            HasTweak = tweak is not null,
            TweakText = tweak is { } t ? ProjectionJson.Compact(t) : "null",
        };
    }

    private static List<ProjectionIssueView> ParseIssues(JsonElement root)
    {
        var issues = new List<ProjectionIssueView>();
        foreach (var item in ProjectionJson.AnyItems(root, "issues"))
            issues.Add(new ProjectionIssueView
            {
                Code = ProjectionJson.Text(item, "code"),
                Path = ProjectionJson.Text(item, "path"),
                Message = ProjectionJson.Text(item, "message"),
                Fix = ProjectionJson.Text(item, "fix"),
            });
        return issues;
    }

    private static ProjectionImpactAffectedView ParseAffected(JsonElement a) => new()
    {
        PlacementId = ProjectionJson.Text(a, "placement_id"),
        Form = ProjectionJson.Text(a, "form"),
        UnitId = ProjectionJson.Text(a, "unit_id"),
        Path = ProjectionJson.Text(a, "path"),
        SourceId = ProjectionJson.Text(a, "source_id"),
        Tweaked = ProjectionJson.IsTrue(a, "tweaked"),
        OldDigest = ProjectionJson.Text(a, "old_digest"),
        NewDigest = ProjectionJson.Text(a, "new_digest"),
        OldRenderDigest = ProjectionJson.Text(a, "old_render_digest"),
        NewRenderDigest = ProjectionJson.Text(a, "new_render_digest"),
    };

    private static ProjectionImpactSummaryView ParseSummary(JsonElement s) => new()
    {
        Affected = ProjectionJson.Text(s, "affected"),
        Fresh = ProjectionJson.Text(s, "fresh"),
        TweakedAffected = ProjectionJson.Text(s, "tweaked_affected"),
    };

    private static ProjectionChangedSourceView ParseChangedSource(JsonElement c) => new()
    {
        Id = ProjectionJson.Text(c, "id"),
        OldDigest = ProjectionJson.Text(c, "old_digest"),
        NewDigest = ProjectionJson.Text(c, "new_digest"),
    };
}

