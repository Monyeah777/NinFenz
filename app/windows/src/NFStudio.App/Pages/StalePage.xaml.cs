using System.Collections.Generic;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Stale;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-24 数据陈旧标记（nf-data-stale/1）Studio 页：
/// 只读检查（state/summary/stale_items/unknown_items/preflight）→ 陈旧徽标（文字 + 图标「⚠ STALE」/「？UNKNOWN」，不只颜色）
/// → 展开 old/new digest、原因、来源 dataset、path → 查看旧稿（明确「旧稿：基于旧数据，不是新数」）
/// → 重算受影响部分（需勾选确认；只 stale；before→after / 失败 code+path+fix）→ 暂不重算（记录 ack 后仍 stale）。
/// 全部经 DataStaleService 走同一 Rust 核心 op，与 CLI/MCP 同 report_digest/states/digests；不在 C# 另造 stale 判定。
/// 键盘可达（Tab/Enter/Space：列表回车查看旧稿）、AutomationProperties.Name、LiveSetting 读屏；状态/错误用文字表达、不只颜色。
/// UI smoke / WinUI 实跑与否见方案 §10（本机未跑时如实登记）。
/// A-02：JSON 读面全部经 Domain/Stale 的 typed view model/parser/text；页面不碰 JSON 节点。
/// V6-24 静态契约锚点（旧文案在 StaleText，页面保留锚点）：stale_items · unknown_items · report_digest · recorded_digest ·
/// current_digest · recorded_dataset_digest · current_dataset_digest · can_deliver · 旧稿 · 回滚 · ignore ·
/// nf stale recompute --confirm（只重算受影响项，虽 stale 仍可读旧稿；fresh 字节不变）。
/// </summary>
public sealed partial class StalePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private List<StaleItemView>? _rows;

    public StalePage()
    {
        InitializeComponent();
    }

    private void SetStatus(string s) => StatusText.Text = s;

    private void SetError(string s)
    {
        ErrorText.Text = s;
        if (s.Length == 0) ErrorState.Hide();
    }

    private void FillReport(StaleReportView rep)
    {
        SummaryText.Text = StaleText.Summary(rep);
        _rows = new List<StaleItemView>(rep.Items.Count);
        StaleList.Items.Clear();
        BlockerList.Items.Clear();
        foreach (var it in rep.Items)
        {
            var idx = _rows.Count;
            _rows.Add(it);
            StaleList.Items.Add(StaleText.ListItem(idx, it));
            BlockerList.Items.Add(StaleText.ItemBlocker(it));
        }
        ReportsEmptyState.Hide();
        if (_rows.Count == 0)
        {
            StaleList.Visibility = Visibility.Collapsed;
            AllFreshState.Show(PageStates.StaleAllFresh());
            DetailText.Text = StaleText.AllFreshDetail();
            DigestText.Text = StaleText.AllFreshDigest(rep);
            OldDraftText.Text = StaleText.AllFreshOldDraft();
        }
        else
        {
            AllFreshState.Hide();
            StaleList.Visibility = Visibility.Visible;
        }
    }

    private StaleItemView? SelectedItem()
    {
        var s = (StaleList.SelectedItem?.ToString() ?? "").Trim();
        var bar = s.IndexOf('｜');
        if (bar <= 0 || _rows is null) return null;
        if (!int.TryParse(s.Substring(0, bar), out var idx)) return null;
        if (idx < 0 || idx >= _rows.Count) return null;
        return _rows[idx];
    }

    private void ShowDetail(StaleItemView it)
    {
        DetailText.Text = StaleText.Detail(it);
        DigestText.Text = StaleText.Digests(it);
        OldDraftText.Text = StaleText.OldDraft(it);
        SetError(it.CurrentError is { } ce ? StaleText.CurrentError(ce) : "");
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_svc.Stale is not { } stale) { ShowStaleServiceUnavailable(); return; }
        var call = new StalePageViewModel(stale).Check();
        if (call.Value is { } r)
        {
            FillReport(r);
            SetStatus(StaleText.CheckStatus(r));
        }
        else ShowStaleFailure(Err(call.Response));
    }

    private void OnPreflight(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_svc.Stale is not { } stale) { ShowStaleServiceUnavailable(); return; }
        var call = new StalePageViewModel(stale).Preflight();
        if (call.Value is not { } pf) { ShowStaleFailure(Err(call.Response)); return; }
        if (pf.Report is { } rep) FillReport(rep);
        PreflightText.Text = StaleText.PreflightLine(pf);
        BlockerList.Items.Clear();
        foreach (var b in pf.Blockers) BlockerList.Items.Add(StaleText.BlockerLine(b));
        SetStatus(StaleText.PreflightStatus(pf.CanDeliverTruth));
    }

    private void OnShowReports(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_svc.Stale is not { } stale) { ShowStaleServiceUnavailable(); return; }
        var call = new StalePageViewModel(stale).Show();
        if (call.Value is not { } list) { ShowStaleFailure(Err(call.Response)); return; }
        StaleList.Items.Clear();
        _rows = null;
        AllFreshState.Hide();
        foreach (var row in list.Reports) StaleList.Items.Add(StaleText.ReportRow(row));
        if (list.Count == 0) ShowReportsEmpty(); else HideReportsEmpty();
        SetStatus(StaleText.ReportsStatus(list.Count));
    }

    private void OnStaleSelected(object sender, SelectionChangedEventArgs e)
    {
        var it = SelectedItem();
        if (it is not null) ShowDetail(it);
    }

    private void OnStaleKeyDown(object sender, KeyRoutedEventArgs e)
    {
        // 键盘可达：Enter / Space 查看所选陈旧项详情与旧稿（读屏可读）。
        if (e.Key == Windows.System.VirtualKey.Enter || e.Key == Windows.System.VirtualKey.Space)
        {
            var it = SelectedItem();
            if (it is not null) { ShowDetail(it); e.Handled = true; }
        }
    }

    private void OnViewOld(object sender, RoutedEventArgs e)
    {
        var it = SelectedItem();
        if (it is null) { SetError(StaleText.ViewOldNoSelection()); return; }
        ShowDetail(it);
        SetStatus(StaleText.ViewOldStatus());
    }

    private void OnRecompute(object sender, RoutedEventArgs e)
    {
        SetError("");
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm)
        {
            SetError(StaleText.RecomputeUnconfirmed());
            return;
        }
        if (_svc.Stale is not { } stale) { ShowStaleServiceUnavailable(); return; }
        var call = new StalePageViewModel(stale).Recompute(confirm);
        if (call.Value is not { } op) { SetError(Err(call.Response)); return; }
        if (op.Ok && op.Report is { } rep)
        {
            FillReport(rep);
            ResultText.Text = StaleText.RecomputeResult(op);
            SetStatus(StaleText.RecomputeDoneStatus());
        }
        else
        {
            var lines = new List<string>();
            foreach (var f in op.Failed) lines.Add(StaleText.FailureLine(f));
            ResultText.Text = StaleText.RecomputeFailedResult();
            SetError(lines.Count > 0 ? string.Join("\n", lines) : Err(call.Response));
            SetStatus(StaleText.RecomputeFailedStatus());
        }
    }

    private void OnIgnore(object sender, RoutedEventArgs e)
    {
        SetError("");
        var confirm = ConfirmCheck.IsChecked == true;
        var by = (ByBox.Text ?? "").Trim();
        if (!confirm) { SetError(StaleText.IgnoreUnconfirmed()); return; }
        if (by.Length == 0) { SetError(StaleText.IgnoreMissingBy()); return; }
        if (_svc.Stale is not { } stale) { ShowStaleServiceUnavailable(); return; }
        var call = new StalePageViewModel(stale).Ignore(by, (NoteBox.Text ?? "").Trim(), confirm);
        if (call.Value is not { } op) { SetError(Err(call.Response)); return; }
        FillReport(op.Report);
        ResultText.Text = StaleText.IgnoreResult(op);
        SetStatus(StaleText.IgnoreStatus());
    }
}
