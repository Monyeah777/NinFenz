using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.ReadingSet;

/// <summary>A-02：ReadingSet 的 CoreResponse → typed view 的唯一读边界。
/// 顶层 Result 必须为 JSON 对象（否则 null → 页面沿用旧 Err/失败文案）；
/// 字段级读取复刻旧页 S / Truth / Arr / as 对象 / is 数组 / Count 的容错语义，不重算任何 digest/状态。
/// 不构造请求、不调用服务、不碰 UI。</summary>
public static class ReadingSetViewParser
{
    private static T? Read<T>(CoreResponse response, Func<JsonElement, T> parse) where T : class
    {
        if (ReadingSetText.Root(response) is not { } root) return null;
        try { return parse(root); }
        catch (InvalidOperationException) { return null; }
        catch (NotSupportedException) { return null; }
    }

    /// <summary>reading-set-build / reading-set-show → nf-reading-set/1。</summary>
    public static ReadingSetView? Set(CoreResponse response) => Read(response, ParseSet);

    /// <summary>reading-set-verify → nf-reading-set-verify/1（ok=false 仍是成功报告）。</summary>
    public static ReadingSetVerifyView? Verify(CoreResponse response) => Read(response, ParseVerify);

    /// <summary>reading-set-list → nf-reading-set-list/1。</summary>
    public static ReadingSetListView? Listing(CoreResponse response) => Read(response, ParseListing);

    /// <summary>reading-set-gate → nf-reading-set-gate/1（allowed=false 仍是成功报告）。</summary>
    public static ReadingSetGateView? Gate(CoreResponse response) => Read(response, ParseGate);

    /// <summary>reading-set-cites → nf-reading-set-cites/1。</summary>
    public static ReadingSetCitesView? Cites(CoreResponse response) => Read(response, ParseCites);

    /// <summary>reading-set-save / reading-set-attach → nf-reading-set-operation/1。</summary>
    public static ReadingSetOperationView? Operation(CoreResponse response) => Read(response, ParseOperation);

    private static ReadingSetItemView ParseItem(JsonElement m) => new()
    {
        Id = ReadingSetText.Text(m, "id"),
        Kind = ReadingSetText.Text(m, "kind"),
        Path = ReadingSetText.Text(m, "path"),
        Digest = ReadingSetText.Text(m, "digest"),
        Why = ReadingSetText.Text(m, "why"),
        Required = ReadingSetText.Text(m, "required"),
        Role = ReadingSetText.Text(m, "role"),
        Source = ReadingSetText.Text(m, "source"),
        Tokens = ReadingSetText.Text(m, "tokens"),
    };

    private static ReadingSetSkippedView ParseSkipped(JsonElement m) => new()
    {
        Field = ReadingSetText.Text(m, "field"),
        Id = ReadingSetText.Text(m, "id"),
        Kind = ReadingSetText.Text(m, "kind"),
        Path = ReadingSetText.Text(m, "path"),
        Reason = ReadingSetText.Text(m, "reason"),
        Message = ReadingSetText.Text(m, "message"),
    };

    private static ReadingSetTokenEstimateView ParseTokenEstimate(JsonElement m) => new()
    {
        Method = ReadingSetText.Text(m, "method"),
        Version = ReadingSetText.Text(m, "version"),
        Required = ReadingSetText.Text(m, "required"),
        Optional = ReadingSetText.Text(m, "optional"),
        Total = ReadingSetText.Text(m, "total"),
    };

    private static ReadingSetRouteIndexView ParseRouteIndex(JsonElement m) => new()
    {
        Id = ReadingSetText.Text(m, "id"),
        Digest = ReadingSetText.Text(m, "digest"),
    };

