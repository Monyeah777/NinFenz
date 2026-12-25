using System;
using System.Linq;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.OfflineTaskPackage;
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
/// A-02：读面经 Domain/OfflineTaskPackage 的 typed view / parser / ViewModel；页面不接触 JSON 节点。
/// </summary>
public sealed partial class OfflineTaskPackagePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly OfflineTaskPackagePageViewModel _vm = new();
    public OfflineTaskPackagePage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.OfflineTaskPackage?.Root ?? "(未就绪)") +
            " · inspect/verify/list/run-result/result-* 只读零写；export/import-result/confirm 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）" +
            " · import 后 status=pending_confirmation（不是 confirmed）；confirm 必须由人显式给 by（机器/模型/自动身份被拒 NF-OTP-052）；确认永久保留（改签 NF-OTP-047）";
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
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.OfflineTaskPackage.Export(TaskIdBox.Text ?? "", CallIdBox.Text ?? "", ExportOutBox.Text ?? "",
            ExportConfirmCheck.IsChecked == true, ExportReasonBox.Text ?? "");
        if (!r.Ok) { ExportResultText.Text = "导出失败（零写或拒绝覆盖）：" + Err(r); ShowError(r); return; }
        var exp = OfflineTaskPackageViewParser.Export(r) ?? new OfflineTaskPackageExportView();
        _vm.AcceptExport(exp);
        ExportResultText.Text = "已导出离线任务包：" + exp.PackageId +
            " · package_digest=" + exp.PackageDigest +
            " · task_digest=" + exp.TaskDigest + " · context_digest=" + exp.ContextDigest +
            " · profile_digest=" + exp.ProfileDigest +
            " · zip_path=" + exp.ZipPath + " · zip_sha256=" + exp.ZipSha256 + " · zip_bytes=" + exp.ZipBytes +
            " · files=" + exp.FileCount + " · inputs=" + exp.InputCount + " · already=" + exp.Already +
            " · export_digest=" + exp.ExportDigest;
        ClearErrors();
        AutomationProperties.SetName(ExportResultText, ExportResultText.Text);
    }

    // ---------------------------------------------------------------- inspect / verify / list / run-result

    private void OnInspect(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.OfflineTaskPackage.Inspect(ZipPathBox.Text ?? "");
        if (!r.Ok) { VerifyResultText.Text = "检查失败（坏 zip/路径穿越/重名/超限 拒）：" + Err(r); ShowError(r); return; }
        var ins = OfflineTaskPackageViewParser.Inspect(r) ?? new OfflineTaskPackageInspectView();
        _vm.AcceptInspect(ins);
        var sum = ins.Summary;
        VerifyResultText.Text = "检查 ok=true：" + (sum?.PackageId ?? "") + " · package_digest=" + (sum?.PackageDigest ?? "") +
            " · task_digest=" + (sum?.TaskDigest ?? "") + " · context_digest=" + (sum?.ContextDigest ?? "") +
            " · profile_digest=" + (sum?.ProfileDigest ?? "") + " · file_count=" + (sum?.FileCount ?? "") +
            " · input_count=" + (sum?.InputCount ?? "") + " · zip_sha256=" + ins.ZipSha256 +
            " · inspect_digest=" + ins.InspectDigest;
        PackageList.Items.Clear();
        foreach (var entry in ins.Entries)
            PackageList.Items.Add(entry.Role + " · " + entry.Path + " · bytes=" + entry.Bytes);
        ClearErrors();
        AutomationProperties.SetName(VerifyResultText, VerifyResultText.Text);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.OfflineTaskPackage.Verify(ZipPathBox.Text ?? "");
        if (!r.Ok) { VerifyResultText.Text = "复核调用失败：" + Err(r); ShowError(r); return; }
        var ver = OfflineTaskPackageViewParser.Verify(r) ?? new OfflineTaskPackageVerifyView();
        _vm.AcceptVerify(ver);
        var ok = ver.OkValue;
        var text = "复核 ok=" + ver.Ok + " · package_digest=" + ver.PackageDigest + " recomputed=" + ver.RecomputedPackageDigest +
            " · task_digest=" + ver.TaskDigest + " recomputed=" + ver.RecomputedTaskDigest +
            " · context_digest=" + ver.ContextDigest + " recomputed=" + ver.RecomputedContextDigest +
            " · profile_digest=" + ver.ProfileDigest + " recomputed=" + ver.RecomputedProfileDigest +
            " · files_checked=" + ver.FilesChecked + " · inputs_checked=" + ver.InputsChecked +
            " · verify_digest=" + ver.VerifyDigest;
        if (!ok)
            foreach (var issue in ver.Issues)
                text += "\n[ISSUE] " + issue.Code + " @ " + issue.Path + "：" + issue.Message + " · fix=" + issue.Fix;
        VerifyResultText.Text = text;
        if (ok) ClearErrors(); else { ErrorText.Text = "复核未通过（ok=false）：包被改/缺件/摘要不符；拒收"; AutomationProperties.SetName(ErrorText, ErrorText.Text); }
        AutomationProperties.SetName(VerifyResultText, text);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.OfflineTaskPackage.List();
        if (!r.Ok) { VerifyResultText.Text = "列出离线任务包失败：" + Err(r); ShowError(r); return; }
        var list = OfflineTaskPackageViewParser.List(r) ?? new OfflineTaskPackageListView();
        _vm.AcceptList(list);
        VerifyResultText.Text = "已存离线任务包 " + list.Count + " 个 · invalid=" + list.InvalidCount +
            " · list_digest=" + list.ListDigest;
        PackageList.Items.Clear();
        foreach (var package in list.Packages)
            PackageList.Items.Add(package.PackageId + " · digest=" + package.PackageDigest + " · task=" + package.TaskId +
                " · zip=" + package.ZipPath + " · bytes=" + package.ZipBytes);
        foreach (var inv in list.Invalid)
            PackageList.Items.Add("[INVALID] " + inv.Path + " · " + inv.Code + "：" + inv.Message);
        ClearErrors();
        AutomationProperties.SetName(VerifyResultText, VerifyResultText.Text);
    }

    private void OnRunResult(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.OfflineTaskPackage.RunResult(ZipPathBox.Text ?? "", RunIdBox.Text ?? "");
        if (!r.Ok) { ImportResultText.Text = "run-result 失败（机器结果不产/不写）：" + Err(r); ShowError(r); return; }
        var rr = OfflineTaskPackageViewParser.RunResult(r) ?? new OfflineTaskPackageRunResultView();
        _vm.AcceptRunResult(rr);
        ImportResultText.Text = "机器结果（未写盘、未确认）：id=" + rr.Id + " · status=" + rr.Status + " · human_confirm=" + rr.HumanConfirm +
            " · result_digest=" + rr.ResultDigest + " · output_digest=" + rr.OutputDigest +
            " · provider=" + rr.Provider + " · model=" + rr.Model;
        ImportStatusText.Text = "这是机器结果：status=completed、human_confirm=null；只有显式 confirm 才能变成 confirmed。";
        ClearErrors();
        AutomationProperties.SetName(ImportResultText, ImportResultText.Text);
    }

    // ---------------------------------------------------------------- import-result

    private void OnImportResult(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.OfflineTaskPackage.ImportResult(ZipPathBox.Text ?? "", ResultPathBox.Text ?? "",
            ImportConfirmCheck.IsChecked == true, ImportReasonBox.Text ?? "");
        if (!r.Ok) { ImportResultText.Text = "导回被拒（零写；错包/错摘要/无效输出/机器自确认均拒收）：" + Err(r); ShowError(r); return; }
        var imp = OfflineTaskPackageViewParser.ImportResult(r) ?? new OfflineTaskPackageImportResultView();
        _vm.AcceptImportResult(imp);
        var confirmed = imp.HumanConfirmedValue;
        ImportResultText.Text = "已导回离线任务结果：" + imp.ResultId + " · accepted=" + imp.Accepted + " · already=" + imp.Already +
            " · status=" + imp.Status + " · human_confirmed=" + imp.HumanConfirmed +
            " · result_digest=" + imp.ResultDigest + " · output_digest=" + imp.OutputDigest +
            " · package_digest=" + imp.PackageDigest + " · task_digest=" + imp.TaskDigest + " · context_digest=" + imp.ContextDigest +
            " · result_path=" + imp.ResultPath + " · import_digest=" + imp.ImportDigest;
        ImportStatusText.Text = confirmed
            ? "status=confirmed：已有人工确认记录（confirmed_by=" + (imp.HumanConfirm?.ConfirmedBy ?? "") + "）；重复 import 不降级。"
            : "status=pending_confirmation：accepted=true 只表示摘要/输出校验通过并保存，尚未人工确认，不能当作 confirmed；请由人显式确认。";
        ClearErrors();
        AutomationProperties.SetName(ImportResultText, ImportResultText.Text);
        AutomationProperties.SetName(ImportStatusText, ImportStatusText.Text);
    }

    // ---------------------------------------------------------------- human confirm

    private void OnConfirm(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.OfflineTaskPackage.Confirm(ResultIdBox.Text ?? "", ConfirmByBox.Text ?? "", ReasonBox.Text ?? "",
            ConfirmCheck.IsChecked == true);
        if (!r.Ok) { HumanConfirmText.Text = "人工确认被拒（零写）：" + Err(r); ShowError(r); return; }
        var cf = OfflineTaskPackageViewParser.Confirm(r) ?? new OfflineTaskPackageConfirmView();
        _vm.AcceptConfirm(cf);
        var hc = cf.HumanConfirm;
        HumanConfirmText.Text = "人工确认 status=" + cf.Status + " · already=" + cf.Already +
            " · confirmed_by=" + (hc?.ConfirmedBy ?? "") + " · at=" + (hc?.At ?? "") + " · reason=" + (hc?.Reason ?? "") +
            " · confirm_digest=" + (hc?.ConfirmDigest ?? "") + " · confirmation_path=" + cf.ConfirmationPath +
            " · result_digest=" + cf.ResultDigest + " · receipt_digest=" + cf.ReceiptDigest;
        ClearErrors();
        AutomationProperties.SetName(HumanConfirmText, HumanConfirmText.Text);
    }

    // ---------------------------------------------------------------- result read surfaces

    private void OnResultShow(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.OfflineTaskPackage.ResultShow(ResultIdBox.Text ?? "");
        if (!r.Ok) { ResultVerifyText.Text = "读取结果失败（缺/被改/确认不一致）：" + Err(r); ShowError(r); return; }
        var show = OfflineTaskPackageViewParser.ResultShow(r) ?? new OfflineTaskPackageResultShowView();
        _vm.AcceptResultShow(show);
        ResultVerifyText.Text = "结果 " + show.Id + " · status=" + show.Status + " · human_confirm=" + show.HumanConfirmJson +
            " · result_digest=" + show.ResultDigest + " · output_digest=" + show.OutputDigest +
            " · provider=" + show.Provider + " · model=" + show.Model;
        ClearErrors();
        AutomationProperties.SetName(ResultVerifyText, ResultVerifyText.Text);
    }

    private void OnResultVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.OfflineTaskPackage.ResultVerify(ResultIdBox.Text ?? "");
        if (!r.Ok) { ResultVerifyText.Text = "结果复核调用失败：" + Err(r); ShowError(r); return; }
        var rv = OfflineTaskPackageViewParser.ResultVerify(r) ?? new OfflineTaskPackageResultVerifyView();
        _vm.AcceptResultVerify(rv);
        var ok = rv.OkValue;
        var text = "结果复核 ok=" + rv.Ok + " · status=" + rv.Status + " · human_confirmed=" + rv.HumanConfirmed +
            " · result_digest=" + rv.ResultDigest + " recomputed=" + rv.RecomputedResultDigest +
            " · output_digest=" + rv.OutputDigest + " recomputed=" + rv.RecomputedOutputDigest +
            " · confirm_digest=" + rv.ConfirmDigest + " recomputed=" + rv.RecomputedConfirmDigest +
            " · confirmation_path=" + rv.ConfirmationPath;
        if (!ok)
            foreach (var issue in rv.Issues)
                text += "\n[ISSUE] " + issue.Code + " @ " + issue.Path + "：" + issue.Message + " · fix=" + issue.Fix;
        ResultVerifyText.Text = text;
        if (ok) ClearErrors();
        AutomationProperties.SetName(ResultVerifyText, text);
    }

    private void OnResultList(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.OfflineTaskPackage.ResultList();
        if (!r.Ok) { ResultVerifyText.Text = "列出结果失败：" + Err(r); ShowError(r); return; }
        var rl = OfflineTaskPackageViewParser.ResultList(r) ?? new OfflineTaskPackageResultListView();
        _vm.AcceptResultList(rl);
        ResultVerifyText.Text = "已导入任务结果 " + rl.Count + " 条 · invalid=" + rl.InvalidCount +
            " · list_digest=" + rl.ListDigest;
        ResultList.Items.Clear();
        foreach (var entry in rl.Results)
            ResultList.Items.Add(entry.ResultId + " · status=" + entry.Status + " · human_confirmed=" + entry.HumanConfirmed +
                " · confirmed_by=" + entry.ConfirmedBy + " · package=" + entry.PackageId + " · output_digest=" + entry.OutputDigest +
                " · path=" + entry.Path);
        foreach (var inv in rl.Invalid)
            ResultList.Items.Add("[INVALID] " + inv.Path + " · " + inv.Code + "：" + inv.Message);
        ClearErrors();
        AutomationProperties.SetName(ResultVerifyText, ResultVerifyText.Text);
    }
}
