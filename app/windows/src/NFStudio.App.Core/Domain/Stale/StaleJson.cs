using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Stale;

/// <summary>A-02：旧 StalePage 的 S(...) / Truth(...) 的 typed 等价物——CoreResponse.Result 先转 JsonElement 再只读。
/// NodeText：缺失/JSON null 为空串，字符串取原文，其余取紧凑 JSON 文本（数字/布尔为原文 true/42）。
/// Truth：复刻旧页本地 Truth——只认严格 JSON bool true（字符串 "true" 不算）。</summary>
public static class StaleJson
{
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

    /// <summary>旧页本地 Truth(n)：值是布尔型且为 true —— 只有严格 JSON true 为真（字符串 true 不算）。</summary>
    public static bool Truth(JsonElement? node)
    {
        if (node is null) return false;
        return node.Value.ValueKind == JsonValueKind.True;
    }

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

