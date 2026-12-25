using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.OfflineTaskPackage;

/// <summary>A-02：OfflineTaskPackage 的 CoreResponse → typed view 的唯一边界。
/// 顶层 Result 必须为 JSON 对象（否则 null → 页面回退到全空 view，等价旧 S(null) 逐字段空串）；
/// 字段级读取复刻旧页 S / Truth / as 对象 / is 数组 / Count / ToJsonString 的容错语义，不重算任何 digest/状态。
/// 不构造请求、不调用服务、不碰 UI。</summary>
public static class OfflineTaskPackageViewParser
{
    private static T? Read<T>(CoreResponse response, Func<JsonElement, T> parse) where T : class
    {
        if (OfflineTaskPackageText.Root(response) is not { } root) return null;
        try { return parse(root); }
        catch (InvalidOperationException) { return null; }
        catch (NotSupportedException) { return null; }
    }

    /// <summary>task-package-export → nf-offline-task-package-export/1。</summary>
    public static OfflineTaskPackageExportView? Export(CoreResponse response) => Read(response, ParseExport);

    /// <summary>task-package-inspect → nf-offline-task-package-inspect/1。</summary>
    public static OfflineTaskPackageInspectView? Inspect(CoreResponse response) => Read(response, ParseInspect);

    /// <summary>task-package-verify → nf-offline-task-package-verify/1（ok=false 仍是成功报告）。</summary>
    public static OfflineTaskPackageVerifyView? Verify(CoreResponse response) => Read(response, ParseVerify);

    /// <summary>task-package-list → nf-offline-task-package-list/1。</summary>
    public static OfflineTaskPackageListView? List(CoreResponse response) => Read(response, ParseList);

    /// <summary>task-package-run-result → nf-task-result/1（机器结果，未写盘未确认）。</summary>
    public static OfflineTaskPackageRunResultView? RunResult(CoreResponse response) => Read(response, ParseRunResult);

    /// <summary>task-package-import-result → nf-task-result-import/1。</summary>
    public static OfflineTaskPackageImportResultView? ImportResult(CoreResponse response) => Read(response, ParseImportResult);

    /// <summary>task-package-confirm → 人工确认结果。</summary>
    public static OfflineTaskPackageConfirmView? Confirm(CoreResponse response) => Read(response, ParseConfirm);

    /// <summary>task-package-result-show → nf-task-result/1。</summary>
    public static OfflineTaskPackageResultShowView? ResultShow(CoreResponse response) => Read(response, ParseResultShow);

    /// <summary>task-package-result-verify → nf-task-result-verify/1。</summary>
    public static OfflineTaskPackageResultVerifyView? ResultVerify(CoreResponse response) => Read(response, ParseResultVerify);

    /// <summary>task-package-result-list → nf-task-result-list/1。</summary>
    public static OfflineTaskPackageResultListView? ResultList(CoreResponse response) => Read(response, ParseResultList);

    private static OfflineTaskPackageExportView ParseExport(JsonElement r) => new()
    {
        PackageId = OfflineTaskPackageText.Text(r, "package_id"),
        PackageDigest = OfflineTaskPackageText.Text(r, "package_digest"),
        TaskDigest = OfflineTaskPackageText.Text(r, "task_digest"),
        ContextDigest = OfflineTaskPackageText.Text(r, "context_digest"),
        ProfileDigest = OfflineTaskPackageText.Text(r, "profile_digest"),
        ZipPath = OfflineTaskPackageText.Text(r, "zip_path"),
        ZipSha256 = OfflineTaskPackageText.Text(r, "zip_sha256"),
        ZipBytes = OfflineTaskPackageText.Text(r, "zip_bytes"),
        FileCount = OfflineTaskPackageText.Text(r, "file_count"),
        InputCount = OfflineTaskPackageText.Text(r, "input_count"),
        Already = OfflineTaskPackageText.Text(r, "already"),
        ExportDigest = OfflineTaskPackageText.Text(r, "export_digest"),
    };

    private static OfflineTaskPackageSummaryView ParseSummary(JsonElement s) => new()
    {
        PackageId = OfflineTaskPackageText.Text(s, "package_id"),
        PackageDigest = OfflineTaskPackageText.Text(s, "package_digest"),
        TaskDigest = OfflineTaskPackageText.Text(s, "task_digest"),
        ContextDigest = OfflineTaskPackageText.Text(s, "context_digest"),
        ProfileDigest = OfflineTaskPackageText.Text(s, "profile_digest"),
        FileCount = OfflineTaskPackageText.Text(s, "file_count"),
        InputCount = OfflineTaskPackageText.Text(s, "input_count"),
    };

    private static OfflineTaskPackageEntryView ParseEntry(JsonElement e) => new()
    {
        Role = OfflineTaskPackageText.Text(e, "role"),
        Path = OfflineTaskPackageText.Text(e, "path"),
        Bytes = OfflineTaskPackageText.Text(e, "bytes"),
    };

