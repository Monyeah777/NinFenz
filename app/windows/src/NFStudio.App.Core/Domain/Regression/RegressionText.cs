using System.Globalization;
using System.Text.Json;

namespace NFStudio.App.Core.Domain.Regression;

/// <summary>A-02：RegressionPage 的 typed 文本助手；语义对齐旧 PageUi.S()/Truth()。</summary>
public static class RegressionText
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

    /// <summary>旧 `node is not null`：缺省或 JSON null 都视为未提供（旧 JSON 对象索引对 JSON null 返回 null）。</summary>
    public static bool Present(JsonElement? element) =>
        element is not null && element.Value.ValueKind is not (JsonValueKind.Null or JsonValueKind.Undefined);
}
