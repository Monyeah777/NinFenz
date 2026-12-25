using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.LocalModel;

/// <summary>A-02：LocalModel 的 CoreResponse → typed view 的唯一边界。
/// 顶层 Result 必须为 JSON 对象（否则 null → 页面沿用旧 Err/失败文案）；
/// 字段级读取复刻旧页 S / Arr / as 对象 / is 数组 / Count / ToJsonString 的容错语义，不重算任何 digest/状态。
/// 不构造请求、不调用服务、不碰 UI。
/// </summary>
public static class LocalModelViewParser
{
    private static T? Read<T>(CoreResponse response, Func<JsonElement, T> parse) where T : class
    {
        if (LocalModelText.Root(response) is not { } root) return null;
        try { return parse(root); }
        catch (InvalidOperationException) { return null; }
        catch (NotSupportedException) { return null; }
    }

    /// <summary>local-provider-save / local-provider-show → nf-local-provider/1。</summary>
    public static LocalModelProviderView? Provider(CoreResponse response) => Read(response, ParseProvider);

    /// <summary>local-provider-list → provider 清单。</summary>
    public static LocalModelListView? Listing(CoreResponse response) => Read(response, ParseListing);

    /// <summary>local-model-check → 连通检查结果。</summary>
    public static LocalModelCheckView? Check(CoreResponse response) => Read(response, ParseCheck);

    /// <summary>local-model-run → 运行结果。</summary>
    public static LocalModelRunView? Run(CoreResponse response) => Read(response, ParseRun);

    /// <summary>local-model-show → 已存运行记录。</summary>
    public static LocalModelRunView? RunRecord(CoreResponse response) => Read(response, ParseRunRecord);

    /// <summary>local-model-list → 运行记录清单。</summary>
    public static LocalModelRunListView? RunListing(CoreResponse response) => Read(response, ParseRunListing);

    /// <summary>local-model-verify → 复核结果（ok=false 仍是成功报告）。</summary>
    public static LocalModelVerifyView? Verify(CoreResponse response) => Read(response, ParseVerify);

    private static LocalModelProviderView ParseProvider(JsonElement p) => new()
    {
        Id = LocalModelText.Text(p, "id"),
        Name = LocalModelText.Text(p, "name"),
        Mode = LocalModelText.Text(p, "mode"),
        Model = LocalModelText.Text(p, "model"),
        TimeoutMs = LocalModelText.Text(p, "timeout_ms"),
        EnvAllowlist = LocalModelText.ArrayText(p, "env_allowlist"),
        NetworkPolicy = LocalModelText.Text(p, "network_policy"),
        ProviderCardId = LocalModelText.Text(p, "provider_card_id"),
        ConfigDigest = LocalModelText.Text(p, "config_digest"),
    };

    private static LocalModelProviderInvalidView ParseProviderInvalid(JsonElement b) => new()
    {
        ProviderId = LocalModelText.Text(b, "provider_id"),
        Code = LocalModelText.Text(b, "code"),
        Message = LocalModelText.Text(b, "message"),
        Fix = LocalModelText.Text(b, "fix"),
    };

    private static LocalModelListView ParseListing(JsonElement r) => new()
    {
        Count = LocalModelText.Text(r, "count"),
        InvalidCount = LocalModelText.ArrayCountOrNull(r, "invalid"),
        ListDigest = LocalModelText.Text(r, "list_digest"),
        Providers = LocalModelText.ObjectItems(r, "providers").Select(ParseProvider).ToList(),
        Invalid = LocalModelText.ObjectItems(r, "invalid").Select(ParseProviderInvalid).ToList(),
    };

    private static LocalModelCheckView ParseCheck(JsonElement r) => new()
    {
        Ok = LocalModelText.Text(r, "ok"),
        Status = LocalModelText.Text(r, "status"),
        ProviderId = LocalModelText.Text(r, "provider_id"),
        Mode = LocalModelText.Text(r, "mode"),
        Model = LocalModelText.Text(r, "model"),
        Transport = LocalModelText.Text(r, "transport"),
        Version = LocalModelText.Text(r, "version"),
        Detail = LocalModelText.Text(r, "detail"),
        LatencyMs = LocalModelText.Text(r, "latency_ms"),
        CheckedAt = LocalModelText.Text(r, "checked_at"),
        ConfigDigest = LocalModelText.Text(r, "config_digest"),
        ProviderCardDigest = LocalModelText.Text(r, "provider_card_digest"),
        CheckDigest = LocalModelText.Text(r, "check_digest"),
    };

