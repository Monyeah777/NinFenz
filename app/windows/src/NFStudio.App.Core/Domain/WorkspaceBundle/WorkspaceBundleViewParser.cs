using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.WorkspaceBundle;

/// <summary>A-02：WorkspaceBundleService 的 CoreResponse → typed view 的唯一边界。
/// result 不是 JSON 对象时返回 null（页面用空 typed view 走旧空值展示分支）；
/// 字段级容错与旧页 S / as 对象 / is 数组 / 原始 Count 语义一致：缺键或非对象字段为空串。</summary>
public static class WorkspaceBundleViewParser
{
    /// <summary>workspace-bundle-export → typed 导出结果（含 complete 文本与 Truth 双语义）。</summary>
    public static WorkspaceBundleExportView? Export(CoreResponse response)
    {
        var root = WorkspaceBundleJson.Root(response);
        if (root is not { } r) return null;
        return new WorkspaceBundleExportView
        {
            BundleId = WorkspaceBundleJson.Text(r, "bundle_id"),
            ManifestDigest = WorkspaceBundleJson.Text(r, "manifest_digest"),
            OrderId = WorkspaceBundleJson.Text(r, "order_id"),
            ZipPath = WorkspaceBundleJson.Text(r, "zip_path"),
            ZipSha256 = WorkspaceBundleJson.Text(r, "zip_sha256"),
            ZipBytes = WorkspaceBundleJson.Text(r, "zip_bytes"),
            FileCount = WorkspaceBundleJson.Text(r, "file_count"),
            Already = WorkspaceBundleJson.Text(r, "already"),
            CompleteText = WorkspaceBundleJson.Text(r, "complete"),
            CompleteTruth = WorkspaceBundleJson.Truth(r, "complete"),
            ReadyForContinue = WorkspaceBundleJson.Text(r, "ready_for_continue"),
            MissingCount = WorkspaceBundleJson.Text(r, "missing_count"),
            ExternalRefCount = WorkspaceBundleJson.Text(r, "external_ref_count"),
            IncludedRolesJson = WorkspaceBundleJson.Compact(r, "included_roles"),
            At = WorkspaceBundleJson.Text(r, "at"),
            By = WorkspaceBundleJson.Text(r, "by"),
            Missing = ParseMissing(r),
        };
    }

    /// <summary>workspace-bundle-show → typed 视图（manifest 非对象/缺失时按旧页空值行为给空 manifest）。</summary>
    public static WorkspaceBundleShowView? Show(CoreResponse response)
    {
        var root = WorkspaceBundleJson.Root(response);
        if (root is not { } r) return null;
        return new WorkspaceBundleShowView
        {
            BundleId = WorkspaceBundleJson.Text(r, "bundle_id"),
            Source = WorkspaceBundleJson.Text(r, "source"),
            ImportStatus = WorkspaceBundleJson.Text(r, "import_status"),
            Manifest = WorkspaceBundleJson.Object(r, "manifest") is { } m ? ParseManifest(m) : new WorkspaceBundleManifestView(),
        };
    }

    /// <summary>workspace-bundle-verify → typed 复核报告（ok 文本与 Truth 双语义、issues 逐条）。</summary>
    public static WorkspaceBundleVerifyView? Verify(CoreResponse response)
    {
        var root = WorkspaceBundleJson.Root(response);
        if (root is not { } r) return null;
        return new WorkspaceBundleVerifyView
        {
            OkText = WorkspaceBundleJson.Text(r, "ok"),
            OkTruth = WorkspaceBundleJson.Truth(r, "ok"),
            Source = WorkspaceBundleJson.Text(r, "source"),
            BundleId = WorkspaceBundleJson.Text(r, "bundle_id"),
            ManifestDigest = WorkspaceBundleJson.Text(r, "manifest_digest"),
            RecomputedManifestDigest = WorkspaceBundleJson.Text(r, "recomputed_manifest_digest"),
            FilesChecked = WorkspaceBundleJson.Text(r, "files_checked"),
            RestoredFilesChecked = WorkspaceBundleJson.Text(r, "restored_files_checked"),
            RestoredOk = WorkspaceBundleJson.Text(r, "restored_ok"),
            CompleteText = WorkspaceBundleJson.Text(r, "complete"),
            ReadyForContinue = WorkspaceBundleJson.Text(r, "ready_for_continue"),
            VerifyDigest = WorkspaceBundleJson.Text(r, "verify_digest"),
            Issues = WorkspaceBundleJson.ArrayItems(r, "issues").Select(ParseIssue).ToList(),
            Missing = ParseMissing(r),
        };
    }

    /// <summary>workspace-bundle-list → typed 列表（bundles/invalid 保留全部元素；invalid 原始 Count 另存）。</summary>
    public static WorkspaceBundleListView? List(CoreResponse response)
    {
        var root = WorkspaceBundleJson.Root(response);
        if (root is not { } r) return null;
        return new WorkspaceBundleListView
        {
            CountText = WorkspaceBundleJson.Text(r, "count"),
            ListDigest = WorkspaceBundleJson.Text(r, "list_digest"),
            Bundles = WorkspaceBundleJson.ArrayItems(r, "bundles").Select(ParseBundle).ToList(),
            Invalid = WorkspaceBundleJson.ArrayItems(r, "invalid").Select(ParseInvalid).ToList(),
            InvalidCount = WorkspaceBundleJson.ArrayCount(r, "invalid"),
        };
    }

