using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Reflow;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供通用 Err 文案。</summary>
public sealed class ReflowCall<T> where T : class
{
    public ReflowCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：ReflowPage 的 typed view model。页面只调用它；它负责 typed 表单 → 核心请求与核心响应 → typed view。</summary>
public sealed class ReflowPageViewModel
{
    private readonly ReflowService _service;

    public ReflowPageViewModel(ReflowService service) { _service = service; }

    public string Root => _service.Root;

    public ReflowCall<ReflowDraftView> Start(string orderId, string? runArg = null, string? sdirPath = null) =>
        Draft(_service.Start(orderId, runArg, sdirPath));

    public ReflowCall<ReflowDraftView> Decide(string reflowId, ReflowDecisionDraft decision, bool append) =>
        Draft(_service.Decide(reflowId, decision.Document, append));

    public ReflowCall<ReflowDraftView> DecideRemoveBlock(string reflowId, string blockId) =>
        Draft(_service.DecideRemoveBlock(reflowId, blockId));

    public ReflowCall<ReflowCheckView> Check(string reflowId, bool fromLibrary)
    {
        var response = _service.Check(reflowId, fromLibrary);
        return new ReflowCall<ReflowCheckView>(ReflowViewParser.Check(response), response);
    }

    public ReflowCall<ReflowApplyView> Apply(string reflowId, string? expectDigest, bool confirm)
    {
        var response = _service.Apply(reflowId, expectDigest, confirm);
        return new ReflowCall<ReflowApplyView>(ReflowViewParser.Apply(response), response);
    }

    private static ReflowCall<ReflowDraftView> Draft(CoreResponse response) =>
        new(ReflowViewParser.Draft(response), response);
}
