using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization.Metadata;
using NFStudio.App.Core.Domain.Workbench;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：WorkbenchPage 全组 partial 的 typed view / parser / JsonObject 边界单测（不依赖 core/UI）。</summary>
internal static class WorkbenchViewTests
{
    private static JsonSerializerOptions Indented => new() { WriteIndented = true, TypeInfoResolver = new DefaultJsonTypeInfoResolver() };

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    public static void Run(Action<bool, string> check)
    {
        CoreUxTextTestCatalog.InstallZh();
        try
        {
            DocumentAndStatsViews(check);
            OpenAndClaimViews(check);
            SearchAndGraphViews(check);
            AgentExecuteAndReportViews(check);
            ModuleBoundary(check);
            PlanViewBoundary(check);
            AssembleInputsAndProvenance(check);
            SearchHistoryBoundary(check);
            AgentPlanBoundary(check);
            AgentRunAndModuleRunBoundary(check);
            AdeTaskAndPatchBoundary(check);
            CodeFormatBoundary(check);
            DisplayParity(check);
        }
        catch (Exception ex)
        {
            check(false, "WorkbenchViewTests crashed: " + ex.Message);
        }
    }

    private static void DocumentAndStatsViews(Action<bool, string> check)
    {
        var docs = WorkbenchViewParser.Documents(Resp(
            "{\"documents\":[{\"id\":\"d1\",\"name\":\"Alpha\"},\"skip\",{\"id\":null},{}]}"));
        check(docs.Count == 3, "documents only object entries");
        check(docs[0].Id == "d1" && docs[0].Name == "Alpha", "document fields");
        check(docs[1].Id is null && docs[1].Name is null, "document null fallbacks");
        check(WorkbenchViewParser.Documents(Resp("[]")).Count == 0, "documents non-object result empty");

        var stats = WorkbenchViewParser.Stats(Resp("{\"documents\":3,\"blocks\":4,\"annotations\":5}"));
        check(stats.Documents == 3 && stats.Blocks == 4 && stats.Annotations == 5, "stats fields");
        var emptyStats = WorkbenchViewParser.Stats(Resp("{}"));
        check(emptyStats.Documents is null && emptyStats.Blocks is null && emptyStats.Annotations is null, "stats missing null");

        check(WorkbenchViewParser.DocumentId(Resp("{\"document\":{\"id\":\"d9\"}}")) == "d9", "document id");
        check(WorkbenchViewParser.DocumentId(Resp("{}")) is null, "document id missing");
        check(WorkbenchViewParser.FirstBlockId(Resp("{\"blocks\":[{\"id\":\"b9\"}]}")) == "b9", "first block id");
        check(WorkbenchViewParser.FirstBlockId(Resp("{\"blocks\":[]}")) is null, "first block empty");
        check(WorkbenchViewParser.FirstBlockId(Resp("{\"blocks\":\"nope\"}")) is null, "first block non-array");

        var folder = WorkbenchViewParser.ImportFolder(Resp("{\"imported\":2,\"skipped\":1,\"errors\":[1,{},null]}"));
        check(folder.Imported == 2 && folder.Skipped == 1 && folder.ErrorCount == 3, "import folder counts");
        var repair = WorkbenchViewParser.Repair(Resp("{\"rebuilt_blocks\":4,\"missing_objects\":[{},1],\"orphan_annotations\":[]}"));
        check(repair.RebuiltBlocks == 4 && repair.MissingObjects == 2 && repair.OrphanAnnotations == 0, "repair counts");

        var checkpoint = WorkbenchViewParser.Checkpoint(Resp("{\"status\":\"paused\",\"next\":\"resume\"}"));
        check(checkpoint.Status == "paused" && checkpoint.Next == "resume", "checkpoint fields");
        var fallback = WorkbenchViewParser.Checkpoint(Resp("{}"));
        check(fallback.Status == "?" && fallback.Next == "", "checkpoint defaults");
        check(WorkbenchViewParser.Status(Resp("{\"status\":\"done\"}")) == "done", "status field");
        check(WorkbenchViewParser.Status(Resp("{}")) is null, "status missing");

        var asset = WorkbenchViewParser.Asset(Resp("{\"id\":\"a1\",\"path\":\"p\",\"manifest_path\":\"m\"}"));
        check(asset.Id == "a1" && asset.Path == "p" && asset.ManifestPath == "m", "asset fields");
        check(WorkbenchViewParser.Path(Resp("{\"path\":\"ccos\"}")) == "ccos", "path field");
        check(WorkbenchViewParser.ImportedCount(Resp("{\"imported\":7}")) == 7, "imported count");
        check(WorkbenchViewParser.Verdict(Resp("{\"verdict\":\"pass\"}")) == "pass", "verdict field");
    }

