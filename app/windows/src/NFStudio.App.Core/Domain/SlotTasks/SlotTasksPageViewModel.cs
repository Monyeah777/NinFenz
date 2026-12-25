using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.SlotTasks;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供通用 Err 文案。</summary>
public sealed class SlotTaskCall<T> where T : class
{
    public SlotTaskCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：SlotTasksPage 的 typed view model。页面只调用它；它负责发核心请求并把响应解析为 typed view。</summary>
public sealed class SlotTasksPageViewModel
{
    private readonly SlotTasksService _service;

    public SlotTasksPageViewModel(SlotTasksService service) { _service = service; }

    public string Root => _service.Root;

    public SlotTaskCall<SlotTaskSlotsView> Slots()
    {
        var response = _service.Slots();
        return new SlotTaskCall<SlotTaskSlotsView>(SlotTaskParser.Slots(response), response);
    }

    public SlotTaskCall<SlotTaskReportView> Validate(string taskJson)
    {
        var response = _service.Validate(taskJson);
        return new SlotTaskCall<SlotTaskReportView>(SlotTaskParser.Validate(response), response);
    }

    public SlotTaskCall<SlotTaskCreateView> Create(string taskJson, bool confirm, string reason)
    {
        var response = _service.Create(taskJson, confirm, reason);
        return new SlotTaskCall<SlotTaskCreateView>(SlotTaskParser.Create(response), response);
    }

    public SlotTaskCall<SlotTaskReportView> Show(string id)
    {
        var response = _service.Show(id);
        return new SlotTaskCall<SlotTaskReportView>(SlotTaskParser.Show(response), response);
    }

    public SlotTaskCall<SlotTaskListView> List()
    {
        var response = _service.List();
        return new SlotTaskCall<SlotTaskListView>(SlotTaskParser.List(response), response);
    }

    public SlotTaskCall<SlotSubmissionView> Submit(string taskId, string outputJson, string? provider = null, string? modelName = null, string? modelId = null)
    {
        var response = _service.Submit(taskId, outputJson, provider, modelName, modelId);
        return new SlotTaskCall<SlotSubmissionView>(SlotTaskParser.Submit(response), response);
    }

    public SlotTaskCall<SlotTaskAcceptView> Accept(string taskId, string outputJson, bool confirm, string reason, string? provider = null, string? modelName = null, string? modelId = null)
    {
        var response = _service.Accept(taskId, outputJson, confirm, reason, provider, modelName, modelId);
        return new SlotTaskCall<SlotTaskAcceptView>(SlotTaskParser.Accept(response), response);
    }

    public SlotTaskCall<SlotTaskVerifyView> Verify(string taskId)
    {
        var response = _service.Verify(taskId);
        return new SlotTaskCall<SlotTaskVerifyView>(SlotTaskParser.Verify(response), response);
    }

    public SlotTaskCall<SlotTaskChainView> Chain(string taskId)
    {
        var response = _service.Chain(taskId);
        return new SlotTaskCall<SlotTaskChainView>(SlotTaskParser.Chain(response), response);
    }
}
