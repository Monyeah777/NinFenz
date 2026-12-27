using System.Text.Json;
using System.Globalization;
using JArray = System.Text.Json.Nodes.JsonArray;
using JNode = System.Text.Json.Nodes.JsonNode;
using JObject = System.Text.Json.Nodes.JsonObject;
using JValue = System.Text.Json.Nodes.JsonValue;

namespace NFStudio.App.Core.Domain.Orders;

public sealed record OrderParseError(string Path, string Message);

/// <summary>A-02：解析失败定位到具体 JSON 路径（Path 为 $... 形式）。</summary>
public sealed class OrderParseException : Exception
{
    public string Path { get; }

    public OrderParseException(string path, string message) : base(path + ": " + message) => Path = path;
}

/// <summary>A-02：nf-production-order/1 → OrderView，仅做结构/类型读取；业务不变量仍由 core order-check 判定。</summary>
public static class OrderParser
{
    public static OrderView Parse(JObject order)
    {
        if (order is null) throw new OrderParseException("$", CoreUxText.Get("UxCode_CoreA_OrderParser_001"));
        var schema = RequiredString(order, "schema", "$.schema");
        if (schema != "nf-production-order/1")
            throw new OrderParseException("$.schema", CoreUxText.Get("UxCode_CoreA_OrderParser_002") + schema);
        var id = OrderId.Parse(RequiredString(order, "id", "$.id"));
        var title = RequiredString(order, "title", "$.title");
        if (title.Length == 0) throw new OrderParseException("$.title", CoreUxText.Get("UxCode_CoreA_OrderParser_003"));
        var state = ParseState(RequiredString(order, "state", "$.state"));
        var revision = RequiredLong(order, "revision", "$.revision", 1);
        var createdAt = RequiredString(order, "created_at", "$.created_at");
        var updatedAt = RequiredString(order, "updated_at", "$.updated_at");
        var inputs = ParseInputs(order);
        var recipe = ParseRecipe(order);
        var targets = ParseTargets(order);
        var gates = ParseGates(order);
        var runs = ParseRuns(order);
        var history = ParseHistory(order);
        var releaseDigest = OptionalString(order, "release_digest", "$.release_digest");
        var lastError = ParseLastError(order);
        return new OrderView(id, title, state, revision, createdAt, updatedAt, inputs, recipe, targets, gates, runs, history, releaseDigest, lastError);
    }

    public static bool TryParse(JObject order, out OrderView? view, out OrderParseError? error)
    {
        try { view = Parse(order); error = null; return true; }
        catch (OrderParseException ex) { view = null; error = new OrderParseError(ex.Path, ex.Message); return false; }
    }

    private static OrderState ParseState(string text)
    {
        if (OrderStates.TryParse(text, out var state)) return state;
        throw new OrderParseException("$.state", CoreUxText.Get("UxCode_CoreA_OrderParser_004") + text);
    }

    private static IReadOnlyList<OrderInputView> ParseInputs(JObject order)
    {
        var items = new List<OrderInputView>();
        var array = RequiredArray(order, "inputs", "$.inputs");
        for (var i = 0; i < array.Count; i++)
        {
            var path = "$.inputs[" + i + "]";
            var item = ItemObject(array[i], path);
            var slot = RequiredString(item, "slot", path + ".slot");
            if (slot.Length == 0) throw new OrderParseException(path + ".slot", CoreUxText.Get("UxCode_CoreA_OrderParser_005"));
            var uri = RequiredNullableString(item, "uri", path + ".uri");
            var digest = RequiredNullableString(item, "digest", path + ".digest");
            var kind = RequiredString(item, "kind", path + ".kind");
            items.Add(new OrderInputView(slot, uri, digest, kind));
        }
        return items;
    }

    private static OrderRecipeView? ParseRecipe(JObject order)
    {
        var node = RequiredNullableProperty(order, "recipe", "$.recipe");
        if (node is null) return null;
        if (node is not JObject recipe) throw new OrderParseException("$.recipe", CoreUxText.Get("UxCode_CoreA_OrderParser_006"));
        return new OrderRecipeView(
            RequiredString(recipe, "id", "$.recipe.id"),
            RequiredString(recipe, "version", "$.recipe.version"),
            RequiredString(recipe, "digest", "$.recipe.digest"));
    }

    private static IReadOnlyList<OrderTargetView> ParseTargets(JObject order)
    {
        var items = new List<OrderTargetView>();
        var array = RequiredArray(order, "targets", "$.targets");
        for (var i = 0; i < array.Count; i++)
        {
            var path = "$.targets[" + i + "]";
            var item = ItemObject(array[i], path);
            items.Add(new OrderTargetView(
                RequiredString(item, "form", path + ".form"),
                RequiredString(item, "format", path + ".format"),
                RequiredString(item, "profile", path + ".profile"),
                RequiredBool(item, "required", path + ".required")));
        }
        return items;
    }

    private static IReadOnlyList<OrderGateView> ParseGates(JObject order)
    {
        var items = new List<OrderGateView>();
        var array = OptionalArray(order, "gates", "$.gates");
        for (var i = 0; i < array.Count; i++)
        {
            var path = "$.gates[" + i + "]";
            var item = ItemObject(array[i], path);
            items.Add(new OrderGateView(
                RequiredString(item, "id", path + ".id"),
                RequiredString(item, "mode", path + ".mode")));
        }
        return items;
    }

