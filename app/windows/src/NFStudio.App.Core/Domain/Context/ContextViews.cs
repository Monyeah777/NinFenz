namespace NFStudio.App.Core.Domain.Context;

/// <summary>A-02：ContextPage 的 typed 读面（nf-context-manifest/1 · nf-context-list/1 · nf-context-verify/1）。
/// 文本字段沿用旧 PageUi.S 语义（字符串原文；其它 JSON 值紧凑文本；缺键/null 为空），
/// 由 ContextViewParser 在边界一次读定，页面不再接触 JSON 节点。</summary>
public sealed record ContextTokenEstimateView
{
    public string Method { get; init; } = "";
    public string Version { get; init; } = "";
}

/// <summary>manifest 的 items[] 项。Included / Truncated 复刻旧 PageUi.Truth（bool true 或字符串 true，大小写不敏感）。</summary>
public sealed record ContextItemView
{
    public string Order { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Ref { get; init; } = "";
    public bool Included { get; init; }
    public bool Truncated { get; init; }
    public string Tokens { get; init; } = "";
    public string FullTokens { get; init; } = "";
    public string Reason { get; init; } = "";
    public string Source { get; init; } = "";
    public string Path { get; init; } = "";
    public string Digest { get; init; } = "";
    public string TextDigest { get; init; } = "";
}

/// <summary>manifest 的 decisions[] 项。</summary>
public sealed record ContextDecisionView
{
    public string ItemRef { get; init; } = "";
    public string Action { get; init; } = "";
    public string BeforeTokens { get; init; } = "";
    public string AfterTokens { get; init; } = "";
    public string Reason { get; init; } = "";
}

/// <summary>manifest 的 skipped[] 项。</summary>
public sealed record ContextSkippedView
{
    public string Field { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Reason { get; init; } = "";
    public string Path { get; init; } = "";
    public string Digest { get; init; } = "";
}

/// <summary>context-assemble / context-show 的 nf-context-manifest/1。
/// ItemCount / SkippedCount 是旧页 `items?.Count ?? 0` / `skipped?.Count ?? 0`（原始数组长度，含非对象项）；
/// Items / Decisions / Skipped 只含对象项。TokenEstimate 在 token_estimate 不是对象时为 null（旧页 te? 语义）。</summary>
public sealed record ContextManifestView
{
    public string Id { get; init; } = "";
    public string CallId { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string TokenBudget { get; init; } = "";
    public string TokensUsed { get; init; } = "";
    public string Strategy { get; init; } = "";
    public ContextTokenEstimateView? TokenEstimate { get; init; }
    public string At { get; init; } = "";
    public string By { get; init; } = "";
    public string ContextDigest { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string ContextText { get; init; } = "";
    public int ItemCount { get; init; }
    public int SkippedCount { get; init; }
    public IReadOnlyList<ContextItemView> Items { get; init; } = Array.Empty<ContextItemView>();
    public IReadOnlyList<ContextDecisionView> Decisions { get; init; } = Array.Empty<ContextDecisionView>();
    public IReadOnlyList<ContextSkippedView> Skipped { get; init; } = Array.Empty<ContextSkippedView>();
}

/// <summary>verify 的 issues[] / list 的 invalid[] 项（字段同名：code / path / message / fix）。</summary>
public sealed record ContextIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>context-list 的 invalid[] 项（坏/被改/文件名与 call_id 不符）。</summary>
public sealed record ContextInvalidView
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>context-list 的 manifests[] 摘要项。</summary>
public sealed record ContextListEntryView
{
    public string CallId { get; init; } = "";
    public string Id { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string TokensUsed { get; init; } = "";
    public string TokenBudget { get; init; } = "";
    public string ItemCount { get; init; } = "";
    public string IncludedCount { get; init; } = "";
    public string TruncatedCount { get; init; } = "";
    public string DroppedCount { get; init; } = "";
    public string ContextDigest { get; init; } = "";
    public string At { get; init; } = "";
    public string By { get; init; } = "";
}

/// <summary>context-list 的 nf-context-list/1。
/// InvalidCount 是旧页 `(r[invalid] as 数组)?.Count ?? 0`（含非对象项）；Invalid / Manifests 只含对象项。</summary>
public sealed record ContextListView
{
    public string Count { get; init; } = "";
    public string ListDigest { get; init; } = "";
    public int InvalidCount { get; init; }
    public IReadOnlyList<ContextListEntryView> Manifests { get; init; } = Array.Empty<ContextListEntryView>();
    public IReadOnlyList<ContextInvalidView> Invalid { get; init; } = Array.Empty<ContextInvalidView>();
}

/// <summary>context-verify 的 manifests[] 项。Ok 复刻旧 PageUi.Truth（bool true 或字符串 true）。</summary>
public sealed record ContextVerifyManifestView
{
    public bool Ok { get; init; }
    public string Path { get; init; } = "";
    public string CallId { get; init; } = "";
    public string ContextDigest { get; init; } = "";
}

/// <summary>context-verify 的 nf-context-verify/1。Ok / Checked 按旧 S() 保留文本（true/false、数字文本）；
/// Manifests / Issues 只含对象项（旧页遍历时跳过非对象）。</summary>
public sealed record ContextVerifyView
{
    public string Ok { get; init; } = "";
    public string Checked { get; init; } = "";
    public string VerifyDigest { get; init; } = "";
    public IReadOnlyList<ContextVerifyManifestView> Manifests { get; init; } = Array.Empty<ContextVerifyManifestView>();
    public IReadOnlyList<ContextIssueView> Issues { get; init; } = Array.Empty<ContextIssueView>();
}
