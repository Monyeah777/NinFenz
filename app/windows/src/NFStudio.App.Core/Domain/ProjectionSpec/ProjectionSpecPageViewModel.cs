namespace NFStudio.App.Core.Domain.ProjectionSpec;

/// <summary>A-02：ProjectionSpecPage 的 typed 状态（替代旧 _ids/_loading）。
/// 只保存声明列表 id 顺序与读取中标记；不发服务调用、不碰 UI、不保留 JSON 节点。</summary>
public sealed class ProjectionSpecPageViewModel
{
    private readonly List<string> _ids = new();

    public IReadOnlyList<string> Ids => _ids;
    public int Count => _ids.Count;
    /// <summary>旧 _loading：刷新填充列表期间抑制 SelectionChanged 的自动加载。</summary>
    public bool Loading { get; private set; }

    /// <summary>旧 RefreshAll 成功服务检查后：_loading = true; _ids.Clear()。</summary>
    public void BeginRefresh()
    {
        Loading = true;
        _ids.Clear();
    }

    /// <summary>旧 _ids.Add(S(o["id"]))：id 缺失时为 ""，顺序保留。</summary>
    public void AddId(string id) => _ids.Add(id ?? "");

    /// <summary>旧 RefreshAll 的两个出口都复位 _loading = false。</summary>
    public void EndRefresh() => Loading = false;

    /// <summary>旧 _ids[index]，调用方先按 Count 判边界；越界返回空串。</summary>
    public string IdAt(int index) => index >= 0 && index < _ids.Count ? _ids[index] : "";
}
