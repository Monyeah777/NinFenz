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
        return _client.Call(CoreOps.op_ccos_import_result, new JsonObject
        {
            ["task"] = task.DeepClone(),
            ["result"] = result.DeepClone()
        });
    }

    public CoreResponse ReviewResult(string taskPath, string resultPath, bool approve, string reviewer, string note)
    {
        if (string.IsNullOrWhiteSpace(reviewer) || string.IsNullOrWhiteSpace(note))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", "reviewer/note 不能为空", "补充字段", 2));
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
        result["human_review"] = new JsonObject
        {
            ["required"] = true,
            ["state"] = approve ? "approved" : "rejected",
            ["reviewer"] = reviewer,
            ["note"] = note
        };
        var validated = _client.Call(CoreOps.op_ccos_import_result, new JsonObject
        {
            ["task"] = task.DeepClone(),
            ["result"] = result.DeepClone()
        });
        if (!validated.Ok) return validated;
        var temp = resultPath + ".tmp-" + Guid.NewGuid().ToString("N");
        AtomicFile.WriteAllText(temp, result.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
        File.Move(temp, resultPath, true);
        return validated;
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
        var response = _client.Call(CoreOps.op_ccos_build_task, new JsonObject
        {
            ["project"] = project.DeepClone(),
            ["task_id"] = taskId,
            ["created_at"] = createdAt,
            ["budget"] = new JsonObject { ["max_tokens"] = 4000, ["max_chars"] = 8000, ["max_seconds"] = maxSeconds }
        });
        if (!response.Ok) return response;
        var dir = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(projectPath)).Require(), "ccos", "tasks");
        Directory.CreateDirectory(dir);
        var task = response.Result!;
        AtomicFile.WriteAllText(Path.Combine(dir, taskId + ".json"), task.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
        return response;
    }
}
