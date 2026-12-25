namespace NFStudio.App.Core.Domain.Constraint;

/// <summary>A-02：ConstraintPage 的 typed 读面（nf-constraint-list/1 · nf-constraint-pack/1 · nf-constraint-report/1 · nf-constraint-attachment/1）。
/// 文本字段沿用旧 PageUi.S 语义（字符串原文；其它 JSON 值紧凑文本；缺键/null 为空），
/// 由 ConstraintViewParser 在边界一次读定，页面不再接触 JSON 节点。</summary>
public sealed record ConstraintPackSummaryView
{
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string Title { get; init; } = "";
    public string RuleCount { get; init; } = "";
    public string EnabledRuleCount { get; init; } = "";
    public string PackDigest { get; init; } = "";
}

/// <summary>constraint-pack-list 的 invalid[] 项（坏/被改/改名/非归一化）。</summary>
public sealed record ConstraintInvalidView
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>constraint-pack-list 响应。InvalidCount 是旧页 (invalid as 数组)?.Count ?? 0（含非对象项）；Invalid 只含对象项。</summary>
public sealed record ConstraintListView
{
    public string Count { get; init; } = "";
    public string ListDigest { get; init; } = "";
    public int InvalidCount { get; init; }
    public IReadOnlyList<ConstraintInvalidView> Invalid { get; init; } = Array.Empty<ConstraintInvalidView>();
    public IReadOnlyList<ConstraintPackSummaryView> Packs { get; init; } = Array.Empty<ConstraintPackSummaryView>();
}

/// <summary>constraint-pack-show 的 rules[]。Enabled 复刻旧 PageUi.Truth（bool true 或字符串 true，大小写不敏感）。
/// ParamsJson 复刻旧 `params?.ToJsonString() ?? "{}"`；缺失/JSON null 为 "{}"。</summary>
public sealed record ConstraintRuleView
{
    public string Id { get; init; } = "";
    public string Level { get; init; } = "";
    public string Kind { get; init; } = "";
    public bool Enabled { get; init; }
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
    public string ParamsJson { get; init; } = "{}";
}

/// <summary>constraint-pack-show 响应。RuleCount 是旧页 (rules as 数组)?.Count ?? 0（含非对象项）；Rules 只含对象项。</summary>
public sealed record ConstraintPackView
{
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string Title { get; init; } = "";
    public string PackDigest { get; init; } = "";
    public int RuleCount { get; init; }
    public IReadOnlyList<ConstraintRuleView> Rules { get; init; } = Array.Empty<ConstraintRuleView>();
}

/// <summary>constraint-eval 报告的 counts 对象；counts 不是对象时为 null，页面按旧 S(null)="" 显示。</summary>
public sealed record ConstraintReportCountsView
{
    public string Violations { get; init; } = "";
    public string Errors { get; init; } = "";
    public string Warnings { get; init; } = "";
    public string RulesChecked { get; init; } = "";
    public string RulesDisabled { get; init; } = "";
}

/// <summary>constraint-eval 报告的 packs[] 项。</summary>
public sealed record ConstraintReportPackView
{
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string PackDigest { get; init; } = "";
    public string RuleCount { get; init; } = "";
    public string EnabledRuleCount { get; init; } = "";
}

/// <summary>constraint-eval 报告的 rules[] 项。</summary>
public sealed record ConstraintReportRuleView
{
    public string RuleId { get; init; } = "";
    public string Level { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Status { get; init; } = "";
    public string Violations { get; init; } = "";
    public string DisabledBy { get; init; } = "";
}

/// <summary>constraint-eval 报告的 target 对象；target 不是对象时为 null。</summary>
public sealed record ConstraintReportTargetView
{
    public string Kind { get; init; } = "";
    public string Digest { get; init; } = "";
}

/// <summary>constraint-eval 报告的 violations[] 项。HasOffset 复刻旧 `v["offset"] is null`：缺失或 JSON null 为假。
/// 缺失必需词（结构类）无位置；禁止词等带 offset/line/column/match/context。</summary>
public sealed record ConstraintViolationView
{
    public string Severity { get; init; } = "";
    public string Code { get; init; } = "";
    public string RuleId { get; init; } = "";
    public string RuleKind { get; init; } = "";
    public string Level { get; init; } = "";
    public string PackId { get; init; } = "";
    public string PackVersion { get; init; } = "";
    public string Path { get; init; } = "";
    public bool HasOffset { get; init; }
    public string Offset { get; init; } = "";
    public string Line { get; init; } = "";
    public string Column { get; init; } = "";
    public string Match { get; init; } = "";
    public string Context { get; init; } = "";
    public string Expected { get; init; } = "";
    public string Found { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>constraint-eval 报告。Passed 复刻旧 PageUi.Truth（bool true 或字符串 true）；
/// RawViolationCount 是旧页选中首条前的 (violations as 数组).Count（含非对象项）；Violations 只含对象项。</summary>
public sealed record ConstraintReportView
{
    public bool Passed { get; init; }
    public string Truncated { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public ConstraintReportCountsView? Counts { get; init; }
    public IReadOnlyList<ConstraintReportPackView> Packs { get; init; } = Array.Empty<ConstraintReportPackView>();
    public IReadOnlyList<ConstraintReportRuleView> Rules { get; init; } = Array.Empty<ConstraintReportRuleView>();
    public ConstraintReportTargetView? Target { get; init; }
    public IReadOnlyList<string> DisabledRules { get; init; } = Array.Empty<string>();
    public IReadOnlyList<ConstraintViolationView> Violations { get; init; } = Array.Empty<ConstraintViolationView>();
    public int RawViolationCount { get; init; }
}

/// <summary>constraint-attach 回执里的 attachment 对象；不是对象时为 null。</summary>
public sealed record ConstraintAttachmentView
{
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string Digest { get; init; } = "";
    public IReadOnlyList<string> DisabledRules { get; init; } = Array.Empty<string>();
}

/// <summary>constraint-attach 回执。already/changed 按旧 S() 显示为文本（true/false，非 bool 原样紧凑文本）。
/// Attachment 只接受对象；Attachment 为空时页面按旧 attachment?. 语义显示空串与空禁用列表。</summary>
public sealed record ConstraintAttachView
{
    public string TargetKind { get; init; } = "";
    public string PreviousTargetId { get; init; } = "";
    public string TargetId { get; init; } = "";
    public string Already { get; init; } = "";
    public string Changed { get; init; } = "";
    public ConstraintAttachmentView? Attachment { get; init; }
    public string TargetPath { get; init; } = "";
    public string TargetDigest { get; init; } = "";
    public string ReceiptDigest { get; init; } = "";
}
