using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Context;

/// <summary>A-02：ContextService 的 CoreResponse → typed view 的唯一边界。
/// 顶层 Result 必须为 JSON 对象（否则 null → 页面沿用旧 Err/失败文案）；
/// 字段级读取复刻旧页 S / Truth / as 对象 / is 数组 / Count 的容错语义，展示列表只收对象项。
/// 不重算任何 digest/token/裁剪判定，只把 core 的输出读成 typed view。</summary>
public static class ContextViewParser
{
    private static T? Read<T>(CoreResponse response, Func<JsonElement, T> parse) where T : class
    {
        if (ContextText.Root(response) is not { } root) return null;
        try { return parse(root); }
        catch (InvalidOperationException) { return null; }
        catch (NotSupportedException) { return null; }
    }

    /// <summary>context-assemble / context-show → nf-context-manifest/1。</summary>
    public static ContextManifestView? Manifest(CoreResponse response) => Read(response, ParseManifest);

    /// <summary>context-list → nf-context-list/1。</summary>
    public static ContextListView? Listing(CoreResponse response) => Read(response, ParseListing);

    /// <summary>context-verify → nf-context-verify/1。</summary>
    public static ContextVerifyView? Verify(CoreResponse response) => Read(response, ParseVerify);

    private static ContextTokenEstimateView? ParseTokenEstimate(JsonElement m)
    {
        if (ContextText.Object(m, "token_estimate") is not { } te) return null;
        return new ContextTokenEstimateView
        {
            Method = ContextText.Text(te, "method"),
            Version = ContextText.Text(te, "version"),
        };
    }

    private static ContextItemView ParseItem(JsonElement it) => new()
    {
        Order = ContextText.Text(it, "order"),
        Kind = ContextText.Text(it, "kind"),
        Ref = ContextText.Text(it, "ref"),
        Included = ContextText.Truth(it, "included"),
        Truncated = ContextText.Truth(it, "truncated"),
        Tokens = ContextText.Text(it, "tokens"),
        FullTokens = ContextText.Text(it, "full_tokens"),
        Reason = ContextText.Text(it, "reason"),
        Source = ContextText.Text(it, "source"),
        Path = ContextText.Text(it, "path"),
        Digest = ContextText.Text(it, "digest"),
        TextDigest = ContextText.Text(it, "text_digest"),
    };

    private static ContextDecisionView ParseDecision(JsonElement d) => new()
    {
        ItemRef = ContextText.Text(d, "item_ref"),
        Action = ContextText.Text(d, "action"),
        BeforeTokens = ContextText.Text(d, "before_tokens"),
        AfterTokens = ContextText.Text(d, "after_tokens"),
        Reason = ContextText.Text(d, "reason"),
    };

    private static ContextSkippedView ParseSkipped(JsonElement s) => new()
    {
        Field = ContextText.Text(s, "field"),
        Kind = ContextText.Text(s, "kind"),
        Id = ContextText.Text(s, "id"),
        Reason = ContextText.Text(s, "reason"),
        Path = ContextText.Text(s, "path"),
        Digest = ContextText.Text(s, "digest"),
    };

    private static ContextManifestView ParseManifest(JsonElement m) => new()
    {
        Id = ContextText.Text(m, "id"),
        CallId = ContextText.Text(m, "call_id"),
        TaskId = ContextText.Text(m, "task_id"),
        TokenBudget = ContextText.Text(m, "token_budget"),
        TokensUsed = ContextText.Text(m, "tokens_used"),
        Strategy = ContextText.Text(m, "strategy"),
        TokenEstimate = ParseTokenEstimate(m),
        At = ContextText.Text(m, "at"),
        By = ContextText.Text(m, "by"),
        ContextDigest = ContextText.Text(m, "context_digest"),
        TaskDigest = ContextText.Text(m, "task_digest"),
        ContextText = ContextText.Text(m, "context_text"),
        ItemCount = ContextText.ArrayCount(m, "items"),
        SkippedCount = ContextText.ArrayCount(m, "skipped"),
        Items = ContextText.ObjectItems(m, "items").Select(ParseItem).ToList(),
        Decisions = ContextText.ObjectItems(m, "decisions").Select(ParseDecision).ToList(),
        Skipped = ContextText.ObjectItems(m, "skipped").Select(ParseSkipped).ToList(),
    };

    private static ContextIssueView ParseIssue(JsonElement i) => new()
    {
        Code = ContextText.Text(i, "code"),
        Path = ContextText.Text(i, "path"),
        Message = ContextText.Text(i, "message"),
        Fix = ContextText.Text(i, "fix"),
    };

    private static ContextInvalidView ParseInvalid(JsonElement i) => new()
    {
        Path = ContextText.Text(i, "path"),
        Code = ContextText.Text(i, "code"),
        Message = ContextText.Text(i, "message"),
        Fix = ContextText.Text(i, "fix"),
    };

    private static ContextListEntryView ParseListEntry(JsonElement m) => new()
    {
        CallId = ContextText.Text(m, "call_id"),
        Id = ContextText.Text(m, "id"),
        TaskId = ContextText.Text(m, "task_id"),
        TokensUsed = ContextText.Text(m, "tokens_used"),
        TokenBudget = ContextText.Text(m, "token_budget"),
        ItemCount = ContextText.Text(m, "item_count"),
        IncludedCount = ContextText.Text(m, "included_count"),
        TruncatedCount = ContextText.Text(m, "truncated_count"),
        DroppedCount = ContextText.Text(m, "dropped_count"),
        ContextDigest = ContextText.Text(m, "context_digest"),
        At = ContextText.Text(m, "at"),
        By = ContextText.Text(m, "by"),
    };

    private static ContextListView ParseListing(JsonElement r) => new()
    {
        Count = ContextText.Text(r, "count"),
        ListDigest = ContextText.Text(r, "list_digest"),
        InvalidCount = ContextText.ArrayCount(r, "invalid"),
        Manifests = ContextText.ObjectItems(r, "manifests").Select(ParseListEntry).ToList(),
        Invalid = ContextText.ObjectItems(r, "invalid").Select(ParseInvalid).ToList(),
    };

    private static ContextVerifyManifestView ParseVerifyManifest(JsonElement m) => new()
    {
        Ok = ContextText.Truth(m, "ok"),
        Path = ContextText.Text(m, "path"),
        CallId = ContextText.Text(m, "call_id"),
        ContextDigest = ContextText.Text(m, "context_digest"),
    };

    private static ContextVerifyView ParseVerify(JsonElement r) => new()
    {
        Ok = ContextText.Text(r, "ok"),
        Checked = ContextText.Text(r, "checked"),
        VerifyDigest = ContextText.Text(r, "verify_digest"),
        Manifests = ContextText.ObjectItems(r, "manifests").Select(ParseVerifyManifest).ToList(),
        Issues = ContextText.ObjectItems(r, "issues").Select(ParseIssue).ToList(),
    };
}
