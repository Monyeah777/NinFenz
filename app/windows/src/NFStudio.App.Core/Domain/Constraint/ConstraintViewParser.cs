using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Constraint;

/// <summary>A-02：ConstraintService 的 CoreResponse → typed view 的唯一边界。
/// 顶层 Result 必须为 JSON 对象（否则 null → 页面沿用旧 Err/失败文案）；
/// 字段级读取复刻旧页 S / Truth / as 对象 / is 数组 / Count 的容错语义，数组只保留对象项。
/// 不重算任何 digest/判定/定位，只把 core 的输出读成 typed view。</summary>
public static class ConstraintViewParser
{
    private static T? Read<T>(CoreResponse response, Func<JsonElement, T> parse) where T : class
    {
        if (ConstraintText.Root(response) is not { } root) return null;
        try { return parse(root); }
        catch (InvalidOperationException) { return null; }
        catch (NotSupportedException) { return null; }
    }

    /// <summary>constraint-pack-list → nf-constraint-list/1。</summary>
    public static ConstraintListView? List(CoreResponse response) => Read(response, ParseList);

    /// <summary>constraint-pack-show → nf-constraint-pack/1。</summary>
    public static ConstraintPackView? Pack(CoreResponse response) => Read(response, ParsePack);

    /// <summary>constraint-eval（文本或输出对象）→ nf-constraint-report/1。</summary>
    public static ConstraintReportView? Report(CoreResponse response) => Read(response, ParseReport);

    /// <summary>constraint-attach → nf-constraint-attachment/1。</summary>
    public static ConstraintAttachView? Attach(CoreResponse response) => Read(response, ParseAttach);

    private static ConstraintPackSummaryView ParsePackSummary(JsonElement p) => new()
    {
        Id = ConstraintText.Text(p, "id"),
        Version = ConstraintText.Text(p, "version"),
        Title = ConstraintText.Text(p, "title"),
        RuleCount = ConstraintText.Text(p, "rule_count"),
        EnabledRuleCount = ConstraintText.Text(p, "enabled_rule_count"),
        PackDigest = ConstraintText.Text(p, "pack_digest"),
    };

    private static ConstraintInvalidView ParseInvalid(JsonElement i) => new()
    {
        Path = ConstraintText.Text(i, "path"),
        Code = ConstraintText.Text(i, "code"),
        Message = ConstraintText.Text(i, "message"),
        Fix = ConstraintText.Text(i, "fix"),
    };

    private static ConstraintListView ParseList(JsonElement r) => new()
    {
        Count = ConstraintText.Text(r, "count"),
        ListDigest = ConstraintText.Text(r, "list_digest"),
        InvalidCount = ConstraintText.ArrayCount(r, "invalid"),
        Invalid = ConstraintText.ObjectItems(r, "invalid").Select(ParseInvalid).ToList(),
        Packs = ConstraintText.ObjectItems(r, "packs").Select(ParsePackSummary).ToList(),
    };

    private static ConstraintRuleView ParseRule(JsonElement r) => new()
    {
        Id = ConstraintText.Text(r, "id"),
        Level = ConstraintText.Text(r, "level"),
        Kind = ConstraintText.Text(r, "kind"),
        Enabled = ConstraintText.Truth(r, "enabled"),
        Message = ConstraintText.Text(r, "message"),
        Fix = ConstraintText.Text(r, "fix"),
        ParamsJson = ConstraintText.RawOr(r, "params", "{}"),
    };

    private static ConstraintPackView ParsePack(JsonElement r) => new()
    {
        Id = ConstraintText.Text(r, "id"),
        Version = ConstraintText.Text(r, "version"),
        Title = ConstraintText.Text(r, "title"),
        PackDigest = ConstraintText.Text(r, "pack_digest"),
        RuleCount = ConstraintText.ArrayCount(r, "rules"),
        Rules = ConstraintText.ObjectItems(r, "rules").Select(ParseRule).ToList(),
    };

    private static ConstraintReportCountsView? ParseCounts(JsonElement r)
    {
        if (ConstraintText.Object(r, "counts") is not { } c) return null;
        return new ConstraintReportCountsView
        {
            Violations = ConstraintText.Text(c, "violations"),
            Errors = ConstraintText.Text(c, "errors"),
            Warnings = ConstraintText.Text(c, "warnings"),
            RulesChecked = ConstraintText.Text(c, "rules_checked"),
            RulesDisabled = ConstraintText.Text(c, "rules_disabled"),
        };
    }

