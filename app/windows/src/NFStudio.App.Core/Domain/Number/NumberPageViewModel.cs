using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Number;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供通用 Err 文案。</summary>
public sealed class NumberCall<T> where T : class
{
    public NumberCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：NumberPage 的 typed view model。页面只调用它；它负责 typed 公式 → 核心请求与核心响应 → typed view。</summary>
public sealed class NumberPageViewModel
{
    private readonly NumberService _service;

    public NumberPageViewModel(NumberService service) { _service = service; }

    public string Root => _service.Root;

    private static NumberCall<T> Read<T>(CoreResponse response) where T : class =>
        new(NumberViewParser.Read<T>(response), response);

    public NumberCall<NumberListView> List(string? slot)
    {
        var response = _service.List(slot);
        return new NumberCall<NumberListView>(NumberViewParser.List(response), response);
    }

    public NumberCall<NumberShowView> Show(string id)
    {
        var response = _service.Show(id);
        return new NumberCall<NumberShowView>(NumberViewParser.Show(response), response);
    }

    public NumberCall<NumberValidateView> Validate(NumberFormula formula, string? slot, string? datasetId, string? name) =>
        Read<NumberValidateView>(_service.Validate(formula.Document, slot, datasetId, name));

    public NumberCall<NumberEvalView> Eval(NumberFormula formula, string? slot, string? datasetId, string? name) =>
        ReadEval(_service.Eval(formula.Document, slot, datasetId, name));

    /// <summary>重算预览：直接把 show 加载出的节点（nf-computed-number/1）交给同一 number-eval op，不落盘。</summary>
    public NumberCall<NumberEvalView> EvalNode(NumberNodeView node, string? slot, string? datasetId, string? name) =>
        ReadEval(_service.Eval(node.Document ?? new System.Text.Json.Nodes.JsonObject(), slot, datasetId, name));

    private static NumberCall<NumberEvalView> ReadEval(CoreResponse response) =>
        new(NumberViewParser.Eval(response), response);

    public NumberCall<NumberTraceView> Trace(string id) => Read<NumberTraceView>(_service.Trace(id));

    public NumberCall<NumberSaveView> Save(NumberFormula formula, string name, string slot, bool confirm, string? datasetId) =>
        Read<NumberSaveView>(_service.Save(formula.Document, name, slot, confirm, datasetId));

    public NumberCall<NumberRenderView> Render(string markdown, string outDir, bool confirm, string? datasetId) =>
        Read<NumberRenderView>(_service.Render(markdown, outDir, confirm, null, CoreUxText.Get("UxCode_Number_RenderTitle"), datasetId));

    /// <summary>quantity 预览：旧 v6_27 契约门要求 NumberPage 直接调 _svc.Numbers.QuantityValidate；响应交给这里做 typed 解析。</summary>
    public NumberCall<NumberQuantityValidateView> QuantityValidate(CoreResponse response) =>
        Read<NumberQuantityValidateView>(response);

    /// <summary>quantity round-trip：同上，页面保留 _svc.Numbers.QuantityParse 调用，响应交给这里做 typed 解析。</summary>
    public NumberCall<NumberQuantityParseView> QuantityParse(CoreResponse response) =>
        Read<NumberQuantityParseView>(response);
}
