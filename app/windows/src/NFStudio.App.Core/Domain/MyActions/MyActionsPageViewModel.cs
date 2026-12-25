using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.MyActions;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供旧 Err 文案。</summary>
public sealed class MyActionsCall<T> where T : class
{
    public MyActionsCall(T value, CoreResponse response)
    {
        Value = value;
        Response = response;
    }

    public T Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：MyActionsPage 的 typed view model；原样转发 MyActionsService 的五个调用（list/show/save/update/run）与参数，
/// confirm / reason / approveSteps 仍由页面原样传入（不自动补 consent/confirm/reason）。</summary>
public sealed class MyActionsPageViewModel
{
    private readonly MyActionsService _service;

    public MyActionsPageViewModel(MyActionsService service) { _service = service; }

    public MyActionsCall<MyActionsListView> List()
    {
        var response = _service.List();
        return new MyActionsCall<MyActionsListView>(MyActionsViewParser.List(response), response);
    }

    public MyActionsCall<MyActionsShowView> Show(string? name, string? id, int? version, MyActionParamsPayload parameters)
    {
        var response = _service.Show(name, id, version, parameters.Value);
        return new MyActionsCall<MyActionsShowView>(MyActionsViewParser.Show(response), response);
    }

    public MyActionsCall<MyActionsOperationView> Save(MyActionSpecPayload action, bool confirm, string reason)
    {
        var response = _service.Save(action.Value, confirm, reason);
        return new MyActionsCall<MyActionsOperationView>(MyActionsViewParser.Operation(response), response);
    }

    public MyActionsCall<MyActionsOperationView> Update(string? name, string? id, MyActionSpecPayload action,
        int? expectedVersion, bool confirm, string reason)
    {
        var response = _service.Update(name, id, action.Value, expectedVersion, confirm, reason);
        return new MyActionsCall<MyActionsOperationView>(MyActionsViewParser.Operation(response), response);
    }

    public MyActionsCall<MyActionsRunView> Run(string? name, string? id, int? version, MyActionParamsPayload parameters,
        string[] approveSteps)
    {
        var response = _service.Run(name, id, version, parameters.Value, approveSteps);
        return new MyActionsCall<MyActionsRunView>(MyActionsViewParser.Run(response), response);
    }
}
