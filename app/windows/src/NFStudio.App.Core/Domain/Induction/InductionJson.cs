using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Induction;

/// <summary>A-02：旧 InductionPage 的 S(...) 文本语义的 typed 等价物——缺失/JSON null 为空串，
/// 字符串取原文，其余取紧凑 JSON 文本；只用 JsonElement 读面，不建任何 JSON 节点。</summary>
public static class InductionJson
{
    /// <summary>CoreResponse.Result 必须是 JSON object 才进入 typed 路径（旧页要求结果是对象，否则 null）。</summary>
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

    /// <summary>旧页 Truth：JSON true 或字符串 "true"（大小写不敏感）；其它（含数字）为假。</summary>
    public static bool Truth(JsonElement? node)
    {
        if (node is null) return false;
        var value = node.Value;
        if (value.ValueKind == JsonValueKind.True) return true;
        if (value.ValueKind == JsonValueKind.String) return string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase);
        return false;
    }

    /// <summary>旧 `node is null`：缺失或 JSON null 都算缺失；空串/0/false 不算缺失。</summary>
    public static bool IsNull(JsonElement? node) =>
        node is null || node.Value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined;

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

    /// <summary>复刻旧节点 ToJsonString() 的紧凑 JSON 文本。</summary>
    public static string Compact(JsonElement value) => JsonSerializer.Serialize(value);
}
