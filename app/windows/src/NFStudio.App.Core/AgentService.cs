using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>只读 agent-plan-check；不执行 agent。</summary>
public sealed class AgentService
{
    private readonly CoreNative _client;

    public AgentService(CoreNative client) => _client = client;

    public CoreResponse CheckPlan(string path)
    {
        JsonObject? plan;
        try
        {
            plan = JsonNode.Parse(File.ReadAllText(path)) as JsonObject;
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 2, null, new CoreError("NF-E-002", "计划解析失败：" + ex.Message, "检查 JSON", 2));
        }
        if (plan is null)
            return new CoreResponse(false, 2, null, new CoreError("NF-E-002", "计划不是 JSON object", "检查计划", 2));
        return _client.Call("agent-plan-check", new JsonObject { ["plan"] = plan.DeepClone() });
    }
}
