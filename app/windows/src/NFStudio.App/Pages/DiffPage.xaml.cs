using System;
using System.Collections.Generic;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.Diff;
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
/// A-02：读/展示路径经 Domain/Diff 的 typed view + DiffViewParser + DiffPageViewModel；页面不碰 JSON 节点。
/// </summary>
public sealed partial class DiffPage : Page
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly DiffPageViewModel _vm = new();

    public DiffPage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.Diff?.Root ?? "(未就绪)") +
            " · diff build/show/verify/list/source 只读不写数据根、不改交付指针；只有显式保存才写 assembly-diffs/；只有显式选侧 + 确认的 accept 才写 delivery-acceptances/ 记录与 current.json 指针";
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
        _vm.Reset();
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

    private static string StateTag(string state) =>
        state == "changed" ? "[CHANGED]" : state == "added" ? "[ADDED]" : state == "removed" ? "[REMOVED]" : "[?]";

    private void ShowChange(DiffChange c)
    {
        var lines = new List<string>
        {
            c.Id + " · " + c.Kind + " " + c.Path + " · state=" + c.State,
        };
        var b = c.Before;
        var a = c.After;
        if (b is not null) lines.Add("[before] digest=" + b.Digest + " key=" + b.Key + " ordinal=" + b.Ordinal + " · " + b.SourceRefsBrief);
        if (a is not null) lines.Add("[after]  digest=" + a.Digest + " key=" + a.Key + " ordinal=" + a.Ordinal + " · " + a.SourceRefsBrief);
        if (c.LineDiff is { } ld)
        {
            lines.Add("line_diff algorithm=" + ld.Algorithm + " exact=" + ld.Exact + " context=" + ld.Context + " stats=" + ld.StatsText);
            foreach (var h in ld.Hunks)
            {
                lines.Add("@@ -" + h.AStart + "," + h.ACount + " +" + h.BStart + "," + h.BCount + " @@");
                foreach (var lo in h.Lines) lines.Add("  " + lo.Op + " " + lo.Text);
            }
        }
        HunkText.Text = string.Join("\n", lines);
    }

    private void OnChangeSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = ChangesList.SelectedIndex;
        if (i >= 0 && i < _vm.Changes.Count) ShowChange(_vm.Changes[i]);
    }

    private void ShowReport(DiffReport rep)
    {
        _vm.ApplyReport(rep);
        ChangesList.Items.Clear();
        BeforeList.Items.Clear();
        AfterList.Items.Clear();
        var sm = rep.Summary;
        var al = rep.Align;
        var inp = rep.Inputs;
        var f = inp?.From;
        var t = inp?.To;
        SummaryText.Text = "changed=" + sm?.Changed + " added=" + sm?.Added + " removed=" + sm?.Removed +
            " identical=" + sm?.Identical + " total_changes=" + sm?.TotalChanges +
            " · line_stats +" + sm?.LineStatsAdded + "/-" + sm?.LineStatsRemoved + " =" + sm?.LineStatsEqual +
            " · units=" + sm?.UnitsFrom + "→" + sm?.UnitsTo + " · first_change=" + sm?.FirstChange;
        DigestText.Text = "报告 " + rep.Id + " · report_digest=" + rep.ReportDigest + " · created_at=" + rep.CreatedAt +
            "\nfrom " + f?.Kind + ":" + f?.Ref + " (form=" + f?.Form + " units=" + f?.Units + " digest=" + f?.Digest + ")" +
            "\nto   " + t?.Kind + ":" + t?.Ref + " (form=" + t?.Form + " units=" + t?.Units + " digest=" + t?.Digest + ")" +
            "\nalign strategy=" + al?.Strategy + " key=" + al?.Key + " · " + al?.Note;
        if (rep.HasChangeEntries)
        {
            var idx = 0;
            foreach (var c in rep.Changes)
            {
                var tag = StateTag(c.State);
                ChangesList.Items.Add(tag + " " + c.Kind + " " + c.Path + " · id=" + c.Id +
                    " · +" + c.StatsAdded + "/-" + c.StatsRemoved);
                var b = c.Before;
                var a = c.After;
                BeforeList.Items.Add("#" + idx + " " + tag + " " + c.Path + " · " + (b is null ? "（无 before：added）" : b.Text));
                AfterList.Items.Add("#" + idx + " " + tag + " " + c.Path + " · " + (a is null ? "（无 after：removed）" : a.Text));
                idx++;
            }
            if (rep.Changes.Count > 0) { ChangesList.SelectedIndex = 0; ShowChange(rep.Changes[0]); }
        }
        else
        {
            ChangesList.Items.Add("[IDENTICAL] 0 changes · from/to 内容 digest 相同 → identical=" + sm?.Identical);
            HunkText.Text = "[IDENTICAL] 两侧装配结果一致：没有 [CHANGED] / [ADDED] / [REMOVED]；identical 只在 0 changes 且内容 digest 相同 时为 true";
        }
    }

    private void OnBuild(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var fromSpec = (FromBox.Text ?? "").Trim();
        var toSpec = (ToBox.Text ?? "").Trim();
        if (fromSpec.Length == 0 || toSpec.Length == 0)
        {
            ErrorText.Text = "[NF-AD-001] 需要 from 与 to（如 run:runs/po_demo/r1 与 run:runs/po_demo/r2，或 output:out/from.md 与 output:out/to.md）";
            StatusText.Text = "未比较：缺 from/to";
            return;
        }
        var res = _svc.Diff.Build(fromSpec, toSpec);
        var rep = DiffViewParser.Report(res);
        if (rep is null) { ErrorText.Text = Err(res); StatusText.Text = "比较失败（见错误码与修复；形态不一致 NF-AD-016，输入不安全 NF-AD-002，摘要不符 NF-AD-003）"; return; }
        ClearDisplay();
        ShowReport(rep);
        ErrorText.Text = "";
        var sm = rep.Summary;
        StatusText.Text = "已比较：changed=" + sm?.Changed + " added=" + sm?.Added + " removed=" + sm?.Removed +
            " identical=" + sm?.Identical + "（只读：未写数据根、未改交付指针）";
    }

    private void OnListReports(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var res = _svc.Diff.List();
        var doc = DiffViewParser.ReportList(res);
        if (doc is null) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "diff 报告清单：共 " + doc.Count + " 份 · invalid " + doc.InvalidCount };
        foreach (var r in doc.Reports)
        {
            var sm = r.Summary;
            var f = r.From;
            var t = r.To;
            lines.Add("[DIFF] " + r.Id + " · valid=" + r.Valid + " issues=" + r.IssuesCount +
                " · " + f?.Kind + ":" + f?.Ref + " → " + t?.Kind + ":" + t?.Ref +
                " · changed=" + sm?.Changed + " added=" + sm?.Added + " removed=" + sm?.Removed +
                " identical=" + sm?.Identical + " · digest=" + r.ReportDigest + " · " + r.CreatedAt + " · " + r.Path);
        }
        foreach (var x in doc.Invalid)
        {
            lines.Add("[INVALID] " + x.Path + " · " + x.Code + " · " + x.Message);
        }
        VerifyText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已列出 diff 报告";
    }

    private string CurrentReportId() => _vm.CurrentReportId(ReportIdBox.Text);

    private void OnShowReport(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var id = CurrentReportId();
        if (id.Length == 0) { ErrorText.Text = "[NF-AD-001] 需要报告 id（ad_...）或先比较一次"; return; }
        var res = _svc.Diff.Show(id);
        var rep = DiffViewParser.Report(res);
        if (rep is null) { ErrorText.Text = Err(res); StatusText.Text = "显示失败：报告被改（NF-AD-005）或不存在（NF-AD-006）"; return; }
        ClearDisplay();
        ReportIdBox.Text = rep.Id;
        ShowReport(rep);
        ErrorText.Text = "";
        StatusText.Text = "已显示并复核 diff 报告 " + rep.Id;
    }

    private void OnVerifyReport(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var id = CurrentReportId();
        if (id.Length == 0) { ErrorText.Text = "[NF-AD-001] 需要报告 id（ad_...）或先比较一次"; return; }
        var res = _svc.Diff.Verify(id);
        var o = DiffViewParser.Verify(res);
        if (o is null) { ErrorText.Text = Err(res); return; }
        var lines = new List<string>
        {
            "verify " + o.ReportId + " · valid=" + o.Valid + " · current=" + o.Current + " · stale=" + o.Stale +
                " · report_digest=" + o.ReportDigest + " · recomputed=" + o.RecomputedDigest + " · verify_digest=" + o.VerifyDigest,
        };
        foreach (var c in o.InputsChecked)
        {
            lines.Add("[INPUT " + c.Side + "] resolved=" + c.Resolved + " match=" + c.Match +
                " recorded=" + c.Recorded + " current=" + c.Current + " error=" + c.Error);
        }
        foreach (var it in o.Issues)
        {
            lines.Add("[ISSUE] " + it.Path + " · " + it.Code + " · " + it.Message + " · fix=" + it.Fix);
        }
        VerifyText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已复核 diff 报告：valid=" + o.Valid + " stale=" + o.Stale;
    }

    private void OnSource(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var id = CurrentReportId();
        if (id.Length == 0) { ErrorText.Text = "[NF-AD-001] 需要报告 id（ad_...）或先比较一次"; return; }
        var cid = _vm.ResolveChangeId(ChangeIdBox.Text);
        if (cid.Length == 0) { ErrorText.Text = "[NF-AD-001] 需要 change id（chg_...）或先选中一条 change"; return; }
        var res = _svc.Diff.Source(id, cid);
        var o = DiffViewParser.Source(res);
        if (o is null) { ErrorText.Text = Err(res); return; }
        var sm = o.Summary;
        var lines = new List<string>
        {
            "source " + o.ChangeId + " · " + o.Kind + " " + o.Path + " (" + o.State + ")" +
                " · total=" + sm?.Total + " fresh=" + sm?.Fresh + " stale=" + sm?.Stale + " missing=" + sm?.Missing +
                " · source_digest=" + o.SourceDigest,
        };
        foreach (var s in o.Sources)
        {
            lines.Add("[" + s.State.ToUpperInvariant() + "] " + s.Side + " · " + s.Kind + ":" + s.Ref +
                " @ " + s.Path + " " + s.Locator + " · digest=" + s.Digest + " actual=" + s.Actual +
                (s.Excerpt.Length > 0 ? " · excerpt=" + s.Excerpt : ""));
        }
        foreach (var it in o.Issues)
        {
            lines.Add("[ISSUE] " + it.Path + " · " + it.Code + " · " + it.Message);
        }
        SourceText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已回源：" + sm?.Fresh + "/" + sm?.Total + " fresh";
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
        if (_svc.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        if (_vm.CurrentReport is null) { ErrorText.Text = "[NF-AD-001] 没有可保存的 diff 报告：先比较一次"; return; }
        if (!CheckDiffSaveGate()) return;
        var res = _svc.Diff.Save(DiffJson.ReportObject(_vm.CurrentReport), true, (SaveReasonBox.Text ?? "").Trim());
        var o = DiffViewParser.Save(res);
        if (o is null) { ErrorText.Text = Err(res); StatusText.Text = "保存失败：报告被改 NF-AD-005 / 同 id 异内容 NF-AD-009 / 写盘失败；未改交付指针"; return; }
        ErrorText.Text = "";
        StatusText.Text = "已保存 diff 报告：" + o.Path + "（report_id=" + o.ReportId + " already=" + o.Already + " report_digest=" + o.ReportDigest + "；保存未改交付指针）";
    }

    private void OnAccept(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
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
        var res = _svc.Diff.Accept(id, side, true, (AcceptReasonBox.Text ?? "").Trim());
        var rec = DiffViewParser.Accept(res);
        if (rec is null) { ErrorText.Text = Err(res); StatusText.Text = "接受被拒绝：stale NF-AD-013 / 被改 NF-AD-005 / 冲突 NF-AD-014（见错误码与修复）"; return; }
        AcceptanceText.Text = "已显式接受：side=" + rec.Side + " · acceptance=" + rec.Id + " · report=" + rec.ReportId + "@" + rec.ReportDigest +
            " · chosen=" + rec.Chosen?.Kind + ":" + rec.Chosen?.Ref +
            " · accepted_by=" + rec.AcceptedBy + " · at=" + rec.At + " · accept_digest=" + rec.AcceptDigest +
            " · 记录存于 delivery-acceptances/" + rec.Id + ".json，current.json 指针指向它（比较/保存从未改指针）";
        ErrorText.Text = "";
        StatusText.Text = "已接受 diff 结果：side=" + rec.Side + " acceptance=" + rec.Id;
    }

    private void OnListAcceptances(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = "diff 服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var res = _svc.Diff.ListAcceptances();
        var doc = DiffViewParser.AcceptanceList(res);
        if (doc is null) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "接受记录：共 " + doc.Count + " 条 · invalid " + doc.InvalidCount };
        if (doc.Current is { } cur && cur.Pointer is { } p)
        {
            lines.Add("[CURRENT] valid=" + cur.Valid + " · acceptance=" + p.AcceptanceId + " · side=" + p.Side +
                " · report=" + p.ReportId + " · chosen=" + p.Chosen?.Kind + ":" + p.Chosen?.Ref +
                " · at=" + p.At + " · accepted_by=" + p.AcceptedBy);
        }
        else
        {
            lines.Add("[CURRENT] 无（还没有显式 accept；比较/保存不会自动产生交付版指针；绝不自动选新）");
        }
        foreach (var a in doc.Acceptances)
        {
            lines.Add("[ACCEPT] " + a.Id + " · valid=" + a.Valid + " issues=" + a.IssuesCount + " · report=" + a.ReportId +
                " · side=" + a.Side + " · by=" + a.AcceptedBy + " · at=" + a.At + " · " + a.Path);
        }
        foreach (var x in doc.Invalid)
        {
            lines.Add("[INVALID] " + x.Path + " · " + x.Code + " · " + x.Message);
        }
        AcceptanceText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已列出接受记录与当前交付版指针";
    }
}