    private static void OpenAndClaimViews(Action<bool, string> check)
    {
        var open = WorkbenchViewParser.Open(Resp(
            "{\"document\":{\"name\":\"Doc\"},\"blocks\":[{\"id\":\"b1\",\"text\":\"body\",\"kind\":\"paragraph\"},\"skip\",{}],\"annotations\":[{\"id\":\"a1\",\"text\":\"note\",\"review_status\":\"accepted\",\"kind\":\"evidence\"},7]}"));
        check(open is not null, "open object present");
        if (open is null) return;
        check(open.DocumentName == "Doc", "open document name");
        check(open.Blocks.Count == 2, "open blocks only objects");
        check(open.Blocks[0].Id == "b1" && open.Blocks[0].Text == "body" && open.Blocks[0].Kind == "paragraph", "open block fields");
        check(open.Blocks[1].Id is null && open.Blocks[1].Text is null, "open block fallbacks");
        check(open.Annotations.Count == 1, "open annotations only objects");
        check(open.Annotations[0].Id == "a1" && open.Annotations[0].Text == "note" &&
              open.Annotations[0].ReviewStatus == "accepted" && open.Annotations[0].Kind == "evidence", "open annotation fields");
        check(WorkbenchViewParser.Open(Resp("[]")) is null, "open non-object result null");
        check(WorkbenchDocumentOpenView.Empty.Blocks.Count == 0 && WorkbenchDocumentOpenView.Empty.DocumentName is null, "open empty view");

        var claims = WorkbenchViewParser.Claims(Resp(
            "{\"claims\":[{\"id\":\"c1\",\"text\":\"T\",\"status\":\"supported\",\"span\":[2,5],\"extra\":true}," +
            "{\"id\":\"c2\",\"sentence_span\":[1,null]}," +
            "{\"id\":\"c3\",\"span\":\"bad\",\"sentence_span\":[3,4]}," +
            "{\"id\":\"c4\",\"span\":[1,2,3]}," +
            "{\"id\":\"c5\"},\"skip\"]}"));
        check(claims.Count == 5, "claims only object entries");
        check(claims[0].Id == "c1" && claims[0].Text == "T" && claims[0].Status == "supported", "claim fields");
        check(claims[0].Anchor is not null && claims[0].Anchor!.Count == 2 && claims[0].Anchor!.At(0) == 2 && claims[0].Anchor!.At(1) == 5, "claim span");
        check(claims[0].Raw.TryGetProperty("extra", out var extra) && extra.ValueKind == JsonValueKind.True, "claim raw preserved");
        check(claims[1].Anchor is not null && claims[1].Anchor!.At(0) == 1 && claims[1].Anchor!.At(1) is null, "claim sentence_span + null element");
        check(claims[2].Anchor is not null && claims[2].Anchor!.At(0) == 3 && claims[2].Anchor!.At(1) == 4, "claim non-array span falls back");
        check(claims[3].Anchor is not null && claims[3].Anchor!.Count == 3, "claim anchor keeps raw count");
        check(claims[4].Anchor is null, "claim without anchor");

        var annotations = WorkbenchViewParser.Annotations(Resp(
            "{\"annotations\":[{\"id\":\"a1\",\"text\":\"N\",\"kind\":\"evidence\",\"review_status\":\"accepted\"},\"skip\"]}"));
        check(annotations.Count == 1 && annotations[0].Id == "a1" && annotations[0].Kind == "evidence", "annotations only objects");
        check(WorkbenchViewParser.Claims(Resp("{}")).Count == 0, "claims missing empty");
    }