    private static LocalModelRunView ParseRun(JsonElement r) => new()
    {
        RunId = LocalModelText.Text(r, "run_id"),
        Status = LocalModelText.Text(r, "status"),
        ProviderId = LocalModelText.Text(r, "provider_id"),
        Mode = LocalModelText.Text(r, "mode"),
        Model = LocalModelText.Text(r, "model"),
        TaskId = LocalModelText.Text(r, "task_id"),
        TaskDigest = LocalModelText.Text(r, "task_digest"),
        ContextCallId = LocalModelText.Text(r, "context_call_id"),
        ContextDigest = LocalModelText.Text(r, "context_digest"),
        ContextChars = LocalModelText.Text(r, "context_chars"),
        OutputDigest = LocalModelText.Text(r, "output_digest"),
        DurationMs = LocalModelText.Text(r, "duration_ms"),
        RunDigest = LocalModelText.Text(r, "run_digest"),
        Usage = LocalModelText.JsonOr(r, "usage", "{}"),
        Network = LocalModelText.JsonOr(r, "network", "{}"),
        Output = LocalModelText.JsonOr(r, "output", "null"),
    };

    private static LocalModelRunView ParseRunRecord(JsonElement r) => new()
    {
        RunId = LocalModelText.Text(r, "run_id"),
        Status = LocalModelText.Text(r, "status"),
        ProviderId = LocalModelText.Text(r, "provider_id"),
        Mode = LocalModelText.Text(r, "mode"),
        Model = LocalModelText.Text(r, "model"),
        TaskId = LocalModelText.Text(r, "task_id"),
        TaskDigest = LocalModelText.Text(r, "task_digest"),
        ContextCallId = LocalModelText.Text(r, "context_call_id"),
        ContextDigest = LocalModelText.Text(r, "context_digest"),
        OutputDigest = LocalModelText.Text(r, "output_digest"),
        RunDigest = LocalModelText.Text(r, "run_digest"),
        At = LocalModelText.Text(r, "at"),
        By = LocalModelText.Text(r, "by"),
        Reason = LocalModelText.Text(r, "reason"),
        Output = LocalModelText.JsonOr(r, "output", "null"),
    };

    private static LocalModelRunSummaryView ParseRunSummary(JsonElement x) => new()
    {
        RunId = LocalModelText.Text(x, "run_id"),
        ProviderId = LocalModelText.Text(x, "provider_id"),
        Model = LocalModelText.Text(x, "model"),
        Status = LocalModelText.Text(x, "status"),
        RunDigest = LocalModelText.Text(x, "run_digest"),
    };

    private static LocalModelRunInvalidView ParseRunInvalid(JsonElement b) => new()
    {
        RunId = LocalModelText.Text(b, "run_id"),
        Code = LocalModelText.Text(b, "code"),
        Message = LocalModelText.Text(b, "message"),
        Fix = LocalModelText.Text(b, "fix"),
    };

    private static LocalModelRunListView ParseRunListing(JsonElement r) => new()
    {
        Count = LocalModelText.Text(r, "count"),
        InvalidCount = LocalModelText.ArrayCountOrNull(r, "invalid"),
        ListDigest = LocalModelText.Text(r, "list_digest"),
        Runs = LocalModelText.ObjectItems(r, "runs").Select(ParseRunSummary).ToList(),
        Invalid = LocalModelText.ObjectItems(r, "invalid").Select(ParseRunInvalid).ToList(),
    };

    private static LocalModelIssueView ParseIssue(JsonElement i) => new()
    {
        Code = LocalModelText.Text(i, "code"),
        Path = LocalModelText.Text(i, "path"),
        Message = LocalModelText.Text(i, "message"),
        Fix = LocalModelText.Text(i, "fix"),
    };

    private static LocalModelVerifyView ParseVerify(JsonElement r) => new()
    {
        Ok = LocalModelText.Text(r, "ok"),
        OkStrict = LocalModelText.StrictTrue(r, "ok"),
        Source = LocalModelText.Text(r, "source"),
        RunId = LocalModelText.Text(r, "run_id"),
        RunDigest = LocalModelText.Text(r, "run_digest"),
        RecomputedRunDigest = LocalModelText.Text(r, "recomputed_run_digest"),
        VerifyDigest = LocalModelText.Text(r, "verify_digest"),
        Issues = LocalModelText.ObjectItems(r, "issues").Select(ParseIssue).ToList(),
    };
}
