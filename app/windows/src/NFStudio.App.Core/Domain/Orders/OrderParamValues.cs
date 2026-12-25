using NFStudio.App.Core;
using JNode = System.Text.Json.Nodes.JsonNode;
using JObject = System.Text.Json.Nodes.JsonObject;
using JValue = System.Text.Json.Nodes.JsonValue;

namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-03：装配参数回传值 → order.parameters 的 typed 转换助手（只在 Core 使用；写入由 IOrdersService 负责）。</summary>
internal static class OrderParamValues
{
    public static JObject Build(IReadOnlyList<OrderParamInput> inputs)
    {
        var vals = new JObject();
        foreach (var input in inputs)
        {
            switch (input.Kind)
            {
                case OrderParamInputKind.Enum: vals[input.Name] = input.Text; break;
                case OrderParamInputKind.Boolean: vals[input.Name] = input.Checked; break;
                default: vals[input.Name] = ParseRawValue(input.Text); break;
            }
        }
        return vals;
    }

    private static JNode? ParseRawValue(string? raw)
    {
        var text = raw ?? "";
        JNode? parsed = null;
        try { parsed = JNode.Parse(text); }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        return parsed is JValue ? parsed : JValue.Create(text);
    }
}
