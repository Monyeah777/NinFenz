namespace NFStudio.App.Core.Domain.PackageSource;

/// <summary>A-02：PackageSourcePage 的 typed view（只承载核心返回面，不复制验签/摘要规则）。
/// 展示字段沿用旧 PageUi.S 的取值形态：缺键/null 为空串，字符串取原文，其它 JSON 值取紧凑文本；
/// 计数保留旧「按数组判型」的原始数组长度；列表只保留对象条目（旧循环跳过非对象）。</summary>
public sealed record PackageSourceSignature
{
    public string Status { get; init; } = "";
    public string Signer { get; init; } = "";
    public string Fingerprint { get; init; } = "";
    public string TrustRootDigest { get; init; } = "";
    public string Reason { get; init; } = "";
}

public sealed record PackageSourceRef
{
    public string Kind { get; init; } = "";
    public string Location { get; init; } = "";
    public string Digest { get; init; } = "";
}

public sealed record PackageSourceInvalidEntry(string SourcePath, string Message);

public sealed record PackageSourcePackageItem
{
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Digest { get; init; } = "";
    public string SourcePath { get; init; } = "";
    public PackageSourceSignature? Signature { get; init; }
    public string Valid { get; init; } = "";
    public string Installable { get; init; } = "";
}

public sealed record PackageSourceListView
{
    public PackageSourceRef Source { get; init; } = new();
    public string SourceDigest { get; init; } = "";
    public int PackagesCount { get; init; }
    public int InvalidCount { get; init; }
    public IReadOnlyList<PackageSourcePackageItem> Packages { get; init; } = Array.Empty<PackageSourcePackageItem>();
    public IReadOnlyList<PackageSourceInvalidEntry> Invalid { get; init; } = Array.Empty<PackageSourceInvalidEntry>();
}

public sealed record PackageSourceInstalledItem
{
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string State { get; init; } = "";
    public string Origin { get; init; } = "";
    public string Managed { get; init; } = "";
    public string InstallId { get; init; } = "";
    public string Digest { get; init; } = "";
    public PackageSourceSignature? Signature { get; init; }
    public string Path { get; init; } = "";
}

public sealed record PackageSourceUpgradeItem
{
    public string Id { get; init; } = "";
    public string FromVersion { get; init; } = "";
    public string ToVersion { get; init; } = "";
    public string ReleaseVersion { get; init; } = "";
    public string ToDigest { get; init; } = "";
    public string Installable { get; init; } = "";
    public string SignatureStatus { get; init; } = "";
}

public sealed record PackageSourceInstalledListView
{
    public int InstalledCount { get; init; }
    public int UpgradesCount { get; init; }
    public IReadOnlyList<PackageSourceInstalledItem> Installed { get; init; } = Array.Empty<PackageSourceInstalledItem>();
    public IReadOnlyList<PackageSourceUpgradeItem> Upgrades { get; init; } = Array.Empty<PackageSourceUpgradeItem>();
}

public sealed record PackageSourceManifest
{
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string Kind { get; init; } = "";
    public string ReleaseVersion { get; init; } = "";
    public string Digest { get; init; } = "";
    public string TreeDigest { get; init; } = "";
    public string Title { get; init; } = "";
    public string License { get; init; } = "";
    public string CreatedAt { get; init; } = "";
}

public sealed record PackageSourceFile
{
    public string Path { get; init; } = "";
    public string Sha256 { get; init; } = "";
    public string Size { get; init; } = "";
}

public sealed record PackageSourceIssue
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record PackageSourceRecord
{
    public string Id { get; init; } = "";
    public string State { get; init; } = "";
    public string InstallDigest { get; init; } = "";
    public string InstalledAt { get; init; } = "";
    public string By { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed record PackageSourceDetailView
{
    public bool Found { get; init; }
    public string Context { get; init; } = "";
    public PackageSourceManifest Package { get; init; } = new();
    public PackageSourceRef Source { get; init; } = new();
    public string SourcePath { get; init; } = "";
    public string Valid { get; init; } = "";
    public string Installable { get; init; } = "";
    public string InstalledVersionsJson { get; init; } = "[]";
    public string UpgradeAvailable { get; init; } = "";
    public PackageSourceSignature? Signature { get; init; }
    public IReadOnlyList<PackageSourceFile> Files { get; init; } = Array.Empty<PackageSourceFile>();
    public IReadOnlyList<PackageSourceIssue> Issues { get; init; } = Array.Empty<PackageSourceIssue>();
    public PackageSourceRecord? Record { get; init; }
}

public sealed record PackageSourceVerifyChecks
{
    public string Manifest { get; init; } = "";
    public string Files { get; init; } = "";
    public string Tree { get; init; } = "";
    public string Record { get; init; } = "";
    public string Signature { get; init; } = "";
}

public sealed record PackageSourceVerifyView
{
    public string Target { get; init; } = "";
    public string Verdict { get; init; } = "";
    public string Ok { get; init; } = "";
    public PackageSourceVerifyChecks Checks { get; init; } = new();
    public PackageSourceSignature? Signature { get; init; }
    public string Digest { get; init; } = "";
    public IReadOnlyList<PackageSourceIssue> Issues { get; init; } = Array.Empty<PackageSourceIssue>();
}

public sealed record PackageSourceLockAdvisory
{
    public string Changed { get; init; } = "";
    public string Message { get; init; } = "";
}

public sealed record PackageSourceOperationRecord
{
    public string Id { get; init; } = "";
    public string State { get; init; } = "";
    public string Path { get; init; } = "";
    public string InstallDigest { get; init; } = "";
}

public sealed record PackageSourceRemoved
{
    public string InstallId { get; init; } = "";
    public string Path { get; init; } = "";
    public string RecordPath { get; init; } = "";
}

public sealed record PackageSourcePackageRef(string Id, string Version);

public sealed record PackageSourceAuditEvent
{
    public string Action { get; init; } = "";
    public string InstallId { get; init; } = "";
    public string PackageId { get; init; } = "";
    public string PackageVersion { get; init; } = "";
    public string PackageDigest { get; init; } = "";
    public PackageSourceSignature? Signature { get; init; }
    public string At { get; init; } = "";
    public string By { get; init; } = "";
    public string EventDigest { get; init; } = "";
}

public sealed record PackageSourceOperationView
{
    public string Action { get; init; } = "";
    public string Ok { get; init; } = "";
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string FromVersion { get; init; } = "";
    public string Already { get; init; } = "";
    public PackageSourceLockAdvisory LockAdvisory { get; init; } = new();
    public PackageSourceOperationRecord? Record { get; init; }
    public PackageSourceRemoved? Removed { get; init; }
    public string? LocalRepo { get; init; }
    public IReadOnlyList<PackageSourceIssue> Warnings { get; init; } = Array.Empty<PackageSourceIssue>();
    public IReadOnlyList<PackageSourcePackageRef> Dependents { get; init; } = Array.Empty<PackageSourcePackageRef>();
    public PackageSourceAuditEvent? Audit { get; init; }
}

public sealed record PackageSourceAuditListView
{
    public string CountText { get; init; } = "";
    public IReadOnlyList<PackageSourceAuditEvent> Events { get; init; } = Array.Empty<PackageSourceAuditEvent>();
}
