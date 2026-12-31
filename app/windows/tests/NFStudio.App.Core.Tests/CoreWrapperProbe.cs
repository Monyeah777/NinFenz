using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>
/// branch-80: deterministic invoker for the thin Studio control-plane wrappers.
/// CoreClient.CreateForTest is the product's documented managed test seam: every request still
/// traverses the real CoreClient.Call JSON envelope and CoreResponse.Parse path; only the native
/// op body is replaced so payload normalization and success/failure propagation can be asserted.
/// </summary>
internal sealed class CoreWrapperProbe : IDisposable
{
    // Deliberately violate the non-null contract to exercise defensive handling at runtime.
    // Keep ordinary null literals for parameters that genuinely support absent values.
    public static string NullText => null!;

    private readonly List<(string Op, JsonObject In)> _calls = new();
    public CoreNative Client { get; }
    public bool Fail { get; set; }
    public JsonObject? Result { get; set; }

    public CoreWrapperProbe() => Client = CoreNative.CreateForTest(Handle);

    private string? Handle(string request)
    {
        var root = JsonNode.Parse(request)!.AsObject();
        var op = root["op"]!.GetValue<string>();
        var input = root["in"]!.AsObject();
        _calls.Add((op, (JsonObject)input.DeepClone()));
        if (Fail)
            return "{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-PROBE-001\",\"message\":\"probe denied\",\"fix\":\"probe fix\",\"exit\":1}}";
        return "{\"ok\":true,\"exit\":0,\"result\":" + (Result is null ? "{\"probe\":true}" : Result.ToJsonString()) + "}";
    }

    public IReadOnlyList<(string Op, JsonObject In)> Calls => _calls;
    public int Count => _calls.Count;
    public (string Op, JsonObject In) Last => _calls[^1];
    public void Clear() => _calls.Clear();
    public void Dispose() => Client.Dispose();
}
