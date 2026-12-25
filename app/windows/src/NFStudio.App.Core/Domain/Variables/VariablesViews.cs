namespace NFStudio.App.Core.Domain.Variables;

/// <summary>A-02：VariablesPage 读/展示路径的 typed view（只承载核心返回值，不复算 digest/值/审计结论）。
/// 文本字段保留旧 PageUi.S 的取值形态：缺键/null 为空串，字符串取原文，其它 JSON 值取紧凑文本。</summary>
public sealed record VariableUsedByView
{
    /// <summary>旧 UsedByText 只接受对象条目；非对象条目渲染成空串。</summary>
    public bool IsObject { get; init; }
    public string Slot { get; init; } = "";
    public string Path { get; init; } = "";
    public string Artifact { get; init; } = "";
    public string Anchor { get; init; } = "";
}

public sealed record VariableEntryView
{
    public string Name { get; init; } = "";
    public string Value { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Frozen { get; init; } = "";
    public string Source { get; init; } = "";
    public string Timezone { get; init; } = "";
    /// <summary>null 表示旧代码的 v["seed"] is null（缺键或 JSON null）；空串是真实存在的字符串值。</summary>
    public string? Seed { get; init; }
    /// <summary>null 表示旧代码的 v["draw"] is null（缺键或 JSON null）；空串是真实存在的字符串值。</summary>
    public string? Draw { get; init; }
    public string Env { get; init; } = "";
    /// <summary>旧代码只有 used_by 是数组时才进入逐条展示与空数组提示。</summary>
    public bool HasUsedBy { get; init; }
    public IReadOnlyList<VariableUsedByView> UsedBy { get; init; } = Array.Empty<VariableUsedByView>();
}

public sealed record VariableManifestView
{
    public string Id { get; init; } = "";
    public string Schema { get; init; } = "";
    public string VariablesDigest { get; init; } = "";
    public string CapturedAt { get; init; } = "";
    public string Revision { get; init; } = "";
    /// <summary>原始 variables 数组长度（含非对象条目）；旧头部“变量 N 个”按数组长度计数。</summary>
    public int VariableCount { get; init; }
    public IReadOnlyList<VariableEntryView> Variables { get; init; } = Array.Empty<VariableEntryView>();
}

/// <summary>旧 ShowManifest 的输出：Text 进 ManifestText，ListItems 进 VariablesList（不含头部与空 used_by 提示行）。</summary>
public sealed record VariableManifestDisplay(string Text, IReadOnlyList<string> ListItems);

public sealed record VariableSnapshotRow
{
    public string Id { get; init; } = "";
    public string Valid { get; init; } = "";
    public string IssuesCount { get; init; } = "";
    public string Revision { get; init; } = "";
    public string FrozenAll { get; init; } = "";
    public string VariablesDigest { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed record VariableRunRow
{
    public string RunId { get; init; } = "";
    public string RunDir { get; init; } = "";
    public string HasRuntimeVariables { get; init; } = "";
    public string Valid { get; init; } = "";
    public string VariablesId { get; init; } = "";
    public string VariablesDigest { get; init; } = "";
}

public sealed record VariableInvalidRow
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
}

public sealed record VariableListView
{
    public string Root { get; init; } = "";
    public string Count { get; init; } = "";
    public string ActiveId { get; init; } = "";
    public string ActiveValid { get; init; } = "";
    public string RunsCount { get; init; } = "";
    public IReadOnlyList<VariableSnapshotRow> Snapshots { get; init; } = Array.Empty<VariableSnapshotRow>();
    public IReadOnlyList<VariableRunRow> Runs { get; init; } = Array.Empty<VariableRunRow>();
    public IReadOnlyList<VariableInvalidRow> Invalid { get; init; } = Array.Empty<VariableInvalidRow>();
}

public sealed record VariableLocationView
{
    public string Variable { get; init; } = "";
    public string Value { get; init; } = "";
    public string Slot { get; init; } = "";
    public string Path { get; init; } = "";
    public string Artifact { get; init; } = "";
    public string Anchor { get; init; } = "";
    /// <summary>旧代码的 l["resolved"] is null：缺键或 JSON null → [UNVERIFIED]。</summary>
    public bool HasResolved { get; init; }
    public bool ResolvedIsTrue { get; init; }
    public string Reason { get; init; } = "";
    public string ArtifactPath { get; init; } = "";
}

public sealed record VariableUsageView
{
    public string Id { get; init; } = "";
    public string ArtifactChecked { get; init; } = "";
    public string Summary { get; init; } = "";
    public IReadOnlyList<VariableLocationView> Locations { get; init; } = Array.Empty<VariableLocationView>();
}

public sealed record VariableAuditSummaryView
{
    public string Artifacts { get; init; } = "";
    public string Occurrences { get; init; } = "";
    public string Reported { get; init; } = "";
    public string Unreported { get; init; } = "";
    public string Unresolved { get; init; } = "";
    public string DeclaredMissing { get; init; } = "";
}

public sealed record VariableAuditMatchView
{
    public bool Declared { get; init; }
    public string Variable { get; init; } = "";
    public string Artifact { get; init; } = "";
    public string Occurrences { get; init; } = "";
}

public sealed record VariableAuditIssueView
{
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record VariableAuditView
{
    public string Id { get; init; } = "";
    public string Verdict { get; init; } = "";
    public string RunDir { get; init; } = "";
    public VariableAuditSummaryView Summary { get; init; } = new();
    public IReadOnlyList<VariableAuditMatchView> Matches { get; init; } = Array.Empty<VariableAuditMatchView>();
    public IReadOnlyList<VariableAuditIssueView> Issues { get; init; } = Array.Empty<VariableAuditIssueView>();
}

public sealed record VariableReceiptView
{
    public string Action { get; init; } = "";
    public string Id { get; init; } = "";
    public string Changed { get; init; } = "";
    public string Already { get; init; } = "";
    public string Revision { get; init; } = "";
    public string VariablesDigest { get; init; } = "";
    public VariableManifestView? Manifest { get; init; }
}
