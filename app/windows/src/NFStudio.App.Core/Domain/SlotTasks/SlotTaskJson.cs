using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.SlotTasks;

/// <summary>A-02：核心响应 -> JsonElement 的读边界；文本语义与旧 PageUi.S 一致（null/缺失为空，非字符串为紧凑 JSON 文本）。</summary>
internal static class SlotTaskJson
{
    public static JsonElement? Root(CoreResponse response)
    {
        var result = response.Result;
        if (result is null) return null;
        var element = JsonSerializer.SerializeToElement(result);
        return element.ValueKind == JsonValueKind.Object ? element : null;
    }

    public static string NodeText(JsonElement? node)
    {
        if (node is null) return "";
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        if (value.ValueKind == JsonValueKind.String) return value.GetString() ?? "";
        return JsonSerializer.Serialize(value);
    }

    public static string Raw(JsonElement? node, string fallback)
    {
        if (node is null) return fallback;
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return fallback;
        return JsonSerializer.Serialize(value);
    }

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

    public static string Text(JsonElement parent, string name) => NodeText(Property(parent, name));

    public static string Text(JsonElement? parent, string name) =>
        parent is null ? "" : Text(parent.Value, name);

    public static string TextOr(JsonElement parent, string name, string fallback) => Raw(Property(parent, name), fallback);

    public static List<JsonElement> ObjectItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray())
            if (item.ValueKind == JsonValueKind.Object) items.Add(item.Clone());
        return items;
    }

    public static int ArrayCount(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array ? value.Value.GetArrayLength() : 0;
    }

    public static bool Truth(JsonElement? node)
    {
        if (node is null) return false;
        var value = node.Value;
        if (value.ValueKind == JsonValueKind.True) return true;
        if (value.ValueKind == JsonValueKind.String) return string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase);
        return false;
    }

    public static bool Truth(JsonElement parent, string name) => Truth(Property(parent, name));

    public static bool HasValue(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind != JsonValueKind.Null;
    }
}
