namespace NFStudio.App.Core.Domain.ProjectionSpec;

/// <summary>A-02：ProjectionSpecPage 读面的 typed view（只承载核心返回值，不复算 schema/digest/校验/模板规则）。
/// 文本字段保留旧 PageUi.S 的取值形态：缺键/null 为空串，字符串取原文，其它 JSON 值取紧凑文本。</summary>
public sealed record ProjectionSpecIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record ProjectionSpecSourceView
{
    public string Kind { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed record ProjectionSpecItemView
{
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string Title { get; init; } = "";
    /// <summary>旧 valid 的 GetValue&lt;bool&gt;()：仅 JSON true 为真（缺失/null/false 为假）。</summary>
    public bool Valid { get; init; }
    public string RulesCount { get; init; } = "";
    public string SpecDigest { get; init; } = "";
    /// <summary>旧 o["source"] as 对象 的 S 文本；source 缺失或非对象时为空源。</summary>
    public ProjectionSpecSourceView Source { get; init; } = new();
}

public sealed record ProjectionSpecInvalidView
{
    public string Id { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record ProjectionSpecListView
{
    public string Count { get; init; } = "";
    public string InvalidCount { get; init; } = "";
    public IReadOnlyList<ProjectionSpecItemView> Specs { get; init; } = Array.Empty<ProjectionSpecItemView>();
    public IReadOnlyList<ProjectionSpecInvalidView> Invalid { get; init; } = Array.Empty<ProjectionSpecInvalidView>();
}

public sealed record ProjectionSpecPlacementView
{
    public string Id { get; init; } = "";
    public string Form { get; init; } = "";
    public string UnitId { get; init; } = "";
    public string Path { get; init; } = "";
    public string Rendered { get; init; } = "";
    public string RenderDigest { get; init; } = "";
    public string RuleId { get; init; } = "";
    public string Template { get; init; } = "";
}

public sealed record ProjectionSpecDetailView
{
    /// <summary>旧 spec.ToJsonString()：spec 对象的紧凑 JSON 文本（原样回填声明编辑器）。</summary>
    public string SpecText { get; init; } = "";
    public string SpecId { get; init; } = "";
    public string SpecVersion { get; init; } = "";
    public string SpecDigest { get; init; } = "";
    public string DeclaredSpecDigest { get; init; } = "";
    public bool Valid { get; init; }
    public IReadOnlyList<ProjectionSpecIssueView> Issues { get; init; } = Array.Empty<ProjectionSpecIssueView>();
}

public sealed record ProjectionSpecValidationView
{
    public string SpecId { get; init; } = "";
    public string SpecVersion { get; init; } = "";
    public string SpecDigest { get; init; } = "";
    public string DeclaredSpecDigest { get; init; } = "";
    public string RulesCount { get; init; } = "";
    public string IndexBase { get; init; } = "";
    /// <summary>旧 valid 的 GetValue&lt;bool&gt;() == true：仅 JSON true 为真。</summary>
    public bool Valid { get; init; }
    public string ErrorCount { get; init; } = "";
    public IReadOnlyList<ProjectionSpecIssueView> Issues { get; init; } = Array.Empty<ProjectionSpecIssueView>();
}

public sealed record ProjectionSpecPreviewView
{
    public string SpecDigest { get; init; } = "";
    public string GraphId { get; init; } = "";
    public string GraphDigest { get; init; } = "";
    public string PreviewDigest { get; init; } = "";
    public string PlacementCount { get; init; } = "";
    public string Writes { get; init; } = "";
    /// <summary>旧 valid 的 GetValue&lt;bool&gt;() == true：仅 JSON true 为真。</summary>
    public bool Valid { get; init; }
    public string ErrorCount { get; init; } = "";
    public IReadOnlyList<ProjectionSpecIssueView> Issues { get; init; } = Array.Empty<ProjectionSpecIssueView>();
    public IReadOnlyList<ProjectionSpecPlacementView> Placements { get; init; } = Array.Empty<ProjectionSpecPlacementView>();
}

public sealed record ProjectionSpecApplyView
{
    public string GraphId { get; init; } = "";
    public string ProjectionDigest { get; init; } = "";
    public string GraphDigest { get; init; } = "";
    public string PreviewDigest { get; init; } = "";
    public string SpecDigest { get; init; } = "";
    public string Path { get; init; } = "";
    /// <summary>旧 already 的 GetValue&lt;bool&gt;() == true：仅 JSON true 为真。</summary>
    public bool Already { get; init; }
    public string PlacementCount { get; init; } = "";
    /// <summary>旧 graph?["placements"] as 数组：graph 缺失/非对象或 placements 非数组时为空。</summary>
    public IReadOnlyList<ProjectionSpecPlacementView> Placements { get; init; } = Array.Empty<ProjectionSpecPlacementView>();
}
