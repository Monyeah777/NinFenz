using System;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.WorkspaceBundle;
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
/// A-02：响应读取/展示文案走 Domain/WorkspaceBundle 的 typed parser/view/text；页面不再接触 JSON 类型。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记。）
/// </summary>
public sealed partial class WorkspaceBundlePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public WorkspaceBundlePage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_WorkspaceBundle_RootTextFormat",
            _svc.WorkspaceBundles?.Root ?? UxText.Get("UxCode_WorkspaceBundle_RootNotReady"));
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
        var failure = UxText.Get("UxCode_WorkspaceBundle_FailureReasonPrefix") + msg;
        FailureReasonText.Text = failure;
        FailureReasonText.Visibility = Visibility.Visible;
        AutomationProperties.SetName(FailureReasonText, failure);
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
        AutomationProperties.SetName(HelpText, UxText.Get("UxCode_WorkspaceBundle_HelpAutomationName"));
    }

    private void OnClear(object sender, RoutedEventArgs e)
    {
        ExportResultText.Text = ""; VerifyResultText.Text = ""; ImportResultText.Text = ""; ContinueText.Text = "";
        MissingList.Items.Clear(); BundleList.Items.Clear();
        ClearErrors();
    }

    private void FillMissing(WorkspaceBundleMissingSet missing)
    {
        MissingList.Items.Clear();
        if (!missing.Present) return;
        foreach (var m in missing.Items)
        {
            MissingList.Items.Add(WorkspaceBundleText.MissingLine(m));
        }
        AutomationProperties.SetName(MissingList, WorkspaceBundleText.MissingListLabel(MissingList.Items.Count));
    }

    // ---------------------------------------------------------------- export

    private void OnExport(object sender, RoutedEventArgs e)
    {
        if (_svc.WorkspaceBundles is null) { ErrorText.Text = UxText.Get("UxCode_WorkspaceBundle_CoreServiceNotReady"); return; }
        var r = _svc.WorkspaceBundles.Export(OrderIdBox.Text ?? "", ExportOutBox.Text ?? "",
            ProjectIdBox.Text ?? "", ProjectNameBox.Text ?? "", ExportConfirmCheck.IsChecked == true, ExportReasonBox.Text ?? "");
        if (!r.Ok) { ExportResultText.Text = UxText.Format("UxCode_WorkspaceBundle_ExportFailedFormat", Err(r)); ShowError(r); return; }
        var v = WorkspaceBundleViewParser.Export(r) ?? new WorkspaceBundleExportView();
        ExportResultText.Text = WorkspaceBundleText.ExportSummary(v);
        FillMissing(v.Missing);
        ContinueText.Text = WorkspaceBundleText.ExportContinue(v);
        ClearErrors();
        AutomationProperties.SetName(ExportResultText, ExportResultText.Text);
    }

    // ---------------------------------------------------------------- show / verify / list

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.WorkspaceBundles is null) { ErrorText.Text = UxText.Get("UxCode_WorkspaceBundle_CoreServiceNotReady"); return; }
        var zip = (ZipPathBox.Text ?? "").Trim();
        var bid = (BundleIdBox.Text ?? "").Trim();
        if (zip.Length == 0 && bid.Length == 0) { ErrorText.Text = UxText.Get("UxCode_WorkspaceBundle_ZipOrBundleIdRequired"); return; }
        var r = zip.Length > 0 ? _svc.WorkspaceBundles.ShowZip(zip) : _svc.WorkspaceBundles.ShowImported(bid);
        if (!r.Ok) { VerifyResultText.Text = UxText.Format("UxCode_WorkspaceBundle_ShowFailedFormat", Err(r)); ShowError(r); return; }
        var v = WorkspaceBundleViewParser.Show(r) ?? new WorkspaceBundleShowView();
        VerifyResultText.Text = WorkspaceBundleText.Show(v);
        FillMissing(v.Manifest.Missing);
        ClearErrors();
        AutomationProperties.SetName(VerifyResultText, WorkspaceBundleText.ShowLabel(MissingList.Items.Count));
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.WorkspaceBundles is null) { ErrorText.Text = UxText.Get("UxCode_WorkspaceBundle_CoreServiceNotReady"); return; }
        var zip = (ZipPathBox.Text ?? "").Trim();
        var bid = (BundleIdBox.Text ?? "").Trim();
        if (zip.Length == 0 && bid.Length == 0) { ErrorText.Text = UxText.Get("UxCode_WorkspaceBundle_ZipOrBundleIdRequired"); return; }
        var r = zip.Length > 0 ? _svc.WorkspaceBundles.VerifyZip(zip) : _svc.WorkspaceBundles.VerifyImported(bid);
        if (!r.Ok) { VerifyResultText.Text = UxText.Format("UxCode_WorkspaceBundle_VerifyFailedFormat", Err(r)); ShowError(r); return; }
        var v = WorkspaceBundleViewParser.Verify(r) ?? new WorkspaceBundleVerifyView();
        var text = WorkspaceBundleText.Verify(v);
        VerifyResultText.Text = text;
        FillMissing(v.Missing);
        if (!v.OkTruth) { ErrorText.Text = WorkspaceBundleText.VerifyFailureNote; }
        else ClearErrors();
        AutomationProperties.SetName(VerifyResultText, WorkspaceBundleText.VerifyLabel(text));
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.WorkspaceBundles is null) { ErrorText.Text = UxText.Get("UxCode_WorkspaceBundle_CoreServiceNotReady"); return; }
        var r = _svc.WorkspaceBundles.List();
        if (!r.Ok) { VerifyResultText.Text = UxText.Format("UxCode_WorkspaceBundle_ListFailedFormat", Err(r)); ShowError(r); return; }
        var v = WorkspaceBundleViewParser.List(r) ?? new WorkspaceBundleListView();
        BundleList.Items.Clear();
        foreach (var b in v.Bundles)
        {
            BundleList.Items.Add(WorkspaceBundleText.ListBundleLine(b));
        }
        foreach (var i in v.Invalid)
        {
            BundleList.Items.Add(WorkspaceBundleText.ListInvalidLine(i));
        }
        VerifyResultText.Text = WorkspaceBundleText.ListSummary(v);
        ClearErrors();
        AutomationProperties.SetName(BundleList, WorkspaceBundleText.ListLabel(BundleList.Items.Count));
    }

    // ---------------------------------------------------------------- import / continue

    private void OnImport(object sender, RoutedEventArgs e)
    {
        if (_svc.WorkspaceBundles is null) { ErrorText.Text = UxText.Get("UxCode_WorkspaceBundle_CoreServiceNotReady"); return; }
        var r = _svc.WorkspaceBundles.Import(ImportZipBox.Text ?? "", ImportConfirmCheck.IsChecked == true, ImportReasonBox.Text ?? "");
        if (!r.Ok) { ImportResultText.Text = UxText.Format("UxCode_WorkspaceBundle_ImportFailedFormat", Err(r)); ShowError(r); return; }
        var v = WorkspaceBundleViewParser.Import(r) ?? new WorkspaceBundleImportView();
        ImportResultText.Text = WorkspaceBundleText.ImportSummary(v);
        FillMissing(v.Missing);
        ContinueText.Text = WorkspaceBundleText.ImportContinue(v);
        ClearErrors();
        AutomationProperties.SetName(ImportResultText, ImportResultText.Text);
        AutomationProperties.SetName(ContinueText, ContinueText.Text);
    }
}
