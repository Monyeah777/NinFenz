using System.Text;

namespace NFStudio.App.Core.Domain.WorkspaceBundle;

/// <summary>A-02：旧 WorkspaceBundlePage 的全部展示文案逐字搬运（字段顺序、分隔符、全角标点、结尾换行不变）。
/// I-02：用户可见文案迁入 Strings/{zh-CN,en-US}/Resources.resw，经 CoreUxText 读取；缺件/续跑门禁仍按 complete/ok/status 判断。</summary>
public static class WorkspaceBundleText
{
    public static string MissingLine(WorkspaceBundleMissingView m)
        => "[MISSING] kind=" + m.Kind + " ref=" + m.Ref + " slot=" + m.Slot +
           " reason=" + m.Reason + " needed_by=" + m.NeededBy;

    public static string MissingListLabel(int count)
        => CoreUxText.Format("UxCode_WorkspaceBundle_MissingListLabelFormat", count);

    public static string ExportSummary(WorkspaceBundleExportView v)
        => CoreUxText.Format("UxCode_WorkspaceBundle_ExportSummaryFormat",
            v.BundleId, v.ManifestDigest, v.OrderId, v.ZipPath, v.ZipSha256, v.ZipBytes,
            v.FileCount, v.Already, v.CompleteText, v.ReadyForContinue, v.MissingCount,
            v.ExternalRefCount, v.IncludedRolesJson, v.At, v.By);

    public static string ExportContinue(WorkspaceBundleExportView v)
        => v.CompleteTruth
            ? CoreUxText.Get("UxCode_WorkspaceBundle_ExportContinueComplete")
            : CoreUxText.Format("UxCode_WorkspaceBundle_ExportContinueIncompleteFormat", v.MissingCount);

    /// <summary>旧 OnShow 的 StringBuilder 文本（AppendLine 换行与末尾换行保留）。</summary>
    public static string Show(WorkspaceBundleShowView v)
    {
        var man = v.Manifest;
        var sb = new StringBuilder();
        sb.AppendLine(CoreUxText.Format("UxCode_WorkspaceBundle_ShowHeaderFormat", v.BundleId, v.Source,
            v.ImportStatus.Length > 0 ? v.ImportStatus : "null"));
        sb.AppendLine("manifest_digest=" + man.ManifestDigest + " · project=" + man.ProjectId + " " + man.ProjectName + " · order=" + man.OrderId);
        foreach (var f in man.Files)
            sb.AppendLine("[" + f.Role + "] " + f.RootPath + " ← " + f.Path + " bytes=" + f.Bytes + " sha256=" + f.Digest);
        foreach (var d in man.Dependencies)
            if (d.Status == "external")
                sb.AppendLine("[EXTERNAL] " + d.Kind + " " + d.Ref + " digest=" + d.Digest + " needed_by=" + d.NeededBy);
        var mcount = man.Missing.RawCount;
        sb.AppendLine("complete=" + (mcount == 0 ? "True" : "False") + " · missing=" + mcount);
        return sb.ToString();
    }

    public static string ShowLabel(int missingItems)
        => CoreUxText.Format("UxCode_WorkspaceBundle_ShowLabelFormat", missingItems);

    public static string Verify(WorkspaceBundleVerifyView v)
    {
        var text = CoreUxText.Format("UxCode_WorkspaceBundle_VerifyFormat",
            v.OkText, v.Source, v.BundleId, v.ManifestDigest, v.RecomputedManifestDigest,
            v.FilesChecked, v.RestoredFilesChecked, v.RestoredOk, v.CompleteText,
            v.ReadyForContinue, v.VerifyDigest);
        foreach (var i in v.Issues)
            text += "\n[ISSUE] " + i.Code + " @ " + i.Path + ": " + i.Message + " · fix: " + i.Fix;
        return text;
    }

    public static string VerifyFailureNote
        => CoreUxText.Get("UxCode_WorkspaceBundle_VerifyFailureNote");

    public static string VerifyLabel(string text) => CoreUxText.Format("UxCode_WorkspaceBundle_VerifyLabelFormat", text);

    public static string ListBundleLine(WorkspaceBundleListEntryView b)
        => b.BundleId + " · project=" + b.ProjectId + " · order=" + b.OrderId +
           " · digest=" + b.ManifestDigest + " · files=" + b.FileCount + " · complete=" + b.Complete +
           " · ready=" + b.ReadyForContinue + " · imported=" + b.Imported + " · import_status=" + b.ImportStatus + " · zip=" + b.ZipPath;

    public static string ListInvalidLine(WorkspaceBundleInvalidView i)
        => "[INVALID] " + i.Path + " · " + i.Code + ": " + i.Message + " · fix: " + i.Fix;

    public static string ListSummary(WorkspaceBundleListView v)
        => CoreUxText.Format("UxCode_WorkspaceBundle_ListSummaryFormat", v.CountText, v.InvalidCount, v.ListDigest);

    public static string ListLabel(int rows)
        => CoreUxText.Format("UxCode_WorkspaceBundle_ListLabelFormat", rows);

    public static string ImportSummary(WorkspaceBundleImportView v)
        => CoreUxText.Format("UxCode_WorkspaceBundle_ImportSummaryFormat",
            v.BundleId, v.Accepted, v.Already, v.Status, v.Complete, v.ReadyForContinue, v.Continuable,
            v.FilesTotal, v.FilesWritten, v.FilesAlready, v.MissingCount, v.ReceiptPath, v.ImportDigest);

    public static string ImportContinue(WorkspaceBundleImportView v)
        => v.Status == "ready"
            ? CoreUxText.Format("UxCode_WorkspaceBundle_ImportContinueReadyFormat", string.Join("\n", v.NextSteps))
            : CoreUxText.Format("UxCode_WorkspaceBundle_ImportContinueIncompleteFormat", v.MissingCount);
}
