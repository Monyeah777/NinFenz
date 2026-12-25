using System.Text.Json.Nodes;

namespace NFStudio.App.Core;

/// <summary>A-02：UI 不再直接依赖 System.Text.Json；把 CoreResponse.Result 的只读 JSON 文本集中到 Core。</summary>
public static class ResultJsonText
{
    public static string Compact(JsonNode? node) => node?.ToJsonString() ?? "";

    public static string CompactOr(JsonNode? node, string fallback) => node?.ToJsonString() ?? fallback;
}
