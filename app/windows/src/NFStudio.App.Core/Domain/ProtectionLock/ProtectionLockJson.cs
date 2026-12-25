using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.ProtectionLock;

/// <summary>A-02：核心响应 -> JsonElement 的唯一读边界（只读 JsonElement，不使用旧节点类型）。
/// 文本语义与旧 PageUi.S 一致：null/缺失为空，字符串原文，其它值紧凑 JSON 文本；
/// 布尔判读按旧页严格语义：仅 JSON true 为真。</summary>
internal static class ProtectionLockJson
{
    public static JsonElement? Root(CoreResponse response)
    {
        var result = response.Result;
        if (result is null) return null;
        try
        {
            var element = JsonSerializer.SerializeToElement(result);
            return element.ValueKind == JsonValueKind.Object ? element : null;
        }
        catch (NotSupportedException) { return null; }
        catch (InvalidOperationException) { return null; }
    }

    public static JsonElement? Property(JsonElement parent, string name)
    {
        if (parent.ValueKind != JsonValueKind.Object) return null;
        return parent.TryGetProperty(name, out var value) ? value : null;
    }

    public static string NodeText(JsonElement? node)
    {
        if (node is null) return "";
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        if (value.ValueKind == JsonValueKind.String) return value.GetString() ?? "";
        return JsonSerializer.Serialize(value);
    }

    public static string Text(JsonElement parent, string name) => NodeText(Property(parent, name));

    public static JsonElement? Object(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Object ? value : null;
    }

    public static List<JsonElement> ObjectItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray())
            if (item.ValueKind == JsonValueKind.Object) items.Add(item.Clone());
        return items;
    }

    /// <summary>按旧数组遍历语义取全部条目（含 null/杂项），缺字段时由 Text 退为空串。</summary>
    public static List<JsonElement> ArrayItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray()) items.Add(item.Clone());
        return items;
    }

    /// <summary>旧页对布尔字段的严格判读：只有 JSON true 为真。</summary>
    public static bool IsTrue(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.True;
    }

    /// <summary>旧 S(prop?.ToJsonString())：缺失或 JSON null 为空串，否则取该值紧凑 JSON 文本。</summary>
    public static string CompactJson(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        if (value is null) return "";
        var v = value.Value;
        if (v.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        return JsonSerializer.Serialize(v);
    }
}
