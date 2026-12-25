using System.Text.Json;

namespace NFStudio.App.Core.Domain.Qa;

/// <summary>A-02：旧 PageUi.S / 旧页 Short 的文本语义，留在 Domain/Qa 供 parser 使用。
/// 页面只读 typed 字符串，不再读 JSON 节点。</summary>
public static class QaText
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

    /// <summary>旧页 historical/already 用 GetValue&lt;bool&gt;() == true：只认 JSON bool true，字符串/数字为假。</summary>
    public static bool StrictTrue(JsonElement? node) =>
        node is not null && node.Value.ValueKind == JsonValueKind.True;

    /// <summary>等价旧 StrictTrue(obj[name])。</summary>
    public static bool StrictTrue(JsonElement obj, string name) =>
        obj.ValueKind == JsonValueKind.Object &&
        obj.TryGetProperty(name, out var value) &&
        value.ValueKind == JsonValueKind.True;

    /// <summary>旧 QaPage.Short：超过 16 字符截断并加省略号（按 UTF-16 长度）。</summary>
    public static string Short(string? value)
    {
        var s = value ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }
}

/// <summary>JsonElement 读取助手：只接受对象/数组，其它形状按旧页 as 对象 / is 数组 的语义视为缺失。</summary>
internal static class QaRead
{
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
