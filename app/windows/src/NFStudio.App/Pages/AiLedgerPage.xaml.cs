using System;
using System.Collections.Generic;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.AiLedger;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-52 AI 运行史料 Studio 页（静态面）：经 AiLedgerService 调同一核心 op：
/// ai-ledger-append / ai-ledger-history / ai-ledger-trace / ai-ledger-verify / ai-ledger-export。
/// 页面展示：史料列表（按对象/路径/摘要/任务/候选/动作筛选）、追源详情（subject 活文件 / task / context manifest+proof /
/// provider 能力卡 / candidate / action / acceptance accepted_by）、账本复核（被改 ok=false + issues）、导出 JSON/CSV（file_sha256/export_digest/manifest）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记。）
/// A-02：JSON 读面全部经 Domain/AiLedger 的 typed view model/parser/text；页面不碰 JSON 节点，只保留静态文案与 CoreResponse 错误信封。
/// </summary>
public sealed partial class AiLedgerPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly List<AiLedgerRecordView> _records = new();

    public AiLedgerPage()
    {
        InitializeComponent();
    }


    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.AiLedger?.Root ?? "(未就绪)") +
            " · ai-ledger-history/trace/verify 只读不写；ai-ledger-append / ai-ledger-export 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）；账本被改 fail-closed；导出不改原对象";
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnObjectKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnHistory(sender, e); e.Handled = true; }
    }

    private void OnRecordKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnTrace(sender, e); e.Handled = true; }
    }

    private void ShowError(CoreResponse r)
    {
        var msg = Err(r);
        ErrorText.Text = msg;
        FailureReasonText.Text = "失败原因与修复：" + msg;
        AutomationProperties.SetName(FailureReasonText, "失败原因与修复：" + msg);
    }

    private void ClearErrors()
    {
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnClear(object sender, RoutedEventArgs e)
    {
        ErrorText.Text = "";
        FailureReasonText.Text = "";
        AppendResultText.Text = "";
        HistoryText.Text = "";
        TraceText.Text = "";
        VerifyText.Text = "";
        ExportText.Text = "";
        HistoryList.Items.Clear();
        _records.Clear();
        AutomationProperties.SetName(FailureReasonText, "失败原因与修复：已清空；未删除账本，未修改数据根或原对象");
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, "帮助已切换；AI 运行史料 append-only 账本；同对象多记录按时间；追源一跳回查上下文与接受人；缺失状态不伪造");
    }

    // ---------------------------------------------------------------- append

    private void OnAppend(object sender, RoutedEventArgs e)
    {
        if (_svc.AiLedger is not { } ledger) { ErrorText.Text = "核心服务未就绪"; return; }
        var call = new AiLedgerPageViewModel(ledger).Append(SourceKindBox.Text ?? "", SourceIdBox.Text ?? "", AppendConfirmCheck.IsChecked == true, AppendReasonBox.Text ?? "");
        if (!call.Response.Ok) { AppendResultText.Text = "追加史料失败（fail-closed 零写）：" + Err(call.Response); ShowError(call.Response); return; }
        AppendResultText.Text = AiLedgerText.Append(call.Value);
        ClearErrors();
        AutomationProperties.SetName(AppendResultText, AppendResultText.Text);
    }

    // ---------------------------------------------------------------- history

    private void OnHistory(object sender, RoutedEventArgs e)
    {
        if (_svc.AiLedger is not { } ledger) { ErrorText.Text = "核心服务未就绪"; return; }
        var call = new AiLedgerPageViewModel(ledger).History(ObjectBox.Text ?? "", KindBox.Text ?? "", IdBox.Text ?? "", PathBox.Text ?? "",
            PathPrefixBox.Text ?? "", DigestBox.Text ?? "", TaskIdBox.Text ?? "", CandidateIdBox.Text ?? "", ActionIdBox.Text ?? "");
        if (!call.Response.Ok) { HistoryText.Text = "查询史料失败：" + Err(call.Response); ShowError(call.Response); return; }
        var c = call.Value;
        HistoryText.Text = AiLedgerText.History(c);
        HistoryList.Items.Clear();
        _records.Clear();
        foreach (var o in c.Records)
        {
            _records.Add(o);
            HistoryList.Items.Add(AiLedgerText.HistoryRow(o));
        }
        ClearErrors();
        AutomationProperties.SetName(HistoryText, HistoryText.Text);
    }

    private void OnHistorySelected(object sender, SelectionChangedEventArgs e)
    {
        var i = HistoryList.SelectedIndex;
        if (i >= 0 && i < _records.Count)
        {
            RecordIdBox.Text = _records[i].Id;
            TraceText.Text = AiLedgerText.RecordLine(_records[i]);
        }
    }

    // ---------------------------------------------------------------- trace

    private void OnTrace(object sender, RoutedEventArgs e)
    {
        if (_svc.AiLedger is not { } ledger) { ErrorText.Text = "核心服务未就绪"; return; }
        var call = new AiLedgerPageViewModel(ledger).Trace(RecordIdBox.Text ?? "", ObjectBox.Text ?? "", KindBox.Text ?? "", IdBox.Text ?? "",
            PathBox.Text ?? "", PathPrefixBox.Text ?? "", DigestBox.Text ?? "", TaskIdBox.Text ?? "", CandidateIdBox.Text ?? "", ActionIdBox.Text ?? "");
        if (!call.Response.Ok) { TraceText.Text = "追源失败：" + Err(call.Response); ShowError(call.Response); return; }
        TraceText.Text = AiLedgerText.Trace(call.Value);
        ClearErrors();
        AutomationProperties.SetName(TraceText, TraceText.Text);
    }

    // ---------------------------------------------------------------- verify

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.AiLedger is not { } ledger) { ErrorText.Text = "核心服务未就绪"; return; }
        var call = new AiLedgerPageViewModel(ledger).Verify();
        if (!call.Response.Ok) { VerifyText.Text = "账本复核失败：" + Err(call.Response); ShowError(call.Response); return; }
        VerifyText.Text = AiLedgerText.Verify(call.Value);
        ClearErrors();
        AutomationProperties.SetName(VerifyText, VerifyText.Text);
    }

    // ---------------------------------------------------------------- export

    private void OnExport(object sender, RoutedEventArgs e)
    {
        if (_svc.AiLedger is not { } ledger) { ErrorText.Text = "核心服务未就绪"; return; }
        var call = new AiLedgerPageViewModel(ledger).Export(FormatBox.Text ?? "", OutPathBox.Text ?? "", ExportConfirmCheck.IsChecked == true, ExportReasonBox.Text ?? "",
            ObjectBox.Text ?? "", KindBox.Text ?? "", IdBox.Text ?? "", PathBox.Text ?? "", PathPrefixBox.Text ?? "", DigestBox.Text ?? "",
            TaskIdBox.Text ?? "", CandidateIdBox.Text ?? "", ActionIdBox.Text ?? "");
        if (!call.Response.Ok) { ExportText.Text = "导出史料失败（零写）：" + Err(call.Response); ShowError(call.Response); return; }
        ExportText.Text = AiLedgerText.Export(call.Value);
        ClearErrors();
        AutomationProperties.SetName(ExportText, ExportText.Text);
    }
}
