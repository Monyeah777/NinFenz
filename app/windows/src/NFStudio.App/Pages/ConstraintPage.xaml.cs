using System;
using System.Collections.Generic;
using System.Linq;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.Constraint;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-49 约束包 Studio 页（静态面）：经 ConstraintService 调同一核心 op
/// constraint-pack-list / constraint-pack-show / constraint-eval / constraint-attach（validate 亦在 service）。
/// 页面展示：包列表、规则清单（id/kind/level/enabled/params/message/fix）、检测结果与违规定位
/// （rule_id/path/offset/line/column/match/context/expected/found/fix）、启用/禁用开关（disabled_rules → 新 task 版本挂接）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记）。
/// </summary>
public sealed partial class ConstraintPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly ConstraintPageViewModel _vm = new();

    public ConstraintPage()
    {
        InitializeComponent();
    }



    private static List<string> Csv(string? raw) =>
        (raw ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
            .Distinct(StringComparer.Ordinal).OrderBy(x => x, StringComparer.Ordinal).ToList();

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_Constraint_RootTextFormat",
            _svc.Constraints?.Root ?? UxText.Get("UxCode_Constraint_RootNotReady")) +
            UxText.Get("UxCode_Constraint_RootTextSuffix");
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnPackIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnShow(sender, e); e.Handled = true; }
    }

    private void ClearOutputs()
    {
        ErrorText.Text = "";
        VerdictText.Text = "";
        ReportSummaryText.Text = "";
        DetailText.Text = "";
        AttachSummaryText.Text = "";
        ViolationList.Items.Clear();
        ResetStateViews();
    }

    private void OnClear(object sender, RoutedEventArgs e)
    {
        ClearOutputs();
        HelpText.Visibility = Visibility.Collapsed;
    }

    private void UpdateToggleState()
    {
        var dis = Csv(DisabledRulesBox.Text);
        var rule = _vm.RuleAt(RuleList.SelectedIndex);
        if (rule is not null)
        {
            var rid = rule.Id;
            ToggleStateText.Text = dis.Contains(rid)
                ? UxText.Format("UxCode_Constraint_SelectedRuleDisabledStateFormat", rid, string.Join(",", dis))
                : UxText.Format("UxCode_Constraint_SelectedRuleEnabledStateFormat", rid, string.Join(",", dis));
        }
        else
        {
            ToggleStateText.Text = UxText.Format("UxCode_Constraint_NoRuleSelectedStateFormat", string.Join(",", dis));
        }
    }

    private void OnRuleSelected(object sender, SelectionChangedEventArgs e) => UpdateToggleState();

    private void OnToggleRule(object sender, RoutedEventArgs e)
    {
        var rule = _vm.RuleAt(RuleList.SelectedIndex);
        if (rule is null)
        {
            ErrorText.Text = UxText.Get("UxCode_Constraint_ToggleRuleNeedsSelection");
            return;
        }
        ErrorText.Text = "";
        ErrorState.Hide();
        var rid = rule.Id;
        var dis = Csv(DisabledRulesBox.Text);
        if (dis.Contains(rid)) dis.Remove(rid); else dis.Add(rid);
        dis.Sort(StringComparer.Ordinal);
        DisabledRulesBox.Text = string.Join(",", dis);
        UpdateToggleState();
    }

    private void RenderPack(ConstraintPackView p)
    {
        PackSummaryText.Text = UxText.Format("UxCode_Constraint_PackSummaryFormat",
            p.Id, p.Version, p.Title, p.PackDigest, p.RuleCount);
        RuleList.Items.Clear();
        _vm.ApplyPack(p);
        foreach (var r in p.Rules)
        {
            var en = r.Enabled ? "enabled" : "DISABLED(pack)";
            RuleList.Items.Add("rule " + r.Id + " · [" + r.Level + "/" + r.Kind + "] · " + en +
                " · message=" + r.Message + " · fix=" + r.Fix +
                " · params=" + r.ParamsJson);
        }
        if (PackIdBox.Text.Trim().Length == 0) PackIdBox.Text = p.Id;
        if (VersionBox.Text.Trim().Length == 0) VersionBox.Text = p.Version;
        UpdateToggleState();
    }

    private void RenderReport(ConstraintReportView r)
    {
        var c = r.Counts;
        VerdictText.Text = (r.Passed ? UxText.Get("UxCode_Constraint_ReportPassedTag") : UxText.Get("UxCode_Constraint_ReportFailedTag")) +
            " · violations=" + (c?.Violations ?? "") + " · errors=" + (c?.Errors ?? "") + " · warnings=" + (c?.Warnings ?? "") +
            " · rules_checked=" + (c?.RulesChecked ?? "") + " · rules_disabled=" + (c?.RulesDisabled ?? "") +
            " · truncated=" + r.Truncated + " · report_digest=" + r.ReportDigest;
        var lines = new List<string>();
        foreach (var p in r.Packs)
        {
            lines.Add("pack " + p.Id + "@" + p.Version + " · digest=" + p.PackDigest + " · rules=" + p.RuleCount + " enabled=" + p.EnabledRuleCount);
        }
        foreach (var rr in r.Rules)
        {
            lines.Add("  rule " + rr.RuleId + " [" + rr.Level + "/" + rr.Kind + "] " + rr.Status +
                " · violations=" + rr.Violations + (rr.Status == "disabled" ? " · disabled_by=" + rr.DisabledBy : ""));
        }
        var t = r.Target;
        lines.Add("target kind=" + (t?.Kind ?? "") + " digest=" + (t?.Digest ?? "") + " · disabled_rules=[" + string.Join(",", r.DisabledRules) + "]");
        ReportSummaryText.Text = string.Join("\n", lines);
        ViolationList.Items.Clear();
        DetailText.Text = "";
        foreach (var v in r.Violations)
        {
            var loc = !v.HasOffset
                ? UxText.Get("UxCode_Constraint_ViolationNoLocation")
                : "offset=" + v.Offset + " line=" + v.Line + " column=" + v.Column + " match=" + v.Match + " context=" + v.Context;
            ViolationList.Items.Add("[" + v.Severity + "] " + v.Code + " · rule=" + v.RuleId + " (" + v.RuleKind + "/" + v.Level + ")" +
                " · pack=" + v.PackId + "@" + v.PackVersion + " · path=" + v.Path + " · " + loc +
                " · expected=" + v.Expected + " found=" + v.Found + " · " + v.Message + " · fix: " + v.Fix);
        }
        if (r.RawViolationCount > 0) ViolationList.SelectedIndex = 0;
        if (ViolationList.Items.Count == 0) ShowNoViolations(); else HideNoViolations();
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.Constraints is null) { ShowConstraintServiceUnavailable(); return; }
        ClearOutputs();
        var res = _svc.Constraints.List();
        var view = ConstraintViewParser.List(res);
        if (res.Error is not null || view is null) { ShowConstraintFailure(Err(res)); return; }
        PackList.Items.Clear();
        _vm.ApplyList(view);
        foreach (var p in view.Packs)
        {
            PackList.Items.Add(p.Id + "@" + p.Version + " · " + p.Title + " · rules=" + p.RuleCount + " enabled=" + p.EnabledRuleCount + " · digest=" + p.PackDigest);
        }
        var lines = new List<string>
        {
            UxText.Format("UxCode_Constraint_ListHeaderFormat", view.Count, view.InvalidCount, view.ListDigest)
        };
        foreach (var i in view.Invalid)
        {
            lines.Add("  [INVALID] " + i.Path + " " + i.Code + ": " + i.Message + " · fix: " + i.Fix);
        }
        PackSummaryText.Text = string.Join("\n", lines);
        VerdictText.Text = UxText.Get("UxCode_Constraint_ListReadonlyVerdict");
    }

    private void OnPackSelected(object sender, SelectionChangedEventArgs e)
    {
        var p = _vm.PackAt(PackList.SelectedIndex);
        if (p is null) return;
        PackIdBox.Text = p.Id;
        VersionBox.Text = p.Version;
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.Constraints is null) { ShowConstraintServiceUnavailable(); return; }
        ClearOutputs();
        var res = _svc.Constraints.Show(PackIdBox.Text, VersionBox.Text);
        var p = ConstraintViewParser.Pack(res);
        if (res.Error is not null || p is null) { ShowConstraintFailure(Err(res)); VerdictText.Text = UxText.Get("UxCode_Constraint_ShowFailedVerdict"); return; }
        RenderPack(p);
        VerdictText.Text = UxText.Format("UxCode_Constraint_LoadedPackVerdictFormat", p.Id, p.Version, p.PackDigest);
    }

    private void RunEval(Func<CoreResponse> call)
    {
        if (_svc.Constraints is null) { ShowConstraintServiceUnavailable(); return; }
        ClearOutputs();
        if (PackIdBox.Text.Trim().Length == 0) { ErrorText.Text = UxText.Get("UxCode_Constraint_PackIdRequiredError"); return; }
        var res = call();
        var r = ConstraintViewParser.Report(res);
        if (res.Error is not null || r is null) { ShowConstraintFailure(Err(res)); VerdictText.Text = UxText.Get("UxCode_Constraint_EvalFailedVerdict"); return; }
        RenderReport(r);
    }

    private void OnEvalText(object sender, RoutedEventArgs e) =>
        RunEval(() => _svc.Constraints.Require().Eval(PackIdBox.Text, VersionBox.Text, OutputBox.Text, DisabledRulesBox.Text));

    private void OnEvalOutput(object sender, RoutedEventArgs e) =>
        RunEval(() => _svc.Constraints.Require().EvalOutput(PackIdBox.Text, VersionBox.Text, OutputBox.Text, DisabledRulesBox.Text));

    private void OnAttach(object sender, RoutedEventArgs e)
    {
        if (_svc.Constraints is null) { ShowConstraintServiceUnavailable(); return; }
        ErrorText.Text = "";
        ErrorState.Hide();
        AttachSummaryText.Text = "";
        if (PackIdBox.Text.Trim().Length == 0 || TaskIdBox.Text.Trim().Length == 0)
        {
            ErrorText.Text = UxText.Get("UxCode_Constraint_AttachIdsRequiredError");
            return;
        }
        var res = _svc.Constraints.Attach(PackIdBox.Text, VersionBox.Text, TaskIdBox.Text, DisabledRulesBox.Text,
            ConfirmCheck.IsChecked == true, ReasonBox.Text);
        var view = ConstraintViewParser.Attach(res);
        if (res.Error is not null || view is null) { ErrorText.Text = Err(res); VerdictText.Text = UxText.Get("UxCode_Constraint_AttachRejectedVerdict"); return; }
        var att = view.Attachment;
        AttachSummaryText.Text = UxText.Format("UxCode_Constraint_AttachSummaryFormat",
            view.TargetKind, view.PreviousTargetId, view.TargetId, view.Already, view.Changed,
            att?.Id ?? "", att?.Version ?? "", att?.Digest ?? "",
            string.Join(",", att?.DisabledRules ?? Array.Empty<string>()),
            view.TargetPath, view.TargetDigest, view.ReceiptDigest,
            view.TargetId != view.PreviousTargetId
                ? UxText.Format("UxCode_Constraint_AttachNewTaskVersionFormat", view.TargetId, view.PreviousTargetId)
                : UxText.Get("UxCode_Constraint_AttachSameVersionSuffix"));
        VerdictText.Text = UxText.Format("UxCode_Constraint_AttachSucceededVerdictFormat", view.TargetId);
        TaskIdBox.Text = view.TargetId;
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        VerdictText.Text = UxText.Get("UxCode_Constraint_HelpText");
    }
}
