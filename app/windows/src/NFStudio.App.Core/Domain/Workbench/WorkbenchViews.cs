using System.Text.Json;

namespace NFStudio.App.Core.Domain.Workbench;

/// <summary>A-02：Workbench typed view model。页面只持有这些纯数据对象，不再持有 JSON 节点。</summary>
public sealed record WorkbenchDocumentView(string? Id, string? Name);

public sealed record WorkbenchBlockView(string? Id, string? Text, string? Kind);

public sealed record WorkbenchAnnotationView(string? Id, string? Text, string? ReviewStatus, string? Kind);

public sealed record WorkbenchSearchHitView(string? DocumentId, string? BlockId, string? Name, string? Text);

public sealed record WorkbenchSearchPageView(IReadOnlyList<WorkbenchSearchHitView> Hits, int? Total);

public sealed record WorkbenchImportFolderView(int Imported, int Skipped, int ErrorCount);

public sealed record WorkbenchRepairView(int RebuiltBlocks, int MissingObjects, int OrphanAnnotations);

public sealed record WorkbenchStatsView(int? Documents, int? Blocks, int? Annotations);

public sealed record WorkbenchGraphNodeView(string Id, string Type, string Label, string Ref, string Digest);

public sealed record WorkbenchGraphEdgeView(string From, string To, string Kind);

/// <summary>旧页 WorkbenchGraph 响应的 typed 视图。NodeCount 是原始数组长度（含非对象杂项）。</summary>
public sealed class WorkbenchGraphView
{
    public string? Digest { get; init; }
    public IReadOnlyList<WorkbenchGraphNodeView> Nodes { get; init; } = Array.Empty<WorkbenchGraphNodeView>();
    public IReadOnlyList<WorkbenchGraphEdgeView> Edges { get; init; } = Array.Empty<WorkbenchGraphEdgeView>();
    public bool HasNodesArray { get; init; }
    public int NodeCount { get; init; }
}

public sealed record WorkbenchDocumentOpenView(string? DocumentName, IReadOnlyList<WorkbenchBlockView> Blocks, IReadOnlyList<WorkbenchAnnotationView> Annotations)
{
    public static WorkbenchDocumentOpenView Empty { get; } =
        new(null, Array.Empty<WorkbenchBlockView>(), Array.Empty<WorkbenchAnnotationView>());
}

/// <summary>旧页 claim span / sentence_span 数组读面的 typed 锚点。
/// 保留原始数组长度（旧页要求 Count == 2）；非整数元素读作 null（旧页会抛，此处容错为回退值）。</summary>
public sealed class WorkbenchAnchorView
{
    private readonly int?[] _values;

    public WorkbenchAnchorView(IEnumerable<int?> values) => _values = values.ToArray();

    public int Count => _values.Length;

    public int? At(int index) => index >= 0 && index < _values.Length ? _values[index] : null;
}

/// <summary>DocSelected 的 claim 行。Raw 保留原对象供装配 Build 原样回传（不丢字段）。</summary>
public sealed class WorkbenchClaimView
{
    public string? Id { get; init; }
    public string? Text { get; init; }
    public string? Status { get; init; }
    public WorkbenchAnchorView? Anchor { get; init; }
    public JsonElement Raw { get; init; }
}

public sealed record WorkbenchPlanStepView(string? Id, string? Stage, string? Executor, string? Module);

/// <summary>旧 ProductionWorkbench.LastPlan 的 typed 读面。</summary>
public sealed class WorkbenchPlanView
{
    public string? Schema { get; init; }
    public IReadOnlyList<WorkbenchPlanStepView> Steps { get; init; } = Array.Empty<WorkbenchPlanStepView>();
    public bool HasStepsArray { get; init; }
    public int ModuleCount { get; init; }
    public int SlotCount { get; init; }
}

public sealed record WorkbenchReportPlanStepView(string? Id, string? Executor);

public sealed class WorkbenchAgentReportView
{
    public string Markdown { get; init; } = "";
    public IReadOnlyList<WorkbenchReportPlanStepView> PlanSteps { get; init; } = Array.Empty<WorkbenchReportPlanStepView>();
}

public sealed record WorkbenchAgentEventView(string? StepId, string? Status, string? Tool, string? Detail = null);

/// <summary>agent-plan-execute 的 typed 结果：Verdict 缺省 "?"，EventCount 为原始数组长度（缺失/null）。</summary>
public sealed class WorkbenchAgentExecuteView
{
    public string Verdict { get; init; } = "?";
    public int? EventCount { get; init; }
    public IReadOnlyList<WorkbenchAgentEventView> Events { get; init; } = Array.Empty<WorkbenchAgentEventView>();
}

public sealed record WorkbenchValidationView(int ErrorCount);

/// <summary>ProductionWorkbench 检查点结果：status 缺省 "?"，next 缺省 ""。</summary>
public sealed record WorkbenchCheckpointView(string Status, string Next);

/// <summary>CreateAsset / VerifyAsset 的 typed 读面。</summary>
public sealed class WorkbenchAssetView
{
    public string? Id { get; init; }
    public string? Path { get; init; }
    public string? ManifestPath { get; init; }
}
