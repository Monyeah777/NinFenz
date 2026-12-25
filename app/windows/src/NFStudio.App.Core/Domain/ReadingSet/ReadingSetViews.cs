namespace NFStudio.App.Core.Domain.ReadingSet;

/// <summary>A-02：ReadingSetPage 的 typed 读面（nf-reading-set/1 · nf-reading-set-verify/1 · nf-reading-set-list/1 ·
/// nf-reading-set-gate/1 · nf-reading-set-cites/1 · nf-reading-set-operation/1）。
/// 文本字段沿用旧 PageUi.S 语义（字符串原文；其它 JSON 值紧凑文本；缺键/null 为空），
/// MatchedRoutes / Cited / Unused / Counts 沿用旧 Arr() 的紧凑 JSON 文本语义，
/// 由 ReadingSetViewParser 在边界一次读定，页面不再接触 JSON 节点。</summary>
public sealed record ReadingSetItemView
{
    public string Id { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Path { get; init; } = "";
    public string Digest { get; init; } = "";
    public string Why { get; init; } = "";
    public string Required { get; init; } = "";
    public string Role { get; init; } = "";
    public string Source { get; init; } = "";
    public string Tokens { get; init; } = "";
}

/// <summary>读集 skipped[] 项。</summary>
public sealed record ReadingSetSkippedView
{
    public string Field { get; init; } = "";
    public string Id { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Path { get; init; } = "";
    public string Reason { get; init; } = "";
    public string Message { get; init; } = "";
}

/// <summary>读集 token_estimate（仅当字段是对象时存在；否则 null）。</summary>
public sealed record ReadingSetTokenEstimateView
{
    public string Method { get; init; } = "";
    public string Version { get; init; } = "";
    public string Required { get; init; } = "";
    public string Optional { get; init; } = "";
    public string Total { get; init; } = "";
}

/// <summary>读集 route_index（schema 允许 null；仅当字段是对象时存在）。</summary>
public sealed record ReadingSetRouteIndexView
{
    public string Id { get; init; } = "";
    public string Digest { get; init; } = "";
}

/// <summary>nf-reading-set/1（reading-set-build + reading-set-show 的 Result）。
/// MatchedRoutes 是旧 Arr() 文本（数组紧凑 JSON；缺失/null 为 "[]"）。TokenEstimate / RouteIndex 非对象时为 null。</summary>
public sealed record ReadingSetView
{
    public string Schema { get; init; } = "";
    public string Id { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string ReadingSetDigest { get; init; } = "";
    public ReadingSetRouteIndexView? RouteIndex { get; init; }
    public string MatchedRoutes { get; init; } = "[]";
    public ReadingSetTokenEstimateView? TokenEstimate { get; init; }
    public IReadOnlyList<ReadingSetItemView> Items { get; init; } = Array.Empty<ReadingSetItemView>();
    public IReadOnlyList<ReadingSetItemView> Optional { get; init; } = Array.Empty<ReadingSetItemView>();
    public IReadOnlyList<ReadingSetSkippedView> Skipped { get; init; } = Array.Empty<ReadingSetSkippedView>();
}

/// <summary>verify.issues[] / gate.issues[] / cites.issues[] 项（code/path/message/fix）。</summary>
public sealed record ReadingSetIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>nf-reading-set-verify/1。Ok 按旧 S() 文本展示；OkValue 是旧 Truth() 分支语义。</summary>
public sealed record ReadingSetVerifyView
{
    public string Schema { get; init; } = "";
    public string Ok { get; init; } = "";
    public bool OkValue { get; init; }
    public string ReadingSetId { get; init; } = "";
    public string ReadingSetDigest { get; init; } = "";
    public string RecomputedDigest { get; init; } = "";
    public string VerifyDigest { get; init; } = "";
    public IReadOnlyList<ReadingSetIssueView> Issues { get; init; } = Array.Empty<ReadingSetIssueView>();
}

/// <summary>list.sets[] 摘要项（旧列表行读 id/task_id/reading_set_digest/item_count/optional_count/total_tokens/path）。</summary>
public sealed record ReadingSetSetSummaryView
{
    public string Id { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string ReadingSetDigest { get; init; } = "";
    public string ItemCount { get; init; } = "";
    public string OptionalCount { get; init; } = "";
    public string RequiredTokens { get; init; } = "";
    public string OptionalTokens { get; init; } = "";
    public string TotalTokens { get; init; } = "";
    public string At { get; init; } = "";
    public string By { get; init; } = "";
    public string Path { get; init; } = "";
}

/// <summary>list.invalid[] 项（被改/损坏读集，不静默跳过）。</summary>
public sealed record ReadingSetInvalidView
{
    public string Path { get; init; } = "";
    public string Id { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>nf-reading-set-list/1。InvalidCount 是旧 `(invalid as 数组)?.Count ?? 0`（含非对象项）。</summary>
public sealed record ReadingSetListView
{
    public string Schema { get; init; } = "";
    public string Count { get; init; } = "";
    public int InvalidCount { get; init; }
    public string ListDigest { get; init; } = "";
    public IReadOnlyList<ReadingSetSetSummaryView> Sets { get; init; } = Array.Empty<ReadingSetSetSummaryView>();
    public IReadOnlyList<ReadingSetInvalidView> Invalid { get; init; } = Array.Empty<ReadingSetInvalidView>();
}

/// <summary>gate.counts{required,required_ok,required_bad,optional,optional_ok,optional_bad}。</summary>
public sealed record ReadingSetGateCountsView
{
    public string Required { get; init; } = "";
    public string RequiredOk { get; init; } = "";
    public string RequiredBad { get; init; } = "";
    public string Optional { get; init; } = "";
    public string OptionalOk { get; init; } = "";
    public string OptionalBad { get; init; } = "";
}

/// <summary>gate.missing[] 项（id/path/reason/message/fix + 可选摘要）。</summary>
public sealed record ReadingSetGateMissingView
{
    public string Id { get; init; } = "";
    public string Path { get; init; } = "";
    public string Reason { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
    public string ExpectedDigest { get; init; } = "";
    public string ActualDigest { get; init; } = "";
}

/// <summary>nf-reading-set-gate/1。Allowed 按旧 S() 文本展示，AllowedValue 是旧 Truth() 分支；Counts 非对象时为 null。</summary>
public sealed record ReadingSetGateView
{
    public string Schema { get; init; } = "";
    public string Allowed { get; init; } = "";
    public bool AllowedValue { get; init; }
    public string Status { get; init; } = "";
    public string Reason { get; init; } = "";
    public string Source { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string ReadingSetId { get; init; } = "";
    public string ReadingSetDigest { get; init; } = "";
    public ReadingSetGateCountsView? Counts { get; init; }
    public IReadOnlyList<ReadingSetGateMissingView> Missing { get; init; } = Array.Empty<ReadingSetGateMissingView>();
    public IReadOnlyList<ReadingSetIssueView> Issues { get; init; } = Array.Empty<ReadingSetIssueView>();
    public string Fix { get; init; } = "";
    public string GateDigest { get; init; } = "";
}

/// <summary>cites.citations[] 项。</summary>
public sealed record ReadingSetCitationView
{
    public string ItemId { get; init; } = "";
    public string Status { get; init; } = "";
    public string Path { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Required { get; init; } = "";
}

/// <summary>nf-reading-set-cites/1。Cited / Unused / Counts 保留旧 Arr() 文本；Ok 文本/Truth 双语义。</summary>
public sealed record ReadingSetCitesView
{
    public string Schema { get; init; } = "";
    public string Ok { get; init; } = "";
    public bool OkValue { get; init; }
    public string ReadingSetId { get; init; } = "";
    public string ReadingSetDigest { get; init; } = "";
    public string Cited { get; init; } = "[]";
    public string Unused { get; init; } = "[]";
    public string Counts { get; init; } = "[]";
    public string CitesDigest { get; init; } = "";
    public IReadOnlyList<ReadingSetCitationView> Citations { get; init; } = Array.Empty<ReadingSetCitationView>();
    public IReadOnlyList<ReadingSetIssueView> Issues { get; init; } = Array.Empty<ReadingSetIssueView>();
}

/// <summary>nf-reading-set-operation/1（save / attach 回执；null 字段经 S 语义为空串）。</summary>
public sealed record ReadingSetOperationView
{
    public string Schema { get; init; } = "";
    public string Action { get; init; } = "";
    public string Ok { get; init; } = "";
    public bool OkValue { get; init; }
    public string Already { get; init; } = "";
    public string Changed { get; init; } = "";
    public string Confirm { get; init; } = "";
    public string ReadingSetId { get; init; } = "";
    public string ReadingSetDigest { get; init; } = "";
    public string Path { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string AttachmentPath { get; init; } = "";
    public string AttachmentDigest { get; init; } = "";
    public string PreviousReadingSetId { get; init; } = "";
    public string ReceiptDigest { get; init; } = "";
}
