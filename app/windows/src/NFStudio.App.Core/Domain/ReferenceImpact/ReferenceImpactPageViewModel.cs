using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.ReferenceImpact;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供旧 Err 文案。</summary>
public sealed class ReferenceImpactCall<T> where T : class
{
    public ReferenceImpactCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：ReferenceImpactPage 的 typed view model。页面只调用它；它原样转发 ReferenceImpactService 的 4 个调用并解析响应。</summary>
public sealed class ReferenceImpactPageViewModel
{
    private readonly ReferenceImpactService _service;

    public ReferenceImpactPageViewModel(ReferenceImpactService service) { _service = service; }

    public string Root => _service.Root;

    public ReferenceImpactCall<ReferenceImpactReportView> WhoUses(string kind, string? id, string? version = null, string? digest = null, string? scope = null)
    {
        var response = _service.WhoUses(kind, id, version, digest, scope);
        return new ReferenceImpactCall<ReferenceImpactReportView>(ReferenceImpactParser.Report(response), response);
    }

    public ReferenceImpactCall<ReferenceImpactLocateView> Locate(string locator)
    {
        var response = _service.Locate(locator);
        return new ReferenceImpactCall<ReferenceImpactLocateView>(ReferenceImpactParser.Locate(response), response);
    }

    public ReferenceImpactCall<ReferenceImpactSaveView> Save(string kind, string? id, string? version, string? digest, string? scope, bool confirm, string? outPath = null)
    {
        var response = _service.Save(kind, id, version, digest, scope, confirm, outPath);
        return new ReferenceImpactCall<ReferenceImpactSaveView>(ReferenceImpactParser.Save(response), response);
    }

    public ReferenceImpactCall<ReferenceImpactVerifyView> Verify(string reportId)
    {
        var response = _service.Verify(reportId);
        return new ReferenceImpactCall<ReferenceImpactVerifyView>(ReferenceImpactParser.Verify(response), response);
    }
}
