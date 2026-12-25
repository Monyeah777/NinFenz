using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Workbench;

/// <summary>A-02：Workbench 核心响应 → JsonElement 的唯一读边界。
/// 只读 JsonElement（不使用旧 JSON 节点类型）；字段缺失/null/形状不符时回退到旧页的默认值。</summary>
internal static class WorkbenchJson
{
    public static JsonElement? Root(CoreResponse response)
    {
        if (response.Result is null) return null;
        try
        {
            var element = JsonSerializer.SerializeToElement(response.Result);
            return element.ValueKind == JsonValueKind.Object ? element : null;
        }
        catch (JsonException) { return null; }
        catch (NotSupportedException) { return null; }
        catch (InvalidOperationException) { return null; }
    }

    public static JsonElement? Property(JsonElement parent, string name)
    {
        if (parent.ValueKind != JsonValueKind.Object) return null;
        return parent.TryGetProperty(name, out var value) ? value : null;
    }

    public static JsonElement? Object(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Object ? value : null;
    }

    public static string? StringOrNull(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.String ? value.Value.GetString() : null;
    }

    public static string StringOrEmpty(JsonElement parent, string name) => StringOrNull(parent, name) ?? "";

    public static int? IntOrNull(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return IntValue(value);
    }

    public static int? IntValue(JsonElement? value)
    {
        if (value is null || value.Value.ValueKind != JsonValueKind.Number) return null;
        return value.Value.TryGetInt32(out var number) ? number : null;
    }

    public static bool? BoolValue(JsonElement? value)
    {
        if (value is null) return null;
        if (value.Value.ValueKind == JsonValueKind.True) return true;
        if (value.Value.ValueKind == JsonValueKind.False) return false;
        return null;
    }

    public static bool HasArray(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array;
    }

    public static int? ArrayCountOrNull(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array ? value.Value.GetArrayLength() : null;
    }

    public static int ArrayCountOrZero(JsonElement parent, string name) => ArrayCountOrNull(parent, name) ?? 0;

    /// <summary>旧 foreach over 数组（缺失/非数组为空）+ 跳过非 object 条目。</summary>
    public static List<JsonElement> ObjectItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray())
            if (item.ValueKind == JsonValueKind.Object) items.Add(item);
        return items;
    }

    /// <summary>旧数组逐项遍历（含 null/非对象杂项）。</summary>
    public static List<JsonElement> AnyItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray()) items.Add(item);
        return items;
    }
}
