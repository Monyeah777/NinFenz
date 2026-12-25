using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Mapping;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供旧 Err 文案；
/// Issues 是旧页错误分支要展示的 res.Result?["issues"] 的 typed 等价（结果非 object/数组为空）。</summary>
public sealed class MappingCall<T> where T : class
{
    public MappingCall(T? value, CoreResponse response)
    {
        Value = value;
        Response = response;
        Issues = MappingParser.Issues(response);
    }

    public T? Value { get; }
    public CoreResponse Response { get; }
    public IReadOnlyList<MappingIssueView> Issues { get; }
    public bool HasResult => Response.Result is not null;
}

/// <summary>A-02：MappingPage 的 typed view model。页面只调用它；它原样转发 MappingService 的 9 个调用并解析响应。
/// 草稿/生产单原文只以 MappingDraftPayload / MappingOrderPayload 原样回传给既有服务，VM 不缓存可变状态。</summary>
public sealed class MappingPageViewModel
{
    private readonly MappingService _service;

    public MappingPageViewModel(MappingService service) { _service = service; }

    public string Root => _service.Root;

    public MappingCall<MappingListView> List()
    {
        var response = _service.List();
        return new MappingCall<MappingListView>(MappingParser.List(response), response);
    }

    public MappingCall<MappingShowView> Show(string id, int? version)
    {
        var response = _service.Show(id, version);
        return new MappingCall<MappingShowView>(MappingParser.Show(response), response);
    }

    public MappingCall<MappingValidateView> Validate(MappingDraftPayload draft)
    {
        var response = _service.Validate(draft.Value);
        return new MappingCall<MappingValidateView>(MappingParser.Validate(response), response);
    }

    public MappingCall<MappingSaveView> Save(MappingDraftPayload draft, bool confirm)
    {
        var response = _service.Save(draft.Value, confirm);
        return new MappingCall<MappingSaveView>(MappingParser.Save(response), response);
    }

    public MappingCall<MappingPreviewView> Preview(string text, string format, string sourceName, string? mappingId,
        int? mappingVersion, string slot, string defaultMappingId, int? defaultMappingVersion)
    {
        var response = _service.Preview(text, format, sourceName, mappingId, mappingVersion, slot, null, null, defaultMappingId, defaultMappingVersion);
        return new MappingCall<MappingPreviewView>(MappingParser.Preview(response), response);
    }

    public MappingCall<MappingPreviewView> Apply(string text, string format, string sourceName, string slot, string? mappingId,
        int? mappingVersion, string defaultMappingId, int? defaultMappingVersion, bool confirm)
    {
        var response = _service.Apply(text, format, sourceName, slot, mappingId, mappingVersion, null, null, defaultMappingId, defaultMappingVersion, confirm);
        return new MappingCall<MappingPreviewView>(MappingParser.Preview(response), response);
    }

    public MappingCall<MappingArchiveView> Archive(MappingOrderPayload order, string mappingId, int? mappingVersion,
        string slot, string datasetId, bool confirm)
    {
        var response = _service.Archive(order.Value, mappingId, mappingVersion, slot, datasetId, null, confirm, null, null);
        return new MappingCall<MappingArchiveView>(MappingParser.Archive(response), response);
    }

    public MappingCall<MappingOrderView> OrderView(MappingOrderPayload order)
    {
        var response = _service.OrderView(order.Value);
        return new MappingCall<MappingOrderView>(MappingParser.OrderView(response), response);
    }
}
