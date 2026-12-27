using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Workbench;

/// <summary>A cursor counts only confirmed successes in this exact plan. A pending
/// write interrupted before acknowledgement requires review, never automatic replay.</summary>
public sealed class AgentProgress(string path)
{
    private string? _snapshot;
    public bool Uncertain { get; private set; }
    public string? Context { get; private set; }
    public string Goal { get; private set; } = "";
    public string FilePath => path;

    public static string Fingerprint(string? document, string title, string text, string goal, string revision = "")
    {
        var bytes = JsonSerializer.SerializeToUtf8Bytes(new[] { document ?? "", title, text.ReplaceLineEndings("\n"), goal.Trim(), revision });
        return Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes));
    }

    public static string DocumentRevision(WorkbenchDocumentOpenView document) =>
        Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(document)));

    public static bool DocumentCurrent(IadeWorkspaceService workspace, string? document, string revision)
    {
        if (document is null) return revision.Length == 0;
        var response = workspace.Open(document);
        return response.Ok && WorkbenchViewParser.Open(response) is { } view && DocumentRevision(view) == revision;
    }

    public static AgentProgress Start(string folder, string context) =>
        new(Path.Combine(folder, "run-" + Guid.NewGuid().ToString("N") + ".json")) { Context = context };

    public static IEnumerable<string> History(string folder)
    {
        if (!Directory.Exists(folder)) return [];
        return new DirectoryInfo(folder).EnumerateFiles("*.json")
            .Where(file => (file.Attributes & FileAttributes.ReparsePoint) == 0 &&
                (file.Name == "last.json" || (file.Name.StartsWith("run-", StringComparison.Ordinal) &&
                 Guid.TryParseExact(Path.GetFileNameWithoutExtension(file.Name)[4..], "N", out _))))
            .OrderByDescending(f => f.LastWriteTimeUtc).ThenBy(f => f.Name).Select(f => f.FullName);
    }

    public static bool Valid(WorkbenchAgentPlan plan, int cursor)
    {
        if (cursor < 0 || cursor > plan.StepCount || !plan.HasStepsArray || plan.StepCount is < 1 or > 50)
            return false;
        var ids = new HashSet<string>(StringComparer.Ordinal);
        foreach (var step in plan.Steps)
            if (step is null || string.IsNullOrWhiteSpace(step.Tool) || string.IsNullOrWhiteSpace(step.Id) || !ids.Add(step.Id))
                return false;
        using var doc = JsonDocument.Parse(plan.RawJson);
        var root = doc.RootElement;
        return root.TryGetProperty("budget", out var budget) && budget.ValueKind == JsonValueKind.Object &&
            budget.TryGetProperty("max_steps", out var limit) && limit.ValueKind == JsonValueKind.Number &&
            limit.TryGetInt32(out var n) && n >= plan.StepCount;
    }

    public static bool Accepted(CoreResponse response, WorkbenchAgentStep step)
    {
        if (!response.Ok) return false;
        var outcome = WorkbenchViewParser.AgentExecute(response);
        return outcome.Verdict == "pass" && outcome.EventCount == 1 &&
            outcome.Events is [{ Status: "ok" } item] && item.StepId == step.Id && item.Tool == step.Tool;
    }

    public WorkbenchAgentRun? Load()
    {
        var text = File.ReadAllText(path);
        using var json = JsonDocument.Parse(text);
        var run = WorkbenchJsonBoundary.ParseAgentRun(text);
        if (run is null || !Valid(run.Plan, run.Cursor) ||
            !json.RootElement.TryGetProperty("cursor", out var cursor) || cursor.ValueKind != JsonValueKind.Number ||
            !cursor.TryGetInt32(out var actual) || actual != run.Cursor ||
            !json.RootElement.TryGetProperty("cancelled", out var paused) ||
            paused.ValueKind is not (JsonValueKind.True or JsonValueKind.False)) return null;
        Uncertain = json.RootElement.TryGetProperty("pending_write", out var pending) && pending.ValueKind != JsonValueKind.False;
        Context = json.RootElement.TryGetProperty("context_hash", out var context) ? context.GetString() : null;
        Goal = json.RootElement.GetProperty("plan").TryGetProperty("goal", out var goal) ? goal.GetString() ?? "" : "";
        _snapshot = text;
        return run;
    }

    public void Save(string next, bool pendingWrite = false, bool replacePlan = false)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path).Require());
        using var lease = new FileStream(path + ".lock", FileMode.OpenOrCreate, FileAccess.Write, FileShare.None);
        var disk = File.Exists(path) ? File.ReadAllText(path) : null;
        if (disk != _snapshot || Uncertain || (replacePlan && disk is not null))
            throw new InvalidOperationException(CoreUxText.Get("UxCode_Studio_RunChanged"));
        if (pendingWrite || Context is not null)
        {
            var payload = System.Text.Json.Nodes.JsonNode.Parse(next).Require().AsObject();
            if (pendingWrite) payload["pending_write"] = true;
            if (Context is not null) payload["context_hash"] = Context;
            next = payload.ToJsonString();
        }
        AtomicFile.WriteAllText(path, next);
        _snapshot = next;
        Uncertain = false;
    }
}
