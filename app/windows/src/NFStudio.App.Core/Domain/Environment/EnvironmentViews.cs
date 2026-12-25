namespace NFStudio.App.Core.Domain.Environment;

/// <summary>A-02：EnvironmentPage 读/展示路径的 typed view（只承载核心返回值，不复算 digest/差异/归类）。
/// 文本字段保留旧 PageUi.S 的取值形态：缺键/null 为空串，字符串取原文，其它 JSON 值取紧凑文本。</summary>
public sealed record EnvironmentFontEntry
{
    public string Name { get; init; } = "";
    public string Source { get; init; } = "";
}

public sealed record EnvironmentFingerprintView
{
    public string Id { get; init; } = "";
    public string EnvironmentDigest { get; init; } = "";
    public string CapturedAt { get; init; } = "";
    public string Schema { get; init; } = "";
    public string OsFamily { get; init; } = "";
    public string OsVersion { get; init; } = "";
    public string Arch { get; init; } = "";
    public string RuntimeCore { get; init; } = "";
    public string Locale { get; init; } = "";
    public string LocaleSource { get; init; } = "";
    public string Timezone { get; init; } = "";
    public string TimezoneSource { get; init; } = "";
    public string OverrideLocale { get; init; } = "";
    public string OverrideTimezone { get; init; } = "";
    public string OverrideSource { get; init; } = "";
    public string FontsAvailable { get; init; } = "";
    public string FontsReturned { get; init; } = "";
    public string FontsTotal { get; init; } = "";
    public string FontsLimit { get; init; } = "";
    public string FontsTruncated { get; init; } = "";
    public string FontsSource { get; init; } = "";
    public string FontsReason { get; init; } = "";
    public IReadOnlyList<EnvironmentFontEntry> Fonts { get; init; } = Array.Empty<EnvironmentFontEntry>();

    /// <summary>核心返回原文；只有 VM 回传 environment-diff / environment-save 时用它原样还原对象。</summary>
    internal string RawJson { get; init; } = "";
}

public sealed record EnvironmentDiffField
{
    public string State { get; init; } = "";
    public string Field { get; init; } = "";
    public string Old { get; init; } = "";
    public string New { get; init; } = "";
}

public sealed record EnvironmentDiffSummary
{
    public string Total { get; init; } = "";
    public string Equal { get; init; } = "";
    public string Diff { get; init; } = "";
    public string State { get; init; } = "";
    public string ChangedFields { get; init; } = "";
    public string EffectiveChangedFields { get; init; } = "";
}

public sealed record EnvironmentDiffView
{
    public string Id { get; init; } = "";
    public string Equal { get; init; } = "";
    public bool IsEqual { get; init; }
    public string DiffDigest { get; init; } = "";
    public string OldId { get; init; } = "";
    public string NewId { get; init; } = "";
    public IReadOnlyList<EnvironmentDiffField> Fields { get; init; } = Array.Empty<EnvironmentDiffField>();
    public IReadOnlyList<string> FontsAdded { get; init; } = Array.Empty<string>();
    public IReadOnlyList<string> FontsRemoved { get; init; } = Array.Empty<string>();
    public IReadOnlyList<string> FontsChanged { get; init; } = Array.Empty<string>();
    public EnvironmentDiffSummary? Summary { get; init; }
}

public sealed record EnvironmentSnapshotRow
{
    public string Id { get; init; } = "";
    public string Valid { get; init; } = "";
    public string IssuesCount { get; init; } = "";
    public string Os { get; init; } = "";
    public string Arch { get; init; } = "";
    public string Core { get; init; } = "";
    public string Locale { get; init; } = "";
    public string Timezone { get; init; } = "";
    public string FontsCount { get; init; } = "";
    public string EnvironmentDigest { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed record EnvironmentRunRow
{
    public string RunId { get; init; } = "";
    public string RunDir { get; init; } = "";
    public string HasEnvironment { get; init; } = "";
    public string Valid { get; init; } = "";
    public string EnvironmentId { get; init; } = "";
    public string EnvironmentDigest { get; init; } = "";
}

public sealed record EnvironmentInvalidRow
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
}

public sealed record EnvironmentListView
{
    public string Root { get; init; } = "";
    public string Count { get; init; } = "";
    public string RunsCount { get; init; } = "";
    public IReadOnlyList<EnvironmentSnapshotRow> Snapshots { get; init; } = Array.Empty<EnvironmentSnapshotRow>();
    public IReadOnlyList<EnvironmentRunRow> Runs { get; init; } = Array.Empty<EnvironmentRunRow>();
    public IReadOnlyList<EnvironmentInvalidRow> Invalid { get; init; } = Array.Empty<EnvironmentInvalidRow>();
}

public sealed record EnvironmentSaveView
{
    public string Path { get; init; } = "";
    public string Already { get; init; } = "";
    public string EnvironmentDigest { get; init; } = "";
}

/// <summary>rebuild 报告里 environment.diff.fields 存在（且是数组）时的视图；SummaryText 是旧 S(diff["summary"]) 的文本。</summary>
public sealed record EnvironmentRebuildDiff
{
    public IReadOnlyList<EnvironmentDiffField> Fields { get; init; } = Array.Empty<EnvironmentDiffField>();
    public string DiffDigest { get; init; } = "";
    public string SummaryText { get; init; } = "";
}

public sealed record EnvironmentRebuildEnvironment
{
    public string Comparison { get; init; } = "";
    public string EffectiveChangedFields { get; init; } = "";
    public string Reason { get; init; } = "";
    public EnvironmentFingerprintView? Baseline { get; init; }
    public EnvironmentFingerprintView? Rebuild { get; init; }
    public EnvironmentRebuildDiff? Diff { get; init; }
}

public sealed record EnvironmentBlockerView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record EnvironmentRebuildView
{
    public string Id { get; init; } = "";
    public string Classification { get; init; } = "";
    public string Verdict { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public EnvironmentRebuildEnvironment? Environment { get; init; }
    public IReadOnlyList<EnvironmentBlockerView> Blockers { get; init; } = Array.Empty<EnvironmentBlockerView>();
}
