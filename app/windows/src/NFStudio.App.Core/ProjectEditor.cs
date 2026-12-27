using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>项目评审写回：canonical 前像 → history → project-validate → 原子写。</summary>
public sealed class ProjectEditor
{
    private readonly CoreNative _client;

    public ProjectEditor(CoreNative client) => _client = client;

    public CoreResponse Review(string path, bool approve, string reviewer, string note)
    {
        if (string.IsNullOrWhiteSpace(reviewer))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", CoreUxText.Get("UxCode_CoreA_ProjectEditor_001"), CoreUxText.Get("UxCode_CoreA_ProjectEditor_002"), 2));
        if (string.IsNullOrWhiteSpace(note))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", CoreUxText.Get("UxCode_CoreA_ProjectEditor_003"), CoreUxText.Get("UxCode_CoreA_ProjectEditor_004"), 2));
        if (!File.Exists(path))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", CoreUxText.Get("UxCode_CoreA_ProjectEditor_005"), CoreUxText.Get("UxCode_CoreA_ProjectEditor_006"), 2));
        var readError = ReadProject(path, out var raw);
        if (readError is not null) return readError;

        var canonical = _client.Call(CoreOps.op_canonical, new JsonObject { ["value"] = raw.DeepClone() });
        if (!canonical.Ok) return canonical;
        var digest = canonical.Result?["digest"]?.GetValue<string>();
        if (string.IsNullOrEmpty(digest))
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_CoreA_ProjectEditor_007"), CoreUxText.Get("UxCode_CoreA_ProjectEditor_008"), 4));

        var updated = BuildReviewed(raw, approve, reviewer, note, digest);
        var validated = _client.Call(CoreOps.op_project_validate, new JsonObject { ["project"] = updated.DeepClone() });
        if (!validated.Ok) return validated;
        return WriteReviewed(path, updated);
    }

    /// <summary>读盘并解析；失败时返回旧文案的 CoreResponse（不抛）。</summary>
    private static CoreResponse? ReadProject(string path, out JsonObject project)
    {
        try
        {
            project = JsonNode.Parse(File.ReadAllText(path)) as JsonObject
                ?? throw new InvalidOperationException(CoreUxText.Get("UxCode_CoreA_ProjectEditor_009"));
            return null;
        }
        catch (Exception ex)
        {
            project = new JsonObject();
            return new CoreResponse(false, 2, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_CoreA_ProjectEditor_010") + ex.Message, CoreUxText.Get("UxCode_CoreA_ProjectEditor_011"), 2));
        }
    }

    /// <summary>评审写回的文档形态：status / review / history 追加（纯函数，可直接单测）。</summary>
    internal static JsonObject BuildReviewed(JsonObject raw, bool approve, string reviewer, string note, string digest)
    {
        var updated = (JsonObject)raw.DeepClone();
        var oldStatus = raw["status"]?.GetValue<string>() ?? "authoring";
        updated["status"] = approve ? "reviewed" : oldStatus;
        updated["review"] = new JsonObject
        {
            ["state"] = approve ? "approved" : "rejected",
            ["reviewer"] = reviewer,
            ["note"] = note,
            ["subject_digest"] = digest
        };
        var history = raw["history"] as JsonArray ?? new JsonArray();
        var nextHistory = new JsonArray();
        foreach (var item in history) nextHistory.Add(item?.DeepClone());
        nextHistory.Add(new JsonObject
        {
            ["op"] = "review",
            ["at"] = DateTimeOffset.UtcNow.ToString("O"),
            ["digest"] = digest
        });
        updated["history"] = nextHistory;
        return updated;
    }

    /// <summary>原子写回并清理临时文件；失败返回旧文案的写错误。</summary>
    private static CoreResponse WriteReviewed(string path, JsonObject updated)
    {
        var temp = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(path)).Require(), ".nf-project-" + Guid.NewGuid().ToString("N") + ".json");
        try
        {
            AtomicFile.WriteAllText(temp, updated.ToJsonString() + Environment.NewLine);
            File.Move(temp, path, true);
            return new CoreResponse(true, 0, new JsonObject { ["path"] = Path.GetFullPath(path), ["project"] = updated.DeepClone() }, null);
        }
        catch (Exception ex)
        {
            try { if (File.Exists(temp)) File.Delete(temp); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", CoreUxText.Get("UxCode_CoreA_ProjectEditor_012") + ex.Message, CoreUxText.Get("UxCode_CoreA_ProjectEditor_013"), 2));
        }
    }
}
