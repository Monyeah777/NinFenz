using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Stale;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供旧 Err 文案。</summary>
public sealed class StaleCall<T> where T : class
{
    public StaleCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：StalePage 的 typed view model。页面只调用它；它原样转发 DataStaleService 的 5 个调用并解析响应。
/// 不缓存可变状态：每次调用都重新向同一 DataStaleService 取结果（与旧页逐次读服务一致）。</summary>
public sealed class StalePageViewModel
{
    private readonly DataStaleService _service;

    public StalePageViewModel(DataStaleService service) { _service = service; }

    public string Root => _service.Root;

    public StaleCall<StaleReportView> Check()
    {
        var response = _service.Check();
        return new StaleCall<StaleReportView>(StaleParser.Check(response), response);
    }

    public StaleCall<StalePreflightView> Preflight()
    {
        var response = _service.Preflight();
        return new StaleCall<StalePreflightView>(StaleParser.Preflight(response), response);
    }

    public StaleCall<StaleReportsView> Show()
    {
        var response = _service.Show();
        return new StaleCall<StaleReportsView>(StaleParser.Show(response), response);
    }

    public StaleCall<StaleRecomputeView> Recompute(bool confirm)
    {
        var response = _service.Recompute(confirm);
        return new StaleCall<StaleRecomputeView>(StaleParser.Recompute(response), response);
    }

    public StaleCall<StaleIgnoreView> Ignore(string by, string note, bool confirm)
    {
        var response = _service.Ignore(by, note, confirm);
        return new StaleCall<StaleIgnoreView>(StaleParser.Ignore(response), response);
    }
}

