namespace NFStudio.App.Core.Domain.Stale;

/// <summary>A-02：StalePage 的 typed 读面（旧页面 S(...) 文本语义：缺失/JSON null 为空串，数字/布尔取原文，其余取紧凑 JSON 文本）。
/// 报告/预检/报告列表/写操作结果各一个 View；JSON 解析只在 StaleParser。数字计数字段随旧页文本一起给出。</summary>
public sealed class StaleSummaryView
{
    public string Stale { get; init; } = "";
    public string Fresh { get; init; } = "";
    public string Unknown { get; init; } = "";
    public string StaleOutputs { get; init; } = "";
}

/// <summary>报告内嵌的 preflight（旧页 rep["preflight"] 的 blocking / can_deliver 文本）。</summary>
public sealed class StaleReportPreflightView
{
    public string Blocking { get; init; } = "";
    public string CanDeliver { get; init; } = "";
}

/// <summary>陈旧项的 current_error（旧页 current_error 是 JSON object 的分支）。</summary>
public sealed class StaleErrorView
{
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>recompute 的 failed[] 行。</summary>
public sealed class StaleFailureView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>preflight blockers[] 行（items 之外的阻断项）。</summary>
public sealed class StaleBlockerView
{
    public string Code { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>stale_items/unknown_items 的条目（旧页 Line/ShowDetail 读到的全部字段）。</summary>
public sealed class StaleItemView
{
    public string State { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Name { get; init; } = "";
    public string Path { get; init; } = "";
    public string Source { get; init; } = "";
    public string Reason { get; init; } = "";
    public string Slot { get; init; } = "";
    public string NodeId { get; init; } = "";
    public string DocumentId { get; init; } = "";
    public string TargetRef { get; init; } = "";
    public string RecordedDigest { get; init; } = "";
    public string CurrentDigest { get; init; } = "";
    public string ValueDigest { get; init; } = "";
    public string RecordedComputedDigest { get; init; } = "";
    public string CurrentComputedDigest { get; init; } = "";
    public string RecordedDatasetDigest { get; init; } = "";
    public string CurrentDatasetDigest { get; init; } = "";
    public string RecordedOutputDigest { get; init; } = "";
    public string RecordedValue { get; init; } = "";
    public string RecordedDisplay { get; init; } = "";
    /// <summary>旧页 current_error 是 JSON object 才显示错误；缺失/null/非 object 为 null。</summary>
    public StaleErrorView? CurrentError { get; init; }
}

/// <summary>nf-data-stale/1 报告（check 返回；也用于 preflight/recompute/ignore 的 report）。</summary>
public sealed class StaleReportView
{
    public string Schema { get; init; } = "";
    public string Id { get; init; } = "";
    public string State { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public StaleSummaryView Summary { get; init; } = new();
    public StaleReportPreflightView Preflight { get; init; } = new();
    public List<StaleItemView> StaleItems { get; init; } = new();
    public List<StaleItemView> UnknownItems { get; init; } = new();
    /// <summary>旧页 _rows：stale_items 之后 unknown_items，仅 JSON object 条目，顺序即清单下标。</summary>
    public List<StaleItemView> Items { get; init; } = new();
}

/// <summary>nf-data-stale-preflight/1（can_deliver 文本 + Truth 判读；blockers 原始数组长度与 object 行）。</summary>
public sealed class StalePreflightView
{
    public string Schema { get; init; } = "";
    public string State { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public string CanDeliver { get; init; } = "";
    /// <summary>旧页 Truth(pf["can_deliver"])：严格取 JSON bool true。</summary>
    public bool CanDeliverTruth { get; init; }
    public StaleSummaryView Summary { get; init; } = new();
    public List<StaleBlockerView> Blockers { get; init; } = new();
    /// <summary>旧页 blockers 数组的原始长度（含非 object）；非数组为 0。</summary>
    public int BlockerCount { get; init; }
    public StaleReportView? Report { get; init; }
}

/// <summary>stale-show 的 reports[] 行（已保存报告列表）。</summary>
public sealed class StaleReportRowView
{
    public string Id { get; init; } = "";
    public string State { get; init; } = "";
    public string Path { get; init; } = "";
    public string ReportDigest { get; init; } = "";
}

/// <summary>stale-show 结果：reports 必须是 JSON array（否则旧页走 Err）；Count 是原始数组长度。</summary>
public sealed class StaleReportsView
{
    public string Schema { get; init; } = "";
    public int Count { get; init; }
    public List<StaleReportRowView> Reports { get; init; } = new();
}

/// <summary>stale-recompute 操作结果（旧页 ok 为 JSON true 且 report 是 object 的成功分支）。</summary>
public sealed class StaleRecomputeView
{
    public string Schema { get; init; } = "";
    public string Action { get; init; } = "";
    public bool Ok { get; init; }
    public StaleReportView? Report { get; init; }
    public string ReportBeforeDigest { get; init; } = "";
    public string ReportAfterDigest { get; init; } = "";
    /// <summary>旧页 changed 数组的原始长度；非数组为 0。</summary>
    public int ChangedCount { get; init; }
    public string Path { get; init; } = "";
    public List<StaleFailureView> Failed { get; init; } = new();
}

/// <summary>stale-ignore 操作结果（旧页 report 是 JSON object 才进入成功分支）。</summary>
public sealed class StaleIgnoreView
{
    public string Schema { get; init; } = "";
    public string Action { get; init; } = "";
    public StaleReportView Report { get; init; } = new();
    public string Already { get; init; } = "";
    public string By { get; init; } = "";
    /// <summary>旧页 acks 数组的原始长度；非数组为 0。</summary>
    public int AcksCount { get; init; }
}

