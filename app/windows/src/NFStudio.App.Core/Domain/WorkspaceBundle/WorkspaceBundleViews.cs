namespace NFStudio.App.Core.Domain.WorkspaceBundle;

// A-02：WorkspaceBundlePage 的 typed 读面。展示字段均为旧 PageUi.S 的文本语义（缺失/null 为空串，字符串原文，
// 其它 JSON 值紧凑文本）；数组条目按旧页逐项读取（非对象条目读成空字段，不丢位）；原始计数另行保留。

public sealed record WorkspaceBundleMissingView
{
    public string Kind { get; init; } = "";
    public string Ref { get; init; } = "";
    public string Slot { get; init; } = "";
    public string Reason { get; init; } = "";
    public string NeededBy { get; init; } = "";
}

/// <summary>旧页 FillMissing(x as 数组?)：Present 区分“非数组/缺失”（不设读屏名）与“空数组”（设名）；RawCount 是原始数组长度。</summary>
public sealed record WorkspaceBundleMissingSet
{
    public bool Present { get; init; }
    public int RawCount { get; init; }
    public IReadOnlyList<WorkspaceBundleMissingView> Items { get; init; } = Array.Empty<WorkspaceBundleMissingView>();
}

public sealed record WorkspaceBundleFileView
{
    public string Role { get; init; } = "";
    public string RootPath { get; init; } = "";
    public string Path { get; init; } = "";
    public string Bytes { get; init; } = "";
    public string Digest { get; init; } = "";
}

public sealed record WorkspaceBundleDependencyView
{
    public string Kind { get; init; } = "";
    public string Ref { get; init; } = "";
    public string Status { get; init; } = "";
    public string Digest { get; init; } = "";
    public string NeededBy { get; init; } = "";
}

public sealed record WorkspaceBundleManifestView
{
    public string ManifestDigest { get; init; } = "";
    public string ProjectId { get; init; } = "";
    public string ProjectName { get; init; } = "";
    public string OrderId { get; init; } = "";
    public IReadOnlyList<WorkspaceBundleFileView> Files { get; init; } = Array.Empty<WorkspaceBundleFileView>();
    public IReadOnlyList<WorkspaceBundleDependencyView> Dependencies { get; init; } = Array.Empty<WorkspaceBundleDependencyView>();
    public WorkspaceBundleMissingSet Missing { get; init; } = new();
}

public sealed record WorkspaceBundleExportView
{
    public string BundleId { get; init; } = "";
    public string ManifestDigest { get; init; } = "";
    public string OrderId { get; init; } = "";
    public string ZipPath { get; init; } = "";
    public string ZipSha256 { get; init; } = "";
    public string ZipBytes { get; init; } = "";
    public string FileCount { get; init; } = "";
    public string Already { get; init; } = "";
    public string CompleteText { get; init; } = "";
    public bool CompleteTruth { get; init; }
    public string ReadyForContinue { get; init; } = "";
    public string MissingCount { get; init; } = "";
    public string ExternalRefCount { get; init; } = "";
    public string IncludedRolesJson { get; init; } = "";
    public string At { get; init; } = "";
    public string By { get; init; } = "";
    public WorkspaceBundleMissingSet Missing { get; init; } = new();
}

public sealed record WorkspaceBundleVerifyIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record WorkspaceBundleVerifyView
{
    public string OkText { get; init; } = "";
    public bool OkTruth { get; init; }
    public string Source { get; init; } = "";
    public string BundleId { get; init; } = "";
    public string ManifestDigest { get; init; } = "";
    public string RecomputedManifestDigest { get; init; } = "";
    public string FilesChecked { get; init; } = "";
    public string RestoredFilesChecked { get; init; } = "";
    public string RestoredOk { get; init; } = "";
    public string CompleteText { get; init; } = "";
    public string ReadyForContinue { get; init; } = "";
    public string VerifyDigest { get; init; } = "";
    public IReadOnlyList<WorkspaceBundleVerifyIssueView> Issues { get; init; } = Array.Empty<WorkspaceBundleVerifyIssueView>();
    public WorkspaceBundleMissingSet Missing { get; init; } = new();
}

public sealed record WorkspaceBundleShowView
{
    public string BundleId { get; init; } = "";
    public string Source { get; init; } = "";
    public string ImportStatus { get; init; } = "";
    public WorkspaceBundleManifestView Manifest { get; init; } = new();
}

public sealed record WorkspaceBundleListEntryView
{
    public string BundleId { get; init; } = "";
    public string ProjectId { get; init; } = "";
    public string OrderId { get; init; } = "";
    public string ManifestDigest { get; init; } = "";
    public string FileCount { get; init; } = "";
    public string Complete { get; init; } = "";
    public string ReadyForContinue { get; init; } = "";
    public string Imported { get; init; } = "";
    public string ImportStatus { get; init; } = "";
    public string ZipPath { get; init; } = "";
}

public sealed record WorkspaceBundleInvalidView
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record WorkspaceBundleListView
{
    public string CountText { get; init; } = "";
    public string ListDigest { get; init; } = "";
    public IReadOnlyList<WorkspaceBundleListEntryView> Bundles { get; init; } = Array.Empty<WorkspaceBundleListEntryView>();
    public IReadOnlyList<WorkspaceBundleInvalidView> Invalid { get; init; } = Array.Empty<WorkspaceBundleInvalidView>();
    /// <summary>旧页 (invalid as 数组)?.Count：数组原始长度（含非对象条目）。</summary>
    public int InvalidCount { get; init; }
}

public sealed record WorkspaceBundleImportView
{
    public string BundleId { get; init; } = "";
    public string Accepted { get; init; } = "";
    public string Already { get; init; } = "";
    public string Status { get; init; } = "";
    public string Complete { get; init; } = "";
    public string ReadyForContinue { get; init; } = "";
    public string Continuable { get; init; } = "";
    public string FilesTotal { get; init; } = "";
    public string FilesWritten { get; init; } = "";
    public string FilesAlready { get; init; } = "";
    public string MissingCount { get; init; } = "";
    public string ReceiptPath { get; init; } = "";
    public string ImportDigest { get; init; } = "";
    public WorkspaceBundleMissingSet Missing { get; init; } = new();
    public IReadOnlyList<string> NextSteps { get; init; } = Array.Empty<string>();
}
