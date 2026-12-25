using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Induction;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供旧 Err 文案。</summary>
public sealed class InductionCall<T> where T : class
{
    public InductionCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：InductionPage 的 typed view model。页面只调用它；它原样转发 InductionService 的同一组 op
/// （start / accept / reject / edit / check / apply）并把响应解析成 typed view。</summary>
public sealed class InductionPageViewModel
{
    private readonly InductionService _service;

    public InductionPageViewModel(InductionService service) { _service = service; }

    public string Root => _service.Root;

    public InductionCall<InductionDraftView> Start(IEnumerable<string> samplePaths, string? title = null) =>
        DraftCall(_service.Start(samplePaths, title));

    public InductionCall<InductionDraftView> Accept(string inductionId, string cid) =>
        DraftCall(_service.Accept(inductionId, cid));

    public InductionCall<InductionDraftView> Reject(string inductionId, string cid) =>
        DraftCall(_service.Reject(inductionId, cid));

    /// <summary>proposal 的请求对象由 InductionProposal 边界造出；本 VM 不接触 JSON 节点类型。</summary>
    public InductionCall<InductionDraftView> Edit(string inductionId, string cid, InductionProposal proposal) =>
        DraftCall(_service.Edit(inductionId, cid, proposal.ToRequest()));

    public InductionCall<InductionCheckView> Check(string inductionId, bool fromLibrary = false)
    {
        var response = _service.Check(inductionId, fromLibrary);
        return new InductionCall<InductionCheckView>(InductionParser.Check(response), response);
    }

    public InductionCall<InductionApplyView> Apply(string inductionId, string? expectDigest = null, bool confirm = true)
    {
        var response = _service.Apply(inductionId, expectDigest, confirm);
        return new InductionCall<InductionApplyView>(InductionParser.Apply(response), response);
    }

    public InductionCall<InductionDraftView> Show(string inductionId) => DraftCall(_service.Show(inductionId));

    private static InductionCall<InductionDraftView> DraftCall(CoreResponse response) =>
        new(InductionParser.Draft(response), response);
}
