using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.WorkspaceBundle;

/// <summary>A-02：WorkspaceBundleService 的 CoreResponse → JsonElement 的唯一读边界（只读 JsonElement，不引入旧节点类型）。
/// 文本语义与旧 PageUi.S 一致：null/缺失为空，字符串原文，其它值紧凑 JSON 文本；
/// Truth 与旧 PageUi.Truth 一致：JSON true，或大小写不敏感的字符串 true。</summary>
internal static class WorkspaceBundleJson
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

    /// <summary>旧页 foreach (var x in arr) 的逐项读取：保留全部元素（非对象条目读出空字段，不丢位）。</summary>
    public static List<JsonElement> ArrayItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray()) items.Add(item.Clone());
        return items;
    }

    /// <summary>旧页 (x as 数组)?.Count ?? 0：只有数组给元素数（含非对象条目）。</summary>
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
        if (value.ValueKind == JsonValueKind.False) return false;
        if (value.ValueKind == JsonValueKind.String)
            return string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase);
        return false;
    }

    /// <summary>旧页 included_roles?.ToJsonString() ?? ""：JSON null/缺失为空，否则默认紧凑 JSON 文本（字符串带引号）。</summary>
    public static string Compact(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        return JsonSerializer.Serialize(value.Value);
    }

    public static bool Truth(JsonElement parent, string name) => Truth(Property(parent, name));
}
