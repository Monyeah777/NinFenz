using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.DeliveryForm;

/// <summary>A-02：DeliveryFormPage 唯一旧节点类型边界。既有 DeliveryFormService.Check 签名接收 JsonArray，
/// 这里只把 typed 草稿列表原样装成新的 JsonArray 入参（不改写、不复算），不读取或保留核心返回节点。</summary>
public static class DeliveryFormPayload
{
    public static JsonArray Array(IReadOnlyList<string> values)
    {
        var array = new JsonArray();
        foreach (var value in values) array.Add(value);
        return array;
    }

    public static JsonArray? OptionalArray(IReadOnlyList<string>? values) =>
        values is null ? null : Array(values);
}
