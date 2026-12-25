using System.Text.Json;

namespace NFStudio.App.Core.Domain.AiActions;

/// <summary>A-02：旧 PageUi.S / Truth 的文本语义，留在边界供 parser 与页面共用（不读 JSON 节点类型）。</summary>
public static class AiActionsText
{
    /// <summary>等价旧 S(node?)：null/缺失为空；字符串取原文；其它值取紧凑 JSON 文本。</summary>
    public static string NodeText(JsonElement? node)
    {
        if (node is null) return "";
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Undefined or JsonValueKind.Null) return "";
        if (value.ValueKind == JsonValueKind.String) return value.GetString() ?? "";
        return JsonSerializer.Serialize(value);
    }

    /// <summary>等价旧 S(obj[name])：父不是对象或缺键为空。</summary>
    public static string Str(JsonElement obj, string name) =>
        obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(name, out var value)
            ? NodeText(value)
            : "";

    /// <summary>等价旧 Truth(node?)：仅 JSON true 或字符串 true（大小写不敏感）为真。</summary>
    public static bool Truth(JsonElement? node)
    {
        if (node is null) return false;
        var value = node.Value;
        if (value.ValueKind == JsonValueKind.True) return true;
        if (value.ValueKind == JsonValueKind.String)
            return string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase);
        return false;
    }

    /// <summary>等价旧 Truth(obj[name])：父不是对象或缺键为假。</summary>
    public static bool Bool(JsonElement obj, string name) =>
        obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(name, out var value) && Truth(value);

    /// <summary>旧 obj[name]?.ToJsonString() ?? fallback：缺键或 JSON null 取 fallback，其余取紧凑 JSON。</summary>
    public static string RawOr(JsonElement obj, string name, string fallback)
    {
        if (obj.ValueKind != JsonValueKind.Object || !obj.TryGetProperty(name, out var value)) return fallback;
        if (value.ValueKind == JsonValueKind.Null) return fallback;
        return JsonSerializer.Serialize(value);
    }
}

/// <summary>JsonElement 读取助手：只接受对象/数组，其它形状按旧 as 对象 / is 数组 的语义视为缺失。</summary>
internal static class AiActionsRead
{
    /// <summary>旧 obj[name] is not null：属性存在且不是 JSON null。</summary>
    public static bool Present(JsonElement parent, string name) =>
        parent.ValueKind == JsonValueKind.Object && parent.TryGetProperty(name, out var value) &&
        value.ValueKind != JsonValueKind.Null;

    public static JsonElement? Object(JsonElement parent, string name)
    {
        if (parent.ValueKind != JsonValueKind.Object || !parent.TryGetProperty(name, out var value)) return null;
        return value.ValueKind == JsonValueKind.Object ? value : null;
    }

    public static List<JsonElement> Array(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        if (parent.ValueKind != JsonValueKind.Object || !parent.TryGetProperty(name, out var value)) return items;
        if (value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.EnumerateArray()) items.Add(item);
        return items;
    }

    public static int ArrayCount(JsonElement parent, string name) =>
        parent.ValueKind == JsonValueKind.Object && parent.TryGetProperty(name, out var value) &&
        value.ValueKind == JsonValueKind.Array
            ? value.GetArrayLength()
            : 0;
}
