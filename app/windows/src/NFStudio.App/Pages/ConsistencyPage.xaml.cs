using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Consistency;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-33 形态间一致性检查 Studio 页：policy list/show 只读；check 只读；report save 需勾选确认；report list/show/verify 只读。
/// 每 unit 状态只用文字标签 [CONSISTENT]/[MISMATCH]/[MISSING]/[UNKNOWN]（不只颜色）；三形态 observations（longform/cards/qa）显示 path/state/found/expected；
/// mismatch 定位 unit/form/path/expected/found；修复按钮按 report.repairs 的 action 调既有 CardService/ProjectionService/QaService 的 reset/reproject/edit（全部需勾选确认），
/// 不新造写正文路径、不静默改用户内容；修复后自动重跑只读 check。报告保存内容寻址不覆盖旧报告，旧报告可 show/verify 并标 current/stale。
/// 全部经 ConsistencyService 调同一 core op（与 CLI/MCP 同 report_digest/mismatches/repairs）；键盘：列表回车/按钮 AccessKey；读屏 AutomationProperties.Name/LiveSetting。
/// 本机 WinUI 构建/UI smoke 未实跑时在方案 §10 如实登记。
/// A-02：响应统一经 ConsistencyViewParser 解析为 Domain/Consistency typed view；本页不接触 JSON 节点。
/// </summary>
public sealed partial class ConsistencyPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private ConsistencyPageViewModel? _vm;
    private readonly List<ConsistencyReportUnitView> _units = new();
    private readonly List<ConsistencyMismatchView> _mismatches = new();
    private ConsistencyReportSnapshot? _lastReport;
    private string _selectedReportId = "";
    private string _selectedPolicyId = "";

    public ConsistencyPage()
    {
        InitializeComponent();
    }


    private ConsistencyPageViewModel? EnsureVm()
    {
        if (_svc.Consistency is null) return null;
        return _vm ??= new ConsistencyPageViewModel(_svc.Consistency);
    }


    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        _vm = null;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Get("UxCode_Consistency_RootPrefix") + (_svc.Consistency?.Root ?? UxText.Get("UxCode_Consistency_NotReadyParen")) +
            UxText.Get("UxCode_Consistency_RootDetails");
        RefreshPolicies();
        RefreshReports();
    }


    private void OnRefresh(object sender, RoutedEventArgs e)
    {
        RefreshPolicies();
        RefreshReports();
    }

    private void RefreshPolicies()
    {
        if (_svc.Consistency is null)
        {
            StatusText.Text = UxText.Get("UxCode_Consistency_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Consistency_TryAgainLater"));
            return;
        }
        PolicyList.Items.Clear();
        var vm = EnsureVm();
        if (vm is null) return;
        var call = vm.PolicyList();
        if (call.Value is not ConsistencyPolicyListView list)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = UxText.Get("UxCode_Consistency_PolicyListLoadFailed");
            return;
        }
        if (list.Policies is not null)
            foreach (var it in list.Policies)
            {
                if (it is null) continue;
                PolicyList.Items.Add(it.Id + " · v" + it.Version + " · valid=" + ConsistencyText.NodeText(it.Valid) +
                    " · units=" + ConsistencyText.Long(it.UnitsCount) + " · " + it.Title + " · policy_digest=" + ConsistencyText.Short(it.PolicyDigest));
            }
        if (string.IsNullOrWhiteSpace(PolicyIdBox.Text) && PolicyList.Items.Count > 0)
        {
            var line = PolicyList.Items[0]?.ToString() ?? "";
            PolicyIdBox.Text = line.Split(' ')[0];
        }
        StatusText.Text = UxText.Format("UxCode_Consistency_PolicyCountFormat", ConsistencyText.Long(list.Count));
    }

    private string SelectedPolicyId()
    {
        if (!string.IsNullOrWhiteSpace(PolicyIdBox.Text)) return PolicyIdBox.Text.Trim();
        var line = (PolicyList.SelectedItem?.ToString() ?? "").Trim();
        return line.Length == 0 ? "" : line.Split(' ')[0];
    }

    private void OnPolicySelected(object sender, SelectionChangedEventArgs e)
    {
        var id = SelectedPolicyId();
        if (id.Length > 0) PolicyIdBox.Text = id;
    }

    private void OnPolicyKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) OnPolicyShow(sender, e);
    }

    private void OnPolicyShow(object sender, RoutedEventArgs e)
    {
        if (_svc.Consistency is null) return;
        var id = SelectedPolicyId();
        if (id.Length == 0) { StatusText.Text = UxText.Get("UxCode_Consistency_SelectPolicyId"); return; }
        var vm = EnsureVm();
        if (vm is null) return;
        var call = vm.PolicyShow(id);
        if (call.Value is not ConsistencyPolicyShowView sp)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = UxText.Get("UxCode_Consistency_PolicyLoadFailed");
            return;
        }
        _selectedPolicyId = id;
        var policy = sp.Policy;
        var lines = new List<string>
        {
            "policy " + id + " · valid=" + ConsistencyText.NodeText(sp.Valid) + " · policy_digest=" + (sp.PolicyDigest ?? ""),
            "source_graph=" + (policy?.SourceGraph?.Id ?? "") + " @ " + (policy?.SourceGraph?.Digest ?? ""),
            "artifacts=" + ConsistencyText.NodeText(policy?.Artifacts)
        };
        if (policy?.Units is not null)
            foreach (var u in policy.Units)
            {
                if (u is null) continue;
                lines.Add("unit " + u.Id + " kind=" + u.Kind + " source=" + u.SourceId + " field=" + u.Field +
                    " match=" + u.Match + " normalize=" + u.Normalize + " forms=" + ConsistencyText.NodeText(u.Forms));
            }
        if (sp.Issues is not null)
            foreach (var i in sp.Issues)
            {
                if (i is null) continue;
                lines.Add("! [" + i.Code + "] " + i.Path + " " + i.Message + UxText.Get("UxCode_Consistency_IssueFixArrow") + i.Fix);
            }
        PolicyText.Text = string.Join("\n", lines);
        ErrorText.Text = ConsistencyText.Truth(sp.Valid) ? "" : string.Join("\n", lines.Where(l => l.StartsWith("! ")));
    }

    private void RefreshReports()
    {
        if (_svc.Consistency is null) return;
        ReportList.Items.Clear();
        var vm = EnsureVm();
        if (vm is null) return;
        var call = vm.ReportList();
        if (call.Value is not ConsistencyReportListView rl)
        {
            ErrorText.Text = Err(call.Response);
            return;
        }
        if (rl.Reports is not null)
            foreach (var it in rl.Reports)
            {
                if (it is null) continue;
                var sm = it.Summary;
                ReportList.Items.Add(it.Id + " · valid=" + ConsistencyText.NodeText(it.Valid) + " · passed=" + ConsistencyText.NodeText(sm?.Passed) +
                    " · units=" + ConsistencyText.Long(sm?.Units) + " mismatch=" + ConsistencyText.Long(sm?.Mismatch) + " missing=" + ConsistencyText.Long(sm?.Missing) +
                    " unknown=" + ConsistencyText.Long(sm?.Unknown) + " · policy=" + it.PolicyId + " v" + it.PolicyVersion +
                    " · report_digest=" + ConsistencyText.Short(it.ReportDigest) + " · " + (it.CreatedAt ?? ""));
            }
        StatusText.Text = UxText.Format("UxCode_Consistency_ReportHistoryFormat", ConsistencyText.Long(rl.Count));
    }

    private void OnRun(object sender, RoutedEventArgs e)
    {
        if (_svc.Consistency is null) return;
        var id = SelectedPolicyId();
        if (id.Length == 0) { StatusText.Text = UxText.Get("UxCode_Consistency_SelectPolicyId"); return; }
        var vm = EnsureVm();
        if (vm is null) return;
        var call = vm.Check(id, DeckIdBox.Text, QaSetIdBox.Text);
        if (call.Value is not ConsistencyReportSnapshot report)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = UxText.Get("UxCode_Consistency_CheckFailed");
            return;
        }
        ErrorText.Text = "";
        RenderReport(report, UxText.Get("UxCode_Consistency_CheckDonePrefix"));
    }

    private void RenderReport(ConsistencyReportSnapshot snapshot, string prefix)
    {
        _lastReport = snapshot;
        var r = snapshot.View;
        UnitList.Items.Clear();
        MismatchList.Items.Clear();
        _units.Clear();
        _mismatches.Clear();
        SummaryText.Text = BuildSummaryText(r, prefix);
        AddUnitRows(r);
        AddMismatchRows(r);
        ErrorText.Text = BuildErrorsText(r);
        StatusText.Text = BuildStatusText(r);
        UnitDetailText.Text = "";
        RepairDetailText.Text = "";
    }

    private static string BuildSummaryText(ConsistencyReportView r, string prefix)
    {
        var sm = r.Summary;
        return prefix + " · policy=" + r.PolicyId + " v" + r.PolicyVersion +
            " · passed=" + ConsistencyText.NodeText(sm?.Passed) + " · units=" + ConsistencyText.Long(sm?.Units) + " consistent=" + ConsistencyText.Long(sm?.Consistent) +
            " mismatch=" + ConsistencyText.Long(sm?.Mismatch) + " missing=" + ConsistencyText.Long(sm?.Missing) + " unknown=" + ConsistencyText.Long(sm?.Unknown) +
            " · observations=" + ConsistencyText.Long(sm?.Observations) + " matched=" + ConsistencyText.Long(sm?.Matched) + " mismatched=" + ConsistencyText.Long(sm?.Mismatched) +
            " missing_observations=" + ConsistencyText.Long(sm?.MissingObservations) + " unknown_observations=" + ConsistencyText.Long(sm?.UnknownObservations) +
            " · report_id=" + r.Id + " · report_digest=" + r.ReportDigest +
            " · " + ConsistencyText.Short12(r.SourceGraph?.CurrentDigest);
    }

    private void AddUnitRows(ConsistencyReportView r)
    {
        if (r.Units is null) return;
        foreach (var u in r.Units)
        {
            if (u is null) continue;
            _units.Add(u);
            UnitList.Items.Add(ConsistencyText.StateTag(u.State) + " " + u.UnitId + " · kind=" + u.Kind +
                " · expected=" + u.Expected + " · forms=" + ConsistencyText.NodeText(u.Forms));
        }
    }

    private void AddMismatchRows(ConsistencyReportView r)
    {
        if (r.Mismatches is null) return;
        foreach (var m in r.Mismatches)
        {
            if (m is null) continue;
            _mismatches.Add(m);
            var rep = m.Repair;
            MismatchList.Items.Add("[MISMATCH] " + m.UnitId + " form=" + m.Form + " path=" + m.Path +
                " expected=" + m.Expected + " found=" + m.Found +
                " · FIX=" + rep?.Action + " (requires_confirm=" + ConsistencyText.NodeText(rep?.RequiresConfirm) + ")");
        }
    }

    private static string BuildErrorsText(ConsistencyReportView r)
    {
        var errs = new List<string>();
        if (r.Issues is not null)
            foreach (var i in r.Issues)
            {
                if (i is null) continue;
                errs.Add("[" + i.Code + "] " + i.Path + " " + i.Message + UxText.Get("UxCode_Consistency_IssueFixArrow") + i.Fix);
            }
        if (r.Warnings is not null)
            foreach (var w in r.Warnings)
            {
                if (w is null) continue;
                errs.Add("WARN [" + w.Code + "] " + w.Path + " " + w.Message);
            }
        return string.Join("\n", errs);
    }

    private static string BuildStatusText(ConsistencyReportView r)
    {
        var sm = r.Summary;
        var status = ConsistencyText.Truth(sm?.Passed)
            ? UxText.Get("UxCode_Consistency_StatusPassed")
            : UxText.Format("UxCode_Consistency_StatusFailedFormat", ConsistencyText.Long(sm?.Mismatch), ConsistencyText.Long(sm?.Missing), ConsistencyText.Long(sm?.Unknown));
        if (r.Repairs is { Count: > 0 } reps)
            status += UxText.Format("UxCode_Consistency_RepairSuggestionsFormat", reps.Count);
        return status;
    }

    private void OnUnitSelected(object sender, SelectionChangedEventArgs e) => ShowSelectedUnit();

    private void OnUnitKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) ShowSelectedUnit();
    }

    private void ShowSelectedUnit()
    {
        var i = UnitList.SelectedIndex;
        if (i < 0 || i >= _units.Count) return;
        var u = _units[i];
        var lines = new List<string>
        {
            "unit " + u.UnitId + " · state=" + u.State + " · kind=" + u.Kind + " · field=" + u.Field +
                " · match=" + u.Match + " · normalize=" + u.Normalize + " · source_id=" + u.SourceId,
            "expected=" + u.Expected + UxText.Get("UxCode_Consistency_ExpectedTextSuffix") + u.ExpectedText
        };
        if (u.Observations is not null)
            foreach (var observation in u.Observations)
            {
                if (observation is null) continue;
                lines.Add("  [" + observation.Form + "] state=" + observation.State + " path=" + observation.Path + " field=" + observation.Field +
                    " · found=" + observation.Found + " · expected=" + observation.Expected +
                    " · artifact=" + observation.ArtifactId + " occurrence=" + observation.OccurrenceId +
                    " · digest=" + ConsistencyText.Short(observation.Digest) +
                    ((observation.Reason ?? "").Length > 0 ? " · reason=" + observation.Reason : ""));
            }
        lines.Add(UxText.Format("UxCode_Consistency_JumpLinksFormat", InputId(_lastReport, "longform"), InputId(_lastReport, "cards"), InputId(_lastReport, "qa")));
        UnitDetailText.Text = string.Join("\n", lines);
    }

    private static string InputId(ConsistencyReportSnapshot? snapshot, string form)
    {
        var inputs = snapshot?.View.Inputs;
        if (inputs is null) return "";
        foreach (var input in inputs)
        {
            if (input is null) continue;
            if (input.Form == form) return input.Id ?? "";
        }
        return "";
    }

    private void OnMismatchSelected(object sender, SelectionChangedEventArgs e) => ShowSelectedMismatch();

    private void OnMismatchKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) ShowSelectedMismatch();
    }

    private void ShowSelectedMismatch()
    {
        var i = MismatchList.SelectedIndex;
        if (i < 0 || i >= _mismatches.Count) return;
        var m = _mismatches[i];
        var rep = m.Repair;
        RepairDetailText.Text = "[MISMATCH] unit=" + m.UnitId + " form=" + m.Form + " path=" + m.Path +
            " field=" + m.Field + "\n  expected=" + m.Expected + "\n  found=" + m.Found +
            "\n  found_text=" + m.FoundText + "\n  artifact=" + m.ArtifactId + " occurrence=" + m.OccurrenceId +
            " digest=" + m.Digest +
            UxText.Get("UxCode_Consistency_RepairSuggestionActionPrefix") + rep?.Action + " op=" + rep?.Op + " requires_confirm=" + ConsistencyText.NodeText(rep?.RequiresConfirm) +
            "\n  command: " + rep?.Command + "\n  payload: " + ConsistencyText.NodeText(rep?.Payload) + "\n  why: " + rep?.Why;
    }

    private bool EnsureWritable()
    {
        if (_svc.Consistency is null) return false;
        if (ConfirmBox.IsChecked != true) { StatusText.Text = UxText.Get("UxCode_Consistency_ConfirmWriteRequired"); return false; }
        return true;
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        if (_lastReport is null) { StatusText.Text = UxText.Get("UxCode_Consistency_RunCheckBeforeSave"); return; }
        var vm = EnsureVm();
        if (vm is null) return;
        var call = vm.ReportSave(_lastReport, true);
        if (call.Value is not ConsistencyReportSaveView saved)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = UxText.Get("UxCode_Consistency_SaveFailed");
            return;
        }
        ErrorText.Text = "";
        var evidence = UxText.Get("UxCode_Consistency_SavedPrefix") + saved.ReportId + " · " + (ConsistencyText.Truth(saved.Already) ? UxText.Get("UxCode_Consistency_AlreadyIdempotent") : "saved") +
            " · path=" + saved.Path + " · report_digest=" + ConsistencyText.Short(saved.ReportDigest);
        EvidenceDrawer.Show(evidence);
        StatusText.Text = UxText.Get("UxCode_Consistency_SavedPrefix") + saved.ReportId + " · " + (ConsistencyText.Truth(saved.Already) ? UxText.Get("UxCode_Consistency_AlreadyIdempotent") : "saved") +
            " · path=" + saved.Path;
        RefreshReports();
    }

    private string SelectedReportId()
    {
        if (_selectedReportId.Length > 0) return _selectedReportId;
        var line = (ReportList.SelectedItem?.ToString() ?? "").Trim();
        return line.Length == 0 ? "" : line.Split(' ')[0];
    }

    private void OnReportSelected(object sender, SelectionChangedEventArgs e)
    {
        var line = (ReportList.SelectedItem?.ToString() ?? "").Trim();
        if (line.Length > 0) _selectedReportId = line.Split(' ')[0];
    }

    private void OnReportKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) OnShowSaved(sender, e);
    }

    private void OnShowSaved(object sender, RoutedEventArgs e)
    {
        if (_svc.Consistency is null) return;
        var id = SelectedReportId();
        if (id.Length == 0) { StatusText.Text = UxText.Get("UxCode_Consistency_SelectReportToShow"); return; }
        var vm = EnsureVm();
        if (vm is null) return;
        var call = vm.ReportShow(id);
        var sh = call.Value;
        if (sh?.Report is not ConsistencyReportSnapshot report)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = UxText.Get("UxCode_Consistency_SavedReportLoadFailed");
            return;
        }
        ErrorText.Text = "";
        RenderReport(report, UxText.Get("UxCode_Consistency_SavedReportPrefix") + id + " · valid=" + ConsistencyText.NodeText(sh.Valid) + " · current=" + ConsistencyText.NodeText(sh.Current) + " · stale=" + ConsistencyText.NodeText(sh.Stale));
        if (ConsistencyText.Truth(sh.Stale))
        {
            var reasons = new List<string>();
            if (sh.StaleReasons is not null)
                foreach (var reason in sh.StaleReasons)
                {
                    if (reason is null) continue;
                    reasons.Add("[STALE] " + reason.Message + " → " + reason.Fix);
                }
            ErrorText.Text = string.Join("\n", reasons);
        }
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.Consistency is null) return;
        var id = SelectedReportId();
        if (id.Length == 0) { StatusText.Text = UxText.Get("UxCode_Consistency_SelectReportToVerify"); return; }
        var vm = EnsureVm();
        if (vm is null) return;
        var call = vm.ReportVerify(id);
        if (call.Value is not ConsistencyReportVerifyView v)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = UxText.Get("UxCode_Consistency_VerifyFailed");
            return;
        }
        var issueLines = new List<string>();
        if (v.Issues is not null)
            foreach (var issue in v.Issues)
            {
                if (issue is null) continue;
                issueLines.Add("[" + issue.Code + "] " + issue.Path + " " + issue.Message + " → " + issue.Fix);
            }
        ErrorText.Text = string.Join("\n", issueLines);
        var evidence = UxText.Get("UxCode_Consistency_VerifyPrefix") + id + " · valid=" + ConsistencyText.NodeText(v.Valid) + " · report_digest=" + ConsistencyText.Short(v.ReportDigest) +
            " · recomputed=" + ConsistencyText.Short(v.RecomputedDigest) + " · current=" + ConsistencyText.NodeText(v.Current) + " · stale=" + ConsistencyText.NodeText(v.Stale) +
            (ConsistencyText.Truth(v.Valid) ? UxText.Get("UxCode_Consistency_VerifyValidSuffix") : UxText.Get("UxCode_Consistency_VerifyInvalidSuffix")) +
            (ConsistencyText.Truth(v.Stale) ? UxText.Get("UxCode_Consistency_VerifyStaleSuffix") : "");
        EvidenceDrawer.Show(evidence);
        StatusText.Text = UxText.Get("UxCode_Consistency_VerifyPrefix") + id + " · valid=" + ConsistencyText.NodeText(v.Valid) +
            " · current=" + ConsistencyText.NodeText(v.Current) + " · stale=" + ConsistencyText.NodeText(v.Stale) +
            (ConsistencyText.Truth(v.Valid) ? UxText.Get("UxCode_Consistency_VerifyValidSuffix") : UxText.Get("UxCode_Consistency_VerifyInvalidSuffix")) +
            (ConsistencyText.Truth(v.Stale) ? UxText.Get("UxCode_Consistency_VerifyStaleSuffix") : "");
    }

    private void OnRepair(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        var i = MismatchList.SelectedIndex;
        if (i < 0 || i >= _mismatches.Count) { StatusText.Text = UxText.Get("UxCode_Consistency_SelectMismatchFirst"); return; }
        var rep = _mismatches[i].Repair;
        if (rep is null) { StatusText.Text = UxText.Get("UxCode_Consistency_NoRepairSuggestion"); return; }
        var action = rep.Action ?? "";
        var artifact = rep.ArtifactId ?? "";
        var occ = rep.OccurrenceId ?? "";
        var payload = rep.Payload;
        CoreResponse res;
        if (action == "card-reset") res = _svc.Cards.Require().Reset(artifact, occ, true);
        else if (action == "card-reproject") res = _svc.Cards.Require().Reproject(artifact, true);
        else if (action == "projection-reset") res = _svc.Projections.Require().Reset(artifact, occ, true);
        else if (action == "projection-reproject") res = _svc.Projections.Require().Reproject(artifact, true);
        else if (action == "qa-edit")
        {
            var answer = ConsistencyText.PayloadAnswer(payload);
            res = _svc.Qa.Require().Edit(artifact, occ, null, answer.Length > 0 ? answer : null, true);
        }
        else if (action == "qa-reproject") res = _svc.Qa.Require().Reproject(artifact, true);
        else { StatusText.Text = UxText.Format("UxCode_Consistency_UnknownRepairActionFormat", action); return; }
        if (ConsistencyViewParser.Operation(res) is not ConsistencyRepairOperationView op)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Format("UxCode_Consistency_RepairApplyFailedFormat", action);
            return;
        }
        ErrorText.Text = "";
        StatusText.Text = UxText.Format("UxCode_Consistency_RepairAppliedFormat", action, artifact, occ,
            ConsistencyText.Truth(op.Already) ? UxText.Get("UxCode_Consistency_RepairAlreadyIdempotent") : UxText.Get("UxCode_Consistency_RepairWritten"));
        RefreshReports();
        OnRun(sender, e);
    }
}
