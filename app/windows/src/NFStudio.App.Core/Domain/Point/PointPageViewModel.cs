using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Point;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供通用 Err 文案。</summary>
public sealed class PointCall<T> where T : class
{
    public PointCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：新建要点的 source JSON 对象的 typed 载体；JsonObject 只在 Domain 内保留并交给 PointService。</summary>
public sealed class PointSourceInput
{
    internal PointSourceInput(JsonObject document) { Document = document; }
    internal JsonObject Document { get; }
}

/// <summary>A-02：source 文本框解析结果（成功 Source 非空；失败 Error 为旧页面逐字文案之一）。</summary>
public sealed class PointSourceParse
{
    public PointSourceInput? Source { get; init; }
    public string? Error { get; init; }
}

/// <summary>A-02：PointPage 的 typed view model。页面只调用它；它负责 source 文本 → 核心请求与核心响应 → typed view。</summary>
public sealed class PointPageViewModel
{
    private readonly PointService _service;

    public PointPageViewModel(PointService service) { _service = service; }

    public string Root => _service.Root;

    private static PointCall<T> Read<T>(CoreResponse response) where T : class =>
        new(PointViewParser.Read<T>(response), response);

    /// <summary>把 NewSourceBox 的文本解析为 source 对象；空/空白按 "null" 处理，非对象报旧文案，非法 JSON 保留 JsonException.Message。</summary>
    public static PointSourceParse ParseSource(string? text)
    {
        try
        {
            var node = JsonNode.Parse(string.IsNullOrWhiteSpace(text) ? "null" : text);
            if (node is JsonObject source) return new PointSourceParse { Source = new PointSourceInput(source) };
            return new PointSourceParse { Error = CoreUxText.Get("UxCode_Point_SourceMustBeJsonObjectError") };
        }
        catch (JsonException ex)
        {
            return new PointSourceParse { Error = CoreUxText.Format("UxCode_Point_SourceJsonParseFailedFormat", ex.Message) };
        }
    }

    public PointCall<PointListView> List(string? query)
    {
        var response = _service.List(query);
        return new PointCall<PointListView>(PointViewParser.List(response), response);
    }

    public PointCall<PointOperationView> Create(string title, string statement, PointSourceInput source, string? labelsCsv, bool confirm, string? note, string? by)
    {
        var response = _service.Create(title, statement, source.Document, labelsCsv, confirm, note, by);
        return new PointCall<PointOperationView>(PointViewParser.Operation(response), response);
    }

    public PointCall<PointShowView> Show(string id)
    {
        var response = _service.Show(id);
        return new PointCall<PointShowView>(PointViewParser.Show(response), response);
    }

    public PointCall<PointUsageView> Usage(string id)
    {
        var response = _service.Usage(id);
        return new PointCall<PointUsageView>(PointViewParser.Usage(response), response);
    }

    public PointCall<PointViewsView> Views(string pointId)
    {
        var response = _service.Views(pointId);
        return new PointCall<PointViewsView>(PointViewParser.ListViews(response), response);
    }

    public PointCall<PointViewStateView> ViewShow(string viewId) => Read<PointViewStateView>(_service.ViewShow(viewId));

    public PointCall<PointRenderView> ViewCreate(string form, string pointId, string doc, string path, bool confirm, string? question, string? by) =>
        Read<PointRenderView>(_service.ViewCreate(form, pointId, doc, path, confirm, question, by));

    public PointCall<PointOperationView> Edit(string id, string ifMatchDigest, string statement, string? note, string by) =>
        Read<PointOperationView>(_service.Edit(id, ifMatchDigest, statement, null, null, false, true, note, by));

    public PointCall<PointRenderView> Render(string pointId, bool confirm, string? by) =>
        Read<PointRenderView>(_service.Render(pointId, confirm, null, null, by));

    /// <summary>V6 行为门要求页面保留 _svc.Points.Require().Render(...) 的服务调用字面量；响应交给这里做 typed 解析。</summary>
    public PointCall<PointRenderView> Render(CoreResponse response) =>
        new(PointViewParser.Render(response), response);
}
