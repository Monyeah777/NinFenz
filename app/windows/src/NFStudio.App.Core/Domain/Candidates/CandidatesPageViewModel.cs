using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Candidates;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供通用 Err 文案。</summary>
public sealed class CandidatesCall<T> where T : class
{
    public CandidatesCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：CandidatesPage 的 typed view model；包装原 CandidatesService 的 9 个 op，
/// 核心响应统一经 CandidatesViewParser 转 typed view，不改核心请求/信封/行为。</summary>
public sealed class CandidatesPageViewModel
{
    private readonly CandidatesService _service;

    public CandidatesPageViewModel(CandidatesService service) { _service = service; }

    public string Root => _service.Root;

    public CandidatesCall<CandidateSubmitView> Submit(string target, string outputsJson, string? actor,
        string? provider, string? modelName, string? contextDigest, string? taskId = null)
    {
        var response = _service.Submit(target, outputsJson, actor, provider, modelName, contextDigest, taskId);
        return new CandidatesCall<CandidateSubmitView>(CandidatesViewParser.Submit(response), response);
    }

    public CandidatesCall<CandidateListView> List()
    {
        var response = _service.List();
        return new CandidatesCall<CandidateListView>(CandidatesViewParser.List(response), response);
    }

    public CandidatesCall<CandidateShowView> Show(string id)
    {
        var response = _service.Show(id);
        return new CandidatesCall<CandidateShowView>(CandidatesViewParser.Show(response), response);
    }

    public CandidatesCall<CandidateDiffView> Diff(string candidateId)
    {
        var response = _service.Diff(candidateId);
        return new CandidatesCall<CandidateDiffView>(CandidatesViewParser.Diff(response), response);
    }

    public CandidatesCall<CandidateVerifyView> Verify(string? id = null)
    {
        var response = _service.Verify(id);
        return new CandidatesCall<CandidateVerifyView>(CandidatesViewParser.Verify(response), response);
    }

    public CandidatesCall<CandidateAcceptView> Accept(string candidateId, bool confirm, string reason)
    {
        var response = _service.Accept(candidateId, confirm, reason);
        return new CandidatesCall<CandidateAcceptView>(CandidatesViewParser.Accept(response), response);
    }

    public CandidatesCall<CandidateRejectView> Reject(string candidateId, string reason)
    {
        var response = _service.Reject(candidateId, reason);
        return new CandidatesCall<CandidateRejectView>(CandidatesViewParser.Reject(response), response);
    }

    public CandidatesCall<CandidateReviseView> Revise(string candidateId, string? outputJson, string reason)
    {
        var response = _service.Revise(candidateId, outputJson, reason);
        return new CandidatesCall<CandidateReviseView>(CandidatesViewParser.Revise(response), response);
    }

    public CandidatesCall<CandidateDiscardView> Discard(string batchId, string reason)
    {
        var response = _service.Discard(batchId, reason);
        return new CandidatesCall<CandidateDiscardView>(CandidatesViewParser.Discard(response), response);
    }
}
