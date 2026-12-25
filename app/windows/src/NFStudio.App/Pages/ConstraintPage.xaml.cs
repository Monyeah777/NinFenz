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
        RootText.Text = "数据根：" + (_svc.Constraints?.Root ?? "(未就绪)") +
            " · constraint-pack-list/show/validate/eval 只读不写；constraint-attach 是写 op（fs_write + capability edit + consent），把 pinned {id,version,digest,disabled_rules?} 挂到 task 生成新 task 版本（旧任务文件不变）";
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
            ToggleStateText.Text = "所选规则 " + rid + "：" + (dis.Contains(rid) ? "当前禁用（重挂将写入 disabled_rules）" : "当前启用") +
                " · 禁用列表=[" + string.Join(",", dis) + "]";
        }
        else
        {
            ToggleStateText.Text = "未选规则 · 禁用列表=[" + string.Join(",", dis) + "]（空=全部启用）";
        }
    }

    private void OnRuleSelected(object sender, SelectionChangedEventArgs e) => UpdateToggleState();

    private void OnToggleRule(object sender, RoutedEventArgs e)
    {
        var rule = _vm.RuleAt(RuleList.SelectedIndex);
        if (rule is null)
        {
            ErrorText.Text = "请先在规则清单里选中一条规则，再点启用/禁用";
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
        PackSummaryText.Text = "约束包 " + p.Id + "@" + p.Version + " · " + p.Title +
            "\n  pack_digest=" + p.PackDigest + " · rules=" + p.RuleCount;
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
        VerdictText.Text = (r.Passed ? "PASS 通过" : "FAIL 不通过") +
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
                ? "无位置（缺失/结构类）"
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
            "约束包 " + view.Count + " 个 · invalid=" + view.InvalidCount + " · list_digest=" + view.ListDigest
        };
        foreach (var i in view.Invalid)
        {
            lines.Add("  [INVALID] " + i.Path + " " + i.Code + ": " + i.Message + " · fix: " + i.Fix);
        }
        PackSummaryText.Text = string.Join("\n", lines);
        VerdictText.Text = "包列表（只读）：坏/被改/改名/非归一化的包进 invalid，不静默跳过；选中一行可查看规则";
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
        if (res.Error is not null || p is null) { ShowConstraintFailure(Err(res)); VerdictText.Text = "查看失败（包不存在或被改）"; return; }
        RenderPack(p);
        VerdictText.Text = "已载入约束包 " + p.Id + "@" + p.Version + " · pack_digest=" + p.PackDigest + " · 规则级 enabled 假=包内关闭；挂接处可再 disabled_rules";
    }

    private void RunEval(Func<CoreResponse> call)
    {
        if (_svc.Constraints is null) { ShowConstraintServiceUnavailable(); return; }
        ClearOutputs();
        if (PackIdBox.Text.Trim().Length == 0) { ErrorText.Text = "请先填包 id（cp_…）或刷新包列表选一行"; return; }
        var res = call();
        var r = ConstraintViewParser.Report(res);
        if (res.Error is not null || r is null) { ShowConstraintFailure(Err(res)); VerdictText.Text = "检测失败（包不存在/被改/请求非法）"; return; }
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
            ErrorText.Text = "需要包 id（先刷新包列表或查看规则）与 task_id（st_…）";
            return;
        }
        var res = _svc.Constraints.Attach(PackIdBox.Text, VersionBox.Text, TaskIdBox.Text, DisabledRulesBox.Text,
            ConfirmCheck.IsChecked == true, ReasonBox.Text);
        var view = ConstraintViewParser.Attach(res);
        if (res.Error is not null || view is null) { ErrorText.Text = Err(res); VerdictText.Text = "挂接被拒绝（零写）"; return; }
        var att = view.Attachment;
        AttachSummaryText.Text = "约束包已挂接：" + view.TargetKind + " " + view.PreviousTargetId + " -> " + view.TargetId +
            " · already=" + view.Already + " · changed=" + view.Changed +
            "\n  attachment=" + (att?.Id ?? "") + "@" + (att?.Version ?? "") + " digest=" + (att?.Digest ?? "") +
            " disabled_rules=[" + string.Join(",", att?.DisabledRules ?? Array.Empty<string>()) + "]" +
            "\n  target_path=" + view.TargetPath + " target_digest=" + view.TargetDigest + " receipt_digest=" + view.ReceiptDigest +
            (view.TargetId != view.PreviousTargetId ? "\n  新任务版本：" + view.TargetId + "（旧任务 " + view.PreviousTargetId + " 不变，旧引用仍钉住旧包版本/摘要）" : "\n  同版本（已存在同一挂接，already=true）");
        VerdictText.Text = "挂接成功：后续 candidate submit 用新 task_id=" + view.TargetId;
        TaskIdBox.Text = view.TargetId;
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        VerdictText.Text = "口径：offset=0-based Unicode 标量偏移；line=1-based（按换行）；column=1-based 字符列；length 的 chars 同 V6-25（CRLF/CR→LF 后数标量）；citation 默认 [id] 语法；passed=violations 为空（should=warning 仍阻断，要放行显式禁用）；pack_digest 不含自身；report_digest=sha256(canonical(报告去掉 report_digest))";
    }
}