    /// <summary>workspace-bundle-import → typed 导入回执（next_steps 文本逐项；status 原文用于 ready 分支）。</summary>
    public static WorkspaceBundleImportView? Import(CoreResponse response)
    {
        var root = WorkspaceBundleJson.Root(response);
        if (root is not { } r) return null;
        return new WorkspaceBundleImportView
        {
            BundleId = WorkspaceBundleJson.Text(r, "bundle_id"),
            Accepted = WorkspaceBundleJson.Text(r, "accepted"),
            Already = WorkspaceBundleJson.Text(r, "already"),
            Status = WorkspaceBundleJson.Text(r, "status"),
            Complete = WorkspaceBundleJson.Text(r, "complete"),
            ReadyForContinue = WorkspaceBundleJson.Text(r, "ready_for_continue"),
            Continuable = WorkspaceBundleJson.Text(r, "continuable"),
            FilesTotal = WorkspaceBundleJson.Text(r, "files_total"),
            FilesWritten = WorkspaceBundleJson.Text(r, "files_written"),
            FilesAlready = WorkspaceBundleJson.Text(r, "files_already"),
            MissingCount = WorkspaceBundleJson.Text(r, "missing_count"),
            ReceiptPath = WorkspaceBundleJson.Text(r, "receipt_path"),
            ImportDigest = WorkspaceBundleJson.Text(r, "import_digest"),
            Missing = ParseMissing(r),
            NextSteps = WorkspaceBundleJson.ArrayItems(r, "next_steps").Select(x => WorkspaceBundleJson.NodeText(x)).ToList(),
        };
    }

    private static WorkspaceBundleMissingSet ParseMissing(JsonElement parent)
    {
        var value = WorkspaceBundleJson.Property(parent, "missing");
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return new WorkspaceBundleMissingSet();
        return new WorkspaceBundleMissingSet
        {
            Present = true,
            RawCount = value.Value.GetArrayLength(),
            Items = value.Value.EnumerateArray().Select(ParseMissingItem).ToList(),
        };
    }

    private static WorkspaceBundleMissingView ParseMissingItem(JsonElement m) => new()
    {
        Kind = WorkspaceBundleJson.Text(m, "kind"),
        Ref = WorkspaceBundleJson.Text(m, "ref"),
        Slot = WorkspaceBundleJson.Text(m, "slot"),
        Reason = WorkspaceBundleJson.Text(m, "reason"),
        NeededBy = WorkspaceBundleJson.Text(m, "needed_by"),
    };

    private static WorkspaceBundleManifestView ParseManifest(JsonElement m)
    {
        var project = WorkspaceBundleJson.Object(m, "project");
        var order = WorkspaceBundleJson.Object(m, "order");
        return new WorkspaceBundleManifestView
        {
            ManifestDigest = WorkspaceBundleJson.Text(m, "manifest_digest"),
            ProjectId = project is { } p ? WorkspaceBundleJson.Text(p, "id") : "",
            ProjectName = project is { } pn ? WorkspaceBundleJson.Text(pn, "name") : "",
            OrderId = order is { } o ? WorkspaceBundleJson.Text(o, "id") : "",
            Files = WorkspaceBundleJson.ArrayItems(m, "files").Select(ParseFile).ToList(),
            Dependencies = WorkspaceBundleJson.ArrayItems(m, "dependencies").Select(ParseDependency).ToList(),
            Missing = ParseMissing(m),
        };
    }

    private static WorkspaceBundleFileView ParseFile(JsonElement f) => new()
    {
        Role = WorkspaceBundleJson.Text(f, "role"),
        RootPath = WorkspaceBundleJson.Text(f, "root_path"),
        Path = WorkspaceBundleJson.Text(f, "path"),
        Bytes = WorkspaceBundleJson.Text(f, "bytes"),
        Digest = WorkspaceBundleJson.Text(f, "digest"),
    };

    private static WorkspaceBundleDependencyView ParseDependency(JsonElement d) => new()
    {
        Kind = WorkspaceBundleJson.Text(d, "kind"),
        Ref = WorkspaceBundleJson.Text(d, "ref"),
        Status = WorkspaceBundleJson.Text(d, "status"),
        Digest = WorkspaceBundleJson.Text(d, "digest"),
        NeededBy = WorkspaceBundleJson.Text(d, "needed_by"),
    };

    private static WorkspaceBundleVerifyIssueView ParseIssue(JsonElement i) => new()
    {
        Code = WorkspaceBundleJson.Text(i, "code"),
        Path = WorkspaceBundleJson.Text(i, "path"),
        Message = WorkspaceBundleJson.Text(i, "message"),
        Fix = WorkspaceBundleJson.Text(i, "fix"),
    };

    private static WorkspaceBundleInvalidView ParseInvalid(JsonElement i) => new()
    {
        Path = WorkspaceBundleJson.Text(i, "path"),
        Code = WorkspaceBundleJson.Text(i, "code"),
        Message = WorkspaceBundleJson.Text(i, "message"),
        Fix = WorkspaceBundleJson.Text(i, "fix"),
    };

    private static WorkspaceBundleListEntryView ParseBundle(JsonElement b) => new()
    {
        BundleId = WorkspaceBundleJson.Text(b, "bundle_id"),
        ProjectId = WorkspaceBundleJson.Text(b, "project_id"),
        OrderId = WorkspaceBundleJson.Text(b, "order_id"),
        ManifestDigest = WorkspaceBundleJson.Text(b, "manifest_digest"),
        FileCount = WorkspaceBundleJson.Text(b, "file_count"),
        Complete = WorkspaceBundleJson.Text(b, "complete"),
        ReadyForContinue = WorkspaceBundleJson.Text(b, "ready_for_continue"),
        Imported = WorkspaceBundleJson.Text(b, "imported"),
        ImportStatus = WorkspaceBundleJson.Text(b, "import_status"),
        ZipPath = WorkspaceBundleJson.Text(b, "zip_path"),
    };
}