    private static void SearchAndGraphViews(Action<bool, string> check)
    {
        var search = WorkbenchViewParser.Search(Resp(
            "{\"hits\":[{\"document_id\":\"d\",\"block_id\":\"b\",\"name\":\"N\",\"text\":\"X\"},\"skip\"],\"total\":42}"));
        check(search.Hits.Count == 1 && search.Hits[0].DocumentId == "d" && search.Hits[0].BlockId == "b" &&
              search.Hits[0].Name == "N" && search.Hits[0].Text == "X", "search hits");
        check(search.Total == 42, "search total");
        check(WorkbenchViewParser.Search(Resp("{\"hits\":[{}]}")).Total is null, "search total missing");

        var graph = WorkbenchViewParser.Graph(Resp(
            "{\"graph\":{\"digest\":\"abc\",\"nodes\":[{\"id\":\"n1\",\"type\":\"annotation\",\"label\":\"L\",\"ref\":\"r\",\"digest\":\"d\"},{\"id\":\"n2\"},\"skip\",null]," +
            "\"edges\":[{\"from\":\"n1\",\"to\":\"n2\",\"kind\":\"contains\"},{}]}}"));
        check(graph.Digest == "abc", "graph digest");
        check(graph.HasNodesArray && graph.NodeCount == 4, "graph raw node count");
        check(graph.Nodes.Count == 2, "graph nodes only objects");
        check(graph.Nodes[0].Id == "n1" && graph.Nodes[0].Type == "annotation" && graph.Nodes[0].Label == "L" &&
              graph.Nodes[0].Ref == "r" && graph.Nodes[0].Digest == "d", "graph node fields");
        check(graph.Nodes[1].Id == "n2" && graph.Nodes[1].Type == "?" && graph.Nodes[1].Label == "", "graph node defaults");
        check(graph.Edges.Count == 2 && graph.Edges[0].From == "n1" && graph.Edges[0].To == "n2" && graph.Edges[0].Kind == "contains", "graph edges");
        check(graph.Edges[1].From == "" && graph.Edges[1].Kind == "", "graph edge defaults");
        var noGraph = WorkbenchViewParser.Graph(Resp("{}"));
        check(!noGraph.HasNodesArray && noGraph.NodeCount == 0 && noGraph.Digest is null, "graph missing empty");
        var badNodes = WorkbenchViewParser.Graph(Resp("{\"graph\":{\"digest\":\"g\",\"nodes\":{}}}"));
        check(!badNodes.HasNodesArray && badNodes.Digest == "g", "graph non-array nodes");

        var validation = WorkbenchViewParser.Validation(Resp("{\"summary\":{\"error\":3}}"));
        check(validation.ErrorCount == 3, "validation error count");
        check(WorkbenchViewParser.Validation(Resp("{}")).ErrorCount == 0, "validation missing count");
    }

    private static void AgentExecuteAndReportViews(Action<bool, string> check)
    {
        var exec = WorkbenchViewParser.AgentExecute(Resp(
            "{\"verdict\":\"pass\",\"events\":[{\"step_id\":\"s1\",\"status\":\"ok\",\"tool\":\"export\"},\"skip\",{\"step_id\":\"s2\"}]}"));
        check(exec.Verdict == "pass", "execute verdict");
        check(exec.EventCount == 3, "execute raw event count");
        check(exec.Events.Count == 2, "execute events only objects");
        check(exec.Events[0].StepId == "s1" && exec.Events[0].Status == "ok" && exec.Events[0].Tool == "export", "execute event fields");
        check(exec.Events[1].StepId == "s2" && exec.Events[1].Status is null && exec.Events[1].Tool is null, "execute event fallbacks");
        var noEvents = WorkbenchViewParser.AgentExecute(Resp("{\"verdict\":\"fail\"}"));
        check(noEvents.EventCount is null && noEvents.Verdict == "fail" && noEvents.Events.Count == 0, "execute missing events");
        check(WorkbenchViewParser.AgentExecute(Resp("{}")).Verdict == "?", "execute verdict default");

        var report = WorkbenchViewParser.AgentReport(Resp(
            "{\"markdown\":\"# M\",\"plan\":{\"steps\":[{\"id\":\"s1\",\"executor\":\"x\"},\"bad\",{\"id\":\"s2\"}]}}"));
        check(report.Markdown == "# M", "report markdown");
        check(report.PlanSteps.Count == 2, "report plan steps only objects");
        check(report.PlanSteps[0].Id == "s1" && report.PlanSteps[0].Executor == "x", "report step fields");
        check(report.PlanSteps[1].Id == "s2" && report.PlanSteps[1].Executor is null, "report step fallbacks");
        check(WorkbenchViewParser.AgentReport(Resp("{}")).Markdown == "", "report markdown default");
    }

