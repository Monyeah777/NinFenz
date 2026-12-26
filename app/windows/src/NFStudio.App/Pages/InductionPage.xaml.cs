using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Induction;
using NFStudio.App.Core.Domain.Ui;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-12 样例→做法反推向导：样张起步 → 逐条候选接受/修改/丢弃 → 空输入同形校验 → 显式确认入库。
/// A-02：读/展示/操作路径经 Domain/Induction 的 typed view model；本页不再接触 JSON 节点。
/// </summary>
public sealed partial class InductionPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private InductionPageViewModel? _vm;
    private InductionDraftView? _draft;
    private readonly List<InductionCandidateView> _cands = new();
    private string _indId = "";
    private string _lastDigest = "";

    public InductionPage()
    {
        InitializeComponent();
        foreach (var x in new[] { "text", "list", "table", "code", "json" }) KindBox.Items.Add(x);
        KindBox.SelectedIndex = 0;
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        _vm = _svc.Inductions is { } ind ? new InductionPageViewModel(ind) : null;
        RootText.Text = UxText.Format("UxCode_Induction_RootTextFormat",
            _svc.Inductions?.Root ?? UxText.Get("UxCode_Induction_RootNotReady"));
    }

    private InductionPageViewModel? Vm(InductionService? svc) =>
        svc is null ? null : (_vm ??= new InductionPageViewModel(svc));

    private void OnStart(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Inductions;
        if (svc is null) { DraftStatusText.Text = UxText.Format("UxCode_Induction_CoreNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Induction_RetryLater")); ErrorState.Show(PageStates.InductionCoreNotReady(_svc.Error)); return; }
        ErrorState.Hide();
        var paths = (SamplesBox.Text ?? "").Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        if (paths.Length == 0) { DraftStatusText.Text = UxText.Get("UxCode_Induction_StartNeedsSampleFiles"); return; }
        var vm = Vm(svc);
        if (vm is null) return;
        var call = vm.Start(paths, (TitleBox.Text ?? "").Trim());
        if (!call.Response.Ok) { DraftStatusText.Text = UxText.Format("UxCode_Induction_StartFailedFormat", Err(call.Response)); ErrorState.Show(PageStates.InductionStartFailed(Err(call.Response))); return; }
        SetDraft(call.Value);
        DraftStatusText.Text = InductionText.StartStatus(_draft, _cands.Count);
    }

    private void SetDraft(InductionDraftView? d)
    {
        _draft = d;
        if (d is null) return;
        _indId = d.Id;
        DigestText.Text = InductionText.DigestLine(d);
        CandidatesList.Items.Clear();
        _cands.Clear();
        foreach (var c in d.Candidates)
        {
            _cands.Add(c);
            CandidatesList.Items.Add(InductionText.CandidateLine(c));
        }
        if (_cands.Count > 0 && CandidatesList.SelectedIndex < 0) CandidatesList.SelectedIndex = 0;
        UpdateDetail();
    }

    private InductionCandidateView? SelectedCandidate()
    {
        var idx = CandidatesList.SelectedIndex;
        if (idx < 0 || idx >= _cands.Count) return null;
        return _cands[idx];
    }

    private void OnCandidateSelected(object sender, SelectionChangedEventArgs e) => UpdateDetail();

    private void UpdateDetail()
    {
        var c = SelectedCandidate();
        if (c is null)
        {
            CandidateDetailText.Text = UxText.Get("UxCode_Induction_EmptyDetailHint");
            EvidenceText.Text = "";
            return;
        }
        var p = c.Proposal;
        CandidateDetailText.Text = InductionText.CandidateDetail(c);
        EvidenceText.Text = InductionText.EvidenceLine(c);
        ProposalEditBox.Text = p.CompactText;
        NameBox.Text = p.Text("name").Length > 0 ? p.Text("name") : p.Text("label");
        if (p.Text("kind").Length > 0)
        {
            var ki = KindBox.Items.IndexOf(p.Text("kind"));
            if (ki >= 0) KindBox.SelectedIndex = ki;
        }
        RequiredCheck.IsChecked = p.Flag("required");
        ExamplesBox.Text = p.ExamplesText;
        LabelBox.Text = p.Text("label");
        LevelBox.Text = p.Text("level");
    }

    private void OnAccept(object sender, RoutedEventArgs e) => Decide("accept");

    private void OnReject(object sender, RoutedEventArgs e) => Decide("reject");

    private void Decide(string action)
    {
        var svc = _svc.Inductions;
        if (svc is null || _indId.Length == 0) { DecideStatusText.Text = UxText.Get("UxCode_Induction_LoadSamplesFirst"); return; }
        var c = SelectedCandidate();
        if (c is null) { DecideStatusText.Text = UxText.Get("UxCode_Induction_SelectCandidateFirst"); return; }
        var cid = c.Cid;
        var vm = Vm(svc);
        if (vm is null) return;
        var call = action == "accept" ? vm.Accept(_indId, cid) : vm.Reject(_indId, cid);
        if (!call.Response.Ok) { DecideStatusText.Text = UxText.Format("UxCode_Induction_DecideFailedFormat", action, Err(call.Response)); return; }
        SetDraft(call.Value);
        DecideStatusText.Text = InductionText.DecideStatus(action, cid);
    }

    private void OnEdit(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Inductions;
        if (svc is null || _indId.Length == 0) { DecideStatusText.Text = UxText.Get("UxCode_Induction_LoadSamplesFirst"); return; }
        var c = SelectedCandidate();
        if (c is null) { DecideStatusText.Text = UxText.Get("UxCode_Induction_SelectCandidateFirst"); return; }
        var cid = c.Cid;
        var parsed = InductionProposal.TryParse(ProposalEditBox.Text ?? "", out var p, out var jsonError);
        if (parsed == InductionProposalParse.InvalidJson) { DecideStatusText.Text = UxText.Format("UxCode_Induction_ProposalInvalidJsonFormat", jsonError); return; }
        if (parsed != InductionProposalParse.Ok || p is null) { DecideStatusText.Text = UxText.Get("UxCode_Induction_ProposalMustBeObject"); return; }
        var kind = c.Kind;
        if (kind == "slot")
        {
            var nm = (NameBox.Text ?? "").Trim();
            if (nm.Length > 0) p.SetName(nm);
            p.SetKind(KindBox.SelectedItem as string ?? p.Text("kind"));
            p.SetRequired(RequiredCheck.IsChecked == true);
            var rawEx = (ExamplesBox.Text ?? "").Trim();
            if (rawEx.Length > 0 && !p.TrySetExamples(rawEx, out var exError)) { DecideStatusText.Text = exError; return; }
        }
        else if (kind == "structure" && p.Text("node") == "Header")
        {
            var label = (LabelBox.Text ?? "").Trim();
            if (label.Length > 0) p.SetLabel(label);
            if (int.TryParse((LevelBox.Text ?? "").Trim(), out var lv)) p.SetLevel(lv);
        }
        var vm = Vm(svc);
        if (vm is null) return;
        var call = vm.Edit(_indId, cid, p);
        if (!call.Response.Ok) { DecideStatusText.Text = UxText.Format("UxCode_Induction_EditFailedFormat", Err(call.Response)); return; }
        SetDraft(call.Value);
        var c2 = _cands.FirstOrDefault(x => x.Cid == cid);
        DecideStatusText.Text = InductionText.EditStatus(cid, c2);
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Inductions;
        if (svc is null) { CheckStatusText.Text = UxText.Get("UxCode_Induction_LoadSamplesFirst"); ErrorState.Show(PageStates.InductionCoreNotReady(_svc.Error)); return; }
        if (_indId.Length == 0) { CheckStatusText.Text = UxText.Get("UxCode_Induction_LoadSamplesFirst"); return; }
        var vm = Vm(svc);
        if (vm is null) return;
        var call = vm.Check(_indId, FromLibraryCheck.IsChecked == true);
        if (!call.Response.Ok) { CheckStatusText.Text = UxText.Format("UxCode_Induction_CheckCallFailedFormat", Err(call.Response)); ErrorState.Show(PageStates.InductionCheckFailed(Err(call.Response))); return; }
        ErrorState.Hide();
        var result = call.Value;
        var report = result?.Report;
        if (result?.Draft is not null) SetDraft(result.Draft);
        if (report is null) { CheckStatusText.Text = UxText.Get("UxCode_Induction_CheckNoReport"); return; }
        _lastDigest = report.InductionDigest;
        CheckStatusText.Text = InductionText.CheckStatus(report);
        ShapePreviewText.Text = InductionText.ShapePreview(report);
        IssuesList.Items.Clear();
        HideNoIssues();
        foreach (var it in report.Issues) IssuesList.Items.Add(InductionText.IssueLine(it));
        if (IssuesList.Items.Count == 0) ShowNoIssues();
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Inductions;
        if (svc is null || _indId.Length == 0) { ApplyStatusText.Text = UxText.Get("UxCode_Induction_LoadSamplesFirst"); return; }
        if (ConfirmApplyCheck.IsChecked != true) { ApplyStatusText.Text = UxText.Get("UxCode_Induction_ConfirmApplyRequired"); return; }
        var vm = Vm(svc);
        if (vm is null) return;
        var call = vm.Apply(_indId, _lastDigest.Length > 0 ? _lastDigest : null, confirm: true);
        if (!call.Response.Ok) { ApplyStatusText.Text = UxText.Format("UxCode_Induction_ApplyRejectedFormat", Err(call.Response)); return; }
        var r = call.Value ?? new InductionApplyView();
        ApplyStatusText.Text = InductionText.ApplyStatus(r);
        AppliedText.Text = InductionText.AppliedText(r);
        if (r.Draft is not null) SetDraft(r.Draft);
    }
}
