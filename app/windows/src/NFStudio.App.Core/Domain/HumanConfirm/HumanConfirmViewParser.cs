using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.HumanConfirm;

/// <summary>A-02：HumanConfirm 的 CoreResponse → typed view 的唯一读边界。
/// 顶层 Result 必须为 JSON 对象（否则 null → 页面沿用旧 Err/失败文案）；
/// 字段级读取复刻旧页 S / Truth / as 对象 / is 数组 / Count / [0] 的容错语义，不重算任何 digest/状态。
/// 不构造请求、不调用服务、不碰 UI。</summary>
public static class HumanConfirmViewParser
{
    private static T? Read<T>(CoreResponse response, Func<JsonElement, T> parse) where T : class
    {
        if (HumanConfirmText.Root(response) is not { } root) return null;
        try { return parse(root); }
        catch (InvalidOperationException) { return null; }
        catch (NotSupportedException) { return null; }
    }

    /// <summary>human-confirm / human-confirm-batch → nf-human-confirm-operation/1。</summary>
    public static HumanConfirmOperationView? Operation(CoreResponse response) => Read(response, ParseOperation);

    /// <summary>human-confirm-show → nf-human-confirmation/1。</summary>
    public static HumanConfirmConfirmationView? Confirmation(CoreResponse response) => Read(response, ParseConfirmation);

    /// <summary>human-confirm-verify → nf-human-confirm-verify/1。</summary>
    public static HumanConfirmVerifyView? Verify(CoreResponse response) => Read(response, ParseVerify);

    /// <summary>human-confirm-list → nf-human-confirmation-list/1。</summary>
    public static HumanConfirmListView? Listing(CoreResponse response) => Read(response, ParseListing);

    /// <summary>human-gate → nf-human-gate/1。</summary>
    public static HumanConfirmGateView? Gate(CoreResponse response) => Read(response, ParseGate);

    /// <summary>human-gate-apply → nf-human-gate-action/1。</summary>
    public static HumanConfirmGateApplyView? GateApply(CoreResponse response) => Read(response, ParseGateApply);

    private static HumanConfirmPrincipalView ParsePrincipal(JsonElement m) => new()
    {
        Id = HumanConfirmText.Text(m, "id"),
        Kind = HumanConfirmText.Text(m, "kind"),
        Name = HumanConfirmText.Text(m, "name"),
        Role = HumanConfirmText.Text(m, "role"),
    };

    private static HumanConfirmSubjectView ParseSubject(JsonElement m) => new()
    {
        Kind = HumanConfirmText.Text(m, "kind"),
        Id = HumanConfirmText.Text(m, "id"),
        Digest = HumanConfirmText.Text(m, "digest"),
    };

    /// <summary>旧页 `var sub = s["subject"] ?? s;` 的 typed 等价：subject 属性存在且非 null 时读该对象，否则读 s 自身。</summary>
    private static HumanConfirmSubjectView ParseWrappedSubject(JsonElement s)
    {
        if (s.ValueKind == JsonValueKind.Object && s.TryGetProperty("subject", out var wrapped) &&
            wrapped.ValueKind is not (JsonValueKind.Null or JsonValueKind.Undefined))
            return ParseSubject(wrapped);
        return ParseSubject(s);
    }

    private static HumanConfirmOperationView ParseOperation(JsonElement m) => new()
    {
        Schema = HumanConfirmText.Text(m, "schema"),
        Action = HumanConfirmText.Text(m, "action"),
        Already = HumanConfirmText.Text(m, "already"),
        Changed = HumanConfirmText.Text(m, "changed"),
        Confirm = HumanConfirmText.Text(m, "confirm"),
        At = HumanConfirmText.Text(m, "at"),
        Principal = HumanConfirmText.Object(m, "principal") is { } p ? ParsePrincipal(p) : new HumanConfirmPrincipalView(),
        Reason = HumanConfirmText.Text(m, "reason"),
        Method = HumanConfirmText.Text(m, "method"),
        BatchId = HumanConfirmText.Text(m, "batch_id"),
        Count = HumanConfirmText.Text(m, "count"),
        ReceiptDigest = HumanConfirmText.Text(m, "receipt_digest"),
        FirstConfirmationId = HumanConfirmText.FirstText(m, "confirmation_ids"),
        ConfirmationIds = HumanConfirmText.ArrayItems(m, "confirmation_ids").Select(x => HumanConfirmText.Text(x)).ToList(),
        Subjects = HumanConfirmText.ArrayItems(m, "subjects").Select(ParseWrappedSubject).ToList(),
    };

    private static HumanConfirmConfirmationView ParseConfirmation(JsonElement m) => new()
    {
        Schema = HumanConfirmText.Text(m, "schema"),
        Id = HumanConfirmText.Text(m, "id"),
        Principal = HumanConfirmText.Object(m, "principal") is { } p ? ParsePrincipal(p) : new HumanConfirmPrincipalView(),
        At = HumanConfirmText.Text(m, "at"),
        Reason = HumanConfirmText.Text(m, "reason"),
        Method = HumanConfirmText.Text(m, "method"),
        BatchId = HumanConfirmText.Text(m, "batch_id"),
        Subject = HumanConfirmText.Object(m, "subject") is { } s ? ParseSubject(s) : new HumanConfirmSubjectView(),
        ConfirmationDigest = HumanConfirmText.Text(m, "confirmation_digest"),
    };

