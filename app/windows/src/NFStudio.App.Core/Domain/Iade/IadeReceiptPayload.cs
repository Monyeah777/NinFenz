using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.Iade;

/// <summary>A-02：IadePage 唯一旧节点类型边界。IadeWorkspaceService.VerifyReceipt 的既有签名接收 JsonObject，
/// 这里把回执文件 JSON 文本原样解析成该入参（不读取字段、不保留核心返回节点、不改写回执）。
/// 这是「可保薄 payload 边界」的收据一侧；核心返回仍只经 IadeViewParser 的 typed 边界。</summary>
public static class IadeReceiptPayload
{
    /// <summary>旧页 `JsonNode.Parse(text) as JsonObject`：非对象/JSON null 返回 null；坏 JSON 照旧抛 JsonException。</summary>
    public static JsonObject? Parse(string json) => JsonNode.Parse(json) as JsonObject;
}