    private static OfflineTaskPackageIssueView ParseIssue(JsonElement i) => new()
    {
        Code = OfflineTaskPackageText.Text(i, "code"),
        Path = OfflineTaskPackageText.Text(i, "path"),
        Message = OfflineTaskPackageText.Text(i, "message"),
        Fix = OfflineTaskPackageText.Text(i, "fix"),
    };

    private static OfflineTaskPackageInspectView ParseInspect(JsonElement r) => new()
    {
        Summary = OfflineTaskPackageText.Object(r, "summary") is { } s ? ParseSummary(s) : null,
        ZipSha256 = OfflineTaskPackageText.Text(r, "zip_sha256"),
        InspectDigest = OfflineTaskPackageText.Text(r, "inspect_digest"),
        Entries = OfflineTaskPackageText.ObjectItems(r, "entries").Select(ParseEntry).ToList(),
    };

    private static OfflineTaskPackageVerifyView ParseVerify(JsonElement r) => new()
    {
        Ok = OfflineTaskPackageText.Text(r, "ok"),
        OkValue = OfflineTaskPackageText.Truth(r, "ok"),
        PackageDigest = OfflineTaskPackageText.Text(r, "package_digest"),
        RecomputedPackageDigest = OfflineTaskPackageText.Text(r, "recomputed_package_digest"),
        TaskDigest = OfflineTaskPackageText.Text(r, "task_digest"),
        RecomputedTaskDigest = OfflineTaskPackageText.Text(r, "recomputed_task_digest"),
        ContextDigest = OfflineTaskPackageText.Text(r, "context_digest"),
        RecomputedContextDigest = OfflineTaskPackageText.Text(r, "recomputed_context_digest"),
        ProfileDigest = OfflineTaskPackageText.Text(r, "profile_digest"),
        RecomputedProfileDigest = OfflineTaskPackageText.Text(r, "recomputed_profile_digest"),
        FilesChecked = OfflineTaskPackageText.Text(r, "files_checked"),
        InputsChecked = OfflineTaskPackageText.Text(r, "inputs_checked"),
        VerifyDigest = OfflineTaskPackageText.Text(r, "verify_digest"),
        Issues = OfflineTaskPackageText.ObjectItems(r, "issues").Select(ParseIssue).ToList(),
    };

    private static OfflineTaskPackagePackageView ParsePackage(JsonElement p) => new()
    {
        PackageId = OfflineTaskPackageText.Text(p, "package_id"),
        PackageDigest = OfflineTaskPackageText.Text(p, "package_digest"),
        TaskId = OfflineTaskPackageText.Text(p, "task_id"),
        ZipPath = OfflineTaskPackageText.Text(p, "zip_path"),
        ZipBytes = OfflineTaskPackageText.Text(p, "zip_bytes"),
    };

    private static OfflineTaskPackageListView ParseList(JsonElement r) => new()
    {
        Count = OfflineTaskPackageText.Text(r, "count"),
        InvalidCount = OfflineTaskPackageText.ArrayCount(r, "invalid"),
        ListDigest = OfflineTaskPackageText.Text(r, "list_digest"),
        Packages = OfflineTaskPackageText.ObjectItems(r, "packages").Select(ParsePackage).ToList(),
        Invalid = OfflineTaskPackageText.ObjectItems(r, "invalid").Select(ParseIssue).ToList(),
    };

    private static OfflineTaskPackageRunResultView ParseRunResult(JsonElement r) => new()
    {
        Id = OfflineTaskPackageText.Text(r, "id"),
        Status = OfflineTaskPackageText.Text(r, "status"),
        HumanConfirm = OfflineTaskPackageText.Text(r, "human_confirm"),
        ResultDigest = OfflineTaskPackageText.Text(r, "result_digest"),
        OutputDigest = OfflineTaskPackageText.Text(r, "output_digest"),
        Provider = OfflineTaskPackageText.Text(r, "provider"),
        Model = OfflineTaskPackageText.Text(r, "model"),
    };

    private static OfflineTaskPackageHumanConfirmView ParseHumanConfirm(JsonElement h) => new()
    {
        ConfirmedBy = OfflineTaskPackageText.Text(h, "confirmed_by"),
        At = OfflineTaskPackageText.Text(h, "at"),
        Reason = OfflineTaskPackageText.Text(h, "reason"),
        ConfirmDigest = OfflineTaskPackageText.Text(h, "confirm_digest"),
    };

