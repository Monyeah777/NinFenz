using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization.Metadata;

namespace NFStudio.App.Core.Domain.Workbench;

/// <summary>A-02：Workbench 的 JsonObject / JsonNode 唯一边界（服务签名要求 JsonObject 的入参与回传）。
/// 页面与其它 Domain 文件不接触旧 JSON 节点类型；这里只做 typed ↔ 节点的机械转换与序列化，不读业务规则。</summary>
public static class WorkbenchJsonBoundary
{
    private static JsonSerializerOptions Indented => new() { WriteIndented = true, TypeInfoResolver = new DefaultJsonTypeInfoResolver() };

    // ---------- 模块 ----------

    /// <summary>旧 JsonNode.Parse(text) as JsonObject（语法错误照常抛 JsonException；非对象返回 null）。</summary>
    public static WorkbenchModule? ParseModule(string text)
    {
        using var doc = JsonDocument.Parse(text);
        var root = doc.RootElement;
        if (root.ValueKind != JsonValueKind.Object) return null;
        return new WorkbenchModule(
            JsonSerializer.Serialize(root),
            WorkbenchJson.StringOrNull(root, "id"),
            WorkbenchJson.StringOrNull(root, "title"),
            WorkbenchJson.StringOrNull(root, "schema"),
            root.EnumerateObject().Count());
    }

    public static string ModuleIndented(WorkbenchModule module)
    {
        using var doc = JsonDocument.Parse(module.RawJson);
        return JsonSerializer.Serialize(doc.RootElement, Indented);
    }

    public static JsonObject ModuleObject(WorkbenchModule module) =>
        JsonSerializer.Deserialize<JsonObject>(module.RawJson) ?? new JsonObject();

    // ---------- 装配计划 / 元数据 ----------

    public static WorkbenchPlanView? PlanView(JsonObject? plan) =>
        plan is null ? null : WorkbenchViewParser.PlanView(JsonSerializer.SerializeToElement(plan));

    public static string? PlanSchema(JsonObject? plan) => PlanView(plan)?.Schema;

    public static string MetaDigest(JsonObject? meta) =>
        meta is null ? "" : WorkbenchViewParser.MetaDigest(JsonSerializer.SerializeToElement(meta));

    public static List<JsonObject> ClaimObjects(IReadOnlyList<WorkbenchClaimView> claims)
    {
        var list = new List<JsonObject>();
        foreach (var claim in claims)
        {
            var node = JsonSerializer.Deserialize<JsonObject>(claim.Raw.GetRawText());
            if (node is not null) list.Add(node);
        }
        return list;
    }

    public static JsonObject AssembleInputsObject(WorkbenchAssembleInputs inputs)
    {
        var node = new JsonObject();
        foreach (var kv in inputs.Items) node[kv.Key] = kv.Value;
        return node;
    }

    public static List<JsonObject> ArtifactObjects(IReadOnlyList<WorkbenchArtifact> artifacts)
    {
        var list = new List<JsonObject>();
        foreach (var artifact in artifacts)
        {
            var node = new JsonObject();
            node["id"] = artifact.Id;
            node["type"] = artifact.Type;
            node["label"] = artifact.Label;
            node["digest"] = artifact.Digest;
            node["ref"] = artifact.Ref;
            list.Add(node);
        }
        return list;
    }

    // ---------- 资产回库 provenance ----------

    public static WorkbenchProvenanceView ProvenanceFor(
        WorkbenchAssembleInputs inputs, IReadOnlyDictionary<string, string> assetProvenance)
    {
        var (provenance, labels) = WorkbenchPlanText.ProvenanceFor(AssembleInputsObject(inputs), assetProvenance);
        var entries = new List<KeyValuePair<string, string>>();
        foreach (var kv in provenance)
        {
            var element = JsonSerializer.SerializeToElement(kv.Value);
            if (element.ValueKind == JsonValueKind.String)
                entries.Add(new KeyValuePair<string, string>(kv.Key, element.GetString() ?? ""));
        }
        return new WorkbenchProvenanceView(entries, labels);
    }