    private static ReadingSetView ParseSet(JsonElement m) => new()
    {
        Schema = ReadingSetText.Text(m, "schema"),
        Id = ReadingSetText.Text(m, "id"),
        TaskId = ReadingSetText.Text(m, "task_id"),
        TaskDigest = ReadingSetText.Text(m, "task_digest"),
        ReadingSetDigest = ReadingSetText.Text(m, "reading_set_digest"),
        RouteIndex = ReadingSetText.Object(m, "route_index") is { } r ? ParseRouteIndex(r) : null,
        MatchedRoutes = ReadingSetText.Compact(m, "matched_routes"),
        TokenEstimate = ReadingSetText.Object(m, "token_estimate") is { } te ? ParseTokenEstimate(te) : null,
        Items = ReadingSetText.ArrayItems(m, "items").Select(ParseItem).ToList(),
        Optional = ReadingSetText.ArrayItems(m, "optional").Select(ParseItem).ToList(),
        Skipped = ReadingSetText.ArrayItems(m, "skipped").Select(ParseSkipped).ToList(),
    };

    private static ReadingSetIssueView ParseIssue(JsonElement m) => new()
    {
        Code = ReadingSetText.Text(m, "code"),
        Path = ReadingSetText.Text(m, "path"),
        Message = ReadingSetText.Text(m, "message"),
        Fix = ReadingSetText.Text(m, "fix"),
    };

    private static ReadingSetVerifyView ParseVerify(JsonElement m) => new()
    {
        Schema = ReadingSetText.Text(m, "schema"),
        Ok = ReadingSetText.Text(m, "ok"),
        OkValue = ReadingSetText.Truth(m, "ok"),
        ReadingSetId = ReadingSetText.Text(m, "reading_set_id"),
        ReadingSetDigest = ReadingSetText.Text(m, "reading_set_digest"),
        RecomputedDigest = ReadingSetText.Text(m, "recomputed_digest"),
        VerifyDigest = ReadingSetText.Text(m, "verify_digest"),
        Issues = ReadingSetText.ArrayItems(m, "issues").Select(ParseIssue).ToList(),
    };

    private static ReadingSetSetSummaryView ParseSetSummary(JsonElement m) => new()
    {
        Id = ReadingSetText.Text(m, "id"),
        TaskId = ReadingSetText.Text(m, "task_id"),
        TaskDigest = ReadingSetText.Text(m, "task_digest"),
        ReadingSetDigest = ReadingSetText.Text(m, "reading_set_digest"),
        ItemCount = ReadingSetText.Text(m, "item_count"),
        OptionalCount = ReadingSetText.Text(m, "optional_count"),
        RequiredTokens = ReadingSetText.Text(m, "required_tokens"),
        OptionalTokens = ReadingSetText.Text(m, "optional_tokens"),
        TotalTokens = ReadingSetText.Text(m, "total_tokens"),
        At = ReadingSetText.Text(m, "at"),
        By = ReadingSetText.Text(m, "by"),
        Path = ReadingSetText.Text(m, "path"),
    };

    private static ReadingSetInvalidView ParseInvalid(JsonElement m) => new()
    {
        Path = ReadingSetText.Text(m, "path"),
        Id = ReadingSetText.Text(m, "id"),
        Code = ReadingSetText.Text(m, "code"),
        Message = ReadingSetText.Text(m, "message"),
        Fix = ReadingSetText.Text(m, "fix"),
    };

    private static ReadingSetListView ParseListing(JsonElement m) => new()
    {
        Schema = ReadingSetText.Text(m, "schema"),
        Count = ReadingSetText.Text(m, "count"),
        InvalidCount = ReadingSetText.ArrayCount(m, "invalid"),
        ListDigest = ReadingSetText.Text(m, "list_digest"),
        Sets = ReadingSetText.ArrayItems(m, "sets").Select(ParseSetSummary).ToList(),
        Invalid = ReadingSetText.ArrayItems(m, "invalid").Select(ParseInvalid).ToList(),
    };

    private static ReadingSetGateCountsView ParseGateCounts(JsonElement m) => new()
    {
        Required = ReadingSetText.Text(m, "required"),
        RequiredOk = ReadingSetText.Text(m, "required_ok"),
        RequiredBad = ReadingSetText.Text(m, "required_bad"),
        Optional = ReadingSetText.Text(m, "optional"),
        OptionalOk = ReadingSetText.Text(m, "optional_ok"),
        OptionalBad = ReadingSetText.Text(m, "optional_bad"),
    };

