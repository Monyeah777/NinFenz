namespace NFStudio.App.Core.Domain.InputLock;

/// <summary>A-02：InputLockPage 读/展示路径的 typed view（只承载核心返回值，不复算 digest/结论）。
/// 文本字段保留旧 PageUi.S 的取值形态：缺键/null 为空串，字符串取原文，其它 JSON 值取紧凑文本。</summary>
public sealed record InputLockSummaryView
{
    public string Inputs { get; init; } = "";
    public string WithDigest { get; init; } = "";
    public string BytesTotal { get; init; } = "";
}

public sealed record InputLockEntryView
{
    public string Kind { get; init; } = "";
    public string Slot { get; init; } = "";
    public string Uri { get; init; } = "";
    public string Digest { get; init; } = "";
    public string Bytes { get; init; } = "";
    public string Source { get; init; } = "";
    public string DatasetDigest { get; init; } = "";
}

public sealed record InputLockView
{
    public string Id { get; init; } = "";
    public string LockDigest { get; init; } = "";
    public string OrderRef { get; init; } = "";
    public string OrderRevision { get; init; } = "";
    public InputLockSummaryView Summary { get; init; } = new();
    public IReadOnlyList<InputLockEntryView> Entries { get; init; } = Array.Empty<InputLockEntryView>();
}

public sealed record InputLockIssueView
{
    public string Severity { get; init; } = "";
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record InputLockVerifyView
{
    /// <summary>旧页 B(rep["ok"])：仅 JSON true 为真（字符串 "true" 不算）。</summary>
    public bool Ok { get; init; }
    /// <summary>旧 S(rep["ok"])：用于 ok=... 展示，保留非布尔值的原文。</summary>
    public string OkText { get; init; } = "";
    public string Verdict { get; init; } = "";
    public string SchemaOk { get; init; } = "";
    public string Normalized { get; init; } = "";
    public string DigestMatch { get; init; } = "";
    public string IdMatch { get; init; } = "";
    public string ContentChecked { get; init; } = "";
    public string EntriesChecked { get; init; } = "";
    public string LockDigest { get; init; } = "";
    public string ComputedDigest { get; init; } = "";
    public IReadOnlyList<InputLockIssueView> Issues { get; init; } = Array.Empty<InputLockIssueView>();
}

public sealed record InputLockSavedView
{
    public string LockPath { get; init; } = "";
    public string HeadPath { get; init; } = "";
    public string Already { get; init; } = "";
    public string By { get; init; } = "";
    public string Reason { get; init; } = "";
}

public sealed record InputLockDiffSummaryView
{
    public string Total { get; init; } = "";
    public string Added { get; init; } = "";
    public string Removed { get; init; } = "";
    public string Changed { get; init; } = "";
    public string Equal { get; init; } = "";
}

public sealed record InputLockDiffChangeView
{
    public string State { get; init; } = "";
    public string Slot { get; init; } = "";
    public string OldDigest { get; init; } = "";
    public string OldBytes { get; init; } = "";
    public string NewDigest { get; init; } = "";
    public string NewBytes { get; init; } = "";
    /// <summary>旧页 changed_fields 仅当是 JSON 数组时取紧凑 JSON 文本，否则空串。</summary>
    public string ChangedFields { get; init; } = "";
}

public sealed record InputLockDiffView
{
    public InputLockDiffSummaryView Summary { get; init; } = new();
    public string DiffDigest { get; init; } = "";
    public IReadOnlyList<InputLockDiffChangeView> Changes { get; init; } = Array.Empty<InputLockDiffChangeView>();
}

/// <summary>Build/Show 成功时的 typed 快照：展示用 typed view + 保存/复核原样回传服务的原始锁文档句柄。</summary>
public sealed class InputLockSnapshot
{
    internal InputLockSnapshot(InputLockView view, InputLockDocument document)
    {
        View = view;
        Document = document;
    }

    public InputLockView View { get; }
    public InputLockDocument Document { get; }
}
