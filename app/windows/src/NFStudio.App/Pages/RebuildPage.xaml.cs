using System;
using System.Collections.Generic;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.Rebuild;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-39 重建验证 Studio 页（静态面）：经 RebuildService 调同一核心 op
/// rebuild-verify / rebuild-report-show / rebuild-report-verify / rebuild-report-list / rebuild-report-save。
/// entries 行 [EQUAL]/[DIFFERENT]/[MISSING]/[EXTRA] 文字标记；点选一行展开 first_diff offset/line/old/new；
/// blocked 显示 blockers 错误码 + path + fix（NF-RB-*）；报告保存仅显式勾选确认 + 非空原因（NF-RB-021/022）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting
/// （本机 WinUI 构建 / UI smoke / 屏幕阅读器未跑，方案 §10 登记）。
/// A-02：读/展示路径经 Domain/Rebuild 的 typed view + RebuildViewParser + RebuildPageViewModel；页面不碰 JSON 节点。
/// </summary>
public sealed partial class RebuildPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly RebuildPageViewModel _vm = new();

    public RebuildPage()
    {
        InitializeComponent();
    }


    private static void AddLines(ListView list, IEnumerable<string> lines)
    {
        list.Items.Clear();
        foreach (var line in lines) list.Items.Add(line);
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.Rebuild?.Root ?? "(未就绪)") +
            " · rebuild-verify 只在系统临时目录隔离重建并清理；不写原交付；只有保存报告才写 root/rebuild-reports/";
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnOrderIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnVerify(sender, e); e.Handled = true; }
    }

    private void ClearDisplay()
    {
        _vm.Clear();
        ErrorText.Text = "";
        VerdictText.Text = "";
        DigestText.Text = "";
        DiffText.Text = "";
        BlockersText.Text = "";
        ReportVerifyText.Text = "";
        EntriesList.Items.Clear();
        ResetStateViews();
    }

    private void ShowReport(RebuildReportView report)
    {
        _vm.AcceptReport(report);
        VerdictText.Text = RebuildPageText.ReportVerdict(report);
        DigestText.Text = RebuildPageText.ReportDigest(report);
        var lines = new List<string>();
        foreach (var entry in _vm.EntryRows) lines.Add(RebuildPageText.EntryLine(entry));
        AddLines(EntriesList, lines);
        if (lines.Count == 0) ShowEntriesEmpty(); else HideEntriesEmpty();
        BlockersText.Text = RebuildPageText.Blockers(report.Blockers);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.Rebuild is null) { ShowRebuildServiceUnavailable(); return; }
        ClearDisplay();
        var oid = (OrderIdBox.Text ?? "").Trim();
        if (oid.Length == 0) { ErrorText.Text = "[NF-RB-001] 需要生产单 id（po_...）；修复：先在订单页建单并 release + run"; StatusText.Text = "未重建：缺订单 id"; return; }
        var res = _svc.Rebuild.Verify(oid);
        var report = RebuildViewParser.Report(res);
        if (report is null)
        {
            ShowRebuildFailure(Err(res));
            StatusText.Text = "重建验证调用失败（见错误码与修复）";
            return;
        }
        ShowReport(report);
        StatusText.Text = RebuildPageText.VerifyStatus(report.Verdict);
    }

    private void OnEntryClick(object sender, ItemClickEventArgs e)
    {
        if (_vm.Report is null) return;
        var idx = EntriesList.Items.IndexOf(e.ClickedItem);
        if (idx < 0 || idx >= _vm.EntryRows.Count)
        {
            DiffText.Text = "（该行不是可比条目；可能为空表提示）";
            return;
        }
        DiffText.Text = RebuildPageText.EntryDetail(_vm.EntryRows[idx]);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.Rebuild is null) { ShowRebuildServiceUnavailable(); return; }
        ClearDisplay();
        var res = _svc.Rebuild.List();
        var listing = RebuildViewParser.Listing(res);
        if (listing is null) { ShowRebuildFailure(Err(res)); return; }
        ReportVerifyText.Text = RebuildPageText.Listing(listing);
        StatusText.Text = "已列出已保存重建报告";
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.Rebuild is null) { ShowRebuildServiceUnavailable(); return; }
        var rid = (ReportIdBox.Text ?? "").Trim();
        if (rid.Length == 0) { ErrorText.Text = "[NF-RB-001] 需要报告 id（rb_...）；修复：先重建验证并保存，或从列表选择"; return; }
        var res = _svc.Rebuild.Show(rid);
        var report = RebuildViewParser.Report(res);
        if (report is null) { ShowRebuildFailure(Err(res)); StatusText.Text = "显示失败：报告被改/不自洽/不存在"; return; }
        ClearDisplay();
        ShowReport(report);
        StatusText.Text = "已显示报告（复算摘要/自洽通过）";
    }

    private void OnVerifyReport(object sender, RoutedEventArgs e)
    {
        if (_svc.Rebuild is null) { ShowRebuildServiceUnavailable(); return; }
        var rid = (ReportIdBox.Text ?? "").Trim();
        if (rid.Length == 0) { ErrorText.Text = "[NF-RB-001] 需要报告 id（rb_...）"; return; }
        var res = _svc.Rebuild.VerifyReport(rid);
        var v = RebuildViewParser.Verification(res);
        if (v is null) { ShowRebuildFailure(Err(res)); return; }
        ReportVerifyText.Text = RebuildPageText.Verification(v);
        if (v.IsOk) { ErrorText.Text = ""; StatusText.Text = "已复核：报告自洽且基线证据未变"; }
        else { ErrorText.Text = "[NF-RB-025] 报告被改/不自洽或基线证据已变（stale）；修复：重新 rebuild verify 生成新报告"; StatusText.Text = "复核失败：ok=false"; }
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (_svc.Rebuild is null) { ShowRebuildServiceUnavailable(); return; }
        if (_vm.Report is null) { ErrorText.Text = "[NF-RB-001] 没有可保存的报告：先一键重建验证"; return; }
        var confirm = SaveConfirmCheck.IsChecked == true;
        var reason = (SaveReasonBox.Text ?? "").Trim();
        if (!confirm) { ErrorText.Text = "[NF-RB-021] 保存重建报告被拒绝：缺少显式确认（勾选确认框）；修复：看报告后勾选确认并填原因再保存"; StatusText.Text = "未保存：缺确认"; return; }
        if (reason.Length == 0) { ErrorText.Text = "[NF-RB-022] 保存重建报告被拒绝：原因不能为空；修复：填写非空保存原因"; StatusText.Text = "未保存：空原因"; return; }
        var res = _svc.Rebuild.Save(_vm.Report.Payload, confirm, reason);
        var saved = RebuildViewParser.Saved(res);
        if (saved is null) { ShowRebuildFailure(Err(res)); StatusText.Text = "保存失败：旧报告不覆盖 / 报告不自洽 / 写盘失败"; return; }
        ErrorText.Text = "";
        StatusText.Text = RebuildPageText.SavedStatus(saved);
    }
}