    private static OfflineTaskPackageImportResultView ParseImportResult(JsonElement r) => new()
    {
        ResultId = OfflineTaskPackageText.Text(r, "result_id"),
        Accepted = OfflineTaskPackageText.Text(r, "accepted"),
        Already = OfflineTaskPackageText.Text(r, "already"),
        Status = OfflineTaskPackageText.Text(r, "status"),
        HumanConfirmed = OfflineTaskPackageText.Text(r, "human_confirmed"),
        HumanConfirmedValue = OfflineTaskPackageText.Truth(r, "human_confirmed"),
        ResultDigest = OfflineTaskPackageText.Text(r, "result_digest"),
        OutputDigest = OfflineTaskPackageText.Text(r, "output_digest"),
        PackageDigest = OfflineTaskPackageText.Text(r, "package_digest"),
        TaskDigest = OfflineTaskPackageText.Text(r, "task_digest"),
        ContextDigest = OfflineTaskPackageText.Text(r, "context_digest"),
        ResultPath = OfflineTaskPackageText.Text(r, "result_path"),
        ImportDigest = OfflineTaskPackageText.Text(r, "import_digest"),
        HumanConfirm = OfflineTaskPackageText.Object(r, "human_confirm") is { } hc ? ParseHumanConfirm(hc) : null,
    };

    private static OfflineTaskPackageConfirmView ParseConfirm(JsonElement r) => new()
    {
        Status = OfflineTaskPackageText.Text(r, "status"),
        Already = OfflineTaskPackageText.Text(r, "already"),
        HumanConfirm = OfflineTaskPackageText.Object(r, "human_confirm") is { } hc ? ParseHumanConfirm(hc) : null,
        ConfirmationPath = OfflineTaskPackageText.Text(r, "confirmation_path"),
        ResultDigest = OfflineTaskPackageText.Text(r, "result_digest"),
        ReceiptDigest = OfflineTaskPackageText.Text(r, "receipt_digest"),
    };

    private static OfflineTaskPackageResultShowView ParseResultShow(JsonElement r) => new()
    {
        Id = OfflineTaskPackageText.Text(r, "id"),
        Status = OfflineTaskPackageText.Text(r, "status"),
        HumanConfirmJson = OfflineTaskPackageText.CompactOr(r, "human_confirm", "null"),
        ResultDigest = OfflineTaskPackageText.Text(r, "result_digest"),
        OutputDigest = OfflineTaskPackageText.Text(r, "output_digest"),
        Provider = OfflineTaskPackageText.Text(r, "provider"),
        Model = OfflineTaskPackageText.Text(r, "model"),
    };

    private static OfflineTaskPackageResultVerifyView ParseResultVerify(JsonElement r) => new()
    {
        Ok = OfflineTaskPackageText.Text(r, "ok"),
        OkValue = OfflineTaskPackageText.Truth(r, "ok"),
        Status = OfflineTaskPackageText.Text(r, "status"),
        HumanConfirmed = OfflineTaskPackageText.Text(r, "human_confirmed"),
        ResultDigest = OfflineTaskPackageText.Text(r, "result_digest"),
        RecomputedResultDigest = OfflineTaskPackageText.Text(r, "recomputed_result_digest"),
        OutputDigest = OfflineTaskPackageText.Text(r, "output_digest"),
        RecomputedOutputDigest = OfflineTaskPackageText.Text(r, "recomputed_output_digest"),
        ConfirmDigest = OfflineTaskPackageText.Text(r, "confirm_digest"),
        RecomputedConfirmDigest = OfflineTaskPackageText.Text(r, "recomputed_confirm_digest"),
        ConfirmationPath = OfflineTaskPackageText.Text(r, "confirmation_path"),
        Issues = OfflineTaskPackageText.ObjectItems(r, "issues").Select(ParseIssue).ToList(),
    };

    private static OfflineTaskPackageResultEntryView ParseResultEntry(JsonElement e) => new()
    {
        ResultId = OfflineTaskPackageText.Text(e, "result_id"),
        Status = OfflineTaskPackageText.Text(e, "status"),
        HumanConfirmed = OfflineTaskPackageText.Text(e, "human_confirmed"),
        ConfirmedBy = OfflineTaskPackageText.Text(e, "confirmed_by"),
        PackageId = OfflineTaskPackageText.Text(e, "package_id"),
        OutputDigest = OfflineTaskPackageText.Text(e, "output_digest"),
        Path = OfflineTaskPackageText.Text(e, "path"),
    };

    private static OfflineTaskPackageResultListView ParseResultList(JsonElement r) => new()
    {
        Count = OfflineTaskPackageText.Text(r, "count"),
        InvalidCount = OfflineTaskPackageText.ArrayCount(r, "invalid"),
        ListDigest = OfflineTaskPackageText.Text(r, "list_digest"),
        Results = OfflineTaskPackageText.ObjectItems(r, "results").Select(ParseResultEntry).ToList(),
        Invalid = OfflineTaskPackageText.ObjectItems(r, "invalid").Select(ParseIssue).ToList(),
    };
}