    private static HumanConfirmBatchView ParseBatch(JsonElement m) => new()
    {
        BatchId = HumanConfirmText.Text(m, "batch_id"),
        Principal = HumanConfirmText.Object(m, "principal") is { } p ? ParsePrincipal(p) : new HumanConfirmPrincipalView(),
        At = HumanConfirmText.Text(m, "at"),
        Reason = HumanConfirmText.Text(m, "reason"),
        SubjectDigests = HumanConfirmText.ArrayItems(m, "subject_digests").Select(x => HumanConfirmText.Text(x)).ToList(),
    };

    private static HumanConfirmInvalidView ParseInvalid(JsonElement m) => new()
    {
        Path = HumanConfirmText.Text(m, "path"),
        Code = HumanConfirmText.Text(m, "code"),
        Message = HumanConfirmText.Text(m, "message"),
    };

    private static HumanConfirmVerifyIssueView ParseVerifyIssue(JsonElement m) => new()
    {
        Code = HumanConfirmText.Text(m, "code"),
        Path = HumanConfirmText.Text(m, "path"),
        Message = HumanConfirmText.Text(m, "message"),
    };

    private static HumanConfirmVerifyView ParseVerify(JsonElement m) => new()
    {
        Schema = HumanConfirmText.Text(m, "schema"),
        Ok = HumanConfirmText.Text(m, "ok"),
        OkValue = HumanConfirmText.Truth(m, "ok"),
        ConfirmationId = HumanConfirmText.Text(m, "confirmation_id"),
        ConfirmationDigest = HumanConfirmText.Text(m, "confirmation_digest"),
        RecomputedDigest = HumanConfirmText.Text(m, "recomputed_digest"),
        Issues = HumanConfirmText.ArrayItems(m, "issues").Select(ParseVerifyIssue).ToList(),
    };

    private static HumanConfirmListView ParseListing(JsonElement m) => new()
    {
        Schema = HumanConfirmText.Text(m, "schema"),
        Count = HumanConfirmText.Text(m, "count"),
        InvalidCount = HumanConfirmText.Text(m, "invalid_count"),
        Ok = HumanConfirmText.Text(m, "ok"),
        OkValue = HumanConfirmText.Truth(m, "ok"),
        ListDigest = HumanConfirmText.Text(m, "list_digest"),
        Confirmations = HumanConfirmText.ArrayItems(m, "confirmations").Select(ParseConfirmation).ToList(),
        Batches = HumanConfirmText.ArrayItems(m, "batches").Select(ParseBatch).ToList(),
        Invalid = HumanConfirmText.ArrayItems(m, "invalid").Select(ParseInvalid).ToList(),
    };

    private static HumanConfirmGateConfirmationView ParseGateConfirmation(JsonElement m) => new()
    {
        Principal = HumanConfirmText.Object(m, "principal") is { } p ? ParsePrincipal(p) : new HumanConfirmPrincipalView(),
        At = HumanConfirmText.Text(m, "at"),
        Reason = HumanConfirmText.Text(m, "reason"),
        Method = HumanConfirmText.Text(m, "method"),
    };

    private static HumanConfirmGateSubjectView ParseGateSubject(JsonElement m) => new()
    {
        State = HumanConfirmText.Text(m, "state"),
        Subject = HumanConfirmText.Object(m, "subject") is { } s ? ParseSubject(s) : new HumanConfirmSubjectView(),
        AiOrigin = HumanConfirmText.Text(m, "ai_origin"),
        Reason = HumanConfirmText.Text(m, "reason"),
        Confirmations = HumanConfirmText.ArrayItems(m, "confirmations").Select(ParseGateConfirmation).ToList(),
    };

    private static HumanConfirmGateSummaryView ParseGateSummary(JsonElement m) => new()
    {
        Missing = HumanConfirmText.Text(m, "missing"),
        Confirmed = HumanConfirmText.Text(m, "confirmed"),
        NonAi = HumanConfirmText.Text(m, "non_ai"),
    };

    private static HumanConfirmGateView ParseGate(JsonElement m) => new()
    {
        Schema = HumanConfirmText.Text(m, "schema"),
        Action = HumanConfirmText.Text(m, "action"),
        Decision = HumanConfirmText.Text(m, "decision"),
        Allowed = HumanConfirmText.Text(m, "allowed"),
        AllowedValue = HumanConfirmText.Truth(m, "allowed"),
        Blocked = HumanConfirmText.Text(m, "blocked"),
        Summary = HumanConfirmText.Object(m, "summary") is { } s ? ParseGateSummary(s) : null,
        Reasons = HumanConfirmText.Text(m, "reasons"),
        GateDigest = HumanConfirmText.Text(m, "gate_digest"),
        Subjects = HumanConfirmText.ArrayItems(m, "subjects").Select(ParseGateSubject).ToList(),
    };

    private static HumanConfirmGateApplyView ParseGateApply(JsonElement m) => new()
    {
        Schema = HumanConfirmText.Text(m, "schema"),
        Action = HumanConfirmText.Text(m, "action"),
        Id = HumanConfirmText.Text(m, "id"),
        Already = HumanConfirmText.Text(m, "already"),
        By = HumanConfirmText.Text(m, "by"),
        Reason = HumanConfirmText.Text(m, "reason"),
        GateDigest = HumanConfirmText.Text(m, "gate_digest"),
        ActionDigest = HumanConfirmText.Text(m, "action_digest"),
    };
}
