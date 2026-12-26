namespace NFStudio.App.Core.Domain.Workbench;

/// <summary>A-02：页面持有的 typed 模块（旧 _module）。原文保留为紧凑 JSON 文本，提交服务时由节点边界还原。</summary>
public sealed class WorkbenchModule
{
    public static WorkbenchModule Empty { get; } = new("{}", null, null, null, 0);

    public WorkbenchModule(string rawJson, string? id, string? title, string? schema, int propertyCount)
    {
        RawJson = rawJson;
        Id = id;
        Title = title;
        Schema = schema;
        PropertyCount = propertyCount;
    }

    public string RawJson { get; }
    public string? Id { get; }
    public string? Title { get; }
    public string? Schema { get; }
    public int PropertyCount { get; }
    public bool IsEmpty => PropertyCount == 0;
}

/// <summary>Agent 计划里的一个步骤（旧 _agentSteps 的元素 / 计划 steps 的元素）。RawJson 保留完整对象。</summary>
public sealed class WorkbenchAgentStep
{
    public WorkbenchAgentStep(string rawJson, string? id, string? tool, string? risk)
    {
        RawJson = rawJson;
        Id = id;
        Tool = tool;
        Risk = risk;
    }

    public string RawJson { get; }
    public string? Id { get; }
    public string? Tool { get; }
    public string? Risk { get; }
}

/// <summary>旧 _agentPlan 的 typed 视图：紧凑原文 + steps 数组的 typed 读面（非对象条目为 null）。</summary>
public sealed class WorkbenchAgentPlan
{
    public WorkbenchAgentPlan(string rawJson, bool hasStepsArray, IReadOnlyList<WorkbenchAgentStep?> steps)
    {
        RawJson = rawJson;
        HasStepsArray = hasStepsArray;
        Steps = steps;
    }

    public string RawJson { get; }
    public bool HasStepsArray { get; }
    public IReadOnlyList<WorkbenchAgentStep?> Steps { get; }
    public int StepCount => Steps.Count;
}

public sealed record WorkbenchAgentRun(WorkbenchAgentPlan Plan, int Cursor, bool Cancelled);

public sealed record WorkbenchArtifact(string Id, string Type, string Label, string Digest, string Ref);

/// <summary>旧 _assembleInputs：槽位 → 正文（按插入顺序，indexer 原位替换）。</summary>
public sealed class WorkbenchAssembleInputs
{
    private readonly Dictionary<string, string> _items = new(StringComparer.Ordinal);

    public int Count => _items.Count;

    public void Set(string slot, string content) => _items[slot] = content;

    public IEnumerable<KeyValuePair<string, string>> Items => _items;
}

/// <summary>旧 WorkbenchPlanText.ProvenanceFor 的 typed 结果。</summary>
public sealed class WorkbenchProvenanceView
{
    public WorkbenchProvenanceView(IReadOnlyList<KeyValuePair<string, string>> entries, IReadOnlyList<string> labels)
    {
        Entries = entries;
        Labels = labels;
    }

    public IReadOnlyList<KeyValuePair<string, string>> Entries { get; }
    public IReadOnlyList<string> Labels { get; }
    public int Count => Entries.Count;
}

public sealed record WorkbenchAdePlanStep(string Id, string NodeId, string? Expected);

/// <summary>ADE 任务（旧 _adeTask 节点对象）：首步带 expected，后续步骤不带。</summary>
public sealed class WorkbenchAdeTask
{
    public static string ExpectedText => CoreUxText.Get("UxCode_Workbench_DomainAdeExpectedText");

    private readonly List<WorkbenchAdePlanStep> _plan = new();

    public WorkbenchAdeTask(string id, string nodeId, string nodeType)
    {
        Id = id;
        NodeId = nodeId;
        NodeType = nodeType;
        _plan.Add(new WorkbenchAdePlanStep("s01", nodeId, ExpectedText));
    }

    public string Id { get; }
    public string NodeId { get; }
    public string NodeType { get; }
    public IReadOnlyList<WorkbenchAdePlanStep> Plan => _plan;

    /// <summary>旧 OnAdeAddTaskStep：id = "s" + (_adeTaskSteps.Count + 1).ToString("00")（等于追加后的 plan 下标 + 1）。</summary>
    public void AddStep(string nodeId)
    {
        var id = "s" + (_plan.Count + 1).ToString("00");
        _plan.Add(new WorkbenchAdePlanStep(id, nodeId, null));
    }
}

/// <summary>旧 ApplyAdeSelectedNode 的 replace-block patch 构造输入（digest 由页面 SHA256 计算后回填）。</summary>
public sealed record WorkbenchAdePatch(
    string Id, string TaskId, string BaseGraphDigest, string NodeId, string Text, string BeforeDigest);
