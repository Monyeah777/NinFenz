using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Iade;

/// <summary>A-02：旧 IadePage 的 `node["x"]` 读字符串 / 读整数 / `as 对象` /
/// `as 数组` + `OfType 对象` / `is 数组` + Count 语义的 typed 等价物。
/// IadePage 不走 PageUi.S：字符串字段保留 null（缺失/JSON null/非字符串），由页面沿用旧 `?? fallback`；
/// 整数字段保留 null（缺失/null/非整数），由页面沿用旧 `?? fallback`。数组读取保留原始长度；对象项遍历跳过非对象。</summary>
public static class IadeText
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

    /// <summary>旧 `node[name]` 读字符串：字符串取原文；缺失/JSON null/非字符串返回 null。</summary>
    public static string? StringOrNull(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.String ? value.Value.GetString() : null;
    }

    /// <summary>旧 `node[name]` 读整数：整数取数值；缺失/JSON null/非整数返回 null。</summary>
    public static int? IntOrNull(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Number) return null;
        return value.Value.TryGetInt32(out var number) ? number : null;
    }

    /// <summary>旧 `as 对象`：不是对象则缺失。</summary>
    public static JsonElement? Object(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Object ? value : null;
    }

    /// <summary>旧 `is 数组` 后 `foreach (... OfType&lt;对象&gt;())`：仅保留对象项（缺失/非数组/非对象项跳过）。</summary>
    public static List<JsonElement> ObjectItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray())
            if (item.ValueKind == JsonValueKind.Object) items.Add(item.Clone());
        return items;
    }

    /// <summary>旧 `(prop as 数组)?.Count ?? 0` / `is 数组` + Count：原始数组长度（含非对象项）。</summary>
    public static int ArrayCount(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array ? value.Value.GetArrayLength() : 0;
    }
}
