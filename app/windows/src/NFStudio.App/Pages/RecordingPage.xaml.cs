using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Recording;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>V6-13 录制为做法：显式开始/停止/取消，录制中可见「● 录制中 · N 步」；步骤审阅编辑/删除/恢复；check → recompile → Replay → 确认 Save。</summary>
/// <summary>A-02：读/展示/操作路径经 Domain/Recording 的 typed view model；本页不再接触 JSON 节点。</summary>
public sealed partial class RecordingPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private static readonly string[] Actions = { "slot.set", "slot.edit", "param.set", "assemble", "export" };
    private RecordingDraftView? _draft;
    private string _recId = "";

    public RecordingPage()
    {
        InitializeComponent();
        foreach (var a in Actions) ActionBox.Items.Add(a);
        ActionBox.SelectedIndex = 0;
        foreach (var f in new[] { "md", "json" }) FormatBox.Items.Add(f);
        FormatBox.SelectedIndex = 0;
        UpdateActionFields();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_Recording_RootTextFormat", _svc.Recordings?.Root ?? UxText.Get("UxCode_Recording_NotReadyParen"));
        var svc = _svc.Recordings;
        if (svc is null) return;
        if ((SlotsBox.Text ?? "").Trim().Length == 0 && TitleBox.Text is not null) TitleBox.Text = "";
        var active = new RecordingPageViewModel(svc).Active();
        if (active.Response.Ok) SetDraft(active.Value);
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.F5)
        {
            OnReplay(this, new RoutedEventArgs());
            e.Handled = true;
        }
        else if (e.Key == VirtualKey.S && (Microsoft.UI.Input.InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Control) & Windows.UI.Core.CoreVirtualKeyStates.Down) != 0)
        {
            OnSave(this, new RoutedEventArgs());
            e.Handled = true;
        }
    }

    private void OnActionChanged(object sender, SelectionChangedEventArgs e) => UpdateActionFields();

    private void UpdateActionFields()
    {
        if (SlotBox is null || ParamBox is null || ValueBox is null || FormatBox is null) return;
        var action = ActionBox?.SelectedItem as string ?? "slot.set";
        var needsSlot = action == "slot.set" || action == "slot.edit";
        var needsParam = action == "param.set";
        SlotBox.IsEnabled = needsSlot;
        ParamBox.IsEnabled = needsParam;
        ValueBox.IsEnabled = needsSlot || needsParam;
        FormatBox.IsEnabled = action == "export";
    }

    private void SetDraft(RecordingDraftView? d)
    {
        _draft = d;
        if (d is null) return;
        _recId = d.Id;
        RecordingBannerText.Text = RecordingText.Banner(d);
        EvidenceDrawer.Show("recording_id=" + _recId + " · state=" + d.State + " · recording_digest=" + d.RecordingDigest);
        StartStatusText.Text = "recording_id=" + _recId + " · state=" + d.State;
        StepsList.Items.Clear();
        foreach (var st in d.Steps) StepsList.Items.Add(RecordingText.StepLine(st));
        var saved = d.HasRecipe;
        StartButton.IsEnabled = d.State != "recording" && !saved;
        StopButton.IsEnabled = d.State == "recording";
        CancelButton.IsEnabled = d.State == "recording" || d.State == "stopped" || d.State == "compiled" || d.State == "replay_failed";
        StepButton.IsEnabled = d.State == "recording";
        EditButton.IsEnabled = !saved && d.State != "recording" && d.State != "rejected";
        RemoveButton.IsEnabled = EditButton.IsEnabled;
        RestoreButton.IsEnabled = EditButton.IsEnabled;
        RecompileButton.IsEnabled = EditButton.IsEnabled;
        CheckButton.IsEnabled = _recId.Length > 0;
        ReplayButton.IsEnabled = _recId.Length > 0 && d.State != "recording" && d.State != "rejected";
        SaveButton.IsEnabled = d.State == "replay_ok" && !saved;
        StepStatusText.Text = RecordingText.StepStatus(d);
        if (d.Replay is { } rep)
        {
            ReplayStatusText.Text = RecordingText.ReplayStatus(rep);
            ReplayList.Items.Clear();
            foreach (var row in rep.Steps) ReplayList.Items.Add(RecordingText.ReplayStepLine(row));
            IssuesText.Text = rep.Failure is { } f ? RecordingText.ReplayFailure(f) : "";
        }
        if (d.HasRedactions)
            IssuesText.Text = (IssuesText.Text ?? "") + RecordingText.RedactionsSuffix(d.Redactions);
    }

    private RecordingStepView? SelectedStep()
    {
        var idx = StepsList.SelectedIndex;
        if (_draft is null || idx < 0) return null;
        return idx < _draft.StepSlots.Count ? _draft.StepSlots[idx] : null;
    }

    private void OnStepSelected(object sender, SelectionChangedEventArgs e)
    {
        var st = SelectedStep();
        if (st is null) { StepDetailText.Text = ""; return; }
        StepDetailText.Text = RecordingText.StepDetail(st);
        ReviewLabelBox.Text = st.Label;
        ReviewValueBox.Text = st.Action == "slot.set" || st.Action == "slot.edit" || st.Action == "param.set" ? st.ReviewValue : "";
    }

    private bool TrySeq(out int seq)
    {
        seq = 0;
        var st = SelectedStep();
        if (st is null) return false;
        return int.TryParse(st.Seq, out seq) && seq > 0;
    }

    private void OnStart(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Recordings;
        if (svc is null) { StartStatusText.Text = UxText.Format("UxCode_Recording_CoreNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Recording_TryAgainLater")); return; }
        var slots = new Dictionary<string, string>();
        foreach (var line in (SlotsBox.Text ?? "").Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var i = line.IndexOf('=');
            if (i > 0) slots[line[..i].Trim()] = line[(i + 1)..];
        }
        var call = new RecordingPageViewModel(svc).Start((TitleBox.Text ?? "").Trim(), (OrderIdBox.Text ?? "").Trim(), slots);
        if (!call.Response.Ok) { StartStatusText.Text = UxText.Format("UxCode_Recording_StartFailedFormat", Err(call.Response)); return; }
        SetDraft(call.Value);
        StartStatusText.Text = UxText.Format("UxCode_Recording_StartedFormat", _recId);
    }

    private void OnStop(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Recordings;
        if (svc is null || _recId.Length == 0) { StartStatusText.Text = UxText.Get("UxCode_Recording_StartRecordingFirst"); return; }
        var call = new RecordingPageViewModel(svc).Stop(_recId);
        if (!call.Response.Ok) { StartStatusText.Text = UxText.Format("UxCode_Recording_StopFailedFormat", Err(call.Response)); return; }
        SetDraft(call.Value);
        StartStatusText.Text = UxText.Get("UxCode_Recording_StoppedStatus");
    }

    private void OnCancel(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Recordings;
        if (svc is null || _recId.Length == 0) { StartStatusText.Text = UxText.Get("UxCode_Recording_StartRecordingFirst"); return; }
        var call = new RecordingPageViewModel(svc).Cancel(_recId);
        if (!call.Response.Ok) { StartStatusText.Text = UxText.Format("UxCode_Recording_CancelFailedFormat", Err(call.Response)); return; }
        SetDraft(call.Value);
        StartStatusText.Text = UxText.Get("UxCode_Recording_CanceledStatus");
    }

    private void OnStep(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Recordings;
        if (svc is null || _recId.Length == 0) { StepStatusText.Text = UxText.Get("UxCode_Recording_StartRecordingFirstStart"); return; }
        var action = ActionBox.SelectedItem as string ?? "slot.set";
        var call = new RecordingPageViewModel(svc).Step(_recId, action, SlotBox.Text ?? "", ParamBox.Text ?? "",
            ValueBox.Text ?? "", FormatBox.SelectedItem as string ?? "md", (LabelBox.Text ?? "").Trim());
        if (!call.Response.Ok) { StepStatusText.Text = UxText.Format("UxCode_Recording_StepFailedFormat", Err(call.Response)); return; }
        SetDraft(call.Value);
        StepStatusText.Text = UxText.Get("UxCode_Recording_StepRecordedStatus");
        ValueBox.Text = "";
        LabelBox.Text = "";
    }

    private void OnEdit(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Recordings;
        if (svc is null || _recId.Length == 0) { ReviewStatusText.Text = UxText.Get("UxCode_Recording_StartAndStopFirst"); return; }
        if (!TrySeq(out var seq)) { ReviewStatusText.Text = UxText.Get("UxCode_Recording_SelectStepFirst"); return; }
        var st = SelectedStep();
        var label = (ReviewLabelBox.Text ?? "").Trim();
        var val = ReviewValueBox.Text ?? "";
        var call = new RecordingPageViewModel(svc).Edit(_recId, seq, label, val, st?.Action == "param.set");
        if (!call.Response.Ok) { ReviewStatusText.Text = UxText.Format("UxCode_Recording_EditFailedFormat", Err(call.Response)); return; }
        SetDraft(call.Value);
        ReviewStatusText.Text = UxText.Format("UxCode_Recording_EditDoneFormat", seq);
    }

    private void OnRemove(object sender, RoutedEventArgs e) => DecideSimple("remove");
    private void OnRestore(object sender, RoutedEventArgs e) => DecideSimple("restore");

    private void DecideSimple(string action)
    {
        var svc = _svc.Recordings;
        if (svc is null || _recId.Length == 0) { ReviewStatusText.Text = UxText.Get("UxCode_Recording_StartAndStopFirst"); return; }
        if (!TrySeq(out var seq)) { ReviewStatusText.Text = UxText.Get("UxCode_Recording_SelectStepFirst"); return; }
        var call = new RecordingPageViewModel(svc).Decide(_recId, seq, action);
        if (!call.Response.Ok) { ReviewStatusText.Text = UxText.Format("UxCode_Recording_ActionFailedFormat", action, Err(call.Response)); return; }
        SetDraft(call.Value);
        ReviewStatusText.Text = UxText.Format("UxCode_Recording_DecideDoneFormat", action, seq);
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Recordings;
        if (svc is null || _recId.Length == 0) { CheckStatusText.Text = UxText.Get("UxCode_Recording_StartRecordingFirst"); return; }
        var call = new RecordingPageViewModel(svc).Check(_recId);
        if (!call.Response.Ok) { CheckStatusText.Text = UxText.Format("UxCode_Recording_CheckCallFailedFormat", Err(call.Response)); return; }
        var rep = call.Value ?? new RecordingCheckView();
        CheckStatusText.Text = RecordingText.CheckStatus(rep);
        IssuesText.Text = RecordingText.CheckIssues(rep);
    }

    private void OnRecompile(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Recordings;
        if (svc is null || _recId.Length == 0) { CheckStatusText.Text = UxText.Get("UxCode_Recording_StartRecordingFirst"); return; }
        var call = new RecordingPageViewModel(svc).Recompile(_recId);
        if (!call.Response.Ok) { CheckStatusText.Text = UxText.Format("UxCode_Recording_RecompileFailedFormat", Err(call.Response)); return; }
        SetDraft(call.Value);
        CheckStatusText.Text = UxText.Get("UxCode_Recording_RecompileDoneStatus");
    }

    private void OnReplay(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Recordings;
        if (svc is null || _recId.Length == 0) { ReplayStatusText.Text = UxText.Get("UxCode_Recording_StartRecordingFirst"); return; }
        if (ConfirmSaveCheck.IsChecked != true) { ReplayStatusText.Text = UxText.Get("UxCode_Recording_ReplayConfirmRequired"); return; }
        var call = new RecordingPageViewModel(svc).Replay(_recId, true);
        if (!call.Response.Ok) { ReplayStatusText.Text = UxText.Format("UxCode_Recording_ReplayCallFailedFormat", Err(call.Response)); return; }
        var result = call.Value ?? new RecordingReplayResultView();
        var report = result.Report;
        if (result.Draft is { } upd) SetDraft(upd);
        if (report is null) { ReplayStatusText.Text = UxText.Get("UxCode_Recording_ReplayNoReport"); return; }
        ReplayStatusText.Text = RecordingText.ReplayStatus(report, true);
        ReplayList.Items.Clear();
        foreach (var row in report.Steps) ReplayList.Items.Add(RecordingText.ReplayStepLine(row));
        IssuesText.Text = report.Failure is { } f
            ? RecordingText.ReplayFailure(f, true)
            : (report.Ok ? UxText.Get("UxCode_Recording_ReplayPassedStatus") : "");
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Recordings;
        if (svc is null || _recId.Length == 0) { SaveStatusText.Text = UxText.Get("UxCode_Recording_StartRecordingFirst"); return; }
        if (ConfirmSaveCheck.IsChecked != true) { SaveStatusText.Text = UxText.Get("UxCode_Recording_SaveConfirmRequired"); return; }
        var call = new RecordingPageViewModel(svc).Save(_recId, true);
        if (!call.Response.Ok) { SaveStatusText.Text = UxText.Format("UxCode_Recording_SaveFailedFormat", Err(call.Response)); return; }
        var r = call.Value ?? new RecordingSaveResultView();
        if (r.Draft is { } upd) SetDraft(upd);
        SaveStatusText.Text = RecordingText.SaveStatus(r);
    }
}