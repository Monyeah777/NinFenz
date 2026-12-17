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
/// V6-55 证据缺口提示 Studio 页（静态面）：经 EvidenceGapService 调同一核心 op：
/// evidence-gap-audit / evidence-gap-show / evidence-gap-list / evidence-gap-link。
/// 页面展示：逐句断言 state（supported / needs_evidence / invalid_evidence）、citations/claim_refs；
/// gaps 列表（reason/line/span/text/fix）与一键跳转目标（fix_target：record_path/target_path/link_cmd/recheck_cmd）；
/// 待证 needs_evidence 与已确认 supported/confirmed（只有全部 supported 后 accept 才 confirmed）；
/// link（写 op：confirm+reason+edit grant+consent；只能绑定真实 verified claim + claim-evidence，伪造/缺失由核心拒绝零写）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记。）
/// </summary>
public sealed partial class EvidenceGapPage : Page
{
    private JsonObject? _lastReport;

    public EvidenceGapPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; }
        catch { return n.ToJsonString(); }
    }

    private static string Arr(JsonNode? n)
    {
        if (n is null) return "[]";
        try { return n.ToJsonString(); }
        catch { return "[]"; }
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") +
        " · 修复：" + (r.Error?.Fix ?? "检查输入与数据根") +
        (string.IsNullOrWhiteSpace(r.Error?.Path) ? "" : " · path=" + r.Error!.Path);

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.EvidenceGap?.Root ?? "(未就绪)") +
            " · audit/show/list 只读零写；link 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）" +
            " · 无引用=needs_evidence 待证（不当事实）；接受门有 gaps→needs_evidence、target 不变、不入已确认；全部 supported 才可 accept/confirmed；link 只可绑定真实 verified claim + claim-evidence";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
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

    private void RenderReport(JsonNode? c)
    {
        _lastReport = c as JsonObject;
        var sub = c?["subject"] as JsonObject;
        var sm = c?["summary"] as JsonObject;
        var id = S(c?["id"]);
        ReportIdBox.Text = id;
        AuditSummaryText.Text = "审计结果：report_id=" + id + " · status=" + S(c?["status"]) + " · ok=" + S(c?["ok"]) +
            " · report_digest=" + S(c?["report_digest"]) + " · subject=" + S(sub?["kind"]) + ":" + S(sub?["id"]) +
            " · total=" + S(sm?["total"]) + " · supported=" + S(sm?["supported"]) + " · needs_evidence=" + S(sm?["needs_evidence"]) +
            " · invalid_evidence=" + S(sm?["invalid_evidence"]) + " · gaps=" + S(sm?["gaps"]);
        AssertionsList.Items.Clear();
        foreach (var a in (c?["assertions"]?.AsArray() ?? new JsonArray()))
        {
            var span = a?["span"] as JsonObject;
            AssertionsList.Items.Add("[" + S(a?["state"]) + "] " + S(a?["id"]) + " · " + S(a?["kind"]) + " · line=" + S(a?["line"]) +
                " · span=" + S(span?["start"]) + ".." + S(span?["end"]) + " · citations=" + Arr(a?["citations"]) + " · " + S(a?["text"]));
        }
        GapsList.Items.Clear();
        foreach (var g in (c?["gaps"]?.AsArray() ?? new JsonArray()))
        {
            var t = g?["fix_target"] as JsonObject;
            GapsList.Items.Add("[GAP] " + S(g?["id"]) + " · " + S(g?["reason"]) + " · line=" + S(g?["line"]) + " · offset=" + S(g?["offset"]) + ".." + S(g?["end_offset"]) +
                " · " + S(g?["text"]) + " · fix=" + S(g?["fix"]) + " · jump=" + S(t?["target_path"]) + " / " + S(t?["record_path"]));
        }
        var gaps = c?["gaps"]?.AsArray().Count ?? 0;
        GapStateText.Text = gaps == 0
            ? "全部 supported（已证实）：可 candidate accept；accept 成功后才 confirmed"
            : "存在 " + gaps + " 处证据缺口：needs_evidence 待证，不得 accepted/confirmed；选中缺口查看一键跳转并补真实来源";
        AutomationProperties.SetName(AssertionsList, "逐句审计列表（" + AssertionsList.Items.Count + " 条）：state、kind、line、span、citations、正文");
        AutomationProperties.SetName(GapsList, "证据缺口列表（" + GapsList.Items.Count + " 条）：gap id、reason、line、span、句文本、fix；选中跳转");
    }

    // ---------------------------------------------------------------- audit

    private void OnAudit(object sender, RoutedEventArgs e)
    {
        if (AppServices.EvidenceGap is null) { ErrorText.Text = "核心服务未就绪"; return; }
        CoreResponse r;
        var cid = (CandidateIdBox.Text ?? "").Trim();
        var sid = (SubmissionIdBox.Text ?? "").Trim();
        var txt = TextInputBox.Text ?? "";
        if (cid.Length > 0) r = AppServices.EvidenceGap.AuditCandidate(cid);
        else if (sid.Length > 0) r = AppServices.EvidenceGap.AuditSubmission(sid);
        else r = AppServices.EvidenceGap.AuditText(txt);
        if (!r.Ok) { AuditSummaryText.Text = "审计失败（零写）：" + Err(r); ShowError(r); return; }
        RenderReport(r.StructuredContent);
        ClearErrors();
    }

    // ---------------------------------------------------------------- gap jump

    private void OnGapSelected(object sender, SelectionChangedEventArgs e)
    {
        var idx = GapsList.SelectedIndex;
        var gaps = _lastReport?["gaps"]?.AsArray();
        if (gaps is null || idx < 0 || idx >= gaps.Count) return;
        var g = gaps[idx];
        var t = g?["fix_target"] as JsonObject;
        GapIdBox.Text = S(g?["id"]);
        JumpText.Text = "一键跳转补来源：line=" + S(t?["line"]) + " · span=" + S(t?["span"]) + " · path=" + S(t?["text_path"]) +
            " · 候选记录 =" + S(t?["record_path"]) + " · 待改文件=" + S(t?["target_path"]) +
            " · claim ledgers 目录=" + S(t?["claim_ledgers_dir"]) + " · evidence 目录=" + S(t?["evidence_dir"]) +
            " · link_cmd: " + S(t?["link_cmd"]) + " · recheck_cmd: " + S(t?["recheck_cmd"]) +
            " · fix: " + S(g?["fix"]);
        AutomationProperties.SetName(JumpText, "一键跳转目标：line " + S(t?["line"]) + " span " + S(t?["span"]) + " 候选记录 " + S(t?["record_path"]) + " 待改文件 " + S(t?["target_path"]) + "；只定位不改写正文");
    }

    // ---------------------------------------------------------------- link (write op)

    private void OnLink(object sender, RoutedEventArgs e)
    {
        if (AppServices.EvidenceGap is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.EvidenceGap.LinkCandidate(CandidateIdBox.Text ?? "", GapIdBox.Text ?? "", ClaimIdBox.Text ?? "", LedgerIdBox.Text ?? "",
            ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { LinkResultText.Text = "补源被拒绝（零写）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        var cr = c?["claim_ref"] as JsonObject;
        LinkResultText.Text = "已补源：link_id=" + S(c?["link_id"]) + " · link_digest=" + S(c?["link_digest"]) + " · gap=" + S(c?["gap_id"]) +
            " · assertion=" + S(c?["assertion_id"]) + " · already=" + S(c?["already"]) + " · changed=" + S(c?["changed"]) +
            " · claim=" + S(cr?["claim_id"]) + "@" + S(cr?["ledger_id"]) + " · evidence=" + S(cr?["evidence_sha256"]) +
            " · 重检 status=" + S(c?["status"]) + " · gap_count=" + S(c?["gap_count"]) + " · report_id=" + S(c?["report_id"]) +
            " · receipt_digest=" + S(c?["receipt_digest"]);
        RenderReport(c?["report"]);
        ClearErrors();
    }

    // ---------------------------------------------------------------- show / list

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.EvidenceGap is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.EvidenceGap.Show(ReportIdBox.Text ?? "");
        if (!r.Ok) { ReportDetailText.Text = "报告不可用（被改/缺/改名）：" + Err(r); ShowError(r); return; }
        RenderReport(r.StructuredContent);
        ReportDetailText.Text = "已存报告复核通过：" + S(r.StructuredContent?["id"]) + " · report_digest=" + S(r.StructuredContent?["report_digest"]) + " · status=" + S(r.StructuredContent?["status"]);
        ClearErrors();
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (AppServices.EvidenceGap is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.EvidenceGap.List(CandidateIdBox.Text ?? "");
        if (!r.Ok) { ReportDetailText.Text = "列清单失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        ReportsList.Items.Clear();
        foreach (var x in (c?["reports"]?.AsArray() ?? new JsonArray()))
            ReportsList.Items.Add("[REPORT] " + S(x?["report_id"]) + " · " + S(x?["status"]) + " · gaps=" + S(x?["gap_count"]) + " · subject=" + S(x?["subject"]?["kind"]) + ":" + S(x?["subject"]?["id"]) + " · " + S(x?["path"]));
        foreach (var x in (c?["links"]?.AsArray() ?? new JsonArray()))
            ReportsList.Items.Add("[LINK] " + S(x?["link_id"]) + " · links=" + S(x?["link_count"]) + " · subject=" + S(x?["subject"]?["kind"]) + ":" + S(x?["subject"]?["id"]) + " · " + S(x?["path"]));
        foreach (var x in (c?["invalid"]?.AsArray() ?? new JsonArray()))
            ReportsList.Items.Add("[INVALID] " + S(x?["path"]) + " · " + S(x?["code"]) + " · " + S(x?["message"]) + " · fix=" + S(x?["fix"]));
        ReportDetailText.Text = "证据缺口报告/链接 " + S(c?["count"]) + " 条 · invalid=" + (c?["invalid"]?.AsArray().Count ?? 0) + " · list_digest=" + S(c?["list_digest"]);
        ClearErrors();
    }
}