    public static void AttachAssetProvenance(ProductionWorkbench workbench, WorkbenchProvenanceView provenance)
    {
        var plan = workbench.LastPlan;
        if (plan is null) return;
        plan["asset_provenance"] = ProvenanceObject(provenance);
    }

    public static string ProvenanceIndented(WorkbenchProvenanceView provenance) =>
        ProvenanceObject(provenance).ToJsonString(Indented);

    private static JsonObject ProvenanceObject(WorkbenchProvenanceView provenance)
    {
        var node = new JsonObject();
        foreach (var entry in provenance.Entries) node[entry.Key] = entry.Value;
        return node;
    }

    // ---------- 搜索历史 ----------

    public static List<string> ParseSearchHistory(string text)
    {
        var list = new List<string>();
        using var doc = JsonDocument.Parse(text);
        if (doc.RootElement.ValueKind != JsonValueKind.Array) return list;
        foreach (var row in doc.RootElement.EnumerateArray())
        {
            if (row.ValueKind != JsonValueKind.String) continue;
            var query = row.GetString();
            if (!string.IsNullOrEmpty(query)) list.Add(query);
        }
        return list;
    }

    public static string SerializeSearchHistory(IReadOnlyList<string> queries)
    {
        var array = new JsonArray();
        foreach (var query in queries) array.Add(query);
        return array.ToJsonString();
    }

    // ---------- Agent 计划 ----------

    public static WorkbenchAgentPlan ParseAgentPlan(JsonObject plan) =>
        WorkbenchViewParser.AgentPlan(JsonSerializer.SerializeToElement(plan));

    public static WorkbenchAgentPlan BuiltinAgentPlan(
        string goal, string mode, string docId, string docTitle, string text, string planId) =>
        ParseAgentPlan(AgentPlanFactory.BuiltinPlan(goal, mode, docId, docTitle, text, planId));

    public static IReadOnlyList<WorkbenchAgentStep> AutoAgentSteps(
        string goal, string docId, string docTitle, string text, ProductionService? production = null)
    {
        var steps = AgentPlanFactory.AutoPlanSteps(goal, docId, docTitle, text);
        if (production is not null)
        {
            foreach (var step in steps)
            {
                if ((string?)step?["tool"] != "quality-lite") continue;
                var draft = production.CreateDraft(docTitle, text);
                if (!draft.Ok || draft.Result is null)
                    throw new InvalidDataException(ProductionWorkbench.DescribeFailure(draft));
                var args = step.Require()["args"].Require().AsObject();
                args.Remove("text");
                args["draft"] = draft.Result.DeepClone();
            }
        }
        return WorkbenchViewParser.AgentSteps(JsonSerializer.SerializeToElement(steps));
    }

    /// <summary>旧 OnAgentAddStep 的参数解析：空串 =&gt; {}；合法对象原文；否则包装为 {"value": raw}。
    /// 非法 JSON 照旧抛 JsonException（由页面 catch 显示「参数不是 JSON：」+ Message）。</summary>
    public static string NormalizeAgentArgs(string raw)
    {
        if (raw.Length == 0) return "{}";
        using var doc = JsonDocument.Parse(raw);
        if (doc.RootElement.ValueKind == JsonValueKind.Object)
        {
            var obj = JsonObject.Create(doc.RootElement);
            if (obj is not null) return obj.ToJsonString();
        }
        var wrapped = new JsonObject();
        wrapped["value"] = raw;
        return wrapped.ToJsonString();
    }

    public static WorkbenchAgentStep CreateAgentStep(string id, string tool, string argsJson, bool write)
    {
        var args = JsonSerializer.Deserialize<JsonObject>(argsJson) ?? new JsonObject();
        var node = new JsonObject();
        node["id"] = id;
        node["tool"] = tool;
        node["args"] = args;
        node["effect"] = write ? "write" : "read";
        node["risk"] = write ? "R1" : "R0";
        node["reversible"] = true;
        node["status"] = "pending";
        return WorkbenchViewParser.AgentStep(JsonSerializer.SerializeToElement(node));
    }

