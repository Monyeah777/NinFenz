using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Number;

/// <summary>A-02：核心响应 → typed view 的唯一边界；形状不符返回 null，由页面沿用旧的通用 Err 文案。</summary>
public static class NumberViewParser
{
    private static readonly JsonSerializerOptions Options = new()
    {
        PropertyNameCaseInsensitive = false,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
        NumberHandling = JsonNumberHandling.AllowReadingFromString,
    };

    /// <summary>number-list：旧页面只在 nodes 是数组时展示列表；缺失/null → null（回退 Err）。</summary>
    public static NumberListView? List(CoreResponse response)
    {
        var raw = Read<NumberListView>(response);
        return raw?.Nodes is null ? null : new NumberListView { Nodes = raw.Nodes, Count = raw.Nodes.Count };
    }

    /// <summary>number-show：保留完整节点（内部字段）供只读重算使用。</summary>
    public static NumberShowView? Show(CoreResponse response)
    {
        var raw = Read<NumberShowView>(response);
        AttachNode(raw?.Node, response);
        return raw;
    }

    /// <summary>number-eval：保留求值出的完整节点（内部字段）。</summary>
    public static NumberEvalView? Eval(CoreResponse response)
    {
        var raw = Read<NumberEvalView>(response);
        AttachNode(raw?.Node, response);
        return raw;
    }

    private static void AttachNode(NumberNodeView? node, CoreResponse response)
    {
        if (node is not null && response.Result is JsonObject root && root["node"] is JsonObject document)
            node.Document = (JsonObject)document.DeepClone();
    }

    public static T? Read<T>(CoreResponse response) where T : class
    {
        var text = response.Result?.ToJsonString();
        if (string.IsNullOrEmpty(text)) return null;
        try { return JsonSerializer.Deserialize<T>(text, Options); }
        catch (JsonException) { return null; }
        catch (NotSupportedException) { return null; }
    }
}
