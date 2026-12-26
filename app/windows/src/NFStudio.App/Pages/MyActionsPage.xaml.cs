using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.MyActions;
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

    private MyActionsPageViewModel ViewModel() => new(_svc.MyActions.Require());

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_MyActions_RootTextFormat",
            _svc.MyActions?.Root ?? UxText.Get("UxCode_MyActions_RootNotReady"));
        ShellActivity.ResetSave();
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    /// <summary>UX P1-2：Ctrl+S 与「保存我的动作」按钮同一路径（my-action-save；confirm/reason 仍由既有写门校验）。</summary>
    private void OnSaveAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        OnSave(this, new RoutedEventArgs());
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, UxText.Get("UxCode_MyActions_HelpToggledName"));
    }

    private void ShowError(CoreResponse r)
    {
        var msg = Err(r);
        ErrorText.Text = msg;
        AutomationProperties.SetName(ErrorText, UxText.Format("UxCode_MyActions_ErrorFixFormat", msg));
    }

    private MyActionSpecPayload? ParseSpec()
    {
        var spec = MyActionSpecPayload.Parse(SpecBox.Text, out var error);
        if (spec is null) ErrorText.Text = error;
        return spec;
    }

    private MyActionParamsPayload? ParseParams()
    {
        var parameters = MyActionParamsPayload.Parse(ParamsBox.Text, out var error);
        if (parameters is null) ErrorText.Text = error;
        return parameters;
    }

    private int? ParseVersion()
    {
        var raw = (VersionBox.Text ?? "").Trim();
        if (raw.Length == 0) return null;
        if (int.TryParse(raw, out var v) && v >= 1) return v;
        ErrorText.Text = UxText.Get("UxCode_MyActions_VersionInvalidError");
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
        var call = ViewModel().List();
        if (!call.Response.Ok) { ShowError(call.Response); return; }
        ErrorText.Text = "";
        var res = call.Value;
        ActionsList.Items.Clear();
        foreach (var a in res.Actions)
        {
            ActionsList.Items.Add(a.Id + " · " + a.Name + " · v" + a.Version +
                " · steps=" + a.StepCount + " · write=" + a.WriteStepCount +
                " · params=" + a.ParamCount + " · digest=" + a.ActionDigest);
        }
        var invText = "";
        foreach (var bad in res.Invalid)
        {
            invText += " · INVALID " + bad.Path + ": " + bad.Code + " " + bad.Message;
        }
        StatusText.Text = UxText.Format("UxCode_MyActions_ListStatusFormat",
            res.Count, res.Total, res.InvalidCount, res.ListDigest, invText);
        AutomationProperties.SetName(StatusText, UxText.Format("UxCode_MyActions_ListStatusAutomationFormat", StatusText.Text));
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ErrorText.Text = _svc.Error; return; }
        var version = ParseVersion();
        if (VersionBox.Text.Trim().Length > 0 && version is null) return;
        var parameters = ParseParams();
        if (parameters is null) return;
        var call = ViewModel().Show(TargetName(), TargetId(), version, parameters);
        if (!call.Response.Ok) { ShowError(call.Response); return; }
        ErrorText.Text = "";
        RenderShow(call.Value);
    }

    private void RenderShow(MyActionsShowView res)
    {
        if (res.HasAction)
        {
            _fillingSpec = true; try { SpecBox.Text = res.ActionSpecJson; } finally { _fillingSpec = false; }  // P1-2：回填已保存版本不算未保存修改
            NameBox.Text = res.ActionName;
            IdBox.Text = res.ActionId;
            ShellActivity.ResetSave();
        }
        _stepIds.Clear();
        _stepWrite.Clear();
        StepsList.Items.Clear();
        var sb = new StringBuilder();
        sb.AppendLine("action=" + res.ActionId + " name=" + res.ActionName + " version=" + res.Version +
            " source=" + res.Source + " all_valid=" + res.AllValid + " show_digest=" + res.ShowDigest);
        if (res.HasParams)
        {
            sb.AppendLine("params provided=" + res.ParamsProvidedJson + " effective=" + res.ParamsEffectiveJson +
                " missing=" + res.ParamsMissingJson + " unknown=" + res.ParamsUnknownJson);
            AppendIssues(sb, "  PARAM ISSUE ", res.ParamIssues);
        }
        AppendShowSteps(sb, res.Steps);
        StepsText.Text = sb.ToString();
        AutomationProperties.SetName(StepsText, UxText.Format("UxCode_MyActions_StepsDetailAutomationFormat", StepsText.Text));
        UpdateApproveNote();
    }

    private void AppendIssues(StringBuilder sb, string prefix, List<MyActionIssueView> issues)
    {
        foreach (var i in issues)
            sb.AppendLine(prefix + i.Code + " @ " + i.Path + "：" + i.Message);
    }

    private void AppendShowSteps(StringBuilder sb, List<MyActionShowStepView> steps)
    {
        foreach (var st in steps)
        {
            var id = st.Id;
            var isWrite = st.IsWrite;
            _stepIds.Add(id);
            _stepWrite.Add(isWrite);
            var line = "[" + st.Index + "] " + id + " op=" + st.Op + " " + (isWrite ? UxText.Get("UxCode_MyActions_StepWrite") : UxText.Get("UxCode_MyActions_StepReadOnly")) +
                " capability=" + st.Capability + " valid=" + st.Valid +
                (string.IsNullOrWhiteSpace(st.Label) ? "" : " label=" + st.Label);
            StepsList.Items.Add(line + " · effective_args=" + st.EffectiveArgsJson);
            sb.AppendLine(line);
            sb.AppendLine("    args=" + st.ArgsJson);
            sb.AppendLine("    effective_args=" + st.EffectiveArgsJson + " digest=" + st.EffectiveArgsDigest);
            if (st.HasUnresolved) sb.AppendLine("    unresolved=" + st.UnresolvedJson);
            AppendIssues(sb, "    ISSUE ", st.Issues);
        }
    }

    private void UpdateApproveNote()
    {
        var names = ApprovedSteps();
        ApproveNoteText.Text = UxText.Format("UxCode_MyActions_ApproveNoteFormat",
            names.Count == 0 ? UxText.Get("UxCode_MyActions_ApproveNone") : string.Join(",", names));
        AutomationProperties.SetName(ApproveNoteText, ApproveNoteText.Text + UxText.Get("UxCode_MyActions_ApproveResetHint"));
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
        var call = ViewModel().Save(spec, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!call.Response.Ok) { ShowError(call.Response); ShellActivity.ReportSaveFailed(call.Response.Error?.Code ?? ""); return; }
        ErrorText.Text = "";
        RenderOperation(call.Value);
        ShellActivity.ReportSaved(call.Value.Name);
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
            else { ErrorText.Text = UxText.Get("UxCode_MyActions_ExpectedVersionInvalidError"); return; }
        }
        ShellActivity.ReportSaving();
        var call = ViewModel().Update(TargetName(), TargetId(), spec, expected, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!call.Response.Ok) { ShowError(call.Response); ShellActivity.ReportSaveFailed(call.Response.Error?.Code ?? ""); return; }
        ErrorText.Text = "";
        RenderOperation(call.Value);
        ShellActivity.ReportSaved(call.Value.Name);
    }

    private void RenderOperation(MyActionsOperationView res)
    {
        var rec = res.Record;
        var sb = new StringBuilder();
        sb.AppendLine("my-action " + res.Action + " action_id=" + res.ActionId + " name=" + res.Name +
            " version=" + res.Version + " previous_version=" + res.PreviousVersion +
            " already=" + res.Already + " changed=" + res.Changed);
        sb.AppendLine("action_digest=" + res.ActionDigest + " receipt_digest=" + res.ReceiptDigest);
        sb.AppendLine("saved=" + res.ActionPath + " history=" + res.HistoryJson);
        if (rec is not null)
        {
            sb.AppendLine("name=" + rec.Name + " description=" + rec.Description + " by=" + rec.By +
                " created_at=" + rec.CreatedAt + " updated_at=" + rec.UpdatedAt);
            foreach (var st in rec.Steps)
                sb.AppendLine("  step id=" + st.Id + " op=" + st.Op + " args=" + st.ArgsJson);
        }
        ResultText.Text = sb.ToString();
        AutomationProperties.SetName(ResultText, UxText.Format("UxCode_MyActions_SaveResultAutomationFormat", ResultText.Text));
    }

    private void OnRun(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ErrorText.Text = _svc.Error; return; }
        var version = ParseVersion();
        if (VersionBox.Text.Trim().Length > 0 && version is null) return;
        var parameters = ParseParams();
        if (parameters is null) return;
        var approve = ApprovedSteps();
        var call = ViewModel().Run(TargetName(), TargetId(), version, parameters, approve.ToArray());
        if (!call.Response.Ok) { ShowError(call.Response); return; }
        ErrorText.Text = "";
        RenderRun(call.Value);
    }

    private void RenderRun(MyActionsRunView res)
    {
        var sb = new StringBuilder();
        sb.AppendLine("status=" + res.Status + " run_id=" + res.RunId + " run_digest=" + res.RunDigest);
        sb.AppendLine("action=" + res.ActionId + " v" + res.ActionVersion + " action_digest=" + res.ActionDigest +
            " completed_steps=" + res.CompletedStepsJson +
            " pending_steps=" + res.PendingStepsJson +
            " approve_steps=" + res.ApproveStepsJson);
        if (res.Error is not null)
        {
            var err = res.Error;
            sb.AppendLine("ERROR step=" + err.StepId + " index=" + err.StepIndex + " op=" + err.Op +
                " " + err.Code + ": " + err.Message + " · FIX：" + err.Fix);
        }
        var stepSb = new StringBuilder();
        foreach (var st in res.Steps)
        {
            var line = "[" + st.Index + "] " + st.Id + " op=" + st.Op + " " + (st.IsWrite ? UxText.Get("UxCode_MyActions_StepWrite") : UxText.Get("UxCode_MyActions_StepReadOnly")) +
                " status=" + st.Status + " effective_args_digest=" + st.EffectiveArgsDigest +
                " result_digest=" + st.ResultDigest;
            stepSb.AppendLine(line);
            if (st.Error is not null)
                stepSb.AppendLine("    ERROR " + st.Error.Code + ": " + st.Error.Message + " · FIX：" + st.Error.Fix);
        }
        ResultText.Text = sb.ToString();
        StepResultText.Text = stepSb.ToString();
        AutomationProperties.SetName(ResultText, UxText.Format("UxCode_MyActions_RunResultAutomationFormat", ResultText.Text));
        AutomationProperties.SetName(StepResultText, UxText.Format("UxCode_MyActions_StepResultAutomationFormat", StepResultText.Text));
        if (!res.Status.Equals("succeeded", StringComparison.OrdinalIgnoreCase))
        {
            ErrorText.Text = UxText.Get("UxCode_MyActions_RunBlockedStatus");
        }
    }
}
