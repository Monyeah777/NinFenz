using System;
using System.Collections.Generic;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.LocalModel;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-51 本地模型接入 Studio 页（静态面）：经 LocalModelService 调同一核心 op：
/// local-provider-list/show/save、local-model-check/run/show/list/verify。
/// 页面展示：配置（mode command/ollama_http、model、timeout_ms、env_allowlist、network_policy、config_digest、关联能力卡）、
/// 检查结果（available/version/latency_ms 或失败 NF-LMP-020..025 带 reason/fix）、
/// 运行结果（run_id/status=accepted/task_digest/context_digest/output_digest/usage/network）、失败原因（NF-LMP-* + fix + path）、
/// 运行记录查看/复核（run_digest/output_digest 被改 → ok=false + issues）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// typed 读面：Domain/LocalModel 的 parser / view model 一次读定字段，页面只读 typed 视图。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记。）
/// </summary>
public sealed partial class LocalModelPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly LocalModelPageViewModel _vm = new();

    public LocalModelPage()
    {
        InitializeComponent();
    }


    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_LocalModel_RootTextFormat",
            _svc.LocalModels?.Root ?? UxText.Get("UxCode_LocalModel_RootNotReady"));
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnProviderIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnCheck(sender, e); e.Handled = true; }
    }

    private void OnRunIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnRunShow(sender, e); e.Handled = true; }
    }

    private void ClearOutputs()
    {
        ErrorText.Text = "";
        FailureReasonText.Text = "";
        ConfigResultText.Text = "";
        CheckResultText.Text = "";
        RunResultText.Text = "";
        VerifyText.Text = "";
        ProviderListText.Text = "";
        RunListText.Text = "";
        ProviderList.Items.Clear();
        RunList.Items.Clear();
        _vm.Clear();
    }

    private void OnClear(object sender, RoutedEventArgs e)
    {
        ClearOutputs();
        AutomationProperties.SetName(FailureReasonText, UxText.Get("UxCode_LocalModel_ClearedAutomationName"));
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, UxText.Get("UxCode_LocalModel_HelpToggledAutomationName"));
    }

    private void ShowError(CoreResponse r)
    {
        var msg = Err(r);
        ErrorText.Text = msg;
        var reasonText = UxText.Format("UxCode_LocalModel_FailureReasonFormat", msg);
        FailureReasonText.Text = reasonText;
        AutomationProperties.SetName(FailureReasonText, reasonText);
    }

    // ---------------------------------------------------------------- config / provider list

    private void OnConfig(object sender, RoutedEventArgs e)
    {
        if (_svc.LocalModels is null) { ErrorText.Text = UxText.Get("UxCode_LocalModel_CoreServiceNotReady"); return; }
        var confirm = ConfirmCheck.IsChecked == true;
        var reason = ConfirmReasonBox.Text ?? "";
        var r = _svc.LocalModels.SaveConfig(RawConfigBox.Text ?? "", confirm, reason);
        if (!r.Ok) { ShowError(r); return; }
        var view = LocalModelViewParser.Provider(r);
        _vm.AcceptProvider(view);
        ConfigResultText.Text = view is null ? "" : UxText.Format("UxCode_LocalModel_SavedProviderSummaryFormat",
            view.Id, view.Mode, view.Model, view.TimeoutMs, view.EnvAllowlist, view.NetworkPolicy, view.ProviderCardId, view.ConfigDigest);
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.LocalModels is null) { ErrorText.Text = UxText.Get("UxCode_LocalModel_CoreServiceNotReady"); return; }
        var r = _svc.LocalModels.List();
        if (!r.Ok) { ShowError(r); return; }
        var listing = LocalModelViewParser.Listing(r);
        ProviderListText.Text = UxText.Format("UxCode_LocalModel_ProviderListSummaryFormat",
            listing?.Count, listing?.InvalidCount?.ToString() ?? "", listing?.ListDigest);
        ProviderList.Items.Clear();
        _vm.AcceptProviderList(listing);
        if (listing is not null)
        {
            foreach (var x in listing.Providers)
                ProviderList.Items.Add(x.Id + " · " + x.Mode + " · " + x.Model + " · " + x.ConfigDigest);
            foreach (var b in listing.Invalid)
                ProviderList.Items.Add("[INVALID] " + b.ProviderId + " · " + b.Code + ": " + b.Message + " · fix: " + b.Fix);
        }
        ErrorText.Text = "";
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.LocalModels is null) { ErrorText.Text = UxText.Get("UxCode_LocalModel_CoreServiceNotReady"); return; }
        var r = _svc.LocalModels.Show(ProviderIdBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var view = LocalModelViewParser.Provider(r) ?? new LocalModelProviderView();
        _vm.AcceptProvider(view);
        ConfigResultText.Text = UxText.Format("UxCode_LocalModel_ProviderSummaryFormat",
            view.Id, view.Name, view.Mode, view.Model, view.TimeoutMs, view.EnvAllowlist, view.NetworkPolicy, view.ProviderCardId, view.ConfigDigest);
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnProviderSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = ProviderList.SelectedIndex;
        if (i >= 0 && i < _vm.ProviderIds.Count) ProviderIdBox.Text = _vm.ProviderIdAt(i);
    }

    // ---------------------------------------------------------------- check

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        if (_svc.LocalModels is null) { ErrorText.Text = UxText.Get("UxCode_LocalModel_CoreServiceNotReady"); return; }
        var r = _svc.LocalModels.Check(ProviderIdBox.Text ?? "");
        if (!r.Ok)
        {
            CheckResultText.Text = UxText.Format("UxCode_LocalModel_CheckFailedStatusFormat", Err(r));
            ShowError(r);
            return;
        }
        var view = LocalModelViewParser.Check(r) ?? new LocalModelCheckView();
        _vm.AcceptCheck(view);
        CheckResultText.Text = UxText.Format("UxCode_LocalModel_CheckSummaryFormat",
            view.Ok, view.Status, view.ProviderId, view.Mode, view.Model, view.Transport,
            view.Version, view.Detail, view.LatencyMs, view.CheckedAt, view.ConfigDigest,
            view.ProviderCardDigest, view.CheckDigest);
        ErrorText.Text = "";
        FailureReasonText.Text = "";
        AutomationProperties.SetName(CheckResultText, CheckResultText.Text);
    }

    // ---------------------------------------------------------------- run

    private void OnRun(object sender, RoutedEventArgs e)
    {
        if (_svc.LocalModels is null) { ErrorText.Text = UxText.Get("UxCode_LocalModel_CoreServiceNotReady"); return; }
        var confirm = ConfirmCheck.IsChecked == true;
        var reason = string.IsNullOrWhiteSpace(ReasonBox.Text) ? (ConfirmReasonBox.Text ?? "") : (ReasonBox.Text ?? "");
        var r = _svc.LocalModels.Run(ProviderIdBox.Text ?? "", TaskIdBox.Text ?? "", CallIdBox.Text ?? "", confirm, reason);
        if (!r.Ok)
        {
            RunResultText.Text = UxText.Format("UxCode_LocalModel_RunFailedStatusFormat", Err(r));
            ShowError(r);
            return;
        }
        var view = LocalModelViewParser.Run(r) ?? new LocalModelRunView();
        _vm.AcceptRun(view);
        RunResultText.Text = UxText.Format("UxCode_LocalModel_RunSummaryFormat",
            view.RunId, view.Status, view.ProviderId, view.Mode, view.Model,
            view.TaskId, view.TaskDigest, view.ContextCallId, view.ContextDigest,
            view.ContextChars, view.OutputDigest, view.DurationMs, view.RunDigest,
            view.Usage, view.Network, view.Output);
        ErrorText.Text = "";
        FailureReasonText.Text = "";
        AutomationProperties.SetName(RunResultText, RunResultText.Text);
    }

    // ---------------------------------------------------------------- run records

    private void OnListRuns(object sender, RoutedEventArgs e)
    {
        if (_svc.LocalModels is null) { ErrorText.Text = UxText.Get("UxCode_LocalModel_CoreServiceNotReady"); return; }
        var r = _svc.LocalModels.ListRuns();
        if (!r.Ok) { ShowError(r); return; }
        var listing = LocalModelViewParser.RunListing(r);
        RunListText.Text = UxText.Format("UxCode_LocalModel_RunListSummaryFormat",
            listing?.Count, listing?.InvalidCount?.ToString() ?? "", listing?.ListDigest);
        RunList.Items.Clear();
        _vm.AcceptRunList(listing);
        if (listing is not null)
        {
            foreach (var x in listing.Runs)
                RunList.Items.Add(x.RunId + " · " + x.ProviderId + " · " + x.Model + " · status=" + x.Status + " · run_digest=" + x.RunDigest);
            foreach (var b in listing.Invalid)
                RunList.Items.Add("[INVALID] " + b.RunId + " · " + b.Code + ": " + b.Message + " · fix: " + b.Fix);
        }
        ErrorText.Text = "";
    }

    private void OnRunSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = RunList.SelectedIndex;
        if (i >= 0 && i < _vm.RunIds.Count) RunIdBox.Text = _vm.RunIdAt(i);
    }

    private void OnRunShow(object sender, RoutedEventArgs e)
    {
        if (_svc.LocalModels is null) { ErrorText.Text = UxText.Get("UxCode_LocalModel_CoreServiceNotReady"); return; }
        var r = _svc.LocalModels.ShowRun(RunIdBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var view = LocalModelViewParser.RunRecord(r) ?? new LocalModelRunView();
        _vm.AcceptRun(view);
        RunResultText.Text = UxText.Format("UxCode_LocalModel_RunRecordSummaryFormat",
            view.RunId, view.Status, view.ProviderId, view.Model,
            view.TaskId, view.TaskDigest, view.ContextCallId, view.ContextDigest,
            view.OutputDigest, view.RunDigest, view.At, view.By, view.Reason, view.Output);
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.LocalModels is null) { ErrorText.Text = UxText.Get("UxCode_LocalModel_CoreServiceNotReady"); return; }
        var r = _svc.LocalModels.Verify(RunIdBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var view = LocalModelViewParser.Verify(r) ?? new LocalModelVerifyView();
        _vm.AcceptVerify(view);
        var lines = new List<string> {
            UxText.Format("UxCode_LocalModel_VerifySummaryFormat", view.Ok, view.Source, view.RunId,
                view.RunDigest, view.RecomputedRunDigest, view.VerifyDigest)
        };
        foreach (var issue in view.Issues)
            lines.Add("  [ISSUE] " + issue.Code + " @ " + issue.Path + ": " + issue.Message + " · fix: " + issue.Fix);
        VerifyText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        FailureReasonText.Text = view.OkStrict ? "" : VerifyText.Text;
        AutomationProperties.SetName(VerifyText, VerifyText.Text);
    }
}
