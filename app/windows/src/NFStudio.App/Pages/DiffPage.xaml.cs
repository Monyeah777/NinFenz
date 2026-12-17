using System;
using System.Collections.Generic;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-43 产物 diff / 两次装配对照 Studio 页（静态面）：经 DiffService 调同一核心 op
/// diff-build/show/verify/list/save/accept/acceptance-list/acceptance-show/source。
/// 并排显示 from/to 的逐条 before/after 文本 + 行级 Myers +/- hunks + source_refs、summary/report_digest；
/// 选一条 change 可回源（fresh/stale/missing）；接受必须显式选侧 from|to + 勾选确认 + 原因（NF-AD-011/012/013/005）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕阅读器未跑，方案 §10 登记）。
/// </summary>
public sealed partial class DiffPage : Page
{
    private JsonObject? _currentReport;
    private readonly List<JsonObject> _changes = new();

    public DiffPage()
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
        RootText.Text = "数据根：" + (AppServices.Diff?.Root ?? "(未就绪)") +
            " · diff build/show/verify/list/source 只读不写数据根、不改交付指针；只有显式保存才写 assembly-diffs/；只有显式选侧 + 确认的 accept 才写 delivery-acceptances/ 记录与 current.json 指针";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnFromKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnBuild(sender, e); e.Handled = true; }
    }

    private void OnToKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnBuild(sender, e); e.Handled = true; }
    }

    private void ClearDisplay()
    {
        _currentReport = null;
        _changes.Clear();
        ErrorText.Text = "";
        SummaryText.Text = "";
        DigestText.Text = "";
        HunkText.Text = "";
        SourceText.Text = "";
        VerifyText.Text = "";
        AcceptanceText.Text = "";
        ChangesList.Items.Clear();
        BeforeList.Items.Clear();
        AfterList.Items.Clear();
    }

    private static string RefsBrief(JsonNode? u)
    {
        if (u is not JsonObject o || o["source_refs"] is not JsonArray refs) return "";
        var parts = new List<string>();
        foreach (var rn in refs)
        {
            if (rn is not JsonObject r) continue;
            parts.Add(S(r["kind"]) + ":" + S(r["ref"]) + " @ " + S(r["path"]) + " " + S(r["locator"]));
        }
        return string.Join(" | ", parts);
    }

    private static string Tag(string state) =>
        state == "changed" ? "[CHANGED]" : state == "added" ? "[ADDED]" : state == "removed" ? "[REMOVED]" : "[?]";

    private void ShowChange(JsonObject c)
    {
        var lines = new List<string>
        {
            S(c["id"]) + " · " + S(c["kind"]) + " " + S(c["path"]) + " · state=" + S(c["state"]),
        };
        var b = c["before"] as JsonObject;
        var a = c["after"] as JsonObject;
        if (b is not null) lines.Add("[before] digest=" + S(b["digest"]) + " key=" + S(b["key"]) + " ordinal=" + S(b["ordinal"]) + " · " + RefsBrief(b));
        if (a is not null) lines.Add("[after]  digest=" + S(a["digest"]) + " key=" + S(a["key"]) + " ordinal=" + S(a["ordinal"]) + " · " + RefsBrief(a));
        if (c["line_diff"] is JsonObject ld)
        {
            lines.Add("line_diff algorithm=" + S(ld["algorithm"]) + " exact=" + S(ld["exact"]) + " context=" + S(ld["context"]) + " stats=" + S(ld["stats"]));
            if (ld["hunks"] is JsonArray hunks)
            {
                foreach (var hn in hunks)
                {
                    if (hn is not JsonObject h) continue;
                    lines.Add("@@ -" + S(h["a_start"]) + "," + S(h["a_count"]) + " +" + S(h["b_start"]) + "," + S(h["b_count"]) + " @@");
                    if (h["lines"] is JsonArray hl)
                    {
                        foreach (var ln in hl)
                        {
                            if (ln is JsonObject lo) lines.Add("  " + S(lo["op"]) + " " + S(lo["text"]));
                        }
                    }
                }
            }
        }
        HunkText.Text = string.Join("\n", lines);
    }

    private void OnChangeSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = ChangesList.SelectedIndex;
        if (i >= 0 && i < _changes.Count) ShowChange(_changes[i]);
    }

    private void ShowReport(JsonObject rep)
    {
        _currentReport = rep;
        _changes.Clear();
        ChangesList.Items.Clear();
        BeforeList.Items.Clear();
        AfterList.Items.Clear();
        var sm = rep["summary"] as JsonObject;
        var al = rep["align"] as JsonObject;
        var inp = rep["inputs"] as JsonObject;
        var f = inp?["from"] as JsonObject;
        var t = inp?["to"] as JsonObject;
        var ls = sm?["line_stats"] as JsonObject;
        SummaryText.Text = "changed=" + S(sm?["changed"]) + " added=" + S(sm?["added"]) + " removed=" + S(sm?["removed"]) +
            " identical=" + S(sm?["identical"]) + " total_changes=" + S(sm?["total_changes"]) +
            " · line_stats +" + S(ls?["added"]) + "/-" + S(ls?["removed"]) + " =" + S(ls?["equal"]) +
            " · units=" + S(sm?["units_from"]) + "→" + S(sm?["units_to"]) + " · first_change=" + S(sm?["first_change"]);
        DigestText.Text = "报告 " + S(rep["id"]) + " · report_digest=" + S(rep["report_digest"]) + " · created_at=" + S(rep["created_at"]) +
            "\nfrom " + S(f?["kind"]) + ":" + S(f?["ref"]) + " (form=" + S(f?["form"]) + " units=" + S(f?["units"]) + " digest=" + S(f?["digest"]) + ")" +
            "\nto   " + S(t?["kind"]) + ":" + S(t?["ref"]) + " (form=" + S(t?["form"]) + " units=" + S(t?["units"]) + " digest=" + S(t?["digest"]) + ")" +
            "\nalign strategy=" + S(al?["strategy"]) + " key=" + S(al?["key"]) + " · " + S(al?["note"]);
        if (rep["changes"] is JsonArray arr && arr.Count > 0)
        {
            var idx = 0;
            foreach (var node in arr)
            {
                if (node is not JsonObject c) continue;
                var tag = Tag(S(c["state"]));
                var ld = c["line_diff"] as JsonObject;
                var stt = ld?["stats"] as JsonObject;
                ChangesList.Items.Add(tag + " " + S(c["kind"]) + " " + S(c["path"]) + " · id=" + S(c["id"]) +
                    " · +" + S(stt?["added"]) + "/-" + S(stt?["removed"]));
                _changes.Add(c);
                var b = c["before"] as JsonObject;
                var a = c["after"] as JsonObject;
                BeforeList.Items.Add("#" + idx + " " + tag + " " + S(c["path"]) + " · " + (b is null ? "（无 before：added）" : S(b["text"])));
                AfterList.Items.Add("#" + idx + " " + tag + " " + S(c["path"]) + " · " + (a is null ? "（无 after：removed）" : S(a["text"])));
                idx++;
            }
            if (_changes.Count > 0) { ChangesList.SelectedIndex = 0; ShowChange(_changes[0]); }
        }
        else
        {
            ChangesList.Items.Add("[IDENTICAL] 0 changes · from/to 内容 digest 相同 → identical=" + S(sm?["identical"]));
            HunkText.Text = "[IDENTICAL] 两侧装配结果一致：没有 [CHANGED] / [ADDED] / [REMOVED]；identical 只在 0 changes 且内容 digest 相同 时为 true";
        }
    }

    private void OnBuild(object sender, RoutedEventArgs e)
    {
        if (AppServices.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var fromSpec = (FromBox.Text ?? "").Trim();
        var toSpec = (ToBox.Text ?? "").Trim();
        if (fromSpec.Length == 0 || toSpec.Length == 0)
        {
            ErrorText.Text = "[NF-AD-001] 需要 from 与 to（如 run:runs/po_demo/r1 与 run:runs/po_demo/r2，或 output:out/from.md 与 output:out/to.md）";
            StatusText.Text = "未比较：缺 from/to";
            return;
        }
        var res = AppServices.Diff.Build(fromSpec, toSpec);
        if (res.Result is not JsonObject rep) { ErrorText.Text = Err(res); StatusText.Text = "比较失败（见错误码与修复；形态不一致 NF-AD-016，输入不安全 NF-AD-002，摘要不符 NF-AD-003）"; return; }
        ClearDisplay();
        ShowReport(rep);
        ErrorText.Text = "";
        var sm = rep["summary"] as JsonObject;
        StatusText.Text = "已比较：changed=" + S(sm?["changed"]) + " added=" + S(sm?["added"]) + " removed=" + S(sm?["removed"]) +
            " identical=" + S(sm?["identical"]) + "（只读：未写数据根、未改交付指针）";
    }

    private void OnListReports(object sender, RoutedEventArgs e)
    {
        if (AppServices.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var res = AppServices.Diff.List();
        if (res.Result is not JsonObject doc) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "diff 报告清单：共 " + S(doc["count"]) + " 份 · invalid " + (doc["invalid"] is JsonArray ia ? ia.Count : 0) };
        if (doc["reports"] is JsonArray rows)
        {
            foreach (var node in rows)
            {
                if (node is not JsonObject r) continue;
                var sm = r["summary"] as JsonObject;
                var f = r["from"] as JsonObject;
                var t = r["to"] as JsonObject;
                lines.Add("[DIFF] " + S(r["id"]) + " · valid=" + S(r["valid"]) + " issues=" + S(r["issues_count"]) +
                    " · " + S(f?["kind"]) + ":" + S(f?["ref"]) + " → " + S(t?["kind"]) + ":" + S(t?["ref"]) +
                    " · changed=" + S(sm?["changed"]) + " added=" + S(sm?["added"]) + " removed=" + S(sm?["removed"]) +
                    " identical=" + S(sm?["identical"]) + " · digest=" + S(r["report_digest"]) + " · " + S(r["created_at"]) + " · " + S(r["path"]));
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
        VerifyText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已列出 diff 报告";
    }

    private string CurrentReportId() => (ReportIdBox.Text ?? "").Trim().Length > 0 ? (ReportIdBox.Text ?? "").Trim() : S(_currentReport?["id"]);

    private void OnShowReport(object sender, RoutedEventArgs e)
    {
        if (AppServices.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var id = CurrentReportId();
        if (id.Length == 0) { ErrorText.Text = "[NF-AD-001] 需要报告 id（ad_...）或先比较一次"; return; }
        var res = AppServices.Diff.Show(id);
        if (res.Result is not JsonObject rep) { ErrorText.Text = Err(res); StatusText.Text = "显示失败：报告被改（NF-AD-005）或不存在（NF-AD-006）"; return; }
        ClearDisplay();
        ReportIdBox.Text = S(rep["id"]);
        ShowReport(rep);
        ErrorText.Text = "";
        StatusText.Text = "已显示并复核 diff 报告 " + S(rep["id"]);
    }

    private void OnVerifyReport(object sender, RoutedEventArgs e)
    {
        if (AppServices.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var id = CurrentReportId();
        if (id.Length == 0) { ErrorText.Text = "[NF-AD-001] 需要报告 id（ad_...）或先比较一次"; return; }
        var res = AppServices.Diff.Verify(id);
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); return; }
        var lines = new List<string>
        {
            "verify " + S(o["report_id"]) + " · valid=" + S(o["valid"]) + " · current=" + S(o["current"]) + " · stale=" + S(o["stale"]) +
                " · report_digest=" + S(o["report_digest"]) + " · recomputed=" + S(o["recomputed_digest"]) + " · verify_digest=" + S(o["verify_digest"]),
        };
        if (o["inputs_checked"] is JsonArray checks)
        {
            foreach (var node in checks)
            {
                if (node is not JsonObject c) continue;
                lines.Add("[INPUT " + S(c["side"]) + "] resolved=" + S(c["resolved"]) + " match=" + S(c["match"]) +
                    " recorded=" + S(c["recorded"]) + " current=" + S(c["current"]) + " error=" + S(c["error"]));
            }
        }
        if (o["issues"] is JsonArray issues)
        {
            foreach (var node in issues)
            {
                if (node is not JsonObject it) continue;
                lines.Add("[ISSUE] " + S(it["path"]) + " · " + S(it["code"]) + " · " + S(it["message"]) + " · fix=" + S(it["fix"]));
            }
        }
        VerifyText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已复核 diff 报告：valid=" + S(o["valid"]) + " stale=" + S(o["stale"]);
    }

    private void OnSource(object sender, RoutedEventArgs e)
    {
        if (AppServices.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var id = CurrentReportId();
        if (id.Length == 0) { ErrorText.Text = "[NF-AD-001] 需要报告 id（ad_...）或先比较一次"; return; }
        var cid = (ChangeIdBox.Text ?? "").Trim();
        if (cid.Length == 0 && _currentReport?["changes"] is JsonArray arr && arr.Count > 0 && arr[0] is JsonObject c0) cid = S(c0["id"]);
        if (cid.Length == 0) { ErrorText.Text = "[NF-AD-001] 需要 change id（chg_...）或先选中一条 change"; return; }
        var res = AppServices.Diff.Source(id, cid);
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); return; }
        var sm = o["summary"] as JsonObject;
        var lines = new List<string>
        {
            "source " + S(o["change_id"]) + " · " + S(o["kind"]) + " " + S(o["path"]) + " (" + S(o["state"]) + ")" +
                " · total=" + S(sm?["total"]) + " fresh=" + S(sm?["fresh"]) + " stale=" + S(sm?["stale"]) + " missing=" + S(sm?["missing"]) +
                " · source_digest=" + S(o["source_digest"]),
        };
        if (o["sources"] is JsonArray sources)
        {
            foreach (var node in sources)
            {
                if (node is not JsonObject s) continue;
                lines.Add("[" + S(s["state"]).ToUpperInvariant() + "] " + S(s["side"]) + " · " + S(s["kind"]) + ":" + S(s["ref"]) +
                    " @ " + S(s["path"]) + " " + S(s["locator"]) + " · digest=" + S(s["digest"]) + " actual=" + S(s["actual"]) +
                    (S(s["excerpt"]).Length > 0 ? " · excerpt=" + S(s["excerpt"]) : ""));
            }
        }
        if (o["issues"] is JsonArray issues)
        {
            foreach (var node in issues)
            {
                if (node is not JsonObject it) continue;
                lines.Add("[ISSUE] " + S(it["path"]) + " · " + S(it["code"]) + " · " + S(it["message"]));
            }
        }
        SourceText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已回源：" + S(sm?["fresh"]) + "/" + S(sm?["total"]) + " fresh";
    }

    private bool CheckDiffSaveGate()
    {
        if (SaveConfirmCheck.IsChecked != true)
        {
            ErrorText.Text = "[NF-AD-007] 保存 diff 报告被拒绝：缺少显式确认（勾选确认框）；修复：先看报告，再勾选确认并填非空原因";
            StatusText.Text = "未保存：缺确认";
            return false;
        }
        if (((SaveReasonBox.Text ?? "").Trim()).Length == 0)
        {
            ErrorText.Text = "[NF-AD-008] 保存 diff 报告被拒绝：原因不能为空；修复：填写非空保存原因";
            StatusText.Text = "未保存：空原因";
            return false;
        }
        return true;
    }

    private void OnSaveReport(object sender, RoutedEventArgs e)
    {
        if (AppServices.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        if (_currentReport is null) { ErrorText.Text = "[NF-AD-001] 没有可保存的 diff 报告：先比较一次"; return; }
        if (!CheckDiffSaveGate()) return;
        var res = AppServices.Diff.Save(_currentReport, true, (SaveReasonBox.Text ?? "").Trim());
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); StatusText.Text = "保存失败：报告被改 NF-AD-005 / 同 id 异内容 NF-AD-009 / 写盘失败；未改交付指针"; return; }
        ErrorText.Text = "";
        StatusText.Text = "已保存 diff 报告：" + S(o["path"]) + "（report_id=" + S(o["report_id"]) + " already=" + S(o["already"]) + " report_digest=" + S(o["report_digest"]) + "；保存未改交付指针）";
    }

    private void OnAccept(object sender, RoutedEventArgs e)
    {
        if (AppServices.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var id = CurrentReportId();
        if (id.Length == 0) { ErrorText.Text = "[NF-AD-001] 需要已保存报告 id（ad_...）：接受只针对已保存报告"; return; }
        var side = (AcceptSideBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "";
        if (side != "from" && side != "to")
        {
            ErrorText.Text = "[NF-AD-011] 接受 diff 结果被拒绝：必须显式选择 side=from 或 side=to（绝不默认选边/不自动选新）";
            StatusText.Text = "未接受：未选侧";
            return;
        }
        if (AcceptConfirmCheck.IsChecked != true)
        {
            ErrorText.Text = "[NF-AD-012] 接受 diff 结果被拒绝：缺少显式确认（勾选确认框）；修复：先看差异，再勾选确认并填原因";
            StatusText.Text = "未接受：缺确认";
            return;
        }
        var res = AppServices.Diff.Accept(id, side, true, (AcceptReasonBox.Text ?? "").Trim());
        if (res.Result is not JsonObject rec) { ErrorText.Text = Err(res); StatusText.Text = "接受被拒绝：stale NF-AD-013 / 被改 NF-AD-005 / 冲突 NF-AD-014（见错误码与修复）"; return; }
        AcceptanceText.Text = "已显式接受：side=" + S(rec["side"]) + " · acceptance=" + S(rec["id"]) + " · report=" + S(rec["report_id"]) + "@" + S(rec["report_digest"]) +
            " · chosen=" + S((rec["chosen"] as JsonObject)?["kind"]) + ":" + S((rec["chosen"] as JsonObject)?["ref"]) +
            " · accepted_by=" + S(rec["accepted_by"]) + " · at=" + S(rec["at"]) + " · accept_digest=" + S(rec["accept_digest"]) +
            " · 记录存于 delivery-acceptances/" + S(rec["id"]) + ".json，current.json 指针指向它（比较/保存从未改指针）";
        ErrorText.Text = "";
        StatusText.Text = "已接受 diff 结果：side=" + S(rec["side"]) + " acceptance=" + S(rec["id"]);
    }

    private void OnListAcceptances(object sender, RoutedEventArgs e)
    {
        if (AppServices.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var res = AppServices.Diff.ListAcceptances();
        if (res.Result is not JsonObject doc) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "接受记录：共 " + S(doc["count"]) + " 条 · invalid " + (doc["invalid"] is JsonArray ia ? ia.Count : 0) };
        if (doc["current"] is JsonObject cur && cur["pointer"] is JsonObject p)
        {
            lines.Add("[CURRENT] valid=" + S(cur["valid"]) + " · acceptance=" + S(p["acceptance_id"]) + " · side=" + S(p["side"]) +
                " · report=" + S(p["report_id"]) + " · chosen=" + S((p["chosen"] as JsonObject)?["kind"]) + ":" + S((p["chosen"] as JsonObject)?["ref"]) +
                " · at=" + S(p["at"]) + " · accepted_by=" + S(p["accepted_by"]));
        }
        else
        {
            lines.Add("[CURRENT] 无（还没有显式 accept；比较/保存不会自动产生交付版指针；绝不自动选新）");
        }
        if (doc["acceptances"] is JsonArray rows)
        {
            foreach (var node in rows)
            {
                if (node is not JsonObject a) continue;
                lines.Add("[ACCEPT] " + S(a["id"]) + " · valid=" + S(a["valid"]) + " issues=" + S(a["issues_count"]) + " · report=" + S(a["report_id"]) +
                    " · side=" + S(a["side"]) + " · by=" + S(a["accepted_by"]) + " · at=" + S(a["at"]) + " · " + S(a["path"]));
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
        AcceptanceText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已列出接受记录与当前交付版指针";
    }
}
