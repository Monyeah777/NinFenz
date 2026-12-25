using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.ReferenceImpact;

/// <summary>A-02：旧 ReferenceImpactPage 的 S(...) 文本语义的 typed 等价物——缺失/JSON null 为空串，字符串取原文，其余取紧凑 JSON 文本。</summary>
public static class ReferenceImpactJson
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

    /// <summary>旧 PageUi.Truth 语义：JSON true 为真；字符串 "true"（大小写不敏感）也为真；其余为假。</summary>
    public static bool Truth(JsonElement? node)
    {
        if (node is null) return false;
        var value = node.Value;
        if (value.ValueKind == JsonValueKind.True) return true;
        if (value.ValueKind == JsonValueKind.String)
            return string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase);
        return false;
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

    /// <summary>旧 S(n) 遍历数组每一项：非数组为空；字符串取原文，其它取紧凑 JSON。</summary>
    public static List<string> TextItems(JsonElement? parent, string name)
    {
        var items = new List<string>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray()) items.Add(NodeText(item));
        return items;
    }

    /// <summary>旧 foreach (var kv in obj) 的保序键值文本（值按 S 语义）。</summary>
    public static List<KeyValuePair<string, string>> TextEntries(JsonElement? parent, string name)
    {
        var entries = new List<KeyValuePair<string, string>>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Object) return entries;
        foreach (var property in value.Value.EnumerateObject())
            entries.Add(new KeyValuePair<string, string>(property.Name, NodeText(property.Value)));
        return entries;
    }

    /// <summary>旧数组 Count ?? 0：原始数组长度（含非 object 杂项）。</summary>
    public static int ArrayCount(JsonElement? parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array ? value.Value.GetArrayLength() : 0;
    }
}
