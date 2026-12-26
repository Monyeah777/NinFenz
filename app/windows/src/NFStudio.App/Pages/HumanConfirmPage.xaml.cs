using System;
using System.Linq;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.HumanConfirm;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-56 人工确认点（恒真）Studio 页（静态面）：经 HumanConfirmationService 调用同一 Rust 核心 op——
/// human-confirm / human-confirm-batch / human-gate / human-gate-apply / human-confirm-show / verify / list。
/// 页面显示：具名人类 principal（id/name/role）与 subject digest；批量逐项状态（已确认 confirmed / 待确认 missing / 阻断 blocked / 缺项）；
/// 无确认的 AI-origin 内容 decision=blocked，不能 export/deliver/mark-reviewed（accepted=true 不能绕过）；非 AI 显示 non_ai 给理由；
/// 已存确认可追到人（human id/name/role/at/reason/method/batch）；被改记录 tamper（invalid）不静默跳过。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// 本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（仅静态面，方案 §10 如实登记）。
/// A-02：JSON 读取全部经 Domain/HumanConfirm 的 typed view / parser / payload / ViewModel。
/// </summary>
public sealed partial class HumanConfirmPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly HumanConfirmPageViewModel _vm = new();
    public HumanConfirmPage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Get("UxCode_HumanConfirm_RootPrefix") + (_svc.HumanConfirm?.Root ?? UxText.Get("UxCode_HumanConfirm_NotReadyParen")) +
            UxText.Get("UxCode_HumanConfirm_RootHint1") + UxText.Get("UxCode_HumanConfirm_RootHint2");
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
        else if (e.Key == VirtualKey.Enter) { OnGate(sender, new RoutedEventArgs()); e.Handled = true; }
    }

    private void ShowError(CoreResponse r)
    {
        var msg = Err(r);
        ErrorText.Text = msg;
        FailureReasonText.Text = UxText.Get("UxCode_HumanConfirm_FailureReasonPrefix") + msg;
        AutomationProperties.SetName(FailureReasonText, UxText.Get("UxCode_HumanConfirm_FailureReasonPrefix") + msg);
    }

    private void ClearErrors()
    {
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private HumanConfirmSubjectDraft? SingleSubject()
    {
        return HumanConfirmPayloads.Subject(SingleSubjectKindBox.Text, SingleSubjectIdBox.Text, SingleDigestBox.Text);
    }

    // ---------------------------------------------------------------- confirm

    private void OnConfirm(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.HumanConfirm;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_HumanConfirm_ServiceNotReady"); return; }
        var sub = SingleSubject();
        if (sub is null) { FailureReasonText.Text = UxText.Get("UxCode_HumanConfirm_SubjectRequiredReason"); return; }
        var r = svc.Confirm(SingleSubjectKindBox.Text, SingleSubjectIdBox.Text, SingleDigestBox.Text,
            PrincipalIdBox.Text, PrincipalNameBox.Text, PrincipalRoleBox.Text, ReasonBox.Text, ConfirmCheck.IsChecked == true);
        if (!r.Ok) { ShowError(r); return; }
        var c = HumanConfirmViewParser.Operation(r) ?? new HumanConfirmOperationView();
        _vm.AcceptOperation(c);
        GateDecisionText.Text = UxText.Format("UxCode_HumanConfirm_ConfirmWrittenLine", c.FirstConfirmationId,
            c.Already, c.Changed, c.Principal.Name, c.Principal.Id, c.Principal.Role,
            c.Reason, c.ReceiptDigest);
        AutomationProperties.SetName(GateDecisionText, UxText.Get("UxCode_HumanConfirm_ConfirmWrittenNamePrefix") + GateDecisionText.Text);
    }

    // ---------------------------------------------------------------- batch

    private void OnBatch(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        BatchStatusList.Items.Clear();
        var svc = _svc.HumanConfirm;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_HumanConfirm_ServiceNotReady"); return; }
        var subjects = HumanConfirmPayloads.ParseSubjects(BatchSubjectsBox.Text);
        if (subjects is null || subjects.Count == 0)
        {
            FailureReasonText.Text = UxText.Get("UxCode_HumanConfirm_BatchSubjectsRequiredReason");
            return;
        }
        var digests = HumanConfirmPayloads.Digests(BatchDigestsBox.Text);
        var r = svc.Batch(subjects, digests, PrincipalIdBox.Text, PrincipalNameBox.Text, PrincipalRoleBox.Text,
            ReasonBox.Text, ConfirmCheck.IsChecked == true);
        if (!r.Ok)
        {
            ShowError(r);
            BatchStatusList.Items.Add(UxText.Get("UxCode_HumanConfirm_BlockedBatchRejectedLine"));
            AutomationProperties.SetName(BatchStatusList, UxText.Get("UxCode_HumanConfirm_BlockedBatchRejectedName"));
            return;
        }
        var c = HumanConfirmViewParser.Operation(r) ?? new HumanConfirmOperationView();
        _vm.AcceptOperation(c);
        BatchStatusList.Items.Add(UxText.Format("UxCode_HumanConfirm_BatchLine", c.BatchId, c.Count, c.Already, c.Method));
        foreach (var s in c.Subjects)
        {
            BatchStatusList.Items.Add(UxText.Format("UxCode_HumanConfirm_ConfirmedSubjectLine", s.Kind, s.Id, s.Digest,
                c.Principal.Name, c.Principal.Id));
        }
        GateDecisionText.Text = UxText.Format("UxCode_HumanConfirm_BatchCompleteLine", c.Count, c.BatchId);
        AutomationProperties.SetName(BatchStatusList, UxText.Format("UxCode_HumanConfirm_BatchStatusName", BatchStatusList.Items.Count));
    }

    // ---------------------------------------------------------------- gate

    private void OnGate(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.HumanConfirm;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_HumanConfirm_ServiceNotReady"); return; }
        var action = string.IsNullOrWhiteSpace(GateActionBox.Text) ? "export" : GateActionBox.Text.Trim();
        var sub = SingleSubject();
        if (sub is null) { FailureReasonText.Text = UxText.Get("UxCode_HumanConfirm_GateSubjectRequiredReason"); return; }
        var r = svc.Gate(action, HumanConfirmPayloads.Subjects(sub));
        if (!r.Ok) { ShowError(r); return; }
        var c = HumanConfirmViewParser.Gate(r) ?? new HumanConfirmGateView();
        _vm.AcceptGate(c);
        var decision = c.Decision;
        GateDecisionText.Text = UxText.Format("UxCode_HumanConfirm_GateDecisionLine", c.Action, decision,
            c.Allowed, c.Blocked, c.Summary?.Missing ?? "", c.Summary?.Confirmed ?? "", c.Summary?.NonAi ?? "",
            c.Reasons, c.GateDigest);
        BatchStatusList.Items.Clear();
        foreach (var s in c.Subjects)
        {
            var state = s.State;
            var label = state == "confirmed" ? UxText.Get("UxCode_HumanConfirm_StateConfirmed") : state == "non_ai" ? UxText.Get("UxCode_HumanConfirm_StateNonAi")
                : state == "invalid_confirmation" ? UxText.Get("UxCode_HumanConfirm_StateTampered") : UxText.Get("UxCode_HumanConfirm_StateMissing");
            BatchStatusList.Items.Add("[" + label + "] " + s.Subject.Kind + ":" + s.Subject.Id +
                " digest=" + s.Subject.Digest + " · ai_origin=" + s.AiOrigin + " · " + s.Reason);
            foreach (var cf in s.Confirmations)
                BatchStatusList.Items.Add(UxText.Format("UxCode_HumanConfirm_GateConfirmationLine", cf.Principal.Name, cf.Principal.Id,
                    cf.Principal.Role, cf.At, cf.Reason, cf.Method));
        }
        if (decision == "blocked")
            FailureReasonText.Text = UxText.Get("UxCode_HumanConfirm_BlockedGateReason");
        AutomationProperties.SetName(GateDecisionText, UxText.Get("UxCode_HumanConfirm_GateDecisionNamePrefix") + GateDecisionText.Text);
    }

    private void OnGateApply(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.HumanConfirm;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_HumanConfirm_ServiceNotReady"); return; }
        var action = string.IsNullOrWhiteSpace(GateActionBox.Text) ? "deliver" : GateActionBox.Text.Trim();
        var sub = SingleSubject();
        if (sub is null) { FailureReasonText.Text = UxText.Get("UxCode_HumanConfirm_GateApplySubjectRequiredReason"); return; }
        var r = svc.GateApply(action, HumanConfirmPayloads.Subjects(sub), ReasonBox.Text, ConfirmCheck.IsChecked == true, "studio");
        if (!r.Ok) { ShowError(r); return; }
        var c = HumanConfirmViewParser.GateApply(r) ?? new HumanConfirmGateApplyView();
        _vm.AcceptGateApply(c);
        GateDecisionText.Text = UxText.Format("UxCode_HumanConfirm_GateApplyLine", c.Action, c.Id, c.Already,
            c.ActionDigest, c.GateDigest);
        AutomationProperties.SetName(GateDecisionText, UxText.Get("UxCode_HumanConfirm_GateApplyNamePrefix") + GateDecisionText.Text);
    }

    // ---------------------------------------------------------------- show / verify / list

    private void OnShow(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.HumanConfirm;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_HumanConfirm_ServiceNotReady"); return; }
        var r = svc.Show(ConfirmationIdBox.Text);
        if (!r.Ok) { ShowError(r); return; }
        var c = HumanConfirmViewParser.Confirmation(r) ?? new HumanConfirmConfirmationView();
        _vm.AcceptConfirmation(c);
        ConfirmationsList.Items.Clear();
        ConfirmationsList.Items.Add(UxText.Format("UxCode_HumanConfirm_ShowConfirmationLine", c.Id, c.Principal.Name,
            c.Principal.Id, c.Principal.Role, c.Principal.Kind, c.At, c.Reason, c.Method,
            c.BatchId, c.Subject.Kind, c.Subject.Id, c.Subject.Digest, c.ConfirmationDigest));
        GateDecisionText.Text = UxText.Format("UxCode_HumanConfirm_ShowVerifiedLine", c.Id, c.Principal.Name, c.Principal.Id);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.HumanConfirm;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_HumanConfirm_ServiceNotReady"); return; }
        var r = svc.Verify(ConfirmationIdBox.Text);
        if (!r.Ok) { ShowError(r); return; }
        var c = HumanConfirmViewParser.Verify(r) ?? new HumanConfirmVerifyView();
        _vm.AcceptVerify(c);
        var ok = c.Ok;
        ConfirmationsList.Items.Clear();
        ConfirmationsList.Items.Add((ok == "true" ? UxText.Get("UxCode_HumanConfirm_ConfirmedBracket") : UxText.Get("UxCode_HumanConfirm_TamperedInvalidBracket")) + " verify ok=" + ok +
            " · confirmation_id=" + c.ConfirmationId + " · digest=" + c.ConfirmationDigest +
            " · recomputed=" + c.RecomputedDigest + " · issues=" + c.Issues.Count);
        foreach (var i in c.Issues)
            ConfirmationsList.Items.Add("   [ISSUE] " + i.Code + " " + i.Path + " " + i.Message);
        GateDecisionText.Text = ok == "true" ? UxText.Get("UxCode_HumanConfirm_VerifyOkVerdict") : UxText.Get("UxCode_HumanConfirm_VerifyFailVerdict");
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.HumanConfirm;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_HumanConfirm_ServiceNotReady"); return; }
        var r = svc.List();
        if (!r.Ok) { ShowError(r); return; }
        var c = HumanConfirmViewParser.Listing(r) ?? new HumanConfirmListView();
        _vm.AcceptList(c);
        ConfirmationsList.Items.Clear();
        ConfirmationsList.Items.Add(UxText.Format("UxCode_HumanConfirm_ListSummaryLine", c.Count, c.Batches.Count,
            c.InvalidCount, c.Ok, c.ListDigest));
        foreach (var cf in c.Confirmations)
        {
            ConfirmationsList.Items.Add(UxText.Format("UxCode_HumanConfirm_ListConfirmationLine", cf.Id, cf.Principal.Name,
                cf.Principal.Id, cf.Principal.Role, cf.At,
                cf.Reason, cf.Method, cf.Subject.Kind, cf.Subject.Id, cf.Subject.Digest));
        }
        foreach (var b in c.Batches)
            ConfirmationsList.Items.Add(UxText.Format("UxCode_HumanConfirm_ListBatchLine", b.BatchId, b.Principal.Name,
                b.Principal.Id, b.SubjectDigests.Count, b.At));
        foreach (var i in c.Invalid)
            ConfirmationsList.Items.Add(UxText.Get("UxCode_HumanConfirm_TamperedInvalidInvalidPrefix") + i.Path + " " + i.Code + ": " + i.Message);
        if (!c.OkValue)
            FailureReasonText.Text = UxText.Get("UxCode_HumanConfirm_TamperedInvalidListReason");
        AutomationProperties.SetName(ConfirmationsList, UxText.Format("UxCode_HumanConfirm_ConfirmationsListName", ConfirmationsList.Items.Count));
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        ErrorText.Text = "";
        FailureReasonText.Text = UxText.Get("UxCode_HumanConfirm_HelpText");
        AutomationProperties.SetName(FailureReasonText, UxText.Get("UxCode_HumanConfirm_HelpNamePrefix") + FailureReasonText.Text);
    }
}
