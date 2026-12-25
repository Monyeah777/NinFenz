using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.EvidenceGap;

/// <summary>A-02：旧 EvidenceGapPage 的 S / as 对象 / AsArray / Count / ToJsonString 语义 typed 等价物，只在 Domain/EvidenceGap 使用。
/// 文本：缺失或 JSON null 为空串，字符串取原值，其余取紧凑 JSON 文本；数组遍历保留全部元素（含非对象项）。
/// 不调用服务、不碰 UI、不重算任何 digest。
/// </summary>
public static class EvidenceGapText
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

    /// <summary>旧 `as 对象`：不是对象则缺失。</summary>
    public static JsonElement? Object(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Object ? value : null;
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

    /// <summary>旧 `(prop as 数组)?.Count ?? 0`：原始数组长度（含非对象项）。</summary>
    public static int ArrayCount(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array ? value.Value.GetArrayLength() : 0;
    }

    /// <summary>旧 ReadReport.Arr：缺失/JSON null 走 fallback（"[]"），其余取紧凑 JSON 文本（字符串带引号）。</summary>
    public static string JsonLiteral(JsonElement parent, string name, string fallback)
    {
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind == JsonValueKind.Null) return fallback;
        return JsonSerializer.Serialize(value.Value);
    }
}
