using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.CommandPalette;

/// <summary>A-02：旧 CommandPalettePage LoadMyActions 的紧凑 JSON 文本 / Trim('"') 语义 typed 等价物。
/// 只在 Domain/CommandPalette 使用，不依赖旧 JSON 节点类型。</summary>
public static class CommandPaletteText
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
        catch (JsonException) { return null; }
        catch (NotSupportedException) { return null; }
        catch (InvalidOperationException) { return null; }
    }

    public static JsonElement? Property(JsonElement parent, string name)
    {
        if (parent.ValueKind != JsonValueKind.Object) return null;
        return parent.TryGetProperty(name, out var value) ? value : null;
    }

    /// <summary>旧 (node?.ToJsonString() ?? "").Trim('"'): 缺失/JSON null 为空；否则紧凑 JSON 文本去掉首尾双引号。</summary>
    public static string Trimmed(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        if (value is null) return "";
        var kind = value.Value.ValueKind;
        if (kind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        return JsonSerializer.Serialize(value.Value).Trim('"');
    }

    /// <summary>旧 node?.ToJsonString() ?? fallback：缺失/JSON null 回退；其余取紧凑 JSON 原文（保留字符串引号）。</summary>
    public static string RawOr(JsonElement parent, string name, string fallback)
    {
        var value = Property(parent, name);
        if (value is null) return fallback;
        var kind = value.Value.ValueKind;
        if (kind is JsonValueKind.Null or JsonValueKind.Undefined) return fallback;
        return JsonSerializer.Serialize(value.Value);
    }

    /// <summary>旧 `is 数组` 后逐项遍历：非数组为空；保留全部元素（调用方跳过非对象）。</summary>
    public static List<JsonElement> ArrayItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray()) items.Add(item.Clone());
        return items;
    }
}
