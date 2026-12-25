using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.DeliveryForm;

/// <summary>A-02：DeliveryFormService 的 CoreResponse -> JsonElement 的唯一读边界（只读 JsonElement，不使用旧节点类型）。
/// 文本语义与旧 PageUi.S 一致：null/缺失为空，字符串原文，其它值紧凑 JSON 文本；布尔为严格 JSON true。</summary>
internal static class DeliveryFormJson
{
    private static readonly JsonSerializerOptions Indented = new() { WriteIndented = true };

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

    /// <summary>旧页只收对象条目的过滤语义（非对象/缺失/非数组都跳过）。</summary>
    public static List<JsonElement> ObjectItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray())
            if (item.ValueKind == JsonValueKind.Object) items.Add(item.Clone());
        return items;
    }

    /// <summary>旧页 (x as 数组)?.Count ?? 0 / arr.Count：仅数组给元素数（含非对象条目）。</summary>
    public static int ArrayCount(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array ? value.Value.GetArrayLength() : 0;
    }

    /// <summary>旧页严格布尔：仅 JSON true 为 true（字符串 "true"、数字 1 都不算）。</summary>
    public static bool IsTrue(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.True;
    }

    /// <summary>旧页 S(array.ToString())：仅数组时取缩进 JSON 文本（与旧节点类型的 ToString() 逐字一致），否则空串。</summary>
    public static string PrettyArray(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return "";
        return JsonSerializer.Serialize(value.Value, Indented);
    }
}