    private static void ModuleBoundary(Action<bool, string> check)
    {
        var text = "{\"schema\":\"nf-module/1\",\"id\":\"m1\",\"title\":\"标题\",\"template\":\"# {{A}}\",\"number\":1.5,\"ok\":true}";
        var module = WorkbenchJsonBoundary.ParseModule(text);
        check(module is not null, "module parsed");
        if (module is null) return;
        check(module.Schema == "nf-module/1" && module.Id == "m1" && module.Title == "标题", "module fields");
        check(module.PropertyCount == 6 && !module.IsEmpty, "module property count");
        Eq(check, module.RawJson, JsonNode.Parse(text)!.ToJsonString(), "module compact parity");
        Eq(check, WorkbenchJsonBoundary.ModuleIndented(module),
            JsonNode.Parse(text)!.ToJsonString(Indented), "module indented parity");
        check(JsonNode.DeepEquals(WorkbenchJsonBoundary.ModuleObject(module), JsonNode.Parse(text)), "module object roundtrip");
        check(WorkbenchModule.Empty.IsEmpty && WorkbenchJsonBoundary.ParseModule("{}")!.IsEmpty, "empty module");
        check(WorkbenchJsonBoundary.ParseModule("[]") is null, "module non-object null");
        check(WorkbenchJsonBoundary.ParseModule("null") is null, "module null null");
        check(WorkbenchJsonBoundary.ParseModule("{\"schema\":1}")!.Schema is null, "module non-string schema");
        var threw = false;
        try { WorkbenchJsonBoundary.ParseModule("{bad"); } catch (JsonException) { threw = true; }
        check(threw, "module invalid json throws");
    }

    private static void PlanViewBoundary(Action<bool, string> check)
    {
        var steps = new JsonArray
        {
            new JsonObject { ["id"] = "S01", ["stage"] = "N01", ["executor"] = "module", ["module"] = "mod-a" },
            new JsonObject { ["id"] = "S02" },
            new JsonObject { ["id"] = "S03", ["module"] = "" },
            "skip",
        };
        var plan = new JsonObject
        {
            ["schema"] = "nf-assembly-plan/2",
            ["steps"] = steps,
            ["modules"] = new JsonArray { new JsonObject() },
            ["slots"] = new JsonArray { new JsonObject(), new JsonObject() },
        };
        var view = WorkbenchJsonBoundary.PlanView(plan);
        check(view is not null, "plan view present");
        if (view is not null)
        {
            check(view.Schema == "nf-assembly-plan/2" && view.HasStepsArray, "plan schema/steps");
            check(view.Steps.Count == 3, "plan object steps only");
            check(view.ModuleCount == 1 && view.SlotCount == 2, "plan module/slot counts");
            for (var i = 0; i < view.Steps.Count; i++)
            {
                var legacy = (JsonObject)steps[i]!;
                Eq(check, WorkbenchDisplay.StepLine(view.Steps[i]), WorkbenchPlanText.StepLine(legacy), "step line parity " + i);
            }
        }
        check(WorkbenchJsonBoundary.PlanView(null) is null, "plan view null");
        check(WorkbenchJsonBoundary.PlanSchema(plan) == "nf-assembly-plan/2", "plan schema helper");
        check(WorkbenchJsonBoundary.PlanSchema(new JsonObject()) is null, "plan schema missing");
        var emptyPlan = WorkbenchJsonBoundary.PlanView(new JsonObject())!;
        check(emptyPlan.Steps.Count == 0 && !emptyPlan.HasStepsArray && emptyPlan.ModuleCount == 0 && emptyPlan.SlotCount == 0, "plan empty view");
        Eq(check, WorkbenchJsonBoundary.MetaDigest(new JsonObject { ["markdown_digest"] = "abc" }), "abc", "meta digest");
        Eq(check, WorkbenchJsonBoundary.MetaDigest(null), "", "meta digest null");
        Eq(check, WorkbenchJsonBoundary.MetaDigest(new JsonObject()), "", "meta digest missing");
    }

