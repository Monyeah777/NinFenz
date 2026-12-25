using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Consistency;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供通用 Err 文案。</summary>
public sealed class ConsistencyCall<T> where T : class
{
    public ConsistencyCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：ConsistencyPage 的 typed view model。页面只调用它；它负责核心响应 → typed view 与报告保存的原始文档回传。</summary>
public sealed class ConsistencyPageViewModel
{
    private readonly ConsistencyService _service;

    public ConsistencyPageViewModel(ConsistencyService service) { _service = service; }

    public string Root => _service.Root;

    public ConsistencyCall<ConsistencyPolicyListView> PolicyList()
    {
        var response = _service.PolicyList();
        return new ConsistencyCall<ConsistencyPolicyListView>(ConsistencyViewParser.PolicyList(response), response);
    }

    public ConsistencyCall<ConsistencyPolicyShowView> PolicyShow(string id)
    {
        var response = _service.PolicyShow(id);
        return new ConsistencyCall<ConsistencyPolicyShowView>(ConsistencyViewParser.PolicyShow(response), response);
    }

    public ConsistencyCall<ConsistencyReportListView> ReportList()
    {
        var response = _service.ReportList();
        return new ConsistencyCall<ConsistencyReportListView>(ConsistencyViewParser.ReportList(response), response);
    }

    public ConsistencyCall<ConsistencyReportSnapshot> Check(string policyId, string? deckId = null, string? qaSetId = null)
    {
        var response = _service.Check(policyId, deckId, qaSetId);
        return new ConsistencyCall<ConsistencyReportSnapshot>(ConsistencyViewParser.Check(response), response);
    }

    public ConsistencyCall<ConsistencyReportShowView> ReportShow(string id)
    {
        var response = _service.ReportShow(id);
        return new ConsistencyCall<ConsistencyReportShowView>(ConsistencyViewParser.ReportShow(response), response);
    }

    public ConsistencyCall<ConsistencyReportVerifyView> ReportVerify(string id)
    {
        var response = _service.ReportVerify(id);
        return new ConsistencyCall<ConsistencyReportVerifyView>(ConsistencyViewParser.ReportVerify(response), response);
    }

    /// <summary>保存报告：snapshot 是 check/report-show 的原始报告对象（不改摘要，服务内 DeepClone 后按内容寻址落盘）。</summary>
    public ConsistencyCall<ConsistencyReportSaveView> ReportSave(ConsistencyReportSnapshot report, bool confirm)
    {
        var response = _service.ReportSave(report.Document, confirm);
        return new ConsistencyCall<ConsistencyReportSaveView>(ConsistencyViewParser.ReportSave(response), response);
    }
}
