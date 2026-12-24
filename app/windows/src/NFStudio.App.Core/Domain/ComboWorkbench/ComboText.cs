using System.Text.Json;

namespace NFStudio.App.Core.Domain.ComboWorkbench;

/// <summary>A-02：旧 PageUi.S / 页面 I() / Truth() 的文本与标量语义，留在边界供 parser 使用（只读 JsonElement）。</summary>
public static class ComboText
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

    /// <summary>等价旧 I(node?)：只有整数 JSON number 取值，其它形状（含字符串数字、小数）为 0。</summary>
    public static int Int(JsonElement? node)
    {
        if (node is null) return 0;
        var value = node.Value;
        if (value.ValueKind != JsonValueKind.Number) return 0;
        return value.TryGetInt32(out var i) ? i : 0;
    }

    /// <summary>等价旧 I(obj[name])。</summary>
    public static int Int(JsonElement obj, string name) =>
        obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(name, out var value) ? Int(value) : 0;

    /// <summary>等价旧 Truth(node?)：真布尔 true 或字符串 "true"（大小写不敏感）为真，其它为假。</summary>
    public static bool Truth(JsonElement? node)
    {
        if (node is null) return false;
        var value = node.Value;
        if (value.ValueKind == JsonValueKind.True) return true;
        if (value.ValueKind == JsonValueKind.String) return string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase);
        return false;
    }

    /// <summary>等价旧 Truth(obj[name])。</summary>
    public static bool Truth(JsonElement obj, string name) =>
        obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(name, out var value) && Truth(value);

    /// <summary>可选父对象版本：父缺失/不是对象时按旧 S(null) 取空串。</summary>
    public static string Str(JsonElement? obj, string name) => obj is { } value ? Str(value, name) : "";

    /// <summary>可选父对象版本：父缺失/不是对象时按旧 I(null) 取 0。</summary>
    public static int Int(JsonElement? obj, string name) => obj is { } value ? Int(value, name) : 0;

    /// <summary>可选父对象版本：父缺失/不是对象时按旧 Truth(null) 取 false。</summary>
    public static bool Truth(JsonElement? obj, string name) => obj is { } value && Truth(value, name);
}

/// <summary>JsonElement 读取助手：只接受对象/数组，其它形状按旧 as JsonObject / is JsonArray 语义视为缺失。</summary>
internal static class ComboRead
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

    public static int ArrayCount(JsonElement parent, string name)
    {
        if (parent.ValueKind != JsonValueKind.Object || !parent.TryGetProperty(name, out var value)) return 0;
        return value.ValueKind == JsonValueKind.Array ? value.GetArrayLength() : 0;
    }

    public static int? ArrayCountOrNull(JsonElement parent, string name)
    {
        if (parent.ValueKind != JsonValueKind.Object || !parent.TryGetProperty(name, out var value)) return null;
        return value.ValueKind == JsonValueKind.Array ? value.GetArrayLength() : null;
    }

    public static List<string> Texts(JsonElement parent, string name)
    {
        var items = new List<string>();
        foreach (var item in Array(parent, name)) items.Add(ComboText.NodeText(item));
        return items;
    }

    public static List<KeyValuePair<string, string>> ObjectPairs(JsonElement parent, string name)
    {
        var items = new List<KeyValuePair<string, string>>();
        if (parent.ValueKind != JsonValueKind.Object || !parent.TryGetProperty(name, out var value)) return items;
        if (value.ValueKind != JsonValueKind.Object) return items;
        foreach (var prop in value.EnumerateObject())
            items.Add(new KeyValuePair<string, string>(prop.Name, ComboText.NodeText(prop.Value)));
        return items;
    }

    /// <summary>等价旧 `node?.ToJsonString() ?? fallback`：属性缺失/JSON null 用 fallback；其它取紧凑 JSON（字符串带引号）。</summary>
    public static string RawJsonOr(JsonElement parent, string name, string fallback)
    {
        if (parent.ValueKind != JsonValueKind.Object || !parent.TryGetProperty(name, out var value)) return fallback;
        if (value.ValueKind == JsonValueKind.Null) return fallback;
        return JsonSerializer.Serialize(value);
    }

    /// <summary>等价旧 S(eo["path"] ?? eo["pack"])：path 存在且非 JSON null 优先，否则 pack。</summary>
    public static string PathOrPack(JsonElement obj)
    {
        if (obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty("path", out var path) && path.ValueKind != JsonValueKind.Null)
            return ComboText.NodeText(path);
        return ComboText.Str(obj, "pack");
    }
}
