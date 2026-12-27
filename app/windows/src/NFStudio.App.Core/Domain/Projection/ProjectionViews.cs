namespace NFStudio.App.Core.Domain.Projection;

/// <summary>A-02：ProjectionPage 读/展示路径的 typed view（只承载核心返回值，不复算 digest/状态）。
/// 文本字段保留旧 PageUi.S 的取值形态：缺键/null 为空串，字符串取原文，其它 JSON 值取紧凑文本。</summary>
public sealed record ProjectionListView
{
    public string Count { get; init; } = "";
    public IReadOnlyList<ProjectionListItemView> Projections { get; init; } = Array.Empty<ProjectionListItemView>();
}

public sealed record ProjectionListItemView
{
    public string Id { get; init; } = "";
    public string Title { get; init; } = "";
    public string State { get; init; } = "";
    public string Affected { get; init; } = "";
    public string Fresh { get; init; } = "";
    public string PlacementCount { get; init; } = "";
    public string ProjectionDigest { get; init; } = "";
}

public sealed record ProjectionSourceView
{
    public string Id { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Ref { get; init; } = "";
    public string RecordedDigest { get; init; } = "";
    public string CurrentDigest { get; init; } = "";
    public string State { get; init; } = "";
    /// <summary>旧 ((o["link"] as 对象)?["path"]) 的 S 文本；link 缺失或非对象为空串。</summary>
    public string LinkPath { get; init; } = "";
}

public sealed record ProjectionPlacementView
{
    public string Id { get; init; } = "";
    public string State { get; init; } = "";
    public string Form { get; init; } = "";
    public string UnitId { get; init; } = "";
    public string Path { get; init; } = "";
    public string SourceId { get; init; } = "";
    public string SourceDigest { get; init; } = "";
    public string RenderDigest { get; init; } = "";
    public string Rendered { get; init; } = "";
    public string SourceVersion { get; init; } = "";
    public string TweakDigest { get; init; } = "";
    /// <summary>旧 tweak 值为对象：决定列表行的 tweaked=true/false 与详情的对象文本。</summary>
    public bool HasTweak { get; init; }
    /// <summary>旧 tweak 对象取 ToJsonString()，否则文本 "null"。</summary>
    public string TweakText { get; init; } = "null";
}

public sealed record ProjectionIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record ProjectionDetailView
{
    public string ProjectionDigest { get; init; } = "";
    public string State { get; init; } = "";
    public string Fresh { get; init; } = "";
    public string Affected { get; init; } = "";
    /// <summary>旧 historical 的 GetValue&lt;bool&gt;() == true：仅 JSON true 为真。</summary>
    public bool Historical { get; init; }
    public IReadOnlyList<ProjectionSourceView> Sources { get; init; } = Array.Empty<ProjectionSourceView>();
    public IReadOnlyList<ProjectionPlacementView> Placements { get; init; } = Array.Empty<ProjectionPlacementView>();
    /// <summary>旧 issues 数组的原始长度语义：非数组为空，数组逐项保留（null/非对象也会形成文本行）。</summary>
    public IReadOnlyList<ProjectionIssueView> Issues { get; init; } = Array.Empty<ProjectionIssueView>();
}

public sealed record ProjectionImpactSummaryView
{
    public string Affected { get; init; } = "";
    public string Fresh { get; init; } = "";
    public string TweakedAffected { get; init; } = "";
}

public sealed record ProjectionImpactAffectedView
{
    public string PlacementId { get; init; } = "";
    public string Form { get; init; } = "";
    public string UnitId { get; init; } = "";
    public string Path { get; init; } = "";
    public string SourceId { get; init; } = "";
    /// <summary>旧 tweaked 的 GetValue&lt;bool&gt;() == true：仅 JSON true 为真。</summary>
    public bool Tweaked { get; init; }
    public string OldDigest { get; init; } = "";
    public string NewDigest { get; init; } = "";
    public string OldRenderDigest { get; init; } = "";
    public string NewRenderDigest { get; init; } = "";
}

public sealed record ProjectionChangedSourceView
{
    public string Id { get; init; } = "";
    public string OldDigest { get; init; } = "";
    public string NewDigest { get; init; } = "";
}

public sealed record ProjectionImpactView
{
    public string GraphId { get; init; } = "";
    public string GraphDigest { get; init; } = "";
    public bool ConfirmedComplete { get; init; }
    public IReadOnlyList<ProjectionImpactAffectedView> Affected { get; init; } = Array.Empty<ProjectionImpactAffectedView>();
    public ProjectionImpactSummaryView Summary { get; init; } = new();
    public IReadOnlyList<ProjectionChangedSourceView> ChangedSources { get; init; } = Array.Empty<ProjectionChangedSourceView>();
    public string ImpactDigest { get; init; } = "";
    /// <summary>旧 complete 的 GetValue&lt;bool&gt;() == false：仅 JSON false 才标 INCOMPLETE。</summary>
    public bool IsIncomplete { get; init; }
    public IReadOnlyList<ProjectionIssueView> Issues { get; init; } = Array.Empty<ProjectionIssueView>();
}

public sealed record ProjectionWriteView
{
    /// <summary>旧 (changed as 数组)?.Count ?? 0：原始数组长度（含非对象项）。</summary>
    public int ChangedCount { get; init; }
    public string Untouched { get; init; } = "";
    public string ProjectionDigest { get; init; } = "";
    public bool Already { get; init; }
}

