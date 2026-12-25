namespace NFStudio.App.Core.Domain.Qa;

/// <summary>A-02：QaPage 的 typed 读面（nf-qa-set / nf-qa-rule / nf-qa-source-map 响应字段）。
/// 文本字段沿用旧 PageUi.S 语义（字符串原文；其它 JSON 值紧凑文本；缺键/null 为空），
/// 由 QaViewParser 在边界一次读定，页面不再接触 JSON 节点。</summary>
public sealed record QaStatusCounts
{
    public string Candidate { get; init; } = "";
    public string NeedsReview { get; init; } = "";
    public string Confirmed { get; init; } = "";
    public string Deleted { get; init; } = "";
}

public sealed record QaPending
{
    public string Changed { get; init; } = "";
    public string Added { get; init; } = "";
    public string Removed { get; init; } = "";
    public string Unchanged { get; init; } = "";
}

/// <summary>qa-list 的 sets[] 摘要（只含对象项；status_counts/pending 非对象时为空）。</summary>
public sealed record QaSetSummary
{
    public string Id { get; init; } = "";
    public string Title { get; init; } = "";
    public string State { get; init; } = "";
    public string Ready { get; init; } = "";
    public string ItemCount { get; init; } = "";
    public string SetDigest { get; init; } = "";
    public QaStatusCounts? StatusCounts { get; init; }
    public QaPending? Pending { get; init; }
}

public sealed record QaSetListView
{
    public string Count { get; init; } = "";
    public IReadOnlyList<QaSetSummary> Sets { get; init; } = Array.Empty<QaSetSummary>();
}

public sealed record QaRuleBody
{
    public string Question { get; init; } = "";
    public string Answer { get; init; } = "";
    public string SourceKind { get; init; } = "";
    public string OnePerSource { get; init; } = "";
    public string Status { get; init; } = "";
    public string MaxItems { get; init; } = "";
}

public sealed record QaRuleView
{
    public string Id { get; init; } = "";
    public string Builtin { get; init; } = "";
    public string RuleDigest { get; init; } = "";
    public string Valid { get; init; } = "";
    public QaRuleBody? Rule { get; init; }
}

public sealed record QaSourceRef
{
    public string SourceId { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Ref { get; init; } = "";
    public string Version { get; init; } = "";
    public string Digest { get; init; } = "";
    public string Path { get; init; } = "";
    public string Locator { get; init; } = "";
    public string Quote { get; init; } = "";
}

/// <summary>qa-show 的 items[]。SourceRefs 只含对象项（旧页 source_refs 数组过滤语义）。</summary>
public sealed record QaItemView
{
    public string QaId { get; init; } = "";
    public string State { get; init; } = "";
    public string Question { get; init; } = "";
    public string Answer { get; init; } = "";
    public string Ordinal { get; init; } = "";
    public string Status { get; init; } = "";
    public string EffectiveStatus { get; init; } = "";
    public string ItemDigest { get; init; } = "";
    public string EditsCount { get; init; } = "";
    public string HistoryCount { get; init; } = "";
    public string Edits { get; init; } = "";
    public string History { get; init; } = "";
    public IReadOnlyList<QaSourceRef> SourceRefs { get; init; } = Array.Empty<QaSourceRef>();
}

public sealed record QaIssue
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>qa-show 响应。Historical 只认 JSON bool true（旧页 GetValue&lt;bool&gt;() == true）。</summary>
public sealed record QaSetView
{
    public string SetDigest { get; init; } = "";
    public string State { get; init; } = "";
    public string Ready { get; init; } = "";
    public string RuleId { get; init; } = "";
    public string RuleVersion { get; init; } = "";
    public string RuleDigest { get; init; } = "";
    public string RuleChanged { get; init; } = "";
    public string EffectiveStatusCounts { get; init; } = "";
    public bool Historical { get; init; }
    public string SourceGraphId { get; init; } = "";
    public QaPending? PendingSummary { get; init; }
    public QaPending? Pending { get; init; }
    public IReadOnlyList<QaIssue> Issues { get; init; } = Array.Empty<QaIssue>();
    public IReadOnlyList<QaItemView> Items { get; init; } = Array.Empty<QaItemView>();
}

public sealed record QaMapItem
{
    public string QaId { get; init; } = "";
    public string Status { get; init; } = "";
    public string EffectiveStatus { get; init; } = "";
    public string Question { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed record QaSourceEntry
{
    public string State { get; init; } = "";
    public string SourceId { get; init; } = "";
    public string Count { get; init; } = "";
    public string Ref { get; init; } = "";
    public string RecordedDigest { get; init; } = "";
    public string CurrentDigest { get; init; } = "";
    public string Path { get; init; } = "";
    public string Locator { get; init; } = "";
    public IReadOnlyList<QaMapItem> Items { get; init; } = Array.Empty<QaMapItem>();
}

public sealed record QaMissingSource
{
    public string SourceId { get; init; } = "";
    public string Reason { get; init; } = "";
    public string Message { get; init; } = "";
    public IReadOnlyList<QaMapItem> Items { get; init; } = Array.Empty<QaMapItem>();
}

/// <summary>qa-source-map 响应。MissingCount 是旧页 missing 强制转数组后的 Count（含非对象项）；Missing 只含对象项。</summary>
public sealed record QaSourceMapView
{
    public string State { get; init; } = "";
    public string ItemCount { get; init; } = "";
    public string SourceCount { get; init; } = "";
    public string LinkCount { get; init; } = "";
    public string MapDigest { get; init; } = "";
    public int MissingCount { get; init; }
    public IReadOnlyList<QaSourceEntry> BySource { get; init; } = Array.Empty<QaSourceEntry>();
    public IReadOnlyList<QaMissingSource> Missing { get; init; } = Array.Empty<QaMissingSource>();
}

/// <summary>写 op 回执（confirm/edit/delete/reproject）。
/// ChangedCount/AddedCount/RemovedCount 是旧页 (op[..] as JsonArray)?.Count ?? 0（含非对象项）；Already 只认 JSON bool true。</summary>
public sealed record QaWriteView
{
    public string PreviousSetDigest { get; init; } = "";
    public string Untouched { get; init; } = "";
    public string SetDigest { get; init; } = "";
    public int ChangedCount { get; init; }
    public int AddedCount { get; init; }
    public int RemovedCount { get; init; }
    public bool Already { get; init; }
}
