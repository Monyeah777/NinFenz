namespace NFStudio.App.Core.Domain.Variables;

/// <summary>A-02：VariablesPage 的 typed 状态。Current 是页面唯一读面；
/// 解析/显示/回执成功时放入最近一次清单视图，ClearDisplay 清空（旧 _current 语义）。
/// VM 不发服务调用、不碰 UI、不保留原始 JSON 节点。</summary>
public sealed class VariablesPageViewModel
{
    public VariableManifestView? Current { get; private set; }

    /// <summary>旧 ClearDisplay 里 _current = null。</summary>
    public void ClearCurrent()
    {
        Current = null;
    }

    /// <summary>旧 ShowManifest 里 _current = m。</summary>
    public void AcceptManifest(VariableManifestView manifest)
    {
        ArgumentNullException.ThrowIfNull(manifest);
        Current = manifest;
    }
}