    public static WorkbenchAgentPlan CustomAgentPlan(
        string goal, string mode, string selection, IReadOnlyList<WorkbenchAgentStep> steps, string planId)
    {
        var stepArray = new JsonArray();
        foreach (var step in steps)
        {
            var node = JsonSerializer.Deserialize<JsonObject>(step.RawJson);
            if (node is not null) stepArray.Add(node);
        }
        var plan = new JsonObject();
        plan["schema"] = "nf-agent-plan/1";
        plan["id"] = planId;
        plan["goal"] = goal;
        plan["mode"] = mode;
        plan["context"] = new JsonObject { ["selection"] = selection };
        plan["steps"] = stepArray;
        plan["budget"] = new JsonObject
        {
            ["max_steps"] = Math.Max(1, steps.Count),
            ["max_tokens"] = 4000,
            ["max_seconds"] = 120,
        };
        plan["permissions"] = new JsonObject
        {
            ["profile"] = mode,
            ["scopes"] = new JsonArray { "draft", "project" },
        };
        plan["status"] = "planned";
        return ParseAgentPlan(plan);
    }

    public static WorkbenchAgentPlan ExportAgentPlan(string markdown, string outDir)
    {
        var args = new JsonObject();
        args["format"] = "md";
        args["markdown"] = markdown;
        args["title"] = "Workbench result";
        args["out_dir"] = outDir;
        var step = new JsonObject();
        step["id"] = "s001";
        step["tool"] = "export";
        step["args"] = args;
        step["effect"] = "write";
        step["risk"] = "R1";
        step["reversible"] = true;
        var steps = new JsonArray();
        steps.Add(step);
        var plan = new JsonObject();
        plan["schema"] = "nf-agent-plan/1";
        plan["id"] = "ap_" + DateTime.UtcNow.ToString("yyyyMMddHHmmss");
        plan["goal"] = CoreUxText.Get("UxCode_Workbench_DomainExportGoal");
        plan["mode"] = "co_pilot";
        plan["steps"] = steps;
        plan["budget"] = new JsonObject { ["max_steps"] = 1, ["max_tokens"] = 1000, ["max_seconds"] = 30 };
        plan["permissions"] = new JsonObject
        {
            ["profile"] = "co_pilot",
            ["scopes"] = new JsonArray { "draft", "project" },
        };
        plan["status"] = "planned";
        return ParseAgentPlan(plan);
    }

    public static JsonObject AgentPlanObject(WorkbenchAgentPlan plan) =>
        JsonSerializer.Deserialize<JsonObject>(plan.RawJson) ?? new JsonObject();

    /// <summary>旧 OnAgentStep：DeepClone 计划，只保留当前步（未找到则该数组为空），budget.max_steps=1。</summary>
    public static JsonObject SingleAgentStep(WorkbenchAgentPlan plan, int cursor)
    {
        if (cursor < 0 || cursor >= plan.StepCount || plan.Steps[cursor] is null)
            throw new ArgumentOutOfRangeException(nameof(cursor));
        var one = AgentPlanObject(plan);
        if (one["steps"] is JsonArray steps && cursor >= 0 && cursor < steps.Count)
        {
            var chosen = steps[cursor];
            one["steps"] = new JsonArray { chosen?.DeepClone() };
        }
        if (one["budget"] is JsonObject budget) budget["max_steps"] = 1;
        return one;
    }

    public static string AgentRunJson(WorkbenchAgentPlan plan, int cursor, bool cancelled, string savedAt)
    {
        var payload = new JsonObject();
        payload["plan"] = AgentPlanObject(plan);
        payload["cursor"] = cursor;
        payload["cancelled"] = cancelled;
        payload["saved_at"] = savedAt;
        return payload.ToJsonString(Indented);
    }

