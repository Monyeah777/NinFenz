namespace NFStudio.App.Core.Domain.Length;

/// <summary>A-02：nf-length-budget/1 的 typed view；字段文本沿用旧 PageUi.S 语义（null/缺失为空，非字符串为紧凑 JSON 文本）。</summary>
public sealed class LengthBudgetView
{
    public string Id { get; init; } = "";
    public string BudgetDigest { get; init; } = "";
    public List<LengthBudgetSlotView> Slots { get; init; } = new();
    public List<LengthBudgetSectionView> Sections { get; init; } = new();
    public List<LengthBudgetTotalView> Totals { get; init; } = new();
    /// <summary>旧 FillBudget 的「slots/sections/totals 都是存在的空数组」判据；缺数组不算无预算。</summary>
    public bool HasNoBudget { get; init; }
}

public sealed class LengthBudgetSlotView
{
    public string SlotId { get; init; } = "";
    public string SectionId { get; init; } = "";
    public string Min { get; init; } = "";
    public string Max { get; init; } = "";
    public string Unit { get; init; } = "";
}

public sealed class LengthBudgetSectionView
{
    public string SectionId { get; init; } = "";
    public string Min { get; init; } = "";
    public string Max { get; init; } = "";
    public string Unit { get; init; } = "";
}

public sealed class LengthBudgetTotalView
{
    public string Min { get; init; } = "";
    public string Max { get; init; } = "";
    public string Unit { get; init; } = "";
}

/// <summary>A-02：nf-length-check/1 summary 的 typed view。</summary>
public sealed class LengthSummaryView
{
    public string Ok { get; init; } = "";
    public string Over { get; init; } = "";
    public string Under { get; init; } = "";
    public string Unknown { get; init; } = "";
    public string Total { get; init; } = "";
    public string Violations { get; init; } = "";
    public string Applicable { get; init; } = "";
}

/// <summary>A-02：nf-length-check/1 item 的 typed view；Has* 保留旧节点 is null 判空（缺失与 JSON null 都算缺）。</summary>
public sealed class LengthItemView
{
    public string Status { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string SlotId { get; init; } = "";
    public string SectionId { get; init; } = "";
    public string Path { get; init; } = "";
    public string Unit { get; init; } = "";
    public string Used { get; init; } = "";
    public string Min { get; init; } = "";
    public string Max { get; init; } = "";
    public string Remaining { get; init; } = "";
    public string OverBy { get; init; } = "";
    public string UnderBy { get; init; } = "";
    public string Fix { get; init; } = "";
    public bool HasUsed { get; init; }
    public bool HasMin { get; init; }
    public bool HasMax { get; init; }
    public bool HasRemaining { get; init; }
    public bool HasSlotId { get; init; }
}

/// <summary>A-02：nf-length-check/1 issue 的 typed view。</summary>
public sealed class LengthIssueView
{
    public string Code { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Message { get; init; } = "";
    public string Path { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>A-02：nf-length-check/1 的 typed view。</summary>
public sealed class LengthCheckReportView
{
    public string State { get; init; } = "";
    public string Applicable { get; init; } = "";
    public string CheckDigest { get; init; } = "";
    public string BudgetDigest { get; init; } = "";
    public LengthSummaryView Summary { get; init; } = new();
    public List<LengthItemView> Items { get; init; } = new();
    public List<LengthIssueView> Issues { get; init; } = new();
}

/// <summary>A-02：nf-length-operation/1 写回执的 typed view（预算入库与模板 slot.budget 写共用）。</summary>
public sealed class LengthOperationView
{
    public bool Ok { get; init; }
    public string BudgetId { get; init; } = "";
    public string BudgetDigest { get; init; } = "";
    public string Path { get; init; } = "";
    public string TemplatePath { get; init; } = "";
    public string BeforeDigest { get; init; } = "";
    public string AfterDigest { get; init; } = "";
    public string Already { get; init; } = "";
    public string ChangedSlotsJson { get; init; } = "[]";
}
