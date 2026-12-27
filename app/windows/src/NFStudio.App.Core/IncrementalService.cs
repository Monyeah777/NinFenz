using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>只读 build-incremental：比较 old/new graph 的 outputs，不写产物。</summary>
public sealed class IncrementalService
{
    private readonly CoreNative _client;

    public IncrementalService(CoreNative client) => _client = client;

    public CoreResponse Compare(string oldGraphPath, string newGraphPath, string? outDir = null)
    {
        JsonNode? oldGraph;
        JsonNode? newGraph;
        try
        {
            oldGraph = JsonNode.Parse(File.ReadAllText(oldGraphPath));
            newGraph = JsonNode.Parse(File.ReadAllText(newGraphPath));
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 2, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_CoreB_Incremental_001") + ex.Message, CoreUxText.Get("UxCode_CoreB_Incremental_002"), 2));
        }
        var payload = new JsonObject
        {
            ["old_graph"] = oldGraph?.DeepClone(),
            ["new_graph"] = newGraph?.DeepClone()
        };
        if (!string.IsNullOrWhiteSpace(outDir)) payload["out_dir"] = outDir;
        return _client.Call(CoreOps.op_build_incremental, payload);
    }
}
