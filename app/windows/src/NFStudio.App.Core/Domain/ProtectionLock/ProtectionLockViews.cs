namespace NFStudio.App.Core.Domain.ProtectionLock;

/// <summary>A-02：ProtectionLockPage 读/展示路径的 typed view（只承载核心返回值，不复算 digest/结论）。
/// 文本字段保留旧 PageUi.S 的取值形态：缺键/null 为空串，字符串取原文，其它 JSON 值取紧凑文本。</summary>
public sealed record ProtectionLockTargetView
{
    public string Kind { get; init; } = "";
    public string Path { get; init; } = "";
    public string Pointer { get; init; } = "";
    public string LineStart { get; init; } = "";
    public string LineEnd { get; init; } = "";
    public string SelectorCollection { get; init; } = "";
    public string SelectorId { get; init; } = "";
}

public sealed record ProtectionLockPrincipalView
{
    public string Id { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Name { get; init; } = "";
}

public sealed record ProtectionLockRecordView
{
    public string Id { get; init; } = "";
    public ProtectionLockTargetView Target { get; init; } = new();
    public string Digest { get; init; } = "";
    public string Reason { get; init; } = "";
    public ProtectionLockPrincipalView LockedBy { get; init; } = new();
    public string LockedAt { get; init; } = "";
    public string Status { get; init; } = "";
    public ProtectionLockPrincipalView ReleasedBy { get; init; } = new();
    public string ReleasedAt { get; init; } = "";
    public string ReleaseReason { get; init; } = "";
    public string PreviousLockDigests { get; init; } = "";
    public string LockDigest { get; init; } = "";
}

public sealed record ProtectionLockRowView
{
    public ProtectionLockRecordView Record { get; init; } = new();
    public bool Stale { get; init; }
    public string CurrentDigest { get; init; } = "";
    public string RecordPath { get; init; } = "";
}

public sealed record ProtectionLockInvalidView
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
}

public sealed record ProtectionLockListView
{
    public string Total { get; init; } = "";
    public string Count { get; init; } = "";
    public string ActiveCount { get; init; } = "";
    public string ReleasedCount { get; init; } = "";
    public string InvalidCount { get; init; } = "";
    public IReadOnlyList<ProtectionLockRowView> Locks { get; init; } = Array.Empty<ProtectionLockRowView>();
    public IReadOnlyList<ProtectionLockInvalidView> Invalid { get; init; } = Array.Empty<ProtectionLockInvalidView>();
}

public sealed record ProtectionLockShowView
{
    public ProtectionLockRecordView Record { get; init; } = new();
    /// <summary>旧 S(res?["stale"])：JSON 布尔会转成 "true"/"false" 文本。</summary>
    public string StaleText { get; init; } = "";
    public string CurrentDigest { get; init; } = "";
}

public sealed record ProtectionLockCreateView
{
    public string LockId { get; init; } = "";
    public string Already { get; init; } = "";
    public string Changed { get; init; } = "";
    public string RecordPath { get; init; } = "";
    public string LockDigest { get; init; } = "";
    public ProtectionLockRecordView Record { get; init; } = new();
}

public sealed record ProtectionLockReleaseView
{
    public string LockId { get; init; } = "";
    public string Already { get; init; } = "";
    public string Changed { get; init; } = "";
    public string RecordPath { get; init; } = "";
    public ProtectionLockRecordView Record { get; init; } = new();
}

public sealed record ProtectionLockViolationView
{
    public string Code { get; init; } = "";
    public string LockId { get; init; } = "";
    public string Reason { get; init; } = "";
    public string Path { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record ProtectionLockCheckView
{
    /// <summary>旧页对 blocked 的严格布尔判读：仅 JSON true 为真（字符串 true 不算）。</summary>
    public bool Blocked { get; init; }
    public string Decision { get; init; } = "";
    public string ChangesChecked { get; init; } = "";
    public string ActiveLocks { get; init; } = "";
    public IReadOnlyList<ProtectionLockViolationView> Violations { get; init; } = Array.Empty<ProtectionLockViolationView>();
}
