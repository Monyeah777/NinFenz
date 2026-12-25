using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Context;

/// <summary>A-02：旧 ContextPage 的 S / Truth / as 对象 / is 数组 / Count 语义 typed 等价物，只在 Domain/Context 使用。
/// 文本：缺失或 JSON null 为空串，字符串取原值，其余取紧凑 JSON 文本；Truth 兼容 bool true 与字符串 true（大小写不敏感）。</summary>
public static class ContextText
{
    /// <summary>CoreResponse.Result 是对象时返回 JsonElement，其余（null/非对象/不可序列化）返回 null。旧页 `Result is not 对象` 即失败。</summary>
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

    /// <summary>旧数组遍历 + `if (node is not 对象) continue`：非数组为空，跳过非对象项；返回克隆以便文档释放后仍可读。</summary>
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