    private static void AssembleInputsAndProvenance(Action<bool, string> check)
    {
        var inputs = new WorkbenchAssembleInputs();
        inputs.Set("SLT-01", "A");
        inputs.Set("SLT-02", "B");
        inputs.Set("SLT-01", "C");
        check(inputs.Count == 2, "assemble inputs count");
        var obj = WorkbenchJsonBoundary.AssembleInputsObject(inputs);
        Eq(check, obj.ToJsonString(), "{\"SLT-01\":\"C\",\"SLT-02\":\"B\"}", "assemble inputs order/replace");

        var legacyInputs = new JsonObject { ["SLT-01"] = "C", ["SLT-02"] = "B" };
        var provenance = new Dictionary<string, string> { ["SLT-01"] = "asset-1 · sha256:abc" };
        var (legacyProv, legacyLabels) = WorkbenchPlanText.ProvenanceFor(legacyInputs, provenance);
        var typedProv = WorkbenchJsonBoundary.ProvenanceFor(inputs, provenance);
        check(typedProv.Count == legacyProv.Count && typedProv.Count == 1, "provenance count parity");
        check(typedProv.Entries.Count == 1 && typedProv.Entries[0].Key == "SLT-01" && typedProv.Entries[0].Value == "asset-1 · sha256:abc",
            "provenance entries");
        check(typedProv.Labels.Count == legacyLabels.Count && typedProv.Labels[0] == legacyLabels[0], "provenance labels parity");
        Eq(check, WorkbenchJsonBoundary.ProvenanceIndented(typedProv), legacyProv.ToJsonString(Indented), "provenance json parity");

        var artifacts = new List<WorkbenchArtifact>
        {
            new("id1", "artifact", "label", "digest", "ref"),
            new("id2", "code", "l2", "d2", "r2"),
        };
        var legacyArtifacts = new JsonArray
        {
            new JsonObject { ["id"] = "id1", ["type"] = "artifact", ["label"] = "label", ["digest"] = "digest", ["ref"] = "ref" },
            new JsonObject { ["id"] = "id2", ["type"] = "code", ["label"] = "l2", ["digest"] = "d2", ["ref"] = "r2" },
        };
        check(JsonNode.DeepEquals(new JsonArray(WorkbenchJsonBoundary.ArtifactObjects(artifacts).Select(n => (JsonNode)n).ToArray()), legacyArtifacts), "artifact objects");
    }

    private static void SearchHistoryBoundary(Action<bool, string> check)
    {
        var history = WorkbenchJsonBoundary.ParseSearchHistory("[\"a\",\"\",\"b\",1,null,\"c\"]");
        check(history.Count == 3 && history[0] == "a" && history[1] == "b" && history[2] == "c", "history parse");
        check(WorkbenchJsonBoundary.ParseSearchHistory("{\"x\":1}").Count == 0, "history non-array empty");
        var legacy = new JsonArray();
        legacy.Add("a");
        legacy.Add("中文\"q");
        legacy.Add("b");
        Eq(check, WorkbenchJsonBoundary.SerializeSearchHistory(new[] { "a", "中文\"q", "b" }), legacy.ToJsonString(), "history serialize parity");
    }

