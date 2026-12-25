using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.EvidenceGap;

/// <summary>A-02：EvidenceGap 的 CoreResponse → typed view 的唯一边界。
/// 顶层 Result 必须为 JSON 对象（否则 null → 页面沿用旧 Err/失败文案）；
/// 字段级读取复刻旧页 S / as 对象 / AsArray / Count / ToJsonString 的容错语义，不重算任何 digest/状态。
/// 不构造请求、不调用服务、不碰 UI。
/// </summary>
public static class EvidenceGapViewParser
{
    private static T? Read<T>(CoreResponse response, Func<JsonElement, T> parse) where T : class
    {
        if (EvidenceGapText.Root(response) is not { } root) return null;
        try { return parse(root); }
        catch (InvalidOperationException) { return null; }
        catch (NotSupportedException) { return null; }
    }

    /// <summary>evidence-gap-audit / evidence-gap-show → nf-evidence-gap-report/1。</summary>
    public static EvidenceGapReportView? Report(CoreResponse response) => Read(response, ParseReport);

    /// <summary>evidence-gap-link → link 结果（含 report）。</summary>
    public static EvidenceGapLinkResultView? Link(CoreResponse response) => Read(response, ParseLinkResult);

    /// <summary>evidence-gap-list → 报告/链接/无效项清单。</summary>
    public static EvidenceGapListView? Listing(CoreResponse response) => Read(response, ParseListing);

    private static EvidenceGapSubjectView ParseSubject(JsonElement s) => new()
    {
        Kind = EvidenceGapText.Text(s, "kind"),
        Id = EvidenceGapText.Text(s, "id"),
        Path = EvidenceGapText.Text(s, "path"),
    };

    private static EvidenceGapSummaryView ParseSummary(JsonElement s) => new()
    {
        Total = EvidenceGapText.Text(s, "total"),
        Supported = EvidenceGapText.Text(s, "supported"),
        NeedsEvidence = EvidenceGapText.Text(s, "needs_evidence"),
        InvalidEvidence = EvidenceGapText.Text(s, "invalid_evidence"),
        Gaps = EvidenceGapText.Text(s, "gaps"),
    };

    private static EvidenceGapSpanView ParseSpan(JsonElement s) => new()
    {
        Start = EvidenceGapText.Text(s, "start"),
        End = EvidenceGapText.Text(s, "end"),
    };

    private static EvidenceGapAssertionView ParseAssertion(JsonElement a) => new()
    {
        State = EvidenceGapText.Text(a, "state"),
        Id = EvidenceGapText.Text(a, "id"),
        Kind = EvidenceGapText.Text(a, "kind"),
        Line = EvidenceGapText.Text(a, "line"),
        Span = EvidenceGapText.Object(a, "span") is { } sp ? ParseSpan(sp) : null,
        Citations = EvidenceGapText.JsonLiteral(a, "citations", "[]"),
        Text = EvidenceGapText.Text(a, "text"),
    };

    private static EvidenceGapFixTargetView ParseFixTarget(JsonElement t) => new()
    {
        Line = EvidenceGapText.Text(t, "line"),
        Span = EvidenceGapText.Text(t, "span"),
        TextPath = EvidenceGapText.Text(t, "text_path"),
        RecordPath = EvidenceGapText.Text(t, "record_path"),
        TargetPath = EvidenceGapText.Text(t, "target_path"),
        ClaimLedgersDir = EvidenceGapText.Text(t, "claim_ledgers_dir"),
        EvidenceDir = EvidenceGapText.Text(t, "evidence_dir"),
        LinkCmd = EvidenceGapText.Text(t, "link_cmd"),
        RecheckCmd = EvidenceGapText.Text(t, "recheck_cmd"),
    };

    private static EvidenceGapGapView ParseGap(JsonElement g) => new()
    {
        Id = EvidenceGapText.Text(g, "id"),
        Reason = EvidenceGapText.Text(g, "reason"),
        Line = EvidenceGapText.Text(g, "line"),
        Offset = EvidenceGapText.Text(g, "offset"),
        EndOffset = EvidenceGapText.Text(g, "end_offset"),
        Text = EvidenceGapText.Text(g, "text"),
        Fix = EvidenceGapText.Text(g, "fix"),
        FixTarget = EvidenceGapText.Object(g, "fix_target") is { } t ? ParseFixTarget(t) : null,
    };

