using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.FormPreview;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供通用 Err 文案。</summary>
public sealed class FormPreviewCall<T> where T : class
{
    public FormPreviewCall(T? value, CoreResponse response)
    {
        Value = value;
        Response = response;
    }

    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：FormPreviewPage 的 typed view model。页面只调用它；它负责发核心请求并把响应解析为 typed view。</summary>
public sealed class FormPreviewPageViewModel
{
    private readonly FormPreviewService _service;

    public FormPreviewPageViewModel(FormPreviewService service)
    {
        _service = service;
    }

    public string Root => _service.Root;

    public FormPreviewCall<FormPreviewDocument> ShowArtifact(string kind, string id, string format = "md", int? pageCapacity = null)
    {
        var response = _service.ShowArtifact(kind, id, format, pageCapacity);
        return new FormPreviewCall<FormPreviewDocument>(FormPreviewParser.Document(response), response);
    }

    /// <summary>内联 artifact 文本 -> preview-build；不是 JSON object 返回 null（页面沿用 NF-PRV-005），语法错误向上抛出走页面旧 catch。</summary>
    public FormPreviewCall<FormPreviewDocument>? BuildFromText(string text, string format = "md", int? pageCapacity = null)
    {
        var artifact = FormPreviewDocument.ParseArtifact(text);
        if (artifact is null) return null;
        var response = _service.BuildArtifact(artifact, format, pageCapacity);
        return new FormPreviewCall<FormPreviewDocument>(FormPreviewParser.Document(response), response);
    }

    public FormPreviewCall<FormPreviewVerifyView> Verify(FormPreviewDocument preview)
    {
        var response = _service.Verify(preview.Payload);
        return new FormPreviewCall<FormPreviewVerifyView>(FormPreviewParser.Verify(response), response);
    }

    public FormPreviewCall<FormPreviewVerifyView> Verify(FormPreviewDocument preview, string kind, string id)
    {
        var response = _service.Verify(preview.Payload, kind, id);
        return new FormPreviewCall<FormPreviewVerifyView>(FormPreviewParser.Verify(response), response);
    }

    public FormPreviewCall<FormPreviewSourceResultView> Source(FormPreviewDocument preview, string? itemId, string? anchor)
    {
        var response = _service.Source(preview.Payload, itemId, anchor);
        return new FormPreviewCall<FormPreviewSourceResultView>(FormPreviewParser.Source(response), response);
    }
}