    private static void AgentPlanBoundary(Action<bool, string> check)
    {
        var oldBuiltin = AgentPlanFactory.BuiltinPlan("goal", "suggest", "d1", "Title", "# body", "ap_x");
        var builtin = WorkbenchJsonBoundary.BuiltinAgentPlan("goal", "suggest", "d1", "Title", "# body", "ap_x");
        Eq(check, builtin.RawJson, oldBuiltin.ToJsonString(), "builtin plan raw parity");
        check(builtin.HasStepsArray && builtin.StepCount == 1, "builtin plan steps");
        check(builtin.Steps[0] is not null && builtin.Steps[0]!.Id == "s001" && builtin.Steps[0]!.Tool == "fulltext-search" &&
              builtin.Steps[0]!.Risk == "R0", "builtin step typed fields");

        var oldAuto = AgentPlanFactory.AutoPlanSteps("请做质量检查", "d1", "T", "# body");
        var auto = WorkbenchJsonBoundary.AutoAgentSteps("请做质量检查", "d1", "T", "# body");
        check(auto.Count == 2 && oldAuto.Count == 2, "auto plan steps count");
        Eq(check, auto[0].RawJson, oldAuto[0]!.ToJsonString(), "auto step raw parity");
        check(auto[0].Id == "s001" && auto[1].Id == "s002" && auto[1].Tool == "quality-lite", "auto step fields");

        Eq(check, WorkbenchJsonBoundary.NormalizeAgentArgs(""), "{}", "args empty");
        var rawObject = "{\"b\":2,\"a\":[1,true,null]}";
        Eq(check, WorkbenchJsonBoundary.NormalizeAgentArgs(rawObject), JsonNode.Parse(rawObject)!.ToJsonString(), "args object canonical");
        var rawArray = "[1,2]";
        Eq(check, WorkbenchJsonBoundary.NormalizeAgentArgs(rawArray), new JsonObject { ["value"] = rawArray }.ToJsonString(), "args non-object wrapped");
        Eq(check, WorkbenchJsonBoundary.NormalizeAgentArgs("null"), new JsonObject { ["value"] = "null" }.ToJsonString(), "args json null wrapped");
        var threw = false;
        try { WorkbenchJsonBoundary.NormalizeAgentArgs("{bad"); } catch (JsonException) { threw = true; }
        check(threw, "args invalid json throws");

        var argsJson = WorkbenchJsonBoundary.NormalizeAgentArgs("{\"q\":\"x\"}");
        var step = WorkbenchJsonBoundary.CreateAgentStep("s001", "fulltext-search", argsJson, false);
        var oldStep = new JsonObject
        {
            ["id"] = "s001", ["tool"] = "fulltext-search", ["args"] = JsonNode.Parse(argsJson),
            ["effect"] = "read", ["risk"] = "R0", ["reversible"] = true, ["status"] = "pending",
        };
        Eq(check, step.RawJson, oldStep.ToJsonString(), "manual read step parity");
        var writeStep = WorkbenchJsonBoundary.CreateAgentStep("s002", "export", "{}", true);
        var oldWrite = new JsonObject
        {
            ["id"] = "s002", ["tool"] = "export", ["args"] = new JsonObject(),
            ["effect"] = "write", ["risk"] = "R1", ["reversible"] = true, ["status"] = "pending",
        };
        Eq(check, writeStep.RawJson, oldWrite.ToJsonString(), "manual write step parity");

        var typedSteps = new List<WorkbenchAgentStep> { step, writeStep };
        var custom = WorkbenchJsonBoundary.CustomAgentPlan("g", "suggest", "d1", typedSteps, "ap_test");
        var oldCustom = new JsonObject
        {
            ["schema"] = "nf-agent-plan/1",
            ["id"] = "ap_test",
            ["goal"] = "g",
            ["mode"] = "suggest",
            ["context"] = new JsonObject { ["selection"] = "d1" },
            ["steps"] = new JsonArray { JsonNode.Parse(step.RawJson), JsonNode.Parse(writeStep.RawJson) },
            ["budget"] = new JsonObject { ["max_steps"] = 2, ["max_tokens"] = 4000, ["max_seconds"] = 120 },
            ["permissions"] = new JsonObject { ["profile"] = "suggest", ["scopes"] = new JsonArray { "draft", "project" } },
            ["status"] = "planned",
        };
        Eq(check, custom.RawJson, oldCustom.ToJsonString(), "custom plan parity");
        check(custom.StepCount == 2 && custom.Steps[0]!.Id == "s001" && custom.Steps[1]!.Risk == "R1", "custom plan typed steps");
        check(JsonNode.DeepEquals(WorkbenchJsonBoundary.AgentPlanObject(custom), oldCustom), "agent plan object roundtrip");

        var one = WorkbenchJsonBoundary.SingleAgentStep(custom, 1);
        var oldOne = (JsonObject)oldCustom.DeepClone();
        oldOne["steps"] = new JsonArray { JsonNode.Parse(writeStep.RawJson)!.DeepClone() };
        ((JsonObject)oldOne["budget"]!)["max_steps"] = 1;
        check(JsonNode.DeepEquals(one, oldOne), "single step plan parity");
        var missing = WorkbenchJsonBoundary.SingleAgentStep(custom, 9);
        check(((JsonArray)missing["steps"]!).Count == 2, "single step out of range keeps steps");
        check(((JsonObject)missing["budget"]!)["max_steps"]!.GetValue<int>() == 1, "single step budget updated");

        var export = WorkbenchJsonBoundary.ExportAgentPlan("# md", "C:/out");
        var exportNode = JsonNode.Parse(export.RawJson)!.AsObject();
        check((string?)exportNode["schema"] == "nf-agent-plan/1" && (string?)exportNode["goal"] == "导出当前工作台结果" &&
              (string?)exportNode["mode"] == "co_pilot", "export plan header");
        var exportStep = (JsonObject)((JsonArray)exportNode["steps"]!)[0]!;
        check((string?)exportStep["id"] == "s001" && (string?)exportStep["tool"] == "export" &&
              (string?)exportStep["effect"] == "write" && (string?)exportStep["risk"] == "R1", "export plan step");
        var exportArgs = (JsonObject)exportStep["args"]!;
        check((string?)exportArgs["format"] == "md" && (string?)exportArgs["markdown"] == "# md" &&
              (string?)exportArgs["title"] == "Workbench result" && (string?)exportArgs["out_dir"] == "C:/out", "export plan args");
        check((int?)exportNode["budget"]!["max_steps"] == 1 && (int?)exportNode["budget"]!["max_tokens"] == 1000, "export plan budget");
    }