    private static EvidenceGapReportView ParseReport(JsonElement r) => new()
    {
        Id = EvidenceGapText.Text(r, "id"),
        Status = EvidenceGapText.Text(r, "status"),
        Ok = EvidenceGapText.Text(r, "ok"),
        ReportDigest = EvidenceGapText.Text(r, "report_digest"),
        Subject = EvidenceGapText.Object(r, "subject") is { } subject ? ParseSubject(subject) : null,
        Summary = EvidenceGapText.Object(r, "summary") is { } summary ? ParseSummary(summary) : null,
        Assertions = EvidenceGapText.ArrayItems(r, "assertions").Select(ParseAssertion).ToList(),
        Gaps = EvidenceGapText.ArrayItems(r, "gaps").Select(ParseGap).ToList(),
    };

    private static EvidenceGapClaimRefView ParseClaimRef(JsonElement c) => new()
    {
        ClaimId = EvidenceGapText.Text(c, "claim_id"),
        LedgerId = EvidenceGapText.Text(c, "ledger_id"),
        EvidenceSha256 = EvidenceGapText.Text(c, "evidence_sha256"),
    };

    private static EvidenceGapLinkResultView ParseLinkResult(JsonElement r) => new()
    {
        LinkId = EvidenceGapText.Text(r, "link_id"),
        LinkDigest = EvidenceGapText.Text(r, "link_digest"),
        GapId = EvidenceGapText.Text(r, "gap_id"),
        AssertionId = EvidenceGapText.Text(r, "assertion_id"),
        Already = EvidenceGapText.Text(r, "already"),
        Changed = EvidenceGapText.Text(r, "changed"),
        ClaimRef = EvidenceGapText.Object(r, "claim_ref") is { } claimRef ? ParseClaimRef(claimRef) : null,
        Status = EvidenceGapText.Text(r, "status"),
        GapCount = EvidenceGapText.Text(r, "gap_count"),
        ReportId = EvidenceGapText.Text(r, "report_id"),
        ReceiptDigest = EvidenceGapText.Text(r, "receipt_digest"),
        Report = EvidenceGapText.Object(r, "report") is { } report ? ParseReport(report) : null,
    };

    private static EvidenceGapReportListItemView ParseReportListItem(JsonElement x) => new()
    {
        ReportId = EvidenceGapText.Text(x, "report_id"),
        Status = EvidenceGapText.Text(x, "status"),
        GapCount = EvidenceGapText.Text(x, "gap_count"),
        Subject = EvidenceGapText.Object(x, "subject") is { } subject ? ParseSubject(subject) : null,
        Path = EvidenceGapText.Text(x, "path"),
    };

    private static EvidenceGapLinkListItemView ParseLinkListItem(JsonElement x) => new()
    {
        LinkId = EvidenceGapText.Text(x, "link_id"),
        LinkCount = EvidenceGapText.Text(x, "link_count"),
        Subject = EvidenceGapText.Object(x, "subject") is { } subject ? ParseSubject(subject) : null,
        Path = EvidenceGapText.Text(x, "path"),
    };

    private static EvidenceGapInvalidView ParseInvalid(JsonElement x) => new()
    {
        Path = EvidenceGapText.Text(x, "path"),
        Code = EvidenceGapText.Text(x, "code"),
        Message = EvidenceGapText.Text(x, "message"),
        Fix = EvidenceGapText.Text(x, "fix"),
    };

    private static EvidenceGapListView ParseListing(JsonElement r) => new()
    {
        Count = EvidenceGapText.Text(r, "count"),
        InvalidCount = EvidenceGapText.ArrayCount(r, "invalid"),
        ListDigest = EvidenceGapText.Text(r, "list_digest"),
        Reports = EvidenceGapText.ArrayItems(r, "reports").Select(ParseReportListItem).ToList(),
        Links = EvidenceGapText.ArrayItems(r, "links").Select(ParseLinkListItem).ToList(),
        Invalid = EvidenceGapText.ArrayItems(r, "invalid").Select(ParseInvalid).ToList(),
    };
}