    private static ReadingSetGateMissingView ParseGateMissing(JsonElement m) => new()
    {
        Id = ReadingSetText.Text(m, "id"),
        Path = ReadingSetText.Text(m, "path"),
        Reason = ReadingSetText.Text(m, "reason"),
        Message = ReadingSetText.Text(m, "message"),
        Fix = ReadingSetText.Text(m, "fix"),
        ExpectedDigest = ReadingSetText.Text(m, "expected_digest"),
        ActualDigest = ReadingSetText.Text(m, "actual_digest"),
    };

    private static ReadingSetGateView ParseGate(JsonElement m) => new()
    {
        Schema = ReadingSetText.Text(m, "schema"),
        Allowed = ReadingSetText.Text(m, "allowed"),
        AllowedValue = ReadingSetText.Truth(m, "allowed"),
        Status = ReadingSetText.Text(m, "status"),
        Reason = ReadingSetText.Text(m, "reason"),
        Source = ReadingSetText.Text(m, "source"),
        TaskId = ReadingSetText.Text(m, "task_id"),
        TaskDigest = ReadingSetText.Text(m, "task_digest"),
        ReadingSetId = ReadingSetText.Text(m, "reading_set_id"),
        ReadingSetDigest = ReadingSetText.Text(m, "reading_set_digest"),
        Counts = ReadingSetText.Object(m, "counts") is { } c ? ParseGateCounts(c) : null,
        Missing = ReadingSetText.ArrayItems(m, "missing").Select(ParseGateMissing).ToList(),
        Issues = ReadingSetText.ArrayItems(m, "issues").Select(ParseIssue).ToList(),
        Fix = ReadingSetText.Text(m, "fix"),
        GateDigest = ReadingSetText.Text(m, "gate_digest"),
    };

    private static ReadingSetCitationView ParseCitation(JsonElement m) => new()
    {
        ItemId = ReadingSetText.Text(m, "item_id"),
        Status = ReadingSetText.Text(m, "status"),
        Path = ReadingSetText.Text(m, "path"),
        Kind = ReadingSetText.Text(m, "kind"),
        Required = ReadingSetText.Text(m, "required"),
    };

    private static ReadingSetCitesView ParseCites(JsonElement m) => new()
    {
        Schema = ReadingSetText.Text(m, "schema"),
        Ok = ReadingSetText.Text(m, "ok"),
        OkValue = ReadingSetText.Truth(m, "ok"),
        ReadingSetId = ReadingSetText.Text(m, "reading_set_id"),
        ReadingSetDigest = ReadingSetText.Text(m, "reading_set_digest"),
        Cited = ReadingSetText.Compact(m, "cited"),
        Unused = ReadingSetText.Compact(m, "unused"),
        Counts = ReadingSetText.Compact(m, "counts"),
        CitesDigest = ReadingSetText.Text(m, "cites_digest"),
        Citations = ReadingSetText.ArrayItems(m, "citations").Select(ParseCitation).ToList(),
        Issues = ReadingSetText.ArrayItems(m, "issues").Select(ParseIssue).ToList(),
    };

    private static ReadingSetOperationView ParseOperation(JsonElement m) => new()
    {
        Schema = ReadingSetText.Text(m, "schema"),
        Action = ReadingSetText.Text(m, "action"),
        Ok = ReadingSetText.Text(m, "ok"),
        OkValue = ReadingSetText.Truth(m, "ok"),
        Already = ReadingSetText.Text(m, "already"),
        Changed = ReadingSetText.Text(m, "changed"),
        Confirm = ReadingSetText.Text(m, "confirm"),
        ReadingSetId = ReadingSetText.Text(m, "reading_set_id"),
        ReadingSetDigest = ReadingSetText.Text(m, "reading_set_digest"),
        Path = ReadingSetText.Text(m, "path"),
        TaskId = ReadingSetText.Text(m, "task_id"),
        TaskDigest = ReadingSetText.Text(m, "task_digest"),
        AttachmentPath = ReadingSetText.Text(m, "attachment_path"),
        AttachmentDigest = ReadingSetText.Text(m, "attachment_digest"),
        PreviousReadingSetId = ReadingSetText.Text(m, "previous_reading_set_id"),
        ReceiptDigest = ReadingSetText.Text(m, "receipt_digest"),
    };
}
