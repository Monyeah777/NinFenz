using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Mapping;

/// <summary>A-02：MappingPage 的文本/布尔/数组读面助手（仅 JsonElement/JsonSerializer）。
/// 文本语义复刻旧页 S(...)：缺失/JSON null 为空串，字符串取原文，其余取紧凑 JSON 文本；
/// 布尔语义复刻旧页局部 Truth(...)：只有 JSON true 为真（字符串 "true" 不算真）。</summary>
public static class MappingJson
{
    private static readonly JsonSerializerOptions Indented = new() { WriteIndented = true };

    /// <summary>CoreResponse.Result 必为 JSON object 才进入 typed 路径（旧页结果不是 object → Err）。</summary>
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

    public static string NodeText(JsonElement? node)
    {
        if (node is null) return "";
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        if (value.ValueKind == JsonValueKind.String) return value.GetString() ?? "";
        return JsonSerializer.Serialize(value);
    }

    public static JsonElement? Property(JsonElement? parent, string name)
    {
        if (parent is null) return null;
        var value = parent.Value;
        if (value.ValueKind != JsonValueKind.Object) return null;
        return value.TryGetProperty(name, out var child) ? child : null;
    }

    public static JsonElement? Object(JsonElement? parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Object ? value : null;
    }

    public static string Read(JsonElement? parent, string name) => NodeText(Property(parent, name));

    /// <summary>旧 parent[name]?.ToJsonString() ?? fallback：缺失/JSON null → fallback；其它 → 紧凑 JSON 文本。</summary>
    public static string Compact(JsonElement? parent, string name, string fallback)
    {
        var value = Property(parent, name);
        if (value is null) return fallback;
        if (value.Value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return fallback;
        return JsonSerializer.Serialize(value.Value);
    }

    /// <summary>旧 node.ToJsonString()：原样紧凑 JSON 文本（不剥字符串引号）。</summary>
    public static string Serialized(JsonElement? node) =>
        node is null ? "" : JsonSerializer.Serialize(node.Value);

    /// <summary>旧 ToJsonString(new JsonSerializerOptions { WriteIndented = true })。</summary>
    public static string Pretty(JsonElement? node) =>
        node is null ? "" : JsonSerializer.Serialize(node.Value, Indented);

    /// <summary>旧局部 Truth：只有 JSON true 为真；字符串 "true"/数字 1 都为假（不同于 PageUi.Truth）。</summary>
    public static bool Truth(JsonElement? node) =>
        node is not null && node.Value.ValueKind == JsonValueKind.True;

    public static bool Truth(JsonElement? parent, string name) => Truth(Property(parent, name));

    /// <summary>旧 foreach over 数组（缺失/非数组为空）+ 跳过非 object 条目。</summary>
    public static List<JsonElement> ObjectItems(JsonElement? parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray())
            if (item.ValueKind == JsonValueKind.Object) items.Add(item.Clone());
        return items;
    }

    /// <summary>旧数组 Count（原始长度，含非 object 杂项）；缺失/非数组为 0。</summary>
    public static int ArrayCount(JsonElement? parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array ? value.Value.GetArrayLength() : 0;
    }

    /// <summary>属性存在且是 JSON array（旧页的数组类型判读）。</summary>
    public static bool IsArray(JsonElement? parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array;
    }
}
