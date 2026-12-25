using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.PackageSource;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供旧 Err 文案。</summary>
public sealed class PackageSourceCall<T> where T : class
{
    public PackageSourceCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：PackageSourcePage 的 typed view model。薄包装 PackageSourceService（参数与旧页面逐字一致），
/// 核心响应交 PackageSourceViewParser 转 typed view；不在 C# 另造验签/摘要规则。</summary>
public sealed class PackageSourcePageViewModel
{
    private readonly PackageSourceService _service;

    public PackageSourcePageViewModel(PackageSourceService service) { _service = service; }

    public string Root => _service.Root;

    private static PackageSourceCall<T> Read<T>(CoreResponse response, Func<CoreResponse, T?> parse) where T : class =>
        new(parse(response), response);

    public PackageSourceCall<PackageSourceListView> SourceList(string source, string? trustRoot = null) =>
        Read(_service.SourceList(source, trustRoot), PackageSourceViewParser.SourceList);

    public PackageSourceCall<PackageSourceInstalledListView> Installed(string? source = null, string? trustRoot = null) =>
        Read(_service.Installed(source, trustRoot), PackageSourceViewParser.InstalledList);

    public PackageSourceCall<PackageSourceDetailView> SourceShow(string source, string id, string? version = null, string? trustRoot = null) =>
        Read(_service.SourceShow(source, id, version, trustRoot), PackageSourceViewParser.SourceShow);

    public PackageSourceCall<PackageSourceDetailView> Show(string id, string? version = null, string? trustRoot = null) =>
        Read(_service.Show(id, version, trustRoot), PackageSourceViewParser.Show);

    public PackageSourceCall<PackageSourceVerifyView> Verify(string id, string? version = null, string? source = null, string? trustRoot = null) =>
        Read(_service.Verify(id, version, source, trustRoot), PackageSourceViewParser.Verify);

    public PackageSourceCall<PackageSourceOperationView> Install(string source, string id, string? version, string? trustRoot, bool confirm) =>
        Read(_service.Install(source, id, version, trustRoot, confirm), PackageSourceViewParser.Operation);

    public PackageSourceCall<PackageSourceOperationView> Upgrade(string id, string source, string? version, string? trustRoot, bool confirm) =>
        Read(_service.Upgrade(id, source, version, trustRoot, confirm), PackageSourceViewParser.Operation);

    public PackageSourceCall<PackageSourceOperationView> Uninstall(string id, string? version, bool confirm, bool ackDependents = false) =>
        Read(_service.Uninstall(id, version, confirm, ackDependents), PackageSourceViewParser.Operation);

    public PackageSourceCall<PackageSourceAuditListView> Audit() =>
        Read(_service.Audit(), PackageSourceViewParser.Audit);
}
