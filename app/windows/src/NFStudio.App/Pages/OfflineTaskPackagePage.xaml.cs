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
/// V6-53 CCOS 离线任务包 Studio 页（静态面）：经 OfflineTaskPackageService 调同一核心 op：
/// task-package-export / task-package-inspect / task-package-verify / task-package-list /
/// task-package-run-result / task-package-import-result / task-package-confirm /
/// task-package-result-show / task-package-result-verify / task-package-result-list。
/// 页面展示：包摘要/zip 清单/逐文件校验与 issues；导入结果状态 pending_confirmation vs confirmed；
/// 人工确认（by/reason/confirm 显式；机器不能代确认；确认永久保留）；结果复核与列表。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记。）
/// </summary>
public sealed partial class OfflineTaskPackagePage : Page
{
    public OfflineTaskPackagePage()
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
        RootText.Text = "数据根：" + (AppServices.OfflineTaskPackage?.Root ?? "(未就绪)") +
            " · inspect/verify/list/run-result/result-* 只读零写；export/import-result/confirm 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）" +
            " · import 后 status=pending_confirmation（不是 confirmed）；confirm 必须由人显式给 by（机器/模型/自动身份被拒 NF-OTP-052）；确认永久保留（改签 NF-OTP-047）";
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
        if (e.Key == VirtualKey.Enter) { OnInspect(sender, e); e.Handled = true; }
    }

    private void ShowError(CoreResponse r)
    {
        var msg = Err(r);
        ErrorText.Text = msg;
        FailureReasonText.Text = "失败原因与修复：" + msg;
        AutomationProperties.SetName(FailureReasonText, "失败原因与修复：" + msg);
    }

    private void ClearErrors()
    {
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, "帮助已切换；离线任务包 zip 往返；错包与摘要不符拒收零写；机器结果不能自确认；确认永久保留");
    }

    // ---------------------------------------------------------------- export

    private void OnExport(object sender, RoutedEventArgs e)
    {
        if (AppServices.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.OfflineTaskPackage.Export(TaskIdBox.Text ?? "", CallIdBox.Text ?? "", ExportOutBox.Text ?? "",
            ExportConfirmCheck.IsChecked == true, ExportReasonBox.Text ?? "");
        if (!r.Ok) { ExportResultText.Text = "导出失败（零写或拒绝覆盖）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        ExportResultText.Text = "已导出离线任务包：" + S(c?["package_id"]) +
            " · package_digest=" + S(c?["package_digest"]) +
            " · task_digest=" + S(c?["task_digest"]) + " · context_digest=" + S(c?["context_digest"]) +
            " · profile_digest=" + S(c?["profile_digest"]) +
            " · zip_path=" + S(c?["zip_path"]) + " · zip_sha256=" + S(c?["zip_sha256"]) + " · zip_bytes=" + S(c?["zip_bytes"]) +
            " · files=" + S(c?["file_count"]) + " · inputs=" + S(c?["input_count"]) + " · already=" + S(c?["already"]) +
            " · export_digest=" + S(c?["export_digest"]);
        ClearErrors();
        AutomationProperties.SetName(ExportResultText, ExportResultText.Text);
    }

    // ---------------------------------------------------------------- inspect / verify / list / run-result

    private void OnInspect(object sender, RoutedEventArgs e)
    {
        if (AppServices.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.OfflineTaskPackage.Inspect(ZipPathBox.Text ?? "");
        if (!r.Ok) { VerifyResultText.Text = "检查失败（坏 zip/路径穿越/重名/超限 拒）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        var sum = c?["summary"] as JsonObject;
        VerifyResultText.Text = "检查 ok=true：" + S(sum?["package_id"]) + " · package_digest=" + S(sum?["package_digest"]) +
            " · task_digest=" + S(sum?["task_digest"]) + " · context_digest=" + S(sum?["context_digest"]) +
            " · profile_digest=" + S(sum?["profile_digest"]) + " · file_count=" + S(sum?["file_count"]) +
            " · input_count=" + S(sum?["input_count"]) + " · zip_sha256=" + S(c?["zip_sha256"]) +
            " · inspect_digest=" + S(c?["inspect_digest"]);
        PackageList.Items.Clear();
        if (c?["entries"] is JsonArray arr)
            foreach (var x in arr)
                if (x is JsonObject o)
                    PackageList.Items.Add(S(o?["role"]) + " · " + S(o?["path"]) + " · bytes=" + S(o?["bytes"]));
        ClearErrors();
        AutomationProperties.SetName(VerifyResultText, VerifyResultText.Text);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.OfflineTaskPackage.Verify(ZipPathBox.Text ?? "");
        if (!r.Ok) { VerifyResultText.Text = "复核调用失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        var ok = S(c?["ok"]) == "true";
        var text = "复核 ok=" + S(c?["ok"]) + " · package_digest=" + S(c?["package_digest"]) + " recomputed=" + S(c?["recomputed_package_digest"]) +
            " · task_digest=" + S(c?["task_digest"]) + " recomputed=" + S(c?["recomputed_task_digest"]) +
            " · context_digest=" + S(c?["context_digest"]) + " recomputed=" + S(c?["recomputed_context_digest"]) +
            " · profile_digest=" + S(c?["profile_digest"]) + " recomputed=" + S(c?["recomputed_profile_digest"]) +
            " · files_checked=" + S(c?["files_checked"]) + " · inputs_checked=" + S(c?["inputs_checked"]) +
            " · verify_digest=" + S(c?["verify_digest"]);
        if (!ok && c?["issues"] is JsonArray arr)
            foreach (var x in arr)
                if (x is JsonObject o)
                    text += "\n[ISSUE] " + S(o?["code"]) + " @ " + S(o?["path"]) + "：" + S(o?["message"]) + " · fix=" + S(o?["fix"]);
        VerifyResultText.Text = text;
        if (ok) ClearErrors(); else { ErrorText.Text = "复核未通过（ok=false）：包被改/缺件/摘要不符；拒收"; AutomationProperties.SetName(ErrorText, ErrorText.Text); }
        AutomationProperties.SetName(VerifyResultText, text);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (AppServices.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.OfflineTaskPackage.List();
        if (!r.Ok) { VerifyResultText.Text = "列出离线任务包失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        VerifyResultText.Text = "已存离线任务包 " + S(c?["count"]) + " 个 · invalid=" + ((c?["invalid"] as JsonArray)?.Count ?? 0) +
            " · list_digest=" + S(c?["list_digest"]);
        PackageList.Items.Clear();
        if (c?["packages"] is JsonArray arr)
            foreach (var x in arr)
                if (x is JsonObject o)
                    PackageList.Items.Add(S(o?["package_id"]) + " · digest=" + S(o?["package_digest"]) + " · task=" + S(o?["task_id"]) +
                        " · zip=" + S(o?["zip_path"]) + " · bytes=" + S(o?["zip_bytes"]));
        if (c?["invalid"] is JsonArray inv)
            foreach (var x in inv)
                if (x is JsonObject o)
                    PackageList.Items.Add("[INVALID] " + S(o?["path"]) + " · " + S(o?["code"]) + "：" + S(o?["message"]));
        ClearErrors();
        AutomationProperties.SetName(VerifyResultText, VerifyResultText.Text);
    }

    private void OnRunResult(object sender, RoutedEventArgs e)
    {
        if (AppServices.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.OfflineTaskPackage.RunResult(ZipPathBox.Text ?? "", RunIdBox.Text ?? "");
        if (!r.Ok) { ImportResultText.Text = "run-result 失败（机器结果不产/不写）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        ImportResultText.Text = "机器结果（未写盘、未确认）：id=" + S(c?["id"]) + " · status=" + S(c?["status"]) + " · human_confirm=" + S(c?["human_confirm"]) +
            " · result_digest=" + S(c?["result_digest"]) + " · output_digest=" + S(c?["output_digest"]) +
            " · provider=" + S(c?["provider"]) + " · model=" + S(c?["model"]);
        ImportStatusText.Text = "这是机器结果：status=completed、human_confirm=null；只有显式 confirm 才能变成 confirmed。";
        ClearErrors();
        AutomationProperties.SetName(ImportResultText, ImportResultText.Text);
    }

    // ---------------------------------------------------------------- import-result

    private void OnImportResult(object sender, RoutedEventArgs e)
    {
        if (AppServices.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.OfflineTaskPackage.ImportResult(ZipPathBox.Text ?? "", ResultPathBox.Text ?? "",
            ImportConfirmCheck.IsChecked == true, ImportReasonBox.Text ?? "");
        if (!r.Ok) { ImportResultText.Text = "导回被拒（零写；错包/错摘要/无效输出/机器自确认均拒收）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        var confirmed = S(c?["human_confirmed"]) == "true";
        ImportResultText.Text = "已导回离线任务结果：" + S(c?["result_id"]) + " · accepted=" + S(c?["accepted"]) + " · already=" + S(c?["already"]) +
            " · status=" + S(c?["status"]) + " · human_confirmed=" + S(c?["human_confirmed"]) +
            " · result_digest=" + S(c?["result_digest"]) + " · output_digest=" + S(c?["output_digest"]) +
            " · package_digest=" + S(c?["package_digest"]) + " · task_digest=" + S(c?["task_digest"]) + " · context_digest=" + S(c?["context_digest"]) +
            " · result_path=" + S(c?["result_path"]) + " · import_digest=" + S(c?["import_digest"]);
        ImportStatusText.Text = confirmed
            ? "status=confirmed：已有人工确认记录（confirmed_by=" + S((c?["human_confirm"] as JsonObject)?["confirmed_by"]) + "）；重复 import 不降级。"
            : "status=pending_confirmation：accepted=true 只表示摘要/输出校验通过并保存，尚未人工确认，不能当作 confirmed；请由人显式确认。";
        ClearErrors();
        AutomationProperties.SetName(ImportResultText, ImportResultText.Text);
        AutomationProperties.SetName(ImportStatusText, ImportStatusText.Text);
    }

    // ---------------------------------------------------------------- human confirm

    private void OnConfirm(object sender, RoutedEventArgs e)
    {
        if (AppServices.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.OfflineTaskPackage.Confirm(ResultIdBox.Text ?? "", ConfirmByBox.Text ?? "", ReasonBox.Text ?? "",
            ConfirmCheck.IsChecked == true);
        if (!r.Ok) { HumanConfirmText.Text = "人工确认被拒（零写）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        var hc = c?["human_confirm"] as JsonObject;
        HumanConfirmText.Text = "人工确认 status=" + S(c?["status"]) + " · already=" + S(c?["already"]) +
            " · confirmed_by=" + S(hc?["confirmed_by"]) + " · at=" + S(hc?["at"]) + " · reason=" + S(hc?["reason"]) +
            " · confirm_digest=" + S(hc?["confirm_digest"]) + " · confirmation_path=" + S(c?["confirmation_path"]) +
            " · result_digest=" + S(c?["result_digest"]) + " · receipt_digest=" + S(c?["receipt_digest"]);
        ClearErrors();
        AutomationProperties.SetName(HumanConfirmText, HumanConfirmText.Text);
    }

    // ---------------------------------------------------------------- result read surfaces

    private void OnResultShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.OfflineTaskPackage.ResultShow(ResultIdBox.Text ?? "");
        if (!r.Ok) { ResultVerifyText.Text = "读取结果失败（缺/被改/确认不一致）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        ResultVerifyText.Text = "结果 " + S(c?["id"]) + " · status=" + S(c?["status"]) + " · human_confirm=" + (c?["human_confirm"]?.ToJsonString() ?? "null") +
            " · result_digest=" + S(c?["result_digest"]) + " · output_digest=" + S(c?["output_digest"]) +
            " · provider=" + S(c?["provider"]) + " · model=" + S(c?["model"]);
        ClearErrors();
        AutomationProperties.SetName(ResultVerifyText, ResultVerifyText.Text);
    }

    private void OnResultVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.OfflineTaskPackage.ResultVerify(ResultIdBox.Text ?? "");
        if (!r.Ok) { ResultVerifyText.Text = "结果复核调用失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        var ok = S(c?["ok"]) == "true";
        var text = "结果复核 ok=" + S(c?["ok"]) + " · status=" + S(c?["status"]) + " · human_confirmed=" + S(c?["human_confirmed"]) +
            " · result_digest=" + S(c?["result_digest"]) + " recomputed=" + S(c?["recomputed_result_digest"]) +
            " · output_digest=" + S(c?["output_digest"]) + " recomputed=" + S(c?["recomputed_output_digest"]) +
            " · confirm_digest=" + S(c?["confirm_digest"]) + " recomputed=" + S(c?["recomputed_confirm_digest"]) +
            " · confirmation_path=" + S(c?["confirmation_path"]);
        if (!ok && c?["issues"] is JsonArray arr)
            foreach (var x in arr)
                if (x is JsonObject o)
                    text += "\n[ISSUE] " + S(o?["code"]) + " @ " + S(o?["path"]) + "：" + S(o?["message"]) + " · fix=" + S(o?["fix"]);
        ResultVerifyText.Text = text;
        if (ok) ClearErrors();
        AutomationProperties.SetName(ResultVerifyText, text);
    }

    private void OnResultList(object sender, RoutedEventArgs e)
    {
        if (AppServices.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.OfflineTaskPackage.ResultList();
        if (!r.Ok) { ResultVerifyText.Text = "列出结果失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        ResultVerifyText.Text = "已导入任务结果 " + S(c?["count"]) + " 条 · invalid=" + ((c?["invalid"] as JsonArray)?.Count ?? 0) +
            " · list_digest=" + S(c?["list_digest"]);
        ResultList.Items.Clear();
        if (c?["results"] is JsonArray arr)
            foreach (var x in arr)
                if (x is JsonObject o)
                    ResultList.Items.Add(S(o?["result_id"]) + " · status=" + S(o?["status"]) + " · human_confirmed=" + S(o?["human_confirmed"]) +
                        " · confirmed_by=" + S(o?["confirmed_by"]) + " · package=" + S(o?["package_id"]) + " · output_digest=" + S(o?["output_digest"]) +
                        " · path=" + S(o?["path"]));
        if (c?["invalid"] is JsonArray inv)
            foreach (var x in inv)
                if (x is JsonObject o)
                    ResultList.Items.Add("[INVALID] " + S(o?["path"]) + " · " + S(o?["code"]) + "：" + S(o?["message"]));
        ClearErrors();
        AutomationProperties.SetName(ResultVerifyText, ResultVerifyText.Text);
    }
}
