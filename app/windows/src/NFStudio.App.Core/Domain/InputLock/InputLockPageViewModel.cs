namespace NFStudio.App.Core.Domain.InputLock;

/// <summary>A-02：InputLockPage 的 typed 状态。Current 是旧 `_lock` 的 typed 快照：
/// 构建/显示成功时持有 typed view + 原始锁文档句柄，保存/复核原样传回服务；ClearDisplay 清空。
/// VM 不发服务调用、不碰 UI、不保留 JSON 节点类型。</summary>
public sealed class InputLockPageViewModel
{
    public InputLockSnapshot? Current { get; private set; }

    public bool HasLock => Current is not null;

    /// <summary>旧 ShowLock(o) 的 `_lock = o`（连同展示视图）。</summary>
    public void AcceptLock(InputLockSnapshot snapshot)
    {
        ArgumentNullException.ThrowIfNull(snapshot);
        Current = snapshot;
    }

    /// <summary>旧 ClearDisplay 的 `_lock = null`。</summary>
    public void Clear() => Current = null;
}