    private static ConstraintReportPackView ParseReportPack(JsonElement p) => new()
    {
        Id = ConstraintText.Text(p, "id"),
        Version = ConstraintText.Text(p, "version"),
        PackDigest = ConstraintText.Text(p, "pack_digest"),
        RuleCount = ConstraintText.Text(p, "rule_count"),
        EnabledRuleCount = ConstraintText.Text(p, "enabled_rule_count"),
    };

    private static ConstraintReportRuleView ParseReportRule(JsonElement r) => new()
    {
        RuleId = ConstraintText.Text(r, "rule_id"),
        Level = ConstraintText.Text(r, "level"),
        Kind = ConstraintText.Text(r, "kind"),
        Status = ConstraintText.Text(r, "status"),
        Violations = ConstraintText.Text(r, "violations"),
        DisabledBy = ConstraintText.Text(r, "disabled_by"),
    };

    private static ConstraintReportTargetView? ParseTarget(JsonElement r)
    {
        if (ConstraintText.Object(r, "target") is not { } t) return null;
        return new ConstraintReportTargetView
        {
            Kind = ConstraintText.Text(t, "kind"),
            Digest = ConstraintText.Text(t, "digest"),
        };
    }

    private static ConstraintViolationView ParseViolation(JsonElement v) => new()
    {
        Severity = ConstraintText.Text(v, "severity"),
        Code = ConstraintText.Text(v, "code"),
        RuleId = ConstraintText.Text(v, "rule_id"),
        RuleKind = ConstraintText.Text(v, "rule_kind"),
        Level = ConstraintText.Text(v, "level"),
        PackId = ConstraintText.Text(v, "pack_id"),
        PackVersion = ConstraintText.Text(v, "pack_version"),
        Path = ConstraintText.Text(v, "path"),
        HasOffset = ConstraintText.HasValue(v, "offset"),
        Offset = ConstraintText.Text(v, "offset"),
        Line = ConstraintText.Text(v, "line"),
        Column = ConstraintText.Text(v, "column"),
        Match = ConstraintText.Text(v, "match"),
        Context = ConstraintText.Text(v, "context"),
        Expected = ConstraintText.Text(v, "expected"),
        Found = ConstraintText.Text(v, "found"),
        Message = ConstraintText.Text(v, "message"),
        Fix = ConstraintText.Text(v, "fix"),
    };

    private static ConstraintReportView ParseReport(JsonElement r) => new()
    {
        Passed = ConstraintText.Truth(r, "passed"),
        Truncated = ConstraintText.Text(r, "truncated"),
        ReportDigest = ConstraintText.Text(r, "report_digest"),
        Counts = ParseCounts(r),
        Packs = ConstraintText.ObjectItems(r, "packs").Select(ParseReportPack).ToList(),
        Rules = ConstraintText.ObjectItems(r, "rules").Select(ParseReportRule).ToList(),
        Target = ParseTarget(r),
        DisabledRules = ConstraintText.ArrayText(r, "disabled_rules"),
        Violations = ConstraintText.ObjectItems(r, "violations").Select(ParseViolation).ToList(),
        RawViolationCount = ConstraintText.ArrayCount(r, "violations"),
    };

    private static ConstraintAttachmentView? ParseAttachment(JsonElement r)
    {
        if (ConstraintText.Object(r, "attachment") is not { } a) return null;
        return new ConstraintAttachmentView
        {
            Id = ConstraintText.Text(a, "id"),
            Version = ConstraintText.Text(a, "version"),
            Digest = ConstraintText.Text(a, "digest"),
            DisabledRules = ConstraintText.ArrayText(a, "disabled_rules"),
        };
    }

    private static ConstraintAttachView ParseAttach(JsonElement r) => new()
    {
        TargetKind = ConstraintText.Text(r, "target_kind"),
        PreviousTargetId = ConstraintText.Text(r, "previous_target_id"),
        TargetId = ConstraintText.Text(r, "target_id"),
        Already = ConstraintText.Text(r, "already"),
        Changed = ConstraintText.Text(r, "changed"),
        Attachment = ParseAttachment(r),
        TargetPath = ConstraintText.Text(r, "target_path"),
        TargetDigest = ConstraintText.Text(r, "target_digest"),
        ReceiptDigest = ConstraintText.Text(r, "receipt_digest"),
    };
}
