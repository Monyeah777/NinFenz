using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Workbench;

/// <summary>A-02：Workbench 的 CoreResponse → typed view 唯一解析边界。
/// 顶层 result 不是 JSON 对象时返回 null/空视图；字段缺失、null、形状不符沿用旧页的 ?? 回退。
/// Agent 计划 / 装配计划这类随后要回传服务的结构，同时保留紧凑原文（RawJson）供节点边界还原。</summary>
public static class WorkbenchViewParser
{
    public static IReadOnlyList<WorkbenchDocumentView> Documents(CoreResponse response)
    {
        var list = new List<WorkbenchDocumentView>();
        var root = WorkbenchJson.Root(response);
        if (root is null) return list;
        foreach (var item in WorkbenchJson.ObjectItems(root.Value, "documents"))
            list.Add(new WorkbenchDocumentView(WorkbenchJson.StringOrNull(item, "id"), WorkbenchJson.StringOrNull(item, "name")));
        return list;
    }

    public static WorkbenchStatsView Stats(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        if (root is null) return new WorkbenchStatsView(null, null, null);
        return new WorkbenchStatsView(
            WorkbenchJson.IntOrNull(root.Value, "documents"),
            WorkbenchJson.IntOrNull(root.Value, "blocks"),
            WorkbenchJson.IntOrNull(root.Value, "annotations"));
    }

    public static WorkbenchDocumentOpenView? Open(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        if (root is null) return null;
        var document = WorkbenchJson.Object(root.Value, "document");
        var name = document is not null ? WorkbenchJson.StringOrNull(document.Value, "name") : null;
        return new WorkbenchDocumentOpenView(name, ParseBlocks(root.Value), ParseAnnotations(root.Value));
    }

    public static IReadOnlyList<WorkbenchBlockView> Blocks(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        return root is null ? Array.Empty<WorkbenchBlockView>() : ParseBlocks(root.Value);
    }

    public static IReadOnlyList<WorkbenchAnnotationView> Annotations(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        return root is null ? Array.Empty<WorkbenchAnnotationView>() : ParseAnnotations(root.Value);
    }

    public static IReadOnlyList<WorkbenchClaimView> Claims(CoreResponse response)
    {
        var list = new List<WorkbenchClaimView>();
        var root = WorkbenchJson.Root(response);
        if (root is null) return list;
        foreach (var item in WorkbenchJson.ObjectItems(root.Value, "claims")) list.Add(ParseClaim(item));
        return list;
    }

    public static WorkbenchSearchPageView Search(CoreResponse response)
    {
        var hits = new List<WorkbenchSearchHitView>();
        var root = WorkbenchJson.Root(response);
        if (root is null) return new WorkbenchSearchPageView(hits, null);
        foreach (var item in WorkbenchJson.ObjectItems(root.Value, "hits"))
            hits.Add(new WorkbenchSearchHitView(
                WorkbenchJson.StringOrNull(item, "document_id"),
                WorkbenchJson.StringOrNull(item, "block_id"),
                WorkbenchJson.StringOrNull(item, "name"),
                WorkbenchJson.StringOrNull(item, "text")));
        return new WorkbenchSearchPageView(hits, WorkbenchJson.IntOrNull(root.Value, "total"));
    }

    public static WorkbenchImportFolderView ImportFolder(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        if (root is null) return new WorkbenchImportFolderView(0, 0, 0);
        return new WorkbenchImportFolderView(
            WorkbenchJson.IntOrNull(root.Value, "imported") ?? 0,
            WorkbenchJson.IntOrNull(root.Value, "skipped") ?? 0,
            WorkbenchJson.ArrayCountOrZero(root.Value, "errors"));
    }

    public static WorkbenchRepairView Repair(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        if (root is null) return new WorkbenchRepairView(0, 0, 0);
        return new WorkbenchRepairView(
            WorkbenchJson.IntOrNull(root.Value, "rebuilt_blocks") ?? 0,
            WorkbenchJson.ArrayCountOrZero(root.Value, "missing_objects"),
            WorkbenchJson.ArrayCountOrZero(root.Value, "orphan_annotations"));
    }

