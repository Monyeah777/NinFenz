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
        RootText.Text = "数据根：" + (_svc.LocalModels?.Root ?? "(未就绪)") +
            " · local-provider-list/show、local-model-check/show/list/verify 只读不写；local-provider-save / local-model-run 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）；失败 fail-closed 零写、未写 acceptance、不入稿；不联网外部、不存密钥、不回退云服务";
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
        AutomationProperties.SetName(FailureReasonText, "失败原因与修复：已清空；未删除配置或运行记录，未修改数据根");
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, "帮助已切换；本地模型接入只走本地命令或 localhost Ollama；拒绝远端 URL 与密钥字段；失败零写不入稿；无外发");
    }

    private void ShowError(CoreResponse r)
    {
        var msg = Err(r);
        ErrorText.Text = msg;
        FailureReasonText.Text = "失败原因与修复：" + msg;
        AutomationProperties.SetName(FailureReasonText, "失败原因与修复：" + msg);
    }

    // ---------------------------------------------------------------- config / provider list

    private void OnConfig(object sender, RoutedEventArgs e)
    {
        if (_svc.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var confirm = ConfirmCheck.IsChecked == true;
        var reason = ConfirmReasonBox.Text ?? "";
        var r = _svc.LocalModels.SaveConfig(RawConfigBox.Text ?? "", confirm, reason);
        if (!r.Ok) { ShowError(r); return; }
        var view = LocalModelViewParser.Provider(r);
        _vm.AcceptProvider(view);
        ConfigResultText.Text = view is null ? "" : "已保存本地 provider 配置：id=" + view.Id + " · mode=" + view.Mode + " · model=" + view.Model +
            " · timeout_ms=" + view.TimeoutMs + " · env_allowlist=" + view.EnvAllowlist + " · network_policy=" + view.NetworkPolicy +
            " · provider_card_id=" + view.ProviderCardId + " · config_digest=" + view.ConfigDigest;
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.LocalModels.List();
        if (!r.Ok) { ShowError(r); return; }
        var listing = LocalModelViewParser.Listing(r);
        ProviderListText.Text = "本地 provider 配置数=" + listing?.Count + " · invalid=" + (listing?.InvalidCount?.ToString() ?? "") + " · list_digest=" + listing?.ListDigest;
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
        if (_svc.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.LocalModels.Show(ProviderIdBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var view = LocalModelViewParser.Provider(r) ?? new LocalModelProviderView();
        _vm.AcceptProvider(view);
        ConfigResultText.Text = "本地 provider 配置：id=" + view.Id + " · name=" + view.Name + " · mode=" + view.Mode +
            " · model=" + view.Model + " · timeout_ms=" + view.TimeoutMs + " · env_allowlist=" + view.EnvAllowlist +
            " · network_policy=" + view.NetworkPolicy + " · provider_card_id=" + view.ProviderCardId + " · config_digest=" + view.ConfigDigest;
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
        if (_svc.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.LocalModels.Check(ProviderIdBox.Text ?? "");
        if (!r.Ok)
        {
            CheckResultText.Text = "连通检查失败（fail-closed）：" + Err(r);
            ShowError(r);
            return;
        }
        var view = LocalModelViewParser.Check(r) ?? new LocalModelCheckView();
        _vm.AcceptCheck(view);
        CheckResultText.Text = "连通检查：ok=" + view.Ok + " · status=" + view.Status + " · provider_id=" + view.ProviderId +
            " · mode=" + view.Mode + " · model=" + view.Model + " · transport=" + view.Transport +
            " · version=" + view.Version + " · detail=" + view.Detail + " · latency_ms=" + view.LatencyMs +
            " · checked_at=" + view.CheckedAt + " · config_digest=" + view.ConfigDigest +
            " · provider_card_digest=" + view.ProviderCardDigest + " · check_digest=" + view.CheckDigest;
        ErrorText.Text = "";
        FailureReasonText.Text = "";
        AutomationProperties.SetName(CheckResultText, CheckResultText.Text);
    }

    // ---------------------------------------------------------------- run

    private void OnRun(object sender, RoutedEventArgs e)
    {
        if (_svc.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var confirm = ConfirmCheck.IsChecked == true;
        var reason = string.IsNullOrWhiteSpace(ReasonBox.Text) ? (ConfirmReasonBox.Text ?? "") : (ReasonBox.Text ?? "");
        var r = _svc.LocalModels.Run(ProviderIdBox.Text ?? "", TaskIdBox.Text ?? "", CallIdBox.Text ?? "", confirm, reason);
        if (!r.Ok)
        {
            RunResultText.Text = "本地运行失败（fail-closed 零写、未写 acceptance、不入稿）：" + Err(r);
            ShowError(r);
            return;
        }
        var view = LocalModelViewParser.Run(r) ?? new LocalModelRunView();
        _vm.AcceptRun(view);
        RunResultText.Text = "本地运行：run_id=" + view.RunId + " · status=" + view.Status +
            " · provider_id=" + view.ProviderId + " · mode=" + view.Mode + " · model=" + view.Model +
            " · task_id=" + view.TaskId + " · task_digest=" + view.TaskDigest +
            " · context_call_id=" + view.ContextCallId + " · context_digest=" + view.ContextDigest +
            " · context_chars=" + view.ContextChars + " · output_digest=" + view.OutputDigest +
            " · duration_ms=" + view.DurationMs + " · run_digest=" + view.RunDigest +
            " · usage=" + view.Usage + " · network=" + view.Network +
            " · output=" + view.Output;
        ErrorText.Text = "";
        FailureReasonText.Text = "";
        AutomationProperties.SetName(RunResultText, RunResultText.Text);
    }

    // ---------------------------------------------------------------- run records

    private void OnListRuns(object sender, RoutedEventArgs e)
    {
        if (_svc.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.LocalModels.ListRuns();
        if (!r.Ok) { ShowError(r); return; }
        var listing = LocalModelViewParser.RunListing(r);
        RunListText.Text = "本地运行记录数=" + listing?.Count + " · invalid=" + (listing?.InvalidCount?.ToString() ?? "") + " · list_digest=" + listing?.ListDigest;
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
        if (_svc.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.LocalModels.ShowRun(RunIdBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var view = LocalModelViewParser.RunRecord(r) ?? new LocalModelRunView();
        _vm.AcceptRun(view);
        RunResultText.Text = "运行记录：run_id=" + view.RunId + " · status=" + view.Status + " · provider_id=" + view.ProviderId +
            " · model=" + view.Model + " · task_id=" + view.TaskId + " · task_digest=" + view.TaskDigest +
            " · context_call_id=" + view.ContextCallId + " · context_digest=" + view.ContextDigest +
            " · output_digest=" + view.OutputDigest + " · run_digest=" + view.RunDigest +
            " · at=" + view.At + " · by=" + view.By + " · reason=" + view.Reason +
            " · output=" + view.Output;
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.LocalModels.Verify(RunIdBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var view = LocalModelViewParser.Verify(r) ?? new LocalModelVerifyView();
        _vm.AcceptVerify(view);
        var lines = new List<string> {
            "复核：ok=" + view.Ok + " · source=" + view.Source + " · run_id=" + view.RunId +
            " · run_digest=" + view.RunDigest + " · recomputed_run_digest=" + view.RecomputedRunDigest +
            " · verify_digest=" + view.VerifyDigest
        };
        foreach (var issue in view.Issues)
            lines.Add("  [ISSUE] " + issue.Code + " @ " + issue.Path + ": " + issue.Message + " · fix: " + issue.Fix);
        VerifyText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        FailureReasonText.Text = view.OkStrict ? "" : VerifyText.Text;
        AutomationProperties.SetName(VerifyText, VerifyText.Text);
    }
}
