using JObject = System.Text.Json.Nodes.JsonObject;
using JNode = System.Text.Json.Nodes.JsonNode;
using JValue = System.Text.Json.Nodes.JsonValue;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Recording;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供通用 Err 文案。</summary>
public sealed class RecordingCall<T> where T : class
{
    public RecordingCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：RecordingPage 的 typed view model。页面只调用它；它负责 typed 表单 → 核心请求与核心响应 → typed view。</summary>
public sealed class RecordingPageViewModel
{
    private readonly RecordingService _service;

    public RecordingPageViewModel(RecordingService service) { _service = service; }

    public string Root => _service.Root;

    public RecordingCall<RecordingDraftView> Active() => Draft(_service.Active());

    public RecordingCall<RecordingDraftView> Start(string? title, string? orderId, IDictionary<string, string>? slots) =>
        Draft(_service.Start(title, orderId, null, slots, null));

    public RecordingCall<RecordingDraftView> Step(string recordingId, string action, string slot, string param,
        string value, string format, string label) =>
        Draft(_service.Step(recordingId, action, StepInput(action, slot, param, value, format), label));

    public RecordingCall<RecordingDraftView> Stop(string recordingId) => Draft(_service.Stop(recordingId));

    public RecordingCall<RecordingDraftView> Cancel(string recordingId) => Draft(_service.Cancel(recordingId));

    public RecordingCall<RecordingDraftView> Edit(string recordingId, int seq, string label, string value, bool paramSet) =>
        Draft(_service.Decide(recordingId, seq, "edit", label.Length > 0 ? label : null, EditValue(value, paramSet), null));

    public RecordingCall<RecordingDraftView> Decide(string recordingId, int seq, string action) =>
        Draft(_service.Decide(recordingId, seq, action));

    public RecordingCall<RecordingDraftView> Recompile(string recordingId) => Draft(_service.Recompile(recordingId));

    public RecordingCall<RecordingCheckView> Check(string recordingId)
    {
        var response = _service.Check(recordingId);
        return new RecordingCall<RecordingCheckView>(RecordingViewParser.Check(response), response);
    }

    public RecordingCall<RecordingReplayResultView> Replay(string recordingId, bool confirm)
    {
        var response = _service.Replay(recordingId, confirm);
        return new RecordingCall<RecordingReplayResultView>(RecordingViewParser.Replay(response), response);
    }

    public RecordingCall<RecordingSaveResultView> Save(string recordingId, bool confirm)
    {
        var response = _service.Save(recordingId, confirm);
        return new RecordingCall<RecordingSaveResultView>(RecordingViewParser.Save(response), response);
    }

    /// <summary>旧 OnStep 的输入构造（slot.set/slot.edit/param.set/export/assemble 白名单，不改请求形状）。</summary>
    internal static JObject StepInput(string action, string slot, string param, string value, string format)
    {
        if (action == "slot.set" || action == "slot.edit")
            return new JObject { ["slot"] = slot.Trim(), ["value"] = value };
        if (action == "param.set")
            return new JObject { ["param"] = param.Trim(), ["value"] = ParseOrString(value) ?? JValue.Create("") };
        if (action == "export")
            return new JObject { ["format"] = format };
        return new JObject();
    }

    /// <summary>旧 OnEdit 的值语义：空值不传；param.set 解析 JSON，其余作为字符串；字面 null 解析为 null（不传）。</summary>
    internal static JNode? EditValue(string value, bool paramSet)
    {
        if (value.Length == 0) return null;
        return paramSet ? ParseOrString(value) : JValue.Create(value);
    }

    private static JNode? ParseOrString(string raw)
    {
        try { return JNode.Parse(raw); }
        catch (Exception) { return JValue.Create(raw); }
    }

    private static RecordingCall<RecordingDraftView> Draft(CoreResponse response) =>
        new(RecordingViewParser.Draft(response), response);
}