    /// <summary>旧 result["document"]["id"]?.GetValue&lt;string&gt;()：缺失/null 返回 null。</summary>
    public static string? DocumentId(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        if (root is null) return null;
        var document = WorkbenchJson.Object(root.Value, "document");
        return document is not null ? WorkbenchJson.StringOrNull(document.Value, "id") : null;
    }

    /// <summary>旧 result["blocks"][0]["id"]?.GetValue&lt;string&gt;()：缺失/null 返回 null。</summary>
    public static string? FirstBlockId(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        if (root is null) return null;
        var blocks = WorkbenchJson.Property(root.Value, "blocks");
        if (blocks is null || blocks.Value.ValueKind != JsonValueKind.Array || blocks.Value.GetArrayLength() == 0) return null;
        var first = blocks.Value[0];
        return first.ValueKind == JsonValueKind.Object ? WorkbenchJson.StringOrNull(first, "id") : null;
    }

    public static WorkbenchAssetView Asset(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        if (root is null) return new WorkbenchAssetView();
        return new WorkbenchAssetView
        {
            Id = WorkbenchJson.StringOrNull(root.Value, "id"),
            Path = WorkbenchJson.StringOrNull(root.Value, "path"),
            ManifestPath = WorkbenchJson.StringOrNull(root.Value, "manifest_path"),
        };
    }

    /// <summary>旧 Validate(...).Result["summary"]["error"]?.GetValue&lt;int&gt;() ?? 0。</summary>
    public static WorkbenchValidationView Validation(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        if (root is null) return new WorkbenchValidationView(0);
        var summary = WorkbenchJson.Object(root.Value, "summary");
        return new WorkbenchValidationView(summary is null ? 0 : WorkbenchJson.IntOrNull(summary.Value, "error") ?? 0);
    }

    public static WorkbenchCheckpointView Checkpoint(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        if (root is null) return new WorkbenchCheckpointView("?", "");
        return new WorkbenchCheckpointView(
            WorkbenchJson.StringOrNull(root.Value, "status") ?? "?",
            WorkbenchJson.StringOrNull(root.Value, "next") ?? "");
    }

    public static string? Status(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        return root is null ? null : WorkbenchJson.StringOrNull(root.Value, "status");
    }

    public static string? Verdict(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        return root is null ? null : WorkbenchJson.StringOrNull(root.Value, "verdict");
    }

    public static string? Path(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        return root is null ? null : WorkbenchJson.StringOrNull(root.Value, "path");
    }

    public static int? ImportedCount(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        return root is null ? null : WorkbenchJson.IntOrNull(root.Value, "imported");
    }

    public static WorkbenchAgentExecuteView AgentExecute(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        if (root is null) return new WorkbenchAgentExecuteView();
        var events = new List<WorkbenchAgentEventView>();
        var trace = WorkbenchJson.Object(root.Value, "trace");
        var eventsValue = WorkbenchJson.Property(trace ?? root.Value, "events");
        int? count = null;
        if (eventsValue is not null && eventsValue.Value.ValueKind == JsonValueKind.Array)
        {
            count = eventsValue.Value.GetArrayLength();
            foreach (var item in eventsValue.Value.EnumerateArray())
            {
                if (item.ValueKind != JsonValueKind.Object) continue;
                events.Add(new WorkbenchAgentEventView(
                    WorkbenchJson.StringOrNull(item, "step_id"),
                    WorkbenchJson.StringOrNull(item, "status"),
                    WorkbenchJson.StringOrNull(item, "tool"),
                    WorkbenchJson.StringOrNull(item, "error")));
            }
        }
        return new WorkbenchAgentExecuteView
        {
            Verdict = WorkbenchJson.StringOrNull(root.Value, "verdict") ?? "?",
            EventCount = count,
            Events = events,
        };
    }

