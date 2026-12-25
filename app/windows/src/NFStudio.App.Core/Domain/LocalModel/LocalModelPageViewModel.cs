namespace NFStudio.App.Core.Domain.LocalModel;

/// <summary>A-02：LocalModelPage 的 typed 状态：provider / 运行记录 id 列表与最近一次 typed 视图。
/// 旧页只有 `_providers` / `_runs` 两个列表需要跨回调保持（选中行 → 回填 id）；其余 typed 视图按展示节奏替换。
/// 不接触 JSON 或 XAML、不发服务调用、不保留原始响应。</summary>
public sealed class LocalModelPageViewModel
{
    private readonly List<string> _providerIds = new();
    private readonly List<string> _runIds = new();
    public IReadOnlyList<string> ProviderIds => _providerIds;
    public IReadOnlyList<string> RunIds => _runIds;
    public LocalModelListView? Listing { get; private set; }
    public LocalModelRunListView? RunListing { get; private set; }
    public LocalModelProviderView? CurrentProvider { get; private set; }
    public LocalModelCheckView? CurrentCheck { get; private set; }
    public LocalModelRunView? CurrentRun { get; private set; }
    public LocalModelVerifyView? CurrentVerify { get; private set; }

    /// <summary>旧 OnList：清空并重建 _providers（只含 objects；non-object/null 视图无 id）。</summary>
    public void AcceptProviderList(LocalModelListView? view)
    {
        Listing = view;
        _providerIds.Clear();
        if (view is not null) foreach (var provider in view.Providers) _providerIds.Add(provider.Id);
    }

    /// <summary>旧 OnListRuns：清空并重建 _runs。</summary>
    public void AcceptRunList(LocalModelRunListView? view)
    {
        RunListing = view;
        _runIds.Clear();
        if (view is not null) foreach (var run in view.Runs) _runIds.Add(run.RunId);
    }

    /// <summary>旧 OnProviderSelected：越界返回空串（invalid 行不属于 provider 列表）。</summary>
    public string ProviderIdAt(int index) => index >= 0 && index < _providerIds.Count ? _providerIds[index] : "";

    /// <summary>旧 OnRunSelected：越界返回空串（invalid 行不属于 run 列表）。</summary>
    public string RunIdAt(int index) => index >= 0 && index < _runIds.Count ? _runIds[index] : "";

    public void AcceptProvider(LocalModelProviderView? provider) => CurrentProvider = provider;

    public void AcceptCheck(LocalModelCheckView? check) => CurrentCheck = check;

    public void AcceptRun(LocalModelRunView? run) => CurrentRun = run;

    public void AcceptVerify(LocalModelVerifyView? verify) => CurrentVerify = verify;

    public void Clear()
    {
        _providerIds.Clear();
        _runIds.Clear();
        Listing = null;
        RunListing = null;
        CurrentProvider = null;
        CurrentCheck = null;
        CurrentRun = null;
        CurrentVerify = null;
    }
}
