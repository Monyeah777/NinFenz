using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.AiLedger;

/// <summary>A-02：旧 AiLedgerPage 的 S(...) / Truth(...) / ToJsonString() 的 typed 等价物。
/// CoreResponse.Result 先转 JsonElement 再只读：NodeText 缺失/JSON null 为空串，字符串取原文，其余取紧凑 JSON 文本；
/// Truth 复刻 PageUi.Truth——JSON bool true 或字符串 true（大小写不敏感）为真。</summary>
public static class AiLedgerJson
{
    /// <summary>CoreResponse.Result 必为 JSON object 才进入 typed 路径；非 object/缺失返回 null。</summary>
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

    public static JsonElement? Property(JsonElement? parent, string name)
    {
        if (parent is null) return null;
        var value = parent.Value;
        if (value.ValueKind != JsonValueKind.Object) return null;
        return value.TryGetProperty(name, out var child) ? child : null;
    }

    /// <summary>旧 as-object 判读：不是 JSON object 一律视为缺失（null）。</summary>
    public static JsonElement? Object(JsonElement? parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Object ? value : null;
    }

    public static string Read(JsonElement? parent, string name) => NodeText(Property(parent, name));

    /// <summary>PageUi.Truth 语义：true 或字符串 true（OrdinalIgnoreCase）；字符串 \"1\"/数字/其它一律假。</summary>
    public static bool Truth(JsonElement? node)
    {
        if (node is null) return false;
        var value = node.Value;
        if (value.ValueKind == JsonValueKind.True) return true;
        return value.ValueKind == JsonValueKind.String &&
            string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase);
    }

    public static bool Truth(JsonElement? parent, string name) => Truth(Property(parent, name));

    /// <summary>旧 foreach over 数组（缺失/非数组为空）+ 跳过非 object 条目。</summary>
    public static List<JsonElement> ObjectItems(JsonElement? parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray())
            if (item.ValueKind == JsonValueKind.Object) items.Add(item.Clone());
        return items;
    }

    /// <summary>旧 node?.ToJsonString() ?? fallback：字符串保留 JSON 引号，缺失/JSON null 回退 fallback。</summary>
    public static string CompactOr(JsonElement? parent, string name, string fallback)
    {
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return fallback;
        return JsonSerializer.Serialize(value.Value);
    }

    /// <summary>旧 \"[\" + string.Join(\",\", aa.Select(x => S(x))) + \"]\"：非数组/缺失 → \"[]\"，元素按 S 语义取文本。</summary>
    public static string ArrayText(JsonElement? parent, string name)
    {
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return "[]";
        var parts = new List<string>();
        foreach (var item in value.Value.EnumerateArray()) parts.Add(NodeText(item));
        return "[" + string.Join(",", parts) + "]";
    }
}