    private static void AgentRunAndModuleRunBoundary(Action<bool, string> check)
    {
        var plan = WorkbenchJsonBoundary.BuiltinAgentPlan("goal", "suggest", "d1", "Title", "# body", "ap_x");
        var oldPlan = AgentPlanFactory.BuiltinPlan("goal", "suggest", "d1", "Title", "# body", "ap_x");
        const string savedAt = "2026-01-01T00:00:00.0000000+00:00";
        var runJson = WorkbenchJsonBoundary.AgentRunJson(plan, 1, true, savedAt);
        var oldPayload = new JsonObject
        {
            ["plan"] = oldPlan.DeepClone(), ["cursor"] = 1, ["cancelled"] = true, ["saved_at"] = savedAt,
        }.ToJsonString(Indented);
        Eq(check, runJson, oldPayload, "agent run json parity");
        var run = WorkbenchJsonBoundary.ParseAgentRun(runJson);
        check(run is not null, "agent run parsed");
        if (run is not null)
        {
            check(run.Cursor == 1 && run.Cancelled, "agent run cursor/cancelled");
            Eq(check, run.Plan.RawJson, oldPlan.ToJsonString(), "agent run plan parity");
            check(run.Plan.StepCount == 1 && run.Plan.Steps[0]!.Id == "s001", "agent run plan typed steps");
        }
        check(WorkbenchJsonBoundary.ParseAgentRun("[]") is null, "agent run non-object corrupt");
        check(WorkbenchJsonBoundary.ParseAgentRun("{\"cursor\":2}") is null, "agent run missing plan corrupt");
        check(WorkbenchJsonBoundary.ParseAgentRun("{\"plan\":5}") is null, "agent run non-object plan corrupt");
        var runDefaults = WorkbenchJsonBoundary.ParseAgentRun("{\"plan\":{\"steps\":[]}}");
        check(runDefaults is not null && runDefaults.Cursor == 0 && !runDefaults.Cancelled, "agent run defaults");
        var malformed = WorkbenchJsonBoundary.ParseAgentRun("{\"plan\":{\"steps\":[1,{\"id\":\"s002\",\"tool\":\"x\"}]}}");
        check(malformed is not null && malformed.Plan.HasStepsArray && malformed.Plan.StepCount == 2 &&
              malformed.Plan.Steps[0] is null && malformed.Plan.Steps[1]!.Tool == "x", "agent run non-object step preserved as null");

        var blocks = new List<WorkbenchBlockView>
        {
            new("b1", "one", "paragraph"),
            new(null, null, null),
        };
        const string at = "2026-01-01T00:00:00.0000000+00:00";
        var snapshot = WorkbenchJsonBoundary.ModuleRunJson("mod-brief", "d1", at, plan, blocks);
        var oldSnapshot = new JsonObject
        {
            ["module"] = "mod-brief",
            ["document_id"] = "d1",
            ["at"] = at,
            ["plan"] = oldPlan.DeepClone(),
            ["blocks_before"] = new JsonArray
            {
                new JsonObject { ["id"] = "b1", ["text"] = "one" },
                new JsonObject { ["id"] = "", ["text"] = "" },
            },
        }.ToJsonString(Indented);
        Eq(check, snapshot, oldSnapshot, "module run snapshot parity");
        var rows = WorkbenchJsonBoundary.ParseModuleRunBlocksBefore(snapshot);
        check(rows is not null && rows.Count == 2 && rows[0].Id == "b1" && rows[0].Text == "one" &&
              rows[1].Id == "" && rows[1].Text == "", "module run blocks parsed");
        check(WorkbenchJsonBoundary.ParseModuleRunBlocksBefore("{}") is null, "module run missing blocks_before");
        check(WorkbenchJsonBoundary.ParseModuleRunBlocksBefore("{\"blocks_before\":{}}") is null, "module run non-array blocks_before");
        check(WorkbenchJsonBoundary.ParseModuleRunBlocksBefore("[]") is null, "module run non-object root");
        var nullDoc = WorkbenchJsonBoundary.ModuleRunJson("m", null, at, plan, blocks);
        check(JsonNode.Parse(nullDoc)!["document_id"] is null && JsonNode.Parse(nullDoc)!.AsObject().ContainsKey("document_id"),
            "module run null document_id key retained");
    }

