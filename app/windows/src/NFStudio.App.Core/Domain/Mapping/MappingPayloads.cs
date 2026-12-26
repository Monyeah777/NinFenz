using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.Mapping;

/// <summary>A-02：可写请求的唯一 JSON 节点边界。
/// MappingService.Validate/Save 的既有签名要求 JSON object 草稿；Archive/OrderView 要求 JSON object 生产单。
/// 这里只解析/原样持有并回传，不读业务字段、不改写内容；读面全部是 MappingViews typed。</summary>
public sealed class MappingDraftPayload
{
    private readonly JsonObject _value;
    private MappingDraftPayload(JsonObject value) { _value = value; }

    public JsonObject Value => _value;

    /// <summary>旧 ParseDraft 语义：文本必须是 JSON object；解析失败沿用旧错误文案 + 原异常消息。</summary>
    public static MappingDraftPayload? Parse(string? text, out string error)
    {
        error = "";
        try
        {
            var node = JsonNode.Parse(text ?? "");
            if (node is JsonObject obj) return new MappingDraftPayload(obj);
            error = CoreUxText.Get("UxCode_Mapping_DraftMustBeJsonObject");
            return null;
        }
        catch (Exception ex)
        {
            error = CoreUxText.Format("UxCode_Mapping_ParseFailedFormat", ex.Message);
            return null;
        }
    }
}

/// <summary>A-02：生产单原文的请求边界（只给既有 Archive/OrderView 原样回传）。
/// Parse 复刻旧 ReadOrder：解析 JSON 后只接受 object；非 object 返回 null（旧调用方随即静默退出）。</summary>
public sealed class MappingOrderPayload
{
    private readonly JsonObject _value;
    private MappingOrderPayload(JsonObject value) { _value = value; }

    public JsonObject Value => _value;

    public static MappingOrderPayload? Parse(string raw) =>
        JsonNode.Parse(raw) as JsonObject is { } order ? new MappingOrderPayload(order) : null;
}
