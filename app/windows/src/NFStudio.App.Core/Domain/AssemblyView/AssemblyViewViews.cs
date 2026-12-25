namespace NFStudio.App.Core.Domain.AssemblyView;

/// <summary>A-02：AssemblyViewPage 读面的 typed view（只承载核心返回值，不复算 schema/digest/diff/权限）。
/// 文本字段保留旧 PageUi.S 的取值形态：缺键/null 为空串，字符串取原文，其它 JSON 值取紧凑文本。</summary>
public sealed record AssemblyViewNodeView
{
    public string Id { get; init; } = "";
    public string State { get; init; } = "";
    public string Title { get; init; } = "";
    public string Digest { get; init; } = "";
}

public sealed record AssemblyViewStageView
{
    public string Kind { get; init; } = "";
    public string Label { get; init; } = "";
    public IReadOnlyList<AssemblyViewNodeView> Nodes { get; init; } = Array.Empty<AssemblyViewNodeView>();
}

public sealed record AssemblyViewMissingView
{
    public string Stage { get; init; } = "";
    public string NodeId { get; init; } = "";
    public string Reason { get; init; } = "";
}

public sealed record AssemblyViewView
{
    public string Id { get; init; } = "";
    public string ViewDigest { get; init; } = "";
    /// <summary>旧 S(view["summary"])：summary 对象的紧凑 JSON 文本；缺失/null 为空串。</summary>
    public string SummaryText { get; init; } = "";
    /// <summary>旧 S(summary?["available"])。</summary>
    public string SummaryAvailable { get; init; } = "";
    /// <summary>旧 S(summary?["missing"])。</summary>
    public string SummaryMissing { get; init; } = "";
    public IReadOnlyList<AssemblyViewStageView> Stages { get; init; } = Array.Empty<AssemblyViewStageView>();
    public IReadOnlyList<AssemblyViewMissingView> Missing { get; init; } = Array.Empty<AssemblyViewMissingView>();

    /// <summary>旧 OnShow 的 first：首个 stage 的第一个（对象）节点；没有 stage / node 时为 null。</summary>
    public AssemblyViewNodeView? FirstNode =>
        Stages.Count == 0 ? null : (Stages[0].Nodes.Count == 0 ? null : Stages[0].Nodes[0]);
}

public sealed record AssemblyViewActionView
{
    public string Action { get; init; } = "";
    /// <summary>旧 S(act["available"])：展示文本（bool 为 "true"/"false"）。</summary>
    public string Available { get; init; } = "";
    /// <summary>旧 Truth(act["available"])：bool true 或字符串 "true"（大小写不敏感）为真。</summary>
    public bool AvailableTruth { get; init; }
    public string Why { get; init; } = "";
    /// <summary>旧 act["input_template"]?.ToJsonString() ?? ""：缺失/JSON null 为空，其余为紧凑 JSON 原文（保留字符串引号）。</summary>
    public string InputTemplate { get; init; } = "";
}

public sealed record AssemblyViewDiffLineView
{
    public string Op { get; init; } = "";
    public string Text { get; init; } = "";
}

public sealed record AssemblyViewDiffView
{
    public string Available { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Digest { get; init; } = "";
    public string Summary { get; init; } = "";
    public string Reason { get; init; } = "";
    public IReadOnlyList<AssemblyViewDiffLineView> Lines { get; init; } = Array.Empty<AssemblyViewDiffLineView>();
}

public sealed record AssemblyViewDetailView
{
    /// <summary>旧 detail?.ToJsonString() ?? ""：缺失/JSON null 为空，否则为紧凑 JSON 原文。</summary>
    public string Text { get; init; } = "";
    /// <summary>旧 detail?["actions"] 是数组时逐项跳过非对象条目得到的动作视图。</summary>
    public IReadOnlyList<AssemblyViewActionView> Actions { get; init; } = Array.Empty<AssemblyViewActionView>();
}

public sealed record AssemblyViewSelectionView
{
    public string ViewDigest { get; init; } = "";
    public string NodeId { get; init; } = "";
    public string NodeDigest { get; init; } = "";
    /// <summary>旧 selection?["detail_digest"]。</summary>
    public string DetailDigest { get; init; } = "";
    /// <summary>旧 selection?["diff_digest"]。</summary>
    public string DiffDigest { get; init; } = "";
    public AssemblyViewDetailView Detail { get; init; } = new();
    /// <summary>旧 S(preview?["content"])。</summary>
    public string PreviewContent { get; init; } = "";
    /// <summary>旧 diff 不是对象/缺失/JSON null 时 null（ShowDiff 清空 DiffBox）。</summary>
    public AssemblyViewDiffView? Diff { get; init; }
}

public sealed record AssemblyViewSubmitTaskView
{
    public string TaskId { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string LinkPath { get; init; } = "";
    /// <summary>旧 S(result["already"]) 展示文本。</summary>
    public string Already { get; init; } = "";
}

public sealed record AssemblyViewExecuteView
{
    public string GateAction { get; init; } = "";
    /// <summary>旧 S(result["record_id"])。</summary>
    public string RecordId { get; init; } = "";
    /// <summary>旧 S(result["already"]) 展示文本。</summary>
    public string Already { get; init; } = "";
}
