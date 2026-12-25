using System.Globalization;
using System.Text.Json;

namespace NFStudio.App.Core.Domain.Consistency;

/// <summary>A-02：ConsistencyPage 的 typed 文本助手；语义对齐旧 PageUi.S()/Truth()/页面 Short()。</summary>
public static class ConsistencyText
{
    public static string Long(long? value) => value.HasValue ? value.Value.ToString(CultureInfo.InvariantCulture) : "";

    /// <summary>与旧 PageUi.S(旧 JSON 节点) 等价：字符串取原文，其他标量/对象/数组取默认序列化的 JSON 文本，null 为空。</summary>
    public static string NodeText(JsonElement? element)
    {
        if (element is null) return "";
        var value = element.Value;
        return value.ValueKind switch
        {
            JsonValueKind.String => value.GetString() ?? "",
            JsonValueKind.Null or JsonValueKind.Undefined => "",
            _ => JsonSerializer.Serialize(value),
        };
    }

    /// <summary>与旧 PageUi.Truth(旧 JSON 节点) 等价：JSON 布尔，或字符串 true（大小写不敏感）；其余 false。</summary>
    public static bool Truth(JsonElement? element)
    {
        if (element is null) return false;
        var value = element.Value;
        return value.ValueKind switch
        {
            JsonValueKind.True => true,
            JsonValueKind.String => string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase),
            _ => false,
        };
    }

    /// <summary>旧页面 Short(string?)：超过 16 字符截断并加省略号。</summary>
    public static string Short(string? value)
    {
        var s = value ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    /// <summary>旧 RenderReport 对 source_graph.current_digest 的 12 字符截断。</summary>
    public static string Short12(string? value)
    {
        var s = value ?? "";
        return s.Length > 12 ? s.Substring(0, 12) : s;
    }

    /// <summary>旧页面 StateTag(string)：只认 consistent/mismatch/missing，其余 [UNKNOWN]。</summary>
    public static string StateTag(string? state) =>
        state == "consistent" ? "[CONSISTENT]" : (state == "mismatch" ? "[MISMATCH]" : (state == "missing" ? "[MISSING]" : "[UNKNOWN]"));

    /// <summary>旧 OnRepair: payload is JsonObject ? S(payload["answer"]) : ""。</summary>
    public static string PayloadAnswer(JsonElement? payload)
    {
        if (payload is null) return "";
        var value = payload.Value;
        if (value.ValueKind != JsonValueKind.Object) return "";
        return value.TryGetProperty("answer", out var answer) ? NodeText(answer) : "";
    }
}
