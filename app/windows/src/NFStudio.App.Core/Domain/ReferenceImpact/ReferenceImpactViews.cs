namespace NFStudio.App.Core.Domain.ReferenceImpact;

/// <summary>A-02：ReferenceImpactPage 的 typed 读面（旧页面 S(...) 文本语义：缺失/null 为空，非字符串取紧凑 JSON 文本）。</summary>
public sealed class ReferenceImpactReportView
{
    public string TargetKind { get; init; } = "";
    public string TargetId { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public ReferenceImpactSummaryView Summary { get; init; } = new();
    public ReferenceImpactIndexView Index { get; init; } = new();
    public ReferenceImpactCoverageView Coverage { get; init; } = new();
    public List<ReferenceImpactAffectedView> Affected { get; init; } = new();
    /// <summary>旧页 "总 " 用原始数组长度（含非 object 杂项）。</summary>
    public int AffectedTotal { get; init; }
    public List<ReferenceImpactUnresolvedView> Unresolved { get; init; } = new();
}

public sealed class ReferenceImpactSummaryView
{
    public string AffectedObjects { get; init; } = "";
    public string Locations { get; init; } = "";
    public string Unresolved { get; init; } = "";
    public string PossibleMissing { get; init; } = "";
    public List<KeyValuePair<string, string>> ByKind { get; init; } = new();
}

public sealed class ReferenceImpactIndexView
{
    public string IndexDigest { get; init; } = "";
    public string FilesScanned { get; init; } = "";
    public string ObjectsScanned { get; init; } = "";
    public string EdgesScanned { get; init; } = "";
}

public sealed class ReferenceImpactCoverageView
{
    public string Scope { get; init; } = "";
    public string Complete { get; init; } = "";
    public List<KeyValuePair<string, string>> ScannedByKind { get; init; } = new();
    public List<string> NotScannedKinds { get; init; } = new();
    public int FailureCount { get; init; }
    public int UnsupportedShapeCount { get; init; }
    public int WarningCount { get; init; }
}

public sealed class ReferenceImpactUnresolvedView
{
    public string SourceKind { get; init; } = "";
    public string SourceId { get; init; } = "";
    public string Path { get; init; } = "";
    public string Reason { get; init; } = "";
    public string PossibleMissing { get; init; } = "";
    public string Raw { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed class ReferenceImpactAffectedView
{
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Revision { get; init; } = "";
    /// <summary>旧页 "revision is null ? "" : "@r" + S(revision)"：缺省或 JSON null 为 false；空串也算有。</summary>
    public bool HasRevision { get; init; }
    public string State { get; init; } = "";
    public string LocationsCount { get; init; } = "";
    public string Address { get; init; } = "";
    public string Locator { get; init; } = "";
    public string SourceFile { get; init; } = "";
    public List<ReferenceImpactLocationView> Locations { get; init; } = new();
    public bool HasTransitiveLocation { get; init; }
}

public sealed class ReferenceImpactLocationView
{
    public string Path { get; init; } = "";
    public string Via { get; init; } = "";
    public string Relation { get; init; } = "";
    public string JsonPointer { get; init; } = "";
    public string Locator { get; init; } = "";
    public string Value { get; init; } = "";
    public string SourceDigest { get; init; } = "";
    public string EvidenceDigest { get; init; } = "";
    public ReferenceImpactThroughView? Through { get; init; }
}

public sealed class ReferenceImpactThroughView
{
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
}

/// <summary>reference-impact-locate 的结果视图（旧页用 Truth(ok) 分支）。</summary>
public sealed class ReferenceImpactLocateView
{
    public bool Ok { get; init; }
    public string SourceKind { get; init; } = "";
    public string SourceId { get; init; } = "";
    public string File { get; init; } = "";
    public string JsonPointer { get; init; } = "";
    public string ValueDigest { get; init; } = "";
    public string Address { get; init; } = "";
    public string Value { get; init; } = "";
    public List<ReferenceImpactIssueView> Issues { get; init; } = new();
    /// <summary>旧页只取 issues[0]，且必须是 object 才读 code/message/fix。</summary>
    public ReferenceImpactIssueView? FirstIssue { get; init; }
}

public sealed class ReferenceImpactIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>reference-impact-save 的结果视图。</summary>
public sealed class ReferenceImpactSaveView
{
    public string ReportId { get; init; } = "";
    public ReferenceImpactSavedView? Saved { get; init; }
    public string AlreadySaved { get; init; } = "";
    public string ReportDigest { get; init; } = "";
}

public sealed class ReferenceImpactSavedView
{
    public string Path { get; init; } = "";
    public string Bytes { get; init; } = "";
    public string Sha256 { get; init; } = "";
}

/// <summary>reference-impact-verify 的结果视图；Current 只在 schema=nf-reference-impact/1 时给出（旧页 ApplyReport 的条件）。</summary>
public sealed class ReferenceImpactVerifyView
{
    public string Verdict { get; init; } = "";
    public string Ok { get; init; } = "";
    public string DigestMatch { get; init; } = "";
    public string Stale { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public string ComputedReportDigest { get; init; } = "";
    public string SavedIndexDigest { get; init; } = "";
    public string CurrentIndexDigest { get; init; } = "";
    public List<ReferenceImpactIssueView> Issues { get; init; } = new();
    public ReferenceImpactReportView? Current { get; init; }
    /// <summary>旧页 Truth(v["stale"]) 的布尔判读（JSON true 或字符串 "true"）。</summary>
    public bool StaleTruth { get; init; }
}
