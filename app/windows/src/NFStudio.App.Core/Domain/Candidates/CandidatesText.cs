using System.Text.Json;

namespace NFStudio.App.Core.Domain.Candidates;

/// <summary>A-02：旧 PageUi.S/Truth 的 typed 等价物（展示字段为字符串；缺失/null 为空串，
/// 数字/布尔取 JSON 文本，对象/数组取紧凑 JSON；Truth 兼容 JSON 字符串 true/false）。</summary>
public static class CandidateText
{
    public static string NodeText(JsonElement? element)
    {
        if (element is null) return "";
        var el = element.Value;
        return el.ValueKind switch
        {
            JsonValueKind.String => el.GetString() ?? "",
            JsonValueKind.Number => el.GetRawText(),
            JsonValueKind.True => "true",
            JsonValueKind.False => "false",
            JsonValueKind.Null or JsonValueKind.Undefined => "",
            _ => JsonSerializer.Serialize(el),
        };
    }

    public static string Read(JsonElement obj, string name) =>
        obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(name, out var value)
            ? NodeText(value)
            : "";

    public static bool Truth(JsonElement? element)
    {
        if (element is null) return false;
        var el = element.Value;
        if (el.ValueKind == JsonValueKind.True) return true;
        if (el.ValueKind == JsonValueKind.False) return false;
        if (el.ValueKind == JsonValueKind.String)
            return string.Equals(el.GetString(), "true", StringComparison.OrdinalIgnoreCase);
        return false;
    }

    public static bool Truth(JsonElement obj, string name) =>
        obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(name, out var value)
            ? Truth(value)
            : false;

    public static string RawOrFallback(JsonElement? element, string fallback)
    {
        if (element is null) return fallback;
        var kind = element.Value.ValueKind;
        if (kind is JsonValueKind.Null or JsonValueKind.Undefined) return fallback;
        return JsonSerializer.Serialize(element.Value);
    }

    public static string RawValue(JsonElement obj, string name, string fallback) =>
        obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(name, out var value)
            ? RawOrFallback(value, fallback)
            : fallback;
}
