using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-60 我的动作 Studio 页（静态面）：经 MyActionsService 调同一核心 op：
/// my-action-save / my-action-update / my-action-list / my-action-show / my-action-run。
/// 列表/查看只读免确认；save/update 写 op 需勾选 confirm + 非空 reason；
/// run 的写步骤只在用户于步骤列表里显式选中后才列入 approve_steps（不自动批准、不自动补 consent/confirm/reason）；
/// 运行结果逐步骤显示 status/result_digest/error code-message-fix 与 completed/pending/run_digest。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （WinUI 构建 / UI smoke / 屏幕读屏器未实机跑，方案 §10 如实登记。）
/// </summary>
public sealed partial class MyActionsPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly List<string> _stepIds = new();
    private readonly List<bool> _stepWrite = new();
    private bool _fillingSpec;

    public MyActionsPage()
    {
        InitializeComponent();
        // UX P1-2：规格编辑器改动 → 壳层「未保存的修改」；保存/更新走壳层保存状态。
        SpecBox.TextChanged += OnSpecTextChanged;
    }

    private void OnSpecTextChanged(object sender, TextChangedEventArgs e)
    {
        if (_fillingSpec) return;
        ShellActivity.ReportDirty();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.MyActions?.Root ?? "(未就绪)") +
            " · list/show 只读零写；save/update 写 op（fs_write + capability edit + consent + confirm + 非空 reason）" +
            " · run 每步经同一 core op 分派层：只读步骤直接；写步骤必须显式选中该步骤作为 approve_steps + 会话 grant 允许该 op 能力桶 + 该步有效参数显式 confirm=true/reason；缺任一该步 blocked 并停";
        ShellActivity.ResetSave();
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, "帮助已切换；写步骤必须逐个显式选中批准；缺 grant 或显式 confirm/reason 会在该步 blocked 并停；不会自动补 consent/confirm");
    }

    private void ShowError(CoreResponse r)
    {
        var msg = Err(r);
        ErrorText.Text = msg;
        AutomationProperties.SetName(ErrorText, "错误与修复提示：" + msg);
    }

    private JsonObject? ParseSpec()
    {
        var raw = (SpecBox.Text ?? "").Trim();
        if (raw.Length == 0) { ErrorText.Text = "[NF-MA-010] 动作规格为空 · 修复：填写 {name,description?,params?,steps} JSON 后再保存/更新"; return null; }
        try
        {
            if (JsonNode.Parse(raw) is JsonObject obj) return obj;
            ErrorText.Text = "[NF-MA-010] 动作规格顶层必须是 JSON object · 修复：{name,description?,params?,steps}";
            return null;
        }
        catch (Exception ex)
        {
            ErrorText.Text = "[NF-MA-010] 动作规格 JSON 解析失败：" + ex.Message + " · 修复：检查 JSON 语法";
            return null;
        }
    }

    private JsonObject? ParseParams()
    {
        var raw = (ParamsBox.Text ?? "").Trim();
        if (raw.Length == 0) return new JsonObject();
        try
        {
            if (JsonNode.Parse(raw) is JsonObject obj) return obj;
            ErrorText.Text = "[NF-MA-001] 参数必须是 JSON object · 修复：给 {参数名: 值}（如 {\"topic\":\"hello\"}）";
            return null;
        }
        catch (Exception ex)
        {
            ErrorText.Text = "[NF-MA-001] 参数 JSON 解析失败：" + ex.Message + " · 修复：检查 JSON 语法";
            return null;
        }
    }

    private int? ParseVersion()
    {
        var raw = (VersionBox.Text ?? "").Trim();
        if (raw.Length == 0) return null;
        if (int.TryParse(raw, out var v) && v >= 1) return v;
        ErrorText.Text = "[NF-MA-001] version 必须是 ≥1 的整数 · 修复：留空看最新或填正整数";
        return null;
    }

    private string? TargetName() => string.IsNullOrWhiteSpace(NameBox.Text) ? null : NameBox.Text.Trim();
    private string? TargetId() => string.IsNullOrWhiteSpace(IdBox.Text) ? null : IdBox.Text.Trim();

    private void OnActionSelected(object sender, SelectionChangedEventArgs e)
    {
        var text = ActionsList.SelectedItem as string ?? "";
        var parts = text.Split('·');
        if (parts.Length >= 2)
        {
            NameBox.Text = parts[1].Trim();
            IdBox.Text = parts[0].Trim();
        }
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ErrorText.Text = _svc.Error; return; }
        var r = _svc.MyActions.Require().List();
        if (!r.Ok) { ShowError(r); return; }
        ErrorText.Text = "";
        var res = r.Result;
        ActionsList.Items.Clear();
        if (res?["actions"] is JsonArray arr)
        {
            foreach (var it in arr)
            {
                if (it is not JsonObject a) continue;
                ActionsList.Items.Add(S(a["id"]) + " · " + S(a["name"]) + " · v" + S(a["version"]) +
                    " · steps=" + S(a["step_count"]) + " · write=" + S(a["write_step_count"]) +
                    " · params=" + S(a["param_count"]) + " · digest=" + S(a["action_digest"]));
            }
        }
        var invalid = res?["invalid"] as JsonArray;
        var invText = "";
        if (invalid is not null)
        {
            foreach (var it in invalid)
            {
                if (it is JsonObject bad) invText += " · INVALID " + S(bad["path"]) + ": " + S(bad["code"]) + " " + S(bad["message"]);
            }
        }
        StatusText.Text = "列表：count=" + S(res?["count"]) + " total=" + S(res?["total"]) +
            " invalid=" + S(res?["invalid_count"]) + " list_digest=" + S(res?["list_digest"]) + invText;
        AutomationProperties.SetName(StatusText, "我的动作列表状态：" + StatusText.Text);
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ErrorText.Text = _svc.Error; return; }
        var version = ParseVersion();
        if (VersionBox.Text.Trim().Length > 0 && version is null) return;
        var parameters = ParseParams();
        if (parameters is null) return;
        var r = _svc.MyActions.Require().Show(TargetName(), TargetId(), version, parameters);
        if (!r.Ok) { ShowError(r); return; }
        ErrorText.Text = "";
        RenderShow(r.Result);
    }

    private void RenderShow(JsonNode? res)
    {
        var rec = res?["action"] as JsonObject;
        if (rec is not null)
        {
            var spec = new JsonObject
            {
                ["name"] = rec["name"]?.DeepClone(),
                ["description"] = rec["description"]?.DeepClone(),
                ["params"] = rec["params"]?.DeepClone(),
                ["steps"] = rec["steps"]?.DeepClone(),
            };
            _fillingSpec = true; try { SpecBox.Text = spec.ToJsonString(); } finally { _fillingSpec = false; }  // P1-2：回填已保存版本不算未保存修改
            NameBox.Text = S(rec["name"]);
            IdBox.Text = S(rec["id"]);
            ShellActivity.ResetSave();
        }
        _stepIds.Clear();
        _stepWrite.Clear();
        StepsList.Items.Clear();
        var sb = new System.Text.StringBuilder();
        sb.AppendLine("action=" + S(rec?["id"]) + " name=" + S(rec?["name"]) + " version=" + S(res?["version"]) +
            " source=" + S(res?["source"]) + " all_valid=" + S(res?["all_valid"]) + " show_digest=" + S(res?["show_digest"]));
        var p = res?["params"] as JsonObject;
        if (p is not null)
        {
            sb.AppendLine("params provided=" + (p["provided"]?.ToJsonString() ?? "{}") + " effective=" + (p["effective"]?.ToJsonString() ?? "{}") +
                " missing=" + (p["missing"]?.ToJsonString() ?? "[]") + " unknown=" + (p["unknown"]?.ToJsonString() ?? "[]"));
            if (p["issues"] is JsonArray pis)
            {
                foreach (var it in pis) if (it is JsonObject i) sb.AppendLine("  PARAM ISSUE " + S(i["code"]) + " @ " + S(i["path"]) + "：" + S(i["message"]));
            }
        }
        if (res?["steps"] is JsonArray steps)
        {
            foreach (var it in steps)
            {
                if (it is not JsonObject st) continue;
                var id = S(st["id"]);
                var isWrite = S(st["write"]).Equals("true", StringComparison.OrdinalIgnoreCase);
                _stepIds.Add(id);
                _stepWrite.Add(isWrite);
                var line = "[" + S(st["index"]) + "] " + id + " op=" + S(st["op"]) + " " + (isWrite ? "写" : "只读") +
                    " capability=" + S(st["capability"]) + " valid=" + S(st["valid"]) +
                    (string.IsNullOrWhiteSpace(S(st["label"])) ? "" : " label=" + S(st["label"]));
                StepsList.Items.Add(line + " · effective_args=" + (st["effective_args"]?.ToJsonString() ?? "{}"));
                sb.AppendLine(line);
                sb.AppendLine("    args=" + (st["args"]?.ToJsonString() ?? "{}"));
                sb.AppendLine("    effective_args=" + (st["effective_args"]?.ToJsonString() ?? "{}") + " digest=" + S(st["effective_args_digest"]));
                if (st["unresolved"] is JsonArray ur && ur.Count > 0) sb.AppendLine("    unresolved=" + ur.ToJsonString());
                if (st["issues"] is JsonArray iss)
                {
                    foreach (var x in iss) if (x is JsonObject i) sb.AppendLine("    ISSUE " + S(i["code"]) + " @ " + S(i["path"]) + "：" + S(i["message"]));
                }
            }
        }
        StepsText.Text = sb.ToString();
        AutomationProperties.SetName(StepsText, "我的动作步骤详情：" + StepsText.Text);
        UpdateApproveNote();
    }

    private void UpdateApproveNote()
    {
        var names = ApprovedSteps();
        ApproveNoteText.Text = "本次显式批准（approve_steps）：" + (names.Count == 0 ? "（无；写步骤会 blocked）" : string.Join(",", names));
        AutomationProperties.SetName(ApproveNoteText, ApproveNoteText.Text + "；每次运行都需重新显式选择");
    }

    private List<string> ApprovedSteps()
    {
        var ids = new List<string>();
        if (StepsList.SelectedItems is null) return ids;
        foreach (var item in StepsList.SelectedItems)
        {
            var idx = StepsList.Items.IndexOf(item);
            if (idx >= 0 && idx < _stepIds.Count && _stepWrite[idx]) ids.Add(_stepIds[idx]);
        }
        return ids;
    }

    private void OnClearApproval(object sender, RoutedEventArgs e)
    {
        StepsList.SelectedItems.Clear();
        UpdateApproveNote();
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ErrorText.Text = _svc.Error; return; }
        var spec = ParseSpec();
        if (spec is null) return;
        ShellActivity.ReportSaving();
        var r = _svc.MyActions.Require().Save(spec, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { ShowError(r); ShellActivity.ReportSaveFailed(r.Error?.Code ?? ""); return; }
        ErrorText.Text = "";
        RenderOperation(r.Result);
        ShellActivity.ReportSaved(S(r.Result?["name"]));
    }

    private void OnUpdate(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ErrorText.Text = _svc.Error; return; }
        var spec = ParseSpec();
        if (spec is null) return;
        int? expected = null;
        var rawEv = (ExpectedVersionBox.Text ?? "").Trim();
        if (rawEv.Length > 0)
        {
            if (int.TryParse(rawEv, out var ev) && ev >= 1) expected = ev;
            else { ErrorText.Text = "[NF-MA-001] expected_version 必须是 ≥1 的整数"; return; }
        }
        ShellActivity.ReportSaving();
        var r = _svc.MyActions.Require().Update(TargetName(), TargetId(), spec, expected, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { ShowError(r); ShellActivity.ReportSaveFailed(r.Error?.Code ?? ""); return; }
        ErrorText.Text = "";
        RenderOperation(r.Result);
        ShellActivity.ReportSaved(S(r.Result?["name"]));
    }

    private void RenderOperation(JsonNode? res)
    {
        var rec = res?["record"] as JsonObject;
        var sb = new System.Text.StringBuilder();
        sb.AppendLine("my-action " + S(res?["action"]) + " action_id=" + S(res?["action_id"]) + " name=" + S(res?["name"]) +
            " version=" + S(res?["version"]) + " previous_version=" + S(res?["previous_version"]) +
            " already=" + S(res?["already"]) + " changed=" + S(res?["changed"]));
        sb.AppendLine("action_digest=" + S(res?["action_digest"]) + " receipt_digest=" + S(res?["receipt_digest"]));
        sb.AppendLine("saved=" + S(res?["action_path"]) + " history=" + (res?["history"]?.ToJsonString() ?? "[]"));
        if (rec is not null)
        {
            sb.AppendLine("name=" + S(rec["name"]) + " description=" + S(rec["description"]) + " by=" + S(rec["by"]) +
                " created_at=" + S(rec["created_at"]) + " updated_at=" + S(rec["updated_at"]));
            if (rec["steps"] is JsonArray steps)
            {
                foreach (var it in steps) if (it is JsonObject st)
                    sb.AppendLine("  step id=" + S(st["id"]) + " op=" + S(st["op"]) + " args=" + (st["args"]?.ToJsonString() ?? "{}"));
            }
        }
        ResultText.Text = sb.ToString();
        AutomationProperties.SetName(ResultText, "保存或更新结果：" + ResultText.Text);
    }

    private void OnRun(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ErrorText.Text = _svc.Error; return; }
        var version = ParseVersion();
        if (VersionBox.Text.Trim().Length > 0 && version is null) return;
        var parameters = ParseParams();
        if (parameters is null) return;
        var approve = ApprovedSteps();
        var r = _svc.MyActions.Require().Run(TargetName(), TargetId(), version, parameters, approve.ToArray());
        if (!r.Ok) { ShowError(r); return; }
        ErrorText.Text = "";
        RenderRun(r.Result);
    }

    private void RenderRun(JsonNode? res)
    {
        var sb = new System.Text.StringBuilder();
        sb.AppendLine("status=" + S(res?["status"]) + " run_id=" + S(res?["run_id"]) + " run_digest=" + S(res?["run_digest"]));
        sb.AppendLine("action=" + S(res?["action_id"]) + " v" + S(res?["action_version"]) + " action_digest=" + S(res?["action_digest"]) +
            " completed_steps=" + (res?["completed_steps"]?.ToJsonString() ?? "[]") +
            " pending_steps=" + (res?["pending_steps"]?.ToJsonString() ?? "[]") +
            " approve_steps=" + (res?["approve_steps"]?.ToJsonString() ?? "[]"));
        if (res?["error"] is JsonObject err)
        {
            sb.AppendLine("ERROR step=" + S(err["step_id"]) + " index=" + S(err["step_index"]) + " op=" + S(err["op"]) +
                " " + S(err["code"]) + ": " + S(err["message"]) + " · FIX：" + S(err["fix"]));
        }
        var stepSb = new System.Text.StringBuilder();
        if (res?["steps"] is JsonArray steps)
        {
            foreach (var it in steps)
            {
                if (it is not JsonObject st) continue;
                var line = "[" + S(st["index"]) + "] " + S(st["id"]) + " op=" + S(st["op"]) + " " + (S(st["write"]).Equals("true", StringComparison.OrdinalIgnoreCase) ? "写" : "只读") +
                    " status=" + S(st["status"]) + " effective_args_digest=" + S(st["effective_args_digest"]) +
                    " result_digest=" + S(st["result_digest"]);
                stepSb.AppendLine(line);
                if (st["error"] is JsonObject se)
                    stepSb.AppendLine("    ERROR " + S(se["code"]) + ": " + S(se["message"]) + " · FIX：" + S(se["fix"]));
            }
        }
        ResultText.Text = sb.ToString();
        StepResultText.Text = stepSb.ToString();
        AutomationProperties.SetName(ResultText, "运行结果：" + ResultText.Text);
        AutomationProperties.SetName(StepResultText, "逐步运行结果：" + StepResultText.Text);
        if (!S(res?["status"]).Equals("succeeded", StringComparison.OrdinalIgnoreCase))
        {
            ErrorText.Text = "运行被挡或失败：见上方 ERROR 的 step_id/op/code/message/fix；completed/pending 与 run_digest 保留在运行结果中";
        }
    }
}
