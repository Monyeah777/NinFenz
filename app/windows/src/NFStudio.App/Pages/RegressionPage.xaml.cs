using System;
using System.Collections.Generic;
using System.IO;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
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
/// </summary>
public sealed partial class RegressionPage : Page
{
    private JsonObject? _currentReport;
    private JsonObject? _currentSuite;

    public RegressionPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") +
        " · 修复：" + (r.Error?.Fix ?? "检查输入与数据根") +
        (string.IsNullOrWhiteSpace(r.Error?.Path) ? "" : " · path=" + r.Error!.Path);

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Regression?.Root ?? "(未就绪)") +
            " · regression run 只读不写数据根（输入文件须在 base_dir 内；临时导出在系统临时目录并清理）；只有保存 suite/报告才写 regression-suites/ 与 regression-reports/";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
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
        _currentReport = null;
        ErrorText.Text = "";
        SummaryText.Text = "";
        SelectionText.Text = "";
        FailureText.Text = "";
        DigestText.Text = "";
        DeliverableText.Text = "";
        CasesList.Items.Clear();
    }

    private static List<string> FailureLines(JsonObject rep)
    {
        var lines = new List<string>();
        if (rep["cases"] is not JsonArray cases) return lines;
        foreach (var node in cases)
        {
            if (node is not JsonObject c) continue;
            var status = S(c["status"]);
            if (status != "fail" && status != "error") continue;
            lines.Add("[FAIL] case=" + S(c["case_id"]) + " · status=" + status + " · kind=" + S(c["kind"]));
            if (c["assertions"] is JsonArray checks)
            {
                foreach (var cn in checks)
                {
                    if (cn is not JsonObject chk) continue;
                    if (S(chk["state"]) != "fail") continue;
                    lines.Add("  [FAIL-CHECK] kind=" + S(chk["kind"]) + " path=" + S(chk["path"]) + " op=" + S(chk["op"]) +
                        " expected=" + S(chk["expected"]) + " actual=" + S(chk["actual"]));
                }
            }
            if (c["diff"] is JsonObject d)
            {
                lines.Add("  diff: kind=" + S(d["kind"]) + " path=" + S(d["path"]) + " expected=" + S(d["expected"]) +
                    " actual=" + S(d["actual"]) + " · " + S(d["message"]));
            }
            if (c["first_diff"] is JsonObject fd)
            {
                lines.Add("  first_diff @ " + S(fd["path"]) + " · expected=" + S(fd["expected"]) + " · actual=" + S(fd["actual"]) +
                    (string.IsNullOrEmpty(S(fd["char_offset"])) ? "" : " · char_offset=" + S(fd["char_offset"])));
                if (fd["expected_context"] is not null) lines.Add("    expected_context=" + S(fd["expected_context"]));
                if (fd["actual_context"] is not null) lines.Add("    actual_context=" + S(fd["actual_context"]));
            }
            if (c["issues"] is JsonArray issues)
            {
                foreach (var inode in issues)
                {
                    if (inode is not JsonObject it) continue;
                    lines.Add("  [ISSUE] path=" + S(it["path"]) + " · code=" + S(it["code"]) + " · " + S(it["message"]) + " · fix=" + S(it["fix"]));
                }
            }
        }
        return lines;
    }

    private void ShowReport(JsonObject rep)
    {
        _currentReport = rep;
        var sm = rep["summary"] as JsonObject;
        var sel = rep["selection"] as JsonObject;
        SummaryText.Text = "verdict=" + S(sm?["verdict"]) + " · total=" + S(sm?["total"]) + " selected=" + S(sm?["selected"]) +
            " passed=" + S(sm?["passed"]) + " failed=" + S(sm?["failed"]) + " skipped=" + S(sm?["skipped"]) +
            " errors=" + S(sm?["errors"]) + " · assertions=" + S(sm?["assertions_total"]) + " failed_assertions=" + S(sm?["assertions_failed"]);
        SelectionText.Text = "selection mode=" + S(sel?["mode"]) + " · changed=" + S(sel?["changed"]) +
            " · affected=" + S(sel?["affected"]) + " · unaffected=" + S(sel?["unaffected"]) +
            " · unknown=" + S(sel?["unknown"]) + " · policy=" + S(sel?["policy"]);
        DigestText.Text = "报告 " + S(rep["id"]) + " · report_digest=" + S(rep["report_digest"]) +
            " · suite=" + S(rep["suite_id"]) + "@" + S(rep["suite_version"]) + " · suite_digest=" + S(rep["suite_digest"]) +
            " · created_at=" + S(rep["created_at"]);
        CasesList.Items.Clear();
        if (rep["cases"] is JsonArray cases)
        {
            foreach (var node in cases)
            {
                if (node is not JsonObject c) continue;
                var st = S(c["status"]);
                var tag = st == "pass" ? "[PASS]" : st == "fail" ? "[FAIL]" : st == "skipped" ? "[SKIP]" : "[ERROR]";
                var actual = c["actual"] as JsonObject;
                var line = tag + " " + S(c["case_id"]) + " · " + st;
                if (st == "skipped") line += " · reason=" + S(c["skip_reason"]) + "（未重跑）";
                else line += " · exit=" + S(actual?["exit"]) + " · digest=" + S(actual?["digest"]);
                if (c["diff"] is JsonObject d && st == "fail") line += " · diff=" + S(d["kind"]) + "@" + S(d["path"]);
                CasesList.Items.Add(line);
            }
        }
        if (CasesList.Items.Count == 0) CasesList.Items.Add("（无 case 结果）");
        var fl = FailureLines(rep);
        foreach (var w in rep["warnings"] as JsonArray ?? new JsonArray())
        {
            if (w is JsonObject wo) fl.Add("[WARN] " + S(wo["code"]) + " · " + S(wo["case_id"]) + " · " + S(wo["message"]));
        }
        FailureText.Text = fl.Count == 0 ? "（无失败：没有 [FAIL] 的样例）" : string.Join("\n", fl);
    }

    private void OnRun(object sender, RoutedEventArgs e)
    {
        if (AppServices.Regression is null) { ErrorText.Text = "样例回归服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var target = (SuiteBox.Text ?? "").Trim();
        if (target.Length == 0) { ErrorText.Text = "[NF-REG-001] 需要 suite_id（rs_...）或 suite.json 路径；先 nf regression suite list 查看"; StatusText.Text = "未运行：缺 suite"; return; }
        var res = target.EndsWith(".json", StringComparison.OrdinalIgnoreCase)
            ? AppServices.Regression.Run(null, null, target, (ChangedBox.Text ?? "").Trim(), false, false, "")
            : AppServices.Regression.Run(target, null, null, (ChangedBox.Text ?? "").Trim(), false, false, "");
        if (res.Result is not JsonObject rep) { ErrorText.Text = Err(res); StatusText.Text = "运行失败（见错误码与修复）"; return; }
        ErrorText.Text = "";
        ClearDisplay();
        ShowReport(rep);
        var sm = rep["summary"] as JsonObject;
        StatusText.Text = "已运行：verdict=" + S(sm?["verdict"]) + " · passed=" + S(sm?["passed"]) + " failed=" + S(sm?["failed"]) + " skipped=" + S(sm?["skipped"]) +
            "（失败时看 [FAIL] 行与「失败定位」的 path/expected/actual/first_diff；未选样例显式 skipped）";
    }

    private void OnListSuites(object sender, RoutedEventArgs e)
    {
        if (AppServices.Regression is null) { ErrorText.Text = "样例回归服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var res = AppServices.Regression.ListSuites();
        if (res.Result is not JsonObject doc) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "suite 清单：共 " + S(doc["count"]) + " 个 · invalid " + (doc["invalid"] is JsonArray ia ? ia.Count : 0) };
        if (doc["suites"] is JsonArray suites)
        {
            foreach (var node in suites)
            {
                if (node is not JsonObject s) continue;
                lines.Add("[SUITE] " + S(s["id"]) + " · valid=" + S(s["valid"]) + " · issues=" + S(s["issues_count"]) + " · v" + S(s["version"]) +
                    " · cases=" + S(s["case_count"]) + " · pack=" + S(s["pack_id"]) + "@" + S(s["pack_version"]) +
                    " · recipe=" + S(s["recipe_id"]) + "@" + S(s["recipe_version"]) + " · digest=" + S(s["suite_digest"]) + " · " + S(s["path"]));
            }
        }
        if (doc["invalid"] is JsonArray inv)
        {
            foreach (var node in inv)
            {
                if (node is not JsonObject x) continue;
                lines.Add("[INVALID] " + S(x["path"]) + " · " + S(x["code"]) + " · " + S(x["message"]));
            }
        }
        SelectionText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已列出样例回归 suite";
    }

    private void OnDeliverable(object sender, RoutedEventArgs e)
    {
        if (AppServices.Regression is null) { ErrorText.Text = "样例回归服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var res = AppServices.Regression.Deliverable((PackIdBox.Text ?? "").Trim(), (PackVersionBox.Text ?? "").Trim(),
            (RecipeIdBox.Text ?? "").Trim(), "", "");
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); StatusText.Text = "交付门检查失败（见错误码与修复）"; return; }
        var lines = new List<string>
        {
            "deliverable=" + S(o["deliverable"]) + " · target=" + S(o["target_type"]) + " " + S(o["target_id"]) + "@" + S(o["target_version"]) +
                "（version_source=" + S(o["version_source"]) + "）",
            "suite=" + S(o["suite_id"]) + " v" + S(o["suite_version"]) + " · suite_digest=" + S(o["suite_digest"]) +
                " · bound_version=" + S(o["suite_bound_version"]) + " · cases_total=" + S(o["cases_total"]) + " · cases_executable=" + S(o["cases_executable"]),
            "reason=" + S(o["reason"]) + " · fix=" + S(o["fix"]),
        };
        if (o["reasons"] is JsonArray reasons)
        {
            foreach (var node in reasons)
            {
                if (node is not JsonObject r) continue;
                lines.Add("[REASON] " + S(r["code"]) + " · " + S(r["path"]) + " · " + S(r["message"]) + " · fix=" + S(r["fix"]));
            }
        }
        DeliverableText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已检查交付门：deliverable=" + S(o["deliverable"]);
    }

    private bool CheckSaveGate(string confirmCode, string reasonCode)
    {
        if (SaveConfirmCheck.IsChecked != true)
        {
            ErrorText.Text = "[" + confirmCode + "] 保存被拒绝：缺少显式确认（勾选确认框）；修复：先看结果，再勾选确认并填非空原因";
            StatusText.Text = "未保存：缺确认";
            return false;
        }
        if (((SaveReasonBox.Text ?? "").Trim()).Length == 0)
        {
            ErrorText.Text = "[" + reasonCode + "] 保存被拒绝：原因不能为空；修复：填写非空保存原因";
            StatusText.Text = "未保存：空原因";
            return false;
        }
        return true;
    }

    private void OnSaveSuite(object sender, RoutedEventArgs e)
    {
        if (AppServices.Regression is null) { ErrorText.Text = "样例回归服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        if (!CheckSaveGate("NF-REG-005", "NF-REG-006")) return;
        var target = (SuiteBox.Text ?? "").Trim();
        if (target.Length == 0) { ErrorText.Text = "[NF-REG-001] 需要 suite_id 或 suite.json 路径才能保存 suite"; return; }
        JsonObject? suite = _currentSuite;
        if (target.EndsWith(".json", StringComparison.OrdinalIgnoreCase))
        {
            try { suite = JsonNode.Parse(File.ReadAllText(target)) as JsonObject; }
            catch (Exception ex) { ErrorText.Text = "[NF-REG-002] 读不到/解析不了 suite 文件：" + ex.Message; return; }
        }
        else
        {
            var shown = AppServices.Regression.ShowSuite(target);
            if (shown.Result is JsonObject so) suite = so;
            else { ErrorText.Text = Err(shown); StatusText.Text = "保存 suite 失败：先显示/校验 suite"; return; }
        }
        if (suite is null) { ErrorText.Text = "[NF-REG-002] 没有可保存的 suite 对象"; return; }
        var res = AppServices.Regression.SaveSuite(suite, true, (SaveReasonBox.Text ?? "").Trim());
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); StatusText.Text = "保存 suite 失败：校验不过 / 同 id 异内容 NF-REG-007 / 写盘失败"; return; }
        ErrorText.Text = "";
        StatusText.Text = "已保存 suite：" + S(o["path"]) + "（suite_id=" + S(o["suite_id"]) + " already=" + S(o["already"]) + " suite_digest=" + S(o["suite_digest"]) + "）";
    }

    private void OnSaveReport(object sender, RoutedEventArgs e)
    {
        if (AppServices.Regression is null) { ErrorText.Text = "样例回归服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        if (_currentReport is null) { ErrorText.Text = "[NF-REG-001] 没有可保存的回归报告：先运行一次"; return; }
        if (!CheckSaveGate("NF-REG-008", "NF-REG-009")) return;
        var res = AppServices.Regression.SaveReport(_currentReport, true, (SaveReasonBox.Text ?? "").Trim());
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); StatusText.Text = "保存报告失败：被改/不自洽 NF-REG-011 零写 / 旧报告不覆盖"; return; }
        ErrorText.Text = "";
        StatusText.Text = "已保存报告：" + S(o["path"]) + "（report_id=" + S(o["report_id"]) + " already=" + S(o["already"]) + " verdict=" + S(o["verdict"]) + "）";
    }

    private void OnShowReport(object sender, RoutedEventArgs e)
    {
        if (AppServices.Regression is null) { ErrorText.Text = "样例回归服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var id = (ReportIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "[NF-REG-001] 需要报告 id（rr_...）；先运行并保存或 nf regression report list"; return; }
        var res = AppServices.Regression.ShowReport(id);
        if (res.Result is not JsonObject rep) { ErrorText.Text = Err(res); StatusText.Text = "显示报告失败：不存在/被改/不自洽"; return; }
        ErrorText.Text = "";
        ShowReport(rep);
        StatusText.Text = "已显示回归报告（report_digest/id/summary 复算自洽）";
    }

    private void OnVerifyReport(object sender, RoutedEventArgs e)
    {
        if (AppServices.Regression is null) { ErrorText.Text = "样例回归服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var id = (ReportIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "[NF-REG-001] 需要报告 id（rr_...）才能复核"; return; }
        var res = AppServices.Regression.VerifyReport(id);
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); StatusText.Text = "复核失败：报告不存在/坏 JSON"; return; }
        var lines = new List<string>
        {
            "valid=" + S(o["valid"]) + " · report_id=" + S(o["report_id"]) + " · report_digest=" + S(o["report_digest"]) +
                " · recomputed=" + S(o["recomputed_digest"]) + " · verify_digest=" + S(o["verify_digest"]),
            "current=" + S(o["current"]) + " · stale=" + S(o["stale"]) + " · suite_found=" + S(o["suite_found"]) + " · suite_digest_matches=" + S(o["suite_digest_matches"]),
        };
        if (o["issues"] is JsonArray issues)
        {
            foreach (var node in issues)
            {
                if (node is not JsonObject it) continue;
                lines.Add("[ISSUE] " + S(it["path"]) + " · " + S(it["code"]) + " · " + S(it["message"]));
            }
        }
        if (S(o["valid"]) == "True" && S(o["stale"]) == "True") lines.Add("报告完整性通过但 suite 已变更/缺失 → stale=true：旧报告是当时证据，不得冒充当前 suite 结果");
        FailureText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已复核回归报告：valid=" + S(o["valid"]) + " current=" + S(o["current"]) + " stale=" + S(o["stale"]);
    }

    private void OnListReports(object sender, RoutedEventArgs e)
    {
        if (AppServices.Regression is null) { ErrorText.Text = "样例回归服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var res = AppServices.Regression.ListReports();
        if (res.Result is not JsonObject doc) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "报告清单：共 " + S(doc["count"]) + " 份 · invalid " + (doc["invalid"] is JsonArray ia ? ia.Count : 0) };
        if (doc["reports"] is JsonArray reports)
        {
            foreach (var node in reports)
            {
                if (node is not JsonObject r) continue;
                lines.Add("[REPORT] " + S(r["id"]) + " · valid=" + S(r["valid"]) + " · verdict=" + S(r["verdict"]) +
                    " · passed=" + S(r["passed"]) + " failed=" + S(r["failed"]) + " skipped=" + S(r["skipped"]) +
                    " · suite=" + S(r["suite_id"]) + " · digest=" + S(r["report_digest"]) + " · " + S(r["path"]));
            }
        }
        if (doc["invalid"] is JsonArray inv)
        {
            foreach (var node in inv)
            {
                if (node is not JsonObject x) continue;
                lines.Add("[INVALID] " + S(x["path"]) + " · " + S(x["code"]) + " · " + S(x["message"]));
            }
        }
        SelectionText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已列出回归报告";
    }
}
