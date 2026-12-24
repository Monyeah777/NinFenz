using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.FormTemplates;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供通用 Err 文案。</summary>
public sealed class FormTemplateCall<T> where T : class
{
    public FormTemplateCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：FormTemplatePage 的 typed view model。页面只调用它；它负责发核心请求并把响应解析为 typed view。</summary>
public sealed class FormTemplatePageViewModel
{
    private readonly FormTemplateService _service;

    public FormTemplatePageViewModel(FormTemplateService service) { _service = service; }

    public string Root => _service.Root;

    public FormTemplateCall<FormTemplateRegistryView> TemplateList()
    {
        var response = _service.TemplateList();
        return new FormTemplateCall<FormTemplateRegistryView>(FormTemplateParser.TemplateRegistry(response), response);
    }

    public FormTemplateCall<FormTemplateDetailView> TemplateShow(string id)
    {
        var response = _service.TemplateShow(id);
        return new FormTemplateCall<FormTemplateDetailView>(FormTemplateParser.TemplateShow(response), response);
    }

    public FormTemplateCall<FormTemplateStartView> TemplateStart(string templateId, bool confirm)
    {
        var response = _service.TemplateStart(templateId, confirm);
        return new FormTemplateCall<FormTemplateStartView>(FormTemplateParser.TemplateStart(response), response);
    }

    public FormTemplateCall<FormSampleRegistryView> SampleList()
    {
        var response = _service.SampleList();
        return new FormTemplateCall<FormSampleRegistryView>(FormTemplateParser.SampleRegistry(response), response);
    }

    public FormTemplateCall<FormSampleDetailView> SampleShow(string id)
    {
        var response = _service.SampleShow(id);
        return new FormTemplateCall<FormSampleDetailView>(FormTemplateParser.SampleShow(response), response);
    }

    public FormTemplateCall<FormSampleOpenView> SampleOpen(string id, bool confirm)
    {
        var response = _service.SampleOpen(id, confirm);
        return new FormTemplateCall<FormSampleOpenView>(FormTemplateParser.SampleOpen(response), response);
    }

    public FormTemplateCall<FormSampleVerifyView> SampleVerify(string id)
    {
        var response = _service.SampleVerify(id);
        return new FormTemplateCall<FormSampleVerifyView>(FormTemplateParser.SampleVerify(response), response);
    }

    public FormTemplateCall<FormSampleExportView> SampleExport(string id, string format, bool confirm)
    {
        var response = _service.SampleExport(id, format, confirm);
        return new FormTemplateCall<FormSampleExportView>(FormTemplateParser.SampleExport(response), response);
    }
}