    private static void AdeTaskAndPatchBoundary(Action<bool, string> check)
    {
        var task = new WorkbenchAdeTask("at_1", "n1", "block");
        task.AddStep("n2");
        var oldTask = new JsonObject
        {
            ["schema"] = "nf-artifact-task/1",
            ["id"] = "at_1",
            ["graph_id"] = "ag_workbench",
            ["revision"] = 0,
            ["goal"] = "编辑所选对象",
            ["mode"] = "co_pilot",
            ["granularity"] = "block",
            ["selection"] = new JsonArray { new JsonObject { ["node_id"] = "n1", ["type"] = "block" } },
            ["annotations"] = new JsonArray(),
            ["constraints"] = new JsonArray(),
            ["plan"] = new JsonArray
            {
                new JsonObject
                {
                    ["id"] = "s01", ["op"] = "patch", ["node_ids"] = new JsonArray { "n1" },
                    ["effect"] = "write", ["risk"] = "R1", ["reversible"] = true, ["expected"] = "块正文被替换",
                },
                new JsonObject
                {
                    ["id"] = "s02", ["op"] = "patch", ["node_ids"] = new JsonArray { "n2" },
                    ["effect"] = "write", ["risk"] = "R1", ["reversible"] = true,
                },
            },
            ["expected"] = "块正文被替换",
            ["status"] = "planned",
        };
        Eq(check, WorkbenchJsonBoundary.AdeTaskJson(task), oldTask.ToJsonString(Indented), "ade task json parity");
        check(task.Plan.Count == 2 && task.Plan[0].Id == "s01" && task.Plan[0].Expected is not null && task.Plan[1].Expected is null,
            "ade task typed plan");
        task.AddStep("n3");
        check(task.Plan[2].Id == "s03", "ade task add step id");

        var patch = new WorkbenchAdePatch("pt_1", "at_1", "abc123", "n1", "after", "digest");
        var oldPatch = new JsonObject
        {
            ["schema"] = "nf-artifact-patch/1",
            ["id"] = "pt_1",
            ["task_id"] = "at_1",
            ["base_revision"] = 0,
            ["base_graph_digest"] = "abc123",
            ["ops"] = new JsonArray
            {
                new JsonObject
                {
                    ["op"] = "replace-block", ["node_id"] = "n1", ["text"] = "after", ["before_digest"] = "digest",
                },
            },
        };
        Eq(check, WorkbenchJsonBoundary.AdePatchCompact(patch), oldPatch.ToJsonString(), "ade patch compact parity");
        var oldWithDigest = (JsonObject)oldPatch.DeepClone();
        oldWithDigest["digest"] = "deadbeef";
        Eq(check, WorkbenchJsonBoundary.AdePatchJson(patch, "deadbeef"), oldWithDigest.ToJsonString(Indented), "ade patch json with digest");
    }

    private static void CodeFormatBoundary(Action<bool, string> check)
    {
        const string compact = "{\"a\": 1, \"b\": [true, null, 3.5], \"s\": \"hi\"}";
        var old = JsonNode.Parse(compact)!.ToJsonString(Indented);
        var formatted = WorkbenchJsonBoundary.FormatJson(compact);
        check(formatted == old, "format json parity");
        check(WorkbenchJsonBoundary.FormatJson("null") is null, "format json null returns null");
        Eq(check, WorkbenchJsonBoundary.FormatJson("1") ?? "", JsonNode.Parse("1")!.ToJsonString(Indented), "format json scalar");
        var threw = false;
        try { WorkbenchJsonBoundary.FormatJson("{bad"); } catch (JsonException) { threw = true; }
        check(threw, "format json invalid throws");
    }

    private static void DisplayParity(Action<bool, string> check)
    {
        var cases = new JsonObject[]
        {
            new() { ["id"] = "S01", ["stage"] = "N01", ["executor"] = "module", ["module"] = "mod-a" },
            new() { ["id"] = "S02" },
            new() { ["id"] = "S03", ["module"] = "" },
            new() { ["stage"] = "x", ["executor"] = "y" },
        };
        foreach (var oldStep in cases)
        {
            var view = WorkbenchViewParser.PlanView(JsonSerializer.SerializeToElement(new JsonObject
            {
                ["steps"] = new JsonArray { oldStep.DeepClone() },
            }))!;
            Eq(check, WorkbenchDisplay.StepLine(view.Steps[0]), WorkbenchPlanText.StepLine(oldStep), "display step line parity");
        }
        var direct = JsonSerializer.SerializeToElement(new JsonObject { ["steps"] = new JsonArray { new JsonObject { ["id"] = "S01" } } });
        var empty = WorkbenchViewParser.PlanView(direct)!;
        Eq(check, WorkbenchDisplay.StepLine(empty.Steps[0]), "S01 ·  · ", "display step line no module");
    }
}
