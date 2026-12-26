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
        RootText.Text = UxText.Format("UxCode_OfflineTaskPackage_RootTextFormat",
            _svc.OfflineTaskPackage?.Root ?? UxText.Get("UxCode_OfflineTaskPackage_NotReadyParen"));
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
        var text = UxText.Format("UxCode_OfflineTaskPackage_FailureReasonFormat", msg);
        FailureReasonText.Text = text;
        AutomationProperties.SetName(FailureReasonText, text);
    }

    private void ClearErrors()
    {
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, UxText.Get("UxCode_OfflineTaskPackage_HelpText"));
    }

    // ---------------------------------------------------------------- export

    private void OnExport(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = UxText.Get("UxCode_OfflineTaskPackage_ServiceNotReady"); return; }
        var r = _svc.OfflineTaskPackage.Export(TaskIdBox.Text ?? "", CallIdBox.Text ?? "", ExportOutBox.Text ?? "",
            ExportConfirmCheck.IsChecked == true, ExportReasonBox.Text ?? "");
        if (!r.Ok) { ExportResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_ExportFailedFormat", Err(r)); ShowError(r); return; }
        var exp = OfflineTaskPackageViewParser.Export(r) ?? new OfflineTaskPackageExportView();
        _vm.AcceptExport(exp);
        ExportResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_ExportResultFormat",
            exp.PackageId, exp.PackageDigest, exp.TaskDigest, exp.ContextDigest, exp.ProfileDigest, exp.ZipPath,
            exp.ZipSha256, exp.ZipBytes, exp.FileCount, exp.InputCount, exp.Already, exp.ExportDigest);
        ClearErrors();
        AutomationProperties.SetName(ExportResultText, ExportResultText.Text);
    }

    // ---------------------------------------------------------------- inspect / verify / list / run-result

    private void OnInspect(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = UxText.Get("UxCode_OfflineTaskPackage_ServiceNotReady"); return; }
        var r = _svc.OfflineTaskPackage.Inspect(ZipPathBox.Text ?? "");
        if (!r.Ok) { VerifyResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_InspectFailedFormat", Err(r)); ShowError(r); return; }
        var ins = OfflineTaskPackageViewParser.Inspect(r) ?? new OfflineTaskPackageInspectView();
        _vm.AcceptInspect(ins);
        var sum = ins.Summary;
        VerifyResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_InspectResultFormat",
            sum?.PackageId ?? "", sum?.PackageDigest ?? "", sum?.TaskDigest ?? "", sum?.ContextDigest ?? "",
            sum?.ProfileDigest ?? "", sum?.FileCount ?? "", sum?.InputCount ?? "", ins.ZipSha256, ins.InspectDigest);
        PackageList.Items.Clear();
        foreach (var entry in ins.Entries)
            PackageList.Items.Add(entry.Role + " · " + entry.Path + " · bytes=" + entry.Bytes);
        ClearErrors();
        AutomationProperties.SetName(VerifyResultText, VerifyResultText.Text);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = UxText.Get("UxCode_OfflineTaskPackage_ServiceNotReady"); return; }
        var r = _svc.OfflineTaskPackage.Verify(ZipPathBox.Text ?? "");
        if (!r.Ok) { VerifyResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_VerifyCallFailedFormat", Err(r)); ShowError(r); return; }
        var ver = OfflineTaskPackageViewParser.Verify(r) ?? new OfflineTaskPackageVerifyView();
        _vm.AcceptVerify(ver);
        var ok = ver.OkValue;
        var text = UxText.Format("UxCode_OfflineTaskPackage_VerifyResultFormat",
            ver.Ok, ver.PackageDigest, ver.RecomputedPackageDigest, ver.TaskDigest, ver.RecomputedTaskDigest,
            ver.ContextDigest, ver.RecomputedContextDigest, ver.ProfileDigest, ver.RecomputedProfileDigest,
            ver.FilesChecked, ver.InputsChecked, ver.VerifyDigest);
        if (!ok)
            foreach (var issue in ver.Issues)
                text += "\n" + UxText.Format("UxCode_OfflineTaskPackage_IssueLineFormat",
                    issue.Code, issue.Path, issue.Message, issue.Fix);
        VerifyResultText.Text = text;
        if (ok) ClearErrors(); else { ErrorText.Text = UxText.Get("UxCode_OfflineTaskPackage_VerifyNotPassed"); AutomationProperties.SetName(ErrorText, ErrorText.Text); }
        AutomationProperties.SetName(VerifyResultText, text);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = UxText.Get("UxCode_OfflineTaskPackage_ServiceNotReady"); return; }
        var r = _svc.OfflineTaskPackage.List();
        if (!r.Ok) { VerifyResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_ListFailedFormat", Err(r)); ShowError(r); return; }
        var list = OfflineTaskPackageViewParser.List(r) ?? new OfflineTaskPackageListView();
        _vm.AcceptList(list);
        VerifyResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_ListStatusFormat",
            list.Count, list.InvalidCount, list.ListDigest);
        PackageList.Items.Clear();
        foreach (var package in list.Packages)
            PackageList.Items.Add(package.PackageId + " · digest=" + package.PackageDigest + " · task=" + package.TaskId +
                " · zip=" + package.ZipPath + " · bytes=" + package.ZipBytes);
        foreach (var inv in list.Invalid)
            PackageList.Items.Add(UxText.Format("UxCode_OfflineTaskPackage_InvalidLineFormat", inv.Path, inv.Code, inv.Message));
        ClearErrors();
        AutomationProperties.SetName(VerifyResultText, VerifyResultText.Text);
    }

    private void OnRunResult(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = UxText.Get("UxCode_OfflineTaskPackage_ServiceNotReady"); return; }
        var r = _svc.OfflineTaskPackage.RunResult(ZipPathBox.Text ?? "", RunIdBox.Text ?? "");
        if (!r.Ok) { ImportResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_RunResultFailedFormat", Err(r)); ShowError(r); return; }
        var rr = OfflineTaskPackageViewParser.RunResult(r) ?? new OfflineTaskPackageRunResultView();
        _vm.AcceptRunResult(rr);
        ImportResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_RunResultFormat",
            rr.Id, rr.Status, rr.HumanConfirm, rr.ResultDigest, rr.OutputDigest, rr.Provider, rr.Model);
        ImportStatusText.Text = UxText.Get("UxCode_OfflineTaskPackage_MachineResultNote");
        ClearErrors();
        AutomationProperties.SetName(ImportResultText, ImportResultText.Text);
    }

    // ---------------------------------------------------------------- import-result

    private void OnImportResult(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = UxText.Get("UxCode_OfflineTaskPackage_ServiceNotReady"); return; }
        var r = _svc.OfflineTaskPackage.ImportResult(ZipPathBox.Text ?? "", ResultPathBox.Text ?? "",
            ImportConfirmCheck.IsChecked == true, ImportReasonBox.Text ?? "");
        if (!r.Ok) { ImportResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_ImportRejectedFormat", Err(r)); ShowError(r); return; }
        var imp = OfflineTaskPackageViewParser.ImportResult(r) ?? new OfflineTaskPackageImportResultView();
        _vm.AcceptImportResult(imp);
        var confirmed = imp.HumanConfirmedValue;
        ImportResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_ImportResultFormat",
            imp.ResultId, imp.Accepted, imp.Already, imp.Status, imp.HumanConfirmed, imp.ResultDigest, imp.OutputDigest,
            imp.PackageDigest, imp.TaskDigest, imp.ContextDigest, imp.ResultPath, imp.ImportDigest);
        ImportStatusText.Text = confirmed
            ? UxText.Format("UxCode_OfflineTaskPackage_ImportConfirmedStatusFormat", imp.HumanConfirm?.ConfirmedBy ?? "")
            : UxText.Get("UxCode_OfflineTaskPackage_ImportPendingStatus");
        ClearErrors();
        AutomationProperties.SetName(ImportResultText, ImportResultText.Text);
        AutomationProperties.SetName(ImportStatusText, ImportStatusText.Text);
    }

    // ---------------------------------------------------------------- human confirm

    private void OnConfirm(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = UxText.Get("UxCode_OfflineTaskPackage_ServiceNotReady"); return; }
        var r = _svc.OfflineTaskPackage.Confirm(ResultIdBox.Text ?? "", ConfirmByBox.Text ?? "", ReasonBox.Text ?? "",
            ConfirmCheck.IsChecked == true);
        if (!r.Ok) { HumanConfirmText.Text = UxText.Format("UxCode_OfflineTaskPackage_ConfirmRejectedFormat", Err(r)); ShowError(r); return; }
        var cf = OfflineTaskPackageViewParser.Confirm(r) ?? new OfflineTaskPackageConfirmView();
        _vm.AcceptConfirm(cf);
        var hc = cf.HumanConfirm;
        HumanConfirmText.Text = UxText.Format("UxCode_OfflineTaskPackage_ConfirmResultFormat",
            cf.Status, cf.Already, hc?.ConfirmedBy ?? "", hc?.At ?? "", hc?.Reason ?? "", hc?.ConfirmDigest ?? "",
            cf.ConfirmationPath, cf.ResultDigest, cf.ReceiptDigest);
        ClearErrors();
        AutomationProperties.SetName(HumanConfirmText, HumanConfirmText.Text);
    }

    // ---------------------------------------------------------------- result read surfaces

    private void OnResultShow(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = UxText.Get("UxCode_OfflineTaskPackage_ServiceNotReady"); return; }
        var r = _svc.OfflineTaskPackage.ResultShow(ResultIdBox.Text ?? "");
        if (!r.Ok) { ResultVerifyText.Text = UxText.Format("UxCode_OfflineTaskPackage_ReadResultFailedFormat", Err(r)); ShowError(r); return; }
        var show = OfflineTaskPackageViewParser.ResultShow(r) ?? new OfflineTaskPackageResultShowView();
        _vm.AcceptResultShow(show);
        ResultVerifyText.Text = UxText.Format("UxCode_OfflineTaskPackage_ResultShowFormat",
            show.Id, show.Status, show.HumanConfirmJson, show.ResultDigest, show.OutputDigest, show.Provider, show.Model);
        ClearErrors();
        AutomationProperties.SetName(ResultVerifyText, ResultVerifyText.Text);
    }

    private void OnResultVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = UxText.Get("UxCode_OfflineTaskPackage_ServiceNotReady"); return; }
        var r = _svc.OfflineTaskPackage.ResultVerify(ResultIdBox.Text ?? "");
        if (!r.Ok) { ResultVerifyText.Text = UxText.Format("UxCode_OfflineTaskPackage_ResultVerifyCallFailedFormat", Err(r)); ShowError(r); return; }
        var rv = OfflineTaskPackageViewParser.ResultVerify(r) ?? new OfflineTaskPackageResultVerifyView();
        _vm.AcceptResultVerify(rv);
        var ok = rv.OkValue;
        var text = UxText.Format("UxCode_OfflineTaskPackage_ResultVerifyResultFormat",
            rv.Ok, rv.Status, rv.HumanConfirmed, rv.ResultDigest, rv.RecomputedResultDigest,
            rv.OutputDigest, rv.RecomputedOutputDigest, rv.ConfirmDigest, rv.RecomputedConfirmDigest, rv.ConfirmationPath);
        if (!ok)
            foreach (var issue in rv.Issues)
                text += "\n" + UxText.Format("UxCode_OfflineTaskPackage_IssueLineFormat",
                    issue.Code, issue.Path, issue.Message, issue.Fix);
        ResultVerifyText.Text = text;
        if (ok) ClearErrors();
        AutomationProperties.SetName(ResultVerifyText, text);
    }

    private void OnResultList(object sender, RoutedEventArgs e)
    {
        if (_svc.OfflineTaskPackage is null) { ErrorText.Text = UxText.Get("UxCode_OfflineTaskPackage_ServiceNotReady"); return; }
        var r = _svc.OfflineTaskPackage.ResultList();
        if (!r.Ok) { ResultVerifyText.Text = UxText.Format("UxCode_OfflineTaskPackage_ResultListFailedFormat", Err(r)); ShowError(r); return; }
        var rl = OfflineTaskPackageViewParser.ResultList(r) ?? new OfflineTaskPackageResultListView();
        _vm.AcceptResultList(rl);
        ResultVerifyText.Text = UxText.Format("UxCode_OfflineTaskPackage_ResultListStatusFormat",
            rl.Count, rl.InvalidCount, rl.ListDigest);
        ResultList.Items.Clear();
        foreach (var entry in rl.Results)
            ResultList.Items.Add(entry.ResultId + " · status=" + entry.Status + " · human_confirmed=" + entry.HumanConfirmed +
                " · confirmed_by=" + entry.ConfirmedBy + " · package=" + entry.PackageId + " · output_digest=" + entry.OutputDigest +
                " · path=" + entry.Path);
        foreach (var inv in rl.Invalid)
            ResultList.Items.Add(UxText.Format("UxCode_OfflineTaskPackage_InvalidLineFormat", inv.Path, inv.Code, inv.Message));
        ClearErrors();
        AutomationProperties.SetName(ResultVerifyText, ResultVerifyText.Text);
    }
}
