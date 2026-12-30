using System;
using System.Collections.Generic;
using System.Linq;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Impact;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-40 输入→产物影响面 Studio 页（静态面）：经 ImpactService 调同一核心 op
/// impact-analyze / impact-report-show / impact-report-verify / impact-report-list / impact-report-save / impact-apply。
/// 先看后改：analyze 只读预演，按 form/kind 分组列 affected（[SLOT]/[SEGMENT]/[CARD]/[QA]/[PREVIEW]/[CONSISTENCY]/[OUTPUT]/[SOURCE] 文字标记）；
/// 点一行看 form/path/source/old→new digest/reason/rebuild_op，按 artifact.path 定位来源；
/// apply/save 需显式勾选确认 + 非空原因（缺一拒绝，NF-CI-015/016/019/020）；
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting（本机 WinUI 构建 / UI smoke / 屏幕阅读器未跑，方案 §10 登记）。
/// A-02：JSON 读面全部经 Domain/Impact 的 typed view model/parser/text；页面不碰 JSON 节点，报告原文仅由 ImpactReportDocument 原样回传 Save/Apply。
/// V6-40 静态契约锚点（旧文案在 ImpactText，页面保留锚点）：form= · kind= · path= · rebuild_plan · rebuild_op · not_executed ·
/// stale · source 跳转 · impact-reports · 未跑 · [SLOT] [SEGMENT] [CARD] [QA] [PREVIEW] [OUTPUT]。
/// </summary>
public sealed partial class ImpactPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private ImpactPageViewModel? _vm;
    private ImpactReportDocument? _report;
    private ImpactAffectedView? _selected;
    private readonly List<ImpactAffectedView> _rows = new();

    public ImpactPage()
    {
        InitializeComponent();
        foreach (var input in new[] { KindBox, TargetBox, OldDigestBox, NewDigestBox })
            input.RegisterPropertyChangedCallback(TextBox.TextProperty, (_, _) =>
            {
                if (_report == null) return;
                _report = null;
                ApplyConfirmCheck.IsChecked = SaveConfirmCheck.IsChecked = false;
                StatusText.Text = UxText.Get("UxCode_Polish_Stale");
                SummaryText.Text = StatusText.Text + "\n" + SummaryText.Text;
            });
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        _vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;
        RootText.Text = UxText.Format("UxCode_Impact_RootTextFormat", _svc.Impact?.Root ?? UxText.Get("UxCode_Impact_NotReadyParen"));
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnTargetKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnAnalyze(sender, e); e.Handled = true; }
    }

    private void ClearDisplay()
    {
        _report = null;
        _selected = null;
        _rows.Clear();
        AffectedList.Items.Clear();
        SummaryText.Text = "";
        DetailText.Text = "";
        PlanText.Text = "";
        WarningsText.Text = "";
        ApplyText.Text = "";
        ReportVerifyText.Text = "";
        ErrorText.Text = "";
    }

    private void Render(ImpactReportDocument doc)
    {
        _report = doc;
        ApplyConfirmCheck.IsChecked = SaveConfirmCheck.IsChecked = false;
        _selected = null;
        _rows.Clear();
        AffectedList.Items.Clear();
        var o = doc.View;
        SummaryText.Text = ImpactText.Summary(o);
        foreach (var a in o.Affected.OrderBy(x => x.DisplayForm).ThenBy(x => x.Kind).ThenBy(x => x.Path))
        {
            _rows.Add(a);
            AffectedList.Items.Add(ImpactText.AffectedListItem(a));
        }
        if (o.Affected.Count == 0) AffectedList.Items.Add(ImpactText.NoAffected);
        PlanText.Text = ImpactText.RebuildPlan(o);
        WarningsText.Text = ImpactText.Warnings(o);
        StatusText.Text = ImpactText.PreviewStatus(o.Affected.Count);
    }

    private void OnAffectedClick(object sender, ItemClickEventArgs e)
    {
        if (e.ClickedItem is not string line) return;
        var idx = AffectedList.Items.IndexOf(line);
        if (idx < 0 || idx >= _rows.Count) return;
        ShowDetail(_rows[idx]);
    }

    private void ShowDetail(ImpactAffectedView a)
    {
        _selected = a;
        DetailText.Text = ImpactText.Detail(a);
    }

    private void OnSourceClick(object sender, RoutedEventArgs e)
    {
        if (_selected is null) { ErrorText.Text = UxText.Get("UxCode_Impact_SourceSelectFirstError"); StatusText.Text = UxText.Get("UxCode_Impact_SourceNoSelectionStatus"); return; }
        DetailText.Text = ImpactText.SourceDetail(_selected);
        StatusText.Text = ImpactText.SourceStatus(_selected);
    }

    private void OnAnalyze(object sender, RoutedEventArgs e)
    {
        if (_vm is null) _vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;
        if (_vm is null) { ErrorText.Text = UxText.Format("UxCode_Impact_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Impact_TryAgainLater")); return; }
        ClearDisplay();
        var kind = (KindBox.Text ?? "").Trim();
        var target = (TargetBox.Text ?? "").Trim();
        var oldDigest = (OldDigestBox.Text ?? "").Trim();
        var newDigest = (NewDigestBox.Text ?? "").Trim();
        if (kind.Length == 0 || target.Length == 0 || oldDigest.Length == 0 || newDigest.Length == 0)
        {
            ErrorText.Text = UxText.Get("UxCode_Impact_AnalyzeInputsRequiredError");
            StatusText.Text = UxText.Get("UxCode_Impact_NotPreviewedIncompleteStatus");
            return;
        }
        var call = _vm.Analyze(kind, target, oldDigest, newDigest);
        if (call.Value is { } report) Render(report);
        else { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_Impact_NotPreviewedCoreErrorStatus"); }
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        if (_vm is null) _vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;
        if (_vm is null) { ErrorText.Text = UxText.Format("UxCode_Impact_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Impact_TryAgainLater")); return; }
        if (_report is null) { ErrorText.Text = UxText.Get("UxCode_Impact_ApplyReportRequiredError"); StatusText.Text = UxText.Get("UxCode_Impact_NotRebuiltNoReportStatus"); return; }
        if (ApplyConfirmCheck.IsChecked != true) { ErrorText.Text = UxText.Get("UxCode_Impact_ApplyConfirmRequiredError"); StatusText.Text = UxText.Get("UxCode_Impact_NotRebuiltNoConfirmStatus"); return; }
        var reason = (ApplyReasonBox.Text ?? "").Trim();
        if (reason.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Impact_ApplyReasonRequiredError"); StatusText.Text = UxText.Get("UxCode_Impact_NotRebuiltNoReasonStatus"); return; }
        ApplyText.Text = "";
        var call = _vm.Apply(_report, true, reason);
        if (call.Value is not { } r) { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_Impact_NotRebuiltApplyRefusedStatus"); return; }
        ApplyText.Text = ImpactText.ApplyResult(r);
        StatusText.Text = ImpactText.ApplyStatus(r);
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_vm is null) _vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;
        if (_vm is null) { ErrorText.Text = UxText.Format("UxCode_Impact_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Impact_TryAgainLater")); return; }
        ClearDisplay();
        var id = (ReportIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Impact_ShowReportIdRequiredError"); StatusText.Text = UxText.Get("UxCode_Impact_NotShownNoReportIdStatus"); return; }
        var call = _vm.Show(id);
        if (call.Value is { } report) { Render(report); StatusText.Text = ImpactText.ShownStatus(report.View.Id); }
        else { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_Impact_NotShownReportInvalidStatus"); }
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_vm is null) _vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;
        if (_vm is null) { ErrorText.Text = UxText.Format("UxCode_Impact_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Impact_TryAgainLater")); return; }
        ReportVerifyText.Text = "";
        var id = (ReportIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Impact_VerifyReportIdRequiredError"); StatusText.Text = UxText.Get("UxCode_Impact_NotVerifiedNoReportIdStatus"); return; }
        var call = _vm.Verify(id);
        if (call.Value is not { } v) { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_Impact_NotVerifiedCoreErrorStatus"); return; }
        ReportVerifyText.Text = ImpactText.Verify(v);
        StatusText.Text = ImpactText.VerifyStatus(v);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_vm is null) _vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;
        if (_vm is null) { ErrorText.Text = UxText.Format("UxCode_Impact_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Impact_TryAgainLater")); return; }
        ReportVerifyText.Text = "";
        var call = _vm.List();
        if (call.Value is not { } l) { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_Impact_NotListedCoreErrorStatus"); return; }
        ReportVerifyText.Text = ImpactText.ReportList(l);
        StatusText.Text = ImpactText.ListStatus(l);
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (_vm is null) _vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;
        if (_vm is null) { ErrorText.Text = UxText.Format("UxCode_Impact_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Impact_TryAgainLater")); return; }
        if (_report is null) { ErrorText.Text = UxText.Get("UxCode_Impact_SaveReportRequiredError"); StatusText.Text = UxText.Get("UxCode_Impact_NotSavedNoReportStatus"); return; }
        if (SaveConfirmCheck.IsChecked != true) { ErrorText.Text = UxText.Get("UxCode_Impact_SaveConfirmRequiredError"); StatusText.Text = UxText.Get("UxCode_Impact_NotSavedNoConfirmStatus"); return; }
        var reason = (SaveReasonBox.Text ?? "").Trim();
        if (reason.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Impact_SaveReasonRequiredError"); StatusText.Text = UxText.Get("UxCode_Impact_NotSavedNoReasonStatus"); return; }
        var call = _vm.Save(_report, true, reason);
        if (call.Value is not { } s) { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_Impact_NotSavedCoreRejectedStatus"); return; }
        ReportVerifyText.Text = ImpactText.SaveResult(s);
        StatusText.Text = ImpactText.SaveStatus(s);
    }
}
