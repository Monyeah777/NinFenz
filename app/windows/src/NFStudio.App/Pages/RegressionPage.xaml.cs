using System;
using System.Collections.Generic;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.Regression;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-42 样例回归集 Studio 页（静态面）：经 RegressionService 调同一核心 op
/// regression-suite-validate/show/list/save · regression-run · regression-report-show/verify/list/save · regression-deliverable。
/// 显示逐例 [PASS]/[FAIL]/[SKIP]、expected/actual、断言 path/op/expected/actual/state、diff/first_diff、issues path；
/// --changed 选择结果（affected/unaffected/unknown）；交付门 deliverable + reason/fix；保存仅显式勾选确认 + 非空原因（NF-REG-005/006/008/009）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕阅读器未跑，方案 §10 登记）。
/// A-02：响应统一经 RegressionViewParser 解析为 Domain/Regression typed view；本页不接触 JSON 节点。
/// </summary>
public sealed partial class RegressionPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly RegressionPageViewModel _vm = new();

    public RegressionPage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_Regression_RootTextFormat", _svc.Regression?.Root ?? UxText.Get("UxCode_Regression_NotReadyParen"));
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnSuiteKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnRun(sender, e); e.Handled = true; }
    }

    private void ClearDisplay()
    {
        _vm.Reset();
        ErrorText.Text = "";
        SummaryText.Text = "";
        SelectionText.Text = "";
        FailureText.Text = "";
        DigestText.Text = "";
        DeliverableText.Text = "";
        CasesList.Items.Clear();
        ResetStateViews();
    }

    private static List<string> FailureLines(RegressionReportView rep)
    {
        var lines = new List<string>();
        if (rep.Cases is null) return lines;
        foreach (var c in rep.Cases)
        {
            if (c is null) continue;
            var status = c.Status ?? "";
            if (status != "fail" && status != "error") continue;
            lines.Add("[FAIL] case=" + (c.CaseId ?? "") + " · status=" + status + " · kind=" + (c.Kind ?? ""));
            if (c.Assertions is not null)
            {
                foreach (var chk in c.Assertions)
                {
                    if (chk is null) continue;
                    if ((chk.State ?? "") != "fail") continue;
                    lines.Add("  [FAIL-CHECK] kind=" + (chk.Kind ?? "") + " path=" + (chk.Path ?? "") + " op=" + (chk.Op ?? "") +
                        " expected=" + RegressionText.NodeText(chk.Expected) + " actual=" + RegressionText.NodeText(chk.Actual));
                }
            }
            if (c.Diff is not null)
            {
                var d = c.Diff;
                lines.Add("  diff: kind=" + (d.Kind ?? "") + " path=" + (d.Path ?? "") + " expected=" + RegressionText.NodeText(d.Expected) +
                    " actual=" + RegressionText.NodeText(d.Actual) + " · " + (d.Message ?? ""));
            }
            if (c.FirstDiff is not null)
            {
                var fd = c.FirstDiff;
                lines.Add("  first_diff @ " + (fd.Path ?? "") + " · expected=" + RegressionText.NodeText(fd.Expected) + " · actual=" + RegressionText.NodeText(fd.Actual) +
                    (string.IsNullOrEmpty(RegressionText.NodeText(fd.CharOffset)) ? "" : " · char_offset=" + RegressionText.NodeText(fd.CharOffset)));
                if (RegressionText.Present(fd.ExpectedContext)) lines.Add("    expected_context=" + RegressionText.NodeText(fd.ExpectedContext));
                if (RegressionText.Present(fd.ActualContext)) lines.Add("    actual_context=" + RegressionText.NodeText(fd.ActualContext));
            }
            if (c.Issues is not null)
            {
                foreach (var it in c.Issues)
                {
                    if (it is null) continue;
                    lines.Add("  [ISSUE] path=" + (it.Path ?? "") + " · code=" + (it.Code ?? "") + " · " + (it.Message ?? "") + " · fix=" + (it.Fix ?? ""));
                }
            }
        }
        return lines;
    }

    private void ShowReport(RegressionReportSnapshot snapshot)
    {
        _vm.ApplyReport(snapshot);
        var rep = snapshot.View;
        var sm = rep.Summary;
        var sel = rep.Selection;
        SummaryText.Text = "verdict=" + (sm?.Verdict ?? "") + " · total=" + RegressionText.Long(sm?.Total) + " selected=" + RegressionText.Long(sm?.Selected) +
            " passed=" + RegressionText.Long(sm?.Passed) + " failed=" + RegressionText.Long(sm?.Failed) + " skipped=" + RegressionText.Long(sm?.Skipped) +
            " errors=" + RegressionText.Long(sm?.Errors) + " · assertions=" + RegressionText.Long(sm?.AssertionsTotal) + " failed_assertions=" + RegressionText.Long(sm?.AssertionsFailed);
        SelectionText.Text = "selection mode=" + (sel?.Mode ?? "") + " · changed=" + RegressionText.NodeText(sel?.Changed) +
            " · affected=" + RegressionText.NodeText(sel?.Affected) + " · unaffected=" + RegressionText.NodeText(sel?.Unaffected) +
            " · unknown=" + RegressionText.NodeText(sel?.Unknown) + " · policy=" + (sel?.Policy ?? "");
        DigestText.Text = UxText.Format("UxCode_Regression_ReportDigestFormat", rep.Id ?? "", rep.ReportDigest ?? "",
            rep.SuiteId ?? "", rep.SuiteVersion ?? "", rep.SuiteDigest ?? "", rep.CreatedAt ?? "");
        CasesList.Items.Clear();
        if (rep.Cases is not null)
        {
            foreach (var c in rep.Cases)
            {
                if (c is null) continue;
                var st = c.Status ?? "";
                var tag = st == "pass" ? "[PASS]" : st == "fail" ? "[FAIL]" : st == "skipped" ? "[SKIP]" : "[ERROR]";
                var actual = c.Actual;
                var line = tag + " " + (c.CaseId ?? "") + " · " + st;
                if (st == "skipped") line += UxText.Format("UxCode_Regression_SkippedReasonSuffixFormat", c.SkipReason ?? "");
                else line += " · exit=" + RegressionText.NodeText(actual?.Exit) + " · digest=" + RegressionText.NodeText(actual?.Digest);
                if (c.Diff is not null && st == "fail") line += " · diff=" + (c.Diff.Kind ?? "") + "@" + (c.Diff.Path ?? "");
                CasesList.Items.Add(line);
            }
        }
        if (CasesList.Items.Count == 0) ShowCasesEmpty(); else HideCasesEmpty();
        var fl = FailureLines(rep);
        if (rep.Warnings is not null)
            foreach (var wo in rep.Warnings)
            {
                if (wo is null) continue;
                fl.Add("[WARN] " + (wo.Code ?? "") + " · " + (wo.CaseId ?? "") + " · " + (wo.Message ?? ""));
            }
        FailureText.Text = fl.Count == 0 ? UxText.Get("UxCode_Regression_NoFailures") : string.Join("\n", fl);
    }

    private void OnRun(object sender, RoutedEventArgs e)
    {
        if (_svc.Regression is null) { ShowRegressionServiceUnavailable(); return; }
        var target = (SuiteBox.Text ?? "").Trim();
        if (target.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Regression_RunSuiteRequiredError"); StatusText.Text = UxText.Get("UxCode_Regression_NotRunNoSuiteStatus"); return; }
        var res = target.EndsWith(".json", StringComparison.OrdinalIgnoreCase)
            ? _svc.Regression.Run(null, null, target, (ChangedBox.Text ?? "").Trim(), false, false, "")
            : _svc.Regression.Run(target, null, null, (ChangedBox.Text ?? "").Trim(), false, false, "");
        if (RegressionViewParser.Report(res) is not RegressionReportSnapshot snapshot) { ShowRegressionFailure(Err(res)); StatusText.Text = UxText.Get("UxCode_Regression_RunFailedStatus"); return; }
        ErrorText.Text = "";
        ClearDisplay();
        ShowReport(snapshot);
        var sm = snapshot.View.Summary;
        StatusText.Text = UxText.Format("UxCode_Regression_RunFinishedStatusFormat", sm?.Verdict ?? "",
            RegressionText.Long(sm?.Passed), RegressionText.Long(sm?.Failed), RegressionText.Long(sm?.Skipped));
    }

    private void OnListSuites(object sender, RoutedEventArgs e)
    {
        if (_svc.Regression is null) { ShowRegressionServiceUnavailable(); return; }
        var res = _svc.Regression.ListSuites();
        if (RegressionViewParser.SuiteList(res) is not RegressionSuiteListView doc) { ShowRegressionFailure(Err(res)); return; }
        var lines = new List<string> { UxText.Format("UxCode_Regression_SuiteListHeaderFormat", RegressionText.Long(doc.Count), doc.Invalid?.Count ?? 0) };
        if (doc.Suites is not null)
        {
            foreach (var s in doc.Suites)
            {
                if (s is null) continue;
                lines.Add("[SUITE] " + (s.Id ?? "") + " · valid=" + RegressionText.NodeText(s.Valid) + " · issues=" + RegressionText.Long(s.IssuesCount) + " · v" + (s.Version ?? "") +
                    " · cases=" + RegressionText.Long(s.CaseCount) + " · pack=" + (s.PackId ?? "") + "@" + (s.PackVersion ?? "") +
                    " · recipe=" + (s.RecipeId ?? "") + "@" + (s.RecipeVersion ?? "") + " · digest=" + (s.SuiteDigest ?? "") + " · " + (s.Path ?? ""));
            }
        }
        if (doc.Invalid is not null)
        {
            foreach (var x in doc.Invalid)
            {
                if (x is null) continue;
                lines.Add("[INVALID] " + (x.Path ?? "") + " · " + (x.Code ?? "") + " · " + (x.Message ?? ""));
            }
        }
        SelectionText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        ErrorState.Hide();
        StatusText.Text = UxText.Get("UxCode_Regression_SuiteListedStatus");
    }

    private void OnDeliverable(object sender, RoutedEventArgs e)
    {
        if (_svc.Regression is null) { ShowRegressionServiceUnavailable(); return; }
        var res = _svc.Regression.Deliverable((PackIdBox.Text ?? "").Trim(), (PackVersionBox.Text ?? "").Trim(),
            (RecipeIdBox.Text ?? "").Trim(), "", "");
        if (RegressionViewParser.Deliverable(res) is not RegressionDeliverableView o) { ShowRegressionFailure(Err(res)); StatusText.Text = UxText.Get("UxCode_Regression_DeliverableFailedStatus"); return; }
        var lines = new List<string>
        {
            "deliverable=" + RegressionText.NodeText(o.Deliverable) + " · target=" + (o.TargetType ?? "") + " " + (o.TargetId ?? "") + "@" + (o.TargetVersion ?? "") +
                "（version_source=" + (o.VersionSource ?? "") + "）",
            "suite=" + (o.SuiteId ?? "") + " v" + (o.SuiteVersion ?? "") + " · suite_digest=" + (o.SuiteDigest ?? "") +
                " · bound_version=" + (o.SuiteBoundVersion ?? "") + " · cases_total=" + RegressionText.Long(o.CasesTotal) + " · cases_executable=" + RegressionText.Long(o.CasesExecutable),
            "reason=" + (o.Reason ?? "") + " · fix=" + (o.Fix ?? ""),
        };
        if (o.Reasons is not null)
        {
            foreach (var r in o.Reasons)
            {
                if (r is null) continue;
                lines.Add("[REASON] " + (r.Code ?? "") + " · " + (r.Path ?? "") + " · " + (r.Message ?? "") + " · fix=" + (r.Fix ?? ""));
            }
        }
        DeliverableText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        ErrorState.Hide();
        StatusText.Text = UxText.Format("UxCode_Regression_DeliverableCheckedFormat", RegressionText.NodeText(o.Deliverable));
    }

    private bool CheckSaveGate(string confirmCode, string reasonCode)
    {
        if (SaveConfirmCheck.IsChecked != true)
        {
            ErrorText.Text = UxText.Format("UxCode_Regression_SaveConfirmRequiredErrorFormat", confirmCode);
            StatusText.Text = UxText.Get("UxCode_Regression_NotSavedNoConfirmStatus");
            return false;
        }
        if (((SaveReasonBox.Text ?? "").Trim()).Length == 0)
        {
            ErrorText.Text = UxText.Format("UxCode_Regression_SaveReasonRequiredErrorFormat", reasonCode);
            StatusText.Text = UxText.Get("UxCode_Regression_NotSavedEmptyReasonStatus");
            return false;
        }
        return true;
    }

    private void OnSaveSuite(object sender, RoutedEventArgs e)
    {
        if (_svc.Regression is null) { ShowRegressionServiceUnavailable(); return; }
        if (!CheckSaveGate("NF-REG-005", "NF-REG-006")) return;
        var target = (SuiteBox.Text ?? "").Trim();
        if (target.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Regression_SaveSuiteNeedsTargetError"); return; }
        RegressionSuiteSnapshot? suite = null;
        if (target.EndsWith(".json", StringComparison.OrdinalIgnoreCase))
        {
            suite = RegressionViewParser.SuiteFile(target, out var fileError);
            if (fileError is not null) { ErrorText.Text = UxText.Format("UxCode_Regression_SuiteFileUnreadableFormat", fileError); return; }
        }
        else
        {
            var shown = _svc.Regression.ShowSuite(target);
            if (RegressionViewParser.Suite(shown) is RegressionSuiteSnapshot so) suite = so;
            else { ErrorText.Text = Err(shown); StatusText.Text = UxText.Get("UxCode_Regression_SaveSuiteShowFailedStatus"); return; }
        }
        if (suite is null) { ErrorText.Text = UxText.Get("UxCode_Regression_NoSuiteObjectError"); return; }
        var res = _svc.Regression.SaveSuite(RegressionJson.SuiteObject(suite), true, (SaveReasonBox.Text ?? "").Trim());
        if (RegressionViewParser.SuiteSave(res) is not RegressionSuiteSaveView o) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Regression_SaveSuiteFailedStatus"); return; }
        ErrorText.Text = "";
        ErrorState.Hide();
        StatusText.Text = UxText.Format("UxCode_Regression_SuiteSavedFormat", o.Path ?? "", o.SuiteId ?? "", RegressionText.NodeText(o.Already), o.SuiteDigest ?? "");
    }

    private void OnSaveReport(object sender, RoutedEventArgs e)
    {
        if (_svc.Regression is null) { ShowRegressionServiceUnavailable(); return; }
        if (_vm.CurrentReport is null) { ErrorText.Text = UxText.Get("UxCode_Regression_NoReportToSaveError"); return; }
        if (!CheckSaveGate("NF-REG-008", "NF-REG-009")) return;
        var res = _svc.Regression.SaveReport(RegressionJson.ReportObject(_vm.CurrentReport), true, (SaveReasonBox.Text ?? "").Trim());
        if (RegressionViewParser.ReportSave(res) is not RegressionReportSaveView o) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Regression_SaveReportFailedStatus"); return; }
        ErrorText.Text = "";
        ErrorState.Hide();
        StatusText.Text = UxText.Format("UxCode_Regression_ReportSavedFormat", o.Path ?? "", o.ReportId ?? "", RegressionText.NodeText(o.Already), o.Verdict ?? "");
    }

    private void OnShowReport(object sender, RoutedEventArgs e)
    {
        if (_svc.Regression is null) { ShowRegressionServiceUnavailable(); return; }
        var id = (ReportIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Regression_ShowReportIdRequiredError"); return; }
        var res = _svc.Regression.ShowReport(id);
        if (RegressionViewParser.Report(res) is not RegressionReportSnapshot snapshot) { ShowRegressionFailure(Err(res)); StatusText.Text = UxText.Get("UxCode_Regression_ShowReportFailedStatus"); return; }
        ErrorText.Text = "";
        ErrorState.Hide();
        ShowReport(snapshot);
        StatusText.Text = UxText.Get("UxCode_Regression_ReportShownStatus");
    }

    private void OnVerifyReport(object sender, RoutedEventArgs e)
    {
        if (_svc.Regression is null) { ShowRegressionServiceUnavailable(); return; }
        var id = (ReportIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Regression_VerifyReportIdRequiredError"); return; }
        var res = _svc.Regression.VerifyReport(id);
        if (RegressionViewParser.ReportVerify(res) is not RegressionReportVerifyView o) { ShowRegressionFailure(Err(res)); StatusText.Text = UxText.Get("UxCode_Regression_VerifyReportFailedStatus"); return; }
        var lines = new List<string>
        {
            "valid=" + RegressionText.NodeText(o.Valid) + " · report_id=" + (o.ReportId ?? "") + " · report_digest=" + (o.ReportDigest ?? "") +
                " · recomputed=" + (o.RecomputedDigest ?? "") + " · verify_digest=" + (o.VerifyDigest ?? ""),
            "current=" + RegressionText.NodeText(o.Current) + " · stale=" + RegressionText.NodeText(o.Stale) + " · suite_found=" + RegressionText.NodeText(o.SuiteFound) + " · suite_digest_matches=" + RegressionText.NodeText(o.SuiteDigestMatches),
        };
        if (o.Issues is not null)
        {
            foreach (var it in o.Issues)
            {
                if (it is null) continue;
                lines.Add("[ISSUE] " + (it.Path ?? "") + " · " + (it.Code ?? "") + " · " + (it.Message ?? ""));
            }
        }
        if (RegressionText.Truth(o.Valid) && RegressionText.Truth(o.Stale)) lines.Add(UxText.Get("UxCode_Regression_ReportStaleWarning"));
        FailureText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        ErrorState.Hide();
        StatusText.Text = UxText.Format("UxCode_Regression_ReportVerifiedStatusFormat", RegressionText.NodeText(o.Valid), RegressionText.NodeText(o.Current), RegressionText.NodeText(o.Stale));
    }

    private void OnListReports(object sender, RoutedEventArgs e)
    {
        if (_svc.Regression is null) { ShowRegressionServiceUnavailable(); return; }
        var res = _svc.Regression.ListReports();
        if (RegressionViewParser.ReportList(res) is not RegressionReportListView doc) { ShowRegressionFailure(Err(res)); return; }
        var lines = new List<string> { UxText.Format("UxCode_Regression_ReportListHeaderFormat", RegressionText.Long(doc.Count), doc.Invalid?.Count ?? 0) };
        if (doc.Reports is not null)
        {
            foreach (var r in doc.Reports)
            {
                if (r is null) continue;
                lines.Add("[REPORT] " + (r.Id ?? "") + " · valid=" + RegressionText.NodeText(r.Valid) + " · verdict=" + (r.Verdict ?? "") +
                    " · passed=" + RegressionText.Long(r.Passed) + " failed=" + RegressionText.Long(r.Failed) + " skipped=" + RegressionText.Long(r.Skipped) +
                    " · suite=" + (r.SuiteId ?? "") + " · digest=" + (r.ReportDigest ?? "") + " · " + (r.Path ?? ""));
            }
        }
        if (doc.Invalid is not null)
        {
            foreach (var x in doc.Invalid)
            {
                if (x is null) continue;
                lines.Add("[INVALID] " + (x.Path ?? "") + " · " + (x.Code ?? "") + " · " + (x.Message ?? ""));
            }
        }
        SelectionText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        ErrorState.Hide();
        StatusText.Text = UxText.Get("UxCode_Regression_ReportListedStatus");
    }
}
