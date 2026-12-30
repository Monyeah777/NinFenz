using System;
using System.Collections.Generic;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.Candidates;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-46 候选区与真源隔离 Studio 页（静态面）：经 CandidatesService 调同一核心 op
/// candidate-list / show / diff / verify / submit / accept / reject / revise / discard。
/// 候选卡显示 candidate_id/batch_id/status/revision/target/baseline_digest/output_digest/applied_digest/validation/history/acceptance + origin(actor/model/provider/context_digest/input_refs)；
/// diff 显示 before/after 全文 + 行级 Myers hunks + baseline/after/current 摘要 + stale；
/// accept 需勾选确认+非空原因（NF-CAND-030/031），baseline 仍匹配（否则 NF-CAND-020 stale 零写）且输出有效才应用；无效→rejected 不改 target；
/// discard 整批丢弃 pending/needs_revision 且 accepted 保留；键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// A-02：读/展示路径全部经 Domain/Candidates 的 typed view/parser/VM；页面不碰 JSON 节点。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记）。
/// </summary>
public sealed partial class CandidatesPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private CandidatesPageViewModel? _vm;
    private bool _candidateIdComposing;
    private bool _reasonComposing;

    public CandidatesPage()
    {
        InitializeComponent();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        _vm = _svc.Candidates is null ? null : new CandidatesPageViewModel(_svc.Candidates);
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Get("UxCode_Candidates_RootPrefix") + (_svc.Candidates?.Root ?? UxText.Get("UxCode_Candidates_NotReadyParen")) +
            UxText.Get("UxCode_Candidates_RootReadOnlyHint");
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    // Enter that selects an IME candidate belongs to the text composition, not to submit.
    private void OnCandidateIdCompositionStarted(TextBox sender, TextCompositionStartedEventArgs args) => _candidateIdComposing = true;
    private void OnCandidateIdCompositionEnded(TextBox sender, TextCompositionEndedEventArgs args) => _candidateIdComposing = false;
    private void OnReasonCompositionStarted(TextBox sender, TextCompositionStartedEventArgs args) => _reasonComposing = true;
    private void OnReasonCompositionEnded(TextBox sender, TextCompositionEndedEventArgs args) => _reasonComposing = false;

    private void OnCandidateIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter && !_candidateIdComposing) { OnShow(sender, e); e.Handled = true; }
    }

    private void OnReasonKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Enter || _reasonComposing) return;
        var id = (CandidateIdBox.Text ?? "").Trim();
        if (id.StartsWith("cb_")) OnDiscard(sender, e);
        else if (ConfirmCheckBox.IsChecked == true) OnAccept(sender, e);
        else OnReject(sender, e);
        e.Handled = true;
    }

    private void ClearOutputs()
    {
        ErrorText.Text = "";
        VerdictText.Text = "";
        DigestText.Text = "";
        ListText.Text = "";
        CandidateCardText.Text = "";
        ProvenanceText.Text = "";
        DiffText.Text = "";
        HistoryText.Text = "";
        IssuesList.Items.Clear();
        ResetIssuesState();
    }

    private int ShowIssues(IReadOnlyList<CandidateIssue>? issues)
    {
        IssuesList.Items.Clear();
        var n = 0;
        if (issues is not null)
        {
            foreach (var i in issues)
            {
                n++;
                var rule = string.IsNullOrEmpty(i.RuleId) ? "" : " · rule=" + i.RuleId;
                IssuesList.Items.Add("[" + i.Severity + "] " + i.Code + " @ " + i.Path + rule + " — " + i.Message + " · fix: " + i.Fix);
            }
        }
        if (n == 0) ShowIssuesEmpty(UxText.Get("UxCode_Candidates_NoIssues")); else ResetIssuesState();
        return n;
    }

    private void ShowItem(CandidateItem it)
    {
        var lines = new List<string>
        {
            UxText.Get("UxCode_Candidates_CandidateCardPrefix") + it.CandidateId + " · batch=" + it.BatchId + " · label=" + it.Label + " · status=" + it.Status + " · revision=" + it.Revision,
            UxText.Get("UxCode_Candidates_TargetBaselinePrefix") + it.OutputDigest + " · after_digest=" + it.AfterDigest + " · applied_digest=" + it.AppliedDigest + " · item_digest=" + it.ItemDigest,
            "  acceptance_id=" + it.AcceptanceId + " · acceptance_digest=" + it.AcceptanceDigest + " · accepted_at=" + it.AcceptedAt + " · accepted_by=" + it.AcceptedBy,
        };
        if (it.Validation is { } val)
        {
            lines.Add(UxText.Get("UxCode_Candidates_ValidationPrefix") + val.Valid + " · task_checked=" + val.TaskChecked + " · task_id=" + val.TaskId + " · task_digest=" + val.TaskDigest +
                      " · issues=" + val.IssuesCount + " · checks=" + val.ChecksCount);
            foreach (var x in val.Issues) lines.Add("    issue " + x.Code + " @ " + x.Path + " — " + x.Message);
        }
        if (it.Decision is { } dec)
            lines.Add(UxText.Get("UxCode_Candidates_LatestDecisionPrefix") + dec.Action + " · by=" + dec.By + " · at=" + dec.At + " · reason=" + dec.Reason);
        CandidateCardText.Text = string.Join("\n", lines);
    }

    private void ShowProvenance(CandidateBatch batch)
    {
        var t = batch.Target;
        var o = batch.Origin;
        var lines = new List<string>
        {
            "target=" + (t?.Path ?? "") + " · baseline_digest=" + (t?.BaselineDigest ?? "") + " · baseline_bytes=" + (t?.BaselineBytes ?? "") + UxText.Get("UxCode_Candidates_SnapshotSavedSuffix"),
            "origin: actor=" + (o?.Actor ?? "") + " · provider=" + (o?.Provider ?? "") + " · model=" + (o?.ModelJson ?? "null") +
                " · context_digest=" + (o?.ContextDigest ?? "") + " · session=" + (o?.Session ?? "") + " · input_refs=" + (o?.InputRefsJson ?? "[]"),
        };
        ProvenanceText.Text = string.Join("\n", lines);
    }

    private string RenderDiff(CandidateDiff diff)
    {
        var lines = new List<string>
        {
            "  diff: algorithm=" + diff.Algorithm + " · exact=" + diff.Exact + " · changed=" + diff.Changed +
                " · before_digest=" + diff.BeforeDigest + " · after_digest=" + diff.AfterDigest,
        };
        if (diff.Stats is { } st) lines.Add("  stats: +" + st.Added + " -" + st.Removed + " =" + st.Equal);
        foreach (var ho in diff.Hunks)
        {
            lines.Add("  @@ -" + ho.AStart + "," + ho.ACount + " +" + ho.BStart + "," + ho.BCount + " @@");
            foreach (var lo in ho.Lines) lines.Add("  " + lo.Op + lo.Text);
        }
        return string.Join("\n", lines);
    }

    private void OnSubmit(object sender, RoutedEventArgs e)
    {
        if (_vm is null) { ErrorText.Text = UxText.Get("UxCode_Candidates_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Candidates_TryAgainLater")); return; }
        ClearOutputs();
        var call = _vm.Submit(TargetBox.Text, OutputsBox.Text, ActorBox.Text, ModelProviderBox.Text, ModelNameBox.Text, ContextDigestBox.Text, TaskIdBox.Text);
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        ErrorText.Text = "";
        DigestText.Text = "submit: batch_id=" + r.BatchId + " · batch_digest=" + r.BatchDigest + " · candidate_ids=" + r.CandidateIdsJson + " · already=" + r.Already + " · changed=" + r.Changed + " · receipt_digest=" + r.ReceiptDigest;
        if (r.Batch is { } batch)
        {
            ShowProvenance(batch);
            var lines = new List<string>();
            foreach (var io in batch.Items)
            {
                lines.Add("  " + io.CandidateId + " [" + io.Label + "] status=" + io.Status + " rev=" + io.Revision + " valid=" + (io.Validation?.Valid ?? "") + " output_digest=" + io.OutputDigest);
                if (io.Diff is { } df) lines.Add(RenderDiff(df));
            }
            CandidateCardText.Text = string.Join("\n", lines);
            if (batch.FirstItemId is not null && CandidateIdBox.Text.Trim().Length == 0) CandidateIdBox.Text = batch.FirstItemId;
            VerdictText.Text = UxText.Get("UxCode_Candidates_CandidateWrittenPrefix") + r.BatchId + UxText.Get("UxCode_Candidates_CandidateWrittenSuffix");
        }
        ShowIssues(null);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_vm is null) { ErrorText.Text = UxText.Get("UxCode_Candidates_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Candidates_TryAgainLater")); return; }
        ClearOutputs();
        var call = _vm.List();
        if (call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        var lines = new List<string> { UxText.Format("UxCode_Candidates_CandidateCountPrefix", r.Count) + r.ListDigest + " · root=" + r.Root };
        foreach (var c in r.Candidates.OrderByDescending(c => c.Status == "pending"))
            lines.Add("  " + c.CandidateId + " [" + c.Status + "] rev=" + c.Revision + " batch=" + c.BatchId + " target=" + c.TargetPath + " model=" + c.Provider + "/" + c.ModelName + " label=" + c.Label);
        foreach (var i in r.Invalid) lines.Add("  [INVALID] " + i.Path + " " + i.Code + ": " + i.Message);
        ListText.Text = string.Join("\n", lines);
        VerdictText.Text = UxText.Format("UxCode_Polish_PendingCount", r.Candidates.Count(c => c.Status == "pending"))
            + " · " + UxText.Get("UxCode_Candidates_CandidateListReadOnlyHint");
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_vm is null) { ErrorText.Text = UxText.Get("UxCode_Candidates_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Candidates_TryAgainLater")); return; }
        ClearOutputs();
        var call = _vm.Show(CandidateIdBox.Text);
        if (call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        ErrorText.Text = call.Response.Error is null ? "" : Err(call.Response);
        if (r.Kind == "candidate")
        {
            if (r.Candidate is { } it) ShowItem(it);
            if (r.Target is { } t) { ProvenanceText.Text = "target=" + t.Path + " · baseline_digest=" + t.BaselineDigest + " · current_target_digest=" + r.CurrentTargetDigest; }
            if (r.Diff is { } df) DiffText.Text = RenderDiff(df);
            var hl = new List<string>();
            foreach (var ho in r.History) hl.Add("  #" + ho.Revision + " status=" + ho.Status + " output_digest=" + ho.OutputDigest + " archived_at=" + ho.ArchivedAt + " by=" + ho.ArchivedBy + " reason=" + ho.Reason);
            HistoryText.Text = UxText.Get("UxCode_Candidates_RevisionHistoryPrefix") + hl.Count + UxText.Get("UxCode_Candidates_RevisionHistorySuffix") + string.Join("\n", hl);
            if (r.Acceptance is { } ac) DigestText.Text = "acceptance_id=" + ac.AcceptanceId + " · acceptance_digest=" + ac.AcceptanceDigest + " · acceptance_valid=" + r.AcceptanceValid + " · applied_digest=" + ac.AppliedDigest;
            else DigestText.Text = "show: valid=" + r.Valid + " · batch_digest=" + r.BatchDigest + " · show_digest=" + r.ShowDigest + UxText.Get("UxCode_Candidates_NotAcceptedYetSuffix");
            VerdictText.Text = r.ValidTruth ? UxText.Get("UxCode_Candidates_CandidateViewVerified") : UxText.Get("UxCode_Candidates_CandidateViewVerifyFailed");
            ShowIssues(r.Issues);
        }
        else
        {
            if (r.Batch is { } batch)
            {
                ShowProvenance(batch);
                var lines = new List<string> { UxText.Get("UxCode_Candidates_BatchPrefix") + r.BatchId + " · status=" + batch.Status + " · batch_digest=" + batch.BatchDigest };
                foreach (var io in batch.Items) lines.Add("  " + io.CandidateId + " [" + io.Status + "] rev=" + io.Revision + " output_digest=" + io.OutputDigest);
                CandidateCardText.Text = string.Join("\n", lines);
            }
            DigestText.Text = "show: valid=" + r.Valid + " · batch_digest=" + r.BatchDigest + " · show_digest=" + r.ShowDigest;
            VerdictText.Text = UxText.Get("UxCode_Candidates_BatchViewReadOnly");
            ShowIssues(r.Issues);
        }
    }

    private void OnDiff(object sender, RoutedEventArgs e)
    {
        if (_vm is null) { ErrorText.Text = UxText.Get("UxCode_Candidates_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Candidates_TryAgainLater")); return; }
        ClearOutputs();
        var call = _vm.Diff(CandidateIdBox.Text);
        if (call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        ErrorText.Text = "";
        var lines = new List<string>
        {
            UxText.Get("UxCode_Candidates_CandidatePrefix") + r.CandidateId + UxText.Get("UxCode_Candidates_AgainstTargetPrefix") + r.TargetPath + UxText.Get("UxCode_Candidates_ComparisonStatusPrefix") + r.Status + " · revision=" + r.Revision + " · changed=" + r.Changed + " · stale=" + r.Stale,
            "  baseline_digest=" + r.BaselineDigest + " · after_digest=" + r.AfterDigest + " · current_target_digest=" + r.CurrentTargetDigest,
            UxText.Get("UxCode_Candidates_BeforeBaselineHeader"),
            r.Before,
            UxText.Get("UxCode_Candidates_AfterCandidateHeader"),
            r.HasAfter ? r.After : UxText.Get("UxCode_Candidates_NoValidText"),
        };
        if (r.Diff is { } df) lines.Add(RenderDiff(df));
        DiffText.Text = string.Join("\n", lines);
        DigestText.Text = "diff_digest=" + r.DiffDigest;
        VerdictText.Text = r.StaleTruth ? UxText.Get("UxCode_Candidates_StaleVerdict") : UxText.Get("UxCode_Candidates_FreshVerdict");
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_vm is null) { ErrorText.Text = UxText.Get("UxCode_Candidates_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Candidates_TryAgainLater")); return; }
        ClearOutputs();
        var call = _vm.Verify(CandidateIdBox.Text);
        if (call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        ErrorText.Text = call.Response.Error is null ? "" : Err(call.Response);
        var lines = new List<string> { UxText.Get("UxCode_Candidates_VerifyOkPrefix") + r.Ok + " · checked=" + r.Checked + " · verify_digest=" + r.VerifyDigest };
        foreach (var bo in r.Batches)
        {
            lines.Add("  batch " + bo.BatchId + " valid=" + bo.Valid + " digest_match=" + bo.BatchDigestMatch + " (" + bo.Path + ")");
            foreach (var io in bo.Items)
                lines.Add("    " + io.CandidateId + " [" + io.Status + "] valid=" + io.Valid + " item_digest_match=" + io.ItemDigestMatch + " target==baseline:" + io.TargetMatchesBaseline + " target==applied:" + io.TargetMatchesApplied + " acceptance_ok=" + io.AcceptanceOk);
        }
        ListText.Text = string.Join("\n", lines);
        var n = ShowIssues(r.Issues);
        VerdictText.Text = n == 0 ? UxText.Get("UxCode_Candidates_VerifyPassed") : UxText.Get("UxCode_Candidates_VerifyFailedPrefix") + n + UxText.Get("UxCode_Candidates_VerifyFailedIssueSuffix");
    }

    private void OnAccept(object sender, RoutedEventArgs e)
    {
        if (_vm is null) { ErrorText.Text = UxText.Get("UxCode_Candidates_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Candidates_TryAgainLater")); return; }
        ClearOutputs();
        if (ConfirmCheckBox.IsChecked != true) { ErrorText.Text = UxText.Get("UxCode_Candidates_AcceptNeedsConfirm"); return; }
        if (string.IsNullOrWhiteSpace(ReasonBox.Text)) { ErrorText.Text = UxText.Get("UxCode_Candidates_AcceptNeedsReason"); return; }
        var call = _vm.Accept(CandidateIdBox.Text, true, ReasonBox.Text);
        if (call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        ShowIssues(r.Issues);
        if (call.Response.Error is null && r.OkTruth)
        {
            ErrorText.Text = "";
            if (r.Candidate is { } it) ShowItem(it);
            DigestText.Text = "accept: acceptance_id=" + r.AcceptanceId + " · acceptance_digest=" + r.AcceptanceDigest + " · acceptance_path=" + r.AcceptancePath + " · applied_digest=" + r.AppliedDigest + " · already=" + r.Already + " · changed=" + r.Changed + " · receipt_digest=" + r.ReceiptDigest;
            if (r.Diff is { } df) DiffText.Text = RenderDiff(df);
            VerdictText.Text = UxText.Get("UxCode_Candidates_AcceptedPrefix") + r.CandidateId + UxText.Get("UxCode_Candidates_AcceptedMiddle") + (r.Target?.Path ?? "") + UxText.Get("UxCode_Candidates_AcceptedSuffix");
        }
        else
        {
            ErrorText.Text = Err(call.Response);
            if (r.Candidate is { } it) ShowItem(it);
            DigestText.Text = "accept rejected: status=" + r.Status + " · applied=" + r.Applied + " · batch_digest=" + r.BatchDigest + " · receipt_digest=" + r.ReceiptDigest;
            VerdictText.Text = UxText.Get("UxCode_Candidates_RejectedInvalidOutput");
        }
    }

    private void OnReject(object sender, RoutedEventArgs e)
    {
        if (_vm is null) { ErrorText.Text = UxText.Get("UxCode_Candidates_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Candidates_TryAgainLater")); return; }
        ClearOutputs();
        if (string.IsNullOrWhiteSpace(ReasonBox.Text)) { ErrorText.Text = UxText.Get("UxCode_Candidates_RejectNeedsReason"); return; }
        var call = _vm.Reject(CandidateIdBox.Text, ReasonBox.Text);
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        if (r.Candidate is { } it) ShowItem(it);
        DigestText.Text = "reject: candidate_id=" + r.CandidateId + " · status=" + r.Status + " · already=" + r.Already + " · changed=" + r.Changed + " · receipt_digest=" + r.ReceiptDigest;
        VerdictText.Text = UxText.Get("UxCode_Candidates_RejectedVerdict");
        ShowIssues(null);
    }

    private void OnRevise(object sender, RoutedEventArgs e)
    {
        if (_vm is null) { ErrorText.Text = UxText.Get("UxCode_Candidates_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Candidates_TryAgainLater")); return; }
        ClearOutputs();
        if (string.IsNullOrWhiteSpace(ReasonBox.Text)) { ErrorText.Text = UxText.Get("UxCode_Candidates_ReviseNeedsReason"); return; }
        var call = _vm.Revise(CandidateIdBox.Text, string.IsNullOrWhiteSpace(ReviseOutputBox.Text) ? null : ReviseOutputBox.Text, ReasonBox.Text);
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        if (r.Candidate is { } it) ShowItem(it);
        var hist = r.Candidate;
        var hl = new List<string>();
        if (hist is not null) foreach (var ho in hist.History) hl.Add("  #" + ho.Revision + " status=" + ho.Status + " output_digest=" + ho.OutputDigest);
        HistoryText.Text = UxText.Get("UxCode_Candidates_RevisionHistoryPrefix") + (hist?.HistoryCount ?? 0) + UxText.Get("UxCode_Candidates_RevisionHistorySuffix") + string.Join("\n", hl);
        if (r.Diff is { } df) DiffText.Text = RenderDiff(df);
        DigestText.Text = "revise: candidate_id=" + r.CandidateId + " · status=" + r.Status + " · revision=" + r.Revision + " · history_count=" + r.HistoryCount + " · already=" + r.Already + " · changed=" + r.Changed + " · receipt_digest=" + r.ReceiptDigest;
        VerdictText.Text = r.Status == "needs_revision" ? UxText.Get("UxCode_Candidates_NeedsRevisionVerdict") : UxText.Get("UxCode_Candidates_RevisedVerdict");
        ShowIssues(null);
    }

    private void OnDiscard(object sender, RoutedEventArgs e)
    {
        if (_vm is null) { ErrorText.Text = UxText.Get("UxCode_Candidates_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Candidates_TryAgainLater")); return; }
        ClearOutputs();
        if (string.IsNullOrWhiteSpace(ReasonBox.Text)) { ErrorText.Text = UxText.Get("UxCode_Candidates_DiscardNeedsReason"); return; }
        var call = _vm.Discard(CandidateIdBox.Text, ReasonBox.Text);
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        DigestText.Text = "discard: batch_id=" + r.BatchId + " · discarded=" + r.DiscardedIdsJson + " · kept=" + r.KeptIdsJson + " · accepted_kept=" + r.AcceptedIdsJson + " · already=" + r.Already + " · changed=" + r.Changed + " · batch_digest=" + r.BatchDigest;
        VerdictText.Text = UxText.Get("UxCode_Candidates_DiscardDoneVerdict");
        ShowIssues(null);
    }
}