    public static WorkbenchAgentReportView AgentReport(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        if (root is null) return new WorkbenchAgentReportView();
        var steps = new List<WorkbenchReportPlanStepView>();
        var plan = WorkbenchJson.Object(root.Value, "plan");
        if (plan is not null)
        {
            foreach (var item in WorkbenchJson.ObjectItems(plan.Value, "steps"))
                steps.Add(new WorkbenchReportPlanStepView(
                    WorkbenchJson.StringOrNull(item, "id"),
                    WorkbenchJson.StringOrNull(item, "executor")));
        }
        return new WorkbenchAgentReportView
        {
            Markdown = WorkbenchJson.StringOrNull(root.Value, "markdown") ?? "",
            PlanSteps = steps,
        };
    }

    /// <summary>Agent 计划对象（或文件里 plan 字段）→ typed。Steps 保留数组原始长度，非对象条目为 null。</summary>
    public static WorkbenchAgentPlan AgentPlan(JsonElement root)
    {
        var steps = new List<WorkbenchAgentStep?>();
        var stepsValue = WorkbenchJson.Property(root, "steps");
        var hasSteps = false;
        if (stepsValue is not null && stepsValue.Value.ValueKind == JsonValueKind.Array)
        {
            hasSteps = true;
            foreach (var item in stepsValue.Value.EnumerateArray())
                steps.Add(item.ValueKind == JsonValueKind.Object ? AgentStep(item) : null);
        }
        return new WorkbenchAgentPlan(JsonSerializer.Serialize(root), hasSteps, steps);
    }

    public static WorkbenchAgentStep AgentStep(JsonElement item) =>
        new(JsonSerializer.Serialize(item),
            WorkbenchJson.StringOrNull(item, "id"),
            WorkbenchJson.StringOrNull(item, "tool"),
            WorkbenchJson.StringOrNull(item, "risk"));

    public static IReadOnlyList<WorkbenchAgentStep> AgentSteps(JsonElement array)
    {
        var steps = new List<WorkbenchAgentStep>();
        if (array.ValueKind != JsonValueKind.Array) return steps;
        foreach (var item in array.EnumerateArray())
            if (item.ValueKind == JsonValueKind.Object) steps.Add(AgentStep(item));
        return steps;
    }

    /// <summary>旧 ProductionWorkbench.LastPlan 的 typed 读面；不是对象返回 null。</summary>
    public static WorkbenchPlanView? PlanView(JsonElement? plan)
    {
        if (plan is null || plan.Value.ValueKind != JsonValueKind.Object) return null;
        var value = plan.Value;
        var steps = new List<WorkbenchPlanStepView>();
        var hasSteps = WorkbenchJson.HasArray(value, "steps");
        if (hasSteps)
        {
            foreach (var item in WorkbenchJson.ObjectItems(value, "steps"))
                steps.Add(new WorkbenchPlanStepView(
                    WorkbenchJson.StringOrNull(item, "id"),
                    WorkbenchJson.StringOrNull(item, "stage"),
                    WorkbenchJson.StringOrNull(item, "executor"),
                    WorkbenchJson.StringOrNull(item, "module")));
        }
        return new WorkbenchPlanView
        {
            Schema = WorkbenchJson.StringOrNull(value, "schema"),
            Steps = steps,
            HasStepsArray = hasSteps,
            ModuleCount = WorkbenchJson.ArrayCountOrZero(value, "modules"),
            SlotCount = WorkbenchJson.ArrayCountOrZero(value, "slots"),
        };
    }

    public static string MetaDigest(JsonElement? meta)
    {
        if (meta is null || meta.Value.ValueKind != JsonValueKind.Object) return "";
        return WorkbenchJson.StringOrNull(meta.Value, "markdown_digest") ?? "";
    }

