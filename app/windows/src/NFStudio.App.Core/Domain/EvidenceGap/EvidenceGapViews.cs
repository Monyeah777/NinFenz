namespace NFStudio.App.Core.Domain.EvidenceGap;

/// <summary>A-02：EvidenceGapPage 的 typed 读面（nf-evidence-gap-report/1 · link 结果 · 清单）。
/// 文本字段沿用旧 PageUi.S 语义（字符串原文；其它 JSON 值紧凑文本；缺键/null 为空），
/// 由 EvidenceGapViewParser 在边界一次读定，页面不再接触 JSON 节点。
/// </summary>
public sealed record EvidenceGapSubjectView
{
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Path { get; init; } = "";
}

/// <summary>report.summary 对象（仅当 summary 是对象时存在）。</summary>
public sealed record EvidenceGapSummaryView
{
    public string Total { get; init; } = "";
    public string Supported { get; init; } = "";
    public string NeedsEvidence { get; init; } = "";
    public string InvalidEvidence { get; init; } = "";
    public string Gaps { get; init; } = "";
}

/// <summary>assertion.span 对象（仅当 span 是对象时存在）。</summary>
public sealed record EvidenceGapSpanView
{
    public string Start { get; init; } = "";
    public string End { get; init; } = "";
}

/// <summary>assertions[] 项：state / id / kind / line / span{start,end} / citations 紧凑文本 / text。</summary>
public sealed record EvidenceGapAssertionView
{
    public string State { get; init; } = "";
    public string Id { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Line { get; init; } = "";
    public EvidenceGapSpanView? Span { get; init; }
    public string Citations { get; init; } = "[]";
    public string Text { get; init; } = "";
}

/// <summary>gaps[].fix_target 对象：line / span / path / record_path / target_path / link_cmd / recheck_cmd 等。</summary>
public sealed record EvidenceGapFixTargetView
{
    public string Line { get; init; } = "";
    public string Span { get; init; } = "";
    public string TextPath { get; init; } = "";
    public string RecordPath { get; init; } = "";
    public string TargetPath { get; init; } = "";
    public string ClaimLedgersDir { get; init; } = "";
    public string EvidenceDir { get; init; } = "";
    public string LinkCmd { get; init; } = "";
    public string RecheckCmd { get; init; } = "";
}

/// <summary>gaps[] 项：id / reason / line / offset / end_offset / text / fix / fix_target。</summary>
public sealed record EvidenceGapGapView
{
    public string Id { get; init; } = "";
    public string Reason { get; init; } = "";
    public string Line { get; init; } = "";
    public string Offset { get; init; } = "";
    public string EndOffset { get; init; } = "";
    public string Text { get; init; } = "";
    public string Fix { get; init; } = "";
    public EvidenceGapFixTargetView? FixTarget { get; init; }
}

/// <summary>nf-evidence-gap-report/1（audit / show 的 Result，也是 link.report）。
/// Subject / Summary 在非对象时为 null；Assertions / Gaps 与旧 `as 数组` 后逐项遍历一致：非数组为空，数组保留全部元素。</summary>
public sealed record EvidenceGapReportView
{
    public string Id { get; init; } = "";
    public string Status { get; init; } = "";
    public string Ok { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public EvidenceGapSubjectView? Subject { get; init; }
    public EvidenceGapSummaryView? Summary { get; init; }
    public IReadOnlyList<EvidenceGapAssertionView> Assertions { get; init; } = Array.Empty<EvidenceGapAssertionView>();
    public IReadOnlyList<EvidenceGapGapView> Gaps { get; init; } = Array.Empty<EvidenceGapGapView>();
}

/// <summary>link 结果的 claim_ref 对象（仅当 claim_ref 是对象时存在）。</summary>
public sealed record EvidenceGapClaimRefView
{
    public string ClaimId { get; init; } = "";
    public string LedgerId { get; init; } = "";
    public string EvidenceSha256 { get; init; } = "";
}

/// <summary>evidence-gap-link 的 typed 结果：link_id / link_digest / gap_id / assertion_id / already / changed /
/// claim_ref{claim_id,ledger_id,evidence_sha256} / status / gap_count / report_id / receipt_digest / report。</summary>
public sealed record EvidenceGapLinkResultView
{
    public string LinkId { get; init; } = "";
    public string LinkDigest { get; init; } = "";
    public string GapId { get; init; } = "";
    public string AssertionId { get; init; } = "";
    public string Already { get; init; } = "";
    public string Changed { get; init; } = "";
    public EvidenceGapClaimRefView? ClaimRef { get; init; }
    public string Status { get; init; } = "";
    public string GapCount { get; init; } = "";
    public string ReportId { get; init; } = "";
    public string ReceiptDigest { get; init; } = "";
    public EvidenceGapReportView? Report { get; init; }
}

/// <summary>清单 reports[] 摘要项：report_id / status / gap_count / subject{kind,id} / path。</summary>
public sealed record EvidenceGapReportListItemView
{
    public string ReportId { get; init; } = "";
    public string Status { get; init; } = "";
    public string GapCount { get; init; } = "";
    public EvidenceGapSubjectView? Subject { get; init; }
    public string Path { get; init; } = "";
}

/// <summary>清单 links[] 摘要项：link_id / link_count / subject{kind,id} / path。</summary>
public sealed record EvidenceGapLinkListItemView
{
    public string LinkId { get; init; } = "";
    public string LinkCount { get; init; } = "";
    public EvidenceGapSubjectView? Subject { get; init; }
    public string Path { get; init; } = "";
}

/// <summary>清单 invalid[] 项：path / code / message / fix。</summary>
public sealed record EvidenceGapInvalidView
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>evidence-gap-list 的 typed 清单。InvalidCount 是旧 `(invalid as 数组)?.Count ?? 0`（含非对象项）。</summary>
public sealed record EvidenceGapListView
{
    public string Count { get; init; } = "";
    public int InvalidCount { get; init; }
    public string ListDigest { get; init; } = "";
    public IReadOnlyList<EvidenceGapReportListItemView> Reports { get; init; } = Array.Empty<EvidenceGapReportListItemView>();
    public IReadOnlyList<EvidenceGapLinkListItemView> Links { get; init; } = Array.Empty<EvidenceGapLinkListItemView>();
    public IReadOnlyList<EvidenceGapInvalidView> Invalid { get; init; } = Array.Empty<EvidenceGapInvalidView>();
}
