using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.DomainPackWizard;

/// <summary>A-02：旧 PageUi.S()/Truth() 的 typed 等价物。缺失/JSON null 为空串；字符串取原文；
/// 其他标量/对象/数组取默认序列化的紧凑 JSON 文本（布尔为小写 true/false，与旧 ToJsonString 一致）。</summary>
public static class DomainPackText
{
    /// <summary>把 CoreResponse.Result 转成 JsonElement 边界对象；只有顶层是 JSON object 才返回（旧页面只认顶层对象）。</summary>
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

    public static string NodeText(JsonElement? node)
    {
        if (node is null) return "";
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        if (value.ValueKind == JsonValueKind.String) return value.GetString() ?? "";
        return JsonSerializer.Serialize(value);
    }

    public static string NodeText(JsonElement node) => NodeText((JsonElement?)node);

    public static JsonElement? Property(JsonElement parent, string name)
    {
        if (parent.ValueKind != JsonValueKind.Object) return null;
        return parent.TryGetProperty(name, out var value) ? value : null;
    }

    public static JsonElement? Property(JsonElement? parent, string name) =>
        parent is null ? null : Property(parent.Value, name);

    public static JsonElement? Object(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Object ? value : null;
    }

    public static JsonElement? Object(JsonElement? parent, string name) =>
        parent is null ? null : Object(parent.Value, name);

    public static string Read(JsonElement parent, string name) => NodeText(Property(parent, name));

    public static string Read(JsonElement? parent, string name) =>
        parent is null ? "" : Read(parent.Value, name);

    /// <summary>旧 PageUi.Truth 语义：JSON true，或大小写不敏感的字符串 true。</summary>
    public static bool Truth(JsonElement? node)
    {
        if (node is null) return false;
        var value = node.Value;
        if (value.ValueKind == JsonValueKind.True) return true;
        if (value.ValueKind == JsonValueKind.String)
            return string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase);
        return false;
    }

    public static bool Truth(JsonElement parent, string name) => Truth(Property(parent, name));

    /// <summary>数组里的 JSON object 元素（保持原顺序，跳过非 object 元素）；缺失/非数组为空。</summary>
    public static List<JsonElement> ObjectItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray())
            if (item.ValueKind == JsonValueKind.Object) items.Add(item.Clone());
        return items;
    }

    /// <summary>数组原始长度（含非 object 元素，旧代码 as JsonArray ?.Count）；缺失/非数组为 0。</summary>
    public static int ArrayCount(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array ? value.Value.GetArrayLength() : 0;
    }
}