    private static IReadOnlyList<OrderRunRefView> ParseRuns(JObject order)
    {
        var items = new List<OrderRunRefView>();
        var array = RequiredArray(order, "runs", "$.runs");
        for (var i = 0; i < array.Count; i++)
        {
            var path = "$.runs[" + i + "]";
            var item = ItemObject(array[i], path);
            items.Add(new OrderRunRefView(
                RequiredString(item, "run_id", path + ".run_id"),
                RequiredLong(item, "revision", path + ".revision", 1),
                RequiredString(item, "run_dir", path + ".run_dir")));
        }
        return items;
    }

    private static IReadOnlyList<OrderHistoryEventView> ParseHistory(JObject order)
    {
        var items = new List<OrderHistoryEventView>();
        var array = RequiredArray(order, "history", "$.history");
        if (array.Count == 0) throw new OrderParseException("$.history", CoreUxText.Get("UxCode_CoreA_OrderParser_007"));
        for (var i = 0; i < array.Count; i++)
        {
            var path = "$.history[" + i + "]";
            var item = ItemObject(array[i], path);
            items.Add(new OrderHistoryEventView(
                RequiredString(item, "at", path + ".at"),
                RequiredString(item, "actor", path + ".actor"),
                RequiredString(item, "action", path + ".action"),
                RequiredString(item, "detail", path + ".detail"),
                RequiredLong(item, "revision", path + ".revision", 1)));
        }
        return items;
    }

    private static OrderErrorView? ParseLastError(JObject order)
    {
        if (!order.TryGetPropertyValue("last_error", out var node) || node is null) return null;
        if (node is not JObject item) throw new OrderParseException("$.last_error", CoreUxText.Get("UxCode_CoreA_OrderParser_008"));
        return new OrderErrorView(
            OptionalString(item, "code", "$.last_error.code") ?? "",
            OptionalString(item, "message", "$.last_error.message") ?? "",
            OptionalString(item, "fix", "$.last_error.fix") ?? "",
            OptionalString(item, "at", "$.last_error.at") ?? "");
    }

    private static JNode RequireProperty(JObject obj, string name, string path)
    {
        if (!obj.TryGetPropertyValue(name, out var node) || node is null)
            throw new OrderParseException(path, CoreUxText.Get("UxCode_CoreA_OrderParser_009") + name);
        return node;
    }

    private static JNode? RequiredNullableProperty(JObject obj, string name, string path)
    {
        if (!obj.TryGetPropertyValue(name, out var node))
            throw new OrderParseException(path, CoreUxText.Get("UxCode_CoreA_OrderParser_009") + name);
        return node;
    }

    private static string RequiredString(JObject obj, string name, string path)
    {
        var node = RequireProperty(obj, name, path);
        return AsString(node, path, name);
    }

    private static string? OptionalString(JObject obj, string name, string path)
    {
        if (!obj.TryGetPropertyValue(name, out var node) || node is null) return null;
        return AsString(node, path, name);
    }

    private static string? RequiredNullableString(JObject obj, string name, string path)
    {
        var node = RequiredNullableProperty(obj, name, path);
        return node is null ? null : AsString(node, path, name);
    }

    private static string AsString(JNode node, string path, string name)
    {
        if (node is not JValue) throw new OrderParseException(path, name + CoreUxText.Get("UxCode_CoreA_OrderParser_010"));
        try
        {
            var value = (string?)node;
            if (value is null) throw new OrderParseException(path, name + CoreUxText.Get("UxCode_CoreA_OrderParser_010"));
            return value;
        }
        catch (OrderParseException) { throw; }
        catch (Exception ex) when (ex is InvalidOperationException or FormatException or OverflowException)
        {
            throw new OrderParseException(path, name + CoreUxText.Get("UxCode_CoreA_OrderParser_010"));
        }
    }

    private static long RequiredLong(JObject obj, string name, string path, long min)
    {
        var node = RequireProperty(obj, name, path);
        if (node.GetValueKind() != JsonValueKind.Number)
            throw new OrderParseException(path, name + CoreUxText.Get("UxCode_CoreA_OrderParser_011"));
        if (!long.TryParse(node.ToJsonString(), NumberStyles.Integer, CultureInfo.InvariantCulture, out var value))
            throw new OrderParseException(path, name + CoreUxText.Get("UxCode_CoreA_OrderParser_011"));
        if (value < min) throw new OrderParseException(path, name + CoreUxText.Get("UxCode_CoreA_OrderParser_012") + min);
        return value;
    }

    private static bool RequiredBool(JObject obj, string name, string path)
    {
        var node = RequireProperty(obj, name, path);
        var kind = node.GetValueKind();
        if (kind != JsonValueKind.True && kind != JsonValueKind.False)
            throw new OrderParseException(path, name + CoreUxText.Get("UxCode_CoreA_OrderParser_013"));
        return kind == JsonValueKind.True;
    }

    private static JArray RequiredArray(JObject obj, string name, string path)
    {
        var node = RequireProperty(obj, name, path);
        if (node is not JArray array) throw new OrderParseException(path, name + CoreUxText.Get("UxCode_CoreA_OrderParser_014"));
        return array;
    }

    private static JArray OptionalArray(JObject obj, string name, string path)
    {
        if (!obj.TryGetPropertyValue(name, out var node) || node is null) return new JArray();
        if (node is not JArray array) throw new OrderParseException(path, name + CoreUxText.Get("UxCode_CoreA_OrderParser_014"));
        return array;
    }

    private static JObject ItemObject(JNode? node, string path)
    {
        if (node is not JObject obj) throw new OrderParseException(path, CoreUxText.Get("UxCode_CoreA_OrderParser_015"));
        return obj;
    }
}
