using System.Text.Json;

namespace NFStudio.App.Core.Domain.PackageSource;

/// <summary>A-02：旧 PageUi.S 与旧页面的对象/数组判型、TryGetValue 边界语义（只读 JsonElement），
/// 留在这里供 parser 使用；页面与 typed view 不再接触 JSON 节点。</summary>
public static class PackageSourceText
{
    /// <summary>等价旧 S(node?)：null/缺失/JSON null 为空串；字符串取原文；其它 JSON 值取紧凑文本。</summary>
    public static string NodeText(JsonElement? node)
    {
        if (node is null) return "";
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        if (value.ValueKind == JsonValueKind.String) return value.GetString() ?? "";
        return JsonSerializer.Serialize(value);
    }

    /// <summary>等价旧 S(obj[name])：父缺失/非对象/缺键/JSON null 为空串。</summary>
    public static string Str(JsonElement? parent, string name) => NodeText(Prop(parent, name));

    public static JsonElement? Prop(JsonElement? parent, string name)
    {
        if (parent is null || parent.Value.ValueKind != JsonValueKind.Object) return null;
        return parent.Value.TryGetProperty(name, out var value) ? value : null;
    }

    /// <summary>等价旧「按对象判型取字段」：仅对象有值。</summary>
    public static JsonElement? Obj(JsonElement? parent, string name)
    {
        var value = Prop(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Object ? value : null;
    }

    /// <summary>等价旧「按数组判型后逐项按对象判型」的过滤循环（跳过非对象杂项）。</summary>
    public static List<JsonElement> ObjectItems(JsonElement? parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Prop(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray())
            if (item.ValueKind == JsonValueKind.Object) items.Add(item);
        return items;
    }

    /// <summary>等价旧「按数组判型取原始长度」的计数（含非对象项）。</summary>
    public static int ArrayCount(JsonElement? parent, string name)
    {
        var value = Prop(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array ? value.Value.GetArrayLength() : 0;
    }

    /// <summary>等价旧「标量值 TryGetValue&lt;bool&gt;」：只认 JSON true/false。</summary>
    public static bool StrictBool(JsonElement? parent, string name)
    {
        var value = Prop(parent, name);
        if (value is null) return false;
        return value.Value.ValueKind switch
        {
            JsonValueKind.True => true,
            JsonValueKind.False => false,
            _ => false,
        };
    }

    /// <summary>等价旧「标量值 TryGetValue&lt;string&gt;」：只认 JSON 字符串（其它类型/缺失为 null）。</summary>
    public static string? StringValue(JsonElement? parent, string name)
    {
        var value = Prop(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.String ? value.Value.GetString() : null;
    }

    /// <summary>等价旧 `node?.ToJsonString() ?? fallback`：缺失/JSON null 用 fallback，字符串带引号、数组为紧凑 JSON。</summary>
    public static string RawOr(JsonElement? parent, string name, string fallback)
    {
        var value = Prop(parent, name);
        if (value is null) return fallback;
        if (value.Value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return fallback;
        return JsonSerializer.Serialize(value.Value);
    }
}
