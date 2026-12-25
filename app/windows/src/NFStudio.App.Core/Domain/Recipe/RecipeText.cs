using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Recipe;

/// <summary>A-02：旧 RecipePage.Str/Raw 的 typed 等价物——缺失/JSON null 为空串，非字符串取紧凑 JSON 文本。</summary>
public static class RecipeText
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

    public static string NodeText(JsonElement? node)
    {
        if (node is null) return "";
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        if (value.ValueKind == JsonValueKind.String) return value.GetString() ?? "";
        return JsonSerializer.Serialize(value);
    }

    public static string Raw(JsonElement? node)
    {
        if (node is null) return "";
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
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

    public static string Read(JsonElement parent, string name) => NodeText(Property(parent, name));

    public static string Read(JsonElement? parent, string name) =>
        parent is null ? "" : Read(parent.Value, name);

    public static string RawValue(JsonElement parent, string name) => Raw(Property(parent, name));

    public static string RawValue(JsonElement? parent, string name) =>
        parent is null ? "" : RawValue(parent.Value, name);

    /// <summary>旧布尔严格判读：只有 JSON true 算真（字符串 true 不算）。</summary>
    public static bool Truth(JsonElement? node) =>
        node is not null && node.Value.ValueKind == JsonValueKind.True;

    public static bool Truth(JsonElement parent, string name) => Truth(Property(parent, name));

    /// <summary>旧 example 判断：missing / JSON null / 空串 都算没有。</summary>
    public static bool HasText(JsonElement parent, string name) =>
        NodeText(Property(parent, name)).Length > 0;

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
}
