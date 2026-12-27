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
            return new CoreResponse(false, 2, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_CoreB_AgentService_001") + ex.Message, CoreUxText.Get("UxCode_CoreB_AgentService_002"), 2));
        }
        if (plan is null)
            return new CoreResponse(false, 2, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_CoreB_AgentService_003"), CoreUxText.Get("UxCode_CoreB_AgentService_004"), 2));
        return _client.Call(CoreOps.op_agent_plan_check, new JsonObject { ["plan"] = plan.DeepClone() });
    }

    public CoreResponse CheckPlanObject(JsonObject plan) =>
        _client.Call(CoreOps.op_agent_plan_check, new JsonObject { ["plan"] = plan.DeepClone() });

    public CoreResponse ExecutePlanObject(JsonObject plan, JsonObject? grant = null, int maxSteps = 10)
    {
        var args = new JsonObject { ["plan"] = plan.DeepClone(), ["max_steps"] = maxSteps };
        if (grant is not null) args["grant"] = grant.DeepClone();
        return _client.Call(CoreOps.op_agent_plan_execute, args);
    }

    public CoreResponse ExecutePlan(string path, int maxSteps = 10)
    {
        var parsed = ReadPlan(path);
        if (parsed is null) return new CoreResponse(false, 2, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_CoreB_AgentService_005"), CoreUxText.Get("UxCode_CoreB_AgentService_002"), 2));
        return _client.Call(CoreOps.op_agent_plan_execute, new JsonObject
        {
            ["plan"] = parsed.DeepClone(),
            ["max_steps"] = maxSteps
        });
    }

    private static JsonObject? ReadPlan(string path)
    {
        try { return JsonNode.Parse(File.ReadAllText(path)) as JsonObject; }
        catch { return null; }
    }
}
