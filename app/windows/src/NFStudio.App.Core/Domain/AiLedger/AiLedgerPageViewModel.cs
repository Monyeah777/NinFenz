using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.AiLedger;

/// <summary>A-02：一次 typed 调用的结果：Value 是边界解析后的 typed view（解析永不返回 null，全默认 view 等价旧页 c?[...] 空值），
/// Response 保留原 CoreResponse 供旧 Err 文案与 Ok 分支判断。</summary>
public sealed class AiLedgerCall<T> where T : class
{
    public AiLedgerCall(T value, CoreResponse response)
    {
        Value = value;
        Response = response;
    }

    public T Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：AiLedgerPage 的 typed view model。页面只调用它；它原样转发 AiLedgerService 的 5 个 op
///（append/history/trace/verify/export，参数顺序与默认值不变）并把响应解析成 typed view。VM 无缓存、无 UI 依赖。</summary>
public sealed class AiLedgerPageViewModel
{
    private readonly AiLedgerService _service;

    public AiLedgerPageViewModel(AiLedgerService service) { _service = service; }

    public string Root => _service.Root;

    public AiLedgerCall<AiLedgerAppendView> Append(string sourceKind, string sourceId, bool confirm, string reason)
    {
        var response = _service.Append(sourceKind, sourceId, confirm, reason);
        return new AiLedgerCall<AiLedgerAppendView>(AiLedgerParser.Append(response), response);
    }

    public AiLedgerCall<AiLedgerHistoryView> History(string objectRef, string kind, string id, string path, string pathPrefix,
        string digest, string taskId, string candidateId, string actionId)
    {
        var response = _service.History(objectRef, kind, id, path, pathPrefix, digest, taskId, candidateId, actionId);
        return new AiLedgerCall<AiLedgerHistoryView>(AiLedgerParser.History(response), response);
    }

    public AiLedgerCall<AiLedgerTraceView> Trace(string recordId, string objectRef, string kind, string id, string path,
        string pathPrefix, string digest, string taskId, string candidateId, string actionId)
    {
        var response = _service.Trace(recordId, objectRef, kind, id, path, pathPrefix, digest, taskId, candidateId, actionId);
        return new AiLedgerCall<AiLedgerTraceView>(AiLedgerParser.Trace(response), response);
    }

    public AiLedgerCall<AiLedgerVerifyView> Verify()
    {
        var response = _service.Verify();
        return new AiLedgerCall<AiLedgerVerifyView>(AiLedgerParser.Verify(response), response);
    }

    public AiLedgerCall<AiLedgerExportView> Export(string format, string outPath, bool confirm, string reason, string objectRef,
        string kind, string id, string path, string pathPrefix, string digest, string taskId, string candidateId, string actionId)
    {
        var response = _service.Export(format, outPath, confirm, reason, objectRef, kind, id, path, pathPrefix, digest, taskId, candidateId, actionId);
        return new AiLedgerCall<AiLedgerExportView>(AiLedgerParser.Export(response), response);
    }
}
