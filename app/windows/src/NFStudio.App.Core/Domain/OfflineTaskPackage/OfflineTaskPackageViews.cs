namespace NFStudio.App.Core.Domain.OfflineTaskPackage;

/// <summary>A-02：OfflineTaskPackagePage 的 typed 读面（task-package-export / inspect / verify / list /
/// run-result / import-result / confirm / result-show / result-verify / result-list）。
/// 文本字段沿用旧 PageUi.S 语义（字符串原文；其它 JSON 值紧凑文本；缺键/null 为空），
/// 由 OfflineTaskPackageViewParser 在边界一次读定，页面不再接触 JSON 节点。</summary>
public sealed record OfflineTaskPackageExportView
{
    public string PackageId { get; init; } = "";
    public string PackageDigest { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string ContextDigest { get; init; } = "";
    public string ProfileDigest { get; init; } = "";
    public string ZipPath { get; init; } = "";
    public string ZipSha256 { get; init; } = "";
    public string ZipBytes { get; init; } = "";
    public string FileCount { get; init; } = "";
    public string InputCount { get; init; } = "";
    public string Already { get; init; } = "";
    public string ExportDigest { get; init; } = "";
}

/// <summary>inspect 的 summary 对象（旧 `c?["summary"] as 对象`；不是对象时为 null）。</summary>
public sealed record OfflineTaskPackageSummaryView
{
    public string PackageId { get; init; } = "";
    public string PackageDigest { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string ContextDigest { get; init; } = "";
    public string ProfileDigest { get; init; } = "";
    public string FileCount { get; init; } = "";
    public string InputCount { get; init; } = "";
}

/// <summary>inspect 的 entries[] 项。</summary>
public sealed record OfflineTaskPackageEntryView
{
    public string Role { get; init; } = "";
    public string Path { get; init; } = "";
    public string Bytes { get; init; } = "";
}

/// <summary>task-package-inspect 的 nf-offline-task-package-inspect/1。</summary>
public sealed record OfflineTaskPackageInspectView
{
    public OfflineTaskPackageSummaryView? Summary { get; init; }
    public string ZipSha256 { get; init; } = "";
    public string InspectDigest { get; init; } = "";
    public IReadOnlyList<OfflineTaskPackageEntryView> Entries { get; init; } = Array.Empty<OfflineTaskPackageEntryView>();
}

/// <summary>verify 的 issues[] / list·result-list 的 invalid[] 项（共用同名四字段；缺 fix 时为空串）。</summary>
public sealed record OfflineTaskPackageIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>task-package-verify 的 nf-offline-task-package-verify/1。
/// Ok 按旧 S() 文本展示，OkValue 是旧 Truth() 分支（bool true 或字符串 true）。</summary>
public sealed record OfflineTaskPackageVerifyView
{
    public string Ok { get; init; } = "";
    public bool OkValue { get; init; }
    public string PackageDigest { get; init; } = "";
    public string RecomputedPackageDigest { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string RecomputedTaskDigest { get; init; } = "";
    public string ContextDigest { get; init; } = "";
    public string RecomputedContextDigest { get; init; } = "";
    public string ProfileDigest { get; init; } = "";
    public string RecomputedProfileDigest { get; init; } = "";
    public string FilesChecked { get; init; } = "";
    public string InputsChecked { get; init; } = "";
    public string VerifyDigest { get; init; } = "";
    public IReadOnlyList<OfflineTaskPackageIssueView> Issues { get; init; } = Array.Empty<OfflineTaskPackageIssueView>();
}

/// <summary>task-package-list 的 packages[] 项。</summary>
public sealed record OfflineTaskPackagePackageView
{
    public string PackageId { get; init; } = "";
    public string PackageDigest { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string ZipPath { get; init; } = "";
    public string ZipBytes { get; init; } = "";
}

/// <summary>task-package-list 的 nf-offline-task-package-list/1。InvalidCount 是旧 `(invalid as 数组)?.Count ?? 0`（含非对象项）。</summary>
public sealed record OfflineTaskPackageListView
{
    public string Count { get; init; } = "";
    public int InvalidCount { get; init; }
    public string ListDigest { get; init; } = "";
    public IReadOnlyList<OfflineTaskPackagePackageView> Packages { get; init; } = Array.Empty<OfflineTaskPackagePackageView>();
    public IReadOnlyList<OfflineTaskPackageIssueView> Invalid { get; init; } = Array.Empty<OfflineTaskPackageIssueView>();
}

/// <summary>task-package-run-result 的 nf-task-result/1 机器结果（未写盘、未确认）。</summary>
public sealed record OfflineTaskPackageRunResultView
{
    public string Id { get; init; } = "";
    public string Status { get; init; } = "";
    public string HumanConfirm { get; init; } = "";
    public string ResultDigest { get; init; } = "";
    public string OutputDigest { get; init; } = "";
    public string Provider { get; init; } = "";
    public string Model { get; init; } = "";
}

/// <summary>human_confirm 对象（仅当字段是对象时存在）。</summary>
public sealed record OfflineTaskPackageHumanConfirmView
{
    public string ConfirmedBy { get; init; } = "";
    public string At { get; init; } = "";
    public string Reason { get; init; } = "";
    public string ConfirmDigest { get; init; } = "";
}

/// <summary>task-package-import-result 的 nf-task-result-import/1。
/// HumanConfirmed 按旧 S() 文本展示，HumanConfirmedValue 是旧 Truth() 分支。</summary>
public sealed record OfflineTaskPackageImportResultView
{
    public string ResultId { get; init; } = "";
    public string Accepted { get; init; } = "";
    public string Already { get; init; } = "";
    public string Status { get; init; } = "";
    public string HumanConfirmed { get; init; } = "";
    public bool HumanConfirmedValue { get; init; }
    public string ResultDigest { get; init; } = "";
    public string OutputDigest { get; init; } = "";
    public string PackageDigest { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string ContextDigest { get; init; } = "";
    public string ResultPath { get; init; } = "";
    public string ImportDigest { get; init; } = "";
    public OfflineTaskPackageHumanConfirmView? HumanConfirm { get; init; }
}

/// <summary>task-package-confirm 的人工确认结果。</summary>
public sealed record OfflineTaskPackageConfirmView
{
    public string Status { get; init; } = "";
    public string Already { get; init; } = "";
    public OfflineTaskPackageHumanConfirmView? HumanConfirm { get; init; }
    public string ConfirmationPath { get; init; } = "";
    public string ResultDigest { get; init; } = "";
    public string ReceiptDigest { get; init; } = "";
}

/// <summary>task-package-result-show 的 nf-task-result/1。
/// HumanConfirmJson 复刻旧 `human_confirm.ToJsonString() ?? "null"`：缺失/JSON null 显示 "null"，其余为紧凑 JSON 文本。</summary>
public sealed record OfflineTaskPackageResultShowView
{
    public string Id { get; init; } = "";
    public string Status { get; init; } = "";
    public string HumanConfirmJson { get; init; } = "null";
    public string ResultDigest { get; init; } = "";
    public string OutputDigest { get; init; } = "";
    public string Provider { get; init; } = "";
    public string Model { get; init; } = "";
}

/// <summary>task-package-result-verify 的 nf-task-result-verify/1。Ok / OkValue 同 verify 双语义。</summary>
public sealed record OfflineTaskPackageResultVerifyView
{
    public string Ok { get; init; } = "";
    public bool OkValue { get; init; }
    public string Status { get; init; } = "";
    public string HumanConfirmed { get; init; } = "";
    public string ResultDigest { get; init; } = "";
    public string RecomputedResultDigest { get; init; } = "";
    public string OutputDigest { get; init; } = "";
    public string RecomputedOutputDigest { get; init; } = "";
    public string ConfirmDigest { get; init; } = "";
    public string RecomputedConfirmDigest { get; init; } = "";
    public string ConfirmationPath { get; init; } = "";
    public IReadOnlyList<OfflineTaskPackageIssueView> Issues { get; init; } = Array.Empty<OfflineTaskPackageIssueView>();
}

/// <summary>task-package-result-list 的 results[] 项。</summary>
public sealed record OfflineTaskPackageResultEntryView
{
    public string ResultId { get; init; } = "";
    public string Status { get; init; } = "";
    public string HumanConfirmed { get; init; } = "";
    public string ConfirmedBy { get; init; } = "";
    public string PackageId { get; init; } = "";
    public string OutputDigest { get; init; } = "";
    public string Path { get; init; } = "";
}

/// <summary>task-package-result-list 的 nf-task-result-list/1。InvalidCount 取原始数组长度（含非对象项）。</summary>
public sealed record OfflineTaskPackageResultListView
{
    public string Count { get; init; } = "";
    public int InvalidCount { get; init; }
    public string ListDigest { get; init; } = "";
    public IReadOnlyList<OfflineTaskPackageResultEntryView> Results { get; init; } = Array.Empty<OfflineTaskPackageResultEntryView>();
    public IReadOnlyList<OfflineTaskPackageIssueView> Invalid { get; init; } = Array.Empty<OfflineTaskPackageIssueView>();
}
