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
        RootText.Text = UxText.Format("UxCode_AiLedger_RootTextFormat",
            _svc.AiLedger?.Root ?? UxText.Get("UxCode_AiLedger_RootNotReady"));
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
        var prefix = UxText.Get("UxCode_AiLedger_FailureReasonPrefix");
        ErrorText.Text = msg;
        FailureReasonText.Text = prefix + msg;
        AutomationProperties.SetName(FailureReasonText, prefix + msg);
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
        AutomationProperties.SetName(FailureReasonText, UxText.Get("UxCode_AiLedger_ClearedFailureNote"));
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, UxText.Get("UxCode_AiLedger_HelpToggledNote"));
    }

    // ---------------------------------------------------------------- append

    private void OnAppend(object sender, RoutedEventArgs e)
    {
        if (_svc.AiLedger is not { } ledger) { ErrorText.Text = UxText.Get("UxCode_AiLedger_ServiceNotReady"); return; }
        var call = new AiLedgerPageViewModel(ledger).Append(SourceKindBox.Text ?? "", SourceIdBox.Text ?? "", AppendConfirmCheck.IsChecked == true, AppendReasonBox.Text ?? "");
        if (!call.Response.Ok) { AppendResultText.Text = UxText.Get("UxCode_AiLedger_AppendFailedPrefix") + Err(call.Response); ShowError(call.Response); return; }
        AppendResultText.Text = AiLedgerText.Append(call.Value);
        ClearErrors();
        AutomationProperties.SetName(AppendResultText, AppendResultText.Text);
    }

    // ---------------------------------------------------------------- history

    private void OnHistory(object sender, RoutedEventArgs e)
    {
        if (_svc.AiLedger is not { } ledger) { ErrorText.Text = UxText.Get("UxCode_AiLedger_ServiceNotReady"); return; }
        var call = new AiLedgerPageViewModel(ledger).History(ObjectBox.Text ?? "", KindBox.Text ?? "", IdBox.Text ?? "", PathBox.Text ?? "",
            PathPrefixBox.Text ?? "", DigestBox.Text ?? "", TaskIdBox.Text ?? "", CandidateIdBox.Text ?? "", ActionIdBox.Text ?? "");
        if (!call.Response.Ok) { HistoryText.Text = UxText.Get("UxCode_AiLedger_HistoryFailedPrefix") + Err(call.Response); ShowError(call.Response); return; }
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
        if (_svc.AiLedger is not { } ledger) { ErrorText.Text = UxText.Get("UxCode_AiLedger_ServiceNotReady"); return; }
        var call = new AiLedgerPageViewModel(ledger).Trace(RecordIdBox.Text ?? "", ObjectBox.Text ?? "", KindBox.Text ?? "", IdBox.Text ?? "",
            PathBox.Text ?? "", PathPrefixBox.Text ?? "", DigestBox.Text ?? "", TaskIdBox.Text ?? "", CandidateIdBox.Text ?? "", ActionIdBox.Text ?? "");
        if (!call.Response.Ok) { TraceText.Text = UxText.Get("UxCode_AiLedger_TraceFailedPrefix") + Err(call.Response); ShowError(call.Response); return; }
        TraceText.Text = AiLedgerText.Trace(call.Value);
        ClearErrors();
        AutomationProperties.SetName(TraceText, TraceText.Text);
    }

    // ---------------------------------------------------------------- verify

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.AiLedger is not { } ledger) { ErrorText.Text = UxText.Get("UxCode_AiLedger_ServiceNotReady"); return; }
        var call = new AiLedgerPageViewModel(ledger).Verify();
        if (!call.Response.Ok) { VerifyText.Text = UxText.Get("UxCode_AiLedger_VerifyFailedPrefix") + Err(call.Response); ShowError(call.Response); return; }
        VerifyText.Text = AiLedgerText.Verify(call.Value);
        ClearErrors();
        AutomationProperties.SetName(VerifyText, VerifyText.Text);
    }

    // ---------------------------------------------------------------- export

    private void OnExport(object sender, RoutedEventArgs e)
    {
        if (_svc.AiLedger is not { } ledger) { ErrorText.Text = UxText.Get("UxCode_AiLedger_ServiceNotReady"); return; }
        var call = new AiLedgerPageViewModel(ledger).Export(FormatBox.Text ?? "", OutPathBox.Text ?? "", ExportConfirmCheck.IsChecked == true, ExportReasonBox.Text ?? "",
            ObjectBox.Text ?? "", KindBox.Text ?? "", IdBox.Text ?? "", PathBox.Text ?? "", PathPrefixBox.Text ?? "", DigestBox.Text ?? "",
            TaskIdBox.Text ?? "", CandidateIdBox.Text ?? "", ActionIdBox.Text ?? "");
        if (!call.Response.Ok) { ExportText.Text = UxText.Get("UxCode_AiLedger_ExportFailedPrefix") + Err(call.Response); ShowError(call.Response); return; }
        ExportText.Text = AiLedgerText.Export(call.Value);
        ClearErrors();
        AutomationProperties.SetName(ExportText, ExportText.Text);
    }
}
