using System;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.EvidenceGap;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-55 证据缺口提示 Studio 页（静态面）：经 EvidenceGapService 调同一核心 op：
/// evidence-gap-audit / evidence-gap-show / evidence-gap-list / evidence-gap-link。
/// 页面展示：逐句断言 state（supported / needs_evidence / invalid_evidence）、citations/claim_refs；
/// gaps 列表（reason/line/span/text/fix）与一键跳转目标（fix_target：record_path/target_path/link_cmd/recheck_cmd）；
/// 待证 needs_evidence 与已确认 supported/confirmed（只有全部 supported 后 accept 才 confirmed）；
/// link（写 op：confirm+reason+edit grant+consent；只能绑定真实 verified claim + claim-evidence，伪造/缺失由核心拒绝零写）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// typed 读面：Domain/EvidenceGap 的 parser / view model 一次读定字段，页面只读 typed 视图。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记。）
/// </summary>
public sealed partial class EvidenceGapPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly EvidenceGapPageViewModel _vm = new();

    public EvidenceGapPage()
    {
        InitializeComponent();
    }


    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_EvidenceGap_RootTextFormat", _svc.EvidenceGap?.Root ?? UxText.Get("UxCode_EvidenceGap_NotReady"));
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnCandidateKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnAudit(sender, e); e.Handled = true; }
    }

    private void ShowError(CoreResponse r)
    {
        var msg = Err(r);
        var reason = UxText.Get("UxCode_EvidenceGap_FailureReasonPrefix") + msg;
        ErrorText.Text = msg;
        FailureReasonText.Text = reason;
        AutomationProperties.SetName(FailureReasonText, reason);
    }

    private void ClearErrors()
    {
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, UxText.Get("UxCode_EvidenceGap_HelpStatus"));
    }

    // ---------------------------------------------------------------- render report

    private void RenderReport(EvidenceGapReportView? c)
    {
        _vm.AcceptReport(c);
        var r = c ?? new EvidenceGapReportView();
        ReportIdBox.Text = r.Id;
        AuditSummaryText.Text = UxText.Format("UxCode_EvidenceGap_AuditSummaryFormat", r.Id, r.Status, r.Ok,
            r.ReportDigest, r.Subject?.Kind, r.Subject?.Id, r.Summary?.Total, r.Summary?.Supported,
            r.Summary?.NeedsEvidence, r.Summary?.InvalidEvidence, r.Summary?.Gaps);
        AssertionsList.Items.Clear();
        foreach (var a in r.Assertions)
        {
            AssertionsList.Items.Add("[" + a.State + "] " + a.Id + " · " + a.Kind + " · line=" + a.Line +
                " · span=" + a.Span?.Start + ".." + a.Span?.End + " · citations=" + a.Citations + " · " + a.Text);
        }
        GapsList.Items.Clear();
        foreach (var g in r.Gaps)
        {
            var t = g.FixTarget;
            GapsList.Items.Add("[GAP] " + g.Id + " · " + g.Reason + " · line=" + g.Line + " · offset=" + g.Offset + ".." + g.EndOffset +
                " · " + g.Text + " · fix=" + g.Fix + " · jump=" + t?.TargetPath + " / " + t?.RecordPath);
        }
        var gaps = r.Gaps.Count;
        GapStateText.Text = gaps == 0
            ? UxText.Get("UxCode_EvidenceGap_AllSupported")
            : UxText.Format("UxCode_EvidenceGap_GapsFoundFormat", gaps);
        AutomationProperties.SetName(AssertionsList, UxText.Format("UxCode_EvidenceGap_AssertionsListNameFormat", AssertionsList.Items.Count));
        AutomationProperties.SetName(GapsList, UxText.Format("UxCode_EvidenceGap_GapsListNameFormat", GapsList.Items.Count));
    }

    // ---------------------------------------------------------------- audit

    private void OnAudit(object sender, RoutedEventArgs e)
    {
        if (_svc.EvidenceGap is null) { ErrorText.Text = UxText.Get("UxCode_EvidenceGap_CoreServiceNotReady"); return; }
        CoreResponse r;
        var cid = (CandidateIdBox.Text ?? "").Trim();
        var sid = (SubmissionIdBox.Text ?? "").Trim();
        var txt = TextInputBox.Text ?? "";
        if (cid.Length > 0) r = _svc.EvidenceGap.AuditCandidate(cid);
        else if (sid.Length > 0) r = _svc.EvidenceGap.AuditSubmission(sid);
        else r = _svc.EvidenceGap.AuditText(txt);
        if (!r.Ok) { AuditSummaryText.Text = UxText.Get("UxCode_EvidenceGap_AuditFailedPrefix") + Err(r); ShowError(r); return; }
        RenderReport(EvidenceGapViewParser.Report(r));
        ClearErrors();
    }

    // ---------------------------------------------------------------- gap jump

    private void OnGapSelected(object sender, SelectionChangedEventArgs e)
    {
        var idx = GapsList.SelectedIndex;
        var g = _vm.GapAt(idx);
        if (g is null) return;
        var t = g.FixTarget;
        GapIdBox.Text = g.Id;
        JumpText.Text = UxText.Format("UxCode_EvidenceGap_JumpTextFormat", t?.Line, t?.Span, t?.TextPath,
            t?.RecordPath, t?.TargetPath, t?.ClaimLedgersDir, t?.EvidenceDir, t?.LinkCmd, t?.RecheckCmd, g.Fix);
        AutomationProperties.SetName(JumpText, UxText.Format("UxCode_EvidenceGap_JumpTargetNameFormat",
            t?.Line, t?.Span, t?.RecordPath, t?.TargetPath));
    }

    // ---------------------------------------------------------------- link (write op)

    private void OnLink(object sender, RoutedEventArgs e)
    {
        if (_svc.EvidenceGap is null) { ErrorText.Text = UxText.Get("UxCode_EvidenceGap_CoreServiceNotReady"); return; }
        var r = _svc.EvidenceGap.LinkCandidate(CandidateIdBox.Text ?? "", GapIdBox.Text ?? "", ClaimIdBox.Text ?? "", LedgerIdBox.Text ?? "",
            ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { LinkResultText.Text = UxText.Get("UxCode_EvidenceGap_LinkRejectedPrefix") + Err(r); ShowError(r); return; }
        var c = EvidenceGapViewParser.Link(r);
        _vm.AcceptLink(c);
        var cr = c?.ClaimRef;
        LinkResultText.Text = UxText.Format("UxCode_EvidenceGap_LinkedFormat", c?.LinkId, c?.LinkDigest, c?.GapId,
            c?.AssertionId, c?.Already, c?.Changed, cr?.ClaimId, cr?.LedgerId, cr?.EvidenceSha256,
            c?.Status, c?.GapCount, c?.ReportId, c?.ReceiptDigest);
        RenderReport(c?.Report);
        ClearErrors();
    }

    // ---------------------------------------------------------------- show / list

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.EvidenceGap is null) { ErrorText.Text = UxText.Get("UxCode_EvidenceGap_CoreServiceNotReady"); return; }
        var r = _svc.EvidenceGap.Show(ReportIdBox.Text ?? "");
        if (!r.Ok) { ReportDetailText.Text = UxText.Get("UxCode_EvidenceGap_ReportUnavailablePrefix") + Err(r); ShowError(r); return; }
        var report = EvidenceGapViewParser.Report(r);
        RenderReport(report);
        ReportDetailText.Text = UxText.Get("UxCode_EvidenceGap_StoredReportVerifiedPrefix") + report?.Id + " · report_digest=" + report?.ReportDigest + " · status=" + report?.Status;
        ClearErrors();
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.EvidenceGap is null) { ErrorText.Text = UxText.Get("UxCode_EvidenceGap_CoreServiceNotReady"); return; }
        var r = _svc.EvidenceGap.List(CandidateIdBox.Text ?? "");
        if (!r.Ok) { ReportDetailText.Text = UxText.Get("UxCode_EvidenceGap_ListFailedPrefix") + Err(r); ShowError(r); return; }
        var listing = EvidenceGapViewParser.Listing(r);
        _vm.AcceptListing(listing);
        ReportsList.Items.Clear();
        if (listing is not null)
        {
            foreach (var x in listing.Reports)
                ReportsList.Items.Add("[REPORT] " + x.ReportId + " · " + x.Status + " · gaps=" + x.GapCount + " · subject=" + x.Subject?.Kind + ":" + x.Subject?.Id + " · " + x.Path);
            foreach (var x in listing.Links)
                ReportsList.Items.Add("[LINK] " + x.LinkId + " · links=" + x.LinkCount + " · subject=" + x.Subject?.Kind + ":" + x.Subject?.Id + " · " + x.Path);
            foreach (var x in listing.Invalid)
                ReportsList.Items.Add("[INVALID] " + x.Path + " · " + x.Code + " · " + x.Message + " · fix=" + x.Fix);
        }
        ReportDetailText.Text = UxText.Format("UxCode_EvidenceGap_ListingSummaryFormat", listing?.Count, listing?.InvalidCount ?? 0, listing?.ListDigest);
        ClearErrors();
    }
}
