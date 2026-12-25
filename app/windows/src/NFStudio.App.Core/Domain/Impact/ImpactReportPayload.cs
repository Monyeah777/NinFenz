using System.Text.Json.Nodes;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Impact;

/// <summary>A-02：ImpactService.Save/Apply 的既有签名仍要求 JsonObject 报告对象（服务不在本任务可改面）。
/// 这是报告原文的唯一持有/传递边界：只保存核心响应里的 JsonObject 引用并原样交给既有服务，
/// 不读业务字段、不构造/改写报告；页面读面全部来自 typed ImpactReportView。</summary>
public sealed class ImpactReportPayload
{
    private readonly JsonObject _report;

    private ImpactReportPayload(JsonObject report) { _report = report; }

    /// <summary>从核心响应原样捕获报告对象；Result 不是 JSON object 时为 null。</summary>
    public static ImpactReportPayload? Capture(CoreResponse response) =>
        response.Result as JsonObject is { } report ? new ImpactReportPayload(report) : null;

    public JsonObject Value => _report;
}

/// <summary>A-02：一次成功解析后的报告文档——typed 读面 View + 只供既有 Save/Apply 原样转发的报告原文 Payload。</summary>
public sealed class ImpactReportDocument
{
    public ImpactReportDocument(ImpactReportView view, ImpactReportPayload payload)
    {
        View = view;
        Payload = payload;
    }

    public ImpactReportView View { get; }
    public ImpactReportPayload Payload { get; }
}