    /// <summary>旧 OnAgentLoadRun：根不是对象 / plan 不是对象返回 null（「Agent 运行文件损坏」）；语法错误抛出。</summary>
    public static WorkbenchAgentRun? ParseAgentRun(string text)
    {
        using var doc = JsonDocument.Parse(text);
        var root = doc.RootElement;
        if (root.ValueKind != JsonValueKind.Object) return null;
        var plan = WorkbenchJson.Property(root, "plan");
        if (plan is null || plan.Value.ValueKind != JsonValueKind.Object) return null;
        var cursor = WorkbenchJson.IntValue(WorkbenchJson.Property(root, "cursor")) ?? 0;
        var cancelled = WorkbenchJson.BoolValue(WorkbenchJson.Property(root, "cancelled")) ?? false;
        return new WorkbenchAgentRun(WorkbenchViewParser.AgentPlan(plan.Value), cursor, cancelled);
    }

    // ---------- 模块运行快照 ----------

    public static string ModuleRunJson(
        string module, string? documentId, string at, WorkbenchAgentPlan plan, IReadOnlyList<WorkbenchBlockView> blocksBefore)
    {
        var blocks = new JsonArray();
        foreach (var block in blocksBefore)
        {
            var row = new JsonObject { ["id"] = block.Id ?? "", ["text"] = block.Text ?? "" };
            blocks.Add(row);
        }
        var snapshot = new JsonObject
        {
            ["module"] = module,
            ["document_id"] = documentId,
            ["at"] = at,
            ["plan"] = AgentPlanObject(plan),
            ["blocks_before"] = blocks,
        };
        return snapshot.ToJsonString(Indented);
    }

    /// <summary>旧回滚读取：根非对象 / blocks_before 不是数组返回 null；只收对象条目，id/text 缺省 ""。</summary>
    public static IReadOnlyList<WorkbenchBlockView>? ParseModuleRunBlocksBefore(string text)
    {
        using var doc = JsonDocument.Parse(text);
        var root = doc.RootElement;
        if (root.ValueKind != JsonValueKind.Object) return null;
        var rows = WorkbenchJson.Property(root, "blocks_before");
        if (rows is null || rows.Value.ValueKind != JsonValueKind.Array) return null;
        var list = new List<WorkbenchBlockView>();
        foreach (var row in rows.Value.EnumerateArray())
        {
            if (row.ValueKind != JsonValueKind.Object) continue;
            list.Add(new WorkbenchBlockView(
                WorkbenchJson.StringOrNull(row, "id") ?? "",
                WorkbenchJson.StringOrNull(row, "text") ?? "",
                null));
        }
        return list;
    }

    // ---------- ADE 任务 / patch ----------

    public static string AdeTaskJson(WorkbenchAdeTask task)
    {
        var plan = new JsonArray();
        foreach (var step in task.Plan)
        {
            var node = new JsonObject();
            node["id"] = step.Id;
            node["op"] = "patch";
            node["node_ids"] = new JsonArray { step.NodeId };
            node["effect"] = "write";
            node["risk"] = "R1";
            node["reversible"] = true;
            if (step.Expected is not null) node["expected"] = step.Expected;
            plan.Add(node);
        }
        var selection = new JsonArray();
        selection.Add(new JsonObject { ["node_id"] = task.NodeId, ["type"] = task.NodeType });
        var body = new JsonObject();
        body["schema"] = "nf-artifact-task/1";
        body["id"] = task.Id;
        body["graph_id"] = "ag_workbench";
        body["revision"] = 0;
        body["goal"] = CoreUxText.Get("UxCode_Workbench_DomainEditGoal");
        body["mode"] = "co_pilot";
        body["granularity"] = "block";
        body["selection"] = selection;
        body["annotations"] = new JsonArray();
        body["constraints"] = new JsonArray();
        body["plan"] = plan;
        body["expected"] = WorkbenchAdeTask.ExpectedText;
        body["status"] = "planned";
        return body.ToJsonString(Indented);
    }

    public static string AdePatchCompact(WorkbenchAdePatch patch) => BuildAdePatch(patch).ToJsonString();

