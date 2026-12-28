using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>P0 生产链：import → draft-create → quick-assemble → export。只编排 core，不复制语义。</summary>
public sealed class ProductionService
{
    private readonly CoreNative _client;

    public ProductionService(CoreNative client) => _client = client;

    public string AbiVersion => _client.AbiVersion();
    public CoreNative Client => _client;

    public CoreResponse ImportFile(string path)
    {
        var payload = new JsonObject
        {
            ["file"] = Path.GetFullPath(path),
            ["source"] = new JsonObject
            {
                ["kind"] = "file",
                ["name"] = Path.GetFileName(path)
            }
        };
        return _client.Call(CoreOps.op_import, payload);
    }

    public CoreResponse CreateDraft(string title, string text) =>
        _client.Call(CoreOps.op_draft_create, new JsonObject
        {
            ["title"] = string.IsNullOrWhiteSpace(title) ? CoreUxText.Get("UxCode_CoreA_Production_001") : title,
            ["text"] = text
        });

    public CoreResponse Build(string title, string text)
    {
        if (string.IsNullOrWhiteSpace(text))
        {
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", CoreUxText.Get("UxCode_CoreA_Production_002"), CoreUxText.Get("UxCode_CoreA_Production_003"), 2));
        }
        var draft = CreateDraft(title, text);
        if (!draft.Ok) return draft;
        if (draft.Result is not JsonObject draftObject)
        {
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_CoreA_Production_004"), CoreUxText.Get("UxCode_CoreA_Production_005"), 4));
        }
        return _client.Call(CoreOps.op_quick_assemble, new JsonObject { ["draft"] = draftObject.DeepClone() });
    }

    public CoreResponse RunAssemble(JsonObject plan, string runDir, string mode = "all")
    {
        Directory.CreateDirectory(runDir);
        return _client.Call(CoreOps.op_assemble_run, new JsonObject
        {
            ["plan"] = plan.DeepClone(),
            ["run_dir"] = Path.GetFullPath(runDir),
            ["mode"] = mode
        });
    }

    public CoreResponse ResumeAssemble(string runDir, bool confirmGate, bool recompute = false, JsonObject? plan = null)
    {
        var args = new JsonObject
        {
            ["run_dir"] = Path.GetFullPath(runDir),
            ["confirm_gate"] = confirmGate,
            ["recompute"] = recompute
        };
        if (plan is not null) args["plan"] = plan.DeepClone();
        return _client.Call(CoreOps.op_assemble_resume, args);
    }

    public CoreResponse RollbackAssemble(string runDir)
        => _client.Call(CoreOps.op_assemble_rollback, new JsonObject
        {
            ["run_dir"] = Path.GetFullPath(runDir)
        });

    public CoreResponse Validate(string markdown, JsonObject spec, JsonObject plan, string level = "L0")
        => _client.Call(CoreOps.op_validate, new JsonObject
        {
            ["markdown"] = markdown,
            ["spec"] = spec.DeepClone(),
            ["plan"] = plan.DeepClone(),
            ["level"] = level
        });

    public CoreResponse BuildV2(string title, string text, IEnumerable<JsonObject>? claims = null, JsonObject? inputs = null)
    {
        if (string.IsNullOrWhiteSpace(text))
        {
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", CoreUxText.Get("UxCode_CoreA_Production_002"), CoreUxText.Get("UxCode_CoreA_Production_003"), 2));
        }
        var draft = CreateDraft(title, text);
        if (!draft.Ok) return draft;
        if (draft.Result is not JsonObject draftObject)
        {
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_CoreA_Production_004"), CoreUxText.Get("UxCode_CoreA_Production_005"), 4));
        }
        var args = new JsonObject { ["draft"] = draftObject.DeepClone() };
        if (inputs is not null && inputs.Count > 0) args["inputs"] = inputs.DeepClone();
        if (claims is not null)
        {
            var rows = claims.Select(c => (JsonNode)c.DeepClone()).ToArray();
            if (rows.Length > 0) args["claims"] = new JsonArray(rows);
        }
        return _client.Call(CoreOps.op_workbench_assemble_v2, args);
    }

    public CoreResponse AgentReport(string title, string text, JsonObject policy, JsonObject? module = null, string? outDir = null)
    {
        if (string.IsNullOrWhiteSpace(text))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", CoreUxText.Get("UxCode_CoreA_Production_002"), CoreUxText.Get("UxCode_CoreA_Production_003"), 2));
        var draft = _client.Call(CoreOps.op_draft_create, new JsonObject
        {
            ["title"] = string.IsNullOrWhiteSpace(title) ? "Agent report" : title,
            ["text"] = text
        });
        if (!draft.Ok) return draft;
        var args = new JsonObject
        {
            ["draft"] = draft.Result.Require().DeepClone(),
            ["policy"] = policy.DeepClone(),
            ["title"] = title
        };
        if (module is not null) args["module"] = module.DeepClone();
        if (!string.IsNullOrWhiteSpace(outDir))
        {
            Directory.CreateDirectory(outDir);
            args["out_dir"] = Path.GetFullPath(outDir);
        }
        return _client.Call(CoreOps.op_agent_report_v2, args);
    }

    public CoreResponse Export(string title, string markdown, string outDir, string format = "md")
    {
        if (format is not ("md" or "docx" or "zip" or "json" or "html" or "epub" or "pdf"))
        {
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", CoreUxText.Format("UxCode_CoreA_Production_ExportUnsupportedFormat", format), CoreUxText.Get("UxCode_CoreA_Production_006"), 2));
        }
        return _client.Call(CoreOps.op_export, new JsonObject
        {
            ["format"] = format,
            ["out_dir"] = Path.GetFullPath(outDir),
            ["markdown"] = markdown,
            ["title"] = string.IsNullOrWhiteSpace(title) ? "NF Export" : title
        });
    }

    public static string MarkdownOf(CoreResponse response) =>
        response.Result?["markdown"]?.GetValue<string>() ?? "";
}