    public static WorkbenchGraphView Graph(CoreResponse response)
    {
        var root = WorkbenchJson.Root(response);
        if (root is null) return new WorkbenchGraphView();
        var graph = WorkbenchJson.Object(root.Value, "graph");
        if (graph is null) return new WorkbenchGraphView();
        var g = graph.Value;
        var nodes = new List<WorkbenchGraphNodeView>();
        var edges = new List<WorkbenchGraphEdgeView>();
        var hasNodes = WorkbenchJson.HasArray(g, "nodes");
        var nodeCount = hasNodes ? WorkbenchJson.ArrayCountOrZero(g, "nodes") : 0;
        if (hasNodes)
        {
            foreach (var item in WorkbenchJson.ObjectItems(g, "nodes"))
                nodes.Add(new WorkbenchGraphNodeView(
                    WorkbenchJson.StringOrNull(item, "id") ?? "",
                    WorkbenchJson.StringOrNull(item, "type") ?? "?",
                    WorkbenchJson.StringOrNull(item, "label") ?? "",
                    WorkbenchJson.StringOrNull(item, "ref") ?? "",
                    WorkbenchJson.StringOrNull(item, "digest") ?? ""));
        }
        foreach (var item in WorkbenchJson.ObjectItems(g, "edges"))
            edges.Add(new WorkbenchGraphEdgeView(
                WorkbenchJson.StringOrNull(item, "from") ?? "",
                WorkbenchJson.StringOrNull(item, "to") ?? "",
                WorkbenchJson.StringOrNull(item, "kind") ?? ""));
        return new WorkbenchGraphView
        {
            Digest = WorkbenchJson.StringOrNull(g, "digest"),
            Nodes = nodes,
            Edges = edges,
            HasNodesArray = hasNodes,
            NodeCount = nodeCount,
        };
    }

    private static List<WorkbenchBlockView> ParseBlocks(JsonElement root)
    {
        var blocks = new List<WorkbenchBlockView>();
        foreach (var item in WorkbenchJson.ObjectItems(root, "blocks"))
            blocks.Add(new WorkbenchBlockView(
                WorkbenchJson.StringOrNull(item, "id"),
                WorkbenchJson.StringOrNull(item, "text"),
                WorkbenchJson.StringOrNull(item, "kind")));
        return blocks;
    }

    private static List<WorkbenchAnnotationView> ParseAnnotations(JsonElement root)
    {
        var annotations = new List<WorkbenchAnnotationView>();
        foreach (var item in WorkbenchJson.ObjectItems(root, "annotations"))
            annotations.Add(new WorkbenchAnnotationView(
                WorkbenchJson.StringOrNull(item, "id"),
                WorkbenchJson.StringOrNull(item, "text"),
                WorkbenchJson.StringOrNull(item, "review_status"),
                WorkbenchJson.StringOrNull(item, "kind")));
        return annotations;
    }

    private static WorkbenchClaimView ParseClaim(JsonElement item) => new()
    {
        Id = WorkbenchJson.StringOrNull(item, "id"),
        Text = WorkbenchJson.StringOrNull(item, "text"),
        Status = WorkbenchJson.StringOrNull(item, "status"),
        Anchor = ParseAnchor(item),
        Raw = item,
    };

    private static WorkbenchAnchorView? ParseAnchor(JsonElement claim)
    {
        var span = WorkbenchJson.Property(claim, "span");
        if (span is not null && span.Value.ValueKind == JsonValueKind.Array) return Anchor(span.Value);
        var sentence = WorkbenchJson.Property(claim, "sentence_span");
        if (sentence is not null && sentence.Value.ValueKind == JsonValueKind.Array) return Anchor(sentence.Value);
        return null;
    }

    private static WorkbenchAnchorView Anchor(JsonElement array)
    {
        var values = new List<int?>();
        foreach (var item in array.EnumerateArray())
            values.Add(item.ValueKind == JsonValueKind.Number && item.TryGetInt32(out var number) ? number : null);
        return new WorkbenchAnchorView(values);
    }
}
