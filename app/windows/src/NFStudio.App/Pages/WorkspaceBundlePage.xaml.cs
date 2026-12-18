using System;
using System.Linq;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-59 工作区可携带包 Studio 页（静态面）：经 WorkspaceBundleService 调同一核心 op：
/// workspace-bundle-export / workspace-bundle-import / workspace-bundle-verify /
/// workspace-bundle-show / workspace-bundle-list。
/// 页面展示：导出 bundle_id/manifest_digest/zip 摘要/角色计数；缺件列表（kind/ref/slot/reason/needed_by）；
/// 复核 ok/issues；导入 status=ready|incomplete、ready_for_continue、files_written/already、receipt_path；
/// incomplete 明确显示“未就绪/不可续跑”，ready 才显示既有 rebuild verify / impact analyze 续跑命令（只显示，不自动执行）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记。）
/// </summary>
public sealed partial class WorkspaceBundlePage : Page
{
    public WorkspaceBundlePage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; }
        catch { return n.ToJsonString(); }
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") +
        " · 修复：" + (r.Error?.Fix ?? "检查输入与数据根") +
        (string.IsNullOrWhiteSpace(r.Error?.Path) ? "" : " · path=" + r.Error!.Path);

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.WorkspaceBundles?.Root ?? "(未就绪)") +
            " · show/verify/list 只读零写；export/import 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）" +
            " · 只带锚定生产单的依赖闭包（生产单/做法/输入/run/锁/绑定历史报告），不带无关项目数据" +
            " · missing 非空 → status=incomplete、ready_for_continue=false，不声称可续跑；完整包导入 ready 后可用既有 rebuild verify / impact analyze 继续。";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnZipKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnShow(sender, e); e.Handled = true; }
    }

    private void ShowError(CoreResponse r)
    {
        var msg = Err(r);
        ErrorText.Text = msg;
        FailureReasonText.Text = "失败原因与修复：" + msg;
        FailureReasonText.Visibility = Visibility.Visible;
        AutomationProperties.SetName(FailureReasonText, "失败原因与修复：" + msg);
    }

    private void ClearErrors()
    {
        ErrorText.Text = "";
        FailureReasonText.Text = "";
        FailureReasonText.Visibility = Visibility.Collapsed;
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, "帮助已切换；可携带范围与缺件不 ready 规则：域包 external 不复制；全投影闭包未做；URL 不抓取列 missing；缺件 incomplete 不可续跑");
    }

    private void OnClear(object sender, RoutedEventArgs e)
    {
        ExportResultText.Text = ""; VerifyResultText.Text = ""; ImportResultText.Text = ""; ContinueText.Text = "";
        MissingList.Items.Clear(); BundleList.Items.Clear();
        ClearErrors();
    }

    private void FillMissing(JsonArray? missing)
    {
        MissingList.Items.Clear();
        if (missing is null) return;
        foreach (var m in missing)
        {
            var line = "[MISSING] kind=" + S(m?["kind"]) + " ref=" + S(m?["ref"]) + " slot=" + S(m?["slot"]) +
                       " reason=" + S(m?["reason"]) + " needed_by=" + S(m?["needed_by"]);
            MissingList.Items.Add(line);
        }
        AutomationProperties.SetName(MissingList, "缺件列表，共 " + MissingList.Items.Count + " 项；缺件时不声称 ready 或可续跑");
    }

    // ---------------------------------------------------------------- export

    private void OnExport(object sender, RoutedEventArgs e)
    {
        if (AppServices.WorkspaceBundles is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.WorkspaceBundles.Export(OrderIdBox.Text ?? "", ExportOutBox.Text ?? "",
            ProjectIdBox.Text ?? "", ProjectNameBox.Text ?? "", ExportConfirmCheck.IsChecked == true, ExportReasonBox.Text ?? "");
        if (!r.Ok) { ExportResultText.Text = "导出失败（零写或拒绝覆盖）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        ExportResultText.Text = "工作区包：" + S(c?["bundle_id"]) +
            " · manifest_digest=" + S(c?["manifest_digest"]) + " · order=" + S(c?["order_id"]) +
            " · zip=" + S(c?["zip_path"]) + " · zip_sha256=" + S(c?["zip_sha256"]) + " · bytes=" + S(c?["zip_bytes"]) +
            " · files=" + S(c?["file_count"]) + " · already=" + S(c?["already"]) +
            " · complete=" + S(c?["complete"]) + " · ready_for_continue=" + S(c?["ready_for_continue"]) +
            " · missing=" + S(c?["missing_count"]) + " · external_refs=" + S(c?["external_ref_count"]) +
            " · included_roles=" + (c?["included_roles"]?.ToJsonString() ?? "") +
            " · at=" + S(c?["at"]) + " · by=" + S(c?["by"]);
        FillMissing(c?["missing"] as JsonArray);
        ContinueText.Text = S(c?["complete"]) == "True"
            ? "完整包：可携带此 zip 到另一 root 导入；导入 ready 后可用既有 nf rebuild verify / nf impact analyze 继续。"
            : "包不完整（missing=" + S(c?["missing_count"]) + "）：导入后 status=incomplete、ready_for_continue=false——不可声称可续跑；按缺件列表补件后重新导出。";
        ClearErrors();
        AutomationProperties.SetName(ExportResultText, ExportResultText.Text);
    }

    // ---------------------------------------------------------------- show / verify / list

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.WorkspaceBundles is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var zip = (ZipPathBox.Text ?? "").Trim();
        var bid = (BundleIdBox.Text ?? "").Trim();
        if (zip.Length == 0 && bid.Length == 0) { ErrorText.Text = "需要 zip 路径或已存 bundle_id（wsb_…）"; return; }
        var r = zip.Length > 0 ? AppServices.WorkspaceBundles.ShowZip(zip) : AppServices.WorkspaceBundles.ShowImported(bid);
        if (!r.Ok) { VerifyResultText.Text = "查看失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        var man = c?["manifest"];
        var sb = new System.Text.StringBuilder();
        sb.AppendLine("包 " + S(c?["bundle_id"]) + " · source=" + S(c?["source"]) + " · import_status=" + (S(c?["import_status"]) is var st && st.Length > 0 ? st : "null"));
        sb.AppendLine("manifest_digest=" + S(man?["manifest_digest"]) + " · project=" + S(man?["project"]?["id"]) + " " + S(man?["project"]?["name"]) + " · order=" + S(man?["order"]?["id"]));
        foreach (var f in (man?["files"] as JsonArray) ?? new JsonArray())
        {
            sb.AppendLine("[" + S(f?["role"]) + "] " + S(f?["root_path"]) + " ← " + S(f?["path"]) + " bytes=" + S(f?["bytes"]) + " sha256=" + S(f?["digest"]));
        }
        foreach (var d in (man?["dependencies"] as JsonArray) ?? new JsonArray())
        {
            if (S(d?["status"]) == "external")
                sb.AppendLine("[EXTERNAL] " + S(d?["kind"]) + " " + S(d?["ref"]) + " digest=" + S(d?["digest"]) + " needed_by=" + S(d?["needed_by"]));
        }
        var mcount = (man?["missing"] as JsonArray)?.Count ?? 0;
        sb.AppendLine("complete=" + (mcount == 0 ? "True" : "False") + " · missing=" + mcount);
        VerifyResultText.Text = sb.ToString();
        FillMissing(man?["missing"] as JsonArray);
        ClearErrors();
        AutomationProperties.SetName(VerifyResultText, "已显示工作区包 manifest 与文件摘要；missing=" + MissingList.Items.Count);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.WorkspaceBundles is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var zip = (ZipPathBox.Text ?? "").Trim();
        var bid = (BundleIdBox.Text ?? "").Trim();
        if (zip.Length == 0 && bid.Length == 0) { ErrorText.Text = "需要 zip 路径或已存 bundle_id（wsb_…）"; return; }
        var r = zip.Length > 0 ? AppServices.WorkspaceBundles.VerifyZip(zip) : AppServices.WorkspaceBundles.VerifyImported(bid);
        if (!r.Ok) { VerifyResultText.Text = "复核调用失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        var text = "复核 ok=" + S(c?["ok"]) + " · source=" + S(c?["source"]) + " · bundle_id=" + S(c?["bundle_id"]) +
                   " · manifest_digest=" + S(c?["manifest_digest"]) + " recomputed=" + S(c?["recomputed_manifest_digest"]) +
                   " · files_checked=" + S(c?["files_checked"]) + " · restored_files_checked=" + S(c?["restored_files_checked"]) +
                   " · restored_ok=" + S(c?["restored_ok"]) + " · complete=" + S(c?["complete"]) +
                   " · ready_for_continue=" + S(c?["ready_for_continue"]) + " · verify_digest=" + S(c?["verify_digest"]);
        foreach (var i in (c?["issues"] as JsonArray) ?? new JsonArray())
        {
            text += "\n[ISSUE] " + S(i?["code"]) + " @ " + S(i?["path"]) + ": " + S(i?["message"]) + " · fix: " + S(i?["fix"]);
        }
        VerifyResultText.Text = text;
        FillMissing(c?["missing"] as JsonArray);
        if (S(c?["ok"]) != "True") { ErrorText.Text = "复核 ok=false：包/恢复文件被改或缺件，见 issues（NF-WSB-014/019）"; }
        else ClearErrors();
        AutomationProperties.SetName(VerifyResultText, "复核结果：" + text);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (AppServices.WorkspaceBundles is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.WorkspaceBundles.List();
        if (!r.Ok) { VerifyResultText.Text = "列表失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        BundleList.Items.Clear();
        foreach (var b in (c?["bundles"] as JsonArray) ?? new JsonArray())
        {
            BundleList.Items.Add(S(b?["bundle_id"]) + " · project=" + S(b?["project_id"]) + " · order=" + S(b?["order_id"]) +
                " · digest=" + S(b?["manifest_digest"]) + " · files=" + S(b?["file_count"]) + " · complete=" + S(b?["complete"]) +
                " · ready=" + S(b?["ready_for_continue"]) + " · imported=" + S(b?["imported"]) + " · import_status=" + S(b?["import_status"]) + " · zip=" + S(b?["zip_path"]));
        }
        foreach (var i in (c?["invalid"] as JsonArray) ?? new JsonArray())
        {
            BundleList.Items.Add("[INVALID] " + S(i?["path"]) + " · " + S(i?["code"]) + ": " + S(i?["message"]) + " · fix: " + S(i?["fix"]));
        }
        VerifyResultText.Text = "已存工作区包 " + S(c?["count"]) + " 个 · invalid=" + ((c?["invalid"] as JsonArray)?.Count ?? 0) + " · list_digest=" + S(c?["list_digest"]);
        ClearErrors();
        AutomationProperties.SetName(BundleList, "已存工作区包列表，共 " + BundleList.Items.Count + " 行（含 invalid）");
    }

    // ---------------------------------------------------------------- import / continue

    private void OnImport(object sender, RoutedEventArgs e)
    {
        if (AppServices.WorkspaceBundles is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.WorkspaceBundles.Import(ImportZipBox.Text ?? "", ImportConfirmCheck.IsChecked == true, ImportReasonBox.Text ?? "");
        if (!r.Ok) { ImportResultText.Text = "导入失败（拒收零写或冲突）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        ImportResultText.Text = "已导入 " + S(c?["bundle_id"]) + " · accepted=" + S(c?["accepted"]) + " · already=" + S(c?["already"]) +
            " · status=" + S(c?["status"]) + " · complete=" + S(c?["complete"]) + " · ready_for_continue=" + S(c?["ready_for_continue"]) +
            " · continuable=" + S(c?["continuable"]) + " · files_total=" + S(c?["files_total"]) + " · written=" + S(c?["files_written"]) +
            " · already_files=" + S(c?["files_already"]) + " · missing=" + S(c?["missing_count"]) + " · receipt=" + S(c?["receipt_path"]) +
            " · import_digest=" + S(c?["import_digest"]);
        FillMissing(c?["missing"] as JsonArray);
        if (S(c?["status"]) == "ready")
        {
            ContinueText.Text = "已就绪（status=ready，可续跑/重建）。在目标 root 运行既有命令：\n" +
                (c?["next_steps"] is JsonArray ns ? string.Join("\n", ns.Select(x => S(x))) : "");
        }
        else
        {
            ContinueText.Text = "未就绪（status=incomplete，ready_for_continue=false，不可续跑）：missing=" + S(c?["missing_count"]) +
                " 项，见缺件列表；按 kind/ref/reason/needed_by 补件后重新导出完整包再导入。";
        }
        ClearErrors();
        AutomationProperties.SetName(ImportResultText, ImportResultText.Text);
        AutomationProperties.SetName(ContinueText, ContinueText.Text);
    }
}
