namespace NFStudio.App.Core.Domain.AiLedger;

/// <summary>A-02：AiLedgerPage 的 typed 读面。旧页 S(...) 的文本语义（缺失/JSON null 为空串，字符串取原文，
/// 数字/布尔取原文，其余取紧凑 JSON 文本）在解析时落成 string；页面只拼文本、不读 JSON。
/// 所有字段默认空串，等价于旧页 c?[\"x\"] 缺失时 S(null) 的空串。</summary>
public sealed class AiLedgerSubjectView
{
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Path { get; init; } = "";
    public string DigestBefore { get; init; } = "";
    public string DigestAfter { get; init; } = "";
}

/// <summary>记录内 provider（id / kind / card_id / card_digest）。</summary>
public sealed class AiLedgerProviderRefView
{
    public string Id { get; init; } = "";
    public string Kind { get; init; } = "";
    public string CardId { get; init; } = "";
    public string CardDigest { get; init; } = "";
}

public sealed class AiLedgerUsageView
{
    public string PromptTokens { get; init; } = "";
    public string CompletionTokens { get; init; } = "";
    public string TotalTokens { get; init; } = "";
    public string Cost { get; init; } = "";
    public string Unit { get; init; } = "";
    public string Source { get; init; } = "";
}

public sealed class AiLedgerAcceptanceView
{
    public string AcceptedBy { get; init; } = "";
    public string AcceptedAt { get; init; } = "";
    public string AcceptanceDigest { get; init; } = "";
}

public sealed class AiLedgerSourceView
{
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Path { get; init; } = "";
}

