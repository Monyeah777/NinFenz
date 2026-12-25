using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Impact;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供旧 Err 文案。</summary>
public sealed class ImpactCall<T> where T : class
{
    public ImpactCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：ImpactPage 的 typed view model。页面只调用它；它原样转发 ImpactService 的 6 个调用并解析响应。
/// 报告文档（typed View + 原文 Payload）由页面持有并回传 Save/Apply，VM 不缓存可变状态。</summary>
public sealed class ImpactPageViewModel
{
    private readonly ImpactService _service;

    public ImpactPageViewModel(ImpactService service) { _service = service; }

    public string Root => _service.Root;

    public ImpactCall<ImpactReportDocument> Analyze(string kind, string target, string oldDigest, string newDigest)
    {
        var response = _service.Analyze(kind, target, oldDigest, newDigest);
        return new ImpactCall<ImpactReportDocument>(ImpactParser.Document(response), response);
    }

    public ImpactCall<ImpactReportDocument> Show(string reportId)
    {
        var response = _service.Show(reportId);
        return new ImpactCall<ImpactReportDocument>(ImpactParser.Document(response), response);
    }

    public ImpactCall<ImpactApplyView> Apply(ImpactReportDocument report, bool confirm, string reason)
    {
        var response = _service.Apply(report.Payload.Value, confirm, reason);
        return new ImpactCall<ImpactApplyView>(ImpactParser.Apply(response), response);
    }

    public ImpactCall<ImpactSaveView> Save(ImpactReportDocument report, bool confirm, string reason)
    {
        var response = _service.Save(report.Payload.Value, confirm, reason);
        return new ImpactCall<ImpactSaveView>(ImpactParser.Save(response), response);
    }

    public ImpactCall<ImpactVerifyView> Verify(string reportId)
    {
        var response = _service.Verify(reportId);
        return new ImpactCall<ImpactVerifyView>(ImpactParser.Verify(response), response);
    }

    public ImpactCall<ImpactListView> List()
    {
        var response = _service.List();
        return new ImpactCall<ImpactListView>(ImpactParser.List(response), response);
    }
}
