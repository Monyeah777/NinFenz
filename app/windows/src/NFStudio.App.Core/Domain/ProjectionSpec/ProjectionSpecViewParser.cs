using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.ProjectionSpec;

/// <summary>A-02：ProjectionSpecService 的 CoreResponse -> typed view 的唯一边界。
/// 顶层 result 不是 JSON 对象返回 null，由页面沿用旧 Err；字段级读取与旧页的 S / as 对象 / is 数组 容错语义一致，
/// issues/specs/invalid/placements 只收对象条目。不重算 schema/digest/规则/模板渲染。</summary>
public static class ProjectionSpecViewParser
{
    public static ProjectionSpecListView? Listing(CoreResponse response)
    {
        var root = ProjectionSpecJson.Root(response);
        if (root is not { } r) return null;
        var specs = new List<ProjectionSpecItemView>();
        foreach (var item in ProjectionSpecJson.ObjectItems(r, "specs"))
            specs.Add(ParseItem(item));
        var invalid = new List<ProjectionSpecInvalidView>();
        foreach (var item in ProjectionSpecJson.ObjectItems(r, "invalid"))
            invalid.Add(new ProjectionSpecInvalidView
            {
                Id = ProjectionSpecJson.Text(item, "id"),
                Code = ProjectionSpecJson.Text(item, "code"),
                Message = ProjectionSpecJson.Text(item, "message"),
                Fix = ProjectionSpecJson.Text(item, "fix"),
            });
        return new ProjectionSpecListView
        {
            Count = ProjectionSpecJson.Text(r, "count"),
            InvalidCount = ProjectionSpecJson.Text(r, "invalid_count"),
            Specs = specs,
            Invalid = invalid,
        };
    }

    public static ProjectionSpecDetailView? Detail(CoreResponse response)
    {
        var root = ProjectionSpecJson.Root(response);
        if (root is not { } r) return null;
        if (ProjectionSpecJson.Object(r, "spec") is not { } spec) return null;
        return new ProjectionSpecDetailView
        {
            SpecText = ProjectionSpecJson.Compact(spec),
            SpecId = ProjectionSpecJson.Text(r, "spec_id"),
            SpecVersion = ProjectionSpecJson.Text(r, "spec_version"),
            SpecDigest = ProjectionSpecJson.Text(r, "spec_digest"),
            DeclaredSpecDigest = ProjectionSpecJson.Text(r, "declared_spec_digest"),
            Valid = ProjectionSpecJson.IsTrue(r, "valid"),
            Issues = ParseIssues(r),
        };
    }

    public static ProjectionSpecValidationView? Validation(CoreResponse response)
    {
        var root = ProjectionSpecJson.Root(response);
        if (root is not { } r) return null;
        return new ProjectionSpecValidationView
        {
            SpecId = ProjectionSpecJson.Text(r, "spec_id"),
            SpecVersion = ProjectionSpecJson.Text(r, "spec_version"),
            SpecDigest = ProjectionSpecJson.Text(r, "spec_digest"),
            DeclaredSpecDigest = ProjectionSpecJson.Text(r, "declared_spec_digest"),
            RulesCount = ProjectionSpecJson.Text(r, "rules_count"),
            IndexBase = ProjectionSpecJson.Text(r, "index_base"),
            Valid = ProjectionSpecJson.IsTrue(r, "valid"),
            ErrorCount = ProjectionSpecJson.Text(r, "error_count"),
            Issues = ParseIssues(r),
        };
    }

