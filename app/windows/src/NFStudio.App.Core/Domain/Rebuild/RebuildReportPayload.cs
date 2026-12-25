using System.Text.Json;
using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.Rebuild;

/// <summary>A-02：write-back 的唯一节点边界。RebuildService.Save 的既有签名接收 JsonObject（报告原文），
/// 这里只把核心响应原文还原成节点，不读/不改业务字段；页面与其它 Domain 文件不接触节点类型。</summary>
public sealed class RebuildReportPayload
{
    private readonly string _rawJson;

    private RebuildReportPayload(string rawJson) => _rawJson = rawJson;

    public static RebuildReportPayload FromRaw(string rawJson) => new(rawJson ?? "");

    public JsonObject Value =>
        JsonSerializer.Deserialize<JsonObject>(_rawJson) ?? new JsonObject();

    public static implicit operator JsonObject(RebuildReportPayload payload) => payload.Value;
}
