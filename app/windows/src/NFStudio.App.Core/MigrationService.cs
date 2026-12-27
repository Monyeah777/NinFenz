using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

public sealed class MigrationService
{
    private readonly CoreNative _client;

    public MigrationService(CoreNative client) => _client = client;

    public CoreResponse Plan(string from, string to) =>
        _client.Call(CoreOps.op_migrate_plan, new JsonObject { ["from_schema"] = from, ["to_schema"] = to });

    public CoreResponse Apply(string planJson, string docPath, bool confirm)
    {
        JsonNode? plan;
        JsonNode? doc;
        try
        {
            plan = JsonNode.Parse(planJson);
            doc = JsonNode.Parse(File.ReadAllText(docPath));
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 2, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_CoreB_Migration_001") + ex.Message, CoreUxText.Get("UxCode_CoreB_Migration_002"), 2));
        }
        return _client.Call(CoreOps.op_migrate_apply, new JsonObject
        {
            ["plan"] = plan?.DeepClone(),
            ["doc"] = doc?.DeepClone(),
            ["confirm"] = confirm
        });
    }
}
