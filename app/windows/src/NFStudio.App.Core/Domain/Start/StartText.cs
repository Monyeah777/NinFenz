using System.Globalization;
using System.Text.Json;

namespace NFStudio.App.Core.Domain.Start;

/// <summary>A-02：StartPage 的 typed 文本助手；语义对齐旧页 S()/B()/Short()。
/// 注意旧页 B() 只认 JSON 布尔 true（不接受字符串 true），所以这里用 StrictTrue 而不是 PageUi.Truth。</summary>
public static class StartText
{
    /// <summary>旧 PageUi.S(旧 JSON 节点) 对字符串字段：缺省/null 为空串，其余原文。</summary>
    public static string Text(string? value) => value ?? "";

    /// <summary>旧 PageUi.S(旧 JSON 节点) 对整数字段：InvariantCulture 数字文本，缺省为空串。</summary>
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

    /// <summary>与旧 StartPage.B(旧 JSON 节点) 等价：只有 JSON 布尔 true 为真；字符串 \"true\"、数字、缺省都 false。</summary>
    public static bool StrictTrue(JsonElement? element) =>
        element is not null && element.Value.ValueKind == JsonValueKind.True;

    /// <summary>旧 StartPage.Short：超过 16 字符截断并加省略号（按 UTF-16 长度）。</summary>
    public static string Short(string? value)
    {
        var s = value ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }
}
