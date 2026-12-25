using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.MyActions;

/// <summary>A-02：旧 MyActionsPage 的 S / ToJsonString 语义 typed 等价物。
/// 文本：缺失或 JSON null 为空串，字符串取原值，其余取紧凑 JSON 文本；原始文本：缺失或 null 用调用方给定回退。</summary>
public static class MyActionsText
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

    public static string Text(JsonElement? node)
    {
        if (node is null) return "";
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        if (value.ValueKind == JsonValueKind.String) return value.GetString() ?? "";
        return JsonSerializer.Serialize(value);
    }

    public static string Text(JsonElement parent, string name) => Text(Property(parent, name));

    public static string Raw(JsonElement? node)
    {
        if (node is null) return "";
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        return JsonSerializer.Serialize(value);
    }

    public static string RawValue(JsonElement parent, string name) => Raw(Property(parent, name));

    /// <summary>旧 `prop?.ToJsonString() ?? fallback`：属性缺失或 JSON null 用 fallback，否则取紧凑 JSON。</summary>
    public static string RawOr(JsonElement? parent, string name, string fallback)
    {
        var node = Property(parent, name);
        if (node is null) return fallback;
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return fallback;
        return JsonSerializer.Serialize(value);
    }

    /// <summary>旧回填 SpecBox 的字段：缺失 / null 都写成 JSON null（"null"）。</summary>
    public static string RawOrNull(JsonElement parent, string name) => RawOr(parent, name, "null");

    public static JsonElement? Property(JsonElement parent, string name)
    {
        if (parent.ValueKind != JsonValueKind.Object) return null;
        return parent.TryGetProperty(name, out var value) ? value : null;
    }

    public static JsonElement? Property(JsonElement? parent, string name) =>
        parent is null ? null : Property(parent.Value, name);

    public static JsonElement? Object(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Object ? value : null;
    }

    public static JsonElement? Object(JsonElement? parent, string name) =>
        parent is null ? null : Object(parent.Value, name);

    /// <summary>旧数组遍历 + `if (it is object)` 的语义：非数组返回空，跳过杂项。</summary>
    public static List<JsonElement> ObjectItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray())
            if (item.ValueKind == JsonValueKind.Object) items.Add(item.Clone());
        return items;
    }

    public static List<JsonElement> ObjectItems(JsonElement? parent, string name) =>
        parent is null ? new List<JsonElement>() : ObjectItems(parent.Value, name);

    /// <summary>旧数组判空：只有非空 JSON 数组算有，含杂项的非空数组也算有。</summary>
    public static bool HasNonEmptyArray(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array && value.Value.GetArrayLength() > 0;
    }
}