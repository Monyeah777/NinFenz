using System.Text;

namespace NFStudio.App.Core.Domain.WorkspaceBundle;

/// <summary>A-02：旧 WorkspaceBundlePage 的全部展示文案逐字搬运（字段顺序、分隔符、全角标点、结尾换行不变）。
/// 页面只做控件赋值与读屏名设置；缺件/续跑门禁文案仍按旧页的 complete/ok/status 原文判断。</summary>
public static class WorkspaceBundleText
{
    public static string MissingLine(WorkspaceBundleMissingView m)
        => "[MISSING] kind=" + m.Kind + " ref=" + m.Ref + " slot=" + m.Slot +
           " reason=" + m.Reason + " needed_by=" + m.NeededBy;

    public static string MissingListLabel(int count)
        => "缺件列表，共 " + count + " 项；缺件时不声称 ready 或可续跑";

    public static string ExportSummary(WorkspaceBundleExportView v)
        => "工作区包：" + v.BundleId +
           " · manifest_digest=" + v.ManifestDigest + " · order=" + v.OrderId +
           " · zip=" + v.ZipPath + " · zip_sha256=" + v.ZipSha256 + " · bytes=" + v.ZipBytes +
           " · files=" + v.FileCount + " · already=" + v.Already +
           " · complete=" + v.CompleteText + " · ready_for_continue=" + v.ReadyForContinue +
           " · missing=" + v.MissingCount + " · external_refs=" + v.ExternalRefCount +
           " · included_roles=" + v.IncludedRolesJson +
           " · at=" + v.At + " · by=" + v.By;

    public static string ExportContinue(WorkspaceBundleExportView v)
        => v.CompleteTruth
            ? "完整包：可携带此 zip 到另一 root 导入；导入 ready 后可用既有 nf rebuild verify / nf impact analyze 继续。"
            : "包不完整（missing=" + v.MissingCount + "）：导入后 status=incomplete、ready_for_continue=false——不可声称可续跑；按缺件列表补件后重新导出。";

    /// <summary>旧 OnShow 的 StringBuilder 文本（AppendLine 换行与末尾换行保留）。</summary>
    public static string Show(WorkspaceBundleShowView v)
    {
        var man = v.Manifest;
        var sb = new StringBuilder();
        sb.AppendLine("包 " + v.BundleId + " · source=" + v.Source + " · import_status=" + (v.ImportStatus.Length > 0 ? v.ImportStatus : "null"));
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
        => "已显示工作区包 manifest 与文件摘要；missing=" + missingItems;

    public static string Verify(WorkspaceBundleVerifyView v)
    {
        var text = "复核 ok=" + v.OkText + " · source=" + v.Source + " · bundle_id=" + v.BundleId +
                   " · manifest_digest=" + v.ManifestDigest + " recomputed=" + v.RecomputedManifestDigest +
                   " · files_checked=" + v.FilesChecked + " · restored_files_checked=" + v.RestoredFilesChecked +
                   " · restored_ok=" + v.RestoredOk + " · complete=" + v.CompleteText +
                   " · ready_for_continue=" + v.ReadyForContinue + " · verify_digest=" + v.VerifyDigest;
        foreach (var i in v.Issues)
            text += "\n[ISSUE] " + i.Code + " @ " + i.Path + ": " + i.Message + " · fix: " + i.Fix;
        return text;
    }

    public static string VerifyFailureNote
        => "复核 ok=false：包/恢复文件被改或缺件，见 issues（NF-WSB-014/019）";

    public static string VerifyLabel(string text) => "复核结果：" + text;

    public static string ListBundleLine(WorkspaceBundleListEntryView b)
        => b.BundleId + " · project=" + b.ProjectId + " · order=" + b.OrderId +
           " · digest=" + b.ManifestDigest + " · files=" + b.FileCount + " · complete=" + b.Complete +
           " · ready=" + b.ReadyForContinue + " · imported=" + b.Imported + " · import_status=" + b.ImportStatus + " · zip=" + b.ZipPath;

    public static string ListInvalidLine(WorkspaceBundleInvalidView i)
        => "[INVALID] " + i.Path + " · " + i.Code + ": " + i.Message + " · fix: " + i.Fix;

    public static string ListSummary(WorkspaceBundleListView v)
        => "已存工作区包 " + v.CountText + " 个 · invalid=" + v.InvalidCount + " · list_digest=" + v.ListDigest;

    public static string ListLabel(int rows)
        => "已存工作区包列表，共 " + rows + " 行（含 invalid）";

    public static string ImportSummary(WorkspaceBundleImportView v)
        => "已导入 " + v.BundleId + " · accepted=" + v.Accepted + " · already=" + v.Already +
           " · status=" + v.Status + " · complete=" + v.Complete + " · ready_for_continue=" + v.ReadyForContinue +
           " · continuable=" + v.Continuable + " · files_total=" + v.FilesTotal + " · written=" + v.FilesWritten +
           " · already_files=" + v.FilesAlready + " · missing=" + v.MissingCount + " · receipt=" + v.ReceiptPath +
           " · import_digest=" + v.ImportDigest;

    public static string ImportContinue(WorkspaceBundleImportView v)
        => v.Status == "ready"
            ? "已就绪（status=ready，可续跑/重建）。在目标 root 运行既有命令：\n" + string.Join("\n", v.NextSteps)
            : "未就绪（status=incomplete，ready_for_continue=false，不可续跑）：missing=" + v.MissingCount +
              " 项，见缺件列表；按 kind/ref/reason/needed_by 补件后重新导出完整包再导入。";
}
