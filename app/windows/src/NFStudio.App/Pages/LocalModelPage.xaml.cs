using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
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
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记。）
/// </summary>
public sealed partial class LocalModelPage : Page
{
    private readonly List<JsonObject> _providers = new();
    private readonly List<JsonObject> _runs = new();

    public LocalModelPage()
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

    private static string Arr(JsonNode? n)
    {
        if (n is not JsonArray a) return "[]";
        return "[" + string.Join(", ", a.Select(x => S(x))) + "]";
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.LocalModels?.Root ?? "(未就绪)") +
            " · local-provider-list/show、local-model-check/show/list/verify 只读不写；local-provider-save / local-model-run 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）；失败 fail-closed 零写、未写 acceptance、不入稿；不联网外部、不存密钥、不回退云服务";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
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
        _providers.Clear();
        RunList.Items.Clear();
        _runs.Clear();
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
        if (AppServices.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var confirm = ConfirmCheck.IsChecked == true;
        var reason = ConfirmReasonBox.Text ?? "";
        var r = AppServices.LocalModels.SaveConfig(RawConfigBox.Text ?? "", confirm, reason);
        if (!r.Ok) { ShowError(r); return; }
        var c = r.StructuredContent;
        ConfigResultText.Text = c is null ? "" : "已保存本地 provider 配置：id=" + S(c["id"]) + " · mode=" + S(c["mode"]) + " · model=" + S(c["model"]) +
            " · timeout_ms=" + S(c["timeout_ms"]) + " · env_allowlist=" + Arr(c["env_allowlist"]) + " · network_policy=" + S(c["network_policy"]) +
            " · provider_card_id=" + S(c["provider_card_id"]) + " · config_digest=" + S(c["config_digest"]);
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (AppServices.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.LocalModels.List();
        if (!r.Ok) { ShowError(r); return; }
        var c = r.StructuredContent;
        ProviderListText.Text = "本地 provider 配置数=" + S(c?["count"]) + " · invalid=" + (c?["invalid"] as JsonArray)?.Count + " · list_digest=" + S(c?["list_digest"]);
        ProviderList.Items.Clear();
        _providers.Clear();
        if (c?["providers"] is JsonArray arr)
        {
            foreach (var x in arr)
            {
                if (x is not JsonObject o) continue;
                _providers.Add(o);
                ProviderList.Items.Add(S(o["id"]) + " · " + S(o["mode"]) + " · " + S(o["model"]) + " · " + S(o["config_digest"]));
            }
        }
        if (c?["invalid"] is JsonArray bad)
        {
            foreach (var i in bad)
                if (i is JsonObject b) ProviderList.Items.Add("[INVALID] " + S(b["provider_id"]) + " · " + S(b["code"]) + ": " + S(b["message"]) + " · fix: " + S(b["fix"]));
        }
        ErrorText.Text = "";
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.LocalModels.Show(ProviderIdBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var c = r.StructuredContent;
        ConfigResultText.Text = "本地 provider 配置：id=" + S(c?["id"]) + " · name=" + S(c?["name"]) + " · mode=" + S(c?["mode"]) +
            " · model=" + S(c?["model"]) + " · timeout_ms=" + S(c?["timeout_ms"]) + " · env_allowlist=" + Arr(c?["env_allowlist"]) +
            " · network_policy=" + S(c?["network_policy"]) + " · provider_card_id=" + S(c?["provider_card_id"]) + " · config_digest=" + S(c?["config_digest"]);
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnProviderSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = ProviderList.SelectedIndex;
        if (i >= 0 && i < _providers.Count) ProviderIdBox.Text = S(_providers[i]["id"]);
    }

    // ---------------------------------------------------------------- check

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        if (AppServices.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.LocalModels.Check(ProviderIdBox.Text ?? "");
        if (!r.Ok)
        {
            CheckResultText.Text = "连通检查失败（fail-closed）：" + Err(r);
            ShowError(r);
            return;
        }
        var c = r.StructuredContent;
        CheckResultText.Text = "连通检查：ok=" + S(c?["ok"]) + " · status=" + S(c?["status"]) + " · provider_id=" + S(c?["provider_id"]) +
            " · mode=" + S(c?["mode"]) + " · model=" + S(c?["model"]) + " · transport=" + S(c?["transport"]) +
            " · version=" + S(c?["version"]) + " · detail=" + S(c?["detail"]) + " · latency_ms=" + S(c?["latency_ms"]) +
            " · checked_at=" + S(c?["checked_at"]) + " · config_digest=" + S(c?["config_digest"]) +
            " · provider_card_digest=" + S(c?["provider_card_digest"]) + " · check_digest=" + S(c?["check_digest"]);
        ErrorText.Text = "";
        FailureReasonText.Text = "";
        AutomationProperties.SetName(CheckResultText, CheckResultText.Text);
    }

    // ---------------------------------------------------------------- run

    private void OnRun(object sender, RoutedEventArgs e)
    {
        if (AppServices.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var confirm = ConfirmCheck.IsChecked == true;
        var reason = string.IsNullOrWhiteSpace(ReasonBox.Text) ? (ConfirmReasonBox.Text ?? "") : (ReasonBox.Text ?? "");
        var r = AppServices.LocalModels.Run(ProviderIdBox.Text ?? "", TaskIdBox.Text ?? "", CallIdBox.Text ?? "", confirm, reason);
        if (!r.Ok)
        {
            RunResultText.Text = "本地运行失败（fail-closed 零写、未写 acceptance、不入稿）：" + Err(r);
            ShowError(r);
            return;
        }
        var c = r.StructuredContent;
        RunResultText.Text = "本地运行：run_id=" + S(c?["run_id"]) + " · status=" + S(c?["status"]) +
            " · provider_id=" + S(c?["provider_id"]) + " · mode=" + S(c?["mode"]) + " · model=" + S(c?["model"]) +
            " · task_id=" + S(c?["task_id"]) + " · task_digest=" + S(c?["task_digest"]) +
            " · context_call_id=" + S(c?["context_call_id"]) + " · context_digest=" + S(c?["context_digest"]) +
            " · context_chars=" + S(c?["context_chars"]) + " · output_digest=" + S(c?["output_digest"]) +
            " · duration_ms=" + S(c?["duration_ms"]) + " · run_digest=" + S(c?["run_digest"]) +
            " · usage=" + (c?["usage"]?.ToJsonString() ?? "{}") + " · network=" + (c?["network"]?.ToJsonString() ?? "{}") +
            " · output=" + (c?["output"]?.ToJsonString() ?? "null");
        ErrorText.Text = "";
        FailureReasonText.Text = "";
        AutomationProperties.SetName(RunResultText, RunResultText.Text);
    }

    // ---------------------------------------------------------------- run records

    private void OnListRuns(object sender, RoutedEventArgs e)
    {
        if (AppServices.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.LocalModels.ListRuns();
        if (!r.Ok) { ShowError(r); return; }
        var c = r.StructuredContent;
        RunListText.Text = "本地运行记录数=" + S(c?["count"]) + " · invalid=" + (c?["invalid"] as JsonArray)?.Count + " · list_digest=" + S(c?["list_digest"]);
        RunList.Items.Clear();
        _runs.Clear();
        if (c?["runs"] is JsonArray arr)
        {
            foreach (var x in arr)
            {
                if (x is not JsonObject o) continue;
                _runs.Add(o);
                RunList.Items.Add(S(o["run_id"]) + " · " + S(o["provider_id"]) + " · " + S(o["model"]) + " · status=" + S(o["status"]) + " · run_digest=" + S(o["run_digest"]));
            }
        }
        if (c?["invalid"] is JsonArray bad)
        {
            foreach (var i in bad)
                if (i is JsonObject b) RunList.Items.Add("[INVALID] " + S(b["run_id"]) + " · " + S(b["code"]) + ": " + S(b["message"]) + " · fix: " + S(b["fix"]));
        }
        ErrorText.Text = "";
    }

    private void OnRunSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = RunList.SelectedIndex;
        if (i >= 0 && i < _runs.Count) RunIdBox.Text = S(_runs[i]["run_id"]);
    }

    private void OnRunShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.LocalModels.ShowRun(RunIdBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var c = r.StructuredContent;
        RunResultText.Text = "运行记录：run_id=" + S(c?["run_id"]) + " · status=" + S(c?["status"]) + " · provider_id=" + S(c?["provider_id"]) +
            " · model=" + S(c?["model"]) + " · task_id=" + S(c?["task_id"]) + " · task_digest=" + S(c?["task_digest"]) +
            " · context_call_id=" + S(c?["context_call_id"]) + " · context_digest=" + S(c?["context_digest"]) +
            " · output_digest=" + S(c?["output_digest"]) + " · run_digest=" + S(c?["run_digest"]) +
            " · at=" + S(c?["at"]) + " · by=" + S(c?["by"]) + " · reason=" + S(c?["reason"]) +
            " · output=" + (c?["output"]?.ToJsonString() ?? "null");
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.LocalModels is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.LocalModels.Verify(RunIdBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var c = r.StructuredContent;
        var lines = new List<string> {
            "复核：ok=" + S(c?["ok"]) + " · source=" + S(c?["source"]) + " · run_id=" + S(c?["run_id"]) +
            " · run_digest=" + S(c?["run_digest"]) + " · recomputed_run_digest=" + S(c?["recomputed_run_digest"]) +
            " · verify_digest=" + S(c?["verify_digest"])
        };
        if (c?["issues"] is JsonArray arr)
        {
            foreach (var i in arr)
                if (i is JsonObject o) lines.Add("  [ISSUE] " + S(o["code"]) + " @ " + S(o["path"]) + ": " + S(o["message"]) + " · fix: " + S(o["fix"]));
        }
        VerifyText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        FailureReasonText.Text = c?["ok"]?.GetValue<bool>() == true ? "" : VerifyText.Text;
        AutomationProperties.SetName(VerifyText, VerifyText.Text);
    }
}
