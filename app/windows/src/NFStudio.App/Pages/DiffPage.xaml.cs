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
public sealed partial class DiffPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly DiffPageViewModel _vm = new();

    public DiffPage()
    {
        InitializeComponent();
        FromBox.RegisterPropertyChangedCallback(TextBox.TextProperty, (_, _) => InvalidateDiff());
        ToBox.RegisterPropertyChangedCallback(TextBox.TextProperty, (_, _) => InvalidateDiff());
    }

    private void InvalidateDiff()
    {
        if (_vm.CurrentReport == null) return;
        _vm.Reset();
        ReportIdBox.Text = "";
        StatusText.Text = UxText.Get("UxCode_Polish_Stale");
        SummaryText.Text = StatusText.Text + "\n" + SummaryText.Text;
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_Diff_RootTextFormat", _svc.Diff?.Root ?? UxText.Get("UxCode_Diff_NotReadyParen"));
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
        ResetChangesState();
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
        ResetChangesState();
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
        DigestText.Text = UxText.Get("UxCode_Diff_ReportPrefix") + rep.Id + " · report_digest=" + rep.ReportDigest + " · created_at=" + rep.CreatedAt +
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
                BeforeList.Items.Add("#" + idx + " " + tag + " " + c.Path + " · " + (b is null ? UxText.Get("UxCode_Diff_NoBeforeAdded") : b.Text));
                AfterList.Items.Add("#" + idx + " " + tag + " " + c.Path + " · " + (a is null ? UxText.Get("UxCode_Diff_NoAfterRemoved") : a.Text));
                idx++;
            }
            if (rep.Changes.Count > 0) { ChangesList.SelectedIndex = 0; ShowChange(rep.Changes[0]); }
        }
        else
        {
            ShowChangesEmpty(UxText.Get("UxCode_Diff_IdenticalNoChangesPrefix") + (sm?.Identical ?? ""));
            HunkText.Text = UxText.Get("UxCode_Diff_IdenticalExplanation");
        }
    }

    private void OnBuild(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = UxText.Get("UxCode_Diff_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Diff_TryAgainLater")); return; }
        var fromSpec = (FromBox.Text ?? "").Trim();
        var toSpec = (ToBox.Text ?? "").Trim();
        if (fromSpec.Length == 0 || toSpec.Length == 0)
        {
            ErrorText.Text = UxText.Get("UxCode_Diff_NeedsFromToError");
            StatusText.Text = UxText.Get("UxCode_Diff_NotComparedMissingFromTo");
            return;
        }
        var res = _svc.Diff.Build(fromSpec, toSpec);
        var rep = DiffViewParser.Report(res);
        if (rep is null) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Diff_CompareFailedHint"); return; }
        ClearDisplay();
        ShowReport(rep);
        ErrorText.Text = "";
        var sm = rep.Summary;
        StatusText.Text = UxText.Format("UxCode_Diff_ComparedFormat", sm?.Changed, sm?.Added, sm?.Removed, sm?.Identical);
    }

    private void OnListReports(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = UxText.Get("UxCode_Diff_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Diff_TryAgainLater")); return; }
        var res = _svc.Diff.List();
        var doc = DiffViewParser.ReportList(res);
        if (doc is null) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { UxText.Format("UxCode_Diff_ReportListHeaderFormat", doc.Count, doc.InvalidCount) };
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
        StatusText.Text = UxText.Get("UxCode_Diff_ReportListedStatus");
    }

    private string CurrentReportId() => _vm.CurrentReportId(ReportIdBox.Text);

    private void OnShowReport(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = UxText.Get("UxCode_Diff_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Diff_TryAgainLater")); return; }
        var id = CurrentReportId();
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Diff_ReportIdRequired"); return; }
        var res = _svc.Diff.Show(id);
        var rep = DiffViewParser.Report(res);
        if (rep is null) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Diff_ShowFailedMessage"); return; }
        ClearDisplay();
        ReportIdBox.Text = rep.Id;
        ShowReport(rep);
        ErrorText.Text = "";
        StatusText.Text = UxText.Get("UxCode_Diff_ShownPrefix") + rep.Id;
    }

    private void OnVerifyReport(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = UxText.Get("UxCode_Diff_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Diff_TryAgainLater")); return; }
        var id = CurrentReportId();
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Diff_ReportIdRequired"); return; }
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
        StatusText.Text = UxText.Get("UxCode_Diff_VerifiedPrefix") + o.Valid + " stale=" + o.Stale;
    }

    private void OnSource(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = UxText.Get("UxCode_Diff_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Diff_TryAgainLater")); return; }
        var id = CurrentReportId();
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Diff_ReportIdRequired"); return; }
        var cid = _vm.ResolveChangeId(ChangeIdBox.Text);
        if (cid.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Diff_ChangeIdRequired"); return; }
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
        StatusText.Text = UxText.Get("UxCode_Diff_SourceTracedPrefix") + sm?.Fresh + "/" + sm?.Total + " fresh";
    }

    private bool CheckDiffSaveGate()
    {
        if (SaveConfirmCheck.IsChecked != true)
        {
            ErrorText.Text = UxText.Get("UxCode_Diff_SaveNeedsConfirm");
            StatusText.Text = UxText.Get("UxCode_Diff_NotSavedNeedsConfirm");
            return false;
        }
        if (((SaveReasonBox.Text ?? "").Trim()).Length == 0)
        {
            ErrorText.Text = UxText.Get("UxCode_Diff_SaveNeedsReason");
            StatusText.Text = UxText.Get("UxCode_Diff_NotSavedEmptyReason");
            return false;
        }
        return true;
    }

    private void OnSaveReport(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = UxText.Get("UxCode_Diff_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Diff_TryAgainLater")); return; }
        if (_vm.CurrentReport is null) { ErrorText.Text = UxText.Get("UxCode_Diff_SaveNoReport"); return; }
        if (!CheckDiffSaveGate()) return;
        var res = _svc.Diff.Save(DiffJson.ReportObject(_vm.CurrentReport), true, (SaveReasonBox.Text ?? "").Trim());
        var o = DiffViewParser.Save(res);
        if (o is null) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Diff_SaveFailedMessage"); return; }
        ErrorText.Text = "";
        ReportIdBox.Text = o.ReportId;
        StatusText.Text = UxText.Format("UxCode_Diff_SavedReportFormat", o.Path, o.ReportId, o.Already, o.ReportDigest);
    }

    private void OnAccept(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = UxText.Get("UxCode_Diff_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Diff_TryAgainLater")); return; }
        var id = CurrentReportId();
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Diff_NeedsSavedReportId"); return; }
        var side = (AcceptSideBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "";
        if (side != "from" && side != "to")
        {
            ErrorText.Text = UxText.Get("UxCode_Diff_AcceptNeedsSide");
            StatusText.Text = UxText.Get("UxCode_Diff_NotAcceptedNoSide");
            return;
        }
        if (AcceptConfirmCheck.IsChecked != true)
        {
            ErrorText.Text = UxText.Get("UxCode_Diff_AcceptNeedsConfirm");
            StatusText.Text = UxText.Get("UxCode_Diff_NotAcceptedNeedsConfirm");
            return;
        }
        var res = _svc.Diff.Accept(id, side, true, (AcceptReasonBox.Text ?? "").Trim());
        var rec = DiffViewParser.Accept(res);
        if (rec is null) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Diff_AcceptRejectedMessage"); return; }
        AcceptanceText.Text = UxText.Format("UxCode_Diff_ExplicitlyAcceptedFormat", rec.Side, rec.Id, rec.ReportId, rec.ReportDigest,
            rec.Chosen?.Kind, rec.Chosen?.Ref, rec.AcceptedBy, rec.At, rec.AcceptDigest, rec.Id);
        ErrorText.Text = "";
        StatusText.Text = UxText.Format("UxCode_Diff_AcceptedStatusFormat", rec.Side, rec.Id);
    }

    private void OnListAcceptances(object sender, RoutedEventArgs e)
    {
        if (_svc.Diff is null) { ErrorText.Text = UxText.Get("UxCode_Diff_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Diff_TryAgainLater")); return; }
        var res = _svc.Diff.ListAcceptances();
        var doc = DiffViewParser.AcceptanceList(res);
        if (doc is null) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { UxText.Format("UxCode_Diff_AcceptanceListHeaderFormat", doc.Count, doc.InvalidCount) };
        if (doc.Current is { } cur && cur.Pointer is { } p)
        {
            lines.Add("[CURRENT] valid=" + cur.Valid + " · acceptance=" + p.AcceptanceId + " · side=" + p.Side +
                " · report=" + p.ReportId + " · chosen=" + p.Chosen?.Kind + ":" + p.Chosen?.Ref +
                " · at=" + p.At + " · accepted_by=" + p.AcceptedBy);
        }
        else
        {
            lines.Add(UxText.Get("UxCode_Diff_CurrentNone"));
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
        StatusText.Text = UxText.Get("UxCode_Diff_AcceptancesListedStatus");
    }
}

// UX 术语清理保留的错误码对照锚点：NF-AD-005 NF-AD-007 NF-AD-008 NF-AD-011 NF-AD-012 NF-AD-013
