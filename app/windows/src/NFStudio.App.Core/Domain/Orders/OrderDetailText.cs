using JArray = System.Text.Json.Nodes.JsonArray;
using JObject = System.Text.Json.Nodes.JsonObject;
using JValue = System.Text.Json.Nodes.JsonValue;

namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-02：把 core JSON 值转成展示文本的共享助手（只在 Core 使用；页面不再接触 JSON 类型）。</summary>
internal static class OrderText
{
    public static string Short(string? value) => string.IsNullOrEmpty(value) ? "—" : (value.Length > 16 ? value[..12] + "…" : value);

    /// <summary>旧页面 Str 语义：字符串取值；非字符串回退 JSON 文本；null → 空串。</summary>
    public static string Str(object? node)
    {
        if (node is null) return "";
        if (node is JValue value)
        {
            if (value.TryGetValue<string>(out var text)) return text ?? "";
            return value.ToJsonString();
        }
        if (node is JObject obj) return obj.ToJsonString();
        if (node is JArray arr) return arr.ToJsonString();
        return node.ToString() ?? "";
    }

    /// <summary>旧页面 Number 语义：node?.ToJsonString() ?? "?"。</summary>
    public static string Number(object? node)
    {
        if (node is null) return "?";
        if (node is JValue value) return value.ToJsonString();
        if (node is JObject obj) return obj.ToJsonString();
        if (node is JArray arr) return arr.ToJsonString();
        return node.ToString() ?? "?";
    }

    public static string Number(int? value) => value?.ToString() ?? "?";

    public static bool Bool(object? node) => node is JValue value && value.TryGetValue<bool>(out var result) && result;

    public static JArray Arr(object? node) => node as JArray ?? new JArray();

    public static JObject? Obj(object? node) => node as JObject;
}