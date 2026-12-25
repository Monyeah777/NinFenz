using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Projection;

/// <summary>A-02：核心响应 -> JsonElement 的唯一读边界（只读 JsonElement，不使用旧节点类型）。
/// 文本语义与旧 PageUi.S 一致：null/缺失为空，字符串原文，其它值紧凑 JSON 文本。</summary>
internal static class ProjectionJson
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
        catch (JsonException) { return null; }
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

    public static JsonElement? Property(JsonElement parent, string name)
    {
        if (parent.ValueKind != JsonValueKind.Object) return null;
        return parent.TryGetProperty(name, out var value) ? value : null;
    }

    public static string Text(JsonElement parent, string name) => NodeText(Property(parent, name));

    public static JsonElement? Object(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Object ? value : null;
    }

    /// <summary>旧 foreach over 数组（缺失/非数组为空）+ 跳过非 object 条目。</summary>
    public static List<JsonElement> ObjectItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray())
            if (item.ValueKind == JsonValueKind.Object) items.Add(item.Clone());
        return items;
    }

    /// <summary>旧数组逐项遍历（含 null/非对象杂项，S 文本为空串）。</summary>
    public static List<JsonElement> AnyItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray()) items.Add(item.Clone());
        return items;
    }

    /// <summary>旧 (数组)?.Count ?? 0：原始数组长度（含非对象杂项）。</summary>
    public static int ArrayCount(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array ? value.Value.GetArrayLength() : 0;
    }

    /// <summary>旧 GetValue&lt;bool&gt;() == true：仅 JSON true 为真（字符串 true 不算）。</summary>
    public static bool IsTrue(JsonElement parent, string name) => Property(parent, name) is { } value && value.ValueKind == JsonValueKind.True;

    /// <summary>旧 GetValue&lt;bool&gt;() == false：仅 JSON false 为真（缺失/null 不算）。</summary>
    public static bool IsFalse(JsonElement parent, string name) => Property(parent, name) is { } value && value.ValueKind == JsonValueKind.False;

    /// <summary>复刻旧节点 ToJsonString() 的紧凑 JSON 文本。</summary>
    public static string Compact(JsonElement value) => JsonSerializer.Serialize(value);
}