/// <summary>一条 nf-ai-provenance/1 记录（RecordLine / history 行读到的全部字段）。</summary>
public sealed class AiLedgerRecordView
{
    public string LedgerSeq { get; init; } = "";
    public string Id { get; init; } = "";
    public string At { get; init; } = "";
    public AiLedgerSubjectView Subject { get; init; } = new();
    public AiLedgerProviderRefView Provider { get; init; } = new();
    public string Model { get; init; } = "";
    public string PromptVersion { get; init; } = "";
    public string ContextManifestId { get; init; } = "";
    public string ContextDigest { get; init; } = "";
    public AiLedgerUsageView Usage { get; init; } = new();
    public string OutputDigest { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string CandidateId { get; init; } = "";
    /// <summary>旧页 action_ids 的展示文本：仅数组时 \"[a,b]\"（元素按 S 语义），否则 \"[]\"。</summary>
    public string ActionIds { get; init; } = "[]";
    public AiLedgerAcceptanceView Acceptance { get; init; } = new();
    public AiLedgerSourceView Source { get; init; } = new();
    public string RecordDigest { get; init; } = "";
}

/// <summary>ai-ledger-history 结果（count/total/digests/selection 文本 + object 记录行）。</summary>
public sealed class AiLedgerHistoryView
{
    public string Count { get; init; } = "";
    public string Total { get; init; } = "";
    public string LedgerDigest { get; init; } = "";
    public string HeadDigest { get; init; } = "";
    public string ListDigest { get; init; } = "";
    /// <summary>selection 的紧凑 JSON 原文；缺失/JSON null 回退 \"{}\"。</summary>
    public string Selection { get; init; } = "{}";
    /// <summary>仅 records 是数组时的 object 条目（跳过非 object），顺序即列表下标。</summary>
    public List<AiLedgerRecordView> Records { get; init; } = new();
}

/// <summary>ai-ledger-append 回执。AddedTruth/AlreadyTruth 复刻旧页 Truth(added)/Truth(already) 的判读。</summary>
public sealed class AiLedgerAppendView
{
    public bool AddedTruth { get; init; }
    public bool AlreadyTruth { get; init; }
    public string RecordId { get; init; } = "";
    public string Seq { get; init; } = "";
    public string Count { get; init; } = "";
    public string LedgerDigest { get; init; } = "";
    public string HeadDigest { get; init; } = "";
    public string AppendDigest { get; init; } = "";
    /// <summary>旧页 record 不是 object 时用空记录（RecordLine(new())）；默认空 view 等价。</summary>
    public AiLedgerRecordView Record { get; init; } = new();
}

public sealed class AiLedgerLedgerView
{
    public string Seq { get; init; } = "";
    public string Verified { get; init; } = "";
    public string EntryDigest { get; init; } = "";
}

public sealed class AiLedgerSubjectLiveView
{
    public string Exists { get; init; } = "";
    public string Path { get; init; } = "";
    public string Digest { get; init; } = "";
    public string MatchesDigestAfter { get; init; } = "";
}

public sealed class AiLedgerTaskView
{
    public string Status { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string ActualDigest { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed class AiLedgerContextView
{
    public string Status { get; init; } = "";
    public string ContextManifestId { get; init; } = "";
    public string CallId { get; init; } = "";
    public string ContextDigest { get; init; } = "";
    public string DigestMatches { get; init; } = "";
    public string ManifestPath { get; init; } = "";
    public string ManifestDigest { get; init; } = "";
    public string Proof { get; init; } = "";
}

public sealed class AiLedgerProviderCardView
{
    public string Status { get; init; } = "";
    public string ProviderId { get; init; } = "";
    public string Kind { get; init; } = "";
    public string CardId { get; init; } = "";
    public string CardDigest { get; init; } = "";
    public string ActualDigest { get; init; } = "";
    public string Path { get; init; } = "";
}

/// <summary>ai-ledger-trace 的一条追源项（一跳回查的 ledger / subject_live / task / context / provider / raw 快照）。</summary>
public sealed class AiLedgerTraceItemView
{
    public string RecordId { get; init; } = "";
    public string TraceDigest { get; init; } = "";
    public AiLedgerLedgerView Ledger { get; init; } = new();
    public AiLedgerSubjectLiveView SubjectLive { get; init; } = new();
    public AiLedgerTaskView Task { get; init; } = new();
    public AiLedgerContextView Context { get; init; } = new();
    public AiLedgerProviderCardView Provider { get; init; } = new();
    /// <summary>旧页 \"it[\"candidate\"]?.ToJsonString() ?? \"-\"\"：原样紧凑 JSON；缺失/JSON null 为 \"-\"。</summary>
    public string CandidateRaw { get; init; } = "-";
    public string ActionRaw { get; init; } = "-";
    public string AcceptanceRaw { get; init; } = "-";
    /// <summary>仅 record 是 object 时有值（旧页 rec is not null 才追加 record 行）。</summary>
    public AiLedgerRecordView? Record { get; init; }
}

public sealed class AiLedgerTraceView
{
    public string Count { get; init; } = "";
    public string LedgerDigest { get; init; } = "";
    public string HeadDigest { get; init; } = "";
    public string TraceDigest { get; init; } = "";
    /// <summary>仅 items 是数组时的 object 条目（跳过非 object）。</summary>
    public List<AiLedgerTraceItemView> Items { get; init; } = new();
}

public sealed class AiLedgerIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>ai-ledger-verify 结果（被改时 Ok 文本为 false + issues；S 语义，无真值判断）。</summary>
public sealed class AiLedgerVerifyView
{
    public string Ok { get; init; } = "";
    public string Count { get; init; } = "";
    public string LedgerDigest { get; init; } = "";
    public string RecomputedLedgerDigest { get; init; } = "";
    public string HeadDigest { get; init; } = "";
    public string RecomputedHeadDigest { get; init; } = "";
    public string VerifyDigest { get; init; } = "";
    public List<AiLedgerIssueView> Issues { get; init; } = new();
}

/// <summary>ai-ledger-export 回执（manifest 字段）。Filters/RecordDigests 为旧页 ToJsonString 的紧凑原文。</summary>
public sealed class AiLedgerExportView
{
    public string Count { get; init; } = "";
    public string Format { get; init; } = "";
    public string File { get; init; } = "";
    public string ManifestFile { get; init; } = "";
    public string FileSha256 { get; init; } = "";
    public string ExportDigest { get; init; } = "";
    public string ManifestDigest { get; init; } = "";
    public string LedgerDigest { get; init; } = "";
    public string HeadDigest { get; init; } = "";
    public string Filters { get; init; } = "{}";
    public string RecordDigests { get; init; } = "[]";
}
