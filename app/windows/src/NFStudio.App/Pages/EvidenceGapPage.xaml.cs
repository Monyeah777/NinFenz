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
        RootText.Text = "数据根：" + (_svc.EvidenceGap?.Root ?? "(未就绪)") +
            " · audit/show/list 只读零写；link 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）" +
            " · 无引用=needs_evidence 待证（不当事实）；接受门有 gaps→needs_evidence、target 不变、不入已确认；全部 supported 才可 accept/confirmed；link 只可绑定真实 verified claim + claim-evidence";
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
        AutomationProperties.SetName(HelpText, "帮助已切换；无来源只列缺口不当事实；有 gaps 不能 accepted；link 只能绑真实 verified claim；WinUI 构建/UI smoke/读屏器未跑");
    }

    // ---------------------------------------------------------------- render report

    private void RenderReport(EvidenceGapReportView? c)
    {
        _vm.AcceptReport(c);
        var r = c ?? new EvidenceGapReportView();
        ReportIdBox.Text = r.Id;
        AuditSummaryText.Text = "审计结果：report_id=" + r.Id + " · status=" + r.Status + " · ok=" + r.Ok +
            " · report_digest=" + r.ReportDigest + " · subject=" + r.Subject?.Kind + ":" + r.Subject?.Id +
            " · total=" + r.Summary?.Total + " · supported=" + r.Summary?.Supported + " · needs_evidence=" + r.Summary?.NeedsEvidence +
            " · invalid_evidence=" + r.Summary?.InvalidEvidence + " · gaps=" + r.Summary?.Gaps;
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
            ? "全部 supported（已证实）：可 candidate accept；accept 成功后才 confirmed"
            : "存在 " + gaps + " 处证据缺口：needs_evidence 待证，不得 accepted/confirmed；选中缺口查看一键跳转并补真实来源";
        AutomationProperties.SetName(AssertionsList, "逐句审计列表（" + AssertionsList.Items.Count + " 条）：state、kind、line、span、citations、正文");
        AutomationProperties.SetName(GapsList, "证据缺口列表（" + GapsList.Items.Count + " 条）：gap id、reason、line、span、句文本、fix；选中跳转");
    }

    // ---------------------------------------------------------------- audit

    private void OnAudit(object sender, RoutedEventArgs e)
    {
        if (_svc.EvidenceGap is null) { ErrorText.Text = "核心服务未就绪"; return; }
        CoreResponse r;
        var cid = (CandidateIdBox.Text ?? "").Trim();
        var sid = (SubmissionIdBox.Text ?? "").Trim();
        var txt = TextInputBox.Text ?? "";
        if (cid.Length > 0) r = _svc.EvidenceGap.AuditCandidate(cid);
        else if (sid.Length > 0) r = _svc.EvidenceGap.AuditSubmission(sid);
        else r = _svc.EvidenceGap.AuditText(txt);
        if (!r.Ok) { AuditSummaryText.Text = "审计失败（零写）：" + Err(r); ShowError(r); return; }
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
        JumpText.Text = "一键跳转补来源：line=" + t?.Line + " · span=" + t?.Span + " · path=" + t?.TextPath +
            " · 候选记录 =" + t?.RecordPath + " · 待改文件=" + t?.TargetPath +
            " · claim ledgers 目录=" + t?.ClaimLedgersDir + " · evidence 目录=" + t?.EvidenceDir +
            " · link_cmd: " + t?.LinkCmd + " · recheck_cmd: " + t?.RecheckCmd +
            " · fix: " + g.Fix;
        AutomationProperties.SetName(JumpText, "一键跳转目标：line " + t?.Line + " span " + t?.Span + " 候选记录 " + t?.RecordPath + " 待改文件 " + t?.TargetPath + "；只定位不改写正文");
    }

    // ---------------------------------------------------------------- link (write op)

    private void OnLink(object sender, RoutedEventArgs e)
    {
        if (_svc.EvidenceGap is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.EvidenceGap.LinkCandidate(CandidateIdBox.Text ?? "", GapIdBox.Text ?? "", ClaimIdBox.Text ?? "", LedgerIdBox.Text ?? "",
            ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { LinkResultText.Text = "补源被拒绝（零写）：" + Err(r); ShowError(r); return; }
        var c = EvidenceGapViewParser.Link(r);
        _vm.AcceptLink(c);
        var cr = c?.ClaimRef;
        LinkResultText.Text = "已补源：link_id=" + c?.LinkId + " · link_digest=" + c?.LinkDigest + " · gap=" + c?.GapId +
            " · assertion=" + c?.AssertionId + " · already=" + c?.Already + " · changed=" + c?.Changed +
            " · claim=" + cr?.ClaimId + "@" + cr?.LedgerId + " · evidence=" + cr?.EvidenceSha256 +
            " · 重检 status=" + c?.Status + " · gap_count=" + c?.GapCount + " · report_id=" + c?.ReportId +
            " · receipt_digest=" + c?.ReceiptDigest;
        RenderReport(c?.Report);
        ClearErrors();
    }

    // ---------------------------------------------------------------- show / list

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.EvidenceGap is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.EvidenceGap.Show(ReportIdBox.Text ?? "");
        if (!r.Ok) { ReportDetailText.Text = "报告不可用（被改/缺/改名）：" + Err(r); ShowError(r); return; }
        var report = EvidenceGapViewParser.Report(r);
        RenderReport(report);
        ReportDetailText.Text = "已存报告复核通过：" + report?.Id + " · report_digest=" + report?.ReportDigest + " · status=" + report?.Status;
        ClearErrors();
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.EvidenceGap is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.EvidenceGap.List(CandidateIdBox.Text ?? "");
        if (!r.Ok) { ReportDetailText.Text = "列清单失败：" + Err(r); ShowError(r); return; }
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
        ReportDetailText.Text = "证据缺口报告/链接 " + listing?.Count + " 条 · invalid=" + (listing?.InvalidCount ?? 0) + " · list_digest=" + listing?.ListDigest;
        ClearErrors();
    }
}