    public static ProjectionSpecPreviewView? Preview(CoreResponse response)
    {
        var root = ProjectionSpecJson.Root(response);
        if (root is not { } r) return null;
        return new ProjectionSpecPreviewView
        {
            SpecDigest = ProjectionSpecJson.Text(r, "spec_digest"),
            GraphId = ProjectionSpecJson.Text(r, "graph_id"),
            GraphDigest = ProjectionSpecJson.Text(r, "graph_digest"),
            PreviewDigest = ProjectionSpecJson.Text(r, "preview_digest"),
            PlacementCount = ProjectionSpecJson.Text(r, "placement_count"),
            Writes = ProjectionSpecJson.Text(r, "writes"),
            Valid = ProjectionSpecJson.IsTrue(r, "valid"),
            ErrorCount = ProjectionSpecJson.Text(r, "error_count"),
            Issues = ParseIssues(r),
            Placements = ParsePlacements(r),
        };
    }

    public static ProjectionSpecApplyView? Apply(CoreResponse response)
    {
        var root = ProjectionSpecJson.Root(response);
        if (root is not { } r) return null;
        return new ProjectionSpecApplyView
        {
            GraphId = ProjectionSpecJson.Text(r, "graph_id"),
            ProjectionDigest = ProjectionSpecJson.Text(r, "projection_digest"),
            GraphDigest = ProjectionSpecJson.Text(r, "graph_digest"),
            PreviewDigest = ProjectionSpecJson.Text(r, "preview_digest"),
            SpecDigest = ProjectionSpecJson.Text(r, "spec_digest"),
            Path = ProjectionSpecJson.Text(r, "path"),
            Already = ProjectionSpecJson.IsTrue(r, "already"),
            PlacementCount = ProjectionSpecJson.Text(r, "placement_count"),
            Placements = ProjectionSpecJson.Object(r, "graph") is { } graph
                ? ParsePlacements(graph)
                : new List<ProjectionSpecPlacementView>(),
        };
    }

    private static ProjectionSpecItemView ParseItem(JsonElement p) => new()
    {
        Id = ProjectionSpecJson.Text(p, "id"),
        Version = ProjectionSpecJson.Text(p, "version"),
        Title = ProjectionSpecJson.Text(p, "title"),
        Valid = ProjectionSpecJson.IsTrue(p, "valid"),
        RulesCount = ProjectionSpecJson.Text(p, "rules_count"),
        SpecDigest = ProjectionSpecJson.Text(p, "spec_digest"),
        Source = ProjectionSpecJson.Object(p, "source") is { } src
            ? new ProjectionSpecSourceView
            {
                Kind = ProjectionSpecJson.Text(src, "kind"),
                Path = ProjectionSpecJson.Text(src, "path"),
            }
            : new ProjectionSpecSourceView(),
    };

    private static List<ProjectionSpecIssueView> ParseIssues(JsonElement root)
    {
        var issues = new List<ProjectionSpecIssueView>();
        foreach (var item in ProjectionSpecJson.ObjectItems(root, "issues"))
            issues.Add(new ProjectionSpecIssueView
            {
                Code = ProjectionSpecJson.Text(item, "code"),
                Path = ProjectionSpecJson.Text(item, "path"),
                Message = ProjectionSpecJson.Text(item, "message"),
                Fix = ProjectionSpecJson.Text(item, "fix"),
            });
        return issues;
    }

    private static List<ProjectionSpecPlacementView> ParsePlacements(JsonElement root)
    {
        var placements = new List<ProjectionSpecPlacementView>();
        foreach (var item in ProjectionSpecJson.ObjectItems(root, "placements"))
            placements.Add(new ProjectionSpecPlacementView
            {
                Id = ProjectionSpecJson.Text(item, "id"),
                Form = ProjectionSpecJson.Text(item, "form"),
                UnitId = ProjectionSpecJson.Text(item, "unit_id"),
                Path = ProjectionSpecJson.Text(item, "path"),
                Rendered = ProjectionSpecJson.Text(item, "rendered"),
                RenderDigest = ProjectionSpecJson.Text(item, "render_digest"),
                RuleId = ProjectionSpecJson.Text(item, "rule_id"),
                Template = ProjectionSpecJson.Text(item, "template"),
            });
        return placements;
    }
}
