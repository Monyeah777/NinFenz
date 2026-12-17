using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-33 形态间一致性检查 Studio 页：policy list/show 只读；check 只读；report save 需勾选确认；report list/show/verify 只读。
/// 每 unit 状态只用文字标签 [CONSISTENT]/[MISMATCH]/[MISSING]/[UNKNOWN]（不只颜色）；三形态 observations（longform/cards/qa）显示 path/state/found/expected；
/// mismatch 定位 unit/form/path/expected/found；修复按钮按 report.repairs 的 action 调既有 CardService/ProjectionService/QaService 的 reset/reproject/edit（全部需勾选确认），
/// 不新造写正文路径、不静默改用户内容；修复后自动重跑只读 check。报告保存内容寻址不覆盖旧报告，旧报告可 show/verify 并标 current/stale。
/// 全部经 ConsistencyService 调同一 core op（与 CLI/MCP 同 report_digest/mismatches/repairs）；键盘：列表回车/按钮 AccessKey；读屏 AutomationProperties.Name/LiveSetting。
/// 本机 WinUI 构建/UI smoke 未实跑时在方案 §10 如实登记。
/// </summary>
public sealed partial class ConsistencyPage : Page
{
    private readonly List<JsonObject> _units = new();
    private readonly List<JsonObject> _mismatches = new();
    private JsonObject? _lastReport;
    private string _selectedReportId = "";
    private string _selectedPolicyId = "";

    public ConsistencyPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static string Short(string? v)
    {
        var s = v ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") + " · 修复：" + (r.Error?.Fix ?? "检查 policy/artifact 输入") + "（message 内含 path）";

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Consistency?.Root ?? "(未就绪)") +
            " · 策略：<root>/consistency-policies；报告：<root>/consistency-reports；只读输入：<root>/projections(V6-30 longform) + <root>/card-decks(V6-31 cards) + <root>/qa-sets(V6-32 qa) + point-units/computed-numbers(当前 source canonical)";
        RefreshPolicies();
        RefreshReports();
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnRefresh(object sender, RoutedEventArgs e)
    {
        RefreshPolicies();
        RefreshReports();
    }

