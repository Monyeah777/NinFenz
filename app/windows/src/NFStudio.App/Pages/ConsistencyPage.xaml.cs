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
        RootText.Text = "数据根：" + (_svc.Consistency?.Root ?? "(未就绪)") +
            " · 策略：<root>/consistency-policies；报告：<root>/consistency-reports；只读输入：<root>/projections(V6-30 longform) + <root>/card-decks(V6-31 cards) + <root>/qa-sets(V6-32 qa) + point-units/computed-numbers(当前 source canonical)";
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
            StatusText.Text = "一致性服务未就绪：" + (_svc.Error ?? "请稍后重试");
            return;
        }
        PolicyList.Items.Clear();
        var vm = EnsureVm();
        if (vm is null) return;
        var call = vm.PolicyList();
        if (call.Value is not ConsistencyPolicyListView list)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = "读取一致性策略列表失败";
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
        StatusText.Text = "一致性策略数：" + ConsistencyText.Long(list.Count) + "（只读；选择后「看策略」或直接「运行检查」）";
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
        if (id.Length == 0) { StatusText.Text = "请选择或输入 policy id"; return; }
        var vm = EnsureVm();
        if (vm is null) return;
        var call = vm.PolicyShow(id);
        if (call.Value is not ConsistencyPolicyShowView sp)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = "读取策略失败";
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
                lines.Add("! [" + i.Code + "] " + i.Path + " " + i.Message + " → 修复：" + i.Fix);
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
        StatusText.Text = "报告历史数：" + ConsistencyText.Long(rl.Count) + "（只读；旧报告不覆盖也不冒充当前）";
    }

    private void OnRun(object sender, RoutedEventArgs e)
    {
        if (_svc.Consistency is null) return;
        var id = SelectedPolicyId();
        if (id.Length == 0) { StatusText.Text = "请选择或输入 policy id"; return; }
        var vm = EnsureVm();
        if (vm is null) return;
        var call = vm.Check(id, DeckIdBox.Text, QaSetIdBox.Text);
        if (call.Value is not ConsistencyReportSnapshot report)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = "运行一致性检查失败（未改任何文件；按错误 path/fix 修正）";
            return;
        }
        ErrorText.Text = "";
        RenderReport(report, "check 完成（只读）");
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
                errs.Add("[" + i.Code + "] " + i.Path + " " + i.Message + " → 修复：" + i.Fix);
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
            ? "一致性检查通过：所有声明单元三形态一致（passed=true）；仍不自动改任何内容"
            : "一致性检查未通过：mismatch=" + ConsistencyText.Long(sm?.Mismatch) + " missing=" + ConsistencyText.Long(sm?.Missing) + " unknown=" + ConsistencyText.Long(sm?.Unknown) +
              "（都不是 passed；选中 unit 看三形态 found/expected，选中 mismatch 看修复建议；修复需勾选确认）";
        if (r.Repairs is { Count: > 0 } reps)
            status += " · 修复建议 " + reps.Count + " 条（全部 requires_confirm=true，走既有 card-reset/card-reproject/projection-reset/projection-reproject/qa-edit/qa-reproject）";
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
            "expected=" + u.Expected + " · expected_text（当前 source canonical）=" + u.ExpectedText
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
        lines.Add("跳转：longform → projections/" + InputId(_lastReport, "longform") + ".json#placements；cards → card-decks/" + InputId(_lastReport, "cards") + ".json#cards；qa → qa-sets/" + InputId(_lastReport, "qa") + ".json#items");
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
            "\n  修复建议 action=" + rep?.Action + " op=" + rep?.Op + " requires_confirm=" + ConsistencyText.NodeText(rep?.RequiresConfirm) +
            "\n  command: " + rep?.Command + "\n  payload: " + ConsistencyText.NodeText(rep?.Payload) + "\n  why: " + rep?.Why;
    }

    private bool EnsureWritable()
    {
        if (_svc.Consistency is null) return false;
        if (ConfirmBox.IsChecked != true) { StatusText.Text = "写操作需先勾选「确认写入」（零副作用）"; return false; }
        return true;
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        if (_lastReport is null) { StatusText.Text = "请先运行只读 check 得到报告再保存"; return; }
        var vm = EnsureVm();
        if (vm is null) return;
        var call = vm.ReportSave(_lastReport, true);
        if (call.Value is not ConsistencyReportSaveView saved)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = "保存报告失败（未写入；旧报告不变）";
            return;
        }
        ErrorText.Text = "";
        StatusText.Text = "报告已保存：" + saved.ReportId + " · " + (ConsistencyText.Truth(saved.Already) ? "already（幂等，未覆盖旧报告）" : "saved") +
            " · path=" + saved.Path + " · report_digest=" + ConsistencyText.Short(saved.ReportDigest);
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
        if (id.Length == 0) { StatusText.Text = "请先在报告历史里选一份（或先保存报告）"; return; }
        var vm = EnsureVm();
        if (vm is null) return;
        var call = vm.ReportShow(id);
        var sh = call.Value;
        if (sh?.Report is not ConsistencyReportSnapshot report)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = "读取已保存报告失败";
            return;
        }
        ErrorText.Text = "";
        RenderReport(report, "已存报告 " + id + " · valid=" + ConsistencyText.NodeText(sh.Valid) + " · current=" + ConsistencyText.NodeText(sh.Current) + " · stale=" + ConsistencyText.NodeText(sh.Stale));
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
        if (id.Length == 0) { StatusText.Text = "请先在报告历史里选一份（或看当前报告 id 后输入）"; return; }
        var vm = EnsureVm();
        if (vm is null) return;
        var call = vm.ReportVerify(id);
        if (call.Value is not ConsistencyReportVerifyView v)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = "复核报告失败";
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
        StatusText.Text = "报告复核：" + id + " · valid=" + ConsistencyText.NodeText(v.Valid) + " · report_digest=" + ConsistencyText.Short(v.ReportDigest) +
            " · recomputed=" + ConsistencyText.Short(v.RecomputedDigest) + " · current=" + ConsistencyText.NodeText(v.Current) + " · stale=" + ConsistencyText.NodeText(v.Stale) +
            (ConsistencyText.Truth(v.Valid) ? " · 摘要与被改检测有效" : " · 报告被改/不合法（旧报告仍可追但不可信）") +
            (ConsistencyText.Truth(v.Stale) ? " · 旧报告不冒充当前，请重跑 check 生成新报告" : "");
    }

    private void OnRepair(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        var i = MismatchList.SelectedIndex;
        if (i < 0 || i >= _mismatches.Count) { StatusText.Text = "请先在 mismatch 列表选一条（修复建议 requires_confirm=true）"; return; }
        var rep = _mismatches[i].Repair;
        if (rep is null) { StatusText.Text = "该条没有修复建议"; return; }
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
        else { StatusText.Text = "未知修复 action：" + action + "（只允许既有 card-reset/card-reproject/projection-reset/projection-reproject/qa-edit/qa-reproject）"; return; }
        if (ConsistencyViewParser.Operation(res) is not ConsistencyRepairOperationView op)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "应用修复失败（" + action + " 按核心错误零写入）；旧内容未变";
            return;
        }
        ErrorText.Text = "";
        StatusText.Text = "已按既有 op 应用修复 " + action + "（artifact=" + artifact + " occurrence=" + occ + "；--confirm 由勾选确认给出；" +
            (ConsistencyText.Truth(op.Already) ? "already 幂等" : "已写入") + "）→ 自动重跑只读 check 复核";
        RefreshReports();
        OnRun(sender, e);
    }
}
