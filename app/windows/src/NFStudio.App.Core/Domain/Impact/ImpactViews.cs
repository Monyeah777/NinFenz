namespace NFStudio.App.Core.Domain.Impact;

/// <summary>A-02：ImpactPage 的 typed 读面（旧页面 S(...) 文本语义：缺失/null 为空，非字符串取紧凑 JSON 文本）。
/// JSON 数组/对象在文本字段里保留旧 ToJsonString() 的紧凑文本，默认值与旧页面的 ?? 回退一致。</summary>
public sealed class ImpactReportView
{
    public string Schema { get; init; } = "";
    public string Id { get; init; } = "";
    public string Mode { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public string Complete { get; init; } = "";
    public ImpactSummaryView Summary { get; init; } = new();
    public string UnaffectedCount { get; init; } = "";
    public List<ImpactAffectedView> Affected { get; init; } = new();
    public List<ImpactRebuildPlanItemView> RebuildPlan { get; init; } = new();
    public List<ImpactWarningView> Warnings { get; init; } = new();
    public List<ImpactWarningView> Blockers { get; init; } = new();
}

public sealed class ImpactSummaryView
{
    public string Affected { get; init; } = "";
    public string Evaluated { get; init; } = "";
    public string EvaluatedLeafAffected { get; init; } = "";
    /// <summary>旧页 summary.by_kind?.ToJsonString() ?? "{}"。</summary>
    public string ByKind { get; init; } = "{}";
    /// <summary>旧页 summary.by_form?.ToJsonString() ?? "{}"。</summary>
    public string ByForm { get; init; } = "{}";
}

public sealed class ImpactArtifactView
{
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Digest { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed class ImpactAffectedView
{
    public string Kind { get; init; } = "";
    public string Form { get; init; } = "";
    /// <summary>旧页 form 为空 → "none"（只用于清单行；Detail 仍用原始 Form）。</summary>
    public string DisplayForm => Form.Length == 0 ? "none" : Form;
    public string Path { get; init; } = "";
    public string Id { get; init; } = "";
    public string UnitId { get; init; } = "";
    public string SourceId { get; init; } = "";
    public string OldDigest { get; init; } = "";
    public string NewDigest { get; init; } = "";
    public string NewDigestState { get; init; } = "";
    public string Reason { get; init; } = "";
    public string RebuildOp { get; init; } = "";
    public string Locator { get; init; } = "";
    public ImpactArtifactView Artifact { get; init; } = new();
}

public sealed class ImpactRebuildPlanItemView
{
    public string Order { get; init; } = "";
    public string RebuildOp { get; init; } = "";
    public ImpactArtifactView Artifact { get; init; } = new();
    public string Auto { get; init; } = "";
    /// <summary>旧页 rebuild_plan[].affected_ids?.ToJsonString() ?? "[]"。</summary>
    public string AffectedIds { get; init; } = "[]";
    public string ExpectedDigest { get; init; } = "";
}

public sealed class ImpactWarningView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>impact-apply 的结果视图（nf-impact-rebuild-result/1）。</summary>
public sealed class ImpactApplyView
{
    public string Id { get; init; } = "";
    public string Applied { get; init; } = "";
    public string ReportId { get; init; } = "";
    public string ResultDigest { get; init; } = "";
    /// <summary>旧页 changed_artifacts?.ToJsonString() ?? "[]"。</summary>
    public string ChangedArtifacts { get; init; } = "[]";
    public string UntouchedCount { get; init; } = "";
    public List<ImpactApplyOpView> Ops { get; init; } = new();
    /// <summary>旧页只在 not_executed 是 JSON array 时才追加该行。</summary>
    public bool HasNotExecutedArray { get; init; }
    public string NotExecuted { get; init; } = "[]";
    public ImpactReanalysisView? Reanalysis { get; init; }
}

public sealed class ImpactApplyOpView
{
    public string RebuildOp { get; init; } = "";
    public ImpactArtifactView Artifact { get; init; } = new();
    public string Already { get; init; } = "";
    public string ChangedCount { get; init; } = "";
    /// <summary>旧页 changed_ids?.ToJsonString() ?? "[]"。</summary>
    public string ChangedIds { get; init; } = "[]";
    public string Untouched { get; init; } = "";
    public string DigestBefore { get; init; } = "";
    public string DigestAfter { get; init; } = "";
}

public sealed class ImpactReanalysisView
{
    public string Affected { get; init; } = "";
    public string Complete { get; init; } = "";
    /// <summary>旧页 reanalysis.by_kind?.ToJsonString() ?? "{}"。</summary>
    public string ByKind { get; init; } = "{}";
    public string ReportDigest { get; init; } = "";
}

/// <summary>impact-report-verify 的结果视图。</summary>
public sealed class ImpactVerifyView
{
    public string ReportId { get; init; } = "";
    public string Ok { get; init; } = "";
    public string Valid { get; init; } = "";
    public string Stale { get; init; } = "";
    public string DigestMatch { get; init; } = "";
    public string IdMatch { get; init; } = "";
    public string SchemaOk { get; init; } = "";
    public string SnapshotChecked { get; init; } = "";
    public string SnapshotMatches { get; init; } = "";
    public string CurrentSnapshotDigest { get; init; } = "";
    public string VerifyDigest { get; init; } = "";
    /// <summary>旧页 issues?.ToJsonString() ?? "[]"。</summary>
    public string Issues { get; init; } = "[]";
    /// <summary>旧页 Truth(v["stale"]) 的布尔判读（JSON true 或字符串 "true"）。</summary>
    public bool StaleTruth { get; init; }
}

/// <summary>impact-report-list 的结果视图。</summary>
public sealed class ImpactListView
{
    public string Count { get; init; } = "";
    /// <summary>旧页 invalid?.ToJsonString() ?? "[]"。</summary>
    public string Invalid { get; init; } = "[]";
    /// <summary>旧页对 invalid 数组取原始长度，否则为 0。</summary>
    public string InvalidCountText { get; init; } = "0";
    public List<ImpactReportRowView> Reports { get; init; } = new();
}

public sealed class ImpactReportRowView
{
    public string Id { get; init; } = "";
    public string Mode { get; init; } = "";
    public string Valid { get; init; } = "";
    public string Affected { get; init; } = "";
    public string Complete { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public string Path { get; init; } = "";
}

/// <summary>impact-report-save 的结果视图。</summary>
public sealed class ImpactSaveView
{
    public string ReportId { get; init; } = "";
    public string Saved { get; init; } = "";
    public string Already { get; init; } = "";
    public string Path { get; init; } = "";
    public string ReportDigest { get; init; } = "";
}
