namespace NFStudio.App.Core.Domain.DeliveryForm;

/// <summary>A-02：DeliveryFormPage 读/展示/校验路径的 typed view（只承载 form-list / form-show / form-check 核心返回值，不复算 digest/结论）。
/// 文本字段保留旧 PageUi.S 的取值形态：缺键/null 为空串，字符串原文，其它 JSON 值紧凑文本。</summary>
public sealed record DeliveryFormEntryView
{
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string Title { get; init; } = "";
    public string SourceKind { get; init; } = "";
    public string SourcePackId { get; init; } = "";
    public string SourcePath { get; init; } = "";
    public string FormDigest { get; init; } = "";
    public string RequiredUnitsText { get; init; } = "";
    public string OrderText { get; init; } = "";
    public string TargetFormatsText { get; init; } = "";
    /// <summary>旧页 list 标签的 formats：仅 target_formats 是数组时取 ToString() 的缩进文本，否则空串。</summary>
    public string TargetFormatsPretty { get; init; } = "";
    public string ChecksText { get; init; } = "";
    public int RequiredUnitCount { get; init; }
}

public sealed record DeliveryFormConflictView
{
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record DeliveryFormInvalidView
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record DeliveryFormRegistryView
{
    public string RegistryDigest { get; init; } = "";
    public string CountsForms { get; init; } = "";
    public string CountsConflicts { get; init; } = "";
    public string CountsInvalid { get; init; } = "";
    /// <summary>旧页 _forms.Count：forms 数组的原始长度（含非对象条目）；非数组/缺失为 0。</summary>
    public int FormsCount { get; init; }
    public IReadOnlyList<DeliveryFormEntryView> Forms { get; init; } = Array.Empty<DeliveryFormEntryView>();
    public IReadOnlyList<DeliveryFormConflictView> Conflicts { get; init; } = Array.Empty<DeliveryFormConflictView>();
    public IReadOnlyList<DeliveryFormInvalidView> Invalids { get; init; } = Array.Empty<DeliveryFormInvalidView>();
}

public sealed record DeliveryFormCheckIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string UnitId { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record DeliveryFormCheckView
{
    /// <summary>旧页 passed 的严格判读：仅 JSON true 为真。</summary>
    public bool Passed { get; init; }
    public string CheckDigest { get; init; } = "";
    public string FormDigest { get; init; } = "";
    public string FormId { get; init; } = "";
    public string FormVersion { get; init; } = "";
    /// <summary>旧页 issues 数组的原始长度（含非对象条目），用于状态/错误摘要计数。</summary>
    public int IssueCount { get; init; }
    public IReadOnlyList<DeliveryFormCheckIssueView> Issues { get; init; } = Array.Empty<DeliveryFormCheckIssueView>();
}
