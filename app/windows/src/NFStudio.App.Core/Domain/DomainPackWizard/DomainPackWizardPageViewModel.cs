using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.DomainPackWizard;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供通用 Err 文案。</summary>
public sealed class DomainPackCall<T> where T : class
{
    public DomainPackCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：DomainPackWizardPage 的 typed view model；包装原 DomainPackWizardService 的全部 op，
/// 核心响应统一经 DomainPackViewParser 转 typed view，不改核心请求/信封/行为。</summary>
public sealed class DomainPackWizardPageViewModel
{
    private readonly DomainPackWizardService _service;

    public DomainPackWizardPageViewModel(DomainPackWizardService service) { _service = service; }

    public string Root => _service.Root;

    /// <summary>list 异步路径保留页面上的 svc.List(ct)（A-05 取消 token 直通服务），
    /// 结果回来后经此方法做 typed 解析并保留原 CoreResponse 信封。</summary>
    public DomainPackCall<DomainPackListView> ParseList(CoreResponse response) =>
        new(DomainPackViewParser.List(response), response);

    public DomainPackCall<DomainPackTemplateView> Templates()
    {
        var response = _service.Templates();
        return new DomainPackCall<DomainPackTemplateView>(DomainPackViewParser.Templates(response), response);
    }

    public DomainPackCall<DomainPackDraftView> Show(string id) => Draft(_service.Show(id));

    public DomainPackCall<DomainPackRepoView> Repo()
    {
        var response = _service.Repo();
        return new DomainPackCall<DomainPackRepoView>(DomainPackViewParser.Repo(response), response);
    }

    public DomainPackCall<DomainPackCheckView> Check(string domain, string category, string packId, string modulePrefix,
        string version, string license, string language, string description,
        int moduleCount, int pipelineCount, int assetCount, int sampleCount)
    {
        var response = _service.Check(domain, category, packId, modulePrefix, version, license, language,
            description, moduleCount, pipelineCount, assetCount, sampleCount);
        return new DomainPackCall<DomainPackCheckView>(DomainPackViewParser.Check(response), response);
    }

    public DomainPackCall<DomainPackDraftView> New(string domain, string category, string packId, string title,
        string modulePrefix, string version, string license, string language, string description,
        int moduleCount, int pipelineCount, int assetCount, int sampleCount) =>
        Draft(_service.New(domain, category, packId, title, modulePrefix, version, license, language,
            description, moduleCount, pipelineCount, assetCount, sampleCount));

    public DomainPackCall<DomainPackDraftView> Copy(string sourcePack, string packId, string category, string title,
        string version, string license, string language, string description) =>
        Draft(_service.Copy(sourcePack, packId, category, title, version, license, language, description));

    public DomainPackCall<DomainPackDraftView> EditParams(string id, string title, string version,
        string license, string language, string description) =>
        Draft(_service.EditParams(id, title, version, license, language, description));

    public DomainPackCall<DomainPackDraftView> EditFile(string id, string filePath, string content) =>
        Draft(_service.EditFile(id, filePath, content));

    public DomainPackCall<DomainPackDraftView> Validate(string id) => Draft(_service.Validate(id));

    public DomainPackCall<DomainPackDraftView> Install(string id, bool confirmed = false) =>
        Draft(_service.Install(id, confirmed));

    private static DomainPackCall<DomainPackDraftView> Draft(CoreResponse response) =>
        new(DomainPackViewParser.Draft(response), response);
}
