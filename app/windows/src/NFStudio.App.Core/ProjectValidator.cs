using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>只读 project-validate；不写回。</summary>
public sealed class ProjectValidator
{
    private readonly CoreNative _client;

    public ProjectValidator(CoreNative client) => _client = client;

    public CoreResponse Validate(string projectPath)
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
        return _client.Call(CoreOps.op_project_validate, new JsonObject { ["project"] = project.DeepClone() });
    }
}
