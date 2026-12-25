using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.OfflineTaskPackage;

/// <summary>A-02：旧 OfflineTaskPackagePage 的 S / Truth / as 对象 / is 数组 / Count / ToJsonString 语义的 typed 等价物。
/// 文本：缺失或 JSON null 为空串，字符串取原值，其余取紧凑 JSON 文本。
/// Truth：JSON bool true 或字符串 "true"（大小写不敏感）为真。
/// 数组遍历保留全部元素（非对象项读成空字段视图）；count 取原始数组长度。</summary>
public static class OfflineTaskPackageText
{
    /// <summary>CoreResponse.Result 是对象时返回 JsonElement，其余（null/非对象/不可序列化）返回 null。</summary>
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

    /// <summary>等价旧 PageUi.S：null/缺失为空；字符串取原文；其它值取紧凑 JSON 文本。</summary>
    public static string Text(JsonElement? node)
    {
        if (node is null) return "";
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        if (value.ValueKind == JsonValueKind.String) return value.GetString() ?? "";
        return JsonSerializer.Serialize(value);
    }

    /// <summary>等价旧 PageUi.S 取对象字段：父不是对象或缺键为空。</summary>
    public static string Text(JsonElement parent, string name) => Text(Property(parent, name));

    /// <summary>等价旧 PageUi.Truth：JSON bool true 或字符串 "true"（大小写不敏感）为真，其余为假。</summary>
    public static bool Truth(JsonElement? node)
    {
        if (node is null) return false;
        var value = node.Value;
        if (value.ValueKind == JsonValueKind.True) return true;
        if (value.ValueKind != JsonValueKind.String) return false;
        return string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase);
    }

    /// <summary>等价旧 PageUi.Truth 取对象字段。</summary>
    public static bool Truth(JsonElement parent, string name) => Truth(Property(parent, name));

    /// <summary>旧 `as 对象`：不是对象则缺失。</summary>
    public static JsonElement? Object(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Object ? value : null;
    }

    /// <summary>旧 `node?.ToJsonString() ?? fallback`：缺键/JSON null 取 fallback，其余取紧凑 JSON 文本。</summary>
    public static string CompactOr(JsonElement parent, string name, string fallback)
    {
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return fallback;
        return JsonSerializer.Serialize(value.Value);
    }

    /// <summary>旧 `as 数组` 后逐项遍历：非数组为空；保留全部元素（含非对象/null），由 parser 读成空字段视图。</summary>
    public static List<JsonElement> ArrayItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray()) items.Add(item.Clone());
        return items;
    }

    /// <summary>旧 `is 数组` 后逐项 `if (x is 对象)`：仅保留对象项（缺失/非数组/非对象项跳过）。</summary>
    public static List<JsonElement> ObjectItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray())
            if (item.ValueKind == JsonValueKind.Object) items.Add(item.Clone());
        return items;
    }

    /// <summary>旧 `(prop as 数组)?.Count ?? 0`：原始数组长度（含非对象项）。</summary>
    public static int ArrayCount(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array ? value.Value.GetArrayLength() : 0;
    }
}