    public static string AdePatchJson(WorkbenchAdePatch patch, string digest)
    {
        var node = BuildAdePatch(patch);
        node["digest"] = digest;
        return node.ToJsonString(Indented);
    }

    private static JsonObject BuildAdePatch(WorkbenchAdePatch patch)
    {
        var op = new JsonObject();
        op["op"] = "replace-block";
        op["node_id"] = patch.NodeId;
        op["text"] = patch.Text;
        op["before_digest"] = patch.BeforeDigest;
        var ops = new JsonArray();
        ops.Add(op);
        var node = new JsonObject();
        node["schema"] = "nf-artifact-patch/1";
        node["id"] = patch.Id;
        node["task_id"] = patch.TaskId;
        node["base_revision"] = 0;
        node["base_graph_digest"] = patch.BaseGraphDigest;
        node["ops"] = ops;
        return node;
    }

    // ---------- 代码编辑 ----------

    /// <summary>旧 OnFormatCode：JsonNode.Parse(text) 为 null（JSON null）返回 null；否则缩进输出。语法错误抛出。</summary>
    public static string? FormatJson(string text)
    {
        using var doc = JsonDocument.Parse(text);
        if (doc.RootElement.ValueKind == JsonValueKind.Null) return null;
        return JsonSerializer.Serialize(doc.RootElement, Indented);
    }
}

// ---------- SR-24 显式结果持久化 ----------

/// <summary>SR-24：Workbench 本地持久化写盘统一返回显式结果。失败由调用方按错误展示，
/// 不再“记一条 crash 后继续报成功”（模块运行快照 / 上次资产 manifest / 搜索历史）。</summary>
public static class WorkbenchPersistence
{
    public static bool TrySaveModuleRun(string dataHome, string module, string? documentId, string at,
        WorkbenchAgentPlan plan, IReadOnlyList<WorkbenchBlockView> blocksBefore, out string error)
    {
        error = "";
        try
        {
            var dir = Path.Combine(dataHome, "iade", "module-runs");
            Directory.CreateDirectory(dir);
            var safe = new string(module.Where(c => char.IsLetterOrDigit(c) || c is '-' or '_' or '.').ToArray());
            if (safe.Length == 0) safe = "module";
            var snapshotText = WorkbenchJsonBoundary.ModuleRunJson(module, documentId, at, plan, blocksBefore);
            AtomicFile.WriteAllText(Path.Combine(dir, safe + ".json"), snapshotText);
            return true;
        }
        catch (Exception ex)
        {
            StartupDiag.WriteCrash(ex, "workbench_module_run_save");
            error = ex.Message;
            return false;
        }
    }

    public static bool TryWriteLastAsset(string dataHome, string manifest, out string error)
    {
        error = "";
        try
        {
            AtomicFile.WriteAllText(Path.Combine(dataHome, "last-asset.txt"), manifest);
            return true;
        }
        catch (Exception ex)
        {
            StartupDiag.WriteCrash(ex, "workbench_last_asset_save");
            error = ex.Message;
            return false;
        }
    }

    public static bool TryWriteSearchHistory(string dataHome, IReadOnlyList<string> queries, out string error)
    {
        error = "";
        try
        {
            AtomicFile.WriteAllText(Path.Combine(dataHome, "search-history.json"), WorkbenchJsonBoundary.SerializeSearchHistory(queries));
            return true;
        }
        catch (Exception ex)
        {
            StartupDiag.WriteCrash(ex, "workbench_search_history_save");
            error = ex.Message;
            return false;
        }
    }

    public static bool TryDeleteSearchHistory(string dataHome, out string error)
    {
        error = "";
        try
        {
            var path = Path.Combine(dataHome, "search-history.json");
            if (File.Exists(path)) File.Delete(path);
            return true;
        }
        catch (Exception ex)
        {
            StartupDiag.WriteCrash(ex, "workbench_search_history_delete");
            error = ex.Message;
            return false;
        }
    }
}