    private void RefreshPolicies()
    {
        if (AppServices.Consistency is null)
        {
            StatusText.Text = "一致性服务未就绪：" + (AppServices.Error ?? "请稍后重试");
            return;
        }
        PolicyList.Items.Clear();
        var res = AppServices.Consistency.PolicyList();
        if (res.Result is not JsonObject list)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取一致性策略列表失败";
            return;
        }
        foreach (var it in (list["policies"] as JsonArray) ?? new JsonArray())
        {
            if (it is not JsonObject o) continue;
            PolicyList.Items.Add(S(o["id"]) + " · v" + S(o["version"]) + " · valid=" + S(o["valid"]) +
                " · units=" + S(o["units_count"]) + " · " + S(o["title"]) + " · policy_digest=" + Short(S(o["policy_digest"])));
        }
        if (string.IsNullOrWhiteSpace(PolicyIdBox.Text) && PolicyList.Items.Count > 0)
        {
            var line = PolicyList.Items[0]?.ToString() ?? "";
            PolicyIdBox.Text = line.Split(' ')[0];
        }
        StatusText.Text = "一致性策略数：" + S(list["count"]) + "（只读；选择后「看策略」或直接「运行检查」）";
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
        if (AppServices.Consistency is null) return;
        var id = SelectedPolicyId();
        if (id.Length == 0) { StatusText.Text = "请选择或输入 policy id"; return; }
        var res = AppServices.Consistency.PolicyShow(id);
        if (res.Result is not JsonObject sp)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取策略失败";
            return;
        }
        _selectedPolicyId = id;
        var policy = sp["policy"] as JsonObject;
        var lines = new List<string>
        {
            "policy " + id + " · valid=" + S(sp["valid"]) + " · policy_digest=" + S(sp["policy_digest"]),
            "source_graph=" + S((policy?["source_graph"] as JsonObject)?["id"]) + " @ " + S((policy?["source_graph"] as JsonObject)?["digest"]),
            "artifacts=" + S(policy?["artifacts"])
        };
        foreach (var u in (policy?["units"] as JsonArray) ?? new JsonArray())
        {
            if (u is not JsonObject uo) continue;
            lines.Add("unit " + S(uo["id"]) + " kind=" + S(uo["kind"]) + " source=" + S(uo["source_id"]) + " field=" + S(uo["field"]) +
                " match=" + S(uo["match"]) + " normalize=" + S(uo["normalize"]) + " forms=" + S(uo["forms"]));
        }
        foreach (var i in (sp["issues"] as JsonArray) ?? new JsonArray())
        {
            if (i is not JsonObject io) continue;
            lines.Add("! [" + S(io["code"]) + "] " + S(io["path"]) + " " + S(io["message"]) + " → 修复：" + S(io["fix"]));
        }
        PolicyText.Text = string.Join("\n", lines);
        ErrorText.Text = S(sp["valid"]) == "True" ? "" : string.Join("\n", lines.Where(l => l.StartsWith("! ")));
    }

    private void RefreshReports()
    {
        if (AppServices.Consistency is null) return;
        ReportList.Items.Clear();
        var res = AppServices.Consistency.ReportList();
        if (res.Result is not JsonObject rl)
        {
            ErrorText.Text = Err(res);
            return;
        }
        foreach (var it in (rl["reports"] as JsonArray) ?? new JsonArray())
        {
            if (it is not JsonObject o) continue;
            var sm = o["summary"] as JsonObject;
            ReportList.Items.Add(S(o["id"]) + " · valid=" + S(o["valid"]) + " · passed=" + S(sm?["passed"]) +
                " · units=" + S(sm?["units"]) + " mismatch=" + S(sm?["mismatch"]) + " missing=" + S(sm?["missing"]) +
                " unknown=" + S(sm?["unknown"]) + " · policy=" + S(o["policy_id"]) + " v" + S(o["policy_version"]) +
                " · report_digest=" + Short(S(o["report_digest"])) + " · " + S(o["created_at"]));
        }
        StatusText.Text = "报告历史数：" + S(rl["count"]) + "（只读；旧报告不覆盖也不冒充当前）";
    }

    private void OnRun(object sender, RoutedEventArgs e)
    {
        if (AppServices.Consistency is null) return;
        var id = SelectedPolicyId();
        if (id.Length == 0) { StatusText.Text = "请选择或输入 policy id"; return; }
        var res = AppServices.Consistency.Check(id, DeckIdBox.Text, QaSetIdBox.Text);
        if (res.Result is not JsonObject report)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "运行一致性检查失败（未改任何文件；按错误 path/fix 修正）";
            return;
        }
        ErrorText.Text = "";
        RenderReport(report, "check 完成（只读）");
    }

    private static string StateTag(string state) =>
        state == "consistent" ? "[CONSISTENT]" : (state == "mismatch" ? "[MISMATCH]" : (state == "missing" ? "[MISSING]" : "[UNKNOWN]"));

    private void RenderReport(JsonObject r, string prefix)
    {
        _lastReport = r;
        UnitList.Items.Clear();
        MismatchList.Items.Clear();
        _units.Clear();
        _mismatches.Clear();
        var sm = r["summary"] as JsonObject;
        SummaryText.Text = prefix + " · policy=" + S(r["policy_id"]) + " v" + S(r["policy_version"]) +
            " · passed=" + S(sm?["passed"]) + " · units=" + S(sm?["units"]) + " consistent=" + S(sm?["consistent"]) +
            " mismatch=" + S(sm?["mismatch"]) + " missing=" + S(sm?["missing"]) + " unknown=" + S(sm?["unknown"]) +
            " · observations=" + S(sm?["observations"]) + " matched=" + S(sm?["matched"]) + " mismatched=" + S(sm?["mismatched"]) +
            " missing_observations=" + S(sm?["missing_observations"]) + " unknown_observations=" + S(sm?["unknown_observations"]) +
            " · report_id=" + S(r["id"]) + " · report_digest=" + S(r["report_digest"]) +
            " · " + S((r["source_graph"] as JsonObject)?["current_digest"]).Substring(0, Math.Min(12, S((r["source_graph"] as JsonObject)?["current_digest"]).Length));
        foreach (var u in (r["units"] as JsonArray) ?? new JsonArray())
        {
            if (u is not JsonObject o) continue;
            _units.Add(o);
            UnitList.Items.Add(StateTag(S(o["state"])) + " " + S(o["unit_id"]) + " · kind=" + S(o["kind"]) +
                " · expected=" + S(o["expected"]) + " · forms=" + S(o["forms"]));
        }
        foreach (var m in (r["mismatches"] as JsonArray) ?? new JsonArray())
        {
            if (m is not JsonObject o) continue;
            _mismatches.Add(o);
            var rep = o["repair"] as JsonObject;
            MismatchList.Items.Add("[MISMATCH] " + S(o["unit_id"]) + " form=" + S(o["form"]) + " path=" + S(o["path"]) +
                " expected=" + S(o["expected"]) + " found=" + S(o["found"]) +
                " · FIX=" + S(rep?["action"]) + " (requires_confirm=" + S(rep?["requires_confirm"]) + ")");
        }
        var errs = new List<string>();
        foreach (var i in (r["issues"] as JsonArray) ?? new JsonArray())
        {
            if (i is not JsonObject io) continue;
            errs.Add("[" + S(io["code"]) + "] " + S(io["path"]) + " " + S(io["message"]) + " → 修复：" + S(io["fix"]));
        }
        foreach (var w in (r["warnings"] as JsonArray) ?? new JsonArray())
        {
            if (w is not JsonObject wo) continue;
            errs.Add("WARN [" + S(wo["code"]) + "] " + S(wo["path"]) + " " + S(wo["message"]));
        }
        ErrorText.Text = string.Join("\n", errs);
        StatusText.Text = S(sm?["passed"]) == "True"
            ? "一致性检查通过：所有声明单元三形态一致（passed=true）；仍不自动改任何内容"
            : "一致性检查未通过：mismatch=" + S(sm?["mismatch"]) + " missing=" + S(sm?["missing"]) + " unknown=" + S(sm?["unknown"]) +
              "（都不是 passed；选中 unit 看三形态 found/expected，选中 mismatch 看修复建议；修复需勾选确认）";
        if (r["repairs"] is JsonArray reps && reps.Count > 0)
            StatusText.Text += " · 修复建议 " + reps.Count + " 条（全部 requires_confirm=true，走既有 card-reset/card-reproject/projection-reset/projection-reproject/qa-edit/qa-reproject）";
        UnitDetailText.Text = "";
        RepairDetailText.Text = "";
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
            "unit " + S(u["unit_id"]) + " · state=" + S(u["state"]) + " · kind=" + S(u["kind"]) + " · field=" + S(u["field"]) +
                " · match=" + S(u["match"]) + " · normalize=" + S(u["normalize"]) + " · source_id=" + S(u["source_id"]),
            "expected=" + S(u["expected"]) + " · expected_text（当前 source canonical）=" + S(u["expected_text"])
        };
        foreach (var o in (u["observations"] as JsonArray) ?? new JsonArray())
        {
            if (o is not JsonObject oo) continue;
            lines.Add("  [" + S(oo["form"]) + "] state=" + S(oo["state"]) + " path=" + S(oo["path"]) + " field=" + S(oo["field"]) +
                " · found=" + S(oo["found"]) + " · expected=" + S(oo["expected"]) +
                " · artifact=" + S(oo["artifact_id"]) + " occurrence=" + S(oo["occurrence_id"]) +
                " · digest=" + Short(S(oo["digest"])) + (S(oo["reason"]).Length > 0 ? " · reason=" + S(oo["reason"]) : ""));
        }
        lines.Add("跳转：longform → projections/" + S((_lastReport?["inputs"] as JsonArray)?.FirstOrDefault(x => S(x?["form"]) == "longform")?["id"]) + ".json#placements；cards → card-decks/" + S((_lastReport?["inputs"] as JsonArray)?.FirstOrDefault(x => S(x?["form"]) == "cards")?["id"]) + ".json#cards；qa → qa-sets/" + S((_lastReport?["inputs"] as JsonArray)?.FirstOrDefault(x => S(x?["form"]) == "qa")?["id"]) + ".json#items");
        UnitDetailText.Text = string.Join("\n", lines);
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
        var rep = m["repair"] as JsonObject;
        RepairDetailText.Text = "[MISMATCH] unit=" + S(m["unit_id"]) + " form=" + S(m["form"]) + " path=" + S(m["path"]) +
            " field=" + S(m["field"]) + "\n  expected=" + S(m["expected"]) + "\n  found=" + S(m["found"]) +
            "\n  found_text=" + S(m["found_text"]) + "\n  artifact=" + S(m["artifact_id"]) + " occurrence=" + S(m["occurrence_id"]) +
            " digest=" + S(m["digest"]) +
            "\n  修复建议 action=" + S(rep?["action"]) + " op=" + S(rep?["op"]) + " requires_confirm=" + S(rep?["requires_confirm"]) +
            "\n  command: " + S(rep?["command"]) + "\n  payload: " + S(rep?["payload"]) + "\n  why: " + S(rep?["why"]);
    }

    private bool EnsureWritable()
    {
        if (AppServices.Consistency is null) return false;
        if (ConfirmBox.IsChecked != true) { StatusText.Text = "写操作需先勾选「确认写入」（零副作用）"; return false; }
        return true;
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        if (_lastReport is null) { StatusText.Text = "请先运行只读 check 得到报告再保存"; return; }
        var res = AppServices.Consistency!.ReportSave(_lastReport, true);
        if (res.Result is not JsonObject saved)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "保存报告失败（未写入；旧报告不变）";
            return;
        }
        ErrorText.Text = "";
        StatusText.Text = "报告已保存：" + S(saved["report_id"]) + " · " + (S(saved["already"]) == "True" ? "already（幂等，未覆盖旧报告）" : "saved") +
            " · path=" + S(saved["path"]) + " · report_digest=" + Short(S(saved["report_digest"]));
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
        if (AppServices.Consistency is null) return;
        var id = SelectedReportId();
        if (id.Length == 0) { StatusText.Text = "请先在报告历史里选一份（或先保存报告）"; return; }
        var res = AppServices.Consistency.ReportShow(id);
        if (res.Result is not JsonObject sh || sh["report"] is not JsonObject report)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取已保存报告失败";
            return;
        }
        ErrorText.Text = "";
        RenderReport(report, "已存报告 " + id + " · valid=" + S(sh["valid"]) + " · current=" + S(sh["current"]) + " · stale=" + S(sh["stale"]));
        if (S(sh["stale"]) == "True")
            ErrorText.Text = string.Join("\n", ((sh["stale_reasons"] as JsonArray) ?? new JsonArray()).Select(x => "[STALE] " + S(x?["message"]) + " → " + S(x?["fix"])));
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.Consistency is null) return;
        var id = SelectedReportId();
        if (id.Length == 0) { StatusText.Text = "请先在报告历史里选一份（或看当前报告 id 后输入）"; return; }
        var res = AppServices.Consistency.ReportVerify(id);
        if (res.Result is not JsonObject v)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "复核报告失败";
            return;
        }
        ErrorText.Text = string.Join("\n", ((v["issues"] as JsonArray) ?? new JsonArray()).Select(x => "[" + S(x?["code"]) + "] " + S(x?["path"]) + " " + S(x?["message"]) + " → " + S(x?["fix"])));
        StatusText.Text = "报告复核：" + id + " · valid=" + S(v["valid"]) + " · report_digest=" + Short(S(v["report_digest"])) +
            " · recomputed=" + Short(S(v["recomputed_digest"])) + " · current=" + S(v["current"]) + " · stale=" + S(v["stale"]) +
            (S(v["valid"]) == "True" ? " · 摘要与被改检测有效" : " · 报告被改/不合法（旧报告仍可追但不可信）") +
            (S(v["stale"]) == "True" ? " · 旧报告不冒充当前，请重跑 check 生成新报告" : "");
    }

    private void OnRepair(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        var i = MismatchList.SelectedIndex;
        if (i < 0 || i >= _mismatches.Count) { StatusText.Text = "请先在 mismatch 列表选一条（修复建议 requires_confirm=true）"; return; }
        var rep = _mismatches[i]["repair"] as JsonObject;
        if (rep is null) { StatusText.Text = "该条没有修复建议"; return; }
        var action = S(rep["action"]);
        var artifact = S(rep["artifact_id"]);
        var occ = S(rep["occurrence_id"]);
        var payload = rep["payload"] as JsonObject;
        CoreResponse res;
        if (action == "card-reset") res = AppServices.Cards!.Reset(artifact, occ, true);
        else if (action == "card-reproject") res = AppServices.Cards!.Reproject(artifact, true);
        else if (action == "projection-reset") res = AppServices.Projections!.Reset(artifact, occ, true);
        else if (action == "projection-reproject") res = AppServices.Projections!.Reproject(artifact, true);
        else if (action == "qa-edit")
        {
            var answer = payload is null ? "" : S(payload["answer"]);
            res = AppServices.Qa!.Edit(artifact, occ, null, answer.Length > 0 ? answer : null, true);
        }
        else if (action == "qa-reproject") res = AppServices.Qa!.Reproject(artifact, true);
        else { StatusText.Text = "未知修复 action：" + action + "（只允许既有 card-reset/card-reproject/projection-reset/projection-reproject/qa-edit/qa-reproject）"; return; }
        if (res.Result is not JsonObject op)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "应用修复失败（" + action + " 按核心错误零写入）；旧内容未变";
            return;
        }
        ErrorText.Text = "";
        StatusText.Text = "已按既有 op 应用修复 " + action + "（artifact=" + artifact + " occurrence=" + occ + "；--confirm 由勾选确认给出；" +
            (S(op["already"]) == "True" ? "already 幂等" : "已写入") + "）→ 自动重跑只读 check 复核";
        RefreshReports();
        OnRun(sender, e);
    }
}
