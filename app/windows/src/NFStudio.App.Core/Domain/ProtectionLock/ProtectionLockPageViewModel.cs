namespace NFStudio.App.Core.Domain.ProtectionLock;

/// <summary>A-02：ProtectionLockPage 的 typed 状态。LockIds 与旧 _ids 一样按 list 结果 locks 中对象条目的顺序对齐 LocksList 行；
/// 仅承载列表行 id（旧页选中行回填 IdBox）。VM 不发服务调用、不碰 UI、不保留 JSON 节点。</summary>
public sealed class ProtectionLockPageViewModel
{
    public IReadOnlyList<string> LockIds { get; private set; } = Array.Empty<string>();

    /// <summary>旧 OnList 里的 _ids.Clear()。</summary>
    public void Clear() => LockIds = Array.Empty<string>();

    /// <summary>旧 OnList 里对每个对象条目执行 _ids.Add(S(l["id"]))。</summary>
    public void AcceptList(ProtectionLockListView list)
    {
        ArgumentNullException.ThrowIfNull(list);
        var ids = new List<string>(list.Locks.Count);
        foreach (var row in list.Locks) ids.Add(row.Record.Id);
        LockIds = ids;
    }

    /// <summary>旧 OnLockSelected：i &gt;= 0 &amp;&amp; i &lt; _ids.Count 时回填 _ids[i]。</summary>
    public string? IdAt(int index) =>
        index >= 0 && index < LockIds.Count ? LockIds[index] : null;
}
