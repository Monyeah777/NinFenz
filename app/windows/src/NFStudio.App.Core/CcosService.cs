using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>CCOS 任务生成：core ccos-build-task；不执行 agent。</summary>
public sealed class CcosService
{
    private readonly CoreNative _client;

    public CcosService(CoreNative client) => _client = client;

    public CoreResponse ImportResult(string taskPath, string resultPath)
    {
        JsonObject? task;
        JsonObject? result;
        try
        {
            task = JsonNode.Parse(File.ReadAllText(taskPath)) as JsonObject;
            result = JsonNode.Parse(File.ReadAllText(resultPath)) as JsonObject;
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 2, null, new CoreError("NF-E-002", "任务/结果解析失败：" + ex.Message, "检查 JSON", 2));
        }
        if (task is null || result is null)
            return new CoreResponse(false, 2, null, new CoreError("NF-E-002", "任务/结果不是 JSON object", "检查 JSON", 2));
        return _client.Call("ccos-import-result", new JsonObject
        {
            ["task"] = task.DeepClone(),
            ["result"] = result.DeepClone()
        });
    }

    public CoreResponse BuildTask(string projectPath, string taskId, string createdAt, int maxSeconds)
    {
        JsonObject? project;
        try
        {
            project = JsonNode.Parse(File.ReadAllText(projectPath)) as JsonObject;
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 2, null, new CoreError("NF-E-002", "项目解析失败：" + ex.Message, "检查 JSON", 2));
        }
        if (project is null)
            return new CoreResponse(false, 2, null, new CoreError("NF-E-002", "项目不是 JSON object", "检查项目", 2));
        var response = _client.Call("ccos-build-task", new JsonObject
        {
            ["project"] = project.DeepClone(),
            ["task_id"] = taskId,
            ["created_at"] = createdAt,
            ["budget"] = new JsonObject { ["max_tokens"] = 4000, ["max_chars"] = 8000, ["max_seconds"] = maxSeconds }
        });
        if (!response.Ok) return response;
        var dir = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(projectPath))!, "ccos", "tasks");
        Directory.CreateDirectory(dir);
        var task = response.Result!;
        File.WriteAllText(Path.Combine(dir, taskId + ".json"), task.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
        return response;
    }
}
